"""Unit and regression tests for BookRefine's deterministic safety helpers (epub_safe.py)."""

import json
import os
import signal
import struct
import subprocess
import sys
import time
from collections import Counter
from contextlib import suppress
from io import BytesIO
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

import pytest

from bookrefine.scripts import epub_safe
from bookrefine.scripts.cli_support import CommandError
from tests.epub_fixtures import make_bilingual_epub3, make_multichapter_epub2, make_valid_png


def test_xml_external_entity_and_limit_enforced(tmp_path):
    fixture = tmp_path / "fixture.dtd"
    fixture.write_text("A local fixture with no XML declarations.")
    declared = f'<!DOCTYPE root SYSTEM "{fixture.as_uri()}"><root/>'.encode()
    assert epub_safe.parse_xml(declared).getroot().tag == "root"
    external = f'<!DOCTYPE root [<!ENTITY sample SYSTEM "{fixture.as_uri()}">]><root>&sample;</root>'.encode()
    assert epub_safe.parse_xml(external).getroot().text is None
    xml = b'<!DOCTYPE root [<!ENTITY sample "internal">]><root>&sample;</root>'
    assert epub_safe.parse_xml(xml).getroot().text is None

    oversized = b"<r>" + (b"x" * (epub_safe.LIMIT_XML + 1)) + b"</r>"
    with pytest.raises(ValueError, match="exceeds size limit"):
        epub_safe.parse_xml(oversized)


def test_fidelity_comparison_keeps_epub2_and_epub3_xhtml_parsing_separate(tmp_path):
    fixture, source, candidate = (tmp_path / f"{name}.epub" for name in ("fixture", "source", "candidate"))
    chapter = "OEBPS/ch1.xhtml"
    package = "OEBPS/content.opf"
    make_multichapter_epub2(fixture)
    with ZipFile(fixture) as book:
        chapter_data = book.read(chapter).replace(b"<p>", b"<p>&nbsp;", 1)
        package_data = book.read(package).replace(b'version="2.0"', b'version="3.0"', 1)
    epub_safe.replace_members(fixture, source, {chapter: chapter_data})
    epub_safe.replace_members(source, candidate, {package: package_data})

    with pytest.raises(ValueError, match="Unresolved entity"):
        epub_safe.compare_epubs(source, candidate, expected_changed={package}, preserve_text=True)


@pytest.mark.parametrize("member, mime", [("../escape.xhtml", epub_safe.MEDIA_TYPE), ("ch.xhtml", b"invalid")])
def test_zip_rejects_traversal_and_invalid_mimetype(member, mime):
    stream = BytesIO()
    with ZipFile(stream, "w") as zf:
        zf.writestr("mimetype", mime, compress_type=ZIP_STORED)
        zf.writestr(member, b"data")
    with ZipFile(stream) as zf, pytest.raises(ValueError):
        epub_safe.check_zip(zf, stream)


def test_zip_rejects_duplicates_and_corruption():
    dup_stream = BytesIO()
    with ZipFile(dup_stream, "w") as zf:
        zf.writestr("mimetype", epub_safe.MEDIA_TYPE, compress_type=ZIP_STORED)
        zf.writestr("a.xhtml", b"1")
        with pytest.warns(UserWarning, match="Duplicate name"):
            zf.writestr("a.xhtml", b"2")
    with ZipFile(dup_stream) as zf, pytest.raises(ValueError, match="Duplicate ZIP entry"):
        epub_safe.check_zip(zf, dup_stream)

    with pytest.raises(BadZipFile):
        ZipFile(BytesIO(b"not a zip archive"))


@pytest.mark.parametrize("path", ("OPS/chapter/", "OPS/chapter/page.xhtml"))
def test_zip_rejects_file_directory_conflicts(path):
    stream = BytesIO()
    with ZipFile(stream, "w") as zf:
        zf.writestr("mimetype", epub_safe.MEDIA_TYPE, compress_type=ZIP_STORED)
        zf.writestr("OPS/chapter", b"file")
        zf.writestr(path, b"")
    with ZipFile(stream) as zf, pytest.raises(ValueError, match="ZIP file and directory conflict"):
        epub_safe.check_zip(zf, stream)


def test_xml_member_size_is_checked_before_read():
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as zf:
        zf.writestr("book.opf", b" " * (epub_safe.LIMIT_XML + 1))
    with ZipFile(stream) as zf:
        with pytest.raises(ValueError, match="XML member exceeds size limit"):
            epub_safe.read_xml_member(zf, "book.opf")


