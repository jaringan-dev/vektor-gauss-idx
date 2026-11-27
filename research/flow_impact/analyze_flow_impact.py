"""Pengaruh arus Foreign / Retail / Non-retail terhadap harga saham IDX (riset offline, read-only).

Input : data/flow_panel.csv, data/ihsg.csv, data/rights.csv  (dibuat export_panel.py: SELECT saja dari VPS, session_date < 2026-11-09)
Output: REPORT_FLOW_IMPACT.md  (+ ringkasan di terminal)

Tidak menyentuh ruleset, UI, atau tabel produksi. Semua hasil berstatus **Not tested** dalam arti AGENTS.md §5:
ini eksplorasi in-sample; klaim prediktif butuh pra-registrasi + uji ke depan lewat research.py / edge_inference.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from statsmodels.stats.multitest import multipletests

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
OUT = HERE / "REPORT_FLOW_IMPACT.md"

START = "2023-01-02"          # broker_flows_full mulai di sini
COST = 0.0040                 # 0,15% beli + 0,25% jual (round trip)
LIQ_CUT = 5e9                 # adv_20 >= Rp 5 miliar = likuid
FEATS = ["ffi", "ifi", "rfi", "srd", "fia", "ae", "caf_5d", "ffi_vol"]   # ffi_vol = asing resmi price_bars (lembar), pembanding
TARGETS = ["ret_1d", "fwd_ret_1d", "fwd_ret_3d", "fwd_ret_5d", "fwd_ret_10d"]
HORIZ = {"fwd_ret_1d": 1, "fwd_ret_3d": 3, "fwd_ret_5d": 5, "fwd_ret_10d": 10, "ret_1d": 1}
MIN_XS = 30                   # minimum saham per hari untuk IC


# --------------------------------------------------------------------------- data
def load() -> tuple[pd.DataFrame, dict]:
    df = pd.read_csv(DATA / "flow_panel.csv", parse_dates=["session_date"])
    ih = pd.read_csv(DATA / "ihsg.csv", parse_dates=["session_date"]).set_index("session_date")["close"]
    rights = pd.read_csv(DATA / "rights.csv", parse_dates=["ex_date"])
    df = df.rename(columns={"session_date": "date"}).sort_values(["ticker", "date"]).reset_index(drop=True)
    qa: dict = {"rows_raw": len(df)}

    df = df[df["date"] >= START].copy()
    qa["rows_from_start"] = len(df)
    # cakupan broker: total beli broker harus ~ value harga (zero-sum)
    ratio = df["bf_buy"] / df["value"]
    qa["no_broker_rows"] = int(df["bf_buy"].isna().sum())
    qa["broker_value_within_2pct"] = float(((ratio - 1).abs() <= 0.02).mean())
    valid = (df["value"] > 0) & df["bf_buy"].notna() & ((ratio - 1).abs() <= 0.05)
    qa["rows_used"] = int(valid.sum())
    qa["tickers_with_flow"] = int(df.loc[valid, "ticker"].nunique())
    qa["valid_share_value_ge_5bn"] = float(valid[df["value"] >= 5e9].mean())
    qa["n_value_ge_5bn_valid"] = int((valid & (df["value"] >= 5e9)).sum())
    for c in ["f_buy", "f_sell", "r_buy", "r_sell"]:
        df[c] = df[c].fillna(0.0)                  # ada data broker, tak ada broker kelompok itu hari itu = 0
    # baris tanpa data broker TETAP ada (harga & adv memerlukannya), arus = NaN agar jendela rolling tidak melompati hari
    den = df["value"].where(valid)
    df["ffi"] = (df["f_buy"] - df["f_sell"]) / den
    df["rfi"] = (df["r_buy"] - df["r_sell"]) / den
    df["ifi"] = -(df["ffi"] + df["rfi"])          # sisa: domestik non-retail (+ salah klasifikasi)
    # pembanding asing berbasis lembar dari price_bars
    df["ffi_vol"] = ((df["foreign_buy_vol"] - df["foreign_sell_vol"]) / df["volume"].replace(0, np.nan)).where(valid)
    qa["corr_ffi_value_vs_vol"] = float(df[["ffi", "ffi_vol"]].corr(method="spearman").iloc[0, 1])
    qa["row_gap_share"] = float((df.groupby("ticker")["date"].transform(lambda x: x.diff().dt.days) > 5).mean())
    qa["max_abs_identity_err"] = float((df["ffi"] + df["ifi"] + df["rfi"]).abs().max())

    # --- harga (disesuaikan split/bonus), kalender sesi
    df["c"] = (df["close"] * df["split_factor"].astype(float)).where(df["close"] > 0)
    dates = np.sort(df["date"].unique())
    drank = pd.Series(np.arange(len(dates)), index=pd.DatetimeIndex(dates))
    df["dr"] = df["date"].map(drank).astype(int)
    ih = ih[ih.index.isin(dates)]
    df["ihsg"] = df["date"].map(ih)

    # --- rights issue: tidak disesuaikan price_adj -> tandai hari ex-date; return yang melewatinya dibuang
    df["bad"] = 0
    rk = set(zip(rights["ticker"], rights["ex_date"]))
    df["bad"] = [1 if (t, d) in rk else 0 for t, d in zip(df["ticker"], df["date"])]
    qa["rights_days_flagged"] = int(df["bad"].sum())
    df["cbad"] = df.groupby("ticker")["bad"].cumsum()

    g = df.groupby("ticker", sort=False)
    ok1 = (df["dr"] - g["dr"].shift(1)) == 1
    df["ret_1d"] = np.log(df["c"] / g["c"].shift(1)).where(ok1 & (df["bad"] == 0))
    ih_ret_cache = {}
    for k in (1, 3, 5, 10):
        okk = (g["dr"].shift(-k) - df["dr"]) == k
        no_bad = (g["cbad"].shift(-k) - df["cbad"]) == 0
        r = np.log(g["c"].shift(-k) / df["c"]).where(okk & no_bad)
        df[f"fwd_ret_{k}d"] = r
        # IHSG forward return pada tanggal yang sama
        ihs = pd.Series(ih.values, index=pd.Index([drank[d] for d in ih.index]))
        fut = (df["dr"] + k).map(ihs)
        cur = df["dr"].map(ihs)
        ih_ret_cache[k] = np.log(fut / cur)
        if k in (3, 5):
            df[f"fwd_car_{k}d"] = r - ih_ret_cache[k]

    # --- fitur rolling, semua di-shift(1) agar statistik rolling tidak memuat hari t
    def zroll(col: str) -> pd.Series:
        s = df.groupby("ticker", sort=False)[col]
        mu = s.transform(lambda x: x.shift(1).rolling(20, min_periods=10).mean())
        sd = s.transform(lambda x: x.shift(1).rolling(20, min_periods=10).std())
        return (df[col] - mu) / sd.replace(0, np.nan)

    for f in ("ffi", "rfi", "ifi"):
        df[f"z_{f}"] = zroll(f)
    df["srd"] = df["z_ffi"] + df["z_ifi"] - df["z_rfi"]
    prod = df["ffi"] * df["ifi"]
    df["fia"] = np.sign(prod) * np.sqrt(prod.abs())
    df["s"] = df["ffi"] + df["ifi"]                # identik dengan -rfi (lihat laporan)
    df["ae"] = df["ret_1d"] / (df["s"].abs() + 1e-9)
    gs = df.groupby("ticker", sort=False)["s"]
    df["caf_3d"] = gs.transform(lambda x: x.rolling(3, min_periods=3).sum())
    df["caf_5d"] = gs.transform(lambda x: x.rolling(5, min_periods=5).sum())
    df["_xy"] = df["ret_1d"] * df["s"]
    df["_ss"] = df["s"] ** 2
    gg = df.groupby("ticker", sort=False)
    m = lambda c: gg[c].transform(lambda x: x.rolling(20, min_periods=10).mean())
    cov = m("_xy") - m("ret_1d") * m("s")
    var = m("_ss") - m("s") ** 2
    df["kyle_lambda_20d"] = cov / var.where(var > 1e-12)
    df["adv_20"] = df.groupby("ticker", sort=False)["value"].transform(lambda x: x.shift(1).rolling(20, min_periods=10).mean())
    df["log_adv"] = np.log(df["adv_20"])
    df = df.drop(columns=["_xy", "_ss", "cbad", "bad"])
    return df, qa


def winsor(s: pd.Series, p: float = 0.01) -> pd.Series:
    lo, hi = s.quantile([p, 1 - p])
    return s.clip(lo, hi)


# --------------------------------------------------------------------------- statistik
def nw_mean(x: pd.Series, lag: int) -> tuple[float, float, float]:
    """rata-rata, t (Newey-West), p"""
    x = x.dropna()
    if len(x) < 30:
        return np.nan, np.nan, np.nan
    r = sm.OLS(x.values, np.ones(len(x))).fit(cov_type="HAC", cov_kwds={"maxlags": max(lag, 1)})
    return float(r.params[0]), float(r.tvalues[0]), float(r.pvalues[0])


def daily_ic(d: pd.DataFrame, f: str, t: str) -> pd.Series:
    """IC Spearman lintas-saham per hari, vektor (rank per hari lalu korelasi)."""
    x = d[["date", f, t]].dropna()
    x = x[np.isfinite(x[f]) & np.isfinite(x[t])]
    n = x.groupby("date")[f].transform("size")
    x = x[n >= MIN_XS]
    if x.empty:
        return pd.Series(dtype=float)
    gx = x.groupby("date")
    rx = gx[f].rank()
    ry = gx[t].rank()
    rx = rx - rx.groupby(x["date"]).transform("mean")
    ry = ry - ry.groupby(x["date"]).transform("mean")
    num = (rx * ry).groupby(x["date"]).sum()
    den = np.sqrt((rx**2).groupby(x["date"]).sum() * (ry**2).groupby(x["date"]).sum())
    return (num / den.replace(0, np.nan)).dropna()


def ic_table(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for f in FEATS:
        for t in TARGETS:
            ic = daily_ic(d, f, t)
            mean, tstat, p = nw_mean(ic, HORIZ[t])
            sub = d[[f, t]].replace([np.inf, -np.inf], np.nan).dropna()
            rho = stats.spearmanr(sub[f], sub[t])[0] if len(sub) > 100 else np.nan
            rows.append(dict(feature=f, target=t, mean_ic=mean, t_nw=tstat, p=p, pooled_rho=rho, n_days=len(ic), n_obs=len(sub)))
    r = pd.DataFrame(rows)
    fw = r["target"] != "ret_1d"
    r["p_holm"] = np.nan
    ok = fw & r["p"].notna()
    r.loc[ok, "p_holm"] = multipletests(r.loc[ok, "p"], method="holm")[1]
    okc = (~fw) & r["p"].notna()
    r.loc[okc, "p_holm"] = multipletests(r.loc[okc, "p"], method="holm")[1]
    return r


def quintiles(d: pd.DataFrame, f: str, t: str = "fwd_ret_5d", min_names: int = 50) -> dict | None:
    x = d[["date", f, t]].replace([np.inf, -np.inf], np.nan).dropna()
    x = x[x.groupby("date")[f].transform("size") >= min_names].copy()
    if x.empty:
        return None
    x[t] = winsor(x[t])
    x["q"] = np.ceil(x.groupby("date")[f].rank(pct=True) * 5).clip(1, 5).astype(int)
    pooled = x.groupby("q")[t].agg(mean="mean", median="median", win=lambda s: (s > 0).mean(), n="size")
    dq = x.groupby(["date", "q"])[t].mean().unstack("q")
    umean = x.groupby("date")[t].mean()
    ex = dq.sub(umean, axis=0)
    spread = dq[5] - dq[1]
    res = dict(pooled=pooled, spread=nw_mean(spread, 5), ex5=nw_mean(ex[5], 5), ex1=nw_mean(ex[1], 5), n_days=len(dq))
    return res


def fama_macbeth(d: pd.DataFrame, cols: list[str], y: str = "fwd_ret_5d") -> pd.DataFrame:
    x = d[["date", "ticker", y] + cols].replace([np.inf, -np.inf], np.nan).dropna().copy()
    x[y] = winsor(x[y])
    for c in cols:
        x[c] = winsor(x[c])
    betas = {}
    for dt, g in x.groupby("date"):
        if len(g) < 50:
            continue
        X = np.column_stack([np.ones(len(g))] + [g[c].values for c in cols])
        b = np.linalg.lstsq(X, g[y].values, rcond=None)[0]
        betas[dt] = b
    B = pd.DataFrame(betas, index=["const"] + cols).T
    out = []
    for c in B.columns:
        m, t, p = nw_mean(B[c], 5)
        out.append(dict(var=c, coef=m, t_nw=t, p=p))
    # pooled dengan efek tetap tanggal, cluster per ticker
    xd = x.copy()
    for c in [y] + cols:
        xd[c] = xd[c] - xd.groupby("date")[c].transform("mean")
    r = sm.OLS(xd[y], xd[cols]).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(xd["ticker"])[0]})
    fe = {c: (r.params[c], r.tvalues[c]) for c in cols}
    res = pd.DataFrame(out)
    res["fe_coef"] = res["var"].map(lambda v: fe.get(v, (np.nan, np.nan))[0])
    res["fe_t_cluster"] = res["var"].map(lambda v: fe.get(v, (np.nan, np.nan))[1])
    res["n_days"] = len(B)
    res["n_obs"] = len(x)
    return res


# --------------------------------------------------------------------------- laporan
def fmt(x, nd=3):
    return "–" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:.{nd}f}"


def md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    s = "| " + " | ".join(cols) + " |\n|" + "|".join("---" for _ in cols) + "|\n"
    for _, r in df.iterrows():
        s += "| " + " | ".join(str(v) for v in r.values) + " |\n"
    return s


def main() -> None:
    df, qa = load()
    df = df[df["adv_20"].notna() & df["ffi"].notna()].copy()
    cut = df["adv_20"].quantile(0.6)
    qa["adv_cut_top2q"] = float(cut)
    qa["n_adv_ge_5bn"] = int((df["adv_20"] >= LIQ_CUT).sum())
    segs = {
        "All": df,
        f"Liquid (2 kuintil teratas adv_20 >= Rp {cut/1e6:,.0f} jt)": df[df["adv_20"] >= cut],
        f"Illiquid (3 kuintil terbawah adv_20 < Rp {cut/1e6:,.0f} jt)": df[df["adv_20"] < cut],
    }
    rep = []
    P = rep.append
    P("# Flow impact: Foreign / Retail / Non-retail vs harga IDX\n")
    P("**Status: Not tested** dalam arti AGENTS.md §5. Eksplorasi in-sample, data `session_date` 2023-01-02 s/d 2026-11-06 "
      "(sebelum 2026-11-09). Tidak ada klaim prediktif; butuh pra-registrasi + uji ke depan lewat `research.py` / `edge_inference.py`.\n")
    P("## 0. Definisi dan cek kualitas data\n")
    P("- `ffi`, `rfi`: dari `broker_flows_full` (nilai rupiah). Foreign = `side_flag='F'` (daftar statis `FOREIGN_BROKERS`); retail = broker `RETAIL_BROKERS` "
      "(AG, CP, PD, XC, XL, YP) yang bukan foreign. Dibagi `price_bars.value`.")
    P("- `ifi = -(ffi+rfi)` adalah **sisa**: domestik non-retail ditambah semua salah klasifikasi broker. Tidak ada kolom non-retail eksplisit, jadi zero-sum tidak bisa diverifikasi, hanya ditegaskan oleh definisi.")
    P(f"- **Identitas aljabar**: `ffi + ifi + rfi = 0` (galat maks {qa['max_abs_identity_err']:.1e}) sehingga `ffi + ifi ≡ -rfi`. "
      "Akibatnya `caf_5d` = -(jumlah 5 hari rfi), `ae` dan `kyle_lambda` hanya fungsi dari `rfi`, dan `fia`/`srd` bukan sinyal 'smart money' independen. "
      "Regresi tidak bisa memuat ketiganya (singular): `ifi` dikeluarkan.")
    P(f"- **Cakupan broker terbatas**: dari {qa['rows_from_start']:,} saham-hari sejak {START}, hanya {qa['rows_used']:,} ({qa['rows_used']/qa['rows_from_start']:.1%}; {qa['tickers_with_flow']} saham) punya data `broker_flows_full` "
      f"(total beli broker = value; di baris itu selalu cocok). Pada saham-hari dengan value >= Rp 5 M cakupannya {qa['valid_share_value_ge_5bn']:.1%} ({qa['n_value_ge_5bn_valid']:,} baris). "
      f"Sampel analisis (arus ada, adv_20 ada) condong ke saham kecil-menengah; hasil TIDAK berlaku untuk saham besar. Segmen 'Liquid' = 2 kuintil teratas adv_20 *dalam sampel ini*, bukan saham likuid pasar. Baris dengan adv_20 >= Rp 5 M: {qa['n_adv_ge_5bn']:,}.")
    P("- Pemilihan saham-hari yang punya data broker tidak acak (hasil backfill terpisah); bias seleksi tidak bisa dinilai dari data ini.")
    P(f"- Baris arus tanpa data tetap berada di deret (NaN) agar jendela rolling 20/5 hari tidak melompati hari; proporsi baris dengan lompatan >5 hari kalender: {qa['row_gap_share']:.2%}.")
    P(f"- Spearman `ffi` (nilai broker) vs `ffi_vol` (lembar asing price_bars): {qa['corr_ffi_value_vs_vol']:.3f}.")
    P(f"- Hari ex-date rights ditandai ({qa['rights_days_flagged']}); return yang melewatinya dibuang (price_adj tidak menyesuaikan rights). Return dihitung dari close × `split_factor`. Winsor 1%/99% pada regresi dan rata-rata kuintil.")
    P("- Z-score 20 hari: `min_periods=10`, di-shift(1). `adv_20` di-shift(1). IC cross-sectional per hari (min 30 saham), t-stat Newey-West (lag = horizon). "
      "Holm dipakai atas seluruh uji forward (4 horizon × 8 fitur) per segmen. `pooled_rho` memakai p naif, jadi diabaikan; tidak dilaporkan p-nya.\n")

    all_ic = {}
    for name, d in segs.items():
        ic = ic_table(d)
        all_ic[name] = ic
        P(f"## 1. Rank IC (Spearman) — {name}  (saham-hari: {len(d):,})\n")
        t = ic.copy()
        for c in ["mean_ic", "pooled_rho"]:
            t[c] = t[c].map(lambda v: fmt(v, 4))
        t["t_nw"] = t["t_nw"].map(lambda v: fmt(v, 2))
        t["p_holm"] = t["p_holm"].map(lambda v: fmt(v, 4))
        P(md_table(t[["feature", "target", "mean_ic", "t_nw", "p_holm", "pooled_rho", "n_days"]]))

    P("## 2. Kuintil (target `fwd_ret_5d`, log, winsor 1%): Q1 terendah, Q5 tertinggi\n")
    P(f"Win rate = proporsi return > 0. 'Q5-Q1' dan 'ex' dari rata-rata harian (t Newey-West lag 5). Ties (banyak ffi=0) memakai rata-rata rank. Biaya {COST:.2%} round trip.\n")
    qsum = []
    for name, d in segs.items():
        for f in FEATS:
            q = quintiles(d, f)
            if q is None:
                continue
            qsum.append((name, f, q))
            if f in ("srd", "caf_5d"):
                P(f"### {f} — {name}\n")
                p = q["pooled"].copy()
                p["mean"] = p["mean"].map(lambda v: f"{v:.4%}")
                p["median"] = p["median"].map(lambda v: f"{v:.4%}")
                p["win"] = p["win"].map(lambda v: f"{v:.1%}")
                P(md_table(p.reset_index()))
                m, t_, _ = q["spread"]
                P(f"Q5-Q1 harian: {m:.4%} (t={t_:.2f}); setelah dua kaki biaya tidak berlaku (short IDX tidak praktis). "
                  f"Q5 ex-universe: {q['ex5'][0]:.4%} (t={q['ex5'][1]:.2f}); Q1 ex-universe: {q['ex1'][0]:.4%} (t={q['ex1'][1]:.2f}).\n")
    P("### Ringkas semua fitur (5 hari, long-only, selisih terhadap rata-rata semua saham hari itu, dikurangi biaya)\n")
    rows = []
    for name, f, q in qsum:
        e5, t5 = q["ex5"][0], q["ex5"][1]
        e1, t1 = q["ex1"][0], q["ex1"][1]
        rows.append({"segment": name.split(" ")[0], "feature": f, "Q5-Q1": f"{q['spread'][0]:.3%}", "t(Q5-Q1)": fmt(q["spread"][1], 2),
                     "Q5 ex": f"{e5:.3%}", "Q5 ex - biaya": f"{e5 - COST:.3%}", "t(Q5)": fmt(t5, 2),
                     "Q1 ex": f"{e1:.3%}", "Q1 ex - biaya": f"{e1 - COST:.3%}", "t(Q1)": fmt(t1, 2)})
    P(md_table(pd.DataFrame(rows)))
    P("Catatan: 'ex - biaya' memakai biaya 0,40% sekali per posisi 5 hari; ini hanya batas atas (belum slippage, spread, dan kapasitas).\n")

    P("## 3. Regresi `fwd_ret_5d ~ ffi + rfi + fia + ret_1d + log(adv_20)`\n")
    P("`ifi` dikeluarkan (kolinear sempurna dengan ffi+rfi; koefisien `ifi` = -koefisien `rfi` bila dimasukkan). Utama: Fama-MacBeth (t Newey-West lag 5). "
      "Pembanding: pooled dengan efek tetap tanggal, SE cluster per ticker (`fe_*`).\n")
    cols = ["ffi", "rfi", "fia", "ret_1d", "log_adv"]
    for name, d in segs.items():
        r = fama_macbeth(d, cols)
        P(f"### {name}  (hari={int(r['n_days'].iloc[0])}, obs={int(r['n_obs'].iloc[0]):,})\n")
        t = r.copy()
        for c in ["coef", "fe_coef"]:
            t[c] = t[c].map(lambda v: fmt(v, 5))
        for c in ["t_nw", "fe_t_cluster"]:
            t[c] = t[c].map(lambda v: fmt(v, 2))
        t["p"] = t["p"].map(lambda v: fmt(v, 4))
        P(md_table(t[["var", "coef", "t_nw", "p", "fe_coef", "fe_t_cluster"]]))

    P("## 4. Diagnosis\n")
    P("Aturan (ditetapkan sebelum melihat angka): kontemporer = |t_NW|≥3 pada `ret_1d` dan p_Holm<0,05; "
  "prediktif = p_Holm<0,05 pada minimal satu horizon forward. 'Bertahan biaya' = Q5 atau Q1 ex-universe dikurangi 0,40% > 0 dengan |t|≥2.\n")
    diag = []
    qmap = {(n.split(' ')[0], f): q for n, f, q in qsum}
    for name, ic in all_ic.items():
        seg = name.split(" ")[0]
        for f in FEATS:
            c = ic[(ic.feature == f) & (ic.target == "ret_1d")].iloc[0]
            fw = ic[(ic.feature == f) & (ic.target != "ret_1d")]
            contemp = abs(c.t_nw) >= 3 and c.p_holm < 0.05
            pred = (fw["p_holm"] < 0.05).any()
            signs = "".join("+" if v > 0 else "-" for v in fw["mean_ic"])
            q = qmap.get((seg, f))
            surv = "–"
            if q is not None:
                best = max([(q["ex5"][0] - COST, q["ex5"][1], "Q5"), (q["ex1"][0] - COST, q["ex1"][1], "Q1")], key=lambda z: z[0])
                surv = f"{best[2]} {best[0]:.3%} (t={best[1]:.1f})" + (" ✔" if best[0] > 0 and abs(best[1]) >= 2 else " ✘")
            label = ("kontemporer saja" if contemp and not pred else
                     "kontemporer + forward" if contemp and pred else
                     "forward saja" if pred else "tidak ada")
            diag.append({"segment": seg, "feature": f, "IC hari-t": fmt(c.mean_ic, 4), "IC t+1/3/5/10 (tanda)": signs, "klasifikasi": label, "terbaik setelah biaya": surv})
    P(md_table(pd.DataFrame(diag)))
    z = (df["fwd_ret_5d"].dropna() == 0).mean()
    z_ill = (segs[list(segs)[2]]["fwd_ret_5d"].dropna() == 0).mean()
    P(f"\nPorsi `fwd_ret_5d` tepat 0 (harga tidak berubah 5 hari): {z:.1%} di semua sampel, {z_ill:.1%} di segmen Illiquid. Median kuintil 0% karena itu. "
      "Hasil sangat dipengaruhi saham yang jarang bergerak; biaya 0,40% terlalu rendah untuk saham dengan spread lebar.")
    P("\nPeringatan interpretasi: (1) `ret_1d` kontemporer pada saham tidak likuid dipengaruhi bid-ask bounce dan tick size; "
      "(2) arah sebab-akibat tidak teridentifikasi: retail yang mengejar harga naik juga menghasilkan `rfi` positif hari itu; "
      "(3) `ifi` dan `ffi` memuat salah klasifikasi daftar broker statis; (4) 40+ uji dalam satu keluarga: hanya angka dengan p_Holm yang boleh dibaca sebagai bukti; "
      "(5) seluruh data in-sample; belum ada uji ke depan; (6) IC `ae` terhadap `ret_1d` bersifat mekanis (ae = ret_1d / pembagi positif), abaikan; (7) cakupan broker ~22% dan condong ke saham kecil.\n")
    OUT.write_text("\n".join(rep))
    print("\n".join(rep[-3:]) if False else "")
    # ringkasan terminal
    print(f"Laporan: {OUT}")
    print(pd.DataFrame(diag).to_string(index=False))


if __name__ == "__main__":
    sys.exit(main())
