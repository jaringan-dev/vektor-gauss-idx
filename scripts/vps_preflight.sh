#!/usr/bin/env bash
# Pre-flight for a CANDIDATE VPS: can it run Vektor Gauss on its own (IDX reachable directly, no home tunnel)?
# Run it ON the candidate, before paying for more than the first month. Needs nothing from this repo and no secrets:
#
#   curl -fsSL https://raw.githubusercontent.com/jaringan-dev/vektor-gauss-idx/main/scripts/vps_preflight.sh | bash
#
# Takes ~1-2 minutes, leaves nothing behind (a throw-away uv + curl_cffi in a temp folder, removed at the end).
# IDX is tested the way vg.sources.idx really fetches it: curl_cffi impersonating Chrome, warm-up page then the JSON API.
# A plain `curl` gets a 403 from IDX even from the home connection, so plain curl alone proves nothing.
# curl_cffi is pinned to the version range of pyproject.toml (0.17.0's fingerprint is refused by IDX, tested 10 Nov 2026).
# Run it again on 2-3 different days and times before migrating: a block can come later.
set -u
CFFI="${VG_PREFLIGHT_CFFI:-curl_cffi==0.16.3}"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
ok=0; bad=0
pass() { echo "  OK    $*"; ok=$((ok+1)); }
fail() { echo "  GAGAL $*"; bad=$((bad+1)); }
info() { echo "  info  $*"; }

echo "== Vektor Gauss VPS pre-flight  $(date -Is)"
echo "-- jaringan"
ORG=$(curl -s -m 10 https://ipinfo.io/org); IP=$(curl -s -m 10 https://ipinfo.io/ip)
info "IP $IP  |  $ORG"
case "$ORG" in
  *[Aa]mazon*|*[Gg]oogle*|*[Mm]icrosoft*|*[Oo]racle*|*[Tt]encent*|*[Aa]libaba*|*[Dd]igital[Oo]cean*|*[Ll]inode*|*[Aa]kamai*|*[Vv]ultr*|*[Hh]etzner*|*OVH*|*[Cc]loudflare*)
    info "ASN cloud besar: hampir pasti diblokir IDX (tetap dites di bawah)";;
esac

echo "-- mesin"
info "$(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-?}") | virt $(systemd-detect-virt 2>/dev/null || echo ?) | $(nproc) vCPU | RAM $(free -h | awk '/^Mem/{print $2}') | swap $(free -h | awk '/^Swap/{print $2}') | disk / bebas $(df -h / | awk 'NR==2{print $4}')"
[ -d /run/systemd/system ] && pass "systemd ada (service dashboard + cron)" || fail "tidak ada systemd (container terbatas?)"
[ "$(awk '/MemTotal/{print $2}' /proc/meminfo)" -ge 3500000 ] && pass "RAM >= 4 GB" || fail "RAM < 4 GB (compute/riset bisa kehabisan memori)"

echo "-- IDX (penentu utama)"
code=$(curl -s -m 20 -o /dev/null -w '%{http_code}' https://www.idx.co.id/en || true)
info "curl biasa: HTTP $code (403 di sini normal, juga dari rumah)"
if curl -fsSL -m 60 https://github.com/astral-sh/uv/releases/download/0.5.11/uv-x86_64-unknown-linux-gnu.tar.gz | tar xz -C "$T" 2>/dev/null; then
  cat > "$T/idx.py" <<'P'
from curl_cffi import requests
s = requests.Session(impersonate="chrome", timeout=30)
page = "https://www.idx.co.id/en/market-data/trading-summary/stock-summary"
w = s.get(page).status_code
r = s.get("https://www.idx.co.id/primary/TradingSummary/GetStockSummary", params={"length": "3", "start": "0"},
          headers={"Accept": "application/json, text/plain, */*", "X-Requested-With": "XMLHttpRequest", "Referer": page})
js = "json" in r.headers.get("content-type", "") and r.text.lstrip().startswith("{")
print(f"{w} {r.status_code} {'json' if js else 'html'}")
P
  res=$(UV_CACHE_DIR="$T/cache" "$T/uv-x86_64-unknown-linux-gnu/uv" run -q --no-project --with "$CFFI" python "$T/idx.py" 2>&1 | tail -1)
  set -- $res
  if [ "${1:-}" = 200 ] && [ "${2:-}" = 200 ] && [ "${3:-}" = json ]; then pass "IDX curl_cffi ($CFFI): halaman 200 + API JSON 200"
  else fail "IDX curl_cffi ($CFFI): $res  -> VPS ini TIDAK bisa mengambil data IDX sendiri"; fi
else
  fail "tidak bisa mengunduh uv untuk tes curl_cffi (GitHub diblokir?)"
fi

echo "-- sumber lain"
for u in "KSEI|https://web.ksei.co.id/Download" "arjum feed|https://stock.arjum.com" "Telegram|https://api.telegram.org" "GitHub|https://api.github.com" "PyPI|https://pypi.org/simple/curl-cffi/"; do
  name=${u%%|*}; url=${u#*|}
  c=$(curl -s -m 20 -o /dev/null -w '%{http_code}' "$url" || true)
  case "$c" in 2*|3*|401|404) pass "$name terjangkau (HTTP $c)";; *) fail "$name: HTTP $c";; esac
done

echo "== HASIL: $ok OK, $bad GAGAL"
if [ "$bad" -eq 0 ]; then echo "== LOLOS: ulangi di hari/jam lain, lalu jalankan migrasi (RENCANA-MIGRASI-VPS.md §0)."
else echo "== BELUM LOLOS: lihat baris GAGAL. IDX gagal = pakai sebagai salinan saja, atau cari VPS lain."; fi
echo "Catat ke tabel hasil RENCANA-MIGRASI-VPS.md §1: tanggal | provider/region | $IP / $ORG | hasil IDX"
[ "$bad" -eq 0 ]
