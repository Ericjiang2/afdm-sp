#!/usr/bin/env python3
"""
Round 27 Probe P3 (`runner-g`):
Ka-Band 29.55 GHz NTN Single-Circular-Polarization Spot-Beam (`Nr = 1`) Multi-User UL FDMA
Zero-Internal-Guard Near-Far (`4 x 3 PRB` Strong VSATs at `+36 dB` Adjacent to `6 PRB` Weak UE).

Strictly implements frozen `ideas/r27/g_predictions.md` §2 (`P3`, post-Sol audit):
  - Standard geometry: `fc = 29.55 GHz`, `df = 60 kHz` (`TS 38.101-5`), `N = 256` (`fs = 15.36 MHz`),
    `L_cp = 18` (`L_sym = 274`), `M_sym = 4` consecutive OFDM symbols inside a 6-symbol continuous
    stream (`slot_start = 274`); `18 PRB = 216` active subcarriers `[20..235]` with `40` outer
    carrier guard subcarriers `[0..19, 236..255]` (`0` circular wrap!).
  - Single-pol spot-beam `Nr = 1`:
      * `4` strong VSAT users `u = 0..3` on `[20..55]`, `[56..91]`, `[92..127]`, `[128..163]`
        (`3 PRB = 36` tones each, `16-QAM R=1/2` LDPC, `+36.0 dB` per-subcarrier near-far ratio,
        3-tap NTN multipath `[0, 1, 3]`, residual post-GNSS CFO `in [-600, +600] Hz`);
      * Adjacent at `k = 163 | 164` (`0` internal guard tones!), weak handheld `UE-5` on `[164..235]`
        (`6 PRB = 72` tones, `16-QAM R=1/2` LDPC, `l=0` DMRS + `l=1..3` PT-RS, 3-tap multipath
        `[0, 2, 4]`, residual CFO `in [-400, +400] Hz`);
      * Independent `3GPP TR 38.803 Table 6.1.10.1-1 @ 29.55 GHz` UE LOs on all 5 UEs + satellite
        payload `BS_MODEL2 @ 29.55 GHz`.
  - Four arms (`U, S, C, D`) + mandatory strong-user Round-0 `FER` verification:
      * `U`: gifted ONLY strong-user TX phase trajectories `(phi_1..phi_4)` inside the strong-user
        cross-band skirt reconstruction branch (after blind strong-user decoding & channel/CFO est);
      * `S = R1_best({S1_LinearDecodeCancel, S2_SamaraValkama_InBandWiener,
        S3_LeakageOrdered_DirectWeakWiener}) + 4-round R3`;
      * `C`: turns OFF the 4 strong users (`UE-1..4` zeroed), keeping `UE-5` multipath, CFO, and
        `phi_5 + phi_sat` PN unchanged;
      * `D`: feeds true `UE-5` data symbols inside `R3` of `S*`.
"""
from __future__ import annotations

import os
for _env_k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
               "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_env_k] = "1"

import argparse
from concurrent.futures import ProcessPoolExecutor
import math
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import cat_b_testbench as tb  # noqa: E402
import r27_g_common as r27  # noqa: E402


def cmath_exp_fast(ph: float) -> complex:
    return complex(math.cos(ph), math.sin(ph))


