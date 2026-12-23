"""Ticket facts and time helpers.

A ticket is a frozen bag of facts. Everything the engine concludes is derived
from these facts plus an injected ``now``; nothing here reads the system clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

TYPES = ("incident", "service_request", "question")
PRIORITIES = ("P1", "P2", "P3", "P4")
STATES = ("open", "snoozed", "closed")
WAITING_ON = ("customer", "engineering", "none")

#: Escalation statuses that mean engineering is no longer working on it.
ESCALATION_DONE_STATUSES = frozenset({"resolved", "closed", "done"})


class TicketError(ValueError):
    """Raised when ticket data is malformed."""


def parse_time(value: Any, field: str = "timestamp") -> datetime | None:
    """Parse an ISO 8601 timestamp into an aware UTC datetime.

    ``None`` and ``""`` mean "not set". Naive timestamps are read as UTC.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if text[-1:] in ("Z", "z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise TicketError(f"{field}: not an ISO 8601 timestamp: {value!r}") from exc
    else:
        raise TicketError(f"{field}: expected a timestamp string, got {type(value).__name__}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def format_time(value: datetime | None) -> str | None:
    """Serialise a datetime as ``2026-01-15T14:00:00Z``."""
    if value is None:
        return None
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def display_time(value: datetime) -> str:
    """Human-readable UTC time used inside next-action sentences."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def humanize(delta: timedelta) -> str:
    """Render a duration as ``45m``, ``5h``, ``5h 20m`` or ``2d 3h`` (sign ignored)."""
    minutes = int(abs(delta.total_seconds()) // 60)
    if minutes < 1:
        return "under 1m"
    if minutes < 60:
        return f"{minutes}m"
    hours, rest = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h {rest}m" if rest else f"{hours}h"
    days, rest_hours = divmod(hours, 24)
    return f"{days}d {rest_hours}h" if rest_hours else f"{days}d"


@dataclass(frozen=True)
class Escalation:
    """An issue-tracker item linked to a ticket."""

    key: str
    status: str
    last_update_at: datetime | None = None
    last_seen_update_at: datetime | None = None

    @property
    def is_active(self) -> bool:
        return self.status.strip().lower() not in ESCALATION_DONE_STATUSES

    @property
    def has_unseen_update(self) -> bool:
        if self.last_update_at is None:
            return False
        return self.last_seen_update_at is None or self.last_update_at > self.last_seen_update_at

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], ticket_id: str) -> "Escalation":
        if not isinstance(data, Mapping):
            raise TicketError(f"{ticket_id}: escalation must be an object")
        key = data.get("key")
        status = data.get("status")
        if not key or not status:
            raise TicketError(f"{ticket_id}: escalation needs 'key' and 'status'")
        return cls(
            key=str(key),
            status=str(status),
            last_update_at=parse_time(data.get("last_update_at"), f"{ticket_id}.escalation.last_update_at"),
            last_seen_update_at=parse_time(
                data.get("last_seen_update_at"), f"{ticket_id}.escalation.last_seen_update_at"
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "status": self.status,
            "last_update_at": format_time(self.last_update_at),
            "last_seen_update_at": format_time(self.last_seen_update_at),
        }


@dataclass(frozen=True)
class Ticket:
    """The facts known about one ticket."""

    id: str
    customer: str
    subject: str
    type: str
    priority: str
    state: str
    created_at: datetime
    assignee: str | None = None
    last_customer_message_at: datetime | None = None
    last_agent_message_at: datetime | None = None
    follow_up_at: datetime | None = None
    escalation: Escalation | None = None
    has_draft_reply: bool = False
    waiting_on: str = "none"
    nudge_count: int = 0

    # --- derived facts (no clock involved) ---------------------------------

    @property
    def is_closed(self) -> bool:
        return self.state == "closed"

    @property
    def awaiting_first_response(self) -> bool:
        """No agent has ever written on this ticket."""
        return self.last_agent_message_at is None

    @property
    def customer_replied(self) -> bool:
        """The customer wrote after our last message."""
        return (
            self.last_agent_message_at is not None
            and self.last_customer_message_at is not None
            and self.last_customer_message_at > self.last_agent_message_at
        )

    @property
    def has_active_escalation(self) -> bool:
        return self.escalation is not None and self.escalation.is_active

    # --- (de)serialisation -------------------------------------------------

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Ticket":
        if not isinstance(data, Mapping):
            raise TicketError("ticket must be an object")
        ticket_id = str(data.get("id") or "").strip()
        if not ticket_id:
            raise TicketError("ticket is missing 'id'")
        for required in ("customer", "subject", "type", "priority", "state", "created_at"):
            if data.get(required) in (None, ""):
                raise TicketError(f"{ticket_id}: missing '{required}'")

        def choice(field: str, allowed: tuple[str, ...], default: str | None = None) -> str:
            value = data.get(field, default)
            if value not in allowed:
                raise TicketError(f"{ticket_id}: {field} must be one of {', '.join(allowed)}; got {value!r}")
            return value

        nudge_count = data.get("nudge_count", 0)
        if isinstance(nudge_count, bool) or not isinstance(nudge_count, int) or nudge_count < 0:
            raise TicketError(f"{ticket_id}: nudge_count must be a non-negative integer")

        escalation = data.get("escalation")
        return cls(
            id=ticket_id,
            customer=str(data["customer"]),
            subject=str(data["subject"]),
            type=choice("type", TYPES),
            priority=choice("priority", PRIORITIES),
            state=choice("state", STATES),
            created_at=parse_time(data["created_at"], f"{ticket_id}.created_at"),
            assignee=str(data["assignee"]) if data.get("assignee") else None,
            last_customer_message_at=parse_time(
                data.get("last_customer_message_at"), f"{ticket_id}.last_customer_message_at"
            ),
            last_agent_message_at=parse_time(
                data.get("last_agent_message_at"), f"{ticket_id}.last_agent_message_at"
            ),
            follow_up_at=parse_time(data.get("follow_up_at"), f"{ticket_id}.follow_up_at"),
            escalation=Escalation.from_dict(escalation, ticket_id) if escalation else None,
            has_draft_reply=bool(data.get("has_draft_reply", False)),
            waiting_on=choice("waiting_on", WAITING_ON, "none"),
            nudge_count=nudge_count,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "customer": self.customer,
            "subject": self.subject,
            "type": self.type,
            "priority": self.priority,
            "state": self.state,
            "assignee": self.assignee,
            "created_at": format_time(self.created_at),
            "last_customer_message_at": format_time(self.last_customer_message_at),
            "last_agent_message_at": format_time(self.last_agent_message_at),
            "follow_up_at": format_time(self.follow_up_at),
            "escalation": self.escalation.to_dict() if self.escalation else None,
            "has_draft_reply": self.has_draft_reply,
            "waiting_on": self.waiting_on,
            "nudge_count": self.nudge_count,
        }
