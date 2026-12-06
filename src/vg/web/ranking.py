"""The two broker panels of /ranking, from the COMPLETE broker table (audit 6 Dec 2026).

They used to rank `signal_components.bkr_foreign_net_*` and `bkr_dom_retail_net`, which are built from `broker_flows`: the feed's top 20
NET BUYERS of each stock, with no sellers (`engine/__init__.py`, "sums NET BUYERS ONLY and so cannot show selling"). On 4 Dec 2026 that
put BBCA at +1.5T in "Foreign brokers buying most" (5 days) while the complete table gives +18.7B, and it made "Retail brokers selling
most" open with MBAP at -305M (a stock with 13 houses, so the top 20 held all of them) while BBCA retail was -47.4B that session.

Now the panels read `broker_flows_full` (every house, buying and selling; a stock-day is stored only when bought and sold agree within 1%)
with the shared house lists `FOREIGN_BROKERS` and `RETAIL_BROKERS`. The window is the one of the foreign-flow panels above them on the
same page: the session itself for "1 day", and for "5 days" the 5 exchange sessions BEFORE it, as `nff_w1` (owner's decision 5 Dec 2026),
so one button means the same days on every panel. A stock is ranked only when it has a complete table on every day of the window.
Descriptive: who traded, not what happens next.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..sources.vektorgauss import FOREIGN_BROKERS, RETAIL_BROKERS

WINDOW = 5      # sessions in "5 days", the same as nff_w1
LIMIT = 15      # rows per panel, as the foreign-flow panels

_DAYS_SQL = "SELECT session_date FROM trading_calendar WHERE session_date < %s ORDER BY session_date DESC LIMIT %s"

_NETS_SQL = """
SELECT ticker, count(DISTINCT session_date) AS n,
       COALESCE(sum(buy_val - sell_val) FILTER (WHERE broker_code = ANY(%(foreign)s)), 0) AS foreign_net,
       COALESCE(sum(buy_val - sell_val) FILTER (WHERE broker_code = ANY(%(retail)s)), 0) AS retail_net
FROM broker_flows_full
WHERE session_date = ANY(%(days)s)
GROUP BY ticker
"""

_CONTEXT_SQL = """
SELECT pb.ticker, pb.close, pb.prev, sc.quadrant,
       (SELECT string_agg(DISTINCT sl.tag, ', ' ORDER BY sl.tag) FROM signal_log sl
         WHERE sl.session_date = pb.session_date AND sl.ticker = pb.ticker) AS tags
FROM price_bars pb
LEFT JOIN signal_components sc ON sc.session_date = pb.session_date AND sc.ticker = pb.ticker
WHERE pb.session_date = %s AND pb.ticker = ANY(%s)
"""


def _num(v) -> float | None:
    if v is None:
        return None
    return float(v) if isinstance(v, (Decimal, int, float)) else None


def window(cur, session_date: date, h: str) -> list[date]:
    """The sessions a horizon covers: [session_date] for '1d', the WINDOW exchange sessions before it for '5d' (oldest first)."""
    if h == "1d":
        return [session_date]
    cur.execute(_DAYS_SQL, (session_date, WINDOW))
    return sorted(r[0] for r in cur.fetchall())


def rank(nets: list[dict], key: str, *, buying: bool, n_days: int, limit: int = LIMIT) -> tuple[int, list[dict]]:
    """Pure. (stocks ranked from, top rows). `nets` = [{ticker, n, foreign_net, retail_net}]. Only stocks with a complete table on all
    `n_days` days count; the buying list keeps net buyers only (largest first), the selling list net sellers only (largest sale first).
    Ties break by ticker so the order never flips between loads."""
    full = [r for r in nets if r["n"] == n_days and r[key] is not None]
    side = [r for r in full if (r[key] > 0 if buying else r[key] < 0)]
    side.sort(key=lambda r: (-r[key] if buying else r[key], r["ticker"]))
    return len(full), [{"ticker": r["ticker"], "val": r[key]} for r in side[:limit]]


def load(cur, session_date: date, h: str) -> dict:
    """{"days": [...], "foreign": (total, rows), "retail": (total, rows)}; each row also carries close, prev, quadrant, tags. SELECT only."""
    days = window(cur, session_date, h)
    if not days:
        return {"days": [], "foreign": (0, []), "retail": (0, [])}
    cur.execute(_NETS_SQL, {"foreign": sorted(FOREIGN_BROKERS), "retail": sorted(RETAIL_BROKERS), "days": days})
    nets = [{"ticker": t, "n": int(n), "foreign_net": _num(f), "retail_net": _num(r)} for t, n, f, r in cur.fetchall()]
    foreign = rank(nets, "foreign_net", buying=True, n_days=len(days))
    retail = rank(nets, "retail_net", buying=False, n_days=len(days))
    tickers = sorted({r["ticker"] for r in foreign[1] + retail[1]})
    ctx: dict = {}
    if tickers:
        cur.execute(_CONTEXT_SQL, (session_date, tickers))
        ctx = {t: {"close": _num(c), "prev": _num(p), "quadrant": q, "tags": tags} for t, c, p, q, tags in cur.fetchall()}
    for _total, rows in (foreign, retail):
        for r in rows:
            r.update(ctx.get(r["ticker"], {"close": None, "prev": None, "quadrant": None, "tags": None}))
    return {"days": days, "foreign": foreign, "retail": retail}
