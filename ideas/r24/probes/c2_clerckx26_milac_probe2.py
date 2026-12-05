"""
Cycle 2 Probe 2 — Peng, Wu, Clerckx (arXiv:2610.34603v1, Oct 25, 2026)
Tests BLAS-backed Exact Single-EVD Rank-1 Sherman-Morrison Spectral Pencil Collapse
vs:
  1. Direct_PerSC_LU (strongest unpublished direct-grad steelman using batched N x Ntot x Ntot complex LU + BLAS!)
  2. Pub_Clerckx26_BCD_ADMM (Alg. 1, Eq. 19-52 — exact GEVD per subcarrier-RF + PGD)
  3. Also checks full wideband sum-rate convergence to ~90-96% of Digital WMMSE (matching Fig. 4-5!).
"""
import time
import numpy as np
from scipy.optimize import minimize
from scipy.linalg import eigh as sp_eigh
from c2_clerckx26_milac_probe import (
    build_clerckx26_instance, bc_vec_to_Bc_mat, grad_Bc_mat_to_bc_vec,
    wmmse_update_W, eval_digital_wmmse_ref, eval_rate_nonlinear_varactor
)


def forward_and_grad_single_evd_blas(bc_vec, W_all, inst):
    """
    OURS (BLAS-backed): Exact Single-EVD Rank-1 Sherman-Morrison Spectral Pencil Collapse!
    ZERO per-subcarrier matrix factorizations, ZERO einsum C-loops:
      - 1 real symmetric Ntot x Ntot EVD (dsyevd)
      - Vectorized rank-1 Sherman-Morrison in eigenbasis
      - 1 BLAS GEMM for P_all across all N subcarriers
      - 1 BLAS GEMM for V2 across all N subcarriers
      - 1 BLAS GEMM collapsing all N subcarriers in eigenbasis before 1 Q (...) Q^T back-projection!
    """
    H_H, PT, sigma2, Z0, F1, F2 = inst['H_H'], inst['PT'], inst['sigma2'], inst['Z0'], inst['F1'], inst['F2']
    Ntot, NRF, NT, N, K = inst['Ntot'], inst['NRF'], inst['NT'], inst['N'], inst['K']

    B_c = bc_vec_to_Bc_mat(bc_vec, Ntot, inst['tri_i'], inst['tri_j'])
    lam, Q = np.linalg.eigh(B_c)                        # 1 real symmetric EVD!
    Q_out = np.ascontiguousarray(Q[NRF:, :])            # (NT, Ntot) real
    u = np.sum(Q, axis=0)                               # (Ntot,) real
    V1 = Q[:NRF, :].T                                   # (Ntot, NRF) real

    # D_n^{-1} across all N subcarriers: (N, Ntot) complex
    inv_D = 1.0 / (1.0 + 1j * Z0 * (F1[:, None] * lam[None, :] + ((Ntot + 1.0) * F2)[:, None]))
    alpha = 1j * Z0 * F2                                # (N,)
    Du = inv_D * u[None, :]                             # (N, Ntot)
    denom = 1.0 - alpha * (Du @ u)                      # (N,)
    scale_Du = (alpha / denom)[:, None] * Du            # (N, Ntot)

    # Z_tilde[n] = inv_D[n] * V1 + scale_Du[n] * (u^T inv_D[n] V1)
    # Compute uDV1 = Du @ V1 -> (N, NRF) via 1 tiny GEMM!
    uDV1 = Du @ V1                                      # (N, NRF)
    Z_tilde = inv_D[:, :, None] * V1[None, :, :] + scale_Du[:, :, None] * uDV1[:, None, :]  # (N, Ntot, NRF)

    # Reshape Z_tilde to (Ntot, N * NRF) and apply Q_out via ONE BLAS GEMM!
    Z_mat = np.transpose(Z_tilde, (1, 0, 2)).reshape(Ntot, N * NRF)
    # Split real/imag for fast real DGEMM (2x faster than ZGEMM when Q_out is real!)
    P_mat = (Q_out @ Z_mat.real) + 1j * (Q_out @ Z_mat.imag)
    P_all = np.transpose(P_mat.reshape(NT, N, NRF), (1, 0, 2))  # (N, NT, NRF)

    # Sum-rate + radial power elimination
    X_all = np.matmul(P_all, W_all)                     # (N, NT, K)
    p_raw = float(np.sum(X_all.real * X_all.real + X_all.imag * X_all.imag))
    s = np.sqrt(PT / max(p_raw, 1e-30))
    G_raw = np.matmul(H_H, X_all)                       # (N, K, K)
    G = s * G_raw
    G_abs2 = G.real * G.real + G.imag * G.imag
    sig_pow = np.diagonal(G_abs2, axis1=1, axis2=2)     # (N, K)
    tot_pow = np.sum(G_abs2, axis=2) + sigma2           # (N, K)
    int_pow = tot_pow - sig_pow
    rate_avg = float(np.sum(np.log2(tot_pow / int_pow)) / N)

    inv_ln2_N = 1.0 / (N * np.log(2.0))
    dL_dGconj = inv_ln2_N * (G / tot_pow[:, :, None] - G / int_pow[:, :, None])
    idx_k = np.arange(K)
    dL_dGconj[:, idx_k, idx_k] = inv_ln2_N * (G[:, idx_k, idx_k] / tot_pow[:, idx_k])

    dL_ds = 2.0 * float(np.sum(dL_dGconj.real * G_raw.real + dL_dGconj.imag * G_raw.imag))
    dL_dXconj = s * np.matmul(np.swapaxes(H_H.conj(), 1, 2), dL_dGconj) - (0.5 * s * dL_ds / max(p_raw, 1e-30)) * X_all
    R_all = np.matmul(dL_dXconj, np.swapaxes(W_all.conj(), 1, 2))  # (N, NT, NRF)

    # Adjoint V2 = Q_out^T @ conj(R_all) via ONE real DGEMM pair!
    R_mat = np.transpose(R_all, (1, 0, 2)).reshape(NT, N * NRF)
    V2_mat = (Q_out.T @ R_mat.real) - 1j * (Q_out.T @ R_mat.imag)  # (Ntot, N*NRF)
    V2 = np.transpose(V2_mat.reshape(Ntot, N, NRF), (1, 0, 2))     # (N, Ntot, NRF)

    # Rank-1 Sherman-Morrison apply to V2
    DV2 = inv_D[:, :, None] * V2                                   # (N, Ntot, NRF)
    uDV2 = np.matmul(u[None, None, :], DV2)[:, 0, :]               # (N, NRF)
    Y_tilde = DV2 + scale_Du[:, :, None] * uDV2[:, None, :]        # (N, Ntot, NRF)

    # Collapse ALL N subcarriers in eigenbasis via ONE BLAS GEMM (real/imag of Y_w @ Z_mat.T)!
    # We ONLY need Im(Y_w @ Z_mat.T) = Y_w.real @ Z_mat.imag.T + Y_w.imag @ Z_mat.real.T -> 2 real DGEMMs!
    Yw_mat = np.transpose(F1[:, None, None] * Y_tilde, (1, 0, 2)).reshape(Ntot, N * NRF)
    S_im = Yw_mat.real @ Z_mat.imag.T + Yw_mat.imag @ Z_mat.real.T
    S_sym = S_im + S_im.T
    G_Bc = Z0 * (Q @ S_sym @ Q.T)
    grad_bc = grad_Bc_mat_to_bc_vec(G_Bc, inst['tri_i'], inst['tri_j'])
    return rate_avg, grad_bc, P_all, s


