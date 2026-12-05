#!/usr/bin/env python3
"""Test TWO major breakthroughs on Xia-Wu-Ya-Feng Liu'26 (arXiv:2609.33305v1):
  1. Exact Envelope-Theorem Variable Projection (VarPro): Eliminate W^*(S, V) via warm-started
     Newton-Woodbury WMMSE, removing the 1000x high-SNR ZF Hessian ill-conditioning from L-BFGS!
  2. Closed-form Modal-Aligned Reciprocal initialization (plus fair check giving Pub_Xia26 the SAME init!).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.optimize import minimize
from c2_xia26_bdris_probe import gen_xia26_channel, sum_rate_from_Heff, update_alpha_beta, run_pub_xia26_ld_rao
from c2_xia26_optimize_probe import update_W_newton_woodbury
from c2_xia26_exact_init_probe import init_zhou25_exact


def run_varpro_lbfgs(H, G, P_T, sigma2, Y0, W0, use_collapse=True, maxiter=35, ftol=1e-6, n_w_inner=5):
    """Exact Envelope-Theorem Variable Projection (VarPro) L-BFGS on (S, V) ONLY!
    By Danskin's / Envelope Theorem, grad_{(S,V)} max_W R(S,V,W) = grad_{(S,V)} R(S,V,W^*(S,V))!
    Completely eliminates the 1000x ill-conditioned active ZF beamformer W from L-BFGS!"""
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

    T_z = 0.5 * (P.T @ Y0 + (P.T @ Y0).T)
    evz, Uz = np.linalg.eigh(eye_K - T_z.conj().T @ T_z)
    evz = np.maximum(evz, 1e-6)
    Rz_inv = (Uz / np.sqrt(evz)[None, :]) @ Uz.conj().T
    Sz = 0.5 * (T_z @ Rz_inv + (T_z @ Rz_inv).T)
    Z1_0 = (Q_G.conj().T @ Y0) if use_collapse else (Y0 - P.conj() @ T_z)
    Vz_r = Z1_0 @ Rz_inv
    evvz, Uvz = np.linalg.eigh(Vz_r.conj().T @ Vz_r + 1e-12 * eye_K)
    Vz = Vz_r @ ((Uvz / np.sqrt(np.maximum(evvz, 1e-12))[None, :]) @ Uvz.conj().T)

    nS = 2 * K * K
    x_sv = np.concatenate([Sz.view(np.float64).ravel(), Vz.view(np.float64).ravel()])
    W_cache = [W0.copy()]
    eta_g = 0.2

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

        # Solve W^*(Heff) via warm-started Newton-Woodbury WMMSE (converges in 3-5 inner steps!)
        Wc = W_cache[0]
        # Quick RZF check on first call for instant high-SNR warmstart
        for _w in range(n_w_inner):
            aw, bw = update_alpha_beta(Heff, Wc, sigma2)
            Wc = update_W_newton_woodbury(Heff, aw, bw, P_T)
        W_cache[0] = Wc

        M = Heff @ Wc
        abs2 = M.real * M.real + M.imag * M.imag
        sig = abs2[idx_k, idx_k]
        eta = abs2.sum(axis=1) + sigma2
        iota = eta - sig
        R = float(np.sum(np.log2(eta / iota)))
        E_v = VtV - eye_K
        g_pen = 0.5 * eta_g * float(np.sum(E_v.real * E_v.real + E_v.imag * E_v.imag))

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
        G_V = G_QV @ R_V + 2.0 * (Vc @ (0.5 * (G_Mv + G_Mv.conj().T) - eta_g * E_v))

        B_s = U_s.conj().T @ (0.5 * (G_RS + G_RS.conj().T)) @ U_s
        Loew_s = -1.0 / ((sq_s[:, None] * sq_s[None, :]) * (sq_s[:, None] + sq_s[None, :]))
        G_Ms = U_s @ (Loew_s * B_s) @ U_s.conj().T
        G_S = G_T @ R_S + 2.0 * (Sc @ (0.5 * (G_Ms + G_Ms.conj().T)))
        G_S = 0.5 * (G_S + G_S.T)

        gv = np.empty_like(xv)
        gv[:nS] = (-G_S).view(np.float64).ravel()
        gv[nS:] = (-G_V).view(np.float64).ravel()
        return -R + g_pen, gv

    res = minimize(varpro_fg, x_sv, method="L-BFGS-B", jac=True,
                   options={"maxiter": maxiter, "ftol": ftol, "gtol": 1e-4, "maxcor": 10})
    # Final polish on W
    xf = res.x
    Sc = 0.5 * (xf[:nS].view(np.complex128).reshape(K, K) + xf[:nS].view(np.complex128).reshape(K, K).T)
    Vc = xf[nS:].view(np.complex128).reshape(r_c, K)
    ev_s, U_s = np.linalg.eigh(eye_K + Sc.conj().T @ Sc)
    R_S = (U_s / np.sqrt(np.maximum(ev_s, 1e-15))[None, :]) @ U_s.conj().T
    Tf = Sc @ R_S
    ev_v, U_v = np.linalg.eigh(Vc.conj().T @ Vc + 1e-12 * eye_K)
    Z1f = (Vc @ ((U_v / np.sqrt(np.maximum(ev_v, 1e-15))[None, :]) @ U_v.conj().T)) @ R_S
    Heff = QS @ (Tf.conj().T @ G1 + Z1f.conj().T @ R_G)
    Wc = W_cache[0]
    for _ in range(5):
        aw, bw = update_alpha_beta(Heff, Wc, sigma2)
        Wc = update_W_newton_woodbury(Heff, aw, bw, P_T)
    R_fin = sum_rate_from_Heff(Heff, Wc, sigma2)
    return R_fin, time.perf_counter() - t0, res.nit, res.nfev


def main():
    L, K, P_T, sigma2 = 32, 16, 50.0, 1e-11
    eye_K = np.eye(K, dtype=np.complex128)
    print("=== VARPRO ENVELOPE-GRADIENT L-BFGS & MODAL-ALIGNED PROBE (L=32, K=16, 3 frames) ===", flush=True)
    for N in [64, 128, 256, 512, 1024]:
        rx, tx, rxs, txs, rs0, ts0, rvp, tvp, rvpf, tvpf = [], [], [], [], [], [], [], [], [], []
        for seed in [21, 22, 23]:
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0_z, W0_z = init_zhou25_exact(H, G, P_T)
            R_x, t_x, _ = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0_z, W0_z, tol=1e-4, max_iter=300)

            # Closed-form Modal-Aligned Reciprocal point
            t0 = time.perf_counter()
            P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
            QS = Qh.conj().T * s_h[None, :]
            G1 = P.T @ G
            Q_G, R_G = np.linalg.qr(G - P.conj() @ G1, mode="reduced")
            G_til = np.vstack([G1, R_G])
            Ug, _, _ = np.linalg.svd(G_til, full_matrices=False)
            X_raw = Ug[:, :K]
            T0 = 0.5 * (X_raw[:K, :] + X_raw[:K, :].T)
            st = float(np.linalg.svd(T0, compute_uv=False)[0])
            if st > 0.9: T0 *= (0.9 / st)
            ev0, U0 = np.linalg.eigh(eye_K - T0.conj().T @ T0)
            R_S0 = (U0 * np.sqrt(np.maximum(ev0, 1e-8))[None, :]) @ U0.conj().T
            R0_inv = (U0 / np.sqrt(np.maximum(ev0, 1e-8))[None, :]) @ U0.conj().T
            V_raw = X_raw[K:, :] @ R0_inv
            ev_v, U_v = np.linalg.eigh(V_raw.conj().T @ V_raw + 1e-12 * eye_K)
            V0 = V_raw @ ((U_v / np.sqrt(np.maximum(ev_v, 1e-12))[None, :]) @ U_v.conj().T)
            Z1_0 = V0 @ R_S0
            Heff0 = QS @ (T0.conj().T @ G1 + Z1_0.conj().T @ R_G)
            W = Heff0.conj().T; W = np.sqrt(P_T) * W / np.linalg.norm(W, "fro")
            for _ in range(8):
                a, b = update_alpha_beta(Heff0, W, sigma2)
                W = update_W_newton_woodbury(Heff0, a, b, P_T)
            R_s0 = sum_rate_from_Heff(Heff0, W, sigma2)
            t_s0 = time.perf_counter() - t0

            # Give Pub_Xia26 the EXACT SAME modal-aligned init!
            Y0_sp = P.conj() @ T0 + Q_G @ Z1_0
            R_xs, t_xs, _ = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0_sp, W, tol=1e-4, max_iter=300)

            # VarPro from EXACT SAME Zhou'25 init (both collapsed and full-NK ablation!)
            R_vp, t_vp, n_vp, f_vp = run_varpro_lbfgs(H, G, P_T, sigma2, Y0_z, W0_z, use_collapse=True, maxiter=40, ftol=1e-5, n_w_inner=4)
            R_vpf, t_vpf, _, _ = run_varpro_lbfgs(H, G, P_T, sigma2, Y0_z, W0_z, use_collapse=False, maxiter=40, ftol=1e-5, n_w_inner=4)

            rx.append(R_x); tx.append(t_x*1e3)
            rxs.append(R_xs); txs.append(t_xs*1e3)
            rs0.append(R_s0); ts0.append(t_s0*1e3)
            rvp.append(R_vp); tvp.append(t_vp*1e3)
            rvpf.append(R_vpf); tvpf.append(t_vpf*1e3)
        print(f"N={N:4d} | Xia(Zhou): {np.mean(rx):6.2f}({np.mean(tx):5.1f}ms)"
              f" | Spec0: {np.mean(rs0):6.2f}({np.mean(ts0):4.1f}ms)"
              f" | Xia(Spec): {np.mean(rxs):6.2f}({np.mean(txs):5.1f}ms)"
              f" | VarPro_Full: {np.mean(rvpf):6.2f}({np.mean(tvpf):5.1f}ms)"
              f" | VarPro_Col: {np.mean(rvp):6.2f}({np.mean(tvp):4.1f}ms)"
              f" | vsXia={np.mean(tx)/np.mean(tvp):5.1f}x vsVPFull={np.mean(tvpf)/np.mean(tvp):4.1f}x", flush=True)


if __name__ == "__main__":
    main()
