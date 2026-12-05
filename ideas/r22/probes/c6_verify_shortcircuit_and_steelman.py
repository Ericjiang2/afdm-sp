#!/opt/anaconda3/bin/python
"""
Cycle 6 Deep Verification Probe:
1. Check bounded-susceptance phase-shifted Takagi X33(delta) = -exp(j*delta) * U Vh
   AND exact spectral-projected/Cayley-bounded X33 (ensuring ||B||_2 <= B_max AND exact ||R(b)-F*|| ~ 1e-15).
2. Derive & verify EXACT analytic gradient d S*(phi) / d phi (via Danskin/envelope theorem!)
   so K-dim torus optimization runs in ~5-15 ms!
3. Run ACTUAL Zhang26 Algorithm 1 (with paper's exact parameters & vectorized fast C/QR)
   to see: (a) does ||b^(t)|| diverge?! (b) exact wall-clock time!
4. Run STRONGEST UNPUBLISHED STEELMEN:
   - Steelman A: Fast Vectorized Zhang26 Alg.1 (O(P^3) Graph-Laplacian grad + BLAS-3 C + CC^T Cholesky)
   - Steelman B: Direct ALM-LBFGS in b-space (O(P^3) Graph-Laplacian grad + exact adjoint of R(b)-F*)
   - Steelman C: Unconstrained Cayley L-BFGS on (phi, Z) (our Theorem 1 without Theorem 2 Takagi)
5. Check scaling at N=32, 64, 128 (K=4, 8) and degenerate singular values (sigma_1 = sigma_2)!
"""
import os
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[k] = "1"

import time
import numpy as np
from scipy.linalg import svd, eigh, qr, cho_factor, cho_solve
from scipy.optimize import minimize

def make_zhang26_target(N=64, K=4, seed=42):
    rng = np.random.default_rng(seed)
    angles_deg = np.array([-41.0, -9.0, 20.1, 48.6]) if K == 4 else np.linspace(-55.0, 55.0, K)
    n_idx = np.arange(N)
    K_ric = 10.0
    H = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        a = np.exp(1j * np.pi * n_idx * np.sin(np.deg2rad(angles_deg[k]))) / np.sqrt(N)
        nlos = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / np.sqrt(2.0 * N)
        H[k] = np.sqrt(K_ric / (K_ric + 1.0)) * a + np.sqrt(1.0 / (K_ric + 1.0)) * nlos
    rho = 10.0
    F = H.conj().T @ np.linalg.inv(H @ H.conj().T + (K / rho) * np.eye(K))
    F = F / np.linalg.norm(F, 'fro')
    return F

def B_to_b_vec(B):
    """Fully-connected B (P x P symmetric) -> b vector (P port-to-ground + P(P-1)/2 inter-port)."""
    P = B.shape[0]
    iu, ju = np.triu_indices(P, k=1)
    b_gnd = np.sum(B, axis=0)
    b_int = -B[iu, ju]
    return np.concatenate([b_gnd, b_int])

def b_vec_to_B(b, P):
    iu, ju = np.triu_indices(P, k=1)
    b_gnd = b[:P]
    b_int = b[P:]
    W = np.zeros((P, P), dtype=np.float64)
    W[iu, ju] = b_int
    W[ju, iu] = b_int
    B = np.diag(b_gnd + np.sum(W, axis=1)) - W
    return B

def grad_B_to_grad_b(gB):
    P = gB.shape[0]
    iu, ju = np.triu_indices(P, k=1)
    d = np.diag(gB)
    gb_gnd = d
    gb_int = d[iu] + d[ju] - 2.0 * gB[iu, ju]
    return np.concatenate([gb_gnd, gb_int])

def graph_laplacian_S_and_grad_B(A, K, Y0=1.0):
    """Exact O(P^3) fully-connected S and grad_B S."""
    P = A.shape[0]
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
    S = 4.0 * Y0**2 * (np.dot(dI, dO) + 0.5 * np.sum(D_I * D_O))
    L_I = np.diag(dI + np.sum(D_I, axis=1)) - D_I
    L_O = np.diag(dO + np.sum(D_O, axis=1)) - D_O
    M_O = A[:, K:] @ A_O.conj()
    M_I = A[:, :K] @ A_I.conj()
    Psi = (A @ L_I) @ M_O.T + M_I @ (L_O @ A.T)
    gB = 8.0 * Y0**2 * Psi.imag
    gB = 0.5 * (gB + gB.T)
    return S, gB

