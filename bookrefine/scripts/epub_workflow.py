import re
import sys
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from subprocess import SubprocessError
from tempfile import TemporaryDirectory
from zipfile import BadZipFile
from zlib import error as DecompressionError

from .cli_support import ArgumentParser, CommandError, print_error, print_result

try:
    from lxml import etree

    from .epub_package import METADATA_FIELDS, OPF, ManifestEntry, PackageIndex
    from .epub_paths import check_epub_output, file_identity
    from .epub_safe import (
        CONTAINER,
        DC,
        CheckedPackage,
        check_file_identity,
        checked_package,
        local_reference,
        required,
        tag,
        validation_session,
        verify_file,
    )
except ImportError as error:
    if __name__ != "__main__" or (error.name or "").split(".")[0] != "lxml":
        raise
    print_error(
        CommandError(
            "lxml is unavailable. Follow references/runtime.md to restore the environment.", "TOOL_UNAVAILABLE"
        ),
        "runtime",
    )
    sys.exit(1)


def edit_book(
    source: Path, output: Path, reports: Path, operation: Callable[[Path | CheckedPackage, Path, Path], dict]
) -> dict:
    check_epub_output(output)
    with checked_package(source, editing=True) as book:
        version = book.root.get("version")
        if version == "3.0":
            return operation(book, output, reports)
        if version != "2.0":
            raise CommandError("Unsupported EPUB version", "UNSUPPORTED_EPUB")
        from .epub_migrate import migrate_epub2

        with validation_session(), TemporaryDirectory(prefix=".bookrefine-migrate-", dir=output.parent) as folder:
            baseline = Path(folder) / "baseline.epub"
            candidate = Path(folder) / "candidate.epub"
            migration = migrate_epub2(book, baseline, reports / "migration")
            result = operation(baseline, candidate, reports / "edit")
            assert book.digest is not None
            verify_file(source, book.digest, "Source EPUB changed during editing", identity=book.identity)
            kept = result["action"] == "keep"
            final = baseline if kept else candidate
            verified = migration if kept else result
            final_digest = verified.get("candidate_sha256")
            if not isinstance(final_digest, str):
                raise ValueError("Missing candidate digest")
            verify_file(final, final_digest, "Candidate EPUB changed after validation")
            output.hardlink_to(final)
    return {
        **result,
        "action": "migrate" if kept else result["action"],
        "migrated": True,
        "output": str(output),
        "candidate_sha256": final_digest,
        **(
            {key: migration[key] for key in ("structure_checked", "fidelity_checks", "residual_diagnostics")}
            if kept
            else {}
        ),
    }


def layout_book(source: Path, members: list[str]) -> dict:
    from .epub_review import check_layout

    with checked_package(source) as book:
        version = book.root.get("version")
        if version == "3.0":
            return check_layout(book, members)
        if version != "2.0":
            raise CommandError("Unsupported EPUB version", "UNSUPPORTED_EPUB")
        from .epub_migrate import migrate_epub2

        with TemporaryDirectory(prefix="bookrefine-layout-migration-") as folder:
            baseline = Path(folder) / "baseline.epub"
            try:
                migration = migrate_epub2(book, baseline, Path(folder) / "reports")
            except CommandError as error:
                if error.report is not None and error.report.is_relative_to(folder):
                    error.report = None
                raise
            baseline_identity = file_identity(baseline.stat())
            result = check_layout(baseline, members)
            assert book.digest is not None
            verify_file(source, book.digest, "Source EPUB changed during layout checks", identity=book.identity)
            verify_file(
                baseline,
                migration["candidate_sha256"],
                "Preview baseline changed during layout checks",
                identity=baseline_identity,
            )
            return {**result, "migrated_for_preview": True}


