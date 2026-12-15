"""Shareholders above 1% of every listed stock, monthly (KSEI data, published by IDX since 3 Mar 2026; Tier 0).

    GET https://www.idx.co.id/id/perusahaan-tercatat/data-kepemilikan-saham          (HTML: the list of files)
    GET https://www.idx.co.id/Media/<id>/<...>-satu-persen.xlsx                       (one workbook per month)

The page carries its whole file list in the server-rendered Nuxt state, one row per file: {Description, Prospectus (the file
URL), ListingDate} - the same layout as the HSC page (sources/hsc.py), so its parser helpers are reused and the page's JavaScript
is never run. Rows titled "Pemegang Saham di Atas 1% per <day> <month> <year>" are the monthly 1% files (27 Feb .. 30 Oct 2026
on 22 Nov 2026); the daily "di Atas 5%" files and the "klasifikasi" files on the same page are left alone.

Workbook (checked on the 30 Oct 2026 file, 22 Nov 2026): one sheet; KSEI's disclaimer in rows 1-3; a header row with DATE (an Excel
serial), SHARE_CODE, ISSUER_NAME, INVESTOR_NAME, INVESTOR_CLASSIFICATION, CONTROLLER_OR_AFFILIATE (since Nov 2026: CONTROLLER /
AFFILIATE OF THE CONTROLLER / empty), LOCAL_FOREIGN (L / F / empty for special scrip accounts), NATIONALITY, DOMICILE,
HOLDINGS_SCRIPLESS, HOLDINGS_SCRIP, TOTAL_HOLDING_SHARES (shares), PERCENTAGE. Columns are found by header name, so an older file
without a column simply leaves it empty. Read with zipfile + ElementTree (no spreadsheet library). Pure parsers; the fetches are
the only network calls.
"""

from __future__ import annotations

import io
import json
import re
import time
import zipfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from xml.etree import ElementTree as ET

from .base import FetchStatus
from .hsc import _ROW, _variables

PAGE_URL = "https://www.idx.co.id/id/perusahaan-tercatat/data-kepemilikan-saham"
TITLE = re.compile(r"^Pemegang Saham di Atas 1%\s+per\s+(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\s*$", re.I)
MONTHS = {"januari": 1, "februari": 2, "maret": 3, "april": 4, "mei": 5, "juni": 6, "juli": 7, "agustus": 8, "agt": 8,
          "september": 9, "oktober": 10, "november": 11, "desember": 12, "des": 12}
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_EXCEL_EPOCH = date(1899, 12, 30)
COLUMNS = ("DATE", "SHARE_CODE", "ISSUER_NAME", "INVESTOR_NAME", "INVESTOR_CLASSIFICATION", "CONTROLLER_OR_AFFILIATE",
           "LOCAL_FOREIGN", "NATIONALITY", "DOMICILE", "HOLDINGS_SCRIPLESS", "HOLDINGS_SCRIP", "TOTAL_HOLDING_SHARES", "PERCENTAGE")


@dataclass(frozen=True)
class MonthFile:
    month_end: date            # the data date in the title ("per 30 Oktober 2026")
    url: str
    description: str


@dataclass(frozen=True)
class Holder:
    month_end: date
    ticker: str
    row_seq: int               # position within the stock in the file (1-based), the key: names are not guaranteed unique
    issuer: str | None
    investor: str
    classification: str | None
    controller: str | None     # 'CONTROLLER' | 'AFFILIATE OF THE CONTROLLER' | None
    origin: str | None         # 'L' | 'F' | None
    nationality: str | None
    domicile: str | None
    scripless: int | None
    scrip: int | None
    total: int | None
    pct: float | None


@dataclass(slots=True)
class ListingResult:
    status: FetchStatus
    source: str
    source_tier: int
    files: list[MonthFile] = field(default_factory=list)
    detail: str = ""
    raw_bytes: bytes | None = None
    raw_ext: str = "html"


