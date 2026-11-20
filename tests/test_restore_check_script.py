"""scripts/restore_check.sh space guard: measured on every host (the VPS has no /mnt/c, so it used to be skipped there), 1x the live DB on a
plain disk, 2x on a WSL host drive, and a loud skip (exit 3, run_log 'skipped') when the room is not there. psql and df are fakes."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GB = 1024 * 1024 * 1024

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _run(tmp_path, free_gb, db_gb, host=None, copies=None):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "psql.log"
    (bindir / "psql").write_text(
        "#!/usr/bin/env bash\n"
        f'echo "$*" >> "{log}"\n'
        f'case "$*" in *pg_database_size*) echo {db_gb * GB} ;; *"CREATE DATABASE"*) exit 1 ;; esac\n'
        "exit 0\n")
    (bindir / "df").write_text(
        "#!/usr/bin/env bash\n"
        'echo "Filesystem 1024-blocks Used Available Capacity Mounted"\n'
        f'echo "/dev/x 99999999 1 {free_gb * 1024 * 1024} 1% $3"\n')
    for f in ("psql", "df"):
        (bindir / f).chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("VG_")}
    env.update(PATH=f"{bindir}:{env['PATH']}", VG_HOME=str(home), VG_DATABASE_URL="postgresql://x@localhost/vektorgauss")
    if host:
        env["VG_HOST_DRIVE"] = host
    if copies:
        env["VG_RESTORE_DB_COPIES"] = str(copies)
    p = subprocess.run(["bash", str(ROOT / "scripts" / "restore_check.sh"), str(tmp_path / "x.dump")],
                       env=env, capture_output=True, text=True, timeout=30)
    return p, log.read_text() if log.exists() else ""


def test_a_plain_disk_needs_one_db_plus_the_margin_and_then_goes_on_to_restore(tmp_path):
    p, log = _run(tmp_path, free_gb=20, db_gb=9, host="/")          # 20 >= 9 + 8
    assert "needs ~17 GB" in p.stdout and "-- restore" in p.stdout
    assert p.returncode == 1 and "CREATE DATABASE" in log           # the fake refuses CREATE: the guard let it through


def test_too_little_room_skips_loudly_and_logs_it(tmp_path):
    p, log = _run(tmp_path, free_gb=16, db_gb=9, host="/")
    assert p.returncode == 3 and "RESTORE CHECK skipped: / has 16 GB free, a restore needs ~17 GB" in p.stdout
    assert "restore_check" in log and "skipped" in log and "CREATE DATABASE" not in log


def test_a_wsl_host_drive_needs_two_copies(tmp_path):
    p, _ = _run(tmp_path, free_gb=20, db_gb=9, host="/mnt/c")      # 2 x 9 + 8 = 26 > 20
    assert p.returncode == 3 and "needs ~26 GB" in p.stdout
    (tmp_path / "b").mkdir()
    p2, _ = _run(tmp_path / "b", free_gb=20, db_gb=9, host="/mnt/c", copies=1)
    assert p2.returncode == 1 and "-- restore" in p2.stdout


def test_the_guard_is_never_skipped_for_a_missing_host_drive():
    sh = (ROOT / "scripts" / "restore_check.sh").read_text(encoding="utf-8")
    assert 'else HOST_DIR=/' in sh and 'if [ -d "$HOST_DIR" ]' not in sh
    assert 'else HOST_DIR=/' in (ROOT / "scripts" / "backup.sh").read_text(encoding="utf-8")
