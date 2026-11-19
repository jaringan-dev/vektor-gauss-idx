"""vg.holders_research: the number-of-shareholders test. The SQL cannot run without Postgres here, so these tests pin the rules the
pre-registration fixes (no look-ahead, the cut-offs, the exclusions), the guard that stops the measuring before the freeze, and the way
the rows reach research.py. The query itself was checked on the VPS database with `vg research-holders --coverage` (counts only)."""
from __future__ import annotations

import pytest

from vg import holders_research as hr
from vg import research


def test_the_rules_are_the_pre_registered_ones():
    assert (hr.QUANTILE_LO, hr.QUANTILE_HI, hr.MAX_ABS_CHG) == (0.2, 0.8, 0.5)
    assert (hr.REF_DAYS, hr.MIN_REF, hr.PRICE_WINDOW) == (90, 100, 20)
    assert hr.TAGS == ("HOLD-DOWN", "HOLD-DOWN-FLAT", "HOLD-UP") and hr.HORIZONS == (5, 20)
    assert hr.Q_PASS == pytest.approx(0.05) and hr.Q_PASS == research.Q_MAX / 2     # the 0.10 line split over the two horizons


def test_the_percentiles_come_only_from_reports_announced_before_the_flag_day():
    sql = hr.SIGNALS
    assert "r.t < d.t" in sql and f"r.t >= d.t - {hr.REF_DAYS}" in sql             # strictly earlier flag days, a trailing window
    assert "r.liq AND r.basis = d.basis" in sql                                     # liquid reports of the same template basis
    assert f"HAVING count(*) >= {hr.MIN_REF}" in sql                                # no reference, no flag
    assert "PARTITION BY month_end" not in sql and "ntile(" not in sql               # never ranked inside the same month's cross-section


def test_the_flag_day_is_the_first_session_on_or_after_the_announcement():
    sql = hr.SIGNALS
    assert "min(s.session_date) FROM si s WHERE s.session_date >= f.announced_at::date" in sql
    assert "f.holders::float8 / f.holders_prev - 1 AS chg" in sql                   # one report, one definition


def test_exclusions_and_the_three_tags():
    sql = hr.SIGNALS
    assert "f.holders > 0 AND f.holders_prev > 0 AND f.holders_basis IS NOT NULL" in sql
    assert f"abs(chg) < {hr.MAX_ABS_CHG!r}" in sql
    assert "'HOLD-DOWN' AS tag FROM sig WHERE chg <= lo" in sql
    assert "'HOLD-DOWN-FLAT' FROM sig WHERE chg <= lo AND pchg > plo AND pchg <= phi" in sql      # quintiles 2-4 of the price change
    assert "'HOLD-UP' FROM sig WHERE chg >= hi" in sql


def test_the_price_change_stops_at_the_close_before_the_flag_day_and_the_cutoffs_come_from_liquid_stocks():
    sql = hr.SIGNALS
    assert "s1.i = fdi.i - 1" in sql and f"s21.i = fdi.i - {hr.PRICE_WINDOW + 1}" in sql     # t-21 .. t-1 = 20 sessions, nothing from t onward
    assert "FILTER (WHERE liq)" in sql and "price_bars_adj" in sql


def test_coverage_reads_no_returns_and_no_future_columns():
    sql = hr.COVERAGE
    assert "ret2_daily" not in sql and "r20" not in sql and "r5" not in sql and "ret2_" not in sql
    for name in ("reports_total", "holders_usable", "extreme_left_out", "liquid_reports", "hold_down_flat_liquid", "flag_days_down_flat_liquid"):
        assert name in sql


def test_no_literal_percent_sign_that_psycopg_would_read_as_a_parameter():
    assert "%" not in hr.SIGNALS and "%" not in hr.COVERAGE


@pytest.mark.parametrize("h, col", [(5, "r5"), (20, "r20")])
def test_the_source_supplies_the_horizon_return_under_the_historical_name(h, col):
    src = hr.source(h)
    assert f"r.{col} AS ret2_h5" in src and f"WHERE r.{col} IS NOT NULL" in src
    assert "JOIN ret2_daily r ON r.session_date = g.session_date AND r.ticker = g.ticker" in src
    sql = research._sql(src, horizon=h)                      # and research.py can embed it at that horizon
    assert "CREATE TEMP TABLE r_sb" in sql and "HOLD-DOWN-FLAT" in sql
    assert ("r.r20 AS r5," in sql) == (h == 20)


