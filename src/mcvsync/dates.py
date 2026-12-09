"""Due-date parsing (PLAN.md §3d).

The only verified format is the English accessible text
``Due on 06 October 2026 at 23:59``.  Thai month names have no sample yet,
so they return ``None`` and are reported by the caller.
"""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

BANGKOK = ZoneInfo("Asia/Bangkok")

_PREFIX = "Due on "
_FORMAT = "%d %B %Y at %H:%M"
_BE_YEAR_MIN = 2400  # Buddhist Era years are > 2400
_BE_OFFSET = 543


def parse_due(text: str) -> datetime | None:
    """Parse an MCV due string into an aware Bangkok datetime, or ``None``.

    >>> parse_due("Due on 06 October 2026 at 23:59").isoformat()
    '2026-10-06T23:59:00+07:00'
    """
    if not text.strip():
        return None
    try:
        due = datetime.strptime(text.removeprefix(_PREFIX).strip(), _FORMAT)
    except ValueError:
        log.warning("unrecognised due date: %r", text)
        return None
    if due.year >= _BE_YEAR_MIN:
        due = due.replace(year=due.year - _BE_OFFSET)
    return due.replace(tzinfo=BANGKOK)
