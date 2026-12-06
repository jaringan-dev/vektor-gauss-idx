"""Market screen (also served at /today since 5 Dec 2026): breadth, the session numbers, the user's stocks, the leaders, the session's foreign
flow, the session's events apart from the other recent ones, the de-duplicated corporate actions, and the page with the database stubbed."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from vg.web import app as webapp
from vg.web import freshness, market

DAY = date(2026, 11, 12)


def _row(tk, close, prev, value=9e9):
    return {"ticker": tk, "close": close, "prev": prev, "volume": 1e6, "value": value, "frequency": 100.0, "nonreg_volume": 0.0,
            "nonreg_value": 0.0, "nonreg_frequency": 0.0, "listed_shares": 1e9}


def _raw(rows=None):
    return {"session": DAY, "rows": rows if rows is not None else [_row("AAAA", 110, 100), _row("BBBB", 95, 100), _row("CCCC", 100, 100), _row("DDDD", 105, 100, value=1e8)],
            "composite": [(DAY, 9000.0), (DAY - timedelta(days=1), 8900.0)],
            "filings": [("AAAA", DAY, "Laporan Kepemilikan", "Fund X")], "halts": [("BBBB", DAY, "Penghentian sementara", True), ("BBBB", DAY, "Pencabutan", False)],
            "upcoming": [("AAAA", date(2026, 11, 20), "cash_dividend", "Rp10"), ("AAAA", date(2026, 11, 20), "cash_dividend", "Rp10"), ("CCCC", date(2026, 11, 25), "rights", "5 : 1")],
            "recent": [("BBBB", date(2026, 11, 2), "stock_split", None)],
            "hsc": [("CCCC", "ADD", datetime(2026, 11, 10, 9, 0), "x")],
            # load() also asks for the events dated on the session: a session-dated row is in both lists, as in the database
            "filings_on": [("AAAA", DAY, "Laporan Kepemilikan", "Fund X")],
            "halts_on": [("BBBB", DAY, "Penghentian sementara", True), ("BBBB", DAY, "Pencabutan", False)], "hsc_on": []}


def test_breadth_counts_only_stocks_that_traded():
    b = market.breadth(_raw()["rows"])
    assert (b["up"], b["down"], b["flat"], b["n"]) == (2, 1, 1, 4) and b["total_value"] == pytest.approx(27.1e9)
    assert b["up_share"] == 0.5
    assert market.breadth([{"ticker": "X", "close": 5, "prev": 4, "value": 0}])["n"] == 0 and market.breadth([])["up_share"] is None


def test_the_view_has_actions_without_duplicates_and_no_leaders():
    v = market.build_view(_raw())
    assert v["comp"]["last"] == 9000.0 and v["comp"]["chg"]["t"] == "+1.12%"
    # 6 Dec 2026 (owner): gainers/losers are the home page's Top movers cards (same liquid rule, tests/test_web_movers.py); not repeated here.
    assert "leaders" not in v
    assert [(r["ticker"], r["kind"]) for r in v["upcoming"]] == [("AAAA", "Cash dividend"), ("CCCC", "Rights issue")]
    assert v["recent"][0]["kind"] == "Stock split" and v["recent"][0]["ratio"] == "—" and v["hsc"][0]["date"] == date(2026, 11, 10)


def test_no_session_gives_an_empty_view_and_a_missing_previous_close_is_not_guessed():
    assert market.build_view({"session": None, "rows": []}) == {"empty": True}
    raw = _raw()
    raw["composite"] = [(DAY, 9000.0)]
    assert market.build_view(raw)["comp"]["chg"]["t"] == "n/a"
    raw["composite"] = []
    assert market.build_view(raw)["comp"] is None


@pytest.fixture()
def client(monkeypatch):
    days = [DAY - timedelta(days=i) for i in range(30) if (DAY - timedelta(days=i)).weekday() < 5]
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=DAY, eod_date=DAY, price_counts={d: 962 for d in days}, broker_counts={d: 190 for d in days}, ksei_month_end=date(2026, 9, 30)))
    monkeypatch.setattr(market, "load", lambda watch=(): _raw())
    monkeypatch.setattr(webapp.watchlistmod, "load", lambda: [])          # the user's list is a table: never the real one in a test
    webapp._STRIP_CACHE.clear()
    webapp._MARKET_CACHE.clear()
    return TestClient(webapp.app)


def test_market_page_shows_the_summary_and_the_feeds_and_points_to_top_movers(client):
    r = client.get("/market")
    assert r.status_code == 200
    for needle in ("What happened in the market on 2026-11-12?", "2 rose", "1 fell", 'aria-label="Upcoming corporate actions"',
                   'aria-label="Latest ownership filings"', "(follow-up)", "Added to the list", "New listings (IPOs) are not shown", "Not investment advice"):
        assert needle in r.text, needle
    main = r.text.split('<main id="main"', 1)[1].split("</main>", 1)[0]
    # 6 Dec 2026 (owner): the leaders panel repeated the home page's Top movers; the page links there instead.
    for gone in ("Leaders of the session", 'aria-label="Top gainers"', 'aria-label="Top losers"', 'aria-label="Most traded value"'):
        assert gone not in main, gone
    assert 'href="/movers"' in main and 'href="/#top-movers"' in main


def test_market_page_says_so_when_a_feed_is_empty_and_survives_a_dead_database(client, monkeypatch):
    raw = _raw()
    raw.update(filings=[], halts=[], upcoming=[], recent=[], hsc=[], filings_on=[], halts_on=[], hsc_on=[])
    monkeypatch.setattr(market, "load", lambda watch=(): raw)
    webapp._MARKET_CACHE.clear()
    t = client.get("/market").text
    assert "No filings collected yet." in t and "No upcoming corporate action in our data." in t and "No HSC changes collected yet." in t

    def boom(watch=()):
        raise RuntimeError("db down")
    monkeypatch.setattr(market, "load", boom)
    webapp._MARKET_CACHE.clear()
    r = client.get("/market")
    assert r.status_code == 200 and "db down" in r.text


def test_a_cash_dividend_shows_its_rupiah_amount_not_the_exercise_ratio():
    rows = [("MIDI", date(2026, 11, 13), "cash_dividend", "1", "3.8"), ("MIDI", date(2026, 11, 13), "cash_dividend", "1", "3.8"),
            ("CCCC", date(2026, 11, 25), "rights", "5 : 1", None), ("BBBB", date(2026, 11, 2), "stock_split", None, None)]
    out = market._dedupe(rows, 10)
    assert [(r["ticker"], r["ratio"]) for r in out] == [("MIDI", "Rp 3.8 per share"), ("CCCC", "5 : 1"), ("BBBB", "—")]


_IDLE = [("LATE", date(2026, 11, 5), 15, date(2026, 10, 19), False),     # reopened, then silent again
         ("HLTD", date(2026, 10, 15), 30, date(2026, 10, 16), True),
         ("NONE", date(2026, 6, 30), 105, None, None),
         ("SHRT", date(2026, 11, 6), 4, None, None),                       # only 4 sessions: below the threshold
         ("OLDD", None, 0, None, None)]                                    # no trade at all in the window


def test_idle_view_lists_only_long_silent_stocks_and_counts_the_older_ones():
    v = market.idle_view(_IDLE)
    assert [(r["ticker"], r["idle"], r["notice"]) for r in v["rows"]] == [
        ("LATE", 15, "Reopening notice 2026-10-19"), ("HLTD", 30, "Halt notice 2026-10-16"), ("NONE", 105, "No notice in our data")]
    assert v["older"] == 1 and v["more"] == 0 and v["min"] == 5
    assert market.idle_view([]) == {"min": 5, "rows": [], "more": 0, "older": 0}


def test_idle_view_caps_the_table_and_says_how_many_are_left(monkeypatch):
    monkeypatch.setattr(market, "IDLE_SHOWN", 2)
    assert market.idle_view(_IDLE)["more"] == 1 and len(market.idle_view(_IDLE)["rows"]) == 2


def test_market_page_shows_the_silent_stocks_labelled_as_an_estimate(client, monkeypatch):
    raw = _raw()
    raw["idle"] = _IDLE
    monkeypatch.setattr(market, "load", lambda watch=(): raw)
    webapp._MARKET_CACHE.clear()
    t = client.get("/market").text
    sec = t.split('aria-label="Stocks without trading"', 1)[1].split("Sources:", 1)[0]
    assert "estimate, not tested" in t and "not the exchange's list of suspended stocks" in sec
    assert "Halt notice 2026-10-16" in sec and "Reopening notice 2026-10-19" in sec and "SHRT" not in sec and "1 further stocks" in sec
    raw["idle"] = []
    webapp._MARKET_CACHE.clear()
    assert "No stock in this state." in client.get("/market").text


def test_market_page_says_which_day_the_index_close_belongs_to_when_the_index_feed_is_late(client, monkeypatch):
    raw = _raw()
    raw["composite"] = [(DAY - timedelta(days=1), 8900.0), (DAY - timedelta(days=2), 9000.0)]       # 3 Dec 2026: collect_index blocked
    monkeypatch.setattr(market, "load", lambda watch=(): raw)
    webapp._MARKET_CACHE.clear()
    t = client.get("/market").text
    assert "The index data for 2026-11-12 has not arrived yet" in t and "on 2026-11-11" in t and "The Jakarta Composite closed at" not in t
    assert "The Jakarta Composite closed at" in (monkeypatch.setattr(market, "load", lambda watch=(): _raw()), webapp._MARKET_CACHE.clear(), client.get("/market").text)[2]


# ---- 5 Dec 2026: the Today page merged into /market ---------------------------------------------------------------------------------

from decimal import Decimal  # noqa: E402

from vg.web import today  # noqa: E402


def _flow(tk, d0, w1, close=1000, prev=990, value=20e9, quad="AKUMULASI", n=1):
    """One row of today.session_lists: (ticker, close, prev, value, nff_d0, nff_w1, quadrant, consistency, lo, hi, n_tags)."""
    D = Decimal
    return (tk, D(close), D(prev), D(value), D(d0), D(w1), quad, 5, None, None, n)


def _summary():
    return {"ihsg": (Decimal(9000), Decimal(8900)), "breadth": (2, 1, 1, Decimal(27.1e9)), "foreign": (Decimal(-5e9), Decimal(-4e9)),
            "ihsg_hist": [], "value_hist": [], "foreign_5d": None}


def _full_raw():
    raw = _raw()
    # TINY bought the most on the session but sold over the 5 sessions before; WEEK is the other way round. The session decides the order.
    raw.update(summary=_summary(), lists={"watch": [_flow("BBCA", -24e9, 486e9)],
                                          "inflow": [_flow("TINY", 80e9, -300e9), _flow("WEEK", 10e9, 900e9)],
                                          "outflow": [_flow("DUMP", -50e9, 20e9)]})
    return raw


class _ListCur:
    """Records the SQL of today.session_lists and answers each query with the rows the database would give for it."""

    def __init__(self):
        self.sql = []

    def execute(self, sql, params=None):
        self.sql.append((sql, params))

    def fetchall(self):
        sql = self.sql[-1][0]
        if "ANY(%s)" in sql:
            return [_flow("TLKM", 1e9, 2e9), _flow("BBCA", -2e9, 5e9)]
        return [_flow("UPPP", 9e9, -1e9)] if "nff_d0 >" in sql else [_flow("DOWN", -9e9, 1e9)]


def test_the_foreign_lists_are_ranked_by_the_session_itself_and_keep_each_side_apart():
    cur = _ListCur()
    out = today.session_lists(cur, DAY, ["BBCA", "TLKM", "ZZZZ"])
    assert [r[0] for r in out["watch"]] == ["BBCA", "TLKM"]                          # the user's order; a stock with no row is left out
    inflow_sql, outflow_sql = cur.sql[1][0], cur.sql[2][0]
    assert "ORDER BY sc.nff_d0 DESC" in inflow_sql and "sc.nff_d0 > 0" in inflow_sql  # largest net inflow OF THE SESSION, inflows only
    assert "ORDER BY sc.nff_d0 ASC" in outflow_sql and "sc.nff_d0 < 0" in outflow_sql
    assert all("ORDER BY sc.nff_w1" not in q for q, _ in cur.sql)                   # nff_w1 is the 5 sessions BEFORE the day
    assert all(q.lstrip().upper().startswith("SELECT") for q, _ in cur.sql)
    assert today.session_lists(_ListCur(), DAY, [])["watch"] == []


def test_session_events_are_listed_apart_from_the_other_recent_ones():
    raw = _raw()
    raw["filings"] = [("AAAA", DAY, "Laporan", "Fund X"), ("ZZZZ", DAY - timedelta(days=1), "Laporan", "Fund Y")]
    raw["halts"] = [("BBBB", DAY + timedelta(days=1), "Penghentian", True), ("BBBB", DAY, "Penghentian sementara", True)]
    raw["hsc"] = [("CCCC", "ADD", datetime(2026, 11, 12, 9, 0), "x"), ("DDDD", "REMOVE", datetime(2026, 11, 3, 9, 0), "y")]
    raw["hsc_on"] = [("CCCC", "ADD", datetime(2026, 11, 12, 9, 0), "x")]
    v = market.build_view(raw)
    assert [r["ticker"] for r in v["filings_on"]] == ["AAAA"] and [r["ticker"] for r in v["filings"]] == ["ZZZZ"]   # never listed twice
    assert [r["date"] for r in v["halts"]] == [DAY + timedelta(days=1)]               # a notice after the session is "other", not "on it"
    assert [r["ticker"] for r in v["hsc_on"]] == ["CCCC"] and [r["ticker"] for r in v["hsc"]] == ["DDDD"]


def test_market_page_shows_the_session_cells_your_stocks_and_the_session_foreign_flow(client, monkeypatch):
    monkeypatch.setattr(market, "load", lambda watch=(): _full_raw())
    monkeypatch.setattr(webapp.watchlistmod, "load", lambda: ["BBCA"])
    t = client.get("/market").text
    strip = t.split('aria-label="Session summary, 2026-11-12"', 1)[1].split("</section>", 1)[0]
    assert "Jakarta Composite" in strip and "2 / 1 / 1" in strip and "Foreign net, market" in strip
    assert "2 rose" not in t                                                         # the counts are in the cells, not repeated in a sentence
    mine = t.split("Your stocks on 2026-11-12", 1)[1].split("Foreign money on this session", 1)[0]
    assert 'href="/stock/BBCA"' in mine and 'aria-label="watchlist"' in mine and "-24.0B" in mine and "+486.0B" in mine
    fx = t.split('id="foreign"', 1)[1].split('id="events"', 1)[0]
    inflow = fx.split("Largest net foreign inflow", 1)[1].split("Largest net foreign outflow", 1)[0]
    assert inflow.index("/stock/TINY") < inflow.index("/stock/WEEK")                  # the session's own flow orders the list
    assert "/stock/DUMP" in fx.split("Largest net foreign outflow", 1)[1] and "this session is not included" in fx
    main = t.split('<main id="main"', 1)[1].split("</main>", 1)[0]                 # the page itself, not the glossary data every page carries
    for gone in ("the data is certain about the direction", "BROKER2-ASING", "Where to go next"):   # owner, 5 Dec: Market shows facts only
        assert gone not in main, gone


def test_session_events_on_the_page_say_none_rather_than_show_old_ones_as_the_session(client, monkeypatch):
    raw = _raw()
    raw.update(filings_on=[], halts_on=[], hsc_on=[], filings=[("ZZZZ", DAY - timedelta(days=3), "Laporan", "Fund Y")])
    monkeypatch.setattr(market, "load", lambda watch=(): raw)
    t = client.get("/market").text
    on = t.split("Exchange events on 2026-11-12", 1)[1].split("Other recent events", 1)[0]
    assert on.count("None on this session in our data.") == 3 and "ZZZZ" not in on
    assert "/stock/ZZZZ" in t.split("Other recent events", 1)[1]


def test_market_page_keeps_working_when_the_session_numbers_cannot_be_read(client, monkeypatch):
    raw = _raw()
    raw["summary_error"] = "OperationalError: timeout"
    monkeypatch.setattr(market, "load", lambda watch=(): raw)
    t = client.get("/market").text
    assert "The session numbers could not be read (OperationalError: timeout)" in t
    assert "2 rose" in t and 'aria-label="Upcoming corporate actions"' in t          # the counts fall back to the price rows; the rest stays


def test_today_serves_the_market_page_and_the_watchlist_returns_there(client, monkeypatch):
    monkeypatch.setattr(market, "load", lambda watch=(): _full_raw())
    a, b = client.get("/market"), client.get("/today")
    assert a.status_code == b.status_code == 200
    assert "<h1>Market</h1>" in b.text and "What happened in the market on 2026-11-12?" in b.text and 'id="watchlist"' in b.text
    assert 'name="next" value="/market"' in a.text and 'href="/today"' not in a.text   # the sidebar no longer has a Today item
    from vg.web import watchlist as wl
    assert wl.safe_next(None) == "/market" and wl.safe_next("/today") == "/today"     # forms open in an old tab still go back


def test_the_market_page_passes_the_users_stocks_and_holdings_to_the_loader(client, monkeypatch):
    seen = []
    monkeypatch.setattr(market, "load", lambda watch=(): (seen.append(watch), _full_raw())[1])
    monkeypatch.setattr(webapp.watchlistmod, "load", lambda: ["BBCA", "TLKM"])
    monkeypatch.setattr(webapp.CONFIG, "holdings", ("ASII", "BBCA"), raising=False)
    client.get("/market")
    assert seen == [("BBCA", "TLKM", "ASII")]


def test_the_market_page_never_recommends(client, monkeypatch):
    monkeypatch.setattr(market, "load", lambda watch=(): _full_raw())
    main = client.get("/market").text.split('<main id="main"', 1)[1].split("</main>", 1)[0].lower()
    for word in ("buy now", "you should", "avoid", "sell now", "watchlist (buy"):
        assert word not in main, word
    assert "they are not signals" in main


def test_the_market_page_is_rebuilt_on_new_data_and_kept_otherwise(client, monkeypatch):
    calls, state = [], {"version": 1}
    monkeypatch.setattr(market, "load", lambda watch=(): (calls.append(watch), _full_raw())[1])
    monkeypatch.setattr(webapp, "_data_version", lambda: state["version"])
    client.get("/market")
    client.get("/today")
    assert len(calls) == 1                                                           # the same session's page, served from the cache
    state["version"] = 2                                                             # the evening run wrote a run_log row
    client.get("/market")
    assert len(calls) == 2                                                           # the first visit after it waits for the new numbers
