You are a code auditor (read-only, <= 350 words, no flattery). Audit the simulation script below before it runs. Check exactly five things and answer each with OK or a concrete defect (line or expression, and what to change): (1) are the arms fair: same detector-decoder iteration count, same information; (2) any broken baseline; (3) any leak of true bits, true symbols or the true channel into arms P, E0, E (note: all-zero codeword with scrambler sgn and interleaver pi is intended; sgn is derived from the transmitted bits and is known to a real receiver as the scrambling sequence); (4) RNG pairing across arms and SNR points; (5) sign and normalisation conventions (LLR = log p0/p1, min-sum, extrinsic). If you claim a sign bug, give a 3-line numeric check. Base modules d2_li_jcd.py / d4_hom_mimo.py provide chan(), mstep(y,xb,M,s2)->(Hhat,var), bits (NC x NB table), XC (NT x NC constellation vectors), DATA / PIDX / PILf index sets; they are not shown.

=== PRE-REGISTRATION ===
# PRE_REG t1：带真实译码器的战场认证（runner f，第 22 轮，2026-12-04 写于运行前）

**问的是什么**：环内接上 LDPC 译码器以后，教科书接收机（逐资源粒子精确后验的 EM 加译码反馈，真实二阶统计）离真信道还有多远。这是第 21 轮和本轮两次记为"没有测"的那一项，也是 Sol 第 2 次指出的最容易被推翻的否决。

**它不是什么**：不是一个新方法的检验，不产生卡片。结果只进 `r22/teardown-f.md` 的题单行和健康读数。

## 设定（脚本 `probes/t1_turbo.py`，提交后不改）
- A：草稿 2 的设定（4×4、QPSK、128 子载波、TDL-C 200 ns、100 km/h、每链路 16 个导频），(3,6) 规则 LDPC，码长 13824。
- B：草稿 4 追加记录里唯一超过 1 dB 的那一格（2 层、2 根接收天线、64-QAM、4 个导频符号、TDL-C 300 ns、350 km/h），(3,20) 规则 LDPC，码长 5760，码率 0.85。
- 全零码字加随机扰码和随机比特交织；归一化最小和译码 25 次迭代；每个臂都是 5 轮"检测–译码"迭代。
- 臂：G 真信道；P 只用导频的信道；E0 不靠译码器的 EM 8 遍后再检测译码（译码器只在输出端）；E 带译码反馈的 EM（每轮用译码器外信息重算后验、重估信道）。
- 冒烟种子 991（本机，1 帧）；正式种子 A 用 2212061、B 用 2212062，每个信噪比 96 帧，同一帧上各臂配对。

## 读法（跑前写死）
- 量：各臂误帧率 10% 处的信噪比（相邻两点间按对数误帧率线性内插），与 G 的差；配对自助法（按帧重抽 2000 次）给 95% 区间。
- **认证为战场**：E 与 G 的差 ≥ 1.0 dB，且区间下界 ≥ 0.75 dB。
- **结案**：E 与 G 的差 ≤ 0.5 dB（点估计）。
- 两者之间：记"不足以认证"，不追加运行。
- 附读：E0 与 E 的差是"译码反馈值多少"；P 与 G 的差是"只用导频"的代价。这两项只报告，不作判据。
- 实现检查（任何一条不过，结果作废并写明）：最高信噪比点 G 的误帧率为 0；任何信噪比点上 E 的误帧率不低于 G 减 3 个百分点以上（低了说明有真值泄漏）；96 帧里 G 的误帧率随信噪比单调不增（允许 1 个点的 3 个百分点以内的反弹）。

## 我的预测（跑前）
- A：E 与 G 差 0.5–0.8 dB（0.6）；E0 与 G 差 0.9–1.2 dB。认证的概率 0.15，结案的概率 0.3。
- B：E 与 G 差 0.6–1.0 dB；认证的概率 0.25，结案的概率 0.2。

