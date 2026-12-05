#!/opt/anaconda3/bin/python
"""
Cycle 6 Empirical Probe: Exact Scattering-Completion Reduction & Graph-Laplacian Adjoint
for Drift-Tolerant MiLAC Beamforming (Zhang, Clerckx & Al-Naffouri, arXiv:2612.03929, Dec 2026).

Verifies:
1. Exact agreement of our Graph-Laplacian O(P^3) sensitivity & gradient vs Zhang26 Eq. (14),(26),(28).
2. Exactness of the Global Realization Manifold parameterization M(F*) ~= T^K x USym(N-K).
3. Exact closed-form Takagi global optimum X33*(phi) for ALL (N-K)(N-K+1)/2 variables:
   - Check conditioning of (I + Theta*) and exactness of recovered susceptances b* (||R(b*) - F*||_F).
   - Compare sensitivity S(b*) vs Zhang26 Fig. 6 (673.7 -> 41.04) and vs Zhang26 Algorithm 1 runtime!
4. Check correlated drift (common-mode / grouped) and sparse/stem-connected architectures too!
"""
import os
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[k] = "1"

import time
import numpy as np
from scipy.linalg import svd, eigh, qr
from scipy.optimize import minimize

# ---------------------------------------------------------------------
# 1. Exact Zhang26 System Setup (Section V-A, N=64, K=4, Y0=1)
# ---------------------------------------------------------------------
def make_zhang26_target(N=64, K=4, seed=42):
    rng = np.random.default_rng(seed)
    # Rician channels, K-factor 10 dB, ULA half-wavelength
    if K == 4:
        angles_deg = np.array([-41.0, -9.0, 20.1, 48.6])
    else:
        angles_deg = np.linspace(-55.0, 55.0, K)
    n_idx = np.arange(N)
    K_ric = 10.0
    H = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        a = np.exp(1j * np.pi * n_idx * np.sin(np.deg2rad(angles_deg[k]))) / np.sqrt(N)
        nlos = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / np.sqrt(2.0 * N)
        H[k] = np.sqrt(K_ric / (K_ric + 1.0)) * a + np.sqrt(1.0 / (K_ric + 1.0)) * nlos
    rho = 10.0  # 10 dB
    F = H.conj().T @ np.linalg.inv(H @ H.conj().T + (K / rho) * np.eye(K))
    F = F / np.linalg.norm(F, 'fro')  # ||F*||_F = 1
    return F

def fc_components(P):
    """Return list of (m, n) with m==n for port-to-ground, m<n for inter-port."""
    comps = []
    for k in range(P):
        comps.append((k, k))
    for m in range(P):
        for n in range(m + 1, P):
            comps.append((m, n))
    return comps

def b_to_B(b, comps, P):
    B = np.zeros((P, P), dtype=np.float64)
    for idx, (m, n) in enumerate(comps):
        val = b[idx]
        if m == n:
            B[m, m] += val
        else:
            B[m, m] += val
            B[n, n] += val
            B[m, n] -= val
            B[n, m] -= val
    return B

def B_to_b_fc(B, comps):
    P = B.shape[0]
    b = np.zeros(len(comps), dtype=np.float64)
    # off-diag: b_(m,n) = -B[m,n]
    # diag: b_(k,k) = sum_p B[p, k]
    row_sums = np.sum(B, axis=0)
    for idx, (m, n) in enumerate(comps):
        if m == n:
            b[idx] = row_sums[m]
        else:
            b[idx] = -B[m, n]
    return b

def Theta_to_B(Theta, Y0=1.0):
    P = Theta.shape[0]
    # Theta = (Y0 I - jB)(Y0 I + jB)^{-1} => jB = Y0 (I - Theta)(I + Theta)^{-1}
    # => B = -j Y0 (I - Theta)(I + Theta)^{-1}
    IpT = np.eye(P, dtype=np.complex128) + Theta
    svals = np.linalg.svd(IpT, compute_uv=False)
    B_c = -1j * Y0 * np.linalg.solve(IpT.T, (np.eye(P) - Theta).T).T
    err_imag = np.max(np.abs(B_c.imag))
    B = 0.5 * (B_c.real + B_c.real.T)
    return B, svals[-1], err_imag

