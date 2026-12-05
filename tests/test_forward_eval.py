"""The first forward evaluation (vg.forward_eval) against FORWARD-REGISTER.md §2-§6. Pure: synthetic data, no database."""

import random
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from vg import forward_eval as fe
from vg.web import status as gate

ROOT = Path(__file__).resolve().parents[1]
REGISTER = (ROOT / "FORWARD-REGISTER.md").read_text(encoding="utf-8")


def _section(n: int) -> str:
    m = re.search(rf"^## {n}\..*?(?=^## )", REGISTER, re.M | re.S)
    assert m, f"FORWARD-REGISTER.md has no section {n}"
    return m.group(0)


# ---- the constants are the register's -----------------------------------------------------------------------------------------

def test_the_family_is_the_registers_list_of_17():
    line = next(ln for ln in _section(2).splitlines() if ln.startswith("`AKUM-ASING`"))
    assert tuple(re.findall(r"`([A-Z0-9-]+)`", line)) == fe.FAMILY and len(fe.FAMILY) == 17


def test_the_appendix_is_the_registers_minus_the_retired_tags():
    line = next(ln for ln in _section(2).splitlines() if "Di luar keluarga" in ln)
    listed = re.findall(r"`([A-Z0-9-]+)`", line.split("Tag dihentikan")[0])
    assert set(fe.APPENDIX) == {t for t in listed if t not in fe.ruleset.VERDICT_RETIRED}


def test_the_numbers_of_sections_3_to_6_are_the_registers():
    s3, s4, s5, s6 = _section(3), _section(4), _section(5), _section(6)
    assert "≥ Rp5 miliar" in s3 and fe.LIQUID_VALUE_IDR == 5_000_000_000
    assert "close ≥ Rp100" in s3 and fe.MIN_CLOSE == 100
    assert "naik > +2%, turun < −2%" in s3 and fe.FLAT_BAND == 0.02
    assert "≥ 5 pembanding" in s3 and fe.MIN_PEERS == 5
    assert "persentil 1 dan 99" in s3 and fe.WINSOR == (0.01, 0.99)
    assert "**A** 0,4%" in s3 and fe.FEE == 0.004
    assert "2 × 0,5 × 0,03 × √(Rp100 juta / nilai transaksi)" in s3 and (fe.IMPACT_K, fe.IMPACT_SIGMA, fe.ORDER_IDR) == (0.5, 0.03, 100_000_000)
    assert "2.000 ulangan" in s4 and fe.REPS == 2000
    assert "Seed: 20261111" in s4 and fe.SEED == 20261111
    assert "blok **5 hari** bila hari bersinyal < 120, blok **20 hari** bila ≥ 120" in s4
    assert (fe.BLOCK_SHORT, fe.BLOCK_LONG, fe.BLOCK_SWITCH_DAYS) == (5, 20, 120) and fe.SENSITIVITY_BLOCKS == (5, 10, 20)
    assert "lag 1, 5, 10, 20" in s4 and fe.AUTOCORR_LAGS == (1, 5, 10, 20)
    assert "tren 60 sesi ±3%" in s4 and (fe.REGIME_WINDOW, fe.REGIME_BAND) == (60, 0.03)
    assert "**≥ 300 sinyal dan ≥ 60 hari bersinyal**" in s5 and (fe.MIN_SIGNALS, fe.MIN_SIGNAL_DAYS) == (300, 60)
    assert "q < 0,10" in s6 and fe.Q_MAX == 0.10


def test_the_site_screen_and_the_evaluation_use_one_sample_minimum():
    assert (gate.MIN_SIGNALS, gate.MIN_SIGNAL_DAYS) == (fe.MIN_SIGNALS, fe.MIN_SIGNAL_DAYS)


def test_the_first_evaluation_date_is_the_65th_session_from_the_clock():
    assert fe.first_eval_date() == date(2027, 2, 15)


# ---- pure pieces -----------------------------------------------------------------------------------------------------------

def test_direction_classes_follow_the_two_percent_band():
    assert [fe.direction_class(x) for x in (0.0201, 0.02, 0.0, -0.02, -0.0201, None)] == ["up", "flat", "flat", "flat", "down", None]


