import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from zipfile import ZipFile

import pytest

from bookrefine.scripts import epub_review, epub_safe
from bookrefine.scripts.epub_edit import edit_metadata, replace_cover
from bookrefine.scripts.epub_migrate import _unused_name, migrate_epub2
from bookrefine.scripts.epub_native import run_native, validate_native_report
from bookrefine.scripts.epub_review import check_layout
from bookrefine.scripts.epub_workflow import edit_book, main
from bookrefine.scripts.weread.cli import main as weread_main
from tests.epub_fixtures import make_bilingual_epub3, make_multichapter_epub2, make_valid_png


def test_legacy_migration_repairs_ncx_and_standard_entity_without_changing_body(tmp_path):
    base = tmp_path / "fixture.epub"
    src = tmp_path / "legacy.epub"
    dest = tmp_path / "migrated.epub"
    make_multichapter_epub2(base)
    chapter = "OEBPS/ch1.xhtml"
    ncx = "OEBPS/toc.ncx"
    stylesheet = "OEBPS/book.css"
    css = b"p { max-width: 80%; }"
    with ZipFile(base) as archive:
        opf = archive.read("OEBPS/content.opf").replace(
            b"</manifest>", b'<item id="style" href="book.css" media-type="text/css"/></manifest>'
        )
        ncx_data = archive.read(ncx).replace(b"urn:uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", b"uid")
        doc = archive.read(chapter).replace(b"<p>", b"<p>&nbsp;")
        doc = doc.replace("<title>第一章</title>".encode(), b"<title>&#x20;</title>")
    epub_safe.replace_members(
        base, src, {chapter: doc, ncx: ncx_data, "OEBPS/content.opf": opf}, additions={stylesheet: css}
    )
    result = migrate_epub2(src, dest, tmp_path / "report")
    assert result["reading_text_changes"] == result["reading_link_changes"] == []
    with ZipFile(dest) as archive:
        assert "\xa0" in archive.read(chapter).decode()
        assert archive.read(stylesheet) == css
        assert b'content="urn:uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"' in archive.read(ncx)
    assert epub_safe.run_epubcheck(dest, tmp_path / "result.json").occurrences == {}


@pytest.mark.parametrize(("width", "height"), [(32, 48), (2400, 2400)])
def test_user_selected_cover_is_exempt_from_platform_dimensions(tmp_path, width, height):
    source = tmp_path / "source.epub"
    output = tmp_path / "covered.epub"
    image = tmp_path / "selected.png"
    make_bilingual_epub3(source)
    image.write_bytes(make_valid_png(width, height))
    assert replace_cover(source, output, tmp_path / "reports", image)["action"] == "replace"
    with ZipFile(source) as before, ZipFile(output) as after:
        assert before.read("OPS/ch1.xhtml") == after.read("OPS/ch1.xhtml")
        assert after.read("OPS/cover.png") == image.read_bytes()


def test_cover_rejects_corrupt_input(tmp_path):
    source = tmp_path / "source.epub"
    image = tmp_path / "corrupt.png"
    make_bilingual_epub3(source)
    image.write_bytes(make_valid_png(32, 48)[:33])
    with pytest.raises(ValueError, match="decoding failed"):
        replace_cover(source, tmp_path / "output.epub", tmp_path / "reports", image)


