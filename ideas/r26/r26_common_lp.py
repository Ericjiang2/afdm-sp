#!/usr/bin/env python3
"""Shared Rate-1/2 QC-LDPC Turbo Soft-Feedback Codec & `criterion.md` §3 Readout Evaluator
for Round 26 Class-A Teardowns (`K1`, `K2`, `K3`).
"""
import math
from typing import Dict, List, Optional, Sequence, Tuple
import numpy as np

from class_a_teardown_bench import CONST_16QAM, BITS_16QAM, paired_bootstrap_ci, save_r26_json


def _build_qc_ldpc_256_512(seed: int = 42):
    rng = np.random.default_rng(seed)
    z = 32
    mb, nb = 8, 16  # 256 x 512, exact Rate 1/2
    H = np.zeros((mb * z, nb * z), dtype=np.uint8)
    # Invertible dual-diagonal + z-offset parity staircase on left 256x256 block
    for r in range(mb * z):
        H[r, r] = 1
        if r > 0:
            H[r, r - 1] = 1
        if r >= z:
            H[r, r - z] ^= 1
    # Regular column-weight-3 quasi-cyclic circulants on right 256x256 systematic block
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
    return H, row_vars, mask, safe_vars


H_LDPC, _ROW_VARS, _MASK, _SAFE_VARS = _build_qc_ldpc_256_512(42)


def ldpc_encode_256(info_bits_256: np.ndarray) -> np.ndarray:
    """Systematic Rate-1/2 QC-LDPC encoder: 256 info bits -> 512 codeword bits [parity(256), info(256)]."""
    m, z = 256, 32
    rhs = (H_LDPC[:, m:] @ info_bits_256) & 1
    p = np.zeros(m, dtype=np.uint8)
    for r in range(m):
        acc = int(rhs[r])
        if r > 0:
            acc ^= int(p[r - 1])
        if r >= z:
            acc ^= int(p[r - z])
        p[r] = acc
    return np.concatenate([p, info_bits_256.astype(np.uint8)])


def ldpc_decode_ms_512(llr_bit1_pos: np.ndarray, max_iter: int = 18, alpha_ms: float = 0.75) -> Tuple[np.ndarray, bool, np.ndarray]:
    """Normalized min-sum LDPC decoder.
    Input convention: `llr_bit1_pos > 0` means bit 1 is more likely (matches `soft_demap_qam` m1 - m0!).
    Returns: `(info_hat_256, syndrome_ok, post_llr_bit1_pos_512)`.
    """
    # Convert to internal llr0 > 0 => bit 0 convention
    llr0 = np.clip(-np.asarray(llr_bit1_pos, dtype=np.float64), -30.0, 30.0)
    m, D = _ROW_VARS.shape
    c2v = np.zeros((m, D), dtype=np.float64)
    post0 = llr0.copy()
    idx_rows = np.arange(m)[:, None]

    for _ in range(max_iter):
        hard = (post0 < 0.0).astype(np.uint8)
        if not np.any((H_LDPC @ hard) & 1):
            return hard[256:], True, -post0

        v2c = np.where(_MASK, post0[_SAFE_VARS] - c2v, 1e9)
        sgn = np.where(_MASK & (v2c < 0.0), -1.0, 1.0)
        prod_sgn = np.prod(sgn, axis=1, keepdims=True) * sgn
        abs_v = np.where(_MASK, np.abs(v2c), 1e9)

        # Exact min1 and min2 per check row
        min1_idx = np.argmin(abs_v, axis=1, keepdims=True)
        min1 = np.take_along_axis(abs_v, min1_idx, axis=1)
        abs_v2 = abs_v.copy()
        np.put_along_axis(abs_v2, min1_idx, 1e9, axis=1)
        min2 = np.min(abs_v2, axis=1, keepdims=True)

        mag = np.where(np.arange(D)[None, :] == min1_idx, min2, min1)
        c2v_new = np.where(_MASK, alpha_ms * prod_sgn * mag, 0.0)
        # Accumulate check-to-variable messages into post0
        post0 = llr0.copy()
        np.add.at(post0, _SAFE_VARS[_MASK], c2v_new[_MASK])
        c2v = c2v_new

    hard = (post0 < 0.0).astype(np.uint8)
    synd_ok = not bool(np.any((H_LDPC @ hard) & 1))
    return hard[256:], synd_ok, -post0


