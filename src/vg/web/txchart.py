"""Transaction chart (`/transaction-chart`, and a panel on `/stock/<ticker>`): for one stock, the running net of each GROUP of brokers over a
period, counted from zero on the first day, with the closing price underneath.

Groups, by BROKER HOUSE (the house a trade went through), never by the end client, so every group is an ESTIMATE:

    Foreign      `FOREIGN_BROKERS` (foreign institutional houses; the Korean-owned retail apps are not in it)
    Retail       `RETAIL_BROKERS` (retail-app houses)
    Zombi        `PROPRIETARY_BROKERS`: houses read as trading for their own account. EMPTY until the owner approves a list; while it is empty the
                 line is not drawn and the page says so (no code is guessed)
    Institution  every other house (local institutions, bank-backed houses, small brokers)

The four groups are exclusive and every rupiah bought is sold by someone, so on a complete day they add up to about zero.

    Sultan       NOT a group: an overlay. The `SULTAN_TOP` houses (outside Zombi) with the largest net accumulation over the period, picked from
                 THIS stock's own data after the fact. A line chosen because it ended high always ends high, so it says who accumulated, not what
                 comes next. Its houses also appear in their own group above.

COMPLETE TABLES ONLY (as `/inventory`): it reads `broker_flows_full` and counts a day only when the bought and sold value agree within 1%.
Unlike `/inventory` a day that does not qualify stays a GAP on the chart (the line breaks) and its net is not counted, instead of silently
dropping out of the axis; the page says how many days. With fewer than `COVERAGE_MIN` of the period's days complete it shows nothing.

`load()` touches the database (SELECT only); the rest is pure and unit-tested.
"""

from __future__ import annotations

from datetime import date

from ..sources.vektorgauss import FOREIGN_BROKERS, RETAIL_BROKERS
from . import charts, fmt
from .inventory import COMPLETE_TOLERANCE, COVERAGE_MIN, clean_ticker

RANGES = (("1M", 21), ("3M", 63), ("6M", 126), ("1Y", 250), ("ALL", None))
DEFAULT_RANGE = "6M"
SULTAN_TOP = 3

# Houses read as proprietary dealers ("zombi"). Deliberately empty: NeoBDM does not publish its list and no code is guessed here. A list is
# proposed to the owner from stored data first (houses with large gross turnover but a small net across many stocks), and added here once approved.
PROPRIETARY_BROKERS: frozenset[str] = frozenset()

GROUPS = (("foreign", "Foreign", "#4f7cff", False),
          ("retail", "Retail", "#e4572e", False),
          ("institution", "Institution", "#17bebb", False),
          ("zombie", "Zombi", "#a66cff", True))
SULTAN = ("sultan", "Sultan", "#c9a227", True)


def clean_range(raw: str | None) -> str:
    r = (raw or "").strip().upper()
    return r if r in dict(RANGES) else DEFAULT_RANGE


def category(code: str, proprietary: frozenset[str] | set[str] = PROPRIETARY_BROKERS) -> str:
    """The group of one broker house. Zombi first (a house in that list is not counted anywhere else), then foreign, then retail."""
    if code in proprietary:
        return "zombie"
    if code in FOREIGN_BROKERS:
        return "foreign"
    if code in RETAIL_BROKERS:
        return "retail"
    return "institution"


def _f(v) -> float:
    return 0.0 if v is None else float(v)


# The period is the stock's TRADED sessions (price_bars with volume), from the first day it has any row in the complete table, plus any
# day that has broker rows: a session with no complete table is then a visible gap, not a day that silently drops off the axis
# (audit 6 Dec 2026: brokerfull stores only complete tables, so a period read from that table alone could never contain a gap).
PERIOD_SQL = (
    "WITH first AS (SELECT min(session_date) AS f FROM broker_flows_full WHERE ticker = %(t)s), "
    "d AS (SELECT p.session_date FROM price_bars p, first WHERE p.ticker = %(t)s AND p.session_date >= first.f AND p.volume > 0 "
    "      UNION SELECT DISTINCT session_date FROM broker_flows_full WHERE ticker = %(t)s) "
    "SELECT session_date FROM d ORDER BY session_date DESC LIMIT %(n)s"
)


