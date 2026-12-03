# BookRefine

BookRefine is a macOS agent skill for editing, migrating, and validating EPUBs.

## Features

- Migrate EPUB 2 to EPUB 3 and edit metadata, XHTML, navigation, and footnotes.
- Replace embedded covers with user-selected images.
- Validate EPUB conformance, content integrity, and sampled page layouts.
- Search WeChat Reading for books and retrieve edition details and cover references.

## Tech stack

| Category | Technology | Details |
| --- | --- | --- |
| Runtime | CPython and uv | Manage the current stable Python and its environment |
| EPUB | lxml and Python standard library | Parse publication documents and edit ZIP members |
| Native | Swift, WebKit, Image I/O, and Security | Inspect layouts and images and manage Keychain credentials |
| Conformance | EPUBCheck and Java | Validate EPUB publications |
| Metadata | WeChat Reading gateway | Retrieve book and edition information |

## Architecture

```mermaid
flowchart TB
    Agent["Agent client"] --> Skill["BookRefine skill"]
    Skill --> EPUB["EPUB workflow"]
    EPUB --> Check["EPUBCheck and integrity checks"]
    EPUB --> Native["Swift: WebKit and Image I/O"]
    Skill --> WeRead["WeChat Reading client"]
    WeRead --> Keychain["Swift: Security"]
    WeRead --> Gateway["WeChat Reading gateway"]
```

## Project structure

```text
.
├── .github/        CI and release workflow
├── bookrefine/     Installable skill
│   ├── agents/     Agent interface metadata
│   ├── references/ Task guides
│   ├── scripts/    EPUB helpers and WeChat Reading client
│   ├── pyproject.toml
│   └── SKILL.md
├── tests/          Regression and release checks
├── WRITING.md      Documentation guidelines
└── CHANGELOG.md    Release history
```

## Requirements

Use macOS with the Swift toolchain, uv, and EPUBCheck. The Homebrew EPUBCheck formula supplies Java. Use the newest stable CPython and direct dependencies. Obtain authorization before installing or upgrading tools.

```sh
brew install uv epubcheck
xcrun swift --version
```

## Installation

Download [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip), extract it, and copy `bookrefine/` into the agent client's skill directory. For Codex, use `~/.agents/skills/`. Follow the [runtime setup](bookrefine/SKILL.md#runtime).

## Usage

Ask `$bookrefine` to edit an EPUB, migrate it to EPUB 3, or inspect a layout. The skill preserves the source and keeps its cover unless you explicitly select a replacement. WeChat Reading queries require an [API key](bookrefine/references/weread.md).

Swift WebKit supplies the primary layout checks. Safari MCP is optional and requires explicit approval before each use. Apple Books and VoiceOver testing is reserved for the user. See the [validation guide](bookrefine/references/validation.md).

## Development

Prepare the development environment from the repository root. Use Apple Silicon for the full macOS acceptance workflow.

```sh
(
  export UV_PYTHON_INSTALL_DIR="$PWD/bookrefine/.uv-python"
  uv python install cpython --upgrade --no-bin
  uv sync --project bookrefine --python "$(uv python find --no-project --managed-python cpython)" --group dev --upgrade
)
bookrefine/.venv/bin/python -m pytest -c bookrefine/pyproject.toml tests
```

Run full acceptance against a committed or staged Git snapshot:

```sh
sh tests/check.sh
BOOKREFINE_AUDIT_LATEST=1 sh tests/check.sh "$(git write-tree)"
```

Full acceptance checks source quality, native Swift code, regression tests, and installation from the release ZIP. The optional latest-version audit compares installed direct dependencies with upstream stable releases. Set `BOOKREFINE_AUDIT_SECURITY=1` to include the optional uv security audit.

Follow [WRITING.md](WRITING.md) when editing documentation.

## Release

For an authorized release, update version metadata in `bookrefine/pyproject.toml` and `bookrefine/SKILL.md`, move the applicable entries in [CHANGELOG.md](CHANGELOG.md), and push a `Release vX.Y.Z` commit. GitHub Actions verifies and publishes the tested ZIP.

## License

[MIT](LICENSE)
