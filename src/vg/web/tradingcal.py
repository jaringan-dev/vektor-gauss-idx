"""Exchange calendar screen (`/calendar`): which days the Indonesia Stock Exchange is open or closed.

Three facts are combined, and the page says which is which:
  * the closed weekdays the exchange announced for the year (`tradeflow.NON_TRADING_DAYS`, plus any VG_EXTRA_NON_TRADING_DAYS);
  * the days that actually traded (our own `trading_calendar`, filled by the price collector);
  * every other weekday, which is simply expected to be open.
A year that is not loaded is shown as weekdays only with a plain note, never as a guess.

`load()` is the only part that touches the database (SELECT only); everything else is pure and unit-tested.
"""

from __future__ import annotations

import calendar as _cal
from datetime import date, timedelta

from .. import tradeflow

# KSEI's corporate-action schedule covers every security KSEI holds, not only stocks traded on the exchange: crowdfunding issuers
# ("GGSGECF" = PT Generasi Sejahtera Gizi, an equity-crowdfunding issuer, shown on /market as a dividend on 3 Dec 2026), funds and
# ETFs (XCID, XISB, R-LQ45X). 272 of 4,939 rows had a code that never appears in price_bars. Every page that lists the schedule as
# market events keeps only codes the exchange has priced (one probe on idx_price_bars_ticker_date per row).
def listed_only(col: str = "corp_actions.ticker") -> str:
    """SQL condition: `col` is a code that has at least one price bar. `col` is a column name written in code, never user input.
    It must name its table: a bare `ticker` inside the subquery resolves to pb_l.ticker and the test is always true (found on the real
    database on 4 Dec 2026, before this was deployed)."""
    return f"EXISTS (SELECT 1 FROM price_bars pb_l WHERE pb_l.ticker = {col})"


# Names of the closed days, from the government's three-minister decree (national holidays and joint leave) and the exchange's own
# closed day. The DATES come from the exchange announcement in `tradeflow.NON_TRADING_DAYS`; the NAMES are added here for display only,
# so a date without a name here is still shown as closed (as "Exchange closed").
KIND_NATIONAL, KIND_JOINT, KIND_EXCHANGE = "National holiday", "Joint leave", "Exchange closed"
HOLIDAY_NAMES: dict[date, tuple[str, str]] = {
    date(2026, 1, 1): ("New Year's Day", KIND_NATIONAL),
    date(2026, 1, 16): ("Isra Mi'raj of the Prophet", KIND_NATIONAL),
    date(2026, 2, 16): ("Chinese New Year", KIND_JOINT),
    date(2026, 2, 17): ("Chinese New Year", KIND_NATIONAL),
    date(2026, 3, 18): ("Day of Silence (Nyepi)", KIND_JOINT),
    date(2026, 3, 19): ("Day of Silence (Nyepi)", KIND_NATIONAL),
    date(2026, 3, 20): ("Eid al-Fitr", KIND_NATIONAL),
    date(2026, 3, 23): ("Eid al-Fitr", KIND_JOINT),
    date(2026, 3, 24): ("Eid al-Fitr", KIND_JOINT),
    date(2026, 4, 3): ("Good Friday", KIND_NATIONAL),
    date(2026, 5, 1): ("Labour Day", KIND_NATIONAL),
    date(2026, 5, 14): ("Ascension of Jesus Christ", KIND_NATIONAL),
    date(2026, 5, 15): ("Ascension of Jesus Christ", KIND_JOINT),
    date(2026, 5, 27): ("Eid al-Adha", KIND_NATIONAL),
    date(2026, 5, 28): ("Eid al-Adha", KIND_JOINT),
    date(2026, 6, 1): ("Pancasila Day", KIND_NATIONAL),
    date(2026, 6, 16): ("Islamic New Year", KIND_NATIONAL),
    date(2026, 8, 17): ("Independence Day", KIND_NATIONAL),
    date(2026, 8, 25): ("Prophet Muhammad's birthday", KIND_NATIONAL),
    date(2026, 12, 24): ("Christmas", KIND_JOINT),
    date(2026, 12, 25): ("Christmas", KIND_NATIONAL),
    date(2026, 12, 31): ("Last day of the year", KIND_EXCHANGE),
    date(2027, 1, 1): ("New Year's Day", KIND_NATIONAL),
    date(2027, 1, 5): ("Isra Mi'raj of the Prophet", KIND_NATIONAL),
    date(2027, 2, 5): ("Chinese New Year", KIND_JOINT),
    date(2027, 3, 8): ("Day of Silence (Nyepi)", KIND_NATIONAL),
    date(2027, 3, 9): ("Eid al-Fitr", KIND_JOINT),
    date(2027, 3, 10): ("Eid al-Fitr", KIND_NATIONAL),
    date(2027, 3, 11): ("Eid al-Fitr", KIND_NATIONAL),
    date(2027, 3, 12): ("Eid al-Fitr", KIND_JOINT),
    date(2027, 3, 15): ("Eid al-Fitr", KIND_JOINT),
    date(2027, 3, 25): ("Good Friday", KIND_JOINT),
    date(2027, 3, 26): ("Good Friday", KIND_NATIONAL),
    date(2027, 5, 6): ("Ascension of Jesus Christ", KIND_NATIONAL),
    date(2027, 5, 17): ("Eid al-Adha", KIND_NATIONAL),
    date(2027, 5, 18): ("Eid al-Adha", KIND_JOINT),
    date(2027, 5, 19): ("Vesak", KIND_JOINT),
    date(2027, 5, 20): ("Vesak", KIND_NATIONAL),
    date(2027, 6, 1): ("Pancasila Day", KIND_NATIONAL),
    date(2027, 8, 17): ("Independence Day", KIND_NATIONAL),
    date(2027, 12, 24): ("Christmas", KIND_JOINT),
    date(2027, 12, 31): ("Last day of the year", KIND_EXCHANGE),
}
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# Corporate events on the month grid (2 Dec 2026). Two different kinds of date, and the page says which is which:
#   "ex"   the KSEI schedule's ex-dates (dividend, rights, stock dividend): a date the market really uses, also in the future;
#   others the day IDX published an announcement (buy-back, public expose, stock split, RUPS call, capital increase): the day it was announced,
#          NOT the day of the meeting or the event, which is only inside the PDF and is not read.
EVENT_GROUPS = (("ex", "Ex-date", "Ex"), ("buyback", "Buyback", "BB"), ("expose", "Public expose", "PE"), ("rups", "RUPS", "RUPS"),
                ("split", "Stock split", "Split"), ("placement", "Private placement", "PP"),
                ("rightsissue", "Rights issue (announced)", "RI"), ("capital", "Capital increase", "Cap"))
