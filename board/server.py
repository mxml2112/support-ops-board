"""A tiny local HTTP server: one HTML page and a JSON API.

Routes
------
GET  /                              the board (single self-contained page)
GET  /api/health                    liveness probe
GET  /api/board[?now=ISO8601]       evaluate all tickets as of ``now``
POST /api/tickets/{id}/snooze       body {"until": ISO8601}
POST /api/tickets/{id}/follow-up    body {"at": ISO8601 | null}
POST /api/tickets/{id}/reset        drop the ticket's local overrides

It binds to loopback by default and is meant for one user on one machine.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from .models import TicketError, parse_time
from .rules import evaluate_board
from .sla import Policy
from .store import StoreError, TicketStore, UnknownTicket

INDEX_PATH = Path(__file__).with_name("static") / "index.html"
MAX_BODY_BYTES = 64 * 1024
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _system_clock() -> datetime:
    return datetime.now(timezone.utc)


def make_handler(
    store: TicketStore,
    policy: Policy,
    fixed_now: datetime | None = None,
    clock: Callable[[], datetime] = _system_clock,
    quiet: bool = False,
    loopback_only: bool = True,
) -> type[BaseHTTPRequestHandler]:
    """Build a request handler class bound to a store, a policy and a clock."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "SupportOpsBoard/1.0"

        # --- plumbing ------------------------------------------------------

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
            if not quiet:
                super().log_message(format, *args)

        def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
            self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

        def _check_host(self) -> None:
            """Reject requests whose Host is not loopback (defeats DNS rebinding)."""
            if not loopback_only:
                return
            host = (self.headers.get("Host") or "").strip()
            hostname = host[1 : host.index("]")] if host.startswith("[") and "]" in host else host.split(":")[0]
            if hostname.lower() not in LOOPBACK_HOSTS:
                raise ApiError(HTTPStatus.FORBIDDEN, "this board only answers on localhost")

        def _body(self) -> dict[str, Any]:
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                raise ApiError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Content-Type must be application/json")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise ApiError(HTTPStatus.BAD_REQUEST, "invalid Content-Length") from None
            if length > MAX_BODY_BYTES:
                raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request body too large")
            self._body_consumed = True
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise ApiError(HTTPStatus.BAD_REQUEST, "request body is not valid JSON") from None
            if not isinstance(data, dict):
                raise ApiError(HTTPStatus.BAD_REQUEST, "request body must be a JSON object")
            return data

        def _time(self, value: Any, field: str, required: bool = True) -> datetime | None:
            try:
                parsed = parse_time(value, field)
            except TicketError as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, str(exc)) from None
            if parsed is None and required:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"'{field}' is required (ISO 8601 timestamp)")
            return parsed

        def _drain(self) -> None:
            """Read a request body nobody consumed before answering.

            Closing a socket with unread bytes makes Windows reset the connection,
            and the client then sees an aborted connection instead of the error.
            """
            if self._body_consumed:
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if 0 < length <= MAX_BODY_BYTES:
                self.rfile.read(length)

        def _dispatch(self, method: str) -> None:
            self._body_consumed = False
            try:
                self._check_host()
                url = urlsplit(self.path)
                parts = [unquote(part) for part in url.path.split("/") if part]
                if method == "GET":
                    self._get(parts, parse_qs(url.query))
                else:
                    self._post(parts)
            except ApiError as exc:
                self._drain()
                self._json({"error": exc.message}, exc.status)
            except UnknownTicket as exc:
                self._json({"error": str(exc)}, HTTPStatus.NOT_FOUND)
            except StoreError as exc:
                self._json({"error": str(exc)}, HTTPStatus.CONFLICT)

        def do_GET(self) -> None:  # noqa: N802 - stdlib naming
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802 - stdlib naming
            self._dispatch("POST")

        # --- routes --------------------------------------------------------

        def _board(self, now: datetime | None) -> dict[str, Any]:
            effective = now or fixed_now or clock()
            payload = evaluate_board(store.tickets(), effective, policy).to_dict()
            payload["clock"] = "fixed" if fixed_now else "live"
            return payload

        def _get(self, parts: list[str], query: dict[str, list[str]]) -> None:
            if not parts or parts == ["index.html"]:
                self._send(HTTPStatus.OK, INDEX_PATH.read_bytes(), "text/html; charset=utf-8")
            elif parts == ["api", "health"]:
                self._json({"status": "ok"})
            elif parts == ["api", "board"]:
                now = self._time(query["now"][0], "now") if "now" in query else None
                self._json(self._board(now))
            else:
                raise ApiError(HTTPStatus.NOT_FOUND, "not found")

        def _post(self, parts: list[str]) -> None:
            if len(parts) != 4 or parts[:2] != ["api", "tickets"]:
                raise ApiError(HTTPStatus.NOT_FOUND, "not found")
            ticket_id, action = parts[2], parts[3]
            body = self._body()
            if action == "snooze":
                store.snooze(ticket_id, self._time(body.get("until"), "until"))
            elif action == "follow-up":
                if "at" not in body:
                    raise ApiError(HTTPStatus.BAD_REQUEST, "'at' is required (ISO 8601 timestamp or null)")
                store.set_follow_up(ticket_id, self._time(body["at"], "at", required=False))
            elif action == "reset":
                store.reset(ticket_id)
            else:
                raise ApiError(HTTPStatus.NOT_FOUND, "not found")
            self._json({"ok": True, "ticket": ticket_id})

    return Handler


def make_server(
    store: TicketStore,
    policy: Policy,
    host: str = "127.0.0.1",
    port: int = 8790,
    fixed_now: datetime | None = None,
    quiet: bool = False,
) -> ThreadingHTTPServer:
    """Create (but do not start) the server. Use ``port=0`` for an ephemeral port."""
    loopback = host in LOOPBACK_HOSTS
    handler = make_handler(store, policy, fixed_now=fixed_now, quiet=quiet, loopback_only=loopback)
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server
