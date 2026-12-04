"""Metadata and cover edits using the shared EPUB validation workflow."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from lxml import etree

from . import epub_safe
from .epub_native import MAX_RESOURCE_BYTES, run_native
from .epub_package import PackageIndex
from .epub_safe import DC, OPF, CheckedPackage, local_target, required, serialize, set_modified, tag

METADATA_FIELDS = ("title", "creator", "language", "publisher", "description", "date")


def replace_cover(
    source: Path | CheckedPackage,
    output: Path,
    report_dir: Path,
    image: Path,
    *,
    allow_existing_diagnostics: bool = False,
) -> dict:
    if not image.is_file():
        raise ValueError("Supply a user-selected local cover image")
    with image.open("rb") as stream:
        data = stream.read(MAX_RESOURCE_BYTES + 1)
    if len(data) > MAX_RESOURCE_BYTES:
        raise ValueError("Image exceeds the safe input size limit")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    else:
        raise ValueError("Supply a JPEG or PNG cover")
    with epub_safe.checked_package(source, editing=True) as book:
        source, archive, package, root, digest = book
        root = deepcopy(root)
        assert digest is not None
        if root.get("version") != "3.0":
            raise ValueError("Migrate to EPUB 3 before editing")
        metadata = required(root, tag(OPF, "metadata"))
        covers = PackageIndex(root).with_property("cover-image")
        if len(covers) != 1:
            raise ValueError("Confirm the intended embedded cover before replacement")
        member, fragment = local_target(package, covers[0].href)
        if fragment:
            raise ValueError("Cover manifest reference must identify a whole image")
        if covers[0].media_type != mime:
            raise ValueError("Supply an image matching the existing cover media type")
        if archive.getinfo(member).file_size == len(data) and data == archive.read(member):
            if epub_safe.sha256_file(source) != digest:
                raise ValueError("Source EPUB changed during editing")
            return {"action": "keep"}
        set_modified(metadata)
        replacements = {member: data}
        updated_package = serialize(root)
        if archive.read(package) != updated_package:
            replacements[package] = updated_package
    with TemporaryDirectory(prefix="bookrefine-cover-") as folder:
        stage = Path(folder)
        (stage / "cover").write_bytes(data)
        result = run_native("raster", stage, {"cover": mime}, "cover")[0]
        if result.get("status") != "ok" or result.get("frame_count") != 1:
            raise ValueError("Cover decoding failed or image exceeds safe decoding limits")
    result = epub_safe.validate_edit(
        source, output, report_dir, "cover", digest, replacements, allow_existing_diagnostics=allow_existing_diagnostics
    )
    return {
        "action": "replace",
        "output": str(output),
        "candidate_sha256": result["candidate_sha256"],
        "residual_diagnostics": result["residual_diagnostics"],
    }


def edit_metadata(
    source: Path | CheckedPackage,
    output: Path,
    report_dir: Path,
    fields: dict[str, str],
    *,
    allow_existing_diagnostics: bool = False,
) -> dict:
    if not fields or not fields.keys() <= set(METADATA_FIELDS) or any(not value.strip() for value in fields.values()):
        raise ValueError("Supply verified, nonempty metadata fields")
    with epub_safe.checked_package(source, editing=True) as book:
        source, archive, package, root, digest = book
        root = deepcopy(root)
        assert digest is not None
        if root.get("version") != "3.0":
            raise ValueError("Migrate to EPUB 3 before editing")
        metadata = required(root, tag(OPF, "metadata"))
        changed = False
        for name, value in fields.items():
            nodes = metadata.findall(tag(DC, name))
            if len(nodes) > 1:
                raise ValueError(f"Multiple dc:{name} entries require an explicit scope")
            if nodes and nodes[0].text == value:
                continue
            node = nodes[0] if nodes else etree.SubElement(metadata, tag(DC, name))
            if len(node):
                raise ValueError(f"Review complex dc:{name} content before editing")
            node.text = value
            changed = True
        if not changed:
            if epub_safe.sha256_file(source) != digest:
                raise ValueError("Source EPUB changed during editing")
            return {"action": "keep"}
        set_modified(metadata)
        replacements = {package: serialize(root)}
    result = epub_safe.validate_edit(
        source,
        output,
        report_dir,
        "metadata",
        digest,
        replacements,
        allow_existing_diagnostics=allow_existing_diagnostics,
    )
    return {
        "action": "edit",
        "output": str(output),
        "candidate_sha256": result["candidate_sha256"],
        "residual_diagnostics": result["residual_diagnostics"],
    }
