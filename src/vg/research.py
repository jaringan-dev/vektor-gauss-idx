"""Is a pattern's edge real? (ARSITEKTUR-DATA-v1 K10–K13)

`eval_tags` reports one number per pattern: the average 5-day return of flagged stocks minus the average of all stocks that
day. That number hides four problems, and this module measures each one:

  K10  Signals on the same day (and overlapping 5-day windows on neighbouring days) are not independent, so `n` overstates the
       evidence. A circular BLOCK BOOTSTRAP over trading days gives confidence intervals that respect that dependence, and
       Benjamini-Hochberg turns the p-values of ~26 patterns into false-discovery-controlled q-values (test 26 patterns and
       a couple will look good by luck). Three q-values: on the matched edge (is the pattern more than luck at all?), on the
       after-cost edge (does it pay?) and on the NEGATIVE side of the matched edge (does it reliably underperform? an avoid-signal).
       Statistical significance and economic viability are two separate verdict lines (`layers`); the economic one needs the after-cost
       edge to clear HURDLE_NET.
  K11  A pattern can "work" only because it flags small or illiquid stocks that move more. Each signal is compared with the
       average 5-day return of the stocks in the SAME size x liquidity bucket on the same day (25 buckets) that do NOT carry the
       same tag (leave-out, 11 Nov 2026), not with the whole universe. Since the audit of 13 Nov 2026 a FACTOR-ADJUSTED edge adds
       the sector (`tickers.sector`, 98.7% of tagged stocks), the 5-day price change and the 20-day strength against IHSG as
       additive leave-out corrections (not a joint regression: cells are too sparse); beta is still not controlled.
       PRICE_CONDITIONED lists the patterns whose rule itself depends on the 5-day price move.)
  K12  Walk-forward view: the edge in consecutive half-year folds (the last 10 trading days of every fold are purged so
       neighbouring folds do not share overlapping return windows), and by market regime (COMPOSITE 60-day trend up/flat/down).
  K13  Costs are not one flat number: each signal pays the commission, the tick-size spread, and a square-root market-impact
       term that grows with the order size relative to that stock's traded value and its volatility.

Everything except `load_*` is pure (plain lists in, dicts out) and unit-tested; the SQL is the only DB part. Retrospective:
no result here is a forward test. Pure Python by design (no numpy in this environment).
"""

from __future__ import annotations

import math
import random
from datetime import date

BLOCK = 5                 # days per bootstrap block: 5-day returns on neighbouring days overlap
REPS = 2000
EMBARGO = 10              # trading days purged from the end of each walk-forward fold
FOLD_MONTHS = 6
REGIME_WINDOW = 60        # trading days of COMPOSITE trend that define the market regime
REGIME_BAND = 0.03
MIN_FOLD_N = 30
FEE = 0.004               # round-trip commission + levy + 0.1% sales tax (retail ~0.15% buy + ~0.25% sell; was 0.003 until 11 Nov 2026)
# Patterns whose rule itself conditions on the 5-day price direction (engine._classify: up / flat / down). Their edge can be plain
# short-term momentum or reversal: only size and liquidity are neutralised here, not past returns. The page says so per row.
PRICE_CONDITIONED = frozenset({
    "AKUM-ASING", "DISTRIBUSI-ASING", "MARKUP", "MARKDOWN", "KSEI-KONFIRM", "KSEI-DIVERGEN", "KSEI2-KONFIRM", "KSEI2-DIVERGEN",
    "TIKET-BESAR-AKUM", "TIKET-KECIL-MARKUP", "BROKER-ASING-AKUM", "BROKER-ASING-DIST", "BROKER2-ASING-AKUM", "BROKER2-ASING-DIST",
})
Q_MAX = 0.10              # false-discovery line for the q-values
MIN_EFF_BLOCKS = 30       # independent observations a pattern needs before ANY verdict beyond "too little data" (13 Nov 2026): days with a
                          # signal / BLOCK. 40 signal days (the old floor) is only 8 independent blocks: INSIDER2-AKUM (45 days) "passed"
                          # after costs on that. A tag with fewer is reported with its numbers but never labelled real, candidate or avoid.
MIN_DAYS = MIN_EFF_BLOCKS * BLOCK      # = 150 signal days
MIN_N = 100
HURDLE_NET = 0.005        # economic hurdle (13 Nov 2026): a pattern only "pays" if its average trade clears at least +0.5% AFTER costs, on top of
                          # a positive interval and a q below Q_MAX; an assumption to argue with, not a measurement
WINSOR = 0.01             # daily cross-sectional clip of 5-day returns for the matched / after-cost edges (1st and 99th percentile)
KAPPA = 0.5               # market-impact coefficient (square-root law); an assumption, stated on the page
QTY_IDR = 100_000_000     # assumed order size per signal
COST_CAP = 0.20
LIQUID_VALUE_IDR = 5_000_000_000
ALPHA = 0.05
SEED = 20261103
# Return horizons the measuring can use (18 Nov 2026, for the monthly "number of shareholders" test): horizon -> the ret2_daily column.
# 5 is the original and stays byte-for-byte the same query. Another horizon changes ONLY the source of the stock-day returns (that
# column), the market benchmark of the raw edge (averaged from ret2_daily), the bootstrap / cluster block (= the horizon, so
# overlapping windows share a block) and the fold embargo (>= the horizon). The SQL keeps its historical names (`r5`, `ret2_h5`):
# inside the query they mean "the return over the chosen horizon", and a caller's `source` must supply that return as `ret2_h5`.
HORIZONS = {5: "r5", 20: "r20"}


# ---------------------------------------------------------------------------------------
# K10: dependence-aware confidence intervals and false-discovery control
# ---------------------------------------------------------------------------------------

def _prefix(a: list[float]) -> list[float]:
    out = [0.0]
    for x in a:
        out.append(out[-1] + x)
    return out


def block_bootstrap(sums: list[float], counts: list[float], *, block: int = BLOCK, reps: int = REPS, seed: int = SEED) -> list[float]:
    """Distribution of (sum of `sums`) / (sum of `counts`) when whole BLOCKS of consecutive days are resampled (circular).
    `sums[t]` is the total edge of the signals on day t, `counts[t]` how many there were (0 on days without signals)."""
    T = len(sums)
    if T == 0 or sum(counts) <= 0:
        return []
    block = max(1, min(block, T))                 # a block can never be longer than the series
    ps, pn = _prefix(sums), _prefix(counts)
    k = math.ceil(T / block)
    rng = random.Random(seed)
    out = []
    for _ in range(reps):
        s = n = 0.0
        for _b in range(k):
            a = rng.randrange(T)
            e = a + block
            if e <= T:
                s += ps[e] - ps[a]
                n += pn[e] - pn[a]
            else:
                s += ps[T] - ps[a] + ps[e - T]
                n += pn[T] - pn[a] + pn[e - T]
        if n > 0:
            out.append(s / n)
    return out


def percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        raise ValueError("empty")
    i = q * (len(sorted_vals) - 1)
    lo, hi = math.floor(i), math.ceil(i)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (i - lo)


