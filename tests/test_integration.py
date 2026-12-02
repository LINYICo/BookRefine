"""Real integration tests for epublib, BeautifulSoup4, lxml, ebook-convert, EPUBCheck, and BookRefine.zip."""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from bs4 import BeautifulSoup
from epub_fixtures import DC_NS, NCX_NS, make_bilingual_epub3, make_multichapter_epub2, make_valid_png
from epublib import EPUB
from lxml import etree
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

import epub_safe

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "bookrefine/scripts"

MODIFIED = f".//{{{epub_safe.OPF}}}meta[@property='dcterms:modified']"
EDITED_AT = "2026-11-25T00:00:01Z"


def _metadata_example():
    guide = (REPO_ROOT / "bookrefine/references/metadata.md").read_text(encoding="utf-8")
    example = guide.split("## Edit a title", 1)[1].split("```python\n", 1)[1].split("```", 1)[0]
    namespace = {"__name__": "metadata_example"}
    exec(compile(example.replace("/abs/path/to/bookrefine/scripts", str(SCRIPTS)), "metadata.md", "exec"), namespace)
    return namespace["edit_title"]


def _find_element(node: etree._Element | etree._ElementTree, path: str) -> etree._Element:
    element = node.find(path)
    assert element is not None, path
    return element


def _read_opf_summary(epub_path: Path) -> dict[str, str]:
    with ZipFile(epub_path) as zf:
        opf_member = epub_safe.package_paths(zf)[0]
        opf_root = epub_safe.parse_xml(epub_safe.read_xml_member(zf, opf_member)).getroot()
    unique_id_ref = opf_root.get("unique-identifier", "")
    primary_id = ""
    for ident in opf_root.findall(f".//{{{DC_NS}}}identifier"):
        if unique_id_ref and ident.get("id") == unique_id_ref:
            primary_id = (ident.text or "").strip()
            break
    return {
        "opf_member": opf_member,
        "version": opf_root.get("version", ""),
        "unique_identifier": unique_id_ref,
        "title": (opf_root.findtext(f".//{{{DC_NS}}}title") or "").strip(),
        "creator": (opf_root.findtext(f".//{{{DC_NS}}}creator") or "").strip(),
        "language": (opf_root.findtext(f".//{{{DC_NS}}}language") or "").strip(),
        "identifier": primary_id or (opf_root.findtext(f".//{{{DC_NS}}}identifier") or "").strip(),
        "date": (opf_root.findtext(f".//{{{DC_NS}}}date") or "").strip(),
        "rights": (opf_root.findtext(f".//{{{DC_NS}}}rights") or "").strip(),
    }


def test_repair_unresolved_opf_refinement(tmp_path):
    root = tmp_path
    clean, broken, fixed = (root / f"{name}.epub" for name in ("clean", "broken", "fixed"))
    make_bilingual_epub3(clean)
    package = "OPS/package.opf"
    with ZipFile(clean) as archive:
        opf = (
            archive.read(package)
            .replace(b"<dc:creator>", b'<dc:creator id="writer">')
            .replace(b"</metadata>", b'<meta refines="#author" property="file-as">Test Author</meta></metadata>')
        )
    epub_safe.replace_members(clean, broken, {package: opf})
    before = epub_safe.run_epubcheck(broken, root / "before.json")
    assert before.has_errors
    assert any(item[3] == package for item in before.occurrences)

    epub_safe.replace_members(broken, fixed, {package: opf.replace(b'refines="#author"', b'refines="#writer"')})
    after = epub_safe.run_epubcheck(fixed, root / "after.json")
    assert not after.occurrences
    epub_safe.assert_no_new_diagnostics(before, after)
    epub_safe.compare_epubs(broken, fixed, expected_changed={package}, preserve_spine=True, preserve_text=True)


def test_metadata_edit_preserves_labelled_navigation(tmp_path):
    root = tmp_path
    original, labelled, edited = (root / f"{name}.epub" for name in ("original", "labelled", "edited"))
    make_bilingual_epub3(original)
    nav = "OPS/nav.xhtml"
    with ZipFile(original) as archive:
        toc = archive.read(nav).replace(
            b'<nav epub:type="toc">', b'<nav epub:type="toc" aria-labelledby="toc"><h2 id="toc">Contents</h2>'
        )
    epub_safe.replace_members(original, labelled, {nav: toc})
    assert _metadata_example()(labelled, edited, "Verified title")
    with ZipFile(edited) as archive:
        assert archive.read(nav) == toc
    before = epub_safe.run_epubcheck(labelled, root / "before.json")
    after = epub_safe.run_epubcheck(edited, root / "after.json")
    assert before.occurrences == after.occurrences
    epub_safe.assert_no_new_diagnostics(before, after)


