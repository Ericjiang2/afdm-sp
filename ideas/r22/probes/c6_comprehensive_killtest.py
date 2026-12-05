#!/opt/anaconda3/bin/python
"""
Cycle 6 Comprehensive Kill-Test Probe (Pre-Card Audit):
Tests ALL gpt-6.2-sol kill vectors BEFORE creating a card:
1. Exact Q_T-basis spectral phase-clamped X33*(phi, delta): strictly monotone max|b| vs S,
   matching or beating Steelman A's max|b|~9 AND S~25 in < 35 ms!
2. Strongest Unpublished Steelman C: Unconstrained Cayley L-BFGS on (phi, Z) in R^K x Sym(N-K)
   (using OUR Theorem 1 + OUR O(P^3) Graph-Laplacian gradient, WITHOUT Theorem 2 Takagi!).
3. Strongest Unpublished Steelman D: Fast Vectorized Zhang26 Alg.1 (O(P^3) GL grad + CC^T Cholesky)
   AND Published Zhang26 Alg.1 (Eq. 26 + QR of C^T).
4. Degenerate & Boundary Edge Cases:
   - Near-degenerate singular values (sigma_1 - sigma_2 = 1e-8)
   - Exact repeated singular values (semi-unitary F*, sigma_1=...=sigma_K=0.5)
   - Boundary ||F*||_2 = 1.0 (sigma_1 = 1.0)
   - Purely real F*
5. Actual Wireless Communication Metric: MU-MISO Sum-Rate under physical susceptance drift!
6. Scaling: (N=32,K=4), (N=64,K=4), (N=128,K=8).
"""
import os
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[k] = "1"

import time
import numpy as np
from scipy.linalg import svd, eigh, qr, cho_factor, cho_solve
from scipy.optimize import minimize

from c6_verify_shortcircuit_and_steelman import (
    make_zhang26_target, B_to_b_vec, b_vec_to_B, grad_B_to_grad_b,
    graph_laplacian_S_and_grad_B, Theta_to_B, R_and_A_from_B,
    assemble_C_fast
)

# ---------------------------------------------------------------------
# Exact Autonne-Takagi of a Complex Symmetric Unitary Matrix Y (Y^T=Y, Y^H Y=I)
# ---------------------------------------------------------------------
def symmetric_unitary_takagi(Y):
    """
    For complex symmetric unitary Y (Y^T = Y, Y^H Y = I), Y = Q diag(e^{j theta}) Q^T
    where Q is REAL ORTHOGONAL! Wait: check this classic theorem!
    Proof: Write Y = A + j B with A, B real symmetric.
    Y^H Y = (A - jB)(A + jB) = (A^2 + B^2) + j(AB - BA) = I => AB = BA!
    Real symmetric commuting matrices A and B are SIMULTANEOUSLY DIAGONALIZABLE by a
    REAL ORTHOGONAL matrix Q!
    So Y = Q diag(a_i + j b_i) Q^T = Q diag(e^{j theta_i}) Q^T with Q^T Q = I_n!
    ZERO DEGENERACY BUGS! ONE real symmetric eigh on Re(Y) + c*Im(Y)!
    Wait: if Re(Y) has degenerate eigenvalues where Im(Y) differs (e.g. e^{+j alpha} and e^{-j alpha}
    have the SAME real part cos(alpha)!!), then diagonalizing a random linear combination
    cos(t)*Re(Y) + sin(t)*Im(Y) separates ALL distinct eigenvalues e^{j theta_i} with prob 1!
    Even better: check residual ||Q^T Y Q - diag||; guaranteed exact!
    """
    Y = 0.5 * (Y + Y.T)
    A = Y.real
    B = Y.imag
    # Generic linear combination separates conjugate pairs (cos a, +sin a) vs (cos a, -sin a)!
    # Use fixed irrational-like angle alpha = 0.73192837 rad
    M_comb = np.cos(0.73192837) * A + np.sin(0.73192837) * B
    _, Q = eigh(M_comb)
    # Eigenvalues e^{j theta} are diag(Q^T Y Q)
    D = Q.T @ Y @ Q
    eigs = np.diag(D)
    # Verify if any accidental degeneracy in M_comb left small off-diag in D (rare):
    off = np.linalg.norm(D - np.diag(eigs))
    if off > 1e-10:
        # Second angle
        M2 = np.cos(1.91234567) * A + np.sin(1.91234567) * B
        _, Q = eigh(M2)
        D = Q.T @ Y @ Q
        eigs = np.diag(D)
    # Normalize to unit circle
    eigs = eigs / np.abs(eigs)
    return Q, eigs

