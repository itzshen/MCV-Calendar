"""Offline tests for outputs/ics.py (P5, built on the ``ics`` library)."""

import re
import warnings
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mcvsync.models import Assignment
from mcvsync.outputs.ics import (
    build_ics,
    export_ics,
    _uid,
    _short_course_name,
)

BANGKOK = ZoneInfo("Asia/Bangkok")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_assignment(
    course_id: str = "86310",
    assignment_id: str = "2176657",
    title: str = "Test Assignment",
    due_year: int = 2026,
    due_month: int = 10,
    due_day: int = 6,
    due_hour: int = 23,
    due_minute: int = 59,
    url: str = "https://www.mycourseville.com/?q=courseville/worksheet/86310/2176657",
    description: str | None = None,
) -> Assignment:
    due = datetime(due_year, due_month, due_day, due_hour, due_minute, tzinfo=BANGKOK)
    return Assignment(
        course_id=course_id,
        assignment_id=assignment_id,
        title=title,
        url=url,
        due=due,
        description=description,
    )


def _unfold(ics_text: str) -> str:
    """Remove RFC 5545 line folding so substring checks work on long lines."""
    return ics_text.replace("\r\n ", "")


COURSE_NAMES = {"86310": "BIRDWATCHING AND CONSERVATION", "99999": "OTHER COURSE"}


# ---------------------------------------------------------------------------
# _uid
# ---------------------------------------------------------------------------

class TestUid:
    def test_stable_across_calls(self) -> None:
        assert _uid("86310:2176657") == _uid("86310:2176657")

    def test_different_keys_differ(self) -> None:
        assert _uid("86310:2176657") != _uid("86310:2176658")

    def test_ends_with_mcv_sync(self) -> None:
        assert _uid("86310:2176657").endswith("@mcv-sync")

    def test_hex_prefix(self) -> None:
        uid = _uid("86310:2176657")
        hex_part = uid.split("@")[0]
        assert re.fullmatch(r"[0-9a-f]{64}", hex_part)


# ---------------------------------------------------------------------------
# build_ics — structure
# ---------------------------------------------------------------------------

class TestBuildIcs:
    def test_returns_string(self) -> None:
        ics = build_ics([_make_assignment()])
        assert isinstance(ics, str)

    def test_begins_and_ends_correctly(self) -> None:
        ics = build_ics([_make_assignment()])
        assert ics.startswith("BEGIN:VCALENDAR\r\n")
        assert ics.rstrip("\r\n").endswith("END:VCALENDAR")

    def test_crlf_line_endings(self) -> None:
        ics = build_ics([_make_assignment()])
        # No bare LF (every \n must be preceded by \r)
        assert "\r\n" in ics
        lines = ics.split("\r\n")
        for line in lines[:-1]:  # last element after final CRLF is empty
            assert "\n" not in line

    def test_version_and_prodid(self) -> None:
        ics = build_ics([_make_assignment()])
        assert "VERSION:2.0" in ics
        assert "PRODID:-//mcv-sync" in ics

    def test_one_vevent_per_assignment(self) -> None:
        assignments = [_make_assignment(), _make_assignment(assignment_id="9999999")]
        ics = build_ics(assignments)
        assert ics.count("BEGIN:VEVENT") == 2
        assert ics.count("END:VEVENT") == 2

    def test_empty_list_produces_valid_calendar(self) -> None:
        ics = build_ics([])
        assert "BEGIN:VCALENDAR" in ics
        assert "BEGIN:VEVENT" not in ics

    def test_uid_present_and_stable(self) -> None:
        a = _make_assignment()
        ics1 = _unfold(build_ics([a]))
        ics2 = _unfold(build_ics([a]))
        uid = _uid(a.dedup_key)
        assert f"UID:{uid}" in ics1
        assert f"UID:{uid}" in ics2

    def test_summary_includes_course_name(self) -> None:
        a = _make_assignment()
        ics = _unfold(build_ics([a], course_names=COURSE_NAMES))
        assert "SUMMARY:[BIRDWATCHING AND CONSERVATION] Test Assignment" in ics

    def test_summary_falls_back_to_course_id(self) -> None:
        a = _make_assignment()
        ics = _unfold(build_ics([a], course_names={}))
        assert "SUMMARY:[86310] Test Assignment" in ics

    def test_url_in_description(self) -> None:
        a = _make_assignment()
        ics = build_ics([a])
        assert a.url in ics

    def test_url_property_present(self) -> None:
        a = _make_assignment()
        ics = build_ics([a])
        assert f"URL:{a.url}" in ics

    def test_dtend_is_due_time(self) -> None:
        # Due 06 Oct 2026 23:59 Bangkok = 16:59 UTC; library serializes in UTC.
        a = _make_assignment()
        ics = build_ics([a])
        assert "20261006T165900Z" in ics

    def test_dtstart_is_30_minutes_before_due(self) -> None:
        # 30 min before due = 23:29 Bangkok = 16:29 UTC.
        a = _make_assignment()
        ics = build_ics([a])
        assert "20261006T162900Z" in ics

    def test_valarm_present(self) -> None:
        ics = build_ics([_make_assignment()])
        assert "BEGIN:VALARM" in ics
        assert "END:VALARM" in ics

    def test_valarm_trigger_is_one_day(self) -> None:
        ics = build_ics([_make_assignment()])
        assert "TRIGGER:-P1D" in ics

    def test_description_field_included_when_set(self) -> None:
        a = _make_assignment(description="Extra notes here")
        ics = build_ics([a])
        assert "Extra notes here" in ics

    def test_special_chars_escaped(self) -> None:
        a = _make_assignment(title="Quiz, Test; Final\\Exam")
        ics = _unfold(build_ics([a], course_names=COURSE_NAMES))
        # Comma and semicolon must be escaped in SUMMARY
        assert "Quiz\\, Test\\; Final\\\\Exam" in ics

    def test_dtstamp_is_utc(self) -> None:
        ics = build_ics([_make_assignment()])
        # DTSTAMP must end with Z
        m = re.search(r"DTSTAMP:(\S+)", ics)
        assert m is not None
        assert m.group(1).endswith("Z")

    def test_multiple_courses(self) -> None:
        a1 = _make_assignment(course_id="86310", assignment_id="111")
        a2 = _make_assignment(course_id="99999", assignment_id="222")
        ics = _unfold(build_ics([a1, a2], course_names=COURSE_NAMES))
        assert "BIRDWATCHING AND CONSERVATION" in ics
        assert "OTHER COURSE" in ics

    def test_no_future_warning_from_library(self) -> None:
        # The ics library emits FutureWarning via str(Component) internally;
        # build_ics must silence it so CLI/test output stays clean.
        with warnings.catch_warnings():
            warnings.simplefilter("error", FutureWarning)
            build_ics([_make_assignment()])


