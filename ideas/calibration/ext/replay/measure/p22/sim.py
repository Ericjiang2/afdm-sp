#!/usr/bin/env python3
"""Pool-22 measurement: Wen, Yuan, Liu, Li, "OTFS-SCMA: A Downlink NOMA Scheme for Massive Connectivity in
High Mobility Channels", IEEE TWC 2023 (arXiv:2301.00933).

Downlink: one superimposed SCMA frame x_sup (M=16 delay x N=8 Doppler, K x 1 codeword blocks along delay)
is received by each of J=6 users through its own channel (eq. (13), integer delays, fractional Doppler).
Receivers (paper Secs. III-IV):
  single   : cross-domain detector at each user (TD LMMSE <-> DD SCMA MPA, extrinsic exchange, Lmax iters)
  joint    : Sche. 1, TD extrinsics shared by belief consensus (Ic per cross-domain iteration)
  separate_post  : Sche. 2 as written: single-layer detection, then consensus (Ic iters) on the DD-domain a posteriori
                   mean/variance of x_sup, then one more MPA
  separate_prior : same, but the shared quantity is each user's last DD-domain MPA input (extrinsic from the TD
                   equaliser); same traffic, stronger fusion (steelman variant)
  central  : joint with exact product of all users' TD extrinsics (the consensus limit)
  fuse4, fuse3   : rivals (Sol-reviewed): local cross-domain detection; in the last 1 (fuse4, 10 consensus rounds) or
                   last 2 (fuse3, 5 + 5 rounds) of the same 5 iterations the users fuse their DD-domain MPA inputs
                   (mean + scalar variance); feedback to the TD equaliser excludes the user's own message
  yuan, yuan_local : rival adapted from Yuan et al., TWC 2018 (ref. [19]): Gaussian BP-EP on the DD-domain channel
                   graph with SCMA MPA, belief consensus on each user's measurement messages inside every iteration
                   (yuan) or no cooperation (yuan_local); no time-domain equaliser or cross-domain transform
BER is user j's own bits at user j, averaged over users. All receivers in one run share channel/noise draws.
"""
import argparse
import json
import sys
import time
from itertools import product
from multiprocessing import Pool

import numpy as np

from codebook_huang2022 import codebooks

M, N, K, J, Q = 16, 8, 4, 6, 4
MN = M * N
NB = MN // K                                   # codeword blocks per user per frame
CB = codebooks() / np.sqrt(6 / 4)              # (J, K, Q); scaled so E|x_sup|^2 = 1 per resource (paper Sec. III)
F_IND = np.abs(CB).sum(2) > 0                  # (J, K) user j occupies resource k
XI = [np.flatnonzero(F_IND[:, k]) for k in range(K)]          # users on resource k (d_c = 3)
ZETA = [np.flatnonzero(F_IND[j]) for j in range(J)]           # resources of user j (d_v = 2)
NEIGH = {1: [6, 2, 3], 2: [1, 3, 5], 3: [1, 2, 4], 4: [3, 5, 6], 5: [2, 4, 6], 6: [1, 4, 5]}   # paper S_j
COMBOS = np.array(list(product(range(Q), repeat=3)))          # (64, 3) codeword triples on a resource
BITS = np.array([[0, 0], [0, 1], [1, 0], [1, 1]])


def consensus_weights(kind):
    """Paper eq. (54): gamma_jg = 1 / max(|S_j|, |S_g|). 'maxdeg' reads |S| as the neighbour count (self weight 0);
    'metropolis' counts the node itself, i.e. 1 / (1 + max degree), the Metropolis weights of ref. [34]."""
    G = np.zeros((J, J))
    extra = 1 if kind == "metropolis" else 0
    for j, nb in NEIGH.items():
        for g in nb:
            G[j - 1, g - 1] = 1 / (max(len(NEIGH[j]), len(NEIGH[g])) + extra)
    G[np.diag_indices(J)] = 1 - G.sum(1)
    return G


