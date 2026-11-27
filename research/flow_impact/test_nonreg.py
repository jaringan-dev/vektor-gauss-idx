"""Uji: apakah asing price_bars (semua papan atau reguler) cocok dengan broker_flows_full (semua papan menurut value)? Memakai nonreg_value.
Hanya data lokal (flow_panel.csv, all_brokers_net.csv, all_brokers_beta_refYP.csv)."""
import warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
F = "AI AK BB BK CG CS DB DP DR KZ ML MS RX YU ZP".split()
a = pd.read_csv("data/all_brokers_net.csv", parse_dates=["d"]).rename(columns={"d": "date", "t": "ticker"})
p = pd.read_csv("data/flow_panel.csv", parse_dates=["session_date"]).rename(columns={"session_date": "date"})
p = p[["date", "ticker", "value", "nonreg_value", "foreign_buy_vol", "foreign_sell_vol", "f_buy", "f_sell"]]
d = a.merge(p, on=["date", "ticker"])
d = d[(d.vol > 0) & (d.value > 0)].copy()
beta = pd.read_csv("data/all_brokers_beta_refYP.csv").set_index("broker")["beta"]
bc = [f"b_{b}" for b in F if b in beta.index and f"b_{b}" in d]
d[bc] = d[bc].fillna(0)
pred = sum(d[f"b_{b}"] * beta[b] for b in F if f"b_{b}" in bc)           # asing "diprediksi" dari broker F berbobot (lembar)
d["pred"] = pred / d.vol; d["y"] = d.off_net / d.vol
d["nr"] = (d.nonreg_value / d.value).fillna(0)
d["gross_off"] = (d.foreign_buy_vol + d.foreign_sell_vol) / (2 * d.vol)           # porsi asing menurut price_bars (lembar)
d["gross_brk"] = (d.f_buy + d.f_sell) / (2 * d.value)                             # porsi asing menurut broker F (nilai)
bins = [-1, 0, 0.1, 0.5, 1, 1e9]; lab = ["nr=0", "0-10%", "10-50%", "50-100%", ">100%"]
d["b"] = pd.cut(d.nr, bins, labels=lab)
def r2(g):
    y, x = g.y.clip(*g.y.quantile([.005, .995])), g.pred.clip(*g.pred.quantile([.005, .995]))
    if len(g) < 200 or x.std() == 0: return pd.Series(dict(n=len(g)))
    b = (x * y).sum() / (x * x).sum()
    return pd.Series(dict(n=len(g), corr=np.corrcoef(x, y)[0, 1], slope=b, R2=np.corrcoef(x, y)[0, 1] ** 2,
                          off_gross=g.gross_off.median(), brk_gross=g.gross_brk.median(),
                          ratio_gross=(g.gross_off.sum() / g.gross_brk.sum())))
out = d.groupby("b").apply(r2)
pd.set_option("display.width", 200); print(out.round(3).to_string())
# regresi: seberapa besar residual bergantung pada porsi nonreg?
m = d[np.isfinite(d.y) & np.isfinite(d.pred)].copy()
m["absres"] = (m.y - m.pred * 0.8).abs()
print("\ncorr(porsi nonreg, |residual|) Spearman:", round(m[["nr", "absres"]].corr(method="spearman").iloc[0, 1], 3))
print("share baris nr>0:", round((d.nr > 0).mean(), 3), " nr>0.1:", round((d.nr > .1).mean(), 3))
d["val_bucket"] = pd.qcut(d.value.rank(method="first"), 5, labels=False)
print("\nberdasar kuintil value (semua nr):"); print(d.groupby("val_bucket").apply(r2).round(3).to_string())
nz = d[d.nr > 0]; print("\nsubset nr>0 per kuintil value:"); print(nz.assign(vb=pd.qcut(nz.value.rank(method="first"), 3, labels=False)).groupby("vb").apply(r2).round(3).to_string())
