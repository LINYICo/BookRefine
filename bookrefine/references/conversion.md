# Format conversion

Identify the input format, size, encoding, and local references. For an EPUB input, apply the [container and protection checks](validation.md#safety-helpers). Require file and network isolation for untrusted inputs, with embedded scripts and remote resources blocked.

Use `ebook-convert` from the skill's environment. Review the options for the input and output formats. Write the output to a [private staging directory](validation.md#candidate-files-and-delivery).

```sh
/abs/path/to/bookrefine/.venv/bin/ebook-convert input.ext output.ext -h
/abs/path/to/bookrefine/.venv/bin/ebook-convert source.docx candidate.epub --epub-version 3
/abs/path/to/bookrefine/.venv/bin/ebook-convert source.epub candidate.txt
```

## Supported formats

BookRefine uses the [standalone ebook-convert package](https://github.com/NunoSempere/ebook-convert#supported-formats). Its supported plugins determine the available conversions. Common inputs include DOCX, HTML, Markdown, EPUB, FB2, MOBI, and TXT. Common outputs include EPUB, AZW3, DOCX, FB2, MOBI, RTF, and TXT.

PDF input requires Poppler tools on `PATH`. The standalone package does not provide PDF output or OCR. Confirm each format pair with the installed command before running a conversion.

## Convert to EPUB

Target the [W3C EPUB Recommendation](https://www.w3.org/TR/epub/latest/). Set `--title`, `--authors`, and `--language` when verified metadata is available. Check the saved OPF version and metadata. Restore verified language tags altered during conversion, and use `und` when the language is unknown.

Check the text, reading order, navigation, and images. For a new EPUB without an EPUB baseline, apply the [zero-diagnostic delivery rule](validation.md#epubcheck). Repair verified conversion defects and repeat the checks.

## Convert from EPUB

Convert directly to the requested format. Compare the output with the source using tools suited to the target format. Report any losses in layout, images, or footnote semantics.
