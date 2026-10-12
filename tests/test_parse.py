"""Tests for parse.py — all against real sample files in samples/."""

import json
import pytest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from mcvsync.parse import (
    parse_course_list,
    parse_assignment_list,
    unparsed_row_count,
    parse_loadmore_indicator,
    parse_loadmore_response,
    LoadMoreError,
)

SAMPLES = Path(__file__).parent.parent / "samples"


class TestParseCourseList:
    def test_parses_real_json(self) -> None:
        """samples/courses_2026-1.json contains 7 courses."""
        text = (SAMPLES / "courses_2026-1.json").read_text(encoding="utf-8")
        courses = parse_course_list(text)
        assert len(courses) == 7

    def test_course_fields(self) -> None:
        """First course is 86310 BIRDWATCHING AND CONSERVATION."""
        text = (SAMPLES / "courses_2026-1.json").read_text(encoding="utf-8")
        courses = parse_course_list(text)
        c = courses[0]
        assert c.course_id == "86310"
        assert c.name == "BIRDWATCHING AND CONSERVATION [Section 71]"
        assert c.semester == "2026/1"
        assert "courseville/course/86310" in c.url

    def test_empty_json_returns_empty_list(self) -> None:
        courses = parse_course_list('{"data": []}')
        assert courses == []

    def test_empty_string_returns_empty_list(self) -> None:
        assert parse_course_list("") == []

    def test_whitespace_only_returns_empty_list(self) -> None:
        assert parse_course_list("   \n  ") == []

    def test_invalid_json_raises(self) -> None:
        with pytest.raises(ValueError, match="invalid JSON"):
            parse_course_list("not json at all")

    def test_missing_data_key_raises(self) -> None:
        with pytest.raises(ValueError, match="'data'"):
            parse_course_list('{"other": []}')


class TestParseLoadMore:
    def test_parse_loadmore_indicator_detects_more_items(self) -> None:
        """samples/assignments_68085.html shows 5 items from 83 and has a button."""
        text = (SAMPLES / "assignments_68085.html").read_text(encoding="utf-8")
        has_more, rows_on_page, total_published = parse_loadmore_indicator(text)
        assert has_more is True
        assert rows_on_page == 5
        assert total_published == 83

    def test_parse_loadmore_indicator_all_items_shown(self) -> None:
        """assignments_86310.html shows 5 items from 6 and button exists."""
        text = (SAMPLES / "assignments_86310.html").read_text(encoding="utf-8")
        has_more, rows_on_page, total_published = parse_loadmore_indicator(text)
        assert has_more is True
        assert rows_on_page == 5
        assert total_published == 6

    def test_parse_loadmore_indicator_no_table(self) -> None:
        txt = "<html></html>"
        has_more, rows_on_page, total_published = parse_loadmore_indicator(txt)
        assert has_more is False
        assert rows_on_page == 0
        assert total_published == 0

    def test_parse_loadmore_response_success(self) -> None:
        payload = {
            "status": 1,
            "data": {"html": "<tr><td>row</td></tr>"},
            "all": False,
            "next": 10,
            "loadmoremsg": "Showing 10 items from 83 published items.",
        }
        rows_html, next_offset, all_loaded = parse_loadmore_response(json.dumps(payload))
        assert rows_html == "<tr><td>row</td></tr>"
        assert next_offset == 10
        assert all_loaded is False

    def test_parse_loadmore_response_all_loaded(self) -> None:
        payload = {
            "status": 1,
            "data": {"html": "<tr></tr>"},
            "all": True,
            "next": 15,
        }
        rows_html, next_offset, all_loaded = parse_loadmore_response(json.dumps(payload))
        assert all_loaded is True
        assert next_offset == 0
        assert rows_html == "<tr></tr>"

    def test_parse_loadmore_response_invalid_json(self) -> None:
        with pytest.raises(LoadMoreError):
            parse_loadmore_response("not json")

    def test_parse_loadmore_response_bad_status(self) -> None:
        payload = {"status": 0, "data": {"html": ""}}
        with pytest.raises(LoadMoreError):
            parse_loadmore_response(json.dumps(payload))

    def test_parse_loadmore_response_missing_data_html(self) -> None:
        payload = {"status": 1, "data": {}}
        with pytest.raises(LoadMoreError):
            parse_loadmore_response(json.dumps(payload))

class TestParseAssignmentList:
    def test_parses_real_file(self) -> None:
        """samples/assignments_86310.html: all 5 rows have worksheet links and due dates."""
        text = (SAMPLES / "assignments_86310.html").read_text(encoding="utf-8")
        assignments = parse_assignment_list(text)
        assert len(assignments) == 5

    def test_assignment_fields(self) -> None:
        """First row: ส่งงาน field trip, course_id=86310, assignment_id=2176663."""
        text = (SAMPLES / "assignments_86310.html").read_text(encoding="utf-8")
        assignments = parse_assignment_list(text)
        a = assignments[0]
        assert a.course_id == "86310"
        assert a.assignment_id == "2176663"
        assert "field trip" in a.title
        assert a.url == "https://www.mycourseville.com/?q=courseville/worksheet/86310/2176663"
        assert a.due.year == 2026
        assert a.due.month == 11
        assert a.due.day == 10
        assert a.due.hour == 23
        assert a.due.minute == 59

    def test_dedup_key_format(self) -> None:
        """Dedup key must be course_id:assignment_id."""
        text = (SAMPLES / "assignments_86310.html").read_text(encoding="utf-8")
        assignments = parse_assignment_list(text)
        for a in assignments:
            assert a.dedup_key == f"{a.course_id}:{a.assignment_id}"

    def test_no_table_returns_empty_list(self) -> None:
        """assignments_81801.html has no assignment table."""
        text = (SAMPLES / "assignments_81801.html").read_text(encoding="utf-8")
        assignments = parse_assignment_list(text)
        assert assignments == []

    def test_empty_html_returns_empty_list(self) -> None:
        assert parse_assignment_list("<html><body></body></html>") == []

    def test_whitespace_only_returns_empty_list(self) -> None:
        assert parse_assignment_list("  \n  ") == []

    def test_unparsed_row_count_zero_on_good_file(self) -> None:
        """assignments_86310.html has no unparseable rows."""
        text = (SAMPLES / "assignments_86310.html").read_text(encoding="utf-8")
        assert unparsed_row_count(text) == 0

    def test_sorting_is_descending_by_due(self) -> None:
        """Assignments come in descending due-date order from the page."""
        text = (SAMPLES / "assignments_86310.html").read_text(encoding="utf-8")
        assignments = parse_assignment_list(text)
        due_dates = [a.due for a in assignments]
        assert due_dates == sorted(due_dates, reverse=True)
