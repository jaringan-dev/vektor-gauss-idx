"""research/ihsg_flow/lib.py: the pure parts of the frozen index-level test (PRAREGISTRASI-UJI-IHSG-DRAF.md). Synthetic data only, no database."""

from __future__ import annotations

import os
import random
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research", "ihsg_flow"))
import lib  # noqa: E402


def make_days(n=400, start=date(2024, 1, 1), seed=1, drift=0.0):
    rng = random.Random(seed)
    out, px, d = [], 1000.0, start
    for _ in range(n):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        px *= 1 + drift + rng.gauss(0, 0.008)
        v = 1e12 * (1 + rng.random())
        out.append(lib.Day(d, px, rng.gauss(0, 1) * 1e10, v, 100, rng.randint(30, 70), rng.gauss(0, 1) * 1e10))
        d += timedelta(days=1)
    return out


def test_features_do_not_look_ahead():
    days = make_days()
    full = lib.features(days)
    cut = 250
    part = lib.features(days[:cut + 1])
    for key in ("f5", "z_f5", "ret5", "day_ret", "nv", "br5", "near_high", "pos10", "z_retail"):
        assert full[key][cut] == part[key][cut], key
    # altering the future must not move any earlier feature
    days2 = [lib.Day(d.date, d.ihsg * (3 if i > cut else 1), d.f, d.v, d.n_liquid, d.n_up, d.retail) for i, d in enumerate(days)]
    again = lib.features(days2)
    for key in ("z_f5", "ret5", "nv", "br5", "near_high", "pos10"):
        assert again[key][cut] == full[key][cut], key


def test_zscore_window_excludes_today():
    x = [1.0, 2.0] * 60 + [100.0]
    z = lib.zscore(x, 120)
    assert z is not None and z > 50                       # today's spike is measured against the 120 sessions before it
    assert lib.zscore(x, 119) is None                     # not enough history
    assert lib.zscore([1.0] * 120 + [5.0], 120) is None   # sd = 0 -> undefined, not infinite


def test_forward_return_enters_at_next_close():
    days = make_days(30)
    R = lib.forward_returns(days, 5)
    assert abs(R[3] - (days[9].ihsg / days[4].ihsg - 1)) < 1e-12      # t=3: enter t+1=4, exit 4+5=9
    assert R[-1] is None and R[-6] is None and R[-7] is not None


def test_dev_and_holdout_are_separate():
    days = make_days(900, start=date(2023, 1, 2))
    F = lib.features(days)
    pred = lib.HYPOTHESES["H1 asing masuk"][0]
    last_dev = max(i for i, d in enumerate(days) if d.date <= lib.DEV_END)
    idx, _s, _r = lib.sample(days, F, pred, 5, "dev")
    assert idx and all(days[t].date <= lib.DEV_END and t + 1 + 5 <= last_dev for t in idx)      # no dev return window reaches into 2026
    idx, _s, _r = lib.sample(days, F, pred, 5, "hold")
    assert idx and all(days[t].date >= lib.HOLD_START for t in idx)


def _planted(shift=0, n=900, seed=3, effect=0.01):
    """Signal on random days; the day-t+2 return (the h=1 window of a signal on t) gets +effect. `shift` moves the signal flags."""
    rng = random.Random(seed)
    sig = [rng.random() < 0.15 for _ in range(n)]
    ih, px = [], 1000.0
    for t in range(n):
        px *= 1 + rng.gauss(0, 0.006) + (effect if t >= 2 and sig[t - 2] else 0.0)
        ih.append(px)
    days = [lib.Day(date(2020, 1, 1) + timedelta(days=t), ih[t], 0, 1, 100, 50, None) for t in range(n)]
    flags = sig[shift:] + [False] * shift if shift else sig
    return days, flags


def test_a_planted_effect_is_found_and_a_shifted_signal_is_not():
    days, sig = _planted()
    r = lib.forward_returns(days, 1)
    pairs = [(s, x) for s, x in zip(sig, r) if x is not None]
    s, x = [p[0] for p in pairs], [p[1] for p in pairs]
    res = lib.d_test(s, x, block=5, direction=+1, reps=400)
    assert res["D"] > 0.007 and res["lo"] > 0 and res["p"] < 0.01
    # the same signal moved one day: the effect must collapse (this is the look-ahead / alignment control)
    s2 = s[1:] + [False]
    res2 = lib.d_test(s2, x, block=5, direction=+1, reps=400)
    assert abs(res2["D"]) < 0.003 and not lib.excludes_zero_in_direction(res2)


