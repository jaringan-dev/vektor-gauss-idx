#!/usr/bin/env bash
# Interim report of the FORWARD test of H1 at index level (foreign inflow vs IHSG 5-session return; PRAREGISTRASI-UJI-IHSG-H1-KEDEPAN-DRAF.md, frozen in ad9ce1e).
# Dated lines in deploy/vps/crontab run it at 23:00 on the 28th of Feb and the last day of May, Aug and Nov (23:00, not 22:00, so it never shares the minute with
# the foreign20 report). Cron repeats dated lines yearly and the test runs until it reaches a decision (30 effective blocks, about 3-4 years), so the script has
# no year limit; it only skips before 2027. It reads stored rows only (no feed, no IDX), saves the report to analysis_snapshot (ihsg_h1_forward_v1; a stored
# DECISION is never overwritten) and sends the headline to Telegram. An interim report is NOT a decision and has no stopping rule.
set -u
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ "$(date +%Y)" -ge 2027 ] || { echo "$(date -Is) skip: the interim reports start in 2027"; exit 0; }
[ -f .env ] && { set -a; . ./.env; set +a; }
[ -f .venv/bin/activate ] && . .venv/bin/activate
echo "$(date -Is) ihsg H1 interim report: start"
out=$(timeout 1800 nice python research/ihsg_flow/run.py --db --stage forward --save 2>&1)
rc=$?
echo "$out"
echo "$(date -Is) ihsg H1 interim report: rc=$rc"
if [ -n "${VG_TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${VG_TELEGRAM_CHAT_ID:-}" ]; then
  if [ $rc -eq 0 ]; then
    head_txt=$(echo "$out" | grep -E "^H1 asing masuk|^Hari sampel|^Status:|^Belum ada hari" | head -n 4)
    msg="📊 Uji ke depan IHSG H1 (asing masuk, 5 sesi), laporan antara, bukan keputusan kecuali tertulis KEPUTUSAN:
${head_txt}"
  else
    msg="🔴 Laporan uji ke depan IHSG H1 gagal (rc=${rc}); lihat ~/ihsg_h1_report.log"
  fi
  curl -s -m 15 "https://api.telegram.org/bot${VG_TELEGRAM_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${VG_TELEGRAM_CHAT_ID}" --data-urlencode "text=${msg}" >/dev/null 2>&1 || true
fi
exit $rc
