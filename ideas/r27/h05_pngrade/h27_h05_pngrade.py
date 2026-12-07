#!/usr/bin/env python3
"""Round 27 Runner-h (Side-track): Communication-side headroom of I-20261205-h05 under 3GPP TR 38.803 phase noise.

Bench & Provenance:
  - Frozen h05 communication bench: `ideas/l2/l2_h05_fd_isac_common_lo.py` (MD5 verified at runtime)
    + `ideas/l2/r1_h05_frozen_config.json` (used for FREE smoke only).
  - 8-point time-domain PT-RS (equal net rate via 512-bit equispaced puncturing of interleaved stream,
    `residual` genie-UL-reference MRC anchor mode): verbatim patch structure from `ideas/r25/ptrs_check_h05.py`
    (disclosed upfront as a steelman-favorable genie-reference PT-RS arm, not blind transmitted PT-RS).
  - Phase-noise PSD & Gaussian synthesis (`tr38803_bs_61112_ssb_psd_linear`, `tr38803_ue_6110_ssb_psd_linear`,
    `synth_psd_phase`): verbatim from `runner-k` commit `74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763`
    (`ideas/r26/k2_sbfd_pll_skirt.py`), scaled to fc = 28 GHz.
  - Receiver phase-noise prior under UE / BS: exact discrete PSD integration on h05's 1x sampling grid
    (`fs_1x = 15.36 MHz`, `L_fft = 16384`, matching both Sol's 1x fix for p26b and h05's RRC-decimated
    1x effective phase noise; never reusing k2's 4x-Nyquist integral). Identical prior passed to Prop and
    all 6 FD steelmen (Li-Masmoudi retains its frozen heuristic DCT regularization using the shared
    `sig2_bs_1x_rx`; CRAP retains frozen l2's 1x-decimated offline acquisition approximation with `pn_mode`
    switched to `synth_tr38803_phase`, per "only add one PN-model switch, leave everything else untouched").
  - Communication side only (coded FER/BER); radar GLRT/SINR readouts are skipped while keeping `Y_tgt`
    in `Y_frame` and all RNG draws bit-for-bit identical to frozen h05.

Subcommands:
  - self-test : Fast local sanity checks (< 2 s): patches, PSD moments, seed disjointness, verdict/edge tests.
  - run-all   : Gated single unattended chain: smoke (hard gate) -> tune -> eval -> readout verification,
                enforcing BOTH wall-clock (`<= 45m`) and cumulative core-hour (`<= 10.0` core-h) limits.
  - smoke     : Standalone FREE smoke gate on dev seed 20261220.
  - readout   : Strict recomputation & verification check on a saved eval JSON (fails on any mismatch).
"""
import os

for _env_k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_env_k] = "1"

import argparse
import hashlib
import json
import math
import multiprocessing as mp
import sys
import time
import types
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
IDEAS_DIR = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
L2_DIR = os.path.join(IDEAS_DIR, "l2")
R25_DIR = os.path.join(IDEAS_DIR, "r25")
if L2_DIR not in sys.path:
    sys.path.insert(0, L2_DIR)

import l2_h05_fd_isac_common_lo as l2  # frozen original, never modified

RUNNER_K_COMMIT = "74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763"
EXPECTED_L2_MD5 = "d9f238d3d80af0be825c9f81aa57ac5e"
EXPECTED_R1_MD5 = "584a733d72919bddf66b8ada54effd25"

DEV_BASE_SEED = 20261220
TUNE_BASE_SEED = 20311220
EVAL_BASE_SEED = 20319901
FORBIDDEN_BASES = (20261100, 20261220, 20269901, 20279901, 20299901, 20309901)
GRADE_SEED_OFFSET = {"UE": 0, "BS": 50000}

TUNE_SNRS = (7.0, 11.0, 15.0, 19.0, 23.0)
EVAL_SNRS = (1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0, 17.0, 19.0, 21.0, 23.0)

# Declared R1 search domains (expand outward until interior optimum or declared domain boundary)
CRAP_RANK_INIT = (4, 8, 16, 32, 48, 64)
CRAP_RANK_LOW_EXPAND = (2, 1)  # r=0 is LinSIC; structural max = K_acq = 64
KESKIN_IND_K_INIT = (2, 3, 5, 8, 12, 16, 20, 26)
KESKIN_IND_K_LOW_EXPAND = (1,)  # structural bounds: [1, 26] = [1, len(pos_lags)-1]
DOM_DAMP_INIT = (0.55, 0.75, 0.90, 1.00, 1.10, 1.20)
DOM_DAMP_LOW_STEPS = (0.40, 0.25, 0.15, 0.10)
DOM_DAMP_HIGH_STEPS = (1.30, 1.40, 1.50)
IND_DAMP_INIT = (0.55, 0.75, 0.85, 1.00, 1.15)
IND_DAMP_LOW_STEPS = (0.40, 0.25, 0.15, 0.10)
IND_DAMP_HIGH_STEPS = (1.25, 1.35, 1.50)

PROP_ARM = "Prop_MultiLag_CrossLink"
U_ARM = "Oracle_GenieBSLO"
HD_ARM = "HalfDuplex_TridiagUL"
FD_STEELMEN = list(l2.FD_STEELMEN)

DEFAULT_BOOT_SEED = 20319999


class BudgetExceeded(RuntimeError):
    """Raised when wall-clock or cumulative core-hour limit is reached."""


class BudgetGuard:
    """Enforces BOTH wall-clock limit (<= 45m) and cumulative allocated core-hour limit (<= 10 core-h)."""

    def __init__(self, workers: int, max_wall_sec: float = 2700.0, max_core_hours: float = 10.0):
        self.t_start = time.time()
        self.workers = int(workers)
        self.max_wall_sec = float(max_wall_sec)
        self.max_core_hours = float(max_core_hours)
        # Hard effective wall ceiling from BOTH limits (e.g., 10 core-h / 16 cores = 2250 s < 2700 s!)
        self.effective_wall_sec = min(self.max_wall_sec, self.max_core_hours * 3600.0 / max(1, self.workers))

    def elapsed_sec(self) -> float:
        return time.time() - self.t_start

    def allocated_core_hours(self) -> float:
        return (self.elapsed_sec() * self.workers) / 3600.0

    def check(self, where: str = "") -> None:
        el = self.elapsed_sec()
        ch = self.allocated_core_hours()
        if el >= self.max_wall_sec:
            raise BudgetExceeded(f"Wall-clock budget exceeded at {where}: {el:.1f}s >= {self.max_wall_sec:.1f}s")
        if ch >= self.max_core_hours:
            raise BudgetExceeded(
                f"Core-hour budget exceeded at {where}: {ch:.3f} core-h >= {self.max_core_hours:.3f} core-h "
                f"(wall={el:.1f}s, workers={self.workers})"
            )


# =============================================================================
# 3GPP TR 38.803 Phase-Noise PSD & Generator (verbatim from runner-k 74fd2016e)
# =============================================================================

def tr38803_bs_61112_ssb_psd_linear(f_hz: np.ndarray, fc_ghz: float = 28.0) -> np.ndarray:
    """3GPP TR 38.803 §6.1.11.2 Eqs. (6.1.11.2-1..3) & Table 6.1.11.2-1 Model 2 (BS, GaAs-based, Loop BW = 112 kHz)."""
    f = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    fc_hz = fc_ghz * 1e9

    def comp(fom: float, fz: float, p_mw: float, k: int) -> np.ndarray:
        psd0 = fom + 20.0 * math.log10(fc_hz) - 10.0 * math.log10(p_mw)
        num = 1.0 if math.isinf(fz) else (1.0 + (f / fz) ** k)
        return (10.0 ** (psd0 / 10.0)) * num / (1.0 + (f ** k))

    s_in = comp(-240.0, float("inf"), 10.0, 2) + comp(-245.0, 1.0e4, 20.0, 1)
    s_out = comp(-187.0, 8.0e6, 50.0, 2) + comp(-130.0, float("inf"), 50.0, 3)
    return np.where(f <= 112e3, s_in, s_out)


def tr38803_ue_6110_ssb_psd_linear(f_hz: np.ndarray, fc_ghz: float = 28.0) -> np.ndarray:
    """3GPP TR 38.803 §6.1.10 Table 6.1.10-1 (29.55 GHz RX/UE fit scaled to fc_ghz)."""
    f_s = np.maximum(np.abs(np.asarray(f_hz, dtype=np.float64)), 1.0)
    psd0_db = 32.0 + 20.0 * math.log10(fc_ghz / 29.55)
    fz = (3e3, 550e3, 280e6)
    az = (2.37, 2.7, 2.53)
    fp = (1.0, 1.6e6, 30e6)
    ap = (3.3, 3.3, 1.0)
    S_db = np.full_like(f_s, psd0_db)
    for z, a in zip(fz, az):
        S_db += 10.0 * np.log10(1.0 + (f_s / z) ** a)
    for p, a in zip(fp, ap):
        S_db -= 10.0 * np.log10(1.0 + (f_s / p) ** a)
    return 10.0 ** (S_db / 10.0)


def _get_psd_fn(pn_mode: str, fc_ghz: float = 28.0):
    if pn_mode == "BS":
        return lambda f: tr38803_bs_61112_ssb_psd_linear(f, fc_ghz=fc_ghz)
    if pn_mode == "UE":
        return lambda f: tr38803_ue_6110_ssb_psd_linear(f, fc_ghz=fc_ghz)
    raise ValueError(f"No TR 38.803 PSD for pn_mode={pn_mode!r}")


_STD_K_CACHE: Dict[Tuple[str, int, float, float], Tuple[int, np.ndarray]] = {}


def synth_tr38803_phase(
    rng: np.random.Generator,
    length: int,
    fs_hz: float,
    pn_mode: str,
    fc_ghz: float = 28.0,
) -> np.ndarray:
    """Bit-for-bit identical to `k2_sbfd_pll_skirt.synth_psd_phase` with deterministic `std_k` cached."""
    key = (pn_mode, int(length), float(fs_hz), float(fc_ghz))
    cached = _STD_K_CACHE.get(key)
    if cached is None:
        L_fft = 1 << int(math.ceil(math.log2(max(length * 2, 4096))))
        freqs = np.fft.rfftfreq(L_fft, d=1.0 / fs_hz)
        S_lin = _get_psd_fn(pn_mode, fc_ghz=fc_ghz)(freqs)
        S_lin[0] = 0.0
        std_k = np.sqrt(0.5 * L_fft * fs_hz * S_lin)
        _STD_K_CACHE[key] = (L_fft, std_k)
    else:
        L_fft, std_k = cached
    Z = std_k * (rng.standard_normal(len(std_k)) + 1j * rng.standard_normal(len(std_k)))
    Z[0] = 0.0
    if L_fft % 2 == 0:
        Z[-1] = Z[-1].real * math.sqrt(2.0)
    phi_full = np.fft.irfft(Z, n=L_fft)
    return phi_full[:length] - phi_full[0]


