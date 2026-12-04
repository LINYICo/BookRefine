set -eu

if [ "$(uname -s)" != Darwin ]; then
  echo "BookRefine checks require macOS." >&2
  exit 1
fi

cd "$(dirname "$0")/.."
root=$(pwd -P)
source=$(git rev-parse --verify --end-of-options "${1:-HEAD}^{}")
source_type=$(git cat-file -t "$source")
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

unset VIRTUAL_ENV UV_PYTHON UV_PROJECT_ENVIRONMENT WEREAD_API_KEY
export UV_PYTHON_INSTALL_DIR="$scratch/python"
uv python install cpython --upgrade --no-bin
interpreter=$(uv python find --no-project --managed-python cpython)
ruff_target=$("$interpreter" -I -c 'import sys; assert sys.version_info.releaselevel == "final"; print(f"py{sys.version_info.major}{sys.version_info.minor}")')
uv sync --project bookrefine --python "$interpreter" --group dev --upgrade
uv pip check --python bookrefine/.venv/bin/python
ruff=bookrefine/.venv/bin/ruff
"$ruff" check --config bookrefine/pyproject.toml --target-version "$ruff_target" .
"$ruff" format --check --config bookrefine/pyproject.toml --target-version "$ruff_target" .
python=bookrefine/.venv/bin/python
ty=bookrefine/.venv/bin/ty
"$ty" check --project bookrefine --python "$snapshot/bookrefine/.venv" --error-on-warning bookrefine/scripts tests
sh -n tests/check.sh
xcrun swiftc -swift-version 6 -target "$(uname -m)-apple-macosx26.0" -typecheck bookrefine/scripts/epub_preview.swift
xcrun swiftc -swift-version 6 -target "$(uname -m)-apple-macosx26.0" -typecheck bookrefine/scripts/weread/keychain.swift

version=$("$python" -I -c 'import tomllib; from pathlib import Path; print(tomllib.loads(Path("bookrefine/pyproject.toml").read_text())["project"]["version"])')
grep -Fxq "  version: \"$version\"" bookrefine/SKILL.md
awk -v heading="## $version - " '
  /^## / {
    section++
    if (section == 1 && $0 != "## Unreleased") exit
    if (section == 2) {
      found = index($0, heading) == 1
      exit
    }
  }
  END { if (!found) exit 1 }
' CHANGELOG.md
{
  echo "Source: $source"
  echo "Version: $version"
  sw_vers
  "$python" -VV
  uv --version
  "$ruff" --version
  "$ty" --version
  "$python" -m pytest --version
  java -version 2>&1
  javac -version 2>&1
  epubcheck --version
  xcrun swift --version
  uv pip freeze --python "$python"
} >"$scratch/environment.txt" 2>&1
cat "$scratch/environment.txt"
"$python" -m pytest -c bookrefine/pyproject.toml tests -rP --junitxml="$scratch/pytest.xml" --release-zip "$snapshot/BookRefine.zip"
audit=0
if [ "${BOOKREFINE_AUDIT_SECURITY:-0}" = 1 ]; then
  uv audit --project bookrefine --locked --no-dev
  audit=1
fi

shasum -a 256 BookRefine.zip >BookRefine.zip.sha256
"$python" tests/acceptance_report.py --source "$source" --source-type "$source_type" --version "$version" \
  --environment "$scratch/environment.txt" --junit "$scratch/pytest.xml" --archive BookRefine.zip \
  --audit "$audit" --output BookRefine.acceptance.json
cp BookRefine.zip BookRefine.zip.sha256 BookRefine.acceptance.json "$root/"
