"""Cycle 4 Probe: Wideband Frequency-Dependent Hybrid Digital-MiLAC Beamforming
Anchor: Peng, Wu & Clerckx (arXiv:2610.34603v1, Oct 25, 2026)

Compares (all single-thread pinned):
  1. Gradient accuracy of Eigenbasis-Collapsed exact solver vs Finite Difference & Batched-LU
  2. Per-evaluation wall-clock timing across (N_T, N, N_RF):
       - Batched-LU (O(N * N_tot^3))  [Steelman-2]
       - Naive EVD+SM forming P_n     [Steelman-3]
       - Eigenbasis-Collapsed P_n-free + D-tap FFT [Ours]
  3. End-to-end optimization quality (sum-rate on BOTH affine Eq.(10) AND true nonlinear LC circuit Eq.(8)) & runtime:
       - Peng26 BCD-ADMM (Algorithm 1, exact Eqs. 19-52) [Published]
       - Shared-Spec Woodbury Peng26 BCD-ADMM            [Steelman-1]
       - Direct Batched-LU L-BFGS-B                      [Steelman-2]
       - Direct Naive-EVD+SM L-BFGS-B                    [Steelman-3]
       - Ours: Eigenbasis-Collapsed Direct L-BFGS-B (WMMSE-alternating & Joint)
"""
import os
for k in ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"]:
    os.environ[k] = "1"

import time
import numpy as np
from scipy.linalg import eigh, cho_factor, cho_solve
from scipy.optimize import minimize

# Circuit parameters from Peng et al. (arXiv:2610.34603, Sec II-B & footnote 1)
Z0 = 50.0
L1 = 2.5e-9
L2 = 0.7e-9
C_MIN = 0.2e-12
C_MAX = 3.0e-12
FC = 2.4e9
OMEGA_C = 2.0 * np.pi * FC
ALPHA1 = 2.0046e-10
BETA1 = -1.9968
ALPHA2 = 6.2775e-12
BETA2 = -0.0942

def exact_susceptance_from_C(C, omega):
    # Eq. (8): Y = 1/(j*w*L1) + 1/(j*w*L2 + 1/(j*w*C))
    # => B = -1/(w*L1) + w*C / (1 - w^2 * L2 * C)
    return -1.0 / (omega * L1) + (omega * C) / (1.0 - (omega**2) * L2 * C)

def C_from_Bc(Bc):
    # Eq. (9): C = (w_c^2 * L2 + w_c / (Bc + 1/(w_c*L1)))^{-1}
    return 1.0 / (OMEGA_C**2 * L2 + OMEGA_C / (Bc + 1.0 / (OMEGA_C * L1)))

B_MIN = exact_susceptance_from_C(C_MIN, OMEGA_C)
B_MAX = exact_susceptance_from_C(C_MAX, OMEGA_C)

def make_subcarrier_coeffs(N, BW=100e6):
    # Subcarrier frequencies centered at FC over [-BW/2, +BW/2)
    freqs = FC + (np.arange(N) - N / 2.0) * (BW / N)
    omegas = 2.0 * np.pi * freqs
    F1 = ALPHA1 * omegas + BETA1
    F2 = ALPHA2 * omegas + BETA2
    return omegas, F1, F2

def make_channel(seed, N_T, K, N, D=16, eps_pdp=3.0):
    rng = np.random.default_rng(seed)
    idx = np.arange(D)
    p = np.exp(-idx / eps_pdp)
    p = p / np.sum(p)
    # h_bar[d, k, m] ~ CN(0, p[d])
    H_td = np.zeros((D, K, N_T), dtype=np.complex128)
    for d in range(D):
        H_td[d] = np.sqrt(p[d] / 2.0) * (rng.standard_normal((K, N_T)) + 1j * rng.standard_normal((K, N_T)))
    # H_fd[n, k, m] = sum_d H_td[d, k, m] exp(-j 2pi n d / N)
    H_fd = np.fft.fft(H_td, n=N, axis=0)  # (N, K, N_T)
    return H_td, H_fd

def unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask):
    # bc contains upper-triangular entries (m <= m') of tunable components B_{c,m,m'}
    # Eq. (16d): [B]_{m,m'} = -B_{m,m'} (m != m'), [B]_{m,m} = sum_{q=1}^{N_tot} B_{m,q}
    M_comp = np.zeros((N_tot, N_tot), dtype=np.float64)
    M_comp[triu_i, triu_j] = bc
    M_comp[triu_j, triu_i] = bc
    B = -M_comp.copy()
    np.fill_diagonal(B, np.sum(M_comp, axis=1))
    return B

