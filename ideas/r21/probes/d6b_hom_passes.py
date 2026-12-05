# D6b toy (local): D6 with up to 3 demapper-only soft passes, and two priors: flat (known max Doppler and rms delay only)
# versus the true scattering function of that channel (what a receiver could learn from past decoded slots, at best).
import numpy as np, sys, time
import d6_hom_toy as T
N,K=T.N,T.K
def chan_stat(rng,fd,ds):
    ncl=20; tau=-2.3*ds*np.log(rng.uniform(size=ncl)); tau=np.sort(tau)-tau.min()
    p=np.exp(-tau*(2.3-1)/(2.3*ds))*10**(-rng.normal(0,3,ncl)/10); p/=p.sum(); pr=np.repeat(p,20)/20
    ang=np.repeat(rng.uniform(0,2*np.pi,ncl),20)+np.tile(np.deg2rad(15*T.RAY),ncl)
    E=np.exp(2j*np.pi*fd*np.outer(np.cos(ang),np.arange(N)*T.T_SYM)); F=np.exp(-2j*np.pi*np.outer(np.repeat(tau,20),np.arange(K)*T.DF))
    V=(E[:,:,None]*F[:,None,:]).reshape(400,N*K)                       # ray steering vectors over the slot
    return pr,V
def run(mod,snr_db,kmh,ds,nch,seed,npass=3):
    rng=np.random.default_rng(seed); fd=kmh/3.6*T.FC/T.C0; s2=10**(-snr_db/10); L=int(np.sqrt(mod))
    lev=(2*np.arange(L)-L+1).astype(float); lev/=np.sqrt(2*np.mean(lev**2))
    pil=np.zeros((N,K),bool); pil[np.ix_([2,5,8,11],np.arange(0,K,2))]=True; pidx=np.where(pil.ravel())[0]; dat=~pil.ravel(); Rflat=T.prior(fd,ds); P=N*K
    def pam(x,nv):
        w=np.exp(-(x[:,None]-lev[None,:])**2/nv[:,None]); w/=w.sum(1,keepdims=True); m=w@lev; return m,w@lev**2-m**2
    res=[]
    for c in range(nch):
        pr,V=chan_stat(rng,fd,ds); h=(np.sqrt(pr)*np.exp(2j*np.pi*rng.uniform(size=400)))@V; Rtrue=(V.T*pr)@V.conj()
        s=(lev[rng.integers(0,L,P)]+1j*lev[rng.integers(0,L,P)]); s[pidx]=1.0
        y=h*s+np.sqrt(s2/2)*(rng.normal(size=P)+1j*rng.normal(size=P)); row=[]
        loss=lambda hh: float(np.mean(10*np.log10((np.abs(h[dat])**2/s2)/(np.abs(hh[dat])**2/(np.abs(h[dat]-hh[dat])**2+s2)))))
        for R in (Rflat,Rtrue):
            hh=R[:,pidx]@np.linalg.solve(R[np.ix_(pidx,pidx)]+s2*np.eye(len(pidx)),y[pidx]); row.append(loss(hh))
            for it in range(npass):
                z=y/hh; nv=s2/np.abs(hh)**2; mr,vr=pam(z.real,nv); mi,vi=pam(z.imag,nv); sh=mr+1j*mi; v=vr+vi; sh[pidx]=1.0; v[pidx]=0.0
                A=(sh[:,None]*R)*sh.conj()[None,:]+np.diag(s2+np.abs(hh)**2*v); hh=R@(sh.conj()*np.linalg.solve(A,y)); row.append(loss(hh))
            A=(s[:,None]*R)*s.conj()[None,:]+s2*np.eye(P); row.append(loss(R@(s.conj()*np.linalg.solve(A,y))))
        res.append(row)
    return np.mean(res,0)
if __name__=='__main__':
    t0=time.time()
    for mod,snr in ((256,30),(1024,34)):
        for kmh,ds in ((120,300e-9),(350,300e-9),(350,1000e-9)):
            o=run(mod,snr,kmh,ds,10,2112051)
            print(f"{mod}-QAM {snr} dB {kmh} km/h {ds*1e9:.0f} ns | flat prior: pilots {o[0]:.2f}, soft passes {o[1]:.2f} {o[2]:.2f} {o[3]:.2f}, all known {o[4]:.2f} | true statistics: pilots {o[5]:.2f}, soft passes {o[6]:.2f} {o[7]:.2f} {o[8]:.2f}, all known {o[9]:.2f}  [{time.time()-t0:.0f}s]",flush=True)
