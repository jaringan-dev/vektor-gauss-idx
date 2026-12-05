"""The first forward evaluation, exactly as FORWARD-REGISTER.md §2-§6 pre-registered it (written 5 Dec 2026, owner's request).

Run ONCE, at or after the first evaluation date (§5: 65 exchange sessions from the 9 Nov 2026 clock, 15 Feb 2027). Before that date
`vg forward-eval` runs every step but prints only sample sizes, never an edge or a class (§5: no claim about the forward test before
then). Nothing here writes to the database.

What the register fixes, and where it is done below:
  §3 sample       signal_snapshot rows on/after FREEZE_SINCE, captured before 08:00 WIB the next calendar day, restarted tags only from
                  their restart version (ruleset.forward_restart_sql), retired tags never (ruleset.verdict_retired_sql)        -> load()
  §3 universe P   traded value on t >= Rp5 billion AND close >= Rp100 AND a 5-session return (r5 v2)                        -> universe()
  §3 universe S   every traded stock with r5, r5 clipped per day at the 1st and 99th percentile (sensitivity)               -> universe()
  §3 benchmarks   B2 (decision): mean r5 of the same day's universe stocks WITHOUT the tag in the same 5-session price-direction
                  class (up > +2%, down < -2%, flat), a signal with fewer than 5 such peers is dropped; B1: the whole universe
                  without the tag; B3: the same traded-value tercile. B1 and B3 are reported, they decide nothing            -> edges()
  §3 costs        A 0.4%; B 0.4% + one tick / price; C = B + 2 x 0.5 x 0.03 x sqrt(Rp100m / traded value)                -> costs()
  §4 statistic    daily edge sums / signal counts, circular block bootstrap over DAYS, 2,000 reps, seed 20261111, 95% percentile
                  interval, two-sided p = 2 x min(P*(<= 0), P*(>= 0)); block 5 days below 120 signal days, else 20; blocks
                  5/10/20 all reported; Benjamini-Hochberg over the 17 family tags on the decision metric              -> stat()
  §5 sample min   >= 300 signals AND >= 60 signal days, else Inconclusive                                                  -> classify()
  §6 classes      Supported / Promising but unproven / No robust evidence / Inconclusive / Invalid test                   -> classify()

r5 is computed here with `outcomes2`'s own SQL (the same grid and the same return expression, text reused, not copied), with one
difference: a row gets its 5-session return as soon as session t+5 exists. `outcomes2.backfill` waits for t+10 because it fills every
horizon at once, which would leave the last 10 sessions of any window without r5 and push the first possible verdict from the 65th
session (§5: 60 sessions + 5 for r5, 15 Feb 2027) to the 70th (22 Feb 2027). Checked on 5 Dec 2026: on every stock-day both have,
the two r5 are identical (0 differences); `outcomes2.py` itself is not changed (observation mode).

Two readings of the register, fixed by the owner as FORWARD-REGISTER.md amendment A3 (5 Dec 2026) before any edge was printed:
  * §6 "Promising: the interval does not contain 0, direction consistent": read as the WHOLE interval above 0 (the buy direction,
    the only one §2's economic test and §6's "Supported" can reach). A tag whose whole interval is below 0 with q < 0.10 is "No robust
    evidence" with `negative_consistent` set: §6 records a consistent negative edge as information, not as a strategy.
  * The sample minimum is counted on the decision sample (universe P, signals that kept a B2 benchmark), the sample the verdict uses.
"""

from __future__ import annotations

import math
import statistics
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import research, ruleset
from .engine import FREEZE_SINCE, PRICE_FLAT_BAND

WIB = ZoneInfo("Asia/Jakarta")

