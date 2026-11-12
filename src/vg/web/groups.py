"""Business groups screen (`/groups`): which listed stocks belong to a conglomerate, and how the group traded on the newest session.

The membership list is CURATED BY HAND, not official data and not computed: there is no free official source for it. It was read on
2026-11-12 from the public conglomerate map of Sectors.app (only the stock codes, 8 groups, not their descriptions or ownership tables).
"Affiliated" includes minority stakes, so one stock can sit in more than one group (for example HEAL in Astra and Djarum). A group not in
this list is not a statement that it does not exist. Extending the list is an edit of `GROUPS` below, nothing else.

Per group the page shows what our own price data says for the newest session: market value (close x listed shares), traded value and the
market-value-weighted one-day change. Nothing here is a forecast or a signal.

`load()` is the only part that touches the database (SELECT only); everything else is pure and unit-tested.
"""

from __future__ import annotations

from datetime import date

from . import fmt

CURATED_ON = date(2026, 11, 12)
SOURCE_NOTE = "Sectors.app conglomerate map, read 2026-11-12 (stock codes only), curated by hand"

# key -> (display name, member codes). Order of members is the order on the source page, not a ranking.
GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "astra": ("Astra", ("ASII", "UNTR", "AALI", "AUTO", "ASGR", "HEAL", "HERO", "ACST", "ARKO")),
    "salim": ("Salim", ("INDF", "ICBP", "SIMP", "LSIP", "IMAS", "PANI", "AMMN", "EMTK", "MEDC", "BRMS", "BUMI", "DEWA", "INET", "DCII", "MEGA",
                        "JECC", "UNIC", "BINA", "IMJS", "FAST")),
    "sinarmas": ("Sinarmas", ("DSSA", "SMAR", "INKP", "TKIM", "BSDE", "DMAS", "DUTI", "SMMA", "SMDM", "GEMS", "LIFE", "PLIN", "BSIM", "EXCL", "PYFA")),
    "lippo": ("Lippo", ("LPKR", "LPCK", "LPPF", "SILO", "MLPL", "MLPT", "LPPS", "LPLI", "LPGI", "GMTD", "NOBU", "LPIN", "MPPA", "KBLV")),
    "bakrie": ("Bakrie", ("BUMI", "BRMS", "ENRG", "DEWA", "ELTY", "UNSP", "VKTR", "BTEL", "BNBR", "VIVA", "MDIA")),
    "djarum": ("Djarum", ("BBCA", "TOWR", "BELI", "SSIA", "ARKO", "DATA", "HEAL", "IBST", "SUPR", "RANC")),
    "barito": ("Barito", ("BREN", "TPIA", "BRPT", "CUAN", "CDIA", "PTRO", "RATU", "SSIA")),
    "mnc": ("MNC", ("MNCN", "BMTR", "BHIT", "BCAP", "KPIG", "MSIN", "IPTV", "IATA", "BABP")),
}
SORTS = ("value", "mcap", "chg", "n", "name")
SORT_LABEL = {"name": "Group", "n": "Stocks", "mcap": "Market value", "value": "Traded value", "chg": "1-day change"}


def groups_of(code: str) -> list[str]:
    """Keys of every curated group a stock belongs to (a stock can be in more than one)."""
    return [k for k, (_n, members) in GROUPS.items() if code in members]


def all_codes() -> list[str]:
    return sorted({c for _n, members in GROUPS.values() for c in members})


def load() -> dict:
    """Newest session and, for every curated code, its name and that session's bar (SELECT only)."""
    from ..db import connect

    codes = all_codes()
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session_date) FROM price_bars")
        latest = cur.fetchone()[0]
        if latest is None:
            return {"session": None, "bars": {}, "names": {}}
        cur.execute("SELECT ticker, close, prev, value, listed_shares FROM price_bars WHERE session_date = %s AND ticker = ANY(%s)", (latest, codes))
        bars = {t: (c, p, v, s) for t, c, p, v, s in cur.fetchall()}
        cur.execute("SELECT ticker, name FROM tickers WHERE ticker = ANY(%s)", (codes,))
        names = dict(cur.fetchall())
    return {"session": latest, "bars": bars, "names": names}


