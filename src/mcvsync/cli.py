"""CLI entry point for mcvsync."""

import argparse
import logging
import sys


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )


def _build_session(args: argparse.Namespace):
    """Shared helper: read cookie, build and validate session."""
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

    return session, cookie_name, semesters


def _cmd_selftest_login(args: argparse.Namespace) -> int:
    """Validate the MCV session cookie and print the semesters found."""
    _setup_logging(args.verbose)
    session, cookie_name, semesters = _build_session(args)
    print(f"OK: session valid ({len(semesters)} semester(s) found)")
    print(f"Cookie name in use: {cookie_name}")
    print(f"Semesters: {', '.join(semesters)}")
    return 0


def _cmd_save_samples(args: argparse.Namespace) -> int:
    """Fetch and save discovery samples for one semester."""
    import requests
    from mcvsync.fetch import save_samples

    _setup_logging(args.verbose)
    session, _, semesters = _build_session(args)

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
        help="Validate the MCV session cookie and print semesters found (P1)",
    )

    # P2: save discovery samples
    p_samples = sub.add_parser(
        "save-samples",
        help="Fetch and save HTML/JSON samples for one semester (P2)",
    )
    p_samples.add_argument(
        "--semester",
        required=True,
        metavar="YEARSEM",
        help="Semester to fetch, e.g. 2569/1 (use selftest-login to see available values)",
    )

    # Placeholder subcommands for future tasks
    sub.add_parser("list", help="List upcoming assignments (P4)")
    sub.add_parser("export", help="Export to ICS file (P5)")
    sub.add_parser("sync", help="Sync to Google Calendar (P6)")
    sub.add_parser("sync-notion", help="Sync to Notion (P7)")

    args = parser.parse_args(argv)

    if args.command == "selftest-login":
        return _cmd_selftest_login(args)
    if args.command == "save-samples":
        return _cmd_save_samples(args)

    print("(Subcommand placeholder – implement with the corresponding task)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