# ---- §2: the family of 17 hypotheses, and the exploratory appendix ------------------------------------------------------------
FAMILY: tuple[str, ...] = (
    "AKUM-ASING", "DISTRIBUSI-ASING", "MARKUP", "MARKDOWN", "FLOAT-ASING-PADAT", "TIKET-BESAR-AKUM", "TIKET-KECIL-MARKUP",
    "CROSSING-TINGGI", "KSEI2-INST-AKUM", "KSEI2-RITEL-EXIT", "BROKER2-ASING-AKUM", "BROKER2-DOMISILI-KONFIRM", "FOREIGN-INST2",
    "DOM-RETAIL2", "AKUM-NETRAL-WASH", "BANDAR-CANDIDATE", "INSIDER2-AKUM",
)
# Outside the family, measure declared broken (BL-04): reported as "Invalid test". Retired tags (A1) are not reported at all.
APPENDIX: tuple[str, ...] = tuple(t for t in ("KSEI-INST-AKUM", "KSEI-RITEL-EXIT", "BROKER-ASING-AKUM", "FOREIGN-INST", "DOM-RETAIL",
                                              "INSIDER-AKUM") if t not in ruleset.VERDICT_RETIRED)

# ---- §3 ----------------------------------------------------------------------------------------------------------------------
LIQUID_VALUE_IDR = 5_000_000_000
MIN_CLOSE = 100
FLAT_BAND = PRICE_FLAT_BAND          # 0.02: the engine's own 5-session direction band, the same "+2% / -2%" the register names
MIN_PEERS = 5
WINSOR = (0.01, 0.99)
FEE = 0.004                          # cost A
IMPACT_K, IMPACT_SIGMA, ORDER_IDR = 0.5, 0.03, 100_000_000

# ---- §4 ----------------------------------------------------------------------------------------------------------------------
REPS = 2000
SEED = 20261111
BLOCK_SHORT, BLOCK_LONG, BLOCK_SWITCH_DAYS = 5, 20, 120
SENSITIVITY_BLOCKS = (5, 10, 20)
AUTOCORR_LAGS = (1, 5, 10, 20)
REGIME_WINDOW, REGIME_BAND = 60, 0.03

# ---- §5 / §6 -----------------------------------------------------------------------------------------------------------------
MIN_SIGNALS = 300
MIN_SIGNAL_DAYS = 60
Q_MAX = 0.10
FIRST_EVAL_SESSIONS = 60 + 5         # 60 sessions of signals plus 5 for the last 5-session return (§5)

SUPPORTED, PROMISING, NO_EVIDENCE, INCONCLUSIVE, INVALID = (
    "Supported (forward)", "Promising but unproven", "No robust evidence", "Inconclusive", "Invalid test")


def first_eval_date(since: date = FREEZE_SINCE) -> date:
    """§5: the earliest first evaluation, the 65th exchange session from the clock start (the home page counts it the same way)."""
    from .web.home import nth_session
    return nth_session(since, FIRST_EVAL_SESSIONS)


# ---- pure pieces (unit-tested) -----------------------------------------------------------------------------------------------

def direction_class(chg5: float | None) -> str | None:
    """§3 B2: the 5-session price direction class, 'up' above +2%, 'down' below -2%, 'flat' between; None when unknown."""
    if chg5 is None:
        return None
    return "up" if chg5 > FLAT_BAND else "down" if chg5 < -FLAT_BAND else "flat"


def costs(price: float, value: float) -> tuple[float, float, float]:
    """§3 cost scenarios (A, B, C) for one round trip at `price` on a day that traded `value` rupiah."""
    a = FEE
    b = a + research.tick_size(price) / price
    c = b + 2 * IMPACT_K * IMPACT_SIGMA * math.sqrt(ORDER_IDR / value) if value > 0 else math.inf
    return a, b, c


def block_for(signal_days: int) -> int:
    """§4 [DRAF]: 5-day blocks below 120 signal days, 20-day blocks from 120."""
    return BLOCK_SHORT if signal_days < BLOCK_SWITCH_DAYS else BLOCK_LONG


def p_two_sided(boot: list[float], null: float = 0.0) -> float | None:
    """§4: p = 2 x min(P*(<= null), P*(>= null)) over the bootstrap distribution, capped at 1."""
    if not boot:
        return None
    below = sum(1 for b in boot if b <= null) / len(boot)
    above = sum(1 for b in boot if b >= null) / len(boot)
    return min(1.0, 2 * min(below, above))


