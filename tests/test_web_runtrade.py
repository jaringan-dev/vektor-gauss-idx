"""/running-trade: the per-minute running trade read from what the recorder stored (trade_flow_1m). Pure shaping + the route with the DB stubbed."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from vg.web import runtrade as rt

WIB = rt.WIB
NOW = datetime(2026, 11, 12, 10, 0, 43, tzinfo=WIB)


# ---- input cleaning ----------------------------------------------------------------------------------------------------------------

def test_inputs_fall_back_to_safe_defaults():
    assert rt.clean_window("30") == 30 and rt.clean_window("0") == 0 and rt.clean_window("7") == rt.DEFAULT_WINDOW and rt.clean_window(None) == rt.DEFAULT_WINDOW
    assert rt.clean_sort("NET_BUY") == "net_buy" and rt.clean_sort("drop table") == rt.DEFAULT_SORT
    assert rt.clean_ticker(" bbca ") == "BBCA" and rt.clean_ticker("BBCA; --") is None and rt.clean_ticker("") is None
    assert rt.clean_refresh("30") == 30 and rt.clean_refresh("5") == 0 and rt.clean_refresh("x") == 0


def test_only_recorded_days_are_accepted():
    days = [date(2026, 11, 12), date(2026, 11, 11)]
    assert rt.clean_day("2026-11-11", days) == date(2026, 11, 11)
    assert rt.clean_day("2026-11-10", days) is None and rt.clean_day("not a date", days) is None and rt.clean_day("", days) is None


def test_minute_label_and_rupiah_magnitudes():
    assert rt.minute_label(538) == "08:58" and rt.minute_label(600) == "10:00" and rt.minute_label(965) == "16:05" and rt.minute_label(0) == "00:00"
    assert rt.idr_abs(204_700_000_000) == "204.7B" and rt.idr_abs(635_000_000) == "635M" and rt.idr_abs(12_500) == "12,500"
    assert rt.idr_abs(2_100_000_000_000) == "2.1T" and rt.idr_abs(None) == "n/a"


# ---- the stock board ----------------------------------------------------------------------------------------------------------------

# (ticker, buy_val, sell_val, n_buy, n_sell, buy_lot, sell_lot, max_val, px_low, px_high)
ROWS = [
    ("AAAA", 700e6, 300e6, 10, 6, 100, 60, 90e6, 100, 110),
    ("BBBB", 100e6, 1_100e6, 5, 20, 10, 90, 300e6, 50, 50),
    ("CCCC", 0, 0, 0, 0, 0, 0, 0, 10, 10),                 # nothing traded: dropped
    ("DDDD", 500e6, 100e6, 40, 2, 70, 10, 20e6, 1_000, 1_020),
]


def test_board_by_value_has_the_numbers_a_reader_checks():
    board, n = rt.build_board(ROWS, "value")
    assert n == 3 and [r["ticker"] for r in board] == ["BBBB", "AAAA", "DDDD"]
    b = board[0]
    assert (b["value"], b["net"], b["cls"], b["buy_share"], b["buy_w"]) == ("1.2B", "-1.0B", "neg", "8%", 8)
    assert b["trades"] == "25" and b["max"] == "300M" and b["range"] == "50"           # one price: no dash
    a = board[1]
    assert (a["value"], a["net"], a["cls"], a["buy_share"]) == ("1.0B", "+400M", "pos", "70%") and a["range"] == "100 – 110"


def test_net_buy_and_net_sell_lists_hold_only_their_own_side():
    buys, _ = rt.build_board(ROWS, "net_buy")
    sells, _ = rt.build_board(ROWS, "net_sell")
    assert [r["ticker"] for r in buys] == ["AAAA", "DDDD"] and all(r["cls"] == "pos" for r in buys)
    assert [r["ticker"] for r in sells] == ["BBBB"] and all(r["cls"] == "neg" for r in sells)


def test_trades_sort_and_the_top_n_cap():
    by_trades, _ = rt.build_board(ROWS, "trades")
    assert [r["ticker"] for r in by_trades] == ["DDDD", "BBBB", "AAAA"]                  # 42, 25, 16
    many = [(f"S{i:03d}"[:4], 1e6 * (i + 1), 0, 1, 0, 1, 0, 1e6, 10, 10) for i in range(rt.TOP_N + 7)]
    board, n = rt.build_board(many, "value")
    assert len(board) == rt.TOP_N and n == rt.TOP_N + 7


# ---- the tape and one stock ---------------------------------------------------------------------------------------------------------

def test_the_tape_is_newest_first_zero_filled_and_scaled_to_the_busiest_minute():
    rows = [(600, 300e6, 100e6, 50, 12), (598, 150e6, 50e6, 20, 8)]                    # nothing at 599
    tape = rt.build_tape(rows, 600)
    assert len(tape) == rt.TAPE_MINUTES and [t["label"] for t in tape[:3]] == ["10:00", "09:59", "09:58"]
    assert tape[0]["w"] == 100 and tape[0]["buy_w"] == 75 and tape[0]["net"] == "+200M" and tape[0]["trades"] == "50"
    assert tape[1]["value"] == "0" and tape[1]["net"] == "–" and tape[1]["w"] == 0 and tape[1]["trades"] == "0"
    assert tape[2]["w"] == 50                                                          # 200M against 400M


def test_the_tape_near_midnight_does_not_go_below_zero():
    assert [t["label"] for t in rt.build_tape([], 2)] == ["00:02", "00:01", "00:00"]


def test_one_stock_per_minute():
    s = rt.build_series([(600, 12, 30, 314, 441, 167_205_000, 233_730_000, 106_500_000, 5325, 5300), (599, 1, 0, 5, 0, 26_000_000, 0, 26_000_000, 5300, 5300)])
    assert s[0] == {"label": "10:00", "trades": "42", "buy_lots": "314", "sell_lots": "441", "value": "401M", "net": "-67M", "cls": "neg",
                    "max": "106M", "range": "5,300 – 5,325"}
    assert s[1]["range"] == "5,300" and s[1]["cls"] == "pos"


# ---- freshness ----------------------------------------------------------------------------------------------------------------------

def test_live_idle_and_past_sessions_are_told_apart():
    today = date(2026, 11, 12)
    live = rt.freshness(today, NOW - timedelta(seconds=5), NOW)
    assert live["state"] == "live" and live["live"] and live["age"] == 5 and live["updated"] == "10:00:38"
    idle = rt.freshness(today, NOW - timedelta(minutes=5), NOW)
    assert idle["state"] == "idle" and not idle["live"] and idle["age"] == 300
    past = rt.freshness(date(2026, 11, 11), NOW - timedelta(seconds=5), NOW)
    assert past["state"] == "past" and not past["live"]
    assert rt.freshness(today, None, NOW)["state"] == "idle"


def test_build_view_totals_and_the_empty_case():
    raw = {"day": date(2026, 11, 12), "last_minute": 600, "updated": NOW - timedelta(seconds=5), "lo": 586, "tape": [(600, 300e6, 100e6, 50, 12)],
           "stocks": ROWS, "series": []}
    v = rt.build_view(raw, [date(2026, 11, 12), date(2026, 11, 11)], 15, "value", None, NOW)
    assert v["empty"] is False and v["live"] and v["day"] == "2026-11-12" and v["last"] == "10:00" and v["from_label"] == "09:46"
    # AAAA 1.0B + BBBB 1.2B + DDDD 0.6B = 2.8B traded; bought 700+100+500 = 1.3B -> 46%; net 1.3B - 1.5B = -200M; trades 16 + 25 + 42
    assert v["total"] == "2.8B" and v["n_traded"] == "3" and v["trades"] == "83" and v["buy_share"] == "46%" and v["net"] == "-200M" and v["net_cls"] == "neg"
    assert v["window_label"] == "Last 15 min" and [d["on"] for d in v["days"]] == [True, False] and v["series"] == []
    assert rt.build_view({"day": None}, [], 15, "value", None, NOW)["empty"] is True
    whole = rt.build_view({**raw, "lo": 0}, [], 0, "value", None, NOW)
    assert whole["window_label"] == "Whole session"


def test_the_page_never_opens_a_connection_to_the_feed():
    """The feed allows ONE connection per account and a second one takes over the recorder's (close 4408): this module must only read the database."""
    src = Path(rt.__file__).read_text(encoding="utf-8")
    code = re.sub(r'""".*?"""', "", src, flags=re.S)
    for bad in ("websockets", "ws_connect", "feed_api_key", "X-API-Key", "httpx", "requests"):
        assert bad not in code, bad
    assert "FROM trade_flow_1m" in code and "INSERT" not in code and "UPDATE" not in code and "DELETE" not in code


