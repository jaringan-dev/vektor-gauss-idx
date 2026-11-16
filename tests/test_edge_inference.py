"""Edge inference (audit steps 3-4): intervals, family-wide BH, costs, liquidity scope and verdicts on synthetic data.
No database needed."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")

from vg import edge_inference as ei


def _days(n):
    d0 = date(2024, 1, 1)
    return [d0 + timedelta(days=i) for i in range(n)]


def _series(days, mean, sd, per_day, seed, cost=0.0):
    rng = random.Random(seed)
    return {"n": [float(per_day)] * len(days),
            "g": [sum(rng.gauss(mean, sd) for _ in range(per_day)) for _ in days],
            "c": [cost * per_day] * len(days)}


def test_edge_that_clears_costs_is_flagged_and_noise_is_not():
    days = _days(300)
    per = {"REAL": {5: _series(days, 0.02, 0.05, 2, 1, cost=0.004)}, "NOISE": {5: _series(days, 0.0, 0.05, 2, 2, cost=0.004)}}
    out = ei.analyze(days, per, reps=300)
    assert out["REAL"][5]["verdict"] == ei.PASS_NET and out["REAL"][5]["net"]["lo"] > 0
    assert out["NOISE"][5]["verdict"] in (ei.NONE_, ei.LUCK)


def test_an_edge_smaller_than_its_cost_is_real_before_costs_but_not_after():
    days = _days(600)
    per = {"TINY": {1: _series(days, 0.004, 0.01, 3, 7, cost=0.02)}}      # +0.4% gross against a 2% cost
    r = ei.analyze(days, per, reps=300)["TINY"][1]
    assert r["gross"]["lo"] > 0 and r["net"]["point"] < 0 and r["verdict"] == ei.PASS_GROSS
    assert r["mean_cost"] == pytest.approx(0.02)


def test_small_samples_are_reported_but_not_tested_nor_counted_in_the_family():
    days = _days(300)
    thin = {"n": [0.0] * 300, "g": [0.0] * 300, "c": [0.0] * 300}
    thin["n"][10], thin["g"][10], thin["c"][10] = 5.0, 0.5, 0.01
    per = {"THIN": {5: thin}, "REAL": {5: _series(days, 0.02, 0.05, 2, 3)}}
    out = ei.analyze(days, per, reps=200)
    t = out["THIN"][5]
    assert t["verdict"] == ei.THIN and t["gross"]["p"] is None and t["net"]["q"] is None
    assert t["gross"]["point"] == pytest.approx(0.1) and t["net"]["point"] == pytest.approx(0.098)   # shown, not tested
    assert out["REAL"][5]["gross"]["q"] is not None


def test_q_is_corrected_over_every_pattern_and_horizon_together_and_never_lowers_p():
    days = _days(300)
    per = {f"T{i}": {h: _series(days, 0.0, 0.05, 2, 100 + i * 10 + h) for h in (1, 3, 5, 10)} for i in range(6)}
    out = ei.analyze(days, per, reps=200)
    for basis in ("gross", "net"):
        rs = [r[basis] for by_h in out.values() for r in by_h.values()]
        assert len(rs) == 24 and all(x["q"] >= x["p"] for x in rs)


def test_liquid_scope_drops_the_illiquid_rows():
    days = _days(5)
    rows = {5: [("A", days[0], True, 2, 0.1, 0.01, 0.2, 0.05, 0.12, 0.03), ("A", days[1], False, 3, 0.3, 0.02, 0.4, 0.06, 0.31, 0.04)]}
    assert sum(ei.arrays(days, rows, scope="all")["A"][5]["n"]) == 5
    assert sum(ei.arrays(days, rows, scope="liquid")["A"][5]["n"]) == 2


def test_sql_winsorizes_uses_episodes_the_same_horizon_market_column_and_costs():
    sql = ei._sql(10)
    assert "lag(rn)" in sql and "m.ret2_h10_all" in sql and "e.ret2_h10" in sql
    assert "z.session_date <" in sql and "z.session_date >=" not in sql    # in-sample only: the frozen slice is kept out
    assert "sum(e.ret2_h10), sum(m.ret2_h10_all)" in sql                   # the raw and market sums the portfolio needs
    assert "ret2_daily" in sql and "LEAST(GREATEST(e.ret2_h10, pc.lo), pc.hi)" in sql and "%(fee)s" in sql and "%(liq)s" in sql


def test_inference_view_shows_net_edge_range_q_and_verdict_per_horizon_and_never_prints_none():
    from vg.web import edge as webedge

    days = _days(300)
    res = ei.analyze(days, {"REAL": {5: _series(days, 0.02, 0.05, 2, 1, cost=0.004)}}, reps=200)
    payload = {"family_size": {"all": 1}, "params": {"qty_idr": 1e8, "liquid_idr": 5e9},
               "results": {"all": {"REAL": {"5": res["REAL"][5]}}}}      # JSON snapshots have string horizon keys
    v = webedge.inference_view(payload, "all")
    cell = v["rows"][0]["cells"][2]
    assert cell["verdict"] == ei.PASS_NET and cell["cls"] == "pos" and cell["tested"] and "…" in cell["ci"]
    assert v["rows"][0]["cells"][0]["net"] == "N/A" and v["n_pass"] == 1 and v["family"] == 1
    assert "None" not in repr(v)
    assert webedge.inference_view(None) is None and webedge.inference_view(payload, "liquid")["rows"] == []


def test_format_text_has_a_row_per_test_and_never_prints_none():
    days = _days(300)
    res = ei.analyze(days, {"REAL": {5: _series(days, 0.02, 0.05, 2, 4, cost=0.004)}}, reps=100)
    text = ei.format_text({"family_size": {"all": 1}, "params": {"basis": "x"}, "results": {"all": res}}, "all")
    assert "REAL" in text and "None" not in text


def test_the_floor_is_thirty_independent_blocks_so_120_signal_days_are_not_tested():
    assert ei.MIN_DAYS == 150 and ei.MIN_N == 100
    days = _days(300)
    short = {"n": [2.0] * 120 + [0.0] * 180, "g": [0.2] * 120 + [0.0] * 180, "c": [0.0] * 300}
    out = ei.analyze(days, {"SHORT": {5: short}, "LONG": {5: _series(days, 0.02, 0.05, 2, 9, cost=0.004)}}, reps=100)
    assert out["SHORT"][5]["verdict"] == ei.THIN and out["SHORT"][5]["gross"]["p"] is None
    assert out["LONG"][5]["gross"]["p"] is not None


def test_liquid_scope_is_measured_against_the_liquid_market_not_the_all_stocks_average():
    days = _days(5)
    rows = {5: [("A", days[0], True, 2, 0.10, 0.01, 0.20, 0.05, 0.16, 0.01)]}     # vs all: 0.10; vs liquid peers: 0.16 (market 0.05 -> 0.01)
    allp, liqp = ei.arrays(days, rows, scope="all")["A"][5], ei.arrays(days, rows, scope="liquid")["A"][5]
    assert allp["g"][0] == pytest.approx(0.10) and allp["mk"][0] == pytest.approx(0.05)
    assert liqp["g"][0] == pytest.approx(0.16) and liqp["mk"][0] == pytest.approx(0.01)
    assert liqp["r"][0] == allp["r"][0] and liqp["c"][0] == allp["c"][0]            # the raw return and the cost do not change


def test_sql_builds_the_liquid_benchmark_from_stored_rows_only():
    sql = ei._sql(5)
    assert "lq AS" in sql and "avg(r5)" in sql and "value >= %(liq)s" in sql and "FROM ret2_daily" in sql
    assert "COALESCE(lq.avg_r, m.ret2_h5_all)" in sql                              # a day with no liquid stock falls back to the whole market
    assert "LEFT JOIN lq ON lq.session_date = e.session_date" in sql
    assert "vektorgauss" not in sql.lower() and "feed" not in sql.lower()          # database only: no feed call, no quota
