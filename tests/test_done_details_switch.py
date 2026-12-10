"""VG_DONE_DETAILS=0 (free feed quota): scripts/eod.sh skips the done-details harvest and watch.py stops expecting it."""
import re
import subprocess
from datetime import date, datetime
from pathlib import Path

import pytest

from vg import watch

EOD = (Path(__file__).resolve().parents[1] / "scripts" / "eod.sh").read_text(encoding="utf-8")


@pytest.mark.parametrize("value, runs", [(None, True), ("1", True), ("0", False)])
def test_the_eod_block_runs_the_harvest_unless_switched_off(value, runs):
    """Run the real block from eod.sh with a stub `feed` that only prints what it was asked to do."""
    block = re.search(r'^if \[ "\$\{VG_DONE_DETAILS:-1\}".*?^fi$', EOD, re.M | re.S).group(0)
    env = {"PATH": "/usr/bin:/bin"} | ({} if value is None else {"VG_DONE_DETAILS": value})
    out = subprocess.run(["bash", "-c", 'feed() { echo "$@"; }\n' + block], env=env, capture_output=True, text=True, check=True).stdout
    assert ("vg collect-done-details --watchlist-only --max-pages 400" in out) is runs


@pytest.mark.parametrize("enabled", [True, False])
def test_watch_expects_done_details_only_when_it_is_on(monkeypatch, enabled):
    monkeypatch.setattr(watch, "CONFIG", watch.CONFIG.model_copy(update={"done_details": enabled}))
    session = date(2027, 1, 4)
    ran = {phase: session for phase, _label, _critical in watch.DAILY if phase != "collect_done_details"}
    level, _name, text = watch.assess(watch.WatchInputs(now=datetime(2027, 1, 4, 22, 0), session=session, last_ok=ran))[0]
    assert (level == watch.WARN and "done details" in text) if enabled else (level == watch.OK and f"all {len(watch.DAILY) - 1} " in text)
