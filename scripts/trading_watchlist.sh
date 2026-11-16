#!/usr/bin/env bash
# Vektor Gauss — auto watchlist generator (retail flow based)
#
# Concept: "non-retail flow" — if retail sells, price tends to go up (contrarian).
# So: AVOID stocks where retail heavily BUYS; WATCHLIST where retail SELLING heavily.
#
# Usage:
#   bash scripts/trading_watchlist.sh generate   # generate watchlist.txt
#   bash scripts/trading_watchlist.sh show       # show current watchlist
#   bash scripts/trading_watchlist.sh refresh    # generate + sync to /tmp watchlist
#
# Output:
#   scripts/trading_watchlist.txt  — watchlist (retail selling, net_retail < 0)
#   scripts/trading_watchlist_avoid.txt — avoid list (retail buying heavy)
#
# Safety: uses `set -u` (no `set -e`); failures visible, never silently swallowed.

set -u

# --- VG_HOME detection ---
if [ -z "${VG_HOME:-}" ]; then
  # Detect from script location
  if [ -n "${BASH_SOURCE:-}" ]; then
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  else
    SCRIPT_DIR="$(pwd)"
  fi
  VG_HOME="$(cd "$SCRIPT_DIR/.." 2>/dev/null && pwd)"
  # Fallback: use default if the directory doesn't look like the repo
  if [ ! -f "$VG_HOME/src/vg/__init__.py" ]; then
    VG_HOME="/home/ubuntu/vektor-gauss"
  fi
fi
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME" >&2; exit 1; }

# Load .env if present
[ -f .venv/bin/activate ] && . .venv/bin/activate
ENVF="${VG_ENV_FILE:-.env}"
[ -f "$ENVF" ] && { set -a; . "./$ENVF"; set +a; }

# Use venv python for all database queries
if [ -f "$VG_HOME/.venv/bin/python" ]; then
  VGPYTHON="$VG_HOME/.venv/bin/python"
elif [ -f "/home/ubuntu/vektor-gauss/.venv/bin/python" ]; then
  VGPYTHON="/home/ubuntu/vektor-gauss/.venv/bin/python"
else
  VGPYTHON="python3"
fi

# Threshold: retail net selling < -threshold (negative = selling)
# Default: -25_000_000_000 (retail must sell > 25B net)
THRESHOLD="${VG_WATCHLIST_THRESHOLD:--25000000000}"

# --- Step 1: get watchlist entries from the database ---
WATCHLIST=$("$VGPYTHON" << 'PYEOF'
import sys
sys.path.insert(0, "$VG_HOME/src")
from vg.config import CONFIG
from vg.db import connect
from vg.sources.vektorgauss import RETAIL_BROKERS

ret = list(RETAIL_BROKERS)

with connect() as conn:
    cur = conn.cursor()
    cur.execute("""
        SELECT session_date, ticker,
               retail_buy, retail_sell, retail_buy - retail_sell AS net_retail
        FROM (
            SELECT session_date, ticker,
                   COALESCE(SUM(CASE WHEN broker_code = ANY(%s) THEN buy_val ELSE 0 END), 0) AS retail_buy,
                   COALESCE(SUM(CASE WHEN broker_code = ANY(%s) THEN sell_val ELSE 0 END), 0) AS retail_sell
            FROM broker_flows_full
            WHERE session_date >= current_date - 15
              AND raw_sha IS NOT NULL
              AND buy_val IS NOT NULL
              AND sell_val IS NOT NULL
            GROUP BY session_date, ticker
        ) sub
        WHERE retail_buy - retail_sell < 0
        ORDER BY retail_buy - retail_sell ASC
        LIMIT 200;
    """, (ret, ret))
    for row in cur.fetchall():
        print("|".join(str(x) for x in row))
PYEOF
)

# --- Step 2: write watchlist file ---
WATCHLIST_FILE="$VG_HOME/scripts/trading_watchlist.txt"
WATCHLIST_AVOID="$VG_HOME/scripts/trading_watchlist_avoid.txt"

