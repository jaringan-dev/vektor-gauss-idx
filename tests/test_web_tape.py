"""The live trade list on /running-trade (src/vg/web/tape.py): input cleaning, shaping, the JSON route and the panels, with the database stubbed."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import tape  # noqa: E402
from ._assets import inline_assets  # noqa: E402

WIB = tape.WIB
NOW = datetime(2026, 11, 12, 10, 0, 43, tzinfo=WIB)
DAY = date(2026, 11, 12)


def row(i, at=time(9, 15, 32), ticker="BBCA", side="B", price=10250, lots=50, value=512_500_000, big=True, recv=None):
    return (i, DAY, at, ticker, side, price, lots, value, big, recv or NOW - timedelta(seconds=3))


# ---- input cleaning ---------------------------------------------------------------------------------------------------------------

def test_inputs_fall_back_to_safe_defaults():
    assert tape.clean_after("123") == 123 and tape.clean_after("-5") == 0 and tape.clean_after("x") == 0 and tape.clean_after(None) == 0
    assert tape.clean_after(str(2**70)) == 0                              # bigger than a bigint: not a cursor
    assert tape.clean_min("500") == "500" and tape.clean_min("1e9; drop") == "all" and tape.clean_min(None) == "all"
    assert tape.min_value("all") == 0 and tape.min_value("100") == 100e6 and tape.min_value("500") == 500e6
    assert tape.clean_side("b") == "B" and tape.clean_side("S") == "S" and tape.clean_side("X") == "" and tape.clean_side(None) == ""
    assert tape.clean_limit("20") == 20 and tape.clean_limit("0") == 1 and tape.clean_limit("99999") == tape.MAX_ROWS and tape.clean_limit("x") == tape.FIRST_ROWS
    assert tape.clean_stock(" bbca ") == "BBCA" and tape.clean_stock("BBCA'; --") is None


# ---- shaping ------------------------------------------------------------------------------------------------------------------------

def test_a_row_is_shaped_for_the_page_and_the_api():
    (r,) = tape.build_rows([row(7, price=10250.0, lots=1234.0, value=635_000_000.0)])
    assert r == {"id": 7, "at": "09:15:32", "ticker": "BBCA", "side": "buy", "price": "10,250", "lots": "1,234", "value": "635M", "big": True}
    assert tape.build_rows([row(8, side="S", value=1_020_000.0, big=False)])[0]["side"] == "sell"


def test_freshness_tells_live_idle_past_and_nothing_apart():
    assert tape.freshness(None, None, NOW)["state"] == "none"
    live = tape.freshness(DAY, NOW - timedelta(seconds=3), NOW)
    assert live["state"] == "live" and live["live"] and live["delay"] == 3
    idle = tape.freshness(DAY, NOW - timedelta(seconds=600), NOW)
    assert idle["state"] == "idle" and not idle["live"] and idle["delay"] == 600
    past = tape.freshness(DAY - timedelta(days=1), NOW - timedelta(hours=20), NOW)
    assert past["state"] == "past" and not past["live"] and past["delay"] is None


def test_the_api_body_carries_rows_cursor_and_state():
    raw = {"day": DAY, "rows": [row(9), row(8)], "last_id": 9, "updated": NOW - timedelta(seconds=2)}
    body = tape.build_api(raw, NOW)
    assert [r["id"] for r in body["rows"]] == [9, 8] and body["last_id"] == 9 and body["live"] and body["state"] == "live" and body["day"] == "2026-11-12"
    empty = tape.build_api({"day": None, "rows": [], "last_id": 0, "updated": None}, NOW)
    assert empty["rows"] == [] and empty["day"] is None and empty["state"] == "none"


def test_the_panel_view_marks_the_chosen_filters():
    raw = {"day": DAY, "rows": [row(1)], "last_id": 1, "updated": NOW}
    v = tape.build_view(raw, {"day": DAY, "rows": [row(1)], "n": 1}, NOW, minimum="100", side="S", ticker="BBCA")
    assert [m["key"] for m in v["mins"] if m["on"]] == ["100"] and [s["key"] for s in v["sides"] if s["on"]] == ["S"]
    assert v["big_day"] == "2026-11-12" and v["big_n"] == 1 and len(v["big"]) == 1 and v["ticker"] == "BBCA"


def test_the_module_never_opens_a_connection_to_the_feed_and_only_reads():
    """The feed allows ONE connection per account and a second one takes over the recorder's (close 4408): this module only reads the database."""
    src = Path(tape.__file__).read_text(encoding="utf-8")
    code = re.sub(r'""".*?"""', "", src, flags=re.S)
    for bad in ("websockets", "ws_connect", "feed_api_key", "X-API-Key", "httpx", "requests"):
        assert bad not in code, bad
    assert "FROM trade_tape" in code and "INSERT" not in code and "UPDATE" not in code and "DELETE" not in code


