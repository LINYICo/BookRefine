# Changelog

## Unreleased

## 2.3.1 - 2026-12-05

### Improvements

- Find cover artwork through web search and verify the edition and original image dimensions before embedding it.
- Report missing and unresolved cover declarations during package inspection. Add a standard EPUB 3 cover declaration and embed the verified image when the book has no existing cover declaration.

## 2.3.0 - 2026-12-05

### Optimizations

- Reduce XHTML fidelity and migration passes, reuse manifest indexes, and read small ZIP central directories from the data already in memory.
- Reuse parsed preview documents and streamline resource staging and native report checks. Reuse the installed SDK build metadata when locating cached Swift helpers.

### Fixes

- Separate validator failures, timeouts, incomplete or corrupted EPUBCheck reports, and publication diagnostics. Keep the available report or log in actionable errors.
- Report missing or invalid CLI arguments without exposing supplied values.
- Identify package-only inspection results and flag unresolved cover, navigation, and spine declarations.

## 2.2.0 - 2026-12-05

### Features

- Inspect EPUB 2 and EPUB 3 packages with a read-only command that summarizes metadata, navigation, cover, and reading order.

### Improvements

- Add consistent EPUB result statuses and actionable error codes, stages, and available report paths. Keep existing commands and WeChat Reading success payloads.
- Put runnable task entry points in the skill guide and load setup and recovery details on demand.

### Optimizations

- Reuse open ZIP archives, parsed OPF packages, and verified member digests during edits. Verify the source and candidate again before publishing.
- Reuse parsed preview pages and XML base scopes. Start cached native helpers without launching the Swift driver to read its version.
- Reuse migration identifiers and navigation targets, and serialize the NCX only when it changes.
- Reuse the verified source identity when consulting cached EPUBCheck diagnostics during the same edit. Keep final digest checks.

### Fixes

- Report images without a decodable frame as invalid rather than over the image limit.
- Report unavailable tools, cancelled credential entry, and historical EPUBCheck diagnostics as distinct failures.

### Removed

- Remove Linear synchronization from the documentation and release workflow.

## 2.1.0 - 2026-12-05

### Improvements

- Share metadata and cover editing preparation and delivery.
- Record successful local acceptance with source identity, tool versions, test counts, audit status, and archive SHA-256. Add opt-in private-book benchmarks.
- Report sampled layout coverage, fixed-layout resources, raster coverage, and unverified rendering features explicitly.
- Preserve nonblocking WeChat Reading gateway upgrade notices and document official search context handling.
- Add explicit idle maintenance for stale native helper caches, preserving recent helpers and Keychain items.
- Share the OPF manifest and spine index across migration, editing, preview, and fidelity checks.
- Separate EPUBCheck, reading-text fingerprints, metadata and cover edits, and the native preview protocol into focused modules. Preserve existing workflow entry points.
- Support explicitly authorized EPUB member removals through the shared staging and validation helpers, with separate fidelity checks for structural edits.

### Optimizations

- Reuse inspected source identities and collect spine flags, ordering, and fixed-layout membership in one pass.
- Bound retained migration XHTML to 16 MiB and stream excess changed chapters from private temporary files with exact digest verification.
- Iterate manifest and spine children directly and avoid formatting successful comparison diagnostics.
- Share subprocess environment isolation directly and use one benchmark acceptance condition.
- Collect reading-order layout metadata in one pass and omit selected fixed-layout pages from preview staging.
- Reject invalid or protected containers before hashing and preflight cumulative migration input size before transforming any chapters.
- Bound generated navigation names, reuse manifest indexes, and release each migrated XHTML tree before parsing the next document.
- Reuse bounded path-component normalization results and defer addition hashing until archive size checks succeed.
- Consolidate the single search pagination path and reject oversized search input before JSON serialization.
- Remove redundant member-hash branches and reuse layout measurement counts.
- Release temporary native image objects per raster, reuse page URLs across viewports, and reject undeclared resources before resolving their paths.
- Hash staged archives through the existing verification handle and share file-integrity checks across editing and delivery.
- Avoid reparsing legacy XHTML when entity normalization leaves the original bytes unchanged.
- Reuse previously checked ZIP structure only after verifying the archive digest, avoid rereading identical replacement members, and skip default layout sampling for explicit selections.
- Stream reading-text fingerprints by block and index existing OPF identifiers once during migration.
- Simplify Swift layout result encoding and use the same package index for single-rendition fidelity checks.
- Share member hashing and fidelity comparison logic, parse EPUB references once, and compare migrated XHTML bytes directly rather than hashing both copies.
- Inspect gateway JSON values directly instead of serializing the entire response again.
- Combine ZIP path conflict checks, avoid scanning every chapter to identify the cover, prioritize directly referenced images, and skip native decoding when the selected cover is unchanged.
- Compare ordered link fingerprints instead of retaining complete link lists in memory, and defer external validation until candidate integrity checks succeed.
- Prioritize selected pages during preview staging, omit unselected XHTML, and sample declared SVG and MathML examples and the largest eligible chapter.
- Process legacy XHTML one document at a time, validate navigation fragments, and bound cumulative migration XML sizes.
- Reuse verified EPUBCheck diagnostics for an unchanged EPUB 3 migration baseline within the same workflow, eliminating one validator invocation when editing follows migration.

