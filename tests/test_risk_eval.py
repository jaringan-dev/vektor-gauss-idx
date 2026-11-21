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


# ---- step 3: results in R, per-signal cost -------------------------------------------------------------------

def test_net_in_r_divides_the_net_by_the_stop_distance_as_a_fraction_of_entry():
    # entry 100, ATR 5 -> stop 90, R = 10 = 10% of entry. A flat stock loses the 1.7% cost = -0.17R.
    g = risk_eval.evaluate([(_sig(), 100.0, 5.0, _flat(10))])[("T", "all")]
    assert g.by_r[1.0].row()["net_r"] == pytest.approx(-risk_eval.ROUND_TRIP_COST / 0.10)
    assert g.hold_r_sum == pytest.approx(-risk_eval.ROUND_TRIP_COST / 0.10)
    assert g.by_r[1.0].row()["exits"]["time"]["net_r"] == pytest.approx(-0.17)


def test_a_target_hit_is_worth_its_r_minus_the_cost_in_r():
    bars = _flat(2) + [B(100, 140, 99, 138)] + _flat(7, 138)
    row = risk_eval.evaluate([(_sig(), 100.0, 5.0, bars)])[("T", "all")].by_r[2.0].row()
    assert row["net_r"] == pytest.approx(2.0 - risk_eval.ROUND_TRIP_COST / 0.10)           # +2R target, 0.17R of cost


def test_a_signal_carries_its_own_cost_and_the_flat_cost_is_the_default():
    flat = risk_eval.evaluate([(Sig(D, "A", "T", True), 100.0, 5.0, _flat(10))])[("T", "all")]
    own = risk_eval.evaluate([(Sig(D, "A", "T", True, 0.05), 100.0, 5.0, _flat(10))])[("T", "all")]
    assert flat.hold_net_sum == pytest.approx(-0.017) and own.hold_net_sum == pytest.approx(-0.05)
    assert own.by_r[1.0].row()["net"] == pytest.approx(-0.05)


# ---- step 4: inference against the market-wide rule ----------------------------------------------------------

def _universe(days, mean_ret, noise, n_base=5, n_pat=2, seed=1):
    """Baseline signals every day with a price drift of `mean_ret` over the 10 bars, and a pattern with the same plus an edge."""
    import random
    rng = random.Random(seed)
    sigs = []
    for i, d in enumerate(days):
        for tag, n, extra in ((risk_eval.BASELINE, n_base, 0.0), ("EDGE", n_pat, 0.03), ("NOISE", n_pat, 0.0)):
            for _ in range(n):
                end = 100.0 * (1 + mean_ret + extra + rng.gauss(0, noise))
                bars = [B(100, 100.5, 99.5, 100)] * 9 + [B(100, max(100.5, end), min(99.5, end), end)]
                sigs.append((Sig(d, "T%d" % i, tag, True), 100.0, 5.0, bars))
    return sigs


def _days(n):
    from datetime import timedelta
    return [date(2024, 1, 1) + timedelta(days=i) for i in range(n)]


def test_inference_flags_a_pattern_that_beats_the_market_rule_and_not_pure_noise():
    inf = risk_eval.inference(risk_eval.evaluate(_universe(_days(200), 0.0, 0.01)), "all", reps=300)
    hold = inf["EDGE"]["hold"]
    assert hold["excess"]["lo"] > 0 and hold["excess"]["q"] < risk_eval.Q_MAX
    assert hold["verdict"] in (risk_eval.BEATS_ONLY, risk_eval.POSITIVE)
    assert inf["NOISE"]["hold"]["verdict"] in (risk_eval.NONE_, risk_eval.LUCK)
    assert inf["EDGE"]["hold"]["excess"]["point"] == pytest.approx(0.03, abs=0.01)


def test_the_excess_is_zero_for_a_pattern_identical_to_the_baseline():
    inf = risk_eval.inference(risk_eval.evaluate(_universe(_days(100), 0.0, 0.0)), "all", reps=100)
    assert inf["NOISE"]["hold"]["excess"]["point"] == pytest.approx(0.0, abs=1e-12)


def test_net_below_zero_is_not_called_positive_even_if_it_beats_the_baseline():
    inf = risk_eval.inference(risk_eval.evaluate(_universe(_days(200), -0.05, 0.01)), "all", reps=300)
    assert inf["EDGE"]["hold"]["net"]["point"] < 0 and inf["EDGE"]["hold"]["verdict"] != risk_eval.POSITIVE


