"""The "Technical × transactions" panel on /stock (web/techflow.py): the view built from synthetic rows, and the rendered page."""

import re
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import glossary, techflow  # noqa: E402
from vg.web import stock as stockmod  # noqa: E402
from vg.web.narrative import FORBIDDEN  # noqa: E402

from . import test_web_stock as _ws  # noqa: E402
from .test_web_stock import LATEST, _raw, _with_zones  # noqa: E402

client = _ws.client          # the stock page's own fixture (stubbed freshness, tracker and assets)


def _ta_bars(n=260, start=1000.0, step=2.0, volume=1_000_000, split=1):
    """n traded sessions ending on LATEST, close rising by `step` a session; high/low = close ± 10."""
    days = [LATEST - timedelta(days=i) for i in range(n)][::-1]
    out = []
    for i, d in enumerate(days):
        c = start + step * i
        out.append((d, D(c), D(c + 10), D(c - 10), D(c), D(volume), D(split)))
    return out


def _flow_raw(nff_d0=5e9, nff_w1=20e9, fb=(-3e9, -1e9), retail=(-2e9, -2e9), bpi=(0.12, 0.05, -0.02, 0.08, None)):
    raw = _with_zones(_raw())
    c0 = list(raw["comps"][0])
    c0[1], c0[2], c0[8], c0[9] = D(nff_d0), D(nff_w1), D(fb[0]), D(fb[1])
    raw["comps"] = [tuple(c0), *raw["comps"][1:]]
    raw["scoring"] = [(LATEST - timedelta(days=i), None if b is None else D(str(b)), None, None, None, None, None,
                       D(retail[0]) if i == 0 else None, D(retail[1]) if i == 0 else None, None, None, None)
                      for i, b in enumerate(bpi)]
    raw["ta_bars"] = _ta_bars()
    return raw


def test_split_adjustment_of_the_rows():
    rows = techflow.ta_rows([(LATEST, D(100), D(110), D(90), D(105), D(1000), D("0.5"))])
    assert rows == [(LATEST, 50.0, 55.0, 45.0, 52.5, 2000.0)]      # prices × factor, volume ÷ factor


def test_view_readings_and_side_by_side_lines():
    raw = _flow_raw()
    v = techflow.view(raw["ta_bars"], raw, 1400.0)
    assert v["asof"] == LATEST.isoformat() and not v["stale"] and v["sessions"] == 260
    assert v["trend"] == "above both"
    tech = {r["k"]: r for r in v["tech"]}
    assert tech["RSI 14"]["v"] == "100" and tech["RSI 14"]["note"] == "high range (70 or above)"     # every change a gain
    assert tech["MACD 12/26/9"]["v"] == "14"                                                           # straight line: 7 × step 2
    assert tech["Volume"]["v"] == "1.00×" and "ordinary" in tech["Volume"]["note"]
    flow = {r["k"]: r for r in v["flow"]}
    assert flow["Foreign flow (IDX), today"]["v"] == "+5.0B"
    assert flow["Foreign-based brokers' net, today"]["v"] == "-3.0B to -1.0B"
    assert flow["Foreign-based brokers' net, today"]["c"] == "neg"
    assert flow["BPI (top 3), today"]["v"] == "+12.0 pts" and "positive on 3 of the last 4" in flow["BPI (top 3), today"]["note"]
    assert flow["Retail brokers' net, today"]["v"] == "-2.0B"
    lines = " ".join(v["lines"])
    assert "above both its 50- and 200-session averages" in lines and "foreign investors (IDX) net bought 20.0B" in lines
    assert "the two foreign measures disagree" in lines                     # IDX +5.0B, foreign-based brokers certainly net sellers
    assert "retail brokers sold on balance today (-2.0B)" in lines
    assert "above the biggest buyers' 10-session average price (1,400)" in lines


def test_no_disagreement_line_when_the_measures_agree_or_the_sign_is_uncertain():
    for fb in ((1e9, 3e9), (-1e9, 2e9)):
        raw = _flow_raw(fb=fb)
        assert not any("disagree" in s for s in techflow.view(raw["ta_bars"], raw, None)["lines"])


def test_missing_data_gives_na_and_no_invented_lines():
    raw = _raw()                                              # no scoring, no zones, comps of another day
    raw["comps"] = [(LATEST - timedelta(days=1), *raw["comps"][0][1:])]
    v = techflow.view(_ta_bars(n=30), raw, None)
    tech = {r["k"]: r for r in v["tech"]}
    assert tech["SMA 200"]["v"] == "N/A" and "needs 200 traded sessions (30 available)" in tech["SMA 200"]["note"]
    assert v["trend"] is None
    assert all(r["v"] == "N/A" for r in v["flow"])
    assert v["lines"] == []
    assert techflow.view([], raw, None) is None


