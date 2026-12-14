"""/technical: the "Technical × transactions" readings of one stock on a page of their own (14 Dec 2026, owner's request: a chart and a page).

The page reuses the stock page's rows (the same cache entry as /stock/{ticker}, stock.load) and its panel (stock.technical_view), so every number is
the one /stock shows. It adds the interactive chart (candles with the moving averages, Bollinger band and RSI, with foreign flow and BPI under them,
`chartapi` kind "ta"), the readings per session, and how many stocks have each kind of data: the formulas apply to every stock, but the data behind
them does not (short history, thin trading, no broker table). Descriptive only, labelled Not tested, like the panel.
"""

from __future__ import annotations

import re
from datetime import date

from .. import technical
from . import bpi_window, fmt, techflow

TABLE_SESSIONS = 20                  # traded sessions in the per-session table
DEFAULT_TICKER = "BBCA"
_CODE = re.compile(r"^[A-Z0-9]{4}$")


def clean_ticker(raw: str | None) -> str:
    t = (raw or "").strip().upper()
    return t if _CODE.match(t) else DEFAULT_TICKER


def _f(v) -> float | None:
    return None if v is None else float(v)


def per_session(raw: dict) -> list[dict]:
    """The newest TABLE_SESSIONS traded sessions, newest first: close, SMA 20/50, RSI 14, IDX foreign flow that day, BPI (top 3). Pure."""
    bars = technical.traded(techflow.ta_rows(raw.get("ta_bars")))
    if not bars:
        return []
    closes = [b[4] for b in bars]
    s20, s50, rsi = technical.sma(closes, 20), technical.sma(closes, 50), technical.rsi(closes)
    flow = {r[0]: _f(r[1]) for r in raw.get("chart_flow") or []}
    bpi = bpi_window.daily_bpi(raw.get("bpi_levels") or [], raw.get("bpi_values") or [])
    out = []
    for i in range(len(bars) - 1, max(-1, len(bars) - 1 - TABLE_SESSIONS), -1):
        d = bars[i][0]
        b = bpi.get(d)
        nf = flow.get(d)
        out.append({"d": d.isoformat() if hasattr(d, "isoformat") else str(d), "close": fmt.price(closes[i]),
                    "sma20": techflow.NA if s20[i] is None else fmt.price(s20[i]), "sma50": techflow.NA if s50[i] is None else fmt.price(s50[i]),
                    "rsi": techflow.NA if rsi[i] is None else f"{rsi[i]:.0f}",
                    "flow": techflow.NA if nf is None else techflow._idr(nf), "flow_c": fmt.signcls(nf),
                    "bpi": techflow.NA if b is None else f"{fmt.signed(b * 100, 1)} pts", "bpi_c": fmt.signcls(b)})
    return out


def build_view(raw: dict | None, ticker: str) -> dict | None:
    """None without a ticker or rows; else the panel (techflow.view via stock.technical_view) and the per-session table."""
    from .stock import CHART_SESSIONS, technical_view

    if not ticker or raw is None:
        return None
    tf = technical_view(raw)
    if tf is None:
        return {"ticker": ticker, "tf": None, "rows": []}
    return {"ticker": ticker, "tf": tf, "rows": per_session(raw), "flow_sessions": CHART_SESSIONS}


def load_market(latest: date | None = None) -> dict:
    """How many stocks have each kind of data on the newest price session (one read-only query). Counts, newest session date."""
    from ..config import CONFIG
    from ..db import connect
    from ..engine import LIQUID_VALUE_IDR

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM price_bars")
        d = latest or cur.fetchone()[0]
        cur.execute(
            """
            WITH r AS (
              SELECT ticker, session_date, volume, row_number() OVER (PARTITION BY ticker ORDER BY session_date DESC) AS k
              FROM price_bars WHERE session_date <= %(d)s AND session_date > %(d)s::date - 800),
            t AS (
              SELECT ticker, count(*) FILTER (WHERE volume > 0) AS traded,
                     count(*) FILTER (WHERE k <= %(w)s) AS win, count(*) FILTER (WHERE k <= %(w)s AND volume > 0) AS win_traded,
                     max(session_date) FILTER (WHERE volume > 0) AS last_traded
              FROM r GROUP BY ticker),
            m AS (SELECT min(session_date) AS cut FROM (SELECT DISTINCT session_date FROM price_bars WHERE session_date <= %(d)s
                                                        ORDER BY session_date DESC LIMIT %(idle)s) z),
            c AS (SELECT t.*, (last_traded IS NULL OR last_traded < m.cut) AS idle FROM t, m),
            brk AS (SELECT DISTINCT ticker FROM signal_components WHERE session_date = %(d)s AND bpi3 IS NOT NULL)
            SELECT count(*),
                   count(*) FILTER (WHERE last_traded = %(d)s),
                   count(*) FILTER (WHERE traded >= %(full)s),
                   count(*) FILTER (WHERE traded >= 50 AND traded < %(full)s),
                   count(*) FILTER (WHERE traded >= 20 AND traded < 50),
                   count(*) FILTER (WHERE traded > 0 AND traded < 20),
                   count(*) FILTER (WHERE traded = 0),
                   count(*) FILTER (WHERE idle),
                   count(*) FILTER (WHERE NOT idle AND win > 0 AND win_traded::float / win < %(thin)s),
                   count(*) FILTER (WHERE ticker IN (SELECT ticker FROM brk))
            FROM c
            """,
            {"d": d, "w": techflow.FREQ_WINDOW, "full": techflow.FULL_HISTORY, "thin": techflow.THIN_SHARE, "idle": techflow.IDLE_SESSIONS})
        n, traded_today, full, partial, short, tiny, never, idle, thin, broker = cur.fetchone()
    return {"asof": d, "stocks": n, "traded_today": traded_today, "full": full, "partial": partial, "short": short, "tiny": tiny,
            "never": never, "idle": idle, "thin": thin, "broker": broker, "liquid_idr": LIQUID_VALUE_IDR, "lookback": CONFIG.broker_liquid_lookback}


def market_view(m: dict | None) -> dict | None:
    """The coverage summary table, in words. Pure."""
    if not m or not m.get("stocks"):
        return None
    full = techflow.FULL_HISTORY
    rows = [
        {"k": f"{full}+ traded sessions: every reading", "n": m["full"]},
        {"k": f"50 to {full - 1}: no SMA {full}", "n": m["partial"]},
        {"k": "20 to 49: no SMA 50 or SMA 200", "n": m["short"]},
        {"k": "1 to 19: most readings unavailable", "n": m["tiny"]},
        {"k": "No trades at all in the stored period", "n": m.get("never", 0)},
        {"k": f"No trades in the last {techflow.IDLE_SESSIONS} sessions (suspended or untraded)", "n": m.get("idle", 0)},
        {"k": f"Thin trading: still trading, but on fewer than {techflow.THIN_SHARE * 100:.0f}% of its last {techflow.FREQ_WINDOW} sessions", "n": m["thin"]},
        {"k": "Broker table on the latest session (BPI, foreign-based and retail brokers)", "n": m["broker"]},
    ]
    return {"asof": m["asof"].isoformat() if hasattr(m["asof"], "isoformat") else str(m["asof"]), "stocks": m["stocks"],
            "traded_today": m["traded_today"], "rows": rows, "liquid": f"Rp{m['liquid_idr'] / 1e9:g}B", "lookback": m["lookback"]}
