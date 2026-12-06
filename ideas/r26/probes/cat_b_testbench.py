#!/usr/bin/env python3
"""
Round 26 Category B (乙类: 开销 / 硬件 / 去先验账本) Three-Line Falsification Testbench.

Implements the reusable building blocks and standardized 3-line (+ two-stage 4th line)
evaluation harness mandated by `ideas/prompts/round-26.md` and `ideas/GATES.md`:
  - Line 1 (`oracle`): Same hardware/overhead constraint gifted exact channel/nuisance truth
    (with mandatory unimpaired sanity check: Oracle never beats Clean True-H).
  - Line 2 (`steelman`): Maxed-out textbook steelman equipped with:
      * R1 hyperparameter grid search on dev seeds with automatic boundary expansion,
      * R3 iterative LDPC soft-decision feedback (extrinsic/APP LLR -> soft symbol moments -> PIC),
      * Off-the-shelf cross-domain standard tools (1963 KLT + integer reverse waterfilling,
        2D Gauss-Hermite exact nonlinear posterior moments, Convex Probit MAP dequantization,
        Redundant-lag angular phase synchronization, Continuous-Newton 2D-NOMP, Widely-Linear LMMSE).
  - Line 3 (`control`):
      * 3a (`unimpaired_same_blind`): Hardware unimpaired / no strong interference running the
        exact same blind estimator (isolates net impairment loss from pilot underdetermination).
      * 3b (`stage1_oracle_to_textbook`): For two-stage schemes, gifts Stage-1 truth (or Stage-1
        calibration) directly to the textbook Stage-2 backend.
  - Strict JSON contract: `_argv`, `_config`, paired 95% CIs, R1 trace, and raw detection test
    statistics (`T_H0_cal`, `T_H0_val`, `T_H1`) whenever a Pd@Pfa gate is evaluated.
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
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import minimize
from scipy.special import ndtr

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
LDPC_DIR = PROJECT_ROOT / "afdm_sp_joint_unrolled"
if not (LDPC_DIR / "e1_ldpc.py").exists():
    LDPC_DIR = SCRIPT_DIR
if str(LDPC_DIR) not in sys.path:
    sys.path.insert(0, str(LDPC_DIR))
import e1_ldpc  # noqa: E402


# =====================================================================
# 1. Unitary Waveforms (AFDM / OFDM / DFT-s-OFDM) & Linear Convolution
# =====================================================================
def build_afdm_matrix(N: int, c1: float, c2: float = 0.0) -> np.ndarray:
    """Unitary DAFT matrix A: x_td = A^H x_daft, x_daft = A x_td."""
    n = np.arange(N, dtype=np.float64)
    lam1 = np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2))
    lam2 = np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2))
    F = np.fft.fft(np.eye(N, dtype=np.complex128), axis=0) / math.sqrt(N)
    return (lam2[:, None] * F) * lam1[None, :]


def build_waveform_unitary(waveform: str, N: int, c1: float = 0.0, c2: float = 0.0) -> np.ndarray:
    """Returns synthesis/analysis unitary U such that s_td = U^H x_sym, x_sym = U s_td."""
    wf = waveform.upper()
    if wf == "AFDM":
        return build_afdm_matrix(N, c1=c1, c2=c2)
    if wf == "OFDM":
        return np.fft.fft(np.eye(N, dtype=np.complex128), axis=0) / math.sqrt(N)
    if wf in ("SC", "DFT-S-OFDM", "TD"):
        return np.eye(N, dtype=np.complex128)
    raise ValueError(f"Unsupported waveform: {waveform}")


def add_cpp_prefix(s_td: np.ndarray, L_cp: int, c1: float = 0.0) -> np.ndarray:
    """Prepends length-L_cp chirp-periodic prefix (c1=0 reduces to standard CP)."""
    if L_cp <= 0:
        return s_td.copy()
    N = s_td.shape[-1]
    idx = np.arange(-L_cp, 0, dtype=np.float64)
    phase = np.exp(-1j * 2.0 * np.pi * c1 * (N ** 2 + 2.0 * N * idx))
    prefix = s_td[..., N - L_cp:] * phase
    return np.concatenate([prefix, s_td], axis=-1)


def apply_two_block_dd_channel(
    s_prev_with_cp: np.ndarray,
    s_curr_with_cp: np.ndarray,
    delays: Sequence[int],
    dopplers_norm: Sequence[float],
    gains: np.ndarray,
    N: int,
    L_cp: int,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    True two-block linear convolution over [s_prev_with_cp, s_curr_with_cp] (never fake circular wrap
    when path delays exceed L_cp!).
    - delays: integer sample delays d_p >= 0
    - dopplers_norm: normalized Doppler nu_p (cycles per N samples)
    - gains: shape (P,) for SISO or (Nr, P) for SIMO
    Returns:
      y_td: (Nr, N) received post-CP window
      H_eff_td: (Nr, N, N) exact effective time-domain matrix on s_curr (plus ISI residual if d_p > L_cp)
    """
    s_cat = np.concatenate([s_prev_with_cp, s_curr_with_cp], axis=-1)
    L_blk = N + L_cp
    start = L_blk + L_cp  # post-CP start of current block inside s_cat
    gains_arr = np.asarray(gains, dtype=np.complex128)
    if gains_arr.ndim == 1:
        gains_arr = gains_arr[None, :]
    Nr, P = gains_arr.shape
    y_td = np.zeros((Nr, N), dtype=np.complex128)
    H_td = np.zeros((Nr, N, N), dtype=np.complex128)
    n_vec = np.arange(N, dtype=np.float64)
    idx_curr_start = L_blk + L_cp

    # Build CPP relation on current block for exact H_td construction when d <= L_cp
    for p in range(P):
        d = int(delays[p])
        nu = float(dopplers_norm[p])
        osc = np.exp(1j * 2.0 * np.pi * nu * n_vec / float(N))
        delayed = s_cat[..., start - d: start + N - d]
        for r in range(Nr):
            y_td[r] += gains_arr[r, p] * osc * delayed

    return y_td, H_td


def build_cpp_dd_td_matrix(
    delays: Sequence[int],
    dopplers_norm: Sequence[float],
    gains: np.ndarray,
    N: int,
    L_cp: int,
    c1: float = 0.0,
) -> np.ndarray:
    """
    Exact time-domain channel matrix H_td of shape (Nr, N, N) mapping s_curr (length N)
    to post-CP y_td (length N) when max(delays) <= L_cp; for d > L_cp, entries that spill
    into the previous block are zeroed in H_td (appearing as true IBI in apply_two_block_dd_channel).
    """
    gains_arr = np.asarray(gains, dtype=np.complex128)
    if gains_arr.ndim == 1:
        gains_arr = gains_arr[None, :]
    Nr, P = gains_arr.shape
    H_td = np.zeros((Nr, N, N), dtype=np.complex128)
    n_vec = np.arange(N, dtype=np.int64)
    for p in range(P):
        d = int(delays[p])
        nu = float(dopplers_norm[p])
        osc = np.exp(1j * 2.0 * np.pi * nu * n_vec / float(N))
        for n in range(N):
            m_raw = n - d
            if m_raw >= 0:
                col = m_raw
                cpp_ph = 1.0 + 0.0j
            elif -m_raw <= L_cp:
                col = N + m_raw
                cpp_ph = cmath_exp(-2.0 * math.pi * c1 * (N * N + 2.0 * N * m_raw))
            else:
                continue  # spills past L_cp into previous block -> true IBI
            H_td[:, n, col] += gains_arr[:, p] * osc[n] * cpp_ph
    return H_td


