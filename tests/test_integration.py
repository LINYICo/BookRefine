"""Integration tests for EPUB editing, migration, and release installation."""

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from lxml import etree

from bookrefine.scripts import epub_safe
from bookrefine.scripts.epub_edit import edit_metadata
from bookrefine.scripts.epub_migrate import migrate_epub2
from bookrefine.scripts.epub_safe import EPUB as EPUB_NS
from bookrefine.scripts.epub_workflow import edit_book
from tests.epub_fixtures import DC_NS, make_bilingual_epub3, make_multichapter_epub2, make_valid_png

MODIFIED = f".//{{{epub_safe.OPF}}}meta[@property='dcterms:modified']"
EDITED_AT = "2026-11-25T00:00:01Z"


def edit_title(src, out, title):
    reports = out.with_suffix(".reports")
    result = edit_book(
        src,
        out,
        reports,
        lambda source, output, report_dir: edit_metadata(source, output, report_dir, {"title": title}),
    )
    return result["action"] != "keep"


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
    before = epub_safe.run_epubcheck(labelled, root / "before.json")
    if before.occurrences:
        with pytest.raises(ValueError, match="residual EPUBCheck diagnostics"):
            edit_title(labelled, root / "strict.epub", "Verified title")
        assert not (root / "strict.epub").exists()
    result = edit_metadata(
        labelled, edited, root / "approved", {"title": "Verified title"}, allow_existing_diagnostics=True
    )
    assert result["residual_diagnostics"] == sum(before.occurrences.values())
    with ZipFile(edited) as archive:
        assert archive.read(nav) == toc
    after = epub_safe.run_epubcheck(edited, root / "after.json")
    assert before.occurrences == after.occurrences
    epub_safe.assert_no_new_diagnostics(before, after)


def test_unchanged_epub2_title_migrates_by_default(tmp_path):
    source, output = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_multichapter_epub2(source)
    digest = epub_safe.sha256_file(source)
    assert edit_title(source, output, "旧版多章节测试书")
    assert _read_opf_summary(output)["version"] == "3.0"
    assert epub_safe.sha256_file(source) == digest


def test_surgical_metadata_edit_changes_only_opf_and_preserves_all_other_resources(tmp_path):
    root = tmp_path
    src = root / "book.epub"
    out = root / "edited-meta.epub"
    make_bilingual_epub3(src, title="旧书名 Old Title")
    src_sha = epub_safe.sha256_file(src)

    opf_member = _read_opf_summary(src)["opf_member"]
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

    summary = _read_opf_summary(out)
    assert summary["title"] == "修订书名 Verified Title"
    assert summary["language"] == "zh-CN"
    assert summary["identifier"] == "urn:uuid:12345678-1234-5678-1234-567812345678"
    with ZipFile(out) as zf:
        opf_text = zf.read(opf_member).decode("utf-8")
        assert "Test Author 测试作者" in opf_text
        assert "Copyright 2026 Test Fixture" in opf_text
        assert zf.read("OPS/cover.png") == make_valid_png(24, 36)
        assert zf.read("OPS/figure.png") == make_valid_png(16, 16)
        ch1_text = zf.read("OPS/ch1.xhtml").decode("utf-8")
        assert "脚注内容" in ch1_text
        assert 'href="#ref1"' in ch1_text

    before = epub_safe.run_epubcheck(src, root / "before.json")
    after = epub_safe.run_epubcheck(out, root / "after.json")
    epub_safe.assert_no_new_diagnostics(before, after)
    assert not after.has_errors


@pytest.mark.parametrize("count", (0, 2))
def test_metadata_rejects_duplicate_modified_and_restores_missing_entry(tmp_path, count):
    root = tmp_path
    src = root / "book.epub"
    make_bilingual_epub3(src)
    opf_member = _read_opf_summary(src)["opf_member"]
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


def test_metadata_requires_explicit_scope_for_multiple_titles(tmp_path):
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
        edit_title(multiple, out, "New subtitle")
    assert not out.exists()


