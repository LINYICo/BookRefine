import json
import os
import shutil
import subprocess
import sys
from hashlib import file_digest
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import benchmark
from tests.acceptance_report import summarize_tests

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECK_SCRIPT = Path("tests/check.sh")
RELEASE_FILES = ("BookRefine.zip", "BookRefine.zip.sha256", "BookRefine.acceptance.json")


@pytest.fixture
def snapshot(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True)
    for relative in (
        CHECK_SCRIPT,
        "tests/acceptance_report.py",
        "LICENSE",
        "CHANGELOG.md",
        "bookrefine/pyproject.toml",
        "bookrefine/SKILL.md",
    ):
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
@pytest.mark.parametrize("status", [0, 47], ids=["passing-checks", "failed-checks"])
@pytest.mark.parametrize("audit", [False, True], ids=["without-audit", "with-audit"])
def test_local_checks_only_copy_verified_release_files(
    snapshot, tmp_path, monkeypatch, previous_release, status, audit
):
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
  audit--project)
    test "$*" = 'audit --project bookrefine --locked --no-dev'
    echo 'Simulated dependency audit'
    ;;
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
    case "$arg" in --junitxml=*) junit=${arg#--junitxml=} ;; esac
    archive=$arg
  done
  printf '%s\\n' '<testsuites><testsuite><testcase classname="fixture" name="pass"/></testsuite></testsuites>' > "$junit"
  test "$archive" = "$PWD/BookRefine.zip"
  test -s "$archive"
  test ! -e release-environment.txt
  test ! -e release-notes.md
  if [ "$TEST_STATUS" != 0 ]; then
    echo 'Simulated failed release acceptance' >&2
  fi
  exit "$TEST_STATUS"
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
    monkeypatch.setenv("TEST_STATUS", str(status))
    monkeypatch.setenv("TMPDIR", str(scratch_parent))
    monkeypatch.setenv("BOOKREFINE_AUDIT_SECURITY", str(int(audit)))
    if previous_release:
        for name in RELEASE_FILES:
            (repo / name).write_text(name)

    result = subprocess.run(["sh", str(CHECK_SCRIPT), tree], cwd=repo, capture_output=True, text=True, timeout=20)

    assert result.returncode == status, result.stderr
    assert f"Source: {tree}" in result.stdout
    assert ("Simulated dependency audit" in result.stdout) == (audit and status == 0)
    assert list(scratch_parent.iterdir()) == []
    assert not (repo / "release-environment.txt").exists()
    assert not (repo / "release-notes.md").exists()
    if status == 0:
        with (repo / "BookRefine.zip").open("rb") as archive:
            digest = file_digest(archive, "sha256").hexdigest()
        assert (repo / "BookRefine.zip.sha256").read_text().split() == [digest, "BookRefine.zip"]
        acceptance = json.loads((repo / "BookRefine.acceptance.json").read_text())
        assert acceptance["source"] == tree
        assert acceptance["source_type"] == "tree"
        assert acceptance["archive_sha256"] == digest
        assert acceptance["tests"]["passed"] == 1
        assert acceptance["checks"]["security_audit"] == ("pass" if audit else "not_run")
    else:
        assert "Simulated failed release acceptance" in result.stderr
    if status and previous_release:
        assert {name: (repo / name).read_text() for name in RELEASE_FILES} == {name: name for name in RELEASE_FILES}
    elif status:
        assert not any((repo / name).exists() for name in RELEASE_FILES)


def test_acceptance_rejects_all_skipped_tests(tmp_path):
    report = tmp_path / "pytest.xml"
    report.write_text('<testsuites><testsuite><testcase name="skip"><skipped/></testcase></testsuite></testsuites>')
    with pytest.raises(ValueError, match="at least one passing test"):
        summarize_tests(report)


@pytest.mark.parametrize(
    ("operation", "payload", "code", "accepted"),
    [
        ("migrate", {"structure_checked": True}, 0, True),
        ("metadata", {"action": "edit"}, 0, True),
        ("metadata", {"action": "edit", "status": "pass"}, 0, True),
        ("metadata", {"action": "keep"}, 0, False),
        ("layout", {"status": "review"}, 1, True),
        ("layout", {"status": "incomplete"}, 0, False),
        ("layout", {"status": "pass"}, 1, False),
        ("inspect", {"status": "pass"}, 0, True),
        ("inspect", {"status": "incomplete"}, 1, True),
        ("migrate", {"structure_checked": True}, 1, False),
    ],
)
def test_benchmark_accepts_only_consistent_results(tmp_path, monkeypatch, operation, payload, code, accepted):
    def run(command, **_options):
        data = dict(payload)
        if operation not in {"layout", "inspect"}:
            candidate = Path(command[5])
            candidate.write_bytes(b"fixture")
            data["candidate_sha256"] = benchmark.sha256_file(candidate)
        else:
            assert len(command) == 5
        return SimpleNamespace(stdout=json.dumps(data), returncode=code)

    monkeypatch.setattr(benchmark.subprocess, "run", run)
    result = benchmark.measure(tmp_path / "source.epub", operation, 1)
    assert (result["median_seconds"] is not None) == accepted
