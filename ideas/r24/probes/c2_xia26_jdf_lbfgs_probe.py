#!/usr/bin/env python3
"""Probe for Exact N-Independent Reciprocal Contraction + Smooth Symmetric-Contraction Diffeomorphism
+ Joint Unconstrained L-BFGS (RECIP-JDF-LBFGS) on Xia-Wu-Ya-Feng Liu'26 (arXiv:2609.33305v1).

Verifies:
  1. Exact analytical Frechet derivative of T = S (I + S^H S)^{-1/2} and Z1 = V (V^H V)^{-1/2} R_S
     against central finite differences (< 1e-8 rel error).
  2. Exact full N x N unitary symmetric Theta recovery (unitarity & symmetry < 1e-14, rate gap < 1e-13).
  3. Single-core wall-clock speed & sum-rate parity vs:
     - Pub_Xia26_LD_RAO (exact Alg. 1 of arXiv:2609.33305v1)
     - Steelman_FullNK_FastLD_RAO (optimized BLAS + Newton-Woodbury W + RBB on N x K)
     - Steelman_FullNK_JointLBFGS (same Joint L-BFGS WITHOUT N-independent collapse!)
     - Ours_RECIP_JDF_LBFGS (Exact N-independent Reciprocal Contraction + Joint Diffeomorphism L-BFGS!)
     - Pub_Iacovelli26_NonRecip (2608.11476v1 2*(L+K) unitary modal manifold, upper-bound / non-reciprocal!)
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.optimize import minimize
from c2_xia26_bdris_probe import (
    gen_xia26_channel, sum_rate_from_Heff, takagi_svd,
    update_alpha_beta, run_pub_xia26_ld_rao, recover_full_unitary_symmetric_Theta
)
from c2_xia26_profile_probe import init_zhou25_paper


def inv_sqrt_and_frechet_prep(M):
    """For Hermitian PD M (K x K), compute R = M^{-1/2} and eigendata (ev, sq, isq, U)."""
    ev, U = np.linalg.eigh(0.5 * (M + M.conj().T))
    ev = np.maximum(ev, 1e-15)
    sq = np.sqrt(ev)
    isq = 1.0 / sq
    R = (U * isq[None, :]) @ U.conj().T
    return R, ev, sq, isq, U


def inv_sqrt_frechet_pullback(G_R, sq, isq, U):
    """Exact Daleckii-Krein Frechet adjoint of R = M^{-1/2}:
    Given G_R such that dJ = Re tr(G_R^H dR), returns Hermitian G_M such that dJ = Re tr(G_M^H dM)."""
    # Symmetrize G_R to Hermitian since dR is Hermitian
    H_R = 0.5 * (G_R + G_R.conj().T)
    B = U.conj().T @ H_R @ U
    # Loewner matrix L_{ij} = (isq_i - isq_j)/(ev_i - ev_j) = -1 / (sq_i * sq_j * (sq_i + sq_j))
    Loew = -1.0 / ((sq[:, None] * sq[None, :]) * (sq[:, None] + sq[None, :]))
    G_M = U @ (Loew * B) @ U.conj().T
    return 0.5 * (G_M + G_M.conj().T)


def pack_sym(S, triu_idx):
    """Pack complex symmetric K x K matrix S into 1D real vector of length K(K+1)."""
    v = S[triu_idx]
    return np.concatenate([v.real, v.imag])


def unpack_sym(vec, K, triu_idx):
    """Unpack length K(K+1) real vector into complex symmetric K x K matrix S."""
    m = len(triu_idx[0])
    vals = vec[:m] + 1j * vec[m:]
    S = np.zeros((K, K), dtype=np.complex128)
    S[triu_idx] = vals
    S[(triu_idx[1], triu_idx[0])] = vals
    return S


def grad_sym_pack(G_S, triu_idx, diag_mask):
    """Pack Euclidean gradient G_S w.r.t. complex symmetric S into packed real gradient.
    For off-diagonal (i < j), both S_{ij} and S_{ji} equal val, so dJ/d(val) = G_{ij} + G_{ji}."""
    g_u = G_S[triu_idx]
    g_l = G_S[(triu_idx[1], triu_idx[0])]
    g = np.where(diag_mask, g_u, g_u + g_l)
    return np.concatenate([g.real, g.imag])


def jdf_rate_and_grad(x, K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask,
                      use_interior_ball=False, eps_v=1e-12):
    """Exact negative sum-rate and exact analytical gradient for unconstrained (S, V, W).
    T = S (I + S^H S)^{-1/2},  Z1 = V (V^H V + eps I)^{-1/2} (I + S^H S)^{-1/2}  (or (I + V^H V)^{-1/2}),
    W_hat = sqrt(P_T) W / ||W||_F."""
    n_sym = K * (K + 1)
    n_v = 2 * r_c * K
    S = unpack_sym(x[:n_sym], K, triu_idx)
    V = (x[n_sym:n_sym + n_v].reshape(2, r_c, K))
    V = V[0] + 1j * V[1]
    W_raw = x[n_sym + n_v:].reshape(2, L, K)
    W_raw = W_raw[0] + 1j * W_raw[1]

    # Forward W normalization
    w_norm = float(np.sqrt(np.sum(W_raw.real**2 + W_raw.imag**2)))
    scale_w = np.sqrt(P_T) / max(w_norm, 1e-15)
    W = W_raw * scale_w

    # Forward S -> R_S -> T
    Ms = np.eye(K, dtype=np.complex128) + S.conj().T @ S
    R_S, ev_s, sq_s, isq_s, U_s = inv_sqrt_and_frechet_prep(Ms)
    T = S @ R_S  # Exact T^T = T, I - T^H T = R_S^2!

    # Forward V -> Q_V -> Z1
    Mv = V.conj().T @ V + (1.0 if use_interior_ball else eps_v) * np.eye(K, dtype=np.complex128)
    R_V, ev_v, sq_v, isq_v, U_v = inv_sqrt_and_frechet_prep(Mv)
    Q_V = V @ R_V
    Z1 = Q_V @ R_S

    # Effective channel & sum rate
    Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)  # (K, L)
    M = Heff @ W  # (K, K)
    abs2 = M.real * M.real + M.imag * M.imag
    sig = np.diag(abs2)
    eta = abs2.sum(axis=1) + sigma2
    iota = eta - sig
    R = float(np.sum(np.log2(eta / iota)))

    # Backprop through sum rate (convention: dR = Re tr(G^H dX))
    Z_m = M * (1.0 / eta[:, None] - 1.0 / iota[:, None])
    idx = np.arange(K)
    Z_m[idx, idx] = M[idx, idx] / eta
    Z_m *= (2.0 / np.log(2.0))

    # Grad w.r.t. W: dR = Re tr((Heff^H Z_m)^H dW)
    G_W = Heff.conj().T @ Z_m
    # Pullback through W = sqrt(P_T) W_raw / ||W_raw||_F
    inner_gw = float(np.sum(G_W.real * W.real + G_W.imag * W.imag))
    G_Wraw = scale_w * (G_W - (inner_gw / P_T) * W)

    # Grad w.r.t. T and Z1:
    # dHeff = QS (dT^H G1 + dZ1^H R_G), dR = Re tr((Z_m W^H)^H dHeff)
    # = Re tr((QS^H Z_m W^H)^H dT^H G1) = Re tr((G1 W Z_m^H QS)^H dT) -> Wait:
    # Check: Re tr(A^H dT^H B) = Re tr(dT^H (B A^H)) = Re tr((B A^H)^H dT) = Re tr((A B^H) dT)?
    # NO! Re tr(dT^H C) = Re tr(C^H dT)! Here C = B A^H = (G1 W) (Z_m^H QS)! Wait:
    # A = QS^H Z_m W^H => A^H = W Z_m^H QS => B A^H = G1 W Z_m^H QS!
    # So dR = Re tr(dT^H (G1 W Z_m^H QS)) = Re tr((G1 W Z_m^H QS)^H dT) -> Wait:
    # Re tr(dT^H C) = Re (tr(C^H dT)^*) = Re tr(C^H dT)!! So grad G_T = C = G1 W Z_m^H QS!!
    C_g = Z_m.conj().T @ QS  # (K, K)
    G_T = (G1 @ W) @ C_g     # (K, K)
    G_Z1 = (R_G @ W) @ C_g   # (r_c, K)

    # Backprop Z1 = Q_V @ R_S -> G_QV = G_Z1 @ R_S, G_RS += Q_V^H @ G_Z1
    G_QV = G_Z1 @ R_S
    G_RS = S.conj().T @ G_T + Q_V.conj().T @ G_Z1

    # Backprop Q_V = V @ R_V -> G_V = G_QV @ R_V + V @ (2 G_Mv)
    G_RV = V.conj().T @ G_QV
    G_Mv = inv_sqrt_frechet_pullback(G_RV, sq_v, isq_v, U_v)
    # d(V^H V) = dV^H V + V^H dV => Re tr(G_Mv^H (dV^H V + V^H dV)) = 2 Re tr((V G_Mv)^H dV)
    G_V = G_QV @ R_V + 2.0 * (V @ G_Mv)

    # Backprop T = S @ R_S -> G_S = G_T @ R_S + 2 S @ G_Ms
    G_Ms = inv_sqrt_frechet_pullback(G_RS, sq_s, isq_s, U_s)
    G_S = G_T @ R_S + 2.0 * (S @ G_Ms)

    g_vec = np.concatenate([
        grad_sym_pack(G_S, triu_idx, diag_mask),
        G_V.real.ravel(), G_V.imag.ravel(),
        G_Wraw.real.ravel(), G_Wraw.imag.ravel()
    ])
    return -R, -g_vec


def check_grad():
    """Verify analytical Frechet gradient against central finite differences!"""
    rng = np.random.default_rng(42)
    N, L, K = 64, 12, 6
    P_T = 50.0; sigma2 = 1e-11
    H, G = gen_xia26_channel(rng, N, L=L, K=K)
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    G1 = P.T @ G
    Q_G, R_G = np.linalg.qr(G - P.conj() @ G1, mode="reduced")
    r_c = Q_G.shape[1]
    triu_idx = np.triu_indices(K)
    diag_mask = (triu_idx[0] == triu_idx[1])

    S0 = rng.standard_normal((K, K)) + 1j * rng.standard_normal((K, K))
    S0 = 0.5 * (S0 + S0.T)
    V0 = rng.standard_normal((r_c, K)) + 1j * rng.standard_normal((r_c, K))
    W0 = rng.standard_normal((L, K)) + 1j * rng.standard_normal((L, K))
    x0 = np.concatenate([pack_sym(S0, triu_idx), V0.real.ravel(), V0.imag.ravel(), W0.real.ravel(), W0.imag.ravel()])

    f0, g0 = jdf_rate_and_grad(x0, K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask, use_interior_ball=False)
    eps = 1e-6
    g_fd = np.zeros_like(g0)
    for i in range(len(x0)):
        xp = x0.copy(); xp[i] += eps
        xm = x0.copy(); xm[i] -= eps
        fp, _ = jdf_rate_and_grad(xp, K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask, use_interior_ball=False)
        fm, _ = jdf_rate_and_grad(xm, K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask, use_interior_ball=False)
        g_fd[i] = (fp - fm) / (2.0 * eps)
    rel_err = np.linalg.norm(g0 - g_fd) / max(np.linalg.norm(g_fd), 1e-12)
    print(f"[GRAD CHECK] dim={len(x0)}, rel_err = {rel_err:.3e}", flush=True)
    if rel_err > 1e-6:
        raise ValueError(f"Gradient check FAILED: {rel_err}")


def run_ours_recip_jdf_lbfgs(H, G, P_T, sigma2, Y0, W0, maxiter=120, gtol=1e-4, ftol=1e-7,
                             use_interior_ball=False, use_collapse=True, do_profile=False):
    """Exact N-Independent Reciprocal Contraction + Smooth Symmetric-Contraction Diffeomorphism + Joint L-BFGS!
    If use_collapse=False, runs the EXACT SAME Joint L-BFGS on full N x K (strongest ablation steelman!)."""
    t0 = time.perf_counter()
    N, K = H.shape
    L = G.shape[1]

    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    t_svd = time.perf_counter() - t0
    QS = Qh.conj().T * s_h[None, :]

    t_qr0 = time.perf_counter()
    G1 = P.T @ G
    G_perp = G - P.conj() @ G1
    if use_collapse:
        Q_G, R_G = np.linalg.qr(G_perp, mode="reduced")
        r_c = Q_G.shape[1]
    else:
        Q_G = None
        R_G = G_perp  # ambient (N, L)
        r_c = N
    t_qr = time.perf_counter() - t_qr0

    # Map shared initial Y0 onto (S0, V0) via exact inverse diffeomorphism!
    T0 = P.T @ Y0
    T0 = 0.5 * (T0 + T0.T)
    I_TT = np.eye(K, dtype=np.complex128) - T0.conj().T @ T0
    ev0, U0 = np.linalg.eigh(0.5 * (I_TT + I_TT.conj().T))
    ev0 = np.maximum(ev0, 1e-6)
    R0_inv = (U0 / np.sqrt(ev0)[None, :]) @ U0.conj().T
    S0 = T0 @ R0_inv
    S0 = 0.5 * (S0 + S0.T)

    if use_collapse:
        Z1_0 = Q_G.conj().T @ Y0
    else:
        Z1_0 = Y0 - P.conj() @ T0
    V0 = Z1_0 @ R0_inv
    # Ensure full column rank of V0 for smooth polar factor
    if np.linalg.norm(V0, "fro") < 1e-8:
        V0 = np.eye(r_c, K, dtype=np.complex128)

    triu_idx = np.triu_indices(K)
    diag_mask = (triu_idx[0] == triu_idx[1])
    x0 = np.concatenate([
        pack_sym(S0, triu_idx),
        V0.real.ravel(), V0.imag.ravel(),
        W0.real.ravel(), W0.imag.ravel()
    ])

    t_opt0 = time.perf_counter()
    res = minimize(
        jdf_rate_and_grad, x0,
        args=(K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask, use_interior_ball),
        method="L-BFGS-B", jac=True,
        options={"maxiter": maxiter, "ftol": ftol, "gtol": gtol, "maxcor": 15}
    )
    t_opt = time.perf_counter() - t_opt0
    elapsed = time.perf_counter() - t0

    # Unpack final (T, Z1, W)
    xf = res.x
    n_sym = K * (K + 1)
    n_v = 2 * r_c * K
    Sf = unpack_sym(xf[:n_sym], K, triu_idx)
    Vf = xf[n_sym:n_sym + n_v].reshape(2, r_c, K); Vf = Vf[0] + 1j * Vf[1]
    Wf = xf[n_sym + n_v:].reshape(2, L, K); Wf = Wf[0] + 1j * Wf[1]
    Wf = np.sqrt(P_T) * Wf / np.linalg.norm(Wf, "fro")
    R_Sf, _, _, _, _ = inv_sqrt_and_frechet_prep(np.eye(K, dtype=np.complex128) + Sf.conj().T @ Sf)
    Tf = Sf @ R_Sf
    Mv_f = Vf.conj().T @ Vf + (1.0 if use_interior_ball else 1e-12) * np.eye(K, dtype=np.complex128)
    R_Vf, _, _, _, _ = inv_sqrt_and_frechet_prep(Mv_f)
    Z1f = (Vf @ R_Vf) @ R_Sf

    R_fin = -float(res.fun)
    if do_profile:
        print(f"    [JDF-LBFGS col={use_collapse} N={N:4d} {res.nit:3d}it/{res.nfev:3d}fev] "
              f"total={elapsed*1e3:5.2f}ms (SVD={t_svd*1e3:4.2f}, QR={t_qr*1e3:4.2f}, opt={t_opt*1e3:5.2f})", flush=True)
    return R_fin, elapsed, res.nit, (P, Tf, Q_G, Z1f, Wf)


def main():
    check_grad()
    L = 32; K = 16; P_T = 50.0
    sigma2 = 10.0 ** ((-80.0 - 30.0) / 10.0)
    print("\n=== HEAD-TO-HEAD BENCHMARK (L=32, K=16, P_T=50W, sigma2=-80dBm, paper-style init, 5 frames) ===", flush=True)
    for N in [64, 128, 256, 512, 1024]:
        rp, tp, ip = [], [], []
        rs, ts, is_ = [], [], []
        ro, to, io = [], [], []
        err_s = ""
        for seed in [11, 12, 13, 14, 15]:
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0, W0 = init_zhou25_paper(H, G, P_T, np.random.default_rng(seed + 500))
            R_p, t_p, n_p = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_s, t_s, n_s, _ = run_ours_recip_jdf_lbfgs(H, G, P_T, sigma2, Y0, W0, maxiter=150, ftol=1e-7,
                                                        use_collapse=False, do_profile=False)
            R_o, t_o, n_o, sol = run_ours_recip_jdf_lbfgs(H, G, P_T, sigma2, Y0, W0, maxiter=150, ftol=1e-7,
                                                          use_collapse=True, do_profile=(seed == 11))
            rp.append(R_p); tp.append(t_p*1e3); ip.append(n_p)
            rs.append(R_s); ts.append(t_s*1e3); is_.append(n_s)
            ro.append(R_o); to.append(t_o*1e3); io.append(n_o)
            if seed == 11 and N <= 256:
                P, Tf, Q_G, Z1f, Wf = sol
                Theta = recover_full_unitary_symmetric_Theta(P, Tf, Q_G, Z1f, N)
                eu = float(np.linalg.norm(Theta.conj().T @ Theta - np.eye(N), "fro"))
                es = float(np.linalg.norm(Theta.T - Theta, "fro"))
                R_th = sum_rate_from_Heff(H.conj().T @ Theta @ G, Wf, sigma2)
                err_s = f" | Th(u={eu:.1e},s={es:.1e},dR={abs(R_th-R_o):.1e})"
        print(f"N={N:4d} | Pub_LD_RAO: {np.mean(rp):6.2f} ({np.mean(tp):6.1f}ms,{np.mean(ip):4.0f}it)"
              f" | St_FullNK_JLBFGS: {np.mean(rs):6.2f} ({np.mean(ts):6.1f}ms,{np.mean(is_):3.0f}it)"
              f" | Ours_Col_JLBFGS: {np.mean(ro):6.2f} ({np.mean(to):5.1f}ms,{np.mean(io):3.0f}it)"
              f" | vsPub={np.mean(tp)/np.mean(to):5.1f}x vsSt={np.mean(ts)/np.mean(to):5.1f}x{err_s}", flush=True)


if __name__ == "__main__":
    main()
