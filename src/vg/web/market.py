"""Market screen (`/market`, also served at `/today` since 5 Dec 2026): "what happened in the market on session X, and how did my stocks do",
from data we already hold.

  * the session in numbers: the same cells as the Market summary on `/` (`today.market_cells`), so both pages always agree;
  * the user's own stocks (watchlist and holdings) on that session, and the form to edit the watchlist;
  * the session's leaders (liquid gainers, losers and most value), reusing the Top movers ranking;
  * the liquid stocks with the largest net foreign inflow and outflow ON THAT SESSION (`today.session_lists`);
  * the exchange's events dated on that session (ownership filings, trading halts, HSC list changes), then the other recent ones;
  * corporate actions still to come (and the last few done);
  * stocks that have not traded for several sessions, read from the price rows (volume 0). This is an estimate and is labelled so: the
    exchange keeps a suspended stock as a daily row with the last price and volume 0, but a quiet or delisted stock looks the same.

Nothing here is a forecast or a signal. An event feed that is empty says so; it is never padded. IPOs and new listings are NOT shown:
we have no feed for them yet.

`load()` is the only part that touches the database (SELECT only); everything else is pure and unit-tested.
"""

from __future__ import annotations

from datetime import date

from . import fmt, movers, today, tradingcal

LEADERS = 5
FEED = 10
SESSION_FEED = 40   # events dated on the session itself; a busy day of filings is folded per stock and party, never cut to the newest 10
UPCOMING = 12
RECENT = 5
TYPE_WORDS = fmt.CORP_TYPE_WORDS
IDLE_MIN = 5          # sessions in a row without trading before a stock is listed
IDLE_WINDOW_DAYS = 183   # only stocks that traded within about six months are listed; older ones are counted, not listed
IDLE_SHOWN = 40


def _filings_sql(where: str) -> str:
    # The last column counts every filing of that stock, day and party in the whole table, not only the ones in this short list
    # (4 Dec 2026: the folded line said "7 filings that day" for INPS, which filed 10). One probe on idx_disclosure_ticker_date per row.
    return (f"SELECT f.ticker, f.filed_date, f.title, f.party, (SELECT count(*) FROM disclosure_filings g WHERE g.ticker = f.ticker "
            f"AND g.filed_date = f.filed_date AND {_PARTY_SQL.format(t='g')} = {_PARTY_SQL.format(t='f')}) "
            f"FROM disclosure_filings f {where} ORDER BY f.filed_at DESC LIMIT %s")


