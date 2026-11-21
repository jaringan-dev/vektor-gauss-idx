"""Historical edge by horizon: how past signals of a pattern actually turned out, one, three, five and ten sessions later.

Two screens use it: the "Signal Historical Edge" card on a stock page (the patterns flagged on that stock today) and the
"Expectancy by horizon" panel on the Signal Evaluator (every pattern, plus the pure-accumulation vs wash comparison).

Per pattern and horizon H the numbers are, over every past signal whose H-session result is known:
  * win rate    = the share of signals whose return was above zero;
  * expectancy  = the average return of those signals (a plain average of ret2_hH).

Both are RAW: not market-adjusted and before trading costs, over the in-sample history (before engine.FREEZE_SINCE), so they flatter a pattern the
way every in-sample number does. They sit next to the forward-test verdict (which is the number that decides anything)
and the pages say so. Since 2026-11-07 they are outcome v2 (`outcomes2.py`: entry at the VWAP of t+1, total return), the
same basis as the Track record; `ret2_h1/h3/h5/h10` are filled by `vg backfill-outcomes2`. No known result = N/A.

`load_cur` is the only part that touches the database (psycopg, read-only, one aggregate query); everything else is pure.
"""

from __future__ import annotations

from . import fmt

HORIZONS = (1, 3, 5, 10)
SMALL_N = 30                       # below this many signals a horizon's numbers are marked as thin
NA = "N/A"
_COLS = tuple(f"ret2_h{h}" for h in HORIZONS)         # names come from this constant, never from user input

PURE_TAG, WASH_TAG = "AKUM-ASING", "AKUM-NETRAL-WASH"


def load_cur(cur, tags: list[str] | None = None) -> dict[str, dict]:
    """{tag: {h: (n, win_rate, expectancy)}} for `tags` (None = every tag). READ-ONLY. Tags with no signal are absent."""
    parts = []
    for c in _COLS:
        parts.append(f"count({c}), avg(({c} > 0)::int)::float, avg({c})::float")
    where = "" if tags is None else "WHERE tag = ANY(%s)"
    from ..engine import EVAL_SOURCE

    # IN-SAMPLE only (before engine.FREEZE_SINCE), exactly like load_stats' "all" (audit stage 3, 21 Nov 2026): the forward rows used to be
    # pooled into this raw history, so the forward slice leaked into a number the pages call in-sample. The forward slice has its own table.
    sql = f"SELECT tag, {', '.join(parts)} FROM {insample_source(EVAL_SOURCE)} s {where} GROUP BY tag ORDER BY tag"
    cur.execute(sql, (list(tags),) if tags is not None else None)
    out: dict[str, dict] = {}
    for row in cur.fetchall():
        tag, vals = row[0], row[1:]
        out[tag] = {h: (int(vals[3 * i] or 0), vals[3 * i + 1], vals[3 * i + 2]) for i, h in enumerate(HORIZONS)}
    return out


def load(tags: list[str] | None = None) -> dict[str, dict]:
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        return load_cur(cur, tags)


# --- distribution and de-duplicated view (audit steps 1-2) ------------------------------------------------------------
# The mean above hides the shape. Per horizon this adds the median, the 5th percentile, the worst case, the average
# win, the average loss, the payoff ratio and the profit factor, once over EVERY signal and once over EPISODES only.
# An episode is the first flag of a run: a ticker flagged on ten consecutive sessions is one episode, not ten. Sessions
# are counted on the market calendar (market_breadth2), so a weekend or a holiday does not break a run.
STAT_KEYS = ("n", "win", "mean", "median", "p5", "worst", "avg_win", "avg_loss", "payoff", "pf")
_NSTAT = len(STAT_KEYS)


def _agg(c: str) -> str:
    """The aggregates of one return column, in STAT_KEYS order. `c` comes from _COLS, never from user input."""
    return (f"count({c}), avg(({c} > 0)::int)::float, avg({c})::float, "
            f"percentile_cont(0.5) WITHIN GROUP (ORDER BY {c})::float, "
            f"percentile_cont(0.05) WITHIN GROUP (ORDER BY {c})::float, min({c})::float, "
            f"(avg({c}) FILTER (WHERE {c} > 0))::float, (avg({c}) FILTER (WHERE {c} <= 0))::float, "
            f"(sum({c}) FILTER (WHERE {c} > 0))::float, (sum({c}) FILTER (WHERE {c} <= 0))::float")


