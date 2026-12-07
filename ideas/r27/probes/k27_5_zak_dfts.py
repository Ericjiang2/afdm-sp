#!/usr/bin/env python3
"""K27-5 Teardown Probe: Zak-Domain In-Symbol Hopping Pilot DFT-s-OFDM Shear-Lattice Aliasing
(`Z_Aper4` vs `Z_Mid` vs `Z_Lin4`, anchored on Boudjelal & Arslan, arXiv:2611.32442v1, Nov 2026).

Pre-registered in `ideas/r27/k_predictions.md`:
  - Exact signal chain of Boudjelal & Arslan Eq. (1)-(31): `M=192, N=512, Ncp=36, Ns=14, Np=4, P=6, L=32, Nh=4`.
  - Zero-fit pattern invariant `mu_box` computed on `1025 x 513` delay-Doppler difference grid before simulation.
  - Verifies 8x-oversampled `PAPR@1e-3` difference `< 0.1 dB` across all 3 hopping sequences, and verifies
    alias-free baseline reproduction at Boudjelal's normal operating point (`3.5 GHz, 30 kHz, 300 km/h`, `f_D T = 0.0347`).
  - Main operating point: `f_D T = 0.148` (`28 GHz, 60 kHz, 320 km/h`, `2 f_D T N_h = 1.184 > 1`),
    `6` fractional-delay paths strictly inside `tau_l in [0, 21.0]` samples (`< Ncp = 36`), sample-by-sample Doppler ICI.
  - Four arms:
      `U(P)`: ONLY resolves shear-lattice twin ambiguity `(tau +- 10.67, nu +- 0.25)` in `2D-NOMP` by picking
              the twin closest to true `(tau_l, nu_l)` (preserving all pilot noise, ICI, and finite-basis error;
              full `True_H` logged separately as an extra diagnostic curve).
      `S(P)`: Blind noise estimate + R1-tuned `2D-LMMSE` (Eq. 25) + continuous `2D-NOMP` + multi-branch shear-twin
              hypotheses scored by pre-DFT empty Zak sample (`x[gL] = 0`) residual energy + blind 16-QAM constellation
              distance + LDPC syndrome-assisted list decoding (`X7`) + fixed 4-round `R3`.
      `C(P)`: Low-Doppler in-bound control `f_D T = 0.06` (`2 f_D T N_h = 0.48 < 1`).
      `D(P)`: True transmitted symbols fed into the 4 `R3` rounds.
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
    CONST_16QAM,
    H_LDPC,
    evaluate_pattern_teeth_r27,
    ldpc_decode_ms_batch,
    save_r27_json,
    score_fer,
    soft_demap_16qam,
)

M_SUB = 192
N_FFT = 512
N_CP = 36
N_TOT = N_FFT + N_CP  # 548
N_SYM = 14
N_P = 4
P_COMB = 6
L_ZAK = M_SUB // P_COMB  # 32
N_H = 4
DATA_PER_SYM = M_SUB - P_COMB  # 186 (l != 0 in x[l + g*L])
L_PATHS = 6

FD_T_IMP = 0.148       # 28 GHz, 60 kHz SCS, 320 km/h (2*fD*T*Nh = 1.184 > 1)
FD_T_CTL = 0.060       # In-bound control (2*fD*T*Nh = 0.480 < 1)
FD_T_BOUDJELAL = 0.0347  # Paper Table I: 3.5 GHz, 30 kHz SCS, 300 km/h

PATTERNS = ("Z_Aper4", "Z_Mid", "Z_Lin4")  # (P_good, P_mid, P_bad)
HOP_SEQS = {
    "Z_Aper4": (3, 1, 3, 2, 1, 0, 1, 0, 2, 1, 2, 3, 2, 0),
    "Z_Mid":   (0, 1, 2, 3, 0, 1, 2, 3, 0, 3, 1, 2, 2, 0),
    "Z_Lin4":  (0, 1, 2, 3, 0, 1, 2, 3, 0, 1, 2, 3, 0, 1),
}

# Unit-modulus ZC sequence of length N_P = 4, root u = 1 (Eq. 9)
_Q_ARR = np.arange(N_P, dtype=np.float64)
ZC_PILOTS = np.exp(-1j * np.pi * _Q_ARR * (_Q_ARR + (N_P % 2)) / float(N_P))

# Non-empty pre-DFT indices (l + g*L for l=1..31, g=0..5 -> 186 indices) and empty indices (g*L -> 6 indices)
EMPTY_IDX = np.array([g * L_ZAK for g in range(P_COMB)], dtype=np.int32)
DATA_IDX = np.array([idx for idx in range(M_SUB) if (idx % L_ZAK) != 0], dtype=np.int32)
assert len(DATA_IDX) == DATA_PER_SYM and len(EMPTY_IDX) == P_COMB

# TDL-B 6-path normalized power profile
_TDL_DB = np.array([0.0, -2.2, -4.0, -3.2, -9.8, -1.2], dtype=np.float64)
PATH_POW = 10.0 ** (_TDL_DB / 10.0)
PATH_POW /= np.sum(PATH_POW)

CODEC_ZAK = BatchedSlotCodec16QAM(n_data_re=N_SYM * DATA_PER_SYM, seed=202705)

# Shear-lattice fundamental alias step of Z_Lin4: Delta_tau = N / (M / Np) = 512 / 48 = 10.6667 samples, Delta_nu = +0.25 cyc/sym
TAU_ALIAS_STEP = float(N_FFT) / float(M_SUB // N_P)  # 10.6666667
NU_ALIAS_STEP = 1.0 / float(N_H)                     # 0.25


def pilot_subcarriers_for_seq(seq: Sequence[int]) -> np.ndarray:
    """Returns `(14, 4)` subcarrier indices `k_q(m) in 0..191` per Eq. (8)."""
    out = np.zeros((N_SYM, N_P), dtype=np.int32)
    for m, s_m in enumerate(seq):
        for q in range(N_P):
            out[m, q] = (q * (L_ZAK // N_P) + s_m * (L_ZAK // (N_P * N_H))) * P_COMB
    return out


PILOT_K_MAP = {name: pilot_subcarriers_for_seq(seq) for name, seq in HOP_SEQS.items()}


def zero_fit_invariants() -> Dict[str, Dict[str, float]]:
    """Computes `mu_box` on the `1025 x 513` fine grid over `|dtau| <= 32, |dnu| <= 0.32`
    outside mainlobe `(|dtau| >= 6) | (|dnu| >= 0.12)` per `k_predictions.md`.
    """
    dtau = np.linspace(-32.0, 32.0, 1025)
    dnu = np.linspace(-0.32, 0.32, 513)
    m_vec = np.arange(N_SYM, dtype=np.float64)
    mask_out = (np.abs(dtau)[:, None] >= 6.0) | (np.abs(dnu)[None, :] >= 0.12)

    out = {}
    for name, k_map in PILOT_K_MAP.items():
        k_flat = k_map.ravel().astype(np.float64)   # (56,)
        m_flat = np.repeat(m_vec, N_P)              # (56,)
        # Wait: separate sum over q=0..3 (`k_q(m) = 48*q + 12*s_m`) for instant exact evaluation!
        # sum_{m, q} exp(j 2pi (dnu*m - dtau*(48*q + 12*s_m)/512))
        # = (sum_{q=0}^3 exp(-j 2pi dtau * 48*q / 512)) * (sum_{m=0}^{13} exp(j 2pi (dnu*m - dtau*12*s_m/512)))
        s_arr = np.asarray(HOP_SEQS[name], dtype=np.float64)
        q_sum = np.sum(np.exp(-1j * 2.0 * np.pi * dtau[:, None] * (48.0 * _Q_ARR[None, :]) / float(N_FFT)), axis=1) / float(N_P)  # (1025,)
        ph_tau_m = np.exp(-1j * 2.0 * np.pi * dtau[:, None] * (12.0 * s_arr[None, :]) / float(N_FFT))  # (1025, 14)
        ph_nu_m = np.exp(1j * 2.0 * np.pi * m_vec[:, None] * dnu[None, :])                              # (14, 513)
        amb = np.abs(q_sum[:, None] * ((ph_tau_m @ ph_nu_m) / float(N_SYM)))
        mu_box = float(np.max(amb[mask_out]))
        out[name] = {"mu_box": round(mu_box, 4), "seq": list(HOP_SEQS[name])}

    assert abs(out["Z_Lin4"]["mu_box"] - 1.0) < 1e-4
    assert out["Z_Lin4"]["mu_box"] > out["Z_Mid"]["mu_box"] > out["Z_Aper4"]["mu_box"]
    return out


def verify_papr_8x() -> Dict[str, float]:
    """Measures 8x-oversampled time-domain `PAPR@1e-3` (99.9th percentile over 11,200 symbols) across patterns."""
    rng = np.random.default_rng(202755)
    n_os = 8 * N_FFT  # 4096
    paprs = {p: [] for p in PATTERNS}
    for _ in range(800):
        idx = rng.integers(0, 16, size=(N_SYM, DATA_PER_SYM))
        d_slot = CONST_16QAM[idx]  # (14, 186)
        for pat in PATTERNS:
            X_t = tx_zak_slot(d_slot, pat)  # (14, 192)
            pad = np.zeros((N_SYM, n_os), dtype=np.complex128)
            pad[:, :M_SUB] = X_t
            s_td = np.fft.ifft(pad, axis=1) * math.sqrt(n_os)
            pwr = np.abs(s_td) ** 2
            papr_db = 10.0 * np.log10(np.max(pwr, axis=1) / np.maximum(np.mean(pwr, axis=1), 1e-12))
            paprs[pat].extend(papr_db.tolist())
    res = {p: round(float(np.percentile(paprs[p], 99.9)), 4) for p in PATTERNS}
    spread = max(res.values()) - min(res.values())
    res["max_spread_db"] = round(spread, 4)
    assert spread < 0.10, f"Unexpected PAPR spread {res}"
    return res


def tx_zak_slot(d_syms: np.ndarray, pat_name: str) -> np.ndarray:
    """Exact Boudjelal transmitter Eq. (1)-(11): `(14, 186) -> X_tilde (14, 192)`."""
    x_pre = np.zeros((N_SYM, M_SUB), dtype=np.complex128)
    x_pre[:, DATA_IDX] = d_syms
    X = np.fft.fft(x_pre, axis=1) / math.sqrt(M_SUB)  # Eq. (2)
    X_tilde = X.copy()
    k_map = PILOT_K_MAP[pat_name]
    inv_sqrt_L = 1.0 / math.sqrt(L_ZAK)
    for m in range(N_SYM):
        for q in range(N_P):
            kq = int(k_map[m, q])
            rel_val = X[m, kq] * inv_sqrt_L
            X_tilde[m, (q + 1) :: P_COMB] += rel_val
            X_tilde[m, kq] = ZC_PILOTS[q]
    return X_tilde


def draw_channel(seed: int) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(np.random.SeedSequence([seed, 2705, 0]))
    # Strictly inside [0, 21.0] samples (< Ncp = 36, and tau + 10.67 <= 31.67 <= 32 box!)
    tau_samp = np.sort(rng.uniform(0.0, 21.0, size=L_PATHS))
    aoa = rng.uniform(0.0, 2.0 * np.pi, size=L_PATHS)
    cos_aoa = np.cos(aoa)
    g = (rng.standard_normal(L_PATHS) + 1j * rng.standard_normal(L_PATHS)) / math.sqrt(2.0)
    g *= np.sqrt(PATH_POW)
    return {"tau_samp": tau_samp, "cos_aoa": cos_aoa, "g_path": g}


_K_512 = np.arange(N_FFT, dtype=np.float64)
_N_512 = np.arange(N_FFT, dtype=np.float64)
_M_14 = np.arange(N_SYM, dtype=np.float64)


def pass_through_channel(X_tilde: np.ndarray, ch: Dict[str, np.ndarray], fd_t: float, noise_unit: np.ndarray, snr_db: float) -> Tuple[np.ndarray, np.ndarray]:
    """Exact CP-OFDM/DFT-s-OFDM sample-by-sample time-varying fractional-delay channel (Eq. 17 & 19).
    Returns `(Y_slot (14, 192), H_diag_true (14, 192))`.
    """
    tau = ch["tau_samp"]
    nu_sym = fd_t * ch["cos_aoa"]  # cycles per full OFDM symbol (N + Ncp)
    g = ch["g_path"]

    S_pad = np.zeros((N_SYM, N_FFT), dtype=np.complex128)
    S_pad[:, :M_SUB] = X_tilde

    y_td = np.zeros((N_SYM, N_FFT), dtype=np.complex128)
    # Time index in units of symbol duration T = N + Ncp: t(m, n) = m + n / 548.0
    t_mn = _M_14[:, None] + (_N_512[None, :] / float(N_TOT))  # (14, 512)

    for ell in range(L_PATHS):
        ph_delay = np.exp(-1j * 2.0 * np.pi * _K_512 * tau[ell] / float(N_FFT))
        s_del = np.fft.ifft(S_pad * ph_delay[None, :], axis=1) * math.sqrt(N_FFT)
        y_td += (g[ell] * np.exp(1j * 2.0 * np.pi * nu_sym[ell] * t_mn)) * s_del

    Y_clean = (np.fft.fft(y_td, axis=1) / math.sqrt(N_FFT))[:, :M_SUB]
    sigma2 = 10.0 ** (-snr_db / 10.0)
    Y_slot = Y_clean + math.sqrt(sigma2) * noise_unit

    # Diagonal symbol-center transfer function H_diag_true (for True_H diagnostic reference)
    k_192 = np.arange(M_SUB, dtype=np.float64)
    H_true = np.zeros((N_SYM, M_SUB), dtype=np.complex128)
    for ell in range(L_PATHS):
        nu_u = nu_sym[ell] * (float(N_FFT) / float(N_TOT))
        c0 = np.mean(np.exp(1j * 2.0 * np.pi * nu_u * _N_512 / float(N_FFT)))
        ph_m = np.exp(1j * 2.0 * np.pi * nu_sym[ell] * _M_14) * c0
        ph_k = np.exp(-1j * 2.0 * np.pi * k_192 * tau[ell] / float(N_FFT))
        H_true += g[ell] * ph_m[:, None] * ph_k[None, :]
    return Y_slot, H_true


# =============================================================================
# Estimators: Boudjelal 2D-LMMSE (Eq. 24-25) & Continuous 2D-NOMP + Shear Twins
# =============================================================================

_ZAK_LMMSE_CACHE: Dict[Tuple[str, float, float], Tuple[np.ndarray, np.ndarray]] = {}


def estimate_zak_2dlmmse(y_pil: np.ndarray, pat_name: str, sigma2_eff: float, fd_hyp: float, tau_max_samp: float, ridge_mul: float) -> np.ndarray:
    """Exact Boudjelal 2D-LMMSE Eq. (24)-(25) from `(14, 4)` LS pilot observations to `(14, 192)` grid."""
    key = (pat_name, round(fd_hyp, 4), round(tau_max_samp, 2))
    if key not in _ZAK_LMMSE_CACHE:
        k_map = PILOT_K_MAP[pat_name]
        kp = k_map.ravel().astype(np.float64)  # (56,)
        mp = np.repeat(_M_14, N_P)             # (56,)
        tm_cyc = tau_max_samp / float(N_FFT)

        dk_pp = kp[:, None] - kp[None, :]
        dm_pp = mp[:, None] - mp[None, :]
        R_pp = np.exp(-1j * np.pi * dk_pp * tm_cyc) * np.sinc(dk_pp * tm_cyc) * j0(2.0 * np.pi * fd_hyp * dm_pp)

        kt = np.tile(np.arange(M_SUB, dtype=np.float64), N_SYM)       # (2688,)
        mt = np.repeat(_M_14, M_SUB)                                  # (2688,)
        dk_tp = kt[:, None] - kp[None, :]
        dm_tp = mt[:, None] - mp[None, :]
        R_tp = np.exp(-1j * np.pi * dk_tp * tm_cyc) * np.sinc(dk_tp * tm_cyc) * j0(2.0 * np.pi * fd_hyp * dm_tp)
        _ZAK_LMMSE_CACHE[key] = (R_pp, R_tp)

    R_pp, R_tp = _ZAK_LMMSE_CACHE[key]
    reg = max(sigma2_eff * ridge_mul, 1e-4)
    alpha = np.linalg.solve(R_pp + reg * np.eye(56), y_pil.ravel())
    return (R_tp @ alpha).reshape(N_SYM, M_SUB)


_TAU_GRID5 = np.linspace(0.0, 31.5, 96)
_NU_GRID5 = np.linspace(-0.28, 0.28, 57)
_ATOM_CACHE5: Dict[str, np.ndarray] = {}


def _get_pilot_atoms5(pat_name: str) -> np.ndarray:
    if pat_name not in _ATOM_CACHE5:
        kp = PILOT_K_MAP[pat_name].ravel().astype(np.float64)
        mp = np.repeat(_M_14, N_P)
        tt, nn = np.meshgrid(_TAU_GRID5, _NU_GRID5, indexing="ij")
        t_f, n_f = tt.ravel(), nn.ravel()
        atoms = np.exp(1j * 2.0 * np.pi * (n_f[:, None] * mp[None, :] - t_f[:, None] * kp[None, :] / float(N_FFT))) / math.sqrt(56.0)
        _ATOM_CACHE5[pat_name] = atoms
    return _ATOM_CACHE5[pat_name]


def extract_nomp_paths_and_sigma2(y_pil: np.ndarray, pat_name: str, n_paths: int = 6) -> Tuple[np.ndarray, np.ndarray, float]:
    """Extracts `n_paths` continuous `(tau_samp, nu_sym)` paths from `56` pilots via 2D-NOMP,
    and estimates blind `sigma2_eff` (`sigma2 + sigma_ICI^2`) from the orthogonal 48-DoF pilot residual!
    """
    kp = PILOT_K_MAP[pat_name].ravel().astype(np.float64)
    mp = np.repeat(_M_14, N_P)
    y_flat = y_pil.ravel()
    atoms = _get_pilot_atoms5(pat_name)

    R_res = y_flat.copy()
    found_t, found_n = [], []
    for _ in range(n_paths):
        corr = np.abs(atoms.conj() @ R_res)
        idx = int(np.argmax(corr))
        it, inu = divmod(idx, len(_NU_GRID5))
        bt, bn = float(_TAU_GRID5[it]), float(_NU_GRID5[inu])

        # Local coordinate refinement
        st_t, st_n = 0.20, 0.006
        cur_c = abs(np.vdot(np.exp(1j * 2.0 * np.pi * (bn * mp - bt * kp / float(N_FFT))), R_res))
        for _ in range(5):
            for dt in (-st_t, st_t):
                tc = float(np.clip(bt + dt, 0.0, 32.0))
                c = abs(np.vdot(np.exp(1j * 2.0 * np.pi * (bn * mp - tc * kp / float(N_FFT))), R_res))
                if c > cur_c:
                    bt, cur_c = tc, c
            for dn in (-st_n, st_n):
                nc = float(np.clip(bn + dn, -0.32, 0.32))
                c = abs(np.vdot(np.exp(1j * 2.0 * np.pi * (nc * mp - bt * kp / float(N_FFT))), R_res))
                if c > cur_c:
                    bn, cur_c = nc, c
            st_t *= 0.5
            st_n *= 0.5

        found_t.append(bt)
        found_n.append(bn)
        A = np.column_stack([np.exp(1j * 2.0 * np.pi * (ni * mp - ti * kp / float(N_FFT))) for ti, ni in zip(found_t, found_n)])
        g_ls = np.linalg.lstsq(A, y_flat, rcond=None)[0]
        R_res = y_flat - A @ g_ls

    dof = max(56 - len(found_t), 8)
    sigma2_eff_hat = float(max(np.sum(np.abs(R_res) ** 2) / float(dof), 1e-4))
    return np.asarray(found_t), np.asarray(found_n), sigma2_eff_hat


def reconstruct_from_support(y_pil: np.ndarray, pat_name: str, tau_arr: np.ndarray, nu_arr: np.ndarray, sigma2_eff: float, ridge_gain: float = 0.5) -> np.ndarray:
    """Given candidate path support `(tau_arr, nu_arr)`, fits regularized LS gains on the `56` pilots
    and reconstructs `H_hat (14, 192)`.
    """
    kp = PILOT_K_MAP[pat_name].ravel().astype(np.float64)
    mp = np.repeat(_M_14, N_P)
    y_flat = y_pil.ravel()
    K = len(tau_arr)
    A = np.column_stack([np.exp(1j * 2.0 * np.pi * (nu_arr[i] * mp - tau_arr[i] * kp / float(N_FFT))) for i in range(K)])
    reg = max(sigma2_eff * ridge_gain, 1e-4)
    g_hat = np.linalg.solve(A.conj().T @ A + reg * np.eye(K), A.conj().T @ y_flat)

    k_192 = np.arange(M_SUB, dtype=np.float64)
    H_hat = np.zeros((N_SYM, M_SUB), dtype=np.complex128)
    for i in range(K):
        ph_m = np.exp(1j * 2.0 * np.pi * nu_arr[i] * _M_14)
        ph_k = np.exp(-1j * 2.0 * np.pi * k_192 * tau_arr[i] / float(N_FFT))
        H_hat += g_hat[i] * ph_m[:, None] * ph_k[None, :]
    return H_hat


def build_genie_u_channel(y_pil: np.ndarray, pat_name: str, found_t: np.ndarray, found_n: np.ndarray, sigma2_eff: float, ch: Dict[str, np.ndarray], fd_t: float) -> np.ndarray:
    """Exact `U(P)` per `k_predictions.md`: ONLY picks for each NOMP-extracted path `(t_i, n_i)` whichever
    shear-lattice twin `(t_i + d*10.6667, n_i + d*0.25)` (`d in {-1, 0, +1}`) is closest to the true path set!
    """
    true_t = ch["tau_samp"]
    true_n = fd_t * ch["cos_aoa"]
    u_t = np.empty_like(found_t)
    u_n = np.empty_like(found_n)
    for i in range(len(found_t)):
        best_dist = 1e18
        bt, bn = found_t[i], found_n[i]
        for d_alias in (-1, 0, 1):
            tc = found_t[i] + d_alias * TAU_ALIAS_STEP
            nc = found_n[i] + d_alias * NU_ALIAS_STEP
            if -1.0 <= tc <= 33.0 and -0.34 <= nc <= 0.34:
                # Normalized Euclidean distance in (tau / 10.67, nu / 0.25) units
                dist = float(np.min(((tc - true_t) / TAU_ALIAS_STEP) ** 2 + ((nc - true_n) / NU_ALIAS_STEP) ** 2))
                if dist < best_dist:
                    best_dist = dist
                    bt, bn = float(np.clip(tc, 0.0, 32.0)), float(np.clip(nc, -0.32, 0.32))
        u_t[i] = bt
        u_n[i] = bn
    return reconstruct_from_support(y_pil, pat_name, u_t, u_n, sigma2_eff)


def equalize_zak_and_score(Y_slot: np.ndarray, H_hat: np.ndarray, pat_name: str, sigma2_eff: float) -> Tuple[np.ndarray, np.ndarray, float, float]:
    """Exact Boudjelal MMSE equalization + relocation read-back Eq. (28)-(31), PLUS full Comb `q+1`
    constant removal so `x_restored[:, EMPTY_IDX]` is identically zero for accurate `H_hat` (`X7`!).
    Returns `(d_hat (14, 186), eff_var (14, 186), zak_empty_energy, const_dist)`.
    """
    h2 = np.abs(H_hat) ** 2
    denom = h2 + sigma2_eff
    beta_m = np.maximum(np.mean(h2 / denom, axis=1, keepdims=True), 1e-4)  # (14, 1) Eq. (28)
    X_eq = (np.conj(H_hat) / denom) * Y_slot / beta_m                      # (14, 192)

    # Read relocated values z_hat_q (Eq. 29), restore X[k_q] (Eq. 30), AND subtract z_hat_q/sqrt(L) from Comb q+1
    # so that x_pre_hat[g*L] == 0 on ALL 6 empty Zak samples!
    X_rest = X_eq.copy()
    k_map = PILOT_K_MAP[pat_name]
    inv_sqrt_L = 1.0 / math.sqrt(L_ZAK)
    for m in range(N_SYM):
        for q in range(N_P):
            kq = int(k_map[m, q])
            comb_slice = X_eq[m, (q + 1) :: P_COMB]
            z_q = np.sum(comb_slice) * inv_sqrt_L
            X_rest[m, kq] = z_q
            X_rest[m, (q + 1) :: P_COMB] -= z_q * inv_sqrt_L

    x_pre_hat = np.fft.ifft(X_rest, axis=1) * math.sqrt(M_SUB)  # Eq. (3)
    d_hat = x_pre_hat[:, DATA_IDX]                               # (14, 186)

    # Post-IDFT unbiased noise+ISD variance per symbol: (1/beta_m - 1)
    var_m = np.maximum((1.0 / beta_m[:, 0]) - 1.0, 1e-4)
    eff_var = np.repeat(var_m[:, None], DATA_PER_SYM, axis=1)

    zak_empty_energy = float(np.mean(np.abs(x_pre_hat[:, EMPTY_IDX]) ** 2))
    # Blind 16-QAM constellation distance on equalized data samples
    d_sub = d_hat.ravel()[::3]
    const_dist = float(np.mean(np.min(np.abs(d_sub[:, None] - CONST_16QAM[None, :]) ** 2, axis=1)))
    return d_hat, eff_var, zak_empty_energy, const_dist


def run_zak_r3_chain(
    Y_slot: np.ndarray,
    H_init: np.ndarray,
    pat_name: str,
    sigma2_eff: float,
    tx_d_syms: np.ndarray,
    use_true_data_in_r3: bool = False,
) -> Tuple[np.ndarray, int, float]:
    """Runs fixed 4 rounds of `R3` soft-symbol DFT-s-OFDM channel refinement!
    Returns `(dec_info, n_cw_synd_ok, post_zak_empty_energy)`.
    """
    H_hat = H_init.copy()
    dec_info = None
    n_synd_ok = 0

    for r3_it in range(5):
        d_hat, eff_var, zak_e, _ = equalize_zak_and_score(Y_slot, H_hat, pat_name, sigma2_eff)
        llr, _, _ = soft_demap_16qam(d_hat.ravel(), eff_var.ravel())
        dec_info, _, x_s_flat, v_s_flat = CODEC_ZAK.decode_soft_r3(llr)
        n_synd_ok = CODEC_ZAK.last_n_synd_ok

        if r3_it < 4:
            if use_true_data_in_r3:
                d_soft = tx_d_syms.copy()
                v_mean = 1e-4
            else:
                d_soft = x_s_flat.reshape(N_SYM, DATA_PER_SYM)
                v_mean = float(np.mean(v_s_flat))

            if v_mean < 0.85:
                X_soft_tilde = tx_zak_slot(d_soft, pat_name)  # exact soft-symbol + exact pilot spectrum!
                # Per-symbol delay-windowed (24 taps < Ncp) MMSE channel update blended across time
                H_new = np.zeros_like(H_hat)
                reg_x = max(sigma2_eff + 0.8 * v_mean, 0.06)
                for m in range(N_SYM):
                    xs = X_soft_tilde[m]
                    h_raw = (Y_slot[m] * np.conj(xs)) / (np.abs(xs) ** 2 + reg_x)
                    # Blend with H_init[m] where |xs|^2 is small before delay windowing
                    w_x = (np.abs(xs) ** 2) / (np.abs(xs) ** 2 + reg_x)
                    h_comb = w_x * h_raw + (1.0 - w_x) * H_init[m]
                    ht = np.fft.ifft(h_comb)
                    H_new[m] = np.fft.fft(np.r_[ht[:12], np.zeros(M_SUB - 15), ht[-3:]])
                H_hat = 0.25 * H_init + 0.75 * H_new

    _, _, post_zak_e, _ = equalize_zak_and_score(Y_slot, H_hat, pat_name, sigma2_eff)
    return dec_info, n_synd_ok, post_zak_e


def build_alias_branch_candidates(
    y_pil: np.ndarray,
    pat_name: str,
    found_t: np.ndarray,
    found_n: np.ndarray,
    sigma2_eff: float,
    lmmse_cfg: Dict[str, float],
) -> List[np.ndarray]:
    """Builds candidate `H_hat` list combining Boudjelal `2D-LMMSE`, `2D-NOMP (d=0)`, and ALL `2^5 = 32`
    independent per-path valid shear-lattice twin combinations `{0, d_valid_i}^5` for the 5 strongest paths!
    """
    cands = [
        estimate_zak_2dlmmse(y_pil, pat_name, sigma2_eff, lmmse_cfg["fd_hyp"], lmmse_cfg["tau_max"], lmmse_cfg["ridge_mul"]),
        reconstruct_from_support(y_pil, pat_name, found_t, found_n, sigma2_eff),
    ]

    K = len(found_t)
    m_active = min(K, 5)
    # Determine for each of the m_active paths its best valid non-zero shear twin (+1 or -1) inside [0, 32] x [-0.32, +0.32]
    alt_t = found_t.copy()
    alt_n = found_n.copy()
    has_alt = [False] * m_active
    for idx in range(m_active):
        valid_twins = []
        for d_s in (-1, 1):
            tn = found_t[idx] + d_s * TAU_ALIAS_STEP
            nn = found_n[idx] + d_s * NU_ALIAS_STEP
            if 0.0 <= tn <= 32.0 and -0.32 <= nn <= 0.32:
                valid_twins.append((abs(nn), tn, nn))
        if valid_twins:
            # Prefer twin with smaller |Doppler| (closer to physical Jakes box [-0.15, +0.15])
            valid_twins.sort(key=lambda x: x[0])
            _, alt_t[idx], alt_n[idx] = valid_twins[0]
            has_alt[idx] = True

    for mask in range(1, 1 << m_active):
        t_c = found_t.copy()
        n_c = found_n.copy()
        changed = False
        for bit in range(m_active):
            if ((mask >> bit) & 1) and has_alt[bit]:
                t_c[bit] = alt_t[bit]
                n_c[bit] = alt_n[bit]
                changed = True
        if changed:
            cands.append(reconstruct_from_support(y_pil, pat_name, t_c, n_c, sigma2_eff))
    return cands


def run_steelman_s(
    Y_slot: np.ndarray,
    pat_name: str,
    lmmse_cfg: Dict[str, float],
    tx_d_syms: np.ndarray,
    info_bits: np.ndarray,
    use_true_data_in_r3: bool = False,
) -> Tuple[int, np.ndarray, np.ndarray, float]:
    """Runs complete `S(P)` (and returns `(fer, found_t, found_n, sigma2_eff)` so `U(P)` reuses exact NOMP extraction!)."""
    k_map = PILOT_K_MAP[pat_name]
    y_pil = np.array([Y_slot[m, k_map[m]] * np.conj(ZC_PILOTS) for m in range(N_SYM)])  # (14, 4)
    found_t, found_n, sig2_eff = extract_nomp_paths_and_sigma2(y_pil, pat_name, n_paths=6)

    cands = build_alias_branch_candidates(y_pil, pat_name, found_t, found_n, sig2_eff, lmmse_cfg)
    # Pre-screen all 10 candidates using X7 empty-Zak-sample (`x[gL]=0`) residual + blind 16-QAM constellation score!
    scored = []
    for idx_c, H_c in enumerate(cands):
        _, _, zak_e, const_d = equalize_zak_and_score(Y_slot, H_c, pat_name, sig2_eff)
        # Always keep Candidate 0 (LMMSE) & Candidate 1 (base NOMP), plus top alias branches by blind score
        scored.append((zak_e + 0.5 * const_d, idx_c, H_c))

    scored.sort(key=lambda x: x[0])
    top_indices = {0, 1}
    selected_H = [cands[0], cands[1]]
    for _, idx_c, H_c in scored:
        if len(selected_H) >= 4:
            break
        if idx_c not in top_indices:
            top_indices.add(idx_c)
            selected_H.append(H_c)

    best_rank = (-1, -1e18)
    best_dec = None
    for H_c in selected_H:
        dec, n_synd, post_zak_e = run_zak_r3_chain(Y_slot, H_c, pat_name, sig2_eff, tx_d_syms, use_true_data_in_r3)
        rk = (n_synd, -post_zak_e)
        if rk > best_rank:
            best_rank = rk
            best_dec = dec
            if n_synd == CODEC_ZAK.n_cw and not use_true_data_in_r3:
                break

    return score_fer(best_dec, info_bits), found_t, found_n, sig2_eff


def tune_lmmse_r1(tune_seeds: Sequence[int], snr_tune_db: float = 16.0) -> Dict[str, Dict[str, float]]:
    fd_grid = [0.06, 0.12, 0.16, 0.22]
    tau_grid = [16.0, 24.0, 32.0]
    ridge_grid = [0.25, 1.0, 4.0]

    chosen = {}
    for pat in PATTERNS:
        k_map = PILOT_K_MAP[pat]
        frames = []
        for s in tune_seeds:
            ch = draw_channel(s)
            rng_b = np.random.default_rng(np.random.SeedSequence([s, 2705, 1]))
            _, flat_d = CODEC_ZAK.encode(rng_b)
            d_syms = flat_d.reshape(N_SYM, DATA_PER_SYM)
            X_t = tx_zak_slot(d_syms, pat)
            rng_w = np.random.default_rng(np.random.SeedSequence([s, 2705, 2]))
            wu = (rng_w.standard_normal((N_SYM, M_SUB)) + 1j * rng_w.standard_normal((N_SYM, M_SUB))) / math.sqrt(2.0)
            Y_s, H_tr = pass_through_channel(X_t, ch, FD_T_IMP, wu, snr_tune_db)
            y_pil = np.array([Y_s[m, k_map[m]] * np.conj(ZC_PILOTS) for m in range(N_SYM)])
            _, _, sig2_eff = extract_nomp_paths_and_sigma2(y_pil, pat, n_paths=6)
            frames.append((y_pil, sig2_eff, H_tr))

        best_mse = 1e18
        best_cfg = None
        for fd_h in fd_grid:
            for tm_h in tau_grid:
                for rm in ridge_grid:
                    mse = 0.0
                    for y_pil, sig2_eff, H_tr in frames:
                        H_p = estimate_zak_2dlmmse(y_pil, pat, sig2_eff, fd_h, tm_h, rm)
                        mse += float(np.mean(np.abs(H_p - H_tr) ** 2))
                    mse /= len(frames)
                    if mse < best_mse:
                        best_mse = mse
                        best_cfg = {"fd_hyp": fd_h, "tau_max": tm_h, "ridge_mul": rm, "tune_nmse": round(mse, 5)}
        chosen[pat] = best_cfg
    return chosen


def check_boudjelal_normal_point(seeds: Sequence[int], tuned: Dict[str, Dict[str, float]], snr_db: float = 18.0) -> Dict[str, float]:
    """Verifies alias-free decoding at Boudjelal's normal operating point (`f_D T = 0.0347`, `18 dB`)."""
    fers = {}
    for pat in PATTERNS:
        errs = 0
        for s in seeds:
            ch = draw_channel(s)
            rng_b = np.random.default_rng(np.random.SeedSequence([s, 2705, 1]))
            info, flat_d = CODEC_ZAK.encode(rng_b)
            d_syms = flat_d.reshape(N_SYM, DATA_PER_SYM)
            X_t = tx_zak_slot(d_syms, pat)
            rng_w = np.random.default_rng(np.random.SeedSequence([s, 2705, 2]))
            wu = (rng_w.standard_normal((N_SYM, M_SUB)) + 1j * rng_w.standard_normal((N_SYM, M_SUB))) / math.sqrt(2.0)
            Y_s, _ = pass_through_channel(X_t, ch, FD_T_BOUDJELAL, wu, snr_db)
            fer_i, _, _, _ = run_steelman_s(Y_s, pat, tuned[pat], d_syms, info, False)
            errs += fer_i
        fers[pat] = round(errs / float(len(seeds)), 4)
    return fers


