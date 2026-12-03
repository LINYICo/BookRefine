import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECK_SCRIPT = Path("tests/check.sh")
RELEASE_FILES = ("BookRefine.zip", "BookRefine.zip.sha256", "release-environment.txt", "release-notes.md")


@pytest.fixture
def snapshot(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
    for relative in (CHECK_SCRIPT, "LICENSE", "CHANGELOG.md", "bookrefine/pyproject.toml", "bookrefine/SKILL.md"):
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / relative, target)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    tree = subprocess.check_output(["git", "write-tree"], cwd=repo, text=True).strip()
    return repo, tree


def test_check_rejects_a_script_that_differs_from_the_git_snapshot(snapshot):
    repo, tree = snapshot
    with (repo / CHECK_SCRIPT).open("a") as handle:
        handle.write("\ntrue\n")

    result = subprocess.run(["sh", str(CHECK_SCRIPT), tree], cwd=repo, capture_output=True, text=True, timeout=20)

    assert result.returncode == 1
    assert "Run the check script from the Git snapshot you want to test." in result.stderr
    assert not (repo / "BookRefine.zip").exists()


@pytest.mark.parametrize("previous_release", [False, True], ids=["fresh", "existing-release"])
def test_pytest_failure_discards_staged_release_and_cleans_scratch(snapshot, tmp_path, monkeypatch, previous_release):
    repo, tree = snapshot
    scratch_parent = tmp_path / "scratch"
    scratch_parent.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(
        """#!/bin/sh
set -eu
case "$1${2:-}" in
  pythoninstall|--version) ;;
  pythonfind) printf '%s\n' "$TEST_BIN/python" ;;
  sync--project)
    mkdir -p bookrefine/.venv/bin
    ln -s "$TEST_BIN/python" bookrefine/.venv/bin/python
    for tool in ruff ty; do
      ln -s /usr/bin/true "bookrefine/.venv/bin/$tool"
    done
    ;;
  pipfreeze|pipcheck) ;;
  *) exit 91 ;;
esac
"""
    )
    (bin_dir / "python").write_text(
        """#!/bin/sh
set -eu
if [ "$1" = "-I" ] && [ "$2" = "-c" ] && [ "${3#*sys.version_info.releaselevel}" != "$3" ]; then
  echo py315
elif [ "$1" = "-m" ] && [ "$2" = pytest ] && [ "$3" != "--version" ]; then
  for arg in "$@"; do
    archive=$arg
  done
  test "$archive" = "$PWD/BookRefine.zip"
  test -s "$archive"
  test -s release-environment.txt
  test -s release-notes.md
  echo 'Simulated failed release acceptance' >&2
  exit 47
else
  exec "$TEST_PYTHON" "$@"
fi
"""
    )
    for name in ("uv", "python"):
        (bin_dir / name).chmod(0o755)
    for name in ("epubcheck", "java", "javac", "xcrun"):
        (bin_dir / name).symlink_to("/usr/bin/true")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("TEST_BIN", str(bin_dir))
    monkeypatch.setenv("TEST_PYTHON", sys.executable)
    monkeypatch.setenv("TMPDIR", str(scratch_parent))
    if previous_release:
        for name in RELEASE_FILES:
            (repo / name).write_text(name)

    result = subprocess.run(["sh", str(CHECK_SCRIPT), tree], cwd=repo, capture_output=True, text=True, timeout=20)

    assert result.returncode == 47, result.stderr
    assert "Simulated failed release acceptance" in result.stderr
    assert list(scratch_parent.iterdir()) == []
    if previous_release:
        assert {name: (repo / name).read_text() for name in RELEASE_FILES} == {name: name for name in RELEASE_FILES}
    else:
        assert not any((repo / name).exists() for name in RELEASE_FILES)
