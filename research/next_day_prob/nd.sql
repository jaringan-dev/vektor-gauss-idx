CREATE TEMP TABLE b AS
SELECT session_date d, ticker, close, prev, value,
       LEAD(close) OVER w nc, LEAD(prev) OVER w np,
       LAG(close,1) OVER w c1, LAG(close,6) OVER w c6, LAG(close,21) OVER w c21
FROM price_bars WHERE volume>0 AND close>0 AND prev>0
WINDOW w AS (PARTITION BY ticker ORDER BY session_date);
CREATE TEMP TABLE u AS
SELECT b.d, b.ticker, COALESCE(NULLIF(t.sector,''),'NA') sec, (close/prev-1) r,
  (nc>np)::int up, (nc<np)::int dn, GREATEST(-0.3,LEAST(0.3,nc/np-1)) nr,
  ntile(3) OVER (PARTITION BY b.d ORDER BY c1/c6) m5, ntile(3) OVER (PARTITION BY b.d ORDER BY c1/c21) m20,
  ntile(3) OVER (PARTITION BY b.d ORDER BY value) vt
FROM b JOIN tickers t USING (ticker)
WHERE d>='2023-01-01' AND value>5e9 AND nc IS NOT NULL AND np>0 AND c6>0 AND c21>0;
CREATE TEMP TABLE a AS
SELECT u.*,
 up - (avg(up) OVER (PARTITION BY d,sec) + avg(up) OVER (PARTITION BY d,m5) + avg(up) OVER (PARTITION BY d,m20) + avg(up) OVER (PARTITION BY d,vt) - 3*avg(up) OVER (PARTITION BY d)) aup,
 dn - (avg(dn) OVER (PARTITION BY d,sec) + avg(dn) OVER (PARTITION BY d,m5) + avg(dn) OVER (PARTITION BY d,m20) + avg(dn) OVER (PARTITION BY d,vt) - 3*avg(dn) OVER (PARTITION BY d)) adn,
 nr - (avg(nr) OVER (PARTITION BY d,sec) + avg(nr) OVER (PARTITION BY d,m5) + avg(nr) OVER (PARTITION BY d,m20) + avg(nr) OVER (PARTITION BY d,vt) - 3*avg(nr) OVER (PARTITION BY d)) aret
FROM u;
CREATE TEMP TABLE bk AS
SELECT 'ALL' bucket, * FROM a
UNION ALL SELECT 'MOVE ' || CASE WHEN r<=-0.05 THEN '1 <=-5%' WHEN r<-0.02 THEN '2 -5..-2' WHEN r<0 THEN '3 -2..0' WHEN r=0 THEN '4 flat' WHEN r<0.02 THEN '5 0..2' WHEN r<0.05 THEN '6 2..5' ELSE '7 >=5%' END, * FROM a
UNION ALL SELECT 'TAG ' || s.tag, a.* FROM a JOIN (SELECT DISTINCT session_date d, ticker, tag FROM signal_log WHERE session_date>='2023-01-01') s USING (d,ticker);
\pset format unaligned
\pset fieldsep ','
\pset footer off
SELECT bucket, d, count(*) n, sum(up) s_up, sum(dn) s_dn, sum(nr) s_ret, sum(aup) a_up, sum(adn) a_dn, sum(aret) a_ret
FROM bk GROUP BY bucket, d ORDER BY bucket, d;
