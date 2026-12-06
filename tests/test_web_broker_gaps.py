"""Sessions without a complete broker table are visible gaps, not days that silently drop off (audit 6 Dec 2026).

brokerfull stores only complete tables, and the three broker pages used to take their days from that same table, so their "gap" checks
could never fire. Now the period is the stock's traded sessions (transaction chart, inventory) or the exchange calendar (stalker)."""

from __future__ import annotations

from datetime import date

from vg import db
from vg.web import inventory, stalker, txchart

D = [date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30)]
STORED = [D[0], D[1], D[3], D[4]]
# conftest._no_live_txchart replaces txchart.load in every test; this file tests the real one (taken at import, before any fixture)
_TX_LOAD = txchart.load                # 26 Nov: the stock traded, but no complete table was stored


class _Cur:
    def __init__(self, answers):
        self.answers, self.sql, self._rows = answers, [], []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self.sql.append(sql)
        for needle, rows in self.answers:
            if needle in sql:
                self._rows = rows(params) if callable(rows) else rows
                return
        self._rows = []

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


def _stock_answers():
    return [("WITH first AS", [(d,) for d in reversed(D)]),                      # traded sessions, newest first
            ("GROUP BY session_date ORDER BY session_date", [(d, True) for d in STORED]),
            ("SELECT session_date, broker_code", [(d, "AK", "F", 1e9, 5e8, 1, 1) for d in STORED]),
            ("SELECT session_date, open, high, low, close", [(d, None if d == D[1] else 990, 1010, 980, 1000) for d in D]),   # 25 Nov: no open
            ("SELECT session_date, close", [(d, 1000) for d in D])]


def test_transaction_chart_period_is_the_traded_sessions_and_the_missing_day_is_a_gap(monkeypatch):
    cur = _Cur(_stock_answers())
    monkeypatch.setattr(db, "connect", lambda: cur)
    raw = _TX_LOAD("BBCA", "1M")
    assert raw["period"] == D and raw["complete"] == STORED and raw["n_stored"] == 4
    assert "price_bars" in cur.sql[0] and "p.volume > 0" in cur.sql[0]
    v = txchart.build_view(raw, "BBCA", "1M")
    assert v["n_gap"] == 1 and v["n_all"] == 5


def test_inventory_counts_the_traded_sessions_it_cannot_draw(monkeypatch):
    monkeypatch.setattr(db, "connect", lambda: _Cur(_stock_answers()))
    raw = inventory.load("BBCA", "1M")
    assert raw["days"] == STORED and raw["n_period"] == 5 and raw["n_all"] == 4
    assert raw["bars"][D[0]] == (990.0, 1010.0, 980.0, 1000.0) and raw["closes"][D[0]] == 1000.0
    v = inventory.build_view(raw, "BBCA", "1M", "value", "all")
    assert v["n_gap"] == 1 and v["n_period"] == 5
    # the price under the lines is a candle per day; the day without an open has none (never an open made up)
    assert [inventory.candle(raw["bars"][d]) for d in (D[0], D[1])] == [{"open": 990.0, "high": 1010.0, "low": 980.0, "close": 1000.0}, None]


def test_a_stock_collected_only_on_some_days_is_not_emptied_by_the_coverage_rule(monkeypatch):
    # A thinly traded stock with broker rows on 2 of its 5 traded sessions: shown with 3 gaps, not blanked (the rule compares complete
    # days with the days that have broker rows, as before).
    some = [D[0], D[4]]
    answers = _stock_answers()
    answers[1] = ("GROUP BY session_date ORDER BY session_date", [(d, True) for d in some])
    monkeypatch.setattr(db, "connect", lambda: _Cur(answers))
    assert _TX_LOAD("XXXX", "1M")["complete"] == some
    raw = inventory.load("XXXX", "1M")
    assert raw["days"] == some and inventory.build_view(raw, "XXXX", "1M", "value", "all")["n_gap"] == 3


def test_stalker_names_an_exchange_session_with_no_broker_table(monkeypatch):
    window = [D[4], D[3], D[1], D[0]]            # the newest 4 days of the table; 26 Nov has no table at all
    cur = _Cur([("WITH RECURSIVE d AS", [(d,) for d in window]),
                ("FROM trading_calendar", [(d,) for d in D]),
                ("SELECT count(*)", [(10, 10)]),
                ("WITH ok AS", [])])
    monkeypatch.setattr(db, "connect", lambda: cur)
    raw = stalker.load("AK", 4)
    assert raw["missing"] == [D[2]]
    v = stalker.build_view(raw, [], "AK", 4, False)
    assert v["missing"] == ["2026-11-26"]


def test_the_transaction_chart_page_says_the_period_counts_traded_sessions(monkeypatch):
    from fastapi.testclient import TestClient

    from vg.web import app as webapp
    from .test_web_txchart import _raw
    import re

    monkeypatch.setattr(txchart, "load", lambda t, r: _raw())
    webapp._ANALYSIS_CACHE.clear()
    t = re.sub(r"\s+", " ", TestClient(webapp.app).get("/transaction-chart?ticker=BBCA&range=6M").text)
    assert "The period counts the last sessions the stock traded" in t and "sessions that have a complete broker table, and sets" not in t