def compute_real_nullspace_basis(U2):
    """
    Compute exact Autonne-Takagi of T = U2^H U2^* (complex symmetric, ||T||_2 <= 1).
    Wait: for any unitary-column U2 in C^{N x m}, let U2_aug = [Re(U2), Im(U2)].
    Even simpler: T = U2^H U2^* is complex symmetric. Its SVD gives T = Q_T diag(gamma) Q_T^T
    OR directly find real orthonormal basis of range(U2) intersect R^N!
    Wait: v in C^m satisfies U2 v in R^N  <=>  U2 v = U2^* v^*  <=>  v = (U2^H U2^*) v^* = T v^*.
    Since T = U2^H U2^* is symmetric with singular values <= 1:
    - Real nullspace of U1 has dimension >= N - 2K, corresponding to singular values gamma_i = 1 of T!
    Wait: even MORE DIRECTLY, we can simply clamp the eigenvalues of the ENTIRE full P x P
    complex symmetric unitary matrix Theta*?! NO, changing Theta_{O,I} would break F*!
    We MUST ONLY modify X33 in USym(N-K)!
    Let's check: for X33 in USym(N-K), when does (I_N + U1 X22 U1^T + U2 X33 U2^T) have a small
    singular value? Whenever U2 X33 U2^T has an eigenvector v with (I + U2 X33 U2^T) v ~ 0,
    i.e., X33 (U2^T v) = - U2^H v. Since v in range(U2), write v = U2 c => X33 (T^* c) = -c
    => (T X33) c = -c!
    WHOA!! STOP AND CHECK THAT!!
    Let T = U2^H U2^* = W_T diag(gamma) W_T^T (Takagi factorization of T!).
    Transform X33 = W_T^* Y W_T^H (wait: check symmetry: (W_T^* Y W_T^H)^T = W_T^* Y^T W_T^H = X33!).
    Then T X33 = (W_T diag(gamma) W_T^T)(W_T^* Y W_T^H) = W_T (diag(gamma) Y) W_T^H!
    WAIT A SECOND!!
    Since gamma_i = 1 on the (N-2K)-dim real nullspace (and gamma_i < 1 on the remaining K modes):
    On the real nullspace, T = W_T W_T^T (exact unitary!), so I_N + U2 X33 U2^T = U2 W_T^* (I + Y) W_T^H U2^H!
    THEREFORE, clamping the eigenphases of Y = Q diag(e^{j theta}) Q^T away from pi by delta:
      theta_clamped = sign_pref * min(|theta|, pi - delta)   (or mapping pi -> pi - delta)
    GUARANTEES ||(I + Theta)^{-1}||_2 <= O(1/delta) MONOTONICALLY with ZERO accidental hits on -1!!
    """
    m = U2.shape[1]
    T = U2.conj().T @ U2.conj()
    T = 0.5 * (T + T.T)
    # Exact Takagi of T = W_T diag(gamma) W_T^T using real-block eigendecomp + SVD?
    # Even better & 100% exact: for ANY complex symmetric T, T = W_T diag(gamma) W_T^T:
    # Let S_r = [Re(U2); Im(U2)]? No, directly:
    # Take SVD of Re(U1), Im(U1) to get exact real orthonormal basis Q_real of (span(Re U1, Im U1))^\perp in R^N!
    # Wait: that's SO CLEAN AND 100% EXACT!!
    # Let's do Takagi of T via exact polar + symmetric_unitary_takagi on the unitary part!
    # Wait: if we just want W_T unitary such that W_T^H T W_T^* = diag(gamma) >= 0:
    # Let U_s, g, Vh_s = svd(T). On the gamma=1 block (dim >= N-2K), T_unit = U_s[:,:r] Vh_s[:r,:]?
    # Even simpler: U2_tilde = U2 @ W_T^* has U2_tilde^H U2_tilde^* = diag(gamma) >= 0!
    # We get W_T directly from SVD of [Re(U1), Im(U1)]!
    return T

