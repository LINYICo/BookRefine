import posixpath
import re
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, unquote, urlsplit
from zipfile import ZipFile

from lxml import etree

from . import epub_safe

OPF = epub_safe.OPF
XHTML = epub_safe.XHTML
DC = "http://purl.org/dc/elements/1.1/"
NCX = "http://www.daisy.org/z3986/2005/ncx/"
EPUB = "http://www.idpf.org/2007/ops"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
SVG = "http://www.w3.org/2000/svg"
MATHML = "http://www.w3.org/1998/Math/MathML"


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
        raise ValueError("Multiple modification timestamps require review")
    entry = entries[0] if entries else etree.SubElement(metadata, tag(OPF, "meta"), property="dcterms:modified")
    entry.text = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def single_package(archive: ZipFile) -> tuple[str, etree._Element]:
    paths = epub_safe.package_paths(archive)
    if len(paths) != 1:
        raise ValueError("Expected a single OPF package")
    return paths[0], epub_safe.parse_xml(epub_safe.read_xml_member(archive, paths[0])).getroot()


def local_target(base: str, href: str) -> tuple[str, str]:
    url = urlsplit(href)
    path = unquote(url.path, errors="strict")
    if url.scheme or url.netloc or url.query or path.startswith("/") or not href:
        raise ValueError("Expected a local EPUB reference")
    member = posixpath.normpath(posixpath.join(posixpath.dirname(base), path)) if path else base
    if not epub_safe.safe_member(member):
        raise ValueError("EPUB reference escapes the archive")
    return member, unquote(url.fragment, errors="strict")


def relative_target(base: str, target: tuple[str, str]) -> str:
    member, fragment = target
    href = quote(posixpath.relpath(member, posixpath.dirname(base) or "."), safe="/")
    return f"{href}#{quote(fragment)}" if fragment else href


def serialize(root: etree._Element, *, html: bool = False) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="utf-8", doctype="<!DOCTYPE html>" if html else None)


def migrate_metadata(root: etree._Element, metadata: etree._Element) -> None:
    used_ids = {element.get("id") for element in root.iter() if element.get("id")}
    for index, element in enumerate(list(metadata), 1):
        if not isinstance(element.tag, str) or etree.QName(element).namespace != DC:
            continue
        local = etree.QName(element).localname
        labels = [("file-as", "file-as", None), ("role", "role", "marc:relators")]
        if local == "identifier":
            labels = [("scheme", "identifier-type", None)]
        if local == "date":
            labels = [("event", "dcterms:type", None)]
        for legacy, prop, scheme in labels:
            old = element.attrib.pop(tag(OPF, legacy), None)
            if not old:
                continue
            if prop == "dcterms:type" and old == "publication":
                continue
            if local not in {"creator", "contributor", "identifier", "date"}:
                if local == "publisher" and prop == "file-as":
                    continue
                raise ValueError(f"Review legacy metadata attribute {legacy} on {local}")
            element_id = element.get("id")
            if not element_id:
                element_id = f"bookrefine-metadata-{index}"
                while element_id in used_ids:
                    element_id += "-ref"
                element.set("id", element_id)
                used_ids.add(element_id)
            ref = etree.SubElement(metadata, tag(OPF, "meta"), property=prop, refines=f"#{element_id}")
            if scheme:
                ref.set("scheme", scheme)
            ref.text = old
    set_modified(metadata)


