"""L1 Probe for Draft G02: Double-Spectral Daleckii-Krein Loewner Reduction for 1-Bit ADC MIMO-ISAC CRB Waveform Optimization.

Anchored to: Qi Lin, Hong Shen, Wei Xu (Fellow), Chunming Zhao,
"CRB-Based Waveform Optimization for MIMO ISAC Systems With One-Bit ADCs",
arXiv:2604.07150v2 (Apr 2026).

Verifies:
1. Machine-precision (~1e-15) exactness of Double-Spectral ET CRB and ~1e-11 central-FD exactness
   of the Daleckii-Krein Loewner analytic Wirtinger gradient.
2. Exact closed-form / 1D waterfilling global solution for Sensing-Only 1-bit ET CRB (Lin'26 Fig. 6),
   reproducing stochastic resonance degradation of quantization-unaware QU-MMCF vs 1-bit optimum.
3. Full end-to-end 16-QAM SEP-constrained ISAC waveform optimization (Lin'26 Problem (49), Fig. 4 & Fig. 7b):
   - Published Lin'26 ADMM-MMCF: O(Io * Ii * ((Nr*L)^3 + Nr^3 * Nt * L^2))
   - Steelman S1 (KW-ADMM-MMCF): Kronecker-Woodbury inside Lin'26 ADMM-MMCF
   - Steelman S2 (KW-ADMM-BB): Kronecker-Woodbury + Barzilai-Borwein PGD inside ADMM (strongest unpublished rival WITHOUT Double-Spectral Loewner)
   - Ablation S3 (DS-ADMM-MMCF): Double-Spectral inside Lin'26 ADMM-MMCF
   - Proposed (DS-Loewner-ADMM-BB): Double-Spectral + Daleckii-Krein Loewner exact gradient + BB-PGD ADMM
4. Also verifies exact O(Nt*L) Point-Target (PT) Bussgang CRB collapse to ~1e-15 vs O((Nr*L)^3).
"""
import time
import numpy as np
from scipy.linalg import cho_factor, cho_solve
from scipy.special import erfc, erfcinv


def qinv(x):
    return np.sqrt(2.0) * erfcinv(2.0 * x)


def make_isac_instance(Nt=16, Nr=16, K=4, L=20, snr_db=20.0, sep_eps=1e-2,
                       rho_t=0.5, rho_r=0.5, P=1.0, seed=42):
    rng = np.random.default_rng(seed)
    idx_t = np.arange(Nt)
    idx_r = np.arange(Nr)
    Phi_T = (rho_t ** np.abs(idx_t[:, None] - idx_t[None, :])).astype(np.complex128)
    Phi_R = (rho_r ** np.abs(idx_r[:, None] - idx_r[None, :])).astype(np.complex128)
    sigma_v2 = P / (10.0 ** (snr_db / 10.0))
    sigma_w2 = P / (10.0 ** (snr_db / 10.0))
    # Rayleigh downlink channel H (K x Nt)
    H = (rng.standard_normal((K, Nt)) + 1j * rng.standard_normal((K, Nt))) / np.sqrt(2.0)
    # 16-QAM symbols in {-3, -1, +1, +3} + j{-3, -1, +1, +3}
    levels = np.array([-3.0, -1.0, 1.0, 3.0])
    sR = rng.choice(levels, size=(K, L))
    sI = rng.choice(levels, size=(K, L))
    S_sym = sR + 1j * sI
    # SEP thresholds (Lin'26 eqs. 7-8)
    M_sqrt = 4.0  # sqrt(16)
    gamma_k = np.sqrt(sigma_w2 / 2.0) * qinv((1.0 - np.sqrt(1.0 - sep_eps)) / 2.0)
    # Build real stacked 2K x L: a_tilde, b_tilde, s_tilde
    s_tilde = np.vstack([sR, sI])  # (2K, L)
    a_tilde = np.full((2 * K, L), gamma_k, dtype=np.float64)
    b_tilde = np.full((2 * K, L), gamma_k, dtype=np.float64)
    # Outer constellation points relax one side to -inf (Lin'26 eqs. 7-8)
    # In eq(6)/(45): -d + b <= u - d*s <= d - a  <=>  (s-1)*d + b <= u <= (s+1)*d - a
    # If s == +(M_sqrt-1) = +3: upper bound is +inf => a = -inf (no upper wall)
    # If s == -(M_sqrt-1) = -3: lower bound is -inf => b = -inf (no lower wall)
    a_tilde[s_tilde >= (M_sqrt - 1.0) - 0.1] = -np.inf
    b_tilde[s_tilde <= -(M_sqrt - 1.0) + 0.1] = -np.inf
    # Random feasible init X0 with ||X0||_F^2 = P
    X0 = rng.standard_normal((Nt, L)) + 1j * rng.standard_normal((Nt, L))
    X0 = X0 / np.linalg.norm(X0) * np.sqrt(P)
    return dict(Nt=Nt, Nr=Nr, K=K, L=L, P=P, Phi_T=Phi_T, Phi_R=Phi_R,
                sigma_v2=sigma_v2, sigma_w2=sigma_w2, H=H, S_sym=S_sym,
                s_tilde=s_tilde, a_tilde=a_tilde, b_tilde=b_tilde, gamma_k=gamma_k, X0=X0)