@pytest.mark.parametrize("entry", ("signatures.xml", "rights.xml", "encryption.xml"))
def test_replace_members_protects_source_and_refuses_protected_epubs(tmp_path, entry):
    root = tmp_path
    src = root / "source.epub"
    make_bilingual_epub3(src)
    original_sha = epub_safe.sha256_file(src)

    with pytest.raises(ValueError, match="must not overwrite"):
        epub_safe.replace_members(src, src, {"OPS/ch1.xhtml": b"x"})

    dangling = root / "dangling.epub"
    dangling.symlink_to(root / "missing.epub")
    with pytest.raises(ValueError, match="already exists"):
        epub_safe.replace_members(src, dangling, {"OPS/ch1.xhtml": b"x"})
    assert dangling.is_symlink()

    protected = root / f"{entry}.epub"
    with ZipFile(src) as z_in, ZipFile(protected, "w") as z_out:
        for info in z_in.infolist():
            z_out.writestr(info, z_in.read(info))
        z_out.writestr(f"META-INF/{entry}", b"<protection/>")
    out = root / "out.epub"
    with pytest.raises(ValueError, match="Protected publication"):
        epub_safe.replace_members(protected, out, {"OPS/ch1.xhtml": b"x"})
    assert not out.exists()

    assert epub_safe.sha256_file(src) == original_sha


def test_identical_replacements_do_not_stage_or_publish(tmp_path):
    root = tmp_path
    source, output = root / "source.epub", root / "output.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        chapter = archive.read("OPS/ch1.xhtml")
        opf = archive.read("OPS/package.opf")
    original_digest = epub_safe.sha256_file(source)

    with patch.object(epub_safe, "TemporaryDirectory") as staging:
        with pytest.raises(ValueError, match="Replacement bytes match"):
            epub_safe.replace_members(source, output, {"OPS/package.opf": opf, "OPS/ch1.xhtml": chapter})
        staging.assert_not_called()
    assert not output.exists()
    assert epub_safe.sha256_file(source) == original_digest

    updated = chapter.replace(b"Chapter", b"Section")
    report = epub_safe.replace_members(source, output, {"OPS/package.opf": opf, "OPS/ch1.xhtml": updated})
    assert set(report["changed"]) == {"OPS/ch1.xhtml"}
    epub_safe.compare_epubs(source, output, expected_changed={"OPS/ch1.xhtml"})


def test_run_epubcheck_protects_source_unrelated_files_and_collisions(tmp_path):
    root = tmp_path
    src = root / "book.epub"
    make_bilingual_epub3(src)
    original_sha = epub_safe.sha256_file(src)

    # Direct, symlink, and hardlink collisions with source
    with pytest.raises(ValueError, match="must not overwrite"):
        epub_safe.run_epubcheck(src, src)

    sym = root / "alias.json"
    sym.symlink_to(src)
    with pytest.raises(ValueError, match="must not overwrite|same file"):
        epub_safe.run_epubcheck(src, sym)

    hard = root / "hard.json"
    os.link(src, hard)
    with pytest.raises(ValueError, match="same file"):
        epub_safe.run_epubcheck(src, hard)

    # .log sidecar collision when source is named book.log
    log_src = root / "book.log"
    make_bilingual_epub3(log_src)
    with pytest.raises(ValueError, match="must not overwrite"):
        epub_safe.run_epubcheck(log_src, root / "book.json")

    # Report and log path collision (report ending in .log)
    with pytest.raises(ValueError, match="must be distinct"):
        epub_safe.run_epubcheck(src, root / "check.log")

    # Existing unrelated report or log file must never be overwritten
    existing_report = root / "existing.json"
    existing_report.write_text("keep-report", encoding="utf-8")
    with pytest.raises(ValueError, match="already exists"):
        epub_safe.run_epubcheck(src, existing_report)
    assert existing_report.read_text(encoding="utf-8") == "keep-report"

    existing_log = root / "fresh.log"
    existing_log.write_text("keep-log", encoding="utf-8")
    with pytest.raises(ValueError, match="already exists"):
        epub_safe.run_epubcheck(src, root / "fresh.json")
    assert existing_log.read_text(encoding="utf-8") == "keep-log"

    for suffix in (".json", ".log"):
        dangling = root / f"dangling{suffix}"
        dangling.symlink_to(root / "missing")
        with pytest.raises(ValueError, match="already exists"):
            epub_safe.run_epubcheck(src, dangling.with_suffix(".json"))
        assert dangling.is_symlink()
        dangling.unlink()

    # Validating an edited EPUB must not overwrite the original source EPUB
    edited = root / "edited.epub"
    edited.write_bytes(src.read_bytes())
    with pytest.raises(ValueError, match="already exists"):
        epub_safe.run_epubcheck(edited, src)

    assert epub_safe.sha256_file(src) == original_sha


