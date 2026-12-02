# BookRefine

BookRefine is a macOS agent skill for inspecting, editing, converting, and validating EPUBs and querying WeChat Reading. It supports targeted metadata, cover, XHTML, navigation, and footnote edits, EPUB 2 migration, and read-only queries for books, shelves, progress, highlights, and notes.

## Requirements

**Latest** means the latest stable release. Use uv-managed CPython within the compatibility range in [pyproject.toml](bookrefine/pyproject.toml).

| Scope | Dependencies | Version |
| --- | --- | --- |
| Python runtime | epublib, beautifulsoup4, lxml, ebook-convert, keyring | Latest |
| System tools | uv, EPUBCheck, Java, jq | Latest |
| Development | Ruff, ty, pytest, shuck-cli, types-lxml | Latest |

Install uv, EPUBCheck, Java, and jq separately. EPUBCheck needs Java, and the test suite also needs `javac`. WeChat Reading queries require an API key. [EPUBCheck releases](https://github.com/w3c/epubcheck/releases/latest) · [uv installation](https://docs.astral.sh/uv/getting-started/installation/)

## Install and use

1. Download and extract [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip).
2. Copy the extracted `bookrefine/` directory into your agent client's skill directory. For Codex, use `~/.agents/skills/`.
3. Follow the [runtime setup](bookrefine/SKILL.md#runtime) from the installed directory. Routine tasks use that prepared environment.

Ask `$bookrefine` to repair navigation, convert a book, or explain EPUBCheck results. See the [task guides](bookrefine/SKILL.md#task-guides) and [WeChat Reading setup](bookrefine/references/weread.md#configure-credentials).

## Development

Run the same checks as CI from the repository root on Apple Silicon macOS. The [Shuck PyPI distribution](https://pypi.org/project/shuck-cli/) currently provides an Apple Silicon macOS wheel.

```sh
sh tests/check.sh
```

The check script resolves one Git snapshot, prepares its dev environment with `uv sync --group dev --upgrade`, runs Ruff, ty, Shuck and pytest, then validates and smoke-tests the actual ZIP in a clean runtime-only environment. It records installed versions and emits the ZIP, checksum and release notes after all checks pass. To check staged changes, use `sh tests/check.sh "$(git write-tree)"`. Keep real books and private reports under `tests/Testfile/`.

For targeted development in the working tree, prepare its virtual environment and collect tests with the project interpreter.

```sh
uv sync --project bookrefine --python "$(uv python find --no-project --managed-python cpython)" --group dev --upgrade
bookrefine/.venv/bin/python -m pytest -c bookrefine/pyproject.toml tests --collect-only
```

Check whether Homebrew Ruff or Shuck is installed and used by other projects. After validating the migration, the maintainer can remove unused installations with `brew uninstall ruff shuck`.

## Release

For an authorized release, update the version in `bookrefine/pyproject.toml`, `bookrefine/SKILL.md`, and [RELEASES.md](RELEASES.md), then push a `Release vX.Y.Z` commit to `main`. GitHub Actions publishes the verified `BookRefine.zip` from that commit after macOS checks pass.

## License

[MIT](LICENSE)
