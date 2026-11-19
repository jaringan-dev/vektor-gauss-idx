"""Does price against the cost basis of a broker GROUP mark a better entry area? (`vg research-groups`; rules frozen in PRAREGISTRASI-UJI-KELOMPOK-BROKER-DRAF.md, commit 8139ff3)

For each group G (F foreign houses, R domestic retail houses, L local institutions and others) the rule looks at the last 10 sessions of the stock:
  B_G      gross buy value of G's brokers inside the top-25 BUYER ladders (`broker_levels`, side B);
  cost_G   B_G / the shares those brokers bought (value / (average price x split factor)): their average buy price, split-adjusted;
  share_G  B_G / the total traded value of the same 10 sessions (`price_bars.value`).
G is the "main buyer" of a stock-day when share_G is in the top tercile of that day's liquid stocks (no tunable level). Tags:

    G-MAIN              G is the main buyer
    G-AT / G-ABOVE      main buyer and close <= cost_G  /  close > cost_G   (the frozen primary comparison: D_G = edge(G-AT) - edge(G-ABOVE))
    G-SELL-AT / -ABOVE  the mirror on the SELLER ladders (secondary S3)

The measuring is `research.py` (entry at the VWAP of t+1, total return over the horizon, size x liquidity leave-out benchmark, sector + momentum
adjusted, winsorized, per-signal costs); the paired block bootstrap by day, the dev / out-of-sample windows and the embargo are `smc_research.diff_report`.

Implementation notes, so the frozen text and the code can be compared (none changes a rule):
  * "net of controls and costs" is `fac - cost`, as in the SMC test; scope is research's 'all' (the population is already the liquid stocks).
  * The ladder days are the stock's own sessions on which a buyer ladder exists; the 10-session sums include sessions without a ladder as zero
    buying (the frozen text divides by the whole 10 sessions' traded value); at least `min_days` (5) ladder sessions are required.
  * Holm: the three primary one-sided out-of-sample p-values, adjusted `min(1, (m - rank + 1) * p)` with the running maximum, must be < 0.05.
  * Stored rows only: temp tables dropped at commit, no feed call. Kind "full" (secondary S5) reads the complete table `broker_flows_full` from 2026-01-02.
"""

from __future__ import annotations

from datetime import date

from . import research, smc_research
from .sources.vektorgauss import FOREIGN_BROKERS, RETAIL_BROKERS

RULES_COMMIT = "8139ff3"
RULES_FILE = "PRAREGISTRASI-UJI-KELOMPOK-BROKER-DRAF.md"
SNAPSHOT_NAME = "group_edge_research_v1"
FORWARD_SINCE = smc_research.FORWARD_SINCE            # 2026-01-02
DATA_FROM = smc_research.DATA_FROM                    # 2023-01-02
LOOKBACK_FROM = smc_research.LOOKBACK_FROM
RIGHTS_BACK = smc_research.RIGHTS_BACK
GROUPS = ("F", "R", "L")
WINDOW = 10
BUCKETS = 3
MIN_DAYS = 5
TOP_RANK = 25
ALPHA_FAMILY = 0.05

# Sensitivity (reported, never chosen from): name -> overrides of the frozen constants.
VARIANTS = {"window 5": {"window": 5}, "window 20": {"window": 20}, "top quintile": {"buckets": 5},
            "top 3 brokers": {"top_rank": 3}, "top 10 brokers": {"top_rank": 10}}


def _codes(codes) -> str:
    """A SQL list of broker codes from the code constants (never user input)."""
    return ", ".join("'" + c.replace("'", "''") + "'" for c in sorted(codes))


# ---------------------------------------------------------------------------------------
# The tag rows (SQL)
# ---------------------------------------------------------------------------------------

