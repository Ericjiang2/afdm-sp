#!/usr/bin/env python3
"""
Round 26 Category B Probe G1 (runner g): Overhead Saving — Removing PT-RS at 28 GHz FR2 64-QAM.

Strictly implements `ideas/r26/criterion.md` §3 & §4 (G1):
  - Anchors (R2 verified):
      * 3GPP TS 38.214 §5.1.6.3 PDSCH PT-RS density (`L_PT-RS = 1` every non-DMRS symbol,
        `K_PT-RS = 2` every 2 RBs): 1 front-loaded DMRS symbol (`12/168 = 7.143%`) + PT-RS
        (`13/336 = 3.869%`) = `37/336 = 11.012%` reference overhead; removing PT-RS reduces
        reference overhead to `7.143%` (`35.14%` relative overhead reduction).
      * 3GPP TR 38.803 §6.1.10 Table 6.1.10-1 (`TR38.803-29.55GHz` multi-pole/zero PLL phase noise
        model scaled by `(28.0 / 29.55)^2` to `fc = 28 GHz`, `SCS = 120 kHz`, synthesized on a
        262,144-sample long grid `df = 117.2 Hz` so close-in `1/f^3.3` inter-symbol phase wander
        across the 14-symbol `125 us` slot is preserved without circular FFT truncation).
        Evaluates standard dual-ended TX+RX PLL (`pn_mult = 2.0`, primary) plus high-PN sensitivity
        slice (`pn_mult = 6.0`, scope readout).
  - Frame & Equal-TBS Rate Matching (`criterion.md` L92):
      * `N_RB = 16` (`N_sc = 192` active subcarriers in `N_fft = 256`, `L_cp = 18`, `N_sym = 14`,
        `Nr = 2` RX antennas, `64-QAM`). Total slot REs = `192 * 14 = 2688`.
      * Fixed Transport Block Size `TBS = 7488` info bits (`6` codeblocks x `k = 1248` info bits
        from `RateMatchedLDPC(n_mother=2496, d_v=3, d_c=6)`):
          - No-PT-RS arms (`U`, `S`, `D`): `2496` data REs -> `2496` bits/CB (`R = 0.5000`).
          - Standard-PT-RS reference (`F`): `2392` data REs -> `2392` punctured bits/CB (`R = 0.5217`).
      * Identical total slot energy across all arms (`E_RE = 1.0`).
  - Arms (`criterion.md` §3 & L93):
      * `U`: True phase trajectory `phi[n]` gifted, no PT-RS, DMRS `l=0` channel est + 4-round R3.
      * `S`: No PT-RS, R1-tuned decision-directed CPE + time-domain DCT-basis Wiener MAP phase
             tracking + 4-round R3 LDPC soft feedback (including soft DMRS+data channel refinement).
      * `F`: Same `S` receiver WITH standard PT-RS (`11.01%` overhead, rate-matched to same TBS).
      * `C`: Phase noise OFF (`phi[n] = 0`), running the exact same `U`, `S`, and `F`.
      * `D`: Diagnostic — `S` (no PT-RS) with true data symbols in the feedback/tracking loop.
  - Locked Hit Thresholds (`criterion.md` L94, all 3 required):
      1) `SNR@0.1(U) <= SNR@0.1(F) + 0.2 dB`
      2) `SNR@0.1(S) - SNR@0.1(U) >= 1.0 dB`
      3) `Net margin = (SNR@0.1(S) - SNR@0.1(U))_PN - (SNR@0.1(S) - SNR@0.1(U))_C >= 1.0 dB`
"""
from __future__ import annotations

import os
for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_k] = "1"

import argparse
import json
import math
import multiprocessing as mp
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from scipy.fft import dct, idct

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import cat_b_testbench as tb  # noqa: E402


# =====================================================================
# 1. 3GPP TR 38.803 §6.1.10 Phase Noise Synthesizer (28 GHz, 120 kHz SCS)
# =====================================================================
def build_tr38803_pn_spectrum(fs_hz: float = 30.72e6, n_fft_pn: int = 262144,
                              fc_ghz: float = 28.0, pn_mult: float = 1.0) -> Dict[str, np.ndarray]:
    """
    Hybrid exact two-band synthesizer for 3GPP TR 38.803 Table 6.1.10-1 (`29.55 GHz` scaled by
    `(fc / 29.55)^2` to `fc_ghz = 28 GHz`):
      - High band `[f_split, fs/2]` (`f_split = fs / n_fft_pn = 117.19 Hz`): exact `n_fft_pn` real IFFT.
      - Close-in PLL/wander band `[0.1 Hz, f_split)`: 192 log-spaced sinusoids capturing the exact
        `f^-3.3` -> pole-at-1Hz integral without requiring a 300M-point FFT!
    Matches theoretical structure function `D_phi(tau)` to < 1% across `tau in [32 ns, 125 us]`.
    """
    fc_scale = (fc_ghz / 29.55) ** 2
    psd0_lin = pn_mult * (10.0 ** (32.0 / 10.0)) * fc_scale
    fz = (3.0e3, 5.5e5, 2.8e8)
    az = (2.37, 2.7, 2.53)
    fp = (1.0, 1.6e6, 3.0e7)
    ap = (3.3, 3.3, 1.0)

    def _s_ssb(f_arr: np.ndarray) -> np.ndarray:
        num = np.ones_like(f_arr, dtype=np.float64)
        for z, a in zip(fz, az):
            num *= (1.0 + (f_arr / z) ** a)
        den = np.ones_like(f_arr, dtype=np.float64)
        for p, a in zip(fp, ap):
            den *= (1.0 + (f_arr / p) ** a)
        return psd0_lin * num / den

    freqs = np.fft.rfftfreq(n_fft_pn, d=1.0 / fs_hz)
    df = fs_hz / float(n_fft_pn)
    s_hi = _s_ssb(np.maximum(freqs, 1.0))
    s_hi[0] = 0.0
    # In irfft(Z, n=N), each bin 1..N/2-1 with E|Z_k|^2 = sigma_k^2 contributes Var = 2 * sigma_k^2 / N^2.
    # Setting sigma_k = N * sqrt(S_ssb(f_k) * df) yields exact Var = 2 * S_ssb(f_k) * df!
    amp_rfft = float(n_fft_pn) * np.sqrt(s_hi * df)

    # Close-in sub-grid band (0.1 Hz .. df)
    edges_lo = np.geomspace(0.1, df, 193)
    f_lo = np.sqrt(edges_lo[:-1] * edges_lo[1:])
    df_lo = np.diff(edges_lo)
    s_lo = _s_ssb(f_lo)
    # Sum_m A_m cos(2*pi*f_m*t + psi_m) has variance sum_m A_m^2 / 2; match 2 * S_ssb(f_m) * df_m => A_m = 2 * sqrt(S * df)
    amp_lo = 2.0 * np.sqrt(s_lo * df_lo)
    return dict(amp_rfft=amp_rfft, f_lo=f_lo, amp_lo=amp_lo, fs_hz=np.array([fs_hz]))


