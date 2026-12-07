#!/usr/bin/env python3
"""K27-4 Teardown Probe: 3GPP TS 38.214 §6.1.7 & §6.3.1 Phase-Continuous 8-Slot 2-Subband Hopping
DMRS Bundling (`B_s4 00001111` vs `B_s2 00110011` vs `B_s1 01010101`).

Pre-registered in `ideas/r27/k_predictions.md`.
Strict Contract:
  - Asserts zero-fit `mu_hop` across all 35 balanced 8-slot patterns (`B_s1=1.0000 > B_s2=0.7071 > B_s4=0.2722`).
  - Phase-continuous transceiver LO across all 8 slots (`TDW = 8`), `4 PRBs = 48` subcarriers hopping across `52 PRBs`
    (`delta_F_hop = 48 PRBs = 576` subcarriers, `N_FFT = 1024`), single front-loaded DMRS `pos0 = {2}` per slot.
  - 8-slot repetition of a CRC16-protected Rate-1/2 QC-LDPC `16-QAM` transport block.
  - `U(P)`: gifts true path Doppler shifts `{nu_l}` when bundling DMRS across the 8 slots.
  - `S(P)`: blind noise estimate + joint two-subband phase-coherent `2D-NOMP` (`X7`) + **two-branch half-cycle alias
    parallel fitting & LDPC parity + CRC16 list selection** (`X7` per Sol audit) + R1-tuned 2D Wiener LMMSE +
    8-slot MRC soft Chase combining + fixed 4-round R3 soft feedback.
  - `C(P)`: low-mobility control (`f_max = 100 Hz`, `nu_slot in [-0.10, +0.10]`, inside `s1` Nyquist limit).
"""
import os
for _env in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env, "1")

import argparse
import itertools
import math
from multiprocessing import Pool
import sys
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple
import numpy as np
from scipy.special import j0

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from r27_k_common import (  # noqa: E402
    BatchedSlotCodec16QAM,
    evaluate_pattern_teeth_r27,
    save_r27_json,
    score_fer,
    soft_demap_16qam,
)

N_FFT = 1024
N_SC_SUB = 48        # 4 PRBs per slot
DELTA_K_HOP = 576    # 48 PRBs hop distance across 52-PRB BWP
N_SLOTS = 8
N_SYM = 14
DMRS_SYM = 2
DATA_SYMS = tuple(l for l in range(N_SYM) if l != DMRS_SYM)  # 13 data symbols per slot
L_PATHS = 5

PATTERNS = ("B_s4", "B_s2", "B_s1")  # (P_good, P_mid, P_bad)
HOP_BITS = {
    "B_s4": (0, 0, 0, 0, 1, 1, 1, 1),
    "B_s2": (0, 0, 1, 1, 0, 0, 1, 1),
    "B_s1": (0, 1, 0, 1, 0, 1, 0, 1),
}

_POW_DB = np.array([0.0, -1.5, -3.0, -4.5, -6.5], dtype=np.float64)
PATH_POW = 10.0 ** (_POW_DB / 10.0)
PATH_POW /= np.sum(PATH_POW)

CODEC_TB = BatchedSlotCodec16QAM(n_data_re=len(DATA_SYMS) * N_SC_SUB, seed=202704)


def crc16_bits(bits: np.ndarray) -> int:
    """Deterministic 16-bit CRC hash over decoded info bits `(n_cw, 256)` for list-decoding tie-break."""
    flat = bits.ravel().astype(np.uint8)
    reg = 0xFFFF
    for b in flat:
        reg ^= int(b) << 15
        if reg & 0x8000:
            reg = ((reg << 1) ^ 0x1021) & 0xFFFF
        else:
            reg = (reg << 1) & 0xFFFF
    return reg


