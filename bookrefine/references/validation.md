# Validation and delivery

## Candidate files and delivery

Use an unused output and report directory. Preserve the original and record its SHA-256. Stage edits in a private temporary directory beside the destination. Reuse the open ZIP archives, parsed packages, and verified member digests for structural and reading-order comparisons within the edit. Check file identities before external validation. Recheck both archive digests and identities before publishing the candidate with a hard link. Never overwrite an existing destination.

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

## CLI results and recovery

Task results are JSON on standard output. The EPUB commands use `status` values `pass`, `unchanged`, `review`, or `incomplete`. `pass` and `unchanged` exit with 0. `review` and `incomplete` exit with 1 and retain their result on standard output. The WeChat Reading CLI keeps its existing success payloads and exits with 0. Help and explicitly requested hidden terminal input use the usual text interface.

An EPUB candidate exists when the result provides `output` and `candidate_sha256`. `structure_checked` and `fidelity_checks` identify the candidate checks that ran, and `residual_diagnostics` reports the remaining EPUBCheck diagnostic occurrences. Layout results describe sampled viewports and unverified rendering features in `coverage`.

For `inspect`, `scope: "package"` limits `status` to ZIP preflight, protection markers, and the OPF summary. The summary checks the declared navigation and cover media types and whether they point to nonempty local ZIP members. It skips chapter and resource contents, archive hashing, EPUBCheck, and WebKit. It reports the first metadata element per field, trims surrounding whitespace, and limits each value to 256 characters. See `issues` for unresolved declarations.

`missing_cover` identifies an absent cover declaration. Use `replace-cover` with a verified local image to add one. `unresolved_cover` identifies an ambiguous, invalid, or legacy-only declaration that requires review. Both issues mark the package summary `incomplete`.

Failures write `error`, `code`, `stage`, and, when available, `report` to standard error. Parse errors exit with 2. Operations that cannot finish exit with 1. Use the code and stage to choose the next step.

If the temporary migration for an EPUB 2 layout check fails at the EPUBCheck stage, use the standalone `migrate` command with an unused reports directory to retain diagnostics.

| Code | Recovery |
| --- | --- |
| `INVALID_ARGUMENTS`, `INPUT_UNAVAILABLE`, `OUTPUT_CONFLICT` | Correct the arguments or choose accessible input, an unused EPUB destination, and unused report paths. |
| `INVALID_EPUB`, `UNSUPPORTED_EPUB`, `PROTECTED_EPUB` | Stop and inspect the input or request a supported, unprotected copy. |
| `FILE_CHANGED`, `FIDELITY_FAILED` | Stop delivery and reinspect the source and any authorized edits. |
| `EPUBCHECK_DIAGNOSTICS` | Review the retained JSON report for new diagnostics or residual migration diagnostics. |
| `EPUBCHECK_FAILED`, `EPUBCHECK_TIMEOUT`, `EPUBCHECK_REPORT_INVALID`, `EPUBCHECK_REPORT_INCOMPLETE` | Check the retained log when available. Restore a working validator and repeat validation with unused report paths. |
| `REVIEW_REQUIRED`, `INVALID_IMAGE` | Obtain the needed user decision or a compatible replacement image. For historical diagnostics, compare the reports and get approval before using `--allow-existing-diagnostics`. |
| `TOOL_UNAVAILABLE`, `NATIVE_FAILED`, `IO_ERROR` | Check the [runtime](runtime.md) or local file access. |
| `CREDENTIAL_REQUIRED`, `INVALID_CREDENTIAL`, `KEYCHAIN_FAILED`, `SECURE_INPUT_UNAVAILABLE`, `CANCELLED` | Use the [credential guide](weread.md) when the user wants to continue. End the current operation on cancellation. |
| `ACCESS_DENIED`, `RATE_LIMITED`, `REQUEST_TIMEOUT`, `REQUEST_FAILED` | Check access or wait out rate limits and transient failures. Continue pagination only from the last successful result. |

## Safety helpers

- `checked_epub()`: preflight the ZIP or ZIP64 central directory (32 MiB and 50,000 entries), then check paths, mimetype, compression, expanded sizes, and protection. Reject case and Unicode normalization conflicts. Expanded data is limited to 256 MiB per member and 2 GiB per archive.
- `read_xml_member()`, `parse_xml()`, and `single_package()`: read bounded XML, disable external resolution, and identify one declared OPF. Multi-rendition publications require manual review; automated fidelity checks reject them.
- `replace_members()`: stage exact replacements, additions, and removals; verify member digests and reject identical edits.
- `compare_epubs()`: compare member digests, reading order, normalized text, and links. Review skipped documents independently.
- `validate_edit()`: verify integrity, fidelity, and EPUBCheck before delivery.
- `run_epubcheck()`: bound runtime, JSON and log sizes; verify the report identity, structure, counts, and exit status.