def inspect_book(source: Path) -> dict:
    with checked_package(source, hash_legacy=False) as book:
        version = book.root.get("version")
        if version not in {"2.0", "3.0"}:
            raise CommandError("Unsupported EPUB version", "UNSUPPORTED_EPUB")
        index = PackageIndex(book.root)
        metadata = required(book.root, tag(OPF, "metadata"))
        issues = set()
        reserved = {book.member, CONTAINER, "mimetype"}

        def member_path(item: ManifestEntry | None) -> str | None:
            if item is None:
                return None
            try:
                target = local_reference(book.member, item.href)
                if target is None or target[1] or target[0] in reserved:
                    return None
                info = book.archive.getinfo(target[0])
            except KeyError, ValueError:
                return None
            return info.filename if info.file_size and not info.is_dir() else None

        def declared(items: Sequence[ManifestEntry | None], label: str, media_type: str | None = None) -> dict | None:
            item = items[0] if len(items) == 1 else None
            if item is not None:
                kind = item.media_type
                correct_type = kind == media_type if media_type else re.fullmatch(r"image/[a-z0-9][a-z0-9.+_-]*", kind)
                if correct_type and (member := member_path(item)) is not None:
                    return {"member": member, "media_type": kind}
            if items or media_type:
                issues.add(f"unresolved_{label}")
            return None

        if version == "2.0":
            covers = [
                index.by_id.get(node.get("content", ""))
                for node in metadata.findall(f"{tag(OPF, 'meta')}[@name='cover']")
            ]
            toc = index.spine.get("toc")
            navigation = [index.by_id.get(toc)] if toc else []
        else:
            covers = index.with_property("cover-image")
            navigation = index.with_property("nav")
            if not covers and metadata.find(f"{tag(OPF, 'meta')}[@name='cover']") is not None:
                covers = [None]

        if not covers:
            issues.add("missing_cover")

        linear = xhtml = fixed = 0
        first = None
        for ref in index.refs:
            flag = ref.get("linear", "yes")
            if flag not in {"yes", "no"}:
                raise CommandError("Invalid spine linear flag", "INVALID_EPUB")
            linear += flag == "yes"
            fixed += index.fixed_layout(ref)
            item = index.by_id.get(ref.get("idref", ""))
            if item is None or (member := member_path(item)) is None:
                issues.add("unresolved_spine")
            elif item.media_type == "application/xhtml+xml":
                xhtml += 1
                if first is None and flag == "yes":
                    first = member
            else:
                issues.add("non_xhtml_spine")
        if not index.refs:
            issues.add("empty_spine")
        summary = {
            "scope": "package",
            "version": version,
            "opf": book.member,
            "protected": False,
            "metadata": {
                name: value.strip()[:256] for name in METADATA_FIELDS if (value := metadata.findtext(tag(DC, name)))
            },
            "spine": {
                "items": len(index.refs),
                "linear": linear,
                "xhtml": xhtml,
                "fixed_layout": fixed,
                "first_linear_xhtml": first,
                "progression": index.spine.get("page-progression-direction", "default"),
            },
            "cover": declared(covers, "cover"),
            "navigation": declared(
                navigation, "navigation", "application/x-dtbncx+xml" if version == "2.0" else "application/xhtml+xml"
            ),
            "status": "incomplete" if issues else "pass",
        }
        if issues:
            summary["issues"] = sorted(issues)
        check_file_identity(source, book.identity, "Source EPUB changed during inspection")
        return summary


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
            edit.add_argument("--image", type=Path, required=True, help="Verified local JPEG or PNG cover.")
        elif name == "metadata":
            for field in METADATA_FIELDS:
                edit.add_argument(f"--{field}")
    layout = commands.add_parser("layout")
    layout.add_argument("source", type=Path)
    layout.add_argument("--member", action="append", default=[])
    commands.add_parser("inspect").add_argument("source", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "migrate":
            from .epub_migrate import migrate_epub2

            result = migrate_epub2(args.source, args.output, args.reports)
            result["output"] = str(args.output)
        elif args.command == "inspect":
            result = inspect_book(args.source)
        elif args.command == "layout":
            result = layout_book(args.source, args.member)
        else:
            from .epub_edit import edit_metadata, replace_cover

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
    except CommandError as error:
        print_error(error, args.command)
        return 1
    except OSError as error:
        code = "OUTPUT_CONFLICT" if isinstance(error, FileExistsError) else "IO_ERROR"
        if isinstance(error, FileNotFoundError) and error.filename == str(args.source):
            code = "INPUT_UNAVAILABLE"
        print_error(CommandError(str(error), code), args.command)
        return 1
    except KeyboardInterrupt:
        print_error(CommandError("Operation cancelled.", "CANCELLED"), args.command)
        return 1
    except (
        ValueError,
        BadZipFile,
        EOFError,
        DecompressionError,
        NotImplementedError,
        KeyError,
        TypeError,
        RecursionError,
        etree.XMLSyntaxError,
    ) as error:
        print_error(CommandError(str(error), "INVALID_EPUB"), args.command)
        return 1
    except SubprocessError:
        print_error(CommandError("Native checks did not complete.", "NATIVE_FAILED"), args.command)
        return 1
    status = result.setdefault("status", "unchanged" if result.get("action") == "keep" else "pass")
    print_result(result)
    return int(status in {"review", "incomplete"})


if __name__ == "__main__":
    sys.exit(main())
