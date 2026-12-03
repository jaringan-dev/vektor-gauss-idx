"""Retail flow (`/retail-flow`, and the two retail boxes on `/`): what the retail-app brokers did, on balance, per stock.

Over the last WINDOW exchange sessions stored in `broker_flows_full` (the complete broker table, every house that traded), per stock:
what the retail brokers (`RETAIL_BROKERS`, a heuristic list of retail-app houses) bought and sold, their net, and that net as a
share of the stock's traded value in the same sessions. The traded value is the sum of every broker's bought value (each trade has
one buyer), which equals `price_bars.value` exactly on the stored data (checked 17 Nov 2026).

Two ways in, because one yardstick alone misses half the picture: Rp 50B is noise for a small name's share but a lot of money,
and 5% of a small name is little money. A stock is listed only when
  * it has data on at least MIN_SESSIONS of the WINDOW sessions (the complete table has gaps for illiquid names), and
  * it traded at least MIN_AVG_VALUE a session on average (below that a few lots swing the share), and
  * the retail net is at least MIN_SHARE of its traded value, OR at least MIN_NET_IDR in rupiah (either side). The second rule
    keeps the big banks in view: on 17 Nov 2026 BBCA's retail net was -Rp817B over 15 sessions, yet only -4.6% of its value.
Default order: the largest rupiah net first (`?sort=share` puts the largest share first).

Descriptive only. The contrarian reading ("retail selling comes before a rise") was TESTED on 17 Nov 2026 with research.py unchanged
(this exact rule, 2023-01 .. 2026-11-03, 5-session return from the next session's VWAP against size x liquidity peers, sector +
momentum controls, clustered by stock and time, modelled costs) and is not supported: TESTED / TESTED_SHORT below say so on the page
and in the text version. Re-run before changing the wording (script and numbers: memory note of 17 Nov, ~/vg-scratch on the VPS).
Built only from stored rows: no feed call, no quota.

History: added 16 Nov 2026 by the Hermes agent (per-day rows, cut to 8 before sorting, `raw_sha IS NOT NULL` dropped about half the
names before 11 Nov); rebuilt 17 Nov 2026 as one sum per stock over exchange sessions.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..sources.vektorgauss import RETAIL_BROKERS
from . import fmt

WINDOW = 15                   # exchange sessions (not calendar days)
MIN_SESSIONS = 10             # of WINDOW: a stock with data on fewer sessions is left out (counted in `thin`)
MIN_AVG_VALUE = 1e9           # Rp per session with data
MIN_SHARE = 0.05              # |retail net| / traded value ...
MIN_NET_IDR = 50e9            # ... or |retail net| in rupiah over the window (added 17 Nov 2026 at the owner's request)
BOX_MAX = 5                   # rows in each box on `/` (8 until 22 Nov 2026)
SHARE_BOX_FLOOR_IDR = 20e9    # the "%" view of the boxes on `/`: only stocks with |retail net| at or above this, largest share first.
                              # 18 Nov 2026: without a floor the top of that order was Rp3-20B names (share 14-70% of a thin value).

# The 17 Nov 2026 test result (see the module docstring). Plain, descriptive, no advice words (narrative.FORBIDDEN).
TESTED = ("Tested on 2023 to Nov 2026 data (in-sample; 5-session return from the next session's average price, against stocks of "
          "the same size and liquidity). Where retail sold on balance, stocks did a little better than such peers (+0.26%), but not "
          "once sector and recent momentum are accounted for (+0.17%, not significant when each stock is counted once), and not at "
          "all among liquid stocks. Where retail bought on balance, stocks lagged peers (-0.20%), but not significantly after the same "
          "controls (-0.10%). Neither comes near the cost of a trade (about 1.2% to 2.1% round trip). Read this page as who traded, "
          "not as a signal.")
TESTED_SHORT = ("Tested 2023 to Nov 2026: no edge after sector and momentum controls, far below trading costs. "
                "Who traded, not a signal.")
SORTS = ("rp", "share")          # first = default

_SESSIONS_SQL = """
SELECT DISTINCT session_date FROM broker_flows_full
WHERE (%(d)s::date IS NULL OR session_date <= %(d)s::date)
ORDER BY session_date DESC LIMIT %(w)s
"""

_FLOW_SQL = """
SELECT a.*, pf.prev AS px_before, pl.close AS px_now, ch.chg, pl.prev AS px_prev
FROM (
  SELECT ticker, count(*) AS n, sum(rb) AS rb, sum(rs) AS rs, sum(val) AS val,
         count(*) FILTER (WHERE rb < rs) AS sold_days, count(*) FILTER (WHERE rb > rs) AS bought_days,
         (array_agg(rb - rs ORDER BY session_date DESC))[1] AS last_net,
         max(session_date) AS last_day, sum(rbv) AS rbv, sum(rsv) AS rsv
  FROM (
    SELECT f.ticker, f.session_date,
           COALESCE(sum(f.buy_val)  FILTER (WHERE f.broker_code = ANY(%(ret)s)), 0) AS rb,
           COALESCE(sum(f.sell_val) FILTER (WHERE f.broker_code = ANY(%(ret)s)), 0) AS rs,
           COALESCE(sum(f.buy_vol)  FILTER (WHERE f.broker_code = ANY(%(ret)s)), 0) AS rbv,
           COALESCE(sum(f.sell_vol) FILTER (WHERE f.broker_code = ANY(%(ret)s)), 0) AS rsv,
           COALESCE(sum(f.buy_val), 0) AS val
    FROM broker_flows_full f
    WHERE f.session_date = ANY(%(days)s) AND (%(tk)s::text IS NULL OR f.ticker = %(tk)s::text)
    GROUP BY f.ticker, f.session_date
  ) day
  GROUP BY ticker
) a
LEFT JOIN price_bars pf ON pf.ticker = a.ticker AND pf.session_date = %(start)s
LEFT JOIN price_bars pl ON pl.ticker = a.ticker AND pl.session_date = %(end)s
LEFT JOIN (SELECT ticker, exp(sum(ln(close / prev))) - 1 AS chg FROM price_bars
           WHERE session_date = ANY(%(days)s) AND close > 0 AND prev > 0 GROUP BY ticker) ch ON ch.ticker = a.ticker
