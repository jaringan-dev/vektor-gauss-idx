#!/usr/bin/env bash
# Run by the OWNER on the VPS (as ubuntu):  bash ~/vektor-gauss/deploy/hermes/isi_rahasia.sh
# Asks for the agent's secrets (typed input is hidden), writes them to /home/hermes/.hermes/.env, then starts the gateway.
# Nothing is printed, logged or passed on a command line. An empty answer keeps what is already stored.
set -u
ENVF=/home/hermes/.hermes/.env
APP=/home/ubuntu/vektor-gauss/.env
UNIT=$(systemctl list-unit-files | grep -o 'hermes-gateway[a-z0-9-]*\.service' | head -1)
H="sudo -u hermes -H /home/hermes/.local/bin/hermes"
have() { sudo grep -qE "^$1=.+" "$ENVF"; }
app() { grep -E "^$1=" "$APP" | head -1 | cut -d= -f2- | tr -d "\"' \r"; }
ask() {  # ask NAME "question" [default]
  local v="" note=""
  have "$1" && note=" [sudah terisi; Enter = biarkan]"
  [ -z "$note" ] && [ -n "${3:-}" ] && note=" [Enter = $4]"
  read -rs -p "$2$note: " v; echo
  [ -z "$v" ] && ! have "$1" && v="${3:-}"
  [ -n "$v" ] && printf '%s=%s\n' "$1" "$v" >> "$TMP"
}
TMP=$(mktemp); chmod 600 "$TMP"; trap 'rm -f "$TMP"' EXIT
echo "Isi rahasia agen Hermes. Ketikan tidak ditampilkan."
ask TELEGRAM_BOT_TOKEN "Token bot Telegram" "$(app VG_TELEGRAM_BOT_TOKEN)" "pakai bot project yang sama dengan digest"
CHAT=$(app VG_TELEGRAM_CHAT_ID); case "$CHAT" in ''|-*|*[!0-9]*) CHAT="" ;; esac
ask TELEGRAM_ALLOWED_USERS "ID Telegram numerik Anda (dari @userinfobot)" "$CHAT" "pakai ID chat digest"
ask GOOGLE_API_KEY "GOOGLE_API_KEY (Google AI Studio)"
ask OPENROUTER_API_KEY "OPENROUTER_API_KEY (cadangan; boleh kosong)"
ask IDX_EDGE_API_KEY "Kunci arjum khusus agen (boleh kosong: MCP arjum tetap mati)"
sudo -u hermes python3 -c '
import sys, pathlib
p = pathlib.Path(sys.argv[1]); new = dict(l.rstrip("\n").split("=", 1) for l in sys.stdin if "=" in l)
out, seen = [], set()
for line in p.read_text().splitlines():
    k = line.split("=", 1)[0].lstrip("# ").strip()
    if k in new and k not in seen:
        out.append(f"{k}={new[k]}"); seen.add(k)
    elif k in new and not line.startswith("#"):
        continue
    else:
        out.append(line)
out += [f"{k}={v}" for k, v in new.items() if k not in seen]
p.write_text("\n".join(out) + "\n"); p.chmod(0o600)
print("tersimpan:", ", ".join(sorted(new)) or "(tidak ada perubahan)")
' "$ENVF" < "$TMP"
for k in TELEGRAM_BOT_TOKEN TELEGRAM_ALLOWED_USERS GOOGLE_API_KEY; do have "$k" || { echo "BELUM LENGKAP: $k kosong. Gateway tidak dinyalakan."; exit 1; }; done
if have IDX_EDGE_API_KEY; then $H config set mcp_servers.idx-edge.enabled true >/dev/null && echo "MCP arjum (idx-edge): aktif"; fi
sudo systemctl enable --now "$UNIT" >/dev/null 2>&1; sudo systemctl restart "$UNIT"
echo "Menunggu gateway..."; sleep 20
echo "layanan: $(systemctl is-active "$UNIT")"
sudo journalctl -u "$UNIT" -n 15 --no-pager -o cat | sed -E 's/[0-9]{6,}:[A-Za-z0-9_-]{20,}/<token>/g' | cut -c1-200
echo "Sekarang kirim pesan ke bot di Telegram, mis.: status hari ini"
