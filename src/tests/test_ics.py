"""Offline tests for the iCalendar export."""

import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from mcvsync.ics import _short_name, _uid, build_ics, export_ics
from mcvsync.models import Assignment

BANGKOK = ZoneInfo("Asia/Bangkok")
NAMES = {"86310": "BIRDWATCHING AND CONSERVATION [Section 71]"}


def _assignment(**overrides: object) -> Assignment:
    values: dict[str, object] = {
        "course_id": "86310",
        "assignment_id": "2176657",
        "title": "Test Assignment",
        "url": "https://www.mycourseville.com/?q=courseville/worksheet/86310/2176657",
        "due": datetime(2026, 10, 6, 23, 59, tzinfo=BANGKOK),
    }
    values.update(overrides)
    return Assignment(**values)  # type: ignore[arg-type]


def _unfold(ics: str) -> str:
    return ics.replace("\r\n ", "")


def test_calendar_envelope() -> None:
    ics = build_ics([_assignment()])
    assert ics.startswith("BEGIN:VCALENDAR\r\n")
    assert ics.rstrip("\r\n").endswith("END:VCALENDAR")
    assert "VERSION:2.0" in ics
    assert "PRODID:-//mcv-sync" in ics


def test_empty_calendar_has_no_events() -> None:
    ics = build_ics([])
    assert "BEGIN:VEVENT" not in ics


def test_one_event_per_assignment() -> None:
    ics = build_ics([_assignment(), _assignment(assignment_id="2")])
    assert ics.count("BEGIN:VEVENT") == ics.count("END:VEVENT") == 2


def test_uid_is_stable_and_hex() -> None:
    key = "86310:2176657"
    assert _uid(key) == _uid(key)
    assert re.fullmatch(r"[0-9a-f]{64}@mcv-sync", _uid(key))
    assert f"UID:{_uid(key)}" in _unfold(build_ics([_assignment()]))


def test_times_are_utc_and_end_at_due() -> None:
    ics = build_ics([_assignment()])
    assert "DTSTART:20261006T162900Z" in ics  # 30 minutes before due
    assert "DTEND:20261006T165900Z" in ics
    assert re.search(r"DTSTAMP:\S+Z", ics)


def test_summary_uses_course_name_and_strips_section() -> None:
    ics = _unfold(build_ics([_assignment()], NAMES))
    assert "SUMMARY:[BIRDWATCHING AND CONSERVATION] Test Assignment" in ics


def test_summary_falls_back_to_course_id() -> None:
    assert "SUMMARY:[86310] Test Assignment" in _unfold(build_ics([_assignment()]))


def test_url_is_present() -> None:
    assignment = _assignment()
    ics = build_ics([assignment])
    assert f"URL:{assignment.url}" in ics
    assert assignment.url in ics


def test_reminder_is_one_day_before() -> None:
    ics = build_ics([_assignment()])
    assert "BEGIN:VALARM" in ics
    assert "TRIGGER:-P1D" in ics


def test_text_values_are_escaped() -> None:
    ics = _unfold(build_ics([_assignment(title="Quiz, Test; Final\\Exam")], NAMES))
    assert "SUMMARY:[BIRDWATCHING AND CONSERVATION] Quiz\\, Test\\; Final\\\\Exam" in ics


def test_thai_text_survives_export(tmp_path: Path) -> None:
    out = tmp_path / "deadlines.ics"
    export_ics([_assignment(title="ส่งงาน field trip")], out)
    assert "ส่งงาน field trip" in out.read_text(encoding="utf-8")


def test_long_lines_are_folded_at_75_octets() -> None:
    ics = build_ics([_assignment(title="T" * 200)], NAMES)
    assert max(len(line.encode()) for line in ics.split("\r\n")) <= 75
    assert "T" * 200 in _unfold(ics)


def test_export_writes_crlf_file(tmp_path: Path) -> None:
    out = tmp_path / "deadlines.ics"
    export_ics([_assignment()], out, NAMES)
    content = out.read_bytes()
    assert b"\r\n" in content
    assert content.count(b"BEGIN:VEVENT") == 1


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("BIRDWATCHING AND CONSERVATION [Section 71]", "BIRDWATCHING AND CONSERVATION"),
        ("CHEMISTRY [section 3]", "CHEMISTRY"),
        ("CALCULUS I", "CALCULUS I"),
        ("DATA [2024] STRUCTURES", "DATA [2024] STRUCTURES"),
        ("PHYSICS [Lab]", "PHYSICS [Lab]"),
    ],
)
def test_short_name(name: str, expected: str) -> None:
    assert _short_name(name) == expected
