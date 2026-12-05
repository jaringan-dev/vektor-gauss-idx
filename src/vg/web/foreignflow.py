"""Foreign flow boxes on `/` (17 Nov 2026): which stocks foreign accounts bought or sold most, on balance, over the week before the session.

The number is `signal_components.nff_w1`: IDX's own foreign buy minus foreign sell over the 5 sessions BEFORE the session (the engine's
wsum(1, 5); the session's own flow, nff_d0, is not in it, and the box text says so since 5 Dec 2026), in rupiah (the engine
computes it from `price_bars.foreign_buy_vol` / `foreign_sell_vol`; the same column the Foreign-flow screener sorts on). It counts
every foreign account as IDX reports it, not broker codes. The share is that net against the stock's traded value (`price_bars.value`)
in the same 5 sessions before the session (`value_days`). Until 5 Dec 2026 the value was summed over the 5 latest sessions INCLUDING
the session, one session later than the net (session 4 Dec: same top 5, 3-4 stocks a side in or out at the listing threshold, some
shares off by up to 28 points, e.g. ADMF -107.7% of value); aligned on the owner's decision of 5 Dec 2026.

Same listing rules as the retail-flow boxes (retailflow.py), so the two rows read alike: at least Rp1B traded a session on average,
and a net of at least 5% of traded value OR at least Rp50B; largest rupiah first. Descriptive only.

`load` is two SELECTs on stored rows (no feed call); `build` is pure.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from . import fmt
from .retailflow import BOX_MAX, MIN_AVG_VALUE, MIN_NET_IDR, MIN_SHARE, idr_short

WINDOW = 5                    # sessions in nff_w1: days 1-5 back from the session (engine wsum(1, 5)); the session itself is not in it

_SQL = """
SELECT sc.ticker, sc.nff_w1, w.val, w.n, sc.price_chg_5d, pb.close, pb.prev, sc.quadrant
FROM signal_components sc
LEFT JOIN price_bars pb ON pb.ticker = sc.ticker AND pb.session_date = sc.session_date
JOIN (SELECT ticker, sum(value) AS val, count(*) AS n FROM price_bars
      WHERE session_date = ANY(%(days)s) AND value > 0 GROUP BY ticker) w ON w.ticker = sc.ticker
WHERE sc.session_date = %(d)s AND sc.nff_w1 IS NOT NULL
"""


def _num(v):
    return float(v) if isinstance(v, Decimal) else v


def value_days(stored: list[date], session_date: date) -> list[date]:
    """The sessions whose traded value the share is taken against: the WINDOW stored sessions before `session_date`, oldest first.
    The same days as nff_w1, so the share compares one window with itself; the session's own day is left out even when it is stored."""
    return sorted(d for d in stored if d < session_date)[-WINDOW:]


def load(cur, session_date: date) -> dict:
    """{"days": [...5 sessions before the session], "rows": [{ticker, net, val, n, chg5, close, prev, quadrant}]}. READ-ONLY.
    `quadrant` is the engine's stored reading for the session (signal_components.quadrant); the home page labels every stock it shows with it."""
    cur.execute("SELECT DISTINCT session_date FROM price_bars WHERE session_date <= %(d)s ORDER BY 1 DESC LIMIT %(w)s",
                {"d": session_date, "w": WINDOW + 1})
    days = value_days([r[0] for r in cur.fetchall()], session_date)
    if not days:
        return {"days": [], "rows": []}
    cur.execute(_SQL, {"d": session_date, "days": days})
    rows = [{"ticker": t, "net": _num(net), "val": _num(val), "n": int(n), "chg5": _num(chg), "close": _num(c), "prev": _num(p),
             "quadrant": q}
            for t, net, val, n, chg, c, p, q in cur.fetchall()]
    return {"days": days, "rows": rows}


def _day(r: dict) -> float | None:
    """The session's change: close against IDX's reference price (yesterday's close, reset on a corporate action)."""
    c, p = r.get("close"), r.get("prev")
    return c / p - 1 if c and p else None


def build(raw: dict, n: int = BOX_MAX) -> dict:
    """Pure. {buy, sell, n_buy, n_sell, n_sessions}: the top `n` of each side, largest rupiah net first; counts are the full lists."""
    buy, sell = [], []
    for r in raw.get("rows") or []:
        if not r["val"] or not r["n"] or r["val"] / r["n"] < MIN_AVG_VALUE or r["net"] is None:
            continue
        share = r["net"] / r["val"]
        if abs(share) < MIN_SHARE and abs(r["net"]) < MIN_NET_IDR:
            continue
        row = {"ticker": r["ticker"], "net": r["net"], "share": share, "net_t": idr_short(r["net"]), "share_t": fmt.pct(share, 1),
               "chg5_t": fmt.pct(r["chg5"], 1) if r["chg5"] is not None else "n/a",
               "px_t": fmt.price(r.get("close")) if r.get("close") else "n/a",
               "day_t": fmt.pct(_day(r), 1), "day_cls": fmt.signcls(_day(r))}
        (buy if r["net"] > 0 else sell).append(row)
    buy.sort(key=lambda x: (-x["net"], x["ticker"]))
    sell.sort(key=lambda x: (x["net"], x["ticker"]))
    return {"buy": buy[:n], "sell": sell[:n], "n_buy": len(buy), "n_sell": len(sell), "n_sessions": len(raw.get("days") or [])}