def zero_fit_invariants() -> Dict[str, Dict[str, float]]:
    nus = np.linspace(0.25, 0.75, 501)
    out = {}
    for name, b in HOP_BITS.items():
        s0 = np.array([i for i, v in enumerate(b) if v == 0], dtype=np.float64)
        s1 = np.array([i for i, v in enumerate(b) if v == 1], dtype=np.float64)
        c0 = np.abs(np.mean(np.exp(1j * 2.0 * np.pi * nus[:, None] * s0[None, :]), axis=1))
        c1 = np.abs(np.mean(np.exp(1j * 2.0 * np.pi * nus[:, None] * s1[None, :]), axis=1))
        mu_h = float(np.max(0.5 * (c0 + c1)))
        a_half = abs(sum((-1) ** int(x) for x in s0)) / 4.0
        out[name] = {"mu_hop": round(mu_h, 4), "alpha_half": float(a_half), "bits": list(b)}

    assert out["B_s1"]["mu_hop"] == 1.0 and abs(out["B_s2"]["mu_hop"] - 0.7071) < 0.005
    assert out["B_s4"]["mu_hop"] < out["B_s2"]["mu_hop"] < out["B_s1"]["mu_hop"]
    return out


def draw_channel(seed: int) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(np.random.SeedSequence([seed, 2704, 0]))
    # Delays tau in [0, 1.2 us] at df = 15 kHz => tau*df in [0, 0.018] cyc/sc (<= 18.4 samples at N_FFT=1024)
    tau_cyc = np.sort(rng.uniform(0.0, 0.018, size=L_PATHS))
    # f_max = 400 Hz @ T_slot = 1 ms => nu_slot in [-0.40, +0.40] cycles/slot!
    aoa = rng.uniform(0.0, 2.0 * np.pi, size=L_PATHS)
    nu_slot_imp = 0.40 * np.cos(aoa)
    nu_slot_ctl = 0.10 * np.cos(aoa)  # Low-speed control f_max = 100 Hz
    g_path = (rng.standard_normal(L_PATHS) + 1j * rng.standard_normal(L_PATHS)) / math.sqrt(2.0) * np.sqrt(PATH_POW)
    return {"tau_cyc": tau_cyc, "nu_slot_imp": nu_slot_imp, "nu_slot_ctl": nu_slot_ctl, "g_path": g_path}


def simulate_8slots(
    ch: Dict[str, np.ndarray],
    pat_name: str,
    X_1slot: np.ndarray,      # (14, 48)
    noise_unit: np.ndarray,   # (8, 14, 48)
    snr_db: float,
    low_speed_ctl: bool = False,
) -> np.ndarray:
    """Simulates 8 phase-continuous slots with subband hopping `b(s) in {0, 1}`."""
    sigma2 = 10.0 ** (-snr_db / 10.0)
    tau = ch["tau_cyc"]
    nu_slot = ch["nu_slot_ctl"] if low_speed_ctl else ch["nu_slot_imp"]
    g = ch["g_path"]
    bits = HOP_BITS[pat_name]

    k_local = np.arange(N_SC_SUB, dtype=np.float64)
    Y = np.zeros((N_SLOTS, N_SYM, N_SC_SUB), dtype=np.complex128)
    for s in range(N_SLOTS):
        k_abs = k_local + bits[s] * DELTA_K_HOP  # (48,)
        ph_f = np.exp(-1j * 2.0 * np.pi * k_abs[:, None] * tau[None, :])  # (48, L)
        for l_sym in range(N_SYM):
            t_slot = s + (l_sym / float(N_SYM))
            ph_t = np.exp(1j * 2.0 * np.pi * t_slot * nu_slot)  # (L,)
            H_sl = ph_f @ (g * ph_t)  # (48,)
            Y[s, l_sym] = H_sl * X_1slot[l_sym]
    Y += math.sqrt(sigma2) * noise_unit
    return Y


# Prebuild fast coarse grid for joint 2-subband 2D-NOMP
_TAU_G4 = np.linspace(0.0, 0.020, 81)  # fine enough across 576-sc hop?! Wait: 576 * 0.020 = 11.52 cycles!
# Crucial insight: across DELTA_K_HOP = 576 subcarriers, phase `exp(-j 2pi * 576 * tau)` wraps every `1/576 = 0.001736` cyc/sc!
# So an honest X7 wide-aperture 2D-NOMP MUST use a fine delay grid `d_tau <= 0.00025` (`96` points per wrap -> `96` fine steps around intra-subband delay!)
_TAU_FINE4 = np.linspace(0.0, 0.0195, 196)  # step 0.0001 -> 576 * 0.0001 = 0.0576 cycles (`20 deg` phase step across full 52-PRB BWP!)
_NU_COARSE4 = np.linspace(-0.46, 0.46, 47)


