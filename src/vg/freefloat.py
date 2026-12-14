"""Real free float from the issuers' monthly registry reports (LBRE), for FLOAT2-ASING-PADAT (audit 2026-11-07, B3).

Why: `price_bars.tradable_shares` from the IDX stock summary equals `listed_shares` for ~96% of stocks (BBCA, BBRI, TLKM,
ASII all 100%), so it is not a free-float figure, and FLOAT-ASING-PADAT ("foreigners took a slice of a thin float") was in
fact measured against all listed shares.

Source: every listed company files a "Laporan Bulanan Registrasi Pemegang Efek" (LBRE) in the first days of each month, as an
IDX announcement (GetAnnouncement, keyword 'Registrasi Pemegang Efek'; ~850 issuers, mostly 5-12 days after month end). The
PDF follows one IDX template with a table "Informasi Saham Free Float": the free-float share count computed under listing rule
I-A (controller, its affiliates, treasury, lock-up etc. excluded), the listed share count at month end, and the free-float %,
each for the previous and the current month; plus the number of SID holders. BBCA, Sep-2026: 51,820,646,928 free-float shares
of 122,042,299,500 = 42.46%.

The report for month M is published in M+1, so a session may use it only once it was announced (`announced_at`, the IDX
announcement time) - the FLOAT2 rule enforces that, and also refuses to measure across a corporate action after the month end
(the share count changed since). `parse_lbre` is pure and unit-tested; `collect` touches IDX and the database.
"""

from __future__ import annotations

import io
import json
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

KEYWORD = "Registrasi Pemegang Efek"
PCT_TOLERANCE = 0.15         # the stated % may differ from shares/listed by rounding only (percentage points)
REQUEST_DELAY = 0.3          # seconds between PDF downloads (polite; IDX is the same host the EOD uses daily)


MAX_FETCH_STREAK = 8          # this many PDF downloads in a row that fail = IDX is refusing (or the session went bad): stop asking, report `blocked`
SESSION_REFRESH_EVERY = 250   # a fresh browser-like session (new cookies) every this many downloads


WIB = ZoneInfo("Asia/Jakarta")


def _wib_naive(at: datetime) -> datetime:
    """IDX's announcement time as a NAIVE Jakarta wall-clock time, the form `free_float_monthly.announced_at` / `first_announced_at`
    (TIMESTAMP, no zone) hold and `engine._free_float` compares with `(session + 1) 08:00`. IDX sends it naive today
    ("2026-09-03T17:22:04"); should it ever carry an offset, psycopg would store it converted to the connection's TimeZone and a UTC
    session would move it 7 h earlier, so an aware value is converted to Jakarta time first (audit stage 1 #8, 20 Nov 2026)."""
    return at.astimezone(WIB).replace(tzinfo=None) if at.tzinfo is not None else at


def rate_limited(exc: BaseException) -> bool:
    """True when IDX/Cloudflare answered HTTP 429 (too many requests). 18 Nov 2026: a 4.5 h backfill at ~0.6 PDF/s drew 429 on the home IP,
    which the EOD shares; `collect` used to count it as an ordinary error and went on asking. Now it stops (stats["blocked"])."""
    return "HTTP 429" in str(exc)
RAW_SOURCE = "idx_lbre"      # raw archive: the day's announcement list (<day>/...json) and every PDF (idx_lbre_pdf/<ticker>-<no>/...)
RAW_PDF_SOURCE = "idx_lbre_pdf"

_NUM = r"(-|\d{1,3}(?:\.\d{3})*|\d+)"
_PCT = r"(-|\d{1,3}(?:,\d+)?)"
_RE_FF = re.compile(r"Jumlah\s+saham\s+Free\s+Float\s+" + _NUM + r"\s+" + _NUM, re.IGNORECASE)
_RE_LISTED = re.compile(r"Jumlah\s+saham\s+tercatat\s+di\s+Bursa\s+per\s+akhir\s+bulan\s+" + _NUM + r"\s+" + _NUM, re.IGNORECASE)
# The row was "% Saham Free Float 42,46 42,46"; reports for November 2026 write "Persentase Saham Free Float 19,68% 19,68%" (10 Dec 2026: 744 of 745
# announcements were left out as having no table). Both spellings are read.
_RE_PCT = re.compile(r"(?:%|Persentase)\s*Saham\s+Free\s+Float\s+" + _PCT + r"\s*%?\s+" + _PCT, re.IGNORECASE)
_RE_SID = re.compile(r"Pemilik\s+SID\s+Bulan\s+Sebelumnya\s+Bulan\s+Sekarang\s+Perubahan\s+" + _NUM + r"\s+" + _NUM, re.IGNORECASE)
# Older reports (checked 2023-09, 2024-03, 2025-03) carry the same two-month block under the plain heading "Jumlah Pemegang Saham".
# It is not known to count the same thing as "Pemilik SID", so the basis is stored with the numbers (see `holders_basis`).
_RE_HOLDERS_OLD = re.compile(r"Jumlah\s+Pemegang\s+Saham\s+Bulan\s+Sebelumnya\s+Bulan\s+Sekarang\s+Perubahan\s+" + _NUM + r"\s+" + _NUM, re.IGNORECASE)
# No listed company has anywhere near this many holders (the biggest registries are a few million). A number above it is a data-entry slip in the issuer's own
# report, not a holder count: 18 Nov 2026, BALI's Feb 2026 report puts its SHARE count, 3,492,522,500, under "Pemilik SID". Such a figure is left out (None) instead of being
# stored: it overflows the INT columns, and it would only poison the change `holders / holders_prev - 1` that the shareholders test is built on.
MAX_HOLDERS = 50_000_000
# The other end: a listed company always has holders, so a CURRENT-month count of 0 is not a count. 26 Nov 2026: 22 of 7,906 reports in the "Pemilik SID" template
# (March-November 2026, 1-5 a month, BTEL three times) print 0 under "Bulan Sekarang" with the change equal to the previous month's count
# (ADCP Oct-2026: "17.427 0 17.427"); the next month's report gives a normal figure for 10 of them, so the 0 is an unfilled cell, not a company without
# holders. Such a block is left out whole (like the implausibly large ones). A PREVIOUS-month 0 is kept: a new listing has no holders the month before.
BASIS_SID = "pemilik_sid"
BASIS_HOLDERS = "jumlah_pemegang_saham"