def exact_1x_psd_prior(length_1x: int, fs_1x: float, pn_mode: str, fc_ghz: float = 28.0) -> Dict[str, Any]:
    """Exact discrete PSD integration on h05's 1x sampling grid (`fs_1x = 15.36 MHz`, `L_fft = 16384`)."""
    L_fft = 1 << int(math.ceil(math.log2(max(length_1x * 2, 4096))))
    freqs = np.fft.rfftfreq(L_fft, d=1.0 / fs_1x)
    S = _get_psd_fn(pn_mode, fc_ghz=fc_ghz)(freqs)
    S[0] = 0.0
    w_mult = np.full(len(freqs), 2.0, dtype=np.float64)
    w_mult[0] = 0.0
    if L_fft % 2 == 0:
        w_mult[-1] = 1.0
    df = fs_1x / L_fft
    Ts = 1.0 / fs_1x
    r0 = float(np.sum(w_mult * S) * df)
    r1 = float(np.sum(w_mult * np.cos(2.0 * np.pi * freqs * Ts) * S) * df)
    sig2_step_1x = float(np.sum(w_mult * (4.0 * (np.sin(np.pi * freqs * Ts) ** 2)) * S) * df)
    rho_yw = float(np.clip(r1 / max(r0, 1e-30), 0.0, 0.999999))
    sig2_ar1_innov = float(r0 * (1.0 - rho_yw ** 2))
    return {
        "pn_mode": pn_mode,
        "fc_ghz": float(fc_ghz),
        "fs_1x_hz": float(fs_1x),
        "L_fft_1x": int(L_fft),
        "r0_rad2": r0,
        "r1_rad2": r1,
        "sig2_step_1x": sig2_step_1x,
        "rho_yw": rho_yw,
        "sig2_ar1_innov": sig2_ar1_innov,
    }


# =============================================================================
# Surgical Patching of Frozen l2_h05_fd_isac_common_lo.py (exact single-match)
# =============================================================================

PATCHES: List[Tuple[str, str]] = [
    # 1. Add pn_mode, ptrs_anchor, skip_radar switches to run_shard.
    (
        "    arms_subset=None,\n):\n    # 3GPP NR FR2",
        "    arms_subset=None,\n    pn_mode=\"FREE\",\n    ptrs_anchor=None,\n    skip_radar=True,\n):\n    # 3GPP NR FR2",
    ),
    # 2. Free 8 DAFT data positions per symbol for PT-RS (205 -> 197); verbatim from ptrs_check_h05.py.
    (
        "    N_data = len(data_idx)  # 205",
        "    N_data_orig = len(data_idx)\n"
        "    if ptrs_anchor is not None:\n"
        "        freed_idx = data_idx[(np.arange(8) * N_data_orig) // 8 + N_data_orig // 16]\n"
        "        data_idx = np.setdiff1d(data_idx, freed_idx)\n"
        "    N_data = len(data_idx)  # 205",
    ),
    # 3. Equispaced puncturing (512 bits) of frozen-interleaved 13120-bit stream; verbatim from ptrs_check_h05.py.
    (
        "    n_info_bits = n_coded_bits // 2 - 6\n",
        "    n_info_bits = (N_data_orig * M * 4) // 2 - 6\n"
        "    n_mother = 2 * (n_info_bits + 6)\n"
        "    punct_keep = np.ones(n_mother, dtype=bool)\n"
        "    if n_mother > n_coded_bits:\n"
        "        n_punct = n_mother - n_coded_bits\n"
        "        punct_keep[(np.arange(n_punct) * n_mother) // n_punct + 12] = False\n"
        "    assert int(np.sum(punct_keep)) == n_coded_bits\n"
        "\n"
        "    def depunct(llr_sent):\n"
        "        full = np.zeros(n_mother)\n"
        "        full[punct_keep] = llr_sent\n"
        "        return full\n",
    ),
    (
        "    interleaver = rng_int.permutation(n_coded_bits)\n",
        "    interleaver = rng_int.permutation(n_mother)\n",
    ),
    # 4. Keep frozen pilot amplitude sqrt(N - 205).
    (
        "X_pilot_tmpl[0, :] = np.sqrt(N - N_data) *",
        "X_pilot_tmpl[0, :] = np.sqrt(N - N_data_orig) *",
    ),
    # 5. Transmit only kept (non-punctured) coded bits.
    (
        "        inter_bits = coded_bits[interleaver].reshape(N_data, M, 4)\n        sym_idx_ul",
        "        inter_bits = coded_bits[interleaver][punct_keep].reshape(N_data, M, 4)\n        sym_idx_ul",
    ),
    # 6. Phase-noise model switch for receiver priors (FREE unchanged; UE/BS use exact 1x PSD moments).
    (
        "    # Explicit receiver hardware datasheet priors (no access to true realizations or true noise floor!)\n"
        "    f3db_bs_rx_prior = f3db_bs_true * f3db_prior_scale\n"
        "    f3db_ue_rx_prior = 1.0e3 if f3db_bs_true > 0 else 0.0\n"
        "    pll_floop_rx_prior = pll_floop_hz\n"
        "    has_pn_rx_prior = (f3db_bs_rx_prior > 0.0)\n"
        "    sig2_bs_1x_rx = 4.0 * np.pi * f3db_bs_rx_prior * Ts\n"
        "    sig2_ue_1x_rx = 4.0 * np.pi * f3db_ue_rx_prior * Ts\n"
        "    sig2_ul_prior = max(sig2_bs_1x_rx + sig2_ue_1x_rx, 1e-6)\n"
        "    rho_bs_rx = float(np.exp(-2.0 * np.pi * pll_floop_rx_prior * Ts)) if pll_floop_rx_prior > 0.0 else 1.0",
        "    # Explicit receiver hardware datasheet priors (no access to true realizations or true noise floor!)\n"
        "    if pn_mode == \"FREE\":\n"
        "        f3db_bs_rx_prior = f3db_bs_true * f3db_prior_scale\n"
        "        f3db_ue_rx_prior = 1.0e3 if f3db_bs_true > 0 else 0.0\n"
        "        pll_floop_rx_prior = pll_floop_hz\n"
        "        has_pn_rx_prior = (f3db_bs_rx_prior > 0.0)\n"
        "        sig2_bs_1x_rx = 4.0 * np.pi * f3db_bs_rx_prior * Ts\n"
        "        sig2_ue_1x_rx = 4.0 * np.pi * f3db_ue_rx_prior * Ts\n"
        "        sig2_ul_prior = max(sig2_bs_1x_rx + sig2_ue_1x_rx, 1e-6)\n"
        "        rho_bs_rx = float(np.exp(-2.0 * np.pi * pll_floop_rx_prior * Ts)) if pll_floop_rx_prior > 0.0 else 1.0\n"
        "    elif pn_mode in (\"UE\", \"BS\"):\n"
        "        sig2_ue_dt_true = 4.0 * np.pi * 1.0e3 * dt\n"
        "        _mom = _H27_EXACT_1X_PSD_PRIOR(M_len, 1.0 / Ts, pn_mode, fc_ghz=28.0)\n"
        "        has_pn_rx_prior = True\n"
        "        sig2_bs_1x_rx = max(_mom[\"sig2_ar1_innov\"], 1e-8)\n"
        "        sig2_ue_1x_rx = 4.0 * np.pi * 1.0e3 * Ts\n"
        "        sig2_ul_prior = max(_mom[\"sig2_step_1x\"] + sig2_ue_1x_rx, 1e-6)\n"
        "        rho_bs_rx = _mom[\"rho_yw\"]\n"
        "    else:\n"
        "        raise ValueError(f\"Unknown pn_mode={pn_mode!r}\")",
    ),
    # 7. Keep PA residual & 12-bit ADC enabled for UE/BS regardless of f3db_bs_true.
    (
        "        if f3db_bs_true > 0:\n            raw_d3 = x_dl_4x",
        "        if (f3db_bs_true > 0) or (pn_mode != \"FREE\"):\n            raw_d3 = x_dl_4x",
    ),
    # 8. Switch shared BS LO generator (online).
    (
        "        phi_bs_4x = generate_oscillator_phase(rng, M_up, sig2_bs_dt_true, pll_floop_hz=pll_floop_hz, dt=dt)\n",
        "        if pn_mode == \"FREE\":\n"
        "            phi_bs_4x = generate_oscillator_phase(rng, M_up, sig2_bs_dt_true, pll_floop_hz=pll_floop_hz, dt=dt)\n"
        "        else:\n"
        "            phi_bs_4x = _H27_SYNTH_TR38803_PHASE(rng, M_up, 1.0 / dt, pn_mode, fc_ghz=28.0)\n",
    ),
    # 9. Switch shared BS LO generator inside CRAP offline empty-room acquisitions.
    (
        "                ph_a_4x = generate_oscillator_phase(rng_crap, M_up, sig2_bs_dt_true, pll_floop_hz=pll_floop_hz, dt=dt)\n",
        "                if pn_mode == \"FREE\":\n"
        "                    ph_a_4x = generate_oscillator_phase(rng_crap, M_up, sig2_bs_dt_true, pll_floop_hz=pll_floop_hz, dt=dt)\n"
        "                else:\n"
        "                    ph_a_4x = _H27_SYNTH_TR38803_PHASE(rng_crap, M_up, 1.0 / dt, pn_mode, fc_ghz=28.0)\n",
    ),
    # 10. PT-RS anchor machinery (no draws from main rng); verbatim from ptrs_check_h05.py.
    (
        "        Y_ul = np.array([rx_adc_lpf_decim(Y_ul_4x[r], osr=osr)[n_idx] for r in range(M_R)])\n",
        "        Y_ul = np.array([rx_adc_lpf_decim(Y_ul_4x[r], osr=osr)[n_idx] for r in range(M_R)])\n"
        "        if ptrs_anchor is not None:\n"
        "            ptrs_pos = np.arange(16, N, 32)\n"
        "            Y_ref_4x = np.zeros((M_R, M_up), dtype=complex)\n"
        "            for p_i in range(3):\n"
        "                a_p = gains_ul[p_i] * ula_steering(M_R, thetas_ul[p_i])\n"
        "                dop_u4 = np.exp(1j * 2 * np.pi * ul_dops[p_i] * (np.arange(M_up) - L_lead * osr) / (N * osr))\n"
        "                Y_ref_4x += a_p[:, None] * (shift_4x_cubic(s_ul_raw_4x * ul_scale, ul_taus_ts[p_i] * osr) * dop_u4)[None, :]\n"
        "            Y_ul_ref = np.array([rx_adc_lpf_decim(Y_ref_4x[r], osr=osr)[n_idx] for r in range(M_R)])\n"
        "            phi_tot_true = phi_ue_4x[::osr][n_idx] - phi_bs_1x[n_idx]\n"
        "            rng_ptrs = np.random.default_rng(base_seed + seed_off + tr_idx * 10007 + 555555)\n"
        "\n"
        "            def ptrs_theta_init(Y_in, phi_bs_est):\n"
        "                th = np.zeros((M, N))\n"
        "                for m in range(M):\n"
        "                    pos = m * Nsym + Ncp + ptrs_pos\n"
        "                    if ptrs_anchor == 'residual':\n"
        "                        z = np.sum(np.conj(Y_ul_ref[:, pos]) * Y_in[:, pos], axis=0) * np.exp(1j * phi_bs_est[pos])\n"
        "                        ph = np.angle(z)\n"
        "                    else:\n"
        "                        ph = phi_tot_true[pos] + phi_bs_est[pos] + rng_ptrs.normal(0.0, np.sqrt(1.0 / (2.0 * M_R * P_ul)), size=len(pos))\n"
        "                    ph = np.unwrap(ph)\n"
        "                    ph -= ph[0]\n"
        "                    th[m] = np.interp(np.arange(N), ptrs_pos, ph)\n"
        "                return th\n",
    ),
    # 11. Initialize theta_sym from PT-RS anchors before frozen GN refinement.
    (
        "                    theta_sym[m] = phi_m - prev_total_phase_sym[m]\n\n            pilot_res_list = []",
        "                    theta_sym[m] = phi_m - prev_total_phase_sym[m]\n"
        "            if ptrs_anchor is not None:\n"
        "                theta_sym = ptrs_theta_init(Y_in, phi_bs_est)\n\n"
        "            pilot_res_list = []",
    ),
    # 12. Zero-LLR depuncturing before frozen deinterleaver.
    (
        "            return llr_grid.reshape(-1)[deinterleaver], Y_ul_recon,",
        "            return depunct(llr_grid.reshape(-1))[deinterleaver], Y_ul_recon,",
    ),
    # 13. Communication-only: skip radar GLRT and diagnostic target SINR when skip_radar=True.
    (
        "            Applies the EXACT same projection (zero-Doppler FIR + optional DPSS / CRAP) to residual data\n"
        "            and candidate fractional-delay target waveforms, normalized by projected template norm!\n"
        '            """\n',
        "            Applies the EXACT same projection (zero-Doppler FIR + optional DPSS / CRAP) to residual data\n"
        "            and candidate fractional-delay target waveforms, normalized by projected template norm!\n"
        '            """\n'
        "            if skip_radar:\n"
        "                return Y_rad_res, 0.0\n",
    ),
    (
        '            """Diagnostic target SINR readout (separated cleanly from blind GLRT!)."""\n',
        '            """Diagnostic target SINR readout (separated cleanly from blind GLRT!)."""\n'
        "            if skip_radar:\n"
        "                return 0.0\n",
    ),
]

