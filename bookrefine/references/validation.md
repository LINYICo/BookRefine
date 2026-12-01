# Validation and delivery

## Candidate files and delivery

1. Choose a fresh destination, including when an existing path is a dangling symlink. Record the source SHA-256 and stage the candidate and reports in a private `TemporaryDirectory` under the destination’s parent.
2. Verify the candidate’s expected changes, source SHA-256, and applicable EPUBCheck results. Deliver only the verified regular file using `os.link(candidate, destination)`. This fails if another file appeared at the destination. Report failure if the filesystem does not support hard links.
3. Let the temporary directory clean up intermediate files and retain any reports the user requested.

## EPUBCheck

- Use EPUBCheck `Latest` and confirm it supports the target formal [W3C Recommendation](https://www.w3.org/TR/epub/latest/). Check the OPF version against the target. Validate the source and candidate for EPUB edits, or the output alone when converting to EPUB from another format. Use format-appropriate checks for non-EPUB outputs.
- Skip conformance validation for routine read-only inspection unless requested. Use fresh report paths with `run_epubcheck()` and the same validator version for baseline and candidate. Reject any new fatal error, error, warning, or extra occurrence via `assert_no_new_diagnostics()`. A new EPUB with no EPUB baseline must pass without fatal errors, errors, or warnings.
- Treat a missing, oversized, or malformed report as incomplete. Use jq to retain all diagnostic locations, including their file paths and line and column values:

  ```sh
  jq -c '.messages[] | select(.severity | IN("FATAL", "ERROR", "WARNING")) | {ID, severity, message, locations}' report.json
  ```

- Full conformance requires a completed EPUBCheck run with zero fatal errors, errors, and warnings. Preserve valid content, retain diagnostics, and keep the validation standard intact. Explain unresolved findings and obtain acceptance for any source error that must remain in a targeted edit. Report content fidelity and reader rendering separately.

## Three-stage verification

1. **Original → migrated baseline**. Check body text, spine order, metadata, assets, and navigation. Confirm intended repairs to legacy diagnostics.
2. **Migrated baseline → edited candidate**. Compare exact file-member changes against the authorized edit, including the OPF modification timestamp.
3. **Already-current EPUB**. Compare original → candidate directly.

## Apple Books

For Apple Books delivery, read the [Apple Books Asset Guide](https://help.apple.com/itc/booksassetguide/en.lproj/static.html). Check that the embedded cover and other interior images each stay within 5.6 million pixels (`width × height`). The separate storefront cover has its own requirements. Verify the layout, cover, table of contents, links, and footnote behavior in Apple Books as applicable. Never open an untrusted scripted EPUB in a reader that could run its scripts. Report rendering as unverified when safe preview is unavailable.

## Safety helpers

- `check_zip()` checks the EPUB mimetype, paths, compression, and expanded sizes. Use `protection_entries()` to identify encryption, rights, or signatures.
- `read_xml_member()` bounds XML reads. `parse_xml()` parses XML with external resolution disabled.
- `replace_members()` preserves the source and rejects protected publications, existing destinations, empty replacements, and byte-identical edits. It produces a candidate only when a member changes. It compares output members against expected digests.
- `compare_epubs()` compares member digests and can resolve unambiguous OPF spine references, check reading order and normalized XHTML spine text. Review skipped documents, markup, styling, and rendering separately.
- `image_dimensions()` reads PNG, JPEG, and GIF dimensions from file headers.
- `run_epubcheck()` caps the temporary JSON report and streamed log at 16 MiB each. On timeout or overflow it fails, retains the bounded log, and discards the temporary report. It publishes JSON only after verifying report identity, schema, diagnostic counts, and exit status. Use distinct report and log paths.
