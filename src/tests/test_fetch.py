"""Offline tests for fetch.py: no network, no cookie."""

import json
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from mcvsync.dates import BANGKOK
from mcvsync.fetch import (
    COURSES_JSON_URL,
    Client,
    fetch_courses,
    fetch_rows,
    load,
    save_samples,
)
from mcvsync.models import Samples
from mcvsync.parse import ParseError

NOW = datetime(2026, 12, 7, tzinfo=BANGKOK)

COURSES_JSON = json.dumps(
    {
        "data": [
            {"cv_cid": "111", "title": "Calculus", "year": "2026", "semester": "1"},
            {"cv_cid": "222", "title": "Physics", "year": "2026", "semester": "1"},
        ]
    }
)
LONG_HTML = "<html>" + "x" * 300 + "</html>"
ROW = (
    '<tr><td>i</td><td><a href="?q=courseville/worksheet/1/{id}">{title}</a></td>'
    '<td class="cv-due-col"><div class="sr-only">{due}</div></td></tr>'
)


def _row(n: int, due: str = "01 January 2027 at 12:00") -> str:
    return ROW.format(id=n, title=f"assignment {n}", due=f"Due on {due}")


def _page(*rows: str) -> str:
    return (
        '<table id="cv-assignment-table"><tbody>' + "".join(rows) + "</tbody></table>"
        '<button id="courseville-assignment-list-loadmore"></button>'
    )


def _response(text: str) -> MagicMock:
    response = MagicMock()
    response.text = text
    response.raise_for_status = MagicMock()
    return response


def _session() -> MagicMock:
    return MagicMock(spec=requests.Session)


def _batch(rows: str, *, next_offset: int | None) -> str:
    payload: dict[str, object] = {
        "status": 1,
        "data": {"html": rows},
        "all": next_offset is None,
    }
    if next_offset is not None:
        payload["next"] = next_offset
    return json.dumps(payload)


class FakeClient(Client):
    """A Client with canned HTTP responses, for fetch_rows tests."""

    def __init__(self, page: str = "", responses: list[str] | None = None) -> None:
        super().__init__(MagicMock(), delay=0)
        self.page = page
        self.responses = list(responses or [])
        self.posts: list[dict[str, str]] = []

    def get(self, url: str) -> str:
        return self.page

    def post(
        self,
        url: str,
        data: dict[str, str],
        headers: dict[str, str] | None = None,
    ) -> str:
        self.posts.append(data)
        if not self.responses:
            return json.dumps({"status": 1, "data": {"html": ""}, "all": True})
        return self.responses.pop(0)


def test_client_get_uses_timeout_and_returns_body() -> None:
    session = _session()
    session.get.return_value = _response(LONG_HTML)
    assert Client(session, delay=0).get("https://example.test/x") == LONG_HTML
    assert session.get.call_args[1]["timeout"] == 20


def test_client_post_sends_form_and_headers() -> None:
    session = _session()
    session.post.return_value = _response("ok")
    Client(session, delay=0).post("https://example.test/x", {"a": "b"}, {"X": "1"})
    kwargs = session.post.call_args[1]
    assert kwargs["data"] == {"a": "b"}
    assert kwargs["headers"] == {"X": "1"}
    assert kwargs["timeout"] == 20


def test_fetch_courses_posts_to_json_endpoint() -> None:
    session = _session()
    session.post.return_value = _response(COURSES_JSON)
    courses = fetch_courses(Client(session, delay=0), "2026/1")
    assert courses == {"111": "Calculus", "222": "Physics"}
    assert session.post.call_args[0][0] == COURSES_JSON_URL
    assert session.post.call_args[1]["data"] == {
        "yearsem": "2026/1",
        "role": "all",
        "type": "course",
    }


def test_fetch_courses_fails_loudly_on_short_body() -> None:
    session = _session()
    session.post.return_value = _response("tiny")
    with pytest.raises(ParseError, match="only 4 chars"):
        fetch_courses(Client(session, delay=0), "2026/1")


