set -eu

if [ "$(uname -s)" != Darwin ]; then
  echo "BookRefine checks require macOS." >&2
  exit 1
fi

cd "$(dirname "$0")/.."
root=$(pwd -P)
source=$(git rev-parse --verify --end-of-options "${1:-HEAD}")
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
trap 'exit 1' HUP INT TERM
snapshot="$scratch/source"
mkdir "$snapshot"
git archive --format=tar --output="$scratch/source.tar" "$source"
tar -xf "$scratch/source.tar" -C "$snapshot"
cmp -s tests/check.sh "$snapshot/tests/check.sh" || {
  echo "Run the check script from the Git snapshot you want to test." >&2
  exit 1
}
git archive --format=zip --output="$snapshot/BookRefine.zip" "$source" LICENSE bookrefine
cd "$snapshot"

unset VIRTUAL_ENV UV_PYTHON UV_PROJECT_ENVIRONMENT
export UV_PYTHON_INSTALL_DIR="$scratch/python"
uv python install cpython --upgrade --no-bin
interpreter=$(uv python find --no-project --managed-python cpython)
ruff_target=$(
  "$interpreter" -I - <<'PY'
import json
import re
import sys
from urllib.request import urlopen

try:
    with urlopen(
        "https://www.python.org/api/v2/downloads/release/?is_latest=true&is_published=true&pre_release=false&version=3",
        timeout=30,
    ) as response:
        releases = json.load(response)
    (latest,) = (
        row["name"].removeprefix("Python ")
        for row in releases
        if row["is_latest"] and row["is_published"] and not row["pre_release"] and row["version"] == 3
    )
    if not re.fullmatch(r"3\.\d+\.\d+", latest):
        raise ValueError("missing stable CPython version")
except OSError, ValueError, TypeError, KeyError:
    sys.exit("Unable to determine the latest stable CPython from python.org.")

current = ".".join(map(str, sys.version_info[:3]))
if sys.version_info.releaselevel != "final" or current != latest:
    sys.exit(f"python.org reports Python {latest}; uv selected {current}. Update uv and retry.")
print(f"py{sys.version_info.major}{sys.version_info.minor}")
PY
)
uv sync --project bookrefine --python "$interpreter" --group dev --upgrade
ruff=bookrefine/.venv/bin/ruff
"$ruff" check --config bookrefine/pyproject.toml --target-version "$ruff_target" .
"$ruff" format --check --config bookrefine/pyproject.toml --target-version "$ruff_target" .
python=bookrefine/.venv/bin/python
ty=bookrefine/.venv/bin/ty
shuck=bookrefine/.venv/bin/shuck
"$ty" check --project bookrefine --python "$snapshot/bookrefine/.venv" --error-on-warning bookrefine/scripts tests
"$shuck" check --isolated .github/workflows tests/check.sh
"$shuck" format --isolated --check --dialect posix --indent-style space --indent-width 2 tests/check.sh
sh -n tests/check.sh
xcrun swiftc -typecheck bookrefine/scripts/epub_preview.swift

version=$("$python" -I -c 'import tomllib; from pathlib import Path; print(tomllib.loads(Path("bookrefine/pyproject.toml").read_text())["project"]["version"])')
grep -Fxq "  version: \"$version\"" bookrefine/SKILL.md
awk -v heading="## $version - " '
  /^## / {
    if (!unreleased && $0 == "## Unreleased") {
      unreleased = 1
      next
    }
    if (found || !unreleased || index($0, heading) != 1) exit
    found = 1
    next
  }
  found { print }
  END { if (!found) exit 1 }
' CHANGELOG.md >release-notes.md
{
  echo "Source: $source"
  echo "Version: $version"
  sw_vers
  "$python" -VV
  uv --version
  "$ruff" --version
  "$ty" --version
  "$python" -m pytest --version
  "$shuck" --version
  jq --version
  java -version 2>&1
  javac -version 2>&1
  epubcheck --version
  xcrun swift --version
  uv pip freeze --python "$python"
} >release-environment.txt
cat release-environment.txt
"$python" -m pytest -c bookrefine/pyproject.toml tests -rP --release-zip "$snapshot/BookRefine.zip"
if [ "${BOOKREFINE_AUDIT_LATEST:-0}" = 1 ]; then
  "$python" -I tests/check_latest.py
fi

if [ "${BOOKREFINE_AUDIT_SECURITY:-0}" = 1 ]; then
  uv audit --project bookrefine --locked --no-dev
fi

shasum -a 256 BookRefine.zip >BookRefine.zip.sha256
cp BookRefine.zip BookRefine.zip.sha256 release-environment.txt release-notes.md "$root/"
