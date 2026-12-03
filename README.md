# BookRefine

BookRefine is a macOS agent skill for EPUB editing, EPUB 3 migration, and publication validation. It preserves the source file and limits changes to the authorized scope.

## Features

- Migrate EPUB 2 to EPUB 3 before editing.
- Edit metadata, XHTML, navigation, and footnotes, and replace user-selected covers.
- Check conformance, content integrity, images, and sampled page layouts.
- Search WeChat Reading and retrieve edition details and cover references.

## Tech stack

| Category | Technology | Details |
| --- | --- | --- |
| Runtime | CPython, uv, lxml | Manage Python and process EPUB documents |
| Native | Swift 6, WebKit for SwiftUI, Image I/O, Security | Inspect layouts and images and manage credentials |
| Conformance | EPUBCheck, Java | Validate EPUB publications |
| Metadata | WeChat Reading gateway | Retrieve book information |

## Architecture

```mermaid
flowchart TB
    Agent["Agent client"] --> Skill["BookRefine skill"]
    Skill --> EPUB["EPUB workflow"]
    EPUB --> Check["EPUBCheck and integrity checks"]
    EPUB --> Native["Swift: WebPage and Image I/O"]
    Skill --> WeRead["WeChat Reading client"]
    WeRead --> Keychain["Swift: Security"]
    WeRead --> Gateway["WeChat Reading gateway"]
```

## Project structure

```text
.
├── .github/         CI and release workflow
├── bookrefine/
│   ├── agents/      Agent interface metadata
│   ├── references/  Task guides
│   ├── scripts/     EPUB helpers and WeChat Reading client
│   ├── pyproject.toml
│   └── SKILL.md
├── tests/           Regression and release checks
├── WRITING.md       Documentation guidelines
└── CHANGELOG.md     Release history
```

## Installation

Use macOS 26 or later with the matching Swift 6 toolchain and SDK and install uv and EPUBCheck with Homebrew. EPUBCheck requires Java.

```sh
brew install uv epubcheck
xcrun swift --version
```

Download [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip), extract it, and copy `bookrefine/` into the agent client's skill directory. For Codex, use `~/.agents/skills/`. Follow the installed version's runtime instructions. The [main branch guide](bookrefine/SKILL.md#runtime) describes the development version.

## Usage

Ask `$bookrefine` to refine an EPUB, migrate an EPUB 2 publication, or inspect a layout. Select any replacement cover yourself. For book searches, configure a [WeChat Reading API key](bookrefine/references/weread.md).

See the [validation guide](bookrefine/references/validation.md) for platform requirements, optional Safari MCP diagnostics, and user-only Apple Books and VoiceOver acceptance.

## Development

From the repository root, install the current stable CPython and development dependencies:

```sh
(
  export UV_PYTHON_INSTALL_DIR="$PWD/bookrefine/.uv-python"
  uv python install cpython --upgrade --no-bin
  uv sync --project bookrefine --python "$(uv python find --no-project --managed-python cpython)" --group dev --upgrade
)
bookrefine/.venv/bin/python -m pytest -c bookrefine/pyproject.toml tests
```

Run full macOS acceptance against a Git snapshot:

```sh
sh tests/check.sh
BOOKREFINE_AUDIT_LATEST=1 sh tests/check.sh "$(git write-tree)"
```

Acceptance checks environment consistency with uv, then runs Ruff, ty, Swift type checking, regression tests, and standalone ZIP installation. The independent optional audit compares direct dependencies with the latest non-yanked stable PyPI releases. Set `BOOKREFINE_AUDIT_SECURITY=1` to include the uv security audit.

Follow [WRITING.md](WRITING.md). For an authorized release, update both version declarations, move the relevant [Changelog](CHANGELOG.md) entries, and push a `Release vX.Y.Z` commit. The release workflow publishes the tested ZIP.

## License

[MIT](LICENSE)
