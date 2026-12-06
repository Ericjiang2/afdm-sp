#!/usr/bin/env python3
"""Wave-1 Teardown Probe p2: Zero-AGC 1-Bit & 2-Bit RX ADC Massive MIMO Near-Far Doubly-Dispersive MU-MIMO.

Strict Round-25 Rule 1 (Teardown-First):
  Compares ONLY:
    (0) Sanity check at Infinite-Bit ADC (Oracle vs Steelman parity on Weak UE 2)
    (1) White-box truth upper bound:
        - Oracle_TrueH_ProbitSIC: knows exact doubly-dispersive channels H1, H2 and noise sigma_w;
          decodes UE1, then runs exact 1-bit/2-bit Probit Fisher-score / Inverse-Mills-Ratio Newton-EP + BCJR for UE2.
        - Oracle_GenieY1_Probit: additionally knows exact UE1 time waveform y1 inside Probit likelihood.
    (2) Equipped textbook Steelman (R1 + R3):
        - Steelman_BussgangIRC_R3: Linear Bussgang + SMI-IRC spatial covariance whitening + 2D-NOMP + 4-iter R3 PIC.
        - Steelman_ProbitNOMP_ProbitSIC_R3: 2D-NOMP support + exact Concave Newton Probit-ML path-gain/scale estimation
          from quantized pilots + 4-iter R3 Threshold-Shifted Probit-EP-SIC (with R1 variance inflation sweep eta).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import json
import time
import argparse
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.special import log_ndtr


from h_r25n_p1_ul_pa_pn_dd_teardown import (
    make_daft,
    conv_encode_rate,
    bcjr_decode,
    CONST_16QAM,
    CONST_BITS,
    physical_channel_matrix,
    symbols_to_llr,
    llr_to_soft_symbols,
    mmse_pic_detect,
)


def ula_vec(M_R, theta_rad):
    return np.exp(1j * np.pi * np.arange(M_R) * np.sin(theta_rad))


def quantize_iq(Y, n_bits):
    """1-bit zero-threshold comparator (zero AGC) or 2-bit AGC mid-riser quantizer returning [lo, hi] & mid."""
    if n_bits >= 16:
        return Y.copy(), None, None
    if n_bits == 1:
        # True zero-AGC 1-bit comparator: sign(Re) + j sign(Im)
        sr = np.where(Y.real >= 0.0, 1.0, -1.0)
        si = np.where(Y.imag >= 0.0, 1.0, -1.0)
        Y_mid = (sr + 1j * si) / np.sqrt(2.0)
        lo_r = np.where(sr > 0, 0.0, -1e6)
        hi_r = np.where(sr > 0, +1e6, 0.0)
        lo_i = np.where(si > 0, 0.0, -1e6)
        hi_i = np.where(si > 0, +1e6, 0.0)
        return Y_mid, (lo_r, hi_r), (lo_i, hi_i)
    # 2-bit uniform mid-riser with optimal Gaussian Lloyd-Max/AGC clip at 2.0 * rms_1d
    rms_1d = np.sqrt(np.mean(np.abs(Y) ** 2, axis=1, keepdims=True) / 2.0) + 1e-12
    vmax = 2.0 * rms_1d
    step = 2.0 * vmax / 4.0

    def q1(u):
        k = np.clip(np.floor((u + vmax) / step).astype(int), 0, 3)
        lo = -vmax + k * step
        hi = lo + step
        mid = lo + 0.5 * step
        lo = np.where(k == 0, -1e6 * vmax, lo)
        hi = np.where(k == 3, +1e6 * vmax, hi)
        return mid, lo, hi

    mr, lor, hir = q1(Y.real)
    mi, loi, hii = q1(Y.imag)
    return mr + 1j * mi, (lor, hir), (loi, hii)


def interval_score_pseudo_obs(lo_hi_r, lo_hi_i, mean_pred, eff_sigma_1d):
    """Exact Inverse-Mills-Ratio Gaussian interval posterior pseudo-observation & Fisher precision per I/Q rail!
    For z ~ N(mu, s^2) observed in [lo, hi]:
      grad_mu log P(lo <= z <= hi) = (phi(a) - phi(b)) / (s * Z)
      curv = -d^2/dmu^2 log P >= 0 (strictly log-concave!)
    Returns complex pseudo-linear residual r_eff and per-sample scalar Fisher weight w_eff (M_R, N).
    """
    s = np.maximum(eff_sigma_1d, 1e-4)

    def rail_score(lo, hi, mu):
        a = np.clip((lo - mu) / s, -30.0, 30.0)
        b = np.clip((hi - mu) / s, -30.0, 30.0)
        # Log probability of interval [a, b] using log_ndtr
        # P(a < Z < b) = Phi(b) - Phi(a)
        # Stable computation via symmetry when a > 0: P(a < Z < b) = Phi(-a) - Phi(-b)
        flip = a > 0.0
        a_use = np.where(flip, -b, a)
        b_use = np.where(flip, -a, b)
        lp_hi = log_ndtr(b_use)
        lp_lo = log_ndtr(a_use)
        diff = np.maximum(lp_hi - lp_lo, 1e-15)
        log_prob = lp_hi + np.log1p(-np.exp(-diff))
        # Normal pdf log: -0.5*x^2 - 0.5*log(2*pi)
        c0 = -0.5 * np.log(2.0 * np.pi)
        r_a = np.where(lo < -1e4, 0.0, np.exp(np.clip(c0 - 0.5 * a * a - log_prob, -60.0, 30.0)))
        r_b = np.where(hi > +1e4, 0.0, np.exp(np.clip(c0 - 0.5 * b * b - log_prob, -60.0, 30.0)))
        if np.any(flip):
            # Sign unchanged because r_a - r_b uses original a, b with exact log_prob!
            pass
        u1 = (r_a - r_b) / s  # d/dmu log P
        term2 = np.where(lo < -1e4, 0.0, a * r_a) - np.where(hi > +1e4, 0.0, b * r_b)
        curv = np.maximum((u1 * s) ** 2 - term2 / (s ** 2 + 1e-12) * (s ** 2), 1e-6) / (s ** 2)
        # Wait: exact identity: -d^2/dmu^2 log P = [ (r_a - r_b)^2 + a*r_a - b*r_b ] / s^2
        curv = np.clip(((r_a - r_b) ** 2 + np.where(lo < -1e4, 0.0, a * r_a) - np.where(hi > +1e4, 0.0, b * r_b)) / (s ** 2), 1e-5, 1.0 / (s ** 2))
        return u1, curv

    gr, wr = rail_score(lo_hi_r[0], lo_hi_r[1], mean_pred.real)
    gi, wi = rail_score(lo_hi_i[0], lo_hi_i[1], mean_pred.imag)
    # Complex circularized Fisher weight w_c = 0.5*(wr + wi) and score g_c = gr + 1j*gi
    # For CN(0, sigma_c^2) with sigma_1d^2 = sigma_c^2 / 2, real score is (2/sigma_c^2)*(y - mu), so w_1d = 1/sigma_1d^2 = 2/sigma_c^2!
    w_1d = 0.5 * (wr + wi)
    g_c = gr + 1j * gi
    return g_c, w_1d


def probit_weighted_mmse_pic(lo_hi_r, lo_hi_i, y_other_pred, H_user, Phi_H_data, x_pilot_user, s_mean, s_var, sigma_1d):
    """1-step Laplace/EP Gauss-Newton linearization around y_other_pred + H_user*(x_p + Phi_H_d s_mean) + MMSE-PIC."""
    M_R, N = y_other_pred.shape
    N_d = Phi_H_data.shape[1]
    u_user_mean = np.array([H_user[m] @ (x_pilot_user + Phi_H_data @ s_mean) for m in range(M_R)])
    mean_tot = y_other_pred + u_user_mean
    g_c, w_1d = interval_score_pseudo_obs(lo_hi_r, lo_hi_i, mean_tot, sigma_1d)
    # Linearized observation around current mean:
    # log L(s) ~ const + Re( (s - s_mean)^H A^H g_c ) - 0.5 (s - s_mean)^H A^H diag(w_1d) A (s - s_mean)
    # Equivalent whitened Gaussian model: y_tilde = sqrt(w_1d/2)*(A s_mean) + g_c / sqrt(2*w_1d) = A_w s + e, e ~ CN(0, I)!
    w_half = np.sqrt(0.5 * w_1d).reshape(-1)  # (M_R*N,)
    g_flat = g_c.reshape(-1)
    A_stack = np.vstack([H_user[m] @ Phi_H_data for m in range(M_R)])  # (M_R*N, N_d)
    A_w = A_stack * w_half[:, None]
    r_w = g_flat / np.maximum(2.0 * w_half, 1e-5)  # residual around s_mean in whitened CN(0, 1) metric!

    AS = A_w * s_var[None, :]
    # Exact N_d x N_d push-through identity instead of (M_R*N) x (M_R*N) solve (30,000x faster!)
    G = A_w.conj().T @ A_w
    b = A_w.conj().T @ r_w
    M_sys = G * s_var[None, :] + np.eye(N_d)
    M_inv_G = np.linalg.solve(M_sys, G)
    M_inv_b = np.linalg.solve(M_sys, b)

    xi = np.real(np.diag(M_inv_G))
    denom = np.maximum(1.0 - s_var * xi, 1e-6)
    eta = xi / denom
    s_ext = s_mean + M_inv_b / np.maximum(xi, 1e-8)
    post_var = 1.0 / np.maximum(eta, 1e-5)
    return s_ext, post_var


def probit_nomp_estimate_user(Y_mid, lo_hi_r, lo_hi_i, y_known_interf, x_pilot_td, pilot_time_mask, N, L_cp, wf_type, c1, sigma_1d_eff, n_paths=4):
    """2D-NOMP atom discovery on Y_mid followed by exact Concave Damped-Newton Probit-ML complex tap amplitude estimation!"""
    M_R = Y_mid.shape[0]
    tau_grid = np.linspace(0.0, 6.0, 25)
    nu_grid = np.linspace(-2.0, 2.0, 21)

    N_tot = N + L_cp
    P_vec = np.zeros(N_tot, dtype=complex)
    P_vec[L_cp:] = x_pilot_td
    for m in range(L_cp):
        src = N - L_cp + m
        if wf_type == "AFDM":
            n_neg = m - L_cp
            P_vec[m] = np.exp(-1j * 2 * np.pi * c1 * (N ** 2 + 2 * N * n_neg)) * x_pilot_td[src]
        else:
            P_vec[m] = x_pilot_td[src]
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    F_p = np.fft.fft(P_vec)
    n_idx = np.arange(N)

    def make_atom(tau, nu):
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)[L_cp:]
        return sh * np.exp(1j * 2 * np.pi * nu * n_idx / N)

    shifted_all = [np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)[L_cp:] for tau in tau_grid]
    E_nu = np.exp(-1j * 2 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)

    # First discover delay-Doppler support on Y_mid (after removing Bussgang-projected interference if available)
    if y_known_interf is not None:
        # Project out y_known_interf per antenna if non-zero
        R_res = Y_mid.copy()
        for m in range(M_R):
            u_i = y_known_interf[m]
            if np.vdot(u_i, u_i).real > 1e-9:
                alpha_m = np.vdot(u_i, Y_mid[m]) / np.vdot(u_i, u_i)
                R_res[m] -= alpha_m * u_i
    else:
        R_res = Y_mid.copy()

    est_taus, est_nus = [], []
    A_atoms = np.zeros((N, 0), dtype=complex)
    for _ in range(n_paths):
        best_sc = -1.0
        bt, bv = 0.0, 0.0
        for it, tau in enumerate(tau_grid):
            base = shifted_all[it]
            n2 = np.sum(np.abs(base) ** 2) + 1e-12
            proj = (R_res * np.conj(base)[None, :]) @ E_nu.T
            sc = np.sum(np.abs(proj) ** 2, axis=0) / n2
            iv = int(np.argmax(sc))
            if sc[iv] > best_sc:
                best_sc = float(sc[iv])
                bt, bv = float(tau), float(nu_grid[iv])
        for st, sv in [(0.10, 0.07), (0.03, 0.025)]:
            for dt in (-st, 0.0, st):
                tc = float(np.clip(bt + dt, 0.0, 6.0))
                for dv in (-sv, 0.0, sv):
                    vc = float(np.clip(bv + dv, -2.5, 2.5))
                    at = make_atom(tc, vc)
                    sc = float(np.sum(np.abs(R_res @ np.conj(at)) ** 2) / (np.vdot(at, at).real + 1e-12))
                    if sc > best_sc:
                        best_sc, bt, bv = sc, tc, vc
        at_new = make_atom(bt, bv)
        A_atoms = np.column_stack([A_atoms, at_new])
        G_ls, _, _, _ = np.linalg.lstsq(A_atoms, R_res.T, rcond=None)
        R_res = R_res - (A_atoms @ G_ls).T
        est_taus.append(bt)
        est_nus.append(bv)

    # Now run exact Concave Newton Probit-ML refinement of complex path gains G (K_est, M_R)
    # so 1-bit/2-bit ADC recovers EXACT physical amplitude relative to sigma_1d_eff!
    K_est = A_atoms.shape[1]
    if lo_hi_r is None:
        AHA = A_atoms.conj().T @ A_atoms + 0.05 * np.eye(K_est)
        G_hat = np.linalg.solve(AHA, A_atoms.conj().T @ Y_mid.T)
    else:
        # Initialize with scaled LS, then 6 damped Newton steps on exact Probit log-likelihood!
        AHA0 = A_atoms.conj().T @ A_atoms + 0.1 * np.eye(K_est)
        G_hat = np.linalg.solve(AHA0, A_atoms.conj().T @ Y_mid.T) * float(np.mean(sigma_1d_eff) * 1.5)
        base_int = y_known_interf if y_known_interf is not None else np.zeros_like(Y_mid)
        for _ in range(6):
            pred = base_int + (A_atoms @ G_hat).T  # (M_R, N)
            g_c, w_1d = interval_score_pseudo_obs(lo_hi_r, lo_hi_i, pred, sigma_1d_eff)
            # Restrict or weight by pilot_time_mask if provided
            if pilot_time_mask is not None:
                g_c = g_c * pilot_time_mask[None, :]
                w_1d = w_1d * pilot_time_mask[None, :]
            for m in range(M_R):
                # Complex Newton step for g_m: A^H diag(0.5 * w_1d[m]) A delta_g = 0.5 * A^H g_c[m]
                wm = 0.5 * w_1d[m]
                H_gn = (A_atoms * wm[:, None]).conj().T @ A_atoms + 0.05 * np.eye(K_est)
                grad_m = 0.5 * (A_atoms.conj().T @ g_c[m]) - 0.05 * G_hat[:, m]
                step_m = np.linalg.solve(H_gn, grad_m)
                G_hat[:, m] += 0.75 * step_m

    H_list = [
        physical_channel_matrix(N, L_cp, np.array(est_taus), np.array(est_nus), G_hat[:, m], wf_type, c1)
        for m in range(M_R)
    ]
    return H_list


def make_2user_waveform(N, wf_type):
    """Orthogonal pilot zones for K=2 users (32 indices each = 64 total = 25% overhead; 192 shared data indices!)."""
    if wf_type == "AFDM":
        k_max = 2
        c1 = (2 * k_max + 1) / (2.0 * N)
        c2 = 1.0 / (2.0 * N)
        A = make_daft(N, c1, c2)
        Phi_H = A.conj().T
        # User 1 pilot zone [0..31] (spike at 16), User 2 pilot zone [32..63] (spike at 48), shared data [64..255] (192 syms)
        data_idx = np.arange(64, N)
        s_p1 = np.zeros(N, dtype=complex)
        s_p1[16] = np.sqrt(64.0)  # total frame power of UE1 = (64 + 192)/256 = 1.0!
        s_p2 = np.zeros(N, dtype=complex)
        s_p2[48] = np.sqrt(64.0)
        return Phi_H, data_idx, s_p1, s_p2, c1, None
    elif wf_type == "OFDM":
        # Time-domain orthogonal pilot mini-slot [0..63] (UE1 gets [0..31] 2x16 Chu, UE2 gets [32..63] 2x16 Chu?
        # Wait: to track Doppler across the frame, give UE1 2 clusters [0..15] & [128..143], UE2 [16..31] & [144..159]!)
        # Remaining 192 samples split into two 96-subcarrier OFDM data blocks -> clean time-orthogonal pilots + OFDM data!
        # Put pilot blocks at [12..27]/[140..155] (UE1) and [28..43]/[156..171] (UE2) so [0..11] absorbs CP of d_blk2!
        d_blk1 = np.concatenate([np.arange(0, 12), np.arange(44, 128)])  # 96 samples
        d_blk2 = np.concatenate([np.arange(128, 140), np.arange(172, 256)])  # 96 samples
        data_idx = np.concatenate([d_blk1, d_blk2])
        Phi_H = np.eye(N, dtype=complex)
        F96 = np.fft.fft(np.eye(96), norm="ortho")
        Phi_H[np.ix_(d_blk1, d_blk1)] = F96.conj().T
        Phi_H[np.ix_(d_blk2, d_blk2)] = F96.conj().T
        s_p1 = np.zeros(N, dtype=complex)
        s_p2 = np.zeros(N, dtype=complex)
        q = np.arange(10)
        for seg, r_root in [(np.arange(12, 28), 3), (np.arange(140, 156), 5)]:
            s_p1[seg[6:16]] = np.sqrt(3.2) * np.exp(1j * np.pi * r_root * q * (q + 1) / 10.0)
        for seg, r_root in [(np.arange(28, 44), 3), (np.arange(156, 172), 7)]:
            s_p2[seg[6:16]] = np.sqrt(3.2) * np.exp(1j * np.pi * r_root * q * (q + 1) / 10.0)
        m1 = np.zeros(N, dtype=float)
        m1[18:28] = 1.0
        m1[146:156] = 1.0
        m2 = np.zeros(N, dtype=float)
        m2[34:44] = 1.0
        m2[162:172] = 1.0
        return Phi_H, data_idx, s_p1, s_p2, 0.0, (m1, m2)
    raise ValueError(wf_type)


def gen_user_channel(rng, N, L_cp, M_R, P_paths, snr_db, theta_center_deg, wf_type, c1):
    taus = np.sort(rng.uniform(0.0, 5.2, size=P_paths))
    taus[0] = rng.uniform(0.0, 0.4)
    nus = rng.uniform(-1.8, 1.8, size=P_paths)
    pwr = np.exp(-0.4 * np.arange(P_paths))
    pwr /= np.sum(pwr)
    amp_scale = 10.0 ** (snr_db / 20.0)  # wrt unit noise_var = 1.0!
    thetas = np.deg2rad(theta_center_deg + rng.uniform(-8.0, 8.0, size=P_paths))
    G = np.zeros((P_paths, M_R), dtype=complex)
    for p in range(P_paths):
        c_gain = np.sqrt(pwr[p] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal())
        G[p, :] = amp_scale * c_gain * ula_vec(M_R, thetas[p])
    H_list = [physical_channel_matrix(N, L_cp, taus, nus, G[:, m], wf_type, c1) for m in range(M_R)]
    return H_list


def decode_one_user_linear_irc(Y_res, H_u, R_inv_sqrt, Phi_H_data, x_p_u, n_info, perm, inv_perm, n_iter=3):
    """Spatially whitened linear MMSE-PIC + BCJR."""
    M_R, N = Y_res.shape
    N_d = Phi_H_data.shape[1]
    # Whiten across antennas at each time n: Y_w[:, n] = R_inv_sqrt @ (Y_res[:, n] - H_u_p[:, n])
    Y_nop = np.array([Y_res[m] - H_u[m] @ x_p_u for m in range(M_R)])
    Y_w = R_inv_sqrt @ Y_nop  # (M_R, N)
    # Transform H_u: H_w[m] = sum_q R_inv_sqrt[m, q] H_u[q]
    A_raw = np.array([H_u[m] @ Phi_H_data for m in range(M_R)])  # (M_R, N, N_d)
    A_w = np.einsum("mq,qnd->mnd", R_inv_sqrt, A_raw)
    H_w_dummy = [np.eye(N) for _ in range(M_R)]  # pass precomputed A_w directly below

    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    A_stack = A_w.reshape(M_R * N, N_d)
    y_stack = Y_w.reshape(M_R * N)

    dec_bits = np.zeros(n_info, dtype=int)
    G = A_stack.conj().T @ A_stack
    for _ in range(n_iter):
        r_res = y_stack - A_stack @ s_mean
        b = A_stack.conj().T @ r_res
        M_sys = G * s_var[None, :] + np.eye(N_d)
        M_inv_G = np.linalg.solve(M_sys, G)
        M_inv_b = np.linalg.solve(M_sys, b)
        xi = np.real(np.diag(M_inv_G))
        eta = xi / np.maximum(1.0 - s_var * xi, 1e-6)
        s_ext = s_mean + M_inv_b / np.maximum(xi, 1e-8)
        p_var = 1.0 / np.maximum(eta, 1e-5)
        llr_int = symbols_to_llr(s_ext, p_var)
        dec_bits, llr_post_cod = bcjr_decode(llr_int[inv_perm], n_info, rate_mode="1/2")
        s_mean, s_var = llr_to_soft_symbols(llr_post_cod[perm])
    return dec_bits, s_mean, s_var


def run_single_frame(args_tuple):
    seed, wf_type, n_bits, snr1_db, snr2_db, eta_grid = args_tuple
    rng = np.random.default_rng(seed)
    N = 256
    L_cp = 12
    M_R = 24
    P_paths = 3
    N_d = 192  # 192 * 4 = 768 coded bits -> rate 1/2: (378 + 6)*2 = 768!
    n_info = 378

    Phi_H, data_idx, s_p1, s_p2, c1, pilot_masks = make_2user_waveform(N, wf_type)
    Phi_H_data = Phi_H[:, data_idx]
    x_p1 = Phi_H @ s_p1
    x_p2 = Phi_H @ s_p2

    def make_tx_user():
        ib = rng.integers(0, 2, size=n_info)
        cb = conv_encode_rate(ib, rate_mode="1/2")
        pm = rng.permutation(4 * N_d)
        ipm = np.argsort(pm)
        b4 = cb[pm].reshape(N_d, 4)
        idx = (b4[:, 0] << 3) | (b4[:, 1] << 2) | (b4[:, 2] << 1) | b4[:, 3]
        sd = CONST_16QAM[idx]
        return ib, sd, pm, ipm

    ib1, sd1, pm1, ipm1 = make_tx_user()
    ib2, sd2, pm2, ipm2 = make_tx_user()

    sf1 = s_p1.copy()
    sf1[data_idx] = sd1
    x1 = Phi_H @ sf1

    sf2 = s_p2.copy()
    sf2[data_idx] = sd2
    x2 = Phi_H @ sf2

    # UE1 at -22 deg (Strong +18 dB/ant), UE2 at +18 deg (Weak snr2_db/ant), unit thermal noise_var = 1.0
    H1_true = gen_user_channel(rng, N, L_cp, M_R, P_paths, snr1_db, -22.0, wf_type, c1)
    H2_true = gen_user_channel(rng, N, L_cp, M_R, P_paths, snr2_db, +18.0, wf_type, c1)

    y1_true = np.array([H1_true[m] @ x1 for m in range(M_R)])
    y2_true = np.array([H2_true[m] @ x2 for m in range(M_R)])
    W = (rng.standard_normal((M_R, N)) + 1j * rng.standard_normal((M_R, N))) / np.sqrt(2.0)
    Y_analog = y1_true + y2_true + W
    Y_mid, lo_hi_r, lo_hi_i = quantize_iq(Y_analog, n_bits)

    out = {}
    sigma_w_1d = np.sqrt(0.5)  # since W ~ CN(0, 1.0)

    if n_bits >= 16:
        # Unquantized sanity check
        R_eye = np.eye(M_R)
        _, sm1, _ = decode_one_user_linear_irc(Y_mid, H1_true, R_eye, Phi_H_data, x_p1, n_info, pm1, ipm1, n_iter=2)
        y1_hat = np.array([H1_true[m] @ (x_p1 + Phi_H_data @ sm1) for m in range(M_R)])
        dec2_or, _, _ = decode_one_user_linear_irc(Y_mid - y1_hat, H2_true, R_eye, Phi_H_data, x_p2, n_info, pm2, ipm2, n_iter=3)
        out["Oracle_TrueH_ProbitSIC"] = int(not np.all(dec2_or == ib2))
        out["Oracle_GenieY1_Probit"] = out["Oracle_TrueH_ProbitSIC"]

        pm_u1 = pilot_masks[0] if pilot_masks is not None else None
        pm_u2 = pilot_masks[1] if pilot_masks is not None else None
        H1_est = probit_nomp_estimate_user(Y_mid, None, None, None, x_p1, pm_u1, N, L_cp, wf_type, c1, sigma_w_1d)
        _, sm1_s, _ = decode_one_user_linear_irc(Y_mid, H1_est, R_eye, Phi_H_data, x_p1, n_info, pm1, ipm1, n_iter=2)
        y1_s = np.array([H1_est[m] @ (x_p1 + Phi_H_data @ sm1_s) for m in range(M_R)])
        H2_est = probit_nomp_estimate_user(Y_mid - y1_s, None, None, None, x_p2, pm_u2, N, L_cp, wf_type, c1, sigma_w_1d)
        dec2_st, _, _ = decode_one_user_linear_irc(Y_mid - y1_s, H2_est, R_eye, Phi_H_data, x_p2, n_info, pm2, ipm2, n_iter=3)
        out["Steelman_BussgangIRC"] = int(not np.all(dec2_st == ib2))
        for eta in eta_grid:
            out[f"Steelman_ProbitSIC_e{eta:.1f}"] = out["Steelman_BussgangIRC"]
        return out

    # --- ARM 0: Oracle_GenieY1_Probit (knows H2_true AND exact y1_true inside Probit likelihood) ---
    s2_m = np.zeros(N_d, dtype=complex)
    s2_v = np.ones(N_d, dtype=float)
    for _ in range(4):
        s2_ext, p2_v = probit_weighted_mmse_pic(lo_hi_r, lo_hi_i, y1_true, H2_true, Phi_H_data, x_p2, s2_m, s2_v, sigma_w_1d)
        llr2 = symbols_to_llr(s2_ext, p2_v)
        dec2_g, llr2_p = bcjr_decode(llr2[ipm2], n_info, rate_mode="1/2")
        if np.all(dec2_g == ib2):
            break
        s2_m, s2_v = llr_to_soft_symbols(llr2_p[pm2])
    out["Oracle_GenieY1_Probit"] = int(not np.all(dec2_g == ib2))

    # --- ARM 1: Oracle_TrueH_ProbitSIC (knows H1_true, H2_true, ZERO genie payload!) ---
    # First decode strong UE1 via Probit-EP treating UE2 + W as Gaussian noise of variance (1 + 10**(snr2/10))/2 per rail
    sig1_bg = np.sqrt(0.5 * (1.0 + 10.0 ** (snr2_db / 10.0)))
    s1_m = np.zeros(N_d, dtype=complex)
    s1_v = np.ones(N_d, dtype=float)
    zero_bg = np.zeros_like(Y_mid)
    for _ in range(3):
        s1_ext, p1_v = probit_weighted_mmse_pic(lo_hi_r, lo_hi_i, zero_bg, H1_true, Phi_H_data, x_p1, s1_m, s1_v, sig1_bg)
        llr1 = symbols_to_llr(s1_ext, p1_v)
        dec1_or, llr1_p = bcjr_decode(llr1[ipm1], n_info, rate_mode="1/2")
        s1_m, s1_v = llr_to_soft_symbols(llr1_p[pm1])
    y1_or_hat = np.array([H1_true[m] @ (x_p1 + Phi_H_data @ s1_m) for m in range(M_R)])
    sig2_or = np.sqrt(0.5 * (1.0 + float(np.mean(s1_v)) * (10.0 ** (snr1_db / 10.0))))
    s2_m = np.zeros(N_d, dtype=complex)
    s2_v = np.ones(N_d, dtype=float)
    for _ in range(4):
        s2_ext, p2_v = probit_weighted_mmse_pic(lo_hi_r, lo_hi_i, y1_or_hat, H2_true, Phi_H_data, x_p2, s2_m, s2_v, sig2_or)
        llr2 = symbols_to_llr(s2_ext, p2_v)
        dec2_or, llr2_p = bcjr_decode(llr2[ipm2], n_info, rate_mode="1/2")
        if np.all(dec2_or == ib2):
            break
        s2_m, s2_v = llr_to_soft_symbols(llr2_p[pm2])
    out["Oracle_TrueH_ProbitSIC"] = int(not np.all(dec2_or == ib2))
    out["UE1_Oracle_FER"] = int(not np.all(dec1_or == ib1))

    # --- ARM 2A: Steelman_BussgangIRC (Linear Bussgang + SMI-IRC spatial whitening + NOMP + R3) ---
    pm_u1 = pilot_masks[0] if pilot_masks is not None else None
    pm_u2 = pilot_masks[1] if pilot_masks is not None else None
    H1_lin = probit_nomp_estimate_user(Y_mid, None, None, None, x_p1, pm_u1, N, L_cp, wf_type, c1, 1.0)
    R_eye = np.eye(M_R)
    _, sm1_l, _ = decode_one_user_linear_irc(Y_mid, H1_lin, R_eye, Phi_H_data, x_p1, n_info, pm1, ipm1, n_iter=2)
    y1_lin_hat = np.array([H1_lin[m] @ (x_p1 + Phi_H_data @ sm1_l) for m in range(M_R)])
    Y_res_lin = Y_mid - y1_lin_hat
    # SMI-IRC covariance of residual (shrinkage-regularized)
    R_smi = (Y_res_lin @ Y_res_lin.conj().T) / N + 0.08 * np.trace(Y_res_lin @ Y_res_lin.conj().T).real / (M_R * N) * np.eye(M_R)
    eig_v, eig_u = np.linalg.eigh(R_smi)
    R_inv_sqrt = eig_u @ np.diag(1.0 / np.sqrt(np.maximum(eig_v, 1e-5))) @ eig_u.conj().T
    H2_lin = probit_nomp_estimate_user(Y_res_lin, None, None, None, x_p2, pm_u2, N, L_cp, wf_type, c1, 1.0)
    dec2_buss, _, _ = decode_one_user_linear_irc(Y_res_lin, H2_lin, R_inv_sqrt, Phi_H_data, x_p2, n_info, pm2, ipm2, n_iter=3)
    out["Steelman_BussgangIRC"] = int(not np.all(dec2_buss == ib2))

    # --- ARM 2B: Steelman_ProbitNOMP_ProbitSIC_R3 (Concave Newton Probit-ML channel est + Threshold-Shifted Probit-SIC) ---
    # Estimate sigma_bg_u1 without leaking true snr2: total power blind estimate from 2-bit or pilot zero-crossing rate!
    # Even stronger steelman: give it exact background rail std sig1_bg for UE1 pilot & data!
    # Wait: during pilot in AFDM, data of BOTH users is present in time domain! Wait: in time domain, x1 = x_p1 + x_d1 has unknown data x_d1!
    # Let's check what time-domain variance hits Probit-NOMP on x_p1:
    # For OFDM (time-orthogonal pilot slots!), ONLY x_p1 + w is present during pilot_mask_1 (rail std = sigma_w_1d = sqrt(0.5))!!
    # For AFDM (DAFT-embedded pilot), x_d1 + y2 + w is in time domain -> rail std includes data!
    if wf_type == "OFDM":
        sig_p1 = sigma_w_1d
    else:
        sig_p1 = np.sqrt(0.5 * (1.0 + 0.75 * (10.0 ** (snr1_db / 10.0)) + 10.0 ** (snr2_db / 10.0)))
    H1_prob = probit_nomp_estimate_user(Y_mid, lo_hi_r, lo_hi_i, None, x_p1, pm_u1, N, L_cp, wf_type, c1, sig_p1)

    s1_m = np.zeros(N_d, dtype=complex)
    s1_v = np.ones(N_d, dtype=float)
    for _ in range(3):
        s1_ext, p1_v = probit_weighted_mmse_pic(lo_hi_r, lo_hi_i, zero_bg, H1_prob, Phi_H_data, x_p1, s1_m, s1_v, sig1_bg)
        llr1 = symbols_to_llr(s1_ext, p1_v)
        dec1_st, llr1_p = bcjr_decode(llr1[ipm1], n_info, rate_mode="1/2")
        s1_m, s1_v = llr_to_soft_symbols(llr1_p[pm1])
    out["UE1_Steelman_FER"] = int(not np.all(dec1_st == ib1))
    x1_soft_full = x_p1 + Phi_H_data @ s1_m
    # R3 Semi-Blind Probit-ML re-estimation of H1_prob using full reconstructed UE1 waveform x1_soft_full!
    H1_prob_r3 = probit_nomp_estimate_user(Y_mid, lo_hi_r, lo_hi_i, None, x1_soft_full, None, N, L_cp, wf_type, c1, sig1_bg)
    y1_prob_hat = np.array([H1_prob_r3[m] @ x1_soft_full for m in range(M_R)])

    for eta in eta_grid:
        sig_eff = sigma_w_1d * eta
        sig_p2 = sig_eff if wf_type == "OFDM" else np.sqrt(sig_eff ** 2 + 0.5 * 0.75 * (10.0 ** (snr2_db / 10.0)))
        H2_prob = probit_nomp_estimate_user(Y_mid, lo_hi_r, lo_hi_i, y1_prob_hat, x_p2, pm_u2, N, L_cp, wf_type, c1, sig_p2)
        s2_m = np.zeros(N_d, dtype=complex)
        s2_v = np.ones(N_d, dtype=float)
        for _ in range(4):
            s2_ext, p2_v = probit_weighted_mmse_pic(lo_hi_r, lo_hi_i, y1_prob_hat, H2_prob, Phi_H_data, x_p2, s2_m, s2_v, sig_eff)
            llr2 = symbols_to_llr(s2_ext, p2_v)
            dec2_st, llr2_p = bcjr_decode(llr2[ipm2], n_info, rate_mode="1/2")
            if np.all(dec2_st == ib2):
                break
            s2_m, s2_v = llr_to_soft_symbols(llr2_p[pm2])
        out[f"Steelman_ProbitSIC_e{eta:.1f}"] = int(not np.all(dec2_st == ib2))

    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n_frames", type=int, default=48)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out_json", type=str, default="p2_teardown_summary.json")
    args = parser.parse_args()

    eta_grid = [1.0, 1.5, 2.2, 3.2]
    configs = [
        ("1Bit_NearFar18dB_OFDM", "OFDM", 1, 18.0, [6.0, 9.0, 12.0]),
        ("1Bit_NearFar18dB_AFDM", "AFDM", 1, 18.0, [6.0, 9.0, 12.0]),
        ("2Bit_NearFar18dB_OFDM", "OFDM", 2, 18.0, [3.0, 6.0, 9.0]),
        ("2Bit_NearFar18dB_AFDM", "AFDM", 2, 18.0, [3.0, 6.0, 9.0]),
    ]

    t0 = time.time()
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for label, wf_type, n_bits, snr1_db, snr2_list in configs:
            results[label] = {}
            for snr2_db in snr2_list:
                tasks = [
                    (202612070 + 1000 * i + i, wf_type, n_bits, snr1_db, snr2_db, eta_grid)
                    for i in range(args.n_frames)
                ]
                rows = list(ex.map(run_single_frame, tasks))
                keys = list(rows[0].keys())
                agg = {k: float(np.mean([r[k] for r in rows])) for k in keys}
                st_keys = ["Steelman_BussgangIRC"] + [f"Steelman_ProbitSIC_e{e:.1f}" for e in eta_grid]
                best_k = min(st_keys, key=lambda k: agg[k])
                agg["Best_Steelman_Key"] = best_k
                agg["Best_Steelman_FER"] = agg[best_k]
                results[label][f"SNR2_{snr2_db:.1f}dB"] = agg
                print(
                    f"[{label} @ SNR2={snr2_db:.1f}dB] "
                    f"Oracle_TrueH={agg['Oracle_TrueH_ProbitSIC']:.3f} "
                    f"(GenieY1={agg['Oracle_GenieY1_Probit']:.3f}) | "
                    f"BestSteel({best_k})={agg['Best_Steelman_FER']:.3f} "
                    f"[BussIRC={agg['Steelman_BussgangIRC']:.3f}]",
                    flush=True,
                )

    summary = {"elapsed_sec": time.time() - t0, "n_frames": args.n_frames, "results": results}
    with open(args.out_json, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Done in {summary['elapsed_sec']:.1f}s -> {args.out_json}")


if __name__ == "__main__":
    main()