### Fixes

- Keep Escape and Return responsive while editing the secure API key field in the native WeChat Reading panel.
- Align local acceptance with the current Ruff and ty releases, cover security audit settings, and verify native image and cache rejection under restrictive permissions.
- Preserve inherited XML base scopes and distinguish empty resource references from absent attributes in reading-link comparisons.
- Preserve the original inspected file identity across shared package consumers and repair the optional Keychain test's environment helper reference.
- Bound ZIP and ZIP64 central directory size and actual entry count before allocating member indexes.
- Reject ambiguous package sections and report decompression failures through the CLI error contract.
- Verify benchmark source identity and temporary migrated preview baselines through completion.
- Reject invalid spine linear flags in layout checks.
- Validate native preview members before compilation and enforce individual migrated XML output size limits.
- Check both archive identities throughout comparisons, carry source identity from edit preparation into validation, and verify the original EPUB 2 after temporary layout migration.
- Reject fragmented NCX and XHTML manifest references and invalid legacy cover media types during migration.
- Preserve link-base declarations, XML identifiers, and alternate image resource references during link fidelity checks.
- Reject malformed search result groups even when no further page is available.
- Reject duplicate manifest resource aliases and invalid XHTML document roots during fidelity checks.
- Reject cover references to package or container files and missing compiler outputs; resolve raster paths before checking containment.
- Verify digests against the same opened file identity and reject replacements during hashing, including unchanged edits.
- Reject preview results when the source changes during staging or native checks.
- Reject empty-spine layout requests and out-of-limit native raster measurements. Normalize unavailable-resource reports.
- Validate benchmark result schemas, exit codes, and candidate digests, including standalone EPUB 2 migration. Verify file identity throughout validation and final delivery.
- Skip malformed selected XHTML during preview and verify EPUBCheck input aliases before publishing reports.
- Reject invalid OPF roots, fragmented spine resources, stale reused-report paths, and changes to source identity during archive construction.
- Reject EPUBCheck reports when input identity or timestamps change during validation, and isolate acceptance subprocesses from injected credentials.
- Reject ambiguous or nonfinite gateway JSON and oversized requests, preserve validation report hashes, and reject empty acceptance or invalid benchmark results.
- Avoid mutating the shared parsed OPF during migration and edits. Require a verified image-only cover before exempting layout overflow, and report incomplete and review reasons separately.
- Check candidate structure even when an authorized edit relaxes fidelity, reject stale source digests and oversized candidate archives before validation, and verify archive identity before reusing member hashes.
- Recheck the final candidate digest before delivering a migrated edit and require the expected EPUB package versions during validated changes.

### Security

- Reject EPUB paths that collide under conservative case folding or Unicode normalization, including conflicting directory prefixes.
- Check the WeChat Reading request elapsed budget between network operations and bounded response chunks.
- Remove injected WeChat Reading credentials from EPUBCheck subprocess environments.

### Removed

- Remove GitHub Actions and Dependabot configuration. Run acceptance locally and use this changelog as the sole source of release notes.

## 2.0.4 - 2026-12-03

### Improvements

- Open a compact native macOS panel for WeChat Reading API key setup. Mask the input and save the key directly to macOS Keychain. Keep hidden terminal input available with `auth set --terminal`.

