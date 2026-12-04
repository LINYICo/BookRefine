# EPUB editing and migration

Use lxml and the standard library to edit only authorized members. Read untrusted documents with the [safety helpers](validation.md#safety-helpers).

## Migrate EPUB 2

Migrate before editing under the [EPUB 3 Recommendation](https://www.w3.org/TR/epub/latest/). The metadata and cover commands migrate automatically. For other edits, prepare a verified baseline:

```sh
.venv/bin/python -m scripts.epub_workflow migrate source.epub baseline.epub --reports migration-reports
```

Migration builds EPUB 3 navigation from the NCX, updates the OPF and legacy XHTML one document at a time, and preserves stylesheets. Retain up to 16 MiB of changed XHTML in memory; stage the rest privately beside the destination and stream it into the verified candidate. Each XHTML document is limited to 16 MiB, with a 256 MiB cumulative input and output limit. Navigation fragments must resolve uniquely. Stop if protection, unsupported structures, or validation failures prevent a safe migration.

## Edit content

Edit individual XML text nodes to preserve inline markup. Preserve publication identifiers, rights, attribution, metadata refinements, language, navigation, links, footnotes, and accessibility semantics. Update the EPUB 3 modification timestamp.

Review promotional content before removing it. Update the manifest, spine, navigation, and inbound links, and retain resources still referenced by the publication.

Use `validate_edit()` with the verified EPUB 3 baseline digest, exact replacement and addition bytes, and explicit `removals`. It stages a separate candidate, compares member digests, checks fidelity and EPUBCheck, and publishes without overwriting. Keep `preserve_spine`, `preserve_text`, and `preserve_links` enabled unless the user authorizes changes to the corresponding property. Review every relaxed check and the authorized changes before delivery. The result records which fidelity checks ran. Package structure is checked even when a fidelity check is relaxed; migration, metadata, and cover changes require all fidelity checks. Use `replace_members()` only to create intermediate candidates, not for final delivery.

Follow the [delivery checks](validation.md#candidate-files-and-delivery) for every candidate.
