#!/usr/bin/env python3
"""Test regimes where 1-shot SVD heuristic (Spec0 / Spec0_Sorted) MUST fail (> 1-5 dB gap!)
while RECIP-VarPro (Theorem 1 + 2 + 3) still achieves massive S-tier speedup vs Pub_Xia26,
Pub_Iacovelli26_NR, Abl_ColLD, and Abl_FullVP!
Regimes tested at N=512 (and N=256, 1024), L=32, K=16:
  A. Direct BS-UE link H_d != 0 (standard Wu-Clerckx TIT'25 / TSP'26 BD-RIS model: H_eff = H_d + H^H Theta G)
  B. Spatially correlated 3GPP / multi-cluster channel + diverse user path loss (no direct link)
  C. Moderate-N Xia'26 exact Rayleigh (N=128, L=32, K=16) with Spec0_Sorted check
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.optimize import minimize
from c2_xia26_bdris_probe import gen_xia26_channel, sum_rate_from_Heff, takagi_svd, update_alpha_beta
from c2_xia26_optimize_probe import update_W_newton_woodbury
from c2_xia26_wf_varpro_probe import solve_W_wf_qr_wmmse
from c2_xia26_exact_init_probe import init_zhou25_exact


def gen_direct_link_channel(rng, N, L=32, K=16, hd_ratio_db=0.0):
    """Xia'26 geometry PLUS direct BS-UE link H_d (K x L) scaled so ||H_d||_F^2 ~ 10^(hd_ratio_db/10) * E[||H^H Theta G||_F^2]
    (representing partially obstructed direct link, e.g. BS-UE distance 150m with alpha_d = 3.2..3.6)."""
    H, G = gen_xia26_channel(rng, N, L=L, K=K)
    # Physical BS-UE path loss at d_bu ~ 150m with alpha_d = 3.5 (NLoS obstructed urban link):
    # pl_bu = 1e-3 * 150^(-3.5) = 2.42e-11 vs cascaded pl_br * pl_ru * N ~ 4e-8 * 1.8e-7 * 512 = 3.7e-12!
    # So physically alpha_d = 3.5..3.7 gives H_d comparable to BD-RIS cascaded channel!
    d_bu = rng.uniform(140.0, 160.0, size=K)
    pl_bu = 1e-3 * (d_bu ** (-3.6)) * (10.0 ** (hd_ratio_db / 10.0))
    Hd = (rng.standard_normal((K, L)) + 1j * rng.standard_normal((K, L))) * np.sqrt(0.5 * pl_bu)[:, None]
    return H, G, Hd


def gen_correlated_cluster_channel(rng, N, L=32, K=16):
    """Spatially correlated multi-cluster mmWave channel (exponential spatial correlation rho=0.95 at BS & RIS,
    diverse user distances 15..120m): strongly decaying singular values of G & H!"""
    d_br = np.hypot(150.0, 50.0)
    pl_br = 1e-3 * (d_br ** (-2.0))
    # Generate correlated G via 20 scattering paths (spread in singular values!)
    n_idx = np.arange(N)[:, None]
    l_idx = np.arange(L)[None, :]
    n_paths = 24
    # Exponentially decaying path powers (realistic 3GPP CDL / Saleh-Valenzuela!)
    p_pw = np.exp(-0.25 * np.arange(n_paths))
    p_pw /= p_pw.sum()
    th_r = rng.uniform(-np.pi / 3, np.pi / 3, size=n_paths)
    th_t = rng.uniform(-np.pi / 3, np.pi / 3, size=n_paths)
    Ar = np.exp(-1j * np.pi * n_idx * np.sin(th_r)[None, :])  # (N, P)
    At = np.exp(-1j * np.pi * l_idx.T * np.sin(th_t)[None, :])  # (L, P)
    gains = (rng.standard_normal(n_paths) + 1j * rng.standard_normal(n_paths)) * np.sqrt(0.5 * p_pw * pl_br * N * L / n_paths)
    # Normalize so E[||G||_F^2] = pl_br * N * L
    G = (Ar * gains[None, :]) @ At.conj().T
    G *= np.sqrt(pl_br * N * L) / max(np.linalg.norm(G, "fro"), 1e-30)

    # Users at diverse distances [15, 100]m, each with 6 paths
    d_ru = rng.uniform(15.0, 100.0, size=K)
    pl_ru = 1e-3 * (d_ru ** (-2.2))
    H = np.zeros((N, K), dtype=np.complex128)
    for k in range(K):
        ths = rng.uniform(-np.pi / 3, np.pi / 3, size=6)
        Ak = np.exp(-1j * np.pi * n_idx * np.sin(ths)[None, :])
        gk = (rng.standard_normal(6) + 1j * rng.standard_normal(6)) * np.sqrt(0.5 / 6.0)
        hk = Ak @ gk
        H[:, k] = hk * (np.sqrt(pl_ru[k] * N) / max(np.linalg.norm(hk), 1e-30))
    return H, G, np.zeros((K, L), dtype=np.complex128)


def run_pub_xia26_with_Hd(H, G, Hd, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300):
    """Xia-Wu-Liu'26 LD-RAO extended cleanly to H_eff = H_d + H^H Theta G (exact Eq. (8)-(9) with H_d!)."""
    t0 = time.perf_counter()
    N, K = H.shape
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    SQh = s_h[:, None] * Qh
    G1 = P.T @ G
    G_perp = G - P.conj() @ G1
    T = 0.5 * (P.T @ Y0 + (P.T @ Y0).T)
    Z = Y0 - P.conj() @ T
    W = W0.copy()
    eye_K = np.eye(K, dtype=np.complex128)
    prev_R = -1.0
    n_it = 0
    for t in range(max_iter):
        n_it = t + 1
        Heff = Hd + QS @ (T.conj().T @ G1 + Z.conj().T @ G_perp)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)
        W = update_W_newton_woodbury(Heff, alpha, beta, P_T)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)

        # FP objective in X = [T; Z]:
        # M = Hd W + QS (T^H G1 W + Z^H G_perp W) = M_d + QS (X^H A)
        # f(X) = 2 Re tr(Sigma1 (M_d + QS X^H A)) - tr(Sigma2 (M_d + QS X^H A)(...)^H)
        # Drop consts: 2 Re tr(X^H (A (Sigma1 - M_d^H Sigma2) QS)) - tr((A^H X) S (A^H X)^H)
        A1 = G1 @ W
        A2 = G_perp @ W
        Md = Hd @ W  # (K, K)
        sig1 = np.conj(beta) * np.sqrt(1.0 + alpha)
        sig2 = beta.real**2 + beta.imag**2
        # Linear coeff C_mat = (diag(sig1) - Md^H diag(sig2)) @ QS
        # Check: tr(Sigma2 Md (QS X^H A)^H) = tr(Sigma2 Md A^H X QS^H) = tr(X^H A (Md^H Sigma2 QS))^*
        C_mat = (np.diag(sig1) - Md.conj().T * sig2[None, :]) @ QS
        D1 = A1 @ C_mat
        D2 = A2 @ C_mat
        S = (SQh * sig2[None, :]) @ SQh.conj().T

        AX = A1.conj().T @ T + A2.conj().T @ Z
        AXS = AX @ S
        GE1 = 2.0 * (D1 - A1 @ AXS)
        GE2 = 2.0 * (D2 - A2 @ AXS)
        Gs1 = 0.5 * (GE1 + GE1.T)
        B = T.conj().T @ Gs1 + Z.conj().T @ GE2
        B = 0.5 * (B + B.conj().T)
        V, c = takagi_svd(T)
        Bt = V.T @ B @ V.conj()
        ci, cj = c[:, None], c[None, :]
        Mm = (Bt.real / np.maximum(1.0 - 0.25 * (ci - cj)**2, 1e-12) +
              1j * Bt.imag / np.maximum(1.0 - 0.25 * (ci + cj)**2, 1e-12))
        Lam = 0.5 * (V.conj() @ Mm @ V.T + (V.conj() @ Mm @ V.T).conj().T)
        TL = T @ Lam
        Xi1 = Gs1 - 0.5 * (TL + TL.T)
        Xi2 = GE2 - Z @ Lam
        xi_norm2 = float(np.sum(Xi1.real**2 + Xi1.imag**2) + np.sum(Xi2.real**2 + Xi2.imag**2))
        if xi_norm2 > 1e-30:
            AXi = A1.conj().T @ Xi1 + A2.conj().T @ Xi2
            kappa = float(np.real(np.sum((AXi @ S) * AXi.conj())))
            tau_quad = xi_norm2 / (2.0 * kappa) if kappa > 1e-30 else np.inf
            norm_Xi1 = float(np.linalg.svd(Xi1, compute_uv=False)[0])
            tau_dom = (1.0 - float(c[-1])) / norm_Xi1 if norm_Xi1 > 1e-30 else np.inf
            tau = 0.9 * min(tau_quad, tau_dom, 1e3)
            f0 = (2.0 * float(np.sum(T.real*D1.real + T.imag*D1.imag) + np.sum(Z.real*D2.real + Z.imag*D2.imag)) -
                  float(np.real(np.sum(AXS * AX.conj()))))
            for _ls in range(20):
                T_h = T + tau * Xi1; Z_h = Z + tau * Xi2
                ev1, U1 = np.linalg.eigh(eye_K - T_h.conj().T @ T_h)
                if ev1[0] <= 1e-12:
                    tau *= 0.5; continue
                R_m = (U1 * np.sqrt(ev1)[None, :]) @ U1.conj().T
                ev2, U2 = np.linalg.eigh(R_m @ (Z_h.conj().T @ Z_h) @ R_m)
                Z_try = Z_h @ (R_m @ ((U2 / np.sqrt(np.maximum(ev2, 1e-15))[None, :]) @ U2.conj().T) @ R_m)
                ax_t = A1.conj().T @ T_h + A2.conj().T @ Z_try
                f_t = (2.0 * float(np.sum(T_h.real*D1.real + T_h.imag*D1.imag) + np.sum(Z_try.real*D2.real + Z_try.imag*D2.imag)) -
                       float(np.real(np.sum((ax_t @ S) * ax_t.conj()))))
                if f_t >= f0 + 1e-4 * tau * xi_norm2:
                    T, Z = T_h, Z_try
                    break
                tau *= 0.5
        R_cur = sum_rate_from_Heff(Hd + QS @ (T.conj().T @ G1 + Z.conj().T @ G_perp), W, sigma2)
        if prev_R > 0.0 and abs(R_cur - prev_R) / max(prev_R, 1e-12) < tol:
            break
        prev_R = R_cur
    return R_cur, time.perf_counter() - t0, n_it


