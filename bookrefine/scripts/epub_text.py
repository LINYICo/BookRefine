"""Reading-text fingerprints for fidelity comparisons."""

import json
import re
from collections.abc import Iterator
from functools import lru_cache
from hashlib import sha256
from itertools import chain

from lxml import etree

from .epub_paths import _require

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_IDENTIFIER_ATTRIBUTES = frozenset({"id", "{http://www.w3.org/XML/1998/namespace}id"})
_LINK_ATTRIBUTES = (
    frozenset(
        {
            "href",
            "src",
            "srcset",
            "poster",
            "{http://www.w3.org/1999/xlink}href",
            "{http://www.w3.org/XML/1998/namespace}base",
        }
    )
    | _IDENTIFIER_ATTRIBUTES
)
_XHTML_BASE = "{http://www.w3.org/1999/xhtml}base"
_XHTML_HEAD = "{http://www.w3.org/1999/xhtml}head"
_XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"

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
_WHITESPACE = re.compile(r"[ \t\r\n]+")


def _collapse(text: str) -> str:
    if "  " in text or "\t" in text or "\r" in text or "\n" in text:
        return _WHITESPACE.sub(" ", text)
    return text


def _iter_reading_text(element: etree._Element, preserve_ws: bool = False) -> Iterator[tuple[str, bool]]:
    """Yield text and its whitespace mode while preserving block boundaries."""
    _require(not isinstance(element, etree._Entity), "Unresolved entity prevents reading-text comparison")
    if not isinstance(element.tag, str):
        return
    local = element.tag.rpartition("}")[2].lower()
    is_block = local in _BLOCK_TAGS
    is_pre = preserve_ws or local in _PREFORMATTED_TAGS or element.get(XML_SPACE) == "preserve"

    if is_block:
        yield "\n", False
    if text := element.text:
        yield text if is_pre else _collapse(text), is_pre
    for child in element:
        yield from _iter_reading_text(child, preserve_ws=is_pre)
        if tail := child.tail:
            yield tail if is_pre else _collapse(tail), is_pre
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

    @lru_cache(maxsize=256)
    def scope(element: etree._Element | None) -> tuple[str, ...]:
        if element is None:
            return ()
        return tuple(
            base
            for ancestor in chain((element,), element.iterancestors())
            if (base := ancestor.get(_XML_BASE)) is not None
        )

    def record(element: etree._Element, attribute: str, value: str) -> None:
        bases = ()
        if attribute != _XML_BASE and attribute not in _IDENTIFIER_ATTRIBUTES:
            bases = scope(element.getparent())
            if (base := element.get(_XML_BASE)) is not None:
                bases = (base, *bases)
        encoded = json.dumps([element.tag, attribute, value, bases], ensure_ascii=True, separators=(",", ":"))
        digest.update(encoded.encode("ascii"))
        digest.update(b"\n")

    root = body.getparent()
    if root is not None:
        if (base := root.get(_XML_BASE)) is not None:
            record(root, _XML_BASE, base)
        head = root.find(_XHTML_HEAD)
        if head is not None:
            if (base := head.get(_XML_BASE)) is not None:
                record(head, _XML_BASE, base)
            for element in head.iter(_XHTML_BASE):
                for attribute in ("href", _XML_BASE):
                    if (value := element.get(attribute)) is not None:
                        record(element, attribute, value)
    for element in body.iter():
        _require(not isinstance(element, etree._Entity), "Unresolved entity prevents reading-link comparison")
        if not isinstance(element.tag, str) or not element.attrib:
            continue
        for attribute in sorted(_LINK_ATTRIBUTES.intersection(element.attrib)):
            value = element.get(attribute)
            if value is not None and (value or attribute not in _IDENTIFIER_ATTRIBUTES):
                record(element, attribute, value)
    return digest.hexdigest()
