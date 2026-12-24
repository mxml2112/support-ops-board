"""Render a board evaluation as a Markdown report."""

from __future__ import annotations

from .models import display_time
from .rules import BUCKET_TITLES, BUCKETS, BoardEvaluation


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(board: BoardEvaluation) -> str:
    counts = board.counts()
    lines = [
        "# Support Ops Board",
        "",
        f"Evaluated as of **{display_time(board.now)}**: {len(board.tickets)} tickets, "
        f"{counts['act_now']} need action now, {len(board.misfiled())} misfiled.",
        "",
    ]
    for bucket in BUCKETS:
        evaluations = board.in_bucket(bucket)
        lines += [f"## {BUCKET_TITLES[bucket]} ({len(evaluations)})", ""]
        if not evaluations:
            lines += ["_Nothing here._", ""]
            continue
        lines += ["| Ticket | Pri | Customer | Next action | SLA | Rule |", "| --- | --- | --- | --- | --- | --- |"]
        for evaluation in evaluations:
            ticket = evaluation.ticket
            lines.append(
                f"| {_cell(ticket.id)} | {ticket.priority} | {_cell(ticket.customer)} "
                f"| {_cell(evaluation.next_action)} | {_cell(evaluation.sla.summary())} | `{evaluation.rule}` |"
            )
        lines.append("")

    misfiled = board.misfiled()
    lines += [f"## Misfiled ({len(misfiled)})", ""]
    if misfiled:
        lines.append("Tickets whose manual `waiting_on` flag disagrees with the facts:")
        lines.append("")
        for evaluation in misfiled:
            lines.append(f"- **{evaluation.ticket.id}** ({evaluation.ticket.customer}): {evaluation.misfiled.detail}")
    else:
        lines.append("_None._")
    lines.append("")

    if board.skipped:
        lines += [
            f"## Not evaluated ({len(board.skipped)})",
            "",
            "These tickets have facts dated after the evaluation time, so their state back then is unknown:",
            "",
        ]
        for skipped in board.skipped:
            lines.append(f"- **{skipped.ticket.id}** ({skipped.ticket.customer}): {', '.join(skipped.future_facts)}")
        lines.append("")
    return "\n".join(lines)
