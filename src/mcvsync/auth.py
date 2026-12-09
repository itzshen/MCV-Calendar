"""Session-cookie authentication with MyCourseVille (PLAN.md §3.0).

The cookie value is as sensitive as a password: it is read from ``MCV_SESSION``
(or a hidden prompt), never logged, and never accepted as a CLI flag.
"""

from __future__ import annotations

import getpass
import logging
import os
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from mcvsync.fetch import COURSE_LIST_URL

log = logging.getLogger(__name__)

DEFAULT_COOKIE_NAME = "SESSeb912a58562fbbdf6ad5e9a19524d1c0"
TIMEOUT = 20
YEARSEM_SELECT = "select#all-yearsem-select"
DEBUG_HTML = Path("samples/debug_login_failure.html")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class SessionExpiredError(RuntimeError):
    """The MCV session cookie is missing, wrong, or expired."""


def get_session_value() -> str:
    """Read the cookie value from ``MCV_SESSION``, prompting if it is unset."""
    value = os.environ.get("MCV_SESSION", "").strip()
    if not value:
        value = getpass.getpass("MCV session cookie value (MCV_SESSION not set): ").strip()
    if not value:
        raise SystemExit("Error: MCV_SESSION is required (or enter it when prompted).")
    return value


def make_session(value: str, cookie_name: str | None = None) -> requests.Session:
    """Build an authenticated session from a raw cookie value.

    The cookie name defaults to ``MCV_SESSION_COOKIE_NAME`` or
    ``DEFAULT_COOKIE_NAME``.  The value is never logged.
    """
    name = cookie_name or os.environ.get("MCV_SESSION_COOKIE_NAME", DEFAULT_COOKIE_NAME)
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    session.cookies.set(name, value, domain="www.mycourseville.com", path="/")
    session.cookies.set("has_js", "1", domain="www.mycourseville.com", path="/")
    log.debug("session built with cookie name %s", name)
    return session


def validate_session(session: requests.Session) -> list[str]:
    """Check the session and return the semester values it can see.

    Detection uses an element id, not English UI text.  On failure the body is
    saved to ``samples/debug_login_failure.html`` so the owner can inspect it.
    Network errors propagate unchanged, so they are never reported as expiry.
    """
    response = session.get(COURSE_LIST_URL, timeout=TIMEOUT)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    select = soup.select_one(YEARSEM_SELECT)
    semesters = [
        value
        for option in (select.find_all("option") if select else [])
        if (value := str(option.get("value", "")).strip())
    ]
    if not semesters:
        _save_debug(response.text)
        raise SessionExpiredError(
            "MCV session is missing or expired. Log in in your browser, copy a "
            f"fresh value of the {DEFAULT_COOKIE_NAME} cookie, and set MCV_SESSION. "
            f"The response was saved to {DEBUG_HTML}."
        )
    log.debug("session valid; %d semester(s) visible", len(semesters))
    return semesters


def _save_debug(html: str) -> None:
    try:
        DEBUG_HTML.parent.mkdir(parents=True, exist_ok=True)
        DEBUG_HTML.write_text(html, encoding="utf-8")
        log.debug("debug HTML saved to %s", DEBUG_HTML)
    except OSError as exc:
        log.warning("could not save debug HTML: %s", exc)
