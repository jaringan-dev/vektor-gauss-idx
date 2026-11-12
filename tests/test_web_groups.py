"""Business groups screen: the curated list, the per-group figures and the page with the database stubbed."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from vg.web import app as webapp
from vg.web import freshness, groups

DAY = date(2026, 11, 12)


def _raw(**over):
    bars = {"ASII": (6000, 5900, 5e10, 4.05e10), "UNTR": (30000, 30000, 2e10, 3.7e9), "HEAL": (1500, 1600, 1e9, 1.5e10), "BBCA": (9000, 8800, 9e11, 1.2e11)}
    bars.update(over)
    return {"session": DAY, "bars": bars, "names": {"ASII": "Astra International Tbk", "BBCA": "Bank Central Asia Tbk"}}


def test_every_group_has_unique_members_and_valid_codes():
    for key, (name, members) in groups.GROUPS.items():
        assert name and key == key.lower() and len(members) == len(set(members)) > 0, key
        assert all(len(c) == 4 and c.isupper() and c.isalpha() for c in members), key


def test_a_stock_can_belong_to_several_groups():
    assert groups.groups_of("HEAL") == ["astra", "djarum"] and groups.groups_of("ZZZZ") == []
    assert "ARKO" in groups.GROUPS["astra"][1] and "ARKO" in groups.GROUPS["djarum"][1]


def test_clean_whitelists_parameters():
    assert groups.clean({"group": "<x>", "sort": "zz"}) == {"group": "", "sort": "value"}
    assert groups.clean({"group": "ASTRA", "sort": "MCAP"}) == {"group": "astra", "sort": "mcap"}


def test_stock_row_computes_change_and_market_value_and_survives_a_missing_bar():
    r = groups.stock_row("ASII", _raw())
    assert r["chg"] == pytest.approx(6000 / 5900 - 1) and r["mcap"] == pytest.approx(6000 * 4.05e10) and r["groups"] == ["Astra"]
    gone = groups.stock_row("AALI", _raw())
    assert gone["has_bar"] is False and gone["chg"] is None and gone["mcap"] is None
    bad = groups.stock_row("ASII", _raw(ASII=(6000, None, None, None)))
    assert bad["chg"] is None and bad["mcap"] is None and bad["value"] is None


def test_group_summary_weights_the_change_by_market_value_and_says_how_many_it_covers():
    s = groups.group_summary("astra", _raw())
    asii, untr, heal = groups.stock_row("ASII", _raw()), groups.stock_row("UNTR", _raw()), groups.stock_row("HEAL", _raw())
    w = asii["mcap"] + untr["mcap"] + heal["mcap"]
    assert s["n"] == 9 and s["n_bar"] == 3 and s["n_chg"] == 3
    assert s["chg"] == pytest.approx((asii["chg"] * asii["mcap"] + untr["chg"] * untr["mcap"] + heal["chg"] * heal["mcap"]) / w)
    assert s["best"]["code"] == "ASII" and s["worst"]["code"] == "HEAL"
    empty = groups.group_summary("mnc", {"session": DAY, "bars": {}, "names": {}})
    assert empty["chg"] is None and empty["mcap"] is None and empty["best"] is None


def test_view_sorts_and_picks_the_detail_and_flags_the_other_group():
    v = groups.build_view(_raw(), groups.clean({"group": "astra", "sort": "mcap"}))
    assert v["summaries"][0]["key"] == "djarum" and v["detail"]["key"] == "astra"          # BBCA makes Djarum the biggest by market value
    heal = next(r for r in v["detail"]["rows"] if r["code"] == "HEAL")
    assert heal["others"] == ["Djarum"] and v["detail"]["rows"][0]["code"] == "ASII"
    assert groups.build_view({"session": None, "bars": {}, "names": {}}, groups.clean({})) == {"empty": True}


@pytest.fixture()
def client(monkeypatch):
    days = [DAY - timedelta(days=i) for i in range(30) if (DAY - timedelta(days=i)).weekday() < 5]
    monkeypatch.setattr(freshness, "load_inputs", lambda today=None: freshness.FreshInputs(
        today=DAY, eod_date=DAY, price_counts={d: 962 for d in days}, broker_counts={d: 190 for d in days}, ksei_month_end=date(2026, 9, 30)))
    monkeypatch.setattr(groups, "load", _raw)
    webapp._STRIP_CACHE.clear()
    webapp._GROUPS_CACHE.clear()
    return TestClient(webapp.app)


def test_groups_page_lists_every_group_and_states_the_limits(client):
    r = client.get("/groups")
    assert r.status_code == 200
    for needle in ("How did each business group", "curated by hand and incomplete", 'aria-label="Business groups"', "Astra", "Salim", "Sinarmas", "Lippo",
                   "must not be added together", "Not investment advice"):
        assert needle in r.text, needle


def test_groups_page_detail_shows_the_members_and_survives_junk_and_a_dead_database(client, monkeypatch):
    t = client.get("/groups?group=astra").text
    assert 'aria-label="Stocks of Astra"' in t and "Astra International Tbk" in t and "had no trade record" in t
    assert "None" not in t.split('aria-label="Stocks of Astra"', 1)[1]
    assert client.get("/groups?group=%3Cscript%3E&sort=zz").status_code == 200

    def boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(groups, "load", boom)
    webapp._GROUPS_CACHE.clear()
    r = client.get("/groups")
    assert r.status_code == 200 and "db down" in r.text
