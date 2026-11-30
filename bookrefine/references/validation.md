# Validation and Delivery

## Candidate Files and Delivery

1. Choose a fresh destination, including when an existing path is a dangling symlink. Record the source SHA-256 and stage the candidate and reports in a private `TemporaryDirectory` under the destination’s parent.
2. Verify the candidate’s expected changes, source SHA-256, and applicable EPUBCheck results. Deliver only the verified regular file using `os.link(candidate, destination)`. This fails if another file appeared at the destination. Report failure if the filesystem does not support hard links.
3. Let the temporary directory clean up intermediate files and retain any reports the user requested.

## EPUBCheck

- Use EPUBCheck `Latest` and confirm it supports the target formal [W3C Recommendation](https://www.w3.org/TR/epub/latest/). Check the OPF version against the target. Validate the source and candidate for EPUB edits, or the output alone when converting to EPUB from another format. Use format-appropriate checks for non-EPUB outputs.
- Skip conformance validation for routine read-only inspection unless requested. Use fresh report paths with `run_epubcheck()` and the same validator version for baseline and candidate. Reject any new fatal error, error, warning, or extra occurrence via `assert_no_new_diagnostics()`. A new EPUB with no EPUB baseline must pass without fatal errors, errors, or warnings.
- Report inherited diagnostics and obtain acceptance for any unresolved source error that must remain. Never label an EPUB fully conformant when validation was unavailable, incomplete, or found unresolved fatal errors or errors. Report content fidelity and reader rendering separately.

## Three-Stage Verification

1. **Original → migrated baseline**. Check body text, spine order, metadata, assets, and navigation. Confirm intended repairs to legacy diagnostics.
2. **Migrated baseline → edited candidate**. Compare exact file-member changes against the authorized edit, including the OPF modification timestamp.
3. **Already-current EPUB**. Compare original → candidate directly.

## Apple Books

For Apple Books delivery, read the [Apple Books Asset Guide](https://help.apple.com/itc/booksassetguide/en.lproj/static.html). Check that the embedded cover and other interior images each stay within 5.6 million pixels (`width × height`). The separate storefront cover has its own requirements. Verify the layout, cover, table of contents, links, and footnote behavior in Apple Books as applicable. Never open an untrusted scripted EPUB in a reader that could run its scripts. Report rendering as unverified when safe preview is unavailable.

## Safety Helpers

| Helper | Checks |
| --- | --- |
| `check_zip()`, `protection_entries()` | EPUB mimetype, safe paths, file/directory conflicts, compression, expanded sizes, and protection entries |
| `read_xml_member()`, `parse_xml()` | Bounded XML reads and strict parsing with external resolution disabled |
| `replace_members()` | Rejects protected sources, existing destinations, empty or byte-identical edits, and invalid targets. Verifies every output member against expected digests. |
| `compare_epubs()` | Exact member digests, optional reading order, and normalized XHTML spine text. Inspect reported skipped documents and verify markup, styling, and rendering separately. |
| `image_dimensions()` | PNG, JPEG, and GIF header dimensions. Use a renderer to verify actual images. |
| `run_epubcheck()` | Checks report identity, completeness, and exit status before publishing the JSON report. Uses fresh report and log paths. |