def test_cover_cli_declares_new_cover_without_overwriting_other_resources(tmp_path, capsys):
    template, source, output = (tmp_path / f"{name}.epub" for name in ("template", "source", "output"))
    image = tmp_path / "selected.png"
    opf = "OPS/package.opf"
    occupied = "OPS/BookRefine-Cover.png"
    make_bilingual_epub3(template)
    image.write_bytes(make_valid_png(45, 60))
    with ZipFile(template) as archive:
        package = (
            archive.read(opf)
            .replace(b' properties="cover-image"', b"")
            .replace(b'id="cov" href="cover.png"', b'id="bookrefine-cover" href="BookRefine-Cover.png"')
        )
        previous = archive.read("OPS/cover.png")
    epub_safe.replace_members(
        template, source, {opf: package}, additions={occupied: previous}, removals={"OPS/cover.png"}
    )
    original = source.read_bytes()
    assert (
        main(["replace-cover", str(source), str(output), "--image", str(image), "--reports", str(tmp_path / "reports")])
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["action"] == "replace" and all(result["fidelity_checks"].values())
    assert source.read_bytes() == original
    assert main(["inspect", str(output)]) == 0
    cover = json.loads(capsys.readouterr().out)["cover"]
    assert cover == {"member": "OPS/bookrefine-cover-1.png", "media_type": "image/png"}
    with ZipFile(output) as archive:
        assert archive.read(cover["member"]) == image.read_bytes()
        assert archive.read(occupied) == previous
        assert b'id="bookrefine-cover-1"' in archive.read(opf)
    epub_safe.compare_epubs(
        source,
        output,
        expected_changed={opf},
        expected_added={cover["member"]},
        preserve_spine=True,
        preserve_text=True,
        preserve_links=True,
    )


def test_raster_reports_gif_without_frames_as_invalid(tmp_path):
    # A GIF header and global palette followed by the trailer, without any image frames.
    (tmp_path / "empty.gif").write_bytes(bytes.fromhex("47494638396101000100800000000000ffffff3b"))
    assert run_native("raster", tmp_path, {"empty.gif": "image/gif"}) == [
        {"member": "empty.gif", "status": "invalid_image"}
    ]


def test_metadata_cli_migrates_epub2(tmp_path, capsys):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_multichapter_epub2(source)
    args = ["metadata", str(source), str(output), "--title", "Verified title", "--reports", str(tmp_path / "reports")]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["migrated"] is True and result["status"] == "pass"
    assert result["output"] == str(output)
    assert result["fidelity_checks"] == {"links": True, "spine": True, "text": True}
    with epub_safe.checked_epub(output) as archive:
        _, package = epub_safe.single_package(archive)
        assert package.get("version") == "3.0"


def test_epub2_edit_book_accepts_the_legacy_callback_result(tmp_path):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_multichapter_epub2(source)

    def legacy_edit(book, candidate, reports):
        result = edit_metadata(book, candidate, reports, {"title": "Verified title"})
        return {"action": result["action"], "candidate_sha256": result["candidate_sha256"]}

    result = edit_book(source, output, tmp_path / "reports", legacy_edit)
    assert result["action"] == "edit" and result["migrated"] is True
    assert result["candidate_sha256"] == epub_safe.sha256_file(output)


def test_metadata_cli_reuses_checked_package(tmp_path, capsys, monkeypatch):
    source = tmp_path / "source.epub"
    make_bilingual_epub3(source)
    parse_package = epub_safe.single_package
    with epub_safe.checked_epub(source) as archive:
        title = parse_package(archive)[1].findtext(f".//{{{epub_safe.DC}}}title")
    assert title
    inspected = []

    def inspect(archive):
        inspected.append(archive)
        return parse_package(archive)

    monkeypatch.setattr(epub_safe, "single_package", inspect)
    assert (
        main(
            [
                "metadata",
                str(source),
                str(tmp_path / "out.epub"),
                "--title",
                title,
                "--reports",
                str(tmp_path / "reports"),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == {"action": "keep", "status": "unchanged"}
    assert len(inspected) == 1


@pytest.mark.parametrize("entry_point", [main, weread_main])
def test_invalid_cli_arguments_return_json_without_echoing_input(entry_point, capsys):
    with pytest.raises(SystemExit) as error:
        entry_point(["private-input"])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err) == {
        "error": "Argument command: invalid choice.",
        "code": "INVALID_ARGUMENTS",
        "stage": "arguments",
    }


@pytest.mark.parametrize(
    ("entry_point", "args", "diagnostic"),
    [
        (main, ["metadata", "source.epub", "output.epub"], "Missing required arguments: --reports."),
        (main, ["metadata", "source.epub", "output.epub", "--reports"], "Argument --reports: expected one argument."),
        (weread_main, ["search", "book", "--context", "test", "--scope", "24311"], "Argument --scope: invalid choice."),
        (
            weread_main,
            ["search", "book", "--context", "test", "--count", "private-input"],
            "Argument --count: invalid int value.",
        ),
        (weread_main, ["auth", "set", "--secret=private-input"], "Unrecognized arguments."),
    ],
)
def test_cli_reports_argument_syntax_without_echoing_values(entry_point, args, diagnostic, capsys):
    with pytest.raises(SystemExit) as error:
        entry_point(args)
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err) == {"error": diagnostic, "code": "INVALID_ARGUMENTS", "stage": "arguments"}


def test_cli_without_lxml_reports_unavailable_runtime():
    skill = Path(__file__).resolve().parents[1] / "bookrefine"
    result = subprocess.run(
        [sys.executable, "-E", "-S", "-m", "scripts.epub_workflow", "inspect", "source.epub"],
        cwd=skill,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 1 and not result.stdout
    error = json.loads(result.stderr)
    assert error["code"] == "TOOL_UNAVAILABLE" and error["stage"] == "runtime"


@pytest.mark.parametrize(
    "fixture,version,ch_count", [(make_multichapter_epub2, "2.0", 2), (make_bilingual_epub3, "3.0", 1)]
)
def test_inspect_reports_package_without_hashing_or_external_checks(
    tmp_path, monkeypatch, capsys, fixture, version, ch_count
):
    source = tmp_path / "source.epub"
    fixture(source)
    original = source.read_bytes()

    def unexpected(*_args, **_kwargs):
        pytest.fail("Package inspection must not hash, render, or invoke EPUBCheck")

    monkeypatch.setattr(epub_safe, "file_digest", unexpected)
    monkeypatch.setattr(epub_safe, "run_epubcheck", unexpected)
    monkeypatch.setattr(epub_review, "run_native", unexpected)
    assert main(["inspect", str(source)]) == 0
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert not captured.err
    assert result["status"] == "pass" and result["version"] == version and result["scope"] == "package"
    assert result["protected"] is False and result["metadata"]["title"]
    assert result["spine"]["xhtml"] == ch_count and result["spine"]["first_linear_xhtml"]
    assert result["cover"]["media_type"] == "image/png" and result["navigation"]["member"]
    assert "output" not in result and "candidate_sha256" not in result
    assert source.read_bytes() == original and list(tmp_path.iterdir()) == [source]


def test_inspect_reports_incomplete_or_protected_input(tmp_path, capsys):
    source, incomplete = tmp_path / "source.epub", tmp_path / "incomplete.epub"
    make_bilingual_epub3(source)
    epub_safe.replace_members(source, incomplete, {}, removals={"OPS/ch1.xhtml"})
    assert main(["inspect", str(incomplete)]) == 1
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["status"] == "incomplete" and result["issues"] == ["unresolved_spine"]
    assert not captured.err
    with ZipFile(source, "a") as archive:
        archive.writestr("META-INF/encryption.xml", b"<encrypted/>")
    assert main(["inspect", str(source)]) == 1
    captured = capsys.readouterr()
    assert not captured.out and json.loads(captured.err)["code"] == "PROTECTED_EPUB"


@pytest.mark.parametrize("legacy", [False, True])
def test_inspect_reports_missing_cover_declaration(tmp_path, capsys, legacy):
    template, source = (tmp_path / f"{name}.epub" for name in ("template", "source"))
    if legacy:
        make_multichapter_epub2(template)
        member, marker = "OEBPS/content.opf", b'<meta name="cover" content="cov"/>'
    else:
        make_bilingual_epub3(template)
        member, marker = "OPS/package.opf", b' properties="cover-image"'
    with ZipFile(template) as archive:
        opf = archive.read(member)
    assert marker in opf
    epub_safe.replace_members(template, source, {member: opf.replace(marker, b"")})
    assert main(["inspect", str(source)]) == 1
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert not captured.err
    assert result["status"] == "incomplete" and result["issues"] == ["missing_cover"]
    assert result["cover"] is None


def test_inspect_reports_invalid_declarations_and_limits_metadata(tmp_path, capsys):
    source, candidate = (tmp_path / f"{name}.epub" for name in ("source", "candidate"))
    make_bilingual_epub3(source)
    opf = "OPS/package.opf"
    with ZipFile(source) as archive:
        package = archive.read(opf)
    package = package.replace(b'media-type="image/png"', b'media-type="text/plain"', 1)
    package = package.replace(b'href="nav.xhtml"', b'href="nav.xhtml?bad"')
    package = package.replace(b"<dc:title>", b"<dc:title>" + b"x" * 256)
    package = package.replace(b"</dc:title>", b"</dc:title><dc:title>Other title</dc:title>")
    epub_safe.replace_members(source, candidate, {opf: package})
    assert main(["inspect", str(candidate)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "incomplete" and result["issues"] == ["unresolved_cover", "unresolved_navigation"]
    assert result["cover"] is None and result["navigation"] is None
    assert result["metadata"]["title"] == "x" * 256


@pytest.mark.parametrize(("historical", "code"), [(True, "REVIEW_REQUIRED"), (False, "EPUBCHECK_DIAGNOSTICS")])
def test_metadata_cli_reports_conflict_and_epubcheck_diagnostics(tmp_path, capsys, monkeypatch, historical, code):
    from collections import Counter

    source = tmp_path / "source.epub"
    output = tmp_path / "candidate.epub"
    reports = tmp_path / "reports"
    make_bilingual_epub3(source)
    args = ["metadata", str(source), str(output), "--title", "Verified title", "--reports", str(reports)]
    output.write_bytes(b"existing")
    assert main(args) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "OUTPUT_CONFLICT"
    assert output.read_bytes() == b"existing"
    output.unlink()

    def diagnostics(_source, report):
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("{}")
        occurrences = Counter()
        if historical or report.name == "metadata.json":
            occurrences[("WARNING", "W1", "warning", None, None)] = 1
        return epub_safe.Diagnostics("fixture", False, occurrences)

    monkeypatch.setattr(epub_safe, "run_epubcheck", diagnostics)
    assert main(args) == 1
    result = capsys.readouterr()
    error = json.loads(result.err)
    assert error["code"] == code and error["stage"] == "epubcheck"
    assert Path(error["report"]).is_file() and not result.out and not output.exists()


def test_epub2_layout_failure_omits_discarded_migration_report(tmp_path, capsys, monkeypatch):
    from bookrefine.scripts.cli_support import CommandError

    source = tmp_path / "source.epub"
    make_multichapter_epub2(source)
    generated = []

    def fail(_book, _output, directory):
        directory.mkdir()
        report = directory / "migration.json"
        report.write_text("{}")
        generated.append(report)
        raise CommandError("Migration validation failed", "EPUBCHECK_FAILED", stage="epubcheck", report=report)

    monkeypatch.setattr("bookrefine.scripts.epub_migrate.migrate_epub2", fail)
    assert main(["layout", str(source)]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err) == {
        "error": "Migration validation failed",
        "code": "EPUBCHECK_FAILED",
        "stage": "epubcheck",
    }
    assert len(generated) == 1 and not generated[0].exists()


def amend_book(source, output, *, chapter="", additions=None, manifest=""):
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf")
        text = archive.read("OPS/ch1.xhtml")
    if manifest:
        opf = opf.replace(b"</manifest>", manifest.encode() + b"</manifest>")
    if chapter:
        text = text.replace(b"</body>", chapter.encode() + b"</body>")
    with ZipFile(source) as archive:
        changed = {
            member: data
            for member, data in {"OPS/package.opf": opf, "OPS/ch1.xhtml": text}.items()
            if archive.read(member) != data
        }
    epub_safe.replace_members(source, output, changed, additions=additions)


def test_webkit_measures_scroll_and_missing_svg_and_blocks_requests_and_scripts(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        count = 0

        def do_GET(self):
            type(self).count += 1
            self.send_error(404)

    raw = tmp_path / "raw.epub"
    source = tmp_path / "preview.epub"
    make_bilingual_epub3(raw)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            port = server.server_address[1]
            html = (
                '<div style="overflow-x:auto"><img alt="Pan" style="width:700px" src="cover.asset"/></div>'
                '<img id="figure-check" alt="Wide" style="width:450px" src="figure.png"/>'
                '<script>document.getElementById("figure-check").style.width = "2000px";</script>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="25" height="25">'
                '<image width="25" height="25" href="missing.png"/></svg>'
                f'<img alt="External" src="http://127.0.0.1:{port}/never.png"/>'
            )
            amend_book(
                raw,
                source,
                chapter=html,
                additions={"OPS/cover.asset": make_valid_png(16, 24)},
                manifest='<item id="alias" href="cover.asset" media-type="image/png"/>',
            )
            result = check_layout(source, ["OPS/ch1.xhtml"])
        finally:
            server.shutdown()
            worker.join()
    assert Handler.count == 0
    assert result["status"] == "review"
    narrow, wide = result["checks"]
    assert (narrow["width"], wide["width"]) == (390, 900)
    assert narrow["overflow"] and not wide["overflow"]
    assert narrow["missing_images"] == wide["missing_images"] == 2
    assert any(img["loaded"] and img["width"] == 700 for img in narrow["images"])
    assert any(img["loaded"] and img["width"] == 450 for img in wide["images"])


def test_cover_reference_in_body_does_not_exempt_chapter(tmp_path):
    raw = tmp_path / "raw.epub"
    source = tmp_path / "preview.epub"
    make_bilingual_epub3(raw)
    amend_book(raw, source, chapter='<img alt="Cover" style="width:700px" src="cover.png"/>')
    result = check_layout(source, ["OPS/ch1.xhtml"])
    assert result["cover_page"] is None
    assert result["status"] == "review"


def test_layout_reports_fixed_page_and_pixel_limit(tmp_path):
    raw = tmp_path / "raw.epub"
    fixed = tmp_path / "fixed.epub"
    make_bilingual_epub3(raw)
    with ZipFile(raw) as archive:
        opf = archive.read("OPS/package.opf")
    changed = opf.replace(b"</metadata>", b'<meta property="rendition:layout">pre-paginated</meta></metadata>')
    oversized = make_valid_png(2400, 2400)
    epub_safe.replace_members(raw, fixed, {"OPS/package.opf": changed, "OPS/figure.png": oversized})
    result = check_layout(fixed, ["OPS/ch1.xhtml"])
    assert result["status"] == "incomplete"
    assert result["checks"] == []
    assert result["skipped_fixed_layout"] == ["OPS/ch1.xhtml"]
    assert result["oversize_images"] == ["OPS/figure.png"]


def test_native_report_does_not_use_framework_stdout(tmp_path, monkeypatch):
    monkeypatch.setattr("bookrefine.scripts.epub_native.native_binary", lambda _: tmp_path / "preview")

    def noisy_framework(argv, **options):
        assert options["stdout"] == subprocess.DEVNULL
        assert options["stderr"] == subprocess.DEVNULL
        request = json.loads(Path(argv[2]).read_text())
        assert request == {"version": 1, "mode": "raster", "types": {"image.png": "image/png"}, "members": []}
        Path(argv[3]).write_text('[{"member":"image.png","status":"ok","dimensions":[1,2],"frame_count":1}]')

    monkeypatch.setattr(subprocess, "run", noisy_framework)
    assert run_native("raster", tmp_path, {"image.png": "image/png"}) == [
        {"member": "image.png", "status": "ok", "dimensions": [1, 2], "frame_count": 1}
    ]


@pytest.mark.parametrize(
    ("mode", "records", "types", "members"),
    [
        ("raster", [{"member": "image.png", "status": "ok"}], {"image.png": "image/png"}, ()),
        ("raster", [{"member": "other.png", "status": "invalid_image"}], {"image.png": "image/png"}, ()),
        ("layout", [{"member": "page.xhtml", "width": 390, "incomplete": True}], {}, ("page.xhtml",)),
        (
            "layout",
            [{"member": "page.xhtml", "width": width} for width in (390, 900)],
            {},
            ("page.xhtml",),
        ),
    ],
)
def test_native_report_rejects_malformed_measurements(mode, records, types, members):
    with pytest.raises(ValueError, match="Native|native"):
        validate_native_report(mode, records, types, members)


def test_missing_manifest_document_is_reported_without_rendering(tmp_path, monkeypatch):
    raw = tmp_path / "raw.epub"
    source = tmp_path / "missing.epub"
    make_bilingual_epub3(raw)
    amend_book(
        raw,
        source,
        manifest='<item id="missing" href="missing.xhtml" media-type="application/xhtml+xml"/>',
    )
    monkeypatch.setattr("bookrefine.scripts.epub_review.run_native", lambda *args: [])
    result = check_layout(source, ["OPS/missing.xhtml"])
    assert result["status"] == "incomplete"
    assert "OPS/missing.xhtml" in result["unavailable_members"]


def test_non_xhtml_spine_is_not_reported_as_complete(tmp_path, monkeypatch):
    raw = tmp_path / "raw.epub"
    source = tmp_path / "unsupported.epub"
    make_bilingual_epub3(raw)
    with ZipFile(raw) as archive:
        opf = archive.read("OPS/package.opf")
    opf = opf.replace(b"</spine>", b'<itemref idref="fig"/></spine>')
    epub_safe.replace_members(raw, source, {"OPS/package.opf": opf})

    def fake_native(mode, stage, types, *members):
        if mode == "raster":
            return []
        return [
            {
                "member": member,
                "width": width,
                "viewport_width": width,
                "content_width": width,
                "viewport_height": 780,
                "content_height": 780,
                "viewport_escapes": False,
                "images": [],
            }
            for member in members
            for width in (390, 900)
        ]

    monkeypatch.setattr("bookrefine.scripts.epub_review.run_native", fake_native)
    result = check_layout(source, ["OPS/ch1.xhtml"])
    assert len(result["checks"]) == 2
    assert result["status"] == "incomplete"
    assert result["unsupported_spine_ids"] == ["fig"]
    assert result["coverage"]["scope"] == "explicit"
    assert result["coverage"]["selected_members"] == ["OPS/ch1.xhtml"]
    assert result["coverage"]["completed_measurements"] == 2
    assert result["coverage"]["whole_book_layout_verified"] is False


def test_migrate_then_edit_reuses_verified_epubcheck_result(tmp_path, monkeypatch, capsys):
    source = tmp_path / "source.epub"
    output = tmp_path / "output.epub"
    reports = tmp_path / "reports"
    make_multichapter_epub2(source)
    original = epub_safe.run_epubcheck
    calls = []

    def check(book, report, executable="epubcheck"):
        calls.append(report)
        return original(book, report, executable)

    monkeypatch.setattr(epub_safe, "run_epubcheck", check)
    assert main(["metadata", str(source), str(output), "--title", "New title", "--reports", str(reports)]) == 0
    assert json.loads(capsys.readouterr().out)["migrated"] is True
    assert len(calls) == 3
    reused = json.loads((reports / "edit" / "source-reused.json").read_text())
    assert reused["report"] == str((reports / "migration" / "migration.json").resolve())
    assert reused["checker_version"]
    assert reused["report_sha256"] == epub_safe.sha256_file(reports / "migration" / "migration.json")


def test_preview_staging_prioritizes_requested_page(tmp_path, monkeypatch):
    archive_path = tmp_path / "resources.zip"
    stage = tmp_path / "stage"
    stage.mkdir()
    with ZipFile(archive_path, "w") as archive:
        archive.writestr("a.css", b"1234")
        archive.writestr("z.xhtml", b"abcd")
    types = {"a.css": "text/css", "z.xhtml": "application/xhtml+xml"}
    monkeypatch.setattr(epub_review, "MAX_PREVIEW_BYTES", 5)
    with ZipFile(archive_path) as archive:
        skipped = epub_review.stage_members(archive, stage, types, priority=["z.xhtml"])
    assert skipped == ["a.css"]
    assert types == {"z.xhtml": "application/xhtml+xml"}
    assert (stage / "z.xhtml").read_bytes() == b"abcd"


def test_landmark_does_not_exempt_body_chapter(tmp_path, monkeypatch):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        nav = archive.read("OPS/nav.xhtml").replace(
            b"</body>",
            b'<nav epub:type="landmarks"><ol><li><a epub:type="cover" href="ch1.xhtml">'
            b"Cover</a></li></ol></nav></body>",
        )
    epub_safe.replace_members(source, candidate, {"OPS/nav.xhtml": nav})
    monkeypatch.setattr(epub_review, "run_native", lambda *_: [])
    result = check_layout(candidate, ["OPS/ch1.xhtml"])
    assert result["cover_page"] is None


def test_unchanged_cover_skips_native_decode(tmp_path, monkeypatch):
    from bookrefine.scripts import epub_edit

    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    image = tmp_path / "cover.png"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        image.write_bytes(archive.read("OPS/cover.png"))
    monkeypatch.setattr(epub_edit, "run_native", lambda *_: pytest.fail("Unexpected native decoding"))
    assert replace_cover(source, output, tmp_path / "reports", image) == {"action": "keep"}
    assert not output.exists()


def test_malformed_preview_chapter_is_not_staged(tmp_path, monkeypatch):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    member = "OPS/ch1.xhtml"
    epub_safe.replace_members(source, candidate, {member: b"<html>"})

    def fake_native(mode, stage, types, *members):
        assert mode == "raster"
        assert member not in types
        assert not (stage / member).exists()
        return []

    monkeypatch.setattr(epub_review, "run_native", fake_native)
    result = check_layout(candidate, [member])
    assert result["status"] == "incomplete"
    assert member in result["unavailable_members"]
    assert result["checks"] == []


def test_layout_rejects_empty_spine(tmp_path, monkeypatch):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        root = epub_safe.parse_xml(archive.read("OPS/package.opf")).getroot()
    spine = epub_safe.required(root, epub_safe.tag(epub_safe.OPF, "spine"))
    for ref in list(spine):
        spine.remove(ref)
    epub_safe.replace_members(source, candidate, {"OPS/package.opf": epub_safe.serialize(root)})
    monkeypatch.setattr(epub_review, "run_native", lambda *_: pytest.fail("Unexpected native rendering"))
    with pytest.raises(ValueError, match="Empty spine"):
        check_layout(candidate, [])


def test_native_report_rejects_excessive_raster_dimensions():
    records = [{"member": "image.png", "status": "ok", "dimensions": [4000, 2000], "frame_count": 1}]
    with pytest.raises(ValueError, match="^Invalid native image measurement$"):
        validate_native_report("raster", records, {"image.png": "image/png"}, ())
    validate_native_report("raster", records, {"image.png": "image/png"}, ("image.png",))


def test_layout_rejects_source_changed_during_native_check(tmp_path, monkeypatch):
    source = tmp_path / "source.epub"
    make_bilingual_epub3(source)

    def fake_native(mode, *_args):
        assert mode == "raster"
        with source.open("ab") as stream:
            stream.write(b"changed")
        return []

    monkeypatch.setattr(epub_review, "run_native", fake_native)
    with pytest.raises(ValueError, match="Source EPUB changed during layout checks"):
        check_layout(source, ["OPS/ch1.xhtml"])


def test_cover_cannot_reference_package_document(tmp_path, monkeypatch):
    source, candidate, output = (tmp_path / f"{name}.epub" for name in ("source", "candidate", "output"))
    image = tmp_path / "cover.png"
    make_bilingual_epub3(source)
    image.write_bytes(make_valid_png(1, 1))
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf").replace(b'href="cover.png"', b'href="package.opf"')
    epub_safe.replace_members(source, candidate, {"OPS/package.opf": opf})
    monkeypatch.setattr("bookrefine.scripts.epub_edit.run_native", lambda *_: pytest.fail("Unexpected native decode"))
    with pytest.raises(ValueError, match="whole image"):
        replace_cover(candidate, output, tmp_path / "reports", image)
    assert not output.exists()


def test_migration_name_allocation_is_bounded():
    used = {"bookrefine-nav.xhtml"} | {f"bookrefine-nav-{index}.xhtml" for index in range(1, 1000)}
    assert _unused_name("bookrefine-nav", used, ".xhtml") == "bookrefine-nav-1000.xhtml"
    assert _unused_name("bookrefine-nav", set(), ".xhtml") == "bookrefine-nav.xhtml"


def test_migration_rejects_fragmented_ncx_reference(tmp_path, monkeypatch):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_multichapter_epub2(source)
    with ZipFile(source) as archive:
        opf = archive.read("OEBPS/content.opf").replace(b'href="toc.ncx"', b'href="toc.ncx#fragment"')
    epub_safe.replace_members(source, candidate, {"OEBPS/content.opf": opf})
    monkeypatch.setattr(epub_safe, "validate_edit", lambda *_args, **_kwargs: pytest.fail("Unexpected validation"))
    with pytest.raises(ValueError, match="whole document"):
        migrate_epub2(candidate, tmp_path / "output.epub", tmp_path / "reports")


def test_migration_checks_total_input_before_transforming(tmp_path, monkeypatch):
    source = tmp_path / "source.epub"
    make_multichapter_epub2(source)
    with ZipFile(source) as archive:
        total = sum(archive.getinfo(member).file_size for member in ("OEBPS/ch1.xhtml", "OEBPS/ch2.xhtml"))
    monkeypatch.setattr("bookrefine.scripts.epub_migrate.MAX_MIGRATION_XML_BYTES", total - 1)
    monkeypatch.setattr(
        "bookrefine.scripts.epub_migrate._migrate_document", lambda *_: pytest.fail("Unexpected XHTML transformation")
    )
    with pytest.raises(ValueError, match="cumulative size limit"):
        migrate_epub2(source, tmp_path / "output.epub", tmp_path / "reports")


def test_native_request_rejects_undeclared_or_duplicate_members(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "bookrefine.scripts.epub_native.native_binary", lambda *_: pytest.fail("Unexpected native compilation")
    )
    with pytest.raises(ValueError, match="distinct declared resources"):
        run_native("layout", tmp_path, {}, "missing.xhtml")
    with pytest.raises(ValueError, match="distinct declared resources"):
        run_native("raster", tmp_path, {"cover.png": "image/png"}, "cover.png", "cover.png")
    with pytest.raises(ValueError, match="requires XHTML"):
        run_native("layout", tmp_path, {"cover.png": "image/png"}, "cover.png")
    assert run_native("layout", tmp_path, {"cover.png": "image/png"}) == []


def test_layout_rejects_invalid_linear_flag(tmp_path, monkeypatch):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf").replace(b'idref="ch1"', b'idref="ch1" linear="invalid"')
    epub_safe.replace_members(source, candidate, {"OPS/package.opf": opf})
    monkeypatch.setattr(epub_review, "run_native", lambda *_: pytest.fail("Unexpected native rendering"))
    with pytest.raises(ValueError, match="Invalid spine linear flag"):
        check_layout(candidate, ["OPS/ch1.xhtml"])


def test_fixed_layout_page_does_not_use_staging_budget(tmp_path, monkeypatch):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf").replace(
            b'idref="ch1"', b'idref="ch1" properties="rendition:layout-pre-paginated"'
        )
    epub_safe.replace_members(source, candidate, {"OPS/package.opf": opf})

    def inspect(mode, stage, types, *members):
        assert mode == "raster"
        assert "OPS/ch1.xhtml" not in types
        assert not (stage / "OPS/ch1.xhtml").exists()
        return []

    monkeypatch.setattr(epub_review, "run_native", inspect)
    result = check_layout(candidate, ["OPS/ch1.xhtml"])
    assert result["status"] == "incomplete"
    assert result["skipped_fixed_layout"] == ["OPS/ch1.xhtml"]


@pytest.mark.parametrize("element", ["manifest", "spine"])
def test_ambiguous_package_sections_are_rejected(tmp_path, element):
    source, candidate = tmp_path / "source.epub", tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf").replace(b"</package>", f"<{element}/></package>".encode())
    epub_safe.replace_members(source, candidate, {"OPS/package.opf": opf})
    with pytest.raises(ValueError, match="Expected one OPF manifest and spine"):
        check_layout(candidate, ["OPS/ch1.xhtml"])


def test_cli_reports_decompression_error(tmp_path, monkeypatch, capsys):
    from zlib import error as DecompressionError

    def fail(*_args):
        raise DecompressionError("Invalid compressed EPUB data")

    monkeypatch.setattr("bookrefine.scripts.epub_workflow.layout_book", fail)
    assert main(["layout", str(tmp_path / "source.epub")]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err) == {
        "error": "Invalid compressed EPUB data",
        "code": "INVALID_EPUB",
        "stage": "layout",
    }


def test_migration_spills_changed_chapters_and_cleans_staging(tmp_path, monkeypatch):
    source, output = tmp_path / "source.epub", tmp_path / "output.epub"
    make_multichapter_epub2(source)
    monkeypatch.setattr("bookrefine.scripts.epub_migrate.MAX_RETAINED_XHTML_BYTES", 0)
    paths = []

    def inspect(_source, _output, _reports, _phase, _digest, replacements, **_kwargs):
        for member, replacement in replacements.items():
            if member.endswith(".xhtml"):
                assert isinstance(replacement, epub_safe._StagedMember)
                assert replacement.path.is_file()
                assert replacement.size == replacement.path.stat().st_size
                paths.append(replacement.path)
        assert paths
        return {}

    monkeypatch.setattr(epub_safe, "validate_edit", inspect)
    assert migrate_epub2(source, output, tmp_path / "reports") == {}
    assert all(not path.exists() for path in paths)
