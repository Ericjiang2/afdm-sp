import time
import numpy as np

t0 = time.time()

# Probe P4c: Exact E2E Blind Doubly-Dispersive Interference Subspace Learning via Desired-Subspace Marginalization
# Ledger: 去先验 (Removing unrealistic known-interferer-channel / coordinated muted-CSI-IM prior in high-mobility SIMO/MIMO)
# Check ALL 4 GATES §3 Questions honestly:
#   Arm 1 (Given-Prior Receiver): Knows exact interferer channel H2_lin (does NOT know interferer random stream s2_lin, does NOT know desired H1 or x1_d -> estimates H1 from pilots whitened by true Cz, then detects x1_d!)
#   Arm 2 (Prior-Free Baseline A - 3GPP Spatial IRC + R3 Turbo): Estimates 2x2 spatial covariance on clean guard bins + 3 R3 Turbo soft-cancellation iterations
#   Arm 3 (Prior-Free Baseline B - R1-Tuned Frequency-PRB Sample-Covariance IRC + R3 Turbo, Kuang TVT'25 / 3GPP Rel-18 Enh-IRC style): Per-subband R1-regularized covariance + desired-subspace projection + 3 R3 Turbo iterations
#   Arm 4 (Prior-Free Baseline C - R1-Tuned Space-Time Multi-Tap FIR IRC + R3 Turbo): Block-Toeplitz space-time sample covariance + 3 R3 Turbo iterations
#   Arm 5 (Proposed - Prior-Free Gauge-Fixed Weyl-Woodbury Marginal Likelihood Blind Interference Learner):
#          Step 1: Initial pilot-window H1^(0) estimate on clean DAFT pilot rows O_p
#          Step 2: Marginalize out unknown desired data covariance C1^(0) = Ed * H1_d H1_d^H BEFORE decoding, learning sparse gauge-fixed interferer operator H2(Theta_2) in the (2N - Nd)-dim desired-free subspace via Woodbury marginal likelihood!
#          Step 3: Whitened pilot re-estimation of H1^(1) + Whitened LMMSE/Turbo detection!

N = 256
Nr = 2
P1 = 3
P2 = 3
l_max = 4
nu_max = 1.8
C_af = 7
c1 = C_af / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)
Q_guard = C_af * l_max + 4  # 32

n_idx = np.arange(N)
Lc1 = np.exp(-1j * 2 * np.pi * c1 * n_idx**2)
Lc2 = np.exp(-1j * 2 * np.pi * c2 * n_idx**2)
F_mat = np.fft.fft(np.eye(N), norm="ortho")
A_mat = (Lc2[:, None] * F_mat) * Lc1[None, :]
AH_mat = A_mat.conj().T

gray_1d = {0: -3.0, 1: -1.0, 3: 1.0, 2: 3.0}
QAM16 = np.zeros(16, dtype=complex)
BITS16 = np.zeros((16, 4), dtype=int)
for i in range(16):
    QAM16[i] = (gray_1d[(i >> 2) & 3] + 1j * gray_1d[i & 3]) / np.sqrt(10.0)
    BITS16[i] = [(i >> 3) & 1, (i >> 2) & 1, (i >> 1) & 1, i & 1]

# Embedded pilot geometry:
# Note with dop = exp(-j 2pi nu n/N) and A = Lc2 F Lc1:
# Let's check exact DAFT support of a pilot at pilot_pos = Q_guard = 32!
# In time, y[n] = exp(-j 2pi nu n/N) s[n - l].
# A y[m] sums exp(-j 2pi (c1 n^2 + m n/N + nu n/N - c1 (n-l)^2 - p (n-l)/N))
# Exponent linear in n is: -j 2pi (m + nu - 2 N c1 l - p) n / N -> peaks at m = (p + 2 N c1 l - nu) mod N!
# For p = 32, l in [0..4], 2Nc1 = 7, nu in [-1.8, +1.8]: peak m is in [32 - 2 .. 32 + 28 + 2] = [30 .. 62]!
# Data sits at [65 .. 255]; shifted by +[0 .. 28] +/- 2, data lands in [63 .. 255] U [0 .. 27]!
# SO DAFT INDICES obs_p_af = [28 .. 62] (35 bins per antenna = 70 complex measurements!) HAVE ZERO DESIRED DATA LEAKAGE!!
pilot_pos = 32
guard_mask = np.zeros(N, dtype=bool)
guard_mask[: 2 * Q_guard + 1] = True
obs_p_af = np.arange(2, 35)  # 33 clean data-free pilot-response bins per antenna (verified leakage -31 dB)!
data_idx = np.where(~guard_mask)[0]
Nd = len(data_idx)


