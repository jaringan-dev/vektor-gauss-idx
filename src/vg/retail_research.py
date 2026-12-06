"""Weekly test of the retail-flow lists (`vg research-retail`): do the stocks on /retail-flow do better or worse than their peers?

Added 17 Nov 2026 after the one-off test of that day (result: no edge). The signal is the /retail-flow rule itself, built from the
constants in `web/retailflow.py`, so the page and the test cannot drift apart:

    RF-SELL   retail brokers' net over the last WINDOW exchange sessions <= -MIN_SHARE of traded value OR <= -MIN_NET_IDR
    RF-BUY    the same, >= +MIN_SHARE OR >= +MIN_NET_IDR
    both      only when the stock traded >= MIN_AVG_VALUE a session on average and has broker data on >= MIN_SESSIONS sessions

A stock-day carries the label on every day the rule holds (the list a reader sees that day). The daily retail net comes from the
complete broker table (`broker_flows_full`) where it exists, else from the top-25 ladders (`broker_levels`, the K7 history; checked
17 Nov 2026 on 4,174 liquid stock-days with both: correlation 0.9999, same sign on 99.7%). The page itself reads only the complete
table, which covers its 15 recent sessions.

The measuring is `research.py` unchanged: entry at the next session's VWAP, 5-session total return, size x liquidity leave-out
benchmark, sector + momentum adjusted, winsorized, per-signal costs, block bootstrap, two-way clustering, half-year folds, regimes,
BH q-values, and a FORWARD window from FORWARD_SINCE: 18 Nov 2026, the first session after the rule took its final form on 17 Nov
(thresholds incl. the Rp50B rule). NOT the project's VG_FORWARD_SINCE (4 Sep 2026 when this was written; 9 Nov 2026 = engine.FREEZE_SINCE on the VPS since then): the retail rule was
written with those September-November days in view, so for it they are in-sample.

Reads stored rows only (temp tables, dropped at commit): no feed call. `run` returns research.run's payload; `save_snapshot` keeps
it in `analysis_snapshot` (SNAPSHOT_NAME) for /retail-flow; `summary` is pure.
"""

from __future__ import annotations

from datetime import date

from . import research
from .sources.vektorgauss import RETAIL_BROKERS
from .web import retailflow as rf

TAGS = ("RF-SELL", "RF-BUY")
TAG_WORDS = {"RF-SELL": "retail net selling", "RF-BUY": "retail net buying"}
SCOPE_WORDS = {"all": "all stocks", "liquid": "liquid stocks"}
FORWARD_SINCE = date(2026, 11, 18)        # first session after the rule was fixed (17 Nov 2026); see the docstring
SNAPSHOT_NAME = "retail_flow_research_v1"

_RET = "ARRAY[" + ",".join(f"'{b}'" for b in sorted(RETAIL_BROKERS)) + "]"     # constants from code, never user input

SIGNALS = f"""
WITH si AS (SELECT session_date, row_number() OVER (ORDER BY session_date) AS i FROM market_breadth2),
lv AS (
  SELECT session_date, ticker,
         COALESCE(sum(val) FILTER (WHERE side = 'B' AND broker_code = ANY({_RET})), 0)
       - COALESCE(sum(val) FILTER (WHERE side = 'S' AND broker_code = ANY({_RET})), 0) AS net
  FROM broker_levels GROUP BY 1, 2),
fu AS (
  SELECT session_date, ticker,
         COALESCE(sum(buy_val) FILTER (WHERE broker_code = ANY({_RET})), 0)
       - COALESCE(sum(sell_val) FILTER (WHERE broker_code = ANY({_RET})), 0) AS net
  FROM broker_flows_full GROUP BY 1, 2),
dn AS (
  SELECT COALESCE(fu.session_date, lv.session_date) AS session_date, COALESCE(fu.ticker, lv.ticker) AS ticker,
         COALESCE(fu.net, lv.net) AS net
  FROM fu FULL JOIN lv ON lv.session_date = fu.session_date AND lv.ticker = fu.ticker),
dv AS (
  SELECT dn.session_date, dn.ticker, dn.net, r.value, si.i
  FROM dn JOIN ret2_daily r ON r.session_date = dn.session_date AND r.ticker = dn.ticker
  JOIN si ON si.session_date = dn.session_date
  WHERE r.value > 0),
w AS (
  SELECT session_date, ticker, sum(net) OVER win AS net_w, sum(value) OVER win AS val_w, count(*) OVER win AS n_w
  FROM dv WINDOW win AS (PARTITION BY ticker ORDER BY i RANGE BETWEEN {rf.WINDOW - 1} PRECEDING AND CURRENT ROW))
SELECT session_date, ticker,
       CASE WHEN net_w <= -{rf.MIN_SHARE!r} * val_w OR net_w <= -{rf.MIN_NET_IDR!r} THEN 'RF-SELL'
            WHEN net_w >= {rf.MIN_SHARE!r} * val_w OR net_w >= {rf.MIN_NET_IDR!r} THEN 'RF-BUY' END AS tag
FROM w WHERE n_w >= {rf.MIN_SESSIONS} AND val_w / n_w >= {rf.MIN_AVG_VALUE!r}
"""

# The rows research.py reads instead of the tag rows (session_date, ticker, tag, ret2_h5), like pattern_research.SOURCE.
SOURCE = f"""(
  SELECT g.session_date, g.ticker, g.tag, r.r5 AS ret2_h5
  FROM ({SIGNALS}) g JOIN ret2_daily r ON r.session_date = g.session_date AND r.ticker = g.ticker
  WHERE g.tag IS NOT NULL
)"""


