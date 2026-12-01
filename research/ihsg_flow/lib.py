"""Pure functions for PRAREGISTRASI-UJI-IHSG-DRAF.md (frozen by commit 3614d1b). No database, no network: input is the daily CSV from
`export_daily.sql`. Every definition below is copied from the frozen text; nothing is tuned.

Timing: a feature on day t uses data up to the close of t. Return R_h(t) = IHSG[t+1+h] / IHSG[t+1] - 1 (enter at the close of t+1).
"""

from __future__ import annotations

import csv
import math
import os
import random
import statistics
import sys
from dataclasses import dataclass
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from vg import (
    research,  # block bootstrap constants and percentile; the frozen test uses the same SEED / REPS / ALPHA
)

REPS, SEED, ALPHA = research.REPS, research.SEED, research.ALPHA
MIN_EFF_BLOCKS, HURDLE_NET = research.MIN_EFF_BLOCKS, research.HURDLE_NET
Z_WINDOW = 120
DEV_END = date(2025, 12, 31)          # development: <= this day; holdout: 2026-01-02 .. 2026-11-30
HOLD_START = date(2026, 1, 1)
FORWARD_SINCE = date(2026, 12, 1)      # PRAREGISTRASI-UJI-IHSG-H1-KEDEPAN-DRAF.md (frozen by ad9ce1e): first session after the data of the earlier test
FORWARD_RULES = ("PRAREGISTRASI-UJI-IHSG-H1-KEDEPAN-DRAF.md", "ad9ce1e")
FORWARD_HYPOTHESIS = "H1 asing masuk"
COSTS = (0.0030, 0.0015, 0.0060)       # round trip: base case, then the two sensitivities
PLACEBO_PERMS = 1000


@dataclass
class Day:
    date: date
    ihsg: float
    f: float | None          # net foreign IDR, sum over stocks
    v: float | None          # traded value of the same stocks (normaliser V_t)
    n_liquid: int
    n_up: int
    retail: float | None


def _f(x: str) -> float | None:
    return float(x) if x not in ("", None) else None


def load_csv(path: str) -> list[Day]:
    with open(path, newline="") as fh:
        return [Day(date.fromisoformat(r["session_date"]), float(r["ihsg"]), _f(r["f_net"]), _f(r["v_flow"]),
                    int(r["n_liquid"] or 0), int(r["n_up"] or 0), _f(r["retail"])) for r in csv.DictReader(fh)]


# ---------------------------------------------------------------------------------------------------------------- features

def zscore(series: list, t: int, window: int = Z_WINDOW) -> float | None:
    """(x_t - mean) / sd over the `window` sessions BEFORE t (t itself is not in the window); None when anything is missing or sd = 0."""
    if t < window or series[t] is None:
        return None
    w = series[t - window:t]
    if any(x is None for x in w):
        return None
    sd = statistics.pstdev(w)
    if sd <= 0:
        return None
    return (series[t] - statistics.fmean(w)) / sd


def features(days: list[Day]) -> dict[str, list]:
    n = len(days)
    ih = [d.ihsg for d in days]
    f = [(d.f / d.v) if (d.f is not None and d.v) else None for d in days]
    f5 = [sum(f[t - 4:t + 1]) if t >= 4 and all(x is not None for x in f[t - 4:t + 1]) else None for t in range(n)]
    ret5 = [ih[t] / ih[t - 5] - 1 if t >= 5 else None for t in range(n)]
    day_ret = [ih[t] / ih[t - 1] - 1 if t >= 1 else None for t in range(n)]
    v = [d.v for d in days]
    nv = []
    for t in range(n):
        w = v[t - 20:t] if t >= 20 else None
        nv.append(v[t] / statistics.fmean(w) if (w and v[t] and all(x for x in w)) else None)
    ratio = [(d.n_up / d.n_liquid) if d.n_liquid > 0 else None for d in days]
    br5 = [statistics.fmean(ratio[t - 4:t + 1]) if t >= 4 and all(x is not None for x in ratio[t - 4:t + 1]) else None for t in range(n)]
    near_high = [(ih[t] >= 0.98 * max(ih[t - 59:t + 1])) if t >= 59 else None for t in range(n)]
    pos10 = [sum(1 for x in f[t - 9:t + 1] if x > 0) if t >= 9 and all(x is not None for x in f[t - 9:t + 1]) else None for t in range(n)]
    retail = [d.retail for d in days]
    return {"f": f, "f5": f5, "z_f5": [zscore(f5, t) for t in range(n)], "ret5": ret5, "day_ret": day_ret, "nv": nv, "br5": br5,
            "near_high": near_high, "pos10": pos10, "z_retail": [zscore(retail, t) for t in range(n)]}


def _and(*parts: bool | None) -> bool | None:
    return None if any(p is None for p in parts) else all(parts)


