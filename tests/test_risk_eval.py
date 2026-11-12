"""Backtest of the mechanical stop/target rule (vg.risk_eval): replay rules and aggregation."""

from datetime import date

import pytest

from vg import risk, risk_eval
from vg.risk_eval import Bar, Sig


def B(o, h, l, c):
    return Bar(o, h, l, c)


# ---- simulate: the replay rules -------------------------------------------------------------

def test_target_hit_exits_at_the_target():
    assert risk_eval.simulate(100, 90, 120, [B(100, 105, 99, 104), B(104, 125, 103, 120)]) == ("target", 120)


def test_stop_hit_exits_at_the_stop():
    assert risk_eval.simulate(100, 90, 120, [B(100, 101, 89, 92)]) == ("stop", 90)


def test_when_both_levels_are_inside_one_bar_the_stop_is_assumed_first():
    assert risk_eval.simulate(100, 90, 120, [B(100, 130, 85, 100)]) == ("stop", 90)


def test_a_gap_down_through_the_stop_exits_at_the_worse_open():
    assert risk_eval.simulate(100, 90, 120, [B(80, 85, 78, 82)]) == ("stop", 80)


def test_a_gap_up_through_the_target_exits_at_the_open():
    assert risk_eval.simulate(100, 90, 120, [B(125, 130, 124, 128)]) == ("target", 125)


def test_no_hit_exits_at_the_last_close():
    assert risk_eval.simulate(100, 90, 120, [B(100, 105, 95, 101), B(101, 106, 96, 103)]) == ("time", 103)


def test_missing_open_skips_only_the_gap_check():
    assert risk_eval.simulate(100, 90, 120, [B(None, 101, 89, 92)]) == ("stop", 90)


# ---- evaluate: aggregation --------------------------------------------------------------------

D = date(2026, 10, 1)


def _flat(n, price=100.0):
    return [B(price, price + 1, price - 1, price)] * n


def _sig(tag="T", liquid=True):
    return Sig(D, "AAAA", tag, liquid)


def test_a_flat_stock_never_hits_anything_and_loses_the_cost():
    # ATR 5 -> stop 90; a flat series stays far from 90 and from the 1R target 110
    out = risk_eval.evaluate([(_sig(), 100.0, 5.0, _flat(10))])
    g = out[("T", "all")]
    s = g.by_r[1.0].row()
    assert g.n == 1 and s["time_pct"] == 1.0 and s["stop_pct"] == 0 and s["target_pct"] == 0
    assert s["net"] == pytest.approx(-risk_eval.ROUND_TRIP_COST) and s["win"] == 0
    assert g.hold_net_sum == pytest.approx(-risk_eval.ROUND_TRIP_COST)


def test_a_winner_hits_each_target_and_the_net_includes_costs():
    bars = _flat(2) + [B(100, 140, 99, 138)] + _flat(7, 138)
    g = risk_eval.evaluate([(_sig(), 100.0, 5.0, bars)])[("T", "all")]
    plan = risk.build_plan(100.0, 5.0, r_multiples=risk_eval.TARGET_R)
    for t in plan.targets:
        s = g.by_r[t.r].row()
        assert s["target_pct"] == 1.0
        assert s["net"] == pytest.approx(t.price / 100 - 1 - risk_eval.ROUND_TRIP_COST)
        assert s["exp_r"] == pytest.approx(t.r, rel=0.01)


def test_liquid_signals_also_feed_the_liquid_scope_and_illiquid_do_not():
    out = risk_eval.evaluate([(_sig("A", True), 100.0, 5.0, _flat(10)), (_sig("A", False), 100.0, 5.0, _flat(10))])
    assert out[("A", "all")].n == 2 and out[("A", "liquid")].n == 1


def test_unmatured_and_unplannable_signals_are_skipped_not_guessed():
    out = risk_eval.evaluate([
        (_sig("short"), 100.0, 5.0, _flat(9)),            # fewer than HORIZON bars after the signal
        (_sig("noatr"), 100.0, 0.0, _flat(10)),           # no ATR
        (_sig("zero"), 100.0, 60.0, _flat(10)),           # stop would be at or below zero
    ])
    assert out == {}


def test_table_puts_the_baseline_first_then_larger_groups():
    sigs = [(_sig("small"), 100.0, 5.0, _flat(10))] + [(_sig("big"), 100.0, 5.0, _flat(10))] * 3 \
        + [(_sig(risk_eval.BASELINE), 100.0, 5.0, _flat(10))]
    rows = risk_eval.table(risk_eval.evaluate(sigs), "all")
    assert [r["tag"] for r in rows] == [risk_eval.BASELINE, "big", "small"]
    assert [r["tag"] for r in risk_eval.table(risk_eval.evaluate(sigs), "all", min_n=2)] == ["big"]


def test_cost_assumption_matches_the_forward_test_gate():
    from vg.web import status

    assert risk_eval.ROUND_TRIP_COST == status.ROUND_TRIP_COST


def test_text_table_renders_every_row():
    rows = risk_eval.table(risk_eval.evaluate([(_sig(), 100.0, 5.0, _flat(10))]), "all")
    text = risk_eval.format_text(rows, (D, D))
    assert "1R" in text and "2R" in text and "3R" in text and "T " in text and "cost 1.7%" in text


# ---- trace: MAE / MFE and the ambiguous bar (audit 2026-11-12) -------------------------------------------

