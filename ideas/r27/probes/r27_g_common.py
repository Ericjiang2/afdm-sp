#!/usr/bin/env python3
"""
Shared Round-27 Three-Line Teardown Infrastructure for runner `g`.

Implements:
  1. Verified 3GPP TR 38.803 §6.1.10.1 & §6.1.11.2 phase-noise synthesizers:
       - Table 6.1.10.1-3 (`70 GHz` UE/TRP CMOS model scaled to `fc_ghz`, e.g. `60 GHz` FR2-2)
       - Table 6.1.10.1-1 (`29.55 GHz` UE/TRP CMOS model scaled to `fc_ghz`, e.g. `29.55 GHz` Ka-NTN)
       - Table 6.1.11.2-1 Model 2 (`GaAs BS PLL`, loop BW `112 kHz`, scaled to `fc_ghz`)
     with exact matched discrete-frequency-grid autocovariance so receiver Wiener priors match
     the synthesizer sample-rate grid 1-to-1 (`sol_p26ab_check_out.md` fix).
  2. Multi-codeblock Rate-1/2 QC-LDPC slot/frame wrapper around `cat_b_testbench.RateMatchedLDPC`.
  3. Exact `criterion.md` v2 §3 + `sol_c1_g_predictions_out.md` §2 verdict evaluator:
       - Performance readout (`SNR@FER=0.1` via `log10(FER)` interpolation, `0` errors -> `0.5/N`)
         checked ONLY when `U_imp`, `S_imp`, `C_clean_S` all straddle `FER = 0.10`;
       - Floor readout (`top-2 SNR points` ratios `>= 5.0x` with `FER_U_raw <= 0.10`) checked ONLY
         when `S_imp` raw FER stays `>= 0.10` across the top `6.0 dB` of `snr_grid`;
       - Unimpaired upper-bound sanity check `|SNR@0.1(U_clean) - SNR@0.1(C_clean_S)| <= 0.30 dB`;
       - Paired bootstrap `95% CI` (`2000` resamples) on frame-error curves and SNR crossings;
       - Contract JSON saver (`_argv`, `_config`, raw `T_H0_cal / T_H0_val / T_H1` when sensing is present).
"""
from __future__ import annotations

import os
for _env_k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
               "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_env_k, "1")

import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.fft import idct

SCRIPT_DIR = Path(__file__).resolve().parent
R26_PROBES_DIR = SCRIPT_DIR.parent.parent / "r26" / "probes"
for _p in (SCRIPT_DIR, R26_PROBES_DIR):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cat_b_testbench as tb  # noqa: E402


# =====================================================================
# 1. 3GPP TR 38.803 Phase-Noise Models & Matched Wiener Priors
# =====================================================================
def tr38803_ssb_psd_table_61101_3(f_hz: np.ndarray, fc_ghz: float = 60.0) -> np.ndarray:
    """3GPP TR 38.803 §6.1.10.1 Table 6.1.10.1-3 (70 GHz model scaled to `fc_ghz`)."""
    f = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    psd0_db = 39.49 + 20.0 * math.log10(float(fc_ghz) / 70.0)
    fz = (3.0e3, 396.0e3, 754.0e6)
    az = (2.37, 2.70, 2.53)
    fp = (1.0, 1.55e6, 30.0e6)
    ap = (3.30, 3.30, 1.00)
    s_db = np.full_like(f, psd0_db)
    for z, a in zip(fz, az):
        s_db += 10.0 * np.log10(1.0 + (f / z) ** a)
    for p, a in zip(fp, ap):
        s_db -= 10.0 * np.log10(1.0 + (f / p) ** a)
    return 10.0 ** (s_db / 10.0)