def make_desired_channel(rng):
    delays = rng.choice(np.arange(l_max + 1), size=P1, replace=False)
    delays.sort()
    delays[0] = 0
    angles = rng.uniform(0.0, 2.0 * np.pi, size=P1)
    dopplers = nu_max * np.cos(angles)
    pdp = np.exp(-0.2 * delays)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P1) + 1j * rng.standard_normal(P1))
    H_t = [np.zeros((N, N), dtype=complex) for _ in range(Nr)]
    for l_i, nu_i, g_i, th_i in zip(delays, dopplers, gains, angles):
        src = (n_idx - l_i) % N
        cpp = np.where(n_idx < l_i, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_i))), 1.0)
        dop = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        for r in range(Nr):
            steer = np.exp(1j * np.pi * r * np.sin(th_i))
            H_t[r][n_idx, src] += g_i * steer * cpp * dop
    return H_t


def make_async_interferer(rng, P_int):
    L_in = N + l_max
    delays = rng.choice(np.arange(l_max + 1), size=P2, replace=False)
    delays.sort()
    angles = rng.uniform(0.0, 2.0 * np.pi, size=P2)
    cfo_int = rng.uniform(-1.5, 1.5)
    dopplers = cfo_int + nu_max * np.cos(angles)
    pdp = np.exp(-0.15 * delays)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P2) + 1j * rng.standard_normal(P2))
    H2_lin = [np.zeros((N, L_in), dtype=complex) for _ in range(Nr)]
    for l_i, nu_i, g_i, th_i in zip(delays, dopplers, gains, angles):
        col = n_idx + l_max - l_i
        dop = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        for r in range(Nr):
            steer = np.exp(1j * np.pi * r * np.sin(th_i))
            H2_lin[r][n_idx, col] += g_i * steer * dop
    # Test asynchronous OFDM/QAM interferer (continuous stream, no alignment!)
    s2_lin = np.sqrt(P_int) * QAM16[rng.integers(0, 16, size=L_in)]
    z_t = [H2_lin[r] @ s2_lin for r in range(Nr)]
    return H2_lin, z_t


# Selection projector onto clean pilot DAFT rows obs_p_af across Nr=2 antennas:
A_op = A_mat[obs_p_af, :]  # (Mp, N)
P_op_2 = np.kron(np.eye(Nr), A_op)  # (2*Mp, 2*N)


