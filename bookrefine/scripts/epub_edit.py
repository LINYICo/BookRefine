"""Metadata and cover edits using the shared EPUB validation workflow."""

import posixpath
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from lxml import etree

from . import epub_safe
from .cli_support import CommandError
from .epub_native import MAX_RESOURCE_BYTES, run_native
from .epub_package import METADATA_FIELDS, PackageIndex
from .epub_paths import _unused_name
from .epub_safe import DC, OPF, CheckedPackage, local_target, required, serialize, set_modified, tag


def _edit_package(
    source: Path | CheckedPackage,
    output: Path,
    report_dir: Path,
    phase: str,
    action: str,
    change: Callable[
        [CheckedPackage, etree._Element, etree._Element], tuple[dict[str, bytes], dict[str, bytes]] | None
    ],
    allow_existing_diagnostics: bool,
) -> dict:
    with epub_safe.checked_package(source, editing=True) as book:
        _, _, package, root, digest, _ = book
        assert digest is not None
        if root.get("version") != "3.0":
            raise CommandError("Migrate to EPUB 3 before editing", "UNSUPPORTED_EPUB")
        root = deepcopy(root)
        metadata = required(root, tag(OPF, "metadata"))
        changes = change(book, root, metadata)
        if changes is None:
            epub_safe.verify_file(book.source, digest, "Source EPUB changed during editing", identity=book.identity)
            return {"action": "keep"}
        replacements, additions = changes
        set_modified(metadata)
        replacements[package] = serialize(root)
        result = epub_safe.validate_edit(
            book,
            output,
            report_dir,
            phase,
            digest,
            replacements,
            additions=additions,
            allow_existing_diagnostics=allow_existing_diagnostics,
        )
    return {
        "action": action,
        "output": str(output),
        "candidate_sha256": result["candidate_sha256"],
        **{key: result[key] for key in ("structure_checked", "fidelity_checks", "residual_diagnostics")},
    }


def replace_cover(
    source: Path | CheckedPackage,
    output: Path,
    report_dir: Path,
    image: Path,
    *,
    allow_existing_diagnostics: bool = False,
) -> dict:
    if not image.is_file():
        raise CommandError("Supply a verified local cover image", "INPUT_UNAVAILABLE")
    with image.open("rb") as stream:
        data = stream.read(MAX_RESOURCE_BYTES + 1)
    if len(data) > MAX_RESOURCE_BYTES:
        raise CommandError("Image exceeds the safe input size limit", "INVALID_IMAGE")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime, suffix = "image/png", ".png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime, suffix = "image/jpeg", ".jpg"
    else:
        raise CommandError("Supply a JPEG or PNG cover", "INVALID_IMAGE")

    def change(
        book: CheckedPackage, root: etree._Element, metadata: etree._Element
    ) -> tuple[dict[str, bytes], dict[str, bytes]] | None:
        index = PackageIndex(root)
        covers = index.with_property("cover-image")
        if len(covers) > 1 or (not covers and metadata.find(f"{tag(OPF, 'meta')}[@name='cover']") is not None):
            raise CommandError("Confirm the intended embedded cover before replacement", "REVIEW_REQUIRED")
        if covers:
            member, fragment = local_target(book.member, covers[0].href)
            if fragment or member in {book.member, epub_safe.CONTAINER, "mimetype"} or member.endswith("/"):
                raise ValueError("Cover manifest reference must identify a whole image")
            if covers[0].media_type != mime:
                raise CommandError("Supply an image matching the existing cover media type", "INVALID_IMAGE")
            try:
                info = book.archive.getinfo(member)
            except KeyError:
                raise CommandError(
                    "The declared cover resource is missing. Review the manifest.", "REVIEW_REQUIRED"
                ) from None
            if info.file_size == len(data) and data == book.archive.read(info):
                return None
        else:
            folder = posixpath.dirname(book.member)
            prefix = f"{folder}/" if folder else ""
            used_names = {
                name[len(prefix) :].partition("/")[0].casefold()
                for name in book.archive.namelist()
                if name.startswith(prefix)
            }
            filename = _unused_name("bookrefine-cover", used_names, suffix)
            member = prefix + filename
            used_ids = {value for node in root.iter() if (value := node.get("id"))}
            etree.SubElement(
                index.manifest,
                tag(OPF, "item"),
                id=_unused_name("bookrefine-cover", used_ids),
                href=filename,
                properties="cover-image",
                **{"media-type": mime},
            )
        with TemporaryDirectory(prefix="bookrefine-cover-") as folder:
            stage = Path(folder)
            (stage / "cover").write_bytes(data)
            result = run_native("raster", stage, {"cover": mime}, "cover")[0]
            if result.get("status") != "ok" or result.get("frame_count") != 1:
                raise CommandError("Cover decoding failed or image exceeds safe decoding limits", "INVALID_IMAGE")
        return ({member: data}, {}) if covers else ({}, {member: data})

    return _edit_package(source, output, report_dir, "cover", "replace", change, allow_existing_diagnostics)


def edit_metadata(
    source: Path | CheckedPackage,
    output: Path,
    report_dir: Path,
    fields: dict[str, str],
    *,
    allow_existing_diagnostics: bool = False,
) -> dict:
    if not fields or not fields.keys() <= set(METADATA_FIELDS) or any(not value.strip() for value in fields.values()):
        raise CommandError("Supply verified, nonempty metadata fields", "INVALID_ARGUMENTS")

    def change(
        _book: CheckedPackage, _root: etree._Element, metadata: etree._Element
    ) -> tuple[dict[str, bytes], dict[str, bytes]] | None:
        changed = False
        for name, value in fields.items():
            nodes = metadata.findall(tag(DC, name))
            if len(nodes) > 1:
                raise CommandError(f"Multiple dc:{name} entries require an explicit scope", "REVIEW_REQUIRED")
            if nodes and nodes[0].text == value:
                continue
            node = nodes[0] if nodes else etree.SubElement(metadata, tag(DC, name))
            if len(node):
                raise CommandError(f"Review complex dc:{name} content before editing", "REVIEW_REQUIRED")
            node.text = value
            changed = True
        return ({}, {}) if changed else None

    return _edit_package(source, output, report_dir, "metadata", "edit", change, allow_existing_diagnostics)
