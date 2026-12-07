#!/usr/bin/env python3
"""K27-8 Teardown Probe (Batch 2): 3GPP TS 38.211 §6.4.1.4.2 Multi-User Comb-4 UL SRS
Cyclic-Shift & Comb-Offset Allocation (`SRS_2Comb4_MaxCS2` vs `SRS_Comb4_MaxCS4` vs `SRS_Comb4_AdjCS2`)
for Causal TDD Downlink 4-User MU-MIMO RZF Precoding.

Pre-registered in `ideas/r27/k_predictions_batch2.md` (committed before any Batch-2 probe).
Strict Contract:
  - Zero-fit pattern invariant `mu_srs` computed from pattern matrices alone before simulation.
  - Exact matched resource budget: `K = 4` equal-power single-antenna UEs -> `M_BS = 8` BS ULA antennas,
    `16 PRBs = 192` subcarriers, `30 kHz` SCS Normal CP (`2.34 us`), wideband `Comb-4` SRS on Slot 0
    symbols `{10, 13}` (`48` tones/sym/UE, energy `48.0` per UE per SRS symbol across all 3 patterns).
  - Stage 1 (Slot 0 UL SRS): pure reference signal sounding (`SNR_SRS = 10 dB` per active RE).
    `U(P)` removes ONLY cross-UE cyclic-shift interference on SRS (preserving identical per-UE SRS noise).
    `S(P)` uses blind noise variance estimation + R1-tuned Joint 4-UE `2D-LMMSE` + Joint 4-UE Space-Delay-Doppler
    continuous `3D-NOMP` (`X7`) + R1-tuned per-PRB RZF precoding.
  - Stage 2 (Slot 1 DL 4-UE MU-MIMO PDSCH): BS transmits 4 independent `16-QAM R=1/2 QC-LDPC` spatial streams
    with orthogonal 4-port `pos3 = {2, 5, 8, 11}` DMRS (`Comb-2 x FD-OCC2`) to the 4 non-cooperative single-antenna UEs;
    each UE runs blind noise+interference estimation + 4 fixed rounds of `R3` soft channel refinement.
  - Control `C(P)`: scales multipath delays by `0.40x` from `[0, 2.00 us]` into `[0, 0.80 us]` (`< 1.39 us`),
    keeping path count, powers, angles, Dopplers, and RNG streams identical.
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
COMB_SRS = 4
TONES_PER_UE = N_SC // COMB_SRS  # 48
SRS_SYMS = np.array([10.0, 13.0], dtype=np.float64)
SNR_SRS_DB = 10.0
SIGMA2_SRS_TRUE = 10.0 ** (-SNR_SRS_DB / 10.0)
SLOT1_TARGET_SYM = 20.0  # Slot 1 center symbol (14 + 6)
DL_DMRS_SYMS = (2, 5, 8, 11)
DL_DATA_SYMS = tuple(l for l in range(14) if l not in DL_DMRS_SYMS)  # 10 data symbols
FMAX_SYM = 0.014  # 120 km/h @ 3.5 GHz, 30 kHz SCS

PATTERNS = ("SRS_2Comb4_MaxCS2", "SRS_Comb4_MaxCS4", "SRS_Comb4_AdjCS2")  # (P_good, P_mid, P_bad)
PORT_SPECS = {
    "SRS_2Comb4_MaxCS2": ((0, 0), (0, 6), (2, 0), (2, 6)),
    "SRS_Comb4_MaxCS4":  ((0, 0), (0, 3), (0, 6), (0, 9)),
    "SRS_Comb4_AdjCS2":  ((0, 0), (0, 2), (0, 4), (0, 6)),
}

# Uniform-heavy UMa NLoS 5-path profile so tail paths in [1.3, 2.0] us carry realistic scattering energy
_POW_DB = np.array([0.0, -1.2, -2.0, -2.8, -3.5], dtype=np.float64)
PATH_POW = 10.0 ** (_POW_DB / 10.0)
PATH_POW /= np.sum(PATH_POW)

CODEC_UE = BatchedSlotCodec16QAM(n_data_re=len(DL_DATA_SYMS) * N_SC, seed=202708)


def build_srs_pattern_matrices() -> Dict[str, np.ndarray]:
    """Returns `C_srs` of shape `(192, 4)` per pattern, with unit-modulus ZC base sequence on each Comb-4
    and exact per-UE energy `sum_k |C_srs[k, u]|^2 == 48.0`.
    """
    r = np.arange(TONES_PER_UE, dtype=np.float64)
    # Prime-47 extended ZC base sequence of length 48 (common across cyclic shifts on the same comb per TS 38.211 §6.4.1.4.2)
    zc_base = np.exp(-1j * np.pi * 1.0 * r * (r + 1.0) / 47.0)
    out = {}
    for nm, specs in PORT_SPECS.items():
        Cm = np.zeros((N_SC, K_UE), dtype=np.complex128)
        # Count how many UEs share each comb offset so total RE transmit power is normalized fairly, OR per-UE energy = 48.0:
        # Note: in UL SRS, each UE transmits from its own handset PA with fixed per-UE SRS symbol energy = 48.0!
        for u, (koff, ncs) in enumerate(specs):
            Cm[4 * np.arange(TONES_PER_UE) + koff, u] = zc_base * np.exp(1j * 2.0 * np.pi * (ncs / 12.0) * r)
        assert np.allclose(np.sum(np.abs(Cm) ** 2, axis=0), 48.0)
        out[nm] = Cm
    return out


SRS_MATS = build_srs_pattern_matrices()


def zero_fit_invariants() -> Dict[str, Dict[str, float]]:
    dtau = np.linspace(-0.060, 0.060, 481)
    k_vec = np.arange(N_SC, dtype=np.float64)
    ph = np.exp(-1j * 2.0 * np.pi * k_vec[:, None] * dtau[None, :])
    out = {}
    for nm, Cm in SRS_MATS.items():
        mu = 0.0
        for u in range(K_UE):
            for v in range(u + 1, K_UE):
                val = float(np.max(np.abs((np.conj(Cm[:, u]) * Cm[:, v]) @ ph))) / 48.0
                mu = max(mu, val)
        out[nm] = {"mu_srs": round(mu, 4), "ports": [list(x) for x in PORT_SPECS[nm]]}
    assert out["SRS_2Comb4_MaxCS2"]["mu_srs"] < out["SRS_Comb4_MaxCS4"]["mu_srs"] < out["SRS_Comb4_AdjCS2"]["mu_srs"]
    assert out["SRS_Comb4_AdjCS2"]["mu_srs"] > 0.99
    return out


def draw_4ue_channel(seed: int) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(np.random.SeedSequence([seed, 2708, 0]))
    # Each UE has 5 paths in [0, 2.00 us] @ 30 kHz => tau_cyc in [0, 0.060]
    # Place 2 paths in [0, 0.9 us] and 3 NLoS cluster paths in [0.9, 2.00 us] (standard UMa NLoS spread)
    tau_cyc = np.zeros((K_UE, L_PATHS), dtype=np.float64)
    for u in range(K_UE):
        t_early = rng.uniform(0.0, 0.027, size=2)
        t_late = rng.uniform(0.027, 0.060, size=3)
        tau_cyc[u] = np.sort(np.concatenate([t_early, t_late]))

    aoa_dopp = rng.uniform(0.0, 2.0 * np.pi, size=(K_UE, L_PATHS))
    nu_sym = FMAX_SYM * np.cos(aoa_dopp)  # (4, 5)

    # BS 8-antenna ULA steering vectors over [-65 deg, +65 deg] (independent NLoS scatterer angles)
    sin_theta = rng.uniform(-0.90, 0.90, size=(K_UE, L_PATHS))
    m_idx = np.arange(M_BS, dtype=np.float64)
    A_bs = np.exp(1j * np.pi * sin_theta[:, :, None] * m_idx[None, None, :])  # (4, 5, 8)

    g_complex = (rng.standard_normal((K_UE, L_PATHS)) + 1j * rng.standard_normal((K_UE, L_PATHS))) / math.sqrt(2.0)
    g_complex *= np.sqrt(PATH_POW)[None, :]
    G_path = g_complex[:, :, None] * A_bs  # (4_ue, 5_path, 8_bs), E[||h_{u, m}||^2] = 1.0
    return {"tau_cyc": tau_cyc, "nu_sym": nu_sym, "G_path": G_path}


def observe_ul_srs(ch: Dict[str, np.ndarray], pat_name: str, w_srs: np.ndarray, delay_scale: float) -> Tuple[np.ndarray, np.ndarray, float]:
    """Simulates Slot-0 UL SRS on symbols `{10, 13}` across `192` subcarriers (`8` BS antennas).
    Returns:
      `Y_srs`: `(2, 192, 8)` superimposed multi-user received SRS grid
      `Y_genie_per_ue`: `(4, 2, 48, 8)` interference-free per-UE SRS observations with the EXACT SAME thermal noise `w_srs`!
      `sigma2_hat`: blind noise variance estimated from unused Comb-4 offsets `{1, 3}` (`96` empty subcarriers x `2` syms x `8` BS!).
    """
    Cm = SRS_MATS[pat_name]  # (192, 4)
    tau = ch["tau_cyc"] * delay_scale  # (4, 5)
    nu = ch["nu_sym"]                  # (4, 5)
    G = ch["G_path"]                   # (4, 5, 8)

    k_arr = np.arange(N_SC, dtype=np.float64)
    # H_srs[u, t_idx, k, m_bs]
    ph_t = np.exp(1j * 2.0 * np.pi * SRS_SYMS[None, :, None] * nu[:, None, :])        # (4, 2, 5)
    ph_f = np.exp(-1j * 2.0 * np.pi * k_arr[None, :, None] * tau[:, None, :])         # (4, 192, 5)
    H_srs = np.einsum("utl,ukl,ulm->utkm", ph_t, ph_f, G)                             # (4, 2, 192, 8)

    noise = math.sqrt(SIGMA2_SRS_TRUE) * w_srs  # (2, 192, 8)
    Y_srs = np.einsum("utkm,ku->tkm", H_srs, Cm) + noise

    # Blind noise variance from Comb-4 offsets {1, 3} (always unoccupied by all 3 patterns in TS 38.211 Comb-4!)
    empty_k = np.array([k for k in range(N_SC) if (k % 4) in (1, 3)], dtype=np.int32)
    sigma2_hat = float(max(np.mean(np.abs(Y_srs[:, empty_k, :]) ** 2), 1e-4))

    # Genie `U(P)` per-UE de-spread observations WITHOUT cross-UE interference (same noise stream!)
    Y_u_clean = np.zeros((K_UE, 2, TONES_PER_UE, M_BS), dtype=np.complex128)
    for u, (koff, _) in enumerate(PORT_SPECS[pat_name]):
        idx_u = 4 * np.arange(TONES_PER_UE) + koff
        c_u = Cm[idx_u, u]  # unit-modulus on idx_u
        Y_u_only = H_srs[u][:, idx_u, :] * c_u[None, :, None] + noise[:, idx_u, :]
        Y_u_clean[u] = Y_u_only * np.conj(c_u)[None, :, None]
    return Y_srs, Y_u_clean, sigma2_hat


# =============================================================================
# Stage-1 Estimators: Genie U, Joint 4-UE 2D-LMMSE, and Joint 4-UE 3D-NOMP
# =============================================================================

def estimate_blind_tau_max_srs(Y_srs: np.ndarray, pat_name: str, sigma2_hat: float) -> float:
    """Blindly estimates active delay spread on Stage-1 UL SRS from the 48-pt Comb-4 IDFT PDP
    WITHOUT reading `delay_scale`!
    On Comb-4 (`48` tones, bin width `0.25/48 = 0.005208` cyc/sc), de-scrambling ZC base sequence maps
    cyclic shifts `n_cs` to bin `4 * n_cs`. Checking tail bins `[6..11]` after the highest shift (`28..35` on AdjCS2,
    or `6..11` on MaxCS2/MaxCS4) detects whether paths extend beyond `0.028` cyc/sc (`0.93 us`)!
    """
    r = np.arange(TONES_PER_UE, dtype=np.float64)
    zc_base = np.exp(-1j * np.pi * 1.0 * r * (r + 1.0) / 47.0)
    y0 = Y_srs[:, 0::4, :] * np.conj(zc_base)[None, :, None]  # (2, 48, 8)
    z = np.fft.ifft(y0, axis=1) * math.sqrt(TONES_PER_UE)
    if pat_name == "SRS_Comb4_AdjCS2":
        # Assigned shifts sit at bins 0, 8, 16, 24; bins [30..36] have energy iff delay > 6 bins (0.031 cyc/sc)!
        tail_pwr = float(np.mean(np.abs(z[:, 30:37, :]) ** 2))
    elif pat_name == "SRS_Comb4_MaxCS4":
        # Shifts at bins 0, 12, 24, 36; bins [6..11] + [18..23] have energy iff delay > 6 bins!
        tail_pwr = float(np.mean(np.abs(z[:, [6, 7, 8, 9, 10, 18, 19, 20, 21, 22], :]) ** 2))
    else:
        tail_pwr = float(np.mean(np.abs(z[:, [6, 7, 8, 9, 10, 11], :]) ** 2))
    return 0.062 if (tail_pwr > 2.2 * sigma2_hat) else 0.026


_LMMSE8_CACHE: Dict[Tuple[str, float, float], Tuple[np.ndarray, np.ndarray]] = {}


def estimate_slot1_joint_lmmse(Y_srs: np.ndarray, pat_name: str, sigma2_hat: float, tau_max_hyp: float, ridge_mul: float) -> np.ndarray:
    """Exact Joint 4-UE Bayesian `2D-LMMSE` across all active SRS subcarriers and both SRS symbols `{10, 13}`!
    Predicts `H_pred` at `SLOT1_TARGET_SYM = 20` on all `N_SC = 192` subcarriers `(N_SC, K_UE, M_BS)`.
    """
    key = (pat_name, round(tau_max_hyp, 4))
    if key not in _LMMSE8_CACHE:
        Cm = SRS_MATS[pat_name]
        act_k = np.flatnonzero(np.sum(np.abs(Cm) ** 2, axis=1) > 0.5)
        C_act = Cm[act_k]
        k_obs = np.tile(act_k.astype(np.float64), 2)
        l_obs = np.repeat(SRS_SYMS, len(act_k))
        C_obs = np.vstack([C_act, C_act])

        dk_oo = k_obs[:, None] - k_obs[None, :]
        dl_oo = l_obs[:, None] - l_obs[None, :]
        Rf_oo = np.exp(-1j * np.pi * dk_oo * tau_max_hyp) * np.sinc(dk_oo * tau_max_hyp)
        Rt_oo = j0(2.0 * np.pi * FMAX_SYM * dl_oo)
        R_yy_sig = Rf_oo * Rt_oo * (C_obs @ C_obs.conj().T)

        k_all = np.arange(N_SC, dtype=np.float64)
        dk_to = k_all[:, None] - k_obs[None, :]
        dl_to = SLOT1_TARGET_SYM - l_obs[None, :]
        base_to = np.exp(-1j * np.pi * dk_to * tau_max_hyp) * np.sinc(dk_to * tau_max_hyp) * j0(2.0 * np.pi * FMAX_SYM * dl_to)
        R_hy = (base_to[:, None, :] * np.conj(C_obs.T)[None, :, :]).reshape(N_SC * K_UE, len(k_obs))
        _LMMSE8_CACHE[key] = (act_k, R_yy_sig, R_hy)

    act_k, R_yy_sig, R_hy = _LMMSE8_CACHE[key]
    Y_obs = Y_srs[:, act_k, :].reshape(len(R_yy_sig), M_BS)
    reg = max(sigma2_hat * ridge_mul, 1e-4)
    W = np.linalg.solve(R_yy_sig + reg * np.eye(len(R_yy_sig)), R_hy.conj().T).conj().T
    return (W @ Y_obs).reshape(N_SC, K_UE, M_BS)


_TAU_GRID8 = np.linspace(0.0, 0.065, 66)
_NU_GRID8 = np.linspace(-0.020, 0.020, 9)


def estimate_slot1_joint_3dnomp(
    Y_srs: np.ndarray,
    pat_name: str,
    sigma2_hat: float,
    n_paths_total: int = 20,
    ridge_gain: float = 1.0,
    tau_cap: float = 0.065,
    init_truth: Dict[str, np.ndarray] = None,
    delay_scale: float = 1.0,
) -> np.ndarray:
    """Joint 4-UE Space-Delay-Doppler continuous `3D-NOMP` (`X7`!):
    Simultaneously searches over `(user u in 0..3, delay tau in [0, 0.065], Doppler nu)` using all 8 BS antennas!
    """
    Cm = SRS_MATS[pat_name]
    act_k = np.flatnonzero(np.sum(np.abs(Cm) ** 2, axis=1) > 0.5)
    C_act = Cm[act_k]  # (Na, 4)
    k_obs = np.tile(act_k.astype(np.float64), 2)
    l_obs = np.repeat(SRS_SYMS, len(act_k))
    C_obs = np.vstack([C_act, C_act])  # (M_obs, 4), each column has norm^2 = 96.0!

    Y_obs = Y_srs[:, act_k, :].reshape(len(k_obs), M_BS)
    R_res = Y_obs.copy()
    reg = max(sigma2_hat * ridge_gain, 1e-4)

    # Precompute delay steering per user on _TAU_GRID8 x _NU_GRID8
    ph_f = np.exp(-1j * 2.0 * np.pi * _TAU_GRID8[:, None] * k_obs[None, :])  # (66, M_obs)
    ph_t = np.exp(1j * 2.0 * np.pi * _NU_GRID8[:, None] * l_obs[None, :])    # (9, M_obs)

    found = []  # (u, tau, nu)
    truth_list = []
    if init_truth is not None:
        for u in range(K_UE):
            for ell in range(L_PATHS):
                truth_list.append((u, float(init_truth["tau_cyc"][u, ell] * delay_scale), float(init_truth["nu_sym"][u, ell])))

    for idx_p in range(n_paths_total):
        if truth_list and idx_p < len(truth_list):
            bu, bt, bn = truth_list[idx_p]
        else:
            best_sc = -1.0
            bu, bt, bn = 0, 0.01, 0.0
            # Physical causal PDP tie-breaker: gentle exponential delay prior weight (breaks exact cyclic-shift ties in favor of shorter physical delay!)
            pdp_prior_w = np.where(_TAU_GRID8 <= tau_cap + 1e-6, np.exp(-0.35 * (_TAU_GRID8 / 0.065)), 0.0)
            for u in range(K_UE):
                cu = np.conj(C_obs[:, u])  # (M_obs,)
                R_u = R_res * cu[:, None]  # (M_obs, 8)
                for inu, n_c in enumerate(_NU_GRID8):
                    Rw = R_u * np.conj(ph_t[inu])[:, None]
                    proj = np.conj(ph_f) @ Rw  # (66, 8)
                    sc_vec = np.sum(np.abs(proj) ** 2, axis=1) * pdp_prior_w
                    i_max = int(np.argmax(sc_vec))
                    if float(sc_vec[i_max]) > best_sc:
                        best_sc = float(sc_vec[i_max])
                        bu, bt, bn = u, float(_TAU_GRID8[i_max]), float(n_c)

        # Fine coordinate refinement in (tau, nu) within prior delay support [0, 0.065]
        cu_v = C_obs[:, bu]
        st_t, st_n = 0.0004, 0.002
        atom_cur = cu_v * np.exp(1j * 2.0 * np.pi * (bn * l_obs - bt * k_obs))
        cur_sc = float(np.sum(np.abs(atom_cur.conj() @ R_res) ** 2))
        for _ in range(4):
            for dt in (-st_t, st_t):
                tc = float(np.clip(bt + dt, 0.0, tau_cap))
                at = cu_v * np.exp(1j * 2.0 * np.pi * (bn * l_obs - tc * k_obs))
                sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                if sc > cur_sc:
                    bt, cur_sc = tc, sc
            for dn in (-st_n, st_n):
                nc = float(np.clip(bn + dn, -0.025, 0.025))
                at = cu_v * np.exp(1j * 2.0 * np.pi * (nc * l_obs - bt * k_obs))
                sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                if sc > cur_sc:
                    bn, cur_sc = nc, sc
            st_t *= 0.5
            st_n *= 0.5

        found.append((bu, bt, bn))
        A_all = np.column_stack([C_obs[:, u_i] * np.exp(1j * 2.0 * np.pi * (n_i * l_obs - t_i * k_obs)) for u_i, t_i, n_i in found])
        G_est = np.linalg.solve(A_all.conj().T @ A_all + reg * np.eye(len(found)), A_all.conj().T @ Y_obs)  # (K_f, 8)
        R_res = Y_obs - A_all @ G_est

    k_all = np.arange(N_SC, dtype=np.float64)
    H_pred = np.zeros((N_SC, K_UE, M_BS), dtype=np.complex128)
    for idx_f, (u_i, t_i, n_i) in enumerate(found):
        ph_ext = np.exp(1j * 2.0 * np.pi * (SLOT1_TARGET_SYM * n_i - k_all * t_i))
        H_pred[:, u_i, :] += ph_ext[:, None] * G_est[idx_f][None, :]
    return H_pred


def estimate_slot1_genie_u(Y_u_clean: np.ndarray, pat_name: str, sigma2_hat: float, ridge_gain: float = 1.0) -> np.ndarray:
    """Genie `U(P)`: estimates each UE's channel from its cross-UE-interference-free SRS `Y_u_clean[u]`
    (`(2, 48, 8)`) using the EXACT SAME continuous Space-Delay-Doppler `3D-NOMP` extrapolator (`5` paths/UE)
    across all `N_SC = 192` subcarriers!
    """
    r_idx = np.arange(TONES_PER_UE, dtype=np.float64)
    H_pred = np.zeros((N_SC, K_UE, M_BS), dtype=np.complex128)
    k_all = np.arange(N_SC, dtype=np.float64)
    reg = max(sigma2_hat * ridge_gain, 1e-4)
    pdp_w = np.exp(-0.35 * (_TAU_GRID8 / 0.065))

    for u, (koff, _) in enumerate(PORT_SPECS[pat_name]):
        k_u = np.tile(4.0 * r_idx + koff, 2)  # (96,)
        l_u = np.repeat(SRS_SYMS, TONES_PER_UE)
        Y_u = Y_u_clean[u].reshape(2 * TONES_PER_UE, M_BS)
        R_res = Y_u.copy()
        ph_f_u = np.exp(-1j * 2.0 * np.pi * _TAU_GRID8[:, None] * k_u[None, :])
        ph_t_u = np.exp(1j * 2.0 * np.pi * _NU_GRID8[:, None] * l_u[None, :])

        found_tn = []
        for _ in range(L_PATHS):
            best_sc = -1.0
            bt, bn = 0.01, 0.0
            for inu, n_c in enumerate(_NU_GRID8):
                Rw = R_res * np.conj(ph_t_u[inu])[:, None]
                sc_v = np.sum(np.abs(np.conj(ph_f_u) @ Rw) ** 2, axis=1) * pdp_w
                im = int(np.argmax(sc_v))
                if float(sc_v[im]) > best_sc:
                    best_sc = float(sc_v[im])
                    bt, bn = float(_TAU_GRID8[im]), float(n_c)

            st_t, st_n = 0.0004, 0.002
            at0 = np.exp(1j * 2.0 * np.pi * (bn * l_u - bt * k_u))
            cur_sc = float(np.sum(np.abs(at0.conj() @ R_res) ** 2))
            for _ in range(4):
                for dt in (-st_t, st_t):
                    tc = float(np.clip(bt + dt, 0.0, 0.065))
                    at = np.exp(1j * 2.0 * np.pi * (bn * l_u - tc * k_u))
                    sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                    if sc > cur_sc:
                        bt, cur_sc = tc, sc
                for dn in (-st_n, st_n):
                    nc = float(np.clip(bn + dn, -0.025, 0.025))
                    at = np.exp(1j * 2.0 * np.pi * (nc * l_u - bt * k_u))
                    sc = float(np.sum(np.abs(at.conj() @ R_res) ** 2))
                    if sc > cur_sc:
                        bn, cur_sc = nc, sc
                st_t *= 0.5
                st_n *= 0.5

            found_tn.append((bt, bn))
            Au = np.column_stack([np.exp(1j * 2.0 * np.pi * (n_i * l_u - t_i * k_u)) for t_i, n_i in found_tn])
            Gu = np.linalg.solve(Au.conj().T @ Au + reg * np.eye(len(found_tn)), Au.conj().T @ Y_u)
            R_res = Y_u - Au @ Gu

        for idx_f, (t_i, n_i) in enumerate(found_tn):
            ph_ext = np.exp(1j * 2.0 * np.pi * (SLOT1_TARGET_SYM * n_i - k_all * t_i))
            H_pred[:, u, :] += ph_ext[:, None] * Gu[idx_f][None, :]
    return H_pred


def build_rzf_precoder(H_pred: np.ndarray, alpha_rzf: float) -> np.ndarray:
    """Vectorized per-subcarrier 4-UE Downlink RZF precoder `W_sc` of shape `(192, M_BS, K_UE)`,
    normalized so `||W_sc[k]||_F^2 == 1.0` (`1/4` transmit power per UE stream).
    """
    # H_pred: (192, 4_ue, 8_bs)
    gram = np.einsum("kum,kvm->kuv", H_pred, H_pred.conj()) + alpha_rzf * np.eye(K_UE)[None, :, :]
    inv_g = np.linalg.inv(gram)  # (192, 4, 4)
    W_raw = np.einsum("kum,kuv->kmv", H_pred.conj(), inv_g)  # (192, 8, 4)
    norms = np.maximum(np.linalg.norm(W_raw, axis=1, keepdims=True), 1e-8)
    return (W_raw / norms) / math.sqrt(K_UE)


def eval_dl_slot1_channels(ch: Dict[str, np.ndarray], delay_scale: float) -> np.ndarray:
    """Evaluates Slot-1 DL channel `H_dl` of shape `(14, 192, 4_ue, 8_bs)` (`l = 14..27`)."""
    tau = ch["tau_cyc"] * delay_scale
    nu = ch["nu_sym"]
    G = ch["G_path"]
    l_arr = np.arange(14, 28, dtype=np.float64)
    k_arr = np.arange(N_SC, dtype=np.float64)
    ph_t = np.exp(1j * 2.0 * np.pi * l_arr[None, :, None] * nu[:, None, :])   # (4, 14, 5)
    ph_f = np.exp(-1j * 2.0 * np.pi * k_arr[None, :, None] * tau[:, None, :])  # (4, 192, 5)
    return np.einsum("usl,ukl,ulm->skum", ph_t, ph_f, G)


def run_slot1_4ue_dl_pdsch(
    H_dl: np.ndarray,           # (14, 192, 4_ue, 8_bs)
    W_dl: np.ndarray,           # (16, 8_bs, 4_ue)
    tx_data_4ue: np.ndarray,    # (4_ue, 10, 192)
    info_4ue: np.ndarray,       # (4_ue, n_cw, 256)
    noise_unit_4ue: np.ndarray, # (4_ue, 14, 192)
    snr_db: float,
    use_true_data_in_r3: bool = False,
) -> int:
    """Simulates Slot-1 4-UE DL MU-MIMO PDSCH with orthogonal 4-port `pos3 = {2, 5, 8, 11}` DMRS
    and non-cooperative single-antenna UEs (each running blind SINR estimation + 4 rounds of `R3`).
    Returns integer number of failed UE transport blocks in `0..4`.
    """
    sigma2_true = 10.0 ** (-snr_db / 10.0)
    W_sc = W_dl  # (192, 8, 4)
    H_eff = np.einsum("skum,kmv->skuv", H_dl, W_sc)  # (14, 192, 4, 4)

    X_grid = np.zeros((14, N_SC, K_UE), dtype=np.complex128)
    for idx_d, l_s in enumerate(DL_DATA_SYMS):
        X_grid[l_s] = tx_data_4ue[:, idx_d, :].T  # (192, 4)

    # Orthogonal 4-port Type-1 Comb-2 FD-OCC2 DMRS on pos3 = {2, 5, 8, 11}:
    # Stream 0,1 on even tones (boosted sqrt(2)), Stream 2,3 on odd tones (boosted sqrt(2))
    even_k = np.arange(0, N_SC, 2)
    odd_k = np.arange(1, N_SC, 2)
    wf1 = np.where((np.arange(len(even_k)) % 2) == 0, 1.0, -1.0)
    for l_p in DL_DMRS_SYMS:
        X_grid[l_p, even_k, 0] = math.sqrt(2.0)
        X_grid[l_p, even_k, 1] = math.sqrt(2.0) * wf1
        X_grid[l_p, odd_k, 2] = math.sqrt(2.0)
        X_grid[l_p, odd_k, 3] = math.sqrt(2.0) * wf1

    Y_all = np.einsum("skuv,skv->sku", H_eff, X_grid) + math.sqrt(sigma2_true) * np.transpose(noise_unit_4ue, (1, 2, 0))

    # Each single-antenna UE u=0..3 decodes independently using ONLY its received scalar grid Y_all[:, :, u]!
    k_loc = np.arange(12, dtype=np.float64) - 5.0
    l_p_arr = np.asarray(DL_DMRS_SYMS, dtype=np.float64)
    l_all_arr = np.arange(14, dtype=np.float64)
    R_t_pp = j0(2.0 * np.pi * FMAX_SYM * (l_p_arr[:, None] - l_p_arr[None, :]))
    R_t_tp = j0(2.0 * np.pi * FMAX_SYM * (l_all_arr[:, None] - l_p_arr[None, :]))

    failed_ues = 0
    for u in range(K_UE):
        Yu = Y_all[:, :, u]  # (14, 192)
        # Estimate desired precoded channel h_uu on pos3 = {2,5,8,11} per PRB AND blind total noise+MUI variance!
        # Notice: on DMRS symbols, the OTHER comb (`odd` for u in {0,1}; `even` for u in {2,3}) carries streams {2,3} or {0,1}
        # interference + thermal noise! Even better: within UE u's own comb, FD-OCC2 pair differences across the 3 pairs of a PRB
        # measure thermal noise + co-comb MUI, while total data power `mean(|Yu[data]|^2) - mean(|h_uu|^2)` measures total `sigma2 + MUI`!
        h_dmrs = np.zeros((4, N_SC), dtype=np.complex128)
        noise_est_list = []
        is_even = (u in (0, 1))
        sgn_u = 1.0 if (u % 2 == 0) else -1.0

        for ip, l_p in enumerate(DL_DMRS_SYMS):
            for b in range(N_RB):
                Yb = Yu[l_p, 12 * b : 12 * b + 12]
                c_tones = Yb[0::2] if is_even else Yb[1::2]  # 6 tones: 3 FD-OCC2 pairs (0,1), (2,3), (4,5)
                q0 = 0.5 * (c_tones[0] + sgn_u * c_tones[1]) / math.sqrt(2.0)
                q1 = 0.5 * (c_tones[2] + sgn_u * c_tones[3]) / math.sqrt(2.0)
                q2 = 0.5 * (c_tones[4] + sgn_u * c_tones[5]) / math.sqrt(2.0)
                mean_q = (q0 + q1 + q2) / 3.0
                slope_q = (q2 - q0) / 8.0
                h_dmrs[ip, 12 * b : 12 * b + 12] = mean_q + k_loc * slope_q
                # Second difference `q0 - 2*q1 + q2` cancels mean + linear slope -> pure thermal + co-comb MUI!
                noise_est_list.append(abs(q0 - 2.0 * q1 + q2) ** 2 / 6.0 * 4.0)

        sig2_therm = float(max(np.mean(noise_est_list), 1e-5))
        # Interpolate across all 14 symbols via 4-tap temporal Wiener filter on {2, 5, 8, 11}
        W_t = np.linalg.solve(R_t_pp + max(sig2_therm, 1e-3) * np.eye(4), R_t_tp.T).T  # (14, 4)
        h_init = W_t @ h_dmrs  # (14, 192)
        h_hat = h_init.copy()

        # Blind total noise + inter-user interference variance from data envelope minus desired signal power!
        tot_rx_pwr = float(np.mean(np.abs(Yu[list(DL_DATA_SYMS)]) ** 2))
        des_pwr = float(np.mean(np.abs(h_init[list(DL_DATA_SYMS)]) ** 2))
        nu_mui_hat = float(max(tot_rx_pwr - des_pwr, sig2_therm, 1e-4))

        dec_u = None
        for r3_it in range(5):
            hd = h_hat[list(DL_DATA_SYMS)]
            yd = Yu[list(DL_DATA_SYMS)]
            h2 = np.maximum(np.abs(hd) ** 2, 1e-5)
            x_est = np.conj(hd) * yd / h2
            eff_v = nu_mui_hat / h2
            llr, _, _ = soft_demap_16qam(x_est.ravel(), eff_v.ravel())
            dec_u, _, x_s_flat, v_s_flat = CODEC_UE.decode_soft_r3(llr)

            if r3_it < 4:
                x_soft = tx_data_4ue[u] if use_true_data_in_r3 else x_s_flat.reshape(len(DL_DATA_SYMS), N_SC)
                v_mean = 1e-4 if use_true_data_in_r3 else float(np.mean(v_s_flat))
                if v_mean < 0.80:
                    # Per-PRB affine mean update across the 14 symbols smoothed by 3-mode polynomial
                    h_obs = h_init.copy()
                    w_l = np.full(14, 0.4 * (1.0 - v_mean))
                    for lp in DL_DMRS_SYMS:
                        w_l[lp] = 1.5
                    for idx_d, l_s in enumerate(DL_DATA_SYMS):
                        xs = x_soft[idx_d]
                        for b in range(N_RB):
                            sl = slice(12 * b, 12 * b + 12)
                            xb, yb = xs[sl], Yu[l_s, sl]
                            hp_m = np.mean(h_init[l_s, sl])
                            reg_b = max(2.0 * nu_mui_hat, 0.1)
                            hm_new = (np.vdot(xb, yb) + reg_b * hp_m) / (np.vdot(xb, xb).real + reg_b)
                            h_obs[l_s, sl] = hm_new + (h_init[l_s, sl] - hp_m)
                    t_v = np.linspace(-1.0, 1.0, 14)
                    Bp = np.column_stack([np.ones(14), t_v, t_v ** 2])
                    Bw = Bp * w_l[:, None]
                    h_hat = 0.3 * h_init + 0.7 * (Bp @ np.linalg.solve(Bp.T @ Bw + 0.05 * np.eye(3), Bw.T @ h_obs))
                    # Update blind residual MUI+noise power
                    hd_post = h_hat[list(DL_DATA_SYMS)]
                    nu_mui_hat = float(max(np.mean(np.abs(yd - hd_post * x_soft) ** 2), sig2_therm, 1e-4))

        failed_ues += score_fer(dec_u, info_4ue[u])
    return failed_ues


def tune_steelman(tune_seeds: Sequence[int], snr_dl_tune_db: float = 12.0) -> Dict[str, Dict[str, object]]:
    snr_lin = 10.0 ** (snr_dl_tune_db / 10.0)
    chosen = {}
    for p_idx, pat in enumerate(PATTERNS):
        frames = []
        for s in tune_seeds:
            ch = draw_4ue_channel(s)
            rng_w = np.random.default_rng(np.random.SeedSequence([s, 2708, 1, p_idx]))
            w_srs = (rng_w.standard_normal((2, N_SC, M_BS)) + 1j * rng_w.standard_normal((2, N_SC, M_BS))) / math.sqrt(2.0)
            Y_srs, Y_u_clean, sig2_hat = observe_ul_srs(ch, pat, w_srs, delay_scale=1.0)
            H_mid = eval_dl_slot1_channels(ch, delay_scale=1.0)[6]  # center symbol 20: (192, 4, 8)
            frames.append((Y_srs, Y_u_clean, sig2_hat, H_mid))

        def eval_sum_sinr(H_p_list: List[np.ndarray], alpha_rzf: float) -> float:
            tot_rate = 0.0
            for H_p, (_, _, _, H_mid) in zip(H_p_list, frames):
                W_sc = build_rzf_precoder(H_p, alpha_rzf)
                He = np.einsum("kum,kmv->kuv", H_mid, W_sc)  # (192, 4, 4)
                sig_p = np.abs(np.diagonal(He, axis1=1, axis2=2)) ** 2  # (192, 4)
                tot_p = np.sum(np.abs(He) ** 2, axis=2)                 # (192, 4)
                mui_p = np.maximum(tot_p - sig_p, 0.0)
                sinr = sig_p / (mui_p + 1.0 / snr_lin)
                tot_rate += float(np.mean(np.log2(1.0 + sinr)))
            return tot_rate / len(frames)

        best_score = -1e9
        best_cfg = None
        # Sweep Joint 2D-LMMSE configs
        for tm in (0.025, 0.062, 0.090):
            for rm in (0.25, 1.0, 4.0, 16.0):
                H_list = [estimate_slot1_joint_lmmse(Ys, pat, s2, tm, rm) for Ys, _, s2, _ in frames]
                for a_rzf in (0.05, 0.12, 0.30):
                    sc = eval_sum_sinr(H_list, a_rzf)
                    if sc > best_score:
                        best_score = sc
                        best_cfg = {"kind": "joint_lmmse", "tau_max_hyp": tm, "ridge_mul": rm, "alpha_rzf": a_rzf, "tune_rate_per_ue": round(sc, 4)}

        # Sweep Joint 3D-NOMP configs
        best_nomp_sc = -1e9
        best_nomp_cfg = None
        for n_tot in (16, 20):
            for rg in (0.5, 2.0):
                H_list = [estimate_slot1_joint_3dnomp(Ys, pat, s2, n_paths_total=n_tot, ridge_gain=rg) for Ys, _, s2, _ in frames]
                for a_rzf in (0.05, 0.12, 0.30):
                    sc = eval_sum_sinr(H_list, a_rzf)
                    if sc > best_nomp_sc:
                        best_nomp_sc = sc
                        best_nomp_cfg = {"kind": "joint_3dnomp", "n_paths_total": n_tot, "ridge_gain": rg, "alpha_rzf": a_rzf, "tune_rate_per_ue": round(sc, 4)}
                    if sc > best_score:
                        best_score = sc
                        best_cfg = dict(best_nomp_cfg)

        best_cfg["nomp_best"] = best_nomp_cfg
        chosen[pat] = best_cfg
    return chosen


_G_TUNED8: Dict[str, Dict[str, object]] = {}
_G_SNRS8: List[float] = []


def _init_w8(tuned, snrs):
    global _G_TUNED8, _G_SNRS8
    _G_TUNED8 = tuned
    _G_SNRS8 = snrs


def eval_one_frame(seed: int) -> Tuple[int, Dict[str, Dict[str, Dict[float, int]]]]:
    ch = draw_4ue_channel(seed)

    info_4ue = []
    tx_4ue = []
    for u in range(K_UE):
        rng_b = np.random.default_rng(np.random.SeedSequence([seed, 2708, 2, u]))
        inf_u, flat_u = CODEC_UE.encode(rng_b)
        info_4ue.append(inf_u)
        tx_4ue.append(flat_u.reshape(len(DL_DATA_SYMS), N_SC))
    info_arr = np.array(info_4ue)
    tx_arr = np.array(tx_4ue)

    rng_n = np.random.default_rng(np.random.SeedSequence([seed, 2708, 3]))
    noise_dl = (rng_n.standard_normal((K_UE, 14, N_SC)) + 1j * rng_n.standard_normal((K_UE, 14, N_SC))) / math.sqrt(2.0)

    H_dl_imp = eval_dl_slot1_channels(ch, delay_scale=1.0)
    H_dl_ctl = eval_dl_slot1_channels(ch, delay_scale=0.40)

    out_f: Dict[str, Dict[str, Dict[float, int]]] = {}
    for p_idx, pat in enumerate(PATTERNS):
        cfg = _G_TUNED8[pat]
        a_rzf = cfg["alpha_rzf"]
        rng_w = np.random.default_rng(np.random.SeedSequence([seed, 2708, 1, p_idx]))
        w_srs = (rng_w.standard_normal((2, N_SC, M_BS)) + 1j * rng_w.standard_normal((2, N_SC, M_BS))) / math.sqrt(2.0)

        Y_imp, Y_u_imp, s2_imp = observe_ul_srs(ch, pat, w_srs, delay_scale=1.0)
        Y_ctl, Y_u_ctl, s2_ctl = observe_ul_srs(ch, pat, w_srs, delay_scale=0.40)

        H_u = estimate_slot1_genie_u(Y_u_imp, pat, s2_imp, ridge_gain=1.0)
        H_uc = estimate_slot1_genie_u(Y_u_ctl, pat, s2_ctl, ridge_gain=1.0)

        tm_imp_blind = estimate_blind_tau_max_srs(Y_imp, pat, s2_imp)
        tm_ctl_blind = estimate_blind_tau_max_srs(Y_ctl, pat, s2_ctl)

        if cfg["kind"] == "joint_lmmse":
            H_s = estimate_slot1_joint_lmmse(Y_imp, pat, s2_imp, min(cfg["tau_max_hyp"], tm_imp_blind), cfg["ridge_mul"])
            H_c = estimate_slot1_joint_lmmse(Y_ctl, pat, s2_ctl, min(cfg["tau_max_hyp"], tm_ctl_blind), cfg["ridge_mul"])
        else:
            H_s = estimate_slot1_joint_3dnomp(Y_imp, pat, s2_imp, cfg["n_paths_total"], cfg["ridge_gain"], tau_cap=tm_imp_blind + 0.004)
            H_c = estimate_slot1_joint_3dnomp(Y_ctl, pat, s2_ctl, cfg["n_paths_total"], cfg["ridge_gain"], tau_cap=tm_ctl_blind + 0.004)

        ncfg = cfg["nomp_best"]
        H_dp = estimate_slot1_joint_3dnomp(Y_imp, pat, s2_imp, ncfg["n_paths_total"], ncfg["ridge_gain"], init_truth=ch, delay_scale=1.0)

        W_u = build_rzf_precoder(H_u, 0.12)
        W_uc = build_rzf_precoder(H_uc, 0.12)
        W_s = build_rzf_precoder(H_s, a_rzf)
        W_c = build_rzf_precoder(H_c, a_rzf)
        W_dp = build_rzf_precoder(H_dp, ncfg["alpha_rzf"])

        arms = {a: {} for a in ("U", "S", "C", "D", "D_probe", "U_clean")}
        for snr_db in _G_SNRS8:
            arms["U"][snr_db] = run_slot1_4ue_dl_pdsch(H_dl_imp, W_u, tx_arr, info_arr, noise_dl, snr_db, False)
            arms["S"][snr_db] = run_slot1_4ue_dl_pdsch(H_dl_imp, W_s, tx_arr, info_arr, noise_dl, snr_db, False)
            arms["C"][snr_db] = run_slot1_4ue_dl_pdsch(H_dl_ctl, W_c, tx_arr, info_arr, noise_dl, snr_db, False)
            arms["D"][snr_db] = run_slot1_4ue_dl_pdsch(H_dl_imp, W_s, tx_arr, info_arr, noise_dl, snr_db, True)
            arms["D_probe"][snr_db] = run_slot1_4ue_dl_pdsch(H_dl_imp, W_dp, tx_arr, info_arr, noise_dl, snr_db, False)
            arms["U_clean"][snr_db] = run_slot1_4ue_dl_pdsch(H_dl_ctl, W_uc, tx_arr, info_arr, noise_dl, snr_db, False)
        out_f[pat] = arms
    return seed, out_f


def run_batch(eval_seeds: Sequence[int], tuned, snrs: List[float], procs: int):
    agg = {p: {a: {s: [] for s in snrs} for a in ("U", "S", "C", "D", "D_probe", "U_clean")} for p in PATTERNS}
    if procs <= 1:
        _init_w8(tuned, snrs)
        rows = [eval_one_frame(s) for s in eval_seeds]
    else:
        with Pool(processes=procs, initializer=_init_w8, initargs=(tuned, snrs)) as pool:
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
        tune_seeds = list(range(20285000, 20285005))
        eval_seeds = list(range(20286000, 20286006))
        snrs = [2.0, 8.0, 14.0, 20.0]
    else:
        tune_seeds = list(range(20285000, 20285020))
        eval_seeds = list(range(20286000, 20286200))
        snrs = [float(x) for x in range(0, 22, 2)]

    tuned = tune_steelman(tune_seeds, snr_dl_tune_db=16.0)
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
        "probe_id": "K27-8",
        "batch": 2,
        "mode": args.mode,
        "procs": args.procs,
        "N_RB": N_RB,
        "K_UE": K_UE,
        "M_BS": M_BS,
        "L_PATHS": L_PATHS,
        "snr_srs_db": SNR_SRS_DB,
        "fmax_sym": FMAX_SYM,
        "zero_fit_invariants": zf,
        "r1_tuned_steelman": tuned,
        "tune_seeds": [tune_seeds[0], tune_seeds[-1], len(tune_seeds)],
        "eval_seeds": [eval_seeds[0], eval_seeds[-1], len(eval_seeds)],
        "elapsed_sec": round(elapsed, 2),
    }
    save_r27_json(args.out, verdict, cfg)
    print(f"[K27-8 {args.mode}] done in {elapsed:.1f}s | mode={verdict['readout_mode']} | HIT={verdict['HIT']}", flush=True)
    if "delta_u_bad_minus_good_db" in verdict:
        print("  LOSS_U:", verdict["loss_u_db"], "Delta_U:", verdict["delta_u_bad_minus_good_db"], verdict["delta_u_ci95"])
        print("  LOSS_C:", verdict["loss_c_db"], "Delta_C:", verdict["delta_c_bad_minus_good_db"], verdict["delta_c_ci95"])
    elif "top2_floor_eval" in verdict:
        print("  Floor eval:", verdict["top2_floor_eval"])


if __name__ == "__main__":
    main()
