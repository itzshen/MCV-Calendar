"""Fetching pages from MyCourseVille with disk caching (PLAN.md §P2).

Public API
----------
fetch_course_list_html(session, delay) -> str
fetch_courses_json(session, yearsem, delay) -> str
fetch_course_page(session, course_id, delay) -> str
fetch_assignment_page(session, course_id, delay) -> str
save_samples(session, semester, delay, max_courses) -> None
"""

import json
import logging
import time
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BASE_URL = "https://www.mycourseville.com"

# Verified URL for the semester-list / course-list page (PLAN.md §3.0, §3c).
COURSE_LIST_URL = f"{BASE_URL}/?q=courseville&type=course&role=all"

# JSON endpoint for courses in a specific semester (PLAN.md §3c, unverified).
COURSES_JSON_URL = f"{BASE_URL}/?q=courseville/ajax/cvhomepanel_get_filter"

REQUEST_TIMEOUT = 20

SAMPLES_DIR = Path("samples")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get(session: requests.Session, url: str, delay: float) -> requests.Response:
    """GET a URL, wait *delay* seconds first, return the response.

    Args:
        session: Authenticated requests.Session.
        url: URL to fetch.
        delay: Seconds to sleep before the request (politeness).

    Returns:
        The requests.Response (raise_for_status already called).

    Raises:
        requests.HTTPError: On non-2xx status.
        requests.Timeout: On timeout.
        requests.ConnectionError: If host is unreachable.
    """
    if delay > 0:
        logger.debug("Sleeping %.1fs before GET %s", delay, url)
        time.sleep(delay)
    logger.info("GET %s", url)
    resp = session.get(url, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    return resp


def _post(
    session: requests.Session,
    url: str,
    data: dict,
    delay: float,
) -> requests.Response:
    """POST form data to a URL, wait *delay* seconds first.

    Args:
        session: Authenticated requests.Session.
        url: URL to POST to.
        data: Form data dict.
        delay: Seconds to sleep before the request (politeness).

    Returns:
        The requests.Response (raise_for_status already called).
    """
    if delay > 0:
        logger.debug("Sleeping %.1fs before POST %s", delay, url)
        time.sleep(delay)
    logger.info("POST %s  data keys=%s", url, list(data.keys()))
    resp = session.post(url, data=data, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    return resp


def _save(path: Path, text: str) -> None:
    """Write *text* to *path*, creating parent directories as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    logger.info("Saved %s (%d bytes)", path, len(text.encode("utf-8")))


def _loud_check(text: str, description: str, min_len: int = 200) -> None:
    """Raise if *text* looks suspiciously short or empty.

    Args:
        text: Response body to check.
        description: Human label for error messages.
        min_len: Minimum acceptable byte length.

    Raises:
        ValueError: If the response is too short to be real content.
    """
    if len(text.strip()) < min_len:
        raise ValueError(
            f"{description}: response is suspiciously short "
            f"({len(text.strip())} chars). "
            "The session may be expired or the endpoint may have changed. "
            f"Got: {text[:300]!r}"
        )


# ---------------------------------------------------------------------------
# Public fetch functions
# ---------------------------------------------------------------------------

def fetch_course_list_html(session: requests.Session, delay: float = 3.0) -> str:
    """Fetch the semester/course list page HTML.

    This is the verified logged-in page at COURSE_LIST_URL (PLAN.md §3.0).

    Args:
        session: Authenticated requests.Session.
        delay: Seconds to sleep before the request.

    Returns:
        Raw HTML string.
    """
    resp = _get(session, COURSE_LIST_URL, delay)
    html = resp.text
    _loud_check(html, "course list page")
    return html


def fetch_courses_json(
    session: requests.Session,
    yearsem: str,
    delay: float = 3.0,
) -> str:
    """Fetch the course list JSON for a specific semester.

    POSTs to the AJAX endpoint (PLAN.md §3c). Returns the raw JSON text.
    The endpoint is unverified on the live site; loud failure if the response
    does not look like JSON.

    Args:
        session: Authenticated requests.Session.
        yearsem: Semester value, e.g. "2569/1".
        delay: Seconds to sleep before the request.

    Returns:
        Raw JSON text.

    Raises:
        ValueError: If the response is not valid JSON or looks empty.
    """
    resp = _post(
        session,
        COURSES_JSON_URL,
        data={"yearsem": yearsem, "role": "all", "type": "course"},
        delay=delay,
    )
    text = resp.text
    _loud_check(text, f"courses JSON for {yearsem}", min_len=10)
    # Verify it parses as JSON before returning.
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"courses JSON endpoint for {yearsem!r} returned non-JSON: "
            f"{text[:300]!r}"
        ) from exc
    return text


def fetch_course_page(
    session: requests.Session,
    course_id: str,
    delay: float = 3.0,
) -> str:
    """Fetch a course home page.

    Args:
        session: Authenticated requests.Session.
        course_id: The cv_cid of the course.
        delay: Seconds to sleep before the request.

    Returns:
        Raw HTML string.
    """
    url = f"{BASE_URL}/?q=courseville/course/{course_id}"
    resp = _get(session, url, delay)
    html = resp.text
    _loud_check(html, f"course page {course_id}")
    return html


def fetch_assignment_page(
    session: requests.Session,
    course_id: str,
    delay: float = 3.0,
) -> str:
    """Fetch the assignments page for a course.

    Args:
        session: Authenticated requests.Session.
        course_id: The cv_cid of the course.
        delay: Seconds to sleep before the request.

    Returns:
        Raw HTML string.
    """
    url = f"{BASE_URL}/?q=courseville/course/{course_id}/assignment"
    resp = _get(session, url, delay)
    html = resp.text
    _loud_check(html, f"assignment page {course_id}")
    return html


# ---------------------------------------------------------------------------
# High-level: save all samples for a semester
# ---------------------------------------------------------------------------

def save_samples(
    session: requests.Session,
    semester: str,
    delay: float = 3.0,
    max_courses: int = 2,
) -> None:
    """Fetch and save discovery samples for *semester* to samples/.

    Files saved:
      samples/course_list.html          — semester list page
      samples/courses_<yearsem>.json    — course list JSON for the semester
      samples/course_<cv_cid>.html      — course home page (up to max_courses)
      samples/assignments_<cv_cid>.html — assignment page (up to max_courses)

    Args:
        session: Authenticated requests.Session.
        semester: Semester value passed from --semester flag, e.g. "2569/1".
        delay: Seconds between requests.
        max_courses: Maximum number of course/assignment pages to save.

    Raises:
        ValueError: If the course JSON is empty or unparseable, or if the
                    semester is not found in the JSON response.
        requests.RequestException: On network errors.
    """
    # 1. Course list HTML (semester selector page)
    html = fetch_course_list_html(session, delay=delay)
    _save(SAMPLES_DIR / "course_list.html", html)

    # 2. Course list JSON for the requested semester
    courses_json = fetch_courses_json(session, semester, delay=delay)
    safe_sem = semester.replace("/", "-")
    _save(SAMPLES_DIR / f"courses_{safe_sem}.json", courses_json)

    # Extract course ids from JSON
    data = json.loads(courses_json)
    courses = data.get("data", [])
    if not courses:
        raise ValueError(
            f"Course JSON for semester {semester!r} contained no courses "
            f"(data=[]). Check that --semester matches a real semester value. "
            f"Raw JSON: {courses_json[:400]!r}"
        )

    logger.info(
        "Found %d course(s) in semester %s; saving up to %d.",
        len(courses), semester, max_courses,
    )

    for course in courses[:max_courses]:
        course_id = str(course.get("cv_cid", "")).strip()
        if not course_id:
            logger.warning("Skipping course with no cv_cid: %s", course)
            continue

        # 3. Course home page
        course_html = fetch_course_page(session, course_id, delay=delay)
        _save(SAMPLES_DIR / f"course_{course_id}.html", course_html)

        # 4. Assignments page
        assign_html = fetch_assignment_page(session, course_id, delay=delay)
        _save(SAMPLES_DIR / f"assignments_{course_id}.html", assign_html)

    logger.info("All samples saved to %s/", SAMPLES_DIR)
