"""Interactive charts on the other pages (phase 3): /pattern/{tag}, /indices?code=..., /inventory. Each page's own view already holds the series, so it
embeds them as JSON next to the SVG it still draws as the fallback. DB stubbed."""

import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp  # noqa: E402
from vg.web import indices, inventory  # noqa: E402
from vg.web import pattern as patternmod  # noqa: E402

from .chart_a11y import assert_host_names_an_svg_description
from .test_web_indices import LATEST, _days, _raw as idx_raw  # noqa: E402
from .test_web_indices import client as idx_client  # noqa: E402, F401
from .test_web_stock import _fwd_row, _pattern_raw, _snapshot, client  # noqa: E402, F401

STATIC = Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static"



def _data(html: str) -> dict:
    """The JSON the page embeds for its chart (the script next to the container)."""
    m = re.search(r'<script type="application/json" class="lwc-data">(.*?)</script>', html, re.S)
    assert m, "no embedded chart data"
    return json.loads(m.group(1))


def _loads_library_then_chart_js_and_carries_the_notice(html: str) -> None:
    """The vendored library must come first (chart.js needs `LightweightCharts`), both with defer, and the licence notice must be on the page (18 Nov 2026:
    the first draft of these pages forgot the scripts, so the charts silently stayed SVG)."""
    assert html.index("js/lightweight-charts.standalone.production.js") < html.index("js/chart.js")
    assert len(re.findall(r'<script src="[^"]*(?:lightweight-charts|chart\.js)[^"]*" defer>', html)) == 2
    assert "TradingView Lightweight Charts" in html and "/static/vendor/lightweight-charts/NOTICE" in html


def _box(html: str, kind: str) -> str:
    return re.search(rf'<div class="lwc" data-lwc="{kind}"[^>]*>', html).group(0)


# ---- /pattern/{tag}: stocks flagged per session ---------------------------------------------------------------------------------

def test_pattern_view_carries_one_point_per_session_including_quiet_days():
    v = patternmod.build_view(_pattern_raw(), _fwd_row(), None, None)
    cal = _pattern_raw()["calendar"]
    assert [p["time"] for p in v["lwc"]["points"]] == [d.isoformat() for d in cal] and v["lwc"]["label"] == "Stocks flagged"
    assert v["lwc"]["points"][-1]["value"] == 77 and v["lwc"]["points"][0]["value"] == 0           # the SVG's own counts, zeros kept


def test_pattern_page_embeds_the_series_keeps_the_svg_and_needs_no_request(client, monkeypatch):  # noqa: F811
    import datetime as dt

    monkeypatch.setattr(patternmod, "load", lambda t: _pattern_raw())
    monkeypatch.setattr(webapp.engine, "latest_signal_date", lambda: date(2026, 11, 5))
    monkeypatch.setattr(webapp, "_cached_view_rows", lambda since, fresh=False: ([_fwd_row()], 0.0, True))
    monkeypatch.setattr(webapp.CONFIG, "forward_since", date(2026, 9, 4), raising=False)
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (_snapshot(), dt.datetime(2026, 11, 3, 9, 0)))
    t = client.get("/pattern/broker2-asing-akum").text
    box = _box(t, "bars")
    assert "data-src" not in box and 'role="img"' in box and " hidden" in box and "BROKER2-ASING-AKUM" in box
    assert "Number of" in assert_host_names_an_svg_description(t, box)                              # the hidden SVG's summary stays reachable
    _loads_library_then_chart_js_and_carries_the_notice(t)
    assert _data(t)["points"][-1] == {"time": _pattern_raw()["calendar"][-1].isoformat(), "value": 77}
    assert '<svg' in t.split('class="lwc-wrap"')[1].split('class="lwc"')[0] and "How often it fires" in t


# ---- /indices?code=...: closes; ranges and the summary line switch in the browser ----------------------------------------------------

def _hist_all():
    return [(d, 7000.0 + i) for i, d in enumerate(_days(400))]


