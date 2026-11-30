import csv, sys
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from vg.research import interval
rows = list(csv.DictReader(open("nd.csv")))
days = sorted({r["d"] for r in rows if r["bucket"] == "ALL"}); ix = {d: i for i, d in enumerate(days)}
by = {}
for r in rows:
    by.setdefault(r["bucket"], []).append(r)
def series(rs, col):
    s = [0.0]*len(days); n = [0.0]*len(days)
    for r in rs: s[ix[r["d"]]] += float(r[col]); n[ix[r["d"]]] += float(r["n"])
    return s, n
def line(name, rs):
    s, n = series(rs, "s_up"); N = sum(n)
    if N < 2000: return None
    raw_up = sum(s)/N
    out = [name[:30].ljust(30), f"{int(N):>7}", f"{raw_up*100:5.1f}%"]
    for col in ("a_up", "a_dn", "a_ret"):
        s, n = series(rs, col); i = interval(s, n, reps=1000)
        sc = 100
        out.append(f"{i['point']*sc:+6.2f} [{i['lo']*sc:+6.2f},{i['hi']*sc:+6.2f}]" + ("*" if (i['lo']>0 or i['hi']<0) else " "))
    return "  ".join(out)
print("bucket".ljust(30), " n(liq)  P(up)   adj dP(up) pp [95%]      adj dP(down) pp [95%]    adj next ret % [95%]")
for k in sorted(by):
    if k.startswith("TAG"): continue
    l = line(k, by[k]); l and print(l)
print()
res = []
for k in by:
    if k.startswith("TAG"):
        l = line(k, by[k])
        if l: res.append(l)
print("TAGS (liquid, n>=2000), * = interval excludes 0 (unadjusted for multiple testing)")
for l in sorted(res): print(l)
print("tags tested:", len(res), " expected false '*' per column at 5%:", round(len(res)*0.05,1))
