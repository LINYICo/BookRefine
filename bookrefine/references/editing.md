# EPUB editing and migration

Use `lxml` for targeted XML, OPF, and NCX edits. Use Beautiful Soup with the `lxml` XML parser for XHTML queries, and edit individual text nodes to preserve inline markup. Use `epublib` for EPUB 3 structural work that requires rebuilding the manifest or navigation.

## Targeted edits

- Inspect the container and protection entries. Compare the requested values, markup, or assets with the source before reserializing anything. If a routine edit already matches, stop before migration, verification, or packaging. Update the [EPUB 3 modification timestamp](metadata.md#verify-metadata) only after an actual change.
- Change only authorized members and the EPUB 3 modification timestamp. Preserve identifiers, rights, reading order, language attributes, links, footnotes, and untouched assets.
- When removing a page, update the manifest, spine, navigation, and links that point to it. Keep image and font resources that retained content still references.
- Use [candidate verification](validation.md) before delivery.

## Conformance repairs

- Run EPUBCheck on the source for repair, optimization, or migration. Use the report locations and the applicable specification to distinguish book defects from validator defects. If the inspection yields no safe or authorized change, keep the source and report the baseline results without building a candidate.
- Resolve a dangling OPF `refines` target to the verified existing metadata ID for the same entity, or restore the missing metadata from a verified source. Preserve the current edition’s own metadata.
- Preserve valid `aria-label` and `aria-labelledby` on EPUB `nav` elements, including heading references. See [ARIA in HTML](https://www.w3.org/TR/html-aria/#el-nav), [EPUBCheck #1726](https://github.com/w3c/epubcheck/issues/1726), and its duplicate [#1729](https://github.com/w3c/epubcheck/issues/1729). Retain the diagnostic and report the upstream defect. A required temporary workaround needs explicit user approval and evidence that accessible names, roles, content, and navigation still work. Keep the original and the unmodified diagnostic report.

## Migrate EPUB 2

For substantive EPUB 2 edits, migrate first unless the user requests EPUB 2 output. Verify the migration baseline against the [EPUB Recommendation](https://www.w3.org/TR/epub/latest/) `Latest` before applying the edit.

- **Package**. Write OPF `version="3.0"` and the UTC `dcterms:modified` timestamp. Preserve edition identifiers, accessibility and fixed-layout metadata, and reading direction. Convert obsolete metadata attributes to refinements and declare the navigation and cover-image manifest properties.
- **Navigation**. Build an XHTML navigation document that preserves the NCX hierarchy and fragment targets. Keep valid NCX when useful for compatibility. Repair broken links and conflicting `playOrder` values based on chapter semantics and keep any retained NCX in sync.
- **Content**. Upgrade legacy XHTML where needed and preserve text, languages, stylesheet and asset references, footnotes, MathML, SVG, and media overlays. Stop and report a blocker if migration would lose content or protected assets.

Compare the source, migrated baseline, and edited candidate using the [three-stage checks](validation.md#three-stage-verification).