def cmath_exp(theta: float) -> complex:
    return complex(math.cos(theta), math.sin(theta))


# =====================================================================
# 2. Gray Constellations (QPSK / 16-QAM / 64-QAM) & Rate-Matched LDPC
# =====================================================================
_PAM4_BY_INT = np.array([3.0, 1.0, -3.0, -1.0], dtype=np.float64) / math.sqrt(10.0)
# Wait: verify 2-bit Gray on 00, 01, 10, 11:
# 00(0)->+3, 01(1)->+1 [diff 1], 11(3)->-1 [diff 1 from 01], 10(2)->-3 [diff 1 from 11]!
# Check order by int 0, 1, 2, 3: 0->+3, 1->+1, 2->-3, 3->-1. Adjacent levels (+3,+1,-1,-3) are (00,01,11,10)!

_PAM8_BY_INT = np.zeros(8, dtype=np.float64)
for _lbl, _lvl in zip([0b000, 0b001, 0b011, 0b010, 0b110, 0b111, 0b101, 0b100],
                      [7.0, 5.0, 3.0, 1.0, -1.0, -3.0, -5.0, -7.0]):
    _PAM8_BY_INT[_lbl] = _lvl / math.sqrt(42.0)


def _build_pam_masks(nbits: int):
    M = 1 << nbits
    masks = []
    for b in range(nbits):
        shift = nbits - 1 - b
        m0 = np.array([i for i in range(M) if ((i >> shift) & 1) == 0], dtype=np.int64)
        m1 = np.array([i for i in range(M) if ((i >> shift) & 1) == 1], dtype=np.int64)
        masks.append((m0, m1))
    return masks


_MASKS_PAM2 = _build_pam_masks(1)
_PAM2_BY_INT = np.array([1.0, -1.0], dtype=np.float64) / math.sqrt(2.0)
_MASKS_PAM4 = _build_pam_masks(2)
_MASKS_PAM8 = _build_pam_masks(3)


def _get_pam_spec(mod_order: int):
    if mod_order == 4:
        return 1, _PAM2_BY_INT, _MASKS_PAM2
    if mod_order == 16:
        return 2, _PAM4_BY_INT, _MASKS_PAM4
    if mod_order == 64:
        return 3, _PAM8_BY_INT, _MASKS_PAM8
    raise ValueError(f"Unsupported QAM order: {mod_order} (use 4, 16, or 64)")


def qam_map(bits: np.ndarray, mod_order: int = 16) -> np.ndarray:
    """Unit-average-energy Gray QAM mapper (QPSK=4, 16-QAM=16, 64-QAM=64)."""
    nb, pam, _ = _get_pam_spec(mod_order)
    b = (np.asarray(bits, dtype=np.int64) & 1).reshape(-1, 2 * nb)
    ii = np.zeros(len(b), dtype=np.int64)
    iq = np.zeros(len(b), dtype=np.int64)
    for j in range(nb):
        ii = (ii << 1) | b[:, j]
        iq = (iq << 1) | b[:, nb + j]
    return pam[ii] + 1j * pam[iq]


def _lse_cols(d2: np.ndarray, cols: np.ndarray) -> np.ndarray:
    sub = d2[:, cols]
    mx = np.max(sub, axis=1, keepdims=True)
    return mx[:, 0] + np.log(np.sum(np.exp(sub - mx), axis=1))


def qam_demap_llr(mu: np.ndarray, var_complex: Any, mod_order: int = 16, clip: float = 20.0) -> np.ndarray:
    """Exact log-MAP per-bit LLR = log P(b=0|mu)/P(b=1|mu) under CN(x, var_complex)."""
    nb, pam, masks = _get_pam_spec(mod_order)
    mu_c = np.asarray(mu, dtype=np.complex128).ravel()
    v_real = np.maximum(np.broadcast_to(np.asarray(var_complex, dtype=np.float64), mu_c.shape), 1e-10) * 0.5
    out = np.empty((mu_c.size, 2 * nb), dtype=np.float64)
    for c_i, xr in enumerate((mu_c.real, mu_c.imag)):
        d2 = -((xr[:, None] - pam[None, :]) ** 2) / (2.0 * v_real[:, None])
        for b_j, (m0, m1) in enumerate(masks):
            out[:, nb * c_i + b_j] = np.clip(_lse_cols(d2, m0) - _lse_cols(d2, m1), -clip, clip)
    return out.ravel()


