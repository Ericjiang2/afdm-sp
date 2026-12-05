# D1 sanity probe: effective number of unknowns (KLT rank) of one interferer's space-time channel over a slot
# for a moving M-element ULA: joint (angle-Doppler coupled) model vs separable (per-antenna time basis) model.
import numpy as np
C0=299792458.0; FC=3.5e9; T_SYM=1/30e3+2.34e-6; N=14
th=np.linspace(0,2*np.pi,7200,endpoint=False)
def need(lam,tol_db):
    lam=np.sort(lam)[::-1]; tail=1-np.cumsum(lam)/lam.sum()
    return int(np.argmax(tail<10**(tol_db/10))+1)
for kmh in (120,350):
    fd=kmh/3.6*FC/C0
    for M in (2,4,8):
        for rel_deg in (0,45,90):               # angle between array axis and velocity
            a=np.exp(1j*np.pi*np.outer(np.cos(th-np.deg2rad(rel_deg)),np.arange(M)))     # [R,M]
            e=np.exp(2j*np.pi*fd*np.outer(np.cos(th),np.arange(N)*T_SYM))               # [R,N]
            X=(a[:,:,None]*e[:,None,:]).reshape(len(th),M*N)
            lam=np.linalg.eigvalsh(X.conj().T@X/len(th))
            lt=np.linalg.eigvalsh(e.conj().T@e/len(th))
            out=[]
            for tol in (-25,-35,-45):
                out.append((need(lam,tol), M*need(lt,tol)))
            print(f"{kmh} km/h M={M} axis-vel {rel_deg:2d} deg: joint/separable unknowns per interferer at -25/-35/-45 dB: "+", ".join(f"{j}/{s}" for j,s in out))