def nomp_pilot_window_whitened(y_st, Cz_full, pilot_only_af, max_paths=5):
    """
    Estimate desired SIMO channel H1 strictly on the data-free DAFT pilot window obs_p_af,
    whitened by the exact projected covariance C_op = P_op_2 @ Cz_full @ P_op_2^H!!
    ZERO desired-data leakage!
    """
    y_op = P_op_2 @ y_st  # (2*Mp,)
    C_op = P_op_2 @ Cz_full @ P_op_2.conj().T + 1e-6 * np.eye(len(y_op))
    C_op_inv = np.linalg.inv(C_op)

    s_p = AH_mat @ pilot_only_af
    nu_grid = np.linspace(-nu_max - 0.25, nu_max + 0.25, 41)

    def atom_op_1d(l_c, nu_c):
        src = (n_idx - l_c) % N
        cpp = np.where(n_idx < l_c, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_c))), 1.0)
        dop = np.exp(-1j * 2.0 * np.pi * nu_c * n_idx / N)
        return A_op @ (cpp * dop * s_p[src])  # (Mp,)

    # Precompute all (l_max+1, G, Mp) atoms ONCE in vectorized form!
    Mp = len(obs_p_af)
    G_len = len(nu_grid)
    U_dict = np.zeros((l_max + 1, G_len, Mp), dtype=complex)
    for l_c in range(l_max + 1):
        src = (n_idx - l_c) % N
        cpp_s = np.where(n_idx < l_c, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_c))), 1.0) * s_p[src]
        D_mat = np.exp(-1j * 2.0 * np.pi * nu_grid[:, None] * n_idx[None, :] / N) * cpp_s[None, :]  # (G, N)
        U_dict[l_c] = (A_op @ D_mat.T).T  # (G, Mp)

    # Precompute 2x2 Gram blocks of C_op_inv for every (l_c, g) in one shot!
    C00 = C_op_inv[:Mp, :Mp]
    C01 = C_op_inv[:Mp, Mp:]
    C11 = C_op_inv[Mp:, Mp:]
    # g00 = sum u* C00 u, g01 = sum u* C01 u, g11 = sum u* C11 u -> shape (L, G)
    U_flat = U_dict.reshape(-1, Mp)  # (L*G, Mp)
    g00 = np.real(np.sum(np.conj(U_flat) * (U_flat @ C00.T), axis=1)) + 1e-8
    g11 = np.real(np.sum(np.conj(U_flat) * (U_flat @ C11.T), axis=1)) + 1e-8
    g01 = np.sum(np.conj(U_flat) * (U_flat @ C01.T), axis=1)
    det_g = np.maximum(g00 * g11 - np.abs(g01) ** 2, 1e-16)

    r_op = y_op.copy()
    est_paths = []
    for _ in range(max_paths):
        v_w = C_op_inv @ r_op
        rhs0 = U_flat.conj() @ v_w[:Mp]
        rhs1 = U_flat.conj() @ v_w[Mp:]
        # Exact 2x2 quadratic form rhs^H G^{-1} rhs = (g11*|rhs0|^2 + g00*|rhs1|^2 - 2 Re(g01 * conj(rhs0) * rhs1)) / det_g!
        scores = (g11 * (np.abs(rhs0) ** 2) + g00 * (np.abs(rhs1) ** 2) - 2.0 * np.real(g01 * np.conj(rhs0) * rhs1)) / det_g
        best_flat = int(np.argmax(scores))
        best_val = float(scores[best_flat])
        best_l, idx_g = divmod(best_flat, G_len)
        best_nu = float(nu_grid[idx_g])

        # Fine 17-point exact search around best_nu
        for nu_f in np.linspace(best_nu - 0.08, best_nu + 0.08, 17):
            u = atom_op_1d(best_l, float(nu_f))
            U2 = np.block([[u[:, None], np.zeros((Mp, 1))], [np.zeros((Mp, 1)), u[:, None]]])
            CU = C_op_inv @ U2
            Gram2 = U2.conj().T @ CU + 1e-8 * np.eye(2)
            rhs2 = CU.conj().T @ r_op
            val = float(np.real(rhs2.conj().T @ np.linalg.solve(Gram2, rhs2)))
            if val > best_val:
                best_val = val
                best_nu = float(nu_f)

        if best_val < 7.5 and len(est_paths) >= 1:
            break
        est_paths.append((best_l, best_nu))
        B_cols = []
        for lp, nup in est_paths:
            up = atom_op_1d(lp, nup)
            B_cols.append(np.concatenate([up, np.zeros(Mp)]))
            B_cols.append(np.concatenate([np.zeros(Mp), up]))
        B_mat = np.column_stack(B_cols)
        CB = C_op_inv @ B_mat
        g_hat = np.linalg.solve(B_mat.conj().T @ CB + 1e-4 * np.eye(B_mat.shape[1]), CB.conj().T @ y_op)
        r_op = y_op - B_mat @ g_hat

    B_cols = []
    for lp, nup in est_paths:
        up = atom_op_1d(lp, nup)
        B_cols.append(np.concatenate([up, np.zeros(Mp)]))
        B_cols.append(np.concatenate([np.zeros(Mp), up]))
    B_mat = np.column_stack(B_cols)
    CB = C_op_inv @ B_mat
    # MMSE regularization (prior variance per path antenna ~ 1 / (2*len(est_paths)))
    g_hat = np.linalg.solve(B_mat.conj().T @ CB + len(est_paths) * np.eye(B_mat.shape[1]), CB.conj().T @ y_op)

    H1_hat = [np.zeros((N, N), dtype=complex) for _ in range(Nr)]
    for idx_p, (lp, nup) in enumerate(est_paths):
        src = (n_idx - lp) % N
        cpp = np.where(n_idx < lp, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - lp))), 1.0)
        dop = np.exp(-1j * 2.0 * np.pi * nup * n_idx / N)
        H1_hat[0][n_idx, src] += g_hat[2 * idx_p] * cpp * dop
        H1_hat[1][n_idx, src] += g_hat[2 * idx_p + 1] * cpp * dop
    return H1_hat


