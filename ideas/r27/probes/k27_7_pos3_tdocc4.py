#!/usr/bin/env python3
"""K27-7 Teardown Probe (Batch 2): 3GPP TS 38.211 §6.4.1.1.3 & Table 6.3.2.4.1-2
Multi-User `pos3 = {2, 5, 8, 11}` Time-Domain OCC (`Pos3_2CDM_FD2_TD1` vs `Pos3_FD2_TD2` vs `Pos3_Fourier_TDOCC4`)
Bidirectional Highway/Trackside Doppler Shift-Group Collision in 4-UE UL MU-MIMO.

Pre-registered in `ideas/r27/k_predictions_batch2.md` (committed before any Batch-2 probe).
Strict Contract:
  - Zero-fit pattern invariant `mu_dd` computed purely from pattern matrices before simulation.
  - Matched resource budget: `K = 4` equal-power (`0 dB` near-far) single-antenna mobile UEs -> `M_BS = 8` BS ULA,
    `16 PRBs = 192` subcarriers, `pos3 = {2, 5, 8, 11}` (`4` DMRS symbols, total DMRS energy `192.0` per UE per slot).
  - `U(P)`: removes ONLY cross-UE OCC interference on DMRS (preserving identical per-UE thermal noise and interpolation).
  - `S(P)`: blind noise variance estimate + R1-tuned Joint 4-UE `2D-LMMSE` + Joint 4-UE Space-Delay-Doppler `3D-NOMP` (`X7`)
    + 4 fixed rounds of `R3` vectorized Woodbury `MMSE-PIC` + `Syndrome-SIC` (cancelling decoded UEs on BOTH data and DMRS!).
  - `C(P)`: sets UE speeds to `0 km/h` (static channels with identical multipath delays, angles, gains, and RNG streams).
  - `D(P)`: feeds true transmitted symbols into the 4 `R3` rounds.
"""
import os
for _env in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env, "1")

import argparse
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

N_RB = 16
N_SC = 12 * N_RB  # 192
K_UE = 4
M_BS = 8
L_PATHS = 4
DMRS_SYMS = (2, 5, 8, 11)
DATA_SYMS = tuple(l for l in range(14) if l not in DMRS_SYMS)  # 10 data symbols

PATTERNS = ("Pos3_2CDM_FD2_TD1", "Pos3_FD2_TD2", "Pos3_Fourier_TDOCC4")  # (P_good, P_mid, P_bad)

_POW_DB = np.array([0.0, -1.5, -3.0, -4.5], dtype=np.float64)
PATH_POW = 10.0 ** (_POW_DB / 10.0)
PATH_POW /= np.sum(PATH_POW)

CODEC_UE = BatchedSlotCodec16QAM(n_data_re=len(DATA_SYMS) * N_SC, seed=202707)


def build_pos3_patterns() -> Dict[str, np.ndarray]:
    """Returns `C_dmrs` of shape `(4_dmrs, 192, 4_ue)` per pattern, scrambled by unit-modulus QPSK base sequence,
    satisfying exact per-UE slot pilot energy `sum_{t, k} |C_dmrs[t, k, u]|^2 == 192.0`.
    """
    rng_s = np.random.default_rng(3821107)
    base_qpsk = np.exp(1j * (np.pi / 4.0 + (np.pi / 2.0) * rng_s.integers(0, 4, size=(4, N_SC))))
    W_dft4 = np.exp(1j * 2.0 * np.pi * np.arange(4)[:, None] * np.arange(4)[None, :] / 4.0)

    out = {}
    for nm in PATTERNS:
        C = np.zeros((4, N_SC, K_UE), dtype=np.complex128)
        for ti in range(4):
            if nm == "Pos3_Fourier_TDOCC4":
                # 4 UEs share even Comb-2 tones (96 tones, 2x boost -> total active RE power = 2.0 on even, 0 on odd => avg 1.0/UE)
                for m in range(96):
                    C[ti, 2 * m, :] = W_dft4[ti] * math.sqrt(0.5) * base_qpsk[ti, 2 * m]
            elif nm == "Pos3_FD2_TD2":
                wt0, wt1 = 1.0, (1.0 if (ti % 2 == 0) else -1.0)
                for m in range(96):
                    wf0, wf1 = 1.0, (1.0 if (m % 2 == 0) else -1.0)
                    vec = np.array([wf0 * wt0, wf1 * wt0, wf0 * wt1, wf1 * wt1], dtype=np.complex128)
                    C[ti, 2 * m, :] = vec * math.sqrt(0.5) * base_qpsk[ti, 2 * m]
            else:
                # Pos3_2CDM_FD2_TD1: UE 0,1 on even Comb-2 FD-OCC2; UE 2,3 on odd Comb-2 FD-OCC2; TD-OCC1
                for m in range(96):
                    sgn = 1.0 if (m % 2 == 0) else -1.0
                    C[ti, 2 * m, 0] = math.sqrt(0.5) * base_qpsk[ti, 2 * m]
                    C[ti, 2 * m, 1] = sgn * math.sqrt(0.5) * base_qpsk[ti, 2 * m]
                    C[ti, 2 * m + 1, 2] = math.sqrt(0.5) * base_qpsk[ti, 2 * m + 1]
                    C[ti, 2 * m + 1, 3] = sgn * math.sqrt(0.5) * base_qpsk[ti, 2 * m + 1]
        assert np.allclose(np.sum(np.abs(C) ** 2, axis=(0, 1)), 192.0)
        out[nm] = C
    return out


