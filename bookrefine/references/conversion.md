# Format conversion

Run `ebook-convert` from the skill environment in a [private staging directory](validation.md#candidate-files-and-delivery). Check input type, size, encoding, and local references. Inspect format-specific options before converting. Prevent embedded script execution and external resource loading. Restrict network and file access for untrusted files and stop if the client cannot provide isolation.

```sh
/abs/path/to/bookrefine/.venv/bin/ebook-convert input.ext output.ext -h
/abs/path/to/bookrefine/.venv/bin/ebook-convert /path/source.docx candidate.epub --epub-version 3
/abs/path/to/bookrefine/.venv/bin/ebook-convert /path/source.epub candidate.txt
```

- For EPUB inputs, check the container and protection entries before conversion. Convert directly to the requested format.
- For EPUB outputs, target the W3C EPUB Recommendation `Latest`. For text or HTML sources, pass verified `--title`, `--authors`, and `--language` values when known. Check that the saved title matches the edition and that `dc:language` preserves the verified language tag. Use `und` when the language is unknown.
- Verify the output’s reading order, body text, navigation, images, and metadata where supported. For EPUB, inspect the OPF version and apply the [EPUBCheck delivery rules](validation.md#epubcheck). Repair confirmed issues surgically and rerun validation.
- For other outputs, inspect content and structure using tools for that format. Report format losses such as styling, images, or footnote semantics when exporting plain text.
