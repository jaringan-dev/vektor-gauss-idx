-- Daily market aggregates for PRAREGISTRASI-UJI-IHSG-DRAF.md. READ-ONLY (one SELECT). One row per trading day.
-- f_net  = sum of signal_components.nff_d0 (net foreign IDR), v_flow = traded value of the SAME tickers (normaliser V_t)
-- v_all  = traded value of every ticker with volume > 0; liquid = value >= Rp 5 bn; up = close > prev among liquid
-- retail = sum of bkr_dom_retail_net (2023+ only; exploratory H6). FORU 14-15 Sep 2026 (unit error) excluded.
SELECT b.session_date,
       i.close                                                                    AS ihsg,
       sum(s.nff_d0)                                                              AS f_net,
       sum(b.value) FILTER (WHERE s.nff_d0 IS NOT NULL)                           AS v_flow,
       sum(b.value)                                                               AS v_all,
       count(*) FILTER (WHERE b.value >= 5e9 AND b.prev IS NOT NULL)              AS n_liquid,
       count(*) FILTER (WHERE b.value >= 5e9 AND b.prev IS NOT NULL AND b.close > b.prev) AS n_up,
       sum(s.bkr_dom_retail_net)                                                  AS retail
FROM price_bars b
LEFT JOIN signal_components s ON s.session_date = b.session_date AND s.ticker = b.ticker
JOIN index_bars i ON i.session_date = b.session_date AND i.index_code = 'COMPOSITE'
WHERE b.volume > 0
  AND NOT (b.ticker = 'FORU' AND b.session_date IN ('2026-09-14', '2026-09-15'))
GROUP BY b.session_date, i.close
ORDER BY b.session_date
