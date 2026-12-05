"""Bounded EPUBCheck execution and diagnostic comparison."""

import json
import os
import posixpath
import signal
import stat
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
    _require(book.is_file(), f"EPUB file does not exist: {book}", code="INPUT_UNAVAILABLE")
    log_path = report.with_suffix(".log")
    _require(report.resolve() != log_path.resolve(), f"EPUBCheck report and log paths must be distinct: {report}")
    for path, label in ((report, "EPUBCheck report"), (log_path, "EPUBCheck log")):
        _ensure_distinct_destination(book, path, label)
        _require(not path.exists(follow_symlinks=False), f"{label} already exists: {path}", code="OUTPUT_CONFLICT")

    book_resolved = book.resolve()
    initial = file_identity(book_resolved.stat())
    report.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".bookrefine-check-", dir=report.parent) as tmp:
        fresh = Path(tmp) / "result.json"
        with (
            log_path.open("xb") as log,
            subprocess.Popen(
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
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=process_environment(),
            ) as proc,
        ):
            try:
                status = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                status = None
            finally:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            log_capped = os.fstat(log.fileno()).st_size >= max_output

        try:
            _require(status is not None, f"EPUBCheck timed out for {book}", code="EPUBCHECK_TIMEOUT")
            _require(
                status not in {126, 127},
                "EPUBCheck or its Java runtime is unavailable. Check PATH and the installation.",
                code="TOOL_UNAVAILABLE",
            )
            _require(status != 125, f"Could not apply EPUBCheck file size limits for {book}")
            try:
                info = fresh.lstat()
            except FileNotFoundError:
                info = None
            exceeded = f"EPUBCheck log or JSON report reached the file size limit for {book}"
            incomplete = "EPUBCHECK_REPORT_INCOMPLETE"
            _require(
                not (status == -signal.SIGXFSZ or log_capped or (info and info.st_size >= max_output)),
                exceeded,
                code=incomplete,
            )
            _require(status in {0, 1}, f"EPUBCheck did not complete for {book}")
            if info is None:
                raise CommandError(f"EPUBCheck did not complete the report for {book}", incomplete)
            _require(
                stat.S_ISREG(info.st_mode),
                f"Invalid EPUBCheck report file for {book}",
                code="EPUBCHECK_REPORT_INVALID",
            )
            with fresh.open("rb") as handle:
                raw = handle.read(max_output + 1)
            _require(len(raw) < max_output, exceeded, code=incomplete)
            result = _diagnostics(raw, book_resolved, status)
        finally:
            try:
                unchanged = book.resolve() == book_resolved and file_identity(book.stat()) == initial
            except FileNotFoundError, NotADirectoryError:
                unchanged = False
            _require(unchanged, "EPUB changed during EPUBCheck", code="FILE_CHANGED")
        os.link(fresh, report)
        return result


def _diagnostics(raw: bytes, book: Path, status: int | None) -> Diagnostics:
    invalid = "EPUBCHECK_REPORT_INVALID"

    def valid(condition: bool, message: str = f"Invalid EPUBCheck report structure for {book}") -> None:
        _require(condition, message, code=invalid)

    try:
        data = json.loads(raw)
    except ValueError, RecursionError:
        raise CommandError(f"Invalid EPUBCheck JSON report for {book}", invalid) from None
    valid(isinstance(data, dict))
    checker, messages = data.get("checker"), data.get("messages")
    valid(isinstance(checker, dict) and isinstance(messages, list))
    path, version = checker.get("path"), checker.get("checkerVersion")
    valid(isinstance(path, str) and bool(path) and "\0" not in path)
    valid(isinstance(version, str) and bool(version.strip()))
    try:
        reported_book = Path(path).resolve()
    except OSError, ValueError:
        reported_book = None
    valid(reported_book == book, f"Unexpected EPUBCheck identity for {book}")

    cwd = Path.cwd()
    relative_book = book.relative_to(cwd).as_posix() if book.is_relative_to(cwd) else None
    container_paths = {str(book), unquote(book.as_uri())}
    severity_keys = {"FATAL": "nFatal", "ERROR": "nError", "WARNING": "nWarning"}
    valid(all(type(checker.get(key)) is int and checker[key] >= 0 for key in severity_keys.values()))
    groups: Counter = Counter()
    counts: Counter = Counter()
    for entry in messages:
        valid(isinstance(entry, dict) and isinstance(entry.get("severity"), str))
        severity = entry["severity"].upper()
        if severity not in severity_keys:
            valid(severity in {"INFO", "USAGE", "SUPPRESSED"})
            continue
        message_id, message = entry.get("ID"), entry.get("message")
        locations, additional = entry.get("locations"), entry.get("additionalLocations", 0)
        valid(isinstance(message_id, str) and isinstance(message, str) and isinstance(locations, list))
        valid(type(additional) is int and additional >= 0)
        _require(additional == 0, f"Truncated EPUBCheck report for {book}", code="EPUBCHECK_REPORT_INCOMPLETE")
        groups[severity] += 1
        for loc in locations or [{}]:
            valid(isinstance(loc, dict))
            path, context = loc.get("path"), loc.get("context")
            valid(all(value is None or isinstance(value, str) for value in (path, context)))
            if path is not None:
                decoded = unquote(path)
                if decoded in container_paths or (
                    decoded.startswith("./") and posixpath.normpath(decoded) == relative_book
                ):
                    path = "<container>"
            counts[(severity, message_id, message, path, context)] += 1
    _require(
        all(groups[s] == checker[k] for s, k in severity_keys.items()),
        f"Incomplete EPUBCheck report for {book}",
        code="EPUBCHECK_REPORT_INCOMPLETE",
    )
    failed = bool(groups["FATAL"] or groups["ERROR"])
    valid(status == int(failed), "Unexpected EPUBCheck exit status")
    return Diagnostics(version, failed, counts)


def assert_no_new_diagnostics(before: Diagnostics, after: Diagnostics) -> None:
    """Reject any new EPUBCheck errors, warnings, or additional occurrences of existing diagnostics."""
    _require(before.version == after.version, "EPUBCheck version changed between runs", code="EPUBCHECK_FAILED")
    added = sum(count > before.occurrences[key] for key, count in after.occurrences.items())
    _require(added == 0, f"New EPUBCheck diagnostics introduced: {added} item(s)", code="EPUBCHECK_DIAGNOSTICS")
