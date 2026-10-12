"""Session-cookie authentication with MyCourseVille (PLAN.md §3.0).

Password login (/api/chulalogin) is gone (404). Authentication reuses the
owner's browser session cookie, read from the MCV_SESSION environment variable
or prompted with getpass.

Public API
----------
get_session_value() -> str
make_session(value, cookie_name) -> requests.Session
validate_session(session) -> list[str]
"""

import getpass
import logging
import os
from pathlib import Path

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants  (selectors/regexes in one place per AGENTS.md convention)
# ---------------------------------------------------------------------------

BASE_URL = "https://www.mycourseville.com"

# Verified URL for the logged-in course list page (PLAN.md §3.0 and §3c).
COURSE_LIST_URL = f"{BASE_URL}/?q=courseville&type=course&role=all"

# Default SESS… cookie name. Drupal derives it from the domain so it should be
# stable, but the owner can override it with MCV_SESSION_COOKIE_NAME.
DEFAULT_COOKIE_NAME = "SESSeb912a58562fbbdf6ad5e9a19524d1c0"

REQUEST_TIMEOUT = 20

# CSS selector for the semester <select> – used to confirm we are logged in
# and to return available semester values.
_YEARSEM_SELECT = "select#all-yearsem-select"

# Path for saving the response HTML when validation fails (gitignored).
_DEBUG_HTML_PATH = Path("samples/debug_login_failure.html")


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class SessionExpiredError(RuntimeError):
    """Raised when the MCV session cookie is missing, wrong, or expired."""


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------

def get_session_value() -> str:
    """Read the MCV session cookie value from the environment or prompt.

    Reads MCV_SESSION; if unset or empty, falls back to a hidden getpass
    prompt. Never accepts the value as a CLI flag.

    Returns:
        The raw cookie value string.

    Raises:
        SystemExit: If the value is empty after prompting.
    """
    value = os.environ.get("MCV_SESSION", "").strip()
    if not value:
        value = getpass.getpass(
            "MCV session cookie value (MCV_SESSION not set): "
        ).strip()
    if not value:
        raise SystemExit(
            "Error: MCV session cookie value is required. "
            "Set the MCV_SESSION environment variable or enter it when prompted."
        )
    return value


def make_session(
    value: str,
    cookie_name: str | None = None,
) -> requests.Session:
    """Build an authenticated requests.Session from a raw cookie value.

    Sets the SESS… cookie plus has_js=1 for www.mycourseville.com.
    The cookie value is never logged.

    Args:
        value: The raw MCV session cookie value.
        cookie_name: Cookie name to use. Defaults to DEFAULT_COOKIE_NAME;
                     can be overridden by MCV_SESSION_COOKIE_NAME env var.

    Returns:
        A requests.Session ready to make authenticated requests.
    """
    if cookie_name is None:
        cookie_name = os.environ.get(
            "MCV_SESSION_COOKIE_NAME", DEFAULT_COOKIE_NAME
        )

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        }
    )
    session.cookies.set(cookie_name, value, domain="www.mycourseville.com", path="/")
    session.cookies.set("has_js", "1", domain="www.mycourseville.com", path="/")

    logger.debug("Session built with cookie name: %s", cookie_name)
    return session


def validate_session(session: requests.Session) -> list[str]:
    """Validate the session by fetching the course list page.

    GETs COURSE_LIST_URL and checks for the semester <select> element that
    is only present when logged in. This check is language-independent (it
    targets an element id, not display text).

    On any validation failure, saves the response HTML to
    samples/debug_login_failure.html for the owner to inspect.

    Args:
        session: A requests.Session built by make_session().

    Returns:
        List of semester values (the <option> values from the year/sem
        select), e.g. ["2569/1", "2568/2"]. Non-empty on success.

    Raises:
        SessionExpiredError: If the page does not look like a logged-in page.
        requests.Timeout: If the request times out.
        requests.ConnectionError: If the host is unreachable.
        requests.HTTPError: If the server returns a non-2xx status.
    """
    logger.debug("Validating session: GET %s", COURSE_LIST_URL)

    try:
        resp = session.get(COURSE_LIST_URL, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
    except (requests.Timeout, requests.ConnectionError, requests.HTTPError):
        # Re-raise network errors as-is so callers can distinguish them from
        # an expired session.
        raise

    soup = BeautifulSoup(resp.text, "html.parser")
    select = soup.select_one(_YEARSEM_SELECT)

    if select is None:
        _save_debug_html(resp.text)
        raise SessionExpiredError(
            "MCV session is missing or expired. "
            "Log in in your browser, copy a fresh value from the "
            f"{DEFAULT_COOKIE_NAME} cookie, and set MCV_SESSION. "
            f"The response HTML has been saved to {_DEBUG_HTML_PATH} "
            "for inspection."
        )

    semesters = [
        opt["value"]
        for opt in select.find_all("option")
        if opt.get("value", "").strip()
    ]

    if not semesters:
        _save_debug_html(resp.text)
        raise SessionExpiredError(
            f"Found {_YEARSEM_SELECT} but it contained no semester options. "
            "The page structure may have changed. "
            f"Response HTML saved to {_DEBUG_HTML_PATH}."
        )

    logger.debug("Session valid. Semesters found: %s", semesters)
    return semesters


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _save_debug_html(html: str) -> None:
    """Save response HTML for debugging. Never raises."""
    try:
        _DEBUG_HTML_PATH.parent.mkdir(parents=True, exist_ok=True)
        _DEBUG_HTML_PATH.write_text(html, encoding="utf-8")
        logger.debug("Debug HTML saved to %s", _DEBUG_HTML_PATH)
    except OSError as exc:
        logger.warning("Could not save debug HTML: %s", exc)
