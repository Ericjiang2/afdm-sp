# D6 toy (local): high-order QAM at high speed, DMRS-only Wiener estimate, then ONE pass of soft decision feedback from
# the demapper only (no decoder help). Does the first-pass gap close?  Single antenna, 14 x 48 REs, 3.5 GHz, 30 kHz.
import numpy as np, sys, time
C0=299792458.0; FC=3.5e9; T_SYM=1/30e3+2.34e-6; DF=30e3; N,K=14,48
_OFF=np.array([0.0447,0.1413,0.2492,0.3715,0.5129,0.6797,0.8844,1.1481,1.5195,2.1551]); RAY=np.concatenate([_OFF,-_OFF])
def chan(rng,fd,ds):
    ncl=20; tau=-2.3*ds*np.log(rng.uniform(size=ncl)); tau=np.sort(tau)-tau.min()
    p=np.exp(-tau*(2.3-1)/(2.3*ds))*10**(-rng.normal(0,3,ncl)/10); p/=p.sum()
    amp=np.sqrt(np.repeat(p,20)/20)*np.exp(2j*np.pi*rng.uniform(size=400))
    ang=np.repeat(rng.uniform(0,2*np.pi,ncl),20)+np.tile(np.deg2rad(15*RAY),ncl)
    E=np.exp(2j*np.pi*fd*np.outer(np.cos(ang),np.arange(N)*T_SYM)); F=np.exp(-2j*np.pi*np.outer(np.repeat(tau,20),np.arange(K)*DF))
    return np.einsum('r,rn,rk->nk',amp,E,F)
def prior(fd,ds):                                   # flat Doppler spectrum on [-fd,fd], exponential delay profile with rms ds (known scalars only)
    t=np.arange(N)*T_SYM; f=np.arange(K)*DF
    Rt=np.sinc(2*fd*(t[:,None]-t[None,:])); Rf=1/(1+2j*np.pi*ds*(f[:,None]-f[None,:]))
    return np.kron(Rt,Rf)                           # index p = n*K + k
def run(mod,snr_db,kmh,ds,nch,seed):
    rng=np.random.default_rng(seed); fd=kmh/3.6*FC/C0; s2=10**(-snr_db/10); L=int(np.sqrt(mod))
    lev=(2*np.arange(L)-L+1).astype(float); lev/=np.sqrt(2*np.mean(lev**2))                    # PAM levels, unit-energy QAM
    pil=np.zeros((N,K),bool); pil[np.ix_([2,5,8,11],np.arange(0,K,2))]=True; pidx=np.where(pil.ravel())[0]; R=prior(fd,ds)
    out=[]
    for c in range(nch):
        h=chan(rng,fd,ds).ravel(); P=N*K
        s=(lev[rng.integers(0,L,P)]+1j*lev[rng.integers(0,L,P)]); s[pidx]=1.0
        y=h*s+np.sqrt(s2/2)*(rng.normal(size=P)+1j*rng.normal(size=P))
        h1=R[:,pidx]@np.linalg.solve(R[np.ix_(pidx,pidx)]+s2*np.eye(len(pidx)),y[pidx])       # pass 1: pilots only
        z=y/h1; nv=s2/np.abs(h1)**2                                                              # equalised symbol, noise variance (estimation error ignored, as a receiver would)
        def pam(x,nv):
            w=np.exp(-(x[:,None]-lev[None,:])**2/nv[:,None]); w/=w.sum(1,keepdims=True); m=w@lev; return m,w@lev**2-m**2
        mr,vr=pam(z.real,nv); mi,vi=pam(z.imag,nv); sh=mr+1j*mi; v=vr+vi; sh[pidx]=1.0; v[pidx]=0.0
        D=s2+np.abs(h1)**2*v                                                                     # pass 2: all REs, soft symbols as regressors
        A=(sh[:,None]*R)*sh.conj()[None,:]+np.diag(D); h2=R@(sh.conj()*np.linalg.solve(A,y))
        A=(s[:,None]*R)*s.conj()[None,:]+s2*np.eye(P); h3=R@(s.conj()*np.linalg.solve(A,y))      # all symbols known (bound for this prior)
        dat=~pil.ravel(); loss=lambda hh: float(np.mean(10*np.log10((np.abs(h[dat])**2/s2)/(np.abs(hh[dat])**2/(np.abs(h[dat]-hh[dat])**2+s2)))))
        nm=lambda hh: 10*np.log10(np.mean(np.abs(h-hh)**2)/np.mean(np.abs(h)**2))
        ser=np.mean((np.abs(z.real[dat,None]-lev).argmin(1)!=np.abs(s.real[dat,None]-lev).argmin(1))|(np.abs(z.imag[dat,None]-lev).argmin(1)!=np.abs(s.imag[dat,None]-lev).argmin(1)))
        out.append((loss(h1),loss(h2),loss(h3),nm(h1),nm(h2),nm(h3),ser))
    return np.mean(out,0)
if __name__=='__main__':
    t0=time.time()
    for mod,snr in ((256,30),(1024,34),(1024,30)):
        for kmh,ds in ((120,300e-9),(350,300e-9),(350,1000e-9)):
            o=run(mod,snr,kmh,ds,12,2112050)
            print(f"{mod}-QAM {snr} dB, {kmh} km/h {ds*1e9:.0f} ns: SINR loss dB  pilots-only {o[0]:.2f} | +1 soft pass {o[1]:.2f} | all known {o[2]:.2f}   NMSE dB {o[3]:.1f} / {o[4]:.1f} / {o[5]:.1f}   raw SER pass1 {o[6]:.2f}  [{time.time()-t0:.0f}s]",flush=True)