@dataclass(frozen=True)
class LbreFigures:
    free_float_shares: float
    listed_shares: float
    free_float_pct: float          # as stated in the report (percent, e.g. 42.46)
    prev_free_float_shares: float | None
    prev_listed_shares: float | None
    holders_sid: int | None
    consistent: bool               # stated % agrees with shares / listed within PCT_TOLERANCE
    # Holder count of the current and the previous month FROM THE SAME REPORT (one definition, so their ratio is a clean change), and
    # which row it came from. `holders_sid` above stays the SID count of the current month (new template only).
    holders: int | None = None
    holders_prev: int | None = None
    holders_basis: str | None = None       # BASIS_SID | BASIS_HOLDERS | None when the report has neither row


def _num(s: str) -> float | None:
    return None if s == "-" else float(s.replace(".", ""))


def _pct(s: str) -> float | None:
    return None if s == "-" else float(s.replace(",", "."))


def parse_lbre(text: str) -> LbreFigures | None:
    """The current-month free-float figures from an LBRE's text, or None when the table is not there."""
    t = re.sub(r"\s+", " ", text)
    ff, listed, pct = _RE_FF.search(t), _RE_LISTED.search(t), _RE_PCT.search(t)
    if not (ff and listed and pct):
        return None
    ffs, lst, pc = _num(ff.group(2)), _num(listed.group(2)), _pct(pct.group(2))
    if not ffs or not lst or pc is None or lst <= 0:
        return None
    sid = _RE_SID.search(t)
    consistent = abs(ffs / lst * 100 - pc) <= PCT_TOLERANCE and ffs <= lst
    hold, basis = (sid, BASIS_SID) if sid else (_RE_HOLDERS_OLD.search(t), BASIS_HOLDERS)
    if hold is None:
        basis = None
    cur_h = _num(hold.group(2)) if hold else None
    prev_h = _num(hold.group(1)) if hold else None
    sid_n = _num(sid.group(2)) if sid else None
    if any(v is not None and v > MAX_HOLDERS for v in (cur_h, prev_h, sid_n)) or any(v is not None and v <= 0 for v in (cur_h, sid_n)):
        cur_h = prev_h = sid_n = None                                    # an implausible count: the whole holder block is unusable (one definition or none)
    return LbreFigures(ffs, lst, pc, _num(ff.group(1)), _num(listed.group(1)),
                       int(sid_n) if sid_n is not None else None, consistent,
                       int(cur_h) if cur_h is not None else None, int(prev_h) if prev_h is not None else None,
                       basis if cur_h is not None else None)


def same_report(a: LbreFigures, b: LbreFigures) -> bool:
    """Two attachments that describe one report: the same listed shares and the same free-float shares and percentage."""
    return a.listed_shares == b.listed_shares and a.free_float_shares == b.free_float_shares and abs(a.free_float_pct - b.free_float_pct) < 0.005


def pick_figures(candidates: list):
    """The figures to keep for ONE announcement. `candidates` = [(figures, url, month)] in attachment order. Rule (26 Nov 2026, BWPT Sep-2026: the
    announcement had two PDFs, `36.195 0 36.195` came first and was stored, the other said `36.195 36.585 390`, and next month's report confirmed 36,585):
    the first attachment whose holder block is usable AND that describes the same report as the first one; when none does, the first. A PDF that prints
    0 under "Bulan Sekarang" has no usable holder block (`parse_lbre`), so a valid twin wins over it. None without candidates."""
    if not candidates:
        return None
    first = candidates[0]
    for c in candidates:
        if c[0].holders is not None and same_report(c[0], first[0]):
            return c
    return first


def report_month(announced: datetime) -> date:
    """Fallback for the month an LBRE describes: the month BEFORE it was announced (it is due in the first days of the next
    month). Returned as that month's last calendar day. `stated_month` (from the PDF) wins when present: a correction filed
    weeks later still describes the original month."""
    first = announced.date().replace(day=1)
    return first - timedelta(days=1)


_MONTHS = {m: i for i, m in enumerate(("januari", "februari", "maret", "april", "mei", "juni", "juli", "agustus", "september",
                                        "oktober", "november", "desember"), start=1)}
# The bilingual template's English line ("... registration which ends in 31 October 2026"): the English names that differ.
_MONTHS |= {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september",
                                         "october", "november", "december"), start=1)}
# "Oktober 2026", and the template used since about May 2026: "akhir bulan Agustus\n- 2026" / "akhir bulan\nSeptember - 2026" (a dash, often a line
# break; the English line keeps the Indonesian name: "which ends in Agustus - 2026"). Free-float impact check, 13 Dec 2026: of the reports for
# Aug-Nov 2026 the period sentence was read in 14, because this form was not recognised.
_MONTH_RX = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")(?:\s+|\s*-\s*)(20\d\d)"
_RE_MONTH = re.compile(r"\b" + _MONTH_RX + r"\b", re.IGNORECASE)
_RE_FILE_MONTH = re.compile(r"(?<![A-Za-z])" + _MONTH_RX + r"(?!\d)", re.IGNORECASE)     # in a file name: "PNSE_OJK_OKTOBER 2026.pdf"
# The period sentence (sample of 800 archived reports, 13 Dec 2026: "yang berakhir pada 31 Oktober 2026" in 632, "which ends in" in 146;
# the holder list attachments say "PER TANGGAL 31 Agustus 2023", the free-float table "Posisi per 30 September 2026").
_RE_PERIOD = re.compile(r"(?:berakhir\s+pada|which\s+ends?\s+in|ended\s+on|posisi\s+per|per\s+tanggal)\s*:?\s+(?:tanggal\s+|akhir\s+bulan\s+)?(?:\d{1,2}\s+)?"
                        + _MONTH_RX + r"\b", re.IGNORECASE)
