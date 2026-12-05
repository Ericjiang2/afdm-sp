#!/usr/bin/env python3
"""Strict parity check on Correlated XL-BD-RIS (L=32, K=16, N=512, 1024) from IDENTICAL Spec0 init,
running Pub_Xia26 and Abl_ColLD to tight tol=1e-6 (max_iter=1000) so they reach equal sum rate,
and comparing against Abl_ColJDF (no VarPro), Abl_FullVP (no collapse), and OURS_VP + O(NK^2) real-basis recovery!"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from c2_xia26_bdris_probe import run_pub_xia26_ld_rao
from c2_xia26_optimize_probe import run_abl_col_fast_ld_rao
from c2_xia26_wf_varpro_probe import solve_W_wf_qr_wmmse, run_wf_recip_varpro
from c2_xia26_wolfe_parity_probe import run_recip_jdf_scipy
from c2_xia26_regimes_probe import gen_correlated_cluster_channel
from c2_xia26_recovery_and_rician_probe import recover_theta_fast_real_basis


def make_spec0(H, G, P_T, sigma2):
    K = H.shape[1]
    eye_K = np.eye(K, dtype=np.complex128)
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    G1 = P.T @ G
    Q_G, R_G = np.linalg.qr(G - P.conj() @ G1, mode="reduced")
    Ug, _, _ = np.linalg.svd(np.vstack([G1, R_G]), full_matrices=False)
    Xr = Ug[:, :K]
    T0 = 0.5 * (Xr[:K, :] + Xr[:K, :].T)
    st = float(np.linalg.svd(T0, compute_uv=False)[0])
    if st > 0.9:
        T0 *= (0.9 / st)
    ev0, U0 = np.linalg.eigh(eye_K - T0.conj().T @ T0)
    R_S0 = (U0 * np.sqrt(np.maximum(ev0, 1e-8))[None, :]) @ U0.conj().T
    R0_inv = (U0 / np.sqrt(np.maximum(ev0, 1e-8))[None, :]) @ U0.conj().T
    Vr = Xr[K:, :] @ R0_inv
    evv, Uv = np.linalg.eigh(Vr.conj().T @ Vr + 1e-12 * eye_K)
    V0 = Vr @ ((Uv / np.sqrt(np.maximum(evv, 1e-12))[None, :]) @ Uv.conj().T)
    Z1_0 = V0 @ R_S0
    Y0 = P.conj() @ T0 + Q_G @ Z1_0
    Heff0 = QS @ (T0.conj().T @ G1 + Z1_0.conj().T @ R_G)
    W0, _, _, _, R0 = solve_W_wf_qr_wmmse(Heff0, P_T, sigma2, max_w_iter=15, w_tol=1e-10)
    return Y0, W0, R0


def main():
    P_T, sigma2 = 50.0, 1e-11
    L, K = 32, 16
    print("=== STRICT PARITY CHECK ON CORRELATED XL-BD-RIS (L=32, K=16, 3 frames, IDENTICAL Spec0 init) ===", flush=True)
    for N in [512, 1024]:
        rx, tx, ra1, ta1, ra2, ta2, rj, tj, ro, tro = [], [], [], [], [], [], [], [], [], []
        for seed in [21, 22, 23]:
            H, G, _ = gen_correlated_cluster_channel(np.random.default_rng(seed), N, L=L, K=K)
            Y0, W0, R0 = make_spec0(H, G, P_T, sigma2)
            Rx, tx_, nx = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-6, max_iter=1000)
            Ra1, ta1_, na1 = run_abl_col_fast_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-6, max_iter=1000)
            Rj, tj_, nj, _, _, _ = run_recip_jdf_scipy(H, G, P_T, sigma2, Y0, W0, use_collapse=True, maxiter=100, ftol=1e-6)
            Ra2, ta2_, na2, _, _, _ = run_wf_recip_varpro(H, G, P_T, sigma2, Y0, W0, use_collapse=False, ftol=1e-4, maxiter=45)
            Ro, to_, no, _, _, sol = run_wf_recip_varpro(H, G, P_T, sigma2, Y0, W0, use_collapse=True, ftol=1e-4, maxiter=45)
            tr0 = time.perf_counter()
            recover_theta_fast_real_basis(sol[0], sol[1], sol[2], sol[3], N, materialize=False)
            t_rec = time.perf_counter() - tr0
            rx.append(Rx); tx.append(tx_ * 1e3); ra1.append(Ra1); ta1.append(ta1_ * 1e3)
            ra2.append(Ra2); ta2.append(ta2_ * 1e3); rj.append(Rj); tj.append(tj_ * 1e3)
            ro.append(Ro); tro.append((to_ + t_rec) * 1e3)
        print(f"N={N:4d} | Xia(1e-6): {np.mean(rx):6.2f}({np.mean(tx):6.1f}ms) | ColLD(1e-6): {np.mean(ra1):6.2f}({np.mean(ta1):5.1f}ms)"
              f" | ColJDF: {np.mean(rj):6.2f}({np.mean(tj):5.1f}ms) | FullVP: {np.mean(ra2):6.2f}({np.mean(ta2):5.1f}ms)"
              f" | OURS+FacRec: {np.mean(ro):6.2f}({np.mean(tro):4.1f}ms)"
              f" | vsXia={np.mean(tx)/np.mean(tro):4.1f}x vsColLD={np.mean(ta1)/np.mean(tro):4.1f}x vsColJDF={np.mean(tj)/np.mean(tro):3.1f}x vsFullVP={np.mean(ta2)/np.mean(tro):3.1f}x", flush=True)


if __name__ == "__main__":
    main()