# ---- the load queries (a scripted cursor) ---------------------------------------------------------------------------------------

class Cur:
    def __init__(self, answers, log):
        self.answers, self.log, self._next = list(answers), log, None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=()):
        self.log.append((" ".join(sql.split()), tuple(args)))
        self._next = self.answers.pop(0)

    def fetchone(self):
        return self._next

    def fetchall(self):
        return self._next


class Conn(Cur):
    def cursor(self):
        return self


def _db(monkeypatch, answers):
    log = []
    import vg.db as db

    monkeypatch.setattr(db, "connect", lambda: Conn(answers, log))
    return log


def test_load_filters_by_value_side_and_stock_and_keeps_the_cursor_ahead_of_every_returned_row(monkeypatch):
    log = _db(monkeypatch, [(DAY,), (5, NOW), [row(7), row(6)]])        # the table says 5, but a later statement saw row 7
    out = tape.load(3, 500e6, "B", "BBCA", 50)
    sql, args = log[2]
    assert "session_date = %s AND id > %s AND value >= %s AND side = %s AND ticker = %s ORDER BY id DESC LIMIT %s" in sql
    assert args == (DAY, 3, 500e6, "B", "BBCA", 50)
    assert out["last_id"] == 7 and out["day"] == DAY                    # never behind a row we returned
    assert "recv_at" in log[1][0]


def test_load_with_no_filters_has_no_extra_conditions_and_an_empty_table_is_not_an_error(monkeypatch):
    log = _db(monkeypatch, [(DAY,), (None, None), []])
    out = tape.load(0, 0.0, "", None, 10)
    assert "value >=" not in log[2][0] and "side =" not in log[2][0] and "ticker =" not in log[2][0]
    assert out["rows"] == [] and out["last_id"] == 0
    _db(monkeypatch, [(None,)])
    assert tape.load(0, 0.0, "", None, 10) == {"day": None, "rows": [], "last_id": 0, "updated": None}


def test_the_big_trades_of_a_session_are_counted_and_capped(monkeypatch):
    log = _db(monkeypatch, [(DAY,), (250,), [row(1)]])
    out = tape.load_big(None, "BBCA")
    assert "max(session_date) FROM trade_tape WHERE big" in log[0][0]
    assert "big AND session_date = %s AND ticker = %s" in log[1][0] and out["n"] == 250 and len(out["rows"]) == 1
    assert log[2][1][-1] == tape.BIG_ROWS


# ---- the routes -------------------------------------------------------------------------------------------------------------------------

from fastapi.testclient import TestClient  # noqa: E402

from vg.web import app as webapp  # noqa: E402
from vg.web import freshness as fresh_mod  # noqa: E402
from vg.web import runtrade as rt  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    eod = date(2026, 10, 30)
    days = [eod - timedelta(days=i) for i in range(30) if (eod - timedelta(days=i)).weekday() < 5]
    healthy = fresh_mod.FreshInputs(today=date(2026, 10, 31), eod_date=eod, price_counts={d: 962 for d in days}, broker_counts={d: 190 for d in days},
                                    ksei_month_end=date(2026, 9, 30))
    monkeypatch.setattr(fresh_mod, "load_inputs", lambda today=None: healthy)
    for c in (webapp._STRIP_CACHE, webapp._LIVE_CACHE, webapp._TAPE_CACHE):
        c.clear()
    return TestClient(webapp.app)


