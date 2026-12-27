import numpy as np
A=np.load(__import__('pathlib').Path(__file__).resolve().parents[4]/'build/m2_space_v2.npy')
N=["df","mult","rows","cols","lanes","crs","nib","slots","wbits","drain","pow2","c1","c2","c3","f1","f2","cycles","energy","lut_pe","lut","ff","bram","dsp","banks"]
I={n:i for i,n in enumerate(N)}
c=lambda n:A[:,I[n]]
L=c('rows')*c('cols')*c('lanes'); DF=np.array(["os","ws","is","rs"]); MU=["lut","dsp2","dsp4"]; DR=["row","row2","row4"]
lutp=c('lut')/2740.8; ffp=c('ff')/5481.6; brp=c('bram')/9.12; dsp=c('dsp')/25.2
fp=np.maximum.reduce([lutp,ffp,brp,dsp])
cu=1179648/(np.maximum(c('c2'),c('c3'))*L)
def casc(slots=None):  # DSP cascade: nine packed products summed before one unpack
    l=c('lanes'); s=c('slots'); g=np.ceil(l/9)
    pe=g*11+(g-1)*13+18+np.where(s>1,18*np.ceil(s/4),0)+4+10
    return c('lut')-c('lut_pe')+pe*c('rows')*c('cols')
def d(i):
    r=A[i]; return f"{DF[int(r[0])]}{int(r[2])}x{int(r[3])}l{int(r[4])}{'crs' if r[5] else 'c'} {MU[int(r[1])]} {'2x4b' if r[6] else '8b'} s{int(r[7])} w{int(r[8])} {DR[int(r[9])]} cyc {int(r[16])} E {r[17]/1e6:.2f}M LUT {lutp[i]:.0f} FF {ffp[i]:.0f} BR {brp[i]:.0f} DSP {dsp[i]:.0f}"
def best(mask,key=None):
    k=np.where(mask)[0]
    if not len(k): return None
    key=c('cycles') if key is None else key
    return k[np.lexsort((fp[k],key[k]))[0]]
