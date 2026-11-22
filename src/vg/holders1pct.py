"""`vg collect-holders1pct`: the monthly list of shareholders above 1% (KSEI data published by IDX) -> holders_1pct.

One page read per run (the file list, sources/holders1pct.py); a workbook is downloaded only for a data date not stored yet, so a
normal day costs one IDX request and the first run (9 files, 27 Feb .. 30 Oct 2026) about ten. Requests to idx.co.id go through
VG_IDX_PROXY on the VPS (the home relay), like every IDX call; the arjum feed quota is not touched.

Raw-archive rule (user directive 10 Nov 2026): the page and every workbook are stored as received (artifacts.store never overwrites)
and every row keeps the sha256 of its workbook. Nothing in the engine reads this table: it is shown on the stock page only
(stock.py), as a description of who holds the stock, with IDX/KSEI's own caveats (the controller column comes from the issuer's LBRE
of the month before; scrip holdings come from the registrar).
"""

from __future__ import annotations

from datetime import date

from . import artifacts
from .sources.holders1pct import Holder, IdxHolders1pctSource, parse_workbook

PHASE = "collect_holders1pct"
COLS = ("month_end", "ticker", "row_seq", "issuer", "investor", "classification", "controller", "origin", "nationality", "domicile",
        "scripless", "scrip", "total", "pct", "source_url", "raw_sha", "source", "source_tier")


def _rows(holders: list[Holder], url: str, sha: str, source: str, tier: int) -> list[tuple]:
    return [(h.month_end, h.ticker, h.row_seq, h.issuer, h.investor, h.classification, h.controller, h.origin, h.nationality,
             h.domicile, h.scripless, h.scrip, h.total, h.pct, url, sha, source, tier) for h in holders]


def collect(*, refetch: bool = False, src: IdxHolders1pctSource | None = None) -> tuple[str, int, str]:
    """Read the file list, download and store every month not in the table yet (all of them with `refetch`). Returns (status,
    rows stored, detail) and logs one run_log row. A month is stored whole or not at all (one transaction per workbook)."""
    from .db import connect, upsert_many

    src = src or IdxHolders1pctSource()
    today = date.today()  # noqa: DTZ011 - same local-date convention as the other collectors
    listing = src.fetch()
    stored, done, problems = 0, [], []
    try:
        with connect() as conn, conn.cursor() as cur:
            if listing.raw_bytes:
                path, sha, n = artifacts.store(listing.source, today, listing.raw_bytes, ext=listing.raw_ext, stem=f"page-{today.isoformat()}")
                artifacts.record(cur, listing.source, today, path, sha, n)
            if listing.status == "ok":
                cur.execute("SELECT DISTINCT month_end FROM holders_1pct")
                have = {r[0] for r in cur.fetchall()}
                for f in listing.files:
                    if f.month_end in have and not refetch:
                        continue
                    wb = src.fetch_workbook(f.url)
                    if wb.raw_bytes:
                        path, sha, n = artifacts.store(wb.source, f.month_end, wb.raw_bytes, ext=wb.raw_ext, stem=f.month_end.isoformat())
                        artifacts.record(cur, wb.source, f.month_end, path, sha, n)
                    if wb.status != "ok":
                        problems.append(f"{f.month_end}: {wb.detail}")
                        continue
                    try:
                        holders = parse_workbook(wb.raw_bytes)
                    except (ValueError, KeyError) as exc:
                        problems.append(f"{f.month_end}: {exc}")
                        continue
                    wrong = {h.month_end for h in holders} - {f.month_end}
                    if wrong or not holders:
                        problems.append(f"{f.month_end}: workbook dates {sorted(wrong) or 'none'} do not match the title")
                        continue
                    cur.execute("DELETE FROM holders_1pct WHERE month_end = %s", (f.month_end,))   # a re-published month replaces the old one
                    stored += upsert_many(cur, "holders_1pct", COLS, _rows(holders, f.url, sha, wb.source, wb.source_tier),
                                          conflict=("month_end", "ticker", "row_seq"), update=COLS[3:])
                    done.append(f.month_end.isoformat())
                status = "ok" if not problems else ("partial" if done else "error")
                detail = (f"{len(listing.files)} files listed; stored {', '.join(done) or 'nothing new'}"
                          + (f"; problems: {'; '.join(problems)}" if problems else ""))
            else:
                status, detail = listing.status, listing.detail
            cur.execute("INSERT INTO run_log (phase, batch_date, status, rows_affected, error, finished_at) "
                        "VALUES (%s, %s, %s, %s, %s, now())", (PHASE, today, status, stored, None if status == "ok" else detail))
    except Exception as exc:  # noqa: BLE001
        return "error", stored, f"{type(exc).__name__}: {exc}"
    return status, stored, detail