# name -> (predicate on feature rows -> True / False / None (undefined), expected sign of D, primary horizon, secondary horizons)
HYPOTHESES = {
    "H1 asing masuk":     (lambda F, t: None if F["z_f5"][t] is None else F["z_f5"][t] >= 1, +1, 5, (1, 20)),
    "H2 divergensi":      (lambda F, t: _and(None if F["ret5"][t] is None else F["ret5"][t] >= 0.01,
                                             None if F["z_f5"][t] is None else F["z_f5"][t] <= -1), -1, 5, (1, 20)),
    "H3 breadth sempit":  (lambda F, t: _and(F["near_high"][t], None if F["br5"][t] is None else F["br5"][t] <= 0.40), -1, 5, (1, 20)),
    "H4 kapitulasi":      (lambda F, t: _and(None if F["nv"][t] is None else F["nv"][t] >= 1.5,
                                             None if F["day_ret"][t] is None else F["day_ret"][t] <= -0.01), +1, 5, (1, 20)),
    "H5 persistensi":     (lambda F, t: None if F["pos10"][t] is None else F["pos10"][t] >= 8, +1, 20, (5,)),
}
EXPLORATORY = {"H6 ritel (eksploratif)": (lambda F, t: None if F["z_retail"][t] is None else F["z_retail"][t] >= 1, -1, 5, ())}


def forward_returns(days: list[Day], h: int) -> list[float | None]:
    ih = [d.ihsg for d in days]
    n = len(ih)
    return [ih[t + 1 + h] / ih[t + 1] - 1 if t + 1 + h < n else None for t in range(n)]


def sample(days: list[Day], F: dict, pred, h: int, part: str) -> tuple[list[int], list[bool], list[float]]:
    """Indices, signal flags and R_h for the eligible days of one part ('dev', 'hold' or 'fwd'). Dev needs the whole return window inside dev.
    'fwd' = the forward test: signal days on or after FORWARD_SINCE with a complete return; features still use the earlier history."""
    R = forward_returns(days, h)
    dev_last = max(i for i, d in enumerate(days) if d.date <= DEV_END)
    idx, sig, r = [], [], []
    for t in range(len(days)):
        if R[t] is None:
            continue
        if part == "dev" and (days[t].date > DEV_END or t + 1 + h > dev_last):
            continue
        if part == "hold" and days[t].date < HOLD_START:
            continue
        if part == "fwd" and days[t].date < FORWARD_SINCE:
            continue
        s = pred(F, t)
        if s is None:
            continue
        idx.append(t); sig.append(bool(s)); r.append(R[t])
    return idx, sig, r


# ---------------------------------------------------------------------------------------------------------------- statistics

def _pre(a: list[float]) -> list[float]:
    out = [0.0]
    for x in a:
        out.append(out[-1] + x)
    return out


def diff_stat(sig: list[bool], r: list[float]) -> float | None:
    a = [x for s, x in zip(sig, r) if s]
    b = [x for s, x in zip(sig, r) if not s]
    return (statistics.fmean(a) - statistics.fmean(b)) if a and b else None


def bootstrap_d(sig: list[bool], r: list[float], block: int, reps: int = REPS, seed: int = SEED) -> list[float]:
    """Circular block bootstrap of D = mean(R | signal) - mean(R | no signal): whole blocks of consecutive days are resampled."""
    T = len(sig)
    if T == 0:
        return []
    block = max(1, min(block, T))
    pa, pb = _pre([x if s else 0.0 for s, x in zip(sig, r)]), _pre([1.0 if s else 0.0 for s in sig])
    pc, pd = _pre([0.0 if s else x for s, x in zip(sig, r)]), _pre([0.0 if s else 1.0 for s in sig])
    k = math.ceil(T / block)
    rng = random.Random(seed)
    out = []
    for _ in range(reps):
        sa = sb = sc = sd = 0.0
        for _b in range(k):
            a = rng.randrange(T)
            e = a + block
            if e <= T:
                sa += pa[e] - pa[a]; sb += pb[e] - pb[a]; sc += pc[e] - pc[a]; sd += pd[e] - pd[a]
            else:
                sa += pa[T] - pa[a] + pa[e - T]; sb += pb[T] - pb[a] + pb[e - T]
                sc += pc[T] - pc[a] + pc[e - T]; sd += pd[T] - pd[a] + pd[e - T]
        if sb > 0 and sd > 0:
            out.append(sa / sb - sc / sd)
    return out


