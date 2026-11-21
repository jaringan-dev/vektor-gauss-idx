"""scripts/restore_check.sh space guard: measured on every host (the VPS has no /mnt/c, so it used to be skipped there), 1x the live DB on a
plain disk, 2x on a WSL host drive, and a loud skip (exit 3, run_log 'skipped') when the room is not there. Then the raw-archive hash
sample: one line per path, passing when the file matches any sha recorded for that path. psql, pg_restore and df are fakes."""

import hashlib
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
    env.update(PATH=f"{bindir}:{env['PATH']}", VG_HOME=str(home), VG_DATABASE_URL="postgresql://x@localhost/vektorgauss",
               VG_RESTORE_CLOCK="6 1200", VG_RESTORE_LOG=str(tmp_path / "restore_check.log"))     # a Saturday: outside the market hours
    if host:
        env["VG_HOST_DRIVE"] = host
    if copies:
        env["VG_RESTORE_DB_COPIES"] = str(copies)
    p = subprocess.run(["bash", str(ROOT / "scripts" / "restore_check.sh"), str(tmp_path / "x.dump")],
                       env=env, capture_output=True, text=True, timeout=30, check=False)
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



def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _run_full(tmp_path, sample_rows, files, *, counts=None, dump_name=None, extra_env=None, argv=None):
    """A run that gets past the restore: every table count equal, `sample_rows` = the path|sha,sha lines of the hash sample,
    `files` = {relative path: bytes} on disk under VG_HOME."""
    bindir, home = tmp_path / "bin", tmp_path / "home"
    bindir.mkdir()
    home.mkdir()
    for rel, b in files.items():
        (home / rel).parent.mkdir(parents=True, exist_ok=True)
        (home / rel).write_bytes(b)
    (tmp_path / "sample.txt").write_text("".join(f"{r}\n" for r in sample_rows))
    (bindir / "psql").write_text(
        "#!/usr/bin/env bash\n"
        'case "$*" in\n'
        f"  *pg_database_size*) echo {GB} ;;\n"
        f'  *string_agg*) cat "{tmp_path / "sample.txt"}" ;;\n'
        '  *"HAVING count(DISTINCT sha256)"*) echo 842 ;;\n'
        f'  *"count(*) FROM"*) echo "$*" >> "{tmp_path / "counts.log"}"; echo 100 ;;\n'
        "esac\nexit 0\n")
    if counts is not None:
        (tmp_path / f"{dump_name or 'x.dump'}.counts").write_text("".join(f"{t} {b} {a}\n" for t, (b, a) in counts.items()))
    (bindir / "pg_restore").write_text("#!/usr/bin/env bash\nexit 0\n")
    (bindir / "df").write_text(
        "#!/usr/bin/env bash\n"
        'echo "Filesystem 1024-blocks Used Available Capacity Mounted"\n'
        f'echo "/dev/x 99999999 1 {50 * 1024 * 1024} 1% $3"\n')
    for f in ("psql", "pg_restore", "df"):
        (bindir / f).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("VG_")}
    env.update(PATH=f"{bindir}:{env['PATH']}", VG_HOME=str(home), VG_DATABASE_URL="postgresql://x@localhost/vektorgauss",
               VG_HOST_DRIVE="/", VG_RESTORE_CLOCK="6 1200", VG_RESTORE_LOG=str(tmp_path / "restore_check.log"))
    env.update(extra_env or {})
    return subprocess.run(["bash", str(ROOT / "scripts" / "restore_check.sh"), *(argv or [str(tmp_path / (dump_name or "x.dump"))])],
                          env=env, capture_output=True, text=True, timeout=30, check=False)


def test_a_path_rewritten_before_20_nov_passes_when_the_file_matches_one_of_its_recorded_shas(tmp_path):
    """Restore test 20 Nov 2026 failed on data/artifacts/vektorgauss/RANS.json: 43 rows for one path, only the last bytes on disk."""
    rows = [f"data/artifacts/vektorgauss/RANS.json|{_sha(b'older')},{_sha(b'latest')}",
            f"data/artifacts/x/2026-11-20/ab.json|{_sha(b'only')}"]
    p = _run_full(tmp_path, rows, {"data/artifacts/vektorgauss/RANS.json": b"latest", "data/artifacts/x/2026-11-20/ab.json": b"only"})
    assert "2 checked, 0 bad" in p.stdout and "RESTORE CHECK OK" in p.stdout and p.returncode == 0
    assert "not a backup fault): 842" in p.stdout


