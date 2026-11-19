"""Pre-registered zone test (src/vg/zones_research.py): hand-checkable stocks, no look-ahead, rights exclusion, aggregation, verdict."""

import random
from datetime import date, timedelta

import pytest

from vg import research, zones, zones_research as zr
from vg.risk_eval import Bar

D0 = date(2022, 1, 1)
N = 1500
T = 1200                                   # a signal day well inside the development window (2025-04)


def _stock(n=N, value=6e9, **over):
    dates = [D0 + timedelta(days=i) for i in range(n)]
    bars = [Bar(100.0, 105.0, 95.0, 100.0) for _ in range(n)]            # every window: low -5%, high +5%
    td = {"ticker": "AAAA", "dates": dates, "bars": bars, "vwap": [100.0] * n, "value": [value] * n,
          "days": [(d, value, 1_000_000.0, 0.0, 0.0, 1) for d in dates], "ladder": {}, "bpi5": {}, "ex_idx": []}
    td.update(over)
    return td


def _rec(events, i):
    return next((r for r in events if r["date"] == D0 + timedelta(days=i)), None)


def test_a_target_hit_is_replayed_with_levels_taken_from_the_past():
    td = _stock()
    td["bars"][T + 2] = Bar(100.0, 106.0, 99.9, 103.0)                   # first bar after the entry bar reaches the +5% target, not the -5% stop
    r = _rec(zr.ticker_events(td), T)
    assert r["gross"][(10, "P")] == pytest.approx(0.05)                   # exit at the target price, entry = VWAP of T+1 = 100
    assert r["hold"][10] == pytest.approx(td["bars"][T + 11].c / 100.0 - 1)


def test_stop_comes_first_when_both_levels_sit_in_one_bar():
    r = _rec(zr.ticker_events(_stock()), T)
    assert r["gross"][(10, "P")] == pytest.approx(-0.05)                  # high 105 >= target and low 95 <= stop in every bar: stop first


def test_the_record_never_reads_beyond_the_trade_path():
    base = _rec(zr.ticker_events(_stock()), T)
    td = _stock()
    td["bars"][T + 12:] = [Bar(100.0, 500.0, 1.0, 250.0)] * (N - T - 12)  # everything after the 10-bar path (T+2 .. T+11) is rewritten
    td["vwap"][T + 12:] = [250.0] * (N - T - 12)
    again = _rec(zr.ticker_events(td), T)
    assert again["gross"] == base["gross"] and again["hold"] == base["hold"]


def test_levels_come_only_from_windows_finished_by_the_signal_day():
    rows = list(zip(_stock()["dates"], _stock()["bars"]))
    clean = zr.zones_check.levels_at(zr.zones_check.excursions(rows, 10), T, 10)
    td = _stock()                                                         # windows j <= T - 10 end by T: bars after T never enter the levels
    for j in range(T + 1, T + 12):
        td["bars"][j] = Bar(100.0, 130.0, 70.0, 100.0)
    new = zr.zones_check.levels_at(zr.zones_check.excursions(list(zip(td["dates"], td["bars"])), 10), T, 10)
    assert new == clean and clean[("low", 0.20)] == pytest.approx(-0.05)


def test_an_entry_beyond_the_target_means_no_trade_but_the_hold_return_stays():
    td = _stock()
    td["vwap"][T + 1] = 106.0                                             # opens above the +5% target of 105
    r = _rec(zr.ticker_events(td), T)
    assert (10, "P") not in r["gross"] and 10 in r["hold"]


def test_a_rights_date_near_the_signal_drops_the_event_and_masks_old_windows():
    td = _stock(ex_idx=[T - 5])
    assert _rec(zr.ticker_events(td), T) is None                          # inside [T-20, T+11]
    assert _rec(zr.ticker_events(_stock()), T) is not None
    assert zr.rights_near([10, 50], 40, 60) and not zr.rights_near([10, 50], 11, 49)
    exc = zr.masked_excursions(list(zip(_stock()["dates"], _stock()["bars"])), 10, [100])
    assert exc[95] is None and exc[100] is None and exc[89] is not None and exc[101] is not None