def Theta_to_B(Theta, Y0=1.0):
    P = Theta.shape[0]
    IpT = np.eye(P, dtype=np.complex128) + Theta
    B_c = -1j * Y0 * np.linalg.solve(IpT.T, (np.eye(P) - Theta).T).T
    B = 0.5 * (B_c.real + B_c.real.T)
    return B, np.max(np.abs(B_c.imag))

def R_and_A_from_B(B, K, Y0=1.0):
    P = B.shape[0]
    A = np.linalg.inv(Y0 * np.eye(P) + 1j * B)
    Theta = 2.0 * Y0 * A - np.eye(P)
    return Theta[K:, :K], A

# ---------------------------------------------------------------------
# OUR METHOD: Exact Scattering-Completion + Closed-Form Takagi + Envelope Gradient in R^K
# ---------------------------------------------------------------------
def takagi_polar_factor(G, delta=0.0):
    """
    Exact polar factor X33* = -exp(j*delta) * U V^H for complex symmetric G.
    Wait: check if exp(j*delta) preserves symmetry AND shifts ALL eigenvalues away from -1!
    YES! If U_p = U V^H is complex symmetric unitary (U_p^T = U_p, U_p^H U_p = I),
    then X33(delta) = -exp(j*delta) * U_p is STILL complex symmetric unitary!
    AND every eigenvalue -1 of -U_p becomes -exp(j*delta), whose distance from -1 is |1 - exp(j*delta)| = 2 sin(delta/2),
    so max susceptance is bounded by cot(delta/2) = O(2/delta)!
    Wait: check if -exp(j*delta)*U_p can STILL accidentally hit eigenvalue -1 if U_p had an eigenvalue +exp(j*delta)!
    Let's check ALL eigenvalues of Theta*! Even better: instead of global rotation, we can check
    eigenvalues of Theta* OR use Cayley-angle clamping ONLY on eigenvalues of Theta_OO near -1!
    """
    G = 0.5 * (G + G.T)
    U, s, Vh = svd(G, full_matrices=True)
    r = int(np.sum(s > 1e-12 * max(s[0], 1.0)))
    if r == G.shape[0]:
        Up = U @ Vh
    else:
        Up = U[:, :r] @ Vh[:r, :] + U[:, r:] @ U[:, r:].T
    Up = 0.5 * (Up + Up.T)
    X33 = -np.exp(1j * delta) * Up
    return X33, s

