# EPUB metadata and covers

## Verify metadata

Use [WeChat Reading](weread.md) or a publisher or library catalog to verify the edition and requested fields. Resolve discrepancies before editing. Preserve identifiers, contributors, refinements, rights, and attribution. Keep dates for different editions in their original contexts.

## Edit metadata

Use an unused output and report directory. The command accepts verified values for `title`, `creator`, `language`, `publisher`, `description`, and `date`. Review ambiguous or complex entries individually.

```sh
.venv/bin/python -m scripts.epub_workflow metadata source.epub candidate.epub \
  --title "Verified title" --reports metadata-reports
```

The command migrates EPUB 2 before editing, updates the EPUB 3 modification timestamp, and validates the result. For an unchanged EPUB 3 edit, it keeps the original without creating a candidate.

For other metadata fields, use the bounded XML helpers and preserve unrelated content. Use the [delivery checks](validation.md#candidate-files-and-delivery).

## Replace a cover

Keep the existing cover unless the user requests replacement and selects an image. The user determines its resolution, appearance, and source. BookRefine does not impose platform cover specifications.

```sh
.venv/bin/python -m scripts.epub_workflow replace-cover source.epub candidate.epub \
  --image selected.png --reports cover-reports
```

The command verifies that the selected JPEG or PNG decodes as a single image, applies resource safety limits, and replaces the declared cover when the media type matches. For other formats or a different cover structure, confirm the intended member and edit the related manifest and XHTML explicitly. Preserve other resources and validate the result.
