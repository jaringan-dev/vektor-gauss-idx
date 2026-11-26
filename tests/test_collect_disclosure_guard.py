"""The IDX ownership-disclosure collector stops when IDX refuses (HTTP 403 / 429).

27 Nov 2026: a week-by-week backfill of April 2026 was answered with 403 after ~100 PDFs; the collector only noted each failed PDF and went on asking
for every remaining PDF and day of the chunk (only the wrapper script's own check stopped the next chunk). No database and no network here: the source,
the connection, the archive and the pauses are stubbed."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from vg import collect
from vg.sources.base import DisclosureFetchResult, DisclosureFiling
from vg.sources.idx import IdxAccessBlocked

D = date(2026, 4, 8)


def _filing(i, day=D):
    return DisclosureFiling(ticker=f"T{i:03d}", no_pengumuman=f"LK/{day:%d%m%Y}/{i:04d}/1", filed_at=datetime(day.year, day.month, day.day, 9),
                            filed_date=day, attachments=[{"original_filename": f"f{i}.pdf", "full_save_path": f"https://x/{day:%d%m}/{i}.pdf"}])


class _Cur:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self

    def execute(self, *a, **k):
        pass

    def fetchall(self):
        return []


@pytest.fixture
def rig(monkeypatch):
    """`state`: pdf (callable url -> bytes or raises), n (filings per day), list_error (day -> exception). `seen`: lists asked, pdfs asked, run_log statuses."""
    seen = {"lists": [], "pdfs": [], "log": [], "persisted": []}
    state = {"pdf": lambda url: b"%PDF", "n": 5, "list_error": {}}

    class Src:
        name, tier = "idx_disclosure", 0

        def fetch(self, day):
            seen["lists"].append(day)
            if day in state["list_error"]:
                raise state["list_error"][day]
            return DisclosureFetchResult("ok", day, self.name, self.tier, raw_bytes=b"{}", rows=[_filing(i, day) for i in range(state["n"])])

        def fetch_pdf(self, url):
            seen["pdfs"].append(url)
            return state["pdf"](url)

    monkeypatch.setattr(collect, "IdxDisclosureSource", Src)
    monkeypatch.setattr(collect, "connect", lambda: _Cur())
    monkeypatch.setattr(collect, "_persist_disclosure", lambda cur, res, paths: (seen["persisted"].append(len(res.rows)), len(res.rows))[1])
    monkeypatch.setattr(collect, "_log", lambda cur, sd, status, rows, err, phase="collect_price": seen["log"].append((sd, status, rows, err)))
    monkeypatch.setattr(collect, "_log_error", lambda *a, **k: None)
    monkeypatch.setattr(collect.artifacts, "store", lambda src, d, content, **k: (f"p/{len(seen['pdfs'])}.pdf", "sha", len(content)))
    monkeypatch.setattr(collect.artifacts, "record", lambda *a, **k: None)
    monkeypatch.setattr(collect.time, "sleep", lambda s: None)
    return seen, state


def _refuse_after(n, exc):
    count = {"n": 0}

    def pdf(url):
        count["n"] += 1
        if count["n"] > n:
            raise exc
        return b"%PDF"

    return pdf


def test_what_counts_as_a_refusal():
    assert collect.idx_refused(IdxAccessBlocked("IDX file x unreachable after 3 attempts: HTTP 403"))
    assert collect.idx_refused(RuntimeError("IDX /primary/ListedCompany/GetAnnouncement unreachable after 3 attempts: HTTP 403, content-type 'text/html'"))
    assert collect.idx_refused(RuntimeError("... HTTP 429 ..."))
    assert not collect.idx_refused(ValueError("HTTP 500 from somewhere")) and not collect.idx_refused(OSError("timed out"))


def test_the_first_refused_pdf_stops_the_day_but_the_filings_are_still_stored(rig):
    seen, state = rig
    state["pdf"] = _refuse_after(1, IdxAccessBlocked("IDX file unreachable after 3 attempts: HTTP 403"))
    out = collect.collect_disclosure_day(D)
    assert len(seen["pdfs"]) == 2                                      # the first worked, the second was refused, the other three were never asked
    assert out.status == "blocked" and out.rows == 5 and seen["persisted"] == [5]
    assert "STOPPED: IDX refused a PDF" in out.detail and "3 PDF(s) of this day not requested" in out.detail
    assert seen["log"][-1][1] == "blocked"                             # run_log says so (the status check and the EOD alert read it)


def test_a_429_that_arrives_as_a_plain_error_stops_it_too(rig):
    seen, state = rig
    state["pdf"] = _refuse_after(0, RuntimeError("download failed: HTTP 429"))
    out = collect.collect_disclosure_day(D)
    assert len(seen["pdfs"]) == 1 and out.status == "blocked"


def test_five_downloads_in_a_row_failing_for_any_reason_stop_it_but_scattered_failures_do_not(rig):
    seen, state = rig
    state["n"] = 8
    state["pdf"] = _refuse_after(0, ValueError("truncated body"))
    out = collect.collect_disclosure_day(D)
    assert len(seen["pdfs"]) == collect.DISCLOSURE_PDF_FAIL_STREAK and out.status == "blocked" and "5 PDF downloads in a row failed" in out.detail

    seen2, state2 = rig                                                # failures that are separated by successes never add up
    seen2["pdfs"].clear()
    pattern = iter([False, False, True, False, False, True, False, False])

    def flaky(url):
        if next(pattern):
            return b"%PDF"
        raise ValueError("one bad file")

    state2["pdf"] = flaky
    out2 = collect.collect_disclosure_day(D)
    assert len(seen2["pdfs"]) == 8 and out2.status == "ok" and "STOPPED" not in out2.detail


def test_a_normal_day_is_unchanged(rig):
    seen, _state = rig
    out = collect.collect_disclosure_day(D)
    assert len(seen["pdfs"]) == 5 and out.status == "ok" and out.rows == 5 and out.detail == "" and seen["log"][-1][1] == "ok"


def test_a_refused_announcement_list_is_blocked_not_a_plain_error(rig):
    seen, state = rig
    state["list_error"][D] = RuntimeError("IDX /primary/ListedCompany/GetAnnouncement unreachable after 3 attempts: HTTP 403, content-type 'text/html; charset=UTF-8'")
    out = collect.collect_disclosure_day(D)
    assert out.status == "blocked" and "HTTP 403" in out.detail
    state["list_error"][D] = RuntimeError("some other failure")
    assert collect.collect_disclosure_day(D).status == "error"          # anything that is not a refusal stays an error


def test_a_backfill_stops_at_the_first_refused_day_and_does_not_ask_for_the_next_ones(rig):
    seen, state = rig
    days = [date(2026, 4, 7), date(2026, 4, 8), date(2026, 4, 9), date(2026, 4, 10)]            # Tue Wed Thu Fri
    state["list_error"][days[1]] = RuntimeError("unreachable after 3 attempts: HTTP 403")
    outs = collect.collect_disclosure_range(days[0], days[-1])
    assert [o.status for o in outs] == ["ok", "blocked"] and seen["lists"] == days[:2]           # Thursday and Friday were never requested
    seen["lists"].clear()
    state["list_error"].clear()
    assert [o.status for o in collect.collect_disclosure_range(days[0], days[-1])] == ["ok"] * 4 and len(seen["lists"]) == 4      # no block: every weekday


def test_the_backfill_stops_on_a_refused_pdf_too(rig):
    seen, state = rig
    state["pdf"] = _refuse_after(2, IdxAccessBlocked("HTTP 403"))
    outs = collect.collect_disclosure_range(date(2026, 4, 7), date(2026, 4, 10))
    assert [o.status for o in outs] == ["blocked"] and len(seen["lists"]) == 1


def test_the_command_exits_2_and_says_where_it_stopped(monkeypatch, capsys):
    import vg.__main__ as cli

    blocked = collect.CollectOutcome(date(2026, 4, 10), "blocked", 0, "IDX list unreachable: HTTP 403")
    monkeypatch.setattr(collect, "collect_disclosure_range", lambda s, e: [collect.CollectOutcome(date(2026, 4, 9), "ok", 11, ""), blocked])
    assert cli.main(["collect-disclosure", "--backfill", "2026-04-08", "2026-04-14"]) == 2
    out = capsys.readouterr().out
    assert "STOPPED: IDX refused the request on 2026-04-10" in out and "not requested" in out and "run the same command again" in out
    monkeypatch.setattr(collect, "collect_disclosure_range", lambda s, e: [collect.CollectOutcome(date(2026, 4, 9), "ok", 11, "")])
    assert cli.main(["collect-disclosure", "--backfill", "2026-04-08", "2026-04-09"]) == 0
    monkeypatch.setattr(collect, "collect_disclosure_day", lambda d: blocked)
    assert cli.main(["collect-disclosure", "--date", "2026-04-10"]) == 2
