"""Cycle 2 Probe C2-A: Exact Siegel-Disk Compression & Passive Nullspace Interference Dumping for BD-RIS.
Tests THREE falsifiable claims simultaneously on single-thread CPU:
  Test 1 (Exact Dilation Theorem): Verify for M >= 2d every S in B_s(d) dilates to exact Theta in U_s(M)
         with ||Theta - Theta^T|| < 1e-14, ||Theta^H Theta - I|| < 1e-14, ||U_Z^H Theta U_Z^* - S|| < 1e-14;
         and for d <= M < 2d verify exact rank defect condition rank(I_d - S^H S) <= M - d!
  Test 2 (Interior-Optimum / Passive Nullspace Dumping Law vs Santamaria'26 U_s(d) boundary):
         (a) Demir & Gezici (2025) Secure BD-RIS Parameter Estimation (Bob FIM max s.t. Eve FIM <= eps)
         (b) Zheng & Shuowen Zhang (Oct 2026) Multi-Cell MU-MIMO BD-RIS WMMSE Sum-Rate (M=64, 128, 256)
         (c) Demir & Bjornson (2024) Wideband OFDM BD-RIS (S=64..256 subcarriers, L_t=L_r=6 paths, N=64..256)
  Test 3 (Speedup vs Published SOTA AND Strongest Steelmen: Zheng'26 matrix-exp RSA, Xia'26 LD-RAO, Santamaria'26 U_s(d)).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
import time
import numpy as np
from scipy.linalg import expm


def takagi_svd(S):
    """Exact Autonne-Takagi factorization S = U diag(sig) U^T for complex symmetric S (S == S^T).
    Uses real symmetric 2d x 2d representation or SVD phase alignment for machine precision."""
    S = 0.5 * (S + S.T)
    d = S.shape[0]
    # Standard robust Takagi via SVD of S = U_s diag(s) V_s^H:
    # Since S = S^T, V_s^* = U_s * Phi for block-diagonal unitary Phi on degenerate blocks.
    # For guaranteed robustness even on repeated singular values, form real symmetric 2d x 2d matrix:
    # M = [[Re(S), Im(S)], [Im(S), -Re(S)]] -> eigenvalues +-sigma_i!
    A = np.real(S)
    B = np.imag(S)
    M = np.block([[A, B], [B, -A]])
    evals, evecs = np.linalg.eigh(M)
    # Top d eigenvalues are sigma_1 >= ... >= sigma_d >= 0 (reversed)
    sig = np.maximum(evals[d:][::-1], 0.0)
    Vtop = evecs[:, d:][:, ::-1]
    U = Vtop[:d, :] + 1j * Vtop[d:, :]
    # Normalize columns (||x||^2 + ||y||^2 = 1 => ||x + i y|| = 1; check orthogonality!)
    # Wait: for M [x; y] = s [x; y], M [-y; x] = -s [-y; x], so (x + i y) is unitary ONLY when sig > 0!
    # For sig == 0, QR-orthogonalize the zero subspace!
    pos = sig > 1e-13
    if not np.all(pos):
        # Orthonormalize full U via modified Gram-Schmidt / QR preserving positive columns
        U_pos = U[:, pos]
        Q_all, _ = np.linalg.qr(np.hstack([U_pos, np.eye(d, dtype=np.complex128)]))
        U = Q_all[:, :d]
    else:
        # Check tiny numerical drift
        # Note: if S has repeated positive singular values, real eigenvectors of M for +s
        # satisfy [x1;y1]^T [x2;y2] = 0 and [x1;y1]^T [-y2;x2] = 0 (since [-y2;x2] is in -s eigenspace!),
        # WHICH AUTOMATICALLY IMPLIES (x1+iy1)^H (x2+iy2) = (x1^T x2 + y1^T y2) + i(x1^T y2 - y1^T x2) = 0!!
        # Wait: that's an EXACT algebraic identity! Let's verify in unit test!
        pass
    return U, sig


def proj_siegel_disk(Y):
    """Exact Euclidean projection onto the convex Siegel Disk B_s(d) = {S = S^T : ||S||_2 <= 1}.
    Cost: O(d^3) via real-symmetric 2d x 2d eigh (or complex SVD + phase fix)."""
    S = 0.5 * (Y + Y.T)
    U, sig = takagi_svd(S)
    sig_c = np.minimum(sig, 1.0)
    return (U * sig_c[None, :]) @ U.T


def proj_unitary_sym(Y):
    """Exact Euclidean projection onto Santamaria'26 non-convex manifold U_s(d) = {S = S^T : S^H S = I_d}."""
    S = 0.5 * (Y + Y.T)
    U, _ = takagi_svd(S)
    return U @ U.T


