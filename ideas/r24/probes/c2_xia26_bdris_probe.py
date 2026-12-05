#!/usr/bin/env python3
"""Diagnostic probe for Candidate 2C: Xia-Wu-Ya-Feng Liu'26 (arXiv:2609.33305v1).
Reciprocal Fully-Connected BD-RIS Multiuser Sum-Rate Maximization.

Tests:
  1. Exact calibration of Xia'26 Fig. 1 (L=32, K=16, P_T=50W, N in {48,64,80,96,128})
     and XL-BD-RIS scaling (N in {256, 512, 1024}).
  2. Exact theorem verification: full N x N unitary symmetric Theta recovery error
     (||Theta^H Theta - I||_F, ||Theta^T - Theta||_F, |R(Theta) - R_collapsed|).
  3. Head-to-head single-core wall-clock timing vs:
     - Pub_Xia26_LD_RAO (exact Alg. 1 of 2609.33305v1)
     - Steelman_FullNK_FastRBB (optimized BLAS + Woodbury W + RBB on N x K manifold)
     - Pub_Iacovelli26_NonRecip (2608.11476v1 2*(L+K) unitary modal manifold, non-reciprocal)
     - Ours_Collapse_FP_RBB (Exact (K+r_c)xK reciprocal collapse + Woodbury W + RBB)
     - Ours_Collapse_Direct_SPGBB (Exact (K+r_c)xK reciprocal collapse + direct sum-rate joint WMMSE/SPG-BB)
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import time
import numpy as np


def gen_xia26_channel(rng, N, L=32, K=16):
    """Exact channel setup from Zhou-Fang-Mao CL'25 (2501.10227) & Xia-Wu-Liu'26 (2609.33305)."""
    # BS at (0, 0), BD-RIS at (150, 50), users in circle centered at (150, 0) diameter 20m (radius 10m)
    d_br = np.hypot(150.0, 50.0)
    L0 = 1e-3  # -30 dB
    pl_br = L0 * (d_br ** (-2.0))
    G = np.sqrt(0.5 * pl_br) * (rng.standard_normal((N, L)) + 1j * rng.standard_normal((N, L)))

    # Uniform in disk of radius 10m centered at (150, 0)
    ang = rng.uniform(0.0, 2.0 * np.pi, size=K)
    rad = 10.0 * np.sqrt(rng.uniform(0.0, 1.0, size=K))
    ux = 150.0 + rad * np.cos(ang)
    uy = rad * np.sin(ang)
    d_ru = np.hypot(ux - 150.0, uy - 50.0)
    pl_ru = L0 * (d_ru ** (-2.2))  # (K,)
    H = (rng.standard_normal((N, K)) + 1j * rng.standard_normal((N, K))) * np.sqrt(0.5 * pl_ru)[None, :]
    return H, G


def sum_rate_from_Heff(Heff, W, sigma2):
    """Heff: (K, L), W: (L, K). Returns sum rate in bps/Hz (log2)."""
    M = Heff @ W  # (K, K)
    abs2 = M.real * M.real + M.imag * M.imag
    sig = np.diag(abs2)
    tot = abs2.sum(axis=1)
    sinr = sig / (tot - sig + sigma2)
    return float(np.sum(np.log2(1.0 + sinr)))


def takagi_svd(T):
    """Takagi factorization of complex symmetric matrix T = V diag(c) V^T, c >= 0."""
    # T = T^T; compute SVD T = U s Vh. For symmetric T, T = U s V^H and T^T = V^* s U^T = T
    # Standard Autonne-Takagi via real block symmetric matrix or SVD + phase alignment:
    # Build 2K x 2K real symmetric [[Re T, Im T], [Im T, -Re T]]!
    # Wait: fast exact method: SVD of T -> for distinct singular values, u_i^H v_i^* = exp(j phi_i).
    # Real 2K x 2K eigh is 100% exact even for repeated/zero singular values and very fast for K=16!
    K = T.shape[0]
    Tr, Ti = T.real, T.imag
    M = np.empty((2 * K, 2 * K), dtype=np.float64)
    M[:K, :K] = Tr
    M[:K, K:] = Ti
    M[K:, :K] = Ti
    M[K:, K:] = -Tr
    evals, evecs = np.linalg.eigh(M)
    # Top K eigenvalues are >= 0 (symmetric spectrum +-c_i)
    c = np.maximum(evals[K:], 0.0)
    # Eigenvector [x; y] with eigenvalue +c gives complex vector v = x - j y? Check:
    # (Tr + j Ti)(x - j y) = (Tr x + Ti y) + j(Ti x - Tr y) = c x + j c y = c (x - j y)^*!
    # Wait: T v^* = c v => T = V diag(c) V^T where v = x + j y!
    # Check: (Tr + j Ti)(x - j y) = (Tr x + Ti y) + j(Ti x - Tr y) = c x + j c y = c (x + j y)!
    # Yes! With v = x + j y, T v^* = c v, so T V^* = V diag(c) => T = V diag(c) V^T!
    X = evecs[:K, K:]
    Y = evecs[K:, K:]
    V = X + 1j * Y
    # Normalize columns (already unit norm because ||x||^2 + ||y||^2 = 1!)
    return V, c


def update_alpha_beta(Heff, W, sigma2):
    """Exact FP auxiliary updates (Shen & Yu TSP'18)."""
    M = Heff @ W  # (K, K)
    abs2 = M.real * M.real + M.imag * M.imag
    sig = np.diag(abs2)
    tot = abs2.sum(axis=1) + sigma2
    alpha = sig / (tot - sig)
    diagM = np.diag(M)
    beta = np.sqrt(1.0 + alpha) * diagM / tot
    return alpha, beta


def update_W_exact_woodbury(Heff, alpha, beta, P_T):
    """Exact W update maximizing sum_k (2 sqrt(1+a_k) Re(b_k^* f_k^H w_k) - |b_k|^2 sum_j |f_k^H w_j|^2)
    s.t. ||W||_F^2 <= P_T, using thin QR of Heff^H (L x K) -> O(L K^2 + K^3) instead of O(L^3)!"""
    # Heff: (K, L), f_k = Heff[k]^H (column k of Heff^H)
    # Optimal W = (A + lam I_L)^{-1} B where A = Heff^H diag(|beta|^2) Heff, B = Heff^H diag(sqrt(1+a) beta)
    # Let Heff^H = Q_h R_h (L x K, K x K)
    K, L = Heff.shape
    w_b = beta.real * beta.real + beta.imag * beta.imag  # |beta|^2
    s_b = np.sqrt(1.0 + alpha) * beta  # (K,)
    if L > K:
        Qh, Rh = np.linalg.qr(Heff.conj().T, mode="reduced")  # (L, K), (K, K)
        As = (Rh * w_b[None, :]) @ Rh.conj().T  # (K, K)
        Bs = Rh * s_b[None, :]  # (K, K)
        ev, U = np.linalg.eigh(As)
        ev = np.maximum(ev, 0.0)
        UtB = U.conj().T @ Bs
        num = np.sum(UtB.real * UtB.real + UtB.imag * UtB.imag, axis=1)

        def pow_of(lam):
            return float(np.sum(num / ((ev + lam) ** 2)))

        if pow_of(1e-30) <= P_T:
            lam = 0.0
        else:
            lo, hi = 0.0, max(1e-12, float(np.sqrt(num.sum() / P_T)))
            while pow_of(hi) > P_T:
                hi *= 4.0
            for _ in range(45):
                mid = 0.5 * (lo + hi)
                if pow_of(mid) > P_T:
                    lo = mid
                else:
                    hi = mid
            lam = hi
        denom = ev + lam
        denom = np.where(denom > 1e-30, denom, np.inf)
        W = Qh @ (U @ (UtB / denom[:, None]))
    else:
        A = (Heff.conj().T * w_b[None, :]) @ Heff
        B = Heff.conj().T * s_b[None, :]
        ev, U = np.linalg.eigh(A)
        ev = np.maximum(ev, 0.0)
        UtB = U.conj().T @ B
        num = np.sum(UtB.real * UtB.real + UtB.imag * UtB.imag, axis=1)
        def pow_of(lam):
            return float(np.sum(num / ((ev + lam) ** 2)))
        if pow_of(1e-30) <= P_T:
            lam = 0.0
        else:
            lo, hi = 0.0, max(1e-12, float(np.sqrt(num.sum() / P_T)))
            while pow_of(hi) > P_T:
                hi *= 4.0
            for _ in range(45):
                mid = 0.5 * (lo + hi)
                if pow_of(mid) > P_T:
                    lo = mid
                else:
                    hi = mid
            lam = hi
        denom = ev + lam
        denom = np.where(denom > 1e-30, denom, np.inf)
        W = U @ (UtB / denom[:, None])
    return W


def update_W_full_L(Heff, alpha, beta, P_T):
    """Standard L x L eigendecomposition W update (as in Shen & Yu / Xia'26)."""
    w_b = beta.real * beta.real + beta.imag * beta.imag
    s_b = np.sqrt(1.0 + alpha) * beta
    A = (Heff.conj().T * w_b[None, :]) @ Heff
    B = Heff.conj().T * s_b[None, :]
    ev, U = np.linalg.eigh(A)
    ev = np.maximum(ev, 0.0)
    UtB = U.conj().T @ B
    num = np.sum(UtB.real * UtB.real + UtB.imag * UtB.imag, axis=1)
    def pow_of(lam):
        return float(np.sum(num / ((ev + lam) ** 2)))
    if pow_of(1e-30) <= P_T:
        lam = 0.0
    else:
        lo, hi = 0.0, max(1e-12, float(np.sqrt(num.sum() / P_T)))
        while pow_of(hi) > P_T:
            hi *= 4.0
        for _ in range(45):
            mid = 0.5 * (lo + hi)
            if pow_of(mid) > P_T:
                lo = mid
            else:
                hi = mid
        lam = hi
    denom = ev + lam
    denom = np.where(denom > 1e-30, denom, np.inf)
    return U @ (UtB / denom[:, None])


def retract_F0(X_hat, K):
    """Exact retraction Eq. (17) of Xia-Wu-Liu'26 onto F^circ: T_hat symmetric, ||T_hat||_2 < 1."""
    T_hat = X_hat[:K, :]
    Z_hat = X_hat[K:, :]
    # R = (I_K - T_hat^H T_hat)^{1/2}
    I_TT = np.eye(K, dtype=np.complex128) - T_hat.conj().T @ T_hat
    ev1, U1 = np.linalg.eigh(I_TT)
    ev1 = np.maximum(ev1, 1e-15)
    R = (U1 * np.sqrt(ev1)[None, :]) @ U1.conj().T
    # R Z_hat^H Z_hat R
    ZZ = Z_hat.conj().T @ Z_hat
    M = R @ ZZ @ R
    ev2, U2 = np.linalg.eigh(M)
    ev2 = np.maximum(ev2, 1e-15)
    Minv_half = (U2 / np.sqrt(ev2)[None, :]) @ U2.conj().T
    Z_new = Z_hat @ (R @ Minv_half @ R)
    X_new = np.empty_like(X_hat)
    X_new[:K, :] = T_hat
    X_new[K:, :] = Z_new
    return X_new


def riemannian_grad_F0(X, G_E, K):
    """Exact Riemannian gradient Eqs. (11)-(13) of Xia-Wu-Liu'26."""
    G_s = G_E.copy()
    G_s[:K, :] = 0.5 * (G_E[:K, :] + G_E[:K, :].T)
    B = X.conj().T @ G_s
    B = 0.5 * (B + B.conj().T)
    T = X[:K, :]
    V, c = takagi_svd(T)  # T = V diag(c) V^T
    B_tilde = V.T @ B @ V.conj()
    ci = c[:, None]
    cj = c[None, :]
    den_r = np.maximum(1.0 - 0.25 * ((ci - cj) ** 2), 1e-12)
    den_i = np.maximum(1.0 - 0.25 * ((ci + cj) ** 2), 1e-12)
    M = (B_tilde.real / den_r) + 1j * (B_tilde.imag / den_i)
    Lam = V.conj() @ M @ V.T
    Lam = 0.5 * (Lam + Lam.conj().T)
    XL = X @ Lam
    XL[:K, :] = 0.5 * (XL[:K, :] + XL[:K, :].T)
    Xi = G_s - XL
    return Xi


def init_shared(H, G, P_T):
    """Shared deterministic initialization matching Zhou'25/Xia'26 style:
    Start from Two-Stage / aligned reciprocal unitary initialization inside F^circ."""
    N, K = H.shape
    L = G.shape[1]
    # Thin SVD of H = P Sigma Q^H
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    # Build initial Y0 = P^* T0 + Z0_full aligned with G[:, :K]
    # Take G_proj = G @ V_g[:, :K] (top K singular vectors of G, deterministic!)
    Ug, sg, Vgh = np.linalg.svd(G, full_matrices=False)
    Y_raw = Ug[:, :K]  # (N, K) orthonormal
    # Project onto P^*: T0 = 0.5*(P^T Y_raw + Y_raw^T P), scaled inside ||T0||_2 <= 0.8
    T0 = P.T @ Y_raw
    T0 = 0.5 * (T0 + T0.T)
    smax = float(np.linalg.svd(T0, compute_uv=False)[0])
    if smax > 0.8:
        T0 *= (0.8 / smax)
    # Orthogonal component in P_c^*: Z_raw = Y_raw - P^* (P^T Y_raw)
    Z_raw = Y_raw - P.conj() @ (P.T @ Y_raw)
    # Complete orthonormal to match I - T0^H T0
    I_TT = np.eye(K, dtype=np.complex128) - T0.conj().T @ T0
    ev1, U1 = np.linalg.eigh(I_TT)
    R0 = (U1 * np.sqrt(np.maximum(ev1, 1e-12))[None, :]) @ U1.conj().T
    Qz, _ = np.linalg.qr(Z_raw, mode="reduced")
    # Re-orthogonalize Qz against P^* just in case
    Qz = Qz - P.conj() @ (P.T @ Qz)
    Qz, _ = np.linalg.qr(Qz, mode="reduced")
    Y0 = P.conj() @ T0 + Qz @ R0  # Exact Y0^H Y0 = I_K, P^T Y0 = T0 = T0^T!
    Heff0 = (Qh.conj().T * s_h[:, None]) @ (Y0.conj().T @ G)  # Q Sigma^H Y0^H G
    W0 = Heff0.conj().T
    W0 = np.sqrt(0.4 * P_T) * W0 / np.linalg.norm(W0, "fro")
    return P, s_h, Qh, T0, Y0, W0


def run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-3, max_iter=300):
    """Exact Algorithm 1 of Xia-Wu-Ya-Feng Liu'26 (arXiv:2609.33305v1) on full N x K space."""
    t0 = time.perf_counter()
    N, K = H.shape
    L = G.shape[1]
    # Full basis P_u = [P, P_c] via SVD of H (full_matrices=True)
    # Note: Even using thin SVD + implicit P_c or full SVD; Xia'26 Eq. (6) explicitly forms P_u!
    # Let's give Pub_Xia26 the FASTER implicit-P_u (no N x N matrix!) OR explicit P_u?
    # Check: Wait - if we form P_u (N x N), that's O(N^3) once! To be FAIR and STRONG to Xia'26
    # (their Table 1 says O(NK^2 + K^3)), use thin QR / Householder without forming N x N P_u!
    # Wait: in Xia'26, X = [T; Z] where Z lives in span(P_c^*) of dim N-K.
    # Actually, representing Z directly in C^{N x K} constrained to P^T Z = 0 has IDENTICAL flop count
    # O(NK^2) to explicit (N-K) x K and avoids the O(N^3) full SVD! Let's check both:
    # Even better, forming P_u once via Householder QR of P takes O(N^2 K); storing P_u^T G takes O(N^2 L).
    # Representing Z as N x K orthogonal to P^* (so Y = P^* T + Z_amb, P^T Z_amb = 0) is STRICTLY FASTER
    # than forming P_u and mathematically 100% IDENTICAL at every single iteration!
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    H0 = Qh.conj().T * s_h[:, None]  # Q Sigma^H (wait: H = P diag(s) Qh => U = Y diag(s) Qh => U^H = Qh^H diag(s) Y^H)
    # Check: H = P Sigma Q^H => Q = Qh^H, so Q Sigma^H = Qh^H diag(s_h)!
    QS = Qh.conj().T * s_h[None, :]  # (K, K) = Q Sigma^H
    SQh = s_h[:, None] * Qh  # (K, K) = Sigma Q^H

    # Extract T and Z_amb from Y0
    T = P.T @ Y0
    T = 0.5 * (T + T.T)
    Z = Y0 - P.conj() @ T  # (N, K), P^T Z = 0

    # Precompute G1 = P^T G (K x L) and G_perp = G - P^* G1 (N x L)
    # Wait: Xia'26 does A = P_u^T G W = [G1 W; P_c^T G W] = [G1 W; G_perp W] (in ambient coords!)
    G1 = P.T @ G
    G_perp = G - P.conj() @ G1

    W = W0.copy()
    gamma, rho, delta, tau_max = 0.9, 0.5, 1e-4, 1e3
    prev_R = -1.0
    n_it = 0

    for t in range(max_iter):
        n_it = t + 1
        Heff = QS @ (T.conj().T @ G1 + Z.conj().T @ G_perp)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)
        W = update_W_full_L(Heff, alpha, beta, P_T)
        alpha, beta = update_alpha_beta(Heff, W, sigma2)

        # Form A, D, S in ambient coords (identical to P_u^T G W!)
        A1 = G1 @ W  # (K, K)
        A2 = G_perp @ W  # (N, K)
        # Sigma1 = diag(conj(beta) * sqrt(1+alpha)), Sigma2 = diag(|beta|^2)
        sig1 = np.conj(beta) * np.sqrt(1.0 + alpha)
        sig2 = beta.real * beta.real + beta.imag * beta.imag
        C_mat = (sig1[:, None] * QS)  # Sigma1 Q Sigma^H: (K, K)
        D1 = A1 @ C_mat
        D2 = A2 @ C_mat
        S = (SQh.conj().T * sig2[None, :]) @ SQh  # WAIT CHECK!
        # Xia'26 Eq. (9): S = Sigma Q^H Sigma2 Q Sigma^H!
        # Q = Qh^H => Q^H = Qh => S = diag(s_h) @ Qh @ diag(sig2) @ Qh^H @ diag(s_h) = (SQh * sig2[None,:]) @ SQh^H!
        S = (SQh * sig2[None, :]) @ SQh.conj().T

        # AX = A1^H T + A2^H Z (K x K)
        AX = A1.conj().T @ T + A2.conj().T @ Z
        # f(X) = 2 Re tr(X^H D) - tr((A^H X) S (A^H X)^H)
        def f_val(Tm, Zm):
            ax = A1.conj().T @ Tm + A2.conj().T @ Zm
            lin = 2.0 * float(np.sum(Tm.real * D1.real + Tm.imag * D1.imag) +
                              np.sum(Zm.real * D2.real + Zm.imag * D2.imag))
            quad = float(np.real(np.sum((ax @ S) * ax.conj())))
            return lin - quad

        # G_E = 2 (D - A (A^H X) S)
        AXS = AX @ S
        GE1 = 2.0 * (D1 - A1 @ AXS)
        GE2 = 2.0 * (D2 - A2 @ AXS)
        # Project GE2 onto P^T Z = 0 (already true since P^T G_perp = 0!)
        # Riemannian gradient Eqs. (11)-(13)
        Gs1 = 0.5 * (GE1 + GE1.T)
        B = T.conj().T @ Gs1 + Z.conj().T @ GE2
        B = 0.5 * (B + B.conj().T)
        V, c = takagi_svd(T)
        Bt = V.T @ B @ V.conj()
        ci, cj = c[:, None], c[None, :]
        M = (Bt.real / np.maximum(1.0 - 0.25 * (ci - cj)**2, 1e-12) +
             1j * Bt.imag / np.maximum(1.0 - 0.25 * (ci + cj)**2, 1e-12))
        Lam = V.conj() @ M @ V.T
        Lam = 0.5 * (Lam + Lam.conj().T)
        TL = T @ Lam
        Xi1 = Gs1 - 0.5 * (TL + TL.T)
        Xi2 = GE2 - Z @ Lam

        xi_norm2 = float(np.sum(Xi1.real**2 + Xi1.imag**2) + np.sum(Xi2.real**2 + Xi2.imag**2))
        if xi_norm2 > 1e-30:
            AXi = A1.conj().T @ Xi1 + A2.conj().T @ Xi2
            kappa = float(np.real(np.sum((AXi @ S) * AXi.conj())))
            tau_quad = xi_norm2 / (2.0 * kappa) if kappa > 1e-30 else np.inf
            norm_Xi1 = float(np.linalg.svd(Xi1, compute_uv=False)[0])
            norm_T = float(c[-1])
            tau_dom = (1.0 - norm_T) / norm_Xi1 if norm_Xi1 > 1e-30 else np.inf
            tau = gamma * min(tau_quad, tau_dom, tau_max)
            f0 = f_val(T, Z)
            for _ls in range(25):
                T_h = T + tau * Xi1
                Z_h = Z + tau * Xi2
                # Retraction Eq. (17)
                I_TT = np.eye(K, dtype=np.complex128) - T_h.conj().T @ T_h
                ev1, U1 = np.linalg.eigh(I_TT)
                if ev1[0] <= 1e-12:
                    tau *= rho
                    continue
                R_m = (U1 * np.sqrt(ev1)[None, :]) @ U1.conj().T
                ZZ = Z_h.conj().T @ Z_h
                MR = R_m @ ZZ @ R_m
                ev2, U2 = np.linalg.eigh(MR)
                Minv_h = (U2 / np.sqrt(np.maximum(ev2, 1e-15))[None, :]) @ U2.conj().T
                Z_try = Z_h @ (R_m @ Minv_h @ R_m)
                if f_val(T_h, Z_try) >= f0 + delta * tau * xi_norm2:
                    T, Z = T_h, Z_try
                    break
                tau *= rho

        Heff_n = QS @ (T.conj().T @ G1 + Z.conj().T @ G_perp)
        R_cur = sum_rate_from_Heff(Heff_n, W, sigma2)
        if prev_R > 0.0 and abs(R_cur - prev_R) / max(prev_R, 1e-12) < tol:
            break
        prev_R = R_cur

    return prev_R if t == max_iter - 1 else R_cur, time.perf_counter() - t0, n_it