def channel_T(rng, n_path, lmax, kmax):
    h = (rng.standard_normal(n_path) + 1j * rng.standard_normal(n_path)) / np.sqrt(2 * n_path)
    l = rng.integers(0, lmax + 1, n_path)
    nu = rng.uniform(-kmax, kmax, n_path)                      # k_i + kappa_i
    q = np.arange(MN)
    H = np.zeros((MN, MN), complex)
    for i in range(n_path):                                    # eq. (11): r[q] += h e^{j2pi nu (q-l)/MN} s[q-l]
        H[q, (q - l[i]) % MN] += h[i] * np.exp(2j * np.pi * nu[i] * (q - l[i]) / MN)
    return H


def dd_to_t(x):                                                # s = (F_N^H kron I_M) x, x = vec(X), X is M x N
    return np.fft.ifft(x.reshape(N, M), axis=0, norm="ortho").ravel()


def t_to_dd(s):
    return np.fft.fft(s.reshape(N, M), axis=0, norm="ortho").ravel()


def encode(idx):
    """idx (J, NB) codeword indices -> x_sup (MN,), blocks of K consecutive delay bins."""
    blocks = np.einsum("jkb->bk", CB[np.arange(J)[:, None], :, idx].transpose(0, 2, 1))  # (NB, K)
    X = blocks.reshape(N, M // K, K).reshape(N, M)             # column n holds M/K blocks
    return X.ravel()                                           # vec order: m + n*M


def blocks_of(x):
    return x.reshape(N, M // K, K).reshape(NB, K)


def mpa(y, s2, n_iter):
    """SCMA MPA per block. y (NB, K) observations of superimposed codewords, noise var s2.
    Returns user log-posteriors (J, NB, Q) and the posterior mean/var of x_sup (vec order), taken from each
    resource node's belief over its 64 codeword triples (users on one resource are strongly correlated a
    posteriori, so summing per-user marginal variances would overstate the variance)."""
    # likelihood per resource and codeword triple
    s2b = np.broadcast_to(np.asarray(s2, float), (NB, K))      # scalar or per-resource noise variance
    lik = []
    for k in range(K):
        u = XI[k]
        sup = CB[u[0], k, COMBOS[:, 0]] + CB[u[1], k, COMBOS[:, 1]] + CB[u[2], k, COMBOS[:, 2]]   # (64,)
        lik.append(-np.abs(y[:, k:k + 1] - sup[None]) ** 2 / s2b[:, k:k + 1])                     # (NB, 64)
    sups = []
    for k in range(K):
        u = XI[k]
        sups.append(CB[u[0], k, COMBOS[:, 0]] + CB[u[1], k, COMBOS[:, 1]] + CB[u[2], k, COMBOS[:, 2]])
    v2r = {(j, k): np.zeros((NB, Q)) for k in range(K) for j in XI[k]}
    r2v = {}
    for _ in range(n_iter):
        for k in range(K):
            u = XI[k]
            for a in range(3):
                others = [b for b in range(3) if b != a]
                t = lik[k] + v2r[(u[others[0]], k)][:, COMBOS[:, others[0]]] + v2r[(u[others[1]], k)][:, COMBOS[:, others[1]]]
                t = t.reshape(NB, Q, Q, Q)                     # COMBOS is product order: axis a+1 = user a's codeword
                tmax = t.max(axis=(1, 2, 3), keepdims=True)
                msg = np.log(np.maximum(np.exp(t - tmax).sum(axis=tuple(1 + b for b in others)), 1e-300)) + tmax.reshape(NB, 1)
                r2v[(u[a], k)] = msg - msg.max(1, keepdims=True)
        for j in range(J):
            k0, k1 = ZETA[j]
            v2r[(j, k0)] = r2v[(j, k1)] - np.logaddexp.reduce(r2v[(j, k1)], 1, keepdims=True)
            v2r[(j, k1)] = r2v[(j, k0)] - np.logaddexp.reduce(r2v[(j, k0)], 1, keepdims=True)
    post = np.stack([r2v[(j, ZETA[j][0])] + r2v[(j, ZETA[j][1])] for j in range(J)])
    mean = np.zeros((NB, K), complex)
    var = np.zeros((NB, K))
    for k in range(K):
        u = XI[k]
        b = lik[k] + sum(v2r[(u[a], k)][:, COMBOS[:, a]] for a in range(3))
        b = np.exp(b - b.max(1, keepdims=True))
        b /= b.sum(1, keepdims=True)
        mean[:, k] = b @ sups[k]
        var[:, k] = b @ np.abs(sups[k]) ** 2 - np.abs(mean[:, k]) ** 2
    return post - np.logaddexp.reduce(post, 2, keepdims=True), mean.ravel(), np.maximum(var.ravel(), 0)


def lmmse_ext(H, r, n0, ma, va):
    """TD LMMSE with prior N(ma, va I); returns per-element extrinsic mean/var."""
    A = va * (H @ H.conj().T) + n0 * np.eye(MN)
    W = va * np.linalg.solve(A, H).conj().T                    # va H^H A^{-1}   (A Hermitian)
    mp = ma + W @ (r - H @ ma)
    vp = np.maximum(va - va * np.real(np.einsum("ij,ji->i", W, H)), 1e-12)
    ve = 1 / np.maximum(1 / vp - 1 / va, 1e-12)
    me = ve * (mp / vp - ma / va)
    return me, ve


def own_weight(n_iter, gamma):
    """Weight of each user's own message inside its J x consensus value after n_iter rounds: J * (gamma^n)_jj."""
    return J * np.diag(np.linalg.matrix_power(gamma, n_iter))


def consensus(theta, n_iter, gamma):
    """theta (J, ..., 2) natural parameters; returns J * (consensus estimate of the average) = estimated product."""
    for _ in range(n_iter):
        theta = np.einsum("jg,g...->j...", gamma, theta)
    return J * theta


FUSE = {"fuse4": [0, 0, 0, 0, 10], "fuse3": [0, 0, 0, 5, 5]}   # consensus rounds per cross-domain iteration


def detect(Hs, rs, n0, es, cfg, mode):
    """Returns decided codeword indices at each user for its own codewords: (J, NB)."""
    Lmax, Iq, Ic = cfg["lmax_iter"], cfg["iq"], cfg["ic"]
    assert mode not in FUSE or len(FUSE[mode]) == Lmax
    ma = np.zeros((J, MN), complex)
    va = np.full(J, es)
    lpost = None
    xa_dd, v_dd = np.zeros((J, MN), complex), np.zeros(J)
    mp_dd, vp_dd = np.zeros((J, MN), complex), np.zeros((J, MN))
    for it in range(Lmax):
        me = np.zeros((J, MN), complex)
        ve = np.zeros((J, MN))
        for j in range(J):
            me[j], ve[j] = lmmse_ext(Hs[j], rs[j], n0, ma[j], va[j])
        if mode in ("joint", "central"):
            theta = np.stack([me / ve, (1 / ve).astype(complex)], -1)        # (J, MN, 2)
            if mode == "central":
                tot = theta.sum(0, keepdims=True).repeat(J, 0)
            else:
                tot = consensus(theta, Ic, consensus_weights(cfg["gamma"]))
            prec = np.maximum(tot[..., 1].real, 1e-12)
            me, ve = tot[..., 0] / prec, 1 / prec
        lp_all = np.zeros((J, J, NB, Q))
        for j in range(J):                                     # TD extrinsic -> DD (scalar variance, i.i.d. assumption)
            xa_dd[j], v_dd[j] = t_to_dd(me[j]), float(np.mean(ve[j]))
        obs_m, obs_v = xa_dd.copy(), v_dd.copy()
        w_own = np.ones(J)
        if mode in FUSE and FUSE[mode][it] > 0:
            w_own = own_weight(FUSE[mode][it], consensus_weights(cfg["gamma"]))                # fuse DD-domain MPA inputs across users
            theta = np.stack([xa_dd / v_dd[:, None], np.broadcast_to((1 / v_dd)[:, None], xa_dd.shape).astype(complex)], -1)
            tot = consensus(theta, FUSE[mode][it], consensus_weights(cfg["gamma"]))
            prec = np.maximum(tot[..., 1].real, 1e-12)
            obs_m, obs_v = tot[..., 0] / prec, np.mean(1 / prec, axis=1)
        for j in range(J):
            xa, v = xa_dd[j], v_dd[j]
            lp, mpost, vpost = mpa(blocks_of(obs_m[j]), obs_v[j], Iq)
            lp_all[j] = lp
            mp_dd[j], vp_dd[j] = mpost, np.maximum(vpost, 1e-6)
            vpost_s = max(float(np.mean(vpost)), 1e-12)
            prec_e = 1 / vpost_s - w_own[j] / v               # remove the user's own DD message at its fused weight
            if prec_e <= 1e-9:                                 # no extrinsic information: uninformative prior
                ma[j], va[j] = 0, es
            else:
                ve_dd = 1 / prec_e
                ma[j] = dd_to_t(ve_dd * (mpost / vpost_s - w_own[j] * xa / v))
                va[j] = ve_dd
        lpost = lp_all
    if mode in ("separate_prior", "separate_post"):
        if mode == "separate_prior":
            theta = np.stack([xa_dd / v_dd[:, None], np.broadcast_to((1 / v_dd)[:, None], xa_dd.shape).astype(complex)], -1)
        else:
            theta = np.stack([mp_dd / vp_dd, (1 / vp_dd).astype(complex)], -1)
        tot = consensus(theta, Ic, consensus_weights(cfg["gamma"]))
        prec = np.maximum(tot[..., 1].real, 1e-12)
        lpost = np.zeros((J, J, NB, Q))
        for j in range(J):
            lpost[j] = mpa(blocks_of(tot[j, :, 0] / prec[j]), float(np.mean(1 / prec[j])), Iq)[0]
    return np.stack([lpost[j, j].argmax(1) for j in range(J)])


D2T = np.stack([dd_to_t(e) for e in np.eye(MN)], 1)            # s = D2T x
T2D = D2T.conj().T


def dd_edges(H_T, keep):
    """Sparse DD-domain channel: per row, the largest entries holding a fraction `keep` of the row energy."""
    H = T2D @ H_T @ D2T
    A = np.abs(H) ** 2
    idx = np.argsort(-A, axis=1)
    As = np.take_along_axis(A, idx, 1)
    nkeep = (np.cumsum(As, 1) / As.sum(1, keepdims=True) < keep).sum(1) + 1
    mask = (np.arange(MN)[None, :] < nkeep[:, None]) & (As > 0)   # never keep structurally zero entries (keep=1.0)
    rows = np.broadcast_to(np.arange(MN)[:, None], idx.shape)[mask]
    cols = idx[mask]
    resid = A.sum(1) - np.where(mask, As, 0).sum(1)
    return rows, cols, H[rows, cols], resid


def detect_yuan(Hs, rs, n0, es, cfg, mode):
    """Gaussian BP-EP on the DD channel graph + SCMA MPA; belief consensus on measurement messages each iteration."""
    Lmax, Iq, Ic, damp = cfg["lmax_iter"], cfg["iq"], cfg["ic"], cfg["yuan_damp"]
    G = consensus_weights(cfg["gamma"])
    w_own = own_weight(Ic, G) if mode == "yuan" else np.ones(J)
    graphs = [dd_edges(H, cfg["yuan_keep"]) for H in Hs]
    ys = [t_to_dd(r) for r in rs]
    mvf = [np.zeros(len(g[0]), complex) for g in graphs]       # variable -> factor messages (mean, var) per edge
    vvf = [np.full(len(g[0]), es) for g in graphs]
    lp_all = np.zeros((J, J, NB, Q))
    for it in range(Lmax):
        eta, lam, z_e, w_e = np.zeros((J, MN), complex), np.zeros((J, MN)), [], []
        for j, (rows, cols, hv, resid) in enumerate(graphs):
            hm = hv * mvf[j]
            h2 = np.abs(hv) ** 2
            mu = np.bincount(rows, hm.real, MN) + 1j * np.bincount(rows, hm.imag, MN)
            sv = np.bincount(rows, h2 * vvf[j], MN) + n0 + resid * es
            z = (ys[j][rows] - (mu[rows] - hm)) / hv            # factor -> variable: Gaussian estimate of x_c
            w = h2 / np.maximum(sv[rows] - h2 * vvf[j], 1e-12)  # its precision
            eta[j] = np.bincount(cols, (w * z).real, MN) + 1j * np.bincount(cols, (w * z).imag, MN)
            lam[j] = np.bincount(cols, w, MN)
            z_e.append(z); w_e.append(w)
        if mode == "yuan":
            tot = consensus(np.stack([eta, lam.astype(complex)], -1), Ic, G)
            eta, lam = tot[..., 0], np.maximum(tot[..., 1].real, 1e-12)
        for j, (rows, cols, hv, resid) in enumerate(graphs):
            lam_j = np.maximum(lam[j], 1e-12)
            lp, mpost, vpost = mpa(blocks_of(eta[j] / lam_j), blocks_of(1 / lam_j).real, Iq)
            lp_all[j] = lp
            vpost = np.maximum(vpost, 1e-9)
            we = w_own[j] * w_e[j]                             # EP: remove the edge's own message at its consensus weight
            prec = 1 / vpost[cols] - we
            ok = prec > 1e-9
            m_new = np.where(ok, (mpost[cols] / vpost[cols] - we * z_e[j]) / np.where(ok, prec, 1), 0)
            v_new = np.where(ok, 1 / np.where(ok, prec, 1), es)
            mvf[j] = damp * m_new + (1 - damp) * mvf[j]
            vvf[j] = damp * v_new + (1 - damp) * vvf[j]
    return np.stack([lp_all[j, j].argmax(1) for j in range(J)])



def run_frame(args):
    seed, cfg = args
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, Q, (J, NB))
    s = dd_to_t(encode(idx))
    es = 1.0                                                                       # per-RE energy (prior variance)
    eb = es * MN / (J * NB * 2)                                                    # frame energy / frame bits
    Hs = [channel_T(rng, cfg["n_path"], cfg["l_max"], cfg["k_max"]) for _ in range(J)]
    noise = (rng.standard_normal((J, MN)) + 1j * rng.standard_normal((J, MN))) / np.sqrt(2)
    out = np.zeros((len(cfg["modes"]), len(cfg["ebn0_db"])), np.int32)
    for ki, ebn0 in enumerate(cfg["ebn0_db"]):
        n0 = (eb if cfg["noise_def"] == "eb" else es) / 10 ** (ebn0 / 10)       # "re": axis is per-resource SNR
        rs = [Hs[j] @ s + np.sqrt(n0) * noise[j] for j in range(J)]
        for mi, mode in enumerate(cfg["modes"]):
            dec = (detect_yuan if mode.startswith("yuan") else detect)(Hs, rs, n0, es, cfg, mode)
            out[mi, ki] = int((BITS[dec] != BITS[idx]).sum())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", nargs="+", required=True, choices=["single", "joint", "separate_post", "separate_prior", "central", "fuse4", "fuse3", "yuan", "yuan_local"])
    ap.add_argument("--ebn0_db", nargs="+", type=float, required=True)
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--n_path", type=int, default=4)
    ap.add_argument("--l_max", type=int, default=3)
    ap.add_argument("--k_max", type=float, default=6.0)
    ap.add_argument("--lmax_iter", type=int, default=5)
    ap.add_argument("--iq", type=int, default=10)
    ap.add_argument("--ic", type=int, default=2)
    ap.add_argument("--noise_def", choices=["eb", "re"], required=True)
    ap.add_argument("--gamma", choices=["maxdeg", "metropolis"], required=True)
    ap.add_argument("--yuan_damp", type=float, default=1.0)
    ap.add_argument("--yuan_keep", type=float, default=0.999)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = {k: v for k, v in vars(a).items() if k not in ("out", "workers", "frames", "seed")}
    t0 = time.time()
    seeds = np.random.SeedSequence(a.seed).generate_state(a.frames).tolist()
    jobs = [(s, cfg) for s in seeds]
    if a.workers > 1:
        with Pool(a.workers) as pool:
            errs = pool.map(run_frame, jobs, chunksize=8)
    else:
        errs = [run_frame(j) for j in jobs]
    errs = np.stack(errs)
    nbits = J * NB * 2
    res = {
        "_argv": sys.argv, "_config": {**cfg, "frames": a.frames, "seed": a.seed, "workers": a.workers},
        "elapsed_s": round(time.time() - t0, 1), "bits_per_frame": nbits,
        "ber": {m: (errs[:, i, :].sum(0) / (nbits * a.frames)).tolist() for i, m in enumerate(a.modes)},
        "per_frame_errors": {m: errs[:, i, :].tolist() for i, m in enumerate(a.modes)},
    }
    with open(a.out, "w") as f:
        json.dump(res, f)
    print(json.dumps({k: res[k] for k in ("elapsed_s", "ber")}))


if __name__ == "__main__":
    main()