def _stub_minutes(monkeypatch):
    today = datetime.now(WIB).date()
    monkeypatch.setattr(rt, "load_days", lambda: [today])
    monkeypatch.setattr(rt, "load", lambda d, w, t: {"day": today, "last_minute": 600, "updated": datetime.now(WIB) - timedelta(seconds=5), "lo": 586,
                                                    "tape": [(600, 300e6, 100e6, 50, 12)], "stocks": [("BBBB", 300e6, 100e6, 30, 20, 3e3, 1e3, 5e7, 100.0, 105.0)],
                                                    "series": []})


def _stub_tape(monkeypatch, rows, big=(), updated_ago=2):
    today = datetime.now(WIB).date()
    seen = []

    def load(after, minimum, side, ticker, limit):
        seen.append((after, minimum, side, ticker, limit))
        keep = [r for r in rows if r[0] > after]
        return {"day": today, "rows": keep, "last_id": max([r[0] for r in rows] or [0]), "updated": datetime.now(WIB) - timedelta(seconds=updated_ago)}

    monkeypatch.setattr(tape, "load", load)
    monkeypatch.setattr(tape, "load_big", lambda d, t: {"day": today, "rows": list(big), "n": len(big)})
    webapp._TAPE_CACHE.clear()
    return seen


def test_the_api_returns_only_rows_after_the_cursor_and_passes_the_filters_on(client, monkeypatch):
    seen = _stub_tape(monkeypatch, [row(9), row(8), row(7)])
    r = client.get("/api/running-trade/tape?after=7&min=500&side=b&ticker=bbca&limit=30")
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    d = r.json()
    assert [x["id"] for x in d["rows"]] == [9, 8] and d["last_id"] == 9 and d["live"] is True and d["state"] == "live"
    assert seen[-1] == (7, 500e6, "B", "BBCA", 30)


def test_the_api_cleans_hostile_input_and_never_answers_500(client, monkeypatch):
    seen = _stub_tape(monkeypatch, [row(1)])
    r = client.get("/api/running-trade/tape?after=-1&min=%27%3B--&side=Z&ticker=%3Cscript%3E&limit=-3")
    assert r.status_code == 200 and seen[-1] == (0, 0.0, "", None, 1)

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(tape, "load", boom)
    webapp._TAPE_CACHE.clear()
    d = client.get("/api/running-trade/tape?after=5").json()
    assert d["rows"] == [] and d["last_id"] == 5 and d["state"] == "error" and "db down" in d["error"]


def test_the_page_draws_the_first_rows_the_controls_and_the_big_trades(client, monkeypatch):
    _stub_minutes(monkeypatch)
    _stub_tape(monkeypatch, [row(2, ticker="TLKM", side="S", big=False, value=1_020_000), row(1)], big=[row(1)])
    r = client.get("/running-trade?min=100&side=S")
    assert r.status_code == 200
    for needle in ("Latest trades", "Big trades, session", "TLKM", "BBCA", "09:15:32", 'id="tape-body"', 'data-last="2"', 'data-min="100"', 'data-side="S"',
                   'id="tape-pause"', 'name="min"', 'name="side"', "/api/running-trade/tape"):
        assert needle in inline_assets(r.text), needle
    assert re.search(r'<option value="100" selected>', r.text) and re.search(r'<option value="S" selected>', r.text)
    assert 'class="rt-big"' in r.text                                                    # the big row is marked


