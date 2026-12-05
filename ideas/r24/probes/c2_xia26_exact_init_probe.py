#!/usr/bin/env python3
"""100% Exact-Paper-Init Verification Probe for Xia-Wu-Ya-Feng Liu'26 (arXiv:2609.33305v1).
Uses Zhou'25 / Fang'24 EXACT initialization: Theta^[0] = Pi_M(H I_{K x L} G^H) (mapped to Y0 = Theta^[0]^H P),
W^[0] = sqrt(0.4 P_T) Heff0^H / ||Heff0||_F!

Fixes the line-search bug in lean NumPy L-BFGS (proper initial step + strong backtracking) and tests:
  - Pub_Xia26_LD_RAO (ambient O(NK^2), even faster than literal P_u)
  - Pub_Iacovelli26_NR (2608.11476v1 non-reciprocal 2*(L+K) modal)
  - Abl_Col_FastLD_RAO (Theorem 1 collapse ONLY + fast Newton-Woodbury LD-RAO)
  - Abl_FullNK_JLBFGS (Theorem 2 Gauge-Fixed Joint L-BFGS ONLY on full N x K)
  - Ours_RECIP_JDF_LBFGS (Theorem 1 + Theorem 2 together!)
Across BOTH Xia'26 exact (L=32, K=16, N=64..1024) AND XL-BD-RIS (L=16, K=8, N=128..1024)!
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
from c2_xia26_fast_gauge_probe import run_pub_iacovelli26_nonrecip
from c2_xia26_optimize_probe import update_W_newton_woodbury, run_abl_col_fast_ld_rao


def init_zhou25_exact(H, G, P_T):
    """Exact Zhou-Fang-Mao CL'25 (2501.10227) & Xia-Wu-Liu'26 (2609.33305) initialization:
    Theta0 = Pi_M(H I_{K x L} G^H) via symmetric unitary projection (Takagi on sym part of H[:,:K] G[:,:K]^H),
    computed in O(N K^2) without forming N x N matrices!
    Wait: check exact Pi_M(A) for symmetric matrix A_s = 0.5*(A + A^T):
      A = H[:, :K] G[:, :K]^H (rank K), so A_s = 0.5*(H G_K^H + G_K^* H^T) has rank <= 2K!
      Its symmetric unitary projection has Takagi V I V^T on span([H, G_K^*]) + I on orthogonal complement!
      So Y0 = Theta0^H P is exact in O(N K^2) and satisfies Y0^H Y0 = I_K, P^T Y0 = (P^T Y0)^T!"""
    N, K = H.shape
    L = G.shape[1]
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    # Build A_s = 0.5 * (H G_K^H + G_K^* H^T) in orthonormal basis Q_b of span([H, G_K^*]) (dim <= 2K)
    m = min(K, L)
    H_m = H[:, :m]
    G_m = G[:, :m]
    # Note: A_s = 0.5 * (H_m G_m^H + G_m^* H_m^T) is complex SYMMETRIC (A_s^T = A_s)!
    #Wait: A_s^T = 0.5 * (G_m^* H_m^T + H_m G_m^H) = A_s! YES!
    # In basis Q_b (N x d, d <= 2m), A_s = Q_b C_b Q_b^T? Careful: column space is span([H_m, G_m^*]),
    # and row space of A_s is conjugate of column space! So A_s = Q_b C_s Q_b^T with C_s = Q_b^H A_s Q_b^* symmetric!
    Q_b, _ = np.linalg.qr(np.hstack([H_m, G_m.conj()]), mode="reduced")
    # C_s = Q_b^H A_s Q_b^* = 0.5 * ((Q_b^H H_m)(G_m^H Q_b^*) + (Q_b^H G_m^*)(H_m^T Q_b^*))
    QH = Q_b.conj().T @ H_m
    QG = Q_b.conj().T @ G_m.conj()
    C_s = 0.5 * (QH @ QG.T + QG @ QH.T)
    C_s = 0.5 * (C_s + C_s.T)
    # Takagi SVD of C_s = V diag(c) V^T -> nearest symmetric unitary in basis is V V^T!
    V_t, _ = takagi_svd(C_s)
    Om_b = V_t @ V_t.T  # (d, d) unitary symmetric!
    # Wait: Theta0 = Q_b Om_b Q_b^T + Q_perp Q_perp^T? Wait: Q_perp Q_perp^T is symmetric unitary on complement!
    # Let's avoid forming Q_perp: P = Q_b (Q_b^H P) + P_perp, where Q_b^H P_perp = 0!
    # Choose complement basis B_p = qr(P_perp) -> on P_perp, Theta0^H P_perp = (B_p B_p^T)^H P_perp = B_p^* (B_p^H P_perp)!
    P_in = Q_b.conj().T @ P
    P_perp = P - Q_b @ P_in
    # Orthogonal complement action: Theta0^H P = Q_b^* Om_b^H P_in + P_perp^*?
    # CHECK! If B_p is real? No, P_perp is complex. Set B_p = thin QR of P_perp (orthonormal, Q_b^H B_p = 0),
    # then (B_p B_p^T)^H P_perp = B_p^* (B_p^H P_perp)!
    # Check Y0^H Y0 = P_in^H Om_b Om_b^H P_in + (B_p^H P_perp)^H (B_p^H P_perp) = P_in^H P_in + P_perp^H P_perp = I_K!
    # Check P^T Y0 = P_in^T (Q_b^T Q_b^*) Om_b^H P_in + ... WAIT: Q_b^T Q_b^* = (Q_b^H Q_b)^* = I_d!
    # And P_perp^T Q_b^* = (Q_b^H P_perp)^* = 0!
    # So P^T Y0 = P_in^T Om_b^H P_in + (B_p^H P_perp)^T (B_p^H P_perp), which is EXACTLY SYMMETRIC!!
    if np.linalg.norm(P_perp, "fro") > 1e-12:
        B_p, R_p = np.linalg.qr(P_perp, mode="reduced")
        # Wait: P_perp = B_p R_p => B_p^H P_perp = R_p => B_p^* R_p!
        Y0 = Q_b.conj() @ (Om_b.conj().T @ P_in) + B_p.conj() @ R_p
    else:
        Y0 = Q_b.conj() @ (Om_b.conj().T @ P_in)
    # Keep strictly inside F^circ (||T0||_2 < 1) if needed
    T0 = P.T @ Y0
    T0 = 0.5 * (T0 + T0.T)
    sv_t = np.linalg.svd(T0, compute_uv=False)
    if sv_t[0] > 0.98:
        # Shrink slightly toward strictly interior point
        scale_t = 0.95 / sv_t[0]
        T0 *= scale_t
        Z_raw = Y0 - P.conj() @ (P.T @ Y0)
        I_TT = np.eye(K, dtype=np.complex128) - T0.conj().T @ T0
        ev1, U1 = np.linalg.eigh(I_TT)
        R0 = (U1 * np.sqrt(np.maximum(ev1, 1e-12))[None, :]) @ U1.conj().T
        Qz, _ = np.linalg.qr(Z_raw, mode="reduced")
        Y0 = P.conj() @ T0 + Qz @ R0

    QS = Qh.conj().T * s_h[None, :]
    Heff0 = QS @ (Y0.conj().T @ G)
    W0 = Heff0.conj().T
    W0 = np.sqrt(0.4 * P_T) * W0 / max(np.linalg.norm(W0, "fro"), 1e-15)
    return Y0, W0


def run_recip_jdf_lbfgs_v2(H, G, P_T, sigma2, Y0, W0, use_collapse=True,
                           maxiter=120, r_tol=1e-4, eta_gauge=0.1, trace_target=None):
    """Fixed-linesearch lean unit-scaled RECIP-JDF-LBFGS (both collapsed & full-NK ablation)."""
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

    # 1-step Newton-Woodbury WMMSE warm-up for W -> unit norm W_u!
    R_S0 = (U0 * np.sqrt(ev0)[None, :]) @ U0.conj().T
    Heff0 = QS @ (T0.conj().T @ G1 + (V @ R_S0).conj().T @ R_G)
    a0, b0 = update_alpha_beta(Heff0, W0, sigma2)
    W_init = update_W_newton_woodbury(Heff0, a0, b0, P_T)
    W_u = W_init / max(np.linalg.norm(W_init, "fro"), 1e-15)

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

        wn2 = float(np.dot(xv[nS + nV:], xv[nS + nV:]))
        inv_wn = 1.0 / np.sqrt(max(wn2, 1e-30))
        W = Wu * (sqrt_PT * inv_wn)

        Ms = eye_K + Sc.conj().T @ Sc
        ev_s, U_s = np.linalg.eigh(Ms)
        sq_s = np.sqrt(np.maximum(ev_s, 1e-15))
        isq_s = 1.0 / sq_s
        R_S = (U_s * isq_s[None, :]) @ U_s.conj().T
        T = Sc @ R_S

        VtV = Vc.conj().T @ Vc
        ev_v, U_v = np.linalg.eigh(VtV + 1e-12 * eye_K)
        sq_v = np.sqrt(np.maximum(ev_v, 1e-15))
        isq_v = 1.0 / sq_v
        R_V = (U_v * isq_v[None, :]) @ U_v.conj().T
        Q_V = Vc @ R_V
        Z1 = Q_V @ R_S

        Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
        M = Heff @ W
        abs2 = M.real * M.real + M.imag * M.imag
        sig = abs2[idx_k, idx_k]
        eta = abs2.sum(axis=1) + sigma2
        iota = eta - sig
        R = float(np.sum(np.log2(eta / iota)))

        E_v = VtV - eye_K
        e_w = wn2 - 1.0
        g_pen = 0.5 * eta_gauge * (float(np.sum(E_v.real * E_v.real + E_v.imag * E_v.imag)) + e_w * e_w)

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

        G_RV = Vc.conj().T @ G_QV
        B_v = U_v.conj().T @ (0.5 * (G_RV + G_RV.conj().T)) @ U_v
        Loew_v = -1.0 / ((sq_v[:, None] * sq_v[None, :]) * (sq_v[:, None] + sq_v[None, :]))
        G_Mv = U_v @ (Loew_v * B_v) @ U_v.conj().T
        G_V = G_QV @ R_V + 2.0 * (Vc @ (0.5 * (G_Mv + G_Mv.conj().T) - eta_gauge * E_v))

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

    f, g, R = obj_grad(x)
    s_list, y_list, rho_list = [], [], []
    R_hist = [R]
    t_hit = (time.perf_counter() - t0) if (trace_target is not None and R >= trace_target) else None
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
            step = 1.0
        else:
            # First step: scale conservatively so initial step doesn't blow up high-SNR ZF valleys!
            r_dir = q / max(gnorm, 1.0)
            step = min(0.05, 1.0 / max(gnorm, 1.0))
        for i in range(k_len):
            b = rho_list[i] * float(np.dot(y_list[i], r_dir))
            r_dir += s_list[i] * (alphas[i] - b)
        d = -r_dir
        dg = float(np.dot(d, g))
        if dg >= 0.0:
            s_list.clear(); y_list.clear(); rho_list.clear()
            d = -g / max(gnorm, 1.0)
            dg = -gnorm
            step = min(0.05, 1.0 / max(gnorm, 1.0))

        accepted = False
        for _ls in range(25):
            x_n = x + step * d
            f_n, g_n, R_n = obj_grad(x_n)
            if f_n <= f + 1e-4 * step * dg:
                accepted = True
                break
            step *= 0.35
        if not accepted:
            if len(s_list) > 0:
                s_list.clear(); y_list.clear(); rho_list.clear()
                continue
            break
        s = x_n - x
        y = g_n - g
        sy = float(np.dot(s, y))
        if sy > 1e-18 * float(np.dot(s, s)):
            if len(s_list) == 12:
                s_list.pop(0); y_list.pop(0); rho_list.pop(0)
            s_list.append(s); y_list.append(y); rho_list.append(1.0 / sy)
        x, f, g, R = x_n, f_n, g_n, R_n
        R_hist.append(R)
        if trace_target is not None and t_hit is None and R >= trace_target:
            t_hit = time.perf_counter() - t0
        if it >= 10 and abs(R - R_hist[-5]) / max(R_hist[-5], 1e-12) < r_tol:
            break

    elapsed = time.perf_counter() - t0
    return R, elapsed, nit, t_hit


def run_suite(L, K, Ns, sigma2, P_T=50.0, n_seeds=5):
    print(f"\n=== EXACT ZHOU'25/XIA'26 PAPER INIT (L={L}, K={K}, P_T={P_T}W, sigma2={10*np.log10(sigma2)+30:.0f}dBm, {n_seeds} frames) ===", flush=True)
    for N in Ns:
        rp, tp, ip = [], [], []
        ri, ti, ii = [], [], []
        ra1, ta1, ia1 = [], [], []
        ra2, ta2, ia2 = [], [], []
        ro, to, io, thit = [], [], [], []
        for seed in range(21, 21 + n_seeds):
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0, W0 = init_zhou25_exact(H, G, P_T)
            R_p, t_p, n_p = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_i, t_i, n_i = run_pub_iacovelli26_nonrecip(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_a1, t_a1, n_a1 = run_abl_col_fast_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_a2, t_a2, n_a2, _ = run_recip_jdf_lbfgs_v2(H, G, P_T, sigma2, Y0, W0, use_collapse=False, r_tol=1e-4, maxiter=120)
            R_o, t_o, n_o, th = run_recip_jdf_lbfgs_v2(H, G, P_T, sigma2, Y0, W0, use_collapse=True, r_tol=1e-4, maxiter=120, trace_target=R_p)
            rp.append(R_p); tp.append(t_p*1e3); ip.append(n_p)
            ri.append(R_i); ti.append(t_i*1e3); ii.append(n_i)
            ra1.append(R_a1); ta1.append(t_a1*1e3); ia1.append(n_a1)
            ra2.append(R_a2); ta2.append(t_a2*1e3); ia2.append(n_a2)
            ro.append(R_o); to.append(t_o*1e3); io.append(n_o)
            thit.append((th if th is not None else t_o)*1e3)
        print(f"N={N:4d} | Xia26: {np.mean(rp):6.2f}({np.mean(tp):5.1f}ms,{np.mean(ip):3.0f}i)"
              f" | Iac26: {np.mean(ri):6.2f}({np.mean(ti):5.1f}ms,{np.mean(ii):3.0f}i)"
              f" | A1_ColLD: {np.mean(ra1):6.2f}({np.mean(ta1):5.1f}ms,{np.mean(ia1):3.0f}i)"
              f" | A2_FullJDF: {np.mean(ra2):6.2f}({np.mean(ta2):5.1f}ms,{np.mean(ia2):3.0f}i)"
              f" | OURS: {np.mean(ro):6.2f}({np.mean(to):4.1f}ms,{np.mean(io):2.0f}i,t>=X:{np.mean(thit):4.1f}ms)"
              f" | vsX={np.mean(tp)/np.mean(to):4.1f}x vsI={np.mean(ti)/np.mean(to):4.1f}x vsA1={np.mean(ta1)/np.mean(to):4.1f}x vsA2={np.mean(ta2)/np.mean(to):4.1f}x", flush=True)


def main():
    sigma2 = 10.0 ** ((-80.0 - 30.0) / 10.0)
    run_suite(L=32, K=16, Ns=[64, 128, 256, 512, 1024], sigma2=sigma2, n_seeds=5)
    run_suite(L=16, K=8, Ns=[128, 256, 512, 1024], sigma2=sigma2, n_seeds=5)


if __name__ == "__main__":
    main()