POS3_MATS = build_pos3_patterns()


def zero_fit_invariants() -> Dict[str, Dict[str, float]]:
    dnus = np.linspace(-0.11, 0.11, 221)
    dtau = np.linspace(-0.024, 0.024, 97)
    l4 = np.asarray(DMRS_SYMS, dtype=np.float64)
    k192 = np.arange(N_SC, dtype=np.float64)
    ph_f = np.exp(-1j * 2.0 * np.pi * k192[:, None] * dtau[None, :])
    ph_t = np.exp(1j * 2.0 * np.pi * dnus[:, None] * l4[None, :])

    out = {}
    for nm, C in POS3_MATS.items():
        mu = 0.0
        for u in range(K_UE):
            for v in range(u + 1, K_UE):
                cuv = np.conj(C[:, :, u]) * C[:, :, v]  # (4, 192)
                tf = ph_t @ (cuv @ ph_f)
                mu = max(mu, float(np.max(np.abs(tf))) / 192.0)
        out[nm] = {"mu_dd": round(mu, 4)}
    assert out["Pos3_2CDM_FD2_TD1"]["mu_dd"] < out["Pos3_FD2_TD2"]["mu_dd"] < out["Pos3_Fourier_TDOCC4"]["mu_dd"]
    assert abs(out["Pos3_Fourier_TDOCC4"]["mu_dd"] - 1.0) < 1e-3
    return out


def draw_4ue_channel(seed: int) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(np.random.SeedSequence([seed, 2707, 0]))
    # Short delay tau in [0, 0.40 us] @ 60 kHz => tau_cyc in [0, 0.024]
    tau_cyc = np.sort(rng.uniform(0.0, 0.024, size=(K_UE, L_PATHS)), axis=1)

    # Bidirectional traffic: UEs 0, 2 forward (+[0.034, 0.050]), UEs 1, 3 opposing (-[0.034, 0.050])
    # Pairwise Doppler difference ~ 0.084 cycles/symbol (right around 1/12 = 0.0833!), with narrow cone spread
    signs = np.array([+1.0, -1.0, +1.0, -1.0], dtype=np.float64)
    base_fd = rng.uniform(0.035, 0.049, size=(K_UE, 1)) * signs[:, None]
    spread = rng.uniform(-0.004, 0.004, size=(K_UE, L_PATHS))
    nu_sym = base_fd + spread  # (4, 4)

    sin_theta = rng.uniform(-0.90, 0.90, size=(K_UE, L_PATHS))
    A_bs = np.exp(1j * np.pi * sin_theta[:, :, None] * np.arange(M_BS, dtype=np.float64)[None, None, :])
    g = (rng.standard_normal((K_UE, L_PATHS)) + 1j * rng.standard_normal((K_UE, L_PATHS))) / math.sqrt(2.0)
    g *= np.sqrt(PATH_POW)[None, :]
    G_path = g[:, :, None] * A_bs  # (4_ue, 4_path, 8_bs)
    return {"tau_cyc": tau_cyc, "nu_sym": nu_sym, "G_path": G_path}


def eval_4ue_slot_channel(ch: Dict[str, np.ndarray], scale_nu: float) -> np.ndarray:
    """Returns `H_slot` of shape `(14, 192, 8_bs, 4_ue)`."""
    tau = ch["tau_cyc"]
    nu = ch["nu_sym"] * scale_nu
    G = ch["G_path"]
    l_arr = np.arange(14, dtype=np.float64)
    k_arr = np.arange(N_SC, dtype=np.float64)
    ph_t = np.exp(1j * 2.0 * np.pi * l_arr[None, :, None] * nu[:, None, :])   # (4_u, 14, 4_l)
    ph_f = np.exp(-1j * 2.0 * np.pi * k_arr[None, :, None] * tau[:, None, :])  # (4_u, 192, 4_l)
    return np.einsum("usl,ukl,ulm->skmu", ph_t, ph_f, G)


def estimate_blind_sigma2_dmrs(Y_dmrs: np.ndarray, pat_name: str) -> float:
    """Estimates blind noise variance on `Y_dmrs (4, 192, 8)` without touching `sigma2_true`."""
    if pat_name != "Pos3_2CDM_FD2_TD1":
        # Odd subcarriers are 100% empty on DMRS!
        return float(max(np.mean(np.abs(Y_dmrs[:, 1::2, :]) ** 2), 1e-5))
    # On Pos3_2CDM_FD2_TD1, de-scramble even Comb-2 (`96` tones): max delay `0.024 * 192 = 4.6` taps,
    # FD-OCC2 shifts by 48 bins -> bins `[16:36]` and `[64:84]` in 96-pt IFFT are pure thermal noise!
    C = POS3_MATS[pat_name]
    ref_even = C[0, 0::2, 0] * math.sqrt(2.0)  # unit-modulus base sequence
    y_de = Y_dmrs[0, 0::2, :] * np.conj(ref_even)[:, None]
    z = np.fft.ifft(y_de, axis=0) * math.sqrt(96.0)
    nbins = np.r_[np.arange(16, 36), np.arange(64, 84)]
    return float(max(np.mean(np.abs(z[nbins]) ** 2), 1e-5))