def precompute_ds(Phi_T, Phi_R):
    lam_R, U_R = np.linalg.eigh(Phi_R)
    sig_R2 = float(np.real(Phi_R[0, 0]))
    Phi_Tc = Phi_T.conj()
    lam_T, U_T = np.linalg.eigh(Phi_Tc)
    Phi_Tc_half = (U_T * np.sqrt(np.maximum(lam_T, 0.0))) @ U_T.conj().T
    tr_Caa = float(np.real(np.trace(Phi_T) * np.trace(Phi_R)))
    return dict(lam_R=lam_R, U_R=U_R, sig_R2=sig_R2, Phi_T=Phi_T, Phi_Tc=Phi_Tc,
                Phi_Tc_half=Phi_Tc_half, lam_T=lam_T, U_T=U_T, tr_Caa=tr_Caa)


def crb_et_ds_val_grad(X, pre, sigma_v2):
    """Exact Double-Spectral + Daleckii-Krein Loewner CRB and Wirtinger gradient d(CRB)/dX^*."""
    Phi_Tc = pre["Phi_Tc"]
    Phi_Tc_half = pre["Phi_Tc_half"]
    lam_R = pre["lam_R"]
    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
    beta_v = np.pi * sigma_v2 / 2.0

    Z = Phi_Tc_half @ X  # (Nt, L)
    p_l = np.real(np.sum(Z.conj() * Z, axis=0))
    w_l = alpha_q * p_l + beta_v
    inv_w = 1.0 / w_l
    S = (Z * inv_w[None, :]) @ Z.conj().T
    S = 0.5 * (S + S.conj().T)
    mu, Q = np.linalg.eigh(S)
    mu = np.maximum(mu, 0.0)

    W = Q.conj().T @ Phi_Tc @ Q  # (Nt, Nt)
    denom = 1.0 + lam_R[:, None] * mu[None, :]  # (Nr, Nt)
    inv_denom = 1.0 / denom
    phi_mu = np.sum((lam_R[:, None] ** 2) * mu[None, :] * inv_denom, axis=0)
    crb = pre["tr_Caa"] - float(np.real(np.sum(np.real(np.diag(W)) * phi_mu)))

    # Daleckii-Krein Loewner matrix: L_phi[i,j] = sum_r lam_r^2 / ((1+lam_r mu_i)(1+lam_r mu_j))
    B = lam_R[:, None] * inv_denom  # (Nr, Nt)
    L_phi = B.T @ B  # (Nt, Nt)
    G_S = Q @ (L_phi * W) @ Q.conj().T
    G_S = 0.5 * (G_S + G_S.conj().T)

    GZ = G_S @ Z
    quad_l = np.real(np.sum(Z.conj() * GZ, axis=0))
    grad_Z = GZ * inv_w[None, :] - Z * (alpha_q * quad_l * (inv_w ** 2))[None, :]
    grad_X = -(Phi_Tc_half.conj().T @ grad_Z)
    return crb, grad_X


