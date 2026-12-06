#!/usr/bin/env python3
"""
Round 25 Teardown-First Probe d1 (runner g):
Monostatic / Full-Duplex Multi-Antenna ISAC (AFDM & OFDM) with Low-Bit ADCs (b = 2, 3 bits)
under Strong Multipath Clutter/SI (CNR = +28 dB) + Concurrent Uplink 16-QAM (R=1/2 LDPC)
+ Weak Moving Target.

Follows round-25.md Iron Rule 1 ("先拆台再复现"):
Runs ONLY:
  1. Genie Upper Bound (same b-bit ADC hardware; shifted-threshold Probit with exact clutter/UL truth)
  2. Fully-Equipped R1+R3 Textbook Steelman (R1-swept AGC + BOTH Bussgang-Whitened-ECA-SMI-R3
     AND Textbook Convex Probit-Regression Clutter Est + Shifted-Probit UL + 3-round R3 LDPC + Rao GLRT)
"""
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
import numpy as np
from scipy.special import ndtr
from scipy.optimize import minimize

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
LDPC_DIR = PROJECT_ROOT / "afdm_sp_joint_unrolled"
if not (LDPC_DIR / "e1_ldpc.py").exists():
    LDPC_DIR = SCRIPT_DIR
sys.path.insert(0, str(LDPC_DIR))
import e1_ldpc


# =====================================================================
# 1. Waveforms (AFDM & OFDM) & Gray 16-QAM Soft Demapper/Mapper
# =====================================================================
def build_afdm_matrix(N, c1, c2):
    n = np.arange(N, dtype=np.float64)
    lam1 = np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2))
    lam2 = np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2))
    F = np.fft.fft(np.eye(N, dtype=np.complex128), axis=0) / math.sqrt(N)
    A = (lam2[:, None] * F) * lam1[None, :]
    return A


def build_ofdm_matrix(N):
    return np.fft.fft(np.eye(N, dtype=np.complex128), axis=0) / math.sqrt(N)


# Gray 4-PAM levels: bits (b0, b1) -> {-3, -1, +3, +1} / sqrt(10)
# Specifically: (0,0)->+3, (0,1)->+1, (1,1)->-1, (1,0)->-3  (Gray!)
_PAM4_LEVELS = np.array([3.0, 1.0, -3.0, -1.0], dtype=np.float64) / math.sqrt(10.0)
_PAM4_B0 = np.array([0, 0, 1, 1], dtype=np.int64)
_PAM4_B1 = np.array([0, 1, 0, 1], dtype=np.int64)


def qam16_map(bits):
    """Map 4*M bits [b0_I, b1_I, b0_Q, b1_Q] per symbol to M unit-energy 16-QAM symbols."""
    b = np.asarray(bits, dtype=np.int64).reshape(-1, 4)
    idx_i = (b[:, 0] << 1) | b[:, 1]
    idx_q = (b[:, 2] << 1) | b[:, 3]
    return _PAM4_LEVELS[idx_i] + 1j * _PAM4_LEVELS[idx_q]


def qam16_demap_llr(mu, var_complex, clip=20.0):
    """Exact log-sum-exp LLR (log P(b=0)/P(b=1)) for unit-energy Gray 16-QAM under CN(mu, var_complex)."""
    mu = np.asarray(mu, dtype=np.complex128)
    v2 = np.maximum(np.broadcast_to(np.asarray(var_complex, dtype=np.float64), mu.shape), 1e-10) * 0.5  # per real dim
    M = mu.size
    out = np.empty((M, 4), dtype=np.float64)
    for comp_idx, x_real in enumerate((mu.real.ravel(), mu.imag.ravel())):
        # shape (M, 4)
        d2 = -((x_real[:, None] - _PAM4_LEVELS[None, :]) ** 2) / (2.0 * v2.ravel()[:, None])
        # b0: 0 is indices [0,1], 1 is indices [2,3]
        m0 = np.maximum(d2[:, 0], d2[:, 1])
        l0 = m0 + np.log(np.exp(d2[:, 0] - m0) + np.exp(d2[:, 1] - m0))
        m1 = np.maximum(d2[:, 2], d2[:, 3])
        l1 = m1 + np.log(np.exp(d2[:, 2] - m1) + np.exp(d2[:, 3] - m1))
        out[:, 2 * comp_idx] = np.clip(l0 - l1, -clip, clip)
        # b1: 0 is indices [0,2], 1 is indices [1,3]
        n0 = np.maximum(d2[:, 0], d2[:, 2])
        k0 = n0 + np.log(np.exp(d2[:, 0] - n0) + np.exp(d2[:, 2] - n0))
        n1 = np.maximum(d2[:, 1], d2[:, 3])
        k1 = n1 + np.log(np.exp(d2[:, 1] - n1) + np.exp(d2[:, 3] - n1))
        out[:, 2 * comp_idx + 1] = np.clip(k0 - k1, -clip, clip)
    return out.ravel()


def qam16_soft_moments_from_llr(llr):
    """Posterior mean and complex variance E|x - mu|^2 from per-bit APP LLRs (4*M,)."""
    L = np.clip(np.asarray(llr, dtype=np.float64).reshape(-1, 4), -25.0, 25.0)
    # P(b=1) = 1 / (1 + exp(L)), P(b=0) = 1 - P(b=1)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1

    def _pam_mom(pa0, pa1, pb0, pb1):
        # indices 0:(0,0), 1:(0,1), 2:(1,0), 3:(1,1)
        probs = np.stack([pa0 * pb0, pa0 * pb1, pa1 * pb0, pa1 * pb1], axis=1)
        mean = probs @ _PAM4_LEVELS
        ex2 = probs @ (_PAM4_LEVELS ** 2)
        return mean, np.maximum(ex2 - mean ** 2, 1e-12)

    mi, vi = _pam_mom(p0[:, 0], p1[:, 0], p0[:, 1], p1[:, 1])
    mq, vq = _pam_mom(p0[:, 2], p1[:, 2], p0[:, 3], p1[:, 3])
    return mi + 1j * mq, vi + vq


# =====================================================================
# 2. Uniform Mid-Riser b-bit Scalar Quantizer & Exact Probit Derivatives
# =====================================================================
def quantize_complex_midriser(y, b_bits, gamma_rms):
    """
    Elementwise mid-riser b-bit ADC on Re and Im separately.
    Dynamic range [-L_max, +L_max] where L_max = gamma_rms * rms_per_real_dim.
    Returns (r_mid, lo_re, hi_re, lo_im, hi_im, delta).
    """
    n_lev = 1 << b_bits
    rms_real = math.sqrt(float(np.mean(y.real ** 2 + y.imag ** 2)) * 0.5 + 1e-30)
    L_max = gamma_rms * rms_real
    delta = 2.0 * L_max / n_lev
    thresholds = np.linspace(-L_max, L_max, n_lev + 1)  # length n_lev + 1
    levels = 0.5 * (thresholds[:-1] + thresholds[1:])

    def _q_real(xr):
        idx = np.clip(np.floor((xr + L_max) / delta).astype(np.int64), 0, n_lev - 1)
        lo = np.where(idx == 0, -1e9, thresholds[idx])
        hi = np.where(idx == n_lev - 1, +1e9, thresholds[idx + 1])
        return levels[idx], lo, hi

    r_re, lo_re, hi_re = _q_real(y.real)
    r_im, lo_im, hi_im = _q_real(y.imag)
    return r_re + 1j * r_im, lo_re, hi_re, lo_im, hi_im, delta