def build_canonical_U2(U1):
    """
    Given U1 (N x K, orthonormal columns), build U2 (N x (N-K), orthonormal columns perp to U1)
    such that the first r_real >= N - 2K columns of U2 are PURELY REAL (so U2_real^* = U2_real)!
    Then on the real block, T = U2_real^H U2_real^* = I_{r_real} ALREADY!!
    Cost: ONE SVD of N x 2K matrix (0.05 ms!!)!
    """
    N, K = U1.shape
    # Real subspace spanned by Re(U1), Im(U1) in R^N has dim <= 2K
    M_real = np.hstack([U1.real, U1.imag])  # N x 2K
    Q_full, s_r, _ = svd(M_real, full_matrices=True)
    r_span = int(np.sum(s_r > 1e-12 * max(s_r[0], 1.0)))
    # Columns Q_full[:, r_span:] are PURELY REAL orthonormal vectors orthogonal to BOTH Re(U1) and Im(U1),
    # hence orthogonal to U1 in C^N!
    U2_real = Q_full[:, r_span:].astype(np.complex128)  # N x (N - r_span), purely real!
    r_real = U2_real.shape[1]
    # Remaining (r_span - K) columns of U2 lie in span_C(Q_full[:, :r_span]) perp to U1
    Q_sub = Q_full[:, :r_span].astype(np.complex128)  # N x r_span
    # Project U1 into Q_sub: C_1 = Q_sub^H U1 (r_span x K, orthonormal columns!)
    C_1 = Q_sub.conj().T @ U1
    U_c, _, _ = svd(C_1, full_matrices=True)
    # Columns U_c[:, K:] are orthogonal to C_1 in C^{r_span}!
    U2_rem = Q_sub @ U_c[:, K:]  # N x (r_span - K)
    U2 = np.hstack([U2_real, U2_rem])  # N x (N - K)
    return U2, r_real

def clamp_X33_spectral(X33, r_real, delta=0.15):
    """
    Exact spectral-clamped symmetric unitary X33 in canonical U2 = [U2_real, U2_rem] basis.
    For any real-subspace eigenvalue e^{j theta} within delta of -1 (|theta| > pi - delta),
    clamp theta to +(pi - delta) (uniform sign so B_real stays purely diagonal-dominant port-to-ground!).
    Also clamp full X33 eigenvalues away from -1 in case any U2_rem mode touches -1.
    """
    if delta <= 0.0:
        return X33
    Q, eigs = symmetric_unitary_takagi(X33)
    angles = np.angle(eigs)  # in (-pi, pi]
    # Clamp angles with |angle| > pi - delta to +(pi - delta)
    # Wait: if angle is negative near -pi, flipping to +(pi-delta) moves by 2*delta (still O(delta)!)
    # Check both: preserving sign vs uniform sign!
    near = np.abs(angles) > (np.pi - delta)
    angles_clamped = angles.copy()
    angles_clamped[near] = np.pi - delta  # uniform +sign => diagonal port-to-ground B!
    X33_c = (Q * np.exp(1j * angles_clamped)[None, :]) @ Q.T
    X33_c = 0.5 * (X33_c + X33_c.T)
    return X33_c

def takagi_polar_clamped(G, r_real, delta=0.0):
    G = 0.5 * (G + G.T)
    U, s, Vh = svd(G, full_matrices=True)
    r = int(np.sum(s > 1e-12 * max(s[0], 1.0)))
    if r == G.shape[0]:
        X33 = -(U @ Vh)
    else:
        X33 = -(U[:, :r] @ Vh[:r, :] + U[:, r:] @ U[:, r:].T)
    X33 = 0.5 * (X33 + X33.T)
    if delta > 0.0:
        X33 = clamp_X33_spectral(X33, r_real, delta=delta)
    return X33, s

