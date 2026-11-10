#!/usr/bin/env bash
# Mirror the PC (the MASTER: it collects, computes and alerts) to the read-only VPS replica that serves the public dashboard
# (https://vektorgauss.biz.id, deploy/vps/). The replica never collects anything; everything it shows comes from here.
#
#   bash scripts/sync_replica.sh              code + raw archive + database (eod.sh runs this after "done" when VG_REPLICA_SSH is set)
#   bash scripts/sync_replica.sh --code-only  code only + dashboard restart: a template edit shows on the VPS in seconds
#
#   VG_REPLICA_SSH   user@host of the replica (unset = do nothing)     VG_REPLICA_KEY  ssh key (default ~/.ssh/vg_helipod)
#   VG_REPLICA_DIR   checkout on the replica (default vektor-gauss)
#
# Code: the PC's WORKING TREE (src/, scripts/, deploy/, pyproject.toml), committed or not, so the replica shows exactly what the
# PC runs. Database: pg_dump here -> restore into a fresh database there -> swap names -> restart the dashboard; a failed restore
# leaves the old copy serving. The dump stays at ~/vg_replica.dump: also the newest local backup. Upload ~1 GB, ~15-20 min.
set -u
. "$(dirname "${BASH_SOURCE[0]}")/_detach.sh"   # survive a closed window when run by hand (inside eod.sh it is already detached)
VG_HOME="${VG_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$VG_HOME" || { echo "VG_HOME not found: $VG_HOME"; exit 1; }
[ -f .env ] && { set -a; . ./.env; set +a; }

log() { echo "$(date '+%F %T') replica: $*"; }
[ -n "${VG_REPLICA_SSH:-}" ] || { log "VG_REPLICA_SSH not set - nothing to sync"; exit 0; }
KEY="${VG_REPLICA_KEY:-$HOME/.ssh/vg_helipod}"
DIR="${VG_REPLICA_DIR:-vektor-gauss}"
SSH="ssh -i $KEY -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20 -o ServerAliveInterval=30"
DUMP="$HOME/vg_replica.dump"
START=$(date +%s)

# 1. Code. --delete only inside the copied folders, so the replica's .env, .venv and data/ are never touched.
log "code -> $VG_REPLICA_SSH:$DIR"
rsync -a --delete --exclude '__pycache__' --exclude '*.egg-info' -e "$SSH" \
  src scripts deploy pyproject.toml "$VG_REPLICA_SSH:$DIR/" || { log "FAILED: code rsync"; exit 1; }
$SSH "$VG_REPLICA_SSH" "cd $DIR && { sha1sum pyproject.toml | cmp -s - .pyproject.sha1 || { .venv/bin/pip -q install -e '.[web]' && sha1sum pyproject.toml > .pyproject.sha1 && echo 'replica: dependencies reinstalled'; }; }" \
  || { log "FAILED: dependency check on the replica"; exit 1; }

if [ "${1:-}" != "--code-only" ]; then
  # 2. Raw archive (incremental: only new files travel).
  log "data/ archive"
  rsync -a -e "$SSH" data/ "$VG_REPLICA_SSH:$DIR/data/" || log "WARN: data/ rsync failed (the database still syncs)"

  # 3. Database.
  log "pg_dump"
  pg_dump -Fc -Z6 -d "$VG_DATABASE_URL" -f "$DUMP.tmp" && mv "$DUMP.tmp" "$DUMP" || { log "FAILED: pg_dump"; exit 1; }
  log "dump $(du -h "$DUMP" | cut -f1) -> replica"
  scp -q -i "$KEY" -o BatchMode=yes -o IdentitiesOnly=yes "$DUMP" "$VG_REPLICA_SSH:vg_replica.dump" || { log "FAILED: upload"; exit 1; }
  $SSH "$VG_REPLICA_SSH" 'bash -s' <<'REMOTE' || { log "FAILED: restore/swap on the replica (the previous copy keeps serving)"; exit 1; }
set -u
pg() { sudo -u postgres psql -qtAX -c "$1"; }
sudo install -m 644 -o postgres ~/vg_replica.dump /tmp/vg_replica.dump
sudo -u postgres dropdb --if-exists vektorgauss_new
sudo -u postgres createdb -O vg vektorgauss_new
sudo -u postgres pg_restore -j 2 --no-owner --role=vg -d vektorgauss_new /tmp/vg_replica.dump || { echo "replica: pg_restore failed"; exit 1; }
rows=$(sudo -u postgres psql -d vektorgauss_new -qtAX -c "select count(*) from price_bars")
[ "${rows:-0}" -gt 0 ] || { echo "replica: restored copy has no price_bars - not swapping"; exit 1; }
sudo systemctl stop vg-web
pg "select pg_terminate_backend(pid) from pg_stat_activity where datname in ('vektorgauss','vektorgauss_new') and pid <> pg_backend_pid()" >/dev/null
pg "alter database vektorgauss rename to vektorgauss_old"
pg "alter database vektorgauss_new rename to vektorgauss"
sudo systemctl start vg-web
sudo -u postgres dropdb vektorgauss_old
sudo rm -f /tmp/vg_replica.dump; rm -f ~/vg_replica.dump
echo "replica: database swapped ($rows price bars)"
REMOTE
else
  $SSH "$VG_REPLICA_SSH" "sudo systemctl restart vg-web" || { log "FAILED: dashboard restart"; exit 1; }
fi

log "done in $(( $(date +%s) - START ))s"