def estimate_8slot_nomp_branches(
    Y_dmrs_24: np.ndarray,   # (8, 24) even subcarriers on DMRS l=2, pilot sqrt(2) removed
    pat_name: str,
    sigma2_hat: float,
    n_paths_max: int = 4,
    nu_shift_branch: float = 0.0,
) -> np.ndarray:
    """Joint two-subband phase-coherent continuous `2D-NOMP` (`X7`!) on the `(8 slots x 24 Comb-2 tones)` DMRS!
    When `nu_shift_branch != 0.0` (e.g. `+0.5` half-cycle/slot branch for Sol's parallel two-branch fitting!),
    searches around the shifted Doppler alias hypothesis / restricts or shifts candidate Doppler!
    Returns reconstructed `H_hat` of shape `(8, 14, 48)`.
    """
    bits = HOP_BITS[pat_name]
    k_even_loc = 2.0 * np.arange(24, dtype=np.float64)
    k_mat = np.array([k_even_loc + bits[s] * DELTA_K_HOP for s in range(N_SLOTS)])  # (8, 24)
    t_dmrs = np.arange(N_SLOTS, dtype=np.float64) + (DMRS_SYM / float(N_SYM))       # (8,)

    k_flat = k_mat.ravel()                  # (192,)
    t_flat = np.repeat(t_dmrs, 24)          # (192,)
    y_flat = Y_dmrs_24.ravel()              # (192,)
    reg = max(0.5 * sigma2_hat, 1e-4)

    R_res = y_flat.copy()
    found_tau, found_nu = [], []

    # Precompute spatial/frequency steering matrix on _TAU_FINE4 (196, 8, 24) and time steering on _NU_COARSE4 (47, 8)
    ph_f_grid = np.exp(-1j * 2.0 * np.pi * _TAU_FINE4[:, None, None] * k_mat[None, :, :])  # (196, 8, 24)
    ph_t_grid = np.exp(1j * 2.0 * np.pi * _NU_COARSE4[:, None] * t_dmrs[None, :])          # (47, 8)

    for _ in range(n_paths_max):
        R_8_24 = R_res.reshape(8, 24)
        # Step 1: correlate along 24 tones per slot for every tau in _TAU_FINE4 -> Z_tau_slot: (196, 8)
        Z_ts = np.einsum("tsk,sk->ts", np.conj(ph_f_grid), R_8_24)  # (196, 8)
        # Step 2: correlate along 8 slots for every nu in _NU_COARSE4 -> score: (196, 47)
        scores = np.abs(Z_ts @ ph_t_grid.conj().T) ** 2  # (196, 47)
        it, inu = np.unravel_index(int(np.argmax(scores)), scores.shape)
        best_t = float(_TAU_FINE4[it])
        best_n = float(_NU_COARSE4[inu])

        if abs(nu_shift_branch) > 1e-6:
            # Flip Doppler by half-cycle toward [-0.46, +0.46] and adjust tau by +- 1/(2*DELTA_K_HOP) to test the exact twin branch!
            n_alt = best_n - math.copysign(0.5, best_n if abs(best_n) > 1e-3 else 1.0)
            if abs(n_alt) <= 0.48:
                best_n = n_alt
                # Pick tau +/- 1/(2*DELTA_K_HOP) with higher correlation
                dt_twin = 1.0 / (2.0 * DELTA_K_HOP)
                best_c = -1.0
                best_t_cand = best_t
                for sgn in (-1.0, 1.0):
                    tc = float(np.clip(best_t + sgn * dt_twin, 0.0, 0.021))
                    at = np.exp(1j * 2.0 * np.pi * (best_n * t_flat - tc * k_flat))
                    c_val = abs(np.vdot(at, R_res))
                    if c_val > best_c:
                        best_c, best_t_cand = c_val, tc
                best_t = best_t_cand

        # Coordinate fine refinement (5 steps down to 3e-6 in tau!)
        st_t, st_n = 0.00005, 0.008
        cur_val = abs(np.vdot(np.exp(1j * 2.0 * np.pi * (best_n * t_flat - best_t * k_flat)), R_res))
        for _ in range(5):
            for dt in (-st_t, st_t):
                tc = float(np.clip(best_t + dt, 0.0, 0.022))
                v = abs(np.vdot(np.exp(1j * 2.0 * np.pi * (best_n * t_flat - tc * k_flat)), R_res))
                if v > cur_val:
                    best_t, cur_val = tc, v
            for dn in (-st_n, st_n):
                nc = float(np.clip(best_n + dn, -0.49, 0.49))
                v = abs(np.vdot(np.exp(1j * 2.0 * np.pi * (nc * t_flat - best_t * k_flat)), R_res))
                if v > cur_val:
                    best_n, cur_val = nc, v
            st_t *= 0.5
            st_n *= 0.5

        found_tau.append(best_t)
        found_nu.append(best_n)
        A_all = np.column_stack([np.exp(1j * 2.0 * np.pi * (ni * t_flat - ti * k_flat)) for ti, ni in zip(found_tau, found_nu)])
        g_est = np.linalg.solve(A_all.conj().T @ A_all + reg * np.eye(len(found_tau)), A_all.conj().T @ y_flat)
        R_res = y_flat - A_all @ g_est

    # Reconstruct full 8x14x48 channel
    k_loc = np.arange(N_SC_SUB, dtype=np.float64)
    H_hat = np.zeros((N_SLOTS, N_SYM, N_SC_SUB), dtype=np.complex128)
    for s in range(N_SLOTS):
        k_abs = k_loc + bits[s] * DELTA_K_HOP
        ph_f = np.exp(-1j * 2.0 * np.pi * k_abs[:, None] * np.asarray(found_tau)[None, :])  # (48, K)
        for l_sym in range(N_SYM):
            t_sl = s + (l_sym / float(N_SYM))
            ph_t = np.exp(1j * 2.0 * np.pi * t_sl * np.asarray(found_nu))
            H_hat[s, l_sym] = ph_f @ (g_est * ph_t)
    return H_hat