def load(ticker: str, rng: str, gate: bool = True) -> dict:
    """The period's traded sessions, the days whose broker table is complete, their rows, and the close of each period day.
    `gate=False` skips the COVERAGE_MIN rule: the candle-chart pane shows the days that are not complete as gaps instead of showing nothing.
    The COVERAGE_MIN rule compares complete days with the days that HAVE broker rows (as before): a session never collected for a
    thinly traded stock is a gap on the chart, it does not empty the chart."""
    from ..db import connect

    n = dict(RANGES)[rng]
    with connect() as conn, conn.cursor() as cur:
        cur.execute(PERIOD_SQL, {"t": ticker, "n": n})          # LIMIT NULL = no limit ("ALL")
        period = sorted(r[0] for r in cur.fetchall())
        complete: list = []
        stored: list = []
        if period:
            cur.execute("SELECT session_date, sum(buy_val) > 0 AND abs(sum(buy_val) - sum(sell_val)) <= "
                        f"{COMPLETE_TOLERANCE} * sum(buy_val) FROM broker_flows_full WHERE ticker = %s AND session_date = ANY(%s) "
                        "GROUP BY session_date ORDER BY session_date", (ticker, period))
            got = cur.fetchall()
            stored = [d for d, _ok in got]
            complete = [d for d, ok in got if ok]
        if gate and complete and len(complete) < COVERAGE_MIN * len(stored):
            complete = []                                         # a few quiet days must not stand for the period
        rows: list[tuple] = []
        closes: dict = {}
        if complete:
            cur.execute("SELECT session_date, broker_code, side_flag, buy_val, sell_val, buy_vol, sell_vol FROM broker_flows_full "
                        "WHERE ticker = %s AND session_date = ANY(%s)", (ticker, complete))
            rows = cur.fetchall()
            cur.execute("SELECT session_date, close FROM price_bars WHERE ticker = %s AND session_date = ANY(%s)", (ticker, period))
            closes = {d: (None if c is None else float(c)) for d, c in cur.fetchall()}
    return {"period": period, "complete": complete, "rows": rows, "closes": closes, "n_stored": len(stored)}


def cumulate(nets: list[float], present: list[bool]) -> list[float | None]:
    """Running sum from zero. A day that is not `present` is a gap (None): its net is not counted and the line breaks there."""
    out: list[float | None] = []
    run = 0.0
    for v, ok in zip(nets, present):
        if not ok:
            out.append(None)
            continue
        run += v
        out.append(run)
    return out


def sultans(per_code: dict[str, list[float]], proprietary: frozenset[str] | set[str] = PROPRIETARY_BROKERS, top: int = SULTAN_TOP) -> list[str]:
    """The `top` houses outside Zombi whose net over the whole period is largest and positive (ties by code, so the pick is stable)."""
    total = {c: sum(v) for c, v in per_code.items() if c not in proprietary}
    return [c for c in sorted((c for c, t in total.items() if t > 0), key=lambda c: (-total[c], c))[:top]]


def daily_nets(days: list[date], complete: set[date], rows: list[tuple], proprietary: frozenset[str] | set[str] = PROPRIETARY_BROKERS) -> dict:
    """{"present": [bool per day], "per_code": {code: net per day}, "groups": {key: net per day}, "traded": value}: the DAILY net (rupiah bought minus
    sold), not yet running. `days` is the whole period; rows of days outside `complete` are ignored (their nets stay 0 and `present` is False)."""
    index = {d: i for i, d in enumerate(days)}
    present = [d in complete for d in days]
    per_code: dict[str, list[float]] = {}
    traded = 0.0
    for d, code, _flag, bval, sval, *_rest in rows:
        i = index.get(d)
        if i is None or not present[i]:
            continue
        per_code.setdefault(code, [0.0] * len(days))[i] += _f(bval) - _f(sval)
        traded += _f(bval)
    groups = {key: [0.0] * len(days) for key, *_r in GROUPS}
    for code, nets in per_code.items():
        g = groups[category(code, proprietary)]
        for i, v in enumerate(nets):
            g[i] += v
    return {"present": present, "per_code": per_code, "groups": groups, "traded": traded}


def build_series(days: list[date], complete: set[date], rows: list[tuple], proprietary: frozenset[str] | set[str] = PROPRIETARY_BROKERS) -> dict:
    """{"groups": {key: running net per day}, "sultan": running net per day, "sultan_codes": [...], "per_code": {code: total net}, "traded": value}.
    `days` is the whole period; rows of days outside `complete` are ignored."""
    d = daily_nets(days, complete, rows, proprietary)
    per_code, present = d["per_code"], d["present"]
    picks = sultans(per_code, proprietary)
    sultan_daily = [sum(per_code[c][i] for c in picks) for i in range(len(days))]
    return {"groups": {k: cumulate(v, present) for k, v in d["groups"].items()}, "sultan": cumulate(sultan_daily, present),
            "sultan_codes": picks, "per_code": {c: sum(v) for c, v in per_code.items()}, "traded": d["traded"]}


