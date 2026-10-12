"""Offline tests for auth.py (no network, no real cookie)."""

import pytest
import requests
from unittest.mock import MagicMock, patch

from mcvsync.auth import (
    make_session,
    validate_session,
    SessionExpiredError,
    DEFAULT_COOKIE_NAME,
    COURSE_LIST_URL,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _mock_response(html: str, status: int = 200) -> MagicMock:
    """Build a fake requests.Response with the given HTML body."""
    resp = MagicMock()
    resp.status_code = status
    resp.text = html
    resp.raise_for_status = MagicMock()
    if status >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(
            f"{status}", response=resp
        )
    return resp


LOGGED_IN_HTML = """
<html><body>
  <select id="all-yearsem-select">
    <option value="">-- เลือก --</option>
    <option value="2569/1">2569/1</option>
    <option value="2568/2">2568/2</option>
  </select>
</body></html>
"""

LOGGED_OUT_HTML = """
<html><body>
  <p>Please log in.</p>
</body></html>
"""

EMPTY_SELECT_HTML = """
<html><body>
  <select id="all-yearsem-select"></select>
</body></html>
"""


# ---------------------------------------------------------------------------
# make_session
# ---------------------------------------------------------------------------

class TestMakeSession:
    def test_sets_session_cookie(self) -> None:
        session = make_session("dummy_value")
        names = [c.name for c in session.cookies]
        assert DEFAULT_COOKIE_NAME in names

    def test_sets_has_js(self) -> None:
        session = make_session("dummy_value")
        names = [c.name for c in session.cookies]
        assert "has_js" in names

    def test_custom_cookie_name(self) -> None:
        session = make_session("dummy_value", cookie_name="MY_COOKIE")
        names = [c.name for c in session.cookies]
        assert "MY_COOKIE" in names
        assert DEFAULT_COOKIE_NAME not in names

    def test_cookie_name_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MCV_SESSION_COOKIE_NAME", "ENV_COOKIE")
        session = make_session("dummy_value")
        names = [c.name for c in session.cookies]
        assert "ENV_COOKIE" in names

    def test_cookie_value_not_in_logs(self, caplog: pytest.LogCaptureFixture) -> None:
        secret = "super_secret_cookie_value_xyz"
        with caplog.at_level("DEBUG"):
            make_session(secret)
        for record in caplog.records:
            assert secret not in record.getMessage()


# ---------------------------------------------------------------------------
# validate_session – success
# ---------------------------------------------------------------------------

class TestValidateSessionSuccess:
    def test_returns_semester_list(self) -> None:
        session = make_session("dummy")
        with patch.object(session, "get", return_value=_mock_response(LOGGED_IN_HTML)):
            semesters = validate_session(session)
        assert semesters == ["2569/1", "2568/2"]

    def test_calls_correct_url(self) -> None:
        session = make_session("dummy")
        with patch.object(session, "get", return_value=_mock_response(LOGGED_IN_HTML)) as mock_get:
            validate_session(session)
        mock_get.assert_called_once()
        assert mock_get.call_args[0][0] == COURSE_LIST_URL

    def test_filters_empty_option_values(self) -> None:
        session = make_session("dummy")
        with patch.object(session, "get", return_value=_mock_response(LOGGED_IN_HTML)):
            semesters = validate_session(session)
        # The blank "-- เลือก --" option must not appear
        assert "" not in semesters


# ---------------------------------------------------------------------------
# validate_session – expired / logged-out
# ---------------------------------------------------------------------------

class TestValidateSessionFailure:
    def test_raises_on_logged_out_page(self, tmp_path: pytest.TempPathFactory) -> None:
        session = make_session("dummy")
        with patch.object(session, "get", return_value=_mock_response(LOGGED_OUT_HTML)):
            with patch("mcvsync.auth._DEBUG_HTML_PATH", tmp_path / "debug.html"):
                with pytest.raises(SessionExpiredError):
                    validate_session(session)

    def test_raises_on_empty_select(self, tmp_path: pytest.TempPathFactory) -> None:
        session = make_session("dummy")
        with patch.object(session, "get", return_value=_mock_response(EMPTY_SELECT_HTML)):
            with patch("mcvsync.auth._DEBUG_HTML_PATH", tmp_path / "debug.html"):
                with pytest.raises(SessionExpiredError):
                    validate_session(session)

    def test_saves_debug_html_on_failure(self, tmp_path: pytest.TempPathFactory) -> None:
        session = make_session("dummy")
        debug_path = tmp_path / "debug.html"
        with patch.object(session, "get", return_value=_mock_response(LOGGED_OUT_HTML)):
            with patch("mcvsync.auth._DEBUG_HTML_PATH", debug_path):
                with pytest.raises(SessionExpiredError):
                    validate_session(session)
        assert debug_path.exists()
        assert "Please log in" in debug_path.read_text(encoding="utf-8")

    def test_propagates_timeout(self) -> None:
        session = make_session("dummy")
        with patch.object(session, "get", side_effect=requests.Timeout):
            with pytest.raises(requests.Timeout):
                validate_session(session)

    def test_propagates_connection_error(self) -> None:
        session = make_session("dummy")
        with patch.object(session, "get", side_effect=requests.ConnectionError):
            with pytest.raises(requests.ConnectionError):
                validate_session(session)

    def test_propagates_http_error(self) -> None:
        session = make_session("dummy")
        with patch.object(session, "get", return_value=_mock_response("", status=403)):
            with pytest.raises(requests.HTTPError):
                validate_session(session)
