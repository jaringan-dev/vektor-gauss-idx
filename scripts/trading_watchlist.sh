#!/usr/bin/env bash
# Vektor Gauss — retail-flow lists as text files (same numbers as the /retail-flow page: `vg retail-flow`, src/vg/web/retailflow.py).
#
# Per stock over the last 15 exchange sessions: the retail brokers' net (bought - sold), in rupiah and as a share of the stock's traded value.
# Listed when |net| >= 5% of value or >= Rp50B, >= Rp1B traded a session on average, data on >= 10 of 15 sessions. Descriptive only:
# the contrarian reading ("retail selling comes before a rise") was tested on 17 Nov 2026 and is not supported (retailflow.TESTED).
#
# Usage:
#   bash scripts/trading_watchlist.sh            # write both files
#   bash scripts/trading_watchlist.sh show       # print both files
#   VG_RETAIL_SORT=share bash scripts/trading_watchlist.sh   # largest share of value first instead of largest rupiah
#
# Output (file names kept from the first version, 16 Nov 2026):
#   scripts/trading_watchlist.txt        retail net SELLING
#   scripts/trading_watchlist_avoid.txt  retail net BUYING
#
# Database only: no feed call, no quota.

set -u
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME" >&2; exit 1; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
[ -f .env ] && { set -a; . ./.env; set +a; }

SELL="$VG_HOME/scripts/trading_watchlist.txt"
BUY="$VG_HOME/scripts/trading_watchlist_avoid.txt"

if [ "${1:-}" = show ]; then
  cat "$SELL" "$BUY"
  exit 0
fi

SORT="${VG_RETAIL_SORT:-rp}"
{ echo "Generated: $(date -Is)"; vg retail-flow --sort "$SORT" --side sell; } > "$SELL" || { echo "vg retail-flow failed" >&2; exit 1; }
{ echo "Generated: $(date -Is)"; vg retail-flow --sort "$SORT" --side buy; } > "$BUY" || { echo "vg retail-flow failed" >&2; exit 1; }
echo "written: $SELL ($(grep -c '^[A-Z0-9]\{4\} ' "$SELL") stocks), $BUY ($(grep -c '^[A-Z0-9]\{4\} ' "$BUY") stocks)"
