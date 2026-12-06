"""Broker inventory (`/inventory`): for one stock, the running net position of the five biggest net-buying and five biggest net-selling brokers
over a chosen period (2 weeks ... 1 year), counted from zero on the first day, with the daily price candles underneath (6 Dec 2026; before: a close
line). A session without an open price gets no candle: an open is never made up (same rule as chartapi). Prices are as stored, not split-adjusted, like
the broker lots above them.

A broker's "inventory" here is the sum of its daily net (bought minus sold) in the period - what it accumulated or gave up while we watched,
not its absolute holding (no data source reports that). It is summed from the complete broker table (`broker_flows_full`), so it needs broker data
for that stock; the page says when there is none.

COMPLETE TABLES ONLY. It reads `broker_flows_full` (every broker that traded, from `vg collect-broker-full`), not `broker_flows`, which keeps just
the 20 biggest NET BUYERS of each stock each day: no net seller, so a running net from it would be inflated. A day counts only when its table is
complete (bought and sold value agree within 1%). The page says how many days it had to leave out and shows nothing when
no day qualifies. Unless at least 80% of the period's days qualify it shows nothing either: the tables that are complete are almost only the quiet days
of thinly traded stocks (fewer than 20 brokers touched them), and a running net over those alone would misrepresent the period.

`load()` touches the database (SELECT only); the rest is pure and unit-tested.
"""

from __future__ import annotations

import re
from datetime import date

from ..sources.vektorgauss import FOREIGN_BROKERS
from . import charts, fmt

RANGES = (("2W", 10), ("1M", 21), ("3M", 63), ("6M", 126), ("YTD", None), ("1Y", 250))
DEFAULT_RANGE = "3M"
UNITS = (("value", "Value"), ("lot", "Lot"))
INVESTORS = (("all", "All"), ("domestic", "Domestic brokers"), ("foreign", "Foreign brokers"))
TOP = 5
COMPLETE_TOLERANCE = 0.01
COVERAGE_MIN = 0.8               # share of the period's days that must have a complete table; fewer and the running net would only reflect the quiet days
STEADY_SIDE = 0.7                # "steady": on the side of its period net on at least this share of the sessions it traded the stock ...
STEADY_PRESENCE = 0.6            # ... and it traded on at least this share of the sessions on the chart (owner's choice, 6 Dec 2026)
DEFAULT_TICKER = "BBCA"
_CODE = re.compile(r"^[A-Z0-9]{4}$")
_FLAG = {"domestic": "D", "foreign": "F"}


def _side(code: str) -> str:
    """'F' for a house in the shared FOREIGN_BROKERS list, else 'D': the same definition as the transaction chart, Broker map and /ranking
    (audit 6 Dec 2026: this page used the side_flag stored on each row)."""
    return "F" if code in FOREIGN_BROKERS else "D"


def clean_ticker(raw: str | None) -> str:
    t = (raw or "").strip().upper()
    return t if _CODE.match(t) else DEFAULT_TICKER


def clean_range(raw: str | None) -> str:
    r = (raw or "").strip().upper()
    return r if r in dict(RANGES) else DEFAULT_RANGE


def clean_unit(raw: str | None) -> str:
    return raw if raw in dict(UNITS) else "value"


def clean_investor(raw: str | None) -> str:
    return raw if raw in dict(INVESTORS) else "all"


def _f(v) -> float:
    return 0.0 if v is None else float(v)


