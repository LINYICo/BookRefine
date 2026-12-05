"""Deterministic safety, surgical ZIP replacement, fidelity checks, and EPUBCheck diff helpers."""

import json
import os
import posixpath
import re
import stat
import struct
from collections.abc import Generator, Mapping
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from copy import copy
from datetime import UTC, datetime
from hashlib import file_digest, sha256
from html.entities import name2codepoint
from io import BufferedReader, BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, Self, cast
from urllib.parse import quote, unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipExtFile, ZipFile, ZipInfo

from lxml import etree

from .cli_support import CommandError
from .epub_package import OPF as OPF
from .epub_package import PackageIndex
from .epub_paths import (
    FileIdentity,
    _ensure_distinct_destination,
    _require,
    check_epub_output,
    check_portable_paths,
    file_identity,
)
from .epub_text import _hash_reading_links, _hash_reading_text
from .epubcheck import Diagnostics
from .epubcheck import assert_no_new_diagnostics as assert_no_new_diagnostics
from .epubcheck import run_epubcheck as _run_epubcheck

CONTAINER = "META-INF/container.xml"
MEDIA_TYPE = b"application/epub+zip"
XHTML = "http://www.w3.org/1999/xhtml"
DC = "http://purl.org/dc/elements/1.1/"
NCX = "http://www.daisy.org/z3986/2005/ncx/"
EPUB = "http://www.idpf.org/2007/ops"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
SVG = "http://www.w3.org/2000/svg"
MATHML = "http://www.w3.org/1998/Math/MathML"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
PROTECTION = frozenset({"META-INF/encryption.xml", "META-INF/rights.xml", "META-INF/signatures.xml"})
LIMIT_ENTRIES = 50_000
LIMIT_CENTRAL_DIRECTORY = 32 * 1024**2
LIMIT_MEMBER = 256 * 1024**2
LIMIT_TOTAL = 2 * 1024**3
LIMIT_XML = 16 * 1024**2
LIMIT_CHECK_OUTPUT = 16 * 1024**2
EPUBCHECK_TIMEOUT = 180
CHUNK_SIZE = 1024**2
EPUB_COMPRESSION_LEVEL = 3


class _ArchiveFingerprint(NamedTuple):
    archive: ZipFile
    digest: str
    members: dict[str, str]
    package: tuple[str, etree._Element] | None = None


class _StagedEdit(NamedTuple):
    path: Path
    source_identity: FileIdentity
    identity: FileIdentity
    source: _ArchiveFingerprint
    candidate: _ArchiveFingerprint
    changed: dict[str, str]
    added: dict[str, str]
    removed: set[str]


class _StagedMember(NamedTuple):
    path: Path
    size: int
    digest: str

    @classmethod
    def write(cls, path: Path, data: bytes) -> Self:
        with path.open("xb") as stream:
            stream.write(data)
        return cls(path, len(data), sha256(data).hexdigest())


def _replacement_size(data: bytes | _StagedMember) -> int:
    return len(data) if isinstance(data, bytes) else data.size


def parse_xml(data: bytes) -> etree._ElementTree:
    """Strictly parse XML/XHTML within LIMIT_XML with external entities and network DTD loading disabled."""
    _require(len(data) <= LIMIT_XML, f"XML payload exceeds size limit ({LIMIT_XML} bytes)")
    parser = etree.XMLParser(
        no_network=True,
        load_dtd=False,
        resolve_entities=False,
        strip_cdata=False,
        recover=False,
        huge_tree=False,
    )
    return etree.parse(BytesIO(data), parser)


def read_xml_member(archive: ZipFile, name: str) -> bytes:
    """Read an XML ZIP member after checking its expanded size."""
    info = archive.getinfo(name)
    _require(not info.is_dir(), f"XML member is a directory: {name}")
    _require(info.file_size <= LIMIT_XML, f"XML member exceeds size limit: {name}")
    return archive.read(info)


def parse_legacy_xhtml(data: bytes) -> etree._ElementTree:
    tree = parse_xml(data)
    info = tree.docinfo
    dtd = info.internalDTD
    public_xhtml = {
        "-//W3C//DTD XHTML 1.0 Strict//EN": "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd",
        "-//W3C//DTD XHTML 1.0 Transitional//EN": "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd",
        "-//W3C//DTD XHTML 1.1//EN": "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd",
    }
    if dtd is None or public_xhtml.get(info.public_id or "") != info.system_url:
        return tree
    _require(not dtd.entities(), "Custom XHTML entity declarations require manual review")
    _require((info.encoding or "").lower() in {"utf-8", "ascii", "us-ascii"}, "Review legacy XHTML encoding")
    if b"&" not in data:
        return tree

    def replace_entity(match: re.Match[bytes]) -> bytes:
        value = match.group(1)
        name = value.decode("ascii") if value else ""
        codepoint = name2codepoint.get(name)
        if codepoint is not None and name not in {"amp", "lt", "gt", "apos", "quot"}:
            return f"&#{codepoint};".encode("ascii")
        return match.group()

    repaired = re.sub(
        rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|&([A-Za-z][A-Za-z0-9]+);", replace_entity, data, flags=re.S
    )
    return tree if repaired == data else parse_xml(repaired)