"""


def _num(v):
    return float(v) if isinstance(v, Decimal) else v


def load(cur, upto: date | None = None, ticker: str | None = None) -> dict:
    """Raw per-stock sums over the last WINDOW sessions on or before `upto` (None = the newest stored); `ticker` limits it to one
    stock (the stock page). READ-ONLY, two SELECTs."""
    cur.execute(_SESSIONS_SQL, {"d": upto, "w": WINDOW})
    days = sorted(r[0] for r in cur.fetchall())
    if not days:
        return {"days": [], "rows": []}
    cur.execute(_FLOW_SQL, {"ret": sorted(RETAIL_BROKERS), "days": days, "start": days[0], "end": days[-1], "tk": ticker})
    cols = ("ticker", "n", "rb", "rs", "val", "sold_days", "bought_days", "last_net", "last_day", "rbv", "rsv",
            "px_before", "px_now", "chg", "px_prev")
    rows = [{k: _num(v) for k, v in zip(cols, r, strict=True)} for r in cur.fetchall()]
    return {"days": days, "rows": rows}


def load_latest() -> dict:
    """`load` on its own connection, for the dedicated page."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        return load(cur, None)


def load_one(ticker: str) -> dict:
    """`load` for one stock on its own connection (the stock page)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        return load(cur, None, ticker)


def one(raw: dict, ticker: str) -> dict | None:
    """Pure. One stock's retail flow for its own page, judged by `build` itself so the stock page and /retail-flow cannot disagree:
    {"side": "sell" | "buy" | None, "why": text when not listed, "row": the same fields as a list row, window facts}. None when the
    broker table has no row for the stock in the window."""
    days = raw.get("days") or []
    r = next((x for x in raw.get("rows") or [] if x["ticker"] == ticker), None)
    if not days or r is None:
        return None
    v = build({"days": days, "rows": [r]})
    side = "sell" if v["sell"] else "buy" if v["buy"] else None
    row = (v["sell"] or v["buy"] or [None])[0] or _row(r, days[-1])
    need = min(MIN_SESSIONS, len(days))
    if side:
        why = None
    elif r["n"] < need:
        why = f"broker data on only {int(r['n'])} of the {len(days)} sessions (needs {need})"
    elif not r["val"] or r["val"] / r["n"] < MIN_AVG_VALUE:
        why = f"traded less than {rp(MIN_AVG_VALUE)} a session on average"
    else:
        why = f"the retail net is below {fmt.pct_plain(MIN_SHARE, 0)} of traded value and below {rp(MIN_NET_IDR)}"
    return {"side": side, "why": why, "row": row, "start": days[0], "end": days[-1], "n_sessions": len(days),
            "title": {"sell": "Non-retail flow (retail net selling)", "buy": "Retail flow (retail net buying)"}.get(side)}


def idr_short(x: float | None) -> str:
    """Signed rupiah, short (fmt.idr), but never a bare digit string: below Rp1M it reads +0.8M / -0.1M."""
    if x is not None and abs(x) < 1e6:
        return f"{fmt.signed(x / 1e6, 1)}M"
    return fmt.idr(x)


def rp(x: float | None) -> str:
    """Unsigned rupiah, short: Rp145.2B, Rp880.0B, Rp1.2T, Rp45M."""
    return "n/a" if x is None else "Rp" + fmt.idr(abs(x)).lstrip("+")


def _price(x) -> str:
    return fmt.price(x) if x else "n/a"


def clean_sort(s: str) -> str:
    return s if s in SORTS else SORTS[0]


def _vs(now, avg) -> float | None:
    return now / avg - 1 if now and avg else None


def _row(r: dict, end: date) -> dict:
    net = (r["rb"] or 0) - (r["rs"] or 0)
    share = net / r["val"] if r["val"] else None
    last_day = r["last_day"]
    return {
        "ticker": r["ticker"], "net": net, "share": share, "n": int(r["n"]), "sold_days": int(r["sold_days"]), "bought_days": int(r["bought_days"]),
        "net_t": idr_short(net), "share_t": fmt.pct(share, 1), "cls": fmt.signcls(net),
        "rb_t": rp(r["rb"]), "rs_t": rp(r["rs"]), "val_t": rp(r["val"]),
        "last_t": idr_short(r["last_net"]), "last_cls": fmt.signcls(r["last_net"]),
        "last_stale": last_day != end, "last_day": last_day,
        # prices around the window: the reference price before its first session, the last close, and the change chained from each
        # day's close / reference price (IDX resets the reference price on a split or rights issue, so a corporate action inside the
        # window does not show as a jump); the retail brokers' average prices; the last close against the average of THIS side
        "px_before_t": _price(r.get("px_before")), "px_now_t": _price(r.get("px_now")),
        # the last session alone: close against IDX's reference price (yesterday's close, reset on a corporate action)
        "day_t": fmt.pct(_vs(r.get("px_now"), r.get("px_prev")), 1), "day_cls": fmt.signcls(_vs(r.get("px_now"), r.get("px_prev"))),
        "chg": r.get("chg"), "chg_t": fmt.pct(r.get("chg"), 1), "chg_cls": fmt.signcls(r.get("chg")),
        "avg_buy_t": _price(r["rb"] / r["rbv"] if r.get("rbv") else None),
        "avg_sell_t": _price(r["rs"] / r["rsv"] if r.get("rsv") else None),
        "vs_avg": (vs := _vs(r.get("px_now"), (r["rs"] / r["rsv"]) if net < 0 and r.get("rsv")
                              else (r["rb"] / r["rbv"]) if net > 0 and r.get("rbv") else None)),
        "vs_avg_t": fmt.pct(vs, 1), "vs_cls": fmt.signcls(vs),
        # which rule listed it: "share" (>= MIN_SHARE), "rupiah" (only the MIN_NET_IDR rule), or both
        "by": ("both" if abs(net) >= MIN_NET_IDR else "share") if share is not None and abs(share) >= MIN_SHARE else "rupiah",
    }


def build(raw: dict, sort: str = SORTS[0]) -> dict:
    """Pure. {sell, buy, n_sell, n_buy, thin, small, start, end, n_sessions, sort}; each list is complete and sorted (strongest first)."""
    days = raw.get("days") or []
    out = {"sell": [], "buy": [], "n_sell": 0, "n_buy": 0, "thin": 0, "small": 0, "n_stocks": 0, "sort": clean_sort(sort),
           "start": days[0] if days else None, "end": days[-1] if days else None, "n_sessions": len(days),
           "window": WINDOW, "min_sessions": MIN_SESSIONS, "min_share_t": fmt.pct_plain(MIN_SHARE, 0),
           "min_value_t": rp(MIN_AVG_VALUE), "min_net_t": rp(MIN_NET_IDR), "tested_t": TESTED}
    if not days:
        return out
    need = min(MIN_SESSIONS, len(days))
    for r in raw.get("rows") or []:
        out["n_stocks"] += 1
        if r["n"] < need:
            out["thin"] += 1
            continue
        if not r["val"] or r["val"] / r["n"] < MIN_AVG_VALUE:
            out["small"] += 1
            continue
        row = _row(r, out["end"])
        if row["share"] <= -MIN_SHARE or row["net"] <= -MIN_NET_IDR:
            out["sell"].append(row)
        elif row["share"] >= MIN_SHARE or row["net"] >= MIN_NET_IDR:
            out["buy"].append(row)
    key = (lambda x: abs(x["share"])) if out["sort"] == "share" else (lambda x: abs(x["net"]))
    for side in ("sell", "buy"):
        out[side].sort(key=lambda x: (-key(x), x["ticker"]))
        out["n_" + side] = len(out[side])
    return out


def boxes(v: dict, n: int = BOX_MAX) -> dict:
    """The two short lists for `/`: the top `n` of each side (the page has them all), in rupiah order (the default view), plus the same
    boxes in the "%" view under "pct": only |net| >= SHARE_BOX_FLOOR_IDR, largest share first. Both are cut from the complete lists of `v`,
    whatever order `v` was built in."""
    def cut(side: str, key, floor: float = 0.0) -> list[dict]:
        rows = [r for r in v[side] if abs(r["net"]) >= floor]
        rows.sort(key=lambda x: (-key(x), x["ticker"]))
        return rows

    by_rp = lambda x: abs(x["net"])
    by_share = lambda x: abs(x["share"])
    pct = {side: cut(side, by_share, SHARE_BOX_FLOOR_IDR) for side in ("sell", "buy")}
    return {"sell": cut("sell", by_rp)[:n], "buy": cut("buy", by_rp)[:n], "n_sell": v["n_sell"], "n_buy": v["n_buy"],
            "n_sessions": v["n_sessions"], "end": v["end"],
            "pct": {"sell": pct["sell"][:n], "buy": pct["buy"][:n], "n_sell": len(pct["sell"]), "n_buy": len(pct["buy"]),
                    "floor_t": rp(SHARE_BOX_FLOOR_IDR)}}


def text_lines(v: dict, sides=("sell", "buy")) -> list[str]:
    """Plain-text version (for `vg retail-flow` and scripts/trading_watchlist.sh); `sides` picks which lists to print."""
    if not v["end"]:
        return ["No broker table stored yet."]
    lines = [f"Retail flow, {v['n_sessions']} sessions {v['start']} .. {v['end']} (retail brokers: {', '.join(sorted(RETAIL_BROKERS))})",
             (f"Listed: |retail net| >= {v['min_share_t']} of traded value or >= {v['min_net_t']}, avg >= {v['min_value_t']}/session, data on >= "
              f"{min(v['min_sessions'], v['n_sessions'])} sessions."), TESTED_SHORT, ""]
    for side, title in (("sell", "RETAIL NET SELLING"), ("buy", "RETAIL NET BUYING")):
        if side not in sides:
            continue
        lines.append(f"== {title} ({v['n_' + side]}) ==")
        days = "sold_days" if side == "sell" else "bought_days"
        avg = "avg_sell_t" if side == "sell" else "avg_buy_t"
        lines.append(f"{'TICKER':<7} {'NET':>9} {'% VALUE':>8} {'SOLD' if side == 'sell' else 'BOUGHT':>6} {'LAST':>9} "
                     f"{'BEFORE':>8} {'NOW':>8} {'CHG':>7} {'RET AVG':>8} {'NOW/AVG':>8}")
        for r in v[side]:
            mark = "  (Rp rule)" if r["by"] == "rupiah" else ""
            lines.append(f"{r['ticker']:<7} {r['net_t']:>9} {r['share_t']:>8} {r[days]:>3}/{r['n']:<2} {r['last_t']:>9} "
                         f"{r['px_before_t']:>8} {r['px_now_t']:>8} {r['chg_t']:>7} {r[avg]:>8} {r['vs_avg_t']:>8}{mark}")
        lines.append("")
    return lines