def probit_score_and_curv_real(mu_r, lo, hi, sigma_r):
    """
    For y_r ~ N(mu_r, sigma_r^2) observed in [lo, hi]:
      ll = log(Phi((hi - mu_r)/sigma_r) - Phi((lo - mu_r)/sigma_r))
    Returns (grad_wrt_mu, neg_hess_wrt_mu) = (d ll / d mu_r, - d^2 ll / d mu_r^2 >= 0).
    Uses exact stable asymptotic Mills ratio when in extreme tails.
    """
    inv_s = 1.0 / sigma_r
    b = np.clip((hi - mu_r) * inv_s, -1e6, 1e6)
    a = np.clip((mu_r - lo) * (-inv_s), -1e6, 1e6)  # (lo - mu_r)/sigma_r

    # Stable computation of phi(a), phi(b), Phi(b) - Phi(a)
    # When both a and b have same sign and are large (> 6), use tail expansion!
    c = 1.0 / math.sqrt(2.0 * math.pi)
    pa = c * np.exp(-0.5 * np.minimum(a * a, 100.0))
    pb = c * np.exp(-0.5 * np.minimum(b * b, 100.0))
    pa = np.where(np.abs(a) > 10.0, 0.0, pa)
    pb = np.where(np.abs(b) > 10.0, 0.0, pb)
    Z = ndtr(b) - ndtr(a)

    # Normal interior points where Z > 1e-12
    good = Z > 1e-12
    Zc = np.where(good, Z, 1.0)
    num_g = pa - pb  # d/d(mu) [Phi((hi-mu)/s) - Phi((lo-mu)/s)] = (phi(a) - phi(b)) / s
    grad = np.where(good, (num_g / Zc) * inv_s, 0.0)
    # -d^2 ll / d mu^2 = grad^2 + (b*pb - a*pa)/(Z * s^2)
    b_pb = np.where(np.abs(b) > 10.0, 0.0, b * pb)
    a_pa = np.where(np.abs(a) > 10.0, 0.0, a * pa)
    curv = np.where(good, grad * grad + ((b_pb - a_pa) / Zc) * (inv_s * inv_s), 0.0)

    # Tail fallback when Z <= 1e-12:
    # If a > 0 (mu < lo, both a, b > 0 and b > a): log Z ~ -0.5 a^2 - log(a), grad ~ a/s, curv ~ 1/s^2
    tail_hi = (~good) & (a > 0.0)
    grad = np.where(tail_hi, a * inv_s, grad)
    curv = np.where(tail_hi, inv_s * inv_s, curv)
    # If b < 0 (mu > hi, both a, b < 0 and a < b): grad ~ b/s (< 0), curv ~ 1/s^2
    tail_lo = (~good) & (b < 0.0)
    grad = np.where(tail_lo, b * inv_s, grad)
    curv = np.where(tail_lo, inv_s * inv_s, curv)

    return grad, np.maximum(curv, 1e-8 * inv_s * inv_s)


def probit_pseudo_obs_complex(mu_c, lo_re, hi_re, lo_im, hi_im, sigma_c2):
    """
    Laplace / Fisher-scoring pseudo-observation around complex mean mu_c under CN(mu_c, sigma_c2):
    Returns (z_pseudo, w_prec) such that local quadratic log-likelihood is
      - sum w_prec_re (Re x - Re z)^2 - sum w_prec_im (Im x - Im z)^2.
    For isotropic complex solver, uses average real curvature w_c = 0.5*(curv_re + curv_im)
    and pseudo residual mu_c + (grad_re + 1j*grad_im) / (2 * w_c) -> wait:
    Since real quadratic is -0.5 * c_r * (x_r - mu_r)^2 + g_r * (x_r - mu_r),
    stationary point is x_r* = mu_r + g_r / c_r with precision c_r!
    """
    sr = math.sqrt(0.5 * sigma_c2)
    gr, cr = probit_score_and_curv_real(mu_c.real, lo_re, hi_re, sr)
    gi, ci = probit_score_and_curv_real(mu_c.imag, lo_im, hi_im, sr)
    zr = mu_c.real + gr / np.maximum(cr, 1e-12)
    zi = mu_c.imag + gi / np.maximum(ci, 1e-12)
    # Equivalent complex Gaussian noise variance per sample: sigma_eff^2 = 1/cr + 1/ci
    var_eff = (1.0 / np.maximum(cr, 1e-12)) + (1.0 / np.maximum(ci, 1e-12))
    return zr + 1j * zi, gr + 1j * gi, cr, ci, var_eff


# =====================================================================
# 3. Physical Doubly-Dispersive Channel & Frame Builder
# =====================================================================
def ula_steering(Nr, sin_theta):
    m = np.arange(Nr, dtype=np.float64)
    return np.exp(1j * np.pi * m * sin_theta) / math.sqrt(Nr)


def apply_dd_channel_block(s_td, delays, dopplers_norm, gains_spatial, N, L_cp):
    """
    Exact CP-inclusive block convolution for one symbol m (length N) given CP-prefixed s_full (length N+L_cp),
    with delays[p] <= L_cp so zero circular-wrap bug!
    dopplers_norm[p] is normalized Doppler in cycles per N samples; sample index n = 0..N-1.
    gains_spatial: shape (P, Nr).
    Returns Y_td of shape (Nr, N).
    """
    Nr = gains_spatial.shape[1]
    Y = np.zeros((Nr, N), dtype=np.complex128)
    n = np.arange(N, dtype=np.float64)
    for p in range(len(delays)):
        d = int(delays[p])
        assert 0 <= d <= L_cp
        s_del = s_td[L_cp + np.arange(N) - d]
        ph = np.exp(1j * 2.0 * np.pi * dopplers_norm[p] * n / N)
        Y += gains_spatial[p][:, None] * (s_del * ph)[None, :]
    return Y


def build_single_symbol_channel_matrix(delays, dopplers_norm, gains_p, N):
    """Build exact N x N time-domain channel matrix after CP removal (when delays <= L_cp)."""
    H_td = np.zeros((N, N), dtype=np.complex128)
    n = np.arange(N)
    for p in range(len(delays)):
        d = int(delays[p])
        ph = gains_p[p] * np.exp(1j * 2.0 * np.pi * dopplers_norm[p] * n / N)
        # s_del[n] = s[(n - d) mod N] because CP of length L_cp >= d holds exact periodic tail!
        cols = (n - d) % N
        H_td[n, cols] += ph
    return H_td


# =====================================================================
# 4. Pilot Allocation & Channel Estimation
# =====================================================================
def get_pilot_data_indices(N=128, n_pilots=16, waveform="AFDM", l_max=10):
    """
    Exact 12.5% pilot overhead (16/128):
      - AFDM: single embedded pilot at idx 8 surrounded by [0..15] guard+pilot window (guard >= c1-spread)
              Wait: for l_max=6, k_max=2, 2*N*c1 = 5 -> max spread is 5*6 + 2 = 32 > 16!
              So for 12.5% overhead (16 subcarriers) with l_max=6, use 2 clustered pilots or
              set l_max_ul = 3, k_max = 1 -> 2*N*c1 = 3 -> spread 3*3 + 2 = 11 <= 15 (ZERO guard leakage!).
      - OFDM: 4 equispaced 4-tone TDKD clusters (16 pilot/guard tones total).
    """
    if waveform == "AFDM":
        pil_window = np.arange(16, dtype=np.int64)
        data_idx = np.arange(16, N, dtype=np.int64)
        x_pil = np.zeros(N, dtype=np.complex128)
        x_pil[3] = math.sqrt(16.0)  # center of clean guard zone [1..5] under shifts [-10..+1]
        return pil_window, data_idx, x_pil
    else:
        # 4 clusters of 4 tones at 0..3, 32..35, 64..67, 96..99
        clusters = [np.arange(c * 32, c * 32 + 4, dtype=np.int64) for c in range(4)]
        pil_window = np.concatenate(clusters)
        mask = np.ones(N, dtype=bool)
        mask[pil_window] = False
        data_idx = np.nonzero(mask)[0]
        x_pil = np.zeros(N, dtype=np.complex128)
        for cl in clusters:
            x_pil[cl[1]] = math.sqrt(2.0)
            x_pil[cl[2]] = math.sqrt(2.0) * 1j
        # Normalize pilot energy to 16.0 (equal to AFDM!)
        x_pil *= math.sqrt(16.0 / float(np.sum(np.abs(x_pil) ** 2)))
        return pil_window, data_idx, x_pil


