"""Offline tests for fetch.py (no network, no real cookie)."""

import json
import pytest
import requests
from unittest.mock import MagicMock, call, patch

from mcvsync.fetch import (
    fetch_course_list_html,
    fetch_courses_json,
    fetch_course_page,
    fetch_assignment_page,
    save_samples,
    COURSE_LIST_URL,
    COURSES_JSON_URL,
    BASE_URL,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_response(text: str, status: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.text = text
    resp.raise_for_status = MagicMock()
    if status >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(
            str(status), response=resp
        )
    return resp


def _make_session() -> MagicMock:
    return MagicMock(spec=requests.Session)


LONG_HTML = "<html>" + "x" * 300 + "</html>"

COURSES_JSON = json.dumps({
    "data": [
        {"cv_cid": "111", "course_no": "2110101", "title": "Calculus"},
        {"cv_cid": "222", "course_no": "2110102", "title": "Physics"},
    ]
})

EMPTY_COURSES_JSON = json.dumps({"data": []})


# ---------------------------------------------------------------------------
# fetch_course_list_html
# ---------------------------------------------------------------------------

class TestFetchCourseListHtml:
    def test_calls_correct_url(self) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        fetch_course_list_html(session, delay=0)
        session.get.assert_called_once()
        assert session.get.call_args[0][0] == COURSE_LIST_URL

    def test_returns_html(self) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        result = fetch_course_list_html(session, delay=0)
        assert result == LONG_HTML

    def test_raises_on_short_response(self) -> None:
        session = _make_session()
        session.get.return_value = _mock_response("<html>tiny</html>")
        with pytest.raises(ValueError, match="suspiciously short"):
            fetch_course_list_html(session, delay=0)

    def test_passes_timeout(self) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        fetch_course_list_html(session, delay=0)
        _, kwargs = session.get.call_args
        assert "timeout" in kwargs


# ---------------------------------------------------------------------------
# fetch_courses_json
# ---------------------------------------------------------------------------

class TestFetchCoursesJson:
    def test_calls_json_endpoint(self) -> None:
        session = _make_session()
        session.post.return_value = _mock_response(COURSES_JSON)
        fetch_courses_json(session, "2569/1", delay=0)
        session.post.assert_called_once()
        assert session.post.call_args[0][0] == COURSES_JSON_URL

    def test_sends_correct_form_data(self) -> None:
        session = _make_session()
        session.post.return_value = _mock_response(COURSES_JSON)
        fetch_courses_json(session, "2569/1", delay=0)
        data = session.post.call_args[1]["data"]
        assert data == {"yearsem": "2569/1", "role": "all", "type": "course"}

    def test_returns_raw_json_text(self) -> None:
        session = _make_session()
        session.post.return_value = _mock_response(COURSES_JSON)
        result = fetch_courses_json(session, "2569/1", delay=0)
        assert result == COURSES_JSON

    def test_raises_on_non_json(self) -> None:
        session = _make_session()
        session.post.return_value = _mock_response("not json at all!!!!!")
        with pytest.raises(ValueError, match="non-JSON"):
            fetch_courses_json(session, "2569/1", delay=0)


# ---------------------------------------------------------------------------
# fetch_course_page
# ---------------------------------------------------------------------------

class TestFetchCoursePage:
    def test_calls_correct_url(self) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        fetch_course_page(session, "111", delay=0)
        url = session.get.call_args[0][0]
        assert url == f"{BASE_URL}/?q=courseville/course/111"

    def test_returns_html(self) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        assert fetch_course_page(session, "111", delay=0) == LONG_HTML


# ---------------------------------------------------------------------------
# fetch_assignment_page
# ---------------------------------------------------------------------------

class TestFetchAssignmentPage:
    def test_calls_correct_url(self) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        fetch_assignment_page(session, "111", delay=0)
        url = session.get.call_args[0][0]
        assert url == f"{BASE_URL}/?q=courseville/course/111/assignment"

    def test_returns_html(self) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        assert fetch_assignment_page(session, "111", delay=0) == LONG_HTML


# ---------------------------------------------------------------------------
# save_samples
# ---------------------------------------------------------------------------

class TestSaveSamples:
    def test_saves_expected_files(self, tmp_path: pytest.TempPathFactory) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        session.post.return_value = _mock_response(COURSES_JSON)

        with patch("mcvsync.fetch.SAMPLES_DIR", tmp_path):
            save_samples(session, "2569/1", delay=0, max_courses=2)

        assert (tmp_path / "course_list.html").exists()
        assert (tmp_path / "courses_2569-1.json").exists()
        assert (tmp_path / "course_111.html").exists()
        assert (tmp_path / "assignments_111.html").exists()
        assert (tmp_path / "course_222.html").exists()
        assert (tmp_path / "assignments_222.html").exists()

    def test_respects_max_courses(self, tmp_path: pytest.TempPathFactory) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        session.post.return_value = _mock_response(COURSES_JSON)

        with patch("mcvsync.fetch.SAMPLES_DIR", tmp_path):
            save_samples(session, "2569/1", delay=0, max_courses=1)

        assert (tmp_path / "course_111.html").exists()
        assert not (tmp_path / "course_222.html").exists()

    def test_raises_on_empty_course_list(self, tmp_path: pytest.TempPathFactory) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        session.post.return_value = _mock_response(EMPTY_COURSES_JSON)

        with patch("mcvsync.fetch.SAMPLES_DIR", tmp_path):
            with pytest.raises(ValueError, match="no courses"):
                save_samples(session, "2569/1", delay=0)

    def test_files_are_utf8(self, tmp_path: pytest.TempPathFactory) -> None:
        thai_html = "<html>" + "ภาษาไทย " * 30 + "</html>"
        session = _make_session()
        session.get.return_value = _mock_response(thai_html)
        session.post.return_value = _mock_response(COURSES_JSON)

        with patch("mcvsync.fetch.SAMPLES_DIR", tmp_path):
            save_samples(session, "2569/1", delay=0, max_courses=1)

        content = (tmp_path / "course_list.html").read_text(encoding="utf-8")
        assert "ภาษาไทย" in content

    def test_semester_used_in_json_filename(self, tmp_path: pytest.TempPathFactory) -> None:
        session = _make_session()
        session.get.return_value = _mock_response(LONG_HTML)
        session.post.return_value = _mock_response(COURSES_JSON)

        with patch("mcvsync.fetch.SAMPLES_DIR", tmp_path):
            save_samples(session, "2568/2", delay=0, max_courses=1)

        assert (tmp_path / "courses_2568-2.json").exists()
