import time
import numpy as np

t0 = time.time()

# Probe P4b: Full End-to-End Blind Doubly-Dispersive Interference Subspace Whitening (No H1 genie, No H2 genie, No interferer pilot!)
# Check:
#   1. R1-exhausted FreqPRB_IRC (sweeping W_f in {3, 5, 7, 11, 17} and loading alpha in {0.005, 0.02, 0.08}) EVEN WITH GENIE Z, plus realistic E2E R3 Turbo!
#   2. R1-exhausted Local-Window Space-Time IRC (sliding time window W_t in {24, 48, 96, 256}, taps L_tap in {3, 5, 7})!
#   3. Realistic Asynchronous Linear-Convolution Interferer s2_lin of length N + l_max (NO CP alignment on the interferer!! Arbitrary uncoordinated stream!)
#   4. Proposed Blind Gauge-Fixed Weyl-Woodbury Interference Subspace Estimation + Joint E2E Pilot CE & Turbo Detection!

N = 256
Nr = 2
P1 = 3
P2 = 3
l_max = 6
nu_max = 2.0
C_af = 2 * (int(np.ceil(nu_max)) + 2) + 1  # 9
c1 = C_af / (2.0 * N)
c2 = 1.0 / (2.0 * np.pi * N)
Q_guard = C_af * l_max + 4  # 58 -> wait: at N=256, 2Q+1 = 117 (45%) or use N=512 where 2Q+1 = 117/512 = 22.8%!
# Even cleaner: test at N = 256 with l_max = 4, nu_max = 1.8 -> C_af = 7, Q_guard = 7*4 + 3 = 31 -> one-sided clean pilot window [0..31], total guard 2*31+1 = 63/256 (24.6%), or N=512 (12.3%)!

l_max = 4
nu_max = 1.8
C_af = 7
c1 = C_af / (2.0 * N)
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


def make_desired_channel(rng):
    """Desired user has CPP -> exact chirp-periodic / circular convolution."""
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
    """
    Uncoordinated asynchronous interferer: LINEAR convolution over length N + l_max!
    NO CP alignment, NO symbol boundary alignment, NO pilot!
    """
    L_in = N + l_max
    delays = rng.choice(np.arange(l_max + 1), size=P2, replace=False)
    delays.sort()
    angles = rng.uniform(0.0, 2.0 * np.pi, size=P2)
    # Uncoordinated carrier offset + Jakes Doppler!
    cfo_int = rng.uniform(-1.5, 1.5)
    dopplers = cfo_int + nu_max * np.cos(angles)
    pdp = np.exp(-0.15 * delays)
    pdp /= np.sum(pdp)
    gains = np.sqrt(pdp / 2.0) * (rng.standard_normal(P2) + 1j * rng.standard_normal(P2))
    H2_lin = [np.zeros((N, L_in), dtype=complex) for _ in range(Nr)]
    for l_i, nu_i, g_i, th_i in zip(delays, dopplers, gains, angles):
        # y[n] receives s2_lin[(n + l_max) - l_i] for n = 0..N-1
        col = n_idx + l_max - l_i
        dop = np.exp(-1j * 2.0 * np.pi * nu_i * n_idx / N)
        for r in range(Nr):
            steer = np.exp(1j * np.pi * r * np.sin(th_i))
            H2_lin[r][n_idx, col] += g_i * steer * dop
    # Continuous random QAM/Gaussian interferer stream
    s2_lin = np.sqrt(P_int) * QAM16[rng.integers(0, 16, size=L_in)]
    z_t = [H2_lin[r] @ s2_lin for r in range(Nr)]
    return H2_lin, z_t, delays, dopplers, gains, angles


