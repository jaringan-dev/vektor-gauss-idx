"""feedcalls: every feed request is counted per command and endpoint, retries included, and the counts are stored additively."""
from __future__ import annotations

import httpx
import pytest

from vg import feedcalls


class FakeCur:
    def __init__(self, log): self.log = log
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, params=None): self.log.append((sql, params))


class FakeConn:
    def __init__(self, log): self.log = log
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def cursor(self): return FakeCur(self.log)


@pytest.fixture(autouse=True)
def clean():
    feedcalls._counts.clear()
    feedcalls._command = None
    yield
    feedcalls._counts.clear()
    feedcalls._command = None


def test_endpoint_drops_the_ticker_but_keeps_the_endpoint():
    assert feedcalls.endpoint("https://x.test/api/broker-summary/BBCA") == "/api/broker-summary"
    assert feedcalls.endpoint("https://x.test/api/price/BBCA?x=1") == "/api/price"
    assert feedcalls.endpoint("https://x.test/api/done-details") == "/api/done-details"


def test_get_counts_ok_failed_and_transport_error(monkeypatch):
    codes = iter([200, 502, "boom"])

    def fake(url, **kw):
        c = next(codes)
        if c == "boom":
            raise httpx.ConnectError("down")
        return httpx.Response(c)

    monkeypatch.setattr(feedcalls.httpx, "get", fake)
    feedcalls.get("https://x.test/api/broker-summary/AAA")
    feedcalls.get("https://x.test/api/broker-summary/BBB")
    with pytest.raises(httpx.ConnectError):
        feedcalls.get("https://x.test/api/broker-summary/CCC")
    assert feedcalls._counts["/api/broker-summary"] == [3, 2]


def test_429_counts_as_failed(monkeypatch):
    monkeypatch.setattr(feedcalls.httpx, "get", lambda url, **kw: httpx.Response(429))
    feedcalls.get("https://x.test/api/price/BBCA")
    assert feedcalls._counts["/api/price"] == [1, 1]


def test_flush_stores_additively_and_prints_summary(capsys):
    feedcalls._command = "collect-broker-summary"
    feedcalls.record("https://x.test/api/broker-summary/A", True)
    feedcalls.record("https://x.test/api/broker-summary/B", False)
    log: list = []
    feedcalls.flush(day="2026-11-18", connect=lambda: FakeConn(log))
    assert "feed calls: 2 (1 failed) - /api/broker-summary 2" in capsys.readouterr().out
    sql, params = log[0]
    assert "DO UPDATE SET calls = feed_call_log.calls + EXCLUDED.calls" in sql      # a second run the same day adds, never overwrites
    assert params == ("2026-11-18", "collect-broker-summary", "/api/broker-summary", 2, 1)
    assert not feedcalls._counts                                                     # a second flush cannot double count


def test_flush_is_silent_without_calls_or_command(capsys):
    feedcalls.flush(connect=lambda: pytest.fail("must not touch the database"))
    feedcalls._command = "x"
    feedcalls.flush(connect=lambda: pytest.fail("must not touch the database"))
    assert capsys.readouterr().out == ""


def test_flush_reports_a_database_failure_without_raising(capsys):
    feedcalls._command = "x"
    feedcalls.record("https://x.test/api/price/A", True)

    def broken():
        raise RuntimeError("no db")

    feedcalls.flush(connect=broken)
    assert "NOT stored: RuntimeError: no db" in capsys.readouterr().err


def test_every_feed_request_in_the_source_goes_through_the_counter():
    from pathlib import Path
    for f in ("src/vg/sources/vektorgauss.py", "src/vg/status.py"):
        text = (Path(__file__).resolve().parents[1] / f).read_text(encoding="utf-8")
        for line in text.splitlines():
            if "httpx.get(" in line and "127.0.0.1" not in line:
                pytest.fail(f"{f}: uncounted feed call: {line.strip()}")