=== SCRIPT t1_turbo.py ===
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
else:
    os.environ['NRX']='2'; sys.argv=['x','350','6','13','1','0','x']; MODF='d4_hom_mimo.py'; DV,DC=3,20; SNRS=[20.0,21.0,22.0,23.0,24.0,25.0]
spec=importlib.util.spec_from_file_location('base',os.path.join(here,MODF)); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
NT,NR,I=m.NT,m.NR,m.NS*m.K; bits=m.bits; XC=m.XC; NB=bits.shape[1]; NC=bits.shape[0]; DATA=m.DATA; PIDX=m.PIDX; PILf=m.PILf
ND=len(DATA); N=ND*NB; MC=N*DV//DC; T=5; BPIT=25
_r=np.random.default_rng(777); _vn=np.repeat(np.arange(N),DV)[_r.permutation(N*DV)]
CIDX=_vn.reshape(MC,DC); EORD=np.argsort(_vn,kind='stable').reshape(N,DV); AR=np.arange(MC); KK=np.arange(DC)[None,:]
def decode(Lin):
    v2c=Lin[CIDX]; tot=Lin
    for it in range(BPIT):
        s=np.where(v2c<0,-1.0,1.0); a=np.abs(v2c); sp=np.prod(s,axis=1,keepdims=True)
        i1=np.argmin(a,axis=1); m1=a[AR,i1]; a[AR,i1]=np.inf; m2=a.min(axis=1)
        c2v=0.8*sp*s*np.where(KK==i1[:,None],m2[:,None],m1[:,None])
        tot=Lin+c2v.reshape(-1)[EORD].sum(1); hard=tot<0
        if not (hard[CIDX].sum(1)%2).any(): break
        v2c=tot[CIDX]-c2v
    return tot, (not (hard[CIDX].sum(1)%2).any()) and (not hard.any())
def estep_p(y,Hh,var,s2,La):
    n0=s2+var[DATA].sum(1)
    Yh=np.einsum('rli,lc->irc',Hh[:,:,DATA],XC)
    lp=-(np.abs(y[:,DATA].T[:,:,None]-Yh)**2).sum(1)/n0[:,None]-La@bits.T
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
            return m.mstep(y,xa,Ma,s2)
        def idd(Hh,var,update):
            La=np.zeros((ND,NB))
            for t in range(T):
                _,_,Lext=estep_p(y,Hh,var,s2,La)
                Lin=np.clip((sgn*Lext.reshape(-1))[pi],-30,30); tot,ok=decode(Lin)
                if ok: return 1
                e=np.empty(N); e[pi]=tot-Lin; La=np.clip((sgn*e).reshape(ND,NB),-15,15)
                if update: Hh,var=upd(Hh,var,La)
            return 0
        z=np.zeros((ND,NB)); o={}
        o['G']=idd(H,np.zeros((I,NT)),False)
        Hp,vp=m.mstep(y,xp,Mp,s2); o['P']=idd(Hp,vp,False)
        Hh,var=Hp,vp
        for it in range(3): Hh,var=upd(Hh,var,z)
        o['E']=idd(Hh,var,True)
        for it in range(5): Hh,var=upd(Hh,var,z)
        o['E0']=idd(Hh,var,False)
        out.append(o)
    return out
if __name__=='__main__':
    t0=time.time()
    with Pool(int(os.environ.get('NPROC','16'))) as pool: R=pool.map(frame,range(NF))
    res={'_argv':ARGV,'_config':dict(which=WHICH,base=MODF,NF=NF,seed=SEED,DV=DV,DC=DC,N=N,T=T,BPIT=BPIT,SNRS=SNRS,NT=NT,NR=NR,NB=NB),'ok':{a:[[r[si][a] for r in R] for si in range(len(SNRS))] for a in ('G','P','E0','E')}}
    for si,snr in enumerate(SNRS): print('snr %.1f  FER  '%snr+'  '.join('%s %.3f'%(a,1-np.mean(res['ok'][a][si])) for a in ('G','P','E0','E')),flush=True)
    res['wall_s']=time.time()-t0; json.dump(res,open(OUT,'w')); print('wall',res['wall_s'])