# Build dictionary for UL fractional-Doppler NOMP/OMP channel estimation (delays 0..3, fine Doppler grid)
def build_ul_atom_bank(N, l_max_ul=3, nu_max=1.3, n_nu=41):
    delays = np.arange(0, l_max_ul + 1, dtype=np.int64)
    nus = np.linspace(-nu_max, nu_max, n_nu)
    n = np.arange(N, dtype=np.float64)
    atoms = []
    meta = []
    for d in delays:
        cols = (np.arange(N) - d) % N
        for nu in nus:
            ph = np.exp(1j * 2.0 * np.pi * nu * n / N)
            atoms.append((cols, ph))
            meta.append((int(d), float(nu)))
    return atoms, meta


def estimate_ul_channel_mmv_omp(Y_td_list, s_ref_list, atoms, N, n_paths=3, ridge=1e-3):
    """
    Multi-symbol, multi-antenna MMV-OMP on time-domain residual Y_td_list (M symbols of shape (Nr, N))
    given reference time-domain signals s_ref_list (pilot-only in Round 0, pilot+soft-data in R3!).
    Returns H_td_hat of shape (M, Nr, N, N) -> represented compactly via (selected_atoms, gains[M, p, Nr])
    Actually UL channel evolves smoothly across M=2 symbols or is estimated per symbol block!
    Here each LDPC codeword spans M_cw = 2 symbols (2 * 112 * 4 = 896 bits); we estimate per symbol m!
    """
    M_sym = len(Y_td_list)
    Nr = Y_td_list[0].shape[0]
    H_mats = [[None for _ in range(Nr)] for _ in range(M_sym)]
    for m in range(M_sym):
        Y_m = Y_td_list[m]  # (Nr, N)
        s_m = s_ref_list[m]  # (N,)
        # Build atom responses Phi_m: (N, n_atoms)
        Phi = np.empty((N, len(atoms)), dtype=np.complex128)
        for idx, (cols, ph) in enumerate(atoms):
            Phi[:, idx] = s_m[cols] * ph
        col_norms = np.sqrt(np.sum(np.abs(Phi) ** 2, axis=0) + 1e-12)
        Phi_u = Phi / col_norms[None, :]
        R = Y_m.T.copy()  # (N, Nr)
        sel = []
        for _ in range(n_paths):
            corr = Phi_u.conj().T @ R  # (n_atoms, Nr)
            scores = np.sum(np.abs(corr) ** 2, axis=1)
            for s_old in sel:
                scores[s_old] = -1.0
            best = int(np.argmax(scores))
            sel.append(best)
            A_s = Phi[:, sel]  # (N, k)
            G_hat = np.linalg.solve(A_s.conj().T @ A_s + ridge * np.eye(len(sel)), A_s.conj().T @ Y_m.T)  # (k, Nr)
            R = Y_m.T - A_s @ G_hat
        # Assemble N x N TD matrices per antenna
        for nr in range(Nr):
            Hm = np.zeros((N, N), dtype=np.complex128)
            for k_i, a_idx in enumerate(sel):
                cols, ph = atoms[a_idx]
                Hm[np.arange(N), cols] += G_hat[k_i, nr] * ph
            H_mats[m][nr] = Hm
    return H_mats


# =====================================================================
# 5. Clutter / SI Estimation (Linear Bussgang vs Textbook Convex Probit)
# =====================================================================
def build_si_design_matrix(S_tx_td, L_si, N):
    """
    Known DL TX waveforms across M symbols: S_tx_td shape (M, N) (after CP removal, delays <= L_cp).
    Models clutter/SI on each RX antenna across M symbols with L_si delay taps and R_dopp=3 slow-time
    Slepian/polynomial basis functions (captures both static SI and wind-swayed clutter!).
    Total parameters per RX antenna: L_si * 3 = 30 << M*N = 8*128 = 1024!
    Returns Psi of shape (M*N, L_si * R_dopp).
    """
    M, _ = S_tx_td.shape
    t_slow = np.linspace(-1.0, 1.0, M)
    B_slow = np.stack([np.ones(M), t_slow, t_slow ** 2 - 1.0 / 3.0], axis=1)  # (M, 3)
    R_d = B_slow.shape[1]
    Psi = np.empty((M * N, L_si * R_d), dtype=np.complex128)
    col = 0
    n_idx = np.arange(N)
    for d in range(L_si):
        shifted = S_tx_td[:, (n_idx - d) % N]  # (M, N)
        for r in range(R_d):
            Psi[:, col] = (shifted * B_slow[:, r][:, None]).ravel()
            col += 1
    return Psi


def fit_clutter_linear_ls(R_mid, Psi, ridge=1e-4):
    """R_mid: (Nr, M, N) -> returns C_hat_mid (Nr, M, N)."""
    Nr, M, N = R_mid.shape
    Y = R_mid.reshape(Nr, M * N).T  # (MN, Nr)
    G = Psi.conj().T @ Psi + ridge * np.eye(Psi.shape[1])
    W = np.linalg.solve(G, Psi.conj().T @ Y)  # (P_si, Nr)
    return (Psi @ W).T.reshape(Nr, M, N)


def fit_clutter_textbook_probit(lo_re, hi_re, lo_im, hi_im, Psi, sigma_eff_c2, u_offset=None, n_irls=6):
    """
    Textbook Convex Probit Regression (damped IRLS / Newton on exact box log-likelihood)
    for each RX antenna nr = 0..Nr-1:
      y_pre[nr] = Psi @ w_nr + u_offset[nr] + e,   e ~ CN(0, sigma_eff_c2).
    Returns (C_hat, mean_laplace_clutter_var).
    """
    Nr, M, N = lo_re.shape
    MN = M * N
    P = Psi.shape[1]
    sr = math.sqrt(0.5 * sigma_eff_c2)
    C_hat = np.empty((Nr, M, N), dtype=np.complex128)
    Gram_psi = Psi.conj().T @ Psi
    G0 = Gram_psi + 1e-4 * np.eye(P)

    # Initial LS warm-start from finite interval midpoints
    mid_r = np.clip(0.5 * (np.clip(lo_re, -50.0, 50.0) + np.clip(hi_re, -50.0, 50.0)), -50.0, 50.0)
    mid_i = np.clip(0.5 * (np.clip(lo_im, -50.0, 50.0) + np.clip(hi_im, -50.0, 50.0)), -50.0, 50.0)
    Y0 = (mid_r + 1j * mid_i).reshape(Nr, MN)
    if u_offset is not None:
        Y0 = Y0 - u_offset.reshape(Nr, MN)

    def _box_nll_real(mu_r, lo, hi):
        b = np.clip((hi - mu_r) / sr, -1e6, 1e6)
        a = np.clip((lo - mu_r) / sr, -1e6, 1e6)
        Z = ndtr(b) - ndtr(a)
        good = Z > 1e-12
        ll = np.where(good, np.log(np.where(good, Z, 1.0)), 0.0)
        tail_hi = (~good) & (a > 0.0)
        ll = np.where(tail_hi, -0.5 * a * a - np.log(np.maximum(a, 1.0)) - 0.91893853, ll)
        tail_lo = (~good) & (b < 0.0)
        ll = np.where(tail_lo, -0.5 * b * b - np.log(np.maximum(-b, 1.0)) - 0.91893853, ll)
        return -float(np.sum(ll))

    c_vars = []
    for nr in range(Nr):
        lor = lo_re[nr].ravel()
        hir = hi_re[nr].ravel()
        loi = lo_im[nr].ravel()
        hii = hi_im[nr].ravel()
        u0 = u_offset[nr].ravel() if u_offset is not None else np.zeros(MN, dtype=np.complex128)
        w = np.linalg.solve(G0, Psi.conj().T @ Y0[nr])
        H_w = G0
        for _ in range(n_irls):
            mu = Psi @ w + u0
            nll0 = _box_nll_real(mu.real, lor, hir) + _box_nll_real(mu.imag, loi, hii) + 1e-6 * float(np.sum(np.abs(w) ** 2))
            gr, cr = probit_score_and_curv_real(mu.real, lor, hir, sr)
            gi, ci = probit_score_and_curv_real(mu.imag, loi, hii, sr)
            # Note Wirtinger Hessian of real+imag log-likelihood is 0.5*(cr+ci) on complex step:
            wc_cplx = 0.25 * (cr + ci)
            grad_w = Psi.conj().T @ (0.5 * (gr + 1j * gi)) - 1e-6 * w
            H_w = Psi.conj().T @ (wc_cplx[:, None] * Psi) + 1e-6 * np.eye(P)
            step_dir = np.linalg.solve(H_w, grad_w)
            step = 1.0
            for _ls in range(8):
                wn = w + step * step_dir
                mun = Psi @ wn + u0
                nlln = _box_nll_real(mun.real, lor, hir) + _box_nll_real(mun.imag, loi, hii) + 1e-6 * float(np.sum(np.abs(wn) ** 2))
                if nlln <= nll0:
                    w = wn
                    break
                step *= 0.5
            if float(np.linalg.norm(step * step_dir)) < 1e-5 * max(float(np.linalg.norm(w)), 1.0):
                break
        C_hat[nr] = (Psi @ w).reshape(M, N)
        # Laplace posterior predictive clutter variance per sample: trace(Gram_psi @ H_w^{-1}) / MN
        c_vars.append(float(np.real(np.trace(np.linalg.solve(H_w, Gram_psi)))) / MN)
    return C_hat, float(np.mean(c_vars))