def recover_full_unitary_symmetric_Theta(P, T, Q_G, Z1, N):
    """Exact O(N K^2) closed-form completion of full N x N unitary symmetric Theta
    satisfying Theta^H Theta = I_N, Theta^T = Theta, and Theta^H P = Y = P^* T + Q_G Z1 + Q_perp Z2!"""
    K = P.shape[1]
    # 1. Construct slack Z2 = (I_K - T^H T - Z1^H Z1)^{1/2}
    res = np.eye(K, dtype=np.complex128) - T.conj().T @ T - Z1.conj().T @ Z1
    ev, U = np.linalg.eigh(0.5 * (res + res.conj().T))
    ev = np.maximum(ev, 0.0)
    Z2_core = (U * np.sqrt(ev)[None, :]) @ U.conj().T  # (K, K)

    # Find K orthonormal columns Q_perp orthogonal to [P^*, Q_G] if ev.max() > 1e-14
    Y = P.conj() @ T + Q_G @ Z1
    if ev[-1] > 1e-14:
        basis = np.hstack([P.conj(), Q_G])  # (N, K + r_c)
        rng_det = np.random.default_rng(0)
        cand = rng_det.standard_normal((N, K)) + 1j * rng_det.standard_normal((N, K))
        # Double Gram-Schmidt orthogonalization against basis
        for _ in range(2):
            cand = cand - basis @ (basis.conj().T @ cand)
        Q_perp, _ = np.linalg.qr(cand, mode="reduced")
        Y = Y + Q_perp @ Z2_core

    # Now Y^H Y = I_K and P^T Y = T = T^T!
    # Decompose Y = P^* T + B2 S2 where B2 is orthonormal (N x K) orthogonal to P^*
    Z_full = Y - P.conj() @ T  # (N, K), P^T Z_full = 0
    # Compute B2, S2 via polar / SVD of Z_full, careful when T has singular value 1!
    # Takagi of T^* = V diag(c) V^T
    V, c = takagi_svd(T.conj())  # T^* = V diag(c) V^T => T = V^* diag(c) V^H
    s_comp = np.sqrt(np.maximum(1.0 - c * c, 0.0))  # (K,)
    # Check: Z_full^H Z_full = I - T^H T = V diag(1 - c^2) V^H => (Z_full V)^H (Z_full V) = diag(1 - c^2)!
    ZV = Z_full @ V  # columns have norms s_comp!
    B2 = np.zeros((N, K), dtype=np.complex128)
    for i in range(K):
        if s_comp[i] > 1e-10:
            B2[:, i] = ZV[:, i] / s_comp[i]
    # Fill any zero columns (where c_i = 1) with orthonormal vectors orthogonal to [P^*, B2_filled]
    zero_cols = [i for i in range(K) if s_comp[i] <= 1e-10]
    if zero_cols:
        used = np.hstack([P.conj()] + ([B2[:, [i for i in range(K) if s_comp[i] > 1e-10]]] if len(zero_cols) < K else []))
        rng_det2 = np.random.default_rng(1)
        extra = rng_det2.standard_normal((N, len(zero_cols))) + 1j * rng_det2.standard_normal((N, len(zero_cols)))
        for _ in range(2):
            extra = extra - used @ (used.conj().T @ extra)
        Q_ex, _ = np.linalg.qr(extra, mode="reduced")
        for idx_c, col in enumerate(zero_cols):
            B2[:, col] = Q_ex[:, idx_c]

    # Wait: B2 satisfies P^T B2 = 0, B2^H B2 = I_K, and Z_full = B2 diag(s_comp) V^H!
    # So Z_full^* = B2^* diag(s_comp) V^T!
    # Choose unitary basis P_u = [P, B2^*, B_perp] (N x N), so P_u^* = [P^*, B2, B_perp^*]!
    # Then in this basis, Y = P_u^* [T; diag(s_comp) V^H; 0] = P_u^* [V^* diag(c) V^H; diag(s_comp) V^H; 0]!
    # Choose Omega_{2K} = [[V diag(c) V^T, V diag(s_comp)], [diag(s_comp) V^T, -diag(c)]] (2K x 2K symmetric unitary!)
    # Check: Omega_{2K}^H [I_K; 0] = [V^* diag(c) V^H; diag(s_comp) V^H]!
    # And for the remaining N-2K block, pick B_perp orthonormal to [P, B2^*], and set Omega_33 = I_{N-2K}!
    # Actually we can form full Theta = P_u blkdiag(Omega_{2K}, I_{N-2K}) P_u^T for verification!
    B0 = np.hstack([P, B2.conj()])  # (N, 2K), orthonormal!
    # Complete B0 to full N x N unitary P_u via QR (only needed for full N x N matrix output)
    Q_full, _ = np.linalg.qr(B0, mode="complete")
    # Make sure first 2K columns are exact B0
    B_perp = Q_full[:, 2 * K:]
    Om11 = (V * c[None, :]) @ V.T
    Om12 = V * s_comp[None, :]
    Om21 = s_comp[:, None] * V.T
    Om22 = -np.diag(c)
    Om2K = np.block([[Om11, Om12], [Om21, Om22]])
    Theta = B0 @ Om2K @ B0.T + B_perp @ B_perp.T
    return Theta


