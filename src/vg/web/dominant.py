"""One broker on more than half of a side (`/dominant-broker`): the stocks where a single broker bought more than half of the session's traded
value, and the stocks where a single broker sold more than half of it.

Source: `broker_flows_full`, the complete broker table (every broker that traded the stock, for the whole universe), so the day's value is the
sum of what every broker bought, and the share needs no other table. COMPLETE TABLES ONLY, by the broker stalker's rule (`stalker.COMPLETE_TOLERANCE`):
a stock-day whose bought and sold totals disagree by more than 1% is left out, and the page says how many were.

Descriptive only. A broker code is many clients, not one party. Thinly traded stocks put more than half of a side with one broker easily (hence
the minimum-value filter), and on a crossing day (`patterns.CROSSING_SHARE` of the value negotiated) the share mostly describes one block trade:
the row says so. Whether any of this precedes a price move is Not tested.

`load()` touches the database (SELECT only); `clean_*`, `shape` and `build_view` are pure and unit-tested.
"""

from __future__ import annotations

from datetime import date

from ..engine import LIQUID_VALUE_IDR
from . import fmt
from .patterns import CROSSING_SHARE, crossing_share
from .stalker import COMPLETE_TOLERANCE, DAYS_SQL

DOMINANT_SHARE = 0.50            # one broker on MORE than half of a side; exactly half is not marked
N_DAYS = 20                      # the sessions offered in the date picker (newest first)
MIN_VALUES = ((0, "All"), (100_000_000, "Rp100M+"), (1_000_000_000, "Rp1B+"), (LIQUID_VALUE_IDR, f"Rp{LIQUID_VALUE_IDR / 1e9:.0f}B+ (liquid)"))
DEFAULT_MIN_VALUE = 1_000_000_000


def clean_min_value(raw) -> int:
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_MIN_VALUE
    return v if v in dict(MIN_VALUES) else DEFAULT_MIN_VALUE


def clean_day(raw: str | None) -> date | None:
    try:
        return date.fromisoformat((raw or "").strip())
    except ValueError:
        return None


def _f(v) -> float:
    return 0.0 if v is None else float(v)


def load(day: date | None) -> dict:
    """The newest N_DAYS sessions of the complete table, and for `day` (the newest when None or not among them) every broker row and the price bar
    of each stock."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(DAYS_SQL, (N_DAYS,))
        days = [r[0] for r in cur.fetchall()]
        if not days:
            return {"days": [], "day": None, "rows": [], "bars": {}}
        d = day if day in days else days[0]
        cur.execute("SELECT ticker, broker_code, buy_val, sell_val FROM broker_flows_full WHERE session_date = %s", (d,))
        rows = cur.fetchall()
        cur.execute("SELECT ticker, close, prev, value, nonreg_value FROM price_bars WHERE session_date = %s", (d,))
        bars = {t: (c, p, v, n) for t, c, p, v, n in cur.fetchall()}
    return {"days": days, "day": d, "rows": rows, "bars": bars}


def shape(rows: list[tuple]) -> tuple[list[dict], int]:
    """Per complete stock-day: the day's value (sum bought), the biggest buyer and seller with their shares, and each one's share on the other side.
    Returns (stocks, number of stock-days left out as incomplete)."""
    per: dict[str, list[tuple[str, float, float]]] = {}
    for ticker, code, bv, sv in rows:
        per.setdefault(ticker, []).append((code, _f(bv), _f(sv)))
    out, incomplete = [], 0
    for ticker, brokers in per.items():
        tb, ts = sum(b for _c, b, _s in brokers), sum(s for _c, _b, s in brokers)
        if tb <= 0 or abs(tb - ts) > COMPLETE_TOLERANCE * tb:
            incomplete += 1
            continue
        buyer = max(brokers, key=lambda x: (x[1], x[0]))
        seller = max(brokers, key=lambda x: (x[2], x[0]))
        out.append({"ticker": ticker, "value": tb,
                    "buyer": buyer[0], "buy_val": buyer[1], "buy_share": buyer[1] / tb, "buyer_sell_share": buyer[2] / ts if ts > 0 else 0.0,
                    "seller": seller[0], "sell_val": seller[2], "sell_share": seller[2] / ts if ts > 0 else 0.0,
                    "seller_buy_share": seller[1] / tb})
    return out, incomplete


def _chg(bar) -> float | None:
    if not bar or not bar[0] or not bar[1] or float(bar[1]) <= 0:
        return None
    return float(bar[0]) / float(bar[1]) - 1


def _row(s: dict, side: str, bars: dict, names: dict) -> dict:
    bar = bars.get(s["ticker"])
    cross = crossing_share(_f(bar[2]) if bar else None, _f(bar[3]) if bar else None)
    code, share, val, other = ((s["buyer"], s["buy_share"], s["buy_val"], s["buyer_sell_share"]) if side == "B"
                               else (s["seller"], s["sell_share"], s["sell_val"], s["seller_buy_share"]))
    return {"ticker": s["ticker"], "code": code, "name": names.get(code, ""), "share": fmt.pct_plain(share, 0), "share_raw": share,
            "val": fmt.idr(val).lstrip("+"), "other": fmt.pct_plain(other, 0), "both": other > DOMINANT_SHARE,
            "value": fmt.idr(s["value"]).lstrip("+"), "chg": fmt.cell(_chg(bar)),
            "crossing": None if cross is None or cross < CROSSING_SHARE else fmt.pct_plain(cross, 0)}


def build_view(raw: dict, brokers: list[dict], min_value: int) -> dict:
    stocks, incomplete = shape(raw.get("rows") or [])
    shown = [s for s in stocks if s["value"] >= min_value]
    bars, names = raw.get("bars") or {}, {b["code"]: b.get("name") or "" for b in brokers}
    buys = sorted((s for s in shown if s["buy_share"] > DOMINANT_SHARE), key=lambda s: (-s["buy_share"], -s["value"], s["ticker"]))
    sells = sorted((s for s in shown if s["sell_share"] > DOMINANT_SHARE), key=lambda s: (-s["sell_share"], -s["value"], s["ticker"]))
    day = raw.get("day")
    return {
        "day": day.isoformat() if day else None, "empty": not raw.get("days"),
        "days": [{"iso": d.isoformat(), "on": d == day} for d in raw.get("days") or []],
        "min_value": min_value, "min_values": [{"v": v, "label": label, "on": v == min_value} for v, label in MIN_VALUES],
        "n_stocks": len(stocks), "n_shown": len(shown), "n_below": len(stocks) - len(shown), "incomplete": incomplete,
        "buys": [_row(s, "B", bars, names) for s in buys], "sells": [_row(s, "S", bars, names) for s in sells],
        "pct": f"{DOMINANT_SHARE * 100:.0f}%", "cross_pct": f"{CROSSING_SHARE * 100:.0f}%",
    }
