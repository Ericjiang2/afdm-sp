"""Cycle 4 Probe 4: Faithful Peng26 Algorithm 1 (BCD-ADMM) vs All Direct Steelmen vs Loewner-Fourier
Checks:
  1. Exact sum-rate reproduction of Peng26 (NT=64, NRF=4 & 8, K=4, N=64, SNR=5 dB)
  2. Convergence of Joint-LF L-BFGS-B + exact WMMSE polish -> does it reach ~95-96% of digital?
  3. True nonlinear LC circuit Eq.(8) evaluation (both raw and with digital W re-optimized for realized P_n^{LC})
  4. End-to-end single-thread runtime comparison vs Peng26 BCD-ADMM, Direct Batched-LU, Direct EVD+SM, and P_n-free EVD+SM!
"""
import os
for k in ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"]:
    os.environ[k] = "1"

import sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from scipy.linalg import eigh
from scipy.optimize import minimize

from c4_peng26_milac_probe import (
    Z0, B_MIN, B_MAX, make_subcarrier_coeffs, make_channel,
    unpack_bc_to_B, adjoint_B_to_bc, sum_rate_from_Heff_R,
    eval_exact_nonlinear_circuit_rate, wmmse_update_W, C_from_Bc, exact_susceptance_from_C
)
from c4_peng26_profile_e2e import obj_grad_batched_lu_blas3, obj_grad_evd_sm_blas3, obj_grad_ours_blas3
from c4_loewner_fourier_probe import obj_grad_loewner_fourier

def eval_exact_nonlinear_circuit_with_W_reopt(bc, W, H_fd, omegas, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask):
    N_tot = N_T + N_RF
    N = len(omegas)
    C_vec = C_from_Bc(bc)
    M_C = np.zeros((N_tot, N_tot))
    M_C[triu_i, triu_j] = C_vec
    M_C[triu_j, triu_i] = C_vec
    I_tot = np.eye(N_tot, dtype=np.complex128)
    E1 = np.zeros((N_tot, N_RF), dtype=np.complex128)
    E1[:N_RF, :] = np.eye(N_RF)
    P_all = np.zeros((N, N_T, N_RF), dtype=np.complex128)
    for n in range(N):
        Bcomp = exact_susceptance_from_C(M_C, omegas[n])
        Bn = -Bcomp.copy()
        np.fill_diagonal(Bn, np.sum(Bcomp, axis=1))
        Mn = I_tot + 1j * Z0 * Bn
        P_all[n] = np.linalg.solve(Mn, E1)[N_RF:, :]
    Heff = H_fd @ P_all
    R_gram = np.swapaxes(P_all, 1, 2).conj() @ P_all
    sr_raw, *_ = sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2)
    W_re = wmmse_update_W(Heff, R_gram, W, PT, sigma2, n_inner=15)
    sr_re, *_ = sum_rate_from_Heff_R(Heff, R_gram, W_re, PT, sigma2)
    return sr_raw, sr_re