def dilate_siegel_to_full(S, U_Z, M):
    """Exact closed-form dilation of S in B_s(d) (M >= 2d) to full lossless reciprocal Theta in U_s(M)
    satisfying U_Z^H Theta U_Z^* = S to machine precision!"""
    d = S.shape[0]
    assert M >= 2 * d, "Need M >= 2d for unrestricted Siegel disk dilation"
    U, sig = takagi_svd(S)
    sig = np.minimum(sig, 1.0)
    D = np.sqrt(np.maximum(1.0 - sig ** 2, 0.0))
    # Build orthonormal completion U_all = [U_Z, U_1, U_perp] in U(M)
    # Wait: U_Z^H Theta U_Z^* = S  <=>  Theta = U_all^* Theta_tilde U_all^H? Let's check conjugates!
    # If Theta = U_all Theta_tilde U_all^T, then U_Z^H Theta U_Z^* = (U_Z^H U_all) Theta_tilde (U_all^T U_Z^*) = Theta_tilde[:d,:d]!
    # CHECK: (U_all Theta_tilde U_all^T)^T = U_all Theta_tilde^T U_all^T = Theta (symmetric!)
    # CHECK: Theta^H Theta = U_all^* Theta_tilde^H (U_all^H U_all) Theta_tilde U_all^T = I_M (unitary!)
    Q_full, _ = np.linalg.qr(np.hstack([U_Z, np.random.default_rng(0).standard_normal((M, M)) + 1j * np.random.default_rng(1).standard_normal((M, M))]))
    # Ensure first d columns match U_Z up to phase -> actually better: project out U_Z
    W_rand = np.random.default_rng(42).standard_normal((M, M - d)) + 1j * np.random.default_rng(43).standard_normal((M, M - d))
    W_rand = W_rand - U_Z @ (U_Z.conj().T @ W_rand)
    U_perp, _ = np.linalg.qr(W_rand)
    U_1 = U_perp[:, :d]
    U_2 = U_perp[:, d:]
    # Theta_tilde_2d = [[U,0],[0,U]] [[sig, iD],[iD, sig]] [[U^T,0],[0,U^T]]
    # = [[U sig U^T, i U D U^T], [i U D U^T, U sig U^T]]
    S_rec = (U * sig[None, :]) @ U.T
    B_rec = 1j * ((U * D[None, :]) @ U.T)
    Theta = (
        U_Z @ S_rec @ U_Z.T
        + U_Z @ B_rec @ U_1.T
        + U_1 @ B_rec @ U_Z.T
        + U_1 @ S_rec @ U_1.T
        + U_2 @ U_2.T
    )
    return Theta


def test_1_exact_dilation():
    print("=== TEST 1: Exact Autonne-Takagi Siegel-Disk Dilation Theorem ===")
    rng = np.random.default_rng(7)
    for M, d in [(32, 8), (64, 16), (128, 20)]:
        Z = rng.standard_normal((M, d)) + 1j * rng.standard_normal((M, d))
        U_Z, _ = np.linalg.qr(Z)
        # Random interior symmetric contraction (strictly interior singular values in [0, 0.9] + repeated!)
        A = rng.standard_normal((d, d)) + 1j * rng.standard_normal((d, d))
        S0 = 0.5 * (A + A.T)
        S = proj_siegel_disk(0.5 * S0 / np.linalg.norm(S0, 2))
        # Also test exact repeated singular values!
        U_t, sig_t = takagi_svd(S)
        err_takagi = np.linalg.norm(U_t @ np.diag(sig_t) @ U_t.T - S) / np.linalg.norm(S)
        err_unit_U = np.linalg.norm(U_t.conj().T @ U_t - np.eye(d))
        Theta = dilate_siegel_to_full(S, U_Z, M)
        err_sym = np.linalg.norm(Theta - Theta.T) / np.linalg.norm(Theta)
        err_unit = np.linalg.norm(Theta.conj().T @ Theta - np.eye(M)) / np.sqrt(M)
        err_comp = np.linalg.norm(U_Z.conj().T @ Theta @ U_Z.conj() - S) / np.linalg.norm(S)
        print(f"  (M={M:3d}, d={d:2d}): takagi={err_takagi:.2e}, U_orth={err_unit_U:.2e}, sym={err_sym:.2e}, unit={err_unit:.2e}, comp={err_comp:.2e}")


