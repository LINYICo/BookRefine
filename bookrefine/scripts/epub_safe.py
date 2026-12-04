"""Deterministic safety, surgical ZIP replacement, fidelity checks, and EPUBCheck diff helpers."""

import json
import os
import posixpath
import re
import signal
import stat
import struct
import subprocess
from bisect import bisect_left
from collections import Counter
from collections.abc import Generator, Iterator
from contextlib import contextmanager, suppress
from copy import copy
from datetime import UTC, datetime
from hashlib import file_digest, sha256
from html.entities import name2codepoint
from io import BufferedReader, BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, cast
from urllib.parse import quote, unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipExtFile, ZipFile

from lxml import etree

from .epub_paths import check_portable_paths
from .process_support import process_environment

CONTAINER = "META-INF/container.xml"
MEDIA_TYPE = b"application/epub+zip"
OPF = "http://www.idpf.org/2007/opf"
XHTML = "http://www.w3.org/1999/xhtml"
DC = "http://purl.org/dc/elements/1.1/"
NCX = "http://www.daisy.org/z3986/2005/ncx/"
EPUB = "http://www.idpf.org/2007/ops"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
SVG = "http://www.w3.org/2000/svg"
MATHML = "http://www.w3.org/1998/Math/MathML"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
PROTECTION = frozenset({"META-INF/encryption.xml", "META-INF/rights.xml", "META-INF/signatures.xml"})
LIMIT_MEMBER = 256 * 1024**2
LIMIT_TOTAL = 2 * 1024**3
LIMIT_XML = 16 * 1024**2
LIMIT_CHECK_OUTPUT = 16 * 1024**2
EPUBCHECK_TIMEOUT = 180
CHUNK_SIZE = 1024**2
EPUB_COMPRESSION_LEVEL = 3

_BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)
_PREFORMATTED_TAGS = frozenset({"pre", "code", "textarea"})


class ArchiveFingerprint(NamedTuple):
    digest: str
    members: dict[str, str]


class Diagnostics(NamedTuple):
    version: str
    has_errors: bool
    occurrences: Counter


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _ensure_distinct_destination(source: Path, destination: Path, label: str) -> None:
    """Reject any output, report, or log path that resolves or links to the source file."""
    src_resolved = source.resolve()
    dst_resolved = destination.resolve()
    _require(dst_resolved != src_resolved, f"{label} path must not overwrite the source EPUB: {destination}")
    if destination.exists():
        _require(
            not os.path.samefile(source, destination),
            f"{label} path refers to the same file as the source EPUB: {destination}",
        )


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
    return parse_xml(repaired)


def safe_member(name: str) -> bool:
    """Reject empty, traversal (..), backslash, NUL, or drive-letter ZIP paths."""
    parts = name.removesuffix("/").split("/")
    return all(part and part not in {".", ".."} for part in parts) and not any(ch in name for ch in ("\\", "\0", ":"))


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def check_zip(archive: ZipFile, stream) -> set[str]:
    """Validate EPUB ZIP container safety, mimetype header, uniqueness, and size bounds."""
    infos = archive.infolist()
    _require(0 < len(infos) <= 50_000, "ZIP entry count outside supported limits")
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
        _require(not info.is_dir() or info.file_size == 0, f"ZIP directory contains data: {name}")
        _require(mode != stat.S_IFDIR or info.is_dir(), f"ZIP directory has no trailing slash: {name}")
        _require(info.compress_type in {ZIP_STORED, ZIP_DEFLATED}, f"Unsupported ZIP compression: {name}")
        _require(info.file_size <= LIMIT_MEMBER, f"ZIP entry exceeds size limit: {name}")
        total_size += info.file_size
        _require(total_size <= LIMIT_TOTAL, "ZIP expanded size exceeds limit")
        names.add(name)
    ordered_names = sorted(names)
    for name in ordered_names:
        if name.endswith("/"):
            continue
        prefix = name + "/"
        index = bisect_left(ordered_names, prefix)
        _require(
            index == len(ordered_names) or not ordered_names[index].startswith(prefix),
            f"ZIP file and directory conflict: {name}",
        )
    check_portable_paths(names)
    _require(archive.read(mime) == MEDIA_TYPE, "Unexpected mimetype content")
    return names


def protection_entries(names: set[str]) -> list[str]:
    return sorted(PROTECTION & names)


