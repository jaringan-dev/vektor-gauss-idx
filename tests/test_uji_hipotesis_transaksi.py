"""scripts/uji_hipotesis_transaksi.py: skrip uji eksplorasi (baca-saja). Yang diuji adalah perilakunya: biaya, embargo, pemicu, statistik, uji
berpasangan, penjaga tanggal 2026-11-09 dan koneksi read-only. Tanpa database."""

import importlib.util
import sys
import types
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("uji_hipotesis_transaksi", ROOT / "scripts" / "uji_hipotesis_transaksi.py")
uji = importlib.util.module_from_spec(_spec)
sys.modules["uji_hipotesis_transaksi"] = uji
_spec.loader.exec_module(uji)

P = uji.parse_args([])
D0 = date(2024, 1, 1)


def row(i=0, close=1000.0, value=2e10, day_ret=None, rng5=None, vol=None, chg5=None, nff_d0=None, nff_w1=None, cons=None,
        retail_hi=None, finst_lo=None, r=None):
    return uji.Row(D0 + timedelta(days=i), "AAAA", close, value, day_ret, rng5, vol, chg5, 20.0, nff_d0, nff_w1, cons, retail_hi, finst_lo,
                   r if r is not None else {})


def test_user_cost_is_commission_plus_two_ticks():
    assert uji.cost_user(1000.0) == pytest.approx(0.0045 + 2 * 5 / 1000)      # Rp1.000: tick Rp5
    assert uji.cost_user(100.0) == pytest.approx(0.0045 + 2 * 1 / 100)        # tick Rp1 di bawah Rp200


def test_profit_factor():
    assert uji.profit_factor([0.02, -0.01, 0.01]) == pytest.approx(3.0)
    assert uji.profit_factor([0.01, 0.02]) == float("inf")
    assert uji.profit_factor([-0.01]) == 0.0
    assert uji.profit_factor([]) is None


def test_the_end_of_the_sample_is_purged_by_the_horizon_embargo():
    assert uji.allowed_limit(100, 5) == 100 - 1 - 10        # embargo minimal 10 sesi
    assert uji.allowed_limit(100, 20) == 100 - 1 - 20       # horizon 20: embargo 20


def test_dates_after_the_freeze_are_refused():
    with pytest.raises(SystemExit):
        uji.parse_args(["--until", "2026-11-10"])
    assert uji.parse_args(["--until", "2026-11-09"]).until == date(2026, 11, 9)
    assert uji.parse_args([]).until == date(2026, 11, 9)


def test_scenario_a_needs_the_volume_spike_and_the_up_close_both():
    assert uji.trig_a(row(vol=3.0, day_ret=0.03), P)
    assert not uji.trig_a(row(vol=2.0, day_ret=0.03), P)           # volume kurang dari 2,5x
    assert not uji.trig_a(row(vol=3.0, day_ret=0.01), P)           # naik kurang dari 2%
    assert not uji.trig_a(row(vol=None, day_ret=0.03), P)          # tidak ada data = bukan sinyal


def test_scenario_b_needs_a_narrow_range_and_a_flat_five_day_change():
    assert uji.trig_b(row(rng5=0.02, chg5=-0.01), P)
    assert not uji.trig_b(row(rng5=0.04, chg5=0.0), P)
    assert not uji.trig_b(row(rng5=0.02, chg5=0.05), P)


def test_flow_filters_treat_missing_as_not_a_signal():
    assert not uji.flow_retail_sell(row(retail_hi=None))
    assert uji.flow_retail_sell(row(retail_hi=-1.0))
    assert not uji.flow_retail_sell(row(retail_hi=1.0))
    assert uji.flow_inst_buy(row(finst_lo=5.0)) and not uji.flow_inst_buy(row(finst_lo=None))
    assert uji.flow_foreign_5d(row(nff_w1=1.0, cons=uji.CONSISTENCY_ACC)) and not uji.flow_foreign_5d(row(nff_w1=1.0, cons=3))


def test_no_scenario_uses_a_future_value():
    # Semua predikat hanya membaca kolom hari t; Row tidak punya kolom volume/harga sesudah t, dan r (return) tidak dibaca predikat mana pun.
    a = uji.arms(P)
    base = dict(vol=3.0, day_ret=0.03, rng5=0.01, chg5=0.0, nff_d0=1.0, nff_w1=1.0, cons=7, retail_hi=-1.0, finst_lo=1.0)
    for name, pred in a.items():
        assert pred(row(r={5: 0.5}, **base)) == pred(row(r={5: -0.5}, **base)), name