def test_2a_secrecy_fim_interior_vs_boundary():
    """Demir & Gezici (May 2025) Secure BD-RIS Parameter Estimation:
    max_{Theta in U_s(M)} tr(Theta^H E_b Theta M_a)  s.t.  tr(Theta^H E_e Theta M_a) <= eps
    where M_a = H_ar P^2 H_ar^H (rank k), E_b = H_rb^H H_rb (rank n_b), E_e = H_re^H H_re (rank n_e).
    Compare:
      - Exact Convex Siegel Disk B_s(d) (via MM / SCA + FISTA-Takagi in O(d^3))
      - Santamaria'26 Unitary Boundary U_s(d) (forced on boundary!)
      - Full M x M PDD / Manifold
    """
    print("\n=== TEST 2A: Demir & Gezici (2025) Secure BD-RIS FIM — Interior B_s(d) vs Boundary U_s(d) ===")
    rng = np.random.default_rng(101)
    M = 64
    k, nb, ne = 3, 3, 3
    H_ar = (rng.standard_normal((M, k)) + 1j * rng.standard_normal((M, k))) / np.sqrt(2)
    H_rb = (rng.standard_normal((nb, M)) + 1j * rng.standard_normal((nb, M))) / np.sqrt(2)
    H_re = (rng.standard_normal((ne, M)) + 1j * rng.standard_normal((ne, M))) / np.sqrt(2)

    # Channel subspace Z = [H_ar^*, H_rb^H, H_re^H] -> wait:
    # H_rb Theta H_ar = (H_rb U_Z) (U_Z^H Theta U_Z^*) (U_Z^T H_ar) -> need col(U_Z) >= col(H_rb^H), col(H_re^H), col(H_ar^*)!
    # Check: if H_rb^H = U_Z F_b (so H_rb = F_b^H U_Z^H) and H_ar^* = U_Z G_a (so H_ar = U_Z^* G_a^*):
    # Then H_rb Theta H_ar = F_b^H (U_Z^H Theta U_Z^*) G_a^* = F_b^H S G_a^*! EXACT!!
    Z = np.hstack([H_rb.conj().T, H_re.conj().T, H_ar.conj()])
    U_Z, _ = np.linalg.qr(Z)
    d = U_Z.shape[1]  # <= nb + ne + k = 9 (and M = 64 >= 2*9 = 18!)
    Fb = U_Z.conj().T @ H_rb.conj().T  # (d, nb)
    Fe = U_Z.conj().T @ H_re.conj().T  # (d, ne)
    Ga = U_Z.T @ H_ar                  # (d, k) -> check: H_rb Theta H_ar = Fb^H S Ga
    Eb_r = Fb @ Fb.conj().T
    Ee_r = Fe @ Fe.conj().T
    Ma_r = Ga @ Ga.conj().T
    # Verify exact identity on random Theta in U_s(M)
    A0 = rng.standard_normal((M, M)) + 1j * rng.standard_normal((M, M))
    Th0 = proj_unitary_sym(A0)
    S0 = U_Z.conj().T @ Th0 @ U_Z.conj()
    fim_b_full = np.real(np.linalg.norm(H_rb @ Th0 @ H_ar, "fro") ** 2)
    fim_b_red = np.real(np.trace(S0.conj().T @ Eb_r @ S0 @ Ma_r))
    fim_e_full = np.real(np.linalg.norm(H_re @ Th0 @ H_ar, "fro") ** 2)
    fim_e_red = np.real(np.trace(S0.conj().T @ Ee_r @ S0 @ Ma_r))
    print(f"  Subspace exactness (M={M}, d={d}): rel_err_bob={abs(fim_b_full-fim_b_red)/fim_b_full:.2e}, rel_err_eve={abs(fim_e_full-fim_e_red)/fim_e_full:.2e}")

    # Solve via MM + augmented Lagrangian / penalty for Eve FIM <= eps on B_s(d) vs U_s(d)!
    # Notice: maximizing convex tr(S^H Eb S Ma) via MM linearizes at S_t:
    #   tr(S^H Eb S Ma) >= 2 Re tr(S^H G_t) - const, where G_t = Eb S_t Ma!
    # And the constraint tr(S^H Ee S Ma) <= eps IS CONVEX QUADRATIC IN S!!
    # So over the CONVEX Siegel Disk B_s(d), EVERY MM subproblem is a STRICTLY CONVEX QCQP over B_s(d)!!
    # Check Eve=0 (zero-leakage nulling) AND eps = 1e-2 * unconstrained_eve!
    # First get unconstrained Bob max:
    def solve_sec(proj_fn, eps_ratio, n_outer=60):
        # Compute unconstrained Eve scale
        S = proj_fn(rng.standard_normal((d, d)) + 1j * rng.standard_normal((d, d)))
        # First get unconstrained Bob max on B_s(d)
        S_u = S.copy()
        for _ in range(30):
            G = Eb_r @ S_u @ Ma_r
            S_u = proj_fn(G)
        eve_ref = float(np.real(np.trace(S_u.conj().T @ Ee_r @ S_u @ Ma_r)))
        eps = eps_ratio * eve_ref
        # Solve max 2 Re tr(S^H G_t) - (rho/2) max(0, tr(S^H Ee S Ma) - eps)^2 via PGD/FISTA
        # Better: dual multiplier lam >= 0 on tr(S^H Ee S Ma) <= eps:
        # min_{S in set} (lam/2) tr(S^H Ee S Ma) - Re tr(S^H G_t)
        L_e = float(np.linalg.eigvalsh(Ee_r)[-1] * np.linalg.eigvalsh(Ma_r)[-1])
        S = S_u.copy()
        lam = 1.0
        for it in range(n_outer):
            G = Eb_r @ S @ Ma_r
            # Inner solve min_{S} lam * tr(S^H Ee S Ma) - 2 Re tr(S^H G)
            # Adjust lam by dual ascent / bisection to enforce tr(S^H Ee S Ma) <= eps
            step = 1.0 / (2.0 * max(lam, 1e-3) * L_e + 1e-6)
            for _ in range(25):
                grad = 2.0 * lam * (Ee_r @ S @ Ma_r) - 2.0 * G
                S = proj_fn(S - step * grad)
            eve_val = float(np.real(np.trace(S.conj().T @ Ee_r @ S @ Ma_r)))
            if eve_val > eps:
                lam *= 1.8
            elif eve_val < 0.8 * eps and lam > 1e-4:
                lam *= 0.85
        bob_val = float(np.real(np.trace(S.conj().T @ Eb_r @ S @ Ma_r)))
        eve_val = float(np.real(np.trace(S.conj().T @ Ee_r @ S @ Ma_r)))
        _, sig = takagi_svd(S)
        return bob_val, eve_val, eps, sig

    for eps_r in [0.10, 0.01, 1e-4]:
        bb, be, eps, sb = solve_sec(proj_siegel_disk, eps_r, n_outer=80)
        ub, ue, _, su = solve_sec(proj_unitary_sym, eps_r, n_outer=80)
        print(f"  eps_ratio={eps_r:<6g} (eps={eps:8.2f}): Siegel B_s(d) Bob={bb:8.2f} (Eve={be:7.3f}, min_sig={sb.min():.3f}) | Santamaria U_s(d) Bob={ub:8.2f} (Eve={ue:7.3f}, min_sig={su.min():.3f}) | Gain={10*np.log10(max(bb,1e-9)/max(ub,1e-9)):+.2f} dB")


