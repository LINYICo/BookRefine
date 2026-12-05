"""Bounded EPUBCheck execution and diagnostic comparison."""

import json
import os
import posixpath
import signal
import subprocess
from collections import Counter
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from urllib.parse import unquote

from .cli_support import CommandError
from .epub_paths import _ensure_distinct_destination, _require, file_identity
from .process_support import process_environment


class Diagnostics(NamedTuple):
    version: str
    has_errors: bool
    occurrences: Counter


def run_epubcheck(book: Path, report: Path, executable: str, *, max_output: int, timeout: int) -> Diagnostics:
    """Run official EPUBCheck without overwriting inputs or existing files; publish report only when complete."""
    _require(book.is_file(), f"EPUB file does not exist: {book}")
    log_path = report.with_suffix(".log")
    _require(report.resolve() != log_path.resolve(), f"EPUBCheck report and log paths must be distinct: {report}")
    for path, label in ((report, "EPUBCheck report"), (log_path, "EPUBCheck log")):
        _ensure_distinct_destination(book, path, label)
        _require(not path.exists(follow_symlinks=False), f"{label} already exists: {path}", code="OUTPUT_CONFLICT")

    book_resolved = book.resolve()
    initial = file_identity(book_resolved.stat())
    cwd = Path.cwd()
    relative_book = book_resolved.relative_to(cwd).as_posix() if book_resolved.is_relative_to(cwd) else None
    container_paths = {str(book_resolved), unquote(book_resolved.as_uri())}
    report.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".bookrefine-check-", dir=report.parent) as tmp:
        fresh = Path(tmp) / "result.json"
        with log_path.open("xb") as log_handle:
            try:
                proc = subprocess.Popen(
                    [
                        "/bin/sh",
                        "-c",
                        'ulimit -f "$1" || exit 125; shift; exec "$@"',
                        "epubcheck",
                        str(max_output // 1024),
                        executable,
                        "--maxOfEachMessage",
                        "unlimited",
                        "--json",
                        str(fresh),
                        str(book_resolved),
                    ],
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    env=process_environment(),
                )
            except OSError as exc:
                raise ValueError(f"Could not start EPUBCheck for {book}") from exc
            with proc:
                try:
                    status = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    status = None
                finally:
                    with suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            capped = (
                status == -signal.SIGXFSZ
                or os.fstat(log_handle.fileno()).st_size >= max_output
                or (fresh.is_file() and fresh.stat().st_size >= max_output)
            )
        exceeded = f"EPUBCheck log or JSON report reached the file size limit for {book}"
        _require(not capped, exceeded)
        _require(status is not None, f"EPUBCheck timed out for {book}; see {log_path}")
        if status in {126, 127}:
            raise CommandError(
                "EPUBCheck or its Java runtime is unavailable. Check PATH and the installation.",
                "TOOL_UNAVAILABLE",
                stage="epubcheck",
                report=log_path,
            )
        _require(status != 125, f"Could not apply EPUBCheck file size limits for {book}")
        _require(status in {0, 1} and fresh.is_file(), f"EPUBCheck did not complete for {book}")
        with fresh.open("rb") as handle:
            raw = handle.read(max_output + 1)
        _require(len(raw) < max_output, exceeded)
        try:
            data = json.loads(raw)
        except ValueError, RecursionError:
            raise ValueError(f"Invalid EPUBCheck JSON report for {book}") from None

        invalid = f"Invalid EPUBCheck report structure for {book}; see {log_path}"
        _require(isinstance(data, dict), invalid)
        checker, messages = data.get("checker"), data.get("messages")
        _require(isinstance(checker, dict) and isinstance(messages, list), invalid)
        path, version = checker.get("path"), checker.get("checkerVersion")
        _require(isinstance(path, str) and bool(path) and "\0" not in path, invalid)
        _require(isinstance(version, str) and bool(version.strip()), invalid)
        try:
            reported_book = Path(path).resolve()
        except OSError:
            raise ValueError(invalid) from None
        _require(reported_book == book_resolved, f"Unexpected EPUBCheck identity for {book}")

        severity_keys = {"FATAL": "nFatal", "ERROR": "nError", "WARNING": "nWarning"}
        _require(all(type(checker.get(key)) is int and checker[key] >= 0 for key in severity_keys.values()), invalid)
        groups: Counter = Counter()
        counts: Counter = Counter()
        for entry in messages:
            _require(isinstance(entry, dict) and isinstance(entry.get("severity"), str), invalid)
            severity = entry["severity"].upper()
            _require(severity in severity_keys or severity in {"INFO", "USAGE", "SUPPRESSED"}, invalid)
            if severity not in severity_keys:
                continue
            message_id, message = entry.get("ID"), entry.get("message")
            locations, additional = entry.get("locations"), entry.get("additionalLocations", 0)
            _require(isinstance(message_id, str) and isinstance(message, str) and isinstance(locations, list), invalid)
            _require(type(additional) is int and additional >= 0, invalid)
            _require(additional == 0, f"Truncated EPUBCheck report for {book}")
            groups[severity] += 1
            for loc in locations or [{}]:
                _require(isinstance(loc, dict), invalid)
                path, context = loc.get("path"), loc.get("context")
                _require(all(value is None or isinstance(value, str) for value in (path, context)), invalid)
                if path is not None:
                    decoded = unquote(path)
                    if decoded in container_paths or (
                        decoded.startswith("./") and posixpath.normpath(decoded) == relative_book
                    ):
                        path = "<container>"
                counts[(severity, message_id, message, path, context)] += 1
        _require(
            all(groups[s] == checker[k] for s, k in severity_keys.items()), f"Incomplete EPUBCheck report for {book}"
        )
        failed = bool(groups["FATAL"] or groups["ERROR"])
        _require(status == int(failed), "Unexpected EPUBCheck exit status")
        _require(
            book.resolve() == book_resolved and file_identity(book.stat()) == initial,
            "EPUB changed during EPUBCheck",
            code="FILE_CHANGED",
        )
        os.link(fresh, report)
    return Diagnostics(version, failed, counts)


def assert_no_new_diagnostics(before: Diagnostics, after: Diagnostics) -> None:
    """Reject any new EPUBCheck errors, warnings, or additional occurrences of existing diagnostics."""
    _require(before.version == after.version, "EPUBCheck version changed between runs")
    added = after.occurrences - before.occurrences
    _require(not added, f"New EPUBCheck diagnostics introduced: {len(added)} item(s)")