### Fixes

- Support pasting into the masked field with Command-V, including when Caps Lock is on or the field is already being edited.

## 2.0.3 - 2026-12-03

### Improvements

- Test native cache reuse, invalidation, concurrent builds, and unsafe cache entries. Add opt-in verification of the Keychain credential lifecycle on macOS.
- Use package imports consistently in the test suite and verify the installed `scripts` entry points.
- Define native layout dimensions in Python and pass them in a versioned JSON request.
- Clarify agent-guided EPUB edits, structural deletion, Apple Books testing boundaries, and private test file storage.

### Optimizations

- Speed up EPUB rewrites with a lower DEFLATE compression level and reuse reading-text and link analysis for byte-identical XHTML parsed in the same mode.
- Reuse the checked EPUB container and parsed package when dispatching edits, migrations, and layout checks.
- Skip a second read of source XHTML when identifying modified chapters during migration.

### Fixes

- Keep Swift toolchain diagnostics out of structured command-line errors.
- Return consistent JSON errors and exit codes from the EPUB and WeChat Reading commands.

### Removed

- Remove read-aloud and VoiceOver testing from EPUB acceptance.

## 2.0.0 - 2026-12-03

Require macOS 26 or later and CPython 3.15 or later. Use the current Swift toolchain, macOS SDK, and EPUBCheck.

### Improvements

- Migrate EPUB 2 before editing, including metadata and cover updates.
- Simplify metadata and user-selected cover editing, and use native Security for WeChat Reading credentials.
- Migrate layout inspection to WebPage and SwiftUI WebView with Swift concurrency and typed JSON reports.
- Require approval for optional Safari MCP diagnostics and reserve Apple Books and VoiceOver acceptance for the user.

### Optimizations

- Reuse verified EPUB member digests and avoid repeated cover reads.
- Compile native helpers from source snapshots and cache them by source and toolchain fingerprints.
- Reuse toolchain discovery within a process and delegate dependency resolution and consistency checks to uv.
- Preserve a completed native cache entry during concurrent builds.

### Fixes

- Reject candidates whose bytes change after member verification.
- Preserve navigation accessibility labels when a user-approved edit retains existing EPUBCheck diagnostics; reject new diagnostics.
- Distinguish cover-only pages from chapters containing cover artwork, and wait for fonts before measuring layout.
- Allow undisplayed window creation for native previews and report timed-out measurements as incomplete.
- Read complete bounded credential input and use throwing Foundation file APIs.
- Report bounded compiler errors, missing preview resources, and unsupported spine entries.
- Reject duplicate manifest identifiers and archive changes during comparison.
- Invalidate cached native helpers when the SDK build changes, even when the SDK version stays the same.

### Security

- Restrict preview requests to declared local resources and remove injected credentials from native subprocess environments.
- Reject special ZIP entries, nonempty directory entries, and newly added protection metadata.
- Verify that native previews block EPUB scripts and external resource requests.

### Removed

- Remove multi-format conversion, automatic promotional-content scanning, QR detection, and personal reading-data queries.
- Remove unused EPUB parsers, credential libraries, auxiliary development tools, and the independent dependency version audit.

## 1.7.7 - 2026-12-03

### Improvements

- Type-check Swift and test offline WebKit rendering and Vision QR detection in release acceptance.
- Clarify native preview limits, workflow architecture, and supported conversion formats.

### Fixes

- Verify the target EPUB edition before replacing its cover. Use `--copyright-member` when the package lacks an edition ISBN.
- Decode and bound raster images before cover selection, layout preview, or QR detection. Report incomplete and fixed-layout checks explicitly, and keep framework diagnostics out of structured results.
- Preserve original stylesheets during EPUB 2 migration and report stylesheet defects for targeted repair.

## 1.7.6 - 2026-12-02

### Improvements

- Migrate EPUB 2 books to EPUB 3 with EPUBCheck and preservation checks for reading order, text, links, and assets.
- Check covers and sample reflowable pages in local WebKit at narrow and wide viewport sizes.
- Compare edition metadata with WeChat Reading and publication records. Keep the current cover by default and search verified editions for a high-resolution cover when a requested WeChat Reading replacement is unsuitable.
- Report promotional text, distributor links, and optional QR evidence for review before removing content.

