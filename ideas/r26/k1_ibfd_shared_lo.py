#!/usr/bin/env python3
"""Round 26 Class-A Teardown K1 (`runner-k`):
In-Band Full-Duplex (IBFD) Shared-LO Uplink under Multi-Delay Environmental Clutter.

Follows `ideas/r26/criterion.md` v2 (2026-12-06 09:52) verbatim:
  - Anchors (R2 opened & verified):
      * A. Sahai, G. Patel, C. Dick & A. Sabharwal, IEEE TVT, vol. 62, no. 9, 2013 (`arXiv:1212.5462`)
      * V. Syrjälä, M. Valkama, L. Anttila, T. Riihonen & D. Korpi, IEEE TWC, vol. 13, no. 6, 2014 (`arXiv:1401.3521`, Eq. 14: `4 * pi * f_3dB * |tau|`)
      * 3GPP TS 38.214 §6.2.3.1 Tables 6.2.3.1-1 & 6.2.3.1-2 densest UL CP-OFDM PT-RS (`L_PT-RS = 1`, `K_PT-RS = 2`, 1 RE per 2 RBs every symbol)
  - Primary setting (`主工况`):
      * CP-OFDM, `N = 256`, `df = 60 kHz` (`fs = 15.36 MHz`, `Ts = 65.104 ns`), `Ncp = 20`, `M = 12` symbols (2 DMRS + 10 data symbols), `M_R = 4` RX antennas.
      * Shared free-running BS LO `f_3dB = 15 kHz` (`sigma_xi^2(tau) = 4 * pi * f_3dB * |tau|`).
      * Static per-frame multipath clutter: `Q_c = 5` taps across `[2.0 .. 15.0]` samples (longest tap differential RMS phase ~ 23.8 deg in [22, 25] deg), unknown complex spatial gains, carrying BS's known continuous DL waveform, `CNR = +40 dB` above thermal noise.
      * UL 16-QAM, Rate-1/2 QC-LDPC, densest TS 38.214 PT-RS (`L_PT-RS = 1, K_PT-RS = 2`, 10 PT-RS tones/symbol across 240 active subcarriers), SNR grid `9..23 dB` step `2 dB` (covers both `U`/`C` `FER=0.1` crossing and exact `13..23 dB` step-2 dB floor window).
      * Scope readouts (`范围读数`): `CNR = +30 dB` and `AFDM` waveform.
  - Strictly NO `h05` state-space multi-lag banded GN solver in `U` or `S` (`criterion.md` v2 line 71).
  - Arms:
      * `U`: Gifted true BS LO phase trajectory `phi_bs` (all else — DMRS/PT-RS, UL CE, clutter LS — identical to `S`).
      * `S`: R1-selected best on disjoint `tune` seeds across:
             (S1) Multi-tap LS clutter cancellation + SMI-IRC + slow-time DPSS + PT-RS + >=4 R3 soft LDPC rounds;
             (S2) Single common-phase Wiener / DCT-BEM tracking + PT-RS + >=4 R3 rounds;
             (S3) Dominant single-tap differential phase tracking (Keskin 2023) + PT-RS + >=4 R3 rounds;
             (S4) Independent per-tap differential phase tracking + slope-aligned power fusion + PT-RS + >=4 R3 rounds;
             (Also logs X7 cross-domain `S5_RedCal_AngSync` separately for diagnostic completeness.)
      * `C`: `f_3dB = 0`, `CNR = +40 dB` unchanged, running the exact same `S` (plus `U_clean` sanity check).
      * `D`: `S` on impaired testbed with R3 soft feedback replaced by true UL data symbols.
"""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import math
import time
from typing import Dict, List, Optional, Sequence, Tuple
import numpy as np
from scipy.linalg import solveh_banded, solve_triangular

from class_a_teardown_bench import (
    CONST_16QAM,
    add_cpp,
    apply_slowtime_dpss_projection,
    cpp_lag_factor,
    generate_oscillator_phase,
    make_daft,
    save_r26_json,
    shift_4x_cubic,
    soft_demap_qam,
    steelman_domtap_isaa,
    steelman_indep_multitap,
    steelman_joint_bem_pa,
    steelman_redundant_cal_angsync,
    tune_r1_grid_auto_expand,
    tx_dac_rrc,
    rx_adc_lpf_decim,
    ula_steering,
)
from r26_common_lp import SlotQCLDPCCodec, evaluate_criterion_v2, score_slot_fer