def d_test(sig: list[bool], r: list[float], block: int, direction: int, reps: int = REPS, seed: int = SEED) -> dict:
    """D, 95% interval, one-sided p in the PRE-SET direction (research.interval convention: share of bootstrap draws on the wrong side of 0)."""
    n_sig = sum(sig)
    base = {"n_days": len(sig), "n_signal": n_sig, "eff_blocks": round(n_sig / block, 1), "thin": n_sig / block < MIN_EFF_BLOCKS,
            "block": block, "direction": direction}
    d = diff_stat(sig, r)
    if d is None:
        return {**base, "D": None, "lo": None, "hi": None, "p": None}
    boot = sorted(bootstrap_d(sig, r, block, reps, seed))
    if not boot:
        return {**base, "D": d, "lo": None, "hi": None, "p": None}
    wrong = sum(1 for b in boot if (b <= 0 if direction > 0 else b >= 0))
    return {**base, "D": d, "lo": research.percentile(boot, ALPHA / 2), "hi": research.percentile(boot, 1 - ALPHA / 2),
            "p": (wrong + 1) / (len(boot) + 1), "mean_signal": statistics.fmean([x for s, x in zip(sig, r) if s]),
            "mean_other": statistics.fmean([x for s, x in zip(sig, r) if not s])}


def excludes_zero_in_direction(res: dict) -> bool:
    if res.get("lo") is None:
        return False
    return res["lo"] > 0 if res["direction"] > 0 else res["hi"] < 0


def holm(pvals: list[float | None]) -> list[float | None]:
    idx = sorted((i for i, p in enumerate(pvals) if p is not None), key=lambda i: pvals[i])
    m = len(idx)
    out: list[float | None] = [None] * len(pvals)
    run = 0.0
    for rank, i in enumerate(idx):
        run = max(run, min(1.0, (m - rank) * pvals[i]))
        out[i] = run
    return out


def placebo_p(sig: list[bool], r: list[float], block: int, direction: int, perms: int = PLACEBO_PERMS, seed: int = SEED) -> float | None:
    """Signal days shuffled BLOCK-wise (keeps the clustering of signal days); share of permutations whose D (signed by the direction) is >= the observed."""
    obs = diff_stat(sig, r)
    if obs is None:
        return None
    blocks = [sig[i:i + block] for i in range(0, len(sig), block)]
    rng = random.Random(seed + 1)
    ge = 0
    done = 0
    for _ in range(perms):
        rng.shuffle(blocks)
        d = diff_stat([s for b in blocks for s in b], r)
        if d is None:
            continue
        done += 1
        if direction * d >= direction * obs:
            ge += 1
    return (ge + 1) / (done + 1) if done else None


# ---------------------------------------------------------------------------------------------------------------- economics

def episodes(idx: list[int], sig: list[bool], h: int) -> list[int]:
    """Positions (in the sample) of non-overlapping trades: the first signal day, then the next signal day with t' >= t + h (entry t'+1 >= exit t+1+h)."""
    out, last = [], None
    for pos, (t, s) in enumerate(zip(idx, sig)):
        if s and (last is None or t >= last + h):
            out.append(pos); last = t
    return out


def profit_factor(xs: list[float]) -> float | None:
    gain, loss = sum(x for x in xs if x > 0), -sum(x for x in xs if x < 0)
    return None if loss == 0 else gain / loss


def econ(idx, sig, r, h: int, direction: int, cost: float, reps: int = REPS, seed: int = SEED) -> dict:
    """Trade value per non-overlapping episode. direction +: follow the signal (long the proxy): R - cost. direction -: stay out of the proxy during
    the window: the return AVOIDED, -R - cost (one round trip of switching). Interval: iid bootstrap over episodes (episodes do not overlap)."""
    pos = episodes(idx, sig, h)
    vals = [direction * r[p] - cost for p in pos]
    if not vals:
        return {"n_trades": 0}
    rng = random.Random(seed + 2)
    boots = sorted(statistics.fmean(rng.choices(vals, k=len(vals))) for _ in range(reps))
    mean = statistics.fmean(vals)
    return {"n_trades": len(vals), "mean": mean, "median": statistics.median(vals), "win": sum(1 for v in vals if v > 0) / len(vals),
            "pf": profit_factor(vals), "lo": research.percentile(boots, ALPHA / 2), "hi": research.percentile(boots, 1 - ALPHA / 2),
            "pass_econ": mean >= HURDLE_NET and research.percentile(boots, ALPHA / 2) > 0}


