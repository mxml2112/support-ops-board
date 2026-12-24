import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from board.__main__ import main
from board.rules import RULE_NAMES
from helpers import ROOT, SEED

AS_OF = "2026-01-15T14:00:00Z"


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Cli(unittest.TestCase):
    def test_json_report_on_example_data_exercises_every_rule(self):
        code, out, _ = run("evaluate", str(SEED), "--now", AS_OF, "--format", "json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        winners = {ticket["rule"] for ticket in payload["tickets"]}
        self.assertEqual(winners, set(RULE_NAMES), "the example data must show every rule deciding a placement")
        self.assertEqual(payload["counts"], {"act_now": 16, "waiting_customer": 4, "waiting_engineering": 2,
                                             "scheduled": 2, "done": 2})
        self.assertEqual(payload["misfiled_count"], 6)

    def test_markdown_report(self):
        code, out, _ = run("evaluate", str(SEED), "--now", AS_OF)
        self.assertEqual(code, 0)
        self.assertIn("# Support Ops Board", out)
        self.assertIn("## Act now (16)", out)
        self.assertIn("| SUP-1003 | P3 | MXML Calvin Company | Reply to customer: last message 5h ago, unanswered |", out)
        self.assertIn("## Misfiled (6)", out)

    def test_report_for_an_earlier_time_lists_what_it_left_out(self):
        code, out, _ = run("evaluate", str(SEED), "--now", "2026-01-05T09:00:00Z")
        self.assertEqual(code, 0)
        self.assertIn("## Not evaluated (", out)
        self.assertNotIn("| SUP-1026 |", out)  # created on 14 Jan
        self.assertIn("- **SUP-1026** (MXML Popeye Company): created_at", out)

    def test_committed_sample_matches_the_engine(self):
        """examples/sample-evaluation.md must be regenerated whenever rules or data change."""
        _, out, _ = run("evaluate", str(SEED), "--now", AS_OF)
        sample = (ROOT / "examples" / "sample-evaluation.md").read_text(encoding="utf-8")
        self.assertEqual(sample, out)

    def test_output_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.md"
            code, out, _ = run("evaluate", str(SEED), "--now", AS_OF, "--output", str(target))
            self.assertEqual((code, out), (0, ""))
            self.assertTrue(target.read_text(encoding="utf-8").startswith("# Support Ops Board"))

    def test_missing_file_is_a_clean_error(self):
        code, _, err = run("evaluate", "no-such-file.json")
        self.assertEqual(code, 2)
        self.assertIn("error:", err)


if __name__ == "__main__":
    unittest.main()
