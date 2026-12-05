import time
import sys
import numpy as np

sys.path.insert(0, "00_Inbox/AFDM-channel-estimation/ideas/r22/probes")
import p4d_coded_fer_db_gap as p4d
import p4c_blind_marginal_weyl_irc as p4c

t0 = time.time()

N = p4d.N
Nr = p4d.Nr
l_max = p4d.l_max
nu_max = p4d.nu_max
n_idx = p4d.n_idx


def blind_extreme_lag_weyl_em(y_minus_pilot_st, H1_d_st, var_d_vec, sigma2_true, mse_h1_est=0.02, max_K=4):
    """
    Fast, Exact Gauge-Fixed Extreme-Lag Rank-1 SVD + Full-Covariance Woodbury EM Interferer Subspace Estimator:
      1. Build C_base = H1_d diag(var_d) H1_d^H + sig_eff I_{2N}, invert ONCE via Woodbury in O(N Nd^2) = 2 ms!
      2. Project y_rem into desired-free complement: z_p = sig_eff * C_base^{-1} y_rem = [z0; z1].
      3. Compute 2x2 Cyclic Cross-Ambiguity Tensor M(dl, dnu) for dl in {1 .. l_max} across fine FFT Doppler grid!
         Find EXTREME nonzero lag dl* = max {dl >= 1 : max_dnu ||M(dl, dnu)||_F > thresh}!
         By the Extreme-Lag Rank-1 Theorem, ONLY (q_last, q_first) has lag l_{last} - l_{first} = dl*, so:
           E[M(dl*, dnu*)] = c * g_{last} * g_{first}^H  (EXACT RANK 1!)
         Rank-1 SVD gives UNMIXED g_{first} at gauge (0, 0) AND UNMIXED g_{last} at (dl*, dnu*)!
      4. Add any intermediate path at dl in {0 .. dl*} via whitened residual correlation, then run 5 EXACT
         Woodbury EM steps (retaining FULL S_inv[col_q2, col_q1] off-diagonal covariance!) + 1D quadratic Doppler polish!
    """
    L_virt = N + l_max  # exact support of [0 .. l_max] relative to gauge l_first = 0!
    sig_eff = max(sigma2_true + mse_h1_est, 1e-4)

    # Fast Woodbury inverse of C_base = H1_d diag(var_d) H1_d^H + sig_eff I_{2N}:
    sv = np.sqrt(np.maximum(var_d_vec, 0.0))
    A_des = H1_d_st * sv[None, :]  # (2N, Nd)
    # C_base^{-1} = (1/sig_eff) [ I - A_des (sig_eff I_Nd + A_des^H A_des)^{-1} A_des^H ]
    K_des = sig_eff * np.eye(A_des.shape[1]) + A_des.conj().T @ A_des
    B_inv = (np.eye(2 * N, dtype=complex) - A_des @ np.linalg.solve(K_des, A_des.conj().T)) / sig_eff
    B_inv = 0.5 * (B_inv + B_inv.conj().T)
    B_inv_y = B_inv @ y_minus_pilot_st

    # Projected interference-only proxy z_p = sig_eff * B_inv_y (lives cleanly in ker(H1_d^H)!):
    z0 = sig_eff * B_inv_y[:N]
    z1 = sig_eff * B_inv_y[N:]
    frac_keep = max(float(np.real(np.trace(B_inv)) * sig_eff) / (2.0 * N), 0.25)

    # Compute 2x2 Cyclic Cross-Ambiguity M(dl, dnu) via zero-padded FFT of length 4*N (resolution 0.25/4 = 0.25 bin -> 1024-pt FFT = 0.25 bin!)
    N_fft = 1024
    f_bins = np.fft.fftfreq(N_fft) * N  # normalized Doppler in cycles per N samples!
    valid_f = np.where(np.abs(f_bins) <= 2.0 * nu_max + 0.5)[0]

    lag_peaks = {}
    noise_ref_list = []
    for dl in range(1, l_max + 1):
        # Valid non-wrapping overlap n in [dl .. N-1]:
        idx_n = np.arange(dl, N)
        # M_{r1, r2}(dl, f) = (1/N) sum_{n=dl}^{N-1} z_{r1}[n] * conj(z_{r2}[n - dl]) * exp(+j 2pi f n / N)
        # Note exp(+j 2pi f n / N) is N * IFFT! Use conj inside FFT or direct ifft:
        M_f = np.zeros((len(valid_f), 2, 2), dtype=complex)
        for r1, za in enumerate([z0, z1]):
            for r2, zb in enumerate([z0, z1]):
                prod = np.zeros(N_fft, dtype=complex)
                prod[idx_n] = za[idx_n] * np.conj(zb[idx_n - dl])
                # sum_n prod[n] exp(+j 2pi k n / N_fft) = N_fft * ifft(prod)[k]
                spec = (N_fft / (len(idx_n) * frac_keep)) * np.fft.ifft(prod)
                M_f[:, r1, r2] = spec[valid_f]
        frob2 = np.sum(np.abs(M_f) ** 2, axis=(1, 2))
        pk_i = int(np.argmax(frob2))
        med_noise = float(np.median(frob2))
        noise_ref_list.append(med_noise)
        lag_peaks[dl] = (float(frob2[pk_i]), float(f_bins[valid_f[pk_i]]), M_f[pk_i], med_noise)

    # Total zero-lag spatial covariance R(0,0):
    Z_stack = np.vstack([z0, z1])
    R00 = (Z_stack @ Z_stack.conj().T) / (N * frac_keep) - sig_eff * np.eye(2)
    ev0, U0 = np.linalg.eigh(0.5 * (R00 + R00.conj().T))
    tot_int_p = max(float(np.sum(np.maximum(ev0, 0.0))), 1e-2)

    # Find EXTREME significant lag dl* = largest dl in {l_max .. 1} with peak > 5.5 * med_noise:
    dl_star = 0
    for dl in range(l_max, 0, -1):
        pk_val, dnu_star, M_mat, med_n = lag_peaks[dl]
        if pk_val > 5.5 * max(med_n, 1e-8):
            dl_star = dl
            break

    if dl_star > 0:
        _, dnu_star, M_star, _ = lag_peaks[dl_star]
        # Rank-1 SVD of M(dl*, dnu*) = u_last * s1 * v_first^H!!
        U_m, S_m, Vh_m = np.linalg.svd(M_star)
        u_last = U_m[:, 0]
        v_first = Vh_m[0, :].conj()
        amp_pair = np.sqrt(max(S_m[0], 1e-3))
        paths = [
            (0, 0.0, amp_pair * v_first),
            (dl_star, dnu_star, amp_pair * u_last),
        ]
    else:
        # All interferer paths share same delay dl=0! Check dl=0 Doppler separation or rank-1:
        g_init = U0[:, -1] * np.sqrt(max(ev0[-1], 1e-2))
        paths = [(0, 0.0, g_init)]

    def build_H2(p_list):
        H0 = np.zeros((N, L_virt), dtype=complex)
        H1 = np.zeros((N, L_virt), dtype=complex)
        for l_r, nu_r, gv in p_list:
            col = n_idx + l_max - l_r  # valid for l_r in [0 .. l_max]!
            dop = np.exp(-1j * 2.0 * np.pi * nu_r * n_idx / N)
            H0[n_idx, col] += gv[0] * dop
            H1[n_idx, col] += gv[1] * dop
        return np.vstack([H0, H1])

    B_blocks = [[B_inv[r1 * N : (r1 + 1) * N, r2 * N : (r2 + 1) * N] for r2 in range(2)] for r1 in range(2)]
    by_blocks = [B_inv_y[:N], B_inv_y[N:]]
    quad_base = float(np.real(np.vdot(y_minus_pilot_st, B_inv_y)))

    def exact_em_refine(p_list, n_em=4):
        p_cur = list(p_list)
        for _ in range(n_em):
            H_all = build_H2(p_cur)
            BH_all = B_inv @ H_all
            S_all = np.eye(L_virt, dtype=complex) + H_all.conj().T @ BH_all
            S_inv = np.linalg.inv(0.5 * (S_all + S_all.conj().T))
            mu_s = S_inv @ (H_all.conj().T @ B_inv_y)

            K_p = len(p_cur)
            cols_p = [n_idx + l_max - p[0] for p in p_cur]
            dops_p = [np.exp(-1j * 2.0 * np.pi * p[1] * n_idx / N) for p in p_cur]
            Mat_g = np.zeros((2 * K_p, 2 * K_p), dtype=complex)
            Rhs_g = np.zeros(2 * K_p, dtype=complex)
            for q1 in range(K_p):
                u_m1 = dops_p[q1] * mu_s[cols_p[q1]]
                Rhs_g[2 * q1] = np.vdot(u_m1, by_blocks[0])
                Rhs_g[2 * q1 + 1] = np.vdot(u_m1, by_blocks[1])
                for q2 in range(K_p):
                    Es_21 = np.outer(mu_s[cols_p[q2]], np.conj(mu_s[cols_p[q1]])) + S_inv[np.ix_(cols_p[q2], cols_p[q1])]
                    W_21_T = ((dops_p[q2][:, None] * Es_21) * np.conj(dops_p[q1])[None, :]).T
                    for r1 in range(2):
                        for r2 in range(2):
                            Mat_g[2 * q1 + r1, 2 * q2 + r2] = np.sum(B_blocks[r1][r2] * W_21_T)
            g_sol = np.linalg.solve(Mat_g + 1e-5 * np.eye(2 * K_p), Rhs_g)
            p_cur = [(p_cur[q][0], p_cur[q][1], np.array([g_sol[2 * q], g_sol[2 * q + 1]])) for q in range(K_p)]

            # Fast 1-step Newton/quadratic Doppler refinement on q >= 1 using posterior mean mu_s!
            # Expected log-likelihood wrt nu_q maximizes Re( sum_n conj(g_q^H r_{-q}[n]) * mu_s[col_q[n]] * e^{-j 2pi nu_q n/N} )
            # where r_{-q} = B_inv_y - B_inv sum_{q'!=q} H_{q'} mu_s!
            H_new = build_H2(p_cur)
            BH_new = B_inv @ H_new
            w_tot = B_inv_y - BH_new @ mu_s  # C_tot^{-1} y!
            for q in range(1, K_p):
                lq, nuq, gq = p_cur[q]
                col_q = cols_p[q]
                # Add back path q's contribution to w_tot:
                u_q_vec = np.concatenate([gq[0] * dops_p[q] * mu_s[col_q], gq[1] * dops_p[q] * mu_s[col_q]])
                w_no_q = w_tot + B_inv @ u_q_vec
                c_n = (np.conj(gq[0]) * w_no_q[:N] + np.conj(gq[1]) * w_no_q[N:]) * np.conj(mu_s[col_q])
                # 9-point local grid around nuq (pure 9x256 dot product -> 0.02 ms, ZERO Cholesky!):
                f_loc = np.linspace(nuq - 0.08, nuq + 0.08, 9)
                scores_f = np.real(np.exp(-1j * 2.0 * np.pi * f_loc[:, None] * n_idx[None, :] / N) @ c_n)
                p_cur[q] = (lq, float(f_loc[int(np.argmax(scores_f))]), gq)
        return p_cur

    paths = exact_em_refine(paths, n_em=4)

    # Add up to (max_K - len(paths)) middle paths in [0 .. max(dl_star, l_max)] via whitened residual correlation!
    dnu_grid = np.linspace(-2.0 * nu_max, 2.0 * nu_max, 49)
    E_dnu = np.exp(1j * 2.0 * np.pi * dnu_grid[:, None] * n_idx[None, :] / N)

    def calc_nll(p_list):
        Hm = build_H2(p_list)
        S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ (B_inv @ Hm)
        Ls = np.linalg.cholesky(0.5 * (S + S.conj().T))
        v = np.linalg.solve(Ls, Hm.conj().T @ B_inv_y)
        return 2.0 * float(np.sum(np.log(np.real(np.diag(Ls))))) + quad_base - float(np.real(np.vdot(v, v)))

    cur_nll = calc_nll(paths)
    max_lag_search = dl_star if dl_star > 0 else l_max
    while len(paths) < max_K:
        Hm = build_H2(paths)
        BH = B_inv @ Hm
        S = np.eye(L_virt, dtype=complex) + Hm.conj().T @ BH
        mu_s = np.linalg.solve(0.5 * (S + S.conj().T), Hm.conj().T @ B_inv_y)
        w_res = B_inv_y - BH @ mu_s
        w0, w1 = w_res[:N], w_res[N:]

        best_sc = -1.0
        best_cand = None
        for l_r in range(0, max_lag_search + 1):
            col = n_idx + l_max - l_r
            s_sh = np.conj(mu_s[col])
            c0 = E_dnu @ (w0 * s_sh)
            c1_v = E_dnu @ (w1 * s_sh)
            sc = np.abs(c0) ** 2 + np.abs(c1_v) ** 2
            # Mask out already-selected (l_r, nu_r) within 0.25 bin so we don't duplicate an existing path!
            for lp_ex, nup_ex, _ in paths:
                if lp_ex == l_r:
                    sc[np.abs(dnu_grid - nup_ex) < 0.25] = -1.0
            idx = int(np.argmax(sc))
            if sc[idx] > best_sc:
                best_sc = float(sc[idx])
                gv = np.array([c0[idx], c1_v[idx]])
                gv = 0.35 * np.sqrt(tot_int_p) * gv / max(np.linalg.norm(gv), 1e-12)
                best_cand = (l_r, float(dnu_grid[idx]), gv)

        if best_cand is None:
            break
        cand_paths = exact_em_refine(paths + [best_cand], n_em=3)
        new_nll = calc_nll(cand_paths)
        if new_nll < cur_nll - 2.5:  # BIC/AIC penalty for 6 real parameters
            paths = cand_paths
            cur_nll = new_nll
        else:
            break

    paths = exact_em_refine(paths, n_em=3)
    H2_hat = build_H2(paths)
    return H2_hat @ H2_hat.conj().T + sigma2_true * np.eye(2 * N)


