"""v2 insider / 5%-holder patterns: rows that are not a market buy or sell (repo, pledge, gift, group transfer, options) are skipped."""

from __future__ import annotations

from datetime import date

import pytest

from vg import engine
from vg.disclosure_rules import non_market_reason, row_direction


@pytest.mark.parametrize("purpose,ttype,reason", [
    ("Pencairan Repo", "Pembelian", "repo / financing"),
    ("penempatan repo", "Penjualan", "repo / financing"),
    ("Top Up Repo", None, "repo / financing"),
    ("Reverse Repo", None, "repo / financing"),
    (None, "Eksekusi atas saham Perusahaan Terbuka yang dijaminkan", "pledge executed"),
    ("Hibah", "Lainnya", "gift / inheritance"),
    ("Restrukturisasi kepemilikan saham kelompok usaha dalam satu grup", None, "internal group transfer"),
    ("Program MESOP", None, "options exercised"),
    (None, "Pelaksanaan (Exercise) Efek Bersifat Ekuitas", "options exercised"),
])
def test_financing_and_transfers_are_not_market_trades(purpose, ttype, reason):
    assert non_market_reason(purpose, ttype) == reason


@pytest.mark.parametrize("purpose", ["Investasi", "Divestasi", "Trading", "Buyback program", "Menambah portofolio investasi", None, ""])
def test_ordinary_purposes_and_buybacks_stay_market_trades(purpose):
    assert non_market_reason(purpose, "Pembelian") is None


def test_direction_prefers_the_parsed_side_and_falls_back_to_the_header():
    assert row_direction("buy", 10, 5) == "akum" and row_direction("sell", 5, 10) == "dist"
    assert row_direction("other", 5, 10) == "akum" and row_direction(None, 10, 5) == "dist"
    assert row_direction("other", 5, 5) is None and row_direction(None, None, 5) is None


def test_v2_direction_skips_a_repo_that_v1_read_as_selling():
    rows = [  # ticker, is_insider, direction, before, after, purpose, transaction_type
        ("NSSS", False, "sell", 1_000, 400, "Penempatan Repo", "Penjualan"),      # financing: v1 said SUBSTANTIAL-DIST
        ("FILM", False, "buy", 400, 1_000, "Pencairan repo", "Pembelian"),        # taking it back: v1 said SUBSTANTIAL-AKUM
        ("BBCA", True, "buy", 100, 150, "Investasi", "Pembelian"),                # a real director purchase
        ("BBCA", False, "sell", 9_000, 8_000, "Divestasi", "Penjualan"),
    ]
    got = engine.direction2_from_rows(rows)
    assert got == {"BBCA": {"insider2_akum": True, "substantial2_dist": True}}


def test_the_v2_tags_fire_and_are_on_the_new_forward_clock():
    assert {"INSIDER2-AKUM", "INSIDER2-DIST", "SUBSTANTIAL2-AKUM", "SUBSTANTIAL2-DIST"} <= engine.V2_TAGS
    c = engine.Components(ticker="BBCA")
    engine._apply_direction2(c, {"insider2_akum": True, "substantial2_dist": True})
    tags = engine._classify(c)
    assert "INSIDER2-AKUM" in tags and "SUBSTANTIAL2-DIST" in tags
    assert "INSIDER-AKUM" not in tags                                            # v1 is untouched (its inputs were not set)


def test_every_new_tag_is_explained_in_the_glossary():
    from vg.web import glossary

    for tag in ("INSIDER2-AKUM", "INSIDER2-DIST", "SUBSTANTIAL2-AKUM", "SUBSTANTIAL2-DIST"):
        assert tag in glossary.TAGS and "repo" in glossary.TAGS[tag].rule.lower()      # the rule says what is left out


def test_the_stock_page_shows_the_purpose_and_marks_a_repo_row():
    from vg.web import stock as stockmod

    row = (date(2026, 11, 6), "PT Samuel Sekuritas", False, False, "", "sell", "Penjualan", 1_000_000, 50, date(2026, 11, 4),
           2_000_000, 0.07, 0.05, "https://x/f.pdf", "Penempatan Repo")
    v = stockmod.disclosure_view({"rows": [row], "total": 1, "filings": []})
    assert v["rows"][0]["purpose"] == "Penempatan Repo" and v["rows"][0]["not_market"] == "repo / financing"
    old = row[:14]                                                                # a 14-column row (older callers) still works
    assert stockmod.disclosure_view({"rows": [old], "total": 1, "filings": []})["rows"][0]["purpose"] == ""
