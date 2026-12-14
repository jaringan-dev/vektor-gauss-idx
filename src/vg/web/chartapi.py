"""JSON series for the interactive charts (TradingView Lightweight Charts, `static/js/chart.js`). Stored rows only, no feed call.

`GET /api/chart/{kind}/{ticker}` (kind: candles, bpi, flow, retail, txchart, patterns, phase, ta, smc) answers `{"ok": true, "series": {...}, ...}` in the library's own
format; candles takes `?interval=1d|1w|15m|1h`. The page keeps the server-built SVG as the fallback (no JavaScript, library failed to load, this route failed), so this route follows
the contract of `/api/running-trade/tape`: it never answers 500; every failure is HTTP 200 with `{"ok": false, "error": ...}` and the page
simply keeps the picture it already has. Colours are not sent: the client reads them from the theme.

Prices are split/bonus-adjusted exactly like the SVG candles (`price_bars.* x price_adj.split_factor`). A day without an open price is sent as a
whitespace point (time only): the chart keeps the day on its axis and draws nothing, it never invents an open. Phase 0 served daily candles; phase 1 adds the
panes under them (BPI, net foreign flow, patterns flagged per day: same numbers as the SVGs) and weekly candles. Intraday intervals come with the
recorder change (plan of 18 Nov 2026).

Intraday candles (15m, 1h) are built from `trade_flow_1m`, whose rows carry the minute's open/close from 18 Nov 2026 on (forward-only; earlier rows have NULLs and
are left out, never guessed). Prices are raw (no splits inside a session), volume is shares (lots x 100), and `time` is the exchange wall clock written as if it were
UTC, so the library's axis reads in exchange time. The daily payload says whether intraday exists (`intraday: {days, since}`), so the page only offers it when it can.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from . import bpi_window, phase
from .cache import TTLCache
from .charts import BPI_BAND
from .stock import CHART_SESSIONS, TICKER_RE, group_series

log = logging.getLogger(__name__)
router = APIRouter()

INTERVALS = ("1d", "1w", "15m", "1h")
INTRADAY = {"15m": 15, "1h": 60}          # bucket length in minutes
INTRADAY_SESSIONS = 20                    # how many of the newest sessions with open/close an intraday chart carries
MINUTE_FROM, MINUTE_TO = 9 * 60, 16 * 60  # regular session, minutes since 00:00 exchange time (the closing auction trades at 16:00)
SHARES_PER_LOT = 100
KINDS = ("candles", "bpi", "flow", "retail", "txchart", "patterns", "phase", "ta", "smc")
_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, max_entries=512, wait_on_new_version=True)    # daily bars change once a day, after the EOD
# The data-version token (app._data_version: newest run_log id), set by the app when it mounts this router. Without it the charts on
# /stock kept the bars from before the evening run on the first visit after it while the page around them was new (audit 6 Dec 2026).
data_version = None


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def candles_payload(rows: list[tuple], ticker: str, interval: str = "1d") -> dict:
    """Pure. rows = (session_date, open, high, low, close, volume, split_factor), any order. Returns the ok-payload, or the no_data error
    when no row has a usable price. Rows that repeat a date keep the last one; times are sorted and unique (the library requires both)."""
    by_day: dict[date, tuple] = {}
    for r in rows:
        by_day[r[0]] = r
    candles: list[dict] = []
    volume: list[dict] = []
    for d in sorted(by_day):
        _, o, h, low, c, v, f = by_day[d]
        f = _num(f) or 1.0
        h, low, c, o, vol = _num(h), _num(low), _num(c), _num(o), _num(v)
        if not h or not low or not c or h <= 0 or low <= 0 or c <= 0:
            continue
        t = d.isoformat()
        if o and o > 0:
            op = round(o * f, 4)
            cl = round(c * f, 4)
            candles.append({"time": t, "open": op, "high": round(h * f, 4), "low": round(low * f, 4), "close": cl})
            volume.append({"time": t, "value": vol or 0.0, "up": cl >= op})
        else:                                         # no open: keep the day on the axis, draw nothing (never invent an open)
            candles.append({"time": t})
            volume.append({"time": t, "value": vol or 0.0, "up": None})
    if interval == "1w":
        candles, volume = _weekly(candles, volume)
    if not any("open" in c for c in candles):
        return {"ok": False, "error": "no_data", "kind": "candles", "ticker": ticker, "interval": interval, "series": {}}
    return {"ok": True, "kind": "candles", "ticker": ticker, "interval": interval, "adjusted": True,
            "asof": candles[-1]["time"], "series": {"candles": candles, "volume": volume}}


def _weekly(candles: list[dict], volume: list[dict]) -> tuple[list[dict], list[dict]]:
    """Daily -> ISO-week bars, dated by the week's first trading day: open of that first day, close of the last, highest high, lowest low,
    summed volume. A week whose first day has no open is a whitespace point (never an open borrowed from a later day)."""
    weeks: dict[tuple, list[int]] = {}
    for i, c in enumerate(candles):
        y, w, _ = date.fromisoformat(c["time"]).isocalendar()
        weeks.setdefault((y, w), []).append(i)
    wc: list[dict] = []
    wv: list[dict] = []
    for idx in weeks.values():
        days = [candles[i] for i in idx]
        t = days[0]["time"]
        vol = sum(volume[i]["value"] for i in idx)
        full = [d for d in days if "open" in d]
        if "open" not in days[0] or not full:
            wc.append({"time": t})
            wv.append({"time": t, "value": vol, "up": None})
            continue
        op, cl = days[0]["open"], full[-1]["close"]
        wc.append({"time": t, "open": op, "high": max(d["high"] for d in full), "low": min(d["low"] for d in full), "close": cl})
        wv.append({"time": t, "value": vol, "up": cl >= op})
    return wc, wv


def intraday_payload(rows: list[tuple], ticker: str, interval: str) -> dict:
    """Pure. rows = (session_date, minute, px_open, px_high, px_low, px_close, buy_lot, sell_lot), minutes since 00:00 exchange time, one row per minute
    that has an open/close. Candle = the bucket's first minute's open, last minute's close, highest high, lowest low, volume in shares."""
    step = INTRADAY[interval]
    buckets: dict[tuple, list[tuple]] = {}
    for r in sorted(rows, key=lambda r: (r[0], r[1])):
        if MINUTE_FROM <= r[1] <= MINUTE_TO and _num(r[2]) and _num(r[5]):
            buckets.setdefault((r[0], r[1] // step * step), []).append(r)
    candles, volume = [], []
    for (d, start), rs in sorted(buckets.items()):
        t = int(datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp()) + start * 60          # exchange wall clock, written as UTC
        op, cl = float(rs[0][2]), float(rs[-1][5])
        hi = max(_num(r[3]) or 0.0 for r in rs)
        lo = min(x for x in (_num(r[4]) for r in rs) if x) if any(_num(r[4]) for r in rs) else min(op, cl)
        candles.append({"time": t, "open": op, "high": max(hi, op, cl), "low": min(lo, op, cl), "close": cl})
        volume.append({"time": t, "value": sum((_num(r[6]) or 0.0) + (_num(r[7]) or 0.0) for r in rs) * SHARES_PER_LOT, "up": cl >= op})
    if not candles:
        return {"ok": False, "error": "no_data", "kind": "candles", "ticker": ticker, "interval": interval, "series": {}}
    return {"ok": True, "kind": "candles", "ticker": ticker, "interval": interval, "adjusted": False, "asof": candles[-1]["time"],
            "series": {"candles": candles, "volume": volume}}


def bpi_payload(levels: list[tuple], values: list[tuple], ticker: str) -> dict:
    """Pure. BPI (top 3 brokers, points -100..+100) per day, the same numbers as the SVG bars under the candles (bpi_window.daily_bpi). `side` is
    "pos" above +BPI_BAND, "neg" below -BPI_BAND, "flat" between, so the client colours it from the theme. Days without a usable broker table are absent."""
    daily = bpi_window.daily_bpi(levels, values)
    pts = [{"time": d.isoformat(), "value": round(v * 100, 1)} for d, v in sorted(daily.items())]
    for p in pts:
        p["side"] = "pos" if p["value"] > BPI_BAND else "neg" if p["value"] < -BPI_BAND else "flat"
    if len(pts) < 5:
        return {"ok": False, "error": "no_data", "kind": "bpi", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "bpi", "ticker": ticker, "interval": "1d", "band": BPI_BAND, "asof": pts[-1]["time"], "series": {"bpi": pts}}


TA_LINES = ("sma20", "sma50", "sma200", "bb_up", "bb_lo", "rsi")


def ta_payload(rows: list[tuple], ticker: str) -> dict:
    """Pure. The chart lines of the "Technical × transactions" panel (techflow.py): SMA 20/50/200, Bollinger 20/2 upper and lower, RSI 14, per
    TRADED session, from the same split-adjusted rows as the candles (session_date, open, high, low, close, volume, split_factor). The readings count
    traded sessions only (technical.traded), as the panel does; a day before a measure has enough history is absent from that line."""
    from .. import technical
    from .techflow import ta_rows

    bars = technical.traded(ta_rows(sorted({r[0]: r for r in rows}.values(), key=lambda r: r[0])))
    if len(bars) < technical.BB_N:
        return {"ok": False, "error": "no_data", "kind": "ta", "ticker": ticker, "interval": "1d", "series": {}}
    days = [b[0].isoformat() for b in bars]
    closes = [b[4] for b in bars]
    _mid, up, lo, _w = technical.bollinger(closes)
    cols = {f"sma{n}": technical.sma(closes, n) for n in technical.MA_PERIODS} | {"bb_up": up, "bb_lo": lo, "rsi": technical.rsi(closes)}
    series = {k: [{"time": d, "value": round(v, 4 if k != "rsi" else 2)} for d, v in zip(days, vals, strict=True) if v is not None]
              for k, vals in cols.items()}
    return {"ok": True, "kind": "ta", "ticker": ticker, "interval": "1d", "adjusted": True, "asof": days[-1], "sessions": len(bars),
            "series": series}


def smc_payload(rows: list[tuple], ticker: str) -> dict:
    """Pure. The SMC-style drawings of /technical (vg.smc_view: zones, order blocks, BOS/CHoCH, fair value gaps) from the same split-adjusted
    daily rows as the candles and the "ta" lines, on traded sessions only. Descriptive, Not tested (see smc_view)."""
    from .. import smc_view, technical
    from .techflow import ta_rows

    bars = technical.traded(ta_rows(sorted({r[0]: r for r in rows}.values(), key=lambda r: r[0])))
    out = smc_view.build(bars)
    if out is None:
        return {"ok": False, "error": "no_data", "kind": "smc", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "smc", "ticker": ticker, "interval": "1d", "adjusted": True, "series": {}} | out


def flow_payload(rows: list[tuple], ticker: str) -> dict:
    """Pure. rows = (session_date, net foreign flow in rupiah). One bar per day; the running total over what is on screen is added by the client."""
    by_day = {r[0]: _num(r[1]) for r in rows}
    pts = [{"time": d.isoformat(), "value": v} for d, v in sorted(by_day.items()) if v is not None]
    if len(pts) < 5:
        return {"ok": False, "error": "no_data", "kind": "flow", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "flow", "ticker": ticker, "interval": "1d", "asof": pts[-1]["time"], "series": {"flow": pts}}


def retail_payload(raw: dict, ticker: str) -> dict:
    """Pure. The domestic retail brokers' net per day as a share of the day's traded value, in percent: the same certain range as the "net flow by
    group" SVG (stock.group_series). `value` is the part that is certain: `lo` when buying is certain, `hi` when selling is certain, 0 when the range
    crosses zero (`side` "unclear"); `lo` and `hi` are the whole range. Non-retail is the mirror image (the three groups cancel), so it is not sent."""
    g = group_series(raw)
    if not g:
        return {"ok": False, "error": "no_data", "kind": "retail", "ticker": ticker, "interval": "1d", "series": {}}
    pts = []
    for d, lo, hi in zip(g["days"], *g["retail"], strict=True):
        if lo is None or hi is None:
            continue
        lo, hi = round(lo * 100, 1), round(hi * 100, 1)
        side, value = ("pos", lo) if lo > 0 else ("neg", hi) if hi < 0 else ("unclear", 0.0)
        pts.append({"time": d.isoformat(), "value": value, "lo": lo, "hi": hi, "side": side})
    if len(pts) < 5:
        return {"ok": False, "error": "no_data", "kind": "retail", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "retail", "ticker": ticker, "interval": "1d", "asof": pts[-1]["time"], "series": {"retail": pts}}


def txchart_payload(raw: dict, ticker: str) -> dict:
    """Pure. The running net of the broker groups, sent DAILY (`txchart.pane_series`): the browser adds it up from the first day of the range on
    screen, so the lines start from zero at the left edge whichever range button is pressed. `null` is a day without a complete broker table (a gap).
    `sultan_pool` is the net per day of the biggest accumulators of the stored period; the browser ranks the Sultan houses inside the visible range."""
    from . import txchart

    p = txchart.pane_series(raw)
    if not p:
        return {"ok": False, "error": "no_data", "kind": "txchart", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "txchart", "ticker": ticker, "interval": "1d", "asof": p["rows"][-1]["time"], "series": {"txchart": p["rows"]},
            "sultan_pool": p["sultan_pool"], "zombie_defined": p["zombie_defined"]}


def patterns_payload(rows: list[tuple], ticker: str) -> dict:
    """Pure. rows = (session_date, number of pattern flags that day): the grey strip under the SVG candles."""
    by_day = {r[0]: int(r[1]) for r in rows if r[1]}
    pts = [{"time": d.isoformat(), "value": n} for d, n in sorted(by_day.items())]
    if not pts:
        return {"ok": False, "error": "no_data", "kind": "patterns", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "patterns", "ticker": ticker, "interval": "1d", "asof": pts[-1]["time"], "series": {"patterns": pts}}


def phase_payload(rows: list[tuple], ticker: str) -> dict:
    """Pure. rows = (session_date, quadrant) as stored by the engine (`signal_components.quadrant`). The bands behind the candles: one {"time", "phase"} per
    drawn day (a quadrant that held for `phase.MIN_RUN` sessions in a row), `runs` for the legend, `words` = the English name of each phase. Nothing is
    computed from prices here (see `phase.py`); no drawn run at all is no_data, so the page keeps its chart without bands."""
    days, runs = phase.smooth([(r[0], r[1]) for r in rows])
    if not days:
        return {"ok": False, "error": "no_data", "kind": "phase", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "phase", "ticker": ticker, "interval": "1d", "asof": days[-1]["time"], "min_run": phase.MIN_RUN,
            "words": phase.words(), "runs": runs, "series": {"phase": days}}


def load_daily(ticker: str) -> list[tuple]:
    """The whole daily history of one ticker (same filter and the same adjustment factor as stock.py's chart bars, without the 90-session cut)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT b.session_date, b.open, b.high, b.low, b.close, b.volume, COALESCE(a.split_factor, 1) "
            "FROM price_bars b LEFT JOIN price_adj a USING (session_date, ticker) "
            "WHERE b.ticker = %s AND b.close > 0 AND b.high > 0 AND b.low > 0 ORDER BY b.session_date", (ticker,))
        return cur.fetchall()


def load_intraday(ticker: str) -> list[tuple]:
    """The minute rows with an open/close for the newest INTRADAY_SESSIONS sessions that have any."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT session_date, minute, px_open, px_high, px_low, px_close, buy_lot, sell_lot FROM trade_flow_1m "
            "WHERE ticker = %s AND px_open IS NOT NULL AND minute BETWEEN %s AND %s AND session_date IN "
            "(SELECT DISTINCT session_date FROM trade_flow_1m WHERE ticker = %s AND px_open IS NOT NULL ORDER BY session_date DESC LIMIT %s) "
            "ORDER BY session_date, minute", (ticker, MINUTE_FROM, MINUTE_TO, ticker, INTRADAY_SESSIONS))
        return cur.fetchall()


def load_intraday_days(ticker: str) -> tuple[int, date | None]:
    """How many sessions have minute open/close for this ticker, and the first of them."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(DISTINCT session_date), min(session_date) FROM trade_flow_1m WHERE ticker = %s AND px_open IS NOT NULL", (ticker,))
        n, first = cur.fetchone()
        return int(n or 0), first


def load_bpi(ticker: str) -> tuple[list[tuple], list[tuple]]:
    """Broker ladders and traded values of one ticker, all days (what stock.py reads for the last 90 sessions)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date, side, broker_code, val FROM broker_levels WHERE ticker = %s", (ticker,))
        levels = cur.fetchall()
        cur.execute("SELECT session_date, value, nonreg_value FROM price_bars WHERE ticker = %s", (ticker,))
        return levels, cur.fetchall()


def load_flow(ticker: str) -> list[tuple]:
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date, nff_d0 FROM signal_components WHERE ticker = %s AND nff_d0 IS NOT NULL ORDER BY session_date", (ticker,))
        return cur.fetchall()


def load_phase(ticker: str) -> list[tuple]:
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date, quadrant FROM signal_components WHERE ticker = %s AND quadrant IS NOT NULL ORDER BY session_date", (ticker,))
        return cur.fetchall()


def load_retail(ticker: str) -> dict:
    """The rows `stock.group_series` reads, for the same newest CHART_SESSIONS sessions as the stock page (same queries as stock.load)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT sc.session_date, sc.nff_d0, sc.bkr_foreign_net_lo, sc.bkr_foreign_net_hi, pb.value "
            "FROM signal_components sc JOIN price_bars pb ON pb.session_date = sc.session_date AND pb.ticker = sc.ticker "
            "WHERE sc.ticker = %s ORDER BY sc.session_date DESC LIMIT %s", (ticker, CHART_SESSIONS))
        flow = cur.fetchall()[::-1]
        if not flow:
            return {"chart_flow": [], "chart_brokers": None}
        cur.execute("SELECT session_date, broker_code, buy_val, sell_val FROM broker_flows WHERE ticker = %s AND session_date >= %s", (ticker, flow[0][0]))
        flows = cur.fetchall()
        cur.execute("SELECT session_date, side, broker_code, val FROM broker_levels WHERE ticker = %s AND session_date >= %s", (ticker, flow[0][0]))
        return {"chart_flow": flow, "chart_brokers": {"flows": flows, "levels": cur.fetchall()}}


def load_txchart(ticker: str) -> dict:
    """Every stored broker day of one ticker (`txchart.load`, whole history, no coverage rule: a day that is not complete is a gap on the chart)."""
    from . import txchart

    return txchart.load(ticker, "ALL", gate=False)


def load_patterns(ticker: str) -> list[tuple]:
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date, count(*) FROM signal_log WHERE ticker = %s GROUP BY session_date ORDER BY session_date", (ticker,))
        return cur.fetchall()


def build(kind: str, ticker: str, interval: str) -> dict:
    """One payload; the loaders are looked up at call time so tests can replace them."""
    if kind == "candles" and interval in INTRADAY:
        return intraday_payload(load_intraday(ticker), ticker, interval)
    if kind == "candles":
        body = candles_payload(load_daily(ticker), ticker, interval)
        try:                                                              # a failure of this extra query must never cost the daily chart
            n, first = load_intraday_days(ticker)
            body["intraday"] = {"days": n, "since": first.isoformat() if first else None}
        except Exception:
            log.exception("chart api: intraday availability for %s failed", ticker)
            body["intraday"] = {"days": 0, "since": None}
        return body
    if kind == "bpi":
        return bpi_payload(*load_bpi(ticker), ticker)
    if kind == "flow":
        return flow_payload(load_flow(ticker), ticker)
    if kind == "retail":
        return retail_payload(load_retail(ticker), ticker)
    if kind == "txchart":
        return txchart_payload(load_txchart(ticker), ticker)
    if kind == "phase":
        return phase_payload(load_phase(ticker), ticker)
    if kind == "ta":
        return ta_payload(load_daily(ticker), ticker)
    if kind == "smc":
        return smc_payload(load_daily(ticker), ticker)
    return patterns_payload(load_patterns(ticker), ticker)


def _fail(error: str, kind: str, ticker: str, interval: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": error, "kind": kind[:10], "ticker": ticker, "interval": interval, "series": {}})


@router.get("/api/chart/{kind}/{ticker}")
def api_chart(kind: str, ticker: str, interval: str = "1d") -> JSONResponse:
    """Series for one chart kind of one stock. Never a 500 (see the module text). Only candles has more than the daily interval."""
    t = ticker.strip().upper()
    if kind not in KINDS or not TICKER_RE.match(t) or interval not in INTERVALS or (kind != "candles" and interval != "1d"):
        return _fail("bad_params", kind, t[:8], interval[:4])
    try:
        body = _CACHE.get_or_compute((kind, t, interval), lambda: build(kind, t, interval), version=data_version() if data_version else None)[0]
    except Exception:  # any failure here only costs the page its interactive chart; the SVG stays
        log.exception("chart api: %s for %s failed", kind, t)
        return _fail("unavailable", kind, t, interval)
    return JSONResponse(body, headers={"Cache-Control": "private, max-age=60"})
