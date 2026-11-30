set -eu

cd "$(dirname "$0")/.."
uv sync --project bookrefine --upgrade
uvx --refresh ruff check .
uvx ruff format --check .
shuck check .
epubcheck --version
git archive --format=zip --output=BookRefine.zip "${1:-HEAD}" LICENSE bookrefine
uv run --project bookrefine --no-sync python -m unittest discover -s tests -v
