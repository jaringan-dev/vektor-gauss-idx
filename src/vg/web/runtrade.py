"""Running trade per minute (`/running-trade`): what the recorder stored in `trade_flow_1m`, minute by minute.

The recorder (`vg record-trades`, src/vg/tradeflow.py) is the ONLY client of the feed's running-trade WebSocket: the feed allows one connection per
account, a second one takes over the first (close 4408) and the recording would have holes. So this page never connects to the feed. It reads
what the recorder already wrote (flushed every ~10 s) and shows three things for the newest recorded session, or any of the last few:

  * the market tape: value, buy/sell split and trade count for each of the last 30 minutes;
  * a board of stocks for a window (5 / 15 / 30 / 60 minutes or the whole session), sorted by traded value, net buy, net sell or trades;
  * one stock minute by minute (`ticker=`).

It DESCRIBES the tape. It says nothing about what happens next and carries no advice. "Buy" and "sell" are the side the feed attaches to each match
(`c`): the feed says that is the aggressive side (tick rule on the exchange order numbers), but that is documented, not yet verified here against
`done-details`, so the page says "labelled buy / sell". Minutes in which a stock did not trade have no row and count as zero. The feed drops the
connection about every ten minutes; the recorder asks again at once and wins most trades back from the snapshot, but a few seconds can be missing.

`load*` touch the database (SELECT only); everything else is pure and unit-tested.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from . import fmt

WIB = ZoneInfo("Asia/Jakarta")

WINDOWS = ((5, "Last 5 min"), (15, "Last 15 min"), (30, "Last 30 min"), (60, "Last 60 min"), (0, "Whole session"))
DEFAULT_WINDOW = 15
SORTS = (("value", "Traded value"), ("net_buy", "Net buy value"), ("net_sell", "Net sell value"), ("trades", "Number of trades"))
DEFAULT_SORT = "value"
REFRESH_CHOICES = (0, 15, 30, 60)
TOP_N = 20
TAPE_MINUTES = 30
STOCK_MINUTES = 60              # minutes shown for one stock
STORED_DAYS = 8                 # how many recorded sessions the day picker offers
LIVE_MAX_AGE_S = 90             # a session counts as live while its newest row is younger than this (the recorder flushes every ~10 s)
_CODE = re.compile(r"^[A-Z0-9]{4}$")


# ---- input cleaning -----------------------------------------------------------------------------------------------------------------

def clean_window(raw) -> int:
    try:
        w = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_WINDOW
    return w if w in dict(WINDOWS) else DEFAULT_WINDOW


def clean_sort(raw) -> str:
    s = (raw or "").strip().lower()
    return s if s in dict(SORTS) else DEFAULT_SORT


def clean_ticker(raw) -> str | None:
    t = (raw or "").strip().upper()
    return t if _CODE.match(t) else None


def clean_refresh(raw) -> int:
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 0
    return n if n in REFRESH_CHOICES else 0


def clean_day(raw, days: list[date]) -> date | None:
    """A recorded session asked for by ISO date, or None (= the newest one). Only dates the recorder really stored are accepted."""
    try:
        d = date.fromisoformat((raw or "").strip())
    except ValueError:
        return None
    return d if d in days else None


def minute_label(m: int) -> str:
    """Minutes since 00:00 (exchange time) -> 'HH:MM'."""
    return f"{m // 60:02d}:{m % 60:02d}"


def _f(v) -> float:
    return 0.0 if v is None else float(v)


def idr_abs(x: float | None) -> str:
    """Unsigned rupiah magnitude: 204.7B, 635M, 12,500."""
    if x is None:
        return "n/a"
    a = abs(x)
    if a >= 1e12:
        return f"{a / 1e12:.1f}T"
    if a >= 1e9:
        return f"{a / 1e9:.1f}B"
    if a >= 1e6:
        return f"{a / 1e6:.0f}M"
    return f"{a:,.0f}"


# ---- database (SELECT only) ---------------------------------------------------------------------------------------------------------

def load_days() -> list[date]:
    """The newest recorded sessions, newest first."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date FROM trade_flow_1m GROUP BY session_date ORDER BY session_date DESC LIMIT %s", (STORED_DAYS,))
        return [r[0] for r in cur.fetchall()]