def derive(vals) -> dict:
    """One horizon's raw aggregate row -> the STAT_KEYS dict, plus payoff (avg win / |avg loss|) and the profit factor
    (gross profit / gross loss). A ratio with no loss (or no win) has no meaning: it is None, never infinity."""
    n, win, mean, med, p5, worst, aw, al, sp, sl = vals
    n = int(n or 0)
    payoff = aw / abs(al) if aw is not None and al not in (None, 0) else None
    pf = sp / abs(sl) if sp is not None and sl not in (None, 0) else None
    return {"n": n, "win": win, "mean": mean, "median": med, "p5": p5, "worst": worst,
            "avg_win": aw, "avg_loss": al, "payoff": payoff, "pf": pf}


def _stats_sql(source: str, where: str) -> str:
    cols = ", ".join(_agg(c) for c in _COLS)
    return f"SELECT tag, {cols} FROM {source} s {where} GROUP BY tag ORDER BY tag"


def episodes_source(eval_source: str) -> str:
    """`eval_source` reduced to the first signal of each run per (tag, ticker). A signal is kept when the same pair was
    not flagged on the previous session of the market calendar."""
    return f"""(
    WITH ses AS (SELECT session_date, row_number() OVER (ORDER BY session_date) AS rn
                 FROM (SELECT DISTINCT session_date FROM market_breadth2) d),
    src AS (SELECT e.*, ses.rn FROM {eval_source} e JOIN ses USING (session_date)),
    ep AS (SELECT src.*, lag(rn) OVER (PARTITION BY tag, ticker ORDER BY rn) AS prev_rn FROM src)
    SELECT session_date, ticker, tag, ret2_h1, ret2_h3, ret2_h5, ret2_h10
    FROM ep WHERE prev_rn IS NULL OR prev_rn < rn - 1
)"""


def insample_source(eval_source: str) -> str:
    """`eval_source` restricted to the history the rules were designed on: sessions BEFORE engine.FREEZE_SINCE. The date is a
    code constant (a `date`), never user input."""
    from ..engine import FREEZE_SINCE

    return f"(SELECT * FROM {eval_source} z WHERE z.session_date < DATE '{FREEZE_SINCE.isoformat()}')"


def frozen_source(eval_source: str) -> str:
    """The frozen forward rows: first-seen tags captured on time from engine.FREEZE_SINCE on. Their results fill in as the
    sessions pass, so this is the only slice that is not in-sample."""
    from ..engine import FREEZE_SINCE

    return f"(SELECT * FROM {eval_source} z WHERE z.session_date >= DATE '{FREEZE_SINCE.isoformat()}')"


def load_stats_cur(cur, tags: list[str] | None = None) -> dict[str, dict]:
    """{tag: {h: {"all": stats, "ep": stats, "frozen": stats}}} for `tags` (None = every tag). "all" and "ep" are IN-SAMPLE
    only (before FREEZE_SINCE); "frozen" is the forward slice, kept apart. READ-ONLY, three aggregate queries."""
    from ..engine import EVAL_SOURCE

    where = "" if tags is None else "WHERE tag = ANY(%s)"
    params = (list(tags),) if tags is not None else None
    out: dict[str, dict] = {}
    ins = insample_source(EVAL_SOURCE)
    for label, source in (("all", ins), ("ep", episodes_source(ins)), ("frozen", frozen_source(EVAL_SOURCE))):
        cur.execute(_stats_sql(source, where), params)
        for row in cur.fetchall():
            tag, vals = row[0], row[1:]
            per_h = out.setdefault(tag, {h: {} for h in HORIZONS})
            for i, h in enumerate(HORIZONS):
                per_h[h][label] = derive(vals[_NSTAT * i:_NSTAT * (i + 1)])
    return out


def load_stats(tags: list[str] | None = None) -> dict[str, dict]:
    from ..db import connect

    with connect() as conn, conn.cursor() as cur:
        return load_stats_cur(cur, tags)


_VERDICT_CLS = {"Survives costs": "pos", "Real before costs, not after": "warn", "Looks good alone, not after correcting for all tests": "warn"}


