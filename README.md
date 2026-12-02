# BookRefine

BookRefine is a macOS agent skill for editing, converting, and validating EPUBs and querying WeChat Reading.

## Features

- Inspect metadata, replace covers, and repair XHTML, navigation, and footnotes.
- Convert books and migrate EPUB 2 publications to EPUB 3.
- Compare candidate files with the source and validate them with EPUBCheck.
- Search for books and query shelves, progress, highlights, and notes through the read-only WeChat Reading gateway.

## Tech stack

| Category | Technology | Details |
| --- | --- | --- |
| Runtime | CPython and uv | Manage Python and its environment on macOS |
| EPUB editing | epublib, lxml, and Beautiful Soup | Inspect packages and edit XML, XHTML, and resources |
| Conversion and validation | ebook-convert and EPUBCheck | Convert formats and verify EPUB conformance |
| WeChat Reading | WeChat Reading gateway | Send read-only requests and store credentials in macOS Keychain |

## Architecture

```mermaid
flowchart TB
    Agent["Agent client"] --> Skill["BookRefine"]
    Skill --> EPUB["EPUB editing and conversion"]
    EPUB --> Validation["Fidelity checks and EPUBCheck"]
    Skill --> CLI["WeChat Reading CLI"]
    Keychain["Environment or macOS Keychain"] --> CLI
    CLI --> Gateway["WeChat Reading gateway"]
```

## Project structure

```text
.
├── .github/           CI and release workflow
├── bookrefine/        Installable skill
│   ├── agents/        Agent interface metadata
│   ├── references/    Task guides
│   ├── scripts/       EPUB helpers and WeChat Reading CLI
│   ├── pyproject.toml Python compatibility and dependencies
│   └── SKILL.md       Runtime setup and task workflow
├── tests/             Regression tests and release checks
└── CHANGELOG.md       Release history and release notes
```

## Requirements

| Category | Dependencies | Managed by | Version |
| --- | --- | --- | --- |
| System tools | uv, EPUBCheck, jq | Homebrew | Latest |
| Runtime environment | Python (CPython) | uv | Latest |
| Runtime dependencies | epublib, beautifulsoup4, lxml, ebook-convert, keyring | uv | Latest |
| Development dependencies | Ruff, ty, pytest, shuck-cli, types-lxml, packaging | uv | Latest |

Install the system tools on macOS. The [Homebrew EPUBCheck formula](https://formulae.brew.sh/formula/epubcheck) supplies OpenJDK. For a manual [EPUBCheck installation](https://github.com/w3c/epubcheck/releases/latest), provide a compatible Java runtime.

```sh
brew install uv epubcheck jq
```

**Latest** means the newest stable release. The runtime setup and authorized maintenance use a skill-local managed CPython within [`requires-python`](bookrefine/pyproject.toml). Full checks verify the latest stable CPython reported by python.org, and scheduled and release CI compare the installed direct dependencies with the latest stable PyPI releases. uv resolves runtime and development requirements in the same project lock. Release checks also resolve the installed runtime set from the runtime requirements alone. When the newest Python is outside the supported range, verify compatibility and update the range before publishing.

Release acceptance runs on Apple Silicon. The full development workflow requires Apple Silicon because the [Shuck PyPI distribution](https://pypi.org/project/shuck-cli/) provides an arm64 wheel for macOS. Runtime installation depends on compatible builds for the Mac's architecture.

## Installation

1. Download and extract [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip).
2. Copy `bookrefine/` into your agent client's skill directory. For Codex, use `~/.agents/skills/`.
3. Follow the [runtime setup](bookrefine/SKILL.md#runtime) from the installed directory.

## Usage

Ask `$bookrefine` to replace a cover, repair navigation, convert a document, or explain EPUBCheck results. Use the [task guides](bookrefine/SKILL.md#task-guides) for EPUB work. WeChat Reading queries require an [API key](bookrefine/references/weread.md#configure-credentials).

BookRefine keeps the embedded cover unless you request a replacement. Use the [layout check](bookrefine/references/validation.md#apple-books) to sample an EPUB locally with WebKit. The layout check and optional QR review use the macOS Swift toolchain.

## Development

Use a JDK with `java` and `javac` on `PATH`. With Homebrew OpenJDK, add its `bin` directory. CI uses the SHA-pinned `setup-java` action.

```sh
export PATH="$(brew --prefix openjdk)/bin:$PATH"
javac -version
```

From the repository root, prepare the development environment and run a targeted regression test.

```sh
(
  export UV_PYTHON_INSTALL_DIR="$PWD/bookrefine/.uv-python"
  uv python install cpython --upgrade --no-bin
  uv sync --project bookrefine --python "$(uv python find --no-project --managed-python cpython)" --group dev --upgrade
)
bookrefine/.venv/bin/python -m pytest -c bookrefine/pyproject.toml tests/test_epub_safe.py
```

Pass `tests` as the test path for the regression suite. Keep real books and private reports under `tests/Testfile/`.

Run full acceptance for the current commit, or pass the staged Git tree when testing changes before committing.

```sh
sh tests/check.sh
BOOKREFINE_AUDIT_LATEST=1 sh tests/check.sh "$(git write-tree)"
```

Full acceptance checks the snapshot, builds its ZIP, and passes that archive to pytest for an independent runtime installation and smoke test. It writes the ZIP, checksum, environment record, and release notes to the repository root after the checks pass. Set `BOOKREFINE_AUDIT_LATEST=1` to include the PyPI audit locally. It compares direct dependencies with upstream stable releases and uses uv to diagnose version differences.

Set `BOOKREFINE_AUDIT_SECURITY=1` to opt in to uv's preview security audit for locked runtime dependencies.

## Release

Update the version in `bookrefine/pyproject.toml`, `bookrefine/SKILL.md`, and [CHANGELOG.md](CHANGELOG.md). Push an authorized `Release vX.Y.Z` commit to `main`. GitHub Actions runs full acceptance and verifies the checksum before publishing the ZIP. Use the same changelog entry for the Linear project update.

## License

[MIT](LICENSE)