def tr38803_ssb_psd_table_61101_1(f_hz: np.ndarray, fc_ghz: float = 29.55) -> np.ndarray:
    """3GPP TR 38.803 §6.1.10.1 Table 6.1.10.1-1 (29.55 GHz prototype model scaled to `fc_ghz`)."""
    f = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    psd0_db = 32.00 + 20.0 * math.log10(float(fc_ghz) / 29.55)
    fz = (3.0e3, 550.0e3, 280.0e6)
    az = (2.37, 2.70, 2.53)
    fp = (1.0, 1.60e6, 30.0e6)
    ap = (3.30, 3.30, 1.00)
    s_db = np.full_like(f, psd0_db)
    for z, a in zip(fz, az):
        s_db += 10.0 * np.log10(1.0 + (f / z) ** a)
    for p, a in zip(fp, ap):
        s_db -= 10.0 * np.log10(1.0 + (f / p) ** a)
    return 10.0 ** (s_db / 10.0)


def tr38803_ssb_psd_bs_model2(f_hz: np.ndarray, fc_ghz: float = 60.0) -> np.ndarray:
    """3GPP TR 38.803 §6.1.11.2 Table 6.1.11.2-1 Model 2 (GaAs BS PLL, loop BW = 112 kHz)."""
    f = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    fc_hz = float(fc_ghz) * 1.0e9

    def _comp(fom: float, fz: float, p_mw: float, k: int) -> np.ndarray:
        psd0 = fom + 20.0 * math.log10(fc_hz) - 10.0 * math.log10(p_mw)
        num = 1.0 if math.isinf(fz) else (1.0 + (f / fz) ** k)
        return (10.0 ** (psd0 / 10.0)) * num / (1.0 + (f ** k))

    s_in = _comp(-240.0, float("inf"), 10.0, 2) + _comp(-245.0, 1.0e4, 20.0, 1)
    s_out = _comp(-187.0, 8.0e6, 50.0, 2) + _comp(-130.0, float("inf"), 50.0, 3)
    return np.where(f <= 112.0e3, s_in, s_out)


def build_pn_synthesizer(
    fs_hz: float,
    model_name: str,
    fc_ghz: float,
    n_fft_pn: int = 65536,
) -> Dict[str, Any]:
    """
    Constructs a two-band exact Gaussian phase-noise synthesizer AND its matched discrete-time
    autocovariance sequence on the exact `fs_hz` sampling grid:
      - High band `[df, fs_hz/2]` (`df = fs_hz / n_fft_pn`): exact `n_fft_pn` real IFFT;
      - Close-in wander `[1.0 Hz, df)`: 128 log-spaced sinusoids.
    """
    m = model_name.upper()
    if m in ("UE_60GHZ", "TABLE_61101_3", "TR38803_70GHZ"):
        psd_fn = lambda f: tr38803_ssb_psd_table_61101_3(f, fc_ghz=fc_ghz)
    elif m in ("UE_29G55", "UE_30GHZ", "TABLE_61101_1", "TR38803_29G55"):
        psd_fn = lambda f: tr38803_ssb_psd_table_61101_1(f, fc_ghz=fc_ghz)
    elif m in ("BS_MODEL2", "TR38803_BS"):
        psd_fn = lambda f: tr38803_ssb_psd_bs_model2(f, fc_ghz=fc_ghz)
    else:
        raise ValueError(f"Unknown phase noise model_name={model_name!r}")

    freqs = np.fft.rfftfreq(n_fft_pn, d=1.0 / float(fs_hz))
    df = float(fs_hz) / float(n_fft_pn)
    s_hi = psd_fn(np.maximum(freqs, 1.0))
    s_hi[0] = 0.0
    # Variance per interior bin k is 2 * S_ssb(f_k) * df
    var_bins = 2.0 * s_hi * df
    var_bins[0] = 0.0
    var_bins[-1] = s_hi[-1] * df
    amp_rfft = float(n_fft_pn) * np.sqrt(s_hi * df)

    edges_lo = np.geomspace(1.0, max(df, 2.0), 129)
    f_lo = np.sqrt(edges_lo[:-1] * edges_lo[1:])
    df_lo = np.diff(edges_lo)
    s_lo = psd_fn(f_lo)
    var_lo = 2.0 * s_lo * df_lo
    amp_lo = np.sqrt(2.0 * var_lo)

    # Matched autocovariance R_phi[lag] for lags 0..4095 on the exact synthesis spectrum
    r_hi = np.fft.irfft(var_bins * float(n_fft_pn) * 0.5, n=n_fft_pn)
    # Wait: verify irfft normalization! For two-sided symmetric spectrum V_full of length N with
    # V_full[0]=0, V_full[k] = V_full[N-k] = 0.5 * var_bins[k] (k=1..N/2-1), V_full[N/2] = var_bins[-1]:
    v_rfft = 0.5 * var_bins * float(n_fft_pn)
    v_rfft[-1] = var_bins[-1] * float(n_fft_pn)
    r_hi = np.fft.irfft(v_rfft, n=n_fft_pn)[:4096]
    lags_sec = np.arange(4096, dtype=np.float64) / float(fs_hz)
    r_lo = np.sum(var_lo[:, None] * np.cos(2.0 * math.pi * f_lo[:, None] * lags_sec[None, :]), axis=0)
    autocov = r_hi + r_lo
    step_var_1 = float(2.0 * (autocov[0] - autocov[1]))

    return dict(
        model_name=model_name,
        fc_ghz=float(fc_ghz),
        fs_hz=float(fs_hz),
        n_fft_pn=int(n_fft_pn),
        freqs_rfft=freqs,
        s_ssb_rfft=s_hi,
        amp_rfft=amp_rfft,
        f_lo=f_lo,
        amp_lo=amp_lo,
        autocov=autocov,
        step_var_1=step_var_1,
    )