def inference_view(payload: dict | None, scope: str = "all", order: list[str] | None = None) -> dict | None:
    """The saved `edge_inference` result for one scope, as a matrix: {family, rows: [{tag, cells: [per horizon]}]}.
    Every cell reads net edge (after costs), its 95% interval, the q-value over all tests and the verdict. None when nothing
    is saved yet (the page then says how to produce it). Pure."""
    if not payload:
        return None
    res = (payload.get("results") or {}).get(scope) or {}
    tags = [t for t in (order or []) if t in res] + sorted(t for t in res if t not in (order or []))
    rows = []
    for t in tags:
        cells = []
        for h in HORIZONS:
            r = res[t].get(str(h)) or res[t].get(h)
            if not r:
                cells.append({"h": h, "n": 0, "net": NA, "gross": NA, "ci": NA, "q": NA, "cost": NA, "verdict": NA, "cls": "", "tested": False})
                continue
            net, gross = r["net"], r["gross"]
            ci = NA if net["lo"] is None else f"{fmt.pct(net['lo'], 2)} … {fmt.pct(net['hi'], 2)}"
            cells.append({"h": h, "n": r["n"], "net": NA if net["point"] is None else fmt.pct(net["point"], 2),
                          "net_c": fmt.signcls(net["point"]), "gross": NA if gross["point"] is None else fmt.pct(gross["point"], 2),
                          "ci": ci, "q": NA if net["q"] is None else f"{net['q']:.3f}", "cost": fmt.pct_plain(r["mean_cost"], 2),
                          "verdict": r["verdict"], "cls": _VERDICT_CLS.get(r["verdict"], ""), "tested": net["p"] is not None})
        rows.append({"tag": t, "cells": cells})
    n_pass = sum(1 for r in rows for c in r["cells"] if c["verdict"] == "Survives costs")
    return {"scope": scope, "family": (payload.get("family_size") or {}).get(scope), "rows": rows, "n_pass": n_pass,
            "params": payload.get("params") or {}}


def _spark(curve: list[float], w: int = 90, h: int = 24) -> str:
    """SVG polyline points for a curve, scaled to its own min/max. Empty for fewer than two points."""
    if len(curve) < 2:
        return ""
    lo, hi = min(curve), max(curve)
    span = (hi - lo) or 1.0
    return " ".join(f"{i * w / (len(curve) - 1):.1f},{h - (v - lo) / span * (h - 2) - 1:.1f}" for i, v in enumerate(curve))


def portfolio_view(payload: dict | None, scope: str = "all", order: list[str] | None = None) -> dict | None:
    """The saved rolling-portfolio results for one scope: {rows: [{tag, cells: [per horizon 5 and 10]}]}. None if absent."""
    if not payload or not (payload.get("portfolio") or {}).get(scope):
        return None
    res = payload["portfolio"][scope]
    tags = [t for t in (order or []) if t in res] + sorted(t for t in res if t not in (order or []))
    rows = []
    for t in tags:
        cells = []
        for h in (5, 10):
            b = res[t].get(str(h)) or res[t].get(h)
            if not b:
                cells.append({"h": h, "ok": False})
                continue
            s, m = b["strategy"], b["market"]
            p = lambda x, d=1: NA if x is None else fmt.pct(x, d)  # noqa: E731
            cells.append({"h": h, "ok": True, "total": p(s["total"]), "total_c": fmt.signcls(s["total"]), "annual": p(s["annual"]),
                          "max_dd": p(s["max_dd"]), "dd_days": s["dd_days"] if s["dd_days"] is not None else NA,
                          "calmar": NA if s["calmar"] is None else f"{s['calmar']:.2f}", "mkt_dd": p(m["max_dd"]),
                          "worst": p(b["worst_cohort"]), "exposure": fmt.pct_plain(b["exposure"], 0),
                          "spark": _spark(b["curve"]), "spark_m": _spark(b["market_curve"])})
        rows.append({"tag": t, "cells": cells})
    return {"scope": scope, "rows": rows}


def _ratio(x) -> str:
    return NA if x is None else f"{x:.2f}"


