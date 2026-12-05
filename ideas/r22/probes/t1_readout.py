# readout for t1 per PRE_REG_t1_turbo.md: SNR at FER 10% (log-linear interpolation), gaps to G, paired bootstrap over frames (2000 resamples)
import json,sys,numpy as np
def snr10(ok,snrs):
    fer=np.maximum(1-ok.mean(1),1e-4); lf=np.log10(fer)
    for i in range(len(snrs)-1):
        if lf[i]>=-1>lf[i+1]: return snrs[i]+(lf[i]+1)/(lf[i]-lf[i+1])*(snrs[i+1]-snrs[i])
    return np.nan
for f in sys.argv[1:]:
    o=json.load(open(f)); s=np.array(o['_config']['SNRS']); ok={a:np.array(v,float) for a,v in o['ok'].items()}; nf=ok['G'].shape[1]
    print(f,'frames',nf,'wall %.0fs'%o['wall_s'])
    for a in ok: print('  FER %-2s'%a,' '.join('%.3f'%x for x in 1-ok[a].mean(1)))
    base={a:snr10(ok[a],s) for a in ok}; rng=np.random.default_rng(1); B=[]
    for b in range(2000):
        idx=rng.integers(0,nf,nf); B.append([snr10(ok[a][:,idx],s)-snr10(ok['G'][:,idx],s) for a in ('P','E0','E')])
    B=np.array(B)
    for k,a in enumerate(('P','E0','E')):
        print('  %-2s minus G at FER 10%%: %.2f dB  [%.2f, %.2f]  (nan share %.2f)'%(a,base[a]-base['G'],np.nanpercentile(B[:,k],2.5),np.nanpercentile(B[:,k],97.5),np.isnan(B[:,k]).mean()))
    print('  checks: G FER at top SNR %.3f ; min(E-G FER) %.3f'%(1-ok['G'][-1].mean(),(ok['G'].mean(1)-ok['E'].mean(1)).min()))
