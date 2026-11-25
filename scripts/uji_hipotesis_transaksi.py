#!/usr/bin/env python3
"""Uji eksplorasi: apakah data aliran transaksi (broker/asing) menambah sesuatu di atas pemicu harga + volume biasa?

READ-ONLY terhadap PostgreSQL `vektorgauss`: koneksi dibuka dengan `read_only = True`, hanya SELECT, tidak ada tabel yang dibuat, diubah,
atau ditulis (termasuk `analysis_snapshot`). Hanya sesi SEBELUM 2026-11-09 (`engine.FREEZE_SINCE`): tidak menyentuh `signal_snapshot` atau
baris forward. Engine, ruleset, dan outcomes2 tidak diubah; skrip hanya membaca tabel yang sudah ada:

  price_bars (harga, nilai, penutup sebelumnya), signal_components (vol_surge, price_chg_5d, atr14, nff_d0, nff_w1,
  foreign_consistency_10d, retail_net_hi, finst_net_lo), ret2_daily (return v2: entri VWAP sesi t+1, penutup disesuaikan; r1/r3/r5/r10/r20).

Cara mengukur (sama dengan `research.py`, tidak ditulis ulang):
  * return kotor = ret2_daily.r{H}; biaya: (a) permintaan pemilik: komisi 0,45% + 2 tick (spread/slippage), tetap per saham;
    (b) model proyek `research.round_trip_cost` (komisi + 1 tick + dampak akar-kuadrat, order Rp100 juta);
  * pembanding "beli acak" = rata-rata r{H} semua saham likuid (nilai >= research.LIQUID_VALUE_IDR) pada hari sinyal yang sama;
    pembanding IHSG = COMPOSITE penutup t -> penutup t+H (pendekatan: entri saham adalah VWAP t+1, bukan penutup t);
  * selang kepercayaan = bootstrap blok hari (`research.interval`, blok = max(5, H)), dan embargo `research.embargo_for(H)` sesi di ujung
    sampel supaya jendela return tidak menyentuh periode forward;
  * blok efektif = hari bersinyal / blok (`research.effective_blocks`); di bawah `research.MIN_EFF_BLOCKS` (30) = "DATA KURANG".

BUKAN uji pra-registrasi: ambang di bawah dipilih sebelum melihat hasil tetapi tidak dibekukan, jumlah barisnya banyak (koreksi BH dicetak),
dan hasilnya satu rezim pasar (2020-2026, bias penyintas). Not tested. Deskripsi data, bukan saran beli atau jual.

Skenario B TIDAK memakai "tepat sebelum ekspansi volume" sebagai syarat masuk: itu melihat masa depan (volume sesi t+1 dan seterusnya belum
ada saat sinyal dibuat). Yang diuji: B1 (sideways + aliran) dan B3 (B1 + lonjakan volume pada hari t itu sendiri, yang sudah diketahui saat penutupan).

Jalankan dari akar repo:   PYTHONPATH=src python3 scripts/uji_hipotesis_transaksi.py
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import median
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vg import research  # noqa: E402  (aturan biaya, bootstrap, embargo: dipakai dari sumbernya)

CUTOFF = date(2026, 11, 9)           # = engine.FREEZE_SINCE; tidak boleh dilewati (lihat parse_args)
HORIZONS = (1, 3, 5, 10, 20)
RET_COL = {1: "r1", 3: "r3", 5: "r5", 10: "r10", 20: "r20"}
USER_FEE = 0.0045                    # komisi + pajak round-trip menurut pemilik
USER_TICKS = 2                       # slippage: 2 tick di total (1 tick spread bolak-balik + 1 tick), diminta 1-2 tick
CONSISTENCY_ACC = 6                  # = engine.CONSISTENCY_ACC (>= 6 dari 10 hari asing net beli); dibaca dari engine bila bisa
STATEMENT_TIMEOUT_MS = 600_000


class Row(NamedTuple):
    d: date
    ticker: str
    close: float
    value: float
    day_ret: float | None
    rng5: float | None
    vol_surge: float | None
    chg5: float | None
    atr14: float | None
    nff_d0: float | None
    nff_w1: float | None
    cons10: int | None
    retail_hi: float | None
    finst_lo: float | None
    r: dict            # {H: return atau None}


# ---------------------------------------------------------------------------------------------------------------
# Definisi skenario (fungsi murni; ambang dari argumen supaya bisa diganti tanpa menyentuh kode)
# ---------------------------------------------------------------------------------------------------------------

def trig_a(x: Row, p: argparse.Namespace) -> bool:
    """Pemicu harga + volume (Skenario A; kontrol C-A): lonjakan volume dan penutupan menguat. Hanya data yang ada saat penutupan t."""
    return (x.vol_surge is not None and x.vol_surge >= p.vol_surge and x.day_ret is not None and x.day_ret > p.up)


def trig_b(x: Row, p: argparse.Namespace) -> bool:
    """Pemicu sideways (Skenario B; kontrol C-B): rentang penutupan 5 sesi dan perubahan 5 hari sama-sama < ambang."""
    return (x.rng5 is not None and x.rng5 < p.rng and x.chg5 is not None and abs(x.chg5) < p.rng)


def flow_foreign_today(x: Row) -> bool:
    return x.nff_d0 is not None and x.nff_d0 > 0


def flow_retail_sell(x: Row) -> bool:
    """Ritel PASTI net jual hari ini (batas atas net < 0, `retail_net_hi`); None = tidak terbaca = bukan tanda."""
    return x.retail_hi is not None and x.retail_hi < 0


def flow_foreign_5d(x: Row) -> bool:
    return x.nff_w1 is not None and x.nff_w1 > 0 and x.cons10 is not None and x.cons10 >= CONSISTENCY_ACC


def flow_inst_buy(x: Row) -> bool:
    """Institusi asing PASTI net beli hari ini (batas bawah net > 0, `finst_net_lo`)."""
    return x.finst_lo is not None and x.finst_lo > 0


def arms(p: argparse.Namespace) -> dict:
    """nama -> predikat. A0/B0 = kontrol C (tanpa filter aliran); sisanya menambah aliran; '-nf' = pemicu tanpa aliran (untuk uji berpasangan)."""
    a1 = lambda x: trig_a(x, p) and flow_foreign_today(x)
    a2 = lambda x: a1(x) and flow_retail_sell(x)
    b1 = lambda x: trig_b(x, p) and flow_foreign_5d(x)
    b2 = lambda x: b1(x) and flow_inst_buy(x)
    b3 = lambda x: b1(x) and x.vol_surge is not None and x.vol_surge >= p.b_vol
    return {
        "A0 kontrol: volume+naik, TANPA aliran": lambda x: trig_a(x, p),
        "A1 A + asing net beli hari t": a1,
        "A2 A1 + ritel pasti net jual": a2,
        "B0 kontrol: sideways, TANPA aliran": lambda x: trig_b(x, p),
        "B1 B + asing 5h positif & konsisten": b1,
        "B2 B1 + institusi asing pasti net beli": b2,
        "B3 B1 + lonjakan volume hari t": b3,
    }


def pairs(p: argparse.Namespace) -> list[tuple[str, object, object]]:
    """(label, predikat dengan aliran, predikat pembanding pada pemicu yang sama TANPA aliran itu)."""
    a = arms(p)
    A1, A2 = a["A1 A + asing net beli hari t"], a["A2 A1 + ritel pasti net jual"]
    B1, B2, B3 = a["B1 B + asing 5h positif & konsisten"], a["B2 B1 + institusi asing pasti net beli"], a["B3 B1 + lonjakan volume hari t"]
    return [
        ("A1 vs A tanpa asing net beli", A1, lambda x: trig_a(x, p) and not flow_foreign_today(x)),
        ("A2 vs A1 tanpa ritel net jual", A2, lambda x: A1(x) and not flow_retail_sell(x)),
        ("B1 vs B tanpa aliran 5h", B1, lambda x: trig_b(x, p) and not flow_foreign_5d(x)),
        ("B2 vs B1 tanpa institusi net beli", B2, lambda x: B1(x) and not flow_inst_buy(x)),
        ("B3 vs B1 tanpa lonjakan volume", B3, lambda x: B1(x) and not (x.vol_surge is not None and x.vol_surge >= p.b_vol)),
    ]


# ---------------------------------------------------------------------------------------------------------------
# Biaya dan statistik (fungsi murni, diuji di tests/test_uji_hipotesis_transaksi.py)
# ---------------------------------------------------------------------------------------------------------------

def cost_user(close: float) -> float:
    return USER_FEE + USER_TICKS * research.tick_size(close) / close


def cost_model(x: Row) -> float:
    return research.round_trip_cost(x.close, x.value, x.atr14)


def profit_factor(nets: list[float]) -> float | None:
    gain = sum(v for v in nets if v > 0)
    loss = -sum(v for v in nets if v < 0)
    if loss == 0:
        return None if gain == 0 else math.inf
    return gain / loss


def allowed_limit(n_days: int, horizon: int) -> int:
    """Indeks hari terakhir yang boleh bersinyal: embargo `research.embargo_for(H)` sesi dibuang di ujung sampel."""
    return n_days - 1 - research.embargo_for(horizon)


class Sig(NamedTuple):
    di: int
    r: float
    cu: float
    cm: float
    bench: float
    ihsg: float | None

    @property
    def net_u(self) -> float:
        return self.r - self.cu

    @property
    def net_m(self) -> float:
        return self.r - self.cm

    @property
    def ex_net(self) -> float:
        return self.net_u - self.bench


def collect_sigs(rows: list[Row], pred, horizon: int, day_index: dict, n_days: int, bench: dict, ihsg: dict) -> list[Sig]:
    out = []
    limit = allowed_limit(n_days, horizon)
    for x in rows:
        di = day_index.get(x.d)
        r = x.r.get(horizon)
        b = bench.get((x.d, horizon))
        if di is None or di > limit or r is None or b is None or not pred(x):
            continue
        out.append(Sig(di, r, cost_user(x.close), cost_model(x), b, ihsg.get((x.d, horizon))))
    return out


def summarize(sigs: list[Sig], horizon: int, n_days: int, reps: int) -> dict:
    block = research.block_for(horizon)
    counts = [0.0] * n_days
    sums = [0.0] * n_days
    for s in sigs:
        counts[s.di] += 1
        sums[s.di] += s.ex_net
    n = len(sigs)
    out = {"n": n, "days": sum(1 for c in counts if c > 0), "eff": research.effective_blocks(counts, block)}
    if n == 0:
        return out | {"win": None, "gross": None, "med": None, "net_u": None, "net_m": None, "pf": None, "bench": None, "ihsg": None,
                      "ex_g": None, "ex_n": None, "lo": None, "hi": None, "p": None}
    nets = [s.net_u for s in sigs]
    ih = [s.ihsg for s in sigs if s.ihsg is not None]
    iv = research.interval(sums, counts, block=block, reps=reps)
    return out | {
        "win": sum(1 for v in nets if v > 0) / n,
        "gross": sum(s.r for s in sigs) / n, "med": median(s.r for s in sigs),
        "net_u": sum(nets) / n, "net_m": sum(s.net_m for s in sigs) / n, "pf": profit_factor(nets),
        "bench": sum(s.bench for s in sigs) / n, "ihsg": (sum(ih) / len(ih)) if ih else None,
        "ex_g": sum(s.r - s.bench for s in sigs) / n,
        "ex_n": iv["point"], "lo": iv["lo"], "hi": iv["hi"], "p": iv["p"],
    }


def paired_diff(sf: list[Sig], sn: list[Sig], horizon: int, n_days: int, reps: int) -> dict:
    """Selisih rata-rata harian excess net (dengan aliran - tanpa aliran), hanya pada hari yang punya keduanya; bootstrap blok hari."""
    def per_day(sigs):
        acc = defaultdict(list)
        for s in sigs:
            acc[s.di].append(s.ex_net)
        return {d: sum(v) / len(v) for d, v in acc.items()}

    f, nf = per_day(sf), per_day(sn)
    both = sorted(set(f) & set(nf))
    if not both:
        return {"days": 0, "diff": None, "lo": None, "hi": None, "p": None}
    sums, counts = [0.0] * n_days, [0.0] * n_days
    for d in both:
        sums[d], counts[d] = f[d] - nf[d], 1.0
    iv = research.interval(sums, counts, block=research.block_for(horizon), reps=reps)
    return {"days": len(both), "diff": iv["point"], "lo": iv["lo"], "hi": iv["hi"], "p": iv["p"]}


def verdict(row: dict, q: float | None) -> str:
    if row["n"] == 0 or row["eff"] < research.MIN_EFF_BLOCKS:
        return "DATA KURANG"
    if row["lo"] is not None and row["lo"] > 0 and row["net_u"] >= research.HURDLE_NET and q is not None and q < research.Q_MAX:
        return "lolos (eksplorasi)"
    return "tidak lolos"


# ---------------------------------------------------------------------------------------------------------------
# Database (hanya SELECT)
# ---------------------------------------------------------------------------------------------------------------

def dsn_from(args: argparse.Namespace) -> str:
    if args.dsn:
        return args.dsn
    if os.environ.get("VG_DATABASE_URL"):
        return os.environ["VG_DATABASE_URL"]
    from vg.config import CONFIG   # membaca .env milik app; nilainya tidak dicetak
    return CONFIG.database_url


def connect_readonly(dsn: str):
    import psycopg
    conn = psycopg.connect(dsn)
    conn.read_only = True            # transaksi READ ONLY: server menolak INSERT/UPDATE/DDL
    with conn.cursor() as cur:
        cur.execute(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}")
    return conn


CAND_SQL = """
WITH pb AS (
  SELECT p.session_date, p.ticker, p.close, p.prev, p.value,
         max(p.close) OVER w AS cmax, min(p.close) OVER w AS cmin, count(*) OVER w AS wn
  FROM price_bars p
  WHERE p.session_date >= %(since)s::date - 15 AND p.session_date < %(cut)s
  WINDOW w AS (PARTITION BY p.ticker ORDER BY p.session_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW)
)
SELECT pb.session_date, pb.ticker, pb.close, pb.value,
       pb.close / NULLIF(pb.prev, 0) - 1,
       (pb.cmax - pb.cmin) / NULLIF(pb.cmin, 0),
       sc.vol_surge, sc.price_chg_5d, sc.atr14, sc.nff_d0, sc.nff_w1, sc.foreign_consistency_10d, sc.retail_net_hi, sc.finst_net_lo,
       r.r1, r.r3, r.r5, r.r10, r.r20
