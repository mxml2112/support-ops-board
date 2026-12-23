import unittest

from board.rules import detect_misfiled, evaluate_ticket, expected_waiting_on
from helpers import NOW, POLICY, ago, escalation, make_ticket


class Misfiled(unittest.TestCase):
    def test_consistent_flags_are_not_misfiled(self):
        self.assertIsNone(detect_misfiled(make_ticket(waiting_on="customer")))
        self.assertIsNone(detect_misfiled(make_ticket(waiting_on="engineering", escalation=escalation())))
        replied = make_ticket(waiting_on="none", last_agent_message_at=ago(hours=3),
                              last_customer_message_at=ago(hours=1))
        self.assertIsNone(detect_misfiled(replied))

    def test_marked_customer_but_customer_already_replied(self):
        ticket = make_ticket(waiting_on="customer", last_agent_message_at=ago(hours=3),
                             last_customer_message_at=ago(hours=1))
        misfiled = detect_misfiled(ticket)
        self.assertEqual((misfiled.marked, misfiled.expected), ("customer", "none"))
        self.assertIn("customer replied after our last message", misfiled.detail)

    def test_marked_customer_but_never_answered(self):
        misfiled = detect_misfiled(make_ticket(waiting_on="customer", last_agent_message_at=None))
        self.assertEqual(misfiled.expected, "none")
        self.assertIn("no response has been sent", misfiled.detail)

    def test_marked_customer_but_engineering_is_working_on_it(self):
        misfiled = detect_misfiled(make_ticket(waiting_on="customer", escalation=escalation()))
        self.assertEqual(misfiled.expected, "engineering")
        self.assertIn("ENG-1", misfiled.detail)

    def test_marked_engineering_without_escalation(self):
        misfiled = detect_misfiled(make_ticket(waiting_on="engineering"))
        self.assertEqual(misfiled.expected, "customer")
        self.assertIn("no linked escalation", misfiled.detail)

    def test_marked_engineering_but_escalation_is_resolved(self):
        misfiled = detect_misfiled(make_ticket(waiting_on="engineering", escalation=escalation(status="Resolved")))
        self.assertEqual(misfiled.expected, "customer")
        self.assertIn("ENG-1 is Resolved", misfiled.detail)

    def test_marked_engineering_but_customer_is_waiting_on_us(self):
        ticket = make_ticket(waiting_on="engineering", escalation=escalation(),
                             last_agent_message_at=ago(hours=3), last_customer_message_at=ago(hours=1))
        self.assertEqual(detect_misfiled(ticket).expected, "none")

    def test_not_marked_but_ball_is_elsewhere(self):
        self.assertEqual(detect_misfiled(make_ticket(waiting_on="none")).expected, "customer")
        self.assertEqual(detect_misfiled(make_ticket(waiting_on="none", escalation=escalation())).expected,
                         "engineering")

    def test_closed_tickets_are_never_flagged(self):
        self.assertIsNone(detect_misfiled(make_ticket(state="closed", waiting_on="engineering")))

    def test_expected_waiting_on(self):
        self.assertEqual(expected_waiting_on(make_ticket()), "customer")
        self.assertEqual(expected_waiting_on(make_ticket(last_agent_message_at=None)), "none")

    def test_evaluation_carries_the_flag(self):
        result = evaluate_ticket(make_ticket(waiting_on="engineering"), NOW, POLICY)
        self.assertEqual(result.to_dict()["misfiled"]["marked"], "engineering")
        self.assertIsNone(evaluate_ticket(make_ticket(), NOW, POLICY).to_dict()["misfiled"])


if __name__ == "__main__":
    unittest.main()
