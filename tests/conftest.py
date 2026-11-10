import os
import sys
from pathlib import Path

# Allow `pytest` to run without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# The page tests expect an open dashboard; a test that is about the login sets the password itself. vg.config loads the
# machine's .env with python-dotenv, which never overrides a variable that is already set, so blanking it here (before any
# `vg` import) keeps a real dashboard password out of the suite. Found on the hybrid VPS (10 Nov 2026): its .env carries
# VG_WEB_PASSWORD because Caddy makes the dashboard public, and 140 page tests got 401.
os.environ["VG_WEB_PASSWORD"] = ""

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_live_hsc_list(monkeypatch):
    """The HSC badge reads the official list from the database (vg.hsc). Page tests must not depend on what the live database
    holds today, so every test starts with an empty list; a test about the badge installs its own events."""
    from vg import hsc

    hsc.invalidate()
    monkeypatch.setattr(hsc, "load_events", lambda: [])
    yield
    hsc.invalidate()
