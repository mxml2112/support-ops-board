"""The "whose turn" engine.

Every rule is a pure function ``rule(ticket, now, policy) -> Finding | None``.
The engine runs all rules, keeps every finding as a *reason*, and lets the
first one in ``RULES`` (the precedence order) decide the bucket and the next
action. No clock is read anywhere: ``now`` is always passed in, so any
placement can be reproduced and tested for any moment in time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import wraps
from typing import Any, Callable, Iterable

from . import sla as sla_mod
from .models import Ticket, display_time, format_time, humanize
from .sla import Policy, SlaState, compute_sla

ACT_NOW = "act_now"
WAITING_CUSTOMER = "waiting_customer"
WAITING_ENGINEERING = "waiting_engineering"
SCHEDULED = "scheduled"
DONE = "done"

BUCKETS = (ACT_NOW, WAITING_CUSTOMER, WAITING_ENGINEERING, SCHEDULED, DONE)
BUCKET_TITLES = {
    ACT_NOW: "Act now",
    WAITING_CUSTOMER: "Waiting on customer",
    WAITING_ENGINEERING: "Waiting on engineering",
    SCHEDULED: "Scheduled",
    DONE: "Done",
}


@dataclass(frozen=True)
class Finding:
    """One rule that fired for a ticket."""

    rule: str
    bucket: str
    next_action: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {"rule": self.rule, "bucket": self.bucket, "next_action": self.next_action, "detail": self.detail}


Rule = Callable[[Ticket, datetime, Policy], "Finding | None"]


def _open_only(rule: Rule) -> Rule:
    """Closed tickets are terminal: only ``rule_closed`` may fire for them."""

    @wraps(rule)
    def wrapper(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
        if ticket.is_closed:
            return None
        return rule(ticket, now, policy)

    return wrapper


def _owed_action(ticket: Ticket) -> str:
    """What we owe while an SLA clock is running."""
    if ticket.awaiting_first_response:
        return "Send the first response"
    if ticket.customer_replied:
        return "Reply to customer"
    return f"Send a holding update on {ticket.escalation.key}"


def _customer_silence(ticket: Ticket, now: datetime) -> timedelta | None:
    """How long we have been waiting on the customer, or None if we are not."""
    if ticket.awaiting_first_response or ticket.customer_replied or ticket.has_active_escalation:
        return None
    return now - ticket.last_agent_message_at


# --- rules, in no particular order (precedence is defined by RULES below) ----


def rule_closed(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    if not ticket.is_closed:
        return None
    return Finding("closed", DONE, "Nothing to do: ticket is closed", "Ticket state is closed.")


@_open_only
def rule_sla_breached(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    state = compute_sla(ticket, now, policy)
    if state.status != sla_mod.BREACHED:
        return None
    return Finding(
        "sla_breached",
        ACT_NOW,
        f"{_owed_action(ticket)} now: {state.label} SLA breached {humanize(state.remaining)} ago",
        f"{state.label.capitalize()} target of {humanize(state.target)} for {ticket.type}/{ticket.priority} "
        f"was due {display_time(state.due_at)}.",
    )


@_open_only
def rule_sla_at_risk(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    state = compute_sla(ticket, now, policy)
    if state.status != sla_mod.AT_RISK:
        return None
    return Finding(
        "sla_at_risk",
        ACT_NOW,
        f"{_owed_action(ticket)}: {state.label} SLA due in {humanize(state.remaining)}",
        f"Less than {policy.at_risk_fraction:.0%} of the {humanize(state.target)} {state.label} target "
        f"is left (due {display_time(state.due_at)}).",
    )


@_open_only
def rule_customer_replied(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    if not ticket.customer_replied:
        return None
    waited = humanize(now - ticket.last_customer_message_at)
    if ticket.has_draft_reply:
        action = f"Review and send the drafted reply: customer has been waiting {waited}"
    else:
        action = f"Reply to customer: last message {waited} ago, unanswered"
    return Finding(
        "customer_replied",
        ACT_NOW,
        action,
        f"Customer wrote at {display_time(ticket.last_customer_message_at)}, "
        f"after our last message at {display_time(ticket.last_agent_message_at)}.",
    )


@_open_only
def rule_first_response_pending(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    if not ticket.awaiting_first_response:
        return None
    return Finding(
        "first_response_pending",
        ACT_NOW,
        f"Send the first response: ticket opened {humanize(now - ticket.created_at)} ago, no reply yet",
        "No agent message has been sent on this ticket.",
    )


@_open_only
def rule_escalation_update_unseen(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    escalation = ticket.escalation
    if escalation is None or not escalation.has_unseen_update:
        return None
    age = humanize(now - escalation.last_update_at)
    if escalation.is_active:
        action = (
            f"Relay {escalation.key} update to customer: status '{escalation.status}', "
            f"updated {age} ago, not yet seen"
        )
    else:
        action = f"Tell the customer {escalation.key} is {escalation.status} and confirm the fix: updated {age} ago"
    seen = display_time(escalation.last_seen_update_at) if escalation.last_seen_update_at else "never"
    return Finding(
        "escalation_update_unseen",
        ACT_NOW,
        action,
        f"Escalation {escalation.key} was updated at {display_time(escalation.last_update_at)}; "
        f"last update seen: {seen}.",
    )


@_open_only
def rule_follow_up_due(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    if ticket.follow_up_at is None or ticket.follow_up_at > now:
        return None
    return Finding(
        "follow_up_due",
        ACT_NOW,
        f"Follow up as planned: follow-up date reached {humanize(now - ticket.follow_up_at)} ago",
        f"Follow-up was set for {display_time(ticket.follow_up_at)}.",
    )


@_open_only
def rule_unsent_draft(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    if not ticket.has_draft_reply:
        return None
    return Finding(
        "unsent_draft",
        ACT_NOW,
        "Send or discard the drafted reply: it is still unsent",
        "A reply draft exists on this ticket and has not been sent.",
    )


@_open_only
def rule_snoozed_without_date(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    if ticket.state != "snoozed" or ticket.follow_up_at is not None:
        return None
    return Finding(
        "snoozed_without_date",
        ACT_NOW,
        "Set a follow-up date: ticket is snoozed with no wake-up time",
        "A snooze without a date never comes back on its own.",
    )


@_open_only
def rule_scheduled(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    if ticket.follow_up_at is None or ticket.follow_up_at <= now:
        return None
    how = "Snoozed" if ticket.state == "snoozed" else "Follow-up set"
    return Finding(
        "scheduled",
        SCHEDULED,
        f"No action until {display_time(ticket.follow_up_at)} (in {humanize(ticket.follow_up_at - now)})",
        f"{how} until {display_time(ticket.follow_up_at)}.",
    )


@_open_only
def rule_customer_silent_close(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    silence = _customer_silence(ticket, now)
    if silence is None or ticket.nudge_count < 1 or silence < timedelta(days=policy.close_after_nudge_days):
        return None
    return Finding(
        "customer_silent_close",
        ACT_NOW,
        f"Propose closure: no customer reply for {humanize(silence)} since our nudge",
        f"Already nudged {ticket.nudge_count} time(s); closure is proposed after "
        f"{policy.close_after_nudge_days:g} days of silence.",
    )


@_open_only
def rule_customer_silent_nudge(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    silence = _customer_silence(ticket, now)
    if silence is None or ticket.nudge_count > 0 or silence < timedelta(days=policy.nudge_after_days):
        return None
    return Finding(
        "customer_silent_nudge",
        ACT_NOW,
        f"Send a polite nudge: no customer reply for {humanize(silence)}",
        f"Waiting on customer for more than {policy.nudge_after_days:g} days and no nudge sent yet.",
    )


@_open_only
def rule_waiting_engineering(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    if ticket.awaiting_first_response or ticket.customer_replied or not ticket.has_active_escalation:
        return None
    escalation = ticket.escalation
    if escalation.has_unseen_update:
        return None
    action = f"Wait for engineering on {escalation.key} (status '{escalation.status}')"
    state = compute_sla(ticket, now, policy)
    if state.status == sla_mod.OK:
        action += f"; next customer update due in {humanize(state.remaining)}"
    return Finding(
        "waiting_engineering",
        WAITING_ENGINEERING,
        action,
        f"Escalation {escalation.key} is open and has no update we have not seen.",
    )


@_open_only
def rule_waiting_customer(ticket: Ticket, now: datetime, policy: Policy) -> Finding | None:
    silence = _customer_silence(ticket, now)
    if silence is None:
        return None
    action = f"Wait for customer: we replied {humanize(silence)} ago"
    if ticket.nudge_count == 0:
        left = timedelta(days=policy.nudge_after_days) - silence
        step = "nudge"
    else:
        left = timedelta(days=policy.close_after_nudge_days) - silence
        step = "closure proposal"
    if left > timedelta(0):
        action += f", {step} due in {humanize(left)}"
    return Finding(
        "waiting_customer",
        WAITING_CUSTOMER,
        action,
        f"Our message at {display_time(ticket.last_agent_message_at)} is the last one on the ticket.",
    )


#: Precedence order. The first rule that fires decides bucket and next action;
#: the rest are kept as supporting reasons.
RULES: tuple[Rule, ...] = (
    rule_closed,
    rule_sla_breached,
    rule_sla_at_risk,
    rule_customer_replied,
    rule_first_response_pending,
    rule_escalation_update_unseen,
    rule_follow_up_due,
    rule_unsent_draft,
    rule_snoozed_without_date,
    rule_scheduled,
    rule_customer_silent_close,
    rule_customer_silent_nudge,
    rule_waiting_engineering,
    rule_waiting_customer,
)

RULE_NAMES: tuple[str, ...] = tuple(rule.__name__.removeprefix("rule_") for rule in RULES)


# --- misfiled detection -----------------------------------------------------


@dataclass(frozen=True)
class Misfiled:
    """The manual ``waiting_on`` flag disagrees with the facts."""

    marked: str
    expected: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {"marked": self.marked, "expected": self.expected, "detail": self.detail}


def expected_waiting_on(ticket: Ticket) -> str:
    """Who the facts say the ticket is waiting on: customer, engineering or none (us)."""
    if ticket.awaiting_first_response or ticket.customer_replied:
        return "none"
    if ticket.has_active_escalation:
        return "engineering"
    return "customer"


def detect_misfiled(ticket: Ticket) -> Misfiled | None:
    """Compare the manual ``waiting_on`` flag with the facts. Closed tickets are skipped."""
    if ticket.is_closed:
        return None
    marked, expected = ticket.waiting_on, expected_waiting_on(ticket)
    if marked == expected:
        return None
    key = ticket.escalation.key if ticket.escalation else None
    if marked == "customer" and expected == "none":
        if ticket.awaiting_first_response:
            detail = "Marked waiting on customer, but no response has been sent yet."
        else:
            detail = "Marked waiting on customer, but the customer replied after our last message."
    elif marked == "customer":
        detail = f"Marked waiting on customer, but escalation {key} is still open with engineering."
    elif marked == "engineering" and expected == "none":
        detail = "Marked waiting on engineering, but the customer is waiting for a reply from us."
    elif marked == "engineering":
        if ticket.escalation is None:
            detail = "Marked waiting on engineering, but there is no linked escalation."
        else:
            detail = f"Marked waiting on engineering, but escalation {key} is {ticket.escalation.status}."
    elif expected == "customer":
        detail = "Not marked as waiting, but our message is the last one: the ball is with the customer."
    else:
        detail = f"Not marked as waiting, but escalation {key} is still open with engineering."
    return Misfiled(marked=marked, expected=expected, detail=detail)


# --- engine -----------------------------------------------------------------


@dataclass(frozen=True)
class TicketEvaluation:
    ticket: Ticket
    bucket: str
    rule: str
    next_action: str
    reasons: tuple[Finding, ...]
    sla: SlaState
    misfiled: Misfiled | None

    def to_dict(self) -> dict[str, Any]:
        data = self.ticket.to_dict()
        data.update(
            bucket=self.bucket,
            rule=self.rule,
            next_action=self.next_action,
            reasons=[finding.to_dict() for finding in self.reasons],
            sla=self.sla.to_dict(),
            misfiled=self.misfiled.to_dict() if self.misfiled else None,
        )
        return data


def evaluate_ticket(ticket: Ticket, now: datetime, policy: Policy) -> TicketEvaluation:
    """Run every rule against one ticket and pick the winner by precedence."""
    findings = tuple(finding for rule in RULES if (finding := rule(ticket, now, policy)) is not None)
    if not findings:  # unreachable by construction; fail loudly rather than hide a ticket
        raise AssertionError(f"no rule fired for ticket {ticket.id}")
    winner = findings[0]
    return TicketEvaluation(
        ticket=ticket,
        bucket=winner.bucket,
        rule=winner.rule,
        next_action=winner.next_action,
        reasons=findings,
        sla=compute_sla(ticket, now, policy),
        misfiled=detect_misfiled(ticket),
    )


def _sort_key(evaluation: TicketEvaluation) -> tuple:
    ticket = evaluation.ticket
    if evaluation.bucket == ACT_NOW:
        remaining = evaluation.sla.remaining if evaluation.sla.is_running else timedelta.max
        return (RULE_NAMES.index(evaluation.rule), remaining, ticket.priority, ticket.id)
    if evaluation.bucket == SCHEDULED:
        return (ticket.follow_up_at, ticket.priority, ticket.id)
    return (ticket.priority, ticket.created_at, ticket.id)


def facts_after(ticket: Ticket, now: datetime) -> list[str]:
    """Names of the facts on ``ticket`` that are dated after ``now``.

    The data holds the latest facts, not their history. Looking at the board as
    of an earlier time, a ticket whose last message is still in the future
    cannot be placed: we do not know what it looked like back then.
    ``follow_up_at`` is a plan, not a fact, so it is allowed to be ahead.
    """
    facts = {
        "created_at": ticket.created_at,
        "last_customer_message_at": ticket.last_customer_message_at,
        "last_agent_message_at": ticket.last_agent_message_at,
    }
    if ticket.escalation:
        facts["escalation.last_update_at"] = ticket.escalation.last_update_at
        facts["escalation.last_seen_update_at"] = ticket.escalation.last_seen_update_at
    return [name for name, value in facts.items() if value is not None and value > now]


@dataclass(frozen=True)
class Skipped:
    """A ticket left off the board because some of its facts are dated after ``now``."""

    ticket: Ticket
    future_facts: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.ticket.id, "customer": self.ticket.customer, "future_facts": list(self.future_facts)}


@dataclass(frozen=True)
class BoardEvaluation:
    now: datetime
    tickets: tuple[TicketEvaluation, ...]
    skipped: tuple[Skipped, ...] = ()

    def in_bucket(self, bucket: str) -> list[TicketEvaluation]:
        return [evaluation for evaluation in self.tickets if evaluation.bucket == bucket]

    def counts(self) -> dict[str, int]:
        return {bucket: len(self.in_bucket(bucket)) for bucket in BUCKETS}

    def misfiled(self) -> list[TicketEvaluation]:
        return [evaluation for evaluation in self.tickets if evaluation.misfiled]

    def to_dict(self) -> dict[str, Any]:
        return {
            "now": format_time(self.now),
            "counts": self.counts(),
            "misfiled_count": len(self.misfiled()),
            "buckets": [{"id": bucket, "title": BUCKET_TITLES[bucket]} for bucket in BUCKETS],
            "tickets": [evaluation.to_dict() for evaluation in self.tickets],
            "skipped": [skipped.to_dict() for skipped in self.skipped],
        }


def evaluate_board(tickets: Iterable[Ticket], now: datetime, policy: Policy) -> BoardEvaluation:
    """Evaluate all tickets as of ``now``; ordered by bucket, then urgency within the bucket.

    Tickets with facts dated after ``now`` are returned in ``skipped`` instead of being placed.
    """
    evaluations, skipped = [], []
    for ticket in tickets:
        future = facts_after(ticket, now)
        if future:
            skipped.append(Skipped(ticket, tuple(future)))
        else:
            evaluations.append(evaluate_ticket(ticket, now, policy))
    evaluations.sort(key=lambda evaluation: (BUCKETS.index(evaluation.bucket), _sort_key(evaluation)))
    return BoardEvaluation(now=now, tickets=tuple(evaluations), skipped=tuple(skipped))