def load(ticker: str, rng: str) -> dict:
    """The stock's broker rows for the complete days of the range, the open/high/low/close of each of those sessions, and the period's traded sessions.

    The period is the stock's traded sessions (txchart.PERIOD_SQL, audit 6 Dec 2026), so a session without a complete broker table is
    counted (`n_gap`) and named on the page instead of silently dropping off. The COVERAGE_MIN rule still compares complete days with
    the days that HAVE broker rows: a session never collected for a thinly traded stock does not empty the chart."""
    from ..db import connect
    from .txchart import PERIOD_SQL

    n = dict(RANGES)[rng]
    with connect() as conn, conn.cursor() as cur:
        cur.execute(PERIOD_SQL, {"t": ticker, "n": n})
        period = sorted(r[0] for r in cur.fetchall())
        if rng == "YTD" and period:
            period = [d for d in period if d >= date(period[-1].year, 1, 1)]
        days: list = []
        stored: list = []
        if period:
            cur.execute("SELECT session_date, sum(buy_val) > 0 AND abs(sum(buy_val) - sum(sell_val)) <= "
                        f"{COMPLETE_TOLERANCE} * sum(buy_val) FROM broker_flows_full WHERE ticker = %s AND session_date = ANY(%s) "
                        "GROUP BY session_date ORDER BY session_date", (ticker, period))
            got = cur.fetchall()
            stored = [d for d, _ok in got]
            days = [d for d, ok in got if ok]
        n_stored = len(stored)
        if days and len(days) < COVERAGE_MIN * n_stored:
            days = []                                                 # a few quiet days must not stand for the period: show nothing
        rows: list[tuple] = []
        closes: dict = {}
        bars: dict = {}
        if days:
            cur.execute("SELECT session_date, broker_code, side_flag, buy_val, sell_val, buy_vol, sell_vol FROM broker_flows_full "
                        "WHERE ticker = %s AND session_date = ANY(%s)", (ticker, days))
            rows = cur.fetchall()
            cur.execute("SELECT session_date, open, high, low, close FROM price_bars WHERE ticker = %s AND session_date = ANY(%s)", (ticker, days))
            for d, o, h, lo, c in cur.fetchall():
                closes[d] = None if c is None else float(c)
                bars[d] = tuple(None if v is None else float(v) for v in (o, h, lo, c))
    return {"days": days, "rows": rows, "closes": closes, "bars": bars, "n_all": n_stored, "n_period": len(period)}


def candle(bar: tuple | None) -> dict | None:
    """(open, high, low, close) -> the candle the charts draw, or None when the session has no open, high, low or close
    (never an open borrowed from the close)."""
    if not bar:
        return None
    o, h, lo, c = bar
    if not o or not h or not lo or not c:
        return None
    return {"open": o, "high": max(h, o, c), "low": min(lo, o, c), "close": c}


def running(days: list[date], rows: list[tuple], *, unit: str, investor: str) -> dict[str, dict]:
    """{broker: {"side": 'F'|'D'|None, "vals": running net per day}} - a day the broker did not trade adds nothing."""
    want = _FLAG.get(investor)
    index = {d: i for i, d in enumerate(days)}
    daily: dict[str, list[float]] = {}
    side: dict[str, str | None] = {}
    for d, code, _stored_flag, bval, sval, bvol, svol in rows:
        flag = _side(code)
        if want and flag != want:
            continue
        i = index.get(d)
        if i is None:
            continue
        net = (_f(bval) - _f(sval)) if unit == "value" else (_f(bvol) - _f(svol)) / charts.SHARES_PER_LOT
        daily.setdefault(code, [0.0] * len(days))[i] += net
        side[code] = flag
    traded: dict[str, set] = {}
    for d, code, _stored_flag, *_r in rows:
        flag = _side(code)
        if (not want or flag == want) and d in index:
            traded.setdefault(code, set()).add(index[d])
    out = {}
    for code, nets in daily.items():
        run, vals = 0.0, []
        for v in nets:
            run += v
            vals.append(run)
        days = traded.get(code, set())
        out[code] = {"side": side.get(code), "vals": vals, "days": len(days),
                     "days_up": sum(1 for i in days if nets[i] > 0), "days_down": sum(1 for i in days if nets[i] < 0),
                     "peak": max(vals) if vals else 0.0, "trough": min(vals) if vals else 0.0}
    return out


def pick(series: dict[str, dict], top: int = TOP) -> tuple[list[str], list[str]]:
    """The `top` biggest net buyers (final position above zero, largest first) and net sellers (below zero, most negative first)."""
    final = {c: s["vals"][-1] for c, s in series.items() if s["vals"]}
    buyers = sorted((c for c, v in final.items() if v > 0), key=lambda c: (-final[c], c))[:top]
    sellers = sorted((c for c, v in final.items() if v < 0), key=lambda c: (final[c], c))[:top]
    return buyers, sellers


