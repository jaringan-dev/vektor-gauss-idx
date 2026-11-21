"""Audit batch 4 (21 Nov 2026, audit stage 3 #2-#3): the restore check, the v2 outcomes, the data-quality flags, the nightly edge inference
and paper-update can no longer fail without a visible check."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from vg import status as st
from vg import watch

SESSION = date(2026, 11, 20)
NOW = datetime(2026, 11, 21, 8, 0)


def _inputs(ok=None, last=None):
    all_ok = {p: SESSION for p, _l, _c in watch.DAILY}
    all_ok.update({p: date(2026, 11, 20) for p, *_ in watch.PERIODIC})
    all_ok.update(ok or {})
    return watch.WatchInputs(now=NOW, session=SESSION, sessions=[SESSION], last_ok=all_ok, last_run=last or {})


def test_the_v2_outcomes_and_the_flags_are_daily_collections():
    phases = {p for p, _l, _c in watch.DAILY}
    assert {"backfill_outcomes2", "flag_signals"} <= phases
    out = watch.assess(_inputs(ok={"backfill_outcomes2": date(2026, 11, 19)}))
    assert out[0][0] == "warn" and "signal outcomes v2 (last good run 19 Nov)" in out[0][2]


def _restore(out):
    return [o for o in out if o[1] == "Collector: backup restore check"]


def test_a_failed_restore_check_is_bad_at_once():
    assert ("restore_check", "backup restore check", 8, 15, True) in watch.PERIODIC
    out = watch.assess(_inputs(ok={"restore_check": date(2026, 11, 18)},
                               last={"restore_check": ("error", date(2026, 11, 20), "vg_2026-11-20.dump.gpg: trade_flow_1m 903673/988825")}))
    r = _restore(out)
    assert r and r[0][0] == "bad" and "did not pass" in r[0][2] and "trade_flow_1m 903673/988825" in r[0][2]


def test_skipped_for_disk_warns_at_once_even_after_a_recent_pass():
    out = watch.assess(_inputs(ok={"restore_check": date(2026, 11, 19)},
                               last={"restore_check": ("skipped", SESSION, "skipped: / has 12 GB free, a restore needs ~15 GB")}))
    r = _restore(out)
    assert r == [("warn", "Collector: backup restore check",
                  "last run on 20 Nov was skipped: skipped: / has 12 GB free, a restore needs ~15 GB")]


def test_deferred_is_silent_while_a_pass_is_recent():
    out = watch.assess(_inputs(ok={"restore_check": date(2026, 11, 15)},
                               last={"restore_check": ("deferred", SESSION, "skipped: market hours")}))
    assert _restore(out) == []                                            # 6 days since the last pass: the Sunday job will do it


def test_deferred_does_not_hide_that_no_check_passed_for_more_than_8_days():
    out = watch.assess(_inputs(ok={"restore_check": date(2026, 11, 12)},
                               last={"restore_check": ("deferred", SESSION, "skipped: market hours")}))
    r = _restore(out)
    assert r and r[0][0] == "warn" and "last good run 9 days ago" in r[0][2] and "deferred" in r[0][2]
    out = watch.assess(_inputs(ok={"restore_check": date(2026, 11, 13)}))      # exactly 8 days: not yet
    assert _restore(out) == []
    out = watch.assess(_inputs(ok={"restore_check": date(2026, 11, 5)}))       # 16 days: bad
    assert _restore(out)[0][0] == "bad"


def test_a_restore_check_that_never_passed_warns():
    inp = _inputs()
    inp.last_ok.pop("restore_check")
    assert ("warn", "Collector: backup restore check", "has never passed") in watch.assess(inp)


def test_the_warning_reaches_the_telegram_status():
    checks = st.build_checks({"now": datetime(2026, 11, 21, 8, 0, tzinfo=timezone(timedelta(hours=7))), "errors": [], "strip": [],
                              "failed_24h": {}, "blocked_24h": 0,
                              "watch": [("warn", "Collector: backup restore check", "last run on 20 Nov was skipped: / has 12 GB free")]})
    level, text = st.telegram_text({"now": datetime(2026, 11, 21, 8, 0, tzinfo=timezone(timedelta(hours=7)))}, checks, "morning")
    assert level == st.WARN and "backup restore check" in text and "12 GB free" in text
    assert not st.should_be_silent(level, "evening")


def test_corporate_actions_keep_their_age_rule_only():
    out = watch.assess(_inputs(last={"collect_corpactions": ("error", SESSION, "boom")}))
    assert not any(o[1] == "Collector: corporate actions" for o in out)


# ---- the nightly edge inference snapshot ------------------------------------------------------------------------------------------

STATUS_NOW = datetime(2026, 11, 23, 8, 0, tzinfo=timezone(timedelta(hours=7)))   # Monday morning


def _facts(hours_ago):
    iso = (STATUS_NOW - timedelta(hours=hours_ago)).isoformat()
    return {"now": STATUS_NOW, "errors": [], "strip": [], "failed_24h": {}, "blocked_24h": 0,
            "snapshots": {"edge_inference_v1": iso}}


def test_the_edge_inference_snapshot_age_is_checked():
    by = {c.name: c for c in st.build_checks(_facts(hours_ago=60))}           # Friday night run, read on Monday morning
    assert by["Edge inference (nightly)"].level == st.OK
    by = {c.name: c for c in st.build_checks(_facts(hours_ago=24 * 5))}
    assert by["Edge inference (nightly)"].level == st.WARN and "5 days ago" in by["Edge inference (nightly)"].text


def test_the_status_query_reads_the_edge_inference_snapshot():
    import inspect
    assert "'edge_inference_v1'" in inspect.getsource(st._run_log_facts)


# ---- run_log for steps without a collector of their own ---------------------------------------------------------------------------

def test_run_logged_writes_ok_with_rows_and_error_on_failure(monkeypatch):
    pytest.importorskip("psycopg")
    from vg import __main__ as cli
    from vg import collect

    logged = []
    monkeypatch.setattr(collect, "_log", lambda cur, day, status, rows, err, phase: logged.append((phase, status, rows, err)))
    monkeypatch.setattr(collect, "_log_error", lambda day, exc, phase: logged.append((phase, "error", 0, f"{type(exc).__name__}: {exc}")))

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def cursor(self):
            return self

    monkeypatch.setattr(cli, "connect", lambda: _Conn())
    assert cli._run_logged("paper_update", lambda: 5, lambda r: r) == 5
    with pytest.raises(RuntimeError):
        cli._run_logged("edge_inference", lambda: (_ for _ in ()).throw(RuntimeError("db gone")))
    assert logged == [("paper_update", "ok", 5, None), ("edge_inference", "error", 0, "RuntimeError: db gone")]


def test_paper_update_and_the_saved_edge_inference_go_through_it():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "src" / "vg" / "__main__.py").read_text(encoding="utf-8")
    assert '_run_logged("paper_update", paper.update_paper_trades' in src
    assert '_run_logged("edge_inference", _run_and_save) if args.save' in src


def test_the_hermes_stock_skill_reads_outcome_v2_and_names_the_sample():
    from pathlib import Path
    skill = (Path(__file__).resolve().parents[1] / "deploy" / "hermes" / "skills" / "vektor-gauss" / "vg-analisa-saham" / "SKILL.md").read_text(encoding="utf-8")
    assert "ret2_h5" in skill and "BUKAN catatan forward test" in skill
    assert "close, ret_h5 FROM signal_log" not in skill
    from vg.engine import FREEZE_SINCE
    assert f"DATE '{FREEZE_SINCE.isoformat()}'" in skill                      # the skill's cut-off is the code's freeze date


def test_the_sql_tool_tells_the_agent_what_signal_log_and_month_end_are_not():
    from vg import opsmcp
    doc = " ".join((opsmcp.sql_baca.__doc__ or "").split())
    assert "signal_log sejak 9 Nov 2026 BUKAN catatan forward" in doc and "month_end bukan tanggal data tersedia" in doc
