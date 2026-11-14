"""Is each pattern's edge distinguishable from luck, and does it survive costs, at every horizon? (audit steps 3-4)

The Expectancy table is descriptive. This adds what it lacked, per pattern and per horizon H in (1, 3, 5, 10):
  * the EXCESS return of a signal = its ret2_hH minus the market-wide average of the same horizon that day
    (`market_breadth2.ret2_hH_all`), counted over EPISODES only (the first flag of a run, `edge.episodes_source`);
  * WINSORIZED: a signal's return is first clipped, day by day, to the 1st / 99th percentile of every traded stock's
    return of that horizon (`ret2_daily`), so a handful of illiquid jumps cannot carry a mean (BROKER-ASING-DIST once rested
    on a single +142% print). The market average it is compared with is the unclipped one (a small, stated simplification);
  * a per-signal round-trip COST, the same model as `research.py`: commission and tax FEE, the tick spread, and square-root
    market impact for an order of QTY_IDR. NET edge = winsorized excess - cost;
  * for the gross and the net edge a 95% interval and a one-sided p-value (H0: mean <= 0) from the circular block
    bootstrap over trading days used by `research.py` (signals on one day, and returns on neighbouring days, are not
    independent), and a Benjamini-Hochberg q-value over EVERY test of that scope and basis (patterns x horizons: 4 horizons x
    ~40 patterns is the real number of looks at the data);
  * two scopes: every stock, and LIQUID stocks only (traded value >= LIQUID_VALUE_IDR that day), where the fill assumption
    is least heroic. Each scope is compared with ITS OWN market: the liquid scope with the average of the liquid stocks that day
    (unclipped, like the all-stock average), not with the all-stock average, whose small illiquid names drift much higher
    (14 Nov 2026 audit: 10-day mean +0.80% for all stocks vs +0.01% for the liquid ones, which made a liquid pattern look worse
    than it was). The edge of the all-stock scope is unchanged.

Still in-sample (the rules were designed with this history visible) and with an assumed order size: it answers "is it more
than luck, and does it clear costs", never "will it work" (that is the forward test). A pattern with fewer than MIN_N
episodes or MIN_DAYS signal days is reported, not tested, and is not counted in the BH family.

`analyze` is pure; `load_series` is the only database read (read-only); `save_snapshot` writes `analysis_snapshot`.
"""

from __future__ import annotations

from datetime import date

from . import edge_portfolio, research
from .web import edge

HORIZONS = edge.HORIZONS
MIN_N = research.MIN_N                    # episodes
MIN_DAYS = research.MIN_DAYS              # distinct signal days = research.MIN_EFF_BLOCKS independent blocks (13 Nov 2026; was 40)
SCOPES = ("all", "liquid")
SNAPSHOT_NAME = "edge_inference_v1"
Q_MAX = research.Q_MAX
BASIS = "in-sample episodes, excess over market (liquid scope: over liquid stocks), winsorized 1/99, costs: fee + tick + impact"

PASS_NET = "Survives costs"
PASS_GROSS = "Real before costs, not after"
LUCK = "Looks good alone, not after correcting for all tests"
NONE_ = "No evidence of an edge"
THIN = "Too little data"


def _passes(iv: dict) -> bool:
    return iv["lo"] is not None and iv["lo"] > 0 and iv["q"] is not None and iv["q"] < Q_MAX


def verdict(r: dict) -> str:
    g, n = r["gross"], r["net"]
    if g["p"] is None:
        return THIN
    if _passes(n):
        return PASS_NET
    if _passes(g):
        return PASS_GROSS
    if g["p"] < research.ALPHA:
        return LUCK
    return NONE_


def _blank() -> dict:
    return {"point": None, "lo": None, "hi": None, "p": None, "q": None}


def analyze(days: list[date], per: dict, *, reps: int = research.REPS, block: int = research.BLOCK) -> dict:
    """per: {tag: {h: {"n": [...], "g": [...], "c": [...]}}} aligned with `days` (n = episodes per day, g = sum of winsorized
    excess returns, c = sum of per-signal costs). Returns {tag: {h: {...}}}."""
    out: dict[str, dict] = {}
    keys: list[tuple[str, int]] = []
    for tag, by_h in per.items():
        for h, a in by_h.items():
            n_tot = sum(a["n"])
            if n_tot <= 0:
                continue
            ndays = sum(1 for x in a["n"] if x > 0)
            net_s = [g - c for g, c in zip(a["g"], a["c"])]
            r = {"n": int(n_tot), "days": ndays, "eff_blocks": round(research.effective_blocks(a["n"], block), 1),
                 "mean_cost": sum(a["c"]) / n_tot, "gross": _blank(), "net": _blank()}
            if n_tot >= MIN_N and ndays >= MIN_DAYS:
                r["gross"].update(research.interval(a["g"], a["n"], block=block, reps=reps))
                r["net"].update(research.interval(net_s, a["n"], block=block, reps=reps))
            else:
                r["gross"]["point"], r["net"]["point"] = sum(a["g"]) / n_tot, sum(net_s) / n_tot
            out.setdefault(tag, {})[h] = r
            keys.append((tag, h))
    for basis in ("gross", "net"):
        for (tag, h), q in zip(keys, research.bh_qvalues([out[t][k][basis]["p"] for t, k in keys])):
            out[tag][h][basis]["q"] = q
    for by_h in out.values():
        for r in by_h.values():
            r["verdict"] = verdict(r)
    return out


