# d4: copied from d2_li_jcd.py; changes: NR-like grid (14 x 48 REs, 30 kHz), 2 layers, 16-QAM or 64-QAM, DMRS symbols with orthogonal combs and
# no data on DMRS symbols, TDL-C 300 ns, 4 Rx antennas. Not callable from d2 because the constellation, grid and pilot layout are module constants there.
# usage: d4_hom_mimo.py <v_kmh> <qam_bits_per_symbol 4|6> <dmrs: 13 = symbols 2,5,8,11 ; 11 = symbols 2,11> <frames> <seed> <out.json>
import sys, json, time, numpy as np
from scipy.special import j0, logsumexp
from multiprocessing import Pool
v=float(sys.argv[1]); QB=int(sys.argv[2]); DM=int(sys.argv[3]); NF=int(sys.argv[4]); SEED=int(sys.argv[5]); OUT=sys.argv[6]; P=Np=0; STAG=False
import os
NT=2; NR=int(os.environ.get('NRX','4')); K=48; NS=14; DF=30e3; FC=3.5e9; TS=(1+9/128)/DF; RHO=0.0; DS=300e-9
DFB=7; DTB=4; THR={4:0.79,6:0.88}[QB]; NIT=10
SNRS=[x+float(os.environ.get('SNROFF','0')) for x in {4:[-2,0,2,4,6,8,10],6:[6,9,12,15,18]}[QB]]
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
RshR=np.eye(NR); RshT=np.eye(NT)
# pilot layout
psym=np.array([2,5,8,11] if DM==13 else [2,11])
PIL=np.zeros((NS,K),int)-1
for n in psym:
    PIL[n,0::2]=0; PIL[n,1::2]=1
PILf=PIL.reshape(-1); DATA=np.where(PILf<0)[0]; PIDX=np.where(PILf>=0)[0]
NB=QB*NT; NC=2**NB
bits=np.array([[(c>>m)&1 for m in range(NB)] for c in range(NC)])
def pam(b):   # Gray-mapped PAM from QB/2 bits (columns), unit average power after scaling
    h=QB//2; lv=np.zeros(len(b))
    g=b[:,0].copy(); val=g.copy()
    for k in range(1,h): g=g^b[:,k]; val=val*2+g
    return 2*val-(2**h-1)
sc=np.sqrt(2*(2**QB-1)/3)
XC=np.stack([(pam(bits[:,l*QB:l*QB+QB//2])+1j*pam(bits[:,l*QB+QB//2:(l+1)*QB]))/sc for l in range(NT)])
def chan(rng):
    NSIN=24
    H=np.zeros((NR,NT,NS,K),complex)
    for p in range(len(TD)):
        th=rng.uniform(0,2*np.pi,(NR,NT,NSIN)); ph=rng.uniform(0,2*np.pi,(NR,NT,NSIN))
        g=np.exp(1j*(2*np.pi*FD*np.cos(th)[...,None]*tn+ph[...,None])).sum(2)/np.sqrt(NSIN)   # (NR,NT,NS)
        g=np.einsum('ab,bcn,dc->adn',RshR,g,RshT)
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
    L=np.stack([logsumexp(lp[:,bits[:,m]==0],axis=1)-logsumexp(lp[:,bits[:,m]==1],axis=1) for m in range(NB)],1)
    gmi=1-np.mean(np.log2(1+np.exp(-np.clip((1-2*b)*L,-40,40))))
    return xb,M,gmi
def frame(fi):
    rng=np.random.default_rng([SEED,fi]); H=chan(rng); I=NS*K
    c=rng.integers(0,NC,I); b=bits[c][DATA]; x=XC[:,c].T.copy()                   # (I,NT)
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