# ---- the route ------------------------------------------------------------------------------------------------------------------------

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from vg.web import app as webapp  # noqa: E402
from vg.web import freshness as fresh_mod  # noqa: E402
from vg.web import tape as tape_mod  # noqa: E402
from vg.web.narrative import FORBIDDEN  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    eod = date(2026, 10, 30)
    days = [eod - timedelta(days=i) for i in range(30) if (eod - timedelta(days=i)).weekday() < 5]
    healthy = fresh_mod.FreshInputs(today=date(2026, 10, 31), eod_date=eod, price_counts={d: 962 for d in days}, broker_counts={d: 190 for d in days},
                                    ksei_month_end=date(2026, 9, 30))
    monkeypatch.setattr(fresh_mod, "load_inputs", lambda today=None: healthy)
    monkeypatch.setattr(tape_mod, "load", lambda *a, **k: {"day": None, "rows": [], "last_id": 0, "updated": None})     # the tape has its own tests
    monkeypatch.setattr(tape_mod, "load_big", lambda *a, **k: {"day": None, "rows": [], "n": 0})
    webapp._STRIP_CACHE.clear()
    webapp._LIVE_CACHE.clear()
    webapp._TAPE_CACHE.clear()
    return TestClient(webapp.app)


def _stub(monkeypatch, *, day=None, age_s=5, ticker_rows=()):
    today = datetime.now(WIB).date()
    d = day or today

    def load_days():
        return [d, d - timedelta(days=1)]

    def load(day_, window, ticker):
        return {"day": d, "last_minute": 600, "updated": datetime.now(WIB) - timedelta(seconds=age_s), "lo": 586,
                "tape": [(600, 300e6, 100e6, 50, 12)], "stocks": ROWS, "series": list(ticker_rows) if ticker else []}

    monkeypatch.setattr(rt, "load_days", load_days)
    monkeypatch.setattr(rt, "load", load)
    webapp._LIVE_CACHE.clear()


