# D3c toy (local): D3b plus stronger rivals. Arms (all calibrated on a training half to hit the outage target eps):
#  STATIC   margin on naive SINR per (user, age)
#  STATIC2  margin on naive SINR per (user, age, naive-SINR quartile)
#  COND_T   per-slot conditional quantile, true error covariance C_k(a)        (one calibration scalar per drop)
#  COND_R   same with C = c_k(a) * R_k(0), trace-matched (long-term covariance times a scalar ageing factor: published form)
#  COND_I   same with C = c_k(a) * I, trace-matched (white error)
import numpy as np, sys, time
from d3_rate_toy import drop, FC, C0
def run(M,K,kmh,snr_db,ages_ms,ndrop,nt,eps,seed,ns=300):
    rng=np.random.default_rng(seed); fd=kmh/3.6*FC/C0; s2=10**(-snr_db/10); se2=10**(-20/10); na=len(ages_ms); out=[]
    for d in range(ndrop):
        U=[drop(rng,M,fd) for _ in range(K)]; R0=[(A.T*pr)@A.conj() for pr,A,nu in U]
        gn=np.zeros((K,na,nt)); gt=np.zeros((K,na,nt)); gq=np.zeros((3,K,na,nt))
        for ia,a in enumerate(ages_ms):
            Ra=[(A.T*(pr*np.exp(2j*np.pi*nu*a*1e-3)))@A.conj() for pr,A,nu in U]
            Wm=[Ra[k]@np.linalg.inv(R0[k]+se2*np.eye(M)) for k in range(K)]; Ck=[R0[k]-Wm[k]@Ra[k].conj().T for k in range(K)]
            Cs=[[Ck[k],R0[k]*np.real(np.trace(Ck[k])/np.trace(R0[k])),np.eye(M)*np.real(np.trace(Ck[k]))/M] for k in range(K)]
            for t in range(nt):
                H0=np.empty((K,M),complex); H1=np.empty((K,M),complex)
                for k,(pr,A,nu) in enumerate(U):
                    c=np.sqrt(pr/2)*(rng.normal(size=pr.size)+1j*rng.normal(size=pr.size)); H0[k]=c@A; H1[k]=(c*np.exp(2j*np.pi*nu*a*1e-3))@A
                Hs=H0+np.sqrt(se2/2)*(rng.normal(size=(K,M))+1j*rng.normal(size=(K,M)))
                Hp=np.stack([Wm[k]@Hs[k] for k in range(K)])
                W=Hp.conj().T@np.linalg.inv(Hp@Hp.conj().T+K*s2*np.eye(K)); W/=np.linalg.norm(W)
                G=np.abs(H1@W)**2; Gp=np.abs(Hp@W)**2
                z=(rng.normal(size=(ns,K))+1j*rng.normal(size=(ns,K)))/np.sqrt(2)
                for k in range(K):
                    gt[k,ia,t]=G[k,k]/(G[k].sum()-G[k,k]+s2); gn[k,ia,t]=Gp[k,k]/(Gp[k].sum()-Gp[k,k]+s2)
                    for i in range(3):
                        S=W.T@Cs[k][i]@W.conj(); S=(S+S.conj().T)/2; lam,Q=np.linalg.eigh(S); L=Q*np.sqrt(np.maximum(lam,0))
                        y=np.abs(Hp[k]@W+z@L.T)**2; gs=y[:,k]/(y.sum(1)-y[:,k]+s2); gq[i,k,ia,t]=np.quantile(gs,eps)
        tr=np.arange(nt)<nt//2; te=~tr; res=[]
        r1=[];o1=[];r2=[];o2=[]
        for k in range(K):
            for ia in range(na):
                x=gn[k,ia]; b=np.quantile(gt[k,ia,tr]/x[tr],eps); sel=x[te]*b; r1.append(np.log2(1+sel).mean()); o1.append((sel>gt[k,ia,te]).mean())
                edges=np.quantile(x[tr],[.25,.5,.75]); bi=np.digitize(x,edges); rr=np.zeros(te.sum()); oo=np.zeros(te.sum()); xt=x[te]; bt=bi[te]
                for q in range(4):
                    m=tr&(bi==q); b=np.quantile(gt[k,ia,m]/x[m],eps); mm=bt==q; rr[mm]=np.log2(1+xt[mm]*b); oo[mm]=(xt[mm]*b>gt[k,ia,te][mm])
                r2.append(rr.mean()); o2.append(oo.mean())
        res+= [np.mean(r1),np.mean(o1),np.mean(r2),np.mean(o2)]
        for i in range(3):
            b=np.quantile((gt/gq[i])[...,tr],eps); sel=gq[i][...,te]*b; res+=[np.log2(1+sel).mean(),(sel>gt[...,te]).mean()]
        out.append(res)
    return np.mean(out,0)
if __name__=='__main__':
    t0=time.time(); names=('STATIC','STATIC2','COND_T','COND_R','COND_I')
    for kmh,eps,nt in ((30,0.02,3000),(60,0.02,3000),(30,0.005,7000)):
        o=run(16,4,kmh,20,[0.5,1.5,2.5],2,nt,eps,2112036)
        print(f"{kmh} km/h eps={eps}: "+"  ".join(f"{n} {o[2*i]:.3f}({o[2*i+1]:.4f})" for i,n in enumerate(names))+f"   COND_T-best static = {3.01*(o[4]-max(o[0],o[2])):+.2f} dB, COND_T-COND_R = {3.01*(o[4]-o[6]):+.2f} dB [{time.time()-t0:.0f}s]",flush=True)
