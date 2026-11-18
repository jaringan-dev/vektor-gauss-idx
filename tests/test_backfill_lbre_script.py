"""scripts/backfill_lbre.sh: the plan, and that it stops (instead of ploughing on) when the relay is down or a chunk keeps failing.
`vg` is a stub on PATH; the "relay" is a local listening socket. Needs GNU date and flock (Linux)."""
from __future__ import annotations

import os
import socket
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "backfill_lbre.sh"


def _env(tmp_path, **extra):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "VG_HOME": str(tmp_path), "LBRE_SCRATCH": str(tmp_path / "scratch"),
           "LBRE_RETRY_WAIT": "0", "HOME": str(tmp_path), "LBRE_LOCK": str(tmp_path / "lbre.lock")}          # never the real lock: a live run must not fail these tests
    env.update(extra)
    return env, bin_dir


def _fake_vg(bin_dir, calls, stats="{'days': 5, 'announcements': 10, 'stored': 4, 'skipped': 6, 'no_table': 1, 'inconsistent': 0, 'errors': 0}"):
    f = bin_dir / "vg"
    f.write_text(f"""#!/usr/bin/env bash
case "$1" in
  is-trading-day) exit 1 ;;
  collect-free-float) echo "$*" >> {calls}; echo "free float x: {stats}" ;;
esac
""")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)


def _run(env):
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


@pytest.fixture
def relay():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)
    yield s.getsockname()[1]
    s.close()


def test_syntax_and_the_plan_goes_newest_month_first_with_refetch_only_for_the_recent_chunks():
    assert subprocess.run(["bash", "-n", str(SCRIPT)]).returncode == 0
    out = subprocess.run(["bash", str(SCRIPT)], env={**os.environ, "LBRE_DRY_RUN": "1", "LBRE_FROM": "2023-07-15", "LBRE_TO": "2026-11-18"},
                         capture_output=True, text=True).stdout.splitlines()
    chunks = [ln for ln in out if ln[:2] == "20"]
    assert chunks[0] == "2026-11-01 2026-11-18 refetch" and chunks[1] == "2026-10-01 2026-10-31 refetch"
    assert chunks[2] == "2026-09-01 2026-09-30 refetch" and chunks[3] == "2026-08-01 2026-08-31 skip"
    assert chunks[-1] == "2023-07-15 2023-07-31 skip" and out[-1] == f"chunks: {len(chunks)}" == "chunks: 41"


def test_it_uses_its_own_relay_port_never_the_eod_one_and_guards_the_eod_window_and_lock():
    text = SCRIPT.read_text()
    assert "socks5h://127.0.0.1:1081" in text and "1080" in text.split("LBRE_PROXY")[0] or "1081" in text
    assert 'export VG_IDX_PROXY="${LBRE_PROXY:-socks5h://127.0.0.1:1081}"' in text
    assert "flock -n /tmp/vg-eod.lock true" in text                     # TESTS the EOD lock and releases it at once (never holds it)
    assert "exec 8>" not in text and 'exec 9>"${LBRE_LOCK:-/tmp/vg-lbre-backfill.lock}"' in text
    assert "18:45" in text and "window_ok" in text


def test_a_clean_run_stores_progress_and_a_rerun_skips_finished_old_chunks_but_repeats_the_refetch_ones(tmp_path, relay):
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-08-01", LBRE_TO="2026-10-31", LBRE_PROXY=f"socks5h://127.0.0.1:{relay}")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls)
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    first = calls.read_text().splitlines()
    assert first == ["collect-free-float --backfill 2026-10-01 2026-10-31 --delay 1.5 --refetch",
                     "collect-free-float --backfill 2026-09-01 2026-09-30 --delay 1.5 --refetch",
                     "collect-free-float --backfill 2026-08-01 2026-08-31 --delay 1.5"]
    assert "2026-08-01 2026-08-31 skip ok" in (tmp_path / "scratch" / "lbre-backfill.done").read_text()
    calls.write_text("")
    assert _run(env).returncode == 0
    assert calls.read_text().splitlines() == ["collect-free-float --backfill 2026-10-01 2026-10-31 --delay 1.5 --refetch",
                                              "collect-free-float --backfill 2026-09-01 2026-09-30 --delay 1.5 --refetch"]


