"""Ekspor lebar: net_vol (beli-jual, lembar) tiap broker per saham-hari + asing resmi. SELECT saja."""
import os, subprocess, sys, io
import pandas as pd
SSH = ["ssh", "-i", os.path.expanduser("~/.ssh/vg_helipod"), "-o", "IdentitiesOnly=yes", "ubuntu@43.173.51.206"]
def run(sql, to=290):
    r = subprocess.run(SSH + ["sudo -u postgres psql vektorgauss -v ON_ERROR_STOP=1 -q"], input=f"SET statement_timeout='{to}s';\nCOPY ({' '.join(sql.split())}) TO STDOUT CSV HEADER;", capture_output=True, text=True)
    if r.returncode: sys.exit(r.stderr[:500])
    return r.stdout
W = "session_date>='2023-01-02' AND session_date<'2026-11-09'"
codes = pd.read_csv(io.StringIO(run(f"SELECT DISTINCT broker_code FROM broker_flows_full WHERE {W} ORDER BY 1")))["broker_code"].tolist()
print(len(codes), "broker")
cols = ",".join(f"sum(f.buy_vol-f.sell_vol) FILTER (WHERE f.broker_code='{b}') AS \"b_{b}\"" for b in codes)
out = run(f"""SELECT f.session_date d, f.ticker t, p.volume vol, p.foreign_buy_vol-p.foreign_sell_vol off_net, {cols}
 FROM broker_flows_full f JOIN price_bars p ON p.session_date=f.session_date AND p.ticker=f.ticker
 WHERE f.session_date>='2023-01-02' AND f.session_date<'2026-11-09' AND p.value>0 AND p.foreign_buy_vol IS NOT NULL GROUP BY 1,2,3,4""")
open("data/all_brokers_net.csv", "w").write(out); print(out.count("\n") - 1, "rows")