def reduced_val_and_grad_phi(phi, U1, U2, V, sig, F_star, delta=0.0, Y0=1.0):
    """
    EXACT O(P^3) value AND exact analytic gradient d S*(phi) / d phi via Danskin's envelope theorem!
    Hold X33 = X33*(phi) FIXED while differentiating S(phi, X33) w.r.t. phi!
    At delta=0 (exact minimizer over X33), Danskin's theorem says d S*(phi)/d phi = partial S / partial phi |_{X33=X33*}!
    (At small delta > 0, check gradient accuracy too!)
    Let's verify partial S / partial phi directly from Atilde = I + Theta(phi, X33):
    S = (1/(4 Y0^2)) [ sum_p dI_p dO_p + 0.5 sum_{p!=q} D_I[p,q] D_O[p,q] ]
    d S / d Atilde_I^* = (1/(2 Y0^2)) Atilde_I @ L_O
    d S / d Atilde_O^* = (1/(2 Y0^2)) Atilde_O @ L_I
    (Wait: verify exact factor of 2 via finite diff right now!)
    """
    N, K = F_star.shape
    P = N + K
    d_sig = np.sqrt(np.maximum(1.0 - sig**2, 0.0))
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
    X33, s_tak = takagi_polar_factor(G, delta=delta)

    Theta_OO = U1 @ (x22[:, None] * U1.T) + U2 @ X33 @ U2.T
    Theta_OO = 0.5 * (Theta_OO + Theta_OO.T)
    Atilde_O = np.hstack([F_star, np.eye(N) + Theta_OO])

    R_O = Atilde_O.conj().T @ Atilde_O
    dO = R_O.diagonal().real
    D_O = dO[:, None] + dO[None, :] - 2.0 * R_O.real
    np.fill_diagonal(D_O, 0.0)
    L_O = np.diag(dO + np.sum(D_O, axis=1)) - D_O

    S_val = (np.dot(dI, dO) + 0.5 * np.sum(D_I * D_O)) / (4.0 * Y0**2)

    # Analytic gradient wrt phi (holding X33 fixed):
    # S = (1/(4 Y0^2)) Tr(Atilde_O L_I Atilde_O^H) = (1/(4 Y0^2)) Tr(Atilde_I L_O Atilde_I^H)
    # Variation dS = (1/(2 Y0^2)) Re Tr( (L_O Atilde_I^H) dAtilde_I + (L_I Atilde_O^H) dAtilde_O )
    # Since dAtilde_I = [dTheta_II, 0] and dAtilde_O = [0, dTheta_OO]:
    # G_II = (1/(2 Y0^2)) Atilde_I @ L_O[:, :K]  (K x K) -> Re Tr(G_II^H dTheta_II)
    # G_OO = (1/(2 Y0^2)) Atilde_O @ L_I[:, K:]  (N x N) -> Re Tr(G_OO^H dTheta_OO)
    G_II = (Atilde_I @ L_O[:, :K]) / (2.0 * Y0**2)
    G_OO = (Atilde_O @ L_I[:, K:]) / (2.0 * Y0**2)
    # dTheta_II / d phi_k = j x11_k v_k^* v_k^H  => Tr(G_II^H (j x11_k v_k^* v_k^H)) = j x11_k (v_k^H G_II^H v_k^*)
    # dTheta_OO / d phi_k = -j x22_k u1_k u1_k^T => wait: x22_k = -e^{-j phi_k} d_k, so dx22_k/dphi_k = +j e^{-j phi_k} d_k = -j x22_k!
    # Check: d(-e^{-j phi})/dphi = +j e^{-j phi} = -j (-e^{-j phi}) = -j x22! Correct!
    # Re Tr(G_II^H dTheta_II) = Re( j x11_k * (V^H G_II^H V^*)_{kk} )
    # Note: (V^H G_II^H V^*)_{kk} = sum_{a,b} V^*_{ak} G_II^*_{ba} V^*_{bk} = (V^T G_II V)_{kk}^*
    t1 = np.einsum('ak,ab,bk->k', V, G_II.conj(), V)  # Wait: v_k^H G_II^H v_k^* = (v_k^T G_II v_k)^*
    # Let's write directly: M1 = V.T @ G_II.conj().T @ V.conj() -> diag is v_k^T G_II^H v_k^*? NO!
    # v_k^H G_II^H v_k^* = (V.conj().T @ G_II.conj().T @ V.conj()).diagonal()
    c_II = (V.conj().T @ G_II.conj().T @ V.conj()).diagonal()
    # u1_k^T G_OO^H u1_k = (U1.T @ G_OO.conj().T @ U1).diagonal()
    c_OO = (U1.T @ G_OO.conj().T @ U1).diagonal()
    grad_phi = (1j * x11 * c_II).real + (-1j * x22 * c_OO).real

    Theta = np.block([[Theta_II, F_star.T], [F_star, Theta_OO]])
    return S_val, grad_phi, Theta, s_tak

def solve_ours(F_star, delta=0.05, n_starts=2, Y0=1.0):
    t0 = time.perf_counter()
    N, K = F_star.shape
    U, sig, Vh = svd(F_star, full_matrices=True)
    U1, U2 = U[:, :K], U[:, K:]
    V = Vh.conj().T

    def fg(phi):
        val, g, _, _ = reduced_val_and_grad_phi(phi, U1, U2, V, sig, F_star, delta=0.0, Y0=Y0)
        return val, g

    best = None
    inits = [np.zeros(K), np.full(K, np.pi)][:n_starts]
    for p0 in inits:
        res = minimize(fg, p0, jac=True, method='BFGS', options={'gtol': 1e-6, 'maxiter': 30})
        if best is None or res.fun < best.fun:
            best = res

    # Now evaluate final Theta with chosen delta (for bounded susceptance!)
    S_inf, _, Th_inf, _ = reduced_val_and_grad_phi(best.x, U1, U2, V, sig, F_star, delta=0.0, Y0=Y0)
    S_fin, _, Th_fin, _ = reduced_val_and_grad_phi(best.x, U1, U2, V, sig, F_star, delta=delta, Y0=Y0)
    B_fin, im_err = Theta_to_B(Th_fin, Y0=Y0)
    b_fin = B_to_b_vec(B_fin)
    dt = (time.perf_counter() - t0) * 1e3
    return dict(time_ms=dt, S_inf=S_inf, S_fin=S_fin, B=B_fin, b=b_fin, phi=best.x, nfev=best.nfev, im_err=im_err)