def clean(params: dict) -> dict:
    group = str(params.get("group", "")).strip().lower()
    sort = str(params.get("sort", "")).strip().lower()
    return {"group": group if group in GROUPS else "", "sort": sort if sort in SORTS else "value"}


def _f(v) -> float | None:
    return None if v is None else float(v)


def stock_row(code: str, raw: dict) -> dict:
    """One member: price, one-day change, market value and traded value. A stock with no bar that session has every figure None."""
    bar = raw["bars"].get(code)
    row = {"code": code, "name": raw["names"].get(code) or "", "has_bar": bar is not None, "close": None, "chg": None, "mcap": None, "value": None,
           "groups": [GROUPS[k][0] for k in groups_of(code)]}
    if bar is None:
        return row
    close, prev, value, shares = (_f(x) for x in bar)
    row["close"] = close
    row["chg"] = (close / prev - 1.0) if close and prev else None
    row["mcap"] = close * shares if close and shares and close > 0 and shares > 0 else None
    row["value"] = value
    return row


def group_summary(key: str, raw: dict) -> dict:
    """Group totals. The one-day change is weighted by market value over the members that have both a change and a market value; the
    page says how many members that covers. Market values of stocks shared with another group are NOT removed (stated on the page)."""
    name, members = GROUPS[key]
    rows = [stock_row(c, raw) for c in members]
    with_chg = [r for r in rows if r["chg"] is not None and r["mcap"]]
    w = sum(r["mcap"] for r in with_chg)
    chg = sum(r["chg"] * r["mcap"] for r in with_chg) / w if w else None
    best = max((r for r in rows if r["chg"] is not None), key=lambda r: r["chg"], default=None)
    worst = min((r for r in rows if r["chg"] is not None), key=lambda r: r["chg"], default=None)
    return {"key": key, "name": name, "n": len(rows), "n_bar": sum(1 for r in rows if r["has_bar"]), "n_chg": len(with_chg), "rows": rows,
            "mcap": sum(r["mcap"] or 0.0 for r in rows) or None, "value": sum(r["value"] or 0.0 for r in rows) or None, "chg": chg,
            "best": best, "worst": worst}


def href(**q) -> str:
    q = {k: v for k, v in q.items() if v not in ("", None) and not (k == "sort" and v == "value")}
    from urllib.parse import urlencode
    return "?" + urlencode(q) if q else "?"


def build_view(raw: dict, p: dict) -> dict:
    if raw["session"] is None:
        return {"empty": True}
    summaries = [group_summary(k, raw) for k in GROUPS]
    key = {"name": lambda s: s["name"].lower(), "n": lambda s: -s["n"], "mcap": lambda s: -(s["mcap"] or 0), "value": lambda s: -(s["value"] or 0),
           "chg": lambda s: (s["chg"] is None, -(s["chg"] or 0))}[p["sort"]]
    summaries.sort(key=key)
    for s in summaries:
        s["mcap_t"] = fmt.idr(s["mcap"]).lstrip("+") if s["mcap"] else "n/a"
        s["value_t"] = fmt.idr(s["value"]).lstrip("+") if s["value"] else "n/a"
        s["chg_c"] = fmt.cell(s["chg"])
        s["href"] = href(group=s["key"])
        for r in s["rows"]:
            r["chg_c"] = fmt.cell(r["chg"])
            r["mcap_t"] = fmt.idr(r["mcap"]).lstrip("+") if r["mcap"] else "n/a"
            r["value_t"] = fmt.idr(r["value"]).lstrip("+") if r["value"] else "n/a"
            r["price_t"] = fmt.price(r["close"]) if r["close"] is not None else "n/a"
            r["others"] = [g for g in r["groups"] if g != s["name"]]
        s["rows"].sort(key=lambda r: -(r["mcap"] or 0))
    heads = [{"key": k, "label": SORT_LABEL[k], "href": href(sort=k), "on": p["sort"] == k} for k in ("name", "n", "mcap", "value", "chg")]
    detail = next((s for s in summaries if s["key"] == p["group"]), None)
    return {"empty": False, "session": raw["session"], "summaries": summaries, "heads": heads, "detail": detail, "sort_label": SORT_LABEL[p["sort"]],
            "all_href": href(sort=p["sort"]), "n_stocks": len(all_codes()), "curated_on": CURATED_ON, "source_note": SOURCE_NOTE}
