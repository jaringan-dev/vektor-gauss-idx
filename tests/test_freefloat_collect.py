"""freefloat.collect: pacing and the IDX rate limit (HTTP 429). No database, no network: connect, the announcement list and the PDF fetch are
stubbed. 18 Nov 2026: a long backfill drew 429 on the home IP (shared with the EOD) and `collect` kept asking, counting each as an error."""

from datetime import date, datetime

import pytest

from vg import freefloat as ff
from vg.sources.idx import IdxAccessBlocked

R429 = IdxAccessBlocked("IDX file x unreachable after 3 attempts: HTTP 429, content-type 'text/html' (not a PDF)")
R403 = IdxAccessBlocked("IDX file x unreachable after 3 attempts: HTTP 403, content-type 'text/html' (not a PDF)")


class _Cur:
    fail_ticker = None                                  # the INSERT of this ticker raises, like a database that refuses one row
    inserts: list = []  # noqa: RUF012
    months: dict = {}  # noqa: RUF012                  # ticker -> month_end it was stored under

    def execute(self, sql="", params=None, *a, **k):
        if "INSERT INTO free_float_monthly" in sql:
            _Cur.inserts.append(params["t"])
            _Cur.months[params["t"]] = params["m"]
            if params["t"] == _Cur.fail_ticker:
                raise ValueError("integer out of range")

    def fetchall(self):
        return []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Conn:
    commits = 0

    def cursor(self):
        return _Cur()

    def transaction(self):                              # psycopg's savepoint context manager: exceptions inside propagate
        return _Cur()

    def commit(self):
        _Conn.commits += 1

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _ann(ticker, day):
    return {"ticker": ticker, "no": f"{ticker}-1", "at": datetime(day.year, day.month, day.day, 8), "urls": [f"https://x/{ticker}.pdf"], "correction": False}


@pytest.fixture
def rig(monkeypatch):
    """Two weekdays (Mon 16 and Tue 17 Nov 2026), two announcements each; `calls` records what was asked of IDX."""
    import vg.db
    import vg.engine
    import vg.sources.disclosure as disc

    calls = {"lists": [], "pdfs": [], "sleeps": []}
    plan = {"list": {}, "pdf": {}}          # day -> exception to raise / ticker -> exception to raise

    class Src:
        def __init__(self, *a, **k):
            pass

        def fetch_pdf(self, url):
            t = url.rsplit("/", 1)[1][:-4]
            calls["pdfs"].append(t)
            if t in plan["pdf"]:
                raise plan["pdf"][t]
            return b"%PDF-fake"

    def announcements(src, day, cur=None):
        calls["lists"].append(day)
        if day in plan["list"]:
            raise plan["list"][day]
        return [_ann("AAAA", day), _ann("BBBB", day)] if "n" not in plan else [_ann(f"T{i:03d}", day) for i in range(plan["n"])]

    _Conn.commits = 0
    _Cur.fail_ticker, _Cur.inserts = None, []
    monkeypatch.setattr(vg.db, "connect", lambda: _Conn())
    monkeypatch.setattr(vg.engine, "_log", lambda *a, **k: None)
    monkeypatch.setattr(disc, "IdxDisclosureSource", Src)
    monkeypatch.setattr(ff, "_announcements", announcements)
    monkeypatch.setattr(ff, "_archive", lambda *a, **k: None)
    monkeypatch.setattr(ff, "_pdf_text", lambda blob: "no table here")          # parse_lbre -> None: counted as no_table
    monkeypatch.setattr(ff.time, "sleep", lambda s: calls["sleeps"].append(s))
    return calls, plan


D1, D2 = date(2026, 11, 16), date(2026, 11, 17)


def test_rate_limited_is_true_only_for_http_429():
    assert ff.rate_limited(R429) and not ff.rate_limited(R403) and not ff.rate_limited(ValueError("HTTP 500"))


def test_a_429_on_a_pdf_stops_the_whole_run_at_once_and_keeps_what_was_committed(rig):
    calls, plan = rig
    plan["pdf"]["AAAA"] = R429
    s = ff.collect(D1, D2)
    assert s["blocked"] == 1 and calls["pdfs"] == ["AAAA"] and calls["lists"] == [D1]       # no second PDF, no second day
    assert _Conn.commits == 1                                                                # the day's work is committed, not lost


