#!/opt/anaconda3/bin/python3
"""
Self-Contained L2 Benchmark & Verification Suite for Card I-20261205-g09
("抗漂移MiLAC紧化核范数消元加速", anchored on Zhang, Clerckx & Al-Naffouri, arXiv:2612.03929v1).

Incorporates ALL Step 6 (1b) conditions (review_step6_g09.md) AND ALL 8 Pre-L2 audit fixes
(review_prel2_g09.md):
  1. Single-thread BLAS pinning (OMP/OPENBLAS/MKL/NUMEXPR=1) + serial single-core execution.
  2. Strict real-symmetric independent verifier (actual Cayley + Zhang'26 Eq. 14 per-component sum),
     called strictly OUTSIDE every solver's timer; Armijo backtracking evaluates scalar S only.
  3. Faithful Zhang'26 Alg. 1 (max_iter=1500, solve_triangular + rank-deficient lstsq fallback)
     at BOTH tol_r=1e-11 (original) and tol_r=1e-12 (common tolerance), counting retraction time.
  4. Four dev-tuned independent steelmen with exact transport/curvature updates & no artificial caps:
       - Steel_VecChol             (O(P^3) GL grad + vectorized C + CC^T Cholesky, mu0=1e3, tol=1e-12)
       - Steel_RiemLBFGS_j_eye     (Unbounded early-stop Riem-LBFGS on T^K x USym, mem=5, X0=jI)
       - Steel_RiemLBFGS_neg_rot   (Unbounded early-stop Riem-LBFGS on T^K x USym, mem=5, X0=-e^{j0.1}I)
       - Steel_MFALM               (Matrix-free b-space ALM-LBFGS, rho0=1e2, rho_mult=5.0)
  5. Strict deadline enforcement: hit=True ONLY if delivered BEFORE T_max=1.5s and verified;
     explicit raw_elapsed_s, status, and censored min(T_hit, T_max)/T_ours with simultaneous
     Bonferroni M=6 95% CIs (99.17% per arm), Rule 2 taking min CI lower bound over ALL 4 steelmen.
  6. Adaptive pole search (never returns over-budget point or None unpack), final Takagi sync,
     10/10 unit tests (including F*=0 exact pole, exact repeated singular values, rank-deficient),
     anchor normal-point sanity check (Zhang'26 Fig. 6), 4-arm feasible sum-rate cache with
     simultaneous Bonferroni M=4 non-inferiority, and verdicts.PASS_PRIMARY written BEFORE
     secondary diagnostics (aborting secondary diagnostics if PASS_PRIMARY is False).
"""
import os
for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_k] = "1"

import argparse
import hashlib
import json
import math
import platform
import sys
import time
import numpy as np
from scipy.linalg import svd, eigh, qr, cho_factor, cho_solve, solve_triangular
from scipy.optimize import minimize


# Frozen holdout hyperparameters (calibrated ONLY on dev seeds 1000..1009)
FROZEN_HOLDOUT_CFG = dict(
    T_max=1.5,
    riem_mem=5,
    vc_mu0=1e3,
    alm_rho0=1e2,
    alm_rhomult=5.0,
    n_seeds=50,
    n_mc_drift=100,
)


class _SolverTimeout(Exception):
    pass


def _json_num(val):
    """Return finite Python float or None (for strict allow_nan=False JSON)."""
    if val is None:
        return None
    fv = float(val)
    return fv if math.isfinite(fv) else None


# =====================================================================
# 1. Channel / Target Generation & Basic MiLAC Parameter Mappings
# =====================================================================
def make_zhang26_channel_and_target(N=64, K=4, seed=42, rho_rzf=10.0):
    """Exact Zhang'26 Sec. V-A Rician ULA channel & normalized RZF target ||F*||_F = 1."""
    rng = np.random.default_rng(seed)
    angles_deg = np.array([-41.0, -9.0, 20.1, 48.6]) if K == 4 else np.linspace(-55.0, 55.0, K)
    n_idx = np.arange(N)
    K_ric = 10.0
    H = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        a = np.exp(1j * np.pi * n_idx * np.sin(np.deg2rad(angles_deg[k]))) / np.sqrt(N)
        nlos = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / np.sqrt(2.0 * N)
        H[k] = np.sqrt(K_ric / (K_ric + 1.0)) * a + np.sqrt(1.0 / (K_ric + 1.0)) * nlos
    F = H.conj().T @ np.linalg.inv(H @ H.conj().T + (K / rho_rzf) * np.eye(K))
    F = F / np.linalg.norm(F, 'fro')
    return H, F


def B_to_b_vec(B):
    P = B.shape[0]
    iu, ju = np.triu_indices(P, k=1)
    return np.concatenate([np.sum(B, axis=0), -B[iu, ju]])


def b_vec_to_B(b, P):
    iu, ju = np.triu_indices(P, k=1)
    W = np.zeros((P, P), dtype=np.float64)
    W[iu, ju] = b[P:]
    W[ju, iu] = b[P:]
    return np.diag(b[:P] + np.sum(W, axis=1)) - W


def grad_B_to_grad_b(gB):
    P = gB.shape[0]
    iu, ju = np.triu_indices(P, k=1)
    d = np.diag(gB)
    return np.concatenate([d, d[iu] + d[ju] - 2.0 * gB[iu, ju]])


def Theta_to_B(Theta, Y0=1.0):
    """Inverse Cayley transform: B = -j Y0 (I - Theta)(I + Theta)^{-1}."""
    P = Theta.shape[0]
    IpT = np.eye(P, dtype=np.complex128) + Theta
    B_c = -1j * Y0 * np.linalg.solve(IpT.T, (np.eye(P) - Theta).T).T
    B = 0.5 * (B_c.real + B_c.real.T)
    return B, float(np.max(np.abs(B_c.imag)))


def R_and_A_from_B(B, K, Y0=1.0):
    """Forward Cayley transform: A = (Y0 I + jB)^{-1}, R(B) = [2 Y0 A - I]_{O,I}."""
    P = B.shape[0]
    A = np.linalg.inv(Y0 * np.eye(P) + 1j * B)
    Theta = 2.0 * Y0 * A - np.eye(P)
    return Theta[K:, :K], A


def build_nominal_B_and_b(F_star, Y0=1.0):
    """Zhang'26 Remark 2 nominal realization: X11 = +sqrt(I - Sig^2), X33 = +I."""
    N, K = F_star.shape
    U, sig, Vh = svd(F_star, full_matrices=True)
    U1, U2 = U[:, :K], U[:, K:]
    V = Vh.conj().T
    d = np.sqrt(np.maximum(1.0 - sig**2, 0.0))
    Th_II = V.conj() @ (d[:, None] * V.conj().T)
    Th_II = 0.5 * (Th_II + Th_II.T)
    Th_OO = -U1 @ (d[:, None] * U1.T) + (U2 @ U2.T if N > K else 0.0)
    Th_OO = 0.5 * (Th_OO + Th_OO.T)
    Th = np.block([[Th_II, F_star.T], [F_star, Th_OO]])
    B, _ = Theta_to_B(Th, Y0=Y0)
    return B, B_to_b_vec(B)


# =====================================================================
# 2. STRICT INDEPENDENT VERIFIER: Real-Symmetric Check + Cayley + Eq. (14)
# =====================================================================
def verify_delivery_eq14(B, F_star, Y0=1.0):
    """
    Strict independent verifier (called strictly OUTSIDE every solver's timer):
      1. Rejects None, wrong shape, complex dtype, non-finite entries, or asymmetry > 1e-10*max(||B||_2, 1).
      2. Performs actual Cayley back-substitution A = (Y0 I + j B)^{-1}, R = [2 Y0 A - I]_{O,I}.
      3. Evaluates S_eq14 strictly via Zhang'26 Eq. (14) per-component sum.
    """
    N, K = F_star.shape
    P = N + K
    fail = dict(valid=False, finite=False, S_eq14=None, abs_err=None,
                rel_err=None, norm_B=None, max_b=None, sym_err=None)
    if B is None or not isinstance(B, np.ndarray) or B.shape != (P, P):
        return fail
    if np.iscomplexobj(B):
        return fail
    B = np.asarray(B, dtype=np.float64)
    if not np.all(np.isfinite(B)):
        return fail
    norm_B = float(np.linalg.norm(B, 2))
    sym_err = float(np.max(np.abs(B - B.T)))
    if not math.isfinite(norm_B) or sym_err > 1e-10 * max(norm_B, 1.0):
        return dict(fail, sym_err=_json_num(sym_err), norm_B=_json_num(norm_B))
    try:
        A = np.linalg.inv(Y0 * np.eye(P) + 1j * B)
    except np.linalg.LinAlgError:
        return dict(fail, sym_err=sym_err, norm_B=norm_B)
    if not np.all(np.isfinite(A)):
        return dict(fail, sym_err=sym_err, norm_B=norm_B)
    Theta_chk = 2.0 * Y0 * A - np.eye(P)
    R_chk = Theta_chk[K:, :K]
    abs_err = float(np.linalg.norm(R_chk - F_star, 'fro'))
    norm_F = float(np.linalg.norm(F_star, 'fro'))
    rel_err = abs_err / norm_F if norm_F > 0.0 else abs_err

    A_I = A[:K, :]
    A_O = A[K:, :]
    iu, ju = np.triu_indices(P, k=1)
    nI_gnd = np.sum(np.abs(A_I)**2, axis=0)
    nO_gnd = np.sum(np.abs(A_O)**2, axis=0)
    W_I = A_I[:, iu] - A_I[:, ju]
    W_O = A_O[:, iu] - A_O[:, ju]
    S_eq14 = float(4.0 * (Y0**2) * (np.dot(nI_gnd, nO_gnd) + np.dot(np.sum(np.abs(W_I)**2, axis=0),
                                                                    np.sum(np.abs(W_O)**2, axis=0))))
    max_b = float(np.max(np.abs(B_to_b_vec(B))))
    if not (math.isfinite(S_eq14) and math.isfinite(abs_err) and math.isfinite(rel_err) and math.isfinite(max_b)):
        return fail
    return dict(valid=True, finite=True, S_eq14=S_eq14, abs_err=abs_err, rel_err=rel_err,
                norm_B=norm_B, max_b=max_b, sym_err=sym_err)


def verify_eq14_explicit_loop_crosscheck(B, K, Y0=1.0):
    P = B.shape[0]
    A = np.linalg.inv(Y0 * np.eye(P) + 1j * B)
    S_loop = 0.0
    for p in range(P):
        w = A[:, p]
        S_loop += float(np.vdot(w[K:], w[K:]).real * np.vdot(w[:K], w[:K]).real)
    for p in range(P):
        for q in range(p + 1, P):
            w = A[:, p] - A[:, q]
            S_loop += float(np.vdot(w[K:], w[K:]).real * np.vdot(w[:K], w[:K]).real)
    return float(4.0 * (Y0**2) * S_loop)


# =====================================================================
# 3. Graph-Laplacian O(P^3) Adjoint & Zhang'26 Eq. (14)/(26) Evaluators
# =====================================================================
def graph_laplacian_S_only(A, K, Y0=1.0):
    """Fast scalar S(b) evaluation only (used during Armijo backtracking)."""
    A_I = A[:K, :]
    A_O = A[K:, :]
    R_I = A_I.conj().T @ A_I
    R_O = A_O.conj().T @ A_O
    dI = R_I.diagonal().real
    dO = R_O.diagonal().real
    D_I = dI[:, None] + dI[None, :] - 2.0 * R_I.real
    D_O = dO[:, None] + dO[None, :] - 2.0 * R_O.real
    np.fill_diagonal(D_I, 0.0)
    np.fill_diagonal(D_O, 0.0)
    return float(4.0 * (Y0**2) * (np.dot(dI, dO) + 0.5 * np.sum(D_I * D_O)))


def graph_laplacian_S_and_grad_B(A, K, Y0=1.0, mask_off=None, mask_diag=None):
    """Exact O(P^3) S and grad_B S for fully-connected or arbitrary sparse topology."""
    A_I = A[:K, :]
    A_O = A[K:, :]
    R_I = A_I.conj().T @ A_I
    R_O = A_O.conj().T @ A_O
    dI = R_I.diagonal().real
    dO = R_O.diagonal().real
    D_I = dI[:, None] + dI[None, :] - 2.0 * R_I.real
    D_O = dO[:, None] + dO[None, :] - 2.0 * R_O.real
    np.fill_diagonal(D_I, 0.0)
    np.fill_diagonal(D_O, 0.0)
    if mask_off is not None:
        W_I = mask_off * D_I
        W_O = mask_off * D_O
        md = mask_diag
        S = 4.0 * (Y0**2) * (np.dot(md * dI, dO) + 0.5 * np.sum(W_I * D_O))
        L_I = np.diag(md * dI + np.sum(W_I, axis=1)) - W_I
        L_O = np.diag(md * dO + np.sum(W_O, axis=1)) - W_O
    else:
        S = 4.0 * (Y0**2) * (np.dot(dI, dO) + 0.5 * np.sum(D_I * D_O))
        L_I = np.diag(dI + np.sum(D_I, axis=1)) - D_I
        L_O = np.diag(dO + np.sum(D_O, axis=1)) - D_O
    M_O = A[:, K:] @ A_O.conj()
    M_I = A[:, :K] @ A_I.conj()
    Psi = (A @ L_I) @ M_O.T + M_I @ (L_O @ A.T)
    gB = 8.0 * (Y0**2) * Psi.imag
    gB = 0.5 * (gB + gB.T)
    return float(S), gB