def test_unchanged_epub2_title_needs_no_migration(tmp_path):
    root = tmp_path
    source, output = root / "source.epub", root / "candidate.epub"
    make_multichapter_epub2(source)
    digest = epub_safe.sha256_file(source)
    edit_title = _metadata_example()
    assert not edit_title(source, output, "旧版多章节测试书")
    with pytest.raises(ValueError, match="Confirm EPUB 3"):
        edit_title(source, output, "New title")
    assert not output.exists()
    assert epub_safe.sha256_file(source) == digest


def test_surgical_metadata_edit_changes_only_opf_and_preserves_all_other_resources(tmp_path):
    root = tmp_path
    src = root / "book.epub"
    out = root / "edited-meta.epub"
    make_bilingual_epub3(src, title="旧书名 Old Title")
    src_sha = epub_safe.sha256_file(src)

    opf_member = _read_opf_summary(src)["opf_member"]
    edit_title = _metadata_example()
    assert not edit_title(src, out, "旧书名 Old Title")
    assert not out.exists()
    assert edit_title(src, out, "修订书名 Verified Title")
    with ZipFile(src) as before_zip, ZipFile(out) as after_zip:
        before_opf = epub_safe.parse_xml(epub_safe.read_xml_member(before_zip, opf_member))
        after_opf = epub_safe.parse_xml(epub_safe.read_xml_member(after_zip, opf_member))
    timestamps = after_opf.findall(MODIFIED)
    assert len(timestamps) == 1
    assert re.search("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$", timestamps[0].text or "")
    assert timestamps[0].text != before_opf.findtext(MODIFIED)
    _find_element(before_opf, f".//{{{DC_NS}}}title").text = "修订书名 Verified Title"
    _find_element(before_opf, MODIFIED).text = timestamps[0].text
    assert etree.tostring(before_opf) == etree.tostring(after_opf)

    assert epub_safe.sha256_file(src) == src_sha
    diff = epub_safe.compare_epubs(
        src,
        out,
        expected_changed={opf_member},
        expected_added=set(),
        expected_removed=set(),
        preserve_spine=True,
        preserve_text=True,
    )
    assert diff["changed"] == [opf_member]

    with EPUB(out, generator_tag=False) as updated:
        assert updated.metadata.title == "修订书名 Verified Title"
        assert updated.metadata.language == "zh-CN"
        assert updated.metadata.identifier == "urn:uuid:12345678-1234-5678-1234-567812345678"
    with ZipFile(out) as zf:
        opf_text = zf.read(opf_member).decode("utf-8")
        assert "Test Author 测试作者" in opf_text
        assert "Copyright 2026 Test Fixture" in opf_text
        assert epub_safe.image_dimensions(zf.read("OPS/cover.png")) == (24, 36)
        assert epub_safe.image_dimensions(zf.read("OPS/figure.png")) == (16, 16)
        ch1_text = zf.read("OPS/ch1.xhtml").decode("utf-8")
        assert "脚注内容" in ch1_text
        assert 'href="#ref1"' in ch1_text

    out_lib = root / "edited-epublib.epub"
    with EPUB(src, generator_tag=False) as book:
        book.metadata.title = "High-Level Verified Title"
        book.write(out_lib)
    lib_diff = epub_safe.compare_epubs(src, out_lib, preserve_spine=True, preserve_text=True)
    assert lib_diff["added"] == []
    assert lib_diff["removed"] == []
    assert set(lib_diff["changed"]).issubset({opf_member, epub_safe.CONTAINER})

    before = epub_safe.run_epubcheck(src, root / "before.json")
    after = epub_safe.run_epubcheck(out, root / "after.json")
    after_lib = epub_safe.run_epubcheck(out_lib, root / "after-lib.json")
    epub_safe.assert_no_new_diagnostics(before, after)
    epub_safe.assert_no_new_diagnostics(before, after_lib)
    assert not after.has_errors
    assert not after_lib.has_errors


@pytest.mark.parametrize("count", (0, 2))
def test_metadata_example_rejects_duplicate_modified_and_restores_missing_entry(tmp_path, count):
    root = tmp_path
    src = root / "book.epub"
    make_bilingual_epub3(src)
    opf_member = _read_opf_summary(src)["opf_member"]
    edit_title = _metadata_example()
    with ZipFile(src) as zf:
        opf = epub_safe.parse_xml(epub_safe.read_xml_member(zf, opf_member))
        timestamp = _find_element(opf, MODIFIED)
        meta = timestamp.getparent()
        assert meta is not None
        if count == 0:
            meta.remove(timestamp)
        else:
            etree.SubElement(meta, timestamp.tag, property="dcterms:modified").text = EDITED_AT
        variant = root / f"source-{count}.epub"
        out = root / f"edited-{count}.epub"
        epub_safe.replace_members(src, variant, {opf_member: etree.tostring(opf)})
        source_hash = epub_safe.sha256_file(variant)
        if count == 2:
            with pytest.raises(ValueError, match="Multiple unrefined dcterms:modified"):
                edit_title(variant, out, "Verified Title")
            assert not out.exists()
        else:
            assert edit_title(variant, out, "Verified Title")
            with ZipFile(out) as edited:
                updated = epub_safe.parse_xml(epub_safe.read_xml_member(edited, opf_member))
            assert len(updated.findall(MODIFIED)) == 1
        assert epub_safe.sha256_file(variant) == source_hash


