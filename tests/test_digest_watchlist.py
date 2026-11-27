"""The Telegram digest's WATCHLIST section follows the list the user keeps on /today, not VG_WATCHLIST."""
from __future__ import annotations

from vg import digest
from vg.web import watchlist as wl


def test_manual_list_is_what_the_table_holds(monkeypatch):
    monkeypatch.setattr(wl, "load", lambda: ["BBCA", "TLKM"])
    assert digest.manual_watchlist() == ["BBCA", "TLKM"]


def test_empty_table_means_empty_list_not_env_fallback(monkeypatch):
    monkeypatch.setattr(wl, "load", lambda: [])
    monkeypatch.setattr(digest.CONFIG.__class__, "watchlist", ["BBRI"], raising=False)
    assert digest.manual_watchlist() == []


def test_unreadable_table_does_not_crash_the_digest(monkeypatch):
    def boom():
        raise RuntimeError('relation "user_watchlist" does not exist')

    monkeypatch.setattr(wl, "load", boom)
    assert digest.manual_watchlist() == []


def test_suspended_stock_with_a_zero_volume_row_gets_the_suspend_line():
    """The exchange summary keeps a suspended stock as a row (last price, volume 0): ADHI/WIKA/BTPN on the VPS, 26 Nov 2026."""
    from datetime import date

    halt = (date(2026, 11, 24), "Penghentian Sementara Perdagangan Efek")
    line = digest._halt_note("ADHI", halt, 0.0)
    assert line is not None
    assert "ADHI" in line and "disuspend sejak 24 Nov 2026" in line and "Penghentian Sementara" in line


def test_suspend_line_also_covers_a_missing_row_and_trims_a_long_title():
    from datetime import date

    line = digest._halt_note("WIKA", (date(2026, 11, 18), "x" * 100), None)
    assert line is not None and "x" * 57 + "..." in line and "x" * 58 not in line


def test_traded_stock_or_one_without_a_halt_notice_gets_no_suspend_line():
    from datetime import date

    halt = (date(2026, 11, 24), "Penghentian Sementara Perdagangan Efek")
    assert digest._halt_note("BTPN", halt, 85700.0) is None  # traded today (e.g. reopened, notice not collected yet)
    assert digest._halt_note("MYOR", None, 0.0) is None  # volume 0 without a notice is just a quiet day
    assert digest._halt_note("MYOR", None, None) is None
