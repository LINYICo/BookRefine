import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

from bookrefine.scripts import native


@pytest.fixture
def toolchain(tmp_path, monkeypatch):
    state = SimpleNamespace(build="25A100", compilations=[], barrier=None, error=None)
    driver = tmp_path / "swiftc"
    driver.touch()
    state.frontend = driver.with_name("swift-frontend")
    state.frontend.touch()

    def discover(command, **options):
        assert "WEREAD_API_KEY" not in options["env"]
        match command[1:]:
            case ["--find", "swiftc"]:
                return str(driver)
            case ["--sdk", "macosx", "--show-sdk-path"]:
                return "/fixture/MacOSX.sdk"
            case ["--sdk", "macosx", "--show-sdk-build-version"]:
                return state.build
            case _:
                raise AssertionError(command)

    def compile_snapshot(command, **options):
        assert "WEREAD_API_KEY" not in options["env"]
        snapshot, output = Path(command[-3]), Path(command[-1])
        code = snapshot.read_bytes()
        state.compilations.append((snapshot, code))
        if state.barrier is not None:
            state.barrier.wait(timeout=10)
        if state.error:
            options["stderr"].write(state.error)
            return SimpleNamespace(returncode=1)
        if not getattr(state, "omit_output", False):
            output.write_bytes(code)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(
        native,
        "subprocess",
        SimpleNamespace(check_output=discover, run=compile_snapshot, PIPE=-1, DEVNULL=-3),
    )
    monkeypatch.setattr(native, "CACHE", tmp_path / "cache")
    monkeypatch.setenv("WEREAD_API_KEY", "wrk-synthetic-test")
    native._toolchain.cache_clear()
    try:
        yield state
    finally:
        native._toolchain.cache_clear()


@pytest.fixture
def source(tmp_path):
    source = tmp_path / "preview.swift"
    source.write_text('print("one")\n')
    return source


def test_native_cache_reuses_verified_executable(source, toolchain):
    first = native.native_binary(source)
    assert first.read_bytes() == source.read_bytes()
    assert first.stat().st_mode & 0o777 == 0o700
    assert native.native_binary(source) == first
    assert len(toolchain.compilations) == 1


def test_native_cache_runs_and_reuses_real_swift_helper(source, tmp_path, monkeypatch):
    monkeypatch.setattr(native, "CACHE", tmp_path / "cache")
    first = native.native_binary(source)
    initial = first.stat()
    assert subprocess.check_output([first], timeout=15, text=True) == "one\n"
    cached = native.native_binary(source)
    assert cached == first
    assert (cached.stat().st_ino, cached.stat().st_mtime_ns) == (initial.st_ino, initial.st_mtime_ns)


def test_native_cache_invalidates_on_source_change(source, toolchain):
    first = native.native_binary(source)
    source.write_text('print("two")\n')
    second = native.native_binary(source)
    assert first != second
    assert first.read_bytes() != second.read_bytes() == source.read_bytes()
    assert len(toolchain.compilations) == 2


def test_native_cache_invalidates_on_sdk_build_change(source, toolchain):
    first = native.native_binary(source)
    toolchain.build = "25A101"
    native._toolchain.cache_clear()
    second = native.native_binary(source)
    assert first != second
    assert first.read_bytes() == second.read_bytes()
    assert len(toolchain.compilations) == 2


def test_native_cache_invalidates_on_frontend_change(source, toolchain):
    first = native.native_binary(source)
    toolchain.frontend.write_bytes(b"updated compiler")
    native._toolchain.cache_clear()
    assert native.native_binary(source) != first
    assert len(toolchain.compilations) == 2


def test_concurrent_native_builds_publish_one_complete_binary(source, toolchain):
    toolchain.barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        builds = [pool.submit(native.native_binary, source) for _ in range(2)]
        first, second = [build.result(timeout=15) for build in builds]
    assert first == second
    assert first.read_bytes() == source.read_bytes()
    assert list(native.CACHE.iterdir()) == [first]
    snapshots = [path for path, _ in toolchain.compilations]
    assert len(set(snapshots)) == 2 and source not in snapshots


@pytest.mark.parametrize("kind", ["symlink", "directory", "no-execute", "public"])
def test_unsafe_cached_executable_is_rejected(source, toolchain, kind):
    cached = native.native_binary(source)
    cached.unlink()
    if kind == "symlink":
        cached.symlink_to(source)
    elif kind == "directory":
        cached.mkdir(mode=0o700)
    else:
        cached.write_bytes(b"unsafe")
        cached.chmod(0o600 if kind == "no-execute" else 0o755)
    with pytest.raises(ValueError, match="Unsafe cached native executable"):
        native.native_binary(source)
    assert len(toolchain.compilations) == 1


@pytest.mark.parametrize("kind", ["symlink", "public"])
def test_unsafe_native_cache_directory_is_rejected(source, toolchain, kind):
    if kind == "symlink":
        directory = source.parent / "real-cache"
        directory.mkdir(mode=0o700)
        native.CACHE.symlink_to(directory, target_is_directory=True)
    else:
        native.CACHE.mkdir()
        native.CACHE.chmod(0o755)
    with pytest.raises(ValueError, match="private user-owned directory"):
        native.native_binary(source)
    assert not toolchain.compilations


def test_failed_native_build_leaves_no_cached_executable(source, toolchain):
    toolchain.error = b"fixture compiler diagnostic"
    with pytest.raises(ValueError, match="fixture compiler diagnostic"):
        native.native_binary(source)
    assert not list(native.CACHE.iterdir())
    toolchain.error = None
    assert native.native_binary(source).read_bytes() == source.read_bytes()


def test_prune_native_cache_keeps_recent_helpers_and_unrelated_files(tmp_path, monkeypatch):
    directory = tmp_path / "cache"
    directory.mkdir(mode=0o700)
    monkeypatch.setattr(native, "CACHE", directory)
    now = time.time()
    helpers = []
    for index, days in enumerate((100, 90, 10)):
        path = directory / f"epub_preview-{index:064x}"
        path.write_bytes(b"helper")
        path.chmod(0o700)
        os.utime(path, (now - days * 86400, now - days * 86400))
        helpers.append(path)
    unrelated = directory / "unrelated"
    unrelated.write_text("keep")
    assert native.prune_native_cache() == [helpers[0].name]
    assert not helpers[0].exists()
    assert helpers[1].exists() and helpers[2].exists() and unrelated.exists()


def test_successful_compiler_without_output_is_rejected(source, toolchain):
    toolchain.omit_output = True
    with pytest.raises(ValueError, match="did not produce an executable"):
        native.native_binary(source)
    assert not list(native.CACHE.iterdir())
