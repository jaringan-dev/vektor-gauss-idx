"""scripts/eod.sh names the CORE steps that failed (run_or_alert, the quality gate) in one summary line and ends with exit 1 when any did.
The best-effort steps (`|| true`) never count. cron ignores the exit code, a wrapper does not; the "done" line is unchanged (the monitors read it)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

EOD = (Path(__file__).resolve().parent.parent / "scripts" / "eod.sh").read_text(encoding="utf-8")


def _function(name: str) -> str:
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", EOD, re.M | re.S)
    assert m, name
    return m.group(0)


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_run_or_alert_records_each_failed_core_step_and_only_those():
    """Run the real function from eod.sh: two failing steps and one passing step; the list names the two, in order, comma separated."""
    script = ("TODAY=2026-12-03; FAILED_STEPS=''\n" + _function("run_or_alert") +
              "run_or_alert 'IDX stock price' bash -c 'echo http 403 error; exit 3' 2>/dev/null\n"
              "run_or_alert 'IDX halts' true\n"
              "run_or_alert 'compute (pass 2)' false 2>/dev/null\n"
              "echo \"[$FAILED_STEPS]\"\n")
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30).stdout
    assert out.strip().splitlines()[-1] == "[IDX stock price, compute (pass 2)]", out


def test_summary_line_comes_before_done_and_the_exit_code_after_the_replica_sync():
    assert 'FAILED_STEPS=""' in EOD
    assert EOD.index("-- EOD summary: FAILED core steps:") < EOD.index('echo "----- done $(date -Is) -----"')   # the done line stays last of the report
    assert EOD.index('echo "----- done') < EOD.index("bash scripts/sync_replica.sh") < EOD.index('[ -z "$FAILED_STEPS" ] || exit 1')
    assert 'quality gate BLOCKED (compute skipped)' in EOD                                                        # a blocked gate is a core failure too
    assert EOD.count("exit 1") >= 2 and EOD.rstrip().endswith("cron ignores it")                                  # nothing after the final exit
