import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from lxml import etree

from .epub_migrate import migrate_epub2
from .epub_review import check_layout, edit_metadata, replace_cover
from .epub_safe import checked_epub, sha256_file, single_package


def edit_book(source: Path, output: Path, reports: Path, operation: Callable[[Path, Path, Path], dict]) -> dict:
    if output.suffix.lower() != ".epub" or output.exists(follow_symlinks=False):
        raise ValueError("Choose an unused .epub destination")
    with checked_epub(source) as archive:
        version = single_package(archive)[1].get("version")
    if version == "3.0":
        return operation(source, output, reports)
    if version != "2.0":
        raise ValueError("Unsupported EPUB version")
    digest = sha256_file(source)
    with TemporaryDirectory(prefix=".bookrefine-migrate-", dir=output.parent) as folder:
        baseline = Path(folder) / "baseline.epub"
        candidate = Path(folder) / "candidate.epub"
        migrate_epub2(source, baseline, reports / "migration")
        result = operation(baseline, candidate, reports / "edit")
        if sha256_file(source) != digest:
            raise ValueError("Source EPUB changed during editing")
        output.hardlink_to(baseline if result["action"] == "keep" else candidate)
    return {
        **result,
        "action": "migrate" if result["action"] == "keep" else result["action"],
        "migrated": True,
        "output": str(output),
    }


def layout_book(source: Path, members: list[str]) -> dict:
    with checked_epub(source) as archive:
        version = single_package(archive)[1].get("version")
    if version == "3.0":
        return check_layout(source, members)
    if version != "2.0":
        raise ValueError("Unsupported EPUB version")
    with TemporaryDirectory(prefix="bookrefine-layout-migration-") as folder:
        baseline = Path(folder) / "baseline.epub"
        migrate_epub2(source, baseline, Path(folder) / "reports")
        return {**check_layout(baseline, members), "migrated_for_preview": True}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="epub-workflow")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("migrate", "replace-cover", "metadata"):
        edit = commands.add_parser(name)
        edit.add_argument("source", type=Path)
        edit.add_argument("output", type=Path)
        edit.add_argument("--reports", type=Path, required=True)
        if name != "migrate":
            edit.add_argument("--allow-existing-diagnostics", action="store_true")
        if name == "replace-cover":
            edit.add_argument("--image", type=Path, required=True)
        elif name == "metadata":
            for field in ("title", "creator", "language", "publisher", "description", "date"):
                edit.add_argument(f"--{field}")
    layout = commands.add_parser("layout")
    layout.add_argument("source", type=Path)
    layout.add_argument("--member", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        if args.command == "migrate":
            result = migrate_epub2(args.source, args.output, args.reports)
        elif args.command == "layout":
            result = layout_book(args.source, args.member)
        elif args.command == "replace-cover":
            result = edit_book(
                args.source,
                args.output,
                args.reports,
                lambda source, output, reports: replace_cover(
                    source, output, reports, args.image, allow_existing_diagnostics=args.allow_existing_diagnostics
                ),
            )
        else:
            fields = {
                name: getattr(args, name)
                for name in ("title", "creator", "language", "publisher", "description", "date")
                if getattr(args, name) is not None
            }
            result = edit_book(
                args.source,
                args.output,
                args.reports,
                lambda source, output, reports: edit_metadata(
                    source, output, reports, fields, allow_existing_diagnostics=args.allow_existing_diagnostics
                ),
            )
    except (ValueError, OSError, BadZipFile, KeyError, TypeError, etree.XMLSyntaxError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return int(args.command == "layout" and result["status"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