def adjoint_B_to_bc(GB, triu_i, triu_j, off_mask):
    # GB is symmetric N_tot x N_tot = d f / d B_c
    # df = sum_m GB[m,m] d(B_c[m,m]) + 2 sum_{m<m'} GB[m,m'] d(B_c[m,m'])
    # For m==m': B_c[m,m] has +1 * b_{m,m} -> grad = GB[m,m]
    # For m<m': B_c[m,m] has +b_{m,m'}, B_c[m',m'] has +b_{m,m'}, B_c[m,m']=B_c[m',m]=-b_{m,m'}
    # -> grad = GB[m,m] + GB[m',m'] - 2 * GB[m,m']
    diag = np.diag(GB)
    g = np.where(off_mask, diag[triu_i] + diag[triu_j] - 2.0 * GB[triu_i, triu_j], diag[triu_i])
    return g

def sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2=1.0):
    # Heff: (N, K, N_RF), R_gram: (N, N_RF, N_RF), W: (N, N_RF, K)
    # Homogeneous power normalization: W_tilde = sqrt(PT / Prad) * W
    N, K, N_RF = Heff.shape
    RW = np.einsum("nij,njk->nik", R_gram, W)
    Prad = float(np.real(np.einsum("nik,nik->", np.conj(W), RW)))
    scale = np.sqrt(PT / max(Prad, 1e-30))
    HW = np.einsum("nkj,njl->nkl", Heff, W) * scale  # (N, K, K)
    abs2 = np.abs(HW)**2
    sig = np.diagonal(abs2, axis1=1, axis2=2)  # (N, K)
    tot = np.sum(abs2, axis=2) + sigma2        # (N, K)
    interf = tot - sig
    rates = np.log2(tot / interf)
    return float(np.sum(rates) / N), Prad, scale, HW, sig, tot, interf

def eval_exact_nonlinear_circuit_rate(bc, W, H_fd, omegas, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask):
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
        Xn = np.linalg.solve(Mn, E1)
        P_all[n] = Xn[N_RF:, :]
    Heff = np.einsum("nkm,nmr->nkr", H_fd, P_all)
    R_gram = np.einsum("nmr,nms->nrs", np.conj(P_all), P_all)
    sr, *_ = sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2)
    return sr