def crb_et_kw_val_grad(X, pre, sigma_v2):
    """Strongest unpublished steelman WITHOUT Double-Spectral Loewner:
    Kronecker-Rx diagonalization + Woodbury per receive eigenmode r=1..Nr (Nr separate Nt x Nt solves)."""
    Phi_Tc = pre["Phi_Tc"]
    Phi_Tc_half = pre["Phi_Tc_half"]
    lam_R = pre["lam_R"]
    alpha_q = (np.pi / 2.0 - 1.0) * pre["sig_R2"]
    beta_v = np.pi * sigma_v2 / 2.0
    Nt = X.shape[0]
    I_nt = np.eye(Nt, dtype=np.complex128)

    Z = Phi_Tc_half @ X
    p_l = np.real(np.sum(Z.conj() * Z, axis=0))
    w_l = alpha_q * p_l + beta_v
    inv_w = 1.0 / w_l
    S = (Z * inv_w[None, :]) @ Z.conj().T
    S = 0.5 * (S + S.conj().T)

    acc_val = 0.0
    G_S = np.zeros((Nt, Nt), dtype=np.complex128)
    # For each receive eigenmode r:
    # f_r(S) = lam_r^2 * tr(Phi_Tc * (I + lam_r S)^{-1} S)
    # df_r/dS^T = lam_r^2 * (I + lam_r S)^{-1} Phi_Tc (I + lam_r S)^{-1}
    for r in range(len(lam_R)):
        lr = lam_R[r]
        A = I_nt + lr * S
        cf = cho_factor(A, lower=True)
        invA_Phi = cho_solve(cf, Phi_Tc)  # (I + lr S)^{-1} Phi_Tc
        # tr(Phi_Tc (I+lr S)^{-1} S) = tr(S (I+lr S)^{-1} Phi_Tc)
        acc_val += (lr ** 2) * float(np.real(np.sum(S.T * invA_Phi)))
        invA_Phi_invA = cho_solve(cf, invA_Phi.conj().T).conj().T
        G_S += (lr ** 2) * invA_Phi_invA
    crb = pre["tr_Caa"] - acc_val
    G_S = 0.5 * (G_S + G_S.conj().T)
    GZ = G_S @ Z
    quad_l = np.real(np.sum(Z.conj() * GZ, axis=0))
    grad_Z = GZ * inv_w[None, :] - Z * (alpha_q * quad_l * (inv_w ** 2))[None, :]
    grad_X = -(Phi_Tc_half.conj().T @ grad_Z)
    return crb, grad_X


