"""Portable EPUB staging and destination checks."""

import os
from functools import lru_cache
from pathlib import Path
from unicodedata import normalize

from .cli_support import CommandError


def _unused_name(stem: str, used: set[str], suffix: str = "") -> str:
    candidate = stem + suffix
    index = 0
    while candidate in used:
        index += 1
        candidate = f"{stem}-{index}{suffix}"
    return candidate


def _require(condition: bool, message: str, *, code: str | None = None) -> None:
    if not condition:
        if code is not None:
            raise CommandError(message, code)
        raise ValueError(message)


def _ensure_distinct_destination(source: Path, destination: Path, label: str) -> None:
    """Reject any output, report, or log path that resolves or links to the source file."""
    src_resolved = source.resolve()
    dst_resolved = destination.resolve()
    _require(
        dst_resolved != src_resolved,
        f"{label} path must not overwrite the source EPUB: {destination}",
        code="OUTPUT_CONFLICT",
    )
    if destination.exists():
        _require(
            not os.path.samefile(source, destination),
            f"{label} path refers to the same file as the source EPUB: {destination}",
            code="OUTPUT_CONFLICT",
        )


def check_epub_output(output: Path) -> None:
    _require(output.suffix.lower() == ".epub", "Output must have an .epub extension", code="INVALID_ARGUMENTS")
    _require(
        not output.exists(follow_symlinks=False),
        "Output file already exists; never overwrite an existing file",
        code="OUTPUT_CONFLICT",
    )


type FileIdentity = tuple[int, int, int, int, int]


def file_identity(info: os.stat_result) -> FileIdentity:
    """Compare file identity and change timestamps without reading its contents."""
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class _PathNode:
    __slots__ = ("spelling", "children", "is_file")

    def __init__(self, spelling: str):
        self.spelling = spelling
        self.children: dict[str, _PathNode] = {}
        self.is_file = False


def check_portable_paths(names: set[str]) -> None:
    """Reject case, normalization, and file/directory conflicts in one prefix pass."""

    @lru_cache(maxsize=4096)
    def normalized(part: str) -> str:
        return normalize("NFD", normalize("NFD", part).casefold())

    root = _PathNode("")
    for name in sorted(names):
        node = root
        for part in name.removesuffix("/").split("/"):
            if node.is_file:
                raise ValueError(f"ZIP file and directory conflict: {name}")
            key = normalized(part)
            child = node.children.get(key)
            if child is None:
                child = _PathNode(part)
                node.children[key] = child
            elif child.spelling != part:
                raise ValueError(f"ZIP filesystem path conflict: {name}")
            node = child
        if name.endswith("/"):
            if node.is_file:
                raise ValueError(f"ZIP file and directory conflict: {name}")
        else:
            if node.children:
                raise ValueError(f"ZIP file and directory conflict: {name}")
            node.is_file = True
