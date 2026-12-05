"""Cycle 4 Probe 2: BLAS-3 Optimized Eigenbasis-Collapsed Solver + Joint (bc, W) L-BFGS-B + Faithful Peng26 BCD-ADMM"""
import os
for k in ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"]:
    os.environ[k] = "1"

import time
import numpy as np
from scipy.linalg import eigh
from scipy.optimize import minimize

from c4_peng26_milac_probe import (
    Z0, B_MIN, B_MAX, make_subcarrier_coeffs, make_channel,
    unpack_bc_to_B, adjoint_B_to_bc, sum_rate_from_Heff_R,
    eval_exact_nonlinear_circuit_rate, wmmse_update_W,
    obj_grad_batched_lu, obj_grad_naive_evd_sm,
)

def obj_grad_ours_blas3(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask, profile=False):
    """Exact P_n-free tap-domain eigenbasis-collapsed objective + gradient (both bc and W!) using pure BLAS-3."""
    t_marks = []
    if profile: t_marks.append(time.perf_counter())
    D, K, _ = H_td.shape
    N_tot = N_T + N_RF
    Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
    lam, U = eigh(Bc)
    if profile: t_marks.append(time.perf_counter())
    E1_hat = np.ascontiguousarray(U[:N_RF, :].T)   # (N_tot, N_RF) real
    one_hat = np.sum(U, axis=0)                    # (N_tot,) real
    U2 = U[N_RF:, :]                               # (N_T, N_tot) real

    c_n = 1.0 + 1j * Z0 * (N_tot + 1.0) * F2
    a_n = 1j * Z0 * F1
    d_n = 1j * Z0 * F2
    inv_D = 1.0 / (c_n[:, None] + a_n[:, None] * lam[None, :])  # (N, N_tot)
    v = inv_D * one_hat[None, :]                                # (N, N_tot)
    denom = 1.0 - d_n * (v @ one_hat)                           # (N,)
    alpha = d_n / denom                                         # (N,)
    vE1 = v @ E1_hat                                            # (N, N_RF)
    X_hat = inv_D[:, :, None] * E1_hat[None, :, :] + (alpha[:, None, None] * v[:, :, None]) * vE1[:, None, :]
    if profile: t_marks.append(time.perf_counter())

    # Tap-domain real-matrix projection: (D*K, N_T) @ (N_T, N_tot) -> split real/imag for fast real BLAS-3!
    H_td_2d = H_td.reshape(D * K, N_T)
    H_hat_td = (H_td_2d.real @ U2 + 1j * (H_td_2d.imag @ U2)).reshape(D, K, N_tot)
    H_hat = np.fft.fft(H_hat_td, n=N, axis=0)  # (N, K, N_tot)
    if profile: t_marks.append(time.perf_counter())

    # Batched BLAS-3 matmul: (N, K, N_tot) @ (N, N_tot, N_RF) -> (N, K, N_RF)
    Heff = H_hat @ X_hat
    # R_gram = X_hat^H X_hat - (E1_hat^T X_hat)^H (E1_hat^T X_hat)
    X_hat_H = np.swapaxes(X_hat, 1, 2).conj()
    EX = np.matmul(E1_hat.T, X_hat)            # (N, N_RF, N_RF)
    R_gram = X_hat_H @ X_hat - np.swapaxes(EX, 1, 2).conj() @ EX
    if profile: t_marks.append(time.perf_counter())

    # Sum-rate + homogeneous power normalization
    RW = R_gram @ W                             # (N, N_RF, K)
    Prad = float(np.real(np.vdot(W, RW)))
    scale = np.sqrt(PT / max(Prad, 1e-30))
    HW = (Heff @ W) * scale                     # (N, K, K)
    abs2 = HW.real**2 + HW.imag**2
    sig = np.diagonal(abs2, axis1=1, axis2=2)
    tot = np.sum(abs2, axis=2) + sigma2
    interf = tot - sig
    sr = float(np.sum(np.log2(tot / interf)) / N)

    c_kl = np.broadcast_to((1.0 / tot[:, :, None]) - (1.0 / interf[:, :, None]), (N, K, K)).copy()
    idx_k = np.arange(K)
    c_kl[:, idx_k, idx_k] = 1.0 / tot
    coeff = (2.0 / (N * np.log(2.0))) * c_kl * HW   # (N, K, K)
    W_H = np.swapaxes(W, 1, 2).conj()
    G_Heff = scale * (coeff @ W_H)                  # (N, K, N_RF)
    dsr_dPrad = -0.5 / Prad * float(np.real(np.vdot(HW, coeff)))
    # Gradient w.r.t. W (for joint optimization!)
    G_W = scale * (np.swapaxes(Heff, 1, 2).conj() @ coeff) + (2.0 * dsr_dPrad) * RW

    # Eigenbasis adjoint G_hat (P_n-free!)
    C_W = W @ W_H                                   # (N, N_RF, N_RF)
    XC = X_hat @ C_W                                # (N, N_tot, N_RF)
    EXC = np.matmul(E1_hat.T, XC)                   # (N, N_RF, N_RF)
    G_hat = np.swapaxes(H_hat, 1, 2).conj() @ G_Heff + (2.0 * dsr_dPrad) * (XC - np.matmul(E1_hat, EXC))
    if profile: t_marks.append(time.perf_counter())

    inv_Dc = inv_D.conj()
    vc = v.conj()
    ac = alpha.conj()
    vG = np.sum(vc[:, :, None] * G_hat, axis=1)     # (N, N_RF)
    Y_hat = inv_Dc[:, :, None] * G_hat + (ac[:, None, None] * vc[:, :, None]) * vG[:, None, :]

    wX = (-1j * Z0 * F1)[:, None, None] * X_hat
    wX_2d = np.transpose(wX, (1, 0, 2)).reshape(N_tot, N * N_RF)
    Yc_2d = np.transpose(Y_hat.conj(), (1, 0, 2)).reshape(N_tot, N * N_RF)
    # Note: Re(A @ B^T) = A.real @ B.real.T - A.imag @ B.imag.T (2 real GEMMs instead of 1 complex GEMM!)
    S_hat = wX_2d.real @ Yc_2d.real.T - wX_2d.imag @ Yc_2d.imag.T
    S_hat = 0.5 * (S_hat + S_hat.T)
    GB = U @ S_hat @ U.T
    g_bc = adjoint_B_to_bc(GB, triu_i, triu_j, off_mask)
    if profile:
        t_marks.append(time.perf_counter())
        names = ["eigh", "SM_fwd", "H_tap_fft", "Heff_R", "SR_Ghat", "SM_bwd_GEMM"]
        dts = [(t_marks[i+1]-t_marks[i])*1000 for i in range(len(names))]
        print("  Profile (ms):", " | ".join(f"{nm}={dt:.3f}" for nm, dt in zip(names, dts)), f"| SUM={sum(dts):.3f}")
    return sr, g_bc, G_W

