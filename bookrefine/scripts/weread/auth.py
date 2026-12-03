"""Resolve WeRead credentials without file or command-line storage."""

import getpass
import os
import subprocess
import warnings
from pathlib import Path

from ..native import native_binary


class WeReadError(Exception):
    """A diagnostic safe to display to the caller."""


def checked_key(value: str) -> str:
    if not (
        isinstance(value, str)
        and value.startswith("wrk-")
        and 4 < len(value) <= 4096
        and all("!" <= c <= "~" for c in value)
    ):
        raise WeReadError("Invalid API key format.")
    return value


def _credential(action: str, value: str | None = None) -> str | None:
    script = Path(__file__).with_name("keychain.swift")
    env = os.environ.copy()
    env.pop("WEREAD_API_KEY", None)
    try:
        result = subprocess.run(
            [str(native_binary(script)), action],
            input=value.encode() if value is not None else b"",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=60,
            check=False,
        )
        if result.returncode == 0:
            return checked_key(result.stdout.decode()) if action == "get" else None
        if result.returncode == 3 and action == "get":
            return None
    except OSError, ValueError, subprocess.SubprocessError:
        pass
    raise WeReadError("Keychain access failed. Check Swift and Keychain permissions.")


def read_key() -> str:
    value = os.environ.get("WEREAD_API_KEY")
    if value is None:
        value = _credential("get")
    if value is None:
        raise WeReadError("Configure a WeRead API key first.")
    return checked_key(value)


def save_key(value: str):
    _credential("set", checked_key(value))


def configure_key():
    value = os.environ.get("WEREAD_API_KEY")
    if value is None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass("WeRead API key: ")
        except getpass.GetPassWarning, EOFError, KeyboardInterrupt:
            raise WeReadError("Secure input unavailable or interrupted.") from None
    save_key(value)


def clear_key():
    _credential("clear")