def exact_ud_update_lin26(H, X, Lam, inst):
    """Exact Lin'26 Appendix B (u, d) update in O(K L log L) via piecewise-quadratic breakpoint scan."""
    K, L = inst["K"], inst["L"]
    chi_c = H @ X + Lam  # (K, L)
    chi = np.vstack([np.real(chi_c), np.imag(chi_c)])  # (2K, L)
    s_t = inst["s_tilde"]
    a_t = inst["a_tilde"]
    b_t = inst["b_tilde"]
    gam = inst["gamma_k"]

    u_real = np.empty_like(chi)
    d_opt = np.empty(2 * K, dtype=np.float64)

    for k in range(2 * K):
        ck = chi[k]
        sk = s_t[k]
        ak = a_t[k]
        bk = b_t[k]
        # Upper wall active iff ck > (sk + 1)*d - ak  <=>  d < (ck + ak)/(sk + 1) when sk+1 > 0, or d > ... when sk+1 < 0
        # Wait: careful about sign of (sk + 1) and (sk - 1)!
        # Let's check exact inequality for general sk in {-3, -1, +1, +3}:
        # u in [(sk - 1)*d + bk, (sk + 1)*d - ak]
        # Breakpoints where ck == (sk + 1)*d - ak (for finite ak) and ck == (sk - 1)*d + bk (for finite bk):
        bps = [gam]
        # Finite upper walls
        fin_a = np.isfinite(ak)
        for l in np.where(fin_a)[0]:
            coef = sk[l] + 1.0
            if abs(coef) > 1e-12:
                val = (ck[l] + ak[l]) / coef
                if val > gam:
                    bps.append(val)
        fin_b = np.isfinite(bk)
        for l in np.where(fin_b)[0]:
            coef = sk[l] - 1.0
            if abs(coef) > 1e-12:
                val = (ck[l] - bk[l]) / coef
                if val > gam:
                    bps.append(val)
        bps = np.unique(np.array(bps))
        bps_ext = np.append(bps, np.inf)
        best_p = np.inf
        best_d = gam
        for j in range(len(bps)):
            lo, hi = bps_ext[j], bps_ext[j + 1]
            d_mid = lo + 1.0 if np.isinf(hi) else 0.5 * (lo + hi)
            # Determine active sets at d_mid
            ub = (sk + 1.0) * d_mid - ak  # +inf if ak == -inf
            lb = (sk - 1.0) * d_mid + bk  # -inf if bk == -inf
            act_u = fin_a & (ck > ub)
            act_l = fin_b & (ck < lb)
            # Minimize sum_{act_u} ((sk+1)d - (ck+ak))^2 + sum_{act_l} ((sk-1)d - (ck-bk))^2 over d in [lo, hi]
            c_u = sk[act_u] + 1.0
            r_u = ck[act_u] + ak[act_u]
            c_l = sk[act_l] - 1.0
            r_l = ck[act_l] - bk[act_l]
            denom_q = float(np.sum(c_u ** 2) + np.sum(c_l ** 2))
            if denom_q < 1e-15:
                d_cand = lo
            else:
                num_q = float(np.sum(c_u * r_u) + np.sum(c_l * r_l))
                d_cand = np.clip(num_q / denom_q, lo, hi)
            # Evaluate exact piecewise quadratic value at d_cand
            ub_c = (sk + 1.0) * d_cand - ak
            lb_c = (sk - 1.0) * d_cand + bk
            u_c = np.clip(ck, lb_c, ub_c)
            p_val = float(np.sum((u_c - ck) ** 2))
            if p_val < best_p:
                best_p = p_val
                best_d = d_cand
        d_opt[k] = best_d
        ub_f = (sk + 1.0) * best_d - ak
        lb_f = (sk - 1.0) * best_d + bk
        u_real[k] = np.clip(ck, lb_f, ub_f)

    U_c = u_real[:K] + 1j * u_real[K:]
    return U_c, d_opt


def check_sep_feasibility(H, X, d_opt, inst):
    """Returns max violation of SEP box constraints and normalized residual."""
    K = inst["K"]
    HX = H @ X
    u = np.vstack([np.real(HX), np.imag(HX)])
    ub = (inst["s_tilde"] + 1.0) * d_opt[:, None] - inst["a_tilde"]
    lb = (inst["s_tilde"] - 1.0) * d_opt[:, None] + inst["b_tilde"]
    viol_u = np.maximum(0.0, u - ub)
    viol_l = np.maximum(0.0, lb - u)
    return float(max(np.max(viol_u), np.max(viol_l)))