def test_metadata_example_requires_explicit_scope_for_multiple_titles(tmp_path):
    root = tmp_path
    src = root / "book.epub"
    make_bilingual_epub3(src)
    member = _read_opf_summary(src)["opf_member"]
    with ZipFile(src) as zf:
        opf = epub_safe.parse_xml(epub_safe.read_xml_member(zf, member))
    title = _find_element(opf, f".//{{{DC_NS}}}title")
    parent = title.getparent()
    assert parent is not None
    etree.SubElement(parent, title.tag).text = "Subtitle"
    multiple = root / "multiple-titles.epub"
    epub_safe.replace_members(src, multiple, {member: etree.tostring(opf)})

    out = root / "edited.epub"
    with pytest.raises(ValueError, match="Multiple dc:title entries"):
        _metadata_example()(multiple, out, "New subtitle")
    assert not out.exists()


def test_epub2_and_epub3_surgical_body_editing_with_bs4_lxml(tmp_path):
    root = tmp_path
    src3 = root / "book3.epub"
    out3 = root / "edited3.epub"
    make_bilingual_epub3(src3, body_zh="这里有一个<em>错别字</em>需要修正。")
    opf_member = _read_opf_summary(src3)["opf_member"]
    with ZipFile(src3) as zf:
        raw3 = epub_safe.read_xml_member(zf, "OPS/ch1.xhtml")
        original_opf = epub_safe.parse_xml(epub_safe.read_xml_member(zf, opf_member))
    _find_element(original_opf, MODIFIED).text = EDITED_AT
    expected_opf = etree.tostring(original_opf)
    soup3 = BeautifulSoup(raw3, "xml")
    em_node = soup3.find("em")
    assert em_node is not None
    for leaf in em_node.descendants:
        if isinstance(leaf, str) and "错别字" in leaf:
            leaf.replace_with(str(leaf).replace("错别字", "准确词", 1))
            break
    new3 = soup3.encode("utf-8")
    assert b"<em>" in new3
    assert b'href="#fn1"' in new3
    epub_safe.parse_xml(new3)
    epub_safe.replace_members(src3, out3, {"OPS/ch1.xhtml": new3, opf_member: expected_opf})
    diff3 = epub_safe.compare_epubs(src3, out3, expected_changed={"OPS/ch1.xhtml", opf_member}, preserve_spine=True)
    assert diff3["unchanged_entries"] == 5
    with ZipFile(out3) as zf:
        updated_opf = epub_safe.parse_xml(epub_safe.read_xml_member(zf, opf_member))
    assert updated_opf.findtext(MODIFIED) == EDITED_AT
    assert etree.tostring(updated_opf) == expected_opf

    src2 = root / "book2.epub"
    out2 = root / "edited2.epub"
    make_multichapter_epub2(src2)
    with ZipFile(src2) as zf:
        raw2 = zf.read("OEBPS/ch1.xhtml")
    new2 = raw2.replace("原始中文正文".encode(), "校对中文正文".encode(), 1)
    epub_safe.parse_xml(new2)
    epub_safe.replace_members(src2, out2, {"OEBPS/ch1.xhtml": new2})
    diff2 = epub_safe.compare_epubs(src2, out2, expected_changed={"OEBPS/ch1.xhtml"}, preserve_spine=True)
    assert diff2["unchanged_entries"] == 6

    for s, o, tag in ((src3, out3, "e3"), (src2, out2, "e2")):
        b = epub_safe.run_epubcheck(s, root / f"{tag}-before.json")
        a = epub_safe.run_epubcheck(o, root / f"{tag}-after.json")
        epub_safe.assert_no_new_diagnostics(b, a)
        assert not a.has_errors


