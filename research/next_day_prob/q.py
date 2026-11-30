import csv, sys
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from vg.research import interval, bh_qvalues
rows = list(csv.DictReader(open("nd.csv")))
days = sorted({r["d"] for r in rows if r["bucket"] == "ALL"}); ix = {d: i for i, d in enumerate(days)}
by = {}
for r in rows: by.setdefault(r["bucket"], []).append(r)
def ser(rs, col):
    s=[0.0]*len(days); n=[0.0]*len(days)
    for r in rs: s[ix[r["d"]]]+=float(r[col]); n[ix[r["d"]]]+=float(r["n"])
    return s,n
tags=[k for k in by if k.startswith("TAG ") and sum(float(r["n"]) for r in by[k])>=2000]
res={}
for k in tags:
    res[k]={}
    for col in ("a_up","a_ret"):
        s,n=ser(by[k],col); i=interval(s,n,reps=4000)
        res[k][col]=(i["point"],i["lo"],i["hi"],min(1.0,2*min(i["p"],i["p_neg"])))
for col,lab,sc in (("a_up","dP(up) pp",100),("a_ret","next-day return %",100)):
    ps=[res[k][col][3] for k in tags]; qs=bh_qvalues(ps)
    print(f"\n== {lab}: two-sided p, BH q over {len(tags)} tags")
    order=sorted(range(len(tags)), key=lambda j: ps[j])
    for j in order:
        k=tags[j]; pt,lo,hi,p=res[k][col]
        print(f"{k[4:][:27].ljust(27)} {pt*sc:+6.2f} [{lo*sc:+6.2f},{hi*sc:+6.2f}]  p={p:.4f}  q={qs[j]:.4f} {'PASS' if qs[j]<0.05 else ''}")
    print("pass q<0.05:", sum(q<0.05 for q in qs), "of", len(qs))