@pytest.mark.parametrize(
    "outcome, action, exception, message",
    (
        ("timeout", "report.write_text('partial'); java.wait()", ValueError, "timed out"),
        ("log", "sys.stdout.buffer.write(b'x' * 8192)", ValueError, "file size limit"),
        ("report", "report.write_bytes(b'x' * 8192)", ValueError, "file size limit"),
        (
            "interrupt",
            "report.write_text('partial'); os.kill(os.getppid(), signal.SIGINT); java.wait()",
            KeyboardInterrupt,
            "",
        ),
        (
            "success",
            "report.write_text(json.dumps({'checker': {'path': sys.argv[-1], "
            "'checkerVersion': 'test', 'nFatal': 0, 'nError': 0, 'nWarning': 0}, 'messages': []}))",
            None,
            "",
        ),
    ),
)
def test_epubcheck_cleans_up_java_when_validation_ends(tmp_path, outcome, action, exception, message, monkeypatch):
    monkeypatch.setenv("WEREAD_API_KEY", "wrk-synthetic-test")
    root = tmp_path
    source = root / "source.epub"
    make_bilingual_epub3(source)
    java = root / "Wait.java"
    java.write_text(
        """import java.nio.file.*;
class Wait {
public static void main(String[] args) throws Exception {
    Files.writeString(Path.of(args[0]), Long.toString(ProcessHandle.current().pid()));
    Thread.sleep(60000);
}
}
"""
    )
    subprocess.run(["javac", str(java)], check=True)
    executable = root / "validator"
    executable.touch(mode=0o700)
    pidfile = root / f"{outcome}.pid"
    executable.write_text(
        f"#!{sys.executable}\n"
        "import json, os, signal, subprocess, sys, time\nfrom pathlib import Path\n"
        "assert 'WEREAD_API_KEY' not in os.environ\n"
        f"pidfile = Path({str(pidfile)!r})\n"
        f"java = subprocess.Popen(['java', '-cp', {str(root)!r}, 'Wait', str(pidfile)])\n"
        "while not pidfile.exists():\n    time.sleep(0.01)\n"
        "print('EPUBCheck started', flush=True)\n"
        "report = Path(sys.argv[-2])\n"
        f"{action}\n"
    )
    report = root / f"{outcome}.json"
    try:
        with (
            patch.object(epub_safe, "LIMIT_CHECK_OUTPUT", 4096),
            patch.object(epub_safe, "EPUBCHECK_TIMEOUT", 5),
        ):
            if exception is None:
                diagnostics = epub_safe.run_epubcheck(source, report, str(executable))
                assert not diagnostics.occurrences
            else:
                with pytest.raises(exception, match=message or None) as caught:
                    epub_safe.run_epubcheck(source, report, str(executable))
                if outcome != "interrupt":
                    assert isinstance(caught.value, CommandError)
                    expected = "EPUBCHECK_TIMEOUT" if outcome == "timeout" else "EPUBCHECK_REPORT_INCOMPLETE"
                    assert caught.value.code == expected
                    assert caught.value.stage == "epubcheck" and caught.value.report == report.with_suffix(".log")
        pid = int(pidfile.read_text())
        deadline = time.monotonic() + 3
        while True:
            state = subprocess.run(
                ["/bin/ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
            ).stdout.strip()
            if not state or state.startswith("Z"):
                break
            assert time.monotonic() < deadline, "Validator Java process survived"
            time.sleep(0.02)
    finally:
        if pidfile.is_file() and (value := pidfile.read_text()):
            with suppress(ProcessLookupError):
                os.kill(int(value), signal.SIGKILL)
    assert report.exists() == (exception is None)
    log = report.with_suffix(".log")
    assert log.read_bytes().startswith(b"EPUBCheck started")
    assert log.stat().st_size <= 4096
    assert not list(root.glob(".bookrefine-check-*"))


@pytest.mark.parametrize("index", range(7))
def test_epubcheck_rejects_oversized_and_malformed_reports(tmp_path, index):
    root = tmp_path
    source = root / "source.epub"
    make_bilingual_epub3(source)
    checker = {
        "path": str(source.resolve()),
        "checkerVersion": "5.4.0",
        "nFatal": 0,
        "nError": 0,
        "nWarning": 1,
    }
    message = {"severity": "WARNING", "ID": "TEST", "message": "Diagnostic", "locations": []}
    cases = [
        (b"[" * 500, "Invalid EPUBCheck JSON"),
        ([], "structure"),
        ({"checker": checker | {"nFatal": False}, "messages": [message]}, "structure"),
        ({"checker": checker, "messages": [message | {"locations": [{"context": []}]}]}, "structure"),
        ({"checker": checker, "messages": [message | {"severity": "UNKNOWN"}]}, "structure"),
        ({"checker": checker, "messages": [message | {"additionalLocations": 1}]}, "Truncated"),
        ({"checker": checker, "messages": []}, "Incomplete"),
    ]
    payload, diagnostic = cases[index]
    report = root / f"check-{index}.json"
    payload_bytes = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    executable = root / "validator"
    executable.write_text(
        f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\nPath(sys.argv[-2]).write_bytes({payload_bytes!r})\n"
    )
    executable.chmod(0o700)

    with pytest.raises(CommandError, match=diagnostic) as caught:
        epub_safe.run_epubcheck(source, report, str(executable))
    assert caught.value.code == ("EPUBCHECK_REPORT_INVALID" if index < 5 else "EPUBCHECK_REPORT_INCOMPLETE")
    assert caught.value.stage == "epubcheck" and caught.value.report == report.with_suffix(".log")
    assert not report.exists()


@pytest.mark.parametrize(
    ("action", "code"),
    [
        ("sys.exit(2)", "EPUBCHECK_FAILED"),
        ("sys.exit(0)", "EPUBCHECK_REPORT_INCOMPLETE"),
        ("Path(sys.argv[-2]).symlink_to(sys.argv[-1])", "EPUBCHECK_REPORT_INVALID"),
        ("Path(sys.argv[-1]).unlink()", "FILE_CHANGED"),
    ],
)
def test_epubcheck_distinguishes_execution_failure_missing_report_and_removed_input(tmp_path, action, code):
    source = tmp_path / "fixture.epub"
    make_bilingual_epub3(source)
    report = tmp_path / "check.json"
    executable = tmp_path / "validator"
    executable.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n{action}\n")
    executable.chmod(0o700)
    with pytest.raises(CommandError) as caught:
        epub_safe.run_epubcheck(source, report, str(executable))
    assert caught.value.code == code and caught.value.stage == "epubcheck"
    assert caught.value.report == report.with_suffix(".log") and report.with_suffix(".log").is_file()
    assert not report.exists()


def test_unresolved_spine_reference_fails_fidelity_check(tmp_path):
    root = tmp_path
    src = root / "good.epub"
    bad = root / "bad-spine.epub"
    make_bilingual_epub3(src)
    with ZipFile(src) as zf:
        opf = zf.read("OPS/package.opf").replace(b'idref="ch1"', b'idref="nonexistent"')
    epub_safe.replace_members(src, bad, {"OPS/package.opf": opf})

    with pytest.raises(ValueError, match="Unresolved spine idref"):
        epub_safe.compare_epubs(src, bad, preserve_spine=True, preserve_text=True)


def test_duplicate_manifest_ids_fail_fidelity_check(tmp_path):
    root = tmp_path
    source, candidate = root / "source.epub", root / "duplicate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf").replace(
            b"</manifest>",
            b'<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>',
        )
    epub_safe.replace_members(source, candidate, {"OPS/package.opf": opf})
    with pytest.raises(ValueError, match="Duplicate OPF manifest id"):
        epub_safe.compare_epubs(source, candidate, preserve_spine=True)