def signals_sql(*, horizon: int = 5, window: int = WINDOW, buckets: int = BUCKETS, min_days: int = MIN_DAYS, top_rank: int = TOP_RANK,
                kind: str = "ladder", features: bool = False) -> str:
    """(session_date, ticker, tag) for every stock-day that carries a tag. With `features`, instead (d, ticker, g, cl, shb, cb, shs, cs, bkb, bks,
    n_l): the numbers behind the tags, for checking them against the pure functions. Every number comes from code, never user input.
    `horizon` only decides which ex-dates of rights / share-count changes exclude an event: [t - RIGHTS_BACK, t + horizon] sessions."""
    if horizon not in research.HORIZONS:
        raise ValueError(f"horizon must be one of {sorted(research.HORIZONS)}")
    if kind not in ("ladder", "full"):
        raise ValueError("kind must be 'ladder' or 'full'")
    grp = f"CASE WHEN {{c}} IN ({_codes(FOREIGN_BROKERS)}) THEN 'F' WHEN {{c}} IN ({_codes(RETAIL_BROKERS)}) THEN 'R' ELSE 'L' END"
    if kind == "ladder":
        lv = f"""lv AS (
  SELECT bl.session_date AS d, bl.ticker, bl.side AS sd, {grp.format(c='bl.broker_code')} AS g,
         sum(bl.val) AS val, sum(bl.val / (bl.avg_price * b.f)) AS sh
  FROM broker_levels bl JOIN b ON b.d = bl.session_date AND b.ticker = bl.ticker
  WHERE bl.rank <= {int(top_rank)} AND bl.val > 0 AND bl.avg_price > 0 AND bl.session_date >= DATE '{LOOKBACK_FROM.isoformat()}'
  GROUP BY 1, 2, 3, 4)"""
        since = DATA_FROM
    else:
        lv = f"""lv AS (
  SELECT ff.session_date AS d, ff.ticker, v.sd, {grp.format(c='ff.broker_code')} AS g,
         sum(CASE WHEN v.sd = 'B' THEN ff.buy_val ELSE ff.sell_val END) AS val,
         sum(CASE WHEN v.sd = 'B' THEN ff.buy_vol ELSE ff.sell_vol END / b.f) AS sh
  FROM broker_flows_full ff JOIN b ON b.d = ff.session_date AND b.ticker = ff.ticker
  CROSS JOIN (VALUES ('B'), ('S')) v(sd)
  WHERE ff.session_date >= DATE '{FORWARD_SINCE.isoformat()}'
    AND CASE WHEN v.sd = 'B' THEN ff.buy_val > 0 AND ff.buy_vol > 0 ELSE ff.sell_val > 0 AND ff.sell_vol > 0 END
  GROUP BY 1, 2, 3, 4)"""
        since = FORWARD_SINCE
    out = (f"SELECT d, ticker, g, cl, shb, cb, shs, cs, bkb, bks, n_l FROM e" if features else f"""SELECT e.d AS session_date, e.ticker, v.tag
FROM e CROSS JOIN LATERAL (VALUES
  (e.g || '-MAIN', e.bkb = {buckets} AND e.cb IS NOT NULL),
  (e.g || '-AT', e.bkb = {buckets} AND e.cb IS NOT NULL AND e.cl <= e.cb),
  (e.g || '-ABOVE', e.bkb = {buckets} AND e.cb IS NOT NULL AND e.cl > e.cb),
  (e.g || '-SELL-AT', e.bks = {buckets} AND e.cs IS NOT NULL AND e.cl <= e.cs),
  (e.g || '-SELL-ABOVE', e.bks = {buckets} AND e.cs IS NOT NULL AND e.cl > e.cs)) v(tag, ok)
WHERE v.ok""")
    return f"""
WITH si AS (SELECT session_date, row_number() OVER (ORDER BY session_date) AS i FROM market_breadth2),
ca AS (
  SELECT c.ticker, (SELECT min(s.i) FROM si s WHERE s.session_date >= c.ex_date) AS ci
  FROM corp_actions c WHERE c.type IN ('rights', 'share_count_change')),
b AS (
  SELECT p.session_date AS d, p.ticker, p.close * COALESCE(a.split_factor, 1) AS cl, COALESCE(a.split_factor, 1) AS f, p.value
  FROM price_bars p LEFT JOIN price_adj a ON a.session_date = p.session_date AND a.ticker = p.ticker
  WHERE p.session_date >= DATE '{LOOKBACK_FROM.isoformat()}' AND p.close > 0),
{lv},
hl AS (SELECT DISTINCT d, ticker FROM lv WHERE sd = 'B'),
gr AS (
  SELECT b.d, b.ticker, b.cl, b.value, gg.g,
         COALESCE(lb.val, 0) AS vb, COALESCE(lb.sh, 0) AS sb, COALESCE(ls.val, 0) AS vs, COALESCE(ls.sh, 0) AS ss,
         (hl.d IS NOT NULL)::int AS has_l
  FROM b CROSS JOIN (VALUES ('F'), ('R'), ('L')) gg(g)
  LEFT JOIN lv lb ON lb.d = b.d AND lb.ticker = b.ticker AND lb.g = gg.g AND lb.sd = 'B'
  LEFT JOIN lv ls ON ls.d = b.d AND ls.ticker = b.ticker AND ls.g = gg.g AND ls.sd = 'S'
  LEFT JOIN hl ON hl.d = b.d AND hl.ticker = b.ticker),
w AS (
  SELECT *,
    sum(vb) OVER pw AS vb_w, sum(sb) OVER pw AS sb_w, sum(vs) OVER pw AS vs_w, sum(ss) OVER pw AS ss_w,
    sum(has_l) OVER pw AS n_l, sum(value) OVER pw AS val_w, count(*) OVER pw AS n_w,
    avg(value) OVER pv AS avg_val, count(*) OVER pv AS n_val
  FROM gr
  WINDOW pw AS (PARTITION BY ticker, g ORDER BY d ROWS BETWEEN {int(window) - 1} PRECEDING AND CURRENT ROW),
         pv AS (PARTITION BY ticker, g ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)),
l AS (
  SELECT d, ticker, g, cl, n_l, vb_w / val_w AS shb, vs_w / val_w AS shs,
         CASE WHEN sb_w > 0 THEN vb_w / sb_w END AS cb, CASE WHEN ss_w > 0 THEN vs_w / ss_w END AS cs,
         ntile({int(buckets)}) OVER (PARTITION BY d, g ORDER BY vb_w / val_w, ticker) AS bkb,
         ntile({int(buckets)}) OVER (PARTITION BY d, g ORDER BY vs_w / val_w, ticker) AS bks
  FROM w
  WHERE d >= DATE '{since.isoformat()}' AND n_val = 20 AND avg_val >= {research.LIQUID_VALUE_IDR} AND n_w = {int(window)} AND n_l >= {int(min_days)} AND val_w > 0),
e AS (
  SELECT l.* FROM l JOIN si ON si.session_date = l.d
  WHERE NOT EXISTS (SELECT 1 FROM ca WHERE ca.ticker = l.ticker AND ca.ci BETWEEN si.i - {RIGHTS_BACK} AND si.i + {horizon}))
{out}
"""