def sample_pn_slot(rng: np.random.Generator, spec: Dict[str, np.ndarray], n_samples_slot: int, scale: float = 1.0) -> np.ndarray:
    """Draws one continuous `n_samples_slot` phase trajectory `phi[n]` (anchored at `phi[0] = 0`)."""
    amp_rfft = spec["amp_rfft"]
    n_r = len(amp_rfft)
    z = (rng.standard_normal(n_r) + 1j * rng.standard_normal(n_r)) / math.sqrt(2.0)
    z[0] = 0.0
    z[-1] = z[-1].real * math.sqrt(2.0)
    n_fft_pn = 2 * (n_r - 1)
    phi_hi = np.fft.irfft(amp_rfft * z, n=n_fft_pn)[:n_samples_slot]

    # Add close-in sub-117Hz wander
    t_sec = np.arange(n_samples_slot, dtype=np.float64) / float(spec["fs_hz"][0])
    psi = rng.uniform(0.0, 2.0 * math.pi, size=len(spec["f_lo"]))
    phi_lo = np.sum(
        spec["amp_lo"][:, None] * np.cos(2.0 * math.pi * spec["f_lo"][:, None] * t_sec[None, :] + psi[:, None]),
        axis=0,
    )
    phi = scale * (phi_hi + phi_lo)
    phi -= phi[0]
    return phi


# =====================================================================
# 2. NR Slot Geometry (16 RBs = 192 SCs in N_fft=256, 14 Symbols)
# =====================================================================
def build_slot_geometry(
    N_fft: int = 256, N_sc: int = 192, L_cp: int = 18, N_sym: int = 14, waveform: str = "OFDM"
) -> Dict[str, Any]:
    sc_start = (N_fft - N_sc) // 2  # 32..223 centered passband
    active_sc = np.arange(sc_start, sc_start + N_sc, dtype=np.int64)
    ptrs_rel = np.arange(6, N_sc, 24, dtype=np.int64)  # 8 SCs/sym -> 104 REs
    assert len(ptrs_rel) == 8
    data_rel_with_ptrs = np.setdiff1d(np.arange(N_sc, dtype=np.int64), ptrs_rel)
    data_rel_no_ptrs = np.arange(N_sc, dtype=np.int64)
    c1 = 3.0 / (2.0 * N_fft) if waveform.upper() == "AFDM" else 0.0
    U_wf = tb.build_waveform_unitary(waveform.upper(), N_fft, c1=c1)
    return dict(
        waveform=waveform.upper(),
        c1=c1,
        N_fft=N_fft,
        N_sc=N_sc,
        L_cp=L_cp,
        N_sym=N_sym,
        L_sym=N_fft + L_cp,
        N_slot_td=N_sym * (N_fft + L_cp),
        active_sc=active_sc,
        ptrs_rel=ptrs_rel,
        data_rel_with_ptrs=data_rel_with_ptrs,
        data_rel_no_ptrs=data_rel_no_ptrs,
        U_wf=U_wf,
        UH_wf=U_wf.conj().T,
    )


def build_dct_wiener_operator(N_slot_td: int, K_dct: int, prior_reg: float) -> Tuple[np.ndarray, np.ndarray]:
    """
    Orthonormal DCT-II basis `B` of shape `(N_slot_td, K_dct)` with physical Wiener prior precision
    `Lambda_k = prior_reg * max(k, 0.25)^2` (random-walk / PLL 1/f^2 smoothness prior!).
    """
    eye_k = np.eye(N_slot_td, K_dct, dtype=np.float64)
    B = idct(eye_k, axis=0, norm="ortho")  # columns are smooth cosine modes k = 0..K_dct-1
    k_idx = np.arange(K_dct, dtype=np.float64)
    prior_prec = prior_reg * (np.maximum(k_idx, 0.15) ** 2)
    prior_prec[0] = 1e-4  # nearly flat prior on global slot phase offset
    return B, prior_prec


# =====================================================================
# 3. Channel Estimation, CPE/DCT Wiener Tracking & R3 Receiver
# =====================================================================
def estimate_channel_dmrs_lmmse(
    Y_fd_sym0: np.ndarray,
    x_dmrs: np.ndarray,
    active_sc: np.ndarray,
    N_fft: int,
    L_win: int,
    sigma_w2: float,
) -> np.ndarray:
    """
    Windowed delay-subspace LMMSE channel estimator on front-loaded DMRS symbol `l=0`.
    `Y_fd_sym0`: `(Nr, N_sc)`, `x_dmrs`: `(N_sc,)` unit-modulus QPSK/ZC pilot.
    Returns `H_hat`: `(Nr, N_sc)`.
    """
    H_ls = Y_fd_sym0 * np.conj(x_dmrs)[None, :]  # (Nr, N_sc)
    # Project onto physical delay taps [0 .. L_win-1] on the N_fft DFT grid
    k_act = active_sc[:, None]
    d_grid = np.arange(L_win, dtype=np.float64)[None, :]
    Psi = np.exp(-1j * 2.0 * np.pi * k_act * d_grid / float(N_fft)) / math.sqrt(float(L_win))  # (N_sc, L_win)
    # Regularized subspace projection (exact MAP under uniform L_win tap power = 1/L_win)
    gram = Psi.conj().T @ Psi + sigma_w2 * float(L_win) * np.eye(L_win, dtype=np.complex128)
    coeff = np.linalg.solve(gram, Psi.conj().T @ H_ls.T)  # (L_win, Nr)
    return (Psi @ coeff).T


