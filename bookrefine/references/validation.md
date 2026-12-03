# Validation and delivery

## Candidate files and delivery

1. Choose an unused destination. Record the source SHA-256 and create a private `TemporaryDirectory` beside the destination for the candidate and reports.
2. Verify the authorized changes, source digest, and applicable EPUBCheck results. Deliver the verified regular file with `os.link(candidate, destination)`. Stop if the destination exists, including a dangling symlink, or the filesystem lacks hard-link support.
3. Save requested reports before the staging directory is removed.

## EPUBCheck

Use the latest stable EPUBCheck. Skip validation for inspection or an unchanged edit unless requested. For a changed EPUB, check the source and candidate with the same validator version and fresh report paths. Reuse a source report only if the source bytes and validator version match.

Use `assert_no_new_diagnostics(before, after)` to reject new fatal errors, errors, warnings, or additional occurrences. Identify unresolved publication errors and confirmed validator defects in the report. The built-in migration, metadata, and cover commands require zero residual diagnostics. For a manually staged targeted edit, obtain approval for residual findings before delivery.

Require a complete run with zero fatal errors, errors, and warnings to claim conformance or deliver a new EPUB without an EPUB baseline. Withhold the candidate if this rule fails. A missing, malformed, or oversized report is incomplete.

Keep the raw JSON. Use Python to inspect diagnostic IDs, severities, messages, and locations.

## Three-stage verification

For migration, compare the source with the migrated baseline for text, reading order, metadata, assets, and navigation. Compare the baseline with the candidate for the exact authorized changes, including the OPF timestamp. For a direct edit, compare the source with the candidate.

## Layout and Apple Books

Follow the [Apple Books Asset Guide](https://help.apple.com/itc/booksassetguide/en.lproj/static.html) and the [EPUB Accessibility specification](https://www.w3.org/TR/epub-a11y-11/). Apply platform requirements to the publication's navigation, reflowable and fixed layouts, language and reading direction, CSS, non-cover images, and accessibility semantics. The user determines cover presentation and quality. Do not impose Apple Books cover specifications. The cover exemption means the result is not a claim of full platform compliance.

Review these platform-specific requirements during edits:

- [Navigation](https://help.apple.com/itc/booksassetguide/en.lproj/itc0f175a5b9.html): preserve navigation, landmarks, and target links.
- [Fonts](https://help.apple.com/itc/booksassetguide/en.lproj/itcb303b7bb5.html): use adaptable main-text sizing and declare embedded fonts in the OPF and CSS.
- [Text directions](https://help.apple.com/itc/booksassetguide/en.lproj/itc7e9ec52f7.html): preserve the writing mode and reading progression.
- [Interior images](https://help.apple.com/itc/booksassetguide/en.lproj/itca71ad3c33.html): keep images proportional and within the non-cover pixel limit.
- [Accessibility](https://help.apple.com/itc/booksassetguide/en.lproj/itcc20886c20.html): preserve semantic structure, alternative text, accessible names, and navigation.

Run the primary offline layout check with Swift WebKit. It samples navigation and linear XHTML documents at 390 and 900 pixels, blocks publication scripts and remote resources, and reports overflow, missing images, and incomplete checks. Fixed-layout samples need separate review. The layout command migrates EPUB 2 to a temporary verified baseline for preview without changing the source.

```sh
.venv/bin/python -m scripts.epub_workflow layout candidate.epub
.venv/bin/python -m scripts.epub_workflow layout candidate.epub --member OPS/chapter.xhtml
```

Image I/O checks raster decoding and bounds resource use. Non-cover images use a 5.6-million-pixel limit. Covers use a defensive limit of 40 million cumulative decoded pixels. Each staged resource is bounded to 16 MiB and each staging pass to 256 MiB. These are processing safety limits, independent of storefront requirements.

If Swift WebKit cannot meet the task or resolve a layout problem, obtain explicit user permission before each Safari MCP use. Use only a sanitized, isolated local preview with publication scripts and remote requests blocked. Report unavailable or incomplete checks rather than assuming success.

Apple Books and VoiceOver testing is reserved for the user. Never launch or control either application or import a book for testing. Report EPUBCheck, integrity checks, document-based platform checks, and WebKit results separately. Do not claim actual Apple Books or VoiceOver verification.

## Safety helpers

- Use `checked_epub()` to check container paths, mimetype, compression, size, and protection before opening publication content.
- Use `read_xml_member()` for bounded reads, `parse_xml()` for strict XML parsing with external resolution disabled, and `single_package()` for a single declared OPF.
- Use `replace_members()` to write changed bytes and verify source and candidate digests. It rejects protected books, existing destinations, and empty or byte-identical replacements.
- Use `compare_epubs()` for member digests and optional reading order, normalized XHTML text, and link and target checks. Review skipped documents, styles, and rendering independently.
- Use `validate_edit()` for staged migration and cover replacement with source integrity, fidelity, and EPUBCheck before delivery.
- Use `run_epubcheck()` for a bounded validation run. It caps the report and log at 16 MiB each, cleans up the validator process group, retains the bounded log after failure, and writes JSON only after checking report identity, structure, counts, and exit status.
