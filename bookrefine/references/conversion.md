# Format conversion

Use `ebook-convert` from the prepared skill environment. Inspect input type, size, encoding, and local references. Check the container and protection entries for EPUB inputs. Isolate untrusted conversions with restricted file and network access. Stop if isolation is unavailable, and block embedded scripts and remote resources.

Stage the output in a [private directory](validation.md#candidate-files-and-delivery). Check format-specific options before converting.

```sh
/abs/path/to/bookrefine/.venv/bin/ebook-convert input.ext output.ext -h
/abs/path/to/bookrefine/.venv/bin/ebook-convert source.docx candidate.epub --epub-version 3
/abs/path/to/bookrefine/.venv/bin/ebook-convert source.epub candidate.txt
```

## Convert to EPUB

Use EPUB 3 and target the formal [W3C EPUB Recommendation](https://www.w3.org/TR/epub/latest/). Supply verified `--title`, `--authors`, and `--language` when needed. Check that the saved OPF version, title, and language match the intended output. Restore verified language tags if the converter shortens them or writes a process locale. Use `und` when the language is unknown.

Verify reading order, body text, navigation, images, and metadata. Apply the [zero-diagnostic delivery rule](validation.md#epubcheck) when the source is another format. Repair confirmed issues surgically and rerun verification.

## Convert to another format

Convert directly to the target, then verify its content and structure with format-appropriate tools. Report any losses in styling, images, or footnote semantics.