# =============================================================================
# Estimators: Joint 4-UE 2D-LMMSE (separable time x PRB-local), Joint 3D-NOMP, & Genie U
# =============================================================================

_LMMSE7_CACHE: Dict[Tuple[str, float, float], Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}


def estimate_4ue_joint_lmmse(Y_dmrs: np.ndarray, pat_name: str, sigma2_hat: float, fd_hyp: float, ridge_mul: float) -> np.ndarray:
    """Fast Joint 4-UE `2D-LMMSE` per 4-PRB subband (`48` subcarriers x `4` DMRS symbols) -> `(14, 192, 8, 4)`."""
    key = (pat_name, round(fd_hyp, 4))
    C_full = POS3_MATS[pat_name]  # (4, 192, 4)
    if key not in _LMMSE7_CACHE:
        # Build exact 4-PRB subband (`48` subcarriers) x `4` DMRS symbol operator (translation-invariant across the 4 subbands after base de-scrambling!)
        # Wait: C_full includes base_qpsk which varies by subband — factor out base_qpsk!
        # Even simpler: 4 subbands x (96 or 192 obs) -> cache all 4 subband operators once (`4 x 192x192` = 2 ms once per config!)
        tau_max_h = 0.026
        l_p = np.asarray(DMRS_SYMS, dtype=np.float64)
        l_all = np.arange(14, dtype=np.float64)
        ops = []
        for sb in range(4):
            k_sb = np.arange(48 * sb, 48 * (sb + 1))
            Csb = C_full[:, k_sb, :]  # (4, 48, 4)
            act_mask = np.sum(np.abs(Csb) ** 2, axis=2) > 0.1  # (4, 48)
            t_idx, k_loc_idx = np.nonzero(act_mask)
            k_obs = k_sb[k_loc_idx].astype(np.float64)
            l_obs = l_p[t_idx]
            C_obs = Csb[t_idx, k_loc_idx, :]  # (M_sb, 4), M_sb = 96 or 192

            dk_oo = k_obs[:, None] - k_obs[None, :]
            dl_oo = l_obs[:, None] - l_obs[None, :]
            R_oo = np.exp(-1j * np.pi * dk_oo * tau_max_h) * np.sinc(dk_oo * tau_max_h) * j0(2.0 * np.pi * fd_hyp * dl_oo) * (C_obs @ C_obs.conj().T)

            # Predict on (14, 12_mid_points_every_4_sc -> linear/sinc to 48) OR directly (14 * 48 * 4)?
            # Separate! Predict (4_dmrs, 48, 4_ue) first (`192` targets!), then apply 14x4 temporal Wiener!
            kt_4 = np.tile(k_sb.astype(np.float64), 4)
            lt_4 = np.repeat(l_p, 48)
            dk_to = kt_4[:, None] - k_obs[None, :]
            dl_to = lt_4[:, None] - l_obs[None, :]
            base_to = np.exp(-1j * np.pi * dk_to * tau_max_h) * np.sinc(dk_to * tau_max_h) * j0(2.0 * np.pi * fd_hyp * dl_to)
            R_hy = (base_to[:, None, :] * np.conj(C_obs.T)[None, :, :]).reshape(4 * 48 * K_UE, len(k_obs))
            ops.append((t_idx, k_sb[k_loc_idx], R_oo, R_hy))

        R_t_pp = j0(2.0 * np.pi * fd_hyp * (l_p[:, None] - l_p[None, :]))
        R_t_tp = j0(2.0 * np.pi * fd_hyp * (l_all[:, None] - l_p[None, :]))
        _LMMSE7_CACHE[key] = (ops, R_t_pp, R_t_tp)

    ops, R_t_pp, R_t_tp = _LMMSE7_CACHE[key]
    reg = max(sigma2_hat * ridge_mul, 1e-4)
    H_on_p = np.zeros((4, N_SC, K_UE, M_BS), dtype=np.complex128)
    for sb, (t_idx, k_abs_idx, R_oo, R_hy) in enumerate(ops):
        y_sb = Y_dmrs[t_idx, k_abs_idx, :]  # (M_sb, 8)
        W = np.linalg.solve(R_oo + reg * np.eye(len(R_oo)), R_hy.conj().T).conj().T
        h_sb = (W @ y_sb).reshape(4, 48, K_UE, M_BS)
        H_on_p[:, 48 * sb : 48 * (sb + 1), :, :] = h_sb

    W_time = np.linalg.solve(R_t_pp + 0.02 * np.eye(4), R_t_tp.T).T  # (14, 4)
    H_full = np.einsum("st,tkum->skmu", W_time, H_on_p)
    return H_full


_TAU_G7 = np.linspace(0.0, 0.026, 27)
_NU_G7 = np.linspace(-0.058, 0.058, 30)


