"""Opt-in wall-clock benchmark for privately supplied EPUBs."""

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import TypedDict

from bookrefine.scripts.epub_safe import checked_package, sha256_file, verify_file
from bookrefine.scripts.process_support import process_environment

SKILL = Path(__file__).resolve().parents[1] / "bookrefine"


class Trial(TypedDict):
    seconds: float
    exit_code: int | None
    status: str


def measure(source: Path, operation: str, repeat: int, original_title: str | None = None) -> dict:
    trials: list[Trial] = []
    for index in range(repeat):
        with TemporaryDirectory(prefix="bookrefine-benchmark-") as folder:
            work = Path(folder)
            command = [sys.executable, "-m", "scripts.epub_workflow", operation, str(source)]
            if operation not in {"layout", "inspect"}:
                command.extend([str(work / "candidate.epub"), "--reports", str(work / "reports")])
            if operation == "metadata":
                title = f"BookRefine benchmark {index}"
                command.extend(["--title", title + " (edited)" if title == original_title else title])
            start = perf_counter()
            try:
                result = subprocess.run(
                    command,
                    cwd=SKILL,
                    env=process_environment(),
                    capture_output=True,
                    text=True,
                    timeout=900,
                    check=False,
                )
                elapsed = perf_counter() - start
                payload = json.loads(result.stdout) if result.stdout.strip() else {}
                if not isinstance(payload, dict):
                    raise ValueError("Invalid benchmark result")
                candidate = work / "candidate.epub"
                status = payload.get("status") if operation in {"layout", "inspect"} else payload.get("action")
                if operation == "migrate" and payload.get("structure_checked") is True:
                    status = "migrate"
                if not isinstance(status, str):
                    raise ValueError("Invalid benchmark status")
                if operation in {"layout", "inspect"}:
                    valid = (status, result.returncode) in {("pass", 0), ("incomplete", 1)} or (
                        operation == "layout" and (status, result.returncode) == ("review", 1)
                    )
                else:
                    valid = (
                        result.returncode == 0
                        and payload.get("status", "pass") == "pass"
                        and status in ({"migrate"} if operation == "migrate" else {"edit", "migrate"})
                        and candidate.is_file()
                        and payload.get("candidate_sha256") == sha256_file(candidate)
                    )
                trials.append(
                    {
                        "seconds": elapsed,
                        "exit_code": result.returncode if valid else None,
                        "status": status if valid else "invalid_result",
                    }
                )
            except subprocess.TimeoutExpired:
                trials.append({"seconds": perf_counter() - start, "exit_code": None, "status": "timeout"})
            except ValueError, OSError, RecursionError:
                trials.append({"seconds": perf_counter() - start, "exit_code": None, "status": "failed"})
    accepted = [trial["seconds"] for trial in trials if trial["exit_code"] is not None]
    return {"operation": operation, "trials": trials, "median_seconds": median(accepted) if accepted else None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--operation", action="append", choices=("inspect", "metadata", "migrate", "layout"))
    args = parser.parse_args()
    if not 1 <= args.repeat <= 10:
        parser.error("repeat must be between 1 and 10")
    source = args.book.resolve()
    operations = list(dict.fromkeys(args.operation or ["metadata"]))
    with checked_package(source, editing=True) as book:
        version = book.root.get("version")
        digest = book.digest
        initial = book.identity
        assert digest is not None
        entries = len(book.archive.infolist())
        original_title = book.root.findtext(".//{http://purl.org/dc/elements/1.1/}title")
    if "migrate" in operations and version != "2.0":
        parser.error("migrate requires an EPUB 2 source")
    results = [measure(source, operation, args.repeat, original_title) for operation in operations]
    verify_file(source, digest, "Benchmark source changed", identity=initial)
    print(
        json.dumps(
            {
                "schema_version": 1,
                "python": platform.python_version(),
                "platform": platform.platform(),
                "epub_version": version,
                "archive_bytes": initial[2],
                "archive_entries": entries,
                "source_sha256": digest,
                "results": results,
            },
            indent=2,
        )
    )
    return int(any(trial["exit_code"] is None for result in results for trial in result["trials"]))


if __name__ == "__main__":
    sys.exit(main())