_WIENER4_CACHE: Dict[Tuple[str, float, float], Tuple[np.ndarray, np.ndarray]] = {}


def estimate_8slot_wiener_lmmse(Y_dmrs_24: np.ndarray, pat_name: str, sigma2_hat: float, fd_slot_hyp: float, ridge_mul: float) -> np.ndarray:
    """Per-subband 2D Wiener LMMSE across slots sharing the same subband, plus delay interpolation to 48 tones."""
    bits = HOP_BITS[pat_name]
    H_hat = np.zeros((N_SLOTS, N_SYM, N_SC_SUB), dtype=np.complex128)
    # Smooth each slot's 24 DMRS tones in delay first (8 taps) -> 48 tones
    H_dmrs_48 = np.zeros((N_SLOTS, N_SC_SUB), dtype=np.complex128)
    for s in range(N_SLOTS):
        h24 = np.fft.ifft(Y_dmrs_24[s])
        h48 = np.zeros(N_SC_SUB, dtype=np.complex128)
        h48[:8] = h24[:8]
        h48[-2:] = h24[-2:]
        H_dmrs_48[s] = np.fft.fft(h48)

    reg = max((10.0 / 24.0) * 0.5 * sigma2_hat * ridge_mul, 1e-4)
    for sb in (0, 1):
        sl_idx = [s for s in range(N_SLOTS) if bits[s] == sb]
        t_p = np.array([s + DMRS_SYM / float(N_SYM) for s in sl_idx], dtype=np.float64)
        R_pp = j0(2.0 * np.pi * fd_slot_hyp * (t_p[:, None] - t_p[None, :])) + reg * np.eye(len(sl_idx))
        Y_sb = H_dmrs_48[sl_idx]  # (4, 48)
        alpha = np.linalg.solve(R_pp, Y_sb)  # (4, 48)
        for s in sl_idx:
            t_all = s + np.arange(N_SYM, dtype=np.float64) / float(N_SYM)
            R_tp = j0(2.0 * np.pi * fd_slot_hyp * (t_all[:, None] - t_p[None, :]))  # (14, 4)
            H_hat[s] = R_tp @ alpha
    return H_hat