def estimate_4ue_joint_3dnomp(Y_dmrs: np.ndarray, pat_name: str, sigma2_hat: float, n_paths_total: int = 16, ridge_gain: float = 1.0) -> np.ndarray:
    """Joint 4-UE Space-Delay-Doppler continuous `3D-NOMP` (`X7`!) on all active DMRS REs across `8` BS antennas."""
    C_full = POS3_MATS[pat_name]
    act = np.sum(np.abs(C_full) ** 2, axis=2) > 0.1
    ti_v, ki_v = np.nonzero(act)
    l_obs = np.asarray(DMRS_SYMS, dtype=np.float64)[ti_v]
    k_obs = ki_v.astype(np.float64)
    C_obs = C_full[ti_v, ki_v, :]  # (M_obs, 4), norm^2 per col = 192.0

    Y_obs = Y_dmrs[ti_v, ki_v, :]  # (M_obs, 8)
    R_res = Y_obs.copy()
    reg = max(sigma2_hat * ridge_gain, 1e-4)

    # Exploit 4x96 or 4x192 separable grid structure for ultra-fast coarse correlation!
    l4 = np.asarray(DMRS_SYMS, dtype=np.float64)
    ph_t4 = np.exp(1j * 2.0 * np.pi * _NU_G7[:, None] * l4[None, :])  # (30, 4)
    k192 = np.arange(N_SC, dtype=np.float64)
    ph_f192 = np.exp(-1j * 2.0 * np.pi * _TAU_G7[:, None] * k192[None, :])  # (27, 192)

    found = []
    for _ in range(n_paths_total):
        # Put R_res back onto (4, 192, 8) grid
        R_grid = np.zeros((4, N_SC, M_BS), dtype=np.complex128)
        R_grid[ti_v, ki_v, :] = R_res
        best_sc = -1.0
        bu, bt, bn = 0, 0.01, 0.0
        for u in range(K_UE):
            Ru = R_grid * np.conj(C_full[:, :, u])[:, :, None]  # (4, 192, 8)
            # Delay correlation first: (27, 4, 8)
            Fd = np.einsum("qk,tkm->qtm", np.conj(ph_f192), Ru)
            # Doppler correlation: (30, 27, 8)
            TD = np.einsum("nt,qtm->nqm", np.conj(ph_t4), Fd)
            sc_mat = np.sum(np.abs(TD) ** 2, axis=2)  # (30, 27)
            inu, it = np.unravel_index(int(np.argmax(sc_mat)), sc_mat.shape)
            if float(sc_mat[inu, it]) > best_sc:
                best_sc = float(sc_mat[inu, it])
                bu, bt, bn = u, float(_TAU_G7[it]), float(_NU_G7[inu])

        cu_v = C_obs[:, bu]
        st_t, st_n = 0.0005, 0.0015
        at0 = cu_v * np.exp(1j * 2.0 * np.pi * (bn * l_obs - bt * k_obs))
        cur_sc = float(np.sum(np.abs(at0.conj() @ R_res) ** 2))
        for _ in range(4):
            for dt in (-st_t, st_t):
                tc = float(np.clip(bt + dt, 0.0, 0.028))
                at = cu_v * np.exp(1j * 2.0 * np.pi * (bn * l_obs - tc * k_obs))
                sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                if sc > cur_sc:
                    bt, cur_sc = tc, sc
            for dn in (-st_n, st_n):
                nc = float(np.clip(bn + dn, -0.062, 0.062))
                at = cu_v * np.exp(1j * 2.0 * np.pi * (nc * l_obs - bt * k_obs))
                sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                if sc > cur_sc:
                    bn, cur_sc = nc, sc
            st_t *= 0.5
            st_n *= 0.5

        found.append((bu, bt, bn))
        A_all = np.column_stack([C_obs[:, u_i] * np.exp(1j * 2.0 * np.pi * (n_i * l_obs - t_i * k_obs)) for u_i, t_i, n_i in found])
        G_est = np.linalg.solve(A_all.conj().T @ A_all + reg * np.eye(len(found)), A_all.conj().T @ Y_obs)
        R_res = Y_obs - A_all @ G_est

    l14 = np.arange(14, dtype=np.float64)
    H_full = np.zeros((14, N_SC, M_BS, K_UE), dtype=np.complex128)
    for idx_f, (u_i, t_i, n_i) in enumerate(found):
        ph_t = np.exp(1j * 2.0 * np.pi * n_i * l14)
        ph_k = np.exp(-1j * 2.0 * np.pi * t_i * k192)
        H_full[:, :, :, u_i] += ph_t[:, None, None] * ph_k[None, :, None] * G_est[idx_f][None, None, :]
    return H_full


