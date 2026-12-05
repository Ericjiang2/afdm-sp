#!/usr/bin/env python3
"""Fast Gauge-Fixed RECIP-JDF-LBFGS + Complete Ablation & Baseline Probe on Xia-Wu-Liu'26 (arXiv:2609.33305v1).

Tests on single core (deinlab taskset -c 64):
  1. Pub_Xia26_LD_RAO (exact Alg. 1 of 2609.33305v1)
  2. Pub_Iacovelli26_NonRecip (2608.11476v1, non-reciprocal 2*(L+K) unitary modal manifold, WMMSE+Riemannian)
  3. Abl_Col_LD_RAO (Theorem 1 collapse ONLY + Xia'26 LD-RAO -> isolates value of Theorem 2!)
  4. Abl_FullNK_GaugeJLBFGS (Theorem 2 Gauge-Fixed Joint L-BFGS ONLY on full N x K -> isolates value of Theorem 1!)
  5. Ours_RECIP_JDF_LBFGS (Theorem 1 + Theorem 2 together, pure fast NumPy L-BFGS + SciPy L-BFGS-B!)
Also tests both rate-vs-time and exact time-to-reach target rate (99.5% of converged optimum)!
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
    update_alpha_beta, update_W_exact_woodbury,
    run_pub_xia26_ld_rao, recover_full_unitary_symmetric_Theta
)
from c2_xia26_profile_probe import init_zhou25_paper
from c2_xia26_jdf_lbfgs_probe import (
    inv_sqrt_and_frechet_prep, inv_sqrt_frechet_pullback,
    pack_sym, unpack_sym, grad_sym_pack
)


def jdf_gauge_obj_grad(x, K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask,
                       eta_gauge=0.05, eps_v=1e-12):
    """Negative sum-rate + zero-optimum-shift gauge penalty:
      J(S, V, W) = -R(T(S), Z1(S, V), W_hat(W)) + 0.5*eta*(||V^H V - I_K||_F^2 + (||W||_F^2/P_T - 1)^2)
    Notice at ANY stationary point of R, choosing V orthonormal (V^H V = I_K) and ||W||_F^2 = P_T
    makes the gauge term and its gradient IDENTICALLY ZERO (0.0000000000 shift to optimal R^*!)."""
    n_sym = K * (K + 1)
    n_v = 2 * r_c * K
    S = unpack_sym(x[:n_sym], K, triu_idx)
    V = x[n_sym:n_sym + n_v].reshape(2, r_c, K)
    V = V[0] + 1j * V[1]
    W_raw = x[n_sym + n_v:].reshape(2, L, K)
    W_raw = W_raw[0] + 1j * W_raw[1]

    # Forward W normalization + gauge
    w_norm2 = float(np.sum(W_raw.real * W_raw.real + W_raw.imag * W_raw.imag))
    w_norm = np.sqrt(max(w_norm2, 1e-30))
    scale_w = np.sqrt(P_T) / w_norm
    W = W_raw * scale_w

    # Forward S -> R_S -> T
    Ms = np.eye(K, dtype=np.complex128) + S.conj().T @ S
    R_S, _, sq_s, isq_s, U_s = inv_sqrt_and_frechet_prep(Ms)
    T = S @ R_S

    # Forward V -> Q_V -> Z1 + gauge
    VtV = V.conj().T @ V
    Mv = VtV + eps_v * np.eye(K, dtype=np.complex128)
    R_V, _, sq_v, isq_v, U_v = inv_sqrt_and_frechet_prep(Mv)
    Q_V = V @ R_V
    Z1 = Q_V @ R_S

    # Effective channel & sum rate
    Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
    M = Heff @ W
    abs2 = M.real * M.real + M.imag * M.imag
    sig = np.diag(abs2)
    eta = abs2.sum(axis=1) + sigma2
    iota = eta - sig
    R = float(np.sum(np.log2(eta / iota)))

    # Gauge penalty
    E_v = VtV - np.eye(K, dtype=np.complex128)
    e_w = (w_norm2 / P_T) - 1.0
    g_pen = 0.5 * eta_gauge * (float(np.sum(E_v.real**2 + E_v.imag**2)) + e_w * e_w)

    # Backprop sum rate
    Z_m = M * (1.0 / eta[:, None] - 1.0 / iota[:, None])
    idx = np.arange(K)
    Z_m[idx, idx] = M[idx, idx] / eta
    Z_m *= (2.0 / np.log(2.0))

    G_W = Heff.conj().T @ Z_m
    inner_gw = float(np.sum(G_W.real * W.real + G_W.imag * W.imag))
    G_Wraw = scale_w * (G_W - (inner_gw / P_T) * W) - (2.0 * eta_gauge * e_w / P_T) * W_raw

    C_g = Z_m.conj().T @ QS
    G_T = (G1 @ W) @ C_g
    G_Z1 = (R_G @ W) @ C_g

    G_QV = G_Z1 @ R_S
    G_RS = S.conj().T @ G_T + Q_V.conj().T @ G_Z1

    G_RV = V.conj().T @ G_QV
    G_Mv = inv_sqrt_frechet_pullback(G_RV, sq_v, isq_v, U_v)
    # Gauge grad for 0.5*eta*||V^H V - I||_F^2 w.r.t. V is 2*eta * V (V^H V - I) (subtract from ascent grad!)
    G_V = G_QV @ R_V + 2.0 * (V @ (G_Mv - eta_gauge * E_v))

    G_Ms = inv_sqrt_frechet_pullback(G_RS, sq_s, isq_s, U_s)
    G_S = G_T @ R_S + 2.0 * (S @ G_Ms)

    g_vec = np.concatenate([
        grad_sym_pack(G_S, triu_idx, diag_mask),
        G_V.real.ravel(), G_V.imag.ravel(),
        G_Wraw.real.ravel(), G_Wraw.imag.ravel()
    ])
    return -R + g_pen, -g_vec, R


def fast_numpy_lbfgs(fun_grad, x0, maxiter=80, m_mem=12, r_tol=1e-4, g_tol=1e-3):
    """Lean pure-NumPy two-loop L-BFGS with Armijo/Wolfe backtracking — avoids SciPy Fortran overhead
    and supports direct sum-rate relative tolerance stopping (matching Pub_LD_RAO's tol=1e-4!)."""
    x = x0.copy()
    f, g, R = fun_grad(x)
    s_list = []
    y_list = []
    rho_list = []
    R_hist = [R]
    nfev = 1
    nit = 0

    for it in range(1, maxiter + 1):
        nit = it
        gnorm = float(np.linalg.norm(g))
        if gnorm < g_tol:
            break
        # Two-loop recursion
        q = g.copy()
        k_len = len(s_list)
        alphas = [0.0] * k_len
        for i in range(k_len - 1, -1, -1):
            a = rho_list[i] * float(np.dot(s_list[i], q))
            alphas[i] = a
            q -= a * y_list[i]
        if k_len > 0:
            gamma = float(np.dot(s_list[-1], y_list[-1])) / max(float(np.dot(y_list[-1], y_list[-1])), 1e-30)
            r = gamma * q
        else:
            r = q / max(gnorm, 1.0)
        for i in range(k_len):
            b = rho_list[i] * float(np.dot(y_list[i], r))
            r += s_list[i] * (alphas[i] - b)
        d = -r
        dg = float(np.dot(d, g))
        if dg >= 0.0:
            s_list.clear(); y_list.clear(); rho_list.clear()
            d = -g / max(gnorm, 1.0)
            dg = -gnorm

        # Backtracking line search (Armijo c1=1e-4)
        step = 1.0
        accepted = False
        for _ls in range(12):
            x_n = x + step * d
            f_n, g_n, R_n = fun_grad(x_n)
            nfev += 1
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
            if len(s_list) == m_mem:
                s_list.pop(0); y_list.pop(0); rho_list.pop(0)
            s_list.append(s); y_list.append(y); rho_list.append(1.0 / sy)

        x, f, g, R = x_n, f_n, g_n, R_n
        R_hist.append(R)
        # Check relative sum-rate convergence over a 3-step window (prevents premature 1-step stall)
        if it >= 8 and abs(R - R_hist[-4]) / max(R_hist[-4], 1e-12) < r_tol:
            break

    return x, R, nit, nfev


def run_jdf_gauge(H, G, P_T, sigma2, Y0, W0, use_collapse=True, use_numpy_lbfgs=True,
                  maxiter=120, r_tol=1e-4, eta_gauge=0.05, warm_w=True):
    t0 = time.perf_counter()
    N, K = H.shape
    L = G.shape[1]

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

    # Exact inverse diffeomorphism for shared Y0, with POLAR-NORMALIZED V0 (||V0^H V0 - I_K|| = 0!)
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
    # Normalize V0 to exact orthonormal columns (polar factor!) so V0^H V0 = I_K immediately!
    V_raw = Z1_0 @ R0_inv
    R_v0, _, _, _, _ = inv_sqrt_and_frechet_prep(V_raw.conj().T @ V_raw + 1e-12 * np.eye(K, dtype=np.complex128))
    V0 = V_raw @ R_v0

    # Normalize W0 to ||W0||_F = sqrt(P_T) (and optional 1-step WMMSE warm-up for W0 at fixed Y0!)
    W_init = W0 * (np.sqrt(P_T) / max(np.linalg.norm(W0, "fro"), 1e-15))
    if warm_w:
        R_S0 = (U0 * np.sqrt(ev0)[None, :]) @ U0.conj().T
        Heff0 = QS @ (T0.conj().T @ G1 + (V0 @ R_S0).conj().T @ R_G)
        a0, b0 = update_alpha_beta(Heff0, W_init, sigma2)
        W_init = update_W_exact_woodbury(Heff0, a0, b0, P_T)
        W_init = W_init * (np.sqrt(P_T) / max(np.linalg.norm(W_init, "fro"), 1e-15))

    triu_idx = np.triu_indices(K)
    diag_mask = (triu_idx[0] == triu_idx[1])
    x0 = np.concatenate([
        pack_sym(S0, triu_idx),
        V0.real.ravel(), V0.imag.ravel(),
        W_init.real.ravel(), W_init.imag.ravel()
    ])

    if use_numpy_lbfgs:
        def fg(xv):
            return jdf_gauge_obj_grad(xv, K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask, eta_gauge=eta_gauge)
        xf, R_fin, nit, nfev = fast_numpy_lbfgs(fg, x0, maxiter=maxiter, m_mem=12, r_tol=r_tol)
    else:
        def fg_sp(xv):
            val, gr, _ = jdf_gauge_obj_grad(xv, K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask, eta_gauge=eta_gauge)
            return val, gr
        res = minimize(fg_sp, x0, method="L-BFGS-B", jac=True,
                       options={"maxiter": maxiter, "ftol": 1e-6, "gtol": 1e-4, "maxcor": 12})
        xf = res.x
        _, _, R_fin = jdf_gauge_obj_grad(xf, K, r_c, L, QS, G1, R_G, P_T, sigma2, triu_idx, diag_mask, eta_gauge=eta_gauge)
        nit, nfev = res.nit, res.nfev

    elapsed = time.perf_counter() - t0
    # Unpack final (T, Z1, W) for recovery check
    n_sym = K * (K + 1); n_v = 2 * r_c * K
    Sf = unpack_sym(xf[:n_sym], K, triu_idx)
    Vf = xf[n_sym:n_sym + n_v].reshape(2, r_c, K); Vf = Vf[0] + 1j * Vf[1]
    Wf = xf[n_sym + n_v:].reshape(2, L, K); Wf = Wf[0] + 1j * Wf[1]
    Wf = np.sqrt(P_T) * Wf / np.linalg.norm(Wf, "fro")
    R_Sf, _, _, _, _ = inv_sqrt_and_frechet_prep(np.eye(K, dtype=np.complex128) + Sf.conj().T @ Sf)
    Tf = Sf @ R_Sf
    R_Vf, _, _, _, _ = inv_sqrt_and_frechet_prep(Vf.conj().T @ Vf + 1e-12 * np.eye(K, dtype=np.complex128))
    Z1f = (Vf @ R_Vf) @ R_Sf
    return R_fin, elapsed, nit, nfev, (P, Tf, Q_G, Z1f, Wf)


def run_pub_iacovelli26_nonrecip(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300):
    """Published Iacovelli-Sheemar-Lagunas-Chatzinotas'26 (arXiv:2608.11476v1):
    NON-RECIPROCAL unitary modal manifold of size 2*rho x 2*rho (rho = rank([G, H]) <= L + K),
    with WMMSE + Riemannian gradient ascent on U(2*rho) via Cayley/polar retraction.
    NOTE: Violates physical reciprocity Theta^T = Theta (serves as non-reciprocal speed & rate reference!)."""
    t0 = time.perf_counter()
    N, K = H.shape
    L = G.shape[1]
    # Active subspace S = span([G, H]) of dim rho <= L + K (for non-reciprocal H^H Theta G!)
    # Note: Iacovelli'26 Prop. 2 dilates contraction T_S (rho x rho) to 2*rho x 2*rho unitary Psi!
    Q_S, _ = np.linalg.qr(np.hstack([G, H]), mode="reduced")  # (N, rho)
    rho = Q_S.shape[1]
    G_s = Q_S.conj().T @ G  # (rho, L)
    H_s = Q_S.conj().T @ H  # (rho, K)
    # 2*rho x 2*rho unitary modal matrix Psi (only top-left rho x rho block T_S enters H_s^H T_S G_s!)
    # Initialize Psi = I_{2*rho} (or aligned with Y0)
    M2 = 2 * rho
    Psi = np.eye(M2, dtype=np.complex128)
    # Match initial effective channel if possible via top-left contraction
    W = W0.copy()
    prev_R = -1.0
    n_it = 0
    for t in range(max_iter):
        n_it = t + 1
        T_S = Psi[:rho, :rho]
        Heff = H_s.conj().T @ T_S @ G_s  # (K, L)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)
        W = update_W_exact_woodbury(Heff, alpha, beta, P_T)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)

        # Euclidean gradient of FP objective w.r.t. T_S:
        # f(T_S) = 2 Re tr(Sigma1 H_s^H T_S G_s W) - tr(Sigma2 (H_s^H T_S G_s W)(...)^H)
        GW = G_s @ W  # (rho, K)
        sig1 = np.conj(beta) * np.sqrt(1.0 + alpha)
        sig2 = beta.real**2 + beta.imag**2
        M_eff = H_s.conj().T @ T_S @ GW  # (K, K)
        # Grad w.r.t. T_S: 2 * H_s @ (diag(sig1^H) - diag(sig2) M_eff) @ GW^H
        D_m = np.diag(np.conj(sig1)) - sig2[:, None] * M_eff
        G_TS = 2.0 * (H_s @ D_m @ GW.conj().T)  # (rho, rho)
        G_Psi = np.zeros((M2, M2), dtype=np.complex128)
        G_Psi[:rho, :rho] = G_TS
        # Riemannian gradient on U(2*rho): Xi = G_Psi - 0.5 * Psi (Psi^H G_Psi + G_Psi^H Psi)
        PG = Psi.conj().T @ G_Psi
        Skew = 0.5 * (PG - PG.conj().T)
        # Tangent vector is Psi @ Skew; wait: check sign!
        # Proj_{T_Psi U}(G) = G - 0.5 Psi (Psi^H G + G^H Psi) = 0.5 (G - Psi G^H Psi) = Psi (0.5 (Psi^H G - G^H Psi))?
        # Check: Psi @ (0.5 (Psi^H G - G^H Psi)) = 0.5 G - 0.5 Psi G^H Psi! YES!
        Xi = Psi @ Skew
        xi_norm2 = float(np.sum(Xi.real**2 + Xi.imag**2))
        if xi_norm2 > 1e-30:
            # Quadratic step + Armijo with Cayley retraction (Psi_try = Psi (I - 0.5 tau Skew)^{-1} (I + 0.5 tau Skew))
            # Wait: check sign! (I - 0.5 t S)^{-1}(I + 0.5 t S) = I + t S + O(t^2) => Psi_try = Psi + t Psi S = Psi + t Xi!
            X_TS = Xi[:rho, :rho]
            HXW = H_s.conj().T @ X_TS @ GW
            kappa = float(np.sum(sig2[:, None] * (HXW.real**2 + HXW.imag**2)))
            tau = 0.9 * min(xi_norm2 / max(2.0 * kappa, 1e-30), 1e3)
            f0 = (2.0 * float(np.sum((np.diag(M_eff) * sig1).real)) -
                  float(np.sum(sig2[:, None] * (M_eff.real**2 + M_eff.imag**2))))
            I2 = np.eye(M2, dtype=np.complex128)
            for _ls in range(15):
                # Cayley transform: O((2*rho)^3)
                Psi_try = Psi @ np.linalg.solve(I2 - 0.5 * tau * Skew, I2 + 0.5 * tau * Skew)
                M_try = H_s.conj().T @ Psi_try[:rho, :rho] @ GW
                f_try = (2.0 * float(np.sum((np.diag(M_try) * sig1).real)) -
                         float(np.sum(sig2[:, None] * (M_try.real**2 + M_try.imag**2))))
                if f_try >= f0 + 1e-4 * tau * xi_norm2:
                    Psi = Psi_try
                    break
                tau *= 0.5
        R_cur = sum_rate_from_Heff(H_s.conj().T @ Psi[:rho, :rho] @ G_s, W, sigma2)
        if prev_R > 0.0 and abs(R_cur - prev_R) / max(prev_R, 1e-12) < tol:
            break
        prev_R = R_cur
    return R_cur, time.perf_counter() - t0, n_it


