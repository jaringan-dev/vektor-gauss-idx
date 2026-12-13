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


# IBFN, LBRE for November 2026 (announced Dec 2026): the percentage row is renamed and carries "%" signs.
IBFN_NOV_2026 = """Informasi Saham Free Float
Keterangan Bulan Sebelumnya Bulan Ini
Jumlah saham Free Float 298.627.628 298.627.628
Jumlah saham tercatat di Bursa per akhir bulan 1.517.332.349 1.517.332.349
Persentase Saham Free Float 19,68% 19,68%
Keterangan Bulan Sebelumnya Persentase Bulan Ini Persentase
Jumlah saham tidak tercatat 2 0.00% 2 0.00%
Jumlah Pemegang Saham Nasabah Pemilik SID
Bulan Sebelumnya Bulan Sekarang Perubahan
2.390 2.390 0
November 2026"""


def test_the_november_2026_template_with_persentase_and_percent_signs_is_read():
    f = ff.parse_lbre(IBFN_NOV_2026)
    assert f is not None and f.consistent
    assert f.free_float_shares == 298_627_628 and f.listed_shares == 1_517_332_349 and f.free_float_pct == 19.68
    assert f.holders_sid == 2_390 and f.holders_prev == 2_390
    assert ff.stated_month(IBFN_NOV_2026) == date(2026, 11, 30)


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


# ---- a printed 0 under "Bulan Sekarang" is not a holder count (26 Nov 2026: 22 reports, e.g. ADCP Oct-2026 "17.427 0 17.427") -------------------

def test_a_current_month_count_of_zero_is_left_out_whole_and_the_free_float_figures_stay():
    zero = BBCA.replace("767.281 759.569 7.712", "17.427 0 17.427")
    f = ff.parse_lbre(zero)
    assert f is not None and f.free_float_pct == 42.46 and f.free_float_shares == 51_820_646_928.0 and f.consistent
    assert (f.holders, f.holders_prev, f.holders_sid, f.holders_basis) == (None, None, None, None)
    both = ff.parse_lbre(BBCA.replace("767.281 759.569 7.712", "0 0 0"))                         # BTEL: nothing reported at all
    assert (both.holders, both.holders_prev, both.holders_sid, both.holders_basis) == (None, None, None, None)


def test_a_previous_month_of_zero_is_kept_because_a_new_listing_has_none_the_month_before():
    f = ff.parse_lbre(BBCA.replace("767.281 759.569 7.712", "0 1.375 1.375"))
    assert (f.holders, f.holders_prev, f.holders_sid, f.holders_basis) == (1375, 0, 1375, "pemilik_sid")


def test_the_old_template_with_a_zero_current_count_is_left_out_too():
    block = "Jumlah Pemegang Saham Nasabah Pemilik SID\nBulan Sebelumnya Bulan Sekarang Perubahan\n767.281 759.569 7.712"
    assert block in BBCA
    old_ok = BBCA.replace(block, "Jumlah Pemegang Saham Bulan Sebelumnya Bulan Sekarang Perubahan 5.000 5.100 100")
    f_ok = ff.parse_lbre(old_ok)
    assert (f_ok.holders, f_ok.holders_prev, f_ok.holders_basis, f_ok.holders_sid) == (5100, 5000, "jumlah_pemegang_saham", None)      # the sample really is the old template
    f = ff.parse_lbre(old_ok.replace("5.000 5.100 100", "5.000 0 5.000"))
    assert f is not None and (f.holders, f.holders_prev, f.holders_basis, f.holders_sid) == (None, None, None, None)


def test_a_dash_and_a_normal_report_are_as_before():
    assert ff.parse_lbre(BBCA.replace("767.281 759.569 7.712", "- - -")).holders is None
    f = ff.parse_lbre(BBCA)
    assert (f.holders, f.holders_prev, f.holders_sid, f.holders_basis) == (759_569, 767_281, 759_569, "pemilik_sid")


# ---- re-reading the archived PDFs of the stored zero-count reports -----------------------------------------------------------------------