def safe_member(name: str) -> bool:
    """Reject empty, traversal (..), backslash, NUL, or drive-letter ZIP paths."""
    parts = name.removesuffix("/").split("/")
    return all(part and part not in {".", ".."} for part in parts) and not any(ch in name for ch in ("\\", "\0", ":"))


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def check_file_identity(path: Path, identity: FileIdentity, message: str) -> None:
    try:
        actual = file_identity(path.stat())
    except FileNotFoundError:
        raise CommandError(message, "FILE_CHANGED") from None
    _require(actual == identity, message, code="FILE_CHANGED")


def verify_file(path: Path, digest: str, message: str, *, identity: FileIdentity | None = None) -> None:
    """Verify bytes and identity together; reject replacement or mutation during hashing."""
    try:
        stream = path.open("rb")
    except FileNotFoundError:
        raise CommandError(message, "FILE_CHANGED") from None
    with stream:
        initial = file_identity(os.fstat(stream.fileno()))
        _require(identity is None or initial == identity, message, code="FILE_CHANGED")
        _require(file_digest(stream, "sha256").hexdigest() == digest, message, code="FILE_CHANGED")
        check_file_identity(path, initial, message)


def _bounded_zip(stream: BufferedReader) -> ZipFile:
    """Bound the central directory before ZipFile allocates its member index."""
    stream.seek(0, os.SEEK_END)
    end = stream.tell()
    stream.seek(max(0, end - 65_557))
    tail = stream.read(65_557)
    start = len(tail) - 22
    if start < 0:
        raise BadZipFile("Missing ZIP end record")
    if tail[start : start + 4] != b"PK\x05\x06" or tail[-2:] != b"\0\0":
        start = tail.rfind(b"PK\x05\x06")
    if start < 0 or len(tail) - start < 22:
        raise BadZipFile("Missing ZIP end record")
    _, disk, directory_disk, disk_count, count, size, offset, _ = struct.unpack_from("<4s4H2IH", tail, start)
    directory_end = end - len(tail) + start
    if directory_end >= 20:
        stream.seek(directory_end - 20)
        locator = stream.read(20)
        _require(len(locator) == 20, "Truncated ZIP end record")
        if locator[:4] == b"PK\x06\x07":
            _, locator_disk, zip64_offset, disks = struct.unpack("<4sIQI", locator)
            _require(locator_disk == 0 and disks == 1, "Multi-disk ZIP archives are unsupported")
            directory_end -= 76
            _require(directory_end >= 0 and zip64_offset == directory_end, "Invalid ZIP64 end record")
            stream.seek(directory_end)
            record = stream.read(56)
            _require(len(record) == 56, "Truncated ZIP64 end record")
            signature, length, _, _, disk, directory_disk, disk_count, count, size, offset = struct.unpack(
                "<4sQ2H2I4Q", record
            )
            _require(signature == b"PK\x06\x06" and length == 44, "Invalid ZIP64 end record")
    _require(disk == directory_disk == 0 and disk_count == count, "Multi-disk ZIP archives are unsupported")
    _require(0 < count <= LIMIT_ENTRIES, "ZIP entry count outside supported limits")
    _require(0 < size <= LIMIT_CENTRAL_DIRECTORY, "ZIP central directory exceeds size limit")
    _require(offset + size == directory_end, "Invalid ZIP central directory offset")
    in_tail = offset - (end - len(tail))
    if in_tail >= 0:
        directory = memoryview(tail)[in_tail : in_tail + size]
    else:
        stream.seek(offset)
        directory = stream.read(size)
    _require(len(directory) == size, "Truncated ZIP central directory")
    position = entries = 0
    while position < size:
        if len(directory) - position < 46 or directory[position : position + 4] != b"PK\x01\x02":
            raise BadZipFile("Invalid ZIP central directory")
        position += 46 + sum(struct.unpack_from("<3H", directory, position + 28))
        entries += 1
        _require(entries <= LIMIT_ENTRIES, "ZIP entry count outside supported limits")
    _require(position == size and entries == count, "Invalid ZIP central directory entry count")
    del directory
    return ZipFile(stream)