def test_a_429_on_the_announcement_list_stops_before_the_next_day(rig):
    calls, plan = rig
    plan["list"][D1] = R429
    s = ff.collect(D1, D2)
    assert s["blocked"] == 1 and calls["lists"] == [D1] and calls["pdfs"] == [] and s["errors"] == 1


def test_a_403_or_a_bad_pdf_is_still_just_an_error_and_the_run_goes_on(rig):
    calls, plan = rig
    plan["pdf"]["AAAA"] = R403
    s = ff.collect(D1, D2)
    assert s["blocked"] == 0 and s["errors"] == 2 and calls["lists"] == [D1, D2] and calls["pdfs"].count("BBBB") == 2


def test_the_pause_between_pdfs_is_the_default_or_the_one_asked_for(rig):
    calls, _ = rig
    ff.collect(D1, D1)
    assert set(calls["sleeps"]) == {ff.REQUEST_DELAY} and len(calls["sleeps"]) == 2
    calls["sleeps"].clear()
    ff.collect(D1, D1, delay=2.5)
    assert set(calls["sleeps"]) == {2.5}


def test_the_cli_passes_the_delay_and_exits_2_on_a_429(monkeypatch, capsys):
    from vg import __main__ as cli

    seen = {}

    def fake(start, end, *, refetch=False, delay=None):
        seen.update(delay=delay, refetch=refetch)
        return {"errors": 1, "stored": 5, "blocked": 1}

    monkeypatch.setattr(ff, "collect", fake)
    assert cli.main(["collect-free-float", "--backfill", "2026-03-01", "2026-03-31", "--delay", "1.5", "--refetch"]) == 2
    assert seen == {"delay": 1.5, "refetch": True} and "'blocked': 1" in capsys.readouterr().out
    monkeypatch.setattr(ff, "collect", lambda *a, **k: {"errors": 0, "stored": 5, "blocked": 0})
    assert cli.main(["collect-free-float", "--recent", "3"]) == 0


def _figures(**over):
    base = {"free_float_shares": 100.0, "listed_shares": 400.0, "free_float_pct": 25.0, "prev_free_float_shares": 100.0, "prev_listed_shares": 400.0,
            "holders_sid": 1200, "consistent": True, "holders": 1200, "holders_prev": 1100, "holders_basis": "pemilik_sid"}
    base.update(over)
    return ff.LbreFigures(**base)


def test_one_announcement_the_database_refuses_is_counted_and_skipped_and_the_rest_of_the_day_is_stored(rig, monkeypatch):
    """18 Nov 2026: BALI's holder figure overflowed an INT column and the exception killed the whole chunk (and, retried, the whole backfill)."""
    monkeypatch.setattr(ff, "parse_lbre", lambda text: _figures())
    _Cur.fail_ticker = "AAAA"
    s = ff.collect(D1, D1)
    assert s["errors"] == 1 and s["stored"] == 1                                                   # AAAA refused and counted, BBBB stored
    assert _Cur.inserts == ["AAAA", "BBBB"] and s["blocked"] == 0 and _Conn.commits == 1          # BBBB was still tried and the day was still committed


def test_a_good_day_stores_every_announcement_and_counts_an_inconsistent_figure_only_when_it_was_stored(rig, monkeypatch):
    monkeypatch.setattr(ff, "parse_lbre", lambda text: _figures(consistent=False))
    s = ff.collect(D1, D1)
    assert s["stored"] == 2 and s["errors"] == 0 and s["inconsistent"] == 2
    _Cur.fail_ticker, _Cur.inserts = "AAAA", []
    s2 = ff.collect(D2, D2)
    assert s2["stored"] == 1 and s2["inconsistent"] == 1 and s2["errors"] == 1


# ---- a streak of failed downloads is an IDX refusal, not 8 independent errors (19 Nov 2026) ------------------------------------------------

def test_a_streak_of_failed_downloads_stops_the_run_as_blocked_with_the_reason(rig):
    """19 Nov 2026: after ~5 h and ~5,000 PDFs a chunk went on asking while almost every download failed (7 s each) and only 20 of ~900 PDFs were stored."""
    calls, plan = rig
    plan["n"] = 30
    for i in range(30):
        plan["pdf"][f"T{i:03d}"] = R403
    s = ff.collect(D1, D2)
    assert s["blocked"] == 1 and len(calls["pdfs"]) == ff.MAX_FETCH_STREAK and calls["lists"] == [D1]            # it asked 8 times, not 60
    assert "8 downloads in a row failed" in s["why"] and "HTTP 403" in s["why"] and s["errors"] == 8