def zhang26_S_only_eq14(A, comps, K, Y0=1.0, deadline=None):
    """Scalar Zhang'26 Eq. (14) objective only (used inside backtracking without gradient cost)."""
    S = 0.0
    for idx, (m, n) in enumerate(comps):
        if deadline is not None and (idx & 255) == 0 and time.perf_counter() >= deadline:
            raise _SolverTimeout()
        wc = A[:, m] if m == n else (A[:, m] - A[:, n])
        wc_I = wc[:K]
        wc_O = wc[K:]
        S += float(np.vdot(wc_O, wc_O).real) * float(np.vdot(wc_I, wc_I).real)
    return float(4.0 * (Y0**2) * S)


def zhang26_S_and_grad_eq26(A, comps, K, Y0=1.0, deadline=None):
    """Faithful Zhang'26 Eq. (14), (25), (26), (28) outer-product sum in O(NC P^2)."""
    P = A.shape[0]
    A_I_cols = A[:, :K]
    A_O_cols = A[:, K:]
    S = 0.0
    Psi_sum = np.zeros((P, P), dtype=np.complex128)
    for idx, (m, n) in enumerate(comps):
        if deadline is not None and (idx & 127) == 0 and time.perf_counter() >= deadline:
            raise _SolverTimeout()
        wc = A[:, m] if m == n else (A[:, m] - A[:, n])
        wc_I = wc[:K]
        wc_O = wc[K:]
        nI2 = float(np.vdot(wc_I, wc_I).real)
        nO2 = float(np.vdot(wc_O, wc_O).real)
        S += nO2 * nI2
        vO = A_O_cols @ wc_O.conj()
        vI = A_I_cols @ wc_I.conj()
        Psi_sum += nI2 * np.outer(wc, vO) + nO2 * np.outer(vI, wc)
    S *= 4.0 * (Y0**2)
    grad_B = 8.0 * (Y0**2) * Psi_sum.imag
    grad_B = 0.5 * (grad_B + grad_B.T)
    grad_b = np.empty(len(comps), dtype=np.float64)
    for idx, (m, n) in enumerate(comps):
        grad_b[idx] = grad_B[m, m] if m == n else (grad_B[m, m] + grad_B[n, n] - 2.0 * grad_B[m, n])
    return float(S), grad_B, grad_b


def assemble_C_fast(A, K, Y0=1.0):
    P = A.shape[0]
    N = P - K
    iu, ju = np.triu_indices(P, k=1)
    AO = A[K:, :]
    AI = A[:K, :]
    WO = np.hstack([AO, AO[:, iu] - AO[:, ju]])
    WI = np.hstack([AI, AI[:, iu] - AI[:, ju]])
    J_all = (-2j * Y0) * (WI[:, None, :] * WO[None, :, :])
    J_flat = J_all.reshape(N * K, -1)
    return np.vstack([J_flat.real, J_flat.imag])


# =====================================================================
# 4. OUR METHOD: Compactified Autonne-Takagi + Adaptive Laurent Avoidance
# =====================================================================
def build_canonical_U2(U1):
    N, K = U1.shape
    if N == K:
        return np.zeros((N, 0), dtype=np.complex128), 0
    M_real = np.hstack([U1.real, U1.imag])
    Q_full, s_r, _ = svd(M_real, full_matrices=True)
    r_span = int(np.sum(s_r > 1e-12 * max(float(s_r[0]), 1.0)))
    U2_real = Q_full[:, r_span:].astype(np.complex128)
    r_real = U2_real.shape[1]
    Q_sub = Q_full[:, :r_span].astype(np.complex128)
    C_1 = Q_sub.conj().T @ U1
    U_c, _, _ = svd(C_1, full_matrices=True)
    U2_rem = Q_sub @ U_c[:, K:]
    return np.hstack([U2_real, U2_rem]), r_real


def rank_safe_takagi_polar(G, eps_smooth=0.0, null_sign=+1.0, tol_scale=1e-14):
    """Rank-safe complex-symmetric Autonne-Takagi polar factor; returns truncated singular count."""
    m = G.shape[0]
    if m == 0:
        empty = np.zeros((0, 0), dtype=np.complex128)
        return empty, np.zeros(0), 0.0, empty, 0
    G = 0.5 * (G + G.T)
    U, s, Vh = svd(G, full_matrices=True)
    tol = tol_scale * max(float(s[0]), 1.0)
    r = int(np.sum(s > tol))
    n_trunc = m - r
    if r == m:
        X33 = -(U @ Vh)
    else:
        X33 = np.zeros_like(G)
        if r > 0:
            X33 -= U[:, :r] @ Vh[:r, :]
        U0 = U[:, r:]
        X33 += null_sign * (U0 @ U0.T)
    X33 = 0.5 * (X33 + X33.T)
    if eps_smooth > 0.0:
        sq = np.sqrt(s**2 + eps_smooth**2)
        nuc_s = float(np.sum(sq))
        X_grad = -((U * (s / sq)[None, :]) @ Vh)
        X_grad = 0.5 * (X_grad + X_grad.T)
        return X33, s, nuc_s, X_grad, n_trunc
    return X33, s, float(np.sum(s)), X33, n_trunc


def sym_unitary_polar_retract(X):
    m = X.shape[0]
    if m == 0:
        return np.zeros((0, 0), dtype=np.complex128)
    X = 0.5 * (X + X.T)
    U, s, Vh = svd(X, full_matrices=True)
    tol = 1e-14 * max(float(s[0]), 1.0)
    r = int(np.sum(s > tol))
    if r == m:
        Y = U @ Vh
    else:
        Y = (U[:, :r] @ Vh[:r, :] if r > 0 else 0.0) + U[:, r:] @ U[:, r:].T
    return 0.5 * (Y + Y.T)


class ExactCompactifiedMiLACSolver:
    """
    Simplified Graph-Laplacian trace solver for generic full-column-rank / strict-contraction targets:
      4 Y0^2 S = Tr[(2 I_P + Theta + Theta^H) L_I] - sum_c d_{I,c}^2
    """
    def __init__(self, F_star, Y0=1.0):
        self.F = np.asarray(F_star, dtype=np.complex128)
        self.N, self.K = self.F.shape
        self.P = self.N + self.K
        self.Y0 = float(Y0)

        U, sig, Vh = svd(self.F, full_matrices=False)
        self.U1 = U
        self.U2, self.r_real = build_canonical_U2(self.U1)
        self.sig = sig
        self.V = Vh.conj().T
        self.d_sig = np.sqrt(np.maximum(1.0 - sig**2, 0.0))
        self.m = self.N - self.K
        self.U2H = np.ascontiguousarray(self.U2.conj().T)
        self.U2C = np.ascontiguousarray(self.U2.conj())
        self.U1_sq = self.U1 * self.U1
        self.VC = np.ascontiguousarray(self.V.conj())
        self.VH = np.ascontiguousarray(self.V.conj().T)
        self.eyeK = np.eye(self.K, dtype=np.float64)
        self.eyeKc = np.eye(self.K, dtype=np.complex128)

        R_I_OO = self.F.conj() @ self.F.T
        self.dI_O = R_I_OO.diagonal().real.copy()
        D_I_OO = self.dI_O[:, None] + self.dI_O[None, :] - 2.0 * R_I_OO.real
        np.fill_diagonal(D_I_OO, 0.0)
        self.sum_dI_OO_sq = float(np.sum(self.dI_O**2) + 0.5 * np.sum(D_I_OO**2))
        self.L_OO_const = np.diag(self.dI_O + np.sum(D_I_OO, axis=1)) - D_I_OO
        self.tr_L_OO_const = float(np.trace(self.L_OO_const))

        if self.m > 0:
            self.G0 = self.U2H @ (self.L_OO_const @ self.U2C)
            self.G0 = 0.5 * (self.G0 + self.G0.T)
        else:
            self.G0 = np.zeros((0, 0), dtype=np.complex128)

        L_U1 = self.L_OO_const @ self.U1
        self.U1T_L0_U1_diag = (self.U1.T @ L_U1).diagonal().copy()
        self.FT = np.ascontiguousarray(self.F.T)

    def _build_LI_blocks(self, phi):
        x11 = np.exp(1j * phi) * self.d_sig
        x22 = -np.conj(x11)
        Th_II = self.VC @ (x11[:, None] * self.VC.T)
        Th_II = 0.5 * (Th_II + Th_II.T)
        IpTh_II = self.eyeKc + Th_II

        R_I_II = IpTh_II.conj().T @ IpTh_II
        dI_I = R_I_II.diagonal().real
        D_I_II = dI_I[:, None] + dI_I[None, :] - 2.0 * R_I_II.real
        np.fill_diagonal(D_I_II, 0.0)

        R_I_IO = IpTh_II.conj().T @ self.FT
        D_I_IO = dI_I[:, None] + self.dI_O[None, :] - 2.0 * R_I_IO.real
        s_O = np.sum(D_I_IO, axis=0)
        L_II = np.diag(dI_I + np.sum(D_I_II, axis=1) + np.sum(D_I_IO, axis=1)) - D_I_II
        L_IO = -D_I_IO
        sum_dI_sq = self.sum_dI_OO_sq + float(np.sum(dI_I**2) + 0.5 * np.sum(D_I_II**2) + np.sum(D_I_IO**2))
        return x11, x22, Th_II, IpTh_II, dI_I, D_I_II, D_I_IO, s_O, L_II, L_IO, sum_dI_sq

    def _S_from_X33(self, phi, X33):
        x11, x22, Th_II, _, _, _, _, s_O, L_II, L_IO, sum_dI_sq = self._build_LI_blocks(phi)
        tr_L_II = float(np.trace(L_II))
        tr_L_OO = self.tr_L_OO_const + float(np.sum(s_O))
        term_II = 2.0 * float(np.sum(Th_II.real * L_II))
        term_IO = 4.0 * float(np.sum(self.FT.real * L_IO))
        u1T_L_u1_diag = self.U1T_L0_U1_diag + (s_O @ self.U1_sq)
        term_OO_1 = 2.0 * float(np.sum(x22 * u1T_L_u1_diag).real)
        if self.m > 0:
            G = self.G0 + (self.U2H * s_O[None, :]) @ self.U2C
            G = 0.5 * (G + G.T)
            term_OO_2 = 2.0 * float(np.sum(G * X33.conj()).real)
        else:
            G = self.G0
            term_OO_2 = 0.0
        val = (2.0 * (tr_L_II + tr_L_OO) + term_II + term_IO + term_OO_1 + term_OO_2 - sum_dI_sq) / (4.0 * self.Y0**2)
        return float(val), G

    def val_and_grad_phi(self, phi, eps_smooth=1e-9):
        x11, x22, Th_II, IpTh_II, dI_I, D_I_II, D_I_IO, s_O, L_II, L_IO, sum_dI_sq = self._build_LI_blocks(phi)
        if self.m > 0:
            G = self.G0 + (self.U2H * s_O[None, :]) @ self.U2C
            G = 0.5 * (G + G.T)
            X33, _, nuc_s, X_grad, n_trunc = rank_safe_takagi_polar(G, eps_smooth=eps_smooth)
            diag_ThOO_2 = np.sum((self.U2 @ X_grad) * self.U2, axis=1)
        else:
            G = self.G0
            X33 = self.G0
            nuc_s = 0.0
            n_trunc = 0
            diag_ThOO_2 = np.zeros(self.N, dtype=np.complex128)

        tr_L_II = float(np.trace(L_II))
        tr_L_OO = self.tr_L_OO_const + float(np.sum(s_O))
        term_II = 2.0 * float(np.sum(Th_II.real * L_II))
        term_IO = 4.0 * float(np.sum(self.FT.real * L_IO))
        u1T_L_u1_diag = self.U1T_L0_U1_diag + (s_O @ self.U1_sq)
        term_OO_1 = 2.0 * float(np.sum(x22 * u1T_L_u1_diag).real)
        S_val = (2.0 * (tr_L_II + tr_L_OO) + term_II + term_IO + term_OO_1 - 2.0 * nuc_s - sum_dI_sq) / (4.0 * self.Y0**2)

        W_II = 2.0 * (self.eyeK + Th_II.real)
        W_OO_diag = 2.0 + 2.0 * ((self.U1_sq @ x22) + diag_ThOO_2).real
        W_IO = 2.0 * self.FT.real
        wI_diag = np.diag(W_II)
        a_I_gnd = wI_diag - 2.0 * dI_I
        a_II = (wI_diag[:, None] + wI_diag[None, :] - 2.0 * W_II) - 2.0 * D_I_II
        np.fill_diagonal(a_II, 0.0)
        a_IO = (wI_diag[:, None] + W_OO_diag[None, :] - 2.0 * W_IO) - 2.0 * D_I_IO
        La_II = np.diag(a_I_gnd + np.sum(a_II, axis=1) + np.sum(a_IO, axis=1)) - a_II
        G_ThII = L_II + (IpTh_II @ La_II - self.FT @ a_IO.T)
        c_II = (self.VH @ G_ThII.conj().T @ self.VC).diagonal()
        grad_phi = (2.0 * (1j * x11 * c_II).real + 2.0 * (-1j * x22 * u1T_L_u1_diag).real) / (4.0 * self.Y0**2)
        return float(S_val), grad_phi, X33, G, n_trunc

    def build_Theta(self, phi, X33):
        x11 = np.exp(1j * phi) * self.d_sig
        x22 = -np.conj(x11)
        Th_II = self.VC @ (x11[:, None] * self.VC.T)
        Th_II = 0.5 * (Th_II + Th_II.T)
        Th_OO = self.U1 @ (x22[:, None] * self.U1.T)
        if self.m > 0:
            Th_OO = Th_OO + self.U2 @ X33 @ self.U2.T
        Th_OO = 0.5 * (Th_OO + Th_OO.T)
        return np.block([[Th_II, self.FT], [self.F, Th_OO]])


