"""Portable EPUB staging and destination checks."""

import os
from pathlib import Path
from unicodedata import normalize


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _ensure_distinct_destination(source: Path, destination: Path, label: str) -> None:
    """Reject any output, report, or log path that resolves or links to the source file."""
    src_resolved = source.resolve()
    dst_resolved = destination.resolve()
    _require(dst_resolved != src_resolved, f"{label} path must not overwrite the source EPUB: {destination}")
    if destination.exists():
        _require(
            not os.path.samefile(source, destination),
            f"{label} path refers to the same file as the source EPUB: {destination}",
        )


class _PathNode:
    def __init__(self, spelling: str):
        self.spelling = spelling
        self.children: dict[str, _PathNode] = {}


def check_portable_paths(names: set[str]) -> None:
    """Reject ambiguous spellings, including implicit directory prefixes."""
    root = _PathNode("")
    for name in sorted(names):
        node = root
        for part in name.removesuffix("/").split("/"):
            key = normalize("NFD", part.casefold())
            child = node.children.get(key)
            if child is None:
                child = _PathNode(part)
                node.children[key] = child
            elif child.spelling != part:
                raise ValueError(f"ZIP filesystem path conflict: {name}")
            node = child
