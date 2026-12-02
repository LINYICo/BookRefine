import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from lxml import etree

from . import epub_safe
from .epub_safe import (
    DC,
    EPUB,
    OPF,
    XHTML,
    image_reference,
    local_reference,
    local_target,
    required,
    serialize,
    set_modified,
    single_package,
    tag,
)

COVER_MIN_SHORT_SIDE = 1400
IMAGE_MAX_PIXELS = 5_600_000
MAX_CANDIDATE_SIZE = 16 * 1024**2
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
PROMOTION = re.compile(
    r"扫码关注|扫描二维码|扫一扫|微信公众号|领取(?:更多|免费)|更多(?:免费)?(?:电子书|好书)|"
    r"(?:z-library|z-lib\.sk|1lib\.sk|epubor|free (?:ebooks|downloads))",
    re.I,
)
PROMO_HOST = re.compile(r"(?:^|\.)(?:z-library\.[a-z.]+|z-lib\.[a-z.]+|1lib\.[a-z.]+|epubor\.com)$", re.I)


def normalize_isbn(value: str) -> str:
    cleaned = re.sub(r"[\s-]+", "", value)
    if not re.fullmatch(r"(?:978|979)[0-9]{10}", cleaned):
        raise ValueError("Supply the verified ISBN-13 for this edition")
    if sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(cleaned)) % 10:
        raise ValueError("ISBN-13 checksum mismatch")
    return cleaned


def edition_isbn(value: str) -> str | None:
    value = re.sub(r"^(?:urn:isbn:|ISBN(?:-1[03])?\s*[:：]?\s*)", "", value.strip(), flags=re.I)
    value = re.sub(r"[\s\-‐‑–]+", "", value.upper())
    if re.fullmatch(r"[0-9]{9}[0-9X]", value):
        checksum = sum((10 - index) * (10 if digit == "X" else int(digit)) for index, digit in enumerate(value))
        if checksum % 11:
            return None
        stem = "978" + value[:9]
        check = -sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(stem)) % 10
        value = f"{stem}{check}"
    try:
        return normalize_isbn(value)
    except ValueError:
        return None


def verify_target_edition(
    archive: ZipFile, package: str, root: etree._Element, isbn: str, copyright_member: str | None
) -> None:
    metadata = required(root, tag(OPF, "metadata"))
    identifiers = {
        number
        for element in metadata.findall(tag(DC, "identifier"))
        if (number := edition_isbn(element.text or "")) is not None
    }
    if identifiers and identifiers != {isbn}:
        raise ValueError("Target EPUB declares a different or ambiguous edition ISBN")
    if identifiers and copyright_member is None:
        return
    if copyright_member is None:
        raise ValueError("Target EPUB has no edition ISBN. Supply its verified copyright-page member")
    manifest = required(root, tag(OPF, "manifest"))
    spine = required(root, tag(OPF, "spine"))
    reading_order = {ref.get("idref") for ref in spine.findall(tag(OPF, "itemref"))}
    attached = any(
        item.get("media-type") == "application/xhtml+xml"
        and item.get("id") in reading_order
        and local_reference(package, item.get("href", "")) == (copyright_member, "")
        for item in manifest.findall(tag(OPF, "item"))
    )
    if not attached:
        raise ValueError("Copyright page must be an XHTML member in the target EPUB spine")
    doc = epub_safe.parse_xml(epub_safe.read_xml_member(archive, copyright_member)).getroot()
    body = required(doc, tag(XHTML, "body"))
    labelled = re.findall(
        r"(?<![A-Za-z])ISBN(?:-1[03])?\s*[:：]?\s*((?:97[89](?:[ \-‐‑–]?[0-9]){10}|[0-9](?:[ \-‐‑–]?[0-9]){8}[ \-‐‑–]?[0-9X]))(?![0-9X])",
        " ".join(body.xpath(".//text()[not(ancestor::*[local-name()='script' or local-name()='style' or @hidden])]")),
        flags=re.I,
    )
    observed = {number for value in labelled if (number := edition_isbn(value)) is not None}
    if observed != {isbn}:
        raise ValueError("Target copyright page has no matching unambiguous ISBN")


