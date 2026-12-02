# EPUB metadata

## Verify metadata

For books listed in WeChat Reading, start with its [search and book details](weread.md#query-the-gateway). Verify the edition against the copyright page and use a publisher or library catalog to resolve discrepancies. Preserve edition identifiers, the EPUB 2 NCX UID, attributes, refinements, rights, and attribution. A verified print ISBN can go in `dc:source` when the digital edition has none.

For an EPUB 3 edit, update one unrefined `dcterms:modified` timestamp in UTC (`YYYY-MM-DDThh:mm:ssZ`). Add it if absent. Ask for authorization before resolving duplicate entries or ambiguous metadata.

Save the verified WeChat Reading book details and a publication record locally. Use the verified ISBN-13 and the fields `title`, `author`, `translator`, `publisher`, and `publishTime` where available. Review differences in the report before transferring fields to the OPF. Keep dates for different editions in their original contexts.

```sh
.venv/bin/python -m scripts.epub_workflow metadata --isbn "$isbn" --weread weread.json --publication publication.json
```

## Inspect metadata

For untrusted books, check the container with `check_zip()` and inspect the OPF with `package_paths()` and the [bounded XML helpers](validation.md#safety-helpers). Use epublib only with the [parser safeguards](editing.md#parser-safety).

```python
from epublib import EPUB

with EPUB("candidate.epub", generator_tag=False) as book:
    print(book.metadata.title, book.metadata.language, book.metadata.identifier)
```

Use `book.write()` when structural work permits reserializing the package. Use member replacement for targeted OPF or cover edits.

## Edit a title

For a title cleanup, use only the verified book name in the filename and `dc:title`. Remove appended author names, edition and series labels, retailer copy, and download-site tags. Keep verified contributors and edition information in their dedicated fields or in the publication.

Use this example for one EPUB 3 package with at most one title. For multiple titles, identify the intended title through OPF refinements and confirm it with the user. For a substantive EPUB 2 edit, [migrate first](editing.md#migrate-epub-2).

Pass an unused staged path to `out`. The helper returns `False` for a matching title and `True` after a verified edit. Follow the [delivery checks](validation.md#candidate-files-and-delivery) before delivering the candidate.

```python
import sys
from pathlib import Path

from lxml import etree

sys.path.insert(0, "/abs/path/to/bookrefine/scripts")
import epub_safe


def edit_title(src: Path, out: Path, verified_title: str) -> bool:
    with epub_safe.checked_epub(src) as archive:
        package, root = epub_safe.single_package(archive)

    metadata = epub_safe.required(root, epub_safe.tag(epub_safe.OPF, "metadata"))
    title_tag = epub_safe.tag(epub_safe.DC, "title")
    titles = metadata.findall(title_tag)
    if len(titles) > 1:
        raise ValueError("Multiple dc:title entries require an explicit scope")
    if titles and titles[0].text == verified_title:
        return False
    if root.get("version") != "3.0":
        raise ValueError("Confirm EPUB 3 before applying this edit")

    title = titles[0] if titles else etree.SubElement(metadata, title_tag)
    title.text = verified_title
    epub_safe.set_modified(metadata)
    epub_safe.replace_members(src, out, {package: epub_safe.serialize(root)})
    epub_safe.compare_epubs(src, out, expected_changed={package}, preserve_spine=True)
    return True
```

## Replace a cover

Keep the embedded cover by default. Search for a cover only when the user requests a replacement.

1. Match the ISBN, author, publisher, and edition against the target EPUB and WeChat Reading. Check its OPF identifiers and copyright page. Open the cover URL from the matched API record and inspect the native image.
2. If WeChat Reading lacks a verified high-resolution cover, search the web with the book title, ISBN, and edition. Prefer the publisher or an authorized retailer. Open the catalog page and check its edition details. Use the full-size image and visually verify the front cover, edition marks, and artwork against the publication or an authoritative catalog. Keep the embedded cover if no suitable image can be verified.
3. Record each local candidate in a JSON array with `source` (`weread` or `search`), `isbn`, `catalog` (HTTPS), `image` (local path), and `edition_verified` (true after visual verification). The selector uses Swift and Image I/O to decode single-frame JPEG and PNG candidates. It requires a native short side of at least 1,400 pixels, a maximum of 5.6 million pixels, and at most 16 MiB per image. Avoid upscaling, watermarks, mockups, and mismatched editions.

```sh
.venv/bin/python -m scripts.epub_workflow cover-plan --replace --isbn "$isbn" --evidence covers.json
.venv/bin/python -m scripts.epub_workflow replace-cover baseline.epub candidate.epub \
  --isbn "$isbn" --evidence covers.json --reports cover-reports
```

When the plan returns `search`, perform step 2 and rerun it with the verified search candidates. The replacement command checks the requested ISBN against the target OPF `dc:identifier` values. When the package lacks an edition ISBN, append `--copyright-member OEBPS/copyright.xhtml` with the actual XHTML spine path. That page must contain a matching, unambiguous ISBN. A source-edition ISBN in `dc:source` alone cannot establish the target edition. Resolve conflicting ISBNs before proceeding.

The replacement command updates the declared embedded cover and checks that it matches the existing media type. For a format change, update the manifest and cover XHTML, preserve resources referenced elsewhere, and verify reading order and conformance. Follow the [Apple Books image requirements](validation.md#apple-books).