class _HCur:
    def __init__(self, rows):
        self.rows, self.sql = rows, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self.sql.append((sql, params))

    def fetchall(self):
        return self.rows


def _reparse_env(monkeypatch, tmp_path, rows, files):
    """files: {stem: [pdf text, ...]} written under <artifact_dir>/idx_lbre_pdf/<stem>/; the 'PDF' is its own text (pdfplumber is stubbed)."""
    import types

    import vg.config
    import vg.db

    monkeypatch.setattr(vg.config, "CONFIG", types.SimpleNamespace(artifact_dir=tmp_path))
    for stem, texts in files.items():
        d = tmp_path / ff.RAW_PDF_SOURCE / stem
        d.mkdir(parents=True)
        for i, t in enumerate(texts):
            (d / f"{i:016d}.pdf").write_bytes(t.encode())
    monkeypatch.setattr(ff, "_pdf_text", lambda blob: blob.decode())
    cur = _HCur(rows)
    monkeypatch.setattr(vg.db, "connect", lambda: cur)
    return cur


def _row(t, no, sid=0, hold=0, prev=17427, basis="pemilik_sid", month=date(2026, 10, 31)):
    return (t, month, no, sid, hold, prev, basis)


def test_the_zero_reports_are_corrected_from_their_archived_pdf_and_only_the_holder_columns(monkeypatch, tmp_path):
    zero = BBCA.replace("767.281 759.569 7.712", "17.427 0 17.427")
    cur = _reparse_env(monkeypatch, tmp_path, [_row("ADCP", "DE/XI/2026-3418")], {"ADCP-DE_XI_2026-3418": [zero]})
    plan = ff.reparse_holders()
    assert plan["candidates"] == 1 and plan["changed"] == [("ADCP", "2026-10-31", (0, 0, 17427), (None, None, None))] and plan["updated"] == 0
    assert not [s for s, _p in cur.sql if s.startswith("UPDATE")]                                  # counting only
    done = ff.reparse_holders(apply=True)
    updates = [(s, p) for s, p in cur.sql if s.startswith("UPDATE")]
    assert done["updated"] == 1 and len(updates) == 1
    assert updates[0][1] == (None, None, None, None, "ADCP", date(2026, 10, 31))
    assert "free_float" not in updates[0][0].split("SET")[1].split("WHERE")[0]                       # only the four holder columns are written


def test_a_row_the_archive_cannot_settle_is_left_alone_and_listed(monkeypatch, tmp_path):
    zero = BBCA.replace("767.281 759.569 7.712", "17.427 0 17.427")
    fine = BBCA.replace("767.281 759.569 7.712", "17.427 17.500 73")
    other = BBCA.replace("767.281 759.569 7.712", "17.427 18.000 573")
    rows = [_row("NOPD", "1"), _row("TWOF", "2"), _row("SAME", "3", sid=17500, hold=17500)]
    cur = _reparse_env(monkeypatch, tmp_path, rows, {"TWOF-2": [fine, other], "SAME-3": [fine]})
    res = ff.reparse_holders(apply=True)
    assert res["no_pdf"] == [("NOPD", "2026-10-31")] and res["ambiguous"] == [("TWOF", "2026-10-31")]       # two DIFFERENT usable counts: not guessed
    assert res["unchanged"] == 1 and res["updated"] == 0 and not [s for s, _p in cur.sql if s.startswith("UPDATE")]


# ---- one announcement with two PDFs: a usable twin wins over the one that prints 0 (BWPT, Sep-2026) -----------------------------------------

