"""scripts/pull_weekly.sh: due logic, failure handling and pruning, with fake pull/rsync commands (nothing touches the VPS)."""

import datetime
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "pull_weekly.sh"


def _setup(tmp_path, pull_body="exit 0", rsync="true", last_ok_days=None, dumps=()):
    out, arch, state = tmp_path / "out", tmp_path / "arch", tmp_path / "state"
    for d in (out, arch, state):
        d.mkdir()
    pull = tmp_path / "fake_pull.sh"
    pull.write_text(f"#!/usr/bin/env bash\necho ran >> {tmp_path}/pull_calls\n{pull_body}\n")
    if last_ok_days is not None:
        (state / "pull_last_ok").write_text((datetime.date.today() - datetime.timedelta(days=last_ok_days)).isoformat())
    for name in dumps:
        (out / name).write_text("x")
        (out / (name + ".counts")).write_text("x")
    env = {**os.environ, "VG_PULL_DIR": str(out), "VG_PULL_ARCHIVE_DIR": str(arch), "VG_STATE_DIR": str(state),
           "VG_PULL_SCRIPT": str(pull), "VG_PULL_RSYNC_CMD": rsync, "VG_PULL_SKIP_MOUNT_CHECK": "1"}
    return env, out, state


def _run(env, *args):
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True)


def _calls(tmp_path):
    f = tmp_path / "pull_calls"
    return f.read_text().count("ran") if f.exists() else 0


def test_not_due_does_nothing(tmp_path):
    env, _, _ = _setup(tmp_path, last_ok_days=2)
    p = _run(env, "--if-due")
    assert p.returncode == 0 and _calls(tmp_path) == 0 and "not due" in p.stdout


def test_due_pulls_and_records_the_day(tmp_path):
    env, _, state = _setup(tmp_path, last_ok_days=7)
    p = _run(env, "--if-due")
    assert p.returncode == 0 and _calls(tmp_path) == 1
    assert (state / "pull_last_ok").read_text().strip() == datetime.date.today().isoformat()


def test_a_failed_pull_exits_nonzero_and_keeps_the_old_state(tmp_path):
    env, _, state = _setup(tmp_path, pull_body="exit 1", last_ok_days=7)
    before = (state / "pull_last_ok").read_text()
    assert _run(env, "--if-due").returncode == 1
    assert (state / "pull_last_ok").read_text() == before


def test_market_window_or_no_space_is_a_quiet_retry_tomorrow(tmp_path):
    for rc in (3, 4):
        env, _, state = _setup(tmp_path / f"r{rc}" if (tmp_path / f"r{rc}").mkdir() is None else tmp_path, pull_body=f"exit {rc}", last_ok_days=7)
        before = (state / "pull_last_ok").read_text()
        p = _run(env, "--if-due")
        assert p.returncode == 0 and "deferred" in p.stdout
        assert (state / "pull_last_ok").read_text() == before


def test_a_failed_archive_rsync_fails_the_run_but_keeps_the_dump_and_old_state(tmp_path):
    env, out, state = _setup(tmp_path, rsync="exit 23", last_ok_days=7, dumps=["vg_2026-12-01.dump.gpg"])
    before = (state / "pull_last_ok").read_text()
    assert _run(env, "--if-due").returncode == 1
    assert (out / "vg_2026-12-01.dump.gpg").exists() and (state / "pull_last_ok").read_text() == before


def test_only_the_newest_dumps_are_kept_with_their_counts(tmp_path):
    names = [f"vg_2026-12-0{i}.dump.gpg" for i in range(1, 6)]
    env, out, _ = _setup(tmp_path, dumps=names)
    env["VG_PULL_KEEP"] = "2"
    assert _run(env).returncode == 0
    left = sorted(p.name for p in out.iterdir())
    assert left == [names[3], names[3] + ".counts", names[4], names[4] + ".counts"]


def test_unmounted_target_is_refused(tmp_path):
    env, _, _ = _setup(tmp_path)
    env.pop("VG_PULL_SKIP_MOUNT_CHECK")
    env["VG_PULL_DIR"] = str(tmp_path / "out")          # a plain folder on the system disk: no mountpoint above it but /
    p = _run(env)
    assert p.returncode == 1 and "not on a mounted partition" in p.stdout and _calls(tmp_path) == 0
