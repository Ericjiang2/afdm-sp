#!/usr/bin/env python3
"""Round 24 runner-h Cycle 2 Pre-Card Lock-Check Probe d2d (deinlab 16-worker shard parallel):
Tests ALL GATES §3 Four Questions under 4x-oversampled 3GPP RRC fractional-delay physics,
-38 dBc TX PA residual nonlinearity, 12-bit RX ADC, rate-1/2 (133,171) coded 16-QAM FER across
a 9 dB UL SNR sweep [8, 11, 14, 17] dB, AND equal-Pfa weak-target GLRT detection, with EVERY
arm given sample-by-sample tridiagonal Wiener MAP intra-symbol UL phase-noise tracking + Spatial IRC + R3!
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
from scipy.linalg import solveh_banded
from scipy.signal.windows import dpss

from d2c_physical_veto_probe import (
    tx_dac_rrc,
    rx_adc_lpf_decim,
    shift_4x_cubic,
    make_daft,
    ula_steering,
    quantize_adc,
)


def make_conv_trellis():
    n_states = 64
    g0 = 0o133
    g1 = 0o171
    next_state = np.zeros((n_states, 2), dtype=int)
    out_bits = np.zeros((n_states, 2, 2), dtype=float)
    for s in range(n_states):
        for b in (0, 1):
            reg = (b << 6) | s
            c0 = bin(reg & g0).count("1") & 1
            c1 = bin(reg & g1).count("1") & 1
            next_state[s, b] = reg >> 1
            out_bits[s, b, 0] = 1.0 if c0 else -1.0
            out_bits[s, b, 1] = 1.0 if c1 else -1.0
    prev_state = np.zeros((n_states, 2), dtype=int)
    prev_inp = np.zeros((n_states, 2), dtype=int)
    prev_out = np.zeros((n_states, 2, 2), dtype=float)
    counts = np.zeros(n_states, dtype=int)
    for s in range(n_states):
        for b in (0, 1):
            ns = next_state[s, b]
            k = counts[ns]
            prev_state[ns, k] = s
            prev_inp[ns, k] = b
            prev_out[ns, k] = out_bits[s, b]
            counts[ns] += 1
    return next_state, out_bits, prev_state, prev_inp, prev_out


NEXT_ST, OUT_BITS, PREV_ST, PREV_INP, PREV_OUT = make_conv_trellis()


def conv_encode(info_bits):
    bits_tail = np.concatenate([info_bits, np.zeros(6, dtype=int)])
    L = len(bits_tail)
    coded = np.zeros(2 * L, dtype=int)
    s = 0
    for i, b in enumerate(bits_tail):
        coded[2 * i] = 1 if OUT_BITS[s, b, 0] > 0 else 0
        coded[2 * i + 1] = 1 if OUT_BITS[s, b, 1] > 0 else 0
        s = NEXT_ST[s, b]
    return coded


def viterbi_decode_llr(llr_coded):
    L = len(llr_coded) // 2
    n_states = 64
    pm = np.full(n_states, -1e12)
    pm[0] = 0.0
    tb_prev = np.zeros((L, n_states), dtype=np.int8)
    tb_bit = np.zeros((L, n_states), dtype=np.int8)
    p0 = 0.5 * PREV_OUT[:, :, 0]
    p1 = 0.5 * PREV_OUT[:, :, 1]
    for t in range(L):
        l0 = llr_coded[2 * t]
        l1 = llr_coded[2 * t + 1]
        cand = pm[PREV_ST] + p0 * l0 + p1 * l1
        best_k = (cand[:, 1] > cand[:, 0]).astype(np.int8)
        pm = np.where(best_k == 1, cand[:, 1], cand[:, 0])
        tb_prev[t] = PREV_ST[np.arange(n_states), best_k]
        tb_bit[t] = PREV_INP[np.arange(n_states), best_k]
    s = 0
    dec_all = np.zeros(L, dtype=int)
    for t in range(L - 1, -1, -1):
        dec_all[t] = tb_bit[t, s]
        s = tb_prev[t, s]
    return dec_all[:-6]


GRAY_PAM4 = np.array([-3.0, -1.0, 3.0, 1.0]) / np.sqrt(10.0)
CONST_16QAM = np.zeros(16, dtype=complex)
CONST_BITS = np.zeros((16, 4), dtype=int)
for idx_c in range(16):
    b0 = (idx_c >> 3) & 1
    b1 = (idx_c >> 2) & 1
    b2 = (idx_c >> 1) & 1
    b3 = idx_c & 1
    CONST_BITS[idx_c] = [b0, b1, b2, b3]
    CONST_16QAM[idx_c] = GRAY_PAM4[2 * b0 + b1] + 1j * GRAY_PAM4[2 * b2 + b3]

ARMS = [
    "HalfDuplex_TridiagUL",
    "Oracle_TapBSLO",
    "LinSIC_DPSS_TridiagUL",
    "LiMasmoudi18_TridiagUL",
    "Keskin_DomTap_TridiagUL",
    "Abl_ClutOnly_NoULDerot",
    "Prop_MultiLag_CrossLink",
]


def run_single_condition_trials(waveform, f3db_bs, snr_ul_db, trial_indices, base_seed=20261211):
    N = 256
    Ncp = 32
    Nsym = N + Ncp
    M = 8
    Ntot = M * Nsym
    M_R = 8
    osr = 4
    Ts = 1.0 / 30.72e6
    dt = Ts / osr

    ul_tap_lags = np.arange(-2, 7)
    n_ul_taps = len(ul_tap_lags)
    if waveform == "AFDM":
        c1 = 3.0 / (2.0 * N)
        c2 = 1.0 / (2.0 * N * np.pi)
        A_mod = make_daft(N, c1, c2)
        step_l = 3
        obs_win = np.array([(idx_o % N) for idx_o in range(-6 * step_l - 1, 2 * step_l + 2)], dtype=int)
        guard_mask = np.zeros(N, dtype=bool)
        for idx_g in range(-25, 26):
            guard_mask[idx_g % N] = True
        data_idx = np.where(~guard_mask)[0]
    else:
        c1 = 0.0
        c2 = 0.0
        A_mod = np.fft.fft(np.eye(N), norm="ortho")
        pilot_idx = np.round(np.linspace(0, N - 1, 51)).astype(int)
        pilot_mask = np.zeros(N, dtype=bool)
        pilot_mask[pilot_idx] = True
        data_idx = np.where(~pilot_mask)[0]
        obs_win = pilot_idx

    AH_mod = A_mod.conj().T
    N_data = len(data_idx)
    n_coded_bits = N_data * M * 4
    n_info_bits = n_coded_bits // 2 - 6

    rng_int = np.random.default_rng(999)
    interleaver = rng_int.permutation(n_coded_bits)
    deinterleaver = np.argsort(interleaver)

    n_loc = np.arange(N)
    dpss_mat = dpss(M, NW=1.5, Kmax=3).T

    def mod_frame(X_grid):
        out = np.zeros(Ntot, dtype=complex)
        n_cp = np.arange(-Ncp, 0)
        cpp_phase = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp))
        S_mat = AH_mod @ X_grid
        for m in range(M):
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
    if waveform == "AFDM":
        X_pilot_tmpl[0, :] = np.sqrt(N - N_data) * np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=M))
    else:
        X_pilot_tmpl[obs_win, :] = np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=(51, M)))
    B_pilot_per_sym = [build_pilot_basis(X_pilot_tmpl[:, m]) for m in range(M)]

    AD = AH_mod[:, data_idx]
    AD_lags = np.zeros((n_ul_taps, N, N_data), dtype=complex)
    for idx_t, l_p in enumerate(ul_tap_lags):
        AD_lags[idx_t] = cpp_factor(n_loc, l_p)[:, None] * AD[(n_loc - l_p) % N, :]
    Cross_AD = np.zeros((n_ul_taps, n_ul_taps, N_data, N_data), dtype=complex)
    for i1 in range(n_ul_taps):
        for i2 in range(n_ul_taps):
            Cross_AD[i1, i2] = AD_lags[i1].conj().T @ AD_lags[i2]

    L_lead = 40
    L_tail = 16
    M_len = L_lead + Ntot + L_tail
    n_idx = np.arange(L_lead, L_lead + Ntot)
    pre_lags = np.arange(-6, 0)
    pos_lags = np.arange(0, 31)
    fir_lags = np.arange(-6, 31)
    L_max_pos = 30

    cnr_db = 40.0
    snr_tgt_db = -15.0
    pa_evm_dbc = -38.0
    adc_bits = 12
    sigma2_w = 1.0
    P_ul = 10 ** (snr_ul_db / 10.0)
    P_clut = 10 ** (cnr_db / 10.0)
    P_tgt = 10 ** (snr_tgt_db / 10.0)

    sig2_bs_1x = 2 * np.pi * f3db_bs * Ts
    sig2_bs_dt = 2 * np.pi * f3db_bs * dt
    sig2_ue_1x = 2 * np.pi * (1.5e3 if f3db_bs > 0 else 0.0) * Ts
    sig2_ue_dt = 2 * np.pi * (1.5e3 if f3db_bs > 0 else 0.0) * dt
    sig2_ul_prior = max(sig2_bs_1x + sig2_ue_1x, 1e-6)

    beam_grid = np.linspace(-0.95, 0.95, 16)
    A_beams = np.array([ula_steering(M_R, th) for th in beam_grid])
    dop_grid = np.concatenate([np.linspace(-3.8, -1.5, 10), np.linspace(1.5, 3.8, 10)])
    D_mat = np.exp(-1j * 2 * np.pi * dop_grid[:, None] * np.arange(Ntot)[None, :] / Ntot)

    ab_ul_tri = np.zeros((2, N))
    ab_ul_tri[0, 1:] = -1.0 / sig2_ul_prior
    ab_ul_tri[1, :] = 2.0 / sig2_ul_prior
    ab_ul_tri[1, 0] = 1.0 / sig2_ul_prior + 1e-3
    ab_ul_tri[1, -1] = 1.0 / sig2_ul_prior

    out = {
        "fer": {a: [] for a in ARMS},
        "ber": {a: [] for a in ARMS},
        "sinr": {a: [] for a in ARMS if a != "HalfDuplex_TridiagUL"},
        "h1": {a: [] for a in ARMS if a != "HalfDuplex_TridiagUL"},
        "h0": {a: [] for a in ARMS if a != "HalfDuplex_TridiagUL"},
    }

    for tr_idx in trial_indices:
        # Per-trial deterministic RNG (independent across trials, paired across SNR/waveform if desired!)
        rng = np.random.default_rng(base_seed + tr_idx * 10007)
        X_dl = CONST_16QAM[rng.integers(0, 16, size=(N, M))]
        x_dl_1x = np.concatenate([np.zeros(L_lead), mod_frame(X_dl), np.zeros(L_tail)])
        x_dl_4x = tx_dac_rrc(x_dl_1x, osr=osr)

        if f3db_bs > 0:
            act_sl = slice(L_lead * osr, (L_lead + Ntot) * osr)
            p_x = float(np.mean(np.abs(x_dl_4x[act_sl]) ** 2))
            raw_d3 = x_dl_4x * (np.abs(x_dl_4x) ** 2 - p_x)
            p_d3 = float(np.mean(np.abs(raw_d3[act_sl]) ** 2)) + 1e-15
            x_tx_4x = x_dl_4x + np.sqrt(p_x * (10 ** (pa_evm_dbc / 10.0)) / p_d3) * np.exp(1j * 0.4) * raw_d3
            adc_cur = adc_bits
        else:
            x_tx_4x = x_dl_4x
            adc_cur = 16

        M_up = M_len * osr
        delta_bs_4x = rng.normal(0.0, np.sqrt(sig2_bs_dt), size=M_up) if sig2_bs_dt > 0 else np.zeros(M_up)
        phi_bs_4x = np.cumsum(delta_bs_4x)
        phi_bs_1x = phi_bs_4x[::osr]
        delta_ue_4x = rng.normal(0.0, np.sqrt(sig2_ue_dt), size=M_up) if sig2_ue_dt > 0 else np.zeros(M_up)
        phi_ue_4x = np.cumsum(delta_ue_4x)

        Q_c = 9
        taus_clut_ts = np.concatenate([[0.20], np.sort(np.linspace(2.2, 23.8, Q_c - 1) + rng.uniform(-0.65, 0.65, size=Q_c - 1))])
        p_w = np.exp(-0.08 * np.arange(Q_c))
        p_w[0] = 0.08 * np.sum(p_w[1:])
        p_w /= np.sum(p_w)
        thetas_c = np.linspace(-1.05, 1.05, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)

        Y_clut_4x = np.zeros((M_R, M_up), dtype=complex)
        Y_clut_nopn_4x = np.zeros((M_R, M_up), dtype=complex)
        for q_i in range(Q_c):
            tau_4x = taus_clut_ts[q_i] * osr
            amp_q = np.sqrt(P_clut * p_w[q_i] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal())
            c_vec = amp_q * ula_steering(M_R, thetas_c[q_i])
            idx_f = np.arange(M_up) - tau_4x
            i0 = np.clip(np.floor(idx_f).astype(int), 0, M_up - 1)
            i1 = np.clip(i0 + 1, 0, M_up - 1)
            frac_f = idx_f - np.floor(idx_f)
            phi_del = (1.0 - frac_f) * phi_bs_4x[i0] + frac_f * phi_bs_4x[i1]
            sh_x = shift_4x_cubic(x_tx_4x, tau_4x)
            Y_clut_4x += c_vec[:, None] * (sh_x * np.exp(1j * (phi_del - phi_bs_4x)))[None, :]
            Y_clut_nopn_4x += c_vec[:, None] * sh_x[None, :]
        Y_clut = np.array([rx_adc_lpf_decim(Y_clut_4x[r], osr=osr)[n_idx] for r in range(M_R)])
        Y_clut_nopn = np.array([rx_adc_lpf_decim(Y_clut_nopn_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        tau_tgt_ts = float(rng.uniform(8.5, 22.5))
        nu_tgt_cpi = float(rng.choice([-1, 1]) * rng.uniform(1.8, 3.3))
        theta_tgt = float(rng.uniform(-0.85, 0.85))
        alpha_tgt = np.sqrt(P_tgt) * np.exp(1j * rng.uniform(0, 2 * np.pi))
        a_tgt = ula_steering(M_R, theta_tgt)
        tau_t4 = tau_tgt_ts * osr
        idx_ft = np.arange(M_up) - tau_t4
        i0t = np.clip(np.floor(idx_ft).astype(int), 0, M_up - 1)
        i1t = np.clip(i0t + 1, 0, M_up - 1)
        fr_t = idx_ft - np.floor(idx_ft)
        phi_del_t = (1.0 - fr_t) * phi_bs_4x[i0t] + fr_t * phi_bs_4x[i1t]
        dop_4x = np.exp(1j * 2 * np.pi * nu_tgt_cpi * (np.arange(M_up) - L_lead * osr) / (Ntot * osr))
        sig_t_1x = rx_adc_lpf_decim(shift_4x_cubic(x_tx_4x, tau_t4) * dop_4x * np.exp(1j * (phi_del_t - phi_bs_4x)), osr=osr)[n_idx]
        Y_tgt = alpha_tgt * a_tgt[:, None] * sig_t_1x[None, :]

        info_bits = rng.integers(0, 2, size=n_info_bits)
        coded_bits = conv_encode(info_bits)
        inter_bits = coded_bits[interleaver].reshape(N_data, M, 4)
        sym_idx_ul = (inter_bits[:, :, 0] << 3) | (inter_bits[:, :, 1] << 2) | (inter_bits[:, :, 2] << 1) | inter_bits[:, :, 3]
        X_ul = X_pilot_tmpl.copy()
        X_ul[data_idx, :] = CONST_16QAM[sym_idx_ul]
        s_ul_1x = np.concatenate([np.zeros(L_lead), mod_frame(X_ul), np.zeros(L_tail)])
        s_ul_4x = tx_dac_rrc(s_ul_1x, osr=osr) * np.exp(1j * phi_ue_4x)

        ul_taus_ts = np.array([0.20, float(rng.uniform(1.1, 2.2)), float(rng.uniform(2.5, 3.6))])
        ul_dops = rng.uniform(-0.04, 0.04, size=3)
        thetas_ul = rng.uniform(-0.9, 0.9, size=3)
        gains_ul = np.sqrt(P_ul / 6.0) * (rng.standard_normal(3) + 1j * rng.standard_normal(3))
        Y_ul_4x = np.zeros((M_R, M_up), dtype=complex)
        for p_i in range(3):
            a_p = gains_ul[p_i] * ula_steering(M_R, thetas_ul[p_i])
            dop_u4 = np.exp(1j * 2 * np.pi * ul_dops[p_i] * (np.arange(M_up) - L_lead * osr) / (N * osr))
            Y_ul_4x += a_p[:, None] * (shift_4x_cubic(s_ul_4x, ul_taus_ts[p_i] * osr) * dop_u4 * np.exp(-1j * phi_bs_4x))[None, :]
        Y_ul = np.array([rx_adc_lpf_decim(Y_ul_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        W_noise = np.sqrt(sigma2_w / 2.0) * (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot)))
        Y_rx_H1 = quantize_adc(Y_clut + Y_tgt + Y_ul + W_noise, n_bits=adc_cur)
        Y_rx_H0 = quantize_adc(Y_clut + Y_ul + W_noise, n_bits=adc_cur)
        Y_hd_rx = quantize_adc(Y_ul + W_noise, n_bits=adc_cur)

        B_pre = np.column_stack([x_dl_1x[n_idx - l] for l in pre_lags])
        X_fir = np.column_stack([x_dl_1x[n_idx - l] for l in fir_lags])
        X_fir_pinv = np.linalg.pinv(X_fir)

        def blind_ul_tridiag_rx(Y_in, phi_bs_est, prev_X_soft=None, prev_theta_sym=None):
            Y_derot = Y_in * np.exp(1j * phi_bs_est)[None, :]
            H_hat = np.zeros((M, M_R, n_ul_taps), dtype=complex)
            theta_sym = np.zeros((M, N)) if prev_theta_sym is None else prev_theta_sym.copy()
            pilot_res_list = []

            if prev_X_soft is not None:
                s_soft_frame = mod_frame(prev_X_soft)
                s_pad = np.pad(s_soft_frame, (10, 10), mode="constant")

            for m in range(M):
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
                Ym_mod = Ym_td @ A_mod.T
                Y_obs = Ym_mod[:, obs_win]
                B_obs = B_pilot_per_sym[m][obs_win, :]
                gram_b = B_obs.conj().T @ B_obs + 1e-4 * np.eye(n_ul_taps)
                H_m = (np.linalg.solve(gram_b, B_obs.conj().T @ Y_obs.T)).T
                H_hat[m] = H_m
                pilot_res_list.append(Y_obs - H_m @ B_obs.T)

            R_pil = np.hstack(pilot_res_list)
            dof = max(1, R_pil.shape[1] - n_ul_taps * M)
            Sigma_raw = (R_pil @ R_pil.conj().T) / dof
            tr_mean = float(np.real(np.trace(Sigma_raw)) / M_R)
            Sigma_hat = 0.80 * Sigma_raw + 0.20 * max(tr_mean, 1e-3) * np.eye(M_R)
            eig_vals, eig_vecs = np.linalg.eigh(Sigma_hat)
            eig_vals = np.maximum(eig_vals, 1e-4)
            Sigma_ul_inv = (eig_vecs * (1.0 / eig_vals)[None, :]) @ eig_vecs.conj().T
            W_whiten = (eig_vecs * (1.0 / np.sqrt(eig_vals))[None, :]) @ eig_vecs.conj().T

            if prev_X_soft is not None and f3db_bs > 0:
                res_dd_list = []
                for m in range(M):
                    Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
                    base_m = 10 + m * Nsym + Ncp + n_loc
                    B_td = np.column_stack([s_pad[base_m - l_p] for l_p in ul_tap_lags])
                    gram_b = B_td.conj().T @ B_td + 1e-3 * np.eye(n_ul_taps)
                    th_m = theta_sym[m].copy()
                    for _ in range(2):
                        Ym_corr = Ym_td * np.exp(-1j * th_m)[None, :]
                        H_m = (np.linalg.solve(gram_b, B_td.conj().T @ Ym_corr.T)).T
                        U_m = H_m @ B_td.T
                        SU_m = Sigma_ul_inv @ U_m
                        w_n = np.real(np.sum(np.conj(U_m) * SU_m, axis=0))
                        g_n = np.imag(np.sum(np.conj(SU_m) * Ym_corr, axis=0))
                        l_th = np.zeros(N)
                        l_th[:-1] += (th_m[:-1] - th_m[1:]) / sig2_ul_prior
                        l_th[1:] += (th_m[1:] - th_m[:-1]) / sig2_ul_prior
                        l_th[0] += 1e-3 * th_m[0]
                        ab_c = ab_ul_tri.copy()
                        ab_c[1, :] += w_n
                        th_m += 0.8 * solveh_banded(ab_c, g_n - l_th, lower=False)
                    theta_sym[m] = th_m
                    Ym_corr = Ym_td * np.exp(-1j * th_m)[None, :]
                    H_hat[m] = (np.linalg.solve(gram_b, B_td.conj().T @ Ym_corr.T)).T
                    res_dd_list.append(Ym_corr - H_hat[m] @ B_td.T)
                R_dd = np.hstack(res_dd_list)
                Sigma_dd = (R_dd @ R_dd.conj().T) / max(1, R_dd.shape[1] - n_ul_taps * M)
                tr_dd = float(np.real(np.trace(Sigma_dd)) / M_R)
                Sigma_hat = 0.80 * Sigma_dd + 0.20 * max(tr_dd, 1e-3) * np.eye(M_R)
                eig_vals, eig_vecs = np.linalg.eigh(Sigma_hat)
                eig_vals = np.maximum(eig_vals, 1e-4)
                W_whiten = (eig_vecs * (1.0 / np.sqrt(eig_vals))[None, :]) @ eig_vecs.conj().T

            llr_grid = np.zeros((N_data, M, 4))
            X_soft = X_pilot_tmpl.copy()

            for m in range(M):
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
                H_m = H_hat[m]
                H_w = W_whiten @ H_m
                Ym_pil_mod = H_m @ B_pilot_per_sym[m].T
                Y_data_w = W_whiten @ (Ym_td - Ym_pil_mod @ np.conj(A_mod))

                K_mat = H_w.conj().T @ H_w
                Gram_d = np.tensordot(K_mat, Cross_AD, axes=([0, 1], [0, 1])) + np.eye(N_data)
                z_lags = H_w.conj().T @ Y_data_w
                rhs_d = sum(AD_lags[i_t].conj().T @ z_lags[i_t] for i_t in range(n_ul_taps))

                G_inv = np.linalg.inv(Gram_d)
                x_hat_d = G_inv @ rhs_d
                post_var = np.real(np.diag(G_inv))
                gain_d = np.maximum(1.0 - post_var, 1e-3)
                x_est_unb = x_hat_d / gain_d
                eff_var = np.maximum(post_var / gain_d, 0.015)

                d2 = np.abs(x_est_unb[:, None] - CONST_16QAM[None, :]) ** 2
                metric = -d2 / eff_var[:, None]
                for b_pos in range(4):
                    m1 = np.max(metric[:, CONST_BITS[:, b_pos] == 1], axis=1)
                    m0 = np.max(metric[:, CONST_BITS[:, b_pos] == 0], axis=1)
                    llr_grid[:, m, b_pos] = np.clip(m1 - m0, -25.0, 25.0)

                lw = metric - np.max(metric, axis=1, keepdims=True)
                pr = np.exp(lw)
                pr /= np.sum(pr, axis=1, keepdims=True)
                X_soft[data_idx, m] = pr @ CONST_16QAM

            llr_deint = llr_grid.reshape(-1)[deinterleaver]
            dec_info = viterbi_decode_llr(llr_deint)
            bit_errs = int(np.sum(dec_info != info_bits))
            ber_val = bit_errs / n_info_bits
            fer_val = 1.0 if bit_errs > 0 else 0.0

            s_full_hat = mod_frame(X_soft)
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
            Y_ul_recon *= np.exp(-1j * phi_bs_est)[None, :]
            return fer_val, ber_val, Y_ul_recon, Sigma_hat, X_soft, theta_sym

        def radar_glrt(Y_rad_res, phi_1x_est, r_dpss=0, compute_sinr=True):
            B_zero = np.column_stack([
                x_dl_1x[n_idx - l] * np.exp(1j * (phi_1x_est[n_idx - max(l, 0)] - phi_1x_est[n_idx]))
                for l in fir_lags
            ])
            Y_clean = Y_rad_res - (Y_rad_res @ np.conj(B_zero)) @ np.linalg.pinv(B_zero.T @ np.conj(B_zero)) @ B_zero.T
            if r_dpss > 0:
                U_d = dpss_mat[:, :r_dpss]
                Yr_3d = Y_clean.reshape(M_R, M, Nsym)
                proj = np.einsum("rmn,mk->rkn", Yr_3d, U_d.conj())
                Y_clean = (Yr_3d - np.einsum("rkn,mk->rmn", proj, U_d)).reshape(M_R, Ntot)

            sinr_db = 0.0
            if compute_sinr:
                l0_t = int(np.floor(tau_tgt_ts))
                ep_t = tau_tgt_ts - l0_t
                dphi_t = (1.0 - ep_t) * phi_1x_est[n_idx - l0_t] + ep_t * phi_1x_est[n_idx - l0_t - 1] - phi_1x_est[n_idx]
                tmpl_4x = shift_4x_cubic(x_dl_4x, tau_tgt_ts * osr)
                tmpl_t = rx_adc_lpf_decim(tmpl_4x, osr=osr)[n_idx] * np.exp(1j * dphi_t)
                norm_t2 = float(np.linalg.norm(tmpl_t) ** 2) * M_R
                sig_vec = a_tgt.conj() @ Y_clean
                dop_1x = np.exp(1j * 2 * np.pi * nu_tgt_cpi * np.arange(Ntot) / Ntot)
                peak_p = float(np.abs(np.vdot(tmpl_t * dop_1x, sig_vec)) ** 2) / norm_t2
                bg_p = [
                    float(
                        np.abs(
                            np.vdot(
                                tmpl_t * np.exp(1j * 2 * np.pi * (nu_tgt_cpi + d_nu) * np.arange(Ntot) / Ntot),
                                sig_vec,
                            )
                        )
                        ** 2
                    )
                    / norm_t2
                    for d_nu in list(range(-18, -3)) + list(range(4, 19))
                ]
                sinr_db = 10.0 * np.log10(peak_p / (np.mean(bg_p) + 1e-15))

            bg_energy = float(np.mean(np.abs(Y_clean) ** 2)) * Ntot * M_R + 1e-12
            Y_beams = A_beams.conj() @ Y_clean
            T_cands = np.array([
                np.conj(x_dl_1x[n_idx - l_c] * np.exp(1j * (phi_1x_est[n_idx - l_c] - phi_1x_est[n_idx])))
                for l_c in range(8, 25)
            ])
            TY_flat = (T_cands[:, None, :] * Y_beams[None, :, :]).reshape(17 * 16, Ntot)
            Z_all = TY_flat @ D_mat.T
            max_glrt = float(np.max(np.abs(Z_all) ** 2)) / bg_energy
            return sinr_db, max_glrt

        def run_arm(Y_frame, mode, is_h0=False):
            if mode == "HalfDuplex_TridiagUL":
                X_s, th_s = None, None
                for _ in range(4):
                    fer_h, ber_h, _, _, X_s, th_s = blind_ul_tridiag_rx(Y_hd_rx, np.zeros(Ntot), X_s, th_s)
                return fer_h, ber_h, 0.0, 0.0

            if mode == "Oracle_TapBSLO":
                Y_genie_frame = Y_frame - Y_clut + Y_clut_nopn
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, th_s = None, None
                for _ in range(4):
                    C_all = (Y_genie_frame - Y_ul_hat) @ X_fir_pinv.T
                    Y_c_hat = C_all @ X_fir.T
                    fer_o, ber_o, Y_ul_hat, _, X_s, th_s = blind_ul_tridiag_rx(
                        Y_genie_frame - Y_c_hat, phi_bs_1x[n_idx] - phi_bs_1x[L_lead], X_s, th_s
                    )
                sinr_o, glrt_o = radar_glrt(Y_genie_frame - Y_c_hat - Y_ul_hat, phi_bs_1x, r_dpss=0, compute_sinr=not is_h0)
                return fer_o, ber_o, sinr_o, glrt_o

            if mode == "LinSIC_DPSS_TridiagUL":
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, th_s = None, None
                for _ in range(4):
                    C_hat = (Y_frame - Y_ul_hat) @ X_fir_pinv.T
                    Y_c_hat = C_hat @ X_fir.T
                    fer_l, ber_l, Y_ul_hat, _, X_s, th_s = blind_ul_tridiag_rx(Y_frame - Y_c_hat, np.zeros(Ntot), X_s, th_s)
                sinr_l, glrt_l = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, np.zeros(M_len), r_dpss=1, compute_sinr=not is_h0)
                return fer_l, ber_l, sinr_l, glrt_l

            if mode == "LiMasmoudi18_TridiagUL":
                theta_si = np.zeros(Ntot)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, th_s = None, None
                sig2_p = max(sig2_bs_1x, 1e-8)
                ab_tri = np.zeros((2, Ntot))
                ab_tri[0, 1:] = -1.0 / sig2_p
                ab_tri[1, :] = 2.0 / sig2_p
                ab_tri[1, 0] = 1.0 / sig2_p + 1.0
                ab_tri[1, -1] = 1.0 / sig2_p
                C_0 = Y_frame @ X_fir_pinv.T
                Sigma_inv = np.eye(M_R) / max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1.0)
                for _ in range(4):
                    Y_obs = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_si)[None, :]
                    C_hat = Y_obs @ X_fir_pinv.T
                    U_c = C_hat @ X_fir.T
                    if sig2_bs_1x > 0:
                        SU = Sigma_inv @ U_c
                        w_diag = np.real(np.sum(np.conj(U_c) * SU, axis=0))
                        for _ in range(2):
                            Z_cur = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_si)[None, :]
                            grad = np.imag(np.sum(np.conj(SU) * Z_cur, axis=0))
                            l_th = np.zeros(Ntot)
                            l_th[:-1] += (theta_si[:-1] - theta_si[1:]) / sig2_p
                            l_th[1:] += (theta_si[1:] - theta_si[:-1]) / sig2_p
                            l_th[0] += theta_si[0]
                            ab_c = ab_tri.copy()
                            ab_c[1, :] += w_diag
                            theta_si += 0.8 * solveh_banded(ab_c, grad - l_th, lower=False)
                    Y_c_hat = U_c * np.exp(1j * theta_si)[None, :]
                    fer_lm, ber_lm, Y_ul_hat, Sigma_hat, X_s, th_s = blind_ul_tridiag_rx(
                        Y_frame - Y_c_hat, -theta_si, X_s, th_s
                    )
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * np.eye(M_R))
                sinr_lm, glrt_lm = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, np.zeros(M_len), r_dpss=1, compute_sinr=not is_h0)
                return fer_lm, ber_lm, sinr_lm, glrt_lm

            if mode == "Keskin_DomTap_TridiagUL":
                C_0 = Y_frame @ X_fir_pinv.T
                C_pos0 = C_0[:, len(pre_lags) :]
                l_dom = int(np.argmax(np.sum(np.abs(C_pos0[:, 1:]) ** 2, axis=0))) + 1
                delta_1 = np.zeros(M_len)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, th_s = None, None
                Sigma_inv = np.eye(M_R) / max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1.0)
                for _ in range(4):
                    phi_1 = np.cumsum(delta_1)
                    B_pos = np.column_stack([
                        x_dl_1x[n_idx - l] * np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])) for l in pos_lags
                    ])
                    B_all = np.hstack([B_pre, B_pos])
                    C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    C_pos = C_all[:, len(pre_lags) :]
                    if sig2_bs_1x > 0:
                        others = [l for l in pos_lags if l != l_dom]
                        Y_other = C_all[:, : len(pre_lags)] @ B_pre.T + C_pos[:, others] @ B_pos[:, others].T
                        U_dom = C_pos[:, l_dom : l_dom + 1] * B_pos[:, l_dom][None, :]
                        Res_dom = (Y_frame - Y_ul_hat - Y_other) - U_dom
                        SU = Sigma_inv @ U_dom
                        w_dom = np.real(np.sum(np.conj(U_dom) * SU, axis=0))
                        g_dom = -np.imag(np.sum(np.conj(SU) * Res_dom, axis=0))
                        ab1 = np.zeros((l_dom, M_len))
                        ab1[-1, :] = 1.0 / sig2_bs_1x
                        rhs1 = -delta_1 / sig2_bs_1x
                        for r1 in range(l_dom):
                            idx_m = n_idx - r1
                            rhs1[idx_m] += g_dom
                            ab1[-1, idx_m] += w_dom
                            for r2 in range(r1 + 1, l_dom):
                                ab1[l_dom - 1 - (r2 - r1), idx_m] += w_dom
                        delta_1 += 0.75 * solveh_banded(ab1, rhs1, lower=False)
                        delta_1[L_lead : L_lead + Ntot] -= np.mean(delta_1[L_lead : L_lead + Ntot])
                    phi_1 = np.cumsum(delta_1)
                    B_pos = np.column_stack([
                        x_dl_1x[n_idx - l] * np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])) for l in pos_lags
                    ])
                    B_all = np.hstack([B_pre, B_pos])
                    C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    Y_c_hat = C_all @ B_all.T
                    fer_k, ber_k, Y_ul_hat, Sigma_hat, X_s, th_s = blind_ul_tridiag_rx(
                        Y_frame - Y_c_hat, phi_1[n_idx] - phi_1[L_lead], X_s, th_s
                    )
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.1 * np.eye(M_R))
                sinr_k, glrt_k = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, phi_1, r_dpss=0, compute_sinr=not is_h0)
                return fer_k, ber_k, sinr_k, glrt_k

            derot_ul = (mode == "Prop_MultiLag_CrossLink")
            delta_i = np.zeros(M_len)
            Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
            X_s, th_s = None, None
            C_0 = Y_frame @ X_fir_pinv.T
            Sigma_inv = np.eye(M_R) / max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1.0)
            for _ in range(4):
                phi_i = np.cumsum(delta_i)
                B_pos = np.column_stack([
                    x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                ])
                B_all = np.hstack([B_pre, B_pos])
                C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                C_pos = C_all[:, len(pre_lags) :]
                if sig2_bs_1x > 0:
                    for _ in range(2):
                        phi_i = np.cumsum(delta_i)
                        S_lags = np.array([
                            x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                        ])
                        Comp = C_pos.T[:, :, None] * S_lags[:, None, :]
                        Y_c_cur = C_all[:, : len(pre_lags)] @ B_pre.T + np.sum(Comp, axis=0)
                        Res_c = (Y_frame - Y_ul_hat) - Y_c_cur
                        V = np.cumsum(Comp[1:][::-1], axis=0)[::-1]
                        V_2d = np.transpose(V, (1, 0, 2)).reshape(M_R, L_max_pos * Ntot)
                        SV = np.transpose((Sigma_inv @ V_2d).reshape(M_R, L_max_pos, Ntot), (1, 0, 2))
                        SRes = Sigma_inv @ Res_c
                        grad_r = -np.imag(np.sum(np.conj(V) * SRes[None, :, :], axis=1))
                        G_mat = np.einsum("rmn,smn->rsn", V.conj(), SV, optimize=True).real
                        ab = np.zeros((L_max_pos, M_len))
                        ab[-1, :] = 1.0 / sig2_bs_1x
                        rhs = -delta_i / sig2_bs_1x
                        for r1 in range(L_max_pos):
                            idx_m = n_idx - r1
                            rhs[idx_m] += grad_r[r1]
                            ab[-1, idx_m] += G_mat[r1, r1]
                            for d_off in range(1, L_max_pos - r1):
                                ab[L_max_pos - 1 - d_off, idx_m] += G_mat[r1 + d_off, r1]
                        delta_i += 0.85 * solveh_banded(ab, rhs, lower=False)
                        delta_i[L_lead : L_lead + Ntot] -= np.mean(delta_i[L_lead : L_lead + Ntot])
                phi_i = np.cumsum(delta_i)
                B_pos = np.column_stack([
                    x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                ])
                B_all = np.hstack([B_pre, B_pos])
                C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                Y_c_hat = C_all @ B_all.T
                ul_corr = (phi_i[n_idx] - phi_i[L_lead]) if derot_ul else np.zeros(Ntot)
                fer_p, ber_p, Y_ul_hat, Sigma_hat, X_s, th_s = blind_ul_tridiag_rx(Y_frame - Y_c_hat, ul_corr, X_s, th_s)
                Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * np.eye(M_R))
            sinr_p, glrt_p = radar_glrt(Y_frame - Y_c_hat - Y_ul_hat, phi_i, r_dpss=0, compute_sinr=not is_h0)
            return fer_p, ber_p, sinr_p, glrt_p

        for a in ARMS:
            f_1, b_1, snr_1, g_1 = run_arm(Y_rx_H1, a, is_h0=False)
            out["fer"][a].append(f_1)
            out["ber"][a].append(b_1)
            if a != "HalfDuplex_TridiagUL":
                out["sinr"][a].append(snr_1)
                out["h1"][a].append(g_1)
                _, _, _, g_0 = run_arm(Y_rx_H0, a, is_h0=True)
                out["h0"][a].append(g_0)
    return out


def run_parallel_condition(waveform, f3db_bs, snr_ul_db, n_trials, n_workers, out_dir):
    t0 = time.time()
    os.makedirs(out_dir, exist_ok=True)
    shards = [list(range(w, n_trials, n_workers)) for w in range(n_workers)]
    shards = [s for s in shards if len(s) > 0]
    procs = []
    shard_files = []
    for w_i, sh in enumerate(shards):
        sf = os.path.join(out_dir, f"shard_{waveform}_{int(f3db_bs)}_{int(snr_ul_db)}_{w_i}.json")
        shard_files.append(sf)
        cmd = [
            sys.executable,
            os.path.abspath(__file__),
            "--shard-waveform", waveform,
            "--shard-f3db", str(f3db_bs),
            "--shard-snr", str(snr_ul_db),
            "--shard-indices", ",".join(map(str, sh)),
            "--shard-out", sf,
        ]
        procs.append(subprocess.Popen(cmd))
    for p in procs:
        rc = p.wait()
        if rc != 0:
            raise RuntimeError(f"Worker exited with code {rc}")

    merged = {
        "fer": {a: [] for a in ARMS},
        "ber": {a: [] for a in ARMS},
        "sinr": {a: [] for a in ARMS if a != "HalfDuplex_TridiagUL"},
        "h1": {a: [] for a in ARMS if a != "HalfDuplex_TridiagUL"},
        "h0": {a: [] for a in ARMS if a != "HalfDuplex_TridiagUL"},
    }
    for sf in shard_files:
        with open(sf, "r") as f:
            d = json.load(f)
        for k in merged:
            for a in merged[k]:
                merged[k][a].extend(d[k][a])
        os.remove(sf)

    print(
        f"\n--- [{waveform}] f3dB={f3db_bs/1e3:.0f}kHz | UL SNR={snr_ul_db:4.1f}dB (post-MRC~{snr_ul_db+9.0:.1f}dB) "
        f"| trials={n_trials} | {time.time()-t0:.1f}s ---"
    )
    print(
        f"  {'HalfDuplex_TridiagUL':24s} | Coded FER = {np.mean(merged['fer']['HalfDuplex_TridiagUL']):.3f} "
        f"| BER = {np.mean(merged['ber']['HalfDuplex_TridiagUL']):.5f}"
    )
    for a in merged["sinr"]:
        thr_95 = float(np.percentile(merged["h0"][a], 95))
        pd_05 = float(np.mean(np.array(merged["h1"][a]) > thr_95))
        thr_max = float(np.max(merged["h0"][a]))
        pd_max = float(np.mean(np.array(merged["h1"][a]) > thr_max))
        print(
            f"  {a:24s} | Coded FER = {np.mean(merged['fer'][a]):.3f} | BER = {np.mean(merged['ber'][a]):.5f} "
            f"| Tgt SINR = {np.mean(merged['sinr'][a]):+6.2f} dB | Pd(Pfa=0.05)={pd_05:.2f} Pd(>maxH0)={pd_max:.2f}"
        )
    sys.stdout.flush()
    return merged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--out-dir", type=str, default="/data/guoyikun/tmp/funnel_h_r24/shards_d2d")
    ap.add_argument("--shard-waveform", type=str, default=None)
    ap.add_argument("--shard-f3db", type=float, default=0.0)
    ap.add_argument("--shard-snr", type=float, default=10.0)
    ap.add_argument("--shard-indices", type=str, default=None)
    ap.add_argument("--shard-out", type=str, default=None)
    args = ap.parse_args()

    if args.shard_waveform is not None:
        idxs = [int(x) for x in args.shard_indices.split(",") if x.strip()]
        res = run_single_condition_trials(args.shard_waveform, args.shard_f3db, args.shard_snr, idxs)
        with open(args.shard_out, "w") as f:
            json.dump(res, f)
        return

    print(f"[Python executable check: {sys.executable}]")
    run_parallel_condition("AFDM", 0.0, 8.0, n_trials=16, n_workers=args.workers, out_dir=args.out_dir)
    for snr_db in [6.0, 9.0, 12.0, 15.0]:
        run_parallel_condition("AFDM", 35e3, snr_db, n_trials=32, n_workers=args.workers, out_dir=args.out_dir)
    for snr_db in [9.0, 15.0]:
        run_parallel_condition("OFDM", 35e3, snr_db, n_trials=32, n_workers=args.workers, out_dir=args.out_dir)


if __name__ == "__main__":
    main()