def test_a_file_matching_none_of_its_shas_or_missing_still_fails(tmp_path):
    rows = [f"data/artifacts/a/1/x.json|{_sha(b'recorded')}", "data/artifacts/b/1/gone.json|00"]
    p = _run_full(tmp_path, rows, {"data/artifacts/a/1/x.json": b"tampered"})
    assert "CHANGED data/artifacts/a/1/x.json" in p.stdout and "MISSING data/artifacts/b/1/gone.json" in p.stdout
    assert "2 of 2 raw files missing/changed" in p.stdout and p.returncode == 1


def test_a_recorder_tape_is_never_hash_checked(tmp_path):
    rows = [f"data/artifacts/ws_trades/2026-11-20/t.jsonl.gz|{_sha(b'at close')}"]
    p = _run_full(tmp_path, rows, {"data/artifacts/ws_trades/2026-11-20/t.jsonl.gz": b"appended later"})
    assert "1 checked, 0 bad" in p.stdout and p.returncode == 0


# ---- 21 Nov 2026 (audit stage 3 #2): counts at dump time, market hours, a log that can be read --------------------------------------

def test_market_hours_skip_loudly_and_a_weekend_or_the_evening_runs(tmp_path):
    for clock, skipped in (("3 1000", True), ("1 0700", True), ("5 0659", False), ("5 1645", False), ("6 1000", False)):
        d = tmp_path / clock.replace(" ", "_")
        d.mkdir()
        p = _run_full(d, [], {}, extra_env={"VG_RESTORE_CLOCK": clock})
        assert (p.returncode == 4 and "skipped: market hours" in p.stdout) is skipped, (clock, p.stdout)


def test_force_overrides_the_market_hours(tmp_path):
    p = _run_full(tmp_path, [], {}, extra_env={"VG_RESTORE_CLOCK": "2 1100", "VG_RESTORE_FORCE": "1"})
    assert p.returncode == 0 and "RESTORE CHECK OK" in p.stdout


def test_with_a_counts_file_the_restored_rows_are_judged_against_the_dump_time_counts(tmp_path):
    # live trade_flow_1m has grown far beyond the dump (the 20 Nov failure: 903,673 restored vs 988,825 live); the fake restores 100
    p = _run_full(tmp_path, [], {}, counts={"trade_flow_1m": (99, 100), "price_bars": (100, 100)})
    assert "rows at dump time" in p.stdout and p.returncode == 0, p.stdout
    (tmp_path / "b").mkdir()
    p2 = _run_full(tmp_path / "b", [], {}, counts={"trade_flow_1m": (120, 130)})      # fewer rows than existed when the dump began
    assert p2.returncode == 1 and "trade_flow_1m 100/120..130" in p2.stdout


def test_without_counts_both_sides_are_cut_at_the_dump_day(tmp_path):
    p = _run_full(tmp_path, [], {}, dump_name="vg_2026-11-20.dump")
    log = (tmp_path / "counts.log").read_text()
    assert "days before 2026-11-20 only" in p.stdout and p.returncode == 0
    assert "count(*) FROM trade_flow_1m WHERE session_date < DATE '2026-11-20'" in log
    assert "count(*) FROM ownership_monthly WHERE month_end < DATE '2026-11-20'" in log
    assert "count(*) FROM raw_artifacts WHERE logical_date < DATE '2026-11-20'" in log


def test_the_output_is_kept_in_a_log_file(tmp_path):
    _run_full(tmp_path, [], {})
    assert "RESTORE CHECK OK" in (tmp_path / "restore_check.log").read_text()


def test_count_tables_writes_one_line_per_checked_table(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "psql").write_text("#!/usr/bin/env bash\necho 7\n")
    (bindir / "psql").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("VG_")}
    env.update(PATH=f"{bindir}:{env['PATH']}", VG_HOME=str(tmp_path), VG_DATABASE_URL="postgresql://x@localhost/vektorgauss")
    out = tmp_path / "c.txt"
    p = subprocess.run(["bash", str(ROOT / "scripts" / "restore_check.sh"), "--count-tables", str(out)], env=env,
                       capture_output=True, text=True, timeout=30, check=False)
    assert p.returncode == 0
    lines = out.read_text().split("\n")
    assert "trade_flow_1m 7" in lines and "price_bars 7" in lines and len([x for x in lines if x]) == 10