_PATCHED_MOD = None


def get_patched_l2():
    global _PATCHED_MOD
    if _PATCHED_MOD is None:
        raw_bytes = Path(l2.__file__).read_bytes()
        l2_md5 = hashlib.md5(raw_bytes).hexdigest()
        if l2_md5 != EXPECTED_L2_MD5:
            raise RuntimeError(f"Frozen l2_h05 MD5 mismatch: got {l2_md5}, expected {EXPECTED_L2_MD5}")
        src = raw_bytes.decode("utf-8")
        for idx_p, (old, new) in enumerate(PATCHES, 1):
            n_hit = src.count(old)
            if n_hit != 1:
                raise RuntimeError(f"Patch #{idx_p} matched {n_hit} times (expected 1): {old[:70]!r}")
            src = src.replace(old, new)
        mod = types.ModuleType("l2_h05_h27_patched")
        mod.__file__ = l2.__file__
        mod.__dict__["_H27_SYNTH_TR38803_PHASE"] = synth_tr38803_phase
        mod.__dict__["_H27_EXACT_1X_PSD_PRIOR"] = exact_1x_psd_prior
        exec(compile(src, "l2_h05_fd_isac_common_lo.py[h27-patched]", "exec"), mod.__dict__)
        _PATCHED_MOD = mod
    return _PATCHED_MOD


# =============================================================================
# Seed Management & Zero-Overlap Verification
# =============================================================================

def make_block_seed(base_seed: int, grade: str, snr_db: float) -> int:
    if grade == "FREE":
        return int(base_seed) + int(round(snr_db * 100))
    if base_seed in FORBIDDEN_BASES:
        raise RuntimeError(f"Forbidden base seed {base_seed} used for grade {grade}!")
    return int(base_seed) + GRADE_SEED_OFFSET[grade] + int(round(snr_db * 100))


def verify_seed_disjointness(n_tune: int = 16, n_eval: int = 120) -> Dict[str, Any]:
    """Verify strict zero overlap across UE/BS tune, UE/BS eval, and all forbidden historical seeds."""
    hist_seeds = set()
    for hb in FORBIDDEN_BASES:
        for off in [0, 1] + list(range(100, 4100, 100)):
            for m_off in (0, 5000000, 9000000):
                for tr in range(1000):
                    s = hb + off + m_off + tr * 10007
                    hist_seeds.add(s)
                    hist_seeds.add(s + 555555)
                    hist_seeds.add(s + 777777)

    buckets: Dict[str, set] = {}
    for grade in ("UE", "BS"):
        st = set()
        for snr in TUNE_SNRS:
            bs = make_block_seed(TUNE_BASE_SEED, grade, snr)
            for tr in range(n_tune):
                s = bs + tr * 10007
                st.update((s, s + 555555, s + 777777))
        buckets[f"{grade}_tune"] = st

        se = set()
        for snr in EVAL_SNRS:
            bs = make_block_seed(EVAL_BASE_SEED, grade, snr)
            for tr in range(n_eval):
                s = bs + tr * 10007
                se.update((s, s + 555555, s + 777777))
        buckets[f"{grade}_eval"] = se

    names = list(buckets.keys())
    for name, sset in buckets.items():
        inter_h = sset & hist_seeds
        if inter_h:
            raise RuntimeError(f"Seed overlap between {name} and forbidden historical seeds: {len(inter_h)}")
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            inter = buckets[names[i]] & buckets[names[j]]
            if inter:
                raise RuntimeError(f"Seed overlap between {names[i]} and {names[j]}: {len(inter)}")
    return {
        "disjoint_verified": True,
        "bucket_sizes": {k: len(v) for k, v in buckets.items()},
        "forbidden_bases_checked": list(FORBIDDEN_BASES),
    }


# =============================================================================
# Worker Execution
# =============================================================================

def _worker_run_shard(task):
    pn_mode, snr_db, block_seed, idxs, r1_cfg, arms_subset, ptrs_anchor = task
    mod = get_patched_l2()
    res = mod.run_shard(
        "AFDM",
        15e3,
        float(snr_db),
        list(idxs),
        int(block_seed),
        dict(r1_cfg),
        mode_kind="h1",
        arms_subset=list(arms_subset),
        pn_mode=pn_mode,
        ptrs_anchor=ptrs_anchor,
        skip_radar=True,
    )
    return pn_mode, float(snr_db), ptrs_anchor, list(idxs), {"fer": res["fer"], "ber": res["ber"]}