def check_zip(archive: ZipFile, stream) -> set[str]:
    """Validate EPUB ZIP container safety, mimetype header, uniqueness, and size bounds."""
    infos = archive.infolist()
    _require(0 < len(infos) <= LIMIT_ENTRIES, "ZIP entry count outside supported limits")
    mime = infos[0]
    _require(mime.filename == "mimetype", "mimetype must be the first ZIP entry")
    _require(
        mime.header_offset == 0
        and mime.compress_type == ZIP_STORED
        and not mime.extra
        and mime.file_size == len(MEDIA_TYPE),
        "Invalid mimetype ZIP entry",
    )
    stream.seek(0)
    header = stream.read(30)
    _require(len(header) == 30 and header[:4] == b"PK\x03\x04", "Invalid mimetype local ZIP header")
    flags, method = struct.unpack_from("<HH", header, 6)
    extra_size = struct.unpack_from("<H", header, 28)[0]
    _require(
        not (flags & 1) and method == ZIP_STORED and extra_size == 0,
        "Invalid mimetype local ZIP flags, compression, or extra field",
    )
    names: set[str] = set()
    total_size = 0
    for info in infos:
        name = info.filename
        _require(info.orig_filename == name and safe_member(name), f"Unsafe ZIP path: {name!r}")
        _require(name not in names, f"Duplicate ZIP entry: {name}")
        _require(not (info.flag_bits & 1), f"Encrypted ZIP entry: {name}")
        mode = stat.S_IFMT(info.external_attr >> 16)
        _require(mode != stat.S_IFLNK, f"ZIP symlink: {name}")
        _require(mode in {0, stat.S_IFREG, stat.S_IFDIR}, f"Unsupported ZIP entry type: {name}")
        is_dir = info.is_dir()
        _require(not is_dir or info.file_size == 0, f"ZIP directory contains data: {name}")
        _require(mode != stat.S_IFDIR or is_dir, f"ZIP directory has no trailing slash: {name}")
        _require(info.compress_type in {ZIP_STORED, ZIP_DEFLATED}, f"Unsupported ZIP compression: {name}")
        _require(info.file_size <= LIMIT_MEMBER, f"ZIP entry exceeds size limit: {name}")
        total_size += info.file_size
        _require(total_size <= LIMIT_TOTAL, "ZIP expanded size exceeds limit")
        names.add(name)
    check_portable_paths(names)
    _require(archive.read(mime) == MEDIA_TYPE, "Unexpected mimetype content")
    return names


def member_hash(archive: ZipFile, member: str | ZipInfo) -> str:
    with archive.open(member) as handle:
        return file_digest(cast("ZipExtFile", handle), "sha256").hexdigest()


def archive_hashes(archive: ZipFile) -> dict[str, str]:
    """Hash file members, excluding empty directories."""
    return {info.filename: member_hash(archive, info) for info in archive.infolist() if not info.is_dir()}


def tag(namespace: str, name: str) -> str:
    return f"{{{namespace}}}{name}"


def required(parent: etree._Element, path: str) -> etree._Element:
    found = parent.find(path)
    if found is None:
        raise ValueError(f"Required element missing: {path}")
    return found


def set_modified(metadata: etree._Element) -> None:
    entries = [
        item
        for item in metadata.findall(f"{tag(OPF, 'meta')}[@property='dcterms:modified']")
        if not item.get("refines")
    ]
    if len(entries) > 1:
        raise ValueError("Multiple unrefined dcterms:modified entries require review")
    entry = entries[0] if entries else etree.SubElement(metadata, tag(OPF, "meta"), property="dcterms:modified")
    entry.text = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def single_package(archive: ZipFile) -> tuple[str, etree._Element]:
    paths = package_paths(archive)
    _require(len(paths) == 1, "Expected a single OPF package", code="UNSUPPORTED_EPUB" if paths else "INVALID_EPUB")
    root = parse_xml(read_xml_member(archive, paths[0])).getroot()
    _require(root.tag == tag(OPF, "package"), "Invalid OPF package root")
    return paths[0], root


def local_target(base: str, href: str) -> tuple[str, str]:
    target = local_reference(base, href)
    if target is None:
        raise ValueError("Expected a local EPUB reference")
    return target


def relative_target(base: str, target: tuple[str, str]) -> str:
    member, fragment = target
    href = quote(posixpath.relpath(member, posixpath.dirname(base) or "."), safe="/")
    return f"{href}#{quote(fragment)}" if fragment else href


def serialize(root: etree._Element, *, html: bool = False) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="utf-8", doctype="<!DOCTYPE html>" if html else None)