def test_the_page_renders_inside_the_shell_and_describes_without_advising(client, monkeypatch):
    _stub(monkeypatch)
    r = client.get("/running-trade")
    assert r.status_code == 200
    assert len(re.findall(r'<a [^>]*aria-current="page"[^>]*>', r.text)) == 1 and 'href="/running-trade"' in re.findall(r'<a [^>]*aria-current="page"[^>]*>', r.text)[0]
    for needle in ("Running trade", "What is trading right now?", "Live", "BBBB", "AAAA", "Market tape", "labelled buy"):
        assert needle in r.text, needle
    low = r.text.lower()
    assert not any(p in low for p in FORBIDDEN)
    assert not re.search(r"\b(stop-?loss|take profit|should buy|should sell)\b", low)


def test_a_past_session_never_refreshes_and_a_live_one_does_when_asked(client, monkeypatch):
    _stub(monkeypatch)
    live = client.get("/running-trade?refresh=30").text
    assert '<meta http-equiv="refresh" content="30">' in live
    assert 'http-equiv="refresh"' not in client.get("/running-trade").text                      # not asked
    _stub(monkeypatch, day=datetime.now(WIB).date() - timedelta(days=1))
    past = client.get("/running-trade?refresh=30").text
    assert "Recorded session" in past and 'http-equiv="refresh"' not in past                      # a past session never refreshes
    _stub(monkeypatch, age_s=600)
    idle = client.get("/running-trade?refresh=30").text
    assert "No new data" in idle and 'http-equiv="refresh"' not in idle


def test_one_stock_view_and_hostile_input(client, monkeypatch):
    _stub(monkeypatch, ticker_rows=[(600, 12, 30, 314, 441, 167_205_000, 233_730_000, 106_500_000, 5325, 5300)])
    r = client.get("/running-trade?ticker=bbca&window=15&sort=net_buy")
    assert r.status_code == 200 and "BBCA, minute by minute" in r.text and "5,300 – 5,325" in r.text
    bad = client.get("/running-trade?ticker=%3Cscript%3E&window=999&sort=x&refresh=-1&day=2020-01-01")
    assert bad.status_code == 200 and "<script>alert" not in bad.text and "minute by minute" not in bad.text


def test_a_database_failure_is_shown_not_hidden(client, monkeypatch):
    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(rt, "load_days", boom)
    webapp._LIVE_CACHE.clear()
    r = client.get("/running-trade")
    assert r.status_code == 200 and "db down" in r.text


def test_nothing_recorded_yet_says_so(client, monkeypatch):
    monkeypatch.setattr(rt, "load_days", lambda: [])
    monkeypatch.setattr(rt, "load", lambda d, w, t: {"day": None})
    webapp._LIVE_CACHE.clear()
    r = client.get("/running-trade")
    assert r.status_code == 200 and "Nothing recorded yet" in r.text
