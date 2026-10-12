"""Fetching pages from MyCourseVille with disk caching (PLAN.md §P2).

Public API
----------
fetch_course_list_html(session, delay) -> str
fetch_courses_json(session, yearsem, delay) -> str
fetch_course_page(session, course_id, delay) -> str
fetch_assignment_page(session, course_id, delay) -> str
fetch_all_assignments(session, course_id, include_past, delay) -> list[Assignment]
save_samples(session, semester, delay, max_courses) -> None
"""

import json
import logging
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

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


# ---------------------------------------------------------------------------
# P4b: fetch all assignments with load-more pagination
# ---------------------------------------------------------------------------

# Endpoint for load-more batches (PLAN.md §3e).
LOADMORE_URL = f"{BASE_URL}/?q=courseville/ajax/loadmoreassignmentrows"

# Hard cap on load-more calls per course (PLAN.md §3e).
_LOADMORE_MAX_CALLS = 50

_BANGKOK = ZoneInfo("Asia/Bangkok")


def fetch_all_assignments(
    session: requests.Session,
    course_id: str,
    include_past: bool = False,
    delay: float = 3.0,
) -> list:
    """Fetch all assignments for a course, following load-more pagination.

    Fetches the assignments page, then calls the load-more endpoint repeatedly
    until all items are loaded or the stop-early condition is met.

    Stop-early rule (PLAN.md §3e): in default mode (include_past=False), stop
    loading as soon as the last parseable row in a batch is already past due.
    Rows are sorted newest-first, so once the last row is past the rest are
    older still.

    Hard cap: at most _LOADMORE_MAX_CALLS (50) load-more requests per course.

    Args:
        session:      Authenticated requests.Session.
        course_id:    The cv_cid of the course.
        include_past: If True load all batches regardless of due dates.
        delay:        Seconds to sleep between every request (politeness).

    Returns:
        list[Assignment] — all assignments collected (may include past ones
        if include_past=True, otherwise only those not yet past due on the
        initial page are guaranteed; stop-early may keep some past-due rows
        from earlier batches that were loaded before the cutoff was detected).

    Raises:
        ValueError:              If the initial page looks empty/invalid.
        requests.RequestException: On network errors.
        LoadMoreError:           If a load-more response is malformed.
    """
    from mcvsync.parse import (
        parse_assignment_list,
        parse_loadmore_indicator,
        parse_loadmore_response,
        LoadMoreError,
    )

    # 1. Fetch and parse the first page.
    page_html = fetch_assignment_page(session, course_id, delay=delay)
    assignments: list = list(parse_assignment_list(page_html))

    has_more, rows_on_page, total_published = parse_loadmore_indicator(page_html)

    if not has_more:
        logger.info(
            "fetch_all_assignments: course %s — %d row(s), no more pages.",
            course_id, len(assignments),
        )
        return assignments

    logger.info(
        "fetch_all_assignments: course %s — %d row(s) on page, %d total published.",
        course_id, rows_on_page, total_published,
    )

    # 2. Check stop-early on the initial page before making any extra calls.
    now = datetime.now(_BANGKOK)
    if not include_past and assignments and assignments[-1].due < now:
        logger.info(
            "fetch_all_assignments: course %s — last row of initial page is past due; "
            "stopping early (use --include-past to load all).",
            course_id,
        )
        return assignments

    # 3. Load-more loop.
    next_offset = rows_on_page
    referer = f"{BASE_URL}/?q=courseville/course/{course_id}/assignment"
    calls = 0

    while True:
        if calls >= _LOADMORE_MAX_CALLS:
            logger.warning(
                "fetch_all_assignments: course %s — reached %d-call cap; stopping.",
                course_id, _LOADMORE_MAX_CALLS,
            )
            break

        time.sleep(delay)
        logger.info(
            "fetch_all_assignments: course %s — load-more call %d, next=%d",
            course_id, calls + 1, next_offset,
        )
        resp = session.post(
            LOADMORE_URL,
            data={"cv_cid": course_id, "next": next_offset},
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": referer,
            },
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        calls += 1

        rows_html, new_next, all_loaded = parse_loadmore_response(resp.text)

        # Guard against empty html or a non-advancing next pointer.
        if not rows_html.strip():
            logger.warning(
                "fetch_all_assignments: course %s — empty html in batch %d; stopping.",
                course_id, calls,
            )
            break
        if not all_loaded and new_next <= next_offset:
            logger.warning(
                "fetch_all_assignments: course %s — next did not advance "
                "(%d -> %d); stopping to avoid a loop.",
                course_id, next_offset, new_next,
            )
            break

        # Parse the fragment: wrap in <table id="cv-assignment-table"> so the
        # parser finds the table and all rows (the parser selects
        # table#cv-assignment-table, so we must keep the id).
        batch = parse_assignment_list(f"<table id='cv-assignment-table'>{rows_html}</table>")
        assignments.extend(batch)

        # Report rows with no worksheet link (quiz/survey rows).
        # parse_assignment_list already logs a warning for unparseable due text;
        # here we check for rows that were dropped due to no worksheet link.
        soup_fragment = __import__("bs4").BeautifulSoup(
            f"<table id='cv-assignment-table'>{rows_html}</table>", "html.parser"
        )
        total_trs = len([
            tr for tr in soup_fragment.find_all("tr")
            if tr.find("td")  # skip any stray header-like rows
        ])
        non_worksheet = total_trs - len(batch)
        if non_worksheet > 0:
            logger.warning(
                "fetch_all_assignments: course %s — batch %d had %d row(s) "
                "with no courseville/worksheet/ link (quiz/survey?).",
                course_id, calls, non_worksheet,
            )

        if all_loaded:
            logger.info(
                "fetch_all_assignments: course %s — all items loaded after %d call(s).",
                course_id, calls,
            )
            break

        # Stop-early: rows are newest-first; if the last parseable row in this
        # batch is already past due, everything after it is older still.
        if not include_past and batch and batch[-1].due < now:
            logger.info(
                "fetch_all_assignments: course %s — last row of batch %d is past due; "
                "stopping early.",
                course_id, calls,
            )
            break

        next_offset = new_next

    # Sanity check: if we loaded everything, compare against published count.
    if total_published and len(assignments) != total_published:
        logger.warning(
            "fetch_all_assignments: course %s — parsed %d assignment(s) but "
            "page reported %d published items.",
            course_id, len(assignments), total_published,
        )

    return assignments
