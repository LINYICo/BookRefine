import json
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from zipfile import ZipFile

import pytest
from epub_fixtures import make_bilingual_epub3, make_multichapter_epub2, make_valid_png

import epub_safe
from bookrefine.scripts.epub_migrate import migrate_epub2
from bookrefine.scripts.epub_review import (
    check_layout,
    cover_plan,
    metadata_review,
    replace_cover,
    review_ads,
    run_native,
)
from bookrefine.scripts.epub_workflow import main

ISBN = "9787544365000"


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


def evidence(image: Path, *, source="weread", isbn=ISBN, reviewed=True):
    return {
        "source": source,
        "isbn": isbn,
        "image": str(image),
        "edition_verified": reviewed,
        "catalog": "https://books.example/verified",
    }


def test_cover_is_opt_in_and_falls_back_only_to_verified_high_resolution_art(tmp_path, capsys):
    old = tmp_path / "low.png"
    high = tmp_path / "high.png"
    old.write_bytes(make_valid_png(250, 360))
    high.write_bytes(make_valid_png(1450, 2150))
    assert main(["cover-plan", "--evidence", str(tmp_path / "nonexistent.json")]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "keep"
    assert cover_plan(ISBN, [evidence(old)], replace=True)["action"] == "search"
    wrong = evidence(high, source="search", isbn="9787111709022")
    unverified = evidence(high, source="search", reviewed=False)
    assert cover_plan(ISBN, [evidence(old), wrong, unverified], replace=True)["action"] == "keep"
    selected = evidence(high, source="search")
    assert cover_plan(ISBN, [evidence(old), selected], replace=True)["candidate"]["source"] == "search"
    assert cover_plan(ISBN, [evidence(high), selected], replace=True)["candidate"]["source"] == "weread"
    invalid = tmp_path / "truncated.png"
    damaged = high.read_bytes()
    invalid.write_bytes(damaged[:33] + damaged[-12:])
    fallback = cover_plan(ISBN, [evidence(invalid), selected], replace=True)
    assert fallback["candidate"]["source"] == "search"
    assert "decoding failed" in fallback["rejected"][0]["reason"]

    source = tmp_path / "source.epub"
    output = tmp_path / "covered.epub"
    raw = tmp_path / "raw.epub"
    make_bilingual_epub3(raw)
    amend_book(raw, source, identifier=ISBN)
    replaced = replace_cover(source, output, tmp_path / "reports", ISBN, [evidence(old), selected])
    assert replaced["action"] == "replace"
    with ZipFile(source) as before, ZipFile(output) as after:
        assert before.read("OPS/ch1.xhtml") == after.read("OPS/ch1.xhtml")
        assert after.read("OPS/cover.png") == high.read_bytes()


def test_metadata_preserves_provenance_and_ads_only_report_evidence(tmp_path):
    result = metadata_review(
        ISBN, {"isbn": ISBN, "publishTime": "2016-07-01 00:00:00"}, {"isbn": ISBN, "publishTime": "2016-08"}
    )
    assert result["review_conflicts"]["publishTime"] == {
        "weread": "2016-07-01 00:00:00",
        "publication": "2016-08",
    }
    with pytest.raises(ValueError, match="different ISBN"):
        metadata_review(ISBN, {"isbn": "9787111709022"}, {})

    source = tmp_path / "source.epub"
    candidate = tmp_path / "candidate.epub"
    make_bilingual_epub3(source)
    with ZipFile(source) as archive:
        text = archive.read("OPS/ch1.xhtml")
    extra = '<p>关注我们如何讨论这个问题。</p><p>扫<span>码</span>关注<a href="https://z-library.sk/">来源</a></p>'
    epub_safe.replace_members(
        source, candidate, {"OPS/ch1.xhtml": text.replace(b"</body>", extra.encode() + b"</body>")}
    )
    digest = epub_safe.sha256_file(candidate)
    findings = review_ads(candidate)
    assert findings["findings"][0]["spine_position"] == 1
    assert {entry["kind"] for entry in findings["findings"][0]["signals"]} == {"promotion-text", "distributor-link"}
    assert sum(len(entry["signals"]) for entry in findings["findings"]) == 2
    assert epub_safe.sha256_file(candidate) == digest


def amend_book(source, output, *, identifier=None, chapter="", additions=None, manifest=""):
    with ZipFile(source) as archive:
        opf = archive.read("OPS/package.opf")
        text = archive.read("OPS/ch1.xhtml")
    if identifier:
        opf = opf.replace(b"</metadata>", f"<dc:identifier>urn:isbn:{identifier}</dc:identifier></metadata>".encode())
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


def test_replace_cover_requires_target_edition_before_reading_candidate(tmp_path):
    raw = tmp_path / "raw.epub"
    make_bilingual_epub3(raw)
    wrong = tmp_path / "wrong.epub"
    amend_book(raw, wrong, identifier="9787111709022", chapter=f"<p>ISBN {ISBN}</p>")
    output = tmp_path / "cover.epub"
    reports = tmp_path / "reports"
    with pytest.raises(ValueError, match="different or ambiguous"):
        replace_cover(wrong, output, reports, ISBN, [{"source": "invalid"}], copyright_member="OPS/ch1.xhtml")
    with pytest.raises(ValueError, match="no edition ISBN"):
        replace_cover(raw, output, reports, ISBN, [])
    with pytest.raises(ValueError, match="unambiguous ISBN"):
        replace_cover(raw, output, reports, ISBN, [], copyright_member="OPS/ch1.xhtml")
    assert not output.exists() and not reports.exists()

    right = tmp_path / "right.epub"
    amend_book(raw, right, chapter="<p>ISBN：978-7-5443-6500-0</p>")
    assert replace_cover(right, output, reports, ISBN, [], copyright_member="OPS/ch1.xhtml")["action"] == "search"


def test_webkit_measures_scroll_and_missing_svg_and_blocks_requests(tmp_path):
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
                '<img alt="Wide" style="width:450px" src="figure.png"/>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="25" height="25"><image width="25" height="25" href="missing.png"/></svg>'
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


def test_vision_detects_qr_and_reports_a_corrupt_image(tmp_path):
    image = tmp_path / "qr.png"
    swift = """
    import CoreImage
    import Foundation
    import AppKit

    let code = CIFilter(name: "CIQRCodeGenerator")!
    code.setValue(Data("https://example.org/edition?secret=fixture".utf8), forKey: "inputMessage")
    let scaled = code.outputImage!.transformed(by: CGAffineTransform(scaleX: 12, y: 12))
    let frame = CIContext().createCGImage(scaled, from: scaled.extent)!
    let png = NSBitmapImageRep(cgImage: frame).representation(using: .png, properties: [:])!
    try png.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
    """
    subprocess.run(["/usr/bin/xcrun", "swift", "-e", swift, str(image)], check=True, timeout=60)
    raw = tmp_path / "raw.epub"
    source = tmp_path / "qr.epub"
    make_bilingual_epub3(raw)
    amend_book(
        raw,
        source,
        chapter='<img alt="Code" src="qr.png"/><img alt="Corrupt" src="bad.png"/>',
        additions={"OPS/qr.png": image.read_bytes(), "OPS/bad.png": make_valid_png(130, 260)[:33]},
        manifest='<item id="qr" href="qr.png" media-type="image/png"/><item id="bad" href="bad.png" media-type="image/png"/>',
    )
    result = review_ads(source, qr=True)
    assert result["qr_scan"] == "partial"
    assert result["unscanned_images"] == ["OPS/bad.png"]
    assert result["qr_findings"] == [
        {"image": "OPS/qr.png", "qr_count": 1, "hosts": ["example.org"], "documents": ["OPS/ch1.xhtml"]}
    ]


def test_layout_reports_fixed_page_and_pixel_limit(tmp_path):
    raw = tmp_path / "raw.epub"
    fixed = tmp_path / "fixed.epub"
    make_bilingual_epub3(raw)
    with ZipFile(raw) as archive:
        opf = archive.read("OPS/package.opf")
    changed = opf.replace(b"</metadata>", b'<meta property="rendition:layout">pre-paginated</meta></metadata>')
    oversized = make_valid_png(2400, 2400)
    epub_safe.replace_members(raw, fixed, {"OPS/package.opf": changed, "OPS/cover.png": oversized})
    result = check_layout(fixed, ["OPS/ch1.xhtml"])
    assert result["status"] == "incomplete"
    assert result["checks"] == []
    assert result["skipped_fixed_layout"] == ["OPS/ch1.xhtml"]
    assert result["oversize_images"] == ["OPS/cover.png"]


def test_native_report_does_not_use_framework_stdout(tmp_path, monkeypatch):
    def noisy_framework(argv, **options):
        assert options["stdout"] == subprocess.DEVNULL
        assert options["stderr"] == subprocess.DEVNULL
        Path(argv[6]).write_text('[{"member":"qr.png","status":"ok"}]')

    monkeypatch.setattr(subprocess, "run", noisy_framework)
    assert run_native("qr", tmp_path, {"qr.png": "image/png"}) == [{"member": "qr.png", "status": "ok"}]
