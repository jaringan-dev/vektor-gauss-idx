"""Walk-forward calibration of the price zones (src/vg/zones_check.py): no look-ahead, honest ties, calibrated on a fair random walk."""

import random
from datetime import date, timedelta

from vg import zones, zones_check
from vg.risk_eval import Bar


def _walk(n, seed, vol=0.02):
    rng = random.Random(seed)
    d0, px, out = date(2020, 1, 1), 100.0, []
    for i in range(n):
        o = px
        px *= 1 + rng.gauss(0, vol)
        hi = max(o, px) * (1 + abs(rng.gauss(0, vol / 3)))
        lo = min(o, px) * (1 - abs(rng.gauss(0, vol / 3)))
        out.append((d0 + timedelta(days=i), Bar(o, hi, lo, px)))
    return out


def test_excursions_are_none_until_the_whole_path_exists():
    rows = _walk(30, 1)
    exc = zones_check.excursions(rows, 5)
    assert all(e is None for e in exc[-5:]) and all(e is not None for e in exc[:-5])
    assert all(m < f for m, f in (e for e in exc if e))


def test_levels_never_read_anything_after_the_test_day():
    rows = _walk(600, 2)
    h, t = 5, 400
    base = zones_check.levels_at(zones_check.excursions(rows, h), t, h)
    changed = rows[:t + 1] + [(d, Bar(b.o, b.h * 3, b.l / 3, b.c * 2)) for d, b in rows[t + 1:]]   # the future is rewritten
    exc2 = zones_check.excursions(changed, h)
    # windows j <= t - h end at t at the latest, so the rewritten bars (after t) cannot touch them
    assert zones_check.levels_at(exc2, t, h) == base


def test_too_little_history_gives_no_levels():
    assert zones_check.levels_at(zones_check.excursions(_walk(80, 3), 5), 60, 5) is None


def test_a_constant_series_counts_a_tie_as_reached():
    d0 = date(2020, 1, 1)
    rows = [(d0 + timedelta(days=i), Bar(100.0, 102.0, 98.0, 100.0)) for i in range(400)]
    recs = zones_check.walk_forward(rows, 5)
    assert recs and all(hit == 1 for *_x, hit in recs)


def test_a_fair_random_walk_is_calibrated():
    pool: dict = {}
    for seed in range(12):
        zones_check.add(pool, "all", 5, zones_check.walk_forward(_walk(1500, 100 + seed), 5))
    rows = zones_check.summarize(pool, reps=300)
    assert {(r["kind"], r["q"]) for r in rows} == {("low", 0.10), ("low", 0.20), ("high", 0.50), ("high", 0.25)}
    for r in rows:
        assert abs(r["observed"] - r["q"]) < 0.04, r                      # a stationary series: stated share ~ observed share
        assert r["lo"] <= r["observed"] <= r["hi"] and r["n"] > 500


def test_a_stock_whose_behaviour_changes_is_flagged_as_not_calibrated():
    """Quiet history, then a violent regime: the old levels are reached far more often than stated."""
    quiet = _walk(900, 5, vol=0.005)
    last = quiet[-1][1].c
    wild = [(d, Bar(b.o * last / 100, b.h * last / 100, b.l * last / 100, b.c * last / 100)) for d, b in _walk(900, 6, vol=0.06)]
    shift = quiet[-1][0] - wild[0][0] + timedelta(days=1)
    rows = quiet + [(d + shift, b) for d, b in wild]
    pool: dict = {}
    zones_check.add(pool, "all", 5, zones_check.walk_forward(rows, 5))
    out = {(r["kind"], r["q"]): r for r in zones_check.summarize(pool, reps=300)}
    assert out[("low", 0.10)]["observed"] > 0.10 and out[("high", 0.25)]["observed"] > 0.25


def test_the_text_says_what_calibrated_does_not_mean():
    pool: dict = {}
    zones_check.add(pool, "all", 5, zones_check.walk_forward(_walk(1200, 9), 5))
    txt = zones_check.format_text(zones_check.summarize(pool, reps=200))
    assert "Calibrated means" in txt and "whether trading on the levels pays" in txt and "calibrated" in txt.lower()
    assert zones.LOOKBACK == 750
