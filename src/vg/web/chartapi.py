"""JSON series for the interactive charts (TradingView Lightweight Charts, `static/js/chart.js`). Stored rows only, no feed call.

`GET /api/chart/{kind}/{ticker}` (kind: candles, bpi, flow, patterns) answers `{"ok": true, "series": {...}, ...}` in the library's own
format; candles takes `?interval=1d|1w`. The page keeps the server-built SVG as the fallback (no JavaScript, library failed to load, this route failed), so this route follows
the contract of `/api/running-trade/tape`: it never answers 500; every failure is HTTP 200 with `{"ok": false, "error": ...}` and the page
simply keeps the picture it already has. Colours are not sent: the client reads them from the theme.

Prices are split/bonus-adjusted exactly like the SVG candles (`price_bars.* x price_adj.split_factor`). A day without an open price is sent as a
whitespace point (time only): the chart keeps the day on its axis and draws nothing, it never invents an open. Phase 0 served daily candles; phase 1 adds the
panes under them (BPI, net foreign flow, patterns flagged per day: same numbers as the SVGs) and weekly candles. Intraday intervals come with the
recorder change (plan of 18 Nov 2026).
"""

from __future__ import annotations

import logging
import math
from datetime import date
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from . import bpi_window
from .cache import TTLCache
from .charts import BPI_BAND
from .stock import TICKER_RE

log = logging.getLogger(__name__)
router = APIRouter()

INTERVALS = ("1d", "1w")
KINDS = ("candles", "bpi", "flow", "patterns")
_CACHE = TTLCache(ttl_seconds=300, serve_stale=True, max_entries=512)    # daily bars change once a day, after the EOD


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


def flow_payload(rows: list[tuple], ticker: str) -> dict:
    """Pure. rows = (session_date, net foreign flow in rupiah). One bar per day; the running total over what is on screen is added by the client."""
    by_day = {r[0]: _num(r[1]) for r in rows}
    pts = [{"time": d.isoformat(), "value": v} for d, v in sorted(by_day.items()) if v is not None]
    if len(pts) < 5:
        return {"ok": False, "error": "no_data", "kind": "flow", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "flow", "ticker": ticker, "interval": "1d", "asof": pts[-1]["time"], "series": {"flow": pts}}


def patterns_payload(rows: list[tuple], ticker: str) -> dict:
    """Pure. rows = (session_date, number of pattern flags that day): the grey strip under the SVG candles."""
    by_day = {r[0]: int(r[1]) for r in rows if r[1]}
    pts = [{"time": d.isoformat(), "value": n} for d, n in sorted(by_day.items())]
    if not pts:
        return {"ok": False, "error": "no_data", "kind": "patterns", "ticker": ticker, "interval": "1d", "series": {}}
    return {"ok": True, "kind": "patterns", "ticker": ticker, "interval": "1d", "asof": pts[-1]["time"], "series": {"patterns": pts}}


def load_daily(ticker: str) -> list[tuple]:
    """The whole daily history of one ticker (same filter and the same adjustment factor as stock.py's chart bars, without the 90-session cut)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT b.session_date, b.open, b.high, b.low, b.close, b.volume, COALESCE(a.split_factor, 1) "
            "FROM price_bars b LEFT JOIN price_adj a USING (session_date, ticker) "
            "WHERE b.ticker = %s AND b.close > 0 AND b.high > 0 AND b.low > 0 ORDER BY b.session_date", (ticker,))
        return cur.fetchall()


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


def load_patterns(ticker: str) -> list[tuple]:
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date, count(*) FROM signal_log WHERE ticker = %s GROUP BY session_date ORDER BY session_date", (ticker,))
        return cur.fetchall()


def build(kind: str, ticker: str, interval: str) -> dict:
    """One payload; the loaders are looked up at call time so tests can replace them."""
    if kind == "candles":
        return candles_payload(load_daily(ticker), ticker, interval)
    if kind == "bpi":
        return bpi_payload(*load_bpi(ticker), ticker)
    if kind == "flow":
        return flow_payload(load_flow(ticker), ticker)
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
        body = _CACHE.get_or_compute((kind, t, interval), lambda: build(kind, t, interval))[0]
    except Exception:  # any failure here only costs the page its interactive chart; the SVG stays
        log.exception("chart api: %s for %s failed", kind, t)
        return _fail("unavailable", kind, t, interval)
    return JSONResponse(body, headers={"Cache-Control": "private, max-age=60"})
