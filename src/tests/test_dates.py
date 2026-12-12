"""Offline tests for dates.py."""

from datetime import datetime, timedelta

import pytest

from mcvsync.dates import BANGKOK, parse_due


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Due on 10 November 2026 at 23:59", datetime(2026, 11, 10, 23, 59, tzinfo=BANGKOK)),
        ("Due on 06 October 2026 at 23:59", datetime(2026, 10, 6, 23, 59, tzinfo=BANGKOK)),
        ("Due on 9 September 2026 at 09:05", datetime(2026, 9, 9, 9, 5, tzinfo=BANGKOK)),
        # Buddhist Era year: 2569 - 543 = 2026.
        ("Due on 06 October 2569 at 23:59", datetime(2026, 10, 6, 23, 59, tzinfo=BANGKOK)),
    ],
)
def test_parses_verified_format(text: str, expected: datetime) -> None:
    assert parse_due(text) == expected


def test_result_is_timezone_aware() -> None:
    due = parse_due("Due on 06 October 2026 at 23:59")
    assert due is not None
    assert due.utcoffset() == timedelta(hours=7)


@pytest.mark.parametrize(
    "text",
    ["", "   ", "something else", "Due on 06 October 2026", "Due on 06 Octobor 2026 at 23:59"],
)
def test_unparseable_returns_none(text: str) -> None:
    assert parse_due(text) is None