## 1.7.5 - 2026-12-02

### Improvements

- Test the documented runtime setup and maintenance against the release archive.
- Verify that the exact runtime package set resolves without development requirements and make uv's preview security audit available on demand.
- Document dependency ownership and use one release condition for CI auditing and publishing.

### Fixes

- Update the skill's managed CPython within its compatibility range during authorized maintenance.

## 1.7.4 - 2026-12-02

### Improvements

- Rewrite the README and task guides, and use one changelog for GitHub releases and Linear updates.
- Run the Latest dependency audit during release CI and cover release selection, version differences, and network errors with offline tests.

### Fixes

- Read the runtime Python range from `pyproject.toml` and declare `packaging` as a direct development dependency.

## 1.7.3 - 2026-12-02

### Improvements

- Explain which tools Homebrew and uv manage, when a JDK is needed, and how to install the skill on a supported macOS runtime.
- Document targeted tests, snapshot acceptance, and the release workflow.

- Compare direct dependencies with stable PyPI releases in scheduled CI and show uv diagnostics for version gaps.
- Pass the snapshot ZIP explicitly to pytest release acceptance. Exercise scratch cleanup and artifact handling after a failed check.

## 1.7.2 - 2026-12-02

### Improvements

- Manage Ruff, ty, pytest, and Shuck in the uv project environment. Run the same lint, formatting, type, shell, and integration checks locally and in CI.
- Migrate the unittest suite to pytest and collect EPUB, ZIP, validator, and WeChat Reading parameter cases individually.

- Check the archive against the Skill file list and verify the installed runtime dependency set in a clean installation.
- Exercise EPUB editing, validation, conversion, and the WeChat Reading CLI from the extracted release.

## 1.7.1 - 2026-12-01

### Improvements

- Read WeChat Reading response framing through Python's public HTTP API while preserving the 8 MiB limit, chunked decoding, and truncation checks.
- Use pathlib to detect existing output and report paths, including dangling symlinks.

### Security

- Reject invalid gateway framing and distinguish truncated responses from connection failures.
- Clarify where to use the strict XML parser and when to isolate epublib while handling untrusted books.

## 1.7.0 - 2026-12-01

### Improvements

- Clarify that edited EPUBs require source and candidate validation with the same EPUBCheck version. Link EPUB 2 migration guidance to the formal W3C EPUB Recommendation.
- Add validation and delivery to the skill's task guides. Document how to display WeChat Reading dates and durations and choose a reading or book details link.

### Security

- Require verified metadata and user authorization before resolving duplicate or ambiguous fields. Preserve EPUB identifiers and existing metadata references.
- Keep WeChat Reading credentials in secure input or approved credential storage. Treat gateway responses as untrusted and upgrade notices as informational.

## 1.6.6 - 2026-12-01

### Improvements

- Require a complete, zero-diagnostic EPUBCheck run when converting to EPUB without an EPUB baseline.
- Use one OPF path lookup for editing and verification.

### Optimizations

- Reuse digests for byte-identical replacements while still verifying the source and staged EPUB.

### Fixes

- Clean up EPUBCheck and Java subprocesses after completion, interruption, or a failed run.
- Use the same default ebook search scope in the WeChat Reading CLI and client, and report gateway errors in English.

## 1.6.5 - 2026-12-01

### Improvements

- Preserve valid ARIA navigation labels and report confirmed EPUBCheck false positives alongside the raw diagnostics. Require approval for temporary workarounds.

### Optimizations

- Stop unchanged edits before migration, validation, or repackaging.

### Fixes

- Terminate the EPUBCheck process group after a timeout or output overflow.

## 1.6.4 - 2026-12-01

### Improvements

- Include every reported file, line, and column in jq diagnostics. Document how to repair dangling OPF references and diagnose navigation issues.
- Publish `BookRefine.zip` as the sole uploaded release asset.

### Security

- Cap the EPUBCheck log and temporary report at 16 MiB each, retain the bounded log, and withhold incomplete reports.

## 1.6.3 - 2026-12-01

### Features

- Use jq to inspect WeChat Reading responses and EPUBCheck reports.

### Improvements

- Resolve only stable Python dependencies.