def stat(sums: list[float], counts: list[float], *, block: int, reps: int = REPS, seed: int = SEED) -> dict:
    """§4: Σ edge / Σ n over the day series, its 95% percentile interval from the circular block bootstrap over days, and p."""
    n = sum(counts)
    if n <= 0:
        return {"point": None, "lo": None, "hi": None, "p": None, "block": block}
    boot = sorted(research.block_bootstrap(sums, counts, block=block, reps=reps, seed=seed))
    out = {"point": sum(sums) / n, "lo": None, "hi": None, "p": p_two_sided(boot), "block": block}
    if boot:
        out["lo"], out["hi"] = research.percentile(boot, 0.025), research.percentile(boot, 0.975)
    return out


def winsorize(values: list[float], lo_q: float = WINSOR[0], hi_q: float = WINSOR[1]) -> list[float]:
    """Clip one day's cross-section at its `lo_q` and `hi_q` percentiles (§3 universe S)."""
    if len(values) < 3:
        return list(values)
    s = sorted(values)
    lo, hi = research.percentile(s, lo_q), research.percentile(s, hi_q)
    return [min(max(v, lo), hi) for v in values]


@dataclass(frozen=True)
class Row:
    """One stock on one day of a universe: its 5-session return and what the benchmarks and costs need."""
    ticker: str
    r5: float
    value: float
    close: float
    cls: str | None          # 5-session direction class
    tercile: int             # traded-value tercile of that day's universe (0 lowest)


