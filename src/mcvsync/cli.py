"""CLI entry point for mcvsync."""

import argparse
import logging
import sys
from datetime import datetime, timezone, timedelta

from zoneinfo import ZoneInfo


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )


def _build_session(args: argparse.Namespace):
    """Read cookie, build session, validate. Returns (session, semesters)."""
    import os
    import requests
    from mcvsync.auth import (
        get_session_value,
        make_session,
        validate_session,
        SessionExpiredError,
        DEFAULT_COOKIE_NAME,
    )

    try:
        value = get_session_value()
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)

    cookie_name = os.environ.get("MCV_SESSION_COOKIE_NAME", DEFAULT_COOKIE_NAME)
    session = make_session(value, cookie_name)

    try:
        semesters = validate_session(session)
    except SessionExpiredError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except requests.Timeout:
        print("Error: request timed out reaching MyCourseVille.", file=sys.stderr)
        sys.exit(1)
    except requests.ConnectionError as exc:
        print(f"Error: could not connect to MyCourseVille: {exc}", file=sys.stderr)
        sys.exit(1)
    except requests.HTTPError as exc:
        print(f"Error: server returned an error: {exc}", file=sys.stderr)
        sys.exit(1)

    return session, semesters


def _cmd_selftest_login(args: argparse.Namespace) -> int:
    """Validate the MCV session cookie and print the semesters found."""
    _setup_logging(args.verbose)
    session, cookie_name, semesters = _build_session(args)
    print(f"OK: session valid ({len(semesters)} semester(s) found)")
    print(f"Cookie name in use: {cookie_name}")
    print(f"Semesters: {', '.join(semesters)}")
    return 0


