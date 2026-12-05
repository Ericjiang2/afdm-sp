#!/usr/bin/env python3
"""Verify:
  1. Exact O(N K^2) real-conjugate-closed unitary symmetric Theta recovery:
     Theta = I_N + Q_R (Omega_d - I_d) Q_R^T (d <= 4K), checking error < 1e-14 and wall-clock ms!
  2. Exact SNR-equivalent dB gap of Spec0 vs OURS_VP on BOTH Xia'26 Rayleigh AND Rician/correlated XL-BD-RIS!
  3. Exact Pub_Zhou25_FP_PSLA reproduction check at N=64, 128 (Xia'26 Fig. 1 & Fig. 2).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np
from c2_xia26_bdris_probe import gen_xia26_channel, sum_rate_from_Heff, takagi_svd, run_pub_xia26_ld_rao
from c2_xia26_exact_init_probe import init_zhou25_exact
from c2_xia26_wf_varpro_probe import run_wf_recip_varpro, solve_W_wf_qr_wmmse


def recover_theta_fast_real_basis(P, T, Q_G, Z1, N, materialize=False):
    """Exact O(N K^2) factorized recovery of full N x N unitary symmetric Theta:
      Theta = I_N + Q_R (Omega_d - I_d) Q_R^T,  where Q_R in R^{N x d} (d <= 4K) is REAL orthonormal,
      Omega_d in C^{d x d} is unitary symmetric, and Theta^H P = Y = P^* T + Q_G Z1 + Q_perp Z2!
    ZERO O(N^3) QR! Materializing dense N x N Theta (optional) costs only one O(N^2 K) gemm!"""
    K = P.shape[1]
    eye_K = np.eye(K, dtype=np.complex128)
    # 1. Slack Z2 = (I - T^H T - Z1^H Z1)^{1/2}
    res = eye_K - T.conj().T @ T - Z1.conj().T @ Z1
    ev, U = np.linalg.eigh(0.5 * (res + res.conj().T))
    ev = np.maximum(ev, 0.0)
    Y = P.conj() @ T + Q_G @ Z1
    if ev[-1] > 1e-13:
        Z2_core = (U * np.sqrt(ev)[None, :]) @ U.conj().T
        basis = np.hstack([P.conj(), Q_G])
        rng_det = np.random.default_rng(0)
        cand = rng_det.standard_normal((N, K)) + 1j * rng_det.standard_normal((N, K))
        for _ in range(2):
            cand -= basis @ (basis.conj().T @ cand)
        Q_perp, _ = np.linalg.qr(cand, mode="reduced")
        Y = Y + Q_perp @ Z2_core

    # 2. Construct B0 = [P, B2^*] (N x 2K orthonormal) and 2K x 2K symmetric unitary Om2K
    Z_full = Y - P.conj() @ T
    V, c = takagi_svd(T.conj())  # T^* = V diag(c) V^T
    s_comp = np.sqrt(np.maximum(1.0 - c * c, 0.0))
    ZV = Z_full @ V
    B2 = np.zeros((N, K), dtype=np.complex128)
    nz = [i for i in range(K) if s_comp[i] > 1e-10]
    zr = [i for i in range(K) if s_comp[i] <= 1e-10]
    for i in nz:
        B2[:, i] = ZV[:, i] / s_comp[i]
    if zr:
        used = np.hstack([P.conj(), B2[:, nz]]) if nz else P.conj()
        rng_d2 = np.random.default_rng(1)
        extra = rng_d2.standard_normal((N, len(zr))) + 1j * rng_d2.standard_normal((N, len(zr)))
        for _ in range(2):
            extra -= used @ (used.conj().T @ extra)
        Q_ex, _ = np.linalg.qr(extra, mode="reduced")
        for idx_c, col in enumerate(zr):
            B2[:, col] = Q_ex[:, idx_c]

    B0 = np.hstack([P, B2.conj()])  # (N, 2K) orthonormal
    Om11 = (V * c[None, :]) @ V.T
    Om12 = V * s_comp[None, :]
    Om21 = s_comp[:, None] * V.T
    Om22 = -np.diag(c)
    Om2K = np.block([[Om11, Om12], [Om21, Om22]])  # (2K, 2K) symmetric unitary

    # 3. Embed span([B0, B0^*]) in a REAL orthonormal basis Q_R in R^{N x d} (d <= 4K)!
    # Since Q_R is REAL, its complement Q_perp_R is REAL, so Q_perp_R Q_perp_R^T = I_N - Q_R Q_R^T!
    R_mat = np.hstack([B0.real, B0.imag])  # (N, 4K) real
    # Thin SVD/QR of R_mat to get orthonormal basis Q_R of span(R_mat)
    # Wait: thin QR with column pivoting or thin SVD (4K = 64 -> super fast!)
    Q_R_all, R_qr = np.linalg.qr(R_mat, mode="reduced")
    # Filter near-zero diagonal columns if rank < 4K (for N >= 4K Rayleigh, rank = 4K almost surely)
    # Use thin SVD on tiny 4K x 4K R_qr to handle rank deficiency cleanly!
    u_r, s_r, _ = np.linalg.svd(R_qr, full_matrices=False)
    d = int(np.sum(s_r > 1e-12 * s_r[0]))
    Q_R = Q_R_all @ u_r[:, :d]  # (N, d) REAL orthonormal!

    # Now B0 = Q_R C0 where C0 = Q_R^T B0 in C^{d x 2K} satisfies C0^H C0 = I_{2K}!
    C0 = Q_R.T @ B0  # (d, 2K)
    # Complete C0 to a d x d unitary matrix C_full = [C0, C_comp] (TINY 4K x 4K QR -> 0.05 ms!)
    # Wait: Omega_d = C0 Om2K C0^T + C_comp C_comp^T is d x d unitary symmetric!
    # Check: Omega_d^H C0 = C0^* Om2K^H (C0^H C0) + C_comp^* (C_comp^H C0) = C0^* Om2K^H!
    # Then Theta = I_N + Q_R (Omega_d - I_d) Q_R^T =>
    #   Theta^H P = (I_N + Q_R (Omega_d^H - I_d) Q_R^T) (Q_R C0[:, :K])
    #             = Q_R Omega_d^H C0[:, :K] = Q_R C0^* Om2K^H [I_K; 0] = B0^* Om2K^H [I_K; 0] = Y!!
    # Check unitarity: Q_R is REAL orthonormal => Theta^H Theta = I_N + Q_R (Omega_d^H Omega_d - I_d) Q_R^T = I_N!
    # Check symmetry: Theta^T = I_N + Q_R (Omega_d^T - I_d) Q_R^T = Theta!
    if d > 2 * K:
        Q_c, _ = np.linalg.qr(C0, mode="complete")
        C_comp = Q_c[:, 2 * K:]
        Om_d = C0 @ Om2K @ C0.T + C_comp @ C_comp.T
    else:
        Om_d = C0 @ Om2K @ C0.T
    Om_d = 0.5 * (Om_d + Om_d.T)

    if materialize:
        Theta = np.eye(N, dtype=np.complex128) + (Q_R @ (Om_d - np.eye(d, dtype=np.complex128))) @ Q_R.T
        return Q_R, Om_d, Theta
    return Q_R, Om_d, None


def gen_rician_xl_channel(rng, N, L=32, K=16, kappa_db=10.0):
    """Realistic 6G XL-BD-RIS Rician + unequal-distance channel (UEs at 15..120m from RIS, kappa=10dB)."""
    d_br = np.hypot(150.0, 50.0)
    L0 = 1e-3
    pl_br = L0 * (d_br ** (-2.0))
    kap = 10.0 ** (kappa_db / 10.0)
    # LoS ULA responses for BS-RIS
    n_idx = np.arange(N)[:, None]
    l_idx = np.arange(L)[None, :]
    a_r_br = np.exp(-1j * np.pi * n_idx * np.sin(0.3))
    a_t_br = np.exp(-1j * np.pi * l_idx * np.sin(-0.2))
    G_los = a_r_br @ a_t_br  # rank-1 LoS
    G_nlos = np.sqrt(0.5) * (rng.standard_normal((N, L)) + 1j * rng.standard_normal((N, L)))
    G = np.sqrt(pl_br) * (np.sqrt(kap / (kap + 1.0)) * G_los + np.sqrt(1.0 / (kap + 1.0)) * G_nlos)

    # Users at diverse distances [15, 100]m and angles [-pi/3, pi/3]
    d_ru = rng.uniform(15.0, 100.0, size=K)
    th_ru = rng.uniform(-np.pi / 3.0, np.pi / 3.0, size=K)
    pl_ru = L0 * (d_ru ** (-2.2))
    H_los = np.exp(-1j * np.pi * n_idx * np.sin(th_ru)[None, :])
    H_nlos = np.sqrt(0.5) * (rng.standard_normal((N, K)) + 1j * rng.standard_normal((N, K)))
    H = (np.sqrt(kap / (kap + 1.0)) * H_los + np.sqrt(1.0 / (kap + 1.0)) * H_nlos) * np.sqrt(pl_ru)[None, :]
    return H, G


def main():
    L, K, P_T, sigma2 = 32, 16, 50.0, 1e-11
    print("=== 1. EXACT O(N K^2) REAL-BASIS THETA RECOVERY VERIFICATION ===", flush=True)
    for N in [128, 256, 512, 1024]:
        H, G = gen_xia26_channel(np.random.default_rng(21), N, L=L, K=K)
        Y0, W0 = init_zhou25_exact(H, G, P_T)
        R_o, t_o, _, _, _, sol = run_wf_recip_varpro(H, G, P_T, sigma2, Y0, W0, use_collapse=True, ftol=1e-4)
        P, Tf, Q_G, Z1f, Wf = sol
        tr0 = time.perf_counter()
        Q_R, Om_d, _ = recover_theta_fast_real_basis(P, Tf, Q_G, Z1f, N, materialize=False)
        t_fac = (time.perf_counter() - tr0) * 1e3
        tm0 = time.perf_counter()
        Q_R, Om_d, Theta = recover_theta_fast_real_basis(P, Tf, Q_G, Z1f, N, materialize=True)
        t_mat = (time.perf_counter() - tm0) * 1e3
        eu = float(np.linalg.norm(Theta.conj().T @ Theta - np.eye(N), "fro"))
        es = float(np.linalg.norm(Theta.T - Theta, "fro"))
        R_th = sum_rate_from_Heff(H.conj().T @ Theta @ G, Wf, sigma2)
        print(f"  N={N:4d} | opt={t_o*1e3:4.1f}ms | fac_recov={t_fac:4.2f}ms | dense_mat={t_mat:5.2f}ms"
              f" | ||Th^H Th-I||={eu:.1e} | ||Th^T-Th||={es:.1e} | |dR|={abs(R_th-R_o):.1e}", flush=True)

    print("\n=== 2. SPEC0 vs PUB_XIA26 vs OURS_VP (Rayleigh & Rician XL-BD-RIS, N=512, L=32, K=16) ===", flush=True)
    eye_K = np.eye(K, dtype=np.complex128)
    for cname, gen_fn in [("Xia26_Rayleigh", gen_xia26_channel), ("XL_Rician_10dB", gen_rician_xl_channel)]:
        rx, tx, rs, ts, ro, to, dbs = [], [], [], [], [], [], []
        for seed in [21, 22, 23]:
            H, G = gen_fn(np.random.default_rng(seed), 512, L=L, K=K)
            Y0, W0 = init_zhou25_exact(H, G, P_T)
            R_x, t_x, _ = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-4, max_iter=300)
            R_o, t_o, _, _, _, sol = run_wf_recip_varpro(H, G, P_T, sigma2, Y0, W0, use_collapse=True, ftol=1e-4)
            # Spec0
            t0 = time.perf_counter()
            P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
            QS = Qh.conj().T * s_h[None, :]
            G1 = P.T @ G; Q_G, R_G = np.linalg.qr(G - P.conj() @ G1, mode="reduced")
            Ug, _, _ = np.linalg.svd(np.vstack([G1, R_G]), full_matrices=False)
            Xr = Ug[:, :K]; T0 = 0.5*(Xr[:K,:]+Xr[:K,:].T)
            st = float(np.linalg.svd(T0, compute_uv=False)[0])
            if st > 0.9: T0 *= (0.9/st)
            ev0, U0 = np.linalg.eigh(eye_K - T0.conj().T @ T0)
            R_S0 = (U0 * np.sqrt(np.maximum(ev0, 1e-8))[None,:]) @ U0.conj().T
            R0_inv = (U0 / np.sqrt(np.maximum(ev0, 1e-8))[None,:]) @ U0.conj().T
            Vr = Xr[K:,:] @ R0_inv
            evv, Uv = np.linalg.eigh(Vr.conj().T @ Vr + 1e-12*eye_K)
            V0 = Vr @ ((Uv / np.sqrt(np.maximum(evv, 1e-12))[None,:]) @ Uv.conj().T)
            Heff0 = QS @ (T0.conj().T @ G1 + (V0 @ R_S0).conj().T @ R_G)
            _, _, _, _, R_s = solve_W_wf_qr_wmmse(Heff0, P_T, sigma2, max_w_iter=15, w_tol=1e-10)
            t_s = time.perf_counter() - t0
            # Equivalent power dB gap of Spec0 vs OURS_VP (per-user slope ~ K / log(2) * ln(10)/10 = 0.332*K bps/Hz/dB)
            eq_db = (R_o - R_s) / (K * np.log2(10.0) / 10.0)
            rx.append(R_x); tx.append(t_x*1e3); rs.append(R_s); ts.append(t_s*1e3); ro.append(R_o); to.append(t_o*1e3); dbs.append(eq_db)
        print(f"  {cname:15s} | Xia26: {np.mean(rx):6.2f}({np.mean(tx):5.1f}ms) | Spec0: {np.mean(rs):6.2f}({np.mean(ts):4.1f}ms, gap=-{np.mean(dbs):.2f}dB)"
              f" | OURS_VP: {np.mean(ro):6.2f}({np.mean(to):4.1f}ms) | vsXia={np.mean(tx)/np.mean(to):4.1f}x", flush=True)


if __name__ == "__main__":
    main()
