#!/usr/bin/env python3
"""K27-6 Teardown Probe (Batch 2): 3GPP Release 18 Enhanced Type-2 Pair-Clustered `FD-OCC4`
vs Enhanced Type-1 vs Rel-15 Multi-CDM `FD-OCC2` UL MU-MIMO DMRS Cross-User Delay Mismatch
(`Rel15_Type2_2CDM_FD2` vs `Rel18_eType1_CDM0_FD4` vs `Rel18_eType2_CDM0_FD4`, anchored on
3GPP TS 38.211 v18 §6.4.1.1.3 & Zhuang, Hou, Tang, Wang, Shi Jin & Vincent Lau, IEEE TCOM 2026,
doi:10.1109/tcomm.2026.3653853, Fig. 1).

Pre-registered in `ideas/r27/k_predictions_batch2.md` (committed before any Batch-2 probe).
Strict Contract:
  - Zero-fit pattern invariant `E_leak` computed purely from pattern matrices before simulation.
  - Matched resource budget: `K = 4` equal-power (`0 dB` near-far) single-antenna mobile UEs -> `M_BS = 8` BS ULA,
    `16 PRBs = 192` subcarriers, `60 kHz` SCS Extended CP (`4.17 us`), `pos2 = {2, 7, 11}` (`TD-OCC1`,
    per-UE DMRS energy strictly `48.0` per DMRS symbol across all 3 patterns via TS 38.214 CDM power boost).
  - `U(P)`: removes ONLY cross-UE OCC interference on DMRS (preserving identical per-UE thermal noise and interpolation).
  - `S(P)`: blind noise variance estimate (from >=64 empty DMRS REs per symbol) + R1-tuned Joint 4-UE `2D-LMMSE`
    (`Zhuang SA-BCE`) + Joint 4-UE Space-Delay-Doppler continuous `3D-NOMP` (`X7`) + 4 fixed rounds of `R3`
    vectorized Woodbury `MMSE-PIC` + `Syndrome-SIC` (cancelling decoded UEs on BOTH data and DMRS!).
  - `C(P)`: scales multipath delays by `0.244x` from `[0, 2.25 us]` into `[0, 0.55 us]` (`< 0.69 us`),
    keeping path count, powers, angles, Dopplers, and RNG streams identical.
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
L_PATHS = 5
DMRS_SYMS = (2, 7, 11)
DATA_SYMS = tuple(l for l in range(14) if l not in DMRS_SYMS)  # 11 data symbols
FMAX_SYM = 0.030

PATTERNS = ("Rel15_Type2_2CDM_FD2", "Rel18_eType1_CDM0_FD4", "Rel18_eType2_CDM0_FD4")  # (P_good, P_mid, P_bad)

_POW_DB = np.array([0.0, -1.0, -1.8, -2.5, -3.2], dtype=np.float64)
PATH_POW = 10.0 ** (_POW_DB / 10.0)
PATH_POW /= np.sum(PATH_POW)

CODEC_UE = BatchedSlotCodec16QAM(n_data_re=len(DATA_SYMS) * N_SC, seed=202706)


def build_dmrs_patterns() -> Dict[str, np.ndarray]:
    """Returns `C_dmrs` of shape `(3_dmrs, 192, 4_ue)` per pattern, scrambled by QPSK base sequence,
    with exact per-UE DMRS symbol energy `sum_k |C_dmrs[t, k, u]|^2 == 48.0` (`144.0` per slot).
    """
    rng_s = np.random.default_rng(3821106)
    base_qpsk = np.exp(1j * (np.pi / 4.0 + (np.pi / 2.0) * rng_s.integers(0, 4, size=(len(DMRS_SYMS), N_SC))))
    w4_e2 = np.array([[1, 1, 1, 1], [1, -1, 1, -1], [1, 1, -1, -1], [1, -1, -1, 1]], dtype=np.complex128)  # (4_ue, 4_tone)

    out = {}
    for nm in PATTERNS:
        C = np.zeros((len(DMRS_SYMS), N_SC, K_UE), dtype=np.complex128)
        for ti in range(len(DMRS_SYMS)):
            if nm == "Rel18_eType2_CDM0_FD4":
                # CDM Group 0: {0, 1, 6, 7} + 12*n (64 tones, boost 3x -> |c|^2 = 3/4, sum = 48.0)
                for n in range(N_RB):
                    for q_idx, off in enumerate((0, 1, 6, 7)):
                        k = 12 * n + off
                        C[ti, k, :] = w4_e2[:, q_idx] * math.sqrt(0.75) * base_qpsk[ti, k]
            elif nm == "Rel18_eType1_CDM0_FD4":
                # Comb-2 even tones: 2*m (96 tones, boost 2x -> |c|^2 = 2/4 = 0.5, sum = 48.0)
                for m in range(96):
                    k = 2 * m
                    phasor = np.exp(1j * 2.0 * np.pi * m * np.arange(4) / 4.0)
                    C[ti, k, :] = phasor * math.sqrt(0.5) * base_qpsk[ti, k]
            else:
                # Rel15_Type2_2CDM_FD2: UE 0,1 on CDM0 {0,1,6,7}+12n FD2; UE 2,3 on CDM1 {2,3,8,9}+12n FD2 (boost 1.5x -> |c|^2 = 0.75)
                for n in range(N_RB):
                    for base_off, u_pair in ((0, (0, 1)), (2, (2, 3))):
                        for h_half in (0, 6):
                            for b_bit in (0, 1):
                                k = 12 * n + h_half + base_off + b_bit
                                sgn = 1.0 if (b_bit == 0) else -1.0
                                C[ti, k, u_pair[0]] = math.sqrt(0.75) * base_qpsk[ti, k]
                                C[ti, k, u_pair[1]] = sgn * math.sqrt(0.75) * base_qpsk[ti, k]
        assert np.allclose(np.sum(np.abs(C[0]) ** 2, axis=0), 48.0)
        out[nm] = C
    return out


DMRS6_MATS = build_dmrs_patterns()


def zero_fit_invariants() -> Dict[str, Dict[str, float]]:
    taus = np.linspace(0.0, 0.135, 271)
    dt_f = (taus[:, None] - taus[None, :]).ravel()
    out = {}
    for nm, C in DMRS6_MATS.items():
        C0 = C[0]  # (192, 4)
        act_k = np.flatnonzero(np.sum(np.abs(C0) ** 2, axis=1) > 0.1)
        kv = act_k.astype(np.float64)
        Cm = C0[act_k]
        ph = np.exp(-1j * 2.0 * np.pi * kv[:, None] * dt_f[None, :])
        e_leak = 0.0
        mu_max = 0.0
        for u in range(K_UE):
            for v in range(u + 1, K_UE):
                ip = np.abs((np.conj(Cm[:, u]) * Cm[:, v]) @ ph) / 48.0
                mu_max = max(mu_max, float(np.max(ip)))
                e_leak += float(np.mean(ip ** 2))
        out[nm] = {"E_leak": round(e_leak, 5), "mu_max": round(mu_max, 4)}
    assert out["Rel15_Type2_2CDM_FD2"]["E_leak"] < out["Rel18_eType1_CDM0_FD4"]["E_leak"] < out["Rel18_eType2_CDM0_FD4"]["E_leak"]
    return out


def draw_4ue_channel(seed: int) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(np.random.SeedSequence([seed, 2706, 0]))
    # Extended-CP multipath delays in [0, 2.25 us] @ 60 kHz => tau_cyc in [0, 0.135] (< N_CP/N_FFT = 0.25, zero ISI!)
    tau_cyc = np.zeros((K_UE, L_PATHS), dtype=np.float64)
    for u in range(K_UE):
        t_e = rng.uniform(0.0, 0.055, size=2)
        t_l = rng.uniform(0.055, 0.135, size=3)
        tau_cyc[u] = np.sort(np.concatenate([t_e, t_l]))

    aoa_d = rng.uniform(0.0, 2.0 * np.pi, size=(K_UE, L_PATHS))
    nu_sym = FMAX_SYM * np.cos(aoa_d)

    sin_theta = rng.uniform(-0.90, 0.90, size=(K_UE, L_PATHS))
    A_bs = np.exp(1j * np.pi * sin_theta[:, :, None] * np.arange(M_BS, dtype=np.float64)[None, None, :])
    g = (rng.standard_normal((K_UE, L_PATHS)) + 1j * rng.standard_normal((K_UE, L_PATHS))) / math.sqrt(2.0)
    g *= np.sqrt(PATH_POW)[None, :]
    G_path = g[:, :, None] * A_bs
    return {"tau_cyc": tau_cyc, "nu_sym": nu_sym, "G_path": G_path}


def eval_4ue_slot_channel(ch: Dict[str, np.ndarray], delay_scale: float) -> np.ndarray:
    tau = ch["tau_cyc"] * delay_scale
    nu = ch["nu_sym"]
    G = ch["G_path"]
    l_arr = np.arange(14, dtype=np.float64)
    k_arr = np.arange(N_SC, dtype=np.float64)
    ph_t = np.exp(1j * 2.0 * np.pi * l_arr[None, :, None] * nu[:, None, :])
    ph_f = np.exp(-1j * 2.0 * np.pi * k_arr[None, :, None] * tau[:, None, :])
    return np.einsum("usl,ukl,ulm->skmu", ph_t, ph_f, G)


def estimate_blind_sigma2(Y_dmrs: np.ndarray, pat_name: str) -> float:
    """Exact blind noise variance from the >=64 empty DMRS REs per symbol (unoccupied CDM groups)!"""
    C0 = DMRS6_MATS[pat_name][0]
    empty_k = np.flatnonzero(np.sum(np.abs(C0) ** 2, axis=1) < 1e-6)
    assert len(empty_k) >= 64
    return float(max(np.mean(np.abs(Y_dmrs[:, empty_k, :]) ** 2), 1e-5))


_LMMSE6_CACHE: Dict[Tuple[str, float], Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}


def estimate_4ue_sabc_lmmse(Y_dmrs: np.ndarray, pat_name: str, sigma2_hat: float, tau_max_hyp: float, ridge_mul: float) -> np.ndarray:
    """Exact Joint 4-UE Frequency-Domain Bayesian MMSE (`Zhuang TCOM 2026 SA-BCE`) per DMRS symbol
    (`64` or `96` or `128` active tones -> exact joint 4-UE `192 x K_UE` reconstruction), followed by
    3-tap temporal Wiener interpolation across `pos2 = {2, 7, 11}`!
    """
    key = (pat_name, round(tau_max_hyp, 4))
    C_all = DMRS6_MATS[pat_name]
    if key not in _LMMSE6_CACHE:
        # Factor out base_qpsk on each DMRS symbol so the spatial-frequency covariance is symbol-invariant!
        C0 = C_all[0]  # (192, 4)
        act_k = np.flatnonzero(np.sum(np.abs(C0) ** 2, axis=1) > 0.1)
        kv = act_k.astype(np.float64)
        dk_oo = kv[:, None] - kv[None, :]
        Rf_oo = np.exp(-1j * np.pi * dk_oo * tau_max_hyp) * np.sinc(dk_oo * tau_max_hyp)

        k_full = np.arange(N_SC, dtype=np.float64)
        dk_to = k_full[:, None] - kv[None, :]
        Rf_to = np.exp(-1j * np.pi * dk_to * tau_max_hyp) * np.sinc(dk_to * tau_max_hyp)

        l_p = np.asarray(DMRS_SYMS, dtype=np.float64)
        l_14 = np.arange(14, dtype=np.float64)
        R_t_pp = j0(2.0 * np.pi * FMAX_SYM * (l_p[:, None] - l_p[None, :]))
        R_t_tp = j0(2.0 * np.pi * FMAX_SYM * (l_14[:, None] - l_p[None, :]))
        _LMMSE6_CACHE[key] = (act_k, Rf_oo, Rf_to, R_t_pp, R_t_tp)

    act_k, Rf_oo, Rf_to, R_t_pp, R_t_tp = _LMMSE6_CACHE[key]
    reg = max(sigma2_hat * ridge_mul, 1e-4)
    H_on_p = np.zeros((len(DMRS_SYMS), N_SC, K_UE, M_BS), dtype=np.complex128)
    for ti in range(len(DMRS_SYMS)):
        Ct = C_all[ti, act_k, :]  # (Na, 4)
        R_yy = Rf_oo * (Ct @ Ct.conj().T) + reg * np.eye(len(act_k))
        R_hy = (Rf_to[:, None, :] * np.conj(Ct.T)[None, :, :]).reshape(N_SC * K_UE, len(act_k))
        W = np.linalg.solve(R_yy, R_hy.conj().T).conj().T
        H_on_p[ti] = (W @ Y_dmrs[ti, act_k, :]).reshape(N_SC, K_UE, M_BS)

    W_t = np.linalg.solve(R_t_pp + 0.02 * np.eye(len(DMRS_SYMS)), R_t_tp.T).T
    return np.einsum("st,tkum->skmu", W_t, H_on_p)


_TAU_G6 = np.linspace(0.0, 0.140, 71)
_NU_G6 = np.linspace(-0.036, 0.036, 13)


def estimate_4ue_joint_3dnomp(Y_dmrs: np.ndarray, pat_name: str, sigma2_hat: float, n_paths_total: int = 20, ridge_gain: float = 1.0) -> np.ndarray:
    """Joint 4-UE Space-Delay-Doppler continuous `3D-NOMP` (`X7`!) across all active DMRS REs and `8` BS antennas."""
    C_full = DMRS6_MATS[pat_name]
    act = np.sum(np.abs(C_full) ** 2, axis=2) > 0.1
    ti_v, ki_v = np.nonzero(act)
    l_obs = np.asarray(DMRS_SYMS, dtype=np.float64)[ti_v]
    k_obs = ki_v.astype(np.float64)
    C_obs = C_full[ti_v, ki_v, :]

    Y_obs = Y_dmrs[ti_v, ki_v, :]
    R_res = Y_obs.copy()
    reg = max(sigma2_hat * ridge_gain, 1e-4)

    l3 = np.asarray(DMRS_SYMS, dtype=np.float64)
    ph_t3 = np.exp(1j * 2.0 * np.pi * _NU_G6[:, None] * l3[None, :])
    k192 = np.arange(N_SC, dtype=np.float64)
    ph_f192 = np.exp(-1j * 2.0 * np.pi * _TAU_G6[:, None] * k192[None, :])
    pdp_w6 = np.exp(-0.35 * (_TAU_G6 / 0.140))[None, :]  # gentle causal PDP tie-breaker!

    found = []
    for _ in range(n_paths_total):
        R_grid = np.zeros((len(DMRS_SYMS), N_SC, M_BS), dtype=np.complex128)
        R_grid[ti_v, ki_v, :] = R_res
        best_sc = -1.0
        bu, bt, bn = 0, 0.02, 0.0
        for u in range(K_UE):
            Ru = R_grid * np.conj(C_full[:, :, u])[:, :, None]
            Fd = np.einsum("qk,tkm->qtm", np.conj(ph_f192), Ru)
            TD = np.einsum("nt,qtm->nqm", np.conj(ph_t3), Fd)
            sc_mat = np.sum(np.abs(TD) ** 2, axis=2) * pdp_w6
            inu, it = np.unravel_index(int(np.argmax(sc_mat)), sc_mat.shape)
            if float(sc_mat[inu, it]) > best_sc:
                best_sc = float(sc_mat[inu, it])
                bu, bt, bn = u, float(_TAU_G6[it]), float(_NU_G6[inu])

        cu_v = C_obs[:, bu]
        st_t, st_n = 0.0008, 0.0015
        at0 = cu_v * np.exp(1j * 2.0 * np.pi * (bn * l_obs - bt * k_obs))
        cur_sc = float(np.sum(np.abs(at0.conj() @ R_res) ** 2))
        for _ in range(4):
            for dt in (-st_t, st_t):
                tc = float(np.clip(bt + dt, 0.0, 0.142))
                at = cu_v * np.exp(1j * 2.0 * np.pi * (bn * l_obs - tc * k_obs))
                sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                if sc > cur_sc:
                    bt, cur_sc = tc, sc
            for dn in (-st_n, st_n):
                nc = float(np.clip(bn + dn, -0.040, 0.040))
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


def estimate_4ue_genie_u(H_true_slot: np.ndarray, pat_name: str, w_slot: np.ndarray, snr_db: float, tau_max_hyp: float) -> np.ndarray:
    """Genie `U(P)`: observes each UE's DMRS WITHOUT cross-UE OCC interference (same thermal noise `w_slot`!)
    and reconstructs `(14, 192, 8, 4)` via single-UE continuous `3D-NOMP` (`5` paths/UE)!
    """
    sigma2 = 10.0 ** (-snr_db / 10.0)
    C_all = DMRS6_MATS[pat_name]
    w_dmrs = math.sqrt(sigma2) * w_slot[list(DMRS_SYMS)]
    l3 = np.asarray(DMRS_SYMS, dtype=np.float64)
    l14 = np.arange(14, dtype=np.float64)
    k192 = np.arange(N_SC, dtype=np.float64)
    ph_t3 = np.exp(1j * 2.0 * np.pi * _NU_G6[:, None] * l3[None, :])
    ph_f192 = np.exp(-1j * 2.0 * np.pi * _TAU_G6[:, None] * k192[None, :])
    pdp_w6 = np.exp(-0.35 * (_TAU_G6 / 0.140))[None, :]

    H_out = np.zeros((14, N_SC, M_BS, K_UE), dtype=np.complex128)
    for u in range(K_UE):
        Cu = C_all[:, :, u]
        act = np.abs(Cu) > 0.1
        ti_v, ki_v = np.nonzero(act)
        l_obs = l3[ti_v]
        k_obs = ki_v.astype(np.float64)
        cu_obs = Cu[ti_v, ki_v]
        Y_u_obs = H_true_slot[list(DMRS_SYMS)][ti_v, ki_v, :, u] * cu_obs[:, None] + w_dmrs[ti_v, ki_v, :]
        R_res = Y_u_obs.copy()
        reg = max(sigma2 * 1.5, 1e-4)

        found = []
        for _ in range(L_PATHS):
            R_grid = np.zeros((len(DMRS_SYMS), N_SC, M_BS), dtype=np.complex128)
            R_grid[ti_v, ki_v, :] = R_res * np.conj(cu_obs)[:, None]
            Fd = np.einsum("qk,tkm->qtm", np.conj(ph_f192), R_grid)
            TD = np.einsum("nt,qtm->nqm", np.conj(ph_t3), Fd)
            sc_mat = np.sum(np.abs(TD) ** 2, axis=2) * pdp_w6
            inu, it = np.unravel_index(int(np.argmax(sc_mat)), sc_mat.shape)
            bt, bn = float(_TAU_G6[it]), float(_NU_G6[inu])

            st_t, st_n = 0.0008, 0.0015
            at0 = cu_obs * np.exp(1j * 2.0 * np.pi * (bn * l_obs - bt * k_obs))
            cur_sc = float(np.sum(np.abs(at0.conj() @ R_res) ** 2))
            for _ in range(4):
                for dt in (-st_t, st_t):
                    tc = float(np.clip(bt + dt, 0.0, 0.142))
                    at = cu_obs * np.exp(1j * 2.0 * np.pi * (bn * l_obs - tc * k_obs))
                    sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                    if sc > cur_sc:
                        bt, cur_sc = tc, sc
                for dn in (-st_n, st_n):
                    nc = float(np.clip(bn + dn, -0.040, 0.040))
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
            H_out[:, :, :, u] += np.exp(1j * 2.0 * np.pi * n_i * l14)[:, None, None] * np.exp(-1j * 2.0 * np.pi * t_i * k192)[None, :, None] * Gu[idx_f][None, None, :]
    return H_out


def run_4ue_ul_r3_sic(
    Y_slot: np.ndarray,
    H_init: np.ndarray,
    pat_name: str,
    sigma2_hat: float,
    tx_data_4ue: np.ndarray,
    info_4ue: np.ndarray,
    tau_max_hyp: float,
    use_true_data_in_r3: bool = False,
) -> int:
    """Vectorized Woodbury 4-UE Soft `MMSE-PIC` + `Syndrome-SIC` (cancelling decoded UEs on BOTH data and DMRS!)
    across 4 fixed `R3` outer iterations.
    """
    C_dmrs = DMRS6_MATS[pat_name]
    H_hat = H_init.copy()
    n_d = len(DATA_SYMS)
    n_re = n_d * N_SC

    x_soft = np.zeros((K_UE, n_d, N_SC), dtype=np.complex128)
    v_soft = np.ones((K_UE, n_d, N_SC), dtype=np.float64)
    synd_passed = [False] * K_UE
    dec_infos = [None] * K_UE

    Y_d_flat = Y_slot[list(DATA_SYMS)].reshape(n_re, M_BS)
    eye8 = np.eye(M_BS, dtype=np.complex128)[None, :, :]

    for r3_it in range(5):
        H_d = H_hat[list(DATA_SYMS)].reshape(n_re, M_BS, K_UE)
        xs = np.transpose(x_soft, (1, 2, 0)).reshape(n_re, K_UE)
        vs = np.transpose(v_soft, (1, 2, 0)).reshape(n_re, K_UE)

        y_res = Y_d_flat - np.einsum("rmu,ru->rm", H_d, xs) if r3_it > 0 else Y_d_flat
        HV = H_d * vs[:, None, :]
        C_tot = np.einsum("rmu,rnu->rmn", HV, H_d.conj()) + max(sigma2_hat, 1e-5) * eye8
        C_inv = np.linalg.inv(C_tot)
        Q = np.einsum("rmn,rnu->rmu", C_inv, H_d)
        gamma = np.maximum(np.real(np.sum(H_d.conj() * Q, axis=1)), 1e-6)

        newly_decoded = False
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
                newly_decoded = True
                x_soft[u] = xs_u.reshape(n_d, N_SC)
                v_soft[u] = 1e-4
            elif not use_true_data_in_r3:
                x_soft[u] = xs_u.reshape(n_d, N_SC)
                v_soft[u] = vs_u.reshape(n_d, N_SC)

        if r3_it < 4:
            if use_true_data_in_r3:
                x_soft = tx_data_4ue.copy()
                v_soft = np.full_like(v_soft, 1e-4)

            # Delay-windowed (`30` taps > `0.135 * 192 = 25.9` taps!) multi-user soft-symbol + DMRS channel update!
            # Step 1: If any UE passed syndrome (or soft symbols have energy), update each UE's channel on data + DMRS
            for u in range(K_UE):
                v_u_mean = float(np.mean(v_soft[u]))
                if v_u_mean > 0.85:
                    continue
                # Subtract OTHER users' current soft/hard signal from Y_slot on data symbols!
                H_u_new = H_hat[:, :, :, u].copy()
                for idx_d, ls in enumerate(DATA_SYMS):
                    y_clean_u = Y_slot[ls].copy()
                    for v_oth in range(K_UE):
                        if v_oth != u:
                            y_clean_u -= H_hat[ls, :, :, v_oth] * x_soft[v_oth, idx_d, :, None]
                    xu = x_soft[u, idx_d]  # (192,)
                    reg_u = max(sigma2_hat + 1.2 * v_u_mean, 0.08)
                    w_x = (np.abs(xu) ** 2) / (np.abs(xu) ** 2 + reg_u)
                    h_raw = (y_clean_u * np.conj(xu)[:, None]) / (np.abs(xu)[:, None] ** 2 + reg_u)
                    h_comb = w_x[:, None] * h_raw + (1.0 - w_x)[:, None] * H_hat[ls, :, :, u]
                    ht = np.fft.ifft(h_comb, axis=0)
                    ht_win = np.zeros_like(ht)
                    ht_win[:30] = ht[:30]
                    ht_win[-4:] = ht[-4:]
                    H_u_new[ls] = np.fft.fft(ht_win, axis=0)
                # Smooth smoothly across all 14 symbols with quadratic polynomial
                t_v = np.linspace(-1.0, 1.0, 14)
                Bp = np.column_stack([np.ones(14), t_v, t_v ** 2])
                w_l = np.full(14, 0.65 * (1.0 - v_u_mean))
                for lp in DMRS_SYMS:
                    w_l[lp] = 1.0
                Bw = Bp * w_l[:, None]
                coef = np.linalg.solve(Bp.T @ Bw + 0.05 * np.eye(3), Bw.T @ H_u_new.reshape(14, -1))
                H_hat[:, :, :, u] = 0.25 * H_init[:, :, :, u] + 0.75 * (Bp @ coef).reshape(14, N_SC, M_BS)

            # Step 2: If any UE newly passed LDPC syndrome, ALSO cancel its reconstructed DMRS from Y_dmrs and re-run SA-BCE for undecoded UEs!
            if newly_decoded and any(not sp for sp in synd_passed):
                Y_dmrs_sic = Y_slot[list(DMRS_SYMS)].copy()
                for u_dec in range(K_UE):
                    if synd_passed[u_dec]:
                        for ti, lp in enumerate(DMRS_SYMS):
                            Y_dmrs_sic[ti] -= H_hat[lp, :, :, u_dec] * C_dmrs[ti, :, u_dec][:, None]
                H_re = estimate_4ue_sabc_lmmse(Y_dmrs_sic, pat_name, sigma2_hat, tau_max_hyp, ridge_mul=1.0)
                for u_undec in range(K_UE):
                    if not synd_passed[u_undec]:
                        H_hat[:, :, :, u_undec] = 0.5 * H_hat[:, :, :, u_undec] + 0.5 * H_re[:, :, :, u_undec]

    return sum(score_fer(dec_infos[u], info_4ue[u]) for u in range(K_UE)), sum(int(sp) for sp in synd_passed), float(np.mean(v_soft))


def run_blind_steelman_6(
    Y_slot: np.ndarray,
    pat_name: str,
    sigma2_hat: float,
    cfg: Dict[str, object],
    tx_arr: np.ndarray,
    info_arr: np.ndarray,
    use_true_data_in_r3: bool = False,
) -> int:
    """Identical blind Steelman called on BOTH `S` and `C`: runs both the R1-tuned Extended-CP
    estimator AND standard Normal-CP short-delay `SA-BCE` (`tau_max = 0.038`), selecting whichever
    hypothesis satisfies more blind LDPC codeword syndromes (tie-broken by smaller posterior soft variance)!
    """
    Yd = Y_slot[list(DMRS_SYMS)]
    if cfg["kind"] == "sabc_lmmse":
        H_ext = estimate_4ue_sabc_lmmse(Yd, pat_name, sigma2_hat, cfg["tau_max_hyp"], cfg["ridge_mul"])
    else:
        H_ext = estimate_4ue_joint_3dnomp(Yd, pat_name, sigma2_hat, cfg["n_paths_total"], cfg["ridge_gain"])
    H_short = estimate_4ue_sabc_lmmse(Yd, pat_name, sigma2_hat, 0.038, 1.0)

    fer_e, n_ok_e, v_e = run_4ue_ul_r3_sic(Y_slot, H_ext, pat_name, sigma2_hat, tx_arr, info_arr, cfg["tau_max_hyp"], use_true_data_in_r3)
    if n_ok_e == K_UE and not use_true_data_in_r3:
        return fer_e
    fer_sh, n_ok_sh, v_sh = run_4ue_ul_r3_sic(Y_slot, H_short, pat_name, sigma2_hat, tx_arr, info_arr, 0.038, use_true_data_in_r3)
    if use_true_data_in_r3:
        return fer_e if v_e <= v_sh else fer_sh
    return fer_sh if (n_ok_sh, -v_sh) > (n_ok_e, -v_e) else fer_e


def tune_steelman(tune_seeds: Sequence[int], snr_tune_db: float = 8.0) -> Dict[str, Dict[str, object]]:
    chosen = {}
    sigma2 = 10.0 ** (-snr_tune_db / 10.0)
    for pat in PATTERNS:
        C_dmrs = DMRS6_MATS[pat]
        frames = []
        for s in tune_seeds:
            ch = draw_4ue_channel(s)
            H_tr = eval_4ue_slot_channel(ch, delay_scale=1.0)
            rng_w = np.random.default_rng(np.random.SeedSequence([s, 2706, 2]))
            w_s = (rng_w.standard_normal((14, N_SC, M_BS)) + 1j * rng_w.standard_normal((14, N_SC, M_BS))) / math.sqrt(2.0)
            Y_dmrs = np.einsum("tkmu,tku->tkm", H_tr[list(DMRS_SYMS)], C_dmrs) + math.sqrt(sigma2) * w_s[list(DMRS_SYMS)]
            s2_hat = estimate_blind_sigma2(Y_dmrs, pat)
            frames.append((Y_dmrs, s2_hat, H_tr))

        best_mse = 1e18
        best_cfg = None
        for tm in (0.060, 0.138, 0.180):
            for rm in (0.25, 1.0, 4.0):
                mse = 0.0
                for Yd, s2, H_tr in frames:
                    Hp = estimate_4ue_sabc_lmmse(Yd, pat, s2, tm, rm)
                    mse += float(np.mean(np.abs(Hp - H_tr) ** 2))
                mse /= len(frames)
                if mse < best_mse:
                    best_mse = mse
                    best_cfg = {"kind": "sabc_lmmse", "tau_max_hyp": tm, "ridge_mul": rm, "tune_nmse": round(mse, 5)}

        for np_t in (16, 20):
            for rg in (0.5, 2.0):
                mse = 0.0
                for Yd, s2, H_tr in frames:
                    Hp = estimate_4ue_joint_3dnomp(Yd, pat, s2, n_paths_total=np_t, ridge_gain=rg)
                    mse += float(np.mean(np.abs(Hp - H_tr) ** 2))
                mse /= len(frames)
                if mse < best_mse:
                    best_mse = mse
                    best_cfg = {"kind": "joint_3dnomp", "n_paths_total": np_t, "ridge_gain": rg, "tau_max_hyp": 0.138, "tune_nmse": round(mse, 5)}
        chosen[pat] = best_cfg
    return chosen


_G_TUNED6: Dict[str, Dict[str, object]] = {}
_G_SNRS6: List[float] = []


def _init_w6(tuned, snrs):
    global _G_TUNED6, _G_SNRS6
    _G_TUNED6 = tuned
    _G_SNRS6 = snrs


def eval_one_frame(seed: int) -> Tuple[int, Dict[str, Dict[str, Dict[float, int]]]]:
    ch = draw_4ue_channel(seed)
    H_imp = eval_4ue_slot_channel(ch, delay_scale=1.0)
    H_ctl = eval_4ue_slot_channel(ch, delay_scale=0.244)

    info_4ue, tx_4ue = [], []
    for u in range(K_UE):
        rng_b = np.random.default_rng(np.random.SeedSequence([seed, 2706, 1, u]))
        inf_u, flat_u = CODEC_UE.encode(rng_b)
        info_4ue.append(inf_u)
        tx_4ue.append(flat_u.reshape(len(DATA_SYMS), N_SC))
    info_arr = np.array(info_4ue)
    tx_arr = np.array(tx_4ue)

    rng_w = np.random.default_rng(np.random.SeedSequence([seed, 2706, 2]))
    w_slot = (rng_w.standard_normal((14, N_SC, M_BS)) + 1j * rng_w.standard_normal((14, N_SC, M_BS))) / math.sqrt(2.0)

    out_f: Dict[str, Dict[str, Dict[float, int]]] = {}
    for pat in PATTERNS:
        cfg = _G_TUNED6[pat]
        C_dmrs = DMRS6_MATS[pat]
        X_slot = np.zeros((14, N_SC, K_UE), dtype=np.complex128)
        for ti, lp in enumerate(DMRS_SYMS):
            X_slot[lp] = C_dmrs[ti]
        for idx_d, ls in enumerate(DATA_SYMS):
            X_slot[ls] = tx_arr[:, idx_d, :].T

        Y_clean_imp = np.einsum("skmu,sku->skm", H_imp, X_slot)
        Y_clean_ctl = np.einsum("skmu,sku->skm", H_ctl, X_slot)

        arms = {a: {} for a in ("U", "S", "C", "D", "U_clean")}
        for snr_db in _G_SNRS6:
            sigma2 = 10.0 ** (-snr_db / 10.0)
            Y_imp = Y_clean_imp + math.sqrt(sigma2) * w_slot
            Y_ctl = Y_clean_ctl + math.sqrt(sigma2) * w_slot

            s2_imp = estimate_blind_sigma2(Y_imp[list(DMRS_SYMS)], pat)
            s2_ctl = estimate_blind_sigma2(Y_ctl[list(DMRS_SYMS)], pat)

            H_u = estimate_4ue_genie_u(H_imp, pat, w_slot, snr_db, tau_max_hyp=0.138)
            H_uc = estimate_4ue_genie_u(H_ctl, pat, w_slot, snr_db, tau_max_hyp=0.036)

            arms["U"][snr_db], _, _ = run_4ue_ul_r3_sic(Y_imp, H_u, pat, s2_imp, tx_arr, info_arr, 0.138, False)
            arms["S"][snr_db] = run_blind_steelman_6(Y_imp, pat, s2_imp, cfg, tx_arr, info_arr, False)
            arms["C"][snr_db] = run_blind_steelman_6(Y_ctl, pat, s2_ctl, cfg, tx_arr, info_arr, False)
            arms["D"][snr_db] = run_blind_steelman_6(Y_imp, pat, s2_imp, cfg, tx_arr, info_arr, True)
            arms["U_clean"][snr_db], _, _ = run_4ue_ul_r3_sic(Y_ctl, H_uc, pat, s2_ctl, tx_arr, info_arr, 0.036, False)
        out_f[pat] = arms
    return seed, out_f


def run_batch(eval_seeds: Sequence[int], tuned, snrs: List[float], procs: int):
    agg = {p: {a: {s: [] for s in snrs} for a in ("U", "S", "C", "D", "U_clean")} for p in PATTERNS}
    if procs <= 1:
        _init_w6(tuned, snrs)
        rows = [eval_one_frame(s) for s in eval_seeds]
    else:
        with Pool(processes=procs, initializer=_init_w6, initargs=(tuned, snrs)) as pool:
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
        tune_seeds = list(range(20281000, 20281005))
        eval_seeds = list(range(20282000, 20282006))
        snrs = [-2.0, 4.0, 10.0, 16.0]
    else:
        tune_seeds = list(range(20281000, 20281020))
        eval_seeds = list(range(20282000, 20282200))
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
        "probe_id": "K27-6",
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
    print(f"[K27-6 {args.mode}] done in {elapsed:.1f}s | mode={verdict['readout_mode']} | HIT={verdict['HIT']}", flush=True)
    if "delta_u_bad_minus_good_db" in verdict:
        print("  LOSS_U:", verdict["loss_u_db"], "Delta_U:", verdict["delta_u_bad_minus_good_db"], verdict["delta_u_ci95"])
        print("  LOSS_C:", verdict["loss_c_db"], "Delta_C:", verdict["delta_c_bad_minus_good_db"], verdict["delta_c_ci95"])
    elif "top2_floor_eval" in verdict:
        print("  Floor eval:", verdict["top2_floor_eval"])


if __name__ == "__main__":
    main()