def sample_pn_trajectory(
    rng: np.random.Generator,
    synth: Dict[str, Any],
    length: int,
    enabled: bool = True,
) -> np.ndarray:
    """
    Draws a phase trajectory `phi[0..length-1]` anchored at `phi[0] = 0.0`.
    IMPORTANT: Always consumes the exact same RNG draws whether `enabled` is True or False!
    """
    amp_rfft = synth["amp_rfft"]
    n_r = len(amp_rfft)
    z = (rng.standard_normal(n_r) + 1j * rng.standard_normal(n_r)) / math.sqrt(2.0)
    psi = rng.uniform(0.0, 2.0 * math.pi, size=len(synth["f_lo"]))
    if not enabled:
        return np.zeros(length, dtype=np.float64)
    z[0] = 0.0
    z[-1] = z[-1].real * math.sqrt(2.0)
    n_fft_pn = int(synth["n_fft_pn"])
    phi_hi = np.fft.irfft(amp_rfft * z, n=n_fft_pn)[:length]
    t_sec = np.arange(length, dtype=np.float64) / float(synth["fs_hz"])
    phi_lo = np.sum(
        synth["amp_lo"][:, None] * np.cos(2.0 * math.pi * synth["f_lo"][:, None] * t_sec[None, :] + psi[:, None]),
        axis=0,
    )
    phi = phi_hi + phi_lo
    phi -= phi[0]
    return phi


