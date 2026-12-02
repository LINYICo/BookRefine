# EPUB editing and migration

Use lxml for targeted XML edits, Beautiful Soup with the lxml XML parser for XHTML queries, and epublib for structural changes. Edit individual text nodes to preserve inline markup.

## Parser safety

Check the archive and use `read_xml_member()` and `parse_xml()` for untrusted XML. These helpers bound reads and use a strict parser with external resolution disabled. Stop an edit that depends on an unresolved entity.

Use Beautiful Soup only after strict validation. Its lxml XML builder enables recovery. epublib uses that builder internally and exposes no parser options on `EPUB()`. For an untrusted publication, use epublib only on a checked copy with file and network access restricted. Stop if those safeguards are unavailable. [lxml parser options](https://lxml.de/parsing.html#parser-options) · [epublib source](https://gitlab.com/joaoseckler/epublib)

## Targeted edits

- Change only the authorized members and the [EPUB 3 modification timestamp](metadata.md#verify-metadata). Preserve identifiers, rights, language attributes, reading order, links, and notes.
- Review the evidence before removing a page. Update the manifest, spine, navigation, and inbound links. Retain assets referenced by the remaining content.
- Apply the [delivery checks](validation.md#candidate-files-and-delivery) to the staged edit.

## Conformance repairs

Validate the source before repair, optimization, or migration. Use the diagnostic locations and the applicable specification to identify the defect. Preserve the source and report the finding when a safe repair is unavailable.

Repair a dangling OPF `refines` reference by choosing the verified target for the same entity or restoring verified missing metadata. Preserve edition attribution and publication details.

Keep valid navigation labels such as `aria-label` and `aria-labelledby`. Report confirmed validator defects alongside the raw diagnostics. Get explicit approval for a temporary workaround and verify that accessible names, roles, content, and navigation remain usable. [ARIA in HTML](https://www.w3.org/TR/html-aria/#el-nav) · [EPUBCheck navigation finding](https://github.com/w3c/epubcheck/issues/1726)

## Migrate EPUB 2

For a substantive EPUB 2 edit, migrate to the current [W3C EPUB Recommendation](https://www.w3.org/TR/epub/latest/) unless the user requests EPUB 2 output. Verify a migration baseline before making the requested edit.

Run from the installed skill directory. Use an unused output file and report directory.

```sh
.venv/bin/python -m scripts.epub_workflow migrate source.epub baseline.epub --reports migration-reports
```

The command creates EPUB 3 navigation from the NCX, checks targets, repairs legacy XHTML, and converts OPF metadata. It delivers the baseline after EPUBCheck and comparison of the spine, reading text, links, and member changes. The migration preserves stylesheets. Review reported stylesheet defects or unsupported structures and repair them separately before you retry migration. Apply requested changes to the verified baseline.

Compare the source, baseline, and candidate using [three-stage verification](validation.md#three-stage-verification).

## Review advertising

```sh
.venv/bin/python -m scripts.epub_workflow ads candidate.epub
.venv/bin/python -m scripts.epub_workflow ads candidate.epub --qr
```

Review each candidate in context. The report identifies the member, spine position, promotional text, and known distributor domains. Optional Vision review decodes referenced JPEG, PNG, GIF, and WebP files with Image I/O. It reports QR counts and HTTP or HTTPS hosts without opening them. Review unsupported, corrupt, or over-limit images listed as unscanned. A code, link, or phrase alone can occur in legitimate text or illustrations. Remove only confirmed promotions in the requested scope and preserve copyright and attribution.