def test_signals_inside_the_embargo_or_without_a_benchmark_are_left_out():
    n = 60
    cal = [D0 + timedelta(days=i) for i in range(n)]
    di = {d: i for i, d in enumerate(cal)}
    rows = [row(i=i, r={5: 0.01}) for i in (0, 10, 49, 50, 59)]
    bench = {(cal[i], 5): 0.0 for i in (0, 10, 49, 59)}              # hari 50 tidak punya pembanding
    sigs = uji.collect_sigs(rows, lambda x: True, 5, di, n, bench, {})
    assert [s.di for s in sigs] == [0, 10, 49]                          # 59 dalam embargo (limit 49), 50 tanpa pembanding


def test_summary_numbers_for_a_known_set():
    n = 100
    sigs = [uji.Sig(i, 0.02, 0.0145, 0.02, 0.005, 0.001) for i in range(0, 40, 2)] + [uji.Sig(i, -0.01, 0.0145, 0.02, 0.005, 0.001) for i in range(1, 11, 2)]
    s = uji.summarize(sigs, 5, n, reps=200)
    assert s["n"] == 25 and s["days"] == 25
    assert s["gross"] == pytest.approx((20 * 0.02 + 5 * -0.01) / 25)
    assert s["net_u"] == pytest.approx(s["gross"] - 0.0145)
    assert s["win"] == pytest.approx(20 / 25)                           # net positif hanya pada yang +2%
    assert s["ex_n"] == pytest.approx(s["net_u"] - 0.005)
    assert s["eff"] == pytest.approx(25 / 5)


def test_verdict_needs_enough_blocks_and_a_positive_interval():
    base = {"n": 500, "eff": 40.0, "lo": 0.001, "hi": 0.02, "net_u": 0.008, "p": 0.001}
    assert uji.verdict(base, 0.01) == "lolos (eksplorasi)"
    assert uji.verdict(base | {"eff": 10.0}, 0.01) == "DATA KURANG"
    assert uji.verdict(base | {"lo": -0.001}, 0.01) == "tidak lolos"
    assert uji.verdict(base | {"net_u": 0.001}, 0.01) == "tidak lolos"
    assert uji.verdict(base, 0.5) == "tidak lolos"
    assert uji.verdict({"n": 0, "eff": 0.0}, None) == "DATA KURANG"


def test_paired_difference_recovers_a_constant_gap_and_ignores_days_without_both_arms():
    n = 200
    f = [uji.Sig(i, 0.03, 0.0145, 0.02, 0.0, None) for i in range(0, 150)]
    nf = [uji.Sig(i, 0.01, 0.0145, 0.02, 0.0, None) for i in range(0, 100)]       # hari 100-149 hanya punya lengan aliran
    pr = uji.paired_diff(f, nf, 5, n, reps=300)
    assert pr["days"] == 100
    assert pr["diff"] == pytest.approx(0.02)
    assert pr["lo"] > 0
    assert uji.paired_diff(f, [], 5, n, reps=50)["days"] == 0


def test_the_connection_is_opened_read_only(monkeypatch):
    seen = {}

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, *a):
            seen.setdefault("sql", []).append(sql)

    class Conn:
        read_only = False

        def cursor(self):
            return Cur()

    fake = types.SimpleNamespace(connect=lambda dsn: Conn())
    monkeypatch.setitem(sys.modules, "psycopg", fake)
    conn = uji.connect_readonly("postgresql://x")
    assert conn.read_only is True
    assert seen["sql"] == [f"SET statement_timeout = {uji.STATEMENT_TIMEOUT_MS}"]


def test_every_sql_statement_is_a_select():
    for sql in (uji.CAND_SQL, uji.BENCH_SQL, uji.CAL_SQL, uji.IHSG_SQL, uji.COVER_SQL):
        words = sql.upper().split()
        assert words[0] in ("SELECT", "WITH")
        assert not {"INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "TRUNCATE"} & set(words)
    assert "signal_snapshot" not in (uji.CAND_SQL + uji.BENCH_SQL + uji.COVER_SQL)       # tidak menyentuh catatan forward


def test_the_report_runs_end_to_end_on_synthetic_rows():
    n = 120
    cal = [D0 + timedelta(days=i) for i in range(n)]
    di = {d: i for i, d in enumerate(cal)}
    rows = [row(i=i, vol=3.0, day_ret=0.03, nff_d0=1.0, r={h: 0.01 for h in uji.HORIZONS}) for i in range(0, 90)]
    bench = {(d, h): 0.0 for d in cal for h in uji.HORIZONS}
    text = uji.run(rows, cal, di, bench, {}, (0, None, 0, None), uji.parse_args(["--reps", "50"]))
    assert "A1 A + asing net beli hari t" in text and "TAMBAHAN NILAI ALIRAN" in text and "H+20" in text
    assert "Not tested" in text
