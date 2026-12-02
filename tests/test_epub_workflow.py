import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from epub_fixtures import make_bilingual_epub3, make_multichapter_epub2, make_valid_png

import epub_safe
from bookrefine.scripts.epub_migrate import migrate_epub2
from bookrefine.scripts.epub_review import cover_plan, metadata_review, replace_cover, review_ads
from bookrefine.scripts.epub_workflow import main

ISBN = "9787544365000"


def test_legacy_migration_repairs_ncx_and_standard_entity_without_changing_body(tmp_path):
    base = tmp_path / "fixture.epub"
    src = tmp_path / "legacy.epub"
    dest = tmp_path / "migrated.epub"
    make_multichapter_epub2(base)
    chapter = "OEBPS/ch1.xhtml"
    ncx = "OEBPS/toc.ncx"
    with ZipFile(base) as archive:
        ncx_data = archive.read(ncx).replace(b"urn:uuid:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", b"uid")
        doc = archive.read(chapter).replace(b"<p>", b"<p>&nbsp;")
        doc = doc.replace("<title>第一章</title>".encode(), b"<title>&#x20;</title>")
    epub_safe.replace_members(base, src, {chapter: doc, ncx: ncx_data})
    result = migrate_epub2(src, dest, tmp_path / "report")
    assert result["reading_text_changes"] == result["reading_link_changes"] == []
    with ZipFile(dest) as archive:
        assert "\xa0" in archive.read(chapter).decode()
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

    source = tmp_path / "source.epub"
    output = tmp_path / "covered.epub"
    make_bilingual_epub3(source)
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