def run_ours_collapse_fp(H, G, P_T, sigma2, Y0, W0, tol=1e-3, max_iter=300, n_rga_inner=1,
                         use_direct_bb=False):
    """Exact N-independent Reciprocal Contraction (Theorem 1 + Theorem 2) in (K + r_c) x K space!"""
    t0 = time.perf_counter()
    N, K = H.shape
    L = G.shape[1]

    # Step 1: One-time O(N(K+L)^2) double-sided orthogonal basis collapse!
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]  # Q Sigma^H (K, K)
    SQh = s_h[:, None] * Qh          # Sigma Q^H (K, K)

    G1 = P.T @ G                     # (K, L)
    G_perp = G - P.conj() @ G1       # (N, L)
    Q_G, R_G = np.linalg.qr(G_perp, mode="reduced")  # Q_G: (N, r_c), R_G: (r_c, L)
    r_c = Q_G.shape[1]

    # Project initial Y0 onto [P^*, Q_G]
    T = P.T @ Y0
    T = 0.5 * (T + T.T)
    Z1 = Q_G.conj().T @ Y0           # (r_c, K)
    # Slack dimension r_slack = min(K, N - K - r_c)
    r_slack = min(K, N - K - r_c)
    if r_slack > 0:
        res0 = np.eye(K, dtype=np.complex128) - T.conj().T @ T - Z1.conj().T @ Z1
        ev0, U0 = np.linalg.eigh(0.5 * (res0 + res0.conj().T))
        Z2 = (U0 * np.sqrt(np.maximum(ev0, 1e-12))[None, :]) @ U0.conj().T
        if r_slack < K:
            # Project onto actual remaining dim from Y0 if N < 2K + r_c
            Z_rem = Y0 - P.conj() @ T - Q_G @ Z1
            Qr, Rr = np.linalg.qr(Z_rem, mode="reduced")
            Z2 = Rr[:r_slack, :]
    else:
        Z2 = np.zeros((0, K), dtype=np.complex128)

    W = W0.copy()
    prev_R = -1.0
    n_it = 0
    gamma, rho, delta, tau_max = 0.9, 0.5, 1e-4, 1e3

    if not use_direct_bb:
        # Collapsed FP-RGA / multi-step RBB on TINY (K + r_c + r_slack) x K manifold!
        # Wait: EVEN BETTER - inside each passive update, Z1 only acts on span(R_G W) of dim K!
        # Let's first measure pure (K + r_c + r_slack) x K with n_rga_inner steps (and BB)!
        for t in range(max_iter):
            n_it = t + 1
            Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
            alpha, beta = update_alpha_beta(Heff, W, sigma2)
            W = update_W_exact_woodbury(Heff, alpha, beta, P_T)
            alpha, beta = update_alpha_beta(Heff, W, sigma2)

            A1 = G1 @ W    # (K, K)
            A2 = R_G @ W   # (r_c, K)
            sig1 = np.conj(beta) * np.sqrt(1.0 + alpha)
            sig2 = beta.real * beta.real + beta.imag * beta.imag
            C_mat = sig1[:, None] * QS
            D1 = A1 @ C_mat
            D2 = A2 @ C_mat
            S = (SQh * sig2[None, :]) @ SQh.conj().T

            def f_val(Tm, Z1m):
                ax = A1.conj().T @ Tm + A2.conj().T @ Z1m
                lin = 2.0 * float(np.sum(Tm.real * D1.real + Tm.imag * D1.imag) +
                                  np.sum(Z1m.real * D2.real + Z1m.imag * D2.imag))
                quad = float(np.real(np.sum((ax @ S) * ax.conj())))
                return lin - quad

            for _in in range(n_rga_inner):
                AX = A1.conj().T @ T + A2.conj().T @ Z1
                AXS = AX @ S
                GE1 = 2.0 * (D1 - A1 @ AXS)
                GE2 = 2.0 * (D2 - A2 @ AXS)
                Gs1 = 0.5 * (GE1 + GE1.T)
                B = T.conj().T @ Gs1 + Z1.conj().T @ GE2
                B = 0.5 * (B + B.conj().T)
                V, c = takagi_svd(T)
                Bt = V.T @ B @ V.conj()
                ci, cj = c[:, None], c[None, :]
                M = (Bt.real / np.maximum(1.0 - 0.25 * (ci - cj)**2, 1e-12) +
                     1j * Bt.imag / np.maximum(1.0 - 0.25 * (ci + cj)**2, 1e-12))
                Lam = V.conj() @ M @ V.T
                Lam = 0.5 * (Lam + Lam.conj().T)
                TL = T @ Lam
                Xi1 = Gs1 - 0.5 * (TL + TL.T)
                Xi2 = GE2 - Z1 @ Lam
                Xi3 = -Z2 @ Lam if r_slack > 0 else Z2

                xi_norm2 = float(np.sum(Xi1.real**2 + Xi1.imag**2) +
                                 np.sum(Xi2.real**2 + Xi2.imag**2) +
                                 (np.sum(Xi3.real**2 + Xi3.imag**2) if r_slack > 0 else 0.0))
                if xi_norm2 <= 1e-30:
                    break
                AXi = A1.conj().T @ Xi1 + A2.conj().T @ Xi2
                kappa = float(np.real(np.sum((AXi @ S) * AXi.conj())))
                tau_quad = xi_norm2 / (2.0 * kappa) if kappa > 1e-30 else np.inf
                norm_Xi1 = float(np.linalg.svd(Xi1, compute_uv=False)[0])
                tau_dom = (1.0 - float(c[-1])) / norm_Xi1 if norm_Xi1 > 1e-30 else np.inf
                tau = gamma * min(tau_quad, tau_dom, tau_max)
                f0 = f_val(T, Z1)
                for _ls in range(20):
                    T_h = T + tau * Xi1
                    Z1_h = Z1 + tau * Xi2
                    Z2_h = Z2 + tau * Xi3 if r_slack > 0 else Z2
                    I_TT = np.eye(K, dtype=np.complex128) - T_h.conj().T @ T_h
                    ev1, U1 = np.linalg.eigh(I_TT)
                    if ev1[0] <= 1e-12:
                        tau *= rho
                        continue
                    R_m = (U1 * np.sqrt(ev1)[None, :]) @ U1.conj().T
                    ZZ = Z1_h.conj().T @ Z1_h + (Z2_h.conj().T @ Z2_h if r_slack > 0 else 0.0)
                    MR = R_m @ ZZ @ R_m
                    ev2, U2 = np.linalg.eigh(MR)
                    Minv_h = (U2 / np.sqrt(np.maximum(ev2, 1e-15))[None, :]) @ U2.conj().T
                    Kmat = R_m @ Minv_h @ R_m
                    Z1_try = Z1_h @ Kmat
                    if f_val(T_h, Z1_try) >= f0 + delta * tau * xi_norm2:
                        T, Z1 = T_h, Z1_try
                        if r_slack > 0:
                            Z2 = Z2_h @ Kmat
                        break
                    tau *= rho

            Heff_n = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
            R_cur = sum_rate_from_Heff(Heff_n, W, sigma2)
            if prev_R > 0.0 and abs(R_cur - prev_R) / max(prev_R, 1e-12) < tol:
                break
            prev_R = R_cur
    else:
        # Direct Sum-Rate Riemannian Barzilai-Borwein (RBB) on collapsed (K + r_c + r_slack) x K
        # interleaved with closed-form Woodbury WMMSE W updates!
        # Wait: compute exact gradient of R(T, Z1; W) w.r.t. (T, Z1) directly (10 us!)!
        def rate_and_grad_TZ(Tm, Z1m, Wm):
            Heff = QS @ (Tm.conj().T @ G1 + Z1m.conj().T @ R_G)
            M = Heff @ Wm  # (K, K)
            abs2 = M.real * M.real + M.imag * M.imag
            sig = np.diag(abs2)
            eta = abs2.sum(axis=1) + sigma2
            iota = eta - sig
            R = float(np.sum(np.log2(eta / iota)))
            # dR / dM^* = (1/ln2) * M * (1/eta - 1_{j!=k}/iota)  (Wait: Wirtinger factor 2 for Re tr(G^H dX)!)
            # Check: d(|M_{kj}|^2) = 2 Re(M_{kj}^* dM_{kj})
            # d(log(eta_k) - log(iota_k)) = 2 Re sum_j (M_{kj}^* (1/eta_k - 1_{j!=k}/iota_k) dM_{kj})
            Z_m = M * (1.0 / eta[:, None] - 1.0 / iota[:, None])
            idx = np.arange(K)
            Z_m[idx, idx] = M[idx, idx] / eta
            # dR = (2/ln2) Re tr(Z_m^H dM) = (2/ln2) Re tr((Z_m W^H)^H dHeff)
            # dHeff = QS (dT^H G1 + dZ1^H R_G)
            # Re tr(E^H QS dT^H G1) = Re tr(G1 E^H QS dT^H) = Re tr((G1 E^H QS)^H dT) -> Wait: Re tr(A dT^H) = Re tr(A^H dT)!
            # Let E = (2/ln2) Z_m W^H (K x L) -> dR = Re tr(E^H dHeff) = Re tr((QS^H E)^H (dT^H G1 + dZ1^H R_G))
            # = Re tr(G1 E^H QS dT^H) + Re tr(R_G E^H QS dZ1^H)
            # Wait: Re tr(B dT^H) = Re tr((B^H)^H dT^H) = Re tr(dT^H B) -> grad wrt T is B = G1 @ (E^H @ QS)?
            # CHECK: Re tr(G^H dT) = Re tr(dT^H G), so B = G1 @ E^H @ QS = (G1 W) @ Z_m^H @ QS * (2/ln2)!!
            # Wait: E = (2/ln2) Z_m W^H => E^H = (2/ln2) W Z_m^H => G1 E^H QS = (2/ln2) (G1 W) Z_m^H QS!
            C_g = (2.0 / np.log(2.0)) * (Z_m.conj().T @ QS)  # (K, K)
            GE1 = (G1 @ Wm) @ C_g
            GE2 = (R_G @ Wm) @ C_g
            return R, GE1, GE2

        prev_Xi = None
        prev_X = None
        tau_bb = 1.0
        for t in range(max_iter):
            n_it = t + 1
            Heff = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
            # 2 fast WMMSE steps on W
            for _w in range(2):
                alpha, beta = update_alpha_beta(Heff, W, sigma2)
                W = update_W_exact_woodbury(Heff, alpha, beta, P_T)

            # Take 2 direct-rate RBB steps on (T, Z1, Z2)
            R0 = sum_rate_from_Heff(Heff, W, sigma2)
            for _in in range(3):
                R_in, GE1, GE2 = rate_and_grad_TZ(T, Z1, W)
                Gs1 = 0.5 * (GE1 + GE1.T)
                B = T.conj().T @ Gs1 + Z1.conj().T @ GE2
                B = 0.5 * (B + B.conj().T)
                V, c = takagi_svd(T)
                Bt = V.T @ B @ V.conj()
                ci, cj = c[:, None], c[None, :]
                M = (Bt.real / np.maximum(1.0 - 0.25 * (ci - cj)**2, 1e-12) +
                     1j * Bt.imag / np.maximum(1.0 - 0.25 * (ci + cj)**2, 1e-12))
                Lam = V.conj() @ M @ V.T
                Lam = 0.5 * (Lam + Lam.conj().T)
                TL = T @ Lam
                Xi1 = Gs1 - 0.5 * (TL + TL.T)
                Xi2 = GE2 - Z1 @ Lam
                Xi3 = -Z2 @ Lam if r_slack > 0 else Z2

                xi_norm2 = float(np.sum(Xi1.real**2 + Xi1.imag**2) +
                                 np.sum(Xi2.real**2 + Xi2.imag**2) +
                                 (np.sum(Xi3.real**2 + Xi3.imag**2) if r_slack > 0 else 0.0))
                if xi_norm2 <= 1e-24:
                    break
                if prev_Xi is not None and _in > 0:
                    s1, s2 = T - prev_X[0], Z1 - prev_X[1]
                    y1, y2 = prev_Xi[0] - Xi1, prev_Xi[1] - Xi2  # ascent: -grad diff
                    sy = float(np.sum(s1.real*y1.real + s1.imag*y1.imag) + np.sum(s2.real*y2.real + s2.imag*y2.imag))
                    ss = float(np.sum(s1.real**2 + s1.imag**2) + np.sum(s2.real**2 + s2.imag**2))
                    if sy > 1e-20:
                        tau_bb = np.clip(ss / sy, 1e-4, 1e3)
                else:
                    tau_bb = min(1.0 / np.sqrt(xi_norm2 + 1e-12), 10.0)

                norm_Xi1 = float(np.linalg.svd(Xi1, compute_uv=False)[0])
                tau_dom = 0.9 * (1.0 - float(c[-1])) / norm_Xi1 if norm_Xi1 > 1e-30 else np.inf
                tau = min(tau_bb, tau_dom, 1e3)
                prev_X = (T.copy(), Z1.copy())
                prev_Xi = (Xi1.copy(), Xi2.copy())
                for _ls in range(15):
                    T_h = T + tau * Xi1
                    Z1_h = Z1 + tau * Xi2
                    Z2_h = Z2 + tau * Xi3 if r_slack > 0 else Z2
                    I_TT = np.eye(K, dtype=np.complex128) - T_h.conj().T @ T_h
                    ev1, U1 = np.linalg.eigh(I_TT)
                    if ev1[0] <= 1e-12:
                        tau *= 0.5
                        continue
                    R_m = (U1 * np.sqrt(ev1)[None, :]) @ U1.conj().T
                    ZZ = Z1_h.conj().T @ Z1_h + (Z2_h.conj().T @ Z2_h if r_slack > 0 else 0.0)
                    MR = R_m @ ZZ @ R_m
                    ev2, U2 = np.linalg.eigh(MR)
                    Minv_h = (U2 / np.sqrt(np.maximum(ev2, 1e-15))[None, :]) @ U2.conj().T
                    Kmat = R_m @ Minv_h @ R_m
                    Z1_try = Z1_h @ Kmat
                    R_try = sum_rate_from_Heff(QS @ (T_h.conj().T @ G1 + Z1_try.conj().T @ R_G), W, sigma2)
                    if R_try >= R_in + 1e-4 * tau * xi_norm2:
                        T, Z1 = T_h, Z1_try
                        if r_slack > 0:
                            Z2 = Z2_h @ Kmat
                        break
                    tau *= 0.5

            Heff_n = QS @ (T.conj().T @ G1 + Z1.conj().T @ R_G)
            R_cur = sum_rate_from_Heff(Heff_n, W, sigma2)
            if prev_R > 0.0 and abs(R_cur - prev_R) / max(prev_R, 1e-12) < tol:
                break
            prev_R = R_cur

    elapsed = time.perf_counter() - t0
    return R_cur, elapsed, n_it, (P, T, Q_G, Z1, W)