def estimate_4ue_genie_u(H_true_slot: np.ndarray, pat_name: str, w_slot: np.ndarray, snr_db: float, scale_nu: float) -> np.ndarray:
    """Genie `U(P)`: observes each UE's DMRS WITHOUT cross-UE OCC interference (same thermal noise `w_slot`!)
    and extracts each UE's 4 paths via continuous single-UE Space-Delay-Doppler `3D-NOMP` across `8` BS antennas!
    """
    sigma2 = 10.0 ** (-snr_db / 10.0)
    C = POS3_MATS[pat_name]  # (4, 192, 4)
    w_dmrs = math.sqrt(sigma2) * w_slot[list(DMRS_SYMS)]  # (4, 192, 8)
    l4 = np.asarray(DMRS_SYMS, dtype=np.float64)
    l14 = np.arange(14, dtype=np.float64)
    k192 = np.arange(N_SC, dtype=np.float64)
    ph_t4 = np.exp(1j * 2.0 * np.pi * _NU_G7[:, None] * l4[None, :])
    ph_f192 = np.exp(-1j * 2.0 * np.pi * _TAU_G7[:, None] * k192[None, :])

    H_u_out = np.zeros((14, N_SC, M_BS, K_UE), dtype=np.complex128)
    for u in range(K_UE):
        Cu = C[:, :, u]  # (4, 192)
        act = np.abs(Cu) > 0.1
        ti_v, ki_v = np.nonzero(act)
        l_obs = l4[ti_v]
        k_obs = ki_v.astype(np.float64)
        cu_obs = Cu[ti_v, ki_v]
        Y_u_obs = H_true_slot[list(DMRS_SYMS)][ti_v, ki_v, :, u] * cu_obs[:, None] + w_dmrs[ti_v, ki_v, :]
        R_res = Y_u_obs.copy()
        reg = max(sigma2 * 1.5, 1e-4)

        found = []
        for _ in range(L_PATHS):
            R_grid = np.zeros((4, N_SC, M_BS), dtype=np.complex128)
            R_grid[ti_v, ki_v, :] = R_res * np.conj(cu_obs)[:, None]
            Fd = np.einsum("qk,tkm->qtm", np.conj(ph_f192), R_grid)
            TD = np.einsum("nt,qtm->nqm", np.conj(ph_t4), Fd)
            sc_mat = np.sum(np.abs(TD) ** 2, axis=2)
            inu, it = np.unravel_index(int(np.argmax(sc_mat)), sc_mat.shape)
            bt, bn = float(_TAU_G7[it]), float(_NU_G7[inu])

            st_t, st_n = 0.0005, 0.0015
            at0 = cu_obs * np.exp(1j * 2.0 * np.pi * (bn * l_obs - bt * k_obs))
            cur_sc = float(np.sum(np.abs(at0.conj() @ R_res) ** 2))
            for _ in range(4):
                for dt in (-st_t, st_t):
                    tc = float(np.clip(bt + dt, 0.0, 0.028))
                    at = cu_obs * np.exp(1j * 2.0 * np.pi * (bn * l_obs - tc * k_obs))
                    sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                    if sc > cur_sc:
                        bt, cur_sc = tc, sc
                for dn in (-st_n, st_n):
                    nc = float(np.clip(bn + dn, -0.062, 0.062))
                    at = cu_obs * np.exp(1j * 2.0 * np.pi * (nc * l_obs - bt * k_obs))
                    sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                    if sc > cur_sc:
                        bn, cur_sc = nc, sc
                st_t *= 0.5
                st_n *= 0.5

            found.append((bt, bn))
            Au = np.column_stack([cu_obs * np.exp(1j * 2.0 * np.pi * (n_i * l_obs - t_i * k_obs)) for t_i, n_i in found])
            Gu = np.linalg.solve(Au.conj().T @ Au + reg * np.eye(len(found)), Au.conj().T @ Y_u_obs)
            R_res = Y_u_obs - Au @ Gu

        for idx_f, (t_i, n_i) in enumerate(found):
            H_u_out[:, :, :, u] += np.exp(1j * 2.0 * np.pi * n_i * l14)[:, None, None] * np.exp(-1j * 2.0 * np.pi * t_i * k192)[None, :, None] * Gu[idx_f][None, None, :]
    return H_u_out


