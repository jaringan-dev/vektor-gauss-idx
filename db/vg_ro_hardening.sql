-- Hardening of the chat agent's read-only role (audit stage 3 #1/#5, 21 Nov 2026). Run as the postgres superuser:
--   sudo -u postgres psql -d vektorgauss -v ON_ERROR_STOP=1 -f db/vg_ro_hardening.sql
-- scripts/provision_vps.sh runs it too. Idempotent.
--
-- * temp_file_limit: a 15-second query can still spill gigabytes of sort/hash files to disk (the default is unlimited). The setting is
--   superuser-only, so vg_ro cannot raise it in its own session.
-- * TEMP: every role could create temporary tables through PUBLIC. Only the application role (vg: research.run builds temp tables)
--   keeps it; vg_ro never needs one.
ALTER ROLE vg_ro SET temp_file_limit = '512MB';
REVOKE TEMP ON DATABASE vektorgauss FROM PUBLIC;
GRANT TEMP ON DATABASE vektorgauss TO vg;
