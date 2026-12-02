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

Open only files safe to preview. Check the cover, layout, navigation, links, and footnotes. Embedded covers and interior images have a 5.6-million-pixel limit. Follow the separate storefront cover requirements when applicable. Use VoiceOver to sample reading and navigation when accessibility verification is in scope. Report rendering and assistive-technology results independently of EPUBCheck. [Apple Books Asset Guide](https://help.apple.com/itc/booksassetguide/en.lproj/static.html)

## Safety helpers

- Use `check_zip()` to check paths, mimetype, compression, and size bounds. Use `protection_entries()` to detect encryption, rights, and signatures.
- Use `read_xml_member()` for bounded reads, `parse_xml()` for strict parsing with external resolution disabled, and `package_paths()` for declared OPF paths.
- Use `replace_members()` to write changed bytes and verify source and candidate digests. It rejects protected books, existing destinations, and empty or byte-identical replacements.
- Use `compare_epubs()` for member digests and optional reading order and normalized XHTML text checks. Review skipped documents, markup, styles, and rendering independently.
- Use `image_dimensions()` to probe PNG, JPEG, and GIF headers.
- Use `run_epubcheck()` for a bounded validation run. It caps the report and log at 16 MiB each, cleans up the validator process group, retains the bounded log after failure, and writes JSON only after checking report identity, structure, counts, and exit status.