def _sql(h: int) -> str:
    """One horizon: per (tag, day, liquid) the episode count, the sum of winsorized excess returns and the sum of costs.
    `h` comes from HORIZONS, never from user input; the values reach Postgres as parameters."""
    c = f"ret2_h{h}"
    from .engine import EVAL_SOURCE

    return f"""
WITH pc AS (
  SELECT session_date, percentile_cont(%(wlo)s) WITHIN GROUP (ORDER BY r{h}) AS lo,
         percentile_cont(%(whi)s) WITHIN GROUP (ORDER BY r{h}) AS hi
  FROM ret2_daily WHERE r{h} IS NOT NULL GROUP BY 1
),
lq AS (   -- the liquid scope's own market: the average return of the stocks that traded >= %(liq)s that day (same threshold as p.value below)
  SELECT session_date, avg(r{h}) AS m FROM ret2_daily WHERE r{h} IS NOT NULL AND value >= %(liq)s GROUP BY 1
)
SELECT e.tag, e.session_date, (p.value >= %(liq)s) AS liq, count(*),
       sum(LEAST(GREATEST(e.{c}, pc.lo), pc.hi) - m.{c}_all),
       sum(LEAST(%(cap)s, %(fee)s
             + (CASE WHEN p.close < 200 THEN 1 WHEN p.close < 500 THEN 2 WHEN p.close < 2000 THEN 5 WHEN p.close < 5000 THEN 10 ELSE 25 END) / p.close
             + 2 * %(kappa)s * COALESCE(sc.atr14 / p.close, 0.03) * sqrt(%(qty)s / GREATEST(p.value, 1)))),
       sum(e.{c}), sum(m.{c}_all),
       COALESCE(sum(LEAST(GREATEST(e.{c}, pc.lo), pc.hi) - lq.m) FILTER (WHERE p.value >= %(liq)s), 0),
       COALESCE(sum(lq.m) FILTER (WHERE p.value >= %(liq)s), 0)
FROM {edge.episodes_source(edge.insample_source(EVAL_SOURCE))} e
JOIN market_breadth2 m ON m.session_date = e.session_date
JOIN pc ON pc.session_date = e.session_date
LEFT JOIN lq ON lq.session_date = e.session_date
JOIN price_bars p ON p.session_date = e.session_date AND p.ticker = e.ticker
LEFT JOIN signal_components sc ON sc.session_date = e.session_date AND sc.ticker = e.ticker
WHERE e.{c} IS NOT NULL AND m.{c}_all IS NOT NULL AND p.close > 0
GROUP BY 1, 2, 3
"""


def load_series():
    """(calendar, {h: [(tag, day, liquid, n, g, c)]}). READ-ONLY."""
    from .db import connect

    params = {"liq": research.LIQUID_VALUE_IDR, "cap": research.COST_CAP, "fee": research.FEE, "kappa": research.KAPPA,
              "qty": research.QTY_IDR, "wlo": research.WINSOR, "whi": 1 - research.WINSOR}
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT set_config('work_mem', %s, true)", (research.work_mem(),))
        cur.execute("SELECT session_date FROM market_breadth2 ORDER BY session_date")
        calendar = [r[0] for r in cur.fetchall()]
        rows = {}
        for h in HORIZONS:
            cur.execute(_sql(h), params)
            rows[h] = [(t, d, bool(lq), int(n), float(g), float(c), float(r), float(mk), float(gl), float(mkl))
                       for t, d, lq, n, g, c, r, mk, gl, mkl in cur.fetchall()]
    return calendar, rows


def arrays(calendar: list[date], rows: dict, *, scope: str) -> dict:
    """{tag: {h: {"n", "g", "c", "r", "mk": per-day lists}}}; r = sum of raw returns, mk = sum of the market's return.
    Rows are (tag, day, liquid, n, g, c, r, mk, g_liq, mk_liq): the liquid scope reads `g_liq` / `mk_liq` (excess and market return
    against the liquid stocks only; 0 on rows that are not liquid, which that scope drops anyway), every other scope reads `g` / `mk`."""
    pos = {d: i for i, d in enumerate(calendar)}
    per: dict[str, dict] = {}
    for h, lst in rows.items():
        for tag, day, liq, n, g, c, r, mk, g_liq, mk_liq in lst:
            if day not in pos or (scope == "liquid" and not liq):
                continue
            if scope == "liquid":
                g, mk = g_liq, mk_liq
            a = per.setdefault(tag, {}).setdefault(h, {k: [0.0] * len(calendar) for k in ("n", "g", "c", "r", "mk")})
            i = pos[day]
            a["n"][i] += n
            a["g"][i] += g
            a["c"][i] += c
            a["r"][i] += r
            a["mk"][i] += mk
    return per


