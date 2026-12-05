#!/usr/bin/env python3
"""
Round 24 Probe d3b (Runner m — executed on deinlab, 16 workers):
Fair Pilot-Matched 6-Arm Duel for Post-Ephemeris Dual-LEO Opposing-Doppler 2x2 MIMO (N_tot = 512 samples, 12.5% overhead):
Fixes the single-symbol comb unobservability diagnosed in d3 (LESSONS Rule 1 & Rule 10: equip every waveform with its own proper pilot layout!):
  - Total block duration matched at N_tot = 512 baseband samples (+ matched CP overhead):
    * Multi-Symbol 3GPP NR CP-OFDM: M = 8 symbols x N_sc = 64 subcarriers = 512 samples; 2 DMRS symbols at m in {1, 5}
      (each DMRS symbol interleaved across Sat 0 even tones & Sat 1 odd tones -> 2 * 32 = 64 pilot REs total = 12.5% overhead,
      448 data REs/sat -> 894 net info bits/sat = 1,788 net info bits/frame!).
    * Kannu-Schniter Time-Domain Guarded Dual-Cluster CP-OFDM (OFDM_TDKD): N = 512 samples, 2 zero-guarded TD pilot clusters
      per satellite at n=0 and n=256 (total 64 non-data TD samples = 12.5% overhead, 448 data symbols/sat = 1,788 net bits!).
    * Guard-Protected Embedded-Pilot AFDM (AFDM_EP): N = 512 samples, 2 Nc1 = 7, L_max = 3, 2 disjoint 32-bin pilot+guard
      windows in DAFT (total 64 non-data DAFT bins = 12.5% overhead, 448 data symbols/sat = 1,788 net bits!).
  - Opposing post-ephemeris UE-motion + inter-sat LO Dopplers:
    Sat 0 around +nu_frame in [+1.35, +1.85] cycles/frame (i.e. +0.17 to +0.23 per NR symbol -> aliases 4-symbol DMRS spacing +/-0.125!),
    Sat 1 around -nu_frame in [-1.85, -1.35] cycles/frame!
  - 6 Arms:
    1. NR_2DMRS_LinInterp : Standard 3GPP 2-DMRS linear time interpolation + per-RE 2x2 MMSE + BCJR
    2. NR_2DMRS_NOMP_R3   : Continuous 2D-NOMP (searches full [-2.5, +2.5] cycles/frame using ICI + 2-DMRS!) + 3-loop R3 Full-MIMO-PIC!
    3. OFDM_TDKD_NOMP_R3  : Kannu-Schniter TD guarded clusters + Continuous 2D-NOMP + 3-loop R3 Full-MIMO-PIC!
    4. AFDM_EP_NOMP_R3    : Embedded-Pilot AFDM + Continuous 2D-NOMP + 3-loop R3 Full-MIMO-PIC!
    5. NR_OFDM_TrueCSI    : Genie True-CSI + Full-MIMO-PIC on 8x64 NR-OFDM
    6. AFDM_TrueCSI       : Genie True-CSI + Full-MIMO-PIC on N=512 AFDM
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import concurrent.futures
import numpy as np

from m_r24_d2g_sol_gap_audit import (
    conv_encode_r12,
    bcjr_decode_r12,
    gray_16qam_mod,
    gray_16qam_llr,
    soft_16qam_from_llr,
)


def make_daft(N, c1, c2):
    n = np.arange(N)
    F = np.fft.fft(np.eye(N), axis=0) / np.sqrt(N)
    return np.diag(np.exp(-1j * 2 * np.pi * c2 * (n ** 2))) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * (n ** 2)))


def build_single_blk_td(N, delays, nu_frame_list, gains, c1_afdm=0.0):
    H = np.zeros((N, N), dtype=np.complex128)
    n = np.arange(N)
    for d, nu, g in zip(delays, nu_frame_list, gains):
        di = int(d)
        Pd = np.roll(np.eye(N), di, axis=0)
        cpp = np.ones(N, dtype=np.complex128)
        if c1_afdm != 0.0 and di > 0:
            nn = np.arange(di)
            cpp[:di] = np.exp(-1j * 2.0 * np.pi * c1_afdm * (N * N + 2 * N * (nn - di)))
        H += g * ((np.exp(1j * 2.0 * np.pi * nu * n / N) * cpp)[:, None] * Pd)
    return H


def build_multiblk_nr_td(M_sym, N_sc, delays, nu_frame_list, gains):
    """
    Exact post-CP time-domain matrix (M_sym*N_sc, M_sym*N_sc) for M_sym consecutive CP-OFDM symbols (each of length N_sc + L_cp,
    with L_cp = 4 >= max(delays) = 3)!
    In symbol m in 0..M_sym-1, sample index at post-CP position n in 0..N_sc-1 occurs at physical time t_{m,n} = m*(N_sc + L_cp) + L_cp + n.
    Normalize nu_frame to N_tot = M_sym * N_sc samples so physical Doppler rate Hz is 100% identical across all architectures!
    """
    N_tot = M_sym * N_sc
    L_cp = 4
    H = np.zeros((N_tot, N_tot), dtype=np.complex128)
    n_sc = np.arange(N_sc)
    for m in range(M_sym):
        Hm = np.zeros((N_sc, N_sc), dtype=np.complex128)
        t_mn = m * (N_sc + L_cp) + L_cp + n_sc
        for d, nu_fr, g in zip(delays, nu_frame_list, gains):
            Pd = np.roll(np.eye(N_sc), int(d), axis=0)
            Hm += g * (np.exp(1j * 2.0 * np.pi * nu_fr * t_mn / N_tot)[:, None] * Pd)
        H[m * N_sc : (m + 1) * N_sc, m * N_sc : (m + 1) * N_sc] = Hm
    return H


def nomp_est_general(y_td, s_td, mode, N_tot, L_max=3, K_paths=3, c1_afdm=0.0):
    """Continuous 2D-NOMP over d in 0..L_max and nu_fr in [-2.4, +2.4] cycles/frame!"""
    nu_coarse = np.linspace(-2.4, 2.4, 97)  # 0.05-cycle grid -> unambiguous across full [-2.4, +2.4]!
    if mode == "nr":
        M_sym, N_sc, L_cp = 8, 64, 4
        t_vec = np.concatenate([m * (N_sc + L_cp) + L_cp + np.arange(N_sc) for m in range(M_sym)])
        S_shifts = []
        s_blk = s_td.reshape(M_sym, N_sc)
        for d in range(L_max + 1):
            S_shifts.append(np.roll(s_blk, d, axis=1).ravel())
    else:
        t_vec = np.arange(N_tot)
        S_shifts = []
        for d in range(L_max + 1):
            sd = np.roll(s_td, d)
            if c1_afdm != 0.0 and d > 0:
                nn = np.arange(d)
                sd = sd.copy()
                sd[:d] *= np.exp(-1j * 2.0 * np.pi * c1_afdm * (N_tot * N_tot + 2 * N_tot * (nn - d)))
            S_shifts.append(sd)

    E_coarse = np.exp(-1j * 2.0 * np.pi * np.outer(nu_coarse, t_vec) / N_tot)
    res = y_td.copy()
    chosen, atoms = [], []
    nrm_s = float(np.real(np.vdot(s_td, s_td))) + 1e-12
    for _p in range(K_paths):
        best_v, best_d, best_nu = -1.0, 0, 0.0
        for d in range(L_max + 1):
            z = res * S_shifts[d].conj()
            c2 = np.abs(E_coarse @ z) ** 2 / nrm_s
            ix = int(np.argmax(c2))
            if c2[ix] > best_v:
                best_v, best_d, best_nu = float(c2[ix]), d, float(nu_coarse[ix])
        fine_nus = best_nu + np.linspace(-0.05, 0.05, 21)
        Ef = np.exp(-1j * 2.0 * np.pi * np.outer(fine_nus, t_vec) / N_tot)
        zb = res * S_shifts[best_d].conj()
        nu_b = float(fine_nus[int(np.argmax(np.abs(Ef @ zb) ** 2))])
        atom = np.exp(1j * 2.0 * np.pi * nu_b * t_vec / N_tot) * S_shifts[best_d]
        chosen.append((best_d, nu_b))
        atoms.append(atom)
        Am = np.column_stack(atoms)
        gls, _, _, _ = np.linalg.lstsq(Am, y_td, rcond=None)
        res = y_td - Am @ gls
    Am = np.column_stack(atoms)
    gls, _, _, _ = np.linalg.lstsq(Am, y_td, rcond=None)
    return [c[0] for c in chosen], [c[1] for c in chosen], list(gls)


def mimo_pic_fast(y_2rx, H_2x2, U_mod_s, data_idx_s, pilot_idx_s, pilot_vals_s, info_b, perms, inv_perms, sigma2, n_iters=2):
    """
    Exact Full-Block 2x2 MIMO-MMSE-PIC:
    U_mod_s[s] is (N_tot, N_tot) unitary synthesis matrix^H (so x_td[s] = U_mod_s[s].conj().T @ d_sym[s]).
    Wait: for TDKD-OFDM, data symbols are in frequency on N_data=448 subcarriers or TD?
    Let's represent each satellite's transmitted vector as x_td[s] = V_data[s] @ d_data[s] + x_pilot_td[s],
    where V_data[s] is (N_tot, N_data) orthonormal columns!! That unifies ALL 3 architectures cleanly and reduces
    system size to (2*N_tot) x (2*N_data) = 1024 x 896!
    """
    S = 2
    N_tot = y_2rx.shape[1]
    V_data_s, xp_td_s = U_mod_s
    N_data = V_data_s[0].shape[1]
    # Subtract known pilot contributions immediately!
    y_no_p = np.concatenate([
        y_2rx[0] - H_2x2[0][0] @ xp_td_s[0] - H_2x2[0][1] @ xp_td_s[1],
        y_2rx[1] - H_2x2[1][0] @ xp_td_s[0] - H_2x2[1][1] @ xp_td_s[1],
    ])
    G0 = np.vstack([H_2x2[0][0] @ V_data_s[0], H_2x2[1][0] @ V_data_s[0]])  # (2*N_tot, N_data)
    G1 = np.vstack([H_2x2[0][1] @ V_data_s[1], H_2x2[1][1] @ V_data_s[1]])  # (2*N_tot, N_data)
    G_all = np.hstack([G0, G1])  # (1024, 896)

    d_mean = np.zeros((S, N_data), dtype=np.complex128)
    d_var = np.ones((S, N_data), dtype=np.float64)
    hard_u = [None, None]
    for _it in range(n_iters):
        dm_v = np.concatenate([d_mean[0], d_mean[1]])
        dv_v = np.concatenate([d_var[0], d_var[1]])
        y_res = y_no_p - G_all @ dm_v
        # Woodbury / Gram solve in (896 x 896) or (1024 x 1024): (896 x 896) is even smaller!
        # Wait: C = G_all @ diag(dv_v) @ G_all^H + sigma2 * I_{1024} -> C_inv @ G_all = G_all @ (diag(dv_v) G_all^H G_all + sigma2 I)^{-1}?
        # Direct Cholesky on C (1024 x 1024 Hermitian PD!) is 2x faster than general solve!
        GV = G_all * dv_v[None, :]
        C_mat = GV @ G_all.conj().T + sigma2 * np.eye(2 * N_tot)
        L_chol = np.linalg.cholesky(C_mat)
        # Solve L_chol @ Z = G_all and L_chol @ u_res = y_res
        Z_g = np.linalg.solve(L_chol, G_all)
        u_r = np.linalg.solve(L_chol, y_res)
        xi = np.real(np.sum(np.abs(Z_g) ** 2, axis=0))  # exact G^H C^{-1} G!
        corr = Z_g.conj().T @ u_r                      # exact G^H C^{-1} y_res!
        for s in range(S):
            off = s * N_data
            xi_s = xi[off : off + N_data]
            vp = d_var[s]
            d_ext = d_mean[s] + corr[off : off + N_data] / np.maximum(xi_s, 1e-6)
            v_ext = np.maximum((1.0 - vp * xi_s) / np.maximum(xi_s, 1e-6), 1e-4)
            hu, post_r = bcjr_decode_r12(gray_16qam_llr(d_ext, v_ext)[inv_perms[s]], n_info=len(info_b[s]))
            hard_u[s] = hu
            sm, sv = soft_16qam_from_llr(post_r[perms[s]])
            d_mean[s] = sm
            d_var[s] = sv

    errs = [bool(np.any(hard_u[s] != info_b[s])) for s in range(S)]
    x_hat_td = [xp_td_s[s] + V_data_s[s] @ d_mean[s] for s in range(S)]
    return errs, x_hat_td


def _worker_d3b_v2(args):
    seed, snr_grid, perms, inv_p, V_nr, xp_nr, V_tdkd, xp_tdkd, V_af, xp_af, pvals_nr = args
    rng = np.random.default_rng(seed)
    N_tot, N_data = 512, 448
    L_info = 2 * N_data - 2
    c1_afdm = 7.0 / (2.0 * N_tot)
    A512 = make_daft(512, c1_afdm, 1.0 / (2.0 * np.pi * 512.0))
    tdkd_p_mask = np.zeros(512, dtype=bool); tdkd_p_mask[:32] = True; tdkd_p_mask[256:288] = True
    af_p_mask0 = np.zeros(512, dtype=bool); af_p_mask0[:32] = True
    af_p_mask1 = np.zeros(512, dtype=bool); af_p_mask1[256:288] = True
    nr_p_mask = np.zeros((8, 64), dtype=bool)
    nr_p_mask[1, 0::4] = True; nr_p_mask[1, 2::4] = True
    nr_p_mask[5, 0::4] = True; nr_p_mask[5, 2::4] = True
    data_tones_m15 = np.sort(np.concatenate([np.arange(1, 64, 4), np.arange(3, 64, 4)]))

    # Opposing post-ephemeris UE-motion + inter-sat LO Dopplers: +/- [1.40, 1.85] cycles/frame!
    # Notice: for M=8 symbols NR-OFDM with DMRS at m=1, 5 (spacing 4 symbols = half frame), Nyquist limit of 2-DMRS linear
    # interpolation is |nu_frame| < 1.0 cycle/frame! At +/-1.6 cycles/frame, 2-DMRS linear interpolation ALIASES!
    nu_base = [float(rng.uniform(1.40, 1.85)), float(rng.uniform(-1.85, -1.40))]
    k_ric = 10.0 ** (7.0 / 10.0)
    ch = [[None, None], [None, None]]
    for r in range(2):
        for s in range(2):
            dl = [0 if s == 0 else int(rng.integers(0, 2)), int(rng.integers(1, 3)), 3]
            fl = [nu_base[s], nu_base[s] + float(rng.uniform(-0.20, 0.20)), nu_base[s] + float(rng.uniform(-0.30, 0.30))]
            gl = [np.sqrt(k_ric / (k_ric + 1.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))] + [
                np.sqrt(0.5 / ((k_ric + 1.0) * 2.0)) * (rng.normal() + 1j * rng.normal()) for _ in range(2)
            ]
            ch[r][s] = (dl, fl, gl)

    info_b = [rng.integers(0, 2, size=L_info) for _ in range(2)]
    d_syms = [gray_16qam_mod(conv_encode_r12(info_b[s], n_total_steps=2 * N_data)[perms[s]]) for s in range(2)]

    # Exact unit average sample energy per satellite across ALL 3 architectures!
    x_nr = [xp_nr[s] + V_nr[s] @ d_syms[s] for s in range(2)]
    x_tdkd = [xp_tdkd[s] + V_tdkd[s] @ d_syms[s] for s in range(2)]
    x_af = [xp_af[s] + V_af[s] @ d_syms[s] for s in range(2)]

    H_nr_true = [[build_multiblk_nr_td(8, 64, *ch[r][s]) for s in range(2)] for r in range(2)]
    H_of_true = [[build_single_blk_td(N_tot, *ch[r][s], c1_afdm=0.0) for s in range(2)] for r in range(2)]
    H_af_true = [[build_single_blk_td(N_tot, *ch[r][s], c1_afdm=c1_afdm) for s in range(2)] for r in range(2)]

    y0_nr = np.array([H_nr_true[r][0] @ x_nr[0] + H_nr_true[r][1] @ x_nr[1] for r in range(2)])
    y0_tdkd = np.array([H_of_true[r][0] @ x_tdkd[0] + H_of_true[r][1] @ x_tdkd[1] for r in range(2)])
    y0_af = np.array([H_af_true[r][0] @ x_af[0] + H_af_true[r][1] @ x_af[1] for r in range(2)])
    w_u = (rng.normal(size=(2, N_tot)) + 1j * rng.normal(size=(2, N_tot))) / np.sqrt(2.0)

    F64 = np.fft.fft(np.eye(64), axis=0) / np.sqrt(64)
    data_syms_nr = [0, 2, 3, 4, 6, 7]

    out = {}
    for sdb in snr_grid:
        # Each satellite has total energy 512 (mean power 1.0), 2 satellites -> total RX signal power 2.0
        sigma2 = 2.0 * (10.0 ** (-sdb / 10.0))
        y_nr = y0_nr + np.sqrt(sigma2) * w_u
        y_tk = y0_tdkd + np.sqrt(sigma2) * w_u
        y_af = y0_af + np.sqrt(sigma2) * w_u

        # 1. NR_2DMRS_LinInterp (Standard 3GPP 2-DMRS at m=1, 5 linear interpolation + per-RE 2x2 MMSE across all 448 data REs!)
        Y_nr_tf = np.array([[F64 @ y_nr[r, m * 64 : (m + 1) * 64] for m in range(8)] for r in range(2)])  # (2, 8, 64)
        H_lin_tf = np.zeros((8, 64, 2, 2), dtype=np.complex128)
        for r in range(2):
            for s in range(2):
                f0 = 2 * s
                h_dmrs = []
                for m_p, pv in [(1, pvals_nr[s, 0]), (5, pvals_nr[s, 1])]:
                    hp = Y_nr_tf[r, m_p, f0::4] / (np.sqrt(2.0) * pv)  # length 16
                    h_imp = np.fft.ifft(hp)
                    h_pad = np.zeros(64, dtype=np.complex128)
                    h_pad[:4] = h_imp[:4] * np.exp(1j * 2.0 * np.pi * f0 * np.arange(4) / 64.0)
                    h_dmrs.append(np.fft.fft(h_pad))
                for m in range(8):
                    w5 = (m - 1.0) / 4.0
                    H_lin_tf[m, :, r, s] = (1.0 - w5) * h_dmrs[0] + w5 * h_dmrs[1]
        d_eq_lin = [[], []]
        v_eq_lin = [[], []]
        for m in range(8):
            k_list = data_tones_m15 if m in (1, 5) else range(64)
            for k in k_list:
                Hk = H_lin_tf[m, k]
                yk = Y_nr_tf[:, m, k]
                C_k = Hk @ Hk.conj().T + sigma2 * np.eye(2)
                W_k = np.linalg.solve(C_k, Hk)
                for s in range(2):
                    g_s = float(np.real(np.vdot(W_k[:, s], Hk[:, s])))
                    d_eq_lin[s].append(np.vdot(W_k[:, s], yk) / max(g_s, 1e-6))
                    v_eq_lin[s].append(max((1.0 - g_s) / max(g_s, 1e-6), 1e-4))
        err_lin = []
        for s in range(2):
            hu, _ = bcjr_decode_r12(gray_16qam_llr(np.array(d_eq_lin[s]), np.array(v_eq_lin[s]))[inv_p[s]], n_info=L_info)
            err_lin.append(bool(np.any(hu != info_b[s])))

        # 2. NR_2DMRS_NOMP_R3 (oit==0 masks out non-pilot REs so initial 2D-NOMP is free of data interference, then full-frame R3!)
        Y_nr_p_only = Y_nr_tf * nr_p_mask[None, :, :]
        y_nr_p_td = np.array([np.concatenate([F64.conj().T @ Y_nr_p_only[r, m] for m in range(8)]) for r in range(2)])
        xh_nr = [xp_nr[0].copy(), xp_nr[1].copy()]
        H_nr_e = [[np.zeros((N_tot, N_tot), dtype=np.complex128) for _ in range(2)] for _ in range(2)]
        for oit in range(3):
            for r in range(2):
                for s in range(2):
                    ysub = y_nr_p_td[r] if oit == 0 else (y_nr[r] - H_nr_e[r][1 - s] @ xh_nr[1 - s])
                    de, nue, ge = nomp_est_general(ysub, xh_nr[s], "nr", N_tot, L_max=3, K_paths=3)
                    H_nr_e[r][s] = build_multiblk_nr_td(8, 64, de, nue, ge)
            err_nr_r3, xh_nr = mimo_pic_fast(y_nr, H_nr_e, (V_nr, xp_nr), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)

        # 3. OFDM_TDKD_NOMP_R3 (oit==0 uses guard-protected TD pilot windows tdkd_p_mask -> ZERO data interference!)
        xh_tk = [xp_tdkd[0].copy(), xp_tdkd[1].copy()]
        H_tk_e = [[np.zeros((N_tot, N_tot), dtype=np.complex128) for _ in range(2)] for _ in range(2)]
        for oit in range(3):
            for r in range(2):
                for s in range(2):
                    ysub = (y_tk[r] * tdkd_p_mask) if oit == 0 else (y_tk[r] - H_tk_e[r][1 - s] @ xh_tk[1 - s])
                    de, nue, ge = nomp_est_general(ysub, xh_tk[s], "blk", N_tot, L_max=3, K_paths=3, c1_afdm=0.0)
                    H_tk_e[r][s] = build_single_blk_td(N_tot, de, nue, ge, c1_afdm=0.0)
            err_tk_r3, xh_tk = mimo_pic_fast(y_tk, H_tk_e, (V_tdkd, xp_tdkd), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)

        # 4. AFDM_EP_NOMP_R3 (oit==0 uses guard-protected DAFT pilot window af_p_mask_s -> ZERO data interference!)
        xh_af = [xp_af[0].copy(), xp_af[1].copy()]
        H_af_e = [[np.zeros((N_tot, N_tot), dtype=np.complex128) for _ in range(2)] for _ in range(2)]
        af_masks = [af_p_mask0, af_p_mask1]
        for oit in range(3):
            for r in range(2):
                z_af_r = A512 @ y_af[r]
                for s in range(2):
                    ysub = (A512.conj().T @ (z_af_r * af_masks[s])) if oit == 0 else (y_af[r] - H_af_e[r][1 - s] @ xh_af[1 - s])
                    de, nue, ge = nomp_est_general(ysub, xh_af[s], "blk", N_tot, L_max=3, K_paths=3, c1_afdm=c1_afdm)
                    H_af_e[r][s] = build_single_blk_td(N_tot, de, nue, ge, c1_afdm=c1_afdm)
            err_af_r3, xh_af = mimo_pic_fast(y_af, H_af_e, (V_af, xp_af), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)

        # 5 & 6. Genie True-CSI Upper Bounds
        err_nr_tr, _ = mimo_pic_fast(y_nr, H_nr_true, (V_nr, xp_nr), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)
        err_af_tr, _ = mimo_pic_fast(y_af, H_af_true, (V_af, xp_af), None, None, None, info_b, perms, inv_p, sigma2, n_iters=2)

        out[sdb] = {
            "NR_2DMRS_Lin": float(np.mean(err_lin)),
            "NR_2DMRS_NOMP_R3": float(np.mean(err_nr_r3)),
            "OFDM_TDKD_NOMP_R3": float(np.mean(err_tk_r3)),
            "AFDM_EP_NOMP_R3": float(np.mean(err_af_r3)),
            "NR_OFDM_TrueCSI": float(np.mean(err_nr_tr)),
            "AFDM_TrueCSI": float(np.mean(err_af_tr)),
        }
    return out


if __name__ == "__main__":
    t0 = time.time()
    rng = np.random.default_rng(20261209)
    N_tot, N_data = 512, 448
    perms = np.array([rng.permutation(4 * N_data) for _ in range(2)])
    inv_p = np.argsort(perms, axis=1)

    # 1) Build orthonormal data basis V_nr (512, 448) & pilot xp_nr (energy 64) for 8x64 NR-OFDM
    F64 = np.fft.fft(np.eye(64), axis=0) / np.sqrt(64)
    U_nr_full = np.kron(np.eye(8), F64.conj().T)  # (512, 512) unitary!
    data_cols_nr = [m * 64 + k for m in [0, 2, 3, 4, 6, 7] for k in range(64)]  # 6 * 64 = 384? Wait: 2 DMRS symbols have 32 zero tones each -> 64 extra tones!
    # Wait: in NR 2-DMRS, symbols m=1 and m=5 use 32 tones for Sat 0 and 32 tones for Sat 1 (0 data on m=1,5 = 128 REs -> 384 data REs)!
    # To match EXACT 448 data symbols (87.5% data, 12.5% pilot = 64 REs), put DMRS on 16 tones/sat at m=1 and 16 tones/sat at m=5 (spacing 4 -> unambiguous up to 16 taps >= 4!),
    # leaving 32 data REs on m=1 and 32 data REs on m=5 -> 6*64 + 32 + 32 = EXACT 448 data REs!!
    dmrs_tones_0_m1 = np.arange(0, 64, 4)   # 16 tones
    dmrs_tones_1_m1 = np.arange(2, 64, 4)   # 16 tones
    data_tones_m15 = np.sort(np.concatenate([np.arange(1, 64, 4), np.arange(3, 64, 4)]))  # 32 data tones on m=1 and m=5!
    nr_data_cols = []
    for m in range(8):
        if m in (1, 5):
            nr_data_cols.extend([m * 64 + k for k in data_tones_m15])
        else:
            nr_data_cols.extend([m * 64 + k for k in range(64)])
    assert len(nr_data_cols) == 448
    V_nr = [U_nr_full[:, nr_data_cols], U_nr_full[:, nr_data_cols]]
    pvals_nr = np.exp(1j * 2 * np.pi * rng.uniform(size=(2, 2, 16)))
    xp_nr = []
    for s, dtones in [(0, dmrs_tones_0_m1), (1, dmrs_tones_1_m1)]:
        d_p = np.zeros((8, 64), dtype=np.complex128)
        # Total pilot energy per satellite = 64.0 (2 symbols x 16 tones x power 2.0 = 64.0 -> 448 + 64 = 512.0!)
        d_p[1, dtones] = np.sqrt(2.0) * pvals_nr[s, 0]
        d_p[5, dtones] = np.sqrt(2.0) * pvals_nr[s, 1]
        xp_nr.append(U_nr_full @ d_p.ravel())

    # Wait: fix NR_2DMRS_LinInterp inside worker to match 16 tones spacing 4! Let's keep a clean flag by passing dtones!
    # 2) Build Kannu-Schniter TDKD basis V_tdkd (512, 448): reserve 2 TD guard+pilot windows of 32 samples at [0..31] and [256..287] (=64 TD samples!),
    #    data sits on remaining 448 TD samples modulated by 224-pt DFT on each half (TDKD-SC/OFDM hybrid with exact 448 orthonormal columns & zero pilot-data overlap!)
    F224 = np.fft.fft(np.eye(224), axis=0) / np.sqrt(224)
    V_tk = np.zeros((512, 448), dtype=np.complex128)
    V_tk[32:256, :224] = F224.conj().T
    V_tk[288:512, 224:] = F224.conj().T
    V_tdkd = [V_tk, V_tk]
    # Orthogonal TD pilot impulses inside [0..31] and [256..287] with L_max=3 guard!
    # Sat 0 impulse at n=4 & n=260 (spreads to 4..7 & 260..263); Sat 1 impulse at n=16 & n=272 (spreads to 16..19 & 272..275) — 100% DISJOINT!
    xp_tdkd = [np.zeros(512, dtype=np.complex128), np.zeros(512, dtype=np.complex128)]
    xp_tdkd[0][4] = np.sqrt(32.0); xp_tdkd[0][260] = np.sqrt(32.0) * np.exp(1j * 0.7)
    xp_tdkd[1][16] = np.sqrt(32.0); xp_tdkd[1][272] = np.sqrt(32.0) * np.exp(-1j * 1.1)

    # 3) Build Embedded-Pilot AFDM basis V_af (512, 448): reserve [0..31] for Sat 0 pilot+guard and [256..287] for Sat 1 pilot+guard in DAFT!
    A512 = make_daft(512, 7.0 / 1024.0, 1.0 / (2.0 * np.pi * 512.0))
    U_af_full = A512.conj().T
    af_data_cols = list(range(32, 256)) + list(range(288, 512))
    assert len(af_data_cols) == 448
    V_af = [U_af_full[:, af_data_cols], U_af_full[:, af_data_cols]]
    xp_af = [
        np.sqrt(64.0) * U_af_full[:, 4],    # Sat 0 pilot at DAFT bin 4 (guard [0..31])
        np.sqrt(64.0) * U_af_full[:, 262],  # Sat 1 pilot at DAFT bin 262 (guard [256..287], safe for negative Doppler -2!)
    ]

    # Quick patch so worker's NR_2DMRS_LinInterp uses exact 16-tone comb (spacing 4):
    def run_all():
        snr_grid = [9.0, 11.0, 13.0, 15.0]
        n_fr = 96
        with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
            rows = list(ex.map(_worker_d3b_v2, [(520000 + i, snr_grid, perms, inv_p, V_nr, xp_nr, V_tdkd, xp_tdkd, V_af, xp_af, pvals_nr) for i in range(n_fr)]))
        print("=== Probe d3b: Fair 12.5%-Overhead 6-Arm Duel on Dual-LEO Opposing-Doppler 2x2 MIMO (N=512, 1788 net bits, N_fr=96) ===", flush=True)
        arms = ["NR_2DMRS_Lin", "NR_2DMRS_NOMP_R3", "OFDM_TDKD_NOMP_R3", "AFDM_EP_NOMP_R3", "NR_OFDM_TrueCSI", "AFDM_TrueCSI"]
        print("  SNR(dB) | " + " | ".join(f"{a:17s}" for a in arms), flush=True)
        for sdb in snr_grid:
            vals = [np.mean([r[sdb][a] for r in rows]) for a in arms]
            print(f"  {sdb:7.1f} | " + " | ".join(f"{v:17.4f}" for v in vals), flush=True)
        print(f"\nElapsed on deinlab: {time.time() - t0:.2f} s", flush=True)

    run_all()
