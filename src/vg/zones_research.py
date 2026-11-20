"""Do the stock page's price zones pay costs? (`vg research-zones`; rules frozen in PRAREGISTRASI-UJI-ZONA-DRAF.md, commit f029b5a)

The rule, per liquid stock-day t (all from stored rows, no feed call): levels from the stock's OWN past windows that were already finished at
the close of t (`zones_check.levels_at`: stop = level "low 20%", target = level "high 25%", no tick rounding); entry = VWAP of session t+1;
replay of the next H bars with `risk_eval.trace` (gap at the open exits at the open, stop first on a tie); time exit at the last close;
net = exit / entry - 1 - 1.7%. The question is whether trades taken at or under the "cost band" (the biggest buyers' average price and the
regular-board VWAP of the last 10 sessions, vg.zones) beat the trades taken above it: D = mean(net, IN) - mean(net, OUT), paired block
bootstrap by day, development 2023-2025 / out of sample 2026. "Layak" additionally needs the IN arm's own net to clear +0.5% in development.

Implementation notes, so the frozen text and the code can be compared (none changes a rule):
  * `per[tag] = {"fac": daily sums of the net return, "cost": zeros, "n": daily counts}` so `smc_research.diff_report` (paired bootstrap by
    day, dev / oos / full windows with the embargo) is reused as it is.
  * The ladder is read as the top 10 buyers per day (SQL rank <= 10): enough for the top 3 / 5 / 10 variants.
  * Rights / share-count ex-dates are mapped to the stock's own bar index (first bar on or after the ex-date).
  * `bpi5` quintile is taken per day among the liquid stock-days that have a `bpi5` (at least 5 that day).
  * "Effective blocks" (the MIN_EFF_BLOCKS gate) are days with trades divided by the bootstrap block, which is the horizon (10; 5 for S4);
    the frozen text said "divided by 5". The block that is used is the stricter one; this is noted in the result write-up.
"""

from __future__ import annotations

from bisect import bisect_left
from datetime import date

from . import research, risk_eval, smc_research, zones, zones_check
from .outcomes2 import entry_vwap
from .risk_eval import Bar, entry_and_path, trace

RULES_COMMIT = "f029b5a"
RULES_FILE = "PRAREGISTRASI-UJI-ZONA-DRAF.md"
SNAPSHOT_NAME = "zones_edge_research_v1"
FORWARD_SINCE = date(2026, 1, 2)
DATA_FROM = date(2023, 1, 2)
COST = risk_eval.ROUND_TRIP_COST
H_PRIMARY, H_SHORT = 10, 5
PAIRS = {"P": (0.20, 0.25), "A": (0.10, 0.50), "B": (0.10, 0.25), "C": (0.20, 0.50)}     # (low touch share, high touch share); P = frozen primary
LIQUID_DAYS = 20
RIGHTS_BACK = 20
BAND_SESSIONS = 10
MIN_BAND_DAYS = 5
LADDER_TOP = 10
TOP_VARIANTS = (3, 5, 10)
BPI_MIN_PER_DAY = 5
BPI_TOP_Q = 0.80


# ---------------------------------------------------------------------------------------
# Pure pieces
# ---------------------------------------------------------------------------------------

def liquid_flags(values: list) -> list[bool]:
    """Per index: the mean traded value of the LIQUID_DAYS sessions before it (itself not included) is >= research.LIQUID_VALUE_IDR."""
    out = []
    for i in range(len(values)):
        win = values[i - LIQUID_DAYS:i] if i >= LIQUID_DAYS else None
        out.append(bool(win) and all(v is not None for v in win) and sum(float(v) for v in win) / LIQUID_DAYS >= research.LIQUID_VALUE_IDR)
    return out


def rights_near(ex_idx: list[int], lo: int, hi: int) -> bool:
    """True when a rights / share-count ex-date (as a bar index) lies in [lo, hi]."""
    k = bisect_left(ex_idx, lo)
    return k < len(ex_idx) and ex_idx[k] <= hi


def masked_excursions(rows: list, horizon: int, ex_idx: list[int]) -> list:
    """`zones_check.excursions` with every window j whose [j, j + horizon] holds a rights / share-count ex-date set to None."""
    exc = zones_check.excursions(rows, horizon)
    if not ex_idx:
        return exc
    return [None if (e is not None and rights_near(ex_idx, j, j + horizon)) else e for j, e in enumerate(exc)]


