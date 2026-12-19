"""Command line interface."""

import argparse
import os
import sqlite3
import sys
from typing import List, Optional

from crashcat.releases import release_key
from crashcat.store import Store
from crashcat.tracker import FileSummary, Issue, Tracker

DEFAULT_DB = "crashcat.db"
ID_PREFIX = "ISS-"
TITLE_WIDTH = 90


def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "reset":
            Store.delete(args.db)
            print("State cleared. The next file will be treated as the first.")
            return 0
        store = Store(args.db)
        try:
            return args.run(Tracker(store), args)
        finally:
            store.close()
    except BrokenPipeError:  # output piped into something like `head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (OSError, sqlite3.DatabaseError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="crashcat", description="Group crash reports into issues.")
    parser.add_argument("--db", default=DEFAULT_DB, help=f"state file (default: {DEFAULT_DB})")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest", help="process weekly files, in the order given")
    ingest.add_argument("files", nargs="+", metavar="FILE")
    ingest.add_argument("--details", action="store_true", help="print every issue in full, with its stack trace")
    ingest.set_defaults(run=_ingest)

    issues = commands.add_parser("issues", help="list issues, most important first")
    issues.add_argument("--details", action="store_true", help="print every issue in full, with its stack trace")
    issues.set_defaults(run=_issues)

    show = commands.add_parser("show", help="show one issue with an example stack trace")
    show.add_argument("issue", type=_issue_id)
    show.set_defaults(run=_show)

    reports = commands.add_parser("reports", help="list all reports of one issue")
    reports.add_argument("issue", type=_issue_id)
    reports.add_argument("--full", action="store_true", help="include every stack trace")
    reports.set_defaults(run=_reports)

    commands.add_parser("reset", help="forget every file processed so far")
    return parser


def _issue_id(text: str) -> int:
    number = text.upper().replace(ID_PREFIX, "", 1)
    if not number.isdigit():
        raise argparse.ArgumentTypeError(f"{text!r} is not an issue ID like {ID_PREFIX}7")
    return int(number)


def _ingest(tracker: Tracker, args) -> int:
    for path in args.files:
        summary = tracker.ingest(path)
        _print_summary(summary)
        _print_issues(tracker, args.details)
        print()
    return 0


def _issues(tracker: Tracker, args) -> int:
    _print_issues(tracker, args.details)
    return 0


def _show(tracker: Tracker, args) -> int:
    issue = tracker.issue(args.issue)
    if issue is None:
        return _no_such_issue(args.issue)
    _print_details(tracker, issue)
    print("\nHow its reports were grouped:")
    for row in tracker.store.issue_fingerprints(issue.id):
        releases = ", ".join(sorted(row["releases"].split(","), key=release_key))
        print(f"  {row['reports']:>6} reports  [{releases}]  {row['reason']}")
    return 0


def _reports(tracker: Tracker, args) -> int:
    if tracker.issue(args.issue) is None:
        return _no_such_issue(args.issue)
    print(f"{'REPORT':<12} {'TIME':<20} {'RELEASE':<9} {'CRASHED':<7} {'USER':<10} {'FILE':<20} DEVICE")
    for row in tracker.store.reports(args.issue):
        print(
            f"{row['id']:<12} {row['time']:<20} {row['release']:<9} {'yes' if row['crashed'] else 'no':<7} "
            f"{row['user'] or '-':<10} {row['file_name']:<20} {row['device']}"
        )
        if args.full:
            print("\n" + row["trace"] + "\n")
    return 0


def _no_such_issue(issue_id: int) -> int:
    print(f"error: there is no issue {ID_PREFIX}{issue_id}", file=sys.stderr)
    return 1


def _print_summary(summary: FileSummary) -> None:
    print(f"=== {summary.name} ===")
    print(f"Added to issues: {summary.added}   Duplicates: {summary.duplicates}   Invalid: {summary.invalid}")
    if summary.invalid_reasons:
        reasons = sorted(summary.invalid_reasons.items(), key=lambda item: (-item[1], item[0]))
        print("Invalid because: " + ", ".join(f"{reason} ({count})" for reason, count in reasons))
    if summary.repeated:
        print("This exact file was processed before, so issue statuses were left unchanged.")


def _print_issues(tracker: Tracker, details: bool) -> None:
    issues = tracker.issues()
    if not issues:
        print("No issues.")
        return
    if details:
        for issue in issues:
            print("\n" + "-" * 80)
            _print_details(tracker, issue)
        return

    counts = [f"{sum(i.status == s for i in issues)} {s}" for s in ("new", "ongoing", "back", "quiet")]
    print(f"{len(issues)} issues: {', '.join(counts)}\n")
    width = max(8, *(len(", ".join(i.releases)) for i in issues))
    print(
        f"{'ID':<8} {'STATUS':<8} {'IMPACT':>7} {'REPORTS':>8} {'USERS':>6}  "
        f"{'FIRST REPORT':<20} {'LAST REPORT':<20} {'RELEASES':<{width}} TITLE"
    )
    for i in issues:
        print(
            f"{ID_PREFIX + str(i.id):<8} {i.status:<8} {i.impact:>7g} {i.reports:>8} {i.users:>6}  "
            f"{i.first_seen:<20} {i.last_seen:<20} {', '.join(i.releases):<{width}} {_shorten(i.title)}"
        )


def _print_details(tracker: Tracker, issue: Issue) -> None:
    example = tracker.store.example(issue.id)
    print(f"{ID_PREFIX}{issue.id}  {issue.title}\n")
    print(f"Status:        {issue.status}")
    print(
        f"Impact:        {issue.impact:g}  ({issue.people_crashed} people crashed and "
        f"{issue.people_caught} hit a caught error in the latest file)"
    )
    print(f"Reports:       {issue.reports}")
    print(f"Users:         {issue.users}")
    print(f"First report:  {issue.first_seen}")
    print(f"Last report:   {issue.last_seen}")
    print(f"Releases:      {', '.join(issue.releases)}")
    print(f"All reports:   crashcat reports {ID_PREFIX}{issue.id}")
    print(f"\nExample: {example['id']}, release {example['release']}, {example['device']}\n")
    print(example["trace"])


def _shorten(text: str) -> str:
    return text if len(text) <= TITLE_WIDTH else text[: TITLE_WIDTH - 3] + "..."
