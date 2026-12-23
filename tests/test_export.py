import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from board.__main__ import main
from board.export import MARKER, render_static
from helpers import ROOT, SEED

AS_OF = "2026-01-15T14:00:00Z"
PREFIX = "<script>window.BOARD_SNAPSHOT = "


def export_to(path):
    with contextlib.redirect_stdout(io.StringIO()):
        return main(["export-static", str(SEED), "--now", AS_OF, "--output", str(path)])


def snapshot_of(html):
    start = html.index(PREFIX) + len(PREFIX)
    return json.loads(html[start:html.index(";</script>", start)].replace("<\\/", "</"))


class StaticExport(unittest.TestCase):
    def test_export_embeds_the_evaluated_board(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "demo" / "index.html"
            self.assertEqual(export_to(target), 0)
            html = target.read_text(encoding="utf-8")
        self.assertNotIn(MARKER, html)
        board = snapshot_of(html)
        self.assertEqual(len(board["tickets"]), 26)
        self.assertEqual(board["counts"]["act_now"], 16)
        self.assertEqual(board["clock"], "fixed")

    def test_ticket_text_cannot_close_the_script_element(self):
        html = render_static({"tickets": [{"subject": "</script><b>x</b>"}], "now": AS_OF})
        self.assertEqual(html.count("</script>"), 2, "only the snapshot and the page script may end a script element")
        self.assertEqual(snapshot_of(html)["tickets"][0]["subject"], "</script><b>x</b>")

    def test_committed_demo_page_is_up_to_date(self):
        committed = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "index.html"
            export_to(target)
            self.assertEqual(committed, target.read_text(encoding="utf-8"),
                             "docs/index.html is stale: run the export-static command from the README")


if __name__ == "__main__":
    unittest.main()
