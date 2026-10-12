"""Data models for mcvsync."""

from dataclasses import dataclass
from datetime import datetime


@dataclass
class Course:
    """A course from MyCourseVille."""

    course_id: str  # MCV's cv_cid from the course JSON
    name: str
    semester: str | None
    url: str


@dataclass
class Assignment:
    """An assignment deadline from MyCourseVille."""

    course_id: str
    assignment_id: str  # stable id from URL if available
    title: str
    url: str
    due: datetime  # timezone-aware, Asia/Bangkok
    description: str | None = None

    @property
    def dedup_key(self) -> str:
        """Dedup key for this assignment."""
        return f"{self.course_id}:{self.assignment_id}"