def _stat_cell(s: dict | None) -> dict:
    """Display strings for one stats dict; every missing number reads N/A."""
    if not s or not s.get("n"):
        return {"n": 0, "mean": NA, "median": NA, "median_c": "", "p5": NA, "worst": NA, "avg_win": NA, "avg_loss": NA,
                "payoff": NA, "pf": NA, "win": NA, "thin": False}
    p = lambda k: NA if s.get(k) is None else fmt.pct(s[k], 2)  # noqa: E731
    return {"n": s["n"], "mean": p("mean"), "median": p("median"), "median_c": fmt.signcls(s.get("median")),
            "p5": p("p5"), "worst": p("worst"), "avg_win": p("avg_win"), "avg_loss": p("avg_loss"),
            "payoff": _ratio(s.get("payoff")), "pf": _ratio(s.get("pf")),
            "win": NA if s.get("win") is None else fmt.pct_plain(s["win"], 0), "thin": s["n"] < SMALL_N}


def stats_view(stats: dict[str, dict], order: list[str] | None = None) -> list[dict]:
    """Rows for the distribution table: {tag, cells: [{h, all, ep, dup}]}. `dup` = signals per episode (how repeated the
    flags are). Same ordering rule as `view`."""
    tags = [t for t in (order or []) if t in stats] + sorted(t for t in stats if t not in (order or []))
    rows = []
    for t in tags:
        cells = []
        for h in HORIZONS:
            a, e = stats[t].get(h, {}).get("all"), stats[t].get(h, {}).get("ep")
            fz = stats[t].get(h, {}).get("frozen")
            dup = (a["n"] / e["n"]) if a and e and e["n"] else None
            cells.append({"h": h, "all": _stat_cell(a), "ep": _stat_cell(e), "fz": _stat_cell(fz),
                          "dup": NA if dup is None else f"{dup:.1f}x"})
        rows.append({"tag": t, "cells": cells})
    return rows


def _cell(n: int, win, exp) -> dict:
    """One horizon: text for the win rate and the expectancy, sign classes, and whether the sample is thin."""
    if not n or win is None or exp is None:
        return {"n": 0, "win": NA, "win_c": "", "exp": NA, "exp_c": "", "thin": False, "win_raw": None, "exp_raw": None}
    return {"n": n, "win": fmt.pct_plain(win, 0), "win_c": "pos" if win > 0.5 else ("neg" if win < 0.5 else ""),
            "exp": fmt.pct(exp, 2), "exp_c": fmt.signcls(exp), "thin": n < SMALL_N, "win_raw": win, "exp_raw": exp}


def row_view(tag: str, data: dict) -> dict:
    """{tag, n (the largest horizon sample), cells: [one dict per horizon, in HORIZONS order]}."""
    cells = [_cell(*data.get(h, (0, None, None))) for h in HORIZONS]
    return {"tag": tag, "n": max((c["n"] for c in cells), default=0), "cells": cells}


def view(data: dict[str, dict], order: list[str] | None = None) -> list[dict]:
    """Rows for a table: `order` first (tags without data are skipped), then the rest by tag. Empty input gives an empty list."""
    tags = [t for t in (order or []) if t in data] + sorted(t for t in data if t not in (order or []))
    return [row_view(t, data[t]) for t in tags]


def compare(data: dict[str, dict], a: str = PURE_TAG, b: str = WASH_TAG) -> dict | None:
    """Side by side: pure accumulation `a` vs the wash flag `b`, horizon by horizon, with the difference in expectancy.
    None when either pattern has no signal at all (the page then says so instead of showing half a matrix)."""
    if a not in data or b not in data:
        return None
    rows = []
    for i, h in enumerate(HORIZONS):
        ca, cb = _cell(*data[a].get(h, (0, None, None))), _cell(*data[b].get(h, (0, None, None)))
        diff = None
        if ca["exp_raw"] is not None and cb["exp_raw"] is not None:
            diff = ca["exp_raw"] - cb["exp_raw"]
        rows.append({"h": h, "a": ca, "b": cb, "diff": fmt.pct(diff, 2) if diff is not None else NA, "diff_c": fmt.signcls(diff),
                     "thin": ca["thin"] or cb["thin"] or not ca["n"] or not cb["n"]})
    return {"a": a, "b": b, "rows": rows}
