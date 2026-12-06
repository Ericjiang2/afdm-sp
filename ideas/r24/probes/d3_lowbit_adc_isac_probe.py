#!/usr/bin/env python3
"""Cycle 3 Probe (d3): Low-Resolution RX ADC (3-bit / 4-bit) Monostatic Full-Duplex ISAC under +35 dB Static Clutter.
Anchors:
  - Tiantian Xu et al., "Robust ISAC Transceiver Beamforming Design under Low-Resolution AD/DA Converters," arXiv:2507.15373, Jul. 2025.
  - Faruk Pasic et al., "Performance Analysis of Digital Beamforming mmWave MIMO with Low-Resolution DACs/ADCs," arXiv:2601.15831, Jan. 2026.
  - Zymnis, Boyd & Candes (IEEE SPL 2010) + Mo, Schniter & Heath (IEEE TSP 2018) + Zhang et al. (IEEE TSP 2022).

Tests GATES.md §3 Question 1 & Question 3 (Two-Pole Squeeze):
  1. Unquantized_16bit        : Clean 16-bit ADC reference (verifies 0-error baseline lock).
  2. Pub_Bussgang_LinSIC      : Published AQNM/Bussgang linear FIR clutter cancellation + R1 optimal AGC + R3 UL IC (Xu'25 / Balti'22).
  3. Steelman_ProbitEM_R3     : Textbook Concave Probit-Newton Clutter ML + Exact Interval Inverse-Mills-Ratio Heteroscedastic De-Quantizer
                                (Q-GAMP / EM with threshold shift [L - u_hat, U - u_hat] and 4 outer R3 soft-symbol iterations).
  4. Oracle_TrueClutter_QEM   : GATES §3 Q3 Genie upper bound — gifts EXACT unquantized analog clutter u_clut[r, n] into interval likelihood!
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import sys
import json
import time
import argparse
import subprocess
import numpy as np
from scipy.special import log_ndtr
from scipy.linalg import solve_triangular


def make_daft(N, c1, c2):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n**2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (n**2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    return (L2[:, None] * F) * L1[None, :]


def ula_steering(M_ant, theta_rad):
    return np.exp(1j * np.pi * np.arange(M_ant) * np.sin(theta_rad))


def make_conv_trellis():
    n_states = 64
    g0, g1 = 0o133, 0o171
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
        cand = pm[PREV_ST] + p0 * llr_coded[2 * t] + p1 * llr_coded[2 * t + 1]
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
for _ic in range(16):
    _b0, _b1, _b2, _b3 = (_ic >> 3) & 1, (_ic >> 2) & 1, (_ic >> 1) & 1, _ic & 1
    CONST_BITS[_ic] = [_b0, _b1, _b2, _b3]
    CONST_16QAM[_ic] = GRAY_PAM4[2 * _b0 + _b1] + 1j * GRAY_PAM4[2 * _b2 + _b3]


def quantize_with_intervals(Y, n_bits, clip_factor=3.2):
    """Uniform mid-riser b-bit I/Q ADC returning midpoint Y_mid AND exact [L, U] intervals (+/-inf on overload bins)."""
    rms = np.sqrt(np.mean(np.abs(Y) ** 2, axis=1, keepdims=True) / 2.0) + 1e-12
    vmax = clip_factor * rms  # (M_R, 1)
    n_lev = 2**n_bits
    step = 2.0 * vmax / n_lev

    def q_rail(u):
        k = np.clip(np.floor((u + vmax) / step).astype(int), 0, n_lev - 1)
        lo = -vmax + k * step
        hi = lo + step
        mid = lo + 0.5 * step
        lo = np.where(k == 0, -1e9 * vmax, lo)
        hi = np.where(k == n_lev - 1, +1e9 * vmax, hi)
        return mid, lo, hi

    mr, lr, hr = q_rail(Y.real)
    mi, li, hi = q_rail(Y.imag)
    return mr + 1j * mi, lr, hr, li, hi, step


def trunc_normal_moments(mu, sigma, lo, hi):
    """Exact E[Z | Z in [lo, hi]] and Var(Z | Z in [lo, hi]) for Z ~ N(mu, sigma^2), numerically stable far in tails!"""
    inv_s = 1.0 / np.maximum(sigma, 1e-9)
    a = (lo - mu) * inv_s
    b = (hi - mu) * inv_s
    # Stable log(Phi(b) - Phi(a)) using symmetry when both a, b > 0
    flip = (a > 0.0) & (b > 0.0)
    a_s = np.where(flip, -b, a)
    b_s = np.where(flip, -a, b)
    # Now b_s >= a_s and either a_s <= 0
    lb = log_ndtr(b_s)
    la = log_ndtr(a_s)
    diff_l = np.maximum(lb - la, 1e-30)
    log_prob = lb + np.log(-np.expm1(-diff_l))

    log_phi_a = -0.5 * np.log(2.0 * np.pi) - 0.5 * np.minimum(a**2, 500.0)
    log_phi_b = -0.5 * np.log(2.0 * np.pi) - 0.5 * np.minimum(b**2, 500.0)
    ra = np.where(lo < -1e6, 0.0, np.exp(np.clip(log_phi_a - log_prob, -80.0, 40.0)))
    rb = np.where(hi > +1e6, 0.0, np.exp(np.clip(log_phi_b - log_prob, -80.0, 40.0)))

    # Clamp extreme empty-interval outliers cleanly to nearest interval endpoint
    ez_std = ra - rb
    a_fin = np.where(lo < -1e6, 0.0, a)
    b_fin = np.where(hi > +1e6, 0.0, b)
    vz_std = np.clip(1.0 + a_fin * ra - b_fin * rb - ez_std**2, 0.02, 1.5)

    mean_z = np.clip(mu + sigma * ez_std, lo, hi)
    var_z = (sigma**2) * vz_std
    return mean_z, var_z


def probit_fit_clutter_rail(X_mat, y_init, lo_r, hi_r, sigma_eff, n_newton=5):
    """Concave Probit/Tobit Newton-Raphson ML fit of u = X_mat @ c_r given y in [lo_r, hi_r] (Zymnis-Boyd SPL 2010)."""
    XtX_inv_Xt = np.linalg.pinv(X_mat)
    c_hat = XtX_inv_Xt @ y_init
    for _ in range(n_newton):
        u = X_mat @ c_hat
        # EM / Generalized-residual step: E[z | z in [lo, hi], z ~ N(u, sigma_eff^2)] -> exact monotonic MM/EM ascent!
        z_post, _ = trunc_normal_moments(u, sigma_eff, lo_r, hi_r)
        c_hat = XtX_inv_Xt @ z_post
    return X_mat @ c_hat


def run_worker(n_bits, snr_ul_db, clip_factor, trial_indices, base_seed):
    N, Ncp, M, M_R = 128, 16, 8, 8
    Nsym = N + Ncp
    Ntot = M * Nsym
    c1 = 3.0 / (2.0 * N)
    c2 = 1.0 / (2.0 * N * np.pi)
    A_mod = make_daft(N, c1, c2)
    AH_mod = A_mod.conj().T

    ul_lags = np.arange(0, 5)
    n_ul = len(ul_lags)
    obs_win = np.array([(idx_o % N) for idx_o in range(-5 * 3 - 2, 3)], dtype=int)
    guard_mask = np.zeros(N, dtype=bool)
    for idx_g in range(-18, 19):
        guard_mask[idx_g % N] = True
    data_idx = np.where(~guard_mask)[0]
    N_data = len(data_idx)
    n_coded = N_data * M * 4
    n_info = n_coded // 2 - 6

    rng_int = np.random.default_rng(999)
    inter = rng_int.permutation(n_coded)
    deinter = np.argsort(inter)
    n_loc = np.arange(N)

    def cpp_factor(n_arr, l_v):
        res = np.ones(len(n_arr), dtype=complex)
        low = (n_arr - l_v) < 0
        if np.any(low):
            res[low] = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_arr[low] - l_v)))
        return res

    def mod_syms(X_g):
        cols = X_g.shape[1]
        out = np.zeros(cols * Nsym, dtype=complex)
        n_cp = np.arange(-Ncp, 0)
        cpp_ph = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp))
        S_m = AH_mod @ X_g
        for m in range(cols):
            s = S_m[:, m]
            out[m * Nsym : m * Nsym + Ncp] = s[N - Ncp :] * cpp_ph
            out[m * Nsym + Ncp : (m + 1) * Nsym] = s
        return out

    rng_p = np.random.default_rng(777)
    X_pil = np.zeros((N, M), dtype=complex)
    X_pil[0, :] = np.sqrt(N - N_data) * np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=M))
    B_pil = [
        np.column_stack([A_mod @ ((AH_mod @ X_pil[:, m])[(n_loc - lp) % N] * cpp_factor(n_loc, lp)) for lp in ul_lags])
        for m in range(M)
    ]
    AD = AH_mod[:, data_idx]
    AD_lags = np.array([cpp_factor(n_loc, lp)[:, None] * AD[(n_loc - lp) % N, :] for lp in ul_lags])
    AD_H_2d = np.transpose(AD_lags.conj(), (2, 0, 1)).reshape(N_data, n_ul * N)
    Cross_AD = np.zeros((n_ul, n_ul, N_data, N_data), dtype=complex)
    for i1 in range(n_ul):
        for i2 in range(n_ul):
            Cross_AD[i1, i2] = AD_lags[i1].conj().T @ AD_lags[i2]
    Cross_flat = Cross_AD.reshape(n_ul * n_ul, N_data * N_data)

    L_lead = Nsym
    n_idx = np.arange(L_lead, L_lead + Ntot)
    clut_lags = np.arange(0, 14)
    P_clut = 10 ** (35.0 / 10.0)
    P_ul = 10 ** (snr_ul_db / 10.0)
    P_tgt = 10 ** (-12.5 / 10.0)

    beam_grid = np.linspace(-0.95, 0.95, 16)
    A_beams = np.array([ula_steering(M_R, th) for th in beam_grid])
    dop_grid = np.concatenate([np.linspace(-2.5, -0.7, 10), np.linspace(0.7, 2.5, 10)])
    D_mat = np.exp(-1j * 2 * np.pi * dop_grid[:, None] * np.arange(Ntot)[None, :] / Ntot)

    arms = ["Unquantized_16bit", "Pub_Bussgang_LinSIC", "Steelman_ProbitEM_R3", "Oracle_TrueClutter_QEM"]
    out = {"fer": {a: [] for a in arms}, "ber": {a: [] for a in arms}, "h1": {a: [] for a in arms}, "h0": {a: [] for a in arms}}

    for tr in trial_indices:
        rng = np.random.default_rng(base_seed + tr * 10007)
        X_dl = CONST_16QAM[rng.integers(0, 16, size=(N, M + 1))]
        x_dl = mod_syms(X_dl)
        X_fir = np.column_stack([x_dl[n_idx - l] for l in clut_lags])
        X_fir_pinv = np.linalg.pinv(X_fir)
        Q_z, _ = np.linalg.qr(X_fir, mode="reduced")

        # 6 spatial static clutter scatterers across lags 1..12
        Y_clut = np.zeros((M_R, Ntot), dtype=complex)
        for q_i in range(6):
            lag_q = int(1 + 2 * q_i)
            amp_q = np.sqrt(P_clut / 12.0) * (rng.standard_normal() + 1j * rng.standard_normal())
            Y_clut += (amp_q * ula_steering(M_R, rng.uniform(-1.0, 1.0)))[:, None] * x_dl[None, n_idx - lag_q]

        # Moving weak target
        lag_t = int(rng.integers(5, 12))
        nu_t = float(rng.choice([-1, 1]) * rng.uniform(0.9, 2.1))
        a_t = ula_steering(M_R, rng.uniform(-0.85, 0.85))
        Y_tgt = (
            np.sqrt(P_tgt)
            * np.exp(1j * rng.uniform(0, 2 * np.pi))
            * a_t[:, None]
            * (x_dl[n_idx - lag_t] * np.exp(1j * 2 * np.pi * nu_t * np.arange(Ntot) / Ntot))[None, :]
        )

        # Coded 16-QAM Uplink
        info_bits = rng.integers(0, 2, size=n_info)
        cb = conv_encode(info_bits)
        ib = cb[inter].reshape(N_data, M, 4)
        sidx = (ib[:, :, 0] << 3) | (ib[:, :, 1] << 2) | (ib[:, :, 2] << 1) | ib[:, :, 3]
        X_ul = X_pil.copy()
        X_ul[data_idx, :] = CONST_16QAM[sidx]
        s_ul = np.concatenate([mod_syms(CONST_16QAM[rng.integers(0, 16, size=(N, 1))]), mod_syms(X_ul)])
        Y_ul = np.zeros((M_R, Ntot), dtype=complex)
        for p_i in range(3):
            lp = int(p_i + 1)
            dop_u = np.exp(1j * 2 * np.pi * rng.uniform(-0.04, 0.04) * np.arange(Ntot) / N)
            gp = np.sqrt(P_ul / 6.0) * (rng.standard_normal() + 1j * rng.standard_normal())
            Y_ul += (gp * ula_steering(M_R, rng.uniform(-0.9, 0.9)))[:, None] * (s_ul[L_lead + np.arange(Ntot) - lp] * dop_u)[None, :]

        W = np.sqrt(0.5) * (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot)))
        Y_analog_H1 = Y_clut + Y_tgt + Y_ul + W
        Y_analog_H0 = Y_clut + Y_ul + W

        def decode_ul_and_recon(Y_eff, var_sample=None):
            """Exact heteroscedastic inverse-variance UL channel estimation + LMMSE soft demapping."""
            H_hat = np.zeros((M, M_R, n_ul), dtype=complex)
            pil_res = []
            for m in range(M):
                Ym_td = Y_eff[:, m * Nsym + Ncp : (m + 1) * Nsym]
                Ym_obs = (Ym_td @ A_mod.T)[:, obs_win]
                Bm = B_pil[m][obs_win, :]
                H_m = (np.linalg.solve(Bm.conj().T @ Bm + 1e-4 * np.eye(n_ul), Bm.conj().T @ Ym_obs.T)).T
                H_hat[m] = H_m
                pil_res.append(Ym_obs - H_m @ Bm.T)
            R_p = np.hstack(pil_res)
            sig2_emp = max(float(np.mean(np.abs(R_p) ** 2)), 0.05)

            llr_g = np.zeros((N_data, M, 4))
            X_soft = X_pil.copy()
            for m in range(M):
                sl_sym = slice(m * Nsym + Ncp, (m + 1) * Nsym)
                Ym_td = Y_eff[:, sl_sym]
                H_m = H_hat[m]
                Y_d = Ym_td - (H_m @ B_pil[m].T) @ np.conj(A_mod)
                if var_sample is None:
                    prec_m = np.full(N, 1.0 / sig2_emp)
                else:
                    # Rescale relative heteroscedastic variances to match empirical pilot residual scale!
                    rel_v = np.mean(var_sample[:, sl_sym], axis=0)
                    rel_v = rel_v / max(float(np.mean(rel_v)), 1e-6)
                    prec_m = 1.0 / np.maximum(sig2_emp * rel_v, 0.05)
                Y_dw = Y_d * prec_m[None, :]
                K_mat = H_m.conj().T @ H_m
                AD_w = AD_lags * np.sqrt(prec_m)[None, :, None]
                Gram_d = np.eye(N_data, dtype=complex)
                rhs_d = np.zeros(N_data, dtype=complex)
                z_lags = H_m.conj().T @ Y_dw
                for i1 in range(n_ul):
                    rhs_d += AD_lags[i1].conj().T @ z_lags[i1]
                    for i2 in range(n_ul):
                        Gram_d += K_mat[i1, i2] * (AD_w[i1].conj().T @ AD_w[i2])
                L_ch = np.linalg.cholesky(Gram_d)
                L_inv = solve_triangular(L_ch, np.eye(N_data), lower=True, check_finite=False)
                xh = L_inv.conj().T @ (L_inv @ rhs_d)
                pv = np.sum(np.abs(L_inv) ** 2, axis=0)
                gd = np.maximum(1.0 - pv, 1e-3)
                xu = xh / gd
                ev = np.maximum(pv / gd, 0.015)
                met = -(np.abs(xu[:, None] - CONST_16QAM[None, :]) ** 2) / ev[:, None]
                for bp in range(4):
                    llr_g[:, m, bp] = np.clip(
                        np.max(met[:, CONST_BITS[:, bp] == 1], axis=1) - np.max(met[:, CONST_BITS[:, bp] == 0], axis=1),
                        -25.0,
                        25.0,
                    )
                lw = met - np.max(met, axis=1, keepdims=True)
                pr = np.exp(lw)
                pr /= np.sum(pr, axis=1, keepdims=True)
                X_soft[data_idx, m] = pr @ CONST_16QAM

            s_hat = np.pad(mod_syms(X_soft), (6, 0), mode="constant")
            Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
            for m in range(M):
                sl = slice(m * Nsym, (m + 1) * Nsym)
                B_sl = np.column_stack([s_hat[6 + np.arange(m * Nsym, (m + 1) * Nsym) - lp] for lp in ul_lags])
                Y_ul_hat[:, sl] = H_hat[m] @ B_sl.T
            Y_ul_hat[:, :5] = 0.0
            return llr_g.reshape(-1)[deinter], Y_ul_hat

        def radar_glrt(Y_res, var_sample=None):
            if var_sample is not None:
                w_r = 1.0 / np.maximum(var_sample, 0.25)
                w_r /= np.mean(w_r)
                Y_in = Y_res * w_r
            else:
                Y_in = Y_res
            Yc = Y_in - (Y_in @ np.conj(Q_z)) @ Q_z.T
            n_psd = float(np.mean(np.abs(Yc) ** 2)) * M_R + 1e-12
            Yb = A_beams.conj() @ Yc
            s_cands = np.array([x_dl[n_idx - lc] for lc in range(4, 13)])
            Cand = (s_cands[:, None, :] * np.conj(D_mat)[None, :, :]).reshape(-1, Ntot)
            Cand_p = Cand - (Cand @ np.conj(Q_z)) @ Q_z.T
            norms2 = np.sum(np.abs(Cand_p) ** 2, axis=1) + 1e-12
            Z = Yb @ np.conj(Cand_p).T
            return float(np.max((np.abs(Z) ** 2) / (norms2[None, :] * n_psd)))

        def eval_all(Y_in_analog, is_h0=False):
            res_d = {}
            # 1. Unquantized 16-bit
            Y_ul_h = np.zeros((M_R, Ntot), dtype=complex)
            for _ in range(4):
                Yc_h = ((Y_in_analog - Y_ul_h) @ X_fir_pinv.T) @ X_fir.T
                llr_u, Y_ul_h = decode_ul_and_recon(Y_in_analog - Yc_h)
            g_u = radar_glrt(Y_in_analog - Yc_h - Y_ul_h)
            res_d["Unquantized_16bit"] = (llr_u, g_u)

            # Quantize to n_bits
            Yq, lr, hr, li, hi, step = quantize_with_intervals(Y_in_analog, n_bits, clip_factor=clip_factor)

            # 2. Pub_Bussgang_LinSIC
            Y_ul_b = np.zeros((M_R, Ntot), dtype=complex)
            for _ in range(4):
                Yc_b = ((Yq - Y_ul_b) @ X_fir_pinv.T) @ X_fir.T
                llr_b, Y_ul_b = decode_ul_and_recon(Yq - Yc_b)
            g_b = radar_glrt(Yq - Yc_b - Y_ul_b)
            res_d["Pub_Bussgang_LinSIC"] = (llr_b, g_b)

            # 3. Steelman_ProbitEM_R3 (Concave Probit Clutter ML + Exact EP/GAMP Unbiased Extrinsic De-Quantizer + R3!)
            X_real = np.vstack([np.hstack([X_fir.real, -X_fir.imag]), np.hstack([X_fir.imag, X_fir.real])])  # (2*Ntot, 2*L_c)
            U_clut_est = np.zeros((M_R, Ntot), dtype=complex)
            Y_ul_p = np.zeros((M_R, Ntot), dtype=complex)
            rem_ul_var = P_ul
            for it_p in range(4):
                v_tot_r = 0.5 * (rem_ul_var + 1.0)
                sig_eff = float(np.sqrt(v_tot_r))
                for r_i in range(M_R):
                    lo_both = np.concatenate([lr[r_i] - Y_ul_p[r_i].real, li[r_i] - Y_ul_p[r_i].imag])
                    hi_both = np.concatenate([hr[r_i] - Y_ul_p[r_i].real, hi[r_i] - Y_ul_p[r_i].imag])
                    y_init = np.concatenate([(Yq[r_i] - Y_ul_p[r_i]).real, (Yq[r_i] - Y_ul_p[r_i]).imag])
                    u_fit = probit_fit_clutter_rail(X_real, y_init, lo_both, hi_both, sig_eff, n_newton=6)
                    U_clut_est[r_i] = u_fit[:Ntot] + 1j * u_fit[Ntot:]
                v_prior = 0.5 * (P_ul + 1.0) if it_p == 0 else max(0.5 * (0.20 * P_ul + 1.0), 0.55)
                s_prior = float(np.sqrt(v_prior))
                z_pr = np.zeros_like(lr) if it_p == 0 else Y_ul_p.real
                z_pi = np.zeros_like(li) if it_p == 0 else Y_ul_p.imag
                yr_post, vr_post = trunc_normal_moments(z_pr, s_prior, lr - U_clut_est.real, hr - U_clut_est.real)
                yi_post, vi_post = trunc_normal_moments(z_pi, s_prior, li - U_clut_est.imag, hi - U_clut_est.imag)
                denom_r = np.maximum(v_prior - vr_post, 0.08 * v_prior)
                denom_i = np.maximum(v_prior - vi_post, 0.08 * v_prior)
                rr_like = z_pr + (yr_post - z_pr) * (v_prior / denom_r)
                ri_like = z_pi + (yi_post - z_pi) * (v_prior / denom_i)
                vr_eff = 0.5 + vr_post * (v_prior / denom_r)
                vi_eff = 0.5 + vi_post * (v_prior / denom_i)
                Y_deq_p = rr_like + 1j * ri_like
                var_tot_p = vr_eff + vi_eff
                llr_p, Y_ul_p = decode_ul_and_recon(Y_deq_p, var_sample=var_tot_p)
                rem_ul_var = max(float(np.mean(np.abs(Y_deq_p - Y_ul_p) ** 2)) - 1.0, 0.25)
            sig_rad_p = float(np.sqrt(0.5 * (rem_ul_var + 1.0)))
            mr_rad, _ = trunc_normal_moments(
                np.zeros_like(lr), sig_rad_p, lr - U_clut_est.real - Y_ul_p.real, hr - U_clut_est.real - Y_ul_p.real
            )
            mi_rad, _ = trunc_normal_moments(
                np.zeros_like(li), sig_rad_p, li - U_clut_est.imag - Y_ul_p.imag, hi - U_clut_est.imag - Y_ul_p.imag
            )
            # Exact Probit Rao score = ez_std / sig_rad = mean_z / sig_rad^2 (Host-Madsen & Handel TSP 2000; already Fisher-weighted!)
            g_p = radar_glrt((mr_rad + 1j * mi_rad) / (sig_rad_p**2), var_sample=None)
            res_d["Steelman_ProbitEM_R3"] = (llr_p, g_p)

            # 4. Oracle_TrueClutter_QEM (GATES §3 Q3 Genie Upper Bound: exact analog Y_clut + exact Probit Rao score!)
            Y_ul_o = np.zeros((M_R, Ntot), dtype=complex)
            rem_o = P_ul
            for it_o in range(4):
                v_prior = 0.5 * (P_ul + 1.0) if it_o == 0 else max(0.5 * (rem_o + 1.0), 0.55)
                s_prior = float(np.sqrt(v_prior))
                z_pr = np.zeros_like(lr) if it_o == 0 else Y_ul_o.real
                z_pi = np.zeros_like(li) if it_o == 0 else Y_ul_o.imag
                yr_o, vr_o = trunc_normal_moments(z_pr, s_prior, lr - Y_clut.real, hr - Y_clut.real)
                yi_o, vi_o = trunc_normal_moments(z_pi, s_prior, li - Y_clut.imag, hi - Y_clut.imag)
                denom_r = np.maximum(v_prior - vr_o, 0.08 * v_prior)
                denom_i = np.maximum(v_prior - vi_o, 0.08 * v_prior)
                rr_o = z_pr + (yr_o - z_pr) * (v_prior / denom_r)
                ri_o = z_pi + (yi_o - z_pi) * (v_prior / denom_i)
                vr_eo = 0.5 + vr_o * (v_prior / denom_r)
                vi_eo = 0.5 + vi_o * (v_prior / denom_i)
                Y_deq_o = rr_o + 1j * ri_o
                llr_o, Y_ul_o = decode_ul_and_recon(Y_deq_o, var_sample=(vr_eo + vi_eo))
                rem_o = float(np.mean(np.abs(Y_ul - Y_ul_o) ** 2))  # Genie even knows exact residual UL error scale!
            sig_rad_o = float(np.sqrt(0.5 * (rem_o + 1.0)))
            mr_ro, _ = trunc_normal_moments(
                np.zeros_like(lr), sig_rad_o, lr - Y_clut.real - Y_ul_o.real, hr - Y_clut.real - Y_ul_o.real
            )
            mi_ro, _ = trunc_normal_moments(
                np.zeros_like(li), sig_rad_o, li - Y_clut.imag - Y_ul_o.imag, hi - Y_clut.imag - Y_ul_o.imag
            )
            g_o = radar_glrt((mr_ro + 1j * mi_ro) / (sig_rad_o**2), var_sample=None)
            res_d["Oracle_TrueClutter_QEM"] = (llr_o, g_o)
            return res_d

        d_h1 = eval_all(Y_analog_H1, is_h0=False)
        d_h0 = eval_all(Y_analog_H0, is_h0=True)
        for a in arms:
            dec = viterbi_decode_llr(d_h1[a][0])
            be = int(np.sum(dec != info_bits))
            out["fer"][a].append(1.0 if be > 0 else 0.0)
            out["ber"][a].append(be / n_info)
            out["h1"][a].append(d_h1[a][1])
            out["h0"][a].append(d_h0[a][1])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--bits", type=int, default=3)
    ap.add_argument("--snr", type=float, default=16.0)
    ap.add_argument("--clip", type=float, default=3.2)
    ap.add_argument("--indices", type=str, default="0")
    ap.add_argument("--seed", type=int, default=20265500)
    ap.add_argument("--out", type=str, default=None)
    args = ap.parse_args()

    if args.worker:
        idxs = [int(x) for x in args.indices.split(",")]
        res = run_worker(args.bits, args.snr, args.clip, idxs, args.seed)
        with open(args.out, "w") as f:
            json.dump(res, f)
        return

    tmp = "/data/guoyikun/tmp/funnel_h_r24/d3_shards"
    os.makedirs(tmp, exist_ok=True)
    n_workers = 4  # Strictly <= 4 so 16 + 4 = 20 <= 20-core limit!
    n_trials = 32

    for bits in [3, 4]:
        for snr_db in [15.0, 20.0]:
            t0 = time.time()
            shards = [list(range(w, n_trials, n_workers)) for w in range(n_workers)]
            procs, files = [], []
            for wi, sh in enumerate(shards):
                sf = os.path.join(tmp, f"d3_{bits}_{int(snr_db)}_{wi}.json")
                files.append(sf)
                procs.append(
                    subprocess.Popen(
                        [
                            sys.executable,
                            os.path.abspath(__file__),
                            "--worker",
                            "--bits", str(bits),
                            "--snr", str(snr_db),
                            "--clip", "3.2",
                            "--indices", ",".join(map(str, sh)),
                            "--seed", str(20265500 + bits * 100 + int(snr_db)),
                            "--out", sf,
                        ]
                    )
                )
            for p in procs:
                assert p.wait() == 0
            arms = ["Unquantized_16bit", "Pub_Bussgang_LinSIC", "Steelman_ProbitEM_R3", "Oracle_TrueClutter_QEM"]
            merged = {k: {a: [] for a in arms} for k in ("fer", "ber", "h1", "h0")}
            for sf in files:
                with open(sf) as f:
                    d = json.load(f)
                for k in merged:
                    for a in arms:
                        merged[k][a].extend(d[k][a])
                os.remove(sf)
            print(f"\n=== d3 Low-Bit RX ADC ISAC Probe: b={bits}-bit, CNR=35dB, UL SNR={snr_db}dB (n={n_trials}, {time.time()-t0:.1f}s) ===")
            for a in arms:
                h0_s = np.sort(np.array(merged["h0"][a]))
                thr = h0_s[-2]  # empirical ~3% Pfa on n=32
                pd = float(np.mean(np.array(merged["h1"][a]) > thr))
                print(
                    f"  {a:25s} | FER={np.mean(merged['fer'][a]):.4f} | BER={np.mean(merged['ber'][a]):.5f} | Pd@Pfa3%={pd:.3f}"
                )
            sys.stdout.flush()


if __name__ == "__main__":
    main()
