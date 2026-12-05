"""Resolve WeRead credentials without file or command-line storage."""

import getpass
import os
import subprocess
import warnings
from pathlib import Path

from ..cli_support import CommandError
from ..native import native_binary
from ..process_support import process_environment


class WeReadError(CommandError):
    """A diagnostic safe to display to the caller."""


def checked_key(value: str) -> str:
    if not (
        isinstance(value, str)
        and value.startswith("wrk-")
        and 4 < len(value) <= 4096
        and all("!" <= c <= "~" for c in value)
    ):
        raise WeReadError("Invalid API key format.", "INVALID_CREDENTIAL")
    return value


def _credential(action: str, value: str | None = None) -> str | None:
    script = Path(__file__).with_name("keychain.swift")
    try:
        result = subprocess.run(
            [str(native_binary(script)), action],
            input=value.encode() if value is not None else b"",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=process_environment(),
            timeout=600 if action == "prompt" else 60,
            check=False,
        )
        if result.returncode == 0:
            return checked_key(result.stdout.decode()) if action == "get" else None
        if result.returncode == 3 and action == "get":
            return None
        if result.returncode == 4 and action == "prompt":
            raise WeReadError("API key entry cancelled.", "CANCELLED")
    except CommandError:
        raise
    except OSError, ValueError, subprocess.SubprocessError:
        pass
    if action == "prompt":
        raise WeReadError(
            "Could not complete the API key window. Use auth set --terminal for hidden terminal input.",
            "KEYCHAIN_FAILED",
        )
    raise WeReadError("Keychain access failed. Check Swift and Keychain permissions.", "KEYCHAIN_FAILED")


def read_key() -> str:
    value = os.environ.get("WEREAD_API_KEY")
    if value is None:
        value = _credential("get")
    if value is None:
        raise WeReadError("Configure a WeRead API key first.", "CREDENTIAL_REQUIRED")
    return checked_key(value)


def save_key(value: str) -> None:
    _credential("set", checked_key(value))


def configure_key(*, terminal: bool = False) -> None:
    value = os.environ.get("WEREAD_API_KEY")
    if value is None:
        if not terminal:
            _credential("prompt")
            return
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass("WeRead API key: ")
        except EOFError, KeyboardInterrupt:
            raise WeReadError("Secure input unavailable or interrupted.", "CANCELLED") from None
        except getpass.GetPassWarning, OSError:
            raise WeReadError("Secure input unavailable or interrupted.", "SECURE_INPUT_UNAVAILABLE") from None
    save_key(value)


def clear_key() -> None:
    _credential("clear")
