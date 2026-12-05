# BookRefine

BookRefine is a macOS agent skill for editing, migrating, and validating EPUB publications.

## Features

- Migrate EPUB 2 to EPUB 3 before editing.
- Update metadata and embed edition-verified covers through commands.
- Edit XHTML, navigation, and footnotes through agent-guided lxml edits and integrity checks.
- Check conformance, content integrity, images, and sampled page layouts.
- Search WeChat Reading for books and edition details.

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
    EPUB --> Package["OPF index and safe archive changes"]
    EPUB --> Check["Fidelity checks and EPUBCheck"]
    EPUB --> Preview["Preview staging and typed protocol"]
    Preview --> Native["Compiled Swift: WebPage and Image I/O"]
    Skill --> WeRead["WeChat Reading client"]
    WeRead --> Keychain["Compiled Swift: Security"]
    WeRead --> Gateway["WeChat Reading gateway"]
```

## Project structure

```text
.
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

All direct software dependencies follow the **Latest** stable release policy. uv selects compatible releases without package version pins. The Python minimum in `pyproject.toml` specifies language compatibility.

Download [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip), extract it, and copy `bookrefine/` into the agent client's skill directory. For Codex, use `~/.agents/skills/`. Follow the installed version's [runtime setup](bookrefine/references/runtime.md).

## Usage

Ask `$bookrefine` to refine an EPUB, migrate it to EPUB 3, or inspect its layout. Supply a verified cover or request a web search for the exact edition. Configure an API key for book queries. [WeChat Reading setup](bookrefine/references/weread.md)

Run `.venv/bin/python -m scripts.epub_workflow inspect source.epub` from the installed skill directory for a read-only package summary. Run the same module with `--help` for migration, metadata, cover replacement, and layout commands. For body text, footnotes, and navigation changes, use [lxml and the safety helpers](bookrefine/references/editing.md).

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

Run full macOS acceptance locally against a Git snapshot:

```sh
sh tests/check.sh
sh tests/check.sh "$(git write-tree)"
```

Acceptance resolves current compatible stable dependencies, checks environment consistency, runs Ruff, ty, Swift type checking, regression tests, and standalone ZIP installation. The script writes the verified `BookRefine.zip`, its SHA-256 checksum, and `BookRefine.acceptance.json` after checks pass. The acceptance report records the Git object, actual environment, archive digest, test counts, skipped tests, and audit status. Native rendering and Keychain access depend on the local macOS environment. Set `BOOKREFINE_TEST_KEYCHAIN=1` and `BOOKREFINE_AUDIT_SECURITY=1` to include the credential lifecycle test and uv security audit.

Run an opt-in benchmark with a private EPUB outside the repository:

```sh
bookrefine/.venv/bin/python -m tests.benchmark /path/to/book.epub --repeat 3 --operation metadata --operation layout
```

Use `--operation migrate` for EPUB 2. The benchmark reports individual wall-clock durations and their median, preserves the source, and deletes temporary candidates. Keep reports private. Compare identical books and operations in the same environment; the first trial may include native compilation.

Follow [WRITING.md](WRITING.md) and record changes in [CHANGELOG.md](CHANGELOG.md). For an authorized release, update the version declarations and changelog, run local acceptance against the release commit, and publish the verified ZIP with the matching changelog entry.

## License

[MIT](LICENSE)
