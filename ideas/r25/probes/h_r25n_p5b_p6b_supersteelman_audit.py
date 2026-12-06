#!/usr/bin/env python3
"""Wave-3 Super-Steelman Audit (p5b & p6b):
1. p5b: Verifies whether replacing DAFT-domain embedded pilot with elementary Time-Domain
   Guard+Pilot Clusters (`TDM-Pilot AFDM` + exact calibrated `f_TWTA(x_pil)` atom + Wachowiak R3)
   immediately closes the p5 Dual-LEO Saleh TWTA (`IBO = 0.0 dB`) gap to `OracleWL`.
2. p6b: Verifies whether equipping the 1-RF-Chain JPTA Steelman with **Strong-First R3 SIC
   3D-NOMP Channel Re-Estimation** (subtracting decoded +12 dB strong users 1 & 3 from `y_rf`
   and re-running 3D-NOMP for weak users 0 & 2 inside the R3 loop) closes the p6 gap to
   `Oracle_SameJPTA`, OR if a true >= 5x hardware floor remains!
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import json
import time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

from h_r25n_p1_ul_pa_pn_dd_teardown import (
    make_daft,
    conv_encode_rate,
    bcjr_decode,
    CONST_16QAM,
    CONST_64QAM,
    physical_channel_matrix,
    symbols_to_llr,
    llr_to_soft_symbols,
)
from h_r25n_p5_dualleo_twta_dd_teardown import (
    N_SUB,
    L_CP,
    E_OP,
    R_OP,
    saleh_twta,
    calibrate_bussgang_saleh,
    joint_2sat_nomp,
    joint_2stream_mmse_bcjr,
    oracle_joint_bandlim_gn,
    linear_mmse_pic,
)
from h_r25n_p6_jpta_1rf_dd_teardown import (
    M_ANT,
    K_UE,
    design_park_mo_type1_jpta,
    apply_jpta_1rf_channel,
    nomp_3d_jpta_user,
)


def run_p5b_frame(args):
    """Dual-LEO Saleh TWTA IBO=0.0 dB with TDM-Pilot AFDM (time-disjoint pilot clusters + 160-pt DAFT data)."""
    seed, snr_db = args
    rng = np.random.default_rng(seed)
    # 4 clusters of 24 samples = 96 samples: [5 zero | 4 Sat0 Chu | 5 zero | 4 Sat1 Chu | 6 zero]!
    # Note: 4 Chu + max_tau 3.8 <= 7.8 < 9, so Sat0 lands in seg[5:10], Sat1 starts at seg[14:18] and lands in seg[14:22],
    # and data starts at seg[24] (2 extra zero samples prevent sinc backward tail!).
    segs = [np.arange(5, 29), np.arange(69, 93), np.arange(137, 161), np.arange(205, 229)]
    pil_td = np.concatenate(segs)
    mask = np.ones(N_SUB, dtype=bool)
    mask[pil_td] = False
    data_idx = np.where(mask)[0]  # 160 data slots
    # Modulate 160 data symbols with a 160-pt unitary DAFT onto the 160 non-pilot time slots!
    A_160 = make_daft(len(data_idx), 5.0 / (2.0 * len(data_idx)), 1.0 / (2.0 * len(data_idx)))
    Phi_H = np.eye(N_SUB, dtype=complex)
    Phi_H[np.ix_(data_idx, data_idx)] = A_160.conj().T

    s_pil0 = np.zeros(N_SUB, dtype=complex)
    s_pil1 = np.zeros(N_SUB, dtype=complex)
    for ic, seg in enumerate(segs):
        q = np.arange(4)
        s_pil0[seg[5:9]] = np.sqrt(96.0 / 16.0) * np.exp(1j * np.pi * (1 + 2 * ic) * q * (q + 1) / 4.0)
        s_pil1[seg[14:18]] = np.sqrt(96.0 / 16.0) * np.exp(1j * np.pi * (3 + 2 * ic) * q * (q + 1) / 4.0)
    P_obs0 = np.eye(N_SUB)[np.concatenate([seg[5:13] for seg in segs]), :]
    P_obs1 = np.eye(N_SUB)[np.concatenate([seg[14:22] for seg in segs]), :]
    P_obs_list = [P_obs0, P_obs1]
    s_pil_list = [s_pil0, s_pil1]

    bps = 6
    N_d = len(data_idx)
    n_coded = N_d * bps
    n_info = n_coded // 2 - 6
    perm = np.arange(n_coded).reshape(bps, N_d).T.ravel()
    inv_perm = np.argsort(perm)
    ibo_db = 0.0

    bits_list, v_tx_list = [], []
    for s in range(2):
        bits = rng.integers(0, 2, size=n_info)
        cb = conv_encode_rate(bits, rate_mode="1/2")[perm].reshape(N_d, bps)
        sym_idx = (cb[:, 0] << 5) | (cb[:, 1] << 4) | (cb[:, 2] << 3) | (cb[:, 3] << 2) | (cb[:, 4] << 1) | cb[:, 5]
        s_vec = s_pil_list[s].copy()
        s_vec[data_idx] = CONST_64QAM[sym_idx]
        x_td = Phi_H @ s_vec
        v_tx_list.append(R_OP @ saleh_twta(E_OP @ x_td, ibo_db))
        bits_list.append(bits)

    k_rice = 10.0 ** (6.0 / 10.0)
    th0, th1 = np.deg2rad(rng.uniform(-55.0, -20.0)), np.deg2rad(rng.uniform(20.0, 55.0))
    a_los = [np.array([1.0, np.exp(1j * np.pi * np.sin(th0))]), np.array([1.0, np.exp(1j * np.pi * np.sin(th1))])]
    nu_ranges = [(1.25, 2.35), (-2.35, -1.25)]
    H_true = [[None, None], [None, None]]
    for s in range(2):
        taus = np.array([rng.uniform(0.0, 1.0), rng.uniform(1.0, 2.4), rng.uniform(2.4, 3.6)])
        nus = rng.uniform(nu_ranges[s][0], nu_ranges[s][1], size=3)
        lph = np.exp(1j * rng.uniform(0, 2 * np.pi))
        for m in range(2):
            gl = np.sqrt(k_rice / (k_rice + 1.0)) * lph * a_los[s][m]
            gn = np.sqrt(1.0 / (2.0 * (k_rice + 1.0))) * (rng.standard_normal(2) + 1j * rng.standard_normal(2)) / np.sqrt(2.0)
            H_true[m][s] = physical_channel_matrix(N_SUB, L_CP, taus, nus, np.array([gl, gn[0], gn[1]]), "OFDM", 0.0)

    sigma2 = 10.0 ** (-snr_db / 10.0)
    noise = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((2, N_SUB)) + 1j * rng.standard_normal((2, N_SUB)))
    Y_rx = [H_true[m][0] @ v_tx_list[0] + H_true[m][1] @ v_tx_list[1] + noise[m] for m in range(2)]

    # Exact post-TWTA pilot atom (since x_data == 0 on segs!)
    v_pil = [R_OP @ saleh_twta(E_OP @ s_pil0, ibo_db), R_OP @ saleh_twta(E_OP @ s_pil1, ibo_db)]
    H_hat = [joint_2sat_nomp(Y_rx[m], P_obs_list, v_pil, "OFDM", 0.0, K_max=3) for m in range(2)]

    # Calibrate Bussgang strictly on the 160 data slots!
    kap, dvar_cal = calibrate_bussgang_saleh(ibo_db, is_single_carrier=False)
    Phi_d = Phi_H[:, data_idx]
    G_st = np.vstack([np.hstack([kap * (H_hat[m][0] @ Phi_d), kap * (H_hat[m][1] @ Phi_d)]) for m in range(2)])

    best_st = 1
    for df in (0.015, 0.045, 0.10):
        s_means = [np.zeros(N_d, dtype=complex), np.zeros(N_d, dtype=complex)]
        s_vars = [np.ones(N_d, dtype=float), np.ones(N_d, dtype=float)]
        v_data_hat = [np.zeros(N_SUB, dtype=complex), np.zeros(N_SUB, dtype=complex)]
        fer_c = 1
        for r3 in range(5):
            # Subtract exact pilot response H_hat @ v_pil AND nonlinear data distortion H_hat @ (v_data_hat - kap * Phi_d s_means)
            y_cl = [
                Y_rx[m] - (H_hat[m][0] @ v_pil[0] + H_hat[m][1] @ v_pil[1])
                - (H_hat[m][0] @ v_data_hat[0] + H_hat[m][1] @ v_data_hat[1])
                for m in range(2)
            ]
            sig_e = sigma2 + 0.02 + (dvar_cal if r3 == 0 else df * float(0.5 * (np.mean(s_vars[0]) + np.mean(s_vars[1])) + 0.1))
            s_means, s_vars, fer_c = joint_2stream_mmse_bcjr(
                np.concatenate(y_cl), G_st, s_means, s_vars, sig_e, bits_list, n_info, "1/2", perm, inv_perm, damp=0.75
            )
            for s in range(2):
                xd_s = Phi_d @ s_means[s]
                xtot_s = s_pil_list[s] + xd_s
                v_tot_s = R_OP @ saleh_twta(E_OP @ xtot_s, ibo_db)
                v_data_hat[s] = (v_tot_s - v_pil[s]) - kap * xd_s
        if fer_c < best_st:
            best_st = fer_c

    # True-H reference with exact same Wachowiak loop
    G_tr = np.vstack([np.hstack([kap * (H_true[m][0] @ Phi_d), kap * (H_true[m][1] @ Phi_d)]) for m in range(2)])
    s_means = [np.zeros(N_d, dtype=complex), np.zeros(N_d, dtype=complex)]
    s_vars = [np.ones(N_d, dtype=float), np.ones(N_d, dtype=float)]
    v_data_hat = [np.zeros(N_SUB, dtype=complex), np.zeros(N_SUB, dtype=complex)]
    fer_tr = 1
    for r3 in range(5):
        y_cl = [
            Y_rx[m] - (H_true[m][0] @ v_pil[0] + H_true[m][1] @ v_pil[1])
            - (H_true[m][0] @ v_data_hat[0] + H_true[m][1] @ v_data_hat[1])
            for m in range(2)
        ]
        sig_e = sigma2 + (dvar_cal if r3 == 0 else 0.03 * float(0.5 * (np.mean(s_vars[0]) + np.mean(s_vars[1])) + 0.1))
        s_means, s_vars, fer_tr = joint_2stream_mmse_bcjr(
            np.concatenate(y_cl), G_tr, s_means, s_vars, sig_e, bits_list, n_info, "1/2", perm, inv_perm, damp=0.75
        )
        for s in range(2):
            xd_s = Phi_d @ s_means[s]
            v_data_hat[s] = (R_OP @ saleh_twta(E_OP @ (s_pil_list[s] + xd_s), ibo_db) - v_pil[s]) - kap * xd_s

    return {"TrueH_Wachowiak": fer_tr, "TDMPilot_AFDM_BlindSteel": best_st}


def run_p6b_frame(args):
    """1-RF-Chain Discrete-TTD JPTA with Strong-First R3 SIC 3D-NOMP Channel Re-Estimation!"""
    seed, weak_snr_db = args
    rng = np.random.default_rng(seed)
    theta_ues = np.deg2rad(np.array([-50.0, -16.0, 16.0, 50.0]) + rng.uniform(-3.0, 3.0, size=K_UE))
    rel_pows = np.array([1.0, 10.0 ** 1.2, 1.0, 10.0 ** 1.2])

    F_N = np.fft.fft(np.eye(N_SUB), norm="ortho")
    F_H = F_N.conj().T
    N_du = 40
    subbands_256, subbands_data, P_obs_u, pil_tones_u = [], [], [], []
    for u in range(K_UE):
        base = 64 * u
        p_centers = [base + 5, base + 29, base + 54]
        p_guard = {pc + g for pc in p_centers for g in range(-3, 4)}
        obs_bins = [pc + g for pc in p_centers for g in range(-2, 3)]
        d_tones = [k for k in range(base + 2, base + 63) if k not in p_guard][:N_du]
        subbands_256.append(np.arange(base + 2, base + 62))
        subbands_data.append(np.array(d_tones, dtype=int))
        pil_tones_u.append(np.array(p_centers, dtype=int))
        P_obs_u.append(F_N[np.array(obs_bins, dtype=int), :])

    bps = 4
    n_coded = N_du * bps
    n_info = n_coded // 2 - 6
    perm = np.arange(n_coded).reshape(bps, N_du).T.ravel()
    inv_perm = np.argsort(perm)

    bits_u, x_pil_u, x_tot_u = [], [], []
    for u in range(K_UE):
        bits = rng.integers(0, 2, size=n_info)
        ci = conv_encode_rate(bits, rate_mode="1/2")[perm].reshape(N_du, bps)
        sidx = (ci[:, 0] << 3) | (ci[:, 1] << 2) | (ci[:, 2] << 1) | ci[:, 3]
        s_freq_d = np.zeros(N_SUB, dtype=complex); s_freq_d[subbands_data[u]] = CONST_16QAM[sidx]
        s_freq_p = np.zeros(N_SUB, dtype=complex); s_freq_p[pil_tones_u[u]] = np.sqrt(8.0) * np.array([1.0, 1j, -1.0])
        scale_u = np.sqrt(rel_pows[u] * 4.0)
        xp = scale_u * (F_H @ s_freq_p)
        xd = scale_u * (F_H @ s_freq_d)
        bits_u.append(bits); x_pil_u.append(xp); x_tot_u.append(xp + xd)

    H_ant_u = []
    for u in range(K_UE):
        taus = np.array([rng.uniform(0.0, 1.0), rng.uniform(1.0, 2.5), rng.uniform(2.5, 3.8)])
        nus = rng.uniform(-2.3, 2.3, size=3)
        ths = theta_ues[u] + np.deg2rad(rng.uniform(-4.0, 4.0, size=3))
        pg = ((rng.standard_normal(3) + 1j * rng.standard_normal(3)) / np.sqrt(2.0)) * np.array([0.75, 0.48, 0.45])
        H_ant_u.append([physical_channel_matrix(N_SUB, L_CP, taus, nus, pg * np.exp(1j * np.pi * m * np.sin(ths)), "OFDM", 0.0) for m in range(M_ANT)])

    sigma2 = 10.0 ** (-weak_snr_db / 10.0)
    noise_ant = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((M_ANT, N_SUB)) + 1j * rng.standard_normal((M_ANT, N_SUB)))
    R_ant = [sum(H_ant_u[u][m] @ x_tot_u[u] for u in range(K_UE)) + noise_ant[m] for m in range(M_ANT)]

    phi_pm, d_pm = design_park_mo_type1_jpta(theta_ues, subbands_256)
    y_rf = sum((np.exp(1j * phi_pm[m]) / np.sqrt(M_ANT)) * np.roll(R_ant[m], shift=int(d_pm[m])) for m in range(M_ANT))
    H_true = [apply_jpta_1rf_channel(H_ant_u[u], phi_pm, d_pm) for u in range(K_UE)]

    # Oracle Known-H
    def eval_mud_true():
        yc = y_rf - sum(H_true[u] @ x_pil_u[u] for u in range(K_UE))
        G_all = np.hstack([H_true[u] @ (F_H[:, subbands_data[u]] * np.sqrt(4.0 * rel_pows[u])) for u in range(K_UE)])
        sm = [np.zeros(N_du, dtype=complex) for _ in range(K_UE)]
        sv = [np.ones(N_du, dtype=float) for _ in range(K_UE)]
        wf = [1, 1]
        for _ in range(4):
            sh, pv = linear_mmse_pic(yc, G_all, np.concatenate(sm), np.concatenate(sv), sigma2)
            for u in range(K_UE):
                sl = slice(u * N_du, (u + 1) * N_du)
                bh, lpc = bcjr_decode(symbols_to_llr(sh[sl], pv[sl], 16)[inv_perm], n_info, rate_mode="1/2")
                sm[u], sv[u] = llr_to_soft_symbols(0.85 * lpc[perm], 16)
                if u == 0: wf[0] = int(not np.array_equal(bh, bits_u[0]))
                if u == 2: wf[1] = int(not np.array_equal(bh, bits_u[2]))
        return float(np.mean(wf))

    # 1. SingleUser / No-Strong-Interferer Control (rel_pows[1]=rel_pows[3]=0) with EXACT same 1-RF JPTA + CE!
    y_rf_nonf = sum(
        (np.exp(1j * phi_pm[m]) / np.sqrt(M_ANT))
        * np.roll(H_ant_u[0][m] @ x_tot_u[0] + H_ant_u[2][m] @ x_tot_u[2] + noise_ant[m], shift=int(d_pm[m]))
        for m in range(M_ANT)
    )
    H_nonf_0 = nomp_3d_jpta_user(y_rf_nonf, P_obs_u[0], x_pil_u[0], phi_pm, d_pm, theta_ues[0], K_max=4)
    H_nonf_2 = nomp_3d_jpta_user(y_rf_nonf, P_obs_u[2], x_pil_u[2], phi_pm, d_pm, theta_ues[2], K_max=4)
    yc_nonf = y_rf_nonf - (H_nonf_0 @ x_pil_u[0] + H_nonf_2 @ x_pil_u[2])
    G_nonf = np.hstack([
        H_nonf_0 @ (F_H[:, subbands_data[0]] * np.sqrt(4.0 * rel_pows[0])),
        H_nonf_2 @ (F_H[:, subbands_data[2]] * np.sqrt(4.0 * rel_pows[2])),
    ])
    sm2 = [np.zeros(N_du, dtype=complex), np.zeros(N_du, dtype=complex)]
    sv2 = [np.ones(N_du, dtype=float), np.ones(N_du, dtype=float)]
    wf_nonf = [1, 1]
    for r3 in range(4):
        sh2, pv2 = linear_mmse_pic(yc_nonf, G_nonf, np.concatenate(sm2), np.concatenate(sv2), sigma2 * 2.5 + 0.04)
        for idx_w, u in enumerate((0, 2)):
            sl = slice(idx_w * N_du, (idx_w + 1) * N_du)
            bh, lpc = bcjr_decode(symbols_to_llr(sh2[sl], pv2[sl], 16)[inv_perm], n_info, rate_mode="1/2")
            sm2[idx_w], sv2[idx_w] = llr_to_soft_symbols(0.85 * lpc[perm], 16)
            wf_nonf[idx_w] = int(not np.array_equal(bh, bits_u[u]))
    fer_no_nf = float(np.mean(wf_nonf))

    # 2. SUPER-STEELMAN A (Cross-User Pilot+SoftData SIC + 3D-NOMP)
    # 3. SUPER-STEELMAN B (Strong-First Sequential Pass-0 3D-NOMP + BOTH Self-SoftData & Cross-User Pilot+SoftData SIC!)
    H_hat = [nomp_3d_jpta_user(y_rf, P_obs_u[u], x_pil_u[u], phi_pm, d_pm, theta_ues[u], K_max=4) for u in range(K_UE)]

    # Pass-0 Strong-First Pilot SIC: subtract Strong Users 1 & 3 pilot responses before initial Weak User 0 & 2 3D-NOMP!
    y_after_strong_pil = y_rf - (H_hat[1] @ x_pil_u[1] + H_hat[3] @ x_pil_u[3])
    H_hat_sf = [
        nomp_3d_jpta_user(y_after_strong_pil, P_obs_u[0], x_pil_u[0], phi_pm, d_pm, theta_ues[0], K_max=4),
        H_hat[1].copy(),
        nomp_3d_jpta_user(y_after_strong_pil, P_obs_u[2], x_pil_u[2], phi_pm, d_pm, theta_ues[2], K_max=4),
        H_hat[3].copy(),
    ]

    best_super_cross = 1.0
    best_super_selfcross = 1.0
    for mult in (1.0, 2.5, 6.0):
        # Cross-only SIC
        Hc = [h.copy() for h in H_hat]
        sm = [np.zeros(N_du, dtype=complex) for _ in range(K_UE)]
        sv = [np.ones(N_du, dtype=float) for _ in range(K_UE)]
        wf = [1, 1]
        for r3 in range(5):
            yc = y_rf - sum(Hc[u] @ x_pil_u[u] for u in range(K_UE))
            G_all = np.hstack([Hc[u] @ (F_H[:, subbands_data[u]] * np.sqrt(4.0 * rel_pows[u])) for u in range(K_UE)])
            sig_e = sigma2 * mult + (0.08 if r3 == 0 else 0.03)
            sh, pv = linear_mmse_pic(yc, G_all, np.concatenate(sm), np.concatenate(sv), sig_e)
            for u in range(K_UE):
                sl = slice(u * N_du, (u + 1) * N_du)
                bh, lpc = bcjr_decode(symbols_to_llr(sh[sl], pv[sl], 16)[inv_perm], n_info, rate_mode="1/2")
                sm[u], sv[u] = llr_to_soft_symbols(0.85 * lpc[perm], 16)
                if u == 0: wf[0] = int(not np.array_equal(bh, bits_u[0]))
                if u == 2: wf[1] = int(not np.array_equal(bh, bits_u[2]))
            if r3 in (0, 2):
                x_rec = [x_pil_u[u] + (F_H[:, subbands_data[u]] * np.sqrt(4.0 * rel_pows[u])) @ sm[u] for u in range(K_UE)]
                for u in range(K_UE):
                    y_u_clean = y_rf - sum(Hc[v] @ x_rec[v] for v in range(K_UE) if v != u)
                    Hc[u] = nomp_3d_jpta_user(y_u_clean, P_obs_u[u], x_pil_u[u], phi_pm, d_pm, theta_ues[u], K_max=4)
        best_super_cross = min(best_super_cross, float(np.mean(wf)))

        # Strong-First Pass-0 + Self-AND-Cross Data SIC
        Hc2 = [h.copy() for h in H_hat_sf]
        sm = [np.zeros(N_du, dtype=complex) for _ in range(K_UE)]
        sv = [np.ones(N_du, dtype=float) for _ in range(K_UE)]
        wf2 = [1, 1]
        for r3 in range(6):
            yc = y_rf - sum(Hc2[u] @ x_pil_u[u] for u in range(K_UE))
            G_all = np.hstack([Hc2[u] @ (F_H[:, subbands_data[u]] * np.sqrt(4.0 * rel_pows[u])) for u in range(K_UE)])
            sig_e = sigma2 * mult + (0.08 if r3 == 0 else 0.025)
            sh, pv = linear_mmse_pic(yc, G_all, np.concatenate(sm), np.concatenate(sv), sig_e)
            for u in range(K_UE):
                sl = slice(u * N_du, (u + 1) * N_du)
                bh, lpc = bcjr_decode(symbols_to_llr(sh[sl], pv[sl], 16)[inv_perm], n_info, rate_mode="1/2")
                sm[u], sv[u] = llr_to_soft_symbols(0.85 * lpc[perm], 16)
                if u == 0: wf2[0] = int(not np.array_equal(bh, bits_u[0]))
                if u == 2: wf2[1] = int(not np.array_equal(bh, bits_u[2]))
            if r3 in (0, 1, 3):
                xd_hat = [(F_H[:, subbands_data[u]] * np.sqrt(4.0 * rel_pows[u])) @ sm[u] for u in range(K_UE)]
                x_rec = [x_pil_u[u] + xd_hat[u] for u in range(K_UE)]
                # Update strong users 1, 3 first, then weak users 0, 2!
                for u in (1, 3, 0, 2):
                    y_u_clean = y_rf - sum(Hc2[v] @ x_rec[v] for v in range(K_UE) if v != u) - Hc2[u] @ xd_hat[u]
                    Hc2[u] = nomp_3d_jpta_user(y_u_clean, P_obs_u[u], x_pil_u[u], phi_pm, d_pm, theta_ues[u], K_max=4)
        best_super_selfcross = min(best_super_selfcross, float(np.mean(wf2)))

    return {
        "Oracle_SameJPTA": eval_mud_true(),
        "NoStrongNF_SameCE": fer_no_nf,
        "SuperSteel_SIC_3DNOMP": best_super_cross,
        "SuperSteel_SelfCrossSIC_3DNOMP": best_super_selfcross,
    }


def main():
    t0 = time.time()
    out = {"p5b": {}, "p6b": {}}
    with ProcessPoolExecutor(max_workers=12) as ex:
        for snr in (24.0, 28.0):
            rows = list(ex.map(run_p5b_frame, [(75000 + int(snr * 10) + 1000 * f, snr) for f in range(24)]))
            tr = float(np.mean([r["TrueH_Wachowiak"] for r in rows]))
            bs = float(np.mean([r["TDMPilot_AFDM_BlindSteel"] for r in rows]))
            out["p5b"][f"SNR_{snr:.1f}dB"] = {"TrueH_Wachowiak": tr, "TDMPilot_AFDM_BlindSteel": bs}
            print(f"[p5b TDM-Pilot AFDM TWTA IBO=0dB | SNR={snr:.1f}dB] TrueH={tr:.3f} | BlindSteel={bs:.3f}", flush=True)

        for snr in (8.0, 12.0, 16.0):
            rows = list(ex.map(run_p6b_frame, [(76000 + int(snr * 10) + 1000 * f, snr) for f in range(24)]))
            orc = float(np.mean([r["Oracle_SameJPTA"] for r in rows]))
            nonf = float(np.mean([r["NoStrongNF_SameCE"] for r in rows]))
            sup = float(np.mean([r["SuperSteel_SIC_3DNOMP"] for r in rows]))
            supsc = float(np.mean([r["SuperSteel_SelfCrossSIC_3DNOMP"] for r in rows]))
            out["p6b"][f"WeakSNR_{snr:.1f}dB"] = {
                "Oracle_SameJPTA": orc,
                "NoStrongNF_SameCE": nonf,
                "SuperSteel_SIC_3DNOMP": sup,
                "SuperSteel_SelfCrossSIC_3DNOMP": supsc,
            }
            print(
                f"[p6b JPTA 1-RF | WeakSNR={snr:.1f}dB] Oracle={orc:.3f} | NoStrongNF={nonf:.3f} | "
                f"SuperCrossSIC={sup:.3f} | SuperSelfCrossSIC={supsc:.3f}",
                flush=True,
            )

    out["elapsed_sec"] = time.time() - t0
    with open("p5b_p6b_audit.json", "w") as f:
        json.dump(out, f, indent=2)
    print(f"Done in {out['elapsed_sec']:.1f}s")


if __name__ == "__main__":
    main()
