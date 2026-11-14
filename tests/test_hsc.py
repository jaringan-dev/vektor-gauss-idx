"""Official HSC list: parsing the exchange page's Nuxt state, rebuilding the list on a day, the dashboard badge."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from vg import hsc
from vg.sources import hsc as src
from vg.web.suggest import Stock, suggest

# Shaped like the real page (10 Nov 2026): minified Nuxt state, repeated values as variables resolved from the argument list.
PAGE = (
    "<html><body><script>window.__NUXT__=(function(a,b,f,G){return {fetch:{\"data-v-1:0\":{tableData:["
    '{Description:"Pengenaan Kepemilikan Saham Terkonsentrasi Tinggi PT Mitra Komunikasi Nusantara Tbk (MKNT)",'
    'Prospectus:"https:\\u002F\\u002Fwww.idx.co.id\\u002FMedia\\u002Fx\\u002Fhsc-mknt.pdf",ListingDate:"2026-11-06T12:00:00"},'
    '{Description:G,Prospectus:"https:\\u002F\\u002Fwww.idx.co.id\\u002FMedia\\u002Fy\\u002Fpengumuman-hsc-film.pdf",ListingDate:"2026-10-22T12:00:00"},'
    '{Description:"Pencabutan Kepemilikan Saham Terkonsentrasi Tinggi PT MD Entertainment Tbk (FILM)",Prospectus:a,ListingDate:f},'
    '{Description:"Pengenaan Kepemilikan Saham Terkonsentrasi Tinggi PT Bhineka Inovasi Ketahanan Energi Tbk (BIKE",'
    'Prospectus:"https:\\u002F\\u002Fx\\u002Fpengumuman-hsc-bike.pdf",ListingDate:"2026-09-30T12:00:00"},'
    '{Description:"Pengenaan Kepemilikan Saham Terkonsentrasi Tinggi PT Pelayaran Nasional Ekalya Purnamasari Tbk ",'
    'Prospectus:"https:\\u002F\\u002Fx\\u002F20260402_peng-00099-hsc-elpi_2-april-2026.pdf",ListingDate:"2026-07-14T12:17:00"},'
    '{Description:G,Prospectus:"https:\\u002F\\u002Fx\\u002Fpart30.pdf",ListingDate:"2026-07-14T12:16:00"},'
    '{Description:"Some other notice",Prospectus:b,ListingDate:"2026-07-01T12:00:00"}'
    ']}}}}("https:\\u002F\\u002Fx\\u002Fkeluar-hsc-film.pdf",{},"2026-10-12T12:00:00",'
    '"Pengenaan Kepemilikan Saham Terkonsentrasi Tinggi PT MD Entertainment Tbk (FILM)"));</script></body></html>'
)


def test_the_page_state_is_read_without_running_its_javascript():
    ev = src.parse_page(PAGE)
    got = [(e.ticker, e.action, e.event_at.date().isoformat()) for e in ev]
    assert got == [("FILM", "ADD", "2026-07-14"), ("ELPI", "ADD", "2026-07-14"), ("BIKE", "ADD", "2026-09-30"),   # 12:16 before 12:17
                   ("FILM", "REMOVE", "2026-10-12"), ("FILM", "ADD", "2026-10-22"), ("MKNT", "ADD", "2026-11-06")]
    assert ev[-1].pdf_url == "https://www.idx.co.id/Media/x/hsc-mknt.pdf"          # / unescaped
    assert all(e.description.startswith(("Pengenaan", "Pencabutan")) for e in ev)    # the unrelated notice is left out


def test_a_page_without_state_or_with_a_new_layout_gives_nothing_rather_than_a_guess():
    assert src.parse_page("<html>Just a moment...</html>") == []
    assert src.parse_page("<script>window.__NUXT__={}</script>") == []


def test_the_list_on_a_day_follows_adds_and_removes():
    ev = src.parse_page(PAGE)
    assert set(src.active_on(ev, date(2026, 10, 1))) == {"ELPI", "FILM", "BIKE"}
    assert set(src.active_on(ev, date(2026, 10, 15))) == {"ELPI", "BIKE"}             # FILM taken off on 12 Oct
    on = src.active_on(ev, date(2026, 11, 10))
    assert set(on) == {"ELPI", "BIKE", "FILM", "MKNT"} and on["FILM"].event_at == datetime(2026, 10, 22, 12)   # back on, new date
    assert src.active_on(ev, date(2026, 7, 13)) == {}                                  # nothing known before it was announced


def test_the_cached_read_falls_back_to_an_empty_list_on_a_database_error():
    hsc.invalidate()

    def boom():
        raise RuntimeError("db down")

    assert hsc.current(date(2026, 11, 10), loader=boom) == {}
    hsc.invalidate()
    assert set(hsc.current(date(2026, 11, 10), loader=lambda: src.parse_page(PAGE))) == {"ELPI", "BIKE", "FILM", "MKNT"}
    hsc.invalidate()


def test_the_dropdown_marks_hsc_stocks():
    items = suggest("MK", [Stock("MKNT", "Mitra Komunikasi Nusantara Tbk."), Stock("MKPI", "Metropolitan Kentjana Tbk.")], [], [],
                    hsc={"MKNT"})
    assert [(i["label"], i.get("hsc", False)) for i in items] == [("MKNT", True), ("MKPI", False)]


# ---- the badge on the pages ---------------------------------------------------------------------------------------------------

pytest.importorskip("fastapi")


def test_the_badge_sits_next_to_every_ticker_link_and_says_what_it_means(monkeypatch):
    from vg.web import app as webapp

    monkeypatch.setattr(hsc, "load_events", lambda: src.parse_page(PAGE))     # MKNT was added 6 Nov 2026: on the list from then on
    hsc.invalidate()
    macros = webapp._TEMPLATES.env.get_template("_macros.html").module
    on, off = str(macros.ticker("MKNT")), str(macros.ticker("BBCA"))
    assert 'class="hscb"' in on and "since 06 Nov 2026" in on and "not a signal" in on and "aria-label=" in on
    assert "hscb" not in off
    hsc.invalidate()


# ---- a Cloudflare challenge is retried after a pause (13 Nov 2026) ---------------------------------------------------------------------

def _source(results, waits):
    src_ = src.IdxHscPageSource(sleep=waits.append)
    queue = list(results)
    src_._attempt = lambda: queue.pop(0)
    return src_


def _res(status):
    return src.HscFetchResult(status, "idx_hsc_page", 0, detail=f"HTTP 403 ({status})")


def test_a_blocked_read_is_retried_after_a_pause_and_a_later_success_wins():
    waits = []
    out = _source([_res("blocked"), _res("blocked"), _res("ok")], waits).fetch()
    assert out.status == "ok" and waits == [45.0, 120.0]


def test_it_gives_up_as_blocked_after_the_last_retry():
    waits = []
    out = _source([_res("blocked")] * 3, waits).fetch()
    assert out.status == "blocked" and waits == [45.0, 120.0]


def test_ok_error_and_no_data_are_returned_at_once_without_waiting():
    for status in ("ok", "error", "no_data"):
        waits = []
        assert _source([_res(status)], waits).fetch().status == status and waits == []
