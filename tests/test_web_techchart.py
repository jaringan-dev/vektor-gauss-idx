"""The "Technical × transactions" chart, coverage note and /technical page (14 Dec 2026)."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from vg import technical  # noqa: E402
from vg.web import chartapi, techchart, techflow  # noqa: E402
from vg.web import stock as stockmod  # noqa: E402
from vg.web.narrative import FORBIDDEN  # noqa: E402

from . import test_web_stock as _ws  # noqa: E402
from .test_web_stock import LATEST  # noqa: E402
from .test_web_stock_technical import _flow_raw, _panel, _ta_bars  # noqa: E402

client = _ws.client
STATIC = Path(__file__).resolve().parents[1] / "src" / "vg" / "web" / "static"
D11 = date(2026, 12, 11)


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _no_forbidden(text: str) -> None:
    low = text.lower()
    assert not [w for w in FORBIDDEN if re.search(rf"\b{re.escape(w)}\b", low)]


# ---- coverage --------------------------------------------------------------------------------------------------------------------------

def _cov(sessions=340, freq=(120, 118, 0), scoring=((D11, 0.1),), latest=D11, last_traded=D11):
    return techflow.coverage(sessions, freq, list(scoring), latest, last_traded, liquid_idr=5e9, lookback=20)


def test_full_data_has_no_notes():
    c = _cov()
    assert c == {"level": "Full data", "notes": [], "broker": True, "thin": False, "idle": False, "history_ok": True}


def test_a_stock_that_stopped_trading_is_named_so_not_thin():
    """ADHI on the VPS, 11 Dec 2026: zero-volume bars every day after 21 Aug; the first version called it thin trading (34%)."""
    c = _cov(freq=(120, 41, 79), last_traded=date(2026, 8, 21))
    assert c["level"] == "No recent trades" and c["idle"] and not c["thin"]
    assert "no trades since 2026-08-21 (79 price sessions without trades" in c["notes"][0]
    assert not any(n.startswith("Thin trading") for n in c["notes"])
    assert _cov(freq=(120, 110, 9))["level"] == "Full data" and _cov(freq=(120, 110, 10))["idle"]     # 10 sessions is the line


def test_short_history_names_the_readings_it_cannot_compute():
    c = _cov(sessions=40)
    assert c["level"] == "Partial data" and not c["history_ok"]
    assert "40 traded sessions" in c["notes"][0] and "SMA 50, SMA 200" in c["notes"][0] and not re.search(r"SMA 20\b", c["notes"][0])
    assert _cov(sessions=200)["history_ok"] and not _cov(sessions=199)["history_ok"]     # 200 is enough for SMA 200, 199 is not


def test_thin_trading_says_how_long_twenty_sessions_last():
    c = _cov(freq=(120, 30))                                  # 25% of sessions: 20 traded sessions span about 80 market sessions = 16 weeks
    assert c["level"] == "Thin trading" and c["thin"]
    assert "traded on 25% of the last 120 market sessions" in c["notes"][0] and "about 16 weeks rather than 4" in c["notes"][0]
    assert not _cov(freq=(120, 72))["thin"] and _cov(freq=(120, 71))["thin"]               # 60% is the line
    assert not _cov(freq=None)["thin"] and not _cov(freq=(0, 0))["thin"]                   # unknown frequency: no claim


def test_no_broker_table_on_the_latest_session_explains_the_empty_rows():
    for scoring in ([], [(D11, None)]):                                                      # none, or a scored row without a BPI
        c = _cov(scoring=scoring)
        assert not c["broker"] and c["level"] == "Partial data", scoring
        assert "more than Rp5B on at least one of the last 20 sessions; this stock has no broker table" in c["notes"][0]
    # LPPF on the VPS, 11 Dec 2026: the newest table is from 27 Nov. The first version counted it (within 14 days) and said "Full data".
    c = _cov(scoring=[(D11, None), (date(2026, 11, 27), 0.095)])
    assert not c["broker"] and "the newest broker table for this stock is from 2026-11-27" in c["notes"][0]
    assert _cov(scoring=[(D11, 0.1), (date(2026, 11, 27), 0.095)])["broker"]


def test_view_carries_the_coverage_with_the_shared_constants(monkeypatch):
    monkeypatch.setattr(techflow, "LIQUID_VALUE_IDR", 7e9)
    raw = _flow_raw()
    raw["ta_freq"] = (120, 40, 0)
    raw["scoring"] = []
    c = techflow.view(raw["ta_bars"], raw, None)["coverage"]
    assert c["thin"] and not c["broker"] and "Rp7B" in " ".join(c["notes"])


# ---- the chart series ------------------------------------------------------------------------------------------------------------------

def _daily(n=260, split_from=None):
    """chartapi.load_daily rows: (date, open, high, low, close, volume, split_factor); every 7th day has no trades."""
    out = []
    for i in range(n):
        d = D11 - timedelta(days=n - 1 - i)
        c = 1000 + 3 * i + (40 if i % 5 == 0 else 0)
        f = 2 if split_from is not None and i < split_from else 1
        vol = 0 if i % 7 == 3 else 1_000_000
        out.append((d, D(c / f), D(c / f + 10), D(c / f - 10), D(c / f), D(vol), D(f)))
    return out


def test_ta_series_end_on_the_same_values_as_the_panel_snapshot():
    rows = _daily(split_from=100)
    out = chartapi.ta_payload(rows, "BBCA")
    snap = technical.snapshot(techflow.ta_rows(rows))
    assert out["ok"] and out["sessions"] == snap["sessions"] and out["asof"] == snap["asof"].isoformat()
    s = out["series"]
    for key, sk in (("sma20", "sma20"), ("sma50", "sma50"), ("sma200", "sma200"), ("bb_up", "bb_upper"), ("bb_lo", "bb_lower"), ("rsi", "rsi14")):
        assert s[key][-1]["time"] == out["asof"] and s[key][-1]["value"] == pytest.approx(snap[sk], abs=0.01), key


def test_ta_series_skip_days_without_trades_and_start_when_the_history_allows():
    rows = _daily()
    out = chartapi.ta_payload(rows, "BBCA")
    quiet = {r[0].isoformat() for r in rows if r[5] == 0}
    traded = len(rows) - len(quiet)
    for k, n in (("sma20", 20), ("sma50", 50), ("sma200", 200), ("bb_up", 20), ("rsi", 15)):
        times = [p["time"] for p in out["series"][k]]
        assert not quiet & set(times), k
        assert len(times) == traded - n + 1, k


def test_ta_without_enough_traded_sessions_is_no_data():
    assert chartapi.ta_payload(_daily(n=22), "BBCA")["error"] == "no_data"    # 22 days, 3 without trades: 19 traded
    assert "ta" in chartapi.KINDS


def test_api_route_serves_the_ta_kind(client, monkeypatch):
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_daily", lambda t: _daily())
    r = client.get("/api/chart/ta/BBCA")
    assert r.status_code == 200 and r.json()["ok"] and set(r.json()["series"]) == set(chartapi.TA_LINES)
    chartapi._CACHE.clear()


# ---- /stock panel ----------------------------------------------------------------------------------------------------------------------

def test_stock_panel_has_the_chart_the_coverage_line_and_the_page_link(client, monkeypatch):
    raw = _flow_raw()
    raw["ta_freq"] = (120, 119, 0)
    monkeypatch.setattr(stockmod, "load", lambda t: raw)
    p = _panel(client.get("/stock/BBCA").text)
    assert 'data-lwc="candles"' in p and 'data-src-ta="/api/chart/ta/BBCA"' in p
    assert 'data-coverage="Full data"' in p and "Data coverage: Full data." in _text(p)
    assert 'href="/technical?ticker=BBCA"' in p


def test_stock_panel_says_why_rows_are_empty_for_a_thin_stock_without_broker_tables(client, monkeypatch):
    raw = _flow_raw()
    raw["ta_freq"], raw["scoring"], raw["ta_bars"] = (120, 50, 0), [], _ta_bars(n=120)
    monkeypatch.setattr(stockmod, "load", lambda t: raw)
    t = _text(_panel(client.get("/stock/BBCA").text))
    for needle in ("Data coverage: Thin trading.", "SMA 200 cannot be computed yet", "traded on 42% of the last 120 market sessions",
                   "this stock has no broker table"):
        assert needle in t, needle
    _no_forbidden(t)


# ---- /technical ------------------------------------------------------------------------------------------------------------------------

_MARKET = {"asof": D11, "stocks": 981, "traded_today": 834, "full": 872, "partial": 32, "short": 3, "tiny": 5, "never": 69, "idle": 124, "thin": 41, "broker": 344,
           "liquid_idr": 5e9, "lookback": 20}


@pytest.fixture
def tech(client, monkeypatch):
    from vg.web import app as webapp

    webapp._ANALYSIS_CACHE.clear()
    webapp._STOCK_CACHE.clear()
    monkeypatch.setattr(techchart, "load_market", lambda: _MARKET)
    yield client
    webapp._ANALYSIS_CACHE.clear()
    webapp._STOCK_CACHE.clear()


def test_technical_page_shows_chart_readings_per_session_and_market_coverage(tech, monkeypatch):
    seen = []
    monkeypatch.setattr(stockmod, "load", lambda t: seen.append(t) or _flow_raw())
    r = tech.get("/technical?ticker=bbca")
    assert r.status_code == 200 and seen == ["BBCA"]
    t = _text(r.text)
    assert 'data-src-ta="/api/chart/ta/BBCA"' in r.text and 'data-src-bpi="/api/chart/bpi/BBCA"' in r.text
    for needle in ("Not tested", "Data coverage: Full data.", "Price (technical)", "Transactions (latest session)", "The last 20 traded sessions",
                   "Are all stocks covered?", "Of 981 stocks", "834 traded on 2026-12-11", "200+ traded sessions: every reading 872",
                   "No trades at all in the stored period 69", "No trades in the last 10 sessions (suspended or untraded) 124",
                   "Thin trading: still trading, but on fewer than 60% of its last 120 sessions 41",
                   "Broker table on the latest session (BPI, foreign-based and retail brokers) 344", "more than Rp5B on at least one of the last 20 sessions"):
        assert needle in t, needle
    rows = re.findall(r"<tr><td class=\"key\" style=\"text-align:left\">(\d{4}-\d\d-\d\d)</td>", r.text)
    assert len(rows) == 20 and rows[0] == LATEST.isoformat() and rows == sorted(rows, reverse=True)
    assert 'href="/research#combined"' in r.text
    _no_forbidden(t)


def test_per_session_rows_match_the_indicator_functions():
    raw = _flow_raw()
    rows = techchart.per_session(raw)
    bars = technical.traded(techflow.ta_rows(raw["ta_bars"]))
    cl = [b[4] for b in bars]
    assert rows[0]["sma20"] == f"{technical.sma(cl, 20)[-1]:,.0f}" and rows[0]["rsi"] == f"{technical.rsi(cl)[-1]:.0f}"
    assert rows[1]["close"] == f"{cl[-2]:,.0f}"


def test_technical_page_for_a_ticker_without_prices_and_for_public_visitors(tech, monkeypatch):
    from vg.web import app as webapp

    monkeypatch.setattr(stockmod, "load", lambda t: None)
    r = tech.get("/technical?ticker=ZZZZ")
    assert r.status_code == 200 and "No stored prices for ZZZZ" in r.text and "Are all stocks covered?" in r.text
    webapp._STOCK_CACHE.clear()
    webapp._ANALYSIS_CACHE.clear()
    monkeypatch.setattr(stockmod, "load", lambda t: _flow_raw())
    monkeypatch.setattr(webapp.CONFIG, "web_public", True)
    r = tech.get("/technical?ticker=BBCA")
    assert r.status_code == 200 and "Data coverage" in r.text and 'href="/research#combined"' not in r.text


def test_bad_ticker_falls_back_to_the_default(tech, monkeypatch):
    seen = []
    monkeypatch.setattr(stockmod, "load", lambda t: seen.append(t) or _flow_raw())
    assert tech.get("/technical?ticker=<script>").status_code == 200 and seen == [techchart.DEFAULT_TICKER]


def test_menu_lists_the_page_under_stocks(tech, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _flow_raw())
    r = tech.get("/technical")
    assert 'href="/technical"' in r.text and 'aria-current="page"' in r.text[r.text.index('href="/technical"') - 200:r.text.index('href="/technical"') + 200]


# ---- chart.js: the ta pane, and a second price chart leaves the page's SVGs alone -------------------------------------------------------

_NODE = r"""
const fs = require("fs");
const payloads = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));        // a file: the payloads are too long for an argument
const added = [], toggled = [], made = [];
function el(tag) {
  const e = { tagName: tag, style: {}, children: [], className: "", textContent: "", hidden: true, attrs: {}, listeners: {},
              appendChild(c) { this.children.push(c); return c; }, removeChild(c) { this.children.splice(this.children.indexOf(c), 1); },
              get firstChild() { return this.children[0] || null; }, setAttribute(k, v) { this.attrs[k] = String(v); }, querySelectorAll() { return []; },
              addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }, closest() { return null; } };
  e.classList = { add() {}, toggle() {} };
  made.push(e);
  return e;
}
function host(name, extra) {
  const h = el("div"), wrap = el("div");
  wrap.insertBefore = () => {}; wrap.querySelector = () => null; wrap.on = false;
  wrap.classList = { add(c) { if (c === "lwc-on") wrap.on = true; }, toggle() {} };
  h.parentNode = wrap; h.name = name;
  h.closest = (sel) => (sel === "[data-lwc-wrap]" ? wrap : null);
  h.hasAttribute = () => false;
  h.getAttribute = (a) => (a === "data-lwc" ? "candles" : a === "data-src" ? "/api/chart/candles/" + name : (a.startsWith("data-src-") && extra[a.slice(9)]) || null);
  return h;
}
const hosts = [host("TOP", { bpi: "/bpi" }), host("TECH", { ta: "/ta", bpi: "/bpi", smc: "/smc" })];
const prims = [];
const part = { classList: { toggle: (c, on) => toggled.push(on) }, closest: () => null };
global.window = global;
global.matchMedia = () => ({ matches: false });
global.requestAnimationFrame = () => {};
global.fetch = (url) => Promise.resolve({ json: () => Promise.resolve(url.startsWith("/api/chart/candles/") ? payloads.candles : url === "/ta" ? payloads.ta : url === "/smc" ? payloads.smc : payloads.bpi) });
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
global.MutationObserver = function () { this.observe = () => {}; };
global.document = { readyState: "complete", documentElement: {}, createElement: el, querySelector: () => null, createTextNode: (t) => ({ nodeType: 3, textContent: t }),
                    querySelectorAll: (sel) => (sel === "[data-lwc]" ? hosts : sel.startsWith("[data-lwc-part") ? [part] : []) };