def _try_candidate_B(solver, Th, F_star, S_est, S_max_allowed):
    """Convert Theta -> B and check actual back-substitution residual & budget."""
    try:
        B_try, im_err = Theta_to_B(Th, Y0=solver.Y0)
    except np.linalg.LinAlgError:
        return None
    if not (np.all(np.isfinite(B_try)) and im_err < 1e-8):
        return None
    if S_est > S_max_allowed:
        return None
    try:
        R_chk, _ = R_and_A_from_B(B_try, solver.K, Y0=solver.Y0)
    except np.linalg.LinAlgError:
        return None
    abs_err = float(np.linalg.norm(R_chk - F_star, 'fro'))
    norm_F = float(np.linalg.norm(F_star, 'fro'))
    err_metric = abs_err / norm_F if norm_F > 0.0 else abs_err
    if err_metric > 1e-12:
        return None
    return B_try


def laurent_pole_extract(solver, phi_star, X33_star, S_star, S_max_allowed, eps_abs=0.0):
    """
    Adaptive Laurent pole avoidance (NEVER returns an over-budget candidate or unpacks None!):
      - First tries canonical real-orthogonal eigenphase backoff (if m > 0 and eps_abs == 0).
      - Then adaptively scans 1-phase (z, z^{-1}) and irrational-winding (e^{jt}, e^{j sqrt(2) t})
        Laurent paths with geometric halving t = 0.16 * 2^{-k} down to 1e-12, checking actual
        Cayley back-substitution residual <= 1e-12 AND S <= S_max_allowed!
      - Picks well-conditioned strictly within-budget finite B (smallest ||B||_2 among valid points);
        if none found, returns (None, False).
    """
    best_B = None
    best_norm = float('inf')

    # 1. Try direct point if finite and within budget
    Th0 = solver.build_Theta(phi_star, X33_star)
    B0 = _try_candidate_B(solver, Th0, solver.F, S_star, S_max_allowed)
    if B0 is not None:
        n0 = float(np.linalg.norm(B0, 2))
        if n0 < 80.0:
            return B0, True
        best_B, best_norm = B0, n0

    # 2. Canonical eigenphase backoff (if m > 0)
    if solver.m > 0 and eps_abs == 0.0:
        A_r, B_r = X33_star.real, X33_star.imag
        _, Q = eigh(np.cos(0.73192837) * A_r + np.sin(0.73192837) * B_r)
        D = Q.T @ X33_star @ Q
        eigs = np.diag(D)
        if np.linalg.norm(D - np.diag(eigs)) > 1e-10:
            _, Q = eigh(np.cos(1.91234567) * A_r + np.sin(1.91234567) * B_r)
            eigs = np.diag(Q.T @ X33_star @ Q)
        thetas = np.angle(eigs / np.abs(eigs))
        for delta in (0.04, 0.08, 0.02, 0.12):
            near = np.abs(thetas) > (np.pi - delta)
            th_c = np.where(near, np.where(thetas >= 0, np.pi - delta, -(np.pi - delta)), thetas)
            Xm = (Q * np.exp(1j * th_c)[None, :]) @ Q.T
            Xm = 0.5 * (Xm + Xm.T)
            Sm, _ = solver._S_from_X33(phi_star, Xm)
            if Sm <= S_max_allowed:
                Bm = _try_candidate_B(solver, solver.build_Theta(phi_star, Xm), solver.F, Sm, S_max_allowed)
                if Bm is not None:
                    nm = float(np.linalg.norm(Bm, 2))
                    if nm < best_norm:
                        best_B, best_norm = Bm, nm

    if best_B is not None and best_norm < 120.0:
        return best_B, True

    # 3. Adaptive 1-phase & irrational-winding Laurent path halving (down to t ~ 1e-12)
    rt2 = math.sqrt(2.0)
    phase_mults = (-1.0,) if solver.m == 0 else (-1.0, rt2)
    t = 0.16
    for _ in range(38):  # 0.16 * 2^{-37} ~ 1.16e-12
        found_at_scale = False
        for sgn in (+1.0, -1.0):
            ts = sgn * t
            pt = phi_star + ts
            for pm in phase_mults:
                Xt = np.exp(1j * pm * ts) * X33_star if solver.m > 0 else X33_star
                St, _ = solver._S_from_X33(pt, Xt)
                if St <= S_max_allowed:
                    Bt = _try_candidate_B(solver, solver.build_Theta(pt, Xt), solver.F, St, S_max_allowed)
                    if Bt is not None:
                        nt = float(np.linalg.norm(Bt, 2))
                        if nt < best_norm:
                            best_B, best_norm = Bt, nt
                        found_at_scale = True
        if found_at_scale and best_B is not None:
            # Largest t within budget has smallest ||B||_2; check one finer scale only if huge ||B||
            if best_norm < 1e4:
                return best_B, True
        t *= 0.5

    if best_B is not None:
        return best_B, True
    return None, False


def _bfgs_phi_numpy(fg_fn, phi0, gtol=0.05, maxiter=15):
    """Pure-NumPy K-dim BFGS with Nocedal-Wright Eq. (6.20) initial Hessian scaling."""
    K = len(phi0)
    x = phi0.astype(np.float64).copy()
    f, g = fg_fn(x)
    H_inv = np.eye(K, dtype=np.float64)
    first_step = True
    for _ in range(maxiter):
        gnorm = float(np.linalg.norm(g))
        if gnorm <= gtol:
            break
        d = -(H_inv @ g)
        slope = float(np.dot(g, d))
        if slope >= 0.0:
            H_inv = np.eye(K, dtype=np.float64)
            d = -g
            slope = -gnorm * gnorm
            first_step = True
        step = min(1.0, 0.5 / max(gnorm, 1e-12)) if first_step else 1.0
        acc = False
        for _ in range(12):
            xn = x + step * d
            fn, gn = fg_fn(xn)
            if fn <= f + 1e-4 * step * slope:
                acc = True
                break
            step *= 0.5
        if not acc:
            break
        s = xn - x
        y = gn - g
        sy = float(np.dot(s, y))
        if sy > 1e-12 * float(np.linalg.norm(s) * np.linalg.norm(y)):
            if first_step:
                H_inv = (sy / max(float(np.dot(y, y)), 1e-30)) * np.eye(K, dtype=np.float64)
                first_step = False
            rho = 1.0 / sy
            Hy = H_inv @ y
            H_inv = H_inv + ((sy + float(np.dot(y, Hy))) * (rho * rho)) * np.outer(s, s) - rho * (np.outer(Hy, s) + np.outer(s, Hy))
        x, f, g = xn, fn, gn
    return x, float(f), g


def solve_ours_end2end(F_star, Y0=1.0, eps_db_budget=0.05, eps_abs=0.0,
                       n_starts=1, gtol=0.05, maxiter=15, force_phi_start=None,
                       strict_exact_opt=False):
    """
    End-to-end timed Ours starting from raw F_star -> finite real symmetric B.
    - Fixed-X phi updates cost O(NK) (fixed K) with zero m x m SVDs; full delivery includes
      dense SVD / Autonne-Takagi polar factor and Cayley solve.
    - Always synchronizes final X33 = X33*(phi_star) after final phi update and reports
      Takagi singular-value truncations and early-stop flag.
    - Independent verify_delivery_eq14 runs strictly OUTSIDE the timer (100% symmetric with all baselines).
    """
    t0 = time.perf_counter()
    solver = ExactCompactifiedMiLACSolver(F_star, Y0=Y0)
    K, m = solver.K, solver.m
    n_trunc_last = 0
    early_stopped_alt = False

    def phi_fg_fixed_X(ph, const_G0_X_re, diag_ThOO_2_re):
        x11, x22, Th_II, IpTh_II, dI_I, D_I_II, D_I_IO, s_O, L_II, L_IO, sum_dI_sq = solver._build_LI_blocks(ph)
        u1T_L_u1_diag = solver.U1T_L0_U1_diag + (s_O @ solver.U1_sq)
        term_OO_2 = 2.0 * (const_G0_X_re + float(np.dot(s_O, diag_ThOO_2_re)))
        S_val = (2.0 * (float(np.trace(L_II)) + solver.tr_L_OO_const + float(np.sum(s_O)))
                 + 2.0 * float(np.sum(Th_II.real * L_II)) + 4.0 * float(np.sum(solver.FT.real * L_IO))
                 + 2.0 * float(np.sum(x22 * u1T_L_u1_diag).real) + term_OO_2
                 - sum_dI_sq) / (4.0 * Y0**2)
        W_II = 2.0 * (solver.eyeK + Th_II.real)
        W_OO_diag = 2.0 + 2.0 * ((solver.U1_sq @ x22).real + diag_ThOO_2_re)
        W_IO = 2.0 * solver.FT.real
        wI_diag = np.diag(W_II)
        a_I_gnd = wI_diag - 2.0 * dI_I
        a_II = (wI_diag[:, None] + wI_diag[None, :] - 2.0 * W_II) - 2.0 * D_I_II
        np.fill_diagonal(a_II, 0.0)
        a_IO = (wI_diag[:, None] + W_OO_diag[None, :] - 2.0 * W_IO) - 2.0 * D_I_IO
        La_II = np.diag(a_I_gnd + np.sum(a_II, axis=1) + np.sum(a_IO, axis=1)) - a_II
        G_ThII = L_II + (IpTh_II @ La_II - solver.FT @ a_IO.T)
        c_II = (solver.VH @ G_ThII.conj().T @ solver.VC).diagonal()
        g_phi = (2.0 * (1j * x11 * c_II).real + 2.0 * (-1j * x22 * u1T_L_u1_diag).real) / (4.0 * Y0**2)
        return S_val, g_phi

    if force_phi_start is not None:
        phi_star = np.asarray(force_phi_start, dtype=np.float64).copy()
        S_star, _, X33_star, _, n_trunc_last = solver.val_and_grad_phi(phi_star, eps_smooth=0.0)
    elif strict_exact_opt:
        # High-budget reference mode: full exact smoothed nuclear-norm BFGS (NO alternating early-stop!)
        starts = [np.linspace(0.37, 1.13, K), np.linspace(-1.21, -0.43, K)][:n_starts]
        best = None
        for p0 in starts:
            res = minimize(lambda p: solver.val_and_grad_phi(p, eps_smooth=1e-9)[:2],
                           p0, jac=True, method='BFGS', options={'gtol': gtol, 'maxiter': maxiter})
            if best is None or res.fun < best.fun:
                best = res
        phi_star = best.x.copy()
        S_star, _, X33_star, _, n_trunc_last = solver.val_and_grad_phi(phi_star, eps_smooth=0.0)
    else:
        starts = [np.linspace(0.37, 1.13, K), np.linspace(-1.21, -0.43, K)][:n_starts]
        best_tuple = None
        phi_gtol = gtol if m > 0 else min(gtol, 1e-4)
        for p0 in starts:
            phi = p0.copy()
            X = -np.eye(m, dtype=np.complex128)
            S_cur = float('inf')
            need_final_takagi = False
            for alt in range(3):
                if m > 0:
                    if alt == 0:
                        cG0X_re = -float(np.trace(solver.G0).real)
                        dTh2_re = -np.sum(solver.U2 * solver.U2, axis=1).real
                    else:
                        cG0X_re = float(np.sum(solver.G0 * X.conj()).real)
                        dTh2_re = np.sum((solver.U2 @ X) * solver.U2, axis=1).real
                else:
                    cG0X_re = 0.0
                    dTh2_re = np.zeros(solver.N, dtype=np.float64)
                S_before, g_before = phi_fg_fixed_X(phi, cG0X_re, dTh2_re)
                if alt > 0 and float(np.linalg.norm(g_before)) < 0.03 * max(S_before, 1.0):
                    S_cur = S_before
                    early_stopped_alt = True
                    need_final_takagi = False  # phi unchanged since last exact Takagi!
                    break
                phi_new, S_after, _ = _bfgs_phi_numpy(
                    lambda p: phi_fg_fixed_X(p, cG0X_re, dTh2_re), phi, gtol=phi_gtol, maxiter=maxiter
                )
                if alt > 0 and (S_before - S_after) <= 3e-3 * max(S_after, 1e-12):
                    # Keep phi from before if improvement negligible so X stays synced with phi!
                    S_cur = S_before
                    early_stopped_alt = True
                    need_final_takagi = False
                    break
                phi = phi_new
                if m > 0:
                    _, _, _, _, _, _, _, s_O, _, _, _ = solver._build_LI_blocks(phi)
                    G = solver.G0 + (solver.U2H * s_O[None, :]) @ solver.U2C
                    G = 0.5 * (G + G.T)
                    X, _, _, _, n_trunc_last = rank_safe_takagi_polar(G, eps_smooth=0.0)
                    need_final_takagi = False
                else:
                    S_cur = S_after
                    break
            if m > 0:
                if need_final_takagi:
                    _, _, _, _, _, _, _, s_O, _, _, _ = solver._build_LI_blocks(phi)
                    G = solver.G0 + (solver.U2H * s_O[None, :]) @ solver.U2C
                    G = 0.5 * (G + G.T)
                    X, _, _, _, n_trunc_last = rank_safe_takagi_polar(G, eps_smooth=0.0)
                cG0X_re = float(np.sum(solver.G0 * X.conj()).real)
                dTh2_re = np.sum((solver.U2 @ X) * solver.U2, axis=1).real
                S_cur, _ = phi_fg_fixed_X(phi, cG0X_re, dTh2_re)
            if best_tuple is None or S_cur < best_tuple[0]:
                best_tuple = (S_cur, phi, X, n_trunc_last)
        S_star, phi_star, X33_star, n_trunc_last = best_tuple

    if eps_abs > 0.0:
        S_max_allowed = S_star + eps_abs
    else:
        S_max_allowed = S_star * (10.0 ** (eps_db_budget / 10.0))

    # Fast O(NK) 1-phase Laurent pole avoidance with adaptive fallback
    if m > 0:
        G0X_complex = complex(np.sum(solver.G0 * X33_star.conj()))
        dTh2_X = np.sum((solver.U2 @ X33_star) * solver.U2, axis=1)
    else:
        G0X_complex = 0.0j
        dTh2_X = np.zeros(solver.N, dtype=np.complex128)

    def fast_S_1phase(t):
        pt = phi_star + t
        x11, x22, Th_II, _, _, _, _, s_O, L_II, L_IO, sum_dI_sq = solver._build_LI_blocks(pt)
        u1T_L_u1_diag = solver.U1T_L0_U1_diag + (s_O @ solver.U1_sq)
        term_OO_2 = 2.0 * float((np.exp(1j * t) * (G0X_complex + complex(np.dot(s_O, dTh2_X.conj())))).real)
        return (2.0 * (float(np.trace(L_II)) + solver.tr_L_OO_const + float(np.sum(s_O)))
                + 2.0 * float(np.sum(Th_II.real * L_II)) + 4.0 * float(np.sum(solver.FT.real * L_IO))
                + 2.0 * float(np.sum(x22 * u1T_L_u1_diag).real) + term_OO_2 - sum_dI_sq) / (4.0 * Y0**2)

    B_f = None
    if eps_abs == 0.0:
        for t in (0.04, 0.02, 0.01, 3e-3, 1e-3, 0.0):
            St = fast_S_1phase(t)
            if St <= S_max_allowed:
                pt = phi_star + t
                Xt = np.exp(-1j * t) * X33_star if m > 0 else X33_star
                Tht = solver.build_Theta(pt, Xt)
                try:
                    B_try, im_err = Theta_to_B(Tht, Y0=Y0)
                    if np.all(np.isfinite(B_try)) and im_err < 1e-9 and float(np.max(np.abs(B_try))) < 1e5:
                        B_f = B_try
                        break
                except np.linalg.LinAlgError:
                    pass
    if B_f is None:
        B_f, ok_p = laurent_pole_extract(solver, phi_star, X33_star, S_star, S_max_allowed, eps_abs=eps_abs)
        if not ok_p:
            B_f = None

    raw_elapsed = time.perf_counter() - t0
    ver = verify_delivery_eq14(B_f, F_star, Y0=Y0)
    return dict(
        raw_elapsed_s=float(raw_elapsed),
        elapsed_s=float(raw_elapsed),
        B=B_f,
        S_star=float(S_star),
        n_takagi_trunc=int(n_trunc_last),
        early_stopped_alt=bool(early_stopped_alt),
        **ver,
    )