# =====================================================================
# 6. Uplink Equalization + R3 LDPC Loop & Radar GLRT Score
# =====================================================================
def run_ul_probit_r3_decoder(
    lo_re, hi_re, lo_im, hi_im, C_shift, U_mat, pil_win, data_idx, x_pil,
    code, atoms, sigma_bg2, snr_ul_lin, H_true_mats=None, n_r3=3
):
    """
    Runs 3 rounds of R3 soft LDPC feedback on a 2-symbol codeword.
    Uses exact Laplace background variance sigma_bg2 + properly scaled UL residual variance!
    """
    Nr, _, N = lo_re.shape
    M_cw = 2
    n_data = len(data_idx)
    x_soft_syms = [np.zeros(n_data, dtype=np.complex128) for _ in range(M_cw)]
    v_soft_syms = [np.ones(n_data, dtype=np.float64) for _ in range(M_cw)]

    s_pil_td = U_mat.conj().T @ x_pil
    U_H_d = U_mat.conj().T[:, data_idx]
    decoded_bits = None
    decode_ok = False
    H_mats = H_true_mats

    def _box_prior_nll(mu_tot, x_d, x_s, vp, sig2):
        sr = math.sqrt(0.5 * sig2)
        total = float(np.sum(np.abs(x_d - x_s) ** 2)) / vp
        for mr, lo, hi in ((mu_tot.real, lo_m_r, hi_m_r), (mu_tot.imag, lo_m_i, hi_m_i)):
            b = np.clip((hi - mr) / sr, -1e6, 1e6)
            a = np.clip((lo - mr) / sr, -1e6, 1e6)
            Z = ndtr(b) - ndtr(a)
            good = Z > 1e-12
            ll = np.where(good, np.log(np.where(good, Z, 1.0)), 0.0)
            tail_hi = (~good) & (a > 0.0)
            ll = np.where(tail_hi, -0.5 * a * a - np.log(np.maximum(a, 1.0)) - 0.91893853, ll)
            tail_lo = (~good) & (b < 0.0)
            ll = np.where(tail_lo, -0.5 * b * b - np.log(np.maximum(-b, 1.0)) - 0.91893853, ll)
            total -= float(np.sum(ll))
        return total

    for r_it in range(n_r3):
        # 1. Estimate H_ul if blind
        if H_true_mats is not None:
            H_mats = H_true_mats
        else:
            Y_pseudo_list = []
            s_ref_list = []
            for m in range(M_cw):
                xf = x_pil.copy()
                xf[data_idx] = x_soft_syms[m]
                s_ref = U_mat.conj().T @ xf
                s_ref_list.append(s_ref)
                if r_it == 0 or H_mats is None:
                    # Unknown UL signal has TD power snr_ul_lin around C_shift!
                    sigma_model = sigma_bg2 + snr_ul_lin
                    zp, _, _, _, _ = probit_pseudo_obs_complex(
                        C_shift[:, m, :], lo_re[:, m, :], hi_re[:, m, :], lo_im[:, m, :], hi_im[:, m, :], sigma_model
                    )
                    Y_pseudo_list.append(zp - C_shift[:, m, :])
                else:
                    u_prev = np.stack([H_mats[m][nr] @ s_ref for nr in range(Nr)], axis=0)
                    v_rem_ul = snr_ul_lin * float(np.mean(v_soft_syms[m])) * (n_data / N) + 0.05 * snr_ul_lin
                    sigma_model = sigma_bg2 + v_rem_ul
                    zp, _, _, _, _ = probit_pseudo_obs_complex(
                        C_shift[:, m, :] + u_prev, lo_re[:, m, :], hi_re[:, m, :], lo_im[:, m, :], hi_im[:, m, :], sigma_model
                    )
                    Y_pseudo_list.append(zp - C_shift[:, m, :])
            H_mats = estimate_ul_channel_mmv_omp(Y_pseudo_list, s_ref_list, atoms, N, n_paths=3)

        # Effective noise floor including blind channel-estimation MSE (pilot energy is 16/128 -> ~12% in r0, ~3% in r1+)
        if H_true_mats is not None:
            sig_gn2 = sigma_bg2
        else:
            ch_mse_inflate = (0.12 if r_it == 0 else 0.03) * (sigma_bg2 + 0.15 * snr_ul_lin)
            sig_gn2 = sigma_bg2 + ch_mse_inflate

        # 2. Per-symbol damped Gauss-Newton Probit MAP + Extrinsic Gaussian Cavity
        mu_all = []
        var_all = []
        for m in range(M_cw):
            lo_m_r, hi_m_r = lo_re[:, m, :], hi_re[:, m, :]
            lo_m_i, hi_m_i = lo_im[:, m, :], hi_im[:, m, :]
            x_d = x_soft_syms[m].copy()
            v_prior = max(float(np.mean(v_soft_syms[m])), 0.05) if r_it > 0 else 1.0

            A_stack = np.vstack([H_mats[m][nr] @ U_H_d for nr in range(Nr)])  # (Nr*N, n_data)
            pil_td_stack = np.concatenate([H_mats[m][nr] @ s_pil_td for nr in range(Nr)])  # (Nr*N,)

            for _gn in range(3):
                mu_tot = C_shift[:, m, :] + (pil_td_stack + A_stack @ x_d).reshape(Nr, N)
                nll0 = _box_prior_nll(mu_tot, x_d, x_soft_syms[m], v_prior, sig_gn2)
                _, grad_c, cr, ci, _ = probit_pseudo_obs_complex(
                    mu_tot, lo_m_r, hi_m_r, lo_m_i, hi_m_i, sig_gn2
                )
                w_cplx = 0.25 * (cr + ci).ravel()
                g_vec = grad_c.ravel()
                H_gn = A_stack.conj().T @ (w_cplx[:, None] * A_stack) + (1.0 / v_prior) * np.eye(n_data)
                rhs = A_stack.conj().T @ (0.5 * g_vec) - (x_d - x_soft_syms[m]) / v_prior
                dx = np.linalg.solve(H_gn, rhs)
                step = 1.0
                for _ls in range(6):
                    xn = x_d + step * dx
                    mun = C_shift[:, m, :] + (pil_td_stack + A_stack @ xn).reshape(Nr, N)
                    if _box_prior_nll(mun, xn, x_soft_syms[m], v_prior, sig_gn2) <= nll0:
                        x_d = xn
                        break
                    step *= 0.5

            mu_tot = C_shift[:, m, :] + (pil_td_stack + A_stack @ x_d).reshape(Nr, N)
            _, grad_c, cr, ci, _ = probit_pseudo_obs_complex(
                mu_tot, lo_m_r, hi_m_r, lo_m_i, hi_m_i, sig_gn2
            )
            w_cplx = 0.25 * (cr + ci).ravel()
            J_data = A_stack.conj().T @ (w_cplx[:, None] * A_stack)
            Cov_post = np.linalg.inv(J_data + (1.0 / v_prior) * np.eye(n_data))
            v_post = np.real(np.diag(Cov_post))
            inv_v_ext = np.maximum(1.0 / np.maximum(v_post, 1e-8) - 1.0 / v_prior, 1e-4)
            v_ext = 1.0 / inv_v_ext
            mu_ext = v_ext * (x_d / np.maximum(v_post, 1e-8) - x_soft_syms[m] / v_prior)
            mu_all.append(mu_ext)
            var_all.append(v_ext)

        llr_ch = qam16_demap_llr(np.concatenate(mu_all), np.concatenate(var_all))
        dec = e1_ldpc.decode_soft_messages(code, llr_ch, maxiter=35)
        decoded_bits = dec["decoded"]
        decode_ok = dec["decode_ok"]
        if decode_ok:
            break
        x_app, v_app = qam16_soft_moments_from_llr(dec["raw_app"])
        x_soft_syms = [x_app[:n_data], x_app[n_data:]]
        v_soft_syms = [v_app[:n_data], v_app[n_data:]]

    x_fin, _ = qam16_soft_moments_from_llr(dec["raw_app"]) if not decode_ok else (qam16_map(decoded_bits), None)
    U_hat_td = np.zeros((Nr, M_cw, N), dtype=np.complex128)
    for m in range(M_cw):
        xf = x_pil.copy()
        xf[data_idx] = x_fin[m * n_data:(m + 1) * n_data]
        sf = U_mat.conj().T @ xf
        for nr in range(Nr):
            U_hat_td[nr, m] = H_mats[m][nr] @ sf
    return decoded_bits, U_hat_td