def test_an_empty_tape_still_gets_a_table_to_fill(client, monkeypatch):
    _stub_minutes(monkeypatch)
    monkeypatch.setattr(tape, "load", lambda *a, **k: {"day": None, "rows": [], "last_id": 0, "updated": None})
    monkeypatch.setattr(tape, "load_big", lambda *a, **k: {"day": None, "rows": [], "n": 0})
    webapp._TAPE_CACHE.clear()
    r = client.get("/running-trade")
    assert r.status_code == 200 and "No trade matches this filter yet" in r.text and 'id="tape-body"' in r.text and "No big trade stored" in r.text


def test_a_tape_failure_never_takes_the_minute_views_down(client, monkeypatch):
    _stub_minutes(monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("relation trade_tape does not exist")

    monkeypatch.setattr(tape, "load", boom)
    webapp._TAPE_CACHE.clear()
    r = client.get("/running-trade")
    assert r.status_code == 200 and "trade_tape does not exist" in r.text and "The trade list cannot be read" in r.text
    assert "BBBB" in r.text and 'id="tape-body"' not in r.text                          # the board is there, the broken list is not pretended


def test_a_past_session_is_not_polled(client, monkeypatch):
    _stub_minutes(monkeypatch)
    yesterday = datetime.now(WIB).date() - timedelta(days=1)
    monkeypatch.setattr(tape, "load", lambda *a, **k: {"day": yesterday, "rows": [row(1)], "last_id": 1, "updated": datetime.now(WIB) - timedelta(hours=20)})
    monkeypatch.setattr(tape, "load_big", lambda *a, **k: {"day": yesterday, "rows": [], "n": 0})
    webapp._TAPE_CACHE.clear()
    r = client.get("/running-trade")
    assert 'data-state="past"' in r.text and "Recorded session" in r.text


def test_the_page_script_only_writes_text_never_html(client, monkeypatch):
    _stub_minutes(monkeypatch)
    _stub_tape(monkeypatch, [row(1)])
    js = re.search(r"<script>\s*\(function \(\) \{\s*var body = document.getElementById\(\"tape-body\"\).*?</script>", inline_assets(client.get("/running-trade").text), re.S).group(0)
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "document.write" not in js and "eval(" not in js
    assert "textContent" in js


def test_the_api_is_not_a_screen_and_is_listed_in_the_architecture_doc():
    assert "/api/running-trade/tape" in Path(__file__).resolve().parent.parent.joinpath("ARCHITECTURE.md").read_text(encoding="utf-8")


def test_an_older_session_does_not_show_the_newest_sessions_trades_under_its_date(client, monkeypatch):
    # Audit 6 Dec 2026: /running-trade?day=2026-12-02 listed trades of 4 Dec under "Latest trades" (tape.load has no day: ordinary
    # trades live one hour, so only the newest session has a trade-by-trade list).
    today = datetime.now(WIB).date()
    older = today - timedelta(days=2)
    _stub_tape(monkeypatch, [row(1), row(2)])
    monkeypatch.setattr(rt, "load_days", lambda: [today, older])
    monkeypatch.setattr(rt, "load", lambda d, w, t: {"day": d or today, "last_minute": 600, "updated": datetime.now(WIB) - timedelta(hours=40), "lo": 586,
                                                    "tape": [(600, 300e6, 100e6, 50, 12)], "stocks": [("BBBB", 300e6, 100e6, 30, 20, 3e3, 1e3, 5e7, 100.0, 105.0)],
                                                    "series": []})
    html = client.get(f"/running-trade?day={older.isoformat()}").text
    panel = html[html.index('id="tape-panel"'):]
    panel = panel[:panel.index("</div>")]
    assert f"no trade-by-trade list for session {older.isoformat()}" in panel and today.isoformat() in panel
    assert 'id="tape-body"' not in panel and 'data-id="1"' not in panel          # no rows of the newest session, nothing to poll
    newest = client.get("/running-trade").text
    assert f"Latest trades, session {today.isoformat()}" in newest and 'data-id="2"' in newest
