import unittest
from datetime import timedelta

from board import rules
from board.rules import evaluate_board, evaluate_ticket
from helpers import NOW, POLICY, ago, ahead, escalation, make_ticket


def fired(ticket, now=NOW):
    return [finding.rule for finding in evaluate_ticket(ticket, now, POLICY).reasons]


class EachRule(unittest.TestCase):
    """One test per rule: when it fires, when it does not, and what it says."""

    def test_closed_is_terminal(self):
        ticket = make_ticket(state="closed", last_customer_message_at=ago(minutes=5), has_draft_reply=True)
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("done", "closed"))
        self.assertEqual(len(result.reasons), 1, "no other rule may fire for a closed ticket")
        self.assertIsNone(rules.rule_closed(make_ticket(), NOW, POLICY))

    def test_customer_replied(self):
        ticket = make_ticket(last_agent_message_at=ago(hours=8), last_customer_message_at=ago(hours=5))
        finding = rules.rule_customer_replied(ticket, NOW, POLICY)
        self.assertEqual(finding.bucket, "act_now")
        self.assertEqual(finding.next_action, "Reply to customer: last message 5h ago, unanswered")
        self.assertIsNone(rules.rule_customer_replied(make_ticket(), NOW, POLICY))

    def test_customer_replied_mentions_existing_draft(self):
        ticket = make_ticket(last_agent_message_at=ago(hours=8), last_customer_message_at=ago(hours=2),
                             has_draft_reply=True)
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual(result.rule, "customer_replied")
        self.assertIn("drafted reply", result.next_action)

    def test_first_response_pending(self):
        ticket = make_ticket(last_agent_message_at=None, created_at=ago(minutes=40), priority="P4")
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "first_response_pending"))
        self.assertIn("opened 40m ago", result.next_action)
        self.assertIsNone(rules.rule_first_response_pending(make_ticket(), NOW, POLICY))

    def test_escalation_update_unseen(self):
        ticket = make_ticket(escalation=escalation(updated=ago(hours=3), seen=ago(days=1)), priority="P4")
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "escalation_update_unseen"))
        self.assertIn("Relay ENG-1 update to customer", result.next_action)
        self.assertNotIn("waiting_engineering", fired(ticket), "an unseen update is not 'nothing new'")
        seen = make_ticket(escalation=escalation(updated=ago(hours=3), seen=ago(hours=2)))
        self.assertIsNone(rules.rule_escalation_update_unseen(seen, NOW, POLICY))

    def test_escalation_update_never_seen_counts_as_unseen(self):
        raw = {"key": "ENG-1", "status": "open", "last_update_at": ago(hours=1)}
        self.assertIsNotNone(rules.rule_escalation_update_unseen(make_ticket(escalation=raw), NOW, POLICY))

    def test_resolved_escalation_asks_to_confirm_fix(self):
        ticket = make_ticket(escalation=escalation(status="resolved", updated=ago(hours=3), seen=ago(days=1)))
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual(result.rule, "escalation_update_unseen")
        self.assertIn("ENG-1 is resolved", result.next_action)

    def test_follow_up_due(self):
        ticket = make_ticket(follow_up_at=ago(hours=2))
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "follow_up_due"))
        self.assertIn("reached 2h ago", result.next_action)
        self.assertIsNone(rules.rule_follow_up_due(make_ticket(follow_up_at=ahead(hours=2)), NOW, POLICY))

    def test_follow_up_due_wakes_a_snoozed_ticket(self):
        result = evaluate_ticket(make_ticket(state="snoozed", follow_up_at=ago(minutes=1)), NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "follow_up_due"))

    def test_follow_up_exactly_now_is_due(self):
        self.assertIsNotNone(rules.rule_follow_up_due(make_ticket(follow_up_at=NOW.isoformat()), NOW, POLICY))
        self.assertIsNone(rules.rule_scheduled(make_ticket(follow_up_at=NOW.isoformat()), NOW, POLICY))

    def test_unsent_draft(self):
        result = evaluate_ticket(make_ticket(has_draft_reply=True), NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "unsent_draft"))
        self.assertIsNone(rules.rule_unsent_draft(make_ticket(), NOW, POLICY))

    def test_snoozed_without_date(self):
        result = evaluate_ticket(make_ticket(state="snoozed"), NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "snoozed_without_date"))
        self.assertIsNone(rules.rule_snoozed_without_date(make_ticket(), NOW, POLICY))

    def test_scheduled(self):
        result = evaluate_ticket(make_ticket(state="snoozed", follow_up_at=ahead(hours=19)), NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("scheduled", "scheduled"))
        self.assertIn("in 19h", result.next_action)

    def test_scheduled_suppresses_the_nudge_but_not_a_customer_reply(self):
        quiet = make_ticket(last_agent_message_at=ago(days=5), follow_up_at=ahead(days=2))
        self.assertEqual(evaluate_ticket(quiet, NOW, POLICY).bucket, "scheduled")
        replied = make_ticket(state="snoozed", follow_up_at=ahead(days=2),
                              last_agent_message_at=ago(days=1), last_customer_message_at=ago(hours=1))
        self.assertEqual(evaluate_ticket(replied, NOW, POLICY).rule, "customer_replied")

    def test_customer_silent_nudge(self):
        ticket = make_ticket(last_agent_message_at=ago(days=4), last_customer_message_at=ago(days=5))
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "customer_silent_nudge"))
        self.assertEqual(result.next_action, "Send a polite nudge: no customer reply for 4d")
        early = make_ticket(last_agent_message_at=ago(days=2, hours=23))
        self.assertIsNone(rules.rule_customer_silent_nudge(early, NOW, POLICY))

    def test_customer_silent_close_only_after_a_nudge(self):
        nudged = make_ticket(last_agent_message_at=ago(days=5), nudge_count=1)
        result = evaluate_ticket(nudged, NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "customer_silent_close"))
        self.assertIn("Propose closure", result.next_action)
        not_nudged = make_ticket(last_agent_message_at=ago(days=30))
        self.assertIsNone(rules.rule_customer_silent_close(not_nudged, NOW, POLICY))
        too_early = make_ticket(last_agent_message_at=ago(days=3, hours=12), nudge_count=1)
        self.assertEqual(evaluate_ticket(too_early, NOW, POLICY).rule, "waiting_customer")

    def test_waiting_engineering(self):
        ticket = make_ticket(escalation=escalation(), type="incident", priority="P3")
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("waiting_engineering", "waiting_engineering"))
        self.assertIn("next customer update due in 23h", result.next_action)
        self.assertNotIn("customer_silent_nudge", fired(make_ticket(escalation=escalation(),
                                                                    last_agent_message_at=ago(hours=20),
                                                                    priority="P4", type="question")))

    def test_waiting_customer(self):
        result = evaluate_ticket(make_ticket(), NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("waiting_customer", "waiting_customer"))
        self.assertEqual(result.next_action, "Wait for customer: we replied 1h ago, nudge due in 2d 23h")

    def test_sla_breached_wins_and_names_what_is_owed(self):
        ticket = make_ticket(type="incident", priority="P2",
                             last_agent_message_at=ago(hours=5), last_customer_message_at=ago(hours=2, minutes=30))
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual((result.bucket, result.rule), ("act_now", "sla_breached"))
        self.assertEqual(result.next_action, "Reply to customer now: next-update SLA breached 30m ago")
        self.assertIn("customer_replied", fired(ticket))

    def test_sla_at_risk_on_first_response(self):
        ticket = make_ticket(type="incident", priority="P1", created_at=ago(minutes=12),
                             last_customer_message_at=ago(minutes=12), last_agent_message_at=None)
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual(result.rule, "sla_at_risk")
        self.assertEqual(result.next_action, "Send the first response: first-response SLA due in 3m")

    def test_sla_breach_overrides_a_snooze(self):
        ticket = make_ticket(type="incident", priority="P1", state="snoozed", follow_up_at=ahead(days=1),
                             escalation=escalation(), last_agent_message_at=ago(hours=2))
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual(result.rule, "sla_breached")
        self.assertTrue(result.next_action.startswith("Send a holding update on ENG-1 now"))


