"""Regresi: net asing resmi / volume ~ net tiap broker / volume (tanpa konstanta), per tahun. SELECT saja."""
import numpy as np, pandas as pd, statsmodels.api as sm, warnings
from _vfb_common import q
warnings.filterwarnings('ignore')
F = "AI AK BB BK CG CS DB DP DR KZ ML MS RX YU ZP".split()
D = "KI IU AT QA OD LH GR DX PG LS CD".split()
cols = ",".join(f"sum(f.buy_vol-f.sell_vol) FILTER (WHERE f.broker_code='{b}') AS n_{b}" for b in F + D)
import os
if os.path.exists("data/foreign_validation_panel.csv"):
    df = pd.read_csv("data/foreign_validation_panel.csv")
else:
    df = q(f"""
    SELECT f.session_date d, f.ticker t, p.volume vol, p.foreign_buy_vol-p.foreign_sell_vol off_net, {cols}
    FROM broker_flows_full f JOIN price_bars p ON p.session_date=f.session_date AND p.ticker=f.ticker
    WHERE f.session_date>='2023-01-02' AND f.session_date<'2026-11-09' AND p.value>0 AND p.foreign_buy_vol IS NOT NULL
    GROUP BY 1,2,3,4""")
    df.to_csv("data/foreign_validation_panel.csv", index=False)
    print(len(df))
df["yr"] = pd.to_datetime(df["d"]).dt.year
nc = [f"n_{b.lower()}" for b in F + D if f"n_{b.lower()}" in df.columns and df[f"n_{b.lower()}"].notna().any()]
df[nc] = df[nc].fillna(0)
y = df["off_net"] / df["vol"]
X = df[nc].div(df["vol"], axis=0)
ok = (df["vol"] > 0) & np.isfinite(y)
# winsor 0.5%
lo, hi = y[ok].quantile([.005, .995]); y = y.clip(lo, hi)
for c in nc: X[c] = X[c].clip(*X.loc[ok, c].quantile([.005, .995]))
res = {}
for yr, idx in [("all", ok)] + [(k, ok & (df["yr"] == k)) for k in sorted(df["yr"].unique())]:
    r = sm.OLS(y[idx], X.loc[idx, nc]).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(df.loc[idx, "t"])[0]})
    res[yr] = r.params.round(2).astype(str) + " (t=" + r.tvalues.round(1).astype(str) + ")"
    res[yr] = pd.concat([res[yr], pd.Series({"R2": str(round(r.rsquared, 3))})])
out = pd.DataFrame(res); out.index = [i if i == "R2" else i[2:].upper() + (" [F]" if i[2:].upper() in F else " [D]") for i in out.index]
print(out.to_string())
# R2 bila hanya set F saat ini (jumlah) vs set diperluas
sumF = X[[f"n_{b.lower()}" for b in F if f"n_{b.lower()}" in X.columns]].sum(axis=1)
for name, x in [("F saat ini (jumlah)", sumF), ("F + KI", sumF + X["n_ki"]), ("F + KI + IU + AT + QA + OD", sumF + X[["n_ki","n_iu","n_at","n_qa","n_od"]].sum(axis=1))]:
    r = sm.OLS(y[ok], x[ok]).fit()
    print(f"{name}: slope={r.params.iloc[0]:.3f} R2={r.rsquared:.3f} corr={np.corrcoef(x[ok], y[ok])[0,1]:.3f}")
