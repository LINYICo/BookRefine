import re
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

from lxml import etree

from . import epub_safe
from .epub_migrate import OPF, XHTML, local_target, required, serialize, set_modified, single_package, tag

COVER_MIN_SHORT_SIDE = 1400
IMAGE_MAX_PIXELS = 5_600_000
MAX_CANDIDATE_SIZE = 16 * 1024**2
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


def replace_cover(source: Path, output: Path, report_dir: Path, isbn: str, candidates: list[dict]) -> dict:
    plan = cover_plan(isbn, candidates, replace=True)
    if plan["action"] != "replace":
        return plan
    selected = plan["candidate"]
    if output.suffix.lower() != ".epub" or output.exists(follow_symlinks=False):
        raise ValueError("Choose an unused .epub destination")
    before_digest = epub_safe.sha256_file(source)
    with source.open("rb") as stream, ZipFile(stream) as archive:
        names = epub_safe.check_zip(archive, stream)
        if protected := epub_safe.protection_entries(names):
            raise ValueError(f"Protected publication: {protected}")
        package, root = single_package(archive)
        if root.get("version") != "3.0":
            raise ValueError("Migrate to EPUB 3 before replacing a cover")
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
    with TemporaryDirectory(prefix=".bookrefine-cover-", dir=output.parent) as stage:
        candidate = Path(stage) / "candidate.epub"
        before = epub_safe.run_epubcheck(source, report_dir / "source.json")
        comparison = epub_safe.replace_members(source, candidate, replacements)
        epub_safe.compare_epubs(
            source,
            candidate,
            expected_changed=set(replacements),
            preserve_spine=True,
            preserve_text=True,
            preserve_links=True,
        )
        after = epub_safe.run_epubcheck(candidate, report_dir / "cover.json")
        epub_safe.assert_no_new_diagnostics(before, after)
        if after.occurrences:
            raise ValueError("Cover candidate has residual EPUBCheck diagnostics")
        if comparison["source_sha256"] != before_digest or epub_safe.sha256_file(source) != before_digest:
            raise ValueError("Source EPUB changed during cover replacement")
        output.hardlink_to(candidate)
    return {**plan, "output": str(output)}


def review_ads(source: Path, *, qr: bool = False) -> dict:
    findings = []
    image_members: dict[str, set[str]] = {}
    unscanned_images: list[str] = []
    with source.open("rb") as stream, ZipFile(stream) as archive:
        names = epub_safe.check_zip(archive, stream)
        if protected := epub_safe.protection_entries(names):
            raise ValueError(f"Protected publication: {protected}")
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
                media = node.get("src") if node.tag == tag(XHTML, "img") else None
                if node.tag == tag("http://www.w3.org/2000/svg", "image"):
                    media = node.get("{http://www.w3.org/1999/xlink}href") or node.get("href")
                if media and not urlsplit(media).scheme and not media.startswith("//"):
                    image, _ = local_target(member, media)
                    image_members.setdefault(image, set()).add(member)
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
        if qr:
            with TemporaryDirectory(prefix="bookrefine-qr-") as tmp:
                stage = Path(tmp)
                scan_entries = {}
                if len(image_members) > 1000:
                    raise ValueError("QR review supports at most 1000 referenced images")
                for index, image in enumerate(sorted(image_members)):
                    if Path(image).suffix.lower() not in {".jpg", ".jpeg", ".png", ".gif"}:
                        unscanned_images.append(image)
                        continue
                    info = archive.getinfo(image)
                    with archive.open(info) as image_stream:
                        header = image_stream.read(epub_safe.CHUNK_SIZE)
                    dims = epub_safe.image_dimensions(header)
                    if info.file_size > MAX_CANDIDATE_SIZE or not dims or dims[0] * dims[1] > IMAGE_MAX_PIXELS:
                        unscanned_images.append(image)
                        continue
                    path = stage / f"{index}{Path(image).suffix.lower()}"
                    path.write_bytes(archive.read(info))
                    scan_entries[path.name] = image
                for finding in run_swift("qr", str(stage)):
                    image = scan_entries[finding["image"]]
                    qr_findings.append({**finding, "image": image, "documents": sorted(image_members[image])})
    qr_status = ("partial" if unscanned_images else "complete") if qr else "not_requested"
    return {
        "findings": findings,
        "qr_scan": qr_status,
        "qr_findings": qr_findings,
        "unscanned_images": unscanned_images,
    }