def test_the_choice_between_attachments_is_the_first_usable_one_of_the_same_report():
    def fig(**o):
        base = dict(free_float_shares=100.0, listed_shares=400.0, free_float_pct=25.0, prev_free_float_shares=100.0, prev_listed_shares=400.0,
                    holders_sid=1200, consistent=True, holders=1200, holders_prev=1100, holders_basis="pemilik_sid")
        base.update(o)
        return ff.LbreFigures(**base)

    zero = fig(holders_sid=None, holders=None, holders_prev=None, holders_basis=None)
    good, good2 = fig(), fig(holders=1300, holders_sid=1300)
    other_report = fig(free_float_shares=90.0, free_float_pct=22.5)
    assert ff.pick_figures([]) is None
    assert ff.pick_figures([(zero, "a", None), (good, "b", None)])[1] == "b"                      # the usable twin beats the 0
    assert ff.pick_figures([(good, "a", None), (good2, "b", None)])[1] == "a"                     # both usable: the first stays
    assert ff.pick_figures([(zero, "a", None), (zero, "b", None)])[1] == "a"                      # none usable: the first, as before
    assert ff.pick_figures([(zero, "a", None), (other_report, "b", None)])[1] == "a"              # a usable attachment of ANOTHER report is not taken
    assert ff.same_report(good, good2) and not ff.same_report(good, other_report)


def test_two_pdfs_of_one_announcement_are_settled_when_only_one_is_usable_and_it_agrees_with_the_stored_previous_count(monkeypatch, tmp_path):
    zero = BBCA.replace("767.281 759.569 7.712", "36.195 0 36.195")
    good = BBCA.replace("767.281 759.569 7.712", "36.195 36.585 390")
    cur = _reparse_env(monkeypatch, tmp_path, [_row("BWPT", "071", prev=36195, month=date(2026, 9, 30))], {"BWPT-071": [zero, good]})
    res = ff.reparse_holders(apply=True)
    assert res["ambiguous"] == [] and res["changed"] == [("BWPT", "2026-09-30", (0, 0, 36195), (36585, 36585, 36195))] and res["updated"] == 1
    assert [p for s, p in cur.sql if s.startswith("UPDATE")] == [(36585, 36585, 36195, "pemilik_sid", "BWPT", date(2026, 9, 30))]


def test_the_usable_twin_is_not_taken_when_it_disagrees_with_the_stored_row_or_describes_another_report(monkeypatch, tmp_path):
    zero = BBCA.replace("767.281 759.569 7.712", "36.195 0 36.195")
    good = BBCA.replace("767.281 759.569 7.712", "36.195 36.585 390")
    elsewhere = good.replace("42,46 42,46", "40,00 40,00").replace("51.820.646.928", "48.816.919.800")        # another report's free float
    rows = [_row("PREV", "1", prev=30000), _row("ELSE", "2", prev=36195)]
    cur = _reparse_env(monkeypatch, tmp_path, rows, {"PREV-1": [zero, good], "ELSE-2": [zero, elsewhere]})
    res = ff.reparse_holders(apply=True)
    assert sorted(res["ambiguous"]) == [("ELSE", "2026-10-31"), ("PREV", "2026-10-31")] and res["updated"] == 0 and not res["changed"]


def test_the_reparse_command_counts_by_default_and_writes_only_with_apply(monkeypatch, capsys):
    import vg.__main__ as cli

    seen = []
    monkeypatch.setattr(ff, "reparse_holders", lambda apply=False: (seen.append(apply), {"candidates": 22, "changed": [("ADCP", "2026-10-31", (0, 0, 17427), (None, None, None))],
                        "unchanged": 0, "no_pdf": [], "unreadable": [], "ambiguous": [], "updated": 1 if apply else 0})[1])
    assert cli.main(["reparse-holders"]) == 0 and "nothing written (use --apply)" in capsys.readouterr().out and seen == [False]
    assert cli.main(["reparse-holders", "--apply"]) == 0 and "1 updated" in capsys.readouterr().out and seen == [False, True]


# ---- the report month (review 13 Dec 2026: 90 stored months ended after their own announcement; 1,006 rows looked public too early).
# Lines below are from archived reports, as pdfplumber extracts them.

KAEF_JAN_2026 = "Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada 31 Agustus 2027"     # the issuer's typo
KAEF_JAN_2026_FIX = ("Mengoreksi surat kami nomor : 003/PR000/05/II/2026 tanggal 05 Februari 2026 perihal Laporan Bulanan Registrasi\n"
                     + KAEF_JAN_2026)
