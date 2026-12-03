"""Indices screen (`/indices`): every IDX index we collect, grouped, with its level and its 1-day / 1-week / 1-month / year-to-date change,
and a price history for one index.

The data is `index_bars` (the exchange's daily index summary, `vg collect-index`). Changes are computed here from the index's own
closes (1 week = 5 sessions back, 1 month = 21 sessions back, year to date = the last close of the previous year), never taken on
trust. An index whose last bar is older than the newest session is flagged "stopped" (the old JCI sector indices end in 2021): it is
listed separately and never shown as if it were live. Index CONSTITUENTS are not in our data and are not shown.

`load()` is the only part that touches the database (SELECT only); everything else is pure and unit-tested.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urlencode

from . import charts, fmt

# Display groups, in page order. Codes are the exact `index_code` values in `index_bars`; a live code that is in none of them is
# shown under "Other" so nothing is ever lost when the exchange adds an index.
GROUPS: list[tuple[str, str, tuple[str, ...]]] = [
    ("market", "Market", ("COMPOSITE",)),
    ("blue", "Liquid and blue-chip", ("LQ45", "IDX30", "IDX80", "KOMPAS100", "BISNIS-27", "IDXLQ45LCL", "MNC36", "INFOBANK15", "Investor33",
                                       "PEFINDO25", "SMinfra18", "IDXBUMN20", "IDXMESBUMN", "PRIMBANK10", "IDXSMC-LIQ", "IDXSMC-COM")),
    ("sector", "Sectors (IDX-IC)", ("IDXENERGY", "IDXBASIC", "IDXINDUST", "IDXNONCYC", "IDXCYCLIC", "IDXHEALTH", "IDXFINANCE", "IDXPROPERT",
                                    "IDXTECHNO", "IDXINFRA", "IDXTRANS")),
    ("factor", "Style and theme", ("IDXG30", "IDXV30", "IDXQ30", "IDXHIDIV20", "IDXVESTA28", "IDXCMDTY20", "ECONOMIC30", "IDXSHAGROW", "I-GRADE")),
    ("esg", "ESG", ("SRI-KEHATI", "ESGQKEHATI", "ESGSKEHATI", "IDXESGL")),
    ("sharia", "Sharia", ("ISSI", "JII", "JII70")),
    ("board", "Listing boards", ("MBX", "DBX", "ABX")),
]
GROUP_KEYS = tuple(g[0] for g in GROUPS) + ("other",)
GROUP_LABEL = {g[0]: g[1] for g in GROUPS} | {"other": "Other"}
CODE_GROUP = {c: g[0] for g in GROUPS for c in g[2]}
# Plain names, only where the meaning is certain; any other index is shown by its code alone.
NAMES = {
    "COMPOSITE": "Jakarta Composite Index (IHSG)", "LQ45": "45 most liquid stocks", "IDX30": "30 most liquid stocks", "IDX80": "80 liquid stocks",
    "KOMPAS100": "100 liquid, large stocks (Kompas)", "BISNIS-27": "27 stocks (Bisnis Indonesia)", "IDXHIDIV20": "20 high-dividend stocks",
    "IDXBUMN20": "20 state-owned companies", "JII": "Jakarta Islamic Index (30)", "JII70": "Jakarta Islamic Index 70", "ISSI": "Indonesia Sharia Stock Index",
    "SRI-KEHATI": "SRI-KEHATI (sustainable and responsible)", "IDXG30": "IDX Growth 30", "IDXV30": "IDX Value 30", "IDXQ30": "IDX Quality 30",
    "IDXENERGY": "Energy", "IDXBASIC": "Basic Materials", "IDXINDUST": "Industrials", "IDXNONCYC": "Consumer Non-Cyclicals",
    "IDXCYCLIC": "Consumer Cyclicals", "IDXHEALTH": "Healthcare", "IDXFINANCE": "Financials", "IDXPROPERT": "Properties & Real Estate",
    "IDXTECHNO": "Technology", "IDXINFRA": "Infrastructures", "IDXTRANS": "Transportation & Logistics", "ECONOMIC30": "Cyclical Economy 30",
    "INFOBANK15": "15 largest banks", "MNC36": "36 stocks (MNC)", "PEFINDO25": "25 stocks (Pefindo)", "IDXVESTA28": "28 stocks (Vesta)",
    # Added 3 Dec 2026 (the audit found 16 codes without a name). IDXCMDTY20 stays a bare code: its exact meaning is not confirmed.
    "IDXLQ45LCL": "LQ45 Low Carbon Leaders", "Investor33": "33 stocks (Investor magazine)", "SMinfra18": "18 infrastructure stocks (SMI)",
    "IDXMESBUMN": "Sharia state-owned stocks (IDX-MES BUMN)", "PRIMBANK10": "10 large, liquid banks", "IDXSMC-LIQ": "Small and mid caps, liquid",
    "IDXSMC-COM": "Small and mid caps, composite", "IDXSHAGROW": "IDX Sharia Growth", "I-GRADE": "Investment-grade issuers (IDX-Pefindo)",
    "ESGQKEHATI": "ESG Quality 45 (KEHATI)", "ESGSKEHATI": "ESG Sector Leaders (KEHATI)", "IDXESGL": "IDX ESG Leaders",
    "MBX": "Main board", "DBX": "Development board", "ABX": "Acceleration board",
}
SORTS = ("default", "code", "last", "d1", "w1", "m1", "ytd", "value")
SORT_LABEL = {"code": "Index", "last": "Last", "d1": "1 day", "w1": "1 week", "m1": "1 month", "ytd": "Year to date", "value": "Traded value"}
RANGES = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366, "3Y": 1096, "All": 20000}
RANGE_DEFAULT = "1Y"
W_SESSIONS, M_SESSIONS = 5, 21
_CODE = re.compile(r"^[A-Za-z0-9-]{2,12}$")


def group_of(code: str) -> str:
    return CODE_GROUP.get(code, "other")


def load(code: str, hist_days: int) -> dict:
    """The newest session date, the recent closes of every index (enough for year to date), and one index's history (SELECT only)."""
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM index_bars")
        latest = cur.fetchone()[0]
        if latest is None:
            return {"latest": None, "rows": [], "hist": []}
        since = date(latest.year - 1, 12, 1)
        cur.execute("SELECT index_code, session_date, close, value, num_stock FROM index_bars WHERE session_date >= %s AND close > 0 "
                    "ORDER BY index_code, session_date", (since,))
        rows = cur.fetchall()
        hist, hist_all = [], []
        if code:
            cur.execute("SELECT session_date, close FROM index_bars WHERE index_code = %s AND close > 0 ORDER BY session_date", (code,))
            hist_all = cur.fetchall()                                    # the interactive chart switches range in the browser, so it gets it all
            cutoff = latest - timedelta(days=hist_days)
            hist = [r for r in hist_all if r[0] >= cutoff]               # the SVG fallback and the summary: the chosen range
    return {"latest": latest, "rows": rows, "hist": hist, "hist_all": hist_all}


