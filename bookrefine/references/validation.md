# Validation and delivery

## Candidate files and delivery

1. Choose an unused destination. Record the source SHA-256 and stage the candidate and reports in a private `TemporaryDirectory` under the destination's parent.
2. Check the expected changes, source digest, and applicable EPUBCheck results. Publish the verified regular file with `os.link(candidate, destination)`. Report a blocker if the destination exists, including a dangling symlink, or if the filesystem lacks hard-link support.
3. Preserve requested reports and let the staging directory remove temporary files.

## EPUBCheck

- Use the latest stable EPUBCheck. Skip checks for routine inspection and no-op edits unless requested. For a changed EPUB, validate the source and candidate with the same EPUBCheck version and fresh report paths. Reuse an existing source report only when the source bytes and validator version match.
- Use `assert_no_new_diagnostics(before, after)` to reject new fatal errors, errors, warnings, and extra occurrences. Explain confirmed validator defects separately from unresolved publication errors. Obtain acceptance for residual findings in targeted delivery.
- Require a complete run with **zero fatal errors, zero errors, and zero warnings** for full conformance claims or delivery of a new EPUB without an EPUB baseline. If the run fails or is incomplete, report the findings and withhold the candidate.
- Keep the raw report. A missing, malformed, or oversized report is incomplete. Use jq to retain the diagnostic ID, severity, message, and all locations.

```sh
jq -c '.messages[] | select(.severity | IN("FATAL", "ERROR", "WARNING")) | {ID, severity, message, locations}' report.json
```

## Three-stage verification

For migration, keep the source, migrated baseline, and edited candidate. Compare the source and baseline for text, spine order, metadata, assets, and navigation. Then compare the baseline and candidate for the exact authorized changes, including the OPF timestamp. For direct edits, compare the source and candidate.

## Apple Books

Check the cover, layout, navigation, links, and footnotes as applicable. Embedded covers and interior images each have a 5.6-million-pixel limit. Storefront covers have separate requirements. Open only files safe to preview. Sample reading and navigation with VoiceOver when accessibility verification is in scope. Report rendering and assistive-technology results separately from EPUBCheck. [Apple Books Asset Guide](https://help.apple.com/itc/booksassetguide/en.lproj/static.html)

## Safety helpers

- `check_zip()` checks the EPUB mimetype, paths, compression, and size bounds. `protection_entries()` identifies encryption, rights, and signatures.
- `read_xml_member()` bounds reads. `parse_xml()` disables external resolution. `package_paths()` lists declared OPF paths in order.
- `replace_members()` rejects protected EPUBs, existing destinations, empty edits, and byte-identical replacements. It verifies source and output digests before publishing.
- `compare_epubs()` checks member digests and can verify spine order and normalized XHTML spine text. Inspect skipped documents, markup, styles, and rendering separately.
- `image_dimensions()` probes PNG, JPEG, and GIF headers.
- `run_epubcheck()` caps both report and log at 16 MiB and cleans up the validator process group. It retains the bounded log after failure and writes the requested JSON only after verifying identity, structure, counts, and exit status.