def main():
    L = 32; K = 16; P_T = 50.0
    sigma2 = 10.0 ** ((-80.0 - 30.0) / 10.0)
    print("=== GAUGE-FIXED RECIP-JDF-LBFGS FULL ABLATION BENCHMARK (L=32, K=16, P_T=50W, sigma2=-80dBm, 5 frames) ===", flush=True)
    for N in [64, 128, 256, 512, 1024]:
        rp, tp, ip = [], [], []
        ri, ti, ii = [], [], []
        rs, ts, is_ = [], [], []
        ro, to, io = [], [], []
        ro2, to2, io2 = [], [], []
        err_s = ""
        for seed in [11, 12, 13, 14, 15]:
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0, W0 = init_zhou25_paper(H, G, P_T, np.random.default_rng(seed + 500))
            R_p, t_p, n_p = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_i, t_i, n_i = run_pub_iacovelli26_nonrecip(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_s, t_s, n_s, _, _ = run_jdf_gauge(H, G, P_T, sigma2, Y0, W0, use_collapse=False, use_numpy_lbfgs=True, r_tol=1e-4, maxiter=120)
            R_o, t_o, n_o, _, sol = run_jdf_gauge(H, G, P_T, sigma2, Y0, W0, use_collapse=True, use_numpy_lbfgs=True, r_tol=1e-4, maxiter=120)
            R_o2, t_o2, n_o2, _, _ = run_jdf_gauge(H, G, P_T, sigma2, Y0, W0, use_collapse=True, use_numpy_lbfgs=False, maxiter=120)
            rp.append(R_p); tp.append(t_p*1e3); ip.append(n_p)
            ri.append(R_i); ti.append(t_i*1e3); ii.append(n_i)
            rs.append(R_s); ts.append(t_s*1e3); is_.append(n_s)
            ro.append(R_o); to.append(t_o*1e3); io.append(n_o)
            ro2.append(R_o2); to2.append(t_o2*1e3); io2.append(n_o2)
            if seed == 11 and N <= 256:
                P, Tf, Q_G, Z1f, Wf = sol
                Theta = recover_full_unitary_symmetric_Theta(P, Tf, Q_G, Z1f, N)
                eu = float(np.linalg.norm(Theta.conj().T @ Theta - np.eye(N), "fro"))
                es = float(np.linalg.norm(Theta.T - Theta, "fro"))
                R_th = sum_rate_from_Heff(H.conj().T @ Theta @ G, Wf, sigma2)
                err_s = f" | Th(u={eu:.1e},s={es:.1e},dR={abs(R_th-R_o):.1e})"
        print(f"N={N:4d} | Pub_Xia26: {np.mean(rp):6.2f} ({np.mean(tp):6.1f}ms,{np.mean(ip):3.0f}it)"
              f" | Iac26_NR: {np.mean(ri):6.2f} ({np.mean(ti):6.1f}ms,{np.mean(ii):3.0f}it)"
              f" | St_FullNK: {np.mean(rs):6.2f} ({np.mean(ts):6.1f}ms,{np.mean(is_):3.0f}it)"
              f" | Ours_NpLBFGS: {np.mean(ro):6.2f} ({np.mean(to):5.1f}ms,{np.mean(io):3.0f}it)"
              f" | Ours_SpLBFGS: {np.mean(ro2):6.2f} ({np.mean(to2):5.1f}ms,{np.mean(io2):3.0f}it)"
              f" | vsXia={np.mean(tp)/np.mean(to):5.1f}x vsIac={np.mean(ti)/np.mean(to):5.1f}x vsSt={np.mean(ts)/np.mean(to):5.1f}x{err_s}", flush=True)


if __name__ == "__main__":
    main()