def archive_hashes(archive: ZipFile) -> dict[str, str]:
    """Return SHA-256 digests for all file members in the archive, ignoring empty directory entries."""
    result: dict[str, str] = {}
    for info in archive.infolist():
        if info.is_dir():
            continue
        with archive.open(info) as handle:
            result[info.filename] = file_digest(cast("ZipExtFile", handle), "sha256").hexdigest()
    return result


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
    if len(paths) != 1:
        raise ValueError("Expected a single OPF package")
    return paths[0], parse_xml(read_xml_member(archive, paths[0])).getroot()


def local_target(base: str, href: str) -> tuple[str, str]:
    url = urlsplit(href)
    path = unquote(url.path, errors="strict")
    if url.scheme or url.netloc or url.query or path.startswith("/") or not href:
        raise ValueError("Expected a local EPUB reference")
    member = posixpath.normpath(posixpath.join(posixpath.dirname(base), path)) if path else base
    if not safe_member(member):
        raise ValueError("EPUB reference escapes the archive")
    return member, unquote(url.fragment, errors="strict")


def relative_target(base: str, target: tuple[str, str]) -> str:
    member, fragment = target
    href = quote(posixpath.relpath(member, posixpath.dirname(base) or "."), safe="/")
    return f"{href}#{quote(fragment)}" if fragment else href


def serialize(root: etree._Element, *, html: bool = False) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="utf-8", doctype="<!DOCTYPE html>" if html else None)


@contextmanager
def checked_epub(source: Path) -> Generator[ZipFile]:
    _require(source.is_file(), "Source EPUB must be a regular file")
    with source.open("rb") as stream, ZipFile(stream) as archive:
        names = check_zip(archive, stream)
        _require(not (protected := protection_entries(names)), f"Protected publication: {', '.join(protected)}")
        yield archive


class CheckedPackage(NamedTuple):
    source: Path
    archive: ZipFile
    member: str
    root: etree._Element
    digest: str | None


@contextmanager
def checked_package(source: Path | CheckedPackage, *, editing: bool = False) -> Generator[CheckedPackage]:
    if isinstance(source, CheckedPackage):
        _require(not editing or source.digest is not None, "Editing requires a verified source digest")
        yield source
        return
    with checked_epub(source) as archive:
        stream = archive.fp
        assert stream is not None
        initial = os.fstat(stream.fileno())
        member, root = single_package(archive)
        digest = None
        if editing or root.get("version") == "2.0":
            stream.seek(0)
            digest = file_digest(cast("BufferedReader", stream), "sha256").hexdigest()
            final = source.stat()
            _require(
                (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns, initial.st_ctime_ns)
                == (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns, final.st_ctime_ns),
                "Source EPUB changed while reading its package",
            )
        yield CheckedPackage(source, archive, member, root, digest)


def local_reference(base: str, href: str) -> tuple[str, str] | None:
    url = urlsplit(href)
    if url.scheme or url.netloc:
        return None
    return local_target(base, href)


def image_reference(node: etree._Element) -> str | None:
    if node.tag == tag(XHTML, "img"):
        return node.get("src")
    if node.tag == tag(SVG, "image"):
        return node.get(XLINK_HREF) or node.get("href")
    return None


def _iter_reading_text(element: etree._Element, preserve_ws: bool = False) -> Iterator[tuple[str, bool]]:
    """Yield text and its whitespace mode while preserving block boundaries."""
    _require(not isinstance(element, etree._Entity), "Unresolved entity prevents reading-text comparison")
    if not isinstance(element.tag, str):
        return
    local = etree.QName(element).localname.lower()
    is_block = local in _BLOCK_TAGS
    is_pre = preserve_ws or local in _PREFORMATTED_TAGS or element.get(XML_SPACE) == "preserve"

    if is_block:
        yield "\n", False
    if element.text:
        text = element.text if is_pre else re.sub(r"[ \t\r\n]+", " ", element.text)
        yield text, is_pre
    for child in element:
        yield from _iter_reading_text(child, preserve_ws=is_pre)
        if child.tail:
            tail = child.tail if is_pre else re.sub(r"[ \t\r\n]+", " ", child.tail)
            yield tail, is_pre
    if is_block:
        yield "\n", False


