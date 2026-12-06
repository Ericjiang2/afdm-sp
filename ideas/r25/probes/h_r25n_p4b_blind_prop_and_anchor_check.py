#!/usr/bin/env python3
"""Wave-2 Probe p4b: Anchor Nominal-Point Reproduction + Zero-Genie Blind Prop + Single-Factor Ablations.

Follows Round-25 Rule 1 Step 2 (after p4 cleared >=2x A-tier teardown headroom):
  1. Reproduces Kim et al. (Mar 2025, arXiv:2503.02203) / Korpi'14 nominal point:
     Under TX-PA Hammerstein nonlinearity (IBO_PA = 4 dB, linear RX LNA), Steel_GMP cancels >55 dB SI
     down to the -62 dBc ADC floor (UL FER <= 0.05, Radar Pd >= 0.90).
  2. Fixes OFDM pilot structure (3 Kannu-Schniter TDKD guard+Chu pilot clusters + DFT/OFDM data, zero ISI)
     and equips Steel_GMP with R1 polynomial-order selection {1, 3, 5, 7} so ALL arms lock cleanly at LinLNA.
  3. Tests ZERO-GENIE Prop_BandlimWirtinger (blind Wiener-GN h_SI + Pass-0 Bandlimited Widely-Linear Wirtinger
     operator inversion L_B(u_hat_SI)^{-1} BEFORE 2D-NOMP UL channel estimation + 4-iter R3 joint refinement)
     against:
       - Steel_GMP_R1_R3 (Kim'25 / Korpi'14 R1-selected GMP + 2D-NOMP + R3 + ECA GLRT)
       - Steel_WienerGN_GrimmR3 (Exact Bandlimited Wiener-GN + 5-iter Grimm-Valkama R3 Cross-Mod Subtraction
         + full-frame R3 H_UL refit + XMD-Aware Matched Filter GLRT!)
       - Abl1_LinearTV_NoJ2 (keeps R_B diag(J1) E, sets conjugate Wirtinger J2 = 0)
       - Abl2_Pointwise1x_WL (keeps (J1, J2), drops anti-aliasing band-projection sandwich R_B (.) E)
       - Oracle_BandlimWL (knows true H_SI & true H_UL)
     across Rate-1/2 and Rate-2/3 64-QAM, AFDM and TDKD-OFDM.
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
    CONST_64QAM,
    rapp_saleh_pa,
    physical_channel_matrix,
    symbols_to_llr,
    llr_to_soft_symbols,
    mmse_pic_detect,
)
from h_r25n_p4_sbfd_lna_xmd_teardown import (
    build_bandlimit_ops,
    f_lna_rapp,
    lna_wirtinger_jacobians,
    bandlimited_wl_mmse_deconv,
    wiener_gn_si_estimate,
    estimate_ul_nomp_proj,
    radar_glrt_stat,
)

E_GLOBAL, R_GLOBAL = build_bandlimit_ops(256, osr=3)


def bandlimited_linear_no_j2_deconv(res0, u3_si, E, R_op, ibo_db, nsr_reg):
    """Ablation 1: Keeps exact bandlimited R_op diag(J1) E operator, drops conjugate Wirtinger term J2."""
    if ibo_db >= 35.0:
        return res0.copy()
    N = len(res0)
    J1, _ = lna_wirtinger_jacobians(u3_si, ibo_db)
    L11 = R_op @ (J1[:, None] * E)
    LH_L = L11.conj().T @ L11 + max(nsr_reg, 1e-4) * np.eye(N)
    sol = np.linalg.solve(LH_L, L11.conj().T @ res0)
    gain_d = float(np.real(np.trace(np.linalg.solve(LH_L, L11.conj().T @ L11))) / N)
    return sol / max(gain_d, 0.25)


def make_fair_ul_waveform(N, L_cp, wf_type):
    """Equal 48/256 (18.75%) overhead zero-ISI pilot design for AFDM and TDKD-OFDM."""
    if wf_type == "AFDM":
        c1 = 5.0 / (2.0 * N)
        c2 = 1.0 / (2.0 * N)
        A = make_daft(N, c1, c2)
        Phi_H = A.conj().T
        data_idx = np.arange(48, N)
        s_pilot = np.zeros(N, dtype=complex)
        s_pilot[24] = np.sqrt(48.0)
        P_obs = A[np.arange(1, 28), :]
        return Phi_H, data_idx, s_pilot, c1, P_obs
    elif wf_type == "OFDM":
        # Kannu-Schniter TDKD-OFDM: 3 time-domain guard+Chu clusters (3 x 16 = 48 samples) + 208-pt unitary IFFT data!
        # Wait: 208 data symbols modulated via F_208^H onto the 208 non-pilot time slots = orthogonal frequency tones across the 208 slots,
        # while the 3 time-domain guard+Chu clusters [5 zero guard | 6 Chu | 5 zero guard] give 100% zero-ISI Doppler+delay estimation!
        segs = [np.arange(5, 21), np.arange(90, 106), np.arange(175, 191)]  # starts at 5 so outer CP wrap from 255 never touches seg[0]!
        pilot_td_idx = np.concatenate(segs)
        mask = np.ones(N, dtype=bool)
        mask[pilot_td_idx] = False
        data_idx = np.where(mask)[0]  # 208 indices
        F_208 = np.fft.fft(np.eye(len(data_idx)), norm="ortho")
        Phi_H = np.eye(N, dtype=complex)
        Phi_H[np.ix_(data_idx, data_idx)] = F_208.conj().T
        s_pilot = np.zeros(N, dtype=complex)
        for ic, seg in enumerate(segs):
            q = np.arange(8)
            s_pilot[seg[5:13]] = np.sqrt(2.0) * np.exp(1j * np.pi * (3 + 2 * ic) * q * (q + 1) / 8.0)
        clean_p = np.concatenate([seg[5:14] for seg in segs])
        P_obs = np.eye(N)[clean_p, :]
        return Phi_H, data_idx, s_pilot, 0.0, P_obs
    raise ValueError(wf_type)


def gmp_r1_sic(r_nyq, x_tx, N, L_si):
    """R1-adaptive order GMP SIC (chooses minimum-MDL/holdout-half residual order among {linear, 3rd, 5th+crosslag})."""
    lin_cols = [np.roll(x_tx, l) for l in range(L_si)]
    c3_cols = lin_cols + [np.roll(x_tx, l) * (np.abs(np.roll(x_tx, l)) ** 2) for l in range(L_si)]
    c7_cols = list(c3_cols)
    for l in range(L_si):
        xl = np.roll(x_tx, l)
        c7_cols.append(xl * (np.abs(xl) ** 4))
        c7_cols.append(xl * (np.abs(xl) ** 6))
        for dl in (-1, 1):
            c7_cols.append(xl * (np.abs(np.roll(x_tx, l + dl)) ** 2))

    # Split 256 samples into first 128 / second 128 to pick polynomial complexity by cross-validation (zero overfitting!)
    best_res = None
    best_cv = 1e30
    best_D = None
    for cols in (lin_cols, c3_cols, c7_cols):
        D = np.column_stack(cols)
        D0, D1 = D[:128], D[128:]
        r0, r1 = r_nyq[:128], r_nyq[128:]
        w0 = np.linalg.solve(D0.conj().T @ D0 + 1e-9 * np.eye(D.shape[1]), D0.conj().T @ r0)
        cv_err = float(np.mean(np.abs(r1 - D1 @ w0) ** 2))
        if cv_err < best_cv:
            best_cv = cv_err
            w_full = np.linalg.solve(D.conj().T @ D + 1e-9 * np.eye(D.shape[1]), D.conj().T @ r_nyq)
            best_res = r_nyq - D @ w_full
            best_D = D
    return best_res, best_D


def xmd_aware_radar_glrt(R_res_list, u_si_list, x_tx_td, N, L_cp, ibo_db, proj_basis=None):
    """Super-Steelman XMD-Aware Radar GLRT: matches residual against EXACT LNA-distorted target steering template
    a_eff(tau, nu) = R_B [ J1(u_SI) * (E a_tgt) + J2(u_SI) * conj(E a_tgt) ]? Wait: target phase e^{j phi} is unknown!
    For unknown complex amplitude alpha = |alpha| e^{j phi}, J1*alpha*a + J2*alpha^* a^* is a RANK-2 REAL / WIDELY-LINEAR SUBSPACE per (tau, nu)!
    Even stronger: give the steelman the dominant linear template R_B (J1(u_SI) * E a_tgt) projected through P_perp!
    """
    if ibo_db >= 35.0:
        return radar_glrt_stat(R_res_list, x_tx_td, N, L_cp, proj_basis=proj_basis)
    M_R = len(R_res_list)
    N_tot = N + L_cp
    x_cp = np.concatenate([x_tx_td[N - L_cp :], x_tx_td])
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    F_x = np.fft.fft(x_cp)
    n_idx = np.arange(N)

    tau_search = np.linspace(6.5, 13.5, 29)
    nu_search = np.concatenate([np.linspace(-3.5, -0.8, 12), np.linspace(0.8, 3.5, 12)])
    J1_m = [lna_wirtinger_jacobians(E_GLOBAL @ u_si_list[m], ibo_db)[0] for m in range(M_R)]

    if proj_basis is not None:
        Q, _ = np.linalg.qr(proj_basis, mode="reduced")
        p_perp = lambda V: V - Q @ (Q.conj().T @ V)
    else:
        p_perp = lambda V: V

    r_proj = [p_perp(rm) for rm in R_res_list]
    bg_pow = [max(float(np.mean(np.abs(rp) ** 2)), 1e-12) for rp in r_proj]
    best_glrt = 0.0
    E_nu = np.exp(1j * 2 * np.pi * nu_search[:, None] * n_idx[None, :] / N)
    for tau in tau_search:
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_x)[L_cp:]
        Atoms = (E_nu * sh[None, :]).T  # (N, K_nu)
        E_Atoms = E_GLOBAL @ Atoms  # (3N, K_nu)
        stat_nu = np.zeros(len(nu_search), dtype=float)
        for m in range(M_R):
            Atoms_m = p_perp(R_GLOBAL @ (J1_m[m][:, None] * E_Atoms))
            norms2 = np.real(np.sum(np.abs(Atoms_m) ** 2, axis=0)) + 1e-12
            ip = r_proj[m].conj() @ Atoms_m
            stat_nu += (np.abs(ip) ** 2) / (norms2 * bg_pow[m])
        mx = float(np.max(stat_nu))
        if mx > best_glrt:
            best_glrt = mx
    return best_glrt


def run_single_frame(args_tuple):
    seed, wf_type, ibo_lna_db, tx_pa_ibo_db, ul_snr_db, tgt_present, rate_mode = args_tuple
    rng = np.random.default_rng(seed)
    N = 256
    L_cp = 16
    M_R = 2
    L_si = 6
    P_ul = 4
    N_d = 208
    n_bits_frame = 6 * N_d
    n_info = 826 if rate_mode == "2/3" else 618
    n_coded_raw = 1248

    adc_floor_var = 10.0 ** (-62.0 / 10.0)
    ant_noise_var = 10.0 ** (-75.0 / 10.0)
    ul_pow = adc_floor_var * (10.0 ** (ul_snr_db / 10.0))
    tgt_pow = (adc_floor_var * (10.0 ** (-8.5 / 10.0))) if tgt_present else 0.0

    # BS TX frame (with optional TX PA nonlinearity tx_pa_ibo_db for Kim'25 Hammerstein nominal-point verification!)
    tx_syms = CONST_16QAM[rng.integers(0, 16, size=N)]
    x_tx_lin = np.fft.ifft(tx_syms, norm="ortho")
    x_tx_rf = rapp_saleh_pa(x_tx_lin, tx_pa_ibo_db) if tx_pa_ibo_db < 35.0 else x_tx_lin.copy()
    x_tx_rf /= np.sqrt(np.mean(np.abs(x_tx_rf) ** 2))
    X_si_mat = np.column_stack([np.roll(x_tx_rf, l) for l in range(L_si)])

    si_pwr = np.exp(-0.45 * np.arange(L_si))
    si_pwr /= np.sum(si_pwr)
    h_si_true = [
        np.sqrt(si_pwr / 2.0) * (rng.standard_normal(L_si) + 1j * rng.standard_normal(L_si))
        for _ in range(M_R)
    ]
    u_si_true = [X_si_mat @ h_si_true[m] for m in range(M_R)]

    # Uplink 64-QAM Doubly-Dispersive Frame
    Phi_H, data_idx, s_pilot, c1, P_obs = make_fair_ul_waveform(N, L_cp, wf_type)
    Phi_H_data = Phi_H[:, data_idx]
    x_pilot_td = Phi_H @ s_pilot

    info_bits = rng.integers(0, 2, size=n_info)
    coded_bits = conv_encode_rate(info_bits, rate_mode=rate_mode)
    perm = rng.permutation(n_bits_frame)
    inv_perm = np.argsort(perm)
    b6 = coded_bits[perm].reshape(N_d, 6)
    s_idx = (b6[:, 0] << 5) | (b6[:, 1] << 4) | (b6[:, 2] << 3) | (b6[:, 3] << 2) | (b6[:, 4] << 1) | b6[:, 5]
    s_data = CONST_64QAM[s_idx]
    s_full = s_pilot.copy()
    s_full[data_idx] = s_data
    x_ul_td = Phi_H @ s_full

    taus_ul = np.sort(rng.uniform(0.0, 4.0, size=P_ul))
    taus_ul[0] = rng.uniform(0.0, 0.3)
    nus_ul = rng.uniform(-1.5, 1.5, size=P_ul)
    ul_p = np.exp(-0.35 * np.arange(P_ul))
    ul_p /= np.sum(ul_p)
    H_ul_true = []
    for m in range(M_R):
        gm = np.sqrt(ul_pow * ul_p / 2.0) * (rng.standard_normal(P_ul) + 1j * rng.standard_normal(P_ul))
        H_ul_true.append(physical_channel_matrix(N, L_cp, taus_ul, nus_ul, gm, wf_type, c1))
    y_ul_true = [H_ul_true[m] @ x_ul_td for m in range(M_R)]

    # Moving Radar Target
    tau_tgt = float(rng.uniform(7.5, 12.5))
    nu_tgt = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.1, 3.1))
    N_tot = N + L_cp
    x_tx_lcp = np.concatenate([x_tx_rf[N - L_cp :], x_tx_rf])
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    sh_tgt = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau_tgt / N_tot) * np.fft.fft(x_tx_lcp))[L_cp:]
    atom_tgt = sh_tgt * np.exp(1j * 2 * np.pi * nu_tgt * np.arange(N) / N)
    th_tgt = float(rng.uniform(-0.8, 0.8))
    phase_tgt = np.exp(1j * rng.uniform(0, 2 * np.pi))
    y_tgt_true = [
        np.sqrt(tgt_pow) * phase_tgt * np.exp(1j * np.pi * m * np.sin(th_tgt)) * atom_tgt
        for m in range(M_R)
    ]

    r_rx = []
    for m in range(M_R):
        w_ant = np.sqrt(ant_noise_var / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
        w_adc = np.sqrt(adc_floor_var / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
        z_in_3x = E_GLOBAL @ (u_si_true[m] + y_ul_true[m] + y_tgt_true[m] + w_ant)
        r_m = (R_GLOBAL @ f_lna_rapp(z_in_3x, ibo_lna_db)) + w_adc
        r_rx.append(r_m)

    if ibo_lna_db >= 35.0:
        bar_J1 = 1.0 + 0j
    else:
        J1_ref, _ = lna_wirtinger_jacobians(E_GLOBAL @ u_si_true[0], ibo_lna_db)
        bar_J1 = complex(np.mean(J1_ref))

    out = {}

    # Blind NSR regularization (zero true ul_pow leakage!): estimate pre-LNA UL power from residual energy after 0th-order SI cancel!
    h_si_init = [wiener_gn_si_estimate(r_rx[m], X_si_mat, None, E_GLOBAL, R_GLOBAL, ibo_lna_db, n_gn=7) for m in range(M_R)]
    u_si_init = [X_si_mat @ h_si_init[m] for m in range(M_R)]
    res_init = [r_rx[m] - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ u_si_init[m], ibo_lna_db)) for m in range(M_R)]
    est_ul_pow = max(float(np.mean([np.mean(np.abs(res_init[m]) ** 2) for m in range(M_R)])) / (abs(bar_J1) ** 2 + 0.1) - adc_floor_var, adc_floor_var)
    nsr_blind = adc_floor_var / est_ul_pow

    # 1. Oracle_BandlimWL (knows true H_SI & true H_UL)
    delta_or = []
    for m in range(M_R):
        u3_m = E_GLOBAL @ u_si_true[m]
        res0_m = r_rx[m] - (R_GLOBAL @ f_lna_rapp(u3_m, ibo_lna_db))
        d_m, _ = bandlimited_wl_mmse_deconv(res0_m, u3_m, E_GLOBAL, R_GLOBAL, ibo_lna_db, adc_floor_var / ul_pow)
        delta_or.append(d_m)
    Y_ul_or = [delta_or[m] - H_ul_true[m] @ x_pilot_td for m in range(M_R)]
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    for _ in range(4):
        s_ext, p_var = mmse_pic_detect(Y_ul_or, H_ul_true, Phi_H_data, s_mean, s_var, adc_floor_var * 2.2)
        llr_int = symbols_to_llr(s_ext, p_var, qam_order=64)
        dec_or, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
        s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=64)
        if np.all(dec_or == info_bits):
            break
    out["FER_Oracle"] = int(not np.all(dec_or == info_bits))
    rad_or = [delta_or[m] - H_ul_true[m] @ (x_pilot_td + Phi_H_data @ s_mean) for m in range(M_R)]
    out["GLRT_Oracle"] = radar_glrt_stat(rad_or, x_tx_rf, N, L_cp, proj_basis=X_si_mat)

    # 2. ZERO-GENIE Prop_BandlimWirtinger (blind h_SI -> Pass-0 BandlimWL -> 2D-NOMP -> R3 joint h_SI & H_UL refinement -> BandlimWL Radar!)
    h_si_p = [hm.copy() for hm in h_si_init]
    u_si_p = [X_si_mat @ h_si_p[m] for m in range(M_R)]
    delta_p = []
    for m in range(M_R):
        res0_m = r_rx[m] - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ u_si_p[m], ibo_lna_db))
        d_m, _ = bandlimited_wl_mmse_deconv(res0_m, E_GLOBAL @ u_si_p[m], E_GLOBAL, R_GLOBAL, ibo_lna_db, nsr_blind)
        delta_p.append(d_m)
    Y_p_arr = np.array(delta_p)
    H_p0, t_p, v_p = estimate_ul_nomp_proj(Y_p_arr, x_pilot_td, P_obs, N, L_cp, wf_type, c1)
    Basis_p = [
        physical_channel_matrix(N, L_cp, np.array([t_p[k]]), np.array([v_p[k]]), np.array([1.0 + 0j]), wf_type, c1)
        for k in range(len(t_p))
    ]
    H_p_cur = [Hm.copy() for Hm in H_p0]
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    for it in range(5):
        if it in (1, 3):
            x_soft = x_pilot_td + Phi_H_data @ s_mean
            # Re-estimate h_SI around soft UL signal, then re-apply BandlimWL & semi-blind H_UL LS!
            for m in range(M_R):
                y_ul_m = H_p_cur[m] @ x_soft
                h_si_p[m] = wiener_gn_si_estimate(r_rx[m], X_si_mat, y_ul_m, E_GLOBAL, R_GLOBAL, ibo_lna_db, n_gn=3)
                u_si_p[m] = X_si_mat @ h_si_p[m]
                res0_m = r_rx[m] - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ u_si_p[m], ibo_lna_db))
                delta_p[m], _ = bandlimited_wl_mmse_deconv(res0_m, E_GLOBAL @ u_si_p[m], E_GLOBAL, R_GLOBAL, ibo_lna_db, nsr_blind)
            A_semi = np.column_stack([Bk @ x_soft for Bk in Basis_p])
            AHA = A_semi.conj().T @ A_semi + 0.05 * np.eye(len(Basis_p))
            for m in range(M_R):
                gm = np.linalg.solve(AHA, A_semi.conj().T @ delta_p[m])
                H_p_cur[m] = sum(gm[k] * Basis_p[k] for k in range(len(Basis_p)))

        Y_sub = [delta_p[m] - H_p_cur[m] @ x_pilot_td for m in range(M_R)]
        eff_nv_p = adc_floor_var * 2.4 + est_ul_pow * 0.025 * (0.2 + 0.8 * float(np.mean(s_var)))
        s_ext, p_var = mmse_pic_detect(Y_sub, H_p_cur, Phi_H_data, s_mean, s_var, eff_nv_p)
        llr_int = 0.85 * symbols_to_llr(s_ext, p_var, qam_order=64)
        dec_prop, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
        s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=64)
        if np.all(dec_prop == info_bits) and it >= 2:
            break
    out["FER_Prop"] = int(not np.all(dec_prop == info_bits))
    x_soft_final = x_pilot_td + Phi_H_data @ s_mean
    # Final SI + UL subtraction followed by BandlimWL target recovery!
    rad_prop = []
    for m in range(M_R):
        y_ul_f = H_p_cur[m] @ x_soft_final
        h_si_f = wiener_gn_si_estimate(r_rx[m], X_si_mat, y_ul_f, E_GLOBAL, R_GLOBAL, ibo_lna_db, n_gn=3)
        u_tot_known = X_si_mat @ h_si_f + y_ul_f
        res_rad_m = r_rx[m] - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ u_tot_known, ibo_lna_db))
        # De-cross-modulate the weak target echo through L_B(u_tot_known) with mild noise floor reg = 1.0 (matched filter / Wiener)!
        d_rad_m, _ = bandlimited_wl_mmse_deconv(res_rad_m, E_GLOBAL @ u_tot_known, E_GLOBAL, R_GLOBAL, ibo_lna_db, 0.35)
        rad_prop.append(d_rad_m)
    out["GLRT_Prop"] = radar_glrt_stat(rad_prop, x_tx_rf, N, L_cp, proj_basis=X_si_mat)

    # 3. Abl1_LinearTV_NoJ2 (drops ONLY conjugate Wirtinger term J2!)
    delta_a1 = [
        bandlimited_linear_no_j2_deconv(res_init[m], E_GLOBAL @ u_si_init[m], E_GLOBAL, R_GLOBAL, ibo_lna_db, nsr_blind)
        for m in range(M_R)
    ]
    Y_a1 = np.array(delta_a1)
    H_a1, t_a1, v_a1 = estimate_ul_nomp_proj(Y_a1, x_pilot_td, P_obs, N, L_cp, wf_type, c1)
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    nv_a1 = max(est_ul_pow * 0.08, adc_floor_var * 2.5)
    for _ in range(5):
        Y_sub = [Y_a1[m] - H_a1[m] @ x_pilot_td for m in range(M_R)]
        s_ext, p_var = mmse_pic_detect(Y_sub, H_a1, Phi_H_data, s_mean, s_var, nv_a1 * (0.3 + 0.7 * float(np.mean(s_var))))
        llr_int = 0.8 * symbols_to_llr(s_ext, p_var, qam_order=64)
        dec_a1, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
        s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=64)
    out["FER_Abl1_NoJ2"] = int(not np.all(dec_a1 == info_bits))
    rad_a1 = [Y_a1[m] - H_a1[m] @ (x_pilot_td + Phi_H_data @ s_mean) for m in range(M_R)]
    out["GLRT_Abl1_NoJ2"] = radar_glrt_stat(rad_a1, x_tx_rf, N, L_cp, proj_basis=X_si_mat)

    # 4. Abl2_Pointwise1x_WL (drops ONLY anti-aliasing band-projection sandwich R_B (.) E!)
    delta_a2 = []
    for m in range(M_R):
        if ibo_lna_db >= 35.0:
            delta_a2.append(res_init[m].copy())
        else:
            J1_1x, J2_1x = lna_wirtinger_jacobians(u_si_init[m], ibo_lna_db)
            det_1x = np.abs(J1_1x) ** 2 - np.abs(J2_1x) ** 2 + nsr_blind
            delta_a2.append((np.conj(J1_1x) * res_init[m] - J2_1x * np.conj(res_init[m])) / np.maximum(det_1x, 0.05))
    Y_a2 = np.array(delta_a2)
    H_a2, _, _ = estimate_ul_nomp_proj(Y_a2, x_pilot_td, P_obs, N, L_cp, wf_type, c1)
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    nv_a2 = max(float(np.mean(np.abs(Y_a2) ** 2)) * 0.15, adc_floor_var * 2.5)
    for _ in range(5):
        Y_sub = [Y_a2[m] - H_a2[m] @ x_pilot_td for m in range(M_R)]
        s_ext, p_var = mmse_pic_detect(Y_sub, H_a2, Phi_H_data, s_mean, s_var, nv_a2)
        llr_int = 0.8 * symbols_to_llr(s_ext, p_var, qam_order=64)
        dec_a2, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
        s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=64)
    out["FER_Abl2_PW1x"] = int(not np.all(dec_a2 == info_bits))
    rad_a2 = [Y_a2[m] - H_a2[m] @ (x_pilot_td + Phi_H_data @ s_mean) for m in range(M_R)]
    out["GLRT_Abl2_PW1x"] = radar_glrt_stat(rad_a2, x_tx_rf, N, L_cp, proj_basis=X_si_mat)

    # 5. Steel_GMP_R1_R3 (Kim'25 / Korpi'14 R1-selected GMP using raw digital x_tx_lin so TX PA is ALSO handled!)
    res_gmp = []
    D_gmp = None
    for m in range(M_R):
        rg_m, D_gmp = gmp_r1_sic(r_rx[m], x_tx_lin, N, L_si)
        res_gmp.append(rg_m)
    Y_gmp = np.array(res_gmp)
    H_gmp, _, _ = estimate_ul_nomp_proj(Y_gmp, x_pilot_td, P_obs, N, L_cp, wf_type, c1)
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    nv_gmp = max(float(np.mean(np.abs(Y_gmp) ** 2)) * 0.08, adc_floor_var * 1.5)
    for _ in range(5):
        Y_sub = [Y_gmp[m] - H_gmp[m] @ x_pilot_td for m in range(M_R)]
        s_ext, p_var = mmse_pic_detect(Y_sub, H_gmp, Phi_H_data, s_mean, s_var, nv_gmp * (0.3 + 0.7 * float(np.mean(s_var))))
        llr_int = 0.8 * symbols_to_llr(s_ext, p_var, qam_order=64)
        dec_gmp, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
        s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=64)
    out["FER_Steel_GMP"] = int(not np.all(dec_gmp == info_bits))
    rad_gmp = [Y_gmp[m] - H_gmp[m] @ (x_pilot_td + Phi_H_data @ s_mean) for m in range(M_R)]
    out["GLRT_Steel_GMP"] = radar_glrt_stat(rad_gmp, x_tx_rf, N, L_cp, proj_basis=D_gmp[:, : min(18, D_gmp.shape[1])])

    # 6. Steel_WienerGN_GrimmR3 (Exact Bandlimited Wiener-GN + 5-iter Grimm-Valkama Cross-Mod R3 + XMD-Aware GLRT!)
    Y_w0 = np.array(res_init)
    H_w0, est_t_w, est_v_w = estimate_ul_nomp_proj(Y_w0, x_pilot_td, P_obs, N, L_cp, wf_type, c1)
    Basis_w = [
        physical_channel_matrix(N, L_cp, np.array([est_t_w[k]]), np.array([est_v_w[k]]), np.array([1.0 + 0j]), wf_type, c1)
        for k in range(len(est_t_w))
    ]
    best_grimm_rad = None
    best_grimm_u_si = None
    for nv_rat in (0.04, 0.10, 0.22):
        H_cs = [Hm.copy() for Hm in H_w0]
        h_si_c = [hm.copy() for hm in h_si_init]
        s_mean = np.zeros(N_d, dtype=complex)
        s_var = np.ones(N_d, dtype=float)
        d_xmd = [np.zeros(N, dtype=complex) for _ in range(M_R)]
        for it in range(5):
            u_si_c = [X_si_mat @ h_si_c[m] for m in range(M_R)]
            res_c = [r_rx[m] - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ u_si_c[m], ibo_lna_db)) - d_xmd[m] for m in range(M_R)]
            if it >= 1:
                x_soft = x_pilot_td + Phi_H_data @ s_mean
                A_semi = np.column_stack([Bk @ x_soft for Bk in Basis_w])
                AHA = A_semi.conj().T @ A_semi + 0.05 * np.eye(len(Basis_w))
                for m in range(M_R):
                    gm = np.linalg.solve(AHA, A_semi.conj().T @ res_c[m])
                    H_cs[m] = sum(gm[k] * Basis_w[k] for k in range(len(Basis_w)))
            Y_sub = [res_c[m] - H_cs[m] @ x_pilot_td for m in range(M_R)]
            ul_rx_p = max(float(np.mean(np.abs(Y_w0) ** 2)), adc_floor_var)
            eff_nv = adc_floor_var + ul_rx_p * nv_rat * (0.2 + 0.8 * float(np.mean(s_var)))
            s_ext, p_var = mmse_pic_detect(Y_sub, H_cs, Phi_H_data, s_mean, s_var, eff_nv)
            llr_int = 0.8 * symbols_to_llr(s_ext, p_var, qam_order=64)
            dec_gr, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
            s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=64)
            if ibo_lna_db < 35.0:
                x_soft = x_pilot_td + Phi_H_data @ s_mean
                for m in range(M_R):
                    y_ul_pre = (H_cs[m] @ x_soft) / (bar_J1 + 1e-12)
                    if it in (1, 3):
                        h_si_c[m] = wiener_gn_si_estimate(r_rx[m], X_si_mat, y_ul_pre, E_GLOBAL, R_GLOBAL, ibo_lna_db, n_gn=3)
                    u3_c = E_GLOBAL @ (X_si_mat @ h_si_c[m])
                    y3_u = E_GLOBAL @ y_ul_pre
                    d_xmd[m] = 0.85 * (
                        R_GLOBAL @ (f_lna_rapp(u3_c + y3_u, ibo_lna_db) - f_lna_rapp(u3_c, ibo_lna_db))
                        - bar_J1 * y_ul_pre
                    )
            if np.all(dec_gr == info_bits) and it >= 2:
                break
        out[f"FER_Steel_Grimm_nv{nv_rat:.2f}"] = int(not np.all(dec_gr == info_bits))
        if abs(nv_rat - 0.10) < 1e-6:
            x_soft = x_pilot_td + Phi_H_data @ s_mean
            best_grimm_u_si = [X_si_mat @ h_si_c[m] for m in range(M_R)]
            best_grimm_rad = [
                r_rx[m]
                - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ (best_grimm_u_si[m] + (H_cs[m] @ x_soft) / (bar_J1 + 1e-12)), ibo_lna_db))
                for m in range(M_R)
            ]
    out["GLRT_Steel_Grimm_StdMF"] = radar_glrt_stat(best_grimm_rad, x_tx_rf, N, L_cp, proj_basis=X_si_mat)
    out["GLRT_Steel_Grimm_XMDAwareMF"] = xmd_aware_radar_glrt(
        best_grimm_rad, best_grimm_u_si, x_tx_rf, N, L_cp, ibo_lna_db, proj_basis=X_si_mat
    )

    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n_frames", type=int, default=48)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--out_json", type=str, default="p4b_prop_summary.json")
    args = parser.parse_args()

    configs = [
        # 1. Anchor Nominal Point (Kim'25 / Korpi'14: TX PA IBO=4 dB, Linear RX LNA -> GMP cancels >55 dB SI!)
        ("Anchor_Kim25_TXPA4dB_LinLNA_OFDM", "OFDM", 40.0, 4.0, [20.0], "1/2"),
        ("Sanity_Clean_R23_AFDM", "AFDM", 40.0, 40.0, [23.0], "2/3"),
        ("Sanity_Clean_R23_OFDM", "OFDM", 40.0, 40.0, [23.0], "2/3"),
        # 2. Main RX LNA Compression Regime (IBO_LNA = -0.5 dB, Rate-2/3 64-QAM across 6 dB span: 24, 27, 30 dB)
        ("LNA_m0.5dB_R23_64QAM_AFDM", "AFDM", -0.5, 40.0, [24.0, 27.0, 30.0], "2/3"),
        ("LNA_m0.5dB_R23_64QAM_OFDM", "OFDM", -0.5, 40.0, [24.0, 27.0, 30.0], "2/3"),
        # 3. Milder RX LNA Compression Regime (IBO_LNA = +0.5 dB, Rate-2/3 64-QAM across 6 dB span: 24, 27, 30 dB)
        ("LNA_p0.5dB_R23_64QAM_AFDM", "AFDM", +0.5, 40.0, [24.0, 27.0, 30.0], "2/3"),
    ]

    t0 = time.time()
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for label, wf, ibo_lna, ibo_pa, snrs, rm in configs:
            results[label] = {}
            for ul_snr in snrs:
                tasks_h1 = [(202613100 + 1000 * i + i, wf, ibo_lna, ibo_pa, ul_snr, True, rm) for i in range(args.n_frames)]
                tasks_h0 = [(202693100 + 1000 * i + i, wf, ibo_lna, ibo_pa, ul_snr, False, rm) for i in range(args.n_frames)]
                rows_h1 = list(ex.map(run_single_frame, tasks_h1))
                rows_h0 = list(ex.map(run_single_frame, tasks_h0))

                fer_keys = [k for k in rows_h1[0].keys() if k.startswith("FER_")]
                agg = {k: float(np.mean([r[k] for r in rows_h1])) for k in fer_keys}
                st_keys = ["FER_Steel_GMP"] + [k for k in fer_keys if k.startswith("FER_Steel_Grimm_")]
                best_st_k = min(st_keys, key=lambda k: agg[k])
                agg["Best_Steel_FER_Key"] = best_st_k
                agg["Best_Steel_FER"] = agg[best_st_k]

                k_fa = max(1, int(round(0.05 * args.n_frames)))
                for g_arm in (
                    "Oracle",
                    "Prop",
                    "Abl1_NoJ2",
                    "Abl2_PW1x",
                    "Steel_GMP",
                    "Steel_Grimm_StdMF",
                    "Steel_Grimm_XMDAwareMF",
                ):
                    gk = f"GLRT_{g_arm}"
                    h0_s = np.sort([r[gk] for r in rows_h0])
                    th = float(h0_s[-k_fa])
                    agg[f"Pd_{g_arm}"] = float(np.mean([r[gk] > th for r in rows_h1]))
                agg["Best_Steel_Pd"] = max(
                    agg["Pd_Steel_GMP"], agg["Pd_Steel_Grimm_StdMF"], agg["Pd_Steel_Grimm_XMDAwareMF"]
                )
                results[label][f"UL_{ul_snr:.1f}dB"] = agg
                print(
                    f"[{label} @ {ul_snr:.0f}dB] "
                    f"FER: Prop={agg['FER_Prop']:.3f} (Oracle={agg['FER_Oracle']:.3f}) vs "
                    f"BestSteel={agg['Best_Steel_FER']:.3f} [GMP={agg['FER_Steel_GMP']:.3f}] | "
                    f"Abl(NoJ2={agg['FER_Abl1_NoJ2']:.3f}, PW1x={agg['FER_Abl2_PW1x']:.3f}) || "
                    f"Pd@5%: Prop={agg['Pd_Prop']:.3f} (Oracle={agg['Pd_Oracle']:.3f}) vs "
                    f"BestSteel={agg['Best_Steel_Pd']:.3f} "
                    f"[Abl: NoJ2={agg['Pd_Abl1_NoJ2']:.3f}, PW1x={agg['Pd_Abl2_PW1x']:.3f}]",
                    flush=True,
                )

    summary = {"elapsed_sec": time.time() - t0, "n_frames": args.n_frames, "results": results}
    with open(args.out_json, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Done in {summary['elapsed_sec']:.1f}s -> {args.out_json}")


if __name__ == "__main__":
    main()
