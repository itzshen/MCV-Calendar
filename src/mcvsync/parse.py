"""Parsing HTML/JSON from MyCourseVille into dataclasses (PLAN.md §P4).

All selectors and regexes are kept at the top of this module.

Public API
----------
parse_course_list(json_text: str) -> list[Course]
parse_assignment_list(html: str) -> list[Assignment]
parse_loadmore_indicator(html: str) -> tuple[bool, int, int]
parse_loadmore_response(json_text: str) -> tuple[str, int, bool]
"""

import json
import logging
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from mcvsync.dates import parse_mcv_datetime
from mcvsync.models import Assignment, Course

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Selectors / regexes — all in one place
# ---------------------------------------------------------------------------

BASE_URL = "https://www.mycourseville.com/"

# CSS selector for all rows in the assignment table (no tbody — see PLAN.md §3d).
_ASSIGNMENT_TABLE = "table#cv-assignment-table"

# href fragment that identifies a worksheet link.
_WORKSHEET_FRAGMENT = "courseville/worksheet/"

# Regex to extract course_id (A) and assignment_id (B) from the worksheet href.
# href shape: ?q=courseville/worksheet/{A}/{B}
_WORKSHEET_RE = re.compile(r"courseville/worksheet/(\w+)/(\w+)")

# Load-more element ids (verified from samples/assignments_68085.html).
_LOADMORE_BUTTON_ID = "courseville-assignment-list-loadmore"
_LOADMORE_MSG_ID = "courseville-assignment-list-loadmore-msg"

# Parses "Showing 5 items from 83 published items." -> 83
_LOADMORE_TOTAL_RE = re.compile(r"from\s+(\d+)\s+published\s+items", re.IGNORECASE)


# ---------------------------------------------------------------------------
# parse_course_list
# ---------------------------------------------------------------------------

def parse_course_list(json_text: str) -> list[Course]:
    """Parse the course list JSON from the semester AJAX endpoint.

    Expected shape (verified from samples/courses_2026-1.json):
      {"data": [{"cv_cid": "86310", "course_no": "2303150",
                 "title": "...", "year": "2026", "semester": "1", ...}, ...]}

    Args:
        json_text: Raw JSON text from the course-list endpoint.

    Returns:
        List of Course objects, empty list on empty or blank input.

    Raises:
        ValueError: If json_text is non-empty but not valid JSON, or if the
                    top-level "data" key is missing.
    """
    if not json_text or not json_text.strip():
        return []

    try:
        payload = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"parse_course_list: invalid JSON: {exc}") from exc

    if "data" not in payload:
        raise ValueError(
            f"parse_course_list: expected top-level 'data' key, "
            f"got keys: {list(payload.keys())}"
        )

    courses: list[Course] = []
    for item in payload["data"]:
        course_id = str(item.get("cv_cid", "")).strip()
        if not course_id:
            logger.warning("parse_course_list: skipping item with no cv_cid: %s", item)
            continue

        year = item.get("year", "")
        semester = item.get("semester", "")
        sem_str = f"{year}/{semester}" if year and semester else None

        courses.append(Course(
            course_id=course_id,
            name=str(item.get("title", "")).strip(),
            semester=sem_str,
            url=f"{BASE_URL}?q=courseville/course/{course_id}",
        ))

    return courses


# ---------------------------------------------------------------------------
# parse_assignment_list
# ---------------------------------------------------------------------------

def parse_assignment_list(html: str) -> list[Assignment]:
    """Parse the assignments page HTML into a list of Assignment objects.

    Selector: table#cv-assignment-table tr  (no tbody, see PLAN.md §3d).
    Rows without a worksheet link are silently skipped (they are header rows
    or rows of a different type). Rows whose due sr-only text exists but
    fails to parse are counted and a warning is logged; the CLI should print
    a summary of unparsed rows.

    Args:
        html: Raw HTML of the assignments page.

    Returns:
        List of Assignment objects (all rows with a parseable due date).
        Empty list if the table is absent or contains no valid rows.
    """
    if not html or not html.strip():
        return []

    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one(_ASSIGNMENT_TABLE)
    if table is None:
        logger.debug("parse_assignment_list: table#cv-assignment-table not found")
        return []

    assignments: list[Assignment] = []
    unparsed_count = 0

    for tr in table.find_all("tr"):
        # Skip rows with no worksheet link (header rows, etc.)
        ws_anchor = None
        for a in tr.find_all("a", href=True):
            if _WORKSHEET_FRAGMENT in a["href"]:
                ws_anchor = a
                break
        if ws_anchor is None:
            continue

        # Extract course_id and assignment_id from href
        href = ws_anchor["href"]
        ws_match = _WORKSHEET_RE.search(href)
        if not ws_match:
            logger.warning(
                "parse_assignment_list: worksheet href has unexpected shape: %r", href
            )
            continue
        course_id, assignment_id = ws_match.group(1), ws_match.group(2)

        # Resolve relative href to absolute URL
        url = urljoin(BASE_URL, href)

        # Title from the anchor text
        title = ws_anchor.get_text(strip=True)

        # Due date from td.cv-due-col > div.sr-only
        due_td = tr.find("td", class_="cv-due-col")
        if due_td is None:
            # No due cell at all — skip silently
            continue
        due_sr = due_td.find("div", class_="sr-only")
        due_text = due_sr.get_text(strip=True) if due_sr else ""

        if not due_text:
            # No due text — skip silently per spec
            continue

        due_dt = parse_mcv_datetime(due_text)
        if due_dt is None:
            unparsed_count += 1
            # Warning already emitted by parse_mcv_datetime
            continue

        assignments.append(Assignment(
            course_id=course_id,
            assignment_id=assignment_id,
            title=title,
            url=url,
            due=due_dt,
        ))

    if unparsed_count:
        logger.warning(
            "parse_assignment_list: %d row(s) had due text that could not be parsed.",
            unparsed_count,
        )

    return assignments