def universe(rows: list[tuple[str, float | None, float | None, float | None, float | None]], which: str = "P") -> list[Row]:
    """One day's universe from (ticker, r5, value, close, chg5) rows. P: value >= Rp5bn, close >= Rp100, r5 known (§3). S: every row
    with r5, r5 clipped at that day's 1st/99th percentile."""
    keep = [(t, float(r5), float(v or 0), float(c or 0), chg) for t, r5, v, c, chg in rows if r5 is not None]
    if which == "P":
        keep = [k for k in keep if k[2] >= LIQUID_VALUE_IDR and k[3] >= MIN_CLOSE]
    elif which == "S":
        clipped = winsorize([k[1] for k in keep])
        keep = [(t, r, v, c, chg) for (t, _r, v, c, chg), r in zip(keep, clipped)]
    else:
        raise ValueError(which)
    order = sorted(range(len(keep)), key=lambda i: keep[i][2])
    terc = [0] * len(keep)
    for rank, i in enumerate(order):
        terc[i] = min(2, rank * 3 // max(1, len(keep)))
    return [Row(t, r, v, c, direction_class(None if chg is None else float(chg)), terc[i]) for i, (t, r, v, c, chg) in enumerate(keep)]


@dataclass
class Signal:
    day: date
    ticker: str
    r5: float
    bench: float             # the benchmark's mean r5
    peer_hit: float          # share of the benchmark's peers with r5 > 0
    cost: tuple[float, float, float]

    @property
    def edge(self) -> float:
        return self.r5 - self.bench


def edges(day: date, uni: list[Row], members: set[str], bench: str = "B2") -> tuple[list[Signal], int]:
    """The day's tagged signals in `uni` with their benchmark (B1 / B2 / B3, §3). Returns (signals, dropped for < 5 peers)."""
    def key(r: Row):
        return None if bench == "B1" else r.cls if bench == "B2" else r.tercile
    groups: dict = defaultdict(list)
    for r in uni:
        if r.ticker not in members:
            k = key(r)
            if bench != "B2" or k is not None:
                groups[k].append(r.r5)
    out, dropped = [], 0
    for r in uni:
        if r.ticker not in members:
            continue
        k = key(r)
        peers = groups.get(k, []) if (bench != "B2" or k is not None) else []
        if len(peers) < MIN_PEERS:
            dropped += 1
            continue
        out.append(Signal(day, r.ticker, r.r5, sum(peers) / len(peers), sum(1 for p in peers if p > 0) / len(peers),
                          costs(r.close, r.value)))
    return out, dropped


def day_series(days: list[date], signals: list[Signal]) -> tuple[list[float], list[float]]:
    """Per day of `days` (every session of the window, days without a signal give 0 / 0): Σ edge and n."""
    s, n = defaultdict(float), defaultdict(int)
    for g in signals:
        s[g.day] += g.edge
        n[g.day] += 1
    return [s[d] for d in days], [float(n[d]) for d in days]


def autocorr(x: list[float | None], lag: int) -> float | None:
    """Lag-`lag` autocorrelation of a series with gaps (None): only pairs where both ends exist; None below 3 pairs."""
    pairs = [(x[i], x[i + lag]) for i in range(len(x) - lag) if x[i] is not None and x[i + lag] is not None]
    if len(pairs) < 3:
        return None
    a, b = [p[0] for p in pairs], [p[1] for p in pairs]
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    va, vb = sum((v - ma) ** 2 for v in a), sum((v - mb) ** 2 for v in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((p - ma) * (q - mb) for p, q in pairs) / math.sqrt(va * vb)


def overlap(days: list[date], signals: list[Signal]) -> float | None:
    """Average share of a day's signalled stocks that the tag also flagged on the previous session (§4 membership overlap)."""
    by_day: dict[date, set[str]] = defaultdict(set)
    for g in signals:
        by_day[g.day].add(g.ticker)
    shares = [len(by_day[d] & by_day[p]) / len(by_day[d]) for p, d in zip(days, days[1:]) if by_day[d]]
    return sum(shares) / len(shares) if shares else None


def regime_of(days: list[date], index_close: dict[date, float]) -> dict[date, str]:
    """§4: the COMPOSITE's trailing 60-session trend on each day, 'up' above +3%, 'down' below -3%, else 'flat' (as research.py)."""
    idx = sorted(index_close)
    pos = {d: i for i, d in enumerate(idx)}
    out = {}
    for d in days:
        i = pos.get(d)
        if i is None or i < REGIME_WINDOW or not index_close[idx[i - REGIME_WINDOW]]:
            out[d] = "flat"
            continue
        r = index_close[d] / index_close[idx[i - REGIME_WINDOW]] - 1
        out[d] = "up" if r > REGIME_BAND else "down" if r < -REGIME_BAND else "flat"
    return out


def classify(tag: str, n: int, signal_days: int, lo: float | None, hi: float | None, q: float | None, cost_b: float | None) -> dict:
    """§5 + §6 for one tag, with amendment A3: 'Promising' = the whole interval above 0; a whole interval below 0 with q < 0.10 is
    No robust evidence flagged `negative_consistent`. `n` and `signal_days` are the decision sample's (A3 point 2)."""
    neg = bool(hi is not None and hi < 0 and q is not None and q < Q_MAX)
    if tag in APPENDIX:
        return {"class": INVALID, "negative_consistent": neg}
    if n < MIN_SIGNALS or signal_days < MIN_SIGNAL_DAYS:
        return {"class": INCONCLUSIVE, "negative_consistent": False}
    if lo is not None and q is not None and q < Q_MAX and cost_b is not None and lo > cost_b:
        return {"class": SUPPORTED, "negative_consistent": False}
    if lo is not None and q is not None and q < Q_MAX and lo > 0:
        return {"class": PROMISING, "negative_consistent": False}
    return {"class": NO_EVIDENCE, "negative_consistent": neg}


def _quantiles(vals: list[float]) -> dict:
    if not vals:
        return {}
    s = sorted(vals)
    return {f"q{int(q * 100):02d}": research.percentile(s, q) for q in (0.05, 0.25, 0.75, 0.95)}


# ---- the evaluation (pure: works on loaded data) -------------------------------------------------------------------------------

@dataclass
class Data:
    """What `load()` reads: the window's sessions, each day's raw rows, tag members per day, and the COMPOSITE closes."""
    days: list[date]
    rows: dict[date, list[tuple]]
    members: dict[str, dict[date, set[str]]]
    index_close: dict[date, float] = field(default_factory=dict)
    clock_start: dict[str, date] = field(default_factory=dict)


def universes(data: Data) -> tuple[dict, dict]:
    """Universe P and universe S of every session of the window (built once, shared by every tag)."""
    return ({d: universe(data.rows.get(d, []), "P") for d in data.days}, {d: universe(data.rows.get(d, []), "S") for d in data.days})


def evaluate_tag(tag: str, data: Data, uni_p: dict, uni_s: dict, *, reps: int = REPS, seed: int = SEED) -> dict:
    mem = data.members.get(tag, {})

    def collect(uni, bench):
        sig, drop = [], 0
        for d in data.days:
            s, k = edges(d, uni[d], mem.get(d, set()), bench)
            sig += s
            drop += k
        return sig, drop

    decision, dropped = collect(uni_p, "B2")
    sums, counts = day_series(data.days, decision)
    sig_days = sum(1 for c in counts if c > 0)
    blk = block_for(sig_days)
    main = stat(sums, counts, block=blk, reps=reps, seed=seed)
    cost_mean = [sum(g.cost[i] for g in decision) / len(decision) if decision else None for i in range(3)]

    def other(uni, bench):
        sg, _ = collect(uni, bench)
        s2, c2 = day_series(data.days, sg)
        return {"n": len(sg), **stat(s2, c2, block=blk, reps=reps, seed=seed)}

    regime = regime_of(data.days, data.index_close)
    by_reg: dict[str, list[float]] = {"up": [], "flat": [], "down": []}
    for g in decision:
        by_reg[regime[g.day]].append(g.edge)
    daily_mean = [(s / c) if c else None for s, c in zip(sums, counts)]
    ev = [g.edge for g in decision]
    return {
        "tag": tag, "family": tag in FAMILY, "clock_start": data.clock_start.get(tag),
        "n": len(decision), "signal_days": sig_days, "dropped_few_peers": dropped,
        "n_raw": sum(len(v) for v in mem.values()),
        "decision": main,                                                    # universe P, B2, r5
        "sensitivity_blocks": {b: stat(sums, counts, block=b, reps=reps, seed=seed) for b in SENSITIVITY_BLOCKS},
        "B1": other(uni_p, "B1"), "B3": other(uni_p, "B3"), "S_B2": other(uni_s, "B2"),
        "cost_mean": dict(zip("ABC", cost_mean)),
        "mean_edge": main["point"], "median_edge": statistics.median(ev) if ev else None, **_quantiles(ev),
        "hit_rate": (sum(1 for g in decision if g.r5 > 0) / len(decision)) if decision else None,
        "peer_hit_rate": (sum(g.peer_hit for g in decision) / len(decision)) if decision else None,
        "autocorr": {lag: autocorr(daily_mean, lag) for lag in AUTOCORR_LAGS},
        "overlap_prev_day": overlap(data.days, decision),
        "regime": {k: {"n": len(v), "edge": (sum(v) / len(v)) if v else None} for k, v in by_reg.items()},
    }


def evaluate(data: Data, *, reps: int = REPS, seed: int = SEED) -> list[dict]:
    """Every family and appendix tag, BH over the family's decision p-values, then the §6 class."""
    uni_p, uni_s = universes(data)
    out = [evaluate_tag(t, data, uni_p, uni_s, reps=reps, seed=seed) for t in FAMILY + APPENDIX]
    fam = [r for r in out if r["family"]]
    for r, q in zip(fam, research.bh_qvalues([r["decision"]["p"] for r in fam])):
        r["q"] = q
    for r in out:
        r.setdefault("q", None)
        d = r["decision"]
        r.update(classify(r["tag"], r["n"], r["signal_days"], d["lo"], d["hi"], r["q"], r["cost_mean"]["B"]))
    return out


# ---- database (read-only) ------------------------------------------------------------------------------------------------------

def returns_sql() -> str:
    """`outcomes2._RETURNS` with only its horizon gate moved from t+10 to t+5 (see the module docstring). Fails loudly if outcomes2's
    text ever changes, so the evaluation can never silently drift from the formula the site and the snapshot use."""
    from . import outcomes2
    gate10 = "t0.rn + 10 <= (SELECT max(rn) FROM o2_grid)"
    if outcomes2._RETURNS.count(gate10) != 1:
        raise RuntimeError("outcomes2._RETURNS no longer has its t+10 gate; check forward_eval.returns_sql against it")
    return outcomes2._RETURNS.replace(gate10, "t0.rn + 5 <= (SELECT max(rn) FROM o2_grid)")


def load(until: date | None = None) -> Data:
    """Read the forward window: sessions from FREEZE_SINCE whose 5-session return exists (up to `until`), the universe rows of those
    days, the §3 forward sample per tag, and the COMPOSITE closes. Reads only; the one thing it creates is `outcomes2`'s session-local
    TEMP grid, dropped at the end of the transaction, which is rolled back."""
    from . import outcomes2
    from .db import connect

    params: dict = {"since": FREEZE_SINCE, "until": until or date(9999, 12, 31)}
    with connect() as conn, conn.cursor() as cur:
        cur.execute(outcomes2._grid_sql())
        for stmt in outcomes2._GRID_INDEXES:
            cur.execute(stmt)
        # every stock-day that traded (volume > 0, close > 0): the same rows outcomes2 puts in ret2_daily
        cur.execute(
            f"""SELECT r.session_date, r.ticker, r.r5, r.value0, p.close, sc.price_chg_5d
               FROM ({returns_sql()} AND t0.volume > 0 AND t0.close > 0) r JOIN price_bars p USING (session_date, ticker)
               LEFT JOIN signal_components sc USING (session_date, ticker)
               WHERE r.session_date BETWEEN %(since)s AND %(until)s""", params)
        rows: dict[date, list[tuple]] = defaultdict(list)
        for d, t, r5, v, c, chg in cur.fetchall():
            rows[d].append((t, None if r5 is None else float(r5), None if v is None else float(v), None if c is None else float(c),
                            None if chg is None else float(chg)))
        days = sorted(d for d, rs in rows.items() if any(x[1] is not None for x in rs))
        cur.execute(
            f"""SELECT ss.tag, ss.session_date, ss.ticker FROM signal_snapshot ss
                WHERE ss.session_date BETWEEN %(since)s AND %(until)s
                  AND ss.captured_at <= ((ss.session_date + 1)::timestamp + interval '8 hours') AT TIME ZONE 'Asia/Jakarta'
                  AND {ruleset.forward_restart_sql("ss")} AND {ruleset.verdict_retired_sql("ss.tag")}""", params)
        members: dict[str, dict[date, set[str]]] = defaultdict(lambda: defaultdict(set))
        start: dict[str, date] = {}
        for tag, d, t in cur.fetchall():
            members[tag][d].add(t)
            start[tag] = min(start.get(tag, d), d)
        cur.execute("SELECT session_date, close FROM index_bars WHERE index_code = 'COMPOSITE' AND close > 0")
        index_close = {d: float(c) for d, c in cur.fetchall()}
        conn.rollback()
    return Data(days, dict(rows), {k: dict(v) for k, v in members.items()}, index_close, start)


# ---- report ----------------------------------------------------------------------------------------------------------------------

def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:+.2f}%"


def _num(v: float | None) -> str:
    return "—" if v is None else f"{v:.4f}"


def _commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5,
                              cwd=Path(__file__).resolve().parent).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def header(data: Data, until: date | None, today: date) -> dict:
    return {"register": "FORWARD-REGISTER.md", "ruleset_version": ruleset.RULESET_VERSION, "fingerprint": ruleset.fingerprint(),
            "commit": _commit(), "run_at": datetime.now(WIB).isoformat(timespec="seconds"), "today": today.isoformat(),
            "first_eval_date": first_eval_date().isoformat(), "window": [FREEZE_SINCE.isoformat(),
                                                                        data.days[-1].isoformat() if data.days else None],
            "until": until.isoformat() if until else None, "reps": REPS, "seed": SEED, "sessions_with_r5": len(data.days)}


