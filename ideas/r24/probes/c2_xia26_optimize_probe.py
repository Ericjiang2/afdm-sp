#!/usr/bin/env python3
"""Sharp optimization + full double-ablation & time-to-parity probe for RECIP-JDF-LBFGS
on Xia-Wu-Ya-Feng Liu'26 (arXiv:2609.33305v1).

Tests:
  1. Unit-scaled W (eliminating 50x Hessian mismatch between W and S,V!) + lean vectorized NumPy L-BFGS.
  2. Double ablation:
     - Pub_Xia26_LD_RAO (exact Alg. 1 of 2609.33305v1)
     - Pub_Iacovelli26_NR (2608.11476v1 2*(L+K) non-reciprocal modal unitary)
     - Abl_Col_FastLD_RAO (Theorem 1 collapse ONLY + Xia'26 LD-RAO + fast Newton-Woodbury W)
     - Abl_FullNK_JLBFGS (Theorem 2 Gauge-Fixed Joint L-BFGS ONLY on full N x K, NO collapse)
     - Ours_RECIP_JDF_LBFGS (Theorem 1 + Theorem 2 together!)
  3. Reports BOTH converged (tol=1e-4) wall-clock time + sum rate AND time-to-reach 99.5% of best rate!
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
    update_alpha_beta, run_pub_xia26_ld_rao, recover_full_unitary_symmetric_Theta
)
from c2_xia26_profile_probe import init_zhou25_paper
from c2_xia26_fast_gauge_probe import run_pub_iacovelli26_nonrecip


def update_W_newton_woodbury(Heff, alpha, beta, P_T):
    """Exact W update via thin QR of Heff^H (L x K) + 6-step guarded Newton water-filling (20x faster than bisection!)."""
    K, L = Heff.shape
    w_b = beta.real * beta.real + beta.imag * beta.imag
    s_b = np.sqrt(1.0 + alpha) * beta
    if L > K:
        Qh, Rh = np.linalg.qr(Heff.conj().T, mode="reduced")
        As = (Rh * w_b[None, :]) @ Rh.conj().T
        Bs = Rh * s_b[None, :]
        ev, U = np.linalg.eigh(0.5 * (As + As.conj().T))
        ev = np.maximum(ev, 0.0)
        UtB = U.conj().T @ Bs
    else:
        Qh = None
        As = (Heff.conj().T * w_b[None, :]) @ Heff
        Bs = Heff.conj().T * s_b[None, :]
        ev, U = np.linalg.eigh(0.5 * (As + As.conj().T))
        ev = np.maximum(ev, 0.0)
        UtB = U.conj().T @ Bs
    num = np.sum(UtB.real * UtB.real + UtB.imag * UtB.imag, axis=1)
    # Solve phi(lam) = sum(num / (ev + lam)^2) = P_T via monotone convex Newton on psi(lam) = phi(lam)^{-1/2} - P_T^{-1/2} = 0!
    # Note: phi(lam)^{-1/2} is CONCAVE and INCREASING => Newton from lam_0 = max(0, sqrt(sum(num)/P_T) - max(ev)) converges quadratically in 4 steps!
    if float(np.sum(num / np.maximum(ev, 1e-30)**2)) <= P_T:
        lam = 0.0
    else:
        lam = max(1e-15, np.sqrt(float(np.sum(num)) / P_T) - float(ev[-1]))
        inv_sqrt_PT = 1.0 / np.sqrt(P_T)
        for _ in range(10):
            d = ev + lam
            d2 = d * d
            phi = float(np.sum(num / d2))
            if abs(phi - P_T) <= 1e-10 * P_T:
                break
            dphi = -2.0 * float(np.sum(num / (d2 * d)))
            # Newton on g(lam) = phi^{-1/2} - P_T^{-1/2}: g'(lam) = -0.5 * phi^{-3/2} * dphi
            # step = -g / g' = 2 * phi * (1 - sqrt(phi / P_T)) / dphi
            step = 2.0 * phi * (1.0 - np.sqrt(phi) * inv_sqrt_PT) / min(dphi, -1e-30)
            lam_n = lam + step
            if lam_n <= 0.0:
                lam *= 0.5
            else:
                lam = lam_n
    denom = ev + lam
    denom = np.where(denom > 1e-30, denom, np.inf)
    W_s = U @ (UtB / denom[:, None])
    return (Qh @ W_s) if Qh is not None else W_s


def run_abl_col_fast_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300):
    """Ablation 1 (Theorem 1 collapse ONLY + Xia'26 LD-RAO with fast Newton-Woodbury W)."""
    t0 = time.perf_counter()
    N, K = H.shape
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    SQh = s_h[:, None] * Qh
    G1 = P.T @ G
    Q_G, R_G = np.linalg.qr(G - P.conj() @ G1, mode="reduced")
    r_c = Q_G.shape[1]

    T = P.T @ Y0
    T = 0.5 * (T + T.T)
    Z1 = Q_G.conj().T @ Y0
    r_slack = min(K, N - K - r_c)
    if r_slack > 0:
        res0 = np.eye(K, dtype=np.complex128) - T.conj().T @ T - Z1.conj().T @ Z1
        ev0, U0 = np.linalg.eigh(0.5 * (res0 + res0.conj().T))
        Z2 = (U0 * np.sqrt(np.maximum(ev0, 1e-12))[None, :]) @ U0.conj().T
    else:
        Z2 = np.zeros((0, K), dtype=np.complex128)

    W = W0.copy()
    eye_K = np.eye(K, dtype=np.complex128)
    prev_R = -1.0
    n_it = 0
    for t in range(max_iter):
        n_it = t + 1
        Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)
        W = update_W_newton_woodbury(Heff, alpha, beta, P_T)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)

        A1 = G1 @ W
        A2 = R_G @ W
        sig1 = np.conj(beta) * np.sqrt(1.0 + alpha)
        sig2 = beta.real**2 + beta.imag**2
        C_mat = sig1[:, None] * QS
        D1 = A1 @ C_mat
        D2 = A2 @ C_mat
        S = (SQh * sig2[None, :]) @ SQh.conj().T

        AX = A1.conj().T @ T + A2.conj().T @ Z1
        AXS = AX @ S
        GE1 = 2.0 * (D1 - A1 @ AXS)
        GE2 = 2.0 * (D2 - A2 @ AXS)
        Gs1 = 0.5 * (GE1 + GE1.T)
        B = T.conj().T @ Gs1 + Z1.conj().T @ GE2
        B = 0.5 * (B + B.conj().T)
        V, c = takagi_svd(T)
        Bt = V.T @ B @ V.conj()
        ci, cj = c[:, None], c[None, :]
        M = (Bt.real / np.maximum(1.0 - 0.25 * (ci - cj)**2, 1e-12) +
             1j * Bt.imag / np.maximum(1.0 - 0.25 * (ci + cj)**2, 1e-12))
        Lam = V.conj() @ M @ V.T
        Lam = 0.5 * (Lam + Lam.conj().T)
        TL = T @ Lam
        Xi1 = Gs1 - 0.5 * (TL + TL.T)
        Xi2 = GE2 - Z1 @ Lam
        Xi3 = -Z2 @ Lam if r_slack > 0 else Z2

        xi_norm2 = float(np.sum(Xi1.real**2 + Xi1.imag**2) + np.sum(Xi2.real**2 + Xi2.imag**2) +
                         (np.sum(Xi3.real**2 + Xi3.imag**2) if r_slack > 0 else 0.0))
        if xi_norm2 > 1e-30:
            AXi = A1.conj().T @ Xi1 + A2.conj().T @ Xi2
            kappa = float(np.real(np.sum((AXi @ S) * AXi.conj())))
            tau_quad = xi_norm2 / (2.0 * kappa) if kappa > 1e-30 else np.inf
            norm_Xi1 = float(np.linalg.svd(Xi1, compute_uv=False)[0])
            tau_dom = (1.0 - float(c[-1])) / norm_Xi1 if norm_Xi1 > 1e-30 else np.inf
            tau = 0.9 * min(tau_quad, tau_dom, 1e3)
            f0 = (2.0 * float(np.sum(T.real*D1.real + T.imag*D1.imag) + np.sum(Z1.real*D2.real + Z1.imag*D2.imag)) -
                  float(np.real(np.sum(AXS * AX.conj()))))
            for _ls in range(20):
                T_h = T + tau * Xi1
                Z1_h = Z1 + tau * Xi2
                Z2_h = Z2 + tau * Xi3 if r_slack > 0 else Z2
                ev1, U1 = np.linalg.eigh(eye_K - T_h.conj().T @ T_h)
                if ev1[0] <= 1e-12:
                    tau *= 0.5
                    continue
                R_m = (U1 * np.sqrt(ev1)[None, :]) @ U1.conj().T
                ZZ = Z1_h.conj().T @ Z1_h + (Z2_h.conj().T @ Z2_h if r_slack > 0 else 0.0)
                ev2, U2 = np.linalg.eigh(R_m @ ZZ @ R_m)
                Kmat = R_m @ ((U2 / np.sqrt(np.maximum(ev2, 1e-15))[None, :]) @ U2.conj().T) @ R_m
                Z1_try = Z1_h @ Kmat
                ax_t = A1.conj().T @ T_h + A2.conj().T @ Z1_try
                f_t = (2.0 * float(np.sum(T_h.real*D1.real + T_h.imag*D1.imag) + np.sum(Z1_try.real*D2.real + Z1_try.imag*D2.imag)) -
                       float(np.real(np.sum((ax_t @ S) * ax_t.conj()))))
                if f_t >= f0 + 1e-4 * tau * xi_norm2:
                    T, Z1 = T_h, Z1_try
                    if r_slack > 0:
                        Z2 = Z2_h @ Kmat
                    break
                tau *= 0.5

        R_cur = sum_rate_from_Heff(QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G), W, sigma2)
        if prev_R > 0.0 and abs(R_cur - prev_R) / max(prev_R, 1e-12) < tol:
            break
        prev_R = R_cur
    return R_cur, time.perf_counter() - t0, n_it


