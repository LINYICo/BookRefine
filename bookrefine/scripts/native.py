"""Compile and reuse private, source-keyed macOS native helpers."""

import os
import platform
import stat
import subprocess
from functools import cache
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

CACHE = Path(__file__).resolve().parents[1] / ".native"
XCRUN = "/usr/bin/xcrun"


def native_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("WEREAD_API_KEY", None)
    return env


@cache
def _toolchain(developer_dir: str, toolchains: str) -> tuple[str, tuple[str, ...], bytes]:
    env = native_environment()
    if developer_dir:
        env["DEVELOPER_DIR"] = developer_dir
    if toolchains:
        env["TOOLCHAINS"] = toolchains

    def query(*args: str) -> str:
        return subprocess.check_output([XCRUN, *args], env=env, timeout=30, text=True).strip()

    compiler = query("--find", "swiftc")
    sdk = query("--sdk", "macosx", "--show-sdk-path")
    sdk_version = query("--sdk", "macosx", "--show-sdk-version")
    identity = query("swiftc", "--version")
    target = f"{platform.machine()}-apple-macosx26.0"
    flags = ("-swift-version", "6", "-O", "-target", target, "-sdk", sdk)
    fingerprint = repr((compiler, identity, sdk_version, platform.mac_ver()[0], flags)).encode()
    return compiler, flags, fingerprint


def native_binary(source: Path) -> Path:
    if platform.system() != "Darwin" or int(platform.mac_ver()[0].split(".")[0]) < 26:
        raise ValueError("BookRefine requires macOS 26 or later")
    compiler, flags, toolchain = _toolchain(os.environ.get("DEVELOPER_DIR", ""), os.environ.get("TOOLCHAINS", ""))
    code = source.read_bytes()
    fingerprint = sha256(code + toolchain).hexdigest()
    CACHE.mkdir(mode=0o700, exist_ok=True)
    info = CACHE.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Native cache must be a private user-owned directory")
    binary = CACHE / f"{source.stem}-{fingerprint}"
    if binary.exists(follow_symlinks=False):
        info = binary.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or not info.st_mode & stat.S_IXUSR
        ):
            raise ValueError("Unsafe cached native executable")
        return binary

    with TemporaryDirectory(prefix=".compile-", dir=CACHE) as folder:
        staged = Path(folder) / "helper"
        snapshot = Path(folder) / "main.swift"
        snapshot.write_bytes(code)
        subprocess.run(
            [compiler, *flags, str(snapshot), "-o", str(staged)],
            env=native_environment(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=180,
        )
        staged.chmod(0o700)
        os.replace(staged, binary)
    return binary
