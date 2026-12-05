# D3b toy (local): same setting as d3_rate_toy.py but with a reliability target (outage eps).
# STATIC: margin on the naive SINR, calibrated per user and per age to hit eps.
# COND:   per-slot conditional eps-quantile of the SINR from the true error covariance, one calibration scalar per drop.
import numpy as np, sys, time
from d3_rate_toy import drop, FC, C0
def run(M,K,kmh,snr_db,ages_ms,ndrop,nt,eps,seed,ns=300):
    rng=np.random.default_rng(seed); fd=kmh/3.6*FC/C0; s2=10**(-snr_db/10); se2=10**(-20/10); na=len(ages_ms); out=[]
    for d in range(ndrop):
        U=[drop(rng,M,fd) for _ in range(K)]; R0=[(A.T*pr)@A.conj() for pr,A,nu in U]
        gn=np.zeros((K,na,nt)); gt=np.zeros((K,na,nt)); gq=np.zeros((K,na,nt))
        for ia,a in enumerate(ages_ms):
            Ra=[(A.T*(pr*np.exp(2j*np.pi*nu*a*1e-3)))@A.conj() for pr,A,nu in U]
            Wm=[Ra[k]@np.linalg.inv(R0[k]+se2*np.eye(M)) for k in range(K)]; Ck=[R0[k]-Wm[k]@Ra[k].conj().T for k in range(K)]
            for t in range(nt):
                H0=np.empty((K,M),complex); H1=np.empty((K,M),complex)
                for k,(pr,A,nu) in enumerate(U):
                    c=np.sqrt(pr/2)*(rng.normal(size=pr.size)+1j*rng.normal(size=pr.size)); H0[k]=c@A; H1[k]=(c*np.exp(2j*np.pi*nu*a*1e-3))@A
                Hs=H0+np.sqrt(se2/2)*(rng.normal(size=(K,M))+1j*rng.normal(size=(K,M)))
                Hp=np.stack([Wm[k]@Hs[k] for k in range(K)])
                W=Hp.conj().T@np.linalg.inv(Hp@Hp.conj().T+K*s2*np.eye(K)); W/=np.linalg.norm(W)
                G=np.abs(H1@W)**2; Gp=np.abs(Hp@W)**2
                for k in range(K):
                    gt[k,ia,t]=G[k,k]/(G[k].sum()-G[k,k]+s2); gn[k,ia,t]=Gp[k,k]/(Gp[k].sum()-Gp[k,k]+s2)
                    S=W.T@Ck[k]@W.conj(); S=(S+S.conj().T)/2; lam,Q=np.linalg.eigh(S); L=Q*np.sqrt(np.maximum(lam,0))   # cov of (h^T W) error, KxK
                    z=(rng.normal(size=(ns,K))+1j*rng.normal(size=(ns,K)))/np.sqrt(2)
                    y=np.abs(Hp[k]@W+z@L.T)**2; gs=y[:,k]/(y.sum(1)-y[:,k]+s2); gq[k,ia,t]=np.quantile(gs,eps)
        tr=np.arange(nt)<nt//2; te=~tr
        # STATIC: per (k,a) margin = eps-quantile of true/naive ratio on the training half
        rs=[];os_=[]
        for k in range(K):
            for ia in range(na):
                b=np.quantile(gt[k,ia,tr]/gn[k,ia,tr],eps); sel=gn[k,ia,te]*b
                rs.append(np.log2(1+sel).mean()); os_.append((sel>gt[k,ia,te]).mean())
        b=np.quantile((gt/gq)[...,tr],eps); sel=gq[...,te]*b
        out.append((np.mean(rs),np.mean(os_),np.log2(1+sel).mean(),(sel>gt[...,te]).mean(),np.log2(1+gt[...,te]).mean()))
    return np.mean(out,0)
if __name__=='__main__':
    t0=time.time(); eps=float(sys.argv[1]) if len(sys.argv)>1 else 0.02
    for kmh in (30,60):
        o=run(16,4,kmh,20,[0.5,1.5,2.5],2,2400,eps,2112034)
        print(f"{kmh} km/h eps={eps}: STATIC rate {o[0]:.3f} (outage {o[1]:.4f})  COND rate {o[2]:.3f} (outage {o[3]:.4f})  genie {o[4]:.3f}   COND-STATIC = {3.01*(o[2]-o[0]):+.2f} dB-equiv  [{time.time()-t0:.0f}s]",flush=True)