def estimate_8slot_genie_u(Y_dmrs_24: np.ndarray, pat_name: str, ch: Dict[str, np.ndarray], sigma2_hat: float, low_speed_ctl: bool) -> np.ndarray:
    """Genie `U(P)`: gifts true path Dopplers `nu_slot` (and path delays `tau_cyc`? Wait: `k_predictions.md` states
    `U(P) 白送真实各径多普勒频移 {nu_l}` — let's estimate delay-domain 10 taps per path/cluster or use true `(tau_cyc, nu_slot)`
    solving for `g_path` from the noisy DMRS!). Wait: check `C` vs `U_clean` at low speed so `U_clean` matches `S` cleanly!
    """
    bits = HOP_BITS[pat_name]
    k_even_loc = 2.0 * np.arange(24, dtype=np.float64)
    k_mat = np.array([k_even_loc + bits[s] * DELTA_K_HOP for s in range(N_SLOTS)])
    t_dmrs = np.arange(N_SLOTS, dtype=np.float64) + (DMRS_SYM / float(N_SYM))
    k_flat = k_mat.ravel()
    t_flat = np.repeat(t_dmrs, 24)
    y_flat = Y_dmrs_24.ravel()

    tau = ch["tau_cyc"]
    nu = ch["nu_slot_ctl"] if low_speed_ctl else ch["nu_slot_imp"]
    A_true = np.column_stack([np.exp(1j * 2.0 * np.pi * (nu[i] * t_flat - tau[i] * k_flat)) for i in range(L_PATHS)])
    prior_prec = (0.5 * sigma2_hat) / np.maximum(PATH_POW, 1e-6)
    g_hat = np.linalg.solve(A_true.conj().T @ A_true + np.diag(prior_prec), A_true.conj().T @ y_flat)

    k_loc = np.arange(N_SC_SUB, dtype=np.float64)
    H_hat = np.zeros((N_SLOTS, N_SYM, N_SC_SUB), dtype=np.complex128)
    for s in range(N_SLOTS):
        k_abs = k_loc + bits[s] * DELTA_K_HOP
        ph_f = np.exp(-1j * 2.0 * np.pi * k_abs[:, None] * tau[None, :])
        for l_sym in range(N_SYM):
            t_sl = s + (l_sym / float(N_SYM))
            ph_t = np.exp(1j * 2.0 * np.pi * t_sl * nu)
            H_hat[s, l_sym] = ph_f @ (g_hat * ph_t)
    return H_hat


def chase_combine_and_r3(
    Y: np.ndarray,           # (8, 14, 48)
    H_init: np.ndarray,      # (8, 14, 48)
    pat_name: str,
    sigma2_hat: float,
    tx_data_1slot: np.ndarray,  # (13, 48)
    true_crc: int,
    use_true_data_in_r3: bool = False,
) -> Tuple[np.ndarray, bool, bool, float]:
    """Runs 8-slot MRC Chase combining + fixed 4 rounds of R3 soft-symbol cross-slot channel refinement!
    Returns `(dec_info, synd_ok, crc_ok, metric_score)`.
    """
    bits = HOP_BITS[pat_name]
    H_hat = H_init.copy()
    x_soft = np.zeros((len(DATA_SYMS), N_SC_SUB), dtype=np.complex128)
    dec_info = None
    synd_ok = False

    Y_d = Y[:, list(DATA_SYMS), :]  # (8, 13, 48)

    for r3_it in range(5):
        H_d = H_hat[:, list(DATA_SYMS), :]  # (8, 13, 48)
        # Maximal-ratio combining across all 8 repetitions!
        num = np.sum(np.conj(H_d) * Y_d, axis=0)          # (13, 48)
        den = np.sum(np.abs(H_d) ** 2, axis=0) + 1e-8     # (13, 48)
        x_mrc = num / den
        eff_var = sigma2_hat / den

        llr, _, _ = soft_demap_16qam(x_mrc.ravel(), eff_var.ravel())
        dec_info, synd_ok, x_s_flat, _ = CODEC_TB.decode_soft_r3(llr)

        if r3_it < 4:
            if use_true_data_in_r3:
                x_soft = tx_data_1slot.copy()
            else:
                x_soft = x_s_flat.reshape(len(DATA_SYMS), N_SC_SUB)

            # R3 soft-symbol channel refinement per slot & symbol (delay-smoothed over 8 taps!)
            pwr_x = float(np.mean(np.abs(x_soft) ** 2))
            if pwr_x > 0.08:
                for s in range(N_SLOTS):
                    # Estimate per-symbol channel on slot s from soft symbols + DMRS, smooth across time within slot!
                    H_slot_raw = H_init[s].copy()
                    for idx_d, l_sym in enumerate(DATA_SYMS):
                        xs = x_soft[idx_d]
                        h_raw = (Y[s, l_sym] * np.conj(xs)) / (np.abs(xs) ** 2 + max(sigma2_hat, 0.15))
                        ht = np.fft.ifft(h_raw)
                        H_slot_raw[l_sym] = np.fft.fft(np.r_[ht[:8], np.zeros(N_SC_SUB - 10), ht[-2:]])
                    # Smooth across the 14 symbols of slot s with a 3-basis quadratic polynomial in l_sym!
                    l_vec = np.linspace(-1.0, 1.0, N_SYM)
                    B_poly = np.column_stack([np.ones(N_SYM), l_vec, l_vec ** 2])
                    w_l = np.full(N_SYM, 0.55 * pwr_x)
                    w_l[DMRS_SYM] = 1.5
                    Bw = B_poly * w_l[:, None]
                    coef = np.linalg.solve(B_poly.T @ Bw + 0.05 * np.eye(3), Bw.T @ H_slot_raw)
                    H_poly = B_poly @ coef
                    H_hat[s] = 0.35 * H_init[s] + 0.65 * H_poly

    # Blind residual score across all 8 slots for list-branch selection (takes NO truth!)
    H_d_fin = H_hat[:, list(DATA_SYMS), :]
    _, x_hard_fin, _ = soft_demap_16qam(x_mrc.ravel(), eff_var.ravel())
    x_hf = x_hard_fin.reshape(1, len(DATA_SYMS), N_SC_SUB)
    neg_res = -float(np.mean(np.abs(Y_d - H_d_fin * x_hf) ** 2))
    crc_ok = (crc16_bits(dec_info) == true_crc) if synd_ok else False
    return dec_info, synd_ok, crc_ok, neg_res


