"""Corporate-event announcements from the IDX feed (sources/idx_events.py, corpevents.py, the stock-page panel): offline."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from vg import corpevents
from vg.sources import idx_events as E

FIXT = Path(__file__).parent / "fixtures" / "idx_corp_events_20261130.json"      # real announcements, 16-30 Nov 2026


@pytest.mark.parametrize("title, want", [
    ("Rencana Pembelian Kembali Saham (Buy Back) dalam Kondisi Pasar yang Berfluktuasi secara Signifikan", "buyback_plan"),
    ("Keterbukaan Informasi atas Penyelesaian Pembelian Kembali Saham Perseroan", "buyback_done"),
    ("Laporan Pelaksanaan Pembelian Kembali Saham", "buyback_progress"),
    ("Keterbukaan Informasi sehubungan dengan Program Pembelian Kembali Saham PT Harum Energy Tbk", "buyback_plan"),
    ("Penyampaian Materi Public Expose - Tahunan", "public_expose_material"),
    ("Rencana Penyelenggaraan Public Expose - Tahunan", "public_expose_plan"),
    ("Laporan Hasil Public Expose - Tahunan", "public_expose_result"),
    ("Keterbukaan Informasi terkait Aksi Korporasi - Rencana Pelaksanaan Stock Split (KOREKSI) - 18112026", "stock_split_notice"),
    ("Pemecahan saham atau penggabungan saham", "stock_split_notice"),
    ("Pemberitahuan Pemanggilan Rapat Umum Pemegang Saham Luar Biasa", "rups_call"),
    ("Pemanggilan Rapat Umum Pemegang Saham Tahunan", "rups_call"),
    ("Ringkasan Risalah RUPS", "rups_minutes"),
    ("Pemberitahuan Rencana Rapat Umum Pemegang Saham Luar Biasa", "rups_notice"),
    ("Pengumuman RUPS", "rups"),
    ("Aksi Korporasi - Rencana Penambahan Modal dengan HMETD", "rights_issue"),
    ("Pengumuman Penambahan Modal Dengan Hak Memesan Efek Terlebih Dahulu (PMHMETD)", "rights_issue"),
    ("Rencana Penambahan Modal Tanpa HMETD (PMTHMETD)", "private_placement"),
    ("Penambahan Modal", "capital_increase"),
    ("Penambahan modal tanpa HMETD - Penempatan Terbatas (Private Placement)", "private_placement"),
])
def test_the_title_gives_the_event_type(title, want):
    assert E.classify(title) == want


def test_proofs_of_newspaper_adverts_and_other_titles_are_not_events():
    for title in ("Penyampaian Bukti Iklan Panggilan RUPS", "Penyampaian Bukti Iklan Informasi Penambahan Modal tanpa HMETD", "Laporan Keuangan Tahunan", "", None):
        assert E.classify(title) is None


def test_every_type_has_a_reader_facing_name():
    assert {E.classify(t) for t in ("Pemanggilan RUPS", "Ringkasan Risalah RUPS", "Pengumuman RUPS")} <= set(E.EVENT_WORDS)


def test_the_real_announcements_parse_with_a_clean_ticker_date_type_and_link():
    rows = E.parse(json.loads(FIXT.read_text(encoding="utf-8"))["Replies"])
    assert len(rows) == 11 and len({r.no_pengumuman for r in rows}) == 11
    mtel = next(r for r in rows if r.ticker == "MTEL")                      # IDX pads the code with spaces
    assert mtel.event_type == "buyback_plan" and mtel.announced_date == date(2026, 11, 30) and mtel.pdf_url
    assert {r.event_type for r in rows} >= {"buyback_plan", "buyback_done", "public_expose_plan", "stock_split_notice", "rups_call", "rights_issue", "private_placement"}
    assert all(r.raw["pengumuman"]["NoPengumuman"] == r.no_pengumuman for r in rows)


def test_an_announcement_matching_two_keywords_is_stored_once():
    reply = json.loads(FIXT.read_text(encoding="utf-8"))["Replies"][0]
    assert len(E.parse([reply, reply, {"pengumuman": {"Kode_Emiten": "", "NoPengumuman": "x"}}])) == 1


class _Pages(E.IdxEventsSource):
    """Serves canned pages; records the requests."""

    def __init__(self, pages: dict, **kw):
        super().__init__("https://x.test", delay=0, **kw)
        self.pages, self.calls = pages, []

    def _page(self, keyword, start, end, page):
        self.calls.append((keyword, page))
        return self.pages.get((keyword, page), {"ResultCount": 0, "Replies": []})


def test_every_page_of_every_keyword_is_asked_and_the_union_is_deduplicated():
    replies = json.loads(FIXT.read_text(encoding="utf-8"))["Replies"]
    src = _Pages({("Buy Back", 0): {"ResultCount": 3, "Replies": replies[:2]}, ("Buy Back", 1): {"ResultCount": 3, "Replies": replies[2:3]},
                  ("RUPS", 0): {"ResultCount": 1, "Replies": replies[:1]}}, keywords=("Buy Back", "RUPS"))
    res = src.fetch(date(2026, 11, 1), date(2026, 11, 30))
    assert res.status == "ok" and len(res.rows) == 3 and src.calls == [("Buy Back", 0), ("Buy Back", 1), ("RUPS", 0)]
    assert json.loads(res.raw_bytes)["window"] == ["2026-11-01", "2026-11-30"]


def test_an_empty_window_is_no_data_and_a_failure_is_an_error_without_more_requests():
    assert _Pages({}, keywords=("RUPS",)).fetch(date(2026, 11, 1), date(2026, 11, 2)).status == "no_data"

    class Boom(_Pages):
        def _page(self, keyword, start, end, page):
            self.calls.append(keyword)
            raise RuntimeError("403 blocked")

    boom = Boom({}, keywords=("A", "B"))
    res = boom.fetch(date(2026, 11, 1), date(2026, 11, 2))
    assert res.status == "error" and "403" in res.detail and boom.calls == ["A"]


def test_a_long_range_is_cut_into_31_day_requests_oldest_first():
    w = corpevents.windows(date(2026, 1, 1), date(2026, 3, 15))
    assert w == [(date(2026, 1, 1), date(2026, 1, 31)), (date(2026, 2, 1), date(2026, 3, 3)), (date(2026, 3, 4), date(2026, 3, 15))]
    assert corpevents.windows(date(2026, 12, 1), date(2026, 12, 1)) == [(date(2026, 12, 1), date(2026, 12, 1))]


def test_the_row_for_the_table_matches_its_columns():
    ev = E.parse(json.loads(FIXT.read_text(encoding="utf-8"))["Replies"])[0]
    row = corpevents._row(ev, "idx_announcements", 0)
    assert len(row) == len(corpevents.COLS) and row[0] == ev.no_pengumuman and json.loads(row[corpevents.COLS.index("raw")])["pengumuman"]


def test_the_table_exists_in_the_schema_with_its_index():
    sql = (Path(__file__).parent.parent / "db" / "schema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS corp_events" in sql and "idx_corp_events_ticker_date" in sql
    for col in corpevents.COLS:
        assert col in sql.split("CREATE TABLE IF NOT EXISTS corp_events", 1)[1].split(");", 1)[0], col


def test_the_stock_page_view_names_the_type_and_keeps_the_link():
    from vg.web import stock as stockmod

    out = stockmod.events_view([(date(2026, 11, 30), "buyback_plan", "Rencana Pembelian Kembali Saham", "https://x/y.pdf"),
                                (date(2026, 11, 1), "mystery_type", None, None)])
    assert out[0] == {"date": "2026-11-30", "type": "Buyback: plan", "title": "Rencana Pembelian Kembali Saham", "pdf": "https://x/y.pdf"}
    assert out[1]["type"] == "Mystery type" and out[1]["title"] == "—" and out[1]["pdf"] == ""