def build_matched_dct_wiener_basis(
    length: int,
    K_dct: int,
    synth: Dict[str, Any],
    prior_scale: float = 1.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Builds an orthonormal DCT-II basis `B` of shape `(length, K_dct)` AND its exact prior precision
    matrix/diagonal from the synthesizer's matched autocovariance `C_phi[|m-n|]` (projected onto
    zero-mean / anchored phase modes, avoiding any 1x/4x PSD mismatch!).
    """
    K = min(int(K_dct), int(length))
    B = idct(np.eye(length, K, dtype=np.float64), axis=0, norm="ortho")
    ac = synth["autocov"]
    idx = np.abs(np.arange(length)[:, None] - np.arange(length)[None, :])
    idx = np.minimum(idx, len(ac) - 1)
    # Structure-function covariance for anchored process phi[n] - phi[0]:
    # E[(phi[m]-phi[0])(phi[n]-phi[0])] = D(m)/2 + D(n)/2 - D(|m-n|)/2 where D(k) = 2*(ac[0] - ac[k])
    D_lag = 2.0 * (ac[0] - ac)
    C_anc = 0.5 * (D_lag[np.minimum(np.arange(length), len(ac) - 1)][:, None]
                   + D_lag[np.minimum(np.arange(length), len(ac) - 1)][None, :]
                   - D_lag[idx])
    C_dct = B.T @ C_anc @ B
    eig_diag = np.maximum(np.diag(C_dct), 1e-8)
    prior_prec = float(prior_scale) / eig_diag
    prior_prec[0] = min(prior_prec[0], 1e-3)  # weak prior on mean phase offset
    return B, prior_prec


def build_exact_wiener_precision_matrix(
    length: int,
    synth: Dict[str, Any],
    prior_scale: float = 1.0,
    anchor_reg: float = 1e-2,
) -> np.ndarray:
    """
    Builds the exact full `(length, length)` Gaussian prior precision matrix `(C_anc + eps I)^{-1}`
    (zero DCT-diagonal approximation) for anchored phase trajectories `phi[n] - phi[0]`.
    """
    ac = synth["autocov"]
    idx = np.abs(np.arange(length)[:, None] - np.arange(length)[None, :])
    idx = np.minimum(idx, len(ac) - 1)
    D_lag = 2.0 * (ac[0] - ac)
    d_vec = D_lag[np.minimum(np.arange(length), len(ac) - 1)]
    C_anc = 0.5 * (d_vec[:, None] + d_vec[None, :] - D_lag[idx])
    # Anchor index 0 cleanly (`phi[0]` variance `1 / anchor_reg`) and invert symmetrically
    C_reg = C_anc.copy()
    C_reg[0, 0] += 1.0 / max(float(anchor_reg), 1e-4)
    C_reg += 1e-7 * np.eye(length, dtype=np.float64)
    P_exact = float(prior_scale) * np.linalg.inv(C_reg)
    return 0.5 * (P_exact + P_exact.T)


# =====================================================================
# 2. Multi-Codeblock Rate-1/2 QC-LDPC Frame Codec
# =====================================================================
class FrameLDPCCodec:
    """Splits a frame's `n_coded_bits` evenly into Rate-1/2 QC-LDPC codeblocks (`R = 0.5000`)."""

    def __init__(self, n_coded_bits: int, max_cb_bits: int = 1296, seed: int = 20260726):
        if n_coded_bits % 2 != 0:
            raise ValueError(f"n_coded_bits={n_coded_bits} must be even for R=1/2")
        n_cb = max(int(math.ceil(float(n_coded_bits) / float(max_cb_bits))), 1)
        while (n_coded_bits % (2 * n_cb)) != 0:
            n_cb += 1
        self.n_cb = n_cb
        self.cb_tx_bits = n_coded_bits // n_cb
        self.cb_k_bits = self.cb_tx_bits // 2
        # Mother code with k = cb_k_bits -> n_mother = 2 * cb_k_bits = cb_tx_bits (divisible by d_c=6? Check!)
        # Note `e1_ldpc.build_code(n, d_v=3, d_c=6)` requires `n % 6 == 0`!
        n_mother = int(math.ceil(self.cb_tx_bits / 6.0)) * 6
        while True:
            rm = tb.RateMatchedLDPC(n_mother=n_mother, d_v=3, d_c=6, seed=seed)
            if rm.k <= self.cb_tx_bits <= rm.n_mother and abs(float(rm.k) / float(self.cb_tx_bits) - 0.5) <= 0.03:
                self.rm = rm
                break
            n_mother += 6
        self.cb_k_bits = self.rm.k
        self.total_info_bits = self.n_cb * self.cb_k_bits
        self.total_coded_bits = n_coded_bits
        self.active_idx = self.rm.active_indices(self.cb_tx_bits)

    def encode_frame(self, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray]:
        info_all = rng.integers(0, 2, size=(self.n_cb, self.cb_k_bits), dtype=np.int64)
        coded_blocks = []
        for b in range(self.n_cb):
            c_tx, _ = self.rm.encode_tx(info_all[b], self.cb_tx_bits)
            coded_blocks.append(c_tx)
        return info_all.ravel(), np.concatenate(coded_blocks)

    def decode_frame(self, llr_all: np.ndarray, info_true: Optional[np.ndarray] = None, maxiter: int = 35) -> Dict[str, Any]:
        llrs = np.asarray(llr_all, dtype=np.float64).reshape(self.n_cb, self.cb_tx_bits)
        info_hats = []
        app_llrs = []
        ext_llrs = []
        all_ok = True
        for b in range(self.n_cb):
            dec = self.rm.decode_tx(llrs[b], self.active_idx, maxiter=maxiter)
            info_hats.append(dec["info_hat"])
            app_llrs.append(dec["app_llr_tx"])
            ext_llrs.append(dec["ext_llr_tx"])
            if not dec["decode_ok"]:
                all_ok = False
        info_hat_flat = np.concatenate(info_hats)
        frame_err = bool(np.any(info_hat_flat != info_true)) if info_true is not None else (not all_ok)
        return dict(
            info_hat=info_hat_flat,
            frame_err=frame_err,
            decode_ok=all_ok,
            app_llr=np.concatenate(app_llrs),
            ext_llr=np.concatenate(ext_llrs),
        )


