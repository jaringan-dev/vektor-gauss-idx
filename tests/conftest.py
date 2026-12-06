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
def _no_live_database(monkeypatch):
    """No test opens a real database (6 Dec 2026). A page test that forgot to fake one loader used to connect to whatever the machine's
    .env names: refused at once on CI (no database), but on the owner's PC the address did not answer and psycopg.connect, which has
    no timeout, hung the whole suite for hours. Every connection in src/ goes through psycopg.connect, so it now fails at once with
    the error of a database that is down, which the pages already handle. A test with its own fake replaces vg.db.connect as before."""
    try:
        import psycopg
    except ImportError:                       # an install without the database extra: nothing to open
        yield
        return

    def refuse(*_a, **_kw):
        raise psycopg.OperationalError("tests never open a real database (conftest._no_live_database); fake the loader instead")

    monkeypatch.setattr(psycopg, "connect", refuse)
    yield


@pytest.fixture(autouse=True)
def _no_live_hsc_list(monkeypatch):
    """The HSC badge reads the official list from the database (vg.hsc). Page tests must not depend on what the live database
    holds today, so every test starts with an empty list; a test about the badge installs its own events."""
    from vg import hsc

    hsc.invalidate()
    monkeypatch.setattr(hsc, "load_events", lambda: [])
    yield
    hsc.invalidate()


_PAGE_CACHES = ("_STOCK_CACHE", "_HEALTH_CACHE", "_RUNLOG_CACHE", "_MOVERS_FEED_CACHE", "_ANALYSIS_CACHE")   # _ANALYSIS_CACHE: txchart panel on /stock


def _clear_page_caches() -> None:
    import sys

    app = sys.modules.get("vg.web.app")
    if app is not None:
        for name in _PAGE_CACHES:
            getattr(app, name).clear()


@pytest.fixture(autouse=True)
def _fresh_page_caches(monkeypatch):
    """The per-ticker, health and run-log page caches (13 Nov 2026) live for minutes, but tests fake the loader for the same ticker again and
    again (even twice inside one test). Clear them at the start of each test AND whenever a test swaps a loader with monkeypatch.setattr."""
    _clear_page_caches()
    original = type(monkeypatch).setattr

    def setattr_then_clear(self, *a, **kw):
        out = original(self, *a, **kw)
        _clear_page_caches()
        return out

    type(monkeypatch).setattr = setattr_then_clear
    try:
        yield
    finally:
        type(monkeypatch).setattr = original


@pytest.fixture(autouse=True)
def _no_live_data_version(monkeypatch):
    """The page caches read the newest run_log id (app._data_version, 24 Nov 2026). Tests never reach the database for it: a fixed
    token, which a test about the token replaces with its own."""
    try:
        from vg.web import app
    except ImportError:                       # an install without the web extra: no pages to test
        yield
        return
    monkeypatch.setattr(app, "_data_version", lambda: 0)
    monkeypatch.setattr(app, "_snapshot_version", lambda: 0)
    yield


@pytest.fixture(autouse=True)
def _no_live_txchart(monkeypatch):
    """The transaction chart panel on /stock/<ticker> reads broker_flows_full. A page test never reaches the database for it: no broker
    data, unless a test installs its own rows."""
    try:
        from vg.web import txchart
    except ImportError:                       # an install without the web extra: no pages to test
        yield
        return
    monkeypatch.setattr(txchart, "load", lambda ticker, rng, gate=True: {"period": [], "complete": [], "rows": [], "closes": {}})
    yield


@pytest.fixture(autouse=True)
def _feed_counter_never_flushes_test_calls():
    """Tests call `vg.__main__.main()` and fake the feed; the call counter (vg.feedcalls) must not carry those fake calls to the
    atexit flush, which would write them to whatever database the machine's .env points at."""
    from vg import feedcalls

    yield
    feedcalls._command = None
    feedcalls._counts.clear()