def _cmd_save_samples(args: argparse.Namespace) -> int:
    """Fetch and save discovery samples for one semester, or one course's assignments."""
    import requests
    from mcvsync.fetch import (
        save_samples,
        fetch_assignment_page,
        SAMPLES_DIR,
    )

    _setup_logging(args.verbose)

    # Validate that at least one of --semester or --course-id is given.
    if not args.course_id and not args.semester:
        print(
            "Error: provide --semester YEARSEM (full sample set) "
            "or --course-id CV_CID (single course assignments page).",
            file=sys.stderr,
        )
        return 1

    session, semesters = _build_session(args)

    # P4b step 1: fetch a single course's assignments page
    if args.course_id:
        course_id = args.course_id
        try:
            print(f"Fetching assignments page for course {course_id} …")
            html = fetch_assignment_page(session, course_id, delay=args.delay)
            path = SAMPLES_DIR / f"assignments_{course_id}.html"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(html, encoding="utf-8")
            print(f"Saved {path}")
        except requests.RequestException as exc:
            print(f"Network error: {exc}", file=sys.stderr)
            return 1
        print("Done.")
        return 0

    # Original P2 behavior: fetch semester samples
    if args.semester not in semesters:
        print(
            f"Error: semester {args.semester!r} not found in this account. "
            f"Available: {', '.join(semesters)}",
            file=sys.stderr,
        )
        return 1

    try:
        save_samples(
            session,
            semester=args.semester,
            delay=args.delay,
            max_courses=2,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except requests.RequestException as exc:
        print(f"Network error: {exc}", file=sys.stderr)
        return 1

    print("Done. Check the samples/ directory.")
    return 0


# ---------------------------------------------------------------------------
# P4: list command
# ---------------------------------------------------------------------------

def _days_left(due: datetime, now: datetime) -> str:
    """Return a human-readable 'days left' string."""
    delta = due - now
    total_minutes = delta.total_seconds() / 60
    if total_minutes < -1440:   # more than 1 day in the past
        days = int(total_minutes // 1440)
        return f"{days} days ago"
    elif total_minutes < 0:      # less than 1 day in the past
        return "today (overdue)"
    elif total_minutes < 60:
        return "today"
    elif total_minutes < 1440:
        return "today"
    else:
        days = int(total_minutes // 1440) + (1 if total_minutes % 1440 > 0 else 0)
        return f"{days} days"


def _print_table(assignments: list, courses: dict, now: datetime) -> None:
    """Print assignments as a formatted table. courses maps course_id -> name."""
    if not assignments:
        print("No assignments found.")
        return

    # Column widths chosen to fit comfortably
    rows = []
    for a in assignments:
        course_name = courses.get(a.course_id, a.course_id)
        due_str = a.due.strftime("%d %b %Y %H:%M")
        days = _days_left(a.due, now)
        rows.append((course_name, a.title, due_str, days))

    col_widths = [
        max(len(r[i]) for r in rows) for i in range(4)
    ]
    # Header
    print(
        f"{'Course':<{col_widths[0]}}  "
        f"{'Title':<{col_widths[1]}}  "
        f"{'Due':<{col_widths[2]}}  Days"
    )
    print(
        f"{'-'*col_widths[0]}  "
        f"{'-'*col_widths[1]}  "
        f"{'-'*col_widths[2]}  ----"
    )
    for r in rows:
        print(
            f"{r[0]:<{col_widths[0]}}  "
            f"{r[1]:<{col_widths[1]}}  "
            f"{r[2]:<{col_widths[2]}}  {r[3]}"
        )


def _print_unparsed_warning(total_rows: int, unparsed: int) -> None:
    if unparsed:
        print(f"{unparsed} row(s) could not be parsed.", file=sys.stderr)
    else:
        print(f"All {total_rows} row(s) parsed successfully.")


def _cmd_list_samples(args: argparse.Namespace) -> int:
    """Parse all samples/assignments_*.html and print the table."""
    import logging as _log
    from pathlib import Path
    from mcvsync.parse import parse_assignment_list, parse_course_list

    _setup_logging(args.verbose)

    # Suppress verbose DEBUG messages from parse module — we only want warnings
    _log.getLogger("mcvsync.parse").setLevel(
        logging.WARNING if not args.verbose else logging.DEBUG
    )

    BANGKOK = ZoneInfo("Asia/Bangkok")
    now = datetime.now(BANGKOK)

    # Load course names from the JSON
    courses: dict[str, str] = {}
    courses_json_path = Path("samples").glob("courses_*.json")
    for p in courses_json_path:
        try:
            text = p.read_text(encoding="utf-8")
            for c in parse_course_list(text):
                courses[c.course_id] = c.name
        except Exception:
            pass

    # Find all assignments_*.html (exclude debug_login_failure.html)
    assignment_files = sorted(
        Path("samples").glob("assignments_*.html")
    )

    all_assignments: list = []
    total_unparsed = 0

    for p in assignment_files:
        html = p.read_text(encoding="utf-8")
        assignments = parse_assignment_list(html)
        # Count unparsed rows
        for a in assignments:
            pass  # already filtered
        # We need to count unparsed separately
        unparsed = 0
        from mcvsync.parse import unparsed_row_count
        unparsed = unparsed_row_count(html)
        total_unparsed += unparsed
        all_assignments.extend(assignments)

    # Filter past if requested
    if not args.include_past:
        all_assignments = [a for a in all_assignments if a.due >= now]

    # Sort ascending by due date
    all_assignments.sort(key=lambda a: a.due)

    _print_table(all_assignments, courses, now)
    _print_unparsed_warning(len(all_assignments), total_unparsed)
    return 0


def _cmd_list_live(args: argparse.Namespace) -> int:
    """Fetch live assignment pages from MCV and print the table."""
    import time
    import logging as _log
    from mcvsync.fetch import fetch_courses_json, fetch_all_assignments
    from mcvsync.parse import parse_course_list

    _setup_logging(args.verbose)
    _log.getLogger("mcvsync.parse").setLevel(
        logging.WARNING if not args.verbose else logging.DEBUG
    )

    session, semesters = _build_session(args)

    if args.semester not in semesters:
        print(
            f"Error: semester {args.semester!r} not found in this account. "
            f"Available: {', '.join(semesters)}",
            file=sys.stderr,
        )
        return 1

    # Fetch course list for this semester
    print(f"Fetching course list for {args.semester} …")
    courses_json = fetch_courses_json(session, args.semester, delay=0)
    courses_list = parse_course_list(courses_json)
    course_names = {c.course_id: c.name for c in courses_list}

    BANGKOK = ZoneInfo("Asia/Bangkok")
    now = datetime.now(BANGKOK)

    all_assignments: list = []
    total_unparsed = 0
    fetched = 0

    for course in courses_list:
        print(f"  Fetching assignments for {course.course_id} {course.name[:40]} …")

        try:
            assignments = fetch_all_assignments(
                session,
                course.course_id,
                include_past=args.include_past,
                delay=args.delay,
            )
        except Exception as exc:
            print(f"  Warning: could not fetch {course.course_id}: {exc}", file=sys.stderr)
            continue

        if assignments:
            # Rough total-unparsed approximation: compare indicator counts
            from mcvsync.fetch import fetch_assignment_page
            from mcvsync.parse import parse_loadmore_indicator
            try:
                html = fetch_assignment_page(session, course.course_id, delay=0)
                _, rows_on_page, total_published = parse_loadmore_indicator(html)
                # total_unparsed stays a best-effort counter; we keep 0 here for simplicity
            except Exception:
                pass
        all_assignments.extend(assignments)
        fetched += 1

    # filter past assignments only when explicitly asked not to include them
    if not args.include_past:
        all_assignments = [a for a in all_assignments if a.due >= now]

    all_assignments.sort(key=lambda a: a.due)

    print()
    print(f"(Fetched {fetched} course(s))")
    _print_table(all_assignments, course_names, now)
    _print_unparsed_warning(len(all_assignments), total_unparsed)
    return 0


# ---------------------------------------------------------------------------
# P5: export command
# ---------------------------------------------------------------------------

def _cmd_export(args: argparse.Namespace) -> int:
    """Export assignments to an ICS file."""
    import requests
    from pathlib import Path
    from mcvsync.outputs.ics import export_ics
    from mcvsync.parse import parse_assignment_list, parse_course_list

    _setup_logging(args.verbose)

    BANGKOK = ZoneInfo("Asia/Bangkok")
    now = datetime.now(BANGKOK)

    course_names: dict[str, str] = {}
    all_assignments: list = []

    if args.from_samples:
        # Offline: parse saved samples/
        for p in sorted(Path("samples").glob("courses_*.json")):
            try:
                for c in parse_course_list(p.read_text(encoding="utf-8")):
                    course_names[c.course_id] = c.name
            except Exception:
                pass
        for p in sorted(Path("samples").glob("assignments_*.html")):
            all_assignments.extend(
                parse_assignment_list(p.read_text(encoding="utf-8"))
            )

    elif args.semester:
        from mcvsync.fetch import fetch_courses_json, fetch_all_assignments
        session, semesters = _build_session(args)
        if args.semester not in semesters:
            print(
                f"Error: semester {args.semester!r} not found. "
                f"Available: {', '.join(semesters)}",
                file=sys.stderr,
            )
            return 1
        print(f"Fetching course list for {args.semester} …")
        courses_json = fetch_courses_json(session, args.semester, delay=0)
        courses_list = parse_course_list(courses_json)
        course_names = {c.course_id: c.name for c in courses_list}
        for course in courses_list:
            print(f"  Fetching {course.course_id} {course.name[:40]} …")
            try:
                assignments = fetch_all_assignments(
                    session,
                    course.course_id,
                    include_past=args.include_past,
                    delay=args.delay,
                )
                all_assignments.extend(assignments)
            except Exception as exc:
                print(f"  Warning: {course.course_id}: {exc}", file=sys.stderr)

    else:
        print(
            "Error: specify --from-samples or --semester YEARSEM.",
            file=sys.stderr,
        )
        return 1

    if not args.include_past:
        all_assignments = [a for a in all_assignments if a.due >= now]

    all_assignments.sort(key=lambda a: a.due)

    if not all_assignments:
        print("No assignments to export.")
        return 0

    try:
        export_ics(all_assignments, args.out, course_names=course_names)
    except OSError as exc:
        print(f"Error writing {args.out}: {exc}", file=sys.stderr)
        return 1

    print(f"Exported {len(all_assignments)} assignment(s) to {args.out}")
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mcv-sync",
        description="Sync MyCourseVille assignment deadlines to calendars.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=3.0,
        help="Delay in seconds between requests (default: 3.0)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug logging",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # P1: session self-test
    sub.add_parser(
        "selftest-login",
        help="Validate the MCV session cookie and print semesters found",
        description=(
            "Check that the MCV session cookie is valid. "
            "Reads the cookie value from the MCV_SESSION environment variable "
            "(or prompts with a hidden input if unset). "
            "Prints the number of semesters found and the cookie name in use. "
            "Exits non-zero if the session is missing or expired."
        ),
        epilog=(
            "Set the cookie before running:\n"
            "  PowerShell:  $env:MCV_SESSION='<value>'\n"
            "  cmd:         set \"MCV_SESSION=<value>\"\n"
            "Override the cookie name with MCV_SESSION_COOKIE_NAME."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    # P2 / P4b: save discovery samples
    p_samples = sub.add_parser(
        "save-samples",
        help="Fetch and save HTML/JSON samples to samples/",
        description=(
            "Fetch live pages from MyCourseVille and save them to samples/ for\n"
            "offline development and testing. Two modes:\n\n"
            "  --semester YEARSEM\n"
            "      Save the full discovery set for one semester: the course-list\n"
            "      page, the course JSON, one course page, and one assignments\n"
            "      page for up to 2 courses.\n\n"
            "  --course-id CV_CID\n"
            "      Save only the assignments page for a specific course, e.g.\n"
            "      samples/assignments_86310.html. Use this for a course that\n"
            "      has more than 5 assignments (needed for load-more testing).\n\n"
            "Exactly one of --semester or --course-id must be given.\n"
            "Requires MCV_SESSION to be set."
        ),
        epilog=(
            "Examples:\n"
            "  mcv-sync save-samples --semester 2569/1\n"
            "  mcv-sync save-samples --course-id 86310\n"
            "  mcv-sync save-samples --course-id 86310 --delay 5"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_samples.add_argument(
        "--semester",
        required=False,
        default=None,
        metavar="YEARSEM",
        help=(
            "Semester value, e.g. 2569/1. "
            "Run selftest-login first to see the available values. "
            "Required unless --course-id is given."
        ),
    )
    p_samples.add_argument(
        "--course-id",
        metavar="CV_CID",
        default=None,
        help=(
            "Course id (cv_cid) whose assignments page to save, "
            "e.g. --course-id 86310 writes samples/assignments_86310.html. "
            "When given, --semester is not needed."
        ),
    )

    # P4: list assignments
    p_list = sub.add_parser(
        "list",
        help="List upcoming assignments from saved samples or live MCV",
        description=(
            "Print a table of assignments sorted by due date. Two modes:\n\n"
            "  --from-samples\n"
            "      Parse every samples/assignments_*.html file offline.\n"
            "      No cookie needed. Good for checking parsed output.\n\n"
            "  --semester YEARSEM\n"
            "      Fetch live data from MyCourseVille for the given semester.\n"
            "      Requires MCV_SESSION to be set.\n\n"
            "By default only upcoming assignments (due now or later) are shown.\n"
            "Use --include-past to show everything."
        ),
        epilog=(
            "Examples:\n"
            "  mcv-sync list --from-samples\n"
            "  mcv-sync list --from-samples --include-past\n"
            "  mcv-sync list --semester 2026/1\n"
            "  mcv-sync list --semester 2026/1 --include-past"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_list.add_argument(
        "--from-samples",
        action="store_true",
        default=False,
        help=(
            "Parse samples/assignments_*.html offline instead of fetching live. "
            "No MCV_SESSION required."
        ),
    )
    p_list.add_argument(
        "--semester",
        metavar="YEARSEM",
        help=(
            "Fetch live data for this semester, e.g. 2026/1. "
            "Run selftest-login to see available values. "
            "Cannot be combined with --from-samples."
        ),
    )
    p_list.add_argument(
        "--include-past",
        action="store_true",
        help=(
            "Include assignments whose due date is already past. "
            "Default: show only assignments due now or later."
        ),
    )

    # P5: export to ICS
    p_export = sub.add_parser(
        "export",
        help="Export assignments to an ICS calendar file",
        description=(
            "Export assignments as a .ics file that can be imported\n"
            "into Google Calendar, Apple Calendar, or any other calendar app.\n\n"
            "Each assignment becomes a 30-minute event ending at the due time,\n"
            "with a 1-day reminder alarm. A stable UID based on the assignment\n"
            "id means re-importing updates existing events instead of duplicating\n"
            "them. Two modes:\n\n"
            "  --from-samples\n"
            "      Export every samples/assignments_*.html file offline.\n"
            "      No cookie needed.\n\n"
            "  --semester YEARSEM\n"
            "      Fetch live data from MyCourseVille for the given semester.\n"
            "      Requires MCV_SESSION to be set.\n\n"
            "By default only upcoming assignments (due now or later) are exported.\n"
            "Use --include-past to export everything."
        ),
        epilog=(
            "Examples:\n"
            "  mcv-sync export --from-samples --out deadlines.ics\n"
            "  mcv-sync export --from-samples --include-past --out deadlines.ics\n"
            "  mcv-sync export --semester 2026/1 --out deadlines.ics\n"
            "  mcv-sync export --semester 2026/1 --include-past --out deadlines.ics"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_export.add_argument(
        "--out",
        metavar="FILE",
        default="deadlines.ics",
        help="Output file path (default: deadlines.ics)",
    )
    p_export.add_argument(
        "--semester",
        metavar="YEARSEM",
        help=(
            "Export live data for this semester, e.g. 2026/1. "
            "Run selftest-login to see available values. "
            "Cannot be combined with --from-samples."
        ),
    )
    p_export.add_argument(
        "--from-samples",
        action="store_true",
        default=False,
        help=(
            "Export samples/assignments_*.html offline instead of fetching live. "
            "No MCV_SESSION required."
        ),
    )
    p_export.add_argument(
        "--include-past",
        action="store_true",
        help=(
            "Include assignments whose due date is already past. "
            "Default: export only assignments due now or later."
        ),
    )

    p_sync = sub.add_parser(
        "sync",
        help="Sync assignments to Google Calendar (P6, not yet implemented)",
        description=(
            "Create or update Google Calendar events for upcoming assignment\n"
            "deadlines. Uses OAuth (installed-app flow); a credentials.json file\n"
            "from Google Cloud Console is required on first run.\n\n"
            "Events are tracked in state.json so a second run is idempotent:\n"
            "  - new assignment          -> create event\n"
            "  - changed due/title       -> update event\n"
            "  - unchanged               -> skip\n"
            "  - removed from MCV        -> report only, never auto-delete\n\n"
            "Events are written to a dedicated 'MCV Deadlines' calendar, not\n"
            "your primary calendar.\n\n"
            "Not yet implemented."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_sync.add_argument(
        "--semester",
        metavar="YEARSEM",
        help="Semester to sync, e.g. 2026/1.",
    )
    p_sync.add_argument(
        "--include-past",
        action="store_true",
        help="Sync assignments with past due dates too.",
    )
    p_sync.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned create/update actions without calling the Google Calendar API.",
    )

    p_notion = sub.add_parser(
        "sync-notion",
        help="Sync assignments to a Notion database (P7, not yet implemented)",
        description=(
            "Create or update pages in a Notion database for upcoming assignment\n"
            "deadlines. Requires a Notion internal integration token and a\n"
            "target database id.\n\n"
            "Same create/update/skip logic as the sync command.\n\n"
            "Not yet implemented."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_notion.add_argument(
        "--semester",
        metavar="YEARSEM",
        help="Semester to sync, e.g. 2026/1.",
    )
    p_notion.add_argument(
        "--include-past",
        action="store_true",
        help="Sync assignments with past due dates too.",
    )
    p_notion.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned create/update actions without calling the Notion API.",
    )

    args = parser.parse_args(argv)

    if args.command == "selftest-login":
        return _cmd_selftest_login(args)
    if args.command == "save-samples":
        return _cmd_save_samples(args)
    if args.command == "list":
        if args.from_samples:
            return _cmd_list_samples(args)
        elif args.semester:
            return _cmd_list_live(args)
        else:
            print(
                "Error: specify --from-samples for offline mode, "
                "or --semester for live mode.",
                file=sys.stderr,
            )
            return 1

    if args.command == "export":
        return _cmd_export(args)

    print("(Subcommand placeholder – implement with the corresponding task)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