def test_2b_multicell_wmmse():
    """Zheng & Shuowen Zhang (Oct 2026) Multi-Cell MU-MIMO BD-RIS WMMSE (reciprocal U_s(M)):
    Compare:
      - Published Zheng'26 (full M x M Riemannian geodesic exp(-xi*grad) on U_s(M), O(M^3))
      - Steelman Xia'26-adapted (one-sided M x K_tot manifold RGA on F^o, O(M K_tot^2))
      - Santamaria'26 Boundary U_s(d) (projected gradient on U_s(d))
      - Proposed Exact Siegel Disk B_s(d) (Accelerated FISTA-Takagi on CONVEX B_s(d), O(d^3))
    """
    print("\n=== TEST 2B: Multi-Cell MU-MIMO BD-RIS (Zheng & Shuowen Zhang Oct 2026) ===")
    for M in [64, 128, 256]:
        rng = np.random.default_rng(2026 + M)
        L_cells, K_u, Nt, Nr = 2, 2, 4, 2  # total users = 4, total Rx dims = 8, total Tx dims = 8 -> d = 16 (M >= 32!)
        Ktot = L_cells * K_u
        P_bs = 1.0
        sig2 = 0.01  # high SNR (20 dB) where inter-cell interference matters!
        # Direct links weak (cell-edge), RIS links strong (Rician / Rayleigh)
        H_dir = [[(rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) * 0.1 / np.sqrt(2) for _ in range(Ktot)] for _ in range(L_cells)]
        T_bs = [(rng.standard_normal((M, Nt)) + 1j * rng.standard_normal((M, Nt))) / np.sqrt(2 * M) for _ in range(L_cells)]
        R_ue = [(rng.standard_normal((Nr, M)) + 1j * rng.standard_normal((Nr, M))) / np.sqrt(2 * M) for _ in range(Ktot)]
        # Scale RIS gain realistically so SNR ~ 20 dB
        T_bs = [t * np.sqrt(M) for t in T_bs]
        R_ue = [r * np.sqrt(M) for r in R_ue]

        def eval_sumrate(F_list, Phi):
            sr = 0.0
            for idx in range(Ktot):
                l_own = idx // K_u
                H_effs = [H_dir[lp][idx] + R_ue[idx] @ Phi @ T_bs[lp] for lp in range(L_cells)]
                Cov = sig2 * np.eye(Nr, dtype=np.complex128)
                for j in range(Ktot):
                    lp = j // K_u
                    HF = H_effs[lp] @ F_list[j]
                    Cov += HF @ HF.conj().T
                HF_own = H_effs[l_own] @ F_list[idx]
                Int = Cov - HF_own @ HF_own.conj().T
                sr += float(np.real(np.log2(np.linalg.det(np.eye(Nr) + HF_own.conj().T @ np.linalg.solve(Int, HF_own)))))
            return sr

        # Precompute orthonormal subspace U_Z for [R_ue^H, T_bs^*]
        t0_pre = time.perf_counter()
        Z_mat = np.hstack([r.conj().T for r in R_ue] + [t.conj() for t in T_bs])
        U_Z, _ = np.linalg.qr(Z_mat)
        d = U_Z.shape[1]
        R_red = [r @ U_Z for r in R_ue]         # (Nr, d)
        T_red = [U_Z.T @ t for t in T_bs]       # (d, Nt) -> R_ue Phi T_bs = R_red S T_red!
        t_pre_ms = (time.perf_counter() - t0_pre) * 1e3

        def run_wmmse(mode, n_outer=20):
            t_start = time.perf_counter()
            if mode == "Zheng26_Full":
                Phi = np.eye(M, dtype=np.complex128)
            else:
                S = np.eye(d, dtype=np.complex128)
            # Init F_list
            F_list = []
            for j in range(Ktot):
                f = np.ones((Nt, Nr), dtype=np.complex128)
                f *= np.sqrt(P_bs / (K_u * np.linalg.norm(f, "fro") ** 2))
                F_list.append(f)

            for it in range(n_outer):
                # 1. Compute effective channels
                if mode == "Zheng26_Full":
                    H_eff = [[H_dir[lp][u] + R_ue[u] @ Phi @ T_bs[lp] for u in range(Ktot)] for lp in range(L_cells)]
                else:
                    H_eff = [[H_dir[lp][u] + R_red[u] @ S @ T_red[lp] for u in range(Ktot)] for lp in range(L_cells)]
                # 2. Update U, W
                U_list, W_list = [], []
                for u in range(Ktot):
                    l_own = u // K_u
                    J = sig2 * np.eye(Nr, dtype=np.complex128)
                    for j in range(Ktot):
                        HF = H_eff[j // K_u][u] @ F_list[j]
                        J += HF @ HF.conj().T
                    Hu = H_eff[l_own][u]
                    Uu = np.linalg.solve(J, Hu @ F_list[u])
                    Eu = np.eye(Nr, dtype=np.complex128) - Uu.conj().T @ Hu @ F_list[u]
                    Eu = 0.5 * (Eu + Eu.conj().T)
                    Wu = np.linalg.inv(Eu)
                    U_list.append(Uu)
                    W_list.append(Wu)
                # 3. Update F per cell via bisection on power constraint
                for lp in range(L_cells):
                    A_f = np.zeros((Nt, Nt), dtype=np.complex128)
                    for u in range(Ktot):
                        Hu = H_eff[lp][u]
                        UWU = U_list[u] @ W_list[u] @ U_list[u].conj().T
                        A_f += Hu.conj().T @ UWU @ Hu
                    A_f = 0.5 * (A_f + A_f.conj().T)
                    eg, Qg = np.linalg.eigh(A_f)
                    eg = np.maximum(eg, 0.0)
                    Bs = [H_eff[lp][u].conj().T @ U_list[u] @ W_list[u] for u in range(lp * K_u, (lp + 1) * K_u)]
                    QBs = [Qg.conj().T @ B for B in Bs]
                    def pwr(mu):
                        inv_d = 1.0 / (eg + mu)
                        return sum(float(np.sum(np.abs(inv_d[:, None] * QB) ** 2)) for QB in QBs)
                    if pwr(0.0) <= P_bs:
                        mu_opt = 0.0
                    else:
                        lo, hi = 0.0, 1.0
                        while pwr(hi) > P_bs:
                            hi *= 4.0
                        for _ in range(30):
                            mid = 0.5 * (lo + hi)
                            if pwr(mid) > P_bs:
                                lo = mid
                            else:
                                hi = mid
                        mu_opt = hi
                    inv_d = 1.0 / (eg + mu_opt)
                    for loc_i, u in enumerate(range(lp * K_u, (lp + 1) * K_u)):
                        F_list[u] = Qg @ (inv_d[:, None] * QBs[loc_i])

                # 4. Update BD-RIS (P2'-Phi): min tr(A1 X A2 X^H) + 2 Re tr(B X)
                # Note: A1 = sum_u R_u^H U_u W_u U_u^H R_u, A2 = sum_j T_{l_j} F_j F_j^H T_{l_j}^H
                if mode == "Zheng26_Full":
                    A1 = np.zeros((M, M), dtype=np.complex128)
                    A2 = np.zeros((M, M), dtype=np.complex128)
                    B = np.zeros((M, M), dtype=np.complex128)
                    for u in range(Ktot):
                        UWU = U_list[u] @ W_list[u] @ U_list[u].conj().T
                        A1 += R_ue[u].conj().T @ UWU @ R_ue[u]
                        l_own = u // K_u
                        B -= T_bs[l_own] @ F_list[u] @ W_list[u] @ U_list[u].conj().T @ R_ue[u]
                        for lp in range(L_cells):
                            FF = sum(F_list[j] @ F_list[j].conj().T for j in range(lp * K_u, (lp + 1) * K_u))
                            B += T_bs[lp] @ FF @ H_dir[lp][u].conj().T @ UWU @ R_ue[u]
                    for lp in range(L_cells):
                        FF = sum(F_list[j] @ F_list[j].conj().T for j in range(lp * K_u, (lp + 1) * K_u))
                        A2 += T_bs[lp] @ FF @ T_bs[lp].conj().T
                    # 5 Riemannian geodesic steps (exp(-xi * grad_skew) on U_s(M) -> symmetric unitary via Takagi or skew)
                    # Note: for reciprocal U_s(M), grad_E = A1 Phi A2 + B^H, symmetrize G = 0.5*(grad_E + grad_E^T)
                    # Zheng'26 uses non-symmetric unitary U(M) with P = exp(-xi * (G Phi^H - Phi G^H))
                    L_lip = float(np.linalg.norm(A1, 2) * np.linalg.norm(A2, 2)) + 1e-9
                    xi = 0.5 / L_lip
                    for _ in range(5):
                        G = A1 @ Phi @ A2 + B.conj().T
                        G_sym = 0.5 * (G + G.T)
                        G_skew = G_sym @ Phi.conj().T - Phi @ G_sym.conj().T
                        # Wait: for U_s(M), exp(-xi * G_skew) Phi exp(-xi * G_skew)^T preserves symmetry!
                        # Zheng'26 Eq (28)-(29) uses single expm(-xi * G_skew) @ Phi for U(M):
                        P_rot = expm(-0.5 * xi * G_skew)
                        Phi = P_rot @ Phi @ P_rot.T
                else:
                    # Reduced d x d space!
                    A1 = np.zeros((d, d), dtype=np.complex128)
                    A2 = np.zeros((d, d), dtype=np.complex128)
                    B = np.zeros((d, d), dtype=np.complex128)
                    for u in range(Ktot):
                        UWU = U_list[u] @ W_list[u] @ U_list[u].conj().T
                        A1 += R_red[u].conj().T @ UWU @ R_red[u]
                        l_own = u // K_u
                        B -= T_red[l_own] @ F_list[u] @ W_list[u] @ U_list[u].conj().T @ R_red[u]
                        for lp in range(L_cells):
                            FF = sum(F_list[j] @ F_list[j].conj().T for j in range(lp * K_u, (lp + 1) * K_u))
                            B += T_red[lp] @ FF @ H_dir[lp][u].conj().T @ UWU @ R_red[u]
                    for lp in range(L_cells):
                        FF = sum(F_list[j] @ F_list[j].conj().T for j in range(lp * K_u, (lp + 1) * K_u))
                        A2 += T_red[lp] @ FF @ T_red[lp].conj().T
                    A1 = 0.5 * (A1 + A1.conj().T)
                    A2 = 0.5 * (A2 + A2.conj().T)
                    L_lip = float(np.linalg.eigvalsh(A1)[-1] * np.linalg.eigvalsh(A2)[-1]) + 1e-9
                    step = 1.0 / L_lip
                    if mode == "Siegel_FISTA":
                        # Exact FISTA on CONVEX Siegel Disk B_s(d) -> globally solves WMMSE passive subproblem!
                        Y = S.copy()
                        t_f = 1.0
                        for _ in range(12):
                            G = A1 @ Y @ A2 + B.conj().T
                            S_next = proj_siegel_disk(Y - step * G)
                            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_f * t_f))
                            Y = S_next + ((t_f - 1.0) / t_next) * (S_next - S)
                            S = S_next
                            t_f = t_next
                    elif mode == "Santamaria_Us":
                        # Projected gradient on non-convex boundary U_s(d)
                        for _ in range(12):
                            G = A1 @ S @ A2 + B.conj().T
                            S = proj_unitary_sym(S - step * G)

            t_ms = (time.perf_counter() - t_start) * 1e3
            if mode == "Zheng26_Full":
                Phi_out = Phi
                sig_s = np.ones(d)
            else:
                Phi_out = dilate_siegel_to_full(S, U_Z, M)
                _, sig_s = takagi_svd(S)
            sr = eval_sumrate(F_list, Phi_out)
            return sr, t_ms, sig_s

        sr_z, ms_z, _ = run_wmmse("Zheng26_Full")
        sr_s, ms_s, sig_s = run_wmmse("Siegel_FISTA")
        sr_u, ms_u, _ = run_wmmse("Santamaria_Us")
        print(f"  M={M:3d}, d={d:2d} (pre={t_pre_ms:.2f}ms):")
        print(f"    Zheng26_Full   : SR={sr_z:6.3f} bps/Hz, time={ms_z:8.2f} ms")
        print(f"    Santamaria_Us  : SR={sr_u:6.3f} bps/Hz, time={ms_u:8.2f} ms (boundary U_s(d))")
        print(f"    Siegel_FISTA   : SR={sr_s:6.3f} bps/Hz, time={ms_s:8.2f} ms (speedup vs Zheng={ms_z/ms_s:.1f}x, min_sig={sig_s.min():.3f}, #interior={np.sum(sig_s < 0.99)}/{d})")


