"""Fetching pages from MyCourseVille with disk caching."""

import requests


def fetch_course_list(session: requests.Session, yearsem: str) -> str:
    """Fetch the course list JSON for the given semester.

    Args:
        session: Authenticated requests session.
        yearsem: Semester value (e.g. "2569/1").

    Returns:
        Raw JSON text of the course list.

    Raises:
        NotImplementedError: Not yet implemented (P2).
    """
    raise NotImplementedError("P2: fetch_course_list not yet implemented")


def fetch_assignment_page(session: requests.Session, course_id: str) -> str:
    """Fetch the assignments page HTML for a given course.

    Args:
        session: Authenticated requests session.
        course_id: The cv_cid of the course.

    Returns:
        Raw HTML of the assignments page.

    Raises:
        NotImplementedError: Not yet implemented (P2).
    """
    raise NotImplementedError("P2: fetch_assignment_page not yet implemented")