SULTAN_POOL = 8        # the pane ranks the Sultan houses inside the visible window, among this many biggest accumulators of the stored period


def pane_series(raw: dict, proprietary: frozenset[str] | set[str] | None = None) -> dict | None:
    """What the candle-chart pane draws, DAILY (the browser adds it up from the first visible day, so the baseline follows the range buttons):
    {"rows": [{"time", "foreign", "retail", "institution", ("zombie")}], "sultan_pool": {code: [net per day]}, "zombie_defined": bool}.
    A day without a complete table has None for every group and 0 for every house (a gap, not a zero day). None with fewer than 5 complete days."""
    prop = PROPRIETARY_BROKERS if proprietary is None else proprietary
    period, complete = raw.get("period") or [], raw.get("complete") or []
    if len(complete) < 5:
        return None
    d = daily_nets(list(period), set(complete), raw.get("rows") or [], prop)
    keys = [k for k, *_r in GROUPS if k != "zombie" or prop]
    rows = []
    for i, day in enumerate(period):
        row = {"time": day.isoformat()}
        for k in keys:
            row[k] = d["groups"][k][i] if d["present"][i] else None
        rows.append(row)
    pool = {c: d["per_code"][c] for c in sultans(d["per_code"], prop, SULTAN_POOL)}
    return {"rows": rows, "sultan_pool": pool, "zombie_defined": bool(prop)}


def _last(vals: list[float | None]) -> float:
    return next((v for v in reversed(vals) if v is not None), 0.0)


def build_view(raw: dict, ticker: str, rng: str, *, proprietary: frozenset[str] | set[str] | None = None, uid: str = "tx") -> dict:
    prop = PROPRIETARY_BROKERS if proprietary is None else proprietary
    period, complete = raw.get("period") or [], raw.get("complete") or []
    has_prop = bool(prop)
    view = {"ticker": ticker, "range": rng, "ranges": [{"key": k, "n": n, "on": k == rng} for k, n in RANGES], "n_all": len(period),
            "n_days": len(complete), "n_gap": len(period) - len(complete), "has_data": bool(complete),
            "incomplete": not complete and bool(period), "zombie_defined": has_prop, "requested": dict(RANGES).get(rng),
            "first": period[0] if period else None, "last": period[-1] if period else None,
            "chart": None, "chart_m": None, "lwc": None, "table": [], "sultan_table": [], "short": 0 < len(complete) < 5}
    if not complete:
        return view
    days = list(period)
    s = build_series(days, set(complete), raw.get("rows") or [], prop)
    closes = [raw.get("closes", {}).get(d) for d in days]
    lines = [{"code": label, "color": color, "dash": dash, "vals": s["groups"][key]}
             for key, label, color, dash in GROUPS if key != "zombie" or has_prop]
    lines.append({"code": SULTAN[1], "color": SULTAN[2], "dash": SULTAN[3], "vals": s["sultan"]})
    view["chart"] = charts.category_chart(days, lines, closes, uid=uid)
    view["chart_m"] = charts.category_chart(days, lines, closes, width=charts.W_MOBILE, uid=uid + "-m", tips=False)
    traded = s["traded"]
    for ln in lines:
        net = _last(ln["vals"])
        view["table"].append({"label": ln["code"], "color": ln["color"], "dash": ln["dash"], "net": fmt.idr(net), "cls": fmt.signcls(net),
                              "share": fmt.pct_plain(net / traded, 1) if traded > 0 else "n/a"})
    for c in s["sultan_codes"]:
        net = s["per_code"][c]
        view["sultan_table"].append({"code": c, "group": dict((k, lb) for k, lb, *_r in GROUPS)[category(c, prop)], "net": fmt.idr(net),
                                     "cls": fmt.signcls(net)})
    view["lwc"] = {"unit": "value", "days": [d.isoformat() for d in days], "closes": closes,
                   "lines": [{"code": ln["code"], "kind": "line", "color": ln["color"], "dash": ln["dash"], "vals": ln["vals"]} for ln in lines]} \
        if view["chart"] else None
    view["partial"] = bool(view["requested"]) and len(period) < 0.9 * view["requested"]
    return view
