# EPUB metadata

## Verify metadata

Use the publication or an authoritative catalog to verify titles, contributors, publisher, date, language, series, and ISBN. Preserve edition identifiers, the EPUB 2 NCX UID, attributes, refinements, rights, and attribution. A verified print ISBN can go in `dc:source` when the digital edition has none.

For an EPUB 3 edit, update one unrefined `dcterms:modified` timestamp in UTC (`YYYY-MM-DDThh:mm:ssZ`). Add it if absent. Ask for authorization before resolving duplicate entries or ambiguous metadata.

## Inspect metadata

For untrusted books, check the container with `check_zip()` and inspect the OPF with `package_paths()` and the [bounded XML helpers](validation.md#safety-helpers). Use epublib only with the [parser safeguards](editing.md#parser-safety).

```python
from epublib import EPUB

with EPUB("candidate.epub", generator_tag=False) as book:
    print(book.metadata.title, book.metadata.language, book.metadata.identifier)
```

Use `book.write()` when structural work permits reserializing the package. Use member replacement for targeted OPF or cover edits.

## Edit a title

Use this example for one EPUB 3 package with at most one title. For multiple titles, identify the intended title through OPF refinements and confirm it with the user. For a substantive EPUB 2 edit, [migrate first](editing.md#migrate-epub-2).

Pass an unused staged path to `out`. The helper returns `False` for a matching title and `True` after a verified edit. Follow the [delivery checks](validation.md#candidate-files-and-delivery) before delivering the candidate.

```python
import sys
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile
from lxml import etree

sys.path.insert(0, "/abs/path/to/bookrefine/scripts")
import epub_safe


def edit_title(src: Path, out: Path, verified_title: str) -> bool:
    with src.open("rb") as stream, ZipFile(stream) as zf:
        names = epub_safe.check_zip(zf, stream)
        if protected := epub_safe.protection_entries(names):
            raise ValueError(f"Protected publication: {protected}")
        rootfiles = epub_safe.package_paths(zf)
        if len(rootfiles) != 1:
            raise ValueError(f"Expected one OPF package; verify the intended package: {rootfiles}")
        opf_member = rootfiles[0]
        opf_tree = epub_safe.parse_xml(epub_safe.read_xml_member(zf, opf_member))

    opf_root = opf_tree.getroot()
    meta = opf_root.find(f"{{{epub_safe.OPF}}}metadata")
    if meta is None:
        raise ValueError("Missing <metadata> element in OPF")

    title_tag = "{http://purl.org/dc/elements/1.1/}title"
    titles = meta.findall(title_tag)
    if len(titles) > 1:
        raise ValueError("Multiple dc:title entries; use OPF refinements to identify the intended title")
    title = titles[0] if titles else None
    if title is not None and title.text == verified_title:
        return False
    if opf_root.get("version") != "3.0":
        raise ValueError("Confirm EPUB 3 before applying this edit")

    modified_tag = f"{{{epub_safe.OPF}}}meta"
    modified = [m for m in meta.findall(f"{modified_tag}[@property='dcterms:modified']") if "refines" not in m.attrib]
    if len(modified) > 1:
        raise ValueError("Multiple unrefined dcterms:modified entries; resolve with user authorization")
    if title is None:
        title = etree.SubElement(meta, title_tag)
    title.text = verified_title
    timestamp = modified[0] if modified else etree.SubElement(meta, modified_tag, property="dcterms:modified")
    timestamp.text = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    epub_safe.replace_members(src, out, {opf_member: etree.tostring(opf_tree, xml_declaration=True, encoding="utf-8")})
    epub_safe.compare_epubs(src, out, expected_changed={opf_member}, preserve_spine=True)
    return True
```

## Replace a cover

Verify the edition, media type, and image dimensions. To replace the current cover, update the existing member. For a new asset, update the manifest and cover XHTML, check for duplicate `cover-image` properties, and preserve resources referenced elsewhere. Verify reading order and conformance. Follow the [Apple Books image requirements](validation.md#apple-books) when applicable.