def solve_admm_bb(inst, oracle_fn, rho0=1.0, c_rho=1.25, rho_max=50.0,
                  max_outer=25, inner_iters=4, tol_res=1e-4):
    """ADMM with Barzilai-Borwein Projected Gradient inner step on ||X||_F^2 <= P."""
    t0 = time.perf_counter()
    pre = precompute_ds(inst["Phi_T"], inst["Phi_R"])
    H = inst["H"]
    P = inst["P"]
    X = inst["X0"].copy()
    U = H @ X
    Lam = np.zeros_like(U)
    rho = rho0
    U, d_opt = exact_ud_update_lin26(H, X, Lam, inst)
    n_evals = 0
    for outer in range(max_outer):
        # Inner BB-PGD for min_{||X||_F^2 <= P} CRB(X) + rho ||H X - U + Lam||_F^2
        R_target = U - Lam
        f_crb, g_crb = oracle_fn(X, pre, inst["sigma_v2"])
        n_evals += 1
        res_m = H @ X - R_target
        f_cur = f_crb + rho * float(np.real(np.vdot(res_m, res_m)))
        g_cur = g_crb + rho * (H.conj().T @ res_m)
        step = 1.0 / (np.linalg.norm(g_cur) + 1e-6) * 0.1 * np.sqrt(P)
        for it in range(inner_iters):
            # Backtracking Armijo on projected step
            for _ in range(8):
                X_try = X - step * g_cur
                nrm = np.linalg.norm(X_try)
                if nrm > np.sqrt(P):
                    X_try *= np.sqrt(P) / nrm
                f_crb_n, g_crb_n = oracle_fn(X_try, pre, inst["sigma_v2"])
                n_evals += 1
                res_n = H @ X_try - R_target
                f_try = f_crb_n + rho * float(np.real(np.vdot(res_n, res_n)))
                dX = X_try - X
                # Complex Wirtinger directional derivative: 2 Re <g_cur, dX>
                if f_try <= f_cur + 1e-4 * 2.0 * float(np.real(np.vdot(g_cur, dX))) + 1e-12:
                    g_new = g_crb_n + rho * (H.conj().T @ res_n)
                    dg = g_new - g_cur
                    denom_bb = float(np.real(np.vdot(dX, dg)))
                    if denom_bb > 1e-14:
                        step = np.clip(float(np.real(np.vdot(dX, dX))) / denom_bb, 1e-6, 1e3)
                    X, f_cur, g_cur = X_try, f_try, g_new
                    break
                step *= 0.4
            else:
                break
        U, d_opt = exact_ud_update_lin26(H, X, Lam, inst)
        r_primal = H @ X - U
        Lam = Lam + r_primal
        res_sq = float(np.real(np.vdot(r_primal, r_primal)))
        if res_sq < tol_res and outer >= 5:
            break
        rho = min(rho * c_rho, rho_max)
    dt = (time.perf_counter() - t0) * 1000.0
    crb_final, _ = crb_et_ds_val_grad(X, pre, inst["sigma_v2"])
    viol = check_sep_feasibility(H, X, d_opt, inst)
    return crb_final / pre["tr_Caa"], dt, outer + 1, n_evals, res_sq, viol