def build_k1_numerology(waveform: str = "OFDM", N: int = 256, Ncp: int = 20, M: int = 12):
    if waveform == "OFDM":
        c1, c2 = 0.0, 0.0
    elif waveform == "AFDM":
        c1 = 5.0 / (2.0 * N)
        c2 = 1.0 / (2.0 * N * math.pi)
    else:
        raise ValueError(f"Unknown waveform={waveform}")

    A_mod = make_daft(N, c1, c2)
    AH_mod = A_mod.conj().T

    # 20 RBs = 240 active bins (bins 8..247) for OFDM; for AFDM, full 256 bins with guarded pilot in DMRS symbols
    active_bins = np.arange(8, 248, dtype=int) if waveform == "OFDM" else np.arange(0, N, dtype=int)
    dmrs_syms = [0, 6]
    data_syms = [m for m in range(M) if m not in dmrs_syms]
    # TS 38.214 §6.2.3.1 densest PT-RS: L_PT-RS = 1 (every data symbol), K_PT-RS = 2 (every 24 subcarriers -> 10 tones)
    ptrs_bins = active_bins[12::24]  # 10 equi-spaced PT-RS tones across the 240 active bins
    ptrs_set = set(int(b) for b in ptrs_bins)
    payload_bins = np.array([int(b) for b in active_bins if int(b) not in ptrs_set], dtype=int)

    ul_lags = np.arange(0, 5)  # 5-tap multipath UL channel
    n_loc = np.arange(N)

    rng_p = np.random.default_rng(202601)
    X_tmpl = np.zeros((N, M), dtype=np.complex128)
    for m in dmrs_syms:
        if waveform == "OFDM":
            X_tmpl[active_bins, m] = np.exp(1j * rng_p.uniform(0.0, 2.0 * math.pi, size=len(active_bins)))
        else:
            # Guarded chirp-domain impulse pilot in DMRS symbols for AFDM
            X_tmpl[0, m] = math.sqrt(len(active_bins)) * np.exp(1j * float(rng_p.uniform(0.0, 2.0 * math.pi)))
    for m in data_syms:
        X_tmpl[ptrs_bins, m] = np.exp(1j * rng_p.uniform(0.0, 2.0 * math.pi, size=len(ptrs_bins)))

    # Precompute DMRS channel-estimation basis and payload equalization matrices
    B_dmrs = {}
    for m in dmrs_syms:
        sp = AH_mod @ X_tmpl[:, m]
        B_dmrs[m] = np.column_stack([
            A_mod @ (sp[(n_loc - int(lp)) % N] * cpp_lag_factor(n_loc, int(lp), N, c1))
            for lp in ul_lags
        ])

    B_ptrs = {}
    for m in data_syms:
        sp = AH_mod @ X_tmpl[:, m]
        B_ptrs[m] = np.column_stack([
            A_mod @ (sp[(n_loc - int(lp)) % N] * cpp_lag_factor(n_loc, int(lp), N, c1))
            for lp in ul_lags
        ])

    codec = SlotQCLDPCCodec(len(payload_bins) * len(data_syms), seed=202611)
    return {
        "waveform": waveform,
        "N": N,
        "Ncp": Ncp,
        "Nsym": N + Ncp,
        "M": M,
        "c1": c1,
        "A_mod": A_mod,
        "AH_mod": AH_mod,
        "active_bins": active_bins,
        "dmrs_syms": dmrs_syms,
        "data_syms": data_syms,
        "ptrs_bins": ptrs_bins,
        "payload_bins": payload_bins,
        "ul_lags": ul_lags,
        "X_tmpl": X_tmpl,
        "B_dmrs": B_dmrs,
        "B_ptrs": B_ptrs,
        "codec": codec,
    }


