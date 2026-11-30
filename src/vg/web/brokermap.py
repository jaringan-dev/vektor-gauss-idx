"""Broker map of one session on the stock page: who bought and who sold, by group and by house.

    Group shares   foreign houses / domestic retail houses / local institutions & others, as a share of all buying and of all selling
    Top 5          the five biggest NET buyers and NET sellers, with their average price
    Clean buyers   houses that bought and (almost) did not sell: sell at most CLEAN_TOL of buy
    Clean sellers  the mirror image
    Round-trip     houses on both sides in similar size ("tektokan"): the smaller side at least ROUNDTRIP_MIN of the bigger one, so they
                   moved a lot of stock but changed their position little (day trading, market making, or crossing between accounts)

COMPLETE TABLES ONLY: it reads `broker_flows_full` (every broker that traded, from `vg collect-broker-full`). `broker_flows` keeps the 20
biggest net buyers only and the ladders stop at rank 25, so on those a house that "did not sell" may simply have sold below the cut: a
clean-buyer list built on them would be a guess. Groups are by BROKER HOUSE (the house a trade went through), not by the end client.

Thresholds are written here so they can be argued with. `build` is pure; `load` is SELECT only.
"""

from __future__ import annotations

from datetime import date

CLEAN_TOL = 0.05          # a clean buyer sold at most 5% of what it bought (and the mirror for sellers)
ROUNDTRIP_MIN = 0.80      # round-trip: the smaller side is at least 80% of the bigger side
MATERIAL = 0.01           # every list needs at least 1% of the session's traded value on the side that counts
TOP_N = 5
LIST_MAX = 6
FLOW_TOP = 6              # the flow diagram shows this many net buyers and net sellers; the rest is one "Others" block
BUMN = frozenset({"CC", "NI", "OD", "DX"})    # Mandiri Sekuritas, BNI Sekuritas, BRI Danareksa, Bahana: the state-owned houses
FLOW_GROUPS = (("foreign", "Foreign"), ("bumn", "BUMN"), ("domestic", "Domestic"))
GROUPS = (("foreign", "Foreign houses"), ("retail", "Domestic retail houses"), ("other", "Local institutions & others"))


def _avg(val: float, vol: float | None) -> float | None:
    return val / vol if vol and vol > 0 and val > 0 else None


def _flow(rs: list[tuple], foreign) -> dict | None:
    """Net buyers (left) and net sellers (right) of one session, biggest FLOW_TOP each, the rest merged into "Others".
    Pure. Group: foreign / BUMN / domestic, by broker house."""
    def grp(c: str) -> str:
        return "foreign" if c in foreign else "bumn" if c in BUMN else "domestic"

    def side(items: list[tuple[str, float]]) -> list[dict]:
        items = sorted(((c, v) for c, v in items if v > 0), key=lambda x: -x[1])
        out = [{"code": c, "group": grp(c), "value": v, "n": 1} for c, v in items[:FLOW_TOP]]
        rest = items[FLOW_TOP:]
        if rest:
            out.append({"code": "Others", "group": "mixed", "value": sum(v for _c, v in rest), "n": len(rest)})
        return out

    buyers = side([(r[0], r[1] - r[2]) for r in rs])
    sellers = side([(r[0], r[2] - r[1]) for r in rs])
    if not buyers or not sellers:
        return None
    return {"buyers": buyers, "sellers": sellers}


