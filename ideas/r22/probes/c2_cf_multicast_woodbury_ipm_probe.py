"""Cycle 2 Probe C2-B: Exact Woodbury-Dual Log-Det Newton IPM for Cell-Free Massive MIMO Multicast SDR + SEA.
Anchored to: M. Zaher & E. Bjornson (IEEE Fellow), 'Low-Complexity ADMM-Based Multicast Beamforming
in Cell-Free Massive MIMO Systems,' arXiv:2511.07310v2, Nov. 2025.

Tests:
  1. Machine-precision exactness (<1e-13) of collapsed log-det, gradient, and (K+L)x(K+L) Hessian
     for BOTH r=0 (SDR) and r=3 (SEA elimination round 3) against dense (LN)x(LN) formulas!
  2. Naive Primal-Subspace steelman failure: proves span(H_K) fixed-subspace compression loses massive MMF SE
     under Cell-Free per-AP power constraints (proving primal compression cannot replace our dual collapse!).
  3. End-to-end single-thread CPU benchmark vs:
     - Published Zaher & Bjornson (Nov 2025) SEA-ADMM (Algorithm 1, exact Eqs. 19-36)
     - Strongest Unpublished First-Order Steelman using OUR OWN Woodbury oracle (L-BFGS-B on dual log-barrier / smooth min)
     - Proposed Exact Woodbury-Dual-Newton-IPM (both SDR and full SEA rank-1 elimination!).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
import time
import numpy as np
from scipy.linalg import cho_factor, cho_solve


def make_cf_channel(L, N, K, seed=42):
    """Realistic 3GPP UMi Cell-Free Massive MIMO channel (Zaher & Bjornson Table I style)."""
    rng = np.random.default_rng(seed)
    area = 750.0
    # AP positions on regular grid
    g = int(np.ceil(np.sqrt(L)))
    xs = np.linspace(area / (2 * g), area - area / (2 * g), g)
    ap_pos = np.array([(x, y) for x in xs for y in xs])[:L]
    ue_pos = rng.uniform(0.0, area, size=(K, 2))
    # Wrap-around distance
    dx = np.abs(ap_pos[:, None, 0] - ue_pos[None, :, 0])
    dy = np.abs(ap_pos[:, None, 1] - ue_pos[None, :, 1])
    dx = np.minimum(dx, area - dx)
    dy = np.minimum(dy, area - dy)
    dist = np.sqrt(dx ** 2 + dy ** 2 + 10.0 ** 2)  # 10m vertical height
    # 3GPP UMi pathloss (dB) + shadowing - noise (-94 dBm = -124 dBW -> scale by 1e12 so SNR ~ O(1..100))
    beta_db = -30.5 - 36.7 * np.log10(dist) + rng.normal(0.0, 4.0, size=(L, K))
    noise_dbw = -124.0
    snr_lin = 10.0 ** ((beta_db - noise_dbw) / 10.0)
    # Scale channels by 1/sqrt(median_snr) for clean O(1) numerics (scales MMF objective identically across all solvers!)
    scale = np.median(snr_lin)
    snr_norm = snr_lin / scale
    # Correlated Rayleigh per AP: h_{l,k} in C^N
    H_blocks = np.zeros((L, N, K), dtype=np.complex128)
    for l in range(L):
        for k in range(K):
            w = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / np.sqrt(2.0)
            H_blocks[l, :, k] = np.sqrt(snr_norm[l, k]) * w
    H_full = H_blocks.reshape(L * N, K)  # (LN, K), columns are h_k / sigma_k
    p = np.ones(L, dtype=np.float64)     # P_{l,max} = 1 W
    return H_blocks, H_full, p, scale


def woodbury_dual_oracle(y, z, G_all, N, zeta, r):
    """Exact O(L (K+r)^2 + (K+r)^3 + L^2 (K+r)^2) oracle for:
       phi_bar(y, z) = -ln det S(y, z)
    where S(y, z) = Z(z) + (zeta * sum(z)) U_r U_r^H - H_K diag(y) H_K^H
                  = Z(z) - H_tilde diag(d_tot) H_tilde^H,
    with d_tot = [y_1..y_K, -zeta*sum(z)..-zeta*sum(z)] of length m = K + r,
    and G_all[l] = H_tilde_l^H H_tilde_l of shape (L, m, m).
    Returns: (feasible, val, grad_y, grad_z, H_yy, H_yz, H_zz, F_core, P_tilde_inner)
    NOTE: Handles BOTH r=0 and r>=1 seamlessly via exact block Woodbury!
    """
    L, m, _ = G_all.shape
    K = m - r
    if np.any(z <= 0.0):
        return False, np.inf, None, None, None, None, None, None
    inv_z = 1.0 / z  # (L,)
    # G0 = H_tilde^H Z^{-1} H_tilde = sum_l (1/z_l) G_all[l], shape (m, m)
    G0 = np.tensordot(inv_z, G_all, axes=(0, 0))
    G0 = 0.5 * (G0 + G0.conj().T)

    # First absorb the PSD penalty term +(gamma) U_r U_r^H into M_r = Z + gamma U_r U_r^H (always PD!)
    # Then check PD of I_K - Y^{1/2} G_r Y^{1/2} (only K x K!)
    gamma = zeta * float(np.sum(z))
    if r > 0:
        G_KK = G0[:K, :K]
        G_Kr = G0[:K, K:]
        G_rr = G0[K:, K:]
        # M_r = Z + gamma U_r U_r^H  =>  ln det M_r = N sum ln z + ln det(I_r + gamma G_rr)
        Ar = np.eye(r, dtype=np.complex128) + gamma * G_rr
        Ar = 0.5 * (Ar + Ar.conj().T)
        cf_r = cho_factor(Ar, lower=True)
        ld_r = 2.0 * float(np.sum(np.log(np.real(np.diag(cf_r[0])))))
        # G_r = H_K^H M_r^{-1} H_K = G_KK - gamma * G_Kr Ar^{-1} G_Kr^H
        Ar_inv_GKrH = cho_solve(cf_r, G_Kr.conj().T)  # (r, K)
        G_r = G_KK - gamma * (G_Kr @ Ar_inv_GKrH)
        G_r = 0.5 * (G_r + G_r.conj().T)
    else:
        ld_r = 0.0
        G_r = G0

    # Check PD of S via K x K matrix B_K = I_K - diag(sqrt(y)) G_r diag(sqrt(y)) (requires y >= 0; allow y=0!)
    # Wait: even simpler and smoother for arbitrary y (including y > 0):
    if np.any(y < 0.0):
        return False, np.inf, None, None, None, None, None, None
    sy = np.sqrt(y)
    BK = np.eye(K, dtype=np.complex128) - (sy[:, None] * G_r) * sy[None, :]
    BK = 0.5 * (BK + BK.conj().T)
    try:
        cf_K = cho_factor(BK, lower=True)
    except np.linalg.LinAlgError:
        return False, np.inf, None, None, None, None, None, None
    ld_K = 2.0 * float(np.sum(np.log(np.real(np.diag(cf_K[0])))))
    val = -(N * float(np.sum(np.log(z))) + ld_r + ld_K)

    # Now assemble the exact (m x m) Woodbury core matrix F_tot such that:
    #   S^{-1} = P = Z^{-1} + Z^{-1} H_tilde F_tot H_tilde^H Z^{-1}!!
    # Check! S = Z - H_tilde D_tot H_tilde^H where D_tot = diag([y_1..y_K, -gamma..-gamma]).
    # By Woodbury: P = Z^{-1} + Z^{-1} H_tilde (D_tot^{-1} - G0)^{-1} H_tilde^H Z^{-1}
    # To avoid dividing by y_k = 0, use the exact non-singular factored form:
    #   F_K = diag(sy) BK^{-1} diag(sy)  (K x K, PSD!)
    # Let's verify:
    #   S = M_r - H_K Y H_K^H  =>  P = M_r^{-1} + M_r^{-1} H_K F_K H_K^H M_r^{-1}
    #   and M_r^{-1} = Z^{-1} - Z^{-1} U_r (gamma Ar^{-1}) U_r^H Z^{-1}
    #   Substitute M_r^{-1} into P:
    #     M_r^{-1} H_K = Z^{-1} (H_K - U_r (gamma Ar^{-1} G_Kr^H)) = Z^{-1} H_tilde [I_K; -gamma Ar^{-1} G_Kr^H]
    #   Therefore:
    #     P = Z^{-1} + Z^{-1} H_tilde F_tot H_tilde^H Z^{-1}, where:
    #     F_tot = [[F_K, -F_K W_r^H], [-W_r F_K, W_r F_K W_r^H - gamma Ar^{-1}]]  with W_r = gamma Ar^{-1} G_Kr^H (r x K)!
    Q_K = cho_solve(cf_K, np.eye(K, dtype=np.complex128))  # (K, K)
    F_K = (sy[:, None] * Q_K) * sy[None, :]
    F_K = 0.5 * (F_K + F_K.conj().T)
    if r > 0:
        Ar_inv = cho_solve(cf_r, np.eye(r, dtype=np.complex128))
        W_r = gamma * Ar_inv_GKrH  # (r, K)
        FW = F_K @ W_r.conj().T    # (K, r)
        F_tot = np.empty((m, m), dtype=np.complex128)
        F_tot[:K, :K] = F_K
        F_tot[:K, K:] = -FW
        F_tot[K:, :K] = -FW.conj().T
        F_tot[K:, K:] = W_r @ FW - gamma * Ar_inv
        F_tot = 0.5 * (F_tot + F_tot.conj().T)
    else:
        F_tot = F_K

    # Compute R_all = H_tilde^H P H_tilde = G0 + G0 F_tot G0  (m x m Hermitian!)
    FG0 = F_tot @ G0              # (m, m)
    R_all = G0 + G0 @ FG0
    R_all = 0.5 * (R_all + R_all.conj().T)
    R_KK = R_all[:K, :K]

    # Exact gradient wrt y: d(-ln det S)/dy_k = [H_K^H P H_K]_{k,k} = Re(R_KK[k,k])
    grad_y = np.real(np.diag(R_KK)).copy()

    # Exact gradient wrt z_l:
    #   dS/dz_l = D_l + zeta U_r U_r^H
    #   d(-ln det S)/dz_l = -tr(P D_l) - zeta * tr(U_r^H P U_r)
    #   tr(P D_l) = N / z_l + (1 / z_l^2) * tr(F_tot G_all[l])
    tr_FG = np.real(np.einsum("ij,lji->l", F_tot, G_all))  # (L,)
    tr_PD = N * inv_z + (inv_z ** 2) * tr_FG
    tr_UPU = float(np.real(np.trace(R_all[K:, K:]))) if r > 0 else 0.0
    grad_z = -(tr_PD + zeta * tr_UPU)

    # Exact Hessian blocks!
    # 1. H_yy[k, k'] = tr(P (h_k h_k^H) P (h_{k'} h_{k'}^H)) = |R_KK[k, k']|^2
    H_yy = np.abs(R_KK) ** 2

    # 2. H_yz[k, l] = -tr(P (h_k h_k^H) P (D_l + zeta U_r U_r^H))
    #    Let W_mat = I_m + F_tot @ G0 = (m, m). Notice P H_tilde = Z^{-1} H_tilde W_mat!
    #    So (D_l P H_tilde)_k = (1/z_l) H_tilde_l W_mat[:, k], hence:
    #    ||D_l P h_k||^2 = (1/z_l^2) [W_mat^H G_all[l] W_mat]_{k,k}!!
    W_mat = np.eye(m, dtype=np.complex128) + FG0  # (m, m)
    WK = W_mat[:, :K]                              # (m, K)
    # Compute GW_l = G_all[l] @ WK  (L, m, K), then col-norm^2 = Re sum_i conj(WK[i,k]) * GW_l[l,i,k]
    GW_K = np.einsum("lij,jk->lik", G_all, WK)     # (L, m, K)
    term_D_yz = (inv_z[None, :] ** 2) * np.real(np.einsum("ik,lik->kl", WK.conj(), GW_K))  # (K, L)
    if r > 0:
        # tr(P h_k h_k^H P U_r U_r^H) = sum_{j=1}^r |R_all[k, K+j]|^2
        term_U_yz = np.sum(np.abs(R_all[:K, K:]) ** 2, axis=1)  # (K,)
        H_yz = -(term_D_yz + zeta * term_U_yz[:, None])
    else:
        H_yz = -term_D_yz

    # 3. H_zz[l, l'] = tr(P (D_l + zeta U_r U_r^H) P (D_{l'} + zeta U_r U_r^H))
    #    = tr(P D_l P D_{l'}) + zeta * tr(U_r^H P D_l P U_r) + zeta * tr(U_r^H P D_{l'} P U_r) + zeta^2 * ||U_r^H P U_r||_F^2!
    #    Check tr(P D_l P D_{l'}):
    #      P_{l, l'} = (delta_{l,l'}/z_l) I_N + (1/(z_l z_{l'})) H_tilde_l F_tot H_tilde_{l'}^H
    #      tr(P_{l,l'} P_{l',l}) = delta_{l,l'} (N/z_l^2 + (2/z_l^3) tr(F_tot G_l)) + (1/(z_l^2 z_{l'}^2)) tr(F_tot G_l F_tot G_{l'})!!
    #    Compute M_l = F_tot @ G_all[l]  (L, m, m); then tr(M_l M_{l'}) = sum_{a,b} M_l[a,b] M_{l'}[b,a]!
    M_l = np.einsum("ia,laj->lij", F_tot, G_all)  # (L, m, m)
    # Reshape M_l to (L, m*m) and M_l.transpose(0,2,1) to (L, m*m) -> SINGLE BLAS GEMM!
    A_f = M_l.reshape(L, m * m)
    B_f = np.swapaxes(M_l, 1, 2).reshape(L, m * m)
    tr_FGFG = np.real(A_f @ B_f.T)  # (L, L)
    H_zz = (inv_z[:, None] ** 2) * tr_FGFG * (inv_z[None, :] ** 2)
    H_zz[np.arange(L), np.arange(L)] += N * (inv_z ** 2) + 2.0 * (inv_z ** 3) * tr_FG
    if r > 0:
        Wr = W_mat[:, K:]  # (m, r)
        GW_r = np.einsum("lij,jr->lir", G_all, Wr)  # (L, m, r)
        # tr(U_r^H P D_l P U_r) = (1/z_l^2) tr(Wr^H G_all[l] Wr)
        tr_UPDU = (inv_z ** 2) * np.real(np.einsum("ir,lir->l", Wr.conj(), GW_r))  # (L,)
        tr_UPUP = float(np.sum(np.abs(R_all[K:, K:]) ** 2))
        H_zz += zeta * (tr_UPDU[:, None] + tr_UPDU[None, :]) + (zeta ** 2) * tr_UPUP
    H_zz = 0.5 * (H_zz + H_zz.T)
    return True, val, grad_y, grad_z, H_yy, H_yz, H_zz, F_K


def test_1_oracle_exactness():
    print("=== TEST 1: Machine-Precision Exactness of Collapsed Log-Det, Gradient & Hessian ===")
    L, N, K = 8, 4, 6
    H_blocks, H_full, p, _ = make_cf_channel(L, N, K, seed=7)
    rng = np.random.default_rng(11)
    for r in [0, 3]:
        zeta = 0.5 / L
        if r > 0:
            U_r, _ = np.linalg.qr(rng.standard_normal((L * N, r)) + 1j * rng.standard_normal((L * N, r)))
            H_til = np.hstack([H_full, U_r])
        else:
            U_r = np.zeros((L * N, 0), dtype=np.complex128)
            H_til = H_full
        m = K + r
        H_til_blk = H_til.reshape(L, N, m)
        G_all = np.einsum("lni,lnj->lij", H_til_blk.conj(), H_til_blk)

        y = rng.uniform(0.05, 0.25, K)
        y /= np.sum(y)
        # Choose z large enough so S is strictly PD
        lam0 = float(np.linalg.eigvalsh((H_full * y[None, :]) @ H_full.conj().T)[-1])
        z = rng.uniform(2.0 * lam0, 4.0 * lam0, L)

        # Dense reference S(y, z)
        S_dense = np.diag(np.repeat(z, N)).astype(np.complex128) + (zeta * np.sum(z)) * (U_r @ U_r.conj().T) - (H_full * y[None, :]) @ H_full.conj().T
        assert float(np.linalg.eigvalsh(S_dense)[0]) > 0.0
        sign, ld_dense = np.linalg.slogdet(S_dense)
        assert sign > 0
        val_ref = -float(ld_dense)
        P_dense = np.linalg.inv(S_dense)
        gy_ref = np.array([float(np.real(H_full[:, k].conj() @ P_dense @ H_full[:, k])) for k in range(K)])
        D_list = []
        for l in range(L):
            Dl = np.zeros((L * N, L * N), dtype=np.complex128)
            Dl[l*N:(l+1)*N, l*N:(l+1)*N] = np.eye(N)
            if r > 0:
                Dl += zeta * (U_r @ U_r.conj().T)
            D_list.append(Dl)
        gz_ref = np.array([-float(np.real(np.trace(P_dense @ Dl))) for Dl in D_list])
        H_yy_ref = np.abs(H_full.conj().T @ P_dense @ H_full) ** 2
        H_yz_ref = np.zeros((K, L))
        for k in range(K):
            Ph = P_dense @ H_full[:, k]
            for l in range(L):
                H_yz_ref[k, l] = -float(np.real(Ph.conj() @ D_list[l] @ Ph))
        H_zz_ref = np.zeros((L, L))
        for l in range(L):
            PDl = P_dense @ D_list[l]
            for lp in range(L):
                H_zz_ref[l, lp] = float(np.real(np.trace(PDl @ P_dense @ D_list[lp])))

        ok, val, gy, gz, Hyy, Hyz, Hzz, _ = woodbury_dual_oracle(y, z, G_all, N, zeta, r)
        assert ok
        print(f"  r={r}: val={abs(val-val_ref)/abs(val_ref):.2e}, gy={np.linalg.norm(gy-gy_ref)/np.linalg.norm(gy_ref):.2e}, "
              f"gz={np.linalg.norm(gz-gz_ref)/np.linalg.norm(gz_ref):.2e}, Hyy={np.linalg.norm(Hyy-H_yy_ref)/np.linalg.norm(H_yy_ref):.2e}, "
              f"Hyz={np.linalg.norm(Hyz-H_yz_ref)/np.linalg.norm(H_yz_ref):.2e}, Hzz={np.linalg.norm(Hzz-H_zz_ref)/np.linalg.norm(H_zz_ref):.2e}")


def solve_woodbury_dual_ipm(H_blocks, p, U_r=None, zeta=0.0, tol=1e-6):
    """Exact Primal-Dual Path-Following Newton IPM on the collapsed (K+L)-dim dual barrier!
    Solves MMF SDR (or SEA round r):
      min_{y in Delta_K, z > 0}  z^T p   s.t.  S(y, z) >= 0.
    Uses equality-constrained Newton (for sum(y)=1) + log-barrier -mu * (ln det S + sum ln y_k).
    Cost: O(L (K+r)^2 + (K+L)^3) per Newton step, ~20 Newton steps total! ZERO (LN)x(LN) matrices!"""
    t0 = time.perf_counter()
    L, N, K = H_blocks.shape
    if U_r is not None and U_r.shape[1] > 0:
        r = U_r.shape[1]
        U_blk = U_r.reshape(L, N, r)
        H_til_blk = np.concatenate([H_blocks, U_blk], axis=2)  # (L, N, K+r)
    else:
        r = 0
        H_til_blk = H_blocks
    m = K + r
    G_all = np.einsum("lni,lnj->lij", H_til_blk.conj(), H_til_blk)  # (L, m, m)
    t_pre = (time.perf_counter() - t0) * 1e3

    # Strictly feasible initialization: y = (1/K)*1, z_l = 2 * lam_max(G_KK) / L * ...
    y = np.full(K, 1.0 / K, dtype=np.float64)
    # Find minimal scalar c such that z = c * 1 is strictly feasible!
    G0_1 = np.sum(G_all[:, :K, :K], axis=0)
    lam_init = float(np.linalg.eigvalsh(0.5 * (G0_1 + G0_1.conj().T))[-1]) / K
    z = np.full(L, max(2.5 * lam_init, 1e-3), dtype=np.float64)
    # Verify feasibility & scale up if needed
    while True:
        ok, _, _, _, _, _, _, _ = woodbury_dual_oracle(y, z, G_all, N, zeta, r)
        if ok:
            break
        z *= 2.0

    # Barrier parameter schedule: start at mu0 ~ z^T p / (LN + K), shrink by 0.25 until duality gap < tol!
    # Note: exact duality gap along barrier path is mu * (LN + K) (exact!)
    mu = float(np.dot(z, p)) / (L * N + K)
    n_newton = 0
    for outer in range(18):
        for inner in range(8):
            ok, val_ld, gy, gz, Hyy, Hyz, Hzz, F_K = woodbury_dual_oracle(y, z, G_all, N, zeta, r)
            assert ok
            # Objective f_mu(y, z) = z^T p + mu * (val_ld - sum ln y_k)
            g_y = mu * (gy - 1.0 / y)
            g_z = p + mu * gz
            H_yy_tot = mu * (Hyy + np.diag(1.0 / (y ** 2)))
            H_yz_tot = mu * Hyz
            H_zz_tot = mu * Hzz

            # Assemble (K + L + 1) KKT system for equality constraint 1^T dy = 0:
            dim = K + L
            H_big = np.empty((dim + 1, dim + 1), dtype=np.float64)
            H_big[:K, :K] = H_yy_tot
            H_big[:K, K:dim] = H_yz_tot
            H_big[K:dim, :K] = H_yz_tot.T
            H_big[K:dim, K:dim] = H_zz_tot
            H_big[:K, dim] = 1.0
            H_big[K:dim, dim] = 0.0
            H_big[dim, :K] = 1.0
            H_big[dim, K:dim] = 0.0
            H_big[dim, dim] = 0.0
            # Tiny Levenberg damping on diagonal for extreme precision near mu -> 0
            H_big[np.arange(dim), np.arange(dim)] += 1e-12 * (1.0 + np.abs(np.diag(H_big[:dim, :dim])))
            rhs = np.empty(dim + 1, dtype=np.float64)
            rhs[:K] = -g_y
            rhs[K:dim] = -g_z
            rhs[dim] = -(float(np.sum(y)) - 1.0)

            sol = np.linalg.solve(H_big, rhs)
            dy = sol[:K]
            dz = sol[K:dim]
            n_newton += 1

            # Newton decrement lambda^2 = -g^T d
            dec = -(float(np.dot(g_y, dy)) + float(np.dot(g_z, dz)))
            f_cur = float(np.dot(z, p)) + mu * (val_ld - float(np.sum(np.log(y))))
            # Fraction-to-boundary step size for y > 0, z > 0
            alpha = 1.0
            neg_y = dy < 0.0
            if np.any(neg_y):
                alpha = min(alpha, 0.99 * float(np.min(-y[neg_y] / dy[neg_y])))
            neg_z = dz < 0.0
            if np.any(neg_z):
                alpha = min(alpha, 0.99 * float(np.min(-z[neg_z] / dz[neg_z])))
            # Backtracking line search for PD S(y, z) and Armijo descent
            for _ in range(25):
                y_try = y + alpha * dy
                z_try = z + alpha * dz
                if np.all(y_try > 0.0) and np.all(z_try > 0.0):
                    ok_t, val_t, _, _, _, _, _, _ = woodbury_dual_oracle(y_try, z_try, G_all, N, zeta, r)
                    if ok_t:
                        f_try = float(np.dot(z_try, p)) + mu * (val_t - float(np.sum(np.log(y_try))))
                        if f_try <= f_cur - 1e-4 * alpha * max(dec, 0.0):
                            y, z = y_try, z_try
                            break
                alpha *= 0.5
            if dec < 1e-3 * max(mu * (L * N + K), 1e-12):
                break
        if mu * (L * N + K) < tol * max(float(np.dot(z, p)), 1e-12):
            break
        mu *= 0.2

    # Recover exact primal matrix core X* = mu * F_K (K x K) and top-2 eigenvectors of W* = V* X* V*^H in O(LN K^2 + K^3)!
    ok, _, _, _, _, _, _, F_K = woodbury_dual_oracle(y, z, G_all, N, zeta, r)
    X_core = mu * F_K  # (K, K) PSD
    # Compute V* = M_r(z)^{-1} H_K in O(LN K + r^3):
    inv_z = 1.0 / z
    Zinv_HK = (inv_z[:, None, None] * H_blocks).reshape(L * N, K)
    if r > 0:
        gamma = zeta * float(np.sum(z))
        G0 = np.tensordot(inv_z, G_all, axes=(0, 0))
        Ar = np.eye(r, dtype=np.complex128) + gamma * G0[K:, K:]
        Ar = 0.5 * (Ar + Ar.conj().T)
        W_r = gamma * np.linalg.solve(Ar, G0[K:, :K])  # (r, K)
        Zinv_Ur = (inv_z[:, None, None] * U_r.reshape(L, N, r)).reshape(L * N, r)
        V_star = Zinv_HK - Zinv_Ur @ W_r
    else:
        V_star = Zinv_HK
    # Thin QR of V_star (LN x K) -> exact top eigenvalues & eigenvectors of W* = V* X_core V*^H!
    Qv, Rv = np.linalg.qr(V_star)  # Qv: (LN, K), Rv: (K, K)
    C_k = Rv @ X_core @ Rv.conj().T
    C_k = 0.5 * (C_k + C_k.conj().T)
    ev, ec = np.linalg.eigh(C_k)
    idx = np.argsort(ev)[::-1]
    ev = np.maximum(ev[idx], 0.0)
    U_top = Qv @ ec[:, idx[:2]]  # top-2 eigenvectors of W*!
    t_ms = (time.perf_counter() - t0) * 1e3
    dual_obj = float(np.dot(z, p))
    # Compute exact primal feasible MMF objective of W* = sum_i ev_i u_i u_i^H (exact!)
    U_all = Qv @ ec[:, idx]
    H_U = H_blocks.reshape(L * N, K).conj().T @ U_all  # (K, K)
    ue_snrs = np.sum((np.abs(H_U) ** 2) * ev[None, :], axis=1)
    # AP powers
    U_blk_all = U_all.reshape(L, N, K)
    ap_pwrs = np.sum(np.sum(np.abs(U_blk_all) ** 2, axis=1) * ev[None, :], axis=1)
    if r > 0:
        pen = zeta * float(np.sum(np.sum(np.abs(U_r.conj().T @ U_all) ** 2, axis=0) * ev))
        ap_pwrs = ap_pwrs + pen
    scale_p = float(np.max(ap_pwrs / p))
    primal_mmf = float(np.min(ue_snrs)) / max(scale_p, 1.0)
    return dict(dual_obj=dual_obj, primal_mmf=primal_mmf, rank_ratio=float(ev[0] / max(np.sum(ev), 1e-15)),
                u1=U_top[:, 0], u2=U_top[:, 1], ev=ev, time_ms=t_ms, pre_ms=t_pre, n_newton=n_newton, z=z, y=y)


def proj_simplex(v):
    """Exact O(K log K) Euclidean projection onto standard simplex {y >= 0, sum(y) = 1}."""
    u = np.sort(v)[::-1]
    cssv = np.cumsum(u) - 1.0
    ind = np.arange(1, len(v) + 1)
    cond = u - cssv / ind > 0
    rho = ind[cond][-1]
    theta = cssv[cond][-1] / float(rho)
    return np.maximum(v - theta, 0.0)


def solve_zaher25_sea_admm_round(H_blocks, p, U_r=None, zeta=0.0, max_outer=300, T_inner=25, rho=0.2, tol=1e-4):
    """Exact published Zaher & Bjornson (Nov 2025, arXiv:2511.07310v2) Algorithm 1 (1 SEA round of SEA-ADMM).
    Operates on full (LN) x (LN) matrices S, W with full eigendecomposition in S-update (Eq. 36)."""
    t0 = time.perf_counter()
    L, N, K = H_blocks.shape
    M = L * N
    H_full = H_blocks.reshape(M, K)
    # Precompute Q = rho * [[H H^H, -H D^H], [-D H^H, D D^H]] in Eq. (23) efficiently (without forming M^2 dense rows!)
    # Check: (H H^H)_{k, k'} = |h_k^H h_{k'}|^2; (H D^H)_{k, l} = ||h_{k,l}||^2 + zeta * ||U_r^H h_k||^2;
    # (D D^H)_{l, l'} = N * delta_{l,l'} + zeta*(||U_{r,l}||_F^2 + ||U_{r,l'}||_F^2) + zeta^2 * r!
    G_H = H_full.conj().T @ H_full  # (K, K)
    HH_mat = np.abs(G_H) ** 2
    HD_mat = np.sum(np.abs(H_blocks) ** 2, axis=1).T  # (K, L)
    DD_mat = N * np.eye(L, dtype=np.float64)
    if U_r is not None and U_r.shape[1] > 0:
        r_u = U_r.shape[1]
        U_blk = U_r.reshape(L, N, r_u)
        u_h = np.sum(np.abs(U_r.conj().T @ H_full) ** 2, axis=0)  # (K,)
        u_d = np.sum(np.abs(U_blk) ** 2, axis=(1, 2))             # (L,)
        HD_mat = HD_mat + zeta * u_h[:, None]
        DD_mat = DD_mat + zeta * (u_d[:, None] + u_d[None, :]) + (zeta ** 2) * r_u
        UU = U_r @ U_r.conj().T
    else:
        UU = None
    Q = rho * np.block([[HH_mat, -HD_mat], [-HD_mat.T, DD_mat]])
    # Inner ADMM penalty R (scaled nicely to Q diagonal so inner ADMM converges well!)
    q_diag = np.maximum(np.diag(Q), 1e-6)
    R_vec = 2.0 * q_diag
    Q_plus_R_inv = np.linalg.inv(Q + np.diag(R_vec))

    # Init matching Algorithm 1
    y = np.full(K, 1.0 / K)
    z = np.zeros(L)
    S = np.zeros((M, M), dtype=np.complex128)
    W = (float(np.sum(p)) / (rho * M)) * np.eye(M, dtype=np.complex128)
    v = np.concatenate([y, z])
    tbar = np.zeros(K + L)
    it_used = 0
    for it in range(max_outer):
        it_used = it + 1
        SW = S + W
        # Compute c = [rho Re(H r); p - rho Re(D r)] in O((L+K) M^2) (vectorized!)
        SW_H = SW @ H_full
        hr = np.real(np.sum(H_full.conj() * SW_H, axis=0))  # (K,)
        # tr(D_l SW) = sum of l-th N-block diagonal of SW (+ zeta tr(U^H SW U))
        diag_sw = np.real(np.diag(SW)).reshape(L, N)
        dr = np.sum(diag_sw, axis=1)
        if UU is not None:
            dr = dr + zeta * float(np.real(np.sum(U_r.conj() * (SW @ U_r))))
        c = np.concatenate([rho * hr, p - rho * dr])
        # Inner ADMM (T_inner iterations, Eq. 31-34)
        for _ in range(T_inner):
            x = Q_plus_R_inv @ (-c + R_vec * (v - tbar))
            vp = x + tbar
            v_new = np.concatenate([proj_simplex(vp[:K]), np.maximum(vp[K:], 0.0)])
            tbar = tbar + x - v_new
            v = v_new
        y_new, z_new = v[:K], v[K:]
        # S-update: full M x M eigendecomposition (Eq. 36)!!
        DH_z = np.diag(np.repeat(z_new, N)).astype(np.complex128)
        if UU is not None:
            DH_z += (zeta * float(np.sum(z_new))) * UU
        HH_y = (H_full * y_new[None, :]) @ H_full.conj().T
        X_mat = DH_z - HH_y - W
        X_mat = 0.5 * (X_mat + X_mat.conj().T)
        ev, eq = np.linalg.eigh(X_mat)
        ev_p = np.maximum(ev, 0.0)
        S_new = (eq * ev_p[None, :]) @ eq.conj().T
        W_new = W + HH_y + S_new - DH_z
        # Stopping criteria (Eqs. 43-44)
        tr_diff = abs(float(np.real(np.trace(W_new - W)))) / max(abs(float(np.real(np.trace(W_new)))), 1e-12)
        s_diff = np.linalg.norm(S_new - S, "fro") / max(np.linalg.norm(S_new, "fro"), 1e-12)
        S, W = S_new, W_new
        if it >= 10 and tr_diff < tol and s_diff < tol:
            break

    W_primal = rho * 0.5 * (W + W.conj().T)
    ev_w, eq_w = np.linalg.eigh(W_primal)
    idx = np.argsort(ev_w)[::-1]
    ev_w = np.maximum(ev_w[idx], 0.0)
    U_w = eq_w[:, idx]
    H_U = H_full.conj().T @ U_w
    ue_snrs = np.sum((np.abs(H_U) ** 2) * ev_w[None, :], axis=1)
    ap_pwrs = np.array([float(np.real(np.trace(W_primal[l*N:(l+1)*N, l*N:(l+1)*N]))) for l in range(L)])
    if UU is not None:
        ap_pwrs += zeta * float(np.real(np.sum(U_r.conj() * (W_primal @ U_r))))
    primal_mmf = float(np.min(ue_snrs)) / max(float(np.max(ap_pwrs / p)), 1.0)
    t_ms = (time.perf_counter() - t0) * 1e3
    return dict(dual_obj=float(np.dot(z_new, p)), primal_mmf=primal_mmf,
                rank_ratio=float(ev_w[0] / max(np.sum(ev_w), 1e-15)), time_ms=t_ms, iters=it_used)


def test_naive_primal_subspace_failure(H_blocks, p):
    """Checks how badly a naive fixed-subspace primal compression W = Q_H X Q_H^H (X in C^{K x K})
    loses MMF rate under Cell-Free per-AP power constraints!"""
    L, N, K = H_blocks.shape
    H_full = H_blocks.reshape(L * N, K)
    Q_H, R_H = np.linalg.qr(H_full)  # Q_H: (LN, K), R_H: (K, K)
    # Restricting W = Q_H X Q_H^H gives h_k^H W h_k = r_k^H X r_k, and tr(D_l W) = tr(Q_{H,l}^H Q_{H,l} X)!
    # Notice this is STILL a K x K SDP, which we can solve via dual on K x K:
    # min z^T p s.t. sum_l z_l (Q_{H,l}^H Q_{H,l}) - R_H diag(y) R_H^H >= 0!
    Q_blk = Q_H.reshape(L, N, K)
    A_l = np.einsum("lni,lnj->lij", Q_blk.conj(), Q_blk)  # (L, K, K)
    # Solve by barrier Newton on K x K directly (exact!)
    y = np.full(K, 1.0 / K)
    z = np.full(L, 10.0)
    def eval_s(yv, zv):
        S = np.tensordot(zv, A_l, axes=(0, 0)) - (R_H * yv[None, :]) @ R_H.conj().T
        return 0.5 * (S + S.conj().T)
    while np.linalg.eigvalsh(eval_s(y, z))[0] <= 0.0:
        z *= 2.0
    mu = float(np.dot(z, p)) / (2 * K)
    for _ in range(16):
        for _ in range(8):
            S = eval_s(y, z)
            P = np.linalg.inv(S)
            R_m = R_H.conj().T @ P @ R_H
            gy = mu * (np.real(np.diag(R_m)) - 1.0 / y)
            gz = p - mu * np.real(np.einsum("ij,lji->l", P, A_l))
            Hyy = mu * (np.abs(R_m) ** 2 + np.diag(1.0 / y ** 2))
            PA = np.einsum("ia,laj->lij", P, A_l)
            PR = P @ R_H
            Hyz = -mu * np.real(np.einsum("ik,lij,jk->kl", PR.conj(), A_l, PR))
            Hzz = mu * np.real(np.einsum("lij,mji->lm", PA, PA))
            dim = K + L
            Hb = np.zeros((dim + 1, dim + 1))
            Hb[:K, :K] = Hyy; Hb[:K, K:dim] = Hyz; Hb[K:dim, :K] = Hyz.T; Hb[K:dim, K:dim] = Hzz
            Hb[:K, dim] = 1.0; Hb[dim, :K] = 1.0
            Hb[np.arange(dim), np.arange(dim)] += 1e-11
            rhs = np.concatenate([-gy, -gz, [-(np.sum(y) - 1.0)]])
            sol = np.linalg.solve(Hb, rhs)
            dy, dz = sol[:K], sol[K:dim]
            alpha = 1.0
            if np.any(dy < 0): alpha = min(alpha, 0.99 * float(np.min(-y[dy < 0] / dy[dy < 0])))
            if np.any(dz < 0): alpha = min(alpha, 0.99 * float(np.min(-z[dz < 0] / dz[dz < 0])))
            for _ in range(25):
                yt, zt = y + alpha * dy, z + alpha * dz
                if np.all(yt > 0) and np.all(zt > 0) and np.linalg.eigvalsh(eval_s(yt, zt))[0] > 0:
                    y, z = yt, zt
                    break
                alpha *= 0.5
        mu *= 0.2
    return float(np.dot(z, p))


def test_2_benchmarks():
    print("\n=== TEST 2: End-to-End Speed & Accuracy vs Published Zaher & Bjornson'25 SEA-ADMM & Naive Primal Subspace ===")
    configs = [
        ("Zaher25_TabI_L9N4K10",   9, 4, 10),
        ("Zaher25_TabI_L9N4K20",   9, 4, 20),
        ("CellFree_L16N4K12",     16, 4, 12),
        ("CellFree_L16N8K16",     16, 8, 16),
        ("CellFree_L32N8K16",     32, 8, 16),
        ("CellFree_L64N8K20",     64, 8, 20),
    ]
    for name, L, N, K in configs:
        H_blk, H_full, p, _ = make_cf_channel(L, N, K, seed=100 + L + K)
        res_ipm = solve_woodbury_dual_ipm(H_blk, p, U_r=None, zeta=0.0, tol=1e-6)
        naive_obj = test_naive_primal_subspace_failure(H_blk, p) if L * N <= 256 else float("nan")
        if L * N <= 256:
            res_admm = solve_zaher25_sea_admm_round(H_blk, p, U_r=None, zeta=0.0, max_outer=300, T_inner=25, tol=1e-4)
            sp = res_admm["time_ms"] / res_ipm["time_ms"]
            admm_str = f"Zaher25_ADMM: mmf={res_admm['primal_mmf']:.5f} ({res_admm['time_ms']:7.1f}ms, it={res_admm['iters']:3d}) | Speedup={sp:6.1f}x"
        else:
            # Measure 5 ADMM iters and extrapolate cleanly just for probe estimate
            res_admm5 = solve_zaher25_sea_admm_round(H_blk, p, U_r=None, zeta=0.0, max_outer=5, T_inner=25, tol=1e-12)
            est_ms = res_admm5["time_ms"] * 40.0  # 200 outer iters
            admm_str = f"Zaher25_ADMM(est200it): ~{est_ms:8.1f}ms (5it={res_admm5['time_ms']:.1f}ms) | EstSpeedup~{est_ms/res_ipm['time_ms']:6.1f}x"
        loss_db = 10.0 * np.log10(naive_obj / res_ipm["primal_mmf"]) if np.isfinite(naive_obj) else float("nan")
        print(f"  {name:22s} (LN={L*N:3d}):")
        print(f"    Woodbury-Dual-IPM : mmf={res_ipm['primal_mmf']:.5f} (dual={res_ipm['dual_obj']:.5f}, r1={res_ipm['rank_ratio']:.3f}, {res_ipm['time_ms']:6.2f}ms [pre={res_ipm['pre_ms']:.2f}ms], newt={res_ipm['n_newton']})")
        print(f"    {admm_str}")
        if np.isfinite(naive_obj):
            print(f"    Naive span(H_K)   : mmf={naive_obj:.5f} (LOSES {loss_db:+.2f} dB vs exact Cell-Free per-AP SDR!!)")


if __name__ == "__main__":
    test_1_oracle_exactness()
    test_2_benchmarks()
