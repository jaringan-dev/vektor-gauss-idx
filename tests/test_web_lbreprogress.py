"""The LBRE backfill panel on /health: parsing the script's files, the state and the estimate, and that the panel fails alone. DB and files stubbed."""

from datetime import date, datetime, timedelta, timezone

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp  # noqa: E402
from vg.web import lbreprogress as lp  # noqa: E402

from .test_web_ios_ui import client, health  # noqa: E402, F401

WIB = timezone(timedelta(hours=7))
NOW = datetime(2026, 11, 19, 3, 0, tzinfo=WIB)
DONE = "\n".join(f"{s} {e} skip ok errors={n}" for s, e, n in (
    ("2026-04-01", "2026-04-30", 1), ("2026-05-01", "2026-05-31", 1), ("2026-06-01", "2026-06-30", 0), ("2026-07-01", "2026-07-31", 1))) + "\n"
LOG_START = "2026-11-19T02:10:00+07:00 LBRE backfill start: 2023-07-01 .. 2026-03-31, delay 1.5s, daily cap 7000, proxy 127.0.0.1:1081, refetch from 2026-09-25, log x\n"


def _db(recent=130, hour=900, last_minutes_ago=2):
    months = [(date(2026, 4, 1), 888, 883), (date(2026, 5, 1), 800, 795), (date(2026, 6, 1), 860, 856), (date(2026, 7, 1), 881, 879), (date(2026, 3, 1), 300, 300)]
    return {"months": sorted(months), "recent": recent, "hour": hour, "last_fetch": NOW - timedelta(minutes=last_minutes_ago)}


# ---- parsing --------------------------------------------------------------------------------------------------------------------

def test_months_run_newest_first_and_the_done_file_gives_the_finished_months():
    ms = lp.months_between(date(2023, 7, 1), date(2023, 10, 20))
    assert ms == [date(2023, 10, 1), date(2023, 9, 1), date(2023, 8, 1), date(2023, 7, 1)]
    assert lp.months_between(date(2025, 12, 1), date(2026, 1, 5)) == [date(2026, 1, 1), date(2025, 12, 1)]
    assert lp.parse_done(DONE + "garbage\n2026-03-01 2026-03-31 skip try 2: errors\n") == {date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1), date(2026, 7, 1)}


def test_the_count_file_is_summed_per_calendar_day():
    text = "2026-11-18 912\n2026-11-19 880\n2026-11-19 905\nnot a line\n"
    assert lp.parse_count(text, date(2026, 11, 19)) == 1785 and lp.parse_count(text, date(2026, 11, 20)) == 0


def test_the_log_is_read_into_typed_events_and_stop_reasons_are_plain():
    text = LOG_START + "2026-11-19T02:55:00+07:00 chunk 2026-03-01..2026-03-31 (skip) done in 2700s: announcements=900 stored=895 no_table=5\n" \
        "2026-11-19T02:56:00+07:00 WARNING chunk x: 1 single-PDF error(s)\n2026-11-19T02:57:00+07:00 STOP: relay 127.0.0.1:1081 is DOWN. Open it\nnoise\n"
    kinds = [e["kind"] for e in lp.parse_log(text)]
    assert kinds == ["start", "chunk", "warning", "stop"]
    assert lp.stop_reason("STOP: today's cap of 7000 announcements is reached (7012); continue tomorrow")[1] == "warn"
    assert "HTTP 429" in lp.stop_reason("STOP: IDX answered HTTP 429 (rate limit) in chunk x")[0] and lp.stop_reason("STOP: IDX answered HTTP 429")[1] == "bad"
    assert "streak of failed downloads" in lp.stop_reason("STOP: IDX answered HTTP 429 (rate limit) or refused a streak of downloads in chunk x")[0]
    assert lp.stop_reason("STOP: chunk a..b still has errors after 3 tries")[1] == "bad" and lp.stop_reason("STOP: relay 127.0.0.1:1081 is DOWN")[1] == "warn"
    assert lp.stop_reason("STOP: eod.sh is running (it holds the lock)")[1] == "warn" and lp.stop_reason("STOP: something new")[0].startswith("stopped: something new")


# ---- the view ---------------------------------------------------------------------------------------------------------------------

