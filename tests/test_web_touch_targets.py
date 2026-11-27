"""Touch-target size (WCAG 2.2 2.5.8, 24 x 24 CSS px) of the controls that were measured too small, checked in a real headless Chrome.

28 Nov 2026 measurement of seven pages (1280 and 500 px wide): the only targets that failed were the sort icons in table headers (`a.sortlink`, 6 x 12 px,
next to the column's term link) and the ticker links in the home page's small mover cards (`.mv-card li a`, 44 x 19 px). Heights and widths only exist
in a layout engine, so these tests render the page with its CSS and measure; they are skipped where no Chrome is installed.
"""
from __future__ import annotations

import html as htmllib
import json
import re
import shutil
import subprocess
from datetime import date

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from vg.web import app as webapp
from vg.web import freshness

from ._assets import inline_assets
from .test_web_listing import _row
from .test_web_movers import client, page  # noqa: F401

CHROME = next((p for p in map(shutil.which, ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")) if p), None)
pytestmark = pytest.mark.skipif(CHROME is None, reason="needs a headless Chrome to measure the real layout")

MEASURE = """
(function () {
  var SEL = %s;
  window.addEventListener("load", function () {
    setTimeout(function () {
      var out = {};
      SEL.forEach(function (s) {
        out[s] = Array.prototype.map.call(document.querySelectorAll(s), function (e) {
          var r = e.getBoundingClientRect(), cs = getComputedStyle(e);
          return (cs.display === "none" || cs.visibility === "hidden" || r.width <= 0 || r.height <= 0) ? null : [r.width, r.height];
        }).filter(Boolean);
      });
      var pre = document.createElement("pre"); pre.id = "tt-out"; pre.textContent = JSON.stringify(out); document.body.appendChild(pre);
    }, 400);
  });
})();
"""


def _measure(page_html: str, selectors: list[str], width: int, tmp_path) -> dict[str, list[list[float]]]:
    doc = inline_assets(page_html).replace("</body>", "<script>" + MEASURE % json.dumps(selectors) + "</script></body>")
    path = tmp_path / "page.html"
    path.write_text(doc, encoding="utf-8")
    r = subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--dump-dom", "--virtual-time-budget=4000",
                        f"--window-size={width},900", f"file://{path}"], capture_output=True, text=True, timeout=120, check=False)
    m = re.search(r'<pre id="tt-out">(.*?)</pre>', r.stdout, re.DOTALL)
    assert m, f"Chrome gave no measurement (exit {r.returncode}): {r.stderr[-300:]}"
    return json.loads(htmllib.unescape(m.group(1)))


def _screener_html(monkeypatch) -> str:
    eod = date(2026, 10, 30)
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=date(2026, 10, 31), eod_date=eod, price_counts={eod: 962}, broker_counts={eod: 190}, ksei_month_end=date(2026, 9, 30)))
    monkeypatch.setattr(webapp, "_screener_view", lambda: (eod, [_row(f"T{i:03d}", w1=1000 - i, value=10e9 if i % 2 else 1e9) for i in range(40)]))
    webapp._STRIP_CACHE.clear()
    return TestClient(webapp.app).get("/screener?liquid=1").text


@pytest.mark.parametrize("width", [1280, 500])
def test_the_sort_icons_in_a_table_header_are_24_px_boxes_on_desktop_and_phone(monkeypatch, tmp_path, width):
    got = _measure(_screener_html(monkeypatch), ["a.sortlink"], width, tmp_path)["a.sortlink"]
    assert len(got) >= 8, got                                                    # the header really has its sort icons (else this proves nothing)
    assert all(w >= 24 and h >= 24 for w, h in got), got                         # was 6.2 x 12 px on desktop


def test_the_ticker_links_in_the_home_mover_cards_are_24_px_tall(page, tmp_path):  # noqa: F811
    got = _measure(page.get("/").text, [".mv-card li a"], 1280, tmp_path)[".mv-card li a"]
    assert len(got) >= 5, got
    assert all(h >= 24 for _w, h in got), got                                    # was 19.2 px