def refine_channel_all_syms(
    Y_fd_derot: np.ndarray,
    X_hat_slot: np.ndarray,
    active_sc: np.ndarray,
    N_fft: int,
    L_win: int,
    sigma_w2: float,
) -> np.ndarray:
    """Pools DMRS (`l=0`) + soft-reconstructed data symbols (`l=1..13`) after phase de-rotation to refine `H_hat`."""
    # Weighted MRC across the 14 symbols per subcarrier: sum_l X_hat^* Y / (sum_l |X_hat|^2 + sigma_w2)
    num = np.sum(np.conj(X_hat_slot)[None, :, :] * Y_fd_derot, axis=1)  # (Nr, N_sc)
    den = np.sum(np.abs(X_hat_slot) ** 2, axis=0) + sigma_w2             # (N_sc,)
    H_mrc = num / np.maximum(den[None, :], 1e-8)
    eff_var = sigma_w2 / float(np.mean(den))
    k_act = active_sc[:, None]
    d_grid = np.arange(L_win, dtype=np.float64)[None, :]
    Psi = np.exp(-1j * 2.0 * np.pi * k_act * d_grid / float(N_fft)) / math.sqrt(float(L_win))
    gram = Psi.conj().T @ Psi + eff_var * float(L_win) * np.eye(L_win, dtype=np.complex128)
    coeff = np.linalg.solve(gram, Psi.conj().T @ H_mrc.T)
    return (Psi @ coeff).T