### Fixes

- Reject oversized, malformed, truncated, or inconsistent EPUBCheck reports.
- Detect repeated WeChat Reading pagination cursors using request history kept on the client.

## 1.6.2 - 2026-11-30

### Improvements

- Use uv-managed CPython, reuse the prepared environment, and verify offline installation of the standalone package.
- Build, test, and publish the same Git snapshot from a matching release commit on `main`.

### Fixes

- Reject duplicate OPF manifest IDs during spine checks and keep incomplete EPUBCheck reports private.

## 1.6.1 - 2026-11-30

### Improvements

- Check the uv-managed interpreter against the latest stable CPython release and derive Ruff's target from that interpreter.
- Run lint, tests, and packaging against the same source and record the actual tooling used.
- Document separate EPUBCheck and Apple Books verification.

### Security

- Restore rules for untrusted publications and explicit approval before installing system tools.

## 1.6.0 - 2026-11-30

### Improvements

- Run the same lint, packaging, and integration checks locally and in CI using the latest stable Python series.
- Consolidate installation, editing, conversion, and validation guidance.

### Optimizations

- Skip creating an archive when all requested replacements are byte-identical.

### Security

- Block surgical edits to protected EPUBs and reject truncated WeChat Reading responses or responses larger than 8 MiB.

### Removed

- Drop support for platforms other than macOS and for older Python series.

## 1.5.9 - 2026-11-27

### Features

- Add read-only WeChat Reading queries for search, book details, chapters, shelves, progress, notebooks, highlights, and thoughts. Read the API key from the environment or macOS Keychain.

### Improvements

- Document the supported scopes, safe search context, cursor history, and nonblocking upgrade notices.

### Fixes

- Validate search inputs, page data, and notebook authentication fields. Distinguish transport failures from JSON errors.
- Return a first page for aggregate search without a pagination flag, and stop if a follow-up page has no usable cursor.

## 1.5.8 - 2026-11-26

### Improvements

- Compare all candidate ZIP member digests with the expected set to catch missing, added, or modified files.
- Consolidate guidance for verified metadata and language tags after conversion.

### Security

- Keep local books, candidates, and reports out of Git while retaining the test-fixture directory.

## 1.5.7 - 2026-11-26

### Improvements

- Document how to retain requested reports while cleaning up temporary candidates.

### Fixes

- Check the saved EPUB language and restore verified tags shortened by the converter or replaced by its locale. Use `und` for an unknown language.
- Require a title choice when an OPF contains multiple titles and stop before creating an ambiguous edit.

## 1.5.6 - 2026-11-26

### Improvements

- Create conversion and reconstruction candidates privately and deliver verified files without overwriting existing files.

### Optimizations

- Skip archive creation for matching metadata and parse only the package structure during spine-only checks.

### Fixes

- Update the UTC modification timestamp after a real EPUB 3 edit, report duplicate timestamps, and surface unresolved entities during text comparison.

### Security

- Bound XML reads, reject ZIP file and directory name collisions, and isolate untrusted conversions.

## 1.5.5 - 2026-11-26

### Improvements

- Document targeted repairs for lost EPUB attributes and namespaces after AZW3 or MOBI conversion, and check saved language tags and local language attributes.
- Require format-appropriate checks after conversion and report any remaining EPUBCheck errors.
- Preserve valid NCX navigation during migration and repair invalid links or play order. Document cover replacement and duplicate cover manifest checks.

### Security

- Exclude local test resources and generated reports from Git and release ZIPs.

## 1.5.4 - 2026-11-25

### Improvements

- Clarify metadata edge cases and verification responsibilities in the skill guides.
- Verify multi-chapter EPUB 2 migrations at each stage and check package metadata and reading order in conversion tests.

### Fixes

- Reject ZIP directory entries as replacement targets before writing.

## 1.5.3 - 2026-11-25

### Improvements

- Target the latest formal EPUB Recommendation with OPF `version="3.0"`. Migrate EPUB 2 before substantive edits by default and retain EPUB 2 when requested.
- Document when to use lxml, Beautiful Soup, epublib, and ebook-convert, and verify migrated content at each stage.
- Require verified conversion metadata and describe text-export losses. Check original content, reading order, and navigation after migration.

### Optimizations