def run(forward_since: date | None = FORWARD_SINCE, *, reps: int = research.REPS) -> dict:
    return research.run(forward_since, reps=reps, source=SOURCE)


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload, default=str)))


def load_snapshot():
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT payload, computed_at FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
    return (row[0], row[1]) if row else None


def _cell(e: dict | None) -> dict:
    """A measured edge as text: point estimate, 95% interval, and whether the whole interval is above / below zero."""
    if not e or e.get("point") is None:
        return {"t": "n/a", "ci": "", "c": "", "above": False, "below": False}
    lo, hi = e.get("lo"), e.get("hi")
    return {"t": f"{e['point'] * 100:+.2f}%", "ci": "" if lo is None else f"[{lo * 100:+.2f}, {hi * 100:+.2f}]",
            "c": "pos" if e["point"] > 0 else "neg" if e["point"] < 0 else "",
            "above": lo is not None and lo > 0, "below": hi is not None and hi < 0}


def summary(payload: dict | None, computed_at=None) -> dict | None:
    """Pure. The saved weekly result as rows for the page: per label and scope (all stocks / liquid stocks) the number of signals,
    the edge against matched peers, after sector + momentum, after costs, research.py's verdict, and the forward window so far.
    `edge` is True when any row shows a real edge (research.signal_exists) or a reliable shortfall (research's `avoid`)."""
    if not payload or not payload.get("results"):
        return None
    rows = []
    for tag in TAGS:
        for scope in ("all", "liquid"):
            res = payload["results"].get(scope) or {}
            r = (res.get("full") or {}).get(tag)
            if r is None:
                continue
            fwd = (res.get("forward") or {}).get(tag)
            rows.append({"tag": tag, "scope": scope, "n": r.get("n", 0), "matched": _cell(r.get("edge_neut")),
                         "fac": _cell(r.get("edge_fac")), "net": _cell(r.get("edge_net")), "verdict": r.get("strength") or "",
                         "signal": research.signal_exists(r), "avoid": bool(r.get("avoid")), "pays": research.pays(r),
                         "fwd_n": (fwd or {}).get("n", 0), "fwd_matched": _cell((fwd or {}).get("edge_neut"))})
    window = payload.get("window") or [None, None]
    # research.py's calendar starts in 2020, but the broker history (and so the first signal) starts in 2023: name the first half-year
    # that actually has signals, so the page does not claim data it does not have.
    labels = sorted(f["label"] for scope in ("all", "liquid") for tag in TAGS
                    for f in (((payload["results"].get(scope) or {}).get("full") or {}).get(tag) or {}).get("folds") or [] if f.get("n"))
    data_from = f"{labels[0][:4]} {labels[0][4:]}" if labels else window[0]
    return {"rows": rows, "edge": any(x["signal"] or x["avoid"] for x in rows), "pays": any(x["pays"] for x in rows),
            "headline": headline(rows), "window": window, "data_from": data_from,
            "forward_since": payload.get("forward_since"), "computed_at": computed_at}


def headline(rows: list[dict]) -> str:
    """One plain sentence for / and /retail-flow (22 Nov 2026): WHAT the weekly test measured, HOW BIG, and whether it pays the cost
    of a trade. Before, any statistical signal printed "a measurable difference" with no size and no cost (on 21 Nov 2026 the only
    signal was retail net selling in all stocks, +0.24% over 5 sessions after sector and momentum, -1.74% after costs). Pure."""
    if not rows:
        return "No weekly result yet."
    found = [r for r in rows if r["signal"] or r["avoid"]]
    if not found:
        return ("No edge: neither list does better or worse than similar stocks once sector and recent momentum are accounted for, "
                "and none comes near the cost of a trade.")
    parts = []
    for r in found:
        side = "did better than" if r["signal"] and not r["avoid"] else "did worse than"
        cost = "and it pays the cost of a trade" if r["pays"] else f"which does not pay the cost of a trade ({r['net']['t']} after costs)"
        parts.append(f"where {TAG_WORDS.get(r['tag'], r['tag'])} ({SCOPE_WORDS.get(r['scope'], r['scope'])}), stocks {side} similar "
                     f"stocks by {r['fac']['t']} over 5 sessions after sector and momentum controls, {cost}")
    quiet = sorted({f"{TAG_WORDS.get(r['tag'], r['tag'])} ({SCOPE_WORDS.get(r['scope'], r['scope'])})" for r in rows if r not in found})
    tail = f" No difference for {', '.join(quiet)}." if quiet else ""
    return "Measured difference: " + "; ".join(parts) + "." + tail


def status(s: dict | None) -> str:
    """The few words the boxes on / show."""
    if s is None:
        return "tested: no edge"                      # the one-off test of 17 Nov 2026 (retailflow.TESTED), before any weekly run
    rows = s.get("rows") or []
    if s.get("pays"):
        return "tested weekly: a difference that pays costs"
    if any(r["signal"] and not r["avoid"] for r in rows):
        return "tested weekly: small, below costs"
    if any(r["avoid"] for r in rows):
        return "tested weekly: reliably worse"
    return "tested weekly: no edge"


def format_text(payload: dict) -> str:
    out = []
    for scope in ("all", "liquid"):
        out.append(research.format_text(payload, scope, "full"))
        if (payload.get("results", {}).get(scope) or {}).get("forward"):
            out.append(research.format_text(payload, scope, "forward"))
    return "\n\n".join(out)
