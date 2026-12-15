"""The official HSC list (Kepemilikan Saham Terkonsentrasi Tinggi / High Shareholding Concentration), IDX + KSEI, since 2 Apr 2026.

    GET https://www.idx.co.id/id/perusahaan-tercatat/kepemilikan-saham-terkonsentrasi-tinggi/     (HTML, Tier 0)

The exchange's own page carries the WHOLE history in its server-rendered Nuxt state (`tableData`): one row per announcement,
{Description, Prospectus (the PDF), ListingDate}. "Pengenaan ... (TICKER)" puts a stock on the list, "Pencabutan ... (TICKER)" takes it
off (LUCY 2 Jul, FILM + MGLV 12 Oct 2026; FILM back on 22 Oct). Checked 10 Nov 2026: 89 rows, 86 + 3, which rebuilds the 83 stocks
the exchange states. The per-stock announcements in GetAnnouncement (keyword "Terkonsentrasi") miss at least one (TCPI, 29 May), so
this page is the source.

Minified Nuxt state writes repeated values as variables (`Description:G`); their values are the literal arguments at the end of
`window.__NUXT__=(function(a,b,...){...}(arg1,arg2,...))`. `parse_page` resolves them by parsing that literal list. It never executes
the page's JavaScript. Pure and unit-tested; `IdxHscPageSource.fetch` is the only network call.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime

from .base import FetchStatus

URL = "https://www.idx.co.id/id/perusahaan-tercatat/kepemilikan-saham-terkonsentrasi-tinggi/"
ADD, REMOVE = "ADD", "REMOVE"

_HEAD = re.compile(r"window\.__NUXT__=\(function\(([^)]*)\)\{")
_TOK = re.compile(r'\s*("(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null|void 0|\{\}|\[\])\s*(,|\)\))', re.S)
_VAL = r'("(?:[^"\\]|\\.)*"|[A-Za-z_$][\w$]*)'
_ROW = re.compile(r"\{Description:" + _VAL + r",Prospectus:" + _VAL + r",ListingDate:" + _VAL + r"\}")
_TICKER_IN_TEXT = re.compile(r"\(([A-Z]{4})\)?\s*$")
_TICKER_IN_PDF = re.compile(r"hsc-(?:[a-z0-9]+-)*?([a-z]{4})(?:[-_.]|$)")


@dataclass(frozen=True)
class HscEvent:
    ticker: str
    action: str                 # ADD | REMOVE
    event_at: datetime          # the exchange's ListingDate (WIB, naive)
    description: str
    pdf_url: str


@dataclass(slots=True)
class HscFetchResult:
    status: FetchStatus
    source: str
    source_tier: int
    rows: list[HscEvent] = field(default_factory=list)
    detail: str = ""
    raw_bytes: bytes | None = None
    raw_ext: str = "html"


def _literal(tok: str):
    if tok.startswith('"'):
        return json.loads(tok)
    fixed = {"true": True, "false": False, "null": None, "void 0": None, "{}": {}, "[]": []}
    return fixed[tok] if tok in fixed else float(tok)


def _variables(script: str) -> dict:
    """Name -> value for the IIFE's parameters (empty when the state is not minified or cannot be read)."""
    head = _HEAD.match(script)
    if not head:
        return {}
    names = [n.strip() for n in head.group(1).split(",") if n.strip()]
    for m in re.finditer(r"\}\(", script):
        vals, i = [], m.end()
        while True:
            t = _TOK.match(script, i)
            if not t:
                break
            vals.append(_literal(t.group(1)))
            i = t.end()
            if t.group(2) == "))":
                break
        if len(vals) == len(names) and script[i:].strip(" ;") == "":
            return dict(zip(names, vals))
    return {}


def _ticker(description: str, pdf: str) -> str | None:
    m = _TICKER_IN_TEXT.search(description.strip())
    if m:
        return m.group(1)
    m = _TICKER_IN_PDF.search(pdf.rsplit("/", 1)[-1].lower())
    return m.group(1).upper() if m else None