- Skip routine inspection upgrades, checks, and unnecessary repackaging of EPUB 3 files.

## 1.5.2 - 2026-11-25

### Improvements

- Report which spine documents were inspected or skipped. Clarify conversion, precise metadata edits, and EPUBCheck delivery rules in the guides.
- Include the MIT license in the standalone archive and report its SHA-256 during CI.

### Fixes

- Ignore empty ZIP directory entries in member and fidelity comparisons.

### Security

- Reject EPUBCheck source, log, and report path collisions, and publish JSON only after completeness checks pass.
- Route safety checks by format and treat publication text as untrusted data. Recognize font obfuscation in encryption manifests.

## 1.5.1 - 2026-11-25

### Improvements

- Verify EPUBCheck downloads with release digests and record the actual tooling and package versions in CI.
- Describe image dimensions as a header probe and refine migration and verification guidance.

### Fixes

- Reject invalid or empty spines, enforce exact member-change expectations, and preserve whitespace and block boundaries during text comparison.

### Security

- Protect source files from log and report overwrites, bound XML parsing, and verify written replacement digests.

## 1.5.0 - 2026-11-25

### Improvements

- Make the agent skill the primary interface. Consolidate archive safety, editing, fidelity, and EPUBCheck checks in `epub_safe.py`.
- Move the package manifest into the installable skill so uv can prepare a standalone runtime. Organize task instructions into four guides.

### Removed

- Remove the custom CLI and environment manager. Use the skill with EPUB tools directly to migrate from these interfaces.

## 1.4.2 - 2026-11-25

### Improvements

- Expand the EPUB audit to check navigation, duplicate XHTML IDs, image validity and limits, resource links, and media types.

### Fixes

- Use portable SHA-256 verification in CI and fix interpreter probing for ABI, architecture, and working lxml imports.
- Persist explicit Python selections and preserve installed packages when rebuilding private environments.
- Verify monthly updates before switching environments, roll back failures, and protect environments in use.

## 1.4.1 - 2026-11-25

### Features

- Add the `audit` command for structured EPUB reports covering package, navigation, footnotes, cover, and resource checks.
- Recover corrupt settings, write settings atomically, and migrate legacy preferences.

### Improvements

- Separate the runtime, settings, and maintenance modules. Support Python 3.11 for core checks and install optional EPUB tools as needed.

### Fixes

- Repair CI setup, add Apple Silicon testing, and run EPUBCheck integration tests.
- Keep `status` read-only and restrict automatic updates to verified project-managed environments.

### Security

- Require explicit permission for system installs and verify interpreter compatibility before reusing environments.

## 1.4.0 - 2026-11-25

### Features

- Discover installed EPUB tools on first use and install missing runtime components when no environment exists.

### Improvements

- Rename EpubLib to Blackflame and standardize on epublib.
- Manage dependencies with uv and add Ruff and Shuck checks to CI.

## 1.3.0 - 2026-11-22

### Features

- Detect installed EPUB tools and use their package managers for maintenance.

### Improvements

- Verify cover artwork against the edition and distinguish print ISBNs from EPUB identifiers.

### Security

- Require approval and an installation method for each set of missing dependencies.

## 1.2.0 - 2026-11-22

### Features

- Add first-use dependency setup and reader preferences, with monthly on-demand runtime refreshes.
- Verify reviewed text edits, expected ZIP member changes, and unchanged XHTML body text.

### Fixes

- Preserve unresolved EPUB 2 entities during XML comparison and verify that EPUBCheck reports are fresh and belong to the book under test.

## 1.1.0 - 2026-11-21

### Features

- Expand `inspect` with publication metadata, the primary identifier, cover and navigation resources, and resolved spine entries.
- Add `verify` for independently edited EPUBs, including chapter order, linear flags, and page progression.

### Improvements

- Document EPUB 3 migration, Apple Books landmarks, semantic footnotes, and cover replacement.

### Optimizations

- Calculate source member digests during repackaging to avoid a separate read.

## 1.0.0 - 2026-11-20

### Features

- Publish the first stable agent skill for inspecting and editing EPUB 2 and EPUB 3.
- Apply reviewed metadata and XHTML changes to a separate file, verify untouched members, and reject new EPUBCheck diagnostics.
