"""scripts/pull_backup.sh: behaviour with a fake ssh (VG_PULL_SSH_CMD) and a throwaway gpg key; nothing touches the VPS."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "pull_backup.sh"
pytestmark = pytest.mark.skipif(not (shutil.which("gpg") and shutil.which("pg_dump")), reason="gpg/pg_dump needed")


def _run(tmp_path, ssh_cmd, **extra):
    key = tmp_path / "backup.key"
    key.write_text("test-passphrase")
    out = tmp_path / "out"
    env = {**os.environ, "VG_PULL_DIR": str(out), "VG_BACKUP_KEY_FILE": str(key), "VG_PULL_SSH_CMD": ssh_cmd,
           "VG_PULL_MIN_FREE_GB": "0", "VG_PULL_CLOCK": "7 1200", "GNUPGHOME": str(tmp_path / "gnupg"), **extra}
    (tmp_path / "gnupg").mkdir(mode=0o700)
    p = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)
    return p, out


def test_failing_ssh_leaves_no_file_and_exits_nonzero(tmp_path):
    p, out = _run(tmp_path, "echo partial; exit 3")
    assert p.returncode != 0
    assert list(out.glob("*")) == []


def test_garbage_that_is_not_a_dump_is_rejected_and_removed(tmp_path):
    p, out = _run(tmp_path, "echo not a pg_dump archive")
    assert p.returncode != 0
    assert list(out.glob("*")) == []


def test_a_real_dump_is_encrypted_and_kept(tmp_path):
    if not shutil.which("pg_restore"):
        pytest.skip("pg_restore needed")
    dump = tmp_path / "real.dump"
    r = subprocess.run(["pg_dump", "-Fc", "--schema-only", "-f", str(dump), "postgres"], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("no local Postgres to make a sample dump")
    p, out = _run(tmp_path, f"cat {dump}")
    assert p.returncode == 0, p.stderr
    files = list(out.glob("vg_*.dump.gpg"))
    assert len(files) == 1 and files[0].read_bytes()[:4] != b"PGDM"      # encrypted, not the raw archive


def test_market_hours_are_refused_without_force(tmp_path):
    p, out = _run(tmp_path, "true", VG_PULL_CLOCK="2 1000")
    assert p.returncode == 4 and list(out.glob("*")) == []


def test_eod_window_is_refused_without_force(tmp_path):
    p, _ = _run(tmp_path, "true", VG_PULL_CLOCK="3 1900")
    assert p.returncode == 4


def test_missing_key_is_refused(tmp_path):
    env = {**os.environ, "VG_PULL_DIR": str(tmp_path / "o"), "VG_BACKUP_KEY_FILE": str(tmp_path / "nokey")}
    assert subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True).returncode == 2