def test_cost_scenarios():
    a, b, c = fe.costs(150, 10_000_000_000)                 # tick 1 below Rp200
    assert a == 0.004 and b == pytest.approx(0.004 + 1 / 150) and c == pytest.approx(b + 0.03 * (1e8 / 1e10) ** 0.5)
    assert fe.costs(6000, 1e10)[1] == pytest.approx(0.004 + 25 / 6000)


def test_block_length_switches_at_120_signal_days():
    assert (fe.block_for(119), fe.block_for(120)) == (5, 20)


def test_two_sided_p_is_twice_the_smaller_tail():
    assert fe.p_two_sided([-1, 1, 2, 3]) == pytest.approx(0.5)
    assert fe.p_two_sided([1, 2, 3]) == 0.0 and fe.p_two_sided([0, 0]) == 1.0 and fe.p_two_sided([]) is None


def _row(t, r5, chg=0.0, value=1e10, close=1000):
    return (t, r5, value, close, chg)


def test_b2_compares_with_untagged_stocks_of_the_same_direction_class():
    raw = [_row("TAG", 0.10, 0.05)] + [_row(f"U{i}", 0.01, 0.05) for i in range(5)] + [_row(f"F{i}", -0.50, 0.0) for i in range(9)]
    sig, dropped = fe.edges(date(2026, 11, 9), fe.universe(raw), {"TAG"}, "B2")
    assert dropped == 0 and len(sig) == 1 and sig[0].bench == pytest.approx(0.01) and sig[0].edge == pytest.approx(0.09)
    sig1, _ = fe.edges(date(2026, 11, 9), fe.universe(raw), {"TAG"}, "B1")             # B1: every untagged stock
    assert sig1[0].bench == pytest.approx((5 * 0.01 - 9 * 0.50) / 14)


def test_a_signal_with_fewer_than_five_peers_is_dropped_and_tagged_stocks_are_never_peers():
    raw = [_row("A", 0.1, 0.05), _row("B", 0.1, 0.05)] + [_row(f"U{i}", 0.0, 0.05) for i in range(4)]
    sig, dropped = fe.edges(date(2026, 11, 9), fe.universe(raw), {"A", "B"}, "B2")
    assert sig == [] and dropped == 2


def test_universe_p_keeps_liquid_priced_stocks_with_a_return():
    raw = [_row("OK", 0.0), _row("THIN", 0.0, value=4.9e9), _row("PENNY", 0.0, close=99), _row("NORET", None)]
    assert [r.ticker for r in fe.universe(raw, "P")] == ["OK"]
    assert {r.ticker for r in fe.universe(raw, "S")} == {"OK", "THIN", "PENNY"}


# ---- §5/§6 classes -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("args, want", [
    (("AKUM-ASING", 299, 90, 0.05, 0.08, 0.001, 0.01), fe.INCONCLUSIVE),
    (("AKUM-ASING", 400, 59, 0.05, 0.08, 0.001, 0.01), fe.INCONCLUSIVE),
    (("AKUM-ASING", 400, 90, 0.011, 0.08, 0.05, 0.01), fe.SUPPORTED),
    (("AKUM-ASING", 400, 90, 0.011, 0.08, 0.10, 0.01), fe.NO_EVIDENCE),       # q must be BELOW 0.10
    (("AKUM-ASING", 400, 90, 0.005, 0.08, 0.05, 0.01), fe.PROMISING),        # above 0, not above cost B
    (("AKUM-ASING", 400, 90, -0.001, 0.08, 0.05, 0.01), fe.NO_EVIDENCE),
    (("FOREIGN-INST", 4000, 900, 0.05, 0.08, 0.001, 0.01), fe.INVALID),
])
def test_classes(args, want):
    assert fe.classify(*args)["class"] == want


def test_a_consistent_negative_edge_is_flagged_not_promoted():
    c = fe.classify("MARKDOWN", 400, 90, -0.03, -0.01, 0.01, 0.01)
    assert c == {"class": fe.NO_EVIDENCE, "negative_consistent": True}