# =====================================================================
# 5. PUBLIC ANCHOR: Zhang'26 Algorithm 1 (max_iter=1500, 1e-11 & 1e-12)
# =====================================================================
def _gn_retract_qr(bt, F_star, K, P, Y0, tol_r, nGN, deadline):
    """Gauss-Newton retraction using QR + solve_triangular (with rank-deficient lstsq fallback)."""
    for _ in range(nGN):
        if time.perf_counter() >= deadline:
            raise _SolverTimeout()
        if not np.all(np.isfinite(bt)):
            return None, None, None, float('inf')
        Bt = b_vec_to_B(bt, P)
        try:
            Ft, At = R_and_A_from_B(Bt, K, Y0)
        except np.linalg.LinAlgError:
            return None, None, None, float('inf')
        diff = (Ft - F_star).reshape(-1, order='F')
        r = np.concatenate([diff.real, diff.imag])
        if not np.all(np.isfinite(r)):
            return None, None, None, float('inf')
        rn = float(np.linalg.norm(r))
        if rn <= tol_r:
            return bt, Bt, At, rn
        Ct = assemble_C_fast(At, K, Y0)
        try:
            Qt, Rt = qr(Ct.T, mode='economic')
            diag_abs = np.abs(np.diag(Rt))
            if diag_abs.size > 0 and float(np.min(diag_abs)) > 1e-12 * max(float(np.max(diag_abs)), 1.0):
                y = solve_triangular(Rt, r, trans='T', lower=False, check_finite=False)
                bt = bt - Qt @ y
            else:
                db, _, _, _ = np.linalg.lstsq(Ct, r, rcond=None)
                bt = bt - db
        except Exception:
            return None, None, None, float('inf')
    if not np.all(np.isfinite(bt)):
        return None, None, None, float('inf')
    Bt = b_vec_to_B(bt, P)
    try:
        Ft, At = R_and_A_from_B(Bt, K, Y0)
        rn = float(np.linalg.norm(Ft - F_star, 'fro'))
        return bt, Bt, At, rn
    except np.linalg.LinAlgError:
        return None, None, None, float('inf')


def run_pub_zhang26_alg1(F_star, S_thresh, T_max, tol_r=1e-11, Y0=1.0, max_iter=1500):
    """
    Faithful Zhang'26 Algorithm 1 (max_iter=1500, Eq. 26 grad, QR + solve_triangular + lstsq):
      - Armijo backtracking evaluates scalar S ONLY (Eq. 14); full Eq. 26 gradient is computed
        ONLY on accepted steps (and skipped if stopping event already reached!).
      - External verify_delivery_eq14 runs strictly OUTSIDE the timer.
      - Strict deadline check: hit=True ONLY if delivered BEFORE T_max and verified!
    """
    t0 = time.perf_counter()
    deadline = t0 + T_max
    N, K = F_star.shape
    P = N + K
    norm_F = float(np.linalg.norm(F_star, 'fro'))
    comps = [(k, k) for k in range(P)] + [(m, n) for m in range(P) for n in range(m + 1, P)]

    B, b = build_nominal_B_and_b(F_star, Y0=Y0)
    _, A = R_and_A_from_B(B, K, Y0)
    mu = 1e4
    c1 = 1e-4
    nGN = 8
    timed_out = False
    early_stop_no_hit = False
    delivered_before_deadline = False
    t_deliver = None
    iters_done = 0

    try:
        S_cur = zhang26_S_only_eq14(A, comps, K, Y0, deadline=deadline)
        if S_cur <= S_thresh:
            t_deliver = time.perf_counter() - t0
            delivered_before_deadline = (t_deliver <= T_max)
        else:
            S_cur, _, gb = zhang26_S_and_grad_eq26(A, comps, K, Y0, deadline=deadline)
            for it in range(1, max_iter + 1):
                if time.perf_counter() >= deadline:
                    raise _SolverTimeout()
                iters_done = it
                C = assemble_C_fast(A, K, Y0)
                Q_c, _ = qr(C.T, mode='economic')
                p = gb - Q_c @ (Q_c.T @ gb)
                pnorm = float(np.linalg.norm(p))
                if pnorm < 1e-7:
                    early_stop_no_hit = True
                    break
                accepted = False
                while mu > 1e-12:
                    if time.perf_counter() >= deadline:
                        raise _SolverTimeout()
                    bt, Bt, At, rn = _gn_retract_qr(b - mu * p, F_star, K, P, Y0, tol_r, nGN, deadline)
                    if Bt is not None and rn <= tol_r:
                        St = zhang26_S_only_eq14(At, comps, K, Y0, deadline=deadline)
                        if St <= S_cur - c1 * mu * (pnorm ** 2):
                            b, B, A, S_cur = bt, Bt, At, St
                            mu = min(2.0 * mu, 1e4)
                            accepted = True
                            break
                    mu *= 0.5
                if not accepted:
                    early_stop_no_hit = True
                    break
                rel_rn = rn / max(norm_F, 1e-15)
                if S_cur <= S_thresh and rel_rn <= 1e-12:
                    t_deliver = time.perf_counter() - t0
                    delivered_before_deadline = (t_deliver <= T_max)
                    break
                # Compute gradient ONLY for next iteration (skipped on hit!)
                _, _, gb = zhang26_S_and_grad_eq26(A, comps, K, Y0, deadline=deadline)
    except _SolverTimeout:
        timed_out = True

    raw_elapsed = t_deliver if t_deliver is not None else (time.perf_counter() - t0)
    ver_f = verify_delivery_eq14(B, F_star, Y0=Y0)
    hit = bool(delivered_before_deadline and (raw_elapsed <= T_max)
               and ver_f['valid'] and ver_f['S_eq14'] <= S_thresh and ver_f['rel_err'] <= 1e-12)
    hit_1e11 = bool((raw_elapsed <= T_max) and ver_f['valid']
                    and ver_f['S_eq14'] <= S_thresh and ver_f['rel_err'] <= 1e-11)
    if hit:
        status = "hit"
    elif timed_out or raw_elapsed >= T_max:
        status = "timeout"
    elif not ver_f['valid']:
        status = "numeric_fail"
    else:
        status = "early_stop_no_hit"
    return dict(
        raw_elapsed_s=float(raw_elapsed),
        elapsed_s=float(raw_elapsed if hit else T_max),
        hit=hit, hit_1e11=hit_1e11, status=status, iters=iters_done, B=B, **ver_f,
    )


# =====================================================================
# 6. FOUR INDEPENDENT UNPUBLISHED STEELMEN (ALL WITH STRICT SYMMETRIC TIMERS)
# =====================================================================
def run_steel_vec_chol(F_star, S_thresh, T_max, mu_init=1e3, tol_r=1e-12, Y0=1.0, max_iter=1500):
    """Steelman 1: Vectorized Zhang'26 (O(P^3) GL grad + CC^T Cholesky), scalar S in backtracking."""
    t0 = time.perf_counter()
    deadline = t0 + T_max
    N, K = F_star.shape
    P = N + K
    norm_F = float(np.linalg.norm(F_star, 'fro'))
    B, b = build_nominal_B_and_b(F_star, Y0=Y0)
    _, A = R_and_A_from_B(B, K, Y0)
    S_cur = graph_laplacian_S_only(A, K, Y0)
    mu = float(mu_init)
    c1 = 1e-4
    nGN = 8
    timed_out = False
    early_stop_no_hit = False
    delivered_before_deadline = False
    t_deliver = None
    iters_done = 0

    try:
        if S_cur <= S_thresh:
            t_deliver = time.perf_counter() - t0
            delivered_before_deadline = (t_deliver <= T_max)
        else:
            S_cur, gB = graph_laplacian_S_and_grad_B(A, K, Y0)
            for it in range(1, max_iter + 1):
                if time.perf_counter() >= deadline:
                    raise _SolverTimeout()
                iters_done = it
                gb = grad_B_to_grad_b(gB)
                C = assemble_C_fast(A, K, Y0)
                CCT = C @ C.T
                try:
                    cf = cho_factor(CCT + 1e-14 * np.eye(2 * N * K))
                    p = gb - C.T @ cho_solve(cf, C @ gb)
                except Exception:
                    Q_c, _ = qr(C.T, mode='economic')
                    p = gb - Q_c @ (Q_c.T @ gb)
                pnorm = float(np.linalg.norm(p))
                if pnorm < 1e-7:
                    early_stop_no_hit = True
                    break
                accepted = False
                while mu > 1e-12:
                    if time.perf_counter() >= deadline:
                        raise _SolverTimeout()
                    bt = b - mu * p
                    gn_ok = True
                    Bt = At = None
                    rn = float('inf')
                    for _ in range(nGN):
                        if time.perf_counter() >= deadline:
                            raise _SolverTimeout()
                        if not np.all(np.isfinite(bt)):
                            gn_ok = False; break
                        Bt = b_vec_to_B(bt, P)
                        try:
                            Ft, At = R_and_A_from_B(Bt, K, Y0)
                        except np.linalg.LinAlgError:
                            gn_ok = False; break
                        diff = (Ft - F_star).reshape(-1, order='F')
                        r = np.concatenate([diff.real, diff.imag])
                        if not np.all(np.isfinite(r)):
                            gn_ok = False; break
                        rn = float(np.linalg.norm(r))
                        if rn <= tol_r:
                            break
                        Ct = assemble_C_fast(At, K, Y0)
                        try:
                            cft = cho_factor(Ct @ Ct.T + 1e-14 * np.eye(2 * N * K))
                            bt = bt - Ct.T @ cho_solve(cft, r)
                        except Exception:
                            gn_ok = False; break
                    if gn_ok and np.all(np.isfinite(bt)):
                        if rn > tol_r:
                            Bt = b_vec_to_B(bt, P)
                            try:
                                Ft, At = R_and_A_from_B(Bt, K, Y0)
                                rn = float(np.linalg.norm(Ft - F_star, 'fro'))
                            except np.linalg.LinAlgError:
                                rn = float('inf')
                        if rn <= tol_r:
                            St = graph_laplacian_S_only(At, K, Y0)
                            if St <= S_cur - c1 * mu * (pnorm ** 2):
                                b, B, A, S_cur = bt, Bt, At, St
                                mu = min(2.0 * mu, max(1e4, mu_init))
                                accepted = True
                                break
                    mu *= 0.5
                if not accepted:
                    early_stop_no_hit = True
                    break
                if S_cur <= S_thresh and (rn / max(norm_F, 1e-15)) <= 1e-12:
                    t_deliver = time.perf_counter() - t0
                    delivered_before_deadline = (t_deliver <= T_max)
                    break
                _, gB = graph_laplacian_S_and_grad_B(A, K, Y0)
    except _SolverTimeout:
        timed_out = True

    raw_elapsed = t_deliver if t_deliver is not None else (time.perf_counter() - t0)
    ver_f = verify_delivery_eq14(B, F_star, Y0=Y0)
    hit = bool(delivered_before_deadline and (raw_elapsed <= T_max)
               and ver_f['valid'] and ver_f['S_eq14'] <= S_thresh and ver_f['rel_err'] <= 1e-12)
    status = "hit" if hit else ("timeout" if (timed_out or raw_elapsed >= T_max)
                                else ("numeric_fail" if not ver_f['valid'] else "early_stop_no_hit"))
    return dict(
        raw_elapsed_s=float(raw_elapsed),
        elapsed_s=float(raw_elapsed if hit else T_max),
        hit=hit, status=status, iters=iters_done, B=B,
        last_feasible_B=B if (ver_f['valid'] and ver_f['rel_err'] <= 1e-12) else None,
        **ver_f,
    )