def load(watch: tuple[str, ...] | list[str] = ()) -> dict:
    """The newest session (via the Top movers loader), the Composite's last two closes, the event feeds (those dated on the session and
    the newest overall) and, on their own connection, the session numbers and lists of `today.py` for the stocks in `watch` (SELECT only).
    A failure in that second part only empties its panels and is shown on them (`summary_error`)."""
    from ..db import connect

    base = movers.load(None)
    session = base["session_date"]
    out = {"session": session, "rows": base["rows"], "composite": [], "filings": [], "halts": [], "upcoming": [], "recent": [], "hsc": [], "idle": [],
           "filings_on": [], "halts_on": [], "hsc_on": [], "summary": None, "lists": None, "summary_error": None}
    if session is None:
        return out
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session_date, close FROM index_bars WHERE index_code = 'COMPOSITE' AND session_date <= %s AND close > 0 "
                    "ORDER BY session_date DESC LIMIT 2", (session,))
        out["composite"] = cur.fetchall()
        cur.execute(_filings_sql(""), (FEED,))
        out["filings"] = cur.fetchall()
        cur.execute(_filings_sql("WHERE f.filed_date = %s"), (session, SESSION_FEED))
        out["filings_on"] = cur.fetchall()
        cur.execute("SELECT ticker, filed_date, title, is_halt FROM trading_halts ORDER BY filed_at DESC LIMIT %s", (FEED,))
        out["halts"] = cur.fetchall()
        cur.execute("SELECT ticker, filed_date, title, is_halt FROM trading_halts WHERE filed_date = %s ORDER BY filed_at DESC LIMIT %s",
                    (session, SESSION_FEED))
        out["halts_on"] = cur.fetchall()
        cur.execute("SELECT ticker, ex_date, type, exercise_ratio, proceed_ratio FROM corp_actions WHERE ex_date >= %s AND " + tradingcal.listed_only() + " ORDER BY ex_date, ticker LIMIT %s", (session, UPCOMING * 3))
        out["upcoming"] = cur.fetchall()
        cur.execute("SELECT ticker, ex_date, type, exercise_ratio, proceed_ratio FROM corp_actions WHERE ex_date < %s AND " + tradingcal.listed_only() + " ORDER BY ex_date DESC, ticker LIMIT %s", (session, RECENT * 3))
        out["recent"] = cur.fetchall()
        cur.execute("SELECT ticker, action, event_at, description FROM hsc_events ORDER BY event_at DESC LIMIT %s", (FEED,))
        out["hsc"] = cur.fetchall()
        # event_at is a plain TIMESTAMP holding the exchange's own (WIB) date, so the session's events are one half-open day.
        cur.execute("SELECT ticker, action, event_at, description FROM hsc_events WHERE event_at >= %s AND event_at < %s + 1 "
                    "ORDER BY event_at DESC LIMIT %s", (session, session, SESSION_FEED))
        out["hsc_on"] = cur.fetchall()
        cur.execute(
            "WITH w AS (SELECT ticker, session_date, volume FROM price_bars WHERE session_date <= %(s)s AND session_date > %(s)s - %(d)s), "
            "lt AS (SELECT ticker, max(session_date) FILTER (WHERE volume > 0) AS last_traded FROM w GROUP BY ticker), "
            "sess AS (SELECT DISTINCT session_date FROM w) "
            "SELECT p.ticker, lt.last_traded, (SELECT count(*) FROM sess WHERE lt.last_traded IS NOT NULL AND sess.session_date > lt.last_traded), "
            "h.filed_date, h.is_halt "
            "FROM w p JOIN lt ON lt.ticker = p.ticker "
            "LEFT JOIN LATERAL (SELECT filed_date, is_halt FROM trading_halts t WHERE t.ticker = p.ticker AND t.filed_date <= %(s)s "
            "ORDER BY filed_date DESC, filed_at DESC LIMIT 1) h ON true "
            "WHERE p.session_date = %(s)s AND coalesce(p.volume, 0) = 0 ORDER BY lt.last_traded DESC NULLS LAST, p.ticker",
            {"s": session, "d": IDLE_WINDOW_DAYS})
        out["idle"] = cur.fetchall()
    try:
        with connect() as conn, conn.cursor() as cur:
            out["summary"] = today.market_raw(cur, session)
            out["lists"] = today.session_lists(cur, session, list(watch))
    except Exception as exc:  # noqa: BLE001 — shown on the panels it empties; the leaders and the feeds above still work
        out["summary_error"] = f"{type(exc).__name__}: {exc}"
    return out


def breadth(rows: list[dict]) -> dict:
    """Stocks up, down and unchanged against the previous close, among stocks that traded; plus the total rupiah traded."""
    up = down = flat = 0
    total = 0.0
    for r in rows:
        if not (r.get("value") or 0) > 0:
            continue
        total += r["value"]
        ch = movers.change(r)
        if ch is None:
            continue
        if ch > 0:
            up += 1
        elif ch < 0:
            down += 1
        else:
            flat += 1
    n = up + down + flat
    return {"up": up, "down": down, "flat": flat, "n": n, "total_value": total, "up_share": (up / n) if n else None}


def _dedupe(rows: list[tuple], limit: int) -> list[dict]:
    """Corporate actions come from more than one source: keep one row per (ticker, date, type)."""
    seen, out = set(), []
    for tk, d, typ, *rest in rows:
        ratio = fmt.corp_detail(typ, rest[0] if rest else None, rest[1] if len(rest) > 1 else None)   # rows may carry just the exercise ratio
        if (tk, d, typ) in seen:
            continue
        seen.add((tk, d, typ))
        out.append({"ticker": tk, "date": d, "kind": fmt.corp_type_word(typ), "ratio": ratio or "—"})
        if len(out) == limit:
            break
    return out


def idle_view(rows: list[tuple]) -> dict:
    """Stocks with volume 0 today that traded within the window and have been silent for IDLE_MIN sessions or more (newest silence first),
    plus how many more had no trade at all in the window. `rows` is (ticker, last_traded, idle_sessions, notice_date, notice_is_halt)."""
    listed, older = [], 0
    for tk, last, idle, nd, is_halt in rows:
        if last is None:
            older += 1
            continue
        if (idle or 0) < IDLE_MIN:
            continue
        notice = "No notice in our data" if nd is None else (f"Halt notice {nd}" if is_halt else f"Reopening notice {nd}")
        listed.append({"ticker": tk, "last": last, "idle": int(idle), "notice": notice})
    return {"min": IDLE_MIN, "rows": listed[:IDLE_SHOWN], "more": max(len(listed) - IDLE_SHOWN, 0), "older": older}