def obj_grad_batched_lu_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask):
    """Fairly optimized BLAS-3 Steelman-2 (Batched Complex LU, O(N * N_tot^3))."""
    N, K, _ = H_fd.shape
    N_tot = N_T + N_RF
    Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
    L0 = (N_tot + 1.0) * np.eye(N_tot) - np.ones((N_tot, N_tot))
    Mn = (np.eye(N_tot)[None, :, :]
          + 1j * Z0 * (F1[:, None, None] * Bc[None, :, :] + F2[:, None, None] * L0[None, :, :]))
    E1 = np.zeros((N, N_tot, N_RF), dtype=np.complex128)
    E1[:, :N_RF, :] = np.eye(N_RF)[None, :, :]
    X = np.linalg.solve(Mn, E1)
    P = X[:, N_RF:, :]
    Heff = H_fd @ P
    P_H = np.swapaxes(P, 1, 2).conj()
    R_gram = P_H @ P
    RW = R_gram @ W
    Prad = float(np.real(np.vdot(W, RW)))
    scale = np.sqrt(PT / max(Prad, 1e-30))
    HW = (Heff @ W) * scale
    abs2 = HW.real**2 + HW.imag**2
    sig = np.diagonal(abs2, axis1=1, axis2=2)
    tot = np.sum(abs2, axis=2) + sigma2
    interf = tot - sig
    sr = float(np.sum(np.log2(tot / interf)) / N)

    c_kl = np.broadcast_to((1.0 / tot[:, :, None]) - (1.0 / interf[:, :, None]), (N, K, K)).copy()
    idx_k = np.arange(K)
    c_kl[:, idx_k, idx_k] = 1.0 / tot
    coeff = (2.0 / (N * np.log(2.0))) * c_kl * HW
    W_H = np.swapaxes(W, 1, 2).conj()
    G_Heff = scale * (coeff @ W_H)
    dsr_dPrad = -0.5 / Prad * float(np.real(np.vdot(HW, coeff)))
    G_W = scale * (np.swapaxes(Heff, 1, 2).conj() @ coeff) + (2.0 * dsr_dPrad) * RW
    C_W = W @ W_H
    G_P = np.swapaxes(H_fd, 1, 2).conj() @ G_Heff + (2.0 * dsr_dPrad) * (P @ C_W)
    G_X = np.zeros((N, N_tot, N_RF), dtype=np.complex128)
    G_X[:, N_RF:, :] = G_P
    Y = np.linalg.solve(Mn.conj(), G_X)
    wX = (-1j * Z0 * F1)[:, None, None] * X
    wX_2d = np.transpose(wX, (1, 0, 2)).reshape(N_tot, N * N_RF)
    Yc_2d = np.transpose(Y.conj(), (1, 0, 2)).reshape(N_tot, N * N_RF)
    S_mat = wX_2d.real @ Yc_2d.real.T - wX_2d.imag @ Yc_2d.imag.T
    GB = 0.5 * (S_mat + S_mat.T)
    g_bc = adjoint_B_to_bc(GB, triu_i, triu_j, off_mask)
    return sr, g_bc, G_W