def load(day: date | None, window: int, ticker: str | None) -> dict:
    """Raw rows for one recorded session (`day` None = the newest): the tape, the stock board for the window, and one stock if asked."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        if day is None:
            cur.execute("SELECT max(session_date) FROM trade_flow_1m")
            day = cur.fetchone()[0]
        if day is None:
            return {"day": None}
        cur.execute("SELECT max(minute), max(updated_at) FROM trade_flow_1m WHERE session_date = %s", (day,))
        last_minute, updated = cur.fetchone()
        if last_minute is None:
            return {"day": None}
        lo = 0 if window == 0 else max(0, int(last_minute) - window + 1)
        cur.execute(
            "SELECT minute, sum(buy_val), sum(sell_val), sum(n_buy + n_sell), count(*) FROM trade_flow_1m "
            "WHERE session_date = %s AND minute > %s GROUP BY minute ORDER BY minute DESC", (day, int(last_minute) - TAPE_MINUTES))
        tape = cur.fetchall()
        cur.execute(
            "SELECT ticker, sum(buy_val), sum(sell_val), sum(n_buy), sum(n_sell), sum(buy_lot), sum(sell_lot), max(max_val), "
            "min(px_low), max(px_high) FROM trade_flow_1m WHERE session_date = %s AND minute >= %s GROUP BY ticker", (day, lo))
        stocks = cur.fetchall()
        series: list[tuple] = []
        if ticker:
            cur.execute(
                "SELECT minute, n_buy, n_sell, buy_lot, sell_lot, buy_val, sell_val, max_val, px_high, px_low FROM trade_flow_1m "
                "WHERE session_date = %s AND ticker = %s ORDER BY minute DESC LIMIT %s", (day, ticker, STOCK_MINUTES))
            series = cur.fetchall()
    return {"day": day, "last_minute": int(last_minute), "updated": updated, "lo": lo, "tape": tape, "stocks": stocks, "series": series}


# ---- pure shaping ---------------------------------------------------------------------------------------------------------------------

def _share(part: float, whole: float) -> float | None:
    return None if whole <= 0 else part / whole


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def build_board(rows: list[tuple], sort: str) -> tuple[list[dict], int]:
    """Stock rows -> (the top TOP_N for `sort`, how many stocks traded). A stock that did not trade has no row."""
    items = []
    for ticker, bval, sval, nb, ns, bl, sl, mx, lo, hi in rows:
        bval, sval = _f(bval), _f(sval)
        total = bval + sval
        if total <= 0:
            continue
        items.append({
            "ticker": ticker, "total": total, "net": bval - sval, "buy": bval, "sell": sval, "trades": int(nb or 0) + int(ns or 0),
            "buy_lots": _f(bl), "sell_lots": _f(sl), "max": _f(mx), "lo": None if lo is None else float(lo), "hi": None if hi is None else float(hi),
        })
    if sort == "net_buy":
        ranked = sorted((i for i in items if i["net"] > 0), key=lambda i: -i["net"])
    elif sort == "net_sell":
        ranked = sorted((i for i in items if i["net"] < 0), key=lambda i: i["net"])
    elif sort == "trades":
        ranked = sorted(items, key=lambda i: (-i["trades"], -i["total"]))
    else:
        ranked = sorted(items, key=lambda i: -i["total"])
    out = []
    for i in ranked[:TOP_N]:
        share = _share(i["buy"], i["total"])
        out.append({
            "ticker": i["ticker"], "value": idr_abs(i["total"]), "net": fmt.idr(i["net"]), "cls": fmt.signcls(i["net"]),
            "buy_share": _pct(share), "buy_w": 0 if share is None else round(share * 100),
            "trades": f"{i['trades']:,}", "max": idr_abs(i["max"]),
            "range": ("n/a" if i["lo"] is None or i["hi"] is None else
                      (fmt.price(i["lo"]) if i["lo"] == i["hi"] else f"{fmt.price(i['lo'])} – {fmt.price(i['hi'])}")),
        })
    return out, len(items)


def build_tape(rows: list[tuple], last_minute: int) -> list[dict]:
    """The last TAPE_MINUTES minutes, newest first, zero-filled where nothing traded; bar widths are relative to the busiest minute shown."""
    by_min = {int(m): (_f(b), _f(s), int(n or 0)) for m, b, s, n, _c in rows}
    busiest = max((b + s for b, s, _ in by_min.values()), default=0.0)
    out = []
    for m in range(last_minute, max(last_minute - TAPE_MINUTES, -1), -1):
        b, s, n = by_min.get(m, (0.0, 0.0, 0))
        tot = b + s
        out.append({
            "label": minute_label(m), "value": idr_abs(tot) if tot else "0", "net": fmt.idr(b - s) if tot else "–", "cls": fmt.signcls(b - s) if tot else "",
            "trades": f"{n:,}", "w": 0 if not busiest else round(tot / busiest * 100), "buy_w": 0 if not tot else round(b / tot * 100),
        })
    return out


def build_series(rows: list[tuple]) -> list[dict]:
    """One stock, minute by minute, newest first."""
    out = []
    for m, nb, ns, bl, sl, bv, sv, mx, hi, lo in rows:
        b, s = _f(bv), _f(sv)
        out.append({
            "label": minute_label(int(m)), "trades": f"{int(nb or 0) + int(ns or 0):,}", "buy_lots": f"{_f(bl):,.0f}", "sell_lots": f"{_f(sl):,.0f}",
            "value": idr_abs(b + s), "net": fmt.idr(b - s), "cls": fmt.signcls(b - s), "max": idr_abs(_f(mx)),
            "range": fmt.price(lo) if lo == hi else f"{fmt.price(lo)} – {fmt.price(hi)}",
        })
    return out


def freshness(day: date, updated: datetime | None, now: datetime) -> dict:
    """Is this session being recorded right now? `now` must be timezone-aware."""
    age = None if updated is None else max(0.0, (now - updated).total_seconds())
    today = now.astimezone(WIB).date()
    live = day == today and age is not None and age <= LIVE_MAX_AGE_S
    if day != today:
        state, text = "past", "Recorded session"
    elif live:
        state, text = "live", "Live"
    else:
        state, text = "idle", "No new data (market closed, on a break, or the recorder is not running)"
    return {"state": state, "text": text, "live": live, "age": None if age is None else int(age),
            "updated": None if updated is None else updated.astimezone(WIB).strftime("%H:%M:%S")}


def build_view(raw: dict, days: list[date], window: int, sort: str, ticker: str | None, now: datetime) -> dict:
    """Everything the template shows. `raw` is `load()`'s result."""
    windows = [{"n": n, "label": label, "on": n == window} for n, label in WINDOWS]
    sorts = [{"key": k, "label": label, "on": k == sort} for k, label in SORTS]
    if not raw.get("day"):
        return {"empty": True, "windows": windows, "sorts": sorts, "days": [], "window": window, "sort": sort, "ticker": ticker}
    day = raw["day"]
    fresh = freshness(day, raw.get("updated"), now)
    board, n_traded = build_board(raw["stocks"], sort)
    buy = sum(_f(r[1]) for r in raw["stocks"])
    sell = sum(_f(r[2]) for r in raw["stocks"])
    trades = sum(int(r[3] or 0) + int(r[4] or 0) for r in raw["stocks"])
    return {
        "empty": False, "day": day.isoformat(), "last": minute_label(raw["last_minute"]), "fresh": fresh, "live": fresh["live"],
        "windows": windows, "sorts": sorts, "window": window, "sort": sort,
        "window_label": dict(WINDOWS)[window] if window else "Whole session",
        "from_label": minute_label(raw["lo"]),
        "days": [{"iso": d.isoformat(), "on": d == day} for d in days],
        "total": idr_abs(buy + sell), "buy_share": _pct(_share(buy, buy + sell)), "net": fmt.idr(buy - sell), "net_cls": fmt.signcls(buy - sell),
        "trades": f"{trades:,}", "n_traded": f"{n_traded:,}",
        "board": board, "n_board": n_traded, "tape": build_tape(raw["tape"], raw["last_minute"]),
        "ticker": ticker, "series": build_series(raw["series"]) if ticker else [],
    }