_GROUP_LABEL = {g: (long, short) for g, long, short in EVENT_GROUPS}
TICKERS_SHOWN = 14                 # per day and group in the list below the grid


def event_group(event_type: str) -> str | None:
    """The calendar group of an announcement type (`idx_events.classify`); None for a type the calendar does not draw."""
    t = event_type or ""
    for prefix, g in (("buyback", "buyback"), ("public_expose", "expose"), ("rups", "rups"), ("stock_split", "split"), ("private_placement", "placement"),
                      ("rights_issue", "rightsissue"), ("capital", "capital")):
        if t.startswith(prefix):
            return g
    return None


def load(since: date) -> dict:
    """The days that really traded since `since` (SELECT only)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date FROM trading_calendar WHERE session_date >= %s ORDER BY session_date", (since,))
        traded = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT ex_date, ticker FROM corp_actions WHERE ex_date >= %s AND source = 'ksei_ca_schedule' "
                    "AND type IN ('cash_dividend', 'rights', 'stock_dividend', 'bonus') AND " + listed_only(), (since,))
        actions = cur.fetchall()
    events: list[tuple] = []
    try:                                       # the announcements table comes with `vg init-db`: the calendar opens without it
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT announced_date, ticker, event_type FROM corp_events WHERE announced_date >= %s", (since,))
            events = cur.fetchall()
    except Exception:  # noqa: BLE001
        events = []
    return {"traded": traded, "actions": actions, "events": events}


def day_events(raw: dict, month: date) -> dict[date, dict[str, list[str]]]:
    """{day: {group: sorted unique tickers}} for the days of `month`, from the ex-dates and announcements in `raw`. Pure."""
    nxt = _shift(month, 1)
    out: dict[date, dict[str, set[str]]] = {}

    def add(d, g, t):
        if g and t and month <= d < nxt:
            out.setdefault(d, {}).setdefault(g, set()).add(str(t).strip())

    for d, t in raw.get("actions") or []:
        add(d, "ex", t)
    for d, t, kind in raw.get("events") or []:
        add(d, event_group(kind), t)
    return {d: {g: sorted(ts) for g, ts in gs.items()} for d, gs in out.items()}


def clean(params: dict, today: date) -> dict:
    """`month` as YYYY-MM; anything else (or a year outside 2020..2035) falls back to the current month."""
    raw = str(params.get("month", "")).strip()
    try:
        y, m = (int(x) for x in raw.split("-"))
        month = date(y, m, 1)
        if not 2020 <= y <= 2035:
            raise ValueError
    except (ValueError, TypeError):
        month = today.replace(day=1)
    return {"month": month}


def _shift(month: date, n: int) -> date:
    idx = month.year * 12 + (month.month - 1) + n
    return date(idx // 12, idx % 12 + 1, 1)


def day_state(d: date, *, closed: frozenset[date], traded: set[date], today: date, year_loaded: bool) -> str:
    """One of: weekend, holiday, traded, open (a weekday still to come, or today before data), missing (a past weekday with no
    session and no announced holiday, i.e. our data has a gap or the calendar is incomplete), unknown (year not loaded)."""
    if d.weekday() >= 5:
        return "weekend"
    if d in closed:
        return "holiday"
    if d in traded:
        return "traded"
    if d >= today:
        return "open" if year_loaded else "unknown"
    return "missing" if year_loaded else "unknown"


def build_view(raw: dict, p: dict, today: date) -> dict:
    month = p["month"]
    closed = tradeflow.non_trading_days()
    traded = set(raw["traded"])
    year_loaded = month.year in tradeflow.CALENDAR_YEARS
    first_traded = min(traded) if traded else None

    evs = day_events(raw, month)
    weeks, cur = [], month - timedelta(days=month.weekday())
    last = month.replace(day=_cal.monthrange(month.year, month.month)[1])
    while cur <= last:
        week = []
        for _ in range(7):
            st = day_state(cur, closed=closed, traded=traded, today=today, year_loaded=year_loaded)
            if first_traded and cur < first_traded and st == "missing":          # before our data starts: not a gap
                st = "unknown"
            name = HOLIDAY_NAMES.get(cur, ("Exchange closed", KIND_EXCHANGE))[0] if st == "holiday" else ""
            ev = [{"g": g, "label": _GROUP_LABEL[g][0], "short": _GROUP_LABEL[g][1], "n": len(evs[cur][g])}
                  for g, _l, _s in EVENT_GROUPS if cur.month == month.month and g in evs.get(cur, {})]
            week.append({"d": cur, "n": cur.day, "in_month": cur.month == month.month, "state": st, "name": name, "today": cur == today, "ev": ev})
            cur += timedelta(days=1)
        weeks.append(week)

    year_rows = []
    for d in sorted(x for x in closed if x.year == month.year):
        nm, kind = HOLIDAY_NAMES.get(d, ("Exchange closed", KIND_EXCHANGE))
        year_rows.append({"d": d, "weekday": WEEKDAYS[d.weekday()], "name": nm, "kind": kind, "past": d < today,
                          "in_days": (d - today).days if d >= today else None})
    # the next closed weekday from TODAY, whatever year is on screen (20 Nov 2026: viewing 2027-03 said "next: 2027-01-01" and
    # skipped 24/25/31 Dec 2026)
    nd = min((x for x in closed if x >= today and x.weekday() < 5), default=None)
    nxt = None if nd is None else {"d": nd, "weekday": WEEKDAYS[nd.weekday()], "name": HOLIDAY_NAMES.get(nd, ("Exchange closed", KIND_EXCHANGE))[0],
                                   "kind": HOLIDAY_NAMES.get(nd, ("Exchange closed", KIND_EXCHANGE))[1], "past": False, "in_days": (nd - today).days}
    open_today = today.weekday() < 5 and today not in closed
    month_closed = sum(1 for w in weeks for c in w if c["in_month"] and c["state"] == "holiday")
    month_open = sum(1 for w in weeks for c in w if c["in_month"] and c["state"] in ("traded", "open"))
    ev_rows = [{"d": d, "weekday": WEEKDAYS[d.weekday()], "g": g, "label": _GROUP_LABEL[g][0], "kind": "Ex-date" if g == "ex" else "Announced",
                "tickers": evs[d][g][:TICKERS_SHOWN], "more": max(len(evs[d][g]) - TICKERS_SHOWN, 0), "n": len(evs[d][g])}
               for d in sorted(evs) for g, _l, _s in EVENT_GROUPS if g in evs[d]]
    gaps = sorted(c["d"] for w in weeks for c in w if c["in_month"] and c["state"] == "missing")
    return {"month": month, "title": f"{_cal.month_name[month.month]} {month.year}", "weeks": weeks, "weekdays": WEEKDAYS,
            "prev": _shift(month, -1).strftime("%Y-%m"), "next": _shift(month, 1).strftime("%Y-%m"), "this": today.strftime("%Y-%m"),
            "year": month.year, "year_loaded": year_loaded, "year_rows": year_rows, "next_closed": nxt,
            "open_today": open_today, "today": today, "month_closed": month_closed, "month_open": month_open, "gaps": gaps,
            "n_traded": len(traded), "first_traded": first_traded, "ev_rows": ev_rows, "ev_groups": EVENT_GROUPS,
            "ev_any": bool(ev_rows)}
