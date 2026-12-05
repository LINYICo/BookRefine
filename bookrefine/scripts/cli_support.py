import argparse
import json
import re
import sys
from pathlib import Path
from typing import Never, TextIO

_SURROGATES = re.compile(r"[\ud800-\udfff]")


class CommandError(ValueError):
    """An actionable failure that can cross the CLI boundary."""

    def __init__(
        self, message: str, code: str = "REQUEST_FAILED", *, stage: str | None = None, report: Path | None = None
    ):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.report = report


def print_error(error: CommandError, stage: str) -> None:
    message = str(error)
    result = {
        "error": message if len(message) <= 1024 else message[:1021] + "...",
        "code": error.code,
        "stage": error.stage or stage,
    }
    if error.report is not None:
        result["report"] = str(error.report)
    print_result(result, file=sys.stderr)


def print_result(result: dict, *, file: TextIO | None = None) -> None:
    payload = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    payload = _SURROGATES.sub(lambda match: f"\\u{ord(match[0]):04x}", payload)
    try:
        print(payload, file=file)
    except UnicodeEncodeError:
        print(json.dumps(result, separators=(",", ":")), file=file)


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # Argparse includes raw input in several errors. Expose only syntax and declared argument names.
        label, _, detail = message.partition(": ")
        diagnostic = "Invalid arguments. Use --help for usage."
        if label.startswith("argument ") and detail.startswith(("invalid ", "expected ")):
            diagnostic = f"{label.capitalize()}: {detail.split(': ', 1)[0]}."
        elif label == "the following arguments are required":
            diagnostic = f"Missing required arguments: {detail}."
        elif label == "unrecognized arguments":
            diagnostic = "Unrecognized arguments."
        print_error(CommandError(diagnostic, "INVALID_ARGUMENTS"), "arguments")
        self.exit(2)
