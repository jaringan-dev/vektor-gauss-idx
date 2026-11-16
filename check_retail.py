from vg.config import CONFIG
from vg.db import connect
from vg.sources.vektorgauss import RETAIL_BROKERS, FOREIGN_BROKERS

ret = list(RETAIL_BROKERS)
forg = list(FOREIGN_BROKERS)

sql = """
SELECT
    CASE
        WHEN b.broker_code = ANY(%s) THEN 'retail'
        WHEN b.broker_code = ANY(%s) THEN 'foreign'
        ELSE 'institution'
    END AS cohort,
    b.side_flag,
    SUM(b.buy_val) AS total_buy,
    SUM(b.sell_val) AS total_sell,
    SUM(b.buy_val - b.sell_val) AS net_val,
    COUNT(*) AS rows
FROM broker_flows b
WHERE b.session_date >= current_date - 60
  AND b.buy_val IS NOT NULL
GROUP BY 1, 2
ORDER BY 1, 2;
"""

sql2 = """
SELECT
    CASE
        WHEN b.broker_code = ANY(%s) THEN 'retail'
        WHEN b.broker_code = ANY(%s) THEN 'foreign'
        ELSE 'institution'
    END AS cohort,
    SUM(b.buy_val - b.sell_val) AS net_val,
    SUM(b.buy_val) AS total_buy,
    SUM(b.sell_val) AS total_sell
FROM broker_flows b
WHERE b.session_date >= current_date - 60
  AND b.buy_val IS NOT NULL
GROUP BY 1
ORDER BY 1;
"""

for sql_cmd in (sql, sql2):
    with connect() as conn:
        cur = conn.cursor()
        cur.execute(sql_cmd, (ret, forg))
        rows = cur.fetchall()
    print("=== RESULT ===")
    if sql_cmd == sql:
        print(f"{'cohort':<12} {'side':<6} {'total_buy':>14} {'total_sell':>14} {'net_val':>14} {'rows':>8}")
        print("-" * 70)
        for cohort, side, buy, sell, net, cnt in rows:
            print(f"{cohort:<12} {side:<6} {buy:>14,.0f} {sell:>14,.0f} {net:>14,.0f} {cnt:>8}")
    else:
        print("=== NET BUY per cohort (last 60 days) ===")
        for cohort, net, buy, sell in rows:
            print(f"{cohort:<12} net={net:>14,.0f}  buy={buy:>14,.0f}  sell={sell:>14,.0f}")