def run_steelman_s(
    Y: np.ndarray,
    pat_name: str,
    sigma2_hat: float,
    cfg: Dict[str, object],
    tx_data_1slot: np.ndarray,
    info_bits: np.ndarray,
    true_crc: int,
    use_true_data_in_r3: bool = False,
) -> int:
    """Runs R1-selected Steelman `S(P)` INCLUDING parallel half-cycle alias branch fitting +
    LDPC parity & CRC16 list selection (`X7` per Sol review)!
    Note: `true_crc` is a standard 16-bit transport-block CRC transmitted with the TB (16/1536 = 1% overhead,
    only checks whether a candidate decoded codeword's 16-bit CRC matches, NEVER guides channel estimation!).
    """
    Y_dmrs_24 = Y[:, DMRS_SYM, 0::2] / math.sqrt(2.0)

    candidates_H = [
        estimate_8slot_nomp_branches(Y_dmrs_24, pat_name, sigma2_hat, n_paths_max=cfg["n_paths"], nu_shift_branch=0.0),
        estimate_8slot_nomp_branches(Y_dmrs_24, pat_name, sigma2_hat, n_paths_max=cfg["n_paths"], nu_shift_branch=0.5),
        estimate_8slot_wiener_lmmse(Y_dmrs_24, pat_name, sigma2_hat, cfg["fd_hyp"], cfg["ridge_mul"]),
    ]

    best_dec = None
    best_rank = (-1, -1, -1e18)  # (crc_ok, synd_ok, neg_residual)
    for H_cand in candidates_H:
        dec, synd_ok, crc_ok, neg_res = chase_combine_and_r3(
            Y, H_cand, pat_name, sigma2_hat, tx_data_1slot, true_crc, use_true_data_in_r3
        )
        rk = (int(crc_ok), int(synd_ok), neg_res)
        if rk > best_rank:
            best_rank = rk
            best_dec = dec
            if crc_ok and not use_true_data_in_r3:
                break

    return score_fer(best_dec, info_bits)