# The date of ANOTHER letter, on the line that names it: "Mengoreksi surat kami nomor : 031/... tanggal 08 Oktober 2026",
# "Correction to our previous announcement number : ... dated 24 April 2026". Never a report month.
_RE_LETTER = re.compile(r"(?:surat|announcement|letter)[^\n]{0,120}?(?:tanggal|tgl\.?|dated)\s+(\d{1,2})\s+" + _MONTH_RX + r"\b", re.IGNORECASE)


def _month_end(y: int, m: int) -> date:
    return date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def report_period(text: str, announced: datetime | date | None = None) -> tuple[date | None, str]:
    """(report month as its last day, how it was found) from the LBRE text, in this order:
      'period'      the period sentence ("berakhir pada 31 Oktober 2026" / "berakhir pada akhir bulan Agustus - 2026" / "which ends in ..." /
                    "per tanggal ...");
    The period sentence is sometimes a template the issuer did not update. Two cases give the EXPECTED month (the one before the
    announcement day) instead:
    'name-over-period'   an attachment FILE name (a line with ".pdf") gives the expected month (CLEO, 10 Apr 2025: "31 Maret 2024" next to
                  "CLEO PER MARET 2025..pdf"; HBAT, 7 May 2026: "akhir bulan Maret - 2026" next to "HBAT Per 30 April 2026.pdf", corrected
                  to April four days later; MEDS, 7 Sep 2026: "September - 2025" next to "MEDS Agustus 2026.pdf");
    'period-year-fixed'  the sentence names the expected month with an EARLIER year (ESTA, PRIM, HOPE, BRRC, Oct 2026: "akhir bulan
                  September - 2025");
                  a sentence naming a month MORE than 12 months before the expected one is a stale template and is not used: the next rule
                  is tried and the tag gets '+stale' (INDX, 10 Nov 2026: "akhir bulan September - 2025" in the October 2026 report);
                  any other month in the sentence is believed, as a late report (PNSE, 1 Dec 2026: "akhir bulan Oktober 2026" with a
                  "November 2026" elsewhere in the text, not in a file name; TRAM, 11 Nov 2026: "Maret - 2026");
      'correction'  otherwise, in a correction, the month before the corrected letter's date (ASPI, 10 Nov 2026: a correction of the
                    letter of 9 Nov 2026 whose only other month was the name of an unrelated attachment, "... JUNI 2026.pdf");
      'name'        otherwise the most frequent other 'Bulan YYYY' (attachment names, "Bulan dan Tahun : ..."), letter dates left out;
      'none'        nothing usable: (None, ...) and the caller falls back to `report_month`.
    With `announced`, a month that ends AFTER the announcement day cannot be the report: it is skipped and the next rule is tried. When
    the skipped month came from the period sentence (KAEF, 5 Feb 2026: "berakhir pada 31 Agustus 2027") the tag gets '+rejected' so the
    collector counts it; letter dates ("Jakarta, 01 Februari 2024") are skipped as a matter of course and not counted (review 13 Dec 2026:
    90 stored months ended after their own announcement, 1,006 rows looked public too early)."""
    from collections import Counter

    day = announced.date() if isinstance(announced, datetime) else announced
    rejected = stale = False

    def ok(end: date) -> bool:
        return day is None or end <= day

    def pick(pairs, *, count: bool = False) -> date | None:
        """The most frequent month that is possible; a tie goes to the month nearest the expected one (KKGI 2024: a regulation dated
        2012 was named as often as the report month)."""
        nonlocal rejected
        near = (lambda ym: 0) if expected is None else (lambda ym: abs((ym[0] - expected.year) * 12 + ym[1] - expected.month))
        for (y, m), _n in sorted(Counter(pairs).items(), key=lambda kv: (-kv[1], near(kv[0]))):
            end = _month_end(y, m)
            if ok(end):
                return end
            rejected = rejected or count
        return None

    letters = list(_RE_LETTER.finditer(text))
    spans = [(x.start(1), x.end()) for x in letters]          # only the date itself; the words before it may hold a period sentence
    period_spans = [x.span() for x in _RE_PERIOD.finditer(text)]
    others = [(int(x.group(2)), _MONTHS[x.group(1).lower()]) for x in _RE_MONTH.finditer(text)
              if not any(a <= x.start() < b for a, b in spans) and not any(a <= x.start() < b for a, b in period_spans)]
    expected = None if day is None else day.replace(day=1) - timedelta(days=1)
    files = {(int(x.group(2)), _MONTHS[x.group(1).lower()]) for ln in text.splitlines() if ".pdf" in ln.lower()
             for x in _RE_FILE_MONTH.finditer(ln)}
    tag = "none"
    end = pick(((int(y), _MONTHS[m.lower()]) for m, y in _RE_PERIOD.findall(text)), count=True)
    if end is not None:
        tag = "period"
        if expected is not None and end != expected and (expected.year, expected.month) in files:
            end, tag = expected, "name-over-period"
        elif expected is not None and end.month == expected.month and end.year < expected.year:
            end, tag = expected, "period-year-fixed"
        elif expected is not None and (expected.year - end.year) * 12 + expected.month - end.month > 12:
            end, tag, stale = None, "none", True
    if end is None:
        if letters:
            d, mname, y = letters[0].group(1), letters[0].group(2), letters[0].group(3)
            try:
                first = date(int(y), _MONTHS[mname.lower()], int(d)).replace(day=1)
            except ValueError:                      # "tanggal 31 Februari": no date, so no month from it
                first = None
            if first is not None and ok(first - timedelta(days=1)):
                end, tag = first - timedelta(days=1), "correction"
        if end is None:
            end = pick(others)
            if end is not None:
                tag = "name"
    return end, tag + ("+rejected" if rejected else "") + ("+stale" if stale else "")


def stated_month(text: str, announced: datetime | date | None = None) -> date | None:
    """The report month named in the LBRE text, as its last calendar day; None if absent (see `report_period`)."""
    return report_period(text, announced)[0]


# ---- IDX + database ------------------------------------------------------------------------------------------------

