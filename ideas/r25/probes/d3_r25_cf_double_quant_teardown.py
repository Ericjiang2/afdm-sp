#!/usr/bin/env python3
"""
Round 25 Teardown-First Probe d3 (runner g):
Anchored on Demir & Bjornson, "Joint Impact of ADC and Fronthaul Quantization in Cell-Free
Massive MIMO-OFDM Uplink," arXiv:2601.06483v1 (Jan 2026), Sec. II-V (explicit future work: CPU detection).

Setting (exact Demir'26 Sec. IV geometry & double quantization):
  - L = 6 APs in 500m x 500m UMi Street Canyon (fc = 7.5 GHz, height diff 10m), N = 4 antennas/AP,
    K = 8 single-antenna UEs (locally 2x underdetermined N=4 < K=8 at EVERY AP; globally LN=24 > K=8!).
  - M = 256 OFDM subcarriers, R = 6 multipath taps, M_used = 112 active data subcarriers (16-QAM, R=1/2 LDPC),
    64 pilot subcarriers, 80 null guard subcarriers.
  - Perfect CSI given to ALL methods (matching Demir'26 Sec. III) so ZERO channel-estimation confound!
  - Hardware constraints:
      Stage 1 (TD at APs): b_ADC in {3, 4} bits/real-dim symmetric Lloyd-Max quantizer on all M=256 TD samples.
      Stage 2 (FD Fronthaul AP->CPU): b_frt = 2 bits/real-dim = 16 bits per active subcarrier per AP!

Runs ONLY:
  1. Genie Upper Bounds (same b_ADC hardware!):
     - Genie_InfFrt: unquantized fronthaul (b_frt = inf) + Multi-AP Probit pseudo-obs + 4-round R3 LDPC-PIC.
     - Genie_SameFrt2_WzOracle: EXACT SAME b_frt = 2 (16 bits/subcarrier/AP)! Before fronthaul quantization at AP l,
       Oracle subtracts the K - N = 4 UEs that have strong global SNR elsewhere (Wyner-Ziv side-info bound),
       quantizes residual via KL + Reverse-Waterfilling at 16 bits/subcarrier, and CPU adds them back + R3 LDPC-PIC!
  2. Fully-Equipped R1+R3 Textbook Steelman (best envelope of 3 baselines):
     - Steel_DirectFD_R3: Demir'26 Benchmark + CPU AQNM-Whitened Multi-AP IRC + 4-round R3 LDPC-PIC.
     - Steel_Demir26_ADMM_R3: Demir'26 20-iter Per-AP ADMM (R1-swept rho) + Scalar LM Fronthaul + Whitened IRC + R3.
     - Steel_Probit_KLWaterfill_R3: Per-AP Convex Probit TD Reconstruction + Per-Subcarrier KL Eigen-Transform
       + Optimal Integer Reverse-Waterfilling Bit Allocation (sum b_i = 8 bits/real-dim) + Eigen-AQNM IRC + R3!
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

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
LDPC_DIR = PROJECT_ROOT / "afdm_sp_joint_unrolled"
if not (LDPC_DIR / "e1_ldpc.py").exists():
    LDPC_DIR = SCRIPT_DIR
sys.path.insert(0, str(LDPC_DIR))
import e1_ldpc


# =====================================================================
# 1. Exact Gaussian Optimal Symmetric Lloyd-Max Codebooks (b = 1..5 bits/real-dim)
# =====================================================================
# Standard unit-variance N(0, 1) symmetric Lloyd-Max levels, thresholds, and MSE distortion eta_b:
_LM_TABLE = {
    0: dict(levels=np.array([0.0]), thresh=np.array([-1e9, 1e9]), eta=1.0),
    1: dict(
        levels=np.array([-0.79788456, 0.79788456]),
        thresh=np.array([-1e9, 0.0, 1e9]),
        eta=0.36338023,
    ),
    2: dict(
        levels=np.array([-1.5104176, -0.4527800, 0.4527800, 1.5104176]),
        thresh=np.array([-1e9, -0.9815988, 0.0, 0.9815988, 1e9]),
        eta=0.1174810,
    ),
    3: dict(
        levels=np.array([-2.151945, -1.343909, -0.756005, -0.245094,
                         0.245094, 0.756005, 1.343909, 2.151945]),
        thresh=np.array([-1e9, -1.747927, -1.049957, -0.500550, 0.0,
                         0.500550, 1.049957, 1.747927, 1e9]),
        eta=0.034542,
    ),
    4: dict(
        # Optimal 16-level symmetric Lloyd-Max for N(0,1) (Max 1960 Table I)
        levels=np.array([
            -2.7326, -2.0690, -1.6180, -1.2562, -0.9423, -0.6568, -0.3880, -0.1284,
            0.1284, 0.3880, 0.6568, 0.9423, 1.2562, 1.6180, 2.0690, 2.7326
        ]),
        thresh=np.array([
            -1e9, -2.4008, -1.8435, -1.4371, -1.0993, -0.7996, -0.5224, -0.2582, 0.0,
            0.2582, 0.5224, 0.7996, 1.0993, 1.4371, 1.8435, 2.4008, 1e9
        ]),
        eta=0.009497,
    ),
    5: dict(
        # 32-level high-res uniform-tail optimized for N(0,1)
        levels=None, thresh=None, eta=0.002499
    ),
}
# Populate b=5 via 50 Lloyd-Max iterations on deterministic grid at import time (< 2 ms)
def _build_lm_5():
    x = np.linspace(-5.5, 5.5, 40001)
    dx = x[1] - x[0]
    pdf = np.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)
    lv = np.linspace(-3.1, 3.1, 32)
    for _ in range(80):
        th = np.concatenate([[-1e9], 0.5 * (lv[:-1] + lv[1:]), [1e9]])
        for i in range(32):
            m = (x >= th[i]) & (x < th[i + 1])
            w = np.sum(pdf[m]) * dx
            if w > 1e-12:
                lv[i] = np.sum(x[m] * pdf[m]) * dx / w
        lv = 0.5 * (lv - lv[::-1])
    th = np.concatenate([[-1e9], 0.5 * (lv[:-1] + lv[1:]), [1e9]])
    idx = np.searchsorted(th[1:-1], x)
    eta = float(np.sum(((x - lv[idx]) ** 2) * pdf) * dx)
    _LM_TABLE[5] = dict(levels=lv, thresh=th, eta=eta)
_build_lm_5()


def lloyd_max_quantize_complex(z, b_bits, rms_complex=None):
    """
    Quantize complex array z elementwise (Re and Im separately) using N(0,1) Lloyd-Max scaled by rms_real.
    Note: for Lloyd-Max, E[x * q(x)] = E[q(x)^2] = (1 - eta) * sigma^2!
    So exact Bussgang linear model is:
      q(z) = (1 - eta) * z + e_q,   with E[|e_q|^2] = eta * (1 - eta) * sigma_c^2,
      OR unbiassed MMSE reconstruction z_hat = q(z) (already conditional expectation E[z | bin]!),
      Wait: for Lloyd-Max, level l_d = E[x | x in bin_d], so E[(x - q(x)) q(x)] == 0 (reverse orthogonality!),
      while Bussgang forward decomposition is q(x) = (1 - eta) x + d_B with E[x d_B] = 0 and Var(d_B) = eta(1-eta)sigma^2,
      so dividing q(x) by (1 - eta) gives:
        q(x) / (1 - eta) = x + w_aqnm,   with E[x w_aqnm] = 0 and Var(w_aqnm) = (eta / (1 - eta)) * sigma^2!
    Returns (q_val, lo_re, hi_re, lo_im, hi_im, sigma_c2, eta).
    """
    if b_bits <= 0:
        z0 = np.zeros_like(z, dtype=np.complex128)
        return z0, None, None, None, None, 1.0, 1.0
    entry = _LM_TABLE[b_bits]
    lv = entry["levels"]
    th = entry["thresh"]
    eta = entry["eta"]
    if rms_complex is None:
        sigma_c2 = float(np.mean(np.abs(z) ** 2)) + 1e-30
    else:
        sigma_c2 = float(rms_complex ** 2) + 1e-30
    sr = math.sqrt(0.5 * sigma_c2)
    lv_s = lv * sr
    th_s = th.copy()
    th_s[1:-1] *= sr

    ir = np.searchsorted(th_s[1:-1], z.real)
    ii = np.searchsorted(th_s[1:-1], z.imag)
    q = lv_s[ir] + 1j * lv_s[ii]
    return q, th_s[ir], th_s[ir + 1], th_s[ii], th_s[ii + 1], sigma_c2, eta


# =====================================================================
# 2. Gray 16-QAM Mapper, Demapper & Soft Moments
# =====================================================================
_PAM4 = np.array([3.0, 1.0, -3.0, -1.0], dtype=np.float64) / math.sqrt(10.0)


def qam16_map(bits):
    b = np.asarray(bits, dtype=np.int64).reshape(-1, 4)
    return _PAM4[(b[:, 0] << 1) | b[:, 1]] + 1j * _PAM4[(b[:, 2] << 1) | b[:, 3]]


def qam16_demap_llr(mu, var_c, clip=20.0):
    mu = np.asarray(mu, dtype=np.complex128)
    v2 = np.maximum(np.broadcast_to(np.asarray(var_c, dtype=np.float64), mu.shape), 1e-10) * 0.5
    out = np.empty((mu.size, 4), dtype=np.float64)
    for ci, xr in enumerate((mu.real.ravel(), mu.imag.ravel())):
        d2 = -((xr[:, None] - _PAM4[None, :]) ** 2) / (2.0 * v2.ravel()[:, None])
        m0 = np.maximum(d2[:, 0], d2[:, 1]); l0 = m0 + np.log(np.exp(d2[:, 0] - m0) + np.exp(d2[:, 1] - m0))
        m1 = np.maximum(d2[:, 2], d2[:, 3]); l1 = m1 + np.log(np.exp(d2[:, 2] - m1) + np.exp(d2[:, 3] - m1))
        out[:, 2 * ci] = np.clip(l0 - l1, -clip, clip)
        n0 = np.maximum(d2[:, 0], d2[:, 2]); k0 = n0 + np.log(np.exp(d2[:, 0] - n0) + np.exp(d2[:, 2] - n0))
        n1 = np.maximum(d2[:, 1], d2[:, 3]); k1 = n1 + np.log(np.exp(d2[:, 1] - n1) + np.exp(d2[:, 3] - n1))
        out[:, 2 * ci + 1] = np.clip(k0 - k1, -clip, clip)
    return out.ravel()


def qam16_soft_moments(llr):
    L = np.clip(np.asarray(llr, dtype=np.float64).reshape(-1, 4), -25.0, 25.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1

    def _m(a0, a1, b0, b1):
        pr = np.stack([a0 * b0, a0 * b1, a1 * b0, a1 * b1], axis=1)
        mn = pr @ _PAM4
        return mn, np.maximum(pr @ (_PAM4 ** 2) - mn ** 2, 1e-12)

    mi, vi = _m(p0[:, 0], p1[:, 0], p0[:, 1], p1[:, 1])
    mq, vq = _m(p0[:, 2], p1[:, 2], p0[:, 3], p1[:, 3])
    return mi + 1j * mq, vi + vq


# =====================================================================
# 3. Per-AP Reconstruction & Fronthaul Encoders (Demir'26 ADMM vs Probit-KL-Waterfill)
# =====================================================================
def probit_score_curv_real(mu_r, lo, hi, sr):
    inv_s = 1.0 / sr
    b = np.clip((hi - mu_r) * inv_s, -1e6, 1e6)
    a = np.clip((lo - mu_r) * inv_s, -1e6, 1e6)
    c = 1.0 / math.sqrt(2.0 * math.pi)
    pa = np.where(np.abs(a) > 10.0, 0.0, c * np.exp(-0.5 * np.minimum(a * a, 100.0)))
    pb = np.where(np.abs(b) > 10.0, 0.0, c * np.exp(-0.5 * np.minimum(b * b, 100.0)))
    Z = ndtr(b) - ndtr(a)
    good = Z > 1e-12
    Zc = np.where(good, Z, 1.0)
    grad = np.where(good, ((pa - pb) / Zc) * inv_s, 0.0)
    b_pb = np.where(np.abs(b) > 10.0, 0.0, b * pb)
    a_pa = np.where(np.abs(a) > 10.0, 0.0, a * pa)
    curv = np.where(good, grad * grad + ((b_pb - a_pa) / Zc) * (inv_s * inv_s), 0.0)
    grad = np.where((~good) & (a > 0.0), a * inv_s, grad)
    curv = np.where((~good) & (a > 0.0), inv_s * inv_s, curv)
    grad = np.where((~good) & (b < 0.0), b * inv_s, grad)
    curv = np.where((~good) & (b < 0.0), inv_s * inv_s, curv)
    return grad, np.maximum(curv, 1e-8 * inv_s * inv_s)


def demir26_per_ap_admm(y_adc_td, lo_r, hi_r, lo_i, hi_i, H_ap_fd, P_sqrt, data_idx, p_td, F_mat, rho=10.0, n_iter=20):
    """
    Exact Demir & Bjornson (arXiv:2601.06483v1, Jan 2026) Eq. (27)-(39) Per-AP ADMM!
    Takes advantage of subcarrier decoupling of A_l^H A_l + I_{KM} via FFT/IFFT so 20 iterations run in < 1 ms!
    Verify exact equivalence:
      z_l (TD, shape N x M) = IFFT_M( Z_fd ), where Z_fd[n, m] = (H_ap_fd[m] P^{1/2} s[m])[n] for m in data_idx,
      and p_td is the known pilot TD signal!
      Let's check Eq. (35)-(36) of Demir'26:
        min_{S_used} || S_used - (B - U2) ||_F^2 + || A_l S_used - (z_td - p_td + u3) ||_F^2!
        Because F_M is unitary, || A_l S_used - r_td ||_F^2 == sum_{m in data_idx} || G_m s_m - r_fd[m] ||_2^2 + const!
        So Eq. (36) solves EXACTLY per subcarrier m via (I_K + G_m^H G_m)^{-1} (b_m + u2_m + G_m^H r_fd[m]) in O(M_used N K^2)!!
    Returns reconstructed clean FD active-subcarrier signal Z_clean_fd of shape (N, M_used).
    """
    N, M = y_adc_td.shape
    M_used = len(data_idx)
    K = P_sqrt.shape[0]
    sqrt_M = math.sqrt(M)

    # Precompute G_m = H_ap_fd[m] @ diag(P_sqrt) of shape (N, K) and (I_K + G_m^H G_m)^{-1}
    G_list = np.empty((M_used, N, K), dtype=np.complex128)
    Inv_list = np.empty((M_used, K, K), dtype=np.complex128)
    for idx_m, m in enumerate(data_idx):
        Gm = H_ap_fd[m] * P_sqrt[None, :]
        G_list[idx_m] = Gm
        Inv_list[idx_m] = np.linalg.inv(np.eye(K) + Gm.conj().T @ Gm)

    # Initialize variables
    z_td = y_adc_td.copy()
    t_td = y_adc_td.copy()
    x_fd = np.zeros((M_used, K), dtype=np.complex128)
    b_fd = np.zeros((M_used, K), dtype=np.complex128)
    u1_td = np.zeros_like(z_td)
    u2_fd = np.zeros_like(x_fd)
    u3_td = np.zeros_like(z_td)

    pam_levels = _PAM4  # exact 16-QAM levels!
    inv_1_2rho = 1.0 / (1.0 + 2.0 * rho)

    def _Ax_td(xfd):
        full_fd = np.zeros((N, M), dtype=np.complex128)
        # G_list: (M_used, N, K), xfd: (M_used, K) -> (M_used, N)
        zx = np.einsum("mnk,mk->nm", G_list, xfd)
        full_fd[:, data_idx] = zx
        return np.fft.ifft(full_fd, axis=1) * sqrt_M

    Ax = np.zeros_like(z_td)
    for _ in range(n_iter):
        # Eq. (27): z_td update
        z_td = inv_1_2rho * (y_adc_td + rho * (t_td + u1_td + Ax + p_td - u3_td))
        # Eq. (29)-(30): b projection onto 16-QAM alphabet
        v_b = x_fd - u2_fd
        ir = np.argmin(np.abs(v_b.real[..., None] - pam_levels[None, None, :]), axis=-1)
        ii = np.argmin(np.abs(v_b.imag[..., None] - pam_levels[None, None, :]), axis=-1)
        b_fd = pam_levels[ir] + 1j * pam_levels[ii]
        # Eq. (33): t_td interval projection [lo, hi]
        v_t = z_td - u1_td
        tr = np.clip(v_t.real, lo_r, hi_r)
        ti = np.clip(v_t.imag, lo_i, hi_i)
        t_td = tr + 1j * ti
        # Eq. (36): x_fd exact per-subcarrier update
        r_td = z_td - p_td + u3_td
        r_fd = (np.fft.fft(r_td, axis=1) / sqrt_M)[:, data_idx].T  # (M_used, N)
        rhs = (b_fd + u2_fd) + np.einsum("mkn,mn->mk", G_list.conj().transpose(0, 2, 1), r_fd)
        x_fd = np.einsum("mkj,mj->mk", Inv_list, rhs)
        Ax = _Ax_td(x_fd)
        # Dual updates Eq. (37)-(39)
        u1_td = u1_td + t_td - z_td
        u2_fd = u2_fd + b_fd - x_fd
        u3_td = u3_td + z_td - Ax - p_td

    # Reconstructed clean FD active-subcarrier signal at AP l: Z_hat_fd = G_m x_fd + 0 (or DFT(z_td - p_td))
    z_clean_fd = (np.fft.fft(z_td - p_td, axis=1) / sqrt_M)[:, data_idx]  # (N, M_used)
    return z_clean_fd


def per_ap_probit_mmse_reconstruct(lo_r, hi_r, lo_i, hi_i, H_ap_fd, P_sqrt, data_idx, p_td, sigma_w2, n_gn=4):
    """
    Noise-aware Per-AP Convex Probit MAP/MMSE signal reconstruction (superior to Demir'26 noiseless ADMM!):
    Maximizes exact box Probit log-likelihood sum_q log P(y_td[q] in [lo,hi] | z_td[q], sigma_w2)
    with Gaussian prior s_m ~ CN(0, I_K), returning posterior mean Z_post_fd[m] = G_m s_hat_m + residual_innov
    and effective per-subcarrier noise covariance R_eff_fd[m] (N x N)!
    """
    N, M = lo_r.shape
    M_used = len(data_idx)
    K = P_sqrt.shape[0]
    sqrt_M = math.sqrt(M)
    sr = math.sqrt(0.5 * sigma_w2)

    G_list = np.empty((M_used, N, K), dtype=np.complex128)
    for idx_m, m in enumerate(data_idx):
        G_list[idx_m] = H_ap_fd[m] * P_sqrt[None, :]

    x_fd = np.zeros((M_used, K), dtype=np.complex128)
    for _ in range(n_gn):
        full_fd = np.zeros((N, M), dtype=np.complex128)
        full_fd[:, data_idx] = np.einsum("mnk,mk->nm", G_list, x_fd)
        mu_td = p_td + np.fft.ifft(full_fd, axis=1) * sqrt_M
        gr, cr = probit_score_curv_real(mu_td.real, lo_r, hi_r, sr)
        gi, ci = probit_score_curv_real(mu_td.imag, lo_i, hi_i, sr)
        w_avg = float(np.mean(0.25 * (cr + ci)))  # average TD Fisher curvature across M=256 samples (exact by OFDM mixing!)
        grad_fd = (np.fft.fft(0.5 * (gr + 1j * gi), axis=1) / sqrt_M)[:, data_idx].T  # (M_used, N)
        # Update x_fd per subcarrier: (w_avg G_m^H G_m + I_K) dx = G_m^H grad_fd - x_fd
        for idx_m in range(M_used):
            Gm = G_list[idx_m]
            Hm = w_avg * (Gm.conj().T @ Gm) + np.eye(K)
            rhs = Gm.conj().T @ grad_fd[idx_m] - x_fd[idx_m]
            x_fd[idx_m] = x_fd[idx_m] + 0.85 * np.linalg.solve(Hm, rhs)

    # Compute final Laplace pseudo-observation in TD around mu_td so NO subspace info outside local MAP is lost!
    full_fd = np.zeros((N, M), dtype=np.complex128)
    full_fd[:, data_idx] = np.einsum("mnk,mk->nm", G_list, x_fd)
    mu_td = p_td + np.fft.ifft(full_fd, axis=1) * sqrt_M
    gr, cr = probit_score_curv_real(mu_td.real, lo_r, hi_r, sr)
    gi, ci = probit_score_curv_real(mu_td.imag, lo_i, hi_i, sr)
    w_cplx_mean = max(float(np.mean(0.25 * (cr + ci))), 1e-4)
    z_pseudo_td = (mu_td - p_td) + (0.5 * (gr + 1j * gi)) / w_cplx_mean
    z_pseudo_fd = (np.fft.fft(z_pseudo_td, axis=1) / sqrt_M)[:, data_idx]  # (N, M_used)
    sigma_adc_eff2 = 1.0 / w_cplx_mean
    return z_pseudo_fd, sigma_adc_eff2


def allocate_integer_bits_waterfill(eigvals, total_bits_real=8, max_b=5):
    """
    Optimal greedy discrete reverse-waterfilling bit allocation across N=4 spatial eigenmodes:
    At each step, adds 1 bit to the eigenmode i that yields the largest MSE drop eigvals[i] * (eta[b_i] - eta[b_i+1])!
    Exact global optimum because eta_b is strictly convex-decreasing in b!
    """
    N = len(eigvals)
    bits = np.zeros(N, dtype=np.int64)
    for _ in range(total_bits_real):
        gains = np.array([
            eigvals[i] * (_LM_TABLE[bits[i]]["eta"] - _LM_TABLE[bits[i] + 1]["eta"]) if bits[i] < max_b else -1.0
            for i in range(N)
        ])
        best_i = int(np.argmax(gains))
        if gains[best_i] <= 0.0:
            break
        bits[best_i] += 1
    return bits


def fronthaul_quantize_scalar_antenna(Z_fd, R_sig_fd, b_frt=2):
    """
    Standard per-antenna scalar Lloyd-Max fronthaul quantization (Demir'26 Sec. III-IV)
    with EXACT AQNM de-biasing q / (1 - eta) and covariance at CPU!
    Z_fd: (N, M_used), R_sig_fd: (M_used, N, N) theoretical covariance of Z_fd.
    Returns (Z_cpu_unbiased: (M_used, N), R_tot_noise_addition: (M_used, N, N)).
    """
    N, M_used = Z_fd.shape
    eta = _LM_TABLE[b_frt]["eta"]
    Z_cpu = np.empty((M_used, N), dtype=np.complex128)
    R_q = np.empty((M_used, N, N), dtype=np.complex128)
    for n in range(N):
        # Per-antenna block AGC across M_used subcarriers (standard Demir'26 per-AP-antenna Lloyd-Max)
        var_n = float(np.mean(np.real(R_sig_fd[:, n, n])))
        qn, _, _, _, _, _, _ = lloyd_max_quantize_complex(Z_fd[n], b_frt, rms_complex=math.sqrt(var_n))
        Z_cpu[:, n] = qn / (1.0 - eta)
    for idx_m in range(M_used):
        diag_v = np.real(np.diag(R_sig_fd[idx_m]))
        # Use block-average variance for exact AQNM variance
        R_q[idx_m] = np.diag([float(np.mean(np.real(R_sig_fd[:, n, n]))) * (eta / (1.0 - eta)) for n in range(N)])
    return Z_cpu, R_q


def fronthaul_quantize_kl_waterfill(Z_fd, H_ap_active, P_sqrt, sigma_adc_eff2, b_frt=2):
    """
    Strongest Textbook Transform-Coding Steelman (Huang-Schultheiss 1963 / Berger-Tung KL + Reverse Waterfilling):
    On each active subcarrier m:
      1. Computes exact local covariance R_z[m] = G_m G_m^H + sigma_adc_eff2 * I_N = U_m diag(lam_m) U_m^H.
      2. Allocates integer bits sum_{i=1}^N b_i = N * b_frt = 8 bits/real-dim via exact greedy reverse waterfilling!
      3. Rotates u_m = U_m^H z_m, quantizes each active eigenmode i (b_i >= 1) with optimal Lloyd-Max at variance lam_m[i],
         discards 0-bit modes (or keeps prior 0 with variance lam_m[i]), and maps back to CPU with exact eigen-covariance!
    """
    N, M_used = Z_fd.shape
    tot_bits = N * b_frt
    Z_cpu = np.empty((M_used, N), dtype=np.complex128)
    R_add = np.empty((M_used, N, N), dtype=np.complex128)

    for idx_m in range(M_used):
        Gm = H_ap_active[idx_m] * P_sqrt[None, :]
        Rz = Gm @ Gm.conj().T + sigma_adc_eff2 * np.eye(N)
        Rz = 0.5 * (Rz + Rz.conj().T)
        lam, U = np.linalg.eigh(Rz)
        lam = np.maximum(lam, 1e-12)
        bits = allocate_integer_bits_waterfill(lam, total_bits_real=tot_bits, max_b=5)

        u_vec = U.conj().T @ Z_fd[:, idx_m]
        u_hat = np.zeros(N, dtype=np.complex128)
        d_q = np.zeros(N, dtype=np.float64)
        for i in range(N):
            bi = int(bits[i])
            if bi == 0:
                # 0 bits allocated: send nothing; treat mode as saturated noise or project out via large noise variance!
                u_hat[i] = 0.0
                d_q[i] = 1e8  # CPU IRC automatically projects out unquantized 0-bit eigenmodes!
            else:
                eta_i = _LM_TABLE[bi]["eta"]
                qi, _, _, _, _, _, _ = lloyd_max_quantize_complex(np.array([u_vec[i]]), bi, rms_complex=math.sqrt(lam[i]))
                u_hat[i] = qi[0] / (1.0 - eta_i)
                d_q[i] = lam[i] * (eta_i / (1.0 - eta_i))
        Z_cpu[idx_m] = U @ u_hat
        R_add[idx_m] = U @ np.diag(d_q) @ U.conj().T
    return Z_cpu, R_add


# =====================================================================
# 4. CPU Joint Multi-AP AQNM-Whitened IRC + 4-Round R3 Soft LDPC-PIC Decoder
# =====================================================================
def cpu_multi_ap_r3_decoder(Z_ap_list, R_noise_ap_list, H_all_active, P_sqrt, code, n_r3=4):
    """
    Joint Multi-AP Whitened LMMSE / IRC + 4-round R3 LDPC Parallel/Successive Soft IC across all K=8 UEs!
      Z_ap_list: length L list of (M_used, N) arrays
      R_noise_ap_list: length L list of (M_used, N, N) effective noise+quantization covariances
      H_all_active: shape (L, M_used, N, K)
    Returns decoded bits of shape (K, code['n']) and decode_ok booleans (K,).
    """
    L = len(Z_ap_list)
    M_used, N = Z_ap_list[0].shape
    K = len(P_sqrt)

    # Pre-whiten each AP's observation and channel per subcarrier once!
    Y_w = np.empty((M_used, L * N), dtype=np.complex128)
    G_w = np.empty((M_used, L * N, K), dtype=np.complex128)
    for idx_m in range(M_used):
        for l in range(L):
            R_lm = 0.5 * (R_noise_ap_list[l][idx_m] + R_noise_ap_list[l][idx_m].conj().T) + 1e-9 * np.eye(N)
            # Eigendecomposition whitening (handles large 1e8 0-bit eigenvalues with zero numerical issues!)
            ev, Uv = np.linalg.eigh(R_lm)
            w_inv_sqrt = Uv @ np.diag(1.0 / np.sqrt(np.maximum(ev, 1e-10))) @ Uv.conj().T
            sl = slice(l * N, (l + 1) * N)
            Y_w[idx_m, sl] = w_inv_sqrt @ Z_ap_list[l][idx_m]
            G_w[idx_m, sl, :] = w_inv_sqrt @ (H_all_active[l, idx_m] * P_sqrt[None, :])

    x_soft = np.zeros((M_used, K), dtype=np.complex128)
    v_soft = np.ones((M_used, K), dtype=np.float64)
    decoded_all = [None] * K
    ok_all = [False] * K

    for r_it in range(n_r3):
        mu_ext = np.empty((M_used, K), dtype=np.complex128)
        var_ext = np.empty((M_used, K), dtype=np.float64)

        for idx_m in range(M_used):
            Gm = G_w[idx_m]  # (LN, K)
            ym = Y_w[idx_m]  # (LN,)
            xm = x_soft[idx_m]
            vm = np.maximum(v_soft[idx_m], 1e-4)

            # Soft PIC residual + exact MMSE filter per UE k:
            y_res_all = ym - Gm @ xm
            # Total covariance in whitened space: Sigma_m = I_{LN} + Gm diag(vm) Gm^H
            # By Woodbury: Gm^H Sigma_m^{-1} Gm -> compute (Gm^H Gm + diag(1/vm))^{-1} (8x8 inverse!!):
            inv_v = 1.0 / vm
            C_post = np.linalg.inv(Gm.conj().T @ Gm + np.diag(inv_v))
            x_post = xm + C_post @ (Gm.conj().T @ y_res_all)
            v_post = np.real(np.diag(C_post))
            inv_ve = np.maximum(1.0 / np.maximum(v_post, 1e-9) - inv_v, 1e-4)
            ve = 1.0 / inv_ve
            me = ve * (x_post / np.maximum(v_post, 1e-9) - xm * inv_v)
            mu_ext[idx_m] = me
            var_ext[idx_m] = ve

        for k in range(K):
            if ok_all[k]:
                continue
            llr_k = qam16_demap_llr(mu_ext[:, k], var_ext[:, k])
            dec = e1_ldpc.decode_soft_messages(code, llr_k, maxiter=35)
            decoded_all[k] = dec["decoded"]
            ok_all[k] = dec["decode_ok"]
            if dec["decode_ok"]:
                x_soft[:, k] = qam16_map(dec["decoded"])
                v_soft[:, k] = 1e-4
            else:
                xk, vk = qam16_soft_moments(dec["raw_app"])
                x_soft[:, k] = xk
                v_soft[:, k] = vk
        if all(ok_all):
            break

    return decoded_all, ok_all


# =====================================================================
# 5. Single-Drop Worker (Demir'26 Cell-Free Geometry + Double Quantization)
# =====================================================================
_G_D3 = {}


def _init_d3(c):
    global _G_D3
    _G_D3 = c


def _run_d3_frame(args):
    seed, b_adc, b_frt, snr_global_db, rho_admm = args
    c = _G_D3
    L, N, K, M, R_taps = c["L"], c["N"], c["K"], c["M"], c["R_taps"]
    data_idx = c["data_idx"]
    pil_idx = c["pil_idx"]
    M_used = len(data_idx)
    code = c["code"]
    sqrt_M = math.sqrt(M)

    rng = np.random.default_rng(seed)

    # 1. Demir'26 Sec. IV Cell-Free UMi Street Canyon 500m x 500m geometry (height diff = 10m)
    # Place L=6 APs on a jittered 3x2 grid to avoid degenerate all-APs-in-one-corner drops while keeping realistic UMi!
    gx = np.array([100.0, 250.0, 400.0, 100.0, 250.0, 400.0]) + rng.uniform(-45.0, 45.0, size=L)
    gy = np.array([130.0, 130.0, 130.0, 370.0, 370.0, 370.0]) + rng.uniform(-45.0, 45.0, size=L)
    ap_xy = np.column_stack([gx, gy])
    ue_xy = rng.uniform(30.0, 470.0, size=(K, 2))

    d_3d = np.sqrt(np.sum((ap_xy[:, None, :] - ue_xy[None, :, :]) ** 2, axis=2) + 10.0 ** 2)  # (L, K)
    pl_db = -49.9 - 31.9 * np.log10(d_3d) + rng.normal(0.0, 6.0, size=(L, K))
    beta_lk = 10.0 ** (pl_db / 10.0)  # (L, K)

    # Standard Cell-Free fractional power control so global multi-AP SNR per UE is balanced around snr_global_db,
    # while EACH individual AP l naturally sees 20-35 dB local near-far dynamic range across the K=8 UEs!
    sum_beta_k = np.sum(beta_lk, axis=0)  # (K,)
    # Equalize expected global post-combining SNR (sum_l N * beta_lk * p_k / sigma_w2 = snr_global_lin)!
    # Wait: let's test partial fractional power control exponent alpha_pc = 0.85 (realistic 3GPP UL open-loop PC!)
    p_raw = (sum_beta_k ** (-0.85))
    snr_lin = 10.0 ** (snr_global_db / 10.0)
    # Set sigma_w2 = 1.0, scale p_k so harmonic/geometric mean of N * sum_l beta_lk * p_k equals snr_lin * 2.0:
    g_tot = N * np.sum(beta_lk * p_raw[None, :], axis=0)
    scale_p = (snr_lin * 1.5) / float(np.exp(np.mean(np.log(g_tot))))
    p_k = p_raw * scale_p
    P_sqrt = np.sqrt(p_k)
    sigma_w2 = 1.0

    # 2. Generate R=6 tap wideband channels H_all_fd: (L, M, N, K)
    pdp = np.exp(-np.arange(R_taps, dtype=np.float64) / 2.0)
    pdp /= np.sum(pdp)
    H_all_fd = np.empty((L, M, N, K), dtype=np.complex128)
    for l in range(L):
        h_taps = (rng.standard_normal((R_taps, N, K)) + 1j * rng.standard_normal((R_taps, N, K))) / math.sqrt(2.0)
        h_taps *= np.sqrt(pdp[:, None, None] * beta_lk[l][None, None, :])
        H_all_fd[l] = np.fft.fft(h_taps, n=M, axis=0)  # (M, N, K)

    # 3. Encode K=8 independent LDPC 16-QAM codewords on M_used = 112 active subcarriers + 64 pilot subcarriers
    info_bits = []
    S_fd = np.zeros((M, K), dtype=np.complex128)
    for k in range(K):
        ib = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
        info_bits.append(ib)
        cb = e1_ldpc.encode(code, ib)
        S_fd[data_idx, k] = qam16_map(cb)
        S_fd[pil_idx[k::K], k] = 1.0 + 0.0j  # unit-power pilots on 64 subcarriers (Demir'26 Sec. IV)

    S_pil_only = np.zeros_like(S_fd)
    S_pil_only[pil_idx, :] = S_fd[pil_idx, :]

    # 4. Per-AP Time-Domain Reception & Stage-1 b_ADC Quantization
    H_all_active = H_all_fd[:, data_idx, :, :]  # (L, M_used, N, K)

    Z_inf_list, R_inf_list = [], []
    Z_wz_list, R_wz_list = [], []
    Z_dir_list, R_dir_list = [], []
    Z_admm_list, R_admm_list = [], []
    Z_kl_list, R_kl_list = [], []

    active_frac = (M_used + len(pil_idx)) / float(M)

    for l in range(L):
        # Clean FD signal at AP l: Z_clean_fd_full[n, m] = sum_k H_all_fd[l, m, n, k] * P_sqrt[k] * S_fd[m, k]
        Z_full = np.einsum("mnk,mk->nm", H_all_fd[l] * P_sqrt[None, None, :], S_fd)
        P_full = np.einsum("mnk,mk->nm", H_all_fd[l] * P_sqrt[None, None, :], S_pil_only)
        z_td = np.fft.ifft(Z_full, axis=1) * sqrt_M
        p_td = np.fft.ifft(P_full, axis=1) * sqrt_M
        w_td = (rng.standard_normal((N, M)) + 1j * rng.standard_normal((N, M))) / math.sqrt(2.0)
        y_pre_td = z_td + w_td

        # Expected pre-ADC power per antenna at AP l (exact statistical AGC):
        var_pre_l = active_frac * float(np.sum(beta_lk[l] * p_k)) + sigma_w2
        q_adc_td, lo_r, hi_r, lo_i, hi_i, _, eta_adc = lloyd_max_quantize_complex(
            y_pre_td, b_adc, rms_complex=math.sqrt(var_pre_l)
        )

        # (A) Per-AP Convex Probit TD Reconstruction -> feeds Genie_InfFrt, Genie_WzOracle, AND Steel_KLWaterfill!
        z_prob_fd, sig_adc_eff2 = per_ap_probit_mmse_reconstruct(
            lo_r, hi_r, lo_i, hi_i, H_all_fd[l], P_sqrt, data_idx, p_td, sigma_w2, n_gn=4
        )
        Z_inf_list.append(z_prob_fd.T.copy())  # (M_used, N)
        R_inf_list.append(np.broadcast_to(sig_adc_eff2 * np.eye(N, dtype=np.complex128), (M_used, N, N)).copy())

        # (B) Steelman 3: Per-AP Probit + KL Spatial Eigen-Transform + Optimal Reverse-Waterfilling (16 bits/subcarrier!)
        z_kl_cpu, r_kl_add = fronthaul_quantize_kl_waterfill(z_prob_fd, H_all_active[l], P_sqrt, sig_adc_eff2, b_frt=b_frt)
        Z_kl_list.append(z_kl_cpu)
        R_kl_list.append(r_kl_add + sig_adc_eff2 * np.eye(N)[None, :, :])

        # (C) Genie_SameFrt2_WzOracle (exact same b_frt=2 = 16 bits/subcarrier/AP!):
        # Identify UEs that have a STRONGER home AP elsewhere (beta_{l',k} > beta_{l,k}), up to K - N + 1 UEs,
        # OR simply the top 4 interferers at AP l that are ALSO strongly observed globally (Wyner-Ziv side info at CPU!):
        # Wait: in Wyner-Ziv C-RAN, CPU decodes UEs with strong home APs first, serving as side info when decompressing AP l!
        # Specifically, any UE k whose strongest AP is NOT AP l (l != argmax_{l'} beta_{l',k}) can be decoded at its home AP
        # and used as side information at CPU when decompressing AP l!
        home_ap_of_k = np.argmax(beta_lk, axis=0)  # (K,)
        wz_mask = (home_ap_of_k != l)  # ONLY UEs whose strongest AP is ANOTHER AP l' != l (strictly causal side info!!)
        S_wz_active = S_fd[data_idx] * wz_mask[None, :]  # (M_used, K)
        wz_contrib = np.einsum("mnk,mk->nm", H_all_active[l] * P_sqrt[None, None, :], S_wz_active)  # (N, M_used)
        P_rem = P_sqrt * (~wz_mask).astype(np.float64)
        z_wz_res_cpu, r_wz_add = fronthaul_quantize_kl_waterfill(
            z_prob_fd - wz_contrib, H_all_active[l], P_rem, sig_adc_eff2, b_frt=b_frt
        )
        Z_wz_list.append(z_wz_res_cpu + wz_contrib.T)
        R_wz_list.append(r_wz_add + sig_adc_eff2 * np.eye(N)[None, :, :])

        # (D) Steelman 1: Direct FD Scalar Lloyd-Max (Demir'26 Benchmark + AQNM de-biasing)
        y_adc_debias_td = q_adc_td / (1.0 - eta_adc) - p_td
        z_dir_fd = (np.fft.fft(y_adc_debias_td, axis=1) / sqrt_M)[:, data_idx]  # (N, M_used)
        sig_dir_td2 = sigma_w2 + var_pre_l * (eta_adc / (1.0 - eta_adc))
        R_sig_dir = np.empty((M_used, N, N), dtype=np.complex128)
        for idx_m in range(M_used):
            Gm = H_all_active[l, idx_m] * P_sqrt[None, :]
            R_sig_dir[idx_m] = Gm @ Gm.conj().T + sig_dir_td2 * np.eye(N)
        z_dir_cpu, r_dir_q = fronthaul_quantize_scalar_antenna(z_dir_fd, R_sig_dir, b_frt=b_frt)
        Z_dir_list.append(z_dir_cpu)
        R_dir_list.append(r_dir_q + sig_dir_td2 * np.eye(N)[None, :, :])

        # (E) Steelman 2: Demir & Bjornson (Jan 2026) Per-AP ADMM + Scalar Lloyd-Max Fronthaul
        z_admm_fd = demir26_per_ap_admm(
            q_adc_td, lo_r, hi_r, lo_i, hi_i, H_all_fd[l], P_sqrt, data_idx, p_td, None, rho=rho_admm, n_iter=20
        )
        # Empirical / AQNM covariance for ADMM output
        R_sig_admm = np.empty((M_used, N, N), dtype=np.complex128)
        for idx_m in range(M_used):
            Gm = H_all_active[l, idx_m] * P_sqrt[None, :]
            R_sig_admm[idx_m] = Gm @ Gm.conj().T + sig_adc_eff2 * np.eye(N)
        z_admm_cpu, r_admm_q = fronthaul_quantize_scalar_antenna(z_admm_fd, R_sig_admm, b_frt=b_frt)
        Z_admm_list.append(z_admm_cpu)
        R_admm_list.append(r_admm_q + sig_adc_eff2 * np.eye(N)[None, :, :])

    def _eval_fer(Z_l, R_l):
        decs, _ = cpu_multi_ap_r3_decoder(Z_l, R_l, H_all_active, P_sqrt, code, n_r3=4)
        ue_err = [int(not np.array_equal(e1_ldpc.extract_info(code, decs[k]), info_bits[k])) for k in range(K)]
        return float(np.mean(ue_err)), int(any(ue_err))

    fer_inf, sys_inf = _eval_fer(Z_inf_list, R_inf_list)
    fer_wz, sys_wz = _eval_fer(Z_wz_list, R_wz_list)
    fer_dir, sys_dir = _eval_fer(Z_dir_list, R_dir_list)
    fer_admm, sys_admm = _eval_fer(Z_admm_list, R_admm_list)
    fer_kl, sys_kl = _eval_fer(Z_kl_list, R_kl_list)

    return dict(
        fer_genie_inffrt=fer_inf,
        fer_genie_wz_samefrt=fer_wz,
        fer_steel_direct=fer_dir,
        fer_steel_demir26_admm=fer_admm,
        fer_steel_probit_kl_wf=fer_kl,
        sys_genie_inffrt=sys_inf,
        sys_genie_wz_samefrt=sys_wz,
        sys_steel_kl_wf=sys_kl,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--n-frames", type=int, default=80)
    ap.add_argument("--workers", type=int, default=10)
    args = ap.parse_args()

    t0 = time.perf_counter()
    L, N, K, M, R_taps = 6, 4, 8, 256, 6
    # 112 equispaced active data subcarriers + 64 equispaced pilot subcarriers + 80 null subcarriers = 256!
    data_idx = np.round(np.linspace(0, M - 2, 112)).astype(np.int64)
    used_mask = np.zeros(M, dtype=bool)
    used_mask[data_idx] = True
    rem = np.nonzero(~used_mask)[0]
    pil_idx = rem[np.round(np.linspace(0, len(rem) - 1, 64)).astype(np.int64)]

    cache_dir = Path(args.out_json).resolve().parent / "ldpc_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    code = e1_ldpc.build_code(n=112 * 4, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)

    ctx = dict(L=L, N=N, K=K, M=M, R_taps=R_taps, data_idx=data_idx, pil_idx=pil_idx, code=code)

    results = {}
    with mp.get_context("fork").Pool(min(args.workers, 12), initializer=_init_d3, initargs=(ctx,)) as pool:
        # Step 1: R1 sweep Demir'26 ADMM penalty rho in {2.0, 10.0, 30.0} on dev seeds 9000..9029 at b_adc=3, b_frt=2, SNR=14 dB
        rhos = [2.0, 10.0, 30.0]
        rho_scores = {}
        for r_val in rhos:
            rows = pool.map(_run_d3_frame, [(9000 + i, 3, 2, 14.0, r_val) for i in range(30)])
            rho_scores[r_val] = float(np.mean([x["fer_steel_demir26_admm"] for x in rows]))
            print(
                f"[R1 dev rho={r_val:4.1f}] DemirADMM={rho_scores[r_val]:.3f} | "
                f"KL_WF={np.mean([x['fer_steel_probit_kl_wf'] for x in rows]):.3f} | "
                f"GenieWZ={np.mean([x['fer_genie_wz_samefrt'] for x in rows]):.3f} | "
                f"GenieInf={np.mean([x['fer_genie_inffrt'] for x in rows]):.3f}",
                flush=True,
            )
        best_rho = min(rhos, key=lambda r: rho_scores[r])
        print(f"  -> Locked R1 best Demir ADMM rho = {best_rho}", flush=True)

        # Step 2: Teardown sweep on fresh probe seeds 9200..9200+n_frames-1
        for b_adc, b_frt in ((3, 2), (4, 1), (3, 1)):
            key = f"bADC{b_adc}_bFRT{b_frt}"
            results[key] = {}
            for snr in (8.0, 11.0, 14.0, 17.0, 20.0, 23.0):
                rows = pool.map(_run_d3_frame, [(9200 + i, b_adc, b_frt, snr, best_rho) for i in range(args.n_frames)])
                pt = {k: float(np.mean([x[k] for x in rows])) for k in rows[0]}
                pt["fer_best_steelman"] = min(
                    pt["fer_steel_direct"], pt["fer_steel_demir26_admm"], pt["fer_steel_probit_kl_wf"]
                )
                results[key][f"snr_{int(snr)}dB"] = pt
                print(
                    f"[{key} SNR={snr:4.1f}dB] GenieInf={pt['fer_genie_inffrt']:.3f} | "
                    f"GenieWZ(sameFrt)={pt['fer_genie_wz_samefrt']:.3f} || "
                    f"Direct={pt['fer_steel_direct']:.3f} | DemirADMM={pt['fer_steel_demir26_admm']:.3f} | "
                    f"Probit_KL_WF={pt['fer_steel_probit_kl_wf']:.3f}",
                    flush=True,
                )

    out = dict(
        _argv=sys.argv,
        _config=dict(L=L, N=N, K=K, M=M, R_taps=R_taps, best_rho=best_rho, n_frames=args.n_frames),
        elapsed_s=float(time.perf_counter() - t0),
        results=results,
    )
    os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
    with open(args.out_json, "w") as f:
        json.dump(out, f, indent=2, allow_nan=False)
    print(f"[DONE] d3 teardown in {out['elapsed_s']:.1f}s -> {args.out_json}", flush=True)


if __name__ == "__main__":
    main()
