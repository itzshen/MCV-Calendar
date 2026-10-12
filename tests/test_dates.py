"""Tests for dates.py — all against real sample data in samples/."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from mcvsync.dates import parse_mcv_datetime

BANGKOK = ZoneInfo("Asia/Bangkok")


class TestParseMcvDatetime:
    def test_verified_format(self) -> None:
        """Verified format from samples/assignments_86310.html: Due on 10 November 2026 at 23:59."""
        result = parse_mcv_datetime("Due on 10 November 2026 at 23:59")
        assert result is not None
        assert result.year == 2026
        assert result.month == 11
        assert result.day == 10
        assert result.hour == 23
        assert result.minute == 59
        assert result.tzinfo.utcoffset(result) == timedelta(hours=7)

    def test_october_2026_different_day(self) -> None:
        """Also from samples/assignments_86310.html: Due on 06 October 2026 at 23:59."""
        result = parse_mcv_datetime("Due on 06 October 2026 at 23:59")
        assert result is not None
        assert result == datetime(2026, 10, 6, 23, 59, tzinfo=BANGKOK)

    def test_single_digit_day(self) -> None:
        """Single-digit day: Due on 9 September 2026 at 23:59."""
        result = parse_mcv_datetime("Due on 9 September 2026 at 23:59")
        assert result is not None
        assert result == datetime(2026, 9, 9, 23, 59, tzinfo=BANGKOK)

    def test_buddhist_era_year(self) -> None:
        """BE year > 2400 → subtract 543 → CE year."""
        # "Due on 06 พฤศิกาคม 2569 at 23:59" would be BE 2569 = CE 2026
        # but we have no Thai month sample, so test the BE path via a
        # hypothetical but structurally correct English string.
        result = parse_mcv_datetime("Due on 06 October 2569 at 23:59")
        assert result is not None
        assert result.year == 2026  # 2569 - 543

    def test_unrecognised_returns_none(self) -> None:
        """Unknown format returns None, not an exception."""
        result = parse_mcv_datetime("something completely unrecognisable")
        assert result is None

    def test_empty_string_returns_none(self) -> None:
        result = parse_mcv_datetime("")
        assert result is None

    def test_none_input_returns_none(self) -> None:
        result = parse_mcv_datetime(None)  # type: ignore[arg-type]
        assert result is None

    def test_partial_match_returns_none(self) -> None:
        """A string that contains some words but is not the right format."""
        result = parse_mcv_datetime("Due on 06 October 2026")  # missing time
        assert result is None

    def test_wrong_month_name_returns_none(self) -> None:
        result = parse_mcv_datetime("Due on 06 Octobor 2026 at 23:59")
        assert result is None