@dataclass(slots=True)
class WorkbookResult:
    status: FetchStatus
    source: str
    source_tier: int
    raw_bytes: bytes | None = None
    raw_ext: str = "xlsx"
    detail: str = ""


def parse_listing(html: str) -> list[MonthFile]:
    """The monthly 1% files on the page, oldest first, one per data date (a re-published month keeps the row listed last). Pure."""
    start = html.find("window.__NUXT__")
    if start < 0:
        return []
    script = html[start:html.find("</script>", start)]
    names = _variables(script)

    def val(tok: str):
        return json.loads(tok) if tok.startswith('"') else names.get(tok)

    out: dict[date, MonthFile] = {}
    for d, p, _when in _ROW.findall(script):
        desc = " ".join(str(val(d) or "").split())
        m = TITLE.match(desc)
        url = str(val(p) or "")
        if not m or not url.lower().endswith(".xlsx"):
            continue
        month = MONTHS.get(m.group(2).lower())
        if not month:
            continue
        try:
            day = date(int(m.group(3)), month, int(m.group(1)))
        except ValueError:
            continue
        out.setdefault(day, MonthFile(day, url, desc))
    return [out[k] for k in sorted(out)]


def _cell_text(c, shared: list[str]) -> str | None:
    t = c.get("t")
    v = c.find(f"{_NS}v")
    if t == "s" and v is not None:
        return shared[int(v.text)]
    if t == "inlineStr":
        return "".join(x.text or "" for x in c.iter(f"{_NS}t"))
    return v.text if v is not None else None


def _col(ref: str) -> str:
    return re.match(r"[A-Z]+", ref).group(0)


def _int(s):
    if s in (None, ""):
        return None
    return int(round(float(s)))


def _blank(s):
    s = (s or "").strip()
    return s or None


def parse_workbook(content: bytes) -> list[Holder]:
    """Every holder row of one monthly workbook. The header row is the first row with a SHARE_CODE cell; rows without a stock code
    or an investor name are skipped. Raises ValueError when the file has no such header (not the expected report). Pure."""
    z = zipfile.ZipFile(io.BytesIO(content))
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(f"{_NS}t"))
                  for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(f"{_NS}si")]
    sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    header: dict[str, str] | None = None
    out: list[Holder] = []
    seq: dict[str, int] = {}
    for row in sheet.iter(f"{_NS}row"):
        cells = {_col(c.get("r")): _cell_text(c, shared) for c in row.iter(f"{_NS}c")}
        if header is None:
            if any((v or "").strip().upper() == "SHARE_CODE" for v in cells.values()):
                header = {(v or "").strip().upper(): k for k, v in cells.items() if v}
            continue
        g = {name: cells.get(header[name]) if name in header else None for name in COLUMNS}
        ticker, investor = _blank(g["SHARE_CODE"]), _blank(g["INVESTOR_NAME"])
        if not ticker or not investor:
            continue
        serial = g["DATE"]
        try:
            day = _EXCEL_EPOCH + timedelta(days=int(float(serial)))
        except (TypeError, ValueError):
            continue
        seq[ticker] = seq.get(ticker, 0) + 1
        pct = g["PERCENTAGE"]
        out.append(Holder(
            month_end=day, ticker=ticker.upper(), row_seq=seq[ticker], issuer=_blank(g["ISSUER_NAME"]), investor=" ".join(investor.split()),
            classification=_blank(g["INVESTOR_CLASSIFICATION"]), controller=_blank(g["CONTROLLER_OR_AFFILIATE"]),
            origin=_blank(g["LOCAL_FOREIGN"]), nationality=_blank(g["NATIONALITY"]), domicile=_blank(g["DOMICILE"]),
            scripless=_int(g["HOLDINGS_SCRIPLESS"]), scrip=_int(g["HOLDINGS_SCRIP"]), total=_int(g["TOTAL_HOLDING_SHARES"]),
            pct=round(float(pct), 4) if pct not in (None, "") else None))
    if header is None:
        raise ValueError("no SHARE_CODE header row: not the 1% shareholder report")
    return out


