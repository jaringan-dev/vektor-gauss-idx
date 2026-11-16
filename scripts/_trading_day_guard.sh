# Sourced by scripts/eod.sh (needs: MODE, `vg` on PATH). The exchange is closed on weekends and holidays, so the collectors (IDX, the
# home relay, the feed quota) have nothing to fetch and only raise false alarms: skip the run. The dead-man's-switch ping still goes
# out, so the outside monitor keeps seeing the machine alive. Not in shadow mode (a rehearsal is started by hand), and VG_EOD_FORCE=1
# runs the full sequence anyway. Holiday list: src/vg/tradeflow.py (+ VG_EXTRA_NON_TRADING_DAYS). The weekly Sunday jobs live in weekly.sh.
if [ "${MODE:-full}" != shadow ] && [ "${VG_EOD_FORCE:-0}" != 1 ] && ! vg is-trading-day; then
  echo "===================== EOD $(date -Is): skipped, not a trading day (VG_EOD_FORCE=1 to run anyway) ====================="
  if [ -n "${VG_HEALTHCHECK_URL:-}" ]; then curl -fsS -m 10 --retry 2 "$VG_HEALTHCHECK_URL" >/dev/null 2>&1 || true; fi
  echo "----- done $(date -Is) -----"
  exit 0
fi
