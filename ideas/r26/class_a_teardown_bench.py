#!/usr/bin/env python3
"""Round 26 Class-A (甲类) Three-Line Teardown Testbed (`runner-k`).

Scope (Round 26 Prompt & Dispatch):
  Class 甲: Fast-varying hidden state mixed across multiple propagation delays without
  a dedicated reference loop, optionally subject to a realistic hardware/calibration
  floor (e.g. -25 dB).

Mandatory Three-Line (+ Two-Stage) Architecture:
  - Line 1 (`Oracle_TrueState_SameCE` & `Oracle_Full`):
      Gifted exact fast-varying hidden state trajectory (preserving thermal noise,
      ADC quantization, post-DPD PA EVM, and realistic `cal_floor_db` ~ -25 dB; never
      subtracting sample thermal noise), paired with the same pilot/blind channel
      estimator (`Oracle_TrueState_SameCE`) and known-channel reference (`Oracle_Full`).
  - Line 2 (`Equipped_Steelman_Pool`):
      R1 auto-boundary-expanding hyperparameter tuning on disjoint `tune` split +
      R3 soft coded symbol decision-directed feedback + cross-domain off-the-shelf
      standard tools:
        1. `SM1_ECA_DPSS_R3`     : Multi-lag FIR/ECA + spatial SMI whitening + slow-time
                                   Slepian/DPSS projection (template-matched on radar!) + R3.
        2. `SM2_JointBEM_PA_R3`  : Li-Masmoudi-Le-Ngoc (TVT'18) / Tasin (2026) linear+cubic
                                   basis + orthonormal DCT-II phase BEM (phase trust region) + R3.
        3. `SM3_DomTap_ISAA_R3`  : Keskin (TSP'23) dominant-lag banded phase deconvolution + R3.
        4. `SM4_IndepMultiTap_R3`: Independent multi-lag deconvolution + slope-aligned power
                                   fusion (R1 `k_taps` auto-expands past grid boundary) + R3.
        5. `SM5_RedCal_AngSync_R3`: Cross-domain Radio Interferometry Redundant-Lag Calibration
                                   & Singer (2011) Hermitian Banded Angular Synchronization + R3.
        6. `SM6_PCI_KLT_R3`      : Cross-domain Radar Kirsteins-Tufts Principal-Component Inverse
                                   (PCI) / KLT subspace whitening (template-matched) + R3.
  - Line 3 (`CleanControl_SameEst`, Contract 1):
      Unimpaired fast hardware state (`CleanHW_SameEst`) and/or zero multi-delay strong
      interference (`NoInterf_SameEst`), running the EXACT SAME blind/semi-blind channel
      and data estimator on paired RNG streams. Net headroom requires clearing threshold
      BOTH vs `BestSteelman` AND net of `Line3`.
  - Line 3b (`Stage1Gifted_Textbook`, Contract 2 hook):
      For any two-stage candidate (`Stage 1` calibration/state -> `Stage 2` backend),
      gifts `Stage 1` output directly to the unmodified textbook backend.

Contract 4 Enforcement:
  - Every saved JSON automatically injects `_argv` and `_config`.
  - Every script with a detection-rate (`Pd @ equal Pfa`) gate stores raw per-trial
    test statistics (`T_H0_cal`, `T_H0_val`, `T_H1`) for every evaluated radar arm.
"""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import argparse
import json
import math
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.linalg import solve_banded, solveh_banded, solve_triangular
from scipy.signal.windows import dpss


# =============================================================================
# 1. Waveforms (AFDM / CP-OFDM / DFT-s-OFDM), Continuous 4x-OSR RRC & Codecs
# =============================================================================

def make_rrc_filter(osr: int = 4, beta: float = 0.22, span_sym: int = 8) -> np.ndarray:
    t = np.arange(-span_sym * osr, span_sym * osr + 1, dtype=np.float64) / osr
    h = np.zeros_like(t)
    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            h[i] = 1.0 - beta + 4.0 * beta / math.pi
        elif abs(abs(4.0 * beta * ti) - 1.0) < 1e-9:
            h[i] = (beta / math.sqrt(2.0)) * (
                (1.0 + 2.0 / math.pi) * math.sin(math.pi / (4.0 * beta))
                + (1.0 - 2.0 / math.pi) * math.cos(math.pi / (4.0 * beta))
            )
        else:
            num = math.sin(math.pi * ti * (1.0 - beta)) + 4.0 * beta * ti * math.cos(math.pi * ti * (1.0 + beta))
            den = math.pi * ti * (1.0 - (4.0 * beta * ti) ** 2)
            h[i] = num / den
    h *= np.kaiser(len(h), 6.0)
    h /= np.sqrt(np.sum(h ** 2))
    return h


H_RRC_4X = make_rrc_filter(osr=4, beta=0.22, span_sym=8)
RRC_DELAY_4X = (len(H_RRC_4X) - 1) // 2


def tx_dac_rrc(x_1x: np.ndarray, osr: int = 4) -> np.ndarray:
    h = H_RRC_4X if osr == 4 else make_rrc_filter(osr=osr)
    d = (len(h) - 1) // 2
    up = np.zeros(len(x_1x) * osr, dtype=np.complex128)
    up[::osr] = x_1x * math.sqrt(osr)
    y_full = np.convolve(up, h, mode="full")
    return y_full[d : d + len(up)]


def rx_adc_lpf_decim(y_4x: np.ndarray, osr: int = 4) -> np.ndarray:
    h = H_RRC_4X if osr == 4 else make_rrc_filter(osr=osr)
    d = (len(h) - 1) // 2
    z_full = np.convolve(y_4x, h, mode="full") / math.sqrt(osr)
    return z_full[d : d + len(y_4x) : osr]


def shift_4x_cubic(sig_4x: np.ndarray, tau_4x: float) -> np.ndarray:
    L = len(sig_4x)
    x_pad = np.pad(sig_4x, (4, 4), mode="constant")
    pos = np.arange(L, dtype=np.float64) - tau_4x + 4.0
    i1 = np.clip(np.floor(pos).astype(int), 1, L + 5)
    f = pos - np.floor(pos)
    p0, p1, p2, p3 = x_pad[i1 - 1], x_pad[i1], x_pad[i1 + 1], x_pad[i1 + 2]
    return p1 + 0.5 * f * (
        (p2 - p0) + f * ((2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) + f * (3.0 * (p1 - p2) + p3 - p0))
    )


def make_daft(N: int, c1: float, c2: float) -> np.ndarray:
    n = np.arange(N, dtype=np.float64)
    L1 = np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2))
    L2 = np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    return (L2[:, None] * F) * L1[None, :]


def add_cpp(s_td: np.ndarray, N_cp: int, c1: float) -> np.ndarray:
    """Prepend exact chirp-periodic prefix (reduces to standard CP when c1 == 0).
    s_td: shape (N,) or (N, M). Returns shape (N + N_cp,) or (N + N_cp, M).
    """
    N = s_td.shape[0]
    n_pre = np.arange(-N_cp, 0, dtype=np.float64)
    phase = np.exp(-1j * 2.0 * np.pi * c1 * (N ** 2 + 2.0 * N * n_pre))
    if s_td.ndim == 1:
        return np.concatenate([s_td[N - N_cp :] * phase, s_td])
    return np.vstack([s_td[N - N_cp :, :] * phase[:, None], s_td])


def cpp_lag_factor(n_arr: np.ndarray, lag: int, N: int, c1: float) -> np.ndarray:
    res = np.ones(len(n_arr), dtype=np.complex128)
    low = (n_arr - lag) < 0
    high = (n_arr - lag) >= N
    if np.any(low):
        res[low] = np.exp(-1j * 2.0 * np.pi * c1 * (N ** 2 + 2.0 * N * (n_arr[low] - lag)))
    if np.any(high):
        res[high] = np.exp(+1j * 2.0 * np.pi * c1 * (N ** 2 + 2.0 * N * (n_arr[high] - lag - N)))
    return res


def ula_steering(M_ant: int, theta_rad: float) -> np.ndarray:
    return np.exp(1j * np.pi * np.arange(M_ant, dtype=np.float64) * math.sin(theta_rad))


def quantize_adc(Y: np.ndarray, n_bits: int = 12, clip_sigma: float = 3.8) -> np.ndarray:
    if n_bits >= 16:
        return Y.copy()
    rms = np.sqrt(np.mean(np.abs(Y) ** 2, axis=-1, keepdims=True) / 2.0) + 1e-12
    vmax = clip_sigma * rms
    q_levels = 2 ** (n_bits - 1)
    step = vmax / q_levels

    def q_real(u: np.ndarray) -> np.ndarray:
        u_c = np.clip(u, -vmax, vmax - step)
        return (np.floor(u_c / step) + 0.5) * step

    return q_real(Y.real) + 1j * q_real(Y.imag)


def build_qam_constellation(M_qam: int = 16) -> Tuple[np.ndarray, np.ndarray]:
    if M_qam == 4:
        pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128) / math.sqrt(2.0)
        bits = np.array([[0, 0], [0, 1], [1, 0], [1, 1]], dtype=np.int8)
        return pts, bits
    if M_qam == 16:
        pam = np.array([-3.0, -1.0, 3.0, 1.0]) / math.sqrt(10.0)
        pts = np.zeros(16, dtype=np.complex128)
        bits = np.zeros((16, 4), dtype=np.int8)
        for ic in range(16):
            b0, b1, b2, b3 = (ic >> 3) & 1, (ic >> 2) & 1, (ic >> 1) & 1, ic & 1
            bits[ic] = [b0, b1, b2, b3]
            pts[ic] = pam[2 * b0 + b1] + 1j * pam[2 * b2 + b3]
        return pts, bits
    if M_qam == 64:
        gray8 = [0, 1, 3, 2, 6, 7, 5, 4]
        levels = np.array([-7.0, -5.0, -3.0, -1.0, 1.0, 3.0, 5.0, 7.0]) / math.sqrt(42.0)
        pam8 = np.zeros(8)
        for idx, g in enumerate(gray8):
            pam8[g] = levels[idx]
        pts = np.zeros(64, dtype=np.complex128)
        bits = np.zeros((64, 6), dtype=np.int8)
        for ic in range(64):
            b = [(ic >> (5 - k)) & 1 for k in range(6)]
            bits[ic] = b
            pts[ic] = pam8[4 * b[0] + 2 * b[1] + b[2]] + 1j * pam8[4 * b[3] + 2 * b[4] + b[5]]
        return pts, bits
    raise ValueError(f"Unsupported M_qam={M_qam}")


CONST_16QAM, BITS_16QAM = build_qam_constellation(16)


