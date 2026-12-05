"""Cycle 2 Probe C2-A: Multi-Cell MU-MIMO Reciprocal BD-RIS (Zheng & Shuowen Zhang, Oct 2026)
Head-to-Head vs Strongest Unpublished Steelmen:
  1. Published Zheng & Shuowen Zhang (arXiv:2511.13347v2, Oct 2026) Full M x M Manifold WMMSE (reciprocal U_s(M))
  2. STRONGEST STEELMAN: Multi-Cell-Adapted Xia, Wu & Ya-Feng Liu (arXiv:2609.33305v1, Sep 2026) LD-RAO on M x d_R
  3. STRONGEST BOUNDARY STEELMAN: Santamaria'26 Compressed Unitary Manifold U_s(d) (proves passive nullspace dumping!)
  4. PROPOSED: Exact Siegel-Disk B_s(d) BB-PGD with 1-SVD Projection (ZERO M-dependence inside WMMSE + 1-shot exact dilation!)
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"
import time
import numpy as np


def takagi_fast(A):
    A = 0.5 * (A + A.T)
    U, s, Vh = np.linalg.svd(A)
    V = Vh.conj().T
    Z = U.conj().T @ V.conj()
    # Clean phase alignment for symmetric unitary Takagi (handles non-degenerate & degenerate cleanly)
    n = A.shape[0]
    Q_t = np.zeros_like(U)
    i = 0
    while i < n:
        j = i + 1
        while j < n and abs(s[j] - s[i]) < 1e-10 * max(1.0, s[i]):
            j += 1
        if j - i == 1:
            z = Z[i, i]
            ph = np.sqrt(z / abs(z)) if abs(z) > 1e-12 else 1.0 + 0.0j
            Q_t[:, i] = U[:, i] * ph
        else:
            Zb = Z[i:j, i:j]
            ev, ec = np.linalg.eigh(0.5 * (Zb + Zb.conj().T) + 1j * 0.0)  # fallback for general unitary block:
            # Schur / eig of unitary symmetric Zb: use real+imag simultaneous diagonalization
            Zr, Zi = np.real(Zb), np.imag(Zb)
            _, Qr = np.linalg.eigh(Zr + 0.37 * Zi)
            d_ph = np.diag(Qr.T @ Zb @ Qr)
            ph = np.sqrt(d_ph / np.maximum(np.abs(d_ph), 1e-15))
            Q_t[:, i:j] = U[:, i:j] @ (Qr * ph[None, :])
        i = j
    return Q_t, s


def proj_siegel_1svd(Z):
    """Exact 1-SVD Euclidean projection onto complex-symmetric Siegel disk B_s(d)."""
    Zs = 0.5 * (Z + Z.T)
    U, s, Vh = np.linalg.svd(Zs, full_matrices=False)
    s_c = np.minimum(s, 1.0)
    S = (U * s_c[None, :]) @ Vh
    return 0.5 * (S + S.T)


def dilate_siegel_to_UsM(S, U_Z):
    """Exact 1-shot dilation S in B_s(d) -> Phi in U_s(M) such that U_Z^H Phi U_Z^* = S (requires M >= 2d)."""
    M, d = U_Z.shape
    assert M >= 2 * d
    # Find orthonormal complement V_c (M x d) orthogonal to U_Z
    rng = np.random.default_rng(0)
    Q_full, _ = np.linalg.qr(np.hstack([U_Z, rng.standard_normal((M, d)) + 1j * rng.standard_normal((M, d))]))
    V_c = Q_full[:, d:2 * d]
    # Takagi of S = Q_t diag(s) Q_t^T => defect D = Q_t diag(sqrt(1 - s^2)) Q_t^T
    # Wait: even simpler! With S = Q_t diag(s) Q_t^T, define block matrix in basis [U_Z Q_t, V_c]:
    # [[diag(s), diag(sqrt(1-s^2))], [diag(sqrt(1-s^2)), -diag(s)]] is symmetric unitary!
    Qt, s = takagi_fast(S)
    s = np.clip(s, 0.0, 1.0)
    sq = np.sqrt(np.maximum(1.0 - s ** 2, 0.0))
    A = U_Z @ Qt  # (M, d)
    # Phi = A diag(s) A^T + A diag(sq) V_c^T + V_c diag(sq) A^T - V_c diag(s) V_c^T + (I - A A^H - V_c V_c^H)...
    # Careful: to make Phi^H Phi = I_M AND Phi = Phi^T on the (M - 2d) remaining subspace W_c:
    # W_c W_c^T is symmetric unitary iff W_c is REAL? No! For ANY orthonormal W_c (M x (M-2d)),
    # W_c W_c^T has singular values 1 iff W_c^H W_c^* is unitary -> NOT guaranteed for arbitrary complex W_c!
    # EXACT CONSTRUCTION: complete [U_Z, V_c] to full unitary Q = [A, V_c, W_c] (M x M),
    # then Q @ block_diag([[diag(s), diag(sq)], [diag(sq), -diag(s)]], I_{M-2d}) @ Q^T is ALWAYS in U_s(M)!!
    # Check: Phi^T = Q @ D_blk^T @ Q^T = Phi, Phi^H Phi = Q^* D_blk^H Q^H Q D_blk Q^T = Q^* I Q^T = I_M!
    # Wait: Q^H Q = I_M => (Q D Q^T)^H (Q D Q^T) = Q^* D^H Q^H Q D Q^T = Q^* I Q^T = I_M!! YES!!
    Q_all, _ = np.linalg.qr(np.hstack([A, V_c, rng.standard_normal((M, M - 2 * d)) + 1j * rng.standard_normal((M, M - 2 * d))]))
    # Ensure first d columns are exact A (QR might flip signs!)
    Q_all[:, :d] = A
    # Gram-Schmidt remaining M-d columns against A
    rem = Q_all[:, d:] - A @ (A.conj().T @ Q_all[:, d:])
    Q_rem, _ = np.linalg.qr(rem)
    Vc = Q_rem[:, :d]
    Wc = Q_rem[:, d:]
    Phi = (A * s[None, :]) @ A.T + (A * sq[None, :]) @ Vc.T + (Vc * sq[None, :]) @ A.T - (Vc * s[None, :]) @ Vc.T
    if M > 2 * d:
        Phi = Phi + Wc @ Wc.T
    return 0.5 * (Phi + Phi.T)


def make_multicell_bdris(M, B=2, K_per_cell=2, Nt=4, Nr=2, direct_scale=1.0, seed=42):
    """Zheng & Shuowen Zhang (arXiv:2511.13347v2, Oct 2026) Multi-Cell MU-MIMO BD-RIS channel."""
    rng = np.random.default_rng(seed)
    K_tot = B * K_per_cell
    # T_b: (M, Nt) for b=0..B-1; R_k: (Nr, M) for k=0..K_tot-1; H_d[k, b]: (Nr, Nt)
    # Pathloss: strong RIS cascade + moderate/strong direct links (multi-cell cell-edge scenario!)
    T_list = [(rng.standard_normal((M, Nt)) + 1j * rng.standard_normal((M, Nt))) / np.sqrt(2.0 * M) for _ in range(B)]
    R_list = [(rng.standard_normal((Nr, M)) + 1j * rng.standard_normal((Nr, M))) / np.sqrt(2.0) for _ in range(K_tot)]
    Hd = np.zeros((K_tot, B, Nr, Nt), dtype=np.complex128)
    for k in range(K_tot):
        cell_k = k // K_per_cell
        for b in range(B):
            gain = direct_scale * (1.2 if b == cell_k else 0.9)
            Hd[k, b] = gain * (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / np.sqrt(2.0)
    P_bs = np.full(B, 10.0)  # 10 W per BS
    sig2 = 0.1
    return T_list, R_list, Hd, P_bs, sig2, B, K_per_cell, Nt, Nr


def eval_sum_rate(F_list, H_eff, K_per_cell, sig2):
    """H_eff[k, b] is (Nr, Nt); F_list[k] is (Nt, Ns) transmitted by BS b = k // K_per_cell."""
    K_tot = len(F_list)
    B = H_eff.shape[1]
    Nr = H_eff.shape[2]
    # Precompute Tx covariance per BS: Q_b = sum_{k in cell b} F_k F_k^H
    Q_bs = [sum(F_list[b * K_per_cell + j] @ F_list[b * K_per_cell + j].conj().T for j in range(K_per_cell)) for b in range(B)]
    sr = 0.0
    for k in range(K_tot):
        bk = k // K_per_cell
        HF = H_eff[k, bk] @ F_list[k]
        Sig = HF @ HF.conj().T
        J = sig2 * np.eye(Nr, dtype=np.complex128)
        for b in range(B):
            J = J + H_eff[k, b] @ Q_bs[b] @ H_eff[k, b].conj().T
        Intf = J - Sig
        Intf = 0.5 * (Intf + Intf.conj().T)
        J = 0.5 * (J + J.conj().T)
        _, ldJ = np.linalg.slogdet(J)
        _, ldI = np.linalg.slogdet(Intf)
        sr += float((ldJ - ldI) / np.log(2.0))
    return sr