def _hash_reading_text(body: etree._Element) -> str:
    parts: list[str] = []
    buf: list[str] = []

    def _flush_normal() -> None:
        if not buf:
            return
        for line in "".join(buf).split("\n"):
            stripped = line.strip(" ")
            if stripped:
                parts.append(stripped)
        buf.clear()

    for text, is_pre in _iter_reading_text(body):
        if is_pre:
            _flush_normal()
            parts.append(f"\x1f{text}\x1f")
        else:
            buf.append(text)
    _flush_normal()
    return sha256("\n".join(parts).encode("utf-8")).hexdigest()


def package_paths(archive: ZipFile) -> list[str]:
    """Return the OPF paths declared in container.xml in rendition order."""
    container = parse_xml(read_xml_member(archive, CONTAINER))
    return container.xpath(
        "/c:container/c:rootfiles/c:rootfile[@media-type='application/oebps-package+xml']/@full-path",
        namespaces={"c": "urn:oasis:names:tc:opendocument:xmlns:container"},
    )


def _spine_and_docs(
    archive: ZipFile,
    names: set[str],
    member_digests: dict[str, str],
    readings: dict[tuple[str, str, bool], tuple[str | None, list | None]],
    *,
    read_text: bool,
    read_links: bool,
) -> tuple[list, dict[str, str], dict[str, list], list[str]]:
    rootfiles = package_paths(archive)
    _require(bool(rootfiles), "No OPF package listed in container.xml")
    spines: list = []
    text_hashes: dict[str, str] = {}
    links: dict[str, list] = {}
    skipped: set[str] = set()
    for pkg in rootfiles:
        _require(pkg in names and not pkg.endswith("/"), f"Missing OPF package: {pkg}")
        root = parse_xml(read_xml_member(archive, pkg)).getroot()
        manifest = root.findall(f"{{{OPF}}}manifest/{{{OPF}}}item")
        id_to_member: dict[str, str | None] = {}
        xhtml_docs: set[str] = set()
        nav_docs: set[str] = set()
        for item in manifest:
            target = local_reference(pkg, item.get("href", ""))
            member = target[0] if target else None
            if item_id := item.get("id"):
                _require(item_id not in id_to_member, f"Duplicate OPF manifest id: {item_id!r}")
                id_to_member[item_id] = member
            if member and item.get("media-type") == "application/xhtml+xml":
                xhtml_docs.add(member)
                if "nav" in item.get("properties", "").split():
                    nav_docs.add(member)
        spine = root.find(f"{{{OPF}}}spine")
        if spine is None:
            raise ValueError(f"Missing spine in OPF package: {pkg}")
        itemrefs = spine.findall(f"{{{OPF}}}itemref")
        _require(bool(itemrefs), f"Empty spine in OPF package: {pkg}")
        seq = []
        for ref in itemrefs:
            idref = ref.get("idref", "")
            _require(bool(idref) and idref in id_to_member, f"Unresolved spine idref: {idref!r}")
            member = id_to_member[idref]
            if not member or member not in names:
                raise ValueError(f"Missing spine resource: {member!r}")
            linear = ref.get("linear", "yes")
            _require(linear in {"yes", "no"}, f"Invalid spine linear flag: {linear!r}")
            seq.append((member, linear))
        direction = spine.get("page-progression-direction", "default")
        spines.append((pkg, direction, seq))
        if not (read_text or read_links):
            continue
        legacy = root.get("version") == "2.0"
        for member, _ in seq:
            if member in text_hashes or member in links:
                continue
            if member not in xhtml_docs or member in nav_docs:
                skipped.add(member)
                continue
            key = (member, member_digests[member], legacy)
            if key not in readings:
                raw = read_xml_member(archive, member)
                document = parse_legacy_xhtml(raw) if legacy else parse_xml(raw)
                body = document.getroot().find(f"{{{XHTML}}}body")
                if body is None:
                    raise ValueError(f"Missing XHTML body: {member}")
                text_hash = _hash_reading_text(body) if read_text else None
                reading_links = (
                    [
                        (element.tag, attr, value)
                        for element in body.iter()
                        for attr, value in sorted(element.attrib.items())
                        if attr in {"id", "href", "src", XLINK_HREF} and value
                    ]
                    if read_links
                    else None
                )
                readings[key] = text_hash, reading_links
            text_hash, reading_links = readings[key]
            if text_hash is not None:
                text_hashes[member] = text_hash
            if reading_links is not None:
                links[member] = reading_links
    return spines, text_hashes, links, sorted(skipped)