# =====================================================================
# 1. P3 Environment & Leakage-Power Mode Ordering (`Sol` §1 `S3`)
# =====================================================================
def build_p3_env() -> Dict[str, Any]:
    N = 256
    L_cp = 18
    L_sym = N + L_cp  # 274
    M_sym = 4
    M_stream = 6  # continuous symbols `0..5`, evaluated slot is `1..4` (`slot_start = 274`)
    slot_start = L_sym
    L_slot = M_sym * L_sym  # 1096
    fs_hz = 256.0 * 60.0e3  # 15.36 MHz

    sc_outer_guard = np.concatenate([np.arange(0, 20), np.arange(236, 256)]).astype(np.int64)  # 40
    sc_strong_list = [
        np.arange(20, 56, dtype=np.int64),    # UE-1 (36 tones)
        np.arange(56, 92, dtype=np.int64),    # UE-2 (36 tones)
        np.arange(92, 128, dtype=np.int64),   # UE-3 (36 tones)
        np.arange(128, 164, dtype=np.int64),  # UE-4 (36 tones, adjacent at 163|164!)
    ]
    sc_all_strong = np.arange(20, 164, dtype=np.int64)  # 144 tones
    sc_weak = np.arange(164, 236, dtype=np.int64)       # 72 tones (6 PRB)

    # Strong-user RE layout (`36` tones: `l=0` full DMRS; `l=1..3` 3 PT-RS + 33 data -> 99 REs = 396 bits)
    ptrs_strong = np.arange(6, 36, 12, dtype=np.int64)  # 3 PT-RS
    data_strong = np.setdiff1d(np.arange(36, dtype=np.int64), ptrs_strong)  # 33 data
    codec_strong = r27.FrameLDPCCodec(n_coded_bits=(M_sym - 1) * len(data_strong) * 4, max_cb_bits=1296, seed=20260726)

    # Weak-user `UE-5` RE layout (`72` tones: `l=0` full DMRS; `l=1..3` 4 PT-RS + 68 data -> 204 REs = 816 bits)
    ptrs_weak = np.arange(8, 72, 18, dtype=np.int64)  # 4 PT-RS
    data_weak = np.setdiff1d(np.arange(72, dtype=np.int64), ptrs_weak)  # 68 data
    codec_weak = r27.FrameLDPCCodec(n_coded_bits=(M_sym - 1) * len(data_weak) * 4, max_cb_bits=1296, seed=20260726)

    pn_ue = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name="TABLE_61101_1", fc_ghz=29.55, n_fft_pn=65536)
    pn_sat = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name="BS_MODEL2", fc_ghz=29.55, n_fft_pn=65536)

    # Full-bandwidth (`N = 256`, zero truncation!) matched DCT-Wiener basis per OFDM symbol for `S2` and `S3`
    B_sym64, prec_sym64 = r27.build_matched_dct_wiener_basis(N, N, pn_ue, prior_scale=1.0)
    B_weak16, prec_weak16 = r27.build_matched_dct_wiener_basis(N, 24, pn_ue, prior_scale=1.0)

    # Precompute expected cross-band leakage energy weight `w_leak[u, k]` of user `u in 0..3`, DCT mode `k in 0..N-1`
    # onto `sc_weak = [164..235]` under prior variance `1 / prec_sym64[k]` (`Sol` §1 leakage-power ordering!):
    F_B = np.fft.fft(B_sym64, axis=0) / math.sqrt(float(N))  # (N, N)
    leak_weights = np.zeros((4, N), dtype=np.float64)
    prior_var64 = 1.0 / np.maximum(prec_sym64, 1e-6)
    prior_var64[0] = 0.0  # mode 0 (constant phase) stays strictly in-band (`zero` cross-band ICI!)
    for u_i, sc_u in enumerate(sc_strong_list):
        diff_idx = (sc_weak[:, None] - sc_u[None, :]) % N  # (72, 36)
        coup_k = np.sum(np.abs(F_B[diff_idx, :]) ** 2, axis=(0, 1))  # (N,)
        leak_weights[u_i, :] = prior_var64 * coup_k

    flat_order = np.argsort(-leak_weights.ravel())  # descending by weak-band leakage covariance contribution!
    ordered_uk = [(int(idx // N), int(idx % N)) for idx in flat_order if leak_weights.ravel()[idx] > 0.0]

    rng_p = np.random.default_rng(20270303)
    qpsk_pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128) / math.sqrt(2.0)
    x_dmrs_strong = [qpsk_pts[rng_p.integers(0, 4, size=36)] for _ in range(4)]
    x_ptrs_strong = [qpsk_pts[rng_p.integers(0, 4, size=(M_sym, len(ptrs_strong)))] for _ in range(4)]
    x_dmrs_weak = qpsk_pts[rng_p.integers(0, 4, size=72)]
    x_ptrs_weak = qpsk_pts[rng_p.integers(0, 4, size=(M_sym, len(ptrs_weak)))]

    return dict(
        N=N,
        L_cp=L_cp,
        L_sym=L_sym,
        M_sym=M_sym,
        M_stream=M_stream,
        slot_start=slot_start,
        L_slot=L_slot,
        fs_hz=fs_hz,
        near_far_db=36.0,
        sc_outer_guard=sc_outer_guard,
        sc_strong_list=sc_strong_list,
        sc_all_strong=sc_all_strong,
        sc_weak=sc_weak,
        ptrs_strong=ptrs_strong,
        data_strong=data_strong,
        codec_strong=codec_strong,
        ptrs_weak=ptrs_weak,
        data_weak=data_weak,
        codec_weak=codec_weak,
        pn_ue=pn_ue,
        pn_sat=pn_sat,
        B_sym64=B_sym64,
        prec_sym64=prec_sym64,
        B_weak16=B_weak16,
        prec_weak16=prec_weak16,
        ordered_uk=ordered_uk,
        x_dmrs_strong=x_dmrs_strong,
        x_ptrs_strong=x_ptrs_strong,
        x_dmrs_weak=x_dmrs_weak,
        x_ptrs_weak=x_ptrs_weak,
    )


# =====================================================================
# 2. Forward Ka-NTN Multi-User UL Signal Synthesis (`Nr = 1`)
# =====================================================================
def _conv_1d_siso(s_1d: np.ndarray, delays: Sequence[int], gains: np.ndarray) -> np.ndarray:
    out = np.zeros_like(s_1d)
    for q, d in enumerate(delays):
        if d == 0:
            out += gains[q] * s_1d
        else:
            out[d:] += gains[q] * s_1d[:-d]
    return out


def generate_p3_frame(env: Dict[str, Any], snr_weak_db: float, frame_seed: int) -> Dict[str, Any]:
    rng = np.random.default_rng(frame_seed)
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    M_stream = env["M_stream"]
    slot_start = env["slot_start"]
    L_slot = env["L_slot"]
    fs_hz = env["fs_hz"]
    L_tot = M_stream * L_sym
    t_tot = np.arange(L_tot, dtype=np.float64)

    amp_s = 10.0 ** (float(env["near_far_db"]) / 20.0)
    strong_infos = []
    y_strong_tot = np.zeros(L_tot, dtype=np.complex128)
    phi_strong_list = []

    pdp_s = np.array([0.62, 0.25, 0.13], dtype=np.float64)
    delays_s = [0, 1, 3]
    for u_i in range(4):
        info_u, coded_u = env["codec_strong"].encode_frame(rng)
        strong_infos.append(info_u)
        x_dat_u = tb.qam_map(coded_u, mod_order=16).reshape(M_sym - 1, len(env["data_strong"]))
        sc_u = env["sc_strong_list"][u_i]

        X_u = np.zeros((M_stream, N), dtype=np.complex128)
        for m_bg in (0, 5):
            X_u[m_bg, sc_u] = amp_s * tb.qam_map(rng.integers(0, 2, size=36 * 4, dtype=np.int64), mod_order=16)
        X_u[1, sc_u] = amp_s * env["x_dmrs_strong"][u_i]
        for m_rel in range(1, M_sym):
            X_u[1 + m_rel, sc_u[env["ptrs_strong"]]] = amp_s * env["x_ptrs_strong"][u_i][m_rel]
            X_u[1 + m_rel, sc_u[env["data_strong"]]] = amp_s * x_dat_u[m_rel - 1]

        s_u = np.concatenate([
            tb.add_cpp_prefix(np.fft.ifft(X_u[m]) * math.sqrt(N), L_cp, c1=0.0)
            for m in range(M_stream)
        ])
        cfo_u = float(rng.uniform(-600.0, 600.0))
        phi_u = r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True)
        # Note: store `phi_u` WITHOUT `cfo_u` (receiver estimates `cfo_u` blindly in both `U` and `S`!)
        phi_strong_list.append(phi_u[slot_start - 10: slot_start + L_slot].copy())
        gains_u = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) * np.sqrt(pdp_s / 2.0)
        rot_u = np.exp(1j * (2.0 * math.pi * cfo_u * t_tot / fs_hz + phi_u))
        y_strong_tot += _conv_1d_siso(s_u * rot_u, delays_s, gains_u)

    # Weak target user `UE-5`
    info_w, coded_w = env["codec_weak"].encode_frame(rng)
    x_dat_w = tb.qam_map(coded_w, mod_order=16).reshape(M_sym - 1, len(env["data_weak"]))
    sc_w = env["sc_weak"]
    X_w = np.zeros((M_stream, N), dtype=np.complex128)
    for m_bg in (0, 5):
        X_w[m_bg, sc_w] = tb.qam_map(rng.integers(0, 2, size=72 * 4, dtype=np.int64), mod_order=16)
    X_w[1, sc_w] = env["x_dmrs_weak"]
    for m_rel in range(1, M_sym):
        X_w[1 + m_rel, sc_w[env["ptrs_weak"]]] = env["x_ptrs_weak"][m_rel]
        X_w[1 + m_rel, sc_w[env["data_weak"]]] = x_dat_w[m_rel - 1]
    s_w = np.concatenate([
        tb.add_cpp_prefix(np.fft.ifft(X_w[m]) * math.sqrt(N), L_cp, c1=0.0)
        for m in range(M_stream)
    ])
    cfo_w = float(rng.uniform(-400.0, 400.0))
    phi_w = r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True)
    phi_sat = r27.sample_pn_trajectory(rng, env["pn_sat"], L_tot, enabled=False)
    pdp_w = np.array([0.55, 0.30, 0.15], dtype=np.float64)
    gains_w = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) * np.sqrt(pdp_w / 2.0)
    rot_w = np.exp(1j * (2.0 * math.pi * cfo_w * t_tot / fs_hz + phi_w))
    y_weak_tot = _conv_1d_siso(s_w * rot_w, [0, 2, 4], gains_w)

    rx_sat_rot = np.exp(1j * phi_sat[slot_start: slot_start + L_slot])
    sigma_w2 = 10.0 ** (-float(snr_weak_db) / 10.0)
    noise = (rng.standard_normal(L_slot) + 1j * rng.standard_normal(L_slot)) * math.sqrt(sigma_w2 / 2.0)

    y_imp = rx_sat_rot * (y_strong_tot[slot_start: slot_start + L_slot] + y_weak_tot[slot_start: slot_start + L_slot]) + noise
    y_clean = rx_sat_rot * y_weak_tot[slot_start: slot_start + L_slot] + noise

    return dict(
        strong_infos=strong_infos,
        info_weak=info_w,
        x_data_weak_true=x_dat_w,
        phi_strong_ext=phi_strong_list,  # pre_ext = 10 samples before `slot_start`
        y_imp=y_imp,
        y_clean=y_clean,
    )