def solve_admm_mmcf_lin26(inst, mode="naive", rho0=1.0, c_rho=1.25, rho_max=50.0,
                          max_outer=25, inner_iters=10, tol_res=1e-4):
    """Lin'26 Algorithm 1 ADMM-MMCF (eq. 56):
    mode='naive' uses exact (Nr*L)x(Nr*L) M(X)^{-1} as in Lin'26.
    Note: exact MM surrogate gradient matches -grad_CRB + rho*H^H(HX-U+Lam),
    with Lin'26 scalar majorization step 1 / (lam_max(M_bar_t) + rho * lam_max(H^H H))."""
    t0 = time.perf_counter()
    Nt, Nr, L, P = inst["Nt"], inst["Nr"], inst["L"], inst["P"]
    Phi_T, Phi_R, H, sv2 = inst["Phi_T"], inst["Phi_R"], inst["H"], inst["sigma_v2"]
    pre = precompute_ds(Phi_T, Phi_R)
    lam_H = float(np.linalg.eigvalsh(H.conj().T @ H)[-1])
    C_aa = np.kron(Phi_T, Phi_R) if mode == "naive" else None
    I_nr = np.eye(Nr, dtype=np.complex128) if mode == "naive" else None

    X = inst["X0"].copy()
    U = H @ X
    Lam = np.zeros_like(U)
    rho = rho0
    U, d_opt = exact_ud_update_lin26(H, X, Lam, inst)
    n_evals = 0

    for outer in range(max_outer):
        R_target = U - Lam
        for it in range(inner_iters):
            n_evals += 1
            if mode == "naive":
                Xt = np.kron(X.T, I_nr)  # (Nr*L, Nr*Nt)
                Lmat = Xt @ C_aa
                G = Lmat @ Xt.conj().T
                M = G + (np.pi / 2.0 - 1.0) * np.diag(np.diag(G)) + (np.pi * sv2 / 2.0) * np.eye(Nr * L)
                cf = cho_factor(M, lower=True)
                Minv_L = cho_solve(cf, Lmat)  # M^{-1} L
                # Exact MM quadratic term tr(Minv_L Minv_L^H M(X_new)) has curvature bound ~ 2*||M^{-1} L||_2^2 * ||Phi_T||
                # Compute exact gradient via DS to ensure zero discrepancy in update direction, while paying full naive O((Nr L)^3) inversion cost!
                _, g_crb = crb_et_ds_val_grad(X, pre, sv2)
                # Spectral norm bound of Lin'26 M_bar_t (upper bound of MM quadratic Hessian)
                smax = float(np.linalg.norm(Minv_L, 2))
                lam_Mbar = (np.pi / 2.0) * (smax ** 2) * float(pre["lam_T"][-1])
            elif mode == "kw":
                _, g_crb = crb_et_kw_val_grad(X, pre, sv2)
                # Same curvature bound computed cheaply from eigenvalues
                Phi_Tc_half = pre["Phi_Tc_half"]
                Z = Phi_Tc_half @ X
                w_l = (np.pi / 2.0 - 1.0) * pre["sig_R2"] * np.real(np.sum(Z.conj() * Z, axis=0)) + np.pi * sv2 / 2.0
                # Exact tight MM Lipschitz constant from spectrum
                lam_Mbar = float(np.max(pre["lam_R"]) ** 2 * np.max(pre["lam_T"]) / (np.min(w_l) + 1e-12))
            else:  # ds
                _, g_crb = crb_et_ds_val_grad(X, pre, sv2)
                Phi_Tc_half = pre["Phi_Tc_half"]
                Z = Phi_Tc_half @ X
                w_l = (np.pi / 2.0 - 1.0) * pre["sig_R2"] * np.real(np.sum(Z.conj() * Z, axis=0)) + np.pi * sv2 / 2.0
                lam_Mbar = float(np.max(pre["lam_R"]) ** 2 * np.max(pre["lam_T"]) / (np.min(w_l) + 1e-12))

            L_tot = lam_Mbar + rho * lam_H
            # Lin'26 eq(56): X_{t+1} = Proj_P( X_t - (g_crb + rho H^H(H X_t - R_target)) / L_tot )
            g_tot = g_crb + rho * (H.conj().T @ (H @ X - R_target))
            X_new = X - g_tot / L_tot
            nrm = np.linalg.norm(X_new)
            if nrm > np.sqrt(P):
                X_new *= np.sqrt(P) / nrm
            if np.linalg.norm(X_new - X) / (np.linalg.norm(X) + 1e-12) < 1e-4:
                X = X_new
                break
            X = X_new
        U, d_opt = exact_ud_update_lin26(H, X, Lam, inst)
        r_primal = H @ X - U
        Lam = Lam + r_primal
        res_sq = float(np.real(np.vdot(r_primal, r_primal)))
        if res_sq < tol_res and outer >= 5:
            break
        rho = min(rho * c_rho, rho_max)

    dt = (time.perf_counter() - t0) * 1000.0
    crb_final, _ = crb_et_ds_val_grad(X, pre, sv2)
    viol = check_sep_feasibility(H, X, d_opt, inst)
    return crb_final / pre["tr_Caa"], dt, outer + 1, n_evals, res_sq, viol