def replace_members(
    source: Path,
    output: Path,
    replacements: dict[str, bytes],
    *,
    additions: dict[str, bytes] | None = None,
    removals: set[str] | None = None,
) -> dict:
    """Write a candidate with exact member changes. Use validate_edit for delivery."""
    report, _ = _replace_members(source, output, replacements, additions=additions, removals=removals)
    return report


def _replace_members(
    source: Path,
    output: Path,
    replacements: dict[str, bytes],
    *,
    additions: dict[str, bytes] | None = None,
    removals: set[str] | None = None,
) -> tuple[dict, tuple[ArchiveFingerprint, ArchiveFingerprint]]:
    _require(source.is_file(), "Source EPUB must be a regular file")
    _require(output.suffix.lower() == ".epub", "Output must have an .epub extension")
    _ensure_distinct_destination(source, output, "Output")
    _require(not output.exists(follow_symlinks=False), "Output file already exists; never overwrite an existing file")
    additions = additions or {}
    removals = removals or set()
    _require(bool(replacements or additions or removals), "Member changes must not be empty")
    _require(not (removals & replacements.keys()), "Cannot replace and remove the same member")

    with source.open("rb") as stream, ZipFile(stream) as archive:
        stream.seek(0)
        source_digest = file_digest(stream, "sha256").hexdigest()
        names = check_zip(archive, stream)
        for name, data in additions.items():
            _require(
                safe_member(name) and not name.endswith("/") and name not in names and name not in PROTECTION,
                f"Invalid new member: {name}",
            )
            _require(len(data) <= LIMIT_MEMBER, f"New member exceeds size limit: {name}")
        _require(removals <= names, "Removal target not in archive")
        _require(not (removals & ({CONTAINER, "mimetype"} | PROTECTION)), "Cannot remove container or protection entries")
        _require(not any(archive.getinfo(name).is_dir() for name in removals), "Cannot remove directory entries")
        added = {name: sha256(data).hexdigest() for name, data in additions.items()}
        protected = protection_entries(names)
        _require(not protected, f"Protected publication: {', '.join(protected)}")
        unknown = sorted(set(replacements) - names)
        _require(not unknown, f"Replacement target not in archive: {', '.join(unknown)}")
        dir_targets = sorted(name for name in replacements if archive.getinfo(name).is_dir())
        _require(not dir_targets, f"Cannot replace directory entries: {', '.join(dir_targets)}")
        _require("mimetype" not in replacements, "Replacing mimetype is not permitted")

        before: dict[str, str] = {}
        changed: dict[str, str] = {}
        for name, data in replacements.items():
            _require(len(data) <= LIMIT_MEMBER, f"Replacement exceeds size limit: {name}")
            with archive.open(name) as member:
                before[name] = file_digest(cast("ZipExtFile", member), "sha256").hexdigest()
            digest = sha256(data).hexdigest()
            if before[name] != digest:
                changed[name] = digest
        for name in removals:
            with archive.open(name) as member:
                before[name] = file_digest(cast("ZipExtFile", member), "sha256").hexdigest()
        _require(bool(changed or added or removals), "Replacement bytes match the source EPUB")

        with TemporaryDirectory(prefix=".bookrefine-", dir=output.parent) as tmp:
            staged = Path(tmp) / "candidate.epub"
            with ZipFile(staged, "x", compresslevel=EPUB_COMPRESSION_LEVEL) as out_zip:
                out_zip.comment = archive.comment
                for info in archive.infolist():
                    name = info.filename
                    if name in removals:
                        continue
                    entry = copy(info)
                    if entry.compress_type == ZIP_DEFLATED:
                        entry.compress_level = EPUB_COMPRESSION_LEVEL
                    if info.is_dir():
                        out_zip.writestr(entry, b"")
                    elif name in changed:
                        out_zip.writestr(entry, replacements[name])
                    else:
                        with archive.open(info) as src_member, out_zip.open(entry, "w") as dst_member:
                            digest = None if name in before else sha256()
                            while chunk := src_member.read(CHUNK_SIZE):
                                if digest is not None:
                                    digest.update(chunk)
                                dst_member.write(chunk)
                            if digest is not None:
                                before[name] = digest.hexdigest()
                for name, data in additions.items():
                    out_zip.writestr(name, data, compress_type=ZIP_DEFLATED)

            with staged.open("rb") as candidate, ZipFile(candidate) as out_zip:
                check_zip(out_zip, candidate)
                after = archive_hashes(out_zip)
            expected = {name: digest for name, digest in before.items() if name not in removals} | changed | added
            _require(after == expected, "Written archive members differ from requested replacements")

            staged.chmod(0o600)
            output_digest = sha256_file(staged)
            _require(sha256_file(source) == source_digest, "Source EPUB changed during editing")
            os.link(staged, output)

    report = {
        "source_sha256": source_digest,
        "output_sha256": output_digest,
        "changed": {name: {"before": before[name], "after": changed[name]} for name in sorted(changed)},
        "unchanged_entries": len(before) - len(changed) - len(removals),
        **({"added": added} if added else {}),
        **({"removed": {name: before[name] for name in sorted(removals)}} if removals else {}),
    }
    return report, (ArchiveFingerprint(source_digest, before), ArchiveFingerprint(output_digest, after))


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
    _verified: tuple[ArchiveFingerprint, ArchiveFingerprint] | None = None,
) -> dict:
    """Compare source and candidate EPUBs for file-member diffs, spine order, and spine XHTML reading-text hashes."""
    _require(source.is_file() and candidate.is_file(), "Source and candidate must be regular files")
    _require(not source.samefile(candidate), "Source and candidate must be different files")

    snapshots = []
    readings: dict[tuple[str, str, bool], tuple[str | None, list | None]] = {}
    for index, path in enumerate((source, candidate)):
        fingerprint = _verified[index] if _verified is not None else None
        with path.open("rb") as stream, ZipFile(stream) as archive:
            initial = os.fstat(stream.fileno())
            names = check_zip(archive, stream)
            members = fingerprint.members if fingerprint is not None else archive_hashes(archive)
            spines, texts, links, skipped = (
                _spine_and_docs(archive, names, members, readings, read_text=preserve_text, read_links=preserve_links)
                if preserve_spine or preserve_text or preserve_links
                else ([], {}, {}, [])
            )
            stream.seek(0)
            digest = file_digest(stream, "sha256").hexdigest()
            final = path.stat()
            _require(
                (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns, initial.st_ctime_ns)
                == (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns, final.st_ctime_ns),
                "EPUB changed during comparison",
            )
        if fingerprint is not None:
            _require(digest == fingerprint.digest, "EPUB changed after member verification")
        snapshots.append((digest, members, spines, texts, links, skipped))

    (
        (src_sha, src_mem, src_spine, src_text, src_links, src_skipped),
        (cand_sha, cand_mem, cand_spine, cand_text, cand_links, cand_skipped),
    ) = snapshots
    added = sorted(cand_mem.keys() - src_mem.keys())
    removed = sorted(src_mem.keys() - cand_mem.keys())
    shared = src_mem.keys() & cand_mem.keys()
    changed = sorted(name for name in shared if src_mem[name] != cand_mem[name])

    report: dict = {
        "source_sha256": src_sha,
        "candidate_sha256": cand_sha,
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged_entries": len(shared) - len(changed),
    }
    if preserve_spine:
        report["spine_unchanged"] = src_spine == cand_spine
        _require(report["spine_unchanged"], "Reading order or page progression changed")
    if preserve_text:
        report["inspected_reading_docs"] = sorted(src_text.keys() | cand_text.keys())
        report["skipped_reading_docs"] = sorted(set(src_skipped) | set(cand_skipped))
        _require(
            bool(src_text) and bool(cand_text),
            "No inspectable spine XHTML reading documents found for text fidelity check",
        )
        text_changes = sorted(m for m in src_text.keys() | cand_text.keys() if src_text.get(m) != cand_text.get(m))
        report["reading_text_changes"] = text_changes
        _require(not text_changes, f"Reading text or block structure changed in: {', '.join(text_changes)}")
    if preserve_links:
        link_changes = sorted(m for m in src_links.keys() | cand_links.keys() if src_links.get(m) != cand_links.get(m))
        report["reading_link_changes"] = link_changes
        _require(bool(src_links) and bool(cand_links), "No inspectable spine XHTML links")
        _require(not link_changes, f"Reading links or link targets changed in: {', '.join(link_changes)}")
    if expected_added is not None:
        _require(set(added) == expected_added, f"Added members {added} differ from expected {sorted(expected_added)}")
    if expected_removed is not None:
        _require(
            set(removed) == expected_removed,
            f"Removed members {removed} differ from expected {sorted(expected_removed)}",
        )
    if expected_changed is not None:
        if expected_added is None:
            _require(not added, f"Unexpected added members: {added}")
        if expected_removed is None:
            _require(not removed, f"Unexpected removed members: {removed}")
        _require(
            set(changed) == expected_changed,
            f"Changed members {changed} differ from authorized scope {sorted(expected_changed)}",
        )
    return report


