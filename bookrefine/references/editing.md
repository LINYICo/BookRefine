# EPUB editing and migration

Use lxml for targeted XML edits, Beautiful Soup with the lxml XML parser for XHTML queries, and epublib for structural changes. Edit individual text nodes to preserve inline markup.

## Parser safety

Check the archive and use `read_xml_member()` and `parse_xml()` for untrusted XML. These helpers bound reads and use a strict parser with external resolution disabled. Stop an edit that depends on an unresolved entity.

Use Beautiful Soup only after strict validation. Its lxml XML builder enables recovery. epublib uses that builder internally and exposes no parser options on `EPUB()`. For an untrusted publication, use epublib only on a checked copy with file and network access restricted. Stop if those safeguards are unavailable. [lxml parser options](https://lxml.de/parsing.html#parser-options) · [epublib source](https://gitlab.com/joaoseckler/epublib)

## Targeted edits

- Change only the authorized members and the [EPUB 3 modification timestamp](metadata.md#verify-metadata). Preserve identifiers, rights, language attributes, reading order, links, and notes.
- When removing a page, update the manifest, spine, navigation, and inbound links. Retain assets referenced by the remaining content.
- Apply the [delivery checks](validation.md#candidate-files-and-delivery) to the staged edit.

## Conformance repairs

Validate the source before repair, optimization, or migration. Use the diagnostic locations and the applicable specification to identify the defect. Preserve the source and report the finding when a safe repair is unavailable.

Repair a dangling OPF `refines` reference by choosing the verified target for the same entity or restoring verified missing metadata. Preserve edition attribution and publication details.

Keep valid navigation labels such as `aria-label` and `aria-labelledby`. Report confirmed validator defects alongside the raw diagnostics. Get explicit approval for a temporary workaround and verify that accessible names, roles, content, and navigation remain usable. [ARIA in HTML](https://www.w3.org/TR/html-aria/#el-nav) · [EPUBCheck navigation finding](https://github.com/w3c/epubcheck/issues/1726)

## Migrate EPUB 2

For a substantive EPUB 2 edit, migrate to the current [W3C EPUB Recommendation](https://www.w3.org/TR/epub/latest/) unless the user requests EPUB 2 output. Verify a migration baseline before making the requested edit.

- Set the OPF version to `3.0`, write one UTC modification timestamp, and declare navigation and cover resources. Preserve identifiers, reading direction, and accessibility and fixed-layout metadata. Convert legacy metadata attributes to refinements.
- Preserve the NCX hierarchy and fragment targets in the XHTML navigation document. Retain a useful, valid NCX and keep it synchronized. Repair links and `playOrder` values based on the chapter structure.
- Update legacy XHTML while preserving text, language, styles, assets, footnotes, MathML, SVG, and media overlays. Stop if migration would lose content or alter protected assets.

Compare the source, baseline, and candidate using [three-stage verification](validation.md#three-stage-verification).
