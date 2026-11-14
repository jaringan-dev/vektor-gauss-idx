"""Test helper: put a page's linked /static stylesheets and scripts back inline.

Since 15 Nov 2026 the pages link `/static/css/*.css` and `/static/js/*.js` instead of carrying them inline. Several tests read the
CSS or JS a page ships (media queries, the fold script, ...); `inline_assets(html)` rebuilds the old single-document view so those
assertions keep checking the real rules.
"""
from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "src" / "vg" / "web" / "static"
_LINK = re.compile(r'<link rel="stylesheet" href="/static/(css/[^"?]+)(?:\?v=[0-9a-f]+)?">')
_SCRIPT = re.compile(r'<script src="/static/(js/[^"?]+)(?:\?v=[0-9a-f]+)?" defer></script>')


def inline_assets(html: str) -> str:
    html = _LINK.sub(lambda m: "<style>\n" + (STATIC / m.group(1)).read_text(encoding="utf-8") + "</style>", html)
    return _SCRIPT.sub(lambda m: "<script>\n" + (STATIC / m.group(1)).read_text(encoding="utf-8") + "</script>", html)