def test_a_target_trade_records_its_best_and_worst_price_before_the_exit():
    t = risk_eval.trace(100, 90, 120, [B(100, 105, 99, 104), B(104, 125, 103, 120)])
    assert (t.kind, t.price, t.ambiguous) == ("target", 120, False)
    assert t.hi == 120 and t.lo == 99                        # MFE +2.0R, MAE -0.1R with R = 10


def test_a_stopped_trade_is_not_credited_with_the_exit_bars_own_high():
    t = risk_eval.trace(100, 90, 120, [B(100, 101, 89, 92)])
    assert (t.kind, t.price) == ("stop", 90) and t.hi == 100 and t.lo == 90      # the bar's 101 high may have come after the low


def test_a_gap_through_the_stop_has_a_mae_beyond_one_r():
    t = risk_eval.trace(100, 90, 120, [B(80, 85, 78, 82)])
    assert (t.kind, t.price, t.lo) == ("stop", 80, 80)       # -2R: the stop did not protect against the gap


def test_a_bar_holding_both_levels_is_ambiguous_and_the_tie_rule_decides():
    bars = [B(100, 130, 85, 100)]
    stop_first = risk_eval.trace(100, 90, 120, bars)
    target_first = risk_eval.trace(100, 90, 120, bars, tie="target")
    assert (stop_first.kind, stop_first.price, stop_first.ambiguous) == ("stop", 90, True)
    assert (target_first.kind, target_first.price, target_first.ambiguous) == ("target", 120, True)
    assert risk_eval.simulate(100, 90, 120, bars, tie="target") == ("target", 120)
    assert risk_eval.simulate(100, 90, 120, bars) == ("stop", 90)               # the default is unchanged


def test_a_time_exit_counts_its_last_bar_in_full():
    t = risk_eval.trace(100, 90, 120, [B(100, 105, 95, 101), B(101, 110, 94, 103)])
    assert (t.kind, t.price, t.hi, t.lo) == ("time", 103, 110, 94)


def test_excursion_is_the_highest_high_and_lowest_low_of_the_horizon():
    assert risk_eval.excursion(100, [B(100, 105, 95, 101), B(101, 110, 94, 103)]) == (110, 94)


# ---- evaluate: exit-kind breakdown, ambiguity, path --------------------------------------------------------

def test_exit_kinds_report_share_net_mae_and_mfe_and_missing_kinds_are_none():
    row = risk_eval.evaluate([(_sig(), 100.0, 5.0, _flat(10))])[("T", "all")].by_r[1.0].row()
    t = row["exits"]["time"]
    assert t["n"] == 1 and t["share"] == 1.0 and t["net"] == pytest.approx(-risk_eval.ROUND_TRIP_COST)
    assert t["mae_r"] == pytest.approx(-0.1) and t["mfe_r"] == pytest.approx(0.1)       # R = 10, bars range 99..101
    assert row["exits"]["stop"]["n"] == 0 and row["exits"]["stop"]["net"] is None and row["exits"]["stop"]["share"] == 0


def test_ambiguous_trades_are_counted_and_both_bounds_are_reported():
    bars = [B(100, 130, 85, 100)] + _flat(9)
    g = risk_eval.evaluate([(_sig(), 100.0, 5.0, bars)])[("T", "all")]
    s = g.by_r[1.0].row()
    assert s["ambiguous_pct"] == 1.0
    assert s["net"] == pytest.approx(90 / 100 - 1 - risk_eval.ROUND_TRIP_COST)               # stop first: the pessimistic bound
    assert s["net_target_first"] == pytest.approx(110 / 100 - 1 - risk_eval.ROUND_TRIP_COST)  # target first: the optimistic bound
    assert s["net_target_first"] > s["net"] and s["win"] == 0 and s["win_target_first"] == 1.0


def test_a_trade_without_an_ambiguous_bar_has_identical_bounds():
    s = risk_eval.evaluate([(_sig(), 100.0, 5.0, _flat(10))])[("T", "all")].by_r[2.0].row()
    assert s["ambiguous_pct"] == 0 and s["net_target_first"] == pytest.approx(s["net"])


def test_path_says_what_the_price_did_if_left_alone_in_r():
    bars = _flat(2) + [B(100, 125, 99, 120)] + _flat(7, 120)             # reaches +2.5R, never touches the stop
    p = risk_eval.evaluate([(_sig(), 100.0, 5.0, bars)])[("T", "all")].path.row()
    assert p["n"] == 1 and p["reach_1r"] == 1 and p["reach_2r"] == 1 and p["reach_3r"] == 0 and p["touch_stop"] == 0
    assert p["mfe_r"] == pytest.approx(2.5) and p["mae_r"] == pytest.approx(-0.1)


def test_snapshot_payload_is_json_safe_and_carries_the_new_blocks():
    import json

    groups = risk_eval.evaluate([(_sig(), 100.0, 5.0, [B(100, 130, 85, 100)] + _flat(9))])
    payload = json.loads(json.dumps(risk_eval.snapshot_payload(groups, (D, D), min_n=1)))
    row = payload["scopes"]["all"][0]
    assert set(row["r"]["2"]["exits"]) == {"stop", "target", "time"} and "net_target_first" in row["r"]["2"]
    assert row["path"]["n"] == 1 and "reach_2r" in row["path"]


def test_detail_text_lists_every_exit_kind_and_never_prints_none():
    rows = risk_eval.table(risk_eval.evaluate([(_sig(), 100.0, 5.0, [B(100, 130, 85, 100)] + _flat(9))]), "all")
    text = risk_eval.format_detail(rows)
    assert "stop" in text and "target" in text and "time" in text and "ambig" in text and "None" not in text