def source_sql(*, horizon: int = 5, **kw) -> str:
    """The rows research.py reads instead of the tag rows: (session_date, ticker, tag, ret2_h5), where ret2_h5 is the return over `horizon`."""
    col = research.HORIZONS[horizon]
    return f"""(
  SELECT g.session_date, g.ticker, g.tag, r.{col} AS ret2_h5
  FROM ({signals_sql(horizon=horizon, **kw)}) g JOIN ret2_daily r ON r.session_date = g.session_date AND r.ticker = g.ticker
  WHERE r.{col} IS NOT NULL
)"""


# ---------------------------------------------------------------------------------------
# Pure pieces (the SQL features written once more in Python, to be compared with the database on real rows)
# ---------------------------------------------------------------------------------------

def group_of(code: str) -> str:
    return "F" if code in FOREIGN_BROKERS else "R" if code in RETAIL_BROKERS else "L"


def group_features(days: list[dict], window: int = WINDOW, top_rank: int = TOP_RANK, min_days: int = MIN_DAYS) -> dict | None:
    """The 10-session figures of ONE stock at its last day. `days`: the stock's sessions oldest first (at least `window` of them), each
    {value, f, ladder_b: [(rank, broker, val, avg_price)] or None, ladder_s: same or None}; ladder None = no ladder that day.
    Returns {g: {"share_b", "cost_b", "share_s", "cost_s"}} or None when fewer than `min_days` sessions had a buyer ladder."""
    win = days[-window:]
    if len(win) < window:
        return None
    if sum(1 for d in win if d.get("ladder_b") is not None) < min_days:
        return None
    total = sum(float(d["value"]) for d in win)
    if total <= 0:
        return None
    out = {}
    for g in GROUPS:
        sums = {}
        for side, key in (("b", "ladder_b"), ("s", "ladder_s")):
            val = sh = 0.0
            for d in win:
                for rank, broker, v, avg in d.get(key) or ():
                    if rank <= top_rank and v and avg and float(v) > 0 and float(avg) > 0 and group_of(broker) == g:
                        val += float(v)
                        sh += float(v) / (float(avg) * float(d["f"]))
            sums[side] = (val, sh)
        out[g] = {"share_b": sums["b"][0] / total, "cost_b": sums["b"][0] / sums["b"][1] if sums["b"][1] > 0 else None,
                  "share_s": sums["s"][0] / total, "cost_s": sums["s"][0] / sums["s"][1] if sums["s"][1] > 0 else None}
    return out