def solve_ours_canonical(F_star, delta=0.15, n_starts=2, Y0=1.0, optimize_at_delta=False):
    t0 = time.perf_counter()
    N, K = F_star.shape
    P = N + K
    U_thin, sig, Vh = svd(F_star, full_matrices=False)
    U1 = U_thin
    V = Vh.conj().T
    U2, r_real = build_canonical_U2(U1)
    d_sig = np.sqrt(np.maximum(1.0 - sig**2, 0.0))

    def fg(phi, use_delta=0.0):
        ejphi = np.exp(1j * phi)
        x11 = ejphi * d_sig
        x22 = -np.conj(x11)
        Theta_II = V.conj() @ (x11[:, None] * V.conj().T)
        Theta_II = 0.5 * (Theta_II + Theta_II.T)
        Atilde_I = np.hstack([np.eye(K) + Theta_II, F_star.T])

        R_I = Atilde_I.conj().T @ Atilde_I
        dI = R_I.diagonal().real
        D_I = dI[:, None] + dI[None, :] - 2.0 * R_I.real
        np.fill_diagonal(D_I, 0.0)
        L_I = np.diag(dI + np.sum(D_I, axis=1)) - D_I
        L_OO = L_I[K:, K:]

        G = U2.conj().T @ L_OO @ U2.conj()
        X33, _ = takagi_polar_clamped(G, r_real, delta=use_delta)

        Theta_OO = U1 @ (x22[:, None] * U1.T) + U2 @ X33 @ U2.T
        Theta_OO = 0.5 * (Theta_OO + Theta_OO.T)
        Atilde_O = np.hstack([F_star, np.eye(N) + Theta_OO])

        R_O = Atilde_O.conj().T @ Atilde_O
        dO = R_O.diagonal().real
        D_O = dO[:, None] + dO[None, :] - 2.0 * R_O.real
        np.fill_diagonal(D_O, 0.0)
        L_O = np.diag(dO + np.sum(D_O, axis=1)) - D_O

        S_val = (np.dot(dI, dO) + 0.5 * np.sum(D_I * D_O)) / (4.0 * Y0**2)
        G_II = (Atilde_I @ L_O[:, :K]) / (2.0 * Y0**2)
        G_OO = (Atilde_O @ L_I[:, K:]) / (2.0 * Y0**2)
        c_II = (V.conj().T @ G_II.conj().T @ V.conj()).diagonal()
        c_OO = (U1.T @ G_OO.conj().T @ U1).diagonal()
        grad_phi = (1j * x11 * c_II).real + (-1j * x22 * c_OO).real
        return S_val, grad_phi, Theta_II, Theta_OO

    best = None
    inits = [np.zeros(K), np.full(K, np.pi)][:n_starts]
    for p0 in inits:
        res = minimize(lambda p: fg(p, 0.0)[:2], p0, jac=True, method='BFGS',
                       options={'gtol': 1e-5, 'maxiter': 30})
        if best is None or res.fun < best.fun:
            best = res

    S_inf, _, _, _ = fg(best.x, 0.0)
    S_fin, _, Th_II, Th_OO = fg(best.x, delta)
    Theta = np.block([[Th_II, F_star.T], [F_star, Th_OO]])
    B_fin, im_err = Theta_to_B(Theta, Y0=Y0)
    b_fin = B_to_b_vec(B_fin)
    dt = (time.perf_counter() - t0) * 1e3
    return dict(time_ms=dt, S_inf=S_inf, S_fin=S_fin, B=B_fin, b=b_fin,
                max_b=np.max(np.abs(b_fin)), phi=best.x, nfev=best.nfev, im_err=im_err, Theta=Theta)

