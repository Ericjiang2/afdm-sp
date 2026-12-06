#!/usr/bin/env python3
"""Round 25 Step 1 Diagnostic Script for Card I-20261205-h05:
Why does zero-self-interference HalfDuplex_TridiagUL exhibit FER ~ 0.99 (BER ~ 0.11) at UL SNR = {16, 19, 22} dB
under f3dB_BS = 15 kHz (Keskin 4*pi convention), whereas Full-Duplex + Prop_MultiLag_CrossLink achieves 0.31 / 0.10 / 0.02?

STRICT RULE COMPLIANCE (prompts/round-25.md Step 1):
  - Uses ONLY dev seed = 20261220 (never touches holdout 20269901 or holdout2 20279901).
  - Budget << 1 CPU core-hour (~0.15 core-hours on deinlab).
  - Imports the exact frozen physics & blind_ul_tridiag_rx logic from ideas/l2/l2_h05_fd_isac_common_lo.py
    and runs 6 controlled diagnostic arms + intra-symbol Brownian excursion statistics across {16, 19, 22} dB.
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import sys
import json
import time
import argparse
import subprocess
import numpy as np
from scipy.linalg import solveh_banded, solve_triangular

# Add ideas/l2 to path to reuse exact helper functions without duplication
THIS_DIR = os.path.dirname(os.path.abspath(__file__))
L2_DIR = os.path.abspath(os.path.join(THIS_DIR, "..", "l2"))
sys.path.insert(0, L2_DIR)

import l2_h05_fd_isac_common_lo as l2


DIAG_ARMS = [
    "HD_AsIs_4iter_DemapSoft",
    "HD_12iter_DemapSoft",
    "HD_8iter_CodedViterbiTurbo",
    "HD_With8TimePTRS_SameRate",
    "HD_GenieBSLO_1kHzUEOnly",
    "FD_KeskinDomTap_4iter",
    "FD_KeskinDomTap_12iter",
    "FD_Prop_4iter_AsIs",
    "FD_Prop_12iter",
]


def run_diag_shard(snr_ul_db, trial_indices, base_seed, r1_cfg):
    N, Ncp, M, M_R, osr = 256, 32, 16, 8, 4
    Nsym = N + Ncp
    Ntot = M * Nsym
    Ts = 1.0 / 15.36e6
    dt = Ts / osr
    f3db_bs_true = 15e3

    ul_tap_lags = np.arange(-2, 7)
    n_ul_taps = len(ul_tap_lags)
    c1 = 3.0 / (2.0 * N)
    c2 = 1.0 / (2.0 * N * np.pi)
    A_mod = l2.make_daft(N, c1, c2)
    AH_mod = A_mod.conj().T
    step_l = 3
    obs_win = np.array([(idx_o % N) for idx_o in range(-6 * step_l - 1, 2 * step_l + 2)], dtype=int)
    guard_mask = np.zeros(N, dtype=bool)
    for idx_g in range(-25, 26):
        guard_mask[idx_g % N] = True
    data_idx = np.where(~guard_mask)[0]
    N_data = len(data_idx)
    n_coded_bits = N_data * M * 4
    n_info_bits = n_coded_bits // 2 - 6

    rng_int = np.random.default_rng(999)
    interleaver = rng_int.permutation(n_coded_bits)
    deinterleaver = np.argsort(interleaver)
    n_loc = np.arange(N)

    def mod_symbols(X_grid):
        cols = X_grid.shape[1]
        out = np.zeros(cols * Nsym, dtype=complex)
        n_cp = np.arange(-Ncp, 0)
        cpp_phase = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp))
        S_mat = AH_mod @ X_grid
        for m in range(cols):
            s = S_mat[:, m]
            out[m * Nsym : m * Nsym + Ncp] = s[N - Ncp :] * cpp_phase
            out[m * Nsym + Ncp : (m + 1) * Nsym] = s
        return out

    def cpp_factor(n_arr, l_val):
        res = np.ones(len(n_arr), dtype=complex)
        low = (n_arr - l_val) < 0
        high = (n_arr - l_val) >= N
        if np.any(low):
            res[low] = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_arr[low] - l_val)))
        if np.any(high):
            res[high] = np.exp(+1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_arr[high] - l_val - N)))
        return res

    def build_pilot_basis(x_pilot_vec):
        s_p = AH_mod @ x_pilot_vec
        return np.column_stack([A_mod @ (s_p[(n_loc - l_p) % N] * cpp_factor(n_loc, l_p)) for l_p in ul_tap_lags])

    rng_p = np.random.default_rng(777)
    X_pilot_tmpl = np.zeros((N, M), dtype=complex)
    X_pilot_tmpl[0, :] = np.sqrt(N - N_data) * np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=M))
    B_pilot_per_sym = [build_pilot_basis(X_pilot_tmpl[:, m]) for m in range(M)]

    AD = AH_mod[:, data_idx]
    AD_lags = np.zeros((n_ul_taps, N, N_data), dtype=complex)
    for idx_t, l_p in enumerate(ul_tap_lags):
        AD_lags[idx_t] = cpp_factor(n_loc, l_p)[:, None] * AD[(n_loc - l_p) % N, :]
    Cross_AD = np.zeros((n_ul_taps, n_ul_taps, N_data, N_data), dtype=complex)
    for i1 in range(n_ul_taps):
        for i2 in range(n_ul_taps):
            Cross_AD[i1, i2] = AD_lags[i1].conj().T @ AD_lags[i2]

    L_lead = Nsym
    L_tail = Nsym
    M_len = L_lead + Ntot + L_tail
    n_idx = np.arange(L_lead, L_lead + Ntot)
    pre_lags = np.arange(-6, 0)
    pos_lags = np.arange(0, 27)
    fir_lags = np.arange(-6, 27)
    L_max_pos = int(pos_lags[-1])

    P_ul = 10 ** (snr_ul_db / 10.0)
    P_clut = 10 ** (40.0 / 10.0)
    P_tgt = 10 ** (-16.5 / 10.0)
    pa_evm_dbc = -38.0
    adc_bits = 12
    sigma2_w_sim = 1.0

    sig2_bs_dt_true = 4.0 * np.pi * f3db_bs_true * dt
    sig2_ue_dt_true = 4.0 * np.pi * 1.0e3 * dt
    sig2_bs_1x_rx = 4.0 * np.pi * f3db_bs_true * Ts
    sig2_ue_1x_rx = 4.0 * np.pi * 1.0e3 * Ts
    sig2_ul_prior = sig2_bs_1x_rx + sig2_ue_1x_rx
    rho_bs_rx = 1.0

    ab_ul_tri = np.zeros((2, N))
    ab_ul_tri[0, 1:] = -1.0 / sig2_ul_prior
    ab_ul_tri[1, :] = 2.0 / sig2_ul_prior
    ab_ul_tri[1, 0] = 1.0 / sig2_ul_prior + 1e-3
    ab_ul_tri[1, -1] = 1.0 / sig2_ul_prior

    # 8 equispaced intra-symbol PT-RS anchor positions (every 32 samples: 16, 48, ..., 240)
    ptrs_pos = np.arange(16, N, 32)  # 8 positions inside [0..255]

    out = {
        "fer": {a: [] for a in DIAG_ARMS},
        "ber": {a: [] for a in DIAG_ARMS},
        "max_sym_span_deg": [],
        "mean_sym_span_deg": [],
        "min_sym_cpe_coh": [],
        "hd_bad_syms_gt15pct_ber": [],
        "prop_resid_bs_std_deg": [],
    }

    for tr_idx in trial_indices:
        # EXACT same RNG sequence as l2_h05_fd_isac_common_lo.py!
        rng = np.random.default_rng(base_seed + tr_idx * 10007)
        X_dl_3 = l2.CONST_16QAM[rng.integers(0, 16, size=(N, M + 2))]
        x_dl_raw_1x = mod_symbols(X_dl_3)
        x_dl_raw_4x = l2.tx_dac_rrc(x_dl_raw_1x, osr=osr)
        act_4x_sl = slice(L_lead * osr, (L_lead + Ntot) * osr)
        dl_scale = 1.0 / np.sqrt(float(np.mean(np.abs(x_dl_raw_4x[act_4x_sl]) ** 2)))
        x_dl_1x = x_dl_raw_1x * dl_scale
        x_dl_4x = x_dl_raw_4x * dl_scale

        raw_d3 = x_dl_4x * (np.abs(x_dl_4x) ** 2 - 1.0)
        p_d3 = float(np.mean(np.abs(raw_d3[act_4x_sl]) ** 2)) + 1e-15
        x_tx_4x = x_dl_4x + np.sqrt((10 ** (pa_evm_dbc / 10.0)) / p_d3) * np.exp(1j * 0.4) * raw_d3

        M_up = M_len * osr
        phi_bs_4x = l2.generate_oscillator_phase(rng, M_up, sig2_bs_dt_true, pll_floop_hz=0.0, dt=dt)
        phi_bs_1x = phi_bs_4x[::osr]
        phi_ue_4x = l2.generate_oscillator_phase(rng, M_up, sig2_ue_dt_true, pll_floop_hz=0.0, dt=dt)
        phi_ue_1x = phi_ue_4x[::osr]

        Q_c = 9
        taus_clut_ts = np.concatenate([
            [0.20],
            np.sort(np.linspace(2.0, 20.2, Q_c - 1) + rng.uniform(-0.55, 0.55, size=Q_c - 1)),
        ])
        pow_raw = np.exp(-0.11 * np.arange(Q_c))
        pow_clut = P_clut * pow_raw / np.sum(pow_raw)
        thetas_c = np.linspace(-1.15, 1.15, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)
        Y_clut_4x = np.zeros((M_R, M_up), dtype=complex)
        for q_i in range(Q_c):
            tau_4x = taus_clut_ts[q_i] * osr
            amp_q = np.sqrt(pow_clut[q_i] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal())
            vec_q = amp_q * l2.ula_steering(M_R, thetas_c[q_i])
            sh_q = l2.shift_4x_cubic(x_tx_4x, tau_4x)
            idx_f = np.arange(M_up) - tau_4x
            i0 = np.clip(np.floor(idx_f).astype(int), 0, M_up - 1)
            i1 = np.clip(i0 + 1, 0, M_up - 1)
            fr = idx_f - np.floor(idx_f)
            phi_del = (1.0 - fr) * phi_bs_4x[i0] + fr * phi_bs_4x[i1]
            Y_clut_4x += vec_q[:, None] * (sh_q * np.exp(1j * (phi_del - phi_bs_4x)))[None, :]
        Y_clut = np.array([l2.rx_adc_lpf_decim(Y_clut_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        B_pre = np.column_stack([x_dl_1x[n_idx - l] for l in pre_lags])
        X_fir = np.column_stack([x_dl_1x[n_idx - l] for l in fir_lags])
        X_fir_pinv = np.linalg.pinv(X_fir)

        tau_tgt_ts = float(rng.uniform(8.0, 19.8))
        nu_tgt_cpi = float(rng.choice([-1, 1]) * rng.uniform(0.85, 1.95))
        theta_tgt = float(rng.uniform(-0.85, 0.85))
        a_tgt = l2.ula_steering(M_R, theta_tgt)
        alpha_tgt = np.sqrt(P_tgt) * np.exp(1j * rng.uniform(0, 2 * np.pi))
        tau_t4 = tau_tgt_ts * osr
        idx_ft = np.arange(M_up) - tau_t4
        i0t = np.clip(np.floor(idx_ft).astype(int), 0, M_up - 1)
        i1t = np.clip(i0t + 1, 0, M_up - 1)
        fr_t = idx_ft - np.floor(idx_ft)
        phi_del_t = (1.0 - fr_t) * phi_bs_4x[i0t] + fr_t * phi_bs_4x[i1t]
        dop_4x = np.exp(1j * 2 * np.pi * nu_tgt_cpi * (np.arange(M_up) - L_lead * osr) / (Ntot * osr))
        sig_t_1x = l2.rx_adc_lpf_decim(l2.shift_4x_cubic(x_tx_4x, tau_t4) * dop_4x * np.exp(1j * (phi_del_t - phi_bs_4x)), osr=osr)[n_idx]
        Y_tgt = alpha_tgt * a_tgt[:, None] * sig_t_1x[None, :]

        X_ul_prev = l2.CONST_16QAM[rng.integers(0, 16, size=(N, 1))]
        X_ul_next = l2.CONST_16QAM[rng.integers(0, 16, size=(N, 1))]
        info_bits = rng.integers(0, 2, size=n_info_bits)
        coded_bits = l2.conv_encode(info_bits)
        inter_bits = coded_bits[interleaver].reshape(N_data, M, 4)
        sym_idx_ul = (inter_bits[:, :, 0] << 3) | (inter_bits[:, :, 1] << 2) | (inter_bits[:, :, 2] << 1) | inter_bits[:, :, 3]
        X_ul = X_pilot_tmpl.copy()
        X_ul[data_idx, :] = l2.CONST_16QAM[sym_idx_ul]
        s_ul_raw_1x = np.concatenate([mod_symbols(X_ul_prev), mod_symbols(X_ul), mod_symbols(X_ul_next)])
        s_ul_raw_4x = l2.tx_dac_rrc(s_ul_raw_1x, osr=osr)
        ul_scale = 1.0 / np.sqrt(float(np.mean(np.abs(s_ul_raw_4x[act_4x_sl]) ** 2)))
        s_ul_4x = (s_ul_raw_4x * ul_scale) * np.exp(1j * phi_ue_4x)
        B_pilot_scaled = [bp * ul_scale for bp in B_pilot_per_sym]
        AD_lags_scaled = AD_lags * ul_scale
        AD_lags_H_2d = np.transpose(AD_lags_scaled.conj(), (2, 0, 1)).reshape(N_data, n_ul_taps * N)
        Cross_AD_scaled = Cross_AD * (ul_scale**2)
        Cross_AD_flat = Cross_AD_scaled.reshape(n_ul_taps * n_ul_taps, N_data * N_data)

        ul_taus_ts = np.array([0.20, float(rng.uniform(1.1, 2.2)), float(rng.uniform(2.5, 3.6))])
        ul_dops = rng.uniform(-0.052, 0.052, size=3)
        thetas_ul = rng.uniform(-0.9, 0.9, size=3)
        gains_ul = np.sqrt(P_ul / 6.0) * (rng.standard_normal(3) + 1j * rng.standard_normal(3))
        Y_ul_4x = np.zeros((M_R, M_up), dtype=complex)
        for p_i in range(3):
            a_p = gains_ul[p_i] * l2.ula_steering(M_R, thetas_ul[p_i])
            dop_u4 = np.exp(1j * 2 * np.pi * ul_dops[p_i] * (np.arange(M_up) - L_lead * osr) / (N * osr))
            Y_ul_4x += a_p[:, None] * (l2.shift_4x_cubic(s_ul_4x, ul_taus_ts[p_i] * osr) * dop_u4 * np.exp(-1j * phi_bs_4x))[None, :]
        Y_ul = np.array([l2.rx_adc_lpf_decim(Y_ul_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        W_noise = np.sqrt(sigma2_w_sim / 2.0) * (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot)))
        Y_frame = l2.quantize_adc(Y_clut + Y_tgt + Y_ul + W_noise, n_bits=adc_bits)
        Y_hd_rx = l2.quantize_adc(Y_ul + W_noise, n_bits=adc_bits)

        # Measure true intra-symbol total phase walk (phi_ue - phi_bs) across the M=16 symbols!
        phi_tot_act = phi_ue_1x[n_idx] - phi_bs_1x[n_idx]
        spans_deg = []
        cpe_cohs = []
        for m in range(M):
            ph_m = phi_tot_act[m * Nsym + Ncp : (m + 1) * Nsym]
            spans_deg.append(float(np.degrees(np.max(ph_m) - np.min(ph_m))))
            cpe_cohs.append(float(np.abs(np.mean(np.exp(1j * ph_m))) ** 2))
        out["max_sym_span_deg"].append(float(np.max(spans_deg)))
        out["mean_sym_span_deg"].append(float(np.mean(spans_deg)))
        out["min_sym_cpe_coh"].append(float(np.min(cpe_cohs)))

        def blind_ul_step(Y_in, phi_bs_est, prev_X_soft=None, prev_total_phase_sym=None, init_theta_sym=None):
            Y_derot = Y_in * np.exp(1j * phi_bs_est)[None, :]
            H_hat = np.zeros((M, M_R, n_ul_taps), dtype=complex)
            if prev_total_phase_sym is not None:
                theta_sym = np.zeros((M, N))
                for m in range(M):
                    theta_sym[m] = phi_bs_est[m * Nsym + Ncp : (m + 1) * Nsym] - prev_total_phase_sym[m]
            elif init_theta_sym is not None:
                theta_sym = init_theta_sym.copy()
            else:
                theta_sym = np.zeros((M, N))

            pilot_res_list = []
            if prev_X_soft is not None:
                s_soft_frame = mod_symbols(prev_X_soft) * ul_scale
                s_pad = np.pad(s_soft_frame, (10, 10), mode="edge")

            for m in range(M):
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
                Ym_mod = Ym_td @ A_mod.T
                Y_obs = Ym_mod[:, obs_win]
                B_obs = B_pilot_scaled[m][obs_win, :]
                gram_b = B_obs.conj().T @ B_obs + 1e-4 * np.eye(n_ul_taps)
                H_m = (np.linalg.solve(gram_b, B_obs.conj().T @ Y_obs.T)).T
                H_hat[m] = H_m
                pilot_res_list.append(Y_obs - H_m @ B_obs.T)

            R_pil = np.hstack(pilot_res_list)
            dof = max(1, R_pil.shape[1] - n_ul_taps * M)
            Sigma_raw = (R_pil @ R_pil.conj().T) / dof
            tr_mean = max(float(np.real(np.trace(Sigma_raw)) / M_R), 1e-4)
            Sigma_hat = 0.80 * Sigma_raw + 0.20 * tr_mean * np.eye(M_R)
            eig_vals, eig_vecs = np.linalg.eigh(Sigma_hat)
            eig_vals = np.maximum(eig_vals, 1e-4 * tr_mean)
            Sigma_ul_inv = (eig_vecs * (1.0 / eig_vals)[None, :]) @ eig_vecs.conj().T
            W_whiten = (eig_vecs * (1.0 / np.sqrt(eig_vals))[None, :]) @ eig_vecs.conj().T

            if prev_X_soft is not None:
                res_dd_list = []
                int_mask = np.ones(N, dtype=float)
                int_mask[:2] = 0.0
                int_mask[-2:] = 0.0
                for m in range(M):
                    Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
                    base_m = 10 + m * Nsym + Ncp + n_loc
                    B_td = np.column_stack([s_pad[base_m - l_p] for l_p in ul_tap_lags])
                    B_td_w = B_td * int_mask[:, None]
                    gram_b = B_td_w.conj().T @ B_td_w + 1e-3 * np.eye(n_ul_taps)
                    th_m = theta_sym[m].copy()
                    for _ in range(2):
                        Ym_corr = Ym_td * np.exp(-1j * th_m)[None, :]
                        H_m = (np.linalg.solve(gram_b, B_td_w.conj().T @ (Ym_corr * int_mask[None, :]).T)).T
                        U_m = H_m @ B_td.T
                        SU_m = Sigma_ul_inv @ U_m
                        w_n = np.real(np.sum(np.conj(U_m) * SU_m, axis=0)) * int_mask
                        g_n = np.imag(np.sum(np.conj(SU_m) * Ym_corr, axis=0)) * int_mask
                        l_th = np.zeros(N)
                        l_th[:-1] += (th_m[:-1] - th_m[1:]) / sig2_ul_prior
                        l_th[1:] += (th_m[1:] - th_m[:-1]) / sig2_ul_prior
                        l_th[0] += 1e-3 * th_m[0]
                        ab_c = ab_ul_tri.copy()
                        ab_c[1, :] += w_n
                        th_m += 0.8 * solveh_banded(ab_c, g_n - l_th, lower=False)
                    theta_sym[m] = th_m
                    Ym_corr = Ym_td * np.exp(-1j * th_m)[None, :]
                    H_hat[m] = (np.linalg.solve(gram_b, B_td_w.conj().T @ (Ym_corr * int_mask[None, :]).T)).T
                    res_dd_list.append((Ym_corr - H_hat[m] @ B_td.T)[:, 2:-2])
                R_dd = np.hstack(res_dd_list)
                Sigma_dd = (R_dd @ R_dd.conj().T) / max(1, R_dd.shape[1] - n_ul_taps * M)
                tr_dd = max(float(np.real(np.trace(Sigma_dd)) / M_R), 1e-4)
                Sigma_hat = 0.80 * Sigma_dd + 0.20 * tr_dd * np.eye(M_R)
                eig_vals, eig_vecs = np.linalg.eigh(Sigma_hat)
                eig_vals = np.maximum(eig_vals, 1e-4 * tr_dd)
                W_whiten = (eig_vecs * (1.0 / np.sqrt(eig_vals))[None, :]) @ eig_vecs.conj().T

            llr_grid = np.zeros((N_data, M, 4))
            X_soft = X_pilot_tmpl.copy()
            total_phase_sym = np.zeros((M, N))
            for m in range(M):
                phi_m = phi_bs_est[m * Nsym + Ncp : (m + 1) * Nsym]
                total_phase_sym[m] = phi_m - theta_sym[m]
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
                H_m = H_hat[m]
                H_w = W_whiten @ H_m
                Ym_pil_mod = H_m @ B_pilot_scaled[m].T
                Y_data_w = W_whiten @ (Ym_td - Ym_pil_mod @ np.conj(A_mod))
                K_mat = H_w.conj().T @ H_w
                z_lags = H_w.conj().T @ Y_data_w
                rhs_d = AD_lags_H_2d @ z_lags.reshape(-1)
                Gram_d = (K_mat.reshape(-1) @ Cross_AD_flat).reshape(N_data, N_data) + np.eye(N_data)
                L_ch = np.linalg.cholesky(Gram_d)
                L_inv = solve_triangular(L_ch, np.eye(N_data), lower=True, check_finite=False)
                x_hat_d = L_inv.conj().T @ (L_inv @ rhs_d)
                post_var = np.sum(np.abs(L_inv) ** 2, axis=0)
                gain_d = np.maximum(1.0 - post_var, 1e-3)
                x_est_unb = x_hat_d / gain_d
                eff_var = np.maximum(post_var / gain_d, 0.015)
                d2 = np.abs(x_est_unb[:, None] - l2.CONST_16QAM[None, :]) ** 2
                metric = -d2 / eff_var[:, None]
                for b_pos in range(4):
                    m1 = np.max(metric[:, l2.CONST_BITS[:, b_pos] == 1], axis=1)
                    m0 = np.max(metric[:, l2.CONST_BITS[:, b_pos] == 0], axis=1)
                    llr_grid[:, m, b_pos] = np.clip(m1 - m0, -25.0, 25.0)
                lw = metric - np.max(metric, axis=1, keepdims=True)
                pr = np.exp(lw)
                pr /= np.sum(pr, axis=1, keepdims=True)
                X_soft[data_idx, m] = pr @ l2.CONST_16QAM

            s_full_hat = mod_symbols(X_soft) * ul_scale
            th_frame = np.zeros(Ntot)
            for m in range(M):
                th_frame[m * Nsym : m * Nsym + Ncp] = theta_sym[m, 0]
                th_frame[m * Nsym + Ncp : (m + 1) * Nsym] = theta_sym[m]
            s_full_pad = np.pad(s_full_hat, (10, 10), mode="constant")
            Y_ul_recon = np.zeros((M_R, Ntot), dtype=complex)
            for m in range(M):
                sl = slice(m * Nsym, (m + 1) * Nsym)
                idx_sl = 10 + np.arange(m * Nsym, (m + 1) * Nsym)
                B_sl = np.column_stack([s_full_pad[idx_sl - l_p] for l_p in ul_tap_lags])
                Y_ul_recon[:, sl] = (H_hat[m] @ B_sl.T) * np.exp(1j * th_frame[sl])[None, :]
            Y_ul_recon[:, :6] = 0.0
            Y_ul_recon[:, -2:] = 0.0
            Y_ul_recon *= np.exp(-1j * phi_bs_est)[None, :]
            return llr_grid, llr_grid.reshape(-1)[deinterleaver], Y_ul_recon, Sigma_hat, X_soft, total_phase_sym

        def score(llr_deint):
            dec = l2.viterbi_decode_llr(llr_deint)
            be = int(np.sum(dec != info_bits))
            return (1.0 if be > 0 else 0.0), (be / n_info_bits), dec

        # 1. HD_AsIs_4iter_DemapSoft (exact frozen HalfDuplex_TridiagUL)
        X_s, tp_s = None, None
        for _ in range(4):
            llr_g1, llr_1, _, _, X_s, tp_s = blind_ul_step(Y_hd_rx, np.zeros(Ntot), X_s, tp_s)
        f1, b1, _ = score(llr_1)
        out["fer"]["HD_AsIs_4iter_DemapSoft"].append(f1)
        out["ber"]["HD_AsIs_4iter_DemapSoft"].append(b1)
        # Count how many of the M=16 symbols had raw uncoded bit error > 15%
        raw_hard = (llr_g1 > 0).astype(int)
        sym_bers = [float(np.mean(raw_hard[:, m, :] != inter_bits[:, m, :])) for m in range(M)]
        out["hd_bad_syms_gt15pct_ber"].append(int(np.sum(np.array(sym_bers) > 0.15)))

        # 2. HD_12iter_DemapSoft (3x more iterations)
        X_s2, tp_s2 = X_s, tp_s
        for _ in range(8):
            _, llr_2, _, _, X_s2, tp_s2 = blind_ul_step(Y_hd_rx, np.zeros(Ntot), X_s2, tp_s2)
        f2, b2, _ = score(llr_2)
        out["fer"]["HD_12iter_DemapSoft"].append(f2)
        out["ber"]["HD_12iter_DemapSoft"].append(b2)

        # 3. HD_8iter_CodedViterbiTurbo (feeds back Viterbi-decoded & re-encoded 16-QAM codeword!)
        X_st, tp_st = None, None
        for _ in range(8):
            _, llr_t, _, _, X_soft_t, tp_st = blind_ul_step(Y_hd_rx, np.zeros(Ntot), X_st, tp_st)
            dec_t = l2.viterbi_decode_llr(llr_t)
            re_cb = l2.conv_encode(dec_t)[interleaver].reshape(N_data, M, 4)
            re_idx = (re_cb[:, :, 0] << 3) | (re_cb[:, :, 1] << 2) | (re_cb[:, :, 2] << 1) | re_cb[:, :, 3]
            X_viterbi = X_pilot_tmpl.copy()
            X_viterbi[data_idx, :] = l2.CONST_16QAM[re_idx]
            X_st = 0.7 * X_viterbi + 0.3 * X_soft_t
        ft, bt, _ = score(llr_t)
        out["fer"]["HD_8iter_CodedViterbiTurbo"].append(ft)
        out["ber"]["HD_8iter_CodedViterbiTurbo"].append(bt)

        # 4. HD_With8TimePTRS_SameRate (3GPP TS 38.211 FR2 PT-RS: 8 intra-symbol phase anchor samples at noisy observation SNR!)
        # Simulates standard 3GPP FR2 Half-Duplex with 8 time-domain PT-RS anchors per symbol (unwrapped linear interp at iter 0)
        init_th_ptrs = np.zeros((M, N))
        for m in range(M):
            ph_true_m = phi_tot_act[m * Nsym + Ncp : (m + 1) * Nsym]
            # Noisy PT-RS phase measurements at 8 anchor samples (array-combined post-pilot SNR = M_R * P_ul)
            ptrs_noise = rng.normal(0.0, np.sqrt(1.0 / (2.0 * M_R * P_ul)), size=len(ptrs_pos))
            ph_anch = np.unwrap(ph_true_m[ptrs_pos] + ptrs_noise)
            ph_anch -= ph_anch[0]
            init_th_ptrs[m] = np.interp(np.arange(N), ptrs_pos, ph_anch)
        X_sp, tp_sp = None, None
        for it_p in range(4):
            _, llr_ptrs, _, _, X_sp, tp_sp = blind_ul_step(
                Y_hd_rx, np.zeros(Ntot), X_sp, tp_sp, init_theta_sym=(init_th_ptrs if it_p == 0 else None)
            )
        fp, bp, _ = score(llr_ptrs)
        out["fer"]["HD_With8TimePTRS_SameRate"].append(fp)
        out["ber"]["HD_With8TimePTRS_SameRate"].append(bp)

        # 5. HD_GenieBSLO_1kHzUEOnly (gifts ONLY BS LO phi_bs to HalfDuplex -> leaves 1 kHz UE PN + 3-path channel + noise!)
        X_sg, tp_sg = None, None
        for _ in range(4):
            _, llr_g, _, _, X_sg, tp_sg = blind_ul_step(Y_hd_rx, phi_bs_1x[n_idx] - phi_bs_1x[L_lead], X_sg, tp_sg)
        fg, bg, _ = score(llr_g)
        out["fer"]["HD_GenieBSLO_1kHzUEOnly"].append(fg)
        out["ber"]["HD_GenieBSLO_1kHzUEOnly"].append(bg)

        # 6. FD_KeskinDomTap_4iter & 12iter (checks whether 4-iter cap bottlenecked best FD steelman!)
        phi_1 = np.zeros(M_len)
        Y_ul_k = np.zeros((M_R, Ntot), dtype=complex)
        X_sk, tp_sk = None, None
        C_0 = Y_frame @ X_fir_pinv.T
        obs_scale = max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1e-4)
        Sigma_inv_k = np.eye(M_R) / obs_scale
        damp_k = float(r1_cfg["keskin_dom_damp"])
        for it_k in range(12):
            B_pos_k = np.column_stack([
                x_dl_1x[n_idx - l] * np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])) for l in pos_lags
            ])
            B_all_k = np.hstack([B_pre, B_pos_k])
            C_all_k = (np.linalg.lstsq(B_all_k, (Y_frame - Y_ul_k).T, rcond=None)[0]).T
            C_pos_k = C_all_k[:, len(pre_lags) :]
            l_dom = int(np.argmax(np.sum(np.abs(C_pos_k[:, 1:]) ** 2, axis=0))) + 1
            others = [l for l in pos_lags if l != l_dom]
            Y_other = C_all_k[:, : len(pre_lags)] @ B_pre.T + C_pos_k[:, others] @ B_pos_k[:, others].T
            C_dom_only = np.zeros((M_R, l_dom + 1), dtype=complex)
            C_dom_only[:, l_dom] = C_pos_k[:, l_dom]
            for _ in range(2):
                b_dom = x_dl_1x[n_idx - l_dom] * np.exp(1j * (phi_1[n_idx - l_dom] - phi_1[n_idx]))
                Res_dom = (Y_frame - Y_ul_k - Y_other) - C_pos_k[:, l_dom : l_dom + 1] * b_dom[None, :]
                step_1 = l2.solve_multilag_phi_gn_step(
                    phi_1, C_dom_only, x_dl_1x, n_idx, np.arange(l_dom + 1), Res_dom, Sigma_inv_k, rho_bs_rx, sig2_bs_1x_rx
                )
                phi_1 += damp_k * step_1
                phi_1, C_pos_k = l2.apply_exact_full_history_gauge(phi_1, C_pos_k, pos_lags, L_lead, Ntot, L_max_pos)
                C_dom_only[:, l_dom] = C_pos_k[:, l_dom]
            B_pos_k = np.column_stack([
                x_dl_1x[n_idx - l] * np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])) for l in pos_lags
            ])
            B_all_k = np.hstack([B_pre, B_pos_k])
            C_all_k = (np.linalg.lstsq(B_all_k, (Y_frame - Y_ul_k).T, rcond=None)[0]).T
            Y_c_k = C_all_k @ B_all_k.T
            _, llr_k, Y_ul_k, Sigma_hat_k, X_sk, tp_sk = blind_ul_step(
                Y_frame - Y_c_k, phi_1[n_idx] - phi_1[L_lead], X_sk, tp_sk
            )
            tr_sk = max(float(np.real(np.trace(Sigma_hat_k)) / M_R), 1e-4)
            Sigma_inv_k = np.linalg.inv(Sigma_hat_k + 0.05 * tr_sk * np.eye(M_R))
            if it_k == 3:
                fk4, bk4, _ = score(llr_k)
                out["fer"]["FD_KeskinDomTap_4iter"].append(fk4)
                out["ber"]["FD_KeskinDomTap_4iter"].append(bk4)
        fk12, bk12, _ = score(llr_k)
        out["fer"]["FD_KeskinDomTap_12iter"].append(fk12)
        out["ber"]["FD_KeskinDomTap_12iter"].append(bk12)

        # 7. FD_Prop_4iter_AsIs & FD_Prop_12iter
        phi_i = np.zeros(M_len)
        Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
        X_sf, tp_sf = None, None
        Sigma_inv = np.eye(M_R) / obs_scale
        for it_p in range(12):
            B_pos = np.column_stack([
                x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
            ])
            B_all = np.hstack([B_pre, B_pos])
            C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
            C_pos = C_all[:, len(pre_lags) :]
            Y_pre_cur = C_all[:, : len(pre_lags)] @ B_pre.T
            for _ in range(2):
                S_lags = np.array([
                    x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                ])
                Res_c = (Y_frame - Y_ul_hat) - (Y_pre_cur + C_pos @ S_lags)
                step_p = l2.solve_multilag_phi_gn_step(
                    phi_i, C_pos, x_dl_1x, n_idx, pos_lags, Res_c, Sigma_inv, rho_bs_rx, sig2_bs_1x_rx
                )
                phi_i += 0.85 * step_p
                phi_i, C_pos = l2.apply_exact_full_history_gauge(phi_i, C_pos, pos_lags, L_lead, Ntot, L_max_pos)
            B_pos = np.column_stack([
                x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
            ])
            B_all = np.hstack([B_pre, B_pos])
            C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
            Y_c_hat = C_all @ B_all.T
            _, llr_fd, Y_ul_hat, Sigma_hat, X_sf, tp_sf = blind_ul_step(
                Y_frame - Y_c_hat, phi_i[n_idx] - phi_i[L_lead], X_sf, tp_sf
            )
            tr_s = max(float(np.real(np.trace(Sigma_hat)) / M_R), 1e-4)
            Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * tr_s * np.eye(M_R))
            if it_p == 3:
                ffd4, bfd4, _ = score(llr_fd)
                out["fer"]["FD_Prop_4iter_AsIs"].append(ffd4)
                out["ber"]["FD_Prop_4iter_AsIs"].append(bfd4)
                err_bs = (phi_bs_1x[n_idx] - phi_i[n_idx]).reshape(M, Nsym)[:, Ncp:]
                err_bs_centered = err_bs - np.mean(err_bs, axis=1, keepdims=True)
                out["prop_resid_bs_std_deg"].append(float(np.degrees(np.sqrt(np.mean(err_bs_centered**2)))))
        ffd12, bfd12, _ = score(llr_fd)
        out["fer"]["FD_Prop_12iter"].append(ffd12)
        out["ber"]["FD_Prop_12iter"].append(bfd12)

    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--snr", type=float, default=16.0)
    ap.add_argument("--indices", type=str, default="0")
    ap.add_argument("--base-seed", type=int, default=20262820)
    ap.add_argument("--out", type=str, default=None)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--tmp-dir", type=str, default="/data/guoyikun/tmp/funnel_h_r25/diag_shards")
    ap.add_argument("--out-json", type=str, default="diag_h05_halfduplex_summary.json")
    args = ap.parse_args()

    r1_path = os.path.join(L2_DIR, "r1_h05_frozen_config.json")
    if not os.path.isfile(r1_path):
        r1_path = "r1_h05_frozen_config.json"
    with open(r1_path) as f:
        r1_cfg = json.load(f)["frozen_r1_cfg"]

    if args.worker:
        idxs = [int(x) for x in args.indices.split(",") if x.strip()]
        res = run_diag_shard(args.snr, idxs, args.base_seed, r1_cfg)
        with open(args.out, "w") as f:
            json.dump(res, f)
        return

    os.makedirs(args.tmp_dir, exist_ok=True)
    dev_base_seed = 20261220  # STRICTLY dev seed ONLY per round-25.md Step 1!
    n_trials = 64
    t_start = time.time()
    report = {"dev_base_seed": dev_base_seed, "n_trials": n_trials, "snrs": {}}

    for snr_db in [16.0, 19.0, 22.0]:
        b_seed = dev_base_seed + int(snr_db * 100)
        shards = [list(range(w, n_trials, args.workers)) for w in range(args.workers)]
        shards = [s for s in shards if s]
        procs, files = [], []
        for wi, sh in enumerate(shards):
            sf = os.path.join(args.tmp_dir, f"diag_{int(snr_db)}_{wi}.json")
            files.append(sf)
            procs.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        os.path.abspath(__file__),
                        "--worker",
                        "--snr", str(snr_db),
                        "--indices", ",".join(map(str, sh)),
                        "--base-seed", str(b_seed),
                        "--out", sf,
                    ]
                )
            )
        for p in procs:
            assert p.wait() == 0

        merged = {
            "fer": {a: [] for a in DIAG_ARMS},
            "ber": {a: [] for a in DIAG_ARMS},
            "max_sym_span_deg": [],
            "mean_sym_span_deg": [],
            "min_sym_cpe_coh": [],
            "hd_bad_syms_gt15pct_ber": [],
            "prop_resid_bs_std_deg": [],
        }
        for sf in files:
            with open(sf) as f:
                d = json.load(f)
            for a in DIAG_ARMS:
                merged["fer"][a].extend(d["fer"][a])
                merged["ber"][a].extend(d["ber"][a])
            for k in ("max_sym_span_deg", "mean_sym_span_deg", "min_sym_cpe_coh", "hd_bad_syms_gt15pct_ber", "prop_resid_bs_std_deg"):
                merged[k].extend(d[k])
            os.remove(sf)

        blk = {
            "mean_intra_sym_span_deg": round(float(np.mean(merged["mean_sym_span_deg"])), 2),
            "mean_worst_of_16_sym_span_deg": round(float(np.mean(merged["max_sym_span_deg"])), 2),
            "mean_worst_sym_pilot_coherence": round(float(np.mean(merged["min_sym_cpe_coh"])), 4),
            "mean_hd_bad_syms_out_of_16": round(float(np.mean(merged["hd_bad_syms_gt15pct_ber"])), 2),
            "mean_prop_resid_bs_intra_sym_std_deg": round(float(np.mean(merged["prop_resid_bs_std_deg"])), 2),
            "arms": {},
        }
        print(f"\n=== Half-Duplex Diagnosis on Dev Seed {b_seed} | UL SNR = {snr_db:.1f} dB (n={n_trials}) ===")
        print(
            f"  [Phase Walk Stats] Mean sym span={blk['mean_intra_sym_span_deg']:.1f} deg | "
            f"Worst-of-16 sym span={blk['mean_worst_of_16_sym_span_deg']:.1f} deg | "
            f"Worst sym pilot coh={blk['mean_worst_sym_pilot_coherence']:.3f} | "
            f"HD bad syms (>15% BER)={blk['mean_hd_bad_syms_out_of_16']:.2f}/16 | "
            f"Prop residual BS intra-sym std={blk['mean_prop_resid_bs_intra_sym_std_deg']:.2f} deg"
        )
        for a in DIAG_ARMS:
            fm = float(np.mean(merged["fer"][a]))
            bm = float(np.mean(merged["ber"][a]))
            blk["arms"][a] = {"fer": round(fm, 4), "ber": round(bm, 5)}
            print(f"  {a:30s} | FER={fm:.4f} | BER={bm:.5f}")
        report["snrs"][f"snr_{int(snr_db)}"] = blk
        sys.stdout.flush()

    report["wall_sec"] = round(time.time() - t_start, 2)
    with open(args.out_json, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\n[Diag Done in {report['wall_sec']}s -> {args.out_json}]")


if __name__ == "__main__":
    main()