FROM pb
JOIN signal_components sc ON sc.session_date = pb.session_date AND sc.ticker = pb.ticker
JOIN ret2_daily r ON r.session_date = pb.session_date AND r.ticker = pb.ticker
WHERE pb.session_date >= %(since)s AND pb.value >= %(liq)s AND pb.wn = 5 AND pb.close > 0
  AND (   (sc.vol_surge >= %(vs)s AND pb.close / NULLIF(pb.prev, 0) - 1 > %(up)s)
       OR ((pb.cmax - pb.cmin) / NULLIF(pb.cmin, 0) < %(rng)s AND abs(sc.price_chg_5d) < %(rng)s))
"""
BENCH_SQL = """
SELECT session_date, avg(r1), avg(r3), avg(r5), avg(r10), avg(r20)
FROM ret2_daily WHERE session_date >= %(since)s AND session_date < %(cut)s AND value >= %(liq)s GROUP BY 1
"""
CAL_SQL = "SELECT DISTINCT session_date FROM price_bars WHERE session_date >= %(since)s AND session_date < %(cut)s ORDER BY 1"
IHSG_SQL = "SELECT session_date, close FROM index_bars WHERE index_code = 'COMPOSITE' AND session_date >= %(since)s AND session_date < %(cut)s"
COVER_SQL = """
SELECT count(*) FILTER (WHERE retail_net_hi IS NOT NULL), min(session_date) FILTER (WHERE retail_net_hi IS NOT NULL),
       count(*) FILTER (WHERE finst_net_lo IS NOT NULL), min(session_date) FILTER (WHERE finst_net_lo IS NOT NULL)