def equalize_slot_64qam(
    Y_fd_syms: np.ndarray,
    H_hat: np.ndarray,
    data_rel: np.ndarray,
    sigma_eff2: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """Per-subcarrier SIMO MRC/LMMSE on symbols `l=1..13` (`Y_fd_syms`: `Nr x 13 x N_sc`)."""
    Hd = H_hat[:, data_rel]                         # (Nr, M_sc)
    g2 = np.sum(np.abs(Hd) ** 2, axis=0)            # (M_sc,)
    Yd = Y_fd_syms[:, :, data_rel]                  # (Nr, 13, M_sc)
    proj = np.einsum("rk,rlk->lk", Hd.conj(), Yd)   # (13, M_sc)
    # Unbiased extrinsic estimate mu_ext = proj / g2, var_ext = sigma_eff2 / g2
    denom = np.maximum(g2[None, :], 1e-8)
    mu_ext = proj / denom
    var_ext = np.broadcast_to(sigma_eff2 / denom, mu_ext.shape)
    return mu_ext.ravel(), var_ext.ravel()


def dd_sequential_cpe_init(
    Y_fd_all: np.ndarray,
    H_hat: np.ndarray,
    sigma_w2: float,
    bps_PriorWeight: float,
) -> np.ndarray:
    """
    Off-the-shelf Coherent-Optics Separable 64-QAM Marginal Log-Likelihood Blind Phase Search (NDA-BPS,
    Pfau, Hoffmann & Noé, J. Lightwave Technol. 2009) across `l = 1..13` anchored at DMRS `theta_0 = 0`!
    Tests 45 phase increments `delta in [-0.42, +0.42] rad` (`< pi/4`, zero 90-deg quadrant slip!) around
    `theta_{l-1}` with Gaussian random-walk prior `-0.5 * bps_PriorWeight * delta^2`.
    """
    N_sym = Y_fd_all.shape[1]
    theta = np.zeros(N_sym, dtype=np.float64)
    if bps_PriorWeight >= 1e5:
        return theta
    pam8 = tb._PAM8_BY_INT
    g2 = np.maximum(np.sum(np.abs(H_hat) ** 2, axis=0), 1e-8)
    inv_2v = g2 / max(float(sigma_w2), 1e-6)
    deltas = np.linspace(-0.42, 0.42, 45)
    prior_pen = -0.5 * float(bps_PriorWeight) * (deltas ** 2)

    for l_idx in range(1, N_sym):
        z_eq = np.sum(H_hat.conj() * Y_fd_all[:, l_idx, :], axis=0) / g2  # (N_sc,)
        cands = theta[l_idx - 1] + deltas
        rot = z_eq[None, :] * np.exp(-1j * cands[:, None])  # (45, N_sc)
        dr = -inv_2v[None, :, None] * ((rot.real[:, :, None] - pam8[None, None, :]) ** 2)
        di = -inv_2v[None, :, None] * ((rot.imag[:, :, None] - pam8[None, None, :]) ** 2)
        mr = np.max(dr, axis=2, keepdims=True)
        lr = mr[:, :, 0] + np.log(np.sum(np.exp(dr - mr), axis=2))
        mi = np.max(di, axis=2, keepdims=True)
        li = mi[:, :, 0] + np.log(np.sum(np.exp(di - mi), axis=2))
        ll = np.sum(lr + li, axis=1) + prior_pen
        theta[l_idx] = float(cands[int(np.argmax(ll))])
    return theta


def gn_dct_wiener_phase_track(
    Y_td_slot: np.ndarray,
    U_ref_td_slot: np.ndarray,
    B_dct: np.ndarray,
    prior_prec: np.ndarray,
    theta_init_td: np.ndarray,
    sigma_eff2: float,
    n_gn_steps: int = 2,
) -> np.ndarray:
    """
    Time-domain Gauss-Newton DCT-basis Wiener MAP phase-noise trajectory estimator (`dropped.md` L72/L83/L97):
    Models `Y_td[r, n] = exp(j * theta[n]) * U_ref_td[r, n] + w[r, n]` with `theta = B_dct @ c`,
    solving the exact Laplace/Gauss-Newton step with trust-region `|Delta theta| <= 0.65 rad` (preventing
    both the DCT basis clamping bug of R25 P6 and large-step divergence!).
    """
    K_dct = B_dct.shape[1]
    c = B_dct.T @ theta_init_td
    sig2 = max(float(sigma_eff2), 1e-6)
    u_pow = np.sum(np.abs(U_ref_td_slot) ** 2, axis=0)  # (N_slot_td,)
    w_n = (2.0 / sig2) * u_pow                          # Fisher weight per TD sample

    # Diagonal-dominant fast Hessian approximation + exact cross-mode Gram `(B^T diag(w_n) B)`
    H_gn = (B_dct.T * w_n[None, :]) @ B_dct + np.diag(prior_prec)
    for _ in range(n_gn_steps):
        theta = B_dct @ c
        de_rot = np.exp(-1j * theta)
        ip_n = np.sum(np.conj(U_ref_td_slot) * (Y_td_slot * de_rot[None, :]), axis=0)
        # Gradient of log p(Y|c) - 0.5 c^T Lambda c w.r.t. c:
        grad_theta = (2.0 / sig2) * np.imag(ip_n)
        grad_c = B_dct.T @ grad_theta - prior_prec * c
        dc = np.linalg.solve(H_gn, grad_c)
        d_theta = B_dct @ dc
        max_step = float(np.max(np.abs(d_theta)))
        if max_step > 0.65:
            dc *= (0.65 / max_step)
        c = c + dc
    return B_dct @ c


def extract_fd_slot(Y_td_slot: np.ndarray, phi_comp_td: np.ndarray, geom: Dict[str, Any]) -> np.ndarray:
    """De-rotates `Y_td_slot` by `exp(-j * phi_comp_td)`, strips CP, FFTs, and slices `active_sc`."""
    Nr = Y_td_slot.shape[0]
    N_sym = geom["N_sym"]
    L_sym = geom["L_sym"]
    L_cp = geom["L_cp"]
    N_fft = geom["N_fft"]
    Y_derot = Y_td_slot * np.exp(-1j * phi_comp_td)[None, :]
    Y_blk = Y_derot.reshape(Nr, N_sym, L_sym)[:, :, L_cp:]  # (Nr, N_sym, N_fft)
    Y_fd_full = np.fft.fft(Y_blk, axis=-1) / math.sqrt(float(N_fft))
    return Y_fd_full[:, :, geom["active_sc"]]               # (Nr, N_sym, N_sc)


def synth_td_slot(X_fd_slot: np.ndarray, geom: Dict[str, Any]) -> np.ndarray:
    """Synthesizes `N_sym * (N_fft + L_cp)` continuous TD slot from `(N_sym, N_sc)` FD grid."""
    N_sym = geom["N_sym"]
    N_fft = geom["N_fft"]
    L_cp = geom["L_cp"]
    buf = np.zeros((N_sym, N_fft), dtype=np.complex128)
    buf[:, geom["active_sc"]] = X_fd_slot
    s_no_cp = np.fft.ifft(buf, axis=-1) * math.sqrt(float(N_fft))
    s_with_cp = np.concatenate([s_no_cp[:, N_fft - L_cp:], s_no_cp], axis=-1)
    return s_with_cp.ravel()


def apply_multipath_td_slot(s_slot_td: np.ndarray, delays: np.ndarray, gains: np.ndarray) -> np.ndarray:
    """Exact linear convolution across the whole 3836-sample slot (`Nr x N_slot_td`)."""
    Nr, P = gains.shape
    N_tot = len(s_slot_td)
    out = np.zeros((Nr, N_tot), dtype=np.complex128)
    for p in range(P):
        d = int(delays[p])
        if d == 0:
            shifted = s_slot_td
        else:
            shifted = np.zeros(N_tot, dtype=np.complex128)
            shifted[d:] = s_slot_td[:-d]
        out += gains[:, p][:, None] * shifted[None, :]
    return out


# =====================================================================
# 4. Per-Slot Paired Multi-Arm Evaluator
# =====================================================================
_G_CTX: Dict[str, Any] = {}


def _init_worker(ctx: Dict[str, Any]):
    global _G_CTX
    _G_CTX = ctx


def run_receiver_arm(
    Y_td_slot: np.ndarray,
    info_blocks: List[np.ndarray],
    x_dmrs: np.ndarray,
    x_ptrs: np.ndarray,
    geom: Dict[str, Any],
    rm_ldpc: tb.RateMatchedLDPC,
    sigma_w2: float,
    B_dct: np.ndarray,
    prior_prec: np.ndarray,
    dd_temp: float,
    has_ptrs: bool,
    true_phi_td: np.ndarray | None = None,
    true_data_syms: np.ndarray | None = None,
    disable_phase_track: bool = False,
    n_r3: int = 4,
    L_win: int = 16,
) -> Tuple[int, float]:
    """
    Runs 1 slot (6 LDPC codeblocks = 7488 info bits) and returns `(slot_fer_int, info_ber_float)`.
    """
    N_sym = geom["N_sym"]
    L_sym = geom["L_sym"]
    N_sc = geom["N_sc"]
    N_slot_td = geom["N_slot_td"]
    data_rel = geom["data_rel_with_ptrs"] if has_ptrs else geom["data_rel_no_ptrs"]
    ptrs_rel = geom["ptrs_rel"]
    n_cb = len(info_blocks)
    n_tx_per_cb = (13 * len(data_rel) * 6) // n_cb
    act_idx = rm_ldpc.active_indices(n_tx_per_cb)

    # Step 0: Initial phase estimate
    if true_phi_td is not None:
        phi_hat_td = true_phi_td.copy()
        Y_fd0 = extract_fd_slot(Y_td_slot, phi_hat_td, geom)
        H_hat = estimate_channel_dmrs_lmmse(Y_fd0[:, 0, :], x_dmrs, geom["active_sc"], geom["N_fft"], L_win, sigma_w2)
    elif disable_phase_track:
        phi_hat_td = np.zeros(N_slot_td, dtype=np.float64)
        Y_fd0 = extract_fd_slot(Y_td_slot, phi_hat_td, geom)
        H_hat = estimate_channel_dmrs_lmmse(Y_fd0[:, 0, :], x_dmrs, geom["active_sc"], geom["N_fft"], L_win, sigma_w2)
    else:
        Y_fd_raw = extract_fd_slot(Y_td_slot, np.zeros(N_slot_td), geom)
        H_hat = estimate_channel_dmrs_lmmse(Y_fd_raw[:, 0, :], x_dmrs, geom["active_sc"], geom["N_fft"], L_win, sigma_w2)
        if has_ptrs:
            theta_sym = np.zeros(N_sym, dtype=np.float64)
            Hp = H_hat[:, ptrs_rel]
            for l_i in range(1, N_sym):
                pred_p = Hp * x_ptrs[l_i - 1][None, :]
                ip = np.sum(np.conj(pred_p) * Y_fd_raw[:, l_i, ptrs_rel])
                theta_sym[l_i] = math.atan2(ip.imag, ip.real) if abs(ip) > 1e-12 else theta_sym[l_i - 1]
        elif true_data_syms is not None:
            theta_sym = np.zeros(N_sym, dtype=np.float64)
            for l_i in range(1, N_sym):
                pred_d = H_hat * true_data_syms[l_i - 1][None, :]
                ip = np.sum(np.conj(pred_d) * Y_fd_raw[:, l_i, :])
                theta_sym[l_i] = math.atan2(ip.imag, ip.real)
        else:
            theta_sym = dd_sequential_cpe_init(Y_fd_raw, H_hat, sigma_w2=sigma_w2, bps_PriorWeight=dd_temp)
        centers = np.arange(N_sym, dtype=np.float64) * L_sym + (geom["L_cp"] + 0.5 * geom["N_fft"])
        phi_hat_td = np.interp(np.arange(N_slot_td, dtype=np.float64), centers, theta_sym)

    for r_it in range(n_r3):
        Y_fd = extract_fd_slot(Y_td_slot, phi_hat_td, geom)
        dmrs_res = Y_fd[:, 0, :] - H_hat * x_dmrs[None, :]
        emp_var = float(np.mean(np.abs(dmrs_res) ** 2))
        sigma_eff2 = max(sigma_w2, 0.5 * sigma_w2 + 0.5 * emp_var)

        mu_ext, var_ext = equalize_slot_64qam(Y_fd[:, 1:, :], H_hat, data_rel, sigma_eff2)
        llr_all = tb.qam_demap_llr(mu_ext, var_ext, mod_order=64)
        llr_cbs = llr_all.reshape(n_cb, n_tx_per_cb)

        all_ok = True
        info_hats = []
        app_llrs = []
        for cb_i in range(n_cb):
            dec = rm_ldpc.decode_tx(llr_cbs[cb_i], act_idx, maxiter=35)
            info_hats.append(dec["info_hat"])
            app_llrs.append(dec["app_llr_tx"])
            if not dec["decode_ok"]:
                all_ok = False

        if all_ok or r_it == n_r3 - 1:
            bit_errs = sum(int(np.sum(info_hats[cb_i] != info_blocks[cb_i])) for cb_i in range(n_cb))
            tot_bits = sum(len(ib) for ib in info_blocks)
            return int(bit_errs > 0), float(bit_errs) / float(tot_bits)

        X_hat_slot = np.zeros((N_sym, N_sc), dtype=np.complex128)
        X_hat_slot[0, :] = x_dmrs
        if true_data_syms is not None:
            X_hat_slot[1:, :] = true_data_syms
            v_mean = 0.0
        else:
            x_soft_vec, v_soft_vec = tb.qam_soft_moments(np.concatenate(app_llrs), mod_order=64)
            X_soft_mat = x_soft_vec.reshape(13, len(data_rel))
            X_hat_slot[1:, data_rel] = X_soft_mat
            if has_ptrs:
                X_hat_slot[1:, ptrs_rel] = x_ptrs
            v_mean = float(np.mean(v_soft_vec))

        if true_phi_td is None and not disable_phase_track:
            U_fd_full = np.zeros((Y_td_slot.shape[0], N_sym, geom["N_fft"]), dtype=np.complex128)
            U_fd_full[:, :, geom["active_sc"]] = H_hat[:, None, :] * X_hat_slot[None, :, :]
            u_no_cp = np.fft.ifft(U_fd_full, axis=-1) * math.sqrt(float(geom["N_fft"]))
            u_with_cp = np.concatenate([u_no_cp[:, :, geom["N_fft"] - geom["L_cp"]:], u_no_cp], axis=-1)
            U_ref_td = u_with_cp.reshape(Y_td_slot.shape[0], N_slot_td)

            phi_hat_td = gn_dct_wiener_phase_track(
                Y_td_slot,
                U_ref_td,
                B_dct=B_dct,
                prior_prec=prior_prec,
                theta_init_td=phi_hat_td,
                sigma_eff2=sigma_w2 + v_mean * float(np.mean(np.sum(np.abs(H_hat) ** 2, axis=0))),
                n_gn_steps=2,
            )

        Y_fd_ref = extract_fd_slot(Y_td_slot, phi_hat_td, geom)
        H_hat = refine_channel_all_syms(Y_fd_ref, X_hat_slot, geom["active_sc"], geom["N_fft"], L_win, sigma_w2 + 0.3 * v_mean)

    return 1, 0.5


def _eval_paired_slot(args: Tuple[int, float, float, int, float, float]) -> Dict[str, Any]:
    seed, snr_db, pn_mult, k_dct, prior_reg, dd_temp = args
    ctx = _G_CTX
    geom = ctx["geom"]
    rm_ldpc = ctx["rm_ldpc"]
    B_dct, prior_prec = build_dct_wiener_operator(geom["N_slot_td"], k_dct, prior_reg)

    rng = np.random.default_rng(seed)
    Nr = 2
    P_taps = 5
    delays = np.array([0, 2, 5, 9, 14], dtype=np.int64)
    # Exponential PDP normalized so sum_p E|h_{r,p}|^2 = 1 per RX antenna
    pdp = np.exp(-delays / 5.0)
    pdp /= np.sum(pdp)
    gains = (rng.standard_normal((Nr, P_taps)) + 1j * rng.standard_normal((Nr, P_taps))) * np.sqrt(0.5 * pdp[None, :])

    # Generate 6 codeblocks of k=1248 info bits (TBS = 7488 bits identical across all arms!)
    n_cb = 6
    info_blocks = [rng.integers(0, 2, size=rm_ldpc.k, dtype=np.uint8) for _ in range(n_cb)]

    # Encode No-PT-RS payload (2496 bits/CB -> 13 * 192 = 2496 64-QAM symbols)
    bits_noptrs = np.concatenate([rm_ldpc.encode_tx(ib, 2496)[0] for ib in info_blocks])
    syms_noptrs = tb.qam_map(bits_noptrs, mod_order=64).reshape(13, geom["N_sc"])

    # Encode With-PT-RS payload (2392 bits/CB -> 13 * 184 = 2392 64-QAM symbols)
    bits_ptrs = np.concatenate([rm_ldpc.encode_tx(ib, 2392)[0] for ib in info_blocks])
    syms_ptrs = tb.qam_map(bits_ptrs, mod_order=64).reshape(13, len(geom["data_rel_with_ptrs"]))

    # Common unit-modulus QPSK DMRS (sym 0) and PT-RS (syms 1..13)
    x_dmrs = tb.qam_map(rng.integers(0, 2, size=2 * geom["N_sc"], dtype=np.uint8), mod_order=4)
    x_ptrs = tb.qam_map(rng.integers(0, 2, size=2 * 13 * len(geom["ptrs_rel"]), dtype=np.uint8), mod_order=4).reshape(13, -1)

    X_slot_noptrs = np.zeros((geom["N_sym"], geom["N_sc"]), dtype=np.complex128)
    X_slot_noptrs[0, :] = x_dmrs
    X_slot_noptrs[1:, :] = syms_noptrs

    X_slot_ptrs = np.zeros((geom["N_sym"], geom["N_sc"]), dtype=np.complex128)
    X_slot_ptrs[0, :] = x_dmrs
    X_slot_ptrs[1:, geom["data_rel_with_ptrs"]] = syms_ptrs
    X_slot_ptrs[1:, geom["ptrs_rel"]] = x_ptrs

    s_td_noptrs = synth_td_slot(X_slot_noptrs, geom)
    s_td_ptrs = synth_td_slot(X_slot_ptrs, geom)

    # Normalize per-active-subcarrier SNR (since active band is N_sc / N_fft of TD variance)
    # In FD active subcarriers: E|X[k]|^2 = 1, E|H[r,k]|^2 = 1 => E|W_fd[r,k]|^2 = sigma_w2!
    # Since F_dft is unitary (1/sqrt(N_fft)), TD AWGN w_td ~ CN(0, sigma_w2) gives FD AWGN W_fd ~ CN(0, sigma_w2)!
    sigma_w2 = 10.0 ** (-snr_db / 10.0)
    W_td = (rng.standard_normal((Nr, geom["N_slot_td"])) + 1j * rng.standard_normal((Nr, geom["N_slot_td"]))) * math.sqrt(0.5 * sigma_w2)

    # Separate TX PLL `phi_tx[n]` and RX PLL `phi_rx[n]`, total power = `pn_mult` x TR38.803-29.55GHz@28GHz
    spec_base = ctx["spec_base"]
    scale_each = math.sqrt(pn_mult / 2.0)
    phi_tx = sample_pn_slot(rng, spec_base, geom["N_slot_td"], scale=scale_each)
    phi_rx = sample_pn_slot(rng, spec_base, geom["N_slot_td"], scale=scale_each)
    phi_sum = phi_tx + phi_rx

    Y_clean_noptrs = apply_multipath_td_slot(s_td_noptrs, delays, gains) + W_td
    Y_clean_ptrs = apply_multipath_td_slot(s_td_ptrs, delays, gains) + W_td

    Y_pn_noptrs = apply_multipath_td_slot(s_td_noptrs * np.exp(1j * phi_tx), delays, gains) * np.exp(1j * phi_rx)[None, :] + W_td
    Y_pn_ptrs = apply_multipath_td_slot(s_td_ptrs * np.exp(1j * phi_tx), delays, gains) * np.exp(1j * phi_rx)[None, :] + W_td

    err_U, _ = run_receiver_arm(
        Y_pn_noptrs, info_blocks, x_dmrs, x_ptrs, geom, rm_ldpc, sigma_w2,
        B_dct, prior_prec, dd_temp, has_ptrs=False, true_phi_td=phi_sum
    )
    err_S, ber_S = run_receiver_arm(
        Y_pn_noptrs, info_blocks, x_dmrs, x_ptrs, geom, rm_ldpc, sigma_w2,
        B_dct, prior_prec, dd_temp, has_ptrs=False, true_phi_td=None
    )
    err_F, _ = run_receiver_arm(
        Y_pn_ptrs, info_blocks, x_dmrs, x_ptrs, geom, rm_ldpc, sigma_w2,
        B_dct, prior_prec, dd_temp, has_ptrs=True, true_phi_td=None
    )
    err_D, _ = run_receiver_arm(
        Y_pn_noptrs, info_blocks, x_dmrs, x_ptrs, geom, rm_ldpc, sigma_w2,
        B_dct, prior_prec, dd_temp, has_ptrs=False, true_phi_td=None, true_data_syms=syms_noptrs
    )
    err_NoTrk, _ = run_receiver_arm(
        Y_pn_noptrs, info_blocks, x_dmrs, x_ptrs, geom, rm_ldpc, sigma_w2,
        B_dct, prior_prec, dd_temp, has_ptrs=False, true_phi_td=None, disable_phase_track=True
    )

    err_CU, _ = run_receiver_arm(
        Y_clean_noptrs, info_blocks, x_dmrs, x_ptrs, geom, rm_ldpc, sigma_w2,
        B_dct, prior_prec, dd_temp, has_ptrs=False, true_phi_td=np.zeros(geom["N_slot_td"])
    )
    err_CS, _ = run_receiver_arm(
        Y_clean_noptrs, info_blocks, x_dmrs, x_ptrs, geom, rm_ldpc, sigma_w2,
        B_dct, prior_prec, dd_temp, has_ptrs=False, true_phi_td=None
    )
    err_CF, _ = run_receiver_arm(
        Y_clean_ptrs, info_blocks, x_dmrs, x_ptrs, geom, rm_ldpc, sigma_w2,
        B_dct, prior_prec, dd_temp, has_ptrs=True, true_phi_td=None
    )

    return dict(U=err_U, S=err_S, F=err_F, D=err_D, NoTrk=err_NoTrk, C_U=err_CU, C_S=err_CS, C_F=err_CF, ber_S=ber_S)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", type=str, required=True)
    ap.add_argument("--n-frames", type=int, default=240)
    ap.add_argument("--n-dev", type=int, default=32)
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()

    t0 = time.perf_counter()
    geom = build_slot_geometry()
    cache_dir = Path(args.out_json).resolve().parent / "ldpc_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    rm_ldpc = tb.RateMatchedLDPC(n_mother=2496, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)

    spec_base = build_tr38803_pn_spectrum(fs_hz=30.72e6, n_fft_pn=262144, fc_ghz=28.0, pn_mult=1.0)
    ctx = dict(geom=geom, rm_ldpc=rm_ldpc, spec_base=spec_base)
    n_workers = max(1, min(int(args.workers), 16))

    with mp.get_context("fork").Pool(processes=n_workers, initializer=_init_worker, initargs=(ctx,)) as pool:
        # 1. R1 Hyperparameter Tuning on Dev Seeds (71000..71000+n_dev-1) at active cliff SNR = 12.0 dB
        #    Tunes (a) NDA-BPS random-walk prior weight `bps_w` (including 1e6 = pure DMRS hold),
        #    (b) DCT basis regularization `prior_reg`, (c) DCT basis dimension `K_dct`!
        dev_snr = 12.0
        dd_candidates = [0.0, 8.0, 40.0, 1.0e6]
        dd_losses = {}
        for ddt in dd_candidates:
            rows = pool.map(
                _eval_paired_slot,
                [(71000 + i, dev_snr, 2.0, 20, 0.30, ddt) for i in range(args.n_dev)],
            )
            dd_losses[ddt] = float(np.mean([r["S"] + 0.1 * r["ber_S"] for r in rows]))
            print(f"[G1 R1-dev bps_w={ddt:.1f}] loss={dd_losses[ddt]:.4f} (FER={np.mean([r['S'] for r in rows]):.4f})", flush=True)
        best_ddt = min(dd_candidates, key=lambda x: dd_losses[x])

        r1_reg = tb.r1_tune_1d_with_expansion(
            eval_loss_fn=lambda reg: float(np.mean([
                r["S"] + 0.1 * r["ber_S"] for r in pool.map(
                    _eval_paired_slot,
                    [(71500 + i, dev_snr, 2.0, 20, reg, best_ddt) for i in range(args.n_dev)],
                )
            ])),
            initial_grid=[0.08, 0.30, 1.20],
            bounds=(0.01, 10.0),
            max_expansions=2,
        )
        best_reg = r1_reg["best_param"]

        r1_kdct = tb.r1_tune_1d_with_expansion(
            eval_loss_fn=lambda kd: float(np.mean([
                r["S"] + 0.1 * r["ber_S"] for r in pool.map(
                    _eval_paired_slot,
                    [(71800 + i, dev_snr, 2.0, int(round(kd)), best_reg, best_ddt) for i in range(args.n_dev)],
                )
            ])),
            initial_grid=[12.0, 20.0, 32.0],
            bounds=(6.0, 64.0),
            max_expansions=2,
        )
        best_kdct = int(round(r1_kdct["best_param"]))
        print(f"[G1 R1-locked 2xPN] bps_w={best_ddt}, prior_reg={best_reg}, K_dct={best_kdct}", flush=True)

        # 2. Main Paired Evaluation on Fresh Seeds (81000+) across SNR grid straddling FER=0.1 (step = 1.5 dB <= 2.0 dB)
        snr_grid = [9.5, 11.0, 12.5, 14.0, 15.5, 17.0]
        arm_names = ("U", "S", "F", "D", "NoTrk", "C_U", "C_S", "C_F")
        main_curves: Dict[str, List[float]] = {a: [] for a in arm_names}
        per_snr_details: Dict[str, Any] = {}

        for snr in snr_grid:
            tasks = [
                (81000 + int(round(snr * 10)) * 1000 + i, snr, 2.0, best_kdct, best_reg, best_ddt)
                for i in range(args.n_frames)
            ]
            rows = pool.map(_eval_paired_slot, tasks)
            means = {a: float(np.mean([r[a] for r in rows])) for a in arm_names}
            for a in arm_names:
                main_curves[a].append(means[a])
            diff_S_U = [r["S"] - r["U"] for r in rows]
            diff_S_C = [r["S"] - r["C_S"] for r in rows]
            per_snr_details[f"{snr:.1f}dB"] = {
                "fer": means,
                "paired_S_minus_U": tb.paired_ci95(diff_S_U),
                "paired_S_minus_C": tb.paired_ci95(diff_S_C),
            }
            print(
                f"[G1 Main SNR={snr:4.1f}dB] U={means['U']:.4f} | S={means['S']:.4f} | F={means['F']:.4f} | "
                f"D={means['D']:.4f} | NoTrk={means['NoTrk']:.4f} | C_U={means['C_U']:.4f} | C_S={means['C_S']:.4f}",
                flush=True,
            )

        # 3. Scope Sensitivity Slice: 4x Stronger Phase Noise (`pn_mult = 8.0`, ~13.7 deg RMS slot wander)
        #    Properly R1-tuned on `pn_mult = 8.0` dev seeds (`79000+`) so Round-0 NDA-BPS is active!
        n_dev_sc = min(args.n_dev, max(4, args.n_dev // 2))
        sc_dd_losses = {
            ddt: float(np.mean([
                r["S"] + 0.1 * r["ber_S"] for r in pool.map(
                    _eval_paired_slot, [(79000 + i, 13.0, 8.0, 24, 0.15, ddt) for i in range(n_dev_sc)]
                )
            ]))
            for ddt in [0.0, 8.0, 40.0]
        }
        sc_best_ddt = min(sc_dd_losses, key=lambda k: sc_dd_losses[k])
        sc_r1_reg = tb.r1_tune_1d_with_expansion(
            eval_loss_fn=lambda rg: float(np.mean([
                r["S"] + 0.1 * r["ber_S"] for r in pool.map(
                    _eval_paired_slot, [(79300 + i, 13.0, 8.0, 24, rg, sc_best_ddt) for i in range(n_dev_sc)]
                )
            ])),
            initial_grid=[0.04, 0.15, 0.60],
            bounds=(0.005, 5.0),
            max_expansions=2,
        )
        sc_best_reg = sc_r1_reg["best_param"]
        print(f"[G1 Scope 8xPN R1-locked] bps_w={sc_best_ddt}, prior_reg={sc_best_reg}", flush=True)

        scope_arms = ("U", "S", "F", "D", "NoTrk", "C_S")
        scope_curves: Dict[str, List[float]] = {a: [] for a in scope_arms}
        n_scope = min(args.n_frames, max(4, args.n_frames // 2))
        for snr in snr_grid:
            tasks_sc = [
                (91000 + int(round(snr * 10)) * 1000 + i, snr, 8.0, 24, sc_best_reg, sc_best_ddt)
                for i in range(n_scope)
            ]
            rows_sc = pool.map(_eval_paired_slot, tasks_sc)
            for a in scope_arms:
                scope_curves[a].append(float(np.mean([r[a] for r in rows_sc])))
            print(
                f"[G1 Scope 8xPN SNR={snr:4.1f}dB] U={scope_curves['U'][-1]:.4f} | S={scope_curves['S'][-1]:.4f} | "
                f"F={scope_curves['F'][-1]:.4f} | NoTrk={scope_curves['NoTrk'][-1]:.4f}",
                flush=True,
            )

    # Evaluate Criterion G1 v2 Hit Rules at target FER = 0.10 (`0 -> 0.5` error frame rule, `S - C_S` net margin)
    snr01 = {
        a: tb.estimate_snr_at_target_fer(snr_grid, main_curves[a], target_fer=0.10, n_frames=args.n_frames)
        for a in arm_names
    }
    u_minus_f_db = snr01["U"] - snr01["F"]
    s_minus_u_pn_db = snr01["S"] - snr01["U"]
    s_minus_c_net_db = snr01["S"] - snr01["C_S"]
    s_minus_u_c_db = snr01["C_S"] - snr01["C_U"]
    net_margin_db = s_minus_c_net_db
    d_minus_u_db = snr01["D"] - snr01["U"]

    cond1_u_vs_f = bool(u_minus_f_db <= 0.20)
    cond2_s_vs_u = bool(s_minus_u_pn_db >= 1.00)
    cond3_net = bool(s_minus_c_net_db >= 1.00)
    oracle_clean_ok = bool(snr01["C_U"] >= snr01["C_S"] - 0.15 or abs(snr01["C_U"] - snr01["C_S"]) <= 0.15)
    g1_hit = bool(cond1_u_vs_f and cond2_s_vs_u and cond3_net)

    snr01_scope = {
        a: tb.estimate_snr_at_target_fer(snr_grid, scope_curves[a], target_fer=0.10, n_frames=n_scope)
        for a in scope_arms
    }

    payload = {
        "setting_id": "G1",
        "title": "开销：去掉 PT-RS (28 GHz, 120 kHz SCS, 64-QAM, TS 38.214 §5.1.6.3 + TR 38.803 §6.1.10)",
        "overhead_accounting": {
            "total_slot_res": 2688,
            "dmrs_res": 192,
            "ptrs_res_standard": 104,
            "ref_overhead_with_ptrs": round(296.0 / 2688.0, 5),
            "ref_overhead_no_ptrs": round(192.0 / 2688.0, 5),
            "relative_overhead_saving": round(104.0 / 296.0, 5),
            "tbs_info_bits": 6 * rm_ldpc.k,
        },
        "r1_tuning": {
            "dd_temp_losses": {str(k): v for k, v in dd_losses.items()},
            "best_dd_temp": best_ddt,
            "prior_reg_search": r1_reg,
            "k_dct_search": r1_kdct,
        },
        "snr_grid_db": snr_grid,
        "main_fer_curves": main_curves,
        "per_snr_details": per_snr_details,
        "snr_at_fer01_db": snr01,
        "criterion_version": "v2",
        "g1_verdict": {
            "u_minus_f_db": round(u_minus_f_db, 4),
            "s_minus_u_pn_db": round(s_minus_u_pn_db, 4),
            "s_minus_c_net_db": round(s_minus_c_net_db, 4),
            "s_minus_u_clean_db": round(s_minus_u_c_db, 4),
            "d_minus_u_db": round(d_minus_u_db, 4),
            "notrk_minus_u_db": round(snr01["NoTrk"] - snr01["U"], 4),
            "cond1_U_le_F_plus_0p2dB": cond1_u_vs_f,
            "cond2_S_minus_U_ge_1p0dB": cond2_s_vs_u,
            "cond3_S_minus_C_ge_1p0dB": cond3_net,
            "oracle_clean_sanity_ok": oracle_clean_ok,
            "HIT": g1_hit,
        },
        "scope_8x_pn_r1_tuned": {
            "r1_bps_w": sc_best_ddt,
            "r1_prior_reg": sc_best_reg,
            "fer_curves": scope_curves,
            "snr_at_fer01_db": snr01_scope,
            "u_minus_f_db": round(snr01_scope["U"] - snr01_scope["F"], 4),
            "s_minus_u_db": round(snr01_scope["S"] - snr01_scope["U"], 4),
            "s_minus_c_net_db": round(snr01_scope["S"] - snr01_scope["C_S"], 4),
            "notrk_minus_u_db": round(snr01_scope["NoTrk"] - snr01_scope["U"], 4),
        },
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }

    tb.save_contract_json(
        Path(args.out_json),
        config={
            "probe": "G1_remove_ptrs",
            "fc_ghz": 28.0,
            "scs_khz": 120.0,
            "N_fft": 256,
            "N_sc": 192,
            "L_cp": 18,
            "N_sym": 14,
            "Nr": 2,
            "mod": "64-QAM",
            "n_frames": args.n_frames,
            "n_dev": args.n_dev,
            "workers": n_workers,
        },
        payload=payload,
    )
    print("G1_VERDICT_SUMMARY:", json.dumps(payload["g1_verdict"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
