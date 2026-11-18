"""JSON series for the interactive charts (TradingView Lightweight Charts, `static/js/chart.js`). Stored rows only, no feed call.

`GET /api/chart/candles/{ticker}?interval=1d` answers `{"ok": true, "series": {"candles": [...], "volume": [...]}, ...}` in the library's own
format. The page keeps the server-built SVG as the fallback (no JavaScript, library failed to load, this route failed), so this route follows
the contract of `/api/running-trade/tape`: it never answers 500; every failure is HTTP 200 with `{"ok": false, "error": ...}` and the page
simply keeps the picture it already has. Colours are not sent: the client reads them from the theme.

Prices are split/bonus-adjusted exactly like the SVG candles (`price_bars.* x price_adj.split_factor`). A day without an open price is sent as a
whitespace point (time only): the chart keeps the day on its axis and draws nothing, it never invents an open. Phase 0 serves daily bars; the
intervals in INTERVALS grow as the other timeframes are built (see the plan of 18 Nov 2026).
"""

from __future__ import annotations

import logging
import math
from datetime import date
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .cache import TTLCache
from .stock import TICKER_RE

log = logging.getLogger(__name__)
router = APIRouter()

INTERVALS = ("1d",)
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
    if not any("open" in c for c in candles):
        return {"ok": False, "error": "no_data", "kind": "candles", "ticker": ticker, "interval": interval, "series": {}}
    return {"ok": True, "kind": "candles", "ticker": ticker, "interval": interval, "adjusted": True,
            "asof": candles[-1]["time"], "series": {"candles": candles, "volume": volume}}


def load_daily(ticker: str) -> list[tuple]:
    """The whole daily history of one ticker (same filter and the same adjustment factor as stock.py's chart bars, without the 90-session cut)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT b.session_date, b.open, b.high, b.low, b.close, b.volume, COALESCE(a.split_factor, 1) "
            "FROM price_bars b LEFT JOIN price_adj a USING (session_date, ticker) "
            "WHERE b.ticker = %s AND b.close > 0 AND b.high > 0 AND b.low > 0 ORDER BY b.session_date", (ticker,))
        return cur.fetchall()


def _fail(error: str, ticker: str, interval: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": error, "kind": "candles", "ticker": ticker, "interval": interval, "series": {}})


@router.get("/api/chart/candles/{ticker}")
def api_chart_candles(ticker: str, interval: str = "1d") -> JSONResponse:
    """Daily candles + volume for one stock. Never a 500 (see the module text)."""
    t = ticker.strip().upper()
    if not TICKER_RE.match(t) or interval not in INTERVALS:
        return _fail("bad_params", t[:8], interval[:4])
    try:
        body = _CACHE.get_or_compute(("candles", t, interval), lambda: candles_payload(load_daily(t), t, interval))[0]
    except Exception:  # noqa: BLE001 - any failure here only costs the page its interactive chart; the SVG stays
        log.exception("chart api: candles for %s failed", t)
        return _fail("unavailable", t, interval)
    return JSONResponse(body, headers={"Cache-Control": "private, max-age=60"})