def test_index_detail_gives_the_chart_every_close_but_the_svg_only_the_chosen_range():
    raw = {**idx_raw(), "hist_all": _hist_all()}
    p = indices.clean({"code": "COMPOSITE", "range": "3M"})
    d = indices.build_view(raw, p)["detail"]
    assert len(d["lwc"]["points"]) == 400 and d["lwc"]["range"] == "3M" and d["lwc"]["ranges"] == [["1M", 31], ["3M", 92], ["6M", 183], ["1Y", 366], ["3Y", 1096], ["All", 20000]]
    assert d["n"] == 60 and d["lwc"]["points"][0]["time"] == _days(400)[0].isoformat()            # the summary/SVG still describe the range asked for
    assert indices.build_view(idx_raw(), p)["detail"]["lwc"]["points"][0]["value"] == 8000.0       # without the full history: the range's own rows


def test_index_page_embeds_the_history_and_marks_what_the_browser_will_update(idx_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(indices, "load", lambda code, hist_days: {**idx_raw(), "hist_all": _hist_all()})
    webapp._INDICES_CACHE.clear()
    t = idx_client.get("/indices?code=COMPOSITE&range=3M").text
    box = _box(t, "index")
    assert "data-src" not in box and 'aria-label="Line chart of the COMPOSITE index' in box
    assert "Daily closes from" in assert_host_names_an_svg_description(t, box)
    _loads_library_then_chart_js_and_carries_the_notice(t)
    assert len(_data(t)["points"]) == 400 and [r[0] for r in _data(t)["ranges"]] == ["1M", "3M", "6M", "1Y", "3Y", "All"]       # the order survives the JSON writer
    for name in ("start", "end", "n", "span", "lo", "hi"):
        assert f'data-stat="{name}"' in t
    assert 'data-lwc-part="idx-ranges"' in t and "range=6M#detail" in t and ">Close</a>" in t          # the links stay: they are the no-JS way


# ---- /inventory --------------------------------------------------------------------------------------------------------------------------

def _inv_raw(n=24):
    days = [date(2026, 10, 13) + timedelta(days=i) for i in range(n)]
    rows = [(d, "AK", "F", 100 + i, 50, 1000, 500) for i, d in enumerate(days)] + [(d, "YP", "D", 10, 80, 100, 800) for d in days]
    bars = {d: (None if i == 3 else 5990.0 + i, 6010.0 + i, 5980.0 + i, 6000.0 + i) for i, d in enumerate(days)}   # day 4: no open price
    return {"days": days, "rows": rows, "closes": {d: 6000.0 + i for i, d in enumerate(days)}, "bars": bars, "n_all": n}


def test_inventory_view_hands_over_the_lines_the_svg_draws_with_their_colours_and_the_closes():
    v = inventory.build_view(_inv_raw(), "BBCA", "3M", "value", "all")
    lw = v["lwc"]
    assert lw["unit"] == "value" and len(lw["days"]) == 24 and lw["closes"][0] == 6000.0 and lw["closes"][-1] == 6023.0
    by = {ln["code"]: ln for ln in lw["lines"]}
    assert by["AK"]["kind"] == "buy" and by["AK"]["dash"] is False and by["YP"]["kind"] == "sell" and by["YP"]["dash"] is True
    assert len(by["AK"]["vals"]) == 24 and by["AK"]["color"] != by["YP"]["color"]
    assert [r["code"] for r in v["table"]] == [ln["code"] for ln in lw["lines"]]                    # the table beneath lists the same brokers, same order
    assert len(lw["ohlc"]) == 24 and lw["ohlc"][0] == {"open": 5990.0, "high": 6010.0, "low": 5980.0, "close": 6000.0}
    assert lw["ohlc"][3] is None                                                                    # no open: no candle, never one made up
    assert inventory.build_view({"days": [], "rows": [], "closes": {}, "n_all": 0}, "BBCA", "3M", "value", "all")["lwc"] is None


def test_inventory_page_embeds_the_series_and_keeps_the_svg_and_the_table(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inventory, "load", lambda t, r: _inv_raw())
    webapp._ANALYSIS_CACHE.clear()
    t = client.get("/inventory?ticker=BBCA&range=3M&unit=lot").text
    box = _box(t, "inventory")
    assert "data-src" not in box and "Line chart: running net position" in box
    assert "Running net position" in assert_host_names_an_svg_description(t, box)
    _loads_library_then_chart_js_and_carries_the_notice(t)
    d = _data(t)
    assert d["unit"] == "lot" and {ln["code"] for ln in d["lines"]} == {"AK", "YP"}
    assert "<svg" in t.split('class="lwc-wrap"')[1].split('class="lwc"')[0] and 'aria-label="Biggest net buyers and sellers of BBCA"' in t


# ---- the script -----------------------------------------------------------------------------------------------------------------------

def test_chart_js_reads_embedded_data_only_as_json_and_registers_the_three_page_kinds():
    js = (STATIC / "js" / "chart.js").read_text(encoding="utf-8")
    assert "JSON.parse(el.textContent)" in js and "script.lwc-data" in js
    assert "bars: mountBars, index: mountIndex, inventory: mountInventory" in js
    assert "innerHTML" not in js and "eval(" not in js and "document.write" not in js
    assert 'parts({ "idx-ranges": true })' in js and 'stat("span"' in js
    assert "dot.style.borderTopColor = ln.color" in js                                               # legend colours go through the CSSOM, not markup


# ---- /inventory in the browser: each broker's code and amount sit at the end of its own line (6 Dec 2026) ------------------------------

_NODE_HARNESS = r"""
const fs = require("fs");
const data = JSON.parse(process.argv[2]);
const clicks = JSON.parse(process.argv[3] || "[]");          // broker codes to click in the key, one after the other
const added = [];
const buttons = [];
function el(tag) {
  const e = { tagName: tag, style: {}, children: [], className: "", textContent: "", hidden: true, attrs: {}, listeners: {}, classes: new Set(),
              appendChild(c) { this.children.push(c); return c; }, removeChild(c) { this.children.splice(this.children.indexOf(c), 1); },
              get firstChild() { return this.children[0] || null; }, setAttribute(k, v) { this.attrs[k] = String(v); }, querySelectorAll() { return []; },
              addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); } };
  e.classList = { add: (c) => e.classes.add(c), toggle: (c, on) => (on ? e.classes.add(c) : e.classes.delete(c)) };
  if (tag === "button") buttons.push(e);
  return e;
}
const script = { textContent: JSON.stringify(data) };
const wrap = el("div");
wrap.querySelector = (sel) => (sel === "script.lwc-data" ? script : null);
wrap.insertBefore = () => {};
const host = el("div");
host.parentNode = wrap;
const tds = data.lines.map((ln) => { const td = el("td"); td.getAttribute = () => ln.code;
  td.children.push(el("span"), { nodeType: 3, textContent: ln.code }); Object.defineProperty(td, "lastChild", { get() { return this.children[this.children.length - 1]; } });
  return td; });
const table = { querySelectorAll: (sel) => (sel === "td[data-broker]" ? tds : []) };
const panel = { querySelector: (sel) => (sel === "table[data-inv-table]" ? table : null) };
host.closest = (sel) => (sel === ".panel" ? panel : wrap);
host.getAttribute = (a) => (a === "data-lwc" ? "inventory" : null);
const pane = { setStretchFactor() {} };
global.window = global;
global.fetch = () => {};
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
global.MutationObserver = function () { this.observe = () => {}; };
global.document = { readyState: "complete", documentElement: {}, createElement: el,
                    querySelectorAll: (sel) => (sel === "[data-lwc]" ? [host] : []) };
global.LightweightCharts = {
  LineSeries: "Line", CandlestickSeries: "Candlestick", LineStyle: { Solid: 0, Dashed: 2 }, CrosshairMode: { Normal: 0 },
  createChart: () => ({
    addSeries: (type, opts, paneIndex) => { const a = { type, opts, pane: paneIndex, visible: true }; added.push(a);
                                            return { setData(rows) { a.data = rows; }, applyOptions(o) { if ("visible" in o) a.visible = o.visible; } }; },
    panes: () => [pane, pane], subscribeCrosshairMove() {}, timeScale: () => ({ fitContent() {} }), remove() {} }),
};
eval(fs.readFileSync(process.argv[1], "utf8"));
setTimeout(() => {
  const visible = () => added.filter((a) => a.pane === 0).map((a) => a.visible);
  const states = [];
  const keys = () => buttons.filter((x) => x.className === "lwc-key");
  const rows = () => buttons.filter((x) => x.className === "inv-pick");
  for (const click of clicks) {
    const [where, code] = click.includes(":") ? click.split(":") : ["key", click];
    const b = where === "row" ? rows().find((x) => x.textContent === code) : keys().find((x) => x.children.some((c) => c.textContent.trim() === code));
    b.listeners.click.forEach((fn) => fn());
    states.push({ visible: visible(), pressed: keys().map((x) => x.attrs["aria-pressed"]), off: keys().map((x) => x.classes.has("off")),
                  rows: rows().map((x) => x.attrs["aria-pressed"]) });
  }
  process.stdout.write(JSON.stringify({ states, series: added.map((a) => ({ pane: a.pane, type: a.type, data: a.pane === 1 ? a.data : null, title: a.opts.title, last: a.opts.lastValueVisible,
    value: a.opts.priceFormat && a.opts.priceFormat.formatter ? a.opts.priceFormat.formatter(-1500) : null })) }));
}, 0);
"""


@pytest.mark.parametrize("unit, amount", [("value", "-1.5K"), ("lot", "-1,500")])
def test_inventory_chart_labels_each_broker_line_with_its_code_and_amount(unit, amount):
    """The live chart only named the brokers in the key above it, so a line had to be matched by colour. Each broker series now carries its code
    as the title and shows its last value on the price axis, in the unit chosen; the closing price underneath stays unlabelled. Runs chart.js
    in node against a recording stub of the library."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    lw = inventory.build_view(_inv_raw(), "BBCA", "3M", unit, "all")["lwc"]
    out = subprocess.run([node, "-e", _NODE_HARNESS, str(STATIC / "js" / "chart.js"), json.dumps(lw)],
                         capture_output=True, text=True, timeout=30, check=True).stdout
    series = json.loads(out)["series"]
    brokers = [s for s in series if s["pane"] == 0]
    assert [ln["code"] for ln in lw["lines"]] == ["AK", "YP"] and all(ln["steady"] for ln in lw["lines"])   # both kept to their side every session
    assert [s["title"] for s in brokers] == ["AK \u25cf", "YP \u25cf"]
    assert all(s["last"] is True for s in brokers) and {s["value"] for s in brokers} == {amount}
    price = [s for s in series if s["pane"] == 1]
    assert len(price) == 1 and price[0]["last"] is False


def test_inventory_price_under_the_lines_is_daily_candles():
    """The price pane was a close line; it is now one candlestick series with each day's open/high/low/close, and a day without an open
    stays on the axis with no candle (6 Dec 2026)."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    lw = inventory.build_view(_inv_raw(), "BBCA", "3M", "value", "all")["lwc"]
    out = subprocess.run([node, "-e", _NODE_HARNESS, str(STATIC / "js" / "chart.js"), json.dumps(lw)],
                         capture_output=True, text=True, timeout=30, check=True).stdout
    price = [s for s in json.loads(out)["series"] if s["pane"] == 1]
    assert [s["type"] for s in price] == ["Candlestick"]
    data = price[0]["data"]
    assert len(data) == 24 and data[0] == {"time": lw["days"][0], "open": 5990.0, "high": 6010.0, "low": 5980.0, "close": 6000.0}
    assert data[3] == {"time": lw["days"][3]}


def test_inventory_falls_back_to_the_close_line_without_any_open_price():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    raw = _inv_raw()
    raw["bars"] = {d: (None, None, None, c) for d, c in raw["closes"].items()}
    lw = inventory.build_view(raw, "BBCA", "3M", "value", "all")["lwc"]
    assert not any(lw["ohlc"])
    out = subprocess.run([node, "-e", _NODE_HARNESS, str(STATIC / "js" / "chart.js"), json.dumps(lw)],
                         capture_output=True, text=True, timeout=30, check=True).stdout
    price = [s for s in json.loads(out)["series"] if s["pane"] == 1]
    assert [(s["type"], s["title"]) for s in price] == [("Line", "Close")]


# ---- "Steady": a broker that kept to one side over the period (6 Dec 2026, thresholds chosen by the owner) ---------------------------------

def test_steady_needs_both_the_side_share_and_the_presence():
    assert inventory.steady(7, 10, 10) and inventory.steady(14, 20, 30)          # 70% on its side, present on 100% / 67% of the sessions
    assert not inventory.steady(6, 10, 10)                                       # 60% on its side: it went back and forth
    assert not inventory.steady(5, 5, 10)                                        # always on its side, but traded on only half the sessions
    assert not inventory.steady(0, 0, 0)


def test_inventory_marks_only_the_broker_that_kept_to_its_side(client, monkeypatch):  # noqa: F811
    raw = _inv_raw()
    days = raw["days"]
    # XC ends a net buyer but sold on every third session (16 of 24 on its side = 67%): not steady; AK bought every session: steady
    raw["rows"] = [r for r in raw["rows"] if r[1] == "AK"] + [(d, "XC", "D", 10 if i % 3 else 300, 50 if i % 3 else 10, 0, 0) for i, d in enumerate(days)]
    v = inventory.build_view(raw, "BBCA", "3M", "value", "all")
    flags = {r["code"]: r["steady"] for r in v["table"]}
    assert flags == {"AK": True, "XC": False} and v["n_steady"] == 1
    assert {ln["code"]: ln["steady"] for ln in v["lwc"]["lines"]} == flags
    assert "AK \u25cf</text>" in v["chart"] and "XC \u25cf" not in v["chart"]        # the SVG fallback carries the same dot at the line's end
    monkeypatch.setattr(inventory, "load", lambda t, r: raw)
    webapp._ANALYSIS_CACHE.clear()
    t = client.get("/inventory?ticker=BBCA&range=3M").text
    rows = re.findall(r'<tr role="row">.*?</tr>', t.split('aria-label="Biggest net buyers and sellers of BBCA"')[1], re.S)
    steady_rows = [r for r in rows if ">Steady</span>" in r]
    assert len(steady_rows) == 1 and "AK" in steady_rows[0]
    flat = " ".join(t.split())
    assert "at least 70% of the sessions it traded BBCA" in flat and "at least 60% of the sessions on the chart" in flat and "not what the price does next" in flat


# ---- a click on a broker in the key shows only that broker's line (6 Dec 2026) -------------------------------------------------------------

def test_inventory_click_on_a_broker_shows_only_its_line_and_a_second_click_all():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    lw = inventory.build_view(_inv_raw(), "BBCA", "3M", "value", "all")["lwc"]
    assert [ln["code"] for ln in lw["lines"]] == ["AK", "YP"]
    out = subprocess.run([node, "-e", _NODE_HARNESS, str(STATIC / "js" / "chart.js"), json.dumps(lw), json.dumps(["YP", "AK", "AK"])],
                         capture_output=True, text=True, timeout=30, check=True).stdout
    yp, ak, back = json.loads(out)["states"]
    assert yp == {"visible": [False, True], "pressed": ["false", "true"], "off": [True, False], "rows": ["false", "true"]}       # YP alone
    assert ak == {"visible": [True, False], "pressed": ["true", "false"], "off": [False, True], "rows": ["true", "false"]}       # another broker: switch
    assert back == {"visible": [True, True], "pressed": ["false", "false"], "off": [False, False], "rows": ["false", "false"]}  # same again: every line


def test_inventory_click_on_a_broker_code_in_the_table_does_the_same():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    lw = inventory.build_view(_inv_raw(), "BBCA", "3M", "value", "all")["lwc"]
    out = subprocess.run([node, "-e", _NODE_HARNESS, str(STATIC / "js" / "chart.js"), json.dumps(lw), json.dumps(["row:AK", "YP", "row:YP"])],
                         capture_output=True, text=True, timeout=30, check=True).stdout
    ak, yp, back = json.loads(out)["states"]
    assert ak["visible"] == [True, False] and ak["rows"] == ["true", "false"] and ak["pressed"] == ["true", "false"]   # the table and the key agree
    assert yp["visible"] == [False, True] and yp["rows"] == ["false", "true"]                                         # the key, then ...
    assert back["visible"] == [True, True] and back["rows"] == ["false", "false"]                                      # ... the table undoes it


def test_inventory_table_names_each_broker_for_the_script(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inventory, "load", lambda t, r: _inv_raw())
    webapp._ANALYSIS_CACHE.clear()
    t = client.get("/inventory?ticker=BBCA&range=3M").text
    table = t.split("data-inv-table")[1].split("</table>")[0]
    assert re.findall(r'<td role="cell" class="key"[^>]*data-broker="([A-Z0-9]+)"', table) == ["AK", "YP"]