def cost_window(by_day: dict, factors: dict, dates: list, top_n: int) -> float | None:
    """Same figure as `zones.broker_cost` for the top `top_n` buyers over the given sessions, from a ladder grouped by day
    ({date: [(broker, val, vol, avg_price)]}); None when fewer than MIN_BAND_DAYS of the sessions have a ladder."""
    num = den = 0.0
    used = 0
    for d in dates:
        top = sorted((r for r in by_day.get(d, ()) if r[1] and r[3] and float(r[1]) > 0 and float(r[3]) > 0), key=lambda r: float(r[1]), reverse=True)[:top_n]
        if not top:
            continue
        f = float(factors.get(d) or 1)
        for _b, val, _vol, avg in top:
            num += float(val)
            den += float(val) / (float(avg) * f)
        used += 1
    if used < MIN_BAND_DAYS or den <= 0:
        return None
    return num / den


def ticker_events(td: dict) -> list[dict]:
    """The frozen rule on one stock. `td`: dates, bars (adjusted Bar list), vwap (adjusted VWAP or None per bar), value, days (the
    `zones.regular_vwap` tuples, aligned), ladder (by day), bpi5 (by day), ex_idx (rights / share-count ex-dates as bar indices, sorted).
    One record per liquid stock-day from DATA_FROM that has a valid entry: gross returns per (horizon, pair), the hold return, band flags."""
    dates, bars = td["dates"], td["bars"]
    rows = list(zip(dates, bars))
    ex_idx = td.get("ex_idx") or []
    liquid = liquid_flags(td["value"])
    horizons = (H_PRIMARY, H_SHORT)
    exc = {h: masked_excursions(rows, h, ex_idx) for h in horizons}
    factors = {d[0]: d[5] for d in td["days"]}
    out = []
    for t in range(len(rows)):
        if dates[t] < DATA_FROM or not liquid[t]:
            continue
        rec = {"date": dates[t], "ticker": td.get("ticker"), "gross": {}, "hold": {}, "band": None, "bpi5": (td.get("bpi5") or {}).get(dates[t])}
        close = bars[t].c
        window_dates = dates[max(0, t - BAND_SESSIONS + 1):t + 1]
        vw = zones.regular_vwap(td["days"][max(0, t - BAND_SESSIONS + 1):t + 1], BAND_SESSIONS)
        costs = {n: cost_window(td["ladder"], factors, window_dates, n) for n in TOP_VARIANTS}
        if vw is not None and costs[5] is not None:
            lo, hi = min(costs[5], vw), max(costs[5], vw)
            rec["band"] = {
                "in": close <= hi, "below": close < lo,
                "in3": costs[3] is not None and close <= max(costs[3], vw), "in10": costs[10] is not None and close <= max(costs[10], vw),
                "in_cost": close <= costs[5]}
        for h in horizons:
            if rights_near(ex_idx, t - RIGHTS_BACK, t + h + 1):
                continue
            got = entry_and_path(rows, td["vwap"], t, "vwap", h)
            lv = zones_check.levels_at(exc[h], t, h)
            if got is None or lv is None:
                continue
            entry, _j, path = got
            rec["hold"][h] = path[h - 1].c / entry - 1
            for name, (ql, qh) in PAIRS.items():
                stop, target = close * (1 + lv[("low", ql)]), close * (1 + lv[("high", qh)])
                if entry <= stop or entry >= target:
                    continue
                tr = trace(entry, stop, target, path)
                rec["gross"][(h, name)] = tr.price / entry - 1
        if rec["hold"]:
            out.append(rec)
    return out


# ---------------------------------------------------------------------------------------
# Aggregation: daily sums by arm, ready for smc_research.diff_report
# ---------------------------------------------------------------------------------------

def bpi_cutoffs(records: list[dict]) -> dict:
    """{day: the BPI_TOP_Q quantile of that day's bpi5 among the day's records}, only for days with >= BPI_MIN_PER_DAY values."""
    by_day: dict = {}
    for r in records:
        if r["bpi5"] is not None:
            by_day.setdefault(r["date"], []).append(float(r["bpi5"]))
    return {d: research.percentile(sorted(v), BPI_TOP_Q) for d, v in by_day.items() if len(v) >= BPI_MIN_PER_DAY}