def wmmse_update_UWF(H_eff, F_list, P_bs, K_per_cell, sig2):
    """Exact WMMSE update for U, W, F (Eqs. 12, 13, 17 of Zheng & Shuowen Zhang Oct 2026)."""
    K_tot = len(F_list)
    B = H_eff.shape[1]
    Nr, Nt = H_eff.shape[2], H_eff.shape[3]
    Ns = F_list[0].shape[1]
    Q_bs = [sum(F_list[b * K_per_cell + j] @ F_list[b * K_per_cell + j].conj().T for j in range(K_per_cell)) for b in range(B)]
    U_list, W_list = [], []
    for k in range(K_tot):
        bk = k // K_per_cell
        J = sig2 * np.eye(Nr, dtype=np.complex128)
        for b in range(B):
            J = J + H_eff[k, b] @ Q_bs[b] @ H_eff[k, b].conj().T
        J = 0.5 * (J + J.conj().T)
        Uk = np.linalg.solve(J, H_eff[k, bk] @ F_list[k])  # (Nr, Ns)
        Ek = np.eye(Ns, dtype=np.complex128) - Uk.conj().T @ (H_eff[k, bk] @ F_list[k])
        Ek = 0.5 * (Ek + Ek.conj().T)
        Wk = np.linalg.inv(Ek + 1e-12 * np.eye(Ns))
        Wk = 0.5 * (Wk + Wk.conj().T)
        U_list.append(Uk)
        W_list.append(Wk)
    # Update F_k per BS b with exact bisection for mu_b >= 0
    F_new = [None] * K_tot
    for b in range(B):
        Ab = np.zeros((Nt, Nt), dtype=np.complex128)
        for k in range(K_tot):
            UWU = U_list[k] @ W_list[k] @ U_list[k].conj().T
            Ab += H_eff[k, b].conj().T @ UWU @ H_eff[k, b]
        Ab = 0.5 * (Ab + Ab.conj().T)
        eg, Qg = np.linalg.eigh(Ab)
        eg = np.maximum(eg, 0.0)
        # B_k = H_{k,b}^H U_k W_k for k in cell b
        QB_list = []
        ks_b = [b * K_per_cell + j for j in range(K_per_cell)]
        for k in ks_b:
            Bk = H_eff[k, b].conj().T @ U_list[k] @ W_list[k]
            QB_list.append(Qg.conj().T @ Bk)
        def pwr(mu):
            return sum(float(np.sum(np.abs(QB / (eg[:, None] + mu)) ** 2)) for QB in QB_list)
        if eg[0] > 1e-10 and pwr(0.0) <= P_bs[b]:
            mu_b = 0.0
        else:
            lo, hi = 0.0, 1.0
            while pwr(hi) > P_bs[b]:
                hi *= 4.0
            for _ in range(30):
                mid = 0.5 * (lo + hi)
                if pwr(mid) > P_bs[b]:
                    lo = mid
                else:
                    hi = mid
            mu_b = hi
        for idx_j, k in enumerate(ks_b):
            F_new[k] = Qg @ (QB_list[idx_j] / (eg[:, None] + mu_b))
    return U_list, W_list, F_new