@contextmanager
def checked_epub(source: Path, *, identity: FileIdentity | None = None) -> Generator[ZipFile]:
    if identity is None:
        _require(source.is_file(), "Source EPUB must be a regular file", code="INPUT_UNAVAILABLE")
    with source.open("rb") as stream:
        info = os.fstat(stream.fileno())
        _require(stat.S_ISREG(info.st_mode), "Source EPUB must be a regular file", code="INPUT_UNAVAILABLE")
        _require(
            identity is None or identity == file_identity(info),
            "Source EPUB changed while opening",
            code="FILE_CHANGED",
        )
        with _bounded_zip(stream) as archive:
            protected = PROTECTION & check_zip(archive, stream)
            if protected:
                raise CommandError(f"Protected publication: {', '.join(sorted(protected))}", "PROTECTED_EPUB")
            yield archive


class CheckedPackage(NamedTuple):
    """An open package and its original verified source identity."""

    source: Path
    archive: ZipFile
    member: str
    root: etree._Element
    digest: str | None
    identity: FileIdentity


@contextmanager
def checked_package(
    source: Path | CheckedPackage, *, editing: bool = False, hash_legacy: bool = True
) -> Generator[CheckedPackage]:
    if isinstance(source, CheckedPackage):
        _require(not editing or source.digest is not None, "Editing requires a verified source digest")
        check_file_identity(source.source, source.identity, "Source EPUB changed after package inspection")
        yield source
        return
    info = source.stat()
    _require(stat.S_ISREG(info.st_mode), "Source EPUB must be a regular file", code="INPUT_UNAVAILABLE")
    initial = file_identity(info)
    with checked_epub(source, identity=initial) as archive:
        stream = archive.fp
        assert stream is not None
        member, root = single_package(archive)
        digest = None
        if editing or (hash_legacy and root.get("version") == "2.0"):
            stream.seek(0)
            digest = file_digest(cast("BufferedReader", stream), "sha256").hexdigest()
        check_file_identity(source, initial, "Source EPUB changed while reading its package")
        yield CheckedPackage(source, archive, member, root, digest, initial)


def local_reference(base: str, href: str) -> tuple[str, str] | None:
    url = urlsplit(href)
    if url.scheme or url.netloc:
        return None
    path = unquote(url.path, errors="strict")
    if url.query or path.startswith("/") or not href:
        raise ValueError("Expected a local EPUB reference")
    member = posixpath.normpath(posixpath.join(posixpath.dirname(base), path)) if path else base
    _require(safe_member(member), "EPUB reference escapes the archive")
    return member, unquote(url.fragment, errors="strict")


def image_reference(node: etree._Element) -> str | None:
    if node.tag == tag(XHTML, "img"):
        return node.get("src")
    if node.tag == tag(SVG, "image"):
        return node.get(XLINK_HREF) or node.get("href")
    return None


def package_paths(archive: ZipFile) -> list[str]:
    """Return the OPF paths declared in container.xml in rendition order."""
    container = parse_xml(read_xml_member(archive, CONTAINER))
    return container.xpath(
        "/c:container/c:rootfiles/c:rootfile[@media-type='application/oebps-package+xml']/@full-path",
        namespaces={"c": "urn:oasis:names:tc:opendocument:xmlns:container"},
    )


def _spine_and_docs(
    snapshot: _ArchiveFingerprint,
    readings: dict[tuple[str, str, bool], tuple[str | None, str | None]],
    *,
    read_text: bool,
    read_links: bool,
) -> tuple[tuple, dict[str, tuple[str | None, str | None]], set[str]]:
    archive, _, member_digests, package = snapshot
    pkg, root = package if package is not None else single_package(archive)
    index = PackageIndex(root)
    targets = {}
    local_members = set()
    for identifier, item in index.by_id.items():
        target = local_reference(pkg, item.href)
        targets[identifier] = target
        if target is not None:
            member = target[0]
            _require(member not in local_members, f"Duplicate OPF manifest resource: {member}")
            local_members.add(member)
    _require(bool(index.refs), f"Empty spine in OPF package: {pkg}")
    seq = []
    documents: dict[str, tuple[str | None, str | None]] = {}
    skipped: set[str] = set()
    legacy = root.get("version") == "2.0"
    for ref in index.refs:
        idref = ref.get("idref", "")
        _require(idref in targets, f"Unresolved spine idref: {idref!r}")
        target = targets[idref]
        if not target or target[1] or target[0] not in member_digests:
            raise ValueError(f"Missing or invalid spine resource: {target!r}")
        member = target[0]
        linear = ref.get("linear", "yes")
        _require(linear in {"yes", "no"}, f"Invalid spine linear flag: {linear!r}")
        seq.append((member, linear))
        if not (read_text or read_links) or member in documents or member in skipped:
            continue
        item = index.by_id[idref]
        if item.media_type != "application/xhtml+xml" or "nav" in item.properties:
            skipped.add(member)
            continue
        key = (member, member_digests[member], legacy)
        if key not in readings:
            raw = read_xml_member(archive, member)
            document = parse_legacy_xhtml(raw) if legacy else parse_xml(raw)
            document_root = document.getroot()
            _require(document_root.tag == tag(XHTML, "html"), f"Invalid spine XHTML document: {member}")
            body = required(document_root, tag(XHTML, "body"))
            readings[key] = (
                _hash_reading_text(body) if read_text else None,
                _hash_reading_links(body) if read_links else None,
            )
        documents[member] = readings[key]
    return (pkg, index.spine.get("page-progression-direction", "default"), seq), documents, skipped


