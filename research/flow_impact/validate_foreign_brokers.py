from _vfb_common import *
# hari-saham valid: total beli broker = value (cakupan lengkap). y = net asing resmi (lembar), x = net broker (lembar)
BASE = """
WITH v AS (
  SELECT p.session_date d, p.ticker t, p.volume, p.foreign_buy_vol fb, p.foreign_sell_vol fs
  FROM price_bars p
  JOIN (SELECT session_date, ticker FROM broker_flows_full WHERE session_date>='2023-01-02' AND session_date<'2026-11-09'
        GROUP BY 1,2 HAVING abs(sum(buy_val)-(SELECT 0))>=0) b ON b.session_date=p.session_date AND b.ticker=p.ticker
  WHERE p.value>0 AND p.foreign_buy_vol IS NOT NULL)
"""
unit = q(BASE + """SELECT count(*) n_tickerdays, sum(volume) vol, sum(fb) off_fbuy, sum(fs) off_fsell FROM v""")
print(unit.to_string())
per = q(BASE + """
SELECT f.broker_code, f.side_flag, count(*) n, sum(f.buy_vol) buy_vol, sum(f.sell_vol) sell_vol,
  sum((f.buy_vol-f.sell_vol)*((v.fb-v.fs))) sxy, sum((f.buy_vol-f.sell_vol)^2) sxx, sum((v.fb-v.fs)^2) syy,
  corr(f.buy_vol-f.sell_vol, v.fb-v.fs) corr_net, corr(f.buy_vol, v.fb) corr_buy, corr(f.sell_vol, v.fs) corr_sell
FROM broker_flows_full f JOIN v ON v.d=f.session_date AND v.t=f.ticker
GROUP BY 1,2""")
per["slope"] = per["sxy"] / per["sxx"]
per.drop(columns=["sxy", "sxx", "syy"]).sort_values("corr_net", ascending=False).to_csv("data/broker_vs_official_foreign.csv", index=False)
print(per.sort_values("corr_net", ascending=False)[["broker_code","side_flag","n","corr_net","corr_buy","corr_sell","slope"]].round(3).head(30).to_string())
