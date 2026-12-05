"""Shared OPF manifest and reading-order index."""

from dataclasses import dataclass

from lxml import etree

OPF = "http://www.idpf.org/2007/opf"
METADATA_FIELDS = ("title", "creator", "language", "publisher", "description", "date")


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
        manifests = root.findall(f"{{{OPF}}}manifest")
        spines = root.findall(f"{{{OPF}}}spine")
        if len(manifests) != 1 or len(spines) != 1:
            raise ValueError("Expected one OPF manifest and spine")
        self.manifest, self.spine = manifests[0], spines[0]
        self.fixed_default = (
            root.findtext(f"{{{OPF}}}metadata/{{{OPF}}}meta[@property='rendition:layout']") or ""
        ).strip() == "pre-paginated"
        self.by_id: dict[str, ManifestEntry] = {}
        for element in self.manifest.iterchildren(f"{{{OPF}}}item"):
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
        self.refs = tuple(self.spine.iterchildren(f"{{{OPF}}}itemref"))

    def with_property(self, name: str) -> list[ManifestEntry]:
        return [item for item in self.items if name in item.properties]

    def fixed_layout(self, ref: etree._Element) -> bool:
        properties = ref.get("properties", "").split()
        return "rendition:layout-pre-paginated" in properties or (
            self.fixed_default and "rendition:layout-reflowable" not in properties
        )
