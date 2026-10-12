"""Tests for date parsing (P3)."""

import pytest

from mcvsync.dates import parse_mcv_datetime


class TestParseMcvDatetime:
    @pytest.mark.skip(reason="P3: parse_mcv_datetime not yet implemented")
    def test_verified_english_format(self) -> None:
        """Verified format: 'Due on 06 October 2026 at 23:59'."""
        result = parse_mcv_datetime("Due on 06 October 2026 at 23:59")
        assert result is not None
        from datetime import datetime, timezone, timedelta

        BANGKOK = timezone(timedelta(hours=7))
        assert result == datetime(2026, 10, 6, 23, 59, tzinfo=BANGKOK)

    @pytest.mark.skip(reason="P3: parse_mcv_datetime not yet implemented")
    def test_unrecognised_returns_none(self) -> None:
        """Unknown format must return None, not raise."""
        result = parse_mcv_datetime("something completely unrecognisable")
        assert result is None