def test_paragraph_boundary_and_preformatted_whitespace_changes_detected(tmp_path):
    root = tmp_path
    src = root / "src.epub"
    merged_para = root / "merged.epub"
    ws_changed = root / "ws.epub"
    make_bilingual_epub3(src, body_en="Alpha", body_zh="Beta", code_block="x = 1\n    y = 2")

    with ZipFile(src) as zf:
        ch1 = zf.read("OPS/ch1.xhtml")

    # Merge two <p> blocks into one without altering flat text concatenation.
    merged = ch1.replace(b"<p>Alpha</p><p>Beta", b"<p>Alpha Beta")
    epub_safe.replace_members(src, merged_para, {"OPS/ch1.xhtml": merged})
    with pytest.raises(ValueError, match="Reading text or block structure changed"):
        epub_safe.compare_epubs(src, merged_para, preserve_text=True)

    # Change indentation inside <pre> block.
    changed_pre = ch1.replace(b"    y = 2", b"  y = 2")
    epub_safe.replace_members(src, ws_changed, {"OPS/ch1.xhtml": changed_pre})
    with pytest.raises(ValueError, match="Reading text or block structure changed"):
        epub_safe.compare_epubs(src, ws_changed, preserve_text=True)


def test_compare_epubs_supports_expected_added_removed_changed(tmp_path):
    root = tmp_path
    src = root / "src.epub"
    cand = root / "cand.epub"
    make_bilingual_epub3(src)
    with ZipFile(src) as z_in, ZipFile(cand, "w") as z_out:
        for info in z_in.infolist():
            if info.filename == "OPS/figure.png":
                continue
            z_out.writestr(info, z_in.read(info))
        z_out.writestr("OPS/figure2.png", make_valid_png(16, 16))

    report = epub_safe.compare_epubs(
        src,
        cand,
        expected_added={"OPS/figure2.png"},
        expected_removed={"OPS/figure.png"},
        expected_changed=set(),
    )
    assert report["added"] == ["OPS/figure2.png"]
    assert report["removed"] == ["OPS/figure.png"]