def replace_members(
    source: Path,
    output: Path,
    replacements: dict[str, bytes],
    *,
    additions: dict[str, bytes] | None = None,
    removals: set[str] | None = None,
) -> dict:
    """Write a candidate with exact member changes. Use validate_edit for delivery."""
    with _stage_members(source, output, replacements, additions=additions, removals=removals) as edit:
        _deliver_edit(source, output, edit)
        before, changed, added, removed = edit.source.members, edit.changed, edit.added, edit.removed
        return {
            "source_sha256": edit.source.digest,
            "output_sha256": edit.candidate.digest,
            "changed": {name: {"before": before[name], "after": changed[name]} for name in sorted(changed)},
            "unchanged_entries": len(before) - len(changed) - len(removed),
            **({"added": added} if added else {}),
            **({"removed": {name: before[name] for name in sorted(removed)}} if removed else {}),
        }


@contextmanager
def _stage_members(
    source: Path,
    output: Path,
    replacements: Mapping[str, bytes | _StagedMember],
    *,
    additions: dict[str, bytes] | None = None,
    removals: set[str] | None = None,
    book: CheckedPackage | None = None,
) -> Generator[_StagedEdit]:
    _require(book is not None or source.is_file(), "Source EPUB must be a regular file")
    _ensure_distinct_destination(source, output, "Output")
    check_epub_output(output)
    additions = additions or {}
    removals = removals or set()
    _require(bool(replacements or additions or removals), "Member changes must not be empty")
    _require(not (removals & replacements.keys()), "Cannot replace and remove the same member")

    with nullcontext(book.archive) if book is not None else checked_epub(source) as archive:
        stream = archive.fp
        assert stream is not None
        initial = file_identity(os.fstat(stream.fileno()))
        if book is None:
            stream.seek(0)
            source_digest = file_digest(cast("BufferedReader", stream), "sha256").hexdigest()
            source_package = None
        else:
            _require(initial == book.identity, "Source EPUB changed before editing", code="FILE_CHANGED")
            assert book.digest is not None
            source_digest = book.digest
            source_package = (book.member, book.root)
        check_file_identity(source, initial, "Source EPUB changed before editing")
        infos = archive.infolist()
        names = {info.filename for info in infos}
        for name, data in additions.items():
            _require(
                safe_member(name) and not name.endswith("/") and name not in names and name not in PROTECTION,
                f"Invalid new member: {name}",
            )
            _require(len(data) <= LIMIT_MEMBER, f"New member exceeds size limit: {name}")
        _require(removals <= names, "Removal target not in archive")
        _require(
            not (removals & ({CONTAINER, "mimetype"} | PROTECTION)), "Cannot remove container or protection entries"
        )
        _require(not any(archive.getinfo(name).is_dir() for name in removals), "Cannot remove directory entries")
        unknown = sorted(set(replacements) - names)
        _require(not unknown, f"Replacement target not in archive: {', '.join(unknown)}")
        dir_targets = sorted(name for name in replacements if archive.getinfo(name).is_dir())
        _require(not dir_targets, f"Cannot replace directory entries: {', '.join(dir_targets)}")
        _require("mimetype" not in replacements, "Replacing mimetype is not permitted")
        _require(
            len(names) - len(removals) + len(additions) <= LIMIT_ENTRIES, "Candidate ZIP entry count exceeds limit"
        )
        if additions:
            check_portable_paths((names - removals) | additions.keys())
        del names
        expanded_size = sum(
            _replacement_size(replacements[info.filename]) if info.filename in replacements else info.file_size
            for info in infos
            if info.filename not in removals
        ) + sum(map(len, additions.values()))
        _require(expanded_size <= LIMIT_TOTAL, "Candidate ZIP expanded size exceeds limit")

        for name, data in replacements.items():
            _require(0 <= _replacement_size(data) <= LIMIT_MEMBER, f"Replacement exceeds size limit: {name}")
        added = {name: sha256(data).hexdigest() for name, data in additions.items()}
        before = {name: member_hash(archive, name) for name in replacements.keys() | removals}
        changed = {}
        for name, data in replacements.items():
            digest = sha256(data).hexdigest() if isinstance(data, bytes) else data.digest
            if digest != before[name]:
                changed[name] = digest
        _require(bool(changed or added or removals), "Replacement bytes match the source EPUB")

        with TemporaryDirectory(prefix=".bookrefine-", dir=output.parent) as tmp:
            staged = Path(tmp) / "candidate.epub"
            with ZipFile(staged, "x", compresslevel=EPUB_COMPRESSION_LEVEL) as out_zip:
                out_zip.comment = archive.comment
                for info in infos:
                    name = info.filename
                    if name in removals:
                        continue
                    entry = copy(info)
                    if entry.compress_type == ZIP_DEFLATED:
                        entry.compress_level = EPUB_COMPRESSION_LEVEL
                    if info.is_dir():
                        out_zip.writestr(entry, b"")
                    elif name in replacements:
                        replacement = replacements[name]
                        if isinstance(replacement, bytes):
                            out_zip.writestr(entry, replacement)
                        else:
                            entry.file_size = replacement.size
                            with replacement.path.open("rb") as incoming, out_zip.open(entry, "w") as outgoing:
                                remaining = replacement.size
                                while remaining:
                                    chunk = incoming.read(min(CHUNK_SIZE, remaining))
                                    _require(bool(chunk), f"Staged replacement was truncated: {name}")
                                    outgoing.write(chunk)
                                    remaining -= len(chunk)
                                _require(not incoming.read(1), f"Staged replacement grew: {name}")
                    else:
                        with archive.open(info) as src_member, out_zip.open(entry, "w") as dst_member:
                            digest = sha256()
                            while chunk := src_member.read(CHUNK_SIZE):
                                digest.update(chunk)
                                dst_member.write(chunk)
                            before[name] = digest.hexdigest()
                for name, data in additions.items():
                    out_zip.writestr(name, data, compress_type=ZIP_DEFLATED)

            staged.chmod(0o600)
            expected = before.copy()
            for name in removals:
                del expected[name]
            expected.update(changed)
            expected.update(added)
            with staged.open("rb") as candidate, _bounded_zip(candidate) as out_zip:
                identity = file_identity(os.fstat(candidate.fileno()))
                check_zip(out_zip, candidate)
                candidate_package = single_package(out_zip) if book is not None else None
                if candidate_package is not None:
                    _require(candidate_package[1].get("version") == "3.0", "Expected EPUB 3.0 candidate")
                remaining = len(expected)
                for member in out_zip.infolist():
                    if not member.is_dir():
                        name = member.filename
                        _require(
                            expected.get(name) == member_hash(out_zip, member),
                            f"Written archive members differ from requested replacements: {name}",
                        )
                        remaining -= 1
                _require(remaining == 0, "Written archive members differ from requested replacements")
                candidate.seek(0)
                output_digest = file_digest(candidate, "sha256").hexdigest()
                check_file_identity(staged, identity, "Candidate EPUB changed during verification")
                check_file_identity(source, initial, "Source EPUB changed during editing")
                yield _StagedEdit(
                    staged,
                    initial,
                    identity,
                    _ArchiveFingerprint(archive, source_digest, before, source_package),
                    _ArchiveFingerprint(out_zip, output_digest, expected, candidate_package),
                    changed,
                    added,
                    removals,
                )


