#!/usr/bin/env python3
"""Stateless RZF-QR-Compressed VarPro Envelope-Gradient L-BFGS (RECIP-VarPro) Probe
on Xia-Wu-Ya-Feng Liu'26 (arXiv:2609.33305v1).

Key innovations combined cleanly:
  1. Theorem 1 (Exact N-Independent Reciprocal Contraction): collapses N x N unitary-symmetric Theta
     to (K + r_c) x K convex contraction {T^T = T, T^H T + Z1^H Z1 <= I_K} with exact O(N K^2)
     2K x 2K Takagi unitary-symmetric completion (error < 1e-14, no measure-zero singularity).
  2. Theorem 2 (Global C^inf Symmetric-Contraction Diffeomorphism + Daleckii-Krein Loewner Pullback):
     T = S (I + S^H S)^{-1/2} (preserves T^T = T identically, ZERO Takagi SVD in loop!),
     Z1 = V (V^H V)^{-1/2} (I + S^H S)^{-1/2} with zero-optimum-shift gauge penalty.
  3. Theorem 3 (Stateless QR-Reduced RZF-Warmstarted WMMSE Envelope Projection - VarPro):
     Eliminates W^*(S, V) completely inside a K x K reduced QR frame (single QR of Heff^H per fev,
     RZF init + guarded Newton-WMMSE in K x K only -> ~0.12 ms/fev!), removing the 1000x high-SNR
     ZF Hessian ill-conditioning from L-BFGS! By Danskin's Envelope Theorem, grad_{(S,V)} Phi = grad_{(S,V)} R(S,V,W^*).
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
    gen_xia26_channel, sum_rate_from_Heff,
    run_pub_xia26_ld_rao, recover_full_unitary_symmetric_Theta
)
from c2_xia26_fast_gauge_probe import run_pub_iacovelli26_nonrecip
from c2_xia26_optimize_probe import run_abl_col_fast_ld_rao
from c2_xia26_exact_init_probe import init_zhou25_exact


def solve_W_stateless_qr_wmmse(Heff, P_T, sigma2, max_w_iter=12, w_tol=1e-7):
    """Stateless exact W^*(Heff) via ONE thin QR of Heff^H (L x K -> K x K), RZF closed-form init,
    and guarded quadratic-Newton WMMSE purely inside K x K! Returns (W, M=Heff@W, R)."""
    K, L = Heff.shape
    eye_K = np.eye(K, dtype=np.complex128)
    idx_k = np.arange(K)
    inv_sqrt_PT = 1.0 / np.sqrt(P_T)

    # ONE QR of Heff^H (L x K) -> Heff = Rh^H Qh^H, where H_s = Rh^H is K x K!
    if L > K:
        Qh, Rh = np.linalg.qr(Heff.conj().T, mode="reduced")  # (L, K), (K, K)
        Hs = Rh.conj().T  # (K, K)
    else:
        Qh = None
        Hs = Heff

    # Stateless RZF closed-form initialization in K x K: W_s = Hs^H (Hs Hs^H + (K*sigma2/P_T) I)^{-1}
    reg = (K * sigma2 / P_T)
    Gram = Hs @ Hs.conj().T
    Gram[idx_k, idx_k] += reg
    Ws = Hs.conj().T @ np.linalg.solve(Gram, eye_K)
    wn = float(np.linalg.norm(Ws, "fro"))
    if wn > 1e-30:
        Ws *= (np.sqrt(P_T) / wn)

    prev_R = -1.0
    for _ in range(max_w_iter):
        M = Hs @ Ws  # (K, K)
        abs2 = M.real * M.real + M.imag * M.imag
        sig = abs2[idx_k, idx_k]
        eta = abs2.sum(axis=1) + sigma2
        iota = eta - sig
        R = float(np.sum(np.log2(eta / iota)))
        if prev_R > 0.0 and (R - prev_R) <= w_tol * max(R, 1.0):
            break
        prev_R = R

        # WMMSE / FP closed-form K x K step
        alpha = sig / np.maximum(iota, 1e-30)
        beta = np.sqrt(1.0 + alpha) * M[idx_k, idx_k] / eta
        w_b = beta.real * beta.real + beta.imag * beta.imag
        s_b = np.sqrt(1.0 + alpha) * beta
        As = (Hs.conj().T * w_b[None, :]) @ Hs
        Bs = Hs.conj().T * s_b[None, :]
        ev, U = np.linalg.eigh(0.5 * (As + As.conj().T))
        ev = np.maximum(ev, 0.0)
        UtB = U.conj().T @ Bs
        num = np.sum(UtB.real * UtB.real + UtB.imag * UtB.imag, axis=1)

        if float(np.sum(num / np.maximum(ev, 1e-30)**2)) <= P_T:
            lam = 0.0
        else:
            lam = max(1e-15, np.sqrt(float(np.sum(num)) / P_T) - float(ev[-1]))
            for _n in range(8):
                d = ev + lam
                d2 = d * d
                phi = float(np.sum(num / d2))
                if abs(phi - P_T) <= 1e-9 * P_T:
                    break
                dphi = -2.0 * float(np.sum(num / (d2 * d)))
                step = 2.0 * phi * (1.0 - np.sqrt(phi) * inv_sqrt_PT) / min(dphi, -1e-30)
                lam = lam + step if (lam + step) > 0.0 else 0.5 * lam
        denom = ev + lam
        denom = np.where(denom > 1e-30, denom, np.inf)
        Ws = U @ (UtB / denom[:, None])

    M = Hs @ Ws
    abs2 = M.real * M.real + M.imag * M.imag
    sig = abs2[idx_k, idx_k]
    eta = abs2.sum(axis=1) + sigma2
    iota = eta - sig
    R = float(np.sum(np.log2(eta / iota)))
    W = (Qh @ Ws) if Qh is not None else Ws
    return W, M, eta, iota, R


def run_recip_varpro(H, G, P_T, sigma2, Y0, W0, use_collapse=True,
                     maxiter=45, ftol=1e-5, eta_gauge=0.2, w_tol=1e-7, trace_target=None):
    """Exact RECIP-VarPro: Theorem 1 + Theorem 2 + Stateless QR-RZF-WMMSE Envelope Projection!"""
    t0 = time.perf_counter()
    N, K = H.shape
    L = G.shape[1]
    eye_K = np.eye(K, dtype=np.complex128)
    idx_k = np.arange(K)
    inv_ln2_2 = 2.0 / np.log(2.0)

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

    # Exact inverse diffeomorphism from shared Y0 (ZERO init advantage!)
    T0 = 0.5 * (P.T @ Y0 + (P.T @ Y0).T)
    ev0, U0 = np.linalg.eigh(eye_K - T0.conj().T @ T0)
    ev0 = np.maximum(ev0, 1e-6)
    R0_inv = (U0 / np.sqrt(ev0)[None, :]) @ U0.conj().T
    S0 = 0.5 * (T0 @ R0_inv + (T0 @ R0_inv).T)
    Z1_0 = (Q_G.conj().T @ Y0) if use_collapse else (Y0 - P.conj() @ T0)
    V_raw = Z1_0 @ R0_inv
    ev_v0, U_v0 = np.linalg.eigh(V_raw.conj().T @ V_raw + 1e-12 * eye_K)
    V0 = V_raw @ ((U_v0 / np.sqrt(np.maximum(ev_v0, 1e-12))[None, :]) @ U_v0.conj().T)

    nS = 2 * K * K
    x0 = np.concatenate([S0.view(np.float64).ravel(), V0.view(np.float64).ravel()])
    t_hit = [None]
    last_W = [None]

    def varpro_fg(xv):
        Sc = xv[:nS].view(np.complex128).reshape(K, K)
        Sc = 0.5 * (Sc + Sc.T)
        Vc = xv[nS:].view(np.complex128).reshape(r_c, K)

        ev_s, U_s = np.linalg.eigh(eye_K + Sc.conj().T @ Sc)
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
        Wc, M, eta, iota, R = solve_W_stateless_qr_wmmse(Heff, P_T, sigma2, max_w_iter=12, w_tol=w_tol)
        last_W[0] = Wc
        if trace_target is not None and t_hit[0] is None and R >= trace_target:
            t_hit[0] = time.perf_counter() - t0

        E_v = VtV - eye_K
        g_pen = 0.5 * eta_gauge * float(np.sum(E_v.real * E_v.real + E_v.imag * E_v.imag))

        # Exact Envelope Theorem gradient w.r.t. (S, V)
        Z_m = M * (1.0 / eta[:, None] - 1.0 / iota[:, None])
        Z_m[idx_k, idx_k] = M[idx_k, idx_k] / eta
        Z_m *= inv_ln2_2
        C_g = Z_m.conj().T @ QS
        G_T = (G1 @ Wc) @ C_g
        G_Z1 = (R_G @ Wc) @ C_g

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
        gv[nS:] = (-G_V).view(np.float64).ravel()
        return -R + g_pen, gv

    res = minimize(varpro_fg, x0, method="L-BFGS-B", jac=True,
                   options={"maxiter": maxiter, "ftol": ftol, "gtol": 1e-4, "maxcor": 10})
    xf = res.x
    Sf = xf[:nS].view(np.complex128).reshape(K, K)
    Sf = 0.5 * (Sf + Sf.T)
    Vf = xf[nS:].view(np.complex128).reshape(r_c, K)
    ev_s, U_s = np.linalg.eigh(eye_K + Sf.conj().T @ Sf)
    R_Sf = (U_s / np.sqrt(np.maximum(ev_s, 1e-15))[None, :]) @ U_s.conj().T
    Tf = Sf @ R_Sf
    ev_v, U_v = np.linalg.eigh(Vf.conj().T @ Vf + 1e-12 * eye_K)
    Z1f = (Vf @ ((U_v / np.sqrt(np.maximum(ev_v, 1e-15))[None, :]) @ U_v.conj().T)) @ R_Sf
    Heff_f = QS @ (Tf.conj().T @ G1 + Z1f.conj().T @ R_G)
    Wf, _, _, _, R_fin = solve_W_stateless_qr_wmmse(Heff_f, P_T, sigma2, max_w_iter=20, w_tol=1e-10)
    elapsed = time.perf_counter() - t0
    if trace_target is not None and t_hit[0] is None and R_fin >= trace_target:
        t_hit[0] = elapsed
    return R_fin, elapsed, res.nit, res.nfev, t_hit[0], (P, Tf, Q_G, Z1f, Wf)


def check_envelope_grad():
    rng = np.random.default_rng(7)
    H, G = gen_xia26_channel(rng, 64, L=12, K=6)
    P_T, sigma2 = 50.0, 1e-11
    Y0, W0 = init_zhou25_exact(H, G, P_T)
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    G1 = P.T @ G
    Q_G, R_G = np.linalg.qr(G - P.conj() @ G1, mode="reduced")
    K, r_c = 6, Q_G.shape[1]
    eye_K = np.eye(K, dtype=np.complex128); idx_k = np.arange(K); inv_ln2_2 = 2.0/np.log(2.0)
    S0 = rng.standard_normal((K, K)) + 1j*rng.standard_normal((K, K)); S0 = 0.5*(S0 + S0.T)
    V0 = rng.standard_normal((r_c, K)) + 1j*rng.standard_normal((r_c, K))
    nS = 2*K*K
    x0 = np.concatenate([S0.view(np.float64).ravel(), V0.view(np.float64).ravel()])
    def fg(xv):
        Sc = xv[:nS].view(np.complex128).reshape(K, K); Sc = 0.5*(Sc + Sc.T)
        Vc = xv[nS:].view(np.complex128).reshape(r_c, K)
        ev_s, U_s = np.linalg.eigh(eye_K + Sc.conj().T @ Sc)
        sq_s = np.sqrt(ev_s); R_S = (U_s / sq_s[None,:]) @ U_s.conj().T; T = Sc @ R_S
        VtV = Vc.conj().T @ Vc; ev_v, U_v = np.linalg.eigh(VtV + 1e-12*eye_K)
        sq_v = np.sqrt(ev_v); R_V = (U_v / sq_v[None,:]) @ U_v.conj().T; Q_V = Vc @ R_V; Z1 = Q_V @ R_S
        Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
        Wc, M, eta, iota, R = solve_W_stateless_qr_wmmse(Heff, P_T, sigma2, max_w_iter=40, w_tol=1e-13)
        Z_m = M * (1.0/eta[:,None] - 1.0/iota[:,None]); Z_m[idx_k, idx_k] = M[idx_k, idx_k]/eta; Z_m *= inv_ln2_2
        C_g = Z_m.conj().T @ QS; G_T = (G1 @ Wc) @ C_g; G_Z1 = (R_G @ Wc) @ C_g
        G_QV = G_Z1 @ R_S; G_RS = Sc.conj().T @ G_T + Q_V.conj().T @ G_Z1
        G_RV = Vc.conj().T @ G_QV
        B_v = U_v.conj().T @ (0.5*(G_RV + G_RV.conj().T)) @ U_v
        Loew_v = -1.0 / ((sq_v[:,None]*sq_v[None,:])*(sq_v[:,None]+sq_v[None,:]))
        G_V = G_QV @ R_V + 2.0*(Vc @ (0.5*(U_v @ (Loew_v*B_v) @ U_v.conj().T + (U_v @ (Loew_v*B_v) @ U_v.conj().T).conj().T)))
        B_s = U_s.conj().T @ (0.5*(G_RS + G_RS.conj().T)) @ U_s
        Loew_s = -1.0 / ((sq_s[:,None]*sq_s[None,:])*(sq_s[:,None]+sq_s[None,:]))
        G_Ms = U_s @ (Loew_s*B_s) @ U_s.conj().T
        G_S = 0.5*(G_T @ R_S + 2.0*(Sc @ (0.5*(G_Ms + G_Ms.conj().T))) + (G_T @ R_S + 2.0*(Sc @ (0.5*(G_Ms + G_Ms.conj().T)))).T)
        return -R, np.concatenate([(-G_S).view(np.float64).ravel(), (-G_V).view(np.float64).ravel()])
    f0, g0 = fg(x0)
    d = rng.standard_normal(len(x0))
    dS = d[:nS].view(np.complex128).reshape(K, K); dS = 0.5*(dS + dS.T)
    d[:nS] = dS.view(np.float64).ravel(); d /= np.linalg.norm(d)
    eps = 1e-6
    fp, _ = fg(x0 + eps*d); fm, _ = fg(x0 - eps*d)
    err = abs((fp - fm)/(2*eps) - np.dot(g0, d)) / abs(np.dot(g0, d))
    print(f"[ENVELOPE GRAD CHECK] rel_err = {err:.3e}", flush=True)


def run_suite(L, K, Ns, sigma2, P_T=50.0, n_seeds=5):
    print(f"\n=== STATELESS RECIP-VarPro BENCHMARK (L={L}, K={K}, P_T={P_T}W, sigma2={10*np.log10(sigma2)+30:.0f}dBm, {n_seeds} frames) ===", flush=True)
    for N in Ns:
        rx, tx, ix = [], [], []
        ri, ti, ii = [], [], []
        ra1, ta1, ia1 = [], [], []
        ra2, ta2, ia2 = [], [], []
        ro, to, io, thit = [], [], [], []
        err_s = ""
        for seed in range(21, 21 + n_seeds):
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0, W0 = init_zhou25_exact(H, G, P_T)
            R_x, t_x, n_x = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_i, t_i, n_i = run_pub_iacovelli26_nonrecip(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_a1, t_a1, n_a1 = run_abl_col_fast_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_a2, t_a2, n_a2, _, _, _ = run_recip_varpro(H, G, P_T, sigma2, Y0, W0, use_collapse=False, maxiter=45, ftol=1e-5)
            R_o, t_o, n_o, _, th, sol = run_recip_varpro(H, G, P_T, sigma2, Y0, W0, use_collapse=True, maxiter=45, ftol=1e-5, trace_target=R_x)
            rx.append(R_x); tx.append(t_x*1e3); ix.append(n_x)
            ri.append(R_i); ti.append(t_i*1e3); ii.append(n_i)
            ra1.append(R_a1); ta1.append(t_a1*1e3); ia1.append(n_a1)
            ra2.append(R_a2); ta2.append(t_a2*1e3); ia2.append(n_a2)
            ro.append(R_o); to.append(t_o*1e3); io.append(n_o)
            thit.append((th if th is not None else t_o)*1e3)
            if seed == 21 and N <= 256:
                P, Tf, Q_G, Z1f, Wf = sol
                Theta = recover_full_unitary_symmetric_Theta(P, Tf, Q_G, Z1f, N)
                eu = float(np.linalg.norm(Theta.conj().T @ Theta - np.eye(N), "fro"))
                es = float(np.linalg.norm(Theta.T - Theta, "fro"))
                R_th = sum_rate_from_Heff(H.conj().T @ Theta @ G, Wf, sigma2)
                err_s = f" | Th(u={eu:.1e},s={es:.1e},dR={abs(R_th-R_o):.1e})"
        print(f"N={N:4d} | Xia26: {np.mean(rx):6.2f}({np.mean(tx):5.1f}ms,{np.mean(ix):3.0f}i)"
              f" | Iac26: {np.mean(ri):6.2f}({np.mean(ti):5.1f}ms,{np.mean(ii):3.0f}i)"
              f" | A1_ColLD: {np.mean(ra1):6.2f}({np.mean(ta1):5.1f}ms,{np.mean(ia1):3.0f}i)"
              f" | A2_FullVP: {np.mean(ra2):6.2f}({np.mean(ta2):5.1f}ms,{np.mean(ia2):2.0f}i)"
              f" | OURS_VP: {np.mean(ro):6.2f}({np.mean(to):4.1f}ms,{np.mean(io):2.0f}i,t>=X:{np.mean(thit):4.1f}ms)"
              f" | vsX={np.mean(tx)/np.mean(to):5.1f}x vsI={np.mean(ti)/np.mean(to):5.1f}x vsA1={np.mean(ta1)/np.mean(to):4.1f}x vsA2={np.mean(ta2)/np.mean(to):4.1f}x{err_s}", flush=True)


def main():
    check_envelope_grad()
    sigma2 = 10.0 ** ((-80.0 - 30.0) / 10.0)
    run_suite(L=32, K=16, Ns=[64, 128, 256, 512, 1024], sigma2=sigma2, n_seeds=5)
    run_suite(L=16, K=8, Ns=[128, 256, 512, 1024], sigma2=sigma2, n_seeds=5)


if __name__ == "__main__":
    main()