def holm_adjusted(pvals: list[float | None]) -> list[float | None]:
    """Holm step-down adjusted p-values (None stays None and is not counted)."""
    idx = [i for i, p in enumerate(pvals) if p is not None]
    order = sorted(idx, key=lambda i: pvals[i])
    m = len(order)
    out: list[float | None] = [None] * len(pvals)
    run = 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (m - rank) * pvals[i]))
        out[i] = run
    return out


def group_verdict(rep: dict | None, oos_p_adj: float | None) -> dict:
    """The frozen decision rule for one group. `rep` = diff_report of G-AT vs G-ABOVE (horizon 5); `oos_p_adj` = the Holm-adjusted one-sided out-of-sample p.

    entry_area  'supported'      dev interval of D above 0, out-of-sample D > 0 with Holm-adjusted p < 0.05, and every arm in both windows has >= MIN_EFF_BLOCKS
                'not supported'  the dev interval of D contains 0 (or lies below it)
                'partial'        anything else; 'no data' when a window has no events
    worth_displaying  only when entry_area is 'supported' AND the lower bound of the G-AT arm's net edge in dev > HURDLE_NET AND its out-of-sample point > 0."""
    if not rep or any(rep[w]["d"]["lo"] is None for w in ("dev", "oos")):
        return {"entry_area": "no data", "worth_displaying": False, "reasons": ["a window has no events"]}
    dev, oos = rep["dev"], rep["oos"]
    reasons = []
    eff_ok = all(rep[w][arm]["eff_blocks"] >= research.MIN_EFF_BLOCKS for w in ("dev", "oos") for arm in ("a", "b"))
    if not eff_ok:
        reasons.append("too few effective blocks in an arm")
    if dev["d"]["lo"] <= 0:
        verdict = "not supported"
        reasons.append("development interval of D contains 0" if dev["d"]["hi"] >= 0 else "D is negative in development")
    elif oos["d"]["point"] > 0 and oos_p_adj is not None and oos_p_adj < ALPHA_FAMILY and eff_ok:
        verdict = "supported"
    else:
        verdict = "partial"
        if not oos["d"]["point"] > 0:
            reasons.append("D is not positive out of sample")
        elif oos_p_adj is None or not oos_p_adj < ALPHA_FAMILY:
            reasons.append("out-of-sample Holm-adjusted p >= 0.05")
    pays = (verdict == "supported" and dev["a"]["lo"] is not None and dev["a"]["lo"] > research.HURDLE_NET
            and oos["a"]["point"] is not None and oos["a"]["point"] > 0)
    return {"entry_area": verdict, "worth_displaying": pays, "reasons": reasons}


def primary_family(reports: dict[str, dict | None]) -> dict:
    """{group: {"report", "p_oos", "p_adj", "verdict"}} for the three frozen primary hypotheses, Holm over the out-of-sample one-sided p."""
    ps = [((reports.get(g) or {}).get("oos") or {}).get("d", {}).get("p") if reports.get(g) else None for g in GROUPS]
    adj = holm_adjusted(ps)
    return {g: {"report": reports.get(g), "p_oos": p, "p_adj": a, "verdict": group_verdict(reports.get(g), a)} for g, p, a in zip(GROUPS, ps, adj)}


