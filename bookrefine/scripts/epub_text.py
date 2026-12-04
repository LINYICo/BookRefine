"""Reading-text fingerprints for fidelity comparisons."""

import json
import re
from collections.abc import Iterator
from hashlib import sha256

from lxml import etree

from .epub_paths import _require

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_LINK_ATTRIBUTES = frozenset({"id", "href", "src", "{http://www.w3.org/1999/xlink}href"})

_BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)
_PREFORMATTED_TAGS = frozenset({"pre", "code", "textarea"})


def _iter_reading_text(element: etree._Element, preserve_ws: bool = False) -> Iterator[tuple[str, bool]]:
    """Yield text and its whitespace mode while preserving block boundaries."""
    _require(not isinstance(element, etree._Entity), "Unresolved entity prevents reading-text comparison")
    if not isinstance(element.tag, str):
        return
    local = etree.QName(element).localname.lower()
    is_block = local in _BLOCK_TAGS
    is_pre = preserve_ws or local in _PREFORMATTED_TAGS or element.get(XML_SPACE) == "preserve"

    if is_block:
        yield "\n", False
    if element.text:
        text = element.text if is_pre else re.sub(r"[ \t\r\n]+", " ", element.text)
        yield text, is_pre
    for child in element:
        yield from _iter_reading_text(child, preserve_ws=is_pre)
        if child.tail:
            tail = child.tail if is_pre else re.sub(r"[ \t\r\n]+", " ", child.tail)
            yield tail, is_pre
    if is_block:
        yield "\n", False


def _hash_reading_text(body: etree._Element) -> str:
    digest = sha256()
    buf: list[str] = []
    written = False

    def append(part: str) -> None:
        nonlocal written
        if written:
            digest.update(b"\n")
        digest.update(part.encode("utf-8"))
        written = True

    def flush() -> None:
        if buf:
            part = "".join(buf).strip(" ")
            if part:
                append(part)
            buf.clear()

    for text, is_pre in _iter_reading_text(body):
        if is_pre:
            flush()
            append(f"\x1f{text}\x1f")
        elif text == "\n":
            flush()
        else:
            buf.append(text)
    flush()
    return digest.hexdigest()


def _hash_reading_links(body: etree._Element) -> str:
    """Hash ordered link records without retaining all attributes in memory."""
    digest = sha256()
    for element in body.iter():
        _require(not isinstance(element, etree._Entity), "Unresolved entity prevents reading-link comparison")
        for attribute in sorted(_LINK_ATTRIBUTES.intersection(element.attrib)):
            value = element.get(attribute)
            if value:
                record = json.dumps([element.tag, attribute, value], ensure_ascii=True, separators=(",", ":"))
                digest.update(record.encode("ascii"))
                digest.update(b"\n")
    return digest.hexdigest()