class SlotQCLDPCCodec:
    """Multi-codeword slot Rate-1/2 QC-LDPC with cross-slot bit interleaving and soft 16-QAM R3 reconstruction."""

    def __init__(self, n_data_re: int, seed: int = 202626):
        self.n_data_re = int(n_data_re)
        self.total_re_bits = 4 * self.n_data_re
        self.n_cw = max(1, self.total_re_bits // 512)
        self.used_bits = 512 * self.n_cw
        self.n_info_bits = 256 * self.n_cw
        rng = np.random.default_rng(seed + self.n_data_re)
        self.perm = rng.permutation(self.used_bits)
        self.inv_perm = np.argsort(self.perm)
        # Pad remaining RE bits (if n_data_re*4 not divisible by 512) with deterministic known QPSK/16-QAM scrambling bits
        self.rem_bits = self.total_re_bits - self.used_bits
        self.pad_bits = rng.integers(0, 2, size=self.rem_bits, dtype=np.uint8) if self.rem_bits > 0 else np.zeros(0, dtype=np.uint8)

    def encode_slot(self, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray]:
        """Returns (info_bits: shape (n_cw, 256), tx_16qam_syms: shape (n_data_re,))."""
        info = rng.integers(0, 2, size=(self.n_cw, 256), dtype=np.uint8)
        cw = np.array([ldpc_encode_256(info[b]) for b in range(self.n_cw)], dtype=np.uint8)
        interleaved = cw.ravel()[self.perm]
        full_bits = np.concatenate([interleaved, self.pad_bits]) if self.rem_bits > 0 else interleaved
        b4 = full_bits.reshape(self.n_data_re, 4)
        idx = (b4[:, 0] << 3) | (b4[:, 1] << 2) | (b4[:, 2] << 1) | b4[:, 3]
        return info, CONST_16QAM[idx]

    def decode_and_reconstruct_soft(
        self, llr_re_4: np.ndarray, damp_post: float = 0.65
    ) -> Tuple[np.ndarray, bool, np.ndarray, np.ndarray]:
        """Blindly decodes slot LLRs (`llr_re_4` shape `(n_data_re, 4)`, `>0 => bit 1`) and builds coded soft 16-QAM
        posterior expectations `(x_soft, var_soft)` for R3 feedback. Takes NO `info_true` argument so truth bits can
        never enter feedback or early-stop control!
        """
        flat_llr = llr_re_4.reshape(-1)[: self.used_bits]
        cw_llr = flat_llr[self.inv_perm].reshape(self.n_cw, 512)
        post_cw = np.zeros_like(cw_llr)
        dec_info = np.zeros((self.n_cw, 256), dtype=np.uint8)
        all_synd_ok = True
        for b in range(self.n_cw):
            dec_b, synd_ok, post_b = ldpc_decode_ms_512(cw_llr[b])
            dec_info[b] = dec_b
            if not synd_ok:
                all_synd_ok = False
                post_cw[b] = np.clip(damp_post * post_b, -12.0, 12.0)
            else:
                # Parity check passed blindly at receiver: lock strong coded bits cleanly
                c_enc = ldpc_encode_256(dec_b)
                post_cw[b] = np.where(c_enc == 1, 14.0, -14.0)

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


def score_slot_fer(dec_info: np.ndarray, info_true: np.ndarray) -> int:
    """Computes binary slot frame error AFTER all receiver iterations have completed."""
    return int(np.any(dec_info != info_true))


# =============================================================================
# `criterion.md` §3 Exact SNR@0.1 & Floor-Ratio Verdict Reader
# =============================================================================

def interp_snr_at_fer_v2(snr_grid_db: Sequence[float], err_counts: Sequence[int], n_frames: Sequence[int], target_fer: float = 0.10) -> Optional[float]:
    """`criterion.md` v2 §3 line 58 exact log10(FER) linear interpolation between adjacent grid points;
    0 error frames is treated as 0.5 error frames (`max(err_count, 0.5) / N`).
    Requires a genuine bracket (`fers_raw[i] > target_fer >= fers_raw[i + 1]`); returns `None` if unbracketed on left or right.
    """
    snrs = np.asarray(snr_grid_db, dtype=np.float64)
    errs = np.asarray(err_counts, dtype=np.float64)
    ns = np.asarray(n_frames, dtype=np.float64)
    fers_raw = errs / np.maximum(ns, 1.0)
    fers_eff = np.maximum(errs, 0.5) / np.maximum(ns, 1.0)

    if len(snrs) < 2 or np.all(fers_raw > target_fer) or fers_raw[0] <= target_fer:
        return None
    for i in range(len(snrs) - 1):
        if fers_raw[i] > target_fer >= fers_raw[i + 1]:
            f0 = math.log10(float(fers_eff[i]))
            f1 = math.log10(float(fers_eff[i + 1]))
            ft = math.log10(target_fer)
            if abs(f1 - f0) < 1e-12:
                return float(snrs[i + 1])
            w = (ft - f0) / (f1 - f0)
            return float(snrs[i] + w * (snrs[i + 1] - snrs[i]))
    return None


def evaluate_criterion_v2(
    snr_grid_db: Sequence[float],
    fer_u_imp: Dict[float, Sequence[int]],
    fer_s_imp: Dict[float, Sequence[int]],
    fer_c_ctl: Dict[float, Sequence[int]],
    fer_u_ctl: Optional[Dict[float, Sequence[int]]] = None,
    fer_d_imp: Optional[Dict[float, Sequence[int]]] = None,
    thr_db: float = 1.0,
    thr_ratio: float = 5.0,
    min_n_frames: int = 200,
) -> Dict[str, object]:
    """Implements `criterion.md` v2 §3 (lines 50-61 & 131-132) verbatim:
    1. Sanity check (`LESSONS` obs 1): on unimpaired control (`ctl`), `U_ctl` must not beat `C` (`S_ctl`) beyond MC noise.
    2. Upper-bound collapse check: if `U_imp` never reaches `FER <= 0.10` on `snr_grid_db`,
       return `readout_mode = 'upper_bound_collapsed'`, `HIT = False`.
    3. Floor readout condition: ONLY when `S_imp` never drops to `<= 0.10` across the highest 6 dB
       span of the grid (`snr >= snr_max - 6.0 - 1e-9`). Reads `FER_S / FER_U` (headroom) and
       `FER_S / FER_C` (net headroom; `U` does NOT participate) on the highest two SNR points,
       with 0 error frames counted as 0.5 error frames. Both points must clear `thr_ratio` and `FER_U <= 0.10`.
    4. Otherwise performance readout (`snr_at_fer_0.1`):
       - Requires genuine crossings for `U_imp`, `S_imp`, and `C_clean_S` (never falls through to floor mode!).
       - `headroom_db = SNR_0.1(S_imp) - SNR_0.1(U_imp)`
       - `net_headroom_db = SNR_0.1(S_imp) - SNR_0.1(C)` (`U` does NOT participate!)
       `HIT = n_frames_ok and clean_control_ok and (headroom_db >= thr_db) and (net_headroom_db >= thr_db)`.
    """
    snrs = [float(s) for s in snr_grid_db]
    n_vec = [len(fer_u_imp[s]) for s in snrs]
    n_frames_ok = bool(min(n_vec) >= min_n_frames)
    err_u_i = [int(np.sum(fer_u_imp[s])) for s in snrs]
    err_s_i = [int(np.sum(fer_s_imp[s])) for s in snrs]
    err_c = [int(np.sum(fer_c_ctl[s])) for s in snrs]
    err_u_c = [int(np.sum(fer_u_ctl[s])) for s in snrs] if fer_u_ctl is not None else err_c
    err_d_i = [int(np.sum(fer_d_imp[s])) for s in snrs] if fer_d_imp is not None else None

    mu_u_i = [e / max(1, n) for e, n in zip(err_u_i, n_vec)]
    mu_s_i = [e / max(1, n) for e, n in zip(err_s_i, n_vec)]
    mu_c = [e / max(1, n) for e, n in zip(err_c, n_vec)]
    mu_u_c = [e / max(1, n) for e, n in zip(err_u_c, n_vec)]
    mu_d_i = [e / max(1, n) for e, n in zip(err_d_i, n_vec)] if err_d_i is not None else None

    clean_u_minus_c = [round(u - c, 5) for u, c in zip(mu_u_c, mu_c)]
    max_clean_c_excess = float(max(c - u for u, c in zip(mu_u_c, mu_c)))
    snr01_u_ctl = interp_snr_at_fer_v2(snrs, err_u_c, n_vec, 0.10)
    snr01_c = interp_snr_at_fer_v2(snrs, err_c, n_vec, 0.10)
    if snr01_c is not None and snr01_u_ctl is not None:
        clean_control_ok = bool((snr01_u_ctl - snr01_c) >= -0.80)
    else:
        clean_control_ok = bool(max_clean_c_excess <= 0.15)

    curve_table = {}
    for idx, s in enumerate(snrs):
        curve_table[f"{s:.1f}dB"] = {
            "N": n_vec[idx],
            "U_imp": round(mu_u_i[idx], 5),
            "S_imp": round(mu_s_i[idx], 5),
            "C_clean_S": round(mu_c[idx], 5),
            "U_clean": round(mu_u_c[idx], 5),
            "D_true_data": round(mu_d_i[idx], 5) if mu_d_i is not None else None,
            "err_counts": {
                "U_imp": err_u_i[idx],
                "S_imp": err_s_i[idx],
                "C_clean_S": err_c[idx],
                "U_clean": err_u_c[idx],
                "D_true_data": err_d_i[idx] if err_d_i is not None else None,
            },
        }

    if all(u > 0.10 for u in mu_u_i):
        return {
            "readout_mode": "upper_bound_collapsed",
            "n_frames_ok": n_frames_ok,
            "clean_control_ok": clean_control_ok,
            "snr_grid_db": snrs,
            "curves": curve_table,
            "clean_u_minus_c": clean_u_minus_c,
            "HIT": False,
        }

    snr_max = snrs[-1]
    top_6db_indices = [i for i, s in enumerate(snrs) if s >= snr_max - 6.0 - 1e-9]
    use_floor_mode = all(mu_s_i[i] > 0.10 for i in top_6db_indices)

    snr01_u = interp_snr_at_fer_v2(snrs, err_u_i, n_vec, 0.10)
    snr01_s = interp_snr_at_fer_v2(snrs, err_s_i, n_vec, 0.10)
    snr01_d = interp_snr_at_fer_v2(snrs, err_d_i, n_vec, 0.10) if err_d_i is not None else None

    if not use_floor_mode:
        if snr01_s is None or snr01_u is None or snr01_c is None:
            return {
                "readout_mode": "unbracketed_crossing_at_fer_0.1",
                "n_frames_ok": n_frames_ok,
                "clean_control_ok": clean_control_ok,
                "snr_grid_db": snrs,
                "curves": curve_table,
                "clean_u_minus_c": clean_u_minus_c,
                "snr_at_0.1": {
                    "U_imp": snr01_u,
                    "S_imp": snr01_s,
                    "C_clean_S": snr01_c,
                    "U_clean": snr01_u_ctl,
                    "D_true_data": snr01_d,
                },
                "HIT": False,
            }
        headroom_db = float(snr01_s - snr01_u)
        net_headroom_db = float(snr01_s - snr01_c)
        d_minus_u_db = float(snr01_d - snr01_u) if snr01_d is not None else None
        n_min = min(n_vec)
        rng = np.random.default_rng(20261206)
        b_hr, b_nhr = [], []
        for _ in range(1000):
            b_idx = rng.integers(0, n_min, size=n_min)
            bu = interp_snr_at_fer_v2(snrs, [int(np.sum(np.asarray(fer_u_imp[s])[b_idx])) for s in snrs], [n_min] * len(snrs), 0.10)
            bs = interp_snr_at_fer_v2(snrs, [int(np.sum(np.asarray(fer_s_imp[s])[b_idx])) for s in snrs], [n_min] * len(snrs), 0.10)
            bc = interp_snr_at_fer_v2(snrs, [int(np.sum(np.asarray(fer_c_ctl[s])[b_idx])) for s in snrs], [n_min] * len(snrs), 0.10)
            if bu is not None and bs is not None and bc is not None:
                b_hr.append(bs - bu)
                b_nhr.append(bs - bc)
        ci_hr = [float(np.percentile(b_hr, 2.5)), float(np.percentile(b_hr, 97.5))] if b_hr else [None, None]
        ci_nhr = [float(np.percentile(b_nhr, 2.5)), float(np.percentile(b_nhr, 97.5))] if b_nhr else [None, None]
        hit = bool(n_frames_ok and clean_control_ok and (headroom_db >= thr_db) and (net_headroom_db >= thr_db))
        return {
            "readout_mode": "performance_snr_at_fer_0.1",
            "n_frames_ok": n_frames_ok,
            "clean_control_ok": clean_control_ok,
            "snr_grid_db": snrs,
            "curves": curve_table,
            "clean_u_minus_c": clean_u_minus_c,
            "snr_at_0.1": {
                "U_imp": snr01_u,
                "S_imp": snr01_s,
                "C_clean_S": snr01_c,
                "U_clean": snr01_u_ctl,
                "D_true_data": snr01_d,
            },
            "headroom_s_vs_u_db": headroom_db,
            "headroom_s_vs_u_ci95": ci_hr,
            "net_headroom_s_vs_c_db": net_headroom_db,
            "net_headroom_s_vs_c_ci95": ci_nhr,
            "diag_d_minus_u_db": d_minus_u_db,
            "threshold_db": thr_db,
            "HIT": hit,
        }

    # Floor-ratio readout on highest two SNR points (`criterion.md` v2 line 58)
    top2_indices = [len(snrs) - 2, len(snrs) - 1]
    top2_out = {}
    both_pass = True
    for idx in top2_indices:
        s = snrs[idx]
        n_s = float(n_vec[idx])
        fu_raw = mu_u_i[idx]
        fc_raw = mu_c[idx]
        fu_eff = max(float(err_u_i[idx]), 0.5) / n_s
        fs_eff = max(float(err_s_i[idx]), 0.5) / n_s
        fc_eff = max(float(err_c[idx]), 0.5) / n_s
        fd_raw = mu_d_i[idx] if mu_d_i is not None else None

        hr_ratio = fs_eff / fu_eff
        net_ratio = fs_eff / fc_eff
        _, hr_lo, hr_hi = paired_bootstrap_ci(fer_s_imp[s], fer_u_imp[s], mode="ratio")
        _, net_lo, net_hi = paired_bootstrap_ci(fer_s_imp[s], fer_c_ctl[s], mode="ratio")

        pt_pass = bool((fu_raw <= 0.10) and (fc_raw <= 0.10) and (hr_ratio >= thr_ratio) and (net_ratio >= thr_ratio))
        if not pt_pass:
            both_pass = False
        top2_out[f"{s:.1f}dB"] = {
            "N": int(n_s),
            "FER_U_raw": fu_raw,
            "FER_S_raw": mu_s_i[idx],
            "FER_C_raw": fc_raw,
            "FER_D_raw": fd_raw,
            "headroom_ratio_S_over_U": hr_ratio,
            "headroom_ratio_ci95": [hr_lo, hr_hi],
            "net_ratio_S_over_C": net_ratio,
            "net_ratio_ci95": [net_lo, net_hi],
            "point_pass": pt_pass,
        }

    return {
        "readout_mode": "floor_ratio_top2",
        "n_frames_ok": n_frames_ok,
        "clean_control_ok": clean_control_ok,
        "snr_grid_db": snrs,
        "curves": curve_table,
        "clean_u_minus_c": clean_u_minus_c,
        "snr_at_0.1": {
            "U_imp": snr01_u,
            "S_imp": snr01_s,
            "C_clean_S": snr01_c,
            "U_clean": snr01_u_ctl,
            "D_true_data": snr01_d,
        },
        "top2_points": top2_out,
        "threshold_ratio": thr_ratio,
        "HIT": bool(n_frames_ok and clean_control_ok and both_pass),
    }
