# EPUB editing and migration

Use lxml and the standard library to edit only authorized members. Read untrusted documents with the [safety helpers](validation.md#safety-helpers).

## Migrate EPUB 2

Migrate before editing under the [EPUB 3 Recommendation](https://www.w3.org/TR/epub/latest/). The metadata and cover commands migrate automatically. For other edits, prepare a verified baseline:

```sh
.venv/bin/python -m scripts.epub_workflow migrate source.epub baseline.epub --reports migration-reports
```

Migration builds EPUB 3 navigation from the NCX, updates the OPF and legacy XHTML, and preserves stylesheets. Stop if protection, unsupported structures, or validation failures prevent a safe migration.

## Edit content

Edit individual XML text nodes to preserve inline markup. Preserve publication identifiers, rights, attribution, metadata refinements, language, navigation, links, footnotes, and accessibility semantics. Update the EPUB 3 modification timestamp.

Review promotional content before removing it. For an authorized structural removal, build a separate candidate EPUB. `replace_members()` supports replacements and additions. Update the manifest, spine, navigation, and inbound links, and retain resources still referenced by the publication. Verify the exact removals, additions, and replacements with `compare_epubs()` before running delivery checks.

Follow the [delivery checks](validation.md#candidate-files-and-delivery) for every candidate.