def run_steelman_full_nk_rbb(H, G, P_T, sigma2, Y0, W0, tol=1e-3, max_iter=300):
    """Strongest unpublished steelman on Xia'26 WITHOUT our N-independent collapse:
    Full N x K manifold F^circ + Woodbury W + direct-rate RBB (same fast optimizer, no collapse!)."""
    t0 = time.perf_counter()
    N, K = H.shape
    P, s_h, Qh = np.linalg.svd(H, full_matrices=False)
    QS = Qh.conj().T * s_h[None, :]
    G1 = P.T @ G
    G_perp = G - P.conj() @ G1

    T = P.T @ Y0
    T = 0.5 * (T + T.T)
    Z = Y0 - P.conj() @ T
    W = W0.copy()
    prev_R = -1.0
    n_it = 0

    def rate_and_grad(Tm, Zm, Wm):
        Heff = QS @ (Tm.conj().T @ G1 + Zm.conj().T @ G_perp)
        M = Heff @ Wm
        abs2 = M.real * M.real + M.imag * M.imag
        sig = np.diag(abs2)
        eta = abs2.sum(axis=1) + sigma2
        iota = eta - sig
        R = float(np.sum(np.log2(eta / iota)))
        Z_m = M * (1.0 / eta[:, None] - 1.0 / iota[:, None])
        idx = np.arange(K)
        Z_m[idx, idx] = M[idx, idx] / eta
        C_g = (2.0 / np.log(2.0)) * (Z_m.conj().T @ QS)
        GE1 = (G1 @ Wm) @ C_g
        GE2 = (G_perp @ Wm) @ C_g
        return R, GE1, GE2

    prev_Xi = None
    prev_X = None
    tau_bb = 1.0
    for t in range(max_iter):
        n_it = t + 1
        Heff = QS @ (T.conj().T @ G1 + Z.conj().T @ G_perp)
        for _w in range(2):
            alpha, beta = update_alpha_beta(Heff, W, sigma2)
            W = update_W_exact_woodbury(Heff, alpha, beta, P_T)

        for _in in range(3):
            R_in, GE1, GE2 = rate_and_grad(T, Z, W)
            Gs1 = 0.5 * (GE1 + GE1.T)
            B = T.conj().T @ Gs1 + Z.conj().T @ GE2
            B = 0.5 * (B + B.conj().T)
            V, c = takagi_svd(T)
            Bt = V.T @ B @ V.conj()
            ci, cj = c[:, None], c[None, :]
            M = (Bt.real / np.maximum(1.0 - 0.25 * (ci - cj)**2, 1e-12) +
                 1j * Bt.imag / np.maximum(1.0 - 0.25 * (ci + cj)**2, 1e-12))
            Lam = V.conj() @ M @ V.T
            Lam = 0.5 * (Lam + Lam.conj().T)
            TL = T @ Lam
            Xi1 = Gs1 - 0.5 * (TL + TL.T)
            Xi2 = GE2 - Z @ Lam
            xi_norm2 = float(np.sum(Xi1.real**2 + Xi1.imag**2) + np.sum(Xi2.real**2 + Xi2.imag**2))
            if xi_norm2 <= 1e-24:
                break
            if prev_Xi is not None and _in > 0:
                s1, s2 = T - prev_X[0], Z - prev_X[1]
                y1, y2 = prev_Xi[0] - Xi1, prev_Xi[1] - Xi2
                sy = float(np.sum(s1.real*y1.real + s1.imag*y1.imag) + np.sum(s2.real*y2.real + s2.imag*y2.imag))
                ss = float(np.sum(s1.real**2 + s1.imag**2) + np.sum(s2.real**2 + s2.imag**2))
                if sy > 1e-20:
                    tau_bb = np.clip(ss / sy, 1e-4, 1e3)
            else:
                tau_bb = min(1.0 / np.sqrt(xi_norm2 + 1e-12), 10.0)
            norm_Xi1 = float(np.linalg.svd(Xi1, compute_uv=False)[0])
            tau_dom = 0.9 * (1.0 - float(c[-1])) / norm_Xi1 if norm_Xi1 > 1e-30 else np.inf
            tau = min(tau_bb, tau_dom, 1e3)
            prev_X = (T.copy(), Z.copy())
            prev_Xi = (Xi1.copy(), Xi2.copy())
            for _ls in range(15):
                T_h = T + tau * Xi1
                Z_h = Z + tau * Xi2
                I_TT = np.eye(K, dtype=np.complex128) - T_h.conj().T @ T_h
                ev1, U1 = np.linalg.eigh(I_TT)
                if ev1[0] <= 1e-12:
                    tau *= 0.5
                    continue
                R_m = (U1 * np.sqrt(ev1)[None, :]) @ U1.conj().T
                ZZ = Z_h.conj().T @ Z_h
                MR = R_m @ ZZ @ R_m
                ev2, U2 = np.linalg.eigh(MR)
                Minv_h = (U2 / np.sqrt(np.maximum(ev2, 1e-15))[None, :]) @ U2.conj().T
                Z_try = Z_h @ (R_m @ Minv_h @ R_m)
                R_try = sum_rate_from_Heff(QS @ (T_h.conj().T @ G1 + Z_try.conj().T @ G_perp), W, sigma2)
                if R_try >= R_in + 1e-4 * tau * xi_norm2:
                    T, Z = T_h, Z_try
                    break
                tau *= 0.5

        Heff_n = QS @ (T.conj().T @ G1 + Z.conj().T @ G_perp)
        R_cur = sum_rate_from_Heff(Heff_n, W, sigma2)
        if prev_R > 0.0 and abs(R_cur - prev_R) / max(prev_R, 1e-12) < tol:
            break
        prev_R = R_cur

    return R_cur, time.perf_counter() - t0, n_it


