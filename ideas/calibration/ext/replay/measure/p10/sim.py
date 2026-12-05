#!/usr/bin/env python3
"""Pool-10 measurement: Qian et al., "Block-Wise Index Modulation and Receiver Design for
High-Mobility OTFS Communications", IEEE TCOM 2023 (arXiv:2306.12042).

Channel follows the paper's eqs. (3)-(7): L paths, RC overall pulse (beta = 0.4), fractional delays,
Doppler nu_i = nu_max cos(theta_i), rectangular-pulse OTFS with a frame CP, white DD-domain noise.
Detectors share one Gaussian-approximation message-passing core (paper Sec. IV, damping 0.4,
convergence rho = 0.1, 10 iterations). Activity-pattern constraints (DeIM blocks, random IM pairs)
are handled by exact sum-product over the allowed patterns of each 4x4 subframe; for DeIM this is
the quantity the paper's layers 2-3 approximate. All schemes in one run share channel draws.
"""
import argparse
import json
import sys
import time
from itertools import combinations
from multiprocessing import Pool

import numpy as np

M, N = 64, 16
MN = M * N
DF, FC, C0 = 15e3, 4e9, 3e8
TS = 1 / (M * DF)
MB, NB = 4, 4                      # subframe size (delay x Doppler)
QPSK = np.array([1 + 1j, -1 + 1j, 1 - 1j, -1 - 1j]) / np.sqrt(2)   # Gray: b0 -> real sign, b1 -> imag sign
QPSK_BITS = np.array([[0, 0], [1, 0], [0, 1], [1, 1]])
BPSK = np.array([1.0 + 0j, -1.0 + 0j])
BPSK_BITS = np.array([[0], [1]])


def rc_pulse(t, beta):
    t = np.asarray(t, float)
    den = 1 - (2 * beta * t) ** 2
    sing = np.abs(den) < 1e-9
    val = np.sinc(t) * np.cos(np.pi * beta * t) / np.where(sing, 1, den)
    return np.where(sing, np.pi / 4 * np.sinc(1 / (2 * beta)), val)


def dd_channel(rng, v_kmh, n_path, lmax, beta, gpad, delay_model="uniform"):
    nu_max = v_kmh / 3.6 * FC / C0
    h = (rng.standard_normal(n_path) + 1j * rng.standard_normal(n_path)) / np.sqrt(2 * n_path)
    if delay_model == "uniform":                            # i.i.d. uniform on [0, lmax], in units of Ts
        tau = rng.uniform(0, lmax, n_path)
    else:                                                    # "strata": one path per equal sub-interval
        tau = (np.arange(n_path) + rng.uniform(0, 1, n_path)) * lmax / n_path
    nu = nu_max * np.cos(rng.uniform(-np.pi, np.pi, n_path))
    u = np.arange(MN)
    G = np.zeros((MN, MN), complex)
    for p in range(-gpad, int(np.ceil(lmax)) + gpad + 1):
        g = (h * rc_pulse(p - tau, beta))[None, :] * np.exp(2j * np.pi * np.outer((u - p) * TS, nu))
        G[u, (u - p) % MN] += g.sum(1)
    G4 = G.reshape(N, M, N, M)                               # time index u = n*M + m
    H4 = np.fft.ifft(np.fft.fft(G4, axis=0, norm="ortho"), axis=2, norm="ortho")
    return H4.reshape(MN, MN)                                # H = (F_N x I_M) G (F_N^H x I_M)


def sparsify(H, keep, zmax):
    A = np.abs(H) ** 2
    idx = np.argsort(-A, axis=1)[:, :zmax]
    As = np.take_along_axis(A, idx, 1)
    tot = A.sum(1)
    nkeep = (np.cumsum(As, 1) / tot[:, None] < keep).sum(1) + 1
    mask = np.arange(zmax)[None, :] < nkeep[:, None]
    rows = np.broadcast_to(np.arange(MN)[:, None], idx.shape)[mask]
    cols = idx[mask]
    resid = tot - np.where(mask, As, 0).sum(1)
    return rows, cols, H[rows, cols], resid


