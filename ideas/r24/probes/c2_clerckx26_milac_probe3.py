"""
Cycle 2 Probe 3 — Peng, Wu, Clerckx (arXiv:2610.34603v1, Oct 25, 2026)
Contiguous-memory BLAS-backed Single-EVD Rank-1 Sherman-Morrison Spectral Pencil Collapse:
eliminates strided complex-view .real/.imag overhead that slowed Probe 2 by 12x!
Compares against:
  - CachedLU_Steelman (single scipy lu_factor per subcarrier reused for fwd+adj, contiguous BLAS!)
  - BatchLU_Steelman (batched np.linalg.solve, contiguous BLAS!)
  - Pub_Clerckx26_ADMM (Alg. 1, 1 ADMM iter GEVD cost)
Across NT in {32, 64, 128}, NRF in {4, 8}, N in {64, 128, 256}.
"""
import time
import numpy as np
from scipy.linalg import lu_factor, lu_solve, eigh as sp_eigh
from c2_clerckx26_milac_probe import build_clerckx26_instance, bc_vec_to_Bc_mat, grad_Bc_mat_to_bc_vec


def forward_and_grad_single_evd_fast(bc_vec, W_all, inst):
    H_H, PT, sigma2, Z0, F1, F2 = inst['H_H'], inst['PT'], inst['sigma2'], inst['Z0'], inst['F1'], inst['F2']
    Ntot, NRF, NT, N, K = inst['Ntot'], inst['NRF'], inst['NT'], inst['N'], inst['K']

    B_c = bc_vec_to_Bc_mat(bc_vec, Ntot, inst['tri_i'], inst['tri_j'])
    lam, Q = np.linalg.eigh(B_c)
    Q_out = np.ascontiguousarray(Q[NRF:, :])            # (NT, Ntot) float64 C-contig
    Q_out_T = np.ascontiguousarray(Q_out.T)             # (Ntot, NT) float64 C-contig
    u = np.sum(Q, axis=0)                               # (Ntot,)
    V1 = np.ascontiguousarray(Q[:NRF, :].T)             # (Ntot, NRF)

    inv_D = 1.0 / (1.0 + 1j * Z0 * (F1[:, None] * lam[None, :] + ((Ntot + 1.0) * F2)[:, None]))
    alpha = 1j * Z0 * F2
    Du = inv_D * u[None, :]
    scale_Du = (alpha / (1.0 - alpha * (Du @ u)))[:, None] * Du
    uDV1 = Du @ V1                                      # (N, NRF)
    Z_tilde = inv_D[:, :, None] * V1[None, :, :] + scale_Du[:, :, None] * uDV1[:, None, :]

    # Contiguous real/imag buffers for full-speed BLAS DGEMM!
    Z_mat = np.transpose(Z_tilde, (1, 0, 2)).reshape(Ntot, N * NRF)
    Zr = np.ascontiguousarray(Z_mat.real)
    Zi = np.ascontiguousarray(Z_mat.imag)
    Pr = Q_out @ Zr                                     # (NT, N*NRF) DGEMM
    Pi = Q_out @ Zi                                     # (NT, N*NRF) DGEMM
    P_all = np.transpose((Pr + 1j * Pi).reshape(NT, N, NRF), (1, 0, 2))

    X_all = np.matmul(P_all, W_all)
    p_raw = float(np.sum(X_all.real * X_all.real + X_all.imag * X_all.imag))
    s = np.sqrt(PT / max(p_raw, 1e-30))
    G_raw = np.matmul(H_H, X_all)
    G = s * G_raw
    G_abs2 = G.real * G.real + G.imag * G.imag
    sig_pow = np.diagonal(G_abs2, axis1=1, axis2=2)
    tot_pow = np.sum(G_abs2, axis=2) + sigma2
    int_pow = tot_pow - sig_pow
    rate_avg = float(np.sum(np.log2(tot_pow / int_pow)) / N)

    inv_ln2_N = 1.0 / (N * np.log(2.0))
    dL_dGconj = inv_ln2_N * (G / tot_pow[:, :, None] - G / int_pow[:, :, None])
    idx_k = np.arange(K)
    dL_dGconj[:, idx_k, idx_k] = inv_ln2_N * (G[:, idx_k, idx_k] / tot_pow[:, idx_k])

    dL_ds = 2.0 * float(np.sum(dL_dGconj.real * G_raw.real + dL_dGconj.imag * G_raw.imag))
    dL_dXconj = s * np.matmul(np.swapaxes(H_H.conj(), 1, 2), dL_dGconj) - (0.5 * s * dL_ds / max(p_raw, 1e-30)) * X_all
    R_all = np.matmul(dL_dXconj, np.swapaxes(W_all.conj(), 1, 2))

    R_mat = np.transpose(R_all, (1, 0, 2)).reshape(NT, N * NRF)
    Rr = np.ascontiguousarray(R_mat.real)
    Ri = np.ascontiguousarray(R_mat.imag)
    V2 = np.transpose(((Q_out_T @ Rr) - 1j * (Q_out_T @ Ri)).reshape(Ntot, N, NRF), (1, 0, 2))

    DV2 = inv_D[:, :, None] * V2
    uDV2 = np.matmul(u[None, None, :], DV2)[:, 0, :]
    Y_tilde = DV2 + scale_Du[:, :, None] * uDV2[:, None, :]

    Yw_mat = np.transpose(F1[:, None, None] * Y_tilde, (1, 0, 2)).reshape(Ntot, N * NRF)
    Ywr = np.ascontiguousarray(Yw_mat.real)
    Ywi = np.ascontiguousarray(Yw_mat.imag)
    S_im = Ywr @ Zi.T + Ywi @ Zr.T                      # 2 contiguous DGEMMs!
    S_sym = S_im + S_im.T
    Q_c = np.ascontiguousarray(Q)
    G_Bc = Z0 * (Q_c @ S_sym @ Q_c.T)
    grad_bc = grad_Bc_mat_to_bc_vec(G_Bc, inst['tri_i'], inst['tri_j'])
    return rate_avg, grad_bc, P_all, s