def _collect_eval_grid(
    pool,
    n_workers: int,
    pn_mode: str,
    base_seed: int,
    snrs: Sequence[float],
    n_trials: int,
    r1_cfg: Dict[str, Any],
    arms_noptrs: Sequence[str],
    arms_ptrs: Sequence[str],
    tag: str = "",
    guard: Optional[BudgetGuard] = None,
) -> Dict[str, Dict[float, Dict[str, List[float]]]]:
    """Run paired frames across all SNRs for both no-PT-RS and +PT-RS arm groups."""
    if guard is not None:
        guard.check(f"before {tag}")
    shards = [list(range(w, n_trials, max(1, min(n_workers, n_trials)))) for w in range(max(1, min(n_workers, n_trials)))]
    shards = [s for s in shards if s]
    tasks = []
    for snr in snrs:
        bseed = make_block_seed(base_seed, pn_mode, snr)
        for sh in shards:
            if arms_noptrs:
                tasks.append((pn_mode, float(snr), bseed, sh, r1_cfg, list(arms_noptrs), None))
            if arms_ptrs:
                tasks.append((pn_mode, float(snr), bseed, sh, r1_cfg, list(arms_ptrs), "residual"))

    all_keys = list(arms_noptrs) + [f"{a}+PTRS" for a in arms_ptrs]
    out: Dict[str, Dict[float, Dict[str, List[float]]]] = {
        k: {float(s): {"fer": [0.0] * n_trials, "ber": [0.0] * n_trials} for s in snrs}
        for k in all_keys
    }
    t0 = time.time()
    n_done = 0
    it = pool.imap_unordered(_worker_run_shard, tasks) if pool is not None else (_worker_run_shard(t) for t in tasks)
    for _pm, snr_db, p_anc, idxs, res in it:
        suffix = "+PTRS" if p_anc is not None else ""
        for a in res["fer"]:
            akey = a + suffix
            for j, ti in enumerate(idxs):
                out[akey][snr_db]["fer"][ti] = float(res["fer"][a][j])
                out[akey][snr_db]["ber"][ti] = float(res["ber"][a][j])
        n_done += 1
        if guard is not None:
            guard.check(f"during {tag} ({n_done}/{len(tasks)})")
        if tag and (n_done % max(1, len(tasks) // 8) == 0 or n_done == len(tasks)):
            ch_s = f", {guard.allocated_core_hours():.2f} core-h" if guard is not None else ""
            print(f"[{tag}] {n_done}/{len(tasks)} shards done ({time.time() - t0:.1f}s{ch_s})", flush=True)
    return out


# =============================================================================
# Pre-Registered Readout & Verdict Logic (Claude 2026-12-07 table verbatim)
# =============================================================================

def interp_snr_at_fer(
    snr_grid: Sequence[float],
    err_counts: Sequence[float],
    n_frames: int,
    target_fer: float = 0.10,
) -> Tuple[Optional[float], str, bool]:
    """Log10(FER) linear interpolation at the first adjacent crossing (`fers_raw[i] > target_fer >= fers_raw[i+1]`).

    0 error frames is treated as 0.5/N. Returns `(snr_db, status, non_monotone_rebound)` where `status` is:
      - 'crossed'              : genuine adjacent crossing found (even if a higher SNR rebounds > 0.10, flagged).
      - 'already_below_at_min' : raw FER already <= target at lowest SNR point.
      - 'never_reached'        : raw FER > target at ALL SNR points in the grid.
    """
    snrs = np.asarray(snr_grid, dtype=np.float64)
    errs = np.asarray(err_counts, dtype=np.float64)
    fers_raw = errs / float(n_frames)
    fers_eff = np.maximum(errs, 0.5) / float(n_frames)

    if len(snrs) < 2:
        return None, "invalid_grid", False
    if float(fers_raw[0]) <= target_fer:
        return None, "already_below_at_min", False
    if bool(np.all(fers_raw > target_fer)):
        return None, "never_reached", False

    # Guaranteed to exist because fers_raw[0] > target_fer and min(fers_raw) <= target_fer.
    cross_idx = None
    for i in range(len(snrs) - 1):
        if fers_raw[i] > target_fer >= fers_raw[i + 1]:
            cross_idx = i
            break
    assert cross_idx is not None
    rebound = bool(np.any(fers_raw[cross_idx + 1 :] > target_fer))

    f0 = math.log10(float(fers_eff[cross_idx]))
    f1 = math.log10(float(fers_eff[cross_idx + 1]))
    ft = math.log10(target_fer)
    if abs(f1 - f0) < 1e-12:
        return float(snrs[cross_idx + 1]), "crossed", rebound
    w = (ft - f0) / (f1 - f0)
    return float(snrs[cross_idx] + w * (snrs[cross_idx + 1] - snrs[cross_idx])), "crossed", rebound


def _order_stat_ci95(values: Sequence[float]) -> Tuple[float, float]:
    """Exact order-statistic 95% interval on extended reals (handles +-inf cleanly, never produces NaN)."""
    k = len(values)
    if k == 0:
        return float("nan"), float("nan")
    svals = sorted(values)
    idx_lo = max(0, min(k - 1, int(math.floor(0.025 * (k - 1)))))
    idx_hi = max(0, min(k - 1, int(math.ceil(0.975 * (k - 1)))))
    return float(svals[idx_lo]), float(svals[idx_hi])


def _serialize_ext_float(v: float) -> Any:
    if math.isnan(v):
        return None
    if math.isinf(v):
        return "inf" if v > 0 else "-inf"
    return float(v)


def evaluate_grade_readout(
    grade: str,
    snr_grid: Sequence[float],
    arm_data: Dict[str, Dict[float, Dict[str, List[float]]]],
    steelman_4_arms: Sequence[str],
    n_boot: int = 4000,
    boot_seed: int = DEFAULT_BOOT_SEED,
    ber_means_override: Optional[Dict[str, Dict[float, float]]] = None,
) -> Dict[str, Any]:
    """Implements Claude's 2026-12-07 readout table verbatim, with validity gate checked first."""
    snrs = [float(s) for s in snr_grid]
    sm4 = list(steelman_4_arms)
    assert len(sm4) == 4, f"Expected 4 FD steelman arms, got {sm4}"
    n_frames = len(arm_data[PROP_ARM][snrs[0]]["fer"])
    all_eval_arms = [PROP_ARM, U_ARM, f"{HD_ARM}+PTRS"] + sm4
    for a in all_eval_arms:
        for s in snrs:
            assert len(arm_data[a][s]["fer"]) == n_frames

    curves: Dict[str, Any] = {}
    err_prop: List[int] = []
    err_u: List[int] = []
    err_hd: List[int] = []
    err_best_sm: List[int] = []
    best_sm_per_snr: Dict[str, str] = {}
    raw_ber_means: Dict[str, Dict[str, float]] = {a: {} for a in all_eval_arms}

    for s in snrs:
        skey = f"{s:.0f}dB"
        for a in all_eval_arms:
            if ber_means_override is not None:
                raw_ber_means[a][skey] = float(ber_means_override[a][s])
            else:
                raw_ber_means[a][skey] = float(np.mean(arm_data[a][s]["ber"]))

        ep = int(round(sum(arm_data[PROP_ARM][s]["fer"])))
        eu = int(round(sum(arm_data[U_ARM][s]["fer"])))
        eh = int(round(sum(arm_data[f"{HD_ARM}+PTRS"][s]["fer"])))
        sm_errs = {a: int(round(sum(arm_data[a][s]["fer"]))) for a in sm4}
        sm_bers = {a: raw_ber_means[a][skey] for a in sm4}
        best_a = min(sm4, key=lambda a: (sm_errs[a], sm_bers[a], a))
        eb = sm_errs[best_a]
        err_prop.append(ep)
        err_u.append(eu)
        err_hd.append(eh)
        err_best_sm.append(eb)
        best_sm_per_snr[skey] = best_a
        curves[skey] = {
            "n_frames": n_frames,
            "Prop_err": ep,
            "Prop_fer": ep / n_frames,
            "U_err": eu,
            "U_fer": eu / n_frames,
            "HD_PTRS_err": eh,
            "HD_PTRS_fer": eh / n_frames,
            "best_sm_arm": best_a,
            "best_sm_err": eb,
            "best_sm_fer": eb / n_frames,
            "steelmen_err": sm_errs,
            "steelmen_fer": {a: sm_errs[a] / n_frames for a in sm4},
        }

    snr01_prop, st_prop, reb_prop = interp_snr_at_fer(snrs, err_prop, n_frames, 0.10)
    snr01_u, st_u, reb_u = interp_snr_at_fer(snrs, err_u, n_frames, 0.10)
    snr01_hd, st_hd, reb_hd = interp_snr_at_fer(snrs, err_hd, n_frames, 0.10)
    snr01_best_sm, st_best_sm, reb_best_sm = interp_snr_at_fer(snrs, err_best_sm, n_frames, 0.10)

    # Validity gate FIRST (applies uniformly to both dB and ratio branches):
    valid = True
    invalid_reasons: List[str] = []
    u_minus_best_sm_db: Optional[float] = None
    if st_u == "never_reached":
        valid = False
        invalid_reasons.append("U (Oracle_GenieBSLO) never reached FER <= 0.10 within 1..23 dB")
    elif st_u == "already_below_at_min":
        valid = False
        invalid_reasons.append("U (Oracle_GenieBSLO) already <= 0.10 at lowest SNR (unbracketed)")
    if st_best_sm == "already_below_at_min":
        valid = False
        invalid_reasons.append("best_steelman already <= 0.10 at lowest SNR (unbracketed)")
    if st_prop == "already_below_at_min":
        valid = False
        invalid_reasons.append("Prop already <= 0.10 at lowest SNR (unbracketed)")
    if st_u == "crossed" and st_best_sm == "crossed":
        assert snr01_u is not None and snr01_best_sm is not None
        u_minus_best_sm_db = float(snr01_u - snr01_best_sm)
        if u_minus_best_sm_db >= 0.3 - 1e-9:
            valid = False
            invalid_reasons.append(
                f"U is worse than best_steelman by {u_minus_best_sm_db:+.3f} dB (>= 0.3 dB threshold)"
            )

    prop_minus_u_db: Optional[float] = None
    u_minus_prop_db: Optional[float] = None
    if st_u == "crossed" and st_prop == "crossed":
        assert snr01_u is not None and snr01_prop is not None
        prop_minus_u_db = float(snr01_prop - snr01_u)
        u_minus_prop_db = float(snr01_u - snr01_prop)

    prop_mat = np.array([arm_data[PROP_ARM][s]["fer"] for s in snrs], dtype=np.float64)
    sm_mats = [np.array([arm_data[a][s]["fer"] for s in snrs], dtype=np.float64) for a in sm4]

    rng_b = np.random.default_rng(boot_seed + (0 if grade == "UE" else 101))
    n_snrs = len(snrs)
    snr_max = float(snrs[-1])

    out: Dict[str, Any] = {
        "grade": grade,
        "n_frames": n_frames,
        "n_boot": int(n_boot),
        "boot_seed": int(boot_seed),
        "snr_grid_db": snrs,
        "steelman_4_arms": sm4,
        "best_sm_per_snr": best_sm_per_snr,
        "curves": curves,
        "raw_ber_means": raw_ber_means,
        "snr_at_fer_0.1": {
            "Prop": {"value_db": snr01_prop, "status": st_prop, "non_monotone_rebound": reb_prop},
            "best_steelman": {"value_db": snr01_best_sm, "status": st_best_sm, "non_monotone_rebound": reb_best_sm},
            "U": {"value_db": snr01_u, "status": st_u, "non_monotone_rebound": reb_u},
            "HD_PTRS": {"value_db": snr01_hd, "status": st_hd, "non_monotone_rebound": reb_hd},
        },
        "validity": {
            "valid": valid,
            "invalid_reasons": invalid_reasons,
            "u_minus_best_sm_db": u_minus_best_sm_db,
            "prop_minus_u_db": prop_minus_u_db,
            "u_minus_prop_db": u_minus_prop_db,
            "hd_ptrs_snr01_db": snr01_hd,
        },
    }

    if not valid:
        out["readout_mode"] = "invalid"
        out["verdict"] = "判读作废"
        out["verdict_reason"] = "; ".join(invalid_reasons)
        return out

    # Branch 1: Best steelman reaches <= 0.10 within 23 dB -> dB margin mode
    if st_best_sm == "crossed":
        assert snr01_best_sm is not None
        out["readout_mode"] = "snr_at_fer_0.1_db"
        if st_prop == "never_reached":
            out["margin_db"] = None
            out["margin_ci95_db"] = [None, None]
            out["verdict"] = "余量不在"
            out["verdict_reason"] = "Prop never reached FER <= 0.10 while best_steelman did (Prop worse)"
            return out

        assert snr01_prop is not None
        margin_db = float(snr01_best_sm - snr01_prop)
        # Paired bootstrap with frozen conservative censoring rules (no NaN ever):
        #   - Both crossed: exact diff = sb - sp
        #   - Prop crossed & best_SM never_reached (> snr_max): conservative finite lower bound (snr_max - sp)
        #     for CI lower bound, +inf for CI upper bound
        #   - best_SM crossed & Prop never_reached (> snr_max): -inf for CI lower bound,
        #     conservative finite upper bound (sb - snr_max) for CI upper bound
        #   - Both never_reached or left-unbracketed: excluded from order stats (counted in diagnostics)
        b_for_lo: List[float] = []
        b_for_hi: List[float] = []
        n_both_crossed = 0
        n_sm_unreached = 0
        n_prop_unreached = 0
        n_unusable = 0
        for _ in range(n_boot):
            idx_b = rng_b.integers(0, n_frames, size=(n_snrs, n_frames))
            rows = np.arange(n_snrs)[:, None]
            ep_b = np.sum(prop_mat[rows, idx_b], axis=1)
            eb_b = np.min(np.stack([np.sum(m[rows, idx_b], axis=1) for m in sm_mats], axis=0), axis=0)
            sp_b, stp_b, _ = interp_snr_at_fer(snrs, ep_b, n_frames, 0.10)
            sb_b, stb_b, _ = interp_snr_at_fer(snrs, eb_b, n_frames, 0.10)
            if stp_b == "crossed" and stb_b == "crossed":
                dv = float(sb_b - sp_b)  # type: ignore[operator]
                b_for_lo.append(dv)
                b_for_hi.append(dv)
                n_both_crossed += 1
            elif stp_b == "crossed" and stb_b == "never_reached":
                b_for_lo.append(float(snr_max - sp_b))  # type: ignore[operator]
                b_for_hi.append(float("inf"))
                n_sm_unreached += 1
            elif stp_b == "never_reached" and stb_b == "crossed":
                b_for_lo.append(float("-inf"))
                b_for_hi.append(float(sb_b - snr_max))  # type: ignore[operator]
                n_prop_unreached += 1
            else:
                n_unusable += 1

        if len(b_for_lo) < int(0.95 * n_boot):
            ci_lo = float("nan")
            ci_hi = float("nan")
        else:
            ci_lo, _ = _order_stat_ci95(b_for_lo)
            _, ci_hi = _order_stat_ci95(b_for_hi)

        out["margin_db"] = margin_db
        out["margin_ci95_db"] = [_serialize_ext_float(ci_lo), _serialize_ext_float(ci_hi)]
        out["bootstrap_diag"] = {
            "n_boot": n_boot,
            "n_both_crossed": n_both_crossed,
            "n_sm_unreached_right_censored": n_sm_unreached,
            "n_prop_unreached_right_censored": n_prop_unreached,
            "n_unusable": n_unusable,
        }

        if margin_db < 0.5 - 1e-9:
            verdict = "余量不在"
            reason = f"margin={margin_db:+.3f} dB < 0.5 dB"
        elif (margin_db >= 1.0 - 1e-9) and (not math.isnan(ci_lo)) and (ci_lo >= 0.5 - 1e-9):
            verdict = "余量在"
            reason = f"margin={margin_db:+.3f} dB >= 1.0 dB and CI95_lo={ci_lo:+.3f} dB >= 0.5 dB"
        else:
            verdict = "其间"
            reason = f"margin={margin_db:+.3f} dB, CI95_lo={ci_lo} dB (neither >=1.0&lo>=0.5 nor <0.5)"

        out["verdict"] = verdict
        out["verdict_reason"] = reason
        return out

    # Branch 2: Best steelman never reaches <= 0.10 within 23 dB -> Top-2 SNR FER ratio mode (21, 23 dB)
    assert st_best_sm == "never_reached"
    out["readout_mode"] = "top2_fer_ratio"
    top2_indices = [len(snrs) - 2, len(snrs) - 1]
    top2_res: Dict[str, Any] = {}
    pass_all2 = True
    absent_all2 = True

    for idx_s in top2_indices:
        s = snrs[idx_s]
        skey = f"{s:.0f}dB"
        ep = err_prop[idx_s]
        eb = err_best_sm[idx_s]
        ratio_pt = float(eb) / max(float(ep), 0.5)
        idx_b = rng_b.integers(0, n_frames, size=(n_boot, n_frames))
        ep_b = np.sum(prop_mat[idx_s][idx_b], axis=1)
        eb_b = np.min(np.stack([np.sum(m[idx_s][idx_b], axis=1) for m in sm_mats], axis=0), axis=0)
        ratios_b = eb_b / np.maximum(ep_b, 0.5)
        ci_lo = float(np.percentile(ratios_b, 2.5))
        ci_hi = float(np.percentile(ratios_b, 97.5))

        best_a_idx = sm4.index(best_sm_per_snr[skey])
        eb_fix_b = np.sum(sm_mats[best_a_idx][idx_s][idx_b], axis=1)
        ratios_fix_b = eb_fix_b / np.maximum(ep_b, 0.5)
        ci_fix = [float(np.percentile(ratios_fix_b, 2.5)), float(np.percentile(ratios_fix_b, 97.5))]

        pt_in = (ratio_pt >= 2.5 - 1e-9) and (ci_lo >= 2.0 - 1e-9)
        pt_absent = ratio_pt < 1.5 - 1e-9
        pass_all2 = pass_all2 and pt_in
        absent_all2 = absent_all2 and pt_absent

        top2_res[skey] = {
            "best_sm_arm": best_sm_per_snr[skey],
            "best_sm_err": eb,
            "best_sm_fer": eb / n_frames,
            "prop_err": ep,
            "prop_fer": ep / n_frames,
            "zero_prop_error_floor_used": bool(ep == 0),
            "ratio_point": ratio_pt,
            "ratio_ci95_envelope": [ci_lo, ci_hi],
            "ratio_ci95_fixed_best": ci_fix,
            "point_meets_margin_present": bool(pt_in),
            "point_meets_margin_absent": bool(pt_absent),
        }

    out["top2_ratio"] = top2_res
    if pass_all2:
        verdict = "余量在"
        reason = "Both top-2 SNRs (21 & 23 dB) satisfy ratio >= 2.5x and CI95_lo >= 2.0x"
    elif absent_all2:
        verdict = "余量不在"
        reason = "Both top-2 SNRs (21 & 23 dB) have ratio < 1.5x"
    else:
        verdict = "其间"
        reason = "Top-2 SNRs fall between >=2.5x&lo>=2.0x (both) and <1.5x (both)"

    out["verdict"] = verdict
    out["verdict_reason"] = reason
    return out


# =============================================================================
# Core Phases: Smoke, Tune (with full R1 boundary expansion), Eval, Readout
# =============================================================================

def run_smoke_phase(workers: int, out_json: str, guard: Optional[BudgetGuard] = None) -> Dict[str, Any]:
    """Bit-exact reproduction gate on FREE grade (dev base 20261220, n=64)."""
    t0 = time.time()
    if guard is not None:
        guard.check("smoke start")
    get_patched_l2()
    r1_path = os.path.join(L2_DIR, "r1_h05_frozen_config.json")
    r1_md5 = hashlib.md5(Path(r1_path).read_bytes()).hexdigest()
    if r1_md5 != EXPECTED_R1_MD5:
        raise RuntimeError(f"Frozen r1 config MD5 mismatch: {r1_md5} != {EXPECTED_R1_MD5}")
    r1_cfg = json.loads(Path(r1_path).read_text())["frozen_r1_cfg"]

    dev_ref = json.loads(Path(os.path.join(L2_DIR, "l2_h05_dev_summary.json")).read_text())
    ptrs_ref = json.loads(Path(os.path.join(R25_DIR, "ptrs_check_h05_summary.json")).read_text())

    n_trials = 64
    ctx = mp.get_context("fork")
    with ctx.Pool(workers) as pool:
        res_ptrs = _collect_eval_grid(
            pool, workers, "FREE", DEV_BASE_SEED, [17.0, 19.0], n_trials, r1_cfg,
            arms_noptrs=[PROP_ARM],
            arms_ptrs=FD_STEELMEN + [HD_ARM],
            tag="smoke-ptrs",
            guard=guard,
        )
        res_dev = _collect_eval_grid(
            pool, workers, "FREE", DEV_BASE_SEED, [16.0, 19.0], n_trials, r1_cfg,
            arms_noptrs=[PROP_ARM, U_ARM] + FD_STEELMEN,
            arms_ptrs=[],
            tag="smoke-dev",
            guard=guard,
        )

    mismatches = []
    checks_ptrs: Dict[str, Any] = {}
    for snr in (17.0, 19.0):
        skey = f"snr{int(snr)}"
        blk_ref = ptrs_ref["blocks"][skey]
        exp_prop = int(round(blk_ref["prop_fer_unchanged"] * n_trials))
        got_prop = int(round(sum(res_ptrs[PROP_ARM][snr]["fer"])))
        entry: Dict[str, Any] = {"Prop_noPTRS": {"got": got_prop, "expected": exp_prop, "match": got_prop == exp_prop}}
        if got_prop != exp_prop:
            mismatches.append(f"ptrs {skey} Prop: got {got_prop} != exp {exp_prop}")
        for a in FD_STEELMEN + [HD_ARM]:
            exp_e = int(round(blk_ref["modes"]["residual"]["arms"][a]["fer"] * n_trials))
            got_e = int(round(sum(res_ptrs[f"{a}+PTRS"][snr]["fer"])))
            entry[f"{a}+PTRS"] = {"got": got_e, "expected": exp_e, "match": got_e == exp_e}
            if got_e != exp_e:
                mismatches.append(f"ptrs {skey} {a}+PTRS: got {got_e} != exp {exp_e}")
        checks_ptrs[skey] = entry

    checks_dev: Dict[str, Any] = {}
    for snr in (16.0, 19.0):
        skey = f"afdm_15khz_snr{int(snr)}"
        blk_ref = dev_ref["blocks"][skey]["arms"]
        entry = {}
        for a in [PROP_ARM, U_ARM] + FD_STEELMEN:
            exp_e = int(round(blk_ref[a]["fer_mean"] * n_trials))
            got_e = int(round(sum(res_dev[a][snr]["fer"])))
            entry[a] = {"got": got_e, "expected": exp_e, "match": got_e == exp_e}
            if got_e != exp_e:
                mismatches.append(f"dev {skey} {a}: got {got_e} != exp {exp_e}")
        checks_dev[skey] = entry

    report = {
        "_argv": sys.argv,
        "_config": {"workers": workers, "out_json": out_json},
        "_python": sys.executable,
        "_frozen_l2_md5": EXPECTED_L2_MD5,
        "_r1_cfg_md5": r1_md5,
        "_runner_k_commit": RUNNER_K_COMMIT,
        "dev_base_seed": DEV_BASE_SEED,
        "n_trials": n_trials,
        "reference_files": [
            "ideas/r25/ptrs_check_h05_summary.json (17 & 19 dB)",
            "ideas/l2/l2_h05_dev_summary.json (16 & 19 dB)",
        ],
        "checks_ptrs_check_h05": checks_ptrs,
        "checks_l2_h05_dev": checks_dev,
        "mismatches": mismatches,
        "SMOKE_PASS": len(mismatches) == 0,
        "wall_sec": round(time.time() - t0, 2),
    }
    Path(out_json).write_text(json.dumps(report, indent=2))
    print(json.dumps({"SMOKE_PASS": report["SMOKE_PASS"], "mismatches": mismatches, "wall_sec": report["wall_sec"]}, indent=2), flush=True)
    if not report["SMOKE_PASS"]:
        raise SystemExit(f"SMOKE FAILED with {len(mismatches)} mismatches — stopping per protocol!")
    return report


def _mean_fer_ber(res_grid: Dict[str, Dict[float, Dict[str, List[float]]]], arm: str, snrs: Sequence[float]) -> Tuple[float, float]:
    fers = [v for s in snrs for v in res_grid[arm][float(s)]["fer"]]
    bers = [v for s in snrs for v in res_grid[arm][float(s)]["ber"]]
    return float(np.mean(fers)), float(np.mean(bers))


def _sweep_with_full_boundary_expansion(
    eval_fn,
    init_values: Sequence[float],
    low_expand_steps: Sequence[float],
    high_expand_steps: Sequence[float],
    cast_fn,
) -> Tuple[Any, Dict[str, Dict[str, float]], Dict[str, Any]]:
    """Evaluate `init_values` and keep stepping outward whenever best sits on an unexhausted boundary."""
    sw: Dict[str, Dict[str, float]] = {}
    tested: List[Any] = []

    def _run_val(v):
        cv = cast_fn(v)
        ks = str(cv)
        if ks not in sw:
            f_v, b_v = eval_fn(cv)
            sw[ks] = {"mean_fer": f_v, "mean_ber": b_v}
            tested.append(cv)

    for v in init_values:
        _run_val(v)

    low_iter = iter(low_expand_steps)
    high_iter = iter(high_expand_steps)
    low_exhausted = len(low_expand_steps) == 0
    high_exhausted = len(high_expand_steps) == 0

    while True:
        best_k = min(sw, key=lambda k: (sw[k]["mean_fer"], sw[k]["mean_ber"], cast_fn(k)))
        best_v = cast_fn(best_k)
        lo_v = min(tested)
        hi_v = max(tested)
        if best_v == lo_v and not low_exhausted:
            nxt = next(low_iter, None)
            if nxt is None:
                low_exhausted = True
                break
            _run_val(nxt)
            continue
        if best_v == hi_v and not high_exhausted:
            nxt = next(high_iter, None)
            if nxt is None:
                high_exhausted = True
                break
            _run_val(nxt)
            continue
        break

    best_k = min(sw, key=lambda k: (sw[k]["mean_fer"], sw[k]["mean_ber"], cast_fn(k)))
    best_v = cast_fn(best_k)
    meta = {
        "best_value": best_v,
        "min_tested": min(tested),
        "max_tested": max(tested),
        "is_interior": bool(min(tested) < best_v < max(tested)),
        "hit_declared_domain_boundary": bool((best_v == min(tested) and low_exhausted) or (best_v == max(tested) and high_exhausted)),
    }
    return best_v, sw, meta


def _tune_single_grade(pool, n_workers: int, grade: str, n_tune: int, guard: Optional[BudgetGuard] = None) -> Dict[str, Any]:
    """Paired R1 hyperparameter sweep for all 6 FD steelmen on `TUNE_BASE_SEED`, selecting Top-2."""
    t0 = time.time()
    r1_cfg = dict(l2.DEFAULT_R1_CFG)
    r1_cfg["dpss_rank"] = 1
    sweep_log: Dict[str, Any] = {}
    boundary_meta: Dict[str, Any] = {}
    best_scores: Dict[str, Dict[str, float]] = {}

    def eval_arm_cfg(arm: str, cfg: Dict[str, Any], label: str) -> Tuple[float, float]:
        g = _collect_eval_grid(
            pool, n_workers, grade, TUNE_BASE_SEED, TUNE_SNRS, n_tune, cfg,
            arms_noptrs=[arm], arms_ptrs=[], tag="", guard=guard,
        )
        fer_m, ber_m = _mean_fer_ber(g, arm, TUNE_SNRS)
        print(f"  [tune {grade}] {label}: mean_FER={fer_m:.4f}, mean_BER={ber_m:.5f}", flush=True)
        return fer_m, ber_m

    # 1. LinSIC_DPSS_TridiagUL (no comm-side tunable knobs)
    f_lin, b_lin = eval_arm_cfg("LinSIC_DPSS_TridiagUL", r1_cfg, "LinSIC_DPSS_TridiagUL")
    best_scores["LinSIC_DPSS_TridiagUL"] = {"mean_fer": f_lin, "mean_ber": b_lin}
    sweep_log["LinSIC_DPSS_TridiagUL"] = {"default": {"mean_fer": f_lin, "mean_ber": b_lin}}

    # 2. CRAP_Subspace_TridiagUL: non-trivial ranks within declared domain [1, 64]
    best_rc, crap_sw, crap_meta = _sweep_with_full_boundary_expansion(
        lambda rc: eval_arm_cfg("CRAP_Subspace_TridiagUL", dict(r1_cfg, crap_rank=rc), f"CRAP r={rc}"),
        CRAP_RANK_INIT, CRAP_RANK_LOW_EXPAND, (), int,
    )
    r1_cfg["crap_rank"] = int(best_rc)
    best_scores["CRAP_Subspace_TridiagUL"] = crap_sw[str(best_rc)]
    sweep_log["CRAP_Subspace_TridiagUL"] = crap_sw
    boundary_meta["crap_rank"] = crap_meta

    # 3. Shehata17_TDWiener_R3: binary {False, True}
    sh_sw = {}
    for fl in (False, True):
        f_v, b_v = eval_arm_cfg("Shehata17_TDWiener_R3", dict(r1_cfg, shehata_transfer_ul=fl), f"Shehata17 ul_tr={fl}")
        sh_sw[str(fl)] = {"mean_fer": f_v, "mean_ber": b_v}
    best_sh = min(sh_sw, key=lambda k: (sh_sw[k]["mean_fer"], sh_sw[k]["mean_ber"], k))
    r1_cfg["shehata_transfer_ul"] = (best_sh == "True")
    best_scores["Shehata17_TDWiener_R3"] = sh_sw[best_sh]
    sweep_log["Shehata17_TDWiener_R3"] = sh_sw

    # 4. LiMasmoudi18_JointBEM: binary {False, True}
    lm_sw = {}
    for fl in (False, True):
        f_v, b_v = eval_arm_cfg("LiMasmoudi18_JointBEM", dict(r1_cfg, limasmoudi_transfer_ul=fl), f"LiMasmoudi18 ul_tr={fl}")
        lm_sw[str(fl)] = {"mean_fer": f_v, "mean_ber": b_v}
    best_lm = min(lm_sw, key=lambda k: (lm_sw[k]["mean_fer"], lm_sw[k]["mean_ber"], k))
    r1_cfg["limasmoudi_transfer_ul"] = (best_lm == "True")
    best_scores["LiMasmoudi18_JointBEM"] = lm_sw[best_lm]
    sweep_log["LiMasmoudi18_JointBEM"] = lm_sw

    # 5. Keskin_DomTap_TridiagUL: damping within declared domain [0.10, 1.50]
    best_dom, dom_sw, dom_meta = _sweep_with_full_boundary_expansion(
        lambda dmp: eval_arm_cfg("Keskin_DomTap_TridiagUL", dict(r1_cfg, keskin_dom_damp=dmp), f"Keskin_DomTap damp={dmp}"),
        DOM_DAMP_INIT, DOM_DAMP_LOW_STEPS, DOM_DAMP_HIGH_STEPS, float,
    )
    r1_cfg["keskin_dom_damp"] = float(best_dom)
    best_scores["Keskin_DomTap_TridiagUL"] = dom_sw[str(best_dom)]
    sweep_log["Keskin_DomTap_TridiagUL"] = dom_sw
    boundary_meta["keskin_dom_damp"] = dom_meta

    # 6. Keskin_IndepMulti_R3: transfer_ul -> k in [1, 26] -> damp in [0.10, 1.50]
    ki_tr_sw = {}
    for fl in (False, True):
        f_v, b_v = eval_arm_cfg(
            "Keskin_IndepMulti_R3",
            dict(r1_cfg, keskin_ind_transfer_ul=fl, keskin_ind_k=8, keskin_ind_damp=0.85),
            f"Keskin_IndepMulti ul_tr={fl}",
        )
        ki_tr_sw[str(fl)] = {"mean_fer": f_v, "mean_ber": b_v}
    best_ki_tr = min(ki_tr_sw, key=lambda k: (ki_tr_sw[k]["mean_fer"], ki_tr_sw[k]["mean_ber"], k))
    r1_cfg["keskin_ind_transfer_ul"] = (best_ki_tr == "True")

    best_ki_k, ki_k_sw, ki_k_meta = _sweep_with_full_boundary_expansion(
        lambda ki: eval_arm_cfg("Keskin_IndepMulti_R3", dict(r1_cfg, keskin_ind_k=ki, keskin_ind_damp=0.85), f"Keskin_IndepMulti k={ki}"),
        KESKIN_IND_K_INIT, KESKIN_IND_K_LOW_EXPAND, (), int,
    )
    r1_cfg["keskin_ind_k"] = int(best_ki_k)
    boundary_meta["keskin_ind_k"] = ki_k_meta

    best_ki_d, ki_d_sw, ki_d_meta = _sweep_with_full_boundary_expansion(
        lambda dmp: eval_arm_cfg("Keskin_IndepMulti_R3", dict(r1_cfg, keskin_ind_damp=dmp), f"Keskin_IndepMulti damp={dmp}"),
        IND_DAMP_INIT, IND_DAMP_LOW_STEPS, IND_DAMP_HIGH_STEPS, float,
    )
    r1_cfg["keskin_ind_damp"] = float(best_ki_d)
    best_scores["Keskin_IndepMulti_R3"] = ki_d_sw[str(best_ki_d)]
    sweep_log["Keskin_IndepMulti_R3"] = {"transfer_ul": ki_tr_sw, "k": ki_k_sw, "damp": ki_d_sw}
    boundary_meta["keskin_ind_damp"] = ki_d_meta

    ranked = sorted(FD_STEELMEN, key=lambda a: (best_scores[a]["mean_fer"], best_scores[a]["mean_ber"], a))
    top2 = ranked[:2]
    print(f"[tune {grade} DONE in {time.time() - t0:.1f}s] ranked={ranked} -> top2={top2}", flush=True)
    return {
        "grade": grade,
        "psd_prior_1x": exact_1x_psd_prior(5184, 15.36e6, grade, 28.0),
        "tune_base_seed": TUNE_BASE_SEED,
        "tune_block_seeds": {f"{s:.0f}dB": make_block_seed(TUNE_BASE_SEED, grade, s) for s in TUNE_SNRS},
        "n_tune": n_tune,
        "tune_snrs": list(TUNE_SNRS),
        "frozen_r1_cfg": r1_cfg,
        "boundary_meta": boundary_meta,
        "steelman_best_scores": best_scores,
        "ranked_steelmen": ranked,
        "top2_steelmen": top2,
        "sweep_log": sweep_log,
        "wall_sec": round(time.time() - t0, 2),
    }


def run_tune_phase(
    workers: int, n_tune: int, grades: Sequence[str], out_json: str, guard: Optional[BudgetGuard] = None
) -> Dict[str, Any]:
    t0 = time.time()
    get_patched_l2()
    verify_seed_disjointness(n_tune=n_tune, n_eval=120)
    out_doc: Dict[str, Any] = {
        "_argv": sys.argv,
        "_config": {"workers": workers, "n_tune": n_tune, "grades": list(grades), "out_json": out_json},
        "_python": sys.executable,
        "_frozen_l2_md5": EXPECTED_L2_MD5,
        "_runner_k_commit": RUNNER_K_COMMIT,
        "tune_base_seed": TUNE_BASE_SEED,
        "n_tune": n_tune,
        "tune_snrs": list(TUNE_SNRS),
        "grades": {},
    }
    ctx = mp.get_context("fork")
    with ctx.Pool(workers) as pool:
        for grade in grades:
            out_doc["grades"][grade] = _tune_single_grade(pool, workers, grade, n_tune, guard=guard)
    out_doc["total_wall_sec"] = round(time.time() - t0, 2)
    Path(out_json).write_text(json.dumps(out_doc, indent=2))
    print(f"[tune ALL DONE in {out_doc['total_wall_sec']}s -> {out_json}]", flush=True)
    return out_doc


def run_eval_phase(
    workers: int,
    n_eval: int,
    n_boot: int,
    grades: Sequence[str],
    tune_json: str,
    out_json: str,
    guard: Optional[BudgetGuard] = None,
) -> Dict[str, Any]:
    t0 = time.time()
    get_patched_l2()
    verify_seed_disjointness(n_tune=16, n_eval=n_eval)
    tune_doc = json.loads(Path(tune_json).read_text())
    tune_md5 = hashlib.md5(Path(tune_json).read_bytes()).hexdigest()

    report: Dict[str, Any] = {
        "_argv": sys.argv,
        "_config": {
            "workers": workers,
            "n_eval": n_eval,
            "n_boot": n_boot,
            "grades": list(grades),
            "tune_json": tune_json,
            "out_json": out_json,
        },
        "_python": sys.executable,
        "_frozen_l2_md5": EXPECTED_L2_MD5,
        "_tune_json_md5": tune_md5,
        "_runner_k_commit": RUNNER_K_COMMIT,
        "eval_base_seed": EVAL_BASE_SEED,
        "n_eval": n_eval,
        "n_boot": n_boot,
        "boot_seed": DEFAULT_BOOT_SEED,
        "eval_snrs": list(EVAL_SNRS),
        "grades": {},
    }

    ctx = mp.get_context("fork")
    with ctx.Pool(workers) as pool:
        for grade in grades:
            tg = tune_doc["grades"][grade]
            r1_cfg = tg["frozen_r1_cfg"]
            top2 = list(tg["top2_steelmen"])
            arms_noptrs = [PROP_ARM, U_ARM] + top2
            arms_ptrs = top2 + [HD_ARM]
            sm4 = top2 + [f"{a}+PTRS" for a in top2]
            print(f"\n=== EVAL {grade} (top2={top2}, n_eval={n_eval}, 12 SNRs) ===", flush=True)
            t_g = time.time()
            arm_data = _collect_eval_grid(
                pool, workers, grade, EVAL_BASE_SEED, EVAL_SNRS, n_eval, r1_cfg,
                arms_noptrs=arms_noptrs, arms_ptrs=arms_ptrs, tag=f"eval-{grade}", guard=guard,
            )
            readout = evaluate_grade_readout(grade, EVAL_SNRS, arm_data, sm4, n_boot=n_boot, boot_seed=DEFAULT_BOOT_SEED)
            readout["psd_prior_1x"] = exact_1x_psd_prior(5184, 15.36e6, grade, 28.0)
            readout["frozen_r1_cfg"] = r1_cfg
            readout["top2_steelmen"] = top2
            readout["eval_block_seeds"] = {f"{s:.0f}dB": make_block_seed(EVAL_BASE_SEED, grade, s) for s in EVAL_SNRS}
            readout["wall_sec"] = round(time.time() - t_g, 2)
            readout["raw_fer_vectors"] = {
                a: {f"{s:.0f}dB": [int(round(v)) for v in arm_data[a][float(s)]["fer"]] for s in EVAL_SNRS}
                for a in ([PROP_ARM, U_ARM, f"{HD_ARM}+PTRS"] + sm4)
            }
            report["grades"][grade] = readout
            _print_grade_readout(readout)
            # Incremental save per grade so completed grade is preserved even if budget stops the next grade
            report["total_wall_sec"] = round(time.time() - t0, 2)
            Path(out_json).write_text(json.dumps(report, indent=2))

    report["total_wall_sec"] = round(time.time() - t0, 2)
    Path(out_json).write_text(json.dumps(report, indent=2))
    print(f"\n[eval ALL DONE in {report['total_wall_sec']}s -> {out_json}]", flush=True)
    return report


def _print_grade_readout(ro: Dict[str, Any]) -> None:
    print(f"\n---------------- READOUT [{ro['grade']}] (n={ro['n_frames']}, wall={ro.get('wall_sec')}s) ----------------")
    print(f"  top2 steelmen : {ro.get('top2_steelmen')} | 4 FD arms: {ro['steelman_4_arms']}")
    s01 = ro["snr_at_fer_0.1"]
    print(
        f"  SNR@0.1 (dB)  : Prop={s01['Prop']['value_db']} ({s01['Prop']['status']}) | "
        f"best_SM={s01['best_steelman']['value_db']} ({s01['best_steelman']['status']}) | "
        f"U={s01['U']['value_db']} ({s01['U']['status']}) | "
        f"HD+PTRS={s01['HD_PTRS']['value_db']} ({s01['HD_PTRS']['status']})"
    )
    val = ro["validity"]
    print(
        f"  Validity      : valid={val['valid']} | U - best_SM={val['u_minus_best_sm_db']} dB | "
        f"Prop - U={val['prop_minus_u_db']} dB | HD+PTRS={val['hd_ptrs_snr01_db']} dB"
    )
    if ro["readout_mode"] == "snr_at_fer_0.1_db":
        print(f"  Margin (dB)   : {ro.get('margin_db')} dB | 95% CI={ro.get('margin_ci95_db')} | boot={ro.get('bootstrap_diag')}")
    elif ro["readout_mode"] == "top2_fer_ratio":
        print(f"  Top-2 ratios  : {json.dumps(ro['top2_ratio'])}")
    print(f"  => VERDICT    : {ro['verdict']} ({ro['verdict_reason']})", flush=True)


def verify_readout_file(in_json: str) -> None:
    """Strictly recompute readout from saved raw_fer_vectors & raw_ber_means; exit non-zero on any drift."""
    doc = json.loads(Path(in_json).read_text())
    keys_to_check = ("readout_mode", "verdict", "best_sm_per_snr", "snr_at_fer_0.1", "validity")
    for grade, ro in doc["grades"].items():
        sm4 = ro["steelman_4_arms"]
        snrs = ro["snr_grid_db"]
        n_boot = int(ro["n_boot"])
        boot_seed = int(ro["boot_seed"])
        arm_data = {}
        ber_ovr: Dict[str, Dict[float, float]] = {}
        for a, smap in ro["raw_fer_vectors"].items():
            arm_data[a] = {}
            ber_ovr[a] = {}
            for s in snrs:
                skey = f"{float(s):.0f}dB"
                fv = [float(x) for x in smap[skey]]
                arm_data[a][float(s)] = {"fer": fv, "ber": [0.0] * len(fv)}
                ber_ovr[a][float(s)] = float(ro["raw_ber_means"][a][skey])
        ro_re = evaluate_grade_readout(
            grade, snrs, arm_data, sm4, n_boot=n_boot, boot_seed=boot_seed, ber_means_override=ber_ovr
        )
        ro_re["top2_steelmen"] = ro.get("top2_steelmen")
        ro_re["wall_sec"] = ro.get("wall_sec")
        _print_grade_readout(ro_re)

        diffs = []
        for k in keys_to_check:
            if ro.get(k) != ro_re.get(k):
                diffs.append(f"{grade}.{k}: stored={ro.get(k)!r} != recomputed={ro_re.get(k)!r}")
        for k in ("margin_db", "margin_ci95_db", "top2_ratio"):
            if k in ro or k in ro_re:
                if ro.get(k) != ro_re.get(k):
                    diffs.append(f"{grade}.{k}: stored={ro.get(k)!r} != recomputed={ro_re.get(k)!r}")
        if diffs:
            raise SystemExit("READOUT VERIFICATION FAILED:\n  " + "\n  ".join(diffs))
    print(f"[READOUT VERIFY OK] Exact recomputation match for all {len(doc['grades'])} grades in {in_json}", flush=True)


# =============================================================================
# Self-Test Suite
# =============================================================================

def cmd_self_test() -> None:
    t0 = time.time()
    get_patched_l2()
    print(f"[1/4] Patching verified against frozen l2 MD5 {EXPECTED_L2_MD5}")

    def ref_synth(rng, length, fs_hz, psd_fn):
        L_fft = 1 << int(math.ceil(math.log2(max(length * 2, 4096))))
        freqs = np.fft.rfftfreq(L_fft, d=1.0 / fs_hz)
        S_lin = psd_fn(freqs)
        S_lin[0] = 0.0
        std_k = np.sqrt(0.5 * L_fft * fs_hz * S_lin)
        Z = std_k * (rng.standard_normal(len(freqs)) + 1j * rng.standard_normal(len(freqs)))
        Z[0] = 0.0
        if L_fft % 2 == 0:
            Z[-1] = Z[-1].real * math.sqrt(2.0)
        phi_full = np.fft.irfft(Z, n=L_fft)
        return phi_full[:length] - phi_full[0]

    for pm in ("UE", "BS"):
        p_ref = ref_synth(np.random.default_rng(12345), 20736, 61.44e6, _get_psd_fn(pm, 28.0))
        p_new = synth_tr38803_phase(np.random.default_rng(12345), 20736, 61.44e6, pm, 28.0)
        assert float(np.max(np.abs(p_ref - p_new))) == 0.0, f"Mismatch on {pm}"
        mom = exact_1x_psd_prior(5184, 15.36e6, pm, 28.0)
        print(
            f"[2/4] {pm} 1x PSD prior: L_fft={mom['L_fft_1x']}, sig2_step_1x={mom['sig2_step_1x']:.6e}, "
            f"rho_yw={mom['rho_yw']:.6f}, sig2_ar1_innov={mom['sig2_ar1_innov']:.6e}, R0={mom['r0_rad2']:.6e}"
        )

    sd = verify_seed_disjointness(n_tune=16, n_eval=120)
    print(f"[3/4] Seed disjointness verified: {sd}")

    def _mk_arm_data(fer_map: Dict[str, List[int]], n: int = 120):
        d = {}
        for a, errs in fer_map.items():
            d[a] = {}
            for s, e in zip(EVAL_SNRS, errs):
                vec = [1.0] * e + [0.0] * (n - e)
                d[a][float(s)] = {"fer": vec, "ber": [0.1 * v for v in vec]}
        return d

    sm4_t = ["sm1", "sm2", "sm1+PTRS", "sm2+PTRS"]
    # 4a: dB margin present (~2.0 dB)
    r_in = evaluate_grade_readout("BS", EVAL_SNRS, _mk_arm_data({
        PROP_ARM: [120, 120, 120, 110, 50, 5, 0, 0, 0, 0, 0, 0],
        U_ARM:    [120, 120, 120, 100, 40, 3, 0, 0, 0, 0, 0, 0],
        f"{HD_ARM}+PTRS": [120, 120, 120, 100, 42, 4, 0, 0, 0, 0, 0, 0],
        "sm1":      [120, 120, 120, 120, 110, 60, 8, 1, 0, 0, 0, 0],
        "sm2":      [120, 120, 120, 120, 115, 70, 15, 2, 0, 0, 0, 0],
        "sm1+PTRS": [120, 120, 120, 120, 112, 65, 10, 1, 0, 0, 0, 0],
        "sm2+PTRS": [120, 120, 120, 120, 118, 75, 20, 3, 0, 0, 0, 0],
    }), sm4_t, n_boot=400)
    assert r_in["verdict"] == "余量在" and r_in["readout_mode"] == "snr_at_fer_0.1_db"

    # 4b: dB margin absent (< 0.5 dB)
    r_abs = evaluate_grade_readout("BS", EVAL_SNRS, _mk_arm_data({
        PROP_ARM: [120, 120, 120, 110, 50, 5, 0, 0, 0, 0, 0, 0],
        U_ARM:    [120, 120, 120, 100, 40, 3, 0, 0, 0, 0, 0, 0],
        f"{HD_ARM}+PTRS": [120, 120, 120, 100, 40, 3, 0, 0, 0, 0, 0, 0],
        "sm1":      [120, 120, 120, 112, 52, 6, 0, 0, 0, 0, 0, 0],
        "sm2":      [120, 120, 120, 120, 80, 20, 2, 0, 0, 0, 0, 0],
        "sm1+PTRS": [120, 120, 120, 115, 55, 7, 0, 0, 0, 0, 0, 0],
        "sm2+PTRS": [120, 120, 120, 120, 85, 25, 3, 0, 0, 0, 0, 0],
    }), sm4_t, n_boot=400)
    assert r_abs["verdict"] == "余量不在"

    # 4c: dB middle ("其间")
    r_mid = evaluate_grade_readout("BS", EVAL_SNRS, _mk_arm_data({
        PROP_ARM: [120, 120, 120, 110, 40, 4, 0, 0, 0, 0, 0, 0],
        U_ARM:    [120, 120, 120, 100, 35, 2, 0, 0, 0, 0, 0, 0],
        f"{HD_ARM}+PTRS": [120, 120, 120, 100, 35, 2, 0, 0, 0, 0, 0, 0],
        "sm1":      [120, 120, 120, 118, 80, 10, 0, 0, 0, 0, 0, 0],
        "sm2":      [120, 120, 120, 120, 90, 20, 2, 0, 0, 0, 0, 0],
        "sm1+PTRS": [120, 120, 120, 118, 82, 12, 1, 0, 0, 0, 0, 0],
        "sm2+PTRS": [120, 120, 120, 120, 95, 25, 3, 0, 0, 0, 0, 0],
    }), sm4_t, n_boot=400)
    assert r_mid["verdict"] == "其间"

    # 4d: Top-2 ratio mode ("余量在")
    r_rat = evaluate_grade_readout("UE", EVAL_SNRS, _mk_arm_data({
        PROP_ARM: [120, 120, 120, 120, 100, 70, 40, 25, 15, 10, 8, 5],
        U_ARM:    [120, 120, 120, 100, 40, 5, 0, 0, 0, 0, 0, 0],
        f"{HD_ARM}+PTRS": [120, 120, 120, 100, 40, 5, 0, 0, 0, 0, 0, 0],
        "sm1":      [120, 120, 120, 120, 120, 110, 95, 80, 70, 60, 50, 45],
        "sm2":      [120, 120, 120, 120, 120, 115, 100, 90, 80, 75, 65, 60],
        "sm1+PTRS": [120, 120, 120, 120, 120, 112, 98, 85, 72, 62, 55, 48],
        "sm2+PTRS": [120, 120, 120, 120, 120, 118, 105, 95, 85, 78, 70, 62],
    }), sm4_t, n_boot=400)
    assert r_rat["verdict"] == "余量在" and r_rat["readout_mode"] == "top2_fer_ratio"

    # 4e: Validity gate triggers when U worse than best_steelman by >= 0.3 dB
    r_inv = evaluate_grade_readout("BS", EVAL_SNRS, _mk_arm_data({
        PROP_ARM: [120, 120, 120, 110, 50, 5, 0, 0, 0, 0, 0, 0],
        U_ARM:    [120, 120, 120, 120, 110, 55, 8, 0, 0, 0, 0, 0],
        f"{HD_ARM}+PTRS": [120, 120, 120, 100, 40, 3, 0, 0, 0, 0, 0, 0],
        "sm1":      [120, 120, 120, 110, 50, 5, 0, 0, 0, 0, 0, 0],
        "sm2":      [120, 120, 120, 120, 90, 20, 2, 0, 0, 0, 0, 0],
        "sm1+PTRS": [120, 120, 120, 112, 52, 6, 0, 0, 0, 0, 0, 0],
        "sm2+PTRS": [120, 120, 120, 120, 92, 22, 3, 0, 0, 0, 0, 0],
    }), sm4_t, n_boot=400)
    assert r_inv["verdict"] == "判读作废" and not r_inv["validity"]["valid"]

    # 4f (Sol #4): Non-monotone rebound (<=0.10 at 21 dB, >0.10 at 23 dB) stays crossed + flagged
    s_reb, st_reb, fl_reb = interp_snr_at_fer(EVAL_SNRS, [120, 120, 120, 120, 120, 100, 80, 60, 40, 20, 11, 14], 120, 0.10)
    assert st_reb == "crossed" and fl_reb is True and s_reb is not None and 19.0 < s_reb < 21.0

    # 4g (Sol #4): Bootstrap censoring near 23 dB (sm crosses at 23 dB with 12/120 -> many boot replicates >0.10) never yields NaN
    r_cens = evaluate_grade_readout("UE", EVAL_SNRS, _mk_arm_data({
        PROP_ARM: [120, 120, 120, 120, 100, 50, 8, 1, 0, 0, 0, 0],
        U_ARM:    [120, 120, 120, 100, 40, 5, 0, 0, 0, 0, 0, 0],
        f"{HD_ARM}+PTRS": [120, 120, 120, 100, 40, 5, 0, 0, 0, 0, 0, 0],
        "sm1":      [120, 120, 120, 120, 120, 120, 100, 80, 60, 40, 20, 12],
        "sm2":      [120, 120, 120, 120, 120, 120, 110, 90, 70, 50, 30, 20],
        "sm1+PTRS": [120, 120, 120, 120, 120, 120, 105, 85, 65, 45, 25, 14],
        "sm2+PTRS": [120, 120, 120, 120, 120, 120, 115, 95, 75, 55, 35, 22],
    }), sm4_t, n_boot=400)
    assert r_cens["verdict"] == "余量在" and r_cens["margin_ci95_db"][0] is not None
    assert r_cens["bootstrap_diag"]["n_sm_unreached_right_censored"] > 0

    # 4h (Sol #4): Left-unbracketed Prop in ratio mode is caught by validity gate
    r_left = evaluate_grade_readout("UE", EVAL_SNRS, _mk_arm_data({
        PROP_ARM: [5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        U_ARM:    [120, 120, 120, 100, 40, 5, 0, 0, 0, 0, 0, 0],
        f"{HD_ARM}+PTRS": [120, 120, 120, 100, 40, 5, 0, 0, 0, 0, 0, 0],
        "sm1":      [120] * 12,
        "sm2":      [120] * 12,
        "sm1+PTRS": [120] * 12,
        "sm2+PTRS": [120] * 12,
    }), sm4_t, n_boot=200)
    assert r_left["verdict"] == "判读作废" and not r_left["validity"]["valid"]

    # 4i (Sol #3): Boundary expansion loop continues until interior or domain bound
    b_val, b_sw, b_meta = _sweep_with_full_boundary_expansion(
        lambda x: (0.5, float(x)), (0.55, 0.75, 0.90), (0.40, 0.25, 0.15, 0.10), (1.10,), float
    )
    assert b_val == 0.10 and b_meta["hit_declared_domain_boundary"] is True and len(b_sw) == 7

    print(f"[4/4] All 9 unit tests (including Sol #3/#4/#5 edge cases) passed in {time.time() - t0:.2f}s.")


def cmd_run_all(args) -> None:
    """Single gated unattended entry: smoke -> tune -> eval -> readout verify, with dual wall + core-h stop."""
    guard = BudgetGuard(workers=args.workers, max_wall_sec=args.max_wall_sec, max_core_hours=args.max_core_hours)
    grades = [g.strip() for g in args.grades.split(",") if g.strip()]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    smoke_path = str(out_dir / "h27_smoke.json")
    tune_path = str(out_dir / "h27_tune.json")
    eval_path = str(out_dir / "h27_eval.json")
    status_path = out_dir / "h27_run_status.json"

    print(
        f"[run-all START] workers={args.workers}, max_wall={args.max_wall_sec}s, "
        f"max_core_h={args.max_core_hours}, effective_wall_cap={guard.effective_wall_sec:.1f}s, grades={grades}",
        flush=True,
    )
    try:
        run_smoke_phase(args.workers, smoke_path, guard=guard)
        print(f"[gate] SMOKE PASSED ({guard.elapsed_sec():.1f}s, {guard.allocated_core_hours():.3f} core-h)", flush=True)

        run_tune_phase(args.workers, args.n_tune, grades, tune_path, guard=guard)
        print(f"[gate] TUNE DONE ({guard.elapsed_sec():.1f}s, {guard.allocated_core_hours():.3f} core-h)", flush=True)

        run_eval_phase(args.workers, args.n_eval, args.n_boot, grades, tune_path, eval_path, guard=guard)
        print(f"[gate] EVAL DONE ({guard.elapsed_sec():.1f}s, {guard.allocated_core_hours():.3f} core-h)", flush=True)

        verify_readout_file(eval_path)
        st = {
            "status": "DONE",
            "wall_sec": round(guard.elapsed_sec(), 2),
            "allocated_core_hours": round(guard.allocated_core_hours(), 4),
            "smoke_json": smoke_path,
            "tune_json": tune_path,
            "eval_json": eval_path,
        }
        status_path.write_text(json.dumps(st, indent=2))
        print(f"[STATUS: DONE] {json.dumps(st)}", flush=True)
    except BudgetExceeded as exc:
        st = {
            "status": "STOPPED_BUDGET",
            "reason": str(exc),
            "wall_sec": round(guard.elapsed_sec(), 2),
            "allocated_core_hours": round(guard.allocated_core_hours(), 4),
        }
        status_path.write_text(json.dumps(st, indent=2))
        print(f"[STATUS: STOPPED_BUDGET] {json.dumps(st)}", flush=True)
        raise SystemExit(2)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("self-test")

    p_all = sub.add_parser("run-all")
    p_all.add_argument("--workers", type=int, default=16)
    p_all.add_argument("--n-tune", type=int, default=16)
    p_all.add_argument("--n-eval", type=int, default=120)
    p_all.add_argument("--n-boot", type=int, default=4000)
    p_all.add_argument("--grades", type=str, default="UE,BS")
    p_all.add_argument("--max-wall-sec", type=float, default=2700.0)
    p_all.add_argument("--max-core-hours", type=float, default=10.0)
    p_all.add_argument("--out-dir", type=str, default=".")

    p_sm = sub.add_parser("smoke")
    p_sm.add_argument("--workers", type=int, default=16)
    p_sm.add_argument("--out-json", type=str, default="h27_smoke.json")

    p_ro = sub.add_parser("readout")
    p_ro.add_argument("--in-json", type=str, required=True)

    args = ap.parse_args()
    if args.cmd == "self-test":
        cmd_self_test()
    elif args.cmd == "run-all":
        cmd_run_all(args)
    elif args.cmd == "smoke":
        run_smoke_phase(args.workers, args.out_json)
    elif args.cmd == "readout":
        verify_readout_file(args.in_json)


if __name__ == "__main__":
    main()
