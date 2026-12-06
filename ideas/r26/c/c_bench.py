#!/usr/bin/env python3
"""第 26 轮 runner c：丙类三线拆台测试台（c1 CP 不够 / c2 PRB 捆绑 / c3 梳状导频混叠）。
编码 FER，R=1/2 LDPC(n=4096)，16-QAM，N=256，接收 2 天线，各臂配对（同一批信道、噪声、数据）。
接收机不读真 sigma2 / 真数据 / 真信道；只有 U（白送表里的量）和 D（真数据诊断）例外。
随机数：每帧 SeedSequence([seed, frame]) 派生 信道 / 数据 / 噪声 三条独立流，臂与开关不改变抽样次序。
"""
import os, sys, json, time, argparse
import numpy as np
np.seterr(all='ignore')   # macOS Accelerate 的 matmul 会报虚假的浮点警告
from numba import njit
from multiprocessing import get_context

N = 256; NR = 2; NSD = 4; NB = 4096; M_ROWS = 2048
HERE = os.path.dirname(os.path.abspath(__file__))
KK = np.arange(N)

# ---------------- LDPC ----------------
def build_ldpc(seed=20261206):
    rng = np.random.default_rng(seed)
    n, m, dv, dc = NB, M_ROWS, 3, 6
    while True:
        rows = rng.permutation(np.repeat(np.arange(n), dv)).reshape(m, dc)
        for _ in range(200):
            bad = [i for i in range(m) if len(set(rows[i])) < dc]
            if not bad: break
            for i in bad:
                j = int(np.argmax([np.sum(rows[i] == v) > 1 for v in rows[i]]))
                i2, j2 = rng.integers(m), rng.integers(dc)
                rows[i, j], rows[i2, j2] = rows[i2, j2], rows[i, j]
        if not [i for i in range(m) if len(set(rows[i])) < dc]: break
    H = np.zeros((m, n), np.uint8)
    for i in range(m): H[i, rows[i]] = 1
    Hp = np.packbits(H, axis=1); piv = []; r = 0
    for c in range(n):
        col = (Hp[:, c >> 3] >> (7 - (c & 7))) & 1
        cand = np.nonzero(col[r:])[0]
        if cand.size == 0: continue
        p = r + cand[0]
        if p != r: Hp[[r, p]] = Hp[[p, r]]; col[[r, p]] = col[[p, r]]
        idx = np.nonzero(col)[0]; idx = idx[idx != r]
        Hp[idx] ^= Hp[r]
        piv.append(c); r += 1
        if r == m: break
    piv = np.array(piv); free = np.setdiff1d(np.arange(n), piv)
    Hr = np.unpackbits(Hp[:r], axis=1)[:, :n]
    P = Hr[:, free].astype(np.float32)
    return rows.astype(np.int64), piv, free, P, H

def encode(u, L):
    c = np.zeros(NB, np.uint8); c[L['free']] = u
    c[L['piv']] = (L['P'] @ u.astype(np.float32)).astype(np.int64) & 1
    return c

@njit(cache=True)
def ldpc_dec(llr, rows, maxit, alpha):
    m, dc = rows.shape
    c2v = np.zeros((m, dc)); tot = llr.copy(); tmp = np.zeros(dc)
    conv = False
    for it in range(maxit):
        for i in range(m):
            min1 = 1e30; min2 = 1e30; idx = -1; sgn = 1.0
            for j in range(dc):
                v = tot[rows[i, j]] - c2v[i, j]; tmp[j] = v; a = abs(v)
                if v < 0: sgn = -sgn
                if a < min1: min2 = min1; min1 = a; idx = j
                elif a < min2: min2 = a
            for j in range(dc):
                mag = min2 if j == idx else min1
                s = sgn if tmp[j] >= 0 else -sgn
                nv = alpha * s * mag
                tot[rows[i, j]] = tmp[j] + nv; c2v[i, j] = nv
        ok = True
        for i in range(m):
            par = 0
            for j in range(dc):
                if tot[rows[i, j]] < 0: par ^= 1
            if par: ok = False; break
        if ok: conv = True; break
    return tot, conv

# ---------------- 16-QAM ----------------
LV = np.array([-3., -1., 1., 3.]); S10 = np.sqrt(10.)
def mod16(b):
    b = b.reshape(-1, 4).astype(np.int64)
    pam = lambda b0, b1: np.where(b0 == 0, np.where(b1 == 0, -3., -1.), np.where(b1 == 1, 1., 3.))
    return (pam(b[:, 0], b[:, 1]) + 1j * pam(b[:, 2], b[:, 3])) / S10
