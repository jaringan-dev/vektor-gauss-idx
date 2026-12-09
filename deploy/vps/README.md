# deploy/vps — Vektor Gauss on the Helipod VPS (https://vektorgauss.biz.id)

The VPS (Helipod VPS B Jakarta, 2 vCPU / 4 GB, Ubuntu 24.04, user `ubuntu`) is the MASTER. IDX blocks every datacenter IP, so the five
IDX requests a day (price, index, disclosure, halts, HSC) go out through the home PC: its Windows Task `VektorGauss-Relay`
(`C:\Users\NUC 11ATKC4\vg-relay\relay.ps1`, weekdays 18:30-21:00, from `relay.conf` on the PC) opens `ssh -R 127.0.0.1:1080` to this VPS and the VPS uses
`VG_IDX_PROXY=socks5h://127.0.0.1:1080`. The feed (arjum), KSEI, Telegram and GitHub are reached directly.

| File | What |
|---|---|
| `vg-web.service` | the dashboard (`scripts/serve.sh`) on 127.0.0.1:8787; refuses to start without a `VG_WEB_PASSWORD` of 12+ characters; with `VG_WEB_PUBLIC=0` the public site is open and the superadmin signs in at `/login` (optional `VG_WEB_SECRET` signs the cookie) |
| `Caddyfile` | HTTPS for vektorgauss.biz.id -> 127.0.0.1:8787 (Let's Encrypt, HSTS) |
| `crontab` | production schedule (EOD 18:45, status 08:00, recorder 08:55 Mon-Fri, K7 00:10), `CRON_TZ=Asia/Jakarta` |
| `crontab.shadow` | rehearsal schedule: `VG_EOD_MODE=shadow eod.sh` 19:25 into `vektorgauss_shadow` |

Scripts (run from the PC unless noted)
- `scripts/provision_vps.sh ubuntu@HOST [-i KEY] [--cron prod|shadow|none] [--harden]` — idempotent server setup.
- `scripts/sync_replica.sh [--code-only] [--db NAME]` — code + `data/` + database from the PC (seed, shadow refresh, final cutover sync).
- `scripts/compare_shadow.sh [DAYS]` — master vs shadow; exit 0 = identical.
- `scripts/eod.sh` knobs: `VG_EOD_MODE=shadow`, `VG_ENV_FILE`, `VG_RELAY_WAIT_MINUTES`, `VG_EOD_RERUN_FOR`.
- Relay down: `scripts/relay_check.sh` warns at 18:35; `scripts/eod_retry.sh` runs the EOD again when the relay connects (19:00-22:59 or
  00:30-06:59). After a change to `deploy/vps/crontab`, install it on the VPS with `crontab deploy/vps/crontab`.

`.env` on the VPS (never in git; copy over ssh, not chat): `VG_DATABASE_URL`, `VG_ARTIFACT_DIR`, `VG_FEED_BASE_URL`, `VG_FEED_API_KEY`,
`VG_WEB_HOST=127.0.0.1`, `VG_WEB_USER`, `VG_WEB_PASSWORD`, `VG_IDX_PROXY=socks5h://127.0.0.1:1080`, `VG_HOST_DRIVE=/`,
`VG_REPLICA_SSH=` (empty on the master), `VG_FORWARD_SINCE`, `VG_WATCHLIST`, `VG_HOLDINGS`, and at cutover `VG_TELEGRAM_*` and the
healthcheck URLs. `.env.shadow` = the same with `VG_DATABASE_URL=.../vektorgauss_shadow` and no Telegram/healthcheck.

Cutover and rollback: `RENCANA-MIGRASI-VPS.md` (revision 4) and `CHECKPOINT.md`.