def evidence(payload: dict | None, computed=None) -> dict:
    """For the stock page: which groups passed ("worth displaying"). No snapshot or none passed: nothing is drawn and the note says why."""
    if not payload:
        return {"known": False, "passed": False, "groups": []}
    fam = payload.get("primary") or {}
    passed = [g for g, x in fam.items() if (x.get("verdict") or {}).get("worth_displaying") is True]
    when = computed.date().isoformat() if hasattr(computed, "date") else (str(computed)[:10] if computed else None)
    detail = {}
    for g, x in fam.items():
        rep = (x.get("report") or {})
        d = (((rep.get("dev") or {}).get("d")) or {}).get("point")
        detail[g] = {"entry_area": (x.get("verdict") or {}).get("entry_area"), "d_dev": None if d is None else f"{d * 100:+.2f}%"}
    return {"known": True, "passed": bool(passed), "groups": passed, "tested_on": when, "commit": (payload.get("rules") or {}).get("commit"), "detail": detail}


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

def _diffs(days, per, emb, blk, reps) -> dict:
    return {g: smc_research.diff_report(days, per, f"{g}-AT", f"{g}-ABOVE", forward_since=FORWARD_SINCE, embargo=emb, block=blk, reps=reps) for g in GROUPS}


def run(reps: int = research.REPS, *, sensitivity: bool = False) -> dict:
    """Primary (horizon 5) with research's full per-tag analysis, the secondary tests, and (optional) the sensitivity variants. Reads stored rows only."""
    from .research import arrays, load_series

    calendar, rows, index_close, pieces = load_series(source_sql(horizon=5), with_cluster=True, horizon=5)
    days, per = arrays(calendar, rows, scope="all")
    emb, blk = research.embargo_for(5), research.block_for(5)
    tags = research.analyze(days, per, index_close, reps=reps, cluster=pieces.get("all"), block=blk, embargo=emb)
    reports = _diffs(days, per, emb, blk, reps)
    primary = primary_family(reports)

    sec: dict[str, dict | None] = {}
    cal20, rows20, _ = load_series(source_sql(horizon=20), with_cluster=False, horizon=20)
    d20, p20 = arrays(cal20, rows20, scope="all")
    for g, rep in _diffs(d20, p20, research.embargo_for(20), research.block_for(20), reps).items():
        sec[f"S1 {g} area, 20 sessions"] = rep
    for g in GROUPS:
        sec[f"S3 {g} sellers, mirror (above - at)"] = smc_research.diff_report(days, per, f"{g}-SELL-ABOVE", f"{g}-SELL-AT", forward_since=FORWARD_SINCE,
                                                                               embargo=emb, block=blk, reps=reps)
    c8, r8, _ = load_series(source_sql(horizon=5, min_days=8), with_cluster=False, horizon=5)
    d8, p8 = arrays(c8, r8, scope="all")
    for g, rep in _diffs(d8, p8, emb, blk, reps).items():
        sec[f"S4 {g} area, >= 8 ladder sessions"] = rep
    cf, rf, _ = load_series(source_sql(horizon=5, kind="full"), with_cluster=False, horizon=5, data_since=FORWARD_SINCE)
    df, pf = arrays(cf, rf, scope="all")
    for g, rep in _diffs(df, pf, emb, blk, reps).items():
        sec[f"S5 {g} area, 2026 complete table"] = rep
    singles = {}
    for g in GROUPS:
        s = smc_research.net_series(per, f"{g}-MAIN")
        singles[f"S2 {g} main buyer alone"] = smc_research._arm(s[0], s[1], blk, reps) if s else None   # noqa: SLF001
    rows_sec = secondary_rows(sec, singles)

    result = {"rules": {"file": RULES_FILE, "commit": RULES_COMMIT}, "window": [days[0].isoformat(), days[-1].isoformat()] if days else None,
              "forward_since": FORWARD_SINCE.isoformat(),
              "params": {"reps": reps, "block": blk, "embargo": emb, "hurdle_net": research.HURDLE_NET, "min_eff_blocks": research.MIN_EFF_BLOCKS,
                         "alpha_family": ALPHA_FAMILY, "q_max": research.Q_MAX, "window": WINDOW, "buckets": BUCKETS, "min_days": MIN_DAYS, "top_rank": TOP_RANK},
              "primary": primary, "secondary": rows_sec, "tags": tags}
    if sensitivity:
        result["sensitivity"] = {}
        for name, kw in VARIANTS.items():
            cal, rws, _ = load_series(source_sql(horizon=5, **kw), with_cluster=False, horizon=5)
            d, p = arrays(cal, rws, scope="all")
            result["sensitivity"][name] = _diffs(d, p, emb, blk, reps)
    return result


