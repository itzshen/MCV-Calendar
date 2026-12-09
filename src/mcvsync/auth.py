"""Session-cookie authentication with MyCourseVille (PLAN.md §3.0, P1c).

The cookie value is as sensitive as a password: it comes from ``MCV_SESSION``,
the MCV Cookie Helper extension over loopback, or a hidden prompt (raw value
or pasted cURL), held in memory only, never logged, never a CLI flag.
"""

from __future__ import annotations

import getpass
import logging
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from mcvsync.extension_cookie import enter_pressed, receive_extension_cookie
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


@dataclass(frozen=True)
class ResolvedSessionCookie:
    """A cookie value plus its name and source label (value never logged)."""

    value: str
    cookie_name: str
    source: str


def _env_cookie_name() -> str:
    """Return the configured cookie name (``MCV_SESSION_COOKIE_NAME`` or default)."""
    return os.environ.get("MCV_SESSION_COOKIE_NAME", DEFAULT_COOKIE_NAME)


def parse_pasted_cookie(text: str, cookie_name: str | None) -> tuple[str, str] | None:
    """Extract a ``(name, value)`` session cookie from pasted cURL text.

    Searches for ``<name>=<value>`` pairs, matching ``cookie_name`` exactly
    when given, otherwise the first ``SESS…`` cookie. Returns ``None`` when
    no such pair is present. The text is never logged (it contains secrets).
    """
    name_pattern = re.escape(cookie_name) if cookie_name else r"SESS[A-Za-z0-9_-]*"
    match = re.search(rf"(?<![A-Za-z0-9_-])({name_pattern})=([^;\s'\"]+)", text)
    if match is None:
        return None
    return match.group(1), match.group(2)


def _looks_like_curl(text: str) -> bool:
    """Check whether pasted text is a cURL command rather than a raw value."""
    lowered = text.lower()
    return (
        lowered.startswith("curl")
        or "cookie:" in lowered
        or re.search(r"(^|\s)-b\s", lowered) is not None
    )


def _prompt_cookie() -> ResolvedSessionCookie:
    """Prompt (hidden) for a raw cookie value or a pasted cURL command."""
    text = getpass.getpass("MCV session cookie value or pasted cURL: ").strip()
    if not text:
        raise SystemExit("Error: MCV_SESSION is required (or enter it when prompted).")
    requested = os.environ.get("MCV_SESSION_COOKIE_NAME") or None
    parsed = parse_pasted_cookie(text, requested)
    if parsed is not None:
        name, value = parsed
        return ResolvedSessionCookie(value, name, "prompt (pasted cURL)")
    if _looks_like_curl(text):
        raise SystemExit(
            "Error: the pasted cURL contained no session cookie. Copy the request "
            "again (Network tab -> right-click -> Copy -> Copy as cURL), or paste "
            "only the cookie value."
        )
    return ResolvedSessionCookie(text, _env_cookie_name(), "prompt")


def resolve_session_cookie() -> ResolvedSessionCookie:
    """Resolve the cookie value: env, then extension receiver, then prompt."""
    value = os.environ.get("MCV_SESSION", "").strip()
    if value:
        return ResolvedSessionCookie(value, _env_cookie_name(), "environment (MCV_SESSION)")
    skip_check = enter_pressed if sys.platform == "win32" else None
    log.info(
        "Waiting for MCV Helper extension click in Chrome (up to 60s); "
        "press Enter to skip to the prompt."
    )
    try:
        received = receive_extension_cookie(skip_check=skip_check)
    except OSError as exc:
        log.warning("extension receiver unavailable (%s); falling back to prompt", exc)
        received = None
    if received is not None:
        log.debug("session cookie source=extension name=%s", received.name)
        return ResolvedSessionCookie(received.value, received.name, "extension (Chrome helper)")
    log.warning("no extension cookie received; falling back to prompt")
    return _prompt_cookie()


def get_session_value() -> str:
    """Return the cookie value from ``resolve_session_cookie`` (see there)."""
    return resolve_session_cookie().value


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
            "MCV session is missing or expired. Log in to MCV in Chrome, click "
            "the MCV Helper extension during the next run (or press Enter and "
            f"paste a fresh {DEFAULT_COOKIE_NAME} cookie value / Copy-as-cURL), "
            f"or set MCV_SESSION. The response was saved to {DEBUG_HTML}."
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