def interval(sums: list[float], counts: list[float], *, null: float = 0.0, block: int = BLOCK, reps: int = REPS, seed: int = SEED) -> dict:
    """Point estimate, (1-ALPHA) bootstrap interval, and the two one-sided p-values: `p` for H0: mean <= `null` (is the edge
    positive?) and `p_neg` for H0: mean >= `null` (is it NEGATIVE? added 13 Nov 2026: a significantly negative edge used to be
    invisible because only the positive side was ever tested)."""
    total_n = sum(counts)
    if total_n <= 0:
        return {"point": None, "lo": None, "hi": None, "p": None, "p_neg": None}
    point = sum(sums) / total_n
    boot = sorted(block_bootstrap(sums, counts, block=block, reps=reps, seed=seed))
    if not boot:
        return {"point": point, "lo": None, "hi": None, "p": None, "p_neg": None}
    below = sum(1 for b in boot if b <= null)
    above = sum(1 for b in boot if b >= null)
    return {"point": point, "lo": percentile(boot, ALPHA / 2), "hi": percentile(boot, 1 - ALPHA / 2),
            "p": (below + 1) / (len(boot) + 1), "p_neg": (above + 1) / (len(boot) + 1)}


def bh_qvalues(pvals: list[float | None]) -> list[float | None]:
    """Benjamini-Hochberg adjusted p-values (q-values); None stays None and is not counted among the tests."""
    idx = [i for i, p in enumerate(pvals) if p is not None]
    m = len(idx)
    out: list[float | None] = [None] * len(pvals)
    order = sorted(idx, key=lambda i: pvals[i])
    prev = 1.0
    for rank in range(m, 0, -1):                          # from the largest p down, enforcing monotonicity
        i = order[rank - 1]
        prev = min(prev, pvals[i] * m / rank)
        out[i] = prev
    return out


def effective_blocks(counts: list[float], block: int = BLOCK) -> float:
    """Roughly how many independent observations the signals amount to: days with any signal / block length."""
    return sum(1 for c in counts if c > 0) / block


