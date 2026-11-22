"""Shareholders above 1% (KSEI data on IDX's Data Kepemilikan Saham page): the file list, the workbook, the collector, the stock panel."""

from __future__ import annotations

import io
import zipfile
from datetime import date

from vg import holders1pct
from vg.sources import holders1pct as src
from vg.web import stock as stockmod
from vg.web.narrative import FORBIDDEN

# Shaped like the real page (22 Nov 2026): the same minified Nuxt rows as the HSC page; the 1% files among daily 5% files.
PAGE = (
    "<html><body><script>window.__NUXT__=(function(a,r){return {fetch:{\"x:0\":{tableData:["
    '{Description:"Pemegang Saham di Atas 5% per 19 November 2026",Prospectus:"https:\\u002F\\u002Fwww.idx.co.id\\u002FMedia\\u002Fa\\u002Flima.xlsx",ListingDate:r},'
    '{Description:"Data Klasifikasi Investor per 30 Oktober 2026",Prospectus:"https:\\u002F\\u002Fwww.idx.co.id\\u002FMedia\\u002Fb\\u002Fpeng-2026-10-00028-klasifikasi.xlsx",ListingDate:r},'
    '{Description:"Pemegang Saham di Atas 1% per 30 Oktober 2026",Prospectus:"https:\\u002F\\u002Fwww.idx.co.id\\u002FMedia\\u002Fwlef2nvt\\u002Fpeng-2026-10-00029-satu-persen.xlsx",ListingDate:r},'
    '{Description:"Pemegang Saham di Atas 1% per 31 Agt 2026",Prospectus:a,ListingDate:r},'
    '{Description:"Pemegang Saham di Atas 1% per 27 Februari 2026",Prospectus:"https:\\u002F\\u002Fwww.idx.co.id\\u002FMedia\\u002Fc\\u002Fpeng-02-satu-persen.xlsx",ListingDate:r},'
    '{Description:"Pemegang Saham di Atas 1% per 31 Mars 2026",Prospectus:"https:\\u002F\\u002Fx\\u002Fbad-month.xlsx",ListingDate:r},'
    '{Description:"Pemegang Saham di Atas 1% per 30 Juni 2026",Prospectus:"https:\\u002F\\u002Fx\\u002Fnot-a-workbook.pdf",ListingDate:r}'
    ']}}}}("https:\\u002F\\u002Fwww.idx.co.id\\u002FMedia\\u002Ffahlw1o2\\u002Fpeng-2026-08-00023-satu-persen.xlsx",null));</script></body></html>'
)

HEADER = ["DATE", "SHARE_CODE", "ISSUER_NAME", "INVESTOR_NAME", "INVESTOR_CLASSIFICATION", "CONTROLLER_OR_AFFILIATE", "LOCAL_FOREIGN",
          "NATIONALITY", "DOMICILE", "HOLDINGS_SCRIPLESS", "HOLDINGS_SCRIP", "TOTAL_HOLDING_SHARES", "PERCENTAGE"]


def _xlsx(rows: list[list], header=HEADER, serial: int = 46325) -> bytes:
    """A minimal workbook like KSEI's: disclaimer rows, a blank row, the header in row 5, then data (DATE as an Excel serial)."""
    strings: list[str] = []

    def s(v):
        if v not in strings:
            strings.append(v)
        return strings.index(v)

    def cell(ref, v):
        if v is None:
            return f'<c r="{ref}"/>'
        if isinstance(v, (int, float)):
            return f'<c r="{ref}"><v>{v}</v></c>'
        return f'<c r="{ref}" t="s"><v>{s(v)}</v></c>'

    cols = "ABCDEFGHIJKLMN"
    body = [f'<row r="1">{cell("A1", "*Penafian: ...")}</row>', f'<row r="2">{cell("A2", "*Disclaimer: ...")}</row>',
            f'<row r="3">{cell("A3", "[PUBLIC]")}</row>', '<row r="4"/>',
            '<row r="5">' + "".join(cell(f"{cols[i]}5", h) for i, h in enumerate(header)) + "</row>"]
    for n, r in enumerate(rows, start=6):
        vals = [serial, *r]
        body.append(f'<row r="{n}">' + "".join(cell(f"{cols[i]}{n}", v) for i, v in enumerate(vals)) + "</row>")
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    sheet = f'<worksheet {ns}><sheetData>{"".join(body)}</sheetData></worksheet>'
    sst = f'<sst {ns}>' + "".join(f"<si><t>{x}</t></si>" for x in strings) + "</sst>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/sharedStrings.xml", sst)
    return buf.getvalue()