def strategy_stats(days: list[Day], idx, sig, h: int, direction: int, cost: float) -> dict:
    """Daily curve of 'follow the signal' (direction +, flat otherwise) or 'hold except during the signal windows' (direction -), with the cost
    taken once per episode. Reports exposure, annualised volatility and the worst peak-to-trough fall."""
    rets = [0.0] * len(days)
    held = [direction < 0] * len(days)
    for pos in episodes(idx, sig, h):
        t = idx[pos]
        for u in range(t + 2, min(t + 2 + h, len(days))):
            held[u] = direction > 0
        if t + 2 < len(days):
            rets[t + 2] -= cost
    lo, hi = idx[0], idx[-1] + h + 2
    eq, peak, dd, daily = 1.0, 1.0, 0.0, []
    for u in range(max(1, lo), min(hi, len(days))):
        r = (days[u].ihsg / days[u - 1].ihsg - 1) if held[u] else 0.0
        r += rets[u]
        daily.append(r)
        eq *= 1 + r
        peak = max(peak, eq)
        dd = max(dd, 1 - eq / peak)
    exposure = sum(1 for u in range(max(1, lo), min(hi, len(days))) if held[u]) / max(1, len(daily))
    vol = statistics.pstdev(daily) * math.sqrt(242) if len(daily) > 1 else None
    return {"exposure": exposure, "vol_ann": vol, "max_dd": dd, "total": eq - 1}


# ---------------------------------------------------------------------------------------------------------------- forward test

def forward_verdict(res: dict, placebo: float | None) -> dict:
    """Frozen decision rule of the forward test. No verdict exists before MIN_EFF_BLOCKS effective blocks (150 signal days at block 5): the report
    is then 'interim: not a decision' and nothing is concluded. At the threshold: supported when the lower bound of D > 0, one-sided p < 0.05 and
    the placebo p < 0.05; otherwise not supported (which does not prove there is no effect)."""
    eff = res["eff_blocks"]
    if res.get("D") is None or eff < MIN_EFF_BLOCKS:
        return {"status": "antara: bukan keputusan", "decision": None, "needed_blocks": MIN_EFF_BLOCKS, "eff_blocks": eff}
    ok = res["lo"] is not None and res["lo"] > 0 and res["p"] is not None and res["p"] < 0.05 and placebo is not None and placebo < 0.05
    return {"status": "keputusan", "decision": "didukung" if ok else "tidak didukung", "needed_blocks": MIN_EFF_BLOCKS, "eff_blocks": eff}


SNAPSHOT_NAME = "ihsg_h1_forward_v1"
EXPORT_SQL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "export_daily.sql")


def load_db() -> list[Day]:
    """The same rows `export_daily.sql` gives, read straight from the app database (one SELECT; the VPS job uses this, no psql, no sudo)."""
    from vg.db import connect

    def num(x):
        return None if x is None else float(x)

    with open(EXPORT_SQL, encoding="utf-8") as fh:
        sql = fh.read()
    with connect() as conn, conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    return [Day(r[0], float(r[1]), num(r[2]), num(r[3]), int(r[5] or 0), int(r[6] or 0), num(r[7])) for r in rows]


def forward_payload(days: list[Day], F: dict) -> dict:
    """The forward test of H1 as one plain dict (what is printed and what the snapshot stores). Pure over the loaded days."""
    name = FORWARD_HYPOTHESIS
    pred, sign, h, _secs = HYPOTHESES[name]
    base = {"rules": {"file": FORWARD_RULES[0], "commit": FORWARD_RULES[1]}, "since": FORWARD_SINCE.isoformat(), "hypothesis": name,
            "horizon": h, "block": max(5, h), "data_first": days[0].date.isoformat(), "data_last": days[-1].date.isoformat(),
            "needed_blocks": MIN_EFF_BLOCKS, "reps": REPS, "seed": SEED}
    idx, sig, r = sample(days, F, pred, h, "fwd")
    if not idx:
        return {**base, "status": "no data", "decision": None, "n_days": 0, "n_signal": 0, "eff_blocks": 0.0, "res": None, "placebo_p": None}
    res = d_test(sig, r, max(5, h), sign)
    placebo = placebo_p(sig, r, max(5, h), sign)
    v = forward_verdict(res, placebo)
    return {**base, "status": v["status"], "decision": v["decision"], "n_days": res["n_days"], "n_signal": res["n_signal"],
            "eff_blocks": res["eff_blocks"], "res": res, "placebo_p": placebo}


def save_snapshot(payload: dict, connect=None) -> str:
    """Upsert into analysis_snapshot. A snapshot that already holds a DECISION is never overwritten (the frozen decision stays): returns 'kept'."""
    import json

    if connect is None:
        from vg.db import connect
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT payload FROM analysis_snapshot WHERE name = %s", (SNAPSHOT_NAME,))
        row = cur.fetchone()
        old = row[0] if row else None
        if isinstance(old, str):
            old = json.loads(old)
        if old and old.get("decision"):
            return "kept"
        cur.execute("INSERT INTO analysis_snapshot (name, payload, computed_at) VALUES (%s, %s::jsonb, now()) "
                    "ON CONFLICT (name) DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()",
                    (SNAPSHOT_NAME, json.dumps(payload, default=str)))
    return "saved"
