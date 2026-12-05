"""Compile and reuse private, source-keyed macOS native helpers."""

import os
import platform
import re
import stat
import subprocess
import time
from contextlib import suppress
from functools import cache
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from .cli_support import CommandError
from .epub_paths import file_identity
from .process_support import process_environment

CACHE = Path(__file__).resolve().parents[1] / ".native"
XCRUN = "/usr/bin/xcrun"


@cache
def _toolchain(developer_dir: str, toolchains: str) -> tuple[str, tuple[str, ...], bytes]:
    env = process_environment()
    if developer_dir:
        env["DEVELOPER_DIR"] = developer_dir
    if toolchains:
        env["TOOLCHAINS"] = toolchains

    def query(*args: str) -> str:
        try:
            return subprocess.check_output(
                [XCRUN, *args], env=env, stderr=subprocess.PIPE, timeout=30, text=True
            ).strip()
        except OSError, subprocess.SubprocessError:
            raise CommandError(
                "Swift or the macOS SDK is unavailable. Check xcrun and Xcode.", "TOOL_UNAVAILABLE"
            ) from None

    compiler = query("--find", "swiftc")
    sdk = query("--sdk", "macosx", "--show-sdk-path")
    try:
        sdk_build = (Path(sdk) / "System/Library/CoreServices/SystemVersion.plist").read_bytes()
    except FileNotFoundError:
        sdk_build = query("--sdk", "macosx", "--show-sdk-build-version").encode()
    # The driver launches a separate frontend. Check both binaries so a toolchain
    # update invalidates the cache without starting a compiler on every CLI run.
    driver = Path(compiler)
    frontend = driver.with_name("swift-frontend")
    identity = (
        (file_identity(driver.stat()), file_identity(frontend.stat()))
        if frontend.is_file()
        else query("swiftc", "--version")
    )
    target = f"{platform.machine()}-apple-macosx26.0"
    flags = ("-swift-version", "6", "-O", "-target", target, "-sdk", sdk)
    fingerprint = repr((compiler, identity, sdk_build, platform.mac_ver()[0], flags)).encode()
    return compiler, flags, fingerprint


def _check_binary(binary: Path) -> Path:
    info = binary.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or not info.st_mode & stat.S_IXUSR
    ):
        raise ValueError("Unsafe cached native executable")
    return binary


def _check_cache() -> None:
    info = CACHE.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Native cache must be a private user-owned directory")


def prune_native_cache(*, older_than_days: int = 30, keep_per_helper: int = 2) -> list[str]:
    """Remove old cached helpers during explicit, idle maintenance."""
    if older_than_days < 1 or keep_per_helper < 1:
        raise ValueError("Cache retention limits must be positive")
    if not CACHE.exists(follow_symlinks=False):
        return []
    _check_cache()
    groups: dict[str, list[tuple[float, Path]]] = {}
    for path in CACHE.iterdir():
        match = re.fullmatch(r"(epub_preview|keychain)-[0-9a-f]{64}", path.name)
        if match is None:
            continue
        _check_binary(path)
        groups.setdefault(match.group(1), []).append((path.stat().st_mtime, path))
    cutoff = time.time() - older_than_days * 86400
    removed = []
    for entries in groups.values():
        for modified, path in sorted(entries, reverse=True)[keep_per_helper:]:
            if modified < cutoff:
                _check_binary(path).unlink()
                removed.append(path.name)
    return sorted(removed)


def native_binary(source: Path) -> Path:
    if platform.system() != "Darwin" or int(platform.mac_ver()[0].split(".")[0]) < 26:
        raise CommandError("BookRefine requires macOS 26 or later", "TOOL_UNAVAILABLE")
    CACHE.mkdir(mode=0o700, exist_ok=True)
    _check_cache()
    compiler, flags, toolchain = _toolchain(os.environ.get("DEVELOPER_DIR", ""), os.environ.get("TOOLCHAINS", ""))
    code = source.read_bytes()
    fingerprint = sha256(code + toolchain).hexdigest()
    binary = CACHE / f"{source.stem}-{fingerprint}"
    if binary.exists(follow_symlinks=False):
        return _check_binary(binary)

    with TemporaryDirectory(prefix=".compile-", dir=CACHE) as folder, TemporaryFile() as diagnostics:
        staged = Path(folder) / "helper"
        snapshot = Path(folder) / "main.swift"
        snapshot.write_bytes(code)
        result = subprocess.run(
            [compiler, *flags, str(snapshot), "-o", str(staged)],
            env=process_environment(),
            stdout=subprocess.DEVNULL,
            stderr=diagnostics,
            check=False,
            timeout=180,
        )
        if result.returncode:
            diagnostics.seek(0)
            message = diagnostics.read(4096).decode(errors="replace").strip()
            raise CommandError(f"Swift compilation failed for {source.name}: {message}", "NATIVE_FAILED")
        if not staged.is_file() or staged.is_symlink():
            raise CommandError(f"Swift compiler did not produce an executable for {source.name}", "NATIVE_FAILED")
        staged.chmod(0o700)
        _check_binary(staged)
        with suppress(FileExistsError):
            os.link(staged, binary)
    return _check_binary(binary)
