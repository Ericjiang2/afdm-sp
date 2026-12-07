#!/usr/bin/env python3
"""Shared Rate-1/2 Batched QC-LDPC R3 Codec & Frozen Section-1 Pattern-Teeth Verdict Evaluator
for Round 27 Class-C (`runner-k`: K27-1 .. K27-5).

Strict Contract Enforcement:
  - Every output JSON automatically records `_argv` and `_config`.
  - Blind receivers (`S`, `C`) take NO `sigma2_true`, NO `info_bits_true`, and NO `H_true`.
  - R3 runs fixed 4 soft-feedback outer iterations (no truth-bit early stopping).
  - Readout strictly follows `ideas/r27/k_predictions.md` Section 1 (separating left-censoring
    from high-SNR floor, same-unit floor ratios, and joint frame-level paired bootstrap).
"""
import os
for _env in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env, "1")

import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
import numpy as np
from scipy.special import j0


def build_16qam() -> Tuple[np.ndarray, np.ndarray]:
    pam = np.array([-3.0, -1.0, 3.0, 1.0], dtype=np.float64) / math.sqrt(10.0)
    pts = np.zeros(16, dtype=np.complex128)
    bits = np.zeros((16, 4), dtype=np.int8)
    for ic in range(16):
        b0, b1, b2, b3 = (ic >> 3) & 1, (ic >> 2) & 1, (ic >> 1) & 1, ic & 1
        bits[ic] = [b0, b1, b2, b3]
        pts[ic] = pam[2 * b0 + b1] + 1j * pam[2 * b2 + b3]
    return pts, bits


CONST_16QAM, BITS_16QAM = build_16qam()
_IDX_BIT1 = [np.flatnonzero(BITS_16QAM[:, k] == 1) for k in range(4)]
_IDX_BIT0 = [np.flatnonzero(BITS_16QAM[:, k] == 0) for k in range(4)]


