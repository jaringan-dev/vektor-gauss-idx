"""Scripts started by a Windows scheduled task must survive their wsl.exe being closed (PR #1: the 8 Nov EOD died at once,
without a trace, when its console window went away). Each one sources scripts/_detach.sh before doing any work, and the
helper itself really runs the job in a new session and passes its exit code back."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
TASK_SCRIPTS = ("eod.sh", "deep_backfill.sh", "status.sh", "record_trades.sh")
SOURCE_LINE = '. "$(dirname "${BASH_SOURCE[0]}")/_detach.sh"'


@pytest.mark.parametrize("name", TASK_SCRIPTS)
def test_task_script_detaches_before_any_work(name):
    lines = [ln.strip() for ln in (SCRIPTS / name).read_text(encoding="utf-8").splitlines()]
    code = [ln for ln in lines if ln and not ln.startswith("#") and not ln.startswith("#!")]
    assert code[0] == "set -u"
    assert code[1].startswith(SOURCE_LINE), f"{name}: _detach.sh must be sourced right after `set -u`"


def test_detach_runs_the_job_in_a_new_session_and_keeps_the_exit_code(tmp_path):
    job = tmp_path / "job.sh"
    job.write_text(
        f"set -u\n. {SCRIPTS / '_detach.sh'}\n"
        'echo "$VG_DETACHED $(ps -o sid= -p $$) $$"\n'
        "trap -p HUP\n"
        "exit 3\n",
        encoding="utf-8",
    )
    env = {"PATH": "/usr/bin:/bin"}                       # no VG_DETACHED from the caller
    r = subprocess.run(["bash", str(job)], capture_output=True, text=True, env=env, timeout=30)
    assert r.returncode == 3
    first, trap = r.stdout.splitlines()[:2]
    flag, sid, pid = first.split()
    assert flag == "1" and sid == pid                     # a session leader: no terminal can hang up on it
    assert "trap -- '' SIGHUP" in trap                    # and SIGHUP stays ignored for every child