def test_compare_epubs_reports_skipped_svg_and_nav_spine_docs(tmp_path):
    root = tmp_path
    src = root / "src.epub"
    cand = root / "cand.epub"
    make_bilingual_epub3(src)
    with ZipFile(src) as z_in, ZipFile(cand, "w") as z_out:
        for info in z_in.infolist():
            data = z_in.read(info)
            if info.filename == "OPS/package.opf":
                data = data.replace(
                    b"</manifest>",
                    b'<item id="svg1" href="page.svg" media-type="image/svg+xml"/></manifest>',
                ).replace(
                    b"</spine>",
                    b'<itemref idref="svg1"/><itemref idref="nav"/></spine>',
                )
            z_out.writestr(info, data)
        z_out.writestr("OPS/page.svg", b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    cand2 = root / "cand2.epub"
    cand2.write_bytes(cand.read_bytes())
    report = epub_safe.compare_epubs(cand, cand2, preserve_spine=True, preserve_text=True)
    assert report["inspected_reading_docs"] == ["OPS/ch1.xhtml"]
    assert report["skipped_reading_docs"] == ["OPS/nav.xhtml", "OPS/page.svg"]


def test_zip_directory_entries_do_not_cause_false_positives_or_mask_missing_files(tmp_path):
    root = tmp_path
    src_with_dirs = root / "with-dirs.epub"
    no_dirs = root / "no-dirs.epub"
    missing_file = root / "missing-file.epub"
    base = root / "base.epub"
    make_bilingual_epub3(base)

    with ZipFile(base) as z_in, ZipFile(src_with_dirs, "w") as z_out:
        z_out.writestr("mimetype", epub_safe.MEDIA_TYPE, compress_type=ZIP_STORED)
        z_out.writestr("META-INF/", b"")
        z_out.writestr("OPS/", b"")
        for info in z_in.infolist():
            if info.filename != "mimetype":
                z_out.writestr(info, z_in.read(info))

    # 1. Removing only explicit directory entries passes comparison
    no_dirs.write_bytes(base.read_bytes())
    diff = epub_safe.compare_epubs(
        src_with_dirs,
        no_dirs,
        expected_added=set(),
        expected_removed=set(),
        expected_changed=set(),
        preserve_spine=True,
        preserve_text=True,
    )
    assert diff["removed"] == []

    # 2. Removing a real file inside a directory fails comparison
    with ZipFile(base) as z_in, ZipFile(missing_file, "w") as z_out:
        for info in z_in.infolist():
            if info.filename != "OPS/figure.png":
                z_out.writestr(info, z_in.read(info))
    with pytest.raises(ValueError, match="Removed members"):
        epub_safe.compare_epubs(src_with_dirs, missing_file, expected_removed=set())

    # 3. Surgical replacement works cleanly on an EPUB with explicit directory entries
    edited = root / "edited-dirs.epub"
    with ZipFile(src_with_dirs) as zf:
        new_opf = zf.read("OPS/package.opf").replace(b"Sample", b"Updated", 1)
    epub_safe.replace_members(src_with_dirs, edited, {"OPS/package.opf": new_opf})
    epub_safe.compare_epubs(
        src_with_dirs,
        edited,
        expected_changed={"OPS/package.opf"},
        expected_added=set(),
        expected_removed=set(),
        preserve_spine=True,
        preserve_text=True,
    )

    # 4. Passing a directory entry as a replacement target is explicitly rejected (no KeyError)
    with pytest.raises(ValueError, match="Cannot replace directory entries"):
        epub_safe.replace_members(src_with_dirs, root / "dir-replace.epub", {"OPS/": b"x"})


def test_assert_no_new_diagnostics_blocks_regressions():
    before = epub_safe.Diagnostics("5.4.0", False, Counter({("WARNING", "W1", "msg", "a.xhtml", None): 1}))
    same = epub_safe.Diagnostics("5.4.0", False, Counter({("WARNING", "W1", "msg", "a.xhtml", None): 1}))
    worse = epub_safe.Diagnostics("5.4.0", False, Counter({("WARNING", "W1", "msg", "a.xhtml", None): 2}))
    epub_safe.assert_no_new_diagnostics(before, same)
    with pytest.raises(ValueError, match="New EPUBCheck diagnostics"):
        epub_safe.assert_no_new_diagnostics(before, worse)


def test_validated_edit_reuses_open_archives_and_rejects_candidate_changes(tmp_path, monkeypatch):
    source, candidate = (tmp_path / f"{name}.epub" for name in ("source", "candidate"))
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        member = "OPS/package.opf"
        opf = archive.read(member).replace(b"Test Author", b"Verified Author")
    opened = []
    parsed = []
    bounded_zip = epub_safe._bounded_zip
    single_package = epub_safe.single_package

    def open_archive(stream):
        opened.append(stream.name)
        return bounded_zip(stream)

    def parse_package(archive):
        parsed.append(archive.filename)
        return single_package(archive)

    def check(path, report):
        if report.name == "metadata.json":
            saved = path.read_bytes()
            path.write_bytes(saved)
        return epub_safe.Diagnostics("5.4.0", False, Counter())

    monkeypatch.setattr(epub_safe, "_bounded_zip", open_archive)
    monkeypatch.setattr(epub_safe, "single_package", parse_package)
    monkeypatch.setattr(epub_safe, "run_epubcheck", check)
    with pytest.raises(ValueError, match="changed after member verification"):
        with epub_safe.checked_package(source, editing=True) as book:
            assert book.digest is not None
            epub_safe.validate_edit(book, candidate, tmp_path / "reports", "metadata", book.digest, {member: opf})
    assert len(opened) == len(parsed) == 2
    assert not candidate.exists()


@pytest.mark.parametrize(
    ("first", "second"),
    [("OPS/A.xhtml", "OPS/a.xhtml"), ("OPS/Caf\u00e9/a.xhtml", "OPS/Cafe\u0301/b.xhtml"), ("OPS/a", "OPS/A/b")],
)
def test_zip_rejects_portable_path_conflicts(first, second):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("mimetype", epub_safe.MEDIA_TYPE, compress_type=ZIP_STORED)
        archive.writestr(first, b"first")
        archive.writestr(second, b"second")
    with ZipFile(stream) as archive, pytest.raises(ValueError, match="ZIP filesystem path conflict"):
        epub_safe.check_zip(archive, stream)


def test_exact_member_removal(tmp_path):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_bilingual_epub3(source)
    digest = epub_safe.sha256_file(source)
    with ZipFile(source) as archive:
        member = "OPS/ch1.xhtml"
        assert member in archive.namelist()
    report = epub_safe.replace_members(source, output, {}, removals={member})
    assert set(report["removed"]) == {member}
    comparison = epub_safe.compare_epubs(source, output, expected_changed=set(), expected_removed={member})
    assert comparison["removed"] == [member]
    assert epub_safe.sha256_file(source) == digest


@pytest.mark.parametrize("member", ["mimetype", "META-INF/container.xml", "missing.xhtml"])
def test_invalid_member_removal(tmp_path, member):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_bilingual_epub3(source)
    with pytest.raises(ValueError):
        epub_safe.replace_members(source, output, {}, removals={member})
    assert not output.exists()


def test_validate_edit_rejects_bad_structure_before_external_checks(tmp_path, monkeypatch):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf").replace(b'idref="ch1"', b'idref="missing"')
    monkeypatch.setattr(epub_safe, "run_epubcheck", lambda *_: pytest.fail("Unexpected external validator"))
    with pytest.raises(ValueError, match="Unresolved spine idref"):
        epub_safe.validate_edit(
            source,
            output,
            tmp_path / "reports",
            "structure",
            epub_safe.sha256_file(source),
            {"OPS/package.opf": opf},
            preserve_spine=False,
            preserve_text=False,
            preserve_links=False,
        )
    assert not output.exists()


def test_validate_edit_rejects_stale_digest_before_external_checks(tmp_path, monkeypatch):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_bilingual_epub3(source)
    monkeypatch.setattr(epub_safe, "run_epubcheck", lambda *_: pytest.fail("Unexpected external validator"))
    with pytest.raises(ValueError, match="Source EPUB changed before editing"):
        epub_safe.validate_edit(
            source, output, tmp_path / "reports", "structure", "0" * 64, {"OPS/ch1.xhtml": b"<html/>"}
        )
    assert not output.exists()


def test_metadata_phase_cannot_disable_fidelity_checks(tmp_path):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    with pytest.raises(ValueError, match="require all fidelity checks"):
        epub_safe.validate_edit(source, output, tmp_path / "reports", "metadata", "0" * 64, {}, preserve_text=False)


def test_candidate_size_limit_checked_before_staging(tmp_path, monkeypatch):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        total = sum(info.file_size for info in archive.infolist())
    monkeypatch.setattr(epub_safe, "LIMIT_TOTAL", total)
    with patch.object(epub_safe, "TemporaryDirectory") as staging:
        with pytest.raises(ValueError, match="Candidate ZIP expanded size"):
            epub_safe.replace_members(source, output, {}, additions={"OPS/extra.txt": b"x"})
        staging.assert_not_called()
    assert not output.exists()


def test_epubcheck_rejects_changed_input_even_with_restored_bytes(tmp_path):
    source = tmp_path / "source.epub"
    report = tmp_path / "check.json"
    executable = tmp_path / "validator"
    make_bilingual_epub3(source)
    before = epub_safe.sha256_file(source)
    executable.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "book = Path(sys.argv[-1])\n"
        "data = book.read_bytes()\n"
        "book.write_bytes(data)\n"
        "os.utime(book, ns=(1_000_000_000, 1_000_000_000))\n"
        "Path(sys.argv[-2]).write_text(json.dumps({'checker': {'path': str(book), "
        "'checkerVersion': 'fixture', 'nFatal': 0, 'nError': 0, 'nWarning': 0}, 'messages': []}))\n"
    )
    executable.chmod(0o700)
    with pytest.raises(ValueError, match="EPUB changed during EPUBCheck"):
        epub_safe.run_epubcheck(source, report, str(executable))
    assert epub_safe.sha256_file(source) == before
    assert not report.exists()


