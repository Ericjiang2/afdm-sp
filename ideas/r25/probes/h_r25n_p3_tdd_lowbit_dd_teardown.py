#!/usr/bin/env python3
"""Wave-1 Teardown Probe p3: Closed-Loop TDD 1-Bit / 2-Bit BS ADC+DAC High-Mobility Doubly-Dispersive MU-MIMO.

Strict Round-25 Rule 1 (Teardown-First):
  Compares ONLY:
    (0) Sanity check at Infinite-Bit UL ADC + Infinite-Bit DL RZF (Oracle vs Steelman parity)
    (1) White-box truth upper bound (Oracle_TrueDLCSI_CCD):
        - BS knows exact DL doubly-dispersive channel H_DL(t) during the DL slot,
          runs wideband Time-Domain Block-CCD / SQUID 1-bit or 2-bit DAC precoding (Jacobsson TSP 2019 / Salman 2026)
          + Radbord'25 8-symbol DL effective-gain pilot + UE R3 BCJR decoding.
    (2) Equipped textbook Steelman (Steelman_ProbitNOMP_Extrap_CCD):
        - UL sounding over 2 separated pilot bursts into BS 1-bit / 2-bit ADCs
        - Parametric 2D-NOMP + Concave Newton Probit-ML path delay/Doppler/vector-gain estimation
        - Parametric Doppler phase extrapolation to the DL slot (after TDD turnaround gap)
        - R1-swept robust regularization rho in wideband Time-Domain Block-CCD + Radbord'25 DL gain pilot + R3 UE BCJR.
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

from h_r25n_p1_ul_pa_pn_dd_teardown import (
    make_daft,
    conv_encode_rate,
    bcjr_decode,
    CONST_16QAM,
    symbols_to_llr,
    llr_to_soft_symbols,
)
from h_r25n_p2_1bit_mumimo_dd_teardown import ula_vec, quantize_iq, interval_score_pseudo_obs


def eval_dl_channel_slot(N, L_cp, taus, nus, G_ant, slot_offset_samples, wf_type, c1=0.0, N_ref=128.0):
    """Build exact DL physical channel matrices H_m (M_TX list of (N, N)) at time offset slot_offset_samples.
    Channel from TX antenna m to single-antenna UE: y_ue = sum_m H_m @ x_m.
    """
    M_TX = G_ant.shape[1]
    N_tot = N + L_cp
    P_ins = np.zeros((N_tot, N), dtype=complex)
    P_ins[L_cp:, :] = np.eye(N)
    for r in range(L_cp):
        src = N - L_cp + r
        if wf_type == "AFDM":
            n_neg = r - L_cp
            P_ins[r, src] = np.exp(-1j * 2 * np.pi * c1 * (N ** 2 + 2 * N * n_neg))
        else:
            P_ins[r, src] = 1.0
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    F_tot = np.fft.fft(P_ins, axis=0)
    n_abs = slot_offset_samples + np.arange(N)

    # Precompute per-path time-domain (N, N) operator D_p
    D_paths = []
    for tau, nu in zip(taus, nus):
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot)[:, None] * F_tot, axis=0)[L_cp:, :]
        dop = np.exp(1j * 2 * np.pi * nu * n_abs / N_ref)
        D_paths.append(dop[:, None] * sh)

    H_m_list = []
    for m in range(M_TX):
        Hm = np.zeros((N, N), dtype=complex)
        for p, Dp in enumerate(D_paths):
            Hm += G_ant[p, m] * Dp
        H_m_list.append(Hm)
    return H_m_list


def ul_probit_2burst_estimate(Y_b0_mid, lhr0, lhi0, Y_b1_mid, lhr1, lhi1, p_seq, gap_b, N_b, L_cp, n_bits):
    """Estimate (taus, nus_per_N256, G_ant (P_est, M_BS)) from two short UL Chu bursts separated by gap_b samples."""
    M_BS = Y_b0_mid.shape[0]
    N_ref = 128.0  # Doppler normalization reference frame length N=128
    tau_grid = np.linspace(0.0, 4.5, 23)
    nu_grid = np.linspace(-1.8, 1.8, 25)

    N_tot = N_b + L_cp
    P_vec = np.zeros(N_tot, dtype=complex)
    P_vec[L_cp:] = p_seq
    P_vec[:L_cp] = p_seq[N_b - L_cp:]
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    F_p = np.fft.fft(P_vec)
    t0 = np.arange(N_b)
    t1 = gap_b + np.arange(N_b)

    def make_2burst_atom(tau, nu):
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)[L_cp:]
        a0 = sh * np.exp(1j * 2 * np.pi * nu * t0 / N_ref)
        a1 = sh * np.exp(1j * 2 * np.pi * nu * t1 / N_ref)
        return np.concatenate([a0, a1])

    Y_cat = np.hstack([Y_b0_mid, Y_b1_mid])  # (M_BS, 2*N_b)
    R_res = Y_cat.copy()
    sh_list = [np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)[L_cp:] for tau in tau_grid]
    t_cat = np.concatenate([t0, t1])
    E_nu = np.exp(-1j * 2 * np.pi * nu_grid[:, None] * t_cat[None, :] / N_ref)

    est_taus, est_nus = [], []
    A_atoms = np.zeros((2 * N_b, 0), dtype=complex)
    for _ in range(4):
        best_sc = -1.0
        bt, bv = 0.0, 0.0
        for it, tau in enumerate(tau_grid):
            base = np.concatenate([sh_list[it], sh_list[it]])
            n2 = np.sum(np.abs(base) ** 2) + 1e-12
            proj = (R_res * np.conj(base)[None, :]) @ E_nu.T
            sc = np.sum(np.abs(proj) ** 2, axis=0) / n2
            iv = int(np.argmax(sc))
            if sc[iv] > best_sc:
                best_sc, bt, bv = float(sc[iv]), float(tau), float(nu_grid[iv])
        for st, sv in [(0.08, 0.05), (0.025, 0.015)]:
            for dt in (-st, 0.0, st):
                tc = float(np.clip(bt + dt, 0.0, 4.5))
                for dv in (-sv, 0.0, sv):
                    vc = float(np.clip(bv + dv, -2.2, 2.2))
                    at = make_2burst_atom(tc, vc)
                    sc = float(np.sum(np.abs(R_res @ np.conj(at)) ** 2) / (np.vdot(at, at).real + 1e-12))
                    if sc > best_sc:
                        best_sc, bt, bv = sc, tc, vc
        at_new = make_2burst_atom(bt, bv)
        A_atoms = np.column_stack([A_atoms, at_new])
        G_ls, _, _, _ = np.linalg.lstsq(A_atoms, R_res.T, rcond=None)
        R_res = R_res - (A_atoms @ G_ls).T
        est_taus.append(bt)
        est_nus.append(bv)

    K_est = A_atoms.conj().shape[1]
    AHA0 = A_atoms.conj().T @ A_atoms + 0.05 * np.eye(K_est)
    G_hat = np.linalg.solve(AHA0, A_atoms.conj().T @ Y_cat.T)
    if n_bits < 16:
        # Equip Steelman with Joint-Array 3D Angle-Delay-Doppler Probit-ML (pooling all M_BS*2*N_b comparator bits!)
        lhr_cat = (np.hstack([lhr0[0], lhr1[0]]), np.hstack([lhr0[1], lhr1[1]]))
        lhi_cat = (np.hstack([lhi0[0], lhi1[0]]), np.hstack([lhi0[1], lhi1[1]]))
        sig_1d = np.sqrt(0.5)
        # Estimate ULA angle per path from spatial FFT of G_hat (K_est, M_BS), refine continuously, then joint Newton on complex gains c_p!
        th_grid = np.linspace(-np.pi / 2.2, np.pi / 2.2, 181)
        U_th = np.exp(1j * np.pi * np.arange(M_BS)[:, None] * np.sin(th_grid)[None, :])  # (M_BS, 181)
        A_spatial = np.zeros((K_est, M_BS), dtype=complex)
        c_gains = np.zeros(K_est, dtype=complex)
        for p in range(K_est):
            corr_th = np.abs(G_hat[p] @ np.conj(U_th))
            ith = int(np.argmax(corr_th))
            best_th = float(th_grid[ith])
            for dth in np.linspace(-0.02, 0.02, 17):
                th_c = best_th + float(dth)
                sv = ula_vec(M_BS, th_c)
                if abs(np.vdot(sv, G_hat[p])) > corr_th[ith]:
                    corr_th[ith] = abs(np.vdot(sv, G_hat[p]))
                    best_th = th_c
            sv = ula_vec(M_BS, best_th)
            A_spatial[p] = sv
            c_gains[p] = (np.vdot(sv, G_hat[p]) / M_BS) * (sig_1d * 2.0)

        # Basis_p(m, t) = A_spatial[p, m] * A_atoms[t, p] : shape (K_est, M_BS, 2*N_b)
        B_3d = np.einsum("pm,tp->pmt", A_spatial, A_atoms).reshape(K_est, -1).T  # (M_BS*2*N_b, K_est)
        for _ in range(12):
            pred = (B_3d @ c_gains).reshape(M_BS, 2 * N_b)
            g_c, w_1d = interval_score_pseudo_obs(lhr_cat, lhi_cat, pred, sig_1d)
            wf = 0.5 * w_1d.reshape(-1)
            gf = g_c.reshape(-1)
            H_gn = (B_3d * wf[:, None]).conj().T @ B_3d + 1e-4 * np.eye(K_est)
            grad = 0.5 * (B_3d.conj().T @ gf) - 1e-4 * c_gains
            step = np.linalg.solve(H_gn, grad)
            c_gains += 0.8 * step
        G_hat = c_gains[:, None] * A_spatial

    return np.array(est_taus), np.array(est_nus), G_hat


def wideband_lowbit_precoder(H_users_list, d_users_td, n_bits_dac, reg_rho=0.15, n_ccd_sweeps=2):
    """Wideband Time-Domain RZF + SQUID/Block-CCD quantized DAC precoder (total BS TX power = 1.0 per sample!).
    H_users_list: list of K lists, each of length M_BS containing (N, N) matrix H_{k, m}.
    d_users_td: (K, N) desired clean time-domain waveforms at the K UEs.
    Returns X_tx: (M_BS, N) with (1/N)*sum_{m,n} |X_tx[m, n]|^2 = 1.0.
    """
    K = len(H_users_list)
    M_BS = len(H_users_list[0])
    N = d_users_td.shape[1]

    # Stack H_tot of shape (K*N, M_BS*N) — here K=3, N=128, M_BS=24 -> (384, 3072): super fast dense matrix!
    rows = []
    for k in range(K):
        rows.append(np.hstack(H_users_list[k]))  # (N, M_BS*N)
    H_tot = np.vstack(rows)  # (K*N, M_BS*N)
    d_vec = d_users_td.reshape(K * N)

    # Linear RZF initialization: x_lin = H^H (H H^H + reg_rho * M_BS * I)^{-1} d_vec
    HH_H = H_tot @ H_tot.conj().T + (reg_rho * K) * np.eye(K * N)
    x_lin = H_tot.conj().T @ np.linalg.solve(HH_H, d_vec)
    # Normalize total BS power to 1.0 per time sample (total frame energy = N)
    x_lin *= np.sqrt(N / (np.vdot(x_lin, x_lin).real + 1e-12))

    if n_bits_dac >= 16:
        return x_lin.reshape(M_BS, N)

    # Discrete DAC alphabet per I/Q rail so sum_m |x_{m,n}|^2 = 1.0 at each sample:
    if n_bits_dac == 1:
        levels_1d = np.array([-1.0, 1.0]) / np.sqrt(2.0 * M_BS)
    else:
        # 2-bit DAC alphabet {-3, -1, +1, +3} normalized to E[|x_m|^2] = 1/M_BS (average 1D power = 5)
        levels_1d = np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10.0 * M_BS)

    # Optimal initial Bussgang/MMSE precoding scale beta0 minimizing ||beta * H x_q - d||^2 + reg * beta^2
    # Initialize x_q by nearest-neighbor quantization of scaled x_lin
    rms_lin = np.sqrt(np.mean(np.abs(x_lin) ** 2) / 2.0) + 1e-12
    scale_init = (1.0 / np.sqrt(2.0 * M_BS)) / rms_lin
    x_scaled = x_lin * scale_init

    def quant_vec(z):
        idx_r = np.argmin(np.abs(z.real[:, None] - levels_1d[None, :]), axis=1)
        idx_i = np.argmin(np.abs(z.imag[:, None] - levels_1d[None, :]), axis=1)
        return levels_1d[idx_r] + 1j * levels_1d[idx_i]

    x_q = quant_vec(x_scaled)
    Hx = H_tot @ x_q
    # Closed-form optimal receive scaling beta = Re(<Hx, d>) / (||Hx||^2 + K * N * reg_rho * 0.05)
    beta = max(np.real(np.vdot(Hx, d_vec)) / (np.vdot(Hx, Hx).real + 1e-6), 0.1)
    target = d_vec / beta  # We want H_tot @ x_q ~ target

    # Precompute column norms ||h_col||^2 and residual r = H_tot @ x_q - target for O(K*N) per coordinate CCD!
    col_norm2 = np.real(np.sum(np.abs(H_tot) ** 2, axis=0)) + 1e-12
    r_vec = Hx - target
    cand_c = (levels_1d[:, None] + 1j * levels_1d[None, :]).reshape(-1)  # 4 or 16 complex points

    for _sw in range(n_ccd_sweeps):
        for j in range(M_BS * N):
            old_xj = x_q[j]
            hj = H_tot[:, j]
            # Minimize ||r_vec + hj * (x_new - old_xj)||^2 -> unconstrained opt is old_xj - <hj, r_vec> / ||hj||^2
            x_unc = old_xj - np.vdot(hj, r_vec) / col_norm2[j]
            new_xj = cand_c[int(np.argmin(np.abs(cand_c - x_unc)))]
            if new_xj != old_xj:
                r_vec += hj * (new_xj - old_xj)
                x_q[j] = new_xj
        # Re-update beta after sweep
        Hx_now = r_vec + target
        beta = max(np.real(np.vdot(Hx_now, d_vec)) / (np.vdot(Hx_now, Hx_now).real + 1e-6), 0.1)
        target = d_vec / beta
        r_vec = Hx_now - target

    # Normalize exact total frame TX energy to N (already exact for 1-bit, within 2% for 2-bit)
    x_q *= np.sqrt(N / (np.vdot(x_q, x_q).real + 1e-12))
    return x_q.reshape(M_BS, N)


def make_dl_user_frame(rng, N, wf_type, n_info):
    """8 embedded DL scale pilots + 120 data symbols = 128 symbols per UE."""
    if wf_type == "AFDM":
        c1 = 5.0 / (2.0 * N)
        c2 = 1.0 / (2.0 * N)
        Phi = make_daft(N, c1, c2)
    else:
        c1 = 0.0
        Phi = np.fft.fft(np.eye(N), norm="ortho")
    Phi_H = Phi.conj().T
    pilot_idx = np.linspace(4, N - 8, 8).astype(int)
    mask = np.ones(N, dtype=bool)
    mask[pilot_idx] = False
    data_idx = np.where(mask)[0]  # 120 symbols -> 480 coded bits -> (234 + 6)*2 = 480!

    ib = rng.integers(0, 2, size=n_info)
    cb = conv_encode_rate(ib, rate_mode="1/2")
    pm = rng.permutation(len(cb))
    ipm = np.argsort(pm)
    b4 = cb[pm].reshape(len(data_idx), 4)
    idx = (b4[:, 0] << 3) | (b4[:, 1] << 2) | (b4[:, 2] << 1) | b4[:, 3]
    s_d = CONST_16QAM[idx]

    q = np.arange(8)
    s_p_vals = np.exp(1j * np.pi * 3 * q * (q + 1) / 8.0)
    s_full = np.zeros(N, dtype=complex)
    s_full[pilot_idx] = s_p_vals
    s_full[data_idx] = s_d
    d_td = Phi_H @ s_full
    return ib, s_full, pilot_idx, data_idx, Phi, d_td, pm, ipm, c1


def ue_decode_dl(y_ue_td, Phi, s_full_pilot_vals, pilot_idx, data_idx, n_info, pm, ipm):
    """Radbord'25 8-pilot effective complex gain + noise variance estimation + 2-pass R3 scalar refinement."""
    y_mod = Phi @ y_ue_td
    zp = y_mod[pilot_idx]
    sp = s_full_pilot_vals
    g_eff = np.vdot(sp, zp) / np.vdot(sp, sp)
    err_p = zp - g_eff * sp
    nv_est = max(float(np.mean(np.abs(err_p) ** 2)), 1e-4)

    for _it in range(2):
        s_hat_d = y_mod[data_idx] / (g_eff + 1e-12)
        eff_v = np.full(len(data_idx), nv_est / (abs(g_eff) ** 2 + 1e-12))
        llr = symbols_to_llr(s_hat_d, eff_v)
        dec, llr_p = bcjr_decode(llr[ipm], n_info, rate_mode="1/2")
        sm, sv = llr_to_soft_symbols(llr_p[pm])
        # R3 scalar effective gain & residual variance refinement using soft symbols + pilots!
        s_ref_all = np.concatenate([sp, sm])
        y_ref_all = np.concatenate([zp, y_mod[data_idx]])
        g_eff = np.vdot(s_ref_all, y_ref_all) / (np.vdot(s_ref_all, s_ref_all) + 1e-9)
        nv_est = max(float(np.mean(np.abs(y_ref_all - g_eff * s_ref_all) ** 2)), 1e-4)
    return dec