FROM signal_components WHERE session_date >= %(since)s AND session_date < %(cut)s
"""


def _f(v):
    return None if v is None else float(v)


def load(conn, args: argparse.Namespace):
    prm = {"since": args.since, "cut": args.until, "liq": research.LIQUID_VALUE_IDR, "vs": args.vol_surge, "up": args.up, "rng": args.rng}
    with conn.cursor() as cur:
        cur.execute(CAL_SQL, prm)
        cal = [r[0] for r in cur.fetchall()]
        cur.execute(BENCH_SQL, prm)
        bench = {}
        for d, *vals in cur.fetchall():
            for h, v in zip(HORIZONS, vals):
                if v is not None:
                    bench[(d, h)] = float(v)
        cur.execute(IHSG_SQL, prm)
        close = {d: float(c) for d, c in cur.fetchall() if c is not None}
        cur.execute(COVER_SQL, prm)
        cover = cur.fetchone()
        cur.execute(CAND_SQL, prm)
        rows = []
        for t in cur.fetchall():
            rows.append(Row(t[0], t[1], float(t[2]), float(t[3]), _f(t[4]), _f(t[5]), _f(t[6]), _f(t[7]), _f(t[8]), _f(t[9]), _f(t[10]),
                            None if t[11] is None else int(t[11]), _f(t[12]), _f(t[13]),
                            {h: _f(t[14 + i]) for i, h in enumerate(HORIZONS)}))
    conn.rollback()                  # tidak ada yang ditulis; menutup transaksi baca
    day_index = {d: i for i, d in enumerate(cal)}
    ihsg = {}
    for i, d in enumerate(cal):
        for h in HORIZONS:
            if i + h < len(cal) and d in close and cal[i + h] in close and close[d] > 0:
                ihsg[(d, h)] = close[cal[i + h]] / close[d] - 1
    return rows, cal, day_index, bench, ihsg, cover


# ---------------------------------------------------------------------------------------------------------------
# Cetak
# ---------------------------------------------------------------------------------------------------------------

def pct(v, w=7, nd=2):
    return f"{'-':>{w}}" if v is None else f"{v * 100:>{w}.{nd}f}"


def fmt_pf(v):
    return "     -" if v is None else ("   inf" if v == math.inf else f"{v:6.2f}")


HEAD = ("{:>4} {:>8} {:>5} {:>5} {:>6} {:>7} {:>7} {:>7} {:>7} {:>6} {:>7} {:>7} {:>7}  {:<17} {}").format(
    "H", "Kejadian", "Hari", "BlkEf", "Win%", "Gross%", "Median%", "Net%", "NetMdl%", "PF", "Acak%", "IHSG%", "ExNet%", "CI95 ExNet%", "Putusan")


def line(h, row, q):
    ci = "-" if row["lo"] is None else f"[{row['lo'] * 100:6.2f},{row['hi'] * 100:6.2f}]"
    return (f"{'H+' + str(h):>4} {row['n']:>8} {row['days']:>5} {row['eff']:>5.1f} {pct(row['win'], 6, 1)} {pct(row['gross'])} {pct(row['med'])} "
            f"{pct(row['net_u'])} {pct(row['net_m'])} {fmt_pf(row['pf'])} {pct(row['bench'])} {pct(row['ihsg'])} {pct(row['ex_n'])}  "
            f"{ci:<17} {verdict(row, q)}")


def run(rows, cal, day_index, bench, ihsg, cover, args) -> str:
    n_days = len(cal)
    A = arms(args)
    res = {}
    for name, pred in A.items():
        for h in HORIZONS:
            res[(name, h)] = summarize(collect_sigs(rows, pred, h, day_index, n_days, bench, ihsg), h, n_days, args.reps)
    keys = list(res)
    qv = research.bh_qvalues([res[k]["p"] for k in keys])
    q = dict(zip(keys, qv))
    out = [f"UJI HIPOTESIS TRANSAKSI (eksplorasi, Not tested) | sesi {cal[0]} .. {cal[-1]} ({n_days} hari) | hanya sebelum {args.until}",
           f"Pemicu A: nilai >= Rp{research.LIQUID_VALUE_IDR / 1e9:g} M, vol_surge >= {args.vol_surge}, penutupan/prev > {args.up * 100:g}%.  "
           f"Pemicu B: rentang penutupan 5 sesi < {args.rng * 100:g}% dan |chg 5h| < {args.rng * 100:g}%.  B3: vol_surge hari t >= {args.b_vol}.",
           f"Biaya 'Net%': {USER_FEE * 100:g}% + {USER_TICKS} tick. 'NetMdl%': model proyek (komisi {research.FEE * 100:g}% + 1 tick + dampak, Rp{research.QTY_IDR / 1e6:g} jt). "
           f"'Acak%': rata-rata semua saham likuid hari yang sama. 'ExNet%' = Net% - Acak%. CI: bootstrap blok hari, embargo {research.embargo_for(5)}-{research.embargo_for(20)} sesi.",
           f"Cakupan aliran pasti: retail_net_hi terisi {cover[0]} baris sejak {cover[1]}; finst_net_lo {cover[2]} baris sejak {cover[3]} "
           f"(A2, B2 hanya berlaku pada periode itu).",
           f"Jumlah baris diuji: {len(keys)} (BH q dihitung atas semua; 'lolos' butuh BlkEf >= {research.MIN_EFF_BLOCKS}, CI bawah > 0, Net% >= {research.HURDLE_NET * 100:g}%, q < {research.Q_MAX})."]
    for name in A:
        out += ["", f"== {name} ==", HEAD]
        out += [line(h, res[(name, h)], q[(name, h)]) for h in HORIZONS]
    out += ["", "== TAMBAHAN NILAI ALIRAN (berpasangan: rata-rata harian ExNet dengan aliran dikurangi tanpa aliran, pemicu sama) =="]
    out.append("{:<38} {:>4} {:>8} {:>8} {:>7} {:>8}  {:<17}".format("Perbandingan", "H", "n flow", "n tanpa", "Hari", "Selisih%", "CI95 selisih%"))
    for label, pf, pn in pairs(args):
        for h in HORIZONS:
            sf = collect_sigs(rows, pf, h, day_index, n_days, bench, ihsg)
            sn = collect_sigs(rows, pn, h, day_index, n_days, bench, ihsg)
            pr = paired_diff(sf, sn, h, n_days, args.reps)
            ci = "-" if pr["lo"] is None else f"[{pr['lo'] * 100:6.2f},{pr['hi'] * 100:6.2f}]"
            out.append("{:<38} {:>4} {:>8} {:>8} {:>7} {}  {:<17}".format(label, f"H+{h}", len(sf), len(sn), pr["days"], pct(pr["diff"], 8), ci))
    out += ["", "Catatan: satu rezim pasar, bias penyintas, hari bersinyal bergerombol (BlkEf jauh di bawah Kejadian). Selisih berpasangan > 0 dengan CI",
            "di atas 0 baru berarti aliran menambah nilai pada pemicu itu; tidak berarti rata-rata trade menutup biaya (lihat Net% dan Putusan)."]
    return "\n".join(out)


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dsn", help="URL PostgreSQL (bawaan: VG_DATABASE_URL atau konfigurasi app)")
    ap.add_argument("--since", type=date.fromisoformat, default=date(2020, 1, 2))
    ap.add_argument("--until", type=date.fromisoformat, default=CUTOFF, help=f"batas eksklusif; tidak boleh melewati {CUTOFF}")
    ap.add_argument("--vol-surge", type=float, default=2.5, help="Skenario A: vol_surge minimum (volume / rata-rata 20 hari)")
    ap.add_argument("--up", type=float, default=0.02, help="Skenario A: kenaikan hari t minimum terhadap penutupan acuan (0.02 = 2%%)")
    ap.add_argument("--rng", type=float, default=0.03, help="Skenario B: rentang penutupan 5 sesi maksimum (0.03 = 3%%)")
    ap.add_argument("--b-vol", type=float, default=2.0, help="B3: vol_surge hari t minimum")
    ap.add_argument("--reps", type=int, default=research.REPS)
    a = ap.parse_args(argv)
    if a.until > CUTOFF:
        ap.error(f"--until {a.until} melewati {CUTOFF}: mode observasi melarang memakai sesi sejak tanggal itu")
    return a


def main(argv=None) -> int:
    args = parse_args(argv)
    global CONSISTENCY_ACC
    try:
        from vg.engine import CONSISTENCY_ACC as _c
        CONSISTENCY_ACC = _c
    except ImportError:
        pass
    conn = connect_readonly(dsn_from(args))
    try:
        rows, cal, day_index, bench, ihsg, cover = load(conn, args)
    finally:
        conn.close()
    print(f"[{len(rows)} saham-hari kandidat dimuat]", file=sys.stderr)
    print(run(rows, cal, day_index, bench, ihsg, cover, args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