def test_a_good_download_resets_the_streak_so_scattered_failures_never_stop_the_run(rig):
    calls, plan = rig
    plan["n"] = 40
    for i in range(0, 40, 2):                                   # every other download fails: 20 errors, never 8 in a row
        plan["pdf"][f"T{i:03d}"] = R403
    s = ff.collect(D1, D1)
    assert s["blocked"] == 0 and s["errors"] == 20 and len(calls["pdfs"]) == 40 and s["why"] == ""


def test_a_file_that_downloaded_but_cannot_be_read_does_not_count_toward_the_streak(rig, monkeypatch):
    calls, plan = rig
    plan["n"] = 20
    monkeypatch.setattr(ff, "_pdf_text", lambda blob: (_ for _ in ()).throw(ValueError("not a pdf")))             # the download itself worked
    s = ff.collect(D1, D1)
    assert s["blocked"] == 0 and s["errors"] == 20 and len(calls["pdfs"]) == 20


def test_a_429_still_stops_at_once_and_says_why(rig):
    calls, plan = rig
    plan["n"] = 30
    plan["pdf"]["T000"] = R429
    s = ff.collect(D1, D1)
    assert s["blocked"] == 1 and len(calls["pdfs"]) == 1 and "HTTP 429" in s["why"]


def test_the_http_session_is_renewed_every_so_many_downloads(rig, monkeypatch):
    calls, plan = rig
    plan["n"] = 10
    resets = []
    monkeypatch.setattr(ff, "SESSION_REFRESH_EVERY", 4)
    import vg.sources.idx as idxmod
    monkeypatch.setattr(idxmod, "reset_session", lambda: resets.append(len(calls["pdfs"])))
    ff.collect(D1, D1)
    assert resets == [4, 8]


def test_idx_reset_session_clears_the_shared_session():
    import vg.sources.idx as idxmod

    idxmod._cffi_session, idxmod._cffi_warm = object(), True
    idxmod.reset_session()
    assert idxmod._cffi_session is None and idxmod._cffi_warm is False


# ---- one announcement with several attachments: a usable holder block wins over a printed 0 (BWPT, Sep-2026) ---------------------------------

def _two_attachments(monkeypatch, rig, figs):
    """The announcement of AAAA has two PDFs; `figs` are what parse_lbre says about them in order. Returns what was inserted and which PDFs were downloaded."""
    calls, _plan = rig
    seen = []
    orig = _Cur.execute

    def spy(self, sql="", params=None, *a, **k):
        if "INSERT INTO free_float_monthly" in sql:
            seen.append(params)
        return orig(self, sql, params, *a, **k)

    monkeypatch.setattr(_Cur, "execute", spy)
    monkeypatch.setattr(ff, "_announcements", lambda src, day, cur=None: [{"ticker": "AAAA", "no": "A-1", "at": datetime(day.year, day.month, day.day, 8),
                                                                           "urls": ["https://x/a.pdf", "https://x/b.pdf"], "correction": False}])
    it = iter(figs)
    monkeypatch.setattr(ff, "parse_lbre", lambda text: next(it))
    stats = ff.collect(D1, D1)
    return stats, seen, calls["pdfs"]


def test_a_printed_zero_in_the_first_attachment_is_replaced_by_a_usable_second_one(rig, monkeypatch):
    zero = _figures(holders_sid=None, holders=None, holders_prev=None, holders_basis=None)
    good = _figures(holders_sid=36585, holders=36585, holders_prev=36195)
    stats, seen, pdfs = _two_attachments(monkeypatch, rig, [zero, good])
    assert pdfs == ["a", "b"] and stats["stored"] == 1 and len(seen) == 1
    assert (seen[0]["sid"], seen[0]["h"], seen[0]["hp"], seen[0]["url"]) == (36585, 36585, 36195, "https://x/b.pdf")


def test_a_usable_first_attachment_is_enough_and_the_second_is_never_downloaded(rig, monkeypatch):
    stats, seen, pdfs = _two_attachments(monkeypatch, rig, [_figures(), _figures(holders=1, holders_sid=1)])
    assert pdfs == ["a"] and seen[0]["h"] == 1200 and seen[0]["url"] == "https://x/a.pdf"


