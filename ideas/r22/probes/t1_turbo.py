# t1 (round 22, runner f): battlefield certification with a real LDPC decoder in the loop.  See ../PRE_REG_t1_turbo.md.
# Setting A = d2_li_jcd.py (4x4, QPSK, pilot-starved, 100 km/h, (3,6) LDPC n=13824).
# Setting B = d4_hom_mimo.py with 2 Rx (2 layers, 64-QAM, DMRS on 4 symbols, 350 km/h, (3,20) LDPC n=5760).
# All-zero codeword with a random scrambler and a random bit interleaver per frame (no encoder needed).
# Arms: G true channel; P pilot-only channel; E0 decoder-free EM (8 iterations) then decoding; E EM with decoder feedback.
# Every arm gets the same T detector-decoder iterations. usage: t1_turbo.py <A|B> <frames> <seed> <out.json>
import sys, os, json, time, importlib.util, numpy as np
from scipy.special import logsumexp
from multiprocessing import Pool
WHICH=sys.argv[1]; NF=int(sys.argv[2]); SEED=int(sys.argv[3]); OUT=sys.argv[4]; ARGV=list(sys.argv)
here=os.path.dirname(os.path.abspath(__file__))
if WHICH=='A':
    sys.argv=['x','100','4','4','1','0','x']; MODF='d2_li_jcd.py'; DV,DC=3,6; SNRS=[-1.5,-0.5,0.5,1.5,2.5,3.5]
elif WHICH=='C':   # mainstream check: 2 layers, 4 Rx, 16-QAM, DMRS on 2 symbols, 350 km/h, (3,12) LDPC rate 0.75
    os.environ['NRX']='4'; sys.argv=['x','350','4','11','1','0','x']; MODF='d4_hom_mimo.py'; DV,DC=3,12; SNRS=[5.0,6.0,7.0,8.0,9.0,10.0,11.0]
else:
    os.environ['NRX']='2'; sys.argv=['x','350','6','13','1','0','x']; MODF='d4_hom_mimo.py'; DV,DC=3,20; SNRS=[20.0,21.5,23.0,24.5,26.0,28.0,30.0] if os.environ.get('BWIDE') else [20.0,21.0,22.0,23.0,24.0,25.0]
spec=importlib.util.spec_from_file_location('base',os.path.join(here,MODF)); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
NT,NR,I=m.NT,m.NR,m.NS*m.K; bits=m.bits; XC=m.XC; NB=bits.shape[1]; NC=bits.shape[0]; DATA=m.DATA; PIDX=m.PIDX; PILf=m.PILf
ND=len(DATA); N=ND*NB; MC=N*DV//DC; T=5; SP=bool(os.environ.get('BPSP')); BPIT=50 if SP else 25
_r=np.random.default_rng(777); _vn=np.repeat(np.arange(N),DV)[_r.permutation(N*DV)]
CIDX=_vn.reshape(MC,DC).copy()
for _pass in range(200):        # remove double edges (a check hitting the same bit twice) by swapping with a random other edge
    srt=np.sort(CIDX,axis=1); bad=np.where((srt[:,1:]==srt[:,:-1]).any(1))[0]
    if len(bad)==0: break
    for j in bad:
        u,cnt=np.unique(CIDX[j],return_counts=True); k=np.where(CIDX[j]==u[cnt>1][0])[0][0]
        j2=_r.integers(MC); k2=_r.integers(DC); CIDX[j,k],CIDX[j2,k2]=CIDX[j2,k2],CIDX[j,k]
assert len(bad)==0
_vn=CIDX.reshape(-1); EORD=np.argsort(_vn,kind='stable').reshape(N,DV); AR=np.arange(MC); KK=np.arange(DC)[None,:]
def decode(Lin):
    v2c=Lin[CIDX]; tot=Lin
    for it in range(BPIT):
        s=np.where(v2c<0,-1.0,1.0); a=np.abs(v2c); sp=np.prod(s,axis=1,keepdims=True)
        if SP:      # exact sum-product check-node rule in the phi domain
            ph=-np.log(np.tanh(np.clip(a,1e-9,40)/2)); r=np.clip(ph.sum(1,keepdims=True)-ph,1e-12,60); c2v=sp*s*(-np.log(np.tanh(r/2)))
        else:
            i1=np.argmin(a,axis=1); m1=a[AR,i1]; a[AR,i1]=np.inf; m2=a.min(axis=1)
            c2v=0.8*sp*s*np.where(KK==i1[:,None],m2[:,None],m1[:,None])
        tot=Lin+c2v.reshape(-1)[EORD].sum(1); hard=tot<0
        if not (hard[CIDX].sum(1)%2).any(): break
        v2c=tot[CIDX]-c2v
    return tot, not (hard[CIDX].sum(1)%2).any(), not hard.any()      # APP LLRs, syndrome satisfied (what a receiver sees), all-zero (scoring only)