def steady(on_side: int, traded: int, n_days: int) -> bool:
    """A broker that kept to one side: on its period side on >= STEADY_SIDE of the sessions it traded, and present on >= STEADY_PRESENCE of the
    sessions on the chart, so a house that showed up a handful of times is not marked. Descriptive only: it says nothing about the price after."""
    return n_days > 0 and traded >= STEADY_PRESENCE * n_days and on_side >= STEADY_SIDE * traded


def _money(v: float, unit: str) -> str:
    return fmt.idr(v) if unit == "value" else f"{v:+,.0f}"


def build_view(raw: dict, ticker: str, rng: str, unit: str, investor: str) -> dict:
    days = raw.get("days") or []
    series = running(days, raw.get("rows") or [], unit=unit, investor=investor) if days else {}
    buyers, sellers = pick(series)
    lines = []
    for i, code in enumerate(buyers):
        lines.append({"code": code, "kind": "buy", "color": charts.INV_COLORS[i], "vals": series[code]["vals"]})
    for j, code in enumerate(sellers):
        lines.append({"code": code, "kind": "sell", "color": charts.INV_COLORS[TOP + j], "vals": series[code]["vals"]})
    for ln in lines:
        sr = series[ln["code"]]
        ln["steady"] = steady(sr["days_up"] if ln["kind"] == "buy" else sr["days_down"], sr["days"], len(days))
    closes = [raw.get("closes", {}).get(d) for d in days]
    ohlc = [candle(raw.get("bars", {}).get(d)) for d in days]
    chart = charts.inventory_chart(days, lines, closes, unit=unit, uid="inv", ohlc=ohlc)
    chart_m = charts.inventory_chart(days, lines, closes, unit=unit, width=charts.W_MOBILE, uid="inv-m", tips=False, ohlc=ohlc)
    flag = {"F": "Foreign", "D": "Domestic"}
    table = []
    for ln in lines:
        sr = series[ln["code"]]
        buy = ln["kind"] == "buy"
        on_side = sr["days_up"] if buy else sr["days_down"]
        table.append({"code": ln["code"], "kind": "Net buyer" if buy else "Net seller", "dash": not buy, "steady": ln["steady"],
                      "color": ln["color"], "side": flag.get(sr["side"], "?"), "net": _money(ln["vals"][-1], unit),
                      "cls": fmt.signcls(ln["vals"][-1]),
                      # on how many of the sessions it traded the stock it was on the side of its period net (steady vs one big day)
                      "days": f"{on_side}/{sr['days']}" if sr["days"] else "n/a",
                      # the furthest the running position got on that side (a seller that first bought shows how much it gave back)
                      "extreme": _money(sr["peak"] if buy else sr["trough"], unit)})
    lwc = {"unit": unit, "days": [d.isoformat() for d in days], "closes": closes, "ohlc": ohlc,
           "lines": [{"code": ln["code"], "kind": ln["kind"], "color": ln["color"], "dash": ln["kind"] == "sell", "steady": ln["steady"],
                      "vals": ln["vals"]} for ln in lines]} if chart else None
    return {
        "lwc": lwc, "ticker": ticker, "range": rng, "unit": unit, "investor": investor,
        "ranges": [{"key": k, "on": k == rng} for k, _n in RANGES], "units": [{"key": k, "label": lb, "on": k == unit} for k, lb in UNITS],
        "investors": [{"key": k, "label": lb, "on": k == investor} for k, lb in INVESTORS],
        "n_all": raw.get("n_all", 0), "incomplete": not days and bool(raw.get("n_all")),
        # traded sessions of the period without a complete table: they are not on the chart and add nothing to the running position
        "n_period": raw.get("n_period", len(days)), "n_gap": max(raw.get("n_period", len(days)) - len(days), 0) if days else 0,
        "has_data": bool(days), "n_days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
        "requested": dict(RANGES).get(rng), "partial": bool(dict(RANGES).get(rng)) and 0 < len(days) < 0.9 * dict(RANGES)[rng],
        "short": 0 < len(days) < 5, "chart": chart, "chart_m": chart_m, "table": table, "n_brokers": len(series),
        "unit_word": "rupiah" if unit == "value" else "lots", "n_steady": sum(1 for ln in lines if ln["steady"]),
        "steady_side": round(STEADY_SIDE * 100), "steady_presence": round(STEADY_PRESENCE * 100),
    }
