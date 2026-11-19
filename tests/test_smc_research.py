"""The SMC x foreign-flow test (smc_research.py, `vg research-smc`). No database: the SQL is checked as text, the statistics on synthetic series."""

from __future__ import annotations

import random
import re
from datetime import date, timedelta

from vg import research, smc_features as sf, smc_research as sr


# ---- SQL as text ---------------------------------------------------------------------

def test_sql_uses_the_frozen_constants():
    sql = sr.signals_sql()
    assert f"BETWEEN {sf.WINDOW} PRECEDING AND 1 PRECEDING" in sql
    assert f"BETWEEN {sf.ATR_N - 1} PRECEDING AND CURRENT ROW" in sql
    assert f"{sf.GAP_ATR} * l.atr" in sql
    assert f"ntile({sf.BUCKETS})" in sql
    assert f"avg_val >= {research.LIQUID_VALUE_IDR}" in sql           # the liquid population is research's own constant
    assert "price_adj" in sql and "split_factor" in sql             # split / bonus adjusted bars
    assert "foreign_buy_vol - p.foreign_sell_vol" in sql             # the flow is foreign net volume
    assert "'rights', 'share_count_change'" in sql                   # windows with an unadjusted corporate action are excluded


def test_sql_tags_match_the_tag_list():
    assert set(re.findall(r"'(SMC-[A-Z0-9-]+)'", sr.signals_sql())) == set(sr.TAGS)


def test_sql_horizon_only_moves_the_rights_window_and_the_return_column():
    assert f"si.i + {5}" in sr.signals_sql(horizon=5) and f"si.i + {20}" in sr.signals_sql(horizon=20)
    assert "r.r5 AS ret2_h5" in sr.source_sql(horizon=5) and "r.r20 AS ret2_h5" in sr.source_sql(horizon=20)
    assert f"si.i - {sr.RIGHTS_BACK}" in sr.signals_sql()


def test_sql_uses_only_stored_tables():
    sql = sr.source_sql()
    for table in ("price_bars", "price_adj", "corp_actions", "market_breadth2", "ret2_daily"):
        assert table in sql
    assert "broker_flows" not in sql and "broker_levels" not in sql  # the flow condition is the foreign flow in price_bars


def test_sql_variants_change_only_their_own_constant():
    base = sr.signals_sql()
    assert sr.signals_sql(window=40) != base and "BETWEEN 40 PRECEDING AND 1 PRECEDING" in sr.signals_sql(window=40)
    assert "1.0 * l.atr" in sr.signals_sql(gap=1.0)
    assert "ntile(5)" in sr.signals_sql(buckets=5) and "(bk = 5) AS fp" in sr.signals_sql(buckets=5)


# ---- statistics ----------------------------------------------------------------------

def _series(T: int, mean_a: float, mean_b: float, seed: int = 3, per_day: int = 5):
    rng = random.Random(seed)
    sa = [per_day * (mean_a + rng.gauss(0, 0.02)) for _ in range(T)]
    sb = [per_day * (mean_b + rng.gauss(0, 0.02)) for _ in range(T)]
    n = [float(per_day)] * T
    return sa, n, sb, list(n)


def test_paired_diff_finds_a_real_difference():
    sa, na, sb, nb = _series(250, 0.010, 0.0)
    d = sr.paired_diff(sa, na, sb, nb, reps=400)
    assert 0.005 < d["point"] < 0.015
    assert d["lo"] > 0 and d["p"] < 0.05


def test_paired_diff_of_identical_arms_is_zero():
    sa, na, _, _ = _series(120, 0.004, 0.0)
    d = sr.paired_diff(sa, na, list(sa), list(na), reps=200)
    assert d["point"] == 0.0 and d["lo"] == 0.0 and d["hi"] == 0.0 and d["p"] > 0.5


def test_paired_diff_no_difference_has_an_interval_around_zero():
    sa, na, sb, nb = _series(250, 0.003, 0.003, seed=5)
    d = sr.paired_diff(sa, na, sb, nb, reps=400)
    assert d["lo"] < 0 < d["hi"]