if __name__ == "__main__":
    # Quick 20-frame paired E2E LDPC test comparing GivenPrior_H2 vs BlindWeyl_v2 vs Strongest Prior-Free ST_FIR_IRC!
    sigma2 = 1.0
    P_int = 10.0 ** (15.0 / 10.0)
    rho_p = 0.15
    n_frames = 20

    for snr_db in [11.0, 12.0, 13.0, 14.0, 15.0, 16.0]:
        P_des = 10.0 ** (snr_db / 10.0)
        sig2_norm = sigma2 / P_des
        Pint_norm = P_int / P_des
        Ep_norm = rho_p * N
        Ed_norm = ((1.0 - rho_p) * N) / p4d.Nd

        fer = {"GivenPrior": 0, "BlindWeyl_v2": 0, "ST_FIR_IRC": 0}
        ber = {"GivenPrior": 0.0, "BlindWeyl_v2": 0.0, "ST_FIR_IRC": 0.0}

        for fr in range(n_frames):
            H1_t = p4c.make_desired_channel(np.random.default_rng(1000 + fr))
            H2_lin, z_int = p4c.make_async_interferer(np.random.default_rng(2000 + fr), Pint_norm)
            rng_w = np.random.default_rng(3000 + fr)
            w_t = [np.sqrt(sig2_norm / 2.0) * (rng_w.standard_normal(N) + 1j * rng_w.standard_normal(N)) for _ in range(Nr)]

            info = np.random.default_rng(4000 + fr).integers(0, 2, size=p4d.K_CW, dtype=np.uint8)
            cw = p4d.ldpc_encode(info)
            sidx = (cw.reshape(p4d.Nd, 4)[:, 0] << 3) | (cw.reshape(p4d.Nd, 4)[:, 1] << 2) | (cw.reshape(p4d.Nd, 4)[:, 2] << 1) | cw.reshape(p4d.Nd, 4)[:, 3]

            x1_af = np.zeros(N, dtype=complex)
            x1_af[p4d.pilot_pos] = np.sqrt(Ep_norm)
            x1_af[p4d.data_idx] = np.sqrt(Ed_norm) * p4d.QAM16[sidx]
            s1_t = p4d.AH_mat @ x1_af
            pilot_only_af = np.zeros(N, dtype=complex)
            pilot_only_af[p4d.pilot_pos] = np.sqrt(Ep_norm)
            s_p = p4d.AH_mat @ pilot_only_af

            y_t = [H1_t[r] @ s1_t + z_int[r] + w_t[r] for r in range(Nr)]
            y_st = np.concatenate(y_t)
            H2_full = np.vstack(H2_lin)
            Cz_true = Pint_norm * (H2_full @ H2_full.conj().T) + sig2_norm * np.eye(2 * N)

            # 1. GivenPrior_H2 (same noise regularizer sig2_norm + 0.01 as BlindWeyl_v2!)
            H1_gp = p4c.nomp_pilot_window_whitened(y_st, Cz_true, pilot_only_af)
            md, vd, lpri = np.zeros(p4d.Nd, dtype=complex), np.ones(p4d.Nd), np.zeros(p4d.N_CW)
            for it in range(3):
                res_p = np.concatenate([y_t[r] - H1_gp[r] @ s_p for r in range(Nr)])
                H1_d = np.vstack([H1_gp[r] @ p4d.AH_mat[:, p4d.data_idx] * np.sqrt(Ed_norm) for r in range(Nr)])
                llrs = p4d.lmmse_demap_llrs(H1_d, res_p, Cz_true + 0.008 * np.eye(2 * N), md, vd, lpri)
                hcw, _, lext, ok = p4d.ldpc_bp_decode(llrs, n_iter=18)
                if ok:
                    break
                lpri = 0.7 * lext
                md, vd = p4d.bits_llr_to_qam_prior(lpri)
            e_gp = int(np.sum(hcw[:p4d.K_CW] != info))
            fer["GivenPrior"] += int(e_gp > 0)
            ber["GivenPrior"] += e_gp / p4d.K_CW

            # 2. BlindWeyl_v2 (2 pre-decoding alternating projections H1 <-> Cz_w so H1_0 bias vanishes BEFORE decoding!)
            y_af_r = [p4d.A_mat @ y_t[r] for r in range(Nr)]
            Yg_op = np.vstack([y_af_r[0][p4d.obs_p_af], y_af_r[1][p4d.obs_p_af]])
            quiet = np.argsort(np.sum(np.abs(Yg_op) ** 2, axis=0))[:20]
            R_sp0 = (Yg_op[:, quiet] @ Yg_op[:, quiet].conj().T) / len(quiet) + sig2_norm * np.eye(2)
            H1_w = p4c.nomp_pilot_window_whitened(y_st, np.kron(R_sp0, np.eye(N)), pilot_only_af)
            for pre_it in range(2):
                res_p0 = np.concatenate([y_t[r] - H1_w[r] @ s_p for r in range(Nr)])
                H1_d0 = np.vstack([H1_w[r] @ p4d.AH_mat[:, p4d.data_idx] * np.sqrt(Ed_norm) for r in range(Nr)])
                mse_h = 0.04 if pre_it == 0 else 0.01
                Cz_w = blind_extreme_lag_weyl_em(res_p0, H1_d0, np.ones(p4d.Nd), sig2_norm, mse_h1_est=mse_h, max_K=4)
                H1_w = p4c.nomp_pilot_window_whitened(y_st, Cz_w, pilot_only_af)

            md, vd, lpri = np.zeros(p4d.Nd, dtype=complex), np.ones(p4d.Nd), np.zeros(p4d.N_CW)
            for it in range(3):
                res_p = np.concatenate([y_t[r] - H1_w[r] @ s_p for r in range(Nr)])
                H1_d = np.vstack([H1_w[r] @ p4d.AH_mat[:, p4d.data_idx] * np.sqrt(Ed_norm) for r in range(Nr)])
                llrs = p4d.lmmse_demap_llrs(H1_d, res_p, Cz_w + 0.008 * np.eye(2 * N), md, vd, lpri)
                hcw_w, _, lext_w, ok_w = p4d.ldpc_bp_decode(llrs, n_iter=18)
                if ok_w:
                    break
                lpri = 0.7 * lext_w
                md, vd = p4d.bits_llr_to_qam_prior(lpri)
                if it == 0:
                    rem_k = res_p - H1_d @ md
                    Cz_w = blind_extreme_lag_weyl_em(rem_k, H1_d, vd, sig2_norm, mse_h1_est=0.008, max_K=4)
                    H1_w = p4c.nomp_pilot_window_whitened(y_st, Cz_w, pilot_only_af)
            e_w = int(np.sum(hcw_w[:p4d.K_CW] != info))
            fer["BlindWeyl_v2"] += int(e_w > 0)
            ber["BlindWeyl_v2"] += e_w / p4d.K_CW

            # 3. Strongest Prior-Free Baseline: ST_FIR_IRC + 3 R3 LDPC-Turbo iterations
            hat_st, _ = p4d.run_turbo_coded_arm("ST_FIR_IRC", y_t, y_st, pilot_only_af, s_p, Ed_norm, sig2_norm)
            e_st = int(np.sum(hat_st != info))
            fer["ST_FIR_IRC"] += int(e_st > 0)
            ber["ST_FIR_IRC"] += e_st / p4d.K_CW

        print(
            f"SNR={snr_db:4.1f}dB (SIR={snr_db-15.0:+4.1f}dB): "
            f"GivenPrior={fer['GivenPrior']:2d}/{n_frames}({ber['GivenPrior']/n_frames:.3f}) | "
            f"BlindWeyl_v2={fer['BlindWeyl_v2']:2d}/{n_frames}({ber['BlindWeyl_v2']/n_frames:.3f}) | "
            f"ST_FIR_IRC={fer['ST_FIR_IRC']:2d}/{n_frames}({ber['ST_FIR_IRC']/n_frames:.3f})",
            flush=True,
        )
    print(f"Elapsed: {time.time() - t0:.2f}s")
