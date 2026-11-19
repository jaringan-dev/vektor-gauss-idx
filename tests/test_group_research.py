"""Pre-registered broker-group entry-area test (src/vg/group_research.py): SQL text, the pure features, Holm, the frozen decision rule."""

import random
from datetime import date, timedelta

import pytest

from vg import group_research as gr
from vg import research
from vg.sources.vektorgauss import FOREIGN_BROKERS, RETAIL_BROKERS

FOREIGN = sorted(FOREIGN_BROKERS)[0]
RETAIL = sorted(RETAIL_BROKERS)[0]
LOCAL = next(c for c in ("ZZ1", "ZZ2", "ZZ3") if c not in FOREIGN_BROKERS and c not in RETAIL_BROKERS)


def _day(value=1000.0, f=1.0, b=None, s=None):
    return {"value": value, "f": f, "ladder_b": b, "ladder_s": s}


def test_group_of_uses_the_code_constants():
    assert gr.group_of(FOREIGN) == "F" and gr.group_of(RETAIL) == "R" and gr.group_of(LOCAL) == "L"


def test_features_are_hand_checkable_value_weighted_prices_and_shares():
    b = [(1, FOREIGN, 600.0, 100.0), (2, RETAIL, 300.0, 50.0), (3, LOCAL, 100.0, 200.0)]
    days = [_day(1000.0, b=b, s=[(1, LOCAL, 500.0, 90.0)]) for _ in range(10)]
    got = gr.group_features(days)
    # foreign: value 6,000 over 10 days, shares 60, cost 100; share of traded value 6,000 / 10,000
    assert got["F"]["cost_b"] == pytest.approx(100.0) and got["F"]["share_b"] == pytest.approx(0.6)
    assert got["R"]["cost_b"] == pytest.approx(50.0) and got["R"]["share_b"] == pytest.approx(0.3)
    assert got["L"]["cost_b"] == pytest.approx(200.0) and got["L"]["share_b"] == pytest.approx(0.1)
    assert got["L"]["cost_s"] == pytest.approx(90.0) and got["L"]["share_s"] == pytest.approx(0.5) and got["F"]["cost_s"] is None


def test_the_split_factor_adjusts_the_cost_and_a_thin_ladder_gives_nothing():
    b = [(1, FOREIGN, 600.0, 100.0)]
    days = [_day(1000.0, f=2.0, b=b) for _ in range(10)]
    assert gr.group_features(days)["F"]["cost_b"] == pytest.approx(200.0)                  # adjusted price = raw x factor
    sparse = [_day(1000.0, b=b if i < 4 else None) for i in range(10)]
    assert gr.group_features(sparse) is None                                                # 4 ladder sessions < 5
    assert gr.group_features([_day(1000.0, b=b)] * 5) is None                               # fewer than 10 sessions
    five = [_day(1000.0, b=b if i < 5 else None) for i in range(10)]
    got = gr.group_features(five)
    assert got["F"]["share_b"] == pytest.approx(3000.0 / 10000.0)                           # divided by all 10 sessions' value, as frozen


def test_the_rank_cut_leaves_out_brokers_below_it():
    b = [(1, FOREIGN, 600.0, 100.0), (5, FOREIGN, 400.0, 200.0)]
    days = [_day(1000.0, b=b) for _ in range(10)]
    assert gr.group_features(days, top_rank=25)["F"]["cost_b"] == pytest.approx(1000.0 / (6 + 2))
    assert gr.group_features(days, top_rank=3)["F"]["cost_b"] == pytest.approx(100.0)


def test_the_sql_carries_the_frozen_constants_and_never_user_input():
    sql = gr.signals_sql()
    for needle in ("broker_levels", "ntile(3)", "'-AT'", "'-ABOVE'", "'-SELL-AT'", "rights", "share_count_change", f"{research.LIQUID_VALUE_IDR}",
                   "BETWEEN 9 PRECEDING", "bl.rank <= 25", "n_l >= 5", f"'{FOREIGN}'", f"'{RETAIL}'"):
        assert needle in sql, needle
    assert "ntile(5)" in gr.signals_sql(buckets=5) and "bl.rank <= 3" in gr.signals_sql(top_rank=3) and "BETWEEN 19 PRECEDING" in gr.signals_sql(window=20)
    assert "broker_flows_full" in gr.signals_sql(kind="full") and "broker_levels" not in gr.signals_sql(kind="full")
    assert "SELECT d, ticker, g, cl, shb, cb" in gr.signals_sql(features=True)
    with pytest.raises(ValueError):
        gr.signals_sql(horizon=7)
    with pytest.raises(ValueError):
        gr.signals_sql(kind="x")
    assert "ret2_daily" in gr.source_sql(horizon=20) and "r20" in gr.source_sql(horizon=20)


