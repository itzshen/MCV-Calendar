"""ICS (.ics) calendar export."""

from mcvsync.models import Assignment


def export_ics(assignments: list[Assignment], path: str) -> None:
    """Write assignments to an ICS file.

    Args:
        assignments: List of assignments to export.
        path: Output file path.

    Raises:
        NotImplementedError: Not yet implemented (P5).
    """
    raise NotImplementedError("P5: export_ics not yet implemented")