# EPUB editing and migration

Use `lxml` for targeted XML, OPF, and NCX edits. Use Beautiful Soup with the `lxml` XML parser for XHTML queries, and edit individual text nodes to preserve inline markup. Use `epublib` for EPUB 3 structural work that requires rebuilding the manifest or navigation.

## Targeted edits

- Inspect the EPUB container and protection entries before making changes. Compare the requested text, markup, or asset with the source first.
- Change only authorized members and the EPUB 3 modification timestamp. Preserve identifiers, rights, reading order, language attributes, links, footnotes, and untouched assets.
- When removing a page, update the manifest, spine, navigation, and links that point to it. Keep image and font resources that retained content still references.
- Use [candidate verification](validation.md) before delivery.

## Conformance repairs

- Run EPUBCheck on the source for repair, optimization, or migration. Use each diagnostic’s file and locations to find the cause. Keep valid content and report any issue whose repair would require guessing or losing content.
- Resolve a dangling OPF `refines` target to the verified existing metadata ID for the same entity, or restore the missing metadata from a verified source. Preserve the current edition’s own metadata.
- [EPUBCheck can reject valid ARIA labels on navigation documents](https://github.com/w3c/epubcheck/issues/1729). Where this occurs, preserve the visible heading, roles, IDs, and links. Use a `title` with the same label if it preserves the navigation name and clears the diagnostic.

## Migrate EPUB 2

Create a migration baseline before applying the requested edit. Use the [EPUB Recommendation](https://www.w3.org/TR/epub/latest/) `Latest` and check these areas:

- **Package**. Write OPF `version="3.0"` and the UTC `dcterms:modified` timestamp. Preserve edition identifiers, accessibility and fixed-layout metadata, and reading direction. Convert obsolete metadata attributes to refinements and declare the navigation and cover-image manifest properties.
- **Navigation**. Build an XHTML navigation document that preserves the NCX hierarchy and fragment targets. Keep valid NCX when useful for compatibility. Repair broken links and conflicting `playOrder` values based on chapter semantics and keep any retained NCX in sync.
- **Content**. Upgrade legacy XHTML where needed and preserve text, languages, stylesheet and asset references, footnotes, MathML, SVG, and media overlays. Stop and report a blocker if migration would lose content or protected assets.

Compare the source, migrated baseline, and edited candidate using the [three-stage checks](validation.md#three-stage-verification).
