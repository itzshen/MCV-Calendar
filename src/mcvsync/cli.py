"""CLI entry point for mcvsync."""

import argparse
import sys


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
    sub = parser.add_subparsers(required=True)

    # Placeholder subcommands for future tasks
    sub.add_parser("list", help="List upcoming assignments (P4)")
    sub.add_parser("export", help="Export to ICS file (P5)")
    sub.add_parser("sync", help="Sync to Google Calendar (P6)")
    sub.add_parser("sync-notion", help="Sync to Notion (P7)")

    args = parser.parse_args(argv)
    print("(Subcommand placeholder – implement with the corresponding task)")
    return 0


if __name__ == "__main__":
    sys.exit(main())