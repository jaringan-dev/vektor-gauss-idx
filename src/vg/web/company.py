"""Company data on the stock page (`/stock/{ticker}`): profile, financial statements and insider transactions.

Where it comes from: `ticker_profile_history` (IDX company profile snapshots), `market_cap_daily`, `financial_statements` and `insider_trades`
(arjum feed, `vg collect-market-cap`, `collect-financials`, `collect-insiders`). Nothing here is computed from the engine and nothing in the
engine reads these tables. It describes what a company reported or what its directors did; it says nothing about the price to come.

`load()` is the only database part (SELECT only, one SAVEPOINT per table, so a table that does not exist yet just hides its panel);
everything else is pure and unit-tested. Account names in a statement differ by sector (a bank's income statement is not a manufacturer's),
so the full statement is shown as received and the short table only picks accounts whose name it can recognise.
"""

from __future__ import annotations

import re

from ..sources.arjum_company import UNNAMED
from . import fmt

FIN_QUARTERS = 8                 # quarterly periods read per statement type
INSIDER_ROWS = 15                # newest insider rows shown
STATEMENT_ORDER = ("INCOME_STATEMENT", "BALANCE_SHEET", "CASH_FLOW_REPORT")
STATEMENT_TITLE = {"INCOME_STATEMENT": "Income statement", "BALANCE_SHEET": "Balance sheet", "CASH_FLOW_REPORT": "Cash flow"}
# The feed's action types, as read from 11,149 stored rows (26 Nov 2026). Only buy, sell and cross are trades on the market; the rest are corporate
# actions or transfers, and the panel says so instead of presenting them as the insider buying or selling.
ACTION_WORD = {"buy": "Bought", "sell": "Sold", "cross": "Cross", "transfer": "Transfer", "right_issue": "Rights issue",
               "warrant_exercise": "Warrant exercise", "stock_split": "Stock split", "reverse_split": "Reverse split", "mesop_option": "MESOP option",
               "msop_option": "MSOP option", "private_placement": "Private placement", "bond_conversion": "Bond conversion",
               "capital_reduction": "Capital reduction", "stock_dividend": "Stock dividend", "stock_bonus": "Bonus shares", "merger": "Merger",
               "tender_offer": "Tender offer", "unspecified": "Unspecified"}
MARKET_ACTIONS = frozenset({"buy", "sell", "cross"})


def action_word(action) -> str:
    key = (action or "").strip().lower()
    if not key:
        return "—"
    return ACTION_WORD.get(key) or key.replace("_", " ").capitalize()

# Accounts picked for the short table: (label, statement, regex on the account's OWN name, matched whole). The first account that matches in a period
# is used; no match shows a dash, never a guess (a loose pattern would pick 'profit per share' for 'profit'). The names were read from real statements on
# 26 Nov 2026 (step 0 of the plan: BBCA bank, TLKM non-bank, BFIN finance company, newest period Q3 2026): all three use `aset`, `ekuitas`, `laba_rugi`
# and `arus_kas_bersih_yang_diperoleh_dari_digunakan_untuk_aktivitas_operasi`; only TLKM has a single revenue line (a bank or a finance company reports
# several kinds of income, so it shows a dash there). Other sectors (insurers, property, mining) are not checked yet.
HEADLINE = (
    ("Revenue", "INCOME_STATEMENT", re.compile(r"^(penjualan_dan_pendapatan_usaha|pendapatan_usaha|penjualan_bersih|penjualan)$")),
    ("Profit for the period", "INCOME_STATEMENT", re.compile(r"^laba_rugi$")),
    ("Profit to parent owners", "INCOME_STATEMENT", re.compile(r"^laba_rugi_yang_dapat_diatribusikan_ke_entitas_induk$")),
    ("Total assets", "BALANCE_SHEET", re.compile(r"^aset$")),
    ("Total liabilities", "BALANCE_SHEET", re.compile(r"^liabilitas$")),
    ("Total equity", "BALANCE_SHEET", re.compile(r"^ekuitas$")),
    ("Operating cash flow", "CASH_FLOW_REPORT", re.compile(r"^arus_kas_bersih_yang_diperoleh_dari_digunakan_untuk_aktivitas_operasi$")),
)


def _f(v):
    return None if v is None else float(v)


def _try(cur, name: str, work, default):
    """Run `work()` inside a SAVEPOINT: a missing table or column (init-db not run yet) hides the panel instead of failing the page."""
    try:
        cur.execute(f"SAVEPOINT {name}")
        out = work()
        cur.execute(f"RELEASE SAVEPOINT {name}")
        return out
    except Exception:  # noqa: BLE001
        cur.execute(f"ROLLBACK TO SAVEPOINT {name}")
        return default


