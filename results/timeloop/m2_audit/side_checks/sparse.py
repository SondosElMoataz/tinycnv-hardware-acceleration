import numpy as np, glob
D=str(__import__('pathlib').Path(__file__).resolve().parents[4])+'/artifacts/seed42-v1/hw/'
rd=lambda f,sgn=False:np.array([int(x,16) for x in open(f).read().split()])
W={}
for n,s in dict(conv1=(16,3,3,3),conv2=(32,16,3,3),conv3=(64,32,3,3),fc1=(64,1024),fc2=(10,64)).items():
    w=rd(D+n+'_weights.mem'); w=np.where(w>7,w-16,w); W[n]=w.reshape(s); print(n,'weight zeros %.3f'%(w==0).mean(),'weights in {0,±1,±2,±4}: %.2f'%np.isin(np.abs(w),[0,1,2,4]).mean())
acc={k:[] for k in('conv1','conv2','conv3','fc1','fc2')}
for i in range(16):
    px=rd(D+f'{i}_pixels.hex').reshape(3,32,32); o=rd(D+f'{i}_outputs.hex')
    acc['conv1'].append(px); acc['conv2'].append(o[:4096].reshape(16,16,16)); acc['conv3'].append(o[4096:6144].reshape(32,8,8)); acc['fc1'].append(o[6144:7168]); acc['fc2'].append(o[7168:])
for k,v in acc.items(): print(k,'input zeros %.3f'%np.mean([ (x==0).mean() for x in v]), 'mean code %.2f'%np.mean(v))
# lockstep skip: a cycle is skippable only when every input read in it is zero
def lock(xs,ph,pw):
    sk=[];
    for x in xs:
        C,H,Wd=x.shape; p=np.pad(x,((0,0),(1,1),(1,1)))
        for c in range(C):
            for a in range(0,H,ph):
                for b in range(0,Wd,pw): sk.append((p[c,a:a+ph+2,b:b+pw+2]==0).all())
    return np.mean(sk)
for n in('conv2','conv3'):
    print(n,{f'{a}x{b}':round(float(lock(acc[n],a,b)),3) for a,b in [(1,1),(1,4),(1,8),(2,8),(4,8)]})
# PE-level (independent queues, ideal): MACs with nonzero input and weight
for n in('conv2','conv3'):
    z=np.mean([(x==0).mean() for x in acc[n]]); print(n,'ideal skip speedup: act %.2f, act+weight %.2f'%(1/(1-z),1/((1-z)*(1-(W[n]==0).mean()))))
z=np.mean([(x==0).mean() for x in acc['fc1']]); print('fc1 act skip ideal %.2f'%(1/(1-z)))
# fc1 lanes 9 lockstep