# =====================================================================
# 3. Blind Strong-User Decoding & Cross-Band PN Skirt Cancellation (`U`, `S1..S3`)
# =====================================================================
def _strong_users_present(y_slot: np.ndarray, env: Dict[str, Any]) -> bool:
    N = env["N"]
    L_cp = env["L_cp"]
    Y0 = np.fft.fft(y_slot[L_cp: L_cp + N]) / math.sqrt(N)
    p_s = float(np.mean(np.abs(Y0[env["sc_all_strong"]]) ** 2))
    p_g = max(float(np.mean(np.abs(Y0[env["sc_outer_guard"]]) ** 2)), 1e-12)
    return bool(p_s >= 20.0 * p_g)


def _decode_strong_users_round0(y_slot: np.ndarray, env: Dict[str, Any], strong_infos: List[np.ndarray]) -> Dict[str, Any]:
    """
    Blindly estimates each strong VSAT user `u = 0..3`'s channel, per-symbol phase rotation (CFO + CPE),
    and `16-QAM R=1/2` LDPC codeword on `[20..163]`.
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    Y_fd = np.array([
        np.fft.fft(y_slot[m * L_sym + L_cp: (m + 1) * L_sym]) / math.sqrt(N)
        for m in range(M_sym)
    ])  # (4, 256)

    L_tap_s = 6
    d_g = np.arange(L_tap_s, dtype=np.float64)[None, :]
    p_idx = env["ptrs_strong"]
    d_idx = env["data_strong"]

    X_hat_strong = []     # list of 4 `(M_sym, 36)` unit-power reconstructed constellations
    H_hat_strong = []     # list of 4 `(36,)` complex channel frequency responses (includes `amp_s`!)
    theta_sym_strong = [] # list of 4 `(M_sym,)` per-symbol phase offsets (`theta[0] = 0`)
    strong_fers = []

    for u_i in range(4):
        sc_u = env["sc_strong_list"][u_i]
        P_u = np.exp(-1j * 2.0 * np.pi * sc_u[:, None] * d_g / float(N))
        Gu = P_u.conj().T @ P_u + 1e-4 * np.eye(L_tap_s, dtype=np.complex128)
        H_ls = Y_fd[0, sc_u] / env["x_dmrs_strong"][u_i]
        coef = np.linalg.solve(Gu, P_u.conj().T @ H_ls)
        H_u = P_u @ coef  # (36,), includes `amp_s`
        hn2 = np.maximum(np.abs(H_u) ** 2, 1e-8)

        th_u = np.zeros(M_sym, dtype=np.float64)
        llrs_u = []
        # Estimate noise+ICI variance on `u_i` from DMRS fit residual
        ici_v = max(float(np.mean(np.abs(Y_fd[0, sc_u] - H_u * env["x_dmrs_strong"][u_i]) ** 2)), 1e-4)
        for m in range(1, M_sym):
            ref_p = H_u[p_idx] * env["x_ptrs_strong"][u_i][m]
            th_u[m] = float(np.angle(np.sum(np.conj(ref_p) * Y_fd[m, sc_u[p_idx]])))
            ym_d = Y_fd[m, sc_u[d_idx]] * cmath_exp_fast(-th_u[m])
            mu_d = (np.conj(H_u[d_idx]) * ym_d) / hn2[d_idx]
            llrs_u.append(tb.qam_demap_llr(mu_d, ici_v / hn2[d_idx], mod_order=16))

        dec_u = env["codec_strong"].decode_frame(np.concatenate(llrs_u), info_true=strong_infos[u_i], maxiter=30)
        strong_fers.append(float(dec_u["frame_err"]))
        if dec_u["decode_ok"]:
            # Syndrome `H c == 0` verified blindly -> exact hard re-encode of `info_hat`!
            cb_list = []
            inf_blocks = dec_u["info_hat"].reshape(env["codec_strong"].n_cb, env["codec_strong"].cb_k_bits)
            for b_i in range(env["codec_strong"].n_cb):
                c_b, _ = env["codec_strong"].rm.encode_tx(inf_blocks[b_i], env["codec_strong"].cb_tx_bits)
                cb_list.append(c_b)
            m_soft = tb.qam_map(np.concatenate(cb_list), mod_order=16)
        else:
            m_soft, _ = tb.qam_soft_moments(dec_u["app_llr"], mod_order=16)
        # Re-refine `H_u` and `th_u` across all 4 symbols using decoded symbols!
        X_u_grid = np.zeros((M_sym, 36), dtype=np.complex128)
        X_u_grid[0] = env["x_dmrs_strong"][u_i]
        for m in range(1, M_sym):
            X_u_grid[m, p_idx] = env["x_ptrs_strong"][u_i][m]
            X_u_grid[m, d_idx] = m_soft.reshape(M_sym - 1, len(d_idx))[m - 1]
            th_u[m] = float(np.angle(np.sum(np.conj(H_u * X_u_grid[m]) * Y_fd[m, sc_u])))

        num_h = np.sum(np.conj(X_u_grid) * (Y_fd[:, sc_u] * np.exp(-1j * th_u)[:, None]), axis=0)
        den_h = np.sum(np.abs(X_u_grid) ** 2, axis=0) + 1e-4
        H_u = P_u @ np.linalg.solve(Gu, P_u.conj().T @ (num_h / den_h))

        X_hat_strong.append(X_u_grid)
        H_hat_strong.append(H_u)
        theta_sym_strong.append(th_u)

    # Joint 4-user 6-tap CIR refinement in frequency across `[20..163]` + outer guard `[0..19, 236..255]`!
    # Also compute clean per-symbol body waveforms `b_u_sym[u, m, n]` (`4, 4, 256`) for `S1/S2/S3/U`:
    b_u_sym = np.zeros((4, M_sym, N), dtype=np.complex128)
    for u_i in range(4):
        sc_u = env["sc_strong_list"][u_i]
        for m in range(M_sym):
            S_f = np.zeros(N, dtype=np.complex128)
            S_f[sc_u] = H_hat_strong[u_i] * X_hat_strong[u_i][m] * cmath_exp_fast(float(theta_sym_strong[u_i][m]))
            # Apply smooth intra-symbol linear phase interpolation of CFO `slope_u`!
            if M_sym > 1:
                # Unwrap symbol-to-symbol phase slope `d_theta / L_sym`
                d_th = np.unwrap(theta_sym_strong[u_i])
                slope = float(np.polyfit(np.arange(M_sym) * L_sym, d_th, 1)[0])
            else:
                slope = 0.0
            n_centered = np.arange(N, dtype=np.float64) - 0.5 * float(N)
            b_u_sym[u_i, m] = (np.fft.ifft(S_f) * math.sqrt(N)) * np.exp(1j * slope * n_centered)

    return dict(
        b_u_sym=b_u_sym,
        X_hat_strong=X_hat_strong,
        theta_sym_strong=theta_sym_strong,
        strong_fer_mean=float(np.mean(strong_fers)),
    )


def _cancel_strong_gifted_U(
    y_slot: np.ndarray,
    dec_s: Dict[str, Any],
    phi_strong_ext: List[np.ndarray],
    env: Dict[str, Any],
) -> np.ndarray:
    """
    `U`: Gifted ONLY `phi_strong_ext[0..3]` (`zero-mean/anchored TX PN`).
    Estimates each strong user's 4-tap CIR + CFO blindly on `[0..163, 236..255]` (`excluding sc_weak = [164..235]`
    so `UE-5` signal is NEVER absorbed!) and subtracts the exact physical strong-user waveform!
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    L_slot = env["L_slot"]
    pre_ext = 10
    L_tap_u = 5
    sc_fit = np.concatenate([env["sc_outer_guard"], env["sc_all_strong"]])  # excludes `sc_weak`!

    # Reconstruct continuous un-multipathed strong-user stream on `[slot_start - pre_ext : slot_start + L_slot]`
    # Note: on `[m*L_sym + L_cp : (m+1)*L_sym]` (`m = 0..3`), `s_u` has zero symbol-boundary ambiguity!
    y_out = y_slot.copy()
    # Fit 4x5 = 20 complex taps across the 4 symbol bodies `m = 0..3` (`4 * 256 = 1024` IBI-free samples!)
    X_cols_fd = []
    for u_i in range(4):
        sc_u = env["sc_strong_list"][u_i]
        phi_u_ext = phi_strong_ext[u_i]
        # Estimate pure CFO slope `slope_u` AFTER de-spinning `y_slot` by `phi_u_ext` (avoiding double-counting PN drift!)
        Y0_d = np.fft.fft(y_slot[L_cp: L_cp + N] * np.exp(-1j * phi_u_ext[pre_ext + L_cp: pre_ext + L_cp + N])) / math.sqrt(N)
        H0_d = Y0_d[sc_u] / dec_s["X_hat_strong"][u_i][0]
        ths_cfo = []
        for m in range(M_sym):
            i0_m = m * L_sym + L_cp
            Ym_d = np.fft.fft(y_slot[i0_m: i0_m + N] * np.exp(-1j * phi_u_ext[pre_ext + i0_m: pre_ext + i0_m + N])) / math.sqrt(N)
            ths_cfo.append(float(np.angle(np.sum(np.conj(H0_d * dec_s["X_hat_strong"][u_i][m]) * Ym_d[sc_u]))))
        d_th = np.unwrap(ths_cfo)
        slope_u = float(np.polyfit(np.arange(M_sym) * L_sym, d_th, 1)[0])
        # Build continuous 4-symbol stream with CP inside `[0..L_slot]`
        s_u_ext = np.zeros(L_slot + pre_ext, dtype=np.complex128)
        for m in range(M_sym):
            Xf = np.zeros(N, dtype=np.complex128)
            Xf[sc_u] = dec_s["X_hat_strong"][u_i][m]
            blk = tb.add_cpp_prefix(np.fft.ifft(Xf) * math.sqrt(N), L_cp, c1=0.0)
            b0 = pre_ext + m * L_sym
            t_loc = np.arange(L_sym, dtype=np.float64) + m * L_sym
            s_u_ext[b0: b0 + L_sym] = blk * np.exp(1j * slope_u * t_loc)
        xm_u = s_u_ext * np.exp(1j * phi_u_ext)
        # For `m = 0..3`, extract FFT on `sc_fit` (`m=0` skips first 4 samples? No, `m=0` has `L_cp = 18 > 5`, so `[L_cp : L_sym]` is 100% inside `m=0`'s CP+body!! ZERO boundary glitch even at `m=0`!)
        for d in range(L_tap_u):
            col_fd_m = []
            for m in range(M_sym):
                i0 = pre_ext + m * L_sym + L_cp - d
                seg = xm_u[i0: i0 + N]
                col_fd_m.append(np.fft.fft(seg) / math.sqrt(N))
            X_cols_fd.append(np.stack(col_fd_m, axis=0))  # (M_sym, N)

    X_stack = np.stack(X_cols_fd, axis=-1)  # (M_sym, N, 20)
    Y_sym_fd = np.array([
        np.fft.fft(y_slot[m * L_sym + L_cp: (m + 1) * L_sym]) / math.sqrt(N)
        for m in range(M_sym)
    ])  # (M_sym, N)

    A_fit = X_stack[:, sc_fit, :].reshape(-1, 4 * L_tap_u)
    b_fit = Y_sym_fd[:, sc_fit].reshape(-1)
    G_fit = A_fit.conj().T @ A_fit + 1e-7 * np.eye(4 * L_tap_u, dtype=np.complex128)
    h_vec = np.linalg.solve(G_fit, A_fit.conj().T @ b_fit)  # (20,)

    Y_pred_fd = X_stack @ h_vec  # (M_sym, N)
    for m in range(M_sym):
        i0 = m * L_sym + L_cp
        y_out[i0: i0 + N] -= np.fft.ifft(Y_pred_fd[m]) * math.sqrt(N)
    return y_out