def soft_demap_qam(
    x_est: np.ndarray, eff_var: np.ndarray, const_pts: np.ndarray = CONST_16QAM, const_bits: np.ndarray = BITS_16QAM
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Max-log LLR (positive => bit 1 as in standard metric m1 - m0) + exact posterior soft mean/var."""
    v_safe = np.maximum(eff_var, 1e-4)
    d2 = np.abs(x_est[:, None] - const_pts[None, :]) ** 2
    metric = -d2 / v_safe[:, None]
    n_bps = const_bits.shape[1]
    llr = np.zeros((len(x_est), n_bps), dtype=np.float64)
    for b_pos in range(n_bps):
        m1 = np.max(metric[:, const_bits[:, b_pos] == 1], axis=1)
        m0 = np.max(metric[:, const_bits[:, b_pos] == 0], axis=1)
        llr[:, b_pos] = np.clip(m1 - m0, -25.0, 25.0)
    lw = metric - np.max(metric, axis=1, keepdims=True)
    pr = np.exp(lw)
    pr /= np.sum(pr, axis=1, keepdims=True)
    x_soft = pr @ const_pts
    var_soft = np.maximum(np.sum(pr * (np.abs(const_pts[None, :] - x_soft[:, None]) ** 2), axis=1), 1e-4)
    return llr, x_soft, var_soft


def _make_conv_trellis():
    n_states = 64
    g0, g1 = 0o133, 0o171
    next_st = np.zeros((n_states, 2), dtype=int)
    out_b = np.zeros((n_states, 2, 2), dtype=np.float64)
    for s in range(n_states):
        for b in (0, 1):
            reg = (b << 6) | s
            c0 = bin(reg & g0).count("1") & 1
            c1 = bin(reg & g1).count("1") & 1
            next_st[s, b] = reg >> 1
            out_b[s, b, 0] = 1.0 if c0 else -1.0
            out_b[s, b, 1] = 1.0 if c1 else -1.0
    prev_st = np.zeros((n_states, 2), dtype=int)
    prev_inp = np.zeros((n_states, 2), dtype=int)
    prev_out = np.zeros((n_states, 2, 2), dtype=np.float64)
    cnt = np.zeros(n_states, dtype=int)
    for s in range(n_states):
        for b in (0, 1):
            ns = next_st[s, b]
            k = cnt[ns]
            prev_st[ns, k] = s
            prev_inp[ns, k] = b
            prev_out[ns, k] = out_b[s, b]
            cnt[ns] += 1
    return next_st, out_b, prev_st, prev_inp, prev_out


_NEXT_ST, _OUT_BITS, _PREV_ST, _PREV_INP, _PREV_OUT = _make_conv_trellis()


def conv_encode(info_bits: np.ndarray) -> np.ndarray:
    bits_tail = np.concatenate([info_bits, np.zeros(6, dtype=int)])
    L = len(bits_tail)
    coded = np.zeros(2 * L, dtype=int)
    s = 0
    for i, b in enumerate(bits_tail):
        coded[2 * i] = 1 if _OUT_BITS[s, b, 0] > 0 else 0
        coded[2 * i + 1] = 1 if _OUT_BITS[s, b, 1] > 0 else 0
        s = _NEXT_ST[s, b]
    return coded


def viterbi_decode_llr(llr_coded: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """llr_coded > 0 means bit 1 is more likely. Returns (decoded_info_bits, reencoded_coded_bits)."""
    L = len(llr_coded) // 2
    n_states = 64
    pm = np.full(n_states, -1e12)
    pm[0] = 0.0
    tb_prev = np.zeros((L, n_states), dtype=np.int8)
    tb_bit = np.zeros((L, n_states), dtype=np.int8)
    p0 = 0.5 * _PREV_OUT[:, :, 0]
    p1 = 0.5 * _PREV_OUT[:, :, 1]
    for t in range(L):
        l0 = llr_coded[2 * t]
        l1 = llr_coded[2 * t + 1]
        cand = pm[_PREV_ST] + p0 * l0 + p1 * l1
        best_k = (cand[:, 1] > cand[:, 0]).astype(np.int8)
        pm = np.where(best_k == 1, cand[:, 1], cand[:, 0])
        tb_prev[t] = _PREV_ST[np.arange(n_states), best_k]
        tb_bit[t] = _PREV_INP[np.arange(n_states), best_k]
    s = 0
    dec_all = np.zeros(L, dtype=int)
    for t in range(L - 1, -1, -1):
        dec_all[t] = tb_bit[t, s]
        s = tb_prev[t, s]
    info_hat = dec_all[:-6]
    return info_hat, conv_encode(info_hat)


# =============================================================================
# 2. Fast-Varying Hidden State Generators & Multi-Delay Mixing Operators
# =============================================================================

def generate_oscillator_phase(
    rng: np.random.Generator, length: int, sig2_step: float, pll_floop_hz: float = 0.0, dt: float = 1.0
) -> np.ndarray:
    if sig2_step <= 0.0:
        return np.zeros(length, dtype=np.float64)
    rho = math.exp(-2.0 * math.pi * pll_floop_hz * dt) if pll_floop_hz > 0.0 else 1.0
    eta = rng.normal(0.0, math.sqrt(sig2_step), size=length)
    phi = np.zeros(length, dtype=np.float64)
    if rho >= 0.999999:
        phi[1:] = np.cumsum(eta[1:])
        return phi
    phi[0] = rng.normal(0.0, math.sqrt(sig2_step / max(1.0 - rho ** 2, 1e-8)))
    for n in range(1, length):
        phi[n] = rho * phi[n - 1] + eta[n]
    return phi


def build_ar1_prior_banded(M_len: int, L_bw: int, rho: float, sig2_innov: float) -> np.ndarray:
    ab = np.zeros((L_bw + 1, M_len), dtype=np.float64)
    inv_s = 1.0 / max(sig2_innov, 1e-10)
    ab[-1, 0] = (1.0 - rho ** 2) * inv_s if rho < 0.999999 else 1.0
    ab[-1, 1:] += inv_s
    ab[-1, :-1] += (rho ** 2) * inv_s
    if L_bw >= 1:
        ab[-2, 1:] = -rho * inv_s
    return ab


def eval_ar1_prior_grad(phi: np.ndarray, rho: float, sig2_innov: float) -> np.ndarray:
    inv_s = 1.0 / max(sig2_innov, 1e-10)
    g = np.zeros_like(phi)
    g[0] = ((1.0 - rho ** 2) * inv_s if rho < 0.999999 else 1.0) * phi[0]
    diff = phi[1:] - rho * phi[:-1]
    g[1:] += diff * inv_s
    g[:-1] -= rho * diff * inv_s
    return g


def apply_exact_full_history_gauge(
    phi_vec: np.ndarray, C_pos: np.ndarray, pos_lags: np.ndarray, L_lead: int, Ntot: int, L_max: int
) -> Tuple[np.ndarray, np.ndarray]:
    """Canonical affine gauge projection leaving sum_l c_l s[n-l] exp(j*(phi[n-l]-phi[n])) invariant to 1e-15."""
    act_idx = np.arange(L_lead - L_max, L_lead + Ntot)
    t_rel = (act_idx - L_lead).astype(np.float64)
    t_c = t_rel - np.mean(t_rel)
    y_act = phi_vec[act_idx]
    a_slope = float(np.dot(t_c, y_act - np.mean(y_act)) / max(float(np.dot(t_c, t_c)), 1e-12))
    b0 = float(np.mean(y_act) - a_slope * np.mean(t_rel))
    all_t = (np.arange(len(phi_vec)) - L_lead).astype(np.float64)
    phi_new = phi_vec - (b0 + a_slope * all_t)
    C_pos_new = C_pos * np.exp(-1j * a_slope * pos_lags)[None, :]
    return phi_new, C_pos_new


# =============================================================================
# 3. Equipped Steelman Pool (Textbook + Cross-Domain Standard Tools)
# =============================================================================

def make_orthonormal_dct_basis(N_len: int, D_ord: int) -> np.ndarray:
    n = np.arange(N_len, dtype=np.float64)[:, None]
    k = np.arange(D_ord, dtype=np.float64)[None, :]
    B = np.cos(math.pi * (2.0 * n + 1.0) * k / (2.0 * N_len))
    B[:, 0] /= math.sqrt(N_len)
    if D_ord > 1:
        B[:, 1:] *= math.sqrt(2.0 / N_len)
    return B


def steelman_redundant_cal_angsync(
    Y_obs: np.ndarray,
    x_ref_1x: np.ndarray,
    n_idx: np.ndarray,
    pos_lags: np.ndarray,
    L_lead: int,
    rho: float,
    sig2_innov: float,
    pre_lags: Optional[np.ndarray] = None,
    k_taps: int = 8,
    win_half: int = 4,
    n_outer: int = 3,
    n_power_it: int = 4,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Cross-domain standard tool (Contract 3): Radio Interferometry Redundant-Lag Calibration
    + Singer (2011) Hermitian Banded Angular Synchronization.

    Recovers fast phase trajectory u[n] = exp(j * phi[n]) from noisy pairwise lag differences
    Delta_phi_{n, l} = phi[n - l] - phi[n] across the top `k_taps` active delays without custom
    state-space Gauss-Newton redesign, using Hermitian banded shift-invert power iterations.
    """
    M_R, Ntot = Y_obs.shape
    M_len = len(x_ref_1x)
    L_max = int(pos_lags[-1])
    phi_est = np.zeros(M_len, dtype=np.float64)
    B_pre = np.array([x_ref_1x[n_idx - l] for l in pre_lags]) if (pre_lags is not None and len(pre_lags) > 0) else np.zeros((0, Ntot), dtype=np.complex128)

    # Initial linear multi-lag LS (including RRC precursor lags if present)
    S0_pos = np.array([x_ref_1x[n_idx - l] for l in pos_lags])
    S0_all = np.vstack([B_pre, S0_pos]) if B_pre.shape[0] > 0 else S0_pos
    C_all = (Y_obs @ S0_all.conj().T) @ np.linalg.pinv(S0_all @ S0_all.conj().T + 1e-5 * np.eye(S0_all.shape[0]))
    C_est = C_all[:, B_pre.shape[0] :]
    ker = np.ones(2 * win_half + 1, dtype=np.float64)

    for _ in range(n_outer):
        S_cur = np.array([x_ref_1x[n_idx - l] * np.exp(1j * (phi_est[n_idx - l] - phi_est[n_idx])) for l in pos_lags])
        S_full = np.vstack([B_pre, S_cur]) if B_pre.shape[0] > 0 else S_cur
        C_full = (Y_obs @ S_full.conj().T) @ np.linalg.pinv(S_full @ S_full.conj().T + 1e-5 * np.eye(S_full.shape[0]))
        C_est = C_full[:, B_pre.shape[0] :]
        Res = Y_obs - C_full @ S_full

        # Rank non-zero lags by tap energy
        tap_pow = np.sum(np.abs(C_est[:, 1:]) ** 2, axis=0)
        k_use = min(max(1, k_taps), len(tap_pow))
        top_rel = np.argsort(tap_pow)[::-1][:k_use]
        sel_lags = [int(pos_lags[1 + idx]) for idx in top_rel if tap_pow[idx] > 1e-10]
        if not sel_lags:
            break

        # Build Hermitian banded synchronization Laplacian L_sync (upper banded format, bw = max_lag)
        bw = max(1, max(sel_lags))
        ab_h = np.zeros((bw + 1, M_len), dtype=np.complex128)
        inv_p = 1.0 / max(sig2_innov, 1e-6)
        ab_h[-1, :] = 1e-3
        ab_h[-1, 1:] += inv_p
        ab_h[-1, :-1] += (rho ** 2) * inv_p
        ab_h[-2, 1:] -= rho * inv_p

        for l_val in sel_lags:
            c_l = C_est[:, l_val]
            c_norm2 = float(np.vdot(c_l, c_l).real) + 1e-12
            s_sh = x_ref_1x[n_idx - l_val]
            dphi_cur = phi_est[n_idx - l_val] - phi_est[n_idx]
            # Isolate tap-l noisy signal and correlate with s*[n - l]
            r_l = (c_l.conj() @ Res) / c_norm2 + s_sh * np.exp(1j * dphi_cur)
            raw_z = r_l * np.conj(s_sh)
            z_sm = np.convolve(raw_z.real, ker, mode="same") + 1j * np.convolve(raw_z.imag, ker, mode="same")
            w_edge = np.minimum(c_norm2 * np.abs(z_sm), 50.0)
            unit_z = np.where(np.abs(z_sm) > 1e-12, z_sm / np.maximum(np.abs(z_sm), 1e-12), 1.0 + 0j)
            # Edge between m1 = n_idx - l_val and m2 = n_idx (m2 > m1, offset = l_val):
            # |u[m1] - z * u[m2]|^2 => diag[m1] += w, diag[m2] += w, upper[bw - l_val, m2] -= w * z
            m1 = n_idx - l_val
            m2 = n_idx
            np.add.at(ab_h[-1], m1, w_edge)
            np.add.at(ab_h[-1], m2, w_edge)
            ab_h[bw - l_val, m2] -= w_edge * unit_z

        # Inverse power iterations via Hermitian banded Cholesky (`solveh_banded`)
        u_vec = np.exp(1j * phi_est)
        for _ in range(n_power_it):
            # Solve ab_h @ u_next = u_vec via real/complex banded solver
            u_next = solveh_banded(ab_h, u_vec, lower=False)
            u_vec = u_next / np.maximum(np.abs(u_next), 1e-12)

        phi_raw = np.unwrap(np.angle(u_vec))
        phi_est, C_est = apply_exact_full_history_gauge(phi_raw, C_est, pos_lags, L_lead, Ntot, L_max)

    S_fin = np.array([x_ref_1x[n_idx - l] * np.exp(1j * (phi_est[n_idx - l] - phi_est[n_idx])) for l in pos_lags])
    S_full_fin = np.vstack([B_pre, S_fin]) if B_pre.shape[0] > 0 else S_fin
    C_full_fin = (Y_obs @ S_full_fin.conj().T) @ np.linalg.pinv(S_full_fin @ S_full_fin.conj().T + 1e-5 * np.eye(S_full_fin.shape[0]))
    Y_clean = Y_obs - C_full_fin @ S_full_fin
    return Y_clean, phi_est, C_full_fin[:, B_pre.shape[0] :]


def steelman_domtap_isaa(
    Y_obs: np.ndarray,
    x_ref_1x: np.ndarray,
    n_idx: np.ndarray,
    pos_lags: np.ndarray,
    L_lead: int,
    rho: float,
    sig2_innov: float,
    pre_lags: Optional[np.ndarray] = None,
    damp: float = 0.85,
    n_iter: int = 4,
) -> Tuple[np.ndarray, np.ndarray]:
    """Keskin (IEEE TSP 2023) dominant-delay MAP-ISAA banded phase deconvolution + linear multi-lag ECA."""
    M_R, Ntot = Y_obs.shape
    M_len = len(x_ref_1x)
    L_max = int(pos_lags[-1])
    B_pre = np.array([x_ref_1x[n_idx - l] for l in pre_lags]) if (pre_lags is not None and len(pre_lags) > 0) else np.zeros((0, Ntot), dtype=np.complex128)
    S0_pos = np.array([x_ref_1x[n_idx - l] for l in pos_lags])
    S0_all = np.vstack([B_pre, S0_pos]) if B_pre.shape[0] > 0 else S0_pos
    C0_all = (Y_obs @ S0_all.conj().T) @ np.linalg.pinv(S0_all @ S0_all.conj().T + 1e-5 * np.eye(S0_all.shape[0]))
    C_est = C0_all[:, B_pre.shape[0] :]
    tap_pow = np.sum(np.abs(C_est[:, 1:]) ** 2, axis=0)
    l_dom = int(pos_lags[1 + int(np.argmax(tap_pow))]) if len(tap_pow) > 0 else 1
    phi_est = np.zeros(M_len, dtype=np.float64)

    for _ in range(n_iter):
        S_cur = np.array([
            x_ref_1x[n_idx - l] * (np.exp(1j * (phi_est[n_idx - l] - phi_est[n_idx])) if l == l_dom else 1.0)
            for l in pos_lags
        ])
        S_full = np.vstack([B_pre, S_cur]) if B_pre.shape[0] > 0 else S_cur
        C_full = (Y_obs @ S_full.conj().T) @ np.linalg.pinv(S_full @ S_full.conj().T + 1e-5 * np.eye(S_full.shape[0]))
        C_est = C_full[:, B_pre.shape[0] :]
        Res = Y_obs - C_full @ S_full
        # Single-lag Gauss-Newton step on lag l_dom
        c_d = C_est[:, l_dom : l_dom + 1]
        comp_d = c_d * S_cur[l_dom][None, :]
        w0 = -comp_d
        wl = comp_d
        g0 = np.sum(w0.real * Res.imag - w0.imag * Res.real, axis=0)
        gl = np.sum(wl.real * Res.imag - wl.imag * Res.real, axis=0)
        d_diag = np.sum(np.abs(comp_d) ** 2, axis=0)
        ab = build_ar1_prior_banded(M_len, l_dom, rho, sig2_innov)
        rhs = -eval_ar1_prior_grad(phi_est, rho, sig2_innov)
        rhs[n_idx] += g0
        rhs[n_idx - l_dom] += gl
        ab[-1, n_idx] += d_diag
        ab[-1, n_idx - l_dom] += d_diag
        ab[0, n_idx] -= d_diag
        step = solveh_banded(ab, rhs, lower=False)
        max_st = float(np.max(np.abs(step)))
        alpha = min(damp, 0.75 / max(max_st, 1e-8))
        phi_est += alpha * step

    phi_est, C_est = apply_exact_full_history_gauge(phi_est, C_est, pos_lags, L_lead, Ntot, L_max)
    # Apply estimated trajectory across lags for best cancellation
    S_pos_fin = np.array([x_ref_1x[n_idx - l] * np.exp(1j * (phi_est[n_idx - l] - phi_est[n_idx])) for l in pos_lags])
    S_all = np.vstack([B_pre, S_pos_fin]) if B_pre.shape[0] > 0 else S_pos_fin
    C_all = (Y_obs @ S_all.conj().T) @ np.linalg.pinv(S_all @ S_all.conj().T + 1e-5 * np.eye(S_all.shape[0]))
    return Y_obs - C_all @ S_all, phi_est


def steelman_indep_multitap(
    Y_obs: np.ndarray,
    x_ref_1x: np.ndarray,
    n_idx: np.ndarray,
    pos_lags: np.ndarray,
    L_lead: int,
    rho: float,
    sig2_innov: float,
    pre_lags: Optional[np.ndarray] = None,
    k_taps: int = 8,
    damp: float = 0.85,
) -> Tuple[np.ndarray, np.ndarray]:
    """Independent per-tap differential phase tracking + slope-aligned power-weighted trajectory fusion."""
    M_R, Ntot = Y_obs.shape
    M_len = len(x_ref_1x)
    L_max = int(pos_lags[-1])
    B_pre = np.array([x_ref_1x[n_idx - l] for l in pre_lags]) if (pre_lags is not None and len(pre_lags) > 0) else np.zeros((0, Ntot), dtype=np.complex128)
    S0_pos = np.array([x_ref_1x[n_idx - l] for l in pos_lags])
    S0_all = np.vstack([B_pre, S0_pos]) if B_pre.shape[0] > 0 else S0_pos
    C0_all = (Y_obs @ S0_all.conj().T) @ np.linalg.pinv(S0_all @ S0_all.conj().T + 1e-5 * np.eye(S0_all.shape[0]))
    C0 = C0_all[:, B_pre.shape[0] :]
    Res = Y_obs - C0_all @ S0_all
    tap_pow = np.sum(np.abs(C0[:, 1:]) ** 2, axis=0)
    k_use = min(max(1, k_taps), len(tap_pow))
    top_idx = [int(pos_lags[1 + i]) for i in np.argsort(tap_pow)[::-1][:k_use] if tap_pow[i] > 1e-10]

    phi_list, weights = [], []
    for l_val in top_idx:
        # Track tap l_val independently on residual + tap l_val
        Y_sub = Res + C0[:, l_val : l_val + 1] @ S0_pos[l_val : l_val + 1, :]
        ph_k = np.zeros(M_len, dtype=np.float64)
        c_k = C0[:, l_val : l_val + 1].copy()
        for _ in range(3):
            sk = x_ref_1x[n_idx - l_val] * np.exp(1j * (ph_k[n_idx - l_val] - ph_k[n_idx]))
            c_k = (Y_sub @ np.conj(sk))[:, None] / max(float(np.vdot(sk, sk).real), 1e-8)
            rk = Y_sub - c_k * sk[None, :]
            comp = c_k * sk[None, :]
            g0 = -np.sum(comp.real * rk.imag - comp.imag * rk.real, axis=0)
            gl = -g0
            dd = np.sum(np.abs(comp) ** 2, axis=0)
            ab = build_ar1_prior_banded(M_len, l_val, rho, sig2_innov)
            rhs = -eval_ar1_prior_grad(ph_k, rho, sig2_innov)
            rhs[n_idx] += g0
            rhs[n_idx - l_val] += gl
            ab[-1, n_idx] += dd
            ab[-1, n_idx - l_val] += dd
            ab[0, n_idx] -= dd
            st = solveh_banded(ab, rhs, lower=False)
            ph_k += min(damp, 0.75 / max(float(np.max(np.abs(st))), 1e-8)) * st
        ph_k, _ = apply_exact_full_history_gauge(ph_k, C0, pos_lags, L_lead, Ntot, L_max)
        phi_list.append(ph_k)
        weights.append(float(np.sum(np.abs(c_k) ** 2)))

    if phi_list:
        w_arr = np.array(weights)
        w_arr /= max(float(np.sum(w_arr)), 1e-12)
        phi_fused = np.sum(w_arr[:, None] * np.array(phi_list), axis=0)
    else:
        phi_fused = np.zeros(M_len, dtype=np.float64)

    S_pos_fin = np.array([x_ref_1x[n_idx - l] * np.exp(1j * (phi_fused[n_idx - l] - phi_fused[n_idx])) for l in pos_lags])
    S_all = np.vstack([B_pre, S_pos_fin]) if B_pre.shape[0] > 0 else S_pos_fin
    C_all = (Y_obs @ S_all.conj().T) @ np.linalg.pinv(S_all @ S_all.conj().T + 1e-5 * np.eye(S_all.shape[0]))
    return Y_obs - C_all @ S_all, phi_fused


def steelman_joint_bem_pa(
    Y_obs: np.ndarray,
    x_ref_1x: np.ndarray,
    n_idx: np.ndarray,
    pos_lags: np.ndarray,
    sig2_innov: float,
    pre_lags: Optional[np.ndarray] = None,
    bem_order: int = 24,
) -> Tuple[np.ndarray, np.ndarray]:
    """Li-Masmoudi-Le-Ngoc (IEEE TVT 2018) linear + cubic PA basis + orthonormal DCT-II phase BEM."""
    M_R, Ntot = Y_obs.shape
    M_len = len(x_ref_1x)
    x_cub = x_ref_1x * (np.abs(x_ref_1x) ** 2 - 1.0)
    all_lags = np.concatenate([pre_lags, pos_lags]) if (pre_lags is not None and len(pre_lags) > 0) else pos_lags
    B_lin = np.array([x_ref_1x[n_idx - l] for l in all_lags])
    B_pa = np.vstack([B_lin, np.array([x_cub[n_idx - l] for l in pos_lags[: min(8, len(pos_lags))]])])
    C_pa = (Y_obs @ B_pa.conj().T) @ np.linalg.pinv(B_pa @ B_pa.conj().T + 1e-5 * np.eye(B_pa.shape[0]))
    Y_hat0 = C_pa @ B_pa

    D_ord = min(max(2, bem_order), Ntot // 2)
    B_dct = make_orthonormal_dct_basis(Ntot, D_ord)
    d_idx = np.arange(D_ord, dtype=np.float64)
    prior_prec = np.zeros(D_ord, dtype=np.float64)
    prior_prec[0] = 1e-3
    prior_prec[1:] = 2.0 * (1.0 - np.cos(math.pi * d_idx[1:] / Ntot)) / max(sig2_innov, 1e-7)

    c_bem = np.zeros(D_ord, dtype=np.float64)
    for _ in range(4):
        phi_act = B_dct @ c_bem
        Y_pred = Y_hat0 * np.exp(-1j * phi_act)[None, :]
        Res = Y_obs - Y_pred
        # d(Y_pred)/d(phi_act) = -j * Y_pred => Re((-j Y_pred)^H Res) = -Im(Y_pred^H Res)
        g_n = -np.sum(Y_pred.real * Res.imag - Y_pred.imag * Res.real, axis=0)
        w_n = np.sum(np.abs(Y_pred) ** 2, axis=0)
        H_mat = (B_dct.T * w_n[None, :]) @ B_dct + np.diag(prior_prec)
        rhs = B_dct.T @ g_n - prior_prec * c_bem
        step = np.linalg.solve(H_mat, rhs)
        max_dphi = float(np.max(np.abs(B_dct @ step)))
        c_bem += min(1.0, 0.75 / max(max_dphi, 1e-8)) * step

    phi_full = np.zeros(M_len, dtype=np.float64)
    phi_full[n_idx] = B_dct @ c_bem
    phi_full[: n_idx[0]] = phi_full[n_idx[0]]
    phi_full[n_idx[-1] + 1 :] = phi_full[n_idx[-1]]
    # Re-fit linear+cubic multi-lag coefficients after phase compensation
    Y_rot = Y_obs * np.exp(+1j * phi_full[n_idx])[None, :]
    C_pa2 = (Y_rot @ B_pa.conj().T) @ np.linalg.pinv(B_pa @ B_pa.conj().T + 1e-4 * np.eye(B_pa.shape[0]))
    Y_clean = (Y_rot - C_pa2 @ B_pa) * np.exp(-1j * phi_full[n_idx])[None, :]
    return Y_clean, phi_full


def apply_slowtime_dpss_projection(
    Z_sym_ant: np.ndarray, dpss_rank: int, nw_bw: float = 1.5
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Slow-time Slepian/DPSS clutter subspace projection along symbol axis M.
    Z_sym_ant: shape (M_R, M, N). Returns (Z_proj, U_dpss) so radar template applies the EXACT SAME projection!
    """
    if dpss_rank <= 0:
        return Z_sym_ant.copy(), None
    M = Z_sym_ant.shape[1]
    r_use = min(dpss_rank, M - 2)
    if r_use <= 0:
        return Z_sym_ant.copy(), None
    U_dpss = dpss(M, nw_bw, Kmax=r_use).T  # (M, r_use), orthonormal columns
    # Project out U_dpss along axis 1: Z - (Z @ U) @ U^T
    Z_2d = np.transpose(Z_sym_ant, (0, 2, 1))  # (M_R, N, M)
    Z_proj = Z_2d - (Z_2d @ U_dpss) @ U_dpss.T
    return np.transpose(Z_proj, (0, 2, 1)), U_dpss


def apply_pci_subspace_projection(
    Y_res: np.ndarray, pci_rank: int
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Kirsteins-Tufts Principal-Component Inverse (PCI) / KLT spatial-subspace projection.
    Returns (Y_proj, U_pci) so radar steering templates undergo the EXACT SAME spatial projection!
    """
    if pci_rank <= 0:
        return Y_res.copy(), None
    M_R = Y_res.shape[0]
    r_use = min(pci_rank, M_R - 1)
    if r_use <= 0:
        return Y_res.copy(), None
    R_cov = (Y_res @ Y_res.conj().T) / max(1, Y_res.shape[1])
    ev, V = np.linalg.eigh(R_cov)
    U_pci = V[:, np.argsort(ev)[::-1][:r_use]]
    Y_proj = Y_res - U_pci @ (U_pci.conj().T @ Y_res)
    return Y_proj, U_pci


# =============================================================================
# 4. Template-Matched Radar GLRT, Equal-Pfa Calibration, R1 Auto-Expand & JSON
# =============================================================================

def eval_template_matched_glrt(
    Y_res: np.ndarray,
    x_dl_1x: np.ndarray,
    n_idx: np.ndarray,
    phi_tgt: np.ndarray,
    M: int,
    Nsym: int,
    Ncp: int,
    A_beams: np.ndarray,
    D_dop: np.ndarray,
    cand_lags: np.ndarray,
    fir_lags: Optional[np.ndarray] = None,
    phi_clut: Optional[np.ndarray] = None,
    U_dpss: Optional[np.ndarray] = None,
    U_pci: Optional[np.ndarray] = None,
) -> float:
    """100% blind template-matched subspace GLRT:
    Applies the EXACT SAME zero-Doppler lag projection (`fir_lags` with `phi_clut`), slow-time
    DPSS (`U_dpss`), and spatial PCI (`U_pci`) to BOTH residual data `Y_res` and target templates!
    """
    M_R, Ntot = Y_res.shape
    ph_c = phi_tgt if phi_clut is None else phi_clut
    if fir_lags is not None and len(fir_lags) > 0:
        B_zero = np.column_stack([
            x_dl_1x[n_idx - int(l)] * np.exp(1j * (ph_c[n_idx - max(int(l), 0)] - ph_c[n_idx]))
            for l in fir_lags
        ])
        Q_z, _ = np.linalg.qr(B_zero, mode="reduced")
    else:
        Q_z = None

    P_perp_m = (np.eye(M) - U_dpss @ U_dpss.T) if U_dpss is not None else None
    P_perp_sp = (np.eye(M_R) - U_pci @ U_pci.conj().T) if U_pci is not None else None

    def proj_time(S_rows: np.ndarray) -> np.ndarray:
        Out = S_rows - (S_rows @ np.conj(Q_z)) @ Q_z.T if Q_z is not None else S_rows.copy()
        if P_perp_m is not None:
            S3 = Out.reshape(-1, M, Nsym)
            Out = np.einsum("ab,cbn->can", P_perp_m, S3).reshape(-1, Ntot)
        return Out

    Y_clean = proj_time(Y_res)
    if P_perp_sp is not None:
        Y_clean = P_perp_sp @ Y_clean
        A_eff = A_beams @ P_perp_sp.T
    else:
        A_eff = A_beams

    a_norms = np.sqrt(np.maximum(np.sum(np.abs(A_eff) ** 2, axis=1), 1e-12))
    A_unit = A_eff / a_norms[:, None]
    noise_psd = max(float(np.mean(np.abs(Y_clean) ** 2)) * M_R, 1e-12)
    BY = A_unit.conj() @ Y_clean  # (N_beams, Ntot)

    # Batched fractional-delay x slow-time Doppler templates
    D_1x = np.repeat(D_dop, Nsym, axis=1)  # (N_dop, Ntot)
    s_bases = np.empty((len(cand_lags), Ntot), dtype=np.complex128)
    for idx_tc, tc in enumerate(cand_lags):
        l0 = int(math.floor(float(tc)))
        fr = float(tc) - l0
        dph = (1.0 - fr) * phi_tgt[n_idx - l0] + fr * phi_tgt[n_idx - l0 - 1] - phi_tgt[n_idx]
        s_bases[idx_tc] = ((1.0 - fr) * x_dl_1x[n_idx - l0] + fr * x_dl_1x[n_idx - l0 - 1]) * np.exp(1j * dph)

    Cand_all = (s_bases[:, None, :] * D_1x[None, :, :]).reshape(-1, Ntot)
    Cand_proj = proj_time(Cand_all)
    norms2 = np.maximum(np.sum(np.abs(Cand_proj) ** 2, axis=1), 1e-12)
    Z = BY @ np.conj(Cand_proj).T
    return float(np.max((np.abs(Z) ** 2) / (norms2[None, :] * noise_psd)))


def calibrate_equal_pfa(
    T_h0_cal: Sequence[float], T_h0_val: Sequence[float], T_h1: Sequence[float], pfa_target: float = 0.02
) -> Dict[str, float]:
    cal = np.sort(np.asarray(T_h0_cal, dtype=np.float64))
    val = np.asarray(T_h0_val, dtype=np.float64)
    h1 = np.asarray(T_h1, dtype=np.float64)
    n_cal = len(cal)
    # Order-statistic quantile ensuring empirical Pfa <= pfa_target in expectation
    k_idx = min(n_cal - 1, max(0, int(math.ceil((1.0 - pfa_target) * (n_cal + 1))) - 1))
    thr = float(cal[k_idx])
    pfa_cal = float(np.mean(cal > thr))
    pfa_val = float(np.mean(val > thr)) if len(val) > 0 else float("nan")
    pd_cal_thr = float(np.mean(h1 > thr)) if len(h1) > 0 else float("nan")
    # Also compute exact empirical validation-threshold Pd at pfa_target for diagnostic readout
    if len(val) > 0:
        val_sorted = np.sort(val)
        kv = min(len(val_sorted) - 1, max(0, int(math.ceil((1.0 - pfa_target) * (len(val_sorted) + 1))) - 1))
        pd_at_val_quantile = float(np.mean(h1 > val_sorted[kv]))
    else:
        pd_at_val_quantile = float("nan")
    return {
        "threshold": thr,
        "pfa_target": pfa_target,
        "pfa_cal": pfa_cal,
        "pfa_val": pfa_val,
        "pd": pd_cal_thr,
        "pd_at_val_quantile": pd_at_val_quantile,
    }


def paired_bootstrap_ci(
    arr_a: Sequence[float],
    arr_b: Sequence[float],
    mode: str = "diff",
    n_boot: int = 2000,
    seed: int = 20261206,
) -> Tuple[float, float, float]:
    """Paired bootstrap 95% CI.
    mode == 'diff' : mean(a) - mean(b)
    mode == 'ratio': (mean(a) + eps) / (mean(b) + eps), e.g., FER_steelman / FER_oracle
    """
    a = np.asarray(arr_a, dtype=np.float64)
    b = np.asarray(arr_b, dtype=np.float64)
    assert len(a) == len(b) and len(a) > 0
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(a), size=(n_boot, len(a)))
    ma = np.mean(a[idx], axis=1)
    mb = np.mean(b[idx], axis=1)
    if mode == "diff":
        pt = float(np.mean(a) - np.mean(b))
        samples = ma - mb
    elif mode == "ratio":
        eps = 0.5 / len(a)
        pt = float((np.mean(a) + 1e-12) / max(float(np.mean(b)), eps))
        samples = (ma + eps) / np.maximum(mb + eps, eps)
    else:
        raise ValueError(f"Unknown mode={mode}")
    lo, hi = np.percentile(samples, [2.5, 97.5])
    return pt, float(lo), float(hi)


def tune_r1_grid_auto_expand(
    eval_fn: Callable[[float], float],
    init_grid: Sequence[float],
    expand_low: Optional[Callable[[float], Optional[float]]] = None,
    expand_high: Optional[Callable[[float], Optional[float]]] = None,
    higher_is_better: bool = False,
    max_expansions: int = 6,
) -> Dict[str, object]:
    """GATES §1 R1 hyperparameter tuner: automatically expands outward whenever optimum hits grid boundary."""
    tested: Dict[float, float] = {}
    grid = list(init_grid)
    for g in grid:
        tested[g] = float(eval_fn(g))

    def best_key() -> float:
        # Tie-break toward interior when scores are identical
        keys_s = sorted(tested.keys())
        mid = 0.5 * (keys_s[0] + keys_s[-1])
        if higher_is_better:
            best_v = max(tested.values())
            cands = [k for k, v in tested.items() if abs(v - best_v) <= 1e-12]
        else:
            best_v = min(tested.values())
            cands = [k for k, v in tested.items() if abs(v - best_v) <= 1e-12]
        return min(cands, key=lambda k: abs(k - mid))

    expansions: List[float] = []
    for _ in range(max_expansions):
        keys_sorted = sorted(tested.keys())
        bk = best_key()
        expanded = False
        if bk == keys_sorted[0] and expand_low is not None:
            cand = expand_low(keys_sorted[0])
            if cand is not None and cand not in tested:
                tested[cand] = float(eval_fn(cand))
                expansions.append(cand)
                expanded = True
        elif bk == keys_sorted[-1] and expand_high is not None:
            cand = expand_high(keys_sorted[-1])
            if cand is not None and cand not in tested:
                tested[cand] = float(eval_fn(cand))
                expansions.append(cand)
                expanded = True
        if not expanded:
            break

    keys_final = sorted(tested.keys())
    bk = best_key()
    on_lo_cap = (len(keys_final) > 1) and (bk == keys_final[0]) and (expand_low is not None) and (tested[bk] != tested[keys_final[1]])
    on_hi_cap = (len(keys_final) > 1) and (bk == keys_final[-1]) and (expand_high is not None) and (tested[bk] != tested[keys_final[-2]])
    return {
        "best_param": bk,
        "best_score": tested[bk],
        "tested": {str(k): tested[k] for k in keys_final},
        "expansions": expansions,
        "on_unexpanded_boundary": bool(on_lo_cap or on_hi_cap),
    }


def evaluate_r26_hit(
    ledger: str,
    raw_gap_vs_steelman: float,
    net_gap_vs_line3: float,
    did_gap_vs_line3: float,
    locked_threshold: Optional[float] = None,
) -> Dict[str, object]:
    """Evaluates Round 26 hit criterion (`round-26.md` lines 29-31):
    Hit iff headroom of Oracle over Equipped Steelman >= 2x A-tier threshold (or Fable's locked
    value in `criterion.md`), AND net headroom relative to Line 3 clears the same bar.
    """
    defaults_2x_a = {
        "snr_db": 1.00,          # 2x 0.50 dB
        "fer_floor_ratio": 5.00, # 2x 2.50x
        "pd_pp": 16.00,          # 2x 8.00 pp
        "overhead_pct": 30.00,   # 2x 15.0%
    }
    if locked_threshold is not None:
        thr = float(locked_threshold)
    elif ledger in defaults_2x_a:
        thr = defaults_2x_a[ledger]
    else:
        raise ValueError(f"Must provide locked_threshold for ledger={ledger}")

    pass_line2 = bool(raw_gap_vs_steelman >= thr)
    pass_line3_deg = bool(net_gap_vs_line3 >= thr)
    pass_line3_did = bool(did_gap_vs_line3 >= thr)
    # Require clearing BOTH raw gap vs steelman AND net degradation/DiD vs Line 3
    hit = bool(pass_line2 and pass_line3_deg and pass_line3_did)
    return {
        "ledger": ledger,
        "threshold_used": thr,
        "raw_gap_vs_steelman": float(raw_gap_vs_steelman),
        "net_gap_vs_line3_degradation": float(net_gap_vs_line3),
        "did_gap_vs_line3": float(did_gap_vs_line3),
        "pass_vs_steelman": pass_line2,
        "pass_vs_line3_degradation": pass_line3_deg,
        "pass_vs_line3_did": pass_line3_did,
        "HIT": hit,
    }


def save_r26_json(
    out_path: str,
    payload: Dict[str, object],
    config: Dict[str, object],
    has_pd_gate: bool = False,
) -> None:
    """Contract 4 writer: enforces `_argv`, `_config`, and raw test statistics (`T_H0_cal`, `T_H0_val`, `T_H1`)."""
    out = dict(payload)
    out["_argv"] = list(sys.argv)
    cfg = dict(config)
    try:
        git_rev = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
        cfg.setdefault("git_head", git_rev)
    except Exception:
        pass
    out["_config"] = cfg

    if has_pd_gate:
        raw_stats = out.get("raw_test_stats")
        if not isinstance(raw_stats, dict) or len(raw_stats) == 0:
            raise ValueError("Contract 4 violation: `has_pd_gate=True` requires non-empty `raw_test_stats` dict!")
        for arm_name, st in raw_stats.items():
            for req_key in ("T_H0_cal", "T_H0_val", "T_H1"):
                if req_key not in st or not isinstance(st[req_key], list) or len(st[req_key]) == 0:
                    raise ValueError(f"Contract 4 violation: arm `{arm_name}` missing non-empty `{req_key}` list!")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)


# =============================================================================
# 5. Canonical Class-A Three-Line Smoke & Invariant Self-Test
# =============================================================================

@dataclass
class SmokeBenchConfig:
    N: int = 128
    Ncp: int = 16
    M: int = 6
    M_R: int = 6
    osr: int = 4
    df_hz: float = 60e3
    f3db_hz: float = 15e3
    cnr_db: float = 38.0
    cal_floor_db: float = -25.0  # Realistic hardware/calibration floor (Dead Zone 3 guard)
    pa_evm_dbc: float = -38.0
    adc_bits: int = 12
    snr_ul_db: float = 17.0
    snr_tgt_db: float = -12.0
    pfa_target: float = 0.05
    n_tune: int = 4
    n_h1: int = 8
    n_h0_cal: int = 16
    n_h0_val: int = 16
    seed_tune: int = 20262601
    seed_eval: int = 20262651


def _run_ul_pilot_and_r3_receiver(
    Y_ul_in: np.ndarray,
    phi_derot: np.ndarray,
    A_mod: np.ndarray,
    AH_mod: np.ndarray,
    B_pil_list: List[np.ndarray],
    X_pil_tmpl: np.ndarray,
    data_idx: np.ndarray,
    AD_lags: np.ndarray,
    Cross_AD_flat: np.ndarray,
    ul_lags: np.ndarray,
    info_bits: np.ndarray,
    N: int,
    Ncp: int,
    M: int,
    c1: float,
    true_H_ul: Optional[np.ndarray] = None,
    n_r3: int = 3,
) -> Tuple[int, float]:
    """Shared blind/pilot channel estimator + R3 soft Viterbi feedback used symmetrically across Lines 1, 2, 3."""
    M_R, Ntot = Y_ul_in.shape
    Nsym = N + Ncp
    N_data = len(data_idx)
    n_taps = len(ul_lags)
    n_loc = np.arange(N)

    Y_derot = Y_ul_in * np.exp(-1j * phi_derot)[None, :]
    # Pilot channel estimation per symbol -> align slow-time pilot CPE across M symbols before smoothing!
    H_pil = np.zeros((M, M_R, n_taps), dtype=np.complex128)
    res_list = []
    for m in range(M):
        Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
        Ym_mod = Ym_td @ A_mod.T
        Bp = B_pil_list[m]
        gram_p = Bp.conj().T @ Bp + 1e-2 * np.eye(n_taps)
        Hm = (np.linalg.solve(gram_p, Bp.conj().T @ Ym_mod.T)).T
        H_pil[m] = Hm
        res_list.append(Ym_mod - Hm @ Bp.T)

    # Textbook per-symbol CPE extraction relative to symbol 0 so slow-time phase noise doesn't cancel H_pil!
    theta_sym = np.zeros((M, N), dtype=np.float64)
    H_pil_aligned = H_pil.copy()
    if true_H_ul is None:
        h_ref = H_pil[0].ravel()
        for m in range(1, M):
            cpe_m = float(np.angle(np.vdot(h_ref, H_pil[m].ravel())))
            theta_sym[m, :] = cpe_m
            H_pil_aligned[m] = H_pil[m] * math.e ** (-1j * cpe_m)

    t_m = np.arange(M, dtype=np.float64) - 0.5 * (M - 1)
    P_sm = np.column_stack([np.ones(M), t_m / max(1.0, float(np.linalg.norm(t_m)))])
    P_proj = P_sm @ np.linalg.pinv(P_sm)
    H_hat = np.einsum("mk,krt->mrt", P_proj, H_pil_aligned) if true_H_ul is None else true_H_ul.copy()

    R_cat = np.hstack(res_list)
    Sig = (R_cat @ R_cat.conj().T) / max(1, R_cat.shape[1] - n_taps)
    tr_s = max(float(np.real(np.trace(Sig)) / M_R), 1e-3)
    Sig_reg = 0.75 * Sig + 0.25 * tr_s * np.eye(M_R)
    ev, V = np.linalg.eigh(Sig_reg)
    Sig_inv = (V * (1.0 / np.maximum(ev, 1e-3 * tr_s))[None, :]) @ V.conj().T
    W_wh = (V * (1.0 / np.sqrt(np.maximum(ev, 1e-3 * tr_s)))[None, :]) @ V.conj().T

    ab_tri = np.zeros((2, N), dtype=np.float64)
    sig2_ul_tr = 0.025
    ab_tri[0, 1:] = -1.0 / sig2_ul_tr
    ab_tri[1, :] = 2.0 / sig2_ul_tr
    ab_tri[1, 0] = 1.0 / sig2_ul_tr + 1e-3
    ab_tri[1, -1] = 1.0 / sig2_ul_tr

    AD_H_2d = np.transpose(AD_lags.conj(), (2, 0, 1)).reshape(N_data, n_taps * N)
    rng_int = np.random.default_rng(202600 + N_data * M)
    perm_bits = rng_int.permutation(N_data * M * 4)
    inv_perm_bits = np.argsort(perm_bits)
    X_soft = X_pil_tmpl.copy()
    frame_err = 1
    ber = 0.5

    for r_it in range(n_r3):
        s_full = np.hstack([add_cpp(AH_mod @ X_soft[:, m], Ncp, c1) for m in range(M)])
        s_pad = np.concatenate([np.zeros(8, dtype=np.complex128), s_full])
        if r_it > 0:
            # R3 soft decision-directed sample-Wiener phase tracking + channel refinement
            for m in range(M):
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
                base = 8 + m * Nsym + Ncp + n_loc
                B_dd = np.column_stack([s_pad[base - l_p] for l_p in ul_lags])
                B_w = B_dd[n_taps:, :]
                thm = theta_sym[m].copy()
                if true_H_ul is None:
                    Ym_c = Ym_td * np.exp(-1j * thm)[None, :]
                    H_hat[m] = (np.linalg.solve(B_w.conj().T @ B_w + 1e-2 * np.eye(n_taps), B_w.conj().T @ Ym_c[:, n_taps:].T)).T
                Um = H_hat[m] @ B_dd.T
                SUm = Sig_inv @ Um
                Ym_c = Ym_td * np.exp(-1j * thm)[None, :]
                wn = np.real(np.sum(np.conj(Um) * SUm, axis=0))
                gn = np.imag(np.sum(np.conj(SUm) * Ym_c, axis=0))
                wn[:n_taps] = 0.0
                gn[:n_taps] = 0.0
                l_th = np.zeros(N, dtype=np.float64)
                l_th[:-1] += (thm[:-1] - thm[1:]) / sig2_ul_tr
                l_th[1:] += (thm[1:] - thm[:-1]) / sig2_ul_tr
                l_th[0] += 1e-3 * thm[0]
                ab_c = ab_tri.copy()
                ab_c[1, :] += wn
                st_th = solveh_banded(ab_c, gn - l_th, lower=False)
                theta_sym[m] = thm + min(0.8, 0.65 / max(float(np.max(np.abs(st_th))), 1e-8)) * st_th

        llr_all = np.zeros((N_data, M, 4), dtype=np.float64)
        for m in range(M):
            Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
            Hm = H_hat[m]
            Hw = W_wh @ Hm
            Y_pil_td = (Hm @ B_pil_list[m].T) @ np.conj(A_mod)
            Y_dat_w = W_wh @ (Ym_td - Y_pil_td)
            K_mat = Hw.conj().T @ Hw
            z_lags = Hw.conj().T @ Y_dat_w
            rhs_d = AD_H_2d @ z_lags.reshape(-1)
            Gram_d = (K_mat.reshape(-1) @ Cross_AD_flat).reshape(N_data, N_data) + np.eye(N_data)
            L_ch = np.linalg.cholesky(Gram_d)
            L_inv = solve_triangular(L_ch, np.eye(N_data), lower=True, check_finite=False)
            x_hat = L_inv.conj().T @ (L_inv @ rhs_d)
            post_v = np.sum(np.abs(L_inv) ** 2, axis=0)
            gain = np.maximum(1.0 - post_v, 1e-3)
            llr_m, xs_m, _ = soft_demap_qam(x_hat / gain, post_v / gain)
            llr_all[:, m, :] = llr_m
            # Keep exact MMSE posterior soft symbol mean (never overwrite with unverified hard decisions!)
            X_soft[data_idx, m] = xs_m

        info_hat, coded_hat = viterbi_decode_llr(llr_all.reshape(-1)[inv_perm_bits])
        ber = float(np.mean(info_hat != info_bits))
        frame_err = int(ber > 0.0)
        if frame_err == 0:
            cb_grid = coded_hat[perm_bits].reshape(N_data, M, 4)
            idx_sym = ((cb_grid[:, :, 0] << 3) | (cb_grid[:, :, 1] << 2) | (cb_grid[:, :, 2] << 1) | cb_grid[:, :, 3])
            X_soft[data_idx, :] = CONST_16QAM[idx_sym]
            break

    # Reconstruct R3 UL time-domain waveform (zero true-symbol or true-H leak) for symmetric radar subtraction
    s_fin = np.hstack([add_cpp(AH_mod @ X_soft[:, m], Ncp, c1) for m in range(M)])
    s_fin_pad = np.concatenate([np.zeros(8, dtype=np.complex128), s_fin])
    Y_ul_hat_derot = np.zeros((M_R, Ntot), dtype=np.complex128)
    for m in range(M):
        sl_m = slice(m * Nsym, (m + 1) * Nsym)
        idx_m = 8 + np.arange(m * Nsym, (m + 1) * Nsym)
        B_m = np.array([s_fin_pad[idx_m - l_p] for l_p in ul_lags])
        th_sym_ext = np.concatenate([np.full(Ncp, theta_sym[m, 0]), theta_sym[m]])
        Y_ul_hat_derot[:, sl_m] = (H_hat[m] @ B_m) * np.exp(+1j * th_sym_ext)[None, :]
    Y_ul_hat_derot[:, :4] = 0.0
    Y_ul_hat_obs = Y_ul_hat_derot * np.exp(+1j * phi_derot)[None, :]
    return frame_err, ber, Y_ul_hat_obs


def run_self_tests() -> Dict[str, float]:
    """5-line numerical toy checks for every core operator before running any probe."""
    rng = np.random.default_rng(42)
    # (1) AFDM DAFT + CPP exact circularity & zero guard-band leakage (< 1e-14)
    N, Ncp = 128, 16
    c1 = 3.0 / (2.0 * N)
    c2 = 1.0 / (2.0 * N * math.pi)
    A = make_daft(N, c1, c2)
    AH = A.conj().T
    unitarity_err = float(np.linalg.norm(A @ AH - np.eye(N)))
    assert unitarity_err < 1e-13, f"DAFT unitarity failed: {unitarity_err}"

    x_pil = np.zeros(N, dtype=np.complex128)
    x_pil[0] = 1.0
    s_cpp = add_cpp(AH @ x_pil, Ncp, c1)
    max_guard_leak = 0.0
    for l_delay in (0, 3, 9, 14):
        rx_win = s_cpp[Ncp - l_delay : Ncp - l_delay + N]
        y_daft = A @ rx_win
        expected_bin = (-int(round(2 * N * c1)) * l_delay) % N
        mask = np.ones(N, dtype=bool)
        mask[expected_bin] = False
        leak = float(np.linalg.norm(y_daft[mask]))
        max_guard_leak = max(max_guard_leak, leak)
    assert max_guard_leak < 1e-13, f"AFDM CPP guard leakage failed: {max_guard_leak}"

    # (2) Full-history affine gauge invariance (< 1e-14)
    L_lead, Ntot, L_max = 12, 64, 8
    pos_lags = np.arange(0, L_max + 1)
    x = rng.standard_normal(L_lead + Ntot) + 1j * rng.standard_normal(L_lead + Ntot)
    C = rng.standard_normal((4, L_max + 1)) + 1j * rng.standard_normal((4, L_max + 1))
    ph = 0.1 * np.cumsum(rng.standard_normal(L_lead + Ntot))
    ni = np.arange(L_lead, L_lead + Ntot)
    y_orig = C @ np.array([x[ni - l] * np.exp(1j * (ph[ni - l] - ph[ni])) for l in pos_lags])
    ph_g, C_g = apply_exact_full_history_gauge(ph + 0.05 * np.arange(L_lead + Ntot) - 0.3, C * np.exp(1j * 0.05 * pos_lags)[None, :], pos_lags, L_lead, Ntot, L_max)
    y_gauge = C_g @ np.array([x[ni - l] * np.exp(1j * (ph_g[ni - l] - ph_g[ni])) for l in pos_lags])
    gauge_err = float(np.linalg.norm(y_orig - y_gauge) / np.linalg.norm(y_orig))
    assert gauge_err < 1e-13, f"Gauge invariance failed: {gauge_err}"

    # (3) Redundant-Lag Angular Synchronization noiseless multi-lag phase recovery
    Y_clean, ph_sync, _ = steelman_redundant_cal_angsync(
        y_orig, x, ni, pos_lags, L_lead, rho=1.0, sig2_innov=0.01, k_taps=6, win_half=2, n_outer=4, n_power_it=5
    )
    angsync_res_db = 10.0 * math.log10(float(np.sum(np.abs(Y_clean) ** 2) / np.sum(np.abs(y_orig) ** 2)) + 1e-30)
    assert angsync_res_db < -18.0, f"AngSync multi-lag cancellation failed: {angsync_res_db:.2f} dB"

    # (4) Filtered transmit energy equality AFDM vs OFDM (< 1e-13)
    X_sym = CONST_16QAM[rng.integers(0, 16, size=(N, 6))]
    A_ofdm = make_daft(N, 0.0, 0.0)
    s_afdm_4x = tx_dac_rrc(add_cpp(AH @ X_sym, Ncp, c1).T.ravel())
    s_ofdm_4x = tx_dac_rrc(add_cpp(A_ofdm.conj().T @ X_sym, Ncp, 0.0).T.ravel())
    s_afdm_4x /= math.sqrt(float(np.mean(np.abs(s_afdm_4x) ** 2)))
    s_ofdm_4x /= math.sqrt(float(np.mean(np.abs(s_ofdm_4x) ** 2)))
    tx_pow_diff = abs(float(np.mean(np.abs(s_afdm_4x) ** 2)) - float(np.mean(np.abs(s_ofdm_4x) ** 2)))
    assert tx_pow_diff < 1e-13

    # (5) R1 auto-boundary-expanding grid verification
    r1_test = tune_r1_grid_auto_expand(
        eval_fn=lambda k: (k - 14.0) ** 2,
        init_grid=[2.0, 4.0, 8.0],
        expand_high=lambda hi: hi * 2.0 if hi < 32.0 else None,
        higher_is_better=False,
    )
    assert r1_test["best_param"] == 16.0 and len(r1_test["expansions"]) >= 1

    return {
        "unitarity_err": unitarity_err,
        "afdm_cpp_guard_leak": max_guard_leak,
        "gauge_invariance_err": gauge_err,
        "angsync_noiseless_cancel_db": angsync_res_db,
        "tx_pow_diff": tx_pow_diff,
    }


def run_smoke_three_line_bench(out_json: str, cfg: Optional[SmokeBenchConfig] = None) -> Dict[str, object]:
    """Smoke-tests the complete Three-Line Class-A Teardown Pipeline on synthetic multi-delay
    fast-phase mixing + realistic -25 dB calibration floor (AFDM, coded 16-QAM + weak target GLRT).
    """
    t0 = time.time()
    invariants = run_self_tests()
    cfg = cfg or SmokeBenchConfig()

    N, Ncp, M, M_R, osr = cfg.N, cfg.Ncp, cfg.M, cfg.M_R, cfg.osr
    Nsym = N + Ncp
    Ntot = M * Nsym
    L_lead, L_tail = Nsym, Nsym
    M_len = L_lead + Ntot + L_tail
    n_idx = np.arange(L_lead, L_lead + Ntot)
    pre_lags = np.arange(-8, 0)
    pos_lags = np.arange(0, 21)
    fir_lags = np.arange(-8, 21)
    L_max = int(pos_lags[-1])

    c1 = 3.0 / (2.0 * N)
    c2 = 1.0 / (2.0 * N * math.pi)
    A_mod = make_daft(N, c1, c2)
    AH_mod = A_mod.conj().T

    # Guarded AFDM pilot in bin 0, guard bins around +/- 3*l_max_ul
    ul_lags = np.arange(0, 4)
    guard_bins = set()
    for b_sh in range(-3 * len(ul_lags), 3 * len(ul_lags) + 1):
        guard_bins.add(b_sh % N)
    data_idx = np.array([i for i in range(N) if i not in guard_bins], dtype=int)
    N_data = len(data_idx)
    obs_bins = sorted(list(guard_bins))

    rng_p = np.random.default_rng(777)
    X_pil_tmpl = np.zeros((N, M), dtype=np.complex128)
    X_pil_tmpl[0, :] = math.sqrt(len(guard_bins)) * np.exp(1j * rng_p.uniform(0.0, 2.0 * math.pi, size=M))

    n_loc = np.arange(N)
    B_pil_list = []
    for m in range(M):
        sp = AH_mod @ X_pil_tmpl[:, m]
        B_pil_list.append(
            np.column_stack([A_mod @ (sp[(n_loc - l_p) % N] * cpp_lag_factor(n_loc, int(l_p), N, c1)) for l_p in ul_lags])
        )
    AD = AH_mod[:, data_idx]
    AD_lags = np.array([cpp_lag_factor(n_loc, int(l_p), N, c1)[:, None] * AD[(n_loc - l_p) % N, :] for l_p in ul_lags])
    Cross_AD = np.zeros((len(ul_lags), len(ul_lags), N_data, N_data), dtype=np.complex128)
    for i1 in range(len(ul_lags)):
        for i2 in range(len(ul_lags)):
            Cross_AD[i1, i2] = AD_lags[i1].conj().T @ AD_lags[i2]
    Cross_AD_flat = Cross_AD.reshape(len(ul_lags) ** 2, N_data * N_data)

    Ts = 1.0 / (N * cfg.df_hz)
    dt = Ts / osr
    sig2_dt = 4.0 * math.pi * cfg.f3db_hz * dt
    sig2_1x = 4.0 * math.pi * cfg.f3db_hz * Ts
    P_ul = 10.0 ** (cfg.snr_ul_db / 10.0)
    P_clut = 10.0 ** (cfg.cnr_db / 10.0)
    P_cal_floor = 10.0 ** ((cfg.cnr_db + cfg.cal_floor_db) / 10.0) if cfg.cal_floor_db > -90.0 else 0.0
    P_tgt = 10.0 ** (cfg.snr_tgt_db / 10.0)

    A_beams = np.array([ula_steering(M_R, th) for th in np.linspace(-0.9, 0.9, 12)])
    dop_vals = np.concatenate([np.linspace(-2.2, -0.5, 6), np.linspace(0.5, 2.2, 6)])
    D_dop = np.exp(1j * 2.0 * np.pi * dop_vals[:, None] * np.arange(M)[None, :] / M)
    cand_lags = np.linspace(4.0, 11.0, 15)

    def sim_one_trial(seed_val: int, has_target: bool, impaired: bool, r1_params: Dict[str, int]) -> Dict[str, object]:
        rng = np.random.default_rng(seed_val)
        # DL/sensing stream
        X_dl = CONST_16QAM[rng.integers(0, 16, size=(N, M + 2))]
        x_dl_1x = add_cpp(AH_mod @ X_dl, Ncp, c1).T.ravel()
        x_dl_4x = tx_dac_rrc(x_dl_1x, osr=osr)
        act_sl = slice(L_lead * osr, (L_lead + Ntot) * osr)
        sc = 1.0 / math.sqrt(float(np.mean(np.abs(x_dl_4x[act_sl]) ** 2)))
        x_dl_1x *= sc
        x_dl_4x *= sc

        if impaired:
            d3 = x_dl_4x * (np.abs(x_dl_4x) ** 2 - 1.0)
            p_d3 = float(np.mean(np.abs(d3[act_sl]) ** 2)) + 1e-15
            x_tx_4x = x_dl_4x + math.sqrt((10.0 ** (cfg.pa_evm_dbc / 10.0)) / p_d3) * d3
            phi_4x = generate_oscillator_phase(rng, M_len * osr, sig2_dt)
        else:
            x_tx_4x = x_dl_4x
            phi_4x = np.zeros(M_len * osr, dtype=np.float64)
            _ = rng.normal(0.0, 1.0, size=M_len * osr)  # keep RNG aligned!
        phi_1x = phi_4x[::osr]

        # Q=6 multi-delay scatterers
        Q_c = 6
        taus = np.sort(rng.uniform(1.5, 11.5, size=Q_c))
        pw = np.exp(-0.15 * np.arange(Q_c))
        pw /= np.sum(pw)
        th_c = np.linspace(-0.95, 0.95, Q_c) + rng.uniform(-0.06, 0.06, size=Q_c)
        Y_clut_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
        Y_clut_nopn_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
        for q in range(Q_c):
            tau_4x = taus[q] * osr
            cq = math.sqrt(P_clut * pw[q] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal()) * ula_steering(M_R, th_c[q])
            idx_f = np.arange(M_len * osr) - tau_4x
            i0 = np.clip(np.floor(idx_f).astype(int), 0, M_len * osr - 1)
            i1 = np.clip(i0 + 1, 0, M_len * osr - 1)
            fr = idx_f - np.floor(idx_f)
            ph_del = (1.0 - fr) * phi_4x[i0] + fr * phi_4x[i1]
            sh_x = shift_4x_cubic(x_tx_4x, tau_4x)
            Y_clut_4x += cq[:, None] * (sh_x * np.exp(1j * (ph_del - phi_4x)))[None, :]
            Y_clut_nopn_4x += cq[:, None] * sh_x[None, :]
        Y_clut = np.array([rx_adc_lpf_decim(Y_clut_4x[r], osr=osr)[n_idx] for r in range(M_R)])
        Y_clut_nopn = np.array([rx_adc_lpf_decim(Y_clut_nopn_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        # Uncalibrated hardware/RF floor (~ -25 dB below direct/residual isolation floor if active; scaled here cleanly)
        sigma2_cal = (10.0 ** (cfg.cal_floor_db / 10.0)) * P_ul if impaired else 0.0
        W_cal = math.sqrt(sigma2_cal / 2.0) * (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot)))

        # Coded UL signal (interleaved across all M symbols & N_data bins)
        n_info = (N_data * M * 4) // 2 - 6
        info_bits = rng.integers(0, 2, size=n_info)
        perm_tx = np.random.default_rng(202600 + N_data * M).permutation(N_data * M * 4)
        coded = conv_encode(info_bits)[perm_tx]
        cb = coded.reshape(N_data, M, 4)
        idx_s = ((cb[:, :, 0] << 3) | (cb[:, :, 1] << 2) | (cb[:, :, 2] << 1) | cb[:, :, 3])
        X_ul = X_pil_tmpl.copy()
        X_ul[data_idx, :] = CONST_16QAM[idx_s]
        s_ul_td = add_cpp(AH_mod @ X_ul, Ncp, c1).T.ravel() * math.sqrt(P_ul)
        s_ul_pad = np.concatenate([np.zeros(8, dtype=np.complex128), s_ul_td])

        H_ul_true = np.zeros((M_R, len(ul_lags)), dtype=np.complex128)
        for lp in range(len(ul_lags)):
            th_u = float(rng.uniform(-0.8, 0.8))
            g_u = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0 * len(ul_lags))
            H_ul_true[:, lp] = g_u * ula_steering(M_R, th_u)
        Y_ul_clean = np.zeros((M_R, Ntot), dtype=np.complex128)
        for lp_i, lp in enumerate(ul_lags):
            Y_ul_clean += H_ul_true[:, lp_i : lp_i + 1] * s_ul_pad[8 + np.arange(Ntot) - lp][None, :]
        Y_ul = Y_ul_clean * np.exp(-1j * phi_1x[n_idx])[None, :]

        # Weak moving radar target
        Y_tgt = np.zeros((M_R, Ntot), dtype=np.complex128)
        tau_t = float(rng.uniform(5.0, 10.0))
        th_t = float(rng.uniform(-0.7, 0.7))
        nu_t = float(rng.choice([-1.0, 1.0]) * rng.uniform(0.8, 1.8))
        g_t = math.sqrt(P_tgt) * np.exp(1j * float(rng.uniform(0.0, 2.0 * math.pi)))
        if has_target:
            l0_t = int(math.floor(tau_t))
            fr_t = tau_t - l0_t
            st0 = x_dl_1x[n_idx - l0_t] * np.exp(1j * (phi_1x[n_idx - l0_t] - phi_1x[n_idx]))
            st1 = x_dl_1x[n_idx - l0_t - 1] * np.exp(1j * (phi_1x[n_idx - l0_t - 1] - phi_1x[n_idx]))
            s_t = (1.0 - fr_t) * st0 + fr_t * st1
            dop_t = np.repeat(np.exp(1j * 2.0 * math.pi * nu_t * np.arange(M) / M), Nsym)
            Y_tgt = g_t * ula_steering(M_R, th_t)[:, None] * (s_t * dop_t)[None, :]

        W_th = (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot))) / math.sqrt(2.0)
        Y_raw = Y_clut + Y_ul + Y_tgt + W_cal + W_th
        Y_rx = quantize_adc(Y_raw, n_bits=cfg.adc_bits if impaired else 16)

        # Scale true_H_ul by sqrt(P_ul) to match unscaled B_pil_list & AD_lags convention in _run_ul_pilot_and_r3_receiver
        H_true_rep = np.repeat((math.sqrt(P_ul) * H_ul_true)[None, :, :], M, axis=0)
        out: Dict[str, object] = {"fer": {}, "ber": {}, "glrt": {}}
        B_pre = np.array([x_dl_1x[n_idx - l] for l in pre_lags])

        def project_out_clutter_after_ul(Y_in: np.ndarray, Y_ul_sub: np.ndarray, ph_vec: np.ndarray) -> np.ndarray:
            Y_nou = Y_in - Y_ul_sub
            S_p = np.array([x_dl_1x[n_idx - l] * np.exp(1j * (ph_vec[n_idx - l] - ph_vec[n_idx])) for l in pos_lags])
            S_f = np.vstack([B_pre, S_p])
            C_f = (Y_nou @ S_f.conj().T) @ np.linalg.pinv(S_f @ S_f.conj().T + 1e-5 * np.eye(S_f.shape[0]))
            return Y_nou - C_f @ S_f

        if not impaired:
            # Line 3: CleanHW_SameEst & Line3_CleanHW_TrueH (exact same blind/pilot receiver on clean hardware)
            S_fir = np.array([x_dl_1x[n_idx - l] for l in fir_lags])
            C_fir = (Y_rx @ S_fir.conj().T) @ np.linalg.pinv(S_fir @ S_fir.conj().T + 1e-5 * np.eye(len(fir_lags)))
            Y_c_sub = Y_rx - C_fir @ S_fir
            fe_c, _, Y_ul_hat_c = _run_ul_pilot_and_r3_receiver(
                Y_c_sub, np.zeros(Ntot), A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
            )
            fe_full_c, _, _ = _run_ul_pilot_and_r3_receiver(
                Y_c_sub, np.zeros(Ntot), A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1, true_H_ul=H_true_rep
            )
            out["fer"]["Line3_CleanHW_SameEst"] = fe_c
            out["fer"]["Line3_CleanHW_TrueH"] = fe_full_c
            out["glrt"]["Line3_CleanHW_SameEst"] = eval_template_matched_glrt(
                Y_rx - Y_ul_hat_c, x_dl_1x, n_idx, np.zeros(M_len), M, Nsym, Ncp, A_beams, D_dop, cand_lags, fir_lags=fir_lags
            )
            return out

        # Line 1: Oracle_TrueState_SameCE (gifts continuous hidden state phi_4x to remove ONLY phase-noise modulation
        # on clutter/UL/target while keeping unknown clutter LS estimation, PA EVM, ADC quant, W_cal -25 dB floor & thermal noise!
        # At phi == 0, Y_genie_rx == Y_rx identically!)
        S_fir = np.array([x_dl_1x[n_idx - l] for l in fir_lags])
        Y_genie_rx = Y_rx - Y_clut + Y_clut_nopn
        C_or = (Y_genie_rx @ S_fir.conj().T) @ np.linalg.pinv(S_fir @ S_fir.conj().T + 1e-5 * np.eye(len(fir_lags)))
        Y_or = Y_genie_rx - C_or @ S_fir
        fe_or, _, Y_ul_hat_or = _run_ul_pilot_and_r3_receiver(
            Y_or, -phi_1x[n_idx], A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
        )
        fe_or_full, _, _ = _run_ul_pilot_and_r3_receiver(
            Y_or, -phi_1x[n_idx], A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1, true_H_ul=H_true_rep
        )
        out["fer"]["Line1_Oracle_TrueState_SameCE"] = fe_or
        out["fer"]["Line1_Oracle_Full"] = fe_or_full
        out["glrt"]["Line1_Oracle_TrueState_SameCE"] = eval_template_matched_glrt(
            Y_genie_rx - Y_ul_hat_or, x_dl_1x, n_idx, phi_1x, M, Nsym, Ncp, A_beams, D_dop, cand_lags,
            fir_lags=fir_lags, phi_clut=np.zeros(M_len)
        )

        # Line 3b (Contract 2 hook): Two-Stage control — gift Stage-1 clutter cancellation `Y_or` to textbook un-derotated UL/radar backend
        fe_l3b, _, Y_ul_hat_3b = _run_ul_pilot_and_r3_receiver(
            Y_or, np.zeros(Ntot), A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
        )
        out["fer"]["Line3b_Stage1Gifted_Textbook"] = fe_l3b
        out["glrt"]["Line3b_Stage1Gifted_Textbook"] = eval_template_matched_glrt(
            Y_genie_rx - Y_ul_hat_3b, x_dl_1x, n_idx, np.zeros(M_len), M, Nsym, Ncp, A_beams, D_dop, cand_lags,
            fir_lags=fir_lags, phi_clut=np.zeros(M_len)
        )

        # Line 2: Equipped Steelman Pool
        # SM1: Linear ECA + Slow-Time DPSS (template-matched!)
        C0 = (Y_rx @ S_fir.conj().T) @ np.linalg.pinv(S_fir @ S_fir.conj().T + 1e-5 * np.eye(len(fir_lags)))
        Y_lin = Y_rx - C0 @ S_fir
        fe_sm1, _, Y_ul_sm1 = _run_ul_pilot_and_r3_receiver(
            Y_lin, np.zeros(Ntot), A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
        )
        _, U_dpss = apply_slowtime_dpss_projection((Y_rx - Y_ul_sm1).reshape(M_R, M, Nsym)[:, :, Ncp:], dpss_rank=int(r1_params["dpss_rank"]))
        out["fer"]["SM1_ECA_DPSS_R3"] = fe_sm1
        out["glrt"]["SM1_ECA_DPSS_R3"] = eval_template_matched_glrt(
            Y_rx - Y_ul_sm1, x_dl_1x, n_idx, np.zeros(M_len), M, Nsym, Ncp, A_beams, D_dop, cand_lags, fir_lags=fir_lags, U_dpss=U_dpss
        )

        # SM2: Joint BEM + PA
        Y_sm2, ph_sm2 = steelman_joint_bem_pa(Y_rx, x_dl_1x, n_idx, pos_lags, sig2_1x, pre_lags=pre_lags, bem_order=int(r1_params["bem_order"]))
        fe_sm2, _, Y_ul_sm2 = _run_ul_pilot_and_r3_receiver(
            Y_sm2, -ph_sm2[n_idx], A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
        )
        Y_sm2_rad, _ = steelman_joint_bem_pa(Y_rx - Y_ul_sm2, x_dl_1x, n_idx, pos_lags, sig2_1x, pre_lags=pre_lags, bem_order=int(r1_params["bem_order"]))
        out["fer"]["SM2_JointBEM_PA_R3"] = fe_sm2
        out["glrt"]["SM2_JointBEM_PA_R3"] = eval_template_matched_glrt(
            Y_sm2_rad, x_dl_1x, n_idx, ph_sm2, M, Nsym, Ncp, A_beams, D_dop, cand_lags, fir_lags=fir_lags
        )

        # SM3: Keskin DomTap ISAA
        Y_sm3, ph_sm3 = steelman_domtap_isaa(Y_rx, x_dl_1x, n_idx, pos_lags, L_lead, 1.0, sig2_1x, pre_lags=pre_lags)
        fe_sm3, _, Y_ul_sm3 = _run_ul_pilot_and_r3_receiver(
            Y_sm3, -ph_sm3[n_idx], A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
        )
        out["fer"]["SM3_DomTap_ISAA_R3"] = fe_sm3
        out["glrt"]["SM3_DomTap_ISAA_R3"] = eval_template_matched_glrt(
            Y_rx - Y_ul_sm3, x_dl_1x, n_idx, ph_sm3, M, Nsym, Ncp, A_beams, D_dop, cand_lags, fir_lags=fir_lags
        )

        # SM4: IndepMultiTap (with R1 boundary-expandable k_taps)
        Y_sm4, ph_sm4 = steelman_indep_multitap(Y_rx, x_dl_1x, n_idx, pos_lags, L_lead, 1.0, sig2_1x, pre_lags=pre_lags, k_taps=int(r1_params["k_taps"]))
        fe_sm4, _, Y_ul_sm4 = _run_ul_pilot_and_r3_receiver(
            Y_sm4, -ph_sm4[n_idx], A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
        )
        out["fer"]["SM4_IndepMultiTap_R3"] = fe_sm4
        out["glrt"]["SM4_IndepMultiTap_R3"] = eval_template_matched_glrt(
            Y_rx - Y_ul_sm4, x_dl_1x, n_idx, ph_sm4, M, Nsym, Ncp, A_beams, D_dop, cand_lags, fir_lags=fir_lags
        )

        # SM5: Cross-domain Redundant-Lag Calibration + Angular Synchronization
        Y_sm5, ph_sm5, _ = steelman_redundant_cal_angsync(
            Y_rx, x_dl_1x, n_idx, pos_lags, L_lead, 1.0, sig2_1x, pre_lags=pre_lags, k_taps=int(r1_params["k_taps"]), win_half=int(r1_params["win_half"])
        )
        fe_sm5, _, Y_ul_sm5 = _run_ul_pilot_and_r3_receiver(
            Y_sm5, -ph_sm5[n_idx], A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
        )
        out["fer"]["SM5_RedCal_AngSync_R3"] = fe_sm5
        out["glrt"]["SM5_RedCal_AngSync_R3"] = eval_template_matched_glrt(
            Y_rx - Y_ul_sm5, x_dl_1x, n_idx, ph_sm5, M, Nsym, Ncp, A_beams, D_dop, cand_lags, fir_lags=fir_lags
        )

        # SM6: Cross-domain Radar PCI / KLT subspace projection (template-matched!)
        Y_sm6, U_pci = apply_pci_subspace_projection(Y_lin, pci_rank=int(r1_params["pci_rank"]))
        fe_sm6, _, Y_ul_sm6 = _run_ul_pilot_and_r3_receiver(
            Y_sm6, np.zeros(Ntot), A_mod, AH_mod, B_pil_list, X_pil_tmpl, data_idx, AD_lags, Cross_AD_flat, ul_lags, info_bits, N, Ncp, M, c1
        )
        Y_sm6_rad0 = project_out_clutter_after_ul(Y_rx, Y_ul_sm6, np.zeros(M_len))
        _, U_pci_rad = apply_pci_subspace_projection(Y_sm6_rad0, pci_rank=int(r1_params["pci_rank"]))
        out["fer"]["SM6_PCI_KLT_R3"] = fe_sm6
        out["glrt"]["SM6_PCI_KLT_R3"] = eval_template_matched_glrt(
            Y_rx - Y_ul_sm6, x_dl_1x, n_idx, np.zeros(M_len), M, Nsym, Ncp, A_beams, D_dop, cand_lags, fir_lags=fir_lags, U_pci=U_pci_rad
        )
        return out

    # Step A: Disjoint tune-split R1 auto-boundary-expanding tuning
    r1_log = {}
    r1_k = tune_r1_grid_auto_expand(
        eval_fn=lambda k: float(np.mean([
            sim_one_trial(cfg.seed_tune + i * 977, True, True, {"dpss_rank": 1, "bem_order": 16, "k_taps": int(k), "win_half": 3, "pci_rank": 2})["fer"]["SM5_RedCal_AngSync_R3"]
            for i in range(cfg.n_tune)
        ])),
        init_grid=[2, 4, 8],
        expand_high=lambda hi: int(hi + 4) if hi < L_max else None,
        higher_is_better=False,
    )
    r1_log["k_taps"] = r1_k
    frozen_r1 = {"dpss_rank": 1, "bem_order": 16, "k_taps": int(r1_k["best_param"]), "win_half": 3, "pci_rank": 2}

    # Step B: Paired evaluation on unseen eval seeds (H1, H0_cal, H0_val + Line 3 CleanControl)
    fer_acc: Dict[str, List[int]] = {}
    raw_stats: Dict[str, Dict[str, List[float]]] = {}

    for i in range(cfg.n_h1):
        s_i = cfg.seed_eval + i * 10007
        r_imp = sim_one_trial(s_i, True, True, frozen_r1)
        r_cln = sim_one_trial(s_i, True, False, frozen_r1)
        for k, v in {**r_imp["fer"], **r_cln["fer"]}.items():
            fer_acc.setdefault(k, []).append(int(v))
        for k, v in {**r_imp["glrt"], **r_cln["glrt"]}.items():
            raw_stats.setdefault(k, {"T_H0_cal": [], "T_H0_val": [], "T_H1": []})["T_H1"].append(float(v))

    for i in range(cfg.n_h0_cal):
        s_i = cfg.seed_eval + 500000 + i * 10007
        r_imp = sim_one_trial(s_i, False, True, frozen_r1)
        r_cln = sim_one_trial(s_i, False, False, frozen_r1)
        for k, v in {**r_imp["glrt"], **r_cln["glrt"]}.items():
            raw_stats[k]["T_H0_cal"].append(float(v))

    for i in range(cfg.n_h0_val):
        s_i = cfg.seed_eval + 900000 + i * 10007
        r_imp = sim_one_trial(s_i, False, True, frozen_r1)
        r_cln = sim_one_trial(s_i, False, False, frozen_r1)
        for k, v in {**r_imp["glrt"], **r_cln["glrt"]}.items():
            raw_stats[k]["T_H0_val"].append(float(v))

    steelman_names = [
        "SM1_ECA_DPSS_R3", "SM2_JointBEM_PA_R3", "SM3_DomTap_ISAA_R3",
        "SM4_IndepMultiTap_R3", "SM5_RedCal_AngSync_R3", "SM6_PCI_KLT_R3",
    ]
    fer_means = {k: float(np.mean(v)) for k, v in fer_acc.items()}
    radar_summary = {k: calibrate_equal_pfa(st["T_H0_cal"], st["T_H0_val"], st["T_H1"], cfg.pfa_target) for k, st in raw_stats.items()}

    best_comm_sm = min(steelman_names, key=lambda k: fer_means[k])
    best_rad_sm = max(steelman_names, key=lambda k: radar_summary[k]["pd"])

    ratio_l2_l1, ci_lo, ci_hi = paired_bootstrap_ci(fer_acc[best_comm_sm], fer_acc["Line1_Oracle_TrueState_SameCE"], mode="ratio")
    ratio_l2_l3, _, _ = paired_bootstrap_ci(fer_acc[best_comm_sm], fer_acc["Line3_CleanHW_SameEst"], mode="ratio")

    pd_or = 100.0 * radar_summary["Line1_Oracle_TrueState_SameCE"]["pd"]
    pd_sm = 100.0 * radar_summary[best_rad_sm]["pd"]
    pd_l3 = 100.0 * radar_summary["Line3_CleanHW_SameEst"]["pd"]
    pd_l3b = 100.0 * radar_summary["Line3b_Stage1Gifted_Textbook"]["pd"]

    hit_comm = evaluate_r26_hit("fer_floor_ratio", ratio_l2_l1, ratio_l2_l3, ratio_l2_l1 - max(0.0, fer_means["Line3_CleanHW_SameEst"] - fer_means["Line3_CleanHW_TrueH"]))
    hit_rad = evaluate_r26_hit("pd_pp", pd_or - pd_sm, pd_l3 - pd_sm, pd_or - pd_sm)

    payload = {
        "purpose": "Class-A (甲类) Three-Line Teardown Harness Smoke Verification (no topic selected)",
        "elapsed_sec": round(time.time() - t0, 3),
        "invariants": invariants,
        "r1_tuning_log": r1_log,
        "frozen_r1": frozen_r1,
        "fer_means": fer_means,
        "best_comm_steelman": best_comm_sm,
        "best_radar_steelman": best_rad_sm,
        "radar_equal_pfa": radar_summary,
        "three_line_readout": {
            "comm_fer": {
                "Line1_Oracle_TrueState_SameCE": fer_means["Line1_Oracle_TrueState_SameCE"],
                "Line1_Oracle_Full": fer_means["Line1_Oracle_Full"],
                "Line2_BestSteelman": fer_means[best_comm_sm],
                "Line3_CleanHW_SameEst": fer_means["Line3_CleanHW_SameEst"],
                "Line3_CleanHW_TrueH": fer_means["Line3_CleanHW_TrueH"],
                "Line3b_Stage1Gifted_Textbook": fer_means["Line3b_Stage1Gifted_Textbook"],
                "ratio_vs_oracle_ci95": [ratio_l2_l1, ci_lo, ci_hi],
                "hit_eval": hit_comm,
            },
            "radar_pd_pct": {
                "Line1_Oracle_TrueState_SameCE": pd_or,
                "Line2_BestSteelman": pd_sm,
                "Line3_CleanHW_SameEst": pd_l3,
                "Line3b_Stage1Gifted_Textbook": pd_l3b,
                "hit_eval": hit_rad,
            },
        },
        "raw_test_stats": raw_stats,
    }
    save_r26_json(out_json, payload, config=asdict(cfg), has_pd_gate=True)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Round 26 Class-A Three-Line Teardown Testbed")
    parser.add_argument("--self-test", action="store_true", help="Run fast algebraic invariant self-tests only")
    parser.add_argument("--smoke", action="store_true", help="Run full 3-line smoke test and emit Contract-4 JSON")
    parser.add_argument("--out", type=str, default="ideas/r26/smoke_class_a_bench.json", help="Output JSON path")
    args = parser.parse_args()

    if args.self_test and not args.smoke:
        inv = run_self_tests()
        print(json.dumps({"self_test": "PASS", "invariants": inv}, indent=2))
        return

    res = run_smoke_three_line_bench(args.out)
    print(json.dumps({
        "smoke": "PASS",
        "elapsed_sec": res["elapsed_sec"],
        "invariants": res["invariants"],
        "best_comm_steelman": res["best_comm_steelman"],
        "best_radar_steelman": res["best_radar_steelman"],
        "fer_means": res["fer_means"],
        "three_line_readout": res["three_line_readout"],
    }, indent=2))


if __name__ == "__main__":
    main()