def R_from_B(B, K, Y0=1.0):
    P = B.shape[0]
    A = np.linalg.inv(Y0 * np.eye(P) + 1j * B)
    Theta = 2.0 * Y0 * A - np.eye(P)
    return Theta[K:, :K], A

# ---------------------------------------------------------------------
# 2. Exact Zhang26 Sensitivity S(b) and Outer-Product Gradient (Eq. 26)
# ---------------------------------------------------------------------
def zhang26_S_and_grad_eq26(A, comps, K, Y0=1.0):
    """Exact implementation of Zhang26 Eq. (14), (25), (26), (28) in O(NC * P^2)."""
    P = A.shape[0]
    A_I = A[:K, :]
    A_O = A[K:, :]
    S = 0.0
    Psi_sum = np.zeros((P, P), dtype=np.complex128)
    for (m, n) in comps:
        if m == n:
            wc = A[:, m]
        else:
            wc = A[:, m] - A[:, n]
        wc_I = wc[:K]
        wc_O = wc[K:]
        nI2 = float(np.vdot(wc_I, wc_I).real)
        nO2 = float(np.vdot(wc_O, wc_O).real)
        S += nO2 * nI2
        # Aw_hat_O^* = A[:, K:] @ wc_O^*
        vO = A[:, K:] @ wc_O.conj()
        vI = A[:, :K] @ wc_I.conj()
        Psi_sum += nI2 * np.outer(wc, vO) + nO2 * np.outer(vI, wc)
    S *= 4.0 * Y0**2
    grad_B = 8.0 * Y0**2 * Psi_sum.imag
    grad_B = 0.5 * (grad_B + grad_B.T)
    grad_b = np.empty(len(comps), dtype=np.float64)
    for idx, (m, n) in enumerate(comps):
        if m == n:
            grad_b[idx] = grad_B[m, m]
        else:
            grad_b[idx] = grad_B[m, m] + grad_B[n, n] - 2.0 * grad_B[m, n]
    return S, grad_B, grad_b