def _deliver_edit(source: Path, output: Path, edit: _StagedEdit) -> None:
    verify_file(source, edit.source.digest, "Source EPUB changed during editing", identity=edit.source_identity)
    check_file_identity(edit.path, edit.identity, "Candidate EPUB changed before delivery")
    output.hardlink_to(edit.path)


def compare_epubs(
    source: Path,
    candidate: Path,
    *,
    expected_changed: set[str] | None = None,
    expected_added: set[str] | None = None,
    expected_removed: set[str] | None = None,
    preserve_spine: bool = False,
    preserve_text: bool = False,
    preserve_links: bool = False,
) -> dict:
    """Compare exact member changes, with optional reading-order, text, and link fidelity."""
    _require(source.is_file() and candidate.is_file(), "Source and candidate must be regular files")
    identities = (file_identity(source.stat()), file_identity(candidate.stat()))
    _require(identities[0][:2] != identities[1][:2], "Source and candidate must be different files")
    with (
        _inspect_archive(source, identities[0]) as src,
        _inspect_archive(candidate, identities[1]) as cand,
    ):
        shared = src.members.keys() & cand.members.keys()
        changed = sorted(name for name in shared if src.members[name] != cand.members[name])
        report: dict = {
            "source_sha256": src.digest,
            "candidate_sha256": cand.digest,
            "added": sorted(cand.members.keys() - src.members.keys()),
            "removed": sorted(src.members.keys() - cand.members.keys()),
            "changed": changed,
            "unchanged_entries": len(shared) - len(changed),
        }
        if preserve_spine or preserve_text or preserve_links:
            _compare_reading(report, src, cand, preserve_spine, preserve_text, preserve_links)
        for key, expected in (
            ("added", expected_added),
            ("removed", expected_removed),
            ("changed", expected_changed),
        ):
            actual = report[key]
            if expected is None and key != "changed" and expected_changed is not None:
                _require(not actual, f"Unexpected {key} members: {actual}")
            elif expected is not None and set(actual) != expected:
                raise ValueError(f"{key.capitalize()} members {actual} differ from authorized scope {sorted(expected)}")
        check_file_identity(candidate, identities[1], "EPUB changed during comparison")
        check_file_identity(source, identities[0], "EPUB changed during comparison")
    return report