def test_it_stops_when_the_relay_is_down_before_calling_vg(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                                            # nothing listens here now
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_PROXY=f"socks5h://127.0.0.1:{port}")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls)
    r = _run(env)
    assert r.returncode == 5 and "relay" in r.stdout and "DOWN" in r.stdout
    assert not calls.exists()


def test_a_chunk_that_keeps_reporting_errors_stops_the_run_instead_of_being_marked_done(tmp_path, relay):
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_PROXY=f"socks5h://127.0.0.1:{relay}")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls, stats="{'days': 5, 'announcements': 0, 'stored': 0, 'skipped': 0, 'no_table': 0, 'inconsistent': 0, 'errors': 5}")
    r = _run(env)
    assert r.returncode == 6 and "still has errors after 3 tries" in r.stdout
    assert len(calls.read_text().splitlines()) == 3                      # three tries, then stop
    assert not (tmp_path / "scratch" / "lbre-backfill.done").exists()


def test_a_missing_stats_line_counts_as_a_failure_not_as_zero_errors(tmp_path, relay):
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_PROXY=f"socks5h://127.0.0.1:{relay}")
    f = bin_dir / "vg"
    f.write_text("#!/usr/bin/env bash\ncase \"$1\" in is-trading-day) exit 1;; collect-free-float) echo 'Traceback: boom'; exit 1;; esac\n")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    assert _run(env).returncode == 6


# ---- single-PDF errors are tolerated only when no announcement DAY was lost (18 Nov 2026) ----

def _archive_days(art, first, last, skip=()):
    """An archived announcement list for every weekday first..last (YYYY-MM-DD), except those in `skip`."""
    from datetime import date, timedelta
    d, end = date.fromisoformat(first), date.fromisoformat(last)
    while d <= end:
        if d.weekday() < 5 and d.isoformat() not in skip:
            (art / "idx_lbre" / d.isoformat()).mkdir(parents=True, exist_ok=True)
            (art / "idx_lbre" / d.isoformat() / "x.json").write_text("{}")
        d += timedelta(days=1)


_ONE_ERR = "{'days': 22, 'announcements': 1288, 'stored': 1262, 'skipped': 0, 'no_table': 26, 'inconsistent': 1, 'errors': 1}"


def test_one_pdf_error_with_every_days_list_archived_is_a_warning_not_three_retries_and_a_stop(tmp_path, relay):
    art = tmp_path / "art"
    _archive_days(art, "2026-10-01", "2026-10-31")
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_ARTIFACT_DIR=str(art),
                        LBRE_PROXY=f"socks5h://127.0.0.1:{relay}")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls, stats=_ONE_ERR)
    r = _run(env)
    assert r.returncode == 0, r.stdout
    assert len(calls.read_text().splitlines()) == 1                      # no retry of the whole chunk
    assert "WARNING chunk 2026-10-01..2026-10-31: 1 single-PDF error(s) of 1288 announcements" in r.stdout
    assert "2026-10-01 2026-10-31 refetch ok errors=1" in (tmp_path / "scratch" / "lbre-backfill.done").read_text()


def test_the_same_error_with_a_day_missing_still_retries_and_stops(tmp_path, relay):
    art = tmp_path / "art"
    _archive_days(art, "2026-10-01", "2026-10-31", skip=("2026-10-14",))     # a day whose list never arrived: data may be lost
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_ARTIFACT_DIR=str(art),
                        LBRE_PROXY=f"socks5h://127.0.0.1:{relay}")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls, stats=_ONE_ERR)
    r = _run(env)
    assert r.returncode == 6 and len(calls.read_text().splitlines()) == 3 and "WARNING" not in r.stdout


