from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree

from . import epub_safe
from .epub_native import MAX_RESOURCE_BYTES, VIEWPORT_WIDTHS, run_native
from .epub_package import PackageIndex
from .epub_safe import (
    EPUB,
    OPF,
    SVG,
    XHTML,
    CheckedPackage,
    check_file_identity,
    image_reference,
    local_reference,
    required,
    tag,
)

MAX_LAYOUT_MEMBERS = 12
MAX_PREVIEW_BYTES = 256 * 1024**2
IMAGE_ELEMENTS = (tag(XHTML, "img"), tag(SVG, "image"))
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


def stage_members(
    archive: ZipFile, root: Path, types: dict[str, str], *, priority: list[str] | None = None
) -> list[str]:
    skipped = []
    total = 0
    ranks = {member: rank for rank, member in enumerate(priority or [])}
    for member in sorted(types, key=lambda name: (ranks.get(name, len(ranks)), name)):
        info = archive.getinfo(member)
        if info.is_dir() or info.file_size > MAX_RESOURCE_BYTES or total + info.file_size > MAX_PREVIEW_BYTES:
            skipped.append(member)
            continue
        target = root / member
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as incoming, target.open("xb") as staged:
            copyfileobj(incoming, staged, length=epub_safe.CHUNK_SIZE)
        total += info.file_size
    for member in skipped:
        types.pop(member)
    return skipped


def _preview_document(archive: ZipFile, member: str) -> etree._Element | None:
    try:
        return epub_safe.parse_xml(epub_safe.read_xml_member(archive, member)).getroot()
    except ValueError, etree.XMLSyntaxError:
        return None


def identify_cover(
    archive: ZipFile,
    package: str,
    root: etree._Element,
    nav: str | None,
    cover_image: str | None,
    docs: set[str],
    fallback: str | None,
    parsed: dict[str, etree._Element | None],
) -> str | None:
    if not cover_image:
        return None
    candidates: list[str] = []
    if nav:
        parsed[nav] = _preview_document(archive, nav)
    if nav and (doc := parsed[nav]) is not None:
        for landmark in doc.iter(tag(XHTML, "nav")):
            if "landmarks" not in landmark.get(tag(EPUB, "type"), "").split():
                continue
            for link in landmark.iter(tag(XHTML, "a")):
                if "cover" in link.get(tag(EPUB, "type"), "").split():
                    target = local_reference(nav, link.get("href", ""))
                    if target is not None:
                        candidates.append(target[0])
    for ref in root.findall(f"{tag(OPF, 'guide')}/{tag(OPF, 'reference')}"):
        if ref.get("type") == "cover":
            target = local_reference(package, ref.get("href", ""))
            if target is not None:
                candidates.append(target[0])
    if fallback is not None:
        candidates.append(fallback)
    for member in dict.fromkeys(candidates):
        if member not in docs:
            continue
        doc = parsed[member] if member in parsed else _preview_document(archive, member)
        body = doc.find(tag(XHTML, "body")) if doc is not None else None
        if body is None or any(text.strip() for text in body.itertext()):
            continue
        images = [
            local_reference(member, href) for node in body.iter(*IMAGE_ELEMENTS) if (href := image_reference(node))
        ]
        if images == [(cover_image, "")]:
            parsed[member] = doc
            return member
    return None


