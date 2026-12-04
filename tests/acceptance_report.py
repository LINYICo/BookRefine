"""Write provenance for a successful local release acceptance."""

import argparse
import json
from datetime import UTC, datetime
from hashlib import file_digest
from pathlib import Path
from xml.etree import ElementTree


def summarize_tests(path: Path) -> dict:
    cases = list(ElementTree.parse(path).getroot().iter("testcase"))
    if not cases:
        raise ValueError("Acceptance requires recorded test cases")
    skipped = []
    failed = 0
    errors = 0
    for case in cases:
        if case.find("skipped") is not None:
            skipped.append(f"{case.get('classname')}::{case.get('name')}")
        failed += case.find("failure") is not None
        errors += case.find("error") is not None
    if failed or errors:
        raise ValueError("Cannot publish acceptance for failed tests")
    if len(skipped) == len(cases):
        raise ValueError("Acceptance requires at least one passing test")
    return {
        "total": len(cases),
        "passed": len(cases) - len(skipped),
        "failed": failed,
        "errors": errors,
        "skipped": len(skipped),
        "skipped_tests": skipped,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--source-type", required=True, choices=("commit", "tree"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--environment", required=True, type=Path)
    parser.add_argument("--junit", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--audit", required=True, choices=("0", "1"))
    args = parser.parse_args()
    with args.archive.open("rb") as archive:
        digest = file_digest(archive, "sha256").hexdigest()
    result = {
        "schema_version": 1,
        "status": "pass",
        "completed_at": datetime.now(UTC).isoformat(),
        "source": args.source,
        "source_type": args.source_type,
        "version": args.version,
        "archive_sha256": digest,
        "environment": args.environment.read_text(encoding="utf-8").splitlines(),
        "checks": {
            "ruff_lint": "pass",
            "ruff_format": "pass",
            "ty": "pass",
            "swift_typecheck": "pass",
            "dependency_consistency": "pass",
            "security_audit": "pass" if args.audit == "1" else "not_run",
        },
        "tests": summarize_tests(args.junit),
    }
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
