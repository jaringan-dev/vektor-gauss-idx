"""K10–K13 research maths (vg.research): bootstrap, FDR, folds/regimes, cost model, verdict. Pure, synthetic data."""

import random
from datetime import date, timedelta

import pytest

from vg import research as rs


def _days(n, start=date(2023, 1, 2)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


# ---- K10 ------------------------------------------------------------------------------------

def test_bootstrap_is_deterministic_and_centred_on_the_point_estimate():
    rng = random.Random(3)
    s, n = [2.0 + rng.gauss(0, 1.0) for _ in range(100)], [1.0] * 100
    a = rs.block_bootstrap(s, n, reps=200, seed=1)
    assert a == rs.block_bootstrap(s, n, reps=200, seed=1) and a != rs.block_bootstrap(s, n, reps=200, seed=2)
    assert sum(a) / len(a) == pytest.approx(sum(s) / 100, abs=0.15)


def test_interval_contains_the_truth_for_iid_days_and_p_value_flags_a_real_effect():
    rng = random.Random(5)
    n = [3.0] * 400
    s = [3 * (0.02 + rng.gauss(0, 0.01)) for _ in n]                    # true mean edge +2%
    r = rs.interval(s, n, reps=400)
    assert r["lo"] < 0.02 < r["hi"] and r["lo"] > 0 and r["p"] < 0.01
    flat = rs.interval([3 * rng.gauss(0, 0.01) for _ in n], n, reps=400)
    assert flat["lo"] < 0 < flat["hi"] and flat["p"] > 0.05


def test_clustered_days_widen_the_interval_versus_independent_days():
    """Same number of signals and the same average edge: when whole days share a common shock the interval must be wider."""
    rng = random.Random(9)
    T = 300
    indep = [sum(rng.gauss(0, 0.02) for _ in range(10)) + 10 * 0.005 for _ in range(T)]
    shocks = [rng.gauss(0, 0.02) for _ in range(T)]
    clustered = [10 * (0.005 + sh) for sh in shocks]                 # every signal that day moves together
    counts = [10.0] * T
    wi = rs.interval(indep, counts, reps=300)
    wc = rs.interval(clustered, counts, reps=300)
    assert (wc["hi"] - wc["lo"]) > 2 * (wi["hi"] - wi["lo"])


def test_empty_or_signal_free_input_is_handled():
    assert rs.block_bootstrap([], []) == [] and rs.block_bootstrap([0.0] * 5, [0.0] * 5) == []
    assert rs.interval([0.0] * 5, [0.0] * 5)["point"] is None


def test_block_bootstrap_handles_wraparound_blocks():
    out = rs.block_bootstrap([1.0, 1.0, 1.0], [1.0, 1.0, 1.0], block=5, reps=50, seed=3)
    assert out and all(x == pytest.approx(1.0) for x in out)


def test_benjamini_hochberg_matches_a_hand_computation_and_keeps_none():
    q = rs.bh_qvalues([0.01, 0.04, 0.03, None, 0.20])
    # sorted p: .01 .03 .04 .20 (m=4) -> raw .04 .06 .0533 .20 -> monotone from the top: .04 .0533 .0533 .20
    assert q[0] == pytest.approx(0.04) and q[2] == pytest.approx(0.0533, abs=1e-3) and q[1] == pytest.approx(0.0533, abs=1e-3)
    assert q[3] is None and q[4] == pytest.approx(0.20)
    assert all(x is None or x >= p for x, p in zip(q, [0.01, 0.04, 0.03, None, 0.20]))


def test_effective_blocks_counts_signal_days_not_signals():
    assert rs.effective_blocks([100.0, 0, 0, 50.0, 0, 0, 0, 0, 0, 1.0]) == pytest.approx(3 / 5)


# ---- K12 ------------------------------------------------------------------------------------

def test_fold_labels_and_purge_drop_the_end_of_every_fold():
    days = [date(2023, 6, 1) + timedelta(days=i) for i in range(0, 120)]
    labels = rs.fold_labels(days)
    assert labels[0] == "2023H1" and labels[-1] == "2023H2"
    keep = rs.purge_mask(labels, embargo=10)
    last_h1 = max(i for i, l in enumerate(labels) if l == "2023H1")
    assert keep[last_h1 - 10] and not keep[last_h1 - 9] and not keep[last_h1] and keep[last_h1 + 1]
    assert not keep[-1] and not keep[-10] and keep[-11]


def test_fold_edges_use_only_kept_days_and_hide_thin_folds():
    days = _days(300)
    n = [5.0] * 300
    s = [0.01 * 5] * 300
    folds = rs.fold_edges(days, s, n, min_n=30)
    assert all(f["edge"] == pytest.approx(0.01) for f in folds if f["edge"] is not None)
    assert sum(f["n"] for f in folds) < sum(n)                       # purged days were left out
    thin = rs.fold_edges(days, s, [0.0] * 295 + [1.0] * 5, min_n=30)
    assert all(f["edge"] is None for f in thin)


def test_regimes_follow_the_index_trend():
    days = _days(200)
    close = {d: 100.0 * (1.004 ** i) for i, d in enumerate(days[:100])}
    close.update({d: close[days[99]] * (0.996 ** (i - 99)) for i, d in enumerate(days) if i >= 100})
    lab = rs.regime_labels(days, close)
    assert lab[30] == "flat" and lab[90] == "up" and lab[190] == "down"          # first 60 days have no history -> flat
    e = rs.regime_edges(lab, [0.02] * 200, [1.0] * 200)
    assert e["up"]["edge"] == pytest.approx(0.02) and e["up"]["n"] > 0 and e["down"]["n"] > 0


# ---- K13 ------------------------------------------------------------------------------------

@pytest.mark.parametrize("price,tick", [(150, 1), (300, 2), (1500, 5), (4000, 10), (8000, 25)])
def test_tick_sizes(price, tick):
    assert rs.tick_size(price) == tick


def test_cost_rises_when_the_stock_is_thinner_or_more_volatile_and_is_capped():
    liquid = rs.round_trip_cost(4840, 1_000e9, 120)
    thin = rs.round_trip_cost(4840, 2e9, 120)
    wild = rs.round_trip_cost(4840, 2e9, 600)
    assert 0.003 < liquid < thin < wild <= rs.COST_CAP
    assert rs.round_trip_cost(50, 1e6, 5) == rs.COST_CAP                   # a hopeless name hits the cap
    assert rs.round_trip_cost(4840, 1e9, None) > rs.FEE                     # missing ATR falls back to a 3% volatility


def test_liquid_large_caps_are_cheaper_than_the_flat_assumption_and_illiquid_ones_dearer():
    assert rs.round_trip_cost(4840, 1_000e9, 120) < 0.017 < rs.round_trip_cost(300, 1e9, 15)


# ---- verdict ----------------------------------------------------------------------------------

def _res(**over):
    base = {"n": 5000, "days": 300, "edge_raw": {"lo": -0.01}, "edge_neut": {"lo": -0.01}, "edge_net": {"lo": -0.01},
            "q_net": 0.5, "folds_pos": 0.4}
    base.update(over)
    return base


def test_strength_ladder():
    assert rs.strength(_res(n=50)) == "Too little data" and rs.strength(_res(days=10)) == "Too little data"
    assert rs.strength(_res()) == "No evidence of an edge"
    assert rs.strength(_res(edge_raw={"lo": 0.002})) == "Mostly a size or liquidity effect"
    assert rs.strength(_res(edge_raw={"lo": 0.002}, edge_neut={"lo": 0.001}, q_neut=0.02)) == "Real but too small to pay the costs"
    good_net = {"lo": 0.001, "point": 0.008}
    assert rs.strength(_res(edge_neut={"lo": 0.001}, q_neut=0.02, edge_net=good_net, q_net=0.03, folds_pos=0.8)).startswith("Candidate")
    assert rs.strength(_res(edge_neut={"lo": 0.001}, q_neut=0.02, edge_net=good_net, q_net=0.03, folds_pos=0.5)) == "Real but too small to pay the costs"
    assert rs.strength(_res(edge_neut={"lo": 0.001}, q_neut=0.02, edge_net=good_net, q_net=0.5, folds_pos=0.9)) == "Real but too small to pay the costs"
    # 11 Nov 2026: "real" must also survive testing many patterns on the matched edge itself
    assert rs.strength(_res(edge_neut={"lo": 0.001}, q_neut=0.04)) == "Real but too small to pay the costs"
    assert rs.strength(_res(edge_neut={"lo": 0.001}, q_neut=0.30)) == "Weak: may be luck among many patterns"


def test_fee_includes_the_sales_tax_and_price_based_patterns_are_listed():
    assert rs.FEE == pytest.approx(0.004)
    assert {"MARKUP", "AKUM-ASING", "TIKET-BESAR-AKUM", "BROKER2-ASING-AKUM", "KSEI-KONFIRM"} <= rs.PRICE_CONDITIONED
    assert not {"FOREIGN-INST", "BROKER-DOMISILI-KONFIRM", "KSEI-INST-AKUM", "CROSSING-TINGGI"} & rs.PRICE_CONDITIONED


def test_analyze_reports_both_q_values_and_the_matched_folds():
    rng = random.Random(5)
    days = _days(700)
    per = {"REAL": _tag(rng, 0.03, 0.05), "NOISE": _tag(rng, 0.0, 0.005), "MARKUP": _tag(rng, 0.0, 0.005)}
    out = rs.analyze(days, per, {}, reps=300)
    assert out["REAL"]["q_neut"] < 0.05 and out["REAL"]["q_net"] > 0.5            # real before costs, eaten by a 5% cost
    assert out["REAL"]["strength"] == "Real but too small to pay the costs" and out["REAL"]["folds_pos_neut"] == 1.0
    assert out["MARKUP"]["price_conditioned"] and not out["REAL"]["price_conditioned"]


def test_the_matched_edge_leaves_the_flagged_stocks_out_of_their_own_bucket():
    sql = rs._sql()
    assert "(bm.s5 - fl.fs) / (bm.n5 - fl.fn)" in sql and "WHERE bm.n5 > fl.fn" in sql
    assert "avg(r5) AS m5" not in sql                                               # the old self-including bucket mean is gone


def test_the_research_query_gets_more_sort_memory_for_its_own_transaction_only(monkeypatch):
    """11 Nov 2026: at the server's 4 MB every sort spilled to temp files and WSL's disk on C: grew ~6 GB per run; at 128 MB the
    query wrote ~0.5 GB of temp and the disk file did not grow (measured)."""
    monkeypatch.delenv("VG_RESEARCH_WORK_MEM", raising=False)
    assert rs.work_mem() == "128MB"
    monkeypatch.setenv("VG_RESEARCH_WORK_MEM", "256MB")
    assert rs.work_mem() == "256MB"
    for bad in ("lots", "256", "1GB; DROP TABLE x", "999999MB"):
        monkeypatch.setenv("VG_RESEARCH_WORK_MEM", bad)
        assert rs.work_mem() == rs.WORK_MEM_DEFAULT
    import inspect

    src = inspect.getsource(rs.load_series)
    assert "set_config('work_mem', %s, true)" in src                              # local to the transaction, a parameter, not SQL text


def test_returns_are_clipped_each_day_before_the_matched_edge_but_the_raw_edge_is_not():
    sql = rs._sql()
    assert "percentile_cont(%(wlo)s)" in sql and "percentile_cont(%(whi)s)" in sql
    assert "LEAST(GREATEST(b.r5, pc.lo), pc.hi) AS r5" in sql                     # the bucket rows AND the signal's own bk.r5
    assert "sum(ret2_h5 - ret2_h5_all) AS s_raw" in sql                            # raw: the unclipped Track record number (never uses bk.r5)
    assert 0 < rs.WINSOR <= 0.05


def _tag(rng, mean_edge, cost, days=700, per_day=6, noise=0.02):
    n = [float(per_day)] * days
    raw = [per_day * (mean_edge + rng.gauss(0, noise / 3)) for _ in range(days)]
    return {"n": n, "raw": raw, "neut": list(raw), "cost": [per_day * cost] * days}


def test_analyze_separates_a_real_edge_from_noise_and_applies_fdr():
    rng = random.Random(11)
    days = _days(700)
    per = {"REAL": _tag(rng, 0.03, 0.005), "NOISE": _tag(rng, 0.0, 0.005), "COSTLY": _tag(rng, 0.004, 0.017)}
    out = rs.analyze(days, per, {}, reps=300)
    assert out["REAL"]["strength"].startswith("Candidate") and out["REAL"]["q_net"] < 0.05 and out["REAL"]["folds_pos"] == 1.0
    assert out["NOISE"]["strength"] == "No evidence of an edge"
    assert out["COSTLY"]["strength"] in ("Real but too small to pay the costs", "No evidence of an edge") and out["COSTLY"]["edge_net"]["point"] < 0
    assert out["REAL"]["mean_cost"] == pytest.approx(0.005) and out["REAL"]["eff_blocks"] == pytest.approx(700 / 5)


def test_analyze_skips_patterns_with_no_signals_and_arrays_respect_scope_and_window():
    days = _days(30)
    rows = [("A", days[2], True, 2, 0.02, 0.01, 0.006, 0.008, 0.012), ("A", days[3], False, 3, 0.03, 0.02, 0.01, 0.015, 0.025),
            ("A", days[20], True, 1, 0.0, 0.0, 0.003, 0.001, 0.002)]
    d_all, per = rs.arrays(days, rows, scope="all")
    assert per["A"]["n"][2] == 2 and per["A"]["n"][3] == 3 and sum(per["A"]["n"]) == 6
    assert per["A"]["fac"][2] == pytest.approx(0.008) and sum(per["A"]["fac"]) == pytest.approx(0.024)
    assert per["A"]["unc"][2] == pytest.approx(0.012) and sum(per["A"]["unc"]) == pytest.approx(0.039)
    d_liq, per_l = rs.arrays(days, rows, scope="liquid")
    assert per_l["A"]["n"][3] == 0 and sum(per_l["A"]["n"]) == 3
    d_since, per_s = rs.arrays(days, rows, scope="all", since=days[10])
    assert len(d_since) == 20 and sum(per_s["A"]["n"]) == 1
    assert rs.analyze(days, {"EMPTY": {"n": [0.0] * 30, "raw": [0.0] * 30, "neut": [0.0] * 30, "cost": [0.0] * 30}}, {}, reps=10) == {}


def test_text_report_lists_every_pattern():
    rng = random.Random(1)
    days = _days(400)
    res = {"window": ["a", "b"], "results": {"all": {"full": rs.analyze(days, {"X": _tag(rng, 0.0, 0.01, days=400)}, {}, reps=100)}}}
    text = rs.format_text(res)
    assert "X " in text and "No evidence of an edge" in text and "neutral" in text


# ---- audit stage 3 (13 Nov 2026): economic hurdle, a missing q is never a pass, negative side, two-layer verdict --------------

def test_a_missing_q_value_is_never_a_pass():
    # before 13 Nov a matched edge with q_neut = None was labelled "Real but too small"; now it cannot be called real
    assert rs.strength(_res(edge_neut={"lo": 0.001})) == "Weak: may be luck among many patterns"
    assert rs.signal_exists(_res(edge_neut={"lo": 0.001})) is False
    assert rs.signal_exists(_res(edge_neut={"lo": 0.001}, q_neut=0.02)) is True
    assert rs.signal_exists(_res(n=50, edge_neut={"lo": 0.001}, q_neut=0.02)) is False          # too little data


def test_the_economic_hurdle_is_separate_from_statistical_significance():
    base = dict(edge_neut={"lo": 0.001}, q_neut=0.02, q_net=0.03, folds_pos=0.9)
    assert rs.pays(_res(edge_net={"lo": 0.0005, "point": rs.HURDLE_NET}, **base)) is True
    tiny = _res(edge_net={"lo": 0.0005, "point": 0.003}, **base)                                # positive range, q ok, folds ok, but +0.3% < 0.5%
    assert rs.pays(tiny) is False and not rs.strength(tiny).startswith("Candidate")
    assert rs.strength(tiny) == "Real but too small to pay the costs"                           # the statistical layer still says "real"
    assert rs.pays(_res(edge_net={"lo": -0.001, "point": 0.02}, **base)) is False


def test_the_two_verdict_lines_never_let_significance_pass_for_viability():
    signal, econ = rs.layers(_res(edge_neut={"lo": 0.001}, q_neut=0.02, edge_net={"lo": -0.04, "point": -0.047}))
    assert signal.startswith("Yes") and econ.startswith("Does not pay") and "-4.70%" in econ and "0.5%" in econ
    signal, econ = rs.layers(_res(edge_neut={"lo": 0.001}, q_neut=0.02, edge_net={"lo": 0.01, "point": 0.02}, q_net=0.01, folds_pos=0.9))
    assert signal.startswith("Yes") and econ.startswith("Pays") and "+2.00%" in econ
    assert rs.layers(_res(edge_neut={"lo": 0.001}, q_neut=0.4))[0].startswith("Maybe")
    assert rs.layers(_res())[0] == "Not shown" and rs.layers(_res(n=10)) == ("Too little data to say", "Too little data to say")
    assert "None" not in rs.layers(_res(edge_net={"lo": None, "point": None}))[1]


def test_interval_reports_the_negative_side_too():
    rng = random.Random(8)
    n = [3.0] * 400
    neg = rs.interval([3 * (-0.02 + rng.gauss(0, 0.01)) for _ in n], n, reps=400)
    assert neg["hi"] < 0 and neg["p_neg"] < 0.01 and neg["p"] > 0.9
    pos = rs.interval([3 * (0.02 + rng.gauss(0, 0.01)) for _ in n], n, reps=400)
    assert pos["p"] < 0.01 and pos["p_neg"] > 0.9
    assert rs.interval([0.0] * 5, [0.0] * 5)["p_neg"] is None


def test_avoid_signal_needs_a_whole_interval_below_zero_a_corrected_q_and_consistent_folds():
    ok = _res(edge_neut={"hi": -0.001, "point": -0.003}, q_neg=0.02, folds_neg_neut=0.9)
    assert rs.avoid_signal(ok) is True
    assert rs.avoid_signal(_res(edge_neut={"hi": 0.001, "point": -0.003}, q_neg=0.02, folds_neg_neut=0.9)) is False   # interval touches zero
    assert rs.avoid_signal(_res(edge_neut={"hi": -0.001}, q_neg=0.4, folds_neg_neut=0.9)) is False                     # lost among many patterns
    assert rs.avoid_signal(_res(edge_neut={"hi": -0.001}, q_neg=0.02, folds_neg_neut=0.4)) is False                    # not consistent
    assert rs.avoid_signal(_res(edge_neut={"hi": -0.001})) is False                                                    # a missing q is never a pass
    assert rs.avoid_signal(_res(n=50, edge_neut={"hi": -0.001}, q_neg=0.02, folds_neg_neut=1.0)) is False


def test_analyze_flags_a_reliably_negative_pattern_as_an_avoid_signal_and_not_a_buy():
    rng = random.Random(21)
    days = _days(700)
    per = {"BAD": _tag(rng, -0.01, 0.005), "REAL": _tag(rng, 0.03, 0.005), "NOISE": _tag(rng, 0.0, 0.005)}
    out = rs.analyze(days, per, {}, reps=300)
    bad = out["BAD"]
    assert bad["avoid"] is True and bad["avoid_value"] == pytest.approx(0.01, abs=0.003) and bad["q_neg"] < 0.05 and bad["folds_neg_neut"] == 1.0
    assert bad["strength"] == "No evidence of an edge"                       # never promoted to a buy verdict
    assert out["REAL"]["avoid"] is False and out["REAL"]["avoid_value"] is None      # (a zero-edge pattern can be flagged by luck at the FDR rate: not asserted)
    assert not out["NOISE"]["strength"].startswith("Candidate")
    assert out["REAL"]["signal"].startswith("Yes") and out["REAL"]["economics"].startswith("Pays")
    assert out["BAD"]["economics"].startswith("Does not pay")


def test_the_cli_text_marks_avoid_signals():
    rng = random.Random(21)
    res = rs.analyze(_days(700), {"BAD": _tag(rng, -0.01, 0.005)}, {}, reps=200)
    text = rs.format_text({"window": ["a", "b"], "results": {"all": {"full": res}}}, "all", "full")
    assert "AVOID-SIGNAL" in text and "None" not in text


# ---- audit stage 3, step 2 (13 Nov 2026): sector + momentum adjusted edge -------------------------------------------------------

def _res_fac(**over):
    base = _res(edge_neut={"lo": 0.001}, q_neut=0.02, edge_fac={"lo": 0.001, "hi": 0.01}, q_fac=0.03)
    base.update(over)
    return base


def test_the_sql_builds_leave_out_sector_and_momentum_benchmarks_from_the_same_clipped_returns():
    sql = rs._sql()
    for needle in ("tickers t ON t.ticker = r.ticker", "t.sector", "price_chg_5d", "rs_ihsg_20d", "ntile(3)", "TABLE r_fls", "TABLE r_fl5", "TABLE r_fl20", "TABLE r_fla",
                   "(sm.s - fls.fs) / (sm.n - fls.fn)", "AS s_fac"):
        assert needle in sql, needle
    assert "COALESCE(lo_s - lo_a, 0) + COALESCE(lo_5 - lo_a, 0) + COALESCE(lo_20 - lo_a, 0)" in sql       # a group with no peers adds 0
    assert "(bm.s5 - fl.fs) / (bm.n5 - fl.fn) AS lo_b" in sql and "WHERE bm.n5 > fl.fn" in sql              # the original matched edge is unchanged
    assert sql.count("r5 - lo_b") >= 1 and "sum(r5 - lo_b) AS s_neut" in sql


def test_factor_ok_is_none_when_the_result_predates_the_controls_and_otherwise_needs_a_positive_interval_and_q():
    assert rs.factor_ok(_res()) is None
    assert rs.factor_ok(_res_fac()) is True
    assert rs.factor_ok(_res_fac(edge_fac={"lo": -0.001})) is False
    assert rs.factor_ok(_res_fac(q_fac=0.4)) is False
    assert rs.factor_ok(_res_fac(q_fac=None)) is False                                  # a missing q is never a pass here either


def test_a_pattern_that_is_real_against_size_peers_but_not_against_sector_and_momentum_fades():
    faded = _res_fac(edge_fac={"lo": -0.002}, q_fac=0.5)
    assert rs.matched_ok(faded) is True and rs.signal_exists(faded) is False
    assert rs.strength(faded) == "Fades after sector and momentum controls"
    signal, econ = rs.layers(faded)
    assert signal.startswith("No: real against size/liquidity peers") and econ.startswith("Does not pay")
    assert rs.strength(_res_fac()) == "Real but too small to pay the costs"
    assert "after sector and momentum controls" in rs.layers(_res_fac())[0]
    # without the controls (old results) nothing changes
    assert rs.strength(_res(edge_neut={"lo": 0.001}, q_neut=0.02)) == "Real but too small to pay the costs"


def test_candidate_also_needs_the_factor_controls():
    good = dict(edge_net={"lo": 0.002, "point": 0.01}, q_net=0.01, folds_pos=0.9)
    assert rs.strength(_res_fac(**good)).startswith("Candidate")
    assert not rs.strength(_res_fac(edge_fac={"lo": -0.002}, q_fac=0.5, **good)).startswith("Candidate")


def test_an_avoid_signal_must_survive_the_factor_controls_too():
    base = dict(edge_neut={"hi": -0.001, "point": -0.003}, q_neg=0.02, folds_neg_neut=0.9)
    assert rs.avoid_signal(_res(**base)) is True                                                       # no controls available: the matched test decides
    assert rs.avoid_signal(_res(edge_fac={"hi": -0.001, "point": -0.002}, q_neg_fac=0.03, folds_neg_fac=0.9, **base)) is True
    assert rs.avoid_signal(_res(edge_fac={"hi": 0.002, "point": -0.0005}, q_neg_fac=0.03, folds_neg_fac=0.9, **base)) is False   # interval touches zero
    assert rs.avoid_signal(_res(edge_fac={"hi": -0.001}, q_neg_fac=0.4, folds_neg_fac=0.9, **base)) is False
    assert rs.avoid_signal(_res(edge_fac={"hi": -0.001}, q_neg_fac=0.03, folds_neg_fac=0.3, **base)) is False


def _tag_fac(rng, neut_edge, fac_edge, cost, days=700, per_day=6, noise=0.02):
    n = [float(per_day)] * days
    raw = [per_day * (neut_edge + rng.gauss(0, noise / 3)) for _ in range(days)]
    fac = [per_day * (fac_edge + rng.gauss(0, noise / 3)) for _ in range(days)]
    return {"n": n, "raw": raw, "neut": list(raw), "cost": [per_day * cost] * days, "fac": fac}


def test_analyze_computes_the_adjusted_edge_with_its_own_family_wide_q_and_the_fade_verdict():
    rng = random.Random(33)
    per = {"HOT-SECTOR": _tag_fac(rng, 0.004, 0.0, 0.017), "GENUINE": _tag_fac(rng, 0.03, 0.03, 0.005), "NOISE": _tag_fac(rng, 0.0, 0.0, 0.005)}
    out = rs.analyze(_days(700), per, {}, reps=300)
    hot = out["HOT-SECTOR"]
    assert hot["q_neut"] < 0.05 and hot["strength"] == "Fades after sector and momentum controls"        # real vs size peers, gone after the controls
    assert hot["edge_fac"]["lo"] <= 0 and hot["folds_pos_fac"] is not None and hot["q_fac"] is not None
    assert out["GENUINE"]["strength"].startswith("Candidate") and out["GENUINE"]["q_fac"] < 0.05
    for r in out.values():
        assert r["q_fac"] >= r["p_fac"] and r["q_neg_fac"] >= r["p_neg_fac"]


def test_analyze_without_the_factor_column_leaves_the_adjusted_fields_out():
    rng = random.Random(34)
    out = rs.analyze(_days(700), {"A": _tag(rng, 0.03, 0.005)}, {}, reps=100)
    assert "edge_fac" not in out["A"] and "q_fac" not in out["A"] and out["A"]["strength"].startswith("Candidate")
    assert "n/a" in rs.format_text({"window": ["a", "b"], "results": {"all": {"full": out}}}, "all", "full")


def test_the_cli_text_shows_the_adjusted_column():
    rng = random.Random(35)
    res = rs.analyze(_days(700), {"A": _tag_fac(rng, 0.004, 0.0, 0.017)}, {}, reps=100)
    text = rs.format_text({"window": ["a", "b"], "results": {"all": {"full": res}}}, "all", "full")
    assert "sector+mom" in text and "Fades after sector and momentum controls" in text and "None" not in text


def test_the_query_is_a_sequence_of_indexed_analysed_temp_tables_then_a_daily_select_and_a_cluster_select():
    setup, daily, cluster = rs._statements()
    creates = [x for x in setup if x.lstrip().startswith("CREATE TEMP TABLE")]
    assert len(creates) == 16 and all("ON COMMIT DROP" in x for x in creates)                    # nothing outlives the transaction
    assert sum(1 for x in setup if x.startswith("ANALYZE")) == 15 and sum(1 for x in setup if x.startswith("CREATE INDEX")) == 15
    assert setup.index("ANALYZE r_bk") < setup.index([x for x in setup if "TABLE r_sb" in x][0])   # built before they are read
    assert daily.lstrip().startswith("SELECT tag, session_date, liq") and "FROM r_j" in daily and "AS s_unc" in daily and "AS s_fac" in daily
    assert cluster.lstrip().startswith("SELECT t.scope, t.tag") and "FROM (SELECT DISTINCT scope, tag" in cluster
    assert rs._sql().count(";\n") == len(setup) + 1                                              # setup + daily + cluster, separated
    custom = rs._statements("(SELECT 1 AS x) q")
    assert "(SELECT 1 AS x) q" in " ".join([*custom[0], custom[1]])


def test_without_cluster_the_cluster_tables_and_select_are_left_out():
    setup, daily, cluster = rs._statements(with_cluster=False)
    assert cluster is None and not any("r_cell" in x or "r_e " in x for x in setup)
    assert len([x for x in setup if x.lstrip().startswith("CREATE TEMP TABLE")]) == 14 and "FROM r_j" in daily


def test_the_unclipped_matched_edge_reads_the_raw_returns_with_the_same_leave_out_benchmark():
    sql = rs._sql()
    assert "b.r5 AS r5u" in sql and "sum(r5u) AS s5u" in sql and "sum(r5u) AS fsu" in sql
    assert "(bm.s5u - fl.fsu) / (bm.n5 - fl.fn) AS lo_bu" in sql and "sum(r5u - lo_bu) AS s_unc" in sql


def test_cluster_cells_are_stock_by_block_with_a_five_day_block_and_both_scopes():
    sql = rs._sql()
    assert "((row_number() OVER (ORDER BY session_date)) - 1) / %(block)s AS blk" in sql
    assert "CROSS JOIN (VALUES ('all'), ('liquid')) v(sc)" in sql and "WHERE v.sc = 'all' OR j.liq" in sql
    assert "GROUP BY v.sc, j.tag, j.ticker, j.blk" in sql


def test_load_series_runs_every_statement_in_order_with_the_same_parameters_and_reads_the_last_one(monkeypatch):
    import vg.db

    seen = []

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            seen.append((sql.lstrip()[:30], params))
            self.last = sql

        def fetchall(self):
            if self.last.lstrip().startswith("SELECT tag, session_date, liq"):
                return [("T", date(2026, 1, 5), True, 3, 0.01, 0.02, 0.03, 0.04, 0.05)]
            if self.last.lstrip().startswith("SELECT t.scope, t.tag"):
                return [("all", "T", 3.0, 0.01, 0.02, 0.03, 0.04, 5, 1.0, 2.0, 3.0, 4.0, 6, 1.5, 2.5, 3.5, 4.5, 0.5, 0.6, 0.7, 0.8)]
            if "FROM market_breadth2 ORDER BY" in self.last:
                return [(date(2026, 1, 5),)]
            return []

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def cursor(self):
            return Cur()

    monkeypatch.setattr(vg.db, "connect", lambda: Conn())
    cal, rows, idx = rs.load_series()
    assert rows == [("T", date(2026, 1, 5), True, 3, 0.01, 0.02, 0.03, 0.04, 0.05)] and cal == [date(2026, 1, 5)]
    texts = [t for t, _ in seen]
    first = lambda prefix: next(i for i, t in enumerate(texts) if t.startswith(prefix))  # noqa: E731
    assert first("CREATE TEMP TABLE r_bk") < first("ANALYZE r_sb") < first("SELECT tag, session_date, liq")
    assert not any(t.startswith("SELECT t.scope") for t in texts) and not any("r_cell" in t for t in texts)      # no cluster unless asked
    final_params = [p for t, p in seen if t.startswith("SELECT tag, session_date, liq")][0]
    assert final_params["wlo"] == rs.WINSOR and final_params["liq"] == rs.LIQUID_VALUE_IDR and final_params["fee"] == rs.FEE
    assert final_params["block"] == rs.BLOCK
    seen.clear()
    cal, rows, idx, pieces = rs.load_series(with_cluster=True)                                                   # the same, plus the cluster pieces
    assert seen[-2][0].startswith("SELECT t.scope") or any(t.startswith("SELECT t.scope") for t, _ in seen)
    assert pieces["all"]["T"]["gs"] == 5 and pieces["all"]["T"]["gb"] == 6 and pieces["all"]["T"]["neut"]["vb"] == pytest.approx(1.5)
    assert pieces["all"]["T"]["net"] == {"mean": 0.04, "vs": 4.0, "vb": 4.5, "vc": 0.8}


# ---- independent-observation floor (13 Nov 2026) ------------------------------------------------------------------------------

def test_a_pattern_needs_thirty_independent_blocks_before_any_verdict():
    assert rs.MIN_EFF_BLOCKS == 30 and rs.MIN_DAYS == 150 and rs.MIN_N == 100
    assert rs.strength(_res(days=149)) == "Too little data" and rs.strength(_res(days=150)) == "No evidence of an edge"
    # the case that "passed" on 45 signal days: a big after-cost edge, tiny q, but only nine independent blocks
    big = dict(n=147, days=45, edge_neut={"lo": 0.03}, q_neut=0.01, edge_net={"lo": 0.03, "point": 0.07}, q_net=0.01, folds_pos=1.0)
    assert rs.strength(_res(**big)) == "Too little data" and rs.pays(_res(**big)) is False and rs.signal_exists(_res(**big)) is False
    assert rs.layers(_res(**big)) == ("Too little data to say", "Too little data to say")
    assert rs.avoid_signal(_res(n=147, days=45, edge_neut={"hi": -0.02}, q_neg=0.01, folds_neg_neut=1.0)) is False
    enough = dict(big, days=150)
    assert rs.strength(_res(**enough)).startswith("Candidate")


def test_analyze_marks_a_short_history_as_too_little_data_even_with_a_strong_edge():
    rng = random.Random(41)
    out = rs.analyze(_days(700), {"SPARSE": _sparse(rng, 100, 0.05), "DENSE": _sparse(rng, 400, 0.05)}, {}, reps=100)
    assert out["SPARSE"]["days"] == 100 and out["SPARSE"]["strength"] == "Too little data"
    assert out["SPARSE"]["economics"].startswith("Too little data")
    assert out["DENSE"]["days"] == 400 and out["DENSE"]["strength"] != "Too little data"


def _sparse(rng, active_days, edge, per_day=6, days=700):
    n = [float(per_day) if i < active_days else 0.0 for i in range(days)]
    raw = [per_day * (edge + rng.gauss(0, 0.007)) if i < active_days else 0.0 for i in range(days)]
    return {"n": n, "raw": raw, "neut": list(raw), "cost": [per_day * 0.005 if i < active_days else 0.0 for i in range(days)]}


# ---- horizon (18 Nov 2026): 5 days stays the same query; 20 days swaps only the return column, the market benchmark, block and embargo ----

def test_the_default_horizon_is_the_original_five_day_query():
    sql = rs._sql()
    assert "r.r5 IS NOT NULL" in sql and "r_mb" not in sql and "r20" not in sql
    assert "JOIN market_breadth2 mb ON mb.session_date = sb.session_date" in sql
    assert rs._sql(horizon=5) == sql


def test_the_20_day_query_reads_r20_as_the_horizon_return_and_averages_the_benchmark_from_the_same_rows():
    sql = rs._sql("(SELECT 1)", horizon=20)
    assert "SELECT r.session_date, r.ticker, r.r20 AS r5," in sql and "WHERE r.r20 IS NOT NULL" in sql
    assert "r.r5 IS NOT NULL" not in sql
    assert "CREATE TEMP TABLE r_mb ON COMMIT DROP AS SELECT session_date, avg(r20) AS ret2_h5_all FROM ret2_daily WHERE r20 IS NOT NULL" in sql
    assert "JOIN r_mb mb ON mb.session_date = sb.session_date" in sql and "JOIN market_breadth2 mb" not in sql
    assert sql.index("CREATE TEMP TABLE r_mb") < sql.index("CREATE TEMP TABLE r_j")        # the benchmark exists before the join that uses it


def test_an_unknown_horizon_is_refused_not_guessed():
    with pytest.raises(ValueError):
        rs._statements(horizon=7)


def test_the_rewrite_for_another_horizon_fails_loudly_if_the_query_text_changed():
    with pytest.raises(AssertionError):
        rs._for_horizon(["CREATE TEMP TABLE r_bk AS SELECT 1", "CREATE TEMP TABLE r_j AS SELECT 1"], "r20")
    with pytest.raises(AssertionError):
        rs._for_horizon(["SELECT 1"], "r20")                                              # r_bk and r_j missing: not silently a 5-day run


def test_block_and_embargo_follow_the_horizon_but_never_shrink_below_the_originals():
    assert (rs.block_for(5), rs.embargo_for(5)) == (rs.BLOCK, rs.EMBARGO) == (5, 10)
    assert (rs.block_for(20), rs.embargo_for(20)) == (20, 20)


def test_a_longer_embargo_removes_more_days_from_each_fold():
    days = _days(400)
    sums, counts = [0.01] * 400, [5.0] * 400
    short = rs.fold_edges(days, sums, counts, embargo=10)
    long_ = rs.fold_edges(days, sums, counts, embargo=20)
    assert sum(f["n"] for f in long_) < sum(f["n"] for f in short)


def test_analyze_passes_the_embargo_to_every_fold_view():
    rng = random.Random(3)
    days = _days(400)
    per = {"X": _tag(rng, 0.01, 0.004, days=400)}
    a10 = rs.analyze(days, per, {}, reps=50, embargo=10)["X"]
    a30 = rs.analyze(days, per, {}, reps=50, embargo=30)["X"]
    assert sum(f["n"] for f in a30["folds"]) < sum(f["n"] for f in a10["folds"])


# ---- sector control and sensitivity modes (audit stage 2 #4, #7; stage 1 #6; 20 Nov 2026) ------------------------------------

def test_sector_less_stocks_fall_into_na_and_get_no_sector_correction():
    from vg import research as rs
    sql = rs._sql()
    assert "COALESCE(NULLIF(t.sector, ''), 'NA') AS sec" in sql and "COALESCE(t.sector, 'NA')" not in sql   # '' used to be its own group
    assert "CASE WHEN sb.sec <> 'NA' AND sm.n > fls.fn THEN (sm.s - fls.fs) / (sm.n - fls.fn) END AS lo_s" in sql
    assert "COALESCE(lo_s - lo_a, 0)" in sql            # a NULL lo_s means: no sector term, the other two corrections stay


def test_exit_traded_only_filters_the_stock_day_universe_and_needs_the_5_day_horizon():
    from vg import research as rs
    plain, filtered = rs._statements(with_cluster=False)[0][0], rs._statements(with_cluster=False, exit_traded_only=True)[0][0]
    assert "x5_traded" not in plain and "{exit_clause}" not in plain
    assert "AND r.session_date >= %(since)s AND r.x5_traded" in filtered
    with pytest.raises(ValueError, match="5-session exit"):
        rs._statements(horizon=20, exit_traded_only=True)
    assert "r.r20 AS r5" in rs._statements(with_cluster=False, horizon=20)[0][0]   # the 20-day rewrite still finds its text


def test_flag_filtered_source_keeps_the_columns_the_query_needs():
    from vg import flags
    from vg import research as rs
    assert rs.SNAPSHOT_MISMATCH_FLAG == flags.SNAPSHOT_MISMATCH
    src = rs.source_without_flag(rs.SNAPSHOT_MISMATCH_FLAG)
    assert src.startswith("(SELECT e.* FROM (") and "'broker_snapshot_mismatch' = ANY(f.flags)" in src
    assert f"FROM {src} s WHERE s.ret2_h5 IS NOT NULL" in rs._sql(source=src)


def test_sensitivity_runs_each_variant_with_its_own_setting(monkeypatch):
    from vg import research as rs
    calls = []

    def fake_run(fs, **kw):
        calls.append(kw)
        tagres = {"n": 500, "strength": "No evidence of an edge" if not kw.get("exit_traded_only") else "Mostly a size or liquidity effect",
                  "edge_fac": {"point": 0.001}}
        return {"results": {"all": {"full": {"MARKUP": tagres}}}}

    monkeypatch.setattr(rs, "run", fake_run)
    res = rs.sensitivity(None, reps=10)
    assert list(res) == ["base", "exit_traded", "no_snapshot_mismatch", "block_2h"]
    assert calls[1]["exit_traded_only"] is True and calls[3]["block"] == 10 and "broker_snapshot_mismatch" in calls[2]["source"]
    assert calls[0] == {"reps": 10, "horizon": 5}
    text = rs.format_sensitivity(res)
    assert "*Mostly a size or liqui" in text and "verdicts that differ from the base run: 1" in text


def test_run_reports_the_block_it_used(monkeypatch):
    from datetime import date as _d

    from vg import research as rs
    seen = {}

    def fake_load(source, **kw):
        seen.update(kw)
        return [_d(2026, 1, 2)], [], {}, {}

    monkeypatch.setattr(rs, "load_series", fake_load)
    out = rs.run(None, reps=10, block=10, exit_traded_only=True)
    assert seen["block"] == 10 and seen["exit_traded_only"] is True
    assert out["params"]["block"] == 10 and out["params"]["exit_traded_only"] is True
    assert rs.run(None, reps=10)["params"]["block"] == rs.BLOCK
