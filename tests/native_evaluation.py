import json
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from epub_fixtures import make_valid_png

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "bookrefine/scripts/epub_preview.swift"
CANDIDATE = ROOT / "tests/preview_candidate.swift"
PROBE = ROOT / "tests/webpage_probe.swift"


def run(argv, timeout=120):
    start = time.perf_counter()
    subprocess.run(argv, check=True, timeout=timeout)
    return time.perf_counter() - start


def main():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        stage = root / "epub"
        stage.mkdir()
        (stage / "page.xhtml").write_text(
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Probe</title></head><body>'
            '<p>Sample text</p><img src="image.png" style="width:450px"/>'
            '<img src="missing.png"/><script>document.body.remove()</script></body></html>',
            encoding="utf-8",
        )
        (stage / "image.png").write_bytes(make_valid_png(16, 24))
        (stage / "bad.png").write_bytes(b"invalid")
        types = {"page.xhtml": "application/xhtml+xml", "image.png": "image/png", "bad.png": "image/png"}
        manifest = root / "types.json"
        report = root / "report.json"
        binary = root / "preview"
        print("Compiling candidate", flush=True)
        compile_time = run(["xcrun", "swiftc", "-swift-version", "6", "-O", str(CANDIDATE), "-o", str(binary)])
        print(f"Candidate compilation: {compile_time:.3f}s", flush=True)

        def measure(command, mode, members, resources):
            manifest.write_text(json.dumps(resources), encoding="utf-8")
            report.unlink(missing_ok=True)
            elapsed = run([*command, mode, str(stage), str(manifest), str(report), *members])
            return elapsed, json.loads(report.read_text(encoding="utf-8"))

        base = ["xcrun", "swift", str(BASE)]
        candidate = ["xcrun", "swift", "-swift-version", "6", str(CANDIDATE)]
        compiled = [str(binary)]
        for mode, members, resources in (
            ("raster", [], {k: v for k, v in types.items() if v == "image/png"}),
            ("layout", ["page.xhtml"], types),
        ):
            baseline_time, expected = measure(base, mode, members, resources)
            candidate_time, actual = measure(candidate, mode, members, resources)
            assert actual == expected, (mode, expected, actual)
            if mode == "layout":
                assert len(actual) == 2 and all(not row.get("incomplete") for row in actual), actual
                assert actual[0]["viewport_width"] == 390 and actual[1]["viewport_width"] == 900
                assert actual[0]["content_width"] > 390 and not actual[1]["viewport_escapes"]
                assert sum(not img["loaded"] for img in actual[0]["images"]) == 1
            else:
                assert [row["status"] for row in actual] == ["invalid_image", "ok"]
            times = []
            for _ in range(3):
                elapsed, result = measure(compiled, mode, members, resources)
                assert result == expected, (mode, expected, result)
                times.append(elapsed)
            print(
                f"{mode}: baseline {baseline_time:.3f}s; async script {candidate_time:.3f}s; "
                f"compiled median {statistics.median(times):.3f}s (n=3)",
                flush=True,
            )

    try:
        run(["xcrun", "swift", str(PROBE)], timeout=35)
    except (subprocess.SubprocessError, OSError) as error:
        print(f"WebPage standalone probe did not complete: {error}", flush=True)


if __name__ == "__main__":
    main()