def parse_page(html: str) -> list[HscEvent]:
    """Every add/remove row of the page, oldest first. Rows whose action or ticker cannot be read are left out (never guessed)."""
    start = html.find("window.__NUXT__")
    if start < 0:
        return []
    script = html[start:html.find("</script>", start)]
    names = _variables(script)

    def val(tok: str):
        return json.loads(tok) if tok.startswith('"') else names.get(tok)

    out: dict[tuple, HscEvent] = {}
    for d, p, when in _ROW.findall(script):
        desc, pdf, at = (val(d) or ""), (val(p) or ""), val(when)
        desc = " ".join(str(desc).split())
        low = desc.lower()
        action = REMOVE if low.startswith(("pencabutan", "berakhirnya")) else ADD if low.startswith("pengenaan") else None
        ticker = _ticker(desc, str(pdf))
        try:
            event_at = datetime.fromisoformat(str(at)[:19])
        except ValueError:
            continue
        if action and ticker:
            out[(ticker, action, event_at)] = HscEvent(ticker, action, event_at, desc, str(pdf))
    return sorted(out.values(), key=lambda e: (e.event_at, e.ticker, e.action))


def active_on(events, day) -> dict[str, HscEvent]:
    """Ticker -> the ADD that put it on the list, for stocks on the list at the end of `day` (an ADD with no later REMOVE)."""
    state: dict[str, HscEvent | None] = {}
    for e in sorted(events, key=lambda e: e.event_at):
        if e.event_at.date() > day:
            break
        state[e.ticker] = e if e.action == ADD else None
    return {t: e for t, e in state.items() if e is not None}


class IdxHscPageSource:
    """One page read. The page sits behind Cloudflare, which now and then answers a managed challenge ("Just a moment...", HTTP 403) instead of
    the page: on 13 Nov 2026 the daily run was blocked once, 11 minutes into the EOD run's other IDX calls on the same address, after three clean
    days. The challenge is temporary, so a blocked read is retried after a pause (RETRY_WAITS seconds, a fresh connection each time) before the
    run gives up; any other outcome is returned at once."""

    name = "idx_hsc_page"
    tier = 0
    RETRY_WAITS = (45.0, 120.0)

    def __init__(self, sleep=time.sleep):
        self._sleep = sleep

    def fetch(self) -> HscFetchResult:
        res = self._attempt()
        for wait in self.RETRY_WAITS:
            if res.status != "blocked":
                break
            self._sleep(wait)
            res = self._attempt()
        return res

    def _attempt(self) -> HscFetchResult:
        from . import idx      # same browser profile, page headers and VG_IDX_PROXY as every other IDX call

        def has_state(status: int, content_type: str, body: bytes) -> bool:
            return status == 200 and b"window.__NUXT__" in body

        accept = idx._PAGE_HEADERS["Accept"]
        status, raw, note = 0, b"", ""
        if idx.browser_preferred():     # Chrome already got through in this process: do not draw another 403 first
            body, why = idx.fallback_get(URL, URL, {"Accept": accept}, has_state)
            if body is not None:
                status, raw = 200, body
            elif why:
                note = f"; {why}"
        if not raw:
            try:
                from curl_cffi import requests

                from ..config import CONFIG

                r = requests.get(URL, impersonate=idx._IMPERSONATE, headers=idx._PAGE_HEADERS, timeout=CONFIG.http_timeout,
                                 proxies=idx._proxies())
                status, raw = r.status_code, r.content
            except Exception as exc:  # noqa: BLE001
                return HscFetchResult("error", self.name, self.tier, detail=f"{type(exc).__name__}: {exc}")
            if not has_state(status, "", raw) and (status in (403, 503) or b"cf-chl" in raw):
                body, why = idx.fallback_get(URL, URL, {"Accept": accept}, has_state)   # challenged: try the real browser once
                if body is not None:
                    status, raw = 200, body
                elif why:
                    note = f"; {why}"
        if status != 200 or b"window.__NUXT__" not in raw:
            blocked = status in (403, 503) or b"cf-chl" in raw
            return HscFetchResult("blocked" if blocked else "error", self.name, self.tier, raw_bytes=raw or None,
                                  detail=f"HTTP {status}, no page state{note}")
        rows = parse_page(raw.decode("utf-8", "replace"))
        return HscFetchResult("ok" if rows else "no_data", self.name, self.tier, rows=rows, raw_bytes=raw,
                              detail="" if rows else "page read, but no HSC rows found (layout changed?)")