def check_layout(source: Path | CheckedPackage, members: list[str]) -> dict:
    with epub_safe.checked_package(source) as book, TemporaryDirectory(prefix="bookrefine-layout-") as folder:
        path, archive, package, root, _, initial = book
        check_file_identity(path, initial, "Source EPUB changed before layout checks")
        if root.get("version") != "3.0":
            raise ValueError("Validate the EPUB 3 migration before checking layout")
        index = PackageIndex(root)
        metadata = required(root, tag(OPF, "metadata"))
        fixed_default = (
            metadata.findtext(f"{tag(OPF, 'meta')}[@property='rendition:layout']") or ""
        ).strip() == "pre-paginated"
        nav = None
        cover_image = None
        if len(index.with_property("nav")) > 1 or len(index.with_property("cover-image")) > 1:
            raise ValueError("Ambiguous navigation or cover-image declaration")
        docs = {}
        files = {}
        blocked = []
        for item in index.items:
            identifier = item.identifier
            kind = item.media_type
            if kind not in PREVIEW_TYPES:
                continue
            target = local_reference(package, item.href)
            if target is None:
                blocked.append(identifier)
                continue
            member, fragment = target
            if fragment or member.endswith("/"):
                blocked.append(identifier)
                continue
            if member in files:
                raise ValueError(f"Duplicate or conflicting manifest resource: {member}")
            files[member] = kind
            properties = item.properties
            if kind == "application/xhtml+xml":
                docs[identifier] = member
                if "nav" in properties:
                    nav = member
            if "cover-image" in properties:
                cover_image = member
        known = {info.filename for info in archive.infolist() if not info.is_dir()}
        refs = index.refs
        if not refs:
            raise ValueError("Empty spine in OPF package")
        first: str | None = None
        unsupported_spine: list[str] = []
        ordered: list[str] = []
        fixed: set[str] = set()
        for ref in refs:
            idref = ref.get("idref", "")
            member = docs.get(idref)
            linear = ref.get("linear", "yes")
            if linear not in {"yes", "no"}:
                raise ValueError("Invalid spine linear flag")
            if linear == "yes":
                if member is None or member not in known:
                    unsupported_spine.append(idref)
                if member is not None:
                    ordered.append(member)
            if member is not None:
                if first is None:
                    first = member
                properties = ref.get("properties", "").split()
                if "rendition:layout-pre-paginated" in properties or (
                    fixed_default and "rendition:layout-reflowable" not in properties
                ):
                    fixed.add(member)
        declared_docs = set(docs.values())
        parsed: dict[str, etree._Element | None] = {}
        cover = identify_cover(
            archive, package, root, nav if nav in known else None, cover_image, declared_docs & known, first, parsed
        )
        if cover is not None:
            ordered = [member for member in ordered if member != cover]
        ordered_set = set(ordered)
        if members:
            chosen = list(dict.fromkeys(members))
        else:
            default = [nav, ordered[0], ordered[len(ordered) // 2], ordered[-1]] if ordered else [nav]
            available_ordered = (ordered_set & known) - fixed
            if available_ordered:
                default.append(max(available_ordered, key=lambda name: (archive.getinfo(name).file_size, name)))
            for feature in ("svg", "mathml"):
                special = next(
                    (
                        docs[item.identifier]
                        for item in index.items
                        if feature in item.properties
                        and item.identifier in docs
                        and docs[item.identifier] in available_ordered
                    ),
                    None,
                )
                if special is not None:
                    default.append(special)
            chosen = list(dict.fromkeys(entry for entry in default if entry))
        selected = set(chosen)
        if not chosen or len(chosen) > MAX_LAYOUT_MEMBERS or not selected <= declared_docs:
            raise ValueError(f"Select up to {MAX_LAYOUT_MEMBERS} declared XHTML members")
        stage = Path(folder) / "epub"
        stage.mkdir()
        # Unselected XHTML pages are not rendering resources. Keep shared CSS,
        # fonts, SVG, and raster images as conservative dependency candidates.
        unavailable = []
        eligible = {}
        declared_raster = excluded = 0
        for member, kind in files.items():
            declared_raster += kind in RASTER_TYPES
            if member not in known:
                unavailable.append(member)
            elif kind == "application/xhtml+xml" and member not in selected:
                excluded += 1
            elif member not in fixed:
                eligible[member] = kind
        files = eligible
        # Prioritize directly referenced local images without assuming CSS or SVG
        # dependency analysis is exhaustive.
        direct_images: set[str] = set()
        for member in chosen:
            if member not in files:
                continue
            document = parsed.pop(member) if member in parsed else _preview_document(archive, member)
            if document is None or document.tag != tag(XHTML, "html") or document.find(tag(XHTML, "body")) is None:
                unavailable.append(member)
                files.pop(member)
                del document
                continue
            for href in map(image_reference, document.iter(*IMAGE_ELEMENTS)):
                if not href:
                    continue
                try:
                    target = local_reference(member, href)
                except ValueError:
                    continue
                if target is not None and files.get(target[0]) in RASTER_TYPES:
                    direct_images.add(target[0])
            del document
        parsed.clear()
        priority = [*chosen, *sorted(direct_images)]
        priority.extend(
            member for member in sorted(files) if files[member] not in RASTER_TYPES and member not in selected
        )
        if cover_image is not None:
            priority.append(cover_image)
        unavailable.extend(stage_members(archive, stage, files, priority=list(dict.fromkeys(priority))))
        check_file_identity(path, initial, "Source EPUB changed during preview staging")
        raster = {member: fmt for member, fmt in files.items() if fmt in RASTER_TYPES}
        cover_members = [cover_image] if cover_image is not None and cover_image in raster else []
        image_reports = run_native("raster", stage, raster, *cover_members)
        check_file_identity(path, initial, "Source EPUB changed during layout checks")
        image_issues = [item for item in image_reports if item["status"] != "ok"]
        for item in image_issues:
            files.pop(item["member"])
        if cover_image and cover_image not in files:
            unavailable.append(cover_image)
        skipped = sorted(set(chosen) & fixed)
        render = [member for member in chosen if member not in fixed and member in files]
        checks = run_native("layout", stage, files, *render) if render else []
        check_file_identity(path, initial, "Source EPUB changed during layout checks")
    for item in checks:
        if item.get("incomplete"):
            continue
        item["overflow"] = item.get("content_width", 0) > item.get("viewport_width", 0) + 1 or item.get(
            "viewport_escapes", False
        )
        item["missing_images"] = sum(not img["loaded"] for img in item.get("images", []))
    completed = sum(not row.get("incomplete", False) for row in checks)
    requested = len(VIEWPORT_WIDTHS) * len(chosen)
    incomplete_reasons = []
    if unsupported_spine:
        incomplete_reasons.append("unsupported_or_missing_spine")
    if skipped:
        incomplete_reasons.append("fixed_layout")
    if completed != requested:
        incomplete_reasons.append("missing_measurements")
    review_reasons = []
    if image_issues:
        review_reasons.append("image_issues")
    if unavailable:
        review_reasons.append("unavailable_resources")
    if blocked:
        review_reasons.append("blocked_manifest_resources")
    if any((row.get("overflow") and row["member"] != cover) or row.get("missing_images") for row in checks):
        review_reasons.append("layout_issues")
    status = "incomplete" if incomplete_reasons else "review" if review_reasons else "pass"
    return {
        "status": status,
        "incomplete_reasons": incomplete_reasons,
        "review_reasons": review_reasons,
        "checks": checks,
        "coverage": {
            "scope": "explicit" if members else "sampled",
            "selected_members": chosen,
            "linear_xhtml_members": len(ordered_set),
            "unselected_linear_members": len(ordered_set - selected),
            "unstaged_unselected_xhtml": excluded,
            "requested_measurements": requested,
            "completed_measurements": completed,
            "fixed_layout_members": sorted(fixed),
            "raster_members": declared_raster,
            "raster_checked": len(image_reports),
            "whole_book_layout_verified": False,
            "limitations": [
                "Sampled WebKit viewports do not reproduce Apple Books pagination.",
                "CSS background images and other non-element resources are not exhaustively measured.",
            ],
        },
        "apple_books": "not_run",
        "cover_page": cover,
        "skipped_fixed_layout": skipped,
        "unsupported_spine_ids": unsupported_spine,
        "image_issues": image_issues,
        "unavailable_members": sorted(set(unavailable)),
        "blocked_manifest_ids": blocked,
        "oversize_images": [item["member"] for item in image_issues if item["status"] == "image_limit"],
    }