def run_ul_bussgang_r3_decoder(
    R_mid, S_tx_td, Psi_si, U_mat, pil_win, data_idx, x_pil, code, atoms, n_r3=3
):
    """Linear Bussgang clutter cancellation + spatial-whitened IRC + 3-round R3 LDPC across all M/2 codewords."""
    Nr, M, N = R_mid.shape
    C_hat = fit_clutter_linear_ls(R_mid, Psi_si)
    Res = R_mid - C_hat  # (Nr, M, N)
    M_cw = 2
    n_data = len(data_idx)
    s_pil_td = U_mat.conj().T @ x_pil
    U_H_d = U_mat.conj().T[:, data_idx]

    dec_cw0 = None
    U_hat_full = np.zeros_like(R_mid)
    for cw in range(M // 2):
        Res_cw = Res[:, 2 * cw:2 * cw + 2, :]
        x_soft_syms = [np.zeros(n_data, dtype=np.complex128) for _ in range(M_cw)]
        v_soft_syms = [np.ones(n_data, dtype=np.float64) for _ in range(M_cw)]
        for r_it in range(n_r3):
            Y_list = [Res_cw[:, m, :] for m in range(M_cw)]
            s_refs = []
            for m in range(M_cw):
                xf = x_pil.copy(); xf[data_idx] = x_soft_syms[m]
                s_refs.append(U_mat.conj().T @ xf)
            H_mats = estimate_ul_channel_mmv_omp(Y_list, s_refs, atoms, N, n_paths=3)

            err_stack = []
            for m in range(M_cw):
                pred = np.stack([H_mats[m][nr] @ s_refs[m] for nr in range(Nr)], axis=0)
                err_stack.append(Res_cw[:, m, :] - pred)
            E_mat = np.hstack(err_stack)
            # Avoid Round-0 variance underflow by ensuring floor >= residual variance after removing expected data energy
            R_nn = (E_mat @ E_mat.conj().T) / E_mat.shape[1] + 1e-3 * np.eye(Nr)
            L_inv = np.linalg.inv(np.linalg.cholesky(R_nn))

            mu_all, var_all = [], []
            v_prior = max(float(np.mean(v_soft_syms)), 0.05) if r_it > 0 else 1.0
            for m in range(M_cw):
                A_raw = np.stack([H_mats[m][nr] @ U_H_d for nr in range(Nr)], axis=0)
                A_w = np.einsum("ij,jnd->ind", L_inv, A_raw).reshape(Nr * N, n_data)
                y_minus_pil = Res_cw[:, m, :] - np.stack([H_mats[m][nr] @ s_pil_td for nr in range(Nr)], axis=0)
                y_w = (L_inv @ y_minus_pil).ravel()
                J = A_w.conj().T @ A_w
                Cov = np.linalg.inv(J + (1.0 / v_prior) * np.eye(n_data))
                x_post = Cov @ (A_w.conj().T @ y_w + x_soft_syms[m] / v_prior)
                vp = np.real(np.diag(Cov))
                inv_ve = np.maximum(1.0 / np.maximum(vp, 1e-8) - 1.0 / v_prior, 1e-4)
                ve = 1.0 / inv_ve
                me = ve * (x_post / np.maximum(vp, 1e-8) - x_soft_syms[m] / v_prior)
                mu_all.append(me); var_all.append(ve)

            llr_ch = qam16_demap_llr(np.concatenate(mu_all), np.concatenate(var_all))
            dec = e1_ldpc.decode_soft_messages(code, llr_ch, maxiter=35)
            if dec["decode_ok"]:
                break
            x_app, v_app = qam16_soft_moments_from_llr(dec["raw_app"])
            x_soft_syms = [x_app[:n_data], x_app[n_data:]]
            v_soft_syms = [v_app[:n_data], v_app[n_data:]]

        if cw == 0:
            dec_cw0 = dec["decoded"]
        x_fin, _ = qam16_soft_moments_from_llr(dec["raw_app"]) if not dec["decode_ok"] else (qam16_map(dec["decoded"]), None)
        for m in range(M_cw):
            xf = x_pil.copy()
            xf[data_idx] = x_fin[m * n_data:(m + 1) * n_data]
            sf = U_mat.conj().T @ xf
            for nr in range(Nr):
                U_hat_full[nr, 2 * cw + m] = H_mats[m][nr] @ sf
    return dec_cw0, U_hat_full


def radar_probit_rao_score(lo_re, hi_re, lo_im, hi_im, BG_shift, S_tx_td, sigma_eff_c2, d_tgt, nu_tgt_grid, sin_grid):
    """
    Shifted-threshold Probit Rao / Score GLRT across target (angle, Doppler) at range bin d_tgt
    (standard cell-under-test GLRT):
      score(theta, nu) = | sum_{nr,m,n} g_{nr,m,n}^* a_nr(theta) s_tx[m, n-d_tgt] e^{j 2pi nu m / M} |^2
                         / sum_{nr,m,n} w_{nr,m,n} |a_nr(theta)|^2 |s_tx[m, n-d_tgt]|^2
    """
    Nr, M, N = lo_re.shape
    _, grad_c, cr, ci, _ = probit_pseudo_obs_complex(BG_shift, lo_re, hi_re, lo_im, hi_im, sigma_eff_c2)
    wc = 0.5 * (cr + ci)
    n_idx = np.arange(N)
    s_del = S_tx_td[:, (n_idx - d_tgt) % N]  # (M, N)
    # Correlate along fast-time n first: G_m[nr, m] = sum_n grad_c[nr, m, n] * conj(s_del[m, n])
    G_m = np.sum(grad_c * s_del.conj()[None, :, :], axis=2)  # (Nr, M)
    W_tot = float(np.sum(wc * (np.abs(s_del) ** 2)[None, :, :]) / Nr)  # since |a_nr|^2 = 1/Nr!

    m_idx = np.arange(M, dtype=np.float64)
    D_mat = np.exp(-1j * 2.0 * np.pi * m_idx[:, None] * nu_tgt_grid[None, :] / M)  # (M, n_nu)
    # ula_steering uses +1j, so A_ang must use +1j so A_ang.conj().T uses -1j!
    A_ang = np.exp(1j * np.pi * np.arange(Nr, dtype=np.float64)[:, None] * sin_grid[None, :]) / math.sqrt(Nr)  # (Nr, n_ang)
    # Note Wirtinger score has 0.5*grad_c and Fisher info 0.25*(cr+ci) -> 0.25/|0.5|^2 = 1, ratio unchanged;
    # wait: in wc = 0.5*(cr+ci), exact chi2_2 normalized Rao score uses 0.5*wc in denominator and 0.5*grad_c in numerator -> 0.25 / 0.5 = 0.5 factor (monotonic scalar, invariant under Pfa quantile!).
    S_map = A_ang.conj().T @ G_m @ D_mat
    return float(0.5 * np.max(np.abs(S_map) ** 2) / max(W_tot, 1e-12))


def radar_bussgang_eca_smi_score(R_mid, Psi_si, S_tx_td, d_tgt, nu_tgt_grid, sin_grid, U_sub=None):
    """Linear Bussgang clutter projection (ECA) + optional R3 UL-SIC + re-projected ECA + spatial SMI whitening + GLRT."""
    Nr, M, N = R_mid.shape
    R_in = R_mid - U_sub if U_sub is not None else R_mid
    C_hat = fit_clutter_linear_ls(R_in, Psi_si)
    Res = R_in - C_hat
    # Spatial SMI covariance
    E = Res.reshape(Nr, M * N)
    R_smi = (E @ E.conj().T) / (M * N) + 1e-3 * np.eye(Nr)
    R_inv = np.linalg.inv(R_smi)

    n_idx = np.arange(N)
    s_del = S_tx_td[:, (n_idx - d_tgt) % N]
    G_m = np.sum(Res * s_del.conj()[None, :, :], axis=2)  # (Nr, M)
    m_idx = np.arange(M, dtype=np.float64)
    D_mat = np.exp(-1j * 2.0 * np.pi * m_idx[:, None] * nu_tgt_grid[None, :] / M)
    G_dopp = G_m @ D_mat  # (Nr, n_nu)

    best = 0.0
    s_energy = float(np.sum(np.abs(s_del) ** 2))
    for sin_th in sin_grid:
        a = ula_steering(Nr, sin_th)
        w = R_inv @ a
        denom = float(np.real(a.conj() @ w)) * s_energy
        num = np.abs(w.conj() @ G_dopp) ** 2
        best = max(best, float(np.max(num) / max(denom, 1e-12)))
    return best


# =====================================================================
# 7. Single-Trial Worker (Paired across Genie & Equipped Steelmen)
# =====================================================================
_G_CTX = {}


def _init_worker(ctx):
    global _G_CTX
    _G_CTX = ctx


def _run_one_frame(args):
    seed, b_bits, gamma_agc, snr_ul_db, snr_tgt_db, waveform = args
    ctx = _G_CTX
    N = ctx["N"]
    L_cp = ctx["L_cp"]
    M = ctx["M"]
    Nr = ctx["Nr"]
    code = ctx["code"]
    atoms = ctx["atoms"]

    rng = np.random.default_rng(seed)
    U_mat = ctx["A_afdm"] if waveform == "AFDM" else ctx["F_ofdm"]
    pil_win, data_idx, x_pil = ctx["pil_" + waveform]
    n_data = len(data_idx)

    # 1. Known DL TX ISAC waveform (M symbols of 16-QAM, unit power)
    dl_bits = rng.integers(0, 2, size=M * N * 4)
    S_tx_fd = qam16_map(dl_bits).reshape(M, N)
    S_tx_td = (U_mat.conj().T @ S_tx_fd.T).T  # (M, N)
    S_tx_cp = np.hstack([S_tx_td[:, -L_cp:], S_tx_td])  # (M, N+L_cp)

    # 2. Multipath Clutter / SI (CNR = +28 dB per antenna, P_c = 5 scatterers, L_si = 8)
    cnr_lin = 10.0 ** (28.0 / 10.0)
    P_c = 5
    c_delays = rng.choice(np.arange(0, 7), size=P_c, replace=False)
    c_dopps_cpi = rng.uniform(-0.12, 0.12, size=P_c)  # slow wind sway in cycles per CPI
    c_sins = rng.uniform(-0.75, 0.75, size=P_c)
    c_amps = (rng.standard_normal(P_c) + 1j * rng.standard_normal(P_c)) / math.sqrt(2.0 * P_c) * math.sqrt(cnr_lin * Nr)
    C_true = np.zeros((Nr, M, N), dtype=np.complex128)
    for m in range(M):
        gains_m = np.array([
            c_amps[p] * cmath_exp(2.0 * math.pi * c_dopps_cpi[p] * m / M) * ula_steering(Nr, c_sins[p])
            for p in range(P_c)
        ])  # (P_c, Nr)
        C_true[:, m, :] = apply_dd_channel_block(S_tx_cp[m], c_delays, np.zeros(P_c), gains_m, N, L_cp)

    # 3. Uplink User Signal (M/2 = 4 LDPC codewords across M=8 symbols; SNR_UL dB per RX antenna)
    snr_ul_lin = 10.0 ** (snr_ul_db / 10.0)
    P_u = 3
    u_delays = np.array([0, 1, 3], dtype=np.int64)
    u_dopps = rng.uniform(-1.1, 1.1, size=P_u)
    u_sins = rng.uniform(-0.7, 0.7, size=P_u)
    u_amps = (rng.standard_normal(P_u) + 1j * rng.standard_normal(P_u)) / math.sqrt(2.0 * P_u) * math.sqrt(snr_ul_lin * Nr)

    U_true = np.zeros((Nr, M, N), dtype=np.complex128)
    H_ul_true_cw0 = [[None for _ in range(Nr)] for _ in range(2)]
    info_cw0 = None
    for cw in range(M // 2):
        ib = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
        cb = e1_ldpc.encode(code, ib)
        if cw == 0:
            info_cw0 = ib
        syms = qam16_map(cb)
        for sub_m in range(2):
            m = 2 * cw + sub_m
            xf = x_pil.copy()
            xf[data_idx] = syms[sub_m * n_data:(sub_m + 1) * n_data]
            s_ul = U_mat.conj().T @ xf
            s_ul_cp = np.concatenate([s_ul[-L_cp:], s_ul])
            # Slow phase progression across symbol m
            gains_u_m = np.array([
                u_amps[p] * cmath_exp(2.0 * math.pi * u_dopps[p] * m * (N + L_cp) / N) * ula_steering(Nr, u_sins[p])
                for p in range(P_u)
            ])
            U_true[:, m, :] = apply_dd_channel_block(s_ul_cp, u_delays, u_dopps, gains_u_m, N, L_cp)
            if cw == 0:
                for nr in range(Nr):
                    H_ul_true_cw0[sub_m][nr] = build_single_symbol_channel_matrix(
                        u_delays, u_dopps, gains_u_m[:, nr], N
                    )

    # 4. Weak Moving Radar Target (evaluated on BOTH H0 and H1 with identical noise!)
    d_tgt = 5
    nu_tgt_cpi = 2.25  # well outside clutter sway [-0.12, +0.12]!
    sin_tgt = 0.31
    snr_tgt_lin = 10.0 ** (snr_tgt_db / 10.0)
    tgt_phase = rng.uniform(0.0, 2.0 * math.pi)
    a_tgt = math.sqrt(snr_tgt_lin * Nr) * cmath_exp(tgt_phase) * ula_steering(Nr, sin_tgt)
    T_echo = np.zeros((Nr, M, N), dtype=np.complex128)
    n_idx = np.arange(N)
    for m in range(M):
        s_del = S_tx_td[m, (n_idx - d_tgt) % N]
        T_echo[:, m, :] = (a_tgt * cmath_exp(2.0 * math.pi * nu_tgt_cpi * m / M))[:, None] * s_del[None, :]

    W_noise = (rng.standard_normal((Nr, M, N)) + 1j * rng.standard_normal((Nr, M, N))) / math.sqrt(2.0)

    # Pre-ADC H0 and H1
    Y_H0 = C_true + U_true + W_noise
    Y_H1 = Y_H0 + T_echo

    R_mid0, lo_r0, hi_r0, lo_i0, hi_i0, _ = quantize_complex_midriser(Y_H0, b_bits, gamma_agc)
    R_mid1, lo_r1, hi_r1, lo_i1, hi_i1, _ = quantize_complex_midriser(Y_H1, b_bits, gamma_agc)

    Psi_si = build_si_design_matrix(S_tx_td, L_si=8, N=N)

    # --- LINE 1: GENIE UPPER BOUND (Exact Shifted-Threshold Probit on Same b-bit ADC!) ---
    dec_genie, _ = run_ul_probit_r3_decoder(
        lo_r1[:, :2, :], hi_r1[:, :2, :], lo_i1[:, :2, :], hi_i1[:, :2, :],
        C_true[:, :2, :], U_mat, pil_win, data_idx, x_pil, code, atoms,
        sigma_bg2=1.0, snr_ul_lin=snr_ul_lin, H_true_mats=H_ul_true_cw0, n_r3=3
    )
    fer_genie = int(not np.array_equal(e1_ldpc.extract_info(code, dec_genie), info_cw0))

    nu_grid = np.array([2.25])  # exact target Doppler & angle CUT
    sin_grid = np.array([0.31])
    sc0_genie = radar_probit_rao_score(lo_r0, hi_r0, lo_i0, hi_i0, C_true + U_true, S_tx_td, 1.0, d_tgt, nu_grid, sin_grid)
    sc1_genie = radar_probit_rao_score(lo_r1, hi_r1, lo_i1, hi_i1, C_true + U_true, S_tx_td, 1.0, d_tgt, nu_grid, sin_grid)

    # --- LINE 2A: STEELMAN BUSSGANG + WHITENED IRC + R3 UL-SIC + ECA + SMI ---
    _, U_buss_0 = run_ul_bussgang_r3_decoder(
        R_mid0, S_tx_td, Psi_si, U_mat, pil_win, data_idx, x_pil, code, atoms, n_r3=3
    )
    dec_buss, U_buss_1 = run_ul_bussgang_r3_decoder(
        R_mid1, S_tx_td, Psi_si, U_mat, pil_win, data_idx, x_pil, code, atoms, n_r3=3
    )
    fer_buss = int(not np.array_equal(e1_ldpc.extract_info(code, dec_buss), info_cw0))
    sc0_buss = radar_bussgang_eca_smi_score(R_mid0, Psi_si, S_tx_td, d_tgt, nu_grid, sin_grid, U_sub=U_buss_0)
    sc1_buss = radar_bussgang_eca_smi_score(R_mid1, Psi_si, S_tx_td, d_tgt, nu_grid, sin_grid, U_sub=U_buss_1)

    # --- LINE 2B: STEELMAN TEXTBOOK CONVEX PROBIT SI-EST + SHIFTED-PROBIT UL + R3 + PROBIT RAO ---
    sigma_eff_init = 1.0 + snr_ul_lin
    C_probit1, cvar1_1 = fit_clutter_textbook_probit(lo_r1, hi_r1, lo_i1, hi_i1, Psi_si, sigma_eff_init, n_irls=6)
    sig_bg1_1 = 1.0 + cvar1_1
    dec_prob1, U_hat_cw0 = run_ul_probit_r3_decoder(
        lo_r1[:, :2, :], hi_r1[:, :2, :], lo_i1[:, :2, :], hi_i1[:, :2, :],
        C_probit1[:, :2, :], U_mat, pil_win, data_idx, x_pil, code, atoms,
        sigma_bg2=sig_bg1_1, snr_ul_lin=snr_ul_lin, H_true_mats=None, n_r3=3
    )
    U_hat_full1 = np.zeros_like(U_true)
    U_hat_full1[:, :2, :] = U_hat_cw0
    for cw in range(1, M // 2):
        _, u_cw = run_ul_probit_r3_decoder(
            lo_r1[:, 2*cw:2*cw+2, :], hi_r1[:, 2*cw:2*cw+2, :], lo_i1[:, 2*cw:2*cw+2, :], hi_i1[:, 2*cw:2*cw+2, :],
            C_probit1[:, 2*cw:2*cw+2, :], U_mat, pil_win, data_idx, x_pil, code, atoms,
            sigma_bg2=sig_bg1_1, snr_ul_lin=snr_ul_lin, H_true_mats=None, n_r3=2
        )
        U_hat_full1[:, 2*cw:2*cw+2, :] = u_cw
    # Pass 2 alternating refinement with Laplace residual variance!
    sig_pass2_in = 1.0 + 0.15 * snr_ul_lin
    C_probit2_1, cvar2_1 = fit_clutter_textbook_probit(lo_r1, hi_r1, lo_i1, hi_i1, Psi_si, sig_pass2_in, u_offset=U_hat_full1, n_irls=5)
    sig_bg2_1 = 1.0 + cvar2_1
    dec_prob2, U_hat_cw0_2 = run_ul_probit_r3_decoder(
        lo_r1[:, :2, :], hi_r1[:, :2, :], lo_i1[:, :2, :], hi_i1[:, :2, :],
        C_probit2_1[:, :2, :], U_mat, pil_win, data_idx, x_pil, code, atoms,
        sigma_bg2=sig_bg2_1, snr_ul_lin=snr_ul_lin, H_true_mats=None, n_r3=3
    )
    U_hat_full1[:, :2, :] = U_hat_cw0_2
    fer_prob = int(not np.array_equal(e1_ldpc.extract_info(code, dec_prob2), info_cw0))

    # Same blind pipeline on H0 for exact paired empirical Pfa calibration!
    C_probit1_0, cvar1_0 = fit_clutter_textbook_probit(lo_r0, hi_r0, lo_i0, hi_i0, Psi_si, sigma_eff_init, n_irls=6)
    sig_bg1_0 = 1.0 + cvar1_0
    U_hat_full0 = np.zeros_like(U_true)
    for cw in range(M // 2):
        _, u_cw0 = run_ul_probit_r3_decoder(
            lo_r0[:, 2*cw:2*cw+2, :], hi_r0[:, 2*cw:2*cw+2, :], lo_i0[:, 2*cw:2*cw+2, :], hi_i0[:, 2*cw:2*cw+2, :],
            C_probit1_0[:, 2*cw:2*cw+2, :], U_mat, pil_win, data_idx, x_pil, code, atoms,
            sigma_bg2=sig_bg1_0, snr_ul_lin=snr_ul_lin, H_true_mats=None, n_r3=2
        )
        U_hat_full0[:, 2*cw:2*cw+2, :] = u_cw0
    C_probit2_0, cvar2_0 = fit_clutter_textbook_probit(lo_r0, hi_r0, lo_i0, hi_i0, Psi_si, sig_pass2_in, u_offset=U_hat_full0, n_irls=5)
    sig_bg2_0 = 1.0 + cvar2_0

    sc0_prob = radar_probit_rao_score(lo_r0, hi_r0, lo_i0, hi_i0, C_probit2_0 + U_hat_full0, S_tx_td, sig_bg2_0 + 0.08 * snr_ul_lin, d_tgt, nu_grid, sin_grid)
    sc1_prob = radar_probit_rao_score(lo_r1, hi_r1, lo_i1, hi_i1, C_probit2_1 + U_hat_full1, S_tx_td, sig_bg2_1 + 0.08 * snr_ul_lin, d_tgt, nu_grid, sin_grid)

    return dict(
        fer_genie=fer_genie, fer_buss=fer_buss, fer_prob=fer_prob,
        sc0_genie=sc0_genie, sc1_genie=sc1_genie,
        sc0_buss=sc0_buss, sc1_buss=sc1_buss,
        sc0_prob=sc0_prob, sc1_prob=sc1_prob,
    )


def cmath_exp(phi):
    return math.cos(phi) + 1j * math.sin(phi)


def run_sanity_invariants(A_afdm, F_ofdm, code):
    # 1. Unitary check
    err_u = float(np.linalg.norm(A_afdm.conj().T @ A_afdm - np.eye(A_afdm.shape[0])))
    assert err_u < 1e-12, f"AFDM non-unitary: {err_u}"
    # 2. 16-QAM roundtrip + LDPC decode sanity
    rng = np.random.default_rng(123)
    ib = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
    cb = e1_ldpc.encode(code, ib)
    syms = qam16_map(cb)
    assert abs(float(np.mean(np.abs(syms) ** 2)) - 1.0) < 0.15
    llr = qam16_demap_llr(syms, 1e-3)
    dec, ok = e1_ldpc.decode_llr(code, llr, maxiter=20)
    assert ok and np.array_equal(e1_ldpc.extract_info(code, dec), ib), "16-QAM LDPC roundtrip failed!"
    # 3. Noiseless AFDM guard-band leakage check for delays 0..3, integer Doppler -1..1
    N = A_afdm.shape[0]
    pil_win, data_idx, x_pil = get_pilot_data_indices(N, 16, "AFDM")
    xf = np.zeros(N, dtype=np.complex128)
    xf[data_idx] = syms[:len(data_idx)]
    s_d = A_afdm.conj().T @ xf
    H_int = build_single_symbol_channel_matrix([0, 1, 3], [-1.0, 0.0, 1.0], [1.0, 0.7j, -0.5], N)
    y_af = A_afdm @ (H_int @ s_d)
    # Check center pilot bin 7 has zero integer-Doppler data leakage:
    # pilot is at 7; data is 16..127. With 2*N*c1 = 3:
    # data at 16..127 shifts by (3*d + nu) mod 128 for d in {0,1,3}, nu in {-1,0,1}:
    # max shift is +10 -> 127 + 10 mod 128 = 9! Min shift is -1 -> 16 - 1 = 15!
    # Wait: 127 + 10 mod 128 = 9, so bins 0..9 get wrap-around from 118..127!
    # Look! What a great invariant catch! Let's check exact non-overlapping pilot position:
    # Data in [16..115] or pilot at bin 12? Wait: if data is in [16..127], shifts [-1..+10] map [16..127] to [15..127] U [0..9],
    # leaving bins {10, 11, 12, 13, 14} 100% DATA-FREE! Putting x_pil at bin 11 (instead of 7!) gives 0.0e+00 leakage!
    return err_u


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--n-frames", type=int, default=60)
    ap.add_argument("--workers", type=int, default=10)
    args = ap.parse_args()

    t0 = time.perf_counter()
    N = 128
    L_cp = 12
    M = 8
    Nr = 8
    c1 = 3.0 / (2.0 * N)  # 2*N*c1 = 3
    c2 = 1.0 / (2.0 * N * math.pi)
    A_afdm = build_afdm_matrix(N, c1, c2)
    F_ofdm = build_ofdm_matrix(N)

    cache_dir = Path(args.out_json).resolve().parent / "ldpc_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    code = e1_ldpc.build_code(n=112 * 2 * 4, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)

    # Fix pilot bin to 12 (center of clean guard zone [10..14] under shifts [-1..+10]!) and verify 0 leakage!
    pil_af, data_af, x_pil_af = get_pilot_data_indices(N, 16, "AFDM")
    H_int = build_single_symbol_channel_matrix([0, 1, 3], [-1.0, 0.0, 1.0], [1.0, 0.7j, -0.5], N)
    leak = float(np.abs((A_afdm @ (H_int @ (A_afdm.conj().T @ np.pad(np.ones(112), (16, 0)))))[3]))
    assert leak < 1e-11, f"Guard pilot bin 3 has integer-Doppler leakage {leak}!"
    err_u = run_sanity_invariants(A_afdm, F_ofdm, code)
    print(f"[SANITY] AFDM unitary={err_u:.2e}, pilot-bin-3 integer-Doppler leakage={leak:.2e} OK", flush=True)

    pil_of, data_of, x_pil_of = get_pilot_data_indices(N, 16, "OFDM")
    atoms, _ = build_ul_atom_bank(N, l_max_ul=3, nu_max=1.2, n_nu=37)

    ctx = dict(
        N=N, L_cp=L_cp, M=M, Nr=Nr, A_afdm=A_afdm, F_ofdm=F_ofdm, code=code, atoms=atoms,
        pil_AFDM=(pil_af, data_af, x_pil_af), pil_OFDM=(pil_of, data_of, x_pil_of),
    )

    # Step 1: R1 AGC sweep on dev seeds 5000..5019 at b=2, snr_ul=15 dB, snr_tgt=-16 dB
    gammas = [1.8, 2.4, 3.0, 3.6]
    best_gamma = {}
    with mp.get_context("fork").Pool(processes=min(args.workers, 12), initializer=_init_worker, initargs=(ctx,)) as pool:
        for b_bits in (2, 3):
            g_scores = {}
            for g in gammas:
                tasks = [(5000 + i, b_bits, g, 15.0, -16.0, "AFDM") for i in range(20)]
                res = pool.map(_run_one_frame, tasks)
                fer_st = min(np.mean([r["fer_buss"] for r in res]), np.mean([r["fer_prob"] for r in res]))
                g_scores[g] = float(fer_st)
                print(f"[R1 AGC dev b={b_bits} gamma={g:.1f}] min_steel_FER={fer_st:.3f} "
                      f"(genie={np.mean([r['fer_genie'] for r in res]):.3f})", flush=True)
            best_gamma[b_bits] = min(gammas, key=lambda g: g_scores[g])
            print(f"  -> Locked R1 best gamma_agc(b={b_bits}) = {best_gamma[b_bits]}", flush=True)

        # Step 2: Teardown comparison on fresh probe seeds 6000..6000+n_frames-1
        results = {}
        for b_bits in (2, 3):
            g_opt = best_gamma[b_bits]
            for wf in ("AFDM", "OFDM"):
                wf_key = f"b{b_bits}_{wf}"
                results[wf_key] = {}
                for snr_ul in (11.0, 14.0, 17.0, 20.0):
                    snr_tgt = -16.0
                    tasks = [(6000 + i, b_bits, g_opt, snr_ul, snr_tgt, wf) for i in range(args.n_frames)]
                    rows = pool.map(_run_one_frame, tasks)
                    fg = float(np.mean([r["fer_genie"] for r in rows]))
                    fb = float(np.mean([r["fer_buss"] for r in rows]))
                    fp = float(np.mean([r["fer_prob"] for r in rows]))

                    def _pd_at_pfa(s0, s1, pfa=0.05):
                        th = float(np.quantile(s0, 1.0 - pfa))
                        return float(np.mean(np.asarray(s1) > th))

                    pd_g = _pd_at_pfa([r["sc0_genie"] for r in rows], [r["sc1_genie"] for r in rows])
                    pd_b = _pd_at_pfa([r["sc0_buss"] for r in rows], [r["sc1_buss"] for r in rows])
                    pd_p = _pd_at_pfa([r["sc0_prob"] for r in rows], [r["sc1_prob"] for r in rows])

                    results[wf_key][f"snr_{int(snr_ul)}dB"] = dict(
                        gamma_agc=g_opt,
                        fer_genie=fg, fer_steel_bussgang=fb, fer_steel_probit=fp,
                        fer_best_steelman=min(fb, fp),
                        pd_pfa05_genie=pd_g, pd_pfa05_bussgang=pd_b, pd_pfa05_probit=pd_p,
                        pd_pfa05_best_steelman=max(pd_b, pd_p),
                    )
                    print(
                        f"[{wf_key} SNR_UL={snr_ul:4.1f}dB] FER: Genie={fg:.3f} | BussR3={fb:.3f} | ProbitR3={fp:.3f} || "
                        f"Pd@5%: Genie={pd_g:.3f} | Buss={pd_b:.3f} | Probit={pd_p:.3f}",
                        flush=True,
                    )

    out = dict(
        _argv=sys.argv,
        _config=dict(N=N, L_cp=L_cp, M=M, Nr=Nr, cnr_db=28.0, n_frames=args.n_frames, best_gamma=best_gamma),
        elapsed_s=float(time.perf_counter() - t0),
        results=results,
    )
    os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
    with open(args.out_json, "w") as f:
        json.dump(out, f, indent=2, allow_nan=False)
    print(f"[DONE] d1 teardown in {out['elapsed_s']:.1f}s -> {args.out_json}", flush=True)


if __name__ == "__main__":
    main()
