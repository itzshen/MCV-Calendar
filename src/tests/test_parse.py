"""Offline parser tests against the saved pages in samples/."""

import json
from pathlib import Path

import pytest

from mcvsync.parse import (
    ParseError,
    assignment_page,
    assignment_rows,
    course_names,
    load_more,
)

SAMPLES = Path(__file__).parent.parent.parent / "samples"


def _sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def _page(body: str) -> str:
    return (
        '<table id="cv-assignment-table"><thead><th>x</th></thead><tbody>'
        f"{body}</tbody></table>"
        '<button id="courseville-assignment-list-loadmore"></button>'
    )


ROW = (
    '<tr><td>icon</td><td><a href="?q=courseville/worksheet/1/{id}">{title}</a></td>'
    '<td class="cv-due-col"><div class="sr-only">{due}</div></td></tr>'
)


def test_course_names_parses_real_json() -> None:
    names = course_names(_sample("courses_2026-1.json"))
    assert len(names) == 7
    assert names["86310"] == "BIRDWATCHING AND CONSERVATION [Section 71]"


def test_course_names_empty_data_is_empty() -> None:
    assert course_names('{"data": []}') == {}


@pytest.mark.parametrize("text", ["", "not json", '{"other": []}', "[]"])
def test_course_names_rejects_bad_input(text: str) -> None:
    with pytest.raises(ParseError):
        course_names(text)


def test_assignment_rows_parse_real_page() -> None:
    assignments = assignment_rows(_sample("assignments_86310.html")).assignments
    assert len(assignments) == 5
    first = assignments[0]
    assert first.course_id == "86310"
    assert first.assignment_id == "2176663"
    assert "field trip" in first.title
    assert first.url == ("https://www.mycourseville.com/?q=courseville/worksheet/86310/2176663")
    assert (first.due.year, first.due.month, first.due.day) == (2026, 11, 10)
    assert (first.due.hour, first.due.minute) == (23, 59)
    assert first.key == "86310:2176663"


def test_assignment_rows_are_newest_first() -> None:
    due = [a.due for a in assignment_rows(_sample("assignments_86310.html")).assignments]
    assert due == sorted(due, reverse=True)


def test_assignment_rows_without_table_are_empty() -> None:
    assert assignment_rows(_sample("assignments_81801.html")).assignments == []
    assert assignment_rows("<html></html>") == assignment_rows("  ")


def test_unreadable_due_date_is_counted_not_guessed() -> None:
    html = _page(ROW.format(id=1, title="x", due="Due someday"))
    rows = assignment_rows(html)
    assert rows.assignments == []
    assert (rows.shown, rows.unparsed, rows.skipped) == (1, 1, 0)


def test_row_without_worksheet_link_is_counted() -> None:
    html = _page('<tr><td>quiz</td><td><a href="?q=courseville/quiz/1">q</a></td></tr>')
    rows = assignment_rows(html)
    assert (rows.assignments, rows.shown, rows.skipped) == ([], 1, 1)


def test_page_reports_load_more_state() -> None:
    page = assignment_page(_sample("assignments_68085.html"))
    assert page.has_more is True
    assert page.rows.shown == 5
    assert assignment_page("<html></html>").rows.assignments == []


def test_load_more_success() -> None:
    payload = {"status": 1, "data": {"html": "<tr></tr>"}, "all": False, "next": 10}
    assert load_more(json.dumps(payload)).next == 10
    payload["all"] = True
    assert load_more(json.dumps(payload)).next is None


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        {"status": 0, "data": {"html": ""}},
        {"status": 1, "data": {}},
    ],
)
def test_load_more_rejects_bad_responses(payload: object) -> None:
    with pytest.raises(ParseError):
        load_more(payload if isinstance(payload, str) else json.dumps(payload))
