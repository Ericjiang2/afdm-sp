# Draft probe d2 (round 22, runner f): pilot-starved 4x4 MIMO-OFDM joint channel estimation and detection.
# Setting follows Li et al., IEEE TCOM 2025 (arXiv:2504.14463) Sec. V-E: 4x4, K=128, 15 kHz, 3.5 GHz, TDL-C 200 ns,
# QPSK, P pilot subcarriers per Tx antenna in Np of 14 symbols, exponential spatial correlation rho.
# The decoder is NOT simulated: a frame counts as decodable when the bit-wise GMI of the detector output is >= THR
# (rate 1/2 plus a margin). Arms: G genie channel; P pilot-only LMMSE (true second-order statistics);
# EMk uncoded EM after k iterations from the pilot-only start (exact 256-point posteriors per RE);
# EG the same EM started at the true channel (local-optimum check); A all data symbols known.
# usage: d2_li_jcd.py <v_kmh> <P> <Np> <frames> <seed> <out.json> [stagger]
import sys, json, time, numpy as np
from scipy.special import j0, logsumexp
from multiprocessing import Pool
v=float(sys.argv[1]); P=int(sys.argv[2]); Np=int(sys.argv[3]); NF=int(sys.argv[4]); SEED=int(sys.argv[5]); OUT=sys.argv[6]
STAG=len(sys.argv)>7 and sys.argv[7]=='stagger'
NT=NR=4; K=128; NS=14; DF=15e3; FC=3.5e9; TS=(1+9/128)/DF; RHO=0.5; DS=200e-9
DFB=9; DTB=4; THR=0.54; NIT=10
SNRS=[-4,-3,-2,-1,0,1,2]
TD=np.array([0,0.2099,0.2219,0.2329,0.2176,0.6366,0.6448,0.6560,0.6584,0.7935,0.8213,0.9336,1.2285,1.3083,2.1704,2.7105,4.2589,4.6003,5.4902,5.6077,6.3065,6.6374,7.0427,8.6523])*DS
TP=10**(np.array([-4.4,-1.2,-3.5,-5.2,-2.5,0,-2.2,-3.9,-7.4,-7.1,-10.7,-11.1,-5.1,-6.8,-8.7,-13.2,-13.9,-13.9,-15.8,-17.1,-16,-15.7,-21.6,-22.8])/10); TP/=TP.sum()
FD=v/3.6*FC/3e8
fk=(np.arange(K)-K//2)*DF; tn=np.arange(NS)*TS
Rf=(TP[None,None,:]*np.exp(-2j*np.pi*(fk[:,None,None]-fk[None,:,None])*TD[None,None,:])).sum(-1)
Rt=j0(2*np.pi*FD*(tn[:,None]-tn[None,:]))
ef,Uf=np.linalg.eigh(Rf); ef=ef[::-1][:DFB]; Uf=Uf[:,::-1][:,:DFB]
et,Ut=np.linalg.eigh(Rt); et=et[::-1][:DTB]; Ut=Ut[:,::-1][:,:DTB]
U=np.kron(Ut,Uf)                      # (NS*K, D), index i = n*K + k
LAM=np.kron(et,ef).real; D=U.shape[1]
Rs=RHO**np.abs(np.arange(4)[:,None]-np.arange(4)[None,:]); Rsh=np.linalg.cholesky(Rs)
# pilot layout
psym=np.round(np.linspace(1,NS-1,Np)).astype(int) if Np<NS else np.arange(NS)
PIL=np.zeros((NS,K),int)-1            # -1 data, l = pilot of antenna l (others silent)
for a,n in enumerate(psym):
    off=(a*(K//P)//max(Np,1)) if STAG else 0
    for l in range(NT):
        PIL[n,(off+l+np.arange(P)*(K//P))%K]=l
PILf=PIL.reshape(-1); DATA=np.where(PILf<0)[0]; PIDX=np.where(PILf>=0)[0]
bits=np.array([[(c>>m)&1 for m in range(8)] for c in range(256)])        # (256,8)
XC=((1-2*bits[:,0::2])+1j*(1-2*bits[:,1::2])).T/np.sqrt(2)               # (4,256)
def chan(rng):
    NSIN=24
    H=np.zeros((NR,NT,NS,K),complex)
    for p in range(len(TD)):
        th=rng.uniform(0,2*np.pi,(NR,NT,NSIN)); ph=rng.uniform(0,2*np.pi,(NR,NT,NSIN))
        g=np.exp(1j*(2*np.pi*FD*np.cos(th)[...,None]*tn+ph[...,None])).sum(2)/np.sqrt(NSIN)   # (NR,NT,NS)
        g=np.einsum('ab,bcn,dc->adn',Rsh,g,Rsh)
        H+=np.sqrt(TP[p])*g[...,None]*np.exp(-2j*np.pi*fk*TD[p])
    return H.reshape(NR,NT,NS*K)
def mstep(y,xb,M,s2):
    # y (NR,I); xb (I,NT) posterior means; M (I,NT,NT)=E[conj(x) x^T]; returns Hhat (NR,NT,I), var (I,NT)
    A=np.zeros((NT*D,NT*D),complex)
    for l in range(NT):
        for m in range(NT):
            A[l*D:(l+1)*D,m*D:(m+1)*D]=(U.conj()*M[:,l,m][:,None]).T@U
    A=A/s2+np.diag(np.tile(1/LAM,NT))
    Ai=np.linalg.inv(A)
    rhs=np.stack([np.concatenate([(U.conj()*(xb[:,l].conj()*y[r])[:,None]).sum(0) for l in range(NT)]) for r in range(NR)],1)/s2
    c=Ai@rhs                                                    # (NT*D, NR)
    Hh=np.stack([np.stack([U@c[l*D:(l+1)*D,r] for l in range(NT)]) for r in range(NR)])
    var=np.stack([np.einsum('id,de,ie->i',U,Ai[l*D:(l+1)*D,l*D:(l+1)*D],U.conj()).real for l in range(NT)],1)
    return Hh,var
def estep(y,Hh,var,s2,b):
    # data REs only; returns xb, M on all REs (pilots filled by caller), gmi
    n0=s2+var[DATA].sum(1)
    Yh=np.einsum('rli,lc->irc',Hh[:,:,DATA],XC)
    d=(np.abs(y[:,DATA].T[:,:,None]-Yh)**2).sum(1)/n0[:,None]
    lp=-d; lp-=logsumexp(lp,axis=1,keepdims=True); p=np.exp(lp)
    xb=p@XC.T; M=np.einsum('ic,lc,mc->ilm',p,XC.conj(),XC)
    L=np.stack([logsumexp(lp[:,bits[:,m]==0],axis=1)-logsumexp(lp[:,bits[:,m]==1],axis=1) for m in range(8)],1)
    gmi=1-np.mean(np.log2(1+np.exp(-np.clip((1-2*b)*L,-40,40))))
    return xb,M,gmi
def frame(fi):
    rng=np.random.default_rng([SEED,fi]); H=chan(rng); I=NS*K
    c=rng.integers(0,256,I); b=bits[c][DATA]; x=XC[:,c].T.copy()                   # (I,NT)
    xp=np.zeros((I,NT),complex); Mp=np.zeros((I,NT,NT),complex)
    for i in PIDX:
        l=PILf[i]; x[i]=0; x[i,l]=1; xp[i,l]=1; Mp[i,l,l]=1
    w=(rng.standard_normal((NR,I))+1j*rng.standard_normal((NR,I)))/np.sqrt(2)
    ys=np.einsum('rli,il->ri',H,x); res=[]
    for snr in SNRS:
        s2=10**(-snr/10); y=ys+np.sqrt(s2)*w; o={'snr':snr}
        zv=np.zeros((I,NT))
        def run(Hh,var):
            return estep(y,Hh,var,s2,b)
        nm=lambda Hh: float(10*np.log10(np.mean(np.abs(Hh-H)**2)))
        _,_,o['G']=run(H,zv)
        Mx=np.einsum('il,im->ilm',x.conj(),x); Ha,va=mstep(y,x,Mx,s2); _,_,o['A']=run(Ha,va); o['nmseA']=nm(Ha)
        Hh,var=mstep(y,xp,Mp,s2); o['nmseP']=nm(Hh); em=[]; xb,M,g=run(Hh,var); em.append(g)
        for it in range(NIT):
            xa=xp.copy(); Ma=Mp.copy(); xa[DATA]=xb; Ma[DATA]=M
            Hh,var=mstep(y,xa,Ma,s2); xb,M,g=run(Hh,var); em.append(g)
        o['EM']=em; o['nmseEM']=nm(Hh)
        Hh,var=H,zv; xb,M,g=run(Hh,var)
        for it in range(3):
            xa=xp.copy(); Ma=Mp.copy(); xa[DATA]=xb; Ma[DATA]=M
            Hh,var=mstep(y,xa,Ma,s2); xb,M,g=run(Hh,var)
        o['EG']=g; o['nmseEG']=nm(Hh)
        res.append(o)
    return res
if __name__=='__main__':
    t0=time.time(); NPROC=int(__import__('os').environ.get('NPROC','16'))
    with Pool(NPROC) as pool: R=pool.map(frame,range(NF))
    out={'argv':sys.argv,'cfg':dict(v=v,P=P,Np=Np,NF=NF,seed=SEED,stagger=STAG,DFB=DFB,DTB=DTB,THR=THR,NIT=NIT,FD=FD,psym=psym.tolist()),'rows':[]}
    for si,snr in enumerate(SNRS):
        fr=[r[si] for r in R]; g=lambda k: np.array([f[k] for f in fr])
        EM=np.array([f['EM'] for f in fr])
        row=dict(snr=snr,gmiG=g('G').mean(),gmiA=g('A').mean(),gmiP=EM[:,0].mean(),gmiEM=EM[:,-1].mean(),gmiEG=g('EG').mean(),
                 failG=(g('G')<THR).mean(),failA=(g('A')<THR).mean(),failP=(EM[:,0]<THR).mean(),
                 failEM1=(EM[:,:2].max(1)<THR).mean(),failEM=(EM.max(1)<THR).mean(),failEG=(g('EG')<THR).mean(),
                 nmseA=g('nmseA').mean(),nmseP=g('nmseP').mean(),nmseEM=g('nmseEM').mean(),nmseEG=g('nmseEG').mean())
        out['rows'].append({k:float(x) for k,x in row.items()})
        print(' '.join(f'{k}={x:.3f}' for k,x in row.items()),flush=True)
    out['wall_s']=time.time()-t0; json.dump(out,open(OUT,'w'),indent=1); print('wall',out['wall_s'])