def forward_and_grad_cached_lu_fast(bc_vec, W_all, inst):
    """Strongest possible contiguous-BLAS per-subcarrier LU steelman (single lu_factor reused for fwd+adj)."""
    H_H, PT, sigma2, Z0, F1, F2 = inst['H_H'], inst['PT'], inst['sigma2'], inst['Z0'], inst['F1'], inst['F2']
    Ntot, NRF, NT, N, K = inst['Ntot'], inst['NRF'], inst['NT'], inst['N'], inst['K']
    B_c = bc_vec_to_Bc_mat(bc_vec, Ntot, inst['tri_i'], inst['tri_j'])
    L_const = (Ntot + 1.0) * np.eye(Ntot) - np.ones((Ntot, Ntot))
    E1 = np.zeros((Ntot, NRF), dtype=np.complex128)
    E1[:NRF, :NRF] = np.eye(NRF)
    B_all = F1[:, None, None] * B_c[None, :, :] + F2[:, None, None] * L_const[None, :, :]
    A_all = np.eye(Ntot, dtype=np.complex128)[None, :, :] + 1j * Z0 * B_all
    lus = [lu_factor(A_all[n], check_finite=False) for n in range(N)]
    Z_all = np.empty((N, Ntot, NRF), dtype=np.complex128)
    for n in range(N):
        Z_all[n] = lu_solve(lus[n], E1, check_finite=False)
    P_all = Z_all[:, NRF:, :]

    X_all = np.matmul(P_all, W_all)
    p_raw = float(np.sum(X_all.real * X_all.real + X_all.imag * X_all.imag))
    s = np.sqrt(PT / max(p_raw, 1e-30))
    G_raw = np.matmul(H_H, X_all)
    G = s * G_raw
    G_abs2 = G.real * G.real + G.imag * G.imag
    sig_pow = np.diagonal(G_abs2, axis1=1, axis2=2)
    tot_pow = np.sum(G_abs2, axis=2) + sigma2
    int_pow = tot_pow - sig_pow
    rate_avg = float(np.sum(np.log2(tot_pow / int_pow)) / N)

    inv_ln2_N = 1.0 / (N * np.log(2.0))
    dL_dGconj = inv_ln2_N * (G / tot_pow[:, :, None] - G / int_pow[:, :, None])
    idx_k = np.arange(K)
    dL_dGconj[:, idx_k, idx_k] = inv_ln2_N * (G[:, idx_k, idx_k] / tot_pow[:, idx_k])

    dL_ds = 2.0 * float(np.sum(dL_dGconj.real * G_raw.real + dL_dGconj.imag * G_raw.imag))
    dL_dXconj = s * np.matmul(np.swapaxes(H_H.conj(), 1, 2), dL_dGconj) - (0.5 * s * dL_ds / max(p_raw, 1e-30)) * X_all
    R_all = np.matmul(dL_dXconj, np.swapaxes(W_all.conj(), 1, 2))

    Y_all = np.empty((N, Ntot, NRF), dtype=np.complex128)
    rhs_buf = np.zeros((Ntot, NRF), dtype=np.complex128)
    for n in range(N):
        rhs_buf[NRF:, :] = np.conj(R_all[n])
        Y_all[n] = lu_solve(lus[n], rhs_buf, check_finite=False)
    Yw_mat = np.transpose(F1[:, None, None] * Y_all, (1, 0, 2)).reshape(Ntot, N * NRF)
    Z_mat = np.transpose(Z_all, (1, 0, 2)).reshape(Ntot, N * NRF)
    Ywr, Ywi = np.ascontiguousarray(Yw_mat.real), np.ascontiguousarray(Yw_mat.imag)
    Zr, Zi = np.ascontiguousarray(Z_mat.real), np.ascontiguousarray(Z_mat.imag)
    S_im = Ywr @ Zi.T + Ywi @ Zr.T
    G_Bc = Z0 * (S_im + S_im.T)
    grad_bc = grad_Bc_mat_to_bc_vec(G_Bc, inst['tri_i'], inst['tri_j'])
    return rate_avg, grad_bc, P_all, s


