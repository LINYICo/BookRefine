# BookRefine

BookRefine is a macOS agent skill for inspecting, editing, converting, and validating EPUBs. It also queries WeChat Reading through its read-only gateway.

## Requirements

| Category | Tools and dependencies | Managed by | Version |
| --- | --- | --- | --- |
| System tools | uv, EPUBCheck, jq | Homebrew (recommended) | Latest |
| Runtime environment | Python (CPython) | uv | Latest |
| Project dependencies | epublib, beautifulsoup4, lxml, ebook-convert, keyring | uv | Latest |
| Development dependencies | Ruff, ty, pytest, shuck-cli, types-lxml | uv | Latest |

Install the system tools with Homebrew.

```sh
brew install uv epubcheck jq
```

The [Homebrew EPUBCheck formula](https://formulae.brew.sh/formula/epubcheck) supplies OpenJDK. For a manual [EPUBCheck installation](https://github.com/w3c/epubcheck/releases/latest), provide a compatible Java runtime.

The skill runs on macOS using runtime builds available for the Mac's architecture. Apple Silicon (arm64) is the tested release target. The full development workflow requires Apple Silicon because the [Shuck PyPI distribution](https://pypi.org/project/shuck-cli/) currently provides only an arm64 wheel for macOS.

**Latest** means the newest stable release. An installed skill uses the newest stable CPython allowed by its [`requires-python` range](bookrefine/pyproject.toml). Full checks require the latest stable CPython reported by python.org. When a new Python version falls outside the range, verify compatibility, update the code and range as needed, and pass the full checks before publishing. Scheduled CI also compares every direct Python dependency with its latest stable PyPI release and reports version gaps with uv's resolution diagnostics where applicable. GitHub Actions remain pinned to commit SHAs.

## Install and use

1. Download and extract [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip).
2. Copy the extracted `bookrefine/` folder into your agent client's skill directory. For Codex, use `~/.agents/skills/`.
3. Follow the [runtime setup](bookrefine/SKILL.md#runtime) from the installed directory.

Ask `$bookrefine` to replace a cover, repair navigation, convert a book, or explain EPUBCheck results. For read-only queries, follow the [WeChat Reading credential setup](bookrefine/references/weread.md#configure-credentials).

## Development

Use a full JDK with `java` and `javac` on `PATH`. For Homebrew OpenJDK, add its `bin` directory to `PATH`. GitHub Actions provisions its JDK with `setup-java`.

```sh
export PATH="$(brew --prefix openjdk)/bin:$PATH"
javac -version
```

From the repository root, prepare the uv-managed development environment and run a targeted regression test.

```sh
uv python install cpython --upgrade --no-bin
uv sync --project bookrefine --python "$(uv python find --no-project --managed-python cpython)" --group dev --upgrade
bookrefine/.venv/bin/python -m pytest -c bookrefine/pyproject.toml tests/test_epub_safe.py
```

Use `tests` in place of the module path to run the regression suite. The release ZIP test runs when pytest receives an explicit `--release-zip` path. Keep real books and private reports under `tests/Testfile/`.

Run full acceptance against the current commit or the staged Git snapshot.

```sh
sh tests/check.sh
sh tests/check.sh "$(git write-tree)"
```

The script prepares a fresh development environment for that snapshot, runs the lint, format, type, shell, and pytest checks, and exercises the ZIP in an independent runtime environment. After all checks pass it copies the ZIP, SHA-256 checksum, environment record, and release notes to the repository root. Set `BOOKREFINE_AUDIT_LATEST=1` to include the scheduled PyPI version audit locally.

## Release

For an authorized release, update the version in `bookrefine/pyproject.toml`, `bookrefine/SKILL.md`, and [RELEASES.md](RELEASES.md). Push a `Release vX.Y.Z` commit to `main`. GitHub Actions runs full acceptance for that commit, verifies the resulting ZIP checksum, and publishes `BookRefine.zip`.

## License

[MIT](LICENSE)
