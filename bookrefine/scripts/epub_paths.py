"""Portable EPUB staging path checks."""

from unicodedata import normalize


def check_portable_paths(names: set[str]) -> None:
    """Reject ambiguous spellings, including implicit directory prefixes."""
    spellings: dict[tuple[str, ...], tuple[str, ...]] = {}
    for name in sorted(names):
        parts = tuple(name.removesuffix("/").split("/"))
        key = tuple(normalize("NFD", part.casefold()) for part in parts)
        for length in range(1, len(parts) + 1):
            prefix = parts[:length]
            previous = spellings.setdefault(key[:length], prefix)
            if previous != prefix:
                raise ValueError(f"ZIP filesystem path conflict: {'/'.join(previous)} and {'/'.join(prefix)}")