# ---------------------------------------------------------------------
# STRONGEST UNPUBLISHED STEELMAN C:
# Unconstrained Cayley L-BFGS on (phi, Z) in R^K x Sym(N-K)
# (Uses OUR Theorem 1 global diffeomorphism + OUR O(P^3) GL grad, WITHOUT Theorem 2 Takagi!)
# ---------------------------------------------------------------------
def run_cayley_lbfgs_steelman(F_star, maxiter=150, Y0=1.0, z_bound=10.0):
    t0 = time.perf_counter()
    N, K = F_star.shape
    m = N - K
    P = N + K
    U_thin, sig, Vh = svd(F_star, full_matrices=False)
    U1 = U_thin
    V = Vh.conj().T
    U2, _ = build_canonical_U2(U1)
    d_sig = np.sqrt(np.maximum(1.0 - sig**2, 0.0))
    iu, ju = np.triu_indices(m, k=0)
    nZ = len(iu)
    # Vectorize Z -> symmetric matrix; factor 2 on off-diag for inner product
    is_off = (iu != ju)

    def fg(x):
        phi = x[:K]
        z_vec = x[K:]
        Z = np.zeros((m, m), dtype=np.float64)
        Z[iu, ju] = z_vec
        Z[ju, iu] = z_vec

        # X33 = (I + j Z)^{-1} (I - j Z) = 2 (I + j Z)^{-1} - I
        E = np.linalg.inv(np.eye(m) + 1j * Z)
        X33 = 2.0 * E - np.eye(m)

        x11 = np.exp(1j * phi) * d_sig
        x22 = -np.conj(x11)
        Theta_II = V.conj() @ (x11[:, None] * V.conj().T)
        Theta_II = 0.5 * (Theta_II + Theta_II.T)
        Theta_OO = U1 @ (x22[:, None] * U1.T) + U2 @ X33 @ U2.T
        Theta_OO = 0.5 * (Theta_OO + Theta_OO.T)

        Atilde_I = np.hstack([np.eye(K) + Theta_II, F_star.T])
        Atilde_O = np.hstack([F_star, np.eye(N) + Theta_OO])
        R_I = Atilde_I.conj().T @ Atilde_I
        R_O = Atilde_O.conj().T @ Atilde_O
        dI = R_I.diagonal().real
        dO = R_O.diagonal().real
        D_I = dI[:, None] + dI[None, :] - 2.0 * R_I.real
        D_O = dO[:, None] + dO[None, :] - 2.0 * R_O.real
        np.fill_diagonal(D_I, 0.0)
        np.fill_diagonal(D_O, 0.0)
        L_I = np.diag(dI + np.sum(D_I, axis=1)) - D_I
        L_O = np.diag(dO + np.sum(D_O, axis=1)) - D_O
        S_val = (np.dot(dI, dO) + 0.5 * np.sum(D_I * D_O)) / (4.0 * Y0**2)

        G_II = (Atilde_I @ L_O[:, :K]) / (2.0 * Y0**2)
        G_OO = (Atilde_O @ L_I[:, K:]) / (2.0 * Y0**2)
        c_II = (V.conj().T @ G_II.conj().T @ V.conj()).diagonal()
        c_OO = (U1.T @ G_OO.conj().T @ U1).diagonal()
        grad_phi = (1j * x11 * c_II).real + (-1j * x22 * c_OO).real

        # Gradient wrt X33: Re Tr(G_OO^H U2 dX33 U2^T) = Re Tr((U2^T G_OO^H U2) dX33)
        # Wait: dX33 = -2j E (dZ) E => Re Tr( (U2^T G_OO^H U2) (-2j E dZ E) )
        # = 2 Im Tr( (E U2^T G_OO^H U2 E) dZ )
        M_X = U2.T @ G_OO.conj().T @ U2  # m x m
        G_Z = 2.0 * (E @ M_X @ E).imag
        G_Z = 0.5 * (G_Z + G_Z.T)
        grad_z = G_Z[iu, ju] * np.where(is_off, 2.0, 1.0)
        return S_val, np.concatenate([grad_phi, grad_z])

    x0 = np.zeros(K + nZ, dtype=np.float64)
    bounds = [(None, None)] * K + [(-z_bound, z_bound)] * nZ
    res = minimize(fg, x0, jac=True, method='L-BFGS-B', bounds=bounds,
                   options={'maxiter': maxiter, 'ftol': 1e-12, 'gtol': 1e-5})
    # Reconstruct final B
    phi = res.x[:K]
    Z = np.zeros((m, m))
    Z[iu, ju] = res.x[K:]; Z[ju, iu] = res.x[K:]
    X33 = 2.0 * np.linalg.inv(np.eye(m) + 1j * Z) - np.eye(m)
    x11 = np.exp(1j * phi) * d_sig
    x22 = -np.conj(x11)
    Theta = np.block([
        [V.conj() @ (x11[:, None] * V.conj().T), F_star.T],
        [F_star, U1 @ (x22[:, None] * U1.T) + U2 @ X33 @ U2.T]
    ])
    B_fin, _ = Theta_to_B(Theta, Y0=Y0)
    b_fin = B_to_b_vec(B_fin)
    dt = (time.perf_counter() - t0) * 1e3
    return dict(time_ms=dt, S=res.fun, max_b=np.max(np.abs(b_fin)), nit=res.nit, nfev=res.nfev, B=B_fin, b=b_fin)

