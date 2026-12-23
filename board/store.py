"""Ticket storage: a read-only seed file plus a small, separate state file.

The seed (for example ``examples/tickets.json``) is never written. The only
things a user can change from the board - snooze and follow-up date - are
stored as per-ticket overrides in a state file and merged in on every read.
Deleting the state file restores the seed exactly.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import Ticket, TicketError, format_time

#: The only ticket fields the state file may override.
OVERRIDABLE_FIELDS = ("state", "follow_up_at")
STATE_VERSION = 1


class StoreError(Exception):
    """Raised for unreadable files or invalid operations."""


class UnknownTicket(StoreError):
    """Raised when a ticket id does not exist in the seed."""


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise StoreError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise StoreError(f"{path} is not valid JSON: {exc}") from exc


def load_seed(path: str | Path) -> list[dict[str, Any]]:
    """Read raw ticket objects from a seed file (``{"tickets": [...]}`` or a bare list)."""
    data = _read_json(Path(path))
    records = data.get("tickets") if isinstance(data, dict) else data
    if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
        raise StoreError(f"{path}: expected a list of ticket objects or an object with a 'tickets' list")
    ids = [record.get("id") for record in records]
    duplicates = sorted({str(ticket_id) for ticket_id in ids if ids.count(ticket_id) > 1})
    if duplicates:
        raise StoreError(f"{path}: duplicate ticket ids: {', '.join(duplicates)}")
    return records


def default_state_path(seed_path: str | Path) -> Path:
    """``examples/tickets.json`` -> ``examples/tickets.state.json``."""
    seed = Path(seed_path)
    return seed.with_name(f"{seed.stem}.state.json")


class TicketStore:
    """Seed + overrides. Safe to share between the server's request threads."""

    def __init__(self, seed_path: str | Path, state_path: str | Path | None = None) -> None:
        self.seed_path = Path(seed_path)
        self.state_path = Path(state_path) if state_path else default_state_path(self.seed_path)
        self._lock = threading.Lock()

    # --- reading -----------------------------------------------------------

    def tickets(self) -> list[Ticket]:
        """Seed tickets with overrides applied. The seed is re-read so edits show up on re-evaluate."""
        with self._lock:
            overrides = self._read_overrides()
            records = load_seed(self.seed_path)
        try:
            return [Ticket.from_dict({**record, **overrides.get(str(record.get("id")), {})}) for record in records]
        except TicketError as exc:
            raise StoreError(str(exc)) from exc

    def overrides(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return self._read_overrides()

    # --- writing (state file only) ----------------------------------------

    def snooze(self, ticket_id: str, until: datetime) -> None:
        """Snooze a ticket until ``until``."""
        self._update(ticket_id, {"state": "snoozed", "follow_up_at": format_time(until)})

    def set_follow_up(self, ticket_id: str, at: datetime | None) -> None:
        """Set or clear the follow-up date. Clearing it also wakes a snoozed ticket."""
        if at is not None:
            self._update(ticket_id, {"follow_up_at": format_time(at)})
        else:
            self._update(ticket_id, {"follow_up_at": None}, wake=True)

    def reset(self, ticket_id: str | None = None) -> None:
        """Drop the overrides of one ticket, or of all tickets when ``ticket_id`` is None."""
        with self._lock:
            overrides = self._read_overrides()
            if ticket_id is None:
                overrides = {}
            else:
                self._require(ticket_id)
                overrides.pop(ticket_id, None)
            self._write_overrides(overrides)

    # --- internals ----------------------------------------------------------

    def _require(self, ticket_id: str) -> dict[str, Any]:
        for record in load_seed(self.seed_path):
            if str(record.get("id")) == ticket_id:
                return record
        raise UnknownTicket(f"unknown ticket: {ticket_id}")

    def _update(self, ticket_id: str, changes: dict[str, Any], wake: bool = False) -> None:
        with self._lock:
            record = self._require(ticket_id)
            overrides = self._read_overrides()
            current = {**record, **overrides.get(ticket_id, {})}
            if current.get("state") == "closed":
                raise StoreError(f"{ticket_id} is closed and cannot be changed")
            if wake and current.get("state") == "snoozed":
                changes = {**changes, "state": "open"}
            overrides[ticket_id] = {**overrides.get(ticket_id, {}), **changes}
            self._write_overrides(overrides)

    def _read_overrides(self) -> dict[str, dict[str, Any]]:
        if not self.state_path.exists():
            return {}
        data = _read_json(self.state_path)
        raw = data.get("overrides") if isinstance(data, dict) else None
        if not isinstance(raw, dict):
            raise StoreError(f"{self.state_path}: expected an object with an 'overrides' object")
        return {
            str(ticket_id): {field: value for field, value in fields.items() if field in OVERRIDABLE_FIELDS}
            for ticket_id, fields in raw.items()
            if isinstance(fields, dict)
        }

    def _write_overrides(self, overrides: dict[str, dict[str, Any]]) -> None:
        """Write atomically: a crash mid-write must not leave a truncated state file."""
        payload = json.dumps({"version": STATE_VERSION, "overrides": overrides}, indent=2, sort_keys=True)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=self.state_path.parent, prefix=".state-", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload + "\n")
            os.replace(temp_name, self.state_path)
        except BaseException:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
            raise