def run_steel_riem_lbfgs(F_star, S_thresh, T_max, mem=5, init_X="j_eye",
                         Y0=1.0, max_it=5000, early_stop=True):
    """
    Steelman 2/3 (Strongest Independent Steelmen):
      Direct Riemannian L-BFGS on T^K x USym(N-K) sharing our exact simplified trace identity:
      - Transports ALL stored L-BFGS pairs on EVERY accepted step and recomputes exact 1/<s,y>
        (dropping pairs violating curvature after transport).
      - Checks delivery on accepted iterates with S <= S_thresh; if pole/accuracy check fails and
        time remains, continues iterating rather than terminating early.
      - Strict deadline check: hit=True ONLY if delivered BEFORE T_max and externally verified!
    """
    t0 = time.perf_counter()
    deadline = t0 + T_max
    solver = ExactCompactifiedMiLACSolver(F_star, Y0=Y0)
    K, m = solver.K, solver.m

    phi = np.linspace(0.37, 1.13, K)
    if init_X == "j_eye":
        X = 1j * np.eye(m, dtype=np.complex128)
    elif init_X == "neg_eye":
        X = -np.eye(m, dtype=np.complex128)
    elif init_X == "neg_rot":
        X = -np.exp(1j * 0.1) * np.eye(m, dtype=np.complex128)
    else:
        X = np.eye(m, dtype=np.complex128)

    def eval_fg(ph, Xm):
        x11, x22, Th_II, IpTh_II, dI_I, D_I_II, D_I_IO, s_O, L_II, L_IO, sum_dI_sq = solver._build_LI_blocks(ph)
        if m > 0:
            G = solver.G0 + (solver.U2H * s_O[None, :]) @ solver.U2C
            G = 0.5 * (G + G.T)
            term_OO_2 = 2.0 * float(np.sum(G * Xm.conj()).real)
            diag_ThOO_2 = np.sum((solver.U2 @ Xm) * solver.U2, axis=1)
        else:
            G = solver.G0
            term_OO_2 = 0.0
            diag_ThOO_2 = np.zeros(solver.N, dtype=np.complex128)
        u1T_L_u1_diag = solver.U1T_L0_U1_diag + (s_O @ solver.U1_sq)
        S_val = (2.0 * (float(np.trace(L_II)) + solver.tr_L_OO_const + float(np.sum(s_O)))
                 + 2.0 * float(np.sum(Th_II.real * L_II)) + 4.0 * float(np.sum(solver.FT.real * L_IO))
                 + 2.0 * float(np.sum(x22 * u1T_L_u1_diag).real) + term_OO_2
                 - sum_dI_sq) / (4.0 * Y0**2)
        W_II = 2.0 * (solver.eyeK + Th_II.real)
        W_OO_diag = 2.0 + 2.0 * ((solver.U1_sq @ x22) + diag_ThOO_2).real
        W_IO = 2.0 * solver.FT.real
        wI_diag = np.diag(W_II)
        a_I_gnd = wI_diag - 2.0 * dI_I
        a_II = (wI_diag[:, None] + wI_diag[None, :] - 2.0 * W_II) - 2.0 * D_I_II
        np.fill_diagonal(a_II, 0.0)
        a_IO = (wI_diag[:, None] + W_OO_diag[None, :] - 2.0 * W_IO) - 2.0 * D_I_IO
        La_II = np.diag(a_I_gnd + np.sum(a_II, axis=1) + np.sum(a_IO, axis=1)) - a_II
        G_ThII = L_II + (IpTh_II @ La_II - solver.FT @ a_IO.T)
        c_II = (solver.VH @ G_ThII.conj().T @ solver.VC).diagonal()
        g_phi = (2.0 * (1j * x11 * c_II).real + 2.0 * (-1j * x22 * u1T_L_u1_diag).real) / (4.0 * Y0**2)
        G_X = G / (2.0 * Y0**2)
        rgrad_X = 0.5 * (G_X - Xm @ G_X.conj().T @ Xm) if m > 0 else G_X
        return float(S_val), g_phi, rgrad_X

    def inner(p1, X1, p2, X2):
        return float(np.dot(p1, p2) + (np.sum(X1.conj() * X2).real if m > 0 else 0.0))

    def proj(Xm, Z):
        return 0.5 * (Z - Xm @ Z.conj().T @ Xm) if m > 0 else Z

    def attempt_deliver(ph, Xm, S_est):
        Th = solver.build_Theta(ph, Xm)
        try:
            B_c, im_err = Theta_to_B(Th, Y0=Y0)
            if np.all(np.isfinite(B_c)) and im_err < 1e-9 and float(np.max(np.abs(B_c))) < 1e6:
                return B_c
        except np.linalg.LinAlgError:
            pass
        cap = S_thresh if S_thresh is not None else S_est * 1.01
        B_c, ok_p = laurent_pole_extract(solver, ph, Xm, S_est, cap)
        return B_c if ok_p else None

    S_cur, gp, gX = eval_fg(phi, X)
    s_h, y_h, r_h = [], [], []
    timed_out = False
    delivered_before_deadline = False
    t_deliver = None
    B_delivered = None
    it_done = 0

    for it in range(1, max_it + 1):
        if early_stop and S_thresh is not None and S_cur <= S_thresh:
            B_try = attempt_deliver(phi, X, S_cur)
            if B_try is not None:
                now_el = time.perf_counter() - t0
                B_delivered = B_try
                t_deliver = now_el
                delivered_before_deadline = (now_el <= T_max)
                break
        if time.perf_counter() >= deadline:
            timed_out = True
            break
        it_done = it
        gn2 = inner(gp, gX, gp, gX)
        if math.sqrt(max(gn2, 0.0)) < 1e-7:
            break
        qp, qX = gp.copy(), gX.copy()
        als = []
        for (sp, sX), (yp, yX), rh in zip(reversed(s_h), reversed(y_h), reversed(r_h)):
            a = rh * inner(sp, sX, qp, qX)
            als.append(a)
            qp -= a * yp
            qX -= a * yX
        if s_h:
            (sp, sX), (yp, yX) = s_h[-1], y_h[-1]
            gam = inner(sp, sX, yp, yX) / max(inner(yp, yX, yp, yX), 1e-30)
            rp, rX = gam * qp, gam * qX
        else:
            rp, rX = qp, qX
        for (sp, sX), (yp, yX), rh, a in zip(s_h, y_h, r_h, reversed(als)):
            b_val = rh * inner(yp, yX, rp, rX)
            rp += (a - b_val) * sp
            rX += (a - b_val) * sX
        dp, dX = -rp, -proj(X, rX)
        slope = inner(gp, gX, dp, dX)
        if slope >= 0:
            dp, dX = -gp, -gX
            slope = -gn2

        step = 1.0
        acc = False
        for _ in range(30):
            if time.perf_counter() >= deadline:
                timed_out = True
                break
            pn = phi + step * dp
            Xn = sym_unitary_polar_retract(X + step * dX)
            Sn, gpn, gXn = eval_fg(pn, Xn)
            if Sn <= S_cur + 1e-4 * step * slope:
                acc = True
                break
            step *= 0.5
        if timed_out:
            break
        if not acc:
            if s_h:
                s_h.clear(); y_h.clear(); r_h.clear()
                continue
            break

        # Transport ALL stored pairs on EVERY accepted step and recompute exact 1/<s, y>!
        new_s, new_y, new_r = [], [], []
        for (ap, aX), (bp, bX) in zip(s_h, y_h):
            t_sX = proj(Xn, aX)
            t_yX = proj(Xn, bX)
            ip = inner(ap, t_sX, bp, t_yX)
            if ip > 1e-12 * math.sqrt(max(inner(ap, t_sX, ap, t_sX) * inner(bp, t_yX, bp, t_yX), 0.0)):
                new_s.append((ap, t_sX)); new_y.append((bp, t_yX)); new_r.append(1.0 / ip)
        sp, sX = step * dp, proj(Xn, step * dX)
        yp, yX = gpn - gp, gXn - proj(Xn, gX)
        sy = inner(sp, sX, yp, yX)
        if sy > 1e-12 * math.sqrt(max(inner(sp, sX, sp, sX) * inner(yp, yX, yp, yX), 0.0)):
            new_s.append((sp, sX)); new_y.append((yp, yX)); new_r.append(1.0 / sy)
        if len(new_s) > mem:
            new_s = new_s[-mem:]; new_y = new_y[-mem:]; new_r = new_r[-mem:]
        s_h, y_h, r_h = new_s, new_y, new_r
        phi, X, S_cur, gp, gX = pn, Xn, Sn, gpn, gXn

    if B_delivered is None:
        B_delivered = attempt_deliver(phi, X, S_cur)
        raw_elapsed = time.perf_counter() - t0
    else:
        raw_elapsed = t_deliver

    ver_f = verify_delivery_eq14(B_delivered, F_star, Y0=Y0)
    hit = bool(early_stop and S_thresh is not None and delivered_before_deadline
               and (raw_elapsed <= T_max) and ver_f['valid']
               and ver_f['S_eq14'] <= S_thresh and ver_f['rel_err'] <= 1e-12)
    if early_stop:
        status = "hit" if hit else ("timeout" if (timed_out or raw_elapsed >= T_max)
                                    else ("numeric_fail" if not ver_f['valid'] else "early_stop_no_hit"))
        elapsed_out = raw_elapsed if hit else T_max
    else:
        status = "ref_ok" if ver_f['valid'] else "numeric_fail"
        elapsed_out = raw_elapsed
    return dict(
        raw_elapsed_s=float(raw_elapsed),
        elapsed_s=float(elapsed_out),
        hit=hit, status=status, iters=it_done, B=B_delivered,
        last_feasible_B=B_delivered if (ver_f['valid'] and ver_f['rel_err'] <= 1e-12) else None,
        **ver_f,
    )


def run_steel_mf_alm(F_star, S_thresh, T_max, rho_0=1e2, rho_mult=5.0, Y0=1.0, max_outer=200):
    """
    Steelman 4: Matrix-free b-space ALM-LBFGS (O(P^3) GL grad + exact O(P^3) adjoint).
    - Tracks last accepted outer iterate (never returns unaccepted line-search trial on timeout)
      AND last verified-feasible B (initialized from B_nom) for fair sum-rate comparison.
    """
    t0 = time.perf_counter()
    deadline = t0 + T_max
    N, K = F_star.shape
    P = N + K
    norm_F = float(np.linalg.norm(F_star, 'fro'))
    B_nom, b = build_nominal_B_and_b(F_star, Y0=Y0)
    B_last_acc = B_nom
    B_last_feas = B_nom
    lam = np.zeros((N, K), dtype=np.complex128)
    rho = float(rho_0)
    timed_out = False
    delivered_before_deadline = False
    t_deliver = None
    total_evals = 0

    try:
        for _ in range(max_outer):
            if time.perf_counter() >= deadline:
                raise _SolverTimeout()

            def fg(bv):
                nonlocal total_evals
                if time.perf_counter() >= deadline:
                    raise _SolverTimeout()
                total_evals += 1
                Bm = b_vec_to_B(bv, P)
                Fm, Am = R_and_A_from_B(Bm, K, Y0)
                Sm, gB_S = graph_laplacian_S_and_grad_B(Am, K, Y0)
                res = Fm - F_star
                aug = Sm + float(np.sum((lam.conj() * res).real)) + 0.5 * rho * float(np.sum(np.abs(res)**2))
                M_adj = Am[:, :K] @ (lam + rho * res).conj().T @ Am[K:, :]
                gB_R = 2.0 * Y0 * (0.5 * (M_adj.imag + M_adj.imag.T))
                gb = grad_B_to_grad_b(gB_S + gB_R)
                return float(aug), gb

            res_opt = minimize(fg, b, jac=True, method='L-BFGS-B',
                               options={'maxiter': 200, 'ftol': 1e-13, 'gtol': 1e-7})
            b = res_opt.x.copy()
            B_cand = b_vec_to_B(b, P)
            B_last_acc = B_cand
            Fm, Am = R_and_A_from_B(B_cand, K, Y0)
            Sm = graph_laplacian_S_only(Am, K, Y0)
            rel_err_int = float(np.linalg.norm(Fm - F_star, 'fro') / max(norm_F, 1e-15))
            if rel_err_int <= 1e-12:
                B_last_feas = B_cand
                if Sm <= S_thresh:
                    t_deliver = time.perf_counter() - t0
                    delivered_before_deadline = (t_deliver <= T_max)
                    break
            lam = lam + rho * (Fm - F_star)
            rho = min(rho * rho_mult, 1e13)
    except _SolverTimeout:
        timed_out = True

    raw_elapsed = t_deliver if t_deliver is not None else (time.perf_counter() - t0)
    ver_f = verify_delivery_eq14(B_last_acc, F_star, Y0=Y0)
    ver_feas = verify_delivery_eq14(B_last_feas, F_star, Y0=Y0)
    hit = bool(delivered_before_deadline and (raw_elapsed <= T_max)
               and ver_f['valid'] and ver_f['S_eq14'] <= S_thresh and ver_f['rel_err'] <= 1e-12)
    status = "hit" if hit else ("timeout" if (timed_out or raw_elapsed >= T_max)
                                else ("numeric_fail" if not ver_f['valid'] else "early_stop_no_hit"))
    return dict(
        raw_elapsed_s=float(raw_elapsed),
        elapsed_s=float(raw_elapsed if hit else T_max),
        hit=hit, status=status, evals=total_evals, B=B_last_acc,
        last_feasible_B=B_last_feas if (ver_feas['valid'] and ver_feas['rel_err'] <= 1e-12) else None,
        **ver_f,
    )


