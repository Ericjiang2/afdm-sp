#!/opt/anaconda3/bin/python
"""
Cycle 7 Empirical Probe (arXiv:2602.08255v1, Wang & Shuowen Zhang, Feb 2026):
Optimal Transmit Beamforming for MIMO ISAC with Unknown Target and User Locations:
  (P1) max_{W >= 0, Tr(W) <= P}  Tr(A1 W)
       s.t.  sum_{k=1}^K p_k log2 det(I_{NU} + H_k W H_k^H / sigma_C^2) >= R_bar

Tests whether textbook Spectrahedron Spectral-Projected-Gradient (SPG-BB) + 1D bisection on beta
already solves (P1) to 1e-6 accuracy in milliseconds (making any fancy solver redundant vs textbook steelman!).
"""
import os
for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_k] = "1"

import time
import numpy as np
from scipy.linalg import eigh, cholesky, cho_solve

def make_wang26_instance(NT=10, NU=8, K=100, seed=42):
    rng = np.random.default_rng(seed)
    n_t = np.arange(NT) - 0.5 * (NT - 1)
    n_u = np.arange(NU) - 0.5 * (NU - 1)
    # Target PDF grid for A1 = integral Mdot^H Mdot p(theta) dtheta
    th_grid = np.linspace(-np.pi/2, np.pi/2, 200)
    p_t = np.exp(-0.5 * ((th_grid + 0.6) / np.sqrt(10.0**-2.5))**2)
    p_t /= np.sum(p_t)
    A1 = np.zeros((NT, NT), dtype=np.complex128)
    for th, wt in zip(th_grid, p_t):
        a = np.exp(-1j * np.pi * n_t * np.sin(th))
        adot = (-1j * np.pi * n_t * np.cos(th)) * a
        # Mdot = bdot a^H + b adot^H; ||b||^2=NR=12, b^H bdot = 0 (centered ULA!)
        # Mdot^H Mdot = ||bdot||^2 a a^H + NR adot adot^H
        NR = 12
        n_r = np.arange(NR) - 0.5 * (NR - 1)
        bdot_sq = np.sum((np.pi * n_r * np.cos(th))**2)
        A1 += wt * (bdot_sq * np.outer(a, a.conj()) + NR * np.outer(adot, adot.conj()))
    A1 = 0.5 * (A1 + A1.conj().T)
    A1 /= np.linalg.norm(A1, 2)  # scale to O(1) without changing argmax

    # User PMF over K angles
    th_u = np.linspace(-np.pi/2, np.pi/2, K)
    p_u = np.exp(-0.5 * ((th_u + 0.3) / np.sqrt(10.0**-2.5))**2)
    p_u /= np.sum(p_u)

    # Geometric LoS + Nsc=8 NLoS channels H (K, NU, NT)
    H = np.zeros((K, NU, NT), dtype=np.complex128)
    snr_lin = 10.0  # effective SNR scale (P / sigma_C^2 * beta_C)
    for k, th in enumerate(th_u):
        bu = np.exp(-1j * np.pi * n_u * np.sin(th)) / np.sqrt(NU)
        au = np.exp(-1j * np.pi * n_t * np.sin(th)) / np.sqrt(NT)
        H_los = np.outer(bu, au.conj())
        H_nlos = (rng.standard_normal((NU, NT)) + 1j * rng.standard_normal((NU, NT))) / np.sqrt(2.0 * NU * NT)
        H[k] = np.sqrt(snr_lin) * (np.sqrt(0.6) * H_los + np.sqrt(0.4) * H_nlos)
    return A1, H, p_u

def proj_spectrahedron(Z, P=1.0):
    """Exact Euclidean projection onto {W >= 0, Tr(W) <= P} via eigh + simplex projection."""
    Z = 0.5 * (Z + Z.conj().T)
    w, V = eigh(Z)
    w_pos = np.maximum(w, 0.0)
    if np.sum(w_pos) <= P:
        return (V * w_pos[None, :]) @ V.conj().T
    # Simplex projection on sorted descending w
    u = w[::-1]
    cssv = np.cumsum(u) - P
    ind = np.arange(1, len(u) + 1)
    cond = u - cssv / ind > 0
    rho = ind[cond][-1]
    theta = cssv[cond][-1] / float(rho)
    w_proj = np.maximum(w - theta, 0.0)
    return (V * w_proj[None, :]) @ V.conj().T

def eval_rate_and_grad(W, H, p_u):
    """Batched NumPy evaluation of R(W) and grad_W R(W) across all K=100 channels."""
    K, NU, NT = H.shape
    HW = np.matmul(H, W[None, :, :])                     # (K, NU, NT)
    M = np.eye(NU, dtype=np.complex128)[None, :, :] + np.matmul(HW, np.conj(np.swapaxes(H, -1, -2)))
    L = np.linalg.cholesky(M)                            # (K, NU, NU) batched Cholesky!
    logdets = 2.0 * np.sum(np.log(np.real(np.diagonal(L, axis1=-2, axis2=-1))), axis=-1) / np.log(2.0)
    R = float(np.dot(p_u, logdets))
    # Grad: (1/ln2) sum_k p_k H_k^H M_k^{-1} H_k
    Minv_H = np.linalg.solve(M, H)                       # (K, NU, NT)
    wH = (p_u / np.log(2.0))[:, None, None] * Minv_H
    G = np.einsum('kij,kil->jl', np.conj(H), wH, optimize=True)
    G = 0.5 * (G + G.conj().T)
    return R, G

