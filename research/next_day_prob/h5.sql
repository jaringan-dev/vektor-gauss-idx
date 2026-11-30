CREATE TEMP TABLE b AS
SELECT session_date d, ticker, close, prev, value, high, low,
       LEAD(close,5) OVER w c5, LAG(close,1) OVER w c1, LAG(close,6) OVER w c6, LAG(close,21) OVER w c21,
       avg(high-low) OVER (PARTITION BY ticker ORDER BY session_date ROWS BETWEEN 14 PRECEDING AND 1 PRECEDING) rng
FROM price_bars WHERE volume>0 AND close>0 AND prev>0
WINDOW w AS (PARTITION BY ticker ORDER BY session_date);
CREATE TEMP TABLE u AS
SELECT b.d, b.ticker, COALESCE(NULLIF(t.sector,''),'NA') sec,
  GREATEST(-0.3,LEAST(0.3,c5/close-1)) r5,
  LEAST(0.2, 0.004 + (CASE WHEN close<200 THEN 1 WHEN close<500 THEN 2 WHEN close<2000 THEN 5 WHEN close<5000 THEN 10 ELSE 25 END)/close
        + 2*0.5*COALESCE(rng/NULLIF(close,0),0.03)*sqrt(1e8/GREATEST(value,1))) cost,
  ntile(3) OVER (PARTITION BY b.d ORDER BY c1/c6) m5, ntile(3) OVER (PARTITION BY b.d ORDER BY c1/c21) m20,
  ntile(3) OVER (PARTITION BY b.d ORDER BY value) vt,
  (dense_rank() OVER (ORDER BY b.d)-1)/5 blk
FROM b JOIN tickers t USING (ticker)
WHERE d>='2023-01-01' AND value>5e9 AND c5 IS NOT NULL AND c6>0 AND c21>0;
CREATE TEMP TABLE a AS
SELECT u.*, min(d) OVER (PARTITION BY blk) d0,
 r5 - (avg(r5) OVER (PARTITION BY d,sec) + avg(r5) OVER (PARTITION BY d,m5) + avg(r5) OVER (PARTITION BY d,m20) + avg(r5) OVER (PARTITION BY d,vt) - 3*avg(r5) OVER (PARTITION BY d)) ex5
FROM u;
CREATE TEMP TABLE bk AS
SELECT 'ALL' bucket, * FROM a
UNION ALL SELECT 'TAG ' || s.tag, a.* FROM a JOIN (SELECT DISTINCT session_date d, ticker, tag FROM signal_log WHERE session_date>='2023-01-01') s USING (d,ticker);
\pset format unaligned
\pset fieldsep ','
\pset footer off
SELECT bucket, ticker, blk, min(d0) d0, count(*) n, sum(ex5) s_ex, sum(r5-cost) s_raw_net, sum(ex5-cost) s_ex_net, sum(cost) s_cost
FROM bk GROUP BY bucket, ticker, blk ORDER BY bucket, ticker, blk;
