"""A dead home relay is its own state: backfills stop after the first refused connection, and /health names it apart from a Cloudflare block."""

from datetime import date, datetime, timedelta, timezone

from vg import collect
from vg import status as st
from vg.collect import CollectOutcome
from vg.sources.idx import relay_down

NOW = datetime(2026, 12, 17, 8, 0, tzinfo=timezone(timedelta(hours=7)))
DEAD = ("IDX /primary/TradingSummary/GetStockSummary unreachable after 3 attempts: ConnectionError: Failed to perform, "
        "curl: (7) Failed to connect to www.idx.co.id:443 over proxy 127.0.0.1 after 0 ms: Could not connect to server.")
CHALLENGE = "IDX /primary/TradingSummary/GetStockSummary unreachable after 3 attempts: HTTP 403 Attention Required"


def test_relay_down_tells_a_dead_relay_from_a_challenge():
    assert relay_down(DEAD) and not relay_down(CHALLENGE) and not relay_down(None) and not relay_down("")


def _range(monkeypatch, name, detail):
    calls = []

    def fake(d):
        calls.append(d)
        return CollectOutcome(d, "blocked", 0, detail)
    monkeypatch.setattr(collect, name, fake)
    monkeypatch.setattr(collect.time, "sleep", lambda s: None)
    return calls


def test_price_and_index_backfill_stop_at_the_first_dead_relay_day(monkeypatch):
    for day_fn, range_fn in (("collect_price_day", collect.collect_price_range), ("collect_index_day", collect.collect_index_range)):
        calls = _range(monkeypatch, day_fn, DEAD)
        out = range_fn(date(2026, 12, 11), date(2026, 12, 16))     # 4 trading days
        assert len(out) == 1 and calls == [date(2026, 12, 11)]


def test_a_cloudflare_challenge_still_tries_every_day(monkeypatch):
    calls = _range(monkeypatch, "collect_price_day", CHALLENGE)
    assert len(collect.collect_price_range(date(2026, 12, 11), date(2026, 12, 16))) == 4 and len(calls) == 4


class _Cur:
    def __init__(self, relay_rows, ok_rows):
        self.relay_rows, self.ok_rows, self.q = relay_rows, ok_rows, []

    def execute(self, q, *a): self.q.append(q)
    def fetchone(self): return None
    def __enter__(self): return self
    def __exit__(self, *a): return False

    def fetchall(self):
        q = self.q[-1]
        if "over proxy" in q: return self.relay_rows
        if "status = 'ok'" in q: return self.ok_rows
        if len(self.q) == 1: return [("collect_price", "blocked", 4), ("collect_hsc", "error", 1), ("collect_hsc", "blocked", 1)]
        return []


def _facts(monkeypatch, relay_rows, ok_rows):
    cur = _Cur(relay_rows, ok_rows)

    class Conn(_Cur):
        def cursor(self): return cur
    import vg.db
    monkeypatch.setattr(vg.db, "connect", lambda: Conn([], []))
    return st._run_log_facts(NOW)


def test_relay_failures_leave_the_failed_and_blocked_counts_and_get_their_own_fact(monkeypatch):
    t = NOW - timedelta(hours=13)
    f = _facts(monkeypatch, [("collect_price", "blocked", 4, t), ("collect_hsc", "error", 1, t)], [])
    assert f["relay_down_24h"] == {"collect_price": 4, "collect_hsc": 1}
    assert f["source_blocked_24h"] == {"collect_hsc": 1} and f["failed_24h"] == {}


def test_a_later_ok_run_clears_the_relay_fact(monkeypatch):
    t = NOW - timedelta(hours=13)
    f = _facts(monkeypatch, [("collect_price", "blocked", 4, t)], [("collect_price", t + timedelta(hours=2))])
    assert f["relay_down_24h"] == {}


def test_health_names_the_dead_relay_apart_from_a_source_block():
    base = {"now": NOW, "errors": [], "strip": [], "failed_24h": {}, "blocked_24h": 0}
    c = {x.name: x for x in st.build_checks({**base, "relay_down_24h": {"collect_price": 4}})}
    assert c["Home relay"].level == st.BAD and "collect_price ×4" in c["Home relay"].text and "Source blocked" not in c
    assert "Home relay" not in {x.name for x in st.build_checks({**base, "source_blocked_24h": {"collect_hsc": 1}})}
