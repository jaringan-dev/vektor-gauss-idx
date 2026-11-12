"""Rolling portfolio, equity curve and drawdown (audit step 6). Pure functions, hand-checkable numbers."""

from __future__ import annotations

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

from vg import edge_inference as ei
from vg import edge_portfolio as pf
from vg.web import edge as webedge


def test_cohort_return_is_net_average_and_none_on_empty_days():
    assert pf.cohort_returns([2, 0], [0.10, 0.0], [0.02, 0.0]) == [pytest.approx(0.04), None]


def test_equity_compounds_a_cohort_on_its_exit_day_as_one_hth_of_the_book():
    rets = [0.10, None, None, None, None, None]               # one cohort on day 0, held 5 sessions
    eq = pf.equity_curve(rets, 5)
    assert eq[:5] == [1.0] * 5 and eq[5] == pytest.approx(1.02)   # +10% on one fifth of the capital


def test_drawdown_and_longest_stretch_under_water():
    dd, days = pf.drawdown([1.0, 1.2, 0.9, 1.0, 1.1, 1.3, 1.0])
    assert dd == pytest.approx(0.9 / 1.2 - 1) or dd == pytest.approx(1.0 / 1.3 - 1)
    assert dd == pytest.approx(min(0.9 / 1.2 - 1, 1.0 / 1.3 - 1)) and days == 3      # 0.9, 1.0, 1.1 below the 1.2 peak
    assert pf.drawdown([1.0, 1.1, 1.2]) == (0.0, 0)


def test_summary_of_a_flat_and_of_a_losing_book():
    assert pf.summarize([1.0])["total"] is None
    s = pf.summarize([1.0, 0.9, 0.8])
    assert s["total"] == pytest.approx(-0.2) and s["max_dd"] == pytest.approx(0.8 / 1.0 - 1) and s["calmar"] < 0


def test_portfolio_block_has_strategy_market_worst_cohort_and_exposure():
    n = [2.0, 0, 0, 0, 0, 0, 0, 0]
    r = [0.20, 0, 0, 0, 0, 0, 0, 0]
    c = [0.04, 0, 0, 0, 0, 0, 0, 0]
    mk = [0.02, 0, 0, 0, 0, 0, 0, 0]
    b = pf.portfolio(n, r, c, mk, 5)
    assert b["worst_cohort"] == pytest.approx(0.08) and b["strategy"]["end"] == pytest.approx(1 + 0.08 / 5)
    assert b["market"]["end"] == pytest.approx(1 + 0.01 / 5) and 0 < b["exposure"] < 1
    assert pf.portfolio([0.0] * 4, [0.0] * 4, [0.0] * 4, [0.0] * 4, 5) is None
    assert len(b["curve"]) == len(n)


def test_downsample_keeps_the_ends_and_the_requested_length():
    eq = [1.0 + i / 100 for i in range(200)]
    d = pf.downsample(eq, 60)
    assert len(d) == 60 and d[0] == 1.0 and d[-1] == pytest.approx(eq[-1], abs=1e-4)


def test_portfolios_only_for_the_two_long_horizons_and_the_view_never_prints_none():
    days = list(range(40))
    a = {k: [0.0] * 40 for k in ("n", "g", "c", "r", "mk")}
    for i in range(0, 40, 4):
        a["n"][i], a["g"][i], a["c"][i], a["r"][i], a["mk"][i] = 3.0, 0.03, 0.03, 0.06, 0.03
    per = {"T": {1: a, 5: a, 10: a}}
    books = ei.portfolios(per)
    assert set(books["T"]) == {5, 10}
    payload = {"portfolio": {"all": {"T": {str(h): b for h, b in books["T"].items()}}}}      # JSON string keys
    v = webedge.portfolio_view(payload, "all")
    assert [c["h"] for c in v["rows"][0]["cells"]] == [5, 10] and v["rows"][0]["cells"][0]["spark"]
    assert "None" not in repr(v)
    assert webedge.portfolio_view(None) is None and webedge.portfolio_view(payload, "liquid") is None
