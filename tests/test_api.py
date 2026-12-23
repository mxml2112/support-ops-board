import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from board.server import make_server
from board.store import TicketStore
from helpers import POLICY, SEED

AS_OF = "2026-01-15T14:00:00Z"


class ApiSmoke(unittest.TestCase):
    """Starts the real server on an ephemeral port and talks to it over HTTP."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="board-api-"))
        cls.seed = cls.dir / "tickets.json"
        shutil.copyfile(SEED, cls.seed)
        cls.server = make_server(TicketStore(cls.seed), POLICY, port=0, quiet=True)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def request(self, path, body=None, headers=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        if data is not None and headers is None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.headers.get_content_type(), response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.headers.get_content_type(), error.read()

    def board(self, now=AS_OF):
        status, content_type, body = self.request(f"/api/board?now={now}")
        self.assertEqual((status, content_type), (200, "application/json"))
        return json.loads(body)

    def test_index_page_is_served(self):
        status, content_type, body = self.request("/")
        self.assertEqual((status, content_type), (200, "text/html"))
        self.assertIn(b"Support Ops Board", body)

    def test_board_returns_evaluation_for_requested_time(self):
        payload = self.board()
        self.assertEqual(payload["now"], AS_OF)
        self.assertEqual(payload["clock"], "live")
        self.assertEqual(len(payload["tickets"]), 26)
        self.assertEqual(sum(payload["counts"].values()), 26)
        self.assertEqual([b["id"] for b in payload["buckets"]][0], "act_now")
        first = payload["tickets"][0]
        self.assertEqual(first["bucket"], "act_now")
        self.assertTrue(first["next_action"] and first["reasons"])

    def test_board_without_now_uses_the_server_clock(self):
        status, _, body = self.request("/api/board")
        self.assertEqual(status, 200)
        self.assertNotEqual(json.loads(body)["now"], AS_OF)

    def test_snooze_writes_state_and_moves_the_ticket(self):
        seed_before = self.seed.read_bytes()
        before = {t["id"]: t for t in self.board()["tickets"]}
        self.assertEqual(before["SUP-1019"]["bucket"], "waiting_customer")

        status, _, body = self.request("/api/tickets/SUP-1019/snooze", {"until": "2026-01-18T09:00:00Z"})
        self.assertEqual((status, json.loads(body)), (200, {"ok": True, "ticket": "SUP-1019"}))
        after = {t["id"]: t for t in self.board()["tickets"]}
        self.assertEqual((after["SUP-1019"]["bucket"], after["SUP-1019"]["state"]), ("scheduled", "snoozed"))
        self.assertEqual({t["id"]: t for t in self.board("2026-01-18T09:00:00Z")["tickets"]}["SUP-1019"]["rule"],
                         "follow_up_due")

        self.assertEqual(self.request("/api/tickets/SUP-1019/reset", {})[0], 200)
        self.assertEqual({t["id"]: t for t in self.board()["tickets"]}["SUP-1019"], before["SUP-1019"])
        self.assertEqual(self.seed.read_bytes(), seed_before)

    def test_follow_up_can_be_set_and_cleared(self):
        self.assertEqual(self.request("/api/tickets/SUP-1020/follow-up", {"at": "2026-01-16T08:00:00Z"})[0], 200)
        ticket = {t["id"]: t for t in self.board()["tickets"]}["SUP-1020"]
        self.assertEqual((ticket["bucket"], ticket["follow_up_at"]), ("scheduled", "2026-01-16T08:00:00Z"))
        self.assertEqual(self.request("/api/tickets/SUP-1020/follow-up", {"at": None})[0], 200)
        self.assertIsNone({t["id"]: t for t in self.board()["tickets"]}["SUP-1020"]["follow_up_at"])
        self.request("/api/tickets/SUP-1020/reset", {})

    def test_errors_are_json_with_the_right_status(self):
        cases = [
            (("/api/board?now=yesterday",), 400),
            (("/api/nope",), 404),
            (("/api/tickets/SUP-9999/snooze", {"until": AS_OF}), 404),
            (("/api/tickets/SUP-1003/snooze", {}), 400),
            (("/api/tickets/SUP-1003/follow-up", {}), 400),
            (("/api/tickets/SUP-1003/explode", {}), 404),
            (("/api/tickets/SUP-1022/snooze", {"until": AS_OF}), 409),
            (("/api/tickets/SUP-1003/snooze", {"until": AS_OF}, {"Content-Type": "text/plain"}), 415),
            (("/api/board", None, {"Host": "evil.example.com"}), 403),
        ]
        for args, expected in cases:
            status, content_type, body = self.request(*args)
            self.assertEqual((status, content_type), (expected, "application/json"), args[0])
            self.assertIn("error", json.loads(body))


if __name__ == "__main__":
    unittest.main()