def _lse(a, b):
    mx = np.maximum(a, b); return mx + np.log1p(np.exp(-np.abs(a - b)))
def demod16(z, nv):
    out = np.empty((z.size, 4)); zz = z.ravel(); vd = np.broadcast_to(nv, z.shape).ravel() * 5.0
    for d, r in enumerate((zz.real * S10, zz.imag * S10)):
        m = -(r[:, None] - LV[None, :]) ** 2 / (2 * vd[:, None])
        out[:, 2 * d] = _lse(m[:, 0], m[:, 1]) - _lse(m[:, 2], m[:, 3])
        out[:, 2 * d + 1] = _lse(m[:, 0], m[:, 3]) - _lse(m[:, 1], m[:, 2])
    return out.ravel()
def soft16(L):
    p = 1 / (1 + np.exp(-np.clip(L, -30, 30))); p = p.reshape(-1, 4)
    mu = []; var = 0
    for d in range(2):
        p0, p1 = p[:, 2 * d], p[:, 2 * d + 1]
        m = p0 * (-3 * p1 - (1 - p1)) + (1 - p0) * ((1 - p1) + 3 * p1)
        e2 = 9 * p1 + (1 - p1); mu.append(m); var = var + (e2 - m * m)
    return (mu[0] + 1j * mu[1]) / S10, var / 10.0

def detect(Y, H, nv, L, c):
    """Y[NR,NSD,N]，H[NR,N]。返回 (帧错, 收敛, 软符号均值[NSD,N], 方差[NSD,N])"""
    den = np.sum(np.abs(H) ** 2, 0) + 1e-12
    z = np.sum(np.conj(H)[:, None, :] * Y, 0) / den
    Lb = demod16(z, np.broadcast_to(nv / den, z.shape))
    Lc = np.empty(NB); Lc[L['perm']] = Lb
    tot, conv = ldpc_dec(np.clip(Lc, -50, 50), L['rows'], 30, 0.8)
    err = bool(np.any((tot < 0).astype(np.uint8) != c))
    xb, xv = soft16(tot[L['perm']])
    return err, conv, xb.reshape(NSD, N), xv.reshape(NSD, N)

def nv_resid(Y, H, xb, xv, nv0):
    r = np.mean(np.abs(Y - H[:, None, :] * xb[None]) ** 2) - np.mean(np.abs(H[:, None, :]) ** 2 * xv[None])
    return float(max(r, 0.1 * nv0))

def da_est(F, Yst, Xst, reg):
    """加权最小二乘：Yst[NR,S,n]，Xst[S,n]（软符号或导频，空 RE 为 0），F[n,L]，reg[L] 对角正则。返回 g[NR,L]"""
    w = np.sum(np.abs(Xst) ** 2, 0)
    A = (F.conj().T * w) @ F + np.diag(reg)
    b = F.conj().T @ np.sum(np.conj(Xst)[None] * Yst, 1).T          # [L,NR]
    return np.linalg.solve(A, b).T

def frame_rngs(seed, f):
    ss = np.random.SeedSequence([seed, f]).spawn(3)
    return [np.random.default_rng(s) for s in ss]
def cn(rng, shape): return (rng.standard_normal(shape) + 1j * rng.standard_normal(shape)) / np.sqrt(2)
def qpsk(rng, n): return ((1 - 2 * rng.integers(0, 2, n)) + 1j * (1 - 2 * rng.integers(0, 2, n))) / np.sqrt(2)
def gen_data(rng, L):
    u = rng.integers(0, 2, L['free'].size).astype(np.uint8); c = encode(u, L)
    return c, mod16(c[L['perm']]).reshape(NSD, N)
def FL(Lw, idx=None):
    k = KK if idx is None else idx
    return np.exp(-2j * np.pi * np.outer(k, np.arange(Lw)) / N)

