# D6c toy (local): as D6b (flat prior), but the demapper counts the channel-estimate variance as noise (uncertainty-aware soft symbols).
import numpy as np, time
import d6_hom_toy as T, d6b_hom_passes as B
N,K=T.N,T.K
def run(mod,snr_db,kmh,ds,nch,seed,npass=4):
    rng=np.random.default_rng(seed); fd=kmh/3.6*T.FC/T.C0; s2=10**(-snr_db/10); L=int(np.sqrt(mod))
    lev=(2*np.arange(L)-L+1).astype(float); lev/=np.sqrt(2*np.mean(lev**2))
    pil=np.zeros((N,K),bool); pil[np.ix_([2,5,8,11],np.arange(0,K,2))]=True; pidx=np.where(pil.ravel())[0]; dat=~pil.ravel(); R=T.prior(fd,ds); P=N*K
    def pam(x,nv):
        w=np.exp(-(x[:,None]-lev[None,:])**2/nv[:,None]); w/=w.sum(1,keepdims=True); m=w@lev; return m,w@lev**2-m**2
    res=[]
    for c in range(nch):
        pr,V=B.chan_stat(rng,fd,ds); h=(np.sqrt(pr)*np.exp(2j*np.pi*rng.uniform(size=400)))@V
        s=(lev[rng.integers(0,L,P)]+1j*lev[rng.integers(0,L,P)]); s[pidx]=1.0
        y=h*s+np.sqrt(s2/2)*(rng.normal(size=P)+1j*rng.normal(size=P))
        loss=lambda hh: float(np.mean(10*np.log10((np.abs(h[dat])**2/s2)/(np.abs(hh[dat])**2/(np.abs(h[dat]-hh[dat])**2+s2)))))
        row=[]
        for aware in (False,True):
            G=np.linalg.solve(R[np.ix_(pidx,pidx)]+s2*np.eye(len(pidx)),R[pidx,:]); hh=R[:,pidx]@np.linalg.solve(R[np.ix_(pidx,pidx)]+s2*np.eye(len(pidx)),y[pidx])
            sv=np.real(np.diag(R)-np.einsum('pq,qp->p',R[:,pidx],G)); row.append(loss(hh))
            for it in range(npass):
                z=y/hh; nv=(s2+(sv if aware else 0.0))/np.abs(hh)**2; mr,vr=pam(z.real,nv); mi,vi=pam(z.imag,nv); sh=mr+1j*mi; v=vr+vi; sh[pidx]=1.0; v[pidx]=0.0
                A=(sh[:,None]*R)*sh.conj()[None,:]+np.diag(s2+(np.abs(hh)**2+(sv if aware else 0.0))*v)
                X=np.linalg.solve(A,np.column_stack([y,sh[:,None]*R])); hh=R@(sh.conj()*X[:,0]); sv=np.real(np.diag(R)-np.einsum('pq,qp->p',R*sh.conj()[None,:],X[:,1:])); row.append(loss(hh))
        res.append(row)
    return np.mean(res,0)
if __name__=='__main__':
    t0=time.time()
    for mod,snr,kmh,ds in ((256,30,350,300e-9),(256,30,350,1000e-9),(1024,34,350,300e-9),(1024,34,350,1000e-9)):
        o=run(mod,snr,kmh,ds,8,2112052)
        print(f"{mod}-QAM {snr} dB {kmh} km/h {ds*1e9:.0f} ns | plain demapper: pilots {o[0]:.2f}, passes "+' '.join('%.2f'%x for x in o[1:5])+" | uncertainty-aware: passes "+' '.join('%.2f'%x for x in o[6:10])+f"  [{time.time()-t0:.0f}s]",flush=True)