def _archive(cur, source: str, day: date, blob: bytes, *, ext: str, stem: str) -> None:
    """Keep the raw bytes (immutable, deduped) - user directive 10 Nov 2026. Never lets a disk error stop the collector."""
    from . import artifacts

    try:
        art = artifacts.store(source, day, blob, ext=ext, stem=stem)
        with cur.connection.transaction():           # savepoint: a failed insert must not poison the day's transaction
            artifacts.record(cur, source, day, *art)
    except Exception:  # noqa: BLE001, S110 - the parsed figures still get stored; the gap shows in raw_artifacts
        pass


def _announcements(src, day: date, cur=None) -> list[dict]:
    """LBRE announcements of one day: ticker, number, time, attachment URLs, correction flag. With `cur`, the raw list is archived."""
    raw = src._download(day)
    if cur is not None and raw:
        _archive(cur, RAW_SOURCE, day, raw, ext="json", stem=day.isoformat())
    return parse_list(raw)


def parse_list(raw: bytes | str) -> list[dict]:
    """The LBRE announcements in one IDX announcement list (the JSON `_announcements` downloads and archives). Pure."""
    out = []
    for r in json.loads(raw).get("Replies") or []:
        p = r.get("pengumuman") or {}
        title = (p.get("JudulPengumuman") or "").strip()
        ticker, no = (p.get("Kode_Emiten") or "").strip().upper(), (p.get("NoPengumuman") or "").strip()
        if KEYWORD.lower() not in title.lower() or not ticker or not no:
            continue
        try:
            at = _wib_naive(datetime.fromisoformat((p.get("TglPengumuman") or "").strip()))
        except ValueError:
            continue
        urls = [a.get("FullSavePath") for a in (r.get("attachments") or []) if a.get("FullSavePath")]
        out.append({"ticker": ticker, "no": no, "at": at, "urls": urls, "correction": "KOREKSI" in title.upper()})
    return out


def _pdf_text(blob: bytes) -> str:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(blob)) as doc:
        return "\n".join((pg.extract_text() or "") for pg in doc.pages)


def _store_figures(conn, cur, a: dict, best, stats: dict, *, strictly_later: bool = False) -> bool:
    """Store one announcement's chosen figures (`pick_figures` result, or None) in free_float_monthly; the rules of `collect`, shared with
    `reparse_archive`. A correction replaces the month's figures only when it was announced later, and the month keeps its FIRST announcement
    time. Counts into `stats`. True when the row was stored, as `collect` always counted it (a["written"] says whether the database row
    changed: False when a later announcement for that month was already stored). `strictly_later` (reparse_archive): an announcement made at the
    SAME time as the stored one does not replace it either; `collect` keeps its rule (the later-processed of two same-time reports wins)."""
    fig, url, found = best if best else (None, None, (None, "none"))
    if fig is None:
        stats["no_table"] += 1
        return False
    month, how = found
    stats["month_rejected"] += how.endswith("+rejected")
    stats["month_from_correction"] += how.startswith("correction")
    stats["month_over_period"] += how.startswith("name-over-period")
    stats["month_year_fixed"] += how.startswith("period-year-fixed")
    stats["month_stale"] += how.endswith("+stale")
    if month is None:
        stats["month_guessed"] += 1          # no month in the text: the month before the announcement (report_month)
        month = report_month(a["at"])
    a["month"] = month
    try:
        with conn.transaction():                       # a savepoint: one bad row must not take the day's other rows down with it
            cur.execute(
                """
                INSERT INTO free_float_monthly (ticker, month_end, free_float_shares, listed_shares, free_float_pct,
                    prev_free_float_shares, prev_listed_shares, holders_sid, consistent, is_correction, no_pengumuman,
                    announced_at, first_announced_at, pdf_url, holders, holders_prev, holders_basis)
                VALUES (%(t)s, %(m)s, %(ff)s, %(ls)s, %(pc)s, %(pff)s, %(pls)s, %(sid)s, %(ok)s, %(corr)s, %(no)s, %(at)s, %(at)s, %(url)s, %(h)s, %(hp)s, %(hb)s)
                ON CONFLICT (ticker, month_end) DO UPDATE SET
                    free_float_shares = EXCLUDED.free_float_shares, listed_shares = EXCLUDED.listed_shares,
                    free_float_pct = EXCLUDED.free_float_pct, prev_free_float_shares = EXCLUDED.prev_free_float_shares,
                    prev_listed_shares = EXCLUDED.prev_listed_shares, holders_sid = EXCLUDED.holders_sid,
                    holders = EXCLUDED.holders, holders_prev = EXCLUDED.holders_prev, holders_basis = EXCLUDED.holders_basis,
                    consistent = EXCLUDED.consistent, is_correction = EXCLUDED.is_correction,
                    no_pengumuman = EXCLUDED.no_pengumuman, announced_at = EXCLUDED.announced_at, pdf_url = EXCLUDED.pdf_url,
                    fetched_at = now(),
                    first_announced_at = LEAST(free_float_monthly.first_announced_at, EXCLUDED.first_announced_at)
                WHERE free_float_monthly.announced_at """ + ("<" if strictly_later else "<=") + """ EXCLUDED.announced_at
                """,
                {"t": a["ticker"], "m": month, "ff": fig.free_float_shares, "ls": fig.listed_shares,
                 "pc": fig.free_float_pct, "pff": fig.prev_free_float_shares, "pls": fig.prev_listed_shares,
                 "sid": fig.holders_sid, "ok": fig.consistent, "corr": a["correction"], "no": a["no"],
                 "at": a["at"], "url": url, "h": fig.holders, "hp": fig.holders_prev, "hb": fig.holders_basis},
            )
            a["written"] = getattr(cur, "rowcount", 1) != 0     # test cursors have no rowcount
            # The month was public from its FIRST announcement, whichever version holds the figures.
            cur.execute(
                "UPDATE free_float_monthly SET first_announced_at = LEAST(first_announced_at, %(at)s) "
                "WHERE ticker = %(t)s AND month_end = %(m)s",
                {"at": a["at"], "t": a["ticker"], "m": month},
            )
    except Exception as exc:  # noqa: BLE001 - one announcement that the database refuses is counted and skipped (18 Nov 2026: an out-of-range count crashed a whole chunk)
        _count_error(stats, f"store {a['ticker']}", exc)
        return False
    stats["inconsistent"] += not fig.consistent
    stats["stored"] += 1
    return True


