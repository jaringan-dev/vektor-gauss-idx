"""Broker stalker (`/stalker`): pick one broker and a window (today ... 60 sessions) and see which stocks it bought and sold the most, net.

For every stock the broker traded in the window: net value, value bought and sold, and the average price it paid and received
(value divided by shares). All of it is summed from `broker_flows_full`, the complete broker table (every broker that traded the stock, from
`vg collect-broker-full`). It does NOT read `broker_flows`, which keeps just the 20 biggest NET BUYERS of each stock each day: no net seller, so
any per-broker "net" from it would be wrong (inflated).

COMPLETE TABLES ONLY. A stock-day counts only when its table is complete, meaning bought and sold value agree within 1%. Unless at least half
of the window's stock-days qualify the page shows nothing, because a handful of stocks must not pass for the market; above that it says how much
it left out. The full table only exists from the day its collection began (and for any days backfilled), so a long window fills up one session
at a time.

`load()` touches the database (SELECT only); `clean_*`, `shape` and `build_view` are pure and unit-tested.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from ..sources.vektorgauss import FOREIGN_BROKERS
from . import fmt

# A stock-day's table is complete when what was bought and what was sold agree (every trade has two sides).
COMPLETE_TOLERANCE = 0.01
COVERAGE_MIN = 0.5                # below this share of complete stock-days the page shows nothing: a few thinly traded stocks must not pass for the market
COMPLETE_SQL = f"sb > 0 AND abs(sb - ss) <= {COMPLETE_TOLERANCE} * sb"
COMPLETE_HAVING = f"sum(buy_val) > 0 AND abs(sum(buy_val) - sum(sell_val)) <= {COMPLETE_TOLERANCE} * sum(buy_val)"
WINDOWS = ((1, "Today"), (2, "2d"), (3, "3d"), (5, "5d"), (10, "10d"), (20, "20d"), (60, "60d"))
DEFAULT_WINDOW = 5
LIMIT = 20
_CODE = re.compile(r"^[A-Z]{2}$")

# Every broker code in the complete table (the one this page reads) with its house flag and a name, without a full scan (21 Nov 2026):
#   * codes: a loose index scan over broker_flows_full (broker_code, session_date): one index probe per code, ~4 ms for ~100 codes;
#   * house flag: the code's newest rows in that same index (side_flag = 'F' on any of the last 5);
#   * name: broker_levels over the last NAME_DAYS calendar days only (primary key range on session_date, ~0.1 s). The cut-off date is looked
#     up first (NAMES_FROM_SQL, one index probe) and passed as a VALUE: written as a subquery inside this statement the planner cannot see
#     it and scans the whole 3.3 GB table (10 s, measured on the VPS 21 Nov 2026).
# Before, one aggregate over all of broker_flows (6M rows) and one over all of broker_levels (13.9M rows) took 14.5 s on the VPS
# (EXPLAIN ANALYZE 21 Nov 2026; ±200 s with the correlated subquery it replaced on 12 Nov). The cost of the name window: a code that has not
# appeared in any top-25 ladder for NAME_DAYS takes its name from KNOWN below, or shows as its code alone (4 Dec 2026: DM, GW, LH, SC, JB).
#   * last traded: the code's newest row in that same index (one probe per code), for the inactive note.
NAME_DAYS = 14
BROKERS_SQL = (
    "WITH RECURSIVE c AS ("
    "  SELECT min(broker_code) AS code FROM broker_flows_full"
    "  UNION ALL"
    "  SELECT (SELECT min(broker_code) FROM broker_flows_full WHERE broker_code > c.code) FROM c WHERE c.code IS NOT NULL"
    "), n AS ("
    "  SELECT broker_code, max(broker_name) AS name FROM broker_levels"
    "  WHERE session_date >= %s GROUP BY broker_code"
    ") "
    "SELECT c.code, (SELECT bool_or(z.side_flag = 'F') FROM (SELECT side_flag FROM broker_flows_full f WHERE f.broker_code = c.code "
    "ORDER BY f.session_date DESC LIMIT 5) z) AS foreign_house, n.name, "
    "(SELECT max(f.session_date) FROM broker_flows_full f WHERE f.broker_code = c.code) AS last_traded "
    "FROM c LEFT JOIN n ON n.broker_code = c.code WHERE c.code IS NOT NULL ORDER BY c.code"
)

# Names for codes the 14-day window does not name, from the exchange itself (read 4 Dec 2026): the member list at idx.co.id
# (anggota-bursa-dan-partisipan/profil-anggota-bursa, 88 members) and, for a member that left, the exchange's announcement revoking its
# membership (Pengumuman Pencabutan SPAB, which states the member code). A revoked member's profile page on idx.co.id is empty, so those
# announcements are the source. AN is not on the member list and has no announcement we found: its name is the one our own broker_levels
# rows carried until 20 Feb 2026, and idx.co.id still titles /profil-anggota-bursa/AN "WANTEG SEKURITAS". DM, GW, LH, SC and JB: no name
# on idx.co.id, so none is given (never guessed). (code: (name, date the exchange revoked the membership or None, source))
KNOWN = {
    "AN": ("WANTEG SEKURITAS", None, "broker_levels until 2026-02-20; idx.co.id profile title"),
    "AP": ("PACIFIC SEKURITAS INDONESIA", None, "idx.co.id member list, 4 Dec 2026"),
    "CS": ("CREDIT SUISSE SEKURITAS INDONESIA", date(2023, 12, 8), "Peng-00061/BEI.ANG/12-2023"),
    "IP": ("YUGEN BERTUMBUH SEKURITAS", date(2026, 3, 13), "Peng-00024/BEI.ANG/03-2026"),
    "MK": ("EKUATOR SWARNA SEKURITAS", date(2024, 2, 27), "Peng-00015/BEI.ANG/02-2024"),
    "PS": ("PARAMITRA ALFA SEKURITAS", date(2026, 11, 17), "Peng-00082/BEI.ANG/11-2026"),
}
# A code with no trade in the complete table for this many calendar days before the table's newest day is marked inactive.
INACTIVE_DAYS = 30
NAMES_FROM_SQL = "SELECT max(session_date) FROM broker_levels"
# The newest `window` sessions of the complete table, by a loose index scan backwards over broker_flows_full (session_date): one probe per
# session instead of reading every row of the window (SELECT DISTINCT ... LIMIT read 291k index entries, 447 ms; this takes ~0.2 ms).
DAYS_SQL = (
    "WITH RECURSIVE d AS ("
    "  SELECT max(session_date) AS s FROM broker_flows_full"
    "  UNION ALL"
    "  SELECT (SELECT max(session_date) FROM broker_flows_full WHERE session_date < d.s) FROM d WHERE d.s IS NOT NULL"
    ") SELECT s FROM d WHERE s IS NOT NULL LIMIT %s"
)


CALENDAR_SQL = "SELECT session_date FROM trading_calendar WHERE session_date BETWEEN %s AND %s"


def clean_broker(raw: str | None) -> str | None:
    b = (raw or "").strip().upper()
    return b if _CODE.match(b) else None


def clean_window(raw) -> int:
    try:
        w = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_WINDOW
    return w if w in dict(WINDOWS) else DEFAULT_WINDOW


def _f(v) -> float | None:
    return None if v is None else float(v)


def load_brokers() -> list[dict]:
    """Every broker code in the table with its name (when some table knows it) and whether it is a foreign house."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(NAMES_FROM_SQL)
        last = cur.fetchone()[0]
        names_from = (last - timedelta(days=NAME_DAYS)) if last else date(1900, 1, 1)
        cur.execute(BROKERS_SQL, (names_from,))
        # "Foreign" = the shared FOREIGN_BROKERS list, as on the transaction chart, Broker map and /ranking (audit 6 Dec 2026: this page
        # used the feed's side_flag of the last 5 rows; in Nov 2026 both gave the same houses, but two definitions can drift apart).
        return [{"code": c, "foreign": c in FOREIGN_BROKERS, "name": n or "", "last": lt} for c, _fh, n, lt in cur.fetchall()]