MAHA_SEP_2026_FIX = "Mengoreksi surat kami nomor : 031/MHA-CORSEC/LPR/X/2026 tanggal 08 Oktober 2026 perihal Laporan Bulanan"
AALI_MAR_2026_FIX = ("Mengoreksi surat kami nomor : FIN-IR/AAL/EXT/009/IV/2026 tanggal 10 April 2026 perihal Laporan Bulanan Registrasi\n"
                     "Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada 31 Maret 2026\n"
                     "Correction to our previous announcement number : FIN-IR/AAL/EXT/009A/IV/2026 dated 24 April 2026 with the subject")
ENGLISH = "The Company submits the Monthly Report on Securities Holder Registration which ends in 31 October 2026"


def test_the_period_sentence_wins_over_letter_dates():
    assert ff.report_period(AALI_MAR_2026_FIX, datetime(2026, 4, 24, 16, 0)) == (date(2026, 3, 31), "period")
    assert ff.report_period(ENGLISH, datetime(2026, 11, 9, 9, 0)) == (date(2026, 10, 31), "period")


def test_a_month_after_the_announcement_is_rejected_and_says_so():
    assert ff.report_period(KAEF_JAN_2026, datetime(2026, 2, 5, 14, 51)) == (None, "none+rejected")      # caller: report_month -> Jan 2026
    assert ff.report_period(KAEF_JAN_2026_FIX, datetime(2026, 2, 6, 8, 55)) == (date(2026, 1, 31), "correction+rejected")
    assert ff.report_period(KAEF_JAN_2026) == (date(2027, 8, 31), "period")                              # without a date nothing is judged


def test_a_correction_that_only_names_the_corrected_letter_is_the_month_before_that_letter():
    assert ff.report_period(MAHA_SEP_2026_FIX, datetime(2026, 10, 23, 10, 0)) == (date(2026, 9, 30), "correction")


def test_letter_dates_never_count_as_the_month_but_attachment_names_do():
    text = "Jakarta, tanggal 07 Oktober 2026\nLampiran 1. DPS - Laporan Bulan September 2026"
    assert ff.report_period(text, datetime(2026, 10, 7, 18, 0)) == (date(2026, 9, 30), "name")
    assert ff.report_period("Mengoreksi surat kami tanggal 31 Februari 2026", datetime(2026, 3, 5)) == (None, "none")   # not a date: no crash
    assert ff.report_period("no month here", datetime(2026, 3, 5)) == (None, "none")


def test_the_old_tests_month_examples_still_hold():
    assert ff.stated_month(BBCA, datetime(2026, 10, 7, 18, 14)) == date(2026, 9, 30)                     # "Posisi per 30 September 2026"
    assert ff.stated_month(IBFN_NOV_2026, datetime(2026, 12, 8, 9, 0)) == date(2026, 11, 30)


# Real lines of three reports where the first version of the rule went wrong (comparison on archived PDFs, 13 Dec 2026).
CLEO_MAR_2025 = ("Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada 31 Maret 2024\n1. CLEO PER MARET 2025..pdf\n"
                 "The Company hereby announce Monthly Report of Securities Holders Registration which ends in 31 March 2024\n1. CLEO PER MARET 2025..pdf")
HUMI_AUG_2023_LIST = "PER TANGGAL 31 Agustus 2023\nJakarta,1 September 2023"
KKGI_JAN_2024_LIST = ("Nomor : HM.03.02/1/2/1/CPS/CPS/EDII-24 Jakarta, 01 Februari 2024\n"
                      "1. Menunjuk Keputusan Ketua BAPEPAM No.: Kep-669/BL/2012 tanggal 13 Desember 2012 Peraturan Nomor\n"
                      "Bulan dan Tahun : Januari 2024\nJakarta ,1 Februari 2024")


def test_a_period_sentence_with_a_wrong_year_loses_to_an_attachment_name_with_the_expected_month():
    assert ff.report_period(CLEO_MAR_2025, datetime(2025, 4, 10, 9, 0)) == (date(2025, 3, 31), "name-over-period")