# Who a filing is from, for folding: the parsed party, or the title when no party was parsed. The SQL and _party() must agree.
_PARTY_SQL = "upper(coalesce(nullif(btrim({t}.party), ''), btrim({t}.title), ''))"


def _party(title, party) -> str:
    return ((party or "").strip() or (title or "").strip()).upper()


def group_filings(rows: list[tuple]) -> list[dict]:
    """One line per stock, day and reporting party, with how many filings it stands for. Each filing is its own announcement (INPS on
    3 Dec 2026: ten numbers, LK/03122026/0006 .. 0016, all from GRAHA INTI GUNA PERSADA), so nothing is dropped, only folded. Newest
    first, in the order the rows came. A row may carry a fifth field, the count of that stock, day and party in the whole table
    (load() adds it); without it the rows in the list are counted."""
    out: list[dict] = []
    seen: dict[tuple, dict] = {}
    for row in rows:
        tk, d, t, p = row[:4]
        total = int(row[4]) if len(row) > 4 and row[4] is not None else None
        key = (tk, d, _party(t, p))
        if key in seen:
            if total is None:
                seen[key]["n"] += 1
            continue
        seen[key] = {"ticker": tk, "date": d, "title": t or "", "party": p or "", "n": total if total is not None else 1}
        out.append(seen[key])
    return out


def _hsc_rows(rows: list[tuple]) -> list[dict]:
    return [{"ticker": tk, "action": a, "date": e.date() if hasattr(e, "date") else e, "text": (t or "")} for tk, a, e, t in rows]


def _halt_rows(rows: list[tuple]) -> list[dict]:
    return [{"ticker": tk, "date": d, "title": t or "", "halt": bool(h)} for tk, d, t, h in rows]


def _other(rows: list[dict], session: date) -> list[dict]:
    """The newest events that are NOT dated on the session (already listed above them), newest first."""
    return [r for r in rows if r["date"] != session]


def build_view(raw: dict) -> dict:
    if raw["session"] is None:
        return {"empty": True}
    session = raw["session"]
    b = breadth(raw["rows"])
    comp = None
    if raw["composite"]:
        d, last = raw["composite"][0][0], float(raw["composite"][0][1])
        prev = float(raw["composite"][1][1]) if len(raw["composite"]) > 1 else None
        # stale: the index feed can fail on a day the price feed worked (3 Dec 2026: collect_index blocked), and the query takes the
        # newest close on or before the session, so the page must say which day that close belongs to.
        comp = {"date": d, "last": last, "chg": fmt.cell((last / prev - 1) if prev else None), "stale": d != session}
    leaders = {k: movers.rank(raw["rows"], k, liquid=True, limit=LEADERS) for k in ("gainer", "loser", "value")}
    summary_error = raw.get("summary_error")
    cells = []
    if raw.get("summary"):
        try:
            cells = today.market_cells(raw["summary"])
        except (TypeError, IndexError, ValueError, AttributeError) as exc:     # malformed numbers: say so on the strip, never break the page
            summary_error = type(exc).__name__
    filings = group_filings(raw["filings"])
    return {"empty": False, "session": session, "comp": comp, "breadth": b,
            "total_value": fmt.idr(b["total_value"]).lstrip("+") if b["total_value"] else "n/a", "leaders": leaders,
            "cells": cells, "summary_error": summary_error, "lists": today.session_view(raw.get("lists")),
            "filings_on": group_filings(raw.get("filings_on", [])), "filings": _other(filings, session),
            "halts_on": _halt_rows(raw.get("halts_on", [])), "halts": _other(_halt_rows(raw["halts"]), session),
            "hsc_on": _hsc_rows(raw.get("hsc_on", [])), "hsc": _other(_hsc_rows(raw["hsc"]), session),
            "idle": idle_view(raw.get("idle", [])),
            "upcoming": _dedupe(raw["upcoming"], UPCOMING), "recent": _dedupe(raw["recent"], RECENT)}
