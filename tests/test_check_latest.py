import io
import json
import subprocess
from unittest.mock import Mock
from urllib.error import URLError

import check_latest
import pytest
from packaging.version import Version


def test_latest_release_excludes_prerelease_and_yanked_files(monkeypatch):
    files = [
        {"filename": "sample-1.9.tar.gz"},
        {"filename": "sample-1.10-py3-none-any.whl", "yanked": False},
        {"filename": "sample-1.11.tar.gz", "yanked": "Withdrawn"},
        {"filename": "sample-2.0-py3-none-any.whl", "yanked": True},
        {"filename": "sample-3.0rc1.tar.gz"},
        {"filename": "sample-4.0.dev1-py3-none-any.whl"},
    ]
    monkeypatch.setattr(check_latest, "urlopen", Mock(return_value=io.BytesIO(json.dumps({"files": files}).encode())))

    assert check_latest.latest_release("sample") == Version("1.10")


@pytest.fixture
def configured_audit(tmp_path, monkeypatch):
    config = tmp_path / "bookrefine" / "pyproject.toml"
    config.parent.mkdir()
    config.write_text('[project]\ndependencies = ["sample"]\n[dependency-groups]\ndev = []\n')
    monkeypatch.setattr(check_latest, "__file__", str(tmp_path / "tests" / "check_latest.py"))
    monkeypatch.setattr(check_latest, "version", Mock(return_value="1.0"))


@pytest.mark.parametrize(
    ("returncode", "diagnostic"),
    [(0, "resolves on this runner"), (1, "requires Python >=4")],
    ids=["resolvable", "incompatible"],
)
def test_version_difference_fails_audit(configured_audit, monkeypatch, capsys, returncode, diagnostic):
    monkeypatch.setattr(check_latest, "latest_release", Mock(return_value=Version("2.0")))
    result = subprocess.CompletedProcess([], returncode, stderr="requires Python >=4")
    resolve = Mock(return_value=result)
    monkeypatch.setattr(check_latest.subprocess, "run", resolve)

    assert check_latest.main() == 1
    assert resolve.call_args.kwargs["input"] == "sample==2.0\n"
    captured = capsys.readouterr()
    assert "installed 1.0, latest stable on PyPI 2.0" in captured.out
    assert diagnostic in captured.err


def test_network_error_fails_audit_without_resolving(configured_audit, monkeypatch, capsys):
    monkeypatch.setattr(check_latest, "urlopen", Mock(side_effect=URLError("offline")))
    resolve = Mock()
    monkeypatch.setattr(check_latest.subprocess, "run", resolve)

    assert check_latest.main() == 1
    assert "sample: could not determine the latest stable PyPI release" in capsys.readouterr().err
    resolve.assert_not_called()
