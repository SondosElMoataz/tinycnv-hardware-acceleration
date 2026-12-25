from common import *
# Optimistic mixed-dataflow bound: per layer the best of four dataflows, free switching, union hardware = max of each resource.
P=["mult","rows","cols","lanes","crs","nib","wbits","drain","pow2"]
key=np.zeros(len(A),np.int64)
for p in P:
    u,inv=np.unique(c(p),return_inverse=True); key=key*len(u)+inv
lay=[I[k] for k in('c1','c2','c3','f1','f2')]
ok=(c('mult')==0)&(c('wbits')<=2048)
import collections
def study(ok,name):
    per={}
    ku=np.unique(key[ok]); pos={k:i for i,k in enumerate(ku)}
    C=np.full((4,len(ku),5),1e9); R=np.zeros((4,len(ku),4)); 
    for df in range(4):
        m=np.where(ok&(c('df')==df))[0]
        if df==0: m=m[np.lexsort((c('cycles')[m],))][::-1]  # fastest slots written last
        ix=np.array([pos[k] for k in key[m]]); C[df][ix]=A[m][:,lay]; R[df][ix]=np.stack([lutp[m],ffp[m],brp[m],dsp[m]],1)
    have=(C[:,:,0]<1e9).all(0)
    pure=C.sum(2); mix=C.min(0).sum(1); which=C.argmin(0)
    Rany=R.max(0)
    for B in (20,35,50,70,100):
        lim=lambda R_:(R_[:,0]<=B)&(R_[:,1]<=max(B,35))&(R_[:,2]<=max(25,B))
        bp=min((pure[d][lim(R[d])].min(),str(DF[d])) for d in range(4) if lim(R[d]).any())
        # optimistic: mixed hardware costs only the CHEAPEST member's resources
        okm=have&lim(R.min(0)); j=np.where(okm)[0][mix[okm].argmin()]
        oku=have&lim(Rany); s=''
        if oku.any():
            q=np.where(oku)[0][mix[oku].argmin()]; s=f'union hw {mix[q]:.0f} {DF[which[q]]}'
        print(name,B,'pure',bp,'| mixed, cheapest-member cost',int(mix[j]),list(DF[which[j]]),'|',s)
    m=have; g=pure[0][m]/mix[m]; bestpure=pure[:,m].min(0)/mix[m]
    print(' gain of mixing over best pure on the same array: median %.3f p90 %.3f max %.3f ; over OS median %.3f'%(np.median(bestpure),np.quantile(bestpure,.9),bestpure.max(),np.median(g)))
    good=m.copy(); 
study(ok,'lut'); 