# ---- end to end on synthetic data with planted edges -------------------------------------------------------------------------

def _data(n_days=130, n_stocks=600):
    # 600 stocks a day: each planted tag holds 5, so the other tags' planted stocks (which are B2 peers of every tag but their own, as in
    # real data) move a B2 benchmark by about 0.1% only.
    rng = random.Random(7)
    d, days = date(2026, 11, 9), []
    while len(days) < n_days:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    plant = {"AKUM-ASING": 0.03, "MARKUP": 0.006, "CROSSING-TINGGI": 0.0, "MARKDOWN": -0.02, "FOREIGN-INST": 0.03}
    rows, members = {}, {t: {} for t in [*plant, "INSIDER2-AKUM"]}
    for i, day in enumerate(days):
        rr = []
        for k in range(n_stocks):
            t = f"S{k:02d}"
            rr.append((t, rng.gauss(0, 0.01), 1e10, 1000.0, (-0.05, 0.0, 0.05)[k % 3]))
        for j, (tag, e) in enumerate(plant.items()):
            names = {f"S{(5 * j + m + i) % n_stocks:02d}" for m in range(5)}
            members[tag][day] = names
            rr = [(t, r + e, v, c, chg) if t in names else (t, r, v, c, chg) for t, r, v, c, chg in rr]
        if i < 20:
            members["INSIDER2-AKUM"][day] = {"S70", "S71"}
        rows[day] = rr
    return fe.Data(days, rows, members, {}, {t: days[0] for t in members})


@pytest.fixture(scope="module")
def results():
    return {r["tag"]: r for r in fe.evaluate(_data(), reps=400)}


def test_planted_edges_land_in_the_registers_classes(results):
    assert results["AKUM-ASING"]["class"] == fe.SUPPORTED            # +3%, far above cost B (~0.9%)
    assert results["MARKUP"]["class"] == fe.PROMISING                # +0.6%: clearly above 0, below cost B
    assert results["CROSSING-TINGGI"]["class"] == fe.NO_EVIDENCE
    assert results["MARKDOWN"]["class"] == fe.NO_EVIDENCE and results["MARKDOWN"]["negative_consistent"] is True
    assert results["INSIDER2-AKUM"]["class"] == fe.INCONCLUSIVE and results["INSIDER2-AKUM"]["n"] == 40
    assert results["FOREIGN-INST"]["class"] == fe.INVALID and results["FOREIGN-INST"]["q"] is None   # appendix: outside BH
    assert results["KSEI2-INST-AKUM"]["n"] == 0 and results["KSEI2-INST-AKUM"]["class"] == fe.INCONCLUSIVE


def test_the_decision_uses_the_registers_block_and_reports_all_three(results):
    r = results["AKUM-ASING"]
    assert r["signal_days"] == 130 and r["decision"]["block"] == 20 and set(r["sensitivity_blocks"]) == {5, 10, 20}
    assert r["n"] == 650 and r["decision"]["point"] == pytest.approx(0.03, abs=0.003)
    assert r["B1"]["n"] == 650 and r["S_B2"]["point"] is not None and r["cost_mean"]["B"] == pytest.approx(0.004 + 5 / 1000)


def test_bh_runs_over_the_family_only(results):
    fam_q = [r["q"] for r in results.values() if r["family"] and r["decision"]["p"] is not None]
    assert fam_q and all(q is not None for q in fam_q)
    assert results["MARKUP"]["q"] >= results["MARKUP"]["decision"]["p"]


# ---- the command: sample sizes only before the first evaluation date ----------------------------------------------------------

