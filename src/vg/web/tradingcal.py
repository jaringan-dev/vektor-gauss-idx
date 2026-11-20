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


def load(since: date) -> dict:
    """The days that really traded since `since` (SELECT only)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date FROM trading_calendar WHERE session_date >= %s ORDER BY session_date", (since,))
        traded = [r[0] for r in cur.fetchall()]
    return {"traded": traded}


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

    weeks, cur = [], month - timedelta(days=month.weekday())
    last = month.replace(day=_cal.monthrange(month.year, month.month)[1])
    while cur <= last:
        week = []
        for _ in range(7):
            st = day_state(cur, closed=closed, traded=traded, today=today, year_loaded=year_loaded)
            if first_traded and cur < first_traded and st == "missing":          # before our data starts: not a gap
                st = "unknown"
            name = HOLIDAY_NAMES.get(cur, ("Exchange closed", KIND_EXCHANGE))[0] if st == "holiday" else ""
            week.append({"d": cur, "n": cur.day, "in_month": cur.month == month.month, "state": st, "name": name, "today": cur == today})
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
    gaps = sorted(c["d"] for w in weeks for c in w if c["in_month"] and c["state"] == "missing")
    return {"month": month, "title": f"{_cal.month_name[month.month]} {month.year}", "weeks": weeks, "weekdays": WEEKDAYS,
            "prev": _shift(month, -1).strftime("%Y-%m"), "next": _shift(month, 1).strftime("%Y-%m"), "this": today.strftime("%Y-%m"),
            "year": month.year, "year_loaded": year_loaded, "year_rows": year_rows, "next_closed": nxt,
            "open_today": open_today, "today": today, "month_closed": month_closed, "month_open": month_open, "gaps": gaps,
            "n_traded": len(traded), "first_traded": first_traded}
