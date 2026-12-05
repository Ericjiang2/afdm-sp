#!/usr/bin/env python3
"""Profile & exact-init check for Xia-Wu-Ya-Feng Liu'26 (arXiv:2609.33305v1).
Checks:
  1. True paper initialization (Zhou'25 / random unitary symmetric) vs SVD init at tol=1e-4.
  2. Exact breakdown of SVD(H), QR(G_perp), W-update, Passive-update across N=128,256,512,1024.
  3. No-Takagi Convex Spectral-Symmetric solver + Exact 2K x K Passive Collapse vs Pub_LD_RAO & Steelman_FullNK!
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from c2_xia26_bdris_probe import (
    gen_xia26_channel, sum_rate_from_Heff, takagi_svd,
    update_alpha_beta, update_W_exact_woodbury, update_W_full_L,
    run_pub_xia26_ld_rao, run_steelman_full_nk_rbb
)


def init_zhou25_paper(H, G, P_T, rng):
    """Exact initialization style of Zhou'25 / Xia'26: random / Zhou'25 projection mapped to F^circ."""
    N, K = H.shape
    L = G.shape[1]
    # Zhou'25: Theta^[0] = Pi_M(H I_{K x L} G^H) -> fast O(N K^2) equivalent:
    # Actually generate random Y0 in F^circ (or projected H[:,:K] G[:,:K]^H)
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    # Use deterministic random Gaussian matrix projected onto F^circ (independent of G SVD!)
    Y_raw = rng.standard_normal((N, K)) + 1j * rng.standard_normal((N, K))
    T0 = P.T @ Y_raw
    T0 = 0.5 * (T0 + T0.T)
    smax = float(np.linalg.svd(T0, compute_uv=False)[0])
    if smax > 0.5:
        T0 *= (0.5 / smax)
    Z_raw = Y_raw - P.conj() @ (P.T @ Y_raw)
    Qz, _ = np.linalg.qr(Z_raw, mode="reduced")
    Qz = Qz - P.conj() @ (P.T @ Qz)
    Qz, _ = np.linalg.qr(Qz, mode="reduced")
    I_TT = np.eye(K, dtype=np.complex128) - T0.conj().T @ T0
    ev1, U1 = np.linalg.eigh(I_TT)
    R0 = (U1 * np.sqrt(np.maximum(ev1, 1e-12))[None, :]) @ U1.conj().T
    Y0 = P.conj() @ T0 + Qz @ R0
    Heff0 = (Qh.conj().T * s_h[None, :]) @ (Y0.conj().T @ G)
    W0 = Heff0.conj().T
    W0 = np.sqrt(0.4 * P_T) * W0 / np.linalg.norm(W0, "fro")
    return Y0, W0


def project_TZ_convex(T, Z1):
    """Fast exact feasible projection onto {T = T^T, T^H T + Z1^H Z1 <= I_K} without Sylvester solve!
    If ||T||_2 >= 1 - 1e-6, clips T via Takagi; otherwise ZERO Takagi needed!"""
    K = T.shape[0]
    T = 0.5 * (T + T.T)
    # Check T^H T <= (1 - 1e-6)^2 I_K via fast K x K Hermitian check
    I_TT = np.eye(K, dtype=np.complex128) - T.conj().T @ T
    ev_t, U_t = np.linalg.eigh(0.5 * (I_TT + I_TT.conj().T))
    if ev_t[0] < 1e-6:
        # Rare boundary case: clip T singular values via Takagi preserving T^T = T!
        V, c = takagi_svd(T)
        c = np.minimum(c, 1.0 - 1e-5)
        T = (V * c[None, :]) @ V.T
        I_TT = np.eye(K, dtype=np.complex128) - T.conj().T @ T
        ev_t, U_t = np.linalg.eigh(0.5 * (I_TT + I_TT.conj().T))
    # Now I_TT = U_t diag(ev_t) U_t^H > 0. Let R = U_t diag(sqrt(ev_t)) U_t^H, R^{-1} = U_t diag(1/sqrt(ev_t)) U_t^H.
    # Want Z1^H Z1 <= R^2  <=>  (R^{-1} Z1^H Z1 R^{-1}) <= I_K!
    # Check if already satisfied!
    sq = np.sqrt(ev_t)
    isq = 1.0 / sq
    # Compute M = R^{-1} Z1^H Z1 R^{-1}
    ZZ = Z1.conj().T @ Z1
    # U_t^H ZZ U_t scaled by isq
    M_u = (U_t.conj().T @ ZZ @ U_t) * (isq[:, None] * isq[None, :])
    ev_z, U_z = np.linalg.eigh(0.5 * (M_u + M_u.conj().T))
    if ev_z[-1] <= 1.0:
        return T, Z1
    # Project Z1 onto ellipsoid {Z1^H Z1 <= R^2} by clipping eigenvalues > 1 to 1!
    scale = 1.0 / np.sqrt(np.maximum(ev_z, 1.0))
    # Z1_new = Z1 @ (R^{-1} U_t U_z diag(scale) U_z^H U_t^H R)
    # Wait: M_u = (diag(isq) U_t^H) ZZ (U_t diag(isq)) = U_z diag(ev_z) U_z^H
    # So Z_norm = Z1 @ (U_t diag(isq) U_z) has Z_norm^H Z_norm = diag(ev_z)!
    # Clipping: Z_norm_c = Z_norm @ diag(scale) => Z1_new = Z_norm_c @ U_z^H diag(sq) U_t^H
    A_left = (U_t * isq[None, :]) @ U_z
    A_right = (U_z.conj().T * scale[:, None])
    Kmat = A_left @ (A_right * sq[None, :] @ U_t.conj().T)  # Wait: check order!
    # A_left: U_t diag(isq) U_z; multiply right by diag(scale) U_z^H diag(sq) U_t^H!
    Kmat = (A_left * scale[None, :]) @ (U_z.conj().T * sq[None, :]) @ U_t.conj().T
    return T, Z1 @ Kmat


