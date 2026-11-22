"""Search-as-you-type: ranking (pure) and the /api/suggest route (database stubbed)."""

from __future__ import annotations

import pytest

from vg.web import glossary
from vg.web.suggest import Stock, suggest
from ._assets import inline_assets  # noqa: E402

STOCKS = [
    Stock("BBCA", "Bank Central Asia Tbk.", 9875.0, 0.0127),
    Stock("BBRI", "Bank Rakyat Indonesia (Persero) Tbk.", 4210.0, -0.0094),
    Stock("BBNI", "Bank Negara Indonesia (Persero) Tbk.", 4800.0, 0.0),
    Stock("ABBA", "Mahaka Media Tbk.", None, None),
    Stock("TLKM", "Telkom Indonesia (Persero) Tbk.", 2900.0, 0.01),
    Stock("BCA", "Not A Real Code", 100.0, None),
]


def _labels(items, kind="stock"):
    return [i["label"] for i in items if i["kind"] == kind]


def test_an_exact_code_comes_first_then_codes_that_start_with_the_query():
    assert _labels(suggest("bca", STOCKS, [], [])) == ["BCA"]          # "Bank Central Asia" is not a word start of "bca"
    assert _labels(suggest("BB", STOCKS, [], [])) == ["BBCA", "BBNI", "BBRI"]


def test_names_match_on_word_starts_and_one_letter_only_matches_codes():
    assert _labels(suggest("rakyat", STOCKS, [], [])) == ["BBRI"]
    assert _labels(suggest("indonesia", STOCKS, [], [])) == ["BBNI", "BBRI", "TLKM"]
    assert _labels(suggest("t", STOCKS, [], [])) == ["TLKM"]            # not every name containing a "t"


def test_a_stock_item_carries_price_change_and_direction_when_known():
    bbri = suggest("BBRI", STOCKS, [], [])[0]
    assert bbri["href"] == "/stock/BBRI" and bbri["dir"] == "neg" and bbri["chg"].startswith("-")
    abba = suggest("ABBA", STOCKS, [], [])[0]
    assert "close" not in abba and "chg" not in abba


def test_patterns_and_terms_follow_the_stocks():
    items = suggest("asing", [], glossary.TAGS.values(), glossary.TERMS.values())
    kinds = [i["kind"] for i in items]
    assert kinds and kinds == sorted(kinds, key=["stock", "pattern", "term"].index)
    assert all(i["href"].startswith(("/pattern/", "/guide#")) for i in items)


def test_empty_or_huge_queries_are_safe():
    assert suggest("", STOCKS, [], []) == [] and suggest("   ", STOCKS, [], []) == []
    assert suggest("B" * 500, STOCKS, [], []) == []


# ---- the route ----------------------------------------------------------------------------------------------------------------

pytest.importorskip("fastapi")
pytest.importorskip("httpx")


@pytest.fixture()
def client(monkeypatch):
    from fastapi.testclient import TestClient

    from vg.web import app as webapp

    monkeypatch.setattr(webapp, "_SUGGEST_CACHE", webapp.TTLCache(ttl_seconds=600))
    return webapp, TestClient(webapp.app)


def test_the_route_answers_json_from_the_cached_stock_list(client, monkeypatch):
    webapp, c = client
    calls = []
    monkeypatch.setattr(webapp.suggestmod, "load_stocks", lambda: (calls.append(1), STOCKS)[1])
    r = c.get("/api/suggest", params={"q": "bb"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    body = r.json()
    assert [i["label"] for i in body["items"]][:3] == ["BBCA", "BBNI", "BBRI"] and body["error"] is None
    c.get("/api/suggest", params={"q": "tl"})
    assert len(calls) == 1                                               # one database read for many keystrokes


def test_a_database_failure_still_answers_with_patterns_and_terms(client, monkeypatch):
    webapp, c = client

    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(webapp.suggestmod, "load_stocks", boom)
    r = c.get("/api/suggest", params={"q": "asing"})
    assert r.status_code == 200 and r.json()["error"] == "RuntimeError" and r.json()["items"]


def test_the_search_box_is_a_combobox_wired_to_the_list(client, monkeypatch):
    webapp, c = client
    html = inline_assets(webapp._TEMPLATES.env.get_template("search.html").render(q="", tickers=[], terms=[], tags=[], error=None, nav=[]))
    assert 'role="combobox"' in html and 'aria-controls="q-sug"' in html and 'id="q-sug"' in html and "/api/suggest" in html


def test_the_big_search_box_on_the_home_page_suggests_as_you_type_too():
    """22 Nov 2026: the new search box on / shipped as a plain form, so typing a stock showed nothing (the owner noticed at once)."""
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src" / "vg" / "web"
    home = (web / "templates" / "home.html").read_text(encoding="utf-8")
    js = (web / "static" / "js" / "base.js").read_text(encoding="utf-8")
    assert 'id="q-hero"' in home and 'role="combobox"' in home and 'aria-controls="q-hero-sug"' in home and 'id="q-hero-sug" class="sug"' in home
    assert 'suggestBox("q-global", "q-sug", "q-opt-");' in js and 'suggestBox("q-hero", "q-hero-sug", "qh-opt-");' in js