def test_a_position_date_is_a_period_not_a_letter_date():
    assert ff.report_period(HUMI_AUG_2023_LIST, datetime(2023, 9, 8, 9, 0)) == (date(2023, 8, 31), "period")


def test_a_regulation_date_is_not_a_letter_and_the_letter_head_date_is_skipped_without_being_counted():
    assert ff.report_period(KKGI_JAN_2024_LIST, datetime(2024, 2, 7, 9, 0)) == (date(2024, 1, 31), "name")


ASPI_OCT_2026_FIX = ("Mengoreksi surat kami nomor : 0367ASPI tanggal 09 November 2026 perihal Laporan Bulanan Registrasi Pemegang\n"
                     "1. KEP SAHAM DirKom ASPI JUNI 2026.pdf\n"
                     "Correction to our previous announcement number : 0367R-ASPI dated 10 November 2026 with the subject of Monthly")


def test_in_a_correction_the_corrected_letter_beats_an_attachment_name():
    assert ff.report_period(ASPI_OCT_2026_FIX, datetime(2026, 11, 10, 9, 0)) == (date(2026, 10, 31), "correction")


# The template used since about May 2026 (free-float impact check, 13 Dec 2026: the period sentence was read in 14 of the reports for Aug-Nov 2026).
# Real lines, as pdfplumber extracts them: the year follows a dash, often after a line break, and the English line keeps the Indonesian name.
MPIX_AUG_2026 = ("Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan Agustus\n- 2026 Sebagai Berikut :\n"
                 "Jumlah saham tercatat di Bursa per akhir bulan 1.562.574.308 1.562.574.308\nTanggal dan Waktu 09-09-2026 11:57\n1. MPIX31082026.pdf\n"
                 "The Company hereby announce Monthly Report of Securities Holders Registration which ends in Agustus - 2026")
MPIX_AUG_2026_FIX = ("Mengoreksi surat kami nomor : 115/MPI/2026 tanggal 09 September 2026 perihal Laporan Bulanan Registrasi\n" + MPIX_AUG_2026 +
                     "\nCorrection to our previous announcement number : 127/MPI/2026 dated 04 November 2026 with the subject of Monthly")
PEGE_SEP_2026_FIX = ("Mengoreksi surat kami nomor : 057/PGK-CS/X/2026 tanggal 08 Oktober 2026 perihal Laporan Bulanan Registrasi\n"
                     "Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan\nSeptember - 2026 Sebagai Berikut :\n"
                     "Correction to our previous announcement number : 057A/PGK-CS/X/2026 dated 10 November 2026 with the subject of\n"
                     "The Company hereby announce Monthly Report of Securities Holders Registration which ends in September - 2026")
PEGE_OCT_2026 = ("Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan Oktober -\n2026 Sebagai Berikut :\n"
                 "The Company hereby announce Monthly Report of Securities Holders Registration which ends in Oktober - 2026")
NO_MONTH = "Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan\nSebagai Berikut :"


def test_the_end_of_month_template_is_a_period_sentence():
    assert ff.report_period(MPIX_AUG_2026, datetime(2026, 9, 9, 11, 57)) == (date(2026, 8, 31), "period")
    assert ff.report_period(PEGE_OCT_2026, datetime(2026, 11, 10, 12, 12)) == (date(2026, 10, 31), "period")


def test_a_late_correction_in_the_new_template_keeps_the_month_it_names():
    # MPIX 127, 4 Nov 2026: corrects the August report; before, the period went unread and the month came from the corrected letter by luck or not at all
    assert ff.report_period(MPIX_AUG_2026_FIX, datetime(2026, 11, 4, 17, 20)) == (date(2026, 8, 31), "period")
    # PEGE 057A, announced 10 Nov with the October report the same day: it describes September
    assert ff.report_period(PEGE_SEP_2026_FIX, datetime(2026, 11, 10, 12, 29)) == (date(2026, 9, 30), "period")


def test_end_of_month_without_a_month_is_not_a_period():
    assert ff.report_period(NO_MONTH, datetime(2026, 10, 5, 13, 26)) == (None, "none")


