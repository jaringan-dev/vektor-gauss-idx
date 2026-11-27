"""Reflow at 320 CSS px (WCAG 1.4.10) and text spacing (1.4.12), checked in a real headless Chrome.

28 Nov 2026 measurement of ten pages at 1280, 640 (= 200% zoom of a 1280 window), 390 and 320 px, with every fold opened and, separately, with the
user's own text spacing forced (line height 1.5, letter spacing .12em, word spacing .16em, paragraph spacing 2em). Two failures, both fixed here:
  * /health, "Last 2 EOD runs": its 440 px table sat in a fold that is not a `.panel` (which scrolls by itself), so at 320 px the whole page scrolled
    sideways by 151 px;
  * home, mover cards: the figure beside a ticker ("50,000 lot") was nowrap + overflow hidden + ellipsis and lost its last 3 px under text spacing.
Layout only exists in a layout engine, so these tests render the page with its CSS in an iframe of the wanted width (headless Chrome will not open a
window narrower than 500 px) and measure; they are skipped where no Chrome is installed.
"""
from __future__ import annotations

import html as htmllib
import json
import re
import shutil
import subprocess

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from ._assets import inline_assets
from .test_web_ios_ui import client, health  # noqa: F401
from .test_web_movers import page  # noqa: F401

CHROME = next((p for p in map(shutil.which, ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")) if p), None)
pytestmark = pytest.mark.skipif(CHROME is None, reason="needs a headless Chrome to measure the real layout")

SPACING = "*{line-height:1.5 !important;letter-spacing:.12em !important;word-spacing:.16em !important} p{margin-bottom:2em !important}"

RUN = """
(function () {
  var SPACING = %s, CUT = %s;
  document.getElementById("f").addEventListener("load", function () {
    setTimeout(function () {
      var f = document.getElementById("f"), d = f.contentDocument, w = f.contentWindow, root = d.documentElement;
      Array.prototype.forEach.call(d.querySelectorAll("details"), function (x) { x.open = true; });      // what a fold hides is content too
      if (SPACING) { var st = d.createElement("style"); st.textContent = SPACING; d.head.appendChild(st); }
      var out = { doc_overflow: root.scrollWidth - root.clientWidth, cut: {} };
      CUT.forEach(function (sel) {
        out.cut[sel] = Array.prototype.map.call(d.querySelectorAll(sel), function (e) {
          var cs = w.getComputedStyle(e), r = e.getBoundingClientRect();
          if (cs.display === "none" || r.width <= 0) return null;
          var hidden = cs.overflowX === "hidden" || cs.overflowX === "clip";
          return hidden && e.scrollWidth > e.clientWidth + 1 ? [e.clientWidth, e.scrollWidth] : [0, 0];     // [shown, needed] when text is cut, else [0, 0]
        }).filter(Boolean);
      });
      var pre = document.createElement("pre"); pre.id = "tt-out"; pre.textContent = JSON.stringify(out); document.body.appendChild(pre);
    }, 700);
  });
})();
"""


def _measure(page_html: str, width: int, tmp_path, *, spacing: bool = False, cut: tuple[str, ...] = ()) -> dict:
    wrap = (f'<!doctype html><meta charset="utf-8"><body style="margin:0"><iframe id="f" style="border:0;width:{width}px;height:2400px" '
            f'srcdoc="{htmllib.escape(inline_assets(page_html), quote=True)}"></iframe>'
            f"<script>{RUN % (json.dumps(SPACING if spacing else ''), json.dumps(list(cut)))}</script></body>")
    path = tmp_path / "wrap.html"
    path.write_text(wrap, encoding="utf-8")
    r = subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--dump-dom", "--virtual-time-budget=6000",
                        "--window-size=1300,1000", f"file://{path}"], capture_output=True, text=True, timeout=120, check=False)
    m = re.search(r'<pre id="tt-out">(.*?)</pre>', r.stdout, re.DOTALL)
    assert m, f"Chrome gave no measurement (exit {r.returncode}): {r.stderr[-300:]}"
    return json.loads(htmllib.unescape(m.group(1)))


@pytest.mark.parametrize("width", [320, 640])
def test_the_health_page_does_not_scroll_sideways_with_its_folds_open(health, tmp_path, width):  # noqa: F811
    got = _measure(health.get("/health").text, width, tmp_path)
    assert "Recent EOD run times" in health.get("/health").text                    # the fold with the 440 px table is in the page
    assert got["doc_overflow"] <= 1, got                                           # was 151 px at 320


def test_the_home_mover_card_figures_are_not_cut_off_under_the_users_text_spacing(page, tmp_path):  # noqa: F811
    got = _measure(page.get("/").text, 1280, tmp_path, spacing=True, cut=(".mv-card li .m",))["cut"][".mv-card li .m"]
    assert len(got) >= 5, got                                                      # the cards have their figures (else this proves nothing)
    assert all(needed == 0 for _shown, needed in got), got                         # was 60 shown of 63 needed
