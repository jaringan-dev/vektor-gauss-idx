"""Panel prose fills the panel and is justified on every page; the three Patterns pages explain how to read them (owner, 6 Dec 2026)."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from vg.web import app as webapp
from vg.web.narrative import FORBIDDEN

from .test_web_home import client  # noqa: F401 — the shared page-test fixture
from .test_web_research_page import _payload as _research_payload
from .test_web_riskview import _payload as _risk_payload

_CSS = Path("src/vg/web/static/css/base.css").read_text(encoding="utf-8")


def _rules(css: str) -> list[tuple[str, str, str]]:
    """(media condition or '', selector list, declarations) for every rule, one level of @media deep."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    out, i = [], 0
    for m in re.finditer(r"@media([^{]*)\{((?:[^{}]*\{[^{}]*\})*)\s*\}|([^{}@]+)\{([^{}]*)\}", css):
        if m.group(1) is not None:
            for sel, dec in re.findall(r"([^{}]+)\{([^{}]*)\}", m.group(2)):
                out.append((m.group(1).strip(), sel.strip(), dec))
        else:
            out.append(("", m.group(3).strip(), m.group(4)))
        i = m.end()
    return out


def _decl(selector: str, prop: str) -> list[tuple[str, str]]:
    """(media, value) of `prop` in every rule whose selector list names `selector` exactly."""
    hits = []
    for media, sels, dec in _rules(_CSS):
        if selector in [s.strip() for s in sels.split(",")]:
            for k, v in re.findall(r"([\w-]+)\s*:\s*([^;]+)", dec):
                if k == prop:
                    hits.append((media, v.strip()))
    return hits


@pytest.mark.parametrize("sel", [".panel > p", ".panel > .note", ".answer p", "details > p", ".panel > ul:not(.legend)"])
def test_panel_prose_has_no_reading_width_cap(sel):
    widths = [v for media, v in _decl(sel, "max-width") if not media]
    assert widths and all(v == "none" for v in widths), (sel, widths)     # the old 72ch cap left the right of the panel empty


@pytest.mark.parametrize("sel", [".answer", ".panel > p", ".panel > .note", "details > p", ".panel > ul:not([class]) > li"])
def test_panel_prose_is_justified_on_wide_screens_only(sel):
    aligns = _decl(sel, "text-align")
    assert aligns == [("(min-width:641px)", "justify")], (sel, aligns)


def test_a_list_with_a_class_is_a_card_grid_and_is_not_justified():
    for sel in (".panel > ul > li", ".panel > ul:not(.legend) > li"):
        assert not _decl(sel, "text-align"), sel


def _how_to(html: str) -> str:
    m = re.search(r'<div class="panel howread" id="how-to-read">.*?</ol>', html, re.DOTALL)
    assert m, "no How to read panel"
    text = m.group(0)
    assert "How to read this page" in text and text.count("<li>") >= 4
    low = re.sub(r"<[^>]+>", " ", text).lower()
    for word in FORBIDDEN:
        assert word not in low, word
    return text


def test_track_record_explains_verdict_edge_and_hit_rate(client):  # noqa: F811
    t = client.get("/track-record").text
    h = _how_to(t)
    for needle in ("<b>Above cost</b>", "<b>Below cost</b>", "<b>Inconclusive</b>", "market hit rate", "in-sample", 'href="#forward"'):
        assert needle in h, needle
    assert '<div class="panel" id="forward">' in t                              # the step's link lands on the forward table
    assert re.search(r"about \d+ bp of trading costs", h) and re.search(r"about\s+1\.7%\)", h)


def test_stop_and_target_explains_the_baseline_row_r_and_net(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(webapp, "_risk_snapshot", lambda: (_risk_payload(), dt.datetime(2026, 11, 13, 9, 0)))
    h = _how_to(client.get("/risk-test").text)
    for needle in ("All stocks (same rule)", "<b>R</b>", "× ATR", "<b>net</b>", "q-value is below 0.10", "<b>thin</b>"):
        assert needle in h, needle
    assert "{{" not in h and "None" not in h


def test_edge_research_explains_every_verdict_and_the_column_order(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(webapp, "_research_snapshot", lambda: (_research_payload(), dt.datetime(2026, 11, 13, 9, 0)))
    h = _how_to(client.get("/research").text)
    for needle in ("<b>Candidate</b>", "Real but too small to pay the", "Fades after sector and momentum controls", "Depends on clipping extreme returns",
                   "<b>Too little data</b>", "<b>Reliable shortfall</b>", "stricter from left to right", "95% interval"):
        assert needle in h, needle
    assert re.search(r"allowing for \d+ patterns", h)
