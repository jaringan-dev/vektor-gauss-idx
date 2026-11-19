"""Descriptive price zones (src/vg/zones.py): hand-checkable series, no database."""

from datetime import date, timedelta

import pytest

from vg import zones
from vg.risk_eval import Bar


def _rows(n, low_of=lambda i: 98.0, high_of=lambda i: 102.0, close=100.0):
    d0 = date(2024, 1, 1)
    return [(d0 + timedelta(days=i), Bar(close, high_of(i), low_of(i), close)) for i in range(n)]


def test_a_flat_stock_has_the_same_excursion_in_every_window():
    w = zones.windows(_rows(40), 5)
    assert len(w) == 35                                     # the last 5 sessions have no full path
    assert {(round(m, 6), round(f, 6)) for _d, m, f in w} == {(-0.02, 0.02)}


def test_windows_match_a_brute_force_replay():
    rows = _rows(60, low_of=lambda i: 100.0 - (i % 7), high_of=lambda i: 100.0 + (i % 4))
    got = zones.windows(rows, 5)
    for k, (_d, mae, mfe) in enumerate(got):
        path = range(k + 1, k + 6)
        assert mae == pytest.approx(min(100.0 - (j % 7) for j in path) / 100.0 - 1)
        assert mfe == pytest.approx(max(100.0 + (j % 4) for j in path) / 100.0 - 1)


def test_levels_are_quantiles_of_the_stocks_own_history_snapped_to_the_tick():
    rows = _rows(400, low_of=lambda i: 100.0 - (i % 10), high_of=lambda i: 100.0 + (i % 5))
    z = zones.zones_for(rows, 5, ref=1000.0)
    assert z is not None and z.horizon == 5
    assert [lv.touched for lv in z.lows] == [0.10, 0.20] and [lv.touched for lv in z.highs] == [0.50, 0.25]
    assert z.lows[0].pct <= z.lows[1].pct < 0                # the 10% level is deeper than the 20% level
    assert z.highs[1].pct >= z.highs[0].pct > 0              # the 25% level is higher than the 50% level
    assert z.lows[0].price % 5 == 0 and z.highs[0].price % 5 == 0   # tick of 5 between 500 and 2000
    assert z.independent == pytest.approx(z.n / 5)


def test_a_thin_history_gets_no_zones():
    assert zones.zones_for(_rows(60), 10) is None            # 50 windows < MIN_WINDOWS


def test_only_the_lookback_is_used():
    rows = _rows(zones.LOOKBACK + 400)
    z = zones.zones_for(rows, 10)
    assert z.n <= zones.LOOKBACK


def test_bars_from_applies_the_split_factor_and_drops_unusable_rows():
    d = date(2024, 1, 2)
    out = zones.bars_from([(d, 50.0, 55.0, 45.0, 52.0, 2), (d, None, None, 45.0, 52.0, 1), (d, 10.0, 11.0, 9.0, 0.0, 1)])
    assert len(out) == 1 and out[0][1] == Bar(100.0, 110.0, 90.0, 104.0)


def test_regular_vwap_takes_the_negotiated_board_out_and_adjusts_for_splits():
    d = date(2024, 1, 2)
    days = [(d, 1_000_000_000.0, 1_000_000.0, 200_000_000.0, 100_000.0, 1)]      # regular: 800 M / 900 k sh = 888.89
    assert zones.regular_vwap(days, 1) == pytest.approx(800_000_000 / 900_000)
    assert zones.regular_vwap([(d, 1_000_000.0, 1_000.0, 0.0, 0.0, 2)], 1) == pytest.approx(2000.0)   # 1000 raw x 2
    assert zones.regular_vwap([(d, None, None, None, None, 1)], 1) is None
    assert zones.regular_vwap(days, 4) is None                # one day of four wanted: fewer than half


def test_broker_cost_is_value_weighted_over_the_top_buyers_only():
    d1, d2 = date(2024, 1, 2), date(2024, 1, 3)
    ladder = [(d1, "AA", 600.0, 1.0, 100.0), (d1, "BB", 400.0, 1.0, 200.0), (d1, "CC", 1.0, 1.0, 1.0),
              (d2, "AA", 600.0, 1.0, 100.0), (d2, "BB", 400.0, 1.0, 200.0)]
    got = zones.broker_cost(ladder, {}, 2, top_n=2)
    assert got == pytest.approx(125.0)
    assert zones.broker_cost(ladder, {d1: 2, d2: 2}, 2, top_n=2) == pytest.approx(250.0)           # adjusted shares halve
    assert zones.broker_cost(ladder, {}, 10, top_n=2) is None                                       # 2 days of 10 wanted


def test_the_entry_zone_says_where_the_close_sits_without_advice():
    z = zones.entry_zone(1000.0, 1100.0, 1200.0)
    assert z["lo"] == 1000 and z["hi"] == 1100 and z["where"] == "above" and z["gap"] == pytest.approx(1200 / 1100 - 1)
    assert zones.entry_zone(1000.0, 1100.0, 1050.0)["where"] == "inside"
    assert zones.entry_zone(1000.0, 1100.0, 900.0)["where"] == "below"
    assert zones.entry_zone(None, None, 1000.0) is None
    assert zones.entry_zone(None, 1000.0, 1000.0)["lo"] == 1000
