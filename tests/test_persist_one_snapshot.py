"""Audit stage 2 (20 Nov 2026): a ticker-day holds ONE broker snapshot, and the Tier-3 price history is insert-only and refuses bars
that contradict themselves. The cursor below keeps the tables in memory and applies the DELETE / INSERT ... ON CONFLICT statements
collect.py sends, so the tests check what ends up stored, not only the SQL text (no DB, no network)."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("pydantic")

from vg import collect
from vg.db.validated import UpsertAborted
from vg.sources import base as src

D = Decimal
DAY = date(2026, 10, 16)


class _Store:
    """In-memory tables. Understands exactly the statements these code paths send."""

    _INSERT = re.compile(r"INSERT INTO (\w+) \(([^)]*)\) VALUES .*? ON CONFLICT \(([^)]*)\) (DO NOTHING|DO UPDATE SET (.*))$", re.DOTALL)
    _DELETE = re.compile(r"DELETE FROM (\w+) WHERE (.*)$", re.DOTALL)

    def __init__(self):
        self.tables: dict[str, dict[tuple, dict]] = {}

    def rows(self, table):
        return list(self.tables.get(table, {}).values())

    def execute(self, sql, params=None):
        m = self._DELETE.match(sql.strip())
        if m:
            table, where = m.groups()
            cols = re.findall(r"(\w+) = %s", where)
            want = dict(zip(cols, params, strict=True))
            t = self.tables.get(table, {})
            for k in [k for k, r in t.items() if all(r[c] == v for c, v in want.items())]:
                del t[k]
        # anything else (tickers, trading_calendar, run_log updates) is not what these tests look at

    def executemany(self, sql, rows):
        m = self._INSERT.match(" ".join(sql.split()))
        if not m:
            return
        table, cols, conflict, action, setc = m.groups()
        cols = [c.strip() for c in cols.split(",")]
        key_cols = [c.strip() for c in conflict.split(",")]
        upd = re.findall(r"(\w+) = EXCLUDED\.\1", setc or "")
        t = self.tables.setdefault(table, {})
        for r in rows:
            row = dict(zip(cols, r, strict=True))
            key = tuple(row[c] for c in key_cols)
            if key in t:
                if action == "DO NOTHING":
                    continue
                t[key].update({c: row[c] for c in upd})
            else:
                t[key] = row

    def fetchone(self):
        return None

    def fetchall(self):
        return []


def _res(codes, levels=(), sha_rows=None):
    rows = [src.BrokerFlowRow(broker_code=c, buy_val=D(v), sell_val=D(0), side_flag="D", board="ALL") for c, v in codes]
    lv = [src.BrokerLevelRow(side=s, rank=i + 1, broker_code=c, val=D(v)) for i, (s, c, v) in enumerate(levels)]
    return src.BrokerSummaryFetchResult(status="ok", session_date=DAY, ticker="PWON", source="vektorgauss", source_tier=3,
                                        rows=rows, levels=lv)


# ---- broker_flows / broker_levels: one snapshot per ticker-day ----------------------------------------------------------------

def test_second_fetch_replaces_the_first_instead_of_merging():
    cur = _Store()
    collect._persist_broker(cur, _res([("RX", 5_608), ("KZ", 3_285), ("CC", 16_166)]), "sha-16oct")
    collect._persist_broker(cur, _res([("CC", 16_166), ("AK", 3_309), ("KZ", 3_285)]), "sha-02nov")
    stored = cur.rows("broker_flows")
    assert sorted(r["broker_code"] for r in stored) == ["AK", "CC", "KZ"]          # RX from the first fetch is gone
    assert {r["raw_sha"] for r in stored} == {"sha-02nov"}


def test_other_ticker_days_are_not_touched():
    cur = _Store()
    other = src.BrokerSummaryFetchResult(status="ok", session_date=date(2026, 10, 15), ticker="PWON", source="vektorgauss",
                                         source_tier=3, rows=[src.BrokerFlowRow(broker_code="RX", buy_val=D(1), board="ALL")])
    collect._persist_broker(cur, other, "sha-15oct")
    collect._persist_broker(cur, _res([("CC", 1)]), "sha-16oct-a")
    collect._persist_broker(cur, _res([("AK", 1)]), "sha-16oct-b")
    assert sorted((r["session_date"], r["broker_code"]) for r in cur.rows("broker_flows")) == [
        (date(2026, 10, 15), "RX"), (DAY, "AK")]


def test_a_new_ladder_replaces_a_longer_old_one_whole():
    cur = _Store()
    old = [("B", f"A{chr(65 + i)}", 100 - i) for i in range(25)] + [("S", "CC", 50)]
    collect._persist_broker(cur, _res([("CC", 1)], levels=old), "sha-1")
    collect._persist_broker(cur, _res([("CC", 1)], levels=[("B", "CC", 9), ("S", "AK", 9)]), "sha-2")
    assert sorted((r["side"], r["broker_code"]) for r in cur.rows("broker_levels")) == [("B", "CC"), ("S", "AK")]


def test_a_fetch_without_ladder_keeps_the_stored_ladder():
    cur = _Store()
    collect._persist_broker(cur, _res([("CC", 1)], levels=[("B", "CC", 9)]), "sha-1")
    collect._persist_broker(cur, _res([("AK", 1)]), "sha-2")
    assert [r["broker_code"] for r in cur.rows("broker_levels")] == ["CC"]
    assert [r["broker_code"] for r in cur.rows("broker_flows")] == ["AK"]


def test_an_empty_answer_never_wipes_a_stored_day():
    cur = _Store()
    collect._persist_broker(cur, _res([("CC", 1), ("AK", 2)], levels=[("B", "CC", 9)]), "sha-1")
    collect._persist_broker(cur, _res([]), "sha-2")
    assert len(cur.rows("broker_flows")) == 2 and len(cur.rows("broker_levels")) == 1


def test_a_broken_fetch_raises_before_writing_so_the_caller_rolls_the_delete_back():
    # validation aborts (too many bad rows) AFTER the DELETE was sent; collect._collect_broker runs both inside one
    # `with connect()` transaction, which rolls back on the exception, so the stored day survives in the real database.
    cur = _Store()
    bad = src.BrokerSummaryFetchResult(status="ok", session_date=DAY, ticker="PWON", source="vektorgauss", source_tier=3,
                                       rows=[src.BrokerFlowRow(broker_code=c, buy_val=D(1)) for c in ("X", "Y", "Z", "AK")])
    with pytest.raises(UpsertAborted):
        collect._persist_broker(cur, bad, "sha-bad")


# ---- price history (Tier 3): insert-only, self-consistent bars only ----------------------------------------------------------

def _hbar(d, close=100, volume=1_000, value=100_000, low=99, high=101):
    return src.PriceBar(ticker="FORU", name=None, bar_date=d, close=D(close), volume=D(volume), value=D(value),
                        low=D(low), high=D(high), open=D(close), prev=D(close))


def test_history_never_rewrites_its_own_earlier_rows():
    cur = _Store()
    d = date(2026, 9, 14)
    collect._persist_price_history(cur, "FORU", [_hbar(d, volume=4_380_000, value=20_039_944_000, close=4650, low=4400, high=4700)],
                                   "vektorgauss_history", 3)
    # weeks later the feed re-adjusts its history for the 22-Sep rights and sends the same day again, volume x19.5
    collect._persist_price_history(cur, "FORU", [_hbar(d, volume=85_511_608, value=4_380_000 * 234, close=4650 / 19.5, low=220,
                                                       high=245)], "vektorgauss_history", 3)
    (row,) = cur.rows("price_bars")
    assert row["volume"] == D(4_380_000) and row["close"] == D(4650)


def test_history_never_overwrites_idx_tier0():
    cur = _Store()
    d = date(2026, 9, 16)
    cur.tables["price_bars"] = {(d, "FORU"): {"session_date": d, "ticker": "FORU", "close": D(4020), "source_tier": 0}}
    collect._persist_price_history(cur, "FORU", [_hbar(d, close=999, low=990, high=1000, value=999_000)], "vektorgauss_history", 3)
    assert cur.rows("price_bars")[0]["close"] == D(4020)


def test_history_rejects_a_bar_whose_vwap_is_outside_its_range():
    cur = _Store()
    notes: list[str] = []
    good = [_hbar(date(2026, 9, d)) for d in (10, 11, 12)]
    # FORU 14-Sep-2026 as stored: close 4,650 and value raw, volume adjusted -> value / volume = 234, far below low 4,400
    bad = _hbar(date(2026, 9, 14), close=4650, volume=85_511_608, value=20_039_944_000, low=4400, high=4700)
    n = collect._persist_price_history(cur, "FORU", [*good, bad], "vektorgauss_history", 3, notes)
    assert n == 3
    assert sorted(r["session_date"].day for r in cur.rows("price_bars")) == [10, 11, 12]
    assert any("vwap: 1 rejected" in x for x in notes)


@pytest.mark.parametrize("vwap, ok", [(99 * 0.98, True), (101 * 1.02, True), (99 * 0.979, False), (101 * 1.021, False)])
def test_vwap_band_edges(vwap, ok):
    assert collect._history_vwap_ok(_hbar(date(2026, 9, 1), volume=1_000, value=vwap * 1_000)) is ok


def test_untraded_or_incomplete_bars_are_not_judged_by_vwap():
    assert collect._history_vwap_ok(_hbar(date(2026, 9, 1), volume=0, value=0, low=0, high=0))
    assert collect._history_vwap_ok(src.PriceBar(ticker="FORU", name=None, bar_date=date(2026, 9, 1), close=D(1)))