def build(rows: list[tuple], foreign: frozenset | set, retail: frozenset | set) -> dict | None:
    """`rows`: (broker, buy value, sell value, buy volume, sell volume) for ONE stock and session, every broker that traded.
    None when there is nothing traded."""
    rs = [(c, float(b or 0), float(s or 0), float(bv or 0), float(sv or 0)) for c, b, s, bv, sv in rows]
    tot_b, tot_s = sum(r[1] for r in rs), sum(r[2] for r in rs)
    total = max(tot_b, tot_s)
    if total <= 0:
        return None

    def group(code: str) -> str:
        return "foreign" if code in foreign else "retail" if code in retail else "other"

    shares = []
    for key, label in GROUPS:
        b = sum(r[1] for r in rs if group(r[0]) == key)
        s = sum(r[2] for r in rs if group(r[0]) == key)
        shares.append({"key": key, "label": label, "buy": b / tot_b if tot_b else 0.0, "sell": s / tot_s if tot_s else 0.0,
                       "net": b - s})

    def item(r, value: float) -> dict:
        c, b, s, bv, sv = r
        return {"code": c, "group": group(c), "buy": b, "sell": s, "net": b - s, "value": value,
                "buy_avg": _avg(b, bv), "sell_avg": _avg(s, sv)}

    floor = MATERIAL * total
    nets = sorted(rs, key=lambda r: r[1] - r[2])
    top_buy = [item(r, r[1] - r[2]) for r in reversed(nets) if r[1] - r[2] > 0][:TOP_N]
    top_sell = [item(r, r[2] - r[1]) for r in nets if r[2] - r[1] > 0][:TOP_N]
    clean_buy = sorted((item(r, r[1]) for r in rs if r[1] >= floor and r[2] <= CLEAN_TOL * r[1]), key=lambda x: -x["value"])
    clean_sell = sorted((item(r, r[2]) for r in rs if r[2] >= floor and r[1] <= CLEAN_TOL * r[2]), key=lambda x: -x["value"])
    rt = sorted((item(r, r[1] + r[2]) for r in rs
                 if min(r[1], r[2]) >= floor and min(r[1], r[2]) >= ROUNDTRIP_MIN * max(r[1], r[2])), key=lambda x: -x["value"])
    return {"total": total, "n_brokers": len(rs), "shares": shares, "top_buy": top_buy, "top_sell": top_sell,
            "clean_buy": clean_buy[:LIST_MAX], "clean_sell": clean_sell[:LIST_MAX], "roundtrip": rt[:LIST_MAX],
            "n_clean_buy": len(clean_buy), "n_clean_sell": len(clean_sell), "n_roundtrip": len(rt),
            "flow": _flow(rs, foreign)}


GROUP_SHORT = {"foreign": "F", "retail": "R", "other": "L"}


# Two drawings of the same diagram: "wide" fills a desktop panel (one-line labels), "compact" is for a phone (two-line labels, taller boxes).
FLOW_PAD, FLOW_GAP, FLOW_NODE_W = 10, 8, 12
FLOW_VIEWS = (
    {"name": "wide", "w": 1200, "h": 380, "label_w": 200, "min_h": 16},
    {"name": "compact", "w": 640, "h": 480, "label_w": 112, "min_h": 34},
)


def flow_layout(flow: dict | None, money, total: float, v: dict) -> dict | None:
    """Sankey geometry (SVG units) for `_flow` output in view `v`. Buyers on the left, sellers on the right. A ribbon from buyer i to seller j
    has the width net_i * net_j / sum: net buying is spread over the net sellers in proportion to their size. The feed does not say who
    traded with whom, so this is an ESTIMATE of the pairing, while the node sizes (each house's net) are facts. `money` formats rupiah;
    `total` is the session's traded value, the base of each box's percentage."""
    if not flow:
        return None
    bs, ss = flow["buyers"], flow["sellers"]
    tb, ts = sum(x["value"] for x in bs), sum(x["value"] for x in ss)
    tot = max(tb, ts)
    if tot <= 0:
        return None
    W, H, LW, MIN_H = v["w"], v["h"], v["label_w"], v["min_h"]
    avail = H - 2 * FLOW_PAD - FLOW_GAP * (max(len(bs), len(ss)) - 1)
    # one scale for both sides, small nodes lifted to a readable height, the rest shrunk so the taller side still fits
    scale = avail / tot
    for _ in range(2):
        for side in (bs, ss):
            small = [x for x in side if x["value"] * scale < MIN_H]
            big = sum(x["value"] for x in side) - sum(x["value"] for x in small)
            room = H - 2 * FLOW_PAD - FLOW_GAP * (len(side) - 1) - MIN_H * len(small)
            if big > 0 and small and room > 0:
                scale = min(scale, room / big)
    xl, xr = LW, W - LW - FLOW_NODE_W

    def place(side: list[dict]) -> None:
        total_h = sum(max(MIN_H, x["value"] * scale) for x in side) + FLOW_GAP * (len(side) - 1)
        y = FLOW_PAD + max(0.0, (H - 2 * FLOW_PAD - total_h) / 2)
        for x in side:
            x["h"] = max(MIN_H, x["value"] * scale)
            x["y"], x["cur"] = y, y
            x["value_t"] = money(x["value"])
            x["pct_t"] = f"{x['value'] / total * 100:.1f}%" if total > 0 else ""
            y += x["h"] + FLOW_GAP

    bs = [dict(x) for x in bs]
    ss = [dict(x) for x in ss]
    place(bs)
    place(ss)
    ribbons = []
    for b in bs:
        for s_ in ss:
            f = b["value"] * s_["value"] / tot
            hb, hs = f / b["value"] * b["h"], f / s_["value"] * s_["h"]
            y0, y1 = b["cur"], s_["cur"]
            b["cur"] += hb
            s_["cur"] += hs
            x0, x1 = xl + FLOW_NODE_W, xr
            xm = (x0 + x1) / 2
            d = (f"M{x0:.1f},{y0:.1f} C{xm:.1f},{y0:.1f} {xm:.1f},{y1:.1f} {x1:.1f},{y1:.1f} "
                 f"L{x1:.1f},{y1 + hs:.1f} C{xm:.1f},{y1 + hs:.1f} {xm:.1f},{y0 + hb:.1f} {x0:.1f},{y0 + hb:.1f} Z")
            ribbons.append({"d": d, "group": b["group"], "from": b["code"], "to": s_["code"], "value_t": money(f)})
    for n in (*bs, *ss):
        n.pop("cur", None)
    return {"name": v["name"], "w": W, "h": H, "xl": xl, "xr": xr, "nw": FLOW_NODE_W, "buyers": bs, "sellers": ss, "ribbons": ribbons}


