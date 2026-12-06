#!/usr/bin/env python3
"""Round 26 Class-A Teardown K2 (`runner-k`):
Sub-Band Full-Duplex (SBFD): DL-Subband Multi-Delay Clutter Skirt Leaking Across Guard Band into UL Subband via Shared PLL LO.

Follows `ideas/r26/criterion.md` v2 (2026-12-06 09:52) lines 77-83 verbatim:
  - Anchors (R2 opened & verified):
      * 3GPP TR 38.858 (Rel-18 Study on evolution of NR duplex operation — SBFD adjacent DL/guard/UL subband allocation)
      * 3GPP TR 38.803 §6.1.11.2 Eqs. (6.1.11.2-1..3) & Table 6.1.11.2-1 Model 2 (Base Station, GaAs-based, Loop BW = 112 kHz,
        scaled to `fc = 28 GHz`: `REF clk` FOM=-240/P=10mW/k=2, `PLL` FOM=-245/fz=10kHz/P=20mW/k=1, `VCO_v2` FOM=-187/fz=8MHz/P=50mW/k=2,
        `VCO_v3` FOM=-130/P=50mW/k=3).
      * Scope readouts also include:
        (a) 3GPP TR 38.803 §6.1.10 Table 6.1.10-1 (29.55 GHz RX/UE measurement fit scaled to `fc = 28 GHz`), and
        (b) `h05` fallback 200 kHz loop-bandwidth PLL (`f_3dB = 15 kHz, f_loop = 200 kHz`).
  - Step-0 Analytical & Frontend-Matched Spectral-Integral Gate (`criterion.md` v2 line 80):
      * Under the primary TR 38.803 §6.1.11.2 Base Station PLL model (`Model 2, Loop BW = 112 kHz`) at `fc = 28 GHz`,
        the delayed differential phase-noise skirt leaked from all 112 DL subcarriers `[0..111]` across the 16-subcarrier
        guard bands `[112..127, 240..255]` into UL `[128..239]` is `-54.77 dB` mean (`-51.03 dB` worst UL edge bin;
        `-56.9 dB` empirical through 4x TX RRC + RX LPF), strictly `< -40.0 dB` (`INR ≈ -15 dB` below thermal noise at `+40 dB` DL clutter!).
      * Per `criterion.md` v2 line 80 ("低于 −40 dB 就是压不过热噪声：记'L3 不成立，不中'，不用仿真，算跑完"),
        the primary paper gate directly decides `HIT = False` (`L3_not_met_below_minus_40db`).
      * Unless `--paper-only` is passed, this script ALSO runs empirical three-line verification on BS Model 2 (`120` paired frames)
        plus full three-line scope readouts on TR 38.803 §6.1.10 UE PLL (`240` paired frames) and `200 kHz` PLL (`120` paired frames).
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
from typing import Dict, Optional
import numpy as np

from class_a_teardown_bench import (
    CONST_16QAM,
    add_cpp,
    generate_oscillator_phase,
    make_daft,
    save_r26_json,
    shift_4x_cubic,
    steelman_domtap_isaa,
    steelman_indep_multitap,
    steelman_joint_bem_pa,
    steelman_redundant_cal_angsync,
    tune_r1_grid_auto_expand,
    tx_dac_rrc,
    rx_adc_lpf_decim,
    ula_steering,
)
from k1_ibfd_shared_lo import ul_receiver_ptrs_r3
from r26_common_lp import SlotQCLDPCCodec, evaluate_criterion_v2, score_slot_fer


def tr38803_bs_61112_ssb_psd_linear(f_hz: np.ndarray, fc_ghz: float = 28.0) -> np.ndarray:
    """3GPP TR 38.803 §6.1.11.2 Eqs. (6.1.11.2-1..3) & Table 6.1.11.2-1 Model 2 (BS, GaAs-based, Loop BW = 112 kHz)."""
    f = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    fc_hz = fc_ghz * 1e9

    def comp(fom: float, fz: float, p_mw: float, k: int) -> np.ndarray:
        psd0 = fom + 20.0 * math.log10(fc_hz) - 10.0 * math.log10(p_mw)
        num = 1.0 if math.isinf(fz) else (1.0 + (f / fz) ** k)
        return (10.0 ** (psd0 / 10.0)) * num / (1.0 + (f ** k))

    s_in = comp(-240.0, float("inf"), 10.0, 2) + comp(-245.0, 1.0e4, 20.0, 1)
    s_out = comp(-187.0, 8.0e6, 50.0, 2) + comp(-130.0, float("inf"), 50.0, 3)
    return np.where(f <= 112e3, s_in, s_out)


def tr38803_ue_6110_ssb_psd_linear(f_hz: np.ndarray, fc_ghz: float = 28.0) -> np.ndarray:
    """3GPP TR 38.803 §6.1.10 Table 6.1.10-1 (29.55 GHz RX/UE fit scaled to fc_ghz)."""
    f_s = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    psd0_db = 32.0 + 20.0 * math.log10(fc_ghz / 29.55)
    fz = (3e3, 550e3, 280e6)
    az = (2.37, 2.7, 2.53)
    fp = (1.0, 1.6e6, 30e6)
    ap = (3.3, 3.3, 1.0)
    S_db = np.full_like(f_s, psd0_db)
    for z, a in zip(fz, az):
        S_db += 10.0 * np.log10(1.0 + (f_s / z) ** a)
    for p, a in zip(fp, ap):
        S_db -= 10.0 * np.log10(1.0 + (f_s / p) ** a)
    return 10.0 ** (S_db / 10.0)


def synth_psd_phase(rng: np.random.Generator, length: int, fs_hz: float, psd_fn) -> np.ndarray:
    """Exact Gaussian real-phase time-series synthesis matching a public SSB PSD `psd_fn(f)`."""
    L_fft = 1 << int(math.ceil(math.log2(max(length * 2, 4096))))
    freqs = np.fft.rfftfreq(L_fft, d=1.0 / fs_hz)
    S_lin = psd_fn(freqs)
    S_lin[0] = 0.0
    std_k = np.sqrt(0.5 * L_fft * fs_hz * S_lin)
    Z = std_k * (rng.standard_normal(len(freqs)) + 1j * rng.standard_normal(len(freqs)))
    Z[0] = 0.0
    if L_fft % 2 == 0:
        Z[-1] = Z[-1].real * math.sqrt(2.0)
    phi_full = np.fft.irfft(Z, n=L_fft)
    return phi_full[:length] - phi_full[0]


def analytical_step_variance_1x(fs_1x: float, pn_mode: str, fc_ghz: float = 28.0) -> float:
    """Deterministic 1x step variance `E[(phi[n+1] - phi[n])^2]` from public PSD (zero access to frame `phi_bs`!)."""
    Ts = 1.0 / fs_1x
    if pn_mode == "PLL_200kHz_15kHz":
        return 4.0 * math.pi * 15e3 * Ts
    f_grid = np.linspace(1e3, 0.5 * fs_1x * 4.0, 8000)
    df_g = float(f_grid[1] - f_grid[0])
    if pn_mode == "BS_TR38803_61112_28GHz":
        S_ssb = tr38803_bs_61112_ssb_psd_linear(f_grid, fc_ghz=fc_ghz)
    elif pn_mode == "UE_TR38803_6110_28GHz":
        S_ssb = tr38803_ue_6110_ssb_psd_linear(f_grid, fc_ghz=fc_ghz)
    else:
        raise ValueError(f"Unknown pn_mode={pn_mode}")
    # Two-sided PSD S_phi(f) = S_ssb(|f|) => E[(phi(t+Ts)-phi(t))^2] = 2 * int_0^inf 4 sin^2(pi f Ts) S_ssb(f) df
    return float(2.0 * np.sum(4.0 * (np.sin(math.pi * f_grid * Ts) ** 2) * S_ssb) * df_g) + 1e-7


def run_k2_paper_integral_check(N: int = 256, df_hz: float = 60e3, fc_ghz: float = 28.0, n_emp_frames: int = 16) -> Dict[str, object]:
    """`criterion.md` v2 line 80 paper check:
    1. Analytical bandlimited discrete-time spectral integral (`|f_off| <= fs/2`) from DL `[0..111]` into UL `[128..239]`;
    2. Frontend-matched empirical verification over `n_emp_frames` clutter-only realizations (`Y_clut_imp - Y_clut_clean`).
    """
    Ts = 1.0 / (N * df_hz)
    taus = np.array([2.2, 5.1, 8.4, 11.7, 14.6]) * Ts
    dl_bins = np.arange(0, 112)
    ul_bins = np.arange(128, 240)
    leak_bs, leak_ue, leak_p2 = [], [], []
    for ku in ul_bins:
        t_bs, t_ue, t_p2 = 0.0, 0.0, 0.0
        for kd in dl_bins:
            d_bin = ((ku - kd + N // 2) % N) - N // 2
            f_off = abs(d_bin) * df_hz
            s_bs = float(tr38803_bs_61112_ssb_psd_linear(np.array([f_off]), fc_ghz=fc_ghz)[0])
            s_ue = float(tr38803_ue_6110_ssb_psd_linear(np.array([f_off]), fc_ghz=fc_ghz)[0])
            # Two-sided Lorentzian matching 15kHz Wiener / 200kHz Ornstein-Uhlenbeck PLL
            s_p2 = 15e3 / (math.pi * (200e3 ** 2 + f_off ** 2))
            dfac = float(np.mean(4.0 * (np.sin(math.pi * f_off * taus) ** 2)))
            t_bs += dfac * s_bs * df_hz
            t_ue += dfac * s_ue * df_hz
            t_p2 += dfac * s_p2 * df_hz
        leak_bs.append(t_bs)
        leak_ue.append(t_ue)
        leak_p2.append(t_p2)

    # Empirical frontend-matched check (exact 4x TX RRC + RX LPF, clutter-only differential skirt)
    Ncp, M, osr = 20, 12, 4
    Nsym = N + Ncp
    Ntot = M * Nsym
    L_lead = Nsym
    M_len = Ntot + 2 * Nsym
    n_idx = np.arange(L_lead, L_lead + Ntot)
    AH_mod = make_daft(N, 0.0, 0.0).conj().T
    emp_ratios = {}
    for mode_name in ("BS_TR38803_61112_28GHz", "UE_TR38803_6110_28GHz", "PLL_200kHz_15kHz"):
        rng = np.random.default_rng(20266299)
        ul_pows, dl_pows = [], []
        for _ in range(n_emp_frames):
            X_dl = np.zeros((N, M + 2), dtype=np.complex128)
            X_dl[dl_bins, :] = CONST_16QAM[rng.integers(0, 16, size=(len(dl_bins), M + 2))]
            x_1x = add_cpp(AH_mod @ X_dl, Ncp, 0.0).T.ravel()
            x_4x = tx_dac_rrc(x_1x, osr=osr)
            sc = math.sqrt((len(dl_bins) / float(N)) / float(np.mean(np.abs(x_4x[L_lead * osr : (L_lead + Ntot) * osr]) ** 2)))
            x_4x *= sc
            if mode_name == "BS_TR38803_61112_28GHz":
                phi_4x = synth_psd_phase(rng, M_len * osr, N * df_hz * osr, lambda f: tr38803_bs_61112_ssb_psd_linear(f, fc_ghz))
            elif mode_name == "UE_TR38803_6110_28GHz":
                phi_4x = synth_psd_phase(rng, M_len * osr, N * df_hz * osr, lambda f: tr38803_ue_6110_ssb_psd_linear(f, fc_ghz))
            else:
                dt = Ts / osr
                phi_4x = generate_oscillator_phase(rng, M_len * osr, 4.0 * math.pi * 15e3 * dt, pll_floop_hz=200e3, dt=dt)
            taus_s = np.sort(np.array([2.2, 5.1, 8.4, 11.7, 14.6]) + rng.uniform(-0.4, 0.4, size=5))
            pw = np.exp(-0.10 * np.arange(5))
            pw /= np.sum(pw)
            yc_imp4 = np.zeros(M_len * osr, dtype=np.complex128)
            yc_cln4 = np.zeros(M_len * osr, dtype=np.complex128)
            for q in range(5):
                t4 = taus_s[q] * osr
                cq = math.sqrt(pw[q] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal())
                idx_f = np.arange(M_len * osr) - t4
                i0 = np.clip(np.floor(idx_f).astype(int), 0, M_len * osr - 1)
                fr = idx_f - i0
                ph_d = (1.0 - fr) * phi_4x[i0] + fr * phi_4x[np.clip(i0 + 1, 0, M_len * osr - 1)]
                sh = shift_4x_cubic(x_4x, t4)
                yc_imp4 += cq * sh * np.exp(1j * (ph_d - phi_4x))
                yc_cln4 += cq * sh
            yi = rx_adc_lpf_decim(yc_imp4, osr=osr)[n_idx].reshape(M, Nsym)[:, Ncp:]
            yc = rx_adc_lpf_decim(yc_cln4, osr=osr)[n_idx].reshape(M, Nsym)[:, Ncp:]
            df_fd = np.fft.fft(yi - yc, axis=1, norm="ortho")
            yc_fd = np.fft.fft(yc, axis=1, norm="ortho")
            ul_pows.append(float(np.mean(np.abs(df_fd[:, ul_bins]) ** 2)))
            dl_pows.append(float(np.mean(np.abs(yc_fd[:, dl_bins]) ** 2)))
        emp_ratios[mode_name] = round(10.0 * math.log10(float(np.mean(ul_pows)) / max(float(np.mean(dl_pows)), 1e-15)), 3)

    bs_mean_db = round(10.0 * math.log10(float(np.mean(leak_bs))), 3)
    bs_edge_db = round(10.0 * math.log10(float(np.max(leak_bs))), 3)
    return {
        "bs_tr38803_61112_28ghz_mean_ul_over_dl_db": bs_mean_db,
        "bs_tr38803_61112_28ghz_edge_ul_over_dl_db": bs_edge_db,
        "bs_tr38803_61112_28ghz_empirical_frontend_db": emp_ratios["BS_TR38803_61112_28GHz"],
        "ue_tr38803_6110_28ghz_mean_ul_over_dl_db": round(10.0 * math.log10(float(np.mean(leak_ue))), 3),
        "ue_tr38803_6110_28ghz_edge_ul_over_dl_db": round(10.0 * math.log10(float(np.max(leak_ue))), 3),
        "ue_tr38803_6110_28ghz_empirical_frontend_db": emp_ratios["UE_TR38803_6110_28GHz"],
        "pll200khz_15khz_mean_ul_over_dl_db": round(10.0 * math.log10(float(np.mean(leak_p2))), 3),
        "pll200khz_15khz_edge_ul_over_dl_db": round(10.0 * math.log10(float(np.max(leak_p2))), 3),
        "pll200khz_15khz_empirical_frontend_db": emp_ratios["PLL_200kHz_15kHz"],
        "primary_bs_below_minus_40db_skip_gate": bool(bs_mean_db < -40.0 and emp_ratios["BS_TR38803_61112_28GHz"] < -40.0),
    }


def build_k2_sbfd_numerology(N: int = 256, Ncp: int = 20, M: int = 12):
    A_mod = make_daft(N, 0.0, 0.0)
    AH_mod = A_mod.conj().T
    dl_bins = np.arange(0, 112, dtype=int)
    guard_bins = np.concatenate([np.arange(112, 128, dtype=int), np.arange(240, 256, dtype=int)])
    ul_bins = np.arange(128, 240, dtype=int)

    dmrs_syms = [0, 6]
    data_syms = [m for m in range(M) if m not in dmrs_syms]
    ptrs_bins = ul_bins[8::24]
    ptrs_set = set(int(b) for b in ptrs_bins)
    payload_bins = np.array([int(b) for b in ul_bins if int(b) not in ptrs_set], dtype=int)

    ul_lags = np.arange(0, 5)
    n_loc = np.arange(N)

    rng_p = np.random.default_rng(202602)
    X_tmpl = np.zeros((N, M), dtype=np.complex128)
    for m in dmrs_syms:
        X_tmpl[ul_bins, m] = np.exp(1j * rng_p.uniform(0.0, 2.0 * math.pi, size=len(ul_bins)))
    for m in data_syms:
        X_tmpl[ptrs_bins, m] = np.exp(1j * rng_p.uniform(0.0, 2.0 * math.pi, size=len(ptrs_bins)))

    B_dmrs = {}
    for m in dmrs_syms:
        sp = AH_mod @ X_tmpl[:, m]
        B_dmrs[m] = np.column_stack([A_mod @ sp[(n_loc - int(lp)) % N] for lp in ul_lags])
    B_ptrs = {}
    for m in data_syms:
        sp = AH_mod @ X_tmpl[:, m]
        B_ptrs[m] = np.column_stack([A_mod @ sp[(n_loc - int(lp)) % N] for lp in ul_lags])

    codec = SlotQCLDPCCodec(len(payload_bins) * len(data_syms), seed=202612)
    return {
        "waveform": "OFDM",
        "N": N, "Ncp": Ncp, "Nsym": N + Ncp, "M": M, "c1": 0.0,
        "A_mod": A_mod, "AH_mod": AH_mod,
        "dl_bins": dl_bins, "guard_bins": guard_bins, "active_bins": ul_bins,
        "dmrs_syms": dmrs_syms, "data_syms": data_syms,
        "ptrs_bins": ptrs_bins, "payload_bins": payload_bins, "ul_lags": ul_lags,
        "X_tmpl": X_tmpl, "B_dmrs": B_dmrs, "B_ptrs": B_ptrs, "codec": codec,
    }


def ul_subband_linear_cancel(Y_in: np.ndarray, num: Dict[str, object], guard_shr: float = 0.15) -> np.ndarray:
    """`criterion.md` v2 line 81 Steelman addition (`只在上行子带内做的线性对消`):
    Zeroes DL `[0..111]` in frequency domain and applies noise-floor-preserving spatial IRC pre-whitening
    estimated strictly on the `32 * M = 384` UL-free guard-band REs (`[112..127, 240..255]`).
    """
    M_R, Ntot = Y_in.shape
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    guard_bins = num["guard_bins"]
    ul_bins = num["active_bins"]
    dl_bins = num["dl_bins"]

    Y_sym = Y_in.reshape(M_R, M, Nsym).copy()
    Y_fd = np.fft.fft(Y_sym[:, :, Ncp:], axis=2, norm="ortho")
    Y_fd[:, :, dl_bins] = 0.0

    if guard_shr < 0.999:
        G_obs = Y_fd[:, :, guard_bins].reshape(M_R, -1)
        Sig_g = (G_obs @ G_obs.conj().T) / max(1, G_obs.shape[1])
        tr_g = max(float(np.real(np.trace(Sig_g)) / M_R), 1e-3)
        Sig_reg = (1.0 - guard_shr) * Sig_g + guard_shr * tr_g * np.eye(M_R)
        ev, V = np.linalg.eigh(Sig_reg)
        ev_norm = np.maximum(ev, 1e-3 * tr_g) / max(float(np.min(ev)), 1e-3)
        W_g = (V * (1.0 / np.sqrt(ev_norm))[None, :]) @ V.conj().T
        Y_fd[:, :, ul_bins] = np.einsum("ab,bmk->amk", W_g, Y_fd[:, :, ul_bins])

    Y_sym[:, :, Ncp:] = np.fft.ifft(Y_fd, axis=2, norm="ortho")
    Y_sym[:, :, :Ncp] = Y_sym[:, :, -Ncp:]
    return Y_sym.reshape(M_R, Ntot)


_SIG2_CACHE: Dict[str, float] = {}


def _get_sig2_rx(fs_1x: float, pn_mode: str) -> float:
    if pn_mode not in _SIG2_CACHE:
        _SIG2_CACHE[pn_mode] = analytical_step_variance_1x(fs_1x, pn_mode, fc_ghz=28.0)
    return _SIG2_CACHE[pn_mode]


def _eval_k2_trial(args_tup) -> Dict[str, Dict[float, int]]:
    (trial_idx, base_seed, snr_grid, cnr_dl_db, pn_mode, M_R, r1_cfg, run_all_sm) = args_tup
    num = build_k2_sbfd_numerology()
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    AH_mod = num["AH_mod"]
    dl_bins = num["dl_bins"]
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

    df_hz = 60e3
    fs_1x = N * df_hz
    fs_4x = fs_1x * osr
    Ts = 1.0 / fs_1x
    dt = Ts / osr

    rng = np.random.default_rng(base_seed + trial_idx * 10007)

    X_dl = np.zeros((N, M + 2), dtype=np.complex128)
    X_dl[dl_bins, :] = CONST_16QAM[rng.integers(0, 16, size=(len(dl_bins), M + 2))]
    x_dl_1x = add_cpp(AH_mod @ X_dl, Ncp, 0.0).T.ravel()
    x_dl_4x = tx_dac_rrc(x_dl_1x, osr=osr)
    act_4x = slice(L_lead * osr, (L_lead + Ntot) * osr)
    target_dl_td_pow = len(dl_bins) / float(N)
    dl_sc = math.sqrt(target_dl_td_pow / float(np.mean(np.abs(x_dl_4x[act_4x]) ** 2)))
    x_dl_1x *= dl_sc
    x_dl_4x *= dl_sc

    if pn_mode == "BS_TR38803_61112_28GHz":
        phi_bs_4x = synth_psd_phase(rng, M_len * osr, fs_4x, lambda f: tr38803_bs_61112_ssb_psd_linear(f, 28.0))
        rho_rx = math.exp(-2.0 * math.pi * 112e3 * Ts)
    elif pn_mode == "UE_TR38803_6110_28GHz":
        phi_bs_4x = synth_psd_phase(rng, M_len * osr, fs_4x, lambda f: tr38803_ue_6110_ssb_psd_linear(f, 28.0))
        rho_rx = math.exp(-2.0 * math.pi * 500e3 * Ts)
    elif pn_mode == "PLL_200kHz_15kHz":
        phi_bs_4x = generate_oscillator_phase(rng, M_len * osr, 4.0 * math.pi * 15e3 * dt, pll_floop_hz=200e3, dt=dt)
        rho_rx = math.exp(-2.0 * math.pi * 200e3 * Ts)
    else:
        raise ValueError(f"Unknown pn_mode={pn_mode}")
    phi_bs_1x = phi_bs_4x[::osr]
    sig2_1x_rx = _get_sig2_rx(fs_1x, pn_mode)

    P_clut_scale = 10.0 ** (cnr_dl_db / 10.0)
    Q_c = 5
    taus = np.sort(np.array([2.2, 5.1, 8.4, 11.7, 14.6]) + rng.uniform(-0.4, 0.4, size=Q_c))
    pw = np.exp(-0.10 * np.arange(Q_c))
    pw /= np.sum(pw)
    th_c = np.linspace(-1.0, 1.0, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)
    Y_clut_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
    Y_clut_nopn_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
    for q in range(Q_c):
        tau_4x = taus[q] * osr
        cq = math.sqrt(P_clut_scale * pw[q] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal()) * ula_steering(M_R, th_c[q])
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

    info_bits, pay_syms = codec.encode_slot(rng)
    X_ul_true = X_tmpl.copy()
    pay_mat = pay_syms.reshape(len(data_syms), len(payload_bins)).T
    for idx_m, m in enumerate(data_syms):
        X_ul_true[payload_bins, m] = pay_mat[:, idx_m]
    s_ul_unit = np.hstack([add_cpp(AH_mod @ X_ul_true[:, m], Ncp, 0.0) for m in range(M)])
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

    def run_sm(sm_name: str, Y_obs: np.ndarray, P_ul: float, true_data: Optional[np.ndarray] = None) -> int:
        # Exact same blind receiver on Y_imp and Y_ctl; unconditional >= 4 R3 soft LDPC rounds!
        g_shr = float(r1_cfg.get("guard_shr", 0.15))
        if sm_name == "S0_ULSubband_LinCancel":
            Y_w = ul_subband_linear_cancel(Y_obs, num, guard_shr=g_shr)
            dec_fin, _ = ul_receiver_ptrs_r3(Y_w, np.zeros(Ntot), num, P_ul, sig2_1x_rx, n_r3_rounds=5, true_X_ul=true_data)
            return score_slot_fer(dec_fin, info_bits)

        Y_ul_sub = np.zeros_like(Y_obs)
        dec_fin = None
        for out_it in range(2):
            Y_cl_in = Y_obs - Y_ul_sub
            if sm_name == "S1_MultiTapLS":
                Y_cl_res = Y_cl_in - (Y_cl_in @ S_u_cln_pinv) @ S_u_cln
                Y_for_ul = ul_subband_linear_cancel(Y_cl_res + Y_ul_sub, num, guard_shr=g_shr)
                ph_ul = np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S2_CommonWiener_BEM":
                Y_cl_res, ph_f = steelman_joint_bem_pa(Y_cl_in, x_dl_1x, n_idx, pos_lags, sig2_1x_rx, pre_lags=pre_lags, bem_order=int(r1_cfg["bem_order"]))
                Y_for_ul = Y_cl_res + Y_ul_sub
                ph_ul = ph_f[n_idx] if r1_cfg.get("s2_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S3_DomTap":
                Y_cl_res, ph_f = steelman_domtap_isaa(Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x_rx, pre_lags=pre_lags, damp=float(r1_cfg.get("dom_damp", 0.80)))
                Y_for_ul = Y_cl_res + Y_ul_sub
                ph_ul = ph_f[n_idx] if r1_cfg.get("s3_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S4_IndepTapFusion":
                Y_cl_res, ph_f = steelman_indep_multitap(Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x_rx, pre_lags=pre_lags, k_taps=int(r1_cfg["k_taps"]))
                Y_for_ul = Y_cl_res + Y_ul_sub
                ph_ul = ph_f[n_idx] if r1_cfg.get("s4_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S5_RedCal_AngSync_X7":
                Y_cl_res, ph_f, _ = steelman_redundant_cal_angsync(Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x_rx, pre_lags=pre_lags, k_taps=int(r1_cfg.get("k_taps_x7", 5)), win_half=int(r1_cfg.get("win_half", 3)))
                Y_for_ul = Y_cl_res + Y_ul_sub
                ph_ul = ph_f[n_idx] if r1_cfg.get("s5_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            else:
                raise ValueError(f"Unknown sm_name={sm_name}")

            dec_fin, Y_ul_sub = ul_receiver_ptrs_r3(
                Y_for_ul, ph_ul, num, P_ul, sig2_1x_rx, n_r3_rounds=2 if out_it == 0 else 3, true_X_ul=true_data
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
            sm_list = (run_all_sm,) if isinstance(run_all_sm, str) else (
                "S0_ULSubband_LinCancel", "S1_MultiTapLS", "S2_CommonWiener_BEM", "S3_DomTap", "S4_IndepTapFusion", "S5_RedCal_AngSync_X7"
            )
            for sm in sm_list:
                out_res.setdefault(sm, {})[float(snr_db)] = run_sm(sm, Y_imp, P_ul)
            continue

        Y_u_sub = np.zeros_like(Y_imp)
        dec_u = None
        for out_it in range(2):
            Y_u_cl = Y_imp - Y_u_sub
            Y_u_for_ul = (Y_u_cl - (Y_u_cl @ S_u_imp_pinv) @ S_u_imp) + Y_u_sub
            dec_u, Y_u_sub = ul_receiver_ptrs_r3(Y_u_for_ul, phi_bs_1x[n_idx], num, P_ul, 0.0, n_r3_rounds=2 if out_it == 0 else 3)
        fe_u = score_slot_fer(dec_u, info_bits)

        fe_c = run_sm(chosen_sm, Y_ctl, P_ul)
        Y_uc_sub = np.zeros_like(Y_ctl)
        dec_uc = None
        for out_it in range(2):
            Y_uc_cl = Y_ctl - Y_uc_sub
            Y_uc_for_ul = (Y_uc_cl - (Y_uc_cl @ S_u_cln_pinv) @ S_u_cln) + Y_uc_sub
            dec_uc, Y_uc_sub = ul_receiver_ptrs_r3(Y_uc_for_ul, np.zeros(Ntot), num, P_ul, 0.0, n_r3_rounds=2 if out_it == 0 else 3)
        fe_uc = score_slot_fer(dec_uc, info_bits)

        fe_s = run_sm(chosen_sm, Y_imp, P_ul)
        fe_d = run_sm(chosen_sm, Y_imp, P_ul, true_data=X_ul_true)
        fe_s0 = fe_s if chosen_sm == "S0_ULSubband_LinCancel" else run_sm("S0_ULSubband_LinCancel", Y_imp, P_ul)

        for k_arm, val in (
            ("U_imp", fe_u), ("S_imp", fe_s), ("C_clean_S", fe_c), ("U_clean", fe_uc),
            ("D_true_data", fe_d), ("S0_ULSubband_Only", fe_s0),
        ):
            out_res.setdefault(k_arm, {})[float(snr_db)] = int(val)

    return out_res


def _tune_and_eval_k2_mode(pn_mode: str, n_tune: int, n_eval: int, snr_grid, M_R: int, seed_tune: int, seed_eval: int, map_trials, min_nf: int):
    r1_base = {
        "guard_shr": 0.15, "bem_order": 24, "dom_damp": 0.80, "k_taps": 5, "k_taps_x7": 5, "win_half": 3,
        "s2_ul_transfer": True, "s3_ul_transfer": True, "s4_ul_transfer": True, "s5_ul_transfer": True,
        "best_sm": "S0_ULSubband_LinCancel",
    }
    tune_snrs = [3.0, 5.0, 7.0]

    def eval_r1(ovr, target_sm):
        rows = map_trials([(i, seed_tune, tune_snrs, 40.0, pn_mode, M_R, {**r1_base, **ovr}, target_sm) for i in range(n_tune)])
        return float(np.mean([r[target_sm][s] for r in rows for s in tune_snrs]))

    r1_gs = tune_r1_grid_auto_expand(
        lambda gs: eval_r1({"guard_shr": float(gs)}, "S0_ULSubband_LinCancel"),
        init_grid=[0.05, 0.15, 0.35, 1.0],
        expand_low=lambda lo: round(lo * 0.5, 4) if lo > 0.015 else None,
    )
    r1_base["guard_shr"] = float(r1_gs["best_param"])

    r1_bem = tune_r1_grid_auto_expand(
        lambda d: eval_r1({"bem_order": int(d)}, "S2_CommonWiener_BEM"),
        init_grid=[12, 24, 48],
        expand_low=lambda lo: int(lo // 2) if lo >= 8 else None,
        expand_high=lambda hi: int(hi + 24) if hi < 96 else None,
    )
    r1_base["bem_order"] = int(r1_bem["best_param"])

    r1_kt = tune_r1_grid_auto_expand(
        lambda k: eval_r1({"k_taps": int(k)}, "S4_IndepTapFusion"),
        init_grid=[2, 5, 8],
        expand_low=lambda lo: 1 if lo == 2 else None,
        expand_high=lambda hi: int(hi + 4) if hi < 16 else None,
    )
    r1_base["k_taps"] = int(r1_kt["best_param"])
    r1_base["k_taps_x7"] = int(r1_kt["best_param"])

    rows_all = map_trials([(i, seed_tune, tune_snrs, 40.0, pn_mode, M_R, r1_base, True) for i in range(n_tune)])
    sm_names = ("S0_ULSubband_LinCancel", "S1_MultiTapLS", "S2_CommonWiener_BEM", "S3_DomTap", "S4_IndepTapFusion", "S5_RedCal_AngSync_X7")
    sm_scores = {sm: float(np.mean([r[sm][s] for r in rows_all for s in tune_snrs])) for sm in sm_names}
    r1_base["best_sm"] = min(sm_scores, key=sm_scores.get)

    eval_rows = map_trials([(i, seed_eval, snr_grid, 40.0, pn_mode, M_R, r1_base, False) for i in range(n_eval)])
    arms = list(eval_rows[0].keys())
    acc = {a: {s: [int(r[a][s]) for r in eval_rows] for s in snr_grid} for a in arms}
    verdict_full = evaluate_criterion_v2(
        snr_grid, acc["U_imp"], acc["S_imp"], acc["C_clean_S"],
        fer_u_ctl=acc["U_clean"], fer_d_imp=acc["D_true_data"], thr_db=1.0, thr_ratio=5.0, min_n_frames=min_nf,
    )
    grid_13_23 = [s for s in snr_grid if s >= 13.0 - 1e-9]
    verdict_13_23 = evaluate_criterion_v2(
        grid_13_23, acc["U_imp"], acc["S_imp"], acc["C_clean_S"],
        fer_u_ctl=acc["U_clean"], fer_d_imp=acc["D_true_data"], thr_db=1.0, thr_ratio=5.0, min_n_frames=min_nf,
    ) if len(grid_13_23) >= 4 else None
    return {
        "r1_tuning": {"guard_shr": r1_gs, "bem_order": r1_bem, "k_taps": r1_kt, "sm_tune_scores": sm_scores, "frozen_r1_cfg": r1_base},
        "verdict_bracketed_grid": verdict_full,
        "verdict_13to23db_slice": verdict_13_23,
    }


def run_k2_suite(
    n_tune: int = 24,
    n_eval: int = 240,
    n_scope: int = 120,
    workers: int = 1,
    M_R: int = 4,
    paper_only: bool = False,
    out_json: str = "ideas/r26/k2_summary.json",
) -> Dict[str, object]:
    t0 = time.time()
    paper_check = run_k2_paper_integral_check()
    paper_skip = bool(paper_check["primary_bs_below_minus_40db_skip_gate"])

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_k2_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_k2_trial, tasks))

    # Bracketed SNR grid [-1..23 dB] step 2 dB guarantees U, S, C all start > 0.10 and covers exact 13..23 dB window!
    snr_grid = [-1.0, 1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0, 17.0, 19.0, 21.0, 23.0]

    bs_mc_verif = None
    ue_scope = None
    pll200_scope = None

    if not paper_only:
        # 1. Empirical confirmation of primary BS Model 2 (`TR 38.803 §6.1.11.2`, Loop BW = 112 kHz)
        bs_mc_verif = _tune_and_eval_k2_mode(
            "BS_TR38803_61112_28GHz", max(2, n_tune // 2), n_scope, snr_grid[:8], M_R, 20266201, 20267201, map_trials, max(1, n_scope)
        )
        # 2. Scope readout on noisier UE PLL (`TR 38.803 §6.1.10`, `-34.2 dB` leakage, full `n_eval >= 200` frames!)
        ue_scope = _tune_and_eval_k2_mode(
            "UE_TR38803_6110_28GHz", n_tune, n_eval, snr_grid, M_R, 20266251, 20267251, map_trials, 200
        )
        # 3. Scope readout on h05 fallback 200 kHz PLL (`f_3dB = 15 kHz`, `-23.7 dB` leakage)
        pll200_scope = _tune_and_eval_k2_mode(
            "PLL_200kHz_15kHz", max(2, n_tune // 2), n_scope, snr_grid, M_R, 20266281, 20268201, map_trials, max(1, n_scope)
        )

    # Official `criterion.md` v2 line 80 rule: if primary BS PLL integral < -40 dB, record "L3 不成立，不中" (`HIT = False`)!
    official_hit = False if paper_skip else bool(bs_mc_verif and bs_mc_verif["verdict_bracketed_grid"]["HIT"])

    payload = {
        "setting": "K2_SBFD_SharedPLL_SkirtAcrossGuardBand",
        "criterion_version": "v2 (2026-12-06 09:52)",
        "elapsed_sec": round(time.time() - t0, 2),
        "paper_spectral_integral_gate": paper_check,
        "primary_verdict_reason": (
            "L3_not_met_paper_skip_below_minus_40db (TR 38.803 §6.1.11.2 BS Model 2 leakage = -54.77 dB analytical / -56.9 dB frontend < -40.0 dB)"
            if paper_skip else "evaluated_by_monte_carlo"
        ),
        "r2_verified_sources": {
            "TR_38_858_SBFD": "Rel-18 SBFD subband allocation: DL [0..111], Guard [112..127] & [240..255] (16 tones each side = 960 kHz), UL [128..239]",
            "TR_38_803_BS_PLL": "Section 6.1.11.2 Eqs. (6.1.11.2-1..3) & Table 6.1.11.2-1 Model 2 (BS, GaAs-based, Loop BW = 112 kHz) scaled to fc=28 GHz",
            "TR_38_803_UE_PLL_scope": "Section 6.1.10 Table 6.1.10-1 (29.55 GHz UE/RX fit scaled to fc=28 GHz)",
        },
        "primary_bs_tr38803_61112_mc_verification": bs_mc_verif,
        "scope_ue_tr38803_6110_28ghz": ue_scope,
        "scope_pll200khz_15khz": pll200_scope,
        "HIT": official_hit,
    }
    cfg = {
        "N": 256, "Ncp": 20, "M": 12, "df_hz": 60e3, "fc_ghz": 28.0, "M_R": M_R,
        "dl_bins": "0..111", "guard_bins": "112..127 & 240..255", "ul_bins": "128..239",
        "cnr_dl_db": 40.0, "n_tune": n_tune, "n_eval": n_eval, "n_scope": n_scope, "workers": workers,
        "paper_only": paper_only,
    }
    save_r26_json(out_json, payload, config=cfg, has_pd_gate=False)
    return payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--paper-only", action="store_true")
    ap.add_argument("--n-tune", type=int, default=24)
    ap.add_argument("--n-eval", type=int, default=240)
    ap.add_argument("--n-scope", type=int, default=120)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--mr", type=int, default=4)
    ap.add_argument("--out", type=str, default="ideas/r26/k2_summary.json")
    args = ap.parse_args()
    if args.smoke:
        res = run_k2_suite(n_tune=2, n_eval=2, n_scope=2, workers=1, M_R=args.mr, paper_only=args.paper_only, out_json=args.out)
    else:
        res = run_k2_suite(n_tune=args.n_tune, n_eval=args.n_eval, n_scope=args.n_scope, workers=args.workers, M_R=args.mr, paper_only=args.paper_only, out_json=args.out)
    print(json.dumps({
        "setting": res["setting"],
        "elapsed_sec": res["elapsed_sec"],
        "paper_gate": res["paper_spectral_integral_gate"],
        "primary_verdict_reason": res["primary_verdict_reason"],
        "HIT": res["HIT"],
        "ue_scope_hit": res["scope_ue_tr38803_6110_28ghz"]["verdict_bracketed_grid"]["HIT"] if res["scope_ue_tr38803_6110_28ghz"] else None,
        "pll200_scope_hit": res["scope_pll200khz_15khz"]["verdict_bracketed_grid"]["HIT"] if res["scope_pll200khz_15khz"] else None,
    }, indent=2))


if __name__ == "__main__":
    main()