def test_thin_patterns_are_reported_but_not_tested_nor_in_the_family():
    sigs = _universe(_days(200), 0.0, 0.01)
    sigs.append((Sig(_days(200)[0], "ZZ", "TINY", True), 100.0, 5.0, _flat(10)))
    inf = risk_eval.inference(risk_eval.evaluate(sigs), "all", reps=100)
    assert inf["TINY"]["hold"]["verdict"] == risk_eval.THIN and inf["TINY"]["hold"]["net"]["q"] is None
    assert inf["TINY"]["hold"]["net"]["point"] == pytest.approx(-0.017)


def test_q_values_never_fall_below_their_p_and_every_key_is_tested_per_pattern():
    inf = risk_eval.inference(risk_eval.evaluate(_universe(_days(120), 0.0, 0.01)), "all", reps=100)
    for by_k in inf.values():
        assert set(by_k) == set(risk_eval.KEYS)
        for r in by_k.values():
            for kind in ("net", "excess"):
                assert r[kind]["p"] is None or r[kind]["q"] >= r[kind]["p"]


def test_inference_without_a_baseline_is_empty_and_the_text_never_prints_none():
    assert risk_eval.inference(risk_eval.evaluate([(_sig(), 100.0, 5.0, _flat(10))]), "all") == {}
    inf = risk_eval.inference(risk_eval.evaluate(_universe(_days(120), 0.0, 0.01)), "all", reps=100)
    text = risk_eval.format_inference(inf, "all")
    assert "EDGE" in text and "None" not in text and "verdict" in text


def test_snapshot_carries_the_cost_mode_and_the_inference_for_both_scopes():
    import json

    groups = risk_eval.evaluate(_universe(_days(120), 0.0, 0.01))
    payload = json.loads(json.dumps(risk_eval.snapshot_payload(groups, (D, D), min_n=1, cost_mode="model", reps=100)))
    assert payload["cost_mode"] == "model" and set(payload["inference"]) == {"all", "liquid"}
    assert "excess" in payload["inference"]["all"]["EDGE"]["2"] and "hold_r" in payload["scopes"]["all"][0]
    assert risk_eval.snapshot_payload(groups, (D, D), min_n=1, reps=None)["inference"] == {}


def test_the_excess_is_before_cost_so_a_cheaper_to_trade_pattern_does_not_look_skilful():
    """Same returns as the market, but each pattern trade carries a much lower cost than the baseline trades."""
    import random
    rng = random.Random(5)
    sigs = []
    for i, d in enumerate(_days(150)):
        for tag, cost in ((risk_eval.BASELINE, 0.06), ("CHEAP", 0.005)):
            for _ in range(3):
                end = 100.0 * (1 + rng.gauss(0, 0.01))
                bars = [B(100, 100.5, 99.5, 100)] * 9 + [B(100, max(100.5, end), min(99.5, end), end)]
                sigs.append((Sig(d, "T%d" % i, tag, True, cost), 100.0, 5.0, bars))
    cheap = risk_eval.inference(risk_eval.evaluate(sigs), "all", reps=200)["CHEAP"]["hold"]
    assert abs(cheap["excess"]["point"]) < 0.01                                  # no return advantage over the market ...
    assert cheap["net"]["point"] > -0.02                                         # ... though its own net is far better (cost 0.5% vs 6%)
    assert cheap["verdict"] != risk_eval.BEATS_ONLY


# ---- step 5: entry at the next session's VWAP ----------------------------------------------------------------

def _rows(n):
    """n (date, Bar) pairs with closes 100, 101, 102 ... so every bar is recognisable."""
    from datetime import timedelta
    return [(date(2026, 1, 1) + timedelta(days=k), B(100 + k, 101 + k, 99 + k, 100 + k)) for k in range(n)]


def test_close_entry_uses_the_signal_close_and_the_next_horizon_bars():
    rows = _rows(15)
    entry, j, later = risk_eval.entry_and_path(rows, None, 2, "close")
    assert (entry, j) == (102, 2) and len(later) == risk_eval.HORIZON and later[0] is rows[3][1] and later[-1] is rows[12][1]


