"""Command line entry point.

    python -m board serve --port 8790 --data examples/tickets.json
    python -m board evaluate examples/tickets.json --now 2026-01-15T14:00:00Z --format markdown
    python -m board export-static examples/tickets.json --now 2026-01-15T14:00:00Z --output docs/index.html
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .export import render_static
from .models import Ticket, TicketError, display_time, parse_time
from .report import render_markdown
from .rules import evaluate_board
from .sla import PolicyError, load_policy
from .store import StoreError, TicketStore, load_seed


def _timestamp(value: str) -> datetime:
    try:
        parsed = parse_time(value, "--now")
    except TicketError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
    if parsed is None:
        raise argparse.ArgumentTypeError("--now must not be empty")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m board", description="Support Ops Board")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the local web board")
    serve.add_argument("--data", default="examples/tickets.json", help="seed tickets file (never written)")
    serve.add_argument("--state", help="state file for snooze/follow-up (default: <data>.state.json)")
    serve.add_argument("--sla", help="SLA config file (default: bundled sla_config.json)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8790)
    serve.add_argument("--now", type=_timestamp, help="pin the clock, e.g. 2026-01-15T14:00:00Z (demo mode)")

    evaluate = commands.add_parser("evaluate", help="print a one-off evaluation report")
    evaluate.add_argument("data", help="tickets file")
    evaluate.add_argument("--now", type=_timestamp, help="evaluate as of this time (default: current time)")
    evaluate.add_argument("--format", choices=("markdown", "json"), default="markdown")
    evaluate.add_argument("--state", help="also apply overrides from this state file")
    evaluate.add_argument("--sla", help="SLA config file (default: bundled sla_config.json)")
    evaluate.add_argument("--output", help="write the report to this file (UTF-8) instead of stdout")

    export = commands.add_parser("export-static", help="write the board as one read-only HTML file")
    export.add_argument("data", help="tickets file")
    export.add_argument("--now", type=_timestamp, help="evaluate as of this time (default: current time)")
    export.add_argument("--sla", help="SLA config file (default: bundled sla_config.json)")
    export.add_argument("--output", required=True, help="HTML file to write")
    return parser


def _serve(args: argparse.Namespace) -> int:
    from .server import LOOPBACK_HOSTS, make_server  # imported late so `evaluate` never touches the HTTP stack

    store = TicketStore(args.data, args.state)
    store.tickets()  # fail fast on a bad seed
    server = make_server(store, load_policy(args.sla), host=args.host, port=args.port, fixed_now=args.now)
    host, port = server.server_address[:2]
    print(f"Support Ops Board on http://{host}:{port}/  (data: {store.seed_path}, state: {store.state_path})")
    if host not in LOOPBACK_HOSTS:
        print(f"warning: {host} is not loopback. The board has no authentication; anyone who can "
              "reach this port can read the tickets and change snoozes.", file=sys.stderr)
    if args.now:
        print(f"Clock pinned to {display_time(args.now)}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _evaluate(args: argparse.Namespace) -> int:
    if args.state:
        tickets = TicketStore(args.data, args.state).tickets()
    else:
        tickets = [Ticket.from_dict(record) for record in load_seed(args.data)]
    now = args.now or datetime.now(timezone.utc)
    board = evaluate_board(tickets, now, load_policy(args.sla))
    text = json.dumps(board.to_dict(), indent=2) + "\n" if args.format == "json" else render_markdown(board)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


def _export_static(args: argparse.Namespace) -> int:
    tickets = [Ticket.from_dict(record) for record in load_seed(args.data)]
    now = args.now or datetime.now(timezone.utc)
    board = evaluate_board(tickets, now, load_policy(args.sla))
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_static(board.to_dict()), encoding="utf-8", newline="\n")
    print(f"Wrote {target} ({len(tickets)} tickets, as of {display_time(now)})")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        handlers = {"serve": _serve, "evaluate": _evaluate, "export-static": _export_static}
        return handlers[args.command](args)
    except (StoreError, TicketError, PolicyError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