def test_stale_when_the_latest_session_has_no_trades():
    raw = _flow_raw()
    raw["latest"] = LATEST + timedelta(days=1)
    assert techflow.view(raw["ta_bars"], raw, None)["stale"] is True


def test_every_term_key_in_the_panel_is_in_the_glossary():
    raw = _flow_raw()
    v = techflow.view(raw["ta_bars"], raw, 1400.0)
    keys = {r["term"] for r in v["tech"] + v["flow"] if r["term"]}
    assert keys and keys <= set(glossary.TERMS)


def _panel(html: str) -> str:
    i = html.index('id="technical"')
    return html[i:html.index('id="risk"', i)]


def test_stock_page_renders_the_panel_labelled_not_tested(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _flow_raw())
    r = client.get("/stock/BBCA")
    assert r.status_code == 200
    p = _panel(r.text)
    text = " ".join(re.sub(r"<[^>]+>", " ", p).split())
    for needle in ("Technical × transactions", "Not tested", "description, not a forecast", "Price (technical)",
                   "Transactions (latest session)", "Side by side", "the two foreign measures disagree", "RSI 14", "high range"):
        assert needle in text, needle
    for key in ("sma", "rsi", "macd", "bollinger", "atr", "volume_ratio", "foreign_today", "certain_bounds", "bpi", "broker_cost"):
        assert f'data-term="{key}"' in p, key
    low = text.lower()
    assert not [w for w in FORBIDDEN if re.search(rf"\b{re.escape(w)}\b", low)]
    assert r.text.index('id="technical"') < r.text.index('id="risk"')       # first panel of "Price, risk & execution"
    assert 'href="/research#combined"' in p and "tested on past data with rules fixed in advance" in text   # where the tested combinations are
    assert "is used as a signal on this site" in text and "has been tested as a signal" not in text            # no clash with the link (13 Dec 2026)


def test_public_visitors_get_no_link_to_the_private_research_page(client, monkeypatch):
    from vg.web import app as webapp

    monkeypatch.setattr(stockmod, "load", lambda t: _flow_raw())
    monkeypatch.setattr(webapp.CONFIG, "web_public", True)
    r = client.get("/stock/BBCA")
    assert r.status_code == 200 and 'id="technical"' in r.text and 'href="/research#combined"' not in r.text


def test_stock_page_without_price_history_for_the_panel_still_renders(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()))   # no ta_bars: the panel is simply absent
    r = client.get("/stock/BBCA")
    assert r.status_code == 200 and 'id="technical"' not in r.text and 'id="risk"' in r.text


def test_menu_lists_the_panel_under_price_risk_and_execution():
    js = (Path(stockmod.__file__).parent / "static" / "js" / "stock.js").read_text(encoding="utf-8")
    group = re.search(r'\["Price, risk & execution", \[(.*?)\]\]', js).group(1)
    assert group.startswith('["technical", "Technical"]')


def test_band_position_outside_the_band_is_named_not_printed_as_a_negative_share():
    # GOTO 11 Dec 2026 on the live data: the close sat under the lower band and the page said "close at -10% of the band".
    assert techflow.band_position(-0.10) == "close below the lower band"
    assert techflow.band_position(1.3) == "close above the upper band"
    assert techflow.band_position(0.54).startswith("close at 54% of the band")


def test_small_rupiah_amounts_are_shown_in_millions():
    # DUTI 11 Dec 2026: IDX foreign flow -463,714 was printed as a bare "-463714".
    raw = _flow_raw(nff_d0=-463_714)
    flow = {r["k"]: r for r in techflow.view(raw["ta_bars"], raw, None)["flow"]}
    assert flow["Foreign flow (IDX), today"]["v"] == "-0.46M"


def test_macd_histogram_is_in_the_description_not_under_close_vs():
    raw = _flow_raw()
    macd = {r["k"]: r for r in techflow.view(raw["ta_bars"], raw, None)["tech"]}["MACD 12/26/9"]
    assert macd["d"] is None and "histogram" in macd["note"]


