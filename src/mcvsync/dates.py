"""Date/time parsing for MyCourseVille dates."""

from datetime import datetime


def parse_mcv_datetime(text: str) -> datetime | None:
    """Parse a MyCourseVille due-date string into an aware datetime.

    Primary format (verified): "Due on 06 October 2026 at 23:59"
    (day, full English month name, CE year, 24h time) in Asia/Bangkok.

    Args:
        text: The due-date text string.

    Returns:
        An aware datetime in Asia/Bangkok, or None if not parseable.

    Raises:
        NotImplementedError: Not yet implemented (P3).
    """
    raise NotImplementedError("P3: parse_mcv_datetime not yet implemented")