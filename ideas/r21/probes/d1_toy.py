# D1 toy (local, <=30 s): does an angle-Doppler-coupled ("translation") model of an unknown interferer's
# time-varying spatial signature beat the separable smooth-basis factor model?  Flat in frequency, exact removal of desired.
import numpy as np, sys, time
C0=299792458.0; FC=3.5e9; T_SYM=1/30e3+2.34e-6; N=14; K=48
_OFF=np.array([0.0447,0.1413,0.2492,0.3715,0.5129,0.6797,0.8844,1.1481,1.5195,2.1551]); RAY=np.concatenate([_OFF,-_OFF])
def link(rng,M,fd,rel):
    ncl=20; p=rng.exponential(size=ncl)*10**(-rng.normal(0,3,ncl)/10); p/=p.sum()
    amp=np.sqrt(np.repeat(p,20)/20)*np.exp(2j*np.pi*rng.uniform(size=400))
    cen=rng.normal(0,np.deg2rad(60),ncl)+rng.uniform(0,2*np.pi)
    ang=np.repeat(cen,20)+np.tile(np.deg2rad(15*RAY),ncl)
    A=np.exp(1j*np.pi*np.outer(np.cos(ang-rel),np.arange(M)))
    E=np.exp(2j*np.pi*fd*np.outer(np.cos(ang),np.arange(N)*T_SYM))
    return np.einsum('r,rm,rn->nm',amp,A,E)                         # [N,M]
def klt(M,fd,rel,sep):
    th=np.linspace(0,2*np.pi,3600,endpoint=False)
    a=np.exp(1j*np.pi*np.outer(np.cos(th-rel),np.arange(M))); e=np.exp(2j*np.pi*fd*np.outer(np.cos(th),np.arange(N)*T_SYM))
    if sep:
        lam,U=np.linalg.eigh(e.conj().T@e); return U[:,::-1]         # [N,N] time basis
    X=(e[:,:,None]*a[:,None,:]).reshape(len(th),N*M); lam,U=np.linalg.eigh(X.conj().T@X); return U[:,::-1]   # [(n,m), J]
def design(M,fd,rel,J,sep):
    if sep:                                                          # D[n,m,(m',j)] = delta_mm' B[n,j]
        B=klt(M,fd,rel,True)[:,:J]; D=np.zeros((N,M,M*J),complex)
        for m in range(M): D[:,m,m*J:(m+1)*J]=B
        return D
    return klt(M,fd,rel,False)[:,:J].reshape(N,M,J)
def em(V,D,r,iters=60):
    # V [N,K,M]; model v = D_n C s + w, C [U,r]
    Nn,Kk,M=V.shape; U=D.shape[2]
    S=np.einsum('nki,nkj->ij',V,V.conj())/(Nn*Kk); lam,Q=np.linalg.eigh(S); G0=Q[:,-r:]*np.sqrt(np.maximum(lam[-r:]-1,1e-3))
    DtD=np.einsum('nmu,nmv->uv',D.conj(),D); C=np.linalg.solve(DtD+1e-9*np.eye(U),np.einsum('nmu,mk->uk',D.conj(),G0)*Nn)
    for _ in range(iters):
        G=np.einsum('nmu,uk->nmk',D,C)
        Sg=np.linalg.inv(np.einsum('nmi,nmk->nik',G.conj(),G)+np.eye(r))
        mu=np.einsum('nik,nmk,nqm->nqi',Sg,G.conj(),V)               # [N,K,r]
        Ess=Kk*Sg+np.einsum('nqi,nqj->nij',mu,mu.conj())            # sum over K of E[s s^H]
        Aq=np.einsum('nmu,nmv,nji->uivj',D.conj(),D,Ess).reshape(U*r,U*r)
        b=np.einsum('nmu,nqm,nqi->ui',D.conj(),V,mu.conj()).reshape(U*r)
        C=np.linalg.solve(Aq+1e-9*np.eye(U*r),b).reshape(U,r)
    G=np.einsum('nmu,uk->nmk',D,C); return np.einsum('nmk,nqk->nmq',G,G.conj())+np.eye(M)
def sinr(Rh,h,Rt):
    w=np.linalg.solve(Rh,h[...,None])[...,0]
    return np.abs(np.sum(w.conj()*h,-1))**2/np.real(np.einsum('ni,nij,nj->n',w.conj(),Rt,w))
def local(V,wt,rk):
    Nn,Kk,M=V.shape; O=np.einsum('nki,nkj->nij',V,V.conj()); out=np.empty_like(O)
    for n in range(Nn):
        a,b=max(0,n-wt),min(Nn,n+wt+1); S=O[a:b].sum(0)/((b-a)*Kk); lam,Q=np.linalg.eigh(S)
        out[n]=(Q[:,M-rk:]*np.maximum(lam[M-rk:]-1,0))@Q[:,M-rk:].conj().T+np.eye(M)
    return out
def run(M,kmh,rel_deg,inr_db,nch,seed):
    rng=np.random.default_rng(seed); fd=kmh/3.6*FC/C0; rel=np.deg2rad(rel_deg); r=len(inr_db)
    Js=[M,M+1,M+2,M+3,M+4,M+6]; Qs=[1,2,3,4,5]; res={}
    Dj={J:design(M,fd,rel,J,False) for J in Js}; Ds={Q:design(M,fd,rel,Q,True) for Q in Qs}
    for c in range(nch):
        g=[np.sqrt(10**(x/10))*link(rng,M,fd,rel) for x in inr_db]; h=link(rng,M,fd,rel)
        Rt=sum(np.einsum('nm,nq->nmq',gi,gi.conj()) for gi in g)+np.eye(M)
        s=(rng.normal(size=(r,N,K))+1j*rng.normal(size=(r,N,K)))/np.sqrt(2)
        V=sum(gi[:,None,:]*si[:,:,None] for gi,si in zip(g,s))+(rng.normal(size=(N,K,M))+1j*rng.normal(size=(N,K,M)))/np.sqrt(2)
        sg=sinr(Rt,h,Rt)
        L=lambda Rh: float(np.mean(10*np.log10(sg/sinr(Rh,h,Rt))))
        for J in Js: res.setdefault(('RIDGE',J),[]).append(L(em(V,Dj[J],r)))
        for Q in Qs: res.setdefault(('SEP',Q),[]).append(L(em(V,Ds[Q],r)))
        for wt in (0,1,2,3):
            for rk in range(r,M): res.setdefault(('LOC',wt,rk),[]).append(L(local(V,wt,rk)))
    best=lambda fam: min(((np.mean(v),k) for k,v in res.items() if k[0]==fam))
    return {f:best(f) for f in ('RIDGE','SEP','LOC')}
if __name__=='__main__':
    t0=time.time()
    for M,kmh,rel in ((4,350,0),(4,120,0),(4,350,45),(4,350,90),(8,350,0)):
        o=run(M,kmh,rel,[25,22],6,2112031)
        print(f"M={M} {kmh} km/h axis-vel {rel:2d} deg INR 25/22: loss dB  RIDGE {o['RIDGE'][0]:.2f} {o['RIDGE'][1][1:]}  SEP {o['SEP'][0]:.2f} {o['SEP'][1][1:]}  LOC {o['LOC'][0]:.2f} {o['LOC'][1][1:]}  [{time.time()-t0:.0f}s]",flush=True)