def clean(params: dict) -> dict:
    group = str(params.get("group", "")).strip().lower()
    sort = str(params.get("sort", "")).strip().lower()
    code = str(params.get("code", "")).strip()
    rng = str(params.get("range", "")).strip()
    return {"group": group if group in GROUP_KEYS else "all", "sort": sort if sort in SORTS else "default",
            "code": code if _CODE.match(code) else "", "range": rng if rng in RANGES else RANGE_DEFAULT}


def _chg(a: float | None, b: float | None) -> float | None:
    return (a / b - 1.0) if a is not None and b else None


def table_rows(raw: dict) -> list[dict]:
    """One row per index: last close, the four changes, traded value, number of stocks, group and whether it has stopped."""
    latest = raw["latest"]
    by: dict[str, list[tuple[date, float, float | None, float | None]]] = {}
    for code, d, close, value, n in raw["rows"]:
        by.setdefault(code, []).append((d, float(close), float(value) if value is not None else None, float(n) if n is not None else None))
    out = []
    for code, s in by.items():
        d, last, value, n = s[-1]
        closes = [x[1] for x in s]
        prev_year = [x[1] for x in s if x[0].year < d.year]
        out.append({"code": code, "name": NAMES.get(code, ""), "group": group_of(code), "date": d, "last": last, "value": value,
                    "n": int(n) if n else None, "stopped": latest is not None and d < latest,
                    "d1": _chg(last, closes[-2]) if len(closes) > 1 else None,
                    "w1": _chg(last, closes[-1 - W_SESSIONS]) if len(closes) > W_SESSIONS else None,
                    "m1": _chg(last, closes[-1 - M_SESSIONS]) if len(closes) > M_SESSIONS else None,
                    "ytd": _chg(last, prev_year[-1]) if prev_year else None})
    return out


