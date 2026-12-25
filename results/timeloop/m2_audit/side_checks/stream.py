"""Heterogeneous layer pipeline (one engine per layer, FINN-like): smallest initiation interval for a multiplier budget."""
import math,itertools
from bound import LY
def engine(l):  # all unrollings (lanes, cycles)
    from bound import opts,kopts
    r={}
    for fm_,qm in opts(l['M']):
        for fc,qc in opts(l['C']):
            for fk,qk in (kopts() if l['K']==9 else [(1,1)]):
                for fp_,qp in ([(1,l['P'])]+[(2**i,math.ceil(l['P']*l['Q']/2**i)//1) for i in range(1,5)] if l['P']>1 else [(1,1)]):
                    q=qp*(l['Q'] if fp_==1 and l['P']>1 else 1); n=fm_*fc*fk*fp_; cyc=qm*qc*qk*q*l['B']
                    if n<=4608 and cyc<r.get(n,1e18): r[n]=cyc
    front=[];b=1e18
    for n in sorted(r):
        if r[n]<b: b=r[n]; front.append((n,b))
    return front
F={k:engine(v) for k,v in LY.items()}
for N in (576,1152,1728,2304,4608):
    lo=None
    for II in sorted({c for f in F.values() for _,c in f}):
        pick={k:next(((n,c) for n,c in f if c<=II),None) for k,f in F.items()}
        if None in pick.values(): continue
        if sum(p[0] for p in pick.values())<=N: lo=(II,pick);break
    II,p=lo; wb=4*(p['fc1'][0]+p['fc2'][0]); used=sum(x[0] for x in p.values())
    print(N,'II',II,'lanes used',used,p,'| sum of layer cycles',sum(x[1] for x in p.values()),'| FC weight bits/cycle',wb)