def test_fetch_rows_stops_early_when_page_is_past() -> None:
    client = FakeClient(_page(_row(1, "01 January 2026 at 12:00")))
    rows = fetch_rows(client, "1", include_past=False, now=NOW)
    assert len(rows.assignments) == 1
    assert client.posts == []  # no load-more call at all


def test_fetch_rows_loads_batches_until_done() -> None:
    client = FakeClient(
        _page(_row(1), _row(2)),
        [_batch(_row(3), next_offset=None)],
    )
    rows = fetch_rows(client, "1", include_past=False, now=NOW)
    assert [a.assignment_id for a in rows.assignments] == ["1", "2", "3"]
    assert (rows.shown, client.posts) == (3, [{"cv_cid": "1", "next": "2"}])


def test_fetch_rows_stops_when_next_does_not_advance() -> None:
    client = FakeClient(_page(_row(1)), [_batch(_row(2), next_offset=1)])
    rows = fetch_rows(client, "1", include_past=True, now=NOW)
    assert (len(rows.assignments), len(client.posts)) == (2, 1)


def test_fetch_rows_respects_call_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mcvsync.fetch.MAX_LOAD_MORE_CALLS", 2)
    client = FakeClient(
        _page(_row(1)),
        [_batch(_row(2), next_offset=2), _batch(_row(3), next_offset=3)],
    )
    rows = fetch_rows(client, "1", include_past=True, now=NOW)
    assert (len(rows.assignments), len(client.posts)) == (3, 2)


def test_save_samples_writes_all_files(tmp_path: Path) -> None:
    session = _session()
    session.get.return_value = _response(LONG_HTML)
    session.post.return_value = _response(COURSES_JSON)
    with patch("mcvsync.fetch.SAMPLES_DIR", tmp_path):
        paths = save_samples(Client(session, delay=0), "2026/1", max_courses=1)
    assert {path.name for path in paths} == {
        "course_list.html",
        "courses_2026-1.json",
        "course_111.html",
        "assignments_111.html",
    }


def test_save_samples_raises_on_empty_course_list(tmp_path: Path) -> None:
    session = _session()
    session.get.return_value = _response(LONG_HTML)
    session.post.return_value = _response(json.dumps({"data": []}))
    with (
        patch("mcvsync.fetch.SAMPLES_DIR", tmp_path),
        pytest.raises(ParseError, match="is empty"),
    ):
        save_samples(Client(session, delay=0), "2026/1")


def test_save_samples_keeps_thai_text(tmp_path: Path) -> None:
    session = _session()
    session.get.return_value = _response("<html>" + "ภาษาไทย " * 40 + "</html>")
    session.post.return_value = _response(COURSES_JSON)
    with patch("mcvsync.fetch.SAMPLES_DIR", tmp_path):
        save_samples(Client(session, delay=0), "2026/1", max_courses=1)
    assert "ภาษาไทย" in (tmp_path / "course_list.html").read_text(encoding="utf-8")


def test_load_samples_filters_and_sorts(tmp_path: Path) -> None:
    (tmp_path / "courses_2026-1.json").write_text(COURSES_JSON, encoding="utf-8")
    (tmp_path / "assignments_1.html").write_text(
        _page(_row(9, "01 January 2099 at 12:00"), _row(8, "01 January 2000 at 12:00")),
        encoding="utf-8",
    )
    upcoming = load(Samples(directory=tmp_path), include_past=False)
    assert [a.assignment_id for a in upcoming.assignments] == ["9"]
    assert upcoming.courses == {"111": "Calculus", "222": "Physics"}

    everything = load(Samples(directory=tmp_path), include_past=True)
    assert [a.assignment_id for a in everything.assignments] == ["8", "9"]


def test_load_missing_samples_dir_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="samples directory not found"):
        load(Samples(directory=tmp_path / "missing"), include_past=True)
