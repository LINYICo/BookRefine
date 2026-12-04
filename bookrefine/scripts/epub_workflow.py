import json
import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile
from zlib import error as DecompressionError

from lxml import etree

from .cli_support import ArgumentParser, print_error
from .epub_edit import METADATA_FIELDS, edit_metadata, replace_cover
from .epub_migrate import migrate_epub2
from .epub_paths import file_identity
from .epub_review import check_layout
from .epub_safe import CheckedPackage, checked_package, validation_session, verify_file


def edit_book(
    source: Path, output: Path, reports: Path, operation: Callable[[Path | CheckedPackage, Path, Path], dict]
) -> dict:
    if output.suffix.lower() != ".epub" or output.exists(follow_symlinks=False):
        raise ValueError("Choose an unused .epub destination")
    initial = file_identity(source.stat())
    with validation_session(), checked_package(source, editing=True) as book:
        version = book.root.get("version")
        if version == "3.0":
            return operation(book, output, reports)
        if version != "2.0":
            raise ValueError("Unsupported EPUB version")
        with TemporaryDirectory(prefix=".bookrefine-migrate-", dir=output.parent) as folder:
            baseline = Path(folder) / "baseline.epub"
            candidate = Path(folder) / "candidate.epub"
            migration = migrate_epub2(book, baseline, reports / "migration")
            result = operation(baseline, candidate, reports / "edit")
            assert book.digest is not None
            verify_file(source, book.digest, "Source EPUB changed during editing", identity=initial)
            final = baseline if result["action"] == "keep" else candidate
            final_digest = (
                migration["candidate_sha256"] if result["action"] == "keep" else result.get("candidate_sha256")
            )
            if not isinstance(final_digest, str):
                raise ValueError("Missing candidate digest")
            verify_file(final, final_digest, "Candidate EPUB changed after validation")
            output.hardlink_to(final)
    return {
        **result,
        "action": "migrate" if result["action"] == "keep" else result["action"],
        "migrated": True,
        "output": str(output),
        "candidate_sha256": final_digest,
    }


def layout_book(source: Path, members: list[str]) -> dict:
    initial = file_identity(source.stat())
    with checked_package(source) as book:
        version = book.root.get("version")
        if version == "3.0":
            return check_layout(book, members)
        if version != "2.0":
            raise ValueError("Unsupported EPUB version")
        with TemporaryDirectory(prefix="bookrefine-layout-migration-") as folder:
            baseline = Path(folder) / "baseline.epub"
            migration = migrate_epub2(book, baseline, Path(folder) / "reports")
            baseline_identity = file_identity(baseline.stat())
            result = check_layout(baseline, members)
            assert book.digest is not None
            verify_file(source, book.digest, "Source EPUB changed during layout checks", identity=initial)
            verify_file(
                baseline, migration["candidate_sha256"], "Preview baseline changed during layout checks",
                identity=baseline_identity,
            )
            return {**result, "migrated_for_preview": True}


def main(argv=None):
    parser = ArgumentParser(prog="epub-workflow")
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
            for field in METADATA_FIELDS:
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
        else:
            operation = (
                partial(replace_cover, image=args.image, allow_existing_diagnostics=args.allow_existing_diagnostics)
                if args.command == "replace-cover"
                else partial(
                    edit_metadata,
                    fields={name: value for name in METADATA_FIELDS if (value := getattr(args, name)) is not None},
                    allow_existing_diagnostics=args.allow_existing_diagnostics,
                )
            )
            result = edit_book(args.source, args.output, args.reports, operation)
    except (
        ValueError,
        OSError,
        BadZipFile,
        EOFError,
        DecompressionError,
        NotImplementedError,
        KeyError,
        TypeError,
        etree.XMLSyntaxError,
    ) as error:
        print_error(error)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return int(args.command == "layout" and result["status"] != "pass")


if __name__ == "__main__":
    sys.exit(main())