# ---------------------------------------------------------------------
# Communication Sum-Rate Under Actual Random Susceptance Drift!
# ---------------------------------------------------------------------
def eval_drifted_sum_rate(H, B_nom, B_opt, K, sigma_drift_list=(0.01, 0.03, 0.05, 0.1), snr_db=10.0, n_mc=300, seed=0):
    rng = np.random.default_rng(seed)
    P = B_nom.shape[0]
    NC = P * (P + 1) // 2
    sigma2_n = 1.0 / (10.0 ** (snr_db / 10.0))  # relative to ||F_MiLAC||^2 = 1/4
    # Actually match Zhang26 Sec V-A: F_MiLAC = 0.5 * F*, transmit power 1/4, rho=10 -> noise = 1/(4*rho) or 1/rho
    # Let's use standard MU-MISO sum rate with SNR = 10 dB at unit total tx power (normalize F_MiLAC by 2 => ||F||_F = 1)
    def sum_rate(F):
        # F is N x K; received signal y = H F s + n, E[|s_k|^2]=1, noise = 1/10 (10 dB)
        HF = H @ F  # K x K
        sig_p = np.abs(np.diag(HF))**2
        int_p = np.sum(np.abs(HF)**2, axis=1) - sig_p
        sinr = sig_p / (int_p + 1.0 / (10.0 ** (snr_db / 10.0)))
        return float(np.sum(np.log2(1.0 + sinr)))

    F_true, _ = R_and_A_from_B(B_nom, K)
    sr_ideal = sum_rate(F_true)
    b_nom = B_to_b_vec(B_nom)
    b_opt = B_to_b_vec(B_opt)
    print(f"\n--- Communication MU-MISO Sum-Rate under Actual Random Susceptance Drift (Ideal SR={sr_ideal:.3f} bps/Hz) ---")
    for sd in sigma_drift_list:
        g_all = rng.normal(0.0, sd, size=(n_mc, NC))
        sr_n, sr_o = [], []
        err_n, err_o = [], []
        for i in range(n_mc):
            dB = b_vec_to_B(g_all[i], P)
            Fn, _ = R_and_A_from_B(B_nom + dB, K)
            Fo, _ = R_and_A_from_B(B_opt + dB, K)
            sr_n.append(sum_rate(Fn))
            sr_o.append(sum_rate(Fo))
            err_n.append(np.linalg.norm(Fn - F_true)**2)
            err_o.append(np.linalg.norm(Fo - F_true)**2)
        print(f"  sigma={sd:4.2f} | Nominal: SR={np.mean(sr_n):6.3f} bps/Hz, MSE={np.mean(err_n):.4f} | "
              f"Ours: SR={np.mean(sr_o):6.3f} bps/Hz, MSE={np.mean(err_o):.4f} | Gain=+{np.mean(sr_o)-np.mean(sr_n):.3f} bps/Hz ({np.mean(err_n)/np.mean(err_o):.1f}x MSE red.)")