def signal_blocks(counts: list[float], block: int = BLOCK) -> int:
    """Distinct consecutive `block`-day blocks of the calendar (counted from its first day) that hold at least one signal (20 Nov 2026,
    for monthly signals that bunch on a few days: days / block overstates how many separate periods they cover less than this does)."""
    return len({i // block for i, c in enumerate(counts) if c > 0})


Z95 = 1.959964


def two_way(m: dict, n: float, gs: int, gb: int) -> dict:
    """Two-way cluster-robust (Cameron-Gelbach-Miller) standard error of a mean, clustering on STOCKS and on BLOCKS of days at once.

    The block bootstrap respects that signals on one day, and on neighbouring days, move together; it does not know that the same
    stock is flagged again and again across days (its returns share the stock's own noise). Here `m` carries the mean and, for the
    sums of squared cluster sums, `vs` (over the `gs` stocks), `vb` (over the `gb` blocks) and `vc` (over the stock x block cells).
    V = G_s/(G_s-1) * vs + G_b/(G_b-1) * vb - G_c/(G_c-1) * vc with G_c = min(G_s, G_b), floored at the larger one-way variance when
    the subtraction goes negative (the usual repair), and se = sqrt(V) / n. The interval is mean +- 1.96 se. Fewer than two clusters on
    either side gives no standard error (None), never a made-up one."""
    mean = m["mean"]
    if n <= 0 or gs < 2 or gb < 2:
        return {"point": mean, "se": None, "lo": None, "hi": None, "t": None}
    v_s, v_b = gs / (gs - 1) * m["vs"], gb / (gb - 1) * m["vb"]
    g = min(gs, gb)
    v = max(v_s + v_b - g / (g - 1) * m["vc"], v_s, v_b)
    se = math.sqrt(v) / n
    return {"point": mean, "se": se, "lo": mean - Z95 * se, "hi": mean + Z95 * se, "t": (mean / se) if se > 0 else None}


# ---------------------------------------------------------------------------------------
# K12: walk-forward folds and market regimes
# ---------------------------------------------------------------------------------------

def fold_labels(days: list[date], months: int = FOLD_MONTHS) -> list[str]:
    """Half-year (or `months`-year) fold label of each day, e.g. '2024H2'."""
    out = []
    for d in days:
        out.append(f"{d.year}H{(d.month - 1) // months + 1}" if months == 6 else f"{d.year}-{(d.month - 1) // months + 1}")
    return out


def purge_mask(labels: list[str], embargo: int = EMBARGO) -> list[bool]:
    """True for days that are KEPT: the last `embargo` days of each fold are dropped (their forward windows reach into the next fold)."""
    keep = [True] * len(labels)
    i = len(labels)
    while i > 0:
        j = i
        while j > 0 and labels[j - 1] == labels[i - 1]:
            j -= 1
        for k in range(max(j, i - embargo), i):
            keep[k] = False
        i = j
    return keep


def fold_edges(days: list[date], sums: list[float], counts: list[float], *, months: int = FOLD_MONTHS,
               embargo: int = EMBARGO, min_n: int = MIN_FOLD_N) -> list[dict]:
    labels = fold_labels(days, months)
    keep = purge_mask(labels, embargo)
    order: list[str] = []
    acc: dict[str, list[float]] = {}
    for lab, k, s, n in zip(labels, keep, sums, counts):
        if lab not in acc:
            acc[lab] = [0.0, 0.0]
            order.append(lab)
        if k:
            acc[lab][0] += s
            acc[lab][1] += n
    return [{"label": lab, "n": int(acc[lab][1]), "edge": (acc[lab][0] / acc[lab][1]) if acc[lab][1] >= min_n else None} for lab in order]


def regime_labels(days: list[date], index_close: dict[date, float], window: int = REGIME_WINDOW, band: float = REGIME_BAND) -> list[str]:
    """'up' / 'down' / 'flat' from the COMPOSITE's trailing `window`-trading-day return (days without index data are 'flat')."""
    series = [(d, index_close.get(d)) for d in days]
    out = []
    for i, (_d, c) in enumerate(series):
        past = series[i - window][1] if i >= window else None
        if c is None or past is None or past <= 0:
            out.append("flat")
            continue
        r = c / past - 1
        out.append("up" if r > band else "down" if r < -band else "flat")
    return out


def regime_edges(labels: list[str], sums: list[float], counts: list[float]) -> dict:
    acc = {k: [0.0, 0.0] for k in ("up", "flat", "down")}
    for lab, s, n in zip(labels, sums, counts):
        acc[lab][0] += s
        acc[lab][1] += n
    return {k: {"n": int(v[1]), "edge": (v[0] / v[1]) if v[1] >= MIN_FOLD_N else None} for k, v in acc.items()}


# ---------------------------------------------------------------------------------------
# K13: liquidity-aware round-trip cost
# ---------------------------------------------------------------------------------------

def tick_size(price: float) -> int:
    for upper, tick in ((200, 1), (500, 2), (2000, 5), (5000, 10)):
        if price < upper:
            return tick
    return 25


def round_trip_cost(price: float, value: float, atr: float | None, *, fee: float = FEE, kappa: float = KAPPA,
                    qty: float = QTY_IDR) -> float:
    """Commission + crossing the tick-size spread (one tick round trip) + square-root impact on each leg."""
    sigma = (atr / price) if (atr and price) else 0.03
    impact = 2 * kappa * sigma * math.sqrt(qty / max(value, 1.0))
    return min(COST_CAP, fee + tick_size(price) / price + impact)


# ---------------------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------------------

def _thin(r: dict) -> bool:
    """Too few signals, or too few independent blocks of them (MIN_DAYS signal days = MIN_EFF_BLOCKS blocks), to say anything."""
    return r["n"] < MIN_N or r["days"] < MIN_DAYS


def cluster_ok(r: dict, key: str) -> bool | None:
    """Is the two-way cluster-robust interval of `key` ('neut', 'fac', 'unc', 'net') above zero? None when the result has no cluster
    block (older snapshots, the broker and pattern studies): nothing to test, so nothing is held against it."""
    cl = (r.get("cl") or {}).get(key)
    if cl is None:
        return None
    return cl.get("lo") is not None and cl["lo"] > 0


def pays(r: dict) -> bool:
    """The ECONOMIC test, separate from the statistical one: after modelled costs the edge is positive with its whole interval
    (bootstrap AND, when computed, two-way clustered), survives testing many patterns, is at least HURDLE_NET on average, was positive
    in at least 70% of the half-years, and survives the sector + momentum controls."""
    net = r["edge_net"]
    q, pos = r.get("q_net"), r.get("folds_pos")
    return (not _thin(r) and net.get("lo") is not None and net["lo"] > 0 and q is not None and q < Q_MAX
            and (net.get("point") or 0) >= HURDLE_NET and (pos or 0) >= 0.7 and factor_ok(r) is not False
            and cluster_ok(r, "net") is not False)


def bootstrap_matched_ok(r: dict) -> bool:
    """The size x liquidity matched edge (before costs) is above zero with its whole block-bootstrap interval AND q is below Q_MAX
    after correcting for testing many patterns. A missing q-value is never a pass (it used to be, before 13 Nov 2026)."""
    neut, qn = r["edge_neut"], r.get("q_neut")
    return not _thin(r) and neut.get("lo") is not None and neut["lo"] > 0 and qn is not None and qn < Q_MAX


def matched_ok(r: dict) -> bool:
    """`bootstrap_matched_ok` AND, when computed, the two-way cluster-robust interval (stock x block of days) is above zero too:
    a pattern that flags the same stocks again and again must not look more certain than its independent stocks justify."""
    return bootstrap_matched_ok(r) and cluster_ok(r, "neut") is not False


def factor_ok(r: dict) -> bool | None:
    """Does the edge survive the sector + momentum controls (`edge_fac`), also clustered? None when the result predates them."""
    fac = r.get("edge_fac")
    if fac is None:
        return None
    qf = r.get("q_fac")
    ok = fac.get("lo") is not None and fac["lo"] > 0 and qf is not None and qf < Q_MAX
    return ok and cluster_ok(r, "fac") is not False


def clip_ok(r: dict) -> bool | None:
    """Does the matched edge survive WITHOUT clipping extreme returns (`edge_unc`: interval above zero and its own q below Q_MAX)?
    None when the result has no unclipped edge. A pattern that is real only because the tails were clipped depends on the clipping."""
    unc = r.get("edge_unc")
    if unc is None:
        return None
    qu = r.get("q_unc")
    return unc.get("lo") is not None and unc["lo"] > 0 and qu is not None and qu < Q_MAX and cluster_ok(r, "unc") is not False


def signal_exists(r: dict) -> bool:
    """The STATISTICAL test: the matched edge is real (`matched_ok`) AND, where those checks exist, still real after the sector +
    momentum controls (`factor_ok`) and without clipping (`clip_ok`). A signal that only exists before those is not a signal."""
    return matched_ok(r) and factor_ok(r) is not False and clip_ok(r) is not False


def strength(r: dict) -> str:
    """One plain label from the measured pieces; thresholds are written here so they can be argued with."""
    if _thin(r):
        return "Too little data"
    neut, raw = r["edge_neut"], r["edge_raw"]
    if pays(r):
        return "Candidate: survives costs, factors and time"
    if neut["lo"] is not None and neut["lo"] > 0:
        if not bootstrap_matched_ok(r):                 # (11 Nov 2026) "real" must survive testing many patterns; (13 Nov) a missing q fails
            return "Weak: may be luck among many patterns"
        if cluster_ok(r, "neut") is False:              # (13 Nov 2026) the same stocks flagged again and again are not independent evidence
            return "Weak: not robust to the same stocks being flagged repeatedly"
        if factor_ok(r) is False:                       # real against size/liquidity peers, gone against sector and momentum
            return "Fades after sector and momentum controls"
        if clip_ok(r) is False:                         # real only because extreme returns were clipped
            return "Depends on clipping extreme returns"
        return "Real but too small to pay the costs"
    if raw["lo"] is not None and raw["lo"] > 0:
        return "Mostly a size or liquidity effect"
    return "No evidence of an edge"


def layers(r: dict) -> tuple[str, str]:
    """The verdict in two separate sentences, so statistical significance is never read as financial viability:
    (does a signal exist before costs?, does it pay after costs?)."""
    if _thin(r):
        return "Too little data to say", "Too little data to say"
    if signal_exists(r):
        if r.get("cl") and r.get("edge_unc") is not None and r.get("edge_fac") is not None:
            signal = "Yes: above zero against matched peers, after sector and momentum controls, without clipping and clustered by stock, even after correcting for testing many patterns"
        elif factor_ok(r):
            signal = "Yes: above zero against matched peers and after sector and momentum controls, even after correcting for testing many patterns"
        else:
            signal = "Yes: the matched edge is above zero, even after correcting for testing many patterns"
    elif bootstrap_matched_ok(r) and cluster_ok(r, "neut") is False:
        signal = "No: real if every flag were independent, but not once repeated flags on the same stocks are accounted for"
    elif matched_ok(r) and factor_ok(r) is False:
        signal = "No: real against size/liquidity peers, but gone once sector and momentum are controlled"
    elif matched_ok(r) and clip_ok(r) is False:
        signal = "No: real only with extreme returns clipped; not without clipping"
    elif r["edge_neut"].get("lo") is not None and r["edge_neut"]["lo"] > 0:
        signal = "Maybe: above zero, but could be luck among the many patterns tested"
    else:
        signal = "Not shown"
    net = r["edge_net"].get("point")
    if pays(r):
        econ = f"Pays: {net * 100:+.2f}% per trade after costs, with a positive range and in most periods"
    else:
        econ = "Does not pay" + (f": {net * 100:+.2f}% per trade after costs (needs at least {HURDLE_NET * 100:.1f}%, a positive range and most periods positive)"
                                 if net is not None else "")
    return signal, econ


def avoid_signal(r: dict) -> bool:
    """Reliable AVOID-signal: stocks carrying this pattern underperform their size/liquidity-matched peers, with the whole
    interval below zero (bootstrap AND, when computed, two-way clustered), surviving the correction for testing many patterns
    (q_neg), and in at least 70% of the half-years. Before costs on purpose: avoiding a stock costs nothing, so the question is
    only whether the shortfall is real."""
    neut = r["edge_neut"]
    base = (not _thin(r) and neut.get("hi") is not None and neut["hi"] < 0 and r.get("q_neg") is not None
            and r["q_neg"] < Q_MAX and (r.get("folds_neg_neut") or 0) >= 0.7)
    cl = (r.get("cl") or {}).get("neut")
    if base and cl is not None and not (cl.get("hi") is not None and cl["hi"] < 0):
        return False
    fac = r.get("edge_fac")
    if not base or fac is None:
        return base
    # with the sector + momentum controls available the shortfall must survive them too (13 Nov 2026)
    cl_fac = (r.get("cl") or {}).get("fac")
    if cl_fac is not None and not (cl_fac.get("hi") is not None and cl_fac["hi"] < 0):
        return False
    return (fac.get("hi") is not None and fac["hi"] < 0 and r.get("q_neg_fac") is not None and r["q_neg_fac"] < Q_MAX
            and (r.get("folds_neg_fac") or 0) >= 0.7)


def analyze(days: list[date], per_tag: dict, index_close: dict[date, float], *, block: int = BLOCK, reps: int = REPS,
            cluster: dict | None = None, embargo: int = EMBARGO) -> dict:
    """per_tag: {tag: {"n": [...], "raw": [...], "neut": [...], "cost": [...]}} aligned with `days`. Returns {tag: result}."""
    reg = regime_labels(days, index_close)
    out: dict[str, dict] = {}
    for tag, a in per_tag.items():
        n = a["n"]
        if sum(n) <= 0:
            continue
        net = [s - c for s, c in zip(a["neut"], a["cost"])]
        total_n = sum(n)
        r = {
            "n": int(total_n), "days": sum(1 for x in n if x > 0), "eff_blocks": round(effective_blocks(n, block), 1),
            "signal_blocks": signal_blocks(n, block),
            "mean_cost": sum(a["cost"]) / total_n,
            "edge_raw": interval(a["raw"], n, block=block, reps=reps),
            "edge_neut": interval(a["neut"], n, block=block, reps=reps),
            "edge_net": interval(net, n, block=block, reps=reps),
            "folds": fold_edges(days, net, n, embargo=embargo),
            "regimes": regime_edges(reg, net, n),
        }
        r["p_net"] = r["edge_net"]["p"]
        r["p_neut"] = r["edge_neut"]["p"]
        r["price_conditioned"] = tag in PRICE_CONDITIONED
        valid = [f for f in r["folds"] if f["edge"] is not None]
        r["folds_pos"] = (sum(1 for f in valid if f["edge"] > 0) / len(valid)) if valid else None
        # Before costs too: the share of half-years where the matched edge was positive (after costs it is 0% for every pattern
        # so far, which says nothing about whether the pattern itself is stable).
        valid_neut = [f for f in fold_edges(days, a["neut"], n, embargo=embargo) if f["edge"] is not None]
        r["folds_pos_neut"] = (sum(1 for f in valid_neut if f["edge"] > 0) / len(valid_neut)) if valid_neut else None
        r["folds_neg_neut"] = (sum(1 for f in valid_neut if f["edge"] < 0) / len(valid_neut)) if valid_neut else None
        r["p_neg"] = r["edge_neut"]["p_neg"]
        if "fac" in a:                                   # sector + momentum adjusted (13 Nov 2026); absent in hand-built inputs and old data
            r["edge_fac"] = interval(a["fac"], n, block=block, reps=reps)
            r["p_fac"], r["p_neg_fac"] = r["edge_fac"]["p"], r["edge_fac"]["p_neg"]
            valid_fac = [f for f in fold_edges(days, a["fac"], n, embargo=embargo) if f["edge"] is not None]
            r["folds_pos_fac"] = (sum(1 for f in valid_fac if f["edge"] > 0) / len(valid_fac)) if valid_fac else None
            r["folds_neg_fac"] = (sum(1 for f in valid_fac if f["edge"] < 0) / len(valid_fac)) if valid_fac else None
        if "unc" in a:                                   # matched edge WITHOUT clipping extreme returns (13 Nov 2026)
            r["edge_unc"] = interval(a["unc"], n, block=block, reps=reps)
            r["p_unc"] = r["edge_unc"]["p"]
        piece = (cluster or {}).get(tag)
        if piece:                                        # two-way (stock x block of days) cluster-robust intervals
            r["cl"] = {k: two_way(piece[k], piece["n"], piece["gs"], piece["gb"]) for k in ("neut", "fac", "unc", "net")}
            r["n_stocks"], r["n_blocks"] = piece["gs"], piece["gb"]
        out[tag] = r
    tags = list(out)
    for tag, q in zip(tags, bh_qvalues([out[t]["p_net"] for t in tags])):
        out[tag]["q_net"] = q
    for tag, q in zip(tags, bh_qvalues([out[t]["p_neut"] for t in tags])):   # is the matched edge itself more than luck?
        out[tag]["q_neut"] = q
    for tag, q in zip(tags, bh_qvalues([out[t]["p_neg"] for t in tags])):    # is the matched edge significantly NEGATIVE?
        out[tag]["q_neg"] = q
    unc_tags = [t for t in tags if "edge_unc" in out[t]]
    for tag, q in zip(unc_tags, bh_qvalues([out[t]["p_unc"] for t in unc_tags])):          # does it survive WITHOUT clipping?
        out[tag]["q_unc"] = q
    fac_tags = [t for t in tags if "edge_fac" in out[t]]
    for tag, q in zip(fac_tags, bh_qvalues([out[t]["p_fac"] for t in fac_tags])):          # does it survive sector + momentum control?
        out[tag]["q_fac"] = q
    for tag, q in zip(fac_tags, bh_qvalues([out[t]["p_neg_fac"] for t in fac_tags])):
        out[tag]["q_neg_fac"] = q
    for r in out.values():
        r["strength"] = strength(r)
        r["signal"], r["economics"] = layers(r)
        r["avoid"] = avoid_signal(r)
        r["avoid_value"] = -(r.get("edge_fac") or r["edge_neut"])["point"] if r["avoid"] else None   # average shortfall per 5-day trade, before costs
    return out


# ---------------------------------------------------------------------------------------
# DB part
# ---------------------------------------------------------------------------------------

# Since 2026-11-07 both sides are OUTCOME V2 (outcomes2.py): entry at the VWAP of t+1, total return from IDX's own reference
# prices + cash dividends. The raw edge reads the tag rows (engine.EVAL_SOURCE: the same rows as the Track record) against
# market_breadth2; the size x liquidity neutral edge reads every traded stock-day's v2 return from ret2_daily, so a signal and
# its bucket are measured with one formula. (Before: raw used v1, and the buckets used close-to-close split-only returns, which
# turned rights issues into -90% "returns".)
def _statements(source: str | None = None, with_cluster: bool = True, horizon: int = 5,
                exit_traded_only: bool = False) -> tuple[list[str], str, str | None]:
    """The research query as (setup statements, per-day SELECT, cluster SELECT or None). The setup is a sequence of temp tables
    (dropped at commit), each indexed and analysed. `source`: a subquery with columns session_date, ticker, tag, ret2_h5 (default:
    the tag rows, engine.EVAL_SOURCE). Always a constant from code (pattern_research.SOURCE), never user input.

    Why not one big statement (13 Nov 2026): the factor-adjusted version as a single statement with a dozen joins between CTEs was
    run for 28 minutes and 1.7 GB without finishing (the old one took 5 minutes); the planner had no statistics on the CTEs. With temp
    tables that are indexed and ANALYZEd the plan is stable and the intermediate sets are built once, not once per join.

    The per-day SELECT feeds the block bootstrap; the cluster SELECT feeds the two-way (stock x block-of-days) standard errors."""
    from .engine import EVAL_SOURCE

    if horizon not in HORIZONS:
        raise ValueError(f"horizon must be one of {sorted(HORIZONS)}, not {horizon!r}")
    if exit_traded_only and horizon != 5:
        raise ValueError("exit_traded_only needs ret2_daily.x5_traded, which describes the 5-session exit only")
    # SENSITIVITY (20 Nov 2026, audit stage 1 #6): leave out every stock-day whose 5-session exit was a session without trades (the
    # exit price is a close carried over a suspension or an empty book). Signals and their comparison groups alike, since both come
    # from r_bk. Off in the normal run.
    exit_clause = " AND r.x5_traded" if exit_traded_only else ""
    src = source or EVAL_SOURCE
    # LEAVE-OUT benchmark (11 Nov 2026): a signal is compared with the stocks of its size x liquidity bucket that do NOT carry the
    # same tag that day. Before, the bucket average included the flagged stocks themselves (on average 55% of FOREIGN-INST's
    # bucket carried FOREIGN-INST), which pulled every matched edge toward zero. A bucket-day where every stock carries the tag
    # has nothing to compare with and is left out of the whole row (raw, matched and cost alike, so the three stay comparable).
    # WINSORIZED (11 Nov 2026): every traded stock's 5-day return is clipped, day by day, to that day's WINSOR / 1-WINSOR
    # percentiles of all traded stocks, before the matched edge and the after-cost edge are formed (the signal AND its comparison
    # group alike). Before, a mean edge could rest on a handful of illiquid jumps (BROKER-ASING-DIST: mean +5.2%, median +1.0%,
    # one +142%). The raw edge stays unclipped: it is the Track record page's number. UNCLIPPED matched edge (13 Nov 2026, `s_unc`):
    # the same leave-out size x liquidity comparison on the raw returns, so the effect of the clipping itself can be seen.
    # FACTOR-ADJUSTED benchmark (13 Nov 2026, audit stage 3): the size x liquidity bucket cannot see that signals pile up in one sector
    # on a day that sector rallies, or in stocks that just ran up. So a second benchmark adds, to the bucket mean, the amount by which
    # the signal's SECTOR (tickers.sector), its 5-day price change tercile (signal_components.price_chg_5d) and its 20-day strength
    # against IHSG tercile (rs_ihsg_20d) beat the whole day's average, each as a leave-out mean (the same-tag stocks are excluded
    # from every group) on the same session. It is an additive first-order correction, not a joint regression: the cells are too
    # sparse to match on all factors at once. A group with no non-flagged stock contributes 0. Stocks without a past return fall into
    # their own 0 group. Stocks without a sector (NULL or '', 20 Nov 2026) fall into 'NA' and get NO sector correction: the sector map is
    # one snapshot of Sep 2026 (`ticker_profile_history`), so the sector-less names are mostly those that had delisted by then (26 of 27),
    # and their 'NA' group would be a peer group chosen with hindsight. Before, COALESCE missed '' and they formed a '' group of their own.
    # Same winsorised returns, same rows as the matched edge, so the two stay comparable.
    grouped = [
        ("r_bm", "SELECT session_date, sz, lq, sum(r5) AS s5, sum(r5u) AS s5u, count(*) AS n5 FROM r_bk GROUP BY 1, 2, 3", "(session_date, sz, lq)"),
        ("r_sm", "SELECT session_date, sec, sum(r5) AS s, count(*) AS n FROM r_bk GROUP BY 1, 2", "(session_date, sec)"),
        ("r_m5m", "SELECT session_date, mo5, sum(r5) AS s, count(*) AS n FROM r_bk GROUP BY 1, 2", "(session_date, mo5)"),
        ("r_m20m", "SELECT session_date, mo20, sum(r5) AS s, count(*) AS n FROM r_bk GROUP BY 1, 2", "(session_date, mo20)"),
        ("r_am", "SELECT session_date, sum(r5) AS s, count(*) AS n FROM r_bk GROUP BY 1", "(session_date)"),
        ("r_fl", "SELECT tag, session_date, sz, lq, sum(r5) AS fs, sum(r5u) AS fsu, count(*) AS fn FROM r_sb GROUP BY 1, 2, 3, 4",
         "(tag, session_date, sz, lq)"),
        ("r_fls", "SELECT tag, session_date, sec, sum(r5) AS fs, count(*) AS fn FROM r_sb GROUP BY 1, 2, 3", "(tag, session_date, sec)"),
        ("r_fl5", "SELECT tag, session_date, mo5, sum(r5) AS fs, count(*) AS fn FROM r_sb GROUP BY 1, 2, 3", "(tag, session_date, mo5)"),
        ("r_fl20", "SELECT tag, session_date, mo20, sum(r5) AS fs, count(*) AS fn FROM r_sb GROUP BY 1, 2, 3", "(tag, session_date, mo20)"),
        ("r_fla", "SELECT tag, session_date, sum(r5) AS fs, count(*) AS fn FROM r_sb GROUP BY 1, 2", "(tag, session_date)"),
    ]
    adj = "COALESCE(lo_s - lo_a, 0) + COALESCE(lo_5 - lo_a, 0) + COALESCE(lo_20 - lo_a, 0)"
    stmts = [
        # every traded stock-day with its clipped (r5) and unclipped (r5u) 5-day return and its factor groups
        """CREATE TEMP TABLE r_bk ON COMMIT DROP AS
WITH base AS (
  SELECT r.session_date, r.ticker, r.r5, p.close * p.listed_shares AS mcap, p.value,
         COALESCE(NULLIF(t.sector, ''), 'NA') AS sec, sc.price_chg_5d AS m5, sc.rs_ihsg_20d AS m20
  FROM ret2_daily r JOIN price_bars p USING (session_date, ticker)
  LEFT JOIN tickers t ON t.ticker = r.ticker
  LEFT JOIN signal_components sc ON sc.session_date = r.session_date AND sc.ticker = r.ticker
  WHERE r.r5 IS NOT NULL AND p.value > 0 AND p.listed_shares > 0 AND r.session_date >= %(since)s{exit_clause}
), pc AS (
  SELECT session_date, percentile_cont(%(wlo)s) WITHIN GROUP (ORDER BY r5) AS lo,
         percentile_cont(%(whi)s) WITHIN GROUP (ORDER BY r5) AS hi
  FROM base GROUP BY 1
)
SELECT b.session_date, b.ticker, LEAST(GREATEST(b.r5, pc.lo), pc.hi) AS r5, b.r5 AS r5u, b.sec,
       ntile(5) OVER (PARTITION BY b.session_date ORDER BY b.mcap) AS sz,
       ntile(5) OVER (PARTITION BY b.session_date ORDER BY b.value) AS lq,
       CASE WHEN b.m5 IS NULL THEN 0 ELSE ntile(3) OVER (PARTITION BY b.session_date, (b.m5 IS NULL) ORDER BY b.m5) END AS mo5,
       CASE WHEN b.m20 IS NULL THEN 0 ELSE ntile(3) OVER (PARTITION BY b.session_date, (b.m20 IS NULL) ORDER BY b.m20) END AS mo20
FROM base b JOIN pc USING (session_date)""".replace("{exit_clause}", exit_clause),
        "CREATE INDEX ON r_bk (session_date, ticker)",
        "ANALYZE r_bk",
        # the flagged stock-days: each (tag, day, ticker) once, with the same groups
        f"""CREATE TEMP TABLE r_sb ON COMMIT DROP AS
SELECT g.tag, g.session_date, g.ticker, g.ret2_h5, bk.r5, bk.r5u, bk.sz, bk.lq, bk.sec, bk.mo5, bk.mo20
FROM (SELECT DISTINCT s.tag, s.session_date, s.ticker, s.ret2_h5 FROM {src} s WHERE s.ret2_h5 IS NOT NULL) g
JOIN r_bk bk ON bk.session_date = g.session_date AND bk.ticker = g.ticker""",
        "CREATE INDEX ON r_sb (session_date, ticker)",
        "ANALYZE r_sb",
        # the block of 5 consecutive trading days each session belongs to (the time cluster of the two-way standard errors)
        """CREATE TEMP TABLE r_days ON COMMIT DROP AS
SELECT session_date, ((row_number() OVER (ORDER BY session_date)) - 1) / %(block)s AS blk FROM market_breadth2""",
        "CREATE INDEX ON r_days (session_date)",
        "ANALYZE r_days",
    ]
    for name, select, index in grouped:
        stmts += [f"CREATE TEMP TABLE {name} ON COMMIT DROP AS {select}", f"CREATE INDEX ON {name} {index}", f"ANALYZE {name}"]
    stmts += [
        # one row per flagged stock-day with every benchmark already looked up
        f"""CREATE TEMP TABLE r_j ON COMMIT DROP AS
SELECT sb.tag, sb.session_date, sb.ticker, d.blk, (p.value >= %(liq)s) AS liq, sb.ret2_h5, mb.ret2_h5_all, sb.r5, sb.r5u,
       (bm.s5 - fl.fs) / (bm.n5 - fl.fn) AS lo_b,
       (bm.s5u - fl.fsu) / (bm.n5 - fl.fn) AS lo_bu,
       CASE WHEN sb.sec <> 'NA' AND sm.n > fls.fn THEN (sm.s - fls.fs) / (sm.n - fls.fn) END AS lo_s,
       CASE WHEN m5m.n > fl5.fn THEN (m5m.s - fl5.fs) / (m5m.n - fl5.fn) END AS lo_5,
       CASE WHEN m20m.n > fl20.fn THEN (m20m.s - fl20.fs) / (m20m.n - fl20.fn) END AS lo_20,
       CASE WHEN am.n > fla.fn THEN (am.s - fla.fs) / (am.n - fla.fn) END AS lo_a,
       LEAST(%(cap)s, %(fee)s
             + (CASE WHEN p.close < 200 THEN 1 WHEN p.close < 500 THEN 2 WHEN p.close < 2000 THEN 5 WHEN p.close < 5000 THEN 10 ELSE 25 END) / p.close
             + 2 * %(kappa)s * COALESCE(sc.atr14 / p.close, 0.03) * sqrt(%(qty)s / GREATEST(p.value, 1))) AS cost_i
FROM r_sb sb
JOIN market_breadth2 mb ON mb.session_date = sb.session_date
JOIN r_days d ON d.session_date = sb.session_date
JOIN price_bars p ON p.session_date = sb.session_date AND p.ticker = sb.ticker
JOIN r_bm bm ON bm.session_date = sb.session_date AND bm.sz = sb.sz AND bm.lq = sb.lq
JOIN r_fl fl ON fl.tag = sb.tag AND fl.session_date = sb.session_date AND fl.sz = sb.sz AND fl.lq = sb.lq
JOIN r_sm sm ON sm.session_date = sb.session_date AND sm.sec = sb.sec
JOIN r_fls fls ON fls.tag = sb.tag AND fls.session_date = sb.session_date AND fls.sec = sb.sec
JOIN r_m5m m5m ON m5m.session_date = sb.session_date AND m5m.mo5 = sb.mo5
JOIN r_fl5 fl5 ON fl5.tag = sb.tag AND fl5.session_date = sb.session_date AND fl5.mo5 = sb.mo5
JOIN r_m20m m20m ON m20m.session_date = sb.session_date AND m20m.mo20 = sb.mo20
JOIN r_fl20 fl20 ON fl20.tag = sb.tag AND fl20.session_date = sb.session_date AND fl20.mo20 = sb.mo20
JOIN r_am am ON am.session_date = sb.session_date
JOIN r_fla fla ON fla.tag = sb.tag AND fla.session_date = sb.session_date
LEFT JOIN signal_components sc ON sc.session_date = sb.session_date AND sc.ticker = sb.ticker
WHERE bm.n5 > fl.fn""",
        "CREATE INDEX ON r_j (tag, session_date)",
        "ANALYZE r_j",
    ]
    daily = f"""
SELECT tag, session_date, liq, count(*) AS n,
       sum(ret2_h5 - ret2_h5_all) AS s_raw,
       sum(r5 - lo_b) AS s_neut,
       sum(cost_i) AS cost,
       sum(r5 - (lo_b + {adj})) AS s_fac,
       sum(r5u - lo_bu) AS s_unc
FROM r_j
GROUP BY 1, 2, 3
"""
    if horizon != 5:
        stmts = _for_horizon(stmts, HORIZONS[horizon])
    if not with_cluster:
        return stmts, daily, None
    # TWO-WAY CLUSTERING (13 Nov 2026): signals of the same stock on neighbouring days move together, and so do all signals of one
    # block of days. Per (scope, tag, stock, block) cell the sum of x - mean, then the Cameron-Gelbach-Miller pieces: the sum of
    # squared cluster sums over STOCKS, over BLOCKS and over CELLS (the intersection), for the four measures. Done in SQL so only
    # one small row per (scope, tag) comes back.
    cell = f"""CREATE TEMP TABLE r_cell ON COMMIT DROP AS
SELECT v.sc AS scope, j.tag, j.ticker, j.blk, count(*) AS n,
       sum(j.r5 - j.lo_b) AS x_neut,
       sum(j.r5 - (j.lo_b + COALESCE(j.lo_s - j.lo_a, 0) + COALESCE(j.lo_5 - j.lo_a, 0) + COALESCE(j.lo_20 - j.lo_a, 0))) AS x_fac,
       sum(j.r5u - j.lo_bu) AS x_unc,
       sum(j.r5 - j.lo_b - j.cost_i) AS x_net
FROM r_j j CROSS JOIN (VALUES ('all'), ('liquid')) v(sc)
WHERE v.sc = 'all' OR j.liq
GROUP BY v.sc, j.tag, j.ticker, j.blk"""
    stmts += [cell, "CREATE INDEX ON r_cell (scope, tag)", "ANALYZE r_cell"]
    sums = lambda grp: ("sum(a * a) AS a2, sum(b * b) AS b2, sum(c * c) AS c2, sum(d * d) AS d2, count(*) AS g FROM ("
                        f"SELECT scope, tag, {grp}, sum(e_neut) AS a, sum(e_fac) AS b, sum(e_unc) AS c, sum(e_net) AS d FROM r_e GROUP BY scope, tag, {grp}) q "
                        "GROUP BY scope, tag")
    stmts.append("""CREATE TEMP TABLE r_e ON COMMIT DROP AS
SELECT c.scope, c.tag, c.ticker, c.blk, c.n, t.nn, t.m_neut, t.m_fac, t.m_unc, t.m_net,
       c.x_neut - t.m_neut * c.n AS e_neut, c.x_fac - t.m_fac * c.n AS e_fac, c.x_unc - t.m_unc * c.n AS e_unc, c.x_net - t.m_net * c.n AS e_net
FROM r_cell c JOIN (SELECT scope, tag, sum(n) AS nn, sum(x_neut) / sum(n) AS m_neut, sum(x_fac) / sum(n) AS m_fac,
                           sum(x_unc) / sum(n) AS m_unc, sum(x_net) / sum(n) AS m_net FROM r_cell GROUP BY scope, tag) t USING (scope, tag)""")
    cluster = f"""
SELECT t.scope, t.tag, t.nn, t.m_neut, t.m_fac, t.m_unc, t.m_net,
       s.g AS gs, s.a2 AS sa, s.b2 AS sb, s.c2 AS sc, s.d2 AS sd,
       b.g AS gb, b.a2 AS ba, b.b2 AS bb, b.c2 AS bc, b.d2 AS bd,
       c.a2 AS ca, c.b2 AS cb, c.c2 AS cc, c.d2 AS cd
FROM (SELECT DISTINCT scope, tag, nn, m_neut, m_fac, m_unc, m_net FROM r_e) t
JOIN (SELECT scope, tag, {sums('ticker')}) s ON s.scope = t.scope AND s.tag = t.tag
JOIN (SELECT scope, tag, {sums('blk')}) b ON b.scope = t.scope AND b.tag = t.tag
JOIN (SELECT scope, tag, sum(e_neut * e_neut) AS a2, sum(e_fac * e_fac) AS b2, sum(e_unc * e_unc) AS c2, sum(e_net * e_net) AS d2
      FROM r_e GROUP BY scope, tag) c ON c.scope = t.scope AND c.tag = t.tag
"""
    return stmts, daily, cluster


def _for_horizon(stmts: list[str], col: str) -> list[str]:
    """The setup statements for a horizon other than 5 days (`col` comes from HORIZONS, never user input). Fails loudly when the
    text it rewrites is not found, so a later edit of the query cannot silently turn this into a 5-day measurement."""
    out: list[str] = []
    seen = {"bk": 0, "j": 0}
    for st in stmts:
        if st.startswith("CREATE TEMP TABLE r_bk"):
            assert "r.r5 IS NOT NULL" in st and "SELECT r.session_date, r.ticker, r.r5," in st
            st = st.replace("SELECT r.session_date, r.ticker, r.r5,", f"SELECT r.session_date, r.ticker, r.{col},", 1)
            st = st.replace("WHERE r.r5 IS NOT NULL", f"WHERE r.{col} IS NOT NULL", 1)
            # the query keeps its historical column names: `r5` here is the return over the chosen horizon
            st = st.replace(f"r.{col},", f"r.{col} AS r5,", 1)
            seen["bk"] += 1
        elif st.startswith("CREATE TEMP TABLE r_j"):
            assert "JOIN market_breadth2 mb ON mb.session_date = sb.session_date" in st
            # market_breadth2 only has 1/3/5/10-day averages: take the all-stock average of the chosen horizon from the same rows
            out += [f"CREATE TEMP TABLE r_mb ON COMMIT DROP AS SELECT session_date, avg({col}) AS ret2_h5_all FROM ret2_daily "
                    f"WHERE {col} IS NOT NULL GROUP BY 1", "CREATE INDEX ON r_mb (session_date)", "ANALYZE r_mb"]
            st = st.replace("JOIN market_breadth2 mb ON", "JOIN r_mb mb ON", 1)
            seen["j"] += 1
        out.append(st)
    assert seen == {"bk": 1, "j": 1}, seen
    return out


def _sql(source: str | None = None, horizon: int = 5) -> str:
    """The whole research query as one text (the statements separated by semicolons): what the tests read. `load_series` runs the
    statements one by one."""
    setup, daily, cluster = _statements(source, horizon=horizon)
    return ";\n".join([*setup, daily, *([cluster] if cluster else [])])


WORK_MEM_DEFAULT = "128MB"


def work_mem() -> str:
    """Per-operation sort/hash memory for the research query: VG_RESEARCH_WORK_MEM (e.g. 64MB, 256MB), default 128MB. Anything
    that is not a plain size falls back to the default (it reaches Postgres as a parameter, never as SQL text)."""
    import os
    import re

    v = os.environ.get("VG_RESEARCH_WORK_MEM", "").strip()
    return v if re.fullmatch(r"\d{1,5}(kB|MB|GB)", v) else WORK_MEM_DEFAULT


def load_series(source: str | None = None, with_cluster: bool = False, data_since: date | None = None, horizon: int = 5,
                *, block: int | None = None, exit_traded_only: bool = False):
    """(calendar, rows, index_close) -- and, with `with_cluster`, a fourth item: {scope: {tag: pieces for the two-way standard errors}}.
    rows: [(tag, day, liquid, n, s_raw, s_neut, cost, s_fac, s_unc)]. `source`: see _sql. The cluster statements are only run on
    request (`run` asks; the broker and pattern studies do not). `data_since` restricts the stock-days used to that date onward: a
    DIAGNOSTIC to check the query on a small slice (a few months) without the memory of the whole history, never for a real result."""
    from .db import connect

    with connect() as conn, conn.cursor() as cur:
        # More sort/hash memory for THIS transaction only (11 Nov 2026). With the server default of 4 MB every sort of the
        # ~1.2M stock-day rows spilled to temp files; one run wrote several GB inside WSL, and WSL's virtual disk on C: grew
        # by ~6 GB per run without ever shrinking (C: filled up once). set_config(..., true) ends with the transaction.
        cur.execute("SELECT set_config('work_mem', %s, true)", (work_mem(),))
        cur.execute("SELECT session_date FROM market_breadth2 ORDER BY session_date")
        calendar = [r[0] for r in cur.fetchall()]
        params = {"liq": LIQUID_VALUE_IDR, "cap": COST_CAP, "fee": FEE, "kappa": KAPPA, "qty": QTY_IDR, "wlo": WINSOR, "whi": 1 - WINSOR,
                  "block": block or block_for(horizon), "since": data_since or date(1900, 1, 1)}
        setup, daily, cluster = _statements(source, with_cluster, horizon, exit_traded_only=exit_traded_only)
        for stmt in setup:                                  # temp tables (dropped when this transaction ends), indexed and analysed
            cur.execute(stmt, params)
        cur.execute(daily, params)
        rows = [(t, d, bool(l), int(n), float(a), float(b), float(c), float(f), float(u)) for t, d, l, n, a, b, c, f, u in cur.fetchall()]
        pieces: dict = {}
        if cluster:
            cur.execute(cluster, params)
            for r in cur.fetchall():
                pieces.setdefault(r[0], {})[r[1]] = _cluster_row(r)
        cur.execute("SELECT session_date, close FROM index_bars WHERE index_code = 'COMPOSITE' ORDER BY session_date")
        index_close = {d: float(c) for d, c in cur.fetchall() if c}
    return (calendar, rows, index_close, pieces) if with_cluster else (calendar, rows, index_close)


def block_for(horizon: int) -> int:
    """Days per bootstrap / cluster block: the original 5, or the horizon itself when it is longer (overlapping return windows share a block)."""
    return max(BLOCK, horizon)


def embargo_for(horizon: int) -> int:
    """Trading days purged from the end of each walk-forward fold: the original 10, or the horizon when it is longer."""
    return max(EMBARGO, horizon)


def _cluster_row(r) -> dict:
    """One (scope, tag) row of the cluster SELECT as plain floats: N, the four means, and for each measure (matched, adjusted,
    unclipped, after-cost) the sums of squared cluster sums over stocks, blocks and cells."""
    scope, tag, nn, m_neut, m_fac, m_unc, m_net, gs, sa, sb, sc, sd, gb, ba, bb, bc, bd, ca, cb, cc, cd = r
    f = float
    return {"n": f(nn), "gs": int(gs), "gb": int(gb),
            "neut": {"mean": f(m_neut), "vs": f(sa), "vb": f(ba), "vc": f(ca)},
            "fac": {"mean": f(m_fac), "vs": f(sb), "vb": f(bb), "vc": f(cb)},
            "unc": {"mean": f(m_unc), "vs": f(sc), "vb": f(bc), "vc": f(cc)},
            "net": {"mean": f(m_net), "vs": f(sd), "vb": f(bd), "vc": f(cd)}}


def arrays(calendar: list[date], rows: list[tuple], *, scope: str, since: date | None = None) -> tuple[list[date], dict]:
    """Per-tag arrays aligned with the calendar (restricted to days >= since). scope: 'all' or 'liquid'."""
    days = [d for d in calendar if since is None or d >= since]
    pos = {d: i for i, d in enumerate(days)}
    per: dict[str, dict] = {}
    for tag, day, liq, n, raw, neut, cost, fac, unc in rows:
        if day not in pos or (scope == "liquid" and not liq):
            continue
        a = per.setdefault(tag, {k: [0.0] * len(days) for k in ("n", "raw", "neut", "cost", "fac", "unc")})
        i = pos[day]
        a["n"][i] += n
        a["raw"][i] += raw
        a["neut"][i] += neut
        a["cost"][i] += cost
        a["fac"][i] += fac
        a["unc"][i] += unc
    return days, per


def run(forward_since: date | None, *, reps: int = REPS, source: str | None = None, data_since: date | None = None,
        horizon: int = 5, block: int | None = None, exit_traded_only: bool = False) -> dict:
    """`block` (default `block_for(horizon)`) is the bootstrap AND cluster block; `exit_traded_only` leaves out stock-days whose 5-session
    exit did not trade. Both exist for `sensitivity`; the saved dashboard result always uses the defaults."""
    blk = block or block_for(horizon)
    calendar, rows, index_close, pieces = load_series(source, with_cluster=True, data_since=data_since, horizon=horizon, block=blk,
                                                      exit_traded_only=exit_traded_only)
    result: dict = {"window": [calendar[0].isoformat(), calendar[-1].isoformat()] if calendar else None,
                    "forward_since": forward_since.isoformat() if forward_since else None,
                    "params": {"horizon": horizon, "block": blk, "exit_traded_only": exit_traded_only, "reps": reps, "embargo": embargo_for(horizon), "fold": "half-year", "regime_window": REGIME_WINDOW,
                               "regime_band": REGIME_BAND, "fee": FEE, "kappa": KAPPA, "qty_idr": QTY_IDR, "alpha": ALPHA,
                               "winsor": WINSOR, "hurdle_net": HURDLE_NET, "min_n": MIN_N, "min_days": MIN_DAYS, "min_eff_blocks": MIN_EFF_BLOCKS, "factors": "sector, 5d price change tercile, 20d relative strength tercile"},
                    "results": {}}
    for scope in ("all", "liquid"):
        for window, since in (("full", None), ("forward", forward_since)):
            if window == "forward" and since is None:
                continue
            days, per = arrays(calendar, rows, scope=scope, since=since)
            res = analyze(days, per, index_close, reps=reps, cluster=pieces.get(scope) if since is None else None,
                          block=blk, embargo=embargo_for(horizon))
            result["results"].setdefault(scope, {})[window] = res
    return result


# ---------------------------------------------------------------------------------------
# Sensitivity (20 Nov 2026, audit stage 1 #6, stage 2 #2 and #7): does a verdict depend on a measurement choice?
# ---------------------------------------------------------------------------------------

SNAPSHOT_MISMATCH_FLAG = "broker_snapshot_mismatch"     # flags.SNAPSHOT_MISMATCH (not imported: flags imports engine + quality)


def source_without_flag(flag: str, source: str | None = None) -> str:
    """The tag rows (default engine.EVAL_SOURCE) minus every row that signal_flags marks with `flag`. `flag` is a code constant."""
    from .engine import EVAL_SOURCE

    src = source or EVAL_SOURCE
    return (f"(SELECT e.* FROM {src} e WHERE NOT EXISTS (SELECT 1 FROM signal_flags f WHERE f.session_date = e.session_date "
            f"AND f.ticker = e.ticker AND f.tag = e.tag AND '{flag}' = ANY(f.flags)))")


SENSITIVITY_VARIANTS = (
    ("base", "as saved to the dashboard", {}),
    ("exit_traded", "stock-days whose 5-session exit did not trade left out (signals and peers)", {"exit_traded_only": True}),
    ("no_snapshot_mismatch", "signals flagged broker_snapshot_mismatch left out", {"source": "MISMATCH"}),
    ("block_2h", "bootstrap and cluster block = 2 x horizon", {"block": "2H"}),
)


def sensitivity(forward_since: date | None, *, reps: int = REPS, horizon: int = 5) -> dict:
    """Runs the full measurement once per variant (several minutes each) and returns {variant: run() result}. Read-only: nothing saved."""
    out: dict = {}
    for name, _what, kw in SENSITIVITY_VARIANTS:
        args = dict(kw)
        if args.get("source") == "MISMATCH":
            args["source"] = source_without_flag(SNAPSHOT_MISMATCH_FLAG)
        if args.get("block") == "2H":
            args["block"] = 2 * horizon
        out[name] = run(forward_since, reps=reps, horizon=horizon, **args)
    return out


def format_sensitivity(results: dict, scope: str = "all", window: str = "full") -> str:
    """One row per pattern: the verdict and the sector + momentum adjusted edge under each variant; '*' marks a verdict that differs from
    the base run."""
    names = [n for n, _w, _k in SENSITIVITY_VARIANTS if n in results]
    base = results["base"]["results"].get(scope, {}).get(window, {})
    lines = [f"sensitivity (retrospective; scope={scope}, sample={window})"]
    lines += [f"  {n}: {w}" for n, w, _k in SENSITIVITY_VARIANTS if n in results]
    lines.append(f"{'pattern':26} " + " ".join(f"{n:>34}" for n in names))
    changed = 0
    for tag in sorted(base, key=lambda t: -base[t]["n"]):
        cells = []
        for n in names:
            r = results[n]["results"].get(scope, {}).get(window, {}).get(tag)
            if r is None:
                cells.append(f"{'(no rows)':>34}")
                continue
            fac = (r.get("edge_fac") or {}).get("point")
            mark = "*" if r["strength"] != base[tag]["strength"] else " "
            changed += mark == "*"
            cells.append(f"{mark}{r['strength'][:22]:>22} {('n/a' if fac is None else f'{fac * 100:+.2f}%'):>10}")
        lines.append(f"{tag:26} " + " ".join(cells))
    lines.append(f"verdicts that differ from the base run: {changed}")
    return "\n".join(lines)


SNAPSHOT_NAME = "research_v1"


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


def format_text(result: dict, scope: str = "all", window: str = "full") -> str:
    res = result["results"].get(scope, {}).get(window, {})
    lines = [f"window {result['window']}  scope={scope}  sample={window}  (retrospective; neutral = size x liquidity matched; costs modelled per signal)",
             f"{'pattern':26} {'n':>7} {'days':>5} {'raw edge [95% CI]':>24} {'neutral [95% CI]':>24} {'qN':>5} {'sector+mom [CI]':>24} {'qF':>5} {'by stock+time [CI]':>24} {'unclipped [CI]':>24} {'qU':>5} {'net of cost [CI]':>24} {'q':>6} {'folds+':>6}  verdict"]

    def cell(e):
        if e["point"] is None or e["lo"] is None:
            return "n/a"
        return f"{e['point'] * 100:+.2f} [{e['lo'] * 100:+.2f},{e['hi'] * 100:+.2f}]"

    for tag, r in sorted(res.items(), key=lambda kv: -kv[1]["n"]):
        q = "-" if r.get("q_net") is None else f"{r['q_net']:.2f}"
        fp = "-" if r.get("folds_pos") is None else f"{r['folds_pos'] * 100:.0f}%"
        qn = "-" if r.get("q_neut") is None else f"{r['q_neut']:.2f}"
        qf = "-" if r.get("q_fac") is None else f"{r['q_fac']:.2f}"
        fac = cell(r["edge_fac"]) if r.get("edge_fac") else "n/a"
        two = cell(r["cl"]["neut"]) if r.get("cl") else "n/a"
        unc = cell(r["edge_unc"]) if r.get("edge_unc") else "n/a"
        qu = "-" if r.get("q_unc") is None else f"{r['q_unc']:.2f}"
        mom = " (price-based)" if r.get("price_conditioned") else ""
        avoid = f" [AVOID-SIGNAL: matched shortfall {r['avoid_value'] * 100:.2f}% per trade]" if r.get("avoid") else ""
        lines.append(f"{tag:26} {r['n']:7d} {r['days']:5d} {cell(r['edge_raw']):>24} {cell(r['edge_neut']):>24} {qn:>5} "
                     f"{fac:>24} {qf:>5} {two:>24} {unc:>24} {qu:>5} {cell(r['edge_net']):>24} {q:>6} {fp:>6}  {r['strength']}{mom}{avoid}")
    return "\n".join(lines)
