"""/dominant-broker: stocks where one broker bought, or sold, more than half of the session's traded value."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal as D

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp
from vg.web import dominant, stalker

from .test_web_ios_ui import client  # noqa: F401 — the shared page-test fixture

DAY = date(2026, 12, 4)
B = 1_000_000_000
# (ticker, broker, bought, sold) in IDR. Every stock is complete (bought total = sold total) unless noted.
ROWS = [
    # AAAA: YP bought 6 of 10 (60%), sold 1; sellers spread out.
    ("AAAA", "YP", D(6 * B), D(1 * B)), ("AAAA", "CC", D(2 * B), D(4 * B)), ("AAAA", "AK", D(2 * B), D(5 * B)),
    # BBBB: ZP sold 7 of 10 (70%); bought 0.
    ("BBBB", "ZP", D(0), D(7 * B)), ("BBBB", "YP", D(5 * B), D(2 * B)), ("BBBB", "CC", D(5 * B), D(1 * B)),
    # CCCC: exactly half bought by one broker: not marked.
    ("CCCC", "YP", D(5 * B), D(3 * B)), ("CCCC", "CC", D(5 * B), D(7 * B)),
    # DDDD: one house on more than half of BOTH sides (crossing between its own clients).
    ("DDDD", "MG", D(8 * B), D(8 * B)), ("DDDD", "CC", D(2 * B), D(2 * B)),
    # EEEE: thin (Rp10M) and 100% one broker: hidden by the default Rp1B minimum.
    ("EEEE", "XL", D(10_000_000), D(0)), ("EEEE", "YP", D(0), D(10_000_000)),
    # FFFF: incomplete table (bought 10B, sold 5B): left out.
    ("FFFF", "YP", D(9 * B), D(5 * B)), ("FFFF", "CC", D(1 * B), D(0)),
]
BARS = {"AAAA": (D(110), D(100), D(10 * B), D(0)), "DDDD": (D(95), D(100), D(10 * B), D(9 * B))}
BROKERS = [{"code": "YP", "name": "MIRAE ASSET SEKURITAS", "foreign": False, "last": DAY},
           {"code": "ZP", "name": "MAYBANK SEKURITAS", "foreign": True, "last": DAY}]


def raw(rows=ROWS):
    return {"days": [DAY, date(2026, 12, 3)], "day": DAY, "rows": rows, "bars": BARS}


def test_inputs_are_cleaned():
    assert dominant.clean_min_value("0") == 0 and dominant.clean_min_value("123") == dominant.DEFAULT_MIN_VALUE
    assert dominant.clean_min_value(None) == dominant.DEFAULT_MIN_VALUE == 1_000_000_000
    assert dominant.clean_day("2026-12-04") == DAY and dominant.clean_day("x") is None and dominant.clean_day(None) is None


def test_shape_takes_the_share_from_the_complete_table_and_drops_incomplete_stocks():
    stocks, incomplete = dominant.shape(ROWS)
    by = {s["ticker"]: s for s in stocks}
    assert incomplete == 1 and "FFFF" not in by
    a = by["AAAA"]
    assert (a["buyer"], a["value"]) == ("YP", 10 * B)
    assert a["buy_share"] == pytest.approx(0.6) and a["buyer_sell_share"] == pytest.approx(0.1)
    assert (a["seller"], a["sell_share"]) == ("AK", pytest.approx(0.5))
    assert (by["BBBB"]["seller"], by["BBBB"]["sell_share"], by["BBBB"]["seller_buy_share"]) == ("ZP", pytest.approx(0.7), 0.0)


def test_the_view_lists_more_than_half_only_and_hides_thin_stocks_by_default():
    v = dominant.build_view(raw(), BROKERS, dominant.DEFAULT_MIN_VALUE)
    assert [r["ticker"] for r in v["buys"]] == ["DDDD", "AAAA"]          # 80%, 60%; CCCC at exactly 50% is not there
    assert [r["ticker"] for r in v["sells"]] == ["DDDD", "BBBB", "CCCC"]   # 80%, then 70% and 70% (CC sold 7 of 10), same value: by ticker
    a = next(r for r in v["buys"] if r["ticker"] == "AAAA")
    assert (a["code"], a["name"], a["share"], a["other"], a["both"], a["chg"]["t"], a["crossing"]) == \
        ("YP", "MIRAE ASSET SEKURITAS", "60%", "10%", False, "+10.00%", None)
    d = v["buys"][0]
    assert d["both"] is True and d["crossing"] == "90%"                  # 9B of 10B negotiated
    assert v["n_below"] == 1 and v["incomplete"] == 1 and v["n_stocks"] == 5
    every = dominant.build_view(raw(), BROKERS, 0)
    assert "EEEE" in [r["ticker"] for r in every["buys"]] and "EEEE" in [r["ticker"] for r in every["sells"]]


def test_the_page_renders_both_lists_with_names_and_notes(client, monkeypatch):  # noqa: F811
    webapp._ANALYSIS_CACHE.clear()
    webapp._BROKERS_CACHE.clear()
    monkeypatch.setattr(stalker, "load_brokers", lambda: BROKERS)
    seen = []
    monkeypatch.setattr(dominant, "load", lambda d: seen.append(d) or raw())
    t = re.sub(r"\s+", " ", client.get("/dominant-broker?day=2026-12-04&min_value=1000000000").text)
    assert seen == [DAY]
    assert "Bought more than 50% by one broker" in t and "Sold more than 50% by one broker" in t
    assert "MIRAE ASSET SEKURITAS" in t and "<b>60%</b>" in t and "<b>70%</b>" in t and "crossing 90%" in t and "both sides" in t
    assert "Not tested</span> as a signal" in t and 'aria-current="page"' in t
    assert "1 stock below the minimum is hidden" in t and "1 stock left out" in t
    assert "EEEE" not in t


def test_the_page_says_so_when_there_is_no_broker_data(client, monkeypatch):  # noqa: F811
    webapp._ANALYSIS_CACHE.clear()
    webapp._BROKERS_CACHE.clear()
    monkeypatch.setattr(stalker, "load_brokers", list)
    monkeypatch.setattr(dominant, "load", lambda d: {"days": [], "day": None, "rows": [], "bars": {}})
    assert "The complete broker table is empty" in client.get("/dominant-broker").text
