"""The quadrant label says it reads foreign investors only (owner, 6 Dec 2026: "Accumulation" was read as non-retail accumulation)."""

from __future__ import annotations

import html
import json
import re

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import glossary
from vg.web import stock as stockmod
from vg.web.narrative import FORBIDDEN

from .test_web_stock import _raw, _with_zones, client  # noqa: F401 — the shared stock-page fixture


def _text(t: glossary.Term) -> str:
    return " ".join((t.short, t.how, t.caveat))


def test_every_quadrant_term_says_foreign_investors_only_and_points_to_broker_flow():
    q = glossary.TERMS["quadrant"]
    assert "Only foreign investors count" in q.short and "domestic retail and local institutions" in q.short
    assert "5 sessions before the session shown" in q.how and "by investor domicile" in q.how
    assert "retail or local institutions" in q.caveat and "Broker flow" in q.caveat
    for key in ("q_accumulation", "q_markup", "q_distribution", "q_markdown"):
        t = glossary.TERMS[key]
        assert "foreign investors" in t.short.lower() and "Foreign investors only" in t.caveat, key
    # the old wording, "Big buyers appear to be absorbing the selling", read as institutions in general
    assert "Big buyers" not in _text(glossary.TERMS["q_accumulation"])
    assert "does not mean institutions in general" in glossary.TERMS["q_accumulation"].caveat


def test_quadrant_wording_gives_no_advice():
    for key in ("quadrant", "q_accumulation", "q_markup", "q_distribution", "q_markdown", "q_neutral"):
        low = _text(glossary.TERMS[key]).lower()
        for word in FORBIDDEN:
            assert word not in low, (key, word)


def test_the_stock_quadrant_card_states_its_basis_and_links_to_broker_flow(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(stockmod, "load", lambda t: _with_zones(_raw()))
    t = client.get("/stock/BBCA").text
    card = t[t.index('<div class="panel ov-quad">'):]
    card = card[:card.index('<div class="grid kpis">')]
    assert '<p class="note q-basis">Foreign investors only, over the 5 sessions before this one.' in card
    assert '<a href="#cat-flow">Broker flow</a>' in card and 'id="cat-flow"' in t     # the link lands on the section
    # the popover behind the card's "Quadrant" and "Accumulation" words carries the same basis
    data = json.loads(html.unescape(re.search(r'<script[^>]*id="gl-data"[^>]*>(.*?)</script>', t, re.S).group(1)))
    assert "Only foreign investors count" in data["quadrant"]["short"]
    assert "Foreign investors only" in data["q_accumulation"]["caveat"]


def test_the_guide_explains_the_basis_in_the_stock_row_example_and_the_glossary(client):  # noqa: F811
    t = client.get("/guide").text
    row = t[t.index("How to read a stock row"):t.index("What this tool cannot do")]
    assert "<b>foreign investors only</b>" in row and "retail or local institutions" in row and "Broker flow" in row
    gl = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t[t.index('id="grp-quadrant"'):]))
    assert "Only foreign investors count" in gl and "does not mean institutions in general" in gl
