"""Ekspor read-only dari VPS (SELECT saja) ke CSV lokal. Data < 2026-11-09 (in-sample)."""
import subprocess, sys, os
SSH = ["ssh", "-i", os.path.expanduser("~/.ssh/vg_helipod"), "-o", "IdentitiesOnly=yes", "ubuntu@43.173.51.206"]
RET = "'AG','CP','PD','XC','XL','YP'"   # = RETAIL_BROKERS (diverifikasi dari sources/vektorgauss.py)
Q = {
"flow_panel.csv": f"""
WITH b AS (
  SELECT ticker, session_date,
    sum(buy_val) AS bf_buy, sum(sell_val) AS bf_sell,
    sum(buy_val) FILTER (WHERE side_flag='F') AS f_buy, sum(sell_val) FILTER (WHERE side_flag='F') AS f_sell,
    sum(buy_val) FILTER (WHERE broker_code IN ({RET}) AND COALESCE(side_flag,'D')<>'F') AS r_buy,
    sum(sell_val) FILTER (WHERE broker_code IN ({RET}) AND COALESCE(side_flag,'D')<>'F') AS r_sell,
    count(*) AS n_brokers
  FROM broker_flows_full WHERE session_date < '2026-11-09' GROUP BY 1,2)
SELECT p.session_date, p.ticker, p.close, p.volume, p.value, p.frequency, p.nonreg_value, p.foreign_buy_vol, p.foreign_sell_vol,
  COALESCE(a.split_factor,1) AS split_factor, m.market_cap,
  b.bf_buy, b.bf_sell, b.f_buy, b.f_sell, b.r_buy, b.r_sell, b.n_brokers
FROM price_bars p
LEFT JOIN price_adj a USING (session_date,ticker)
LEFT JOIN market_cap_daily m USING (session_date,ticker)
LEFT JOIN b USING (session_date,ticker)
WHERE p.session_date >= '2022-12-01' AND p.session_date < '2026-11-09'
ORDER BY p.ticker, p.session_date""",
"ihsg.csv": "SELECT session_date, close FROM index_bars WHERE index_code='COMPOSITE' AND session_date>='2022-12-01' AND session_date<'2026-11-09' ORDER BY 1",
"rights.csv": "SELECT DISTINCT ticker, ex_date, type FROM corp_actions WHERE type='rights' AND ex_date>='2022-12-01'",
}
for f, q in Q.items():
    sql = "COPY (" + " ".join(q.split()) + ") TO STDOUT CSV HEADER"
    r = subprocess.run(SSH + ["sudo -u postgres psql vektorgauss -v ON_ERROR_STOP=1 -q"], input=sql + ";", capture_output=True, text=True)
    if r.returncode: sys.exit(f"{f}: {r.stderr[:400]}")
    open(f"data/{f}", "w").write(r.stdout); print(f, r.stdout.count("\n") - 1, "rows")
