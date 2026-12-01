"""IDX company announcements that are corporate events (Tier 0): buy-backs, public expose, stock splits, general meetings (RUPS), private placements, rights issues, capital increases.

The same announcement feed as the ownership filings (sources/disclosure.py):

    GET {base}/primary/ListedCompany/GetAnnouncement?indexFrom=<page>&pageSize=200&dateFrom=YYYYMMDD&dateTo=YYYYMMDD&lang=id&keyword=<text>

`keyword` matches the title, so one request series per keyword. A range of dates is allowed (a month of RUPS is ~200 rows, a year ~2,500), and
`indexFrom` is a PAGE number. The same announcement can match two keywords ("Pembelian Kembali Saham" and "Buy Back"): rows are de-duplicated by
NoPengumuman. IDX sits behind Cloudflare: residential IP only, on the VPS through VG_IDX_PROXY like every IDX call (see idx._idx_get).

What is stored is the announcement (title, date, link to its PDF), not its content: no amounts, ratios or dates inside the PDFs are read.
The type comes from the title (`classify`), which is a plain-text rule that is written out below so it can be argued with.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import date, datetime

from ..config import CONFIG
from . import idx
from .base import FetchStatus

KEYWORDS = ("Pembelian Kembali Saham", "Buy Back", "Public Expose", "Pemecahan Saham", "Stock Split", "Penggabungan Saham",
            "Rapat Umum Pemegang Saham", "RUPS", "Penambahan Modal")
PAGE_SIZE = 200
MAX_PAGES = 30                 # safety cap per keyword and request window
PAGE_DELAY_S = 2.5             # between requests: IDX rate-limited the home IP after hours of fast requests (18 Nov 2026)

# Reader-facing names; the stored code is the key.
EVENT_WORDS = {
    "buyback_plan": "Buyback: plan", "buyback_progress": "Buyback: progress report", "buyback_done": "Buyback: completed",
    "buyback": "Buyback",
    "public_expose_plan": "Public expose: planned", "public_expose_material": "Public expose: materials",
    "public_expose_result": "Public expose: report", "public_expose": "Public expose",
    "stock_split_notice": "Stock split / reverse split",
    "rups_call": "RUPS: call", "rups_notice": "RUPS: notice", "rups_minutes": "RUPS: minutes", "rups_result": "RUPS: result", "rups": "RUPS",
    "private_placement": "Private placement", "rights_issue": "Rights issue (announcement)", "capital_increase": "Capital increase",
}


def classify(title: str | None) -> str | None:
    """The event type of an announcement title, or None when it is not one of the kinds above (or is only the proof of a newspaper
    advertisement, which repeats the announcement it follows). First rule that matches wins: buy-back, public expose, split, RUPS, capital."""
    t = " ".join((title or "").upper().split())
    if not t or "BUKTI IKLAN" in t:
        return None
    if "PEMBELIAN KEMBALI" in t or "BUY BACK" in t or "BUYBACK" in t:
        if "PENYELESAIAN" in t or "HASIL" in t:
            return "buyback_done"
        if "PELAKSANAAN" in t or "LAPORAN" in t:
            return "buyback_progress"
        if "RENCANA" in t or "PROGRAM" in t or "KETERBUKAAN" in t:
            return "buyback_plan"
        return "buyback"
    if "PUBLIC EXPOSE" in t:
        if "LAPORAN HASIL" in t:
            return "public_expose_result"
        if "MATERI" in t:
            return "public_expose_material"
        if "RENCANA" in t:
            return "public_expose_plan"
        return "public_expose"
    if "PEMECAHAN SAHAM" in t or "STOCK SPLIT" in t or "PENGGABUNGAN SAHAM" in t or "REVERSE STOCK" in t:
        return "stock_split_notice"
    if ("RAPAT UMUM" in t and "PEMEGANG SAHAM" in t) or "RUPS" in t:
        if "PEMANGGILAN" in t:
            return "rups_call"
        if "RINGKASAN RISALAH" in t:
            return "rups_minutes"
        if "HASIL" in t:
            return "rups_result"
        if "PEMBERITAHUAN" in t:
            return "rups_notice"
        return "rups"
    if "PENAMBAHAN MODAL" in t or "PMTHMETD" in t or "PMHMETD" in t or "PRIVATE PLACEMENT" in t or "RIGHTS ISSUE" in t:
        # without pre-emptive rights (PMTHMETD) is a private placement; with them (PMHMETD) a rights issue; the first rule that matches wins
        if "TANPA HMETD" in t or "PMTHMETD" in t or "PRIVATE PLACEMENT" in t or "PENEMPATAN TERBATAS" in t:
            return "private_placement"
        if "HMETD" in t or "RIGHTS ISSUE" in t:
            return "rights_issue"
        return "capital_increase"
    return None


@dataclass(slots=True)
class CorpEvent:
    ticker: str
    no_pengumuman: str
    announced_at: datetime            # TglPengumuman (naive WIB)
    event_type: str
    title: str
    subject: str | None = None
    jenis: str | None = None
    pdf_url: str | None = None        # first attachment
    raw: dict = field(default_factory=dict)

    @property
    def announced_date(self) -> date:
        return self.announced_at.date()


@dataclass(slots=True)
class EventsFetchResult:
    status: FetchStatus
    source: str
    source_tier: int
    raw_bytes: bytes | None = None
    raw_ext: str = "json"
    rows: list[CorpEvent] = field(default_factory=list)
    detail: str = ""


def _parse_dt(v):
    try:
        return datetime.fromisoformat(v) if v else None
    except ValueError:
        return None


def parse(replies: list[dict]) -> list[CorpEvent]:
    """Events out of the feed's `Replies`, de-duplicated by announcement number; rows without a ticker, number or date, and titles that
    are not events, are skipped."""
    out: dict[str, CorpEvent] = {}
    for reply in replies:
        p = reply.get("pengumuman") or {}
        ticker, no = (p.get("Kode_Emiten") or "").strip(), (p.get("NoPengumuman") or "").strip()
        title = " ".join((p.get("JudulPengumuman") or "").split())
        at, kind = _parse_dt(p.get("TglPengumuman")), classify(title)
        if not (ticker and no and at and kind) or no in out:
            continue
        atts = [a for a in (reply.get("attachments") or []) if a.get("FullSavePath")]
        out[no] = CorpEvent(ticker, no, at, kind, title, p.get("PerihalPengumuman"), p.get("JenisPengumuman"),
                            atts[0]["FullSavePath"] if atts else None, {"pengumuman": p, "attachments": reply.get("attachments") or []})
    return list(out.values())


class IdxEventsSource:
    name = "idx_announcements"
    tier = 0

    def __init__(self, base_url: str | None = None, *, max_retries: int = 3, keywords=KEYWORDS, delay: float = PAGE_DELAY_S) -> None:
        self.base_url = (base_url or CONFIG.idx_base_url).rstrip("/")
        self.max_retries = max_retries
        self.keywords = tuple(keywords)
        self.delay = delay

    def _page(self, keyword: str, start: date, end: date, page: int) -> dict:
        """One page of the announcement list. Test injection point (monkeypatch this)."""
        params = {"indexFrom": str(page), "pageSize": str(PAGE_SIZE), "dateFrom": start.strftime("%Y%m%d"),
                  "dateTo": end.strftime("%Y%m%d"), "lang": "id", "keyword": keyword}
        return json.loads(idx._idx_get(self.base_url, idx._ANNOUNCE_PATH, params, max_retries=self.max_retries))

    def fetch(self, start: date, end: date) -> EventsFetchResult:
        replies: list[dict] = []
        try:
            for kw in self.keywords:
                got, page = 0, 0
                while True:
                    payload = self._page(kw, start, end, page)
                    batch = payload.get("Replies") or []
                    replies.extend(batch)
                    got += len(batch)
                    page += 1
                    if not batch or got >= (payload.get("ResultCount") or 0) or page >= MAX_PAGES:
                        break
                    time.sleep(self.delay)
                time.sleep(self.delay)
        except Exception as exc:  # noqa: BLE001 - transport and parse errors vary; `blocked` is told apart by the caller from the text
            return EventsFetchResult("error", self.name, self.tier, detail=f"{type(exc).__name__}: {exc}")
        raw = json.dumps({"window": [start.isoformat(), end.isoformat()], "Replies": replies}, ensure_ascii=False).encode("utf-8")
        rows = parse(replies)
        return EventsFetchResult("ok" if rows else "no_data", self.name, self.tier, raw_bytes=raw, rows=rows,
                                 detail="" if rows else "no corporate-event announcements in the window")