# =====================================================================
# 3. Exact `criterion.md` v2 §3 + Sol §2 Verdict & Bootstrap CI
# =====================================================================
def has_valid_crossing(fer_raw: Sequence[float], target_fer: float = 0.10) -> Tuple[bool, str]:
    arr = np.asarray(fer_raw, dtype=np.float64)
    if np.all(arr > target_fer):
        return False, "all_above_target"
    if arr[0] <= target_fer:
        return False, "first_point_already_below_target"
    return True, "crossed"


def interp_snr_at_fer_strict(
    snr_grid: Sequence[float],
    fer_raw: Sequence[float],
    n_frames: int,
    target_fer: float = 0.10,
) -> Optional[float]:
    ok, _ = has_valid_crossing(fer_raw, target_fer=target_fer)
    if not ok:
        return None
    return float(tb.estimate_snr_at_target_fer(snr_grid, fer_raw, target_fer=target_fer, n_frames=n_frames))


def evaluate_r27_criterion_v2(
    snr_grid: Sequence[float],
    err_matrix_by_arm: Dict[str, np.ndarray],
    perf_thr_db: float = 1.00,
    floor_thr_ratio: float = 5.0,
    u_clean_tol_db: float = 0.30,
    seed_boot: int = 20261207,
    n_boot: int = 2000,
) -> Dict[str, Any]:
    """
    Evaluates `U_imp`, `S_imp`, `C_clean_S`, `U_clean`, `D_true_data` where each entry in
    `err_matrix_by_arm` has shape `(n_snr, N_eval)` containing per-frame binary/fractional error in `[0, 1]`.
    """
    snrs = np.asarray(snr_grid, dtype=np.float64)
    n_snr, n_eval = err_matrix_by_arm["U_imp"].shape

    fer_raw: Dict[str, List[float]] = {}
    snr01: Dict[str, Optional[float]] = {}
    cross_status: Dict[str, str] = {}
    for k, mat in err_matrix_by_arm.items():
        curve = np.mean(mat, axis=1)
        fer_raw[k] = [float(x) for x in curve]
        ok, reason = has_valid_crossing(curve, 0.10)
        cross_status[k] = reason
        snr01[k] = interp_snr_at_fer_strict(snrs, curve, n_eval, 0.10) if ok else None

    # 1. Clean upper-bound sanity check: |SNR@0.1(U_clean) - SNR@0.1(C_clean_S)| <= 0.30 dB
    if snr01.get("U_clean") is not None and snr01.get("C_clean_S") is not None:
        u_clean_diff = float(snr01["U_clean"] - snr01["C_clean_S"])
        u_clean_ok = bool(abs(u_clean_diff) <= u_clean_tol_db)
        u_clean_note = "ok" if u_clean_ok else "exceeded_tol"
    else:
        # Fallback point-by-point max FER diff check if both start near 0
        max_fer_gap = float(np.max(np.abs(np.asarray(fer_raw["U_clean"]) - np.asarray(fer_raw["C_clean_S"]))))
        u_clean_diff = float("nan")
        u_clean_ok = bool(max_fer_gap <= 0.04)
        u_clean_note = f"no_crossing_max_fer_gap_{max_fer_gap:.4f}"

    # 2. Check if Upper Bound collapsed (`U_imp` never reaches FER <= 0.10)
    u_curve = np.asarray(fer_raw["U_imp"])
    s_curve = np.asarray(fer_raw["S_imp"])
    c_curve = np.asarray(fer_raw["C_clean_S"])

    if np.all(u_curve > 0.10):
        return dict(
            readout_mode="upper_bound_collapsed",
            hit=False,
            death_category="upper_bound_collapsed",
            n_eval=int(n_eval),
            snr_grid=[float(x) for x in snrs],
            fer_raw=fer_raw,
            cross_status=cross_status,
            snr_at_0p1=snr01,
            u_clean_diff_db=u_clean_diff,
            u_clean_ok=u_clean_ok,
            u_clean_note=u_clean_note,
        )

    # 3. Check Floor Readout eligibility: S_imp raw FER stays >= 0.10 across top 6.0 dB of grid
    top6_mask = snrs >= (snrs[-1] - 6.0 - 1e-9)
    s_never_below_0p1_in_top6 = bool(np.all(s_curve[top6_mask] >= 0.10)) and bool(np.all(s_curve >= 0.10))

    rng = np.random.default_rng(seed_boot)
    boot_idx_snr = rng.integers(0, n_eval, size=(n_boot, n_snr, n_eval))

    if s_never_below_0p1_in_top6:
        # Floor readout at top 2 SNR points
        top2_indices = [n_snr - 2, n_snr - 1]
        floor_points: Dict[str, Any] = {}
        both_pass = True
        zero_floor = 0.5 / float(n_eval)
        for idx_pt in top2_indices:
            fu = float(u_curve[idx_pt])
            fs = float(s_curve[idx_pt])
            fc = float(c_curve[idx_pt])
            fd = float(fer_raw["D_true_data"][idx_pt]) if "D_true_data" in fer_raw else float("nan")
            rat_su = fs / max(fu, zero_floor)
            rat_sc = fs / max(fc, zero_floor)
            u_le_0p1 = bool(fu <= 0.10)
            pt_pass = bool(u_le_0p1 and (rat_su >= floor_thr_ratio) and (rat_sc >= floor_thr_ratio))
            if not pt_pass:
                both_pass = False

            # Paired bootstrap CI on ratios
            b_idx_pt = boot_idx_snr[:, idx_pt, :]
            u_b = np.mean(err_matrix_by_arm["U_imp"][idx_pt][b_idx_pt], axis=1)
            s_b = np.mean(err_matrix_by_arm["S_imp"][idx_pt][b_idx_pt], axis=1)
            c_b = np.mean(err_matrix_by_arm["C_clean_S"][idx_pt][b_idx_pt], axis=1)
            r_su_b = s_b / np.maximum(u_b, zero_floor)
            r_sc_b = s_b / np.maximum(c_b, zero_floor)
            floor_points[f"{snrs[idx_pt]:.1f}dB"] = dict(
                FER_U_raw=fu,
                FER_S_raw=fs,
                FER_C_raw=fc,
                FER_D_raw=fd,
                u_le_0p1=u_le_0p1,
                ratio_S_over_U=rat_su,
                ratio_S_over_U_ci95=[float(np.percentile(r_su_b, 2.5)), float(np.percentile(r_su_b, 97.5))],
                ratio_S_over_C=rat_sc,
                ratio_S_over_C_ci95=[float(np.percentile(r_sc_b, 2.5)), float(np.percentile(r_sc_b, 97.5))],
                point_pass=pt_pass,
            )

        hit = bool(both_pass and u_clean_ok)
        if hit:
            cat = "hit_floor"
        elif not all(v["u_le_0p1"] for v in floor_points.values()):
            cat = "upper_bound_collapsed"
        elif any(v["ratio_S_over_U"] < floor_thr_ratio for v in floor_points.values()):
            cat = "steelman_caught_up"
        else:
            cat = "net_headroom_insufficient"

        return dict(
            readout_mode="floor_ratio_top2",
            hit=hit,
            death_category=cat,
            n_eval=int(n_eval),
            snr_grid=[float(x) for x in snrs],
            fer_raw=fer_raw,
            cross_status=cross_status,
            snr_at_0p1=snr01,
            u_clean_diff_db=u_clean_diff,
            u_clean_ok=u_clean_ok,
            u_clean_note=u_clean_note,
            floor_thr_ratio=float(floor_thr_ratio),
            top2_points=floor_points,
        )

    # 4. Performance Readout (`SNR@FER=0.1`)
    if snr01["U_imp"] is None or snr01["S_imp"] is None or snr01["C_clean_S"] is None:
        return dict(
            readout_mode="inconclusive_uncrossed_grid",
            hit=False,
            death_category="uncrossed_grid",
            n_eval=int(n_eval),
            snr_grid=[float(x) for x in snrs],
            fer_raw=fer_raw,
            cross_status=cross_status,
            snr_at_0p1=snr01,
            u_clean_diff_db=u_clean_diff,
            u_clean_ok=u_clean_ok,
            u_clean_note=u_clean_note,
        )

    headroom_db = float(snr01["S_imp"] - snr01["U_imp"])
    net_headroom_db = float(snr01["S_imp"] - snr01["C_clean_S"])
    diag_d_minus_u = (
        float(snr01["D_true_data"] - snr01["U_imp"])
        if snr01.get("D_true_data") is not None else float("nan")
    )

    # Paired bootstrap CI on SNR@0.1 differences (independent resampling across SNR points, paired across arms!)
    hd_boots = []
    net_boots = []
    s_idx_grid = np.arange(n_snr)[:, None]
    for b in range(n_boot):
        idx_mat = boot_idx_snr[b]  # (n_snr, n_eval)
        cu = np.mean(err_matrix_by_arm["U_imp"][s_idx_grid, idx_mat], axis=1)
        cs = np.mean(err_matrix_by_arm["S_imp"][s_idx_grid, idx_mat], axis=1)
        cc = np.mean(err_matrix_by_arm["C_clean_S"][s_idx_grid, idx_mat], axis=1)
        su = tb.estimate_snr_at_target_fer(snrs, cu, 0.10, n_frames=n_eval)
        ss = tb.estimate_snr_at_target_fer(snrs, cs, 0.10, n_frames=n_eval)
        sc = tb.estimate_snr_at_target_fer(snrs, cc, 0.10, n_frames=n_eval)
        if np.isfinite(su) and np.isfinite(ss):
            hd_boots.append(ss - su)
        if np.isfinite(sc) and np.isfinite(ss):
            net_boots.append(ss - sc)

    hd_ci = [float(np.percentile(hd_boots, 2.5)), float(np.percentile(hd_boots, 97.5))] if hd_boots else [float("nan"), float("nan")]
    net_ci = [float(np.percentile(net_boots, 2.5)), float(np.percentile(net_boots, 97.5))] if net_boots else [float("nan"), float("nan")]

    pass_su = bool(headroom_db >= perf_thr_db)
    pass_sc = bool(net_headroom_db >= perf_thr_db)
    hit = bool(pass_su and pass_sc and u_clean_ok)
    if hit:
        cat = "hit_performance"
    elif not pass_su:
        cat = "steelman_caught_up"
    elif not pass_sc:
        cat = "net_headroom_insufficient"
    else:
        cat = "u_clean_sanity_failed"

    return dict(
        readout_mode="performance_snr_at_fer_0.1",
        hit=hit,
        death_category=cat,
        n_eval=int(n_eval),
        snr_grid=[float(x) for x in snrs],
        fer_raw=fer_raw,
        cross_status=cross_status,
        snr_at_0p1=snr01,
        u_clean_diff_db=u_clean_diff,
        u_clean_ok=u_clean_ok,
        u_clean_note=u_clean_note,
        perf_thr_db=float(perf_thr_db),
        headroom_S_minus_U_db=headroom_db,
        headroom_ci95_db=hd_ci,
        net_headroom_S_minus_C_db=net_headroom_db,
        net_headroom_ci95_db=net_ci,
        diag_D_minus_U_db=diag_d_minus_u,
    )


def save_r27_json(out_path: Path, config: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    return tb.save_contract_json(out_path=out_path, config=config, payload=payload)
