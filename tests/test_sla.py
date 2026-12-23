import unittest
from datetime import timedelta

from board import sla
from board.sla import Policy, PolicyError, compute_sla, load_policy
from helpers import NOW, POLICY, ago, escalation, make_ticket


class SlaMaths(unittest.TestCase):
    def test_first_response_clock_runs_from_creation(self):
        ticket = make_ticket(type="incident", priority="P2", created_at=ago(minutes=10), last_agent_message_at=None)
        state = compute_sla(ticket, NOW, POLICY)
        self.assertEqual((state.kind, state.status), ("first_response", "ok"))
        self.assertEqual(state.target, timedelta(minutes=30))
        self.assertEqual(state.due_at, NOW + timedelta(minutes=20))
        self.assertEqual(state.remaining, timedelta(minutes=20))

    def test_next_update_clock_runs_from_unanswered_customer_message(self):
        ticket = make_ticket(type="incident", priority="P2",
                             last_agent_message_at=ago(hours=3), last_customer_message_at=ago(minutes=50))
        state = compute_sla(ticket, NOW, POLICY)
        self.assertEqual((state.kind, state.status), ("next_update", "ok"))
        self.assertEqual(state.remaining, timedelta(minutes=70))

    def test_next_update_clock_runs_from_our_last_message_while_escalated(self):
        ticket = make_ticket(type="incident", priority="P2", escalation=escalation(),
                             last_agent_message_at=ago(minutes=100))
        state = compute_sla(ticket, NOW, POLICY)
        self.assertEqual((state.kind, state.status), ("next_update", "at_risk"))
        self.assertEqual(state.remaining, timedelta(minutes=20))

    def test_paused_while_waiting_on_customer(self):
        state = compute_sla(make_ticket(last_agent_message_at=ago(days=20)), NOW, POLICY)
        self.assertEqual(state.status, "paused")
        self.assertIsNone(state.due_at)
        self.assertFalse(state.is_running)

    def test_resolved_escalation_does_not_keep_the_clock_running(self):
        ticket = make_ticket(escalation=escalation(status="resolved"), last_agent_message_at=ago(days=20))
        self.assertEqual(compute_sla(ticket, NOW, POLICY).status, "paused")

    def test_closed_has_no_sla(self):
        state = compute_sla(make_ticket(state="closed", last_agent_message_at=None), NOW, POLICY)
        self.assertEqual(state.status, "not_applicable")

    def test_status_boundaries(self):
        """incident/P2 first response: 30m target, at risk in the last 25% (7.5m)."""
        def status(minutes_old, seconds=0):
            ticket = make_ticket(type="incident", priority="P2", last_agent_message_at=None,
                                 created_at=ago(minutes=minutes_old, seconds=seconds))
            return compute_sla(ticket, NOW, POLICY).status

        self.assertEqual(status(22), "ok")
        self.assertEqual(status(22, 30), "at_risk")   # exactly 7.5m left
        self.assertEqual(status(30), "at_risk")       # due exactly now: not breached yet
        self.assertEqual(status(30, 1), "breached")

    def test_breached_reports_negative_remaining(self):
        ticket = make_ticket(type="incident", priority="P1", last_agent_message_at=None, created_at=ago(hours=1))
        state = compute_sla(ticket, NOW, POLICY)
        self.assertEqual(state.status, "breached")
        self.assertEqual(state.remaining, timedelta(minutes=-45))
        self.assertEqual(state.summary(), "First response breached 45m ago")
        self.assertEqual(state.to_dict()["remaining_minutes"], -45)

    def test_targets_depend_on_type_and_priority(self):
        self.assertEqual(POLICY.target_for("incident", "P1").first_response_minutes, 15)
        self.assertEqual(POLICY.target_for("question", "P4").next_update_minutes, 7200)
        for ticket_type in ("incident", "service_request", "question"):
            minutes = [POLICY.target_for(ticket_type, p).first_response_minutes for p in ("P1", "P2", "P3", "P4")]
            self.assertEqual(minutes, sorted(minutes), "higher priority must never have a longer target")

    def test_summaries(self):
        self.assertEqual(compute_sla(make_ticket(), NOW, POLICY).summary(), "Paused (waiting on customer)")
        ticket = make_ticket(last_agent_message_at=None, created_at=ago(hours=2))
        self.assertEqual(compute_sla(ticket, NOW, POLICY).summary(), "First response due in 6h")


class PolicyConfig(unittest.TestCase):
    def test_bundled_config_loads(self):
        policy = load_policy()
        self.assertEqual(len(policy.targets), 12)
        self.assertEqual(policy.nudge_after_days, 3)

    def test_missing_target_is_rejected(self):
        with self.assertRaises(PolicyError):
            Policy.from_dict({"targets": {"incident": {"P1": {"first_response_minutes": 15}}}})

    def test_invalid_thresholds_are_rejected(self):
        import json
        data = json.loads(sla.DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
        with self.assertRaises(PolicyError):
            Policy.from_dict({**data, "at_risk_fraction": 1.5})
        with self.assertRaises(PolicyError):
            Policy.from_dict({**data, "nudge_after_days": 0})

    def test_unreadable_file_is_reported(self):
        with self.assertRaises(PolicyError):
            load_policy("does-not-exist.json")


if __name__ == "__main__":
    unittest.main()