class Engine(unittest.TestCase):
    def test_rules_take_now_as_a_parameter(self):
        """The same facts give different, reproducible answers at different times."""
        ticket = make_ticket()
        self.assertEqual(evaluate_ticket(ticket, NOW, POLICY).rule, "waiting_customer")
        self.assertEqual(evaluate_ticket(ticket, NOW + timedelta(days=3), POLICY).rule, "customer_silent_nudge")
        self.assertEqual(evaluate_ticket(ticket, NOW, POLICY), evaluate_ticket(ticket, NOW, POLICY))

    def test_winner_is_first_reason_and_all_reasons_are_kept(self):
        ticket = make_ticket(last_agent_message_at=ago(days=4), has_draft_reply=True, follow_up_at=ago(hours=1))
        result = evaluate_ticket(ticket, NOW, POLICY)
        self.assertEqual(result.rule, result.reasons[0].rule)
        self.assertEqual(fired(ticket), ["follow_up_due", "unsent_draft", "customer_silent_nudge", "waiting_customer"])

    def test_every_rule_has_a_unique_name_and_known_bucket(self):
        self.assertEqual(len(set(rules.RULE_NAMES)), len(rules.RULES))
        for bucket in rules.BUCKET_TITLES:
            self.assertIn(bucket, rules.BUCKETS)

    def test_board_orders_buckets_and_puts_breaches_first(self):
        tickets = [
            make_ticket(id="quiet"),
            make_ticket(id="closed", state="closed"),
            make_ticket(id="reply", last_agent_message_at=ago(hours=8), last_customer_message_at=ago(hours=5)),
            make_ticket(id="breach", type="incident", priority="P1", last_agent_message_at=None,
                        created_at=ago(hours=1), last_customer_message_at=ago(hours=1)),
            make_ticket(id="later", state="snoozed", follow_up_at=ahead(days=1)),
        ]
        board = evaluate_board(tickets, NOW, POLICY)
        self.assertEqual([e.ticket.id for e in board.tickets], ["breach", "reply", "quiet", "later", "closed"])
        self.assertEqual(board.counts(), {"act_now": 2, "waiting_customer": 1, "waiting_engineering": 0,
                                          "scheduled": 1, "done": 1})
        payload = board.to_dict()
        self.assertEqual(payload["now"], "2026-01-15T14:00:00Z")
        self.assertEqual(payload["tickets"][0]["sla"]["status"], "breached")
        self.assertEqual(payload["skipped"], [])

    def test_looking_back_leaves_out_tickets_with_later_facts(self):
        tickets = [
            make_ticket(id="old", last_agent_message_at=ago(days=20)),
            make_ticket(id="answered-since"),  # our reply is from one hour ago
            make_ticket(id="not-created-yet", created_at=ago(days=2), last_customer_message_at=ago(days=2),
                        last_agent_message_at=None),
            make_ticket(id="planned", last_agent_message_at=ago(days=20), follow_up_at=ahead(days=3)),
        ]
        board = evaluate_board(tickets, NOW - timedelta(days=10), POLICY)
        self.assertEqual(sorted(e.ticket.id for e in board.tickets), ["old", "planned"])
        self.assertEqual({s.ticket.id: s.future_facts for s in board.skipped}, {
            "answered-since": ("last_agent_message_at",),
            "not-created-yet": ("created_at", "last_customer_message_at"),
        })
        self.assertEqual(sum(board.counts().values()), 2)

    def test_an_escalation_update_from_the_future_also_leaves_the_ticket_out(self):
        ticket = make_ticket(last_agent_message_at=ago(days=20), escalation=escalation(updated=ago(days=1)))
        board = evaluate_board([ticket], NOW - timedelta(days=10), POLICY)
        self.assertEqual(board.tickets, ())
        self.assertEqual(board.skipped[0].future_facts,
                         ("escalation.last_update_at", "escalation.last_seen_update_at"))


if __name__ == "__main__":
    unittest.main()
