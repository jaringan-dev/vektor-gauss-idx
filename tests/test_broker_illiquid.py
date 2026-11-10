"""Illiquid broker history (vg broker-illiquid): budget, host-drive guard, resumability (database stubbed)."""

from __future__ import annotations

from datetime import date

from vg import brokerfull
from vg.collect import CollectOutcome

D1, D2, D3 = date(2026, 11, 10), date(2026, 11, 9), date(2026, 11, 6)


def _stub(monkeypatch, plan, asked, fail_on=None):
    monkeypatch.setattr(brokerfull, "plan_illiquid", lambda start, end, min_value: plan)
    monkeypatch.setattr(brokerfull, "_log", lambda *a, **k: None)

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def cursor(self):
            return self

    monkeypatch.setattr(brokerfull, "connect", lambda: Conn())

    def one(d, t, use_date):
        asked.append((d, t, use_date))
        if fail_on and (d, t) == fail_on:
            return CollectOutcome(d, "error", 0, f"{t}: HTTPStatusError 429")
        return CollectOutcome(d, "ok", 3, t)

    monkeypatch.setattr(brokerfull, "collect_one", one)
    monkeypatch.setattr("vg.collect._FEED_ABORT_AFTER_ERRORS", 1)


def test_newest_day_first_dated_requests_and_whole_days_inside_the_budget(monkeypatch):
    asked = []
    _stub(monkeypatch, [(D1, ["AAAA", "BBBB"]), (D2, ["CCCC", "DDDD", "EEEE"]), (D3, ["FFFF"])], asked)
    res = brokerfull.backfill_illiquid(budget=4, delay=0, free_gb=lambda: 100.0)
    assert [a[:2] for a in asked] == [(D1, "AAAA"), (D1, "BBBB")]          # D2 (3 calls) does not fit what is left (2): never half a day
    assert all(a[2] is True for a in asked)                                 # always a dated request (history)
    assert res["filled"] == [D1] and res["stopped"] == "budget" and res["pending_calls"] == 4 and res["stored"] == 2


def test_the_host_drive_guard_stops_before_the_disk_fills(monkeypatch):
    asked = []
    _stub(monkeypatch, [(D1, ["AAAA"])], asked)
    res = brokerfull.backfill_illiquid(budget=100, delay=0, free_gb=lambda: 4.2)
    assert asked == [] and "4.2 GB free" in res["stopped"] and res["pending_calls"] == 1
    assert brokerfull.backfill_illiquid(budget=100, delay=0, free_gb=lambda: None)["filled"] == [D1]   # no host mount (VPS): no guard


def test_a_quota_error_stops_the_run_and_leaves_the_day_for_next_time(monkeypatch):
    asked = []
    _stub(monkeypatch, [(D1, ["AAAA"]), (D2, ["BBBB", "CCCC"])], asked, fail_on=(D2, "BBBB"))
    res = brokerfull.backfill_illiquid(budget=100, delay=0, free_gb=lambda: 100.0)
    assert res["filled"] == [D1] and "feed failed on 2026-11-09" in res["stopped"] and res["pending_days"] == 1


def test_plan_only_makes_no_calls(monkeypatch):
    asked = []
    _stub(monkeypatch, [(D1, ["AAAA", "BBBB"])], asked)
    res = brokerfull.backfill_illiquid(budget=100, plan_only=True)
    assert asked == [] and res["pending_calls"] == 2


def test_the_cli_knows_the_command(monkeypatch):
    from vg import __main__ as cli

    seen = {}
    monkeypatch.setattr(brokerfull, "backfill_illiquid", lambda *a, **k: seen.update(k) or
                        {"pending_days": 3, "pending_calls": 9, "calls": 0, "filled": [], "stored": 0, "outcomes": [], "stopped": None})
    monkeypatch.setattr(brokerfull, "host_free_gb", lambda: 20.0)
    assert cli.main(["broker-illiquid", "--plan", "--budget", "500"]) == 0
    assert seen["plan_only"] is True and seen["budget"] == 500 and seen["min_value"] == 100_000_000
