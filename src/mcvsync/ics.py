"""Minimal RFC 5545 iCalendar export (PLAN.md §P5).

One 30-minute VEVENT per assignment, ending at the due time, with a one-day
reminder and a UID derived from the assignment key so re-imports update.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcvsync.models import Assignment

PRODID = "-//mcv-sync//MyCourseVille Assignment Export//EN"
EVENT_DURATION = timedelta(minutes=30)
ALARM_TEXT = "Assignment due tomorrow"
SECTION_RE = re.compile(r"\s*\[\s*section\b[^\[\]]*\]\s*$", re.IGNORECASE)


def build_ics(assignments: list[Assignment], course_names: dict[str, str] | None = None) -> str:
    """Render assignments as an iCalendar string with CRLF line endings."""
    names = course_names or {}
    stamp = _utc(datetime.now(UTC))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
    ]
    for assignment in assignments:
        course = names.get(assignment.course_id, assignment.course_id)
        lines.extend(_event(assignment, course, stamp))
    lines.append("END:VCALENDAR")
    return "".join(f"{_fold(line)}\r\n" for line in lines)


def export_ics(
    assignments: list[Assignment],
    path: str | Path,
    course_names: dict[str, str] | None = None,
) -> None:
    """Write the calendar to ``path`` as UTF-8."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_ics(assignments, course_names), encoding="utf-8", newline="")


def _event(assignment: Assignment, course_name: str, stamp: str) -> list[str]:
    description = assignment.url
    return [
        "BEGIN:VEVENT",
        f"UID:{_uid(assignment.key)}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{_utc(assignment.due - EVENT_DURATION)}",
        f"DTEND:{_utc(assignment.due)}",
        f"SUMMARY:{_escape(f'[{_short_name(course_name)}] {assignment.title}')}",
        f"DESCRIPTION:{_escape(description)}",
        f"URL:{assignment.url}",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{ALARM_TEXT}",
        "TRIGGER:-P1D",
        "END:VALARM",
        "END:VEVENT",
    ]


def _uid(key: str) -> str:
    return f"{hashlib.sha256(key.encode()).hexdigest()}@mcv-sync"


def _short_name(name: str) -> str:
    """Drop a trailing ``[Section N]`` marker, leaving everything else alone."""
    return SECTION_RE.sub("", name)


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _escape(text: str) -> str:
    """Escape an RFC 5545 TEXT value."""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """Fold a content line at 75 octets without splitting a UTF-8 character."""
    parts: list[str] = []
    current = ""
    width = 0
    limit = 75
    for char in line:
        size = len(char.encode())
        if width + size > limit:
            parts.append(current)
            current, width = "", 0
            limit = 74  # continuation lines start with a space
        current += char
        width += size
    parts.append(current)
    return "\r\n ".join(parts)
