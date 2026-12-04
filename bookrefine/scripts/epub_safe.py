"""Deterministic safety, surgical ZIP replacement, fidelity checks, and EPUBCheck diff helpers."""

import json
import os
import posixpath
import re
import stat
import struct
from bisect import bisect_left
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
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

from .epub_package import OPF, PackageIndex
from .epub_paths import _ensure_distinct_destination, _require, check_portable_paths
from .epub_text import _hash_reading_links, _hash_reading_text
from .epubcheck import Diagnostics, assert_no_new_diagnostics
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
LIMIT_MEMBER = 256 * 1024**2
LIMIT_TOTAL = 2 * 1024**3
LIMIT_XML = 16 * 1024**2
LIMIT_CHECK_OUTPUT = 16 * 1024**2
EPUBCHECK_TIMEOUT = 180
CHUNK_SIZE = 1024**2
EPUB_COMPRESSION_LEVEL = 3


class ArchiveFingerprint(NamedTuple):
    digest: str
    members: dict[str, str]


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
    readings: dict[tuple[str, str, bool], tuple[str | None, str | None]],
    *,
    read_text: bool,
    read_links: bool,
) -> tuple[list, dict[str, str], dict[str, str], list[str]]:
    rootfiles = package_paths(archive)
    _require(bool(rootfiles), "No OPF package listed in container.xml")
    spines: list = []
    text_hashes: dict[str, str] = {}
    links: dict[str, str] = {}
    skipped: set[str] = set()
    for pkg in rootfiles:
        _require(pkg in names and not pkg.endswith("/"), f"Missing OPF package: {pkg}")
        root = parse_xml(read_xml_member(archive, pkg)).getroot()
        index = PackageIndex(root)
        id_to_member: dict[str, str | None] = {}
        xhtml_docs: set[str] = set()
        nav_docs: set[str] = set()
        for item in index.items:
            target = local_reference(pkg, item.href)
            member = target[0] if target else None
            id_to_member[item.identifier] = member
            if member and item.media_type == "application/xhtml+xml":
                xhtml_docs.add(member)
                if "nav" in item.properties:
                    nav_docs.add(member)
        spine = index.spine
        itemrefs = index.refs
        _require(bool(itemrefs), f"Empty spine in OPF package: {pkg}")
        seq = []
        for ref in itemrefs:
            idref = ref.get("idref", "")
            _require(bool(idref) and idref in id_to_member, f"Unresolved spine idref: {idref!r}")
            member = id_to_member[idref]
            if not member or member not in member_digests:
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
                reading_links = _hash_reading_links(body) if read_links else None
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
    expected_source_version: str | None = None,
    expected_output_version: str | None = None,
    expected_source_digest: str | None = None,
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
        if expected_source_digest is not None:
            _require(source_digest == expected_source_digest, "Source EPUB changed before editing")
        names = check_zip(archive, stream)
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
        added = {name: sha256(data).hexdigest() for name, data in additions.items()}
        protected = protection_entries(names)
        _require(not protected, f"Protected publication: {', '.join(protected)}")
        if expected_source_version is not None:
            _require(
                single_package(archive)[1].get("version") == expected_source_version,
                f"Expected EPUB {expected_source_version} source; migrate EPUB 2 before editing",
            )
        unknown = sorted(set(replacements) - names)
        _require(not unknown, f"Replacement target not in archive: {', '.join(unknown)}")
        dir_targets = sorted(name for name in replacements if archive.getinfo(name).is_dir())
        _require(not dir_targets, f"Cannot replace directory entries: {', '.join(dir_targets)}")
        _require("mimetype" not in replacements, "Replacing mimetype is not permitted")
        final_names = (names - removals) | additions.keys()
        _require(len(final_names) <= 50_000, "Candidate ZIP entry count exceeds limit")
        check_portable_paths(final_names)
        expanded_size = sum(
            len(replacements[info.filename]) if info.filename in replacements else info.file_size
            for info in archive.infolist()
            if info.filename not in removals
        ) + sum(map(len, additions.values()))
        _require(expanded_size <= LIMIT_TOTAL, "Candidate ZIP expanded size exceeds limit")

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
                if expected_output_version is not None:
                    _require(
                        single_package(out_zip)[1].get("version") == expected_output_version,
                        f"Expected EPUB {expected_output_version} candidate",
                    )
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
    _check_structure: bool = False,
) -> dict:
    """Compare source and candidate EPUBs for file-member diffs, spine order, and spine XHTML reading-text hashes."""
    _require(source.is_file() and candidate.is_file(), "Source and candidate must be regular files")
    _require(not source.samefile(candidate), "Source and candidate must be different files")

    snapshots = []
    readings: dict[tuple[str, str, bool], tuple[str | None, str | None]] = {}
    for index, path in enumerate((source, candidate)):
        fingerprint = _verified[index] if _verified is not None else None
        with path.open("rb") as stream, ZipFile(stream) as archive:
            initial = os.fstat(stream.fileno())
            names = check_zip(archive, stream)
            stream.seek(0)
            digest = file_digest(stream, "sha256").hexdigest()
            if fingerprint is not None:
                _require(digest == fingerprint.digest, "EPUB changed after member verification")
            members = fingerprint.members if fingerprint is not None else archive_hashes(archive)
            spines, texts, links, skipped = (
                _spine_and_docs(archive, names, members, readings, read_text=preserve_text, read_links=preserve_links)
                if _check_structure or preserve_spine or preserve_text or preserve_links
                else ([], {}, {}, [])
            )
            final = path.stat()
            _require(
                (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns, initial.st_ctime_ns)
                == (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns, final.st_ctime_ns),
                "EPUB changed during comparison",
            )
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
    if preserve_text or preserve_links:
        report["skipped_reading_docs"] = sorted(set(src_skipped) | set(cand_skipped))
    if preserve_text:
        report["inspected_reading_docs"] = sorted(src_text.keys() | cand_text.keys())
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
    return _run_epubcheck(book, report, executable, max_output=LIMIT_CHECK_OUTPUT, timeout=EPUBCHECK_TIMEOUT)