def collect(start: date, end: date, *, refetch: bool = False, delay: float | None = None) -> dict:
    """Read every LBRE announced between `start` and `end` (inclusive) and store the free-float figures. An announcement
    already stored (same ticker + number) is skipped unless `refetch`. A correction (KOREKSI) replaces the month's figures
    but keeps the first announcement time, so a session never sees a figure before the month was first published.
    `delay` = seconds between PDF downloads (default REQUEST_DELAY). On an HTTP 429 from IDX it stops at once, keeps what is stored,
    and reports stats["blocked"] = 1: asking harder would only make the block longer (and the EOD shares the IP)."""
    from .db import connect
    from .engine import _log
    from .sources import idx
    from .sources.disclosure import IdxDisclosureSource

    src = IdxDisclosureSource(keyword=KEYWORD)
    stats = {"days": 0, "announcements": 0, "stored": 0, "skipped": 0, "no_table": 0, "inconsistent": 0, "errors": 0, "blocked": 0, "why": "",
             "first_error": "", "month_rejected": 0, "month_from_correction": 0, "month_guessed": 0,
             "month_over_period": 0, "month_year_fixed": 0, "month_stale": 0}
    streak = downloads = 0
    pause = REQUEST_DELAY if delay is None else delay
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT ticker, no_pengumuman FROM free_float_monthly")
        have = {(t, n) for t, n in cur.fetchall()}
        day = start
        while day <= end and not stats["blocked"]:
            if day.weekday() < 5:
                stats["days"] += 1
                try:
                    items = _announcements(src, day, cur)
                except Exception as exc:  # noqa: BLE001 - one bad day must not stop a backfill; counted and logged
                    _count_error(stats, f"list {day}", exc)
                    stats["blocked"] += rate_limited(exc)
                    items = []
                for a in items:
                    stats["announcements"] += 1
                    if (a["ticker"], a["no"]) in have and not refetch:
                        stats["skipped"] += 1
                        continue
                    cands: list = []        # every attachment that parsed, until one has a usable holder block (see pick_figures)
                    for u in a["urls"]:
                        try:
                            blob = src.fetch_pdf(u)
                        except Exception as exc:  # noqa: BLE001 - IDX refused or the download failed: counted; a 429 or a long streak of these stops the run
                            _count_error(stats, f"download {a['ticker']}", exc)
                            streak += 1
                            time.sleep(pause)
                            if rate_limited(exc):
                                stats["blocked"] += 1
                                stats["why"] = str(exc)[:160]
                                break
                            if streak >= MAX_FETCH_STREAK:
                                stats["blocked"] += 1
                                stats["why"] = f"{streak} downloads in a row failed; the last: {str(exc)[:110]}"
                                break
                            continue
                        streak = 0
                        downloads += 1
                        if downloads % SESSION_REFRESH_EVERY == 0:
                            idx.reset_session()
                        try:
                            if blob:
                                stem = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{a['ticker']}-{a['no']}")[:120]
                                _archive(cur, RAW_PDF_SOURCE, day, blob, ext="pdf", stem=stem)
                            text = _pdf_text(blob)
                        except Exception as exc:  # noqa: BLE001 - a truncated/non-PDF attachment: try the next one, count it (not an IDX refusal: the streak stays)
                            _count_error(stats, f"read {a['ticker']}", exc)
                            continue
                        finally:
                            time.sleep(pause)
                        got = parse_lbre(text)
                        if got is not None:
                            cands.append((got, u, report_period(text, a["at"])))
                            if got.holders is not None:
                                break               # a usable holder block: no need to download the other attachments
                    best = pick_figures(cands)
                    if stats["blocked"]:
                        break                       # 429: stop asking; the day's stored rows are committed below
                    if _store_figures(conn, cur, a, best, stats):
                        have.add((a["ticker"], a["no"]))
                conn.commit()                       # one day at a time: an interrupted backfill keeps what it stored
            day += timedelta(days=1)
        status, note = run_status(stats)
        _log(cur, "collect_free_float", end, status, stats["stored"], note)
    return stats


def _count_error(stats: dict, where: str, exc: BaseException) -> None:
    """Count one error and keep the first one's text, so run_log says what went wrong and not only how often."""
    stats["errors"] += 1
    if not stats["first_error"]:
        stats["first_error"] = f"{where}: {type(exc).__name__}: {str(exc)[:120]}"


def run_status(stats: dict) -> tuple[str, str | None]:
    """(run_log status, message) of one collect. 'partial' when anything failed, or when most of the announcements that were read (not skipped
    as already stored) gave no free-float table: then the parser, not IDX, is the likely problem (review 13 Dec 2026: such a run used to log 'ok')."""
    parts = []
    if stats["errors"]:
        parts.append(f"{stats['errors']} fetch/parse errors" + (f" (first: {stats['first_error']})" if stats.get("first_error") else ""))
    if stats["no_table"]:
        parts.append(f"{stats['no_table']} of {stats['stored'] + stats['no_table']} read announcements had no free-float table")
    if stats.get("month_rejected"):
        parts.append(f"{stats['month_rejected']} reports named a month that ends after their announcement (not used)")
    if stats.get("month_over_period"):
        parts.append(f"{stats['month_over_period']} reports' period sentence disagreed with their attachment file names (expected month used)")
    if stats.get("month_stale"):
        parts.append(f"{stats['month_stale']} reports' period sentence named a month over a year old (stale template, not used)")
    if stats.get("month_year_fixed"):
        parts.append(f"{stats['month_year_fixed']} reports named the expected month with an earlier year (expected month used)")
    if stats.get("month_guessed"):
        parts.append(f"{stats['month_guessed']} reports named no month (month before the announcement used)")
    mostly_unread = stats["no_table"] > stats["stored"]
    return ("partial" if stats["errors"] or mostly_unread else "ok"), ("; ".join(parts) or None)