# =====================================================================
# 7. Common Feasible Reference S_ref, Bootstrap Stats & SCOPE_READOUTS
# =====================================================================
def compute_common_S_ref(F_star, Y0=1.0):
    """
    Freeze common feasible reference S_ref > 0 BEFORE timed race:
    min over strictly converged verified finite high-budget Ours (2-start, exact BFGS gtol=1e-7)
    and high-budget Riem-LBFGS (300 iters, init_X=j_eye).
    """
    o_hi = solve_ours_end2end(F_star, Y0=Y0, eps_db_budget=0.01, n_starts=2,
                              gtol=1e-7, maxiter=60, strict_exact_opt=True)
    r_hi = run_steel_riem_lbfgs(F_star, S_thresh=None, T_max=10.0, mem=10, init_X="j_eye",
                                Y0=Y0, max_it=300, early_stop=False)
    cands = []
    if o_hi['valid'] and o_hi['rel_err'] <= 1e-12 and o_hi['S_eq14'] > 0.0:
        cands.append(('ours_hi', o_hi['S_eq14']))
    if r_hi['valid'] and r_hi['rel_err'] <= 1e-12 and r_hi['S_eq14'] > 0.0:
        cands.append(('riem_hi', r_hi['S_eq14']))
    assert len(cands) > 0, "Failed to compute strictly positive finite feasible S_ref!"
    best_src, S_ref = min(cands, key=lambda x: x[1])
    assert math.isfinite(S_ref) and S_ref > 0.0
    return float(S_ref), best_src, _json_num(o_hi['S_eq14']), _json_num(r_hi['S_eq14'])


def paired_speedup_stats(t_base, t_ours, bonferroni_M=6, n_boot=5000, seed=20261205):
    t_base = np.asarray(t_base, dtype=np.float64)
    t_ours = np.asarray(t_ours, dtype=np.float64)
    ratios = t_base / t_ours
    log_r = np.log(ratios)
    gmean = float(np.exp(np.mean(log_r)))
    med = float(np.median(ratios))

    rng = np.random.default_rng(seed)
    n = len(ratios)
    idx = rng.integers(0, n, size=(n_boot, n))
    boot_gm = np.exp(np.mean(log_r[idx], axis=1))
    boot_med = np.median(ratios[idx], axis=1)

    alpha_each = 0.05 / bonferroni_M
    q_lo = 100.0 * (alpha_each / 2.0)
    q_hi = 100.0 * (1.0 - alpha_each / 2.0)
    return dict(
        n=int(n),
        gmean=gmean,
        gmean_ci_lo=float(np.percentile(boot_gm, q_lo)),
        gmean_ci_hi=float(np.percentile(boot_gm, q_hi)),
        median=med,
        median_ci_lo=float(np.percentile(boot_med, q_lo)),
        median_ci_hi=float(np.percentile(boot_med, q_hi)),
        min_ratio=float(np.min(ratios)),
        p10_ratio=float(np.percentile(ratios, 10)),
        p90_ratio=float(np.percentile(ratios, 90)),
        bonferroni_M=int(bonferroni_M),
        per_ci_level=float(1.0 - alpha_each),
    )


def paired_diff_ci(diffs, bonferroni_M=1, n_boot=5000, seed=20261206):
    diffs = np.asarray(diffs, dtype=np.float64)
    rng = np.random.default_rng(seed)
    n = len(diffs)
    idx = rng.integers(0, n, size=(n_boot, n))
    boot_m = np.mean(diffs[idx], axis=1)
    alpha_each = 0.05 / bonferroni_M
    q_lo = 100.0 * (alpha_each / 2.0)
    q_hi = 100.0 * (1.0 - alpha_each / 2.0)
    return dict(
        n=int(n),
        mean=float(np.mean(diffs)),
        median=float(np.median(diffs)),
        ci_lo=float(np.percentile(boot_m, q_lo)),
        ci_hi=float(np.percentile(boot_m, q_hi)),
        bonferroni_M=int(bonferroni_M),
        per_ci_level=float(1.0 - alpha_each),
        min_val=float(np.min(diffs)),
    )


def eval_mu_miso_sum_rate_physical_both(H, B, K, snr_db=10.0, Y0=1.0):
    """
    Physical MiLAC beamformer F_MiLAC(b+g) = [Theta(B)]_{O,I} / 2 (Zhang'26 Eq. 5).
    - Scale 4: 10 dB radiated SNR at zero drift (fixed input power & noise after drift).
    - Scale 1: uncompensated passive 1/4 power drop (-6 dB effective SNR).
    """
    R, _ = R_and_A_from_B(B, K, Y0=Y0)
    F_milac = 0.5 * R
    HF = H @ F_milac
    sig_raw = np.abs(np.diag(HF))**2
    int_raw = np.sum(np.abs(HF)**2, axis=1) - sig_raw
    noise_var = 1.0 / (10.0 ** (snr_db / 10.0))
    sr4 = float(np.sum(np.log2(1.0 + (4.0 * sig_raw) / (4.0 * int_raw + noise_var))))
    sr1 = float(np.sum(np.log2(1.0 + sig_raw / (int_raw + noise_var))))
    return sr4, sr1


def run_adversarial_unit_tests():
    """
    10/10 Adversarial & Edge-Case Unit Tests verified via strict independent Cayley + Eq. (14):
      T1: Zero-target F*=0 (N=K=1) forced at EXACT pole Theta(0)=diag(-1, 1), eps_abs=1e-4
      T2: N=K=2 tied min-eig saddle forced at phi=(pi/2, pi/2)
      T3..T8: All prior adversarial counterexamples (2-port, Embed N=6, CE-A/B/C, Purely Real F64)
      T9: Exact repeated singular values (N=4, K=2, sigma_1 = sigma_2 = 0.5)
      T10: Rank-deficient target (N=4, K=2, sigma = [0.6, 0.0])
    """
    results = []
    # T1: Zero-target F*=0 at exact pole
    F_zero = np.array([[0.0 + 0.0j]])
    eps_abs_frozen = 1e-4
    o0 = solve_ours_end2end(F_zero, Y0=1.0, eps_abs=eps_abs_frozen, force_phi_start=np.array([np.pi]))
    sol_z = ExactCompactifiedMiLACSolver(F_zero, Y0=1.0)
    Th_pole = sol_z.build_Theta(np.array([np.pi]), np.zeros((0, 0), dtype=np.complex128))
    pole_check_err = float(np.linalg.norm(Th_pole - np.diag([-1.0, 1.0])))
    t1_pass = bool(o0['valid'] and (pole_check_err < 1e-14)
                   and (o0['S_eq14'] <= eps_abs_frozen) and (o0['abs_err'] <= 1e-12))
    results.append(dict(
        name="T1_ZeroTarget_F0_ExactPole",
        passed=t1_pass, pole_check_err=pole_check_err,
        S_star=o0['S_star'], S_eq14=o0['S_eq14'], eps_abs=eps_abs_frozen,
        abs_err=o0['abs_err'], norm_B=o0['norm_B'],
    ))

    # T2..T10
    F_nk2 = np.diag([0.6 * 1j, 0.8 * (7.0 + 24.0j) / 25.0])
    F_emb = np.zeros((6, 1), dtype=np.complex128); F_emb[0, 0] = 0.5
    k_g = 0.5 * (1.0 + math.sqrt(5.0))
    _, F64 = make_zhang26_channel_and_target(64, 4, seed=42)
    F_real = F64.real / np.linalg.norm(F64.real, 'fro')
    # T9: exact repeated singular values (0.5, 0.5) on generic unitary basis
    rng_u = np.random.default_rng(777)
    U_t, _ = np.linalg.qr(rng_u.standard_normal((4, 2)) + 1j * rng_u.standard_normal((4, 2)))
    V_t, _ = np.linalg.qr(rng_u.standard_normal((2, 2)) + 1j * rng_u.standard_normal((2, 2)))
    F_rep = U_t @ np.diag([0.5, 0.5]) @ V_t.conj().T
    F_rdef = U_t @ np.diag([0.6, 0.0]) @ V_t.conj().T

    cases = [
        ("T2_NK2_TiedEigSaddle_Forced", F_nk2, np.array([0.5 * np.pi, 0.5 * np.pi])),
        ("T3_2Port_F05_ForcedPhi0", np.array([[0.5 + 0j]]), np.array([0.0])),
        ("T4_EmbedN6_ForcedPhi0", F_emb, np.array([0.0])),
        ("T5_CEA_SingularG0", (2 * k_g / (k_g**2 + 2)) * np.array([[np.exp(1j * np.pi / 3)], [np.exp(-1j * np.pi / 3)]]), None),
        ("T6_CEB_FiniteOpt_Ngt2K", 0.99 * np.array([[0.5 * (1 + 1j)], [0.5 * (-1 + 1j)], [0.0]]), None),
        ("T7_CEC_3x3Coupling", (math.sqrt(3.0) / 2.0) * np.array([[1.0 / math.sqrt(2.0)], [1j / math.sqrt(2.0)], [0.0]]), None),
        ("T8_PurelyReal_F64", F_real, None),
        ("T9_RepeatedSig_05_05", F_rep, None),
        ("T10_RankDeficient_Sig0", F_rdef, None),
    ]
    for name, Fcase, fp in cases:
        oc = solve_ours_end2end(Fcase, Y0=1.0, eps_db_budget=0.05, n_starts=1, force_phi_start=fp)
        delta_db = float(10.0 * np.log10(oc['S_eq14'] / oc['S_star'])) if (oc['valid'] and oc['S_star'] > 0) else None
        ok = bool(oc['valid'] and (delta_db is not None) and (delta_db <= 0.06) and (oc['rel_err'] <= 1e-12))
        results.append(dict(
            name=name, passed=ok, S_star=oc['S_star'], S_eq14=oc['S_eq14'],
            delta_db=delta_db, rel_err=oc['rel_err'], norm_B=oc['norm_B'],
        ))
    return results


def run_sparse_gradient_scope_readout(N=64, K=4, seed=1000):
    """
    Verify O(P^3) Graph-Laplacian gradient vs Zhang'26 Eq. (26) on full & sparse topologies
    with IDENTICAL repeat counts (n_rep=5) and IDENTICAL (S, grad_B, grad_b) return workload.
    """
    P = N + K
    _, F = make_zhang26_channel_and_target(N, K, seed=seed)
    B, _ = build_nominal_B_and_b(F)
    _, A = R_and_A_from_B(B, K)

    ver = verify_delivery_eq14(B, F)
    S_loop = verify_eq14_explicit_loop_crosscheck(B, K)
    eq14_loop_rel_err = abs(ver['S_eq14'] - S_loop) / S_loop

    out = dict(seed=seed, eq14_loop_rel_err=float(eq14_loop_rel_err), topologies={})
    topos = {}
    topos["fully_connected"] = (np.ones((P, P)) - np.eye(P), np.ones(P))
    mo_stem = np.zeros((P, P))
    for i in range(P):
        for j in range(i + 1, min(P, i + 5)):
            mo_stem[i, j] = mo_stem[j, i] = 1.0
    topos["stem_w4"] = (mo_stem, np.ones(P))
    mo_nest = np.zeros((P, P))
    for i in range(K):
        for j in range(K, P):
            mo_nest[i, j] = mo_nest[j, i] = 1.0
    for j in range(K, P - 1):
        mo_nest[j, j + 1] = mo_nest[j + 1, j] = 1.0
    # Closing ring edge (P-1, K)
    mo_nest[P - 1, K] = mo_nest[K, P - 1] = 1.0
    topos["nested_bipartite_ring"] = (mo_nest, np.ones(P))

    n_rep = 5
    for tname, (mo, md) in topos.items():
        comps = [(p, p) for p in range(P) if md[p] > 0.5] + [
            (p, q) for p in range(P) for q in range(p + 1, P) if mo[p, q] > 0.5
        ]
        idx_p = np.array([m for (m, _) in comps], dtype=np.int64)
        idx_q = np.array([n for (_, n) in comps], dtype=np.int64)
        is_diag = (idx_p == idx_q)

        t0 = time.perf_counter()
        for _ in range(n_rep):
            S_26, gB_26, gb_26 = zhang26_S_and_grad_eq26(A, comps, K)
        dt_26 = (time.perf_counter() - t0) * 1e3 / n_rep

        t0 = time.perf_counter()
        for _ in range(n_rep):
            S_gl, gB_gl = graph_laplacian_S_and_grad_B(A, K, mask_off=mo, mask_diag=md)
            gb_gl = np.where(is_diag, gB_gl[idx_p, idx_p],
                             gB_gl[idx_p, idx_p] + gB_gl[idx_q, idx_q] - 2.0 * gB_gl[idx_p, idx_q])
        dt_gl = (time.perf_counter() - t0) * 1e3 / n_rep

        out["topologies"][tname] = dict(
            n_comps=len(comps),
            S_rel_err=float(abs(S_26 - S_gl) / max(S_26, 1e-15)),
            grad_B_rel_err=float(np.linalg.norm(gB_26 - gB_gl) / max(np.linalg.norm(gB_26), 1e-15)),
            grad_b_rel_err=float(np.linalg.norm(gb_26 - gb_gl) / max(np.linalg.norm(gb_26), 1e-15)),
            time_eq26_ms=float(dt_26),
            time_gl_ms=float(dt_gl),
            speedup=float(dt_26 / dt_gl),
        )
    return out