def test_vwap_entry_uses_the_next_sessions_vwap_and_replays_the_bars_after_that_session():
    rows = _rows(15)
    vwap = [None] * 15
    vwap[3] = 103.4
    entry, j, later = risk_eval.entry_and_path(rows, vwap, 2, "vwap")
    assert (entry, j) == (103.4, 3) and len(later) == risk_eval.HORIZON
    assert later[0] is rows[4][1] and later[-1] is rows[13][1]         # starts AFTER the entry session


def test_vwap_entry_needs_a_usable_vwap_and_enough_later_sessions():
    rows = _rows(15)
    vwap = [None] * 15
    assert risk_eval.entry_and_path(rows, vwap, 2, "vwap") is None                  # nobody traded / impossible bar: no entry, no result
    assert risk_eval.entry_and_path(rows, None, 2, "vwap") is None
    vwap[13] = 113.0
    assert risk_eval.entry_and_path(rows, vwap, 12, "vwap") is None                 # entry session 13 + 10 later sessions do not exist
    vwap[3] = 103.0
    assert risk_eval.entry_and_path(rows, vwap, 2, "vwap") is not None


def test_close_entry_matures_one_session_earlier_than_vwap_entry():
    rows = _rows(13)
    vwap = [100.0] * 13
    assert risk_eval.entry_and_path(rows, vwap, 2, "close") is not None             # 2 + 10 = 12 < 13
    assert risk_eval.entry_and_path(rows, vwap, 2, "vwap") is None                  # 2 + 1 + 10 = 13, not < 13


def test_the_stop_and_targets_follow_the_entry_price_not_the_signal_close():
    # entry 100 (VWAP) while the signal close was 104: with ATR 5 the stop is 90 and the 1R target 110, both from 100
    bars = _flat(2) + [B(100, 112, 99, 111)] + _flat(7, 111)
    g = risk_eval.evaluate([(_sig(), 100.0, 5.0, bars)])[("T", "all")]
    assert g.by_r[1.0].row()["target_pct"] == 1.0


def test_snapshot_records_the_entry_mode_and_the_text_header_names_it():
    import json

    groups = risk_eval.evaluate([(_sig(), 100.0, 5.0, _flat(10))])
    assert json.loads(json.dumps(risk_eval.snapshot_payload(groups, (D, D), min_n=1, reps=None, entry_mode="vwap")))["entry_mode"] == "vwap"
    assert risk_eval.snapshot_payload(groups, (D, D), min_n=1, reps=None)["entry_mode"] == "close"
    rows = risk_eval.table(groups, "all")
    assert "next session's VWAP" in risk_eval.format_text(rows, (D, D), "vwap") and "signal-day close" in risk_eval.format_text(rows, (D, D))


def test_an_unknown_entry_mode_is_refused_before_touching_the_database():
    with pytest.raises(ValueError):
        risk_eval.load_inputs(entry_mode="open")


# ---- batched loading (13 Nov 2026): memory bounded by a batch of stocks, same result as loading everything ------------------------

class _FakeCursor:
    """Answers the four kinds of query `iter_inputs` makes from a small in-memory world: stocks A, B, C with 14 flat bars each,
    one baseline signal per stock on its first bar, and no pattern signals."""

    def __init__(self, log):
        self.log, self.rows = log, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.log.append((sql.split(" FROM ")[0][:60], params))
        days = [D + timedelta(days=i) for i in range(14)]
        if "min(session_date)" in sql:
            self.rows = [(D,)]
        elif sql.startswith("SELECT DISTINCT ticker FROM signal_components"):
            self.rows = [("A",), ("B",), ("C",)]
        elif "FROM price_bars b LEFT JOIN price_adj" in sql:
            chunk = params[1]
            self.rows = [(tk, d, 100.0, 101.0, 99.0, 100.0, 1, 1e9, 1e7, 100.0) for tk in chunk for d in days]   # last: prev
        elif "FROM signal_log sl" in sql:
            self.rows = []
        elif "FROM signal_components sc" in sql:
            self.rows = [(D, tk, 5.0, 1e9) for tk in params[-1]]           # (since, FREEZE_SINCE, chunk)
        else:
            raise AssertionError(sql)

    def fetchone(self):
        return self.rows[0]

    def fetchall(self):
        return self.rows


class _FakeConn:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return _FakeCursor(self.log)


from datetime import timedelta  # noqa: E402  (kept next to its only user)