# ---------------------------------------------------------------------------
# _short_course_name
# ---------------------------------------------------------------------------

class TestShortCourseName:
    def test_strips_section_suffix(self) -> None:
        assert (
            _short_course_name("BIRDWATCHING AND CONSERVATION [Section 71]")
            == "BIRDWATCHING AND CONSERVATION"
        )

    def test_leaves_name_without_suffix_untouched(self) -> None:
        assert _short_course_name("CALCULUS I") == "CALCULUS I"

    def test_leaves_non_trailing_brackets_untouched(self) -> None:
        assert _short_course_name("DATA [2024] STRUCTURES") == "DATA [2024] STRUCTURES"

    def test_leaves_trailing_non_section_brackets_untouched(self) -> None:
        assert _short_course_name("PHYSICS [Lab]") == "PHYSICS [Lab]"

    def test_case_insensitive_section(self) -> None:
        assert _short_course_name("CHEMISTRY [section 3]") == "CHEMISTRY"

    def test_build_ics_uses_full_title_without_truncation(self) -> None:
        a = _make_assignment(title="T" * 100)
        ics = _unfold(build_ics([a], course_names=COURSE_NAMES))
        m = re.search(r"SUMMARY:(.+?)\r", ics)
        assert m is not None
        assert m.group(1) == f"[BIRDWATCHING AND CONSERVATION] {'T' * 100}"

    def test_build_ics_strips_section_in_summary(self) -> None:
        a = _make_assignment()
        names = {"86310": "BIRDWATCHING AND CONSERVATION [Section 71]"}
        ics = _unfold(build_ics([a], course_names=names))
        assert "SUMMARY:[BIRDWATCHING AND CONSERVATION] Test Assignment" in ics
        assert "[Section 71]" not in ics.split("SUMMARY:")[1].split("\r\n")[0]


# ---------------------------------------------------------------------------
# export_ics — file writing
# ---------------------------------------------------------------------------

class TestExportIcs:
    def test_writes_file(self, tmp_path) -> None:
        out = str(tmp_path / "deadlines.ics")
        export_ics([_make_assignment()], out)
        from pathlib import Path
        assert Path(out).exists()

    def test_file_is_utf8(self, tmp_path) -> None:
        a = _make_assignment(title="ส่งงาน field trip")
        out = str(tmp_path / "deadlines.ics")
        export_ics([a], out)
        from pathlib import Path
        content = Path(out).read_text(encoding="utf-8")
        assert "field trip" in content

    def test_file_contains_same_events(self, tmp_path) -> None:
        # DTSTAMP differs per call, so compare event content, not raw bytes.
        a = _make_assignment()
        out = str(tmp_path / "deadlines.ics")
        export_ics([a], out, course_names=COURSE_NAMES)
        from pathlib import Path
        content = _unfold(Path(out).read_text(encoding="utf-8"))
        assert f"UID:{_uid(a.dedup_key)}" in content
        assert "SUMMARY:[BIRDWATCHING AND CONSERVATION] Test Assignment" in content
        assert content.count("BEGIN:VEVENT") == 1