def test_fidelity_rejects_multiple_package_renditions(tmp_path):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        container = archive.read(epub_safe.CONTAINER).replace(
            b"</rootfiles>",
            b'<rootfile full-path="OPS/other.opf" media-type="application/oebps-package+xml"/></rootfiles>',
        )
        package = archive.read("OPS/package.opf")
    epub_safe.replace_members(source, candidate, {epub_safe.CONTAINER: container}, additions={"OPS/other.opf": package})
    with pytest.raises(ValueError, match="single OPF package"):
        epub_safe.compare_epubs(source, candidate, preserve_spine=True)


def test_compare_rejects_fragment_in_spine_manifest_href(tmp_path):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf").replace(b'href="ch1.xhtml"', b'href="ch1.xhtml#fn1"')
    epub_safe.replace_members(source, candidate, {"OPS/package.opf": opf})
    with pytest.raises(ValueError, match="invalid spine resource"):
        epub_safe.compare_epubs(source, candidate, preserve_spine=True)


def test_streamed_reading_hash_matches_previous_format():
    from hashlib import sha256

    from bookrefine.scripts.epub_text import _hash_reading_text

    body = epub_safe.parse_xml(
        b'<body xmlns="http://www.w3.org/1999/xhtml"><p> First <em>line</em> </p>'
        b"<p>Second</p><pre>a\n  b</pre><p>Third</p></body>"
    ).getroot()
    expected = "First line\nSecond\n\x1fa\n  b\x1f\nThird"
    assert _hash_reading_text(body) == sha256(expected.encode()).hexdigest()