def test_an_unknown_horizon_is_refused():
    with pytest.raises(ValueError):
        hr.source(10)


def test_run_refuses_until_the_preregistration_is_frozen(monkeypatch):
    monkeypatch.setattr(hr, "PREREGISTRATION_FROZEN", None)
    monkeypatch.setattr(research, "run", lambda *a, **k: pytest.fail("research.run must not be reached before the freeze"))
    with pytest.raises(RuntimeError, match="not frozen"):
        hr.run()


def test_run_measures_both_horizons_once_frozen_on_in_sample_flag_days_only(monkeypatch):
    calls = []
    monkeypatch.setattr(hr, "PREREGISTRATION_FROZEN", "test-freeze")
    monkeypatch.setattr(research, "run", lambda since, **k: calls.append((since, k["horizon"], k["source"])) or {"results": {}})
    with pytest.raises(RuntimeError, match="backfill"):
        hr.run(reps=10)                                                                 # frozen, but the backfill is not confirmed
    assert calls == []
    out = hr.run(backfill_complete=True, reps=10)
    assert [c[1] for c in calls] == [5, 20] and all(c[0] is None for c in calls)            # no forward window in the in-sample run
    assert calls[0][2] == hr.source(5, until=hr.IN_SAMPLE_UNTIL) and calls[1][2] == hr.source(20, until=hr.IN_SAMPLE_UNTIL)
    assert "g.session_date <= DATE '2026-11-20'" in calls[1][2]
    assert out["frozen"] == "test-freeze" and set(out["horizons"]) == {5, 20} and out["q_pass"] == hr.Q_PASS


def test_the_freeze_is_recorded():
    from datetime import date

    assert hr.PREREGISTRATION_FROZEN and "2026-11-20" in hr.PREREGISTRATION_FROZEN
    assert hr.IN_SAMPLE_UNTIL == date(2026, 11, 20) and hr.FORWARD_SINCE == date(2026, 11, 23)     # Mon after the Fri freeze
    assert hr.MIN_BLOCKS_H20 == 25
    assert "g.session_date <=" not in hr.source(5)                                                     # no cut unless asked


def test_the_cli_refuses_the_measuring_before_the_freeze_but_not_the_coverage_option(monkeypatch):
    from vg import __main__ as cli

    monkeypatch.setattr(hr, "PREREGISTRATION_FROZEN", None)
    with pytest.raises(RuntimeError, match="not frozen"):
        cli.main(["research-holders"])
    monkeypatch.setattr(hr, "coverage", lambda: {"reports_total": 1})
    assert cli.main(["research-holders", "--coverage"]) == 0
    monkeypatch.setattr(hr, "PREREGISTRATION_FROZEN", "test-freeze")
    monkeypatch.setattr(research, "run", lambda *a, **k: pytest.fail("research.run must not be reached without --backfill-complete"))
    with pytest.raises(RuntimeError, match="backfill"):
        cli.main(["research-holders"])


def test_horizon_20_needs_25_blocks_with_a_signal():
    good = {"strength": "Candidate: x", "q_net": 0.01}
    assert hr.passes({**good, "signal_blocks": 25}, 20) and hr.data_verdict({**good, "signal_blocks": 25}, 20) is None
    assert not hr.passes({**good, "signal_blocks": 24}, 20) and hr.data_verdict({**good, "signal_blocks": 24}, 20) == "too little data"
    assert not hr.passes(good, 20)                                                     # missing count = too little data
    assert hr.passes(good, 5) and hr.data_verdict(good, 5) is None                     # horizon 5 keeps research's own floor


def test_signal_blocks_counts_distinct_calendar_blocks():
    assert research.signal_blocks([0] * 40, 20) == 0
    assert research.signal_blocks([1, 1, 1] + [0] * 37, 20) == 1                       # three days in one block = one block
    assert research.signal_blocks([1] + [0] * 19 + [0] * 19 + [1], 20) == 2            # day 0 and day 39
    assert research.signal_blocks([0] * 19 + [1, 1], 20) == 2                          # days 19 and 20 straddle a boundary


def test_the_pass_rule_needs_a_candidate_verdict_and_the_stricter_q():
    assert hr.passes({"strength": "Candidate: x", "q_net": 0.04})
    assert not hr.passes({"strength": "Candidate: x", "q_net": 0.07})          # under 0.10 but not under 0.05
    assert not hr.passes({"strength": "No evidence of an edge", "q_net": 0.01})
    assert not hr.passes({"strength": "Candidate: x", "q_net": None})