def metadata_review(isbn: str, primary: dict, reference: dict) -> dict:
    isbn = normalize_isbn(isbn)
    fields = ("title", "author", "translator", "publisher", "publishTime")
    sources = {}
    for name, record in (("weread", primary), ("publication", reference)):
        if record:
            if normalize_isbn(str(record.get("isbn", ""))) != isbn:
                raise ValueError(f"{name} describes a different ISBN")
            sources[name] = {key: record[key] for key in fields if record.get(key)}
    conflicts = {}
    for field in fields:
        first = sources.get("weread", {}).get(field)
        second = sources.get("publication", {}).get(field)
        if first and second and str(first).removesuffix(" 00:00:00") != str(second).removesuffix(" 00:00:00"):
            conflicts[field] = {"weread": first, "publication": second}
    return {"isbn": isbn, "sources": sources, "review_conflicts": conflicts}


def image_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return ""


def cover_plan(isbn: str, candidates: list[dict], *, replace: bool) -> dict:
    if not replace:
        return {"action": "keep", "reason": "Cover replacement was not requested"}
    isbn = normalize_isbn(isbn)
    rejected = []
    selected = []
    for candidate in candidates:
        source = candidate.get("source")
        if source not in {"weread", "search"}:
            raise ValueError("Candidate source must be weread or search")
        catalog = urlsplit(str(candidate.get("catalog", "")))
        reason = None
        if catalog.scheme != "https" or not catalog.hostname or catalog.username or catalog.password:
            reason = "Missing verified HTTPS catalog"
        else:
            try:
                matched = normalize_isbn(str(candidate.get("isbn", ""))) == isbn
            except ValueError:
                matched = False
            if not matched or candidate.get("edition_verified") is not True:
                reason = "Edition or cover artwork not verified"
        if reason is None:
            path = Path(candidate["image"])
            if not path.is_file() or path.stat().st_size > MAX_CANDIDATE_SIZE:
                reason = "Image unavailable or too large"
            else:
                with path.open("rb") as stream:
                    data = stream.read(MAX_CANDIDATE_SIZE + 1)
                dims = epub_safe.image_dimensions(data)
                if not image_type(data) or dims is None or len(data) > MAX_CANDIDATE_SIZE:
                    reason = "Expected a bounded JPEG or PNG image"
                elif min(dims) < COVER_MIN_SHORT_SIDE or dims[0] * dims[1] > IMAGE_MAX_PIXELS:
                    reason = "Native dimensions do not meet cover requirements"
                elif not decoded_cover(data, image_type(data), dims):
                    reason = "Image decoding failed or the cover contains multiple frames"
                else:
                    selected.append(
                        {
                            **candidate,
                            "dimensions": dims,
                            "media_type": image_type(data),
                            "sha256": sha256(data).hexdigest(),
                        }
                    )
        if reason:
            rejected.append({"source": source, "reason": reason})
    if selected:
        best = max(selected, key=lambda item: (item["source"] == "weread", min(item["dimensions"])))
        return {"action": "replace", "isbn": isbn, "candidate": best, "rejected": rejected}
    return {
        "action": "keep" if any(item.get("source") == "search" for item in candidates) else "search",
        "isbn": isbn,
        "rejected": rejected,
    }


def replace_cover(
    source: Path,
    output: Path,
    report_dir: Path,
    isbn: str,
    candidates: list[dict],
    *,
    copyright_member: str | None = None,
) -> dict:
    isbn = normalize_isbn(isbn)
    if output.suffix.lower() != ".epub" or output.exists(follow_symlinks=False):
        raise ValueError("Choose an unused .epub destination")
    if not source.is_file():
        raise ValueError("Source EPUB must be a regular file")
    before_digest = epub_safe.sha256_file(source)
    with epub_safe.checked_epub(source) as archive:
        package, root = single_package(archive)
        if root.get("version") != "3.0":
            raise ValueError("Migrate to EPUB 3 before replacing a cover")
        verify_target_edition(archive, package, root, isbn, copyright_member)
        plan = cover_plan(isbn, candidates, replace=True)
        if plan["action"] != "replace":
            return plan
        selected = plan["candidate"]
        metadata = required(root, tag(OPF, "metadata"))
        manifest = required(root, tag(OPF, "manifest"))
        existing = [item for item in manifest if "cover-image" in item.get("properties", "").split()]
        if len(existing) != 1:
            raise ValueError("Confirm the intended embedded cover before replacement")
        member, _ = local_target(package, existing[0].get("href", ""))
        if existing[0].get("media-type") != selected["media_type"]:
            raise ValueError(
                "Convert the verified image to the existing cover format at native dimensions and recheck it"
            )
        with Path(selected["image"]).open("rb") as stream:
            data = stream.read(MAX_CANDIDATE_SIZE + 1)
        if (
            len(data) > MAX_CANDIDATE_SIZE
            or image_type(data) != selected["media_type"]
            or epub_safe.image_dimensions(data) != selected["dimensions"]
            or sha256(data).hexdigest() != selected["sha256"]
        ):
            raise ValueError("Cover image changed during verification")
        if data == archive.read(member):
            return {**plan, "action": "keep", "reason": "The embedded cover already matches"}
        set_modified(metadata)
        replacements = {member: data}
        new_opf = serialize(root)
        if archive.read(package) != new_opf:
            replacements[package] = new_opf
    epub_safe.validate_edit(source, output, report_dir, "cover", before_digest, replacements)
    return {**plan, "output": str(output)}