# ------------------------------------------------------------------
# Method A: Steelman-2 (Batched Complex LU, O(N * N_tot^3))
# ------------------------------------------------------------------
def obj_grad_batched_lu(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask):
    N, K, _ = H_fd.shape
    N_tot = N_T + N_RF
    Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
    L0 = (N_tot + 1.0) * np.eye(N_tot) - np.ones((N_tot, N_tot))
    # Build M_n = I + j Z0 (F1[n] Bc + F2[n] L0) for all n
    Mn = (np.eye(N_tot)[None, :, :]
          + 1j * Z0 * (F1[:, None, None] * Bc[None, :, :] + F2[:, None, None] * L0[None, :, :]))
    E1 = np.zeros((N, N_tot, N_RF), dtype=np.complex128)
    E1[:, :N_RF, :] = np.eye(N_RF)[None, :, :]
    X = np.linalg.solve(Mn, E1)  # (N, N_tot, N_RF)
    P = X[:, N_RF:, :]           # (N, N_T, N_RF)
    Heff = np.einsum("nkm,nmr->nkr", H_fd, P)
    R_gram = np.einsum("nmr,nms->nrs", np.conj(P), P)
    sr, Prad, scale, HW, sig, tot, interf = sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2)

    # Wirtinger gradient d(sr)/d(Heff^*) and d(sr)/d(R_gram)
    # sr = (1/(N ln 2)) sum_{n,k} [ln(tot_{n,k}) - ln(interf_{n,k})]
    # Let c_{n,k,l} = 1/tot_{n,k} - (1_{l!=k})/interf_{n,k}
    # d(sr) = (2/(N ln 2)) Re sum_{n,k,l} c_{n,k,l} HW_{n,k,l} d(HW_{n,k,l}^*)
    c_kl = np.broadcast_to((1.0 / tot[:, :, None]) - (1.0 / interf[:, :, None]), (N, K, K)).copy()
    idx_k = np.arange(K)
    c_kl[:, idx_k, idx_k] = 1.0 / tot
    coeff = (2.0 / (N * np.log(2.0))) * c_kl * HW  # (N, K, K)
    # HW = scale * Heff @ W
    # d(sr)/d(Heff^*) = scale * coeff @ W^H  (with Re Tr(G^H dHeff))
    G_Heff = scale * np.einsum("nkl,nrl->nkr", coeff, np.conj(W))  # (N, K, N_RF)
    # Also scale depends on Prad = sum_n Tr(W_n^H R_n W_n):
    # d(scale)/d(Prad) = -0.5 * scale / Prad
    # d(sr)/d(scale) = Re sum coeff * (Heff @ W)^* = (1/scale) Re sum coeff * HW^*
    dsr_dPrad = -0.5 / Prad * float(np.real(np.einsum("nkl,nkl->", coeff, np.conj(HW))))
    # G_P = H_fd^H @ G_Heff + 2 * dsr_dPrad * P @ (W @ W^H)
    C_W = np.einsum("nrk,nsk->nrs", W, np.conj(W))  # (N, N_RF, N_RF)
    G_P = np.einsum("nkm,nkr->nmr", np.conj(H_fd), G_Heff) + (2.0 * dsr_dPrad) * np.einsum("nmr,nrs->nms", P, C_W)

    G_X = np.zeros((N, N_tot, N_RF), dtype=np.complex128)
    G_X[:, N_RF:, :] = G_P
    # Y = M_n^{-H} G_X = (M_n^*)^{-1} G_X
    Y = np.linalg.solve(np.conj(Mn), G_X)  # (N, N_tot, N_RF)
    # d(sr) = Re Tr( sum_n (-j Z0 F1[n]) X_n Y_n^H dB_c )
    wX = (-1j * Z0 * F1)[:, None, None] * X
    S_mat = np.real(np.einsum("nir,njr->ij", wX, np.conj(Y)))
    GB = 0.5 * (S_mat + S_mat.T)
    g_bc = adjoint_B_to_bc(GB, triu_i, triu_j, off_mask)
    return sr, g_bc

# ------------------------------------------------------------------
# Method B: Steelman-3 (Naive EVD + SM, explicitly forming P_n)
# ------------------------------------------------------------------
def obj_grad_naive_evd_sm(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask):
    N, K, _ = H_fd.shape
    N_tot = N_T + N_RF
    Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
    lam, U = eigh(Bc)
    E1_hat = U[:N_RF, :].T  # (N_tot, N_RF)
    one_hat = np.sum(U, axis=0)  # (N_tot,)
    U2 = U[N_RF:, :]  # (N_T, N_tot)

    c_n = 1.0 + 1j * Z0 * (N_tot + 1.0) * F2
    a_n = 1j * Z0 * F1
    d_n = 1j * Z0 * F2
    inv_D = 1.0 / (c_n[:, None] + a_n[:, None] * lam[None, :])  # (N, N_tot)
    v = inv_D * one_hat[None, :]                                # (N, N_tot)
    denom = 1.0 - d_n * np.sum(v * one_hat[None, :], axis=1)    # (N,)
    alpha = d_n / denom                                         # (N,)
    vE1 = v @ E1_hat                                            # (N, N_RF)
    X_hat = inv_D[:, :, None] * E1_hat[None, :, :] + (alpha[:, None, None] * v[:, :, None]) * vE1[:, None, :]

    # Explicitly form P_n = U2 @ X_hat_n  (O(N N_T N_tot N_RF))
    P = np.einsum("mi,nir->nmr", U2, X_hat)
    Heff = np.einsum("nkm,nmr->nkr", H_fd, P)
    R_gram = np.einsum("nmr,nms->nrs", np.conj(P), P)
    sr, Prad, scale, HW, sig, tot, interf = sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2)

    c_kl = np.broadcast_to((1.0 / tot[:, :, None]) - (1.0 / interf[:, :, None]), (N, K, K)).copy()
    idx_k = np.arange(K)
    c_kl[:, idx_k, idx_k] = 1.0 / tot
    coeff = (2.0 / (N * np.log(2.0))) * c_kl * HW
    G_Heff = scale * np.einsum("nkl,nrl->nkr", coeff, np.conj(W))
    dsr_dPrad = -0.5 / Prad * float(np.real(np.einsum("nkl,nkl->", coeff, np.conj(HW))))
    C_W = np.einsum("nrk,nsk->nrs", W, np.conj(W))
    G_P = np.einsum("nkm,nkr->nmr", np.conj(H_fd), G_Heff) + (2.0 * dsr_dPrad) * np.einsum("nmr,nrs->nms", P, C_W)

    G_hat = np.einsum("mi,nmr->nir", U2, G_P)
    inv_Dc = np.conj(inv_D)
    vc = np.conj(v)
    ac = np.conj(alpha)
    vG = np.einsum("ni,nir->nr", vc, G_hat)
    Y_hat = inv_Dc[:, :, None] * G_hat + (ac[:, None, None] * vc[:, :, None]) * vG[:, None, :]

    wX = (-1j * Z0 * F1)[:, None, None] * X_hat
    # Reshape to BLAS-3 GEMM
    wX_2d = np.transpose(wX, (1, 0, 2)).reshape(N_tot, N * N_RF)
    Yc_2d = np.transpose(np.conj(Y_hat), (1, 0, 2)).reshape(N_tot, N * N_RF)
    S_hat = np.real(wX_2d @ Yc_2d.T)
    S_hat = 0.5 * (S_hat + S_hat.T)
    GB = U @ S_hat @ U.T
    g_bc = adjoint_B_to_bc(GB, triu_i, triu_j, off_mask)
    return sr, g_bc

