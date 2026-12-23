"""SLA policy and clock maths.

Two clocks exist, and at most one runs at a time:

* ``first_response`` - from ticket creation until the first agent message.
* ``next_update``    - runs whenever an update is owed: from the customer's
  unanswered message, or from our last message while engineering is working
  on a linked escalation (the customer still expects periodic updates).

While the ball is with the customer the clock is paused. Targets are calendar
minutes; business hours are deliberately out of scope (see README).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping

from .models import PRIORITIES, TYPES, Ticket, format_time, humanize

DEFAULT_CONFIG_PATH = Path(__file__).with_name("sla_config.json")

FIRST_RESPONSE = "first_response"
NEXT_UPDATE = "next_update"

OK = "ok"
AT_RISK = "at_risk"
BREACHED = "breached"
PAUSED = "paused"
NOT_APPLICABLE = "not_applicable"

_LABELS = {FIRST_RESPONSE: "first-response", NEXT_UPDATE: "next-update"}


class PolicyError(ValueError):
    """Raised when the SLA config file is malformed."""


@dataclass(frozen=True)
class SlaTarget:
    first_response_minutes: int
    next_update_minutes: int


@dataclass(frozen=True)
class Policy:
    """SLA targets plus the thresholds the rules need."""

    targets: Mapping[tuple[str, str], SlaTarget]
    at_risk_fraction: float = 0.25
    nudge_after_days: float = 3
    close_after_nudge_days: float = 4

    def target_for(self, ticket_type: str, priority: str) -> SlaTarget:
        return self.targets[(ticket_type, priority)]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Policy":
        raw_targets = data.get("targets")
        if not isinstance(raw_targets, Mapping):
            raise PolicyError("SLA config needs a 'targets' object")
        targets: dict[tuple[str, str], SlaTarget] = {}
        for ticket_type in TYPES:
            for priority in PRIORITIES:
                try:
                    entry = raw_targets[ticket_type][priority]
                    target = SlaTarget(
                        first_response_minutes=int(entry["first_response_minutes"]),
                        next_update_minutes=int(entry["next_update_minutes"]),
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    raise PolicyError(f"SLA config: missing or invalid target for {ticket_type}/{priority}") from exc
                if target.first_response_minutes <= 0 or target.next_update_minutes <= 0:
                    raise PolicyError(f"SLA config: targets for {ticket_type}/{priority} must be positive")
                targets[(ticket_type, priority)] = target
        fraction = float(data.get("at_risk_fraction", 0.25))
        if not 0 <= fraction < 1:
            raise PolicyError("SLA config: at_risk_fraction must be in [0, 1)")
        nudge = float(data.get("nudge_after_days", 3))
        close = float(data.get("close_after_nudge_days", 4))
        if nudge <= 0 or close <= 0:
            raise PolicyError("SLA config: nudge_after_days and close_after_nudge_days must be positive")
        return cls(targets=targets, at_risk_fraction=fraction, nudge_after_days=nudge, close_after_nudge_days=close)


def load_policy(path: str | Path | None = None) -> Policy:
    """Load the SLA policy from ``path`` (default: the bundled ``sla_config.json``)."""
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyError(f"cannot read SLA config {config_path}: {exc}") from exc
    return Policy.from_dict(data)


@dataclass(frozen=True)
class SlaState:
    """Where a ticket stands against its SLA at a given ``now``."""

    status: str
    kind: str | None = None
    target: timedelta | None = None
    started_at: datetime | None = None
    due_at: datetime | None = None
    remaining: timedelta | None = None  # negative once breached

    @property
    def label(self) -> str:
        return _LABELS.get(self.kind or "", "")

    @property
    def is_running(self) -> bool:
        return self.status in (OK, AT_RISK, BREACHED)

    def summary(self) -> str:
        if self.status == NOT_APPLICABLE:
            return "No SLA (closed)"
        if self.status == PAUSED:
            return "Paused (waiting on customer)"
        name = self.label.replace("-", " ").capitalize()
        if self.status == BREACHED:
            return f"{name} breached {humanize(self.remaining)} ago"
        return f"{name} due in {humanize(self.remaining)}"

    def to_dict(self) -> dict[str, Any]:
        def minutes(delta: timedelta | None) -> int | None:
            return None if delta is None else int(delta.total_seconds() // 60)

        return {
            "status": self.status,
            "kind": self.kind,
            "summary": self.summary(),
            "target_minutes": minutes(self.target),
            "started_at": format_time(self.started_at),
            "due_at": format_time(self.due_at),
            "remaining_minutes": minutes(self.remaining),
        }


def compute_sla(ticket: Ticket, now: datetime, policy: Policy) -> SlaState:
    """Pure function: the SLA state of ``ticket`` as of ``now``."""
    if ticket.is_closed:
        return SlaState(status=NOT_APPLICABLE)

    target = policy.target_for(ticket.type, ticket.priority)
    if ticket.awaiting_first_response:
        kind, started, minutes = FIRST_RESPONSE, ticket.created_at, target.first_response_minutes
    elif ticket.customer_replied:
        kind, started, minutes = NEXT_UPDATE, ticket.last_customer_message_at, target.next_update_minutes
    elif ticket.has_active_escalation:
        kind, started, minutes = NEXT_UPDATE, ticket.last_agent_message_at, target.next_update_minutes
    else:
        return SlaState(status=PAUSED)

    allowed = timedelta(minutes=minutes)
    due_at = started + allowed
    remaining = due_at - now
    if remaining < timedelta(0):
        status = BREACHED
    elif remaining <= allowed * policy.at_risk_fraction:
        status = AT_RISK
    else:
        status = OK
    return SlaState(status=status, kind=kind, target=allowed, started_at=started, due_at=due_at, remaining=remaining)