let chartN = 0;
global.LightweightCharts = {
  LineSeries: "Line", CandlestickSeries: "Candlestick", HistogramSeries: "Histogram", LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 }, CrosshairMode: { Normal: 0 },
  PriceScaleMode: { Normal: 0 },
  createChart: () => { const id = chartN++; const ts = { fitContent() {}, setVisibleRange() {}, getVisibleRange: () => null, subscribeVisibleTimeRangeChange() {} };
    return {
    addSeries: (type, opts, pane) => { const a = { chart: id, type, opts, pane: pane || 0, lines: [] }; added.push(a);
      return { setData(rows) { a.data = rows; }, applyOptions() {}, createPriceLine(o) { a.lines.push(o.price); }, attachPrimitive(pr) { prims.push({ chart: id, pr }); },
               priceScale: () => ({ applyOptions(o) { a.scale = Object.assign(a.scale || {}, o); } }) }; },
    panes: () => [0, 1, 2, 3, 4].map(() => ({ setStretchFactor() {} })), subscribeCrosshairMove() {}, timeScale: () => ts, priceScale: () => ({ applyOptions() {} }),
    applyOptions() {}, remove() {} }; },
};
const errors = [];
const src = fs.readFileSync(process.argv[1], "utf8");
const hook = ".catch(function () { host.hidden = true; })";
if (!src.includes(hook)) throw new Error("mount() changed: update the harness hook");
eval(src.replace(hook, ".catch(function (e) { errors.push(String(e && e.stack)); host.hidden = true; })"));   // a draw failure must fail the test, not hide the chart
function drawLast() {                        // paint the newest SMC primitive on a recording canvas: time -> its index, price -> itself
  if (!prims.length) return null;
  const pr = prims[prims.length - 1].pr, ops = { fillRect: 0, strokeRect: 0, stroke: 0, text: [] };
  const times = payloads.candles.series.candles.map((c) => c.time);
  pr.attached({ chart: { timeScale: () => ({ timeToCoordinate: (t) => (times.indexOf(t) < 0 ? null : times.indexOf(t)) }) }, series: { priceToCoordinate: (v) => v } });
  const ctx = { save() {}, restore() {}, setLineDash() {}, beginPath() {}, moveTo() {}, lineTo() {}, fillRect() { ops.fillRect++; }, strokeRect() { ops.strokeRect++; },
                stroke() { ops.stroke++; }, fillText(t) { ops.text.push(t); } };
  pr.paneViews()[0].renderer().draw({ useBitmapCoordinateSpace: (fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1 }) });
  return ops;
}
function clickSmc() {
  const b = made.filter((e) => e.tagName === "button" && e.attrs["data-k"] === "SMC").pop();
  if (!b) return null;
  const before = prims.length;
  b.listeners.click.forEach((fn) => fn());
  return { added: prims.length - before, pressed: b.attrs["aria-pressed"] };
}
setTimeout(() => process.stdout.write(JSON.stringify({ prims: prims.map((x) => x.chart), draw: drawLast(), off: clickSmc(), added: added.map((a) => ({ chart: a.chart, type: a.type, pane: a.pane, n: a.data ? a.data.length : 0, lines: a.lines, title: a.opts.title || null, scale: a.scale || null,
  range: a.opts.autoscaleInfoProvider ? a.opts.autoscaleInfoProvider() : null })), toggled,
  mounted: hosts.map((h) => h.parentNode.on), errors,
  keys: made.filter((e) => e.className === "lwc-phasekey").map((k) => k.children.map((c) => c.children.length ? c.children.map((x) => x.textContent).join("") : c.textContent)) })), 50);