def test_reused_source_report_path_must_be_unused(tmp_path, monkeypatch):
    source = tmp_path / "source.epub"
    make_bilingual_epub3(source)
    (tmp_path / "source-reused.json").write_text("{}")
    monkeypatch.setattr(epub_safe, "run_epubcheck", lambda *_: pytest.fail("Unexpected validator call"))
    with epub_safe.checked_package(source, editing=True) as book:
        with pytest.raises(ValueError, match="unused EPUBCheck report paths"):
            epub_safe._source_diagnostics(book, tmp_path)


def test_epubcheck_missing_tool_points_to_the_log(tmp_path):
    from bookrefine.scripts.cli_support import CommandError

    source, report = tmp_path / "source.epub", tmp_path / "report.json"
    make_bilingual_epub3(source)
    with pytest.raises(CommandError) as caught:
        epub_safe.run_epubcheck(source, report, str(tmp_path / "missing-epubcheck"))
    assert caught.value.code == "TOOL_UNAVAILABLE" and caught.value.stage == "epubcheck"
    log = report.with_suffix(".log")
    assert caught.value.report == log and log.is_file() and not report.exists()


def test_verify_file_rejects_replacement_with_identical_bytes(tmp_path, monkeypatch):
    path = tmp_path / "book.epub"
    path.write_bytes(b"original")
    digest = epub_safe.sha256_file(path)
    real_digest = epub_safe.file_digest

    def replace_during_hash(stream, algorithm):
        value = real_digest(stream, algorithm)
        replacement = path.with_suffix(".tmp")
        replacement.write_bytes(b"original")
        replacement.replace(path)
        return value

    monkeypatch.setattr(epub_safe, "file_digest", replace_during_hash)
    with pytest.raises(ValueError, match="changed"):
        epub_safe.verify_file(path, digest, "changed")


def test_fidelity_rejects_duplicate_manifest_resource(tmp_path):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf").replace(
            b"</manifest>", b'<item id="alias" href="ch1.xhtml" media-type="image/svg+xml"/></manifest>'
        )
    epub_safe.replace_members(source, candidate, {"OPS/package.opf": opf})
    with pytest.raises(ValueError, match="Duplicate OPF manifest resource"):
        epub_safe.compare_epubs(source, candidate, preserve_text=True)


def test_fidelity_requires_xhtml_document_root(tmp_path):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        chapter = archive.read("OPS/ch1.xhtml").replace(b"<html ", b"<fake ", 1).replace(b"</html>", b"</fake>")
    epub_safe.replace_members(source, candidate, {"OPS/ch1.xhtml": chapter})
    with pytest.raises(ValueError, match="Invalid spine XHTML document"):
        epub_safe.compare_epubs(source, candidate, preserve_text=True)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"<html ", b'<html xml:base="other/" '),
        (b"</head>", b'<base href="other/"/></head>'),
        (b'src="figure.png"', b'src="figure.png" srcset="other.png 2x"'),
        (b'id="fn1"', b'id="fn1" xml:id="other"'),
        (b"<body>", b'<body xml:base="other/">'),
    ],
)
def test_link_fidelity_includes_base_and_resource_attributes(tmp_path, old, new):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    member = "OPS/ch1.xhtml"
    with ZipFile(source) as archive:
        chapter = archive.read(member)
    assert old in chapter
    epub_safe.replace_members(source, candidate, {member: chapter.replace(old, new, 1)})
    with pytest.raises(ValueError, match="Reading links or link targets changed"):
        epub_safe.compare_epubs(source, candidate, preserve_links=True)


