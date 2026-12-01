"""Run the frozen test of PRAREGISTRASI-UJI-IHSG-DRAF.md (commit 3614d1b).

    python research/ihsg_flow/run.py --csv ihsg_daily.csv --stage dev      # development only; the 2026 holdout is NOT read
    python research/ihsg_flow/run.py --csv ihsg_daily.csv --stage all      # development + the holdout (open it ONCE, after the dev report is saved)
    python research/ihsg_flow/run.py --db --stage forward --save           # on the VPS (scripts/ihsg_h1_report.sh): reads the database, stores the snapshot
    python research/ihsg_flow/run.py --csv ihsg_daily.csv --stage forward  # forward test of H1 only (PRAREGISTRASI-UJI-IHSG-H1-KEDEPAN-DRAF.md, ad9ce1e):
                                                                           # signal days on or after 2026-12-01; the 2020-2026 results are not recomputed

Read-only: it reads the CSV from export_daily.sql and prints a report. It writes nothing.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib


def pct(x, w=7, d=2):
    return " " * (w - 1) + "-" if x is None else f"{x * 100:{w}.{d}f}"


def line(name, h, r):
    ci = "      -" if r.get("lo") is None else f"[{pct(r['lo'], 6)},{pct(r['hi'], 6)}]"
    p = "   -  " if r.get("p") is None else f"{r['p']:6.4f}"
    return (f"{name:24} H+{h:<2} dir{'+' if r['direction'] > 0 else '-'} sig {r['n_signal']:5d}/{r['n_days']:<5d} blok {r['eff_blocks']:6.1f} "
            f"D {pct(r['D'])} {ci} p {p}{'  DATA TIPIS' if r['thin'] else ''}")


def block_for(h: int) -> int:
    return max(5, h)


def run_forward(days, F) -> str:
    """The forward test of H1: one hypothesis, h = 5, direction +, signal days on or after lib.FORWARD_SINCE. Pure over the loaded days."""
    pl = lib.forward_payload(days, F)
    name, h = pl["hypothesis"], pl["horizon"]
    pred, sign, _h, _secs = lib.HYPOTHESES[name]
    out = [f"UJI KE DEPAN {name}  (aturan {pl['rules']['file']}, commit {pl['rules']['commit']})",
           f"Data {pl['data_first']} .. {pl['data_last']}; hari sinyal sejak {pl['since']}; h={h}, blok {pl['block']}, reps={pl['reps']}, seed={pl['seed']}", ""]
    if pl["res"] is None:
        out.append(f"Belum ada hari dengan return lengkap sejak {pl['since']} (butuh data sampai t+{h + 1}). Tidak ada yang dilaporkan.")
        return "\n".join(out)
    res, placebo = pl["res"], pl["placebo_p"]
    out.append(line(name, h, res) + (f"  placebo p {placebo:.4f}" if placebo is not None else ""))
    out.append(f"Hari sampel {pl['n_days']}, hari sinyal {pl['n_signal']}, blok efektif {pl['eff_blocks']} dari {pl['needed_blocks']} yang dibutuhkan "
               f"(sekitar {max(0, int(pl['needed_blocks'] * pl['block'] - pl['n_signal']))} hari sinyal lagi).")
    out.append(f"Status: {pl['status'].upper()}" + (f" -> {pl['decision'].upper()}" if pl["decision"] else "") + ". "
               + ("Laporan antara, bukan keputusan; tidak ada aturan berhenti." if pl["decision"] is None else "Ambang blok tercapai; aturan beku berlaku."))
    if pl["decision"] == "didukung":
        idx, sig, r = lib.sample(days, F, pred, h, "fwd")
        out.append("-- ekonomi (proksi yang dapat dibeli; hanya untuk hipotesis yang didukung) --")
        for c in lib.COSTS:
            e = lib.econ(idx, sig, r, h, sign, c)
            if e.get("n_trades"):
                out.append(f"biaya {c * 100:.2f}% n {e['n_trades']:4d} rata-rata {pct(e['mean'])} median {pct(e['median'])} win {e['win'] * 100:5.1f}% "
                           f"PF {e['pf'] if e['pf'] is None else round(e['pf'], 2)} [{pct(e['lo'])},{pct(e['hi'])}] lolos-ekonomi {e['pass_econ']}")
        st = lib.strategy_stats(days, idx, sig, h, sign, lib.COSTS[0])
        out.append(f"strategi (biaya 0,30%): exposure {st['exposure'] * 100:.0f}%  vol {st['vol_ann'] * 100:.1f}%  maxDD {st['max_dd'] * 100:.1f}%  total {st['total'] * 100:+.1f}%")
    return "\n".join(out)


def run(csv_path: str | None, stage: str, days=None) -> str:
    days = days if days is not None else lib.load_csv(csv_path)
    F = lib.features(days)
    if stage == "forward":
        return run_forward(days, F)
    out = [f"IHSG {days[0].date} .. {days[-1].date}  ({len(days)} hari)  stage={stage}  reps={lib.REPS} seed={lib.SEED}",
           "Aturan: PRAREGISTRASI-UJI-IHSG-DRAF.md (commit 3614d1b). D = rata-rata R(sinyal) - rata-rata R(bukan sinyal), % ; R_h entri t+1.", ""]
    parts = ["dev"] + (["hold"] if stage == "all" else [])
    primary: dict[str, dict] = {}
    for part in parts:
        out.append("=" * 30 + (" PENGEMBANGAN 2020-2025 " if part == "dev" else " HOLDOUT 2026 ") + "=" * 30)
        out.append("-- primer (horizon utama) --")
        for name, (pred, sign, h, secs) in lib.HYPOTHESES.items():
            idx, sig, r = lib.sample(days, F, pred, h, part)
            res = lib.d_test(sig, r, block_for(h), sign)
            res["placebo_p"] = lib.placebo_p(sig, r, block_for(h), sign) if part == "dev" else None
            primary.setdefault(name, {})[part] = res
            out.append(line(name, h, res) + (f"  placebo p {res['placebo_p']:.4f}" if res["placebo_p"] is not None else ""))
        if part == "dev":
            hp = lib.holm([primary[n]["dev"]["p"] for n in lib.HYPOTHESES])
            for n, v in zip(lib.HYPOTHESES, hp):
                primary[n]["dev"]["p_holm"] = v
            out.append("   p Holm (5 uji): " + ", ".join(f"{n.split()[0]} {v:.4f}" if v is not None else f"{n.split()[0]} -" for n, v in zip(lib.HYPOTHESES, hp)))
        out.append("-- sekunder (tanpa kriteria lulus) --")
        for name, (pred, sign, h0, secs) in lib.HYPOTHESES.items():
            for h in secs:
                idx, sig, r = lib.sample(days, F, pred, h, part)
                out.append(line(name, h, lib.d_test(sig, r, block_for(h), sign)))
        out.append("-- eksploratif (tanpa kriteria lulus) --")
        for name, (pred, sign, h, _s) in lib.EXPLORATORY.items():
            idx, sig, r = lib.sample(days, F, pred, h, part)
            out.append(line(name, h, lib.d_test(sig, r, block_for(h), sign)))
        out.append("")

    out.append("=" * 30 + " KRITERIA (beku) " + "=" * 30)
    supported = []
    for name in lib.HYPOTHESES:
        dev = primary[name]["dev"]
        c1 = (not dev["thin"]) and lib.excludes_zero_in_direction(dev) and dev.get("p_holm") is not None and dev["p_holm"] < 0.05
        c3 = dev["placebo_p"] is not None and dev["placebo_p"] < 0.05
        if stage == "all":
            hd = primary[name]["hold"]
            c2 = hd["D"] is not None and (hd["D"] * dev["direction"] > 0) and hd["p"] is not None and hd["p"] < 0.10
            ok = c1 and c2 and c3
            out.append(f"{name:24} (1) dev {c1!s:5} (2) holdout {c2!s:5} (3) plasebo {c3!s:5} => {'DIDUKUNG STATISTIK' if ok else 'tidak didukung'}")
            if ok:
                supported.append(name)
        else:
            out.append(f"{name:24} (1) dev {c1!s:5} (3) plasebo {c3!s:5}   (2) holdout belum dibuka")
    if stage == "all":
        out.append("")
        out.append("=" * 30 + " EKONOMI (hanya yang didukung statistik) " + "=" * 30)
        if not supported:
            out.append("Tidak ada hipotesis yang didukung statistik, jadi tidak ada uji ekonomi yang dinilai.")
        for name in supported:
            pred, sign, h, _s = lib.HYPOTHESES[name]
            for part in ("dev", "hold"):
                idx, sig, r = lib.sample(days, F, pred, h, part)
                for c in lib.COSTS:
                    e = lib.econ(idx, sig, r, h, sign, c)
                    if e.get("n_trades"):
                        out.append(f"{name:24} {part:4} biaya {c * 100:.2f}% n {e['n_trades']:4d} rata-rata {pct(e['mean'])} median {pct(e['median'])} "
                                   f"win {e['win'] * 100:5.1f}% PF {e['pf'] if e['pf'] is None else round(e['pf'], 2)} "
                                   f"[{pct(e['lo'])},{pct(e['hi'])}] lolos-ekonomi {e['pass_econ']}")
                st = lib.strategy_stats(days, idx, sig, h, sign, lib.COSTS[0])
                out.append(f"{name:24} {part:4} strategi (biaya 0,30%): exposure {st['exposure'] * 100:.0f}%  vol {st['vol_ann'] * 100:.1f}%  maxDD {st['max_dd'] * 100:.1f}%  total {st['total'] * 100:+.1f}%")
    return "\n".join(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv", help="the daily CSV from export_daily.sql")
    src.add_argument("--db", action="store_true", help="read the same rows from the app database (needs the app's .env; SELECT only)")
    ap.add_argument("--stage", choices=["dev", "all", "forward"], default="dev")
    ap.add_argument("--save", action="store_true", help="forward stage only: store the report in analysis_snapshot (ihsg_h1_forward_v1); a stored DECISION is never overwritten")
    a = ap.parse_args()
    if a.save and not (a.stage == "forward" and a.db):
        ap.error("--save needs --stage forward and --db")
    loaded = lib.load_db() if a.db else None
    print(run(a.csv, a.stage, days=loaded))
    if a.save:
        d = loaded
        print("snapshot:", lib.save_snapshot(lib.forward_payload(d, lib.features(d))), lib.SNAPSHOT_NAME)