def blind_fit_interferer_H2(z_est_list, sigma2_nom, K_cand=4):
    """
    Blindly estimate a sparse doubly-dispersive SIMO operator H2_hat in C^{(Nr*N) x (N + 2*l_max)}
    from noisy residual z_est_list = [z0, z1] WITHOUT ANY INTERFERER PILOT!
    How?
      Step 1 (Gauge-Fixed Cross-Ambiguity + Autocorrelation Peak Extraction):
        Anchor dominant path q=0 at relative delay dl_0 = 0, relative Doppler dnu_0 = 0!
        Wait: in z0[n] = sum_q g_{q,0} e^{-j 2pi nu_q n/N} s[n - l_q],
        compute the 2x2 lag-Doppler correlation tensor:
          R_{a,b}(dl, dnu) = (1/N) sum_n z_a[n] * conj(z_b[n - dl]) * exp(+j 2pi dnu n / N)
        At dl = 0, dnu = 0: R(0, 0) = sum_q g_q g_q^H + sigma2 I_2.
        For dl != 0 (or |dnu| > 0.4 at dl == 0):
          E[z_a[n] conj(z_b[n - dl]) exp(+j 2pi dnu n / N)]
          = P_int * sum_{q, q': l_q - l_{q'} == dl} g_{q,a} conj(g_{q',b}) * D_N(dnu - (nu_q - nu_{q'}))!!
      Step 2 (Direct Woodbury Marginal Log-Likelihood Optimization over Gauge-Fixed Parameters!):
        Gauge-fix path 0 at (l_0 = l_max, nu_0 = 0)! Then path q in {1..K-1} has relative delay
        l_q in {0 .. 2*l_max} and relative Doppler nu_q in [-2*nu_max, +2*nu_max], and spatial vector g_q in C^2!
        Maximize exact Gaussian marginal log-likelihood:
          L(Theta) = -ln det C_z(Theta) - z^H C_z(Theta)^{-1} z
        where C_z(Theta) = H2(Theta) H2(Theta)^H + sig_reg I_{2N}!!
        Notice: greedily add paths q = 0, 1, 2, 3 that maximize the exact Woodbury likelihood drop,
        then run 6 cyclic coordinate / BFGS-like Gauss-Newton refinements on {nu_q, g_q}!!
    """
    z_vec = np.concatenate(z_est_list)  # (2N,)
    L_virt = N + 2 * l_max
    tot_pow = float(np.mean(np.abs(z_vec) ** 2))
    sig_reg = max(sigma2_nom, 0.03 * tot_pow)

    def build_H2(paths):
        # paths: list of (l_rel in 0..2*l_max, nu_rel, g_vec in C^2)
        H0 = np.zeros((N, L_virt), dtype=complex)
        H1 = np.zeros((N, L_virt), dtype=complex)
        for l_r, nu_r, gv in paths:
            col = n_idx + 2 * l_max - l_r
            dop = np.exp(-1j * 2.0 * np.pi * nu_r * n_idx / N)
            H0[n_idx, col] += gv[0] * dop
            H1[n_idx, col] += gv[1] * dop
        return np.vstack([H0, H1])  # (2N, L_virt)

    def nll_from_H2(H2_mat):
        # Exact Woodbury negative log-likelihood (up to const):
        # C = H2 H2^H + sig_reg I_{2N}
        # S = I_{L_virt} + (1/sig_reg) H2^H H2  (L_virt x L_virt, banded!)
        S = np.eye(L_virt, dtype=complex) + (H2_mat.conj().T @ H2_mat) / sig_reg
        L_chol = np.linalg.cholesky(S)
        logdet_C = 2.0 * float(np.sum(np.log(np.real(np.diag(L_chol)))))  # + 2N ln sig_reg (const)
        proj = H2_mat.conj().T @ z_vec
        v = np.linalg.solve(L_chol, proj)
        quad = (float(np.vdot(z_vec, z_vec).real) - float(np.vdot(v, v).real) / sig_reg) / sig_reg
        return logdet_C + quad

    # Initialize Path 0 at gauge-fixed (l_0 = l_max, nu_0 = 0.0), g_0 = principal eigenvector of 2x2 spatial cov!
    Z2 = np.vstack(z_est_list)  # (2, N)
    R0 = (Z2 @ Z2.conj().T) / N - sig_reg * np.eye(2)
    evals0, U0 = np.linalg.eigh(R0)
    g0 = U0[:, -1] * np.sqrt(max(evals0[-1], 1e-3))
    paths = [(l_max, 0.0, g0)]

    # Cross-ambiguity pre-screen for candidate (dl, dnu) pairs!
    dnu_grid = np.linspace(-2.0 * nu_max, 2.0 * nu_max, 33)
    E_dnu = np.exp(1j * 2.0 * np.pi * dnu_grid[:, None] * n_idx[None, :] / N)  # (G, N)

    for k_step in range(1, K_cand):
        # Compute current whitened residual w_res = C_z^{-1} z_vec to score new rank-1 path directions!
        H_cur = build_H2(paths)
        S_cur = np.eye(L_virt) + (H_cur.conj().T @ H_cur) / sig_reg
        w_res = (z_vec - H_cur @ np.linalg.solve(S_cur, H_cur.conj().T @ z_vec) / sig_reg) / sig_reg
        w0, w1 = w_res[:N], w_res[N:]

        # Best candidate (l_r, nu_r) maximizes || sum_n [w0[n]; w1[n]] * conj(s_hat[n - l_r]) e^{j 2pi nu_r n/N} ||^2!
        # Where s_hat_ref in C^{L_virt} is current MMSE estimate of virtual interferer input:
        s_hat = np.linalg.solve(S_cur, H_cur.conj().T @ z_vec) / sig_reg  # (L_virt,)

        best_score = -1.0
        best_cand = (l_max, 0.0, np.zeros(2, dtype=complex))
        for l_r in range(0, 2 * l_max + 1):
            col = n_idx + 2 * l_max - l_r
            s_shift = np.conj(s_hat[col])  # (N,)
            # Correlate against w0 and w1 across dnu_grid in vectorized matmul!
            c0 = E_dnu @ (w0 * s_shift)  # (G,)
            c1_v = E_dnu @ (w1 * s_shift)  # (G,)
            sc = np.abs(c0) ** 2 + np.abs(c1_v) ** 2
            idx = int(np.argmax(sc))
            if sc[idx] > best_score:
                best_score = float(sc[idx])
                gv_dir = np.array([c0[idx], c1_v[idx]])
                gv_dir /= max(np.linalg.norm(gv_dir), 1e-12)
                best_cand = (l_r, float(dnu_grid[idx]), 0.5 * np.sqrt(tot_pow) * gv_dir)

        # Fine 1D search on nu_r + scale/phase of gv around best_cand using exact Woodbury NLL!
        l_b, nu_b, gv_b = best_cand
        cur_nll = nll_from_H2(H_cur)
        best_nll = cur_nll
        best_p = None
        for d_nu in np.linspace(-0.15, 0.15, 9):
            for scale in [0.3, 0.6, 1.0]:
                trial_paths = paths + [(l_b, nu_b + float(d_nu), scale * gv_b)]
                val = nll_from_H2(build_H2(trial_paths))
                if val < best_nll - 1.5:  # AIC/CFAR safeguard against noise overfitting
                    best_nll = val
                    best_p = (l_b, nu_b + float(d_nu), scale * gv_b)
        if best_p is None:
            break
        paths.append(best_p)

        # Coordinate refinement of all spatial vectors {gv_q} and Dopplers {nu_q} via 2 EM steps!
        for _ in range(3):
            H_all = build_H2(paths)
            S_all = np.eye(L_virt) + (H_all.conj().T @ H_all) / sig_reg
            S_inv = np.linalg.inv(S_all)
            # Posterior mean and covariance of virtual s2 in C^{L_virt}:
            mu_s = (S_inv @ (H_all.conj().T @ z_vec)) / sig_reg  # (L_virt,)
            Cov_s = S_inv  # since prior on virtual s2 is I_{L_virt}!
            # M-step: jointly update ALL path spatial vectors G_mat in C^{2 x K} in closed form, AND refine nu_q!
            K_p = len(paths)
            # For fixed (l_q, nu_q), z_r[n] = sum_q g_{q,r} (dop_q[n] * s[col_q[n]])
            # Compute K_p x K_p expected Gram Psi[q1, q2] = sum_n dop_{q1}[n] conj(dop_{q2}[n]) E[s[col_{q1}[n]] conj(s[col_{q2}[n]])]
            Psi = np.zeros((K_p, K_p), dtype=complex)
            Rhs = np.zeros((2, K_p), dtype=complex)
            for q1, (l1, nu1, _) in enumerate(paths):
                col1 = n_idx + 2 * l_max - l1
                d1 = np.exp(-1j * 2.0 * np.pi * nu1 * n_idx / N)
                # E[z_r * conj(d1 * s[col1])] = sum_n z_r[n] * conj(d1[n] * mu_s[col1[n]])
                ref1 = np.conj(d1 * mu_s[col1])
                Rhs[0, q1] = np.sum(z_est_list[0] * ref1)
                Rhs[1, q1] = np.sum(z_est_list[1] * ref1)
                for q2, (l2, nu2, _) in enumerate(paths):
                    col2 = n_idx + 2 * l_max - l2
                    d2 = np.exp(-1j * 2.0 * np.pi * nu2 * n_idx / N)
                    # E[s[col1[n]] * conj(s[col2[n]])] = mu_s[col1[n]]*conj(mu_s[col2[n]]) + Cov_s[col1[n], col2[n]]
                    es12 = mu_s[col1] * np.conj(mu_s[col2]) + Cov_s[col1, col2]
                    Psi[q1, q2] = np.sum(d1 * np.conj(d2) * es12)
            G_new = Rhs @ np.linalg.inv(Psi + 1e-4 * np.eye(K_p))  # (2, K_p)
            # Refine nu_q for q >= 1 (keep nu_0 = 0 gauge-fixed!)
            new_paths = [(paths[0][0], 0.0, G_new[:, 0])]
            for q in range(1, K_p):
                lq, nuq, _ = paths[q]
                gq = G_new[:, q]
                # Residual without path q using posterior mean mu_s:
                z0_rem = z_est_list[0].copy()
                z1_rem = z_est_list[1].copy()
                for qp in range(K_p):
                    if qp == q:
                        continue
                    lqp, nuqp, _ = paths[qp]
                    gqp = G_new[:, qp] if qp > q else new_paths[qp][2]
                    c_qp = n_idx + 2 * l_max - lqp
                    d_qp = np.exp(-1j * 2.0 * np.pi * nuqp * n_idx / N) * mu_s[c_qp]
                    z0_rem -= gqp[0] * d_qp
                    z1_rem -= gqp[1] * d_qp
                col_q = n_idx + 2 * l_max - lq
                f_grid = np.linspace(nuq - 0.12, nuq + 0.12, 13)
                proj_q = (np.conj(gq[0]) * z0_rem + np.conj(gq[1]) * z1_rem) * np.conj(mu_s[col_q])
                vals = np.real(np.exp(1j * 2.0 * np.pi * f_grid[:, None] * n_idx[None, :] / N) @ proj_q)
                nu_best = float(f_grid[int(np.argmax(vals))])
                new_paths.append((lq, nu_best, gq))
            paths = new_paths

    H2_final = build_H2(paths)
    return H2_final @ H2_final.conj().T + sig_reg * np.eye(2 * N)