SPAT=bool(os.environ.get('SPAT')) and getattr(m,'RHO',0)>0
if SPAT:      # give the estimator the true spatial correlation too (same exponential model at both ends as the channel generator)
    _Rs=m.RHO**np.abs(np.arange(NT)[:,None]-np.arange(NT)[None,:]); _mu,_V=np.linalg.eigh(_Rs); _Pinv=np.kron(np.linalg.inv(_Rs),np.diag(1/m.LAM))
    def MSTEP(y,xb,M,s2):
        D=m.D; U=m.U; G=np.zeros((NT*D,NT*D),complex)
        for l in range(NT):
            for q in range(NT): G[l*D:(l+1)*D,q*D:(q+1)*D]=(U.conj()*M[:,l,q][:,None]).T@U
        rhs=np.stack([np.concatenate([(U.conj()*(xb[:,l].conj()*y[r])[:,None]).sum(0) for l in range(NT)]) for r in range(NR)],1)@_V
        C2=np.zeros_like(rhs); var=np.zeros((I,NT))
        for k in range(NR):
            Ai=np.linalg.inv(G/s2+_Pinv/_mu[k]); C2[:,k]=Ai@rhs[:,k]/s2
            var+=np.stack([np.einsum('id,de,ie->i',U,Ai[l*D:(l+1)*D,l*D:(l+1)*D],U.conj()).real for l in range(NT)],1)/NR
        C=C2@_V.T
        return np.stack([np.stack([U@C[l*D:(l+1)*D,r] for l in range(NT)]) for r in range(NR)]),var
else:
    MSTEP=m.mstep
def estep_p(y,Hh,var,s2,La):
    n0=s2+var[DATA]@(np.abs(XC)**2)                       # (ND,NC): channel-error variance times candidate symbol energy
    Yh=np.einsum('rli,lc->irc',Hh[:,:,DATA],XC)
    lp=-(np.abs(y[:,DATA].T[:,:,None]-Yh)**2).sum(1)/n0-NR*np.log(n0)-La@bits.T
    lp-=logsumexp(lp,axis=1,keepdims=True); p=np.exp(lp)
    xb=p@XC.T; M=np.einsum('ic,lc,mc->ilm',p,XC.conj(),XC)
    Lp=np.stack([logsumexp(lp[:,bits[:,k]==0],axis=1)-logsumexp(lp[:,bits[:,k]==1],axis=1) for k in range(NB)],1)
    return xb,M,Lp-La
def frame(fi):
    rng=np.random.default_rng([SEED,fi]); H=m.chan(rng)
    c=rng.integers(0,NC,I); x=XC[:,c].T.copy(); sgn=(1.0-2*bits[c][DATA]).reshape(-1); pi=rng.permutation(N)
    xp=np.zeros((I,NT),complex); Mp=np.zeros((I,NT,NT),complex)
    for i in PIDX:
        l=PILf[i]; x[i]=0; x[i,l]=1; xp[i,l]=1; Mp[i,l,l]=1
    w=(rng.standard_normal((NR,I))+1j*rng.standard_normal((NR,I)))/np.sqrt(2); ys=np.einsum('rli,il->ri',H,x); out=[]
    for snr in SNRS:
        s2=10**(-snr/10); y=ys+np.sqrt(s2)*w
        def upd(Hh,var,La):
            xb,M,_=estep_p(y,Hh,var,s2,La); xa=xp.copy(); Ma=Mp.copy(); xa[DATA]=xb; Ma[DATA]=M
            return MSTEP(y,xa,Ma,s2)
        def idd(Hh,var,update):
            La=np.zeros((ND,NB))
            for t in range(T):
                _,_,Lext=estep_p(y,Hh,var,s2,La)
                Lin=np.clip((sgn*Lext.reshape(-1))[pi],-30,30); tot,synd,zero=decode(Lin)
                if synd: return int(zero)                    # the receiver stops on a satisfied syndrome; truth is used for scoring only
                e=np.empty(N); e[pi]=tot-Lin; La=np.clip((sgn*e).reshape(ND,NB),-15,15)
                if update and t<T-1: Hh,var=upd(Hh,var,La)
            return 0
        z=np.zeros((ND,NB)); o={}
        o['G']=idd(H,np.zeros((I,NT)),False)
        Hp,vp=MSTEP(y,xp,Mp,s2); o['P']=idd(Hp,vp,False)
        Hh,var=Hp,vp
        for it in range(4): Hh,var=upd(Hh,var,z)
        o['E']=idd(Hh,var,True)                         # 4 decoder-free + 4 decoder-aided channel updates
        for it in range(4): Hh,var=upd(Hh,var,z)       # E0: 8 decoder-free channel updates, then the same detector-decoder iterations with the channel frozen
        o['E0']=idd(Hh,var,False)
        out.append(o)
    return out
if __name__=='__main__':
    t0=time.time()
    with Pool(int(os.environ.get('NPROC','16'))) as pool: R=pool.map(frame,range(NF))
    res={'_argv':ARGV,'_config':dict(which=WHICH,base=MODF,NF=NF,seed=SEED,DV=DV,DC=DC,N=N,T=T,BPIT=BPIT,SNRS=SNRS,NT=NT,NR=NR,NB=NB),'ok':{a:[[r[si][a] for r in R] for si in range(len(SNRS))] for a in ('G','P','E0','E')}}
    for si,snr in enumerate(SNRS): print('snr %.1f  FER  '%snr+'  '.join('%s %.3f'%(a,1-np.mean(res['ok'][a][si])) for a in ('G','P','E0','E')),flush=True)
    res['wall_s']=time.time()-t0; json.dump(res,open(OUT,'w')); print('wall',res['wall_s'])
