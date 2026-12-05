"""Insider filings (`/insider`): every ownership change reported to the exchange by directors, commissioners and 5%+ holders, all stocks.

Source: the IDX announcements "Laporan Kepemilikan" (POJK 4/2024) and the KSEI form attached to each (`disclosure_filings` +
`disclosure_holdings`, collected and parsed every evening). Nothing here calls the data feed. The arjum feed's `insider_trades` is NOT
used: on 5 Dec 2026 (VPS, read-only check) its newest row was 25 Nov, it is filled only by hand-run backfills that spend feed quota,
75% of its rows have no price, and it held only 1,408 of the 2,092 (stock, day, name) reports of the IDX forms since Jul 2026.

Rules the page keeps (RENCANA-INSIDER.md):
  * a row whose purpose or type is not a market buy or sell (repo, pledge executed, gift, group transfer, options;
    `disclosure_rules.non_market_reason`) is hidden by default, counted, and never ranked by value: on 3-4 Dec 2026 the largest rows
    on the exchange were repo placements worth hundreds of billions of rupiah;
  * the estimated value is shares x the form's price; without a form price, shares x that day's close, marked as an estimate; without
    either, no value is shown (never guessed);
  * a form whose transaction table was not read (`shares_qty` empty) shows the holding before and after only, with its PDF.
Descriptive only: nothing here is a signal. The INSIDER2 / SUBSTANTIAL2 patterns are tracked on their own pages.

`load()` is the only part that touches the database (SELECT only); `clean()` and `build_view()` are pure.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urlencode

from ..disclosure_rules import non_market_reason
from . import fmt
from .listing import paginate
from .stock import _role

DEFAULT_DAYS = 30
MAX_DAYS = 3 * 366                 # a wider range is cut to this; the table holds forms since Sep 2023
PER_PAGE = 50
TOP_STOCKS = 10
# Collection is complete from July 2026: 5 Dec 2026 (VPS) the table held 210 filings for all the months before July 2026 together,
# against 268-437 a month since. A range that starts earlier says so on the page.
FULL_SINCE = date(2026, 7, 1)
ACTIONS = {"buy": "Bought", "sell": "Sold", "other": "Other"}
ROLES = {"insider": "Directors and commissioners", "holder": "5%+ holders", "controller": "Controlling holders"}
SORTS = {"date": "Newest first", "value": "Largest estimated value", "change": "Largest change in holding"}
DEFAULTS = {"ticker": "", "action": "", "role": "", "name": "", "market": 1, "sort": "date", "page": 1}
_TICKER = re.compile(r"^[A-Z0-9]{4}$")


def _date(raw, fallback: date) -> date:
    try:
        return date.fromisoformat(str(raw)[:10])
    except (TypeError, ValueError):
        return fallback


def clean(params: dict, today: date) -> dict:
    """The page's query string, made safe: unknown values fall back to the defaults, the range is ordered and capped."""
    to = min(_date(params.get("to"), today), today)
    frm = _date(params.get("from"), to - timedelta(days=DEFAULT_DAYS))
    if frm > to:
        frm, to = to, frm
    if (to - frm).days > MAX_DAYS:
        frm = to - timedelta(days=MAX_DAYS)
    ticker = str(params.get("ticker") or "").strip().upper()
    name = " ".join(str(params.get("name") or "").split()).upper()[:80]
    try:
        page = max(1, int(params.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    return {"from": frm, "to": to, "ticker": ticker if _TICKER.match(ticker) else "",
            "action": params.get("action") if params.get("action") in ACTIONS else "",
            "role": params.get("role") if params.get("role") in ROLES else "", "name": name,
            "market": 0 if str(params.get("market", "1")) == "0" else 1,
            "sort": params.get("sort") if params.get("sort") in SORTS else "date", "page": page,
            "default_from": to - timedelta(days=DEFAULT_DAYS)}


def query(p: dict, **over) -> str:
    """Query string for `p` with `over` applied; defaults are left out. Changing anything but the page returns to page 1."""
    q = dict(p)
    if any(k != "page" for k in over):
        q["page"] = 1
    q.update(over)
    items = {k: q[k] for k in DEFAULTS if q.get(k) not in ("", None) and q.get(k) != DEFAULTS[k]}
    if q["from"] != q["default_from"]:
        items["from"] = q["from"].isoformat()
    if q["to"] != q["default_from"] + timedelta(days=DEFAULT_DAYS):
        items["to"] = q["to"].isoformat()
    return ("?" + urlencode(items)) if items else "?"


_ROWS_SQL = (
    "SELECT h.no_pengumuman, h.row_seq, h.ticker, h.filed_date, h.reporter_name, h.is_insider, h.position, h.is_controller, "
    "h.voting_rights_before, h.voting_rights_after, h.transaction_type, h.direction, h.shares_qty, h.price, h.transaction_date, "
    "h.purpose, f.pdf_url "
    "FROM disclosure_holdings h JOIN disclosure_filings f USING (no_pengumuman) WHERE h.filed_date BETWEEN %s AND %s")


def load(p: dict) -> dict:
    """Every parsed form row filed in the range (narrowed by stock and exact name when given), the closes for rows without a form
    price, and the filings in the range that have no parsed row at all. SELECT only."""
    from ..db import connect

    sql, args = _ROWS_SQL, [p["from"], p["to"]]
    if p["ticker"]:
        sql += " AND h.ticker = %s"
        args.append(p["ticker"])
    if p["name"]:
        sql += " AND upper(btrim(h.reporter_name)) = %s"
        args.append(p["name"])
    sql += " ORDER BY h.filed_date DESC, h.no_pengumuman DESC, h.row_seq"
    with connect() as conn, conn.cursor() as cur:
        cur.execute(sql, args)
        rows = cur.fetchall()
        need = sorted({(r[2], r[14]) for r in rows if r[13] is None and r[14] is not None and r[12] is not None})
        closes = {}
        if need:
            cur.execute("SELECT ticker, session_date, close FROM price_bars WHERE (ticker, session_date) IN "
                        "(SELECT * FROM unnest(%s::text[], %s::date[])) AND close > 0", ([t for t, _ in need], [d for _, d in need]))
            closes = {(t, d): c for t, d, c in cur.fetchall()}
        unparsed_sql = ("SELECT count(*) FROM disclosure_filings f WHERE f.filed_date BETWEEN %s AND %s "
                        "AND NOT EXISTS (SELECT 1 FROM disclosure_holdings h WHERE h.no_pengumuman = f.no_pengumuman)")
        uargs = [p["from"], p["to"]]
        if p["ticker"]:
            unparsed_sql += " AND f.ticker = %s"
            uargs.append(p["ticker"])
        cur.execute(unparsed_sql, uargs)
        unparsed = cur.fetchone()[0]
    return {"rows": rows, "closes": closes, "unparsed": 0 if p["name"] else unparsed}


def _f(v):
    return None if v is None else float(v)


def row_view(r: tuple, closes: dict) -> dict:
    """One form row as the page shows it (pure)."""
    (no, seq, tk, filed, who, insider, position, controller, vr_b, vr_a, ttype, direction, qty, price, tdate, purpose, pdf) = r
    qty, price = _f(qty), _f(price)
    value, estimated = None, False
    if qty is not None and price:
        value = qty * price
    elif qty is not None and tdate is not None and closes.get((tk, tdate)):
        value, estimated = qty * float(closes[(tk, tdate)]), True
    vb, va = _f(vr_b), _f(vr_a)
    change = (va - vb) if (va is not None and vb is not None) else None
    purpose = (purpose or "").strip()
    return {"no": no, "seq": seq, "ticker": tk, "filed": filed, "tdate": tdate, "late": (filed - tdate).days if tdate else None,
            "name": (who or "").strip() or "—", "name_key": " ".join((who or "").split()).upper(),
            "role": _role(insider, position), "insider": insider, "controller": bool(controller),
            "action": direction if direction in ("buy", "sell") else "other",
            "action_word": ACTIONS.get(direction, "Other") if qty is not None else "Not read",
            "action_c": {"buy": "pos", "sell": "neg"}.get(direction or "", ""), "raw_type": ttype or "",
            "qty": qty, "qty_t": f"{qty:,.0f}" if qty is not None else "—",
            "price_t": fmt.price(price) if price else "—",
            "value": value, "value_t": (fmt.money_words(value) if value is not None else "—"), "estimated": estimated,
            "change": change, "change_t": f"{change * 100:+.2f} pts" if change is not None else "—",
            "holding": f"{vb * 100:.2f}% → {va * 100:.2f}%" if (vb is not None and va is not None) else "—",
            "purpose": purpose, "not_market": non_market_reason(purpose, ttype) or "", "unread": qty is None, "pdf": pdf or ""}


def _keep(r: dict, p: dict) -> bool:
    if p["action"] and r["action"] != p["action"]:
        return False
    if p["role"] == "insider" and r["insider"] is not True:
        return False
    if p["role"] == "holder" and r["insider"] is not False:
        return False
    if p["role"] == "controller" and not r["controller"]:
        return False
    return True


def _stocks(rows: list[dict]) -> list[dict]:
    """Per stock, the market rows' reported buys and sells with their estimated value; largest total first. Rows without a value are
    counted but add nothing to the value."""
    by: dict[str, dict] = {}
    for r in rows:
        if r["not_market"] or r["unread"] or r["action"] not in ("buy", "sell"):
            continue
        s = by.setdefault(r["ticker"], {"ticker": r["ticker"], "buy_n": 0, "sell_n": 0, "buy_v": 0.0, "sell_v": 0.0, "no_value": 0})
        s[r["action"] + "_n"] += 1
        if r["value"] is None:
            s["no_value"] += 1
        else:
            s[r["action"] + "_v"] += r["value"]
    out = sorted(by.values(), key=lambda s: (-(s["buy_v"] + s["sell_v"]), s["ticker"]))[:TOP_STOCKS]
    for s in out:
        s["buy_t"] = fmt.money_words(s["buy_v"]) if s["buy_v"] else "—"
        s["sell_t"] = fmt.money_words(s["sell_v"]) if s["sell_v"] else "—"
    return out


def build_view(raw: dict, p: dict) -> dict:
    rows = [row_view(r, raw.get("closes") or {}) for r in raw.get("rows") or []]
    rows = [r for r in rows if _keep(r, p)]
    hidden = [r for r in rows if r["not_market"]]
    shown = [r for r in rows if not r["not_market"]] if p["market"] else rows
    if p["sort"] == "value":
        # rows without a value go last; non-market rows (only listed when asked for) never outrank a market row
        shown = sorted(shown, key=lambda r: (bool(r["not_market"]), r["value"] is None, -(r["value"] or 0)))
    elif p["sort"] == "change":
        shown = sorted(shown, key=lambda r: (bool(r["not_market"]), r["change"] is None, -abs(r["change"] or 0)))
    pg = paginate(len(shown), p["page"], PER_PAGE)
    names = sorted({r["ticker"] for r in rows}) if p["name"] else []
    reasons: dict[str, int] = {}
    for r in hidden:
        reasons[r["not_market"]] = reasons.get(r["not_market"], 0) + 1
    return {"rows": shown[pg["start"]:pg["end"]], "pg": pg, "total": len(rows), "n_shown": len(shown),
            "n_stocks": len({r["ticker"] for r in rows}), "n_hidden": len(hidden), "reasons": sorted(reasons.items(), key=lambda kv: -kv[1]),
            "n_unread": sum(r["unread"] for r in shown), "unparsed": raw.get("unparsed") or 0,
            "stocks": _stocks(rows), "name_stocks": names, "partial": p["from"] < FULL_SINCE, "full_since": FULL_SINCE,
            "prev": query(p, page=pg["page"] - 1) if pg["has_prev"] else None,
            "next": query(p, page=pg["page"] + 1) if pg["has_next"] else None,
            "show_all": query(p, market=0), "market_only": query(p, market=1)}
