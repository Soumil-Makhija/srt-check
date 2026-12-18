"""Command-line reporting for SRT subtitle checks."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from typing import Sequence

from .core import check_file


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="srt-check",
        description="Check UTF-8 SRT subtitles for numbering and timing problems.",
        epilog="Exit codes: 0 clean, 1 subtitle issues, 2 input or usage error.",
    )
    parser.add_argument("paths", nargs="+", metavar="PATH", help="SRT files to check")
    parser.add_argument(
        "--json", dest="json_output", action="store_true", help="write one JSON report"
    )
    parser.add_argument(
        "--allow-overlap",
        action="store_true",
        help="allow overlapping cues; retain every other check",
    )
    args = parser.parse_args(argv)

    files: list[dict] = []
    for name in args.paths:
        try:
            report = check_file(Path(name))
        except (OSError, ValueError) as error:
            files.append(
                {"path": name, "blocks": None, "cues": None, "issues": [], "error": str(error)}
            )
            continue
        issues = [
            asdict(issue)
            for issue in report.issues
            if not (args.allow_overlap and issue.code == "overlap")
        ]
        files.append(
            {
                "path": name,
                "blocks": report.blocks,
                "cues": report.cues,
                "issues": issues,
                "error": None,
            }
        )

    has_errors = any(item["error"] is not None for item in files)
    has_issues = any(item["issues"] for item in files)
    if args.json_output:
        print(json.dumps({"schema_version": 1, "files": files, "ok": not (has_errors or has_issues)}))
    else:
        for item in files:
            if item["error"] is not None:
                print(f"{item['path']}: error: {item['error']}", file=sys.stderr)
                continue
            for issue in item["issues"]:
                print(f"{item['path']}:{issue['line']}: {issue['code']}: {issue['message']}")
            print(f"{item['path']}: {item['cues']} cue(s), {len(item['issues'])} issue(s)")
        print(
            f"Checked {len(files)} file(s): "
            f"{sum(len(item['issues']) for item in files)} issue(s), "
            f"{sum(item['error'] is not None for item in files)} input error(s)"
        )
    return 2 if has_errors else 1 if has_issues else 0