def test_many_errors_are_never_tolerated_even_when_every_days_list_is_archived(tmp_path, relay):
    art = tmp_path / "art"
    _archive_days(art, "2026-10-01", "2026-10-31")
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_ARTIFACT_DIR=str(art),
                        LBRE_PROXY=f"socks5h://127.0.0.1:{relay}")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls, stats=_ONE_ERR.replace("'errors': 1", "'errors': 40"))      # 40 > max(5, 1% of 1288 = 12)
    assert _run(env).returncode == 6


# ---- pace, the IDX rate limit and the daily cap (18 Nov 2026) ----

def test_the_pace_is_slower_by_default_and_can_be_set(tmp_path, relay):
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_PROXY=f"socks5h://127.0.0.1:{relay}", LBRE_DELAY="2.5")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls)
    assert _run(env).returncode == 0
    assert "--delay 2.5" in calls.read_text()
    assert "LBRE_DELAY:-1.5" in SCRIPT.read_text()                       # the default is 5x slower than the daily collector's 0.3 s


_BLOCKED = "{'days': 3, 'announcements': 40, 'stored': 12, 'skipped': 0, 'no_table': 0, 'inconsistent': 0, 'errors': 8, 'blocked': 1, 'why': '8 downloads in a row failed; the last: HTTP 403'}"


def test_an_idx_429_stops_the_run_at_once_with_code_7_and_is_never_retried(tmp_path, relay):
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_PROXY=f"socks5h://127.0.0.1:{relay}")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls, stats=_BLOCKED)
    r = _run(env)
    assert r.returncode == 7 and "HTTP 429" in r.stdout and "NOT retried" in r.stdout
    assert "8 downloads in a row failed" in r.stdout and "refused a streak of downloads" in r.stdout                  # the reason goes into the log line
    assert len(calls.read_text().splitlines()) == 1                      # one call: no 60 s retry, no next chunk
    assert not (tmp_path / "scratch" / "lbre-backfill.done").exists()    # the interrupted chunk is not marked done


def test_the_daily_cap_stops_before_the_next_chunk_and_the_count_is_kept_across_runs(tmp_path, relay):
    env, bin_dir = _env(tmp_path, LBRE_FROM="2026-08-01", LBRE_TO="2026-10-31", LBRE_PROXY=f"socks5h://127.0.0.1:{relay}", LBRE_DAILY_CAP="15")
    calls = tmp_path / "calls.txt"
    _fake_vg(bin_dir, calls)                                             # 10 announcements per chunk
    r = _run(env)
    assert r.returncode == 8 and "cap of 15" in r.stdout
    assert len(calls.read_text().splitlines()) == 2                      # chunk 1 -> 10 < 15, chunk 2 -> 20 >= 15, stop before chunk 3
    assert _run(env).returncode == 8 and len(calls.read_text().splitlines()) == 2        # the same day: nothing more is sent


def test_a_run_holding_the_default_lock_does_not_stop_a_run_with_its_own_lock(tmp_path, relay):
    import fcntl

    held = open("/tmp/vg-lbre-test-default.lock", "w")                                                  # stands in for a live backfill holding the default lock
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        env, bin_dir = _env(tmp_path, LBRE_FROM="2026-10-01", LBRE_TO="2026-10-31", LBRE_PROXY=f"socks5h://127.0.0.1:{relay}")
        _fake_vg(bin_dir, tmp_path / "calls.txt")
        assert _run(env).returncode == 0 and (tmp_path / "calls.txt").exists()                           # its own lock file: not blocked
        env["LBRE_LOCK"] = "/tmp/vg-lbre-test-default.lock"
        assert "another LBRE backfill is running" in _run(env).stdout                                      # the same lock file: exits, as designed
    finally:
        held.close()