# ---------------------------------------------------------------------
# 3. Our Breakthrough 1: Exact O(P^3) Graph-Laplacian Adjoint Gradient
# ---------------------------------------------------------------------
def graph_laplacian_S_and_grad(A, mask_off, mask_diag, K, Y0=1.0):
    """
    Exact O(P^3) evaluation of S(b) and grad_B S for ANY graph topology
    specified by symmetric binary adjacency mask_off (0 on diag) and mask_diag (len P).
    """
    P = A.shape[0]
    A_I = A[:K, :]
    A_O = A[K:, :]
    # Gram matrices: O(P^2 * K) and O(P^2 * N) -> total O(P^3)
    R_I = A_I.conj().T @ A_I  # P x P Hermitian
    R_O = A_O.conj().T @ A_O  # P x P Hermitian
    dI_diag = R_I.diagonal().real  # ||(A_{:,p})_I||^2
    dO_diag = R_O.diagonal().real  # ||(A_{:,p})_O||^2
    # Pairwise squared norms for all inter-port edges (p, q):
    # ||w_{pq,I}||^2 = dI_p + dI_q - 2 Re(R_I[p, q])
    D_I = dI_diag[:, None] + dI_diag[None, :] - 2.0 * R_I.real
    D_O = dO_diag[:, None] + dO_diag[None, :] - 2.0 * R_O.real

    # Edge weights W_I[p, q] = mask_off[p, q] * D_I[p, q] (symmetric, zero diag)
    W_I = mask_off * D_I
    W_O = mask_off * D_O

    # Sensitivity S = 4 Y0^2 [ sum_p mask_diag[p] dI_p dO_p + 0.5 sum_{p!=q} mask_off[p,q] D_I[p,q] D_O[p,q] ]
    S = 4.0 * Y0**2 * (np.dot(mask_diag * dI_diag, dO_diag) + 0.5 * np.sum(W_I * D_O))

    # Weighted Graph Laplacians L_I, L_O (real symmetric P x P):
    # sum_{c in C} alpha_c v_c v_c^T = diag(mask_diag * d_diag + sum_q W[:, q]) - W
    L_I = np.diag(mask_diag * dI_diag + np.sum(W_I, axis=1)) - W_I
    L_O = np.diag(mask_diag * dO_diag + np.sum(W_O, axis=1)) - W_O

    # Exact matrix contraction for sum_c Psi_c:
    # sum_c dI_c (A v_c) (A[:,K:] A[K:,:]^* v_c)^T = A L_I (A[:,K:] A[K:,:]^*)^T
    # Wait: A is complex symmetric (A^T = A), so A[K:,:]^* = (A[:,K:])^H,
    # and (A[:,K:] @ A[K:,:].conj())^T = A[K:,:].conj().T @ A[:,K:].T = A[K:,:].conj().T @ A[K:,:] = R_O ... WAIT:
    # Let's NOT assume anything carelessly:
    # vO_c = A[:, K:] @ (A[K:, :] @ v_c)^* = (A[:, K:] @ A[K:, :].conj()) @ v_c  (since v_c is real!)
    # So sum_c dI_c (A v_c) (vO_c)^T = A @ L_I @ (A[:, K:] @ A[K:, :].conj()).T
    # Similarly vI_c = (A[:, :K] @ A[:K, :].conj()) @ v_c
    # So sum_c dO_c vI_c (A v_c)^T = (A[:, :K] @ A[:K, :].conj()) @ L_O @ A.T
    M_O = A[:, K:] @ A_O.conj()  # P x P (wait: A[:,K:] is P x N, A_O^* is N x P -> P x P)
    M_I = A[:, :K] @ A_I.conj()  # P x P (P x K @ K x P -> P x P)
    Psi_sum = (A @ L_I) @ M_O.T + M_I @ (L_O @ A.T)
    grad_B = 8.0 * Y0**2 * Psi_sum.imag
    grad_B = 0.5 * (grad_B + grad_B.T)
    return S, grad_B

# ---------------------------------------------------------------------
# 4. Our Breakthrough 2: Exact Scattering-Completion + Closed-Form Takagi X33*(phi)
# ---------------------------------------------------------------------
def takagi_symmetric(G):
    """
    Exact polar factor X33* = -W W^T of complex symmetric G (G = G^T) minimizing Re Tr(G X33^H)
    over USym(n). When G is nonsingular (s_min > 0), the unique unitary polar factor
    U_polar = U V^H from standard SVD G = U diag(s) V^H is AUTOMATICALLY complex symmetric
    even under arbitrary singular value degeneracy!
    For exact zero singular values (if any), complete with symmetric unitary on nullspace.
    """
    G = 0.5 * (G + G.T)
    U, s, Vh = svd(G, full_matrices=True)
    if s[-1] > 1e-12 * max(s[0], 1.0):
        X33 = -(U @ Vh)
    else:
        r = int(np.sum(s > 1e-12 * max(s[0], 1.0)))
        X33 = -(U[:, :r] @ Vh[:r, :])
        if r < G.shape[0]:
            # Nullspace of G^H is spanned by U[:, r:], complete symmetrically
            Un = U[:, r:]
            X33 -= Un @ Un.T
    X33 = 0.5 * (X33 + X33.T)
    return U, s, X33

