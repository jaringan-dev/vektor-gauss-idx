"""Guardrails added 17 Nov 2026 after a day of hand edits on the server and a doubled feed backfill.

  * runlock: a second `vg broker-illiquid` / `vg broker-deep` while one runs is refused (they share the feed quota);
  * status: the app folder on the server must match git, or /health and the Telegram status say so;
  * AGENTS.md: the rules a coding agent reads in this repo exist and say the things that went wrong.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from vg import runlock
from vg import status as st

from .test_status import _by, _facts

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def lockdir(tmp_path, monkeypatch):
    monkeypatch.setenv("VG_LOCK_DIR", str(tmp_path))
    return tmp_path


def test_a_second_feed_backfill_is_refused_while_the_first_holds_the_lock(lockdir):
    first = runlock.acquire(runlock.FEED_BACKFILL, "vg broker-illiquid --budget 2253")
    assert first is not None
    assert runlock.acquire(runlock.FEED_BACKFILL, "vg broker-illiquid --budget 2253") is None
    assert "broker-illiquid --budget 2253" in runlock.acquire.last_holder and "pid " in runlock.acquire.last_holder
    first.close()                                                     # the run ends: the kernel drops the lock
    again = runlock.acquire(runlock.FEED_BACKFILL, "vg broker-deep")
    assert again is not None
    again.close()


def test_the_cli_refuses_to_start_a_second_backfill_and_plan_needs_no_lock(lockdir, monkeypatch, capsys):
    from vg import __main__ as cli
    from vg import brokerfull

    held = runlock.acquire(runlock.FEED_BACKFILL, "vg broker-illiquid (cron)")
    called = []
    monkeypatch.setattr(brokerfull, "backfill_illiquid", lambda *a, **k: called.append(k) or
                        {"pending_days": 1, "pending_calls": 10, "calls": 0, "stored": 0, "filled": [], "stopped": None, "outcomes": []})
    monkeypatch.setattr(brokerfull, "host_free_gb", lambda: None)
    assert cli.main(["broker-illiquid", "--budget", "100"]) == 3 and not called
    assert "NOT STARTED: another feed backfill is running" in capsys.readouterr().out
    assert cli.main(["broker-illiquid", "--plan"]) == 0 and called and called[0]["plan_only"] is True   # read-only: no lock needed
    held.close()


def test_the_app_folder_check_warns_on_files_git_does_not_have():
    c = _by(st.build_checks(_facts(app_tree={"changed": ["src/vg/web/app.py", "check_bf_1.py", "check_bf_2.py", "a.py", "b.py"]})))
    w = c["App folder"]
    assert w.level == st.WARN and "5 changes not in git" in w.text and "src/vg/web/app.py" in w.text and "and 1 more" in w.text
    assert _by(st.build_checks(_facts(app_tree={"changed": []})))["App folder"].level == st.OK
    assert "App folder" not in _by(st.build_checks(_facts()))                # not a git checkout / not checked: no line


def test_the_app_folder_fact_reads_git_status_and_ignores_known_server_files(tmp_path, monkeypatch):
    calls = []

    class Res:
        returncode, stderr = 0, ""
        stdout = " M src/vg/web/app.py\n?? .env.shadow\n?? .pyproject.sha1\n?? analyze_retail.py\n"

    def run(cmd, **kw):
        calls.append(cmd)
        return Res()

    monkeypatch.setattr(subprocess, "run", run)
    assert st._app_tree_fact() == {"changed": ["src/vg/web/app.py", "analyze_retail.py"]}
    assert calls[0][:2] == ["git", "-C"] and "status" in calls[0] and "--porcelain" in calls[0]


def test_agents_md_states_the_rules_that_were_broken():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for needle in ("Never edit files in `~/vektor-gauss`", "git merge --ff-only", "18:45", "broker-illiquid", "at the same time",
                   "pytest", "plain", "Not tested", "/home/ubuntu/vg-scratch"):
        assert needle in text, needle


def test_agents_md_carries_the_working_rules_for_any_model():
    # 24 Nov 2026: the same principles for every agent when Claude Code is not available, each from an incident of 22-24 Nov
    # (report before fixing, scope creep in a shared function, a broken backup inside the app folder, a private key printed).
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for needle in ("Lapor dulu bila diminta", "Satu izin, satu langkah", "cari semua pemakainya", "gagal pada kode lama",
                   "Never `cp -a .`", "git clone -q ~/vektor-gauss ~/vg-verify/src", "Jangan `cat`/`head`/`grep` file kunci",
                   "IdentitiesOnly=yes", "scripts/log_change.sh", "OBSERVATION-CHECKLIST.md", "_data_version()"):
        assert needle in text, needle
    for path in ("scripts/log_change.sh", "OBSERVATION-CHECKLIST.md", "ARCHITECTURE.md"):  # every file the rules send an agent to exists
        assert (ROOT / path).exists(), path