def _order(rows: list[dict], sort: str) -> list[dict]:
    if sort == "default":
        pos = {c: i for g in GROUPS for i, c in enumerate(g[2])}
        gi = {g[0]: i for i, g in enumerate(GROUPS)} | {"other": len(GROUPS)}
        return sorted(rows, key=lambda r: (gi[r["group"]], pos.get(r["code"], 999), r["code"]))
    if sort == "code":
        return sorted(rows, key=lambda r: r["code"].lower())
    return sorted(rows, key=lambda r: (r[sort] is None, -(r[sort] or 0)))      # biggest first; a missing value always last


def href(p: dict, **over) -> str:
    q = {**p, **over}
    q = {k: v for k, v in q.items() if v not in ("", None, "all", "default") and not (k == "range" and v == RANGE_DEFAULT)}
    return "?" + urlencode(q) if q else "?"


def build_view(raw: dict, p: dict) -> dict:
    if raw["latest"] is None:
        return {"empty": True}
    rows = table_rows(raw)
    live = [r for r in rows if not r["stopped"]]
    stopped = sorted((r for r in rows if r["stopped"]), key=lambda r: r["code"])
    shown = [r for r in live if p["group"] in ("all", r["group"])]
    shown = _order(shown, p["sort"])
    for r in shown + stopped:
        r["cells"] = {k: fmt.cell(r[k]) for k in ("d1", "w1", "m1", "ytd")}
        r["value_t"] = fmt.idr(r["value"]).lstrip("+") if r["value"] else "n/a"
        r["href"] = href(p, code=r["code"])
    counts = {g: sum(1 for r in live if r["group"] == g) for g in GROUP_KEYS}
    chips = [{"label": f"All ({len(live)})", "href": href(p, group="all"), "on": p["group"] == "all"}] + [
        {"label": f"{GROUP_LABEL[g]} ({counts[g]})", "href": href(p, group=g), "on": p["group"] == g} for g in GROUP_KEYS if counts[g]]
    heads = [{"key": k, "label": SORT_LABEL[k], "href": href(p, sort=k), "on": p["sort"] == k} for k in SORT_LABEL]
    detail = _detail(raw, p, {r["code"]: r for r in rows})
    ranges = [{"label": k, "href": href(p, range=k), "on": p["range"] == k} for k in RANGES]
    comp = next((r for r in live if r["code"] == "COMPOSITE"), None)
    return {"empty": False, "latest": raw["latest"], "rows": shown, "stopped": stopped, "chips": chips, "heads": heads, "detail": detail,
            "ranges": ranges, "close_href": href(p, code=""), "n_live": len(live), "comp": comp, "sort_label": SORT_LABEL.get(p["sort"], "market group, then index")}


def _detail(raw: dict, p: dict, by_code: dict[str, dict]) -> dict | None:
    code = p["code"]
    if not code:
        return None
    row = by_code.get(code)
    hist = [(d, float(c)) for d, c in raw["hist"]]
    if row is None or len(hist) < 2:
        return {"code": code, "missing": True}
    days, closes = [d for d, _c in hist], [c for _d, c in hist]
    chart = charts.index_line(days, closes, uid="idx")
    chart_m = charts.index_line(days, closes, width=charts.W_MOBILE, height=220, uid="idx-m", tips=False)
    span = _chg(closes[-1], closes[0])
    full = [(d, float(c)) for d, c in raw.get("hist_all") or []] or hist
    lwc = {"code": code, "points": [{"time": d.isoformat(), "value": c} for d, c in full], "ranges": [[k, n] for k, n in RANGES.items()], "range": p["range"]}   # a list: tojson sorts dict keys
    return {"lwc": lwc, "code": code, "missing": False, "name": row["name"], "group": GROUP_LABEL[row["group"]], "row": row, "chart": chart, "chart_m": chart_m,
            "start": days[0], "end": days[-1], "span": fmt.cell(span), "hi": max(closes), "lo": min(closes), "n": len(closes)}