def turbo(Ypil, Xpil, Yd, est, L, c, nv0, rounds, canc=None, truth=None):
    """通用 R3 环。est(Yp, Yd, xb)->H[NR,N]；canc(H 的附带信息, xb)->(Ypil', Yd')。返回 (err0, err_final)"""
    Yp, Y = (Ypil, Yd) if canc is None else canc(None, None)
    H = est(Yp, Y, None)
    if canc is not None:
        Yp, Y = canc(H, None); H = est(Yp, Y, None)
    nv = nv0
    e, conv, xb, xv = detect(Y, H, nv, L, c); e0 = e
    for _ in range(rounds):
        if conv and truth is None: break
        if truth is not None: xb, xv = truth, np.zeros((NSD, N))
        if canc is not None: Yp, Y = canc(H, xb)
        H = est(Yp, Y, xb)
        if canc is not None: Yp, Y = canc(H, xb); H = est(Yp, Y, xb)
        nv = nv_resid(Y, H, xb, xv, nv0)
        e, conv, xb, xv = detect(Y, H, nv, L, c)
        if truth is not None: break
    return e0, e

# ================= c1：CP 不够 =================
def c1_frame(f, cfg, L):
    rc, rd, rn = frame_rngs(cfg['seed'], f); p = cfg['params']
    Lh, tau, Ncp = 64, cfg.get('tau', 13.5), 18
    pdp = np.exp(-np.arange(Lh) / tau); pdp /= pdp.sum()
    h = cn(rc, (NR, Lh)) * np.sqrt(pdp)
    c, Xd = gen_data(rd, L)
    Xprev = qpsk(rd, N); Xp = np.zeros(N, complex); Xp[0::2] = qpsk(rd, N // 2)
    X = np.vstack([Xprev, Xp, Xd])                     # [6,N]
    W = cn(rn, (NR, 5, N))
    Lw = p['Lw']; F = FL(Lw); odd = KK[1::2]
    def rxwin(Xs, hh, ncp):
        x = np.fft.ifft(Xs, axis=1) * np.sqrt(N); nb = N + ncp
        st = np.concatenate([np.concatenate([xs[-ncp:], xs]) for xs in x])
        out = np.empty((hh.shape[0], Xs.shape[0] - 1, N), complex)
        for r in range(hh.shape[0]):
            y = np.convolve(st, hh[r])
            for s in range(1, Xs.shape[0]):
                out[r, s - 1] = np.fft.fft(y[s * nb + ncp: s * nb + ncp + N]) / np.sqrt(N)
        return out
    def cyc(Xs, hh): return np.fft.fft(hh, N, axis=1)[:, None, :] * Xs[None, 1:, :]
    R18 = rxwin(X, h, Ncp); R64 = rxwin(X, h, 64); Etrue = R18 - cyc(X, h)
    res = np.zeros((len(cfg['snrs']), len(ARMS['c1'])), bool)
    for si, snr in enumerate(cfg['snrs']):
        sig = 10 ** (-snr / 20)
        def run(Rx, cancel, truth=None, rounds=cfg['rounds'], ncp=Ncp):
            Yall = Rx + sig * W
            nv0 = float(np.mean(np.abs(Yall[:, 0][:, odd]) ** 2))   # 空梳齿上的盲噪声估计
            def est(Yp, Yd, xb):
                Xst = Xp[None] if xb is None else np.vstack([Xp[None], xb])
                Yst = Yp[:, None] if xb is None else np.concatenate([Yp[:, None], Yd], 1)
                g = da_est(F, Yst, Xst, np.full(Lw, p['lam'] * nv0 * N / 2)); est.g = g
                return g @ F.T
            def canc(H, xb):
                if H is None or not cancel: return Yall[:, 0], Yall[:, 1:]
                Xs = np.vstack([np.zeros(N), Xp, np.zeros((NSD, N)) if xb is None else xb])
                E = rxwin(Xs, est.g, ncp) - cyc(Xs, est.g)
                Yc = Yall - E; return Yc[:, 0], Yc[:, 1:]
            return turbo(None, None, None, est, L, c, nv0, rounds, canc=canc, truth=truth)
        u0, u = run(R18 - Etrue, False)
        s0, s = run(R18, True)
        n0, n = run(R18, False)                       # 不做对消的 R3（只重估信道）
        c0, cc = run(R64, True, ncp=64)
        _, d = run(R18, True, truth=Xd)
        res[si] = [u, s, cc, d, s0, n, u0, c0]
    return res

# ================= c2：PRB 捆绑 =================
def c2_blocks(wide):
    return [KK] if wide else [KK[i:i + 24] for i in range(0, N, 24)]
def c2_eff(h, wide):
    Hf = np.fft.fft(h, N, axis=2)                      # [NR,NT,N]
    G = np.empty((NR, N), complex)
    for idx in c2_blocks(wide):
        Hb = Hf[:, :, idx]; R = np.einsum('rtk,rsk->ts', Hb.conj(), Hb)
        w = np.linalg.eigh(R)[1][:, -1]
        G[:, idx] = np.einsum('rtk,t->rk', Hb, w)
    return G
def c2_calib(cfg):
    rng = np.random.default_rng(777001); pdp = np.exp(-np.arange(18) / 4.0); pdp /= pdp.sum(); a = [0, 0]
    for _ in range(600):
        h = cn(rng, (NR, 4, 18)) * np.sqrt(pdp)
        for w in (0, 1): a[w] += np.mean(np.abs(c2_eff(h, w)) ** 2) / 600
    return a
def c2_frame(f, cfg, L):
    rc, rd, rn = frame_rngs(cfg['seed'], f); p = cfg['params']
    pdp = np.exp(-np.arange(18) / 4.0); pdp /= pdp.sum()
    h = cn(rc, (NR, 4, 18)) * np.sqrt(pdp)
    c, Xd = gen_data(rd, L)
    Xp = np.zeros(N, complex); Xp[0::2] = qpsk(rd, N // 2)
    W = cn(rn, (NR, 5, N)); odd = KK[1::2]
    pri = np.exp(-np.arange(18) / p['tau_a']); pri /= pri.sum()
    res = np.zeros((len(cfg['snrs']), len(ARMS['c2'])), bool)
    Gs = [c2_eff(h, w) / np.sqrt(cfg['calib'][w]) for w in (0, 1)]
    for si, snr in enumerate(cfg['snrs']):
        sig = 10 ** (-snr / 20); out = {}
        for w in (0, 1):
            G = Gs[w]; Yp = G * Xp[None] + sig * W[:, 0]; Yd = G[:, None, :] * Xd[None] + sig * W[:, 1:]
            nv0 = float(np.mean(np.abs(Yp[:, odd]) ** 2))
            def est(Yp_, Yd_, xb, G=G, nv0=nv0):
                H = np.empty((NR, N), complex)
                for idx in c2_blocks(w):
                    Fb = FL(18, idx)
                    Xst = Xp[None, idx] if xb is None else np.vstack([Xp[None, idx], xb[:, idx]])
                    Yst = Yp_[:, None, idx] if xb is None else np.concatenate([Yp_[:, None, idx], Yd_[:, :, idx]], 1)
                    H[:, idx] = da_est(Fb, Yst, Xst, p['kap'] * nv0 / pri) @ Fb.T
                return H
            out['s0', w], out['s', w] = turbo(Yp, Xp, Yd, est, L, c, nv0, cfg['rounds'], canc=lambda H, xb, Yp=Yp, Yd=Yd: (Yp, Yd))
            _, out['d', w] = turbo(Yp, Xp, Yd, est, L, c, nv0, cfg['rounds'], canc=lambda H, xb, Yp=Yp, Yd=Yd: (Yp, Yd), truth=Xd)
            out['u', w] = detect(Yd, G, nv0, L, c)[0]
        res[si] = [out['u', 0], out['s', 0], out['s', 1], out['d', 0], out['s0', 0], out['u', 1], out['s0', 1]]
    return res

# ================= c3：梳状导频混叠 =================
LW3 = 96
def c3_pilots(kind):
    if kind == 'comb8': return np.arange(0, N, 8)
    if kind == 'cop79': return np.array(sorted(set(range(0, N, 7)) | set(range(0, N, 9)))[:32])
    if kind == 'cop1516':
        s = sorted(set(range(0, N, 16)) | set(range(0, N, 15)) | {255}); assert len(s) == 32; return np.array(s)
C16 = (LV[:, None] + 1j * LV[None, :]).ravel() / S10
def c3_frame(f, cfg, L):
    rc, rd, rn = frame_rngs(cfg['seed'], f); p = cfg['params']
    uu = rc.random(95); gains = cn(rc, (NR, 4))
    pw = 10 ** (-np.array([0, 2, 4, 6]) / 10); pw /= pw.sum()
    dl = {0: np.concatenate([[0], 1 + np.argsort(uu)[:3]]), 1: np.concatenate([[0], 1 + np.argsort(uu[:31])[:3]])}
    c, Xd = gen_data(rd, L)
    pil = {k: c3_pilots(k) for k in ('comb8', cfg.get('sb', 'cop79'))}
    Xq = qpsk(rd, 32)
    W = cn(rn, (NR, 5, N)); Ffull = FL(LW3)
    res = np.zeros((len(cfg['snrs']), len(ARMS['c3'])), bool)
    def sparse_est(Yp, Xp, Yd, xb, nv):
        Xst = np.vstack([Xp[None], xb]); Yst = np.concatenate([Yp[:, None], Yd], 1)
        sw = float(np.sum(np.abs(Xst) ** 2))
        g = da_est(Ffull, Yst, Xst, np.full(LW3, 1e-3 * sw / N))
        E = np.sum(np.abs(g) ** 2, 0); thr = p['kap2'] * NR * nv / sw
        sup = np.argsort(E)[::-1][:p['K2']]; sup = np.sort(sup[E[sup] > thr])
        if sup.size == 0: sup = np.array([int(np.argmax(E))])
        Fs = Ffull[:, sup]; return da_est(Fs, Yst, Xst, np.full(sup.size, 1e-6 * sw / N)) @ Fs.T
    for si, snr in enumerate(cfg['snrs']):
        sig = 10 ** (-snr / 20); out = {}
        for w in (0, 1):
            hh = np.zeros((NR, LW3), complex); hh[:, dl[w]] = gains * np.sqrt(pw)
            Hf = np.fft.fft(hh, N, axis=1); Yd = Hf[:, None, :] * Xd[None] + sig * W[:, 1:]
            for kind in pil:
                if w == 1 and kind != 'comb8': continue
                pk = pil[kind]; Xp = np.zeros(N, complex); Xp[pk] = Xq
                Yp = Hf * Xp[None] + sig * W[:, 0]
                emp = np.setdiff1d(KK, pk); nv0 = float(np.mean(np.abs(Yp[:, emp]) ** 2))
                if kind == 'comb8' : out['u', w] = detect(Yd, Hf, nv0, L, c)[0]
                ls = Yp[:, pk] / Xq[None]
                def r3(H0, tag, truth=None):
                    def est(Yp_, Yd_, xb):
                        if xb is None: return H0
                        return sparse_est(Yp_, Xp, Yd_, xb, est.nv)
                    est.nv = nv0
                    return turbo(Yp, Xp, Yd, est, L, c, nv0, cfg['rounds'], canc=lambda H, xb: (Yp, Yd), truth=truth)
                if kind == 'comb8':
                    a = np.fft.ifft(ls, axis=1)                         # [NR,32] 混叠域
                    E = np.sum(np.abs(a) ** 2, 0); thr = p['kap'] * NR * nv0 / 32
                    bins = np.argsort(E)[::-1][:p['K']]; bins = bins[E[bins] > thr]
                    if bins.size == 0: bins = np.array([int(np.argmax(E))])
                    T = np.stack([np.stack([a[:, m][:, None] * np.exp(-2j * np.pi * KK * (m + 32 * b) / N)[None] for b in range(3)]) for m in bins])
                    Hn = T[:, 0].sum(0)
                    if w == 0: out['naive'] = detect(Yd, Hn, nv0, L, c)[0]
                    Hacc = T[0]
                    for i in range(1, bins.size): Hacc = (Hacc[:, None] + T[i][None, :]).reshape(-1, NR, N)
                    ns = p['nsm']; Ym = Yd[:, :ns]
                    den = np.sum(np.abs(Hacc) ** 2, 1) + 1e-12                       # [hyp,N]
                    z = np.einsum('hrk,rsk->hsk', Hacc.conj(), Ym) / den[:, None, :]
                    d2 = np.min(np.abs(z[..., None] - C16) ** 2, -1)
                    met = np.sum(d2 * den[:, None, :], (1, 2))
                    order = np.argsort(met)[:3]; best = None
                    for hi in order:
                        e, conv, xb, xv = detect(Yd, Hacc[hi], nv0, L, c)
                        if best is None: best = hi
                        if conv: best = hi; break
                    e0, e = r3(Hacc[best], 'sa')
                    out['sa0', w], out['sa', w] = e0, e
                    if w == 0: _, out['d'] = r3(Hacc[best], 'd', truth=Xd)
                else:
                    A = FL(LW3, pk); res_ = ls.copy(); sup = []
                    for _ in range(p['K']):
                        cr = np.sum(np.abs(A.conj().T @ res_.T) ** 2, 1) / 32
                        d = int(np.argmax(cr))
                        if cr[d] / 32 < p['kapb'] * NR * nv0 / 32 and sup: break
                        sup.append(d); As = A[:, sup]
                        gs = np.linalg.lstsq(As, ls.T, rcond=None)[0]; res_ = ls - (As @ gs).T
                    H0 = (FL(LW3)[:, sup] @ gs).T
                    out['sb0'], out['sb'] = r3(H0, 'sb')
        res[si] = [out['u', 0], out['sa', 0], out['sb'], out['sa', 1], out['d'], out['naive'], out['sa0', 0], out['sb0'], out['u', 1], out['sa0', 1]]
    return res

ARMS = {'c1': ['U', 'S', 'C', 'D', 'S_round0', 'S_noRISIC', 'U_round0', 'C_round0'],
        'c2': ['U', 'S', 'C', 'D', 'S_round0', 'U_C', 'C_round0'],
        'c3': ['U', 'Sa', 'Sb', 'C', 'D', 'naive', 'Sa_round0', 'Sb_round0', 'U_C', 'C_round0']}
FRAME = {'c1': c1_frame, 'c2': c2_frame, 'c3': c3_frame}
DEF = {'c1': dict(Lw=64, lam=0.02), 'c2': dict(tau_a=4.0, kap=1.0), 'c3': dict(kap=6.0, K=5, nsm=1, kap2=6.0, K2=8, kapb=6.0)}
_G = {}
def _job(args):
    setting, cfg, frames = args
    if 'L' not in _G:
        rows, piv, free, P, H = build_ldpc(); _G['L'] = dict(rows=rows, piv=piv, free=free, P=P, perm=np.random.default_rng(99).permutation(NB))
    return frames, [FRAME[setting](f, cfg, _G['L']) for f in frames]

def run(setting, cfg, nproc):
    fr = np.arange(cfg['frames']); chunks = [list(c) for c in np.array_split(fr, max(1, min(len(fr), nproc * 4)))]
    out = np.zeros((cfg['frames'], len(cfg['snrs']), len(ARMS[setting])), bool)
    if nproc <= 1: rs = [_job((setting, cfg, ch)) for ch in chunks]
    else:
        with get_context('fork').Pool(nproc) as pool: rs = pool.map(_job, [(setting, cfg, ch) for ch in chunks])
    for frs, r in rs:
        for f, x in zip(frs, r): out[f] = x
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--setting', required=True); ap.add_argument('--snrs', required=True)
    ap.add_argument('--frames', type=int, default=40); ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--rounds', type=int, default=4); ap.add_argument('--params', default='{}')
    ap.add_argument('--extra', default='{}'); ap.add_argument('--nproc', type=int, default=10); ap.add_argument('--out', default='')
    a = ap.parse_args()
    cfg = dict(seed=a.seed, frames=a.frames, rounds=a.rounds, snrs=[float(s) for s in a.snrs.split(',')],
               params={**DEF[a.setting], **json.loads(a.params)}, **json.loads(a.extra))
    if a.setting == 'c2': cfg['calib'] = [float(x) for x in c2_calib(cfg)]
    t0 = time.time(); _job((a.setting, cfg, []))           # 父进程先建码、编译
    out = run(a.setting, cfg, a.nproc); fer = out.mean(0)
    print('arms', ARMS[a.setting])
    for si, s in enumerate(cfg['snrs']): print(f'{s:5.1f}', ' '.join(f'{x:.3f}' for x in fer[si]))
    print(f'elapsed {time.time() - t0:.1f}s, cpu-h {(time.time() - t0) * a.nproc / 3600:.3f}')
    if a.out:
        json.dump({'_argv': sys.argv, '_config': {'setting': a.setting, 'N': N, 'NR': NR, 'NSD': NSD, 'n_ldpc': NB, **cfg, 'nproc': a.nproc},
                   'arms': ARMS[a.setting], 'snrs': cfg['snrs'], 'nframes': a.frames,
                   'nerr': out.sum(0).astype(int).tolist(), 'fer': fer.tolist(),
                   'err_bits': {arm: [''.join('1' if x else '0' for x in out[:, si, ai]) for si in range(len(cfg['snrs']))] for ai, arm in enumerate(ARMS[a.setting])},
                   'elapsed_s': time.time() - t0}, open(a.out, 'w'))
if __name__ == '__main__': main()
