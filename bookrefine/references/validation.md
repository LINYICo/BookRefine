# Validation and delivery

## Candidate files and delivery

1. Choose a fresh destination, including when an existing path is a dangling symlink. Record the source SHA-256 and stage the candidate and reports in a private `TemporaryDirectory` under the destination’s parent.
2. Verify the candidate’s expected changes, source SHA-256, and applicable EPUBCheck results. Deliver only the verified regular file using `os.link(candidate, destination)`. This fails if another file appeared at the destination. Report failure if the filesystem does not support hard links.
3. Let the temporary directory clean up intermediate files and retain any reports the user requested.

## EPUBCheck

- Use EPUBCheck `Latest` for the [W3C EPUB Recommendation](https://www.w3.org/TR/epub/latest/). Skip validation for read-only inspection and no-op edits unless requested. For a changed EPUB, validate source and candidate with the same version and fresh report paths. Reuse the baseline report when the input and validator are unchanged. Reject new fatal errors, errors, warnings, and extra occurrences with `assert_no_new_diagnostics()`.
- For a new EPUB without an EPUB baseline, including conversion from another format, deliver the output only after a completed EPUBCheck run reports zero fatal errors, zero errors, and zero warnings. If validation fails or remains incomplete, keep the file staged and report the diagnostics.
- Treat a missing, oversized, or malformed report as incomplete. Use jq to retain all diagnostic locations, including their file paths and line and column values:

  ```sh
  jq -c '.messages[] | select(.severity | IN("FATAL", "ERROR", "WARNING")) | {ID, severity, message, locations}' report.json
  ```

- Full conformance delivery requires a completed EPUBCheck run with zero fatal errors, errors, and warnings. Keep the raw results. Explain spec-confirmed validator defects separately from unresolved book errors and obtain acceptance if either diagnostic must remain in a targeted delivery. Report content fidelity, reader rendering, and assistive technology checks separately.

## Three-stage verification

1. **Original → migrated baseline**. Check body text, spine order, metadata, assets, and navigation. Confirm intended repairs to legacy diagnostics.
2. **Migrated baseline → edited candidate**. Compare exact file-member changes against the authorized edit, including the OPF modification timestamp.
3. **Already-current EPUB**. Compare original → candidate directly.

## Apple Books

For Apple Books delivery, follow the [Apple Books Asset Guide](https://help.apple.com/itc/booksassetguide/en.lproj/static.html). Check that the embedded cover and each interior image stay within 5.6 million pixels. The storefront cover has separate requirements. Sample rendering, navigation, links, and footnotes as applicable. When verifying accessibility, sample reading and navigation with VoiceOver and report the checks you could perform. Never open an untrusted scripted EPUB in a reader that could run its scripts.

## Safety helpers

- `check_zip()` checks the EPUB mimetype, paths, compression, and expanded sizes. Use `protection_entries()` to identify encryption, rights, or signatures.
- `read_xml_member()` bounds XML reads. `parse_xml()` parses XML with external resolution disabled.
- `replace_members()` preserves the source and rejects protected publications, existing destinations, empty replacements, and byte-identical edits. It produces a candidate only when a member changes. It compares output members against expected digests.
- `compare_epubs()` compares member digests and can resolve unambiguous OPF spine references, check reading order and normalized XHTML spine text. Review skipped documents, markup, styling, and rendering separately.
- `image_dimensions()` reads PNG, JPEG, and GIF dimensions from file headers.
- `run_epubcheck()` caps the temporary JSON report and streamed log at 16 MiB each. It cleans up the validator process group after completion, timeout, or interruption. Failed or interrupted runs retain the bounded log and discard the temporary report. It publishes JSON only after verifying report identity, schema, diagnostic counts, and exit status.