def test_when_no_attachment_has_a_usable_block_the_first_is_stored_as_before(rig, monkeypatch):
    zero = _figures(holders_sid=None, holders=None, holders_prev=None, holders_basis=None)
    stats, seen, pdfs = _two_attachments(monkeypatch, rig, [zero, zero])
    assert pdfs == ["a", "b"] and seen[0]["url"] == "https://x/a.pdf" and seen[0]["h"] is None and stats["stored"] == 1


def test_a_usable_attachment_of_another_report_is_not_taken(rig, monkeypatch):
    zero = _figures(holders_sid=None, holders=None, holders_prev=None, holders_basis=None)
    stats, seen, pdfs = _two_attachments(monkeypatch, rig, [zero, _figures(free_float_shares=90.0, free_float_pct=22.5)])
    assert seen[0]["url"] == "https://x/a.pdf" and seen[0]["h"] is None


# ---- run_log says what happened (review 13 Dec 2026) -------------------------------------------------------------------------------------

def _stats(**kw):
    base = {"stored": 0, "no_table": 0, "errors": 0, "first_error": ""}
    return {**base, **kw}


def test_run_status_is_ok_only_when_nothing_failed_and_most_reports_were_read():
    assert ff.run_status(_stats(stored=890)) == ("ok", None)
    assert ff.run_status(_stats(stored=880, no_table=10)) == ("ok", "10 of 890 read announcements had no free-float table")
    assert ff.run_status(_stats(stored=3, no_table=95))[0] == "partial"          # most reports unreadable: the parser, not IDX
    assert ff.run_status(_stats()) == ("ok", None)                               # nothing announced: nothing to say
    st, note = ff.run_status(_stats(stored=5, errors=2, first_error="download AAAA: HTTPError: 403"))
    assert st == "partial" and note == "2 fetch/parse errors (first: download AAAA: HTTPError: 403)"


def test_a_run_where_no_pdf_has_a_table_is_logged_partial_and_says_so(rig, monkeypatch):
    import vg.engine

    logged = []
    monkeypatch.setattr(vg.engine, "_log", lambda *a, **k: logged.append(a))
    s = ff.collect(D1, D2)                              # the rig's PDFs have no table
    assert s["no_table"] == 4 and s["stored"] == 0 and s["errors"] == 0
    _cur, phase, _end, status, rows, note = logged[0]
    assert (phase, status, rows) == ("collect_free_float", "partial", 0)
    assert note == "4 of 4 read announcements had no free-float table"


def test_the_first_error_text_reaches_run_log(rig, monkeypatch):
    import vg.engine

    logged = []
    monkeypatch.setattr(vg.engine, "_log", lambda *a, **k: logged.append(a))
    monkeypatch.setattr(ff, "parse_lbre", lambda text: _figures())
    _Cur.fail_ticker = "AAAA"
    s = ff.collect(D1, D1)
    assert s["errors"] == 1 and s["first_error"].startswith("store AAAA: ")
    assert logged[0][3] == "partial" and "(first: store AAAA: " in logged[0][5]


def test_a_month_that_ends_after_the_announcement_is_not_stored_and_is_counted(rig, monkeypatch):
    """KAEF 5 Feb 2026 printed 'berakhir pada 31 Agustus 2027': it was stored as Aug 2027 and January 2026 was missing (13 Dec 2026)."""
    import vg.engine

    logged = []
    monkeypatch.setattr(vg.engine, "_log", lambda *a, **k: logged.append(a))
    monkeypatch.setattr(ff, "parse_lbre", lambda text: _figures())
    monkeypatch.setattr(ff, "_pdf_text", lambda blob: "Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada 31 Agustus 2027")
    _Cur.months = {}
    s = ff.collect(D1, D1)                                                      # announced 16 Nov 2026
    assert s["stored"] == 2 and s["month_rejected"] == 2 and s["month_guessed"] == 2
    assert _Cur.months == {"AAAA": date(2026, 10, 31), "BBBB": date(2026, 10, 31)}  # the month before the announcement
    assert "2 reports named a month that ends after their announcement (not used)" in logged[0][5]
    assert "2 reports named no month (month before the announcement used)" in logged[0][5]


def test_run_status_says_how_many_months_got_their_year_fixed():
    status, note = ff.run_status({**_stats(stored=890), "month_year_fixed": 4, "month_over_period": 2, "month_stale": 1})
    assert status == "ok" and note == ("2 reports' period sentence disagreed with their attachment file names (expected month used); "
                                       "1 reports' period sentence named a month over a year old (stale template, not used); "
                                       "4 reports named the expected month with an earlier year (expected month used)")