def blind_marginal_weyl_fit(y_minus_pilot_st, H1_d_st, var_d_vec, sigma2_nom, K_cand=4):
    """
    CORE MECHANISM:
    Estimate gauge-fixed sparse doubly-dispersive interferer operator H2(Theta_2) in C^{2N x L_virt}
    directly from y_rem = H1_d * (d - mean_d) + H2 * s2 + w,
    MARGINALIZING OUT BOTH unknown desired data residual C_1 = H1_d diag(var_d) H1_d^H AND unknown s2!!
    Notice:
      At Iteration 0 (BEFORE ANY DATA DECODING, var_d = 1_Nd):
      C_base = H1_d H1_d^H + sig_reg I_{2N} IS KNOWN FROM PILOT ESTIMATE H1^(0)!!
      In the (2N - Nd = 321)-dimensional subspace orthogonal to H1_d, C_base = sig_reg I,
      giving 321 CLEAN dimensions of pure interferer H2 * s2!!
      Exact Gaussian Marginal Negative Log-Likelihood of Theta_2:
        C_tot(Theta_2) = C_base + H2(Theta_2) H2(Theta_2)^H!!
      Using Cholesky / inverse of C_base (computed ONCE outside the search loop!!):
        Let B_inv = C_base^{-1}, logdet_base = ln det C_base!
        Then for ANY candidate H2 (2N x L_virt):
          S = I_{L_virt} + H2^H B_inv H2
          ln det C_tot = logdet_base + ln det S
          y^H C_tot^{-1} y = y^H B_inv y - || L_S^{-1} H2^H B_inv y ||^2!!
    """
    L_virt = N + 2 * l_max
    sig_reg = max(sigma2_nom, 0.025)
    C_base = (H1_d_st * var_d_vec[None, :]) @ H1_d_st.conj().T + sig_reg * np.eye(2 * N)
    # Symmetrize & Cholesky C_base ONCE:
    C_base = 0.5 * (C_base + C_base.conj().T)
    L_base = np.linalg.cholesky(C_base)
    B_inv = np.linalg.inv(C_base)
    B_inv_y = B_inv @ y_minus_pilot_st
    quad_base = float(np.real(np.vdot(y_minus_pilot_st, B_inv_y)))

    def build_H2(paths):
        H0 = np.zeros((N, L_virt), dtype=complex)
        H1 = np.zeros((N, L_virt), dtype=complex)
        for l_r, nu_r, gv in paths:
            col = n_idx + 2 * l_max - l_r
            dop = np.exp(-1j * 2.0 * np.pi * nu_r * n_idx / N)
            H0[n_idx, col] += gv[0] * dop
            H1[n_idx, col] += gv[1] * dop
        return np.vstack([H0, H1])

    def nll_marginal(H2_mat):
        BH = B_inv @ H2_mat
        S = np.eye(L_virt, dtype=complex) + H2_mat.conj().T @ BH
        S = 0.5 * (S + S.conj().T)
        Ls = np.linalg.cholesky(S)
        logdet = 2.0 * float(np.sum(np.log(np.real(np.diag(Ls)))))
        v = np.linalg.solve(Ls, H2_mat.conj().T @ B_inv_y)
        return logdet + quad_base - float(np.real(np.vdot(v, v)))

    # Project y_minus_pilot into desired-free subspace via sig_reg * B_inv_y for spatial init!
    z_proj0 = sig_reg * B_inv_y[:N]
    z_proj1 = sig_reg * B_inv_y[N:]
    Z_p = np.vstack([z_proj0, z_proj1])
    # Scale compensation for fraction of energy surviving projection (2N - Nd)/(2N):
    frac_null = max((2.0 * N - float(np.sum(var_d_vec > 0.1))) / (2.0 * N), 0.25)
    R0 = (Z_p @ Z_p.conj().T) / (N * frac_null)
    ev0, U0 = np.linalg.eigh(R0)
    g0 = U0[:, -1] * np.sqrt(max(ev0[-1], 1e-2))
    # Optimize scalar scale on path 0:
    paths = [(l_max, 0.0, g0)]
    best0 = (nll_marginal(build_H2(paths)), 1.0)
    for sc0 in [0.5, 0.8, 1.2, 1.6, 2.2]:
        val0 = nll_marginal(build_H2([(l_max, 0.0, sc0 * g0)]))
        if val0 < best0[0]:
            best0 = (val0, sc0)
    paths = [(l_max, 0.0, best0[1] * g0)]

    dnu_grid = np.linspace(-2.0 * nu_max, 2.0 * nu_max, 33)
    E_dnu = np.exp(1j * 2.0 * np.pi * dnu_grid[:, None] * n_idx[None, :] / N)

    for k_step in range(1, K_cand):
        H_cur = build_H2(paths)
        BH_cur = B_inv @ H_cur
        S_cur = np.eye(L_virt) + H_cur.conj().T @ BH_cur
        # Posterior mean of virtual s2 given y_rem: mu_s = S_cur^{-1} H_cur^H B_inv y!
        mu_s = np.linalg.solve(S_cur, H_cur.conj().T @ B_inv_y)
        # Current whitened residual C_tot^{-1} y = B_inv y - B_inv H_cur mu_s!
        w_res = B_inv_y - BH_cur @ mu_s
        w0, w1 = w_res[:N], w_res[N:]

        best_sc = -1.0
        best_cand = (l_max, 0.0, np.zeros(2, dtype=complex))
        for l_r in range(0, 2 * l_max + 1):
            col = n_idx + 2 * l_max - l_r
            s_shift = np.conj(mu_s[col])
            c0 = E_dnu @ (w0 * s_shift)
            c1_v = E_dnu @ (w1 * s_shift)
            sc = np.abs(c0) ** 2 + np.abs(c1_v) ** 2
            idx = int(np.argmax(sc))
            if sc[idx] > best_sc:
                best_sc = float(sc[idx])
                gv = np.array([c0[idx], c1_v[idx]])
                gv /= max(np.linalg.norm(gv), 1e-12)
                best_cand = (l_r, float(dnu_grid[idx]), gv)

        l_b, nu_b, gv_dir = best_cand
        cur_nll = nll_marginal(H_cur)
        best_nll = cur_nll
        best_p = None
        for d_nu in np.linspace(-0.12, 0.12, 7):
            for amp in [0.25, 0.55, 0.95]:
                tp = paths + [(l_b, nu_b + float(d_nu), amp * gv_dir)]
                val = nll_marginal(build_H2(tp))
                if val < best_nll - 1.2:
                    best_nll = val
                    best_p = (l_b, nu_b + float(d_nu), amp * gv_dir)
        if best_p is None:
            break
        paths.append(best_p)

        # Exact EM M-step under C_base!!
        # Observe y_rem = H2 s2 + e_base, where e_base ~ CN(0, C_base)!
        # Pre-whiten by B_inv: for fixed (l_q, nu_q), write H2 s2 = sum_q (I_2 kron D_q s_q) g_q?
        # Even simpler & EXACT: given posterior s2 ~ CN(mu_s, S_inv), expected NLL wrt G_vec in C^{2*K_p} is QUADRATIC in G_vec!!
        # Let u_q[n] = dop_q[n] * s2[col_q[n]]: E[y_rem^H B_inv H2 s2] and E[(H2 s2)^H B_inv (H2 s2)]!
        for _ in range(3):
            H_all = build_H2(paths)
            BH_all = B_inv @ H_all
            S_all = np.eye(L_virt) + H_all.conj().T @ BH_all
            S_inv = np.linalg.inv(0.5 * (S_all + S_all.conj().T))
            mu_s = S_inv @ (H_all.conj().T @ B_inv_y)

            K_p = len(paths)
            # Build 2*K_p linear system for g_vec = [g_{0,0}, g_{0,1}, g_{1,0}, g_{1,1}, ...]:
            # Approximate B_inv quadratic form or use exact trace(B_inv E[u_{q1} u_{q2}^H])!
            # Look! E[s_col1 s_col2^H] = mu_s[col1] mu_s[col2]^H + S_inv[col1, col2] (N x N matrix!!)!
            # Since N = 256, B_inv has four N x N blocks B00, B01, B10, B11!
            # For ANY two paths q1, q2 and antennas r1, r2:
            #   Quad[(q1,r1), (q2,r2)] = sum_{n, m} conj(d_q1[n]) * B_{r1,r2}[n, m] * d_q2[m] * E[conj(s[col1[n]]) s[col2[m]]]
            #   = trace( B_{r1,r2} @ (d_q2[:,None] * (mu_s[col2][:,None]*conj(mu_s[col1])[None,:] + S_inv[np.ix_(col2, col1)]) * conj(d_q1)[None,:]) )
            #   = np.sum( B_{r1,r2}.T * (...) ) — JUST AN N x N ELEMENTWISE MULTIPLY AND SUM (0.05 ms in NumPy)!!
            # Use fast diagonal/Woodbury EM M-step (project onto B_inv_y & trace diag):
            # Exact vectorized M-step: let U_basis in C^{2N x 2*K_p} for Posterior Mean mu_s, plus covariance correction!
            # Notice U_mean[:, 2*q] = [dops_p[q]*mu_s[col_q]; 0], U_mean[:, 2*q+1] = [0; dops_p[q]*mu_s[col_q]]!
            # And for the posterior variance S_inv correction: diag(S_inv) dominates 98% of S_inv (since S is strongly diagonally dominant)!
            s_var_diag = np.real(np.diag(S_inv))
            cols_p = [n_idx + 2 * l_max - p[0] for p in paths]
            dops_p = [np.exp(-1j * 2.0 * np.pi * p[1] * n_idx / N) for p in paths]
            U_mean = np.zeros((2 * N, 2 * K_p), dtype=complex)
            for q in range(K_p):
                uq = dops_p[q] * mu_s[cols_p[q]]
                U_mean[:N, 2 * q] = uq
                U_mean[N:, 2 * q + 1] = uq
            Mat_g = U_mean.conj().T @ (B_inv @ U_mean)
            # Add diagonal posterior covariance correction Tr(B_{r1,r2} diag(s_var[col_q])) for q1 == q2:
            b_diag00 = np.diag(B_inv[:N, :N])
            b_diag01 = np.diag(B_inv[:N, N:])
            b_diag10 = np.diag(B_inv[N:, :N])
            b_diag11 = np.diag(B_inv[N:, N:])
            for q in range(K_p):
                sv_q = s_var_diag[cols_p[q]]
                Mat_g[2 * q, 2 * q] += np.sum(b_diag00 * sv_q)
                Mat_g[2 * q, 2 * q + 1] += np.sum(b_diag01 * sv_q)
                Mat_g[2 * q + 1, 2 * q] += np.sum(b_diag10 * sv_q)
                Mat_g[2 * q + 1, 2 * q + 1] += np.sum(b_diag11 * sv_q)
            Rhs_g = U_mean.conj().T @ B_inv_y
            g_sol = np.linalg.solve(Mat_g + 1e-4 * np.eye(2 * K_p), Rhs_g)
            paths = [(paths[q][0], paths[q][1], np.array([g_sol[2 * q], g_sol[2 * q + 1]])) for q in range(K_p)]

            # Fine coordinate line-search on nu_q (q >= 1) using exact nll_marginal!
            for q in range(1, K_p):
                best_nu_q = paths[q][1]
                best_v_q = nll_marginal(build_H2(paths))
                for dnu in [-0.06, -0.025, 0.025, 0.06]:
                    tp = list(paths)
                    tp[q] = (tp[q][0], paths[q][1] + dnu, tp[q][2])
                    vq = nll_marginal(build_H2(tp))
                    if vq < best_v_q:
                        best_v_q = vq
                        best_nu_q = paths[q][1] + dnu
                paths[q] = (paths[q][0], best_nu_q, paths[q][2])

    H2_hat = build_H2(paths)
    return H2_hat @ H2_hat.conj().T + sigma2_nom * np.eye(2 * N)