def eval_reduced_S_and_X33(phi, U1, U2, V, sig, F_star, Y0=1.0):
    """
    Given phi in R^K, construct X11(phi), L_I(phi), exact global-optimal X33*(phi),
    full Theta*(phi), and exact S*(phi).
    """
    N, K = F_star.shape
    P = N + K
    d = np.sqrt(np.maximum(1.0 - sig**2, 0.0))
    x11_diag = np.exp(1j * phi) * d
    X11 = np.diag(x11_diag)
    X22 = -np.conj(X11)

    Theta_II = V.conj() @ (x11_diag[:, None] * V.conj().T)
    Theta_II = 0.5 * (Theta_II + Theta_II.T)
    C0 = np.eye(N, dtype=np.complex128) + U1 @ (np.diag(X22)[:, None] * U1.T)

    # Top K rows of A_tilde = I + Theta: ONLY depends on phi!
    Atilde_I = np.hstack([np.eye(K, dtype=np.complex128) + Theta_II, F_star.T])  # K x P
    # Gram R_I = Atilde_I^H Atilde_I (P x P)
    R_I = Atilde_I.conj().T @ Atilde_I
    dI_diag = R_I.diagonal().real
    D_I = dI_diag[:, None] + dI_diag[None, :] - 2.0 * R_I.real
    np.fill_diagonal(D_I, 0.0)
    # Fully connected: mask_off = 1 - I, mask_diag = 1
    L_I = np.diag(dI_diag + np.sum(D_I, axis=1)) - D_I
    L_OO = L_I[K:, K:]

    # Exact complex-symmetric Takagi matrix G = U2^H L_OO U2^*
    G = U2.conj().T @ L_OO @ U2.conj()
    W, s_tak, X33 = takagi_symmetric(G)

    # Construct full Theta*
    Theta_OO = U1 @ (np.diag(X22)[:, None] * U1.T) + U2 @ X33 @ U2.T
    Theta_OO = 0.5 * (Theta_OO + Theta_OO.T)
    Theta = np.block([[Theta_II, F_star.T], [F_star, Theta_OO]])
    Atilde_O = np.hstack([F_star, np.eye(N) + Theta_OO])
    # Exact S = (1 / (4 Y0^2)) Tr(Atilde_O L_I Atilde_O^H)
    S_val = float(np.sum((Atilde_O @ L_I) * Atilde_O.conj()).real) / (4.0 * Y0**2)
    return S_val, Theta, X33, s_tak, L_I

