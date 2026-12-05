# EPUB metadata and covers

## Edit metadata

Verify the edition and requested fields with [WeChat Reading](weread.md), the copyright page, or a publisher or library catalog. Resolve discrepancies before editing. Preserve identifiers, contributor roles, refinements, rights, and attribution.

```sh
.venv/bin/python -m scripts.epub_workflow metadata source.epub candidate.epub \
  --title "Verified title" --reports metadata-reports
```

Supported fields are `title`, `creator`, `language`, `publisher`, `description`, and `date`. Use the [editing helpers](editing.md) for ambiguous, complex, or other metadata. The command updates the modification timestamp when editing and creates no candidate for an unchanged EPUB 3.

## Find and embed a cover

Use a verified user-supplied image or search the public web when the user requests a cover change. Search for the exact title, author, and ISBN or edition. Check the result against the EPUB copyright page and prefer a publisher, library, or bookseller listing that identifies the same edition. Use the original high-resolution front image and check its actual pixel dimensions. If the edition or front image remains uncertain, ask the user to choose before editing.

Use WeChat Reading for bibliographic records. Verify cover candidates through the web search and record the source URL and original dimensions with the delivered copy. Save the chosen image locally and pass it to the command.

```sh
.venv/bin/python -m scripts.epub_workflow replace-cover source.epub candidate.epub \
  --image selected.png --reports cover-reports
```

Use a single-frame JPEG or PNG. For replacement, match the existing cover media type. For `missing_cover`, the command adds the selected image and declares it as `cover-image` while preserving the reading order. For `unresolved_cover` or other cover structures, review the manifest and related XHTML before editing. The command validates image decoding and applies resource safety limits.

Both commands migrate EPUB 2 automatically and apply the [delivery checks](validation.md#candidate-files-and-delivery).
