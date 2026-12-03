# EPUB metadata and covers

## Edit metadata

Verify the edition and requested fields with [WeChat Reading](weread.md), the copyright page, or a publisher or library catalog. Resolve discrepancies before editing. Preserve identifiers, contributor roles, refinements, rights, and attribution.

```sh
.venv/bin/python -m scripts.epub_workflow metadata source.epub candidate.epub \
  --title "Verified title" --reports metadata-reports
```

Supported fields are `title`, `creator`, `language`, `publisher`, `description`, and `date`. Use the [editing helpers](editing.md) for ambiguous, complex, or other metadata. The command updates the modification timestamp when editing and creates no candidate for an unchanged EPUB 3.

## Replace a cover

The user selects the replacement image and determines its appearance and resolution. Keep the embedded cover by default.

```sh
.venv/bin/python -m scripts.epub_workflow replace-cover source.epub candidate.epub \
  --image selected.png --reports cover-reports
```

Use a single-frame JPEG or PNG that matches the declared cover media type. The command validates decoding and applies resource safety limits. For different formats or cover structures, edit the related manifest and XHTML explicitly.

Both commands migrate EPUB 2 automatically and apply the [delivery checks](validation.md#candidate-files-and-delivery).