def run_swift(*args: str):
    import json

    script = Path(__file__).with_name("epub_preview.swift")
    try:
        result = subprocess.run(
            ["/usr/bin/xcrun", "swift", str(script), *args],
            check=True,
            text=True,
            capture_output=True,
            timeout=240,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("Native checks did not complete. Verify the macOS Swift toolchain and input files.") from error
    return json.loads(result.stdout)


def check_layout(source: Path, members: list[str]) -> dict:
    with (
        source.open("rb") as stream,
        ZipFile(stream) as archive,
        TemporaryDirectory(prefix="bookrefine-layout-") as folder,
    ):
        names = epub_safe.check_zip(archive, stream)
        if protected := epub_safe.protection_entries(names):
            raise ValueError(f"Protected publication: {protected}")
        package, root = single_package(archive)
        if root.get("version") != "3.0":
            raise ValueError("Validate the EPUB 3 migration before checking layout")
        manifest = required(root, tag(OPF, "manifest"))
        spine = required(root, tag(OPF, "spine"))
        cover = None
        nav = None
        cover_image = None
        docs = {}
        files = set()
        oversize = []
        preview_types = {
            "application/xhtml+xml",
            "text/css",
            "image/jpeg",
            "image/png",
            "image/gif",
            "image/svg+xml",
            "image/webp",
            "font/ttf",
            "font/otf",
            "font/woff",
            "font/woff2",
            "application/font-sfnt",
            "application/vnd.ms-opentype",
        }
        for item in manifest.findall(tag(OPF, "item")):
            kind = item.get("media-type")
            if kind not in preview_types:
                continue
            href = item.get("href", "")
            if urlsplit(href).scheme or href.startswith("//"):
                continue
            member, _ = local_target(package, href)
            files.add(member)
            properties = item.get("properties", "").split()
            if kind == "application/xhtml+xml":
                docs[item.get("id")] = member
                if "nav" in properties:
                    nav = member
            if "cover-image" in properties:
                cover_image = member
            if kind in {"image/jpeg", "image/png", "image/gif"}:
                with archive.open(member) as image:
                    dims = epub_safe.image_dimensions(image.read(epub_safe.CHUNK_SIZE))
                if dims and dims[0] * dims[1] > IMAGE_MAX_PIXELS:
                    oversize.append(member)
        if nav:
            nav_xml = epub_safe.parse_xml(epub_safe.read_xml_member(archive, nav))
            for link in nav_xml.iter(tag(XHTML, "a")):
                if link.get(tag("http://www.idpf.org/2007/ops", "type")) == "cover":
                    cover, _ = local_target(nav, link.get("href", ""))
                    break
        if cover is None:
            for ref in root.findall(f"{tag(OPF, 'guide')}/{tag(OPF, 'reference')}"):
                if ref.get("type") == "cover":
                    cover, _ = local_target(package, ref.get("href", ""))
                    break
        if cover is None and cover_image and cover_image in files:
            for member in docs.values():
                doc = epub_safe.parse_xml(epub_safe.read_xml_member(archive, member))
                for image in (*doc.iter(tag(XHTML, "img")), *doc.iter(tag("http://www.w3.org/2000/svg", "image"))):
                    href = image.get("src") or image.get("{http://www.w3.org/1999/xlink}href") or image.get("href")
                    if href and not urlsplit(href).scheme and not href.startswith("//"):
                        if local_target(member, href)[0] == cover_image:
                            cover = member
                            break
                if cover:
                    break
        ordered = [docs[ref.get("idref")] for ref in spine.findall(tag(OPF, "itemref")) if ref.get("idref") in docs]
        default = [cover, nav, ordered[0], ordered[len(ordered) // 2], ordered[-1]] if ordered else [cover, nav]
        chosen = list(dict.fromkeys(members or [entry for entry in default if entry]))
        if not chosen or len(chosen) > 12 or not set(chosen) <= set(docs.values()):
            raise ValueError("Select up to 12 declared XHTML members")
        if oversize:
            return {"status": "review", "oversize_images": oversize, "checks": [], "apple_books": "not_run"}
        stage = Path(folder) / "epub"
        stage.mkdir()
        for member in sorted(files):
            info = archive.getinfo(member)
            path = stage / member
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as incoming, path.open("xb") as staged:
                while data := incoming.read(epub_safe.CHUNK_SIZE):
                    staged.write(data)
        checks = run_swift("layout", str(stage), *chosen)
    for item in checks:
        if item.get("incomplete"):
            continue
        item["overflow"] = item["content_width"] > item["viewport_width"] + 1 or item["viewport_escapes"]
        item["missing_images"] = sum(not img["loaded"] for img in item["images"])
        item["cover_overflow"] = item["member"] == cover and item["content_height"] > item["viewport_height"] + 1
    status = "incomplete" if any(item.get("incomplete") for item in checks) else "pass"
    if status == "pass" and any(
        item["overflow"] or item["missing_images"] or item["cover_overflow"] for item in checks
    ):
        status = "review"
    return {"status": status, "checks": checks, "apple_books": "not_run"}
