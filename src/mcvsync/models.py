"""Typed data model and the source union."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from datetime import datetime

    import requests


@dataclass(frozen=True, slots=True)
class Assignment:
    """An assignment deadline from MyCourseVille."""

    course_id: str
    assignment_id: str
    title: str
    url: str
    due: datetime  # timezone-aware, Asia/Bangkok

    @property
    def key(self) -> str:
        """Stable dedup key used for calendar UIDs."""
        return f"{self.course_id}:{self.assignment_id}"


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Everything a command needs: course names plus deadline rows."""

    courses: dict[str, str]
    assignments: list[Assignment]
    unparsed: int = 0  # rows with a due date we could not read
    skipped: int = 0  # data rows without a worksheet link (quizzes, headers)


@dataclass(frozen=True, slots=True)
class Samples:
    """Read saved pages from disk. No network, no cookie."""

    directory: Path = Path("samples")
    kind: Literal["samples"] = "samples"


@dataclass(frozen=True, slots=True)
class Live:
    """Fetch from MyCourseVille with an authenticated session."""

    session: requests.Session
    semester: str
    delay: float
    kind: Literal["live"] = "live"


Source = Samples | Live
"""Discriminated union of the two ways to obtain a Snapshot."""
