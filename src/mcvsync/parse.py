"""Pure HTML/JSON parsers for MyCourseVille (PLAN.md §3d, §3e).

Every selector and regex lives in this module.  Functions take text and return
dataclasses, so they are fully testable against ``samples/``.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Literal, cast
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from mcvsync.dates import parse_due
from mcvsync.models import Assignment

log = logging.getLogger(__name__)

BASE_URL = "https://www.mycourseville.com/"
TABLE_ID = "cv-assignment-table"
WORKSHEET = "courseville/worksheet/"
WORKSHEET_RE = re.compile(r"courseville/worksheet/(\w+)/(\w+)")
LOADMORE_BUTTON_ID = "courseville-assignment-list-loadmore"


class ParseError(ValueError):
    """An MCV response did not have the expected shape."""


@dataclass(frozen=True, slots=True)
class Rows:
    """Data rows of an assignment table (a whole page or one loaded batch)."""

    assignments: list[Assignment]
    shown: int = 0  # data rows seen, including quizzes and skipped rows
    unparsed: int = 0  # worksheet rows whose due text was unreadable
    skipped: int = 0  # data rows with no worksheet link

    def merge(self, other: Rows) -> Rows:
        """Concatenate two row sets, summing their counters."""
        return Rows(
            self.assignments + other.assignments,
            shown=self.shown + other.shown,
            unparsed=self.unparsed + other.unparsed,
            skipped=self.skipped + other.skipped,
        )


@dataclass(frozen=True, slots=True)
class Page:
    """An assignments page plus its load-more indicator."""

    rows: Rows
    has_more: bool


@dataclass(frozen=True, slots=True)
class Batch:
    """One load-more response. ``next`` is ``None`` when nothing remains."""

    html: str
    next: int | None


def course_names(json_text: str) -> dict[str, str]:
    """Parse the semester AJAX response into ``cv_cid -> course title``."""
    payload = _json_object(json_text, "course list")
    items = payload.get("data")
    if not isinstance(items, list):
        raise ParseError(f"course list: expected 'data' list, got {type(items).__name__}")
    names: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        course_id = str(item.get("cv_cid", "")).strip()
        if not course_id:
            log.warning("course list: item has no cv_cid: %r", item)
            continue
        names[course_id] = str(item.get("title", "")).strip()
    return names


def assignment_rows(html: str) -> Rows:
    """Parse assignment rows from a page or a load-more fragment."""
    return assignment_page(html).rows


def assignment_page(html: str) -> Page:
    """Parse an assignments page and derive its load-more state."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one(f"table#{TABLE_ID}")
    if table is None:
        return Page(Rows([]), has_more=False)
    return Page(_rows(table), has_more=soup.find(id=LOADMORE_BUTTON_ID) is not None)


def load_more(json_text: str) -> Batch:
    """Parse a load-more AJAX response.

    Raises ``ParseError`` when the server reports a failure or the shape
    changes, rather than returning an empty batch silently.
    """
    payload = _json_object(json_text, "load-more")
    if payload.get("status") != 1:
        raise ParseError(f"load-more failed with status={payload.get('status')!r}")
    data = payload.get("data")
    rows = data.get("html") if isinstance(data, dict) else None
    if not isinstance(rows, str):
        raise ParseError("load-more response has no data.html")
    nxt = payload.get("next")
    if payload.get("all") is True:
        return Batch(rows, None)
    if not isinstance(nxt, int):
        raise ParseError("load-more response has no numeric 'next'")
    return Batch(rows, nxt)


def _rows(table: Tag) -> Rows:
    assignments: list[Assignment] = []
    shown = unparsed = skipped = 0
    for tr in table.find_all("tr"):
        if tr.find("td") is None:
            continue  # header row
        shown += 1
        parsed = _row(tr)
        if isinstance(parsed, Assignment):
            assignments.append(parsed)
        elif parsed == "skipped":
            skipped += 1
        else:
            unparsed += 1
    return Rows(assignments, shown=shown, unparsed=unparsed, skipped=skipped)


def _row(tr: Tag) -> Assignment | Literal["skipped", "unparsed"]:
    """Return the assignment for a row, or why the row was dropped."""
    anchor = _worksheet_anchor(tr)
    if anchor is None:
        return "skipped"
    href = anchor.get("href")
    if not isinstance(href, str):
        return "skipped"
    match = WORKSHEET_RE.search(href)
    if match is None:
        return "skipped"

    due_text = _sr_text(tr.find("td", class_="cv-due-col"))
    if not due_text:
        return "skipped"  # no deadline at all: not a deadline row
    due = parse_due(due_text)
    if due is None:
        log.warning("unreadable due date %r in %r", due_text, anchor.get_text(strip=True))
        return "unparsed"

    return Assignment(
        course_id=match.group(1),
        assignment_id=match.group(2),
        title=anchor.get_text(strip=True),
        url=urljoin(BASE_URL, href),
        due=due,
    )


def _worksheet_anchor(tr: Tag) -> Tag | None:
    for anchor in tr.find_all("a"):
        href = anchor.get("href")
        if isinstance(href, str) and WORKSHEET in href:
            return anchor
    return None


def _sr_text(cell: Tag | None) -> str:
    if cell is None:
        return ""
    sr_only = cell.find("div", class_="sr-only")
    return sr_only.get_text(strip=True) if isinstance(sr_only, Tag) else ""


def _json_object(json_text: str, what: str) -> dict[str, Any]:
    try:
        payload: object = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ParseError(f"{what}: invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ParseError(f"{what}: expected a JSON object, got {type(payload).__name__}")
    return cast("dict[str, Any]", payload)
