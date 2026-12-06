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
    out = []
    for m in re.finditer(r"@media([^{]*)\{((?:[^{}]*\{[^{}]*\})*)\s*\}|([^{}@]+)\{([^{}]*)\}", css):
        if m.group(1) is not None:
            for sel, dec in re.findall(r"([^{}]+)\{([^{}]*)\}", m.group(2)):
                out.append((m.group(1).strip(), sel.strip(), dec))
        else:
            out.append(("", m.group(3).strip(), m.group(4)))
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


@pytest.mark.parametrize("sel", ["main", "footer"])
def test_every_page_justifies_by_inheritance_on_wide_screens_only(sel):
    # Set on the container, so nested prose (card grids, notes under a chart, the executive summary) inherits it: on the live
    # stock page of 6 Dec 2026 those stayed ragged while only direct panel children were justified.
    assert _decl(sel, "text-align") == [("(min-width:641px)", "justify")], sel


def test_table_cells_keep_their_own_alignment_so_numbers_never_inherit_justify():
    assert ("", "right") in _decl("td", "text-align") and ("", "right") in _decl("th", "text-align")
    assert ("", "left") in _decl("td:first-child", "text-align")


@pytest.mark.parametrize("sel", ["main p", "main li", ".answer"])
def test_justified_prose_is_hyphenated_on_wide_screens(sel):
    assert _decl(sel, "hyphens") == [("(min-width:641px)", "auto")], sel


def test_horizon_tables_keep_figures_on_one_line_and_let_the_badge_wrap_on_wide_screens():
    # Live 6 Dec 2026, /track-record "Is it more than luck": `.note { text-wrap:pretty }` let the "range · q" line wrap in a nowrap cell
    # while a 52-character verdict badge could not, so the columns without a badge (H+3, H+10) were squeezed: 307 / 77 / 307 / 78 px.
    assert _decl("table.hz td .note", "white-space") == [("(min-width:641px)", "nowrap")]
    assert _decl("table.hz td .badge", "white-space") == [("(min-width:641px)", "normal")]
    assert ("", "pretty") in _decl(".note", "text-wrap")          # the cause stays for prose; only the horizon table overrides it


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


def test_headings_are_never_justified_and_the_hero_keeps_its_centring():
    # home.html "Cash dividends by size <span class=note>...</span>" wraps to two lines; justified, its first line spread into wide gaps.
    def align(whole_selector):
        return [(m, v.strip()) for m, sels, dec in _rules(_CSS) if sels == whole_selector
                for k, v in re.findall(r"([\w-]+)\s*:\s*([^;]+)", dec) if k == "text-align"]

    assert align("main :is(h1, h2, h3, h4, h5, h6, summary)") == [("(min-width:641px)", "left")]
    assert align("main .hero :is(h1, h2, h3, h4, h5, h6)") == [("(min-width:641px)", "inherit")]
    home = Path("src/vg/web/static/css/home.css").read_text(encoding="utf-8")
    assert re.search(r"^\.hero \{[^}]*text-align:center;", home, re.M)          # what the hero headings inherit
