# Sourced by relay_check.sh and eod_retry.sh (after .env is loaded): is the home IDX relay up, and a Telegram ping.
relay_up() {   # true when the port of VG_IDX_PROXY (socks5h://host:port) accepts a connection
  local hp="${VG_IDX_PROXY#*://}"
  hp="${hp%%/*}"
  timeout 3 bash -c "exec 3<>/dev/tcp/${hp%:*}/${hp##*:}" 2>/dev/null
}

notify() {
  [ -n "${VG_TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${VG_TELEGRAM_CHAT_ID:-}" ] || return 0
  curl -s -m 10 "https://api.telegram.org/bot${VG_TELEGRAM_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${VG_TELEGRAM_CHAT_ID}" --data-urlencode "text=$1" >/dev/null 2>&1 || true
}
