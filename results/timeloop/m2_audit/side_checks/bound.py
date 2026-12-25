"""Mapping-independent bound: fewest compute cycles of any static integer unrolling with at most N multipliers."""
import math,sys
from functools import cache
LY={'conv1':dict(M=16,C=3,P=32,Q=32,K=9,B=2),'conv2':dict(M=32,C=16,P=16,Q=16,K=9,B=1),'conv3':dict(M=64,C=32,P=8,Q=8,K=9,B=1),'fc1':dict(M=64,C=1024,P=1,Q=1,K=1,B=1),'fc2':dict(M=10,C=64,P=1,Q=1,K=1,B=1)}
def opts(d):  # unroll f -> ceil(d/f); keep only minimal f for each quotient
    o={}
    for f in range(1,d+1): o.setdefault(math.ceil(d/f),f)
    return sorted((f,q) for q,f in o.items())
def kopts(): return [(1,9),(2,6),(3,3),(4,4),(5,3),(6,2),(9,1)]
def best(l,N):
    dims=[opts(l[d]) for d in 'MCPQB']+[kopts() if l['K']==9 else [(1,1)]]
    dims=[sorted(x) for x in dims]
    b=[math.inf]
    def rec(i,left,cyc):
        if i==len(dims): b[0]=min(b[0],cyc); return
        for f,q in dims[i]:
            if f>left: break
            rec(i+1,left//f,cyc*q)
    rec(0,N,1); return b[0]
if __name__=="__main__":
  for N in (64,256,576,1152,1536,1728,2304,3072,4608):
      r={k:best(v,N) for k,v in LY.items()}; fc=max(r['fc1'],128)
      tot=sum(r.values()); ops=(884736+2*1179648+65536+640)/N
      print(N,r,'sum',tot,'| with 2048b weight port',tot-r['fc1']+fc,'| op-ideal %.0f'%ops,flush=True)