def load(cur, ticker: str) -> dict:
    """Raw rows for one stock. Keys: profile, market_cap, fin (rows of the quarterly statements), insiders, insider_total, insider_state."""
    def profile():
        cur.execute("SELECT observed_on, sector, sub_sector, industry, sub_industry, listing_board, listing_status FROM ticker_profile_history "
                    "WHERE ticker = %s ORDER BY observed_on DESC LIMIT 1", (ticker,))
        return cur.fetchone()

    def market_cap():
        cur.execute("SELECT session_date, close, listed_shares, market_cap, turnover_ratio FROM market_cap_daily WHERE ticker = %s "
                    "ORDER BY session_date DESC LIMIT 1", (ticker,))
        return cur.fetchone()

    def fin():
        cur.execute("SELECT report_type, year, quarter, label, data, fetched_at FROM financial_statements "
                    "WHERE ticker = %s AND period = 'quarterly' ORDER BY year DESC, quarter DESC", (ticker,))
        rows, seen = [], {}
        for r in cur.fetchall():
            seen[r[0]] = seen.get(r[0], 0) + 1
            if seen[r[0]] <= FIN_QUARTERS:
                rows.append(r)
        return rows

    def insiders():
        cur.execute("SELECT trade_date, name, action_type, nationality, changes_value, current_value, current_percentage, price, broker_code, badges "
                    "FROM insider_trades WHERE ticker = %s ORDER BY trade_date DESC, name LIMIT %s", (ticker, INSIDER_ROWS))
        rows = cur.fetchall()
        cur.execute("SELECT count(*) FROM insider_trades WHERE ticker = %s", (ticker,))
        return rows, cur.fetchone()[0]

    def insider_state():
        cur.execute("SELECT total, total_pages, pages_done, complete FROM insider_fetch_state WHERE ticker = %s", (ticker,))
        return cur.fetchone()

    ins, total = _try(cur, "co_ins", insiders, ([], 0))
    return {"profile": _try(cur, "co_prof", profile, None), "market_cap": _try(cur, "co_mc", market_cap, None),
            "fin": _try(cur, "co_fin", fin, []), "insiders": ins, "insider_total": total, "insider_state": _try(cur, "co_ins_state", insider_state, None)}


# ---------------------------------------------------------------------------------------------------------------
# Views (pure)
# ---------------------------------------------------------------------------------------------------------------

def rupiah(x) -> str:
    """Unsigned magnitude for an amount in rupiah: 24.6T, 7.8B, 340M, 1,200."""
    x = _f(x)
    if x is None:
        return "—"
    a = abs(x)
    sign = "-" if x < 0 else ""
    if a >= 1e12:
        return f"{sign}{a / 1e12:,.2f}T"
    if a >= 1e9:
        return f"{sign}{a / 1e9:,.1f}B"
    if a >= 1e6:
        return f"{sign}{a / 1e6:,.0f}M"
    return f"{sign}{a:,.0f}"


def profile_view(profile, market_cap) -> dict | None:
    """Short lines for the Profile panel. `profile` = (observed_on, sector, sub_sector, industry, sub_industry, board, status),
    `market_cap` = (session_date, close, listed_shares, market_cap, turnover_ratio). None when neither is stored."""
    if not profile and not market_cap:
        return None
    out: dict = {"classification": [], "board": None, "status": None, "profile_on": None, "mcap": None}
    if profile:
        on, sector, sub, ind, subind, board, status = profile
        levels: list = []
        for x in (sector, sub, ind, subind):            # the feed repeats a level when it has no finer one (BBCA: Bank › Bank › Bank)
            if x and (not levels or str(x).strip().casefold() != str(levels[-1]).strip().casefold()):
                levels.append(x)
        out["classification"] = levels
        out["board"], out["status"], out["profile_on"] = board or None, status or None, on.isoformat() if on else None
    if market_cap:
        day, close, shares, mcap, turn = market_cap
        out["mcap"] = {"day": day.isoformat(), "market_cap": rupiah(mcap), "shares": f"{_f(shares):,.0f}" if shares is not None else "—",
                       "turnover": f"{_f(turn) * 100:.3f}%" if turn is not None else "—", "close": fmt.price(close) if close is not None else "—"}
    return out


def flatten(data, prefix: str = "") -> list[tuple[str, str, float]]:
    """A statement's nested accounts as (path, own account name, value): numbers only, in the feed's order."""
    out = []
    if isinstance(data, dict):
        for k, v in data.items():
            path = f"{prefix} / {k}" if prefix else str(k)
            if isinstance(v, dict):
                out += flatten(v, path)
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append((path, str(k), float(v)))
    return out


def pretty(path: str) -> str:
    """'pendapatan_dan_beban_operasional / pendapatan_bunga' -> 'Pendapatan dan beban operasional / pendapatan bunga'."""
    parts = [p.replace("_", " ").strip() for p in path.split(" / ")]
    parts[0] = parts[0][:1].upper() + parts[0][1:]
    return " / ".join(parts)