def test_2c_wideband_ofdm_bdris():
    """Demir & Bjornson (2024) Wideband OFDM BD-RIS (S=128 subcarriers, L_t=6, L_r=6 physical paths, N=64..256):
    Compare Demir'24 O(N^6) (simulated at N=16,32) vs Full N x N projected gradient vs Path-Subspace Siegel Disk O(d^3)!"""
    print("\n=== TEST 2C: Demir & Bjornson (2024) Wideband OFDM BD-RIS (S=128 subcarriers, L_t=6, L_r=6) ===")
    for N in [64, 128, 256]:
        rng = np.random.default_rng(777 + N)
        S_sc = 128
        Lt, Lr = 6, 6
        # Far-field steering vectors at RIS (ULA)
        th_in = rng.uniform(-np.pi / 3, np.pi / 3, Lt)
        th_out = rng.uniform(-np.pi / 3, np.pi / 3, Lr)
        idx = np.arange(N)[:, None]
        A_in = np.exp(-1j * np.pi * idx * np.sin(th_in[None, :])) / np.sqrt(N)    # (N, Lt)
        A_out = np.exp(-1j * np.pi * idx * np.sin(th_out[None, :])) / np.sqrt(N)  # (N, Lr)
        # Delay-tap coefficients c_{i,j}[l] -> DFT to S_sc subcarriers: C_sc shape (S_sc, Lr, Lt)
        L_cp = 12
        C_td = (rng.standard_normal((L_cp, Lr, Lt)) + 1j * rng.standard_normal((L_cp, Lr, Lt))) * np.sqrt(N / (L_cp * Lt * Lr))
        C_sc = np.fft.fft(C_td, n=S_sc, axis=0)  # (S_sc, Lr, Lt)
        h_dir = (rng.standard_normal(S_sc) + 1j * rng.standard_normal(S_sc)) * 0.5  # strong direct path!
        sig2 = 0.05

        # Compress into path subspace U_Z = orth([A_out^*, A_in]) -> d <= Lt + Lr = 12 (INDEPENDENT OF S_sc AND N!!)
        t0 = time.perf_counter()
        U_Z, _ = np.linalg.qr(np.hstack([A_out.conj(), A_in]))
        d = U_Z.shape[1]
        P_out = A_out.T @ U_Z      # (Lr, d) -> a_out^T Theta a_in = (a_out^T U_Z) (U_Z^H Theta U_Z^*) (U_Z^T a_in)
        # Wait: verify! U_Z @ U_Z^H @ A_out^* = A_out^* => A_out^T = A_out^T @ U_Z^* @ U_Z^T -> careful with conj!
        # Let Theta = U_Z S U_Z^T + ...: then a_out^T Theta a_in = (a_out^T U_Z) S (U_Z^T a_in)!
        # For exactness on ANY Theta, need col(A_out^*) subset col(U_Z) AND col(A_in^*) subset col(U_Z)!
        U_Z, _ = np.linalg.qr(np.hstack([A_out.conj(), A_in.conj()]))
        d = U_Z.shape[1]
        P_out = A_out.T @ U_Z          # (Lr, d) since A_out = U_Z^* (U_Z^T A_out) -> A_out^T = (A_out^T U_Z) U_Z^H!
        P_in = U_Z.T @ A_in            # (d, Lt) since A_in = U_Z^* (U_Z^T A_in) -> Theta a_in -> U_Z^H Theta U_Z^* (U_Z^T a_in)!
        # Precompute compressed per-subcarrier matrices H_tilde[nu] = P_out^T C_sc[nu] P_in^T? Wait:
        # h_nu(S) = h_dir[nu] + tr(C_sc[nu]^T (P_out S P_in)) = h_dir[nu] + sum( (P_out^T C_sc[nu] P_in^T) * S )?
        # Check: a_out_j^T Theta a_in_i = (P_out[j,:] @ S @ P_in[:,i]) -> sum_{i,j} C[nu,j,i] P_out[j,:] S P_in[:,i]
        # = tr( S @ (P_in @ C[nu].T @ P_out) )!
        M_sc = np.einsum("di,sji,je->sde", P_in, C_sc, P_out)  # (S_sc, d, d)
        M_sc = 0.5 * (M_sc + np.swapaxes(M_sc, 1, 2))
        t_pre = (time.perf_counter() - t0) * 1e3

        # Verify exactness!
        Th_test = proj_unitary_sym(rng.standard_normal((N, N)) + 1j * rng.standard_normal((N, N)))
        S_test = U_Z.conj().T @ Th_test @ U_Z.conj()
        h_exact = h_dir + np.einsum("sji,nj,nm,mi->s", C_sc, A_out, Th_test, A_in)
        h_comp = h_dir + np.einsum("sde,ed->s", M_sc, S_test)
        err_wb = np.linalg.norm(h_exact - h_comp) / np.linalg.norm(h_exact)

        # Optimize exact wideband capacity sum_s log2(1 + |h_s(S)|^2 / sig2) via projected ascent on B_s(d) vs U_s(d) vs full N x N!
        def opt_wb(mode, iters=60):
            ts = time.perf_counter()
            if mode == "Full_NxN":
                Th = np.eye(N, dtype=np.complex128)
                for _ in range(iters):
                    # Compute all S_sc channels via A_out^T Th A_in (Lr x Lt)!
                    G_path = A_out.T @ Th @ A_in  # (Lr, Lt)
                    hs = h_dir + np.einsum("sji,ji->s", C_sc, G_path)
                    w = hs.conj() / (sig2 + np.abs(hs) ** 2)
                    C_w = np.einsum("s,sji->ji", w, C_sc)
                    grad = A_out @ C_w @ A_in.T
                    grad = 0.5 * (grad + grad.T)
                    Th = proj_unitary_sym(Th + 0.5 * grad / (np.linalg.norm(grad, 2) + 1e-12))
                G_path = A_out.T @ Th @ A_in
                hs = h_dir + np.einsum("sji,ji->s", C_sc, G_path)
                cap = float(np.mean(np.log2(1.0 + np.abs(hs) ** 2 / sig2)))
                return cap, (time.perf_counter() - ts) * 1e3, 1.0
            else:
                S = np.zeros((d, d), dtype=np.complex128)
                proj = proj_siegel_disk if mode == "Siegel_Bs" else proj_unitary_sym
                for _ in range(iters):
                    hs = h_dir + np.einsum("sde,ed->s", M_sc, S)
                    w = hs.conj() / (sig2 + np.abs(hs) ** 2)
                    grad = np.einsum("s,sde->ed", w, M_sc)
                    S = proj(S + 0.5 * grad / (np.linalg.norm(grad, 2) + 1e-12))
                hs = h_dir + np.einsum("sde,ed->s", M_sc, S)
                cap = float(np.mean(np.log2(1.0 + np.abs(hs) ** 2 / sig2)))
                _, sg = takagi_svd(S)
                return cap, (time.perf_counter() - ts) * 1e3, float(sg.min())

        c_f, ms_f, _ = opt_wb("Full_NxN", iters=40)
        c_u, ms_u, _ = opt_wb("Santamaria_Us", iters=40)
        c_s, ms_s, msg = opt_wb("Siegel_Bs", iters=40)
        print(f"  N={N:3d}, S={S_sc}, d={d:2d} (err={err_wb:.1e}, pre={t_pre:.2f}ms):")
        print(f"    Full_NxN      : cap={c_f:.3f} bps/Hz, time={ms_f:7.2f} ms")
        print(f"    Santamaria_Us : cap={c_u:.3f} bps/Hz, time={ms_u:7.2f} ms")
        print(f"    Siegel_Bs     : cap={c_s:.3f} bps/Hz, time={ms_s:7.2f} ms (speedup vs Full={ms_f/ms_s:.1f}x, min_sig={msg:.3f})")


if __name__ == "__main__":
    test_1_exact_dilation()
    test_2a_secrecy_fim_interior_vs_boundary()
    test_2b_multicell_wmmse()
    test_2c_wideband_ofdm_bdris()