# Real lines where the end-of-month reading met an issuer's stale year or a late report (comparison on 900 archived PDFs, 13 Dec 2026).
ESTA_SEP_2026 = ("Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan\nSeptember - 2025 Sebagai Berikut :\n"
                 "Tanggal dan Waktu 12-10-2026 08:59\n1. ESTA - Laporan Registrasi Pemegang Efek 202609.pdf\n"
                 "The Company hereby announce Monthly Report of Securities Holders Registration which ends in September - 2025")
PNSE_OCT_2026_LATE = ("Jakarta, 28 November 2026\n"
                      "Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan Oktober 2026 sebagai berikut:\n"
                      "The Company hereby announce Monthly Report of Securities Holders Registration which ends in October 2026")
TRAM_MAR_2026_LATE = ("Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan Maret -\n2026 Sebagai Berikut :\n"
                      "The Company hereby announce Monthly Report of Securities Holders Registration which ends in Maret - 2026")


def test_a_stale_year_in_the_new_template_is_the_expected_month():
    assert ff.report_period(ESTA_SEP_2026, datetime(2026, 10, 12, 8, 59)) == (date(2026, 9, 30), "period-year-fixed")


def test_a_late_report_keeps_the_month_it_names_even_when_another_month_appears():
    assert ff.report_period(PNSE_OCT_2026_LATE, datetime(2026, 12, 1, 10, 0)) == (date(2026, 10, 31), "period")
    assert ff.report_period(TRAM_MAR_2026_LATE, datetime(2026, 11, 11, 14, 51)) == (date(2026, 3, 31), "period")


HBAT_APR_2026 = ("Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan Maret -\n2026 Sebagai Berikut :\n"
                 "Tanggal dan Waktu 07-05-2026 13:05\n1. PDF BEI E-Reporting HBAT Per 30 April 2026.pdf\n"
                 "The Company hereby announce Monthly Report of Securities Holders Registration which ends in Maret - 2026")
MEDS_AUG_2026 = ("Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan\nSeptember - 2025 Sebagai Berikut :\n"
                 "1. Laporan Registrasi Bulanan MEDS Agustus 2026.pdf\n"
                 "The Company hereby announce Monthly Report of Securities Holders Registration which ends in September - 2025")
PNSE_OCT_2026_STALE = ("Perseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan Oktober -\n2025 Sebagai Berikut :\n"
                       "1. PNSE_OJK_OKTOBER 2026.pdf")


def test_a_stale_period_sentence_loses_to_an_attachment_file_name_with_the_expected_month():
    assert ff.report_period(HBAT_APR_2026, datetime(2026, 5, 7, 13, 5)) == (date(2026, 4, 30), "name-over-period")
    assert ff.report_period(MEDS_AUG_2026, datetime(2026, 9, 7, 9, 33)) == (date(2026, 8, 31), "name-over-period")
    assert ff.report_period(PNSE_OCT_2026_STALE, datetime(2026, 11, 10, 9, 20)) == (date(2026, 10, 31), "name-over-period")   # "_OKTOBER"


INDX_OCT_2026 = ("L-060/XI/2026/TL/SK/CORSEC/DFR\nPerseroan menyampaikan Laporan Bulanan Registrasi Pemegang Efek yang berakhir pada akhir bulan\n"
                 "September - 2025 Sebagai Berikut :\nTanggal dan Waktu 10-11-2026 13:58\n"
                 "The Company hereby announce Monthly Report of Securities Holders Registration which ends in September - 2025")


def test_a_period_over_a_year_before_the_expected_month_is_a_stale_template_and_says_so():
    # the October 2026 report (its number and figures follow September's); the caller falls back to report_month -> Oct 2026
    assert ff.report_period(INDX_OCT_2026, datetime(2026, 11, 10, 13, 58)) == (None, "none+stale")
    assert ff.report_period(TRAM_MAR_2026_LATE, datetime(2026, 11, 11, 14, 51))[1] == "period"           # 7 months late: believed