print("Helper written; appending E2E test loop...")


def nomp_simo_whitened(y_st, C_z_inv, pilot_af, max_paths=5):
    """
    Whitened SIMO continuous-Doppler NOMP channel estimator for desired user H1!
    Given y_st in C^{2N}, whitening precision C_z_inv in C^{2N x 2N}, and known pilot vector pilot_af in C^N:
    s_p = A^H pilot_af in C^N.
    For candidate (l_c, nu_c), per-antenna waveform u_t(l_c, nu_c) in C^N, stacked into 2N x 2 basis U_cand = I_2 kron u_t!
    Whitened matched-filter GLRT statistic:
      score(l_c, nu_c) = y_st^H C_z_inv U_cand (U_cand^H C_z_inv U_cand)^{-1} U_cand^H C_z_inv y_st!
    Notice: let v_w = C_z_inv y_st = [v0; v1]! Then U_cand^H v_w = [u_t^H v0; u_t^H v1] — FAST FFT/MATMUL!
    """
    s_p = AH_mat @ pilot_af
    nu_grid = np.linspace(-nu_max - 0.3, nu_max + 0.3, 37)
    E_nu = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)  # (G, N)

    # Precompute 2x2 average block of C_z_inv for fast denominator approximation during coarse scan:
    C00 = float(np.real(np.trace(C_z_inv[:N, :N])) / N)
    C01 = complex(np.trace(C_z_inv[:N, N:]) / N)
    C11 = float(np.real(np.trace(C_z_inv[N:, N:])) / N)
    G_approx_inv = np.linalg.inv(np.array([[C00, C01], [np.conj(C01), C11]]) + 1e-6 * np.eye(2))

    def atom_1d(l_c, nu_c):
        src = (n_idx - l_c) % N
        cpp = np.where(n_idx < l_c, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - l_c))), 1.0)
        dop = np.exp(-1j * 2.0 * np.pi * nu_c * n_idx / N)
        return cpp * dop * s_p[src]

    r_st = y_st.copy()
    est_paths = []
    Phi_cols = []
    for _ in range(max_paths):
        v_w = C_z_inv @ r_st
        v0, v1 = v_w[:N], v_w[N:]
        best_sc = -1.0
        best_l, best_nu = 0, 0.0
        for l_c in range(l_max + 1):
            u0 = atom_1d(l_c, 0.0)
            nrm2 = float(np.sum(np.abs(u0) ** 2))
            c0 = E_nu @ (np.conj(u0) * v0)  # (G,)
            c1_v = E_nu @ (np.conj(u0) * v1)
            C_stack = np.vstack([c0, c1_v])  # (2, G)
            sc = np.real(np.sum(np.conj(C_stack) * (G_approx_inv @ C_stack), axis=0)) / max(nrm2, 1e-12)
            idx = int(np.argmax(sc))
            if sc[idx] > best_sc:
                best_sc = float(sc[idx])
                best_l = l_c
                best_nu = float(nu_grid[idx])

        # Exact GLRT fine search on nu around best_nu!
        fine_grid = np.linspace(best_nu - 0.12, best_nu + 0.12, 17)
        best_exact = -1.0
        for nu_f in fine_grid:
            uf = atom_1d(best_l, float(nu_f))
            U2 = np.block([[uf[:, None], np.zeros((N, 1))], [np.zeros((N, 1)), uf[:, None]]])  # (2N, 2)
            CU = C_z_inv @ U2
            Gram2 = U2.conj().T @ CU + 1e-6 * np.eye(2)
            rhs2 = CU.conj().T @ r_st
            val = float(np.real(rhs2.conj().T @ np.linalg.solve(Gram2, rhs2)))
            if val > best_exact:
                best_exact = val
                best_nu = float(nu_f)

        # Chi-square(4 real DoF) CFAR threshold: 99% quantile of 0.5*Chi2_4 is ~6.6!
        if best_exact < 7.5 and len(est_paths) >= 1:
            break
        est_paths.append((best_l, best_nu))
        uf = atom_1d(best_l, best_nu)
        Phi_cols.append(uf[:, None] * np.array([[1.0, 0.0]]))  # wait: append 2 columns in C^{2N}!
        # Joint GLS refit of all selected paths!
        B_list = []
        for lp, nup in est_paths:
            up = atom_1d(lp, nup)
            B_list.append(np.concatenate([up, np.zeros(N)]))
            B_list.append(np.concatenate([np.zeros(N), up]))
        B_mat = np.column_stack(B_list)  # (2N, 2*K)
        CB = C_z_inv @ B_mat
        g_hat = np.linalg.solve(B_mat.conj().T @ CB + 0.5 * np.eye(B_mat.shape[1]), CB.conj().T @ y_st)
        r_st = y_st - B_mat @ g_hat

    # Reconstruct H1_t_hat = [H1_0_hat, H1_1_hat]
    B_list = []
    for lp, nup in est_paths:
        up = atom_1d(lp, nup)
        B_list.append(np.concatenate([up, np.zeros(N)]))
        B_list.append(np.concatenate([np.zeros(N), up]))
    B_mat = np.column_stack(B_list)
    CB = C_z_inv @ B_mat
    g_hat = np.linalg.solve(B_mat.conj().T @ CB + 1.0 * np.eye(B_mat.shape[1]), CB.conj().T @ y_st)

    H1_hat = [np.zeros((N, N), dtype=complex) for _ in range(Nr)]
    for idx_p, (lp, nup) in enumerate(est_paths):
        src = (n_idx - lp) % N
        cpp = np.where(n_idx < lp, np.exp(-1j * 2.0 * np.pi * c1 * (N**2 + 2 * N * (n_idx - lp))), 1.0)
        dop = np.exp(-1j * 2.0 * np.pi * nup * n_idx / N)
        H1_hat[0][n_idx, src] += g_hat[2 * idx_p] * cpp * dop
        H1_hat[1][n_idx, src] += g_hat[2 * idx_p + 1] * cpp * dop
    return H1_hat