def secondary_rows(pairs: dict[str, dict | None], singles: dict[str, dict | None]) -> list[dict]:
    """The exploratory tests with BH q-values over their one-sided p on the full window."""
    rows = [{"name": n, "kind": "diff", "full": (rep or {}).get("full"), "dev": (rep or {}).get("dev"), "oos": (rep or {}).get("oos")} for n, rep in pairs.items()]
    rows += [{"name": n, "kind": "edge", "full": iv} for n, iv in singles.items()]
    ps = []
    for r in rows:
        m = ((r["full"] or {}).get("d") if r["kind"] == "diff" else r["full"]) or {}
        ps.append(m.get("p"))
    for r, q in zip(rows, research.bh_qvalues(ps)):
        r["q"] = q
    return rows


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload, default=str)))


def load_snapshot() -> tuple[dict, object] | None:
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT payload, computed_at FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
    return (row[0], row[1]) if row else None


def format_text(result: dict) -> str:
    """Pure. The result as plain text; only numbers that are in `result`."""
    _iv = smc_research._iv      # noqa: SLF001 - the same number format as the SMC report
    out = [f"Broker groups: does price against a group's cost basis mark a better entry area? (rules {result['rules']['file']} @ {result['rules']['commit']}; "
           f"window {result['window'][0]}..{result['window'][1]}; out of sample from {result['forward_since']})", "",
           "PRIMARY (Holm over the three out-of-sample p): D = edge(main buyer, close <= its cost) - edge(main buyer, close > its cost), 5 sessions"]
    names = {"F": "foreign houses", "R": "domestic retail houses", "L": "local institutions & others"}
    for g in GROUPS:
        x = result["primary"][g]
        rep = x["report"]
        out.append(f"  {g} ({names[g]})")
        if rep:
            for w in ("dev", "oos", "full"):
                r = rep[w]
                out.append(f"    {w:4s} AT n={r['a']['n']:>6} {_iv(r['a'])} | ABOVE n={r['b']['n']:>6} {_iv(r['b'])} | D {_iv(r['d'])}"
                           f"  p={r['d']['p'] if r['d']['p'] is None else round(r['d']['p'], 4)}")
        v = x["verdict"]
        out.append(f"    Holm-adjusted out-of-sample p: {'n/a' if x['p_adj'] is None else round(x['p_adj'], 4)}; entry area: {v['entry_area']}; "
                   f"worth displaying: {v['worth_displaying']}" + (f" ({'; '.join(v['reasons'])})" if v["reasons"] else ""))
    out += ["", "SECONDARY (exploratory; BH q over these):"]
    for r in result["secondary"]:
        full = r.get("full") or {}
        body = _iv(full.get("d")) if r["kind"] == "diff" else _iv(full)
        out.append(f"  {r['name']:<46} {body}  q={'n/a' if r.get('q') is None else round(r['q'], 3)}")
    if result.get("sensitivity"):
        out += ["", "SENSITIVITY (primary comparison, full window; reported, never chosen from):"]
        for name, reps_ in result["sensitivity"].items():
            out.append(f"  {name:<16} " + "  ".join(f"{g}: D {_iv(((reps_.get(g) or {}).get('full') or {}).get('d'))}" for g in GROUPS))
    out.append("")
    out.append("Retrospective; says nothing about the future. An area is drawn on the chart only when its group is marked 'worth displaying'.")
    return "\n".join(out)
