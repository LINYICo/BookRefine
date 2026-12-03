import io
import json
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


def test_version_difference_fails_audit(configured_audit, monkeypatch, capsys):
    monkeypatch.setattr(check_latest, "latest_release", Mock(return_value=Version("2.0")))
    assert check_latest.main() == 1
    captured = capsys.readouterr()
    assert "installed 1.0, latest stable on PyPI 2.0" in captured.out
    assert "update with uv" in captured.err


def test_network_error_fails_audit(configured_audit, monkeypatch, capsys):
    monkeypatch.setattr(check_latest, "urlopen", Mock(side_effect=URLError("offline")))
    assert check_latest.main() == 1
    assert "sample: could not determine the latest stable PyPI release" in capsys.readouterr().err


def test_missing_dependency_fails_audit(configured_audit, monkeypatch, capsys):
    monkeypatch.setattr(check_latest, "version", Mock(side_effect=check_latest.PackageNotFoundError("sample")))
    assert check_latest.main() == 1
    assert "sample: not installed" in capsys.readouterr().err