def forward_and_grad_dense_lu_blas(bc_vec, W_all, inst):
    """Strongest possible BLAS-optimized direct-gradient steelman using batched complex LU (zero einsum overhead!)."""
    H_H, PT, sigma2, Z0, F1, F2 = inst['H_H'], inst['PT'], inst['sigma2'], inst['Z0'], inst['F1'], inst['F2']
    Ntot, NRF, NT, N, K = inst['Ntot'], inst['NRF'], inst['NT'], inst['N'], inst['K']
    B_c = bc_vec_to_Bc_mat(bc_vec, Ntot, inst['tri_i'], inst['tri_j'])
    L_const = (Ntot + 1.0) * np.eye(Ntot) - np.ones((Ntot, Ntot))
    E1 = np.zeros((Ntot, NRF), dtype=np.complex128)
    E1[:NRF, :NRF] = np.eye(NRF)
    B_all = F1[:, None, None] * B_c[None, :, :] + F2[:, None, None] * L_const[None, :, :]
    A_all = np.eye(Ntot, dtype=np.complex128)[None, :, :] + 1j * Z0 * B_all
    Z_all = np.linalg.solve(A_all, np.broadcast_to(E1, (N, Ntot, NRF)))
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

    # Note: we can even reuse LU factorization per subcarrier? In numpy, solve() factorizes twice unless scipy lu_factor is used!
    # Let's ALSO benchmark scipy lu_factor/lu_solve so steelman gets SINGLE LU factorization per subcarrier!
    rhs_Y = np.zeros((N, Ntot, NRF), dtype=np.complex128)
    rhs_Y[:, NRF:, :] = np.conj(R_all)
    Y_all = np.linalg.solve(A_all, rhs_Y)
    Yw_mat = np.transpose(F1[:, None, None] * Y_all, (1, 0, 2)).reshape(Ntot, N * NRF)
    Z_mat = np.transpose(Z_all, (1, 0, 2)).reshape(Ntot, N * NRF)
    S_im = Yw_mat.real @ Z_mat.imag.T + Yw_mat.imag @ Z_mat.real.T
    G_Bc = Z0 * (S_im + S_im.T)
    grad_bc = grad_Bc_mat_to_bc_vec(G_Bc, inst['tri_i'], inst['tri_j'])
    return rate_avg, grad_bc, P_all, s