def soft_qam_step(H1_d_st, res_y_st, C_z_inv, mean_d, var_d, sym_idx):
    """One LMMSE-EP / Turbo-MMSE soft equalization step on data symbols d_true."""
    # y_res = H1_d (d - mean_d) + z_eff, Cov(d - mean_d) = diag(var_d)
    # Posterior precision J = diag(1/var_d) + H1_d^H C_z_inv H1_d -> stabilized via V^{1/2}:
    CH = C_z_inv @ H1_d_st  # (2N, Nd)
    G = H1_d_st.conj().T @ CH  # (Nd, Nd)
    rhs = CH.conj().T @ res_y_st  # (Nd,)
    # Solve (I + diag(var_d) G) post = diag(var_d) rhs:
    # Symmetrize with s_v = sqrt(var_d): M = I + (s_v[:,None] * G * s_v[None,:])
    sv = np.sqrt(np.maximum(var_d, 1e-6))
    M_sym = np.eye(len(var_d)) + (sv[:, None] * G) * sv[None, :]
    M_inv = np.linalg.inv(M_sym)
    # Posterior covariance of d is sv[:,None] * M_inv * sv[None,:]
    post_var = (sv ** 2) * np.real(np.diag(M_inv))
    delta_mean = sv * (M_inv @ (sv * rhs))
    post_mean = mean_d + delta_mean

    # Extrinsic Gaussian parameters: 1/v_ext = 1/post_var - 1/var_d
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
    rng = np.random.default_rng(20261205)
    # 1. First verify R1 grid on FreqPRB_IRC with Genie Z so we find the ABSOLUTE STRONGEST R1 FreqPRB_IRC!
    H1_test = make_desired_channel(np.random.default_rng(7))
    H2_lin_t, z_t_test, _, _, _, _ = make_async_interferer(np.random.default_rng(8), 1.0)
    sidx_t = np.random.default_rng(9).integers(0, 16, size=N)
    w_test = [np.sqrt(10**(-1.8)/2)*(rng.standard_normal(N)+1j*rng.standard_normal(N)) for _ in range(Nr)]
    zt_tot = [z_t_test[r] + w_test[r] for r in range(Nr)]
    yt_tot = [H1_test[r] @ (AH_mat @ QAM16[sidx_t]) + zt_tot[r] for r in range(Nr)]
    best_r1 = (-1.0, 9, 0.05)
    for wf in [3, 5, 7, 11, 17]:
        for alp in [0.005, 0.02, 0.06, 0.15]:
            Zf = np.vstack([F_mat @ zt_tot[r] for r in range(Nr)])
            H1f = np.vstack([F_mat @ H1_test[r] @ AH_mat for r in range(Nr)])
            yf = np.concatenate([F_mat @ yt_tot[r] for r in range(Nr)])
            Cinv = np.zeros((2 * N, 2 * N), dtype=complex)
            for k in range(N):
                win = (k + np.arange(-(wf // 2), wf // 2 + 1)) % N
                Zs = Zf[:, win]
                Rk_inv = np.linalg.inv((Zs @ Zs.conj().T) / wf + alp * np.eye(Nr))
                Cinv[np.ix_([k, N + k], [k, N + k])] = Rk_inv
            _, _, gmi_r1, _ = soft_qam_step(H1f, yf, Cinv, np.zeros(N, dtype=complex), np.ones(N), sidx_t)
            if gmi_r1 > best_r1[0]:
                best_r1 = (gmi_r1, wf, alp)
    print(f"R1 Best FreqPRB_IRC (even on Genie Z!): GMI={best_r1[0]:.3f} at Wf={best_r1[1]}, alpha={best_r1[2]}")

    # 2. Full E2E Simulation (Unknown H1, Unknown x1_d, Unknown H2_lin, Unknown s2_lin!):
    # Embedded Pilot layout: pilot at Q_guard=32, guard [0 .. 2*Q_guard] (65/256, or 12.7% at N=512), rho_p = 0.15
    rho_p = 0.15
    pilot_pos = Q_guard
    guard_mask = np.zeros(N, dtype=bool)
    guard_mask[: 2 * Q_guard + 1] = True
    data_idx = np.where(~guard_mask)[0]
    Nd = len(data_idx)
    Ep = rho_p * N
    Ed = ((1.0 - rho_p) * N) / Nd

    sir_db = 0.0
    P_int = 10.0 ** (-sir_db / 10.0)
    sigma2 = 10.0 ** (-18.0 / 10.0)

    stats = {k: [] for k in [
        "1_GivenPrior_H2",       # Given interferer channel H2_lin prior (still estimates H1 from noisy pilots + detects x1_d!)
        "2_SpatialIRC_R3Turbo",  # Prior-free 3GPP Spatial IRC + 3 R3 Turbo iterations updating H1 and R_spat!
        "3_FreqPRB_IRC_R1R3",    # Prior-free R1-tuned Frequency-Subband IRC + 3 R3 Turbo iterations updating H1 and R_k!
        "4_BlindWeyl_Proposed",  # Proposed Prior-Free Blind Gauge-Fixed Weyl-Woodbury Subspace Learner + 3 Turbo iterations!
    ]}

    _, wf_opt, alp_opt = best_r1
    for tr in range(10):
        H1_t = make_desired_channel(np.random.default_rng(100 + tr))
        H2_lin, z_int, _, _, _, _ = make_async_interferer(np.random.default_rng(200 + tr), P_int)
        w_t = [np.sqrt(sigma2 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N)) for _ in range(Nr)]

        sidx = np.random.default_rng(300 + tr).integers(0, 16, size=Nd)
        d_true = QAM16[sidx]
        x1_af = np.zeros(N, dtype=complex)
        x1_af[pilot_pos] = np.sqrt(Ep)
        x1_af[data_idx] = np.sqrt(Ed) * d_true
        s1_t = AH_mat @ x1_af

        y_t = [H1_t[r] @ s1_t + z_int[r] + w_t[r] for r in range(Nr)]
        y_st = np.concatenate(y_t)
        pilot_only_af = np.zeros(N, dtype=complex)
        pilot_only_af[pilot_pos] = np.sqrt(Ep)

        # --- Scheme 1: Given-Prior H2_lin (knows H2_lin, estimates H1 from pilot + 2 Turbo iterations) ---
        H2_full = np.vstack(H2_lin)  # (2N, N+l_max)
        Cz_prior = P_int * (H2_full @ H2_full.conj().T) + sigma2 * np.eye(2 * N)
        Cz_prior_inv = np.linalg.inv(Cz_prior)
        # Note for initial pilot CE, unknown data x1_d adds ~ (1-rho_p) I outside guard; whitened NOMP on full frame or DAFT guard:
        # Restrict whitened NOMP to DAFT pilot observation window [0 .. Q_guard] where desired data is ZERO!
        # Wait: let's project y_af[0..Q_guard] cleanly OR use C_tot_init = Cz + (1-rho_p) I! Even cleaner: on DAFT indices obs_af = [pilot_pos - Q_guard .. pilot_pos] (depending on sign of shift)!
        # Let's check shift direction: dop = exp(-j 2pi nu n/N) and A = Lc2 F Lc1 -> shift in DAFT is (pilot_pos - (nu + 2*N*c1*l)) mod N!
        # Since l in [0..4] and 2*N*c1 = 7, nu + 7*l is in [-2 .. 30], so pilot at Q_guard=32 lands in [0 .. 34], while data is at [65 .. 255] which lands in [33 .. 255]!
        # Better yet: use full-vector whitened NOMP with data covariance (1-rho_p) I_2N at iter 0, then soft-cancelled residual at iter 1,2!
        Cz_init_prior_inv = np.linalg.inv(Cz_prior + 0.35 * np.eye(2 * N))
        H1_hat_p = nomp_simo_whitened(y_st, Cz_init_prior_inv, pilot_only_af)
        md, vd = np.zeros(Nd, dtype=complex), np.ones(Nd)
        for it in range(3):
            s_p_est = AH_mat @ pilot_only_af
            res_p = np.concatenate([y_t[r] - H1_hat_p[r] @ s_p_est for r in range(Nr)])
            H1_d_st = np.vstack([H1_hat_p[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            # Add channel estimation MSE floor ~0.02
            C_use_inv = np.linalg.inv(Cz_prior + 0.02 * float(np.mean(vd) + 0.2) * np.eye(2 * N))
            md, vd, gmi_p, ser_p = soft_qam_step(H1_d_st, res_p, C_use_inv, md, vd, sidx)
            if it < 2:
                x_ref = pilot_only_af.copy()
                x_ref[data_idx] = np.sqrt(Ed) * md
                C_ce_inv = np.linalg.inv(Cz_prior + (1.0 - rho_p) * float(np.mean(vd)) * np.eye(2 * N))
                H1_hat_p = nomp_simo_whitened(y_st, C_ce_inv, x_ref)
        stats["1_GivenPrior_H2"].append((gmi_p * Nd / N, ser_p))

        # Initial DAFT guard-zone interference sample covariance (clean bins [0..28] where pilot energy is minimal or use all guard minus pilot peak):
        y_af_r = [A_mat @ y_t[r] for r in range(Nr)]
        # Bins [40 .. 62] in guard [0..64]: pilot at 32 shifts LEFT to [2 .. 34], data at [65..255] shifts LEFT to [35..255]?
        # Wait: let's check exact non-data, non-pilot guard bins or simply median-filtered guard bins!
        # Even simpler: median/trimmed 2x2 covariance across guard [0..64] (trimming top 6 strongest pilot peak bins!)
        Yg = np.vstack([y_af_r[0][: 2 * Q_guard + 1], y_af_r[1][: 2 * Q_guard + 1]])  # (2, 65)
        pwr_g = np.sum(np.abs(Yg) ** 2, axis=0)
        quiet = np.argsort(pwr_g)[:45]  # drop pilot peaks!
        R_spat_init = (Yg[:, quiet] @ Yg[:, quiet].conj().T) / len(quiet) + 0.05 * np.eye(2)

        # --- Scheme 2: Spatial IRC + 3 R3 Turbo Iterations ---
        R_sp = R_spat_init.copy()
        C_sp_ce_inv = np.kron(np.linalg.inv(R_sp + 0.35 * np.eye(2)), np.eye(N))
        H1_hat_s = nomp_simo_whitened(y_st, C_sp_ce_inv, pilot_only_af)
        md_s, vd_s = np.zeros(Nd, dtype=complex), np.ones(Nd)
        for it in range(3):
            s_p_est = AH_mat @ pilot_only_af
            res_p = np.concatenate([y_t[r] - H1_hat_s[r] @ s_p_est for r in range(Nr)])
            H1_d_st = np.vstack([H1_hat_s[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            C_sp_inv = np.kron(np.linalg.inv(R_sp + 0.03 * np.eye(2)), np.eye(N))
            md_s, vd_s, gmi_s, ser_s = soft_qam_step(H1_d_st, res_p, C_sp_inv, md_s, vd_s, sidx)
            if it < 2:
                x_ref = pilot_only_af.copy()
                x_ref[data_idx] = np.sqrt(Ed) * md_s
                s_ref = AH_mat @ x_ref
                z_res_s = np.vstack([y_t[r] - H1_hat_s[r] @ s_ref for r in range(Nr)])
                R_sp = (z_res_s @ z_res_s.conj().T) / N - (1.0 - rho_p) * float(np.mean(vd_s)) * 0.5 * np.eye(2)
                ev_s, U_s = np.linalg.eigh(R_sp)
                R_sp = (U_s * np.maximum(ev_s, sigma2)[None, :]) @ U_s.conj().T
                C_ce = np.kron(np.linalg.inv(R_sp + (1.0 - rho_p) * float(np.mean(vd_s)) * np.eye(2)), np.eye(N))
                H1_hat_s = nomp_simo_whitened(y_st, C_ce, x_ref)
        stats["2_SpatialIRC_R3Turbo"].append((gmi_s * Nd / N, ser_s))

        # --- Scheme 3: R1-Tuned Frequency-PRB IRC + 3 R3 Turbo Iterations ---
        H1_hat_f = [h.copy() for h in H1_hat_s]  # warm-start from spatial IRC CE at iter 0!
        # Actually run honest iter 0 from R_spat_init, then update per-PRB R_k[f] on soft residual!
        H1_hat_f = nomp_simo_whitened(y_st, C_sp_ce_inv, pilot_only_af)
        md_f, vd_f = np.zeros(Nd, dtype=complex), np.ones(Nd)
        C_f_time_inv = np.kron(np.linalg.inv(R_spat_init + 0.03 * np.eye(2)), np.eye(N))
        F2_mat = np.kron(np.eye(2), F_mat)
        for it in range(3):
            s_p_est = AH_mat @ pilot_only_af
            res_p = np.concatenate([y_t[r] - H1_hat_f[r] @ s_p_est for r in range(Nr)])
            H1_d_st = np.vstack([H1_hat_f[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            md_f, vd_f, gmi_f, ser_f = soft_qam_step(H1_d_st, res_p, C_f_time_inv, md_f, vd_f, sidx)
            if it < 2:
                x_ref = pilot_only_af.copy()
                x_ref[data_idx] = np.sqrt(Ed) * md_f
                s_ref = AH_mat @ x_ref
                zf_res = np.vstack([F_mat @ (y_t[r] - H1_hat_f[r] @ s_ref) for r in range(Nr)])
                Cinv_freq = np.zeros((2 * N, 2 * N), dtype=complex)
                for k in range(N):
                    win = (k + np.arange(-(wf_opt // 2), wf_opt // 2 + 1)) % N
                    Zs = zf_res[:, win]
                    Rk = (Zs @ Zs.conj().T) / wf_opt + (alp_opt + 0.1 * float(np.mean(vd_f))) * np.eye(2)
                    Cinv_freq[np.ix_([k, N + k], [k, N + k])] = np.linalg.inv(Rk)
                C_f_time_inv = F2_mat.conj().T @ Cinv_freq @ F2_mat
                C_ce_f = np.linalg.inv(np.linalg.inv(C_f_time_inv) + (1.0 - rho_p) * float(np.mean(vd_f)) * np.eye(2 * N))
                H1_hat_f = nomp_simo_whitened(y_st, C_ce_f, x_ref)
        stats["3_FreqPRB_IRC_R1R3"].append((gmi_f * Nd / N, ser_f))

        # --- Scheme 4: Proposed Blind Gauge-Fixed Weyl-Woodbury Subspace Learner + 3 Turbo Iterations ---
        H1_hat_w = nomp_simo_whitened(y_st, C_sp_ce_inv, pilot_only_af)
        md_w, vd_w = np.zeros(Nd, dtype=complex), np.ones(Nd)
        Cz_w = np.kron(R_spat_init, np.eye(N))
        for it in range(3):
            s_p_est = AH_mat @ pilot_only_af
            res_p = np.concatenate([y_t[r] - H1_hat_w[r] @ s_p_est for r in range(Nr)])
            H1_d_st = np.vstack([H1_hat_w[r] @ AH_mat[:, data_idx] * np.sqrt(Ed) for r in range(Nr)])
            C_w_inv = np.linalg.inv(Cz_w + 0.03 * float(np.mean(vd_w) + 0.2) * np.eye(2 * N))
            md_w, vd_w, gmi_w, ser_w = soft_qam_step(H1_d_st, res_p, C_w_inv, md_w, vd_w, sidx)
            if it < 2:
                x_ref = pilot_only_af.copy()
                x_ref[data_idx] = np.sqrt(Ed) * md_w
                s_ref = AH_mat @ x_ref
                z_res_list = [y_t[r] - H1_hat_w[r] @ s_ref for r in range(Nr)]
                eff_floor = sigma2 + (1.0 - rho_p) * float(np.mean(vd_w))
                Cz_w = blind_fit_interferer_H2(z_res_list, eff_floor, K_cand=4)
                C_ce_w = np.linalg.inv(Cz_w + (1.0 - rho_p) * float(np.mean(vd_w)) * np.eye(2 * N))
                H1_hat_w = nomp_simo_whitened(y_st, C_ce_w, x_ref)
        stats["4_BlindWeyl_Proposed"].append((gmi_w * Nd / N, ser_w))

    print(f"=== FULL E2E (Unknown H1, Unknown Data, Unknown Async H2, SIR=0 dB, SNR=18 dB) ===")
    for k, v in stats.items():
        arr = np.array(v)
        print(f"  {k:24s}: NetSE = {np.mean(arr[:,0]):.3f} +/- {np.std(arr[:,0])/np.sqrt(len(arr)):.3f} bit/s/Hz, SER = {np.mean(arr[:,1]):.4f}")
    print(f"Total elapsed: {time.time() - t0:.2f}s")