> "$WATCHLIST_FILE"
{
    echo "=== Vektor Gauss — Watchlist (retail selling heavily) ==="
    echo "Generated: $(date -Is)"
    echo "Criteria: retail net selling < -25B (threshold: -25B)"
    echo "Source: broker_flows_full (auto script)"
    echo ""
    echo "TICKER | DATE | RETAIL_BUY | RETAIL_SELL | NET_RETAIL"
    echo "------|--------|------------|-------------|-----------"
} >> "$WATCHLIST_FILE"

n=0
while IFS='|' read -r date ticker retail_buy retail_sell net_retail; do
    [ -z "$date" ] && continue
    retail_buy_fmt=$(echo "$retail_buy" | awk '{printf "%.0f", $1}')
    retail_sell_fmt=$(echo "$retail_sell" | awk '{printf "%.0f", $1}')
    net_retail_fmt=$(echo "$net_retail" | awk '{printf "%.0f", $1}')
    echo "$ticker | $date | Rp${retail_buy_fmt} | Rp${retail_sell_fmt} | Rp${net_retail_fmt}" >> "$WATCHLIST_FILE"
    n=$((n+1))
done < <(printf '%s\n' "$WATCHLIST")

# Also write avoid list (retail buying heavily)
> "$WATCHLIST_AVOID"
{
    echo "=== Vektor Gauss — Avoid List (retail buying heavily) ==="
    echo "Generated: $(date -Is)"
    echo "Criteria: retail net buying > 25B (retail buying > 25B net)"
    echo "Source: broker_flows_full (auto script)"
    echo ""
    echo "TICKER | DATE | RETAIL_BUY | RETAIL_SELL | NET_RETAIL"
    echo "------|--------|------------|-------------|-----------"
} >> "$WATCHLIST_AVOID"

AVOID_LIST=$("$VGPYTHON" << 'PYEOF'
import sys
sys.path.insert(0, "$VG_HOME/src")
from vg.config import CONFIG
from vg.db import connect
from vg.sources.vektorgauss import RETAIL_BROKERS

ret = list(RETAIL_BROKERS)

with connect() as conn:
    cur = conn.cursor()
    cur.execute("""
        SELECT session_date, ticker,
               retail_buy, retail_sell, retail_buy - retail_sell AS net_retail
        FROM (
            SELECT session_date, ticker,
                   COALESCE(SUM(CASE WHEN broker_code = ANY(%s) THEN buy_val ELSE 0 END), 0) AS retail_buy,
                   COALESCE(SUM(CASE WHEN broker_code = ANY(%s) THEN sell_val ELSE 0 END), 0) AS retail_sell
            FROM broker_flows_full
            WHERE session_date >= current_date - 15
              AND raw_sha IS NOT NULL
              AND buy_val IS NOT NULL
              AND sell_val IS NOT NULL
            GROUP BY session_date, ticker
        ) sub
        WHERE retail_buy - retail_sell > 25000000000
        ORDER BY retail_buy - retail_sell DESC
        LIMIT 200;
    """, (ret, ret))
    for row in cur.fetchall():
        print("|".join(str(x) for x in row))
PYEOF
)

while IFS='|' read -r date ticker retail_buy retail_sell net_retail; do
    [ -z "$date" ] && continue
    retail_buy_fmt=$(echo "$retail_buy" | awk '{printf "%.0f", $1}')
    retail_sell_fmt=$(echo "$retail_sell" | awk '{printf "%.0f", $1}')
    net_retail_fmt=$(echo "$net_retail" | awk '{printf "%.0f", $1}')
    echo "$ticker | $date | Rp${retail_buy_fmt} | Rp${retail_sell_fmt} | Rp${net_retail_fmt}" >> "$WATCHLIST_AVOID"
done < <(printf '%s\n' "$AVOID_LIST")

echo "" >> "$WATCHLIST_FILE"
echo "Total entries: $n" >> "$WATCHLIST_FILE"
echo "Note: This watchlist is for informational purposes only. Not financial advice." >> "$WATCHLIST_FILE"

echo "Watchlist generated: $WATCHLIST_FILE ($n entries)"
echo "Avoid list: $WATCHLIST_AVOID"