def run_single_frame(args_tuple):
    seed, wf_type, n_bits, ul_snr_db, dl_snr_db, rho_grid = args_tuple
    rng = np.random.default_rng(seed)
    N = 128
    L_cp = 8
    M_BS = 24
    K = 3
    P_paths = 3
    n_info = 234  # (234+6)*2 = 480 bits = 120 * 4 (16-QAM)

    # Generate K=3 high-mobility users (with 9 dB pathloss spread across users to test multi-user near-far/amplitude sensitivity!)
    user_offsets_db = [-3.0, 0.0, +4.0]
    angles_center = [-35.0, 0.0, +35.0]
    taus_u, nus_u, G_u = [], [], []
    for k in range(K):
        taus = np.sort(rng.uniform(0.0, 4.0, size=P_paths))
        taus[0] = rng.uniform(0.0, 0.3)
        nus = rng.uniform(-1.5, 1.5, size=P_paths)
        pwr = np.exp(-0.4 * np.arange(P_paths))
        pwr /= np.sum(pwr)
        scale_k = 10.0 ** (user_offsets_db[k] / 20.0)
        thetas = np.deg2rad(angles_center[k] + rng.uniform(-7.0, 7.0, size=P_paths))
        Gk = np.zeros((P_paths, M_BS), dtype=complex)
        for p in range(P_paths):
            cg = np.sqrt(pwr[p] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal())
            Gk[p, :] = scale_k * cg * ula_vec(M_BS, thetas[p])
        taus_u.append(taus)
        nus_u.append(nus)
        G_u.append(Gk)

    # --- Uplink Sounding (2 bursts of length N_b=20 separated by gap_b=64, DL slot starts at offset_dl = 160!) ---
    N_b = 20
    gap_b = 64
    offset_dl = 160
    q_b = np.arange(N_b)
    p_seq = np.exp(1j * np.pi * 3 * q_b * (q_b + 1) / N_b)
    ul_amp = 10.0 ** (ul_snr_db / 20.0)

    est_H_dl_users = []
    true_H_dl_users = []
    # Prepare DL user frames first to get c1
    dl_frames = [make_dl_user_frame(rng, N, wf_type, n_info) for _ in range(K)]
    c1 = dl_frames[0][8]

    for k in range(K):
        # True DL channel at offset_dl
        H_dl_k_true = eval_dl_channel_slot(N, L_cp, taus_u[k], nus_u[k], G_u[k], offset_dl, wf_type, c1)
        true_H_dl_users.append(H_dl_k_true)

        # Simulate UL burst 0 (offset 0) & burst 1 (offset gap_b) with orthogonal time slots per UE
        H_b0 = eval_dl_channel_slot(N_b, L_cp, taus_u[k], nus_u[k], ul_amp * G_u[k], 0, "OFDM", 0.0)
        H_b1 = eval_dl_channel_slot(N_b, L_cp, taus_u[k], nus_u[k], ul_amp * G_u[k], gap_b, "OFDM", 0.0)
        W0 = (rng.standard_normal((M_BS, N_b)) + 1j * rng.standard_normal((M_BS, N_b))) / np.sqrt(2.0)
        W1 = (rng.standard_normal((M_BS, N_b)) + 1j * rng.standard_normal((M_BS, N_b))) / np.sqrt(2.0)
        Y0_an = np.array([H_b0[m] @ p_seq for m in range(M_BS)]) + W0
        Y1_an = np.array([H_b1[m] @ p_seq for m in range(M_BS)]) + W1
        Y0_m, lhr0, lhi0 = quantize_iq(Y0_an, n_bits)
        Y1_m, lhr1, lhi1 = quantize_iq(Y1_an, n_bits)

        et, ev, Gh = ul_probit_2burst_estimate(Y0_m, lhr0, lhi0, Y1_m, lhr1, lhi1, p_seq, gap_b, N_b, L_cp, n_bits)
        H_dl_k_est = eval_dl_channel_slot(N, L_cp, et, ev, Gh / ul_amp, offset_dl, wf_type, c1)
        est_H_dl_users.append(H_dl_k_est)

    d_users_td = np.array([f[5] for f in dl_frames])  # (K, N)
    dl_noise_var = 10.0 ** (-dl_snr_db / 10.0)
    W_dl = np.sqrt(dl_noise_var / 2.0) * (rng.standard_normal((K, N)) + 1j * rng.standard_normal((K, N)))

    out = {}

    # --- ARM 1: Oracle_TrueDLCSI_CCD ---
    X_or = wideband_lowbit_precoder(true_H_dl_users, d_users_td, n_bits, reg_rho=0.08, n_ccd_sweeps=2)
    ue_errs_or = []
    for k in range(K):
        ib, s_full, p_idx, d_idx, Phi, _, pm, ipm, _ = dl_frames[k]
        y_k = sum(true_H_dl_users[k][m] @ X_or[m] for m in range(M_BS)) + W_dl[k]
        dec_k = ue_decode_dl(y_k, Phi, s_full[p_idx], p_idx, d_idx, n_info, pm, ipm)
        ue_errs_or.append(int(not np.all(dec_k == ib)))
    out["Oracle_TrueDLCSI_CCD"] = float(np.mean(ue_errs_or))

    # --- ARM 2: Equipped Steelman (R1 sweep over regularization rho) ---
    for rho in rho_grid:
        X_st = wideband_lowbit_precoder(est_H_dl_users, d_users_td, n_bits, reg_rho=rho, n_ccd_sweeps=2)
        ue_errs_st = []
        for k in range(K):
            ib, s_full, p_idx, d_idx, Phi, _, pm, ipm, _ = dl_frames[k]
            y_k = sum(true_H_dl_users[k][m] @ X_st[m] for m in range(M_BS)) + W_dl[k]
            dec_k = ue_decode_dl(y_k, Phi, s_full[p_idx], p_idx, d_idx, n_info, pm, ipm)
            ue_errs_st.append(int(not np.all(dec_k == ib)))
        out[f"Steelman_CCD_r{rho:.2f}"] = float(np.mean(ue_errs_st))

    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n_frames", type=int, default=40)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out_json", type=str, default="p3_teardown_summary.json")
    args = parser.parse_args()

    rho_grid = [0.05, 0.15, 0.40, 1.00]
    configs = [
        ("Sanity_InfBit_OFDM", "OFDM", 16, 10.0, [4.0, 8.0]),
        ("TDD_1Bit_UL10dB_OFDM", "OFDM", 1, 10.0, [8.0, 12.0, 16.0]),
        ("TDD_1Bit_UL10dB_AFDM", "AFDM", 1, 10.0, [8.0, 12.0, 16.0]),
        ("TDD_1Bit_UL18dB_OFDM", "OFDM", 1, 18.0, [8.0, 12.0, 16.0]),
        ("TDD_2Bit_UL12dB_OFDM", "OFDM", 2, 12.0, [6.0, 10.0, 14.0]),
    ]

    t0 = time.time()
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for label, wf_type, n_bits, ul_snr_db, dl_snrs in configs:
            results[label] = {}
            for dl_snr_db in dl_snrs:
                tasks = [
                    (202612080 + 1000 * i + i, wf_type, n_bits, ul_snr_db, dl_snr_db, rho_grid)
                    for i in range(args.n_frames)
                ]
                rows = list(ex.map(run_single_frame, tasks))
                keys = list(rows[0].keys())
                agg = {k: float(np.mean([r[k] for r in rows])) for k in keys}
                st_keys = [f"Steelman_CCD_r{r:.2f}" for r in rho_grid]
                best_k = min(st_keys, key=lambda k: agg[k])
                agg["Best_Steelman_Key"] = best_k
                agg["Best_Steelman_FER"] = agg[best_k]
                results[label][f"DL_{dl_snr_db:.1f}dB"] = agg
                print(
                    f"[{label} @ DL={dl_snr_db:.1f}dB] "
                    f"Oracle={agg['Oracle_TrueDLCSI_CCD']:.3f} | "
                    f"BestSteel({best_k})={agg['Best_Steelman_FER']:.3f}",
                    flush=True,
                )

    summary = {"elapsed_sec": time.time() - t0, "n_frames": args.n_frames, "results": results}
    with open(args.out_json, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Done in {summary['elapsed_sec']:.1f}s -> {args.out_json}")


if __name__ == "__main__":
    main()
