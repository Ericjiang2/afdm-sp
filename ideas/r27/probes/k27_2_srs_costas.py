#!/usr/bin/env python3
"""K27-2 Teardown Probe: 3GPP TS 38.211 §6.4.1.4.3 Odd-Branch SRS Tree Frequency Hopping Collinearity
(`S_Costas (0,3,4,2,1)` vs `S_Stride2 (0,2,4,1,3)` vs `S_3GPP (0,1,2,3,4)` on `C_SRS = 5`).

Pre-registered in `ideas/r27/k_predictions.md`.
Strict Contract:
  - Phase-continuous transceiver LO across all hops (zero random phase jump; orthogonal to `p25q`).
  - Dual UE antennas sounded simultaneously via TS 38.211 §6.4.1.4.2 max-separation cyclic shift `n_cs in {0, 6}` on Comb-4.
  - Zero-fit invariants (`c_rep`, exact 12-tone Comb-4 `kappa_CRB`) asserted before simulation.
  - Blind Steelman `S(P)`: blind noise estimate + vectorized Space-Delay-Doppler continuous Newton `3D-NOMP` (`X7`)
    + R1-tuned `2D-LMMSE` (selected on disjoint tuning seeds) + 4-round R3 MIMO-PIC on Slot-1 PDSCH.
  - Control `C(P)`: `v = 0 km/h` (Doppler turned off, same multipath delays/angles/gains/RNG streams).
  - Diagnostics: `D` (true PDSCH symbols in R3) and `D_probe` (true `(tau, nu)` init in SRS `3D-NOMP`).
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
    run_pdsch_mimo_r3_slot,
    save_r27_json,
    score_fer,
    soft_demap_16qam,
)

N_RB = 20
N_SC = 12 * N_RB  # 240 subcarriers (5 subbands x 48 subcarriers)
N_SUBBANDS = 5
SC_PER_SB = 48
COMB_SRS = 4
TONES_PER_HOP = SC_PER_SB // COMB_SRS  # 12 tones per hop
M_BS = 8
N_UE = 2
N_LAYERS = 2
L_PATHS = 4
HOP_TIMES = np.array([0, 2, 4, 6, 8], dtype=np.float64)  # 5 single-symbol SRS occasions, dt = 2 symbols
SNR_SRS_DB = 0.0  # Coverage-limited UL SRS SNR per active RE
SIGMA2_SRS_TRUE = 10.0 ** (-SNR_SRS_DB / 10.0)
SLOT1_TARGET_SYM = 18  # 10 symbols after last SRS at l=8 (14 + 4)
PDSCH_DMRS_SYMS = (2, 11)
PDSCH_DATA_SYMS = tuple(l for l in range(14) if l not in PDSCH_DMRS_SYMS)

PATTERNS = ("S_Costas", "S_Stride2", "S_3GPP")  # (P_good, P_mid, P_bad)
HOP_SEQS = {
    "S_Costas": (0, 3, 4, 2, 1),
    "S_Stride2": (0, 2, 4, 1, 3),
    "S_3GPP": (0, 1, 2, 3, 4),
}

_POW_DB = np.array([0.0, -1.8, -3.5, -5.2], dtype=np.float64)
PATH_POW = 10.0 ** (_POW_DB / 10.0)
PATH_POW /= np.sum(PATH_POW)


def zero_fit_invariants() -> Dict[str, Dict[str, float]]:
    """Computes exact Costas excess collisions `c_rep` and 12-tone Comb-4 2D Fisher `kappa_CRB`."""
    # Exact 60-sample frequency & time coordinates for any permutation pi
    r_local = 4.0 * np.arange(TONES_PER_HOP, dtype=np.float64)  # 0, 4, ..., 44
    t_60 = np.repeat(HOP_TIMES, TONES_PER_HOP)
    t_var = float(np.var(t_60))

    # Minimum possible CRB determinant at zero time-frequency covariance
    f_ref = np.concatenate([48.0 * b + r_local for b in range(5)])
    f_var = float(np.var(f_ref))
    det_opt = f_var * t_var

    out = {}
    for name, seq in HOP_SEQS.items():
        diffs_by_lag = {}
        crep = 0
        for i in range(5):
            for j in range(i + 1, 5):
                d = seq[j] - seq[i]
                lag = j - i
                diffs_by_lag.setdefault(lag, [])
                if d in diffs_by_lag[lag]:
                    crep += 1
                diffs_by_lag[lag].append(d)
        f_60 = np.concatenate([48.0 * b + r_local for b in seq])
        cov_tf = float(np.mean((t_60 - np.mean(t_60)) * (f_60 - np.mean(f_60))))
        det_p = f_var * t_var - cov_tf ** 2
        kappa = det_opt / det_p
        out[name] = {"c_rep": int(crep), "kappa_CRB": round(kappa, 2), "seq": list(seq)}

    assert out["S_3GPP"]["c_rep"] == 6 and abs(out["S_3GPP"]["kappa_CRB"] - 25.17) < 0.05
    assert out["S_Stride2"]["c_rep"] == 4 and out["S_Costas"]["c_rep"] == 0
    assert out["S_3GPP"]["kappa_CRB"] > out["S_Stride2"]["kappa_CRB"] > out["S_Costas"]["kappa_CRB"]
    return out


CODEC_PDSCH = BatchedSlotCodec16QAM(n_data_re=len(PDSCH_DATA_SYMS) * N_SC * N_LAYERS, seed=202702)


def draw_channel(seed: int) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(np.random.SeedSequence([seed, 2702, 0]))
    # Fractional delays tau in [0, 0.45 us] at df=30 kHz => tau*df in [0, 0.0135] cyc/sc
    tau_cyc = np.sort(rng.uniform(0.0, 0.0135, size=L_PATHS))
    # Speed v in [220, 300] km/h at 6.7 GHz, df=30 kHz (Tsym = 35.68 us) => fmax*Tsym in [0.0487, 0.0664]
    fmax_sym = float(rng.uniform(0.0487, 0.0664))
    aoa_dopp = rng.uniform(0.0, 2.0 * np.pi, size=L_PATHS)
    nu_sym = fmax_sym * np.cos(aoa_dopp)

    # BS ULA steering angles in [-60 deg, +60 deg], well-separated + realistic cluster spread
    sin_theta = rng.uniform(-0.85, 0.85, size=L_PATHS)
    A_bs = np.exp(1j * np.pi * sin_theta[:, None] * np.arange(M_BS, dtype=np.float64)[None, :])  # (L, 8)
    # Complex path gains per UE antenna (L, N_UE): E[|g_{l, u}|^2] = PATH_POW[l]
    g_ue = (rng.standard_normal((L_PATHS, N_UE)) + 1j * rng.standard_normal((L_PATHS, N_UE))) / math.sqrt(2.0)
    g_ue *= np.sqrt(PATH_POW)[:, None]
    # Full reciprocity channel tensor G_path[l, u, m_bs] (downlink H_dl[u, m_bs] = transpose of UL!)
    G_path = g_ue[:, :, None] * A_bs[:, None, :]  # (L, 2_ue, 8_bs)
    return {"tau_cyc": tau_cyc, "nu_sym": nu_sym, "G_path": G_path}


def observe_srs(ch: Dict[str, np.ndarray], pat_name: str, w_srs: np.ndarray, scale_nu: float) -> Tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    """Simulates 5-hop Comb-4 SRS with dual cyclic shift `n_cs in {0, 6}` (`+1` and `(-1)^r`, power 1/2 per UE port).
    Returns:
      `Y_despread`: shape `(5, 12, 2_ue, 8_bs)` cyclic-shift separated per-hop observations?
      Wait: keep exact raw `Y_srs` of shape `(5, 12, 8_bs)` AND do exact blind 12-pt IFFT cyclic-shift separation + noise estimation!
    """
    seq = HOP_SEQS[pat_name]
    r_idx = np.arange(TONES_PER_HOP, dtype=np.float64)
    k_mat = np.array([48.0 * b + 4.0 * r_idx for b in seq], dtype=np.float64)  # (5, 12)
    t_vec = HOP_TIMES  # (5,)

    tau = ch["tau_cyc"]
    nu = ch["nu_sym"] * scale_nu
    G = ch["G_path"]  # (L, 2_ue, 8_bs)

    # Evaluate UL channel H_ul[hop, r, u, m_bs]
    ph_t = np.exp(1j * 2.0 * np.pi * t_vec[:, None] * nu[None, :])  # (5, L)
    ph_f = np.exp(-1j * 2.0 * np.pi * k_mat[:, :, None] * tau[None, None, :])  # (5, 12, L)
    H_ul = np.einsum("hl,hrl,lum->hrum", ph_t, ph_f, G)  # (5, 12, 2, 8)

    # Transmit SRS: UE 0 uses s_0[r] = 1/sqrt(2), UE 1 uses s_1[r] = (-1)^r / sqrt(2) (total RE power = 1.0)
    cs_u1 = np.where((np.arange(TONES_PER_HOP) % 2) == 0, 1.0, -1.0)
    Y_raw = (H_ul[:, :, 0, :] + H_ul[:, :, 1, :] * cs_u1[None, :, None]) / math.sqrt(2.0) + math.sqrt(SIGMA2_SRS_TRUE) * w_srs

    # Blind noise variance + cyclic-shift separation via 12-pt unitary IFFT along the 12 Comb-4 tones of each hop:
    # Max path delay 0.0135 * 4 * 12 = 0.648 bins -> UE 0 sits cleanly in bins {0, 1, 11}, UE 1 sits in {5, 6, 7};
    # Bins {3, 9} are pure noise (`0` signal leakage: < -65 dB)!
    z_idft = np.fft.ifft(Y_raw, axis=1) * math.sqrt(TONES_PER_HOP)  # (5, 12, 8)
    sigma2_hat = float(max(np.mean(np.abs(z_idft[:, [3, 9], :]) ** 2), 1e-4))

    # Windowed cyclic-shift separation for UE 0 (bins 0,1,2,11) and UE 1 (shifted by 6: bins 5,6,7,8) -> back to 12 tones
    win0 = np.zeros(12, dtype=np.float64)
    win0[[0, 1, 2, 11]] = 1.0
    H0_hat = np.fft.fft(z_idft * win0[None, :, None] / math.sqrt(TONES_PER_HOP), axis=1) * math.sqrt(2.0)

    z_shift = np.fft.ifft(Y_raw * cs_u1[None, :, None], axis=1) * math.sqrt(TONES_PER_HOP)
    H1_hat = np.fft.fft(z_shift * win0[None, :, None] / math.sqrt(TONES_PER_HOP), axis=1) * math.sqrt(2.0)

    # Also return raw Y_raw so joint 3D-NOMP and Genie U work directly on the exact unwindowed observation equation!
    H_cs_sep = np.stack([H0_hat, H1_hat], axis=2)  # (5, 12, 2_ue, 8_bs), effective noise variance = 2 * (4/12) * sigma2 = (2/3)*sigma2
    return Y_raw, sigma2_hat, k_mat, H_cs_sep


# Fast vectorized coarse grid for 3D-NOMP
_TAU_COARSE = np.linspace(0.0, 0.015, 31)
_NU_COARSE = np.linspace(-0.075, 0.075, 41)
_NOMP_ATOMS_CACHE: Dict[str, np.ndarray] = {}


def _get_nomp_coarse_atoms(pat_name: str) -> np.ndarray:
    if pat_name in _NOMP_ATOMS_CACHE:
        return _NOMP_ATOMS_CACHE[pat_name]
    seq = HOP_SEQS[pat_name]
    r_idx = np.arange(TONES_PER_HOP, dtype=np.float64)
    k_flat = np.concatenate([48.0 * b + 4.0 * r_idx for b in seq])  # (60,)
    t_flat = np.repeat(HOP_TIMES, TONES_PER_HOP)  # (60,)
    # Build normalized 60-vectors for all (31 * 41 = 1271) grid points: shape (1271, 60)
    tt, nn = np.meshgrid(_TAU_COARSE, _NU_COARSE, indexing="ij")
    grid_t = tt.ravel()
    grid_n = nn.ravel()
    ph = np.exp(1j * 2.0 * np.pi * (grid_n[:, None] * t_flat[None, :] - grid_t[:, None] * k_flat[None, :])) / math.sqrt(60.0)
    _NOMP_ATOMS_CACHE[pat_name] = ph
    return ph


def estimate_srs_3dnomp(
    Y_raw: np.ndarray,  # (5, 12, 8_bs)
    pat_name: str,
    sigma2_hat: float,
    n_paths_max: int = 4,
    ridge_gain: float = 1.0,
    init_truth_tau_nu: Tuple[np.ndarray, np.ndarray] = None,
) -> np.ndarray:
    """Exact joint two-port cyclic-shift + M_BS=8 spatial-delay-Doppler continuous Newton 3D-NOMP (`X7`).
    Returns predicted DL channel `H_pred` at `SLOT1_TARGET_SYM` per PRB: shape `(N_RB, N_UE, M_BS)`.
    """
    seq = HOP_SEQS[pat_name]
    r_idx = np.arange(TONES_PER_HOP, dtype=np.float64)
    k_flat = np.concatenate([48.0 * b + 4.0 * r_idx for b in seq])  # (60,)
    t_flat = np.repeat(HOP_TIMES, TONES_PER_HOP)  # (60,)
    cs_flat = np.tile(np.where((np.arange(TONES_PER_HOP) % 2) == 0, 1.0, -1.0), 5) / math.sqrt(2.0)
    c0_flat = np.full(60, 1.0 / math.sqrt(2.0))

    Y_60 = Y_raw.reshape(60, M_BS)
    # Also form cyclic-shift-rotated copies for fast vectorized 1271-grid correlation across all 8 BS antennas & 2 UE ports
    atoms_coarse = _get_nomp_coarse_atoms(pat_name)  # (G, 60)
    reg = max(sigma2_hat * ridge_gain, 1e-4)

    def build_2port_cols(tau: float, nu: float) -> np.ndarray:
        ph = np.exp(1j * 2.0 * np.pi * (nu * t_flat - tau * k_flat))
        return np.column_stack([ph * c0_flat, ph * cs_flat])  # (60, 2)

    def score_pt(tau: float, nu: float, R_res: np.ndarray) -> float:
        A2 = build_2port_cols(tau, nu)  # (60, 2)
        AhR = A2.conj().T @ R_res  # (2, 8)
        gram = A2.conj().T @ A2 + reg * np.eye(2)
        sol = np.linalg.solve(gram, AhR)
        return float(np.real(np.sum(AhR.conj() * sol)))

    R_res = Y_60.copy()
    found_tau, found_nu = [], []
    if init_truth_tau_nu is not None:
        t_in, n_in = init_truth_tau_nu
        cand_inits = [(float(t_in[i]), float(n_in[i])) for i in range(min(n_paths_max, len(t_in)))]
    else:
        cand_inits = None

    for p_idx in range(n_paths_max):
        if cand_inits is not None and p_idx < len(cand_inits):
            best_t, best_n = cand_inits[p_idx]
        else:
            # Vectorized correlation across all 1271 (tau, nu) grid points x 2 cyclic shifts x 8 BS antennas!
            proj0 = atoms_coarse.conj() @ (R_res * c0_flat[:, None])  # (1271, 8)
            proj1 = atoms_coarse.conj() @ (R_res * cs_flat[:, None])  # (1271, 8)
            scores = np.sum(np.abs(proj0) ** 2 + np.abs(proj1) ** 2, axis=1)
            best_idx = int(np.argmax(scores))
            it_idx, in_idx = divmod(best_idx, len(_NU_COARSE))
            best_t = float(_TAU_COARSE[it_idx])
            best_n = float(_NU_COARSE[in_idx])

        # Local coordinate refinement (5 halving steps -> sub-grid precision 1.5e-5 in tau, 1e-4 in nu!)
        st_t, st_n = 0.0005, 0.0035
        cur_sc = score_pt(best_t, best_n, R_res)
        for _ in range(5):
            for dt in (-st_t, st_t):
                tc = float(np.clip(best_t + dt, 0.0, 0.018))
                sc = score_pt(tc, best_n, R_res)
                if sc > cur_sc:
                    best_t, cur_sc = tc, sc
            for dn in (-st_n, st_n):
                nc = float(np.clip(best_n + dn, -0.09, 0.09))
                sc = score_pt(best_t, nc, R_res)
                if sc > cur_sc:
                    best_n, cur_sc = nc, sc
            st_t *= 0.5
            st_n *= 0.5

        found_tau.append(best_t)
        found_nu.append(best_n)
        A_all = np.hstack([build_2port_cols(ti, ni) for ti, ni in zip(found_tau, found_nu)])  # (60, 2*K)
        gram_all = A_all.conj().T @ A_all + reg * np.eye(A_all.shape[1])
        G_est = np.linalg.solve(gram_all, A_all.conj().T @ Y_60)  # (2*K, 8_bs)
        R_res = Y_60 - A_all @ G_est

    K_f = len(found_tau)
    G_kap = G_est.reshape(K_f, N_UE, M_BS)
    k_rb = 12.0 * np.arange(N_RB, dtype=np.float64) + 5.5
    H_pred = np.zeros((N_RB, N_UE, M_BS), dtype=np.complex128)
    for idx_f, (ti, ni) in enumerate(zip(found_tau, found_nu)):
        ph_ext = np.exp(1j * 2.0 * np.pi * (SLOT1_TARGET_SYM * ni - k_rb * ti))  # (20,)
        H_pred += ph_ext[:, None, None] * G_kap[idx_f][None, :, :]
    return H_pred


_SRS_LMMSE_CACHE: Dict[Tuple[str, float, float], Tuple[np.ndarray, np.ndarray]] = {}


def estimate_srs_2dlmmse(H_cs_sep: np.ndarray, pat_name: str, sigma2_hat: float, fd_hyp: float, tau_max_hyp: float, ridge_mul: float) -> np.ndarray:
    """2D spatio-temporal Wiener LMMSE from cyclic-shift-separated SRS observations `(5, 12, 2, 8)` to Slot-1 PRBs."""
    key = (pat_name, round(fd_hyp, 4), round(tau_max_hyp, 5))
    if key not in _SRS_LMMSE_CACHE:
        seq = HOP_SEQS[pat_name]
        r_idx = np.arange(TONES_PER_HOP, dtype=np.float64)
        k_p = np.concatenate([48.0 * b + 4.0 * r_idx for b in seq])  # (60,)
        l_p = np.repeat(HOP_TIMES, TONES_PER_HOP)  # (60,)
        dk = k_p[:, None] - k_p[None, :]
        dl = l_p[:, None] - l_p[None, :]
        R_pp = np.exp(-1j * np.pi * dk * tau_max_hyp) * np.sinc(dk * tau_max_hyp) * j0(2.0 * np.pi * fd_hyp * dl)

        k_rb = 12.0 * np.arange(N_RB, dtype=np.float64) + 5.5
        dk_tp = k_rb[:, None] - k_p[None, :]
        dl_tp = float(SLOT1_TARGET_SYM) - l_p[None, :]
        R_tp = np.exp(-1j * np.pi * dk_tp * tau_max_hyp) * np.sinc(dk_tp * tau_max_hyp) * j0(2.0 * np.pi * fd_hyp * dl_tp)
        _SRS_LMMSE_CACHE[key] = (R_pp, R_tp)

    R_pp, R_tp = _SRS_LMMSE_CACHE[key]
    reg = max((2.0 / 3.0) * sigma2_hat * ridge_mul, 1e-4)
    W = np.linalg.solve(R_pp + reg * np.eye(60), R_tp.conj().T).conj().T  # (20, 60)
    H_flat = H_cs_sep.reshape(60, N_UE * M_BS)
    return (W @ H_flat).reshape(N_RB, N_UE, M_BS)


def estimate_srs_genie_u(Y_raw: np.ndarray, pat_name: str, ch: Dict[str, np.ndarray], scale_nu: float) -> np.ndarray:
    """Genie Upper Bound `U(P)`: gifts true `(tau_cyc, nu_sym)` support on SRS, estimating complex
    path gains `(L_PATHS, 2_ue, 8_bs)` from the noisy `Y_raw`.
    """
    seq = HOP_SEQS[pat_name]
    r_idx = np.arange(TONES_PER_HOP, dtype=np.float64)
    k_flat = np.concatenate([48.0 * b + 4.0 * r_idx for b in seq])
    t_flat = np.repeat(HOP_TIMES, TONES_PER_HOP)
    cs_flat = np.tile(np.where((np.arange(TONES_PER_HOP) % 2) == 0, 1.0, -1.0), 5) / math.sqrt(2.0)
    c0_flat = np.full(60, 1.0 / math.sqrt(2.0))

    tau = ch["tau_cyc"]
    nu = ch["nu_sym"] * scale_nu
    cols = []
    for ell in range(L_PATHS):
        ph = np.exp(1j * 2.0 * np.pi * (nu[ell] * t_flat - tau[ell] * k_flat))
        cols.extend([ph * c0_flat, ph * cs_flat])
    A_true = np.column_stack(cols)  # (60, 2*L)
    prior_prec = np.repeat(1.0 / np.maximum(PATH_POW, 1e-6), N_UE) * SIGMA2_SRS_TRUE
    gram = A_true.conj().T @ A_true + np.diag(prior_prec)
    G_hat = np.linalg.solve(gram, A_true.conj().T @ Y_raw.reshape(60, M_BS)).reshape(L_PATHS, N_UE, M_BS)

    k_rb = 12.0 * np.arange(N_RB, dtype=np.float64) + 5.5
    H_pred = np.zeros((N_RB, N_UE, M_BS), dtype=np.complex128)
    for ell in range(L_PATHS):
        ph_ext = np.exp(1j * 2.0 * np.pi * (SLOT1_TARGET_SYM * nu[ell] - k_rb * tau[ell]))
        H_pred += ph_ext[:, None, None] * G_hat[ell][None, :, :]
    return H_pred


def compute_dl_precoder(H_pred: np.ndarray) -> np.ndarray:
    W_dl = np.zeros((N_RB, M_BS, N_LAYERS), dtype=np.complex128)
    for b in range(N_RB):
        _, _, Vh = np.linalg.svd(H_pred[b], full_matrices=False)
        W_dl[b] = Vh[:N_LAYERS, :].conj().T / math.sqrt(N_LAYERS)
    return W_dl


def eval_dl_slot1_channel(ch: Dict[str, np.ndarray], scale_nu: float) -> np.ndarray:
    tau = ch["tau_cyc"]
    nu = ch["nu_sym"] * scale_nu
    G = ch["G_path"]  # (L, 2_ue, 8_bs)
    l_arr = np.arange(14, 28, dtype=np.float64)
    k_arr = np.arange(N_SC, dtype=np.float64)
    ph_t = np.exp(1j * 2.0 * np.pi * l_arr[:, None] * nu[None, :])
    ph_f = np.exp(-1j * 2.0 * np.pi * k_arr[:, None] * tau[None, :])
    return np.einsum("sl,kl,lum->skum", ph_t, ph_f, G)


def run_slot1_pdsch(
    H_slot1: np.ndarray,  # (14, 240, 2, 8)
    W_dl: np.ndarray,     # (20, 8, 2)
    tx_syms_data: np.ndarray,  # (12, 240, 2)
    info_bits: np.ndarray,
    noise_unit: np.ndarray,
    snr_db: float,
    use_true_data_in_r3: bool = False,
) -> int:
    W_sc = np.repeat(W_dl, 12, axis=0)
    H_eff = np.einsum("skum,kml->skul", H_slot1, W_sc)  # (14, 240, 2, 2)
    return run_pdsch_mimo_r3_slot(
        H_eff,
        tx_syms_data,
        info_bits,
        noise_unit,
        snr_db,
        CODEC_PDSCH,
        dmrs_syms=PDSCH_DMRS_SYMS,
        use_true_data_in_r3=use_true_data_in_r3,
    )


def tune_steelman(tune_seeds: Sequence[int], snr_tune_db: float = 8.0) -> Dict[str, Dict[str, object]]:
    fd_grid = [0.0, 0.03, 0.055, 0.08]
    tau_grid = [0.008, 0.015, 0.025]
    ridge_grid = [0.25, 1.0, 4.0, 16.0]
    snr_lin = 10.0 ** (snr_tune_db / 10.0)

    chosen = {}
    for p_idx, pat in enumerate(PATTERNS):
        frames = []
        for s in tune_seeds:
            ch = draw_channel(s)
            rng_w = np.random.default_rng(np.random.SeedSequence([s, 2702, 1, p_idx]))
            w_srs = (rng_w.standard_normal((5, TONES_PER_HOP, M_BS)) + 1j * rng_w.standard_normal((5, TONES_PER_HOP, M_BS))) / math.sqrt(2.0)
            Y_raw, sig2_hat, _, H_cs_sep = observe_srs(ch, pat, w_srs, scale_nu=1.0)
            H_mid = eval_dl_slot1_channel(ch, scale_nu=1.0)[4]  # symbol 18
            frames.append((Y_raw, sig2_hat, H_cs_sep, H_mid))

        def score_pred(kind: str, params: Tuple) -> float:
            tot = 0.0
            for Y_raw, sig2_hat, H_cs, H_mid in frames:
                if kind == "lmmse":
                    fd_h, tm_h, rm = params
                    H_p = estimate_srs_2dlmmse(H_cs, pat, sig2_hat, fd_h, tm_h, rm)
                else:
                    np_m, rg = params
                    H_p = estimate_srs_3dnomp(Y_raw, pat, sig2_hat, n_paths_max=np_m, ridge_gain=rg)
                W_dl = compute_dl_precoder(H_p)
                W_sc = np.repeat(W_dl, 12, axis=0)
                He = np.einsum("kum,kml->kul", H_mid, W_sc)
                G2 = np.einsum("kul,kvl->kuv", He, He.conj())
                det = np.real((1.0 + snr_lin * G2[:, 0, 0]) * (1.0 + snr_lin * G2[:, 1, 1]) - (snr_lin ** 2) * (np.abs(G2[:, 0, 1]) ** 2))
                tot += float(np.mean(np.log2(np.maximum(det, 1.0))))
            return tot / len(frames)

        best_gain, best_cfg = -1e9, None
        for fd_h in fd_grid:
            for tm_h in tau_grid:
                for rm in ridge_grid:
                    sc = score_pred("lmmse", (fd_h, tm_h, rm))
                    if sc > best_gain:
                        best_gain, best_cfg = sc, {"kind": "lmmse", "fd_hyp": fd_h, "tau_max_hyp": tm_h, "ridge_mul": rm}

        if best_cfg["ridge_mul"] in (ridge_grid[0], ridge_grid[-1]):
            ext = [0.0625] if best_cfg["ridge_mul"] == ridge_grid[0] else [64.0]
            for rm in ext:
                sc = score_pred("lmmse", (best_cfg["fd_hyp"], best_cfg["tau_max_hyp"], rm))
                if sc > best_gain:
                    best_gain, best_cfg = sc, {"kind": "lmmse", "fd_hyp": best_cfg["fd_hyp"], "tau_max_hyp": best_cfg["tau_max_hyp"], "ridge_mul": rm}

        best_nomp_gain, best_nomp_cfg = -1e9, None
        for np_m in (3, 4, 5):
            for rg in (0.25, 1.0, 4.0):
                sc = score_pred("3dnomp", (np_m, rg))
                if sc > best_nomp_gain:
                    best_nomp_gain, best_nomp_cfg = sc, {"kind": "3dnomp", "n_paths_max": np_m, "ridge_gain": rg}

        if best_nomp_gain > best_gain:
            best_gain, best_cfg = best_nomp_gain, dict(best_nomp_cfg)

        best_cfg["tune_rate_bps_hz"] = round(best_gain, 4)
        best_cfg["nomp_best_cfg"] = dict(best_nomp_cfg)
        best_cfg["nomp_tune_rate_bps_hz"] = round(best_nomp_gain, 4)
        chosen[pat] = best_cfg
    return chosen


_G_TUNED2: Dict[str, Dict[str, object]] = {}
_G_SNRS2: List[float] = []


def _init_w2(tuned, snrs):
    global _G_TUNED2, _G_SNRS2
    _G_TUNED2 = tuned
    _G_SNRS2 = snrs


def eval_one_frame(seed: int) -> Tuple[int, Dict[str, Dict[str, Dict[float, int]]]]:
    ch = draw_channel(seed)
    rng_bits = np.random.default_rng(np.random.SeedSequence([seed, 2702, 2]))
    info_bits, flat_syms = CODEC_PDSCH.encode(rng_bits)
    tx_syms_data = flat_syms.reshape(len(PDSCH_DATA_SYMS), N_SC, N_LAYERS)

    rng_w1 = np.random.default_rng(np.random.SeedSequence([seed, 2702, 3]))
    noise_slot1_unit = (rng_w1.standard_normal((14, N_SC, N_UE)) + 1j * rng_w1.standard_normal((14, N_SC, N_UE))) / math.sqrt(2.0)

    H_slot1_imp = eval_dl_slot1_channel(ch, scale_nu=1.0)
    H_slot1_ctl = eval_dl_slot1_channel(ch, scale_nu=0.0)

    out_f: Dict[str, Dict[str, Dict[float, int]]] = {}
    for p_idx, pat in enumerate(PATTERNS):
        cfg = _G_TUNED2[pat]
        rng_w0 = np.random.default_rng(np.random.SeedSequence([seed, 2702, 1, p_idx]))
        w_srs = (rng_w0.standard_normal((5, TONES_PER_HOP, M_BS)) + 1j * rng_w0.standard_normal((5, TONES_PER_HOP, M_BS))) / math.sqrt(2.0)

        Y_imp, sig2_imp, _, H_cs_imp = observe_srs(ch, pat, w_srs, scale_nu=1.0)
        Y_ctl, sig2_ctl, _, H_cs_ctl = observe_srs(ch, pat, w_srs, scale_nu=0.0)

        W_u = compute_dl_precoder(estimate_srs_genie_u(Y_imp, pat, ch, scale_nu=1.0))
        W_uc = compute_dl_precoder(estimate_srs_genie_u(Y_ctl, pat, ch, scale_nu=0.0))

        def run_s(Y_in, H_cs_in, sig2_in):
            if cfg["kind"] == "lmmse":
                return estimate_srs_2dlmmse(H_cs_in, pat, sig2_in, cfg["fd_hyp"], cfg["tau_max_hyp"], cfg["ridge_mul"])
            return estimate_srs_3dnomp(Y_in, pat, sig2_in, cfg["n_paths_max"], cfg["ridge_gain"])

        W_s = compute_dl_precoder(run_s(Y_imp, H_cs_imp, sig2_imp))
        W_c = compute_dl_precoder(run_s(Y_ctl, H_cs_ctl, sig2_ctl))

        nc = cfg["nomp_best_cfg"]
        W_dp = compute_dl_precoder(
            estimate_srs_3dnomp(Y_imp, pat, sig2_imp, nc["n_paths_max"], nc["ridge_gain"], init_truth_tau_nu=(ch["tau_cyc"], ch["nu_sym"]))
        )

        arms = {a: {} for a in ("U", "S", "C", "D", "D_probe", "U_clean")}
        for snr_db in _G_SNRS2:
            arms["U"][snr_db] = run_slot1_pdsch(H_slot1_imp, W_u, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
            arms["S"][snr_db] = run_slot1_pdsch(H_slot1_imp, W_s, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
            arms["C"][snr_db] = run_slot1_pdsch(H_slot1_ctl, W_c, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
            arms["D"][snr_db] = run_slot1_pdsch(H_slot1_imp, W_s, tx_syms_data, info_bits, noise_slot1_unit, snr_db, True)
            arms["D_probe"][snr_db] = run_slot1_pdsch(H_slot1_imp, W_dp, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
            arms["U_clean"][snr_db] = run_slot1_pdsch(H_slot1_ctl, W_uc, tx_syms_data, info_bits, noise_slot1_unit, snr_db, False)
        out_f[pat] = arms
    return seed, out_f


def run_batch(eval_seeds: Sequence[int], tuned, snrs: List[float], procs: int):
    agg = {p: {a: {s: [] for s in snrs} for a in ("U", "S", "C", "D", "D_probe", "U_clean")} for p in PATTERNS}
    if procs <= 1:
        _init_w2(tuned, snrs)
        rows = [eval_one_frame(s) for s in eval_seeds]
    else:
        with Pool(processes=procs, initializer=_init_w2, initargs=(tuned, snrs)) as pool:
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
        tune_seeds = list(range(20273000, 20273004))
        eval_seeds = list(range(20274000, 20274006))
        snrs = [0.0, 6.0, 12.0, 18.0]
    else:
        tune_seeds = list(range(20273000, 20273024))
        eval_seeds = list(range(20274000, 20274200))
        snrs = [float(x) for x in range(0, 22, 2)]

    tuned = tune_steelman(tune_seeds, snr_tune_db=8.0)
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
        "probe_id": "K27-2",
        "mode": args.mode,
        "procs": args.procs,
        "N_RB": N_RB,
        "M_BS": M_BS,
        "N_UE": N_UE,
        "L_PATHS": L_PATHS,
        "snr_srs_db": SNR_SRS_DB,
        "tune_seeds": [tune_seeds[0], tune_seeds[-1], len(tune_seeds)],
        "eval_seeds": [eval_seeds[0], eval_seeds[-1], len(eval_seeds)],
        "zero_fit_invariants": zf,
        "r1_tuned_steelman": tuned,
        "elapsed_sec": round(elapsed, 2),
    }
    save_r27_json(args.out, verdict, cfg)
    print(f"[K27-2 {args.mode}] done in {elapsed:.1f}s | mode={verdict['readout_mode']} | HIT={verdict['HIT']}")
    if "delta_u_bad_minus_good_db" in verdict:
        print("  LOSS_U:", verdict["loss_u_db"], "Delta_U:", verdict["delta_u_bad_minus_good_db"], verdict["delta_u_ci95"])
        print("  LOSS_C:", verdict["loss_c_db"], "Delta_C:", verdict["delta_c_bad_minus_good_db"], verdict["delta_c_ci95"])
    elif "top2_floor_eval" in verdict:
        print("  Floor eval:", verdict["top2_floor_eval"])


if __name__ == "__main__":
    main()