def test_a_working_backfill_shows_months_pace_today_and_a_rough_estimate():
    v = lp.view(_db(), {"done": DONE, "count": "2026-11-19 640\n", "log": LOG_START}, NOW)
    assert v["state"] == "working" and v["level"] == "ok" and v["months_done"] == 4 and v["months_total"] == 41
    assert v["today"] == "640" and v["today_pct"] == 9 and v["hour"] == "900" and v["files"] is True
    assert v["typical"] == "870"                                    # median of the 4 finished months (888, 800, 860, 881), used once 3 have finished
    # 37 months are not finished: March has 300 of ~870, the other 36 have none: 570 + 36 x 870 = 31,890; at 900 an hour ~35 h; 5 days at 7,000 a day
    assert v["remaining"] == "31,890" and "31,890 reports to go" in v["estimate"] and "~35 h" in v["estimate"] and "~5 day(s)" in v["estimate"]
    by = {r["month"]: r for r in v["rows"]}
    assert by["Apr 2026"]["status"] == "done" and by["Mar 2026"]["status"] == "in progress or partial" and by["Feb 2026"]["status"] == "waiting"
    assert [r["month"] for r in v["rows"]][:2] == ["Nov 2026", "Oct 2026"] and v["rows"][-1]["month"] == "Jul 2023"        # newest first
    assert by["Apr 2026"]["pct"] == 100 and by["Mar 2026"]["pct"] == round(300 / 888 * 100)


def test_the_typical_month_stays_the_default_until_three_months_have_finished():
    two = "2026-04-01 2026-04-30 skip ok errors=0\n2026-05-01 2026-05-31 skip ok errors=0\n"
    assert lp.view(_db(), {"done": two, "count": None, "log": LOG_START}, NOW)["typical"] == f"{lp.TYPICAL_REPORTS:,}"


def test_a_stop_in_the_log_is_the_state_whatever_the_rows_say():
    log = LOG_START + "2026-11-19T02:57:00+07:00 STOP: IDX answered HTTP 429 (rate limit) in chunk 2026-02-01..2026-02-28; NOT retried\n"
    v = lp.view(_db(recent=0, hour=0, last_minutes_ago=40), {"done": DONE, "count": None, "log": log}, NOW)
    assert v["state"] == "stopped" and v["level"] == "bad" and "HTTP 429" in v["why"] and v["last_event"]["kind"] == "stop"
    cap = LOG_START + "2026-11-19T02:57:00+07:00 STOP: today's cap of 7000 announcements is reached (7012); continue tomorrow (resumes)\n"
    c = lp.view(_db(recent=0, hour=0, last_minutes_ago=40), {"done": DONE, "count": "2026-11-19 7012\n", "log": cap}, NOW)
    assert c["level"] == "warn" and "daily cap" in c["why"] and c["today_pct"] == 100


def test_finished_and_idle_and_no_log_are_told_apart():
    fin = LOG_START + "2026-11-19T02:58:00+07:00 LBRE backfill finished: 33 chunks, announcements=1 stored=1 no_table=0. Next: x\n"
    assert lp.view(_db(recent=0), {"done": DONE, "count": None, "log": fin}, NOW)["state"] == "finished"
    old = "2026-11-18T20:00:00+07:00 chunk 2026-03-01..2026-03-31 (skip) done in 2700s: announcements=900 stored=895 no_table=5\n"
    idle = lp.view(_db(recent=0, hour=0, last_minutes_ago=300), {"done": DONE, "count": None, "log": old}, NOW)
    assert idle["state"] == "no activity" and idle["level"] == "warn" and "may have ended" in idle["why"] and "5.0 h ago" in idle["why"]
    nolog = lp.view(_db(), None, NOW)                                                  # database only: the files are not on this machine
    assert nolog["state"] == "working" and nolog["files"] is False and nolog["today"] is None and nolog["remaining"] is None and nolog["estimate"] is None
    assert {r["status"] for r in nolog["rows"]} == {"stored", "waiting"}                # without the done file a month is only "stored" or "waiting"
    assert lp.view(_db(recent=0, last_minutes_ago=300), None, NOW)["state"] == "no log here"