def soft_demap_16qam(x_est: np.ndarray, eff_var: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized max-log LLR (`>0 => bit 1`) + posterior mean/variance on 16-QAM."""
    x_flat = np.asarray(x_est, dtype=np.complex128).ravel()
    v_safe = np.maximum(np.asarray(eff_var, dtype=np.float64).ravel(), 1e-4)
    d2 = np.abs(x_flat[:, None] - CONST_16QAM[None, :]) ** 2
    metric = -d2 / v_safe[:, None]
    llr = np.empty((len(x_flat), 4), dtype=np.float64)
    for k in range(4):
        m1 = np.max(metric[:, _IDX_BIT1[k]], axis=1)
        m0 = np.max(metric[:, _IDX_BIT0[k]], axis=1)
        llr[:, k] = np.clip(m1 - m0, -24.0, 24.0)
    m_shift = metric - np.max(metric, axis=1, keepdims=True)
    prob = np.exp(np.clip(m_shift, -40.0, 0.0))
    prob /= np.maximum(np.sum(prob, axis=1, keepdims=True), 1e-12)
    x_post = prob @ CONST_16QAM
    var_post = np.maximum(np.sum(prob * (np.abs(CONST_16QAM[None, :] - x_post[:, None]) ** 2), axis=1), 1e-4)
    return llr, x_post, var_post


def _build_qc_ldpc_256_512(seed: int = 42):
    rng = np.random.default_rng(seed)
    z = 32
    mb, nb = 8, 16  # 256 x 512, exact Rate 1/2
    H = np.zeros((mb * z, nb * z), dtype=np.uint8)
    for r in range(mb * z):
        H[r, r] = 1
        if r > 0:
            H[r, r - 1] = 1
        if r >= z:
            H[r, r - z] ^= 1
    for c_blk in range(mb, nb):
        rows_blk = rng.choice(mb, size=3, replace=False)
        for rb in rows_blk:
            sh = int(rng.integers(0, z))
            H[rb * z : (rb + 1) * z, c_blk * z : (c_blk + 1) * z] = np.roll(np.eye(z, dtype=np.uint8), sh, axis=1)
    m_rows = H.shape[0]
    chk_cols = [np.flatnonzero(H[r]) for r in range(m_rows)]
    max_deg = max(len(c) for c in chk_cols)
    row_vars = np.full((m_rows, max_deg), -1, dtype=np.int32)
    for r, cols in enumerate(chk_cols):
        row_vars[r, : len(cols)] = cols
    mask = row_vars >= 0
    safe_vars = np.where(mask, row_vars, 0)

    # Precompute variable-to-check scatter gather table for fast batched decoding
    var_chks = [[] for _ in range(nb * z)]
    for r in range(m_rows):
        for d_idx in range(max_deg):
            if mask[r, d_idx]:
                var_chks[row_vars[r, d_idx]].append((r, d_idx))
    max_vdeg = max(len(v) for v in var_chks)
    v_r = np.zeros((nb * z, max_vdeg), dtype=np.int32)
    v_d = np.zeros((nb * z, max_vdeg), dtype=np.int32)
    v_mask = np.zeros((nb * z, max_vdeg), dtype=bool)
    for v_idx, pairs in enumerate(var_chks):
        for j, (r, d_idx) in enumerate(pairs):
            v_r[v_idx, j] = r
            v_d[v_idx, j] = d_idx
            v_mask[v_idx, j] = True
    return H, row_vars, mask, safe_vars, v_r, v_d, v_mask


H_LDPC, _ROW_VARS, _MASK, _SAFE_VARS, _V_R, _V_D, _V_MASK = _build_qc_ldpc_256_512(42)


def ldpc_encode_batch(info_bits: np.ndarray) -> np.ndarray:
    """Vectorized systematic Rate-1/2 QC-LDPC encoder: `(B, 256) -> (B, 512)`."""
    B = info_bits.shape[0]
    m, z = 256, 32
    rhs = (info_bits.astype(np.uint8) @ H_LDPC[:, m:].T) & 1  # (B, 256)
    p = np.zeros((B, m), dtype=np.uint8)
    for r in range(m):
        acc = rhs[:, r].copy()
        if r > 0:
            acc ^= p[:, r - 1]
        if r >= z:
            acc ^= p[:, r - z]
        p[:, r] = acc
    return np.concatenate([p, info_bits.astype(np.uint8)], axis=1)


def ldpc_decode_ms_batch(llr_bit1_pos: np.ndarray, max_iter: int = 16, alpha_ms: float = 0.75) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Batched normalized min-sum LDPC decoder on `(B, 512)` LLRs (`>0 => bit 1`).
    Returns `(info_hat: (B, 256), synd_ok: (B,), post_llr_bit1_pos: (B, 512))`.
    """
    llr0 = np.clip(-np.asarray(llr_bit1_pos, dtype=np.float64), -30.0, 30.0)  # (B, 512), >0 => bit 0
    B = llr0.shape[0]
    m, D = _ROW_VARS.shape
    c2v = np.zeros((B, m, D), dtype=np.float64)
    post0 = llr0.copy()
    mask3 = _MASK[None, :, :]  # (1, m, D)
    vmask3 = _V_MASK[None, :, :]  # (1, 512, Vdeg)
    d_arange = np.arange(D)[None, None, :]

    done = np.zeros(B, dtype=bool)
    final_post0 = post0.copy()

    for _ in range(max_iter):
        hard = (post0 < 0.0).astype(np.uint8)
        synd = (hard @ H_LDPC.T) & 1
        newly_ok = (~done) & (~np.any(synd, axis=1))
        if np.any(newly_ok):
            final_post0[newly_ok] = post0[newly_ok]
            done |= newly_ok
            if np.all(done):
                break

        v_gather = post0[:, _SAFE_VARS] - c2v  # (B, m, D)
        v2c = np.where(mask3, v_gather, 1e9)
        sgn = np.where(mask3 & (v2c < 0.0), -1.0, 1.0)
        prod_sgn = np.prod(sgn, axis=2, keepdims=True) * sgn
        abs_v = np.where(mask3, np.abs(v2c), 1e9)

        min1_idx = np.argmin(abs_v, axis=2, keepdims=True)
        min1 = np.take_along_axis(abs_v, min1_idx, axis=2)
        abs_v2 = abs_v.copy()
        np.put_along_axis(abs_v2, min1_idx, 1e9, axis=2)
        min2 = np.min(abs_v2, axis=2, keepdims=True)

        mag = np.where(d_arange == min1_idx, min2, min1)
        c2v = np.where(mask3, alpha_ms * prod_sgn * mag, 0.0)

        inc = np.where(vmask3, c2v[:, _V_R, _V_D], 0.0)
        post0 = llr0 + np.sum(inc, axis=2)

    still = ~done
    if np.any(still):
        final_post0[still] = post0[still]
        hard_s = (post0[still] < 0.0).astype(np.uint8)
        done[still] = ~np.any((hard_s @ H_LDPC.T) & 1, axis=1)

    hard_final = (final_post0 < 0.0).astype(np.uint8)
    return hard_final[:, 256:], done, -final_post0


class BatchedSlotCodec16QAM:
    """Slot/block Rate-1/2 QC-LDPC codec with bit interleaving and blind soft 16-QAM R3 reconstruction."""

    def __init__(self, n_data_re: int, seed: int = 202700):
        self.n_data_re = int(n_data_re)
        self.total_re_bits = 4 * self.n_data_re
        self.n_cw = max(1, self.total_re_bits // 512)
        self.used_bits = 512 * self.n_cw
        rng = np.random.default_rng(seed + self.n_data_re)
        self.perm = rng.permutation(self.used_bits)
        self.inv_perm = np.argsort(self.perm)
        self.rem_bits = self.total_re_bits - self.used_bits
        self.pad_bits = rng.integers(0, 2, size=self.rem_bits, dtype=np.uint8) if self.rem_bits > 0 else np.zeros(0, dtype=np.uint8)

    def encode(self, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray]:
        info = rng.integers(0, 2, size=(self.n_cw, 256), dtype=np.uint8)
        cw = ldpc_encode_batch(info)
        inter = cw.ravel()[self.perm]
        full_bits = np.concatenate([inter, self.pad_bits]) if self.rem_bits > 0 else inter
        b4 = full_bits.reshape(self.n_data_re, 4)
        idx = (b4[:, 0] << 3) | (b4[:, 1] << 2) | (b4[:, 2] << 1) | b4[:, 3]
        return info, CONST_16QAM[idx]

    def decode_soft_r3(self, llr_re_4: np.ndarray, damp_post: float = 0.65) -> Tuple[np.ndarray, bool, np.ndarray, np.ndarray]:
        flat_llr = llr_re_4.reshape(-1)[: self.used_bits]
        cw_llr = flat_llr[self.inv_perm].reshape(self.n_cw, 512)
        dec_info, synd_vec, post_cw_raw = ldpc_decode_ms_batch(cw_llr)
        self.last_n_synd_ok = int(np.sum(synd_vec))
        all_synd_ok = bool(self.last_n_synd_ok == self.n_cw)

        post_cw = np.clip(damp_post * post_cw_raw, -12.0, 12.0)
        if np.any(synd_vec):
            c_enc = ldpc_encode_batch(dec_info[synd_vec])
            post_cw[synd_vec] = np.where(c_enc == 1, 14.0, -14.0)

        post_inter = post_cw.ravel()[self.perm]
        if self.rem_bits > 0:
            pad_llr = np.where(self.pad_bits == 1, 20.0, -20.0)
            full_post = np.concatenate([post_inter, pad_llr])
        else:
            full_post = post_inter

        p1 = 1.0 / (1.0 + np.exp(-full_post.reshape(self.n_data_re, 4)))
        prob_sym = np.ones((self.n_data_re, 16), dtype=np.float64)
        for k in range(4):
            bk = BITS_16QAM[:, k][None, :]
            pk = p1[:, k : k + 1]
            prob_sym *= np.where(bk == 1, pk, 1.0 - pk)
        prob_sym /= np.maximum(np.sum(prob_sym, axis=1, keepdims=True), 1e-12)
        x_soft = prob_sym @ CONST_16QAM
        var_soft = np.maximum(np.sum(prob_sym * (np.abs(CONST_16QAM[None, :] - x_soft[:, None]) ** 2), axis=1), 1e-4)
        return dec_info, all_synd_ok, x_soft, var_soft


def score_fer(dec_info: np.ndarray, info_true: np.ndarray) -> int:
    return int(np.any(dec_info != info_true))


_J0_FD_GRID = np.linspace(0.002, 0.067, 45)  # monotonic branch of J0(2*pi*fd*9) in [-0.4028, 1.0]
_J0_VAL9 = j0(2.0 * np.pi * _J0_FD_GRID * 9.0)


def run_pdsch_mimo_r3_slot(
    H_eff: np.ndarray,          # (14, N_SC, 2_rx, 2_lay)
    tx_syms_data: np.ndarray,   # (12, N_SC, 2_lay)
    info_bits: np.ndarray,
    noise_unit: np.ndarray,     # (14, N_SC, 2_rx)
    snr_db: float,
    codec: BatchedSlotCodec16QAM,
    dmrs_syms: Tuple[int, int] = (2, 11),
    use_true_data_in_r3: bool = False,
) -> int:
    """Blind 2x2 PDSCH slot receiver with Type-1 Comb-2 FD-OCC2 DMRS on `dmrs_syms=(2, 11)`,
    blind noise & Doppler correlation estimation, exact Round-0 Wiener interpolation MSE weighting,
    and 4 fixed rounds of R3 soft MIMO-PIC + joint 14-symbol bandlimited Doppler-basis MAP tracking.
    Strictly blind (`use_true_data_in_r3=False` uses ZERO truth).
    """
    n_sym, n_sc, n_rx, n_lay = H_eff.shape
    n_rb = n_sc // 12
    data_syms = [l for l in range(n_sym) if l not in dmrs_syms]

    sigma2_true = 10.0 ** (-snr_db / 10.0)
    noise = math.sqrt(sigma2_true) * noise_unit

    X_grid = np.zeros((n_sym, n_sc, n_lay), dtype=np.complex128)
    for idx_d, l_s in enumerate(data_syms):
        X_grid[l_s] = tx_syms_data[idx_d]

    dmrs_even = np.arange(0, n_sc, 2)
    wf_l1 = np.where((np.arange(len(dmrs_even)) % 2) == 0, 1.0, -1.0)
    for l_p in dmrs_syms:
        X_grid[l_p, dmrs_even, 0] = 1.0
        X_grid[l_p, dmrs_even, 1] = wf_l1

    Y = np.einsum("skrl,skl->skr", H_eff, X_grid) + noise  # (14, N_SC, 2)

    # Blind noise variance from empty odd subcarriers on DMRS symbols
    dmrs_odd = np.arange(1, n_sc, 2)
    sigma2_hat = float(max(np.mean(np.abs(Y[list(dmrs_syms)][:, dmrs_odd, :]) ** 2), 1e-5))

    # Per-PRB FD-OCC2 DMRS mean & intra-PRB frequency slope (`PRG = 1 PRB`)
    k_loc = np.arange(12, dtype=np.float64) - 5.0
    H_dmrs_mean = np.zeros((2, n_rb, n_rx, n_lay), dtype=np.complex128)
    H_dmrs_slope = np.zeros((2, n_rb, n_rx, n_lay), dtype=np.complex128)
    for ip, l_p in enumerate(dmrs_syms):
        for b in range(n_rb):
            Yb = Y[l_p, 12 * b : 12 * b + 12, :]  # (12, 2_rx)
            p0_0, p0_1, p0_2 = 0.5 * (Yb[0] + Yb[2]), 0.5 * (Yb[4] + Yb[6]), 0.5 * (Yb[8] + Yb[10])
            p1_0, p1_1, p1_2 = 0.5 * (Yb[0] - Yb[2]), 0.5 * (Yb[4] - Yb[6]), 0.5 * (Yb[8] - Yb[10])
            for lay, (q0, q1, q2) in enumerate(((p0_0, p0_1, p0_2), (p1_0, p1_1, p1_2))):
                H_dmrs_mean[ip, b, :, lay] = (q0 + q1 + q2) / 3.0
                H_dmrs_slope[ip, b, :, lay] = (q2 - q0) / 8.0

    # Blind per-PRB & global channel power + 9-symbol temporal correlation -> Doppler bandwidth estimate
    p_h_prb = np.maximum(np.mean(np.abs(H_dmrs_mean) ** 2, axis=(0, 2, 3)) - sigma2_hat / 6.0, 0.04)  # (N_RB,)
    p_h_bar = float(np.mean(p_h_prb))
    num_corr = float(np.real(np.sum(np.conj(H_dmrs_mean[0]) * H_dmrs_mean[1])))
    e0 = max(float(np.sum(np.abs(H_dmrs_mean[0]) ** 2)) - n_rb * 4.0 * (sigma2_hat / 6.0), 1e-4)
    e1 = max(float(np.sum(np.abs(H_dmrs_mean[1]) ** 2)) - n_rb * 4.0 * (sigma2_hat / 6.0), 1e-4)
    rho9_hat = float(np.clip(num_corr / math.sqrt(e0 * e1), -0.38, 0.9995))
    fd_hat = float(_J0_FD_GRID[int(np.argmin(np.abs(_J0_VAL9 - rho9_hat)))])

    # Orthonormal bandlimited Doppler basis Phi (14, M_d) covering up to f_cut = 0.115 whenever rho9_hat < 0.90
    t_centered = np.arange(n_sym, dtype=np.float64) - 6.5
    if rho9_hat > 0.94:
        f_modes = np.array([-0.015, 0.0, 0.015], dtype=np.float64)
        fd_wiener = fd_hat
    else:
        # Note: J0(2*pi*fd*9) folds back above fd=0.0678, so whenever |rho9_hat| < 0.45 allow full 0.115 Doppler span!
        fd_wiener = max(fd_hat, 0.085) if rho9_hat < 0.35 else fd_hat
        f_cut = 0.115 if rho9_hat < 0.45 else min(max(1.35 * fd_hat, 0.055), 0.115)
        f_modes = np.linspace(-f_cut, f_cut, 7)
    B_raw = np.exp(1j * 2.0 * np.pi * t_centered[:, None] * f_modes[None, :])
    Phi, _ = np.linalg.qr(B_raw)  # (14, M_d), orthonormal columns
    m_d = Phi.shape[1]

    # Round-0 2-tap Wiener initialization across l=0..13 + soft 1-step EM anchor propagation from l=2 and l=11!
    l_p_arr = np.asarray(dmrs_syms, dtype=np.float64)
    R_pp = j0(2.0 * np.pi * fd_wiener * (l_p_arr[:, None] - l_p_arr[None, :])) + (sigma2_hat / (6.0 * p_h_bar)) * np.eye(2)
    H_hat = np.zeros((n_sym, n_sc, n_rx, n_lay), dtype=np.complex128)
    slope_interp = np.zeros((n_sym, n_rb, n_rx, n_lay), dtype=np.complex128)
    ce_var_sc = np.zeros((n_sym, n_sc), dtype=np.float64)

    for l_s in range(n_sym):
        r_ls = j0(2.0 * np.pi * fd_wiener * (float(l_s) - l_p_arr))
        w_ls = np.linalg.solve(R_pp, r_ls)
        eps_ce2 = max(0.0, 1.0 - float(r_ls @ w_ls))
        mean_ls = w_ls[0] * H_dmrs_mean[0] + w_ls[1] * H_dmrs_mean[1]    # (N_RB, 2, 2)
        slp_ls = w_ls[0] * H_dmrs_slope[0] + w_ls[1] * H_dmrs_slope[1]   # (N_RB, 2, 2)
        slope_interp[l_s] = slp_ls
        for b in range(n_rb):
            sl = slice(12 * b, 12 * b + 12)
            H_hat[l_s, sl] = mean_ls[b][None, :, :] + k_loc[:, None, None] * slp_ls[b][None, :, :]
            ce_var_sc[l_s, sl] = 2.0 * eps_ce2 * p_h_prb[b]

    # When Doppler is substantial (`rho9_hat < 0.70`), run 2 passes of soft-posterior 1-step propagation
    # (`l=2 -> 3 -> 4 -> 5 -> 6` and `l=11 -> 10 -> 9 -> 8 -> 7`, using ONLY soft `x_post` weighted by `1/(sig2 + v_post)`!)
    if rho9_hat < 0.70:
        step_err_1sym = max(0.02, 2.0 * (1.0 - float(j0(2.0 * np.pi * fd_wiener * 1.0))))
        chains = (([3, 4, 5, 6], 2), ([1, 0], 2), ([10, 9, 8, 7], 11), ([12, 13], 11))
        for _em_pass in range(2):
            for seq_syms, anch in chains:
                ip_a = 0 if anch == dmrs_syms[0] else 1
                h_prev_mean = H_dmrs_mean[ip_a].copy()  # (N_RB, 2, 2)
                var_prev = (sigma2_hat / 6.0) * np.ones(n_rb, dtype=np.float64)
                for l_s in seq_syms:
                    var_pred = var_prev + step_err_1sym * p_h_prb
                    # Build predicted H on symbol l_s and compute soft MMSE-PIC posterior symbols x_post, v_post
                    H_pred_l = np.empty((n_sc, n_rx, n_lay), dtype=np.complex128)
                    sig_l = np.empty(n_sc, dtype=np.float64)
                    for b in range(n_rb):
                        sl = slice(12 * b, 12 * b + 12)
                        H_pred_l[sl] = h_prev_mean[b][None] + k_loc[:, None, None] * slope_interp[l_s, b][None]
                        sig_l[sl] = sigma2_hat + 2.0 * var_pred[b]

                    x_p = np.zeros((n_sc, n_lay), dtype=np.complex128)
                    v_p = np.ones((n_sc, n_lay), dtype=np.float64)
                    for lay in range(n_lay):
                        oth = 1 - lay
                        hl, ho = H_pred_l[:, :, lay], H_pred_l[:, :, oth]
                        c00 = np.abs(ho[:, 0]) ** 2 + sig_l
                        c11 = np.abs(ho[:, 1]) ** 2 + sig_l
                        c01 = ho[:, 0] * np.conj(ho[:, 1])
                        det = np.maximum(np.real(c00 * c11 - np.abs(c01) ** 2), 1e-10)
                        ci0 = (c11 * hl[:, 0] - c01 * hl[:, 1]) / det
                        ci1 = (-np.conj(c01) * hl[:, 0] + c00 * hl[:, 1]) / det
                        g = np.maximum(np.real(np.conj(hl[:, 0]) * ci0 + np.conj(hl[:, 1]) * ci1), 1e-6)
                        xh = (np.conj(ci0) * Y[l_s, :, 0] + np.conj(ci1) * Y[l_s, :, 1]) / g
                        _, xp_lay, vp_lay = soft_demap_16qam(xh, 1.0 / g)
                        x_p[:, lay] = xp_lay
                        v_p[:, lay] = vp_lay

                    # Soft MAP update of h_prev_mean per PRB (outer 16-QAM corners have small v_p and dominate cleanly!)
                    for b in range(n_rb):
                        sl = slice(12 * b, 12 * b + 12)
                        Xb = x_p[sl]  # (12, 2)
                        vb_row = np.sum(v_p[sl], axis=1)  # (12,)
                        w_sc = 1.0 / np.maximum(sigma2_hat + p_h_prb[b] * vb_row, 1e-4)  # (12,)
                        Y_fl = Y[l_s, sl] - (k_loc[:, None] * Xb) @ slope_interp[l_s, b].T
                        prec_prior = 1.0 / max(var_pred[b], 1e-4)
                        Xw = Xb * w_sc[:, None]
                        gram_b = Xb.conj().T @ Xw + prec_prior * np.eye(2)
                        rhs_b = Xw.conj().T @ Y_fl + prec_prior * h_prev_mean[b].T
                        cov_b = np.linalg.inv(gram_b)
                        h_prev_mean[b] = (cov_b @ rhs_b).T
                        var_prev[b] = max(1e-4, 0.5 * float(np.real(np.trace(cov_b))))
                        H_hat[l_s, sl] = h_prev_mean[b][None] + k_loc[:, None, None] * slope_interp[l_s, b][None]
                        ce_var_sc[l_s, sl] = float(np.real(np.trace(cov_b)))

    x_soft = np.zeros((len(data_syms), n_sc, n_lay), dtype=np.complex128)
    v_soft = np.ones((len(data_syms), n_sc, n_lay), dtype=np.float64)
    dec_info = None
    phi_outer = np.array([np.outer(Phi[l].conj(), Phi[l]) for l in range(n_sym)])  # (14, M_d, M_d)

    for r3_it in range(5):
        H_d = H_hat[data_syms].reshape(-1, n_rx, n_lay)
        Y_d = Y[data_syms].reshape(-1, n_rx)
        ce_d = ce_var_sc[data_syms].reshape(-1)
        xs = x_soft.reshape(-1, n_lay)
        vs = v_soft.reshape(-1, n_lay)

        x_est = np.empty_like(xs)
        eff_var = np.empty_like(vs)
        sig_tot = sigma2_hat + ce_d
        for lay in range(n_lay):
            other = 1 - lay
            y_pic = Y_d - H_d[:, :, other] * xs[:, other : other + 1] if r3_it > 0 else Y_d
            v_oth = vs[:, other] if r3_it > 0 else np.ones(len(Y_d))
            h_l = H_d[:, :, lay]
            h_o = H_d[:, :, other]
            c00 = v_oth * (np.abs(h_o[:, 0]) ** 2) + sig_tot
            c11 = v_oth * (np.abs(h_o[:, 1]) ** 2) + sig_tot
            c01 = v_oth * h_o[:, 0] * np.conj(h_o[:, 1])
            det = np.maximum(np.real(c00 * c11 - np.abs(c01) ** 2), 1e-10)
            ci_h0 = (c11 * h_l[:, 0] - c01 * h_l[:, 1]) / det
            ci_h1 = (-np.conj(c01) * h_l[:, 0] + c00 * h_l[:, 1]) / det
            gain = np.maximum(np.real(np.conj(h_l[:, 0]) * ci_h0 + np.conj(h_l[:, 1]) * ci_h1), 1e-6)
            proj = np.conj(ci_h0) * y_pic[:, 0] + np.conj(ci_h1) * y_pic[:, 1]
            x_est[:, lay] = proj / gain
            eff_var[:, lay] = 1.0 / gain

        llr, _, _ = soft_demap_16qam(x_est.ravel(), eff_var.ravel())
        dec_info, _, x_s_flat, v_s_flat = codec.decode_soft_r3(llr)

        if r3_it < 4:
            if use_true_data_in_r3:
                x_soft = tx_syms_data.copy()
                v_soft = np.full_like(v_soft, 1e-4)
            else:
                x_soft = x_s_flat.reshape(len(data_syms), n_sc, n_lay)
                v_soft = v_s_flat.reshape(len(data_syms), n_sc, n_lay)

            # Joint 14-symbol bandlimited Doppler-basis MAP channel update per PRB (`14x14` linear solve)
            w_dmrs = 6.0 / max(sigma2_hat, 1e-5)
            eye2 = np.eye(2, dtype=np.complex128)
            for b in range(n_rb):
                sl = slice(12 * b, 12 * b + 12)
                lam_theta = float(m_d) / (float(n_sym) * p_h_prb[b])
                gram = lam_theta * np.eye(2 * m_d, dtype=np.complex128)
                rhs = np.zeros((2 * m_d, n_rx), dtype=np.complex128)

                for ip, l_p in enumerate(dmrs_syms):
                    gram += w_dmrs * np.kron(eye2, phi_outer[l_p])
                    hm_t = H_dmrs_mean[ip, b].T  # (2_lay, 2_rx)
                    rhs += w_dmrs * (hm_t[:, None, :] * Phi[l_p].conj()[None, :, None]).reshape(2 * m_d, n_rx)

                for idx_d, l_s in enumerate(data_syms):
                    Xb = x_soft[idx_d, sl]   # (12, 2_lay)
                    vb = v_soft[idx_d, sl]   # (12, 2_lay)
                    v_sum = float(np.mean(np.sum(vb, axis=1)))
                    w_d = 1.0 / max(sigma2_hat + p_h_prb[b] * v_sum, 1e-4)
                    # Remove intra-PRB slope contribution before fitting PRB mean trajectory
                    Y_flat = Y[l_s, sl] - (k_loc[:, None] * Xb) @ slope_interp[l_s, b].T
                    Gx = Xb.conj().T @ Xb
                    Rxy = Xb.conj().T @ Y_flat  # (2_lay, 2_rx)
                    gram += w_d * np.kron(Gx, phi_outer[l_s])
                    rhs += w_d * (Rxy[:, None, :] * Phi[l_s].conj()[None, :, None]).reshape(2 * m_d, n_rx)

                cov_post = np.linalg.inv(gram)
                theta_3d = (cov_post @ rhs).reshape(2, m_d, n_rx)
                h_mean_post = np.einsum("lm,umr->lru", Phi, theta_3d)  # (14, 2_rx, 2_lay)
                cov0 = cov_post[:m_d, :m_d]
                cov1 = cov_post[m_d:, m_d:]

                for l_s in range(n_sym):
                    H_hat[l_s, sl] = h_mean_post[l_s][None, :, :] + k_loc[:, None, None] * slope_interp[l_s, b][None, :, :]
                    phi_l = Phi[l_s]
                    v0 = max(0.0, float(np.real(phi_l @ (cov0 @ phi_l.conj()))))
                    v1 = max(0.0, float(np.real(phi_l @ (cov1 @ phi_l.conj()))))
                    ce_var_sc[l_s, sl] = v0 + v1

    return score_fer(dec_info, info_bits)


# =============================================================================
# Frozen Section-1 Readout & Verdict Evaluator (`ideas/r27/k_predictions.md`)
# =============================================================================

def interp_snr01_strict(snrs: Sequence[float], errs: Sequence[int], ns: Sequence[int], target_fer: float = 0.10) -> Tuple[Optional[float], str]:
    """Returns `(snr_at_0.1, status)` where `status` is `'ok'`, `'left_censored'`, or `'above_0.1'`."""
    snrs_a = np.asarray(snrs, dtype=np.float64)
    errs_a = np.asarray(errs, dtype=np.float64)
    ns_a = np.asarray(ns, dtype=np.float64)
    fers_raw = errs_a / np.maximum(ns_a, 1.0)
    fers_eff = np.maximum(errs_a, 0.5) / np.maximum(ns_a, 1.0)

    if fers_raw[0] < target_fer:
        return None, "left_censored"
    if np.all(fers_raw > target_fer):
        return None, "above_0.1"
    if fers_raw[0] == target_fer:
        return float(snrs_a[0]), "ok"
    for i in range(len(snrs_a) - 1):
        if fers_raw[i] > target_fer >= fers_raw[i + 1]:
            f0 = math.log10(float(fers_eff[i]))
            f1 = math.log10(float(fers_eff[i + 1]))
            ft = math.log10(target_fer)
            if abs(f1 - f0) < 1e-12:
                return float(snrs_a[i + 1]), "ok"
            w = (ft - f0) / (f1 - f0)
            return float(snrs_a[i] + w * (snrs_a[i + 1] - snrs_a[i])), "ok"
    return None, "above_0.1"


def interp_snr01_clamped_for_boot(snrs: Sequence[float], errs: Sequence[int], ns: Sequence[int], target_fer: float = 0.10) -> float:
    """Conservative clamped crossing for single bootstrap resamples per Section 1."""
    val, st = interp_snr01_strict(snrs, errs, ns, target_fer)
    if val is not None:
        return val
    if st == "left_censored":
        return float(snrs[0])
    return float(snrs[-1])


def evaluate_pattern_teeth_r27(
    patterns_ordered: Tuple[str, str, str],  # (P_good, P_mid, P_bad)
    snr_grid_db: Sequence[float],
    results_by_pat: Dict[str, Dict[str, Dict[float, List[int]]]],
    min_n_frames: int = 200,
    n_boot: int = 2000,
    boot_seed: int = 20261207,
    units_per_frame: int = 1,
) -> Dict[str, object]:
    """Evaluates `(P_good, P_mid, P_bad)` strictly under `ideas/r27/k_predictions.md` Section 1.
    `results_by_pat[pat][arm][snr]` holds per-frame failed-block counts (`0..units_per_frame`, length N)
    for arms `'U'`, `'S'`, `'C'`, `'D'` (plus optional `'U_clean'`, `'D_probe'`).
    """
    p_good, p_mid, p_bad = patterns_ordered
    snrs = [float(s) for s in snr_grid_db]
    n_frames = len(results_by_pat[p_good]["U"][snrs[0]])
    n_units = max(1, int(units_per_frame) * n_frames)
    n_frames_ok = bool(n_frames >= min_n_frames)

    pat_summary = {}
    snr01_map: Dict[str, Dict[str, Optional[float]]] = {}
    status_map: Dict[str, Dict[str, str]] = {}

    for p in patterns_ordered:
        pat_summary[p] = {"curves": {}, "snr_at_0.1": {}, "crossing_status": {}}
        snr01_map[p] = {}
        status_map[p] = {}
        arms_present = list(results_by_pat[p].keys())
        for idx, s in enumerate(snrs):
            n_f = len(results_by_pat[p]["U"][s])
            n_u = max(1, int(units_per_frame) * n_f)
            pt = {"N": n_f, "N_blocks": n_u, "fer": {}, "err_counts": {}}
            for a in arms_present:
                arr = results_by_pat[p][a][s]
                ec = int(np.sum(arr))
                pt["err_counts"][a] = ec
                pt["fer"][a] = round(ec / float(n_u), 5)
            pat_summary[p]["curves"][f"{s:.1f}dB"] = pt
        for a in arms_present:
            errs = [int(np.sum(results_by_pat[p][a][s])) for s in snrs]
            ns = [int(units_per_frame) * len(results_by_pat[p][a][s]) for s in snrs]
            val, st = interp_snr01_strict(snrs, errs, ns, 0.10)
            snr01_map[p][a] = val
            status_map[p][a] = st
            pat_summary[p]["snr_at_0.1"][a] = round(val, 4) if val is not None else None
            pat_summary[p]["crossing_status"][a] = st

    # Check if U(P_bad) collapsed on top 2 points
    top2_snrs = [snrs[-2], snrs[-1]]
    u_bad_top2 = [float(np.sum(results_by_pat[p_bad]["U"][s])) / float(n_units) for s in top2_snrs]
    if any(u > 0.10 for u in u_bad_top2) and status_map[p_bad]["U"] == "above_0.1":
        return {
            "readout_mode": "upper_bound_collapsed",
            "n_frames": n_frames,
            "n_frames_ok": n_frames_ok,
            "patterns_ordered": list(patterns_ordered),
            "per_pattern": pat_summary,
            "HIT": False,
        }

    # Check floor mode condition strictly per Section 1:
    # S(P_bad) never <= 0.10 on entire grid AND > 0.10 across top 6 dB, while on top 2 points U(P_bad) <= 0.10 and S(P_good) <= 0.10
    s_bad_all = [float(np.sum(results_by_pat[p_bad]["S"][s])) / float(n_units) for s in snrs]
    top_6db_snrs = [s for s in snrs if s >= snrs[-1] - 6.0 - 1e-9]
    s_bad_top6 = [float(np.sum(results_by_pat[p_bad]["S"][s])) / float(n_units) for s in top_6db_snrs]
    s_good_top2 = [float(np.sum(results_by_pat[p_good]["S"][s])) / float(n_units) for s in top2_snrs]

    use_floor_mode = (
        all(f > 0.10 for f in s_bad_all)
        and all(f > 0.10 for f in s_bad_top6)
        and all(u <= 0.10 for u in u_bad_top2)
        and all(fg <= 0.10 for fg in s_good_top2)
    )

    rng = np.random.default_rng(boot_seed)

    if not use_floor_mode:
        # Performance branch: all participating curves (U, S, C of all 3 patterns) must bracket 0.10
        req_ok = all(
            snr01_map[p][a] is not None
            for p in patterns_ordered
            for a in ("U", "S", "C")
        )
        if not req_ok:
            return {
                "readout_mode": "unbracketed_performance_inconclusive",
                "n_frames": n_frames,
                "n_frames_ok": n_frames_ok,
                "patterns_ordered": list(patterns_ordered),
                "per_pattern": pat_summary,
                "HIT": False,
            }

        loss_u = {p: float(snr01_map[p]["S"] - snr01_map[p]["U"]) for p in patterns_ordered}
        loss_c = {p: float(snr01_map[p]["S"] - snr01_map[p]["C"]) for p in patterns_ordered}
        delta_u = float(loss_u[p_bad] - loss_u[p_good])
        delta_c = float(loss_c[p_bad] - loss_c[p_good])
        mono_ok = bool((loss_u[p_good] <= loss_u[p_mid]) and (loss_u[p_mid] <= loss_u[p_bad]))

        # Joint whole-frame paired bootstrap across patterns, arms, and SNRs
        arr_cache = {
            (p, a): np.array([results_by_pat[p][a][s] for s in snrs], dtype=np.int32)  # (S_len, N)
            for p in patterns_ordered
            for a in ("U", "S", "C")
        }
        ns_vec = [n_units] * len(snrs)
        b_du, b_dc = np.empty(n_boot, dtype=np.float64), np.empty(n_boot, dtype=np.float64)
        for b in range(n_boot):
            idx = rng.integers(0, n_frames, size=n_frames)
            s_bad_b = interp_snr01_clamped_for_boot(snrs, np.sum(arr_cache[(p_bad, "S")][:, idx], axis=1), ns_vec)
            u_bad_b = interp_snr01_clamped_for_boot(snrs, np.sum(arr_cache[(p_bad, "U")][:, idx], axis=1), ns_vec)
            c_bad_b = interp_snr01_clamped_for_boot(snrs, np.sum(arr_cache[(p_bad, "C")][:, idx], axis=1), ns_vec)
            s_good_b = interp_snr01_clamped_for_boot(snrs, np.sum(arr_cache[(p_good, "S")][:, idx], axis=1), ns_vec)
            u_good_b = interp_snr01_clamped_for_boot(snrs, np.sum(arr_cache[(p_good, "U")][:, idx], axis=1), ns_vec)
            c_good_b = interp_snr01_clamped_for_boot(snrs, np.sum(arr_cache[(p_good, "C")][:, idx], axis=1), ns_vec)
            b_du[b] = (s_bad_b - u_bad_b) - (s_good_b - u_good_b)
            b_dc[b] = (s_bad_b - c_bad_b) - (s_good_b - c_good_b)

        ci_du = [float(np.percentile(b_du, 2.5)), float(np.percentile(b_du, 97.5))]
        ci_dc = [float(np.percentile(b_dc, 2.5)), float(np.percentile(b_dc, 97.5))]
        hit = bool(
            n_frames_ok
            and (delta_u >= 1.0)
            and (ci_du[0] >= 0.5)
            and (delta_c >= 1.0)
            and (ci_dc[0] >= 0.5)
            and mono_ok
        )
        # Ranking flip readout: coherent U(P_bad) < U(P_good) (lower SNR is better!) vs S(P_bad) > S(P_good)
        u_diff = float(snr01_map[p_good]["U"] - snr01_map[p_bad]["U"])  # >0 means P_bad better under Genie
        s_diff = float(snr01_map[p_bad]["S"] - snr01_map[p_good]["S"])  # >0 means P_good better under Steelman
        return {
            "readout_mode": "performance_snr_at_fer_0.1",
            "n_frames": n_frames,
            "n_frames_ok": n_frames_ok,
            "patterns_ordered": list(patterns_ordered),
            "loss_u_db": {k: round(v, 4) for k, v in loss_u.items()},
            "loss_c_db": {k: round(v, 4) for k, v in loss_c.items()},
            "delta_u_bad_minus_good_db": round(delta_u, 4),
            "delta_u_ci95": [round(ci_du[0], 4), round(ci_du[1], 4)],
            "delta_c_bad_minus_good_db": round(delta_c, 4),
            "delta_c_ci95": [round(ci_dc[0], 4), round(ci_dc[1], 4)],
            "monotonic_order_ok": mono_ok,
            "ranking_flip_check": {
                "genie_good_minus_bad_snr_db": round(u_diff, 4),
                "steel_bad_minus_good_snr_db": round(s_diff, 4),
                "flipped": bool(u_diff > 0.0 and s_diff > 0.0),
            },
            "per_pattern": pat_summary,
            "HIT": hit,
        }

    # Same-unit Floor Branch across top 2 SNR points
    top2_eval = {}
    all_pts_ok = True
    for s in top2_snrs:
        ru = {}
        rc = {}
        for p in patterns_ordered:
            es = max(float(np.sum(results_by_pat[p]["S"][s])), 0.5) / n_frames
            eu = max(float(np.sum(results_by_pat[p]["U"][s])), 0.5) / n_frames
            ec = max(float(np.sum(results_by_pat[p]["C"][s])), 0.5) / n_frames
            ru[p] = es / eu
            rc[p] = es / ec
        net_ru_ratio = ru[p_bad] / max(ru[p_good], 1.0)
        net_rc_ratio = rc[p_bad] / max(rc[p_good], 1.0)
        mono_s = bool((ru[p_good] <= ru[p_mid]) and (ru[p_mid] <= ru[p_bad]))

        # Joint frame bootstrap for net_ru_ratio and net_rc_ratio
        arr_s_bad = np.asarray(results_by_pat[p_bad]["S"][s])
        arr_u_bad = np.asarray(results_by_pat[p_bad]["U"][s])
        arr_c_bad = np.asarray(results_by_pat[p_bad]["C"][s])
        arr_s_good = np.asarray(results_by_pat[p_good]["S"][s])
        arr_u_good = np.asarray(results_by_pat[p_good]["U"][s])
        arr_c_good = np.asarray(results_by_pat[p_good]["C"][s])

        b_ru, b_rc = np.empty(n_boot, dtype=np.float64), np.empty(n_boot, dtype=np.float64)
        for b in range(n_boot):
            idx = rng.integers(0, n_frames, size=n_frames)
            ru_b = (max(float(np.sum(arr_s_bad[idx])), 0.5) / max(float(np.sum(arr_u_bad[idx])), 0.5))
            ru_g = (max(float(np.sum(arr_s_good[idx])), 0.5) / max(float(np.sum(arr_u_good[idx])), 0.5))
            rc_b = (max(float(np.sum(arr_s_bad[idx])), 0.5) / max(float(np.sum(arr_c_bad[idx])), 0.5))
            rc_g = (max(float(np.sum(arr_s_good[idx])), 0.5) / max(float(np.sum(arr_c_good[idx])), 0.5))
            b_ru[b] = ru_b / max(ru_g, 1.0)
            b_rc[b] = rc_b / max(rc_g, 1.0)

        ci_ru = [float(np.percentile(b_ru, 2.5)), float(np.percentile(b_ru, 97.5))]
        ci_rc = [float(np.percentile(b_rc, 2.5)), float(np.percentile(b_rc, 97.5))]
        pt_ok = bool(
            (net_ru_ratio >= 5.0)
            and (ci_ru[0] >= 3.5)
            and (net_rc_ratio >= 5.0)
            and (ci_rc[0] >= 3.5)
            and mono_s
        )
        if not pt_ok:
            all_pts_ok = False
        top2_eval[f"{s:.1f}dB"] = {
            "R_U": {k: round(v, 4) for k, v in ru.items()},
            "R_C": {k: round(v, 4) for k, v in rc.items()},
            "net_R_U_bad_over_good": round(net_ru_ratio, 4),
            "net_R_U_ci95": [round(ci_ru[0], 4), round(ci_ru[1], 4)],
            "net_R_C_bad_over_good": round(net_rc_ratio, 4),
            "net_R_C_ci95": [round(ci_rc[0], 4), round(ci_rc[1], 4)],
            "monotonic_R_U_ok": mono_s,
            "point_pass": pt_ok,
        }

    return {
        "readout_mode": "floor_ratio_top2_same_unit",
        "n_frames": n_frames,
        "n_frames_ok": n_frames_ok,
        "patterns_ordered": list(patterns_ordered),
        "top2_floor_eval": top2_eval,
        "per_pattern": pat_summary,
        "HIT": bool(n_frames_ok and all_pts_ok),
    }


def save_r27_json(path: str, payload: Dict[str, object], config_dict: Dict[str, object]) -> None:
    out = {"_argv": list(sys.argv), "_config": config_dict}
    out.update(payload)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
