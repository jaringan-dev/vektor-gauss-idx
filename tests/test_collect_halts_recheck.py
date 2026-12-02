"""A refused (403) re-check of a trading-halt day that is already stored must not become a failed run.

2 Dec 2026: the EOD window re-asks the last 6 days; Cloudflare refused 3 re-checks and run_log got 3 'error' rows for days that already held
their answer (/health: "3 failed runs in the last 24 h"). No database, no network: source and run_log are stubbed."""

from __future__ import annotations

from datetime import date

import pytest

from vg import collect

D = date(2026, 11, 30)


@pytest.fixture
def rig(monkeypatch):
    seen = {"errors": []}
    state = {"answered": True, "exc": RuntimeError("IDX /primary/ListedCompany/GetAnnouncement unreachable after 3 attempts: HTTP 403, Cloudflare")}

    class Src:
        def fetch(self, day):
            raise state["exc"]

    monkeypatch.setattr(collect, "IdxTradingHaltSource", Src)
    monkeypatch.setattr(collect, "_day_already_answered", lambda sd, phase: state["answered"])
    monkeypatch.setattr(collect, "_log_error", lambda sd, exc, phase="collect_price": seen["errors"].append((sd, phase)))
    return seen, state


def test_refused_recheck_of_a_stored_day_is_blocked_and_logs_no_error(rig):
    seen, _ = rig
    out = collect.collect_trading_halts_day(D)
    assert out.status == "blocked" and "already stored" in out.detail and "HTTP 403" in out.detail   # still printed, never silent
    assert seen["errors"] == []


def test_refused_day_that_was_never_answered_still_logs_an_error(rig):
    seen, state = rig
    state["answered"] = False
    out = collect.collect_trading_halts_day(D)
    assert out.status == "error"
    assert seen["errors"] == [(D, "collect_trading_halts")]


def test_a_non_refusal_failure_of_a_stored_day_still_logs_an_error(rig):
    seen, state = rig
    state["exc"] = ValueError("bad json")
    out = collect.collect_trading_halts_day(D)
    assert out.status == "error" and seen["errors"] == [(D, "collect_trading_halts")]