def test_a_null_signal_is_not_significant_and_placebo_agrees():
    rng = random.Random(9)
    days = make_days(900, seed=5)
    r = [x for x in lib.forward_returns(days, 5) if x is not None]
    sig = [rng.random() < 0.2 for _ in r]
    res = lib.d_test(sig, r, block=5, direction=+1, reps=400)
    assert not (lib.excludes_zero_in_direction(res) and res["p"] < 0.01)
    p = lib.placebo_p(sig, r, 5, +1, perms=200)
    assert p is not None and p > 0.01


def test_holm():
    out = lib.holm([0.01, 0.04, 0.03, None])
    assert out[0] == 0.03 and abs(out[1] - 0.06) < 1e-12 and abs(out[2] - 0.06) < 1e-12 and out[3] is None      # monotone step-down
    assert lib.holm([0.6, 0.7]) == [1.0, 1.0]                                                                  # capped at 1


def test_episodes_do_not_overlap_and_economics_use_costs():
    idx = list(range(40))
    sig = [True] * 40
    eps = lib.episodes(idx, sig, 5)
    assert eps == [0, 5, 10, 15, 20, 25, 30, 35]
    r = [0.02] * 40
    e = lib.econ(idx, sig, r, 5, +1, 0.003, reps=200)
    assert abs(e["mean"] - 0.017) < 1e-12 and e["pass_econ"] and e["win"] == 1.0
    e2 = lib.econ(idx, sig, r, 5, -1, 0.003, reps=200)          # avoiding a window that rose: the avoided return is negative
    assert e2["mean"] < 0 and not e2["pass_econ"]


# ---------------------------------------------------------------------------------------------------------------- forward stage

def _run_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("ihsg_run", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research", "ihsg_flow", "run.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_forward_sample_starts_on_the_frozen_date_but_features_use_the_past():
    days = make_days(900, start=date(2024, 1, 1))
    F = lib.features(days)
    pred = lib.HYPOTHESES[lib.FORWARD_HYPOTHESIS][0]
    idx, sig, r = lib.sample(days, F, pred, 5, "fwd")
    assert idx and all(days[t].date >= lib.FORWARD_SINCE for t in idx)
    assert all(t + 6 < len(days) for t in idx)                                   # return window complete
    first = idx[0]
    assert days[first].date >= lib.FORWARD_SINCE and F["z_f5"][first] is not None   # the 120-session window reaches back before the start


def test_forward_verdict_is_interim_until_the_frozen_block_threshold():
    res = {"D": 0.01, "lo": 0.002, "hi": 0.02, "p": 0.001, "eff_blocks": 29.8, "direction": 1}
    v = lib.forward_verdict(res, 0.001)
    assert v["decision"] is None and "antara" in v["status"]                     # a great-looking interim result is still not a decision
    res["eff_blocks"] = 30.0
    assert lib.forward_verdict(res, 0.001)["decision"] == "didukung"
    assert lib.forward_verdict(res, 0.2)["decision"] == "tidak didukung"         # placebo fails
    assert lib.forward_verdict({**res, "lo": -0.001}, 0.001)["decision"] == "tidak didukung"
    assert lib.forward_verdict({**res, "p": 0.06}, 0.001)["decision"] == "tidak didukung"


def test_forward_stage_prints_interim_report_and_never_the_old_windows(tmp_path):
    days = make_days(900, start=date(2024, 1, 1))
    p = tmp_path / "d.csv"
    rows = ["session_date,ihsg,f_net,v_flow,v_all,n_liquid,n_up,retail"]
    for d in days:
        rows.append(f"{d.date},{d.ihsg},{d.f},{d.v},{d.v},{d.n_liquid},{d.n_up},{d.retail}")
    p.write_text("\n".join(rows))
    text = _run_module().run(str(p), "forward")
    assert "UJI KE DEPAN" in text and "ad9ce1e" in text and "ANTARA" in text.upper()
    assert "PENGEMBANGAN" not in text and "HOLDOUT" not in text


def test_forward_stage_with_no_data_after_the_start_says_so(tmp_path):
    days = make_days(200, start=date(2025, 1, 1))
    p = tmp_path / "d.csv"
    rows = ["session_date,ihsg,f_net,v_flow,v_all,n_liquid,n_up,retail"]
    for d in days:
        rows.append(f"{d.date},{d.ihsg},{d.f},{d.v},{d.v},{d.n_liquid},{d.n_up},{d.retail}")
    p.write_text("\n".join(rows))
    assert "Belum ada hari" in _run_module().run(str(p), "forward")