def flow_views(bm: dict, money) -> dict | None:
    """The diagram in every drawing size plus the text shared by them. None when one side has no net trader."""
    views = [flow_layout(bm.get("flow"), money, bm["total"], v) for v in FLOW_VIEWS]
    if not all(views):
        return None
    return {"views": views, "total_t": money(max(sum(x["value"] for x in bm["flow"]["buyers"]), sum(x["value"] for x in bm["flow"]["sellers"]))),
            "traded_t": money(bm["total"]), "top": FLOW_TOP}


def view(bm: dict | None) -> dict | None:
    """`build` output with the text the template prints (rupiah as 24.2B, prices, percentages). Pure."""
    if not bm:
        return None
    from . import fmt

    def money(x: float) -> str:
        return fmt.idr(x).lstrip("+")

    def fmt_item(it: dict) -> dict:
        return {**it, "g": GROUP_SHORT[it["group"]], "net_t": fmt.idr(it["net"]), "value_t": money(it["value"]),
                "buy_t": money(it["buy"]), "sell_t": money(it["sell"]),
                "avg_t": fmt.price(it["buy_avg"] if it["net"] >= 0 else it["sell_avg"]) if (it["buy_avg"] or it["sell_avg"]) else "—"}

    out = {**bm, "total_t": money(bm["total"]), "flow": flow_views(bm, money)}
    out["shares"] = [{**s, "buy_t": f"{s['buy'] * 100:.0f}%", "sell_t": f"{s['sell'] * 100:.0f}%", "net_t": fmt.idr(s["net"]),
                      "net_c": fmt.signcls(s["net"]), "buy_w": round(s["buy"] * 100), "sell_w": round(s["sell"] * 100)}
                     for s in bm["shares"]]
    for k in ("top_buy", "top_sell", "clean_buy", "clean_sell", "roundtrip"):
        out[k] = [fmt_item(i) for i in bm[k]]
    return out


def load(cur, ticker: str) -> tuple[date | None, list[tuple]]:
    """(the newest session with a complete broker table for `ticker`, its rows). SELECT only."""
    cur.execute("SELECT max(session_date) FROM broker_flows_full WHERE ticker = %s", (ticker,))
    day = cur.fetchone()[0]
    if day is None:
        return None, []
    cur.execute("SELECT broker_code, buy_val, sell_val, buy_vol, sell_vol FROM broker_flows_full WHERE ticker = %s AND session_date = %s",
                (ticker, day))
    return day, cur.fetchall()
