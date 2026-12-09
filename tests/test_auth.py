"""Offline tests for auth.py (no network, no real cookie)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from mcvsync.auth import (
    DEFAULT_COOKIE_NAME,
    SessionExpiredError,
    make_session,
    validate_session,
)
from mcvsync.fetch import COURSE_LIST_URL

LOGGED_IN = """
<html><body><select id="all-yearsem-select">
  <option value="">-- choose --</option>
  <option value="2569/1">2569/1</option>
  <option value="2568/2">2568/2</option>
</select></body></html>
"""
LOGGED_OUT = "<html><body><p>Please log in.</p></body></html>"


def _response(html: str) -> MagicMock:
    response = MagicMock()
    response.text = html
    response.raise_for_status = MagicMock()
    return response


def test_make_session_sets_cookies() -> None:
    session = make_session("dummy_value")
    names = {cookie.name for cookie in session.cookies}
    assert names == {DEFAULT_COOKIE_NAME, "has_js"}


def test_make_session_honours_custom_and_env_names(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "MY_COOKIE" in {c.name for c in make_session("v", "MY_COOKIE").cookies}
    monkeypatch.setenv("MCV_SESSION_COOKIE_NAME", "ENV_COOKIE")
    assert "ENV_COOKIE" in {c.name for c in make_session("v").cookies}


def test_make_session_never_logs_the_value(caplog: pytest.LogCaptureFixture) -> None:
    secret = "super_secret_cookie_value"
    with caplog.at_level("DEBUG"):
        make_session(secret)
    assert all(secret not in record.getMessage() for record in caplog.records)


def test_validate_session_returns_semesters() -> None:
    session = make_session("dummy")
    with patch.object(session, "get", return_value=_response(LOGGED_IN)) as get:
        assert validate_session(session) == ["2569/1", "2568/2"]
    assert get.call_args[0][0] == COURSE_LIST_URL


@pytest.mark.parametrize("html", [LOGGED_OUT, '<select id="all-yearsem-select"></select>'])
def test_validate_session_rejects_logged_out_pages(html: str, tmp_path: Path) -> None:
    session = make_session("dummy")
    debug = tmp_path / "debug.html"
    with (
        patch.object(session, "get", return_value=_response(html)),
        patch("mcvsync.auth.DEBUG_HTML", debug),
        pytest.raises(SessionExpiredError),
    ):
        validate_session(session)
    assert debug.exists()


@pytest.mark.parametrize("error", [requests.Timeout, requests.ConnectionError])
def test_validate_session_propagates_network_errors(error: type[Exception]) -> None:
    session = make_session("dummy")
    with patch.object(session, "get", side_effect=error), pytest.raises(error):
        validate_session(session)
