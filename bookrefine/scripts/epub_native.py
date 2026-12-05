"""Versioned request and result protocol for native EPUB checks."""

import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, NotRequired, TypedDict, TypeGuard, cast, overload

from .cli_support import CommandError
from .native import native_binary
from .process_support import process_environment

PREVIEW_PROTOCOL_VERSION = 1
VIEWPORT_WIDTHS = (390, 900)
VIEWPORT_HEIGHT = 780
MAX_RESOURCE_BYTES = 16 * 1024**2
MAX_REPORT_BYTES = 16 * 1024**2


class RasterReport(TypedDict):
    member: str
    status: Literal["ok", "invalid_image", "image_limit"]
    dimensions: NotRequired[list[int]]
    frame_count: NotRequired[int]


class ImageMeasurement(TypedDict):
    loaded: bool
    width: int
    height: int


class LayoutReport(TypedDict):
    member: str
    width: int
    incomplete: NotRequired[bool]
    viewport_width: NotRequired[int]
    content_width: NotRequired[int]
    viewport_height: NotRequired[int]
    content_height: NotRequired[int]
    viewport_escapes: NotRequired[bool]
    images: NotRequired[list[ImageMeasurement]]
    overflow: NotRequired[bool]
    missing_images: NotRequired[int]


def valid_size(value: object) -> TypeGuard[int]:
    return type(value) is int and value >= 0


def validate_native_report(mode: str, records: object, types: dict[str, str], members: tuple[str, ...]) -> None:
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ValueError("Native EPUB report must contain an array of result objects")
    if mode not in ("layout", "raster"):
        raise ValueError("Invalid native preview mode")
    if mode == "raster":
        if len(records) != len(types):
            raise ValueError("Native image report does not match the requested resources")
        remaining = set(types)
        covers = set(members)
        for row in records:
            member, status = row.get("member"), row.get("status")
            if not isinstance(member, str) or member not in remaining:
                raise ValueError("Native image report does not match the requested resources")
            remaining.remove(member)
            if status not in ("ok", "invalid_image", "image_limit"):
                raise ValueError("Invalid native image status")
            if status == "ok":
                dimensions = row.get("dimensions")
                count = row.get("frame_count")
                pixel_limit = 40_000_000 if member in covers else 5_600_000
                if (
                    not isinstance(dimensions, list)
                    or len(dimensions) != 2
                    or not all(type(v) is int and v > 0 for v in dimensions)
                    or dimensions[0] * dimensions[1] > pixel_limit
                    or type(count) is not int
                    or not 1 <= count <= 60
                ):
                    raise ValueError("Invalid native image measurement")
        return
    if len(records) != len(members) * len(VIEWPORT_WIDTHS):
        raise ValueError("Native layout report does not match the requested pages")
    expected = ((member, width) for member in members for width in VIEWPORT_WIDTHS)
    for row, requested in zip(records, expected, strict=True):
        if (row.get("member"), row.get("width")) != requested or type(row.get("width")) is not int:
            raise ValueError("Native layout report does not match the requested pages")
        if "incomplete" in row and type(row["incomplete"]) is not bool:
            raise ValueError("Invalid native layout status")
        if row.get("incomplete") is True:
            continue
        if (
            not all(
                valid_size(row.get(key))
                for key in ("viewport_width", "content_width", "viewport_height", "content_height")
            )
            or row["viewport_width"] == 0
            or row["viewport_height"] != VIEWPORT_HEIGHT
            or row["viewport_width"] > row["width"]
            or type(row.get("viewport_escapes")) is not bool
            or not isinstance(row.get("images"), list)
            or len(row["images"]) > 512
            or any(
                not isinstance(image, dict)
                or type(image.get("loaded")) is not bool
                or not valid_size(image.get("width"))
                or not valid_size(image.get("height"))
                for image in row["images"]
            )
        ):
            raise ValueError("Invalid native layout measurement")


@overload
def run_native(mode: Literal["raster"], stage: Path, types: dict[str, str], *members: str) -> list[RasterReport]: ...


@overload
def run_native(mode: Literal["layout"], stage: Path, types: dict[str, str], *members: str) -> list[LayoutReport]: ...


def run_native(
    mode: Literal["raster", "layout"], stage: Path, types: dict[str, str], *members: str
) -> list[RasterReport] | list[LayoutReport]:
    if mode not in ("layout", "raster"):
        raise ValueError("Invalid native preview mode")
    selected = set(members)
    if len(selected) != len(members) or not selected <= types.keys():
        raise ValueError("Native preview members must be distinct declared resources")
    if not types or (mode == "layout" and not members):
        return []
    if mode == "layout" and any(types[member] != "application/xhtml+xml" for member in members):
        raise ValueError("Native layout requires XHTML resources")
    script = Path(__file__).with_name("epub_preview.swift")
    with TemporaryDirectory(prefix="bookrefine-native-") as folder:
        manifest = Path(folder) / "request.json"
        report = Path(folder) / "result.json"
        request: dict[str, object] = {
            "version": PREVIEW_PROTOCOL_VERSION,
            "mode": mode,
            "types": types,
            "members": members,
        }
        if mode == "layout":
            request["viewport"] = {"widths": VIEWPORT_WIDTHS, "height": VIEWPORT_HEIGHT}
        manifest.write_text(json.dumps(request), encoding="utf-8")
        try:
            subprocess.run(
                [str(native_binary(script)), str(stage), str(manifest), str(report)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=process_environment(),
                timeout=240,
            )
            with report.open("rb") as result:
                data = result.read(MAX_REPORT_BYTES + 1)
            if len(data) > MAX_REPORT_BYTES:
                raise ValueError("Native EPUB report exceeds the size limit")
            records = json.loads(data)
            validate_native_report(mode, records, types, members)
            return cast("list[RasterReport] | list[LayoutReport]", records)
        except CommandError:
            raise
        except (OSError, subprocess.SubprocessError, ValueError, RecursionError) as error:
            raise CommandError(
                "Native checks did not complete. Verify the macOS Swift toolchain and input files.",
                "NATIVE_FAILED",
            ) from error