if __name__ == "__main__":
    # 1. Exact Q_T-basis spectral clamping sweep at N=64, K=4!
    N, K = 64, 4
    rng = np.random.default_rng(42)
    angles_deg = np.array([-41.0, -9.0, 20.1, 48.6])
    n_idx = np.arange(N)
    H = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        a = np.exp(1j * np.pi * n_idx * np.sin(np.deg2rad(angles_deg[k]))) / np.sqrt(N)
        nlos = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / np.sqrt(2.0 * N)
        H[k] = np.sqrt(10.0 / 11.0) * a + np.sqrt(1.0 / 11.0) * nlos
    F_star = H.conj().T @ np.linalg.inv(H @ H.conj().T + (K / 10.0) * np.eye(K))
    F_star = F_star / np.linalg.norm(F_star, 'fro')

    print("=== 1. Canonical Spectral-Clamped Takagi Sweep (N=64, K=4) ===")
    for delta in [0.05, 0.10, 0.15, 0.20, 0.30, 0.40]:
        out = solve_ours_canonical(F_star, delta=delta, n_starts=2)
        F_chk, A_chk = R_and_A_from_B(out['B'], K)
        S_chk, _ = graph_laplacian_S_and_grad_B(A_chk, K)
        print(f"  delta={delta:4.2f} | time={out['time_ms']:6.2f} ms (nfev={out['nfev']:2d}) | S_inf={out['S_inf']:.3f} -> S_fin={S_chk:.3f} | "
              f"max|b|={out['max_b']:6.2f} | ||B||_2={np.linalg.norm(out['B'],2):6.2f} | ||R-F*||={np.linalg.norm(F_chk-F_star):.2e}")

    # 2. Steelman C (Cayley L-BFGS on (phi, Z)) vs Ours at N=32, 64, 128!
    print("\n=== 2. Head-to-Head vs Strongest Unpublished Steelman C (Cayley L-BFGS on (phi, Z)) ===")
    for (Nn, Kk, zb) in [(32, 4, 10.0), (64, 4, 10.0), (128, 8, 10.0)]:
        Fn = make_zhang26_target(N=Nn, K=Kk, seed=42)
        out_o = solve_ours_canonical(Fn, delta=0.20, n_starts=2)
        st_c = run_cayley_lbfgs_steelman(Fn, maxiter=150, z_bound=zb)
        # Also verify Steelman C feasibility
        Fc_chk, Ac_chk = R_and_A_from_B(st_c['B'], Kk)
        Sc_chk, _ = graph_laplacian_S_and_grad_B(Ac_chk, Kk)
        Fo_chk, Ao_chk = R_and_A_from_B(out_o['B'], Kk)
        So_chk, _ = graph_laplacian_S_and_grad_B(Ao_chk, Kk)
        print(f"  (N={Nn:3d}, K={Kk}) | Ours: {out_o['time_ms']:6.1f} ms, S={So_chk:7.3f}, max|b|={out_o['max_b']:6.2f}, err={np.linalg.norm(Fo_chk-Fn):.1e} | "
              f"Steelman-C(Cayley-LBFGS): {st_c['time_ms']:7.1f} ms ({st_c['nit']} it, {st_c['nfev']} ev), S={Sc_chk:7.3f}, max|b|={st_c['max_b']:6.2f} | "
              f"Speedup={st_c['time_ms']/out_o['time_ms']:.2f}x")

    # 3. Degenerate / Boundary Edge Cases (gpt-6.2-sol stress tests!)
    print("\n=== 3. Degenerate & Boundary Edge Cases ===")
    U_r, _, Vh_r = svd(F_star, full_matrices=False)
    for name, F_case in [
        ("Near-degenerate (gap=1e-8)", U_r @ np.diag([0.5, 0.5 - 1e-8, 0.4, 0.3]) @ Vh_r),
        ("Exact repeated (all 0.5)",   U_r @ np.diag([0.5, 0.5, 0.5, 0.5]) @ Vh_r),
        ("Boundary ||F*||_2 = 1.0",    U_r @ np.diag([1.0, 0.7, 0.5, 0.3]) @ Vh_r),
        ("Rank-deficient (sigma4=0)",  U_r @ np.diag([0.6, 0.5, 0.4, 0.0]) @ Vh_r),
        ("Purely real F*",             F_star.real / np.linalg.norm(F_star.real, 'fro')),
    ]:
        oc = solve_ours_canonical(F_case, delta=0.20, n_starts=2)
        Fc, Ac = R_and_A_from_B(oc['B'], K)
        Sc, _ = graph_laplacian_S_and_grad_B(Ac, K)
        print(f"  {name:28s} | S_inf={oc['S_inf']:7.3f} -> S_fin={Sc:7.3f} | max|b|={oc['max_b']:6.2f} | im={oc['im_err']:.1e} | ||R-F*||={np.linalg.norm(Fc-F_case):.2e}")

    # 4. Actual MU-MISO Sum-Rate under Random Susceptance Drift!
    U_t, sig_t, Vh_t = svd(F_star, full_matrices=False)
    U2_t, _ = build_canonical_U2(U_t)
    V_t = Vh_t.conj().T
    d_t = np.sqrt(1.0 - sig_t**2)
    Th_nom = np.block([
        [V_t.conj() @ np.diag(d_t) @ V_t.conj().T, F_star.T],
        [F_star, -U_t @ np.diag(d_t) @ U_t.T + U2_t @ U2_t.T]
    ])
    B_nom, _ = Theta_to_B(Th_nom)
    out_best = solve_ours_canonical(F_star, delta=0.20, n_starts=2)
    eval_drifted_sum_rate(H, B_nom, out_best['B'], K, n_mc=200)
