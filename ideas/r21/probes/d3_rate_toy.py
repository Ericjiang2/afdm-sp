# D3 toy (local, <=30 s): rate selection for downlink multi-user precoding from aged sounding.
# How much goodput does a transmitter gain from the true conditional error covariance (per-ray Doppler statistics)
# over (a) a tuned per-user per-age margin on the naive SINR and (b) the Jakes-form model with a tuned margin?
import numpy as np, sys, time
C0=299792458.0; FC=3.5e9
_OFF=np.array([0.0447,0.1413,0.2492,0.3715,0.5129,0.6797,0.8844,1.1481,1.5195,2.1551]); RAY=np.concatenate([_OFF,-_OFF])
def drop(rng,M,fd):
    ncl=8; p=rng.exponential(size=ncl)*10**(-rng.normal(0,3,ncl)/10); p/=p.sum(); pr=np.repeat(p,20)/20
    th=rng.uniform(-np.pi/3,np.pi/3)+rng.normal(0,np.deg2rad(15),ncl); ang=np.repeat(th,20)+np.tile(np.deg2rad(2*RAY),ncl)
    psi=np.repeat(rng.uniform(0,2*np.pi,ncl),20)+np.concatenate([np.deg2rad(15*RAY)[rng.permutation(20)] for _ in range(ncl)])
    A=np.exp(1j*np.pi*np.outer(np.sin(ang),np.arange(M))); return pr,A,fd*np.cos(psi)
def run(M,K,kmh,snr_db,ages_ms,ndrop,nt,seed):
    rng=np.random.default_rng(seed); fd=kmh/3.6*FC/C0; s2=10**(-snr_db/10); se2=10**(-20/10); na=len(ages_ms)
    acc={k:[] for k in ('GENIE','NAIVE','JAKES','TRUE','TRUE0')}
    betas=10**(np.arange(0,16.1,0.5)/10)
    for d in range(ndrop):
        U=[drop(rng,M,fd) for _ in range(K)]
        R0=[(A.T*pr)@A.conj() for pr,A,nu in U]                                   # E[h h^H], h = sum_r c_r a_r
        g=np.zeros((5,K,na,nt)); gt=np.zeros((K,na,nt))                          # predicted SINRs per arm, true SINR
        for ia,a in enumerate(ages_ms):
            Ra=[(A.T*(pr*np.exp(2j*np.pi*nu*a*1e-3)))@A.conj() for pr,A,nu in U]  # E[h(t+a) h(t)^H]
            Wm=[Ra[k]@np.linalg.inv(R0[k]+se2*np.eye(M)) for k in range(K)]       # conditional-mean operator
            Ck=[R0[k]-Wm[k]@Ra[k].conj().T for k in range(K)]                     # conditional error covariance (true statistics)
            rho=np.i0(0)*0+np.real(np.mean([np.trace(Ra[k])/np.trace(R0[k]) for k in range(K)]))  # placeholder, replaced below
            from scipy.special import j0; rho=float(j0(2*np.pi*fd*a*1e-3)); Cj=[(1-rho**2)*R0[k] for k in range(K)]
            for t in range(nt):
                H0=np.empty((K,M),complex); H1=np.empty((K,M),complex)
                for k,(pr,A,nu) in enumerate(U):
                    c=np.sqrt(pr/2)*(rng.normal(size=pr.size)+1j*rng.normal(size=pr.size))
                    H0[k]=c@A; H1[k]=(c*np.exp(2j*np.pi*nu*a*1e-3))@A
                Hs=H0+np.sqrt(se2/2)*(rng.normal(size=(K,M))+1j*rng.normal(size=(K,M)))
                Hp=np.stack([Wm[k]@Hs[k] for k in range(K)])                       # prediction used by every arm's precoder
                W=Hp.conj().T@np.linalg.inv(Hp@Hp.conj().T+K*s2*np.eye(K)); W/=np.linalg.norm(W)   # RZF, unit total power
                G=np.abs(H1@W)**2; Gp=np.abs(Hp@W)**2
                for k in range(K):
                    gt[k,ia,t]=G[k,k]/(G[k].sum()-G[k,k]+s2)
                    g[0,k,ia,t]=Gp[k,k]/(Gp[k].sum()-Gp[k,k]+s2)                                   # naive: prediction taken as perfect
                    q=np.real(np.einsum('mj,mn,nj->j',W.conj(),Cj[k],W)); gj=rho**2*np.abs(Hs[k]@W)**2
                    g[1,k,ia,t]=(gj[k]+q[k])/(gj.sum()-gj[k]+q.sum()-q[k]+s2)                      # Jakes-form model (published form)
                    q=np.real(np.einsum('mj,mn,nj->j',W.conj(),Ck[k],W))
                    g[2,k,ia,t]=(Gp[k,k]+q[k])/(Gp[k].sum()-Gp[k,k]+q.sum()-q[k]+s2)               # true conditional covariance
        tr=np.arange(nt)<nt//2; te=~tr
        good=lambda gh,b,m: np.where(np.log2(1+gh[...,m]/b)<=np.log2(1+gt[...,m]),np.log2(1+gh[...,m]/b),0.0)
        acc['GENIE'].append(np.log2(1+gt[...,te]).mean())
        for name,i,per in (('NAIVE',0,True),('JAKES',1,True),('TRUE',2,True),('TRUE0',2,False)):
            if per:                                                                # margin tuned per user and per age (what OLLA converges to)
                tot=0.0
                for k in range(K):
                    for ia in range(na):
                        sc=[good(g[i,k,ia],b,tr).mean() for b in betas]; tot+=good(g[i,k,ia],betas[int(np.argmax(sc))],te).mean()
                acc[name].append(tot/(K*na))
            else:                                                                  # one margin for the whole drop
                sc=[good(g[i],b,tr).mean() for b in betas]; acc[name].append(good(g[i],betas[int(np.argmax(sc))],te).mean())
    return {k:float(np.mean(v)) for k,v in acc.items()}
if __name__=='__main__':
    t0=time.time()
    for kmh in (30,60,120):
        o=run(16,4,kmh,20,[0.5,1.0,1.5,2.0,2.5],6,240,2112033)
        print(f"{kmh:3d} km/h  goodput b/s/Hz per user: "+"  ".join(f"{k} {v:.3f}" for k,v in o.items())+f"   TRUE-best(NAIVE,JAKES) = {3.01*(o['TRUE']-max(o['NAIVE'],o['JAKES'])):+.2f} dB-equiv  [{time.time()-t0:.0f}s]",flush=True)
