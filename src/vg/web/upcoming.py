"""The "Coming up" section on the front page: what the exchange calendar and the corporate-event tables say about the next two weeks.

  * a card for each of the next trading days (holidays shown as closed days): how many stocks go ex-dividend, ex-rights or ex-stock-dividend,
    and how many dividends are paid, from the KSEI schedule (`corp_actions`, dates the market really uses);
  * the cash dividends of the next 14 days with the biggest dividend per share relative to the last close, as a description of the schedule;
  * what IDX announced in the last 5 days (buy-backs, public expose, stock splits, RUPS calls, capital increases; `corp_events`). These dates are
    the day of the announcement, not the day of the event: that date is inside each PDF, which is not read.

Nothing here is a signal or a forecast. `load()` is the only part that touches the database (SELECT only); the rest is pure and unit-tested.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from .. import tradeflow
from . import fmt, tradingcal

WINDOW_DAYS = 14          # ex-dates and payments looked at, from today
CARD_DAYS = 7             # trading days drawn as cards
YIELD_ROWS = 6
NEW_DAYS = 5              # announcements of the last N calendar days
HIGHLIGHT = ("buyback", "split", "placement", "rightsissue", "capital")      # announcement groups whose stocks are named (the others, RUPS and public expose, are only counted)
NAMED_MAX = 8
YIELD_MAX = 1.0           # a dividend above 100% of the price is read as a unit mismatch and left out of the list
_ACTION_TYPES = ("cash_dividend", "rights", "stock_dividend", "bonus")
_PLAIN = re.compile(r"\d+(?:\.\d+)?")
# The card chips: (key, long name, short name)
CHIPS = (("div", "Dividend (ex-date)", "Div"), ("rights", "Rights (ex-date)", "Rights"), ("sdiv", "Stock dividend / bonus (ex-date)", "Stock div"),
         ("pay", "Dividend paid", "Paid"))
_CHIP = {k: (long, short) for k, long, short in CHIPS}
_TYPE_CHIP = {"cash_dividend": "div", "rights": "rights", "stock_dividend": "sdiv", "bonus": "sdiv"}


def load(today: date) -> dict:
    """Rows for the front page (SELECT only). The announcements come on their own connection and are empty when `corp_events` is missing."""
    from ..db import connect

    end = today + timedelta(days=WINDOW_DAYS)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT ticker, ex_date, distribution_date, type, exercise_ratio, proceed_ratio FROM corp_actions "
                    "WHERE source = 'ksei_ca_schedule' AND " + tradingcal.listed_only() + " AND type = ANY(%s) AND ((ex_date >= %s AND ex_date <= %s) "
                    "OR (distribution_date >= %s AND distribution_date <= %s AND type = 'cash_dividend'))",
                    (list(_ACTION_TYPES), today, end, today, end))
        actions = cur.fetchall()
        tickers = sorted({r[0] for r in actions})
        closes = {}
        if tickers:
            cur.execute("SELECT DISTINCT ON (ticker) ticker, close FROM price_bars WHERE ticker = ANY(%s) AND close > 0 "
                        "ORDER BY ticker, session_date DESC", (tickers,))
            closes = {t: float(c) for t, c in cur.fetchall()}
    events: list[tuple] = []
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT announced_date, ticker, event_type FROM corp_events WHERE announced_date >= %s ORDER BY announced_at DESC",
                        (today - timedelta(days=NEW_DAYS - 1),))
            events = cur.fetchall()
    except Exception:  # noqa: BLE001
        events = []
    return {"actions": actions, "closes": closes, "events": events}


def _when(d: date, today: date) -> str:
    n = (d - today).days
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def _dps(ex_ratio, proceed_ratio) -> float | None:
    """The cash dividend per share when KSEI gives it as a bare number (the same reading as fmt.corp_detail); None otherwise."""
    detail = (proceed_ratio or ex_ratio or "").strip().replace(",", "")
    return float(detail) if _PLAIN.fullmatch(detail) else None


def build(raw: dict, today: date) -> dict:
    closed = tradeflow.non_trading_days()
    by_day: dict[date, dict[str, list[str]]] = {}
    divs: dict[tuple, float] = {}
    no_amount: set[str] = set()
    for tk, ex, pay, typ, exr, prr in raw.get("actions") or []:
        if ex and today <= ex <= today + timedelta(days=WINDOW_DAYS):
            by_day.setdefault(ex, {}).setdefault(_TYPE_CHIP.get(typ, "div"), []).append(tk)
            if typ == "cash_dividend":
                dps = _dps(exr, prr)
                if dps:
                    divs[(tk, ex)] = dps
                else:                                  # KSEI lists it with 0 or no amount (AADI/ADRO, ex Dec 2026)
                    no_amount.add(tk)
        if typ == "cash_dividend" and pay and today <= pay <= today + timedelta(days=WINDOW_DAYS):
            by_day.setdefault(pay, {}).setdefault("pay", []).append(tk)

    cards, d = [], today
    while len(cards) < CARD_DAYS and d <= today + timedelta(days=WINDOW_DAYS):
        if d.weekday() < 5:
            hol = d in closed
            chips = [{"g": k, "label": _CHIP[k][0], "short": _CHIP[k][1], "n": len(set(by_day[d][k])), "tickers": ", ".join(sorted(set(by_day[d][k]))[:6])}
                     for k, _l, _s in CHIPS if not hol and k in by_day.get(d, {})]
            cards.append({"d": d, "weekday": tradingcal.WEEKDAYS[d.weekday()], "date_t": f"{d.day} {d.strftime('%b')}", "when": _when(d, today),
                          "today": d == today, "holiday": tradingcal.HOLIDAY_NAMES.get(d, ("Exchange closed", ""))[0] if hol else None,
                          "chips": chips, "month": d.strftime("%Y-%m")})
        d += timedelta(days=1)

    ranked = []
    for (tk, ex), dps in divs.items():
        close = (raw.get("closes") or {}).get(tk)
        y = dps / close if close else None
        if y is not None and y <= YIELD_MAX:
            ranked.append({"ticker": tk, "dps_t": f"Rp {dps:,.0f}" if dps >= 10 else f"Rp {dps:g}", "yield": y, "yield_t": f"{y * 100:.1f}%",
                           "ex": ex, "ex_t": f"{tradingcal.WEEKDAYS[ex.weekday()]} {ex.day} {ex.strftime('%b')}", "when": _when(ex, today),
                           "close_t": fmt.price(close)})
    ranked.sort(key=lambda r: (-r["yield"], r["ticker"]))
    for r in ranked:
        r["w"] = max(round(r["yield"] / ranked[0]["yield"] * 100), 4) if ranked[0]["yield"] > 0 else 0
    n_div = len({k for k in divs})

    groups: dict[str, set[str]] = {}
    for _d, tk, typ in raw.get("events") or []:
        g = tradingcal.event_group(typ)
        if g and tk:
            groups.setdefault(g, set()).add(str(tk).strip())
    new = []
    for g, long, short in tradingcal.EVENT_GROUPS:
        if g == "ex" or g not in groups:
            continue
        tks = sorted(groups[g])
        named = tks[:NAMED_MAX] if g in HIGHLIGHT else []
        new.append({"g": g, "label": long, "short": short, "n": len(tks), "named": named, "more": len(tks) - len(named) if named else 0})

    nd = min((x for x in closed if x >= today and x.weekday() < 5), default=None)
    nxt = None if nd is None else {"d": nd, "weekday": tradingcal.WEEKDAYS[nd.weekday()], "date_t": f"{nd.day} {nd.strftime('%b')}",
                                    "name": tradingcal.HOLIDAY_NAMES.get(nd, ("Exchange closed", ""))[0], "when": _when(nd, today)}
    return {"cards": cards, "chips": CHIPS, "dividends": ranked[:YIELD_ROWS], "n_div": n_div, "n_div_ranked": len(ranked),
            "no_amount": sorted(no_amount - {tk for tk, _ex in divs}), "new": new,
            "new_days": NEW_DAYS, "next_closed": nxt, "month": today.strftime("%Y-%m"),
            "any": any(c["chips"] for c in cards) or bool(ranked) or bool(new), "window": WINDOW_DAYS}