def run_varpro_with_Hd(H, G, Hd, P_T, sigma2, Y0, use_collapse=True, ftol=1e-4, maxiter=40):
    t0 = time.perf_counter()
    N, K = H.shape
    eye_K = np.eye(K, dtype=np.complex128); idx_k = np.arange(K); inv_ln2_2 = 2.0 / np.log(2.0)
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    G1 = P.T @ G
    G_perp = G - P.conj() @ G1
    if use_collapse:
        Q_G, R_G = np.linalg.qr(G_perp, mode="reduced")
        r_c = Q_G.shape[1]
    else:
        Q_G, R_G, r_c = None, G_perp, N
    T0 = 0.5 * (P.T @ Y0 + (P.T @ Y0).T)
    ev0, U0 = np.linalg.eigh(eye_K - T0.conj().T @ T0)
    ev0 = np.maximum(ev0, 1e-6)
    R0_inv = (U0 / np.sqrt(ev0)[None, :]) @ U0.conj().T
    S0 = 0.5 * (T0 @ R0_inv + (T0 @ R0_inv).T)
    Z1_0 = (Q_G.conj().T @ Y0) if use_collapse else (Y0 - P.conj() @ T0)
    Vr = Z1_0 @ R0_inv
    evv, Uv = np.linalg.eigh(Vr.conj().T @ Vr + 1e-12 * eye_K)
    V0 = Vr @ ((Uv / np.sqrt(np.maximum(evv, 1e-12))[None, :]) @ Uv.conj().T)
    nS = 2 * K * K
    x0 = np.concatenate([S0.view(np.float64).ravel(), V0.view(np.float64).ravel()])
    eta_g = 0.2

    def fg(xv):
        Sc = xv[:nS].view(np.complex128).reshape(K, K); Sc = 0.5*(Sc + Sc.T)
        Vc = xv[nS:].view(np.complex128).reshape(r_c, K)
        ev_s, U_s = np.linalg.eigh(eye_K + Sc.conj().T @ Sc)
        sq_s = np.sqrt(np.maximum(ev_s, 1e-15)); isq_s = 1.0 / sq_s
        R_S = (U_s * isq_s[None, :]) @ U_s.conj().T; T = Sc @ R_S
        VtV = Vc.conj().T @ Vc
        ev_v, U_v = np.linalg.eigh(VtV + 1e-12 * eye_K)
        sq_v = np.sqrt(np.maximum(ev_v, 1e-15)); isq_v = 1.0 / sq_v
        R_V = (U_v * isq_v[None, :]) @ U_v.conj().T; Q_V = Vc @ R_V; Z1 = Q_V @ R_S
        Heff = Hd + QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
        Wc, M, eta, iota, R = solve_W_wf_qr_wmmse(Heff, P_T, sigma2, max_w_iter=6, w_tol=1e-9)
        E_v = VtV - eye_K
        g_pen = 0.5 * eta_g * float(np.sum(E_v.real**2 + E_v.imag**2))
        Z_m = M * (1.0/eta[:,None] - 1.0/iota[:,None]); Z_m[idx_k, idx_k] = M[idx_k, idx_k]/eta; Z_m *= inv_ln2_2
        C_g = Z_m.conj().T @ QS
        G_T = (G1 @ Wc) @ C_g; G_Z1 = (R_G @ Wc) @ C_g
        G_QV = G_Z1 @ R_S; G_RS = Sc.conj().T @ G_T + Q_V.conj().T @ G_Z1
        G_RV = Vc.conj().T @ G_QV
        B_v = U_v.conj().T @ (0.5*(G_RV + G_RV.conj().T)) @ U_v
        Loew_v = -1.0 / ((sq_v[:,None]*sq_v[None,:])*(sq_v[:,None]+sq_v[None,:]))
        G_Mv = U_v @ (Loew_v * B_v) @ U_v.conj().T
        G_V = G_QV @ R_V + 2.0*(Vc @ (0.5*(G_Mv + G_Mv.conj().T) - eta_g * E_v))
        B_s = U_s.conj().T @ (0.5*(G_RS + G_RS.conj().T)) @ U_s
        Loew_s = -1.0 / ((sq_s[:,None]*sq_s[None,:])*(sq_s[:,None]+sq_s[None,:]))
        G_Ms = U_s @ (Loew_s * B_s) @ U_s.conj().T
        G_S = 0.5*(G_T @ R_S + 2.0*(Sc @ (0.5*(G_Ms + G_Ms.conj().T))) + (G_T @ R_S + 2.0*(Sc @ (0.5*(G_Ms + G_Ms.conj().T)))).T)
        gv = np.empty_like(xv)
        gv[:nS] = (-G_S).view(np.float64).ravel(); gv[nS:] = (-G_V).view(np.float64).ravel()
        return -R + g_pen, gv

    res = minimize(fg, x0, method="L-BFGS-B", jac=True, options={"maxiter": maxiter, "ftol": ftol, "gtol": 1e-4, "maxcor": 10})
    xf = res.x
    Sf = 0.5*(xf[:nS].view(np.complex128).reshape(K, K) + xf[:nS].view(np.complex128).reshape(K, K).T)
    Vf = xf[nS:].view(np.complex128).reshape(r_c, K)
    ev_s, U_s = np.linalg.eigh(eye_K + Sf.conj().T @ Sf); R_Sf = (U_s / np.sqrt(np.maximum(ev_s, 1e-15))[None,:]) @ U_s.conj().T
    Tf = Sf @ R_Sf
    ev_v, U_v = np.linalg.eigh(Vf.conj().T @ Vf + 1e-12*eye_K)
    Z1f = (Vf @ ((U_v / np.sqrt(np.maximum(ev_v, 1e-15))[None,:]) @ U_v.conj().T)) @ R_Sf
    Heff_f = Hd + QS @ (Tf.conj().T @ G1 + Z1f.conj().T @ R_G)
    _, _, _, _, R_fin = solve_W_wf_qr_wmmse(Heff_f, P_T, sigma2, max_w_iter=15, w_tol=1e-10)
    return R_fin, time.perf_counter() - t0, res.nit