# ------------------------------------------------------------------
# Method C: OURS (P_n-Free Tap-Domain Eigenbasis-Collapsed Solver)
# ------------------------------------------------------------------
def obj_grad_ours(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask):
    D, K, _ = H_td.shape
    N_tot = N_T + N_RF
    Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
    lam, U = eigh(Bc)
    E1_hat = U[:N_RF, :].T       # (N_tot, N_RF) real
    one_hat = np.sum(U, axis=0)  # (N_tot,) real
    U2 = U[N_RF:, :]             # (N_T, N_tot) real

    c_n = 1.0 + 1j * Z0 * (N_tot + 1.0) * F2
    a_n = 1j * Z0 * F1
    d_n = 1j * Z0 * F2
    inv_D = 1.0 / (c_n[:, None] + a_n[:, None] * lam[None, :])
    v = inv_D * one_hat[None, :]
    denom = 1.0 - d_n * np.sum(v * one_hat[None, :], axis=1)
    alpha = d_n / denom
    vE1 = v @ E1_hat
    X_hat = inv_D[:, :, None] * E1_hat[None, :, :] + (alpha[:, None, None] * v[:, :, None]) * vE1[:, None, :]

    # Tap-domain projection: ONLY D taps multiplied by U2 (real), then 1D FFT!
    H_td_2d = H_td.reshape(D * K, N_T)
    H_hat_td = (H_td_2d @ U2).reshape(D, K, N_tot)
    H_hat = np.fft.fft(H_hat_td, n=N, axis=0)  # (N, K, N_tot)

    # P_n-FREE Heff and R_gram via U2^T U2 = I - E1_hat E1_hat^T!
    Heff = np.einsum("nki,nir->nkr", H_hat, X_hat)
    EX = np.einsum("ir,nis->nrs", E1_hat, X_hat)  # (N, N_RF, N_RF)
    R_gram = np.einsum("nir,nis->nrs", np.conj(X_hat), X_hat) - np.einsum("nqr,nqs->nrs", np.conj(EX), EX)

    sr, Prad, scale, HW, sig, tot, interf = sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2)

    c_kl = np.broadcast_to((1.0 / tot[:, :, None]) - (1.0 / interf[:, :, None]), (N, K, K)).copy()
    idx_k = np.arange(K)
    c_kl[:, idx_k, idx_k] = 1.0 / tot
    coeff = (2.0 / (N * np.log(2.0))) * c_kl * HW
    G_Heff = scale * np.einsum("nkl,nrl->nkr", coeff, np.conj(W))
    dsr_dPrad = -0.5 / Prad * float(np.real(np.einsum("nkl,nkl->", coeff, np.conj(HW))))
    C_W = np.einsum("nrk,nsk->nrs", W, np.conj(W))

    # P_n-FREE eigenbasis adjoint G_hat = H_hat^H G_Heff + 2 dsr_dPrad (I - E1_hat E1_hat^T) X_hat C_W
    XC = np.einsum("nir,nrs->nis", X_hat, C_W)
    EXC = np.einsum("ir,nis->nrs", E1_hat, XC)
    G_hat = np.einsum("nki,nkr->nir", np.conj(H_hat), G_Heff) + (2.0 * dsr_dPrad) * (XC - np.einsum("ir,nrs->nis", E1_hat, EXC))

    inv_Dc = np.conj(inv_D)
    vc = np.conj(v)
    ac = np.conj(alpha)
    vG = np.einsum("ni,nir->nr", vc, G_hat)
    Y_hat = inv_Dc[:, :, None] * G_hat + (ac[:, None, None] * vc[:, :, None]) * vG[:, None, :]

    wX = (-1j * Z0 * F1)[:, None, None] * X_hat
    wX_2d = np.transpose(wX, (1, 0, 2)).reshape(N_tot, N * N_RF)
    Yc_2d = np.transpose(np.conj(Y_hat), (1, 0, 2)).reshape(N_tot, N * N_RF)
    S_hat = np.real(wX_2d @ Yc_2d.T)
    S_hat = 0.5 * (S_hat + S_hat.T)
    GB = U @ S_hat @ U.T
    g_bc = adjoint_B_to_bc(GB, triu_i, triu_j, off_mask)
    return sr, g_bc