def window_warning(head: dict) -> list[str]:
    """No tag can reach 60 signal days before the window holds 60 sessions with a 5-session return (the 65th session from the clock:
    the last 5 sessions never have one yet). Said in every report, never hidden."""
    n = head.get("sessions_with_r5") or 0
    if n >= MIN_SIGNAL_DAYS:
        return []
    return [f"**Too early for any verdict:** the window has {n} sessions with a 5-session return, fewer than the {MIN_SIGNAL_DAYS} signal "
            "days of §5, so every tag is Inconclusive. A 5-session return exists once session t+5 does (the last 5 sessions of a "
            "window never have one), so 60 sessions need the 65th session from the clock start.", ""]


def sample_markdown(head: dict, results: list[dict]) -> str:
    """Before the first evaluation date: sample sizes only (§5)."""
    lines = [f"# Forward evaluation: sample status only ({head['today']})", "",
             f"The first evaluation is allowed from **{head['first_eval_date']}** (FORWARD-REGISTER.md §5). Until then this prints no edge,",
             "interval, p-value or class.", "",
             f"Window {head['window'][0]} .. {head['window'][1]} (last session with a 5-session return) · ruleset {head['ruleset_version']}"
             f" · commit {head['commit']} · {head['sessions_with_r5']} sessions with a 5-session return", "",
             *window_warning(head),
             "| tag | family | clock from | signals (P, with B2) | signal days | dropped (< 5 peers) | rows captured (also days without r5 yet) |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['tag']} | {'yes' if r['family'] else 'appendix'} | {r['clock_start'] or '—'} | {r['n']} | {r['signal_days']} |"
                     f" {r['dropped_few_peers']} | {r['n_raw']} |")
    lines += ["", f"Sample minimum: {MIN_SIGNALS} signals on {MIN_SIGNAL_DAYS} signal days."]
    return "\n".join(lines)


