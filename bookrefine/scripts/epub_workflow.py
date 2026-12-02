import argparse
import json
import sys
from pathlib import Path
from zipfile import BadZipFile

from lxml import etree

from .epub_migrate import migrate_epub2
from .epub_review import check_layout, cover_plan, metadata_review, replace_cover, review_ads


def load_json(path: Path):
    if not path.is_file():
        raise ValueError("Use a regular JSON evidence file")
    limit = 8 * 1024**2
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("JSON evidence exceeds the 8 MiB limit")
    return json.loads(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="epub-workflow")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("migrate", "replace-cover"):
        edit = commands.add_parser(name)
        edit.add_argument("source", type=Path)
        edit.add_argument("output", type=Path)
        edit.add_argument("--reports", type=Path, required=True)
        if name == "replace-cover":
            edit.add_argument("--isbn", required=True)
            edit.add_argument("--evidence", type=Path, required=True)
            edit.add_argument("--copyright-member", help="Verified XHTML copyright page inside the target EPUB")
    layout = commands.add_parser("layout")
    layout.add_argument("source", type=Path)
    layout.add_argument("--member", action="append", default=[])
    ads = commands.add_parser("ads")
    ads.add_argument("source", type=Path)
    ads.add_argument("--qr", action="store_true")
    covers = commands.add_parser("cover-plan")
    covers.add_argument("--isbn")
    covers.add_argument("--evidence", type=Path)
    covers.add_argument("--replace", action="store_true")
    metadata = commands.add_parser("metadata")
    metadata.add_argument("--isbn", required=True)
    metadata.add_argument("--weread", type=Path)
    metadata.add_argument("--publication", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "migrate":
            result = migrate_epub2(args.source, args.output, args.reports)
        elif args.command == "layout":
            result = check_layout(args.source, args.member)
        elif args.command == "ads":
            result = review_ads(args.source, qr=args.qr)
        elif args.command == "metadata":
            weread = load_json(args.weread) if args.weread else {}
            publication = load_json(args.publication) if args.publication else {}
            if not all(isinstance(record, dict) for record in (weread, publication)):
                raise ValueError("Metadata records must be JSON objects")
            if not (weread or publication):
                raise ValueError("Supply at least one verified metadata record")
            result = metadata_review(args.isbn, weread, publication)
        elif args.command == "cover-plan" and not args.replace:
            result = cover_plan("", [], replace=False)
        else:
            candidates = load_json(args.evidence) if args.evidence else []
            if not isinstance(candidates, list) or any(not isinstance(entry, dict) for entry in candidates):
                raise ValueError("Cover evidence must be a JSON list of candidate objects")
            if args.command == "replace-cover":
                result = replace_cover(
                    args.source,
                    args.output,
                    args.reports,
                    args.isbn,
                    candidates,
                    copyright_member=args.copyright_member,
                )
            else:
                result = cover_plan(args.isbn or "", candidates, replace=True)
    except (ValueError, OSError, BadZipFile, KeyError, TypeError, etree.XMLSyntaxError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    if args.command == "layout" and result["status"] != "pass":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