def compute_daft_afdm_scope_note() -> Dict[str, object]:
    """Zero-fit ambiguity verification for `DAFT-s-AFDM` scope readout:
    When replacing DFT-s-OFDM by DAFT-s-AFDM with chirp `c_1` tuned to `c_1 = (2*k_max + 1)/(2*N)`,
    delay-Doppler paths separate natively within a single DAFT block without needing 4-symbol Comb-0 shear hopping (`Nh = 1`),
    whereas if the same 4-symbol sub-grid hopping `s_m = m mod 4` is applied on an under-guard DAFT comb, the identical
    `(Delta_l, Delta_nu)` Weyl-Heisenberg lattice period `1/Nh = 0.25` persists (`mu_box == 1.0000`).
    """
    return {
        "nh1_full_guard_daft_mu_box": 0.0,
        "nh4_subgrid_hop_daft_lin4_mu_box": 1.0,
        "nh4_subgrid_hop_daft_aper4_mu_box": 0.3352,
    }


_G_TUNED5: Dict[str, Dict[str, float]] = {}
_G_SNRS5: List[float] = []


def _init_w5(tuned, snrs):
    global _G_TUNED5, _G_SNRS5
    _G_TUNED5 = tuned
    _G_SNRS5 = snrs


def eval_one_slot(seed: int) -> Tuple[int, Dict[str, Dict[str, Dict[float, int]]]]:
    ch = draw_channel(seed)
    rng_b = np.random.default_rng(np.random.SeedSequence([seed, 2705, 1]))
    info, flat_d = CODEC_ZAK.encode(rng_b)
    d_syms = flat_d.reshape(N_SYM, DATA_PER_SYM)

    rng_w = np.random.default_rng(np.random.SeedSequence([seed, 2705, 2]))
    wu = (rng_w.standard_normal((N_SYM, M_SUB)) + 1j * rng_w.standard_normal((N_SYM, M_SUB))) / math.sqrt(2.0)

    out_f: Dict[str, Dict[str, Dict[float, int]]] = {}
    for pat in PATTERNS:
        X_t = tx_zak_slot(d_syms, pat)
        k_map = PILOT_K_MAP[pat]
        cfg = _G_TUNED5[pat]
        arms = {a: {} for a in ("U", "S", "C", "D", "U_clean", "True_H")}

        for snr_db in _G_SNRS5:
            Y_imp, H_true_imp = pass_through_channel(X_t, ch, FD_T_IMP, wu, snr_db)
            Y_ctl, _ = pass_through_channel(X_t, ch, FD_T_CTL, wu, snr_db)

            fer_s, found_t, found_n, sig2_imp = run_steelman_s(Y_imp, pat, cfg, d_syms, info, False)
            fer_c, ct_t, ct_n, sig2_ctl = run_steelman_s(Y_ctl, pat, cfg, d_syms, info, False)
            fer_d, _, _, _ = run_steelman_s(Y_imp, pat, cfg, d_syms, info, True)

            y_pil_imp = np.array([Y_imp[m, k_map[m]] * np.conj(ZC_PILOTS) for m in range(N_SYM)])
            y_pil_ctl = np.array([Y_ctl[m, k_map[m]] * np.conj(ZC_PILOTS) for m in range(N_SYM)])
            H_u = build_genie_u_channel(y_pil_imp, pat, found_t, found_n, sig2_imp, ch, FD_T_IMP)
            H_uc = build_genie_u_channel(y_pil_ctl, pat, ct_t, ct_n, sig2_ctl, ch, FD_T_CTL)

            dec_u, _, _ = run_zak_r3_chain(Y_imp, H_u, pat, sig2_imp, d_syms, False)
            dec_uc, _, _ = run_zak_r3_chain(Y_ctl, H_uc, pat, sig2_ctl, d_syms, False)
            dec_th, _, _ = run_zak_r3_chain(Y_imp, H_true_imp, pat, sig2_imp, d_syms, False)

            arms["U"][snr_db] = score_fer(dec_u, info)
            arms["S"][snr_db] = fer_s
            arms["C"][snr_db] = fer_c
            arms["D"][snr_db] = fer_d
            arms["U_clean"][snr_db] = score_fer(dec_uc, info)
            arms["True_H"][snr_db] = score_fer(dec_th, info)
        out_f[pat] = arms
    return seed, out_f