# stock.js in node against a minimal DOM: what happens when the page is opened at /stock/X#technical.
_TOC_HARNESS = r"""
const fs = require("fs");
const [src, hash, ready, touch, startTop] = process.argv.slice(1);
const listeners = {}, jumps = [];
let top = +startTop;                                          /* where the browser's own smooth scroll left the section */
function el(tag, id) {
  const e = { tagName: tag.toUpperCase(), id, children: [], dataset: {}, style: {}, attrs: {}, hidden: false, parentNode: null,
    appendChild(c) { c.parentNode = e; e.children.push(c); return c; },
    setAttribute(k, v) { e.attrs[k] = v; }, removeAttribute(k) { delete e.attrs[k]; },
    addEventListener() {}, contains() { return false; }, closest(s) { return s === "main" ? {} : null; },
    querySelectorAll(s) { return s === "a" ? e.children.map((li) => li.children[0]) : []; },
    getBoundingClientRect() {
      if (id === "toc") { const open = e.children.filter((c) => c.tagName === "UL" && !c.hidden)[0];   /* bar 40 px + 30 px per link shown */
        return { height: 40 + 30 * (open ? open.children.length : 0), top: 0, bottom: 0 }; }
      return { top: id === "technical" ? top : 900, height: 100 };
    },
    scrollIntoView(o) {
      const pad = parseFloat(document.documentElement.style.scrollPaddingTop);
      jumps.push({ id, pad, behavior: o && o.behavior, current: Object.keys(links()).filter((k) => links()[k].attrs["aria-current"]) });
      if (id === "technical") top = pad;
    },
  };
  if (tag === "a") Object.defineProperty(e, "hash", { get() { return e.href; } });
  return e;
}
const ids = ["price", "summary", "patterns", "broker-scoring", "technical", "risk", "execution", "last-sessions"];
const byId = { toc: el("nav", "toc") };
ids.forEach((i) => { byId[i] = el("div", i); });
function links() { const out = {}; byId.toc.children.filter((c) => c.tagName === "UL").forEach((ul) => ul.children.forEach((li) => { out[li.children[0].href.slice(1)] = li.children[0]; })); return out; }
global.document = { readyState: ready, body: {}, documentElement: { style: {} },
  getElementById: (i) => byId[i] || null, createElement: (t) => el(t), querySelector: () => null, querySelectorAll: () => [] };
global.window = global; global.location = { hash }; global.scrollY = 5000;
global.innerHeight = 800;
global.addEventListener = (k, f) => { (listeners[k] = listeners[k] || []).push(f); };
global.getComputedStyle = () => ({ getPropertyValue: () => "56", position: "static" });
eval(fs.readFileSync(src, "utf8"));
const current = Object.keys(links()).filter((k) => links()[k].attrs["aria-current"]);
if (touch === "yes") (listeners.keydown || []).forEach((f) => f());
const atLoad = jumps.length;
(listeners.load || []).forEach((f) => f());
setTimeout(() => process.stdout.write(JSON.stringify({ jumps, atLoad, current, finalTop: top,
  pad: parseFloat(document.documentElement.style.scrollPaddingTop) })), 1000);
"""


def _toc_run(hash_: str, ready: str = "loading", touch: str = "no", start_top: int = 121) -> dict:
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    js = Path(stockmod.__file__).parent / "static" / "js" / "stock.js"
    return json.loads(subprocess.run([node, "-e", _TOC_HARNESS, str(js), hash_, ready, touch, str(start_top)], capture_output=True, text=True,
                                     timeout=30, check=True).stdout)


def test_opening_the_page_at_a_section_lands_below_the_menu_of_that_category():
    # BBCA 13 Dec 2026: /stock/BBCA#technical left the panel's heading at 121 px under a 196 px menu: the browser's own smooth scroll used the
    # padding of before the menu existed and outlived any jump made while the page loaded
    r = _toc_run("#technical")
    assert r["current"] == ["technical"]                                    # the menu shows the section's category at once
    assert r["atLoad"] == 0 and len(r["jumps"]) == 1                        # nothing races the browser; one jump once scrolling has stopped
    assert r["jumps"][0]["behavior"] == "instant" and r["pad"] == 56 + 40 + 30 * 4 + 8   # the 'Price, risk & execution' menu (4 links)
    assert r["finalTop"] == r["pad"]
    assert len(_toc_run("#technical", ready="complete")["jumps"]) == 1


def test_no_jump_when_the_heading_is_already_in_place_or_the_reader_has_moved():
    assert _toc_run("#technical", start_top=56 + 40 + 30 * 4 + 8)["jumps"] == []
    assert _toc_run("#technical", touch="yes")["jumps"] == []


def test_no_jump_without_a_known_section_in_the_address():
    assert _toc_run("")["jumps"] == [] and _toc_run("#nothing-here")["jumps"] == []
