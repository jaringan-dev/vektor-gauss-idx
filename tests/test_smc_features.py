"""The SMC-style pattern rules (smc_features.py; frozen in PRAREGISTRASI-UJI-SMC-DRAF.md). Pure functions, synthetic bars, no database."""

from __future__ import annotations

import random

from vg import smc_features as sf


def flat(n: int = 40):
    """n quiet bars: high 101, low 99, close 100 (true range 2, ATR 2 once 14 ranges exist)."""
    return [101.0] * n, [99.0] * n, [100.0] * n


def with_bar(t: int, *, high: float, low: float, close: float, n: int = 40):
    h, l, c = flat(n)
    h[t], l[t], c[t] = high, low, close
    return h, l, c


def test_true_range_and_atr():
    h, l, c = flat(20)
    tr = sf.true_range(h, l, c)
    assert tr[0] is None and tr[1:] == [2.0] * 19
    a = sf.atr(h, l, c)
    assert a[:14] == [None] * 14          # 14 true ranges exist only from day 14
    assert a[14] == 2.0 and a[19] == 2.0


def test_true_range_uses_the_gap_to_the_previous_close():
    # a bar that opens far above the previous close: range from the close, not only high - low
    assert sf.true_range([101, 120], [99, 118], [100, 119])[1] == 20.0


def test_p1_fair_value_gap_up():
    h, l, c = with_bar(25, high=108, low=105, close=107)
    assert sf.bull_events(h, l, c)["P1"][25] is True
    # a gap of 0.5 with an ATR near 2 is below 0.5 x ATR: no event
    h, l, c = with_bar(25, high=103, low=101.5, close=102.5)
    assert sf.bull_events(h, l, c)["P1"][25] is False
    # no gap at all
    h, l, c = with_bar(25, high=102, low=100.5, close=101.5)
    assert sf.bull_events(h, l, c)["P1"][25] is False


def test_p2_liquidity_sweep_up_needs_the_close_back_above():
    h, l, c = with_bar(25, high=101, low=97, close=100)           # pierced the 20-day low and closed above it
    ev = sf.bull_events(h, l, c)
    assert ev["P2"][25] is True and ev["P3"][25] is False
    h, l, c = with_bar(25, high=100, low=97, close=98)             # pierced it and stayed below: not a sweep
    assert sf.bull_events(h, l, c)["P2"][25] is False
    h, l, c = with_bar(25, high=101, low=99.5, close=100)           # never reached the low
    assert sf.bull_events(h, l, c)["P2"][25] is False


def test_p3_break_of_structure_is_a_close_above_the_window_high():
    h, l, c = with_bar(25, high=103, low=100, close=102)
    assert sf.bull_events(h, l, c)["P3"][25] is True
    h, l, c = with_bar(25, high=103, low=100, close=101)           # closed exactly at the old high: not above it
    assert sf.bull_events(h, l, c)["P3"][25] is False


def test_the_look_back_must_be_complete():
    h, l, c = flat(40)
    c[10] = 150.0
    h[10], l[10] = 151.0, 149.0                                      # a break before 20 sessions of history exist
    ev = sf.bull_events(h, l, c)
    assert ev["P2"][:20] == [False] * 20 and ev["P3"][:20] == [False] * 20
    assert ev["P1"][:14] == [False] * 14


def test_mirror_patterns():
    h, l, c = with_bar(25, high=101, low=99, close=97.5)           # close below the 20-day low
    assert sf.bear_events(h, l, c)["P3"][25] is True
    h, l, c = with_bar(25, high=103, low=100, close=100)           # pierced the 20-day high and closed back below it
    assert sf.bear_events(h, l, c)["P2"][25] is True
    h, l, c = with_bar(25, high=94, low=92, close=93)              # gap down of 5 against an ATR near 2
    assert sf.bear_events(h, l, c)["P1"][25] is True


def _random_bars(n: int, seed: int):
    rng = random.Random(seed)
    price, h, l, c = 100.0, [], [], []
    for _ in range(n):
        price *= 1 + rng.gauss(0, 0.02)
        up, dn = abs(rng.gauss(0, 0.01)) * price, abs(rng.gauss(0, 0.01)) * price
        h.append(price + up)
        l.append(price - dn)
        c.append(price)
    return h, l, c


def test_no_look_ahead():
    h, l, c = _random_bars(300, 7)
    full = sf.bull_events(h, l, c)
    for cut in (60, 150, 299):
        part = sf.bull_events(h[:cut], l[:cut], c[:cut])
        for k in sf.PATTERNS:
            assert part[k] == full[k][:cut]           # a later bar never changes an earlier day's signal
    # and changing a FUTURE bar leaves the day's signal alone
    h2, l2, c2 = list(h), list(l), list(c)
    h2[200], l2[200], c2[200] = h[200] * 2, l[200] * 0.5, c[200] * 1.7
    changed = sf.bull_events(h2, l2, c2)
    for k in sf.PATTERNS:
        assert changed[k][:200] == full[k][:200]


def test_bull_and_bear_are_mirror_images():
    h, l, c = _random_bars(600, 11)
    mh, ml, mc = [-x for x in l], [-x for x in h], [-x for x in c]       # flip the price axis
    bull, bear = sf.bull_events(h, l, c), sf.bear_events(h, l, c)
    mbull, mbear = sf.bull_events(mh, ml, mc), sf.bear_events(mh, ml, mc)
    for k in sf.PATTERNS:
        assert bull[k] == mbear[k] and bear[k] == mbull[k]
    assert sum(sum(v) for v in bull.values()) > 20           # the test is not vacuous


def test_any_event_counts_a_day_once():
    ev = {"P1": [True, False, True], "P2": [True, False, False], "P3": [True, True, False]}
    assert sf.any_event(ev) == [True, True, True]
    assert sum(sf.any_event(ev)) == 3


def test_flow_ratio_and_bucket():
    r = sf.flow_ratio([1, 1, 1, 1, 1, -5], [10] * 6)
    assert r[:4] == [None] * 4
    assert r[4] == 0.1 and r[5] == (4 - 5) / 50
    assert sf.flow_ratio([1], [0] * 1, days=1) == [None]       # no volume: no ratio
    # ntile(3) of 7 values: bucket sizes 3, 2, 2 with the larger bucket first
    vals = {k: float(i) for i, k in enumerate("abcdefg")}
    b = sf.bucket(vals)
    assert [b[k] for k in "abcdefg"] == [1, 1, 1, 2, 2, 3, 3]
    assert sf.bucket({"a": None, "b": 1.0, "c": 2.0}, buckets=2) == {"b": 1, "c": 2}


def test_frozen_constants():
    assert (sf.WINDOW, sf.ATR_N, sf.GAP_ATR, sf.FLOW_DAYS, sf.BUCKETS) == (20, 14, 0.5, 5, 3)