# ---------------------------------------------------------------------------
# parse_loadmore_indicator
# ---------------------------------------------------------------------------

def parse_loadmore_indicator(html: str) -> tuple[bool, int, int]:
    """Detect whether the page has more items to load, and return counts.

    Checks for the presence of the load-more button
    (id="courseville-assignment-list-loadmore") and reads the total published
    count from the loadmore-msg span. Verified against
    samples/assignments_68085.html (5 rows shown, 83 total) and
    samples/assignments_86310.html (5 rows shown, 6 total).

    Args:
        html: Raw HTML of the assignments page.

    Returns:
        (has_more, rows_on_page, total_published) where:
          has_more        — True if the load-more button is present
          rows_on_page    — number of data rows already in the HTML
          total_published — total count from the "Showing N from M" message,
                            or 0 if the message is absent/unparseable
    """
    if not html or not html.strip():
        return False, 0, 0

    soup = BeautifulSoup(html, "html.parser")

    table = soup.select_one(_ASSIGNMENT_TABLE)
    if table is None:
        return False, 0, 0

    data_rows = [
        tr for tr in table.find_all("tr")
        if tr.find("a", href=lambda h: h and _WORKSHEET_FRAGMENT in h)
    ]
    rows_on_page = len(data_rows)

    has_more = soup.find(id=_LOADMORE_BUTTON_ID) is not None

    total_published = 0
    msg_tag = soup.find(id=_LOADMORE_MSG_ID)
    if msg_tag:
        m = _LOADMORE_TOTAL_RE.search(msg_tag.get_text())
        if m:
            total_published = int(m.group(1))

    return has_more, rows_on_page, total_published


# ---------------------------------------------------------------------------
# parse_loadmore_response
# ---------------------------------------------------------------------------

class LoadMoreError(Exception):
    """Raised when a load-more response is invalid or signals failure."""


def parse_loadmore_response(json_text: str) -> tuple[str, int, bool]:
    """Parse a single load-more AJAX response (PLAN.md §3e).

    Expected JSON shape:
      {"status": 1,
       "data": {"html": "<tr>...</tr>"},
       "all": false,
       "next": 10,
       "loadmoremsg": "Showing 10 items from 83 published items."}

    Args:
        json_text: Raw JSON text from the loadmore endpoint.

    Returns:
        (rows_html, next_offset, all_loaded) where:
          rows_html   — the HTML fragment containing the new <tr> rows
          next_offset — the value to pass as "next" in the following request
                        (0 when all_loaded is True)
          all_loaded  — True when no more items remain

    Raises:
        LoadMoreError: If json_text is not valid JSON, status != 1, or the
                       expected keys are missing.
    """
    try:
        payload = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise LoadMoreError(
            f"load-more response is not valid JSON: {exc}. "
            f"Got: {json_text[:200]!r}"
        ) from exc

    if payload.get("status") != 1:
        raise LoadMoreError(
            f"load-more response has status={payload.get('status')!r} (expected 1). "
            f"Full response: {json_text[:300]!r}"
        )

    data = payload.get("data")
    if not isinstance(data, dict) or "html" not in data:
        raise LoadMoreError(
            f"load-more response missing data.html. "
            f"Keys present: {list(payload.keys())!r}"
        )

    rows_html: str = data["html"]
    all_loaded: bool = bool(payload.get("all", False))
    # next is only meaningful when more items remain
    next_offset: int = int(payload["next"]) if not all_loaded and "next" in payload else 0

    return rows_html, next_offset, all_loaded


def unparsed_row_count(html: str) -> int:
    """Return the number of rows with due text that failed to parse.

    Convenience helper for the CLI summary line.

    Args:
        html: Raw HTML of the assignments page.

    Returns:
        Count of skipped rows with unparseable due text.
    """
    # Re-run the parse and count warnings — simpler than threading state out.
    # For the CLI we call parse_assignment_list and compare lengths separately.
    # This function exists so the CLI can call it without re-implementing logic.
    if not html or not html.strip():
        return 0

    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one(_ASSIGNMENT_TABLE)
    if table is None:
        return 0

    count = 0
    for tr in table.find_all("tr"):
        ws_anchor = None
        for a in tr.find_all("a", href=True):
            if _WORKSHEET_FRAGMENT in a["href"]:
                ws_anchor = a
                break
        if ws_anchor is None:
            continue
        due_td = tr.find("td", class_="cv-due-col")
        if due_td is None:
            continue
        due_sr = due_td.find("div", class_="sr-only")
        due_text = due_sr.get_text(strip=True) if due_sr else ""
        if due_text and parse_mcv_datetime(due_text) is None:
            count += 1
    return count
