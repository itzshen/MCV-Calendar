"""Command-line entry point for mcv-sync."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import requests

from mcvsync.auth import (
    ResolvedSessionCookie,
    SessionExpiredError,
    make_session,
    resolve_session_cookie,
    validate_session,
)
from mcvsync.dates import BANGKOK
from mcvsync.fetch import Client, load, save_assignments_page, save_samples
from mcvsync.ics import export_ics
from mcvsync.models import Live, Samples, Snapshot, Source
from mcvsync.parse import ParseError

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

HEADER = ("Course", "Title", "Due", "In")


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, run one command, and map failures to exit codes."""
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )
    try:
        return _COMMANDS[args.command](args)
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
        return 1
    except (SessionExpiredError, ParseError) as exc:
        return _fail(str(exc))
    except requests.RequestException as exc:
        return _fail(f"network error: {exc}")
    except OSError as exc:
        return _fail(f"file error: {exc}")


def _cmd_selftest(_args: argparse.Namespace) -> int:
    _, semesters, resolved = _session()
    print(f"OK: session valid ({len(semesters)} semester(s) found)")
    print(f"Cookie name in use: {resolved.cookie_name}")
    print(f"Cookie source: {resolved.source}")
    print(f"Semesters: {', '.join(semesters)}")
    return 0


def _cmd_save_samples(args: argparse.Namespace) -> int:
    if not (args.semester or args.course_id):
        raise SystemExit("Error: pass --semester YEARSEM or --course-id CV_CID.")
    session, semesters, _resolved = _session()
    client = Client(session, args.delay)
    if args.course_id:
        paths = [save_assignments_page(client, args.course_id)]
    else:
        if args.semester not in semesters:
            raise SystemExit(_unknown_semester(args.semester, semesters))
        paths = save_samples(client, args.semester)
    for path in paths:
        print(f"Saved {path}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    snapshot = load(_source(args), include_past=args.include_past)
    _print_table(snapshot)
    _print_summary(snapshot)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    snapshot = load(_source(args), include_past=args.include_past)
    if not snapshot.assignments:
        print("No assignments to export.")
        return 0
    export_ics(snapshot.assignments, args.out, snapshot.courses)
    print(f"Exported {len(snapshot.assignments)} assignment(s) to {args.out}")
    return 0


def _session() -> tuple[requests.Session, list[str], ResolvedSessionCookie]:
    """Build and validate an authenticated MCV session."""
    resolved = resolve_session_cookie()
    session = make_session(resolved.value, resolved.cookie_name)
    return session, validate_session(session), resolved


def _source(args: argparse.Namespace) -> Source:
    """Turn ``--from-samples`` / ``--semester`` into the source union."""
    if args.from_samples == bool(args.semester):
        raise SystemExit("Error: pass exactly one of --from-samples or --semester YEARSEM.")
    if args.from_samples:
        return Samples()
    session, semesters, _resolved = _session()
    if args.semester not in semesters:
        raise SystemExit(_unknown_semester(args.semester, semesters))
    return Live(session, args.semester, args.delay)


def _unknown_semester(semester: str, available: Sequence[str]) -> str:
    return f"Error: semester {semester!r} not found. Available: {', '.join(available)}"


def _print_table(snapshot: Snapshot) -> None:
    if not snapshot.assignments:
        print("No assignments found.")
        return
    now = datetime.now(BANGKOK)
    rows = [
        (
            snapshot.courses.get(a.course_id, a.course_id),
            a.title,
            a.due.strftime("%d %b %Y %H:%M"),
            _when(a.due, now),
        )
        for a in snapshot.assignments
    ]
    widths = [max(len(row[i]) for row in (HEADER, *rows)) for i in range(len(HEADER))]
    print(_line(HEADER, widths))
    print(_line(tuple("-" * width for width in widths), widths))
    for row in rows:
        print(_line(row, widths).rstrip())


def _line(cells: Sequence[str], widths: Sequence[int]) -> str:
    return "  ".join(cell.ljust(width) for cell, width in zip(cells, widths, strict=True))


def _when(due: datetime, now: datetime) -> str:
    remaining = due - now
    if remaining < timedelta(0):
        return "overdue"
    if remaining < timedelta(days=1):
        return f"{remaining.seconds // 3600}h left"
    return f"{remaining.days}d left"


def _print_summary(snapshot: Snapshot) -> None:
    print(f"{len(snapshot.assignments)} assignment(s) listed.")
    if snapshot.unparsed:
        print(f"{snapshot.unparsed} row(s) had an unreadable due date.", file=sys.stderr)
    if snapshot.skipped:
        print(f"{snapshot.skipped} row(s) had no worksheet link or no due date.", file=sys.stderr)


def _fail(message: str) -> int:
    print(f"Error: {message}", file=sys.stderr)
    return 1


def _common(*, suppress: bool) -> argparse.ArgumentParser:
    """Build the flag group shared by the main parser and every subcommand.

    Subcommands use ``SUPPRESS`` so a value given before the subcommand is not
    overwritten by the subparser's default.
    """
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--delay",
        type=float,
        default=argparse.SUPPRESS if suppress else 3.0,
        help="seconds to wait before each request (default: 3)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=argparse.SUPPRESS if suppress else False,
        help="enable debug logging",
    )
    return parser


def _add_source_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--from-samples",
        action="store_true",
        help="parse samples/ offline (no cookie needed)",
    )
    parser.add_argument("--semester", metavar="YEARSEM", help="fetch live data, e.g. 2026/1")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcv-sync",
        description="Sync MyCourseVille assignment deadlines to calendars.",
        parents=[_common(suppress=False)],
    )
    sub = parser.add_subparsers(dest="command", required=True)
    shared = _common(suppress=True)

    sub.add_parser(
        "selftest-login",
        parents=[shared],
        help="validate the MCV session cookie",
        description="Uses MCV_SESSION, the MCV Helper extension click, or a "
        "hidden prompt (raw value or pasted cURL), then prints the semesters.",
    )

    samples = sub.add_parser(
        "save-samples",
        parents=[shared],
        help="save MCV pages to samples/ for offline work",
        description="Save the course list, course JSON, and course/assignment pages.",
    )
    samples.add_argument("--semester", metavar="YEARSEM", help="save a full sample set")
    samples.add_argument("--course-id", metavar="CV_CID", help="save one course's assignments")

    list_parser = sub.add_parser("list", parents=[shared], help="list assignments")
    _add_source_options(list_parser)
    list_parser.add_argument("--include-past", action="store_true", help="include past due dates")

    export = sub.add_parser("export", parents=[shared], help="export assignments to an .ics file")
    _add_source_options(export)
    export.add_argument("--include-past", action="store_true", help="include past due dates")
    export.add_argument("--out", metavar="FILE", default="deadlines.ics", help="output path")
    return parser


_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "selftest-login": _cmd_selftest,
    "save-samples": _cmd_save_samples,
    "list": _cmd_list,
    "export": _cmd_export,
}


if __name__ == "__main__":
    sys.exit(main())
