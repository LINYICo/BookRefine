# BookRefine

BookRefine is a macOS agent skill for editing and validating EPUBs and querying WeChat Reading.

## Features

- Inspect metadata, replace covers, and repair XHTML, navigation, or footnotes.
- Migrate EPUB 2 or convert other e-book formats to the W3C EPUB Recommendation.
- Compare edits against the source, then verify the candidate for delivery.
- Search books and query shelves, reading progress, highlights, and notes through the read-only WeChat Reading gateway.

## Tech stack

| Category | Technology | Details |
| --- | --- | --- |
| Runtime | CPython, uv | Managed Python on macOS |
| EPUB editing | lxml, Beautiful Soup, epublib | Targeted markup edits and package reconstruction |
| Conversion and validation | ebook-convert, EPUBCheck | Format conversion and EPUB diagnostics |
| WeChat Reading | WeChat Reading gateway | Read-only HTTPS queries with macOS Keychain support |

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
├── .github/           # Checks and release publishing
├── bookrefine/        # Installable skill
│   ├── SKILL.md       # Agent workflow and safety rules
│   ├── agents/        # Agent interface metadata
│   ├── pyproject.toml # Runtime dependencies and tooling
│   ├── references/    # Task guides
│   └── scripts/       # EPUB helpers and WeChat Reading CLI
├── tests/             # Automated checks and local fixture directory
├── RELEASES.md        # Public release history
└── LICENSE            # MIT license
```

## Requirements

BookRefine supports macOS. Use the latest stable toolchain and dependencies (`Latest`), including [uv](https://docs.astral.sh/uv/) to manage CPython. Install [EPUBCheck](https://github.com/w3c/epubcheck/releases/latest) and [Java](https://adoptium.net/) for conformance checks, and [jq](https://jqlang.org/manual/) to inspect JSON reports. WeChat Reading queries require an API key.

## Installation

1. Download and extract [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip).
2. Copy the extracted `bookrefine/` directory into your agent client's skill directory. For Codex, use `~/.agents/skills/`.
3. From the installed directory, follow the [runtime setup](bookrefine/SKILL.md#runtime).

## Usage

Ask `$bookrefine` to replace a cover, repair navigation, convert a document, or explain EPUBCheck results. Use the [skill workflow](bookrefine/SKILL.md) for task-specific guidance and the [WeChat Reading setup](bookrefine/references/weread.md) for credential and query instructions.

## Development

Install [Shuck](https://github.com/ewhauser/shuck/releases/latest) alongside the runtime tools and run the checks from the repository root.

```sh
sh tests/check.sh
```

The check script tests and packages one Git snapshot. To use staged changes, run `sh tests/check.sh "$(git write-tree)"`. Keep real-book samples under `tests/Testfile/`.

For an authorized release, align the versions in `bookrefine/pyproject.toml`, `bookrefine/SKILL.md`, and [RELEASES.md](RELEASES.md). Push a `Release vX.Y.Z` commit to `main` to publish the tested ZIP after CI passes.

## License

[MIT](LICENSE)
