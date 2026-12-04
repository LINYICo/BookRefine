import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from bookrefine.scripts import native
from bookrefine.scripts.process_support import process_environment


@pytest.mark.skipif(os.environ.get("BOOKREFINE_TEST_KEYCHAIN") != "1", reason="Requires an unlocked local Keychain")
def test_keychain_credential_lifecycle_on_macos(tmp_path, monkeypatch):
    monkeypatch.setattr(native, "CACHE", tmp_path / "native")
    original = Path(native.__file__).parent / "weread" / "keychain.swift"
    source = tmp_path / original.name
    service = f"BookRefine.WeRead.Test.{uuid4()}"
    code = original.read_text(encoding="utf-8")
    assert code.count('"BookRefine.WeRead"') == 1
    source.write_text(code.replace('"BookRefine.WeRead"', f'"{service}"'), encoding="utf-8")
    helper = native.native_binary(source)
    env = process_environment()
    initial = b"wrk-local-keychain-test"
    updated = b"wrk-local-keychain-test-updated"

    def call(action, value=b""):
        return subprocess.run([helper, action], input=value, capture_output=True, env=env, timeout=30, check=False)

    def find_item():
        command = ["/usr/bin/security", "find-generic-password", "-s", service, "-a", "api-key"]
        return subprocess.run(command, capture_output=True, env=env, timeout=30, check=False).returncode

    assert call("get").returncode == 3
    try:
        assert call("set", initial).returncode == 0
        assert find_item() == 0
        first = call("get")
        assert first.returncode == 0 and first.stdout == initial
        assert call("set", b"invalid-key").returncode == 2
        assert call("get").stdout == initial
        assert call("set", updated).returncode == 0
        second = call("get")
        assert second.returncode == 0 and second.stdout == updated
    finally:
        assert call("clear").returncode == 0
    assert call("get").returncode == 3
    assert find_item() != 0
    assert call("clear").returncode == 0