@contextmanager
def _inspect_archive(path: Path, identity: FileIdentity) -> Generator[_ArchiveFingerprint]:
    with path.open("rb") as stream, _bounded_zip(stream) as archive:
        _require(file_identity(os.fstat(stream.fileno())) == identity, "EPUB changed during comparison")
        check_zip(archive, stream)
        stream.seek(0)
        yield _ArchiveFingerprint(archive, file_digest(stream, "sha256").hexdigest(), archive_hashes(archive))


def _compare_reading(
    report: dict,
    source: _ArchiveFingerprint,
    candidate: _ArchiveFingerprint,
    preserve_spine: bool,
    preserve_text: bool,
    preserve_links: bool,
) -> None:
    readings: dict[tuple[str, str, bool], tuple[str | None, str | None]] = {}
    src_spine, src_docs, src_skipped = _spine_and_docs(
        source, readings, read_text=preserve_text, read_links=preserve_links
    )
    cand_spine, cand_docs, cand_skipped = _spine_and_docs(
        candidate, readings, read_text=preserve_text, read_links=preserve_links
    )
    if preserve_spine:
        report["spine_unchanged"] = src_spine == cand_spine
        _require(report["spine_unchanged"], "Reading order or page progression changed")
    if preserve_text or preserve_links:
        report["skipped_reading_docs"] = sorted(src_skipped | cand_skipped)
    inspected = src_docs.keys() | cand_docs.keys()
    missing = (None, None)
    for index, (enabled, label, message) in enumerate(
        (
            (preserve_text, "text", "Reading text or block structure"),
            (preserve_links, "link", "Reading links or link targets"),
        )
    ):
        if not enabled:
            continue
        _require(bool(src_docs) and bool(cand_docs), f"No inspectable spine XHTML {label} for fidelity check")
        if label == "text":
            report["inspected_reading_docs"] = sorted(inspected)
        changes = sorted(
            member
            for member in inspected
            if src_docs.get(member, missing)[index] != cand_docs.get(member, missing)[index]
        )
        report[f"reading_{label}_changes"] = changes
        if changes:
            raise ValueError(f"{message} changed in: {', '.join(changes)}")


def run_epubcheck(book: Path, report: Path, executable: str = "epubcheck") -> Diagnostics:
    log = report.with_suffix(".log")
    had_log = log.exists(follow_symlinks=False)
    try:
        return _run_epubcheck(book, report, executable, max_output=LIMIT_CHECK_OUTPUT, timeout=EPUBCHECK_TIMEOUT)
    except CommandError as error:
        error.stage = "epubcheck"
        if error.report is None and not had_log and log.is_file(follow_symlinks=False):
            error.report = log
        raise
    except FileExistsError:
        raise CommandError("Choose unused EPUBCheck report paths", "OUTPUT_CONFLICT", stage="epubcheck") from None
    except (OSError, ValueError, RuntimeError) as error:
        raise CommandError(
            str(error),
            "EPUBCHECK_FAILED",
            stage="epubcheck",
            report=log if not had_log and log.is_file(follow_symlinks=False) else None,
        ) from None


class _VerifiedValidation(NamedTuple):
    digest: str
    report: Path
    report_digest: str
    diagnostics: Diagnostics


_validation_session: ContextVar[dict[Path, _VerifiedValidation] | None] = ContextVar(
    "bookrefine_validation_session", default=None
)


@contextmanager
def validation_session() -> Generator[None]:
    """Reuse verified diagnostics only within one editing workflow."""
    token = _validation_session.set({})
    try:
        yield
    finally:
        _validation_session.reset(token)