def test_epub2_to_epub_latest_three_stage_migration_and_metadata_edit(tmp_path):
    """Migrate a multi-chapter EPUB 2 by dynamically parsing its NCX and XHTML chapters."""

    def _ncx_points_to_ol(points: list[etree._Element]) -> etree._Element:
        ol = etree.Element(f"{{{epub_safe.XHTML}}}ol")
        for pt in points:
            label = (pt.findtext(f"{{{NCX_NS}}}navLabel/{{{NCX_NS}}}text") or "").strip()
            content = _find_element(pt, f"{{{NCX_NS}}}content")
            li = etree.SubElement(ol, f"{{{epub_safe.XHTML}}}li")
            a = etree.SubElement(li, f"{{{epub_safe.XHTML}}}a", href=content.get("src", ""))
            a.text = label
            children = pt.findall(f"{{{NCX_NS}}}navPoint")
            if children:
                li.append(_ncx_points_to_ol(children))
        return ol

    root = tmp_path
    src2 = root / "legacy-v2.epub"
    migrated = root / "migrated-latest.epub"
    final_out = root / "final-latest.epub"
    make_multichapter_epub2(src2)
    src_sha = epub_safe.sha256_file(src2)
    src_summary = _read_opf_summary(src2)
    assert src_summary["version"] == "2.0"

    # Stage 1 -> Stage 2: Dynamically build XHTML5 nav from original NCX and upgrade original XHTML chapters.
    with ZipFile(src2) as z_in:
        ncx_root = epub_safe.parse_xml(z_in.read("OEBPS/toc.ncx")).getroot()
        nav_map = _find_element(ncx_root, f"{{{NCX_NS}}}navMap")
        epub_ns = "http://www.idpf.org/2007/ops"
        nav_html = etree.Element(f"{{{epub_safe.XHTML}}}html", nsmap={None: epub_safe.XHTML, "epub": epub_ns})
        nav_html.set("{http://www.w3.org/XML/1998/namespace}lang", src_summary["language"])
        head = etree.SubElement(nav_html, f"{{{epub_safe.XHTML}}}head")
        etree.SubElement(head, f"{{{epub_safe.XHTML}}}meta", charset="utf-8")
        etree.SubElement(head, f"{{{epub_safe.XHTML}}}title").text = "Contents"
        body = etree.SubElement(nav_html, f"{{{epub_safe.XHTML}}}body")
        nav_el = etree.SubElement(body, f"{{{epub_safe.XHTML}}}nav", {f"{{{epub_ns}}}type": "toc"})
        nav_el.append(_ncx_points_to_ol(nav_map.findall(f"{{{NCX_NS}}}navPoint")))
        nav_bytes = etree.tostring(nav_html, doctype="<!DOCTYPE html>", xml_declaration=True, encoding="utf-8")

        with ZipFile(migrated, "w") as z_out:
            for info in z_in.infolist():
                if info.filename == "mimetype":
                    z_out.writestr(info, epub_safe.MEDIA_TYPE)
                elif info.filename == "OEBPS/content.opf":
                    opf = epub_safe.parse_xml(z_in.read(info))
                    opf_root = opf.getroot()
                    opf_root.set("version", "3.0")
                    meta_el = _find_element(opf_root, f"{{{epub_safe.OPF}}}metadata")
                    for ident in meta_el.findall(f"{{{DC_NS}}}identifier"):
                        scheme = ident.attrib.pop(f"{{{epub_safe.OPF}}}scheme", None)
                        if scheme and ident.get("id"):
                            ref = etree.SubElement(
                                meta_el,
                                f"{{{epub_safe.OPF}}}meta",
                                refines=f"#{ident.get('id')}",
                                property="identifier-type",
                            )
                            ref.text = scheme
                    etree.SubElement(
                        meta_el, f"{{{epub_safe.OPF}}}meta", property="dcterms:modified"
                    ).text = "2026-11-25T00:00:00Z"
                    manifest = _find_element(opf_root, f"{{{epub_safe.OPF}}}manifest")
                    etree.SubElement(
                        manifest,
                        f"{{{epub_safe.OPF}}}item",
                        id="nav",
                        href="nav.xhtml",
                        properties="nav",
                        **{"media-type": "application/xhtml+xml"},
                    )
                    for item in manifest:
                        if item.get("id") == "cov":
                            item.set("properties", "cover-image")
                    z_out.writestr(info, etree.tostring(opf, xml_declaration=True, encoding="utf-8"))
                elif info.filename.endswith(".xhtml"):
                    ch_tree = epub_safe.parse_xml(z_in.read(info))
                    ch_bytes = etree.tostring(
                        ch_tree.getroot(), doctype="<!DOCTYPE html>", xml_declaration=True, encoding="utf-8"
                    )
                    z_out.writestr(info, ch_bytes)
                else:
                    z_out.writestr(info, z_in.read(info))
            z_out.writestr("OEBPS/nav.xhtml", nav_bytes)

    # Verify Original source -> Migrated baseline
    with ZipFile(src2) as z_src:
        src_cover_sha = hashlib.sha256(z_src.read("OEBPS/cover.png")).hexdigest()
        src_ncx_sha = hashlib.sha256(z_src.read("OEBPS/toc.ncx")).hexdigest()

    mig_summary = _read_opf_summary(migrated)
    assert mig_summary["version"] == "3.0"
    for field in ("unique_identifier", "identifier", "creator", "language", "date", "rights"):
        assert mig_summary[field] == src_summary[field]
    mig_diff = epub_safe.compare_epubs(
        src2,
        migrated,
        expected_changed={"OEBPS/content.opf", "OEBPS/ch1.xhtml", "OEBPS/ch2.xhtml"},
        expected_added={"OEBPS/nav.xhtml"},
        expected_removed=set(),
        preserve_spine=True,
        preserve_text=True,
    )
    assert mig_diff["added"] == ["OEBPS/nav.xhtml"]
    assert mig_diff["removed"] == []
    with ZipFile(migrated) as zf:
        assert hashlib.sha256(zf.read("OEBPS/cover.png")).hexdigest() == src_cover_sha
        assert hashlib.sha256(zf.read("OEBPS/toc.ncx")).hexdigest() == src_ncx_sha
        assert epub_safe.image_dimensions(zf.read("OEBPS/cover.png")) == (20, 30)

        # Verify TOC hierarchy and real fragment targets in target XHTML docs.
        nav_root = epub_safe.parse_xml(zf.read("OEBPS/nav.xhtml")).getroot()
        toc_nav = nav_root.find(f".//{{{epub_safe.XHTML}}}nav[@{{{epub_ns}}}type='toc']")
        assert toc_nav is not None
        top_lis = toc_nav.findall(f"{{{epub_safe.XHTML}}}ol/{{{epub_safe.XHTML}}}li")
        assert len(top_lis) == 1
        assert _find_element(top_lis[0], f"{{{epub_safe.XHTML}}}a").get("href") == "ch1.xhtml"
        lvl2_lis = top_lis[0].findall(f"{{{epub_safe.XHTML}}}ol/{{{epub_safe.XHTML}}}li")
        assert len(lvl2_lis) == 1
        assert _find_element(lvl2_lis[0], f"{{{epub_safe.XHTML}}}a").get("href") == "ch2.xhtml#c2"
        lvl3_lis = lvl2_lis[0].findall(f"{{{epub_safe.XHTML}}}ol/{{{epub_safe.XHTML}}}li")
        assert len(lvl3_lis) == 1
        assert _find_element(lvl3_lis[0], f"{{{epub_safe.XHTML}}}a").get("href") == "ch2.xhtml#sec-2-1"
        for link in toc_nav.findall(f".//{{{epub_safe.XHTML}}}a"):
            href = link.get("href", "")
            doc_href, _, frag = href.partition("#")
            member = f"OEBPS/{doc_href}"
            assert member in zf.namelist()
            if frag:
                target_doc = epub_safe.parse_xml(zf.read(member))
                assert target_doc.xpath(f"//*[@id='{frag}']"), f"Missing fragment target #{frag} in {member}"
        mig_opf = epub_safe.parse_xml(zf.read("OEBPS/content.opf")).getroot()
        mig_modified = [
            m
            for m in mig_opf.findall(f".//{{{epub_safe.OPF}}}meta[@property='dcterms:modified']")
            if not m.get("refines")
        ]
        assert len(mig_modified) == 1
        assert re.search("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$", (mig_modified[0].text or "").strip())

    # Stage 2 -> Stage 3: Surgical OPF metadata edit on migrated baseline (updating dcterms:modified)
    with ZipFile(migrated) as zf:
        opf = epub_safe.parse_xml(zf.read("OEBPS/content.opf"))
    _find_element(opf, f".//{{{DC_NS}}}title").text = "新版核实书名"
    fin_mod = [
        m for m in opf.findall(f".//{{{epub_safe.OPF}}}meta[@property='dcterms:modified']") if not m.get("refines")
    ]
    assert len(fin_mod) == 1
    fin_mod[0].text = "2026-11-25T00:00:01Z"
    epub_safe.replace_members(
        migrated,
        final_out,
        {"OEBPS/content.opf": etree.tostring(opf, xml_declaration=True, encoding="utf-8")},
    )
    epub_safe.compare_epubs(
        migrated,
        final_out,
        expected_changed={"OEBPS/content.opf"},
        expected_added=set(),
        expected_removed=set(),
        preserve_spine=True,
        preserve_text=True,
    )
    final_summary = _read_opf_summary(final_out)
    assert final_summary["version"] == "3.0"
    assert final_summary["title"] == "新版核实书名"
    for field in ("unique_identifier", "identifier", "creator", "language", "date", "rights"):
        assert final_summary[field] == src_summary[field]
    with ZipFile(final_out) as zf:
        assert hashlib.sha256(zf.read("OEBPS/cover.png")).hexdigest() == src_cover_sha
        assert hashlib.sha256(zf.read("OEBPS/toc.ncx")).hexdigest() == src_ncx_sha
        final_opf = epub_safe.parse_xml(zf.read("OEBPS/content.opf")).getroot()
        final_modified = [
            m
            for m in final_opf.findall(f".//{{{epub_safe.OPF}}}meta[@property='dcterms:modified']")
            if not m.get("refines")
        ]
        assert len(final_modified) == 1
        assert (final_modified[0].text or "").strip() == "2026-11-25T00:00:01Z"
    assert epub_safe.sha256_file(src2) == src_sha

    ec_src = epub_safe.run_epubcheck(src2, root / "mig-src.json")
    ec_mig = epub_safe.run_epubcheck(migrated, root / "mig-base.json")
    ec_fin = epub_safe.run_epubcheck(final_out, root / "mig-final.json")
    epub_safe.assert_no_new_diagnostics(ec_src, ec_mig)
    epub_safe.assert_no_new_diagnostics(ec_mig, ec_fin)
    assert not ec_src.has_errors
    assert not ec_mig.has_errors
    assert not ec_fin.has_errors