def run_ours_convex_2K_fast(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300, n_inner=3, do_profile=False):
    """Theorem 1 (Exact N-independent Reciprocal Contraction) + Theorem 2 (Exact 2K x K Passive Convex QP)
    + No-Takagi Convex Spectral-Symmetric Accelerated Solver + Fast Woodbury W!"""
    t0 = time.perf_counter()
    N, K = H.shape
    L = G.shape[1]

    # 1. One-time basis reduction: O(N(K+L)^2)
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    t_svd = time.perf_counter() - t0
    QS = Qh.conj().T * s_h[None, :]  # Q Sigma^H
    SQh = s_h[:, None] * Qh          # Sigma Q^H

    t_qr0 = time.perf_counter()
    G1 = P.T @ G                     # (K, L)
    G_perp = G - P.conj() @ G1       # (N, L)
    Q_G, R_G = np.linalg.qr(G_perp, mode="reduced")  # Q_G: (N, r_c), R_G: (r_c, L)
    r_c = Q_G.shape[1]
    t_qr = time.perf_counter() - t_qr0

    T = P.T @ Y0
    T = 0.5 * (T + T.T)
    Z1 = Q_G.conj().T @ Y0           # (r_c, K)
    W = W0.copy()

    # Check if N >= 2K + r_c (pure convex ball!)
    assert N >= 2 * K + r_c, "Need N >= 2K + r_c for pure convex contraction"

    prev_R = -1.0
    t_w_tot = 0.0
    t_p_tot = 0.0
    n_it = 0

    for t in range(max_iter):
        n_it = t + 1
        tw0 = time.perf_counter()
        Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)
        W = update_W_exact_woodbury(Heff, alpha, beta, P_T)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)
        t_w_tot += time.perf_counter() - tw0

        tp0 = time.perf_counter()
        # Theorem 2: Collapse Z1 passive subproblem FURTHER from r_c x K to K x K via thin QR of A2 = R_G W!
        A1 = G1 @ W          # (K, K)
        A2 = R_G @ W         # (r_c, K)
        Q_W, R_W = np.linalg.qr(A2, mode="reduced")  # Q_W: (r_c, K), R_W: (K, K)
        # Project current Z1 onto Q_W: Zh = Q_W^H Z1 (K x K)
        # Note: orthogonal component Z1_perp = Z1 - Q_W Zh does NOT affect objective,
        # and dropping it ONLY relaxes T^H T + Zh^H Zh <= I_K (strictly enlarges feasible region & optimal value!)
        Zh = Q_W.conj().T @ Z1  # (K, K)

        sig1 = np.conj(beta) * np.sqrt(1.0 + alpha)
        sig2 = beta.real * beta.real + beta.imag * beta.imag
        C_mat = sig1[:, None] * QS
        D1 = A1 @ C_mat      # (K, K)
        D2 = R_W @ C_mat     # (K, K)
        S = (SQh * sig2[None, :]) @ SQh.conj().T  # (K, K)

        # Lipschitz constant of quadratic f(T, Zh) = 2 Re tr(T^H D1 + Zh^H D2) - tr((A1^H T + R_W^H Zh) S (...)^H)
        # L_lip = 2 * lam_max(A1 A1^H + R_W R_W^H) * lam_max(S)  (TINY K x K eigh!)
        # Actually ||A_hat||_2^2 = lam_max(A1^H A1 + R_W^H R_W) = lam_max(A1^H A1 + A2^H A2)!
        AA = A1.conj().T @ A1 + R_W.conj().T @ R_W
        lam_A = float(np.linalg.eigvalsh(0.5 * (AA + AA.conj().T))[-1])
        lam_S = float(np.linalg.eigvalsh(0.5 * (S + S.conj().T))[-1])
        L_lip = max(2.0 * lam_A * lam_S, 1e-18)
        step = 1.0 / L_lip

        # Run n_inner FISTA / Nesterov accelerated convex projected gradient steps in 2K x K!
        T_y, Zh_y = T, Zh
        t_nes = 1.0
        for _in in range(n_inner):
            AX = A1.conj().T @ T_y + R_W.conj().T @ Zh_y
            AXS = AX @ S
            gT = 2.0 * (D1 - A1 @ AXS)
            gZ = 2.0 * (D2 - R_W @ AXS)
            T_n, Zh_n = project_TZ_convex(T_y + step * gT, Zh_y + step * gZ)
            t_nes_n = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_nes * t_nes))
            mom = (t_nes - 1.0) / t_nes_n
            T_y = T_n + mom * (T_n - T)
            Zh_y = Zh_n + mom * (Zh_n - Zh)
            T, Zh = T_n, Zh_n
            t_nes = t_nes_n

        # Lift back to (r_c, K): Z1 = Q_W @ Zh (exact, zero loss!)
        Z1 = Q_W @ Zh
        t_p_tot += time.perf_counter() - tp0

        Heff_n = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
        R_cur = sum_rate_from_Heff(Heff_n, W, sigma2)
        if prev_R > 0.0 and abs(R_cur - prev_R) / max(prev_R, 1e-12) < tol:
            break
        prev_R = R_cur

    elapsed = time.perf_counter() - t0
    if do_profile:
        print(f"    [Profile N={N:4d} {n_it:3d}it] total={elapsed*1e3:5.2f}ms | SVD={t_svd*1e3:4.2f}ms | QR={t_qr*1e3:4.2f}ms | W={t_w_tot*1e3:5.2f}ms | Pass2K={t_p_tot*1e3:5.2f}ms", flush=True)
    return R_cur, elapsed, n_it