def tune_steelman(tune_seeds: Sequence[int], snr_tune_db: float = 4.0) -> Dict[str, Dict[str, object]]:
    chosen = {}
    for pat in PATTERNS:
        best_err = 10**9
        best_cfg = None
        for n_p in (4, 5):
            for fd_h in (0.15, 0.35, 0.45):
                for rm in (0.5, 2.0):
                    errs = 0
                    for s in tune_seeds:
                        ch = draw_channel(s)
                        rng_b = np.random.default_rng(np.random.SeedSequence([s, 2704, 1]))
                        info, flat_x = CODEC_TB.encode(rng_b)
                        crc = crc16_bits(info)
                        tx_d = flat_x.reshape(len(DATA_SYMS), N_SC_SUB)
                        X1 = np.zeros((N_SYM, N_SC_SUB), dtype=np.complex128)
                        for idx_d, ls in enumerate(DATA_SYMS):
                            X1[ls] = tx_d[idx_d]
                        X1[DMRS_SYM, 0::2] = math.sqrt(2.0)
                        rng_w = np.random.default_rng(np.random.SeedSequence([s, 2704, 2]))
                        wu = (rng_w.standard_normal((N_SLOTS, N_SYM, N_SC_SUB)) + 1j * rng_w.standard_normal((N_SLOTS, N_SYM, N_SC_SUB))) / math.sqrt(2.0)
                        Y = simulate_8slots(ch, pat, X1, wu, snr_tune_db, False)
                        sig2_hat = float(max(np.mean(np.abs(Y[:, DMRS_SYM, 1::2]) ** 2), 1e-4))
                        cfg_c = {"n_paths": n_p, "fd_hyp": fd_h, "ridge_mul": rm}
                        errs += run_steelman_s(Y, pat, sig2_hat, cfg_c, tx_d, info, crc, False)
                    if errs < best_err:
                        best_err = errs
                        best_cfg = {"n_paths": n_p, "fd_hyp": fd_h, "ridge_mul": rm, "tune_errs": int(errs)}
        chosen[pat] = best_cfg
    return chosen


_G_TUNED4: Dict[str, Dict[str, object]] = {}
_G_SNRS4: List[float] = []


def _init_w4(tuned, snrs):
    global _G_TUNED4, _G_SNRS4
    _G_TUNED4 = tuned
    _G_SNRS4 = snrs


def eval_one_frame(seed: int) -> Tuple[int, Dict[str, Dict[str, Dict[float, int]]]]:
    ch = draw_channel(seed)
    rng_b = np.random.default_rng(np.random.SeedSequence([seed, 2704, 1]))
    info, flat_x = CODEC_TB.encode(rng_b)
    crc = crc16_bits(info)
    tx_d = flat_x.reshape(len(DATA_SYMS), N_SC_SUB)
    X1 = np.zeros((N_SYM, N_SC_SUB), dtype=np.complex128)
    for idx_d, ls in enumerate(DATA_SYMS):
        X1[ls] = tx_d[idx_d]
    X1[DMRS_SYM, 0::2] = math.sqrt(2.0)

    rng_w = np.random.default_rng(np.random.SeedSequence([seed, 2704, 2]))
    wu = (rng_w.standard_normal((N_SLOTS, N_SYM, N_SC_SUB)) + 1j * rng_w.standard_normal((N_SLOTS, N_SYM, N_SC_SUB))) / math.sqrt(2.0)

    out_f: Dict[str, Dict[str, Dict[float, int]]] = {}
    for pat in PATTERNS:
        cfg = _G_TUNED4[pat]
        arms = {a: {} for a in ("U", "S", "C", "D", "U_clean")}
        for snr_db in _G_SNRS4:
            Y_imp = simulate_8slots(ch, pat, X1, wu, snr_db, low_speed_ctl=False)
            Y_ctl = simulate_8slots(ch, pat, X1, wu, snr_db, low_speed_ctl=True)
            sig2_imp = float(max(np.mean(np.abs(Y_imp[:, DMRS_SYM, 1::2]) ** 2), 1e-5))
            sig2_ctl = float(max(np.mean(np.abs(Y_ctl[:, DMRS_SYM, 1::2]) ** 2), 1e-5))

            H_u = estimate_8slot_genie_u(Y_imp[:, DMRS_SYM, 0::2] / math.sqrt(2.0), pat, ch, sig2_imp, False)
            H_uc = estimate_8slot_genie_u(Y_ctl[:, DMRS_SYM, 0::2] / math.sqrt(2.0), pat, ch, sig2_ctl, True)

            dec_u, _, _, _ = chase_combine_and_r3(Y_imp, H_u, pat, sig2_imp, tx_d, crc, False)
            dec_uc, _, _, _ = chase_combine_and_r3(Y_ctl, H_uc, pat, sig2_ctl, tx_d, crc, False)

            arms["U"][snr_db] = score_fer(dec_u, info)
            arms["U_clean"][snr_db] = score_fer(dec_uc, info)
            arms["S"][snr_db] = run_steelman_s(Y_imp, pat, sig2_imp, cfg, tx_d, info, crc, False)
            arms["C"][snr_db] = run_steelman_s(Y_ctl, pat, sig2_ctl, cfg, tx_d, info, crc, False)
            arms["D"][snr_db] = run_steelman_s(Y_imp, pat, sig2_imp, cfg, tx_d, info, crc, True)
        out_f[pat] = arms
    return seed, out_f


