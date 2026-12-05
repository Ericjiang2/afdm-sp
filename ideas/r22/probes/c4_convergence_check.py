"""Cycle 4 Probe 5: Contiguous-FFT / Zero-Einsum Loewner-Fourier + Full Convergence vs Peng26 ADMM"""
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
    unpack_bc_to_B, adjoint_B_to_bc, sum_rate_from_Heff_R, wmmse_update_W
)
from c4_peng26_profile_e2e import obj_grad_batched_lu_blas3, obj_grad_evd_sm_blas3, obj_grad_ours_blas3
from c4_peng26_vs_admm_probe import peng26_bcd_admm, eval_exact_nonlinear_circuit_with_W_reopt

def obj_grad_lf_fast(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask):
    """Contiguous BLAS-3 / Zero-Einsum Exact Loewner-Fourier Tap-Domain Collapsed Operator."""
    D, K, _ = H_td.shape
    N_tot = N_T + N_RF
    R = N_RF + 1
    Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
    lam, U = eigh(Bc)

    E1_hat = np.ascontiguousarray(U[:N_RF, :].T)    # (N_tot, N_RF)
    one_hat = np.sum(U, axis=0)                     # (N_tot,)
    V = np.empty((N_tot, R), dtype=np.float64)
    V[:, :N_RF] = E1_hat
    V[:, N_RF] = one_hat
    U2 = U[N_RF:, :]                                # (N_T, N_tot)

    c_n = 1.0 + 1j * Z0 * (N_tot + 1.0) * F2
    a_n = 1j * Z0 * F1
    d_n = 1j * Z0 * F2
    w_n = -a_n
    inv_D = 1.0 / (c_n[:, None] + a_n[:, None] * lam[None, :])  # (N, N_tot)
    v = inv_D * one_hat[None, :]                                # (N, N_tot)
    alpha = d_n / (1.0 - d_n * (v @ one_hat))                   # (N,)
    q_n = alpha[:, None] * (v @ E1_hat)                         # (N, N_RF)

    K_mat = np.zeros((N, R, N_RF), dtype=np.complex128)
    idx_r = np.arange(N_RF)
    K_mat[:, idx_r, idx_r] = 1.0
    K_mat[:, N_RF, :] = q_n

    X_hat = inv_D[:, :, None] * (E1_hat[None, :, :] + one_hat[None, :, None] * q_n[:, None, :])

    # Tap-domain real projection + 1D FFT along axis=0
    H_td_2d = H_td.reshape(D * K, N_T)
    H_hat_td_2d = H_td_2d.real @ U2 + 1j * (H_td_2d.imag @ U2)  # (D*K, N_tot)
    H_hat = np.fft.fft(H_hat_td_2d.reshape(D, K, N_tot), n=N, axis=0)  # (N, K, N_tot)

    # Pillar 1: Lossless port-conservation power Gram
    Heff = H_hat @ X_hat                                        # (N, K, N_RF)
    S11 = np.matmul(E1_hat.T, X_hat)                            # (N, N_RF, N_RF)
    S11_H = np.swapaxes(S11, 1, 2).conj()
    R_gram = 0.5 * (S11 + S11_H) - S11_H @ S11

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
    G_Heff = scale * (coeff @ W_H)                              # (N, K, N_RF)
    dsr_dPrad = -0.5 / Prad * float(np.real(np.vdot(HW, coeff)))
    G_W = scale * (np.swapaxes(Heff, 1, 2).conj() @ coeff) + (2.0 * dsr_dPrad) * RW

    C_W = W @ W_H
    G_S11 = dsr_dPrad * (C_W - 2.0 * (S11 @ C_W))

    # Conjugate SM scalar u_n using batched matvec (zero einsum!)
    Hv = (H_hat @ v[:, :, None])[:, :, 0]                       # (N, K)
    vE1_c = v.conj() @ E1_hat                                   # (N, N_RF)
    vG = (Hv.conj()[:, None, :] @ G_Heff)[:, 0, :] + (vE1_c[:, None, :] @ G_S11)[:, 0, :]
    u_n = alpha.conj()[:, None] * vG

    L_mat = np.empty((N, R, N_RF), dtype=np.complex128)
    L_mat[:, :N_RF, :] = G_S11
    L_mat[:, N_RF, :] = u_n

    M_mat = K_mat @ np.swapaxes(G_Heff, 1, 2).conj()            # (N, R, K)
    Q_mat = K_mat @ np.swapaxes(L_mat, 1, 2).conj()             # (N, R, R)

    # Pillar 4: Contiguous axis=0 FFT + Pure Real BLAS-3 GEMMs!
    # 1) B_{n, i, k} = inv_D[n, i] * (V @ M_mat[n])[i, k]
    #    Compute M_flat (R, N*K) -> V @ M_flat -> (N_tot, N, K) -> transpose to (N, N_tot, K) OR
    #    Better: (M_mat^T reshaped (N*K, R)) @ V^T -> directly (N, K, N_tot) CONTIGUOUS for axis=0 FFT!
    Mt_2d = np.swapaxes(M_mat, 1, 2).reshape(N * K, R)          # (N*K, R)
    # Real BLAS-3: (N*K, R) @ (R, N_tot) -> (N, K, N_tot)
    VM_nki = (Mt_2d.real @ V.T + 1j * (Mt_2d.imag @ V.T)).reshape(N, K, N_tot)
    dVM_nki = VM_nki * inv_D[:, None, :]                        # (N, K, N_tot) contiguous!
    A_dki = np.fft.fft(dVM_nki, n=N, axis=0)[:D, :, :]          # (D, K, N_tot) contiguous axis=0 FFT!
    A_2d_T = A_dki.reshape(D * K, N_tot)                        # (DK, N_tot) -> A_2d = A_2d_T.T
    # T1_real = Re(A_2d_T.T @ H_hat_td_2d) = A_2d_T.real.T @ H_hat_td_2d.real - A_2d_T.imag.T @ H_hat_td_2d.imag
    T1_real = A_2d_T.real.T @ H_hat_td_2d.real - A_2d_T.imag.T @ H_hat_td_2d.imag

    # 2) MH = M_mat @ H_hat (N, R, N_tot); Z2 = sum_n inv_D[n, j] MH[n, r, j]
    MH = M_mat @ H_hat                                          # (N, R, N_tot)
    Z2_real = np.sum(inv_D.real[:, None, :] * MH.real - inv_D.imag[:, None, :] * MH.imag, axis=0)  # (R, N_tot)

    # 3) Subspace W1, W2_T via real part of inv_D^T @ Q_flat!
    Q_flat = Q_mat.reshape(N, R * R)
    dQ_real = (inv_D.real.T @ Q_flat.real - inv_D.imag.T @ Q_flat.imag).reshape(N_tot, R, R)
    # W1_real[i, s] = sum_r V[i, r] dQ_real[i, r, s]
    W1_real = (V[:, None, :] @ dQ_real)[:, 0, :]                # (N_tot, R)
    # W2_T_real[r, j] = sum_s dQ_real[j, r, s] V[j, s]
    W2_T_real = (dQ_real @ V[:, :, None])[:, :, 0].T            # (R, N_tot)

    Num_real = (V @ (Z2_real + W2_T_real)) - (W1_real @ V.T) - T1_real

    diff = lam[None, :] - lam[:, None]
    near_deg = np.abs(diff) < 1e-7
    S_hat = Num_real / np.where(near_deg, 1.0, diff)

    # Exact diagonal
    wd2 = w_n[:, None] * (inv_D ** 2)                           # (N, N_tot)
    wd2_MH_r = np.sum(wd2.real[:, None, :] * MH.real - wd2.imag[:, None, :] * MH.imag, axis=0)  # (R, N_tot)
    wd2_Q_r = (wd2.real.T @ Q_flat.real - wd2.imag.T @ Q_flat.imag).reshape(N_tot, R, R)
    diag_ch = np.sum(V * wd2_MH_r.T, axis=1)
    diag_sub = np.sum(V * (wd2_Q_r @ V[:, :, None])[:, :, 0], axis=1)
    np.fill_diagonal(S_hat, diag_ch + diag_sub)

    off_deg_i, off_deg_j = np.where(near_deg & (~np.eye(N_tot, dtype=bool)))
    if len(off_deg_i) > 0:
        for ii, jj in zip(off_deg_i, off_deg_j):
            wd_ij = w_n * inv_D[:, ii] * inv_D[:, jj]
            val_ch = np.sum(wd_ij * (V[ii] @ MH[:, :, jj].T))
            val_sub = np.sum(wd_ij * ((Q_mat @ V[jj]) @ V[ii]))
            S_hat[ii, jj] = float(np.real(val_ch + val_sub))

    S_hat = 0.5 * (S_hat + S_hat.T)
    GB = U @ S_hat @ U.T
    g_bc = adjoint_B_to_bc(GB, triu_i, triu_j, off_mask)
    return sr, g_bc, G_W