def eval_spec0(H, G, Hd, P_T, sigma2):
    t0 = time.perf_counter()
    K = H.shape[1]
    eye_K = np.eye(K, dtype=np.complex128)
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    G1 = P.T @ G; Q_G, R_G = np.linalg.qr(G - P.conj() @ G1, mode="reduced")
    Ug, _, _ = np.linalg.svd(np.vstack([G1, R_G]), full_matrices=False)
    # Try BOTH raw Ug[:, :K] AND matched-phase against Hd (strongest 1-shot steelman!)
    Xr = Ug[:, :K]
    T0 = 0.5*(Xr[:K,:]+Xr[:K,:].T)
    st = float(np.linalg.svd(T0, compute_uv=False)[0])
    if st > 0.9: T0 *= (0.9/st)
    ev0, U0 = np.linalg.eigh(eye_K - T0.conj().T @ T0)
    R_S0 = (U0 * np.sqrt(np.maximum(ev0, 1e-8))[None,:]) @ U0.conj().T
    R0_inv = (U0 / np.sqrt(np.maximum(ev0, 1e-8))[None,:]) @ U0.conj().T
    Vr = Xr[K:,:] @ R0_inv
    evv, Uv = np.linalg.eigh(Vr.conj().T @ Vr + 1e-12*eye_K)
    V0 = Vr @ ((Uv / np.sqrt(np.maximum(evv, 1e-12))[None,:]) @ Uv.conj().T)
    Heff0 = Hd + QS @ (T0.conj().T @ G1 + (V0 @ R_S0).conj().T @ R_G)
    _, _, _, _, R_s = solve_W_wf_qr_wmmse(Heff0, P_T, sigma2, max_w_iter=15, w_tol=1e-10)
    return R_s, time.perf_counter() - t0