def test_before_the_first_evaluation_date_the_command_prints_no_edge_or_class(monkeypatch, capsys, tmp_path):
    import vg.__main__ as cli

    monkeypatch.setattr(fe, "load", lambda until=None: _data(30))
    monkeypatch.setattr(fe, "first_eval_date", lambda since=fe.FREEZE_SINCE: date(2999, 1, 1))
    monkeypatch.setattr(fe.ruleset, "fingerprint", lambda: "f" * 64)
    assert cli.main(["forward-eval", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "sample status only" in out and "2999-01-01" in out
    for word in ("Supported", "Promising", "No robust evidence", "edge B2", "95%", "%"):
        assert word not in out, word
    assert '"sample_only": true' in (tmp_path / "report.json").read_text(encoding="utf-8")


def test_from_the_first_evaluation_date_the_command_prints_the_classes(monkeypatch, capsys):
    import vg.__main__ as cli

    monkeypatch.setattr(fe, "load", lambda until=None: _data(30))
    monkeypatch.setattr(fe, "first_eval_date", lambda since=fe.FREEZE_SINCE: date(2000, 1, 1))
    monkeypatch.setattr(fe.ruleset, "fingerprint", lambda: "f" * 64)
    assert cli.main(["forward-eval"]) == 0
    out = capsys.readouterr().out
    assert "First forward evaluation" in out and "Inconclusive" in out and "Block-length sensitivity" in out


def test_a_window_shorter_than_60_sessions_says_no_verdict_is_possible():
    head = {"sessions_with_r5": 55}
    assert "every tag is Inconclusive" in " ".join(fe.window_warning(head)) and "65th session" in " ".join(fe.window_warning(head))
    assert fe.window_warning({"sessions_with_r5": 60}) == []


def test_returns_use_outcomes2s_own_formula_with_only_the_gate_moved_to_t_plus_5():
    from vg import outcomes2

    sql = fe.returns_sql()
    assert "t0.rn + 5 <= (SELECT max(rn) FROM o2_grid)" in sql and "t0.rn + 10 <=" not in sql
    assert sql.replace("t0.rn + 5 <=", "t0.rn + 10 <=") == outcomes2._RETURNS     # nothing else differs from the site's formula


def test_returns_sql_refuses_if_outcomes2_changes_its_gate(monkeypatch):
    from vg import outcomes2

    monkeypatch.setattr(outcomes2, "_RETURNS", outcomes2._RETURNS.replace("t0.rn + 10 <=", "t0.rn + 11 <="))
    with pytest.raises(RuntimeError):
        fe.returns_sql()


def _amendment(name: str) -> str:
    m = re.search(rf"^### {name} .*?(?=^### |\Z)", REGISTER, re.M | re.S)
    assert m, f"FORWARD-REGISTER.md has no amendment {name}"
    return m.group(0)


def test_amendment_a3_fixes_both_readings_and_the_script_follows_it():
    a3 = _amendment("A3")
    assert "seluruh selang edge B2 di atas 0" in a3 and "`negative_consistent`" in a3
    assert "Sampel minimum §5 dihitung pada sampel keputusan" in a3 and "pembanding B2 (≥ 5 pembanding)" in a3
    assert "Tidak ada aturan sinyal, ambang, atau tanggal yang berubah" in a3
    assert "amandemen A3 butir 1" in _section(6) and "amandemen A3 butir 2" in _section(5)
    # reading 1: a whole interval below 0 is never Promising, whatever its q
    assert fe.classify("MARKDOWN", 400, 90, -0.03, -0.01, 0.001, 0.009)["class"] == fe.NO_EVIDENCE
    # reading 2: the minimum is on the decision sample, so signals dropped for too few peers do not count towards it
    raw = [_row("A", 0.1, 0.05)] + [_row(f"U{i}", 0.0, 0.05) for i in range(4)] + [_row(f"F{i}", 0.0, 0.0) for i in range(20)]
    sig, dropped = fe.edges(date(2026, 11, 9), fe.universe(raw), {"A"}, "B2")
    assert (len(sig), dropped) == (0, 1)


def test_the_full_report_names_the_a3_readings(monkeypatch, capsys):
    import vg.__main__ as cli

    monkeypatch.setattr(fe, "load", lambda until=None: _data(30))
    monkeypatch.setattr(fe, "first_eval_date", lambda since=fe.FREEZE_SINCE: date(2000, 1, 1))
    monkeypatch.setattr(fe.ruleset, "fingerprint", lambda: "f" * 64)
    assert cli.main(["forward-eval"]) == 0
    assert "Readings of amendment A3" in capsys.readouterr().out
