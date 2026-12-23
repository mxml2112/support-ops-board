"""Shared fixtures for the test suite."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from board.models import Ticket
from board.sla import load_policy

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "examples" / "tickets.json"

#: The fixed "now" used across the tests and by the example data.
NOW = datetime(2026, 1, 15, 14, 0, tzinfo=timezone.utc)
POLICY = load_policy()


def ago(**kwargs) -> str:
    """ISO timestamp for ``NOW - timedelta(**kwargs)``."""
    return (NOW - timedelta(**kwargs)).isoformat()


def ahead(**kwargs) -> str:
    return (NOW + timedelta(**kwargs)).isoformat()


def make_ticket(**overrides) -> Ticket:
    """A quiet baseline ticket: an old customer message, our reply one hour ago, nothing else."""
    data = {
        "id": "T-1",
        "customer": "MXML Snoopy Company",
        "subject": "Example",
        "type": "question",
        "priority": "P3",
        "state": "open",
        "assignee": "Linus V.",
        "created_at": ago(days=40),
        "last_customer_message_at": ago(days=40),
        "last_agent_message_at": ago(hours=1),
        "waiting_on": "customer",
    }
    data.update(overrides)
    return Ticket.from_dict(data)


def escalation(status: str = "in_progress", updated: str | None = None, seen: str | None = None) -> dict:
    updated = updated or ago(days=1)
    return {"key": "ENG-1", "status": status, "last_update_at": updated, "last_seen_update_at": seen or updated}