# ------------------------------------------------------------------
# WMMSE update for W given Heff, R_gram (exact Peng26 Eqs. 19-27)
# ------------------------------------------------------------------
def wmmse_update_W(Heff, R_gram, W, PT, sigma2=1.0, n_inner=5):
    N, K, N_RF = Heff.shape
    W = W.copy()
    for _ in range(n_inner):
        HW = np.einsum("nkj,njl->nkl", Heff, W)
        abs2 = np.abs(HW)**2
        sig_c = np.diagonal(HW, axis1=1, axis2=2)
        tot = np.sum(abs2, axis=2) + sigma2
        u = sig_c / tot                           # (N, K)
        nu = 1.0 / np.maximum(1.0 - np.real(np.conj(u) * sig_c), 1e-12)
        # Q_n = sum_k nu_k |u_k|^2 h_k h_k^H, A_n[:, k] = nu_k u_k h_k
        wt = nu * (np.abs(u)**2)                  # (N, K)
        # h_k is conj(Heff[n, k, :]) because y_k = h_k^H P w = Heff[n,k,:] w
        H_col = np.conj(Heff)                     # (N, K, N_RF)
        Q = np.einsum("nk,nkr,nks->nrs", wt, H_col, np.conj(H_col))
        A = np.einsum("nk,nkr->nrk", nu * u, H_col)  # (N, N_RF, K)
        # Solve (Q_n + mu R_n) W_n = A_n via generalized EVD per n (small N_RF x N_RF!)
        V_all = np.zeros((N, N_RF, N_RF), dtype=np.complex128)
        lam_all = np.zeros((N, N_RF), dtype=np.float64)
        psi_all = np.zeros((N, N_RF), dtype=np.float64)
        VtA_all = np.zeros((N, N_RF, K), dtype=np.complex128)
        for n in range(N):
            Rn = 0.5 * (R_gram[n] + R_gram[n].conj().T) + 1e-14 * np.eye(N_RF)
            Qn = 0.5 * (Q[n] + Q[n].conj().T)
            evals, evecs = eigh(Qn, Rn)
            evals = np.maximum(evals, 0.0)
            VtA = evecs.conj().T @ A[n]
            V_all[n] = evecs
            lam_all[n] = evals
            VtA_all[n] = VtA
            psi_all[n] = np.sum(np.abs(VtA)**2, axis=1)
        def p_of_mu(mu):
            mask = (lam_all + mu) > 1e-15
            return float(np.sum(psi_all[mask] / ((lam_all[mask] + mu)**2)))
        if p_of_mu(0.0) <= PT:
            mu = 0.0
        else:
            lo, hi = 0.0, 1.0
            while p_of_mu(hi) > PT:
                hi *= 2.0
            for _ in range(60):
                mid = 0.5 * (lo + hi)
                if p_of_mu(mid) > PT:
                    lo = mid
                else:
                    hi = mid
            mu = 0.5 * (lo + hi)
        for n in range(N):
            denom = lam_all[n] + mu
            W_hat = np.zeros((N_RF, K), dtype=np.complex128)
            m = denom > 1e-15
            W_hat[m] = VtA_all[n, m] / denom[m, None]
            W[n] = V_all[n] @ W_hat
    return W

