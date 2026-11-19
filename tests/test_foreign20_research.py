"""Forward test of the foreign-houses entry area at 20 sessions (src/vg/foreign20_research.py): only later days count, no verdict before 30 blocks."""

import random
from datetime import date, timedelta

from vg import foreign20_research as f20
from vg import research


def _per(n_days, mean_at, mean_above, seed=2, per_day=6):
    rng = random.Random(seed)
    days = [f20.SINCE + timedelta(days=i) for i in range(n_days)]

    def arm(mu):
        return {"fac": [sum(rng.gauss(mu, 0.02) for _ in range(per_day)) for _ in days], "cost": [0.0] * n_days, "n": [float(per_day)] * n_days}

    return days, {"F-AT": arm(mean_at), "F-ABOVE": arm(mean_above)}


def test_a_big_gap_is_still_only_interim_before_thirty_effective_blocks():
    days, per = _per(300, 0.03, -0.01)                                    # 300 days / 20 = 15 blocks
    res = f20.evaluate(days, per, reps=200)
    assert res["status"] == "interim" and res["decision"] is None and res["worth_displaying"] is False
    assert res["eff_blocks"] == 15 and res["needed_blocks"] == research.MIN_EFF_BLOCKS
    assert "interim" in res["reasons"][0] and "not a decision" in res["reasons"][0]


def test_with_enough_blocks_a_real_gap_is_supported_and_displayed_only_if_the_arm_clears_the_hurdle():
    days, per = _per(700, 0.02, -0.01)
    res = f20.evaluate(days, per, reps=200)
    assert res["status"] == "final" and res["decision"] == "supported" and res["worth_displaying"] is True
    days, per = _per(700, -0.003, -0.02)
    res = f20.evaluate(days, per, reps=200)
    assert res["decision"] == "supported" and res["worth_displaying"] is False        # better than above, still loses after costs


def test_no_gap_or_a_negative_gap_is_not_supported():
    for mu_at, mu_above in ((0.0, 0.0), (-0.02, -0.005)):
        days, per = _per(700, mu_at, mu_above)
        res = f20.evaluate(days, per, reps=200)
        assert res["status"] == "final" and res["decision"] == "not supported" and res["worth_displaying"] is False


def test_no_events_means_no_data_never_a_verdict():
    res = f20.evaluate([], {}, reps=50)
    assert res["status"] == "no data" and res["decision"] is None and res["worth_displaying"] is False
    assert "no data yet" in f20.format_text(res)


def test_only_days_on_or_after_the_freeze_date_are_kept():
    before = f20.SINCE - timedelta(days=5)
    calendar = [before + timedelta(days=i) for i in range(10)]
    rows = [(tag, d, True, 4, 0.1, 0.1, 0.0, 0.1, 0.1) for tag in f20.ARMS for d in calendar]
    days, per = research.arrays(calendar, rows, scope="all", since=f20.SINCE)
    assert days[0] == f20.SINCE and len(days) == 5 and sum(per["F-AT"]["n"]) == 20 and before not in days


def test_evidence_exists_from_day_one_and_only_a_final_supported_result_can_pass():
    base = f20.evidence(None)
    assert base["since"] == "2026-11-20" and base["commit"] == f20.RULES_COMMIT and base["known"] is False and base["passed"] is False
    interim = f20.evidence({"status": "interim", "eff_blocks": 12.5, "decision": None, "worth_displaying": False}, date(2026, 12, 1))
    assert interim["known"] is True and interim["eff_blocks"] == 12.5 and interim["passed"] is False and interim["updated_on"] == "2026-12-01"
    days, per = _per(700, 0.02, -0.01)
    final = f20.evaluate(days, per, reps=200)
    assert f20.evidence(final)["passed"] is True
    assert f20.evidence({**final, "worth_displaying": False})["passed"] is False


def test_the_text_says_interim_is_not_a_decision():
    days, per = _per(200, 0.01, 0.0)
    txt = f20.format_text(f20.evaluate(days, per, reps=100))
    assert "FORWARD" in txt and f20.RULES_COMMIT in txt and "INTERIM" in txt and "not a decision" in txt and "Prospective" in txt
