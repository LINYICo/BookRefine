"""Shared OPF manifest and reading-order index."""

from dataclasses import dataclass

from lxml import etree

OPF = "http://www.idpf.org/2007/opf"


@dataclass(frozen=True, slots=True)
class ManifestEntry:
    identifier: str
    href: str
    media_type: str
    properties: frozenset[str]
    element: etree._Element


class PackageIndex:
    """Index the current package tree; recreate after structural mutations."""

    def __init__(self, root: etree._Element):
        manifest = root.find(f"{{{OPF}}}manifest")
        spine = root.find(f"{{{OPF}}}spine")
        if manifest is None or spine is None:
            raise ValueError("Missing OPF manifest or spine")
        self.manifest = manifest
        self.spine = spine
        self.by_id: dict[str, ManifestEntry] = {}
        for element in manifest.findall(f"{{{OPF}}}item"):
            identifier = element.get("id", "")
            if not identifier:
                raise ValueError("Missing OPF manifest identifier")
            if identifier in self.by_id:
                raise ValueError(f"Duplicate OPF manifest id: {identifier!r}")
            self.by_id[identifier] = ManifestEntry(
                identifier,
                element.get("href", ""),
                element.get("media-type", ""),
                frozenset(element.get("properties", "").split()),
                element,
            )
        self.items = tuple(self.by_id.values())
        self.refs = tuple(spine.findall(f"{{{OPF}}}itemref"))

    def with_property(self, name: str) -> list[ManifestEntry]:
        return [item for item in self.items if name in item.properties]