def main():
    rng = np.random.default_rng(123)
    sigma2 = 1.0
    print("=== Optimized Zero-Einsum Contiguous-FFT Loewner-Fourier Speedup (1-thread Mac) ===")
    for N_T, N_RF, K, N, D in [
        (64, 4, 4, 64, 16),
        (64, 8, 4, 64, 16),
        (64, 4, 4, 128, 16),
        (64, 8, 4, 128, 16),
        (64, 4, 4, 256, 16),
        (64, 8, 4, 256, 16),
        (128, 8, 4, 128, 16),
        (128, 8, 4, 256, 16),
    ]:
        N_tot = N_T + N_RF
        triu_i, triu_j = np.triu_indices(N_tot)
        off_mask = (triu_i != triu_j)
        _, F1, F2 = make_subcarrier_coeffs(N, BW=100e6 if N <= 64 else 200e6)
        H_td, H_fd = make_channel(42, N_T, K, N, D)
        bc = rng.uniform(-0.002, 0.002, size=len(triu_i))
        W = (rng.standard_normal((N, N_RF, K)) + 1j * rng.standard_normal((N, N_RF, K))) * 0.1
        PT = N * 10**(5.0 / 10.0)
        s1, g1, _ = obj_grad_batched_lu_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        s2, g2, _ = obj_grad_evd_sm_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        s3, g3, _ = obj_grad_ours_blas3(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        s4, g4, _ = obj_grad_lf_fast(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        err = np.linalg.norm(g1 - g4) / np.linalg.norm(g1)

        reps = 10 if N_T == 64 and N <= 128 else 5
        def bench(fn):
            t0 = time.perf_counter()
            for _ in range(reps): fn()
            return (time.perf_counter() - t0) / reps * 1000
        t_lu = bench(lambda: obj_grad_batched_lu_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask))
        t_sm = bench(lambda: obj_grad_evd_sm_blas3(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask))
        t_p3 = bench(lambda: obj_grad_ours_blas3(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask))
        t_lf = bench(lambda: obj_grad_lf_fast(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask))
        print(f"NT={N_T:3d} NRF={N_RF} N={N:3d} | LU={t_lu:6.2f} EVD={t_sm:6.2f} P3={t_p3:5.2f} LF={t_lf:5.2f}ms | vsLU={t_lu/t_lf:5.2f}x vsEVD={t_sm/t_lf:5.2f}x vsP3={t_p3/t_lf:4.2f}x | err={err:.1e}")

    # Full convergence check at Peng26 abstract point: NT=64, NRF=8, K=4, N=64, SNR=5dB, tau_rms/Ts = 0.75 (eps_pdp=0.78)
    print("\n=== Full Convergence Check: Peng26 Abstract Point (NT=64, NRF=8, K=4, N=64, SNR=5dB, tau_rms/Ts=0.75) ===")
    N_T, N_RF, K, N, D = 64, 8, 4, 64, 16
    N_tot = N_T + N_RF
    triu_i, triu_j = np.triu_indices(N_tot)
    off_mask = (triu_i != triu_j)
    omegas, F1, F2 = make_subcarrier_coeffs(N, BW=100e6)
    # Find eps_pdp giving tau_rms/Ts = 0.75
    eps_pdp = 0.78
    idx = np.arange(D); p = np.exp(-idx/eps_pdp); p /= p.sum()
    tau_rms = np.sqrt(np.sum(p * (idx - np.sum(p*idx))**2))
    H_td, H_fd = make_channel(7, N_T, K, N, D, eps_pdp=eps_pdp)
    PT = N * 10**(5.0 / 10.0)
    R_id = np.broadcast_to(np.eye(N_T, dtype=np.complex128), (N, N_T, N_T)).copy()
    W_dig = wmmse_update_W(H_fd, R_id, np.conj(np.swapaxes(H_fd, 1, 2)), PT, sigma2, n_inner=25)
    sr_dig, *_ = sum_rate_from_Heff_R(H_fd, R_id, W_dig, PT, sigma2)

    bc0 = rng.uniform(-0.002, 0.002, size=len(triu_i))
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

    nb = len(triu_i); nw = N * N_RF * K
    bc_scale = 0.005
    z0 = np.concatenate([bc0 / bc_scale, W0.real.ravel(), W0.imag.ravel()])
    bounds = [(B_MIN / bc_scale, B_MAX / bc_scale)] * nb + [(None, None)] * (2 * nw)
    t0 = time.perf_counter()
    def fun(z):
        bc = z[:nb] * bc_scale
        W_cur = (z[nb:nb+nw] + 1j * z[nb+nw:]).reshape(N, N_RF, K)
        sr, g_bc, G_W = obj_grad_lf_fast(bc, W_cur, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        return -sr, -np.concatenate([g_bc * bc_scale, G_W.real.ravel(), G_W.imag.ravel()])
    res = minimize(fun, z0, method="L-BFGS-B", jac=True, bounds=bounds,
                   options={"maxiter": 1500, "maxcor": 20, "ftol": 1e-10, "gtol": 1e-6})
    dt = time.perf_counter() - t0
    bc_opt = res.x[:nb] * bc_scale
    W_opt = (res.x[nb:nb+nw] + 1j * res.x[nb+nw:]).reshape(N, N_RF, K)
    sr_nl_raw, sr_nl_re = eval_exact_nonlinear_circuit_with_W_reopt(bc_opt, W_opt, H_fd, omegas, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
    print(f"tau_rms/Ts={tau_rms:.2f} | Digital={sr_dig:.4f} | LF-Ours={-res.fun:.4f} ({100*(-res.fun)/sr_dig:.2f}% of digital!) | LC_Eq8 reoptW={sr_nl_re:.4f} ({100*sr_nl_re/sr_dig:.2f}% dig!) | t={dt:.2f}s (nit={res.nit}, nfev={res.nfev})")

if __name__ == "__main__":
    main()