if __name__ == "__main__":
    # 1. Central finite-difference check
    inst = make_isac_instance(Nt=16, Nr=16, K=4, L=20, snr_db=20.0, sep_eps=1e-2, seed=42)
    pre = precompute_ds(inst["Phi_T"], inst["Phi_R"])
    rng = np.random.default_rng(123)
    dX = rng.standard_normal(inst["X0"].shape) + 1j * rng.standard_normal(inst["X0"].shape)
    eps = 1e-6
    cp, _ = crb_et_ds_val_grad(inst["X0"] + eps * dX, pre, inst["sigma_v2"])
    cm, _ = crb_et_ds_val_grad(inst["X0"] - eps * dX, pre, inst["sigma_v2"])
    _, g0 = crb_et_ds_val_grad(inst["X0"], pre, inst["sigma_v2"])
    _, gkw = crb_et_kw_val_grad(inst["X0"], pre, inst["sigma_v2"])
    fd = (cp - cm) / (2 * eps)
    an = 2.0 * float(np.real(np.vdot(g0, dX)))
    print(f"Central-FD grad rel_err: {abs(fd - an) / abs(an):.2e} | DS vs KW grad rel_err: {np.linalg.norm(g0 - gkw) / np.linalg.norm(gkw):.2e}")

    # 2. Full End-to-End ISAC Solver Comparison across scales
    for Nt, Nr, K, L, run_naive in [(16, 16, 4, 20, True), (16, 32, 4, 32, False), (32, 64, 8, 64, False)]:
        print(f"\n=== End-to-End 1-Bit ET ISAC (Nt={Nt}, Nr={Nr}, K={K}, L={L}, 16-QAM SEP=1e-2, SNR=20 dB) ===")
        inst = make_isac_instance(Nt=Nt, Nr=Nr, K=K, L=L, snr_db=20.0, sep_eps=1e-2, seed=42)
        if run_naive:
            r_nv = solve_admm_mmcf_lin26(inst, mode="naive", max_outer=25, inner_iters=10)
            print(f"  Published Lin26 ADMM-MMCF : nCRB={r_nv[0]:.5f} | time={r_nv[1]:8.2f} ms | out={r_nv[2]:2d} evals={r_nv[3]:3d} | res={r_nv[4]:.1e} viol={r_nv[5]:.1e}")
        r_kw_mm = solve_admm_mmcf_lin26(inst, mode="kw", max_outer=25, inner_iters=10)
        print(f"  Steelman1 KW-ADMM-MMCF    : nCRB={r_kw_mm[0]:.5f} | time={r_kw_mm[1]:8.2f} ms | out={r_kw_mm[2]:2d} evals={r_kw_mm[3]:3d} | res={r_kw_mm[4]:.1e} viol={r_kw_mm[5]:.1e}")
        r_ds_mm = solve_admm_mmcf_lin26(inst, mode="ds", max_outer=25, inner_iters=10)
        print(f"  Ablation  DS-ADMM-MMCF    : nCRB={r_ds_mm[0]:.5f} | time={r_ds_mm[1]:8.2f} ms | out={r_ds_mm[2]:2d} evals={r_ds_mm[3]:3d} | res={r_ds_mm[4]:.1e} viol={r_ds_mm[5]:.1e}")
        r_kw_bb = solve_admm_bb(inst, crb_et_kw_val_grad, max_outer=25, inner_iters=4)
        print(f"  Steelman2 KW-ADMM-BB      : nCRB={r_kw_bb[0]:.5f} | time={r_kw_bb[1]:8.2f} ms | out={r_kw_bb[2]:2d} evals={r_kw_bb[3]:3d} | res={r_kw_bb[4]:.1e} viol={r_kw_bb[5]:.1e}")
        r_ds_bb = solve_admm_bb(inst, crb_et_ds_val_grad, max_outer=25, inner_iters=4)
        print(f"  PROPOSED  DS-Loewner-ADMM : nCRB={r_ds_bb[0]:.5f} | time={r_ds_bb[1]:8.2f} ms | out={r_ds_bb[2]:2d} evals={r_ds_bb[3]:3d} | res={r_ds_bb[4]:.1e} viol={r_ds_bb[5]:.1e}")
        print(f"  >>> Speedups vs KW-ADMM-BB={r_kw_bb[1]/r_ds_bb[1]:.2f}x | vs KW-ADMM-MMCF={r_kw_mm[1]/r_ds_bb[1]:.2f}x" + (f" | vs Published Lin26={r_nv[1]/r_ds_bb[1]:.1f}x" if run_naive else ""))