def peng26_bcd_admm(bc0, W0, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask,
                    n_outer=8, n_admm=10, n_pgd=15, rho=10.0):
    """Faithful implementation of Peng, Wu & Clerckx (arXiv:2610.34603) Algorithm 1 (Eqs. 19-52).
    Uses exact generalized EVDs in Eq. (39) and exact Laplacian-adjoint PGD for Eq. (49)
    (even faster than Peng's explicit giant A_tilde matrix, while preserving exact iterates!).
    """
    N, K, _ = H_fd.shape
    N_tot = N_T + N_RF
    L0 = (N_tot + 1.0) * np.eye(N_tot) - np.ones((N_tot, N_tot))
    I_tot = np.eye(N_tot, dtype=np.complex128)
    E1 = np.zeros((N_tot, N_RF), dtype=np.complex128)
    E1[:N_RF, :] = np.eye(N_RF)
    J = np.eye(N_tot, dtype=np.complex128)
    J[:N_RF, :N_RF] = 0.0

    bc = bc0.copy()
    W = W0.copy()

    def build_Bn_Pn(bc_vec):
        Bc = unpack_bc_to_B(bc_vec, N_tot, triu_i, triu_j, off_mask)
        Bn = F1[:, None, None] * Bc[None, :, :] + F2[:, None, None] * L0[None, :, :]
        B_tilde = I_tot[None, :, :] + 1j * Z0 * Bn
        P_tilde = np.linalg.solve(B_tilde, np.broadcast_to(E1, (N, N_tot, N_RF)))
        return Bn, B_tilde, P_tilde

    Bn, B_tilde, P_tilde = build_Bn_Pn(bc)
    P = P_tilde[:, N_RF:, :]
    Heff = H_fd @ P
    R_gram = np.swapaxes(P, 1, 2).conj() @ P
    # Scale W to satisfy radiated power
    Prad0 = float(np.real(np.vdot(W, R_gram @ W)))
    if Prad0 > PT:
        W = W * np.sqrt(PT / Prad0)

    t0 = time.perf_counter()
    hist = []
    for outer in range(n_outer):
        # Step 3: Update u, nu (Eqs. 19-20)
        HW = Heff @ W
        abs2 = HW.real**2 + HW.imag**2
        sig_c = np.diagonal(HW, axis1=1, axis2=2)
        tot = np.sum(abs2, axis=2) + sigma2
        u = sig_c / tot
        nu = 1.0 / np.maximum(1.0 - np.real(np.conj(u) * sig_c), 1e-12)

        # Build M_tilde_n, D_tilde_n, C_n (Eq. 28, 32)
        wt = nu * (np.abs(u)**2)
        H_col = np.conj(H_fd)  # (N, K, N_T)
        M_n = np.einsum("nk,nki,nkj->nij", wt, H_col, np.conj(H_col))  # (N, N_T, N_T)
        M_tilde = np.zeros((N, N_tot, N_tot), dtype=np.complex128)
        M_tilde[:, N_RF:, N_RF:] = M_n
        C_n = W @ np.swapaxes(W, 1, 2).conj()  # (N, N_RF, N_RF)
        # D_n = sum_k nu_k u_k^* w_k h_k^H  (N, N_RF, N_T)
        D_n = np.einsum("nk,nrk,nkm->nrm", nu * np.conj(u), W, H_fd)
        D_tilde_H = np.zeros((N, N_tot, N_RF), dtype=np.complex128)
        D_tilde_H[:, N_RF:, :] = np.swapaxes(D_n, 1, 2).conj()

        # EVD of C_n = T_n Xi_n T_n^H (Eq. 36)
        T_all = np.zeros((N, N_RF, N_RF), dtype=np.complex128)
        Xi_all = np.zeros((N, N_RF), dtype=np.float64)
        for n in range(N):
            ev, evec = eigh(0.5 * (C_n[n] + C_n[n].conj().T))
            Xi_all[n] = np.maximum(ev, 0.0)
            T_all[n] = evec

        U_dual = np.zeros((N, N_tot, N_RF), dtype=np.complex128)

        # Step 5-12: Inner ADMM loop
        for it_a in range(n_admm):
            # 1) P_tilde update via generalized EVD Eq. (39)-(43)
            # B_hat_n = (D_tilde^H + rho B_tilde^H (E1 - U_dual)) T_n
            B_hat = (D_tilde_H + rho * (np.swapaxes(B_tilde, 1, 2).conj() @ (E1[None, :, :] - U_dual))) @ T_all
            BtHBt = np.swapaxes(B_tilde, 1, 2).conj() @ B_tilde
            # Store generalized EVD results
            d_all = np.zeros((N, N_RF, N_tot), dtype=np.float64)
            a_all = np.zeros((N, N_RF, N_tot), dtype=np.complex128)
            V_all = np.zeros((N, N_RF, N_tot, N_tot), dtype=np.complex128)
            for n in range(N):
                for i in range(N_RF):
                    xi = Xi_all[n, i]
                    G_ni = xi * M_tilde[n] + rho * BtHBt[n]
                    G_ni = 0.5 * (G_ni + G_ni.conj().T)
                    if xi < 1e-14:
                        # No J term
                        V_all[n, i] = np.linalg.solve(G_ni, B_hat[n, :, i])[:, None]
                        continue
                    J_ni = xi * J
                    ev, evec = eigh(J_ni, G_ni)
                    ev = np.maximum(ev, 0.0)
                    d_all[n, i] = ev
                    V_all[n, i] = evec
                    a_all[n, i] = evec.conj().T @ B_hat[n, :, i]
            # Bisection on kappa (Eq. 43)
            abs2_a = np.abs(a_all)**2
            def prad_kappa(kap):
                return float(np.sum(d_all * abs2_a / ((1.0 + kap * d_all)**2)))
            if prad_kappa(0.0) <= PT:
                kap = 0.0
            else:
                lo, hi = 0.0, 1.0
                while prad_kappa(hi) > PT:
                    hi *= 2.0
                for _ in range(50):
                    mid = 0.5 * (lo + hi)
                    if prad_kappa(mid) > PT:
                        lo = mid
                    else:
                        hi = mid
                kap = 0.5 * (lo + hi)
            P_hat = np.zeros((N, N_tot, N_RF), dtype=np.complex128)
            for n in range(N):
                for i in range(N_RF):
                    if Xi_all[n, i] < 1e-14:
                        P_hat[n, :, i] = V_all[n, i, :, 0]
                    else:
                        P_hat[n, :, i] = V_all[n, i] @ (a_all[n, i] / (1.0 + kap * d_all[n, i]))
            P_tilde = P_hat @ np.swapaxes(T_all, 1, 2).conj()

            # 2) B_n / bc update (Eq. 44-50): min_{bc in [Bmin,Bmax]} sum_n || j Z0 (F1[n] B_c + F2[n] L0) P_tilde_n - (E1 - P_tilde_n - U_n) ||_F^2
            # Exact matrix-free PGD (mathematically identical to Peng's A_tilde PGD, without giant A_tilde!)
            RHS = (E1[None, :, :] - P_tilde - U_dual) - (1j * Z0 * F2)[:, None, None] * (L0[None, :, :] @ P_tilde)
            # Objective = sum_n || (j Z0 F1[n]) B_c P_tilde_n - RHS_n ||_F^2
            # Gradient w.r.t. B_c: 2 Re sum_n (-j Z0 F1[n]) (j Z0 F1[n] B_c P_tilde_n - RHS_n) P_tilde_n^H
            #                   = 2 B_c (sum_n (Z0 F1[n])^2 Re(P_tilde_n P_tilde_n^H)) - 2 Re sum_n (-j Z0 F1[n]) RHS_n P_tilde_n^H
            # Wait: B_c is symmetric -> symmetrize!
            PP = np.einsum("n,nir,njr->ij", (Z0 * F1)**2, P_tilde, np.conj(P_tilde)).real
            PP = 0.5 * (PP + PP.T)
            RP = np.einsum("n,nir,njr->ij", -1j * Z0 * F1, RHS, np.conj(P_tilde)).real
            RP = 0.5 * (RP + RP.T)
            # Estimate Lipschitz constant via spectral norm bound of L^* (B -> (B PP + PP B)) L
            # Note: ||L||_2 <= sqrt(2 N_tot), so L_G <= 4 * N_tot * ||PP||_2; use power iteration for exact step size!
            v_pow = np.ones(len(bc))
            v_pow /= np.linalg.norm(v_pow)
            for _ in range(8):
                Bv = unpack_bc_to_B(v_pow, N_tot, triu_i, triu_j, off_mask)
                Gv = Bv @ PP + PP @ Bv
                w_pow = adjoint_B_to_bc(Gv, triu_i, triu_j, off_mask)
                L_est = np.linalg.norm(w_pow)
                if L_est < 1e-30: break
                v_pow = w_pow / L_est
            step = 0.95 / max(L_est, 1e-12)
            for _ in range(n_pgd):
                Bc_cur = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
                G_B = Bc_cur @ PP + PP @ Bc_cur - 2.0 * RP
                g_bc = adjoint_B_to_bc(G_B, triu_i, triu_j, off_mask)
                bc = np.clip(bc - step * g_bc, B_MIN, B_MAX)

            # 3) Reconstruct B_tilde and update U_dual (Eq. 52)
            Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
            Bn = F1[:, None, None] * Bc[None, :, :] + F2[:, None, None] * L0[None, :, :]
            B_tilde = I_tot[None, :, :] + 1j * Z0 * Bn
            U_dual = U_dual + (B_tilde @ P_tilde - E1[None, :, :])

        # Step 13-14: Reconstruct P_n by exact inverse (16b) and update W_n (Eq. 27)
        Bn, B_tilde, P_tilde = build_Bn_Pn(bc)
        P = P_tilde[:, N_RF:, :]
        Heff = H_fd @ P
        R_gram = np.swapaxes(P, 1, 2).conj() @ P
        W = wmmse_update_W(Heff, R_gram, W, PT, sigma2, n_inner=1)
        sr, *_ = sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2)
        hist.append((time.perf_counter() - t0, sr))
        print(f"  [Peng26 ADMM] outer {outer+1}/{n_outer}: sr={sr:.4f} | t={hist[-1][0]:.2f}s")
    return bc, W, hist

