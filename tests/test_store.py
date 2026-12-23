import json
import shutil
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from board.store import StoreError, TicketStore, UnknownTicket, default_state_path, load_seed
from helpers import NOW, SEED


class StoreRoundTrip(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="board-test-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.seed = self.dir / "tickets.json"
        shutil.copyfile(SEED, self.seed)
        self.seed_bytes = self.seed.read_bytes()
        self.store = TicketStore(self.seed)

    def ticket(self, ticket_id, store=None):
        return next(t for t in (store or self.store).tickets() if t.id == ticket_id)

    def test_loads_seed_without_creating_state(self):
        self.assertEqual(len(self.store.tickets()), 26)
        self.assertEqual(self.store.state_path, self.dir / "tickets.state.json")
        self.assertFalse(self.store.state_path.exists())

    def test_snooze_round_trip_leaves_seed_pristine(self):
        until = NOW + timedelta(days=2)
        self.store.snooze("SUP-1003", until)
        reopened = TicketStore(self.seed)  # a fresh instance reads the state file back
        ticket = self.ticket("SUP-1003", reopened)
        self.assertEqual((ticket.state, ticket.follow_up_at), ("snoozed", until))
        self.assertEqual(self.seed.read_bytes(), self.seed_bytes)
        state = json.loads(self.store.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["overrides"], {"SUP-1003": {"state": "snoozed", "follow_up_at": "2026-01-17T14:00:00Z"}})

    def test_set_and_clear_follow_up(self):
        self.store.set_follow_up("SUP-1019", NOW + timedelta(hours=6))
        ticket = self.ticket("SUP-1019")
        self.assertEqual((ticket.state, ticket.follow_up_at), ("open", NOW + timedelta(hours=6)))
        self.store.set_follow_up("SUP-1019", None)
        self.assertIsNone(self.ticket("SUP-1019").follow_up_at)

    def test_clearing_follow_up_wakes_a_snoozed_ticket(self):
        self.assertEqual(self.ticket("SUP-1012").state, "snoozed")
        self.store.set_follow_up("SUP-1012", None)
        ticket = self.ticket("SUP-1012")
        self.assertEqual((ticket.state, ticket.follow_up_at), ("open", None))

    def test_reset_restores_seed_values(self):
        before = self.store.tickets()
        self.store.snooze("SUP-1003", NOW)
        self.store.snooze("SUP-1005", NOW)
        self.store.reset("SUP-1003")
        self.assertEqual(list(self.store.overrides()), ["SUP-1005"])
        self.store.reset()
        self.assertEqual(self.store.tickets(), before)

    def test_unknown_and_closed_tickets_are_rejected(self):
        with self.assertRaises(UnknownTicket):
            self.store.snooze("SUP-9999", NOW)
        with self.assertRaises(StoreError):
            self.store.snooze("SUP-1022", NOW)
        self.assertFalse(self.store.state_path.exists())

    def test_state_file_cannot_override_other_fields(self):
        self.store.state_path.write_text(
            json.dumps({"overrides": {"SUP-1003": {"priority": "P1", "state": "snoozed"}}}), encoding="utf-8")
        ticket = self.ticket("SUP-1003")
        self.assertEqual((ticket.priority, ticket.state), ("P3", "snoozed"))

    def test_bad_files_raise_store_errors(self):
        with self.assertRaises(StoreError):
            load_seed(self.dir / "missing.json")
        bad = self.dir / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        with self.assertRaises(StoreError):
            load_seed(bad)
        bad.write_text(json.dumps([{"id": "A"}, {"id": "A"}]), encoding="utf-8")
        with self.assertRaises(StoreError):
            load_seed(bad)
        bad.write_text(json.dumps([{"id": "A"}]), encoding="utf-8")  # readable JSON, invalid ticket
        with self.assertRaises(StoreError):
            TicketStore(bad).tickets()

    def test_seed_may_be_a_bare_list(self):
        bare = self.dir / "bare.json"
        bare.write_text(json.dumps(load_seed(self.seed)[:2]), encoding="utf-8")
        self.assertEqual(len(TicketStore(bare).tickets()), 2)
        self.assertEqual(default_state_path(bare).name, "bare.state.json")


if __name__ == "__main__":
    unittest.main()