def test_format_conversion_with_ebook_convert_retains_chapters_images_and_text(tmp_path):
    converter = str(Path(sys.executable).with_name("ebook-convert"))
    assert Path(converter).is_file(), f"ebook-convert CLI not found at {converter}"

    root = tmp_path
    (root / "illustration.png").write_bytes(make_valid_png(32, 32))
    src_html = root / "draft.html"
    src_html.write_text(
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"/><title>转换测试 Converted</title></head>'
        "<body>"
        "<h1>第一章 Chapter One</h1>"
        "<p>第一段中文正文与 English paragraph one.</p>"
        '<p><img src="illustration.png" alt="Sample Illustration"/></p>'
        "<h1>第二章 Chapter Two</h1>"
        "<p>第二段中文正文与 English paragraph two.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    out_epub = root / "converted.epub"
    proc = subprocess.run(
        [
            converter,
            str(src_html),
            str(out_epub),
            "--title",
            "转换测试 Converted",
            "--authors",
            "Test Author",
            "--language",
            "zh",
            "--epub-version",
            "3",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0
    assert out_epub.is_file() and out_epub.stat().st_size > 0

    summary = _read_opf_summary(out_epub)
    assert summary["version"] == "3.0"
    assert summary["title"] == "转换测试 Converted"
    assert summary["creator"] == "Test Author"
    assert summary["language"].startswith("zh")

    with out_epub.open("rb") as stream, ZipFile(stream) as zf:
        names = epub_safe.check_zip(zf, stream)
        spines, _, _ = epub_safe._spine_and_docs(zf, names, read_text=True)
        spine_members = [m for _, _, seq in spines for m, _ in seq]
        spine_text = "\n".join(BeautifulSoup(zf.read(m), "xml").get_text() for m in spine_members)
        pos1 = spine_text.find("第一段中文正文")
        pos2 = spine_text.find("第二段中文正文")
        assert 0 <= pos1 < pos2, "Expected Chapter One content before Chapter Two content in spine"
        assert "English paragraph one" in spine_text
        assert "English paragraph two" in spine_text
        png_members = [n for n in names if n.lower().endswith(".png")]
        assert png_members, "Expected embedded PNG illustration to survive HTML -> EPUB conversion"
        assert epub_safe.image_dimensions(zf.read(png_members[0])) == (32, 32)

    # Verify EPUB -> TXT preserves body paragraphs (format-appropriate expectations).
    out_txt = root / "converted.txt"
    proc_txt = subprocess.run(
        [converter, str(out_epub), str(out_txt)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc_txt.returncode == 0
    txt_content = out_txt.read_text(encoding="utf-8")
    assert "第一段中文正文" in txt_content
    assert "English paragraph two" in txt_content

    diag = epub_safe.run_epubcheck(out_epub, root / "converted-check.json")
    assert not diag.occurrences


def _runtime_requirements(requirements: str) -> dict[str, str]:
    return {
        canonicalize_name(requirement.name): str(requirement.specifier)
        for line in requirements.splitlines()
        if line.strip()
        and (requirement := Requirement(line))
        and (requirement.marker is None or requirement.marker.evaluate())
    }


def test_official_release_zip_installs_and_runs_independently_with_uv(tmp_path, release_zip):

    root = tmp_path
    with ZipFile(release_zip) as zf:
        files = [info for info in zf.infolist() if not info.is_dir()]
        names = {info.filename for info in files}
        required = {
            "LICENSE",
            "bookrefine/SKILL.md",
            "bookrefine/pyproject.toml",
            "bookrefine/agents/openai.yaml",
            "bookrefine/references/metadata.md",
            "bookrefine/references/editing.md",
            "bookrefine/references/conversion.md",
            "bookrefine/references/validation.md",
            "bookrefine/references/weread.md",
            "bookrefine/scripts/weread/auth.py",
            "bookrefine/scripts/weread/client.py",
            "bookrefine/scripts/weread/cli.py",
            "bookrefine/scripts/epub_safe.py",
        }
        assert names == required
        assert len(files) == len(required)
        expected_dirs = {parent.as_posix() + "/" for name in required for parent in Path(name).parents if parent.parts}
        directories = [info.filename for info in zf.infolist() if info.is_dir()]
        assert sorted(directories) == sorted(expected_dirs)
        assert all(stat.S_IFMT(info.external_attr >> 16) in {0, stat.S_IFREG} for info in files)
        assert zf.testzip() is None
        license_text = zf.read("LICENSE").decode("utf-8")
        assert "MIT License" in license_text
        assert "Copyright" in license_text
        extract_dir = root / "standalone"
        zf.extractall(extract_dir)

    skill_dir = extract_dir / "bookrefine"
    standalone_env = os.environ.copy()
    for variable in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_PYTHON", "UV_PYTHON_DOWNLOADS"):
        standalone_env.pop(variable, None)
    standalone_env["UV_PYTHON_INSTALL_DIR"] = str(skill_dir / ".uv-python")
    guide = (skill_dir / "SKILL.md").read_text(encoding="utf-8")

    assert not (skill_dir / ".venv").exists()
    assert not (skill_dir / ".uv-python").exists()
    setup = guide.split("### First installation", 1)[1].split("```sh\n", 1)[1].split("```", 1)[0]
    subprocess.run(["sh", "-eu", "-c", setup], cwd=skill_dir, env=standalone_env, check=True, timeout=180)
    subprocess.run(["uv", "sync", "--locked", "--check"], cwd=skill_dir, env=standalone_env, check=True, timeout=180)

    subprocess.run(
        ["uv", "sync", "--locked", "--group", "dev"], cwd=skill_dir, env=standalone_env, check=True, timeout=180
    )
    maintenance = guide.split("### Authorized maintenance", 1)[1].split("```sh\n", 1)[1].split("```", 1)[0]
    subprocess.run(["sh", "-eu", "-c", maintenance], cwd=skill_dir, env=standalone_env, check=True, timeout=180)
    subprocess.run(["uv", "sync", "--locked", "--check"], cwd=skill_dir, env=standalone_env, check=True, timeout=180)

    bin_dir = skill_dir / ".venv/bin"
    runtime = subprocess.run(
        [
            str(bin_dir / "python"),
            "-I",
            "-c",
            "import json, platform, sys; print(json.dumps([platform.python_version(), sys.base_prefix]))",
        ],
        capture_output=True,
        text=True,
        cwd=skill_dir,
        env=standalone_env,
        check=True,
        timeout=180,
    )
    runtime_version, runtime_prefix = json.loads(runtime.stdout)
    assert runtime_version == ".".join(map(str, sys.version_info[:3]))
    assert Path(runtime_prefix).resolve().is_relative_to((skill_dir / ".uv-python").resolve())

    resolved = subprocess.run(
        ["uv", "export", "--locked", "--no-dev", "--no-annotate", "--no-header", "--no-hashes"],
        capture_output=True,
        text=True,
        cwd=skill_dir,
        env=standalone_env,
        check=True,
        timeout=180,
    ).stdout
    expected = _runtime_requirements(resolved)
    installed = json.loads(
        subprocess.run(
            ["uv", "pip", "list", "--python", str(bin_dir / "python"), "--format", "json"],
            capture_output=True,
            text=True,
            cwd=skill_dir,
            env=standalone_env,
            check=True,
            timeout=180,
        ).stdout
    )
    assert {canonicalize_name(row["name"]): f"=={row['version']}" for row in installed} == expected

    runtime_only = subprocess.run(
        [
            "uv",
            "pip",
            "compile",
            "pyproject.toml",
            "--python",
            str(bin_dir / "python"),
            "--constraints",
            "-",
            "--no-header",
            "--no-annotate",
        ],
        input="".join(f"{name}{pin}\n" for name, pin in expected.items()),
        capture_output=True,
        text=True,
        cwd=skill_dir,
        env=standalone_env,
        check=True,
        timeout=180,
    ).stdout
    assert _runtime_requirements(runtime_only) == expected
    print("Release ZIP files:\n" + "\n".join(sorted(names)))
    print(
        "Standalone runtime packages:\n" + "\n".join(f"{name}{version}" for name, version in sorted(expected.items()))
    )
    subprocess.run(
        [str(bin_dir / "python"), "-m", "scripts.weread.cli", "search", "--help"],
        cwd=skill_dir,
        env=standalone_env,
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=30,
    )
    weread = """
import os
from unittest.mock import patch

from scripts.weread import cli, client

os.environ["WEREAD_API_KEY"] = "wrk-fixture"
with patch.object(client.http.client, "HTTPSConnection") as connect:
    response = connect.return_value.getresponse.return_value
    response.status = 200
    response.getheader.return_value = None
    response.read.return_value = b'{"title":"Offline fixture"}'
    raise SystemExit(cli.main(["book", "123"]))
"""
    result = subprocess.run(
        [str(bin_dir / "python"), "-c", weread],
        cwd=skill_dir,
        env=standalone_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert json.loads(result.stdout) == {"title": "Offline fixture"}

    work = root / "work"
    work.mkdir()
    src = work / "book.epub"
    make_bilingual_epub3(src, body_zh="独立包测试错别字。")
    smoke_script = f"""
from pathlib import Path
from zipfile import ZipFile
import sys
sys.path.insert(0, str(Path({str(skill_dir / "scripts")!r})))
import epub_safe
from bs4 import BeautifulSoup
from lxml import etree

work = Path({str(work)!r})
src = work / "book.epub"
meta_out = work / "meta-edited.epub"
body_out = work / "body-edited.epub"

with ZipFile(src) as zf:
    opf_member = epub_safe.package_paths(zf)[0]
    opf = epub_safe.parse_xml(epub_safe.read_xml_member(zf, opf_member))
opf.find(".//{{http://purl.org/dc/elements/1.1/}}title").text = "Standalone Verified"
modified = opf.find({MODIFIED!r})
modified.text = {EDITED_AT!r}
epub_safe.replace_members(src, meta_out, {{opf_member: etree.tostring(opf, xml_declaration=True, encoding="utf-8")}})
epub_safe.compare_epubs(src, meta_out, expected_changed={{opf_member}}, preserve_spine=True, preserve_text=True)

with ZipFile(meta_out) as zf:
    raw = zf.read("OPS/ch1.xhtml")
soup = BeautifulSoup(raw, "xml")
assert any("独立包测试错别字" in p.get_text() for p in soup.select("p"))
updated_ch = raw.replace("独立包测试错别字".encode(), "独立包已校对".encode(), 1)
epub_safe.parse_xml(updated_ch)
modified.text = "2026-11-25T00:00:02Z"
opf_data = etree.tostring(opf, xml_declaration=True, encoding="utf-8")
epub_safe.replace_members(meta_out, body_out, {{"OPS/ch1.xhtml": updated_ch, opf_member: opf_data}})
epub_safe.compare_epubs(meta_out, body_out, expected_changed={{"OPS/ch1.xhtml", opf_member}}, preserve_spine=True)
with ZipFile(body_out) as zf:
    delivered_opf = epub_safe.parse_xml(epub_safe.read_xml_member(zf, opf_member))
assert delivered_opf.findtext({MODIFIED!r}) == "2026-11-25T00:00:02Z"

b = epub_safe.run_epubcheck(src, work / "ec-src.json")
a = epub_safe.run_epubcheck(body_out, work / "ec-body.json")
epub_safe.assert_no_new_diagnostics(b, a)
assert not a.has_errors
"""
    subprocess.run(
        [str(bin_dir / "python"), "-c", smoke_script],
        cwd=extract_dir,
        env=standalone_env,
        check=True,
        timeout=120,
    )

    html_in = work / "in.html"
    html_in.write_text(
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/><title>Standalone</title></head>'
        "<body><h1>Chapter 1</h1><p>Standalone convert body.</p></body></html>",
        encoding="utf-8",
    )
    epub_out = work / "converted.epub"
    subprocess.run(
        [
            str(bin_dir / "ebook-convert"),
            str(html_in),
            str(epub_out),
            "--title",
            "Standalone",
            "--authors",
            "Standalone Author",
            "--language",
            "en",
            "--epub-version",
            "3",
        ],
        cwd=extract_dir,
        env=standalone_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert epub_out.is_file() and epub_out.stat().st_size > 0
    conv_summary = _read_opf_summary(epub_out)
    assert conv_summary["version"] == "3.0"
    assert conv_summary["title"] == "Standalone"
    assert conv_summary["creator"] == "Standalone Author"
    assert conv_summary["language"].startswith("en")
    diag = epub_safe.run_epubcheck(epub_out, work / "ec-conv.json")
    assert not diag.occurrences