class IdxHolders1pctSource:
    """The page and its workbooks through ONE browser-like session (same profile, headers and VG_IDX_PROXY as every IDX call), so the
    file request carries the cookies the page set. A Cloudflare challenge on the page is retried after a pause, as for the HSC page."""

    name = "idx_holders1pct"
    tier = 0
    RETRY_WAITS = (45.0, 120.0)

    def __init__(self, sleep=time.sleep):
        self._sleep = sleep
        self._session = None

    def _get(self, url: str, accept: str, ok) -> tuple[int, bytes, str]:
        """(status, body, note). `ok(status, body)` says the answer is the real page/file; if it is not (a Cloudflare challenge) and
        VG_IDX_BROWSER=1, the same URL is fetched through headless Chrome. `note` carries why Chrome failed, for the error detail."""
        from curl_cffi import requests

        from ..config import CONFIG
        from . import idx

        browser_headers = {"Accept": accept}
        note = ""
        if idx.browser_preferred():     # Chrome already got through in this process: do not draw another 403 first
            body, why = idx.fallback_get(PAGE_URL, url, browser_headers, lambda s, c, b: ok(s, b))
            if body is not None:
                return 200, body, ""
            note = f"; {why}" if why else ""
        if self._session is None:
            self._session = requests.Session(impersonate=idx._IMPERSONATE, timeout=CONFIG.http_timeout, proxies=idx._proxies())
        headers = dict(idx._PAGE_HEADERS)
        headers.update({"Accept": accept, "Referer": PAGE_URL})
        r = self._session.get(url, headers=headers)
        if not ok(r.status_code, r.content) and (r.status_code in (403, 503) or b"cf-chl" in r.content):
            body, why = idx.fallback_get(PAGE_URL, url, browser_headers, lambda s, c, b: ok(s, b))
            if body is not None:
                return 200, body, ""
            note = f"; {why}" if why else note
        return r.status_code, r.content, note

    def fetch(self) -> ListingResult:
        res = self._attempt()
        for wait in self.RETRY_WAITS:
            if res.status != "blocked":
                break
            self._sleep(wait)
            self._session = None
            res = self._attempt()
        return res

    def _attempt(self) -> ListingResult:
        try:
            status, raw, note = self._get(PAGE_URL, "text/html,application/xhtml+xml,*/*;q=0.8",
                                          lambda s, b: s == 200 and b"window.__NUXT__" in b)
        except Exception as exc:  # noqa: BLE001
            return ListingResult("error", self.name, self.tier, detail=f"{type(exc).__name__}: {exc}")
        if status != 200 or b"window.__NUXT__" not in raw:
            blocked = status in (403, 503) or b"cf-chl" in raw
            return ListingResult("blocked" if blocked else "error", self.name, self.tier, raw_bytes=raw or None,
                                 detail=f"HTTP {status}, no page state{note}")
        files = parse_listing(raw.decode("utf-8", "replace"))
        return ListingResult("ok" if files else "no_data", self.name, self.tier, files=files, raw_bytes=raw,
                             detail="" if files else "page read, but no 1% files listed (layout changed?)")

    def fetch_workbook(self, url: str) -> WorkbookResult:
        try:
            status, body, note = self._get(url, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,*/*",
                                           lambda s, b: s == 200 and b[:2] == b"PK")
        except Exception as exc:  # noqa: BLE001
            return WorkbookResult("error", self.name, self.tier, detail=f"{type(exc).__name__}: {exc}")
        if status == 200 and body[:2] == b"PK":
            return WorkbookResult("ok", self.name, self.tier, raw_bytes=body)
        blocked = status in (403, 503) or b"cf-chl" in body
        return WorkbookResult("blocked" if blocked else "error", self.name, self.tier, raw_bytes=body or None,
                              detail=f"HTTP {status}, {len(body)} bytes, not a workbook{note}")