def pick_account(flat: list[tuple[str, str, float]], pattern) -> float | None:
    for _path, name, value in flat:
        if pattern.match(name.lower()):
            return value
    return None


def financials_view(rows) -> dict | None:
    """`rows` = [(report_type, year, quarter, label, data, fetched_at)] (quarterly, newest first). Returns the short table (one column per
    quarter, one row per recognised account), the newest period of each statement in full, and how old the newest period is. None without rows."""
    if not rows:
        return None
    by_type: dict[str, list] = {}
    for r in rows:
        by_type.setdefault(r[0], []).append(r)
    labels, seen = [], set()
    for r in sorted(rows, key=lambda r: (r[1], r[2]), reverse=True):
        key = (r[1], r[2])
        if key not in seen:
            seen.add(key)
            labels.append((key, r[3] or f"Q{r[2]} {r[1]}"))
    labels = labels[:FIN_QUARTERS]
    flats = {t: {(r[1], r[2]): flatten(r[4]) for r in rs} for t, rs in by_type.items()}
    short = []
    for title, statement, pattern in HEADLINE:
        cells = [pick_account(flats.get(statement, {}).get(key, []), pattern) for key, _l in labels] if statement in flats else []
        if any(c is not None for c in cells):
            short.append({"label": title, "cells": [rupiah(c) if c is not None else "—" for c in cells],
                          "negative": [c is not None and c < 0 for c in cells]})
    full = []
    for t in STATEMENT_ORDER:
        rs = by_type.get(t)
        if not rs:
            continue
        newest = max(rs, key=lambda r: (r[1], r[2]))
        accounts = [{"name": pretty(p), "value": rupiah(v), "negative": v < 0} for p, _n, v in flatten(newest[4])]
        full.append({"title": STATEMENT_TITLE[t], "period": newest[3] or f"Q{newest[2]} {newest[1]}", "accounts": accounts, "n": len(accounts)})
    stored = max((r[5] for r in rows if r[5] is not None), default=None)
    return {"periods": [l for _k, l in labels], "short": short, "full": full, "stored": stored.date().isoformat() if stored else None,
            "types": [STATEMENT_TITLE[t] for t in STATEMENT_ORDER if t in by_type]}


def insiders_view(rows, total: int = 0, state=None) -> dict | None:
    """`rows` = [(trade_date, name, action_type, nationality, changes_value, current_value, current_percentage, price, broker_code, badges)],
    newest first; `total` = rows stored for the stock; `state` = (feed_total, total_pages, pages_done, complete) from insider_fetch_state, the feed's
    own count. Says how much of the feed's list is loaded, so a page of 15 is never read as the whole history. The feed's percentage unit is shown as
    given. None without rows."""
    if not rows:
        return None
    loaded = total or len(rows)
    feed_total = state[0] if state and state[0] else None
    complete = bool(state[3]) if state else False
    out = []
    for d, name, action, nat, change, after, after_pct, price, broker, badges in rows:
        ch = _f(change)
        key = (action or "").strip().lower()
        out.append({"date": d.isoformat(), "name": name, "action": action_word(action), "market": key in MARKET_ACTIONS,
                    "role": ", ".join(b.title() for b in (badges or [])) or "—", "nationality": (nat or "—").capitalize(),
                    "change": f"{ch:+,.0f}" if ch is not None else "—", "change_c": fmt.signcls(ch) if ch is not None else "",
                    "after": f"{_f(after):,.0f}" if after is not None else "—",
                    "after_pct": f"{_f(after_pct):g}" if after_pct is not None else "—",
                    "price": fmt.price(price) if price is not None else "—", "broker": broker or "—"})
    partial = bool(feed_total and loaded < feed_total and not complete)
    if partial:
        headline = f"showing the {len(out)} newest · {loaded} of {feed_total} rows in the feed loaded"
    elif loaded > len(out):
        headline = f"showing the {len(out)} newest of {loaded}"
    else:
        headline = f"{len(out)} rows"
    # A column the feed left empty on every row is hidden and named in a note instead (3 Dec 2026 audit: TLKM showed 15 rows of "—"
    # under Role, Price and Broker).
    optional = (("role", "role"), ("price", "price"), ("broker", "broker"))
    cols = {k: any(r[k] != "—" for r in out) for k, _w in optional}
    return {"rows": out, "shown": len(out), "loaded": loaded, "feed_total": feed_total, "partial": partial, "headline": headline,
            "any_other": any(not r["market"] for r in out), "any_unnamed": any(r["name"] == UNNAMED for r in out),
            "cols": cols, "missing": [w for k, w in optional if not cols[k]]}


def build(raw: dict | None) -> dict:
    raw = raw or {}
    return {"profile": profile_view(raw.get("profile"), raw.get("market_cap")), "financials": financials_view(raw.get("fin")),
            "insiders": insiders_view(raw.get("insiders"), raw.get("insider_total") or 0, raw.get("insider_state"))}
