# Support Ops Board

A local, single-user board for a support engineer that answers one question: **which tickets are my turn right now, and what exactly do I do next?** A small rule engine reads plain ticket facts (who wrote last, follow-up dates, linked escalations, SLA targets) and places every ticket in one of five buckets with a one-line next action and the list of rules that put it there. It runs on the Python standard library alone: a tiny HTTP server, one HTML page, a JSON file.

> This is a synthetic, independent portfolio project. It is not a product, it is not an implementation for any employer, and it contains no real customer data: every company, person and ticket in `examples/` is fictional.

**[Open the live demo](https://mxml2112.github.io/support-ops-board/)**: a read-only snapshot of the example board, no install needed.

![The board with the example tickets: five columns, SLA chips and misfiled flags](docs/img/board.png)

## Why it exists

Support work rarely fails because nobody knew the answer. It fails at hand-offs and forgotten follow-ups: the customer replied on a ticket still marked "waiting on customer", engineering posted an update nobody relayed, a snooze had no wake-up date, a promised "I'll check back Thursday" slid into the next week. Helpdesk queues show state; they do not say whose move it is.

This board derives "whose turn" from facts instead of from the status someone remembered to set, and it explains every placement so the answer can be trusted or challenged.

## Features

| Feature | What it does |
| --- | --- |
| Whose-turn engine | Places each ticket in `act_now`, `waiting_customer`, `waiting_engineering`, `scheduled` or `done` |
| Next action | One concrete sentence per ticket, e.g. "Reply to customer: last message 5h ago, unanswered" |
| Explainable placement | Every rule that fired is listed; the first by precedence decides, the rest are supporting reasons |
| SLA state | First-response and next-update targets by type and priority, with time remaining, at-risk and breached |
| Misfiled detection | Flags tickets whose manual `waiting_on` flag contradicts the facts |
| Time travel | `now` is an input: evaluate the board as of any moment, in the UI, the API or the CLI |
| Web board | Columns per bucket, SLA chips, filters by customer, priority and assignee, light and dark themes |
| CLI report | The same evaluation as Markdown or JSON, for a morning summary or a script |
| Static export | `export-static` writes the board as one read-only HTML file, which is what the live demo is |
| Pristine seed | Snooze and follow-up changes go to a separate state file; the ticket data is never modified |

## Quick start

Requires Python 3.11 or newer. There is nothing to install.

```bash
# Web board with the example data, clock pinned to the moment the data was designed for
python -m board serve --port 8790 --data examples/tickets.json --now 2026-01-15T14:00:00Z
# then open http://127.0.0.1:8790/

# One-off report on the command line
python -m board evaluate examples/tickets.json --now 2026-01-15T14:00:00Z --format markdown
python -m board evaluate examples/tickets.json --now 2026-01-15T14:00:00Z --format json

# The board as one read-only HTML file (this is how docs/index.html is built)
python -m board export-static examples/tickets.json --now 2026-01-15T14:00:00Z --output docs/index.html

# Tests
python -m unittest discover -s tests -v
```

Without `--now` the server uses the real clock, and the "Re-evaluate" button sends the browser's current time. The example tickets are dated January 2026, so pin the clock to see them as intended. The output of the Markdown command is committed as [`examples/sample-evaluation.md`](examples/sample-evaluation.md).

## Architecture

```mermaid
flowchart LR
    seed[("examples/tickets.json<br/>seed, read-only")] --> store
    state[("tickets.state.json<br/>snooze / follow-up overrides")] <--> store
    config[("sla_config.json<br/>targets and thresholds")] --> sla

    subgraph board["board package"]
        store["store.py<br/>merge seed + overrides"]
        sla["sla.py<br/>SLA clocks"]
        rules["rules.py<br/>pure rules + precedence"]
        server["server.py<br/>http.server, JSON API"]
        cli["__main__.py<br/>serve / evaluate"]
        store --> rules
        sla --> rules
        rules --> server
        rules --> cli
    end

    now(["now"]) --> rules
    server --> page["static/index.html<br/>vanilla JS board"]
    cli --> report["Markdown / JSON report"]
```

| File | Role |
| --- | --- |
| `board/models.py` | `Ticket` and `Escalation` facts, validation, time helpers |
| `board/sla.py` | SLA policy loading and clock maths |
| `board/rules.py` | The rules, their precedence, misfiled detection, board evaluation |
| `board/store.py` | Seed reader and atomic state-file writer |
| `board/server.py` | HTTP routes: `GET /api/board`, `POST /api/tickets/{id}/snooze`, `/follow-up`, `/reset` |
| `board/report.py` | Markdown rendering |
| `board/export.py` | Static export: the page with one evaluation embedded |
| `board/sla_config.json` | SLA targets per type and priority, nudge and closure thresholds |

## The rules

Each rule is a pure function `rule(ticket, now, policy) -> Finding | None`. All rules run on every ticket. The table is in precedence order: the first rule that fires decides the bucket and the next action, and the others are kept as reasons.

| # | Rule | Fires when | Bucket | Example next action |
| --- | --- | --- | --- | --- |
| 1 | `closed` | Ticket is closed (terminal, nothing else fires) | `done` | Nothing to do: ticket is closed |
| 2 | `sla_breached` | The running SLA clock is past its target | `act_now` | Reply to customer now: next-update SLA breached 30m ago |
| 3 | `sla_at_risk` | Less than 25% of the SLA target is left | `act_now` | Send the first response: first-response SLA due in 3m |
| 4 | `customer_replied` | Customer wrote after our last message | `act_now` | Reply to customer: last message 5h ago, unanswered |
| 5 | `first_response_pending` | No agent message yet | `act_now` | Send the first response: ticket opened 4h ago, no reply yet |
| 6 | `escalation_update_unseen` | Linked escalation has an update newer than the last one we saw | `act_now` | Relay ENG-412 update to customer: status 'in_progress', updated 30m ago, not yet seen |
| 7 | `follow_up_due` | Follow-up date reached (also wakes a snoozed ticket) | `act_now` | Follow up as planned: follow-up date reached 2h ago |
| 8 | `unsent_draft` | A reply draft exists and was never sent | `act_now` | Send or discard the drafted reply: it is still unsent |
| 9 | `snoozed_without_date` | Snoozed with no wake-up time | `act_now` | Set a follow-up date: ticket is snoozed with no wake-up time |
| 10 | `scheduled` | Follow-up or snooze date is in the future | `scheduled` | No action until 2026-01-16 09:00 UTC (in 19h) |
| 11 | `customer_silent_close` | Already nudged, and silent for 4 more days | `act_now` | Propose closure: no customer reply for 5d 4h since our nudge |
| 12 | `customer_silent_nudge` | Waiting on customer for 3 days, no nudge sent | `act_now` | Send a polite nudge: no customer reply for 4d 5h |
| 13 | `waiting_engineering` | Open escalation, nothing new to relay | `waiting_engineering` | Wait for engineering on ENG-377 (status 'in_progress'); next customer update due in 18h |
| 14 | `waiting_customer` | Our message is the last one | `waiting_customer` | Wait for customer: we replied 23h ago, nudge due in 2d 1h |

The precedence encodes a few deliberate choices. A customer reply, an unseen escalation update or an SLA at risk all override a snooze: a plan to look later does not survive new facts. A future follow-up date suppresses the nudge: if you scheduled a check-in, the board does not second-guess it. Within `act_now`, tickets are ordered by rule precedence and then by SLA time remaining, so breaches are at the top.

### SLA clocks

At most one clock runs per ticket. `first_response` runs from creation until the first agent message. `next_update` runs from the customer's unanswered message, or from our own last message while a linked escalation is open, because the customer still expects periodic updates while engineering works. When the ball is with the customer the clock is paused. Targets live in [`board/sla_config.json`](board/sla_config.json).

### Misfiled detection

Separately from the bucket, the engine compares the manual `waiting_on` flag with what the facts imply and flags disagreements, for example:

- marked waiting on customer, but the customer replied after our last message;
- marked waiting on customer, but no response was ever sent;
- marked waiting on engineering, but there is no linked escalation, or it is already resolved;
- not marked at all, but an escalation is still open with engineering.

The bucket never depends on the manual flag. The flag is only checked, never trusted.

## Design decisions

- **Deterministic rules instead of a model.** Every placement can be traced to named rules and the facts they read. When the board says "act now", the card shows why; when it is wrong, the fix is a rule or a threshold, and a test pins it. A classifier would be harder to trust for exactly the tickets that matter most.
- **`now` is injected.** No rule reads the system clock. The same function serves the live board, the "as of" picker, the CLI and the tests, and time-dependent behaviour (SLA boundaries, nudge thresholds) is tested to the second without sleeping or patching.
- **All rules run; precedence picks the winner.** Rules stay small and independent instead of forming one long `if/elif` chain, and the secondary findings are useful context ("follow-up is due" and "there is an unsent draft").
- **No dependencies.** `http.server`, `json`, `dataclasses`, `unittest`. It runs anywhere Python does and there is no supply chain to audit.
- **The seed is read-only.** User changes are per-ticket overrides in a separate state file, limited to `state` and `follow_up_at`, written atomically. Deleting the state file restores the original data.
- **Local by default.** The server binds to loopback, rejects requests whose `Host` is not a loopback name, and only accepts JSON bodies on write routes. The page builds DOM nodes from text, never from HTML strings.

## Limitations

- SLA targets are calendar time (24x7). Business hours, holidays and per-customer contracts are not modelled.
- Tickets come from a JSON file. There is no connector to a helpdesk or an issue tracker; an importer would have to map their fields to the facts listed in `board/models.py`.
- It is a single-user tool: no authentication, no multi-user state, no audit trail. Do not expose it beyond localhost.
- The board cannot send a reply, close a ticket or mark an escalation update as seen; those happen in the source system and arrive as new facts.
- A snooze does not pause an SLA clock. That is intentional, but some teams define it differently.
- "Nudged once, then propose closure" relies on a `nudge_count` fact that the source system has to provide.

## License

MIT. See [LICENSE](LICENSE).