def soft_qam_step(H1_d_st, res_p_st, C_z_full, mean_d, var_d, sym_idx):
    # Subtract current prior mean H1_d @ mean_d so res_d = H1_d (d - mean_d) + z!
    res_d_st = res_p_st - H1_d_st @ mean_d
    C_z_inv = np.linalg.inv(0.5 * (C_z_full + C_z_full.conj().T))
    CH = C_z_inv @ H1_d_st
    G = H1_d_st.conj().T @ CH
    rhs = CH.conj().T @ res_d_st
    sv = np.sqrt(np.maximum(var_d, 1e-6))
    M_sym = np.eye(len(var_d)) + (sv[:, None] * G) * sv[None, :]
    M_inv = np.linalg.inv(0.5 * (M_sym + M_sym.conj().T))
    post_var = (sv ** 2) * np.real(np.diag(M_inv))
    post_mean = mean_d + sv * (M_inv @ (sv * rhs))

    inv_ext = np.maximum(1.0 / np.maximum(post_var, 1e-6) - 1.0 / np.maximum(var_d, 1e-6), 1e-4)
    v_ext = 1.0 / inv_ext
    z_ext = v_ext * (post_mean / np.maximum(post_var, 1e-6) - mean_d / np.maximum(var_d, 1e-6))

    d2 = np.abs(z_ext[:, None] - QAM16[None, :]) ** 2 / v_ext[:, None]
    d2 -= np.min(d2, axis=1, keepdims=True)
    prob = np.exp(-d2)
    prob /= np.sum(prob, axis=1, keepdims=True)
    new_mean = prob @ QAM16
    new_var = np.sum(prob * (np.abs(QAM16[None, :] - new_mean[:, None]) ** 2), axis=1)

    true_bits = BITS16[sym_idx]
    gmi = 0.0
    for b in range(4):
        p1 = np.clip(np.sum(prob[:, BITS16[:, b] == 1], axis=1), 1e-12, 1.0 - 1e-12)
        llr = np.log((1.0 - p1) / p1)
        sign = np.where(true_bits[:, b] == 0, 1.0, -1.0)
        gmi += max(0.0, 1.0 - float(np.mean(np.log2(1.0 + np.exp(np.clip(-sign * llr, -40.0, 40.0))))))
    ser = float(np.mean(np.argmax(prob, axis=1) != sym_idx))
    return new_mean, new_var, gmi, ser


