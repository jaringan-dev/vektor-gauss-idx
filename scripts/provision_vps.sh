#!/usr/bin/env bash
# Provision an Ubuntu 24.04 VPS for Vektor Gauss. IDEMPOTENT: safe to run again; it only changes what differs.
# Run from the PC (needs ssh access as a user with passwordless sudo, e.g. Helipod's `ubuntu`):
#
#   bash scripts/provision_vps.sh ubuntu@<VPS-IP> -i ~/.ssh/helipod_ed25519 [--cron prod|shadow|none] [--harden]
#
#   --cron prod|shadow  install deploy/vps/crontab (production) or crontab.shadow (rehearsal) for the ssh user; default none
#   --harden            SSH key-only (no password, no root login). Refuses when the user has no authorized_keys. Do it LAST, after you
#                       have confirmed a key login works, so a mistake cannot lock you out.
#
# What it sets up: timezone Asia/Jakarta, 4 GB swap, packages (python3-venv, postgresql 16, caddy, ufw, fail2ban, gnupg, rsync, gh,
# unattended-upgrades), Postgres tuning for a 4 GB box, role `vg` + database `vektorgauss`, ufw (22/80/443), fail2ban, automatic
# security updates, logrotate for ~/*.log, and the systemd/Caddy units from deploy/vps/ when the repo is already on the server.
# It does NOT touch .env, the data, or the database contents (scripts/sync_replica.sh does that).
set -u
TARGET=""; KEY=""; CRON=none; HARDEN=0
while [ $# -gt 0 ]; do
  case "$1" in
    -i) KEY="${2:?-i needs a key file}"; shift ;;
    --cron) CRON="${2:?--cron needs prod|shadow|none}"; shift ;;
    --harden) HARDEN=1 ;;
    -*) echo "unknown option $1"; exit 2 ;;
    *) TARGET="$1" ;;
  esac
  shift
done
[ -n "$TARGET" ] || { sed -n 2,12p "$0"; exit 2; }
case "$CRON" in prod|shadow|none) ;; *) echo "--cron must be prod, shadow or none"; exit 2 ;; esac

SSH=(ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30)
[ -n "$KEY" ] && SSH+=(-i "$KEY" -o IdentitiesOnly=yes)
SSH+=("$TARGET")

read -r -d '' REMOTE <<'EOS'
set -u
CRON="$1"; HARDEN="$2"
U="${SUDO_USER:-ubuntu}"; H="/home/$U"; REPO="$H/vektor-gauss"
export DEBIAN_FRONTEND=noninteractive
say() { echo "[provision] $*"; }

say "timezone"
[ "$(timedatectl show -p Timezone --value)" = Asia/Jakarta ] || timedatectl set-timezone Asia/Jakarta

say "swap"
if ! swapon --show --noheadings | grep -q .; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
echo 'vm.swappiness=20' > /etc/sysctl.d/99-vg.conf; sysctl -q -p /etc/sysctl.d/99-vg.conf >/dev/null

say "packages"
apt-get update -qq
apt-get install -y -qq python3-venv python3-pip postgresql postgresql-contrib caddy ufw fail2ban gnupg curl rsync unattended-upgrades logrotate >/dev/null
if ! command -v gh >/dev/null; then
  install -d -m 755 /etc/apt/keyrings
  curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list
  apt-get update -qq && apt-get install -y -qq gh >/dev/null
fi