def test_liquidity_uses_the_twenty_sessions_before_the_day():
    vals = [1e9] * 25 + [9e9]
    assert zr.liquid_flags(vals)[25] is False and zr.liquid_flags([6e9] * 22)[21] is True and zr.liquid_flags([6e9] * 22)[19] is False
    assert zr.liquid_flags([6e9] * 20 + [1.0])[20] is True               # the day's own value is not part of the average
    assert zr.liquid_flags([None] * 21)[20] is False


def test_the_band_flags_split_in_and_out_and_below():
    ladder = {D0 + timedelta(days=i): [("AA", 600.0, 1.0, 98.0), ("BB", 400.0, 1.0, 98.0)] for i in range(T - 9, T + 1)}
    td = _stock(ladder=ladder)                                            # cost = 98; regular VWAP = 1e9... set via days below
    td["days"] = [(d, 9.8e7, 1_000_000.0, 0.0, 0.0, 1) if T - 9 <= i <= T else row for i, (d, *_x) in enumerate(td["days"]) for row in [td["days"][i]]]
    rec = _rec(zr.ticker_events(td), T)
    assert rec["band"] is not None
    cost = zr.cost_window(ladder, {}, [D0 + timedelta(days=i) for i in range(T - 9, T + 1)], 5)
    assert cost == pytest.approx(98.0)
    assert rec["band"]["in"] is False and rec["band"]["below"] is False   # close 100 > band top (98 and 98): above the band
    td["bars"][T] = Bar(100.0, 105.0, 95.0, 97.0)
    rec2 = _rec(zr.ticker_events(td), T)
    assert rec2["band"]["in"] is True and rec2["band"]["below"] is True


def test_cost_window_matches_the_page_function_and_needs_five_ladder_days():
    rng = random.Random(4)
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(10)]
    by_day = {d: [(f"B{k}", rng.uniform(1e8, 9e8), 1.0, rng.uniform(90, 110)) for k in range(8)] for d in days}
    factors = {d: rng.choice([1, 1, 2]) for d in days}
    flat = [(d, b, v, vol, a) for d, rows in by_day.items() for b, v, vol, a in rows]
    for n in (3, 5, 10):
        assert zr.cost_window(by_day, factors, days, n) == pytest.approx(zones.broker_cost(flat, factors, 10, top_n=n))
    assert zr.cost_window({d: by_day[d] for d in days[:4]}, factors, days, 5) is None


def _rec_dict(d, *, band=None, bpi=None, gross=None, hold=None):
    return {"date": d, "ticker": "X", "gross": gross or {}, "hold": hold or {}, "band": band, "bpi5": bpi}


def test_aggregate_sums_net_per_day_and_arm_and_splits_the_bpi_quintile():
    d1, d2 = date(2025, 1, 2), date(2025, 1, 3)
    band_in = {"in": True, "below": False, "in3": True, "in10": True, "in_cost": True}
    band_out = {"in": False, "below": False, "in3": False, "in10": False, "in_cost": False}
    recs = [_rec_dict(d1, band=band_in, bpi=0.9, gross={(10, "P"): 0.05}, hold={10: 0.02}),
            _rec_dict(d1, band=band_out, bpi=0.1, gross={(10, "P"): -0.05}, hold={10: -0.01})]
    recs += [_rec_dict(d1, band=band_in, bpi=0.1 * k, gross={(10, "P"): 0.0}, hold={10: 0.0}) for k in range(1, 5)]   # 4 more -> 6 values that day
    recs.append(_rec_dict(d2, band=band_in, bpi=None, gross={(10, "P"): 0.03}, hold={10: 0.03}))
    days, per = zr.aggregate(recs, cost=0.01)
    assert days == [d1, d2]
    assert per["R10P|ALL"]["n"] == [6.0, 1.0] and per["R10P|IN"]["n"] == [5.0, 1.0] and per["R10P|OUT"]["n"] == [1.0, 0.0]
    assert per["R10P|IN"]["fac"][0] == pytest.approx((0.05 - 0.01) + 4 * (0.0 - 0.01))
    assert per["H10|OUT"]["fac"][0] == pytest.approx(-0.01 - 0.01)
    # day 1 bpi5: 0.9, 0.1, 0.1, 0.2, 0.3, 0.4 -> the 80% point is sorted[4] = 0.4: 0.9 and 0.4 are on top (both are in the band), 0.1 / 0.2 / 0.3 are not
    assert per["R10P|IN-BPITOP"]["n"] == [2.0, 0.0] and per["R10P|IN-BPIREST"]["n"] == [3.0, 0.0]       # day 2 has no BPI cut: left out of both
    assert per["R10P|IN-top3"]["n"][0] == 5.0 and per["R10P|OUT-costonly"]["n"][0] == 1.0


