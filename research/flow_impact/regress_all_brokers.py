"""Regresi atas SEMUA broker: (net asing resmi / vol) ~ sum_b beta_b * (net_b / vol), tanpa konstanta.
Uji: (a) beta per broker (OLS, cluster per ticker), (b) fit 2023-24 -> uji 2025-26 (R2 luar-sampel) untuk set F saat ini vs semua broker vs F yang diperluas."""
import warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd, statsmodels.api as sm
import sys; sys.path.insert(0, "/home/kris/Documents/GitHub/vektor-gauss-idx/src")
F = set("AI AK BB BK CG CS DB DP DR KZ ML MS RX YU ZP".split())   # = FOREIGN_BROKERS (diverifikasi 27 Nov)
df = pd.read_csv("data/all_brokers_net.csv", parse_dates=["d"])
bc = [c for c in df.columns if c.startswith("b_")]
df[bc] = df[bc].fillna(0.0)
ok = (df["vol"] > 0) & df["off_net"].notna()
df = df[ok].reset_index(drop=True)
y = (df["off_net"] / df["vol"]).clip(*(df["off_net"] / df["vol"]).quantile([.005, .995]))
X = df[bc].div(df["vol"], axis=0)
def _w(c):                                   # winsor hanya pada nilai non-nol (kolom jarang tidak boleh jadi nol semua)
    nz = c[c != 0]
    return c if len(nz) < 50 else c.clip(nz.quantile(.005), nz.quantile(.995))
X = X.apply(_w)
act = (df[bc] != 0).sum()
keep = [c for c in bc if act[c] >= 300]                      # broker dengan >=300 saham-hari aktif
print(len(bc), "broker,", len(keep), "dipakai (>=300 hari-saham aktif)")
g = pd.factorize(df["t"])[0]
import sys as _s
REF = _s.argv[1] if len(_s.argv) > 1 else "YP"      # broker acuan dibuang: sum(net semua broker)=0 per saham-hari => tanpa acuan beta tidak teridentifikasi
print("acuan (dibuang):", REF, "; sisa kolinearitas dicek lewat rank")
keep = [c for c in keep if c != "b_" + REF]
print("rank design:", np.linalg.matrix_rank(X[keep].values), "dari", len(keep))
r = sm.OLS(y, X[keep]).fit(cov_type="cluster", cov_kwds={"groups": g})
tab = pd.DataFrame({"broker": [c[2:] for c in keep], "in_F": [c[2:] in F for c in keep], "n_aktif": act[keep].values,
                    "beta": r.params.values, "t": r.tvalues.values}).sort_values("t", ascending=False)
tab.to_csv(f"data/all_brokers_beta_ref{REF}.csv", index=False)
print("R2 semua broker:", round(r.rsquared, 3))
pd.set_option("display.width", 200)
print("\n== beta tertinggi (t desc) =="); print(tab.head(25).round(3).to_string(index=False))
print("\n== broker dalam F =="); print(tab[tab.in_F].round(3).to_string(index=False))
print("\n== beta negatif signifikan (t<-3) =="); print(tab[tab.t < -3].round(3).head(10).to_string(index=False))
# luar-sampel
tr = df["d"] < "2025-01-01"; te = ~tr
def oos(cols, name):
    m = sm.OLS(y[tr], X.loc[tr, cols]).fit()
    p = X.loc[te, cols] @ m.params
    ss = 1 - ((y[te] - p) ** 2).sum() / (y[te] ** 2).sum()
    print(f"{name:55s} in-sample R2={m.rsquared:.3f}  luar-sampel R2(uncentered)={ss:.3f}  corr={np.corrcoef(p, y[te])[0,1]:.3f}")
print("\n== luar-sampel: fit 2023-24, uji 2025-26 ==")
Fcols = [c for c in keep if c[2:] in F]
oos(Fcols, "set F saat ini (beta bebas per broker)")
oos(keep, "semua broker")
sumF = X[Fcols].sum(axis=1).to_frame("sumF"); X["sumF"] = sumF["sumF"]; oos(["sumF"], "jumlah F saat ini (bobot sama = ffi pipeline)")
# set diperluas = broker dengan t>=4 dan beta>=0.3 dari fit 2023-24 SAJA (tanpa melihat 2025-26)
m_tr = sm.OLS(y[tr], X.loc[tr, keep]).fit(cov_type="cluster", cov_kwds={"groups": g[tr.values]})
cand = [c for c in keep if m_tr.tvalues[c] >= 4 and m_tr.params[c] >= 0.3]
print("kandidat dari 2023-24:", [c[2:] + ("*" if c[2:] not in F else "") for c in cand], "(* = bukan di F)")
oos(cand, "set diperluas (pilihan dari 2023-24)")
X["sumE"] = X[cand].sum(axis=1); oos(["sumE"], "jumlah set diperluas (bobot sama)")