def describe(brokers: list[dict]) -> list[dict]:
    """Each broker with the name to show and, for one that no longer trades, why: the exchange revoked its membership (KNOWN), or it has
    not traded for INACTIVE_DAYS before the newest day in the table. A name equal to the code ("JB · JB") counts as no name."""
    newest = max((b["last"] for b in brokers if b.get("last")), default=None)
    out = []
    for b in brokers:
        code, name = b["code"], (b.get("name") or "").strip()
        known = KNOWN.get(code)
        if not name or name.upper() == code:
            name = known[0] if known else ""
        last = b.get("last")
        if known and known[1]:
            note = f"membership revoked {known[1]}"
        elif last and newest and (newest - last).days > INACTIVE_DAYS:
            note = f"no trades since {last}"
        else:
            note = ""
        out.append({**b, "name": name, "note": note})
    return out


def load(broker: str, window: int) -> dict:
    """That broker's per-stock totals over the newest `window` sessions that have broker data."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(DAYS_SQL, (int(window),))
        days = [r[0] for r in cur.fetchall()]
        missing: list = []
        if days:
            # Exchange sessions in the same span that have NO broker table at all (a night the collection failed): before 6 Dec 2026 such
            # a session silently dropped out of the window; now the page names it (audit 6 Dec 2026).
            cur.execute(CALENDAR_SQL, (min(days), max(days)))
            missing = sorted(set(r[0] for r in cur.fetchall()) - set(days))
        rows: list[tuple] = []
        n_pairs = n_complete = 0
        if days:
            cur.execute(
                "SELECT count(*), count(*) FILTER (WHERE " + COMPLETE_SQL + ") FROM ("
                "SELECT sum(buy_val) AS sb, sum(sell_val) AS ss FROM broker_flows_full WHERE session_date = ANY(%s) GROUP BY session_date, ticker) t",
                (days,))
            n_pairs, n_complete = cur.fetchone()
            if n_pairs and n_complete >= COVERAGE_MIN * n_pairs:
                cur.execute(
                    "WITH ok AS (SELECT session_date, ticker FROM broker_flows_full WHERE session_date = ANY(%s) GROUP BY session_date, ticker "
                    "            HAVING " + COMPLETE_HAVING + ") "
                    "SELECT f.ticker, sum(f.buy_val), sum(f.sell_val), sum(f.buy_vol), sum(f.sell_vol), "
                    "count(*) FILTER (WHERE f.buy_val > f.sell_val), count(*) FROM broker_flows_full f "
                    "JOIN ok USING (session_date, ticker) WHERE f.broker_code = %s AND f.session_date = ANY(%s) GROUP BY f.ticker",
                    (days, broker, days))
                rows = cur.fetchall()
    return {"days": sorted(days), "rows": rows, "n_pairs": int(n_pairs or 0), "n_complete": int(n_complete or 0), "missing": missing}


def shape(rows: list[tuple]) -> list[dict]:
    """Per stock: net, bought, sold, average prices, and (when the query counted them) on how many of the sessions it traded the stock the
    broker was a net buyer: 5 of 5 is a steady accumulation, 1 of 5 one big day."""
    out = []
    for row in rows:
        ticker, bval, sval, bvol, svol = row[:5]
        up, traded = (int(row[5] or 0), int(row[6] or 0)) if len(row) >= 7 else (None, None)
        bval, sval, bvol, svol = (_f(bval) or 0.0), (_f(sval) or 0.0), (_f(bvol) or 0.0), (_f(svol) or 0.0)
        out.append({"ticker": ticker, "net": bval - sval, "buy": bval, "sell": sval,
                    "avg_buy": bval / bvol if bvol > 0 else None, "avg_sell": sval / svol if svol > 0 else None,
                    "days_up": up, "days": traded})
    return out


def _row(r: dict) -> dict:
    days = r.get("days")
    up = r.get("days_up")
    side_days = None if not days else (up if r["net"] > 0 else days - up)          # days on the side of the window's net
    return {"ticker": r["ticker"], "net": fmt.idr(r["net"]), "buy": fmt.idr(r["buy"]).lstrip("+"), "sell": fmt.idr(r["sell"]).lstrip("+"),
            "avg_buy": "n/a" if r["avg_buy"] is None else f"{r['avg_buy']:,.0f}",
            "avg_sell": "n/a" if r["avg_sell"] is None else f"{r['avg_sell']:,.0f}", "cls": fmt.signcls(r["net"]),
            "days": "n/a" if side_days is None else f"{side_days}/{days}",
            "days_title": "" if side_days is None else (f"Net {'buyer' if r['net'] > 0 else 'seller'} on {side_days} of the {days} sessions it traded "
                                                         "this stock in the window"),
            "steady": bool(days and days >= 3 and side_days == days)}


def build_view(raw: dict, brokers: list[dict], broker: str | None, window: int, foreign_only: bool) -> dict:
    brokers = describe(brokers)
    shown = [b for b in brokers if b["foreign"]] if foreign_only else brokers
    if broker and broker not in {b["code"] for b in brokers}:
        broker = None                                           # a code the table has never seen
    items = shape(raw.get("rows") or []) if broker else []
    buys = sorted((r for r in items if r["net"] > 0), key=lambda r: (-r["net"], r["ticker"]))
    sells = sorted((r for r in items if r["net"] < 0), key=lambda r: (r["net"], r["ticker"]))
    days = raw.get("days") or []
    n_pairs, n_complete = raw.get("n_pairs", 0), raw.get("n_complete", 0)
    me = next((b for b in brokers if b["code"] == broker), {})
    return {
        "broker": broker, "broker_name": me.get("name", ""), "broker_note": me.get("note", ""), "window": window, "foreign_only": foreign_only,
        "windows": [{"n": n, "label": label, "on": n == window} for n, label in WINDOWS],
        "brokers": [{"code": b["code"], "label": (f"{b['code']} · {b['name']}" if b["name"] else b["code"]) + (f" ({b['note']})" if b["note"] else ""),
                     "on": b["code"] == broker} for b in shown],
        "n_pairs": n_pairs, "n_complete": n_complete,
        "incomplete": bool(days) and n_complete < COVERAGE_MIN * n_pairs, "partial": COVERAGE_MIN * n_pairs <= n_complete < n_pairs and n_pairs > 0,
        "days": days, "first": days[0] if days else None, "last": days[-1] if days else None,
        "missing": [d.isoformat() for d in raw.get("missing") or []],
        "short": bool(days) and len(days) < window, "n_stocks": len(items),
        "buys": [_row(r) for r in buys[:LIMIT]], "sells": [_row(r) for r in sells[:LIMIT]],
        "n_buys": len(buys), "n_sells": len(sells),
        "total_net": fmt.idr(sum(r["net"] for r in items)) if items else None,
    }