def _per_for_verdict(mean_in, mean_out, seed=1, n_days=1600, per_day=6):
    rng = random.Random(seed)
    days = [date(2023, 1, 2) + timedelta(days=i) for i in range(n_days)]

    def arm(mu):
        return {"fac": [sum(rng.gauss(mu, 0.02) for _ in range(per_day)) for _ in days], "cost": [0.0] * n_days, "n": [float(per_day)] * n_days}

    per = {"R10P|IN": arm(mean_in), "R10P|OUT": arm(mean_out)}
    return days, per


def test_a_real_gap_between_the_arms_is_supported_and_worth_discussing_when_the_in_arm_clears_the_hurdle():
    days, per = _per_for_verdict(0.02, -0.01)
    rep = zr.build_report(days, per, reps=200)
    v = rep["primary"]["verdict"]
    assert v["band_separates_outcomes"] == "supported" and v["worth_discussing_as_rule"] is True
    assert rep["rules"] == {"file": zr.RULES_FILE, "commit": zr.RULES_COMMIT}
    assert all(r["full"] is None for r in rep["secondary"])               # arms that were not built give no comparison, never a made-up one


def test_no_gap_is_not_supported_and_a_gap_with_a_losing_in_arm_is_not_worth_discussing():
    days, per = _per_for_verdict(0.0, 0.0)
    assert zr.build_report(days, per, reps=200)["primary"]["verdict"]["band_separates_outcomes"] == "not supported"
    days, per = _per_for_verdict(-0.005, -0.02)
    v = zr.build_report(days, per, reps=200)["primary"]["verdict"]
    assert v["band_separates_outcomes"] == "supported" and v["worth_discussing_as_rule"] is False   # the band separates, the rule still loses money


def test_evidence_lets_the_lines_through_only_for_a_supported_and_worthwhile_result():
    days, per = _per_for_verdict(0.02, -0.01)
    good = zr.evidence(zr.build_report(days, per, reps=200), None)
    assert good["passed"] is True and good["known"] is True and good["commit"] == zr.RULES_COMMIT
    days, per = _per_for_verdict(-0.005, -0.02)                           # the band separates, but the in-band arm still loses money
    assert zr.evidence(zr.build_report(days, per, reps=200), None)["passed"] is False
    days, per = _per_for_verdict(-0.02, -0.01)                            # in-band WORSE than above: the frozen result of 19 Nov looks like this
    bad = zr.evidence(zr.build_report(days, per, reps=200), date(2026, 11, 19))
    assert bad["passed"] is False and bad["tested_on"] == "2026-11-19" and bad["d_dev"].startswith("-") and bad["in_dev"].startswith("-")
    assert zr.evidence(None) == {"known": False, "passed": False}


def test_the_text_report_carries_the_frozen_rules_and_the_caveat():
    days, per = _per_for_verdict(0.01, 0.0)
    txt = zr.format_text(zr.build_report(days, per, reps=100))
    assert zr.RULES_COMMIT in txt and "PRIMARY" in txt and "Retrospective" in txt and "worth discussing as a rule" in txt
    assert research.HURDLE_NET == 0.005