BBCA = [
    ["BBCA", "BANK CENTRAL ASIA Tbk", "PT DWIMURIA INVESTAMA ANDALAN", "Corporate", "CONTROLLER", "L", None, "INDONESIA", 0, 67729950000, 67729950000, 54.94],
    ["BBCA", "BANK CENTRAL ASIA Tbk", "ANTHONI SALIM", "Individual", "", "L", "INDONESIAN", "INDONESIA", 1416306835, 0, 1416306835, 1.1500000000000001],
    ["AADI", "ADARO ANDALAN INDONESIA Tbk", "FTAG INVESTMENT BANK LTD", "Financial Institutional", "", "F", None, "MALAYSIA", 88896100, 0, 88896100, 1.14],
]


# ---- the page -------------------------------------------------------------------------------------------------------------------

def test_the_list_keeps_only_the_monthly_1pct_workbooks_oldest_first():
    files = src.parse_listing(PAGE)
    assert [(f.month_end.isoformat(), f.url.rsplit("/", 1)[-1]) for f in files] == [
        ("2026-02-27", "peng-02-satu-persen.xlsx"), ("2026-08-31", "peng-2026-08-00023-satu-persen.xlsx"),   # 'Agt' and a variable URL
        ("2026-10-30", "peng-2026-10-00029-satu-persen.xlsx")]
    assert files[-1].url == "https://www.idx.co.id/Media/wlef2nvt/peng-2026-10-00029-satu-persen.xlsx"      # / unescaped
    assert src.parse_listing("<html>Just a moment...</html>") == []                                          # a bad month or a PDF is left out


# ---- the workbook ---------------------------------------------------------------------------------------------------------------

def test_the_workbook_is_read_by_header_name_with_dates_shares_and_controller():
    rows = src.parse_workbook(_xlsx(BBCA))
    assert len(rows) == 3 and {r.month_end for r in rows} == {date(2026, 10, 30)}                          # Excel serial 46325
    d = rows[0]
    assert (d.ticker, d.row_seq, d.investor, d.controller, d.origin, d.scrip, d.scripless, d.total, d.pct) == \
        ("BBCA", 1, "PT DWIMURIA INVESTAMA ANDALAN", "CONTROLLER", "L", 67729950000, 0, 67729950000, 54.94)
    assert rows[1].controller is None and rows[1].pct == 1.15 and rows[1].row_seq == 2
    assert rows[2].ticker == "AADI" and rows[2].row_seq == 1 and rows[2].origin == "F"


def test_an_older_workbook_without_the_controller_column_still_reads():
    header = [h for h in HEADER if h != "CONTROLLER_OR_AFFILIATE"]
    rows = src.parse_workbook(_xlsx([[*r[:4], *r[5:]] for r in BBCA], header=header, serial=46080))
    assert rows[0].controller is None and rows[0].pct == 54.94 and rows[0].month_end == date(2026, 2, 27)


def test_a_file_that_is_not_the_report_is_refused():
    import pytest
    with pytest.raises(ValueError):
        src.parse_workbook(_xlsx([], header=["SOMETHING", "ELSE"]))


# ---- the collector --------------------------------------------------------------------------------------------------------------

class _Src:
    name, tier = "idx_holders1pct", 0

    def __init__(self, files, books):
        self.files, self.books, self.asked = files, books, []

    def fetch(self):
        return src.ListingResult("ok", self.name, self.tier, files=self.files, raw_bytes=b"<html>page</html>")

    def fetch_workbook(self, url):
        self.asked.append(url)
        body = self.books[url]
        if body is None:
            return src.WorkbookResult("blocked", self.name, self.tier, raw_bytes=b"cf-chl", detail="HTTP 403")
        return src.WorkbookResult("ok", self.name, self.tier, raw_bytes=body)


class _Cur:
    def __init__(self, db):
        self.db, self.log, self._rows = db, [], []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append(sql)
        if "SELECT DISTINCT month_end" in sql:
            self._rows = [(m,) for m in self.db["months"]]
        elif sql.startswith("DELETE FROM holders_1pct"):
            self.db["deleted"].append(params[0])

    def fetchall(self):
        return self._rows


class _Conn(_Cur):
    def cursor(self):
        return self


def _run(monkeypatch, files, books, have=(), refetch=False):
    import vg.db

    db = {"months": set(have), "deleted": [], "rows": [], "stored": []}
    monkeypatch.setattr(vg.db, "connect", lambda: _Conn(db))
    monkeypatch.setattr(vg.db, "upsert_many", lambda cur, table, cols, rows, **k: (db["rows"].extend(rows), len(rows))[1])
    monkeypatch.setattr(holders1pct.artifacts, "store", lambda source, d, content, **k: (db["stored"].append((source, d, k.get("ext"))), ("p", "sha" + str(len(db["stored"])), len(content)))[1])
    monkeypatch.setattr(holders1pct.artifacts, "record", lambda *a, **k: None)
    s = _Src(files, books)
    return holders1pct.collect(refetch=refetch, src=s), s, db