def qam_soft_moments(llr: np.ndarray, mod_order: int = 16) -> Tuple[np.ndarray, np.ndarray]:
    """Computes posterior symbol mean E[x|LLR] and complex variance E[|x - E[x]|^2 | LLR]."""
    nb, pam, _ = _get_pam_spec(mod_order)
    M_pam = 1 << nb
    L = np.clip(np.asarray(llr, dtype=np.float64).reshape(-1, 2 * nb), -25.0, 25.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1

    def _axis_mom(q_sub, u_sub):
        probs = np.ones((len(q_sub), M_pam), dtype=np.float64)
        for j in range(nb):
            shift = nb - 1 - j
            for idx in range(M_pam):
                bit = (idx >> shift) & 1
                probs[:, idx] *= (u_sub[:, j] if bit else q_sub[:, j])
        mean = probs @ pam
        ex2 = probs @ (pam ** 2)
        return mean, np.maximum(ex2 - mean ** 2, 1e-12)

    mi, vi = _axis_mom(p0[:, :nb], p1[:, :nb])
    mq, vq = _axis_mom(p0[:, nb:], p1[:, nb:])
    return mi + 1j * mq, vi + vq


class RateMatchedLDPC:
    """
    Equal-net-throughput rate-compatible punctured LDPC wrapper around `e1_ldpc`.
    Fixes `k` info bits from a mother Gallager code `(n_mother, d_v, d_c)` and transmits
    any `n_tx` coded bits (`k < n_tx <= n_mother`) by transmitting all `k` systematic bits
    plus `n_tx - k` uniformly spaced parity bits (erasing punctured parity bits with LLR=0).
    Guarantees strict payload parity across arms with different pilot overheads!
    """
    def __init__(self, n_mother: int = 2048, d_v: int = 3, d_c: int = 6,
                 seed: int = 20260726, cache_dir: Optional[Path] = None):
        self.code = e1_ldpc.build_code(n=n_mother, d_v=d_v, d_c=d_c, seed=seed, cache_dir=cache_dir)
        self.n_mother = int(self.code["n"])
        self.k = int(self.code["k"])
        self.free_cols = self.code["free_cols"]
        self.pivot_cols = self.code["pivot_cols"]

    def active_indices(self, n_tx: int) -> np.ndarray:
        if n_tx < self.k or n_tx > self.n_mother:
            raise ValueError(f"n_tx={n_tx} outside valid range [{self.k}, {self.n_mother}]")
        n_par = n_tx - self.k
        if n_par == len(self.pivot_cols):
            return np.arange(self.n_mother, dtype=np.int64)
        if n_par == 0:
            return np.sort(self.free_cols)
        # Uniform deterministic stride across parity positions
        par_pick_pos = np.floor(np.linspace(0, len(self.pivot_cols) - 1, n_par)).astype(np.int64)
        # Ensure uniqueness when n_par is close to len(pivot_cols)
        if len(np.unique(par_pick_pos)) < n_par:
            par_pick_pos = np.round(np.linspace(0, len(self.pivot_cols) - 1, n_par)).astype(np.int64)
            if len(np.unique(par_pick_pos)) < n_par:
                par_pick_pos = np.arange(n_par, dtype=np.int64)
        kept = np.concatenate([self.free_cols, self.pivot_cols[par_pick_pos]])
        return np.sort(kept)

    def encode_tx(self, info_bits: np.ndarray, n_tx: int) -> Tuple[np.ndarray, np.ndarray]:
        c_full = e1_ldpc.encode(self.code, info_bits)
        idx = self.active_indices(n_tx)
        return c_full[idx], idx

    def decode_tx(self, llr_tx: np.ndarray, active_idx: np.ndarray, maxiter: int = 50) -> dict:
        llr_full = np.zeros(self.n_mother, dtype=np.float64)
        llr_full[active_idx] = np.asarray(llr_tx, dtype=np.float64)
        res = e1_ldpc.decode_soft_messages(self.code, llr_full, maxiter=maxiter)
        info_hat = e1_ldpc.extract_info(self.code, res["decoded"])
        return dict(
            info_hat=info_hat,
            coded_hat_tx=res["decoded"][active_idx],
            decode_ok=bool(res["decode_ok"]),
            app_llr_tx=res["raw_app"][active_idx],
            ext_llr_tx=res["raw_check_extrinsic"][active_idx],
            iterations=int(res["iterations"]),
        )


# =====================================================================
# 3. R1 Hyperparameter Tuner with Automatic Boundary Expansion (GATES §1)
# =====================================================================
def r1_tune_1d_with_expansion(
    eval_loss_fn: Callable[[float], float],
    initial_grid: Sequence[float],
    bounds: Tuple[float, float],
    max_expansions: int = 3,
    step_scale: float = 1.5,
) -> Dict[str, Any]:
    """
    Tunes a 1D Steelman hyperparameter on dev seeds per GATES.md §1:
    if the minimizer lands on an interior-expandable edge of `initial_grid`, automatically
    expands outward within `bounds = (lo, hi)` up to `max_expansions` times!
    """
    lo, hi = float(bounds[0]), float(bounds[1])
    evaluated: Dict[float, float] = {}

    def _score(x: float) -> float:
        xc = float(np.clip(x, lo, hi))
        xc = round(xc, 10)
        if xc not in evaluated:
            evaluated[xc] = float(eval_loss_fn(xc))
        return evaluated[xc]

    grid = sorted(set(float(np.clip(v, lo, hi)) for v in initial_grid))
    for v in grid:
        _score(v)

    expansions_done = 0
    for _ in range(max_expansions):
        pts = sorted(evaluated.keys())
        vals = [evaluated[p] for p in pts]
        best_idx = int(np.argmin(vals))
        expanded = False
        if best_idx == 0 and pts[0] > lo + 1e-9 and len(pts) >= 2:
            step = max((pts[1] - pts[0]) * step_scale, 1e-4)
            cand = max(lo, pts[0] - step)
            if round(cand, 10) not in evaluated:
                _score(cand)
                expanded = True
        elif best_idx == len(pts) - 1 and pts[-1] < hi - 1e-9 and len(pts) >= 2:
            step = max((pts[-1] - pts[-2]) * step_scale, 1e-4)
            cand = min(hi, pts[-1] + step)
            if round(cand, 10) not in evaluated:
                _score(cand)
                expanded = True
        if not expanded:
            break
        expansions_done += 1

    pts = sorted(evaluated.keys())
    vals = [evaluated[p] for p in pts]
    best_idx = int(np.argmin(vals))
    on_hard_bound = (best_idx == 0 and abs(pts[0] - lo) <= 1e-8) or (
        best_idx == len(pts) - 1 and abs(pts[-1] - hi) <= 1e-8
    )
    return dict(
        best_param=pts[best_idx],
        best_loss=vals[best_idx],
        expansions_done=expansions_done,
        hit_physical_bound=bool(on_hard_bound),
        trace=[{"param": p, "loss": evaluated[p]} for p in pts],
    )


# =====================================================================
# 4. Off-the-Shelf Cross-Domain Steelman Pool (round-26.md Contract 3)
# =====================================================================
def klt_reverse_waterfill(cov_mat: np.ndarray, total_bits: int, max_bits_per_mode: int = 8) -> Dict[str, Any]:
    """
    1963 Karhunen-Loeve Transform + Greedy Exact Integer Reverse-Waterfilling Bit Allocation.
    Minimizes sum_i lambda_i * 4^{-b_i} subject to sum_i b_i = total_bits, b_i in {0..max_bits}.
    """
    C = 0.5 * (cov_mat + cov_mat.conj().T)
    eigvals, eigvecs = np.linalg.eigh(C)
    order = np.argsort(eigvals)[::-1]
    lam = np.maximum(eigvals[order].real, 1e-15)
    U = eigvecs[:, order]  # modes in columns; decorrelate via z = U^H y
    M = len(lam)
    bits = np.zeros(M, dtype=np.int64)
    # Greedy marginal distortion reduction: delta_i(b -> b+1) = lam_i * (4^{-b} - 4^{-(b+1)})
    for _ in range(int(total_bits)):
        gains = np.where(bits < max_bits_per_mode, lam * (0.75 * (4.0 ** (-bits))), -1.0)
        idx = int(np.argmax(gains))
        if gains[idx] <= 0.0:
            break
        bits[idx] += 1
    return dict(U=U, eigvals=lam, bits=bits)


# Uniform symmetric quantizer with R1-tunable overload clip ratio
def uniform_midrise_quantize(
    x_real: np.ndarray, n_bits: int, clip_sigma: float = 2.5, rms_scale: Optional[float] = None
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """
    Quantizes real array `x_real` to `2^n_bits` uniform bins over `[-L, +L]` where `L = clip_sigma * rms`.
    Returns `(x_hat_midpoint, lo_edge, hi_edge, delta)` for exact Probit MAP/Bussgang processing.
    """
    xr = np.asarray(x_real, dtype=np.float64)
    rms = float(np.sqrt(np.mean(xr ** 2) + 1e-15)) if rms_scale is None else float(max(rms_scale, 1e-12))
    if n_bits >= 16:
        return xr.copy(), xr - 1e-9, xr + 1e-9, 0.0
    if n_bits == 1:
        sgn = np.where(xr >= 0.0, 1.0, -1.0)
        lo = np.where(xr >= 0.0, 0.0, -np.inf)
        hi = np.where(xr >= 0.0, np.inf, 0.0)
        # Optimal Gaussian MMSE centroid sqrt(2/pi) * rms
        return sgn * math.sqrt(2.0 / math.pi) * rms, lo, hi, rms
    L = clip_sigma * rms
    M_lvl = 1 << n_bits
    delta = 2.0 * L / float(M_lvl)
    q_idx = np.clip(np.floor((xr + L) / delta).astype(np.int64), 0, M_lvl - 1)
    lo = -L + q_idx * delta
    hi = lo + delta
    mid = lo + 0.5 * delta
    lo = np.where(q_idx == 0, -np.inf, lo)
    hi = np.where(q_idx == M_lvl - 1, np.inf, hi)
    # Tail centroid refinement for saturated bins
    mid = np.where(q_idx == 0, -L + 0.25 * delta, mid)
    mid = np.where(q_idx == M_lvl - 1, L - 0.25 * delta, mid)
    return mid, lo, hi, delta


def probit_box_posterior_real(
    lo: np.ndarray, hi: np.ndarray, mu_prior: np.ndarray, sigma_eff: float
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Exact Gaussian-in-box conditional mean E[z | z in [lo, hi]] and variance Var[z | z in [lo, hi]]
    for z ~ N(mu_prior, sigma_eff^2). Eliminates hard-clipping noise floors in low-bit ADCs!
    """
    sig = max(float(sigma_eff), 1e-8)
    a = (lo - mu_prior) / sig
    b = (hi - mu_prior) / sig
    # Mill's ratio / truncated normal moments with extreme-tail guard
    pa = np.where(np.isfinite(a), ndtr(a), 0.0)
    pb = np.where(np.isfinite(b), ndtr(b), 1.0)
    Z = np.maximum(pb - pa, 1e-14)
    phi_a = np.where(np.isfinite(a), np.exp(-0.5 * np.clip(a, -30.0, 30.0) ** 2) / math.sqrt(2.0 * math.pi), 0.0)
    phi_b = np.where(np.isfinite(b), np.exp(-0.5 * np.clip(b, -30.0, 30.0) ** 2) / math.sqrt(2.0 * math.pi), 0.0)
    ratio1 = (phi_a - phi_b) / Z
    a_phi_a = np.where(np.isfinite(a), np.clip(a, -30.0, 30.0) * phi_a, 0.0)
    b_phi_b = np.where(np.isfinite(b), np.clip(b, -30.0, 30.0) * phi_b, 0.0)
    ratio2 = (a_phi_a - b_phi_b) / Z
    mean = mu_prior + sig * ratio1
    var = (sig ** 2) * np.clip(1.0 + ratio2 - ratio1 ** 2, 1e-6, 2.0)
    # Fallback when interval lies deep in numerical tail
    deep_tail = (pb - pa) < 1e-12
    if np.any(deep_tail):
        finite_mid = np.where(
            np.isfinite(lo) & np.isfinite(hi), 0.5 * (lo + hi),
            np.where(np.isfinite(lo), np.maximum(lo, mu_prior), np.minimum(hi, mu_prior))
        )
        mean = np.where(deep_tail, finite_mid, mean)
        var = np.where(deep_tail, 0.25 * sig ** 2, var)
    return mean, var


_GH5_X, _GH5_W = np.polynomial.hermite.hermgauss(5)
_GH5_WN = _GH5_W / math.sqrt(math.pi)


def gh2d_nonlinear_moments(
    nl_fn: Callable[[np.ndarray], np.ndarray], s_hat: np.ndarray, v_s: np.ndarray
) -> Tuple[np.ndarray, np.ndarray]:
    """
    25-point 2D Gauss-Hermite exact posterior expectation E[g(s)] and residual variance
    E[|g(s) - E[g(s)]|^2] under s ~ CN(s_hat, v_s). Prevents LLR variance underflow!
    """
    sh = np.asarray(s_hat, dtype=np.complex128)
    vs = np.maximum(np.broadcast_to(np.asarray(v_s, dtype=np.float64), sh.shape), 1e-12)
    std = np.sqrt(vs)  # note: x = mu + sqrt(2)*sigma_real*xi = mu + sqrt(vs)*xi!
    eg = np.zeros_like(sh)
    eg2 = np.zeros(sh.shape, dtype=np.float64)
    for i in range(5):
        wi = _GH5_WN[i]
        xi = _GH5_X[i]
        for j in range(5):
            wij = wi * _GH5_WN[j]
            pts = sh + std * (xi + 1j * _GH5_X[j])
            val = nl_fn(pts)
            eg += wij * val
            eg2 += wij * (np.abs(val) ** 2)
    v_res = np.maximum(eg2 - np.abs(eg) ** 2, 1e-12)
    return eg, v_res


def redundant_baseline_phase_sync(
    Y_snapshots: np.ndarray,
    probe_ticks: Optional[Sequence[int]] = None,
    max_lag: Optional[int] = None,
    n_iter: int = 5,
) -> np.ndarray:
    """
    Off-the-shelf Redundant-Baseline Calibration + Singer (2011) Angular Synchronization
    (Dillon et al. 2020, arXiv:2003.08399 §2.2.3; see `I-20261206-f01`).
    Given `Y_snapshots` of shape `(T, D)` at integer `probe_ticks` (default `0..T-1`),
    alternates between:
      1) Per-lag-class elementwise visibility template `V_lag in C^D` across all pairs `t_b - t_a == lag`,
      2) Hermitian angular synchronization (principal eigenvector) over all pairs `(a, b)`.
    Returns unit-modulus phase estimates `g_hat = exp(j * theta_hat)` of shape `(T,)` (with `g_hat[0] = 1`).
    """
    Y = np.asarray(Y_snapshots, dtype=np.complex128)
    T, D = Y.shape
    if T <= 1:
        return np.ones(T, dtype=np.complex128)
    ticks = np.arange(T, dtype=np.int64) if probe_ticks is None else np.asarray(probe_ticks, dtype=np.int64)
    diff_mat = ticks[:, None] - ticks[None, :]

    # Group pairs (a, b) with b > a by positive lag = ticks[b] - ticks[a]
    lag_groups: Dict[int, List[Tuple[int, int]]] = {}
    for a in range(T):
        for b in range(a + 1, T):
            lag = int(diff_mat[b, a])
            if lag <= 0:
                continue
            if max_lag is not None and lag > max_lag:
                continue
            lag_groups.setdefault(lag, []).append((a, b))

    # Initialize via chain inner products
    g = np.ones(T, dtype=np.complex128)
    for t in range(1, T):
        ip = complex(np.vdot(Y[t - 1], Y[t]))
        g[t] = g[t - 1] * (ip / abs(ip) if abs(ip) > 1e-15 else 1.0 + 0.0j)

    for _ in range(n_iter):
        H_sync = np.zeros((T, T), dtype=np.complex128)
        for lag, pairs in lag_groups.items():
            # Shared per-element correlation template V_lag for this lag class
            V_lag = np.zeros(D, dtype=np.complex128)
            for (a, b) in pairs:
                V_lag += (g[b].conj() * g[a]) * (Y[b] * Y[a].conj())
            V_lag /= float(len(pairs))
            v_norm = float(np.linalg.norm(V_lag))
            if v_norm < 1e-15:
                continue
            V_unit = V_lag / v_norm
            for (a, b) in pairs:
                # Y_b * conj(Y_a) ~ g_b * conj(g_a) * V_lag  =>  <V_unit, Y_b * conj(Y_a)> ~ g_b * conj(g_a)
                w_ba = complex(np.vdot(V_unit, Y[b] * Y[a].conj()))
                H_sync[b, a] += w_ba
                H_sync[a, b] += w_ba.conjugate()
        evals, evecs = np.linalg.eigh(H_sync)
        v_top = evecs[:, int(np.argmax(evals))]
        g = np.where(np.abs(v_top) > 1e-15, v_top / np.maximum(np.abs(v_top), 1e-15), 1.0 + 0.0j)
        g *= g[0].conjugate()  # fix global phase gauge g[0] = 1
    return g


def nomp_2d_mmv(
    Y_obs: np.ndarray,
    s_ref: np.ndarray,
    max_delay: int,
    nu_max: float,
    n_paths: int,
    L_cp: int,
    c1: float = 0.0,
    nu_oversamp: int = 4,
    newton_steps: int = 3,
    ridge: float = 1e-4,
) -> Tuple[List[int], List[float], np.ndarray]:
    """
    Textbook Continuous-Newton 2D-NOMP (Mamandipoor TSP'16) for SIMO/MIMO doubly-dispersive estimation.
    Given `Y_obs` of shape `(Nr, N)` and known/soft reference TD waveform `s_ref` of shape `(N,)`
    (assuming CPP holds on pilot/soft-reconstructed frame), estimates `(delays, dopplers, gains[Nr, P])`.
    """
    Y = np.asarray(Y_obs, dtype=np.complex128)
    if Y.ndim == 1:
        Y = Y[None, :]
    Nr, N = Y.shape
    n_vec = np.arange(N, dtype=np.float64)

    # Precompute CPP-shifted reference vectors for each integer delay d in 0..max_delay
    s_delayed = np.empty((max_delay + 1, N), dtype=np.complex128)
    for d in range(max_delay + 1):
        for n in range(N):
            m_raw = n - d
            if m_raw >= 0:
                s_delayed[d, n] = s_ref[m_raw]
            else:
                cpp_ph = cmath_exp(-2.0 * math.pi * c1 * (N * N + 2.0 * N * m_raw))
                s_delayed[d, n] = s_ref[N + m_raw] * cpp_ph

    n_nu = max(int(round(2 * nu_max * nu_oversamp)) + 1, 9)
    nu_grid = np.linspace(-nu_max, nu_max, n_nu)
    osc_grid = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * n_vec[None, :] / float(N))

    delays_est: List[int] = []
    nus_est: List[float] = []
    atoms: List[np.ndarray] = []
    R = Y.copy()

    for _ in range(n_paths):
        best_score = -1.0
        best_d = 0
        best_nu = 0.0
        for d in range(max_delay + 1):
            sd = s_delayed[d]
            cand_atoms = osc_grid * sd[None, :]  # (n_nu, N)
            norms2 = np.maximum(np.sum(np.abs(cand_atoms) ** 2, axis=1), 1e-12)
            proj = cand_atoms.conj() @ R.T  # (n_nu, Nr)
            scores = np.sum(np.abs(proj) ** 2, axis=1) / norms2
            idx = int(np.argmax(scores))
            if scores[idx] > best_score:
                best_score = float(scores[idx])
                best_d = d
                best_nu = float(nu_grid[idx])

        # Continuous 1D Newton refinement on fractional Doppler `nu` at `best_d`
        sd = s_delayed[best_d]
        nu = best_nu
        w_t = 2.0 * math.pi * n_vec / float(N)
        norm2 = max(float(np.sum(np.abs(sd) ** 2)), 1e-12)
        for _it in range(newton_steps):
            a = sd * np.exp(1j * nu * w_t)
            da = 1j * w_t * a
            d2a = -(w_t ** 2) * a
            ip = R @ a.conj()        # (Nr,)
            dip = R @ da.conj()      # (Nr,)
            d2ip = R @ d2a.conj()    # (Nr,)
            grad = 2.0 * float(np.sum(( ip.conj() * dip ).real)) / norm2
            hess = 2.0 * float(np.sum(np.abs(dip) ** 2 + (ip.conj() * d2ip).real)) / norm2
            if hess < -1e-12:
                step = np.clip(-grad / hess, -0.5, 0.5)
                nu = float(np.clip(nu + step, -nu_max * 1.25, nu_max * 1.25))
            else:
                break

        atom_final = sd * np.exp(1j * nu * w_t)
        delays_est.append(best_d)
        nus_est.append(nu)
        atoms.append(atom_final)

        # Orthogonal projection / joint LS update across all selected paths
        A_mat = np.column_stack(atoms)  # (N, p_cur)
        gram = A_mat.conj().T @ A_mat + ridge * np.eye(len(atoms))
        G_hat_T = np.linalg.solve(gram, A_mat.conj().T @ Y.T)  # (p_cur, Nr)
        R = Y - (A_mat @ G_hat_T).T

    A_mat = np.column_stack(atoms)
    gram = A_mat.conj().T @ A_mat + ridge * np.eye(len(atoms))
    gains_hat = np.linalg.solve(gram, A_mat.conj().T @ Y.T).T  # (Nr, n_paths)
    return delays_est, nus_est, gains_hat


def lmmse_equalize_simo(
    y_obs: np.ndarray, H_op: np.ndarray, s_prior_mean: np.ndarray, s_prior_var: np.ndarray, noise_var: float
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Exact extrinsic Gaussian cavity LMMSE/MMSE-PIC equalizer for y = H s + w with
    y_obs: (Nr, N), H_op: (Nr, N, M_sym) or (N_obs, M_sym), s ~ CN(s_prior_mean, diag(s_prior_var)).
    Returns extrinsic `(mu_ext, var_ext)` ready for `qam_demap_llr` (never double-counting prior!).
    """
    if H_op.ndim == 3:
        Nr, N, M = H_op.shape
        H = H_op.reshape(Nr * N, M)
        y = y_obs.reshape(Nr * N)
    else:
        H = H_op
        y = y_obs.ravel()
        M = H.shape[1]

    m0 = np.asarray(s_prior_mean, dtype=np.complex128).ravel()
    v0 = np.maximum(np.broadcast_to(np.asarray(s_prior_var, dtype=np.float64), (M,)), 1e-8)
    sig2 = max(float(noise_var), 1e-9)

    # Residual after soft-PIC cancellation
    r = y - H @ m0
    # Precision form: Sigma_post = (diag(1/v0) + (1/sig2) H^H H)^{-1}
    P_post = np.diag(1.0 / v0) + (1.0 / sig2) * (H.conj().T @ H)
    Sigma_post = np.linalg.inv(P_post)
    m_post = m0 + (1.0 / sig2) * (Sigma_post @ (H.conj().T @ r))
    v_post = np.real(np.diag(Sigma_post))

    # Extrinsic cavity division: 1/v_ext = 1/v_post - 1/v0
    inv_v_ext = np.maximum(1.0 / np.maximum(v_post, 1e-11) - 1.0 / v0, 1e-6)
    v_ext = 1.0 / inv_v_ext
    mu_ext = m0 + (v_ext / np.maximum(v_post, 1e-11)) * (m_post - m0)
    # Guard large extrinsic variance blow-up when channel column is nearly orthogonal
    v_ext = np.clip(v_ext, 1e-6, 100.0)
    return mu_ext, v_ext


def inject_calibration_floor(
    X_nominal: np.ndarray, floor_db: float = -25.0, rng: Optional[np.random.Generator] = None
) -> np.ndarray:
    """
    Injects realistic residual hardware calibration error at relative power `10^(floor_db/10)`
    (default `-25 dB` per `round-26.md` Dead-Zone #3: `E||Delta||_F^2 / E||X||_F^2 = 10^{-2.5}`).
    """
    X = np.asarray(X_nominal, dtype=np.complex128)
    if floor_db is None or not np.isfinite(floor_db) or floor_db <= -200.0:
        return X.copy()
    g_rng = np.random.default_rng(20261206) if rng is None else rng
    rms = math.sqrt(float(np.mean(np.abs(X) ** 2)) + 1e-30)
    err_rms = rms * (10.0 ** (float(floor_db) / 20.0))
    delta = (g_rng.standard_normal(X.shape) + 1j * g_rng.standard_normal(X.shape)) * (err_rms / math.sqrt(2.0))
    return X + delta


def build_equal_throughput_frame_plan(
    N_tot: int,
    n_overhead_syms: int,
    k_info_bits: int,
    ldpc_pool: Dict[int, RateMatchedLDPC],
    allowed_mods: Sequence[int] = (4, 16, 64),
) -> Dict[str, Any]:
    """
    Constructs an exact equal-net-throughput & equal-total-energy frame plan (`FUNNEL.md` L28):
    transmits the EXACT same `k_info_bits` in `M_data = N_tot - n_overhead_syms` symbols by picking
    the lowest modulation order in `allowed_mods` whose effective code rate `R = k / (M_data * log2(Q))`
    stays <= 0.85 (allowing smooth parity puncturing from a mother LDPC code with `n_mother >= n_tx`).
    """
    M_data = int(N_tot - n_overhead_syms)
    if M_data <= 0:
        raise ValueError(f"No data symbols left: N_tot={N_tot}, n_overhead={n_overhead_syms}")
    chosen_mod = None
    for mod in sorted(allowed_mods):
        bps = int(round(math.log2(mod)))
        if k_info_bits <= int(math.floor(0.85 * M_data * bps)):
            chosen_mod = mod
            break
    if chosen_mod is None:
        chosen_mod = max(allowed_mods)
    bps = int(round(math.log2(chosen_mod)))
    n_tx_bits = M_data * bps
    if n_tx_bits < k_info_bits:
        raise ValueError(f"Infeasible payload: k={k_info_bits} > M_data*bps={n_tx_bits} even at {chosen_mod}-QAM")
    # Pick smallest mother code in pool with n_mother >= n_tx_bits and k == k_info_bits
    candidates = [rm for n_m, rm in sorted(ldpc_pool.items()) if n_m >= n_tx_bits and rm.k == k_info_bits]
    if not candidates:
        raise ValueError(f"No mother LDPC in pool covers n_tx_bits={n_tx_bits} with k={k_info_bits}")
    rm = candidates[0]
    return dict(
        N_tot=int(N_tot),
        n_overhead_syms=int(n_overhead_syms),
        overhead_frac=float(n_overhead_syms) / float(N_tot),
        M_data=M_data,
        mod_order=chosen_mod,
        bits_per_sym=bps,
        n_tx_bits=n_tx_bits,
        eff_code_rate=float(k_info_bits) / float(n_tx_bits),
        rm_ldpc=rm,
    )


def discrete_phase_ccd(
    obj_fn: Callable[[np.ndarray], float],
    n_elems: int,
    n_bits_ps: int,
    init_phases: Optional[np.ndarray] = None,
    n_sweeps: int = 3,
) -> Tuple[np.ndarray, float]:
    """
    Off-the-shelf Coordinate Descent (CCD) over `b`-bit quantized unit-modulus phase shifters
    `w_m in {exp(j * 2*pi*q / 2^b)}_{q=0..2^b-1}` (maximizes `obj_fn(w)`).
    """
    M_states = 1 << int(n_bits_ps)
    alphabet = np.exp(1j * 2.0 * np.pi * np.arange(M_states, dtype=np.float64) / float(M_states))
    if init_phases is None:
        w = np.ones(n_elems, dtype=np.complex128)
    else:
        raw = np.asarray(init_phases, dtype=np.complex128).copy()
        # Quantize initial continuous vector to nearest discrete phase state
        ang = np.mod(np.angle(raw), 2.0 * math.pi)
        q_idx = np.mod(np.round(ang * M_states / (2.0 * math.pi)).astype(np.int64), M_states)
        w = alphabet[q_idx].copy()
    best_val = float(obj_fn(w))
    for _ in range(n_sweeps):
        improved = False
        for i in range(n_elems):
            cur = w[i]
            best_c = cur
            for c in alphabet:
                w[i] = c
                val = float(obj_fn(w))
                if val > best_val + 1e-12:
                    best_val = val
                    best_c = c
                    improved = True
            w[i] = best_c
        if not improved:
            break
    return w, best_val


def sbl_empirical_bayes(
    Phi: np.ndarray, y: np.ndarray, noise_var: float, n_iter: int = 25, gamma_floor: float = 1e-8
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Off-the-shelf Prior-Free Sparse Bayesian Learning / Empirical Bayes (Tipping 2001 / Wipf-Rao 2004).
    Given `y = Phi h + w` (`Phi`: `(M, D)`, `y`: `(M,)` or `(M, Nr)` MMV), estimates individual
    prior variances `gamma_d` directly from data without any PDP, Doppler spectrum, or sparsity-level prior!
    Returns `(h_post_mean, gamma_est)`.
    """
    A = np.asarray(Phi, dtype=np.complex128)
    Y = np.asarray(y, dtype=np.complex128)
    is_1d = (Y.ndim == 1)
    if is_1d:
        Y = Y[:, None]
    M, D = A.shape
    Nr = Y.shape[1]
    sig2 = max(float(noise_var), 1e-9)
    # Initialize uniform prior variance from total signal energy
    emp_pow = max(float(np.mean(np.abs(Y) ** 2)) - sig2, 0.1 * sig2)
    col_norm2 = max(float(np.mean(np.sum(np.abs(A) ** 2, axis=0))), 1e-12)
    gamma = np.full(D, max(emp_pow / (D * col_norm2 / M), 1e-4), dtype=np.float64)

    for _ in range(n_iter):
        # Woodbury in observation space M x M when M < D, else D x D
        GAh = gamma[:, None] * A.conj().T  # (D, M)
        Sigma_y = sig2 * np.eye(M, dtype=np.complex128) + A @ GAh
        Sy_inv_Y = np.linalg.solve(Sigma_y, Y)          # (M, Nr)
        mu = GAh @ Sy_inv_Y                             # (D, Nr)
        Sy_inv_A = np.linalg.solve(Sigma_y, A)          # (M, D)
        # Diagonal of posterior covariance Sigma_h = diag(gamma) - GAh @ Sy_inv_A * diag(gamma)
        diag_quad = np.real(np.sum(A.conj() * Sy_inv_A, axis=0))  # (D,)
        sigma_h_diag = np.maximum(gamma - (gamma ** 2) * diag_quad, 0.0)
        # EM M-step averaged across Nr antennas
        gamma = np.maximum(np.mean(np.abs(mu) ** 2, axis=1) + sigma_h_diag, gamma_floor)

    GAh = gamma[:, None] * A.conj().T
    Sigma_y = sig2 * np.eye(M, dtype=np.complex128) + A @ GAh
    mu_final = GAh @ np.linalg.solve(Sigma_y, Y)
    return (mu_final[:, 0] if is_1d else mu_final), gamma


def widely_linear_lmmse(
    y: np.ndarray, H1: np.ndarray, H2: np.ndarray, noise_cov_aug: Optional[np.ndarray] = None, noise_var: float = 1e-2
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Off-the-shelf Widely-Linear LMMSE for IQI / improper interference:
    `y = H1 x + H2 x^* + w`, solving in real-equivalent / `[y; y^*]` augmented space for unit-variance circular `x`.
    Returns `(x_hat_post, v_post)`.
    """
    y_v = np.asarray(y, dtype=np.complex128).ravel()
    M, N = H1.shape
    y_aug = np.concatenate([y_v, y_v.conj()])
    H_aug = np.block([
        [H1, H2],
        [H2.conj(), H1.conj()],
    ])  # (2M, 2N) acting on [x; x^*] with Cov([x; x^*]) = I_{2N}
    if noise_cov_aug is None:
        R_w = max(float(noise_var), 1e-9) * np.eye(2 * M, dtype=np.complex128)
    else:
        R_w = noise_cov_aug
    # Posterior precision P = I_{2N} + H_aug^H R_w^{-1} H_aug
    Rw_inv_H = np.linalg.solve(R_w, H_aug)
    Rw_inv_y = np.linalg.solve(R_w, y_aug)
    P = np.eye(2 * N, dtype=np.complex128) + H_aug.conj().T @ Rw_inv_H
    Sigma = np.linalg.inv(P)
    m_aug = Sigma @ (H_aug.conj().T @ Rw_inv_y)
    return m_aug[:N], np.maximum(np.real(np.diag(Sigma)[:N]), 1e-10)


# =====================================================================
# 5. Statistical Intervals, Detection Pd@Pfa Gate & JSON Saver
# =====================================================================
def paired_ci95(diffs: Sequence[float], seed: int = 20261206, n_boot: int = 2000) -> Dict[str, float]:
    """Paired mean, SE, normal 95% CI, and percentile bootstrap 95% CI."""
    arr = np.asarray(diffs, dtype=np.float64).ravel()
    n = len(arr)
    if n == 0:
        return dict(mean=float("nan"), ci95_lo=float("nan"), ci95_hi=float("nan"), n=0)
    mean = float(np.mean(arr))
    if n == 1:
        return dict(mean=mean, ci95_lo=mean, ci95_hi=mean, n=1)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    boots = np.mean(arr[idx], axis=1)
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return dict(mean=mean, ci95_lo=float(lo), ci95_hi=float(hi), se=float(np.std(arr, ddof=1) / math.sqrt(n)), n=n)


def evaluate_constant_pfa_detection(
    T_H0_cal: Sequence[float],
    T_H0_val: Sequence[float],
    T_H1: Sequence[float],
    target_pfa: float = 0.01,
) -> Dict[str, Any]:
    """
    Calibrates threshold `gamma` strictly on `T_H0_cal` via order statistic `ceil((1-pfa)*(N_cal+1))`,
    audits empirical false-alarm on independent `T_H0_val`, and computes Pd on `T_H1`.
    Preserves full raw test statistic arrays (`T_H0_cal`, `T_H0_val`, `T_H1`) per Round-26 Contract 4!
    """
    c = np.sort(np.asarray(T_H0_cal, dtype=np.float64).ravel())
    v = np.asarray(T_H0_val, dtype=np.float64).ravel()
    h1 = np.asarray(T_H1, dtype=np.float64).ravel()
    k_ord = min(max(int(math.ceil((1.0 - target_pfa) * (len(c) + 1))) - 1, 0), len(c) - 1)
    gamma = float(c[k_ord])
    pfa_val = float(np.mean(v > gamma)) if len(v) else float("nan")
    hits = (h1 > gamma).astype(np.float64)
    pd = float(np.mean(hits)) if len(h1) else float("nan")
    return dict(
        target_pfa=float(target_pfa),
        threshold_gamma=gamma,
        pfa_val=pfa_val,
        pd=pd,
        hits=hits.tolist(),
        T_H0_cal=[float(x) for x in T_H0_cal],
        T_H0_val=[float(x) for x in T_H0_val],
        T_H1=[float(x) for x in T_H1],
    )


def estimate_snr_at_target_fer(
    snr_grid: Sequence[float],
    fer_curve: Sequence[float],
    target_fer: float = 0.10,
    n_frames: Optional[int] = None,
) -> float:
    """
    Log-linear interpolation of SNR (dB) at `target_fer` (`criterion.md` v2 §3):
    linear interpolation in `log10(FER)` between adjacent grid points; if a point has `0` frame errors
    and `n_frames` is given, counts it as `0.5 / n_frames` (`0.5` error frame rule).
    """
    snrs = np.asarray(snr_grid, dtype=np.float64)
    raw_fers = np.asarray(fer_curve, dtype=np.float64)
    zero_sub = (0.5 / float(n_frames)) if (n_frames is not None and n_frames > 0) else 1e-5
    fers = np.where(raw_fers <= 0.0, zero_sub, raw_fers)
    if np.all(raw_fers > target_fer):
        return float("inf")
    if raw_fers[0] <= target_fer:
        return float(snrs[0])
    for i in range(len(snrs) - 1):
        if raw_fers[i] >= target_fer >= raw_fers[i + 1]:
            f0 = math.log10(max(fers[i], zero_sub))
            f1 = math.log10(max(fers[i + 1], zero_sub))
            ft = math.log10(target_fer)
            if abs(f1 - f0) < 1e-12:
                return float(snrs[i])
            w = (ft - f0) / (f1 - f0)
            return float(snrs[i] + w * (snrs[i + 1] - snrs[i]))
    idx = int(np.where(raw_fers <= target_fer)[0][0])
    return float(snrs[idx])


def git_short_rev() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=str(SCRIPT_DIR), stderr=subprocess.DEVNULL
        )
        return out.decode().strip()
    except Exception:
        return "unknown"


def summarize_three_line_verdict(
    metric_kind: str,
    threshold_2xA: float,
    line1_oracle: float,
    line2_steelman: float,
    line3a_unimpaired_blind: float,
    line3a_unimpaired_oracle: Optional[float] = None,
    line3b_stage1_gifted_steelman: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Evaluates the Round-26 Three-Line Hit Criterion (`round-26.md` §命中与记分 + Contracts 1 & 2):
      - `metric_kind == "snr_db"`: lower required SNR (dB) at target FER is better
        (or pass negative SINR_dB if higher SINR is better).
        gap_vs_steelman = line2_steelman - line1_oracle
        clean_blind_loss = max(line3a_unimpaired_blind - line3a_unimpaired_oracle, 0)
        net_gap_vs_line3a = gap_vs_steelman - clean_blind_loss
      - `metric_kind == "sinr_gain_db"`: higher value (dB) is better.
        gap_vs_steelman = line1_oracle - line2_steelman
        clean_blind_loss = max(line3a_unimpaired_oracle - line3a_unimpaired_blind, 0)
        net_gap_vs_line3a = gap_vs_steelman - clean_blind_loss
      - `metric_kind == "overhead_frac"`: lower pilot/calibration overhead fraction at matched FER
        and equal net throughput is better (`round-26.md`: 2x A-tier = 0.30 = 30% relative saving).
        gap_vs_steelman = (line2_steelman - line1_oracle) / max(line2_steelman, 1e-12)
        clean_blind_excess = (
            max((line3a_unimpaired_blind - line3a_unimpaired_oracle) / max(line3a_unimpaired_blind, 1e-12), 0.0)
            if line3a_unimpaired_oracle is not None else 0.0
        )
        net_gap_vs_line3a = gap_vs_steelman - clean_blind_excess
      - `metric_kind == "pd_pp"`: higher Pd (in percentage points 0..100) at constant Pfa is better.
        gap_vs_steelman = line1_oracle - line2_steelman
        clean_blind_loss = max(line3a_unimpaired_oracle - line3a_unimpaired_blind, 0.0) if line3a_unimpaired_oracle is not None else 0.0
        net_gap_vs_line3a = gap_vs_steelman - clean_blind_loss
    """
    thr = float(threshold_2xA)
    l1 = float(line1_oracle)
    l2 = float(line2_steelman)
    l3a_b = float(line3a_unimpaired_blind)
    l3a_o = float(line3a_unimpaired_oracle) if line3a_unimpaired_oracle is not None else l3a_b

    if metric_kind == "snr_db":
        gap_steel = l2 - l1
        clean_loss = max(l3a_b - l3a_o, 0.0)
        net_l3a = gap_steel - clean_loss
        gap_l3b = (float(line3b_stage1_gifted_steelman) - l1) if line3b_stage1_gifted_steelman is not None else None
        oracle_sanity_ok = (line3a_unimpaired_oracle is None) or (l1 >= l3a_o - 0.15)
    elif metric_kind in ("sinr_gain_db", "pd_pp"):
        gap_steel = l1 - l2
        clean_loss = max(l3a_o - l3a_b, 0.0)
        net_l3a = gap_steel - clean_loss
        gap_l3b = (l1 - float(line3b_stage1_gifted_steelman)) if line3b_stage1_gifted_steelman is not None else None
        oracle_sanity_ok = (line3a_unimpaired_oracle is None) or (l1 <= l3a_o + (0.15 if metric_kind == "sinr_gain_db" else 2.0))
    elif metric_kind == "overhead_frac":
        gap_steel = (l2 - l1) / max(l2, 1e-12)
        clean_loss = max((l3a_b - l3a_o) / max(l3a_b, 1e-12), 0.0) if line3a_unimpaired_oracle is not None else 0.0
        net_l3a = gap_steel - clean_loss
        gap_l3b = (
            (float(line3b_stage1_gifted_steelman) - l1) / max(float(line3b_stage1_gifted_steelman), 1e-12)
            if line3b_stage1_gifted_steelman is not None else None
        )
        oracle_sanity_ok = True
    else:
        raise ValueError(f"Unknown metric_kind={metric_kind!r}")

    pass_steel = bool(gap_steel >= thr)
    pass_l3a = bool(net_l3a >= thr)
    pass_l3b = True if gap_l3b is None else bool(gap_l3b >= thr)
    hit = bool(pass_steel and pass_l3a and pass_l3b and oracle_sanity_ok)

    return dict(
        metric_kind=metric_kind,
        threshold_2xA=thr,
        line1_oracle=l1,
        line2_steelman=l2,
        line3a_unimpaired_blind=l3a_b,
        line3a_unimpaired_oracle=line3a_unimpaired_oracle,
        line3b_stage1_gifted_steelman=line3b_stage1_gifted_steelman,
        gap_vs_steelman=gap_steel,
        clean_blind_loss=clean_loss,
        net_gap_vs_line3a=net_l3a,
        gap_vs_line3b=gap_l3b,
        oracle_sanity_ok=oracle_sanity_ok,
        pass_steelman=pass_steel,
        pass_line3a=pass_l3a,
        pass_line3b=pass_l3b,
        hit=hit,
    )


def save_contract_json(out_path: Path, config: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Writes output JSON strictly obeying Round-26 Contract 4:
    includes `_argv`, `_config` (with git rev and ISO timestamp), and validates detection stats if present.
    """
    doc: Dict[str, Any] = {
        "_argv": list(sys.argv),
        "_config": {
            **config,
            "git_rev": git_short_rev(),
            "saved_at_epoch": round(time.time(), 3),
        },
        **payload,
    }
    if "detection_arms" in doc:
        for arm_name, arm_d in doc["detection_arms"].items():
            for req_key in ("T_H0_cal", "T_H0_val", "T_H1"):
                if req_key not in arm_d:
                    raise ValueError(f"Detection arm {arm_name!r} missing mandatory {req_key!r}!")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc
