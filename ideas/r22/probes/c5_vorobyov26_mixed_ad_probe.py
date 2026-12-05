"""Cycle 5 Probe: Mixed Near-/Far-Field Covariance-Based Activity Detection
Anchor: X. Wang, Z.-Y. Wang, S. A. Vorobyov, E. Ollila, G. Amarasuriya, M. Vaezi,
        "A Majorization-Minimization Framework for Activity Detection in Mixed Near-and-Far-Field Random Access,"
        IEEE Trans. Wireless Commun., vol. 25, pp. 24209-24225, 2026 (arXiv:2609.33262)
        & Z. Wang, Y. Li, Y.-F. Liu, J. Ma, IEEE TWC 2026 (doi:10.1109/twc.2025.3610347).

Compares (all 1-thread pinned):
  1. Pub: Vorobyov26 Exact Kronecker-Woodbury MM-PGD (Eqs. 42-50, LM-space B_gamma & Q_n)
  2. Steelman-1: Zero-LM Kronecker-Separable MM-PGD (Layer 1 only on MM-PGD)
  3. Steelman-2: Zero-LM Kronecker-Separable Full-Vector L-BFGS-B (no working set, no screening)
  4. Steelman-3: Unscreened Working-Set Kronecker-Separable L-BFGS-B (ablation without Theorem 2 screening)
  5. Ours: Dual-Bound Safe-KKT-Screened Kronecker-Separable Working-Set L-BFGS-B
"""
import os
for k in ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"]:
    os.environ[k] = "1"

import time
import numpy as np
from scipy.linalg import cho_factor, cho_solve, solve_triangular, eigh
from scipy.optimize import minimize

def generate_instance(seed, N=200, K=25, M=64, L=30, eta_nf=0.5, L_n=8, kappa_db=-5.0, snr_db=5.0, fc=3e9, R_cell=500.0):
    """Reproduces Vorobyov26 Section II & Table I mixed NF/FF Rician channel model."""
    rng = np.random.default_rng(seed)
    c0 = 3e8
    lam = c0 / fc
    d_ant = lam / 2.0
    D_ap = (M - 1) * d_ant
    r_rnf = max(0.62 * np.sqrt(D_ap**3 / lam), 5.0)
    z_ray = 2.0 * D_ap**2 / lam
    R_max = max(R_cell, z_ray * 1.5)
    um_y = (np.arange(M) - (M - 1) / 2.0) * d_ant  # (M,)

    def steering(r, theta):
        # Eq. (8)-(9)
        dm = np.sqrt(r**2 + um_y**2 - 2.0 * r * um_y * np.sin(theta))
        return np.exp(-1j * (2.0 * np.pi / lam) * (dm - r)) / np.sqrt(M)

    # QPSK unit-norm pilots (Eq. 55)
    S = ((2 * rng.integers(0, 2, (L, N)) - 1) + 1j * (2 * rng.integers(0, 2, (L, N)) - 1)) / np.sqrt(2.0 * L)

    N_nf = int(round(eta_nf * N))
    N_ff = N - N_nf
    nf_idx = np.arange(N_nf)
    ff_idx = np.arange(N_nf, N)

    kappa = 10.0 ** (kappa_db / 10.0)
    rho_n = np.ones(N)  # uniform nominal received power (Sec V-A)

    h_bar = np.zeros((M, N), dtype=np.complex128)
    g_ff = np.zeros(N_ff, dtype=np.float64)
    U_list = []   # weighted eigenvectors U_n Lambda_n^{1/2} of shape (M, r_n)
    tr_R = np.zeros(N, dtype=np.float64)

    # NF devices
    for i in range(N_nf):
        r = np.sqrt(rng.uniform(r_rnf**2, z_ray**2))
        th = rng.uniform(0.0, np.pi)
        phi = rng.uniform(0.0, 2.0 * np.pi)
        h_bar[:, i] = np.sqrt(kappa / (kappa + 1.0) * rho_n[i] * M) * np.exp(1j * phi) * steering(r, th)
        # Scatterers in NF annulus -> R_n = sum_{l=1}^{L_n} sig_l^2 b(r_l, th_l) b^H
        B_sc = np.zeros((M, L_n), dtype=np.complex128)
        w_sc = rng.exponential(1.0, size=L_n)
        w_sc = w_sc / np.sum(w_sc) * (rho_n[i] * M / (kappa + 1.0))
        for l in range(L_n):
            rl = np.sqrt(rng.uniform(r_rnf**2, z_ray**2))
            tl = rng.uniform(0.0, np.pi)
            B_sc[:, l] = np.sqrt(w_sc[l]) * steering(rl, tl)
        # Thin SVD of B_sc gives exact U_n Lambda_n^{1/2} (rank <= min(M, L_n))
        u_s, s_s, _ = np.linalg.svd(B_sc, full_matrices=False)
        keep = s_s > 1e-10 * s_s[0]
        U_w = u_s[:, keep] * s_s[keep][None, :]
        U_list.append(U_w)
        tr_R[i] = float(np.sum(s_s[keep]**2))

    # FF devices
    for j in range(N_ff):
        idx = N_nf + j
        r = np.sqrt(rng.uniform(z_ray**2, R_max**2))
        th = rng.uniform(0.0, np.pi)
        phi = rng.uniform(0.0, 2.0 * np.pi)
        h_bar[:, idx] = np.sqrt(kappa / (kappa + 1.0) * rho_n[idx] * M) * np.exp(1j * phi) * steering(r, th)
        g_ff[j] = rho_n[idx] / (kappa + 1.0)
        tr_R[idx] = g_ff[j] * M

    # Active set and received signal Y = sum_{n in K} s_n h_n^T + W
    act_true = np.sort(rng.choice(N, size=K, replace=False))
    alpha_true = np.zeros(N, dtype=np.float64)
    alpha_true[act_true] = 1.0
    Y_clean = np.zeros((L, M), dtype=np.complex128)
    for n in act_true:
        if n < N_nf:
            U_w = U_list[n]
            z = (rng.standard_normal(U_w.shape[1]) + 1j * rng.standard_normal(U_w.shape[1])) / np.sqrt(2.0)
            hn = h_bar[:, n] + U_w @ z
        else:
            g = g_ff[n - N_nf]
            hn = h_bar[:, n] + np.sqrt(g / 2.0) * (rng.standard_normal(M) + 1j * rng.standard_normal(M))
        Y_clean += np.outer(S[:, n], hn)

    sig_pow = float(np.sum(np.abs(Y_clean)**2))
    sigma2 = sig_pow / (L * M * (10.0 ** (snr_db / 10.0)))
    W_noise = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((L, M)) + 1j * rng.standard_normal((L, M)))
    Y = Y_clean + W_noise

    # Concatenate NF factor matrices and precompute static spatial Gram G_U and tr(R_i R_j)
    # Note: Vorobyov26 Section IV-C explicitly defines offline/online split for device statistics!
    ranks = np.array([U.shape[1] for U in U_list], dtype=np.int64)
    offsets = np.zeros(N_nf + 1, dtype=np.int64)
    offsets[1:] = np.cumsum(ranks)
    U_all = np.hstack(U_list) if N_nf > 0 else np.zeros((M, 0), dtype=np.complex128)  # (M, r_pool)
    # Static spatial Gram G_U = U_all^H U_all (r_pool x r_pool) and block Frobenius norms tr(R_i R_j)
    G_U = U_all.conj().T @ U_all
    # tr(R_i R_j) = ||U_i^H U_j||_F^2  (N_nf x N_nf real symmetric!)
    G_U_abs2 = G_U.real**2 + G_U.imag**2
    dev_of_col = np.repeat(np.arange(N_nf), ranks)
    # Sum G_U_abs2 by device blocks cleanly
    T_RR = np.zeros((N_nf, N_nf), dtype=np.float64)
    if N_nf > 0:
        tmp = np.add.reduceat(G_U_abs2, offsets[:-1], axis=0)
        T_RR = np.add.reduceat(tmp, offsets[:-1], axis=1)

    return dict(
        N=N, K=K, M=M, L=L, N_nf=N_nf, N_ff=N_ff, S=S, h_bar=h_bar, g_ff=g_ff,
        U_list=U_list, U_all=U_all, ranks=ranks, offsets=offsets, dev_of_col=dev_of_col,
        G_U=G_U, T_RR=T_RR, tr_R=tr_R, Y=Y, sigma2=sigma2, act_true=act_true
    )

# ----------------------------------------------------------------------------
# Exact Zero-LM Kronecker-Separable Core Engine (supports arbitrary active set!)
# ----------------------------------------------------------------------------
class ZeroLMKroneckerEngine:
    def __init__(self, inst):
        self.inst = inst
        self.N = inst["N"]; self.M = inst["M"]; self.L = inst["L"]
        self.N_nf = inst["N_nf"]; self.N_ff = inst["N_ff"]
        self.S = inst["S"]              # (L, N)
        self.S_nf = self.S[:, :self.N_nf]
        self.S_ff = self.S[:, self.N_nf:]
        self.h_bar = inst["h_bar"]      # (M, N)
        self.g_ff = inst["g_ff"]        # (N_ff,)
        self.U_all = inst["U_all"]      # (M, r_pool)
        self.ranks = inst["ranks"]
        self.offsets = inst["offsets"]
        self.dev_of_col = inst["dev_of_col"]
        self.G_U = inst["G_U"]          # (r_pool, r_pool)
        self.T_RR = inst["T_RR"]        # (N_nf, N_nf)
        self.tr_R = inst["tr_R"]
        self.Y = inst["Y"]              # (L, M)
        self.sigma2 = inst["sigma2"]

    def _active_nf_cols(self, act_nf):
        if len(act_nf) == 0:
            return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64)
        r_act = self.ranks[act_nf]
        offs = np.zeros(len(act_nf) + 1, dtype=np.int64)
        offs[1:] = np.cumsum(r_act)
        cols = np.concatenate([np.arange(self.offsets[i], self.offsets[i + 1]) for i in act_nf])
        loc_dev = np.repeat(np.arange(len(act_nf)), r_act)
        return cols, offs, loc_dev

    def factor_and_nll(self, gamma):
        """Exact NLL and Woodbury factors using ZERO LM-space arrays!"""
        g_nf = gamma[:self.N_nf]
        g_ff = gamma[self.N_nf:]
        act_nf = np.flatnonzero(g_nf > 1e-15)
        act_ff = np.flatnonzero(g_ff > 1e-15)

        # 1. A_tilde (L x L) Cholesky
        if len(act_ff) > 0:
            w_ff = g_ff[act_ff] * self.g_ff[act_ff]
            S_fa = self.S_ff[:, act_ff]
            A = (S_fa * w_ff[None, :]) @ S_fa.conj().T
            A.flat[::self.L + 1] += self.sigma2
        else:
            A = self.sigma2 * np.eye(self.L, dtype=np.complex128)
        A = 0.5 * (A + A.conj().T)
        L_A = np.linalg.cholesky(A)  # lower triangular A = L_A L_A^H
        logdet_A = 2.0 * float(np.sum(np.log(np.real(np.diag(L_A)))))

        # Residual R_mat = Y - sum_{n} gamma_n s_n h_bar_n^T  (L x M)
        act_all = np.flatnonzero(gamma > 1e-15)
        if len(act_all) > 0:
            R_mat = self.Y - (self.S[:, act_all] * gamma[act_all][None, :]) @ self.h_bar[:, act_all].T
        else:
            R_mat = self.Y.copy()

        # V_bar = A^{-1} R_mat  (L x M) via L_A
        tmp_R = solve_triangular(L_A, R_mat, lower=True)
        V_bar = solve_triangular(L_A.conj().T, tmp_R, lower=False)
        quad_base = float(np.sum(tmp_R.real**2 + tmp_R.imag**2))

        if len(act_nf) == 0:
            nll = self.M * logdet_A + quad_base
            return nll, dict(act_nf=act_nf, L_A=L_A, V=V_bar, cols=np.empty(0, dtype=np.int64),
                             offs=np.zeros(1, dtype=np.int64), loc_dev=np.empty(0, dtype=np.int64),
                             L_W=None, W_inv=None, sqrt_g_col=None, G_SA_S=None, lam_max_W=1.0, lam_min_W=1.0)

        cols, offs, loc_dev = self._active_nf_cols(act_nf)
        r_act = len(cols)
        sqrt_g = np.sqrt(g_nf[act_nf])
        sqrt_g_col = sqrt_g[loc_dev]  # (r_act,)

        # 2. Form W = I + D_w (G_S_AA_blk * G_U_AA) D_w  WITHOUT LM!
        # L_A^{-1} S_act  (L x s_act)
        S_act = self.S_nf[:, act_nf]
        Z_S_act = solve_triangular(L_A, S_act, lower=True)  # (L, s_act)
        G_S_AA = Z_S_act.conj().T @ Z_S_act                 # (s_act, s_act)
        G_U_AA = self.G_U[np.ix_(cols, cols)]               # (r_act, r_act)
        W_mat = G_U_AA * (G_S_AA[np.ix_(loc_dev, loc_dev)] * (sqrt_g_col[:, None] * sqrt_g_col[None, :]))
        W_mat.flat[::r_act + 1] += 1.0
        W_mat = 0.5 * (W_mat + W_mat.conj().T)
        L_W = np.linalg.cholesky(W_mat)
        logdet_W = 2.0 * float(np.sum(np.log(np.real(np.diag(L_W)))))

        # 3. b_v = B_act^H V_bar  (r_act,) WITHOUT LM!
        # [B_act^H V_bar]_{(i,k)} = sqrt(g_i) u_{i,k}^H (V_bar^T s_i^*)
        # Let VtS = V_bar^T @ S_act^* = (S_act^H V_bar)^T -> shape (M, s_act)
        # Wait: B_act column is (u_{i,k} kron s_i), vec(V_bar) is column-major? Check!
        # Wait: vec(s_i h_i^T) in column-major is h_i kron s_i!
        # So (u_{i,k} kron s_i)^H vec(V_bar) = sum_{m,l} u_{i,k,m}^* s_{i,l}^* V_bar_{l,m} = u_{i,k}^H (V_bar^T s_i^*) = (s_i^H V_bar) u_{i,k}^*!
        # Careful: s_i^H V_bar is (1, M); dot with conj(u_{i,k}) gives sum_m (s_i^H V_bar)_m u_{i,k,m}^*!
        ShV = S_act.conj().T @ V_bar            # (s_act, M)
        U_act = self.U_all[:, cols]             # (M, r_act)
        # For each col c belonging to local dev d = loc_dev[c]: sum_m ShV[d, m] * conj(U_act[m, c])
        b_v = sqrt_g_col * np.sum(ShV[loc_dev, :] * U_act.conj().T, axis=1)  # (r_act,)

        z_w = solve_triangular(L_W, b_v, lower=True)
        quad_corr = float(np.sum(z_w.real**2 + z_w.imag**2))
        nll = self.M * logdet_A + logdet_W + (quad_base - quad_corr)

        # Dual residual V = V_bar - A^{-1} S_act (sum_k ...)
        w_sol = solve_triangular(L_W.conj().T, z_w, lower=False)  # (r_act,)
        # Correction in L x M: sum_{i in act_nf} (A^{-1} s_i) (sum_k sqrt(g_i) w_{i,k} u_{i,k})^T
        # Form M x s_act matrix U_w[:, d] = sum_{c in d} (sqrt_g_col[c] * w_sol[c]) U_act[:, c]
        Uw_cols = U_act * (sqrt_g_col * w_sol)[None, :]           # (M, r_act)
        Uw_dev = np.add.reduceat(Uw_cols, offs[:-1], axis=1)      # (M, s_act)
        Ainv_S_act = solve_triangular(L_A.conj().T, Z_S_act, lower=False)  # (L, s_act)
        V = V_bar - Ainv_S_act @ Uw_dev.T

        return nll, dict(
            act_nf=act_nf, L_A=L_A, V=V, cols=cols, offs=offs, loc_dev=loc_dev,
            L_W=L_W, W_mat=W_mat, Z_S_act=Z_S_act, sqrt_g_col=sqrt_g_col, sqrt_g=sqrt_g
        )

    def full_or_subset_grad(self, gamma, state, eval_nf_subset=None, use_screening=False):
        """Exact gradient on all N devices (or eval_nf_subset for working set), with optional exact dual-bound screening."""
        L_A = state["L_A"]; V = state["V"]; act_nf = state["act_nf"]
        cols = state["cols"]; offs = state["offs"]; loc_dev = state["loc_dev"]
        L_W = state["L_W"]

        # Data terms (exact for ALL N devices in O(L M N) -> just 1 GEMM ShV = S^H V!)
        # q_n = V^H s_n = (S^H V)^H[:, n]; wait: v^H m_n = (h_bar_n kron s_n)^H vec(V)?
        # In Vorobyov26 Eq. (39): m_n = h_bar_n kron s_n, v^H m_n = sum_{m,l} V_{l,m}^* h_bar_{m,n} s_{l,n} = (V^H s_n)^T h_bar_n
        # Let ShV_all = S^H V -> (N, M). Then v^H m_n = sum_m conj(ShV_all[n, m]) * h_bar[m, n]? Wait:
        # vec(V)^H (h_bar kron s) = sum_{m,l} V_{l,m}^* h_bar_m s_l = sum_m (s^T V^*)_m h_bar_m = conj(sum_m (s^H V)_m h_bar_m^*)!
        # Let's match exact sign: Re(v^H m_n) = Re(sum_m (S^H V)_{n,m} * h_bar_{m,n}^*)!
        # Check: (S^H V)_{n,m} = sum_l s_{l,n}^* V_{l,m}, times h_bar_{m,n}^* -> conjugate of sum V_{l,m}^* s_{l,n} h_bar_{m,n} = m_n^H v -> SAME Re!
        ShV_all = self.S.conj().T @ V                           # (N, M)
        lin_term = 2.0 * np.sum(ShV_all.real * self.h_bar.T.real + ShV_all.imag * self.h_bar.T.imag, axis=1)

        # Quadratic data term v^H C_n v = q_n^H R_n^T q_n = || U_n^H (S^H V)_n^T ||^2!
        # Check: (u kron s)^H vec(V) = sum_{m,l} u_m^* s_l^* V_{l,m} = (s^H V) u^*
        # Its |.|^2 = | (s^H V) u^* |^2 = | u^H (s^H V)^T |^2!
        quad_data = np.zeros(self.N, dtype=np.float64)
        # FF: g_n ||(S^H V)_n||_2^2
        ShV_ff = ShV_all[self.N_nf:]
        quad_data[self.N_nf:] = self.g_ff * np.sum(ShV_ff.real**2 + ShV_ff.imag**2, axis=1)
        # NF: for each n < N_nf, || ShV_all[n] @ conj(U_n) ||_2^2
        for n in range(self.N_nf):
            c0, c1 = self.offsets[n], self.offsets[n + 1]
            proj = ShV_all[n] @ self.U_all[:, c0:c1].conj()
            quad_data[n] = float(np.sum(proj.real**2 + proj.imag**2))

        # Base trace term: tr(R_n) * (s_n^H A^{-1} s_n)
        Z_S_all = solve_triangular(L_A, self.S, lower=True)     # (L, N)
        sAs = np.sum(Z_S_all.real**2 + Z_S_all.imag**2, axis=0) # (N,)
        tr_base = self.tr_R * sAs

        if len(act_nf) == 0:
            grad = tr_base - quad_data - lin_term
            return grad, 0, 0

        r_act = len(cols)
        s_act = len(act_nf)
        Z_S_act = state["Z_S_act"]                              # (L, s_act)
        sqrt_g_col = state["sqrt_g_col"]
        G_SA_all = Z_S_act.conj().T @ Z_S_all                   # (s_act, N)

        # Compute W^{-1} (r_act x r_act) ONCE via L_W!
        L_W_inv = solve_triangular(L_W, np.eye(r_act, dtype=np.complex128), lower=True)
        W_inv = L_W_inv.conj().T @ L_W_inv                      # (r_act, r_act)

        # 1. ALL N_ff Far-Field trace corrections in O(r_act^2 + s_act^2 * N_ff) — ZERO M!
        # K_{i, j} = sqrt(g_i g_j) tr( [W^{-1}]_{i,j} [G_U]_{j,i} ) = sum_{c in i, d in j} (D_w W^{-1} D_w)_{c,d} (G_U)_{d,c}
        QW = W_inv * (sqrt_g_col[:, None] * sqrt_g_col[None, :])
        G_U_AA = self.G_U[np.ix_(cols, cols)]
        elem = QW * G_U_AA.T                                    # (r_act, r_act)
        tmp_K = np.add.reduceat(elem, offs[:-1], axis=0)
        K_ff = np.add.reduceat(tmp_K, offs[:-1], axis=1)        # (s_act, s_act)
        G_SA_ff = G_SA_all[:, self.N_nf:]                       # (s_act, N_ff)
        # tr(Q_n^H W^{-1} Q_n) = g_ff[n] * Re( g_SA_n^H K_ff g_SA_n )
        # Check conjugate orientation: Q_n row (i,k) has (s_i^H A^{-1} s_n) = G_SA_all[i, n].
        # Q_n^H W^{-1} Q_n = sum_{i,j} G_SA[i,n]^* [QW]_{i,j} G_SA[j,n] [G_U]_{i,j}?
        # Wait: Q_n = B_act^H (I kron A^{-1}) (I kron s_n) => [Q_n]_{(i,k), m} = sqrt(g_i) u_{i,k,m}^* (s_i^H A^{-1} s_n)
        # So [Q_n Q_n^H]_{(j,l), (i,k)} = sqrt(g_j g_i) (s_j^H A^{-1} s_n)(s_n^H A^{-1} s_i) (u_{j,l}^T u_{i,k}^*)
        #                               = sqrt(g_j g_i) G_SA[j,n] G_SA[i,n]^* (u_{i,k}^H u_{j,l})!
        # Wait: (u_{j,l}^T u_{i,k}^*) = sum_m u_{j,l,m} u_{i,k,m}^* = u_{i,k}^H u_{j,l} = [G_U]_{(i,k),(j,l)}!
        # And tr(Q_n^H W^{-1} Q_n) = tr(W^{-1} Q_n Q_n^H) = sum_{i,j} [W^{-1}]_{i,j} [Q_n Q_n^H]_{j,i}
        #   = sum_{i,j} G_SA[i,n]^* G_SA[j,n] * [QW]_{i,j} [G_U]_{i,j} (Wait: check transpose carefully!)
        # Actually [Q_n]_{(i,k), :} = sqrt(g_i) G_SA[i,n] u_{i,k}^H  =>  (Q_n Q_n^H)_{(i,k),(j,l)} = sqrt(g_i g_j) G_SA[i,n] G_SA[j,n]^* (u_{i,k}^H u_{j,l})
        # => tr(W^{-1} Q_n Q_n^H) = sum_{(i,k),(j,l)} [W^{-1}]_{(j,l),(i,k)} [Q_n Q_n^H]_{(i,k),(j,l)}
        #   = sum_{i,j} G_SA[i,n] G_SA[j,n]^* * [QW]_{(j,l),(i,k)} [G_U]_{(i,k),(j,l)}
        #   = sum_{i,j} G_SA[j,n]^* ( [QW^T * G_U]_{j,i} ) G_SA[i,n]!
        # Since W_inv and G_U are Hermitian: QW^T = QW^*, so [QW^* * G_U] = (QW * G_U^*)^* = K_ff^H -> same Hermitian form!
        elem_exact = QW * G_U_AA.T
        K_ff = np.add.reduceat(np.add.reduceat(elem_exact, offs[:-1], axis=0), offs[:-1], axis=1)
        KG = K_ff @ G_SA_ff                                     # (s_act, N_ff)
        tr_corr_ff = self.g_ff * np.real(np.sum(G_SA_ff.conj() * KG, axis=0))

        grad = np.zeros(self.N, dtype=np.float64)
        grad[self.N_nf:] = (tr_base[self.N_nf:] - tr_corr_ff) - quad_data[self.N_nf:] - lin_term[self.N_nf:]

        # 2. Near-Field traces (either full, working subset, or Exact Dual-Bound Safe KKT Screened!)
        if eval_nf_subset is not None:
            to_eval = eval_nf_subset
            n_screened = self.N_nf - len(to_eval)
        elif use_screening:
            # Exact Dual-Bound Safe KKT Certificate (Theorem 2)!
            # Bound 1 (Loewner spectral bound): tr(Sigma^{-1} C_n) >= tr_base[n] / lam_max(W)
            # Estimate upper bound on lam_max(W) rigorously via ||W||_inf or Gershgorin / exact power+residual!
            # Even better: W_mat is Hermitian PD of size r_act; exact Gershgorin / 1-line norm or cheap eigvalsh?
            # Wait: we ALREADY have L_W_inv (so ||W^{-1}||_2 <= ||L_W_inv||_F, and exact lam_min(W) >= 1.0 ALWAYS!!).
            # Bound 2 (Cauchy-Schwarz static tr(R_i R_n) bound, 100% rigorous since W >= I => W^{-1} <= I!):
            #   tr_corr_nf[n] <= sum_{i in act_nf} gamma_i |G_SA[i, n]|^2 tr(R_i R_n)
            # Notice Bound 2 needs ZERO eigenvalues (100% rigorous via W >= I!) and costs ONE (s_act x N_nf) matvec!
            G_SA_nf = G_SA_all[:, :self.N_nf]                   # (s_act, N_nf)
            g_nf_act = gamma[act_nf]
            abs2_GSA = G_SA_nf.real**2 + G_SA_nf.imag**2        # (s_act, N_nf)
            ub_corr_b2 = np.sum((g_nf_act[:, None] * abs2_GSA) * self.T_RR[act_nf, :], axis=0)  # (N_nf,)
            # Also Bound 1 using rigorous Gershgorin upper bound on lam_max(W): lam_max(W) <= max_row_sum(|W|)
            lam_max_ub = float(np.max(np.sum(np.abs(state["W_mat"]), axis=1)))
            lb_tr = np.maximum(tr_base[:self.N_nf] / lam_max_ub, tr_base[:self.N_nf] - ub_corr_b2)
            lb_grad = lb_tr - quad_data[:self.N_nf] - lin_term[:self.N_nf]
            # Any inactive NF device (gamma_n == 0) with lb_grad >= -1e-12 is 100% CERTIFIED KKT-optimal!
            is_active_nf = (gamma[:self.N_nf] > 1e-15)
            need_exact = is_active_nf | (lb_grad < 0.0)
            to_eval = np.flatnonzero(need_exact)
            n_screened = int(self.N_nf - len(to_eval))
            # For certified screened inactive devices, set grad = lb_grad >= 0 (guaranteed valid KKT projection!)
            grad[:self.N_nf] = lb_grad
        else:
            to_eval = np.arange(self.N_nf)
            n_screened = 0

        if len(to_eval) > 0:
            # Batch-evaluate exact NF traces for to_eval using BLAS-3!
            # P_cols = [P_n for n in to_eval] of shape (r_act, sum r_n)
            eval_cols = np.concatenate([np.arange(self.offsets[n], self.offsets[n + 1]) for n in to_eval])
            eval_r = self.ranks[to_eval]
            eval_offs = np.zeros(len(to_eval) + 1, dtype=np.int64)
            eval_offs[1:] = np.cumsum(eval_r)
            eval_dev = np.repeat(to_eval, eval_r)
            # P_{c_act, c_eval} = sqrt_g_col[c_act] * G_SA_all[loc_dev[c_act], eval_dev[c_eval]] * G_U[cols[c_act], eval_cols[c_eval]]
            G_U_sub = self.G_U[np.ix_(cols, eval_cols)]         # (r_act, r_eval)
            G_S_sub = G_SA_all[np.ix_(loc_dev, eval_dev)]       # (r_act, r_eval)
            P_mat = (sqrt_g_col[:, None] * G_S_sub) * G_U_sub
            Z_P = L_W_inv @ P_mat                               # Single BLAS-3 GEMM! (r_act, r_eval)
            col_n2 = np.sum(Z_P.real**2 + Z_P.imag**2, axis=0)
            tr_corr_eval = np.add.reduceat(col_n2, eval_offs[:-1])
            grad[to_eval] = (tr_base[to_eval] - tr_corr_eval) - quad_data[to_eval] - lin_term[to_eval]

        return grad, n_screened, len(to_eval)

# ----------------------------------------------------------------------------
# Published Baseline: Vorobyov26 Exact Kronecker-Woodbury MM-PGD (Eqs. 42-50)
# ----------------------------------------------------------------------------
def run_vorobyov26_pub_mmpgd(inst, T_max=25, L0=1.0, c_bt=2.0, lm_space=True):
    """Exact reproduction of Vorobyov26 Algorithm 1 with Kronecker-Woodbury (Eqs. 42-50).
    lm_space=True reproduces Vorobyov26's LM-space B_gamma & Q_n implementation;
    lm_space=False is Steelman-1 (Zero-LM Kronecker-Separable MM-PGD).
    """
    t0 = time.perf_counter()
    N = inst["N"]; M = inst["M"]; L = inst["L"]; K = inst["K"]
    N_nf = inst["N_nf"]; N_ff = inst["N_ff"]
    S = inst["S"]; h_bar = inst["h_bar"]; g_ff = inst["g_ff"]; U_all = inst["U_all"]
    offsets = inst["offsets"]; ranks = inst["ranks"]; Y = inst["Y"]; sigma2 = inst["sigma2"]

    gamma = np.full(N, K / float(N), dtype=np.float64)
    eng = ZeroLMKroneckerEngine(inst)

    def eval_lm_space(g_vec, need_grad=True):
        """Faithful LM-space Eqs. (42)-(50) from Vorobyov26."""
        g_nf = g_vec[:N_nf]; g_ff_v = g_vec[N_nf:]
        act_nf = np.flatnonzero(g_nf > 1e-15)
        act_ff = np.flatnonzero(g_ff_v > 1e-15)
        if len(act_ff) > 0:
            w_ff = g_ff_v[act_ff] * g_ff[act_ff]
            S_fa = S[:, N_nf + act_ff]
            A = (S_fa * w_ff[None, :]) @ S_fa.conj().T
            A.flat[::L + 1] += sigma2
        else:
            A = sigma2 * np.eye(L, dtype=np.complex128)
        A = 0.5 * (A + A.conj().T)
        L_A = np.linalg.cholesky(A)
        logdet_A = 2.0 * float(np.sum(np.log(np.real(np.diag(L_A)))))

        R_mat = Y - (S * g_vec[None, :]) @ h_bar.T
        tmp_R = solve_triangular(L_A, R_mat, lower=True)
        V_bar = solve_triangular(L_A.conj().T, tmp_R, lower=False)
        quad_base = float(np.sum(tmp_R.real**2 + tmp_R.imag**2))

        cols, offs, loc_dev = eng._active_nf_cols(act_nf)
        r_act = len(cols)
        if r_act == 0:
            nll = M * logdet_A + quad_base
            if not need_grad: return nll, None
            grad, _, _ = eng.full_or_subset_grad(g_vec, dict(L_A=L_A, V=V_bar, act_nf=act_nf, cols=cols, offs=offs, loc_dev=loc_dev, L_W=None))
            return nll, grad

        # Assemble B_tilde (L*M, r_act) and Ainv_B = (I kron A^{-1}) B_tilde as in Vorobyov26 Eq. (44)-(45)
        sqrt_g_col = np.sqrt(g_nf[act_nf])[loc_dev]
        S_act = S[:, act_nf]
        Ainv_S_act = cho_solve((L_A, True), S_act)
        # B_tilde in (M, L, r_act) -> reshape (LM, r_act)
        U_act = U_all[:, cols] * sqrt_g_col[None, :]
        B_tilde = (U_act[:, None, :] * S_act[None, :, loc_dev]).reshape(L * M, r_act)
        Ainv_B = (U_act[:, None, :] * Ainv_S_act[None, :, loc_dev]).reshape(L * M, r_act)
        W_mat = B_tilde.conj().T @ Ainv_B
        W_mat.flat[::r_act + 1] += 1.0
        W_mat = 0.5 * (W_mat + W_mat.conj().T)
        L_W = np.linalg.cholesky(W_mat)
        logdet_W = 2.0 * float(np.sum(np.log(np.real(np.diag(L_W)))))

        v_bar_vec = V_bar.T.reshape(L * M)  # column-major vec(V_bar) matches (u kron s)
        b_v = B_tilde.conj().T @ v_bar_vec
        z_w = solve_triangular(L_W, b_v, lower=True)
        nll = M * logdet_A + logdet_W + (quad_base - float(np.sum(z_w.real**2 + z_w.imag**2)))
        if not need_grad:
            return nll, None

        w_sol = solve_triangular(L_W.conj().T, z_w, lower=False)
        v_vec = v_bar_vec - Ainv_B @ w_sol
        V = v_vec.reshape(M, L).T

        # Gradient via Vorobyov26 Eqs. (47)-(50)
        ShV_all = S.conj().T @ V
        lin_term = 2.0 * np.sum(ShV_all.real * h_bar.T.real + ShV_all.imag * h_bar.T.imag, axis=1)
        quad_data = np.zeros(N)
        quad_data[N_nf:] = g_ff * np.sum(ShV_all[N_nf:].real**2 + ShV_all[N_nf:].imag**2, axis=1)
        for n in range(N_nf):
            c0, c1 = offsets[n], offsets[n + 1]
            proj = ShV_all[n] @ U_all[:, c0:c1].conj()
            quad_data[n] = float(np.sum(proj.real**2 + proj.imag**2))

        Z_S_all = solve_triangular(L_A, S, lower=True)
        sAs = np.sum(Z_S_all.real**2 + Z_S_all.imag**2, axis=0)
        tr_base = inst["tr_R"] * sAs

        # Eq. (47)-(48): Q_n (r_act, M) for FF devices
        Ainv_B_mlr = Ainv_B.reshape(M, L, r_act)
        tr_corr = np.zeros(N)
        for j in range(N_ff):
            n = N_nf + j
            # Q_n = B_tilde^H (I kron A^{-1}) (I kron s_n) = (Ainv_B^H (I kron s_n)) -> shape (r_act, M)
            Qn = np.einsum("mlr,l->rm", Ainv_B_mlr.conj(), S[:, n])
            ZQ = solve_triangular(L_W, Qn, lower=True)
            tr_corr[n] = g_ff[j] * float(np.sum(ZQ.real**2 + ZQ.imag**2))
        # Eq. (49)-(50): p_{n,k} = Ainv_B^H b_{n,k} for NF devices
        for n in range(N_nf):
            c0, c1 = offsets[n], offsets[n + 1]
            Un = U_all[:, c0:c1]
            Bn = (Un[:, None, :] * S[None, :, n:n+1]).reshape(L * M, c1 - c0)
            Pn = Ainv_B.conj().T @ Bn
            ZP = solve_triangular(L_W, Pn, lower=True)
            tr_corr[n] = float(np.sum(ZP.real**2 + ZP.imag**2))

        grad = (tr_base - tr_corr) - quad_data - lin_term
        return nll, grad

    Lt = L0
    if lm_space:
        nll, grad = eval_lm_space(gamma, need_grad=True)
    else:
        nll, st = eng.factor_and_nll(gamma)
        grad, _, _ = eng.full_or_subset_grad(gamma, st, use_screening=False)

    for it in range(T_max):
        while True:
            g_cand = np.clip(gamma - grad / Lt, 0.0, 1.0)
            d = g_cand - gamma
            if lm_space:
                nll_c, _ = eval_lm_space(g_cand, need_grad=False)
            else:
                nll_c, st_c = eng.factor_and_nll(g_cand)
            q_val = nll + float(np.dot(grad, d)) + 0.5 * Lt * float(np.dot(d, d))
            if nll_c <= q_val + 1e-10 * abs(nll) or Lt > 1e12:
                gamma = g_cand
                nll = nll_c
                if lm_space:
                    nll, grad = eval_lm_space(gamma, need_grad=True)
                else:
                    grad, _, _ = eng.full_or_subset_grad(gamma, st_c, use_screening=False)
                break
            Lt *= c_bt
    dt = time.perf_counter() - t0
    kkt = float(np.linalg.norm(np.clip(gamma - grad, 0.0, 1.0) - gamma))
    return gamma, nll, kkt, dt

# ----------------------------------------------------------------------------
# Steelman-2: Zero-LM Full-Vector L-BFGS-B (no working set, no screening)
# ----------------------------------------------------------------------------
def run_full_lbfgsb(inst, maxiter=50, gtol=1e-4):
    t0 = time.perf_counter()
    eng = ZeroLMKroneckerEngine(inst)
    N = inst["N"]
    g0 = np.full(N, inst["K"] / float(N))
    bounds = [(0.0, 1.0)] * N
    def fun(x):
        nll, st = eng.factor_and_nll(x)
        grad, _, _ = eng.full_or_subset_grad(x, st, use_screening=False)
        return nll, grad
    res = minimize(fun, g0, method="L-BFGS-B", jac=True, bounds=bounds,
                   options={"maxiter": maxiter, "ftol": 1e-10, "gtol": gtol})
    dt = time.perf_counter() - t0
    nll, st = eng.factor_and_nll(res.x)
    grad, _, _ = eng.full_or_subset_grad(res.x, st, use_screening=False)
    kkt = float(np.linalg.norm(np.clip(res.x - grad, 0.0, 1.0) - res.x))
    return res.x, nll, kkt, dt, res.nit, res.nfev

# ----------------------------------------------------------------------------
# Ours (and Steelman-3 ablation): Dual-Bound Safe-KKT-Screened Working-Set L-BFGS-B
# ----------------------------------------------------------------------------
def run_screened_working_set_lbfgsb(inst, use_screening=True, kkt_tol=1e-3, max_outer=10, inner_maxiter=25, add_batch=20):
    t0 = time.perf_counter()
    eng = ZeroLMKroneckerEngine(inst)
    N = inst["N"]; N_nf = inst["N_nf"]
    gamma = np.zeros(N, dtype=np.float64)
    total_screened = 0; total_nf_eval = 0; total_inner_fev = 0
    max_r_act = 0

    for outer in range(max_outer):
        nll, st = eng.factor_and_nll(gamma)
        max_r_act = max(max_r_act, len(st["cols"]))
        grad, n_scr, n_ev = eng.full_or_subset_grad(gamma, st, use_screening=use_screening)
        total_screened += n_scr; total_nf_eval += n_ev

        # Check exact KKT projected residual across ALL N devices
        proj_step = np.clip(gamma - grad, 0.0, 1.0) - gamma
        kkt = float(np.linalg.norm(proj_step))
        if kkt <= kkt_tol:
            break

        # Build working set W = {active} U {top violated inactive devices}
        act_set = set(np.flatnonzero(gamma > 1e-12).tolist())
        # Inactive devices with negative gradient (violating KKT)
        inact_viol = np.where((gamma <= 1e-12) & (grad < -1e-6), -grad, 0.0)
        top_add = np.argsort(inact_viol)[::-1]
        top_add = [int(i) for i in top_add[:add_batch] if inact_viol[i] > 0]
        ws = np.array(sorted(act_set.union(top_add)), dtype=np.int64)
        ws_nf = ws[ws < N_nf]

        x0 = gamma[ws].copy()
        bounds = [(0.0, 1.0)] * len(ws)
        def fun_ws(x_ws):
            g_tmp = gamma.copy()
            g_tmp[ws] = x_ws
            nll_w, st_w = eng.factor_and_nll(g_tmp)
            grad_w, _, _ = eng.full_or_subset_grad(g_tmp, st_w, eval_nf_subset=ws_nf, use_screening=False)
            return nll_w, grad_w[ws]

        res = minimize(fun_ws, x0, method="L-BFGS-B", jac=True, bounds=bounds,
                       options={"maxiter": inner_maxiter, "ftol": 1e-10, "gtol": kkt_tol * 0.5})
        total_inner_fev += res.nfev
        gamma[ws] = res.x
        # Prune numerical zeros cleanly
        gamma[gamma < 1e-12] = 0.0

    # Final exact KKT check
    nll, st = eng.factor_and_nll(gamma)
    max_r_act = max(max_r_act, len(st["cols"]))
    grad, n_scr, n_ev = eng.full_or_subset_grad(gamma, st, use_screening=use_screening)
    kkt = float(np.linalg.norm(np.clip(gamma - grad, 0.0, 1.0) - gamma))
    dt = time.perf_counter() - t0
    scr_frac = total_screened / max(total_screened + total_nf_eval, 1)
    return gamma, nll, kkt, dt, dict(outer=outer+1, inner_fev=total_inner_fev, max_r_act=max_r_act, scr_frac=scr_frac)

def pmd_topk(gamma, act_true):
    K = len(act_true)
    pred = np.argsort(gamma)[-K:]
    return 1.0 - len(set(pred.tolist()).intersection(set(act_true.tolist()))) / float(K)

def main():
    # 1. Machine-precision verification: ZeroLM Engine vs Vorobyov26 LM-space & Dense Cholesky
    print("=== 1. Exactness Verification (Small scale: N=40, K=6, M=16, L=12, L_n=4) ===")
    inst_s = generate_instance(42, N=40, K=6, M=16, L=12, eta_nf=0.5, L_n=4)
    eng_s = ZeroLMKroneckerEngine(inst_s)
    rng = np.random.default_rng(7)
    g_test = rng.uniform(0.0, 0.5, size=40)
    g_test[rng.choice(40, size=25, replace=False)] = 0.0
    nll_z, st_z = eng_s.factor_and_nll(g_test)
    grad_z, _, _ = eng_s.full_or_subset_grad(g_test, st_z, use_screening=False)
    grad_scr, n_s, n_e = eng_s.full_or_subset_grad(g_test, st_z, use_screening=True)

    # Dense LM x LM Cholesky ground truth
    LM = inst_s["L"] * inst_s["M"]
    Sigma = inst_s["sigma2"] * np.eye(LM, dtype=np.complex128)
    for n in range(inst_s["N"]):
        sn = inst_s["S"][:, n]
        if n < inst_s["N_nf"]:
            Un = inst_s["U_list"][n]
            Rn = Un @ Un.conj().T
        else:
            Rn = inst_s["g_ff"][n - inst_s["N_nf"]] * np.eye(inst_s["M"], dtype=np.complex128)
        Sigma += g_test[n] * np.kron(Rn, np.outer(sn, sn.conj()))
    R_mat = inst_s["Y"] - (inst_s["S"] * g_test[None, :]) @ inst_s["h_bar"].T
    r_vec = R_mat.T.reshape(LM)
    L_sig = np.linalg.cholesky(Sigma)
    z_sig = solve_triangular(L_sig, r_vec, lower=True)
    nll_dense = 2.0 * float(np.sum(np.log(np.real(np.diag(L_sig))))) + float(np.sum(np.abs(z_sig)**2))
    v_sig = solve_triangular(L_sig.conj().T, z_sig, lower=False)
    Sig_inv = cho_solve((L_sig, True), np.eye(LM, dtype=np.complex128))
    grad_dense = np.zeros(inst_s["N"])
    for n in range(inst_s["N"]):
        sn = inst_s["S"][:, n]
        mn = np.kron(inst_s["h_bar"][:, n], sn)
        if n < inst_s["N_nf"]:
            Un = inst_s["U_list"][n]; Rn = Un @ Un.conj().T
        else:
            Rn = inst_s["g_ff"][n - inst_s["N_nf"]] * np.eye(inst_s["M"], dtype=np.complex128)
        Cn = np.kron(Rn, np.outer(sn, sn.conj()))
        grad_dense[n] = np.real(np.trace(Sig_inv @ Cn) - v_sig.conj() @ (Cn @ v_sig) - 2.0 * (v_sig.conj() @ mn))

    print(f"  |NLL_zeroLM - NLL_dense| / |NLL| = {abs(nll_z - nll_dense)/abs(nll_dense):.3e}")
    print(f"  rel ||grad_zeroLM - grad_dense||  = {np.linalg.norm(grad_z - grad_dense)/np.linalg.norm(grad_dense):.3e}")
    # Check screening soundness: zero false negatives!
    fn_count = int(np.sum((g_test[:inst_s["N_nf"]] == 0) & (grad_scr[:inst_s["N_nf"]] >= 0) & (grad_dense[:inst_s["N_nf"]] < -1e-12)))
    print(f"  Safe KKT Screening: screened={n_s}/{inst_s['N_nf']}, FALSE NEGATIVES={fn_count}")

    # 2. Realistic Table I / Table III Benchmark (1-thread Mac!)
    print("\n=== 2. End-to-End Single-Thread Benchmark (Vorobyov26 Table I & III Settings) ===")
    for cfg in [
        dict(N=200, K=25, M=64, L=30, eta_nf=0.5, L_n=4),
        dict(N=200, K=25, M=64, L=30, eta_nf=0.5, L_n=8),
        dict(N=200, K=25, M=64, L=30, eta_nf=0.5, L_n=16),
        dict(N=500, K=62, M=64, L=30, eta_nf=0.5, L_n=8),
    ]:
        inst = generate_instance(101, **cfg)
        print(f"\n--- Config: {cfg} (LM={cfg['L']*cfg['M']}, r_pool={inst['U_all'].shape[1]}) ---")
        # Ours (Screened Working-Set L-BFGS-B)
        g_o, nll_o, kkt_o, dt_o, info_o = run_screened_working_set_lbfgsb(inst, use_screening=True, kkt_tol=1e-3)
        print(f"  [Ours Screened-WS]   t={dt_o*1000:7.1f}ms | NLL={nll_o:10.3f} | KKT={kkt_o:.2e} | PMD={pmd_topk(g_o, inst['act_true']):.3f} | max_r={info_o['max_r_act']} | scr={100*info_o['scr_frac']:.1f}% | fev={info_o['inner_fev']}")
        # Steelman-3 (Unscreened Working-Set L-BFGS-B)
        g_u, nll_u, kkt_u, dt_u, info_u = run_screened_working_set_lbfgsb(inst, use_screening=False, kkt_tol=1e-3)
        print(f"  [Steel3 Unscr-WS]    t={dt_u*1000:7.1f}ms | NLL={nll_u:10.3f} | KKT={kkt_u:.2e} | PMD={pmd_topk(g_u, inst['act_true']):.3f} | vsOurs={dt_u/dt_o:.2f}x")
        # Steelman-2 (Zero-LM Full-Vector L-BFGS-B)
        g_f, nll_f, kkt_f, dt_f, nit_f, nfev_f = run_full_lbfgsb(inst, maxiter=40, gtol=1e-3)
        print(f"  [Steel2 Full-LBFGS]  t={dt_f*1000:7.1f}ms | NLL={nll_f:10.3f} | KKT={kkt_f:.2e} | PMD={pmd_topk(g_f, inst['act_true']):.3f} | vsOurs={dt_f/dt_o:.2f}x (nfev={nfev_f})")
        # Steelman-1 (Zero-LM MM-PGD, 25 iters as in Vorobyov26 Table II/III)
        g_m1, nll_m1, kkt_m1, dt_m1 = run_vorobyov26_pub_mmpgd(inst, T_max=25, lm_space=False)
        print(f"  [Steel1 0LM-MMPGD]   t={dt_m1*1000:7.1f}ms | NLL={nll_m1:10.3f} | KKT={kkt_m1:.2e} | PMD={pmd_topk(g_m1, inst['act_true']):.3f} | vsOurs={dt_m1/dt_o:.2f}x")
        # Published Vorobyov26 WB+C (only on N=200, L_n<=8 so probe finishes in 15s)
        if cfg["N"] == 200 and cfg["L_n"] <= 8:
            g_p, nll_p, kkt_p, dt_p = run_vorobyov26_pub_mmpgd(inst, T_max=25, lm_space=True)
            print(f"  [Pub Vorobyov26]     t={dt_p*1000:7.1f}ms | NLL={nll_p:10.3f} | KKT={kkt_p:.2e} | PMD={pmd_topk(g_p, inst['act_true']):.3f} | vsOurs={dt_p/dt_o:.2f}x")

if __name__ == "__main__":
    main()
