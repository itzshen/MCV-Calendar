"""Dedup mapping store (state.json)."""

import json
from pathlib import Path
from dataclasses import dataclass, asdict

STATE_PATH = Path("state.json")


@dataclass
class EventRecord:
    """A single calendar event record."""

    event_id: str
    due_iso: str
    title: str
    dedup_key: str


def load_state() -> dict[str, EventRecord]:
    """Load the state file, returning an empty dict if it doesn't exist."""
    if not STATE_PATH.exists():
        return {}
    with open(STATE_PATH, encoding="utf-8") as f:
        raw: dict = json.load(f)
    return {k: EventRecord(**v) for k, v in raw.items()}


def save_state(state: dict[str, EventRecord]) -> None:
    """Save the state file."""
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({k: asdict(v) for k, v in state.items()}, f, indent=2)