def run_4ue_ul_r3_sic(
    Y_slot: np.ndarray,         # (14, 192, 8_bs)
    H_init: np.ndarray,         # (14, 192, 8_bs, 4_ue)
    pat_name: str,
    sigma2_hat: float,
    tx_data_4ue: np.ndarray,    # (4_ue, 10, 192)
    info_4ue: np.ndarray,       # (4_ue, n_cw, 256)
    use_true_data_in_r3: bool = False,
) -> int:
    """Vectorized Woodbury 4-UE Soft `MMSE-PIC` + `Syndrome-SIC` (cancelling decoded UEs on BOTH data and DMRS!)
    across 4 fixed `R3` outer iterations. Returns number of failed UEs in `0..4`.
    """
    C_dmrs = POS3_MATS[pat_name]  # (4, 192, 4)
    H_hat = H_init.copy()
    n_d = len(DATA_SYMS)
    n_re = n_d * N_SC  # 1920

    x_soft = np.zeros((K_UE, n_d, N_SC), dtype=np.complex128)
    v_soft = np.ones((K_UE, n_d, N_SC), dtype=np.float64)
    synd_passed = [False] * K_UE
    dec_infos = [None] * K_UE

    Y_d_flat = Y_slot[list(DATA_SYMS)].reshape(n_re, M_BS)
    eye8 = np.eye(M_BS, dtype=np.complex128)[None, :, :]

    for r3_it in range(5):
        H_d = H_hat[list(DATA_SYMS)].reshape(n_re, M_BS, K_UE)
        xs = np.transpose(x_soft, (1, 2, 0)).reshape(n_re, K_UE)  # (1920, 4)
        vs = np.transpose(v_soft, (1, 2, 0)).reshape(n_re, K_UE)  # (1920, 4)

        # Residual after subtracting current soft estimates of all 4 UEs
        y_res = Y_d_flat - np.einsum("rmu,ru->rm", H_d, xs) if r3_it > 0 else Y_d_flat
        # Total covariance C_tot[r] = sum_v vs[r,v] h_v h_v^H + sigma2_hat I_8 -> shape (1920, 8, 8)
        HV = H_d * vs[:, None, :]
        C_tot = np.einsum("rmu,rnu->rmn", HV, H_d.conj()) + max(sigma2_hat, 1e-5) * eye8
        C_inv = np.linalg.inv(C_tot)  # (1920, 8, 8) in ~1.2 ms!
        Q = np.einsum("rmn,rnu->rmu", C_inv, H_d)  # (1920, 8, 4)
        gamma = np.maximum(np.real(np.sum(H_d.conj() * Q, axis=1)), 1e-6)  # (1920, 4)

        for u in range(K_UE):
            if synd_passed[u] and not use_true_data_in_r3:
                continue
            gu = gamma[:, u] / np.maximum(1.0 - (vs[:, u] if r3_it > 0 else 1.0) * gamma[:, u], 1e-4)
            proj_res = np.sum(Q[:, :, u].conj() * y_res, axis=1) / gamma[:, u]
            x_est_u = (xs[:, u] + proj_res) if r3_it > 0 else proj_res
            eff_var_u = 1.0 / np.maximum(gu, 1e-5)
            llr_u, _, _ = soft_demap_16qam(x_est_u, eff_var_u)
            dec_u, all_ok, xs_u, vs_u = CODEC_UE.decode_soft_r3(llr_u)
            dec_infos[u] = dec_u
            if all_ok and not use_true_data_in_r3:
                synd_passed[u] = True
                x_soft[u] = xs_u.reshape(n_d, N_SC)
                v_soft[u] = 1e-4
            elif not use_true_data_in_r3:
                x_soft[u] = xs_u.reshape(n_d, N_SC)
                v_soft[u] = vs_u.reshape(n_d, N_SC)

        if r3_it < 4:
            if use_true_data_in_r3:
                x_soft = tx_data_4ue.copy()
                v_soft = np.full_like(v_soft, 1e-4)

            # Multi-user R3 + Syndrome-SIC joint channel refinement across all 14 symbols!
            # Construct full 14-symbol soft regressor matrix X_full[l_s, k, u] (data + exact DMRS!)
            X_full = np.zeros((14, N_SC, K_UE), dtype=np.complex128)
            V_full = np.zeros((14, N_SC, K_UE), dtype=np.float64)
            for ti, lp in enumerate(DMRS_SYMS):
                X_full[lp] = C_dmrs[ti]
            for idx_d, ls in enumerate(DATA_SYMS):
                X_full[ls] = x_soft[:, idx_d, :].T
                V_full[ls] = v_soft[:, idx_d, :].T

            # Per-PRB x 3-mode polynomial temporal basis joint 4-UE LS (`12` unknowns = `4_ue x 3_modes` per PRB!)
            t_v = np.linspace(-1.0, 1.0, 14)
            Bp = np.column_stack([np.ones(14), t_v, t_v ** 2])  # (14, 3)
            phi_out = np.array([np.outer(Bp[l], Bp[l]) for l in range(14)])  # (14, 3, 3)
            for b in range(N_RB):
                sl = slice(12 * b, 12 * b + 12)
                gram = 0.25 * np.eye(3 * K_UE, dtype=np.complex128)
                rhs = np.zeros((3 * K_UE, M_BS), dtype=np.complex128)
                # Weak anchor toward H_init PRB mean so completely undecoded UEs keep their Round-0 channel
                H_in_mean = np.mean(H_init[:, sl, :, :], axis=1)  # (14, 8, 4)
                theta_prior = np.linalg.lstsq(Bp, H_in_mean.reshape(14, -1), rcond=None)[0].reshape(3, M_BS, K_UE).transpose(2, 0, 1).reshape(3 * K_UE, M_BS)
                rhs += 0.25 * theta_prior

                for ls in range(14):
                    Xb = X_full[ls, sl]  # (12, 4)
                    v_sum = float(np.mean(np.sum(V_full[ls, sl], axis=1)))
                    w_ls = 1.0 / max(sigma2_hat + 0.5 * v_sum, 1e-3)
                    Yb = Y_slot[ls, sl]  # (12, 8)
                    # Remove intra-PRB slope from H_init
                    slp_b = H_init[ls, sl] - H_in_mean[ls : ls + 1]  # (12, 8, 4)
                    Y_fl = Yb - np.einsum("ku,kmu->km", Xb, slp_b)
                    Gx = Xb.conj().T @ Xb
                    Rxy = Xb.conj().T @ Y_fl  # (4, 8)
                    gram += w_ls * np.kron(Gx, phi_out[ls])
                    rhs += w_ls * (Rxy[:, None, :] * Bp[ls][None, :, None]).reshape(3 * K_UE, M_BS)

                theta_post = np.linalg.solve(gram, rhs).reshape(K_UE, 3, M_BS)
                h_m_post = np.einsum("lm,umb->lbu", Bp, theta_post)  # (14, 8, 4)
                H_hat[:, sl, :, :] = h_m_post[:, None, :, :] + (H_init[:, sl] - H_in_mean[:, None])

    return sum(score_fer(dec_infos[u], info_4ue[u]) for u in range(K_UE)), sum(int(sp) for sp in synd_passed), float(np.mean(v_soft))


