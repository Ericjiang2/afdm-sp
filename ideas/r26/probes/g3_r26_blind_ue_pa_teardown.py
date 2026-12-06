#!/usr/bin/env python3
"""
Round 26 Category B Probe G3 v2 (runner g): Prior Removal — BS Does Not Know UE PA Nonlinearity Curve.

Strictly implements `ideas/r26/criterion.md` v2 §3 & §4 (G3):
  - Primary Condition (`v2` L55 & L106): **OFDM, IBO = 2.0 dB** (`64-QAM`, `R = 1/2` LDPC, `N = 256, Nr = 2`);
    Scope Readouts: **OFDM IBO = 0.0 dB** and **AFDM IBO = 2.0 / 0.0 dB**.
  - Pilot anti-aliasing fix (`runs-g.md` L984): OFDM uses `8` equispaced guarded frequency clusters
    spaced by `32` subcarriers (`N / 32 = 8 > l_max = 4` -> zero delay aliasing, `32/256 = 12.5%`
    identical pilot overhead to AFDM!).
  - Exact Received Useful-Signal-Power SNR Alignment (`criterion.md` v2 L107):
    Under Bussgang `g_PA(s) = kappa * s + d_PA(s)`, useful linear received power is `|kappa|^2`;
    thermal noise variance is set to `sigma_w2 = |kappa|^2 * 10^(-snr_db / 10)` for each IBO arm so
    `P`, `S`, and `C` (`IBO = 12 dB`) have strictly identical received useful-signal SNR!
  - Arms (`criterion.md` v2 L107):
      * `P` (Given-Prior Receiver): `d2` Steelman given exact UE PA curve (R1 pilot power fraction,
        25-pt 2D Gauss-Hermite posterior expectation & variance, Tellado pilot+data distortion
        cancellation, MMV-OMP channel re-estimation, `5 >= 4` rounds of R3 LDPC soft feedback).
      * `S` (Prior-Free Steelman): Exact same receiver starting from linear (`g_hat(s) = s` at Round 0),
        estimating the UE PA curve inside R3 via R1-selected 7th-order odd polynomial (`poly7` with
        Gauss-Hermite expected regressors and R1-tuned ridge) OR parametric Rapp `(A_sat, am_pm)` fit,
        feeding the estimated curve into the exact same 25-pt 2D Gauss-Hermite engine.
      * `C` (Control Line, `v2` L107): `IBO = 12.0 dB` (near-linear PA) running the exact same `S`
        (plus `C_P` sanity check).
      * `D` (Diagnostic): `S` (blind PA estimation from linear start) given true data symbols in R3.
  - Locked Hit Thresholds (`criterion.md` v2 L108, both required on primary OFDM IBO = 2.0 dB):
      1) `SNR@0.1(S) - SNR@0.1(P) >= 2.0 dB` (or `>= 5.0x` floor ratio)
      2) `SNR@0.1(S) - SNR@0.1(C) >= 2.0 dB` (or `>= 5.0x` floor ratio)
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
from typing import Any, Callable, Dict, List, Tuple

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import cat_b_testbench as tb  # noqa: E402
import e1_ldpc  # noqa: E402


_GH_X, _GH_W = np.polynomial.hermite.hermgauss(5)
_GH_WN = _GH_W / math.sqrt(math.pi)
_G1, _G2 = np.meshgrid(_GH_X * math.sqrt(2.0), _GH_X * math.sqrt(2.0), indexing="ij")
_GH_DZ = (_G1 + 1j * _G2).ravel()
_GH_WT = (_GH_WN[:, None] * _GH_WN[None, :]).ravel()


def calibrate_rapp_pa(ibo_db: float, p_smooth: float = 2.0, am_pm_rad: float = 0.30) -> Dict[str, Any]:
    A_sat = 10.0 ** (ibo_db / 20.0)
    rng = np.random.default_rng(20261205)
    z = (rng.standard_normal(200000) + 1j * rng.standard_normal(200000)) / math.sqrt(2.0)

    def _raw(s):
        r = np.abs(s)
        am = r / ((1.0 + (r / A_sat) ** (2.0 * p_smooth)) ** (0.5 / p_smooth))
        pm = am_pm_rad * ((r / A_sat) ** 2) / (1.0 + (r / A_sat) ** 2)
        ph = np.where(r > 1e-15, s / np.maximum(r, 1e-15), 1.0 + 0.0j)
        return am * ph * np.exp(1j * pm)

    gz = _raw(z)
    scale_out = 1.0 / math.sqrt(float(np.mean(np.abs(gz) ** 2)))
    g_norm = gz * scale_out
    kappa = complex(np.mean(np.conj(z) * g_norm))
    sigma_d2 = float(np.mean(np.abs(g_norm - kappa * z) ** 2))
    sdr_db = 10.0 * math.log10((abs(kappa) ** 2) / max(sigma_d2, 1e-15))
    return dict(
        ibo_db=ibo_db,
        A_sat=A_sat,
        p_smooth=p_smooth,
        am_pm_rad=am_pm_rad,
        scale_out=scale_out,
        kappa=kappa,
        kappa2=float(abs(kappa) ** 2),
        sigma_d2=sigma_d2,
        sdr_db=sdr_db,
    )


def eval_rapp_pa(s: np.ndarray, pa_cfg: Dict[str, Any]) -> np.ndarray:
    r = np.abs(s)
    A_sat = pa_cfg["A_sat"]
    p = pa_cfg["p_smooth"]
    ampm = pa_cfg["am_pm_rad"]
    am = r / ((1.0 + (r / A_sat) ** (2.0 * p)) ** (0.5 / p))
    pm = ampm * ((r / A_sat) ** 2) / (1.0 + (r / A_sat) ** 2)
    ph = np.where(r > 1e-15, s / np.maximum(r, 1e-15), 1.0 + 0.0j)
    return pa_cfg["scale_out"] * am * ph * np.exp(1j * pm)


def gh_expected_curve(
    curve_fn: Callable[[np.ndarray], np.ndarray], s_hat: np.ndarray, v_td: float, kappa_lin: complex, sigma_d2_floor: float
) -> Tuple[np.ndarray, float]:
    if v_td <= 1e-7:
        return curve_fn(s_hat), max(0.01 * sigma_d2_floor, 1e-6)
    pts = s_hat[:, None] + math.sqrt(0.5 * v_td) * _GH_DZ[None, :]
    vals = curve_fn(pts)
    g_mean = vals @ _GH_WT
    g_var = np.maximum((np.abs(vals) ** 2) @ _GH_WT - np.abs(g_mean) ** 2, 0.0)
    var_nl_res = max(float(np.mean(g_var)) - (abs(kappa_lin) ** 2) * v_td, 0.015 * sigma_d2_floor, 1e-5)
    return g_mean, var_nl_res


def fit_blind_poly7_gh(
    Y_td: np.ndarray, H_list: List[np.ndarray], s_hat: np.ndarray, v_td: float, ridge_nl: float = 1e-2
) -> Tuple[Callable[[np.ndarray], np.ndarray], complex, float]:
    if v_td <= 1e-7:
        pts = s_hat[:, None]
        wts = np.array([1.0], dtype=np.float64)
    else:
        pts = s_hat[:, None] + math.sqrt(0.5 * v_td) * _GH_DZ[None, :]
        wts = _GH_WT

    r_cl = np.minimum(np.abs(pts), 2.8)
    r2 = r_cl ** 2
    B_exp = np.column_stack([pts @ wts, (pts * r2) @ wts, (pts * (r2 ** 2)) @ wts, (pts * (r2 ** 3)) @ wts])
    Phi = np.vstack([Hm @ B_exp for Hm in H_list])
    y_vec = Y_td.ravel()
    reg_mat = np.diag([1e-5, ridge_nl, ridge_nl * 2.0, ridge_nl * 4.0])
    c_vec = np.linalg.solve(Phi.conj().T @ Phi + reg_mat, Phi.conj().T @ y_vec)

    def _poly7_fn(z: np.ndarray) -> np.ndarray:
        rz2 = np.minimum(np.abs(z), 2.8) ** 2
        return z * (c_vec[0] + c_vec[1] * rz2 + c_vec[2] * (rz2 ** 2) + c_vec[3] * (rz2 ** 3))

    z_std = _GH_DZ / math.sqrt(2.0)
    gz = _poly7_fn(z_std)
    kappa_hat = complex(np.sum(_GH_WT * np.conj(z_std) * gz))
    sig_d2_hat = max(float(np.sum(_GH_WT * (np.abs(gz - kappa_hat * z_std) ** 2))), 1e-4)
    return _poly7_fn, kappa_hat, sig_d2_hat


_RAPP_CAND_ASAT = np.array([0.85, 1.05, 1.28, 1.60, 2.20, 4.50], dtype=np.float64)
_RAPP_CAND_AMPM = np.array([0.0, 0.18, 0.30, 0.42], dtype=np.float64)


def fit_blind_rapp_parametric_gh(
    Y_td: np.ndarray, H_list: List[np.ndarray], s_hat: np.ndarray, v_td: float
) -> Tuple[Callable[[np.ndarray], np.ndarray], complex, float]:
    pts = (s_hat[:, None] + math.sqrt(0.5 * v_td) * _GH_DZ[None, :]) if v_td > 1e-7 else s_hat[:, None]
    wts = _GH_WT if v_td > 1e-7 else np.array([1.0], dtype=np.float64)
    r_pts = np.abs(pts)
    ph_pts = np.where(r_pts > 1e-15, pts / np.maximum(r_pts, 1e-15), 1.0 + 0.0j)
    y_vec = Y_td.ravel()

    def _eval_pair(asat: float, ampm: float):
        ratio2 = (r_pts / asat) ** 2
        am = r_pts / ((1.0 + ratio2 ** 2) ** 0.25)
        pm = ampm * ratio2 / (1.0 + ratio2)
        g_raw_exp = (am * ph_pts * np.exp(1j * pm)) @ wts
        u_pred = np.concatenate([Hm @ g_raw_exp for Hm in H_list])
        nrm2 = max(float(np.vdot(u_pred, u_pred).real), 1e-12)
        alpha = complex(np.vdot(u_pred, y_vec)) / nrm2
        res2 = float(np.sum(np.abs(y_vec - alpha * u_pred) ** 2))
        return res2, alpha

    best_res = float("inf")
    best_asat = 4.50
    best_ampm = 0.0
    best_alpha = 1.0 + 0.0j
    for asat in _RAPP_CAND_ASAT:
        for ampm in _RAPP_CAND_AMPM:
            r2, alp = _eval_pair(float(asat), float(ampm))
            if r2 < best_res:
                best_res, best_asat, best_ampm, best_alpha = r2, float(asat), float(ampm), alp

    for d_a in (-0.12, 0.0, 0.12):
        for d_p in (-0.06, 0.0, 0.06):
            ca = max(0.65, best_asat + d_a)
            cp = max(-0.2, best_ampm + d_p)
            r2, alp = _eval_pair(ca, cp)
            if r2 < best_res:
                best_res, best_asat, best_ampm, best_alpha = r2, ca, cp, alp

    def _rapp_fn(z: np.ndarray) -> np.ndarray:
        rz = np.abs(z)
        rat2 = (rz / best_asat) ** 2
        am = rz / ((1.0 + rat2 ** 2) ** 0.25)
        pm = best_ampm * rat2 / (1.0 + rat2)
        ph = np.where(rz > 1e-15, z / np.maximum(rz, 1e-15), 1.0 + 0.0j)
        return best_alpha * am * ph * np.exp(1j * pm)

    z_std = _GH_DZ / math.sqrt(2.0)
    gz = _rapp_fn(z_std)
    kappa_hat = complex(np.sum(_GH_WT * np.conj(z_std) * gz))
    sig_d2_hat = max(float(np.sum(_GH_WT * (np.abs(gz - kappa_hat * z_std) ** 2))), 1e-4)
    return _rapp_fn, kappa_hat, sig_d2_hat


def get_pilot_layout(N: int = 256, waveform: str = "OFDM", eta_p: float = 0.22):
    """
    12.5% pilot overhead (`32 / 256` bins, `224` 64-QAM data symbols = `1344` bits).
    - AFDM: `pil_win = [0..31]` with impulse at bin `6` (`[2..9]` clean guard).
    - OFDM: `8` equispaced frequency clusters of width `4` (`c * 32 .. c * 32 + 3` for `c = 0..7`,
      total `32` bins): frequency spacing `32` gives delay Nyquist `N / 32 = 8 > l_max = 4` (ZERO
      delay aliasing! Fixes the `c * 64` delay-4 aliasing noted in `runs-g.md` L984!).
    """
    e_pil = eta_p * N
    data_scale = math.sqrt((1.0 - eta_p) * N / 224.0)
    if waveform == "AFDM":
        pil_win = np.arange(32, dtype=np.int64)
        data_idx = np.arange(32, N, dtype=np.int64)
        x_pil = np.zeros(N, dtype=np.complex128)
        x_pil[6] = math.sqrt(e_pil)
        return pil_win, data_idx, x_pil, data_scale

    # OFDM: 8 clusters spaced by 32 subcarriers, each of width 4 (guard [0, 3], pilot at [1, 2] with Chu phases!)
    clusters = [np.arange(c * 32, c * 32 + 4, dtype=np.int64) for c in range(8)]
    pil_win = np.concatenate(clusters)
    mask = np.ones(N, dtype=bool)
    mask[pil_win] = False
    data_idx = np.nonzero(mask)[0]
    x_pil = np.zeros(N, dtype=np.complex128)
    for c_i, cl in enumerate(clusters):
        ph_c = cmath_exp(math.pi * 3.0 * (c_i ** 2) / 8.0)  # low-PAPR Chu phase across the 8 clusters!
        x_pil[cl[1]] = ph_c
        x_pil[cl[2]] = 1j * ph_c
    x_pil *= math.sqrt(e_pil / float(np.sum(np.abs(x_pil) ** 2)))
    return pil_win, data_idx, x_pil, data_scale


def cmath_exp(th: float) -> complex:
    return complex(math.cos(th), math.sin(th))


def build_dd_atoms(N: int = 256, l_max: int = 4, nu_max: float = 1.7, n_nu: int = 57):
    n = np.arange(N, dtype=np.float64)
    atoms = []
    for d in range(l_max + 1):
        cols = (np.arange(N) - d) % N
        for nu in np.linspace(-nu_max, nu_max, n_nu):
            atoms.append((cols, np.exp(1j * 2.0 * np.pi * nu * n / float(N))))
    return atoms


def mmv_omp_channel(Y_td: np.ndarray, s_ref: np.ndarray, atoms, N: int, n_paths: int = 4, ridge: float = 1e-3):
    Nr = Y_td.shape[0]
    Phi = np.empty((N, len(atoms)), dtype=np.complex128)
    for idx, (cols, ph) in enumerate(atoms):
        Phi[:, idx] = s_ref[cols] * ph
    cn = np.sqrt(np.sum(np.abs(Phi) ** 2, axis=0) + 1e-12)
    Phi_u = Phi / cn[None, :]
    R = Y_td.T.copy()
    sel = []
    for _ in range(n_paths):
        scores = np.sum(np.abs(Phi_u.conj().T @ R) ** 2, axis=1)
        for so in sel:
            scores[so] = -1.0
        sel.append(int(np.argmax(scores)))
        As = Phi[:, sel]
        G = np.linalg.solve(As.conj().T @ As + ridge * np.eye(len(sel)), As.conj().T @ Y_td.T)
        R = Y_td.T - As @ G
    H_list = []
    for nr in range(Nr):
        Hm = np.zeros((N, N), dtype=np.complex128)
        for k_i, a_i in enumerate(sel):
            cols, ph = atoms[a_i]
            Hm[np.arange(N), cols] += G[k_i, nr] * ph
        H_list.append(Hm)
    return H_list


def run_pa_receiver_r3(
    Y_td: np.ndarray,
    U_mat: np.ndarray,
    data_idx: np.ndarray,
    x_pil: np.ndarray,
    data_scale: float,
    code: Dict[str, Any],
    atoms,
    true_pa_cfg: Dict[str, Any] | None,
    blind_mode: str,
    ridge_nl: float,
    sigma_w2: float,
    true_data_syms: np.ndarray | None = None,
    n_r3: int = 5,
) -> Tuple[np.ndarray, float]:
    Nr, N = Y_td.shape
    n_data = len(data_idx)
    s_pil = U_mat.conj().T @ x_pil
    U_H_d = U_mat.conj().T[:, data_idx] * data_scale

    x_soft = np.zeros(n_data, dtype=np.complex128)
    v_soft = np.ones(n_data, dtype=np.float64)
    d_hat_td = np.zeros(N, dtype=np.complex128)

    if true_pa_cfg is not None:
        kappa_cur = true_pa_cfg["kappa"]
        var_nl_td = true_pa_cfg["sigma_d2"]
    else:
        kappa_cur = 1.0 + 0.0j
        var_nl_td = 0.06

    dec_last = None
    for r_it in range(n_r3):
        xf = x_pil.copy()
        xf[data_idx] = x_soft * data_scale
        s_ref = U_mat.conj().T @ xf

        if r_it == 0:
            H_eff = mmv_omp_channel(Y_td, s_ref, atoms, N, n_paths=4)
            if true_pa_cfg is not None:
                H_unscaled = [Hm / true_pa_cfg["kappa"] for Hm in H_eff]
                kappa_cur = true_pa_cfg["kappa"]
            else:
                H_unscaled = H_eff
                kappa_cur = 1.0 + 0.0j
        else:
            Y_clean_est = Y_td - np.stack([H_unscaled[nr] @ d_hat_td for nr in range(Nr)], axis=0)
            H_unscaled = mmv_omp_channel(Y_clean_est, kappa_cur * s_ref, atoms, N, n_paths=4)

        Y_res = Y_td - np.stack([H_unscaled[nr] @ d_hat_td for nr in range(Nr)], axis=0)
        ch_power = float(np.mean([np.sum(np.abs(Hm) ** 2) / N for Hm in H_unscaled]))
        ch_mse_floor = (0.06 if r_it == 0 else 0.015) * (sigma_w2 + ch_power * var_nl_td)
        sigma_eff2 = sigma_w2 + ch_power * var_nl_td + ch_mse_floor

        A = np.vstack([kappa_cur * (H_unscaled[nr] @ U_H_d) for nr in range(Nr)])
        y_sub = (Y_res - np.stack([kappa_cur * (H_unscaled[nr] @ s_pil) for nr in range(Nr)], axis=0)).ravel()
        vp = max(float(np.mean(v_soft)), 0.03) if r_it > 0 else 1.0
        Cov = np.linalg.inv((A.conj().T @ A) / sigma_eff2 + (1.0 / vp) * np.eye(n_data, dtype=np.complex128))
        x_post = Cov @ ((A.conj().T @ y_sub) / sigma_eff2 + x_soft / vp)
        v_p = np.real(np.diag(Cov))
        inv_ve = np.maximum(1.0 / np.maximum(v_p, 1e-9) - 1.0 / vp, 1e-4)
        ve = 1.0 / inv_ve
        me = ve * (x_post / np.maximum(v_p, 1e-9) - x_soft / vp)

        llr = tb.qam_demap_llr(me, ve, mod_order=64)
        dec_last = e1_ldpc.decode_soft_messages(code, llr, maxiter=40)
        if dec_last["decode_ok"]:
            return e1_ldpc.extract_info(code, dec_last["decoded"]), 0.0

        if true_data_syms is not None:
            x_soft = true_data_syms.copy()
            v_soft = np.full(n_data, 1e-5, dtype=np.float64)
        else:
            x_soft, v_soft = tb.qam_soft_moments(dec_last["raw_app"], mod_order=64)

        xf_next = x_pil.copy()
        xf_next[data_idx] = x_soft * data_scale
        s_hat = U_mat.conj().T @ xf_next
        v_td = float(np.mean(v_soft)) * (data_scale ** 2) * (224.0 / N)

        if true_pa_cfg is not None:
            g_exp, var_nl_td = gh_expected_curve(
                lambda z: eval_rapp_pa(z, true_pa_cfg), s_hat, v_td, true_pa_cfg["kappa"], true_pa_cfg["sigma_d2"]
            )
            d_hat_td = g_exp - true_pa_cfg["kappa"] * s_hat
        else:
            if blind_mode == "rapp":
                fn_hat, kap_hat, sig_d2_hat = fit_blind_rapp_parametric_gh(Y_td, H_unscaled, s_hat, v_td)
            else:
                fn_hat, kap_hat, sig_d2_hat = fit_blind_poly7_gh(Y_td, H_unscaled, s_hat, v_td, ridge_nl=ridge_nl)
            g_exp, var_nl_td = gh_expected_curve(fn_hat, s_hat, v_td, kap_hat, sig_d2_hat)
            kappa_cur = kap_hat
            d_hat_td = g_exp - kap_hat * s_hat

    return e1_ldpc.extract_info(code, dec_last["decoded"]), 0.5


_G3_CTX: Dict[str, Any] = {}


def _init_g3(ctx: Dict[str, Any]):
    global _G3_CTX
    _G3_CTX = ctx


def eval_g3_frame(args: Tuple[int, float, float, float, str, float, str]) -> Dict[str, Any]:
    seed, ibo_db, snr_db, eta_p, blind_mode, ridge_nl, wf = args
    ctx = _G3_CTX
    N, Nr = ctx["N"], ctx["Nr"]
    code = ctx["code"]
    atoms = ctx["atoms"]
    pa_cfg = ctx["pa_cfgs"][ibo_db]
    pa_cfg_c = ctx["pa_cfgs"][12.0]
    U_mat = ctx["U_ofdm"] if wf == "OFDM" else ctx["U_afdm"]
    _, data_idx, x_pil, data_scale = get_pilot_layout(N, wf, eta_p)

    rng = np.random.default_rng(seed)
    ib = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
    cb = e1_ldpc.encode(code, ib)
    syms = tb.qam_map(cb, mod_order=64)

    xf = x_pil.copy()
    xf[data_idx] = syms * data_scale
    s_td = U_mat.conj().T @ xf
    s_pa = eval_rapp_pa(s_td, pa_cfg)
    s_pa_c = eval_rapp_pa(s_td, pa_cfg_c)

    P_paths = 4
    delays = np.array([0, 1, 2, 4], dtype=np.int64)
    dopps = rng.uniform(-1.6, 1.6, size=P_paths)
    H_list = []
    n_idx = np.arange(N)
    for _nr in range(Nr):
        gains = (rng.standard_normal(P_paths) + 1j * rng.standard_normal(P_paths)) / math.sqrt(2.0 * P_paths)
        Hm = np.zeros((N, N), dtype=np.complex128)
        for p in range(P_paths):
            cols = (n_idx - int(delays[p])) % N
            Hm[n_idx, cols] += gains[p] * np.exp(1j * 2.0 * np.pi * dopps[p] * n_idx / float(N))
        H_list.append(Hm)

    # Exact useful-signal-power SNR alignment (`criterion.md` v2 L107):
    # Useful linear power is `|kappa|^2`; scale paired standard normal noise `Z_w` so `|kappa|^2 / sigma_w2 == 10^(snr_db/10)`!
    Z_w = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) / math.sqrt(2.0)
    sigma_w2_pa = pa_cfg["kappa2"] * (10.0 ** (-snr_db / 10.0))
    sigma_w2_c = pa_cfg_c["kappa2"] * (10.0 ** (-snr_db / 10.0))

    Y_pa = np.stack([H_list[nr] @ s_pa for nr in range(Nr)], axis=0) + math.sqrt(sigma_w2_pa) * Z_w
    Y_c = np.stack([H_list[nr] @ s_pa_c for nr in range(Nr)], axis=0) + math.sqrt(sigma_w2_c) * Z_w

    ih_P, _ = run_pa_receiver_r3(Y_pa, U_mat, data_idx, x_pil, data_scale, code, atoms, pa_cfg, blind_mode, ridge_nl, sigma_w2_pa)
    ih_S, _ = run_pa_receiver_r3(Y_pa, U_mat, data_idx, x_pil, data_scale, code, atoms, None, blind_mode, ridge_nl, sigma_w2_pa)
    ih_D, _ = run_pa_receiver_r3(Y_pa, U_mat, data_idx, x_pil, data_scale, code, atoms, None, blind_mode, ridge_nl, sigma_w2_pa, true_data_syms=syms)
    ih_CP, _ = run_pa_receiver_r3(Y_c, U_mat, data_idx, x_pil, data_scale, code, atoms, pa_cfg_c, blind_mode, ridge_nl, sigma_w2_c)
    ih_C, _ = run_pa_receiver_r3(Y_c, U_mat, data_idx, x_pil, data_scale, code, atoms, None, blind_mode, ridge_nl, sigma_w2_c)

    ber_s = float(np.mean(ih_S != ib))
    return dict(
        P=int(not np.array_equal(ih_P, ib)),
        S=int(not np.array_equal(ih_S, ib)),
        D=int(not np.array_equal(ih_D, ib)),
        C=int(not np.array_equal(ih_C, ib)),
        C_P=int(not np.array_equal(ih_CP, ib)),
        ber_S=ber_s,
    )


def eval_regime(
    pool, snr_grid: List[float], ibo: float, wf: str, n_frames: int, n_dev: int, seed_base: int
) -> Dict[str, Any]:
    dev_snr = 12.0 if ibo == 2.0 else 14.5
    r1_ridge = tb.r1_tune_1d_with_expansion(
        eval_loss_fn=lambda rg: float(np.mean([
            r["S"] + 0.1 * r["ber_S"] for r in pool.map(
                eval_g3_frame,
                [(seed_base + i, ibo, dev_snr, 0.22, "poly7", rg, wf) for i in range(n_dev)],
            )
        ])),
        initial_grid=[1e-3, 1e-2, 8e-2],
        bounds=(1e-4, 1.0),
        max_expansions=2,
    )
    best_rg = r1_ridge["best_param"]
    loss_poly7 = r1_ridge["best_loss"]

    rows_rapp = pool.map(
        eval_g3_frame,
        [(seed_base + i, ibo, dev_snr, 0.22, "rapp", best_rg, wf) for i in range(n_dev)],
    )
    loss_rapp = float(np.mean([r["S"] + 0.1 * r["ber_S"] for r in rows_rapp]))
    best_mode = "rapp" if loss_rapp < loss_poly7 else "poly7"

    r1_eta = tb.r1_tune_1d_with_expansion(
        eval_loss_fn=lambda ep: float(np.mean([
            r["S"] + 0.1 * r["ber_S"] for r in pool.map(
                eval_g3_frame,
                [(seed_base + 500 + i, ibo, dev_snr, ep, best_mode, best_rg, wf) for i in range(n_dev)],
            )
        ])),
        initial_grid=[0.18, 0.23, 0.29],
        bounds=(0.14, 0.38),
        max_expansions=2,
    )
    best_eta = r1_eta["best_param"]
    print(
        f"[G3 v2 {wf} IBO={ibo:.1f}dB R1-locked] mode={best_mode} (poly7={loss_poly7:.4f}, rapp={loss_rapp:.4f}), "
        f"ridge={best_rg}, eta_p={best_eta}",
        flush=True,
    )

    arm_names = ("P", "S", "D", "C", "C_P")
    curves = {a: [] for a in arm_names}
    per_snr = {}
    for snr in snr_grid:
        tasks = [
            (seed_base + 5000 + int(snr * 10) * 1000 + i, ibo, snr, best_eta, best_mode, best_rg, wf)
            for i in range(n_frames)
        ]
        rows = pool.map(eval_g3_frame, tasks)
        means = {a: float(np.mean([r[a] for r in rows])) for a in arm_names}
        for a in arm_names:
            curves[a].append(means[a])
        per_snr[f"{snr:.1f}dB"] = {
            "fer": means,
            "paired_S_minus_P": tb.paired_ci95([r["S"] - r["P"] for r in rows]),
            "paired_S_minus_C": tb.paired_ci95([r["S"] - r["C"] for r in rows]),
        }
        print(
            f"[G3 {wf:4s} IBO={ibo:.1f}dB SNR={snr:4.1f}dB] P(Known)={means['P']:.4f} | "
            f"S(Blind-{best_mode})={means['S']:.4f} | D={means['D']:.4f} | C(IBO12)={means['C']:.4f}",
            flush=True,
        )

    snr01 = {
        a: tb.estimate_snr_at_target_fer(snr_grid, curves[a], target_fer=0.10, n_frames=n_frames)
        for a in arm_names
    }
    s_top6db = curves["S"][-4:]
    use_floor_rule = all(v > 0.10 for v in s_top6db)

    if not use_floor_rule and math.isfinite(snr01["S"]) and math.isfinite(snr01["P"]):
        s_minus_p_db = snr01["S"] - snr01["P"]
        s_minus_c_db = snr01["S"] - snr01["C"]
        cond1 = bool(s_minus_p_db >= 2.00)
        cond2 = bool(s_minus_c_db >= 2.00)
        floor_readout = None
    else:
        s_minus_p_db = float("inf")
        s_minus_c_db = float("inf")
        zero_sub = 0.5 / max(n_frames, 1)
        p_top2 = curves["P"][-2:]
        s_top2 = curves["S"][-2:]
        c_top2 = curves["C"][-2:]
        r_sp = [s_top2[j] / max(p_top2[j], zero_sub) for j in range(2)]
        r_sc = [s_top2[j] / max(c_top2[j], zero_sub) for j in range(2)]
        p_le_01 = all(v <= 0.10 for v in p_top2)
        cond1 = bool(use_floor_rule and p_le_01 and all(r >= 5.0 for r in r_sp))
        cond2 = bool(use_floor_rule and p_le_01 and all(r >= 5.0 for r in r_sc))
        floor_readout = {"top2_snrs": snr_grid[-2:], "p_top2": p_top2, "s_top2": s_top2, "c_top2": c_top2, "r_sp": r_sp, "r_sc": r_sc}

    return {
        "r1_tuning": {
            "loss_poly7": loss_poly7,
            "loss_rapp": loss_rapp,
            "selected_mode": best_mode,
            "ridge_search": r1_ridge,
            "eta_search": r1_eta,
        },
        "fer_curves": curves,
        "per_snr_details": per_snr,
        "snr_at_fer01_db": snr01,
        "verdict": {
            "s_minus_p_db": round(s_minus_p_db, 4) if math.isfinite(s_minus_p_db) else str(s_minus_p_db),
            "s_minus_c_net_db": round(s_minus_c_db, 4) if math.isfinite(s_minus_c_db) else str(s_minus_c_db),
            "d_minus_p_db": round(snr01["D"] - snr01["P"], 4) if (math.isfinite(snr01["D"]) and math.isfinite(snr01["P"])) else None,
            "floor_readout": floor_readout,
            "cond1_S_minus_P_ge_2dB": cond1,
            "cond2_S_minus_C_ge_2dB": cond2,
            "HIT": bool(cond1 and cond2),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", type=str, required=True)
    ap.add_argument("--n-frames", type=int, default=240)
    ap.add_argument("--n-dev", type=int, default=32)
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()

    t0 = time.perf_counter()
    N, Nr = 256, 2
    c1 = 5.0 / (2.0 * N)
    c2 = 1.0 / (2.0 * N * math.pi)
    U_afdm = tb.build_waveform_unitary("AFDM", N, c1=c1, c2=c2)
    U_ofdm = tb.build_waveform_unitary("OFDM", N)

    cache_dir = Path(args.out_json).resolve().parent / "ldpc_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    code = e1_ldpc.build_code(n=224 * 6, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)

    pa_cfgs = {ibo: calibrate_rapp_pa(ibo, p_smooth=2.0, am_pm_rad=0.30) for ibo in (0.0, 2.0, 12.0)}
    atoms = build_dd_atoms(N, l_max=4, nu_max=1.7, n_nu=57)
    ctx = dict(N=N, Nr=Nr, U_afdm=U_afdm, U_ofdm=U_ofdm, code=code, atoms=atoms, pa_cfgs=pa_cfgs)
    n_workers = max(1, min(int(args.workers), 16))
    snr_grid = [8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0]

    with mp.get_context("fork").Pool(processes=n_workers, initializer=_init_g3, initargs=(ctx,)) as pool:
        # Primary (`criterion.md` v2 L55 & L106): OFDM, IBO = 2.0 dB (`n_frames = 240 >= 200`)
        primary_ofdm_ibo2 = eval_regime(pool, snr_grid, 2.0, "OFDM", args.n_frames, args.n_dev, seed_base=110000)
        # Scope readouts (`IBO = 0.0 dB` OFDM + `IBO = 2.0 / 0.0 dB` AFDM)
        n_scope = min(args.n_frames, max(4, args.n_frames // 2))
        n_dev_sc = min(args.n_dev, max(4, args.n_dev // 2))
        scope_ofdm_ibo0 = eval_regime(pool, snr_grid, 0.0, "OFDM", n_scope, n_dev_sc, seed_base=210000)
        scope_afdm_ibo2 = eval_regime(pool, snr_grid, 2.0, "AFDM", n_scope, n_dev_sc, seed_base=310000)
        scope_afdm_ibo0 = eval_regime(pool, snr_grid, 0.0, "AFDM", n_scope, n_dev_sc, seed_base=410000)

    payload = {
        "setting_id": "G3",
        "criterion_version": "v2",
        "title": "去先验：基站不知道终端功放曲线 (OFDM IBO=2 dB 主工况 + IBO=0 dB & AFDM 范围读数, 有用信号功率对齐 SNR)",
        "pa_calibrated": {
            str(k): {"sdr_db": round(v["sdr_db"], 3), "useful_power_kappa2": round(v["kappa2"], 4)}
            for k, v in pa_cfgs.items()
        },
        "snr_grid_db": snr_grid,
        "primary_OFDM_IBO2p0": primary_ofdm_ibo2,
        "scope_readouts": {
            "OFDM_IBO0p0": scope_ofdm_ibo0,
            "AFDM_IBO2p0": scope_afdm_ibo2,
            "AFDM_IBO0p0": scope_afdm_ibo0,
        },
        "g3_verdict": primary_ofdm_ibo2["verdict"],
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }

    tb.save_contract_json(
        Path(args.out_json),
        config={
            "probe": "G3_blind_ue_pa_prior_removal_v2",
            "primary_waveform": "OFDM",
            "primary_ibo_db": 2.0,
            "useful_power_snr_aligned": True,
            "N": N,
            "Nr": Nr,
            "mod": "64-QAM",
            "n_frames": args.n_frames,
            "n_dev": args.n_dev,
            "workers": n_workers,
        },
        payload=payload,
    )
    print("G3_V2_VERDICT_SUMMARY:", json.dumps(payload["g3_verdict"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