def test_paired_diff_is_reproducible_and_handles_bad_input():
    sa, na, sb, nb = _series(100, 0.01, 0.0)
    assert sr.paired_diff(sa, na, sb, nb, reps=100) == sr.paired_diff(sa, na, sb, nb, reps=100)
    assert sr.paired_diff([], [], [], [])["point"] is None
    assert sr.paired_diff(sa, na, sb[:-1], nb[:-1])["point"] is None              # lengths differ
    assert sr.paired_diff(sa, na, sb, [0.0] * len(nb))["point"] is None             # an arm with no events


def _days(start: date, n: int):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_window_slices_purge_the_end_of_development():
    days = _days(date(2025, 12, 1), 40)
    w = sr.window_slices(days, date(2026, 1, 2), embargo=5)
    cut = next(i for i, d in enumerate(days) if d >= date(2026, 1, 2))
    assert w["oos"] == (cut, len(days)) and w["dev"] == (0, cut - 5) and w["full"] == (0, len(days))
    assert days[w["dev"][1] - 1] < days[cut - 1]                      # at least the last sessions before the cut are dropped
    assert sr.window_slices(days[:3], date(2026, 1, 2), 5)["dev"] == (0, 0)


def _per(T: int, a_mean: float, b_mean: float, seed: int = 3):
    sa, na, sb, nb = _series(T, a_mean, b_mean, seed)
    zero = [0.0] * T
    return {"SMC-BULL-FP": {"n": na, "fac": sa, "cost": zero}, "SMC-BULL-NF": {"n": nb, "fac": sb, "cost": list(zero)}}


def test_diff_report_nets_costs_and_splits_windows():
    days = _days(date(2024, 1, 1), 560)                                # runs past 2026-01-02
    per = _per(560, 0.012, 0.0)
    for i in range(560):
        per["SMC-BULL-FP"]["cost"][i] = 5 * 0.004                      # a flat 0.4% cost on each of 5 events a day
    rep = sr.diff_report(days, per, *sr.PRIMARY, embargo=10, reps=200)
    assert rep["full"]["a"]["n"] == 5 * 560
    expected = sum(per["SMC-BULL-FP"]["fac"]) / (5 * 560) - 0.004      # mean fac per event minus the 0.4% cost, exactly
    assert abs(rep["full"]["a"]["point"] - expected) < 1e-12
    assert rep["dev"]["a"]["n"] < rep["full"]["a"]["n"] and rep["oos"]["a"]["n"] > 0
    assert rep["dev"]["d"]["point"] is not None and rep["oos"]["d"]["point"] is not None
    assert sr.diff_report(days, {}, *sr.PRIMARY) is None               # a tag with no rows


# ---- the frozen decision rule ---------------------------------------------------------

def _arm(point, lo, hi, eff=60.0):
    return {"n": 5000, "days": 300, "eff_blocks": eff, "point": point, "lo": lo, "hi": hi, "p": 0.5, "p_neg": 0.5}


def _rep(dev_d, oos_d, dev_a=(0.012, 0.007, 0.017), oos_a=(0.01, 0.0, 0.02), eff=60.0):
    def d(x):
        return {"point": x[0], "lo": x[1], "hi": x[2], "p": x[3] if len(x) > 3 else 0.5, "p_neg": 0.5}
    return {"dev": {"a": _arm(*dev_a, eff=eff), "b": _arm(0, -0.002, 0.002, eff=eff), "d": d(dev_d)},
            "oos": {"a": _arm(*oos_a, eff=eff), "b": _arm(0, -0.002, 0.002, eff=eff), "d": d(oos_d)}}


def test_verdict_supported_needs_dev_ci_oos_sign_p_and_effective_blocks():
    v = sr.primary_verdict(_rep((0.01, 0.004, 0.016), (0.012, 0.0, 0.02, 0.03)))
    assert v["flow_adds_information"] == "supported"
    assert v["worth_discussing_as_signal"] is True                      # F+ arm's dev lower bound 0.7% > the 0.5% hurdle


def test_verdict_supported_but_not_a_signal_when_the_arm_does_not_clear_the_hurdle():
    v = sr.primary_verdict(_rep((0.01, 0.004, 0.016), (0.012, 0.0, 0.02, 0.03), dev_a=(0.006, 0.001, 0.011)))
    assert v["flow_adds_information"] == "supported" and v["worth_discussing_as_signal"] is False


