import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, NotRequired, TypedDict, cast, overload
from zipfile import ZipFile

from lxml import etree

from . import epub_safe
from .epub_safe import (
    DC,
    EPUB,
    OPF,
    XHTML,
    CheckedPackage,
    image_reference,
    local_reference,
    local_target,
    required,
    serialize,
    set_modified,
    tag,
)
from .native import native_binary, native_environment

PREVIEW_PROTOCOL_VERSION = 1
VIEWPORT_WIDTHS = (390, 900)
VIEWPORT_HEIGHT = 780
MAX_LAYOUT_MEMBERS = 12
MAX_RESOURCE_BYTES = 16 * 1024**2
MAX_REPORT_BYTES = 16 * 1024**2
MAX_PREVIEW_BYTES = 256 * 1024**2
RASTER_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
PREVIEW_TYPES = RASTER_TYPES | {
    "application/xhtml+xml",
    "text/css",
    "image/svg+xml",
    "font/ttf",
    "font/otf",
    "font/woff",
    "font/woff2",
    "application/font-sfnt",
    "application/vnd.ms-opentype",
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
    with TemporaryDirectory(prefix="bookrefine-cover-") as folder:
        stage = Path(folder)
        (stage / "cover").write_bytes(data)
        result = run_native("raster", stage, {"cover": mime}, "cover")[0]
        if result.get("status") != "ok" or result.get("frame_count") != 1:
            raise ValueError("Cover decoding failed or image exceeds safe decoding limits")
    with epub_safe.checked_package(source, editing=True) as book:
        source, archive, package, root, digest = book
        assert digest is not None
        if root.get("version") != "3.0":
            raise ValueError("Migrate to EPUB 3 before editing")
        metadata = required(root, tag(OPF, "metadata"))
        manifest = required(root, tag(OPF, "manifest"))
        covers = [item for item in manifest if "cover-image" in item.get("properties", "").split()]
        if len(covers) != 1:
            raise ValueError("Confirm the intended embedded cover before replacement")
        member, _ = local_target(package, covers[0].get("href", ""))
        if covers[0].get("media-type") != mime:
            raise ValueError("Supply an image matching the existing cover media type")
        if archive.getinfo(member).file_size == len(data) and data == archive.read(member):
            return {"action": "keep"}
        set_modified(metadata)
        replacements = {member: data}
        updated_package = serialize(root)
        if archive.read(package) != updated_package:
            replacements[package] = updated_package
    result = epub_safe.validate_edit(
        source, output, report_dir, "cover", digest, replacements, allow_existing_diagnostics=allow_existing_diagnostics
    )
    return {"action": "replace", "output": str(output), "residual_diagnostics": result["residual_diagnostics"]}


def edit_metadata(
    source: Path | CheckedPackage,
    output: Path,
    report_dir: Path,
    fields: dict[str, str],
    *,
    allow_existing_diagnostics: bool = False,
) -> dict:
    allowed = {"title", "creator", "language", "publisher", "description", "date"}
    if not fields or not fields.keys() <= allowed or any(not value.strip() for value in fields.values()):
        raise ValueError("Supply verified, nonempty metadata fields")
    with epub_safe.checked_package(source, editing=True) as book:
        source, archive, package, root, digest = book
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
    return {"action": "edit", "output": str(output), "residual_diagnostics": result["residual_diagnostics"]}


def stage_members(archive: ZipFile, root: Path, types: dict[str, str]) -> list[str]:
    skipped = []
    total = 0
    for member in sorted(types):
        info = archive.getinfo(member)
        if info.is_dir() or info.file_size > MAX_RESOURCE_BYTES or total + info.file_size > MAX_PREVIEW_BYTES:
            skipped.append(member)
            continue
        target = root / member
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as incoming, target.open("xb") as staged:
            while data := incoming.read(epub_safe.CHUNK_SIZE):
                staged.write(data)
        total += info.file_size
    for member in skipped:
        types.pop(member)
    return skipped


class RasterReport(TypedDict):
    member: str
    status: Literal["ok", "invalid_image", "image_limit"]
    dimensions: NotRequired[list[int]]
    frame_count: NotRequired[int]


class ImageMeasurement(TypedDict):
    loaded: bool
    width: int
    height: int


class LayoutReport(TypedDict):
    member: str
    width: int
    incomplete: NotRequired[bool]
    viewport_width: NotRequired[int]
    content_width: NotRequired[int]
    viewport_height: NotRequired[int]
    content_height: NotRequired[int]
    viewport_escapes: NotRequired[bool]
    images: NotRequired[list[ImageMeasurement]]
    overflow: NotRequired[bool]
    missing_images: NotRequired[int]


def valid_size(value: object) -> bool:
    return type(value) is int and value >= 0


def validate_native_report(mode: str, records: object, types: dict[str, str], members: tuple[str, ...]) -> None:
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ValueError("Native EPUB report must contain an array of result objects")
    if mode == "raster":
        if (
            len(records) != len(types)
            or any(not isinstance(row.get("member"), str) for row in records)
            or {row["member"] for row in records} != set(types)
        ):
            raise ValueError("Native image report does not match the requested resources")
        for row in records:
            if row.get("status") not in ("ok", "invalid_image", "image_limit"):
                raise ValueError("Invalid native image status")
            if row["status"] == "ok":
                dimensions = row.get("dimensions")
                count = row.get("frame_count")
                if (
                    not isinstance(dimensions, list)
                    or len(dimensions) != 2
                    or not all(type(v) is int and v > 0 for v in dimensions)
                    or type(count) is not int
                    or not 1 <= count <= 60
                ):
                    raise ValueError("Invalid native image measurement")
        return
    expected = [(member, width) for member in members for width in VIEWPORT_WIDTHS]
    if [(row.get("member"), row.get("width")) for row in records] != expected:
        raise ValueError("Native layout report does not match the requested pages")
    for row in records:
        if "incomplete" in row and type(row["incomplete"]) is not bool:
            raise ValueError("Invalid native layout status")
        if row.get("incomplete") is True:
            continue
        if (
            not all(
                valid_size(row.get(key))
                for key in ("viewport_width", "content_width", "viewport_height", "content_height")
            )
            or row["viewport_width"] == 0
            or row["viewport_height"] != VIEWPORT_HEIGHT
            or row["viewport_width"] > row["width"]
            or type(row.get("viewport_escapes")) is not bool
            or not isinstance(row.get("images"), list)
            or len(row["images"]) > 512
            or any(
                not isinstance(image, dict)
                or type(image.get("loaded")) is not bool
                or not valid_size(image.get("width"))
                or not valid_size(image.get("height"))
                for image in row["images"]
            )
        ):
            raise ValueError("Invalid native layout measurement")


@overload
def run_native(mode: Literal["raster"], stage: Path, types: dict[str, str], *members: str) -> list[RasterReport]: ...


@overload
def run_native(mode: Literal["layout"], stage: Path, types: dict[str, str], *members: str) -> list[LayoutReport]: ...


def run_native(
    mode: Literal["raster", "layout"], stage: Path, types: dict[str, str], *members: str
) -> list[RasterReport] | list[LayoutReport]:
    if not types:
        return []
    script = Path(__file__).with_name("epub_preview.swift")
    with TemporaryDirectory(prefix="bookrefine-native-") as folder:
        manifest = Path(folder) / "request.json"
        report = Path(folder) / "result.json"
        request = {"version": PREVIEW_PROTOCOL_VERSION, "mode": mode, "types": types, "members": members}
        if mode == "layout":
            request["viewport"] = {"widths": VIEWPORT_WIDTHS, "height": VIEWPORT_HEIGHT}
        manifest.write_text(json.dumps(request), encoding="utf-8")
        try:
            subprocess.run(
                [str(native_binary(script)), str(stage), str(manifest), str(report)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=native_environment(),
                timeout=240,
            )
            with report.open("rb") as result:
                data = result.read(MAX_REPORT_BYTES + 1)
            if len(data) > MAX_REPORT_BYTES:
                raise ValueError("Native EPUB report exceeds the size limit")
            records = json.loads(data)
            validate_native_report(mode, records, types, members)
            return cast("list[RasterReport] | list[LayoutReport]", records)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            raise ValueError(
                "Native checks did not complete. Verify the macOS Swift toolchain and input files."
            ) from error


def identify_cover(
    archive: ZipFile, package: str, root: etree._Element, nav: str | None, cover_image: str | None, docs: dict
) -> str | None:
    if nav:
        doc = epub_safe.parse_xml(epub_safe.read_xml_member(archive, nav))
        for link in doc.iter(tag(XHTML, "a")):
            if "cover" in link.get(tag(EPUB, "type"), "").split():
                member, _ = local_target(nav, link.get("href", ""))
                if member in docs.values():
                    return member
    for ref in root.findall(f"{tag(OPF, 'guide')}/{tag(OPF, 'reference')}"):
        if ref.get("type") == "cover":
            member, _ = local_target(package, ref.get("href", ""))
            if member in docs.values():
                return member
    if cover_image:
        for member in docs.values():
            doc = epub_safe.parse_xml(epub_safe.read_xml_member(archive, member))
            body = required(doc.getroot(), tag(XHTML, "body"))
            if "".join(body.itertext()).strip():
                continue
            images = [local_reference(member, href) for node in body.iter() if (href := image_reference(node))]
            if images == [(cover_image, "")]:
                return member
    return None


def check_layout(source: Path | CheckedPackage, members: list[str]) -> dict:
    with epub_safe.checked_package(source) as book, TemporaryDirectory(prefix="bookrefine-layout-") as folder:
        _, archive, package, root, _ = book
        if root.get("version") != "3.0":
            raise ValueError("Validate the EPUB 3 migration before checking layout")
        manifest = required(root, tag(OPF, "manifest"))
        spine = required(root, tag(OPF, "spine"))
        metadata = required(root, tag(OPF, "metadata"))
        fixed_default = (
            metadata.findtext(f"{tag(OPF, 'meta')}[@property='rendition:layout']") or ""
        ).strip() == "pre-paginated"
        nav = None
        cover_image = None
        docs = {}
        files = {}
        blocked = []
        seen_ids: set[str] = set()
        for item in manifest.findall(tag(OPF, "item")):
            identifier = item.get("id", "")
            if not identifier or identifier in seen_ids:
                raise ValueError("Missing or duplicate OPF manifest identifier")
            seen_ids.add(identifier)
            kind = item.get("media-type", "")
            if kind not in PREVIEW_TYPES:
                continue
            target = local_reference(package, item.get("href", ""))
            if target is None:
                blocked.append(item.get("id", ""))
                continue
            member, fragment = target
            if fragment or member.endswith("/"):
                blocked.append(item.get("id", ""))
                continue
            if member in files and files[member] != kind:
                raise ValueError(f"Conflicting media types for EPUB member: {member}")
            files[member] = kind
            properties = item.get("properties", "").split()
            if kind == "application/xhtml+xml":
                docs[identifier] = member
                if "nav" in properties:
                    nav = member
            if "cover-image" in properties:
                cover_image = member
        known = set(archive.namelist())
        cover = identify_cover(
            archive,
            package,
            root,
            nav if nav in known else None,
            cover_image,
            {key: member for key, member in docs.items() if member in known},
        )
        refs = spine.findall(tag(OPF, "itemref"))
        unsupported_spine = [
            ref.get("idref", "") for ref in refs if ref.get("idref") not in docs and ref.get("linear") != "no"
        ]
        ordered = [docs[ref.get("idref")] for ref in refs if ref.get("idref") in docs and ref.get("linear") != "no"]
        fixed = {
            docs[ref.get("idref")]
            for ref in refs
            if ref.get("idref") in docs
            and (
                "rendition:layout-pre-paginated" in ref.get("properties", "").split()
                or (fixed_default and "rendition:layout-reflowable" not in ref.get("properties", "").split())
            )
        }
        ordered = [member for member in ordered if member != cover]
        default = [nav, ordered[0], ordered[len(ordered) // 2], ordered[-1]] if ordered else [nav]
        chosen = list(dict.fromkeys(members or [entry for entry in default if entry]))
        if not chosen or len(chosen) > MAX_LAYOUT_MEMBERS or not set(chosen) <= set(docs.values()):
            raise ValueError(f"Select up to {MAX_LAYOUT_MEMBERS} declared XHTML members")
        stage = Path(folder) / "epub"
        stage.mkdir()
        unavailable = sorted(files.keys() - known)
        for member in unavailable:
            files.pop(member)
        unavailable.extend(stage_members(archive, stage, files))
        raster = {member: fmt for member, fmt in files.items() if fmt in RASTER_TYPES}
        cover_members = [cover_image] if cover_image is not None and cover_image in raster else []
        image_reports = run_native("raster", stage, raster, *cover_members)
        image_issues = [item for item in image_reports if item["status"] != "ok"]
        for item in image_issues:
            files.pop(item["member"])
        if cover_image:
            if cover_image not in files:
                unavailable = sorted(set(unavailable) | {cover_image})
        skipped = sorted(set(chosen) & fixed)
        render = [member for member in chosen if member not in fixed and member in files]
        checks = run_native("layout", stage, files, *render) if render else []
    for item in checks:
        if item.get("incomplete"):
            continue
        item["overflow"] = item.get("content_width", 0) > item.get("viewport_width", 0) + 1 or item.get(
            "viewport_escapes", False
        )
        item["missing_images"] = sum(not img["loaded"] for img in item.get("images", []))
    incomplete = (
        unsupported_spine
        or skipped
        or len(checks) != len(VIEWPORT_WIDTHS) * len(chosen)
        or any(row.get("incomplete") for row in checks)
    )
    status = "incomplete" if incomplete else "pass"
    if status == "pass" and (
        image_issues
        or unavailable
        or blocked
        or any((row.get("overflow") and row["member"] != cover) or row.get("missing_images") for row in checks)
    ):
        status = "review"
    return {
        "status": status,
        "checks": checks,
        "apple_books": "not_run",
        "cover_page": cover,
        "skipped_fixed_layout": skipped,
        "unsupported_spine_ids": unsupported_spine,
        "image_issues": image_issues,
        "unavailable_members": unavailable,
        "blocked_manifest_ids": blocked,
        "oversize_images": [item["member"] for item in image_issues if item["status"] == "image_limit"],
    }