def review_ads(source: Path, *, qr: bool = False) -> dict:
    findings = []
    image_members: dict[str, set[str]] = {}
    unscanned_images: list[str] = []
    with epub_safe.checked_epub(source) as archive:
        package, root = single_package(archive)
        manifest = required(root, tag(OPF, "manifest"))
        spine = required(root, tag(OPF, "spine"))
        itemrefs = spine.findall(tag(OPF, "itemref"))
        positions = {ref.get("idref"): index for index, ref in enumerate(itemrefs, 1)}
        for item in manifest.findall(tag(OPF, "item")):
            if item.get("media-type") != "application/xhtml+xml":
                continue
            member, _ = local_target(package, item.get("href", ""))
            raw = epub_safe.read_xml_member(archive, member)
            document = epub_safe.parse_legacy_xhtml(raw) if root.get("version") == "2.0" else epub_safe.parse_xml(raw)
            body = required(document.getroot(), tag(XHTML, "body"))
            position = positions.get(item.get("id"))
            signals = []
            for node in body.iter():
                if not isinstance(node.tag, str):
                    continue
                media = image_reference(node)
                if qr and media and (target := local_reference(member, media)):
                    image_members.setdefault(target[0], set()).add(member)
                href = node.get("href", "")
                host = urlsplit(href).hostname or ""
                if PROMO_HOST.search(host) and len(signals) < 12:
                    signals.append({"kind": "distributor-link", "value": host})
                local = etree.QName(node).localname
                if len(signals) >= 12 or local not in {"p", "h1", "h2", "h3", "li", "img", "div"}:
                    continue
                if local in {"li", "div"} and any(
                    child.tag in {tag(XHTML, "p"), tag(XHTML, "div"), tag(XHTML, "li")} for child in node
                ):
                    continue
                fragment = (node.get("alt") or "") if local == "img" else "".join(node.itertext())
                if match := PROMOTION.search(fragment):
                    signals.append(
                        {
                            "kind": "promotion-text",
                            "value": fragment[max(0, match.start() - 35) : match.end() + 45].strip(),
                        }
                    )
            if signals:
                findings.append({"member": member, "spine_position": position, "signals": signals})
        qr_findings = []
        if qr and image_members:
            with TemporaryDirectory(prefix="bookrefine-qr-") as tmp:
                stage = Path(tmp)
                if len(image_members) > 1000:
                    raise ValueError("QR review supports at most 1000 referenced images")
                declared = {}
                for item in manifest.findall(tag(OPF, "item")):
                    if (target := local_reference(package, item.get("href", ""))) and target[0] in image_members:
                        declared[target[0]] = item.get("media-type", "")
                types = {
                    member: declared[member]
                    for member in image_members
                    if declared.get(member) in RASTER_TYPES and member in archive.namelist()
                }
                unscanned_images.extend(sorted(image_members.keys() - types.keys()))
                unscanned_images.extend(stage_members(archive, stage, types))
                for finding in run_native("qr", stage, types):
                    image = finding["member"]
                    if finding["status"] != "ok":
                        unscanned_images.append(image)
                    elif finding["qr_count"]:
                        qr_findings.append(
                            {
                                "image": image,
                                "qr_count": finding["qr_count"],
                                "hosts": finding["hosts"],
                                "documents": sorted(image_members[image]),
                            }
                        )
    qr_status = ("partial" if unscanned_images else "complete") if qr else "not_requested"
    return {
        "findings": findings,
        "qr_scan": qr_status,
        "qr_findings": qr_findings,
        "unscanned_images": unscanned_images,
    }


def stage_members(archive: ZipFile, root: Path, types: dict[str, str]) -> list[str]:
    skipped = []
    total = 0
    for member in sorted(types):
        info = archive.getinfo(member)
        if info.file_size > MAX_CANDIDATE_SIZE or total + info.file_size > MAX_PREVIEW_BYTES:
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


