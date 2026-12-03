# EPUB editing and migration

Use lxml and the standard library to edit the smallest authorized set of EPUB members. Read untrusted XML with the bounded, strict helpers in [validation](validation.md#safety-helpers). Never execute embedded scripts or resolve external resources.

## Migrate EPUB 2

Before editing an EPUB 2 publication, migrate it to EPUB 3 using the current [W3C EPUB Recommendation](https://www.w3.org/TR/epub/). The metadata and cover commands perform this step automatically. For other edits, prepare the verified baseline first.

```sh
.venv/bin/python -m scripts.epub_workflow migrate source.epub baseline.epub --reports migration-reports
```

The migration builds EPUB 3 navigation from the NCX, preserves stylesheets, and updates the package and legacy XHTML. Verify the baseline before editing it. Stop when unsupported structures, protection, or validation failures prevent a safe migration.

## Targeted edits

Edit individual XML text nodes to preserve inline markup. Preserve identifiers, rights, attribution, language, navigation, links, footnotes, and accessibility semantics. Update the EPUB 3 modification timestamp when changing the publication.

Review promotional content in context. Remove only confirmed material within the requested scope. Update the manifest, spine, navigation, and inbound links as necessary, and keep resources still referenced by the publication.

Resolve EPUBCheck diagnostics using their locations and the applicable standard. Preserve valid navigation labels and accessible names. Apply the [delivery checks](validation.md#candidate-files-and-delivery).
