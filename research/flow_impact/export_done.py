import _q, io, subprocess, pandas as pd
sql="""COPY (
WITH dd AS (SELECT session_date d, ticker t,
  sum(qty) qty_all, sum(qty) FILTER (WHERE board='RG') qty_rg, sum(qty) FILTER (WHERE board='NG') qty_ng,
  sum(foreign_buy_qty) fb_all, sum(foreign_sell_qty) fs_all,
  sum(foreign_buy_qty) FILTER (WHERE board='RG') fb_rg, sum(foreign_sell_qty) FILTER (WHERE board='RG') fs_rg,
  sum(foreign_buy_qty) FILTER (WHERE board='NG') fb_ng, sum(foreign_sell_qty) FILTER (WHERE board='NG') fs_ng,
  sum(value) val_all, sum(value) FILTER (WHERE board='RG') val_rg
  FROM done_by_price GROUP BY 1,2),
 bf AS (SELECT session_date d, ticker t,
  sum(buy_vol) FILTER (WHERE side_flag='F') bf_buy, sum(sell_vol) FILTER (WHERE side_flag='F') bf_sell,
  sum(buy_vol) bk_buy_all, count(*) nb FROM broker_flows_full GROUP BY 1,2)
SELECT dd.*, p.volume, p.value, p.nonreg_volume, p.nonreg_value, p.foreign_buy_vol pb_fb, p.foreign_sell_vol pb_fs,
  bf.bf_buy, bf.bf_sell, bf.bk_buy_all, bf.nb
FROM dd JOIN price_bars p ON p.session_date=dd.d AND p.ticker=dd.t LEFT JOIN bf ON bf.d=dd.d AND bf.t=dd.t ORDER BY 1,2) TO STDOUT CSV HEADER;"""
r=subprocess.run(_q.SSH+["sudo -u postgres psql vektorgauss -v ON_ERROR_STOP=1 -q"],input=sql,capture_output=True,text=True)
print(r.stderr[:300]); open("data/done_vs_pricebars.csv","w").write(r.stdout)
d=pd.read_csv(io.StringIO(r.stdout)); pd.set_option("display.width",250); pd.set_option("display.max_columns",40)
print(sorted(d.t.unique()), len(d))
print(d.drop(columns=['val_all','val_rg']).head(10).round(0).to_string())