def test_run_loads_stocks_in_batches_and_gives_the_same_result_as_one_big_batch(monkeypatch):
    import vg.db

    log = []
    monkeypatch.setattr(vg.db, "connect", lambda: _FakeConn(log))
    small, w_small = risk_eval.run()
    chunks_small = [p[1] for q, p in log if q.startswith("SELECT b.ticker")]
    assert risk_eval.BATCH_TICKERS >= 3 and chunks_small == [["A", "B", "C"]]

    log.clear()
    real_iter = risk_eval.iter_inputs
    monkeypatch.setattr(risk_eval, "iter_inputs", lambda *a, **k: real_iter(*a, **{**k, "batch": 2}))
    big, w_big = risk_eval.run()
    assert [p[1] for q, p in log if q.startswith("SELECT b.ticker")] == [["A", "B"], ["C"]]       # loaded two stocks, then one
    assert w_big == w_small == (D, D)
    g1, g2 = small[(risk_eval.BASELINE, "all")], big[(risk_eval.BASELINE, "all")]
    assert g1.n == g2.n == 3
    assert g1.by_r[2.0].row() == g2.by_r[2.0].row() and g1.hold_net_sum == pytest.approx(g2.hold_net_sum)


def test_evaluate_into_accumulates_batches_exactly():
    a = [(_sig(), 100.0, 5.0, _flat(10)), (_sig(), 100.0, 5.0, [B(100, 130, 85, 100)] + _flat(9))]
    b = [(_sig(), 100.0, 5.0, _flat(10, 99.0))]
    together = risk_eval.evaluate(a + b)
    parts: dict = {}
    risk_eval.evaluate(iter(a), into=parts)                    # any iterable, not only a list
    returned = risk_eval.evaluate(b, into=parts)
    assert returned is parts and parts[("T", "all")].n == together[("T", "all")].n == 3
    for r in (1.0, 2.0, 3.0):
        assert parts[("T", "all")].by_r[r].row() == together[("T", "all")].by_r[r].row()
    assert parts[("T", "all")].days[D].n == 3


def test_load_inputs_still_returns_everything_in_one_list_and_validates_first(monkeypatch):
    import vg.db

    monkeypatch.setattr(vg.db, "connect", lambda: _FakeConn([]))
    sigs, window = risk_eval.load_inputs()
    assert len(sigs) == 3 and window == (D, D)
    with pytest.raises(ValueError):
        risk_eval.iter_inputs(entry_mode="open")                # raised by the call itself, before any iteration or database access


def test_a_pattern_on_fewer_than_150_session_days_is_reported_not_tested_however_strong():
    """The 13 Nov 2026 floor: 30 independent blocks (150 session days). 100 days of a +5% edge is still 'too little data'."""
    assert risk_eval.MIN_DAYS == 150 == risk_eval.research.MIN_DAYS
    sigs = _universe(_days(300), 0.0, 0.01)
    keep = set(_days(300)[:100])                                  # EDGE signals exist on only the first 100 sessions
    sigs = [x for x in sigs if x[0].tag != "EDGE" or x[0].day in keep]
    inf = risk_eval.inference(risk_eval.evaluate(sigs), "all", reps=100)
    assert inf["EDGE"]["hold"]["days"] == 100 and inf["EDGE"]["hold"]["verdict"] == risk_eval.THIN and inf["EDGE"]["hold"]["net"]["p"] is None
    assert inf["NOISE"]["hold"]["verdict"] != risk_eval.THIN       # 300 days: tested


def test_signals_and_baseline_stop_before_the_forward_record(monkeypatch):
    """Audit stage 3 #4 (21 Nov 2026): the retrospective test reads no session on/after engine.FREEZE_SINCE from signal_log; price bars
    still load without an upper bound so a late in-sample signal can reach its exit."""
    import vg.db
    from vg.engine import FREEZE_SINCE

    log = []
    monkeypatch.setattr(vg.db, "connect", lambda: _FakeConn(log))
    risk_eval.run()
    sigs = [(q, p) for q, p in log if q.startswith("SELECT sc.session_date, sc.ticker, sc.atr14")]
    assert sigs and all(p[1] == FREEZE_SINCE for _q, p in sigs)
    src = __import__("inspect").getsource(risk_eval._iter_inputs)
    assert "sl.session_date < %s" in src and "sc.session_date < %s" in src
    bars = [p for q, p in log if q.startswith("SELECT b.ticker")]
    assert bars and all(len(p) == 2 for p in bars)                   # (since, chunk): no upper bound on the prices