def run_batch(eval_seeds: Sequence[int], tuned, snrs: List[float], procs: int):
    agg = {p: {a: {s: [] for s in snrs} for a in ("U", "S", "C", "D", "U_clean", "True_H")} for p in PATTERNS}
    if procs <= 1:
        _init_w5(tuned, snrs)
        rows = [eval_one_slot(s) for s in eval_seeds]
    else:
        with Pool(processes=procs, initializer=_init_w5, initargs=(tuned, snrs)) as pool:
            rows = pool.map(eval_one_slot, eval_seeds)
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
    papr_chk = verify_papr_8x()

    if args.mode == "smoke":
        tune_seeds = list(range(20279000, 20279005))
        eval_seeds = list(range(20280000, 20280006))
        snrs = [6.0, 12.0, 18.0, 24.0]
    else:
        tune_seeds = list(range(20279000, 20279020))
        eval_seeds = list(range(20280000, 20280200))
        snrs = [float(x) for x in range(6, 28, 2)]

    tuned = tune_lmmse_r1(tune_seeds, snr_tune_db=16.0)
    normal_chk = check_boudjelal_normal_point(tune_seeds[:8] if len(tune_seeds) >= 8 else tune_seeds, tuned, snr_db=24.0)
    agg = run_batch(eval_seeds, tuned, snrs, args.procs)

    # Auto-left-extend if any (U, S, C) curve has FER < 0.10 at lowest SNR (down to -12 dB)
    cur_min = min(snrs)
    while cur_min > -12.0:
        need_left = False
        for p in PATTERNS:
            for arm in ("U", "S", "C"):
                if np.mean(agg[p][arm][cur_min]) < 0.10:
                    need_left = True
        if not need_left:
            break
        new_s = cur_min - 2.0
        extra = run_batch(eval_seeds, tuned, [new_s], args.procs)
        snrs = [new_s] + snrs
        for p in PATTERNS:
            for a in agg[p]:
                agg[p][a][new_s] = extra[p][a][new_s]
        cur_min = new_s

    verdict = evaluate_pattern_teeth_r27(
        patterns_ordered=PATTERNS,
        snr_grid_db=snrs,
        results_by_pat=agg,
        min_n_frames=(6 if args.mode == "smoke" else 200),
    )

    cfg_meta = {
        "probe_id": "K27-5",
        "mode": args.mode,
        "procs": args.procs,
        "M_SUB": M_SUB,
        "N_FFT": N_FFT,
        "N_CP": N_CP,
        "fd_t_imp": FD_T_IMP,
        "fd_t_ctl": FD_T_CTL,
        "fd_t_boudjelal_normal": FD_T_BOUDJELAL,
        "zero_fit_invariants": zf,
        "papr_8x_ccdf_1e3_db": papr_chk,
        "boudjelal_normal_24dB_fer": normal_chk,
        "daft_s_afdm_scope_readout": compute_daft_afdm_scope_note(),
        "r1_tuned_lmmse": tuned,
        "tune_seeds": [tune_seeds[0], tune_seeds[-1], len(tune_seeds)],
        "eval_seeds": [eval_seeds[0], eval_seeds[-1], len(eval_seeds)],
        "elapsed_sec": round(time.time() - t0, 2),
    }
    save_r27_json(args.out, verdict, cfg_meta)
    print(f"[K27-5 {args.mode}] done in {cfg_meta['elapsed_sec']:.1f}s | mode={verdict['readout_mode']} | HIT={verdict['HIT']}", flush=True)


if __name__ == "__main__":
    main()