def _source_diagnostics(book: CheckedPackage, report_dir: Path) -> Diagnostics:
    source, digest = book.source, book.digest
    assert digest is not None
    session = _validation_session.get()
    cached = session.get(source.resolve()) if session is not None else None
    if (report_dir / "source-reused.json").exists(follow_symlinks=False):
        raise CommandError("Choose unused EPUBCheck report paths", "OUTPUT_CONFLICT", stage="epubcheck")
    if cached is None or cached.digest != digest:
        return run_epubcheck(source, report_dir / "source.json")
    # The source digest was taken from this open package. Its identity still has to match.
    check_file_identity(source, book.identity, "Source EPUB changed after validation")
    verify_file(cached.report, cached.report_digest, "Original EPUBCheck report changed after validation")
    report_dir.mkdir(parents=True, exist_ok=True)
    if any((report_dir / name).exists(follow_symlinks=False) for name in ("source.json", "source.log")):
        raise CommandError("Choose unused EPUBCheck report paths", "OUTPUT_CONFLICT", stage="epubcheck")
    with (report_dir / "source-reused.json").open("x", encoding="utf-8") as report:
        json.dump(
            {
                "source_sha256": digest,
                "checker_version": cached.diagnostics.version,
                "report": str(cached.report),
                "report_sha256": cached.report_digest,
            },
            report,
            indent=2,
        )
        report.write("\n")
    return cached.diagnostics


def validate_edit(
    source: Path | CheckedPackage,
    output: Path,
    report_dir: Path,
    phase: str,
    digest: str,
    replacements: Mapping[str, bytes | _StagedMember],
    *,
    additions: dict[str, bytes] | None = None,
    removals: set[str] | None = None,
    allow_existing_diagnostics: bool = False,
    preserve_spine: bool = True,
    preserve_text: bool = True,
    preserve_links: bool = True,
) -> dict:
    """Validate exact member changes; relax fidelity only for explicitly authorized structural edits."""
    check_epub_output(output)
    if not re.fullmatch(r"[a-z][a-z0-9-]*", phase) or phase in {"source", "source-reused"}:
        raise ValueError("Invalid validation phase")
    if phase in {"migration", "metadata", "cover"} and not (preserve_spine and preserve_text and preserve_links):
        raise ValueError("Migration, metadata, and cover edits require all fidelity checks")
    with checked_package(source, editing=True) as book:
        path = book.source
        _require(book.digest == digest, "Source EPUB changed before editing", code="FILE_CHANGED")
        version = "2.0" if phase == "migration" else "3.0"
        _require(
            book.root.get("version") == version,
            f"Expected EPUB {version} source; migrate EPUB 2 before editing",
            code="UNSUPPORTED_EPUB",
        )
        with _stage_members(path, output, replacements, additions=additions, removals=removals, book=book) as edit:
            comparison = {
                "source_sha256": digest,
                "candidate_sha256": edit.candidate.digest,
                "added": sorted(edit.added),
                "removed": sorted(edit.removed),
                "changed": sorted(edit.changed),
                "unchanged_entries": len(edit.source.members) - len(edit.changed) - len(edit.removed),
            }
            try:
                _compare_reading(comparison, edit.source, edit.candidate, preserve_spine, preserve_text, preserve_links)
            except ValueError as error:
                raise CommandError(str(error), "FIDELITY_FAILED", stage="fidelity") from None
            if comparison.get("skipped_reading_docs"):
                raise CommandError("Could not verify all spine documents", "FIDELITY_FAILED", stage="fidelity")
            check_file_identity(path, edit.source_identity, "Source EPUB changed during editing")
            before = _source_diagnostics(book, report_dir)
            check_file_identity(edit.path, edit.identity, "Candidate EPUB changed after member verification")
            candidate_report = report_dir / f"{phase}.json"
            after = run_epubcheck(edit.path, candidate_report)
            try:
                assert_no_new_diagnostics(before, after)
            except CommandError as error:
                error.stage, error.report = "epubcheck", candidate_report
                raise
            if after.occurrences and (not allow_existing_diagnostics or phase == "migration"):
                raise CommandError(
                    f"{phase.capitalize()} has residual EPUBCheck diagnostics; review reports before delivery",
                    "EPUBCHECK_DIAGNOSTICS" if phase == "migration" else "REVIEW_REQUIRED",
                    stage="epubcheck",
                    report=candidate_report,
                )
            comparison["residual_diagnostics"] = sum(after.occurrences.values())
            comparison["structure_checked"] = True
            comparison["fidelity_checks"] = {"spine": preserve_spine, "text": preserve_text, "links": preserve_links}
            session = _validation_session.get()
            verified = (
                _VerifiedValidation(
                    edit.candidate.digest, candidate_report.resolve(), sha256_file(candidate_report), after
                )
                if session is not None
                else None
            )
            verify_file(
                edit.path,
                edit.candidate.digest,
                "Candidate EPUB changed after member verification",
                identity=edit.identity,
            )
            _deliver_edit(path, output, edit)
            if session is not None and verified is not None:
                session[output.resolve()] = verified
    return comparison
