"""Technical measures (vg.technical): pure functions on synthetic bars, checked against hand-computed values and a published example."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from vg import smc_features
from vg import technical as T

# Wilder's RSI worked example as published by StockCharts ("RSI" ChartSchool article). Their table rounds the average gain / loss to
# two decimals before dividing (0.24 / 0.10 -> 70.53); computed without rounding the first value is 70.46. Tolerance 0.1 covers that.
WILDER = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46.00, 46.03,
          46.41, 46.22, 45.64, 46.21, 46.25, 45.71, 46.46, 45.78, 45.35, 44.03, 44.18, 44.22, 44.57, 43.42, 42.66, 43.13]
WILDER_RSI = [70.53, 66.32, 66.55, 69.41, 66.36, 57.97, 62.93, 63.26, 56.06, 62.38, 54.71, 50.42, 39.99, 41.46, 41.87, 45.46,
              37.30, 33.08, 37.77]


def rows(closes, *, volume=1000.0, start=date(2026, 1, 1)):
    """Bars with high = close + 1, low = close - 1, open = close."""
    return [(start + timedelta(days=i), c, c + 1, c - 1, c, volume) for i, c in enumerate(closes)]


def test_sma_and_ema_seed():
    assert T.sma([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]
    e = T.ema([1, 2, 3, 4, 5], 3)
    assert e[:2] == [None, None] and e[2] == 2.0           # seeded with the SMA of the first 3
    assert e[3] == pytest.approx(2.0 + 0.5 * (4 - 2.0))     # alpha = 2 / (3 + 1)
    assert e[4] == pytest.approx(3.0 + 0.5 * (5 - 3.0))
    assert T.ema([None, None, 1, 2, 3], 3) == [None, None, None, None, 2.0]   # leading Nones skipped (the MACD signal line)


def test_rsi_matches_the_published_wilder_example():
    got = [x for x in T.rsi(WILDER) if x is not None]
    assert len(got) == len(WILDER_RSI)
    for g, want in zip(got, WILDER_RSI, strict=True):
        assert g == pytest.approx(want, abs=0.1)


def test_rsi_hand_computed_and_edges():
    # n = 2: changes +2, -1 -> gain 1.0, loss 0.5 -> RSI 66.67; next change +1 -> gain (1*1+1)/2 = 1, loss 0.25 -> 80
    r = T.rsi([10, 12, 11, 12], n=2)
    assert r[:2] == [None, None]
    assert r[2] == pytest.approx(100 - 100 / (1 + 1.0 / 0.5))
    assert r[3] == pytest.approx(80.0)
    assert T.rsi([1, 2, 3, 4], n=2)[-1] == 100.0          # no losses
    assert T.rsi([5, 5, 5, 5], n=2)[-1] == 50.0           # neither
    assert T.rsi([4, 3, 2, 1], n=2)[-1] == 0.0
    assert T.rsi([1, 2], n=14) == [None, None]


def test_macd_on_a_straight_line_is_exact():
    # For x_t = a + b t an SMA-seeded EMA(n) is exactly x_t - b (n - 1) / 2 from its first value on, so MACD(12, 26) = 7b exactly,
    # the signal line is 7b, and the histogram is 0.
    b = 3.0
    line, sig, hist = T.macd([100 + b * t for t in range(60)])
    assert line[24] is None and line[25] == pytest.approx(7 * b)
    assert sig[32] is None and sig[33] == pytest.approx(7 * b)
    assert hist[-1] == pytest.approx(0.0, abs=1e-9)


def test_bollinger_hand_computed():
    mid, up, lo, wd = T.bollinger([1, 2, 3, 4], n=4, k=2)
    sd = (sum((x - 2.5) ** 2 for x in (1, 2, 3, 4)) / 4) ** 0.5   # population: sqrt(1.25)
    assert mid[3] == 2.5 and up[3] == pytest.approx(2.5 + 2 * sd) and lo[3] == pytest.approx(2.5 - 2 * sd)
    assert wd[3] == pytest.approx(4 * sd / 2.5)
    assert mid[:3] == [None, None, None]


def test_obv_volume_ratio_swing():
    assert T.obv([10, 11, 11, 10], [5, 7, 9, 4]) == [0.0, 7.0, 7.0, 3.0]
    vr = T.volume_ratio([10, 10, 30], n=2)
    assert vr == [None, None, 3.0]                       # 30 / mean(10, 10): today's volume is not in the base
    assert T.volume_ratio([0, 0, 5], n=2)[-1] is None    # no base
    hi, lo = T.swing([5, 9, 7, 6], [1, 2, 3, 4], n=2)
    assert hi == [None, None, 9, 9] and lo == [None, None, 1, 2]   # the window ends the day BEFORE t


def test_sessions_without_trades_are_dropped():
    good = rows([100.0 + i for i in range(30)])
    holes = list(good)
    holes.insert(10, (date(2025, 12, 31), 0, 0, 0, 109.0, 0))          # IDX writes a no-trade session as high = low = 0, volume 0
    holes.insert(20, (date(2025, 12, 30), None, None, None, None, None))
    assert T.traded(holes) == T.traded(good)
    assert T.snapshot(holes) == T.snapshot(good)


def test_atr_is_the_shared_smc_definition():
    r = rows([100.0] * 30)
    s = T.snapshot(r)
    h, lo, c = [x[2] for x in r], [x[3] for x in r], [x[4] for x in r]
    assert s["atr14"] == smc_features.atr(h, lo, c)[-1] == 2.0
    assert s["atr_pct"] == pytest.approx(0.02)


def test_snapshot_missing_history_is_none_not_zero():
    s = T.snapshot(rows([100.0 + i for i in range(30)]))
    assert s["sessions"] == 30 and s["close"] == 129.0
    assert s["sma20"] == pytest.approx(sum(range(110, 130)) / 20)
    assert s["sma50"] is None and s["sma200"] is None and s["vs_sma200"] is None
    assert s["sma50_slope"] is None and s["macd_signal"] is None
    assert T.trend_state(s) is None
    assert T.snapshot([]) is None
    assert T.snapshot([(date(2026, 1, 1), 0, 0, 0, 0, 0)]) is None


def test_snapshot_long_uptrend():
    s = T.snapshot(rows([100.0 + i for i in range(250)]))
    assert s["vs_sma50"] > 0 and s["vs_sma200"] > 0
    assert T.trend_state(s) == "above both"
    assert s["sma50_slope"] > 0
    assert s["rsi14"] == 100.0                        # every change is a gain
    assert s["macd"] == pytest.approx(7.0)            # straight line, slope 1
    assert s["volume_ratio20"] == 1.0
    assert s["obv_change20"] == 20 * 1000.0
    assert s["swing_high20"] == 349.0                 # highest high of the 20 sessions before t: close 348, high 349
    assert s["bb_pos"] == pytest.approx(0.5 + (349 - s["bb_mid"]) / (s["bb_upper"] - s["bb_lower"]))


def test_trend_state_words():
    assert T.trend_state({"close": 90, "sma50": 100, "sma200": 110}) == "below both"
    assert T.trend_state({"close": 105, "sma50": 100, "sma200": 110}) == "between"
