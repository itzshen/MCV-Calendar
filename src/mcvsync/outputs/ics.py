"""ICS (.ics) calendar export (PLAN.md §P5).

Generates a valid RFC 5545 iCalendar file with one VEVENT per assignment,
using the ``ics`` library for serialization.

Public API
----------
build_ics(assignments, course_names) -> str
export_ics(assignments, course_names, path) -> None
"""

import hashlib
import re
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ics import Calendar, Event
from ics.alarm import DisplayAlarm

from mcvsync.models import Assignment

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Alarm fires 1 day before the due time.
_ALARM_BEFORE = timedelta(days=-1)
_ALARM_TEXT = "Assignment due tomorrow"

# Default event duration: 30 minutes, ending at the due time.
_EVENT_DURATION = timedelta(minutes=30)

# PRODID string identifies this tool in the iCalendar header.
_PRODID = "-//mcv-sync//MyCourseVille Assignment Export//EN"

# Matches a trailing "[Section ...]" suffix, e.g. " [Section 71]".
# Only the trailing bracketed section marker is stripped; anything else
# (including non-trailing brackets) is left untouched.
_SECTION_SUFFIX_RE = re.compile(r"\s*\[\s*section\b[^\[\]]*\]\s*$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _uid(dedup_key: str) -> str:
    """Stable UID derived from the dedup key (course_id:assignment_id).

    Uses a SHA-256 hash so the UID is the same across exports and
    re-importing the file updates existing events rather than duplicating them.
    """
    digest = hashlib.sha256(dedup_key.encode()).hexdigest()
    return f"{digest}@mcv-sync"


def _short_course_name(name: str) -> str:
    """Strip a trailing "[Section ...]" suffix from a course name.

    Only a trailing bracketed section marker is removed; the rest of the
    name is left untouched. Names without such a suffix are returned as-is.

    Args:
        name: Full course name, e.g. "BIRDWATCHING AND CONSERVATION [Section 71]".

    Returns:
        The name without the section suffix, e.g. "BIRDWATCHING AND CONSERVATION".
    """
    return _SECTION_SUFFIX_RE.sub("", name)


def _to_event(
    a: Assignment,
    course_names: dict[str, str],
    now_utc: datetime,
) -> Event:
    """Convert one Assignment to an ics Event.

    Args:
        a:            The assignment.
        course_names: Mapping of course_id -> display name.
        now_utc:      Timestamp used for DTSTAMP (same for the whole export).

    Returns:
        An ics Event ending at the due time, starting 30 minutes before,
        with a 1-day display alarm. The event title is "[COURSE] title"
        using the section-stripped course name, in full.
    """
    course_label = _short_course_name(course_names.get(a.course_id, a.course_id))
    summary = f"[{course_label}] {a.title}"

    description = a.url
    if a.description:
        description += "\n" + a.description

    return Event(
        name=summary,
        begin=a.due - _EVENT_DURATION,
        end=a.due,
        uid=_uid(a.dedup_key),
        description=description,
        url=a.url,
        created=now_utc,
        alarms=[DisplayAlarm(trigger=_ALARM_BEFORE, display_text=_ALARM_TEXT)],
    )


# ---------------------------------------------------------------------------
# Core builder
# ---------------------------------------------------------------------------

def build_ics(
    assignments: list[Assignment],
    course_names: dict[str, str] | None = None,
) -> str:
    """Build an iCalendar string from a list of assignments.

    Args:
        assignments:  Assignments to export.
        course_names: Optional mapping of course_id -> display name. When
                      provided the event summary is "[COURSE] title" with the
                      trailing "[Section ...]" part removed from the course
                      name; otherwise the course id is used as the label.

    Returns:
        A complete iCalendar string (CRLF line endings, UTF-8).
    """
    if course_names is None:
        course_names = {}

    now_utc = datetime.now(timezone.utc)
    cal = Calendar(creator=_PRODID)
    for a in assignments:
        cal.events.add(_to_event(a, course_names, now_utc))
    # The ics library's event serializer calls str(alarm) on each alarm
    # internally (event_serializer.serialize_alarm), which trips
    # Component.__str__'s FutureWarning about 0.9 semantics. We already use
    # the explicit .serialize() API, so silence that specific warning here.
    # This also keeps the CLI output clean.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=r"Behaviour of str\(Component\).*",
            category=FutureWarning,
        )
        return cal.serialize()


# ---------------------------------------------------------------------------
# File writer
# ---------------------------------------------------------------------------

def export_ics(
    assignments: list[Assignment],
    path: str,
    course_names: dict[str, str] | None = None,
) -> None:
    """Write assignments to an ICS file.

    Args:
        assignments:  Assignments to export.
        path:         Output file path.
        course_names: Optional course_id -> display name mapping for titles.

    Raises:
        OSError: If the file cannot be written.
    """
    content = build_ics(assignments, course_names)
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # newline="" preserves the CRLF line endings produced by the library.
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