# ---------------------------------------------------------------- frame layout
def tile_vars():
    """(J, 16) variable indices c = l + k*M of each 4x4 subframe; within a tile, position = lh*NB + kh."""
    out = []
    for kp in range(N // NB):
        for lp in range(M // MB):
            out.append([(lp * MB + lh) + (kp * NB + kh) * M for lh in range(MB) for kh in range(NB)])
    return np.array(out)


TILES = tile_vars()


def deim_patterns(khat):
    pats = []
    for comb in combinations(range(MB), khat):
        p = np.zeros(MB * NB, bool)
        for lh in comb:
            p[lh * NB:(lh + 1) * NB] = True
        pats.append(p)
    n_idx = int(np.floor(np.log2(len(pats))))
    return np.array(pats[:2 ** n_idx]), n_idx


def randim_patterns(n_act):
    pats = []
    for comb in combinations(range(MB * NB), n_act):
        p = np.zeros(MB * NB, bool)
        p[list(comb)] = True
        pats.append(p)
    n_idx = int(np.floor(np.log2(len(pats))))
    return np.array(pats[:2 ** n_idx]), n_idx


def randim_balanced_patterns():
    """64 pairs (i, i+d mod 16), d = 1..4: every tile position appears in exactly 8 patterns."""
    pats = []
    for d in range(1, 5):
        for i in range(MB * NB):
            p = np.zeros(MB * NB, bool)
            p[[i, (i + d) % (MB * NB)]] = True
            pats.append(p)
    return np.array(pats), 6


FIXED_PATTERNS = {   # structured-zero steelmen: which of the 16 tile positions carry data
    "rows01+2": np.array([1] * 8 + [1, 0, 1, 0] + [0] * 4, bool),
    "spread10": np.array([1, 1, 1, 0, 0, 1, 0, 1, 1, 0, 1, 0, 0, 1, 1, 1], bool),
}
assert all(p.sum() == 10 for p in FIXED_PATTERNS.values())


class Scheme:
    """kind: 'full' (all bins active), 'fixed' (known active pattern), 'pattern' (index-modulated pattern)."""

    def __init__(self, name, kind, const, const_bits, pats=None, n_idx=0, fixed=None, prior="exact"):
        """prior (pattern kind only): 'exact' = sum-product over the allowed patterns of a tile;
        'count' = only the number of active bins per tile is enforced (leave-one-out DP)."""
        self.name, self.kind, self.S, self.Sbits, self.prior = name, kind, const, const_bits, prior
        self.pats, self.n_idx, self.fixed = pats, n_idx, fixed
        if kind == "full":
            self.n_act = MB * NB
        elif kind == "fixed":
            self.n_act = int(fixed.sum())
        else:
            self.n_act = int(pats[0].sum())
        self.bits_per_tile = n_idx + self.n_act * const_bits.shape[1]

    def modulate(self, rng, amp):
        J = len(TILES)
        x = np.zeros(MN, complex)
        bits = np.zeros((J, self.bits_per_tile), np.int8)
        act = np.zeros((J, MB * NB), bool)
        if self.kind == "pattern":
            pidx = rng.integers(0, len(self.pats), J)
            act[:] = self.pats[pidx]
            bits[:, :self.n_idx] = (pidx[:, None] >> np.arange(self.n_idx)[::-1]) & 1
        elif self.kind == "fixed":
            act[:] = self.fixed
        else:
            act[:] = True
        sidx = rng.integers(0, len(self.S), (J, self.n_act))
        bits[:, self.n_idx:] = self.Sbits[sidx].reshape(J, -1)
        vals = np.zeros((J, MB * NB), complex)
        vals[act] = (amp * self.S[sidx]).ravel()
        x[TILES.ravel()] = vals.ravel()
        return x, bits

    def alphabet(self, amp):
        return np.concatenate([amp * self.S, [0]]) if self.kind == "pattern" else amp * self.S

    def var_mask(self):
        m = np.zeros(MN, bool)
        if self.kind == "fixed":
            m[TILES[:, self.fixed].ravel()] = True
        else:
            m[:] = True
        return m


def activity_obs(Lobs, nS, state, damp):
    """Per-bin P(active) from the observations alone (damped across iterations), as log-probabilities."""
    Lt = Lobs[TILES]                                         # (J, 16, nS+1); last column is the zero symbol
    lq1 = np.logaddexp.reduce(Lt[..., :nS], axis=-1) - np.log(nS)
    lq0 = Lt[..., nS]
    q1 = 1 / (1 + np.exp(np.clip(lq0 - lq1, -60, 60)))
    if state.get("q1") is not None:
        q1 = damp * q1 + (1 - damp) * state["q1"]
    state["q1"] = q1
    return q1


def to_symbol_prior(lu1, lu0, nS, Lobs):
    prior = np.empty(TILES.shape + (nS + 1,))
    prior[..., :nS] = (lu1 - np.log(nS))[..., None]
    prior[..., nS] = lu0
    out = np.full_like(Lobs, -np.log(Lobs.shape[1]))
    out[TILES.ravel()] = prior.reshape(-1, Lobs.shape[1])
    return out


def count_prior(Lobs, n_act, nS, state, damp):
    """Extrinsic activity prior from 'exactly n_act active bins per tile' (constraint node over 16 bins)."""
    q = activity_obs(Lobs, nS, state, damp)                  # (J, 16)
    Jt, P = q.shape
    D = n_act + 1                                            # polynomial coefficients 0..n_act
    pre = np.zeros((Jt, P + 1, D)); pre[:, 0, 0] = 1
    suf = np.zeros((Jt, P + 1, D)); suf[:, P, 0] = 1
    for i in range(P):
        pre[:, i + 1] = pre[:, i] * (1 - q[:, i:i + 1])
        pre[:, i + 1, 1:] += pre[:, i, :-1] * q[:, i:i + 1]
    for i in range(P - 1, -1, -1):
        suf[:, i] = suf[:, i + 1] * (1 - q[:, i:i + 1])
        suf[:, i, 1:] += suf[:, i + 1, :-1] * q[:, i:i + 1]
    a, b = pre[:, :P], suf[:, 1:]                            # leave-one-out factors for bin i
    c_nm1 = sum(a[..., k] * b[..., n_act - 1 - k] for k in range(n_act))
    c_n = sum(a[..., k] * b[..., n_act - k] for k in range(n_act + 1))
    return to_symbol_prior(np.log(np.maximum(c_nm1, 1e-300)), np.log(np.maximum(c_n, 1e-300)), nS, Lobs)


def pattern_prior(Lobs, pats, nS, state, damp):
    """Exact sum-product over allowed activity patterns of each tile (layers 2-3)."""
    q1 = activity_obs(Lobs, nS, state, damp)
    lq1, lq0 = np.log(np.maximum(q1, 1e-300)), np.log(np.maximum(1 - q1, 1e-300))
    w = lq1 @ pats.T.astype(float) + lq0 @ (~pats).T.astype(float)     # (J, P) pattern log-weights
    # extrinsic for position i: remove its own contribution
    w_minus_1 = w[:, :, None] - lq1[:, None, :]              # (J, P, 16)
    w_minus_0 = w[:, :, None] - lq0[:, None, :]
    big = -1e300
    lu1 = np.logaddexp.reduce(np.where(pats[None], w_minus_1, big), axis=1)
    lu0 = np.logaddexp.reduce(np.where(~pats[None], w_minus_0, big), axis=1)
    return to_symbol_prior(lu1, lu0, nS, Lobs)


def mp_detect(y, rows, cols, hv, n0row, A, var_mask, n_iter, damp, rho, sc=None):
    pats = sc.pats if (sc is not None and sc.kind == "pattern") else None
    keep = var_mask[cols]
    rows, cols, hv = rows[keep], cols[keep], hv[keep]
    Q = len(A)
    nS = Q - 1 if pats is not None else Q
    absA2 = np.abs(A) ** 2
    P = np.full((len(rows), Q), 1 / Q)
    logprior = np.full((MN, Q), -np.log(Q))
    state, best_eta, best_post = {}, -1.0, None
    h2 = np.abs(hv) ** 2
    for _ in range(n_iter):
        mean = P @ A
        var = np.maximum(P @ absA2 - np.abs(mean) ** 2, 0)
        hm = hv * mean
        mu_d = np.bincount(rows, hm.real, MN) + 1j * np.bincount(rows, hm.imag, MN)
        s_d = np.bincount(rows, h2 * var, MN)
        mu = mu_d[rows] - hm
        s = np.maximum(s_d[rows] - h2 * var + n0row[rows], 1e-12)
        ll = -np.abs((y[rows] - mu)[:, None] - hv[:, None] * A[None, :]) ** 2 / s[:, None]
        Lobs = np.stack([np.bincount(cols, ll[:, a], MN) for a in range(Q)], 1)
        if pats is not None:
            logprior = (pattern_prior(Lobs, pats, nS, state, damp) if sc.prior == "exact"
                        else count_prior(Lobs, sc.n_act, nS, state, damp))
        tot = Lobs + logprior
        ext = tot[cols] - ll
        ext -= ext.max(1, keepdims=True)
        Pn = np.exp(ext)
        Pn /= Pn.sum(1, keepdims=True)
        P = damp * Pn + (1 - damp) * P
        post = np.exp(tot - tot.max(1, keepdims=True))
        post /= post.sum(1, keepdims=True)
        eta = float(np.mean(post[var_mask].max(1) >= 1 - rho))
        if eta > best_eta:
            best_eta, best_post, best_lobs = eta, post, Lobs
        if eta == 1.0:
            break
    return best_post, best_lobs


def decide(scheme, post, Lobs):
    J = len(TILES)
    bits = np.zeros((J, scheme.bits_per_tile), np.int8)
    lt = Lobs[TILES]                                          # (J, 16, Q) observation-only log-likelihoods
    nS = len(scheme.S)
    if scheme.kind == "pattern":                              # legal-pattern decision without the pattern prior
        la = np.logaddexp.reduce(lt[..., :nS], axis=-1) - np.log(nS)
        l0 = lt[..., nS]
        score = la @ scheme.pats.T.astype(float) + l0 @ (~scheme.pats).T.astype(float)
        pidx = score.argmax(1)
        bits[:, :scheme.n_idx] = (pidx[:, None] >> np.arange(scheme.n_idx)[::-1]) & 1
        act = scheme.pats[pidx]
    elif scheme.kind == "fixed":
        act = np.broadcast_to(scheme.fixed, (J, MB * NB))
    else:
        act = np.ones((J, MB * NB), bool)
    sym = lt[..., :nS].argmax(-1)                             # (J, 16)
    sel = sym[act].reshape(J, scheme.n_act)
    bits[:, scheme.n_idx:] = scheme.Sbits[sel].reshape(J, -1)
    return bits


def make_schemes(names):
    pats1, n1 = deim_patterns(1)
    pr2, nr2 = randim_patterns(2)
    lib = {
        "deim_qpsk_k1": Scheme("deim_qpsk_k1", "pattern", QPSK, QPSK_BITS, pats1, n1),
        "conv_bpsk_full": Scheme("conv_bpsk_full", "full", BPSK, BPSK_BITS),
        "randim_qpsk_2of16": Scheme("randim_qpsk_2of16", "pattern", QPSK, QPSK_BITS, pr2, nr2),   # exact, 64 patterns
        "randim_lex_count": Scheme("randim_lex_count", "pattern", QPSK, QPSK_BITS, pr2, nr2, prior="count"),
        "randim_bal_count": Scheme("randim_bal_count", "pattern", QPSK, QPSK_BITS, *randim_balanced_patterns(),
                                   prior="count"),
    }
    for key, pat in FIXED_PATTERNS.items():
        lib[f"fixed_bpsk_{key}"] = Scheme(f"fixed_bpsk_{key}", "fixed", BPSK, BPSK_BITS, fixed=pat)
    q5 = np.array([1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 0], bool)
    lib["fixed_qpsk_5of16"] = Scheme("fixed_qpsk_5of16", "fixed", QPSK, QPSK_BITS, fixed=q5)        # spread
    q5c = np.array([1, 1, 1, 1, 1] + [0] * 11, bool)                                                # one delay row + 1
    lib["fixed_qpsk_5conc"] = Scheme("fixed_qpsk_5conc", "fixed", QPSK, QPSK_BITS, fixed=q5c)
    return [lib[n] for n in names]


def run_frame(args):
    seed, cfg = args
    rng = np.random.default_rng(seed)
    H = dd_channel(rng, cfg["v_kmh"], cfg["n_path"], cfg["lmax"], cfg["beta"], cfg["gpad"], cfg["delay_model"])
    rows, cols, hv, resid = sparsify(H, cfg["keep"], cfg["zmax"])
    schemes = make_schemes(cfg["schemes"])
    out = np.zeros((len(schemes), len(cfg["snr_db"])), np.int32)
    noise = (rng.standard_normal(MN) + 1j * rng.standard_normal(MN)) / np.sqrt(2)   # shared across schemes
    for si, sc in enumerate(schemes):
        amp = 1.0 if cfg["norm"] == "unit_symbol" else np.sqrt(MB * NB / sc.n_act)
        x, bits = sc.modulate(rng, amp)
        e_bin = amp ** 2 * sc.n_act / (MB * NB)
        for ki, snr in enumerate(cfg["snr_db"]):
            n0 = 10 ** (-snr / 10)
            y = H @ x + np.sqrt(n0) * noise
            post, lobs = mp_detect(y, rows, cols, hv, n0 + resid * e_bin, sc.alphabet(amp), sc.var_mask(),
                                   cfg["n_iter"], cfg["damp"], cfg["rho"], sc)
            out[si, ki] = int((decide(sc, post, lobs) != bits).sum())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--schemes", nargs="+", required=True)
    ap.add_argument("--snr_db", nargs="+", type=float, required=True)
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--norm", choices=["unit_symbol", "equal_frame"], required=True)
    ap.add_argument("--v_kmh", type=float, default=300)
    ap.add_argument("--n_path", type=int, default=4)
    ap.add_argument("--lmax", type=float, default=4.0)
    ap.add_argument("--beta", type=float, default=0.4)
    ap.add_argument("--delay_model", choices=["uniform", "strata"], default="uniform")
    ap.add_argument("--gpad", type=int, default=6)
    ap.add_argument("--keep", type=float, default=0.995)
    ap.add_argument("--zmax", type=int, default=256)
    ap.add_argument("--n_iter", type=int, default=10)
    ap.add_argument("--damp", type=float, default=0.4)
    ap.add_argument("--rho", type=float, default=0.1)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = {k: v for k, v in vars(a).items() if k not in ("out", "workers", "frames", "seed")}
    t0 = time.time()
    seeds = np.random.SeedSequence(a.seed).generate_state(a.frames).tolist()
    jobs = [(s, cfg) for s in seeds]
    if a.workers > 1:
        with Pool(a.workers) as pool:
            errs = pool.map(run_frame, jobs, chunksize=4)
    else:
        errs = [run_frame(j) for j in jobs]
    errs = np.stack(errs)                                    # (frames, schemes, snr)
    schemes = make_schemes(a.schemes)
    res = {
        "_argv": sys.argv, "_config": {**cfg, "frames": a.frames, "seed": a.seed, "workers": a.workers},
        "elapsed_s": round(time.time() - t0, 1),
        "bits_per_frame": {s.name: s.bits_per_tile * len(TILES) for s in schemes},
        "ber": {s.name: (errs[:, i, :].sum(0) / (s.bits_per_tile * len(TILES) * a.frames)).tolist()
                for i, s in enumerate(schemes)},
        "per_frame_errors": {s.name: errs[:, i, :].tolist() for i, s in enumerate(schemes)},
    }
    with open(a.out, "w") as f:
        json.dump(res, f)
    print(json.dumps({k: res[k] for k in ("elapsed_s", "ber")}))


if __name__ == "__main__":
    main()