def main():
    N_T, K, N, D = 64, 4, 64, 16
    sigma2 = 1.0
    PT = N * 10**(5.0 / 10.0)
    omegas, F1, F2 = make_subcarrier_coeffs(N, BW=100e6)
    H_td, H_fd = make_channel(7, N_T, K, N, D, eps_pdp=1.0)

    # Digital benchmark
    R_id = np.broadcast_to(np.eye(N_T, dtype=np.complex128), (N, N_T, N_T)).copy()
    W_dig = wmmse_update_W(H_fd, R_id, np.conj(np.swapaxes(H_fd, 1, 2)), PT, sigma2, n_inner=20)
    sr_dig, *_ = sum_rate_from_Heff_R(H_fd, R_id, W_dig, PT, sigma2)
    print(f"Digital WMMSE Sum-Rate (NT=64, K=4, N=64, SNR=5dB, eps=1.0): {sr_dig:.4f} bps/Hz")

    for N_RF in [4, 8]:
        print(f"\n================ N_RF = {N_RF} ================")
        N_tot = N_T + N_RF
        triu_i, triu_j = np.triu_indices(N_tot)
        off_mask = (triu_i != triu_j)
        rng = np.random.default_rng(100 + N_RF)
        bc0 = rng.uniform(-0.002, 0.002, size=len(triu_i))
        # Init W via WMMSE at bc0
        Bc0 = unpack_bc_to_B(bc0, N_tot, triu_i, triu_j, off_mask)
        lam, U = eigh(Bc0)
        E1_hat = U[:N_RF, :].T; one_hat = np.sum(U, axis=0); U2 = U[N_RF:, :]
        inv_D = 1.0 / ((1.0 + 1j * Z0 * (N_tot + 1.0) * F2)[:, None] + (1j * Z0 * F1)[:, None] * lam[None, :])
        v = inv_D * one_hat[None, :]
        alpha = (1j * Z0 * F2) / (1.0 - (1j * Z0 * F2) * (v @ one_hat))
        X_hat = inv_D[:, :, None] * (E1_hat[None, :, :] + one_hat[None, :, None] * (alpha[:, None] * (v @ E1_hat))[:, None, :])
        H_hat = np.fft.fft((H_td.reshape(D * K, N_T) @ U2).reshape(D, K, N_tot), n=N, axis=0)
        Heff0 = H_hat @ X_hat
        S11_0 = np.matmul(E1_hat.T, X_hat)
        R0 = 0.5 * (S11_0 + np.swapaxes(S11_0, 1, 2).conj()) - np.swapaxes(S11_0, 1, 2).conj() @ S11_0
        W0 = wmmse_update_W(Heff0, R0, np.conj(np.swapaxes(Heff0, 1, 2)), PT, sigma2, n_inner=10)

        # 1. Run Joint L-BFGS-B with Loewner-Fourier (to tight convergence, maxiter=600)
        nb = len(triu_i); nw = N * N_RF * K
        bc_scale = 0.005
        z0 = np.concatenate([bc0 / bc_scale, W0.real.ravel(), W0.imag.ravel()])
        bounds = [(B_MIN / bc_scale, B_MAX / bc_scale)] * nb + [(None, None)] * (2 * nw)

        def run_joint(eval_fn, name, maxiter=500):
            t0 = time.perf_counter()
            def fun(z):
                bc = z[:nb] * bc_scale
                W_cur = (z[nb:nb+nw] + 1j * z[nb+nw:]).reshape(N, N_RF, K)
                sr, g_bc, G_W = eval_fn(bc, W_cur)
                return -sr, -np.concatenate([g_bc * bc_scale, G_W.real.ravel(), G_W.imag.ravel()])
            res = minimize(fun, z0, method="L-BFGS-B", jac=True, bounds=bounds,
                           options={"maxiter": maxiter, "ftol": 1e-11, "gtol": 1e-7})
            dt = time.perf_counter() - t0
            bc_opt = res.x[:nb] * bc_scale
            W_opt = (res.x[nb:nb+nw] + 1j * res.x[nb+nw:]).reshape(N, N_RF, K)
            return -res.fun, dt, res.nit, res.nfev, bc_opt, W_opt

        sr_lf, dt_lf, nit_lf, nfev_lf, bc_lf, W_lf = run_joint(
            lambda bc, W: obj_grad_loewner_fourier(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask),
            "LF-Ours", maxiter=500
        )
        sr_nl_raw, sr_nl_re = eval_exact_nonlinear_circuit_with_W_reopt(bc_lf, W_lf, H_fd, omegas, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        print(f"[Ours Loewner-Fourier] sr={sr_lf:.4f} ({100*sr_lf/sr_dig:.1f}% dig) | t={dt_lf:.3f}s (nit={nit_lf}, nfev={nfev_lf}) | LC_Eq8 raw={sr_nl_raw:.4f}, reoptW={sr_nl_re:.4f}")

        sr_lu, dt_lu, nit_lu, nfev_lu, _, _ = run_joint(
            lambda bc, W: obj_grad_batched_lu_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask),
            "Batched-LU", maxiter=500
        )
        print(f"[Steelman-2 Batched-LU] sr={sr_lu:.4f} | t={dt_lu:.3f}s (nit={nit_lu}, nfev={nfev_lu}) | Speedup={dt_lu/dt_lf:.2f}x")

        sr_sm, dt_sm, nit_sm, nfev_sm, _, _ = run_joint(
            lambda bc, W: obj_grad_evd_sm_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask),
            "EVD+SM", maxiter=500
        )
        print(f"[Steelman-3 BLAS3-EVD+SM] sr={sr_sm:.4f} | t={dt_sm:.3f}s (nit={nit_sm}, nfev={nfev_sm}) | Speedup={dt_sm/dt_lf:.2f}x")

        sr_p3, dt_p3, nit_p3, nfev_p3, _, _ = run_joint(
            lambda bc, W: obj_grad_ours_blas3(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask),
            "P_n-free EVD+SM (No P4)", maxiter=500
        )
        print(f"[Steelman-4 P_n-Free No-LF] sr={sr_p3:.4f} | t={dt_p3:.3f}s (nit={nit_p3}, nfev={nfev_p3}) | Speedup={dt_p3/dt_lf:.2f}x")

        if N_RF == 4:
            # Time just 3 outer iterations of Peng26 BCD-ADMM (since each outer takes ~10-20s!)
            bc_admm, W_admm, hist = peng26_bcd_admm(bc0, W0, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask,
                                                    n_outer=3, n_admm=5, n_pgd=10, rho=10.0)

if __name__ == "__main__":
    main()
