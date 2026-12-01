# BookRefine

BookRefine is a macOS Agent Skill for inspecting, editing, converting, and validating EPUBs and for querying WeChat Reading.

## Features

- Inspect bibliographic metadata, update covers, and repair XHTML, navigation, or footnotes.
- Migrate EPUB 2 or convert other e-book formats to the current W3C EPUB Recommendation.
- Check container safety, content fidelity, reading order, and EPUBCheck diagnostics before delivering a separate candidate.
- Use the read-only WeChat Reading gateway to search books and view shelves, progress, highlights, and personal notes.

## Tech stack

| Category | Technology | Role |
| --- | --- | --- |
| Runtime | CPython, uv | Latest stable macOS runtime and dependency management |
| EPUB processing | lxml, Beautiful Soup, epublib, ebook-convert | XML and XHTML editing, EPUB structure, and format conversion |
| EPUB validation | W3C EPUB Recommendation, EPUBCheck, Java | Conformance checks |
| WeChat Reading | HTTPS gateway, keyring | Read-only queries and macOS Keychain access |
| Agent JSON analysis | jq | Filter gateway responses and EPUBCheck diagnostics |
| Development | unittest, Ruff, Shuck, GitHub Actions | Regression tests, linting, and release verification |

## Architecture

```mermaid
flowchart TB
    Client["Agent client"] --> Skill["BookRefine skill"]
    Skill --> EPUB["EPUB inspection, editing, and conversion"]
    Skill --> WeRead["WeChat Reading CLI"]
    EPUB --> Safety["epub_safe.py and EPUBCheck"]
    Safety --> Candidate["Verified candidate and diagnostic reports"]
    WeRead --> Credentials["Environment variable or macOS Keychain"]
    WeRead --> Gateway["Read-only WeChat Reading gateway"]
    Gateway --> Response["JSON results"]
```

## Project structure

```text
.
├── .github/                    # CI, release publishing, and dependency updates
├── bookrefine/                 # Installable skill
│   ├── SKILL.md                # Agent workflow and safety rules
│   ├── agents/                 # Agent display metadata
│   ├── pyproject.toml          # Python, dependencies, and Ruff settings
│   ├── references/             # Task-specific guides
│   └── scripts/                # EPUB safety helpers and WeChat Reading CLI
├── tests/                      # Check script and automated tests
│   └── Testfile/               # Local book fixtures
├── RELEASES.md                 # Published release history
├── shuck.toml                  # Shell lint settings
└── LICENSE                     # MIT license
```

## Requirements

BookRefine supports macOS and CPython `Latest`. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) `Latest` to manage the interpreter and dependencies. For EPUB conformance checks, install [EPUBCheck](https://github.com/w3c/epubcheck/releases/latest) and [Java](https://adoptium.net/) `Latest` and make both commands available on `PATH`. Use [jq](https://jqlang.org/manual/) `Latest` for Agent JSON queries and reuse your Homebrew installation when available.

## Installation

1. Download [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip).
2. Copy `bookrefine/` into your agent client's skills directory. For Codex, use `~/.agents/skills/`.
3. Run these commands from the installed skill directory:

   ```sh
   uv python install cpython --upgrade --no-bin
   uv sync --python "$(uv python find --no-project --managed-python cpython)" --upgrade
   epubcheck --version
   jq --version
   ```

## Usage

Reuse the prepared `.venv` for book tasks. Use its Python and conversion executables directly. Check for upstream releases and refresh tools during setup or maintenance.

- Ask `$bookrefine` to correct a title, replace a cover, or repair navigation while preserving the original EPUB.
- Ask `$bookrefine` to convert a document to EPUB and verify the result with EPUBCheck.
- Set up the [WeChat Reading gateway](bookrefine/references/weread.md) to query books and personal reading data.

## Documentation

Start with the [skill workflow](bookrefine/SKILL.md). Use the guides for [metadata](bookrefine/references/metadata.md), [editing and migration](bookrefine/references/editing.md), [conversion](bookrefine/references/conversion.md), and [validation and delivery](bookrefine/references/validation.md).

## Development

Install [Shuck](https://github.com/ewhauser/shuck/releases/latest) `Latest` alongside the runtime tools. Setup and CI resolve stable releases of compatible dependencies and Ruff. uv excludes prerelease dependencies. Run the same checks as CI from the repository root:

```sh
sh tests/check.sh
```

The script checks the current stable CPython version, runs lint and regression tests, and builds the archive from the same Git snapshot. To check staged changes, run `sh tests/check.sh "$(git write-tree)"`. Store real-book fixtures in `tests/Testfile/`.

Push a `Release vX.Y.Z` commit to `main` to publish the tested archive. The release workflow creates the version tag for that commit after CI passes. Keep the version in `bookrefine/pyproject.toml`, `bookrefine/SKILL.md`, and the public release entry aligned.

## License

[MIT](LICENSE)