def _run_p3_weak_receiver(
    y_slot_base: np.ndarray,
    dec_s: Optional[Dict[str, Any]],
    arm_id: str,
    hyper: Dict[str, Any],
    info_weak: np.ndarray,
    env: Dict[str, Any],
    true_weak_for_diag: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    sc_w = env["sc_weak"]
    sc_g = env["sc_outer_guard"]
    sc_s = env["sc_all_strong"]
    p_w = env["ptrs_weak"]
    d_w = env["data_weak"]
    B_64 = env["B_sym64"]
    prec_64 = env["prec_sym64"]
    B_w16 = env["B_weak16"]
    prec_w16 = env["prec_weak16"]

    # Subtract Round-0 linear+CFO+multipath strong-user waveform using the EXACT SAME 20-tap solver as `U` (with `phi = 0`!):
    if dec_s is not None and arm_id in ("S1_LinearDecodeCancel", "S2_SamaraValkama_InBandWiener", "S3_LeakageOrdered_DirectWeakWiener"):
        zero_phis = [np.zeros(env["L_slot"] + 10, dtype=np.float64) for _ in range(4)]
        y_lin_sub = _cancel_strong_gifted_U(y_slot_base, dec_s, zero_phis, env)
    else:
        y_lin_sub = y_slot_base.copy()

    # If `S2_SamaraValkama_InBandWiener`: estimate each strong user's sub-symbol phase `alpha_u` from
    # in-band + outer-guard ICI (`[0..163, 236..255]`, without touching `sc_weak`) under true MAP noise floor!
    if dec_s is not None and arm_id == "S2_SamaraValkama_InBandWiener":
        k_sv = int(hyper.get("k_sv", 96))
        sv_reg = float(hyper.get("sv_reg", 0.05))
        sc_in = np.concatenate([sc_g, sc_s])
        for m in range(M_sym):
            i0 = m * L_sym + L_cp
            R_fd = np.fft.fft(y_lin_sub[i0: i0 + N]) / math.sqrt(N)
            cols_fd = []
            reg_list = []
            for u_i in range(4):
                J_td = 1j * dec_s["b_u_sym"][u_i, m][:, None] * B_64[:, 1:k_sv]
                cols_fd.append(np.fft.fft(J_td, axis=0) / math.sqrt(N))
                reg_list.append(prec_64[1:k_sv])
            G_full = np.hstack(cols_fd)
            G_fit = G_full[sc_in, :]
            Gr = np.vstack([G_fit.real, G_fit.imag])
            yr = np.concatenate([R_fd[sc_in].real, R_fd[sc_in].imag])
            reg_d = sv_reg * np.concatenate(reg_list)
            alpha = np.linalg.solve(Gr.T @ Gr + np.diag(reg_d), Gr.T @ yr)
            skirt_fd = G_full @ alpha
            y_lin_sub[i0: i0 + N] -= np.fft.ifft(skirt_fd) * math.sqrt(N)

    # Precompute `Sol` §1 leakage-ordered dictionary for `S3_LeakageOrdered_DirectWeakWiener`:
    # Top `M_modes` `(u, k)` pairs sorted by expected leakage covariance onto `sc_weak`!
    s3_modes: List[Tuple[int, int]] = []
    if dec_s is not None and arm_id == "S3_LeakageOrdered_DirectWeakWiener":
        m_modes = int(hyper.get("m_modes", 96))
        s3_modes = env["ordered_uk"][:m_modes]

    def _apply_s3_direct_weak_wiener(
        y_in_td: np.ndarray,
        X_weak_soft: Optional[np.ndarray],
        H_w_cur: Optional[np.ndarray],
        phi_w_cur: Optional[np.ndarray],
        rem_weak_var: float = 1.0,
    ) -> np.ndarray:
        if not s3_modes or dec_s is None:
            return y_in_td
        noise_reg = float(hyper.get("s3_reg", 0.05))  # nominal thermal noise variance per real dim on `sc_g ∪ sc_s`
        y_res_out = y_in_td.copy()
        has_w = (X_weak_soft is not None) and (H_w_cur is not None) and (phi_w_cur is not None)
        sc_fit = np.concatenate([sc_g, sc_s, sc_w])
        # Exact heteroscedastic inverse-variance GLS weights: `1 / noise_reg` on `sc_g ∪ sc_s`, `1 / (noise_reg + 0.5*rem_weak_var)` on `sc_w`!
        w_weak_rel = noise_reg / (noise_reg + 0.5 * (rem_weak_var if has_w else 1.0))
        w_fit = np.concatenate([
            np.ones(len(sc_g)),
            np.ones(len(sc_s)),
            w_weak_rel * np.ones(len(sc_w)),
        ])
        sw_fit = np.sqrt(w_fit)

        u_arr = np.array([uk[0] for uk in s3_modes], dtype=np.int64)
        k_arr = np.array([uk[1] for uk in s3_modes], dtype=np.int64)
        reg_base = prec_64[k_arr]

        for m in range(M_sym):
            i0 = m * L_sym + L_cp
            R_fd = np.fft.fft(y_in_td[i0: i0 + N]) / math.sqrt(N)
            R_target = R_fd.copy()
            if has_w:
                Sw_f = np.zeros(N, dtype=np.complex128)
                Sw_f[sc_w] = H_w_cur * X_weak_soft[m]
                sw_td = (np.fft.ifft(Sw_f) * math.sqrt(N)) * np.exp(1j * phi_w_cur[m])
                R_target -= np.fft.fft(sw_td) / math.sqrt(N)

            J_td = 1j * dec_s["b_u_sym"][u_arr, m].T * B_64[:, k_arr]
            G_full = np.fft.fft(J_td, axis=0) / math.sqrt(N)
            Gw = G_full[sc_fit, :] * sw_fit[:, None]
            yw = R_target[sc_fit] * sw_fit
            Gr = np.vstack([Gw.real, Gw.imag])
            yr = np.concatenate([yw.real, yw.imag])
            lhs = Gr.T @ Gr + np.diag(noise_reg * reg_base)
            alpha = np.linalg.solve(lhs, Gr.T @ yr)
            y_res_out[i0: i0 + N] -= np.fft.ifft(G_full @ alpha) * math.sqrt(N)
        return y_res_out

    y_work = _apply_s3_direct_weak_wiener(y_lin_sub, None, None, None)

    L_win_w = 8
    dw_g = np.arange(L_win_w, dtype=np.float64)[None, :]
    Psi_w = np.exp(-1j * 2.0 * np.pi * sc_w[:, None] * dw_g / float(N)) / math.sqrt(float(L_win_w))

    def _extract_weak_sym_fd(y_td: np.ndarray) -> Tuple[np.ndarray, float]:
        Yf = np.array([
            np.fft.fft(y_td[m * L_sym + L_cp: (m + 1) * L_sym]) / math.sqrt(N)
            for m in range(M_sym)
        ])
        sig2_est = max(float(np.mean(np.abs(Yf[:, sc_g]) ** 2)), 1e-5)
        return Yf, sig2_est

    Yf_cur, sig2_w = _extract_weak_sym_fd(y_work)
    Hw_ls = Yf_cur[0, sc_w] * np.conj(env["x_dmrs_weak"])
    gram_w0 = Psi_w.conj().T @ Psi_w + sig2_w * float(L_win_w) * np.eye(L_win_w, dtype=np.complex128)
    H_w = Psi_w @ np.linalg.solve(gram_w0, Psi_w.conj().T @ Hw_ls)

    phi_w_sym = np.zeros((M_sym, N), dtype=np.float64)
    for m in range(1, M_sym):
        ref_p = H_w[p_w] * env["x_ptrs_weak"][m]
        phi_w_sym[m, :] = float(np.angle(np.sum(np.conj(ref_p) * Yf_cur[m, sc_w[p_w]])))

    x_soft_w = np.zeros((M_sym - 1, len(d_w)), dtype=np.complex128)
    dec_w = None
    n_r3 = 4

    for r3_it in range(n_r3 + 1):
        llrs_w = []
        # Estimate actual residual noise+interference variance inside `sc_w` from DMRS + PT-RS residuals!
        res_dmrs = Yf_cur[0, sc_w] - H_w * env["x_dmrs_weak"]
        nv_est = max(0.5 * sig2_w + 0.5 * float(np.mean(np.abs(res_dmrs) ** 2)), 1e-5)
        hn2_w = np.maximum(np.abs(H_w) ** 2, 1e-8)

        for m in range(1, M_sym):
            seg_m = y_work[m * L_sym + L_cp: (m + 1) * L_sym] * np.exp(-1j * phi_w_sym[m])
            Ym_w = (np.fft.fft(seg_m) / math.sqrt(N))[sc_w]
            mu_m = (np.conj(H_w[d_w]) * Ym_w[d_w]) / hn2_w[d_w]
            llrs_w.append(tb.qam_demap_llr(mu_m, nv_est / hn2_w[d_w], mod_order=16))

        dec_w = env["codec_weak"].decode_frame(np.concatenate(llrs_w), info_true=info_weak, maxiter=35)
        if (dec_w["decode_ok"] and true_weak_for_diag is None and r3_it >= 1) or r3_it == n_r3:
            break

        if true_weak_for_diag is not None:
            x_soft_w = true_weak_for_diag.copy()
            rem_v_w = 1e-4
        else:
            m_sw, v_sw = tb.qam_soft_moments(dec_w["app_llr"], mod_order=16)
            x_soft_w = m_sw.reshape(M_sym - 1, len(d_w))
            rem_v_w = float(np.mean(v_sw))

        X_w_slot = np.zeros((M_sym, len(sc_w)), dtype=np.complex128)
        X_w_slot[0] = env["x_dmrs_weak"]
        for m in range(1, M_sym):
            X_w_slot[m, p_w] = env["x_ptrs_weak"][m]
            X_w_slot[m, d_w] = x_soft_w[m - 1]

        if arm_id == "S3_LeakageOrdered_DirectWeakWiener" and dec_s is not None:
            y_work = _apply_s3_direct_weak_wiener(y_lin_sub, X_w_slot, H_w, phi_w_sym, rem_weak_var=rem_v_w)
            Yf_cur, sig2_w = _extract_weak_sym_fd(y_work)

        # Sub-symbol `DCT-Wiener` phase update for `UE-5`!
        for m in range(M_sym):
            Sw_f = np.zeros(N, dtype=np.complex128)
            Sw_f[sc_w] = H_w * X_w_slot[m]
            sw_ref = np.fft.ifft(Sw_f) * math.sqrt(N)
            seg_obs = y_work[m * L_sym + L_cp: (m + 1) * L_sym] * np.exp(-1j * phi_w_sym[m])
            rw = seg_obs - sw_ref
            ww = np.abs(sw_ref) ** 2
            lhs_w = (B_w16.T * ww[None, :]) @ B_w16 + sig2_w * np.diag(prec_w16)
            dphi_w = np.clip(B_w16 @ np.linalg.solve(lhs_w, B_w16.T @ np.imag(np.conj(sw_ref) * rw)), -0.35, 0.35)
            phi_w_sym[m] += 0.7 * dphi_w

        # Re-estimate `H_w` across all 4 de-spun symbols
        num_w = np.zeros(len(sc_w), dtype=np.complex128)
        den_w = np.zeros(len(sc_w), dtype=np.float64) + sig2_w
        for m in range(M_sym):
            seg_d = y_work[m * L_sym + L_cp: (m + 1) * L_sym] * np.exp(-1j * phi_w_sym[m])
            Ym_d = (np.fft.fft(seg_d) / math.sqrt(N))[sc_w]
            num_w += Ym_d * np.conj(X_w_slot[m])
            den_w += np.abs(X_w_slot[m]) ** 2
        gram_wr = Psi_w.conj().T @ Psi_w + (sig2_w / max(float(np.mean(den_w)), 1e-3)) * float(L_win_w) * np.eye(L_win_w)
        H_w = Psi_w @ np.linalg.solve(gram_wr, Psi_w.conj().T @ (num_w / den_w))

    ber_w = float(np.mean(dec_w["info_hat"] != info_weak))
    return dict(
        frame_err=float(dec_w["frame_err"]),
        ber=ber_w,
        strong_fer_r0=0.0 if dec_s is None else float(dec_s["strong_fer_mean"]),
    )


def run_p3_arm(
    arm_id: str,
    hyper: Dict[str, Any],
    frame: Dict[str, Any],
    env: Dict[str, Any],
    use_clean: bool = False,
    diag_true_weak: bool = False,
    gifted_U: bool = False,
) -> Dict[str, float]:
    y_slot = frame["y_clean"] if use_clean else frame["y_imp"]
    has_s = _strong_users_present(y_slot, env)
    dec_s = _decode_strong_users_round0(y_slot, env, frame["strong_infos"]) if has_s else None

    if gifted_U:
        y_u = _cancel_strong_gifted_U(y_slot, dec_s, frame["phi_strong_ext"], env) if dec_s is not None else y_slot
        return _run_p3_weak_receiver(y_u, None, "S1_LinearDecodeCancel", hyper, frame["info_weak"], env, None)

    td_w = frame["x_data_weak_true"] if diag_true_weak else None
    return _run_p3_weak_receiver(y_slot, dec_s, arm_id, hyper, frame["info_weak"], env, td_w)


# =====================================================================
# 4. Parallel Execution & Criterion Verdict
# =====================================================================
_WORKER_ENV: Optional[Dict[str, Any]] = None


def _init_worker() -> None:
    global _WORKER_ENV
    _WORKER_ENV = build_p3_env()


def _tune_task(args: Tuple[int, float, List[Tuple[str, Dict[str, Any]]]]) -> List[float]:
    f_seed, snr_db, cand_list = args
    assert _WORKER_ENV is not None
    fr = generate_p3_frame(_WORKER_ENV, snr_weak_db=snr_db, frame_seed=f_seed)
    out = []
    for (aid, hyp) in cand_list:
        r = run_p3_arm(aid, hyp, fr, _WORKER_ENV, use_clean=False)
        out.append(r["frame_err"] + 0.05 * r["ber"])
    return out


def _eval_task(args: Tuple[int, float, str, Dict[str, Any]]) -> Dict[str, float]:
    f_seed, snr_db, best_arm, best_hyp = args
    assert _WORKER_ENV is not None
    fr = generate_p3_frame(_WORKER_ENV, snr_weak_db=snr_db, frame_seed=f_seed)
    r_U = run_p3_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False, gifted_U=True)
    r_S = run_p3_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False)
    r_C = run_p3_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=True)
    r_U_cln = run_p3_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=True, gifted_U=True)
    r_D = run_p3_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False, diag_true_weak=True)
    return dict(
        U_imp=r_U["frame_err"],
        S_imp=r_S["frame_err"],
        C_clean_S=r_C["frame_err"],
        U_clean=r_U_cln["frame_err"],
        D_true_data=r_D["frame_err"],
        strong_fer_r0=r_S["strong_fer_r0"],
    )