def test_nothing_stored_and_no_files_means_no_panel():
    assert lp.view(None, None, NOW) is None and lp.view({"months": [], "recent": 0, "hour": 0, "last_fetch": None}, None, NOW) is None
    only_log = lp.view({"months": [], "recent": 0, "hour": 0, "last_fetch": None}, {"done": None, "count": None, "log": LOG_START}, NOW)
    assert only_log["months_done"] == 0 and only_log["state"] == "working"                 # the log is recent (the run started 50 min ago), nothing stored yet


# ---- the files ----------------------------------------------------------------------------------------------------------------------

def test_the_files_are_read_from_the_scratch_folder_and_a_missing_folder_is_none(tmp_path, monkeypatch):
    assert lp.load_files(tmp_path / "nope") is None
    (tmp_path / "lbre-backfill.done").write_text(DONE, encoding="utf-8")
    (tmp_path / "lbre-backfill.log").write_text(LOG_START, encoding="utf-8")
    f = lp.load_files(tmp_path)
    assert f["done"] == DONE and f["log"] == LOG_START and f["count"] is None
    monkeypatch.setenv("VG_LBRE_DIR", str(tmp_path))
    assert lp.scratch_dir() == tmp_path


def test_a_long_log_is_read_from_its_tail_only(tmp_path):
    big = "x" * 300_000 + "\n" + LOG_START
    (tmp_path / "lbre-backfill.log").write_text(big, encoding="utf-8")
    text = lp.load_files(tmp_path)["log"]
    assert len(text) <= lp.TAIL_BYTES and text.endswith(LOG_START) and [e["kind"] for e in lp.parse_log(text)] == ["start"]


# ---- the page ----------------------------------------------------------------------------------------------------------------------------

def test_health_shows_the_backfill_panel_with_the_state_the_months_and_the_estimate(health, monkeypatch):  # noqa: F811
    webapp._LBRE_CACHE.clear()
    monkeypatch.setattr(lp, "load", lambda: (_db(), {"done": DONE, "count": "2026-11-19 640\n", "log": LOG_START}))
    t = health.get("/health").text
    box = t.split('id="lbre-backfill"')[1].split('id="run-log"')[0]
    assert "LBRE backfill (number of shareholders)" in box and 'aria-label="Reports stored per announcement month"' in box
    assert "Months finished" in box and "PDFs today (cap 7,000)" in box and "Pace, last hour" in box and 'role="progressbar"' in box
    assert "Apr 2026" in box and ">done<" in box and "waiting" in box and "inferred" in box
    assert box.count("<tr>") + box.count("<tr ") >= 41 and "Jul 2023" in box                           # one row per announcement month of the plan


def test_health_still_renders_when_the_backfill_panel_cannot_be_built(health, monkeypatch):  # noqa: F811
    webapp._LBRE_CACHE.clear()

    def boom():
        raise RuntimeError("relation free_float_monthly does not exist")

    monkeypatch.setattr(lp, "load", boom)
    r = health.get("/health")
    assert r.status_code == 200 and "relation free_float_monthly does not exist" in r.text and "Last EOD run" in r.text      # the rest of the page is untouched


def test_health_has_no_backfill_panel_when_there_is_nothing_to_show(health, monkeypatch):  # noqa: F811
    webapp._LBRE_CACHE.clear()
    monkeypatch.setattr(lp, "load", lambda: (None, None))
    assert 'id="lbre-backfill"' not in health.get("/health").text


def test_no_estimate_when_the_last_hour_was_slow_or_the_run_is_not_working_and_a_missing_count_file_means_zero_today():
    slow = lp.view(_db(hour=130), {"done": DONE, "count": None, "log": LOG_START}, NOW)
    assert slow["estimate"] is None and slow["state"] == "working" and slow["today"] == "0" and slow["today_pct"] == 0          # restarted just now: no silly 221 h
    assert lp.view(_db(hour=lp.MIN_PACE), {"done": DONE, "count": None, "log": LOG_START}, NOW)["estimate"]                   # at the limit it is made
    stopped = LOG_START + "2026-11-19T02:57:00+07:00 STOP: relay 127.0.0.1:1081 is DOWN. Open it\n"
    assert lp.view(_db(hour=900), {"done": DONE, "count": None, "log": stopped}, NOW)["estimate"] is None                     # nothing is running
    assert lp.view(_db(hour=900), None, NOW)["today"] is None                                                                 # without the script's files it is unknown
