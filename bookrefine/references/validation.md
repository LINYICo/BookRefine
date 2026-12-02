# Validation and delivery

## Candidate files and delivery

1. Choose an unused destination. Record the source SHA-256 and create a private `TemporaryDirectory` beside the destination for the candidate and reports.
2. Verify the authorized changes, source digest, and applicable EPUBCheck results. Deliver the verified regular file with `os.link(candidate, destination)`. Stop if the destination exists, including a dangling symlink, or the filesystem lacks hard-link support.
3. Save requested reports before the staging directory is removed.

## EPUBCheck

Use the latest stable EPUBCheck. Skip validation for inspection or an unchanged edit unless requested. For a changed EPUB, check the source and candidate with the same validator version and fresh report paths. Reuse a source report only if the source bytes and validator version match.

Use `assert_no_new_diagnostics(before, after)` to reject new fatal errors, errors, warnings, or additional occurrences. Identify unresolved publication errors and confirmed validator defects in the report. Obtain approval for residual findings before delivering a targeted edit.

Require a complete run with zero fatal errors, errors, and warnings to claim conformance or deliver a new EPUB without an EPUB baseline. Withhold the candidate if this rule fails. A missing, malformed, or oversized report is incomplete.

Keep the raw JSON. Extract diagnostic IDs, severities, messages, and locations with jq.

```sh
jq -c '.messages[] | select(.severity | IN("FATAL", "ERROR", "WARNING")) | {ID, severity, message, locations}' report.json
```

## Three-stage verification

For migration, compare the source with the migrated baseline for text, reading order, metadata, assets, and navigation. Compare the baseline with the candidate for the exact authorized changes, including the OPF timestamp. For a direct edit, compare the source with the candidate.

## Apple Books

Run the WebKit layout check on macOS with the Swift toolchain. By default it samples the cover page when identifiable, navigation, and first, middle, and last linear XHTML spine documents. Use `--member` for a targeted check. Review horizontal overflow, cover height, failed image loads, invalid raster files, and unavailable members in the JSON output. The checker renders at 390 and 900 pixels wide, allows intentional scrolling inside on-page containers, disables publication scripts, and serves only staged local manifest resources. It marks fixed-layout samples as incomplete.

```sh
.venv/bin/python -m scripts.epub_workflow layout candidate.epub
.venv/bin/python -m scripts.epub_workflow layout candidate.epub --member OEBPS/chapter.xhtml
```

Raster checks decode JPEG, PNG, GIF, and WebP with Image I/O. The checks cap native input at 16 MiB per resource and 256 MiB per staging pass. They cap raster frames at 60 per file, 5.6 million pixels per frame, and 22.4 million cumulative pixels per file. Embedded covers and interior images have a 5.6-million-pixel limit. Follow the separate storefront cover requirements when applicable. Keep images within the viewport and preserve their proportions. In Apple Books, sample the cover, navigation, links, and footnotes when local preview is available. Use VoiceOver when accessibility verification is in scope. Report WebKit, Apple Books, and EPUBCheck results separately. [Apple Books Asset Guide](https://help.apple.com/itc/booksassetguide/en.lproj/static.html)

## Safety helpers

- Use `checked_epub()` to check container paths, mimetype, compression, size, and protection before opening publication content.
- Use `read_xml_member()` for bounded reads, `parse_xml()` for strict XML parsing with external resolution disabled, and `single_package()` for a single declared OPF.
- Use `replace_members()` to write changed bytes and verify source and candidate digests. It rejects protected books, existing destinations, and empty or byte-identical replacements.
- Use `compare_epubs()` for member digests and optional reading order, normalized XHTML text, and link and target checks. Review skipped documents, styles, and rendering independently.
- Use `validate_edit()` for staged migration and cover replacement with source integrity, fidelity, and EPUBCheck before delivery.
- Use `run_epubcheck()` for a bounded validation run. It caps the report and log at 16 MiB each, cleans up the validator process group, retains the bounded log after failure, and writes JSON only after checking report identity, structure, counts, and exit status.