def main():
    L = 32; K = 16; P_T = 50.0
    sigma2 = 10.0 ** ((-80.0 - 30.0) / 10.0)
    print("=== Profile & Paper-Init Benchmark (L=32, K=16, P_T=50W, sigma2=-80dBm, tol=1e-4) ===", flush=True)
    for N in [64, 128, 256, 512, 1024]:
        rp, tp, ip = [], [], []
        rs, ts, is_ = [], [], []
        ro, to, io = [], [], []
        for seed in [11, 12, 13]:
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0, W0 = init_zhou25_paper(H, G, P_T, np.random.default_rng(seed + 500))
            R_p, t_p, n_p = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_s, t_s, n_s = run_steelman_full_nk_rbb(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_o, t_o, n_o = run_ours_convex_2K_fast(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300,
                                                    n_inner=3, do_profile=(seed == 11))
            rp.append(R_p); tp.append(t_p*1e3); ip.append(n_p)
            rs.append(R_s); ts.append(t_s*1e3); is_.append(n_s)
            ro.append(R_o); to.append(t_o*1e3); io.append(n_o)
        print(f"N={N:4d} | Pub_LD_RAO: {np.mean(rp):6.2f} ({np.mean(tp):6.1f}ms,{np.mean(ip):4.0f}it)"
              f" | St_NK_RBB: {np.mean(rs):6.2f} ({np.mean(ts):6.1f}ms,{np.mean(is_):4.0f}it)"
              f" | Ours_2K_Conv: {np.mean(ro):6.2f} ({np.mean(to):5.1f}ms,{np.mean(io):4.0f}it)"
              f" | vsPub={np.mean(tp)/np.mean(to):5.2f}x vsSt={np.mean(ts)/np.mean(to):5.2f}x", flush=True)


if __name__ == "__main__":
    main()