def aggregate(records: list[dict], cost: float = COST) -> tuple[list[date], dict]:
    """(days, per): per[tag] = {"fac": daily sums of net, "cost": zeros, "n": daily counts}. Tags: `R{H}{pair}|{arm}` (the rule) and `H{H}|{arm}` (hold)."""
    days = sorted({r["date"] for r in records})
    idx = {d: i for i, d in enumerate(days)}
    per: dict = {}

    def add(tag: str, d: date, x: float) -> None:
        a = per.get(tag)
        if a is None:
            a = per[tag] = {"fac": [0.0] * len(days), "cost": [0.0] * len(days), "n": [0.0] * len(days)}
        i = idx[d]
        a["fac"][i] += x
        a["n"][i] += 1

    cut = bpi_cutoffs(records)
    for r in records:
        d, band = r["date"], r["band"]
        top = None if (r["bpi5"] is None or d not in cut) else float(r["bpi5"]) >= cut[d]
        for h, g in r["hold"].items():
            net = g - cost
            add(f"H{h}|ALL", d, net)
            if band:
                add(f"H{h}|{'IN' if band['in'] else 'OUT'}", d, net)
        for (h, name), g in r["gross"].items():
            net = g - cost
            base = f"R{h}{name}"
            add(f"{base}|ALL", d, net)
            if not band:
                continue
            add(f"{base}|{'IN' if band['in'] else 'OUT'}", d, net)
            if band["in"]:
                add(f"{base}|IN-{'BELOW' if band['below'] else 'INSIDE'}", d, net)
                if top is not None:
                    add(f"{base}|IN-{'BPITOP' if top else 'BPIREST'}", d, net)
            if h == H_PRIMARY and name == "P":
                for key, tag in (("in3", "top3"), ("in10", "top10"), ("in_cost", "costonly")):
                    add(f"{base}|{'IN' if band[key] else 'OUT'}-{tag}", d, net)
    return days, per


# ---------------------------------------------------------------------------------------
# Verdict and report
# ---------------------------------------------------------------------------------------

def primary_verdict(rep: dict | None) -> dict:
    """The frozen decision rule (same structure as the SMC one): the cost band separates outcomes / is worth discussing as a rule."""
    v = smc_research.primary_verdict(rep)
    return {"band_separates_outcomes": v["flow_adds_information"], "worth_discussing_as_rule": v["worth_discussing_as_signal"], "reasons": v["reasons"]}


def build_report(days: list[date], per: dict, *, reps: int = research.REPS, sensitivity: bool = False, cost: float = COST) -> dict:
    blk = H_PRIMARY
    emb = research.EMBARGO

    def diff(a: str, b: str, block: int = blk) -> dict | None:
        return smc_research.diff_report(days, per, a, b, forward_since=FORWARD_SINCE, embargo=emb, block=block, reps=reps)

    primary = diff("R10P|IN", "R10P|OUT")
    sec_defs = {
        "S1 rule vs hold, all trades": diff("R10P|ALL", "H10|ALL"),
        "S2 hold only: in band vs above": diff("H10|IN", "H10|OUT"),
        "S3 below the band vs inside it": diff("R10P|IN-BELOW", "R10P|IN-INSIDE"),
        "S4 primary pair, 5 sessions": diff("R5P|IN", "R5P|OUT", block=H_SHORT),
        "S5 in band: BPI5 top quintile vs rest": diff("R10P|IN-BPITOP", "R10P|IN-BPIREST"),
    }
    rows = [{"name": n, "full": (rep or {}).get("full"), "dev": (rep or {}).get("dev"), "oos": (rep or {}).get("oos")} for n, rep in sec_defs.items()]
    qs = research.bh_qvalues([((r["full"] or {}).get("d") or {}).get("p") for r in rows])
    for r, q in zip(rows, qs):
        r["q"] = q
    result = {"rules": {"file": RULES_FILE, "commit": RULES_COMMIT}, "window": [days[0].isoformat(), days[-1].isoformat()] if days else None,
              "forward_since": FORWARD_SINCE.isoformat(), "cost": cost, "primary": {"report": primary, "verdict": primary_verdict(primary)},
              "secondary": rows, "arms": {t: int(sum(a["n"])) for t, a in sorted(per.items())}}
    if sensitivity:
        sens = {}
        for name, (a, b) in {"pair stop q10 / target q50": ("R10A|IN", "R10A|OUT"), "pair stop q10 / target q25": ("R10B|IN", "R10B|OUT"),
                             "pair stop q20 / target q50": ("R10C|IN", "R10C|OUT"), "top 3 buyers": ("R10P|IN-top3", "R10P|OUT-top3"),
                             "top 10 buyers": ("R10P|IN-top10", "R10P|OUT-top10"), "band = cost only": ("R10P|IN-costonly", "R10P|OUT-costonly")}.items():
            sens[name] = diff(a, b)
        result["sensitivity"] = sens
    return result