def navigation(ncx, ncx_path, nav_path, documents, uid, language, guide):
    root = etree.Element(tag(XHTML, "html"), nsmap={None: XHTML, "epub": EPUB})
    root.set("lang", language)
    root.set(XML_LANG, language)
    heading = "目录" if language.lower().split("-")[0] == "zh" else "Contents"
    etree.SubElement(etree.SubElement(root, tag(XHTML, "head")), tag(XHTML, "title")).text = heading
    body = etree.SubElement(root, tag(XHTML, "body"))
    toc = etree.SubElement(body, tag(XHTML, "nav"), {tag(EPUB, "type"): "toc"})
    etree.SubElement(toc, tag(XHTML, "h1")).text = heading
    head = required(ncx, tag(NCX, "head"))
    identities = head.findall(f"{tag(NCX, 'meta')}[@name='dtb:uid']")
    if len(identities) > 1:
        raise ValueError("Multiple NCX identifiers require review")
    identity = identities[0] if identities else etree.SubElement(head, tag(NCX, "meta"), name="dtb:uid")
    identity.set("content", uid)
    labels = {}
    order = {}

    def checked_target(base, href):
        member, fragment = local_target(base, href)
        if member not in documents:
            raise ValueError(f"Navigation target is not an XHTML member: {member}")
        if fragment and len(documents[member].xpath("//*[@id=$fragment]", fragment=fragment)) != 1:
            raise ValueError(f"Missing or ambiguous navigation fragment: {member}#{fragment}")
        return member, fragment

    def add_points(source, parent):
        points = source.findall(tag(NCX, "navPoint"))
        if not points:
            return
        listing = etree.SubElement(parent, tag(XHTML, "ol"))
        for point in points:
            label = required(point, f"{tag(NCX, 'navLabel')}/{tag(NCX, 'text')}").text
            if not label or not label.strip():
                raise ValueError("Empty NCX label requires review")
            href = required(point, tag(NCX, "content")).get("src", "")
            target = checked_target(ncx_path, href)
            point.set("playOrder", str(order.setdefault(target, len(order) + 1)))
            labels.setdefault(target[0], label)
            entry = etree.SubElement(listing, tag(XHTML, "li"))
            etree.SubElement(entry, tag(XHTML, "a"), href=relative_target(nav_path, target)).text = label
            add_points(point, entry)

    add_points(required(ncx, tag(NCX, "navMap")), toc)
    if not len(toc.findall(tag(XHTML, "ol"))):
        raise ValueError("NCX has no navigation points")
    pages = list(ncx.iter(tag(NCX, "pageTarget")))
    if pages:
        page_nav = etree.SubElement(body, tag(XHTML, "nav"), {tag(EPUB, "type"): "page-list", "hidden": "hidden"})
        listing = etree.SubElement(page_nav, tag(XHTML, "ol"))
        for page in pages:
            label = page.findtext(f"{tag(NCX, 'navLabel')}/{tag(NCX, 'text')}") or page.get("value")
            if not label:
                raise ValueError("Missing NCX page label")
            target = checked_target(ncx_path, required(page, tag(NCX, "content")).get("src", ""))
            li = etree.SubElement(listing, tag(XHTML, "li"))
            etree.SubElement(li, tag(XHTML, "a"), href=relative_target(nav_path, target)).text = label
    for point in (*pages, *ncx.iter(tag(NCX, "navTarget"))):
        target = checked_target(ncx_path, required(point, tag(NCX, "content")).get("src", ""))
        if point.get("playOrder") is not None:
            point.set("playOrder", str(order.setdefault(target, len(order) + 1)))
    if guide:
        landmarks = etree.SubElement(body, tag(XHTML, "nav"), {tag(EPUB, "type"): "landmarks", "hidden": "hidden"})
        listing = etree.SubElement(landmarks, tag(XHTML, "ol"))
        for role, label, target in guide:
            checked_target(nav_path, relative_target(nav_path, target))
            li = etree.SubElement(listing, tag(XHTML, "li"))
            etree.SubElement(
                li, tag(XHTML, "a"), {tag(EPUB, "type"): role, "href": relative_target(nav_path, target)}
            ).text = label
    return serialize(root, html=True), labels