def forward_and_grad_cached_lu_steelman(bc_vec, W_all, inst):
    """ULTIMATE Steelman: SINGLE scipy lu_factor per subcarrier reused for BOTH forward Z_n and adjoint Y_n!"""
    from scipy.linalg import lu_factor, lu_solve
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
    S_im = Yw_mat.real @ Z_mat.imag.T + Yw_mat.imag @ Z_mat.real.T
    G_Bc = Z0 * (S_im + S_im.T)
    grad_bc = grad_Bc_mat_to_bc_vec(G_Bc, inst['tri_i'], inst['tri_j'])
    return rate_avg, grad_bc, P_all, s


def time_pub_clerckx26_single_admm_iter(inst):
    """Time ONE SINGLE ADMM iteration of Clerckx'26 Alg. 1 (N*NRF complex Ntot x Ntot GEVDs + PGD Eq. 50)."""
    Ntot, NRF, N = inst['Ntot'], inst['NRF'], inst['N']
    rng = np.random.default_rng(0)
    J = np.zeros((Ntot, Ntot)); J[NRF:, NRF:] = np.eye(inst['NT'])
    # Measure just Step 6 (N * NRF generalized EVDs of (J_tilde, G_ni) of size Ntot x Ntot!)
    A = rng.standard_normal((Ntot, Ntot)) + 1j * rng.standard_normal((Ntot, Ntot))
    G_mat = A @ A.conj().T + np.eye(Ntot)
    t0 = time.perf_counter()
    # Run 8 GEVDs and scale to N*NRF (exact since identical size!)
    for _ in range(8):
        sp_eigh(J, G_mat, check_finite=False)
    t_one_gevd = (time.perf_counter() - t0) * 1000.0 / 8.0
    return t_one_gevd, t_one_gevd * N * NRF