def obj_grad_evd_sm_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask):
    """Fairly optimized BLAS-3 Steelman-3 (Naive EVD + SM explicitly forming P_n)."""
    N, K, _ = H_fd.shape
    N_tot = N_T + N_RF
    Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
    lam, U = eigh(Bc)
    E1_hat = np.ascontiguousarray(U[:N_RF, :].T)
    one_hat = np.sum(U, axis=0)
    U2 = U[N_RF:, :]

    c_n = 1.0 + 1j * Z0 * (N_tot + 1.0) * F2
    a_n = 1j * Z0 * F1
    d_n = 1j * Z0 * F2
    inv_D = 1.0 / (c_n[:, None] + a_n[:, None] * lam[None, :])
    v = inv_D * one_hat[None, :]
    alpha = d_n / (1.0 - d_n * (v @ one_hat))
    vE1 = v @ E1_hat
    X_hat = inv_D[:, :, None] * E1_hat[None, :, :] + (alpha[:, None, None] * v[:, :, None]) * vE1[:, None, :]

    # Explicitly form P_n = U2 @ X_hat_n using BLAS-3 real GEMM!
    X_2d = np.transpose(X_hat, (1, 0, 2)).reshape(N_tot, N * N_RF)
    P_2d = U2 @ X_2d.real + 1j * (U2 @ X_2d.imag)
    P = np.transpose(P_2d.reshape(N_T, N, N_RF), (1, 0, 2))

    Heff = H_fd @ P
    R_gram = np.swapaxes(P, 1, 2).conj() @ P
    RW = R_gram @ W
    Prad = float(np.real(np.vdot(W, RW)))
    scale = np.sqrt(PT / max(Prad, 1e-30))
    HW = (Heff @ W) * scale
    abs2 = HW.real**2 + HW.imag**2
    sig = np.diagonal(abs2, axis1=1, axis2=2)
    tot = np.sum(abs2, axis=2) + sigma2
    interf = tot - sig
    sr = float(np.sum(np.log2(tot / interf)) / N)

    c_kl = np.broadcast_to((1.0 / tot[:, :, None]) - (1.0 / interf[:, :, None]), (N, K, K)).copy()
    idx_k = np.arange(K)
    c_kl[:, idx_k, idx_k] = 1.0 / tot
    coeff = (2.0 / (N * np.log(2.0))) * c_kl * HW
    W_H = np.swapaxes(W, 1, 2).conj()
    G_Heff = scale * (coeff @ W_H)
    dsr_dPrad = -0.5 / Prad * float(np.real(np.vdot(HW, coeff)))
    G_W = scale * (np.swapaxes(Heff, 1, 2).conj() @ coeff) + (2.0 * dsr_dPrad) * RW
    C_W = W @ W_H
    G_P = np.swapaxes(H_fd, 1, 2).conj() @ G_Heff + (2.0 * dsr_dPrad) * (P @ C_W)

    GP_2d = np.transpose(G_P, (1, 0, 2)).reshape(N_T, N * N_RF)
    G_hat_2d = U2.T @ GP_2d.real + 1j * (U2.T @ GP_2d.imag)
    G_hat = np.transpose(G_hat_2d.reshape(N_tot, N, N_RF), (1, 0, 2))

    inv_Dc = inv_D.conj()
    vc = v.conj()
    ac = alpha.conj()
    vG = np.sum(vc[:, :, None] * G_hat, axis=1)
    Y_hat = inv_Dc[:, :, None] * G_hat + (ac[:, None, None] * vc[:, :, None]) * vG[:, None, :]

    wX = (-1j * Z0 * F1)[:, None, None] * X_hat
    wX_2d = np.transpose(wX, (1, 0, 2)).reshape(N_tot, N * N_RF)
    Yc_2d = np.transpose(Y_hat.conj(), (1, 0, 2)).reshape(N_tot, N * N_RF)
    S_hat = wX_2d.real @ Yc_2d.real.T - wX_2d.imag @ Yc_2d.imag.T
    S_hat = 0.5 * (S_hat + S_hat.T)
    GB = U @ S_hat @ U.T
    g_bc = adjoint_B_to_bc(GB, triu_i, triu_j, off_mask)
    return sr, g_bc, G_W