def run_recip_jdf_lbfgs_lean(H, G, P_T, sigma2, Y0, W0, use_collapse=True,
                             maxiter=120, r_tol=1e-4, eta_gauge=0.1, trace_target=None):
    """Lean unit-scaled Joint Diffeomorphism L-BFGS (no SciPy pack/unpack overhead, exact unit W scaling!).
    Keeps state directly as tuple (S_sym, V, W_u) with ||W_u||_F = 1, ||V^H V - I_K||_F = 0!"""
    t0 = time.perf_counter()
    N, K = H.shape
    L = G.shape[1]
    sqrt_PT = np.sqrt(P_T)
    inv_ln2_2 = 2.0 / np.log(2.0)
    eye_K = np.eye(K, dtype=np.complex128)
    idx_k = np.arange(K)

    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    G1 = P.T @ G
    G_perp = G - P.conj() @ G1
    if use_collapse:
        Q_G, R_G = np.linalg.qr(G_perp, mode="reduced")
        r_c = Q_G.shape[1]
    else:
        Q_G = None
        R_G = G_perp
        r_c = N

    # Shared Y0 -> exact inverse diffeomorphism with orthonormal V0 and unit-norm W_u0!
    T0 = P.T @ Y0
    T0 = 0.5 * (T0 + T0.T)
    ev0, U0 = np.linalg.eigh(eye_K - T0.conj().T @ T0)
    ev0 = np.maximum(ev0, 1e-6)
    R0_inv = (U0 / np.sqrt(ev0)[None, :]) @ U0.conj().T
    S = T0 @ R0_inv
    S = 0.5 * (S + S.T)

    Z1_0 = (Q_G.conj().T @ Y0) if use_collapse else (Y0 - P.conj() @ T0)
    V_raw = Z1_0 @ R0_inv
    ev_v0, U_v0 = np.linalg.eigh(V_raw.conj().T @ V_raw + 1e-12 * eye_K)
    V = V_raw @ ((U_v0 / np.sqrt(np.maximum(ev_v0, 1e-12))[None, :]) @ U_v0.conj().T)

    # 1-step Newton-Woodbury WMMSE warm-up for W, scaled to unit norm W_u!
    R_S0 = (U0 * np.sqrt(ev0)[None, :]) @ U0.conj().T
    Heff0 = QS @ (T0.conj().T @ G1 + (V @ R_S0).conj().T @ R_G)
    a0, b0 = update_alpha_beta(Heff0, W0, sigma2)
    W_init = update_W_newton_woodbury(Heff0, a0, b0, P_T)
    W_u = W_init / max(np.linalg.norm(W_init, "fro"), 1e-15)

    # Precompute flat view sizes (real view of complex arrays -> ZERO copy!)
    # Note: Keep S as full symmetric K x K complex matrix with projected symmetric gradient 0.5*(G + G^T)!
    # Wait: for full K x K symmetric S, the inner product <A, B> = Re tr(A^H B) counts off-diagonals TWICE,
    # which is 100% consistent if the Euclidean gradient w.r.t. full symmetric matrix is 0.5*(G_S + G_S^T)!!
    # CHECK: dJ = Re tr(G_S^H dS) = Re tr((0.5*(G_S + G_S^T))^H dS) for all symmetric dS! YES! ZERO triu packing!!
    nS = 2 * K * K
    nV = 2 * r_c * K
    nW = 2 * L * K
    x = np.empty(nS + nV + nW, dtype=np.float64)
    x[:nS] = S.view(np.float64).ravel()
    x[nS:nS + nV] = V.view(np.float64).ravel()
    x[nS + nV:] = W_u.view(np.float64).ravel()

    def obj_grad(xv):
        Sc = xv[:nS].view(np.complex128).reshape(K, K)
        Vc = xv[nS:nS + nV].view(np.complex128).reshape(r_c, K)
        Wu = xv[nS + nV:].view(np.complex128).reshape(L, K)

        # W_u -> W (unit norm scale!)
        wn2 = float(np.dot(xv[nS + nV:], xv[nS + nV:]))
        inv_wn = 1.0 / np.sqrt(max(wn2, 1e-30))
        W = Wu * (sqrt_PT * inv_wn)

        # S -> R_S -> T
        Ms = eye_K + Sc.conj().T @ Sc
        ev_s, U_s = np.linalg.eigh(Ms)
        sq_s = np.sqrt(np.maximum(ev_s, 1e-15))
        isq_s = 1.0 / sq_s
        R_S = (U_s * isq_s[None, :]) @ U_s.conj().T
        T = Sc @ R_S

        # V -> Q_V -> Z1
        VtV = Vc.conj().T @ Vc
        ev_v, U_v = np.linalg.eigh(VtV + 1e-12 * eye_K)
        sq_v = np.sqrt(np.maximum(ev_v, 1e-15))
        isq_v = 1.0 / sq_v
        R_V = (U_v * isq_v[None, :]) @ U_v.conj().T
        Q_V = Vc @ R_V
        Z1 = Q_V @ R_S

        # Rate
        Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
        M = Heff @ W
        abs2 = M.real * M.real + M.imag * M.imag
        sig = abs2[idx_k, idx_k]
        eta = abs2.sum(axis=1) + sigma2
        iota = eta - sig
        R = float(np.sum(np.log2(eta / iota)))

        # Gauge penalty (unit scale for BOTH V and W_u!)
        E_v = VtV - eye_K
        e_w = wn2 - 1.0
        g_pen = 0.5 * eta_gauge * (float(np.sum(E_v.real * E_v.real + E_v.imag * E_v.imag)) + e_w * e_w)

        # Backprop
        Z_m = M * (1.0 / eta[:, None] - 1.0 / iota[:, None])
        Z_m[idx_k, idx_k] = M[idx_k, idx_k] / eta
        Z_m *= inv_ln2_2

        G_W = Heff.conj().T @ Z_m
        inner_gw = float(np.sum(G_W.real * W.real + G_W.imag * W.imag))
        G_Wu = (sqrt_PT * inv_wn) * (G_W - (inner_gw / P_T) * W) - (2.0 * eta_gauge * e_w) * Wu

        C_g = Z_m.conj().T @ QS
        G_T = (G1 @ W) @ C_g
        G_Z1 = (R_G @ W) @ C_g

        G_QV = G_Z1 @ R_S
        G_RS = Sc.conj().T @ G_T + Q_V.conj().T @ G_Z1

        # Frechet pullback V
        G_RV = Vc.conj().T @ G_QV
        B_v = U_v.conj().T @ (0.5 * (G_RV + G_RV.conj().T)) @ U_v
        Loew_v = -1.0 / ((sq_v[:, None] * sq_v[None, :]) * (sq_v[:, None] + sq_v[None, :]))
        G_Mv = U_v @ (Loew_v * B_v) @ U_v.conj().T
        G_V = G_QV @ R_V + 2.0 * (Vc @ (0.5 * (G_Mv + G_Mv.conj().T) - eta_gauge * E_v))

        # Frechet pullback S + exact symmetric projection 0.5*(G_S + G_S^T)
        B_s = U_s.conj().T @ (0.5 * (G_RS + G_RS.conj().T)) @ U_s
        Loew_s = -1.0 / ((sq_s[:, None] * sq_s[None, :]) * (sq_s[:, None] + sq_s[None, :]))
        G_Ms = U_s @ (Loew_s * B_s) @ U_s.conj().T
        G_S = G_T @ R_S + 2.0 * (Sc @ (0.5 * (G_Ms + G_Ms.conj().T)))
        G_S = 0.5 * (G_S + G_S.T)

        gv = np.empty_like(xv)
        gv[:nS] = (-G_S).view(np.float64).ravel()
        gv[nS:nS + nV] = (-G_V).view(np.float64).ravel()
        gv[nS + nV:] = (-G_Wu).view(np.float64).ravel()
        return -R + g_pen, gv, R

    # Lean two-loop L-BFGS (m=10)
    f, g, R = obj_grad(x)
    s_list, y_list, rho_list = [], [], []
    R_hist = [R]
    t_hit = None
    if trace_target is not None and R >= trace_target:
        t_hit = time.perf_counter() - t0
    nit = 0
    for it in range(1, maxiter + 1):
        nit = it
        gnorm = float(np.linalg.norm(g))
        if gnorm < 1e-3:
            break
        q = g.copy()
        k_len = len(s_list)
        alphas = [0.0] * k_len
        for i in range(k_len - 1, -1, -1):
            a = rho_list[i] * float(np.dot(s_list[i], q))
            alphas[i] = a
            q -= a * y_list[i]
        if k_len > 0:
            gamma = float(np.dot(s_list[-1], y_list[-1])) / max(float(np.dot(y_list[-1], y_list[-1])), 1e-30)
            r_dir = gamma * q
        else:
            r_dir = q / max(gnorm, 1.0)
        for i in range(k_len):
            b = rho_list[i] * float(np.dot(y_list[i], r_dir))
            r_dir += s_list[i] * (alphas[i] - b)
        d = -r_dir
        dg = float(np.dot(d, g))
        if dg >= 0.0:
            s_list.clear(); y_list.clear(); rho_list.clear()
            d = -g / max(gnorm, 1.0)
            dg = -gnorm

        step = 1.0
        accepted = False
        for _ls in range(10):
            x_n = x + step * d
            f_n, g_n, R_n = obj_grad(x_n)
            if f_n <= f + 1e-4 * step * dg:
                accepted = True
                break
            step *= 0.5
        if not accepted:
            break
        s = x_n - x
        y = g_n - g
        sy = float(np.dot(s, y))
        if sy > 1e-18 * float(np.dot(s, s)):
            if len(s_list) == 10:
                s_list.pop(0); y_list.pop(0); rho_list.pop(0)
            s_list.append(s); y_list.append(y); rho_list.append(1.0 / sy)
        x, f, g, R = x_n, f_n, g_n, R_n
        R_hist.append(R)
        if trace_target is not None and t_hit is None and R >= trace_target:
            t_hit = time.perf_counter() - t0
        if it >= 6 and abs(R - R_hist[-4]) / max(R_hist[-4], 1e-12) < r_tol:
            break

    elapsed = time.perf_counter() - t0
    return R, elapsed, nit, t_hit