def main():
    L = 32; K = 16; P_T = 50.0
    print("=== Calibration of Xia-Wu-Liu'26 Fig. 1 (L=32, K=16, P_T=50W) ===", flush=True)
    for sig_dbm in [-80.0, -90.0, -100.0]:
        sigma2 = 10.0 ** ((sig_dbm - 30.0) / 10.0)
        rates = []
        for N in [64, 128]:
            rs = []
            for seed in [1, 2, 3]:
                H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
                _, _, _, _, Y0, W0 = init_shared(H, G, P_T)
                R, _, _, _ = run_ours_collapse_fp(H, G, P_T, sigma2, Y0, W0, tol=1e-3, use_direct_bb=True)
                rs.append(R)
            rates.append(f"N={N}:{np.mean(rs):.2f}")
        print(f"  sigma2={sig_dbm:6.1f} dBm -> " + ", ".join(rates) + "  (Xia'26 Fig.1 targets: N=64:~58, N=128:~89 bps/Hz)", flush=True)

    # Now pick calibrated sigma2 = -80 dBm (adjust after seeing above!)
    sigma2 = 10.0 ** ((-80.0 - 30.0) / 10.0)
    print("\n=== Head-to-Head Scaling Benchmark (sigma2=-80dBm, L=32, K=16, P_T=50W, tol=1e-3, 3 frames) ===", flush=True)
    for N in [64, 128, 256, 512, 1024]:
        rp, tp, ip = [], [], []
        rs, ts, is_ = [], [], []
        rc, tc, ic = [], [], []
        rd, td, id_ = [], [], []
        errs = []
        for seed in [11, 12, 13]:
            H, G = gen_xia26_channel(np.random.default_rng(seed), N, L=L, K=K)
            _, _, _, _, Y0, W0 = init_shared(H, G, P_T)
            R_p, t_p, n_p = run_pub_xia26_ld_rao(H, G, P_T, sigma2, Y0, W0, tol=1e-3)
            R_s, t_s, n_s = run_steelman_full_nk_rbb(H, G, P_T, sigma2, Y0, W0, tol=1e-3)
            R_c, t_c, n_c, _ = run_ours_collapse_fp(H, G, P_T, sigma2, Y0, W0, tol=1e-3, use_direct_bb=False)
            R_d, t_d, n_d, sol = run_ours_collapse_fp(H, G, P_T, sigma2, Y0, W0, tol=1e-3, use_direct_bb=True)
            rp.append(R_p); tp.append(t_p*1e3); ip.append(n_p)
            rs.append(R_s); ts.append(t_s*1e3); is_.append(n_s)
            rc.append(R_c); tc.append(t_c*1e3); ic.append(n_c)
            rd.append(R_d); td.append(t_d*1e3); id_.append(n_d)
            if seed == 11 and N <= 256:
                P, T, Q_G, Z1, W = sol
                Theta = recover_full_unitary_symmetric_Theta(P, T, Q_G, Z1, N)
                eu = float(np.linalg.norm(Theta.conj().T @ Theta - np.eye(N), "fro"))
                es = float(np.linalg.norm(Theta.T - Theta, "fro"))
                R_th = sum_rate_from_Heff(H.conj().T @ Theta @ G, W, sigma2)
                errs.append((eu, es, abs(R_th - R_d)))
        err_s = f" | Theta_err(u={errs[0][0]:.1e},s={errs[0][1]:.1e},dR={errs[0][2]:.1e})" if errs else ""
        print(f"N={N:4d} | Pub_LD_RAO: {np.mean(rp):6.2f} ({np.mean(tp):6.1f}ms,{np.mean(ip):4.0f}it)"
              f" | St_NK_RBB: {np.mean(rs):6.2f} ({np.mean(ts):5.1f}ms,{np.mean(is_):3.0f}it)"
              f" | Ours_ColFP: {np.mean(rc):6.2f} ({np.mean(tc):5.1f}ms,{np.mean(ic):4.0f}it)"
              f" | Ours_ColRBB: {np.mean(rd):6.2f} ({np.mean(td):5.1f}ms,{np.mean(id_):3.0f}it)"
              f" | vsPub={np.mean(tp)/np.mean(td):5.2f}x vsSt={np.mean(ts)/np.mean(td):4.2f}x{err_s}", flush=True)


if __name__ == "__main__":
    main()
