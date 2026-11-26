"""System status (vg.status): checks, Telegram text, silence rules, never-raising collection, scripts and the /health page."""

from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from vg import status as st

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 4, 8, 0, tzinfo=timezone(timedelta(hours=7)))


def _iso(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def _facts(**over):
    f = {"now": NOW, "errors": [],
         "strip": [{"label": "EOD", "text": "3 Nov 2026", "level": "ok"}, {"label": "Prices", "text": "963 stocks", "level": "ok"},
                   {"label": "Broker", "text": "202 stocks", "level": "ok"}, {"label": "KSEI", "text": "Oct 2026", "level": "ok"}],
         "failed_24h": {}, "blocked_24h": 0,
         "deep": {"total_days": 805, "pending_days": 700, "pending_calls": 140_000,
                  "last": {"status": "ok", "calls": 15_000, "error": None, "started_at": _iso(8)}},
         "backup": {"tag": "backup-2026-11-03", "age_days": 1.0}, "dashboard": True, "disk_free_pct": 90.0,
         "snapshots": {"risk_eval_v1": _iso(20), "research_v1": _iso(20)}}
    f.update(over)
    return f


def _by(checks):
    return {c.name: c for c in checks}


def test_everything_fine_is_all_ok_and_says_so():
    checks = st.build_checks(_facts())
    assert st.headline(checks) == (st.OK, "All systems normal") and all(c.level == st.OK for c in checks)


def test_freshness_levels_pass_straight_through():
    f = _facts()
    f["strip"][1] = {"label": "Prices", "text": "5 stocks — gap (normal ≈ 962)", "level": "bad"}
    c = _by(st.build_checks(f))
    assert c["Prices"].level == st.BAD and "gap" in c["Prices"].text


def test_failed_runs_warn_only_above_the_noise_floor_and_a_blocked_gate_is_a_problem():
    assert _by(st.build_checks(_facts(failed_24h={"collect_broker": 3})))["Collector errors"].level == st.OK
    w = _by(st.build_checks(_facts(failed_24h={"collect_broker": 4, "compute": 2})))["Collector errors"]
    assert w.level == st.WARN and "collect_broker ×4" in w.text
    assert _by(st.build_checks(_facts(blocked_24h=1)))["Quality gate"].level == st.BAD


def test_a_blocked_source_is_a_warning_named_after_its_phase_and_never_a_quality_gate_problem():
    c = _by(st.build_checks(_facts(source_blocked_24h={"collect_hsc": 1})))
    assert "Quality gate" not in c
    assert c["Source blocked"].level == st.WARN and "collect_hsc ×1" in c["Source blocked"].text
    both = _by(st.build_checks(_facts(blocked_24h=1, source_blocked_24h={"collect_hsc": 1})))
    assert both["Quality gate"].level == st.BAD and both["Source blocked"].level == st.WARN


def test_only_the_quality_gate_phase_counts_as_a_blocked_gate_in_the_run_log_query(monkeypatch):
    rows = [("collect_hsc", "blocked", 1), ("quality_gate", "blocked", 2), ("collect_broker", "error", 3)]

    class Cur:
        def __init__(self): self.sql = []
        def execute(self, q, *a): self.sql.append(q)
        def fetchall(self): return rows if len(self.sql) == 1 else []
        def fetchone(self): return None
        def __enter__(self): return self
        def __exit__(self, *a): return False

    class Conn(Cur):
        def cursor(self): return self.cur
    conn = Conn(); conn.cur = Cur()
    import vg.db
    monkeypatch.setattr(vg.db, "connect", lambda: conn)
    facts = st._run_log_facts(NOW)
    assert facts["blocked_24h"] == 2 and facts["source_blocked_24h"] == {"collect_hsc": 1} and facts["failed_24h"] == {"collect_broker": 3}


@pytest.mark.parametrize("age,status,level", [(8, "ok", st.OK), (31, "ok", st.WARN), (61, "ok", st.BAD), (8, "error", st.WARN)])
def test_backfill_silence_and_errors_are_detected(age, status, level):
    deep = {"total_days": 805, "pending_days": 700, "pending_calls": 140_000,
            "last": {"status": status, "calls": 15_000, "error": "429 quota", "started_at": _iso(age)}}
    assert _by(st.build_checks(_facts(deep=deep)))["Broker history (K7)"].level == level


def test_backfill_before_the_first_run_is_information_and_complete_is_ok():
    fresh = {"total_days": 805, "pending_days": 805, "pending_calls": 165_000, "last": None}
    c = _by(st.build_checks(_facts(deep=fresh)))["Broker history (K7)"]
    assert c.level == st.OK and "not started yet" in c.text
    done = {"total_days": 805, "pending_days": 0, "pending_calls": 0, "last": None}
    assert "complete" in _by(st.build_checks(_facts(deep=done)))["Broker history (K7)"].text
    gone = {"total_days": 805, "pending_days": 700, "pending_calls": 100, "last": None}      # progress made, no run on record
    assert _by(st.build_checks(_facts(deep=gone)))["Broker history (K7)"].level == st.BAD


@pytest.mark.parametrize("days,level", [(1, st.OK), (10, st.WARN), (20, st.BAD)])
def test_backup_age(days, level):
    assert _by(st.build_checks(_facts(backup={"tag": "backup-x", "age_days": float(days)})))["Backup"].level == level
    assert _by(st.build_checks(_facts(backup={"tag": None, "age_days": 0.0})))["Backup"].level == st.WARN


def test_dashboard_disk_snapshots_and_collection_errors_become_visible_checks():
    c = _by(st.build_checks(_facts(dashboard=False, disk_free_pct=10.0, snapshots={"research_v1": _iso(24 * 12)},
                                   errors=["could not check backups: RuntimeError: gh failed"])))
    assert c["Dashboard"].level == st.WARN and c["Disk"].level == st.WARN and c["Edge analysis"].level == st.WARN
    assert c["Status check"].level == st.WARN and "gh failed" in c["Status check"].text
    assert _by(st.build_checks(_facts(disk_free_pct=3.0)))["Disk"].level == st.BAD


def test_the_disk_check_names_the_host_drive_and_its_gigabytes(monkeypatch, tmp_path):
    """11 Nov 2026: `/` inside WSL said 93% free while C: (where WSL's disk grows) had 8% after filling up the night before."""
    disk = _by(st.build_checks(_facts(disk_free_pct=8.0, disk_free_gb=16.3, disk_where="C:")))["Disk"]
    assert disk.level == st.WARN and disk.text == "C: 8% free (16.3 GB)"
    monkeypatch.setenv("VG_HOST_DRIVE", str(tmp_path))
    pct, gb, where = st._disk_fact()
    assert where == str(tmp_path) and 0 < pct <= 100 and gb > 0
    monkeypatch.setenv("VG_HOST_DRIVE", str(tmp_path / "missing"))
    assert st._disk_fact()[2] == ""                                   # no host mount (the VPS): measure `/`


def test_headline_counts_problems_and_warnings():
    cs = [st.Check(st.BAD, "a", "x"), st.Check(st.WARN, "b", "y"), st.Check(st.WARN, "c", "z")]
    assert st.headline(cs) == (st.BAD, "1 problem, 2 warnings")
    assert st.headline(cs[1:]) == (st.WARN, "2 warnings") and st.headline(cs[1:2]) == (st.WARN, "1 warning")


def test_progress_numbers():
    p = st.deep_progress({"total_days": 805, "pending_days": 705, "pending_calls": 150_000})
    assert p["done_days"] == 100 and p["pct"] == 12 and p["nights"] == pytest.approx(10.0)
    assert st.deep_progress(None) is None and st.deep_progress({"total_days": 0, "pending_days": 0, "pending_calls": 0}) is None


def test_telegram_message_is_readable_escaped_and_has_the_progress_bar():
    f = _facts()
    level, text = st.telegram_text(f, st.build_checks(f), "morning")
    assert level == st.OK and text.startswith("✅ <b>Vektor Gauss — morning status</b> · Wed 4 Nov 08:00")
    for needle in ("All systems normal", "✓ EOD 3 Nov 2026", "Broker history (K7)", "█", "░", "700 of 805 days left", "~140,000 calls",
                   "Last run: 15,000 calls, ok, 8 h ago", "backup-2026-11-03", "Dashboard: answering on :8787", "Disk: 90% free"):
        assert needle in text, needle
    bad = _facts(errors=["could not check backups: <script>x</script>"])
    _l, t2 = st.telegram_text(bad, st.build_checks(bad), "evening")
    assert "<script>" not in t2 and "&lt;script&gt;" in t2 and "Needs attention" in t2 and t2.startswith("⚠️")


def test_only_ok_evening_and_backfill_reports_are_silent():
    assert st.should_be_silent(st.OK, "evening") and st.should_be_silent(st.OK, "backfill")
    assert not st.should_be_silent(st.OK, "morning")
    assert not st.should_be_silent(st.WARN, "evening") and not st.should_be_silent(st.BAD, "backfill")


def test_gather_never_raises_and_turns_failures_into_warnings(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(st, "_run_log_facts", boom)
    monkeypatch.setattr(st, "_deep_plan", boom)
    monkeypatch.setattr(st, "_backup_fact", boom)
    monkeypatch.setattr(st, "_dashboard_fact", lambda: False)
    monkeypatch.setattr(st, "load_snapshot", boom)
    monkeypatch.setattr(st, "_quota_fact", boom)
    pytest.importorskip("psycopg")
    from vg import watch
    from vg.web import freshness

    monkeypatch.setattr(freshness, "load_inputs", boom)
    monkeypatch.setattr(watch, "load", boom)
    monkeypatch.setattr(st, "_disk_fact", lambda: (50.0, 100.0, "C:"))     # the machine's real disk must not decide this test
    f = st.gather(NOW)
    assert any("could not check run log" in e for e in f["errors"]) and any("could not check backups" in e for e in f["errors"])
    assert any("could not check collector runs" in e for e in f["errors"]) and any("could not check feed allowance" in e for e in f["errors"])
    checks = st.build_checks(f)
    assert st.headline(checks)[0] == st.WARN and any(c.name == "Status check" for c in checks)


def test_scripts_are_wired_so_the_owner_hears_every_day():
    eod = (ROOT / "scripts" / "eod.sh").read_text(encoding="utf-8")
    assert "vg status --telegram --kind evening || true" in eod and eod.index("vg digest || true") < eod.index("vg status --telegram")
    deep = (ROOT / "scripts" / "deep_backfill.sh").read_text(encoding="utf-8")
    assert "vg status --telegram --kind backfill" in deep
    sh = (ROOT / "scripts" / "status.sh").read_text(encoding="utf-8")
    assert "vg status --telegram --kind" in sh and "VG_STATUS_HEALTHCHECK_URL" in sh and "exit $rc" in sh


def test_telegram_sender_supports_silent_delivery(monkeypatch):
    pytest.importorskip("httpx")
    from vg import telegram

    sent = []

    class _Resp:
        def raise_for_status(self):
            pass

    class _Client:
        def __init__(self, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, json):
            sent.append(json)
            return _Resp()

    monkeypatch.setattr(telegram.httpx, "Client", _Client)
    s = telegram.TelegramSender(token="t", chat_id="c")
    s.send("hi", silent=True)
    s.send("hi")
    assert sent[0]["disable_notification"] is True and sent[1]["disable_notification"] is False


def test_log_deep_run_records_the_outcome(monkeypatch):
    pytest.importorskip("psycopg")
    rows = []

    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            rows.append((sql, params))

        def cursor(self):
            return self

    from vg import db

    monkeypatch.setattr(db, "connect", lambda: _Cur())
    st.log_deep_run(15000, None)
    st.log_deep_run(0, "429")
    assert rows[0][1][1:] == ("ok", 15000, None) and rows[1][1][1:] == ("error", 0, "429")
    assert isinstance(rows[0][1][0], date)


# ---- failures that a later successful run has healed (18 Nov 2026) -------------------------------------------------------------------------

def _at(hh, mm=0):
    return datetime(2026, 11, 18, hh, mm, tzinfo=UTC)


def _err(ticker, kind="broker-summary"):
    return f"HTTPStatusError: Server error '530 <none>' for url 'https://feed/api/{kind}/{ticker}?x=1'"


D18, D17 = date(2026, 11, 18), date(2026, 11, 17)


def test_a_failure_is_recovered_only_by_a_later_ok_run_naming_the_same_stock():
    rows = [("collect_broker", D18, "error", _err("BBRI"), _at(19, 21)), ("collect_broker", D18, "error", _err("BBRI"), _at(19, 24)),
            ("collect_broker", D18, "error", _err("BBCA"), _at(19, 22)),
            ("collect_broker", D18, "ok", "BBRI", _at(20, 31))]                            # BBRI was fetched again; BBCA never was
    assert st.resolve_failures(rows) == {"collect_broker": 2}                                  # both BBRI failures count as recovered, BBCA stays open


def test_an_ok_run_before_the_failure_or_on_another_day_or_that_is_not_ok_heals_nothing():
    fail = ("collect_broker", D18, "error", _err("BBRI"), _at(19, 21))
    assert st.resolve_failures([fail, ("collect_broker", D18, "ok", "BBRI", _at(9, 0))]) == {}               # earlier
    assert st.resolve_failures([fail, ("collect_broker", D17, "ok", "BBRI", _at(20, 0))]) == {}               # another batch day
    assert st.resolve_failures([fail, ("collect_broker", D18, "no_data", "BBRI", _at(20, 0)), ("collect_broker", D18, "blocked", "BBRI", _at(20, 5))]) == {}
    assert st.resolve_failures([fail, ("collect_broker_inventory", D18, "ok", "BBRI", _at(20, 0))]) == {}   # another job


def test_an_ok_run_that_names_no_stock_heals_at_most_one_failed_stock_each():
    fails = [("collect_done_details", D18, "error", "HTTPStatusError: Server error '530' for url 'https://feed/api/done-details?code=BBRI&page=1'", _at(19, 59)),
             ("collect_done_details", D18, "error", "HTTPStatusError: Server error '530' for url 'https://feed/api/done-details?code=BBCA&page=1'", _at(19, 59)),
             ("collect_done_details", D18, "error", "HTTPStatusError: Server error '530' for url 'https://feed/api/done-details?code=ADRO&page=1'", _at(19, 59))]
    named = ("collect_done_details", D18, "ok", "ADRO", _at(20, 43))
    partial = lambda hh, mm: ("collect_done_details", D18, "ok", "partial: 400/449 pages (cap 400)", _at(hh, mm))
    assert st.resolve_failures(fails + [named]) == {"collect_done_details": 1}                  # ADRO only; BBRI and BBCA have no run that could be theirs
    assert st.resolve_failures(fails + [named, partial(20, 40)]) == {"collect_done_details": 2}            # one unnamed run can heal one more
    assert st.resolve_failures(fails + [named, partial(20, 40), partial(20, 42)]) == {"collect_done_details": 3}
    assert st.resolve_failures(fails + [partial(18, 0), named]) == {"collect_done_details": 1}              # an unnamed run BEFORE the failures heals nothing


def test_a_failure_that_names_no_stock_is_healed_by_any_later_ok_run_of_that_job_and_day():
    abort = ("collect_broker_full", D18, "error", "ABORTED: the feed kept answering with server / network errors", _at(19, 59))
    assert st.resolve_failures([abort, ("collect_broker_full", D18, "ok", "345 names: stored 345", _at(20, 38))]) == {"collect_broker_full": 1}
    assert st.resolve_failures([abort]) == {}


def test_the_run_log_facts_name_only_the_failures_nothing_has_healed(monkeypatch):
    counted = [("collect_broker", "error", 3), ("collect_done_details", "error", 1)]
    detail = [("collect_broker", D18, "error", _err("BBRI"), _at(19, 21)), ("collect_broker", D18, "error", _err("BBCA"), _at(19, 22)),
              ("collect_broker", D18, "error", _err("BBRI"), _at(19, 24)), ("collect_broker", D18, "ok", "BBRI", _at(20, 31)),
              ("collect_done_details", D18, "error", "HTTPStatusError: Server error '530' for url 'https://feed/api/done-details?code=TLKM&page=1'", _at(19, 59))]

    class Cur:
        def __init__(self): self.sql = []
        def execute(self, q, *a): self.sql.append(q)
        def fetchall(self): return {1: counted, 2: detail}.get(len(self.sql), [])
        def fetchone(self): return None
        def __enter__(self): return self
        def __exit__(self, *a): return False

    class Conn(Cur):
        def cursor(self): return self.cur
    conn = Conn(); conn.cur = Cur()
    import vg.db
    monkeypatch.setattr(vg.db, "connect", lambda: conn)
    facts = st._run_log_facts(NOW)
    assert facts["recovered_24h"] == {"collect_broker": 2} and facts["failed_24h"] == {"collect_broker": 1, "collect_done_details": 1}
    assert "phase = ANY" in conn.cur.sql[1]                                                      # only the phases that failed are read in detail


def test_the_check_says_how_many_earlier_failures_were_recovered_and_never_hides_them():
    ok = _by(st.build_checks(_facts(failed_24h={}, recovered_24h={"collect_broker": 13, "collect_broker_inventory": 5, "collect_done_details": 5})))["Collector errors"]
    assert ok.level == st.OK and ok.text.startswith("0 failed runs in the last 24 h") and "23 earlier failures were recovered by a later run" in ok.text
    assert "collect_broker ×13" in ok.text
    warn = _by(st.build_checks(_facts(failed_24h={"collect_broker": 6}, recovered_24h={"compute": 1})))["Collector errors"]
    assert warn.level == st.WARN and "6 failed runs" in warn.text and "1 earlier failure was recovered" in warn.text
    plain = _by(st.build_checks(_facts(failed_24h={"collect_broker": 2})))["Collector errors"]
    assert plain.text == "2 failed runs in the last 24 h"                                       # without any recovered run the text is what it always was


# ---- KSEI publication lag (audit stage 1 #7, 20 Nov 2026) ------------------------------------------------------------------

def test_ksei_lag_within_the_assumed_seven_days_is_ok():
    c = st.ksei_lag_check({"month_end": "2026-10-30", "lag_days": 6})
    assert c.level == st.OK and c.name == "KSEI lag" and "6 days" in c.text


def test_ksei_lag_beyond_seven_days_warns():
    c = st.ksei_lag_check({"month_end": "2026-03-31", "lag_days": 9})
    assert c.level == st.WARN and "9 days" in c.text and "7 days" in c.text


def test_ksei_lag_edges_and_backfilled_months():
    assert st.ksei_lag_check({"month_end": "2026-10-30", "lag_days": 7}).level == st.OK
    assert st.ksei_lag_check({"month_end": "2026-10-30", "lag_days": 8}).level == st.WARN
    assert st.ksei_lag_check({"month_end": "2025-12-30", "lag_days": 254}) is None      # backfilled 10 Sep 2026: says nothing
    assert st.ksei_lag_check(None) is None and st.ksei_lag_check({"lag_days": None}) is None


def test_ksei_lag_reaches_the_report():
    c = _by(st.build_checks(_facts(ksei_lag={"month_end": "2026-03-31", "lag_days": 10})))
    assert c["KSEI lag"].level == st.WARN
    assert "KSEI lag" not in _by(st.build_checks(_facts()))


def test_a_saved_quota_reading_is_tagged_with_its_age_and_the_log_now():
    from datetime import datetime, timezone

    from vg import status

    at = datetime(2026, 11, 26, 12, 1, tzinfo=timezone.utc)
    saved = {"remaining": 58320, "limit": 61000, "logged_today": 2700}
    out = status.quota_with_age(saved, at, 10200)
    assert out == {"remaining": 58320, "limit": 61000, "logged_today": 2700, "as_of": at.isoformat(), "logged_now": 10200}
    assert saved == {"remaining": 58320, "limit": 61000, "logged_today": 2700}          # the saved dict is not changed
    assert status.quota_with_age(None, at, 5) is None and status.quota_with_age({}, at, 5) == {}
    assert status.quota_with_age(saved, None, 5) == saved                              # no timestamp: nothing to say about its age