def test_only_new_months_are_downloaded_and_every_byte_is_archived(monkeypatch):
    oct_ = src.MonthFile(date(2026, 10, 30), "https://x/oct.xlsx", "Pemegang Saham di Atas 1% per 30 Oktober 2026")
    sep = src.MonthFile(date(2026, 9, 30), "https://x/sep.xlsx", "Pemegang Saham di Atas 1% per 30 September 2026")
    (status, n, detail), s, db = _run(monkeypatch, [sep, oct_], {"https://x/oct.xlsx": _xlsx(BBCA)}, have={date(2026, 9, 30)})
    assert status == "ok" and n == 3 and s.asked == ["https://x/oct.xlsx"] and "stored 2026-10-30" in detail
    assert ("idx_holders1pct", date(2026, 10, 30), "xlsx") in db["stored"] and db["stored"][0][2] == "html"   # page + workbook kept
    assert db["deleted"] == [date(2026, 10, 30)] and db["rows"][0][-4] == "https://x/oct.xlsx" and db["rows"][0][-3] == "sha2"


def test_a_workbook_whose_dates_do_not_match_its_title_is_not_stored(monkeypatch):
    sep = src.MonthFile(date(2026, 9, 30), "https://x/sep.xlsx", "...")
    (status, n, detail), _s, db = _run(monkeypatch, [sep], {"https://x/sep.xlsx": _xlsx(BBCA)})            # the rows say 30 Oct
    assert status == "error" and n == 0 and db["rows"] == [] and "do not match the title" in detail


def test_a_blocked_file_is_reported_and_the_others_still_land(monkeypatch):
    a = src.MonthFile(date(2026, 10, 30), "https://x/oct.xlsx", "...")
    b = src.MonthFile(date(2026, 8, 31), "https://x/aug.xlsx", "...")
    (status, n, detail), _s, _db = _run(monkeypatch, [b, a], {"https://x/oct.xlsx": _xlsx(BBCA), "https://x/aug.xlsx": None})
    assert status == "partial" and n == 3 and "2026-08-31: HTTP 403" in detail


def test_the_engine_never_reads_the_table():
    from pathlib import Path
    engine = Path("src/vg/engine").rglob("*.py")
    assert not any("holders_1pct" in p.read_text(encoding="utf-8") for p in engine)


# ---- the stock page -------------------------------------------------------------------------------------------------------------

def _db_rows():
    oct_, sep = date(2026, 10, 30), date(2026, 9, 30)
    url = "https://www.idx.co.id/Media/w/oct.xlsx"
    return [
        (oct_, 1, "PT DWIMURIA INVESTAMA ANDALAN", "Corporate", "CONTROLLER", "L", 0, 67729950000, 67729950000, 54.94, url),
        (oct_, 2, "ANTHONI SALIM", "Individual", None, "L", 1416306835, 0, 1416306835, 1.15, url),
        (oct_, 3, "NEW FUND", "Mutual Funds", None, "F", 130000000, 0, 130000000, 1.05, url),
        (sep, 1, "PT DWIMURIA INVESTAMA ANDALAN", "Corporate", "CONTROLLER", "L", 0, 67729950000, 67729950000, 54.94, url),
        (sep, 2, "ANTHONI SALIM", "Individual", None, "L", 1300000000, 0, 1300000000, 1.06, url),
        (sep, 3, "GONE FUND", "Mutual Funds", None, "F", 125000000, 0, 125000000, 1.01, url),
    ]


def test_the_panel_lists_the_newest_month_largest_first_in_lots():
    v = stockmod.holders1pct_view(_db_rows())
    assert v["month"] == "2026-10-30" and v["n"] == 3 and v["total"] == "57.14%"
    top = v["rows"][0]
    assert top["investor"] == "PT DWIMURIA INVESTAMA ANDALAN" and top["scrip"] == "677.3M lot" and top["scripless"] == "—"
    assert top["controller"] == "Controller" and v["rows"][1]["scripless"] == "14.2M lot" and v["largest"]["pct"] == "54.94%"
    assert stockmod.holders1pct_view([]) is None


def test_changes_name_who_entered_left_or_moved():
    ch = stockmod.holders1pct_view(_db_rows())["changes"]
    assert ch["since"] == "2026-09-30"
    got = {c["investor"]: (c["kind"], c["delta"]) for c in ch["rows"]}
    assert got == {"NEW FUND": ("new", "+1.05 pts"), "GONE FUND": ("exit", "-1.01 pts"), "ANTHONI SALIM": ("up", "+0.09 pts")}
    assert "PT DWIMURIA INVESTAMA ANDALAN" not in got                                                     # unchanged
    assert stockmod.holders_changes([{"investor": "A", "pct": 2.0}], [{"investor": "A", "pct": 2.005}]) == []   # under 0.01 pts


def test_the_panel_words_describe_and_never_advise():
    v = stockmod.holders1pct_view(_db_rows())
    text = " ".join(str(x) for x in v.values()).lower()
    assert not any(w in text for w in FORBIDDEN)
