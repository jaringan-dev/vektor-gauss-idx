"""Relay down at 18:45: an early warning (relay_check.sh), an automatic rerun when the relay connects (eod_retry.sh), and a rerun
after midnight that stores nothing under the wrong date (eod.sh). The real scripts run with a stub `vg` and a real local port."""

import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("flock") and shutil.which("pgrep")), reason="needs bash, flock, pgrep")

STUB = """#!/usr/bin/env bash
echo "$*" >> "$CALLS"
case "$1" in
  is-trading-day) exit "${TRADING_RC:-0}" ;;
  idx-price-stored) exit "${STORED_RC:-3}" ;;
esac
exit 0
"""


@pytest.fixture
def box(tmp_path):
    """A throwaway VG_HOME with a stub `vg` first on PATH and a listening port standing in for the relay."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "vg").write_text(STUB)
    (bin_ / "vg").chmod(0o755)
    eod = tmp_path / "fake_eod.sh"
    eod.write_text('echo "ran for=$VG_EOD_RERUN_FOR force=$VG_EOD_FORCE wait=$VG_RELAY_WAIT_MINUTES"\n')
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(50)
    env = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(tmp_path), "VG_HOME": str(tmp_path), "CALLS": str(tmp_path / "calls"),
           "VG_IDX_PROXY": f"socks5h://127.0.0.1:{server.getsockname()[1]}", "VG_LOCK": str(tmp_path / "lock"),
           "VG_EOD_SCRIPT": str(eod), "VG_EOD_LOG": str(tmp_path / "eod.log"), "VG_STATE_DIR": str(tmp_path / "state"),
           "VG_BUSY_PATTERN": "no-such-process-4f1c"}
    yield tmp_path, env, server
    server.close()


def _run(script, env, **over):
    return subprocess.run(["bash", str(SCRIPTS / script)], env={**env, **over}, capture_output=True, text=True, timeout=60)


def _eod_log(tmp):
    return (tmp / "eod.log").read_text() if (tmp / "eod.log").exists() else ""


@pytest.mark.parametrize("now, session", [("2026-12-08 21:00 +0700", "2026-12-08"), ("2026-12-09 00:40 +0700", "2026-12-08"),
                                          ("2026-12-09 06:50 +0700", "2026-12-08")])
def test_reruns_the_session_that_is_missing_its_idx_prices(box, now, session):
    tmp, env, _ = box
    r = _run("eod_retry.sh", env, VG_NOW=now)
    assert r.returncode == 0, r.stderr
    assert _eod_log(tmp).strip() == f"ran for={session} force=1 wait=0"
    assert f"idx-price-stored --date {session}" in (tmp / "calls").read_text()


@pytest.mark.parametrize("now", ["2026-12-08 18:50 +0700", "2026-12-08 23:10 +0700", "2026-12-09 00:10 +0700", "2026-12-09 07:00 +0700",
                                 "2026-12-09 12:00 +0700"])
def test_never_starts_outside_its_hours(box, now):
    tmp, env, _ = box
    assert _run("eod_retry.sh", env, VG_NOW=now).returncode == 0
    assert _eod_log(tmp) == ""


@pytest.mark.parametrize("over", [{"STORED_RC": "0"}, {"STORED_RC": "1"}, {"TRADING_RC": "1"}, {"VG_BUSY_PATTERN": "sleep 47.4711"}])
def test_does_not_rerun_when_there_is_nothing_to_do_or_it_cannot_tell(box, over):
    tmp, env, _ = box
    other = subprocess.Popen(["sleep", "47.4711"])
    try:
        _run("eod_retry.sh", env, VG_NOW="2026-12-08 21:00 +0700", **over)
    finally:
        other.kill()
        other.wait()
    assert _eod_log(tmp) == ""


def test_does_not_rerun_while_the_relay_is_down_or_the_eod_holds_its_lock(box):
    tmp, env, server = box
    holder = subprocess.Popen(["flock", env["VG_LOCK"], "bash", "-c", "echo held; exec sleep 30"], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        _run("eod_retry.sh", env, VG_NOW="2026-12-08 21:00 +0700")
        assert _eod_log(tmp) == ""
    finally:
        holder.kill()
        holder.wait()
    server.close()
    _run("eod_retry.sh", env, VG_NOW="2026-12-08 21:00 +0700")
    assert _eod_log(tmp) == ""


def test_leaves_a_line_in_its_log_once_an_hour_while_the_relay_stays_down(box):
    tmp, env, server = box
    server.close()
    first = _run("eod_retry.sh", env, VG_NOW="2026-12-08 21:00 +0700")
    assert "relay still down: 2026-12-08 has no IDX prices" in first.stdout
    assert _run("eod_retry.sh", env, VG_NOW="2026-12-08 21:10 +0700").stdout == ""
    assert "relay still down" in _run("eod_retry.sh", env, VG_NOW="2026-12-09 01:00 +0700").stdout
    assert _eod_log(tmp) == ""
    assert _run("eod_retry.sh", env, VG_NOW="2026-12-08 21:00 +0700", STORED_RC="0").stdout == ""   # nothing missing: stays silent


def test_after_the_rerun_hours_it_only_reports_the_missing_session_once_and_never_runs_it(box):
    tmp, env, _ = box
    for now in ("2026-12-09 07:00 +0700", "2026-12-09 12:00 +0700", "2026-12-09 18:20 +0700"):
        r = _run("eod_retry.sh", env, VG_NOW=now)
        assert r.returncode == 0, r.stderr
        assert _eod_log(tmp) == ""                                                      # no EOD rerun: the forward-test signals were frozen at 08:00
    first = _run("eod_retry.sh", env, VG_NOW="2026-12-10 07:30 +0700")
    assert "2026-12-09 has no IDX prices and the rerun hours are over: not running" in first.stdout
    assert _run("eod_retry.sh", env, VG_NOW="2026-12-10 07:40 +0700").stdout == ""      # once per session
    assert (tmp / "state" / "eod-retry-late-2026-12-09").exists()


def test_after_the_rerun_hours_a_dead_relay_or_stored_prices_stay_silent(box):
    tmp, env, server = box
    assert _run("eod_retry.sh", env, VG_NOW="2026-12-09 12:00 +0700", STORED_RC="0").stdout == ""
    server.close()
    assert _run("eod_retry.sh", env, VG_NOW="2026-12-09 12:00 +0700").stdout == ""


def test_gives_up_after_two_attempts_for_one_session(box):
    tmp, env, _ = box
    for minute in ("00", "10", "20", "30"):
        _run("eod_retry.sh", env, VG_NOW=f"2026-12-08 21:{minute} +0700")
    assert _eod_log(tmp).count("ran for=") == 2


def test_relay_check_warns_only_when_the_relay_is_down_on_a_trading_day(box):
    _, env, server = box
    assert "relay up" in _run("relay_check.sh", env).stdout
    server.close()
    assert "relay DOWN" in _run("relay_check.sh", env).stdout
    assert _run("relay_check.sh", env, TRADING_RC="1").stdout == ""


def _run_real_eod(tmp, env, **over):
    calls = tmp / "calls"
    calls.unlink(missing_ok=True)
    e = {**env, "VG_EOD_FORCE": "1", "VG_IDX_PROXY": "", "VG_HEALTHCHECK_URL": "", **over}
    r = subprocess.run(["bash", str(SCRIPTS / "eod.sh")], env=e, capture_output=True, text=True, timeout=60)
    assert "----- done" in r.stdout, r.stdout + r.stderr
    return [ln.split()[0] for ln in calls.read_text().splitlines()]


def test_a_rerun_of_an_earlier_day_does_not_collect_what_is_stored_under_todays_date(box):
    tmp, env, _ = box
    dated_today = {"collect-market-cap", "collect-movers", "collect-screener"}
    assert dated_today <= set(_run_real_eod(tmp, env))
    again = _run_real_eod(tmp, env, VG_EOD_RERUN_FOR="2000-01-03")
    assert not dated_today & set(again)
    assert "compute" in again and "digest" in again
    today = subprocess.run(["date", "+%F"], capture_output=True, text=True, env=env).stdout.strip()
    assert dated_today <= set(_run_real_eod(tmp, env, VG_EOD_RERUN_FOR=today))      # the same evening they are correct to run again


def test_the_crontab_runs_both_scripts():
    lines = [ln for ln in (ROOT / "deploy" / "vps" / "crontab").read_text(encoding="utf-8").splitlines() if not ln.startswith("#")]
    assert any(ln.startswith("35 18 * * 1-5") and "scripts/relay_check.sh" in ln for ln in lines)
    assert any(ln.startswith("*/10 * * * *") and "scripts/eod_retry.sh" in ln for ln in lines)   # every hour: the script itself limits reruns to 19:00-22:59 and 00:30-06:59


@pytest.mark.parametrize("name", ["_relay.sh", "relay_check.sh", "eod_retry.sh"])
def test_unix_line_endings(name):
    assert b"\r" not in (SCRIPTS / name).read_bytes()
    assert os.path.exists(SCRIPTS / name)