def ul_receiver_ptrs_r3(
    Y_in: np.ndarray,
    phi_bs_est: np.ndarray,
    num: Dict[str, object],
    P_ul: float,
    sig2_ul_pn: float,
    n_r3_rounds: int = 4,
    true_X_ul: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """UL multipath + TS 38.214 PT-RS + intra-symbol Wiener phase tracker + unconditional R3 soft LDPC receiver.
    Takes NO `info_bits` argument so truth bits can never influence round count or feedback!
    Used identically across `U`, `S`, `C`, and `D` (`true_X_ul` provided ONLY for diagnostic arm `D`).
    """
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    A_mod, AH_mod = num["A_mod"], num["AH_mod"]
    dmrs_syms, data_syms = num["dmrs_syms"], num["data_syms"]
    ptrs_bins, payload_bins = num["ptrs_bins"], num["payload_bins"]
    ul_lags = num["ul_lags"]
    X_tmpl = num["X_tmpl"]
    B_dmrs, B_ptrs = num["B_dmrs"], num["B_ptrs"]
    codec: SlotQCLDPCCodec = num["codec"]

    M_R, Ntot = Y_in.shape
    n_taps = len(ul_lags)
    n_loc = np.arange(N)
    N_pay = len(payload_bins)
    sqP = math.sqrt(P_ul)

    # Derotate BS LO phase estimate: UL experienced exp(-j * phi_bs[n]), so multiply by exp(+j * phi_bs_est[n])
    Y_derot = Y_in * np.exp(+1j * phi_bs_est)[None, :]

    # If subband-allocated OFDM (e.g. K2 SBFD where DL [0..111] still holds +40 dB clutter!), bandpass-project active_bins
    # on each symbol's CP-stripped body before time-domain R3 updates so out-of-band DL clutter never corrupts UL CE/phase!
    active_bins = num["active_bins"]
    if num["waveform"] == "OFDM" and len(active_bins) < N:
        Y_derot = Y_derot.copy()
        mask_act = np.zeros(N, dtype=np.float64)
        mask_act[active_bins] = 1.0
        for m in range(M):
            sl_b = slice(m * Nsym + Ncp, (m + 1) * Nsym)
            ym_f = np.fft.fft(Y_derot[:, sl_b], axis=1, norm="ortho") * mask_act[None, :]
            Y_derot[:, sl_b] = np.fft.ifft(ym_f, axis=1, norm="ortho")
            # Reconstruct cyclic prefix of filtered UL subband cleanly
            Y_derot[:, m * Nsym : m * Nsym + Ncp] = Y_derot[:, (m + 1) * Nsym - Ncp : (m + 1) * Nsym]

    # Step 0: DMRS multipath channel estimation + spatial residual covariance whitening (SMI-IRC)
    H_dmrs = []
    res_dmrs = []
    for m in dmrs_syms:
        Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
        Ym_mod = Ym_td @ A_mod.T
        Bp = sqP * B_dmrs[m]
        Hm = (np.linalg.solve(Bp.conj().T @ Bp + 1e-2 * np.eye(n_taps), Bp.conj().T @ Ym_mod.T)).T
        H_dmrs.append(Hm)
        res_dmrs.append(Ym_mod - Hm @ Bp.T)

    # Align phase between DMRS symbols [0, 6] before averaging static UL channel
    cpe_dmrs = float(np.angle(np.vdot(H_dmrs[0].ravel(), H_dmrs[1].ravel())))
    H_chan = 0.5 * (H_dmrs[0] + H_dmrs[1] * np.exp(-1j * cpe_dmrs))

    R_cat = np.hstack(res_dmrs)
    Sig = (R_cat @ R_cat.conj().T) / max(1, R_cat.shape[1] - n_taps)
    tr_s = max(float(np.real(np.trace(Sig)) / M_R), 1e-3)
    Sig_reg = 0.80 * Sig + 0.20 * tr_s * np.eye(M_R)
    ev, V = np.linalg.eigh(Sig_reg)
    Sig_inv = (V * (1.0 / np.maximum(ev, 1e-3 * tr_s))[None, :]) @ V.conj().T
    W_wh = (V * (1.0 / np.sqrt(np.maximum(ev, 1e-3 * tr_s)))[None, :]) @ V.conj().T

    # Per-symbol PT-RS CPE initialization (10 PT-RS tones in every data symbol!)
    theta_sym = np.zeros((M, N), dtype=np.float64)
    theta_sym[dmrs_syms[1], :] = cpe_dmrs
    F_lags = np.exp(-1j * 2.0 * np.pi * np.arange(N)[:, None] * ul_lags[None, :] / N)
    if num["waveform"] == "OFDM":
        H_freq_base = H_chan @ F_lags.T  # (M_R, N)
    else:
        H_freq_base = None

    for m in data_syms:
        Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
        Ym_mod = Ym_td @ A_mod.T
        if num["waveform"] == "OFDM":
            pred_ptrs = sqP * H_freq_base[:, ptrs_bins] * X_tmpl[ptrs_bins, m][None, :]
            obs_ptrs = Ym_mod[:, ptrs_bins]
            # Whitened inner product on the 10 PT-RS subcarriers for exact ML CPE!
            cpe_m = float(np.angle(np.vdot(W_wh @ pred_ptrs, W_wh @ obs_ptrs)))
        else:
            pred_mod = sqP * (H_chan @ B_ptrs[m].T)
            cpe_m = float(np.angle(np.vdot(W_wh @ pred_mod[:, ptrs_bins], W_wh @ Ym_mod[:, ptrs_bins])))
        theta_sym[m, :] = cpe_m

    ab_tri = np.zeros((2, N), dtype=np.float64)
    s2_tr = max(sig2_ul_pn, 1e-4)
    ab_tri[0, 1:] = -1.0 / s2_tr
    ab_tri[1, :] = 2.0 / s2_tr
    ab_tri[1, 0] = 1.0 / s2_tr + 1e-3
    ab_tri[1, -1] = 1.0 / s2_tr

    # Precompute AFDM lags if needed
    if num["waveform"] != "OFDM":
        AD = AH_mod[:, payload_bins]
        AD_lags = sqP * np.array([cpp_lag_factor(n_loc, int(lp), N, c1)[:, None] * AD[(n_loc - int(lp)) % N, :] for lp in ul_lags])
        AD_H_2d = np.transpose(AD_lags.conj(), (2, 0, 1)).reshape(N_pay, n_taps * N)
        Cross_AD = np.zeros((n_taps, n_taps, N_pay, N_pay), dtype=np.complex128)
        for i1 in range(n_taps):
            for i2 in range(n_taps):
                Cross_AD[i1, i2] = AD_lags[i1].conj().T @ AD_lags[i2]
        Cross_AD_flat = Cross_AD.reshape(n_taps * n_taps, N_pay * N_pay)

    X_soft = X_tmpl.copy()
    dec_info = np.zeros((codec.n_cw, 256), dtype=np.uint8)

    # Pass 0 + `n_r3_rounds` unconditional R3 soft LDPC feedback iterations (zero early-stop on truth!)
    for r_it in range(n_r3_rounds + 1):
        if r_it > 0:
            X_fb = true_X_ul if true_X_ul is not None else X_soft
            s_full = sqP * np.hstack([add_cpp(AH_mod @ X_fb[:, m], Ncp, c1) for m in range(M)])
            s_pad = np.concatenate([np.zeros(8, dtype=np.complex128), s_full])
            # Decision-directed channel + sample-level Wiener phase refinement across all M symbols
            num_h = np.zeros((n_taps, n_taps), dtype=np.complex128)
            rhs_h = np.zeros((n_taps, M_R), dtype=np.complex128)
            for m in range(M):
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
                base = 8 + m * Nsym + Ncp + n_loc
                B_dd = np.column_stack([s_pad[base - int(lp)] for lp in ul_lags])
                if sig2_ul_pn > 0.0:
                    thm = theta_sym[m].copy()
                    for _ in range(2):
                        Um = H_chan @ B_dd.T
                        SUm = Sig_inv @ Um
                        Ym_c = Ym_td * np.exp(-1j * thm)[None, :]
                        wn = np.real(np.sum(np.conj(Um) * SUm, axis=0))
                        gn = np.imag(np.sum(np.conj(SUm) * Ym_c, axis=0))
                        wn[:n_taps] = 0.0
                        gn[:n_taps] = 0.0
                        l_th = np.zeros(N, dtype=np.float64)
                        l_th[:-1] += (thm[:-1] - thm[1:]) / s2_tr
                        l_th[1:] += (thm[1:] - thm[:-1]) / s2_tr
                        l_th[0] += 1e-3 * thm[0]
                        ab_c = ab_tri.copy()
                        ab_c[1, :] += wn
                        st = solveh_banded(ab_c, gn - l_th, lower=False)
                        thm += min(0.8, 0.65 / max(float(np.max(np.abs(st))), 1e-8)) * st
                    theta_sym[m] = thm
                Ym_corr = Ym_td * np.exp(-1j * theta_sym[m])[None, :]
                Bw = B_dd[n_taps:, :]
                num_h += Bw.conj().T @ Bw
                rhs_h += Bw.conj().T @ Ym_corr[:, n_taps:].T
            reg_h = max(1e-2, 1e-2 * float(np.real(np.trace(num_h))) / max(1, n_taps))
            H_chan = np.linalg.solve(num_h + reg_h * np.eye(n_taps), rhs_h).T
            if num["waveform"] == "OFDM":
                H_freq_base = H_chan @ F_lags.T
            # Refresh spatial residual covariance whitening
            res_dd = []
            for m in range(M):
                Ym_corr = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
                base = 8 + m * Nsym + Ncp + n_loc
                B_dd = np.column_stack([s_pad[base - int(lp)] for lp in ul_lags])
                res_dd.append((Ym_corr - H_chan @ B_dd.T)[:, n_taps:])
            R_dd = np.hstack(res_dd)
            Sig_d = (R_dd @ R_dd.conj().T) / max(1, R_dd.shape[1] - n_taps)
            tr_d = max(float(np.real(np.trace(Sig_d)) / M_R), 1e-3)
            Sig_r = 0.85 * Sig_d + 0.15 * tr_d * np.eye(M_R)
            ev, V = np.linalg.eigh(Sig_r)
            Sig_inv = (V * (1.0 / np.maximum(ev, 1e-3 * tr_d))[None, :]) @ V.conj().T
            W_wh = (V * (1.0 / np.sqrt(np.maximum(ev, 1e-3 * tr_d)))[None, :]) @ V.conj().T

        llr_slot = np.zeros((N_pay, len(data_syms), 4), dtype=np.float64)
        for idx_m, m in enumerate(data_syms):
            Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
            if num["waveform"] == "OFDM":
                Ym_fd = np.fft.fft(Ym_td, axis=1, norm="ortho")
                # Calibrate residual scalar noise+ICI variance from whitened PT-RS error on symbol m!
                Hw_ptrs = sqP * (W_wh @ H_freq_base[:, ptrs_bins])
                Yw_ptrs = W_wh @ Ym_fd[:, ptrs_bins]
                ptrs_err = Yw_ptrs - Hw_ptrs * X_tmpl[ptrs_bins, m][None, :]
                sig2_scale = max(1.0, float(np.mean(np.abs(ptrs_err) ** 2)))
                Hw_pay = sqP * (W_wh @ H_freq_base[:, payload_bins]) / math.sqrt(sig2_scale)
                Yw_pay = (W_wh @ Ym_fd[:, payload_bins]) / math.sqrt(sig2_scale)
                h_norm2 = np.real(np.sum(np.abs(Hw_pay) ** 2, axis=0))
                post_v = 1.0 / (h_norm2 + 1.0)
                x_mmse = np.sum(np.conj(Hw_pay) * Yw_pay, axis=0) * post_v
                gain = np.maximum(1.0 - post_v, 1e-3)
                llr_m, _, _ = soft_demap_qam(x_mmse / gain, post_v / gain)
            else:
                Hw = W_wh @ H_chan
                Y_pil_td = sqP * ((H_chan @ B_ptrs[m].T) @ np.conj(A_mod))
                Y_dat_w = W_wh @ (Ym_td - Y_pil_td)
                K_mat = Hw.conj().T @ Hw
                z_lags = Hw.conj().T @ Y_dat_w
                rhs_d = AD_H_2d @ z_lags.reshape(-1)
                Gram_d = (K_mat.reshape(-1) @ Cross_AD_flat).reshape(N_pay, N_pay) + np.eye(N_pay)
                L_ch = np.linalg.cholesky(Gram_d)
                L_inv = solve_triangular(L_ch, np.eye(N_pay), lower=True, check_finite=False)
                x_mmse = L_inv.conj().T @ (L_inv @ rhs_d)
                post_v = np.sum(np.abs(L_inv) ** 2, axis=0)
                gain = np.maximum(1.0 - post_v, 1e-3)
                llr_m, _, _ = soft_demap_qam(x_mmse / gain, post_v / gain)
            llr_slot[:, idx_m, :] = llr_m

        llr_flat_re = np.transpose(llr_slot, (1, 0, 2)).reshape(-1, 4)
        dec_info, _, xs_coded, _ = codec.decode_and_reconstruct_soft(llr_flat_re)
        xs_mat = xs_coded.reshape(len(data_syms), N_pay).T
        for idx_m, m in enumerate(data_syms):
            X_soft[payload_bins, m] = xs_mat[:, idx_m]

    # Reconstruct time-domain UL signal for outer clutter-UL alternating cancellation if needed
    X_fin = true_X_ul if true_X_ul is not None else X_soft
    s_fin = sqP * np.hstack([add_cpp(AH_mod @ X_fin[:, m], Ncp, c1) for m in range(M)])
    s_fin_pad = np.concatenate([np.zeros(8, dtype=np.complex128), s_fin])
    Y_ul_hat = np.zeros((M_R, Ntot), dtype=np.complex128)
    for m in range(M):
        sl = slice(m * Nsym, (m + 1) * Nsym)
        idx_s = 8 + np.arange(m * Nsym, (m + 1) * Nsym)
        B_m = np.array([s_fin_pad[idx_s - int(lp)] for lp in ul_lags])
        th_ext = np.concatenate([np.full(Ncp, theta_sym[m, 0]), theta_sym[m]])
        Y_ul_hat[:, sl] = (H_chan @ B_m) * np.exp(1j * th_ext)[None, :]
    Y_ul_hat[:, :n_taps] = 0.0
    Y_ul_hat *= np.exp(-1j * phi_bs_est)[None, :]
    return dec_info, Y_ul_hat


def _eval_k1_trial(args_tup) -> Dict[str, Dict[float, int]]:
    (
        trial_idx, base_seed, snr_grid, cnr_db, f3db_hz, M_R, waveform, r1_cfg, run_all_sm
    ) = args_tup
    num = build_k1_numerology(waveform=waveform)
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    AH_mod = num["AH_mod"]
    data_syms, payload_bins = num["data_syms"], num["payload_bins"]
    ul_lags = num["ul_lags"]
    X_tmpl = num["X_tmpl"]
    codec: SlotQCLDPCCodec = num["codec"]

    osr = 4
    Ntot = M * Nsym
    L_lead, L_tail = Nsym, Nsym
    M_len = L_lead + Ntot + L_tail
    n_idx = np.arange(L_lead, L_lead + Ntot)
    pre_lags = np.arange(-8, 0)
    pos_lags = np.arange(0, 23)
    fir_lags = np.arange(-8, 23)

    df_hz = 60e3
    Ts = 1.0 / (N * df_hz)
    dt = Ts / osr
    sig2_dt = 4.0 * math.pi * f3db_hz * dt
    sig2_1x = 4.0 * math.pi * f3db_hz * Ts
    P_clut = 10.0 ** (cnr_db / 10.0)

    rng = np.random.default_rng(base_seed + trial_idx * 10007)

    # Continuous DL waveform (1 preceding + M active + 1 trailing symbol)
    X_dl = CONST_16QAM[rng.integers(0, 16, size=(N, M + 2))]
    x_dl_1x = add_cpp(AH_mod @ X_dl, Ncp, c1).T.ravel()
    x_dl_4x = tx_dac_rrc(x_dl_1x, osr=osr)
    act_4x = slice(L_lead * osr, (L_lead + Ntot) * osr)
    dl_sc = 1.0 / math.sqrt(float(np.mean(np.abs(x_dl_4x[act_4x]) ** 2)))
    x_dl_1x *= dl_sc
    x_dl_4x *= dl_sc

    phi_bs_4x = generate_oscillator_phase(rng, M_len * osr, sig2_dt)
    phi_bs_1x = phi_bs_4x[::osr]

    # Q_c = 5 static multipath clutter taps across [2.0 .. 15.0] samples (longest tap ~14.5 Ts -> ~23.8 deg diff RMS!)
    Q_c = 5
    taus = np.sort(np.array([2.2, 5.1, 8.4, 11.7, 14.6]) + rng.uniform(-0.4, 0.4, size=Q_c))
    pw = np.exp(-0.10 * np.arange(Q_c))
    pw /= np.sum(pw)
    th_c = np.linspace(-1.0, 1.0, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)
    Y_clut_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
    Y_clut_nopn_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
    for q in range(Q_c):
        tau_4x = taus[q] * osr
        cq = math.sqrt(P_clut * pw[q] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal()) * ula_steering(M_R, th_c[q])
        idx_f = np.arange(M_len * osr) - tau_4x
        i0 = np.clip(np.floor(idx_f).astype(int), 0, M_len * osr - 1)
        i1 = np.clip(i0 + 1, 0, M_len * osr - 1)
        fr = idx_f - np.floor(idx_f)
        ph_del = (1.0 - fr) * phi_bs_4x[i0] + fr * phi_bs_4x[i1]
        sh_x = shift_4x_cubic(x_dl_4x, tau_4x)
        Y_clut_4x += cq[:, None] * (sh_x * np.exp(1j * (ph_del - phi_bs_4x)))[None, :]
        Y_clut_nopn_4x += cq[:, None] * sh_x[None, :]
    Y_clut = np.array([rx_adc_lpf_decim(Y_clut_4x[r], osr=osr)[n_idx] for r in range(M_R)])
    Y_clut_nopn = np.array([rx_adc_lpf_decim(Y_clut_nopn_4x[r], osr=osr)[n_idx] for r in range(M_R)])

    # UL message, channel & unit thermal noise (paired across ALL SNRs and ALL arms!)
    info_bits, pay_syms = codec.encode_slot(rng)
    X_ul_true = X_tmpl.copy()
    pay_mat = pay_syms.reshape(len(data_syms), len(payload_bins)).T
    for idx_m, m in enumerate(data_syms):
        X_ul_true[payload_bins, m] = pay_mat[:, idx_m]
    s_ul_unit = np.hstack([add_cpp(AH_mod @ X_ul_true[:, m], Ncp, c1) for m in range(M)])
    s_ul_pad = np.concatenate([np.zeros(8, dtype=np.complex128), s_ul_unit])

    H_ul_true = np.zeros((M_R, len(ul_lags)), dtype=np.complex128)
    for lp in range(len(ul_lags)):
        th_u = float(rng.uniform(-0.85, 0.85))
        g_u = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0 * len(ul_lags))
        H_ul_true[:, lp] = g_u * ula_steering(M_R, th_u)
    Y_ul_unit = np.zeros((M_R, Ntot), dtype=np.complex128)
    for lp_i, lp in enumerate(ul_lags):
        Y_ul_unit += H_ul_true[:, lp_i : lp_i + 1] * s_ul_pad[8 + np.arange(Ntot) - int(lp)][None, :]
    Y_ul_imp_unit = Y_ul_unit * np.exp(-1j * phi_bs_1x[n_idx])[None, :]

    W_th = (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot))) / math.sqrt(2.0)

    S_fir = np.array([x_dl_1x[n_idx - int(l)] for l in fir_lags])
    S_fir_pinv = S_fir.conj().T @ np.linalg.pinv(S_fir @ S_fir.conj().T + 1e-5 * np.eye(len(fir_lags)))

    # Known-LO 4x-lag basis for Oracle U (uses ONLY gifted phi_bs_4x & known x_dl_4x; zero knowledge of taus or cq, runs on exact Y_imp!)
    S_u_imp_list, S_u_cln_list = [], []
    idx_4x_all = np.arange(M_len * osr)
    for l4 in range(0, 68):
        il = np.clip(idx_4x_all - l4, 0, M_len * osr - 1)
        S_u_imp_list.append(rx_adc_lpf_decim(x_dl_4x[il] * np.exp(1j * (phi_bs_4x[il] - phi_bs_4x)), osr=osr)[n_idx])
        S_u_cln_list.append(rx_adc_lpf_decim(x_dl_4x[il], osr=osr)[n_idx])
    for l1 in pre_lags:
        S_u_imp_list.append(x_dl_1x[n_idx - int(l1)] * np.exp(1j * (phi_bs_1x[n_idx - int(l1)] - phi_bs_1x[n_idx])))
        S_u_cln_list.append(x_dl_1x[n_idx - int(l1)])
    S_u_imp = np.array(S_u_imp_list)
    S_u_cln = np.array(S_u_cln_list)
    S_u_imp_pinv = S_u_imp.conj().T @ np.linalg.pinv(S_u_imp @ S_u_imp.conj().T + 1e-4 * np.eye(len(S_u_imp)))
    S_u_cln_pinv = S_u_cln.conj().T @ np.linalg.pinv(S_u_cln @ S_u_cln.conj().T + 1e-4 * np.eye(len(S_u_cln)))

    def run_steelman_variant(sm_name: str, Y_obs: np.ndarray, P_ul: float, true_data: Optional[np.ndarray] = None) -> int:
        # Runs the EXACT SAME blind receiver on impaired (`Y_imp`) and unimpaired (`Y_ctl`, `criterion.md` v2 line 53)!
        # 2 outer alternating clutter-UL passes x (2 + 3 = 5 >= 4) unconditional R3 soft LDPC rounds!
        Y_ul_sub = np.zeros_like(Y_obs)
        dec_fin = None
        for out_it in range(2):
            Y_cl_in = Y_obs - Y_ul_sub
            if sm_name == "S1_MultiTapLS":
                Y_cl_res = Y_cl_in - (Y_cl_in @ S_u_cln_pinv) @ S_u_cln
                ph_ul = np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S2_CommonWiener_BEM":
                Y_cl_res, ph_f = steelman_joint_bem_pa(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, sig2_1x, pre_lags=pre_lags, bem_order=int(r1_cfg["bem_order"])
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s2_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S3_DomTap":
                Y_cl_res, ph_f = steelman_domtap_isaa(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, 1.0, sig2_1x, pre_lags=pre_lags, damp=float(r1_cfg["dom_damp"])
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s3_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S4_IndepTapFusion":
                Y_cl_res, ph_f = steelman_indep_multitap(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, 1.0, sig2_1x, pre_lags=pre_lags, k_taps=int(r1_cfg["k_taps"]), damp=0.85
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s4_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S5_RedCal_AngSync_X7":
                Y_cl_res, ph_f, _ = steelman_redundant_cal_angsync(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, 1.0, sig2_1x, pre_lags=pre_lags, k_taps=int(r1_cfg.get("k_taps_x7", 5)), win_half=int(r1_cfg.get("win_half", 3))
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s5_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            else:
                raise ValueError(f"Unknown sm_name={sm_name}")

            # Estimated clutter is C_hat = Y_cl_in - Y_cl_res => Y_obs - C_hat == Y_cl_res + Y_ul_sub (preserves UL signal!)
            Y_for_ul = Y_cl_res + Y_ul_sub
            dec_fin, Y_ul_sub = ul_receiver_ptrs_r3(
                Y_for_ul, ph_ul, num, P_ul, sig2_1x, n_r3_rounds=2 if out_it == 0 else 3, true_X_ul=true_data
            )
        return score_slot_fer(dec_fin, info_bits)

    chosen_sm = str(r1_cfg["best_sm"])
    out_res: Dict[str, Dict[float, int]] = {}

    for snr_db in snr_grid:
        P_ul = 10.0 ** (float(snr_db) / 10.0)
        sqP = math.sqrt(P_ul)
        Y_imp = Y_clut + sqP * Y_ul_imp_unit + W_th
        Y_ctl = Y_clut_nopn + sqP * Y_ul_unit + W_th

        if run_all_sm:
            sm_list = (run_all_sm,) if isinstance(run_all_sm, str) else ("S1_MultiTapLS", "S2_CommonWiener_BEM", "S3_DomTap", "S4_IndepTapFusion", "S5_RedCal_AngSync_X7")
            for sm in sm_list:
                out_res.setdefault(sm, {})[float(snr_db)] = run_steelman_variant(sm, Y_imp, P_ul)
            continue

        # Arm U (Oracle: gifted true BS LO trajectory phi_bs_4x/1x on exact same Y_imp; clutter LS & UL CE identical to S)
        Y_u_sub = np.zeros_like(Y_imp)
        dec_u = None
        for out_it in range(2):
            Y_u_cl = Y_imp - Y_u_sub
            Y_u_for_ul = (Y_u_cl - (Y_u_cl @ S_u_imp_pinv) @ S_u_imp) + Y_u_sub
            dec_u, Y_u_sub = ul_receiver_ptrs_r3(Y_u_for_ul, phi_bs_1x[n_idx], num, P_ul, 0.0, n_r3_rounds=2 if out_it == 0 else 3)
        fe_u = score_slot_fer(dec_u, info_bits)

        # Arm C (f_3dB = 0, exact same blind S!) and U_clean sanity check
        fe_c = run_steelman_variant(chosen_sm, Y_ctl, P_ul)
        Y_uc_sub = np.zeros_like(Y_ctl)
        dec_uc = None
        for out_it in range(2):
            Y_uc_cl = Y_ctl - Y_uc_sub
            Y_uc_for_ul = (Y_uc_cl - (Y_uc_cl @ S_u_cln_pinv) @ S_u_cln) + Y_uc_sub
            dec_uc, Y_uc_sub = ul_receiver_ptrs_r3(Y_uc_for_ul, np.zeros(Ntot), num, P_ul, 0.0, n_r3_rounds=2 if out_it == 0 else 3)
        fe_uc = score_slot_fer(dec_uc, info_bits)

        # Arm S (chosen R1 winner across S1..S5) + X7 diagnostic + Arm D (true UL data in R3 feedback)
        fe_s = run_steelman_variant(chosen_sm, Y_imp, P_ul)
        fe_d = run_steelman_variant(chosen_sm, Y_imp, P_ul, true_data=X_ul_true)
        fe_x7 = fe_s if chosen_sm == "S5_RedCal_AngSync_X7" else run_steelman_variant("S5_RedCal_AngSync_X7", Y_imp, P_ul)

        for k_arm, val in (
            ("U_imp", fe_u), ("S_imp", fe_s), ("C_clean_S", fe_c), ("U_clean", fe_uc),
            ("D_true_data", fe_d), ("S5_RedCal_AngSync_X7", fe_x7),
        ):
            out_res.setdefault(k_arm, {})[float(snr_db)] = int(val)

    return out_res


def run_k1_suite(
    n_tune: int = 24,
    n_eval: int = 240,
    n_scope: int = 120,
    workers: int = 1,
    M_R: int = 4,
    out_json: str = "ideas/r26/k1_summary.json",
) -> Dict[str, object]:
    t0 = time.time()
    # Grid includes [1..11 dB] so SNR@0.1 crossings are strictly bracketed AND exact criterion.md v2 [13..23 dB] step-2 dB grid!
    snr_grid_full = [1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0, 17.0, 19.0, 21.0, 23.0]
    grid_13_23 = [13.0, 15.0, 17.0, 19.0, 21.0, 23.0]
    seed_tune = 20266101
    seed_eval = 20267101
    seed_scope = 20268101
    min_nf = 200 if n_eval >= 200 else max(1, n_eval)

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_k1_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_k1_trial, tasks))

    # Step 1: R1 Tuning on disjoint `tune` split (SNR = 17, 21 dB) across ALL 5 steelmen (including X7 AngSync)!
    r1_base = {
        "bem_order": 24, "dom_damp": 0.85, "k_taps": 5, "k_taps_x7": 5, "win_half": 3,
        "s2_ul_transfer": True, "s3_ul_transfer": True, "s4_ul_transfer": True, "s5_ul_transfer": True,
        "best_sm": "S4_IndepTapFusion",
    }
    tune_snrs = [17.0, 21.0]

    def eval_r1_cfg(cfg_override: Dict[str, object], target_arm: str) -> float:
        cfg_try = {**r1_base, **cfg_override}
        tasks = [(i, seed_tune, tune_snrs, 40.0, 15e3, M_R, "OFDM", cfg_try, target_arm) for i in range(n_tune)]
        rows = map_trials(tasks)
        return float(np.mean([r[target_arm][s] for r in rows for s in tune_snrs]))

    r1_bem = tune_r1_grid_auto_expand(
        lambda d: eval_r1_cfg({"bem_order": int(d)}, "S2_CommonWiener_BEM"),
        init_grid=[12, 24, 48],
        expand_low=lambda lo: int(lo // 2) if lo >= 8 else None,
        expand_high=lambda hi: int(hi + 24) if hi < 120 else None,
    )
    r1_base["bem_order"] = int(r1_bem["best_param"])

    r1_damp = tune_r1_grid_auto_expand(
        lambda dm: eval_r1_cfg({"dom_damp": float(dm)}, "S3_DomTap"),
        init_grid=[0.55, 0.75, 0.90],
        expand_low=lambda lo: round(lo - 0.15, 2) if lo >= 0.35 else None,
        expand_high=lambda hi: round(hi + 0.05, 2) if hi <= 0.93 else None,
    )
    r1_base["dom_damp"] = float(r1_damp["best_param"])

    r1_ktaps = tune_r1_grid_auto_expand(
        lambda k: eval_r1_cfg({"k_taps": int(k)}, "S4_IndepTapFusion"),
        init_grid=[2, 5, 8],
        expand_low=lambda lo: 1 if lo == 2 else None,
        expand_high=lambda hi: int(hi + 4) if hi < 20 else None,
    )
    r1_base["k_taps"] = int(r1_ktaps["best_param"])

    r1_kx7 = tune_r1_grid_auto_expand(
        lambda k: eval_r1_cfg({"k_taps_x7": int(k)}, "S5_RedCal_AngSync_X7"),
        init_grid=[3, 5, 8],
        expand_low=lambda lo: 2 if lo == 3 else None,
        expand_high=lambda hi: int(hi + 4) if hi < 20 else None,
    )
    r1_base["k_taps_x7"] = int(r1_kx7["best_param"])

    r1_win = tune_r1_grid_auto_expand(
        lambda w: eval_r1_cfg({"win_half": int(w)}, "S5_RedCal_AngSync_X7"),
        init_grid=[1, 3, 6],
        expand_high=lambda hi: int(hi + 3) if hi < 15 else None,
    )
    r1_base["win_half"] = int(r1_win["best_param"])

    for ul_sw_key, sm_key in (
        ("s2_ul_transfer", "S2_CommonWiener_BEM"),
        ("s3_ul_transfer", "S3_DomTap"),
        ("s4_ul_transfer", "S4_IndepTapFusion"),
        ("s5_ul_transfer", "S5_RedCal_AngSync_X7"),
    ):
        sc_t = eval_r1_cfg({ul_sw_key: True}, sm_key)
        sc_f = eval_r1_cfg({ul_sw_key: False}, sm_key)
        r1_base[ul_sw_key] = bool(sc_t <= sc_f)

    tasks_all = [(i, seed_tune, tune_snrs, 40.0, 15e3, M_R, "OFDM", r1_base, True) for i in range(n_tune)]
    rows_all = map_trials(tasks_all)
    all_sm_pool = ("S1_MultiTapLS", "S2_CommonWiener_BEM", "S3_DomTap", "S4_IndepTapFusion", "S5_RedCal_AngSync_X7")
    sm_tune_scores = {
        sm: float(np.mean([r[sm][s] for r in rows_all for s in tune_snrs]))
        for sm in all_sm_pool
    }
    best_sm = min(sm_tune_scores, key=sm_tune_scores.get)
    r1_base["best_sm"] = best_sm

    # Step 2: Primary Evaluation (`OFDM`, `CNR = +40 dB`, `n_eval >= 200` paired frames)
    eval_tasks = [(i, seed_eval, snr_grid_full, 40.0, 15e3, M_R, "OFDM", r1_base, False) for i in range(n_eval)]
    eval_rows = map_trials(eval_tasks)

    def collect_arms(rows, snrs):
        arms = list(rows[0].keys())
        return {a: {s: [int(r[a][s]) for r in rows] for s in snrs} for a in arms}

    primary_acc = collect_arms(eval_rows, snr_grid_full)
    # Official `criterion.md` v2 primary grid for K1 is 13..23 dB step 2 dB (`floor_ratio_top2`);
    # if S ever drops <= 0.10 in 17..23 dB (performance mode), use the bracketed full grid [1..23 dB]!
    verdict_13_23 = evaluate_criterion_v2(
        grid_13_23,
        primary_acc["U_imp"],
        primary_acc["S_imp"],
        primary_acc["C_clean_S"],
        fer_u_ctl=primary_acc["U_clean"],
        fer_d_imp=primary_acc["D_true_data"],
        thr_db=1.0,
        thr_ratio=5.0,
        min_n_frames=200,
    )
    verdict_full_span = evaluate_criterion_v2(
        snr_grid_full,
        primary_acc["U_imp"],
        primary_acc["S_imp"],
        primary_acc["C_clean_S"],
        fer_u_ctl=primary_acc["U_clean"],
        fer_d_imp=primary_acc["D_true_data"],
        thr_db=1.0,
        thr_ratio=5.0,
        min_n_frames=200,
    )
    verdict_primary = verdict_13_23 if verdict_13_23["readout_mode"] == "floor_ratio_top2" else verdict_full_span
    verdict_with_x7 = evaluate_criterion_v2(
        grid_13_23 if verdict_13_23["readout_mode"] == "floor_ratio_top2" else snr_grid_full,
        primary_acc["U_imp"],
        primary_acc["S5_RedCal_AngSync_X7"],
        primary_acc["C_clean_S"],
        fer_u_ctl=primary_acc["U_clean"],
        fer_d_imp=primary_acc["D_true_data"],
        thr_db=1.0,
        thr_ratio=5.0,
        min_n_frames=200,
    )

    # Step 3: Scope Readouts (`CNR = +30 dB` OFDM, and `CNR = +40 dB` AFDM)
    scope_snrs = [1.0, 5.0, 9.0, 13.0, 17.0, 21.0, 23.0]
    rows_cnr30 = map_trials([(i, seed_scope, scope_snrs, 30.0, 15e3, M_R, "OFDM", r1_base, False) for i in range(n_scope)])
    acc_cnr30 = collect_arms(rows_cnr30, scope_snrs)
    verdict_cnr30 = evaluate_criterion_v2(
        scope_snrs, acc_cnr30["U_imp"], acc_cnr30["S_imp"], acc_cnr30["C_clean_S"],
        fer_u_ctl=acc_cnr30["U_clean"], fer_d_imp=acc_cnr30["D_true_data"], thr_db=1.0, thr_ratio=5.0, min_n_frames=max(1, n_scope),
    )

    rows_afdm = map_trials([(i, seed_scope + 500000, scope_snrs, 40.0, 15e3, M_R, "AFDM", r1_base, False) for i in range(n_scope)])
    acc_afdm = collect_arms(rows_afdm, scope_snrs)
    verdict_afdm = evaluate_criterion_v2(
        scope_snrs, acc_afdm["U_imp"], acc_afdm["S_imp"], acc_afdm["C_clean_S"],
        fer_u_ctl=acc_afdm["U_clean"], fer_d_imp=acc_afdm["D_true_data"], thr_db=1.0, thr_ratio=5.0, min_n_frames=max(1, n_scope),
    )

    payload = {
        "setting": "K1_IBFD_SharedLO_MultiDelay_Clutter_UL",
        "criterion_version": "v2 (2026-12-06 09:52)",
        "elapsed_sec": round(time.time() - t0, 2),
        "r2_verified_sources": {
            "Sahai_TVT_2013": "arXiv:1212.5462 (opened PDF text, residual SI & PN bottleneck)",
            "Syrjala_TWC_2014": "arXiv:1401.3521 Table I & Eq. (14) 4*pi*f_3dB*|tau| & 20-40 dB passive isolation",
            "TS_38_214_PTRS": "Clause 6.2.3.1 Tables 6.2.3.1-1 & 6.2.3.1-2 densest UL CP-OFDM PT-RS: L_PT-RS=1, K_PT-RS=2 (1 RE / 2 RBs every symbol = 10 tones/symbol)",
        },
        "r1_tuning": {
            "bem_order": r1_bem,
            "dom_damp": r1_damp,
            "k_taps": r1_ktaps,
            "k_taps_x7": r1_kx7,
            "win_half_x7": r1_win,
            "sm_tune_scores": sm_tune_scores,
            "frozen_r1_cfg": r1_base,
        },
        "primary_ofdm_cnr40": verdict_primary,
        "primary_ofdm_cnr40_13to23db": verdict_13_23,
        "extended_ofdm_cnr40_1to23db": verdict_full_span,
        "diagnostic_x7_angsync_ofdm_cnr40": verdict_with_x7,
        "scope_readouts": {
            "ofdm_cnr30": verdict_cnr30,
            "afdm_cnr40": verdict_afdm,
        },
        "HIT": verdict_primary["HIT"],
    }
    cfg = {
        "N": 256, "Ncp": 20, "M": 12, "df_hz": 60e3, "f3db_hz": 15e3, "M_R": M_R,
        "Q_c": 5, "cnr_db_primary": 40.0, "ptrs": "L=1, K=2 (10 tones/sym)",
        "codec": "Rate-1/2 (256,512) QC-LDPC (17 codewords/slot, 4352 info bits)",
        "n_r3_soft_rounds": ">=4 (2x(2+4) outer/inner R3 passes)",
        "n_tune": n_tune, "n_eval": n_eval, "n_scope": n_scope, "workers": workers,
        "seed_tune": seed_tune, "seed_eval": seed_eval, "seed_scope": seed_scope,
    }
    save_r26_json(out_json, payload, config=cfg, has_pd_gate=False)
    return payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--n-tune", type=int, default=24)
    ap.add_argument("--n-eval", type=int, default=240)
    ap.add_argument("--n-scope", type=int, default=120)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--mr", type=int, default=4)
    ap.add_argument("--out", type=str, default="ideas/r26/k1_summary.json")
    args = ap.parse_args()
    if args.smoke:
        res = run_k1_suite(n_tune=2, n_eval=2, n_scope=1, workers=1, M_R=args.mr, out_json=args.out)
    else:
        res = run_k1_suite(n_tune=args.n_tune, n_eval=args.n_eval, n_scope=args.n_scope, workers=args.workers, M_R=args.mr, out_json=args.out)
    print(json.dumps({
        "setting": res["setting"],
        "elapsed_sec": res["elapsed_sec"],
        "best_sm": res["r1_tuning"]["frozen_r1_cfg"]["best_sm"],
        "HIT": res["HIT"],
        "readout_mode": res["primary_ofdm_cnr40"]["readout_mode"],
        "curves": res["primary_ofdm_cnr40"]["curves"],
    }, indent=2))


if __name__ == "__main__":
    main()
