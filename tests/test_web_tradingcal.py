"""Exchange calendar screen: the day states, the month grid, the year list and the page with the database stubbed."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from vg import tradeflow
from vg.web import app as webapp
from vg.web import freshness, tradingcal

TODAY = date(2026, 11, 12)          # a Thursday


def _sessions(start=date(2026, 1, 1), end=TODAY):
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d not in tradeflow.NON_TRADING_DAYS:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_clean_accepts_a_month_and_falls_back_for_junk():
    assert tradingcal.clean({"month": "2026-03"}, TODAY)["month"] == date(2026, 3, 1)
    for junk in ("", "zz", "2026-13", "1999-01", "2026", "<script>"):
        assert tradingcal.clean({"month": junk}, TODAY)["month"] == date(2026, 11, 1), junk


def test_day_state_covers_each_case():
    closed, traded = frozenset({date(2026, 8, 17)}), {date(2026, 8, 18)}
    kw = {"closed": closed, "traded": traded, "today": TODAY, "year_loaded": True}
    assert tradingcal.day_state(date(2026, 8, 16), **kw) == "weekend"
    assert tradingcal.day_state(date(2026, 8, 17), **kw) == "holiday"
    assert tradingcal.day_state(date(2026, 8, 18), **kw) == "traded"
    assert tradingcal.day_state(date(2026, 8, 19), **kw) == "missing"          # past weekday, no session, no holiday
    assert tradingcal.day_state(date(2026, 11, 13), **kw) == "open"            # still to come
    assert tradingcal.day_state(date(2028, 3, 3), **{**kw, "year_loaded": False}) == "unknown"


def test_every_listed_closed_day_has_a_name_and_a_weekday_date():
    assert set(tradingcal.HOLIDAY_NAMES) == set(tradeflow.NON_TRADING_DAYS)
    assert all(d.weekday() < 5 for d in tradeflow.NON_TRADING_DAYS)


def test_month_grid_marks_the_holiday_and_counts_open_days():
    v = tradingcal.build_view({"traded": _sessions()}, {"month": date(2026, 8, 1)}, TODAY)
    cells = {c["d"]: c for w in v["weeks"] for c in w}
    assert cells[date(2026, 8, 17)]["state"] == "holiday" and cells[date(2026, 8, 17)]["name"] == "Independence Day"
    assert cells[date(2026, 8, 18)]["state"] == "traded" and cells[date(2026, 8, 15)]["state"] == "weekend"
    assert v["month_closed"] == 2 and v["month_open"] == 19 and v["gaps"] == []         # 21 weekdays - 17 and 25 Aug
    assert all(len(w) == 7 for w in v["weeks"]) and v["weeks"][0][0]["d"].weekday() == 0


def test_a_past_weekday_without_a_session_is_reported_as_a_gap():
    sessions = [d for d in _sessions() if d != date(2026, 9, 10)]
    v = tradingcal.build_view({"traded": sessions}, {"month": date(2026, 9, 1)}, TODAY)
    assert v["gaps"] == [date(2026, 9, 10)]


def test_next_closed_day_and_today_status():
    v = tradingcal.build_view({"traded": _sessions()}, {"month": date(2026, 11, 1)}, TODAY)
    assert v["next_closed"]["d"] == date(2026, 12, 24) and v["next_closed"]["in_days"] == 42 and v["open_today"] is True
    sat = tradingcal.build_view({"traded": []}, {"month": date(2026, 11, 1)}, date(2026, 11, 14))
    assert sat["open_today"] is False



def test_the_next_closed_day_is_counted_from_today_whatever_year_is_on_screen(monkeypatch):
    """20 Nov 2026 on the VPS: /calendar?month=2027-03 said "next closed weekday: 2027-01-01", skipping 24 Dec 2026."""
    monkeypatch.delenv("VG_EXTRA_NON_TRADING_DAYS", raising=False)
    for month in (date(2027, 3, 1), date(2025, 6, 1), date(2026, 11, 1)):
        v = tradingcal.build_view({"traded": _sessions()}, {"month": month}, TODAY)
        assert v["next_closed"]["d"] == date(2026, 12, 24) and v["next_closed"]["in_days"] == 42
        assert v["next_closed"]["name"] == "Christmas"
    late = tradingcal.build_view({"traded": []}, {"month": date(2026, 12, 1)}, date(2027, 12, 28))
    assert late["next_closed"]["d"] == date(2027, 12, 31)
    after = tradingcal.build_view({"traded": []}, {"month": date(2026, 12, 1)}, date(2028, 1, 3))
    assert after["next_closed"] is None

def test_a_year_that_is_not_loaded_is_not_guessed():
    v = tradingcal.build_view({"traded": _sessions()}, {"month": date(2028, 3, 1)}, TODAY)
    assert v["year_loaded"] is False and v["year_rows"] == [] and v["gaps"] == []
    assert {c["state"] for w in v["weeks"] for c in w if c["in_month"]} <= {"weekend", "unknown"}


@pytest.fixture()
def client(monkeypatch):
    days = [TODAY - timedelta(days=i) for i in range(30) if (TODAY - timedelta(days=i)).weekday() < 5]
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=TODAY, eod_date=TODAY, price_counts={d: 962 for d in days}, broker_counts={d: 190 for d in days}, ksei_month_end=date(2026, 9, 30)))
    monkeypatch.setattr(tradingcal, "load", lambda since: {"traded": _sessions()})
    webapp._STRIP_CACHE.clear()
    webapp._CALENDAR_CACHE.clear()
    return TestClient(webapp.app)


def test_calendar_page_shows_the_grid_the_list_and_the_legend(client):
    r = client.get("/calendar?month=2026-08")
    assert r.status_code == 200
    for needle in ("Is the exchange open today", "August 2026", "Independence Day", 'aria-label="Colour key"', "Closed weekdays in 2026", "Not investment advice"):
        assert needle in r.text, needle
    assert "None" not in r.text.split('aria-label="Closed weekdays"', 1)[1]


def test_calendar_page_for_an_unloaded_year_says_so_and_survives_junk(client):
    assert "holiday calendar is not loaded yet" in client.get("/calendar?month=2028-02").text
    assert client.get("/calendar?month=%3Cscript%3E").status_code == 200


def test_calendar_page_survives_a_dead_database(client, monkeypatch):
    def boom(since):
        raise RuntimeError("db down")
    monkeypatch.setattr(tradingcal, "load", boom)
    webapp._CALENDAR_CACHE.clear()
    r = client.get("/calendar")
    assert r.status_code == 200 and "db down" in r.text


EVENTS_RAW = {"traded": [], "actions": [(date(2026, 12, 7), "BBCA"), (date(2026, 12, 7), "TLKM"), (date(2026, 11, 30), "XXXX")],
              "events": [(date(2026, 12, 1), "MTEL", "buyback_plan"), (date(2026, 12, 1), "ELSA", "buyback_done"), (date(2026, 12, 1), "MTEL", "buyback_plan"),
                         (date(2026, 12, 2), "UNVR", "rups_call"), (date(2026, 12, 2), "WSKT", "public_expose_plan"),
                         (date(2026, 12, 3), "RDTX", "stock_split_notice"), (date(2026, 12, 3), "CBRE", "capital_increase"),
                         (date(2026, 12, 3), "ZZZZ", "mystery"), (date(2026, 11, 20), "OLD", "rups_call")]}


def test_announcement_types_map_to_calendar_groups():
    assert [tradingcal.event_group(t) for t in ("buyback_plan", "buyback_done", "public_expose_result", "rups_minutes", "stock_split_notice",
                                                "capital_increase", "private_placement", "rights_issue", "mystery", "")] == ["buyback", "buyback", "expose", "rups", "split", "capital", "placement", "rightsissue", None, None]


def test_only_the_days_of_the_month_are_grouped_by_stock_and_deduplicated():
    ev = tradingcal.day_events(EVENTS_RAW, date(2026, 12, 1))
    assert ev[date(2026, 12, 1)] == {"buyback": ["ELSA", "MTEL"]} and ev[date(2026, 12, 7)] == {"ex": ["BBCA", "TLKM"]}
    assert ev[date(2026, 12, 3)] == {"split": ["RDTX"], "capital": ["CBRE"]}              # the unknown type is not drawn
    assert date(2026, 11, 30) not in ev and date(2026, 11, 20) not in ev                 # other months stay out


def test_the_grid_cells_and_the_month_list_carry_the_events_and_say_what_the_date_means():
    v = tradingcal.build_view(EVENTS_RAW, {"month": date(2026, 12, 1)}, date(2026, 12, 2))
    cells = {c["d"]: c for w in v["weeks"] for c in w}
    assert [(e["g"], e["n"]) for e in cells[date(2026, 12, 1)]["ev"]] == [("buyback", 2)]
    assert [(e["g"], e["n"]) for e in cells[date(2026, 12, 2)]["ev"]] == [("expose", 1), ("rups", 1)] and cells[date(2026, 11, 30)]["ev"] == []
    kinds = {(r["d"], r["g"]): r["kind"] for r in v["ev_rows"]}
    assert kinds[(date(2026, 12, 7), "ex")] == "Ex-date" and kinds[(date(2026, 12, 1), "buyback")] == "Announced" and v["ev_any"]
    many = {"traded": [], "events": [(date(2026, 12, 1), f"S{i:02d}", "rups_call") for i in range(20)]}
    row = tradingcal.build_view(many, {"month": date(2026, 12, 1)}, date(2026, 12, 2))["ev_rows"][0]
    assert len(row["tickers"]) == tradingcal.TICKERS_SHOWN and row["more"] == 6 and row["n"] == 20


def test_a_month_without_events_or_a_raw_without_the_keys_still_builds():
    v = tradingcal.build_view({"traded": []}, {"month": date(2026, 12, 1)}, date(2026, 12, 2))
    assert v["ev_rows"] == [] and not v["ev_any"] and all(c["ev"] == [] for w in v["weeks"] for c in w)


def test_the_calendar_page_draws_the_chips_and_the_list_with_links(client, monkeypatch):
    monkeypatch.setattr(tradingcal, "load", lambda since: {**EVENTS_RAW, "traded": _sessions()})
    t = client.get("/calendar?month=2026-12").text
    assert 'class="evb g-buyback"' in t and 'id="month-events"' in t and 'href="/stock/MTEL"' in t and "Date means" in t
    assert "not the day of the meeting" in t
    assert '</span> <span class="evb g-' in t                  # a space between the chips, so a busy day wraps instead of spilling out of its cell
    webapp._CALENDAR_CACHE.clear()                                                        # the page caches the year's rows for minutes
    monkeypatch.setattr(tradingcal, "load", lambda since: {"traded": _sessions()})
    assert "No corporate events stored for December 2026" in client.get("/calendar?month=2026-12").text


def test_the_calendar_cells_let_their_chips_wrap_despite_the_global_nowrap_on_cells():
    from pathlib import Path
    css = Path("src/vg/web/static/css/calendar.css").read_text(encoding="utf-8")
    rule = next(line for line in css.splitlines() if line.startswith("table.cal td { height:auto"))
    assert "white-space:normal" in rule                                         # base.css: `th, td { white-space:nowrap }`