def main():
    rng = np.random.default_rng(123)
    sigma2 = 1.0
    print("=== Fair BLAS-3 Per-Evaluation Comparison (1-thread Mac) ===")
    configs = [
        (64, 4, 4, 64, 16),
        (64, 8, 4, 64, 16),
        (64, 4, 4, 128, 16),
        (64, 8, 4, 128, 16),
        (64, 4, 4, 256, 16),
        (128, 8, 4, 128, 16),
    ]
    for N_T, N_RF, K, N, D in configs:
        N_tot = N_T + N_RF
        triu_i, triu_j = np.triu_indices(N_tot)
        off_mask = (triu_i != triu_j)
        omegas, F1, F2 = make_subcarrier_coeffs(N, BW=100e6 if N <= 64 else 200e6)
        H_td, H_fd = make_channel(42, N_T, K, N, D)
        bc = rng.uniform(B_MIN, B_MAX, size=len(triu_i))
        W = (rng.standard_normal((N, N_RF, K)) + 1j * rng.standard_normal((N, N_RF, K))) * 0.1
        PT = N * 10**(5.0 / 10.0)
        # warmup + check exactness
        s1, g1, w1 = obj_grad_batched_lu_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        s2, g2, w2 = obj_grad_evd_sm_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        s3, g3, w3 = obj_grad_ours_blas3(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask, profile=(N_T==64 and N==64 and N_RF==4))
        assert abs(s1 - s3) < 1e-12 and np.linalg.norm(g1 - g3)/np.linalg.norm(g1) < 1e-12
        assert np.linalg.norm(w1 - w3)/np.linalg.norm(w1) < 1e-12

        reps = 8 if N_T == 64 else 4
        t0 = time.perf_counter()
        for _ in range(reps):
            obj_grad_batched_lu_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        t_lu = (time.perf_counter() - t0) / reps * 1000

        t0 = time.perf_counter()
        for _ in range(reps):
            obj_grad_evd_sm_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        t_sm = (time.perf_counter() - t0) / reps * 1000

        t0 = time.perf_counter()
        for _ in range(reps):
            obj_grad_ours_blas3(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        t_ou = (time.perf_counter() - t0) / reps * 1000

        print(f"NT={N_T:3d} NRF={N_RF} N={N:3d} | LU={t_lu:6.2f}ms | EVD+SM={t_sm:5.2f}ms | Ours={t_ou:5.2f}ms | vsLU={t_lu/t_ou:5.2f}x | vsEVD+SM={t_sm/t_ou:4.2f}x")

    # End-to-end Joint (bc, W) L-BFGS-B on Peng26 standard setting (NT=64, NRF=4 & 8, K=4, N=64, SNR=5dB)
    print("\n=== Joint (bc, W) L-BFGS-B End-to-End (NT=64, K=4, N=64, SNR=5dB, Peng26 Eq.53 digital check) ===")
    for N_RF in [4, 8]:
        N_T, K, N, D = 64, 4, 64, 16
        N_tot = N_T + N_RF
        triu_i, triu_j = np.triu_indices(N_tot)
        off_mask = (triu_i != triu_j)
        omegas, F1, F2 = make_subcarrier_coeffs(N, BW=100e6)
        H_td, H_fd = make_channel(7, N_T, K, N, D, eps_pdp=3.0)
        PT = N * 10**(5.0 / 10.0)

        # Digital benchmark per Peng26 Eq. (53): effective signal is (1/2) H W_D, ||W_D||_F^2 <= PT
        W_dig = np.conj(np.swapaxes(H_fd, 1, 2))
        R_id = np.broadcast_to(np.eye(N_T, dtype=np.complex128), (N, N_T, N_T)).copy()
        W_dig = wmmse_update_W(0.5 * H_fd, R_id, W_dig, PT, sigma2, n_inner=15)
        sr_dig_half, *_ = sum_rate_from_Heff_R(0.5 * H_fd, R_id, W_dig, PT, sigma2)
        W_dig_full = wmmse_update_W(H_fd, R_id, W_dig, PT, sigma2, n_inner=15)
        sr_dig_full, *_ = sum_rate_from_Heff_R(H_fd, R_id, W_dig_full, PT, sigma2)

        # Joint variable vector: [bc_scaled, W.real, W.imag]
        nb = len(triu_i)
        nw = N * N_RF * K
        bc_scale = 0.05  # normalize bc to O(1) for L-BFGS-B conditioning!
        bc0 = rng.uniform(B_MIN, B_MAX, size=nb)
        W0 = (rng.standard_normal((N, N_RF, K)) + 1j * rng.standard_normal((N, N_RF, K))) * 0.1
        z0 = np.concatenate([bc0 / bc_scale, W0.real.ravel(), W0.imag.ravel()])
        bounds = [(B_MIN / bc_scale, B_MAX / bc_scale)] * nb + [(None, None)] * (2 * nw)

        def fun_joint_ours(z):
            bc = z[:nb] * bc_scale
            W = (z[nb:nb+nw] + 1j * z[nb+nw:]).reshape(N, N_RF, K)
            sr, g_bc, G_W = obj_grad_ours_blas3(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
            # Note: df = Re Tr(G_W^H dW) = sum (G_W.real dW.real + G_W.imag dW.imag)
            # Check factor 2! In sum_rate_from_Heff_R: coeff = 2/(N ln2) c_kl HW,
            # so d(sr) = Re sum coeff * d(HW)^* = Re sum (scale Heff^H coeff) * dW^* = sum Re(G_W) dW_r + Im(G_W) dW_i
            g = np.concatenate([g_bc * bc_scale, G_W.real.ravel(), G_W.imag.ravel()])
            return -sr, -g

        # Verify joint W gradient vs FD
        eps = 1e-7
        f0, g0 = fun_joint_ours(z0)
        z_p = z0.copy(); z_p[nb + 5] += eps
        z_m = z0.copy(); z_m[nb + 5] -= eps
        fd_w = (fun_joint_ours(z_p)[0] - fun_joint_ours(z_m)[0]) / (2 * eps)
        w_err = abs(fd_w - g0[nb + 5]) / max(abs(fd_w), 1e-12)

        t0 = time.perf_counter()
        res = minimize(fun_joint_ours, z0, method="L-BFGS-B", jac=True, bounds=bounds, options={"maxiter": 120, "ftol": 1e-9})
        dt_ou = time.perf_counter() - t0
        bc_opt = res.x[:nb] * bc_scale
        W_opt = (res.x[nb:nb+nw] + 1j * res.x[nb+nw:]).reshape(N, N_RF, K)
        sr_nl = eval_exact_nonlinear_circuit_rate(bc_opt, W_opt, H_fd, omegas, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        print(f"NRF={N_RF} | W-grad FD err={w_err:.2e} | Digital(1/2)={sr_dig_half:.3f} (Full={sr_dig_full:.3f})")
        print(f"  Ours Joint L-BFGS-B: sr_affine={-res.fun:.4f} ({100*(-res.fun)/sr_dig_full:.1f}% full, {100*(-res.fun)/sr_dig_half:.1f}% half) | nl_Eq8={sr_nl:.4f} | t={dt_ou:.3f}s (nit={res.nit}, nfev={res.nfev})")

if __name__ == "__main__":
    main()