def run_native(mode: str, stage: Path, types: dict[str, str], *members: str) -> list[dict]:
    if not types:
        return []
    script = Path(__file__).with_name("epub_preview.swift")
    with TemporaryDirectory(prefix="bookrefine-native-") as folder:
        manifest = Path(folder) / "types.json"
        report = Path(folder) / "result.json"
        manifest.write_text(json.dumps(types), encoding="utf-8")
        try:
            subprocess.run(
                ["/usr/bin/xcrun", "swift", str(script), mode, str(stage), str(manifest), str(report), *members],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=240,
            )
            with report.open("rb") as result:
                data = result.read(MAX_CANDIDATE_SIZE + 1)
            if len(data) > MAX_CANDIDATE_SIZE:
                raise ValueError("Native EPUB report exceeds the size limit")
            records = json.loads(data)
            if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
                raise ValueError("Native EPUB report must contain an array of result objects")
            return records
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            raise ValueError(
                "Native checks did not complete. Verify the macOS Swift toolchain and input files."
            ) from error


def decoded_cover(data: bytes, mime: str, dims: tuple[int, int]) -> bool:
    with TemporaryDirectory(prefix="bookrefine-image-") as folder:
        root = Path(folder)
        member = "cover-image"
        (root / member).write_bytes(data)
        result = run_native("raster", root, {member: mime})[0]
    return result["status"] == "ok" and result["dimensions"] == list(dims) and result["frame_count"] == 1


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
            for element in doc.iter():
                if (href := image_reference(element)) and local_reference(member, href) == (cover_image, ""):
                    return member
    return None


def check_layout(source: Path, members: list[str]) -> dict:
    with epub_safe.checked_epub(source) as archive, TemporaryDirectory(prefix="bookrefine-layout-") as folder:
        package, root = single_package(archive)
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
        for item in manifest.findall(tag(OPF, "item")):
            kind = item.get("media-type", "")
            if kind not in PREVIEW_TYPES:
                continue
            target = local_reference(package, item.get("href", ""))
            if target is None:
                blocked.append(item.get("id", ""))
                continue
            member = target[0]
            if member in files and files[member] != kind:
                raise ValueError(f"Conflicting media types for EPUB member: {member}")
            files[member] = kind
            properties = item.get("properties", "").split()
            if kind == "application/xhtml+xml":
                docs[item.get("id")] = member
                if "nav" in properties:
                    nav = member
            if "cover-image" in properties:
                cover_image = member
        cover = identify_cover(archive, package, root, nav, cover_image, docs)
        refs = spine.findall(tag(OPF, "itemref"))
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
        default = [cover, nav, ordered[0], ordered[len(ordered) // 2], ordered[-1]] if ordered else [cover, nav]
        chosen = list(dict.fromkeys(members or [entry for entry in default if entry]))
        if not chosen or len(chosen) > 12 or not set(chosen) <= set(docs.values()):
            raise ValueError("Select up to 12 declared XHTML members")
        stage = Path(folder) / "epub"
        stage.mkdir()
        known = set(archive.namelist())
        unavailable = sorted(files.keys() - known)
        for member in unavailable:
            files.pop(member)
        unavailable.extend(stage_members(archive, stage, files))
        image_reports = run_native(
            "raster", stage, {member: fmt for member, fmt in files.items() if fmt in RASTER_TYPES}
        )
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
        item["overflow"] = item["content_width"] > item["viewport_width"] + 1 or item["viewport_escapes"]
        item["missing_images"] = sum(not img["loaded"] for img in item["images"])
        item["cover_overflow"] = item["member"] == cover and item["content_height"] > item["viewport_height"] + 1
    status = (
        "incomplete"
        if skipped or len(checks) != 2 * len(chosen) or any(row.get("incomplete") for row in checks)
        else "pass"
    )
    if status == "pass" and (
        image_issues
        or unavailable
        or blocked
        or any(row["overflow"] or row["missing_images"] or row["cover_overflow"] for row in checks)
    ):
        status = "review"
    return {
        "status": status,
        "checks": checks,
        "apple_books": "not_run",
        "cover_page": cover,
        "skipped_fixed_layout": skipped,
        "image_issues": image_issues,
        "unavailable_members": unavailable,
        "blocked_manifest_ids": blocked,
        "oversize_images": [item["member"] for item in image_issues if item["status"] == "image_limit"],
    }
