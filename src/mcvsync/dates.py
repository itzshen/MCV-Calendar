"""Date/time parsing for MyCourseVille due-date strings (PLAN.md §3d).

Primary verified format: "Due on 06 October 2026 at 23:59"
(day, full English month name, CE year, 24-hour time), Asia/Bangkok.

Public API
----------
parse_mcv_datetime(text: str) -> datetime | None
"""

import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants — all patterns in one place
# ---------------------------------------------------------------------------

BANGKOK = ZoneInfo("Asia/Bangkok")

# Verified format from samples/assignments_86310.html:
#   "Due on 06 October 2026 at 23:59"
_DUE_RE = re.compile(
    r"Due on (\d{1,2}) ([A-Za-z]+) (\d{4}) at (\d{1,2}):(\d{2})"
)

_ENGLISH_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}

# Buddhist Era offset: BE year > 2400 means subtract 543 to get CE.
_BE_THRESHOLD = 2400
_BE_OFFSET = 543


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_mcv_datetime(text: str) -> datetime | None:
    """Parse a MyCourseVille due-date string into an aware datetime.

    Handles the verified English format:
        "Due on 06 October 2026 at 23:59"

    Also handles Buddhist Era years (year > 2400) by subtracting 543.

    Thai month names are NOT handled because no Thai-UI sample exists in
    samples/. If a Thai string is encountered the function returns None and
    logs a warning with the raw text so failures are never silent.

    Args:
        text: The sr-only due-date text from a table row.

    Returns:
        An aware datetime in Asia/Bangkok, or None if the text cannot be
        parsed. Never raises on unrecognised input.
    """
    if not text:
        return None

    m = _DUE_RE.search(text)
    if not m:
        logger.warning("parse_mcv_datetime: unrecognised format: %r", text)
        return None

    day_str, month_str, year_str, hour_str, minute_str = m.groups()

    month = _ENGLISH_MONTHS.get(month_str.lower())
    if month is None:
        logger.warning(
            "parse_mcv_datetime: unknown month name %r in %r", month_str, text
        )
        return None

    year = int(year_str)
    if year > _BE_THRESHOLD:
        year -= _BE_OFFSET

    try:
        return datetime(
            year=year,
            month=month,
            day=int(day_str),
            hour=int(hour_str),
            minute=int(minute_str),
            tzinfo=BANGKOK,
        )
    except ValueError as exc:
        logger.warning(
            "parse_mcv_datetime: could not build datetime from %r: %s", text, exc
        )
        return None