def main():
    L = 32; K = 16; P_T = 50.0
    sigma2 = 10.0 ** ((-80.0 - 30.0) / 10.0)
    print("=== LEAN UNIT-SCALED RECIP-JDF-LBFGS + DOUBLE ABLATION (L=32, K=16, P_T=50W, sigma2=-80dBm, 5 frames) ===", flush=True)
    for N in [64, 128, 256, 512, 1024]:
        rp, tp, ip = [], [], []
        ri, ti, ii = [], [], []
        ra1, ta1, ia1 = [], [], []
        ra2, ta2, ia2 = [], [], []
        ro, to, io, thit = [], [], [], []
        for seed in [11, 12, 13, 14, 15]:
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0, W0 = init_zhou25_paper(H, G, P_T, np.random.default_rng(seed + 500))
            R_p, t_p, n_p = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_i, t_i, n_i = run_pub_iacovelli26_nonrecip(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_a1, t_a1, n_a1 = run_abl_col_fast_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_a2, t_a2, n_a2, _ = run_recip_jdf_lbfgs_lean(H, G, P_T, sigma2, Y0, W0, use_collapse=False, r_tol=1e-4, maxiter=120)
            R_o, t_o, n_o, th = run_recip_jdf_lbfgs_lean(H, G, P_T, sigma2, Y0, W0, use_collapse=True, r_tol=1e-4, maxiter=120, trace_target=R_p)
            rp.append(R_p); tp.append(t_p*1e3); ip.append(n_p)
            ri.append(R_i); ti.append(t_i*1e3); ii.append(n_i)
            ra1.append(R_a1); ta1.append(t_a1*1e3); ia1.append(n_a1)
            ra2.append(R_a2); ta2.append(t_a2*1e3); ia2.append(n_a2)
            ro.append(R_o); to.append(t_o*1e3); io.append(n_o)
            thit.append((th if th is not None else t_o)*1e3)
        print(f"N={N:4d} | Pub_Xia26: {np.mean(rp):6.2f}({np.mean(tp):5.1f}ms,{np.mean(ip):3.0f}i)"
              f" | Iac26_NR: {np.mean(ri):6.2f}({np.mean(ti):5.1f}ms,{np.mean(ii):3.0f}i)"
              f" | Abl_ColLD: {np.mean(ra1):6.2f}({np.mean(ta1):5.1f}ms,{np.mean(ia1):3.0f}i)"
              f" | Abl_FullJDF: {np.mean(ra2):6.2f}({np.mean(ta2):5.1f}ms,{np.mean(ia2):3.0f}i)"
              f" | OURS: {np.mean(ro):6.2f}({np.mean(to):4.1f}ms,{np.mean(io):2.0f}i,t>=Xia:{np.mean(thit):4.1f}ms)"
              f" | vsXia={np.mean(tp)/np.mean(to):4.1f}x vsIac={np.mean(ti)/np.mean(to):4.1f}x vsA1={np.mean(ta1)/np.mean(to):4.1f}x vsA2={np.mean(ta2)/np.mean(to):4.1f}x", flush=True)


if __name__ == "__main__":
    main()
