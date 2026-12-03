# BookRefine

BookRefine is a macOS agent skill for editing, migrating, and validating EPUB publications.

## Features

- Migrate EPUB 2 to EPUB 3 before editing.
- Update metadata and replace user-selected covers through commands.
- Edit XHTML, navigation, and footnotes through agent-guided lxml edits and integrity checks.
- Check conformance, content integrity, images, and sampled page layouts.
- Search WeChat Reading for books, edition details, and cover references.

## Tech stack

| Category | Technology | Details |
| --- | --- | --- |
| EPUB | CPython, lxml | Inspect and edit publication resources |
| Native | Swift, WebKit for SwiftUI, Image I/O, Security | Inspect layouts and images and manage credentials |
| Validation | EPUBCheck, Java | Check EPUB conformance |
| Metadata | WeChat Reading gateway | Retrieve book information |
| Environment | uv | Manage Python and dependencies |

## Architecture

```mermaid
flowchart TB
    Agent["Agent client"] --> Skill["BookRefine skill"]
    Skill --> EPUB["EPUB workflow"]
    EPUB --> Check["EPUBCheck and integrity checks"]
    EPUB --> Native["Compiled Swift: WebPage and Image I/O"]
    Skill --> WeRead["WeChat Reading client"]
    WeRead --> Keychain["Compiled Swift: Security"]
    WeRead --> Gateway["WeChat Reading gateway"]
```

## Project structure

```text
.
├── .github/         CI and release workflow
├── bookrefine/
│   ├── agents/      Agent interface metadata
│   ├── references/  Task guides
│   ├── scripts/     EPUB helpers, native tools, and WeChat Reading client
│   ├── pyproject.toml
│   └── SKILL.md
├── tests/           Regression and release checks
├── WRITING.md       Documentation guidelines
└── CHANGELOG.md     Release history
```

## Installation

Use macOS 26 or later with the current Swift toolchain and macOS SDK. Install uv and EPUBCheck with Homebrew; EPUBCheck requires Java.

```sh
brew install uv epubcheck
xcrun swift --version
```

All direct software dependencies follow the **Latest** stable release policy. uv selects compatible releases without package version pins. The Python minimum in `pyproject.toml` specifies language compatibility. GitHub Actions references use immutable commits maintained by Dependabot.

Download [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip), extract it, and copy `bookrefine/` into the agent client's skill directory. For Codex, use `~/.agents/skills/`. Follow the installed version's runtime instructions. The [main branch guide](bookrefine/SKILL.md#runtime) describes the development version.

## Usage

Ask `$bookrefine` to refine an EPUB, migrate it to EPUB 3, or inspect its layout. Select any replacement cover yourself. Configure a [WeChat Reading API key](bookrefine/references/weread.md) for book queries.

From the installed skill directory, run `.venv/bin/python -m scripts.epub_workflow --help` for migration, metadata, cover replacement, and layout commands. For body text, footnotes, and navigation changes, the agent edits publication resources with [lxml and the safety helpers](bookrefine/references/editing.md).

See [validation and delivery](bookrefine/references/validation.md) for platform requirements and preview limitations.

## Development

The acceptance script requires `java` and `javac` on `PATH`. If macOS cannot find them after Homebrew installs EPUBCheck, run `export PATH="$(brew --prefix openjdk)/bin:$PATH"` in the current shell.

Prepare the development environment from the repository root:

```sh
java -version
javac -version
epubcheck --version
(
  export UV_PYTHON_INSTALL_DIR="$PWD/bookrefine/.uv-python"
  uv python install cpython --upgrade --no-bin
  uv sync --project bookrefine --python "$(uv python find --no-project --managed-python cpython)" --group dev --upgrade
)
bookrefine/.venv/bin/python -m pytest -c bookrefine/pyproject.toml tests
```

Run the native credential test from a macOS session with an unlocked Keychain. The test uses a disposable service name and a synthetic credential.

```sh
BOOKREFINE_TEST_KEYCHAIN=1 bookrefine/.venv/bin/python -m pytest -c bookrefine/pyproject.toml tests/test_weread_keychain.py
```

Store real-book test files, cover images, and private reports outside the Git repository. Keep candidates and reports in a separate subdirectory beside the test books.

Run full macOS acceptance against a Git snapshot:

```sh
sh tests/check.sh
sh tests/check.sh "$(git write-tree)"
```

Acceptance resolves current compatible stable dependencies, checks environment consistency, runs Ruff, ty, Swift type checking, regression tests, and standalone ZIP installation. Run acceptance against the current commit before relying on native workflows. Native rendering and Keychain access depend on the local macOS environment. Set `BOOKREFINE_AUDIT_SECURITY=1` to include the uv security audit.

Follow [WRITING.md](WRITING.md). For an authorized release, update the version declarations and [Changelog](CHANGELOG.md), then push a `Release vX.Y.Z` commit. The release workflow publishes the tested ZIP.

## License

[MIT](LICENSE)