def run_blind_steelman_7(
    Y_slot: np.ndarray,
    pat_name: str,
    sigma2_hat: float,
    cfg: Dict[str, object],
    tx_arr: np.ndarray,
    info_arr: np.ndarray,
    use_true_data_in_r3: bool = False,
) -> int:
    """Identical blind Steelman called on BOTH `S` and `C`: evaluates both the R1-tuned high-mobility
    estimator AND standard static OCC de-spreading (`fd_hyp = 0.002`), selecting whichever hypothesis
    satisfies more blind LDPC codeword syndromes (tie-broken by smaller posterior soft variance)!
    """
    Yd = Y_slot[list(DMRS_SYMS)]
    if cfg["kind"] == "joint_lmmse":
        H_dyn = estimate_4ue_joint_lmmse(Yd, pat_name, sigma2_hat, cfg["fd_hyp"], cfg["ridge_mul"])
    else:
        H_dyn = estimate_4ue_joint_3dnomp(Yd, pat_name, sigma2_hat, cfg["n_paths_total"], cfg["ridge_gain"])
    H_stat = estimate_4ue_joint_lmmse(Yd, pat_name, sigma2_hat, 0.002, 1.0)

    fer_d, n_ok_d, v_d = run_4ue_ul_r3_sic(Y_slot, H_dyn, pat_name, sigma2_hat, tx_arr, info_arr, use_true_data_in_r3)
    if n_ok_d == K_UE and not use_true_data_in_r3:
        return fer_d
    fer_st, n_ok_st, v_st = run_4ue_ul_r3_sic(Y_slot, H_stat, pat_name, sigma2_hat, tx_arr, info_arr, use_true_data_in_r3)
    if use_true_data_in_r3:
        return fer_d if v_d <= v_st else fer_st
    return fer_st if (n_ok_st, -v_st) > (n_ok_d, -v_d) else fer_d


def tune_steelman(tune_seeds: Sequence[int], snr_tune_db: float = 8.0) -> Dict[str, Dict[str, object]]:
    chosen = {}
    sigma2 = 10.0 ** (-snr_tune_db / 10.0)
    for p_idx, pat in enumerate(PATTERNS):
        C_dmrs = POS3_MATS[pat]
        frames = []
        for s in tune_seeds:
            ch = draw_4ue_channel(s)
            H_tr = eval_4ue_slot_channel(ch, scale_nu=1.0)  # (14, 192, 8, 4)
            rng_w = np.random.default_rng(np.random.SeedSequence([s, 2707, 2]))
            w_s = (rng_w.standard_normal((14, N_SC, M_BS)) + 1j * rng_w.standard_normal((14, N_SC, M_BS))) / math.sqrt(2.0)
            Y_dmrs = np.einsum("tkmu,tku->tkm", H_tr[list(DMRS_SYMS)], C_dmrs) + math.sqrt(sigma2) * w_s[list(DMRS_SYMS)]
            s2_hat = estimate_blind_sigma2_dmrs(Y_dmrs, pat)
            frames.append((Y_dmrs, s2_hat, H_tr))

        best_mse = 1e18
        best_cfg = None
        for fd_h in (0.015, 0.045, 0.065):
            for rm in (0.25, 1.0, 4.0):
                mse = 0.0
                for Yd, s2, H_tr in frames:
                    Hp = estimate_4ue_joint_lmmse(Yd, pat, s2, fd_h, rm)
                    mse += float(np.mean(np.abs(Hp - H_tr) ** 2))
                mse /= len(frames)
                if mse < best_mse:
                    best_mse = mse
                    best_cfg = {"kind": "joint_lmmse", "fd_hyp": fd_h, "ridge_mul": rm, "tune_nmse": round(mse, 5)}

        for np_t in (12, 16):
            for rg in (0.5, 2.0):
                mse = 0.0
                for Yd, s2, H_tr in frames:
                    Hp = estimate_4ue_joint_3dnomp(Yd, pat, s2, n_paths_total=np_t, ridge_gain=rg)
                    mse += float(np.mean(np.abs(Hp - H_tr) ** 2))
                mse /= len(frames)
                if mse < best_mse:
                    best_mse = mse
                    best_cfg = {"kind": "joint_3dnomp", "n_paths_total": np_t, "ridge_gain": rg, "tune_nmse": round(mse, 5)}
        chosen[pat] = best_cfg
    return chosen


_G_TUNED7: Dict[str, Dict[str, object]] = {}
_G_SNRS7: List[float] = []


def _init_w7(tuned, snrs):
    global _G_TUNED7, _G_SNRS7
    _G_TUNED7 = tuned
    _G_SNRS7 = snrs


