# Draft probe d3 (round 22, runner f): can a fresh narrowband uplink look (SBFD uplink subband, every slot) refresh
# full-band CSI when tap delays are anchored by an older wideband sounding?  Single BS antenna, analytic LMMSE error
# (no Monte Carlo over fading): the channel is Gaussian with covariance  E[h(f,t)h*(f',t')] = sum_p r_p(t-t') e^{-j2pi(f-f')tau_p},
# r_p from 20 rays per CDL-C cluster (ray Dopplers fD*cos(angle)).  All arms get the true second-order statistics.
# usage: d3_sbfd_refresh.py [seed]
import sys, numpy as np
rng=np.random.default_rng(int(sys.argv[1]) if len(sys.argv)>1 else 2212043)
FC=3.5e9; SCS=30e3; NRB=273; TSLOT=0.5e-3
TDN=np.array([0,0.2099,0.2219,0.2329,0.2176,0.6366,0.6448,0.6560,0.6584,0.7935,0.8213,0.9336,1.2285,1.3083,2.1704,2.7105,4.2589,4.6003,5.4902,5.6077,6.3065,6.6374,7.0427,8.6523])
PDB=np.array([-4.4,-1.2,-3.5,-5.2,-2.5,0,-2.2,-3.9,-7.4,-7.1,-10.7,-11.1,-5.1,-6.8,-8.7,-13.2,-13.9,-13.9,-15.8,-17.1,-16,-15.7,-21.6,-22.8])
AOA=np.array([-101,120,120,120,-127.5,170.4,170.4,170.4,55.4,66.5,-48.1,46.9,68.1,-68.7,81.5,30.7,-16.4,3.8,-13.7,9.7,5.6,0.7,-21.9,33.6])
ALPHA=np.array([0.0447,0.1413,0.2492,0.3715,0.5129,0.6797,0.8844,1.1481,1.5195,2.1551]); ALPHA=np.concatenate([ALPHA,-ALPHA]); CASA=15.0
P=10**(PDB/10); P/=P.sum()
f=(np.arange(NRB)-NRB//2)*12*SCS                      # one point per RB
def cov_fun(DS,v,phi_v,jit):
    fD=v/3.6*FC/3e8
    ang=np.deg2rad(AOA[:,None]+CASA*ALPHA[None,:]-phi_v)       # (24,20)
    dop=fD*np.cos(ang); tau=np.broadcast_to(TDN[:,None]*DS+jit,(24,20))                    # per-ray Doppler and delay
    w=np.repeat(P/20,20); dop=dop.ravel(); tau=tau.ravel()
    def C(f1,t1,f2,t2):
        # covariance between points (f1,t1) and (f2,t2): sum_rays w e^{j2pi dop (t1-t2)} e^{-j2pi (f1-f2) tau}
        A=np.sqrt(w)[None,:]*np.exp(2j*np.pi*(dop[None,:]*t1[:,None]-f1[:,None]*tau[None,:]))
        B=np.sqrt(w)[None,:]*np.exp(2j*np.pi*(dop[None,:]*t2[:,None]-f2[:,None]*tau[None,:]))
        return A@B.conj().T
    return C
def nmse(C,obs,tgt,s2):
    fo=np.concatenate([o[0] for o in obs]); to=np.concatenate([o[1] for o in obs]); so=np.concatenate([np.full(len(o[0]),o[2]) for o in obs])
    Roo=C(fo,to,fo,to)+np.diag(so); Rto=C(tgt[0],tgt[1],fo,to); Rtt=C(tgt[0],tgt[1],tgt[0],tgt[1])
    E=Rtt-Rto@np.linalg.solve(Roo,Rto.conj().T)
    return 10*np.log10(np.trace(E).real/np.trace(Rtt).real)
nb=np.abs(np.arange(NRB)-NRB//2)<=26            # 53 RB uplink subband in the middle (about 19 MHz)
guard=np.abs(np.arange(NRB)-NRB//2)<=31         # 5 RB guard each side
dl=~guard
def grid(mask,times): return (np.tile(f[mask],len(times)),np.repeat(np.array(times),mask.sum()))
tgt=grid(dl,[0.0])
s2=10**(-20/10)
print('NMSE (dB) of the downlink-subband channel at t=0; wideband sounding SNR 20 dB, narrowband 20 dB; mean over 6 UE headings')
print('v  DS    | WB only, last at -2.5ms (4 soundings, 2.5ms period) | same, 5ms period last at -5ms | NB only (5 slots) | WB(2.5ms)+NB every slot | WB(5ms)+NB | WB(2.5)+NB, ray delay jitter 5ns | fresh WB at -0.5ms')
allm=np.ones(NRB,bool)
for DS in (100e-9,300e-9,1000e-9):
    for v in (30,60,120):
        out=[]
        for trial in range(6):
            phi=rng.uniform(0,2*np.pi); C=cov_fun(DS,v,phi,0.0)
            jit=rng.uniform(-5e-9,5e-9,(24,20)); Cj=cov_fun(DS,v,phi,jit)
            wb25=[grid(allm,[-2.5e-3-k*2.5e-3 for k in range(4)])+(s2,)]
            wb5=[grid(allm,[-5e-3-k*5e-3 for k in range(4)])+(s2,)]
            nbo=[grid(nb,[-0.5e-3-j*TSLOT for j in range(5)])+(s2,)]
            fr=[grid(allm,[-0.5e-3])+(s2,)]
            out.append([nmse(C,wb25,tgt,s2),nmse(C,wb5,tgt,s2),nmse(C,nbo,tgt,s2),nmse(C,wb25+nbo,tgt,s2),nmse(C,wb5+nbo,tgt,s2),nmse(Cj,wb25+nbo,tgt,s2),nmse(C,fr,tgt,s2)])
        m=10*np.log10(np.mean(10**(np.array(out)/10),0))
        print('%3d %4.0fns | %6.1f | %6.1f | %6.1f | %6.1f | %6.1f | %6.1f | %6.1f'%((v,DS*1e9)+tuple(m)),flush=True)
