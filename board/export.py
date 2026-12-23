"""Static export: the board page with one evaluation baked in.

The live board needs the local server. For a demo that can be hosted as a plain
file (GitHub Pages, an attachment, a shared drive) the same page is written with
the evaluated board embedded, and the page switches to a read-only mode.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

MARKER = "<!--BOARD_SNAPSHOT-->"
_PAGE = Path(__file__).with_name("static") / "index.html"


def render_static(board: dict[str, Any]) -> str:
    """Return the board page as a self-contained, read-only HTML document."""
    page = _PAGE.read_text(encoding="utf-8")
    if MARKER not in page:
        raise ValueError("board page has no snapshot marker")
    payload = dict(board)
    payload["clock"] = "fixed"
    # "</" must not appear inside a script element, and U+2028/9 are not valid in JS source.
    data = (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    return page.replace(MARKER, f"<script>window.BOARD_SNAPSHOT = {data};</script>")
