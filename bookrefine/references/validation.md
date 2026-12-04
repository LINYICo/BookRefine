# Validation and delivery

## Candidate files and delivery

Use an unused output and report directory. Preserve the original and record its SHA-256. Stage edits in a private temporary directory beside the destination. Verify the authorized member changes, reading order, text, links, and both archive digests before publishing the candidate with a hard link. Reuse member digests only for byte-identical verified archives. Verify both archive identities across the entire comparison and carry the source identity through edit preparation and delivery. Never overwrite an existing destination.

For migration, compare the original with the EPUB 3 baseline, then compare that baseline with the edited candidate. Report changes and unsupported checks. Preserve raw validation reports. Within one migration and edit workflow, reuse verified diagnostics only for a byte-identical baseline. The next EPUBCheck run must report the same checker version. `source-reused.json` references the original raw report and records the baseline and raw report digests.

## EPUBCheck

Use the latest stable [EPUBCheck](https://www.w3.org/publishing/epubcheck/). Validate the source and candidate using the same version. Reject incomplete, oversized, or malformed reports and any new diagnostic occurrences.

Migration requires a clean candidate. Metadata and cover edits also require a clean candidate by default. If the source already has diagnostics, review the raw reports. Preserve valid markup when a validator defect is documented, such as [navigation ARIA labels](https://github.com/w3c/epubcheck/issues/1726).

After the user explicitly approves the remaining diagnostics, rerun the metadata or cover command with fresh report paths and `--allow-existing-diagnostics`. This permits only existing diagnostic occurrences and does not bypass integrity checks. Report the residual count and do not claim full conformance. The option does not apply to migration.

## Apple Books requirements

Apply the [Apple Books Asset Guide](https://help.apple.com/itc/booksassetguide/en.lproj/static.html) and [EPUB Accessibility](https://www.w3.org/TR/epub-a11y-11/). Apple Books documents support for EPUB 3.3. Review the following when relevant:

- [Navigation](https://help.apple.com/itc/booksassetguide/en.lproj/itc0f175a5b9.html): include a table of contents, preserve landmarks and valid targets.
- [Fonts](https://help.apple.com/itc/booksassetguide/en.lproj/itcb303b7bb5.html): leave main-text size unset or use `1em`; declare embedded fonts in the OPF and CSS.
- [Text directions](https://help.apple.com/itc/booksassetguide/en.lproj/itc7e9ec52f7.html): preserve reading progression and apply the appropriate writing mode to the HTML or body element.
- [Interior images](https://help.apple.com/itc/booksassetguide/en.lproj/itca71ad3c33.html): preserve proportions and respect the 5.6-million-pixel limit for non-cover images.
- [Accessibility](https://help.apple.com/itc/booksassetguide/en.lproj/itcc20886c20.html): preserve semantic structure, accessible names, meaningful alternative text, and navigation.

The user determines cover quality and presentation. The cover exemption precludes a claim of full Apple Books compliance.

## Layout checks

Use [WebKit for SwiftUI](https://developer.apple.com/documentation/webkit/webpage) as the primary checker:

```sh
.venv/bin/python -m scripts.epub_workflow layout candidate.epub
.venv/bin/python -m scripts.epub_workflow layout candidate.epub --member OPS/chapter.xhtml
```

The command uses a temporary EPUB 3 baseline for EPUB 2 previews. It uses WebPage with an undisplayed SwiftUI WebView host at 390 and 900 pixels. It requires the measured viewport to match the requested dimensions and reports incomplete checks otherwise. A custom local URL scheme, navigation policy, content rules, and content security policy restrict resource loads and publication scripts. Default selection includes navigation, representative reading-order pages, the largest eligible chapter, and declared SVG or MathML examples when available. Explicit selections and directly referenced local images receive priority during resource staging; unselected XHTML and selected fixed-layout XHTML are not staged. Cover-page overflow is exempt only for a verified image-only cover identified by navigation, guide, or the first spine XHTML. Malformed or oversized selected XHTML is reported as unavailable rather than rendered. Review overflow, missing images, incomplete checks, and the coverage report. A pass applies only to the requested measurements and supported checks. Fixed layouts, CSS background images, unsupported spine resources, and whole-book pagination require separate review.

Keep a separate nonpersistent WebPage and host for each measurement. Reusing page objects could retain publication state or pending work across measurements; consider reuse only after macOS benchmarks and isolation tests establish a benefit. The `oversize_images` field remains a derived compatibility field; use `image_issues` for new consumers.

Image I/O validates raster decoding. The cover safety limit is 40 million cumulative decoded pixels. Staging bounds each resource to 16 MiB and each pass to 256 MiB.

Use [Safari MCP](https://webkit.org/blog/18136/introducing-the-safari-mcp-server-for-web-developers/) only if Swift WebKit cannot meet the task or resolve the problem, and only after explicit user approval for each use. Preview sanitized, isolated local content with scripts and remote requests blocked.

Report document-based platform checks, EPUBCheck, integrity, and WebKit results separately. The user can optionally inspect visual rendering in Apple Books.

Both command-line tools write error objects with an `error` field to standard error. Invalid arguments exit with status 2, and workflow errors exit with status 1. Layout results that need review also exit with status 1 and write their result to standard output.

## Safety helpers

- `checked_epub()`: preflight the ZIP or ZIP64 central directory (32 MiB and 50,000 entries), then check paths, mimetype, compression, expanded sizes, and protection. Reject case and Unicode normalization conflicts. Expanded data is limited to 256 MiB per member and 2 GiB per archive.
- `read_xml_member()`, `parse_xml()`, and `single_package()`: read bounded XML, disable external resolution, and identify one declared OPF. Multi-rendition publications require manual review; automated fidelity checks reject them.
- `replace_members()`: stage exact replacements, additions, and removals; verify member digests and reject identical edits.
- `compare_epubs()`: compare member digests, reading order, normalized text, and links. Review skipped documents independently.
- `validate_edit()`: verify integrity, fidelity, and EPUBCheck before delivery.
- `run_epubcheck()`: bound runtime, JSON and log sizes; verify the report identity, structure, counts, and exit status.