def run(reps: int = research.REPS, *, sensitivity: bool = False, max_tickers: int | None = None, cost: float = COST) -> dict:
    """Reads stored rows only, batch of stocks by batch of stocks (memory is bounded by one batch plus the compact records)."""
    from .db import connect

    records: list[dict] = []
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT ticker FROM price_bars GROUP BY ticker HAVING count(*) >= %s ORDER BY ticker", (zones.MIN_WINDOWS + 2 * H_PRIMARY,))
        tickers = [r[0] for r in cur.fetchall()][:max_tickers]
        for i in range(0, len(tickers), zones_check.BATCH_TICKERS):
            batch = tickers[i:i + zones_check.BATCH_TICKERS]
            cur.execute(
                "SELECT b.ticker, b.session_date, b.open, b.high, b.low, b.close, b.value, b.volume, b.nonreg_value, b.nonreg_volume, "
                "COALESCE(a.split_factor, 1), b.prev FROM price_bars b LEFT JOIN price_adj a USING (session_date, ticker) "
                "WHERE b.ticker = ANY(%s) AND b.close > 0 AND b.high > 0 AND b.low > 0 ORDER BY b.ticker, b.session_date", (batch,))
            raw: dict[str, list] = {}
            for row in cur.fetchall():
                raw.setdefault(row[0], []).append(row[1:])
            cur.execute(
                "SELECT ticker, session_date, broker_code, val, vol, avg_price FROM broker_levels WHERE ticker = ANY(%s) AND side = 'B' "
                "AND rank <= %s AND session_date >= %s", (batch, LADDER_TOP, DATA_FROM.replace(year=DATA_FROM.year - 1)))
            ladder: dict[str, dict] = {}
            for tk, d, bk, val, vol, avg in cur.fetchall():
                ladder.setdefault(tk, {}).setdefault(d, []).append((bk, val, vol, avg))
            cur.execute("SELECT ticker, session_date, bpi5 FROM signal_components WHERE ticker = ANY(%s) AND bpi5 IS NOT NULL AND session_date >= %s",
                        (batch, DATA_FROM))
            bpi: dict[str, dict] = {}
            for tk, d, v in cur.fetchall():
                bpi.setdefault(tk, {})[d] = float(v)
            cur.execute("SELECT ticker, ex_date FROM corp_actions WHERE ticker = ANY(%s) AND type IN ('rights', 'share_count_change') "
                        "AND ex_date IS NOT NULL", (batch,))
            exd: dict[str, list] = {}
            for tk, d in cur.fetchall():
                exd.setdefault(tk, []).append(d)
            for tk, rws in raw.items():
                dates = [r[0] for r in rws]
                f = [float(r[9]) for r in rws]
                bars = [Bar(float(r[1]) * fi if r[1] else None, float(r[2]) * fi, float(r[3]) * fi, float(r[4]) * fi) for r, fi in zip(rws, f)]
                vwap = []
                for r, fi in zip(rws, f):
                    # same entry rule as outcomes2, incl. no entry on a session locked limit-up (raw prices, before the split factor)
                    v = entry_vwap(float(r[5]) if r[5] is not None else None, float(r[6]) if r[6] is not None else None, float(r[3]), float(r[2]),
                                   prev=float(r[10]) if r[10] else None, close=float(r[4]))
                    vwap.append(None if v is None else v * fi)
                days = [(r[0], r[5], r[6], r[7], r[8], r[9]) for r in rws]
                ex_idx = sorted({bisect_left(dates, d) for d in exd.get(tk, []) if bisect_left(dates, d) < len(dates)})
                recs = ticker_events({"ticker": tk, "dates": dates, "bars": bars, "vwap": vwap, "value": [r[5] for r in rws], "days": days,
                                      "ladder": ladder.get(tk, {}), "bpi5": bpi.get(tk, {}), "ex_idx": ex_idx})
                records.extend(recs)
    days, per = aggregate(records, cost)
    return build_report(days, per, reps=reps, sensitivity=sensitivity, cost=cost)


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload, default=str)))