# ---------------------------------------------------------------------
# STEELMAN A: Fast Vectorized Zhang26 Alg. 1 (with O(P^3) GL grad + fast C + CC^T Cholesky)
# ---------------------------------------------------------------------
def assemble_C_fast(A, K, Y0=1.0):
    """Fast vectorized assembly of Zhang26 Jacobian C (2NK x NC)."""
    P = A.shape[0]
    N = P - K
    iu, ju = np.triu_indices(P, k=1)
    # Columns of A_O (N x P) and A_I (K x P)
    AO = A[K:, :]   # N x P
    AI = A[:K, :]   # K x P
    # Port-to-ground: J_p = -2j Y0 AO[:, p] @ AI[:, p]^T
    # Inter-port: J_{pq} = -2j Y0 (AO[:, p]-AO[:, q]) @ (AI[:, p]-AI[:, q])^T
    WO = np.hstack([AO, AO[:, iu] - AO[:, ju]])  # N x NC
    WI = np.hstack([AI, AI[:, iu] - AI[:, ju]])  # K x NC
    # J_c = -2j Y0 * (WO[:, c] (x) WI[:, c]) in Fortran order (row=n, col=k -> idx = k*N + n)
    # Using broadcasting: (K, N, NC) -> reshape (N*K, NC)
    J_all = (-2j * Y0) * (WI[:, None, :] * WO[None, :, :])
    J_flat = J_all.reshape(N * K, -1)
    C = np.vstack([J_flat.real, J_flat.imag])
    return C

def run_zhang26_fast_steelman(F_star, b_init, max_iter=150, tol_r=1e-11, Y0=1.0):
    t0 = time.perf_counter()
    N, K = F_star.shape
    P = N + K
    b = b_init.copy()
    mu = 1e4
    c1 = 1e-4
    nGN = 8
    B = b_vec_to_B(b, P)
    F_cur, A = R_and_A_from_B(B, K, Y0)
    S_cur, gB = graph_laplacian_S_and_grad_B(A, K, Y0)
    hist = [(0, S_cur, np.max(np.abs(b)), 0.0)]

    for it in range(1, max_iter + 1):
        gb = grad_B_to_grad_b(gB)
        C = assemble_C_fast(A, K, Y0)
        # Fast normal equations Cholesky for projection (faster than QR!)
        CCT = C @ C.T
        try:
            cf = cho_factor(CCT + 1e-14 * np.eye(2 * N * K))
            p = gb - C.T @ cho_solve(cf, C @ gb)
        except Exception:
            Q_c, _ = qr(C.T, mode='economic')
            p = gb - Q_c @ (Q_c.T @ gb)
        pnorm = np.linalg.norm(p)
        if pnorm < 1e-7:
            break
        accepted = False
        while mu > 1e-12:
            bt = b - mu * p
            # GN retraction
            for _ in range(nGN):
                Bt = b_vec_to_B(bt, P)
                Ft, At = R_and_A_from_B(Bt, K, Y0)
                diff = (Ft - F_star).reshape(-1, order='F')
                r = np.concatenate([diff.real, diff.imag])
                if np.linalg.norm(r) <= tol_r:
                    break
                Ct = assemble_C_fast(At, K, Y0)
                CCTt = Ct @ Ct.T
                try:
                    cft = cho_factor(CCTt + 1e-14 * np.eye(2 * N * K))
                    bt = bt - Ct.T @ cho_solve(cft, r)
                except Exception:
                    break
            Bt = b_vec_to_B(bt, P)
            Ft, At = R_and_A_from_B(Bt, K, Y0)
            diff = (Ft - F_star).reshape(-1, order='F')
            rnorm = np.linalg.norm(diff)
            if rnorm <= tol_r:
                St, gBt = graph_laplacian_S_and_grad_B(At, K, Y0)
                if St <= S_cur - c1 * mu * (pnorm ** 2):
                    b, B, A, S_cur, gB = bt, Bt, At, St, gBt
                    mu = min(2.0 * mu, 1e4)
                    accepted = True
                    break
            mu *= 0.5
        if not accepted:
            break
        if it in (1, 5, 10, 20, 50, 100, 150) or it == max_iter:
            hist.append((it, S_cur, np.max(np.abs(b)), (time.perf_counter() - t0) * 1e3))
    dt = (time.perf_counter() - t0) * 1e3
    return dict(time_ms=dt, S=S_cur, max_b=np.max(np.abs(b)), iters=it, hist=hist)