def archived_files(root, stem: str, order: list[str] | None = None) -> list:
    """The archived PDFs of one announcement (`<root>/<stem>/*.pdf`), in download order when `order` (their paths as raw_artifacts
    recorded them, oldest row first) is given, else by name."""
    import glob
    import os

    files = sorted(glob.glob(str(root / stem / "*.pdf")))
    if order:
        rank = {os.path.basename(p): i for i, p in enumerate(order)}
        files.sort(key=lambda f: rank.get(os.path.basename(f), len(rank)))
    return files


def _f(x) -> str:
    return "?" if x is None else f"{float(x):g}"


def _download_order(cur) -> dict[str, list[str]]:
    """Archived LBRE PDF paths per announcement folder (`<ticker>-<no>` stem), in download order (raw_artifacts id)."""
    cur.execute("SELECT path FROM raw_artifacts WHERE source = %s ORDER BY id", (RAW_PDF_SOURCE,))
    order: dict[str, list[str]] = {}
    for (path,) in cur.fetchall():
        parts = str(path).replace("\\", "/").split("/")
        if len(parts) >= 2:
            order.setdefault(parts[-2], []).append(path)
    return order


def _archived_candidates(root, order: dict, a: dict, stats: dict) -> list | None:
    """`pick_figures` candidates of one announcement read from its archived PDFs (as `collect` reads the downloads). None when nothing
    is archived (counted in stats no_pdf / no_pdf_list); an unreadable file is counted and skipped."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{a['ticker']}-{a['no']}")[:120]
    files = archived_files(root, stem, order.get(stem))
    if not files:
        stats["no_pdf"] += 1
        stats["no_pdf_list"].append(f"{a['ticker']} {a['no']}")
        return None
    urls = a.get("urls") or []
    urls = urls if len(urls) == len(files) else [None] * len(files)
    cands: list = []
    for f, u in zip(files, urls, strict=True):
        try:
            with open(f, "rb") as fh:
                text = _pdf_text(fh.read())
        except Exception as exc:  # noqa: BLE001 - a corrupt archived file: counted, the next file is tried
            stats["unreadable"] += 1
            _count_error(stats, f"read {a['ticker']}", exc)
            continue
        got = parse_lbre(text)
        if got is not None:
            cands.append((got, u, report_period(text, a["at"])))
    return cands


def _stats() -> dict:
    return {"days": 0, "announcements": 0, "already": 0, "no_pdf": 0, "unreadable": 0, "stored": 0, "skipped": 0, "no_table": 0,
            "inconsistent": 0, "errors": 0, "blocked": 0, "why": "", "first_error": "", "month_rejected": 0, "month_from_correction": 0,
            "month_guessed": 0, "month_over_period": 0, "month_year_fixed": 0, "month_stale": 0,
            "replaced_same": 0, "inserted": [], "replaced": [], "kept_newer": [], "no_table_list": [], "no_pdf_list": []}


def fix_dates(*, apply: bool = False, recheck: list[tuple[str, date]] | None = None) -> dict:
    """Repair free_float_monthly rows that look public before their own report (14 Dec 2026: 1,096 rows with first_announced_at on or
    before month_end; engine._free_float would use such a month up to ~8 days before it was published). Two cases, nothing else:

    1. `borrowed`: first_announced_at is the announcement time of ANOTHER stored month of the same ticker (the month rule before
       d6c0765 filed a report under the wrong month; LEAST(first_announced_at) never moves later). Set to the row's own announced_at:
       later or equal, never earlier, so the fix cannot leak. `unmatched` (added 14 Dec 2026, the 213 rows left after the first run): an
       early first time that no stored month holds any more (its announcement was overwritten).
       For both, the new first time is the EARLIEST archived announcement of the ticker after the month end and before the stored one whose
       archived PDFs today's rules (`pick_figures`, `report_period`, else `report_month`) file under this month; without one, the row's own
       announced_at. Either is after the month end. (Owner's choice 14 Dec: some stored reports are corrections up to a year late, and
       their time alone would keep the month out of engine._free_float, which uses months at most FREE_FLOAT_MAX_AGE_DAYS old.)
    2. `misfiled`: the row's own announcement is on or before its month_end. Its archived PDFs are read again with today's
       `report_period`; when that gives another month, the figures are stored there by `_store_figures` (strictly later rule) and the
       wrong-month row is deleted. A row that still gets the same month, or has no archived PDF / no table, is left and listed.
    `recheck` [(ticker, month_end)] runs only this: the same earliest-report search for rows already repaired with the stored report's time
    (the 822 rows of the first run, 14 Dec 2026); the first time moves earlier only when that report is earlier, never on or before the month end.
    No IDX request. Without `apply` everything is rolled back."""
    from . import artifacts
    from .config import CONFIG
    from .db import connect
    from .engine import _log

    root = artifacts.on_disk(CONFIG.artifact_dir / RAW_PDF_SOURCE)
    lists = artifacts.on_disk(CONFIG.artifact_dir / RAW_SOURCE)
    stats = _stats() | {"borrowed": [], "unmatched": [], "moved": [], "same_month": [], "left": [], "remaining": None, "from_earlier": 0,
                        "rechecked": 0, "recheck_moved": [], "recheck_missing": []}
    days: dict[date, list[dict]] = {}

    def day_list(d: date) -> list[dict]:
        if d not in days:
            folder = lists / d.isoformat()
            days[d] = [a for f in sorted(folder.glob("*.json")) for a in parse_list(f.read_bytes())] if folder.is_dir() else []
        return days[d]

    def earliest(t: str, m: date, own_at: datetime, order: dict) -> dict | None:
        """The earliest archived announcement of `t` after `m` and before `own_at` that today's rules file under month `m`."""
        scratch = _stats()
        found, seen, d = None, set(), m + timedelta(days=1)
        while d <= own_at.date() and found is None:
            for a in sorted((x for x in day_list(d) if x["ticker"] == t and x["at"] < own_at and x["at"].date() > m), key=lambda x: x["at"]):
                if a["no"] in seen:
                    continue
                seen.add(a["no"])
                cands = _archived_candidates(root, order, a, scratch)
                best = pick_figures(cands) if cands else None
                if best is not None and (best[2][0] or report_month(a["at"])) == m:
                    found = a
                    break
            d += timedelta(days=1)
        stats["unreadable"] += scratch["unreadable"]
        stats["errors"] += scratch["errors"]
        stats["first_error"] = stats["first_error"] or scratch["first_error"]
        return found

    with connect() as conn, conn.cursor() as cur:
        order = _download_order(cur)
        if recheck is not None:
            for t, m in recheck:
                cur.execute("SELECT first_announced_at, announced_at FROM free_float_monthly WHERE ticker = %s AND month_end = %s", (t, m))
                row = cur.fetchone()
                if row is None:
                    stats["recheck_missing"].append(f"{t} {m.isoformat()}")
                    continue
                first, at = row
                stats["rechecked"] += 1
                hit = earliest(t, m, at, order)
                if hit is not None and hit["at"] < first:
                    cur.execute("UPDATE free_float_monthly SET first_announced_at = %s WHERE ticker = %s AND month_end = %s", (hit["at"], t, m))
                    stats["recheck_moved"].append(f"{t} {m.isoformat()}: first {first:%Y-%m-%d %H:%M} -> {hit['at']:%Y-%m-%d %H:%M} "
                                                  f"(earliest report {hit['no']}; stored report {at:%Y-%m-%d})")
            cur.execute("SELECT count(*) FROM free_float_monthly WHERE first_announced_at::date <= month_end")
            stats["remaining"] = cur.fetchone()[0]
            if apply:
                _log(cur, "fix_free_float_dates", date.today(), "partial" if stats["errors"] else "ok", len(stats["recheck_moved"]),
                     None if not stats["errors"] else stats["first_error"])
                conn.commit()
            else:
                conn.rollback()
            return stats
        cur.execute(
            "SELECT b.ticker, b.month_end, b.first_announced_at, b.announced_at, "
            "EXISTS (SELECT 1 FROM free_float_monthly o WHERE o.ticker = b.ticker AND o.month_end <> b.month_end "
            "        AND o.announced_at = b.first_announced_at) FROM free_float_monthly b "
            "WHERE b.first_announced_at::date <= b.month_end AND b.announced_at::date > b.month_end ORDER BY 2, 1")
        for t, m, first, at, borrowed in cur.fetchall():
            hit = earliest(t, m, at, order)
            new = hit["at"] if hit else at
            stats["from_earlier"] += hit is not None
            cur.execute("UPDATE free_float_monthly SET first_announced_at = %s WHERE ticker = %s AND month_end = %s", (new, t, m))
            stats["borrowed" if borrowed else "unmatched"].append(
                f"{t} {m.isoformat()}: first {first:%Y-%m-%d %H:%M} -> {new:%Y-%m-%d %H:%M} ("
                + (f"earliest report {hit['no']}" if hit else "the stored report") + f"; stored report {at:%Y-%m-%d})")
        cur.execute("SELECT ticker, month_end, no_pengumuman, announced_at, is_correction FROM free_float_monthly "
                    "WHERE announced_at::date <= month_end ORDER BY 2, 1")
        early = cur.fetchall()
        for t, m, no, at, corr in early:
            a = {"ticker": t, "no": no, "at": at, "urls": [], "correction": corr}
            cands = _archived_candidates(root, order, a, stats)
            best = pick_figures(cands) if cands else None
            if best is None:
                stats["left"].append(f"{t} {m.isoformat()} {no}: " + ("no archived PDF" if cands is None else "no table"))
                continue
            month = best[2][0] or report_month(at)
            if month == m:
                stats["same_month"].append(f"{t} {m.isoformat()} {no} ({best[2][1]})")
                continue
            # the archived files gave no URL: keep the stored one (same announcement)
            cur.execute("SELECT pdf_url FROM free_float_monthly WHERE ticker = %s AND month_end = %s", (t, m))
            url = cur.fetchone()[0]
            if not _store_figures(conn, cur, a, (best[0], url, best[2]), stats, strictly_later=True):
                stats["left"].append(f"{t} {m.isoformat()} {no}: not stored")
                continue
            cur.execute("DELETE FROM free_float_monthly WHERE ticker = %s AND month_end = %s AND no_pengumuman = %s", (t, m, no))
            stats["moved"].append(f"{t} {no} ({at:%Y-%m-%d}): {m.isoformat()} -> {a['month'].isoformat()}"
                                  + ("" if a.get("written", True) else "; that month keeps its later report"))
        cur.execute("SELECT count(*) FROM free_float_monthly WHERE first_announced_at::date <= month_end")
        stats["remaining"] = cur.fetchone()[0]
        if apply:
            _log(cur, "fix_free_float_dates", date.today(), "partial" if stats["errors"] else "ok",
                 len(stats["borrowed"]) + len(stats["unmatched"]) + len(stats["moved"]), None if not stats["errors"] else stats["first_error"])
            conn.commit()
        else:
            conn.rollback()
    return stats


