"""Sensitivity grid, risk-parity portfolio in Rupiah and the sampling / horizon plumbing of vg.risk_eval (audit stage 2)."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from vg import risk, risk_eval
from vg.risk_eval import Bar, Sig

D0 = date(2026, 1, 5)


def B(o, h, l, c):  # noqa: E741
    return Bar(o, h, l, c)


def _flat(n, price=100.0):
    return [B(price, price + 1, price - 1, price)] * n


def _days(n):
    return [D0 + timedelta(days=i) for i in range(n)]


# ---- horizon and weights in evaluate ---------------------------------------------------------------------------------------------

def test_a_shorter_horizon_uses_only_its_first_bars_and_needs_only_that_many():
    bars = _flat(4) + [B(100, 100.5, 99.5, 130)] + _flat(15, 100)           # a spike at the close of bar 5, then flat
    sig = Sig(D0, "A", "T", True)
    five = risk_eval.evaluate([(sig, 100.0, 5.0, bars)], horizon=5)[("T", "all")]
    ten = risk_eval.evaluate([(sig, 100.0, 5.0, bars)], horizon=10)[("T", "all")]
    assert five.hold_net_sum == pytest.approx(0.30 - risk_eval.ROUND_TRIP_COST)             # closes at bar 5: +30%
    assert ten.hold_net_sum == pytest.approx(-risk_eval.ROUND_TRIP_COST)                    # by bar 10 it is back at 100
    assert risk_eval.evaluate([(sig, 100.0, 5.0, _flat(4))], horizon=5) == {}                # 4 bars: not matured for 5
    assert ("T", "all") in risk_eval.evaluate([(sig, 100.0, 5.0, _flat(5))], horizon=5)


def test_entry_and_path_honours_the_horizon_for_both_entry_modes():
    from datetime import timedelta as td

    rows = [(D0 + td(days=k), B(100, 101, 99, 100)) for k in range(30)]
    assert len(risk_eval.entry_and_path(rows, None, 2, "close", 20)[2]) == 20
    assert risk_eval.entry_and_path(rows, None, 12, "close", 20) is None                     # 12 + 20 > 29
    vw = [100.0] * 30
    assert len(risk_eval.entry_and_path(rows, vw, 2, "vwap", 5)[2]) == 5


def test_risk_parity_weights_are_the_inverse_of_the_stop_distance_as_a_share_of_entry():
    sigs = [(Sig(D0, "A", "T", True), 100.0, 5.0, _flat(10)), (Sig(D0, "B", "T", True), 100.0, 2.5, _flat(10))]   # stops 90 and 95
    day = risk_eval.evaluate(sigs)[("T", "all")].days[D0]
    assert day.w == pytest.approx(10 + 20)                                                     # 1/0.10 + 1/0.05
    assert day.whold == pytest.approx(30 * -risk_eval.ROUND_TRIP_COST)                        # flat bars: each trade just pays the cost


# ---- the Rupiah portfolio ------------------------------------------------------------------------------------------------------------

def _book():
    """A baseline of flat trades on 15 sessions, and pattern P on the first session only: A gains 10%, B loses 5% (stops 10% / 5% away)."""
    base = [(Sig(d, "Z%d" % i, risk_eval.BASELINE, True), 100.0, 5.0, _flat(10)) for i, d in enumerate(_days(15))]
    a = (Sig(D0, "A", "P", True), 100.0, 5.0, _flat(9) + [B(100, 111, 99, 110)])
    b = (Sig(D0, "B", "P", True), 100.0, 2.5, _flat(9) + [B(100, 101, 94, 95)])
    return risk_eval.evaluate(base + [a, b])


def test_risk_parity_cohort_return_is_the_weighted_average_and_differs_from_equal_weight():
    c = risk_eval.cost = risk_eval.ROUND_TRIP_COST
    out = risk_eval.risk_parity_portfolios(_book(), "all", capital=100_000_000)
    p = out["P"]["hold"]
    rp_ret = (10 * (0.10 - c) + 20 * (-0.05 - c)) / 30          # the 5%-stop trade gets twice the weight of the 10%-stop trade
    ew_ret = ((0.10 - c) + (-0.05 - c)) / 2
    assert rp_ret < 0 < ew_ret                                   # equal weights flatter this cohort; risk parity does not
    assert p["rp"]["end"] == pytest.approx(1 + rp_ret / 10) and p["ew"]["end"] == pytest.approx(1 + ew_ret / 10)   # a 10-session slot
    assert p["final_idr"] == pytest.approx(100_000_000 * (1 + rp_ret / 10))
    assert out["P"]["n"] == 2 and out["P"]["days"] == 1 and out["P"]["thin"] is True       # one session: shown, never called a result
    assert out[risk_eval.BASELINE]["hold"]["rp"]["end"] < 1                                  # flat market, pure cost: the book shrinks


def test_the_portfolio_reports_the_share_of_trades_in_stocks_below_the_liquidity_line():
    sigs = [(Sig(D0 + timedelta(days=i), "S", "P", i % 4 == 0), 100.0, 5.0, _flat(10)) for i in range(8)]       # 2 of 8 liquid
    sigs += [(Sig(d, "Z", risk_eval.BASELINE, True), 100.0, 5.0, _flat(10)) for d in _days(8)]
    out = risk_eval.risk_parity_portfolios(risk_eval.evaluate(sigs), "all")
    assert out["P"]["illiquid_share"] == pytest.approx(0.75) and out[risk_eval.BASELINE]["illiquid_share"] == pytest.approx(0.0)


def test_a_scope_without_a_baseline_gives_an_empty_portfolio_and_the_snapshot_stays_json_safe():
    only = risk_eval.evaluate([(Sig(D0, "A", "P", True), 100.0, 5.0, _flat(10))])
    assert risk_eval.risk_parity_portfolios(only, "all") == {}
    payload = json.loads(json.dumps(risk_eval.snapshot_payload(_book(), (D0, D0), min_n=1, reps=None)))
    assert payload["capital_idr"] == 100_000_000 and set(payload["portfolio"]) == {"all", "liquid"} and payload["grid"] is None
    assert payload["portfolio"]["all"]["P"]["hold"]["final_idr"] > 0 and "2" in payload["portfolio"]["all"]["P"]


# ---- loading with sampling and without patterns ------------------------------------------------------------------------------------

class _Cur:
    """Stocks A and B with 40 flat bars each and one baseline signal per bar of the first 8 sessions; a pattern query must not be made."""

    def __init__(self, log):
        self.log, self.rows = log, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append(sql.split(" FROM ")[0][:40])
        days = [D0 + timedelta(days=i) for i in range(40)]
        if "min(session_date)" in sql:
            self.rows = [(D0,)]
        elif sql.startswith("SELECT DISTINCT ticker FROM signal_components"):
            self.rows = [("A",), ("B",)]
        elif "FROM price_bars b LEFT JOIN price_adj" in sql:
            self.rows = [(tk, d, 100.0, 101.0, 99.0, 100.0, 1, 1e9, 1e7, 100.0) for tk in params[1] for d in days]   # last: prev
        elif "FROM signal_components sc" in sql:
            self.rows = [(d, tk, 5.0, 6e9) for tk in params[-1] for d in days[:8]]   # (since, FREEZE_SINCE, chunk)
        elif "FROM signal_log sl" in sql:
            raise AssertionError("the pattern query must not run when patterns=False")
        else:
            raise AssertionError(sql)

    def fetchone(self):
        return self.rows[0]

    def fetchall(self):
        return self.rows


class _Conn:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return _Cur(self.log)


def test_iter_inputs_can_skip_the_patterns_sample_every_nth_session_and_load_the_longest_horizon(monkeypatch):
    import vg.db

    log = []
    monkeypatch.setattr(vg.db, "connect", lambda: _Conn(log))
    everything = [s for batch, _w in risk_eval.iter_inputs(patterns=False, horizon=20) for s in batch]
    assert len(everything) == 16 and all(len(s[3]) == 20 for s in everything)                  # 2 stocks x 8 sessions, 20 later bars each
    sampled = [s for batch, _w in risk_eval.iter_inputs(patterns=False, horizon=20, sample=3) for s in batch]
    assert len(sampled) == 2 * 3 and {s[0].day for s in sampled} == {D0, D0 + timedelta(days=3), D0 + timedelta(days=6)}
    assert not any("signal_log" in q for q in log)
    assert list(risk_eval.iter_inputs(with_baseline=False, patterns=False)) == []             # nothing asked for, nothing loaded


# ---- the grid ----------------------------------------------------------------------------------------------------------------------------

def test_the_grid_replays_every_combination_on_the_same_signals_and_reports_no_cell_above_zero_for_a_flat_market(monkeypatch):
    import vg.db

    monkeypatch.setattr(vg.db, "connect", lambda: _Conn([]))
    grid = risk_eval.grid_run(sample=1)
    assert grid["horizons"] == [5, 10, 20] and grid["stops_atr"] == [1.0, 1.5, 2.0, 3.0] and grid["n_signals"] == 16
    assert len(grid["rows"]) == 12 * 2                                                          # 12 combinations x two scopes
    assert {(r["k"], r["horizon"]) for r in grid["rows"]} == {(k, h) for k in (1.0, 1.5, 2.0, 3.0) for h in (5, 10, 20)}
    assert all(r["n"] == 16 for r in grid["rows"] if r["scope"] == "all")                       # every cell sees the same signals
    cells = risk_eval.grid_cells(grid, "all")
    assert len(cells) == 12 * 4 and all(c[3] <= 0 for c in cells)                                # hold + 1R/2R/3R per combination; pure cost
    json.dumps(grid)


def test_the_grid_text_names_the_best_cell_and_the_count_above_zero(monkeypatch):
    import vg.db

    monkeypatch.setattr(vg.db, "connect", lambda: _Conn([]))
    text = risk_eval.format_grid(risk_eval.grid_run(sample=1), "all")
    assert "cells above zero after costs: 0 of 48" in text and "best:" in text and "ATR" in text and "None" not in text
    assert risk_eval.format_grid(None) == "no grid" and risk_eval.grid_cells(None) == []


def test_a_wide_stop_beyond_the_25_percent_cap_is_skipped_so_n_differs_between_stop_distances(monkeypatch):
    import vg.db

    class WideCur(_Cur):
        def execute(self, sql, params=None):
            super().execute(sql, params)
            if "FROM signal_components sc" in sql:
                self.rows = [(d, tk, 9.0, 6e9) for tk in params[-1] for d in [D0 + timedelta(days=i) for i in range(8)]]   # ATR 9%

    class WideConn(_Conn):
        def cursor(self):
            return WideCur(self.log)

    monkeypatch.setattr(vg.db, "connect", lambda: WideConn([]))
    rows = {(r["k"], r["horizon"]): r["n"] for r in risk_eval.grid_run(sample=1)["rows"] if r["scope"] == "all"}
    assert rows[(1.0, 10)] == 16 and rows[(2.0, 10)] == 16                                     # 9% and 18% stops are inside the cap
    assert (3.0, 10) not in rows                                                                # a 27% stop is not: no trade at all (risk.build_plan)
    assert risk.MAX_STOP_PCT == 0.25
