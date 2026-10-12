"""Tests for HTML/JSON parsers (P4)."""

import pytest

from mcvsync.parse import parse_course_list, parse_assignment_list


class TestParseCourseList:
    @pytest.mark.skip(reason="P4: parse_course_list not yet implemented")
    def test_empty_json(self) -> None:
        result = parse_course_list('{"data": []}')
        assert result == []

    @pytest.mark.skip(reason="P4: parse_course_list not yet implemented")
    def test_none_input(self) -> None:
        """Empty string should return empty list (not raise)."""
        result = parse_course_list("")
        assert result == []


class TestParseAssignmentList:
    @pytest.mark.skip(reason="P4: parse_assignment_list not yet implemented")
    def test_empty_html(self) -> None:
        result = parse_assignment_list("<html><body></body></html>")
        assert result == []

    @pytest.mark.skip(reason="P4: parse_assignment_list not yet implemented")
    def test_none_input(self) -> None:
        """Empty string should return empty list (not raise)."""
        result = parse_assignment_list("")
        assert result == []