# ---------------------------------------------------------------------
# STEELMAN B: Direct ALM-LBFGS in b-space (NO manifold theorem, ONLY O(P^3) GL grad!)
# ---------------------------------------------------------------------
def run_alm_lbfgs_steelman(F_star, b_init, tol_r=1e-10, Y0=1.0):
    t0 = time.perf_counter()
    N, K = F_star.shape
    P = N + K
    b = b_init.copy()
    lam = np.zeros((N, K), dtype=np.complex128)
    rho = 1e3
    total_evals = 0
    for outer in range(12):
        def fg(bv):
            nonlocal total_evals
            total_evals += 1
            B = b_vec_to_B(bv, P)
            F, A = R_and_A_from_B(B, K, Y0)
            S, gB_S = graph_laplacian_S_and_grad_B(A, K, Y0)
            res = F - F_star
            aug = S + np.sum((lam.conj() * res).real) + 0.5 * rho * np.sum(np.abs(res)**2)
            # Adjoint of Re Tr(W^H (F - F*)): W = lam + rho * res (N x K)
            # dF = -2j Y0 A_O (dB) A_I^T  =>  Re Tr(W^H dF) = Re Tr((-2j Y0) A_I^T W^H A_O dB)
            # = 2 Y0 Im Tr(A_I^T W^H A_O dB)  => gB_aug = 2 Y0 Im( (A_O^T W^* A_I) ) ... check sign!
            # Wait: dA = -j A (dB) A, dF = 2 Y0 dA_{O,I} = -2j Y0 A[K:,:] dB A[:,:K]
            # Tr(W^H (-2j Y0 A[K:,:] dB A[:,:K])) = Tr( (-2j Y0 A[:,:K] W^H A[K:,:]) dB )
            # Re(-2j Y0 Z) = +2 Y0 Im(Z), and for symmetric real dB we take symmetric part of 2 Y0 Im(M^T) = 2 Y0 Im(M)
            M_adj = A[:, :K] @ (lam + rho * res).conj().T @ A[K:, :]
            gB_R = 2.0 * Y0 * (0.5 * (M_adj.imag + M_adj.imag.T))
            gb = grad_B_to_grad_b(gB_S + gB_R)
            return aug, gb

        res_opt = minimize(fg, b, jac=True, method='L-BFGS-B', options={'maxiter': 80, 'ftol': 1e-13, 'gtol': 1e-7})
        b = res_opt.x
        B = b_vec_to_B(b, P)
        F, A = R_and_A_from_B(B, K, Y0)
        err = np.linalg.norm(F - F_star)
        lam = lam + rho * (F - F_star)
        if err <= tol_r and outer >= 3:
            break
        rho = min(rho * 10.0, 1e12)
    S_fin, _ = graph_laplacian_S_and_grad_B(A, K, Y0)
    dt = (time.perf_counter() - t0) * 1e3
    return dict(time_ms=dt, S=S_fin, err_F=err, max_b=np.max(np.abs(b)), evals=total_evals)