def markdown(head: dict, results: list[dict]) -> str:
    lines = [f"# First forward evaluation ({head['today']})", "",
             f"FORWARD-REGISTER.md §2-§6 · ruleset {head['ruleset_version']} (`{head['fingerprint'][:12]}…`) · commit {head['commit']} ·"
             f" window {head['window'][0]} .. {head['window'][1]} · {head['reps']} bootstrap reps, seed {head['seed']}", "",
             "Decision metric: universe P, benchmark B2, 5-session return. q = Benjamini-Hochberg over the 17 family tags.",
             "Readings of amendment A3: Promising = the whole interval above 0; n and days are the decision sample (universe P, with a B2 "
             "benchmark).", "",
             *window_warning(head),
             "| tag | class | n | days | edge B2 | 95% interval | block | p | q | mean cost B | B1 | B3 | S (B2) |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        d = r["decision"]
        neg = " (consistent negative edge: information, not a strategy)" if r["negative_consistent"] else ""
        lines.append(f"| {r['tag']} | {r['class']}{neg} | {r['n']} | {r['signal_days']} | {_pct(d['point'])} |"
                     f" {_pct(d['lo'])} .. {_pct(d['hi'])} | {d['block']} | {_num(d['p'])} |"
                     f" {_num(r['q'])} | {_pct(r['cost_mean']['B'])} | {_pct(r['B1']['point'])} |"
                     f" {_pct(r['B3']['point'])} | {_pct(r['S_B2']['point'])} |")
    lines += ["", "Block-length sensitivity (decision metric; the decision uses the block in the table above):", "",
              "| tag | block 5 | block 10 | block 20 |", "|---|---|---|---|"]
    for r in results:
        cells = [f"{_pct(s['lo'])} .. {_pct(s['hi'])}" for s in (r["sensitivity_blocks"][b] for b in SENSITIVITY_BLOCKS)]
        lines.append(f"| {r['tag']} | " + " | ".join(cells) + " |")
    lines += ["", "\"Supported (forward)\" means at most: the edge held after costs on data after 9 Nov 2026 for one family of 17",
              "hypotheses; not a guarantee and not a recommendation (FORWARD-REGISTER.md §6). Full numbers in the JSON."]
    return "\n".join(lines)