def test_comparison_rejects_source_changed_while_inspecting_candidate(tmp_path, monkeypatch):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    make_bilingual_epub3(candidate, title="Candidate")
    original = epub_safe.archive_hashes

    def inspect(archive):
        if archive.filename == str(candidate):
            with source.open("ab") as stream:
                stream.write(b"changed")
        return original(archive)

    monkeypatch.setattr(epub_safe, "archive_hashes", inspect)
    with pytest.raises(ValueError, match="EPUB changed during comparison"):
        epub_safe.compare_epubs(source, candidate)


@pytest.mark.parametrize(
    ("limit", "message"),
    [
        ("LIMIT_CENTRAL_DIRECTORY", "central directory exceeds size limit"),
        ("LIMIT_ENTRIES", "ZIP entry count outside supported limits"),
    ],
)
def test_central_directory_limits_apply_before_zipfile_allocation(tmp_path, monkeypatch, limit, message):
    source = tmp_path / "source.epub"
    make_bilingual_epub3(source)
    monkeypatch.setattr(epub_safe, limit, 1)
    monkeypatch.setattr(epub_safe, "ZipFile", lambda *_: pytest.fail("Unexpected ZIP allocation"))
    with pytest.raises(ValueError, match=message):
        with epub_safe.checked_epub(source):
            pytest.fail("Unexpected archive")


def test_central_directory_rejects_underreported_entry_count(tmp_path):
    source = tmp_path / "source.epub"
    make_bilingual_epub3(source)
    with source.open("r+b") as stream:
        stream.seek(-22, os.SEEK_END)
        record = bytearray(stream.read(22))
        struct.pack_into("<2H", record, 8, 1, 1)
        stream.seek(-22, os.SEEK_END)
        stream.write(record)
    with pytest.raises(ValueError, match="central directory entry count"):
        with epub_safe.checked_epub(source):
            pytest.fail("Unexpected archive")


def test_central_directory_accepts_zip64(tmp_path, monkeypatch):
    import zipfile

    source = tmp_path / "source.epub"
    monkeypatch.setattr(zipfile, "ZIP64_LIMIT", 128)
    make_bilingual_epub3(source)
    with epub_safe.checked_epub(source) as archive:
        assert "OPS/ch1.xhtml" in archive.namelist()


@pytest.mark.parametrize("alteration", ["none", "truncate", "grow", "same_size"])
def test_staged_replacements_preserve_exact_bytes(tmp_path, alteration):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_bilingual_epub3(source)
    member = "OPS/ch1.xhtml"
    data = b"replacement"
    staged = epub_safe._StagedMember.write(tmp_path / "staged", data)
    if alteration == "truncate":
        staged.path.write_bytes(data[:-1])
    elif alteration == "grow":
        staged.path.write_bytes(data + b"x")
    elif alteration == "same_size":
        staged.path.write_bytes(b"x" * len(data))
    if alteration != "none":
        with pytest.raises(ValueError, match="Staged replacement|Written archive members"):
            with epub_safe._stage_members(source, output, {member: staged}):
                pytest.fail("Unexpected candidate")
        assert not output.exists()
    else:
        with epub_safe._stage_members(source, output, {member: staged}) as edit:
            assert edit.candidate.archive.read(member) == data


def test_checked_package_rejects_stale_snapshot(tmp_path):
    source = tmp_path / "source.epub"
    make_bilingual_epub3(source)
    with epub_safe.checked_package(source, editing=True) as book:
        replacement = tmp_path / "replacement.epub"
        replacement.write_bytes(source.read_bytes())
        replacement.replace(source)
        with pytest.raises(ValueError, match="changed after package inspection"):
            with epub_safe.checked_package(book, editing=True):
                pytest.fail("Unexpected reuse of stale package")


@pytest.mark.parametrize(
    ("element", "attribute"),
    [("a", "href"), ("img", "src"), ("img", "srcset"), ("video", "poster")],
)
def test_reading_links_preserve_base_scope_and_empty_references(element, attribute):
    from bookrefine.scripts.epub_text import _hash_reading_links

    def fingerprint(content):
        doc = epub_safe.parse_xml(
            f'<html xmlns="{epub_safe.XHTML}"><head/><body>{content}</body></html>'.encode()
        ).getroot()
        return _hash_reading_links(epub_safe.required(doc, epub_safe.tag(epub_safe.XHTML, "body")))

    reference = f'<{element} {attribute}="resource"/>'
    before = f'<div xml:base="other/">{reference}</div>'
    moved_base = f'<div xml:base="other/"/><div>{reference}</div>'
    wrapped = f'<div xml:base="other/"><span>{reference}</span></div>'
    assert fingerprint(before) != fingerprint(moved_base)
    assert fingerprint(before) == fingerprint(wrapped)
    assert fingerprint(f'<{element} {attribute}=""/>') != fingerprint(f"<{element}/>")
    assert fingerprint(f'<{element} id=""/>') == fingerprint(f"<{element}/>")