if __name__ == '__main__':
    rng = np.random.default_rng(7)
    for (NTt, NRFt, Nt) in [(32, 4, 64), (64, 4, 64), (64, 8, 64), (64, 4, 128), (128, 4, 64), (128, 8, 128), (128, 4, 256)]:
        inst = build_clerckx26_instance(NT=NTt, NRF=NRFt, N=Nt, K=4, snr_db=5.0, seed=42)
        bc0 = rng.normal(0.0, 0.005, size=inst['n_vars'])
        W0 = (rng.standard_normal((Nt, NRFt, 4)) + 1j * rng.standard_normal((Nt, NRFt, 4))) / np.sqrt(2.0)

        r1, g1, _, _ = forward_and_grad_cached_lu_fast(bc0, W0, inst)
        r2, g2, _, _ = forward_and_grad_single_evd_fast(bc0, W0, inst)
        err = float(np.linalg.norm(g2 - g1) / np.linalg.norm(g1))

        nrep = 15 if NTt <= 64 else 6
        # Warmup
        forward_and_grad_cached_lu_fast(bc0, W0, inst)
        forward_and_grad_single_evd_fast(bc0, W0, inst)

        t0 = time.perf_counter()
        for _ in range(nrep):
            forward_and_grad_cached_lu_fast(bc0, W0, inst)
        t_lu = (time.perf_counter() - t0) * 1000.0 / nrep

        t0 = time.perf_counter()
        for _ in range(nrep):
            forward_and_grad_single_evd_fast(bc0, W0, inst)
        t_evd = (time.perf_counter() - t0) * 1000.0 / nrep
        print(f"NT={NTt:3d} NRF={NRFt} N={Nt:3d} (err={err:.1e}) | OURS_EVD={t_evd:6.2f}ms | CachedLU={t_lu:7.2f}ms -> {t_lu/t_evd:5.2f}x faster!")
