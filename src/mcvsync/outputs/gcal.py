"""Google Calendar sync."""

from mcvsync.models import Assignment


def sync_to_gcal(
    assignments: list[Assignment], dry_run: bool = False
) -> None:
    """Sync assignments to Google Calendar.

    Args:
        assignments: List of assignments to sync.
        dry_run: If True, print planned actions without making API calls.

    Raises:
        NotImplementedError: Not yet implemented (P6).
    """
    raise NotImplementedError("P6: sync_to_gcal not yet implemented")