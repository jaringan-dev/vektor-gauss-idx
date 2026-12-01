"""The "Coming up" section of the front page (web/upcoming.py): pure view-building and the page with the database stubbed."""

from __future__ import annotations

from datetime import date

from vg.web import upcoming as U

TODAY = date(2026, 12, 1)          # a Tuesday; 24 and 25 Dec are closed
RAW = {
    "actions": [
        ("BBCA", date(2026, 12, 3), date(2026, 12, 20), "cash_dividend", None, "55"),
        ("TLKM", date(2026, 12, 3), date(2026, 12, 28), "cash_dividend", None, "150"),
        ("BBRI", date(2026, 12, 7), None, "cash_dividend", None, "300"),
        ("ABCD", date(2026, 12, 7), None, "cash_dividend", "5 : 1", None),           # a ratio, not an amount: counted on the card, not ranked
        ("RGHT", date(2026, 12, 3), None, "rights", "5 : 1", None),
        ("BONS", date(2026, 12, 4), None, "bonus", "1 : 10", None),
        ("OLDX", date(2026, 11, 20), date(2026, 12, 2), "cash_dividend", None, "10"),      # ex-date passed, payment still ahead
        ("WILD", date(2026, 12, 8), None, "cash_dividend", None, "9000"),                 # dividend above the price: a unit mismatch, left out of the list
    ],
    "closes": {"BBCA": 6000.0, "TLKM": 3000.0, "BBRI": 4000.0, "OLDX": 100.0, "WILD": 1000.0},
    "events": [(date(2026, 12, 1), "MTEL", "buyback_plan"), (date(2026, 12, 1), "ELSA", "buyback_done"), (date(2026, 11, 30), "MTEL", "buyback_plan"),
               (date(2026, 11, 30), "UNVR", "rups_call"), (date(2026, 11, 30), "WSKT", "rups_notice"), (date(2026, 12, 1), "RDTX", "stock_split_notice"),
               (date(2026, 12, 1), "ZZZZ", "mystery")],
}


def test_the_cards_cover_the_next_trading_days_and_count_each_kind_of_date():
    v = U.build(RAW, TODAY)
    assert [c["date_t"] for c in v["cards"]][:4] == ["1 Dec", "2 Dec", "3 Dec", "4 Dec"] and len(v["cards"]) == U.CARD_DAYS
    assert v["cards"][0]["today"] and v["cards"][0]["when"] == "today" and v["cards"][1]["when"] == "tomorrow" and v["cards"][2]["when"] == "in 2 days"
    dec3 = {c["g"]: c["n"] for c in v["cards"][2]["chips"]}
    assert dec3 == {"div": 2, "rights": 1}                                                   # BBCA + TLKM, one rights issue
    assert {c["g"]: c["n"] for c in v["cards"][3]["chips"]} == {"sdiv": 1}                   # a bonus issue counts as stock dividend / bonus
    assert {c["g"]: c["n"] for c in v["cards"][1]["chips"]} == {"pay": 1}                    # OLDX is paid on the 2nd
    assert v["cards"][0]["chips"] == []


def test_a_closed_weekday_is_a_closed_card_without_chips():
    v = U.build({"actions": [("XXXX", date(2026, 12, 24), None, "cash_dividend", None, "5")], "closes": {}}, date(2026, 12, 22))
    xmas = next(c for c in v["cards"] if c["date_t"] == "24 Dec")
    assert xmas["holiday"] == "Christmas" and xmas["chips"] == []
    assert v["next_closed"]["name"] == "Christmas" and v["next_closed"]["when"] == "in 2 days"


def test_dividends_are_ranked_by_dividend_per_last_close_and_a_unit_mismatch_is_left_out():
    v = U.build(RAW, TODAY)
    assert [r["ticker"] for r in v["dividends"]] == ["BBRI", "TLKM", "BBCA"]                  # 7.5%, 5.0%, 0.9%
    by = {r["ticker"]: r for r in v["dividends"]}
    assert by["BBRI"]["yield_t"] == "7.5%" and by["TLKM"]["yield_t"] == "5.0%" and by["BBCA"]["yield_t"] == "0.9%"
    assert "WILD" not in by and "ABCD" not in by and v["n_div"] == 4 and v["dividends"][0]["w"] == 100


def test_announcements_of_the_last_days_are_counted_by_group_and_the_buyback_and_split_stocks_are_named():
    v = U.build(RAW, TODAY)
    new = {g["g"]: g for g in v["new"]}
    assert new["buyback"]["n"] == 2 and new["buyback"]["named"] == ["ELSA", "MTEL"] and new["split"]["named"] == ["RDTX"]
    assert new["rups"]["n"] == 2 and new["rups"]["named"] == []                              # RUPS is only counted
    assert "ex" not in new and all(g["g"] != "capital" for g in v["new"])                    # nothing for an unknown type or an absent group


def test_nothing_stored_gives_an_empty_section_that_the_page_leaves_out():
    v = U.build({"actions": [], "closes": {}, "events": []}, TODAY)
    assert not v["any"] and v["dividends"] == [] and v["new"] == [] and v["n_div"] == 0


def _page(client, monkeypatch, raw):
    from vg.web import app as webapp

    monkeypatch.setattr(webapp.upcomingmod, "load", (lambda today: raw) if raw is not None else (lambda today: 1 / 0))
    webapp._UPCOMING_CACHE.clear()
    return client.get("/").text


from tests.test_web_home import client  # noqa: E402,F401   (the home page fixture: database stubbed)


def test_the_page_draws_the_cards_the_dividend_bars_and_the_announcements(client, monkeypatch):
    from vg.web import app as webapp

    import datetime as _dt

    class _Clock(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 1, 9, 0)

    monkeypatch.setattr(webapp, "datetime", _Clock)                                         # "today" on the page is 1 Dec 2026
    t = _page(client, monkeypatch, RAW)
    assert 'id="coming-up"' in t and 'class="up-day today"' in t and 'class="evb g-div"' in t and 'href="/stock/TLKM"' in t
    assert "Cash dividends by size" in t and "Announced in the last 5 days" in t and "not of the meeting" in t and 'href="/stock/MTEL"' in t
    assert "Next closed day: Thu 24 Dec, Christmas" in t


def test_a_failed_read_only_hides_the_section(client, monkeypatch):
    t = _page(client, monkeypatch, None)
    assert 'id="coming-up"' not in t and "Stocks — session" in t
