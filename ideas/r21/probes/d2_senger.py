# D2 check (local): anchor = Senger et al., arXiv:2610.09851 (DAFT-s-AFDM residual chirp rate beta).
# (1) reproduce their uncoded QPSK BER (M=64 of N=128, P=3, l_max=3, alpha_max=3, c1=15/128, delta1=15/64, LMMSE, perfect CSI);
# (2) coded proxies per beta: QPSK BICM mutual information after one-shot LMMSE (no cancellation) and with ideal cancellation
#     (matched-filter bound); (3) PAPR at CCDF 1e-3 (4x oversampled); closed-loop score = required Es/N0 + PAPR.
import numpy as np, sys, time
N,M,P,LMAX,AMAX=128,64,3,3,3; C1=15/128; D1=15/64
lam=lambda L,c: np.exp(-2j*np.pi*c*np.arange(L)**2)
F=lambda L: np.fft.fft(np.eye(L),axis=0)/np.sqrt(L)
Qm=(lam(N,C1).conj()[:,None])*F(N).conj().T                      # Lambda_N(c1)^H F_N^H
def U(beta): return lam(M,-beta)[:,None]*F(M)*lam(M,D1)[None,:]
def tx(beta): return Qm[:,:M]@U(beta)                             # N x M
def chan(rng):
    h=(rng.normal(size=P)+1j*rng.normal(size=P)); h/=np.linalg.norm(h)
    l=rng.integers(0,LMAX+1,P); f=AMAX*np.cos(rng.uniform(0,2*np.pi,P)); n=np.arange(N); H=np.zeros((N,N),complex)
    for p in range(P): H+=h[p]*np.exp(2j*np.pi*f[p]*n/N)[:,None]*np.roll(np.eye(N),l[p],axis=0)
    return H
xs,ws=np.polynomial.hermite_e.hermegauss(64); ws=ws/ws.sum()
def Ibit(s):                                                      # BPSK-AWGN mutual information, LLR ~ N(2s,4s)
    s=np.maximum(np.asarray(s,float),1e-9)[...,None]; L=2*s+2*np.sqrt(s)*xs; return 1-np.sum(ws*np.logaddexp(0,-L),-1)/np.log(2)
BETAS={'0':0.0,'1/3':1/3,'1/16':1/16,'pi':np.pi%1}
def main(nch=1000,seed=2112040):
    rng=np.random.default_rng(seed); g_db=np.arange(0,31,2.0); T={k:tx(b) for k,b in BETAS.items()}
    ber={k:np.zeros(len(g_db)) for k in BETAS}; Il={k:np.zeros((nch,len(g_db))) for k in BETAS}; Im={k:np.zeros((nch,len(g_db))) for k in BETAS}
    for c in range(nch):
        H=chan(rng); d=((rng.integers(0,2,M)*2-1)+1j*(rng.integers(0,2,M)*2-1))/np.sqrt(2); w=(rng.normal(size=N)+1j*rng.normal(size=N))/np.sqrt(2)
        for k in BETAS:
            G=H@T[k]; GG=G.conj().T@G; col=np.real(np.diag(GG)); lamb,V=np.linalg.eigh(GG); Gd=G@d; Vh=V.conj().T
            for i,g in enumerate(g_db):
                n0=10**(-g/10); inv=(V/(lamb+n0))@Vh; dh=inv@(G.conj().T@(Gd+np.sqrt(n0)*w))
                e=np.real(np.diag(inv))*n0; mu=1-e; dh=dh/mu                                   # unbiased
                ber[k][i]+=(np.sum(np.sign(dh.real)!=np.sign(d.real))+np.sum(np.sign(dh.imag)!=np.sign(d.imag)))/(2*M)
                Il[k][c,i]=2*np.mean(Ibit(1/e-1)); Im[k][c,i]=2*np.mean(Ibit(col/n0))
    out={'g_db':g_db}
    for k in BETAS: out[k]=dict(ber=ber[k]/nch,Il=Il[k],Im=Im[k])
    return out
def cross(x,y,t):                                                 # first crossing of y (monotone) through t, linear interp
    for i in range(1,len(x)):
        if (y[i-1]-t)*(y[i]-t)<=0 and y[i]!=y[i-1]: return x[i-1]+(t-y[i-1])*(x[i]-x[i-1])/(y[i]-y[i-1])
    return np.nan
def papr(nb=20000,seed=7):
    rng=np.random.default_rng(seed); res={}
    for k,b in BETAS.items():
        Tm=tx(b); d=((rng.integers(0,2,(nb,M))*2-1)+1j*(rng.integers(0,2,(nb,M))*2-1))/np.sqrt(2); s=d@Tm.T
        S=np.fft.fft(s,axis=1); Z=np.zeros((nb,4*N),complex); Z[:,:N//2]=S[:,:N//2]; Z[:,-N//2:]=S[:,N//2:]; so=np.fft.ifft(Z,axis=1)*4
        pw=np.abs(so)**2; pr=pw.max(1)/pw.mean(1); res[k]=10*np.log10(np.quantile(pr,1-1e-3))
    return res
if __name__=='__main__':
    t0=time.time(); o=main(int(sys.argv[1]) if len(sys.argv)>1 else 400); g=o['g_db']; pp=papr()
    print('PAPR@1e-3 dB:',{k:round(v,2) for k,v in pp.items()},' (paper: 7.68 / 8.56 / 10.30 / 11.01)')
    print('uncoded BER, Es/N0 at 1e-3:',{k:round(float(cross(g,np.log10(o[k]['ber']+1e-12),-3)),2) for k in BETAS},' (paper gains vs beta=0: 2.8 / 4.0 / 4.4 dB)')
    print('BER at 20 dB:',{k:float('%.2e'%o[k]['ber'][10]) for k in BETAS})
    for R in (1/3,1/2,3/4,5/6):
        row=[]
        for k in BETAS:
            el=cross(g,o[k]['Il'].mean(0),2*R); em=cross(g,o[k]['Im'].mean(0),2*R)
            ol=cross(g,np.log10((o[k]['Il']<2*R).mean(0)+1e-9),-1); row.append(f"{k}: erg {el:.2f}/{em:.2f} out10% {ol:.2f} | +PAPR {el+pp[k]:.2f}")
        print(f"R={R:.2f} QPSK, required Es/N0 dB (one-shot LMMSE / ideal cancellation; 10% block outage one-shot; ergodic one-shot + PAPR): "+"  ".join(row))
    print(f"[{time.time()-t0:.0f}s]")
