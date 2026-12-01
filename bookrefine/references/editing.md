# EPUB editing and migration

Use lxml for targeted XML edits, Beautiful Soup with the lxml XML parser for XHTML queries, and epublib when rebuilding the manifest or navigation. Edit individual XHTML text nodes to preserve inline markup.

## Targeted edits

- Inspect the container and protection entries. Compare requested values, markup, or assets with the source before serializing. Stop unchanged routine edits before migration, validation, or packaging.
- Modify only authorized members and the [EPUB 3 modification timestamp](metadata.md#verify-metadata). Preserve identifiers, rights, language attributes, reading order, links, notes, and unrelated assets.
- If a requested edit removes a page, update the manifest, spine, navigation, and inbound links. Keep images and fonts that retained content references.
- Use the [candidate verification rules](validation.md) before delivery.

## Conformance repairs

Run a baseline check before repair, optimization, or migration. Use diagnostic locations and the applicable specification to distinguish publication defects from validator defects. If no safe or authorized change is available, retain the source and report the findings.

Repair dangling OPF `refines` references by choosing the verified target for the same entity or restoring verified missing metadata. Preserve the current edition's attribution and publication details.

Keep valid `aria-label` and `aria-labelledby` attributes on EPUB navigation. Retain the raw report and explain confirmed validator defects. A temporary workaround requires explicit user approval and evidence that names, roles, content, and navigation remain usable. Preserve the original. [ARIA in HTML](https://www.w3.org/TR/html-aria/#el-nav) · [EPUBCheck #1726](https://github.com/w3c/epubcheck/issues/1726) · [Duplicate #1729](https://github.com/w3c/epubcheck/issues/1729)

## Migrate EPUB 2

Migrate substantive EPUB 2 edits to the latest formal W3C EPUB Recommendation unless the user requests EPUB 2 output. Prepare and verify a migration baseline before applying the requested edit. [W3C EPUB Recommendation](https://www.w3.org/TR/epub/latest/)

- **Package**. EPUB 3 packages declare OPF `version="3.0"`, including under EPUB 3.3. Write one UTC modification timestamp. Preserve identifiers, reading direction, and accessibility and fixed-layout metadata. Convert obsolete metadata attributes to refinements and declare navigation and cover resources.
- **Navigation**. Preserve NCX hierarchy and fragment targets in the XHTML navigation document. Retain valid NCX when useful and keep it synchronized. Repair invalid links and `playOrder` values based on chapter semantics.
- **Content**. Update legacy XHTML where needed. Preserve text, language, styles, assets, footnotes, MathML, SVG, and media overlays. Stop if migration would lose content or touch protected assets.

Follow the [three-stage verification](validation.md#three-stage-verification) for the original, migrated baseline, and edited candidate.
