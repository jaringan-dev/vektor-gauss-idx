"""Market screen: breadth, the leaders, the de-duplicated corporate actions and the page with the database stubbed."""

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
            "hsc": [("CCCC", "ADD", datetime(2026, 11, 10, 9, 0), "x")]}


def test_breadth_counts_only_stocks_that_traded():
    b = market.breadth(_raw()["rows"])
    assert (b["up"], b["down"], b["flat"], b["n"]) == (2, 1, 1, 4) and b["total_value"] == pytest.approx(27.1e9)
    assert b["up_share"] == 0.5
    assert market.breadth([{"ticker": "X", "close": 5, "prev": 4, "value": 0}])["n"] == 0 and market.breadth([])["up_share"] is None


def test_the_view_has_leaders_that_are_liquid_and_actions_without_duplicates():
    v = market.build_view(_raw())
    assert v["comp"]["last"] == 9000.0 and v["comp"]["chg"]["t"] == "+1.12%"
    assert [r["ticker"] for r in v["leaders"]["gainer"]] == ["AAAA"]          # DDDD rose 5% but traded only Rp100 million: not liquid
    assert [r["ticker"] for r in v["leaders"]["loser"]] == ["BBBB"]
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
    monkeypatch.setattr(market, "load", _raw)
    webapp._STRIP_CACHE.clear()
    webapp._MARKET_CACHE.clear()
    return TestClient(webapp.app)


def test_market_page_shows_the_summary_the_leaders_and_the_feeds(client):
    r = client.get("/market")
    assert r.status_code == 200
    for needle in ("What happened in the market on 2026-11-12?", "2 rose", "1 fell", 'aria-label="Top gainers"', 'aria-label="Upcoming corporate actions"',
                   'aria-label="Latest ownership filings"', "(follow-up)", "Added to the list", "New listings (IPOs) are not shown", "Not investment advice"):
        assert needle in r.text, needle
    assert "None" not in r.text.split("Leaders of the day", 1)[1]


def test_market_page_says_so_when_a_feed_is_empty_and_survives_a_dead_database(client, monkeypatch):
    raw = _raw()
    raw.update(filings=[], halts=[], upcoming=[], recent=[], hsc=[])
    monkeypatch.setattr(market, "load", lambda: raw)
    webapp._MARKET_CACHE.clear()
    t = client.get("/market").text
    assert "No filings collected yet." in t and "No upcoming corporate action in our data." in t and "No HSC changes collected yet." in t

    def boom():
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
