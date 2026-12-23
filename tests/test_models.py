import unittest
from datetime import datetime, timedelta, timezone

from board.models import Ticket, TicketError, format_time, humanize, parse_time
from helpers import make_ticket


class TimeHelpers(unittest.TestCase):
    def test_parse_accepts_z_offsets_and_naive(self):
        expected = datetime(2026, 1, 15, 14, 0, tzinfo=timezone.utc)
        self.assertEqual(parse_time("2026-01-15T14:00:00Z"), expected)
        self.assertEqual(parse_time("2026-01-15T16:00:00+02:00"), expected)
        self.assertEqual(parse_time("2026-01-15T14:00"), expected)
        self.assertIsNone(parse_time(None))
        self.assertIsNone(parse_time(""))

    def test_parse_rejects_garbage(self):
        for bad in ("tomorrow", 12345):
            with self.assertRaises(TicketError):
                parse_time(bad)

    def test_format_round_trip(self):
        self.assertEqual(format_time(parse_time("2026-01-15T16:00:00+02:00")), "2026-01-15T14:00:00Z")

    def test_humanize(self):
        cases = {
            timedelta(seconds=20): "under 1m", timedelta(minutes=45): "45m", timedelta(hours=5): "5h",
            timedelta(hours=5, minutes=20): "5h 20m", timedelta(days=2, hours=3): "2d 3h",
            timedelta(days=4): "4d", timedelta(minutes=-30): "30m",
        }
        for delta, text in cases.items():
            self.assertEqual(humanize(delta), text)


class TicketParsing(unittest.TestCase):
    def test_round_trip(self):
        ticket = make_ticket(escalation={"key": "ENG-9", "status": "open"}, nudge_count=2)
        self.assertEqual(Ticket.from_dict(ticket.to_dict()), ticket)

    def test_validation(self):
        for bad in ({"priority": "P9"}, {"type": "bug"}, {"state": "pending"}, {"waiting_on": "nobody"},
                    {"created_at": None}, {"id": ""}, {"nudge_count": -1}, {"escalation": {"key": "ENG-1"}}):
            with self.assertRaises(TicketError, msg=str(bad)):
                make_ticket(**bad)


if __name__ == "__main__":
    unittest.main()