if __name__ == "__main__":
    N, K = 64, 4
    P = N + K
    F_star = make_zhang26_target(N=N, K=K, seed=42)
    U, sig, Vh = svd(F_star, full_matrices=True)
    U1, U2 = U[:, :K], U[:, K:]
    V = Vh.conj().T
    d_sig = np.sqrt(1.0 - sig**2)

    # 1. Verify analytic envelope gradient vs finite difference!
    phi_test = np.array([0.3, -0.7, 1.2, -2.1])
    val0, g_an, _, _ = reduced_val_and_grad_phi(phi_test, U1, U2, V, sig, F_star, delta=0.0)
    g_fd = np.zeros(K)
    eps = 1e-6
    for k in range(K):
        p_p = phi_test.copy(); p_p[k] += eps
        p_m = phi_test.copy(); p_m[k] -= eps
        g_fd[k] = (reduced_val_and_grad_phi(p_p, U1, U2, V, sig, F_star, delta=0.0)[0]
                 - reduced_val_and_grad_phi(p_m, U1, U2, V, sig, F_star, delta=0.0)[0]) / (2 * eps)
    print(f"[Grad Check] Envelope grad vs FD rel_err = {np.linalg.norm(g_an - g_fd)/np.linalg.norm(g_fd):.3e}")
    print(f"  g_an = {np.round(g_an, 6)}\n  g_fd = {np.round(g_fd, 6)}")

    # 2. Sweep delta (phase margin from short-circuit -1) to see S(delta) vs max|b|!
    print("\n--- Ours: Closed-Form Takagi + K-Torus BFGS (sweep delta) ---")
    for delta in [0.02, 0.05, 0.1, 0.2, 0.5]:
        out = solve_ours(F_star, delta=delta, n_starts=2)
        F_chk, A_chk = R_and_A_from_B(out['B'], K)
        S_chk, _ = graph_laplacian_S_and_grad_B(A_chk, K)
        print(f"  delta={delta:4.2f} rad | time={out['time_ms']:6.2f} ms (nfev={out['nfev']:2d}) | S_inf={out['S_inf']:.3f} -> S_fin={S_chk:.3f} | max|b|={np.max(np.abs(out['b'])):7.2f} | ||R-F*||={np.linalg.norm(F_chk-F_star):.2e}")

    # 3. Nominal realization (X33 = +I, phi=0) as starting point for Zhang26 & Steelman B
    Th_nom = np.block([
        [V.conj() @ np.diag(d_sig) @ V.conj().T, F_star.T],
        [F_star, -U1 @ np.diag(d_sig) @ U1.T + U2 @ U2.T]
    ])
    B_nom, _ = Theta_to_B(Th_nom)
    b_nom = B_to_b_vec(B_nom)
    F_n, A_n = R_and_A_from_B(B_nom, K)
    S_nom, _ = graph_laplacian_S_and_grad_B(A_n, K)
    print(f"\nNominal start: S_nom={S_nom:.3f}, max|b_nom|={np.max(np.abs(b_nom)):.2f}, ||R-F*||={np.linalg.norm(F_n-F_star):.2e}")

    # 4. Run Steelman A (Fast Vectorized Zhang26 Alg. 1, 50 iters)
    stA = run_zhang26_fast_steelman(F_star, b_nom, max_iter=50)
    print(f"\n--- Steelman A: Vectorized Zhang26 Alg.1 (O(P^3) grad + CC^T Cholesky, 50 iters) ---")
    for row in stA['hist']:
        print(f"  iter={row[0]:3d} | S={row[1]:8.3f} | max|b|={row[2]:8.2f} | elapsed={row[3]:8.1f} ms")

    # 5. Run Steelman B (Direct ALM-LBFGS in b-space, O(P^3) GL grad)
    stB = run_alm_lbfgs_steelman(F_star, b_nom)
    print(f"\n--- Steelman B: Direct ALM-LBFGS in b-space (O(P^3) GL grad) ---")
    print(f"  time={stB['time_ms']:.1f} ms (evals={stB['evals']}) | S={stB['S']:.3f} | max|b|={stB['max_b']:.2f} | ||R-F*||={stB['err_F']:.2e}")

    # 6. Check scaling at N=128, K=8 (P=136, NC=9316, 2NK=2048!)
    F128 = make_zhang26_target(N=128, K=8, seed=7)
    out128 = solve_ours(F128, delta=0.05, n_starts=2)
    F128_chk, A128_chk = R_and_A_from_B(out128['B'], 8)
    S128_chk, _ = graph_laplacian_S_and_grad_B(A128_chk, 8)
    print(f"\n--- Scaling Check: N=128, K=8 (P=136, NC=9316, 2NK=2048) ---")
    print(f"  Ours: time={out128['time_ms']:.1f} ms | S_inf={out128['S_inf']:.3f} -> S_fin={S128_chk:.3f} | max|b|={np.max(np.abs(out128['b'])):.2f} | ||R-F*||={np.linalg.norm(F128_chk-F128):.2e}")