def main():
    print(f"B_MIN={B_MIN:.6f}, B_MAX={B_MAX:.6f}")
    # 1. Exactness & gradient FD check on small instance
    N_T, N_RF, K, N, D = 12, 4, 4, 16, 8
    N_tot = N_T + N_RF
    triu_i, triu_j = np.triu_indices(N_tot)
    off_mask = (triu_i != triu_j)
    omegas, F1, F2 = make_subcarrier_coeffs(N, BW=100e6)
    H_td, H_fd = make_channel(42, N_T, K, N, D)
    rng = np.random.default_rng(123)
    bc = rng.uniform(B_MIN, B_MAX, size=len(triu_i))
    W = (rng.standard_normal((N, N_RF, K)) + 1j * rng.standard_normal((N, N_RF, K))) * 0.1
    PT = N * 10**(5.0 / 10.0)  # SNR = PT / (N sigma^2) = 5 dB
    sigma2 = 1.0

    sr_lu, g_lu = obj_grad_batched_lu(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
    sr_sm, g_sm = obj_grad_naive_evd_sm(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
    sr_ou, g_ou = obj_grad_ours(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
    print(f"[Exactness] |sr_lu - sr_sm| = {abs(sr_lu - sr_sm):.3e}, |sr_lu - sr_ours| = {abs(sr_lu - sr_ou):.3e}")
    print(f"[Exactness] rel ||g_lu - g_sm|| = {np.linalg.norm(g_lu - g_sm)/np.linalg.norm(g_lu):.3e}")
    print(f"[Exactness] rel ||g_lu - g_ours|| = {np.linalg.norm(g_lu - g_ou)/np.linalg.norm(g_lu):.3e}")

    # Central FD check on 10 random coordinates
    eps = 1e-7
    max_fd_err = 0.0
    for idx in rng.choice(len(bc), size=10, replace=False):
        b_p = bc.copy(); b_p[idx] += eps
        b_m = bc.copy(); b_m[idx] -= eps
        fp, _ = obj_grad_ours(b_p, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        fm, _ = obj_grad_ours(b_m, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        fd = (fp - fm) / (2 * eps)
        err = abs(fd - g_ou[idx]) / max(abs(fd), 1e-12)
        max_fd_err = max(max_fd_err, err)
    print(f"[FD Check] max rel grad error over 10 coords = {max_fd_err:.3e}")

    # 2. Single-thread per-evaluation timing sweep
    print("\n=== Per-Evaluation Timing (1-thread Mac) ===")
    configs = [
        (64, 4, 4, 64, 16),
        (64, 8, 4, 64, 16),
        (64, 4, 4, 128, 16),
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
        reps = 5
        # warmup
        obj_grad_batched_lu(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        obj_grad_naive_evd_sm(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        obj_grad_ours(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)

        t0 = time.perf_counter()
        for _ in range(reps):
            obj_grad_batched_lu(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        t_lu = (time.perf_counter() - t0) / reps * 1000

        t0 = time.perf_counter()
        for _ in range(reps):
            obj_grad_naive_evd_sm(bc, W, H_fd, F1, F2, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        t_sm = (time.perf_counter() - t0) / reps * 1000

        t0 = time.perf_counter()
        for _ in range(reps):
            obj_grad_ours(bc, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
        t_ou = (time.perf_counter() - t0) / reps * 1000

        print(f"NT={N_T:3d} NRF={N_RF} N={N:3d} D={D:2d} | LU={t_lu:7.2f}ms | EVD+SM={t_sm:6.2f}ms | Ours={t_ou:5.2f}ms | vsLU={t_lu/t_ou:5.2f}x | vsEVD+SM={t_sm/t_ou:4.2f}x")

    # 3. Quick end-to-end sum-rate check on Peng26 standard setting (NT=64, NRF=4, K=4, N=64, SNR=5 dB)
    print("\n=== Quick End-to-End Check (NT=64, NRF=4, K=4, N=64, SNR=5 dB) ===")
    N_T, N_RF, K, N, D = 64, 4, 4, 64, 16
    N_tot = N_T + N_RF
    triu_i, triu_j = np.triu_indices(N_tot)
    off_mask = (triu_i != triu_j)
    omegas, F1, F2 = make_subcarrier_coeffs(N, BW=100e6)
    H_td, H_fd = make_channel(7, N_T, K, N, D, eps_pdp=3.0)
    PT = N * 10**(5.0 / 10.0)
    bc0 = np.full(len(triu_i), 0.5 * (B_MIN + B_MAX)) + rng.uniform(-0.005, 0.005, size=len(triu_i))
    bc0 = np.clip(bc0, B_MIN, B_MAX)
    W0 = (rng.standard_normal((N, N_RF, K)) + 1j * rng.standard_normal((N, N_RF, K))) * 0.1

    # Helper to compute Heff, R_gram via Ours
    def get_Heff_R(bc):
        Bc = unpack_bc_to_B(bc, N_tot, triu_i, triu_j, off_mask)
        lam, U = eigh(Bc)
        E1_hat = U[:N_RF, :].T
        one_hat = np.sum(U, axis=0)
        U2 = U[N_RF:, :]
        c_n = 1.0 + 1j * Z0 * (N_tot + 1.0) * F2
        a_n = 1j * Z0 * F1
        d_n = 1j * Z0 * F2
        inv_D = 1.0 / (c_n[:, None] + a_n[:, None] * lam[None, :])
        v = inv_D * one_hat[None, :]
        alpha = d_n / (1.0 - d_n * np.sum(v * one_hat[None, :], axis=1))
        X_hat = inv_D[:, :, None] * E1_hat[None, :, :] + (alpha[:, None, None] * v[:, :, None]) * (v @ E1_hat)[:, None, :]
        H_hat = np.fft.fft((H_td.reshape(D * K, N_T) @ U2).reshape(D, K, N_tot), n=N, axis=0)
        Heff = np.einsum("nki,nir->nkr", H_hat, X_hat)
        EX = np.einsum("ir,nis->nrs", E1_hat, X_hat)
        R_gram = np.einsum("nir,nis->nrs", np.conj(X_hat), X_hat) - np.einsum("nqr,nqs->nrs", np.conj(EX), EX)
        return Heff, R_gram

    # Fully digital WMMSE upper bound (with 1/2 factor as in Peng26 Eq. 53? Check both!)
    W_dig = np.zeros((N, N_T, K), dtype=np.complex128)
    for n in range(N):
        W_dig[n] = np.conj(H_fd[n].T)
    R_id = np.broadcast_to(np.eye(N_T, dtype=np.complex128), (N, N_T, N_T)).copy()
    W_dig = wmmse_update_W(H_fd, R_id, W_dig, PT, sigma2, n_inner=15)
    sr_dig, *_ = sum_rate_from_Heff_R(H_fd, R_id, W_dig, PT, sigma2)
    print(f"Fully-digital WMMSE sum-rate (full PT): {sr_dig:.4f} bps/Hz")

    # Alternating W + L-BFGS-B on bc (Ours)
    t0 = time.perf_counter()
    bc = bc0.copy()
    Heff, R_gram = get_Heff_R(bc)
    W = wmmse_update_W(Heff, R_gram, W0, PT, sigma2, n_inner=5)
    sr_init, *_ = sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2)
    bounds = [(B_MIN, B_MAX)] * len(bc)
    for outer in range(6):
        res = minimize(
            lambda x: tuple(v * (-1.0) for v in obj_grad_ours(x, W, H_td, F1, F2, N, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)),
            bc, method="L-BFGS-B", jac=True, bounds=bounds, options={"maxiter": 25, "ftol": 1e-8}
        )
        bc = res.x
        Heff, R_gram = get_Heff_R(bc)
        W = wmmse_update_W(Heff, R_gram, W, PT, sigma2, n_inner=5)
        sr_cur, *_ = sum_rate_from_Heff_R(Heff, R_gram, W, PT, sigma2)
        print(f"  outer {outer+1}: sr_affine={sr_cur:.4f} (nit={res.nit}, nfev={res.nfev})")
    t_total = time.perf_counter() - t0
    sr_nl = eval_exact_nonlinear_circuit_rate(bc, W, H_fd, omegas, N_T, N_RF, PT, sigma2, triu_i, triu_j, off_mask)
    print(f"Ours total time = {t_total:.3f}s | init={sr_init:.4f} -> affine={sr_cur:.4f} | true nonlinear LC Eq.(8)={sr_nl:.4f} ({100*sr_cur/sr_dig:.1f}% of digital)")

if __name__ == "__main__":
    main()
