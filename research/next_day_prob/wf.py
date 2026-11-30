import csv, sys
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from vg.research import interval
rows = list(csv.DictReader(open("nd.csv")))
def half(d): return d[:4] + ("H1" if int(d[5:7]) <= 6 else "H2")
days = sorted({r["d"] for r in rows if r["bucket"]=="ALL"}); ix={d:i for i,d in enumerate(days)}
H = sorted({half(d) for d in days})
by={}
for r in rows:
    if r["bucket"].startswith("TAG "): by.setdefault(r["bucket"][4:],[]).append(r)
tags=[k for k,v in by.items() if sum(float(r["n"]) for r in v)>=2000]
def agg(k,h,col):
    s=n=0.0
    for r in by[k]:
        if half(r["d"])==h: s+=float(r[col]); n+=float(r["n"])
    return (s/n if n>=100 else None), n
print("PART 1: edge per half-year (next-day excess return, % ) ; ", " ".join(H))
stab=[]
for k in sorted(tags):
    e=[agg(k,h,"a_ret")[0] for h in H]; v=[x for x in e if x is not None]
    pos=sum(x>0 for x in v); neg=sum(x<0 for x in v)
    stab.append((k,e,pos,neg,len(v)))
    print(k[:26].ljust(26)," ".join(("  n/a " if x is None else f"{x*100:+6.2f}") for x in e), f"  pos {pos}/{len(v)}")
print()
for lab,f in (("positive in >=75% of half-years",lambda p,n,m:p/m>=.75),("negative in >=75%",lambda p,n,m:n/m>=.75)):
    print(lab+":", sum(1 for k,e,p,n,m in stab if f(p,n,m)), "of", len(stab))
print("\nPART 2: expanding-window walk-forward (select on past only, test on next half-year; 1-day horizon so no overlap)")
def pooled(sel,h,col,sign):
    s=[0.0]*len(days); n=[0.0]*len(days)
    for k in sel:
        for r in by[k]:
            if half(r["d"])==h: i=ix[r["d"]]; s[i]+=sign[k]*float(r[col]); n[i]+=float(r["n"])
    return s,n
print("test half | selected(+ / -) | OOS ret % [95%] (long + / short - signs as picked) | OOS dP(up) pp [95%]")
tot={"a_ret":[0.0]*len(days),"a_up":[0.0]*len(days)}; totn=[0.0]*len(days)
for t in range(2,len(H)):
    train=H[:t]; h=H[t]; sign={}
    for k in tags:
        s=[0.0]*len(days); n=[0.0]*len(days)
        for r in by[k]:
            if half(r["d"]) in train: i=ix[r["d"]]; s[i]+=float(r["a_ret"]); n[i]+=float(r["n"])
        if sum(n)<1000: continue
        i=interval(s,n,reps=400)
        if i["lo"]>0: sign[k]=1
        elif i["hi"]<0: sign[k]=-1
    if not sign: print(h,"none selected"); continue
    out=[]
    for col in ("a_ret","a_up"):
        s,n=pooled(list(sign),h,col,sign); i=interval(s,n,reps=2000)
        out.append(f"{i['point']*100:+.3f} [{i['lo']*100:+.3f},{i['hi']*100:+.3f}]"+("*" if i['lo']>0 else ""))
        for j in range(len(days)): tot[col][j]+=s[j]
    totn=[a+b for a,b in zip(totn,pooled(list(sign),h,"a_ret",sign)[1])]
    print(h.ljust(9),f"| {sum(v>0 for v in sign.values()):2d} / {sum(v<0 for v in sign.values()):2d}".ljust(17),"|",out[0].ljust(30),"|",out[1])
print("\nALL OOS half-years pooled:")
for col in ("a_ret","a_up"):
    i=interval(tot[col],totn,reps=4000)
    print(f"  {col}: {i['point']*100:+.3f} [{i['lo']*100:+.3f},{i['hi']*100:+.3f}]  one-sided p(>0)={i['p']:.4f}  n={int(sum(totn))}")
