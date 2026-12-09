"""MyCourseVille HTTP access, sample saving, and Snapshot loading."""

from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from mcvsync import parse
from mcvsync.dates import BANGKOK
from mcvsync.models import Live, Samples, Snapshot, Source
from mcvsync.parse import ParseError

if TYPE_CHECKING:
    from collections.abc import Iterator

    import requests

log = logging.getLogger(__name__)

BASE_URL = "https://www.mycourseville.com"
COURSE_LIST_URL = f"{BASE_URL}/?q=courseville&type=course&role=all"
COURSES_JSON_URL = f"{BASE_URL}/?q=courseville/ajax/cvhomepanel_get_filter"
LOADMORE_URL = f"{BASE_URL}/?q=courseville/ajax/loadmoreassignmentrows"
SAMPLES_DIR = Path("samples")
TIMEOUT = 20
MAX_LOAD_MORE_CALLS = 50


def course_url(course_id: str) -> str:
    """URL of a course home page."""
    return f"{BASE_URL}/?q=courseville/course/{course_id}"


def assignment_url(course_id: str) -> str:
    """URL of a course's assignments page."""
    return f"{course_url(course_id)}/assignment"


class Client:
    """A session that sleeps before every request and always sets a timeout."""

    def __init__(self, session: requests.Session, delay: float = 3.0) -> None:
        self.session = session
        self.delay = delay

    def get(self, url: str) -> str:
        """GET a URL and return its body."""
        self._ready("GET", url)
        response = self.session.get(url, timeout=TIMEOUT)
        response.raise_for_status()
        return response.text

    def post(
        self,
        url: str,
        data: dict[str, str],
        headers: dict[str, str] | None = None,
    ) -> str:
        """POST form data and return the body."""
        self._ready("POST", url)
        response = self.session.post(url, data=data, headers=headers, timeout=TIMEOUT)
        response.raise_for_status()
        return response.text

    def _ready(self, method: str, url: str) -> None:
        if self.delay > 0:
            time.sleep(self.delay)
        log.info("%s %s", method, url)


def load(source: Source, *, include_past: bool) -> Snapshot:
    """Load courses and assignments from the sample directory or live MCV.

    Past-due rows are dropped unless ``include_past`` is set, and the result
    is sorted by due date.  The returned ``unparsed``/``skipped`` counters let
    the CLI report rows that were not turned into assignments.
    """
    now = datetime.now(BANGKOK)
    match source:
        case Samples(directory=directory):
            courses, rows = _from_samples(directory)
        case Live(session=session, semester=semester, delay=delay):
            client = Client(session, delay)
            courses = fetch_courses(client, semester)
            rows = parse.Rows([])
            for course_id, name in courses.items():
                log.info("fetching assignments for %s (%s)", course_id, name)
                rows = rows.merge(fetch_rows(client, course_id, include_past=include_past, now=now))
    upcoming = [a for a in rows.assignments if include_past or a.due >= now]
    return Snapshot(
        courses,
        sorted(upcoming, key=lambda assignment: assignment.due),
        unparsed=rows.unparsed,
        skipped=rows.skipped,
    )


def fetch_courses(client: Client, semester: str) -> dict[str, str]:
    """Fetch the course list for one semester as ``cv_cid -> title``."""
    return parse.course_names(_courses_json(client, semester))


def fetch_rows(
    client: Client,
    course_id: str,
    *,
    include_past: bool,
    now: datetime,
) -> parse.Rows:
    """Fetch a course's assignment page and, when needed, its older batches."""
    page = parse.assignment_page(
        _expect(client.get(assignment_url(course_id)), f"assignments {course_id}")
    )
    rows = page.rows
    if not page.has_more or (not include_past and _all_past(rows, now)):
        return rows

    for batch in _more_batches(client, course_id, rows.shown):
        rows = rows.merge(batch)
        if not include_past and _all_past(batch, now):
            break
    return rows


def save_samples(client: Client, semester: str, max_courses: int = 2) -> list[Path]:
    """Save the discovery pages for one semester to ``samples/``.

    Files: ``course_list.html``, ``courses_<year>-<sem>.json``, then a course
    page and an assignments page for the first ``max_courses`` courses.
    """
    paths = [
        _save(
            SAMPLES_DIR / "course_list.html",
            _expect(client.get(COURSE_LIST_URL), "course list page"),
        )
    ]
    text = _courses_json(client, semester)
    courses = parse.course_names(text)
    if not courses:
        raise ParseError(f"course list for {semester!r} is empty; check --semester")
    paths.append(_save(SAMPLES_DIR / f"courses_{semester.replace('/', '-')}.json", text))

    for course_id in list(courses)[:max_courses]:
        paths.append(
            _save(
                SAMPLES_DIR / f"course_{course_id}.html",
                _expect(client.get(course_url(course_id)), f"course {course_id}"),
            )
        )
        paths.append(save_assignments_page(client, course_id))
    return paths


def save_assignments_page(client: Client, course_id: str) -> Path:
    """Save one course's assignments page, for load-more development."""
    html = _expect(client.get(assignment_url(course_id)), f"assignments {course_id}")
    return _save(SAMPLES_DIR / f"assignments_{course_id}.html", html)


def _more_batches(client: Client, course_id: str, offset: int) -> Iterator[parse.Rows]:
    """Yield parsed load-more batches until done, empty, or stuck."""
    headers = {
        "X-Requested-With": "XMLHttpRequest",
        "Referer": assignment_url(course_id),
    }
    for _call in range(MAX_LOAD_MORE_CALLS):
        batch = parse.load_more(
            client.post(LOADMORE_URL, {"cv_cid": course_id, "next": str(offset)}, headers)
        )
        if not batch.html.strip():
            log.warning("course %s: empty load-more batch", course_id)
            return
        yield parse.assignment_rows(f'<table id="{parse.TABLE_ID}">{batch.html}</table>')
        if batch.next is None:
            return
        if batch.next <= offset:
            log.warning("course %s: load-more 'next' did not advance", course_id)
            return
        offset = batch.next
    log.warning("course %s: stopped after %d load-more calls", course_id, MAX_LOAD_MORE_CALLS)


def _from_samples(directory: Path) -> tuple[dict[str, str], parse.Rows]:
    if not directory.is_dir():
        raise ParseError(f"samples directory not found: {directory}")
    courses: dict[str, str] = {}
    for path in sorted(directory.glob("courses_*.json")):
        try:
            names = parse.course_names(path.read_text(encoding="utf-8"))
        except ParseError as exc:
            log.warning("%s: %s", path, exc)
            continue
        courses |= names
    rows = parse.Rows([])
    for path in sorted(directory.glob("assignments_*.html")):
        rows = rows.merge(parse.assignment_rows(path.read_text(encoding="utf-8")))
    return courses, rows


def _courses_json(client: Client, semester: str) -> str:
    text = client.post(
        COURSES_JSON_URL,
        {"yearsem": semester, "role": "all", "type": "course"},
    )
    return _expect(text, f"course list {semester}", min_len=10)


def _all_past(rows: parse.Rows, now: datetime) -> bool:
    return bool(rows.assignments) and rows.assignments[-1].due < now


def _expect(text: str, what: str, *, min_len: int = 200) -> str:
    """Fail loudly on a suspiciously short body (expired session, changed site)."""
    if len(text.strip()) < min_len:
        raise ParseError(
            f"{what}: response is only {len(text)} chars; the session may be "
            f"expired or the endpoint may have changed. Body: {text[:300]!r}"
        )
    return text


def _save(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    log.info("saved %s (%d chars)", path, len(text))
    return path