def test_holm_adjusted_p_values():
    assert gr.holm_adjusted([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert gr.holm_adjusted([0.5, None, 0.2]) == pytest.approx([0.5, None, 0.4])
    assert gr.holm_adjusted([0.4, 0.4, 0.4]) == pytest.approx([1.0, 1.0, 1.0])


def _per(means, seed=3, n_days=1600, per_day=6):
    rng = random.Random(seed)
    days = [date(2023, 1, 2) + timedelta(days=i) for i in range(n_days)]
    per = {}
    for tag, mu in means.items():
        per[tag] = {"fac": [sum(rng.gauss(mu, 0.02) for _ in range(per_day)) for _ in days], "cost": [0.0] * n_days, "n": [float(per_day)] * n_days}
    return days, per


def test_only_a_group_with_a_real_gap_survives_holm_and_the_hurdle():
    days, per = _per({"F-AT": 0.02, "F-ABOVE": -0.01, "R-AT": 0.0, "R-ABOVE": 0.0, "L-AT": -0.01, "L-ABOVE": 0.0})
    reports = gr._diffs(days, per, research.EMBARGO, research.BLOCK, 200)
    fam = gr.primary_family(reports)
    assert fam["F"]["verdict"]["entry_area"] == "supported" and fam["F"]["verdict"]["worth_displaying"] is True
    assert fam["R"]["verdict"]["entry_area"] == "not supported" and fam["L"]["verdict"]["entry_area"] == "not supported"
    assert fam["F"]["p_adj"] is not None and fam["F"]["p_adj"] < 0.05


def test_a_supported_area_whose_arm_still_loses_money_is_not_displayed():
    days, per = _per({"F-AT": -0.005, "F-ABOVE": -0.02, "R-AT": 0.0, "R-ABOVE": 0.0, "L-AT": 0.0, "L-ABOVE": 0.0})
    fam = gr.primary_family(gr._diffs(days, per, research.EMBARGO, research.BLOCK, 200))
    assert fam["F"]["verdict"]["entry_area"] == "supported" and fam["F"]["verdict"]["worth_displaying"] is False


def test_a_missing_arm_is_no_data_never_a_verdict():
    fam = gr.primary_family({"F": None, "R": None, "L": None})
    assert all(x["verdict"]["entry_area"] == "no data" and x["p_adj"] is None for x in fam.values())


def test_evidence_lists_the_groups_that_passed_and_says_nothing_otherwise():
    days, per = _per({"F-AT": 0.02, "F-ABOVE": -0.01, "R-AT": 0.0, "R-ABOVE": 0.0, "L-AT": -0.01, "L-ABOVE": 0.0})
    payload = {"rules": {"commit": gr.RULES_COMMIT}, "primary": gr.primary_family(gr._diffs(days, per, research.EMBARGO, research.BLOCK, 200))}
    ev = gr.evidence(payload, date(2026, 11, 20))
    assert ev["passed"] is True and ev["groups"] == ["F"] and ev["tested_on"] == "2026-11-20" and ev["commit"] == gr.RULES_COMMIT
    days, per = _per({"F-AT": 0.0, "F-ABOVE": 0.0, "R-AT": 0.0, "R-ABOVE": 0.0, "L-AT": 0.0, "L-ABOVE": 0.0})
    none = gr.evidence({"rules": {"commit": gr.RULES_COMMIT}, "primary": gr.primary_family(gr._diffs(days, per, research.EMBARGO, research.BLOCK, 200))})
    assert none["passed"] is False and none["groups"] == [] and none["known"] is True
    assert gr.evidence(None) == {"known": False, "passed": False, "groups": []}


def test_the_text_carries_the_frozen_commit_and_the_caveat():
    days, per = _per({"F-AT": 0.01, "F-ABOVE": 0.0, "R-AT": 0.0, "R-ABOVE": 0.0, "L-AT": 0.0, "L-ABOVE": 0.0})
    res = {"rules": {"file": gr.RULES_FILE, "commit": gr.RULES_COMMIT}, "window": [days[0].isoformat(), days[-1].isoformat()], "forward_since": "2026-01-02",
           "primary": gr.primary_family(gr._diffs(days, per, research.EMBARGO, research.BLOCK, 100)), "secondary": []}
    txt = gr.format_text(res)
    assert gr.RULES_COMMIT in txt and "Holm-adjusted" in txt and "Retrospective" in txt and "foreign houses" in txt
