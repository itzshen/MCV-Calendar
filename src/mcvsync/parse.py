"""Parsing HTML/JSON from MyCourseVille into dataclasses."""

from mcvsync.models import Course, Assignment


def parse_course_list(json_text: str) -> list[Course]:
    """Parse the course list JSON endpoint response.

    Args:
        json_text: Raw JSON from the course list AJAX endpoint.

    Returns:
        List of Course objects.

    Raises:
        NotImplementedError: Not yet implemented (P4).
    """
    raise NotImplementedError("P4: parse_course_list not yet implemented")


def parse_assignment_list(html: str) -> list[Assignment]:
    """Parse the assignments page HTML.

    Args:
        html: Raw HTML from the assignments page.

    Returns:
        List of Assignment objects.

    Raises:
        NotImplementedError: Not yet implemented (P4).
    """
    raise NotImplementedError("P4: parse_assignment_list not yet implemented")