class _VerifiedValidation(NamedTuple):
    digest: str
    report: Path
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


def _source_diagnostics(source: Path, report_dir: Path, digest: str) -> Diagnostics:
    session = _validation_session.get()
    cached = session.get(source.resolve()) if session is not None else None
    if cached is None or cached.digest != digest:
        return run_epubcheck(source, report_dir / "source.json")
    if sha256_file(source) != digest:
        raise ValueError("Source EPUB changed after validation")
    report_dir.mkdir(parents=True, exist_ok=True)
    if any((report_dir / name).exists(follow_symlinks=False) for name in ("source.json", "source.log")):
        raise ValueError("Choose unused EPUBCheck report paths")
    with (report_dir / "source-reused.json").open("x", encoding="utf-8") as report:
        json.dump(
            {
                "source_sha256": digest,
                "checker_version": cached.diagnostics.version,
                "report": str(cached.report.resolve()),
            },
            report,
            indent=2,
        )
        report.write("\n")
    return cached.diagnostics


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
    if not re.fullmatch(r"[a-z][a-z0-9-]*", phase) or phase in {"source", "source-reused"}:
        raise ValueError("Invalid validation phase")
    if phase in {"migration", "metadata", "cover"} and not (preserve_spine and preserve_text and preserve_links):
        raise ValueError("Migration, metadata, and cover edits require all fidelity checks")
    with TemporaryDirectory(prefix=".bookrefine-edit-", dir=output.parent) as folder:
        candidate = Path(folder) / "candidate.epub"
        result, fingerprints = _replace_members(
            source,
            candidate,
            replacements,
            additions=additions,
            removals=removals,
            expected_source_version="2.0" if phase == "migration" else "3.0",
            expected_output_version="3.0",
            expected_source_digest=digest,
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
            _check_structure=True,
        )
        if comparison.get("skipped_reading_docs"):
            raise ValueError("Could not verify all spine documents")
        before = _source_diagnostics(source, report_dir, digest)
        candidate_report = report_dir / f"{phase}.json"
        after = run_epubcheck(candidate, candidate_report)
        assert_no_new_diagnostics(before, after)
        if after.occurrences and (not allow_existing_diagnostics or phase == "migration"):
            raise ValueError(f"{phase.capitalize()} has residual EPUBCheck diagnostics; review reports before delivery")
        comparison["residual_diagnostics"] = sum(after.occurrences.values())
        comparison["structure_checked"] = True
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
        session = _validation_session.get()
        if session is not None:
            session[output.resolve()] = _VerifiedValidation(result["output_sha256"], candidate_report, after)
    return comparison