def migrate_epub2(source: Path, output: Path, report_dir: Path) -> dict:
    if not source.is_file() or output.suffix.lower() != ".epub" or output.exists(follow_symlinks=False):
        raise ValueError("Choose a readable source and an unused .epub destination")
    source_digest = epub_safe.sha256_file(source)
    replacements = {}
    with source.open("rb") as stream, ZipFile(stream) as archive:
        names = epub_safe.check_zip(archive, stream)
        if protected := epub_safe.protection_entries(names):
            raise ValueError(f"Protected publication: {protected}")
        package, root = single_package(archive)
        if root.get("version") != "2.0":
            raise ValueError("Migration expects an EPUB 2 package")
        metadata = required(root, tag(OPF, "metadata"))
        title = required(metadata, tag(DC, "title")).text or ""
        language = required(metadata, tag(DC, "language")).text or ""
        identifier = [
            entry
            for entry in metadata.findall(tag(DC, "identifier"))
            if entry.get("id") == root.get("unique-identifier")
        ]
        uid = identifier[0].text or "" if len(identifier) == 1 and root.get("unique-identifier") else ""
        if not all(value.strip() for value in (title, language, uid)):
            raise ValueError("Missing publication title, language, or identifier")
        manifest = required(root, tag(OPF, "manifest"))
        spine = required(root, tag(OPF, "spine"))
        items = manifest.findall(tag(OPF, "item"))
        by_id = {item.get("id"): item for item in items}
        if len(by_id) != len(items) or not spine.get("toc") or spine.get("toc") not in by_id:
            raise ValueError("Missing or ambiguous NCX manifest item")
        ncx_item = by_id[spine.get("toc")]
        ncx_path, _ = local_target(package, ncx_item.get("href", ""))
        ncx = epub_safe.parse_xml(epub_safe.read_xml_member(archive, ncx_path)).getroot()
        original_ncx = serialize(ncx)
        nav_path = posixpath.join(posixpath.dirname(package), "bookrefine-nav.xhtml")
        while nav_path in names:
            nav_path = nav_path.removesuffix(".xhtml") + "-new.xhtml"
        nav_id = "bookrefine-nav"
        while any(element.get("id") == nav_id for element in root.iter()):
            nav_id += "-new"
        cover_meta = metadata.findall(f"{tag(OPF, 'meta')}[@name='cover']")
        if len(cover_meta) > 1:
            raise ValueError("Multiple EPUB 2 cover declarations require review")
        if cover_meta:
            cover_item = by_id.get(cover_meta[0].get("content"))
            if cover_item is None:
                raise ValueError("Missing embedded cover image")
            cover_item.set("properties", "cover-image")
        guide = []
        cover_page = None
        legacy_guide = root.find(tag(OPF, "guide"))
        if legacy_guide is not None:
            roles = {"text": "bodymatter", "toc": "toc", "cover": "cover", "copyright-page": "copyright-page"}
            for ref in legacy_guide.findall(tag(OPF, "reference")):
                if (role := roles.get(ref.get("type", ""))) is not None:
                    target = local_target(package, ref.get("href", ""))
                    guide.append((role, ref.get("title") or role, target))
                    if role == "cover":
                        cover_page = target[0]
        tours = root.find(tag(OPF, "tours"))
        if tours is not None:
            if len(tours):
                raise ValueError("Review legacy tours before migrating this book")
            root.remove(tours)

        documents = {}
        for item in items:
            media = item.get("media-type")
            if media not in {"application/xhtml+xml", "text/css"}:
                continue
            member, _ = local_target(package, item.get("href", ""))
            if media == "text/css":
                original = archive.read(member)
                repaired = re.sub(
                    rb"@font-face\s*\{\s*font-family:\s*yinbiao\s*;\s*src:\s*url\(XXXXXXXXXXXXXXXX\)\s*;\s*\}",
                    b"",
                    original,
                )
                if repaired != original:
                    replacements[member] = repaired
                continue
            doc = epub_safe.parse_legacy_xhtml(epub_safe.read_xml_member(archive, member)).getroot()
            if doc.tag != tag(XHTML, "html") or any(isinstance(node, etree._Entity) for node in doc.iter()):
                raise ValueError(f"Review unsupported XHTML markup or entity: {member}")
            documents[member] = doc
            for element in doc.xpath("//*[@id='']"):
                del element.attrib["id"]
            properties = set(item.get("properties", "").split())
            for prop, namespace in (("svg", SVG), ("mathml", MATHML)):
                if next(doc.iter(tag(namespace, prop if prop == "svg" else "math")), None) is not None:
                    properties.add(prop)
            if properties:
                item.set("properties", " ".join(sorted(properties)))
            if member == cover_page:
                for img in doc.iter(tag(XHTML, "img")):
                    if img.get("alt") is None:
                        img.set("alt", title)

        nav, labels = navigation(ncx, ncx_path, nav_path, documents, uid, language, guide)
        for member, doc in documents.items():
            head = required(doc, tag(XHTML, "head"))
            heading = head.find(tag(XHTML, "title"))
            if heading is None:
                heading = etree.SubElement(head, tag(XHTML, "title"))
            if not "".join(heading.itertext()).strip():
                heading.text = labels.get(member, title)
            replacements[member] = serialize(doc, html=True)
        migrate_metadata(root, metadata)
        root.set("version", "3.0")
        etree.SubElement(
            manifest,
            tag(OPF, "item"),
            id=nav_id,
            href=relative_target(package, (nav_path, "")),
            properties="nav",
            **{"media-type": "application/xhtml+xml"},
        )
        replacements[package] = serialize(root)
        if (updated_ncx := serialize(ncx)) != original_ncx:
            replacements[ncx_path] = updated_ncx
        replacements = {member: data for member, data in replacements.items() if archive.read(member) != data}

    with TemporaryDirectory(prefix=".bookrefine-migrate-", dir=output.parent) as folder:
        staged = Path(folder) / "migrated.epub"
        before = epub_safe.run_epubcheck(source, report_dir / "source.json")
        result = epub_safe.replace_members(source, staged, replacements, additions={nav_path: nav})
        comparison = epub_safe.compare_epubs(
            source,
            staged,
            expected_changed=set(replacements),
            expected_added={nav_path},
            expected_removed=set(),
            preserve_spine=True,
            preserve_text=True,
            preserve_links=True,
        )
        if comparison["skipped_reading_docs"]:
            raise ValueError("Migration could not verify all spine documents")
        after = epub_safe.run_epubcheck(staged, report_dir / "migration.json")
        epub_safe.assert_no_new_diagnostics(before, after)
        if after.occurrences:
            raise ValueError("Migration has residual EPUBCheck diagnostics")
        if epub_safe.sha256_file(source) != source_digest or result["source_sha256"] != source_digest:
            raise ValueError("Source EPUB changed during migration")
        output.hardlink_to(staged)
    return comparison