def run_epubcheck(book: Path, report: Path, executable: str = "epubcheck") -> Diagnostics:
    """Run official EPUBCheck without overwriting inputs or existing files; publish report only when complete."""
    _require(book.is_file(), f"EPUB file does not exist: {book}")
    log_path = report.with_suffix(".log")
    _ensure_distinct_destination(book, report, "EPUBCheck report")
    _ensure_distinct_destination(book, log_path, "EPUBCheck log")
    _require(report.resolve() != log_path.resolve(), f"EPUBCheck report and log paths must be distinct: {report}")
    _require(not report.exists(follow_symlinks=False), f"EPUBCheck report already exists: {report}")
    _require(not log_path.exists(follow_symlinks=False), f"EPUBCheck log already exists: {log_path}")

    book_resolved = book.resolve()
    cwd = Path.cwd()
    relative_book = book_resolved.relative_to(cwd).as_posix() if book_resolved.is_relative_to(cwd) else None
    container_paths = {str(book_resolved), unquote(book_resolved.as_uri())}
    report.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".bookrefine-check-", dir=report.parent) as tmp:
        fresh = Path(tmp) / "result.json"
        with log_path.open("xb") as log_handle:
            try:
                proc = subprocess.Popen(
                    [
                        "/bin/sh",
                        "-c",
                        'ulimit -f "$1" || exit 125; shift; exec "$@"',
                        "epubcheck",
                        str(LIMIT_CHECK_OUTPUT // 1024),
                        executable,
                        "--maxOfEachMessage",
                        "unlimited",
                        "--json",
                        str(fresh),
                        str(book_resolved),
                    ],
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    env=process_environment(),
                )
            except OSError as exc:
                raise ValueError(f"Could not start EPUBCheck for {book}") from exc
            with proc:
                try:
                    status = proc.wait(timeout=EPUBCHECK_TIMEOUT)
                except subprocess.TimeoutExpired:
                    status = None
                finally:
                    with suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            capped = (
                status == -signal.SIGXFSZ
                or os.fstat(log_handle.fileno()).st_size >= LIMIT_CHECK_OUTPUT
                or (fresh.is_file() and fresh.stat().st_size >= LIMIT_CHECK_OUTPUT)
            )
        exceeded = f"EPUBCheck log or JSON report reached the file size limit for {book}"
        _require(not capped, exceeded)
        _require(status is not None, f"EPUBCheck timed out for {book}; see {log_path}")
        _require(status != 125, f"Could not apply EPUBCheck file size limits for {book}")
        _require(status in {0, 1} and fresh.is_file(), f"EPUBCheck did not complete for {book}")
        with fresh.open("rb") as handle:
            raw = handle.read(LIMIT_CHECK_OUTPUT + 1)
        _require(len(raw) < LIMIT_CHECK_OUTPUT, exceeded)
        try:
            data = json.loads(raw)
        except ValueError, RecursionError:
            raise ValueError(f"Invalid EPUBCheck JSON report for {book}") from None

        invalid = f"Invalid EPUBCheck report structure for {book}; see {log_path}"
        _require(isinstance(data, dict), invalid)
        checker, messages = data.get("checker"), data.get("messages")
        _require(isinstance(checker, dict) and isinstance(messages, list), invalid)
        path, version = checker.get("path"), checker.get("checkerVersion")
        _require(isinstance(path, str) and bool(path) and "\0" not in path, invalid)
        _require(isinstance(version, str) and bool(version.strip()), invalid)
        try:
            reported_book = Path(path).resolve()
        except OSError:
            raise ValueError(invalid) from None
        _require(reported_book == book_resolved, f"Unexpected EPUBCheck identity for {book}")

        severity_keys = {"FATAL": "nFatal", "ERROR": "nError", "WARNING": "nWarning"}
        _require(all(type(checker.get(key)) is int and checker[key] >= 0 for key in severity_keys.values()), invalid)
        groups: Counter = Counter()
        counts: Counter = Counter()
        for entry in messages:
            _require(isinstance(entry, dict) and isinstance(entry.get("severity"), str), invalid)
            severity = entry["severity"].upper()
            _require(severity in severity_keys or severity in {"INFO", "USAGE", "SUPPRESSED"}, invalid)
            if severity not in severity_keys:
                continue
            message_id, message = entry.get("ID"), entry.get("message")
            locations, additional = entry.get("locations"), entry.get("additionalLocations", 0)
            _require(isinstance(message_id, str) and isinstance(message, str) and isinstance(locations, list), invalid)
            _require(type(additional) is int and additional >= 0, invalid)
            _require(additional == 0, f"Truncated EPUBCheck report for {book}")
            groups[severity] += 1
            for loc in locations or [{}]:
                _require(isinstance(loc, dict), invalid)
                path, context = loc.get("path"), loc.get("context")
                _require(all(value is None or isinstance(value, str) for value in (path, context)), invalid)
                if path is not None:
                    decoded = unquote(path)
                    if decoded in container_paths or (
                        decoded.startswith("./") and posixpath.normpath(decoded) == relative_book
                    ):
                        path = "<container>"
                counts[(severity, message_id, message, path, context)] += 1
        _require(
            all(groups[s] == checker[k] for s, k in severity_keys.items()), f"Incomplete EPUBCheck report for {book}"
        )
        failed = bool(groups["FATAL"] or groups["ERROR"])
        _require(status == int(failed), "Unexpected EPUBCheck exit status")
        os.link(fresh, report)
    return Diagnostics(version, failed, counts)


def assert_no_new_diagnostics(before: Diagnostics, after: Diagnostics) -> None:
    """Reject any new EPUBCheck errors, warnings, or additional occurrences of existing diagnostics."""
    _require(before.version == after.version, "EPUBCheck version changed between runs")
    added = after.occurrences - before.occurrences
    _require(not added, f"New EPUBCheck diagnostics introduced: {len(added)} item(s)")


def validate_edit(
    source: Path,
    output: Path,
    report_dir: Path,
    phase: str,
    digest: str,
    replacements: dict[str, bytes],
    *,
    additions: dict[str, bytes] | None = None,
    removals: set[str] | None = None,
    allow_existing_diagnostics: bool = False,
    preserve_spine: bool = True,
    preserve_text: bool = True,
    preserve_links: bool = True,
) -> dict:
    """Validate exact member changes; relax fidelity only for explicitly authorized structural edits."""
    if output.suffix.lower() != ".epub" or output.exists(follow_symlinks=False):
        raise ValueError("Choose an unused .epub destination")
    with TemporaryDirectory(prefix=".bookrefine-edit-", dir=output.parent) as folder:
        candidate = Path(folder) / "candidate.epub"
        before = run_epubcheck(source, report_dir / "source.json")
        result, fingerprints = _replace_members(
            source, candidate, replacements, additions=additions, removals=removals
        )
        comparison = compare_epubs(
            source,
            candidate,
            expected_changed=set(result["changed"]),
            expected_added=set(additions or {}),
            expected_removed=set(removals or ()),
            preserve_spine=preserve_spine,
            preserve_text=preserve_text,
            preserve_links=preserve_links,
            _verified=fingerprints,
        )
        if comparison.get("skipped_reading_docs"):
            raise ValueError("Could not verify all spine documents")
        after = run_epubcheck(candidate, report_dir / f"{phase}.json")
        assert_no_new_diagnostics(before, after)
        if after.occurrences and (not allow_existing_diagnostics or phase == "migration"):
            raise ValueError(f"{phase.capitalize()} has residual EPUBCheck diagnostics; review reports before delivery")
        comparison["residual_diagnostics"] = sum(after.occurrences.values())
        comparison["fidelity_checks"] = {
            "spine": preserve_spine,
            "text": preserve_text,
            "links": preserve_links,
        }
        if result["source_sha256"] != digest or sha256_file(source) != digest:
            raise ValueError("Source EPUB changed during editing")
        if sha256_file(candidate) != result["output_sha256"]:
            raise ValueError("Candidate EPUB changed after member verification")
        output.hardlink_to(candidate)
    return comparison
