# D1 toy 2 (local): same question with frequency selectivity (14 x 48 REs, one sample per RE), exact removal of desired.
import numpy as np, sys, time
from d1_toy import C0,FC,T_SYM,N,K,RAY,klt,sinr
DF=30e3
def link(rng,M,fd,rel,ds):
    ncl=20; tau=-2.3*ds*np.log(rng.uniform(size=ncl)); tau=np.sort(tau)-tau.min()
    p=np.exp(-tau*(2.3-1)/(2.3*ds))*10**(-rng.normal(0,3,ncl)/10); p/=p.sum()
    amp=np.sqrt(np.repeat(p,20)/20)*np.exp(2j*np.pi*rng.uniform(size=400))
    cen=rng.normal(0,np.deg2rad(60),ncl)+rng.uniform(0,2*np.pi); ang=np.repeat(cen,20)+np.tile(np.deg2rad(15*RAY),ncl)
    A=np.exp(1j*np.pi*np.outer(np.cos(ang-rel),np.arange(M))); E=np.exp(2j*np.pi*fd*np.outer(np.cos(ang),np.arange(N)*T_SYM))
    F=np.exp(-2j*np.pi*np.outer(np.repeat(tau,20),np.arange(K)*DF))
    return np.einsum('r,rn,rk,rm->nkm',amp,E,F,A,optimize=True)      # [N,K,M]
def leg(q):
    B=np.polynomial.legendre.legvander(np.linspace(-1,1,K),q-1); Q,_=np.linalg.qr(B); return Q*np.sqrt(K)
def design(M,fd,rel,J,qf,sep):
    Bf=leg(qf)
    if sep:
        Bt=klt(M,fd,rel,True)[:,:J]; Dt=np.zeros((N,M,M*J),complex)
        for m in range(M): Dt[:,m,m*J:(m+1)*J]=Bt
    else: Dt=klt(M,fd,rel,False)[:,:J].reshape(N,M,J)
    return np.einsum('nmu,kb->nkmub',Dt,Bf).reshape(N*K,M,-1)        # [P,M,U]
def em(V,D,r,iters=40):
    P,M=V.shape; U=D.shape[2]
    S=V.T@V.conj()/P; lam,Q=np.linalg.eigh(S); G0=Q[:,-r:]*np.sqrt(np.maximum(lam[-r:]-1,1e-3))
    DtD=np.einsum('pmu,pmv->uv',D.conj(),D); C=np.linalg.solve(DtD+1e-9*np.eye(U),np.einsum('pmu,mk->uk',D.conj(),G0))
    DD=np.einsum('pmu,pmv->puv',D.conj(),D)
    for _ in range(iters):
        G=D@C                                                        # [P,M,r]
        Sg=np.linalg.inv(np.einsum('pmi,pmk->pik',G.conj(),G)+np.eye(r))
        mu=np.einsum('pik,pmk,pm->pi',Sg,G.conj(),V)
        Ess=Sg+mu[:,:,None]*mu[:,None,:].conj()
        Aq=np.einsum('puv,pji->uivj',DD,Ess,optimize=True).reshape(U*r,U*r)
        b=np.einsum('pmu,pm,pi->ui',D.conj(),V,mu.conj(),optimize=True).reshape(U*r)
        C=np.linalg.solve(Aq+1e-9*np.eye(U*r),b).reshape(U,r)
    G=D@C; return np.einsum('pmk,pqk->pmq',G,G.conj())+np.eye(M)
def local(V,wt,wf,rk):
    M=V.shape[-1]; O=np.einsum('nki,nkj->nkij',V,V.conj()); c=np.zeros((N+1,K+1,M,M),complex); c[1:,1:]=O.cumsum(0).cumsum(1)
    n0=np.clip(np.arange(N)-wt,0,N); n1=np.clip(np.arange(N)+wt+1,0,N); k0=np.clip(np.arange(K)-wf,0,K); k1=np.clip(np.arange(K)+wf+1,0,K)
    S=(c[n1][:,k1]-c[n0][:,k1]-c[n1][:,k0]+c[n0][:,k0])/np.outer(n1-n0,k1-k0)[...,None,None]
    lam,Q=np.linalg.eigh(S); lk=np.maximum(lam[...,M-rk:]-1,0); Qk=Q[...,M-rk:]
    return (np.einsum('nkij,nkj,nklj->nkil',Qk,lk,Qk.conj())+np.eye(M)).reshape(N*K,M,M)
def run(M,kmh,rel_deg,ds,inr_db,nch,seed,grid):
    rng=np.random.default_rng(seed); fd=kmh/3.6*FC/C0; rel=np.deg2rad(rel_deg); r=len(inr_db); res={}
    Dd={(s,J,q):design(M,fd,rel,J,q,s) for s,J,q in grid}
    for c in range(nch):
        g=[np.sqrt(10**(x/10))*link(rng,M,fd,rel,ds) for x in inr_db]; h=link(rng,M,fd,rel,ds).reshape(N*K,M)
        Rt=sum(np.einsum('nkm,nkq->nkmq',gi,gi.conj()) for gi in g).reshape(N*K,M,M)+np.eye(M)
        V=sum(gi*((rng.normal(size=(N,K,1))+1j*rng.normal(size=(N,K,1)))/np.sqrt(2)) for gi in g)+(rng.normal(size=(N,K,M))+1j*rng.normal(size=(N,K,M)))/np.sqrt(2)
        sg=sinr(Rt,h,Rt); L=lambda Rh: float(np.mean(10*np.log10(sg/sinr(Rh,h,Rt))))
        for key,D in Dd.items(): res.setdefault(('RIDGE' if not key[0] else 'SEP',)+key[1:],[]).append(L(em(V.reshape(N*K,M),D,r)))
        for wt in (0,1,2,4):
            for wf in (1,2,4,6,12):
                for rk in range(r,M): res.setdefault(('LOC',wt,wf,rk),[]).append(L(local(V,wt,wf,rk)))
    best=lambda fam: min(((float(np.mean(v)),k[1:]) for k,v in res.items() if k[0]==fam))
    return {f:best(f) for f in ('RIDGE','SEP','LOC')}
if __name__=='__main__':
    t0=time.time(); nch=int(sys.argv[1]) if len(sys.argv)>1 else 2
    cells=((4,350,0,300e-9),(4,120,0,300e-9),(4,350,45,300e-9))
    for M,kmh,rel,ds in cells:
        grid=[(False,J,q) for J in (M+2,M+4) for q in (4,6)]+[(True,Q,q) for Q in (3,4,5) for q in (4,6)]
        o=run(M,kmh,rel,ds,[25,22],nch,2112032,grid)
        print(f"M={M} {kmh} km/h axis-vel {rel:2d} deg ds {ds*1e9:.0f} ns INR 25/22: loss dB  RIDGE {o['RIDGE'][0]:.2f} {o['RIDGE'][1]}  SEP {o['SEP'][0]:.2f} {o['SEP'][1]}  LOC {o['LOC'][0]:.2f} {o['LOC'][1]}  [{time.time()-t0:.0f}s]",flush=True)
