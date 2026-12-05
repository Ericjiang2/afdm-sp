# d2b: are the pilot-initialised and truth-initialised EM end points of d2 two different stationary points?
# Compares the penalised marginal log-likelihood (QPSK symbols marginalised exactly, Gaussian prior on basis coefficients).
import sys,time
sys.argv=['x','100','4','4','1','2212041','/tmp/x.json']
import importlib.util, numpy as np
from scipy.special import logsumexp
spec=importlib.util.spec_from_file_location('d2','d2_li_jcd.py'); d2=importlib.util.module_from_spec(spec); spec.loader.exec_module(d2)
SNR=-1.0; s2=10**(-SNR/10); NT,NR,I=d2.NT,d2.NR,d2.NS*d2.K
def setup(fi):
    rng=np.random.default_rng([d2.SEED,fi]); H=d2.chan(rng)
    c=rng.integers(0,256,I); b=d2.bits[c][d2.DATA]; x=d2.XC[:,c].T.copy()
    xp=np.zeros((I,NT),complex); Mp=np.zeros((I,NT,NT),complex)
    for i in d2.PIDX:
        l=d2.PILf[i]; x[i]=0; x[i,l]=1; xp[i,l]=1; Mp[i,l,l]=1
    w=(rng.standard_normal((NR,I))+1j*rng.standard_normal((NR,I)))/np.sqrt(2)
    y=np.einsum('rli,il->ri',H,x)+np.sqrt(s2)*w
    return H,x,xp,Mp,y,b
def ll(Hh,y,xp):
    Yh=np.einsum('rli,lc->irc',Hh[:,:,d2.DATA],d2.XC); d=(np.abs(y[:,d2.DATA].T[:,:,None]-Yh)**2).sum(1)/s2
    a=logsumexp(-d,axis=1).sum()
    e=y[:,d2.PIDX]-np.einsum('rli,il->ri',Hh[:,:,d2.PIDX],xp[d2.PIDX]); a-= (np.abs(e)**2).sum()/s2
    cc=np.einsum('id,rli->rld',d2.U.conj(),Hh); a-=(np.abs(cc)**2/d2.LAM).sum()
    return a
def em(Hh,var,y,xp,Mp,b,n):
    for it in range(n):
        xb,M,g=d2.estep(y,Hh,var,s2,b); xa=xp.copy(); Ma=Mp.copy(); xa[d2.DATA]=xb; Ma[d2.DATA]=M
        Hh,var=d2.mstep(y,xa,Ma,s2)
    _,_,g=d2.estep(y,Hh,var,s2,b); return Hh,var,g
nm=lambda Hh,H: 10*np.log10(np.mean(np.abs(Hh-H)**2))
for fi in (0,2):
    H,x,xp,Mp,y,b=setup(fi); zv=np.zeros((I,NT))
    Hp,vp=d2.mstep(y,xp,Mp,s2)
    for n in (40,60):
        Hp,vp,g=em(Hp,vp,y,xp,Mp,b,n if n==40 else 60); print(fi,'pilot-init EM after',40 if n==40 else 100,'it: gmi %.4f nmse %.2f LL %.1f'%(g,nm(Hp,H),ll(Hp,y,xp)),flush=True)
    Hg,vg,g=em(H,zv,y,xp,Mp,b,15); print(fi,'truth-init EM 15 it: gmi %.4f nmse %.2f LL %.1f'%(g,nm(Hg,H),ll(Hg,y,xp)))
    print(fi,'truth: LL %.1f'%ll(H,y,xp), ' dist between the two end points (dB rel. channel power): %.2f'%nm(Hp,Hg))
    Hm,vm,g=em(0.5*(Hp+Hg),0.5*(vp+vg),y,xp,Mp,b,30); print(fi,'EM 30 it from the midpoint: gmi %.4f nmse %.2f LL %.1f'%(g,nm(Hm,H),ll(Hm,y,xp)),flush=True)
