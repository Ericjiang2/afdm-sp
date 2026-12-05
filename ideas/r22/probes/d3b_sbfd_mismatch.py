# d3b: same question as d3 with estimators that do NOT know the ray-level statistics.
# True channel: CDL-C clusters (20 rays each, ray delay jitter +-JIT) plus a diffuse part (DIFF of the power, 150 dense taps,
# exponential profile, isotropic Doppler).  Estimators are linear filters W designed from an ASSUMED covariance; the error is
# evaluated under the TRUE covariance (analytic, no fading Monte Carlo).
#   CL  = cluster-level model: per cluster one delay (optionally in error), Doppler centre and a flat Doppler band, plus the smooth diffuse part
#   SM  = textbook smooth model: exponential delay profile with the true rms delay spread, Jakes Doppler (no cluster structure)
# Arms: WB only (CL), WB+NB (CL), WB+NB (SM), WB+NB with cluster delays wrong by DTAU (CL).
import sys, numpy as np
from scipy.special import j0
rng=np.random.default_rng(2212044); MATCHED_DELAY_BAND=len(sys.argv)>1 and sys.argv[1]=='band'
FC=3.5e9; SCS=30e3; NRB=273; TSLOT=0.5e-3
TDN=np.array([0,0.2099,0.2219,0.2329,0.2176,0.6366,0.6448,0.6560,0.6584,0.7935,0.8213,0.9336,1.2285,1.3083,2.1704,2.7105,4.2589,4.6003,5.4902,5.6077,6.3065,6.6374,7.0427,8.6523])
PDB=np.array([-4.4,-1.2,-3.5,-5.2,-2.5,0,-2.2,-3.9,-7.4,-7.1,-10.7,-11.1,-5.1,-6.8,-8.7,-13.2,-13.9,-13.9,-15.8,-17.1,-16,-15.7,-21.6,-22.8])
AOA=np.array([-101,120,120,120,-127.5,170.4,170.4,170.4,55.4,66.5,-48.1,46.9,68.1,-68.7,81.5,30.7,-16.4,3.8,-13.7,9.7,5.6,0.7,-21.9,33.6])
ALPHA=np.array([0.0447,0.1413,0.2492,0.3715,0.5129,0.6797,0.8844,1.1481,1.5195,2.1551]); ALPHA=np.concatenate([ALPHA,-ALPHA]); CASA=15.0
P=10**(PDB/10); P/=P.sum()
f=(np.arange(NRB)-NRB//2)*12*SCS
def atoms(w,dop,tau):
    def C(f1,t1,f2,t2):
        A=np.sqrt(w)[None,:]*np.exp(2j*np.pi*(dop[None,:]*t1[:,None]-f1[:,None]*tau[None,:]))
        B=np.sqrt(w)[None,:]*np.exp(2j*np.pi*(dop[None,:]*t2[:,None]-f2[:,None]*tau[None,:]))
        return A@B.conj().T
    return C
def build(DS,v,phi,JIT,DIFF,DTAU):
    fD=v/3.6*FC/3e8
    ang=np.deg2rad(AOA[:,None]+CASA*ALPHA[None,:]-phi); dop=fD*np.cos(ang)
    tau=TDN[:,None]*DS+rng.uniform(-JIT,JIT,(24,20))
    nd=150; td=rng.uniform(0,8.7*DS,nd); pd=np.exp(-td/DS); pd*=DIFF/pd.sum(); dd=fD*np.cos(rng.uniform(0,2*np.pi,nd))
    Ctrue=atoms(np.concatenate([np.repeat((1-DIFF)*P/20,20),pd]),np.concatenate([dop.ravel(),dd]),np.concatenate([tau.ravel(),td]))
    # cluster-level assumed model: 9 Doppler lines across each cluster's band (flat), cluster delay with error
    fc=dop.mean(1); wc=2*dop.std(1)+1.0; g=np.linspace(-1,1,9)
    tc=TDN*DS+rng.uniform(-DTAU,DTAU,24)
    # smooth diffuse part known to the model as an exponential profile with Jakes Doppler (30 x 9 lines)
    ts=np.linspace(0,8.7*DS,60); ps=np.exp(-ts/DS); ps*=DIFF/ps.sum(); gs=np.cos(np.linspace(0.05,np.pi-0.05,9))*fD
    def model(cluster_part):
        w=[];d=[];t=[]
        if cluster_part:
            if MATCHED_DELAY_BAND:   # each cluster also spread over +-JIT in delay (5 lines), i.e. the model knows the intra-cluster delay spread
                gd=np.linspace(-1,1,5)*JIT
                w.append(np.repeat((1-DIFF)*P/45,45)); d.append(np.repeat((fc[:,None]+wc[:,None]*g[None,:]).ravel(),5)); t.append((np.repeat(tc,9)[:,None]+gd[None,:]).ravel())
            else:
                w.append(np.repeat((1-DIFF)*P/9,9)); d.append((fc[:,None]+wc[:,None]*g[None,:]).ravel()); t.append(np.repeat(tc,9))
            w.append(np.repeat(ps/9,9)); d.append(np.tile(gs,60)); t.append(np.repeat(ts,9))
        else:
            ts2=np.linspace(0,8.7*DS,120); p2=np.exp(-ts2/DS); p2/=p2.sum()
            w.append(np.repeat(p2/9,9)); d.append(np.tile(gs,120)); t.append(np.repeat(ts2,9))
        return atoms(np.concatenate(w),np.concatenate(d),np.concatenate(t))
    return Ctrue,model(True),model(False)
def nmse(Ct,Ca,obs,tgt):
    fo=np.concatenate([o[0] for o in obs]); to=np.concatenate([o[1] for o in obs]); so=np.concatenate([np.full(len(o[0]),o[2]) for o in obs])
    W=Ca(tgt[0],tgt[1],fo,to)@np.linalg.inv(Ca(fo,to,fo,to)+np.diag(so))
    Roo=Ct(fo,to,fo,to)+np.diag(so); Rto=Ct(tgt[0],tgt[1],fo,to); Rtt=Ct(tgt[0],tgt[1],tgt[0],tgt[1])
    e=np.diag(Rtt-W@Rto.conj().T-Rto@W.conj().T+W@Roo@W.conj().T).real
    return e/np.diag(Rtt).real
c=NRB//2; nb=np.abs(np.arange(NRB)-c)<=26; guard=np.abs(np.arange(NRB)-c)<=31; dl=~guard; allm=np.ones(NRB,bool)
grid=lambda m,ts:(np.tile(f[m],len(ts)),np.repeat(np.array(ts),m.sum()))
tgt=grid(dl,[0.0]); s2=10**(-20/10); dist=(np.abs(np.arange(NRB)-c)[dl]-26)*12*SCS/1e6
db=lambda x:10*np.log10(np.mean(x))
print('NMSE (dB) on the downlink subbands at t=0, mean over 4 headings. WB = 4 wideband soundings every 2.5 ms, last at -2.5 ms; NB = 53-RB uplink subband, 5 slots, last at -0.5 ms')
print('case | WB only (cluster model) | WB+NB cluster model [RBs <15 MHz from the subband / >25 MHz] | WB+NB smooth textbook model | WB+NB, cluster delays off by +-2 ns | +-5 ns')
CASES=[(300e-9,30,3e-9,0.1),(300e-9,60,3e-9,0.1),(300e-9,120,3e-9,0.1),(300e-9,60,0,0.0),(300e-9,60,3e-9,0.25),(100e-9,60,3e-9,0.1),(1000e-9,60,3e-9,0.1)]
if MATCHED_DELAY_BAND: CASES=[(300e-9,30,3e-9,0.1),(300e-9,60,3e-9,0.1),(300e-9,120,3e-9,0.1),(300e-9,60,3e-9,0.0),(300e-9,120,3e-9,0.0),(300e-9,60,1e-9,0.1),(300e-9,60,6e-9,0.1)]
for (DS,v,JIT,DIFF) in CASES:
    acc=[]
    for tr in range(4):
        phi=rng.uniform(0,2*np.pi)
        Ct,Ccl,Csm=build(DS,v,phi,JIT,DIFF,0.0); _,Ccl2,_=build(DS,v,phi,JIT,DIFF,2e-9); _,Ccl5,_=build(DS,v,phi,JIT,DIFF,5e-9)
        # note: build() redraws jitter and diffuse taps; Ct from the first call is the truth, later calls only supply models
        wb=[grid(allm,[-2.5e-3-k*2.5e-3 for k in range(4)])+(s2,)]; nbo=[grid(nb,[-0.5e-3-j*TSLOT for j in range(5)])+(s2,)]
        a=nmse(Ct,Ccl,wb,tgt); b=nmse(Ct,Ccl,wb+nbo,tgt); s=nmse(Ct,Csm,wb+nbo,tgt); d2=nmse(Ct,Ccl2,wb+nbo,tgt); d5=nmse(Ct,Ccl5,wb+nbo,tgt)
        ma=nmse(Ct,Ct,wb,tgt); mb=nmse(Ct,Ct,wb+nbo,tgt)   # matched filters: the estimator knows the true ray-level covariance (upper bounds)
        acc.append([np.mean(a),np.mean(b),np.mean(b[dist<15]),np.mean(b[dist>25]),np.mean(s),np.mean(d2),np.mean(d5),np.mean(ma),np.mean(mb)])
    m=10*np.log10(np.mean(np.array(acc),0))
    print('DS %4.0f ns v %3d jit %.0f ns diffuse %.2f | %6.1f | %6.1f [%6.1f / %6.1f] | %6.1f | %6.1f | %6.1f || matched WB %6.1f, matched WB+NB %6.1f'%((DS*1e9,v,JIT*1e9,DIFF)+tuple(m)),flush=True)
