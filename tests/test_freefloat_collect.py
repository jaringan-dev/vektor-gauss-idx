"""freefloat.collect: pacing and the IDX rate limit (HTTP 429). No database, no network: connect, the announcement list and the PDF fetch are
stubbed. 18 Nov 2026: a long backfill drew 429 on the home IP (shared with the EOD) and `collect` kept asking, counting each as an error."""

from datetime import date, datetime

import pytest

from vg import freefloat as ff
from vg.sources.idx import IdxAccessBlocked

R429 = IdxAccessBlocked("IDX file x unreachable after 3 attempts: HTTP 429, content-type 'text/html' (not a PDF)")
R403 = IdxAccessBlocked("IDX file x unreachable after 3 attempts: HTTP 403, content-type 'text/html' (not a PDF)")


class _Cur:
    def execute(self, *a, **k):
        pass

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
        return [_ann("AAAA", day), _ann("BBBB", day)]

    _Conn.commits = 0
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
