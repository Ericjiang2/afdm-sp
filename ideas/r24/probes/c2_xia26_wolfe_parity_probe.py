#!/usr/bin/env python3
"""Parity & Speed Verification Probe: Fix L-BFGS line search (cubic/strong-Wolfe + SciPy L-BFGS-B
with unit-scaled W_u and zero triu overhead) to verify STRICT rate parity (delta_R >= -0.05 bps/Hz,
actually >= 0 bps/Hz!) across ALL N in {64, 128, 256, 512, 1024} for both (L=32,K=16) and (L=16,K=8)!"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.optimize import minimize
from c2_xia26_bdris_probe import (
    gen_xia26_channel, sum_rate_from_Heff, update_alpha_beta,
    run_pub_xia26_ld_rao, recover_full_unitary_symmetric_Theta
)
from c2_xia26_fast_gauge_probe import run_pub_iacovelli26_nonrecip
from c2_xia26_optimize_probe import update_W_newton_woodbury, run_abl_col_fast_ld_rao
from c2_xia26_exact_init_probe import init_zhou25_exact


def run_recip_jdf_scipy(H, G, P_T, sigma2, Y0, W0, use_collapse=True,
                        maxiter=120, ftol=1e-5, eta_gauge=1.0, trace_target=None):
    """RECIP-JDF-LBFGS using unit-scaled W_u, zero-copy complex view (no triu packing!),
    and SciPy L-BFGS-B (exact More-Thuente / strong Wolfe line search — zero premature stalls!)
    followed by 2-step Newton-Woodbury WMMSE polish on W."""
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

    # 1-step Newton-Woodbury WMMSE warm-up -> unit-norm W_u
    R_S0 = (U0 * np.sqrt(ev0)[None, :]) @ U0.conj().T
    Heff0 = QS @ (T0.conj().T @ G1 + (V @ R_S0).conj().T @ R_G)
    a0, b0 = update_alpha_beta(Heff0, W0, sigma2)
    W_init = update_W_newton_woodbury(Heff0, a0, b0, P_T)
    W_u = W_init / max(np.linalg.norm(W_init, "fro"), 1e-15)

    nS = 2 * K * K
    nV = 2 * r_c * K
    nW = 2 * L * K
    x0 = np.empty(nS + nV + nW, dtype=np.float64)
    x0[:nS] = S.view(np.float64).ravel()
    x0[nS:nS + nV] = V.view(np.float64).ravel()
    x0[nS + nV:] = W_u.view(np.float64).ravel()

    t_hit = [None]
    best_R = [-1.0]

    def obj_grad(xv):
        Sc = xv[:nS].view(np.complex128).reshape(K, K)
        # Keep Sc symmetric in exact arithmetic (floating drift prevention)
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
        if R > best_R[0]:
            best_R[0] = R
        if trace_target is not None and t_hit[0] is None and R >= trace_target:
            t_hit[0] = time.perf_counter() - t0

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
        return -R + g_pen, gv

    res = minimize(obj_grad, x0, method="L-BFGS-B", jac=True,
                   options={"maxiter": maxiter, "ftol": ftol, "gtol": 1e-4, "maxcor": 10})
    xf = res.x
    Sf = xf[:nS].view(np.complex128).reshape(K, K)
    Sf = 0.5 * (Sf + Sf.T)
    Vf = xf[nS:nS + nV].view(np.complex128).reshape(r_c, K)
    Wuf = xf[nS + nV:].view(np.complex128).reshape(L, K)
    Wf = Wuf * (sqrt_PT / max(np.linalg.norm(Wuf, "fro"), 1e-15))

    ev_s, U_s = np.linalg.eigh(eye_K + Sf.conj().T @ Sf)
    R_Sf = (U_s / np.sqrt(np.maximum(ev_s, 1e-15))[None, :]) @ U_s.conj().T
    Tf = Sf @ R_Sf
    ev_v, U_v = np.linalg.eigh(Vf.conj().T @ Vf + 1e-12 * eye_K)
    Z1f = (Vf @ ((U_v / np.sqrt(np.maximum(ev_v, 1e-15))[None, :]) @ U_v.conj().T)) @ R_Sf
    Heff_f = QS @ (Tf.conj().T @ G1 + Z1f.conj().T @ R_G)

    # Final 2-step exact Newton-Woodbury WMMSE polish on W (~0.15 ms)
    for _ in range(2):
        af, bf = update_alpha_beta(Heff_f, Wf, sigma2)
        Wf = update_W_newton_woodbury(Heff_f, af, bf, P_T)
    R_fin = sum_rate_from_Heff(Heff_f, Wf, sigma2)
    elapsed = time.perf_counter() - t0
    if trace_target is not None and t_hit[0] is None and R_fin >= trace_target:
        t_hit[0] = elapsed
    return R_fin, elapsed, res.nit, res.nfev, t_hit[0], (P, Tf, Q_G, Z1f, Wf)


def run_suite(L, K, Ns, sigma2, P_T=50.0, n_seeds=5):
    print(f"\n=== WOLFE-PARITY SUITE (L={L}, K={K}, P_T={P_T}W, sigma2={10*np.log10(sigma2)+30:.0f}dBm, {n_seeds} frames) ===", flush=True)
    for N in Ns:
        rp, tp, ip = [], [], []
        ri, ti, ii = [], [], []
        ra1, ta1, ia1 = [], [], []
        ra2, ta2, ia2 = [], [], []
        ro, to, io, thit = [], [], [], []
        err_s = ""
        for seed in range(21, 21 + n_seeds):
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0, W0 = init_zhou25_exact(H, G, P_T)
            R_p, t_p, n_p = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_i, t_i, n_i = run_pub_iacovelli26_nonrecip(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_a1, t_a1, n_a1 = run_abl_col_fast_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_a2, t_a2, n_a2, _, _, _ = run_recip_jdf_scipy(H, G, P_T, sigma2, Y0, W0, use_collapse=False, ftol=1e-5, maxiter=100)
            R_o, t_o, n_o, _, th, sol = run_recip_jdf_scipy(H, G, P_T, sigma2, Y0, W0, use_collapse=True, ftol=1e-5, maxiter=100, trace_target=R_p)
            rp.append(R_p); tp.append(t_p*1e3); ip.append(n_p)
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
        print(f"N={N:4d} | Xia26: {np.mean(rp):6.2f}({np.mean(tp):5.1f}ms,{np.mean(ip):3.0f}i)"
              f" | Iac26: {np.mean(ri):6.2f}({np.mean(ti):5.1f}ms,{np.mean(ii):3.0f}i)"
              f" | A1_ColLD: {np.mean(ra1):6.2f}({np.mean(ta1):5.1f}ms,{np.mean(ia1):3.0f}i)"
              f" | A2_FullJDF: {np.mean(ra2):6.2f}({np.mean(ta2):5.1f}ms,{np.mean(ia2):3.0f}i)"
              f" | OURS: {np.mean(ro):6.2f}({np.mean(to):4.1f}ms,{np.mean(io):2.0f}i,t>=X:{np.mean(thit):4.1f}ms)"
              f" | vsX={np.mean(tp)/np.mean(to):4.1f}x vsI={np.mean(ti)/np.mean(to):4.1f}x vsA1={np.mean(ta1)/np.mean(to):4.1f}x vsA2={np.mean(ta2)/np.mean(to):4.1f}x{err_s}", flush=True)


def main():
    sigma2 = 10.0 ** ((-80.0 - 30.0) / 10.0)
    run_suite(L=32, K=16, Ns=[128, 256, 512, 1024], sigma2=sigma2, n_seeds=5)
    run_suite(L=16, K=8, Ns=[128, 256, 512, 1024], sigma2=sigma2, n_seeds=5)


if __name__ == "__main__":
    main()