# =====================================================================
# 8. DEV CALIBRATION MODE & FORMAL HOLDOUT MODE
# =====================================================================
def run_dev_mode(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    dev_seeds = list(range(1000, 1010))
    print(f"[DEV] Running calibration on {len(dev_seeds)} dev seeds (1000..1009), N=64, K=4...", flush=True)

    unit_res = run_adversarial_unit_tests()
    all_u = all(r['passed'] for r in unit_res)
    print(f"[DEV] 10/10 Adversarial Unit Tests: {'ALL PASS' if all_u else 'FAIL'}", flush=True)
    for r in unit_res:
        print(f"  {r['name']:28s} pass={r['passed']} S_eq14={r['S_eq14']:.4e} normB={r['norm_B']:.1f}", flush=True)

    dev_data = []
    for s in dev_seeds:
        H, F = make_zhang26_channel_and_target(64, 4, seed=s)
        S_ref, ref_src, _, _ = compute_common_S_ref(F)
        S_thresh = S_ref * (10.0 ** (0.20 / 10.0))
        o = solve_ours_end2end(F, eps_db_budget=0.05, n_starts=1)
        o_hit = bool(o['valid'] and o['S_eq14'] <= S_thresh and o['rel_err'] <= 1e-12)
        dev_data.append(dict(seed=s, H=H, F=F, S_ref=S_ref, ref_src=ref_src, S_thresh=S_thresh, ours=o, ours_hit=o_hit))

    t_ours_ms = [d['ours']['elapsed_s'] * 1e3 for d in dev_data]
    print(f"[DEV] Ours: hit={sum(d['ours_hit'] for d in dev_data)}/10 | "
          f"median={np.median(t_ours_ms):.2f} ms, mean={np.mean(t_ours_ms):.2f} ms, max={np.max(t_ours_ms):.2f} ms", flush=True)

    T_dev = 1.5
    riem_grid = {}
    for mem in (5, 10, 20):
        for init_X in ("eye", "j_eye", "neg_eye", "neg_rot"):
            key = f"mem{mem}_{init_X}"
            times, hits = [], 0
            for d in dev_data:
                r = run_steel_riem_lbfgs(d['F'], d['S_thresh'], T_max=T_dev, mem=mem, init_X=init_X)
                times.append(r['elapsed_s'])
                hits += int(r['hit'])
            st = paired_speedup_stats(times, [d['ours']['elapsed_s'] for d in dev_data], bonferroni_M=6)
            riem_grid[key] = dict(mem=mem, init_X=init_X, hits=hits, med_ms=float(np.median(times) * 1e3), **st)
            print(f"  [DEV Riem {key:14s}] hits={hits}/10 med={np.median(times)*1e3:5.1f}ms gmean={st['gmean']:.2f}x", flush=True)

    summary = dict(
        mode="dev",
        unit_tests=unit_res,
        ours_dev_hits=int(sum(d['ours_hit'] for d in dev_data)),
        ours_dev_median_ms=float(np.median(t_ours_ms)),
        riem_grid=riem_grid,
    )
    out_path = os.path.join(out_dir, "dev_summary.json")
    with open(out_path, "w") as f:
        json.dump(summary, f, indent=2, allow_nan=False)
    print(f"[DEV] Wrote {out_path}", flush=True)


def run_holdout_mode(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    t_wall_start = time.perf_counter()
    with open(__file__, "rb") as f:
        script_md5 = hashlib.md5(f.read()).hexdigest()

    T_max = FROZEN_HOLDOUT_CFG["T_max"]
    riem_mem = FROZEN_HOLDOUT_CFG["riem_mem"]
    vc_mu0 = FROZEN_HOLDOUT_CFG["vc_mu0"]
    alm_rho0 = FROZEN_HOLDOUT_CFG["alm_rho0"]
    alm_rhomult = FROZEN_HOLDOUT_CFG["alm_rhomult"]
    n_seeds = FROZEN_HOLDOUT_CFG["n_seeds"]
    n_mc_drift = FROZEN_HOLDOUT_CFG["n_mc_drift"]

    holdout_seeds = list(range(2000, 2000 + n_seeds))
    print(f"[HOLDOUT] Starting FROZEN {n_seeds}-seed serial single-core benchmark (seeds 2000..{2000+n_seeds-1}), "
          f"T_max={T_max:.2f}s, md5={script_md5}", flush=True)

    # 0. Entry Gate: 10/10 Adversarial & Edge-Case Unit Tests (zero holdout seed access!)
    unit_res = run_adversarial_unit_tests()
    all_unit_pass = all(r['passed'] for r in unit_res)
    print(f"[HOLDOUT] Entry Gate 10/10 Unit Tests: {'ALL PASS' if all_unit_pass else 'FAIL'}", flush=True)
    assert all_unit_pass, "Entry Gate 10/10 adversarial unit tests failed!"

    # 1. Main 50-seed serial race on ONE physical core
    per_seed_records = []
    # Cache ALL 4 steelmen's last verified-feasible B for sum-rate comparison
    B_cache_for_sr = []

    for idx, s in enumerate(holdout_seeds):
        H, F = make_zhang26_channel_and_target(64, 4, seed=s)
        S_ref, ref_src, _, _ = compute_common_S_ref(F)
        S_thresh = S_ref * (10.0 ** (0.20 / 10.0))

        # Serial back-to-back evaluation on the exact same pinned physical core
        r_ours = solve_ours_end2end(F, eps_db_budget=0.05, n_starts=1)
        ours_hit = bool(r_ours['valid'] and r_ours['S_eq14'] <= S_thresh and r_ours['rel_err'] <= 1e-12)

        r_riem_je = run_steel_riem_lbfgs(F, S_thresh, T_max=T_max, mem=riem_mem, init_X="j_eye")
        r_riem_nr = run_steel_riem_lbfgs(F, S_thresh, T_max=T_max, mem=riem_mem, init_X="neg_rot")
        r_vc = run_steel_vec_chol(F, S_thresh, T_max=T_max, mu_init=vc_mu0, tol_r=1e-12)
        r_alm = run_steel_mf_alm(F, S_thresh, T_max=T_max, rho_0=alm_rho0, rho_mult=alm_rhomult)
        r_p_orig = run_pub_zhang26_alg1(F, S_thresh, T_max=T_max, tol_r=1e-11)
        r_p_1e12 = run_pub_zhang26_alg1(F, S_thresh, T_max=T_max, tol_r=1e-12)

        B_nom, _ = build_nominal_B_and_b(F)
        S_nom_eq14 = verify_delivery_eq14(B_nom, F)['S_eq14']

        B_cache_for_sr.append(dict(
            seed=s, H=H, B_nom=B_nom, S_nom=S_nom_eq14,
            B_ours=r_ours['B'], ours_hit=ours_hit,
            steel_B=dict(
                Steel_RiemLBFGS_j_eye=r_riem_je['last_feasible_B'],
                Steel_RiemLBFGS_neg_rot=r_riem_nr['last_feasible_B'],
                Steel_VecChol=r_vc['last_feasible_B'],
                Steel_MFALM=r_alm['last_feasible_B'],
            ),
            steel_hit=dict(
                Steel_RiemLBFGS_j_eye=r_riem_je['hit'],
                Steel_RiemLBFGS_neg_rot=r_riem_nr['hit'],
                Steel_VecChol=r_vc['hit'],
                Steel_MFALM=r_alm['hit'],
            ),
        ))

        def _pack(r, extra=None):
            d = dict(
                raw_elapsed_s=_json_num(r['raw_elapsed_s']),
                censored_elapsed_s=_json_num(r['elapsed_s']),
                hit=bool(r['hit']),
                status=r['status'],
                S_eq14=_json_num(r['S_eq14']),
                rel_err=_json_num(r['rel_err']),
                norm_B=_json_num(r['norm_B']),
                max_b=_json_num(r['max_b']),
            )
            if extra:
                d.update(extra)
            return d

        rec = dict(
            seed=s,
            S_nom=float(S_nom_eq14),
            S_ref=float(S_ref),
            ref_src=ref_src,
            S_thresh=float(S_thresh),
            ours=dict(
                raw_elapsed_s=_json_num(r_ours['raw_elapsed_s']),
                hit=ours_hit,
                S_eq14=_json_num(r_ours['S_eq14']),
                delta_db=_json_num(10.0 * math.log10(r_ours['S_eq14'] / S_ref)) if r_ours['valid'] else None,
                rel_err=_json_num(r_ours['rel_err']),
                norm_B=_json_num(r_ours['norm_B']),
                max_b=_json_num(r_ours['max_b']),
                n_takagi_trunc=r_ours['n_takagi_trunc'],
                early_stopped_alt=r_ours['early_stopped_alt'],
            ),
            Pub_Zhang26_orig=_pack(r_p_orig, dict(hit_1e11=bool(r_p_orig['hit_1e11']), iters=r_p_orig['iters'])),
            Pub_Zhang26_1e12=_pack(r_p_1e12, dict(iters=r_p_1e12['iters'])),
            Steel_VecChol=_pack(r_vc, dict(iters=r_vc['iters'])),
            Steel_RiemLBFGS_j_eye=_pack(r_riem_je, dict(iters=r_riem_je['iters'])),
            Steel_RiemLBFGS_neg_rot=_pack(r_riem_nr, dict(iters=r_riem_nr['iters'])),
            Steel_MFALM=_pack(r_alm, dict(evals=r_alm['evals'])),
        )
        per_seed_records.append(rec)
        if (idx + 1) % 10 == 0 or idx == 0:
            print(f"  [Seed {s} ({idx+1}/{n_seeds})] Ours={r_ours['raw_elapsed_s']*1e3:.2f}ms (hit={ours_hit}) | "
                  f"Riem_jI={r_riem_je['raw_elapsed_s']*1e3:.1f}ms ({r_riem_je['status']}) | "
                  f"Riem_nr={r_riem_nr['raw_elapsed_s']*1e3:.1f}ms ({r_riem_nr['status']}) | "
                  f"VC={r_vc['status']} | ALM={r_alm['status']} | Pub12={r_p_1e12['status']}(it={r_p_1e12['iters']})", flush=True)

    # 2. Aggregate primary speedup statistics (simultaneous Bonferroni M=6 across ALL 6 baselines!)
    t_ours = np.array([r['ours']['raw_elapsed_s'] for r in per_seed_records], dtype=np.float64)
    ours_hits = int(sum(r['ours']['hit'] for r in per_seed_records))
    baselines = ["Pub_Zhang26_orig", "Pub_Zhang26_1e12", "Steel_VecChol",
                 "Steel_RiemLBFGS_j_eye", "Steel_RiemLBFGS_neg_rot", "Steel_MFALM"]
    speedup_summary = {}
    for bname in baselines:
        tb = np.array([r[bname]['censored_elapsed_s'] for r in per_seed_records], dtype=np.float64)
        bhits = int(sum(r[bname]['hit'] for r in per_seed_records))
        status_counts = {}
        for r in per_seed_records:
            st_k = r[bname]['status']
            status_counts[st_k] = status_counts.get(st_k, 0) + 1
        stats = paired_speedup_stats(tb, t_ours, bonferroni_M=6, n_boot=5000, seed=20261205)
        stats["hit_count"] = bhits
        stats["hit_rate"] = float(bhits / n_seeds)
        stats["is_censored_lower_bound"] = bool(bhits < n_seeds)
        stats["status_counts"] = status_counts
        stats["base_censored_median_ms"] = float(np.median(tb) * 1e3)
        stats["ours_median_ms"] = float(np.median(t_ours) * 1e3)
        both_mask = np.array([r['ours']['hit'] and r[bname]['hit'] for r in per_seed_records], dtype=bool)
        stats["both_hit_count"] = int(np.sum(both_mask))
        if int(np.sum(both_mask)) >= 2:
            stats["both_hit_subset"] = paired_speedup_stats(tb[both_mask], t_ours[both_mask], bonferroni_M=6, n_boot=5000, seed=20261207)
        else:
            stats["both_hit_subset"] = None
        speedup_summary[bname] = stats

    # Primary Verdict: EXACTLY 2 rules matching GATES.md §4!
    # Rule 2 takes MIN of BOTH point estimates AND simultaneous CI lower bounds across ALL 4 steelmen!
    pub_keys = ["Pub_Zhang26_orig", "Pub_Zhang26_1e12"]
    steel_keys = ["Steel_VecChol", "Steel_RiemLBFGS_j_eye", "Steel_RiemLBFGS_neg_rot", "Steel_MFALM"]
    pub_min_gm = min(speedup_summary[k]['gmean'] for k in pub_keys)
    pub_min_ci = min(speedup_summary[k]['gmean_ci_lo'] for k in pub_keys)
    steel_fastest_gm_key = min(steel_keys, key=lambda k: speedup_summary[k]['gmean'])
    steel_worst_ci_key = min(steel_keys, key=lambda k: speedup_summary[k]['gmean_ci_lo'])
    steel_min_gm = speedup_summary[steel_fastest_gm_key]['gmean']
    steel_min_ci = speedup_summary[steel_worst_ci_key]['gmean_ci_lo']

    rule1_A = bool((ours_hits == n_seeds) and (pub_min_gm >= 2.0) and (pub_min_ci >= 1.5))
    rule2_A = bool((ours_hits == n_seeds) and (steel_min_gm >= 2.0) and (steel_min_ci >= 1.5))
    pass_primary_A = bool(rule1_A and rule2_A)

    rule1_S = bool((ours_hits == n_seeds) and (pub_min_gm >= 5.0) and (pub_min_ci >= 4.0))
    rule2_S = bool((ours_hits == n_seeds) and (steel_min_gm >= 5.0) and (steel_min_ci >= 4.0))
    pass_primary_S = bool(rule1_S and rule2_S)

    primary_summary = dict(
        card_id="I-20261205-g09",
        mode="holdout",
        script_md5=script_md5,
        host=platform.node(),
        python=sys.version.split()[0],
        numpy=np.__version__,
        n_seeds=n_seeds,
        seeds_range=[holdout_seeds[0], holdout_seeds[-1]],
        frozen_config=FROZEN_HOLDOUT_CFG,
        verdicts=dict(
            PASS_PRIMARY=pass_primary_A,
            PASS_PRIMARY_A=pass_primary_A,
            PASS_PRIMARY_S=pass_primary_S,
        ),
        primary_verdict_details=dict(
            ours_hits=ours_hits,
            ours_median_ms=float(np.median(t_ours) * 1e3),
            ours_max_delta_db=_json_num(max(r['ours']['delta_db'] for r in per_seed_records if r['ours']['delta_db'] is not None)),
            ours_max_rel_err=_json_num(max(r['ours']['rel_err'] for r in per_seed_records if r['ours']['rel_err'] is not None)),
            ours_total_takagi_truncs=int(sum(r['ours']['n_takagi_trunc'] for r in per_seed_records)),
            ours_early_stopped_count=int(sum(int(r['ours']['early_stopped_alt']) for r in per_seed_records)),
            pub_min_gmean=float(pub_min_gm),
            pub_min_ci_lo=float(pub_min_ci),
            steel_fastest_gm_key=steel_fastest_gm_key,
            steel_worst_ci_key=steel_worst_ci_key,
            steel_min_gmean=float(steel_min_gm),
            steel_min_ci_lo=float(steel_min_ci),
            rule1_pub_A=rule1_A, rule2_steel_A=rule2_A,
            rule1_pub_S=rule1_S, rule2_steel_S=rule2_S,
        ),
        speedup_by_baseline=speedup_summary,
        per_seed=per_seed_records,
    )

    # Write primary JSON BEFORE running secondary diagnostics!
    primary_path = os.path.join(out_dir, "summary_primary_I-20261205-g09.json")
    with open(primary_path, "w") as f:
        json.dump(primary_summary, f, indent=2, allow_nan=False)
    print(f"[HOLDOUT] Primary Verdict written -> {primary_path} | "
          f"PASS_PRIMARY={pass_primary_A}, PASS_PRIMARY_S={pass_primary_S}", flush=True)

    # Immediate stop on primary failure (GATES.md §5)
    if not pass_primary_A:
        full_path = os.path.join(out_dir, "summary_I-20261205-g09.json")
        primary_summary["SCOPE_READOUTS"] = dict(skipped_due_to_primary_fail=True, adversarial_unit_tests=unit_res)
        primary_summary["wall_time_s"] = float(time.perf_counter() - t_wall_start)
        with open(full_path, "w") as f:
            json.dump(primary_summary, f, indent=2, allow_nan=False)
        print(f"[HOLDOUT] Primary FAILED -> skipped secondary diagnostics per GATES §5 -> {full_path}", flush=True)
        return

    # 3. Anchor Normal-Point Sanity Check (GATES.md §5, Zhang'26 Fig. 6 nominal ~674 -> opt ~20-45)
    S_nom_vals = np.array([r['S_nom'] for r in per_seed_records])
    S_ours_vals = np.array([r['ours']['S_eq14'] for r in per_seed_records])
    anchor_sanity = dict(
        nominal_S_median=float(np.median(S_nom_vals)),
        nominal_S_mean=float(np.mean(S_nom_vals)),
        ours_S_median=float(np.median(S_ours_vals)),
        ours_S_mean=float(np.mean(S_ours_vals)),
        sensitivity_reduction_median_x=float(np.median(S_nom_vals / S_ours_vals)),
    )

    # 4. SCOPE_READOUT A: Drifted MU-MISO Sum-Rate (ALL 4 steelmen cached, simultaneous M=4 CI!)
    print(f"[HOLDOUT] Running Drifted MU-MISO Sum-Rate ({n_seeds} channels x {n_mc_drift} paired draws, 4 steelmen)...", flush=True)
    sum_rate_readouts = dict(fastest_steelman_key=steel_fastest_gm_key)
    for sigma in (0.01, 0.03, 0.05):
        sr_nom_4, sr_ours_4 = [], []
        diff_nom_4, diff_nom_1 = [], []
        diff_steel_4 = {k: [] for k in steel_keys}
        diff_steel_1 = {k: [] for k in steel_keys}
        diff_steel_bh_4 = {k: [] for k in steel_keys}
        missing_feas = {k: 0 for k in steel_keys}

        for item in B_cache_for_sr:
            s = item['seed']; H = item['H']; B_nom = item['B_nom']; B_ours = item['B_ours']
            rng = np.random.default_rng(90000 + int(round(sigma * 1000)) * 1000 + s)
            P = B_nom.shape[0]; NC = P * (P + 1) // 2
            g_draws = rng.normal(0.0, sigma, size=(n_mc_drift, NC))
            sn4, so4, sn1, so1 = [], [], [], []
            # Evaluate Ours & Nominal on paired draws
            dB_list = [b_vec_to_B(g, P) for g in g_draws]
            for dB in dB_list:
                vn4, vn1 = eval_mu_miso_sum_rate_physical_both(H, B_nom + dB, 4, snr_db=10.0)
                vo4, vo1 = eval_mu_miso_sum_rate_physical_both(H, B_ours + dB, 4, snr_db=10.0)
                sn4.append(vn4); so4.append(vo4); sn1.append(vn1); so1.append(vo1)
            mn4, mo4, mn1, mo1 = float(np.mean(sn4)), float(np.mean(so4)), float(np.mean(sn1)), float(np.mean(so1))
            sr_nom_4.append(mn4); sr_ours_4.append(mo4)
            diff_nom_4.append(mo4 - mn4); diff_nom_1.append(mo1 - mn1)

            # Evaluate ALL 4 steelmen on exact same paired draws (using last verified-feasible B!)
            for sk in steel_keys:
                B_st = item['steel_B'][sk]
                if B_st is None:
                    missing_feas[sk] += 1
                    continue
                st4_l, st1_l = [], []
                for dB in dB_list:
                    vs4, vs1 = eval_mu_miso_sum_rate_physical_both(H, B_st + dB, 4, snr_db=10.0)
                    st4_l.append(vs4); st1_l.append(vs1)
                ms4, ms1 = float(np.mean(st4_l)), float(np.mean(st1_l))
                diff_steel_4[sk].append(mo4 - ms4)
                diff_steel_1[sk].append(mo1 - ms1)
                if item['ours_hit'] and item['steel_hit'][sk]:
                    diff_steel_bh_4[sk].append(mo4 - ms4)

        nom_ci_4 = paired_diff_ci(diff_nom_4, bonferroni_M=1)
        steel_sr_stats = {}
        for sk in steel_keys:
            steel_sr_stats[sk] = dict(
                missing_feasible_count=missing_feas[sk],
                radiated_10dB_all_feas=paired_diff_ci(diff_steel_4[sk], bonferroni_M=4) if len(diff_steel_4[sk]) >= 2 else None,
                radiated_10dB_both_hit=paired_diff_ci(diff_steel_bh_4[sk], bonferroni_M=4) if len(diff_steel_bh_4[sk]) >= 2 else None,
                uncomp_passive_all_feas=paired_diff_ci(diff_steel_1[sk], bonferroni_M=4) if len(diff_steel_1[sk]) >= 2 else None,
            )
        min_noninf_ci_lo = min(
            steel_sr_stats[sk]['radiated_10dB_all_feas']['ci_lo']
            for sk in steel_keys if steel_sr_stats[sk]['radiated_10dB_all_feas'] is not None
        )
        sum_rate_readouts[f"sigma_{sigma:.2f}"] = dict(
            mean_nom_radiated_10dB=float(np.mean(sr_nom_4)),
            mean_ours_radiated_10dB=float(np.mean(sr_ours_4)),
            ours_minus_nom_radiated_10dB=nom_ci_4,
            ours_minus_nom_uncomp_passive=paired_diff_ci(diff_nom_1, bonferroni_M=1),
            ours_minus_steelmen_simultaneous_M4=steel_sr_stats,
            pass_vs_nom_ge_030=bool(nom_ci_4['mean'] >= 0.30 and nom_ci_4['ci_lo'] > 0.30),
            pass_noninf_all4_ge_m020=bool(min_noninf_ci_lo >= -0.20),
        )

    # 5. SCOPE_READOUT B: Scaling at N=32, 128, 256 (holdout seeds 3000+)
    print("[HOLDOUT] Running scaling readout at N=32, 128, 256...", flush=True)
    scaling_readouts = {}
    for (Nn, Kk, T_sc, n_sc) in ((32, 4, 3.0, 10), (128, 8, 15.0, 10), (256, 8, 20.0, 5)):
        to_l, tr_je_l, tr_nr_l, oh, rh_je, rh_nr = [], [], [], 0, 0, 0
        for s in range(3000, 3000 + n_sc):
            _, Fsc = make_zhang26_channel_and_target(Nn, Kk, seed=s)
            S_ref_sc, _, _, _ = compute_common_S_ref(Fsc)
            S_th_sc = S_ref_sc * (10.0 ** (0.20 / 10.0))
            o_sc = solve_ours_end2end(Fsc, eps_db_budget=0.05, n_starts=1)
            r_je_sc = run_steel_riem_lbfgs(Fsc, S_th_sc, T_max=T_sc, mem=riem_mem, init_X="j_eye")
            r_nr_sc = run_steel_riem_lbfgs(Fsc, S_th_sc, T_max=T_sc, mem=riem_mem, init_X="neg_rot")
            o_ok = bool(o_sc['valid'] and o_sc['S_eq14'] <= S_th_sc and o_sc['rel_err'] <= 1e-12)
            oh += int(o_ok); rh_je += int(r_je_sc['hit']); rh_nr += int(r_nr_sc['hit'])
            to_l.append(o_sc['raw_elapsed_s'])
            tr_je_l.append(r_je_sc['elapsed_s'])
            tr_nr_l.append(r_nr_sc['elapsed_s'])
        st_je = paired_speedup_stats(tr_je_l, to_l, bonferroni_M=2, n_boot=5000, seed=20261208)
        st_nr = paired_speedup_stats(tr_nr_l, to_l, bonferroni_M=2, n_boot=5000, seed=20261209)
        scaling_readouts[f"N{Nn}_K{Kk}"] = dict(
            n_seeds=n_sc, ours_hits=oh, ours_median_ms=float(np.median(to_l) * 1e3),
            vs_riem_j_eye=dict(hits=rh_je, base_median_ms=float(np.median(tr_je_l) * 1e3), **st_je),
            vs_riem_neg_rot=dict(hits=rh_nr, base_median_ms=float(np.median(tr_nr_l) * 1e3), **st_nr),
        )

    # 6. SCOPE_READOUT C: Conditioning distributions across all 50 holdout seeds
    def _dist(arr):
        a = np.array([x for x in arr if x is not None], dtype=np.float64)
        return dict(n=int(len(a)), median=float(np.median(a)), p90=float(np.percentile(a, 90)), max=float(np.max(a)))

    conditioning_readouts = dict(
        ours_norm_B=_dist([r['ours']['norm_B'] for r in per_seed_records]),
        ours_max_b=_dist([r['ours']['max_b'] for r in per_seed_records]),
        riem_j_eye_norm_B=_dist([r['Steel_RiemLBFGS_j_eye']['norm_B'] for r in per_seed_records]),
        riem_j_eye_max_b=_dist([r['Steel_RiemLBFGS_j_eye']['max_b'] for r in per_seed_records]),
        riem_neg_rot_norm_B=_dist([r['Steel_RiemLBFGS_neg_rot']['norm_B'] for r in per_seed_records]),
        riem_neg_rot_max_b=_dist([r['Steel_RiemLBFGS_neg_rot']['max_b'] for r in per_seed_records]),
    )

    # 7. SCOPE_READOUT D: Sparse Topology Gradient + Eq. (14) Loop Cross-Check (strictly AFTER main race!)
    sparse_res = run_sparse_gradient_scope_readout(N=64, K=4, seed=1000)

    primary_summary["SCOPE_READOUTS"] = dict(
        adversarial_unit_tests=unit_res,
        all_10_unit_tests_passed=bool(all_unit_pass),
        anchor_normal_point_sanity=anchor_sanity,
        drifted_sum_rate=sum_rate_readouts,
        scaling=scaling_readouts,
        conditioning=conditioning_readouts,
        sparse_gradient=sparse_res,
    )
    primary_summary["wall_time_s"] = float(time.perf_counter() - t_wall_start)

    full_path = os.path.join(out_dir, "summary_I-20261205-g09.json")
    with open(full_path, "w") as f:
        json.dump(primary_summary, f, indent=2, allow_nan=False)
    print(f"[HOLDOUT] ALL DONE in {primary_summary['wall_time_s']:.1f}s! "
          f"PASS_PRIMARY={pass_primary_A}, PASS_PRIMARY_S={pass_primary_S} -> {full_path}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["dev", "holdout"], required=True)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    if args.mode == "dev":
        run_dev_mode(args.out_dir)
    else:
        run_holdout_mode(args.out_dir)