def reparse_archive(start: date, end: date, *, apply: bool = False) -> dict:
    """Store the LBRE announcements of `start`..`end` (announcement days, inclusive) that are NOT in free_float_monthly yet, read
    from the raw archive only: the day lists (idx_lbre/<day>/*.json) and the PDFs (idx_lbre_pdf/<ticker>-<no>/*.pdf). No request
    to IDX. The parsing, the month rule and the storing are `collect`'s own (`parse_lbre`, `report_period`, `pick_figures`,
    `_store_figures`), so the result is what `collect --backfill` would store today, without downloading anything.

    Written 13 Dec 2026: announcements that gave "no table" with an older parser are never read again by the EOD run (its window is
    the last 10 calendar days), so e.g. BAJA's October corrections of 27-30 Nov stayed out of the table after the parser was fixed.
    Without `apply` everything runs inside one transaction that is rolled back: the report says what WOULD change. `pdf_url` is the
    attachment URL when the archived files match the attachment list one to one (download order from raw_artifacts), else NULL."""
    from . import artifacts
    from .config import CONFIG
    from .db import connect
    from .engine import _log

    lists = artifacts.on_disk(CONFIG.artifact_dir / RAW_SOURCE)
    root = artifacts.on_disk(CONFIG.artifact_dir / RAW_PDF_SOURCE)
    stats = _stats()
    anns: dict[tuple[str, str], dict] = {}
    day = start
    while day <= end:
        folder = lists / day.isoformat()
        if folder.is_dir():
            stats["days"] += 1
            for f in sorted(folder.glob("*.json")):
                for a in parse_list(f.read_bytes()):
                    anns.setdefault((a["ticker"], a["no"]), a)
        day += timedelta(days=1)
    stats["announcements"] = len(anns)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT ticker, month_end, no_pengumuman, announced_at, free_float_pct, free_float_shares, holders FROM free_float_monthly")
        rows = cur.fetchall()
        have = {(r[0], r[2]) for r in rows}
        month_row = {(r[0], r[1]): r[2:] for r in rows}         # what each month holds now: (no, at, pct, shares, holders)
        order = _download_order(cur)
        for a in sorted(anns.values(), key=lambda x: (x["at"], x["ticker"], x["no"])):
            key = (a["ticker"], a["no"])
            if key in have:
                stats["already"] += 1
                continue
            cands = _archived_candidates(root, order, a, stats)
            if cands is None:
                continue
            best = pick_figures(cands)
            if not _store_figures(conn, cur, a, best, stats, strictly_later=True):
                if not cands:
                    stats["no_table_list"].append(f"{a['ticker']} {a['no']}")
                continue
            have.add(key)
            prev = month_row.get((a["ticker"], a["month"]))
            line = f"{a['ticker']} {a['month'].isoformat()} {a['no']} ({a['at']:%Y-%m-%d})"
            if not a.get("written", True):
                stats["kept_newer"].append(f"{line}; the month keeps {prev[0]} ({prev[1]:%Y-%m-%d %H:%M}), same time or later" if prev else line)
            elif prev:
                fig = best[0]
                same = (prev[2] is not None and float(prev[2]) == fig.free_float_pct and prev[3] is not None
                        and float(prev[3]) == fig.free_float_shares and prev[4] == fig.holders)
                stats["replaced_same"] += same
                stats["replaced"].append(f"{line}; was {prev[0]} ({prev[1]:%Y-%m-%d}); "
                                         + ("same figures" if same else f"free float {_f(prev[2])}% -> {fig.free_float_pct:g}%, holders {prev[4]} -> {fig.holders}"))
            else:
                stats["inserted"].append(line)
            if a.get("written", True):
                fig = best[0]
                month_row[(a["ticker"], a["month"])] = (a["no"], a["at"], fig.free_float_pct, fig.free_float_shares, fig.holders)
        if apply:
            status, note = run_status(stats)
            _log(cur, "reparse_free_float", end, status, len(stats["inserted"]) + len(stats["replaced"]), note)   # rows that changed
            conn.commit()
        else:
            conn.rollback()
    return stats