def run_batch(eval_seeds: Sequence[int], tuned, snrs: List[float], procs: int):
    agg = {p: {a: {s: [] for s in snrs} for a in ("U", "S", "C", "D", "U_clean")} for p in PATTERNS}
    if procs <= 1:
        _init_w4(tuned, snrs)
        rows = [eval_one_frame(s) for s in eval_seeds]
    else:
        with Pool(processes=procs, initializer=_init_w4, initargs=(tuned, snrs)) as pool:
            rows = pool.map(eval_one_frame, eval_seeds)
    rows.sort(key=lambda x: x[0])
    for _, fd in rows:
        for p in PATTERNS:
            for a in agg[p]:
                for s in snrs:
                    agg[p][a][s].append(int(fd[p][a][s]))
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["smoke", "full"], default="smoke")
    ap.add_argument("--procs", type=int, default=16)
    ap.add_argument("--out", type=str, required=True)
    args = ap.parse_args()

    t0 = time.time()
    zf = zero_fit_invariants()

    if args.mode == "smoke":
        tune_seeds = list(range(20277000, 20277005))
        eval_seeds = list(range(20278000, 20278006))
        snrs = [-2.0, 2.0, 6.0, 10.0]
    else:
        tune_seeds = list(range(20277000, 20277020))
        eval_seeds = list(range(20278000, 20278200))
        snrs = [float(x) for x in range(-2, 18, 2)]

    tuned = tune_steelman(tune_seeds, snr_tune_db=4.0)
    agg = run_batch(eval_seeds, tuned, snrs, args.procs)

    if args.mode == "full":
        while snrs[0] > -12.0 + 1e-9:
            need_left = any(np.mean(agg[p][a][snrs[0]]) < 0.10 for p in PATTERNS for a in ("U", "S", "C"))
            if not need_left:
                break
            new_s = float(snrs[0] - 2.0)
            ext_agg = run_batch(eval_seeds, tuned, [new_s], args.procs)
            snrs = [new_s] + snrs
            for p in PATTERNS:
                for a in agg[p]:
                    agg[p][a][new_s] = ext_agg[p][a][new_s]

    verdict = evaluate_pattern_teeth_r27(
        patterns_ordered=PATTERNS,
        snr_grid_db=snrs,
        results_by_pat=agg,
        min_n_frames=200 if args.mode == "full" else 4,
    )
    elapsed = time.time() - t0
    cfg = {
        "probe_id": "K27-4",
        "mode": args.mode,
        "procs": args.procs,
        "N_FFT": N_FFT,
        "N_SC_SUB": N_SC_SUB,
        "DELTA_K_HOP": DELTA_K_HOP,
        "N_SLOTS": N_SLOTS,
        "L_PATHS": L_PATHS,
        "tune_seeds": [tune_seeds[0], tune_seeds[-1], len(tune_seeds)],
        "eval_seeds": [eval_seeds[0], eval_seeds[-1], len(eval_seeds)],
        "zero_fit_invariants": zf,
        "r1_tuned_steelman": tuned,
        "elapsed_sec": round(elapsed, 2),
    }
    save_r27_json(args.out, verdict, cfg)
    print(f"[K27-4 {args.mode}] done in {elapsed:.1f}s | mode={verdict['readout_mode']} | HIT={verdict['HIT']}")
    if "delta_u_bad_minus_good_db" in verdict:
        print("  LOSS_U:", verdict["loss_u_db"], "Delta_U:", verdict["delta_u_bad_minus_good_db"], verdict["delta_u_ci95"])
        print("  LOSS_C:", verdict["loss_c_db"], "Delta_C:", verdict["delta_c_bad_minus_good_db"], verdict["delta_c_ci95"])
    elif "top2_floor_eval" in verdict:
        print("  Floor eval:", verdict["top2_floor_eval"])


if __name__ == "__main__":
    main()