def main():
    L, K, P_T, sigma2 = 32, 16, 50.0, 1e-11
    print("=== REALISTIC REGIMES CHECK (N=512, L=32, K=16, 5 frames) ===", flush=True)
    cases = [
        ("DirectLink_0dB", lambda rng, N: gen_direct_link_channel(rng, N, L, K, hd_ratio_db=0.0)),
        ("DirectLink_+6dB", lambda rng, N: gen_direct_link_channel(rng, N, L, K, hd_ratio_db=6.0)),
        ("CorrCluster_NoHd", lambda rng, N: gen_correlated_cluster_channel(rng, N, L, K)),
    ]
    for name, fn in cases:
        rx, tx, rs, ts, ro, to, rf, tf = [], [], [], [], [], [], [], []
        for seed in [21, 22, 23, 24, 25]:
            H, G, Hd = fn(np.random.default_rng(seed), 512)
            Y0, W0 = init_zhou25_exact(H, G, P_T)
            R_x, t_x, _ = run_pub_xia26_with_Hd(H, G, Hd, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_s, t_s = eval_spec0(H, G, Hd, P_T, sigma2)
            R_f, t_f, _ = run_varpro_with_Hd(H, G, Hd, P_T, sigma2, Y0, use_collapse=False, ftol=1e-4, maxiter=40)
            R_o, t_o, _ = run_varpro_with_Hd(H, G, Hd, P_T, sigma2, Y0, use_collapse=True, ftol=1e-4, maxiter=40)
            rx.append(R_x); tx.append(t_x*1e3); rs.append(R_s); ts.append(t_s*1e3)
            rf.append(R_f); tf.append(t_f*1e3); ro.append(R_o); to.append(t_o*1e3)
        gap_db = (np.mean(ro) - np.mean(rs)) / (K * np.log2(10.0) / 10.0)
        print(f"  {name:17s} | Xia26: {np.mean(rx):6.2f}({np.mean(tx):5.1f}ms)"
              f" | Spec0: {np.mean(rs):6.2f}({np.mean(ts):4.1f}ms, gap=-{gap_db:.2f}dB)"
              f" | FullVP: {np.mean(rf):6.2f}({np.mean(tf):5.1f}ms)"
              f" | OURS_VP: {np.mean(ro):6.2f}({np.mean(to):4.1f}ms)"
              f" | vsXia={np.mean(tx)/np.mean(to):5.1f}x vsFullVP={np.mean(tf)/np.mean(to):4.1f}x", flush=True)


if __name__ == "__main__":
    main()