def solve_spg_bb_fixed_beta(A1, H, p_u, beta, W_init=None, P=1.0, max_it=80, tol=1e-6):
    NT = A1.shape[0]
    W = (P / NT) * np.eye(NT, dtype=np.complex128) if W_init is None else W_init.copy()
    R, gR = eval_rate_and_grad(W, H, p_u)
    f = float(np.real(np.sum(A1 * W.T))) + beta * R
    g = A1 + beta * gR
    alpha = 1.0
    hist = [f]
    for it in range(1, max_it + 1):
        # Spectral projected gradient step
        Wn = proj_spectrahedron(W + alpha * g, P=P)
        dW = Wn - W
        gd = float(np.real(np.sum(g.conj() * dW)))
        if gd <= tol * max(abs(f), 1.0):
            W = Wn; break
        # Non-monotone Grippo-Lampariello-Lucidi Armijo backtracking
        f_ref = min(hist[-5:]) if False else max(hist[-5:])  # Wait: maximizing -> require >= min(last 5)
        f_ref = min(hist[-5:])
        step = 1.0
        for _ in range(12):
            Wt = W + step * dW
            Rt, gRt = eval_rate_and_grad(Wt, H, p_u)
            ft = float(np.real(np.sum(A1 * Wt.T))) + beta * Rt
            if ft >= f_ref + 1e-4 * step * gd:
                break
            step *= 0.5
        s = Wt - W
        gn = A1 + beta * gRt
        y = gn - g
        sy = -float(np.real(np.sum(s.conj() * y)))  # positive for concave maximization
        ss = float(np.real(np.sum(s.conj() * s)))
        alpha = np.clip(ss / max(sy, 1e-12), 1e-4, 1e4) if sy > 1e-12 else 1.0
        W, f, g, R = Wt, ft, gn, Rt
        hist.append(f)
    return W, float(np.real(np.sum(A1 * W.T))), R, it

def solve_p1_bisect_spg(A1, H, p_u, R_bar, P=1.0):
    t0 = time.perf_counter()
    # Sensing-only upper bound
    w1, V1 = eigh(A1)
    q1 = V1[:, -1]
    W_s = P * np.outer(q1, q1.conj())
    R_s, _ = eval_rate_and_grad(W_s, H, p_u)
    if R_s >= R_bar:
        return dict(time_ms=(time.perf_counter()-t0)*1e3, trA=float(w1[-1]*P), R=R_s, evals=1)
    # Comm-only max rate (large beta)
    W_c, _, R_max, it_c = solve_spg_bb_fixed_beta(A1, H, p_u, beta=1e4, P=P, max_it=40)
    if R_max < R_bar:
        return dict(infeasible=True, R_max=R_max)
    # Warm-started 1D bisection on log(beta)
    lo, hi = 1e-3, 1e3
    W_cur = W_c
    tot_it = it_c
    for _ in range(18):
        mid = np.sqrt(lo * hi)
        W_cur, trA, R_mid, it_m = solve_spg_bb_fixed_beta(A1, H, p_u, beta=mid, W_init=W_cur, P=P, max_it=40, tol=1e-5)
        tot_it += it_m
        if R_mid >= R_bar:
            hi = mid
        else:
            lo = mid
        if abs(R_mid - R_bar) < 1e-4:
            break
    # Final polish at hi
    W_fin, trA_fin, R_fin, it_f = solve_spg_bb_fixed_beta(A1, H, p_u, beta=hi, W_init=W_cur, P=P, max_it=40, tol=1e-7)
    tot_it += it_f
    dt = (time.perf_counter() - t0) * 1e3
    return dict(time_ms=dt, trA=trA_fin, R=R_fin, R_s=R_s, R_max=R_max, beta=hi, tot_it=tot_it)

if __name__ == "__main__":
    print("=== Cycle 7 Probe: Wang & Shuowen Zhang (arXiv:2602.08255v1) Textbook Spectrahedron SPG-BB ===")
    for (NT, NU, K) in [(10, 8, 100), (32, 8, 100), (64, 8, 100)]:
        A1, H, p_u = make_wang26_instance(NT=NT, NU=NU, K=K, seed=42)
        # Find feasible midpoint R_bar = 0.5*(R_s + R_max)
        w1, V1 = eigh(A1)
        W_s = np.outer(V1[:, -1], V1[:, -1].conj())
        R_s, _ = eval_rate_and_grad(W_s, H, p_u)
        _, _, R_max, _ = solve_spg_bb_fixed_beta(A1, H, p_u, beta=1e4, max_it=40)
        R_bar = 0.25 * R_s + 0.75 * R_max
        res = solve_p1_bisect_spg(A1, H, p_u, R_bar=R_bar)
        print(f"  NT={NT:2d}, NU={NU}, K={K:3d} | R_s={R_s:.2f}, R_max={R_max:.2f}, R_bar={R_bar:.2f} -> "
              f"Textbook SPG-BB: {res['time_ms']:6.1f} ms (tot_it={res['tot_it']:3d}, R={res['R']:.4f}, trA={res['trA']:.4f}, beta={res['beta']:.3f})")