def reparse_holders(*, apply: bool = False) -> dict:
    """Re-read the archived PDFs of the stored reports whose current holder count is 0 with TODAY's `parse_lbre`, and rewrite only the four holder columns
    (holders_sid, holders, holders_prev, holders_basis). No request to IDX: every PDF was archived when it was read (raw-archive rule). Written for
    26 Nov 2026, when 22 reports with a printed 0 had been stored as a count. Without `apply` it only counts. A row whose archived file is missing, unreadable,
    no longer parses, or whose files disagree with each other is left as it is and listed. The free-float figures are never touched."""
    import glob

    from . import artifacts
    from .config import CONFIG
    from .db import connect

    out = {"candidates": 0, "changed": [], "unchanged": 0, "no_pdf": [], "unreadable": [], "ambiguous": [], "updated": 0}
    root = artifacts.on_disk(CONFIG.artifact_dir / RAW_PDF_SOURCE)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT ticker, month_end, no_pengumuman, holders_sid, holders, holders_prev, holders_basis FROM free_float_monthly "
                    "WHERE holders_sid = 0 OR holders = 0 ORDER BY month_end, ticker")
        rows = cur.fetchall()
        out["candidates"] = len(rows)
        for ticker, month, no, sid, hold, prev, basis in rows:
            stem = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{ticker}-{no}")[:120]
            files = sorted(glob.glob(str(root / stem / "*.pdf")))
            if not files:
                out["no_pdf"].append((ticker, month.isoformat()))
                continue
            figs = []
            try:
                for f in files:
                    with open(f, "rb") as fh:
                        figs.append(parse_lbre(_pdf_text(fh.read())))
            except Exception:  # noqa: BLE001 - a corrupt file is reported, not hidden
                out["unreadable"].append((ticker, month.isoformat()))
                continue
            if None in figs:
                out["ambiguous"].append((ticker, month.isoformat()))
                continue
            tuples = {(g.holders_sid, g.holders, g.holders_prev, g.holders_basis) for g in figs}
            if len(tuples) == 1:
                new = next(iter(tuples))
            else:
                # the files disagree. Only one case is settled: every file describes the same report, exactly one holder block is usable and the others
                # are the unusable (0) kind, and the usable one agrees with the stored row on the previous month's count. Anything else is listed, not guessed.
                usable = {t for g, t in ((g, (g.holders_sid, g.holders, g.holders_prev, g.holders_basis)) for g in figs) if g.holders is not None}
                same = all(same_report(g, figs[0]) for g in figs)
                if not (same and len(usable) == 1):
                    out["ambiguous"].append((ticker, month.isoformat()))
                    continue
                new = next(iter(usable))
                if prev is not None and new[2] != prev:
                    out["ambiguous"].append((ticker, month.isoformat()))
                    continue
            if new == (sid, hold, prev, basis):
                out["unchanged"] += 1
                continue
            out["changed"].append((ticker, month.isoformat(), (sid, hold, prev), new[:3]))
            if apply:
                cur.execute("UPDATE free_float_monthly SET holders_sid = %s, holders = %s, holders_prev = %s, holders_basis = %s WHERE ticker = %s AND month_end = %s",
                            (*new, ticker, month))
                out["updated"] += 1
    return out