def run_multicell_benchmark():
    print("=== MULTI-CELL MU-MIMO RECIPROCAL BD-RIS: Siegel B_s(d) vs Xia'26 MultiCell Steelman vs Santamaria'26 U_s(d) vs Zheng'26 Full ===")
    n_outer = 40
    for M in [64, 128, 256, 512]:
        T_list, R_list, Hd, P_bs, sig2, B, K_pc, Nt, Nr = make_multicell_bdris(M, B=2, K_per_cell=2, Nt=4, Nr=2, direct_scale=1.0, seed=42)
        K_tot = B * K_pc
        Ns = Nr
        # Stack R_all^H (M x K_tot*Nr) and T_all (M x B*Nt)
        R_stack_H = np.hstack([Rk.conj().T for Rk in R_list])  # (M, d_R), d_R = 8
        T_stack = np.hstack(T_list)                             # (M, d_T), d_T = 8
        d_R, d_T = R_stack_H.shape[1], T_stack.shape[1]

        # Common initial F_list (normalized random)
        rng0 = np.random.default_rng(7)
        F_init = []
        for k in range(K_tot):
            Fk = rng0.standard_normal((Nt, Ns)) + 1j * rng0.standard_normal((Nt, Ns))
            Fk *= np.sqrt(P_bs[k // K_pc] / K_pc) / np.linalg.norm(Fk, "fro")
            F_init.append(Fk)

        # ---- 1. PROPOSED: Exact Siegel-Disk B_s(d) with 1-SVD Projection (ZERO M-dependence inside loop!) ----
        t0 = time.perf_counter()
        U_Z, _ = np.linalg.qr(np.hstack([R_stack_H, T_stack.conj()]))  # (M, d), d = 16!
        d = U_Z.shape[1]
        # Compress ALL R_k and T_b ONCE: R_k Phi T_b = R_k_r S T_b_r, where S = U_Z^H Phi U_Z^* in B_s(d)!
        R_r = [Rk @ U_Z for Rk in R_list]           # each (Nr, d)
        T_r = [U_Z.T @ Tb for Tb in T_list]         # each (d, Nt)
        t_pre_s = (time.perf_counter() - t0) * 1e3

        S = np.eye(d, dtype=np.complex128) * 0.5
        F_cur = [Fk.copy() for Fk in F_init]
        H_eff = np.empty((K_tot, B, Nr, Nt), dtype=np.complex128)
        for it in range(n_outer):
            for k in range(K_tot):
                RkS = R_r[k] @ S
                for b in range(B):
                    H_eff[k, b] = Hd[k, b] + RkS @ T_r[b]
            U_l, W_l, F_cur = wmmse_update_UWF(H_eff, F_cur, P_bs, K_pc, sig2)
            # Refresh U, W at new F_cur? Standard WMMSE refreshes U, W before Phi!
            U_l, W_l, _ = wmmse_update_UWF(H_eff, F_cur, P_bs, K_pc, sig2)
            # Build exact d x d quadratic subproblem: min_{S in B_s(d)} tr(A1 S A2 S^H) + 2 Re tr(B_lin S)
            # A1 = sum_k R_r[k]^H U_k W_k U_k^H R_r[k]  (d x d)
            # A2 = sum_b T_r[b] Q_b T_r[b]^H            (d x d)
            # B_lin = sum_{k,b} T_r[b] Q_b Hd[k,b]^H U_k W_k U_k^H R_r[k] - sum_k T_r[bk] F_k W_k U_k^H R_r[k]
            Q_bs = [sum(F_cur[b * K_pc + j] @ F_cur[b * K_pc + j].conj().T for j in range(K_pc)) for b in range(B)]
            A1 = np.zeros((d, d), dtype=np.complex128)
            A2 = np.zeros((d, d), dtype=np.complex128)
            B_lin = np.zeros((d, d), dtype=np.complex128)
            for b in range(B):
                A2 += T_r[b] @ Q_bs[b] @ T_r[b].conj().T
            for k in range(K_tot):
                bk = k // K_pc
                UWU = U_l[k] @ W_l[k] @ U_l[k].conj().T
                UWU_R = UWU @ R_r[k]  # (Nr, d)
                A1 += R_r[k].conj().T @ UWU_R
                for b in range(B):
                    B_lin += (T_r[b] @ Q_bs[b] @ Hd[k, b].conj().T) @ UWU_R
                B_lin -= (T_r[bk] @ F_cur[k] @ W_l[k] @ U_l[k].conj().T) @ R_r[k]
            A1 = 0.5 * (A1 + A1.conj().T)
            A2 = 0.5 * (A2 + A2.conj().T)
            D_lin = B_lin.conj().T  # grad = A1 S A2 + D_lin
            L_lip = float(np.linalg.eigvalsh(A1)[-1] * np.linalg.eigvalsh(A2)[-1]) + 1e-12
            step = 1.0 / L_lip
            # 6 FISTA steps on CONVEX Siegel disk B_s(d) (only 16x16 SVD!)
            Y_s = S.copy(); tf = 1.0
            for _ in range(6):
                grad = A1 @ Y_s @ A2 + D_lin
                S_n = proj_siegel_1svd(Y_s - step * grad)
                tn = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * tf * tf))
                Y_s = S_n + ((tf - 1.0) / tn) * (S_n - S)
                S = S_n; tf = tn
        # 1-shot exact unitary symmetric dilation S* -> Phi* in U_s(M)!
        t_d0 = time.perf_counter()
        Phi_star = dilate_siegel_to_UsM(S, U_Z)
        t_dil = (time.perf_counter() - t_d0) * 1e3
        t_siegel = (time.perf_counter() - t0) * 1e3
        # Verify exact physical sum-rate using FULL M x M Phi_star!
        for k in range(K_tot):
            for b in range(B):
                H_eff[k, b] = Hd[k, b] + R_list[k] @ Phi_star @ T_list[b]
        sr_siegel = eval_sum_rate(F_cur, H_eff, K_pc, sig2)
        err_u = np.linalg.norm(Phi_star.conj().T @ Phi_star - np.eye(M))
        err_sym = np.linalg.norm(Phi_star - Phi_star.T)
        svs = np.linalg.svd(S, compute_uv=False)

        # ---- 2. STRONGEST STEELMAN: Multi-Cell-Adapted Xia'26 LD-RAO (X in C^{M x d_R} on F^o, O(M d_R^2) per iter!) ----
        t0 = time.perf_counter()
        # QR of R_stack_H -> Q_u (M x d_R), R_q (d_R x d_R); Takagi-QR trick of Xia'26: P_u = [Q_u, Q_perp] (M x M? No, Xia'26 avoids M x M?
        # Wait: Xia'26 needs P_u (M x M) ONLY via Householder / Q_u! Specifically, X = [T; Z] where T = Q_u^T Phi^H Q_u (d_R x d_R sym)
        # and Z = Q_perp^T Phi^H Q_u ((M-d_R) x d_R) -> equivalently store X_full = Phi^H Q_u (M x d_R) directly without forming Q_perp!!
        # Let's give Xia'26 the CLEANEST, FASTEST O(M d_R^2) matrix-free implementation (even faster than forming M x M P_u!):
        # Note: R_k Phi T_b = (R_k Q_u) (Q_u^H Phi T_b) = R_ku (X^H T_b), where X = Phi^H Q_u in C^{M x d_R}!
        # Constraint on X = Phi^H Q_u for Phi in U_s(M): X^H X = I_{d_R} AND Q_u^T X = (Q_u^T X)^T (exact Xia'26 manifold F^o)!
        Q_u, _ = np.linalg.qr(R_stack_H)  # (M, d_R), d_R = 8!
        R_ku = [Rk @ Q_u for Rk in R_list]  # each (Nr, d_R)
        # Init X = Q_u^* (corresponds to Phi = I_M -> Q_u^T Q_u^* = I_{d_R} sym, X^H X = I!)
        X = Q_u.conj().copy()
        F_x = [Fk.copy() for Fk in F_init]
        for it in range(n_outer):
            # H_eff[k,b] = Hd[k,b] + R_ku[k] @ (X^H T_b)
            XhT = [X.conj().T @ Tb for Tb in T_list]  # (d_R, Nt)
            for k in range(K_tot):
                for b in range(B):
                    H_eff[k, b] = Hd[k, b] + R_ku[k] @ XhT[b]
            U_l, W_l, F_x = wmmse_update_UWF(H_eff, F_x, P_bs, K_pc, sig2)
            U_l, W_l, _ = wmmse_update_UWF(H_eff, F_x, P_bs, K_pc, sig2)
            # Subproblem wrt X = Phi^H Q_u: min tr(A1_x X^H A2_x X) + 2 Re tr(B_x X^H)
            # where A1_x = sum_k R_ku[k]^H UWU_k R_ku[k] (d_R x d_R), A2_x = sum_b T_b Q_b T_b^H (M x M low-rank!),
            # We NEVER form M x M A2_x! Compute A2_x X = sum_b T_b (Q_b (T_b^H X)) in O(M d_R Nt)!
            Q_bs = [sum(F_x[b * K_pc + j] @ F_x[b * K_pc + j].conj().T for j in range(K_pc)) for b in range(B)]
            A1_x = np.zeros((d_R, d_R), dtype=np.complex128)
            B_x = np.zeros((M, d_R), dtype=np.complex128)  # grad = A2_x X A1_x + B_x
            for k in range(K_tot):
                bk = k // K_pc
                UWU_R = (U_l[k] @ W_l[k] @ U_l[k].conj().T) @ R_ku[k]  # (Nr, d_R)
                A1_x += R_ku[k].conj().T @ UWU_R
                for b in range(B):
                    B_x += T_list[b] @ (Q_bs[b] @ Hd[k, b].conj().T @ UWU_R)
                B_x -= T_list[bk] @ (F_x[k] @ W_l[k] @ U_l[k].conj().T @ R_ku[k])
            A1_x = 0.5 * (A1_x + A1_x.conj().T)
            # Matrix-free A2_x @ Y for any (M, d_R):
            def apply_A2(Y):
                out = np.zeros_like(Y)
                for b in range(B):
                    out += T_list[b] @ (Q_bs[b] @ (T_list[b].conj().T @ Y))
                return out
            # 3 Riemannian descent steps on F^o (exact Xia'26 tangent projection & retraction in O(M d_R^2)!)
            for _ in range(3):
                A2X = apply_A2(X)
                G_E = A2X @ A1_x + B_x
                # Decompose G_E into Q_u^* part and perp part for symmetric tangent projection:
                # T_blk = Q_u^T X (d_R x d_R sym); proj G_E onto {Q_u^T G = sym}:
                G_top = Q_u.T @ G_E
                G_top_sym = 0.5 * (G_top + G_top.T)
                G_s = G_E + Q_u.conj() @ (G_top_sym - G_top)
                B_mat = X.conj().T @ G_s
                B_mat = 0.5 * (B_mat + B_mat.conj().T)
                T_blk = Q_u.T @ X
                Vt, ct = takagi_fast(T_blk)
                B_til = Vt.T @ B_mat @ Vt.conj()
                dr_m = 1.0 - 0.25 * (ct[:, None] - ct[None, :]) ** 2
                di_m = 1.0 - 0.25 * (ct[:, None] + ct[None, :]) ** 2
                M_lam = np.real(B_til) / np.maximum(dr_m, 1e-12) + 1j * np.imag(B_til) / np.maximum(di_m, 1e-12)
                Lam = Vt.conj() @ M_lam @ Vt.T
                XL = X @ Lam
                XL_top = Q_u.T @ XL
                XL_s = XL + Q_u.conj() @ (0.5 * (XL_top + XL_top.T) - XL_top)
                Xi = -(G_s - XL_s)  # descent direction!
                xi_n2 = float(np.real(np.vdot(Xi, Xi)))
                if xi_n2 < 1e-14:
                    break
                f_cur = float(np.real(np.vdot(X, A2X @ A1_x)) + 2.0 * np.real(np.vdot(X, B_x)))
                A2Xi = apply_A2(Xi)
                kap = float(np.real(np.vdot(Xi, A2Xi @ A1_x)))
                t_q = xi_n2 / (2.0 * kap) if kap > 1e-15 else 1.0
                n_T = float(np.linalg.norm(T_blk, 2))
                n_XiT = float(np.linalg.norm(Q_u.T @ Xi, 2))
                t_dom = (0.99 - n_T) / n_XiT if n_XiT > 1e-15 and n_T < 0.99 else 1.0
                tau = min(t_q, t_dom, 2.0)
                for _ in range(8):
                    Xh = X + tau * Xi
                    Th = Q_u.T @ Xh
                    Th = 0.5 * (Th + Th.T)
                    if float(np.linalg.norm(Th, 2)) < 0.9999:
                        Zh = Xh - Q_u.conj() @ Th  # orthogonal to Q_u^*!
                        ev_r, Ur = np.linalg.eigh(np.eye(d_R) - Th.conj().T @ Th)
                        R_m = (Ur * np.sqrt(np.maximum(ev_r, 1e-12))[None, :]) @ Ur.conj().T
                        ZR = Zh @ R_m
                        ev_z, Uz = np.linalg.eigh(ZR.conj().T @ ZR)
                        inv_h = (Uz / np.sqrt(np.maximum(ev_z, 1e-12))[None, :]) @ Uz.conj().T
                        X_try = Q_u.conj() @ Th + (ZR @ inv_h) @ R_m
                        f_try = float(np.real(np.vdot(X_try, apply_A2(X_try) @ A1_x)) + 2.0 * np.real(np.vdot(X_try, B_x)))
                        if f_try <= f_cur - 1e-4 * tau * xi_n2:
                            X = X_try; break
                    tau *= 0.5
        t_xia = (time.perf_counter() - t0) * 1e3
        XhT = [X.conj().T @ Tb for Tb in T_list]
        for k in range(K_tot):
            for b in range(B):
                H_eff[k, b] = Hd[k, b] + R_ku[k] @ XhT[b]
        sr_xia = eval_sum_rate(F_x, H_eff, K_pc, sig2)

        # ---- 3. SANTAMARIA'26 BOUNDARY STEELMAN: Compressed Unitary U_s(d) ----
        t0 = time.perf_counter()
        S_u = np.eye(d, dtype=np.complex128)
        F_u = [Fk.copy() for Fk in F_init]
        for it in range(n_outer):
            for k in range(K_tot):
                RkS = R_r[k] @ S_u
                for b in range(B):
                    H_eff[k, b] = Hd[k, b] + RkS @ T_r[b]
            U_l, W_l, F_u = wmmse_update_UWF(H_eff, F_u, P_bs, K_pc, sig2)
            U_l, W_l, _ = wmmse_update_UWF(H_eff, F_u, P_bs, K_pc, sig2)
            Q_bs = [sum(F_u[b * K_pc + j] @ F_u[b * K_pc + j].conj().T for j in range(K_pc)) for b in range(B)]
            A1 = np.zeros((d, d), dtype=np.complex128); A2 = np.zeros((d, d), dtype=np.complex128); B_lin = np.zeros((d, d), dtype=np.complex128)
            for b in range(B): A2 += T_r[b] @ Q_bs[b] @ T_r[b].conj().T
            for k in range(K_tot):
                bk = k // K_pc
                UWU_R = (U_l[k] @ W_l[k] @ U_l[k].conj().T) @ R_r[k]
                A1 += R_r[k].conj().T @ UWU_R
                for b in range(B): B_lin += (T_r[b] @ Q_bs[b] @ Hd[k, b].conj().T) @ UWU_R
                B_lin -= (T_r[bk] @ F_u[k] @ W_l[k] @ U_l[k].conj().T) @ R_r[k]
            D_lin = B_lin.conj().T
            for _ in range(6):
                G = A1 @ S_u @ A2 + D_lin
                Gs = 0.5 * (G + G.T)
                # Riemannian gradient on U_s(d): G_R = Gs - S_u Gs^H S_u (tangent!)
                G_R = 0.5 * (Gs - S_u @ Gs.conj().T @ S_u)
                gn2 = float(np.real(np.vdot(G_R, G_R)))
                if gn2 < 1e-12: break
                f_cur = float(np.real(np.vdot(S_u, A1 @ S_u @ A2)) + 2.0 * np.real(np.vdot(S_u, D_lin)))
                tau = 1.0 / (float(np.linalg.eigvalsh(0.5*(A1+A1.conj().T))[-1] * np.linalg.eigvalsh(0.5*(A2+A2.conj().T))[-1]) + 1e-12)
                for _ in range(8):
                    Z_t = 0.5 * ((S_u - tau * G_R) + (S_u - tau * G_R).T)
                    Ut, _, Vht = np.linalg.svd(Z_t)
                    St = Ut @ Vht; St = 0.5 * (St + St.T)
                    f_try = float(np.real(np.vdot(St, A1 @ St @ A2)) + 2.0 * np.real(np.vdot(St, D_lin)))
                    if f_try <= f_cur - 1e-4 * tau * gn2:
                        S_u = St; break
                    tau *= 0.5
        t_sant = (time.perf_counter() - t0) * 1e3
        for k in range(K_tot):
            for b in range(B):
                H_eff[k, b] = Hd[k, b] + (R_r[k] @ S_u) @ T_r[b]
        sr_sant = eval_sum_rate(F_u, H_eff, K_pc, sig2)

        # ---- 4. PUBLISHED ZHENG'26 FULL M x M MANIFOLD (only for M <= 256) ----
        if M <= 256:
            t0 = time.perf_counter()
            Phi_z = np.eye(M, dtype=np.complex128)
            F_z = [Fk.copy() for Fk in F_init]
            for it in range(n_outer):
                for k in range(K_tot):
                    RP = R_list[k] @ Phi_z
                    for b in range(B): H_eff[k, b] = Hd[k, b] + RP @ T_list[b]
                U_l, W_l, F_z = wmmse_update_UWF(H_eff, F_z, P_bs, K_pc, sig2)
                U_l, W_l, _ = wmmse_update_UWF(H_eff, F_z, P_bs, K_pc, sig2)
                Q_bs = [sum(F_z[b * K_pc + j] @ F_z[b * K_pc + j].conj().T for j in range(K_pc)) for b in range(B)]
                # 2 Riemannian steps on U_s(M) using matrix-free A1, A2 (generous to Zheng'26!)
                R_W = [(U_l[k] @ W_l[k] @ U_l[k].conj().T) @ R_list[k] for k in range(K_tot)]
                D_z = np.zeros((M, M), dtype=np.complex128)
                for k in range(K_tot):
                    bk = k // K_pc
                    for b in range(B):
                        D_z += R_W[k].conj().T @ (Hd[k, b] @ Q_bs[b] @ T_list[b].conj().T)
                    D_z -= R_list[k].conj().T @ (U_l[k] @ W_l[k] @ F_z[k].conj().T @ T_list[bk].conj().T)
                for _ in range(3):
                    G = D_z.copy()
                    for k in range(K_tot):
                        RP = R_list[k] @ Phi_z
                        for b in range(B):
                            G += R_W[k].conj().T @ ((RP @ T_list[b]) @ Q_bs[b] @ T_list[b].conj().T)
                    Gs = 0.5 * (G + G.T)
                    G_R = 0.5 * (Gs - Phi_z @ Gs.conj().T @ Phi_z)
                    Ut, _, Vht = np.linalg.svd(0.5 * ((Phi_z - 0.02 * G_R) + (Phi_z - 0.02 * G_R).T))
                    Phi_z = 0.5 * (Ut @ Vht + (Ut @ Vht).T)
            t_zheng = (time.perf_counter() - t0) * 1e3
            for k in range(K_tot):
                for b in range(B): H_eff[k, b] = Hd[k, b] + (R_list[k] @ Phi_z) @ T_list[b]
            sr_zheng = eval_sum_rate(F_z, H_eff, K_pc, sig2)
            z_str = f"Zheng26={sr_zheng:6.2f} ({t_zheng:7.1f}ms, Spd={t_zheng/t_siegel:5.1f}x)"
        else:
            z_str = "Zheng26=O(M^3) skipped"

        print(f"  M={M:3d} (d={d:2d}, d_R={d_R}):")
        print(f"    Siegel B_s(d) : SR={sr_siegel:6.2f} ({t_siegel:6.1f}ms [pre={t_pre_s:.2f}, dil={t_dil:.2f}], sv=[{svs.min():.2f}..{svs.max():.2f}], err_u={err_u:.1e}, err_s={err_sym:.1e})")
        print(f"    Xia26_MC_Steel: SR={sr_xia:6.2f} ({t_xia:6.1f}ms) | Spd vs Xia26_MC = {t_xia/t_siegel:5.2f}x | dSR = {sr_siegel - sr_xia:+.2f}")
        print(f"    Santamaria_Us : SR={sr_sant:6.2f} ({t_sant:6.1f}ms) | Siegel GAIN vs Us = {sr_siegel - sr_sant:+.2f} bps/Hz!")
        print(f"    {z_str}")


if __name__ == "__main__":
    run_multicell_benchmark()
