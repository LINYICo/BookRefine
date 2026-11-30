# BookRefine

BookRefine is a macOS Agent Skill for inspecting, editing, converting, and validating EPUBs. It also queries WeChat Reading books, shelves, progress, and notes through its read-only gateway.

## Install

Download [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip) and copy `bookrefine/` into your client’s skills directory, such as `~/.agents/skills/` for Codex.

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) `Latest`. Install [EPUBCheck](https://github.com/w3c/epubcheck/releases/latest) and [Java](https://adoptium.net/) `Latest` for conformance validation and make both commands available on `PATH`. From the installed skill directory, run:

```sh
uv python install cpython --upgrade --no-bin
uv sync --managed-python --python "$(uv python find --no-project --managed-python cpython)" --upgrade
epubcheck --version
```

[CPython](https://www.python.org/downloads/macos/) and runtime dependencies use compatible stable releases of `epublib`, `beautifulsoup4`, `lxml`, `ebook-convert`, and `keyring` (`Latest`). EPUB output targets the [W3C EPUB Recommendation](https://www.w3.org/TR/epub/latest/) `Latest`.

## Use

- Ask `$bookrefine` to fix a title, replace a cover, repair navigation, or migrate a legacy EPUB while preserving the original.
- Ask `$bookrefine` to convert a document into EPUB and verify the result with EPUBCheck.
- Configure the [WeChat Reading gateway](bookrefine/references/weread.md) to search books or view personal reading data.

## Development

On macOS, install `Latest` [Shuck](https://github.com/ewhauser/shuck/releases/latest) and the runtime tools above. Run the same checks as CI from the repository root:

```sh
sh tests/check.sh
```

The script checks, tests, and packages a clean Git snapshot of `HEAD`. To check staged changes, run `sh tests/check.sh "$(git write-tree)"`. The resulting ZIP, SHA-256, and tool versions identify the exact tested snapshot. Keep local book fixtures in `tests/Testfile/`.

The check upgrades uv-managed CPython and compares it with the current stable release on python.org. It refreshes the dependencies and runs Ruff from the tested environment using its Python target. When the stable Python series changes, update `requires-python` in `bookrefine/pyproject.toml`. Weekly CI exercises upstream releases, and Dependabot tracks pinned GitHub Actions. A matching `Release vX.Y.Z` commit on `main` or tag triggers publication after checks pass. Update the version in `bookrefine/pyproject.toml`, `bookrefine/SKILL.md`, and [RELEASES.md](RELEASES.md).

[MIT License](LICENSE)
