"""vg.outcomes2: the pure pieces of outcome v2, on the real cases that motivated it (audit 2026-11-07)."""

import pytest

from vg import outcomes2 as o2


def test_an_ordinary_day_has_no_factor():
    assert o2.day_factor(3010.0, 3010.0) == 1.0
    assert o2.day_factor(3010.0, 3000.0) == 1.0          # 0.3%: a rounding difference, not a corporate action


def test_the_ex_rights_day_uses_the_theoretical_price_idx_set():
    # FORU, 22-Sep-2026: cum-rights close 2,560, IDX reference price 131 (theoretical ex-rights price).
    f = o2.day_factor(131.0, 2560.0)
    assert f == pytest.approx(131 / 2560)
    # Bought at 2,560 the day before, 236 two days later: on the theoretical basis that is a GAIN, not the -90.8% raw move.
    assert o2.adjusted_return(2560.0, 236.0, [f, 1.0]) == pytest.approx(236 / 131 - 1)
    assert o2.adjusted_return(2560.0, 236.0, [f, 1.0]) > 0


def test_a_real_split_and_a_placement_that_idx_did_not_price():
    # PBSA 1:2 split, 14-Oct-2026: reference price 845 -> 422.
    assert o2.day_factor(422.0, 845.0) == pytest.approx(422 / 845)
    # BUVA, 22-Oct-2026: listed shares x1.141 but the reference price stayed 322 -> no factor (v1 applied x1.141).
    assert o2.day_factor(322.0, 322.0) == 1.0


def test_cash_dividend_factor_multiplies_in():
    assert o2.day_factor(1000.0, 1000.0, 0.97) == pytest.approx(0.97)
    assert o2.adjusted_return(1000.0, 970.0, [0.97]) == pytest.approx(0.0)       # the drop by the dividend is not a loss


def test_entry_needs_a_real_trade_on_the_entry_day():
    assert o2.entry_vwap(1_000_000.0, 1000.0, 990.0, 1010.0) == pytest.approx(1000.0)
    assert o2.entry_vwap(0.0, 0.0, 990.0, 1010.0) is None                         # nobody traded: no entry, not a guess
    assert o2.entry_vwap(1_500_000.0, 1000.0, 990.0, 1010.0) is None              # VWAP 1,500 outside 990-1,010: bad bar


def test_missing_prices_give_none():
    assert o2.adjusted_return(None, 100.0, []) is None
    assert o2.adjusted_return(100.0, None, []) is None


def test_the_sql_uses_only_idx_reference_prices_and_one_formula_for_tags_and_benchmark():
    # Tier-3 fallback bars carry a prev adjusted for LATER corporate actions (FORU 14-Sep: 190.36); they must never be a factor.
    assert "source_tier = 0" in o2._GRID
    # Tag rows and the benchmark are both built from this one _RETURNS query (VWAP of t+1 for every horizon, close-entry variant).
    assert o2._RETURNS.count("e.vwap") == 5 and "rc5" in o2._RETURNS   # r1, r3, r5, r10, r20


def test_a_row_with_an_entry_but_no_10_day_exit_stays_pending():
    # audit stage 1 #5 (20 Nov 2026): ret2_at used to be set as soon as the t+10 session existed, so a missing exit bar that night left
    # ret2_h10 NULL forever. Done now means: the 10-day return exists, or there is no entry at all (r1 NULL).
    assert o2._DONE == "CASE WHEN r.r10 IS NOT NULL OR r.r1 IS NULL THEN now() END"
    import inspect
    src = inspect.getsource(o2.backfill)
    assert src.count("ret2_at = {_DONE}") == 2 and "ret2_at = now()" not in src    # signal_log AND signal_snapshot


def _done(r1, r10):
    """The CASE above, in Python: True = marked done tonight."""
    return r10 is not None or r1 is None


def test_done_rule_cases():
    assert _done(0.01, 0.05)            # full outcome
    assert _done(None, None)            # no entry on t+1: never changes, done
    assert not _done(0.01, None)        # entry, exit bar missing tonight: look again tomorrow


# ---- locked limit-up entry (audit stage 1 #4, 20 Nov 2026) -----------------------------------------------------------------------

def test_an_entry_day_locked_limit_up_has_no_entry():
    # one price all day (high == low), +25% over the reference price: a queue at ARA, a new buyer is not filled
    assert o2.entry_vwap(value=1250.0 * 1000, volume=1000, low=1250.0, high=1250.0, prev=1000.0, close=1250.0) is None


def test_the_lock_threshold_is_5_percent_by_default_and_18_for_the_sensitivity_run():
    kw = {"value": 105.0 * 10, "volume": 10, "low": 105.0, "high": 105.0, "prev": 100.0, "close": 105.0}    # exactly +5%, one price
    assert o2.LOCK_UP == 0.05 and o2.LOCK_UP_SENSITIVITY == 0.18
    assert o2.entry_vwap(**kw) is None
    assert o2.entry_vwap(**kw, lock=o2.LOCK_UP_SENSITIVITY) == 105.0      # not locked at the strict 18% line
    assert o2.entry_vwap(**{**kw, "value": 104.0 * 10, "low": 104.0, "high": 104.0, "close": 104.0}) == 104.0   # +4%: below the line


def test_single_price_days_that_are_not_up_keep_their_entry():
    assert o2.entry_vwap(value=900.0, volume=10, low=90.0, high=90.0, prev=100.0, close=90.0) == 90.0      # locked DOWN: sellers queue, buyable
    assert o2.entry_vwap(value=1000.0, volume=10, low=100.0, high=100.0, prev=100.0, close=100.0) == 100.0  # flat single trade
    assert o2.entry_vwap(value=1100.0, volume=10, low=105.0, high=112.0, prev=100.0, close=111.0) == 110.0  # up 11% but traded a range


def test_old_callers_without_prev_and_close_are_unchanged():
    # risk_eval / zones_research pass four arguments only: no lock test, exactly the old result
    assert o2.entry_vwap(1250.0 * 1000, 1000, 1250.0, 1250.0) == 1250.0


def test_the_sql_applies_the_same_lock_rule_to_the_entry_vwap_only():
    sql = o2._grid_sql()
    assert "AND NOT (high = low AND prev > 0 AND close >= prev * (1 + 0.05))" in sql
    assert "prev::float8 AS prev" in sql and "b.prev" in sql
    assert "1 + 0.18" in o2._grid_sql(lock=o2.LOCK_UP_SENSITIVITY)
    # exits read close_ff, never vwap: the lock rule cannot touch an exit
    assert o2._RETURNS.count(".vwap") == o2._RETURNS.count("e.vwap")


def test_ret2_daily_carries_whether_the_5_day_exit_traded():
    assert "COALESCE(x5.volume > 0, false) AS x5_traded" in o2._RETURNS
    import inspect
    assert "rc5, r20, x5_traded)" in inspect.getsource(o2.backfill)
    from pathlib import Path
    assert "ALTER TABLE ret2_daily ADD COLUMN IF NOT EXISTS x5_traded BOOLEAN" in (Path(__file__).parents[1] / "db" / "schema.sql").read_text()


def test_lock_report_is_rolled_back():
    import inspect
    src = inspect.getsource(o2.lock_report)
    assert "conn.rollback()" in src and "INSERT" not in src and "UPDATE" not in src and "TRUNCATE" not in src
