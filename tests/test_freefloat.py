"""vg.freefloat: parsing the free-float table of the monthly registry report (LBRE), on real report text."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from vg import freefloat as ff

WIB = ZoneInfo("Asia/Jakarta")

# BBCA, LBRE for September 2026 (announced 7-Oct-2026), as pdfplumber extracts it.
BBCA = """Informasi Saham Free Float
Keterangan Bulan Sebelumnya Bulan Ini
Jumlah saham non-warkat dimiliki oleh seluruh pemegang
52.453.691.120 52.453.691.120
saham kurang dari 5%
Jumlah saham tresuri non-warkat kurang dari 5% 433.298.700 433.298.700
Jumlah saham Free Float 51.823.837.380 51.820.646.928
Jumlah saham tercatat di Bursa per akhir bulan 122.042.299.500 122.042.299.500
% Saham Free Float 42,46 42,46
Jumlah Pemegang Saham Nasabah Pemilik SID
Bulan Sebelumnya Bulan Sekarang Perubahan
767.281 759.569 7.712
Posisi per 30 September 2026"""


def test_bbca_september_2026():
    f = ff.parse_lbre(BBCA)
    assert f.free_float_shares == 51_820_646_928 and f.listed_shares == 122_042_299_500 and f.free_float_pct == 42.46
    assert f.prev_free_float_shares == 51_823_837_380 and f.holders_sid == 759_569 and f.consistent


def test_a_report_whose_percentage_contradicts_its_own_share_counts_is_flagged():
    # MPIX (Oct-2026 sample): 517,574,308 / 1,562,574,308 = 33.1%, but the report says 28.24%.
    text = BBCA.replace("51.820.646.928", "517.574.308").replace("122.042.299.500 122.042.299.500", "1.562.574.308 1.562.574.308") \
               .replace("42,46 42,46", "28,24 28,24")
    f = ff.parse_lbre(text)
    assert f is not None and not f.consistent


def test_no_table_is_none_not_a_guess():
    assert ff.parse_lbre("Laporan Bulanan Registrasi Pemegang Efek\nPerihal ...") is None


def test_the_report_month_comes_from_the_text_and_falls_back_to_the_month_before_the_announcement():
    assert ff.stated_month(BBCA) == date(2026, 9, 30)
    assert ff.stated_month("no month here") is None
    assert ff.report_month(datetime(2026, 10, 7, 18, 14, tzinfo=WIB)) == date(2026, 9, 30)
    assert ff.report_month(datetime(2027, 1, 6, 9, 0, tzinfo=WIB)) == date(2026, 12, 31)


# Older LBRE template, lines copied from real reports read from IDX on 18 Nov 2026 (the holder block is the same two-month layout under
# the plain heading "Jumlah Pemegang Saham"; the free-float lines are the same as in the new template).
_OLD = """Jumlah saham Free Float {ff}
Jumlah saham tercatat di Bursa per akhir bulan {ls}
% Saham Free Float {pc}
Jumlah Pemegang Saham
Bulan Sebelumnya Bulan Sekarang Perubahan
{prev} {cur} {chg}
Penerima Manfaat Akhir dari Kepemilikan Saham"""
RSGK_2023 = _OLD.format(ff="57.564.060 57.564.060", ls="929.675.000 929.675.000", pc="6,19 6,19", prev="1.128", cur="1.210", chg="82")
MMIX_2024 = _OLD.format(ff="525.696.868 525.697.319", ls="2.400.090.468 2.400.090.919", pc="21,9 21,9", prev="2.658", cur="2.981", chg="323")
WIFI_2025 = _OLD.format(ff="1.050.382.298 1.044.303.798", ls="2.359.355.118 2.359.355.118", pc="44,52 44,26", prev="18.233", cur="24.278", chg="6.045")


def test_old_template_holders_are_read_with_their_basis_and_do_not_touch_holders_sid():
    for text, prev, cur in ((RSGK_2023, 1128, 1210), (MMIX_2024, 2658, 2981), (WIFI_2025, 18233, 24278)):
        f = ff.parse_lbre(text)
        assert f is not None
        assert (f.holders_prev, f.holders) == (prev, cur) and f.holders_basis == ff.BASIS_HOLDERS
        assert f.holders_sid is None                       # holders_sid stays "SID accounts, new template" so the stock page is unchanged


def test_new_template_gives_both_months_from_the_same_report_with_the_sid_basis():
    f = ff.parse_lbre(BBCA)
    assert (f.holders_prev, f.holders, f.holders_basis) == (767_281, 759_569, ff.BASIS_SID) and f.holders_sid == 759_569


def test_a_report_with_no_holder_row_has_no_holders_not_a_guess():
    text = "\n".join(ln for ln in RSGK_2023.splitlines() if "Pemegang Saham" not in ln and "Bulan Sebelumnya" not in ln
                      and not ln.startswith("1.128"))
    f = ff.parse_lbre(text)
    assert f is not None and f.holders is None and f.holders_prev is None and f.holders_basis is None


def test_the_other_pemegang_saham_headings_are_not_mistaken_for_the_holder_row():
    # The new template also has "Jumlah Pemegang Saham Nasabah Pemilik SID" followed by the block; the old regex must not fire on
    # other headings such as the beneficial-owner table.
    text = RSGK_2023.replace("Jumlah Pemegang Saham\nBulan Sebelumnya", "Pemegang Saham < 5%\nBulan Sebelumnya")
    f = ff.parse_lbre(text)
    assert f.holders is None and f.holders_basis is None


def test_the_schema_has_the_holder_columns_the_collector_writes():
    from pathlib import Path
    schema = (Path(__file__).resolve().parents[1] / "db" / "schema.sql").read_text(encoding="utf-8")
    for col in ("holders", "holders_prev", "holders_basis"):
        assert f"ALTER TABLE free_float_monthly ADD COLUMN IF NOT EXISTS {col} " in schema
    src = (Path(__file__).resolve().parents[1] / "src" / "vg" / "freefloat.py").read_text(encoding="utf-8")
    assert "holders = EXCLUDED.holders" in src and "%(hb)s" in src


# A holder count no company can have is a slip in the issuer's own report (BALI, Feb 2026: its share count under "Pemilik SID"); it is left out, not stored.
BALI_2026 = BBCA.replace("767.281 759.569 7.712", "3.492.522.500 3.492.522.500 0")


def test_an_implausible_holder_count_is_left_out_whole_and_the_free_float_figures_stay():
    f = ff.parse_lbre(BALI_2026)
    assert f is not None and f.free_float_pct == 42.46 and f.free_float_shares == 51_820_646_928.0                  # the free-float block is untouched
    assert (f.holders, f.holders_prev, f.holders_sid, f.holders_basis) == (None, None, None, None)


def test_the_holder_limit_is_a_line_not_a_filter_on_normal_reports():
    at = BBCA.replace("767.281 759.569 7.712", f"{ff.MAX_HOLDERS - 1:,}".replace(",", ".") + " " + f"{ff.MAX_HOLDERS:,}".replace(",", ".") + " 1")
    f = ff.parse_lbre(at)
    assert f.holders == ff.MAX_HOLDERS and f.holders_prev == ff.MAX_HOLDERS - 1 and f.holders_basis == "pemilik_sid"
    over = BBCA.replace("767.281 759.569 7.712", "1.000 " + f"{ff.MAX_HOLDERS + 1:,}".replace(",", ".") + " 1")
    assert ff.parse_lbre(over).holders is None                                                                          # one side over the limit: no clean change either
    assert ff.parse_lbre(BBCA).holders == 759_569 and ff.parse_lbre(BBCA).holders_prev == 767_281                      # a normal report is unchanged


def test_announcement_time_is_stored_as_naive_jakarta_time():
    # audit stage 1 #8 (20 Nov 2026): IDX sends naive WIB today; an aware value is converted to Jakarta wall-clock time first, so a
    # UTC database session could never move it 7 h earlier.
    naive = datetime(2026, 9, 3, 17, 22, 4)
    assert ff._wib_naive(naive) is naive
    assert ff._wib_naive(datetime.fromisoformat("2026-09-03T10:22:04+00:00")) == naive
    assert ff._wib_naive(datetime(2026, 9, 3, 17, 22, 4, tzinfo=ZoneInfo("Asia/Jakarta"))) == naive


def test_announcements_parser_normalises_an_offset():
    import json

    def reply(no, at):
        return {"pengumuman": {"JudulPengumuman": "Laporan Bulanan Registrasi Pemegang Efek", "Kode_Emiten": "bbca",
                               "NoPengumuman": no, "TglPengumuman": at}, "attachments": [{"FullSavePath": "x.pdf"}]}

    class _Src:
        def _download(self, day):
            return json.dumps({"Replies": [reply("1", "2026-09-03T17:22:04"), reply("2", "2026-09-03T10:22:04Z")]}).encode()

    got = {a["no"]: a["at"] for a in ff._announcements(_Src(), date(2026, 9, 3))}
    assert got == {"1": datetime(2026, 9, 3, 17, 22, 4), "2": datetime(2026, 9, 3, 17, 22, 4)}
    assert all(v.tzinfo is None for v in got.values())