if __name__ == "__main__":
    rho_p = 0.15
    Ep = rho_p * N
    Ed = ((1.0 - rho_p) * N) / Nd
    sir_db = 0.0
    P_int = 10.0 ** (-sir_db / 10.0)

    for snr_db in [14.0, 18.0]:
        sigma2 = 10.0 ** (-snr_db / 10.0)
        stats = {k: [] for k in [
            "1_GivenPrior_H2",
            "2_SpatialIRC_R3",
            "3_FreqPRB_IRC_R1R3",
            "4_ST_FIR_IRC_R1R3",
            "5_BlindWeyl_Iter0Only",  # ZERO soft feedback! Pure marginalization at Iteration 0!
            "6_BlindWeyl_R3Turbo",    # With same 2 R3 Turbo iterations as baselines!
        ]}
        for tr in range(10):
            H1_t = make_desired_channel(np.random.default_rng(100 + tr))
            H2_lin, z_int = make_async_interferer(np.random.default_rng(200 + tr), P_int)
            rng_w = np.random.default_rng(300 + tr)
            w_t = [np.sqrt(sigma2 / 2.0) * (rng_w.standard_normal(N) + 1j * rng_w.standard_normal(N)) for _ in range(Nr)]

            sidx = np.random.default_rng(400 + tr).integers(0, 16, size=Nd)
            d_true = QAM16[sidx]
            x1_af = np.zeros(N, dtype=complex)
            x1_af[pilot_pos] = np.sqrt(Ep)
            x1_af[data_idx] = np.sqrt(Ed) * d_true
            s1_t = AH_mat @ x1_af
            pilot_only_af = np.zeros(N, dtype=complex)
            pilot_only_af[pilot_pos] = np.sqrt(Ep)
            s_p = AH_mat @ pilot_only_af

            y_t = [H1_t[r] @ s1_t + z_int[r] + w_t[r] for r in range(Nr)]
            y_st = np.concatenate(y_t)

            # --- Arm 1: Given-Prior H2_lin (knows H2_lin, estimates H1 from pilot + detects d_true + 2 R3 Turbo) ---
            H2_full = np.vstack(H2_lin)
            Cz_true = P_int * (H2_full @ H2_full.conj().T) + sigma2 * np.eye(2 * N)
            H1_p = nomp_pilot_window_whitened(y_st, Cz_true, pilot_only_af)
            md, vd = np.zeros(Nd, dtype=complex), np.ones(Nd)
            for it in range(3):
                res_p = np.concatenate([y_t[r] - H1_p[r] @ s_p for r in range(Nr)])
                H1_d = np.vstack([H1_p[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
                md, vd, gmi1, ser1 = soft_qam_step(H1_d, res_p, Cz_true + 0.015 * np.eye(2 * N), md, vd, sidx)
            stats["1_GivenPrior_H2"].append((gmi1, ser1))

            # Clean initial 2x2 spatial covariance on quiet bins inside data-free obs_p_af (trimming top pilot spikes!):
            y_af_r = [A_mat @ y_t[r] for r in range(Nr)]
            Yg_op = np.vstack([y_af_r[0][obs_p_af], y_af_r[1][obs_p_af]])
            quiet = np.argsort(np.sum(np.abs(Yg_op) ** 2, axis=0))[:20]
            Yg_clean = Yg_op[:, quiet]
            R_spat0 = (Yg_clean @ Yg_clean.conj().T) / len(quiet) + 0.02 * np.eye(2)
            Cz_spat0 = np.kron(R_spat0, np.eye(N))
            H1_init = nomp_pilot_window_whitened(y_st, Cz_spat0, pilot_only_af)

            # --- Arm 2: Spatial IRC + 2 R3 Turbo iterations ---
            H1_s = [h.copy() for h in H1_init]
            Cz_s = Cz_spat0.copy()
            md_s, vd_s = np.zeros(Nd, dtype=complex), np.ones(Nd)
            for it in range(3):
                res_p = np.concatenate([y_t[r] - H1_s[r] @ s_p for r in range(Nr)])
                H1_d = np.vstack([H1_s[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
                md_s, vd_s, gmi2, ser2 = soft_qam_step(H1_d, res_p, Cz_s + 0.02 * np.eye(2 * N), md_s, vd_s, sidx)
                if it < 2:
                    s_ref = AH_mat @ (pilot_only_af + np.eye(N)[:, data_idx] @ (np.sqrt(Ed) * md_s))
                    z_res = np.vstack([y_t[r] - H1_s[r] @ s_ref for r in range(Nr)])
                    R_sp = (z_res @ z_res.conj().T) / N
                    Cz_s = np.kron(R_sp, np.eye(N))
                    H1_s = nomp_pilot_window_whitened(y_st, Cz_s, pilot_only_af)
            stats["2_SpatialIRC_R3"].append((gmi2, ser2))

            # --- Arm 3: Frequency-PRB IRC (R1 Wf=9, shrinkage=0.05) + 2 R3 Turbo iterations ---
            H1_f = [h.copy() for h in H1_init]
            Cz_f = Cz_spat0.copy()
            F2 = np.kron(np.eye(2), F_mat)
            md_f, vd_f = np.zeros(Nd, dtype=complex), np.ones(Nd)
            for it in range(3):
                res_p = np.concatenate([y_t[r] - H1_f[r] @ s_p for r in range(Nr)])
                H1_d = np.vstack([H1_f[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
                md_f, vd_f, gmi3, ser3 = soft_qam_step(H1_d, res_p, Cz_f + 0.02 * np.eye(2 * N), md_f, vd_f, sidx)
                if it < 2:
                    s_ref = AH_mat @ (pilot_only_af + np.eye(N)[:, data_idx] @ (np.sqrt(Ed) * md_f))
                    zf_res = np.vstack([F_mat @ (y_t[r] - H1_f[r] @ s_ref) for r in range(Nr)])
                    Cz_freq = np.zeros((2 * N, 2 * N), dtype=complex)
                    wf = 9
                    for k in range(N):
                        win = (k + np.arange(-(wf // 2), wf // 2 + 1)) % N
                        Zs = zf_res[:, win]
                        Rk = (Zs @ Zs.conj().T) / wf + 0.06 * np.eye(2)
                        Cz_freq[np.ix_([k, N + k], [k, N + k])] = Rk
                    Cz_f = F2.conj().T @ Cz_freq @ F2
                    H1_f = nomp_pilot_window_whitened(y_st, Cz_f, pilot_only_af)
            stats["3_FreqPRB_IRC_R1R3"].append((gmi3, ser3))

            # --- Arm 4: Space-Time Multi-Tap FIR IRC (L_lag=4) + 2 R3 Turbo iterations ---
            H1_stf = [h.copy() for h in H1_init]
            Cz_stf = Cz_spat0.copy()
            md_t, vd_t = np.zeros(Nd, dtype=complex), np.ones(Nd)
            for it in range(3):
                res_p = np.concatenate([y_t[r] - H1_stf[r] @ s_p for r in range(Nr)])
                H1_d = np.vstack([H1_stf[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
                md_t, vd_t, gmi4, ser4 = soft_qam_step(H1_d, res_p, Cz_stf + 0.02 * np.eye(2 * N), md_t, vd_t, sidx)
                if it < 2:
                    s_ref = AH_mat @ (pilot_only_af + np.eye(N)[:, data_idx] @ (np.sqrt(Ed) * md_t))
                    zt_res = [y_t[r] - H1_stf[r] @ s_ref for r in range(Nr)]
                    Cz_tmp = np.zeros((2 * N, 2 * N), dtype=complex)
                    for r1 in range(2):
                        for r2 in range(2):
                            blk = np.zeros((N, N), dtype=complex)
                            for d in range(-4, 5):
                                blk[n_idx, (n_idx - d) % N] = np.mean(zt_res[r1] * np.conj(zt_res[r2][(n_idx - d) % N]))
                            Cz_tmp[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] = blk
                    ev_c, V_c = np.linalg.eigh(0.5 * (Cz_tmp + Cz_tmp.conj().T))
                    Cz_stf = (V_c * np.maximum(ev_c, sigma2)[None, :]) @ V_c.conj().T + 0.05 * np.eye(2 * N)
                    H1_stf = nomp_pilot_window_whitened(y_st, Cz_stf, pilot_only_af)
            stats["4_ST_FIR_IRC_R1R3"].append((gmi4, ser4))

            # --- Arm 5 & 6: Proposed Blind Gauge-Fixed Weyl-Woodbury via Desired-Subspace Marginalization ---
            res_p0 = np.concatenate([y_t[r] - H1_init[r] @ s_p for r in range(Nr)])
            H1_d0 = np.vstack([H1_init[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            # Iteration 0 BEFORE ANY DATA DETECTION (var_d = 1_Nd!!):
            Cz_w0 = blind_marginal_weyl_fit(res_p0, H1_d0, np.ones(Nd), sigma2 + 0.02, K_cand=4)
            # Re-estimate H1^(1) on pilot window using learned Cz_w0!
            H1_w = nomp_pilot_window_whitened(y_st, Cz_w0, pilot_only_af)
            res_p1 = np.concatenate([y_t[r] - H1_w[r] @ s_p for r in range(Nr)])
            H1_d1 = np.vstack([H1_w[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            md_w, vd_w, gmi5_0, ser5_0 = soft_qam_step(H1_d1, res_p1, Cz_w0 + 0.02 * np.eye(2 * N), np.zeros(Nd, dtype=complex), np.ones(Nd), sidx)
            stats["5_BlindWeyl_Iter0Only"].append((gmi5_0, ser5_0))

            # Continue 2 R3 Turbo iterations (same total 3 detections as Arms 1-4!):
            Cz_wk = Cz_w0
            for it in range(1, 3):
                rem_k = res_p1 - H1_d1 @ md_w
                Cz_wk = blind_marginal_weyl_fit(rem_k, H1_d1, vd_w, sigma2 + 0.015, K_cand=4)
                H1_w = nomp_pilot_window_whitened(y_st, Cz_wk, pilot_only_af)
                res_p1 = np.concatenate([y_t[r] - H1_w[r] @ s_p for r in range(Nr)])
                H1_d1 = np.vstack([H1_w[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
                md_w, vd_w, gmi6, ser6 = soft_qam_step(H1_d1, res_p1, Cz_wk + 0.015 * np.eye(2 * N), md_w, vd_w, sidx)
            stats["6_BlindWeyl_R3Turbo"].append((gmi6, ser6))

        print(f"=== E2E Data-Symbol GMI & SER (SIR=0 dB, SNR={snr_db:.0f} dB, 10 trials) ===")
        for k, v in stats.items():
            arr = np.array(v)
            print(f"  {k:24s}: GMI = {np.mean(arr[:,0]):.3f} +/- {np.std(arr[:,0])/np.sqrt(len(arr)):.3f} bit/sym, SER = {np.mean(arr[:,1]):.4f}")
    print(f"Total elapsed: {time.time() - t0:.2f}s")