say "postgres tuning (4 GB box)"
PGCONF=$(ls -d /etc/postgresql/*/main/conf.d 2>/dev/null | head -1)
if [ -n "$PGCONF" ]; then
  cat > /tmp/vg.conf <<'PG'
# Vektor Gauss on a 4 GB VPS (default 128 MB shared_buffers is too small for a ~8 GB database; research needs work_mem headroom)
shared_buffers = 512MB
effective_cache_size = 2GB
work_mem = 16MB
maintenance_work_mem = 256MB
max_connections = 40
PG
  cmp -s /tmp/vg.conf "$PGCONF/vg.conf" || { install -m 644 /tmp/vg.conf "$PGCONF/vg.conf"; systemctl restart postgresql; say "postgres restarted with new settings"; }
fi

say "database role + db"
if [ "$(sudo -u postgres psql -qtAX -c "select 1 from pg_roles where rolname='vg'")" != 1 ]; then
  PW=$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24)
  sudo -u postgres psql -qX -c "create role vg login password '$PW'"
  ( umask 077; echo "$PW" > "$H/.vg_dbpass" ); chown "$U:$U" "$H/.vg_dbpass"
  say "role vg created (password in $H/.vg_dbpass)"
fi
[ "$(sudo -u postgres psql -qtAX -c "select 1 from pg_database where datname='vektorgauss'")" = 1 ] || sudo -u postgres createdb -O vg vektorgauss

say "read-only role vg_ro (the chat agent's SQL tool, src/vg/opsmcp.py)"
if [ "$(sudo -u postgres psql -qtAX -c "select 1 from pg_roles where rolname='vg_ro'")" != 1 ]; then
  PW=$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24)
  sudo -u postgres psql -qX -c "create role vg_ro login password '$PW'"
  ( umask 077; echo "$PW" > "$H/.vg_ro_dbpass" ); chown "$U:$U" "$H/.vg_ro_dbpass"
  say "role vg_ro created (password in $H/.vg_ro_dbpass; put it in .env as VG_OPS_RO_DATABASE_URL)"
fi
# SELECT only, on today's tables and on every table `vg` creates later; read-only transactions and a 15 s limit even if a caller forgets.
sudo -u postgres psql -qX -d vektorgauss <<'SQL'
GRANT CONNECT ON DATABASE vektorgauss TO vg_ro;
GRANT USAGE ON SCHEMA public TO vg_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO vg_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE vg IN SCHEMA public GRANT SELECT ON TABLES TO vg_ro;
ALTER ROLE vg_ro SET default_transaction_read_only = on;
ALTER ROLE vg_ro SET statement_timeout = '15s';
SQL
# temp_file_limit + no TEMP for PUBLIC (audit stage 3, 21 Nov 2026); the file explains why.
if [ -f "$REPO/db/vg_ro_hardening.sql" ]; then
  sudo -u postgres psql -qX -d vektorgauss -v ON_ERROR_STOP=1 < "$REPO/db/vg_ro_hardening.sql"     # stdin: postgres may not read $H
fi

say "firewall + fail2ban + auto security updates"
ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null
systemctl enable --now fail2ban >/dev/null 2>&1
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades

say "logrotate for ~/*.log"
cat > /etc/logrotate.d/vektorgauss <<LR
$H/*.log {
    weekly
    rotate 8
    compress
    missingok
    notifempty
    copytruncate
    su $U $U
}
LR

say "systemd + caddy units (when the repo is already here)"
if [ -f "$REPO/deploy/vps/vg-web.service" ]; then
  cmp -s "$REPO/deploy/vps/vg-web.service" /etc/systemd/system/vg-web.service || { install -m 644 "$REPO/deploy/vps/vg-web.service" /etc/systemd/system/vg-web.service; systemctl daemon-reload; }
  systemctl enable vg-web >/dev/null 2>&1
fi
if [ -f "$REPO/deploy/vps/Caddyfile" ]; then
  cmp -s "$REPO/deploy/vps/Caddyfile" /etc/caddy/Caddyfile || { install -m 644 "$REPO/deploy/vps/Caddyfile" /etc/caddy/Caddyfile; systemctl reload caddy || systemctl restart caddy; }
fi

case "$CRON" in
  prod)   [ -f "$REPO/deploy/vps/crontab" ] && crontab -u "$U" "$REPO/deploy/vps/crontab" && say "production crontab installed for $U" ;;
  shadow) [ -f "$REPO/deploy/vps/crontab.shadow" ] && crontab -u "$U" "$REPO/deploy/vps/crontab.shadow" && say "SHADOW crontab installed for $U" ;;
esac

if [ "$HARDEN" = 1 ]; then
  [ -s "$H/.ssh/authorized_keys" ] || { say "REFUSED --harden: $H/.ssh/authorized_keys is empty (you would be locked out)"; exit 1; }
  # 00- sorts before cloud-init's 50-cloud-init.conf: for sshd the FIRST value of a keyword wins.
  printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' > /etc/ssh/sshd_config.d/00-vg-hardening.conf
  sshd -t && systemctl reload ssh && say "ssh: key-only, no root login"
fi

echo "---- summary"
echo "tz      : $(timedatectl show -p Timezone --value)"
echo "swap    : $(swapon --show --noheadings | awk '{print $1" "$3}' | tr '\n' ' ')"
echo "postgres: $(sudo -u postgres psql -qtAX -c 'show server_version' ) shared_buffers=$(sudo -u postgres psql -qtAX -c 'show shared_buffers')"
echo "ufw     : $(ufw status | head -1)"
echo "fail2ban: $(systemctl is-active fail2ban)"
echo "ssh pw  : $(sshd -T 2>/dev/null | grep -i '^passwordauthentication')"
echo "cron    : $(crontab -u "$U" -l 2>/dev/null | grep -vc '^#\|^$') active line(s)"
echo "caddy   : $(systemctl is-active caddy)   vg-web: $(systemctl is-active vg-web)"
EOS

printf '%s\n' "$REMOTE" | "${SSH[@]}" "sudo bash -s -- $CRON $HARDEN"