def test_epub2_and_epub3_surgical_body_editing_with_lxml(tmp_path):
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
    document = epub_safe.parse_xml(raw3)
    em_node = document.find(f".//{{{epub_safe.XHTML}}}em")
    assert em_node is not None and em_node.text is not None
    em_node.text = em_node.text.replace("错别字", "准确词", 1)
    new3 = etree.tostring(document, encoding="utf-8")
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

    root = tmp_path
    src2 = root / "legacy-v2.epub"
    migrated = root / "migrated-latest.epub"
    final_out = root / "final-latest.epub"
    make_multichapter_epub2(src2)
    src_sha = epub_safe.sha256_file(src2)
    src_summary = _read_opf_summary(src2)
    assert src_summary["version"] == "2.0"
    migration = migrate_epub2(src2, migrated, root / "reports")
    assert migration["reading_text_changes"] == migration["reading_link_changes"] == []

    # Verify Original source -> Migrated baseline
    with ZipFile(src2) as archive:
        retained = {member: archive.read(member) for member in ("OEBPS/cover.png", "OEBPS/toc.ncx")}

    mig_summary = _read_opf_summary(migrated)
    assert mig_summary["version"] == "3.0"
    for field in ("unique_identifier", "identifier", "creator", "language", "date", "rights"):
        assert mig_summary[field] == src_summary[field]
    mig_diff = epub_safe.compare_epubs(
        src2,
        migrated,
        expected_changed={"OEBPS/content.opf", "OEBPS/ch1.xhtml", "OEBPS/ch2.xhtml"},
        expected_added={"OEBPS/bookrefine-nav.xhtml"},
        expected_removed=set(),
        preserve_spine=True,
        preserve_text=True,
    )
    assert mig_diff["added"] == ["OEBPS/bookrefine-nav.xhtml"]
    assert mig_diff["removed"] == []
    with ZipFile(migrated) as zf:
        assert {member: zf.read(member) for member in retained} == retained

        # Verify TOC hierarchy and real fragment targets in target XHTML docs.
        nav_root = epub_safe.parse_xml(zf.read("OEBPS/bookrefine-nav.xhtml")).getroot()
        toc_nav = nav_root.find(f".//{{{epub_safe.XHTML}}}nav[@{{{EPUB_NS}}}type='toc']")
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
        assert {member: zf.read(member) for member in retained} == retained
        final_opf = epub_safe.parse_xml(zf.read("OEBPS/content.opf")).getroot()
        final_modified = [
            m
            for m in final_opf.findall(f".//{{{epub_safe.OPF}}}meta[@property='dcterms:modified']")
            if not m.get("refines")
        ]
        assert len(final_modified) == 1
        assert (final_modified[0].text or "").strip() == "2026-11-25T00:00:01Z"
    assert epub_safe.sha256_file(src2) == src_sha

    for report in ("source.json", "migration.json"):
        checker = json.loads((root / "reports" / report).read_text())["checker"]
        assert not (checker["nFatal"] or checker["nError"])
    assert not epub_safe.run_epubcheck(final_out, root / "mig-final.json").occurrences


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
            "bookrefine/references/runtime.md",
            "bookrefine/references/validation.md",
            "bookrefine/references/weread.md",
            "bookrefine/scripts/weread/auth.py",
            "bookrefine/scripts/weread/keychain.swift",
            "bookrefine/scripts/weread/client.py",
            "bookrefine/scripts/weread/cli.py",
            "bookrefine/scripts/epub_safe.py",
            "bookrefine/scripts/epub_edit.py",
            "bookrefine/scripts/epub_native.py",
            "bookrefine/scripts/epub_package.py",
            "bookrefine/scripts/epub_paths.py",
            "bookrefine/scripts/epub_text.py",
            "bookrefine/scripts/epubcheck.py",
            "bookrefine/scripts/process_support.py",
            "bookrefine/scripts/cli_support.py",
            "bookrefine/scripts/epub_migrate.py",
            "bookrefine/scripts/epub_preview.swift",
            "bookrefine/scripts/native.py",
            "bookrefine/scripts/epub_review.py",
            "bookrefine/scripts/epub_workflow.py",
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
    for variable in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_PYTHON", "UV_PYTHON_DOWNLOADS", "WEREAD_API_KEY"):
        standalone_env.pop(variable, None)
    standalone_env["UV_PYTHON_INSTALL_DIR"] = str(skill_dir / ".uv-python")
    guide = (skill_dir / "references/runtime.md").read_text(encoding="utf-8")

    assert not (skill_dir / ".venv").exists()
    assert not (skill_dir / ".uv-python").exists()
    setup = guide.split("```sh\n", 1)[1].split("```", 1)[0]
    subprocess.run(["sh", "-eu", "-c", setup], cwd=skill_dir, env=standalone_env, check=True, timeout=180)
    subprocess.run(["uv", "sync", "--locked", "--check"], cwd=skill_dir, env=standalone_env, check=True, timeout=180)

    subprocess.run(
        ["uv", "sync", "--locked", "--group", "dev"], cwd=skill_dir, env=standalone_env, check=True, timeout=180
    )
    subprocess.run(["sh", "-eu", "-c", setup], cwd=skill_dir, env=standalone_env, check=True, timeout=180)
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

    subprocess.run(
        ["uv", "pip", "check", "--python", str(bin_dir / "python")],
        cwd=skill_dir,
        env=standalone_env,
        check=True,
        timeout=60,
    )
    installed = json.loads(
        subprocess.check_output(
            ["uv", "pip", "list", "--python", str(bin_dir / "python"), "--format", "json"],
            text=True,
            cwd=skill_dir,
            env=standalone_env,
            timeout=60,
        )
    )
    names_installed = {row["name"].lower() for row in installed}
    assert "lxml" in names_installed
    assert not names_installed & {"ruff", "ty", "pytest"}
    print("Release ZIP files:\n" + "\n".join(sorted(names)))
    print("Standalone runtime packages:\n" + "\n".join(f"{row['name']}=={row['version']}" for row in installed))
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
    response.read1.side_effect = [b'{"title":"Offline fixture"}', b""]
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
    inspected = subprocess.run(
        [str(bin_dir / "python"), "-m", "scripts.epub_workflow", "inspect", str(src)],
        cwd=skill_dir,
        env=standalone_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert not inspected.stderr and json.loads(inspected.stdout)["status"] == "pass"
    smoke_script = f"""
from pathlib import Path
from zipfile import ZipFile
from scripts import epub_safe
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
document = epub_safe.parse_xml(raw)
assert "独立包测试错别字" in "".join(document.getroot().itertext())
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
        cwd=skill_dir,
        env=standalone_env,
        check=True,
        timeout=120,
    )


def test_validate_edit_delivers_exact_structural_removal(tmp_path):
    source = tmp_path / "source.epub"
    augmented = tmp_path / "augmented.epub"
    output = tmp_path / "output.epub"
    make_bilingual_epub3(source)
    package = "OPS/package.opf"
    member = "OPS/unused.png"
    with ZipFile(source) as archive:
        original = archive.read(package)
    changed = original.replace(
        b"</manifest>",
        b'<item id="unused" href="unused.png" media-type="image/png"/></manifest>',
    )
    epub_safe.replace_members(source, augmented, {package: changed}, additions={member: make_valid_png(1, 1)})
    digest = epub_safe.sha256_file(augmented)
    result = epub_safe.validate_edit(
        augmented, output, tmp_path / "reports", "structure", digest, {package: original}, removals={member}
    )
    assert result["removed"] == [member]
    assert result["changed"] == [package]
    assert result["fidelity_checks"] == {"spine": True, "text": True, "links": True}
    assert epub_safe.sha256_file(augmented) == digest