def load_snapshot() -> tuple[dict, object] | None:
    """(payload, computed_at) or None when `vg research-zones --save` has never been run."""
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT payload, computed_at FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
    return (row[0], row[1]) if row else None


def evidence(payload: dict | None, computed=None) -> dict:
    """What the stock page needs to decide whether a zone indicator may be drawn: only a saved test whose frozen decision rule says the
    cost band separates outcomes ("supported") AND the in-band arm is worth discussing as a rule lets the lines onto the chart.
    No snapshot, or any other verdict: nothing is drawn and the page says why, with the date and numbers of the last test."""
    if not payload:
        return {"known": False, "passed": False}
    v = (payload.get("primary") or {}).get("verdict") or {}
    rep = (payload.get("primary") or {}).get("report") or {}
    d_dev = ((rep.get("dev") or {}).get("d") or {}).get("point")
    d_in = ((rep.get("dev") or {}).get("a") or {}).get("point")
    when = computed.date().isoformat() if hasattr(computed, "date") else (str(computed)[:10] if computed else None)
    return {"known": True, "passed": v.get("band_separates_outcomes") == "supported" and v.get("worth_discussing_as_rule") is True,
            "verdict": v.get("band_separates_outcomes"), "tested_on": when, "commit": (payload.get("rules") or {}).get("commit"),
            "d_dev": None if d_dev is None else f"{d_dev * 100:+.2f}%", "in_dev": None if d_in is None else f"{d_in * 100:+.2f}%"}


def format_text(result: dict) -> str:
    """Pure. The result as plain text; only numbers that are in `result`."""
    _iv, _pct = smc_research._iv, smc_research._pct      # noqa: SLF001 - the same number formats as the SMC report
    out = [f"Price zones: does the cost band separate outcomes, and do the trades pay? (rules {result['rules']['file']} @ {result['rules']['commit']}; "
           f"window {result['window'][0]}..{result['window'][1]}; out of sample from {result['forward_since']}; cost {result['cost'] * 100:.1f}%)", ""]
    rep = result["primary"]["report"]
    v = result["primary"]["verdict"]
    out.append("PRIMARY: rule (stop low 20%, target high 25%, 10 sessions), D = mean net(in band) - mean net(above band)")
    if rep:
        for w in ("dev", "oos", "full"):
            x = rep[w]
            out.append(f"  {w:4s} IN n={x['a']['n']:>6} {_iv(x['a'])} | OUT n={x['b']['n']:>6} {_iv(x['b'])} | D {_iv(x['d'])}"
                       f"  p={x['d']['p'] if x['d']['p'] is None else round(x['d']['p'], 4)}")
    out.append(f"  band separates outcomes: {v['band_separates_outcomes']}; worth discussing as a rule: {v['worth_discussing_as_rule']}"
               + (f" ({'; '.join(v['reasons'])})" if v["reasons"] else ""))
    out += ["", "SECONDARY (exploratory; BH q over these five):"]
    for r in result["secondary"]:
        out.append(f"  {r['name']:<42} {_iv(((r.get('full') or {}).get('d')))}  q={'n/a' if r.get('q') is None else round(r['q'], 3)}")
    if result.get("sensitivity"):
        out += ["", "SENSITIVITY (primary comparison, full window; reported, never chosen from):"]
        for name, rep2 in result["sensitivity"].items():
            out.append(f"  {name:<30} D {_iv(((rep2 or {}).get('full') or {}).get('d'))}")
    out += ["", "Trades per arm: " + ", ".join(f"{t} {n:,}" for t, n in result["arms"].items() if t.startswith(("R10P|", "H10|")))]
    out.append("Retrospective; says nothing about the future. A positive D without the 'worth discussing' flag means the band separates outcomes but the rule does not pay.")
    return "\n".join(out)