def eval_one_frame(seed: int) -> Tuple[int, Dict[str, Dict[str, Dict[float, int]]]]:
    ch = draw_4ue_channel(seed)
    H_imp = eval_4ue_slot_channel(ch, scale_nu=1.0)
    H_ctl = eval_4ue_slot_channel(ch, scale_nu=0.0)

    info_4ue, tx_4ue = [], []
    for u in range(K_UE):
        rng_b = np.random.default_rng(np.random.SeedSequence([seed, 2707, 1, u]))
        inf_u, flat_u = CODEC_UE.encode(rng_b)
        info_4ue.append(inf_u)
        tx_4ue.append(flat_u.reshape(len(DATA_SYMS), N_SC))
    info_arr = np.array(info_4ue)
    tx_arr = np.array(tx_4ue)

    rng_w = np.random.default_rng(np.random.SeedSequence([seed, 2707, 2]))
    w_slot = (rng_w.standard_normal((14, N_SC, M_BS)) + 1j * rng_w.standard_normal((14, N_SC, M_BS))) / math.sqrt(2.0)

    out_f: Dict[str, Dict[str, Dict[float, int]]] = {}
    for pat in PATTERNS:
        cfg = _G_TUNED7[pat]
        C_dmrs = POS3_MATS[pat]
        X_slot = np.zeros((14, N_SC, K_UE), dtype=np.complex128)
        for ti, lp in enumerate(DMRS_SYMS):
            X_slot[lp] = C_dmrs[ti]
        for idx_d, ls in enumerate(DATA_SYMS):
            X_slot[ls] = tx_arr[:, idx_d, :].T

        Y_clean_imp = np.einsum("skmu,sku->skm", H_imp, X_slot)
        Y_clean_ctl = np.einsum("skmu,sku->skm", H_ctl, X_slot)

        arms = {a: {} for a in ("U", "S", "C", "D", "U_clean")}
        for snr_db in _G_SNRS7:
            sigma2 = 10.0 ** (-snr_db / 10.0)
            Y_imp = Y_clean_imp + math.sqrt(sigma2) * w_slot
            Y_ctl = Y_clean_ctl + math.sqrt(sigma2) * w_slot

            s2_imp = estimate_blind_sigma2_dmrs(Y_imp[list(DMRS_SYMS)], pat)
            s2_ctl = estimate_blind_sigma2_dmrs(Y_ctl[list(DMRS_SYMS)], pat)

            H_u = estimate_4ue_genie_u(H_imp, pat, w_slot, snr_db, scale_nu=1.0)
            H_uc = estimate_4ue_genie_u(H_ctl, pat, w_slot, snr_db, scale_nu=0.0)

            arms["U"][snr_db], _, _ = run_4ue_ul_r3_sic(Y_imp, H_u, pat, s2_imp, tx_arr, info_arr, False)
            arms["S"][snr_db] = run_blind_steelman_7(Y_imp, pat, s2_imp, cfg, tx_arr, info_arr, False)
            arms["C"][snr_db] = run_blind_steelman_7(Y_ctl, pat, s2_ctl, cfg, tx_arr, info_arr, False)
            arms["D"][snr_db] = run_blind_steelman_7(Y_imp, pat, s2_imp, cfg, tx_arr, info_arr, True)
            arms["U_clean"][snr_db], _, _ = run_4ue_ul_r3_sic(Y_ctl, H_uc, pat, s2_ctl, tx_arr, info_arr, False)
        out_f[pat] = arms
    return seed, out_f


def run_batch(eval_seeds: Sequence[int], tuned, snrs: List[float], procs: int):
    agg = {p: {a: {s: [] for s in snrs} for a in ("U", "S", "C", "D", "U_clean")} for p in PATTERNS}
    if procs <= 1:
        _init_w7(tuned, snrs)
        rows = [eval_one_frame(s) for s in eval_seeds]
    else:
        with Pool(processes=procs, initializer=_init_w7, initargs=(tuned, snrs)) as pool:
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
        tune_seeds = list(range(20283000, 20283005))
        eval_seeds = list(range(20284000, 20284006))
        snrs = [-2.0, 4.0, 10.0, 16.0]
    else:
        tune_seeds = list(range(20283000, 20283020))
        eval_seeds = list(range(20284000, 20284200))
        snrs = [float(x) for x in range(-2, 20, 2)]

    tuned = tune_steelman(tune_seeds, snr_tune_db=8.0)
    agg = run_batch(eval_seeds, tuned, snrs, args.procs)

    while snrs[0] > -12.0 + 1e-9:
        need_left = any((np.sum(agg[p][a][snrs[0]]) / float(K_UE * len(eval_seeds))) < 0.10 for p in PATTERNS for a in ("U", "S", "C"))
        if not need_left:
            break
        new_s = float(snrs[0] - 2.0)
        ext = run_batch(eval_seeds, tuned, [new_s], args.procs)
        snrs = [new_s] + snrs
        for p in PATTERNS:
            for a in agg[p]:
                agg[p][a][new_s] = ext[p][a][new_s]

    verdict = evaluate_pattern_teeth_r27(
        patterns_ordered=PATTERNS,
        snr_grid_db=snrs,
        results_by_pat=agg,
        min_n_frames=(6 if args.mode == "smoke" else 200),
        units_per_frame=K_UE,
    )
    elapsed = time.time() - t0
    cfg = {
        "probe_id": "K27-7",
        "batch": 2,
        "mode": args.mode,
        "procs": args.procs,
        "N_RB": N_RB,
        "K_UE": K_UE,
        "M_BS": M_BS,
        "L_PATHS": L_PATHS,
        "zero_fit_invariants": zf,
        "r1_tuned_steelman": tuned,
        "tune_seeds": [tune_seeds[0], tune_seeds[-1], len(tune_seeds)],
        "eval_seeds": [eval_seeds[0], eval_seeds[-1], len(eval_seeds)],
        "elapsed_sec": round(elapsed, 2),
    }
    save_r27_json(args.out, verdict, cfg)
    print(f"[K27-7 {args.mode}] done in {elapsed:.1f}s | mode={verdict['readout_mode']} | HIT={verdict['HIT']}", flush=True)
    if "delta_u_bad_minus_good_db" in verdict:
        print("  LOSS_U:", verdict["loss_u_db"], "Delta_U:", verdict["delta_u_bad_minus_good_db"], verdict["delta_u_ci95"])
        print("  LOSS_C:", verdict["loss_c_db"], "Delta_C:", verdict["delta_c_bad_minus_good_db"], verdict["delta_c_ci95"])
    elif "top2_floor_eval" in verdict:
        print("  Floor eval:", verdict["top2_floor_eval"])


if __name__ == "__main__":
    main()
