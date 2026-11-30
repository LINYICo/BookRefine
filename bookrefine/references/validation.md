# Validation and Delivery

## Candidate Files and Delivery

1. Choose a fresh destination, including when an existing path is a dangling symlink. Record the source SHA-256 and stage the candidate and reports in a private `TemporaryDirectory` under the destination’s parent.
2. Verify the candidate’s expected changes and source SHA-256. Deliver only the verified regular file using `os.link(candidate, destination)`. This fails if another file appeared at the destination. Report failure if the filesystem does not support hard links.
3. Let the temporary directory clean up intermediate files and retain any reports the user requested.

## EPUBCheck

- Use EPUBCheck `Latest` and confirm it supports the target W3C Recommendation. Validate the source and candidate for EPUB edits. For conversion from another format, validate the EPUB output only. Use format-appropriate checks for all other outputs.
- Skip conformance validation for routine read-only inspection unless requested. Use fresh report paths with `run_epubcheck()` and compare baseline and candidate via `assert_no_new_diagnostics()`.
- Report inherited diagnostics and incomplete checks. Report content fidelity and reader rendering separately from EPUBCheck results.

## Three-Stage Verification

1. **Original → migrated baseline**. Check body text, spine order, metadata, assets, and navigation. Confirm intended repairs to legacy diagnostics.
2. **Migrated baseline → edited candidate**. Compare exact file-member changes against the authorized edit, including the OPF modification timestamp.
3. **Already-current EPUB**. Compare original → candidate directly.

## Safety Helpers

| Helper | Checks |
| --- | --- |
| `check_zip()`, `protection_entries()` | EPUB mimetype, safe paths, file/directory conflicts, compression, expanded sizes, and protection entries |
| `read_xml_member()`, `parse_xml()` | Bounded XML reads and strict parsing with external resolution disabled |
| `replace_members()` | Rejects protected sources, existing destinations, empty or byte-identical edits, and invalid targets. Verifies every output member against expected digests. |
| `compare_epubs()` | Exact member digests, optional reading order, and normalized XHTML spine text. Inspect reported skipped documents and verify markup, styling, and rendering separately. |
| `image_dimensions()` | PNG, JPEG, and GIF header dimensions. Use a renderer to verify actual images. |
| `run_epubcheck()` | Checks report identity, completeness, and exit status before publishing the JSON report. Uses fresh report and log paths. |