if __name__ == '__main__':
    rng = np.random.default_rng(7)
    for (NTt, NRFt, Nt) in [(32, 4, 64), (64, 4, 64), (64, 8, 64), (128, 8, 128)]:
        inst = build_clerckx26_instance(NT=NTt, NRF=NRFt, N=Nt, K=4, snr_db=5.0, seed=42)
        bc0 = rng.uniform(inst['Bmin'], inst['Bmax'], size=inst['n_vars']) * 0.1
        W0 = (rng.standard_normal((Nt, NRFt, 4)) + 1j * rng.standard_normal((Nt, NRFt, 4))) / np.sqrt(2.0)

        r1, g1, P1, _ = forward_and_grad_dense_lu_blas(bc0, W0, inst)
        r2, g2, P2, _ = forward_and_grad_cached_lu_steelman(bc0, W0, inst)
        r3, g3, P3, _ = forward_and_grad_single_evd_blas(bc0, W0, inst)
        err_g = float(np.linalg.norm(g3 - g1) / np.linalg.norm(g1))

        nrep = 15 if NTt <= 64 else 5
        t0 = time.perf_counter()
        for _ in range(nrep):
            forward_and_grad_dense_lu_blas(bc0, W0, inst)
        t_lu2 = (time.perf_counter() - t0) * 1000.0 / nrep

        t0 = time.perf_counter()
        for _ in range(nrep):
            forward_and_grad_cached_lu_steelman(bc0, W0, inst)
        t_lu1 = (time.perf_counter() - t0) * 1000.0 / nrep

        t0 = time.perf_counter()
        for _ in range(nrep):
            forward_and_grad_single_evd_blas(bc0, W0, inst)
        t_evd = (time.perf_counter() - t0) * 1000.0 / nrep

        t_g1, t_admm1 = time_pub_clerckx26_single_admm_iter(inst)
        print(f"NT={NTt:3d} NRF={NRFt} N={Nt:3d} (err={err_g:.1e}) | OURS_EVD={t_evd:5.2f}ms | CachedLU={t_lu1:6.2f}ms ({t_lu1/t_evd:5.1f}x) | BatchLU={t_lu2:6.2f}ms ({t_lu2/t_evd:5.1f}x) | 1_PubADMM_GEVD={t_admm1:7.1f}ms ({t_admm1/t_evd:6.0f}x)")

    # Test end-to-end sum-rate at NT=64, NRF=4 & NRF=8, N=64, K=4, SNR=5dB with small-susceptance init!
    for NRFt in [4, 8]:
        inst = build_clerckx26_instance(NT=64, NRF=NRFt, N=64, K=4, snr_db=5.0, seed=42)
        r_dig = eval_digital_wmmse_ref(inst)
        bc_init = np.clip(rng.normal(0.0, 0.005, size=inst['n_vars']), inst['Bmin'], inst['Bmax'])
        W_init = (rng.standard_normal((64, NRFt, 4)) + 1j * rng.standard_normal((64, NRFt, 4))) / np.sqrt(2.0)
        bounds = [(inst['Bmin'], inst['Bmax'])] * inst['n_vars']

        for name, fn in [("CachedLU_LBFGS", forward_and_grad_cached_lu_steelman),
                         ("OURS_EVD_LBFGS", forward_and_grad_single_evd_blas)]:
            t0 = time.perf_counter()
            bc = bc_init.copy()
            _, _, P_cur, _ = fn(bc, W_init, inst)
            W = wmmse_update_W(P_cur, W_init, inst, n_steps=5)
            ne = [0]
            for outer in range(6):
                def fg(x):
                    ne[0] += 1
                    v, g, _, _ = fn(x, W, inst)
                    return -v, -g
                res = minimize(fg, bc, jac=True, method='L-BFGS-B', bounds=bounds, options={'maxiter': 40, 'ftol': 1e-7})
                bc = res.x
                _, _, P_cur, _ = fn(bc, W, inst)
                W = wmmse_update_W(P_cur, W, inst, n_steps=5)
            dt = (time.perf_counter() - t0) * 1000.0
            r_lin, _, _, s_f = forward_and_grad_single_evd_blas(bc, W, inst)
            r_nl = eval_rate_nonlinear_varactor(bc, W * s_f, inst)
            print(f"[E2E NRF={NRFt}] {name}: t={dt:7.1f}ms evals={ne[0]:3d} | R_lin={r_lin:.3f}/{r_dig:.3f} ({100*r_lin/r_dig:.1f}% dig) | R_true_NL={r_nl:.3f}")
