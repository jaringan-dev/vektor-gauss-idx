import csv, math, sys
from collections import defaultdict
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from vg.research import two_way, bh_qvalues
M = ("s_ex", "s_raw_net", "s_ex_net", "s_cost")
cells = defaultdict(dict)       # bucket -> {(ticker, blk): [n, ex, raw_net, ex_net, cost, half]}
for r in csv.DictReader(open("h5.csv")):
    d0 = r["d0"]; h = d0[:4] + ("H1" if int(d0[5:7]) <= 6 else "H2")
    cells[r["bucket"]][(r["ticker"], int(r["blk"]))] = [float(r["n"])] + [float(r[m]) for m in M] + [h]
def stat(cs, j):
    """mean and two-way cluster-robust CI of metric j (1=ex,2=raw_net,3=ex_net,4=cost) over cell dict"""
    N = sum(c[0] for c in cs.values())
    if N <= 0: return None
    mu = sum(c[j] for c in cs.values()) / N
    S_s, S_b, S_c = defaultdict(float), defaultdict(float), 0.0
    vc = 0.0
    for (tk, b), c in cs.items():
        e = c[j] - mu * c[0]
        S_s[tk] += e; S_b[b] += e; vc += e * e
    m = {"mean": mu, "vs": sum(v*v for v in S_s.values()), "vb": sum(v*v for v in S_b.values()), "vc": vc}
    r = two_way(m, N, len(S_s), len(S_b)); r["n"] = N; r["stocks"] = len(S_s)
    return r
def p2(r):
    if not r or not r.get("se"): return 1.0
    return math.erfc(abs(r["point"]/r["se"]) / math.sqrt(2))
def f(r, sc=100): return f"{r['point']*sc:+6.2f} [{r['lo']*sc:+6.2f},{r['hi']*sc:+6.2f}]"
allc = cells["ALL"]
base = stat(allc, 2); basec = stat(allc, 4)
print(f"ALL liquid stock-days: n={int(base['n'])}, raw 5d return after cost {f(base)} %, mean modelled cost {basec['point']*100:.2f}%")
tags = [k for k in cells if k.startswith("TAG ") and sum(c[0] for c in cells[k].values()) >= 2000]
print("\nPART 1: 5-day, full sample, two-way cluster-robust (stock x 5-day block) 95% CI, % per trade; q = BH over", len(tags), "tags")
rows = []
for k in tags:
    ex, rn, en = stat(cells[k], 1), stat(cells[k], 2), stat(cells[k], 3)
    rows.append((k, ex, rn, en, stat(cells[k], 4)["point"]))
qs = bh_qvalues([p2(r[1]) for r in rows]); q_en = bh_qvalues([p2(r[3]) for r in rows])
print("tag".ljust(26), "n    stocks | excess5 pre-cost [CI]       q    | excess5 net of cost [CI]     q   | cost")
for (k, ex, rn, en, co), q, qn in sorted(zip(rows, qs, q_en), key=lambda x: -x[0][1]["point"]):
    print(k[4:][:25].ljust(26), f"{int(ex['n']):>6} {ex['stocks']:>4} | {f(ex)} {q:.3f}{'*' if q<.05 else ' '} | {f(en)} {qn:.3f}{'*' if qn<.05 else ' '} | {co*100:.2f}")
print("pre-cost pass q<0.05:", sum(q < .05 for q in qs), "| net-of-cost pass q<0.05 with positive point:", sum((q < .05 and r[3]['point'] > 0) for r, q in zip(rows, q_en)),
      "| net-of-cost pass NEGATIVE:", sum((q < .05 and r[3]['point'] < 0) for r, q in zip(rows, q_en)))
H = sorted({c[5] for c in allc.values()})
print("\nPART 2: expanding-window walk-forward, 5-day horizon (select on past halves only: pre-cost excess CI above 0, long only)")
print("test half | #sel | excess pre-cost % [CI] | excess net % [CI] | raw net % [CI]  (ALL-stocks raw net)")
agg_all = {}
for t in range(2, len(H)):
    train, h = set(H[:t]), H[t]
    sel = []
    for k in tags:
        cs = {x: c for x, c in cells[k].items() if c[5] in train}
        if sum(c[0] for c in cs.values()) < 1000: continue
        r = stat(cs, 1)
        if r and r.get("lo") is not None and r["lo"] > 0: sel.append(k)
    pooled = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0, 0.0, h])
    for k in sel:
        for x, c in cells[k].items():
            if c[5] == h:
                p = pooled[x]
                for i in range(5): p[i] += c[i]
    ball = {x: c for x, c in allc.items() if c[5] == h}
    if not pooled: print(h, "none selected"); continue
    r1, r3, r2, rb = stat(pooled, 1), stat(pooled, 3), stat(pooled, 2), stat(ball, 2)
    for x, c in pooled.items(): agg_all[(x, h)] = c
    print(h.ljust(9), f"| {len(sel):3d} | {f(r1)}{'*' if r1['lo']>0 else ' '} | {f(r3)}{'*' if r3['lo']>0 else ' '} | {f(r2)} ({rb['point']*100:+.2f})")
if agg_all:
    P = {x: c for x, c in agg_all.items()}
    print("ALL OOS half-years pooled:", "excess pre-cost", f(stat(P, 1)), "| excess net", f(stat(P, 3)), "| raw net", f(stat(P, 2)))
