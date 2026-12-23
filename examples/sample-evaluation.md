# Support Ops Board

Evaluated as of **2026-01-15 14:00 UTC**: 26 tickets, 16 need action now, 6 misfiled.

## Act now (16)

| Ticket | Pri | Customer | Next action | SLA | Rule |
| --- | --- | --- | --- | --- | --- |
| SUP-1026 | P2 | MXML Popeye Company | Send the first response now: first-response SLA breached 2h ago | First response breached 2h ago | `sla_breached` |
| SUP-1018 | P1 | MXML Presto Company | Send a holding update on ENG-419 now: next-update SLA breached 30m ago | Next update breached 30m ago | `sla_breached` |
| SUP-1002 | P2 | MXML Presto Company | Reply to customer now: next-update SLA breached 30m ago | Next update breached 30m ago | `sla_breached` |
| SUP-1001 | P1 | MXML Snoopy Company | Send the first response: first-response SLA due in 3m | First response due in 3m | `sla_at_risk` |
| SUP-1017 | P2 | MXML Mafalda Company | Send a holding update on ENG-420: next-update SLA due in 20m | Next update due in 20m | `sla_at_risk` |
| SUP-1003 | P3 | MXML Calvin Company | Reply to customer: last message 5h ago, unanswered | Next update due in 1d 19h | `customer_replied` |
| SUP-1004 | P3 | MXML Garfield Company | Review and send the drafted reply: customer has been waiting 2h | Next update due in 1d 22h | `customer_replied` |
| SUP-1005 | P4 | MXML Popeye Company | Send the first response: ticket opened 4h ago, no reply yet | First response due in 20h | `first_response_pending` |
| SUP-1006 | P2 | MXML Snoopy Company | Relay ENG-412 update to customer: status 'in_progress', updated 30m ago, not yet seen | Next update due in 1h | `escalation_update_unseen` |
| SUP-1007 | P3 | MXML Presto Company | Tell the customer ENG-398 is resolved and confirm the fix: updated 3h ago | Paused (waiting on customer) | `escalation_update_unseen` |
| SUP-1008 | P3 | MXML Calvin Company | Follow up as planned: follow-up date reached 2h ago | Paused (waiting on customer) | `follow_up_due` |
| SUP-1009 | P4 | MXML Mafalda Company | Follow up as planned: follow-up date reached 6h ago | Paused (waiting on customer) | `follow_up_due` |
| SUP-1010 | P3 | MXML Mafalda Company | Send or discard the drafted reply: it is still unsent | Paused (waiting on customer) | `unsent_draft` |
| SUP-1011 | P4 | MXML Popeye Company | Set a follow-up date: ticket is snoozed with no wake-up time | Paused (waiting on customer) | `snoozed_without_date` |
| SUP-1015 | P4 | MXML Garfield Company | Propose closure: no customer reply for 5d 4h since our nudge | Paused (waiting on customer) | `customer_silent_close` |
| SUP-1014 | P3 | MXML Popeye Company | Send a polite nudge: no customer reply for 4d 5h | Paused (waiting on customer) | `customer_silent_nudge` |

## Waiting on customer (4)

| Ticket | Pri | Customer | Next action | SLA | Rule |
| --- | --- | --- | --- | --- | --- |
| SUP-1020 | P2 | MXML Snoopy Company | Wait for customer: we replied 4h ago, nudge due in 2d 20h | Paused (waiting on customer) | `waiting_customer` |
| SUP-1024 | P3 | MXML Calvin Company | Wait for customer: we replied 1d 1h ago, nudge due in 1d 23h | Paused (waiting on customer) | `waiting_customer` |
| SUP-1019 | P3 | MXML Calvin Company | Wait for customer: we replied 23h ago, nudge due in 2d 1h | Paused (waiting on customer) | `waiting_customer` |
| SUP-1021 | P4 | MXML Mafalda Company | Wait for customer: we replied 1d 22h ago, closure proposal due in 2d 2h | Paused (waiting on customer) | `waiting_customer` |

## Waiting on engineering (2)

| Ticket | Pri | Customer | Next action | SLA | Rule |
| --- | --- | --- | --- | --- | --- |
| SUP-1016 | P3 | MXML Snoopy Company | Wait for engineering on ENG-377 (status 'in_progress'); next customer update due in 18h | Next update due in 18h | `waiting_engineering` |
| SUP-1025 | P3 | MXML Garfield Company | Wait for engineering on ENG-409 (status 'in_progress'); next customer update due in 19h | Next update due in 19h | `waiting_engineering` |

## Scheduled (2)

| Ticket | Pri | Customer | Next action | SLA | Rule |
| --- | --- | --- | --- | --- | --- |
| SUP-1012 | P4 | MXML Garfield Company | No action until 2026-01-16 09:00 UTC (in 19h) | Paused (waiting on customer) | `scheduled` |
| SUP-1013 | P4 | MXML Presto Company | No action until 2026-01-19 09:00 UTC (in 3d 19h) | Next update due in 3d 20h | `scheduled` |

## Done (2)

| Ticket | Pri | Customer | Next action | SLA | Rule |
| --- | --- | --- | --- | --- | --- |
| SUP-1022 | P2 | MXML Presto Company | Nothing to do: ticket is closed | No SLA (closed) | `closed` |
| SUP-1023 | P4 | MXML Popeye Company | Nothing to do: ticket is closed | No SLA (closed) | `closed` |

## Misfiled (6)

Tickets whose manual `waiting_on` flag disagrees with the facts:

- **SUP-1026** (MXML Popeye Company): Marked waiting on customer, but no response has been sent yet.
- **SUP-1002** (MXML Presto Company): Marked waiting on customer, but the customer replied after our last message.
- **SUP-1007** (MXML Presto Company): Marked waiting on engineering, but escalation ENG-398 is resolved.
- **SUP-1020** (MXML Snoopy Company): Not marked as waiting, but our message is the last one: the ball is with the customer.
- **SUP-1024** (MXML Calvin Company): Marked waiting on engineering, but there is no linked escalation.
- **SUP-1025** (MXML Garfield Company): Marked waiting on customer, but escalation ENG-409 is still open with engineering.
