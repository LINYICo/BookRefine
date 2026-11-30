# BookRefine

BookRefine is a macOS Agent Skill for inspecting, editing, converting, and validating EPUBs. It also queries WeChat Reading books, shelves, progress, and notes through its read-only gateway.

## Install

Download [BookRefine.zip](https://github.com/LINYICo/BookRefine/releases/latest/download/BookRefine.zip) and copy `bookrefine/` into your client’s skills directory, such as `~/.agents/skills/` for Codex.

Use [Python](https://www.python.org/downloads/macos/) and [uv](https://docs.astral.sh/uv/getting-started/installation/) `Latest`. Install [EPUBCheck](https://github.com/w3c/epubcheck/releases/latest) and [Java](https://adoptium.net/) `Latest` for conformance validation. From the installed skill directory, run:

```sh
uv sync --upgrade
epubcheck --version
```

Runtime dependencies use compatible stable releases of `epublib`, `beautifulsoup4`, `lxml`, `ebook-convert`, and `keyring` (`Latest`). EPUB output targets the [W3C EPUB Recommendation](https://www.w3.org/TR/epub/latest/) `Latest`.

## Use

- Ask `$bookrefine` to fix a title, replace a cover, repair navigation, or migrate a legacy EPUB while preserving the original.
- Ask `$bookrefine` to convert a document into EPUB and verify the result with EPUBCheck.
- Configure the [WeChat Reading gateway](bookrefine/references/weread.md) to search books or view personal reading data.

## Development

On macOS, install `Latest` [Shuck](https://github.com/ewhauser/shuck/releases/latest) and the runtime tools above. Run the same checks as CI from the repository root:

```sh
sh tests/check.sh
```

The script refreshes dependencies and Ruff, runs lint and formatting checks, and tests a standalone ZIP built from `HEAD`. To test an archive of staged changes, run `sh tests/check.sh "$(git write-tree)"`. Keep local book fixtures in `tests/Testfile/`.

CI checks upstream stable releases weekly. Dependabot tracks pinned GitHub Actions. When the stable Python series changes, update `requires-python` and Ruff’s target together before releasing. A matching `Release vX.Y.Z` commit on `main` or tag triggers publication after checks pass. Update the version in `bookrefine/pyproject.toml`, `bookrefine/SKILL.md`, and [RELEASES.md](RELEASES.md).

[MIT License](LICENSE)