def test_verdict_not_supported_when_the_dev_interval_contains_zero():
    v = sr.primary_verdict(_rep((0.003, -0.002, 0.008), (0.02, 0.01, 0.03, 0.001)))
    assert v["flow_adds_information"] == "not supported" and v["worth_discussing_as_signal"] is False
    v = sr.primary_verdict(_rep((-0.01, -0.02, -0.002), (0.02, 0.01, 0.03, 0.001)))
    assert v["flow_adds_information"] == "not supported" and "negative" in v["reasons"][0]


def test_verdict_partial_cases():
    assert sr.primary_verdict(_rep((0.01, 0.004, 0.016), (-0.002, -0.01, 0.006, 0.7)))["flow_adds_information"] == "partial"
    assert sr.primary_verdict(_rep((0.01, 0.004, 0.016), (0.004, -0.004, 0.012, 0.2)))["flow_adds_information"] == "partial"
    thin = sr.primary_verdict(_rep((0.01, 0.004, 0.016), (0.012, 0.0, 0.02, 0.03), eff=10.0))
    assert thin["flow_adds_information"] == "partial" and "too few effective blocks in an arm" in thin["reasons"]


def test_verdict_no_data():
    assert sr.primary_verdict(None)["flow_adds_information"] == "no data"
    empty = _rep((None, None, None), (0.01, 0.0, 0.02, 0.03))
    assert sr.primary_verdict(empty)["flow_adds_information"] == "no data"


# ---- secondary tests and the text ------------------------------------------------------

def test_secondary_tests_are_seven_and_get_bh_q_values():
    def rep(p):
        return {"full": {"d": {"point": 0.01, "lo": 0.0, "hi": 0.02, "p": p, "p_neg": 1 - p}}, "dev": None, "oos": None}
    pairs = {"S1": rep(0.01), "S2": rep(0.2), "S3": rep(0.04), "S5": rep(0.5)}
    singles = {"S6": {"point": 0.001, "lo": -0.001, "hi": 0.003, "p": 0.3}, "S7": None}
    rows = sr.secondary_tests(pairs, rep(0.03), singles)
    assert len(rows) == 7 and [r["name"] for r in rows][-3:] == ["S4 primary pair, 20 sessions", "S6", "S7"]
    q = {r["name"]: r["q"] for r in rows}
    assert q["S7"] is None                                              # an untestable row is not counted among the tests
    assert q["S1"] == 0.01 * 6 / 1 and all(0 <= x <= 1 for x in q.values() if x is not None)
    assert q["S1"] <= q["S3"] <= q["S2"] or q["S1"] <= q["S2"]


def test_format_text_reads_the_result():
    days = _days(date(2024, 1, 1), 560)
    per = _per(560, 0.012, 0.0)
    rep = sr.diff_report(days, per, *sr.PRIMARY, embargo=10, reps=100)
    result = {"rules": {"file": sr.RULES_FILE, "commit": sr.RULES_COMMIT}, "window": ["2024-01-01", "2026-02-01"], "forward_since": "2026-01-02",
              "primary": {"report": rep, "verdict": sr.primary_verdict(rep)}, "secondary": sr.secondary_tests({"S1": rep}, rep, {}),
              "tags": {"SMC-BULL-FP": {"n": 100, "days": 50, "edge_fac": {"point": 0.01, "lo": 0.0, "hi": 0.02}, "edge_net": {"point": 0.006,
                                                                                                                              "lo": 0.0, "hi": 0.01},
                                       "strength": "x"}}}
    text = sr.format_text(result)
    assert sr.RULES_COMMIT in text and "PRIMARY" in text and "SECONDARY" in text and "SMC-BULL-FP" in text
    assert "flow adds information:" in text


def test_the_rules_commit_is_recorded_and_the_file_exists():
    from pathlib import Path

    assert re.fullmatch(r"[0-9a-f]{7}", sr.RULES_COMMIT)
    assert (Path(__file__).resolve().parent.parent / sr.RULES_FILE).exists()