"""


def _run_node(rows) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    candles = chartapi.candles_payload(rows, "BBCA")
    bpi = {"ok": True, "kind": "bpi", "band": 10, "series": {"bpi": [{"time": r[0].isoformat(), "value": 5.0, "side": "flat"} for r in rows[-30:]]}}
    payloads = {"candles": candles, "ta": chartapi.ta_payload(rows, "BBCA"), "bpi": bpi, "smc": chartapi.smc_payload(rows, "BBCA")}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(payloads, f, default=str)
    try:
        out = subprocess.run([node, "-e", _NODE, str(STATIC / "js" / "chart.js"), f.name], capture_output=True, text=True, timeout=30)
    finally:
        os.unlink(f.name)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout) | {"payloads": payloads}


def test_chart_key_names_only_the_lines_that_are_drawn():
    """Seen in Chrome 14 Dec 2026: a stock with 100 traded sessions had "SMA 200" in the key but no such line."""
    full = _run_node(_daily())["keys"][-1]
    assert "SMA 200" in full and "SMA 20" in full and "Bollinger 20/2 (dotted)" in full
    short = _run_node(_daily(n=120))["keys"][-1]
    assert "SMA 200" not in short and "SMA 50" in short and "Bollinger 20/2 (dotted)" in short


def test_chart_js_draws_the_ta_lines_and_rsi_pane_and_only_the_first_chart_touches_the_svgs():
    res = _run_node(_daily())
    payloads = res["payloads"]
    assert res["errors"] == [] and res["mounted"] == [True, True]
    charts = {}
    for a in res["added"]:
        charts.setdefault(a["chart"], []).append(a)
    tech = [s for s in charts.values() if any(x["title"] == "RSI 14" for x in s)]
    top = [s for s in charts.values() if not any(x["title"] == "RSI 14" for x in s)]
    assert tech and top                                                              # the top chart has no ta source: no RSI pane
    s = tech[-1]
    ta = payloads["ta"]["series"]
    rsi = next(a for a in s if a["title"] == "RSI 14")
    assert rsi["pane"] == 1 and sorted(rsi["lines"]) == [30, 70] and rsi["n"] == len(ta["rsi"])
    # 0-100 with almost no room around it: the library's default 20% top margin labelled the axis 120 (live /technical, 14 Dec 2026)
    assert rsi["range"]["priceRange"] == {"minValue": 0, "maxValue": 100}
    assert rsi["scale"] and rsi["scale"]["scaleMargins"]["top"] <= 0.05 and rsi["scale"]["scaleMargins"]["bottom"] <= 0.05
    over = [a["n"] for a in s if a["type"] == "Line" and a["pane"] == 0]
    assert sorted(over) == sorted(len(ta[k]) for k in ("sma20", "sma50", "sma200", "bb_up", "bb_lo"))
    assert next(a for a in s if a["title"] == "BPI")["pane"] == 2                   # the BPI pane moves under the RSI pane
    # parts() shows/hides the page's SVGs and notes for 5 names; the first price chart draws twice (before and after its legend) = 10 calls.
    # The technical chart under it must not call it: with bpi on and retail/txchart/phase off it would undo what the top chart decided.
    assert len(res["toggled"]) == 10


# ---- SMC-style drawings on /technical (vg.smc_view, 14 Dec 2026) ------------------------------------------------------------------------

def _wave(n=400):
    """A price that rises and falls (period ~157 sessions) on a rising line, so 50-session swings and breaks exist; open = previous close."""
    import math

    out, prev = [], 1000.0
    for i in range(n):
        d = D11 - timedelta(days=n - 1 - i)
        c = round(1000 + 2 * i + 200 * math.sin(i / 25), 2)               # rising waves: each peak clears the last, so there are breaks
        out.append((d, D(str(prev)), D(str(max(prev, c) + 5)), D(str(min(prev, c) - 5)), D(str(c)), D(1_000_000), D(1)))
        prev = c
    return out


def test_smc_payload_and_route(client, monkeypatch):
    out = chartapi.smc_payload(_wave(), "BBCA")
    assert out["ok"] and out["swing"] == 50 and out["zones"]["premium"][1] == out["zones"]["top"] and out["breaks"]
    assert chartapi.smc_payload(_daily(), "BBCA")["error"] == "no_data"           # a steady rise: no swing high inside the data
    chartapi._CACHE.clear()
    monkeypatch.setattr(chartapi, "load_daily", lambda t: _wave())
    r = client.get("/api/chart/smc/BBCA")
    assert r.status_code == 200 and r.json()["ok"] and r.json()["zones"] == out["zones"]
    chartapi._CACHE.clear()


def test_chart_js_draws_the_smc_primitive_only_where_the_page_asks_and_the_button_removes_it():
    res = _run_node(_wave())
    assert res["errors"] == [] and res["mounted"] == [True, True]
    tech_charts = {a["chart"] for a in res["added"] if a["title"] == "RSI 14"}
    assert res["prims"] and set(res["prims"]) <= tech_charts                     # the top chart (no data-src-smc) gets none
    d = res["draw"]
    smc = res["payloads"]["smc"]
    assert {"Premium", "Equilibrium", "Discount"} <= set(d["text"])
    assert d["text"].count("OB") == len(smc["blocks"]) and d["text"].count("FVG") == len(smc["gaps"])
    assert sum(t in ("BOS", "CHoCH") for t in d["text"]) == len(smc["breaks"]) and d["stroke"] == len(smc["breaks"])
    assert res["off"] == {"added": 0, "pressed": "false"}                       # the SMC button redraws without the primitive
    assert any(k[0].startswith("SMC-style drawings (swing 50 traded sessions, Not tested)") for k in res["keys"])


def test_technical_page_asks_for_the_smc_drawings_and_explains_them(tech, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _flow_raw())
    r = tech.get("/technical?ticker=BBCA")
    assert 'data-src-smc="/api/chart/smc/BBCA"' in r.text
    i = r.text.index('id="smc-note"')
    note = _text(r.text[i:r.text.index("</div>", i)])
    for needle in ("SMC-style drawings", "Not tested", "Premium / Equilibrium / Discount", "Order block (OB)", "BOS / CHoCH", "Fair value gap (FVG)",
                   "known only 50 sessions later", "showed no difference after costs", "they do not say what comes next"):
        assert needle in note, needle
    _no_forbidden(note)
    assert 'href="/research#combined"' in r.text[i:r.text.index("</div>", i)]


def test_stock_page_does_not_ask_for_the_smc_drawings(client, monkeypatch):
    monkeypatch.setattr(stockmod, "load", lambda t: _flow_raw())
    assert "data-src-smc" not in client.get("/stock/BBCA").text