PORTFOLIO_HORIZONS = (5, 10)      # H+1 would roll the whole book every session: all cost, no information


def portfolios(per: dict) -> dict:
    """{tag: {h: portfolio block}} for PORTFOLIO_HORIZONS (see edge_portfolio.portfolio)."""
    out: dict[str, dict] = {}
    for tag, by_h in per.items():
        for h in PORTFOLIO_HORIZONS:
            a = by_h.get(h)
            blk = edge_portfolio.portfolio(a["n"], a["r"], a["c"], a["mk"], h) if a else None
            if blk:
                out.setdefault(tag, {})[h] = blk
    return out


def run(*, reps: int = research.REPS) -> dict:
    calendar, rows = load_series()
    results, family, books = {}, {}, {}
    for scope in SCOPES:
        per = arrays(calendar, rows, scope=scope)
        results[scope] = analyze(calendar, per, reps=reps)
        books[scope] = portfolios(per)
        family[scope] = sum(1 for by_h in results[scope].values() for r in by_h.values() if r["gross"]["p"] is not None)
    from .engine import FREEZE_SINCE

    return {"window": [calendar[0].isoformat(), calendar[-1].isoformat()] if calendar else None,
            "in_sample_before": FREEZE_SINCE.isoformat(), "portfolio": books,
            "params": {"block": research.BLOCK, "reps": reps, "alpha": research.ALPHA, "q_max": Q_MAX, "min_n": MIN_N,
                       "min_days": MIN_DAYS, "basis": BASIS, "fee": research.FEE, "kappa": research.KAPPA,
                       "qty_idr": research.QTY_IDR, "winsor": research.WINSOR, "liquid_idr": research.LIQUID_VALUE_IDR,
                       "benchmark": {"all": "all stocks", "liquid": "liquid stocks"}},
            "family_size": family, "results": results}


def save_snapshot(payload: dict) -> None:
    import json

    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
            "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
            (SNAPSHOT_NAME, json.dumps(payload)))


def load_snapshot():
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT payload, computed_at FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
    return (row[0], row[1]) if row else None


def snapshot_stamp() -> str:
    """When the saved snapshot was written ('' if none): a cheap change token, so a page cache can tell that a new snapshot has
    landed even though the tables it also watches did not move."""
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT computed_at FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
    return str(row[0]) if row else ""


def format_portfolio(payload: dict, scope: str = "all") -> str:
    """The rolling-portfolio results as text: one line per pattern and horizon."""
    f = lambda x: "    n/a" if x is None else f"{x * 100:+6.1f}%"  # noqa: E731
    lines = [f"Rolling portfolio [{scope}] (see edge_portfolio.py: exits booked on exit days, no capacity check)",
             f"{'tag':26} {'H':>3} {'total':>7} {'annual':>7} {'maxDD':>7} {'DD days':>7} {'mkt maxDD':>9} {'worst cohort':>12}"]
    for tag, by_h in sorted((payload.get("portfolio", {}).get(scope) or {}).items()):
        for h in sorted(by_h, key=int):
            b = by_h[h]
            s, m = b["strategy"], b["market"]
            lines.append(f"{tag:26} {h:>3} {f(s['total'])} {f(s['annual'])} {f(s['max_dd'])} {s['dd_days'] or 0:>7} {f(m['max_dd']):>9} {f(b['worst_cohort']):>12}")
    return "\n".join(lines)


def format_text(payload: dict, scope: str = "all") -> str:
    lines = [f"Edge inference [{scope}]: {payload['family_size'].get(scope)} tests (pattern x horizon), BH over all of them; basis: {payload['params']['basis']}",
             f"{'tag':26} {'H':>3} {'n':>7} {'days':>5} {'cost':>6} {'gross':>8} {'q_g':>6} {'net':>8} {'net low':>8} {'net high':>9} {'q_net':>6}  verdict"]
    f = lambda x: "     n/a" if x is None else f"{x * 100:+7.2f}%"  # noqa: E731
    g = lambda x: "   n/a" if x is None else f"{x:6.3f}"  # noqa: E731
    for tag, by_h in sorted(payload["results"][scope].items()):
        for h in sorted(by_h, key=int):
            r = by_h[h]
            lines.append(f"{tag:26} {h:>3} {r['n']:>7} {r['days']:>5} {r['mean_cost'] * 100:5.2f}% {f(r['gross']['point'])} {g(r['gross']['q'])} "
                         f"{f(r['net']['point'])} {f(r['net']['lo'])} {f(r['net']['hi'])} {g(r['net']['q'])}  {r['verdict']}")
    return "\n".join(lines)