def test_pending_checks_the_parked_dump_then_removes_it_and_marks_the_month(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "restore_pending.dump.gpg").write_bytes(b"x")
    (state / "restore_pending.dump.gpg.counts").write_text("price_bars 100 100\n")
    p = _run_full(tmp_path, [], {}, argv=["--pending"], extra_env={"VG_STATE_DIR": str(state)})
    assert "rows at dump time" in p.stdout, p.stdout
    assert not (state / "restore_pending.dump.gpg").exists() and not (state / "restore_pending.dump.gpg.counts").exists()
    assert p.returncode == 0 and len((state / "restore_check_last").read_text().strip()) == 7     # YYYY-MM


def test_pending_without_a_parked_dump_is_a_quiet_no_op(tmp_path):
    p = _run_full(tmp_path, [], {}, argv=["--pending"], extra_env={"VG_STATE_DIR": str(tmp_path / "none")})
    assert p.returncode == 0 and "nothing to check" in p.stdout


def test_backup_counts_rows_around_the_dump_and_parks_it_in_market_hours():
    sh = (ROOT / "scripts" / "backup.sh").read_text(encoding="utf-8")
    i_before, i_dump, i_after = (sh.index("--count-tables \"$WORKDIR/before_"), sh.index("pg_dump -Fc"), sh.index("--count-tables \"$WORKDIR/after_"))
    assert i_before < i_dump < i_after and '> "$DUMP.counts"' in sh
    assert 'restore_pending.dump.gpg' in sh and 'restore_check.sh" --pending' in (ROOT / "scripts" / "weekly.sh").read_text(encoding="utf-8")


def test_the_password_never_appears_in_a_command_line_and_the_restore_margin_is_its_own(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "psql.log"
    (bindir / "psql").write_text(
        "#!/usr/bin/env bash\n"
        f'echo "ARGS $* PGPASSWORD=${{PGPASSWORD:-}}" >> "{log}"\n'
        f'case "$*" in *pg_database_size*) echo {9 * GB} ;; esac\nexit 0\n')
    (bindir / "df").write_text(
        "#!/usr/bin/env bash\n"
        'echo "Filesystem 1024-blocks Used Available Capacity Mounted"\n'
        f'echo "/dev/x 99999999 1 {16 * 1024 * 1024} 1% $3"\n')
    for f in ("psql", "df"):
        (bindir / f).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("VG_")}
    env.update(PATH=f"{bindir}:{env['PATH']}", VG_HOME=str(tmp_path), VG_HOST_DRIVE="/", VG_RESTORE_CLOCK="6 1200",
               VG_RESTORE_LOG=str(tmp_path / "r.log"), VG_DATABASE_URL="postgresql://vg:s3cretPW99@localhost:5432/vektorgauss",
               VG_HOST_MIN_FREE_GB="8", VG_RESTORE_MIN_FREE_GB="5")                 # 16 GB free: 9 + 8 would skip, 9 + 5 goes on
    p = subprocess.run(["bash", str(ROOT / "scripts" / "restore_check.sh"), str(tmp_path / "x.dump")], env=env,
                       capture_output=True, text=True, timeout=30, check=False)
    assert "needs ~14 GB" in p.stdout and "-- restore" in p.stdout
    text = log.read_text()
    calls = text.count("ARGS ")
    assert calls >= 2 and text.count("PGPASSWORD=s3cretPW99") == calls     # every call gets the password in its environment ...
    assert text.count("s3cretPW99") == calls                                # ... and nowhere else (never an argument)
    assert "postgresql://vg@localhost:5432/vektorgauss" in text


def test_backup_hands_the_password_over_the_same_way_and_checks_every_backup():
    sh = (ROOT / "scripts" / "backup.sh").read_text(encoding="utf-8")
    assert 'export PGPASSWORD="${BASH_REMATCH[2]}"' in sh
    assert '"$(cat "$CHECKED" 2>/dev/null)" != "$month"' not in sh             # no longer only the first backup of the month
    assert "3|4)" in sh                                                          # a space skip is parked for Sunday too
    weekly = (ROOT / "scripts" / "weekly.sh").read_text(encoding="utf-8")
    assert 'export VG_RESTORE_MIN_FREE_GB="${VG_RESTORE_MIN_FREE_GB:-5}"' in weekly
    assert weekly.index("export VG_RESTORE_MIN_FREE_GB") < weekly.index("backup.sh\" --if-due") < weekly.index("restore_check.sh\" --pending")