# ---------------------------------------------------------------------
# RUN ALL VERIFICATIONS!
# ---------------------------------------------------------------------
if __name__ == "__main__":
    N, K = 64, 4
    P = N + K
    F_star = make_zhang26_target(N=N, K=K, seed=42)
    comps = fc_components(P)
    mask_off = np.ones((P, P), dtype=np.float64) - np.eye(P)
    mask_diag = np.ones(P, dtype=np.float64)

    # 1. Compute full SVD of F*
    U, sig, Vh = svd(F_star, full_matrices=True)
    U1, U2 = U[:, :K], U[:, K:]
    V = Vh.conj().T
    print(f"N={N}, K={K}, P={P}, NC={len(comps)}, d_fc={len(comps) - 2*N*K}")
    print(f"Singular values of F*: {np.round(sig, 6)}, ||F*||_2={sig[0]:.6f}")

    # 2. Construct nominal realization (Zhang26 Remark 2 / [8]: phi=0, X33=I or random)
    # Test our manifold parameterization at random (phi, X33)
    rng = np.random.default_rng(123)
    phi0 = rng.uniform(-np.pi, np.pi, size=K)
    Z0 = rng.standard_normal((N - K, N - K))
    Z0 = 0.5 * (Z0 + Z0.T)
    X33_0 = np.linalg.solve(np.eye(N - K) + 1j * Z0, np.eye(N - K) - 1j * Z0)
    d = np.sqrt(1.0 - sig**2)
    X11_0 = np.diag(np.exp(1j * phi0) * d)
    Theta_0 = np.block([
        [V.conj() @ X11_0 @ V.conj().T, F_star.T],
        [F_star, -U1 @ X11_0.conj() @ U1.T + U2 @ X33_0 @ U2.T]
    ])
    print("Random manifold point checks:")
    print(f"  ||Theta^H Theta - I||_F = {np.linalg.norm(Theta_0.conj().T @ Theta_0 - np.eye(P)):.3e}")
    print(f"  ||Theta - Theta^T||_F   = {np.linalg.norm(Theta_0 - Theta_0.T):.3e}")
    B0, smin0, im0 = Theta_to_B(Theta_0)
    F_rec0, A0 = R_from_B(B0, K)
    print(f"  smin(I+Theta0)={smin0:.3e}, max|Im(B)|={im0:.3e}, ||R(B0)-F*||_F={np.linalg.norm(F_rec0 - F_star):.3e}")

    # 3. Verify Breakthrough 1 (O(P^3) Graph-Laplacian vs Zhang26 Eq. (26) O(NC P^2))
    t0 = time.perf_counter()
    S_ref, gB_ref, gb_ref = zhang26_S_and_grad_eq26(A0, comps, K)
    t_eq26 = (time.perf_counter() - t0) * 1e3

    t0 = time.perf_counter()
    for _ in range(10):
        S_gl, gB_gl = graph_laplacian_S_and_grad(A0, mask_off, mask_diag, K)
    t_gl = (time.perf_counter() - t0) * 1e3 / 10.0

    print("\n--- Breakthrough 1: O(P^3) Graph-Laplacian vs Zhang26 Eq. (26) ---")
    print(f"  S_ref = {S_ref:.10f}, S_gl = {S_gl:.10f}, rel_err = {abs(S_ref - S_gl)/S_ref:.3e}")
    print(f"  ||grad_B_ref - grad_B_gl|| / ||grad_B_ref|| = {np.linalg.norm(gB_ref - gB_gl)/np.linalg.norm(gB_ref):.3e}")
    print(f"  Time Eq.(26) = {t_eq26:.2f} ms vs Graph-Laplacian = {t_gl:.3f} ms  =>  {t_eq26/t_gl:.1f}x faster!")

    # 4. Verify Breakthrough 2: Nominal realization [8] vs Closed-Form Takagi X33*(phi) + K-dim phi opt!
    # Standard nominal completion [8]: X11 = +sqrt(I - Sig^2) (phi=0), X33 = +I_{N-K} (wait: check both +I and -I)
    for label, x33_val in [("X33=+I (phi=0)", np.eye(N - K)), ("X33=jI (phi=0)", 1j * np.eye(N - K)), ("Random X33", X33_0)]:
        X11_n = np.diag(d)
        Th_n = np.block([
            [V.conj() @ X11_n @ V.conj().T, F_star.T],
            [F_star, -U1 @ X11_n @ U1.T + U2 @ x33_val @ U2.T]
        ])
        A_n = 0.5 * (np.eye(P) + Th_n)
        S_n, _ = graph_laplacian_S_and_grad(A_n, mask_off, mask_diag, K)
        _, sm_n, _ = Theta_to_B(Th_n)
        print(f"  Nominal [{label}]: S = {S_n:.4f}, smin(I+Theta) = {sm_n:.3e}")

    # Now evaluate our closed-form Takagi at phi=0 AND optimize over phi in R^K!
    t0 = time.perf_counter()
    S_tak0, Th_tak0, X33_tak0, s_tak0, _ = eval_reduced_S_and_X33(np.zeros(K), U1, U2, V, sig, F_star)
    t_one_tak = (time.perf_counter() - t0) * 1e3
    B_tak0, sm_tak0, im_tak0 = Theta_to_B(Th_tak0)
    F_tak0, A_tak0 = R_from_B(B_tak0, K)
    S_tak0_check, _ = graph_laplacian_S_and_grad(A_tak0, mask_off, mask_diag, K)
    print(f"\n--- Breakthrough 2: Single Takagi Solve at phi=0 ({t_one_tak:.2f} ms) ---")
    print(f"  S_tak(phi=0) = {S_tak0:.6f} (re-checked from B: {S_tak0_check:.6f})")
    print(f"  smin(I+Theta*) = {sm_tak0:.4e}, max|Im(B*)| = {im_tak0:.3e}, max|B*| = {np.max(np.abs(B_tak0)):.3f}")
    print(f"  ||R(B*) - F*||_F = {np.linalg.norm(F_tak0 - F_star):.3e}")

    # Optimize over K=4 scalar phases phi using Powell/Nelder-Mead/L-BFGS-B!
    t0 = time.perf_counter()
    def obj_phi(phi):
        val, _, _, _, _ = eval_reduced_S_and_X33(phi, U1, U2, V, sig, F_star)
        return val
    # Quick multi-start over 4D torus
    best_res = None
    for init_phi in [np.zeros(K), np.full(K, np.pi), np.full(K, 0.5*np.pi), np.full(K, -0.5*np.pi)]:
        res = minimize(obj_phi, init_phi, method='BFGS', options={'gtol': 1e-6, 'maxiter': 50})
        if best_res is None or res.fun < best_res.fun:
            best_res = res
    t_opt = (time.perf_counter() - t0) * 1e3
    S_opt, Th_opt, X33_opt, s_opt, _ = eval_reduced_S_and_X33(best_res.x, U1, U2, V, sig, F_star)
    B_opt, sm_opt, im_opt = Theta_to_B(Th_opt)
    F_opt, A_opt = R_from_B(B_opt, K)
    S_opt_check, gB_opt = graph_laplacian_S_and_grad(A_opt, mask_off, mask_diag, K)

    # Check Riemannian projected gradient norm ||P_T grad_b S|| at our solution!
    # Wait: compute b_opt and check!
    print(f"\n--- Breakthrough 2: Full K={K}-Dim Torus + Closed-Form Takagi Global Opt ({t_opt:.2f} ms total!) ---")
    print(f"  Optimal phi* = {np.round(best_res.x, 4)}")
    print(f"  S_opt = {S_opt:.6f} (re-checked from B*: {S_opt_check:.6f})")
    print(f"  smin(I+Theta*) = {sm_opt:.4e}, max|Im(B*)| = {im_opt:.3e}, max|B*| = {np.max(np.abs(B_opt)):.3f}")
    print(f"  ||R(B*) - F*||_F = {np.linalg.norm(F_opt - F_star):.3e}")
    print(f"  S_nom(X33=+I) / S_opt = {673.7 / S_opt:.2f}x (or vs X33=+I: {graph_laplacian_S_and_grad(0.5*(np.eye(P)+np.block([[V.conj()@np.diag(d)@V.conj().T, F_star.T],[F_star, -U1@np.diag(d)@U1.T + U2@U2.T]])), mask_off, mask_diag, K)[0] / S_opt:.2f}x)")

    # 5. Quick check of stationarity on the FULL 2346-dim manifold!
    # Assemble C(b*) (512 x 2346) ONCE just to verify ||P_T grad_b S(b*)|| ~ 0!
    t0 = time.perf_counter()
    C_mat = np.empty((2 * N * K, len(comps)), dtype=np.float64)
    A_O_opt = A_opt[K:, :]
    A_I_opt = A_opt[:K, :]
    for idx, (m, n) in enumerate(comps):
        if m == n:
            wO = A_O_opt[:, m]
            wI = A_I_opt[:, m]
        else:
            wO = A_O_opt[:, m] - A_O_opt[:, n]
            wI = A_I_opt[:, m] - A_I_opt[:, n]
        Jc = (-2j) * np.outer(wO, wI)
        v = Jc.reshape(-1, order='F')
        C_mat[:N*K, idx] = v.real
        C_mat[N*K:, idx] = v.imag
    t_C = (time.perf_counter() - t0) * 1e3
    t0 = time.perf_counter()
    Q_c, _ = qr(C_mat.T, mode='economic')
    t_qr = (time.perf_counter() - t0) * 1e3
    gb_opt = np.empty(len(comps), dtype=np.float64)
    for idx, (m, n) in enumerate(comps):
        if m == n:
            gb_opt[idx] = gB_opt[m, m]
        else:
            gb_opt[idx] = gB_opt[m, m] + gB_opt[n, n] - 2.0 * gB_opt[m, n]
    p_T = gb_opt - Q_c @ (Q_c.T @ gb_opt)
    print(f"\n--- Exact KKT / Manifold Stationarity Verification at our Closed-Form Solution ---")
    print(f"  ||grad_b S|| = {np.linalg.norm(gb_opt):.4e}")
    print(f"  ||P_T grad_b S|| (on FULL 1834-dim manifold!) = {np.linalg.norm(p_T):.4e}")
    print(f"  (BTW: ONE single Zhang26 Alg.1 QR of C^T took {t_qr:.2f} ms, + assemble C {t_C:.2f} ms!)")
