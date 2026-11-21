"""Observation-period research UI (21 Nov 2026): the execution-cost estimate, the foreign broker-bound filter, the in-sample / forward
marker on the screener and the stock page, and faster stalker / inventory tables. No scoring logic is involved."""

from __future__ import annotations

from datetime import date

import pytest

pytest.importorskip("psycopg")

from vg import research
from vg.engine import FREEZE_SINCE
from vg.web import friction, home
from vg.web.narrative import FORBIDDEN

SD = date(2026, 11, 20)


# ---- friction --------------------------------------------------------------------------------------------------------------------

def test_the_estimate_is_the_research_cost_model():
    est = friction.estimate(1000.0, 20_000_000_000, 30.0, 100_000_000)
    assert est["total"] == pytest.approx(research.round_trip_cost(1000.0, 20_000_000_000, 30.0, qty=100_000_000))
    assert est["fee"] == research.FEE and est["tick"] == pytest.approx(research.tick_size(1000.0) / 1000.0)
    assert est["fee"] + est["tick"] + est["impact"] == pytest.approx(est["total"])
    assert est["participation"] == pytest.approx(0.005) and not est["high_participation"]


def test_a_big_order_in_a_thin_stock_is_flagged_and_capped():
    est = friction.estimate(150.0, 5_000_000, None, 500_000_000)        # impact 2 x 0.5 x 3% x sqrt(100) = 30% -> capped at 20%
    assert est["high_participation"] and est["capped"] and est["total"] == research.COST_CAP and est["sigma_assumed"]


def test_no_price_or_no_trade_means_no_estimate():
    assert friction.estimate(None, 1e9, 1.0) is None and friction.estimate(100.0, 0, 1.0) is None
    assert friction.cell(None)["t"] == "N/A"


def test_the_stock_page_rows_put_the_planned_position_first():
    rows = friction.rows(1000.0, 20_000_000_000, 30.0, plan_idr=40_000_000)
    assert rows[0]["own"] and rows[0]["order"] == "Rp40,000,000"
    assert [r["order"] for r in rows[1:]] == [f"Rp{s:,.0f}" for s in friction.ORDER_SIZES_IDR]
    assert all(r["breakeven"] == r["total"] for r in rows)


# ---- screener ----------------------------------------------------------------------------------------------------------------------

def _row(ticker, lo=None, hi=None, value=10_000_000_000, atr=25.0):
    return {"ticker": ticker, "close": 1000.0, "prev": 990.0, "value": value, "quadrant": "AKUMULASI", "bpi3": 0.1, "bpi_overlap3": 0,
            "aggr_ratio": None, "aggr_coverage": None, "aggr_haka_share": None, "tags": "", "atr14": atr,
            "bkr_foreign_net_lo": lo, "bkr_foreign_net_hi": hi}


def _view(rows):
    return home.build_view({"session_date": SD, "rows": rows, "columns_present": True, "last_scored": None})


def test_foreign_bound_certain_needs_a_positive_lower_bound_and_a_narrow_interval():
    v = _view([_row("AAAA", 2e8, 6e8), _row("BBBB", 2e8, 3e9), _row("CCCC", -1e8, 5e8), _row("DDDD")])
    by = {r["ticker"]: r for r in v["rows"]}
    assert by["AAAA"]["fb_certain"] and by["AAAA"]["fb"]["narrow"]                       # width 4% of the value
    assert not by["BBBB"]["fb_certain"] and by["BBBB"]["fb"]["certain_buy"]               # positive but 28% wide
    assert not by["CCCC"]["fb_certain"] and by["DDDD"]["fb"] is None
    shown = home.apply(v["rows"], home.clean({"view": "fbound"}))
    assert [r["ticker"] for r in shown] == ["AAAA"] and v["n_fbound"] == 1


def test_cost_column_sorts_cheapest_first_and_unknown_last():
    v = _view([_row("THIN", value=2_000_000_000), _row("DEEP", value=80_000_000_000), _row("NONE", value=0)])
    order = [r["ticker"] for r in home.apply(v["rows"], home.clean({"sort": "cost"}))]
    assert order == ["DEEP", "THIN", "NONE"]


def test_the_screener_says_which_sample_the_session_is_in():
    assert home.sample_state(FREEZE_SINCE)["key"] == "forward"
    assert home.sample_state(date(2026, 11, 6))["key"] == "in-sample"
    assert _view([_row("AAAA")])["sample"]["key"] == "forward"


def test_the_load_query_reads_the_bounds_and_the_atr():
    import inspect
    src = inspect.getsource(home.load)
    assert "sc.atr14, sc.bkr_foreign_net_lo, sc.bkr_foreign_net_hi" in src


def test_new_texts_never_advise():
    texts = [home.PILL_TITLES["Foreign net buy (certain)"], home.sample_state(SD)["text"], home.sample_state(date(2026, 1, 2))["text"],
             friction.cell(friction.estimate(1000.0, 1e10, 20.0))["title"]]
    for t in texts:
        assert not any(w in t.lower() for w in FORBIDDEN), t


# ---- stalker / inventory: multi-day reading -------------------------------------------------------------------------------------------

def test_stalker_counts_the_days_on_the_side_of_the_net():
    from vg.web import stalker

    rows = stalker.shape([("BBCA", 5e9, 1e9, 5e5, 1e5, 4, 4), ("TLKM", 1e9, 3e9, 1e5, 3e5, 1, 5), ("OLD5", 2e9, 1e9, 2e5, 1e5)])
    view = {r["ticker"]: stalker._row(r) for r in rows}
    assert view["BBCA"]["days"] == "4/4" and view["BBCA"]["steady"]
    assert view["TLKM"]["days"] == "4/5" and not view["TLKM"]["steady"]          # a net seller: 4 of its 5 sessions were net sells
    assert view["OLD5"]["days"] == "n/a"                                         # an old 5-column row still works


def test_inventory_table_reads_steadiness_and_the_furthest_point():
    from vg.web import inventory

    d = [date(2026, 11, i) for i in (16, 17, 18, 19, 20)]
    rows = [(d[0], "YP", "F", 10, 0, 1, 0), (d[1], "YP", "F", 10, 0, 1, 0), (d[2], "YP", "F", 0, 5, 0, 1), (d[3], "YP", "F", 10, 0, 1, 0),
            (d[0], "CC", "D", 0, 20, 0, 2), (d[4], "CC", "D", 5, 0, 1, 0)]
    v = inventory.build_view({"days": d, "rows": rows, "closes": {x: 100.0 for x in d}, "n_all": 5}, "BBCA", "2W", "value", "all")
    by = {r["code"]: r for r in v["table"]}
    assert by["YP"]["days"] == "3/4" and by["YP"]["kind"] == "Net buyer"
    assert by["CC"]["days"] == "1/2" and by["CC"]["kind"] == "Net seller"


def test_the_stock_page_shows_liquidity_bounds_cost_and_sample():
    from vg.web import stock as stockmod

    from .test_web_stock import TRACK, _raw

    v = stockmod.build_view(_raw(), TRACK, balance=100_000_000, risk_pct=0.01)
    ex = v["execution"]
    assert ex["liquid"] and ex["rows"] and ex["rows"][-1]["order"] == "Rp500,000,000"
    assert ex["fb"] is not None and v["sample"]["key"] == "in-sample"            # the fixture's session is 3 Nov 2026
    assert ex["tick"].startswith("Rp")