def execute_p3_suite(snr_grid: Sequence[float], n_tune: int, n_eval: int, workers: int, seed_base: int) -> Dict[str, Any]:
    t0 = time.time()
    cand_list: List[Tuple[str, Dict[str, Any]]] = [
        ("S1_LinearDecodeCancel", {}),
        ("S2_SamaraValkama_InBandWiener", {"k_sv": 96, "sv_reg": 0.1}),
        ("S2_SamaraValkama_InBandWiener", {"k_sv": 192, "sv_reg": 0.3}),
        ("S3_LeakageOrdered_DirectWeakWiener", {"m_modes": 64, "s3_reg": 0.05}),
        ("S3_LeakageOrdered_DirectWeakWiener", {"m_modes": 128, "s3_reg": 0.15}),
        ("S3_LeakageOrdered_DirectWeakWiener", {"m_modes": 256, "s3_reg": 0.30}),
        ("S3_LeakageOrdered_DirectWeakWiener", {"m_modes": 384, "s3_reg": 0.60}),
    ]
    tune_snrs = [14.0, 18.0]

    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as ex:
        tune_jobs = [
            (seed_base + 1000 * s_i + f_i, snr, cand_list)
            for s_i, snr in enumerate(tune_snrs)
            for f_i in range(n_tune)
        ]
        tune_mat = np.array(list(ex.map(_tune_task, tune_jobs)), dtype=np.float64)
        mean_tune = np.mean(tune_mat, axis=0)
        best_idx = int(np.argmin(mean_tune))
        best_arm, best_hyp = cand_list[best_idx]

        arms = ("U_imp", "S_imp", "C_clean_S", "U_clean", "D_true_data")
        err_mats = {a: np.zeros((len(snr_grid), n_eval), dtype=np.float64) for a in arms}
        strong_fer_mat = np.zeros((len(snr_grid), n_eval), dtype=np.float64)
        for s_i, snr in enumerate(snr_grid):
            eval_jobs = [
                (seed_base + 100000 + s_i * 10000 + f_i, float(snr), best_arm, best_hyp)
                for f_i in range(n_eval)
            ]
            for f_i, r_d in enumerate(ex.map(_eval_task, eval_jobs)):
                for a in arms:
                    err_mats[a][s_i, f_i] = r_d[a]
                strong_fer_mat[s_i, f_i] = r_d["strong_fer_r0"]

    verdict = r27.evaluate_r27_criterion_v2(snr_grid=snr_grid, err_matrix_by_arm=err_mats)
    verdict["strong_user_fer_r0_by_snr"] = [float(np.mean(strong_fer_mat[i])) for i in range(len(snr_grid))]
    return dict(
        elapsed_sec=round(time.time() - t0, 2),
        r1_selected_arm=best_arm,
        r1_selected_hyper=best_hyp,
        r1_tune_scores={
            f"{i}:{aid}:{hyp}": round(float(mean_tune[i]), 4)
            for i, (aid, hyp) in enumerate(cand_list)
        },
        verdict=verdict,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--n-eval", type=int, default=220)
    ap.add_argument("--n-tune", type=int, default=20)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--out", type=str, default=str(SCRIPT_DIR / "p3_out.json"))
    args = ap.parse_args()

    snr_grid = [8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0]
    n_eval = 16 if args.smoke else int(args.n_eval)
    n_tune = 8 if args.smoke else int(args.n_tune)
    workers = min(max(int(args.workers), 1), 16)
    seed_base = 20270900 if args.smoke else 20300000

    res = execute_p3_suite(snr_grid=snr_grid, n_tune=n_tune, n_eval=n_eval, workers=workers, seed_base=seed_base)
    cfg = dict(
        probe_id="P3_Ka_29p55GHz_NTN_SinglePol_FDMA_ZeroGuard_NearFar",
        fc_ghz=29.55,
        scs_khz=60.0,
        N_fft=256,
        L_cp=18,
        M_sym=4,
        Nr=1,
        near_far_db=36.0,
        pn_ue_model="3GPP_TR_38.803_Table_6.1.10.1-1_scaled_29.55GHz",
        pn_sat_model="3GPP_TR_38.803_6.1.11.2_Model2_scaled_29.55GHz",
        snr_grid=snr_grid,
        n_tune=n_tune,
        n_eval=n_eval,
        workers=workers,
        smoke=bool(args.smoke),
    )
    doc = r27.save_r27_json(Path(args.out), config=cfg, payload=dict(primary=res))
    v = doc["primary"]["verdict"]
    print(f"[P3] mode={v['readout_mode']} HIT={v['hit']} cat={v['death_category']} R1={res['r1_selected_arm']} tune={res['r1_tune_scores']}")
    print(f"     strong_FER_r0={v['strong_user_fer_r0_by_snr']}")
    print(f"     SNR@0.1={v['snr_at_0p1']} u_clean_diff={v['u_clean_diff_db']}")
    print(f"     FER_U={v['fer_raw']['U_imp']}")
    print(f"     FER_S={v['fer_raw']['S_imp']}")
    print(f"     FER_C={v['fer_raw']['C_clean_S']}")
    print(f"     FER_D={v['fer_raw']['D_true_data']}")
    if "headroom_S_minus_U_db" in v:
        print(f"     S-U={v['headroom_S_minus_U_db']:+.3f} dB {v['headroom_ci95_db']} | S-C={v['net_headroom_S_minus_C_db']:+.3f} dB {v['net_headroom_ci95_db']}")
    elif "top2_points" in v:
        print(f"     top2={v['top2_points']}")


if __name__ == "__main__":
    main()
