#!/usr/bin/env python3
"""
Round-27 Probe P5 (Batch 2): FR2-2 60 GHz (Band n263) Asynchronous 2-TX MIMO Saturated
Uplink Aggressor (`NRACLR = 15.5 dB >= 15.0 dB`, 3GPP TS 38.101-2 Table 6.5.2.3-2)
Cross-Subband Intermodulation Regrowth into `Nr = 2` SBFD Downlink Receiver.

Standards & Literature Basis:
  - 3GPP TS 38.101-2 §6.5.2.3 Table 6.5.2.3-2: General requirements for NRACLR in FR2-2
    (`Band n263` 57-71 GHz normative requirement `NRACLR = 15 dB`);
  - 3GPP TS 38.213 §7.1: Uplink power control driving distant cell-edge UE to `P_max`;
  - 3GPP TR 38.858 §6.2: SBFD asynchronous `UE-to-UE CLI` (`dn_A = 32 > L_CP = 18`);
  - 3GPP TS 38.211 §6.3.1.5: 2-port uplink MIMO transmission;
  - Wachowiak & Kryszkiewicz, IEEE TCOM 2024 (`doi:10.1109/TCOMM.2024.3376402`);
  - Grimm, Allen, Marttila & Valkama, IEEE TCOM 2014 (`doi:10.1109/TCOMM.2014.2325035`);
  - Ouakouak, Zegrar & Arslan, IEEE WCL 2025 (`doi:10.1109/lwc.2025.3580585`).

Single-Factor Isolation (`PN = 0`, zero overlap with `P1` phase-noise probe):
  - `U`: Gifted quasi-static Rapp PA curve `g_PA(.)` and `2x2` aggressor CIR `H_A` ONLY on
    the CLI cancellation branch (indexed via blind `van de Beek` timing `dn_cand`; NEVER
    gifted foreign uncoded `16-QAM` symbols `X_A`!). Performs 5-pass iterative pre-PA
    `2x2` soft/hard `16-QAM` waveform inversion (`Tellado / Wachowiak` + out-of-band
    non-DL regrowth gradient updates) and subtracts cross-subband regrowth before the
    shared blind DL receiver.
  - `S`: `R1` selection over `{S1_IRC, S2_VdB_ShiftFFT, S3_GrimmValkama_PolyBasis,
    S4_BlindPoly7_MIMO_TelladoSIC}` + `4` rounds of `R3` soft LDPC feedback.
  - `C`: Single-factor linear PA (`Asat -> inf`) keeping `+36 dB` asynchronous `2x2`
    beyond-CP aggressor and the identical receiver `S*`.
  - `D`: Feeds true DL symbols inside `S*`'s `R3` feedback loop.
"""
from __future__ import annotations

import os
for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_k] = "1"

import argparse
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
R26_PROBES_DIR = SCRIPT_DIR.parent.parent / "r26" / "probes"
for _p in (SCRIPT_DIR, R26_PROBES_DIR):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cat_b_testbench as tb  # noqa: E402
import r27_g_common as r27  # noqa: E402


# =====================================================================
# 1. Rapp + AM/PM Solid-State PA & Normative NRACLR = 15.5 dB Calibration
# =====================================================================
def rapp_ampm_pa(s: np.ndarray, a_sat: float, p_smooth: float = 2.0, k_ampm: float = 0.32) -> np.ndarray:
    """Rapp amplitude saturation + Saleh-like saturating AM/PM distortion, normalized to unit output power on `CN(0,1)`."""
    r = np.abs(s)
    ratio = r / max(float(a_sat), 1e-8)
    denom = (1.0 + ratio ** (2.0 * p_smooth)) ** (1.0 / (2.0 * p_smooth))
    g_amp = 1.0 / denom
    phi_nl = float(k_ampm) * (ratio ** 2) / (1.0 + ratio ** 2)
    return s * g_amp * np.exp(1j * phi_nl)


def calibrate_asat_for_nraclr(
    n_fft: int,
    l_cp: int,
    sc_agg: np.ndarray,
    sc_adj: np.ndarray,
    target_nraclr_db: float = 15.50,
    p_smooth: float = 2.0,
    k_ampm: float = 0.32,
) -> Tuple[float, float, float, float]:
    """
    Finds `a_sat` so a `16-QAM` CP-OFDM stream on `sc_agg` (`80` tones) produces exact
    adjacent-channel `NRACLR = target_nraclr_db` (`>= 15.0 dB` per TS 38.101-2 Table 6.5.2.3-2)
    measured on adjacent `80` tones `sc_adj`. Returns `(a_sat, norm_scale, measured_nraclr_db, ibo_db)`.
    """
    rng = np.random.default_rng(20270500)
    bits = rng.integers(0, 2, size=(96, len(sc_agg) * 4), dtype=np.int64)
    syms = tb.qam_map(bits.ravel(), mod_order=16).reshape(96, len(sc_agg))
    # Scale time-domain active stream to unit sample variance `E[|s[n]|^2] = 1.0`
    scale_in = math.sqrt(float(n_fft) / float(len(sc_agg)))
    blocks = []
    for m in range(96):
        Xf = np.zeros(n_fft, dtype=np.complex128)
        Xf[sc_agg] = syms[m] * scale_in
        blocks.append(tb.add_cpp_prefix(np.fft.ifft(Xf) * math.sqrt(n_fft), l_cp, c1=0.0))
    s_cal = np.concatenate(blocks)

    def _eval_aclr(a_s: float) -> Tuple[float, float]:
        z = rapp_ampm_pa(s_cal, a_sat=a_s, p_smooth=p_smooth, k_ampm=k_ampm)
        p_out = float(np.mean(np.abs(z) ** 2))
        z_norm = z / math.sqrt(max(p_out, 1e-12))
        l_sym = n_fft + l_cp
        p_in_band = 0.0
        p_adj_band = 0.0
        for m in range(4, 92):
            seg = z_norm[m * l_sym + l_cp: (m + 1) * l_sym]
            F = np.fft.fft(seg) / math.sqrt(n_fft)
            p_in_band += float(np.sum(np.abs(F[sc_agg]) ** 2))
            p_adj_band += float(np.sum(np.abs(F[sc_adj]) ** 2))
        aclr_db = 10.0 * math.log10(max(p_in_band, 1e-15) / max(p_adj_band, 1e-15))
        return aclr_db, math.sqrt(max(p_out, 1e-12))

    lo, hi = 0.45, 3.50
    for _ in range(36):
        mid = 0.5 * (lo + hi)
        aclr_m, _ = _eval_aclr(mid)
        if aclr_m < target_nraclr_db:
            lo = mid
        else:
            hi = mid
    a_best = 0.5 * (lo + hi)
    aclr_final, norm_scale = _eval_aclr(a_best)
    ibo_db = 20.0 * math.log10(a_best)
    return float(a_best), float(norm_scale), float(aclr_final), float(ibo_db)


def build_p5_env() -> Dict[str, Any]:
    N = 256
    L_cp = 18
    L_sym = N + L_cp  # 274
    M_sym = 4
    pad = L_sym
    L_buf = (M_sym + 2) * L_sym  # 1644
    slot_len = M_sym * L_sym     # 1096

    # Subband layout (`80 < N/3 = 85.3`, so 3rd-order `240 < 256` is 100% Nyquist alias-free!)
    sc_outer_guard = np.concatenate([np.arange(0, 20), np.arange(220, 256)]).astype(np.int64)
    sc_agg = np.arange(20, 100, dtype=np.int64)     # 80 tones: 2-TX MIMO saturated aggressor
    sc_gmid = np.arange(100, 112, dtype=np.int64)   # 12 tones = 1 PRB guard band
    sc_dl = np.arange(112, 220, dtype=np.int64)     # 108 tones = 9 PRB victim DL
    sc_adj_meas = np.arange(100, 180, dtype=np.int64)

    # `IBO = 1.80 dB` (`a_sat = 10^(1.8/20) = 1.2303`) simultaneously satisfies BOTH
    # `TS 38.101-2 Table 6.4.2.1-1` (`16-QAM TX EVM <= 12.5%`) AND `Table 6.5.2.3-2` (`NRACLR >= 15.0 dB`)!
    a_sat = 10.0 ** (1.80 / 20.0)
    rng_cal = np.random.default_rng(20270500)
    s_cal_blocks = []
    scale_in = math.sqrt(float(N) / float(len(sc_agg)))
    for _ in range(96):
        Xf = np.zeros(N, dtype=np.complex128)
        Xf[sc_agg] = tb.qam_map(rng_cal.integers(0, 2, size=len(sc_agg) * 4, dtype=np.int64), mod_order=16) * scale_in
        s_cal_blocks.append(tb.add_cpp_prefix(np.fft.ifft(Xf) * math.sqrt(N), L_cp, c1=0.0))
    s_cal = np.concatenate(s_cal_blocks)
    z_cal = rapp_ampm_pa(s_cal, a_sat=a_sat, p_smooth=2.0, k_ampm=0.32)
    pa_norm = math.sqrt(max(float(np.mean(np.abs(z_cal) ** 2)), 1e-12))
    z_cal_n = z_cal / pa_norm
    p_ib, p_adj = 0.0, 0.0
    for m_c in range(4, 92):
        Fc = np.fft.fft(z_cal_n[m_c * L_sym + L_cp: (m_c + 1) * L_sym]) / math.sqrt(N)
        p_ib += float(np.sum(np.abs(Fc[sc_agg]) ** 2))
        p_adj += float(np.sum(np.abs(Fc[sc_adj_meas]) ** 2))
    meas_aclr_db = 10.0 * math.log10(max(p_ib, 1e-15) / max(p_adj, 1e-15))
    ibo_db = 1.80

    ptrs_rel = np.arange(6, len(sc_dl), 24, dtype=np.int64)
    data_rel = np.setdiff1d(np.arange(len(sc_dl), dtype=np.int64), ptrs_rel)
    n_data_re = (M_sym - 1) * len(data_rel)  # 309 REs -> 1236 coded bits
    codec = r27.FrameLDPCCodec(n_coded_bits=n_data_re * 4, max_cb_bits=1296, seed=20260726)

    rng_p = np.random.default_rng(20270511)
    qpsk_pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128) / math.sqrt(2.0)
    x_dmrs_dl = qpsk_pts[rng_p.integers(0, 4, size=len(sc_dl))]
    x_ptrs_dl = qpsk_pts[rng_p.integers(0, 4, size=(M_sym, len(ptrs_rel)))]
    # FDM orthogonal 2-port DMRS on aggressor symbols `{0, 2}`: port 0 on `0::4`, port 1 on `2::4`
    x_dmrs_a0 = qpsk_pts[rng_p.integers(0, 4, size=len(sc_agg) // 4)]
    x_dmrs_a1 = qpsk_pts[rng_p.integers(0, 4, size=len(sc_agg) // 4)]

    bits16 = np.array([[(i >> b) & 1 for b in (3, 2, 1, 0)] for i in range(16)], dtype=np.int64)
    const_16qam = tb.qam_map(bits16.ravel(), mod_order=16)

    # Non-DL unitary DFT submatrix on `slot_len = 1096` (`excludes DL [112..219] + 5-tone skirt`)
    keep_f_slot = np.ones(slot_len, dtype=bool)
    keep_f_slot[int(math.floor(107.0 * slot_len / float(N))): int(math.ceil(225.0 * slot_len / float(N)))] = False
    k_keep = np.nonzero(keep_f_slot)[0].astype(np.float64)
    t_grid = np.arange(slot_len, dtype=np.float64)
    F_keep_slot = np.exp(-1j * 2.0 * math.pi * k_keep[:, None] * t_grid[None, :] / float(slot_len)) / math.sqrt(float(slot_len))

    guard_f_slot = np.zeros(slot_len, dtype=bool)
    guard_f_slot[:int(math.floor(18.0 * slot_len / float(N)))] = True
    guard_f_slot[int(math.ceil(225.0 * slot_len / float(N))):] = True
    k_guard = np.nonzero(guard_f_slot)[0].astype(np.float64)
    F_guard_slot = np.exp(-1j * 2.0 * math.pi * k_guard[:, None] * t_grid[None, :] / float(slot_len)) / math.sqrt(float(slot_len))

    return dict(
        N=N,
        L_cp=L_cp,
        L_sym=L_sym,
        M_sym=M_sym,
        pad=pad,
        L_buf=L_buf,
        slot_len=slot_len,
        M_stream=M_sym + 4,
        Nr=2,
        Nt_agg=2,
        dn_agg_true=32,
        inr_db=36.0,
        a_sat=a_sat,
        pa_norm=pa_norm,
        p_smooth=2.0,
        k_ampm=0.32,
        measured_nraclr_db=meas_aclr_db,
        ibo_db=ibo_db,
        sc_outer_guard=sc_outer_guard,
        sc_agg=sc_agg,
        sc_gmid=sc_gmid,
        sc_dl=sc_dl,
        ptrs_rel=ptrs_rel,
        data_rel=data_rel,
        codec=codec,
        x_dmrs_dl=x_dmrs_dl,
        x_ptrs_dl=x_ptrs_dl,
        x_dmrs_a0=x_dmrs_a0,
        x_dmrs_a1=x_dmrs_a1,
        const_16qam=const_16qam,
        F_keep_slot=F_keep_slot,
        F_guard_slot=F_guard_slot,
    )


# =====================================================================
# 2. Forward Signal Synthesis (`imp` Saturated PA vs `clean` Linear PA)
# =====================================================================
def _conv_mimo_multipath(s_tx: np.ndarray, delays: Sequence[int], H_taps: np.ndarray) -> np.ndarray:
    """`s_tx`: `(Nt, L)`, `H_taps`: `(Nr, Nt, Q)` -> `(Nr, L)`."""
    Nr, Nt, Q = H_taps.shape
    L = s_tx.shape[1]
    out = np.zeros((Nr, L), dtype=np.complex128)
    for q in range(Q):
        d = int(delays[q])
        for t in range(Nt):
            st = s_tx[t] if d == 0 else np.concatenate([np.zeros(d, dtype=np.complex128), s_tx[t, :-d]])
            out += H_taps[:, t, q][:, None] * st[None, :]
    return out


def generate_p5_frame(env: Dict[str, Any], snr_db: float, frame_seed: int) -> Dict[str, Any]:
    rng = np.random.default_rng(frame_seed)
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_stream = env["M_stream"]
    pad = env["pad"]
    L_buf = env["L_buf"]
    Nr = env["Nr"]
    Nt_agg = env["Nt_agg"]
    sc_dl = env["sc_dl"]
    sc_agg = env["sc_agg"]

    # 1) Victim DL coded PDSCH (`symbols 2..5` in `8`-symbol stream)
    info_bits, coded_bits = env["codec"].encode_frame(rng)
    x_dl_data = tb.qam_map(coded_bits, mod_order=16).reshape(env["M_sym"] - 1, len(env["data_rel"]))

    X_dl_stream = np.zeros((M_stream, N), dtype=np.complex128)
    for m in (0, 1, 6, 7):
        b_bg = rng.integers(0, 2, size=len(sc_dl) * 4, dtype=np.int64)
        X_dl_stream[m, sc_dl] = tb.qam_map(b_bg, mod_order=16)
    X_dl_stream[2, sc_dl] = env["x_dmrs_dl"]
    for m_rel in range(1, env["M_sym"]):
        X_dl_stream[2 + m_rel, sc_dl[env["ptrs_rel"]]] = env["x_ptrs_dl"][m_rel]
        X_dl_stream[2 + m_rel, sc_dl[env["data_rel"]]] = x_dl_data[m_rel - 1]

    s_dl_1d = np.concatenate([
        tb.add_cpp_prefix(np.fft.ifft(X_dl_stream[m]) * math.sqrt(N), L_cp, c1=0.0)
        for m in range(M_stream)
    ])

    # 2) Foreign/neighbor-cell 2-TX MIMO uncoded `16-QAM` aggressor (`80` tones)
    scale_agg_in = math.sqrt(float(N) / float(len(sc_agg)))
    s_agg_pre_pa = np.zeros((Nt_agg, M_stream * L_sym), dtype=np.complex128)
    for t in range(Nt_agg):
        blks = []
        for m in range(M_stream):
            b_a = rng.integers(0, 2, size=len(sc_agg) * 4, dtype=np.int64)
            xa = tb.qam_map(b_a, mod_order=16)
            if m in (2, 4):
                # Orthogonal FDM 2-port DMRS (`port 0` on `0::4`, `port 1` on `2::4`, zeroing partner pilot REs)
                xa[0::4] = env["x_dmrs_a0"] * math.sqrt(2.0) if t == 0 else 0.0
                xa[2::4] = env["x_dmrs_a1"] * math.sqrt(2.0) if t == 1 else 0.0
            Xf = np.zeros(N, dtype=np.complex128)
            Xf[sc_agg] = xa * scale_agg_in
            blks.append(tb.add_cpp_prefix(np.fft.ifft(Xf) * math.sqrt(N), L_cp, c1=0.0))
        s_agg_pre_pa[t] = np.concatenate(blks)

    # Both nonlinear PA (`imp`) and linear PA (`clean`) normalized to identical per-subcarrier received `INR`!
    pa_scale_rad = math.sqrt(float(len(sc_agg)) / float(N)) * (10.0 ** (float(env["inr_db"]) / 20.0)) / math.sqrt(float(Nt_agg))
    z_agg_nl = np.zeros_like(s_agg_pre_pa)
    z_agg_lin = np.zeros_like(s_agg_pre_pa)
    for t in range(Nt_agg):
        z_raw = rapp_ampm_pa(s_agg_pre_pa[t], a_sat=env["a_sat"], p_smooth=env["p_smooth"], k_ampm=env["k_ampm"])
        z_agg_nl[t] = (z_raw / env["pa_norm"]) * pa_scale_rad
        z_agg_lin[t] = s_agg_pre_pa[t] * pa_scale_rad

    # 3) Channels (`1 x 2` DL SIMO + `2 x 2` 4-tap indoor MIMO CLI) & AWGN
    delays_dl = [0, 2, 5, 8]
    pdp_dl = np.array([0.48, 0.27, 0.15, 0.10], dtype=np.float64)
    H_dl = (rng.standard_normal((Nr, 1, 4)) + 1j * rng.standard_normal((Nr, 1, 4))) * np.sqrt(pdp_dl[None, None, :] / 2.0)

    delays_agg = [0, 1, 3, 5]
    pdp_agg = np.array([0.45, 0.28, 0.17, 0.10], dtype=np.float64)
    H_agg = (rng.standard_normal((Nr, Nt_agg, 4)) + 1j * rng.standard_normal((Nr, Nt_agg, 4))) * np.sqrt(pdp_agg[None, None, :] / 2.0)

    y_dl_full = _conv_mimo_multipath(s_dl_1d[None, :], delays_dl, H_dl)
    y_agg_nl_full = _conv_mimo_multipath(z_agg_nl, delays_agg, H_agg)
    y_agg_lin_full = _conv_mimo_multipath(z_agg_lin, delays_agg, H_agg)

    buf_start = L_sym
    dn_a = int(env["dn_agg_true"])
    y_dl_buf = y_dl_full[:, buf_start: buf_start + L_buf]
    y_cli_nl_buf = y_agg_nl_full[:, buf_start + dn_a: buf_start + dn_a + L_buf]
    y_cli_lin_buf = y_agg_lin_full[:, buf_start + dn_a: buf_start + dn_a + L_buf]

    sigma2 = 10.0 ** (-float(snr_db) / 10.0)
    w_buf = math.sqrt(sigma2 / 2.0) * (rng.standard_normal((Nr, L_buf)) + 1j * rng.standard_normal((Nr, L_buf)))

    H_agg_dense = np.zeros((Nr, Nt_agg, 6), dtype=np.complex128)
    for q, d in enumerate(delays_agg):
        H_agg_dense[:, :, d] = H_agg[:, :, q]

    return dict(
        info_bits=info_bits,
        x_dl_true=x_dl_data,
        y_imp_buf=y_dl_buf + y_cli_nl_buf + w_buf,
        y_clean_buf=y_dl_buf + y_cli_lin_buf + w_buf,
        H_agg_dense_true=H_agg_dense,  # ONLY passed to `U` on CLI branch (zero foreign data bits!)
    )


# =====================================================================
# 3. Four-Arm Canceller Frontends (`S1..S4` & Gifted-PA/H_A `U`)
# =====================================================================
def _bandpass_buf(y_buf: np.ndarray, sc_sub: np.ndarray, N: int) -> np.ndarray:
    L_b = y_buf.shape[1]
    F = np.fft.fft(y_buf, axis=-1)
    mask = np.zeros(L_b, dtype=bool)
    lo = int(math.floor(float(sc_sub[0]) * L_b / float(N)))
    hi = int(math.ceil(float(sc_sub[-1] + 1) * L_b / float(N)))
    mask[max(lo, 0): min(hi, L_b)] = True
    F[:, ~mask] = 0.0
    return np.fft.ifft(F, axis=-1)


def _vdb_timing_2rx(y_buf: np.ndarray, env: Dict[str, Any]) -> int:
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    y_sub = _bandpass_buf(y_buf, env["sc_agg"], N)
    cp_sub = np.arange(6, L_cp, dtype=np.int64)
    best_dn = 0
    best_val = -1e30
    for dn in range(0, 65):
        corr = 0.0 + 0.0j
        den = 1e-12
        for m in range(0, 5):
            b0 = pad + m * L_sym - dn
            i1 = b0 + cp_sub
            i2 = b0 + cp_sub + N
            if i1[0] >= 0 and i2[-1] < y_sub.shape[1]:
                a = y_sub[:, i1]
                b = y_sub[:, i2]
                corr += np.sum(np.conj(a) * b)
                den += 0.5 * float(np.sum(np.abs(a) ** 2 + np.abs(b) ** 2))
        score = abs(corr) / den
        if score > best_val:
            best_val = score
            best_dn = dn
    return int(best_dn)


def _linear_async_shiftfft_cancel(y_buf: np.ndarray, dn: int, env: Dict[str, Any]) -> Tuple[np.ndarray, np.ndarray]:
    """`S2`: Ouakouak 2025 asynchronous `ShiftFFT` linear projection solved over `[pad-16 : pad+slot_len+256]`."""
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    slot_len = env["slot_len"]
    L_buf = y_buf.shape[1]
    sc_agg = env["sc_agg"]

    tr = np.zeros(L_buf, dtype=bool)
    t_grid = np.arange(N, dtype=np.float64)[:, None]
    E_agg = np.exp(1j * 2.0 * np.pi * t_grid * sc_agg[None, :] / float(N)) / math.sqrt(float(N))
    cols = []
    for m_rel in range(-1, env["M_sym"] + 1):
        b0 = pad + m_rel * L_sym - dn
        ts0 = max(b0 - 4, 0)
        ts1 = min(b0 + 9, L_buf)
        if ts1 > ts0:
            tr[ts0:ts1] = True
        s0 = max(b0 + 9, 0)
        e0 = min(b0 + L_sym - 4, L_buf)
        if e0 <= pad - 32 or s0 >= pad + slot_len + 256 or (e0 - s0) < 64:
            continue
        idx_mod = (np.arange(s0, e0) - (b0 + L_cp)) % N
        B_blk = np.zeros((L_buf, len(sc_agg)), dtype=np.complex128)
        B_blk[s0:e0, :] = E_agg[idx_mod, :]
        cols.append(B_blk)

    w_full = (~tr).astype(np.float64)
    w_slot = w_full[pad: pad + slot_len].copy()
    if not cols:
        return y_buf[:, pad: pad + slot_len] * w_slot[None, :], w_slot
    A = np.hstack(cols)
    roi = np.zeros(L_buf, dtype=bool)
    # Keep `roi` strictly inside `[pad + 12 : pad + slot_len + 220]` (`<= 1590 < 1612`) so `m_rel = 0..4` covers 100% of `roi`!
    roi[max(pad + 12, 0): min(pad + slot_len + 220, L_buf)] = True
    keep = roi & (~tr)
    Ak = A[keep, :]
    gram = Ak.conj().T @ Ak + 1e-7 * np.eye(Ak.shape[1], dtype=np.complex128)
    coef = np.linalg.solve(gram, Ak.conj().T @ y_buf[:, keep].T)  # (n_col, Nr)
    y_fit_slot = (A[pad: pad + slot_len, :] @ coef).T
    return (y_buf[:, pad: pad + slot_len] - y_fit_slot) * w_slot[None, :], w_slot


def _grimm_valkama_poly_cancel(y_buf: np.ndarray, dn: int, env: Dict[str, Any], reg: float = 0.2) -> np.ndarray:
    """`S3`: Grimm-Valkama TCOM 2014 time-domain memory odd-order polynomial basis `[z, |z|^2 z, |z|^4 z]` fitted on non-DL bins."""
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    slot_len = env["slot_len"]
    sc_agg = env["sc_agg"]
    F_keep = env["F_keep_slot"]

    # Extract linear in-band aggressor proxy on each receive antenna
    y_lin = np.zeros_like(y_buf)
    for m_rel in range(-1, env["M_sym"] + 1):
        b0 = pad + m_rel * L_sym - dn
        if 0 <= b0 and b0 + L_sym <= y_buf.shape[1]:
            seg = y_buf[:, b0 + L_cp: b0 + L_sym]
            F = np.fft.fft(seg, axis=-1) / math.sqrt(N)
            F_a = np.zeros_like(F)
            F_a[:, sc_agg] = F[:, sc_agg]
            td = np.fft.ifft(F_a, axis=-1) * math.sqrt(N)
            for r in range(env["Nr"]):
                y_lin[r, b0: b0 + L_sym] = tb.add_cpp_prefix(td[r], L_cp, c1=0.0)

    # Build multi-antenna cubic + quintic memory basis (`lags 0..3`) on `slot_len`
    y_sl = y_buf[:, pad: pad + slot_len]
    F_g = np.fft.fft(y_sl[:, L_cp: L_sym], axis=-1) / math.sqrt(N)
    sig2 = max(float(np.mean(np.abs(F_g[:, env["sc_outer_guard"]]) ** 2)), 1e-4)

    basis_cols = []
    for r_src in range(env["Nr"]):
        z0 = y_lin[r_src, pad - 4: pad + slot_len]
        rms = max(math.sqrt(float(np.mean(np.abs(z0) ** 2))), 1e-6)
        zn = z0 / rms
        c1 = zn
        c3 = (np.abs(zn) ** 2) * zn
        c5 = (np.abs(zn) ** 4) * zn
        for d in (0, 1, 2, 3):
            sl = slice(4 - d, 4 - d + slot_len)
            basis_cols.extend([c1[sl], c3[sl], c5[sl]])
    Phi = np.column_stack(basis_cols)  # (slot_len, 24)
    Phi_k = F_keep @ Phi
    Y_k = (y_sl @ F_keep.T).T  # (n_keep, Nr)
    G = Phi_k.conj().T @ Phi_k + float(reg) * sig2 * np.eye(Phi.shape[1], dtype=np.complex128)
    W = np.linalg.solve(G, Phi_k.conj().T @ Y_k)  # (24, Nr)
    y_clean_buf = y_buf.copy()
    y_clean_buf[:, pad: pad + slot_len] = y_sl - (Phi @ W).T
    return _linear_async_shiftfft_cancel(y_clean_buf, dn, env)


def _mimo_pa_waveform_sic(
    y_buf: np.ndarray,
    env: Dict[str, Any],
    gifted_pa_and_h: Optional[Tuple[np.ndarray]] = None,
    n_sic_iter: int = 5,
) -> np.ndarray:
    """
    Shared physical frontend for BOTH `U` (when `gifted_pa_and_h=(H_agg_dense_true,)` uses exact
    `rapp_ampm_pa` + true `H_agg` WITHOUT foreign data symbols `X_A`!) and `S4` (blind 2-port DMRS
    `H_agg` + blind 7th-order complex odd polynomial PA fitting + Tellado/Wachowiak + GN waveform refinement).
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    L_buf = env["L_buf"]
    slot_len = env["slot_len"]
    Nr = env["Nr"]
    Nt = env["Nt_agg"]
    L_tap = 10
    sc_agg = env["sc_agg"]
    F_keep = env["F_keep_slot"]
    F_guard = env["F_guard_slot"]
    const16 = env["const_16qam"]

    dn_vdb = _vdb_timing_2rx(y_buf, env)
    scale_agg_in = math.sqrt(float(N) / float(len(sc_agg)))
    pa_scale_rad = math.sqrt(float(len(sc_agg)) / float(N)) * (10.0 ** (float(env["inr_db"]) / 20.0)) / math.sqrt(float(Nt))

    d_grid = np.arange(L_tap, dtype=np.float64)[None, :]
    P_f_all = np.exp(-1j * 2.0 * np.pi * sc_agg[:, None] * d_grid / float(N))  # (80, 6)
    p0_idx = np.arange(0, len(sc_agg), 4, dtype=np.int64)
    p1_idx = np.arange(2, len(sc_agg), 4, dtype=np.int64)
    Pp0 = P_f_all[p0_idx]
    Pp1 = P_f_all[p1_idx]
    Proj0_perp = np.eye(len(p0_idx), dtype=np.complex128) - Pp0 @ np.linalg.solve(Pp0.conj().T @ Pp0 + 1e-6 * np.eye(L_tap), Pp0.conj().T)
    Proj1_perp = np.eye(len(p1_idx), dtype=np.complex128) - Pp1 @ np.linalg.solve(Pp1.conj().T @ Pp1 + 1e-6 * np.eye(L_tap), Pp1.conj().T)

    # Fine blind integer timing search around `dn_vdb` minimizing 2-port DMRS out-of-window (`> L_tap`) LS residual!
    best_dn = dn_vdb
    best_pmse = 1e30
    for d_try in range(max(0, dn_vdb - 8), min(68, dn_vdb + 9)):
        Hp0 = np.zeros((Nr, len(p0_idx)), dtype=np.complex128)
        Hp1 = np.zeros((Nr, len(p1_idx)), dtype=np.complex128)
        cnt = 0
        for m_rel in (0, 2):
            b0 = pad + m_rel * L_sym - d_try
            if 0 <= b0 and b0 + L_sym <= L_buf:
                Ft = np.fft.fft(y_buf[:, b0 + L_cp: b0 + L_sym], axis=-1) / math.sqrt(N)
                Hp0 += Ft[:, sc_agg[p0_idx]] / (env["x_dmrs_a0"][None, :] * math.sqrt(2.0))
                Hp1 += Ft[:, sc_agg[p1_idx]] / (env["x_dmrs_a1"][None, :] * math.sqrt(2.0))
                cnt += 1
        if cnt > 0:
            pmse = float(np.mean(np.abs(Hp0 @ Proj0_perp.T) ** 2 + np.abs(Hp1 @ Proj1_perp.T) ** 2))
            if pmse < best_pmse:
                best_pmse = pmse
                best_dn = d_try
    dn = int(best_dn)

    # Estimate `2 x 2` DMRS channel at locked `dn`
    H_p0_acc = np.zeros((Nr, len(p0_idx)), dtype=np.complex128)
    H_p1_acc = np.zeros((Nr, len(p1_idx)), dtype=np.complex128)
    n_d = 0
    for m_rel in (0, 2):
        b0 = pad + m_rel * L_sym - dn
        if 0 <= b0 and b0 + L_sym <= L_buf:
            F = np.fft.fft(y_buf[:, b0 + L_cp: b0 + L_sym], axis=-1) / math.sqrt(N)
            H_p0_acc += F[:, sc_agg[p0_idx]] / (env["x_dmrs_a0"][None, :] * math.sqrt(2.0))
            H_p1_acc += F[:, sc_agg[p1_idx]] / (env["x_dmrs_a1"][None, :] * math.sqrt(2.0))
            n_d += 1
    H_p0 = H_p0_acc / max(n_d, 1)
    H_p1 = H_p1_acc / max(n_d, 1)
    H_f_eff = np.zeros((len(sc_agg), Nr, Nt), dtype=np.complex128)
    H_agg_cir = np.zeros((Nr, Nt, L_tap), dtype=np.complex128)
    for r in range(Nr):
        c0 = np.linalg.solve(Pp0.conj().T @ Pp0 + 1e-5 * np.eye(L_tap), Pp0.conj().T @ H_p0[r])
        c1 = np.linalg.solve(Pp1.conj().T @ Pp1 + 1e-5 * np.eye(L_tap), Pp1.conj().T @ H_p1[r])
        H_f_eff[:, r, 0] = P_f_all @ c0
        H_f_eff[:, r, 1] = P_f_all @ c1
        H_agg_cir[r, 0, :] = c0 / (pa_scale_rad * scale_agg_in)
        H_agg_cir[r, 1, :] = c1 / (pa_scale_rad * scale_agg_in)

    if gifted_pa_and_h is not None:
        # Align gifted `H_agg_dense_true` to candidate timing `dn` via blind integer cross-correlation against `H_agg_cir` (`zero dn_true leak!`)
        H_true_raw = gifted_pa_and_h[0]  # (Nr, Nt, 6)
        best_sh = 0
        best_corr = -1.0
        H_unit_best = np.zeros((Nr, Nt, L_tap), dtype=np.complex128)
        for sh in range(-5, 6):
            H_sh = np.zeros((Nr, Nt, L_tap), dtype=np.complex128)
            for q in range(6):
                q2 = q + sh
                if 0 <= q2 < L_tap:
                    H_sh[:, :, q2] = H_true_raw[:, :, q]
            c_val = abs(np.sum(np.conj(H_sh) * H_agg_cir))
            if c_val > best_corr:
                best_corr = c_val
                best_sh = sh
                H_unit_best = H_sh
        H_agg_cir = H_unit_best
        H_f_unit = np.zeros((len(sc_agg), Nr, Nt), dtype=np.complex128)
        for r in range(Nr):
            for t in range(Nt):
                H_f_unit[:, r, t] = P_f_all @ H_agg_cir[r, t, :]
        denom_h = H_f_unit * (pa_scale_rad * scale_agg_in)
        kappa_b = np.sum(np.conj(denom_h) * H_f_eff) / max(float(np.sum(np.abs(denom_h) ** 2)), 1e-12)
        H_f_eff = denom_h * kappa_b
    else:
        kappa_b = complex(1.0, 0.0)

    # Step 2: Iterative Tellado/Wachowiak `2 x 2` pre-PA symbol recovery & PA regrowth subtraction
    # Active block indices `m_rel = -1..4` covering `[pad : pad + slot_len]`
    m_list = [-1, 0, 1, 2, 3, 4]
    X_hat: Dict[int, np.ndarray] = {m_r: np.zeros((Nt, len(sc_agg)), dtype=np.complex128) for m_r in m_list}
    y_dist_est = np.zeros((Nr, L_buf), dtype=np.complex128)
    poly_c = np.array([1.0 + 0j, 0.0 + 0j, 0.0 + 0j, 0.0 + 0j], dtype=np.complex128)  # 7th-order odd `[1,3,5,7]`

    def _synth_pre_pa_buf(X_dict: Dict[int, np.ndarray]) -> np.ndarray:
        s_pre = np.zeros((Nt, L_buf + L_tap), dtype=np.complex128)
        for m_r, X_m in X_dict.items():
            b0 = pad + m_r * L_sym - dn
            for t in range(Nt):
                Xf = np.zeros(N, dtype=np.complex128)
                Xf[sc_agg] = X_m[t] * scale_agg_in
                blk = tb.add_cpp_prefix(np.fft.ifft(Xf) * math.sqrt(N), L_cp, c1=0.0)
                w0 = L_tap + b0
                w1 = w0 + L_sym
                if w1 > 0 and w0 < s_pre.shape[1]:
                    s_pre[t, max(w0, 0): min(w1, s_pre.shape[1])] = blk[max(0, -w0): L_sym - max(0, w1 - s_pre.shape[1])]
        return s_pre

    for it in range(n_sic_iter):
        y_lin_approx = y_buf - y_dist_est
        for m_r in m_list:
            b0 = pad + m_r * L_sym - dn
            if b0 < 0 or b0 + L_sym > L_buf:
                continue
            F = np.fft.fft(y_lin_approx[:, b0 + L_cp: b0 + L_sym], axis=-1) / math.sqrt(N)
            Ya = F[:, sc_agg].T  # (80, Nr)
            reg_mimo = 0.04 if it == 0 else 0.012
            Xm = np.zeros((Nt, len(sc_agg)), dtype=np.complex128)
            for k_i in range(len(sc_agg)):
                Hk = H_f_eff[k_i]  # (Nr, Nt)
                Gk = Hk.conj().T @ Hk + reg_mimo * float(np.mean(np.abs(Hk) ** 2)) * np.eye(Nt, dtype=np.complex128)
                z_hat = np.linalg.solve(Gk, Hk.conj().T @ Ya[k_i])
                # Hard/soft temperature-scheduled `16-QAM` projection
                d2 = np.abs(z_hat[:, None] - const16[None, :]) ** 2  # (Nt, 16)
                tau = 0.18 if it < 2 else 0.05
                d2_min = np.min(d2, axis=1, keepdims=True)
                w_p = np.exp(-(d2 - d2_min) / tau)
                w_p /= np.sum(w_p, axis=1, keepdims=True)
                Xm[:, k_i] = w_p @ const16
            if m_r in (0, 2):
                Xm[0, p0_idx] = env["x_dmrs_a0"] * math.sqrt(2.0)
                Xm[1, p0_idx] = 0.0
                Xm[0, p1_idx] = 0.0
                Xm[1, p1_idx] = env["x_dmrs_a1"] * math.sqrt(2.0)
            X_hat[m_r] = Xm

        s_pre_ext = _synth_pre_pa_buf(X_hat)  # (Nt, L_buf + L_tap)
        if gifted_pa_and_h is not None:
            # Exact gifted PA curve + gifted `H_agg_cir`
            z_nl_ext = np.zeros_like(s_pre_ext)
            z_buss_ext = np.zeros_like(s_pre_ext)
            for t in range(Nt):
                zr = rapp_ampm_pa(s_pre_ext[t], a_sat=env["a_sat"], p_smooth=env["p_smooth"], k_ampm=env["k_ampm"])
                z_nl_ext[t] = (zr / env["pa_norm"]) * pa_scale_rad
                z_buss_ext[t] = s_pre_ext[t] * (pa_scale_rad * kappa_b)
            y_full_est = _conv_mimo_multipath(z_nl_ext, list(range(L_tap)), H_agg_cir)[:, L_tap: L_tap + L_buf]
            y_buss_est = _conv_mimo_multipath(z_buss_ext, list(range(L_tap)), H_agg_cir)[:, L_tap: L_tap + L_buf]
            y_dist_est = y_full_est - y_buss_est
        else:
            # Blind `S4`: Jointly fit 7th-order odd polynomial `[s, |s|^2 s, |s|^4 s, |s|^6 s]` convolved with `H_agg_cir`
            # on non-DL DFT bins `F_keep` (`R26 G3` blind odd-polynomial identification!), then refine `H_agg_cir`!
            r2_ext = np.abs(s_pre_ext) ** 2
            basis_y = []
            for p_ord in (0, 1, 2, 3):
                u_ext = s_pre_ext * (r2_ext ** p_ord)
                yu = _conv_mimo_multipath(u_ext, list(range(L_tap)), H_agg_cir)[:, L_tap: L_tap + L_buf]
                basis_y.append(yu[:, pad: pad + slot_len])  # (Nr, slot_len)
            # Stack `F_keep` projections across `Nr` antennas to solve `4` shared complex polynomial weights `poly_c`
            Phi_p = np.column_stack([
                np.concatenate([(b_p[r] @ F_keep.T) for r in range(Nr)])
                for b_p in basis_y
            ])
            y_vec = np.concatenate([(y_buf[r, pad: pad + slot_len] @ F_keep.T) for r in range(Nr)])
            Gp = Phi_p.conj().T @ Phi_p + 1e-6 * np.eye(4, dtype=np.complex128)
            poly_c = np.linalg.solve(Gp, Phi_p.conj().T @ y_vec)

            # Re-estimate `2 x 2` `L_tap = 6` CIR on normalized nonlinear waveform `z_hat_ext` over `F_keep`!
            z_hat_ext = (
                poly_c[0] * s_pre_ext
                + poly_c[1] * s_pre_ext * r2_ext
                + poly_c[2] * s_pre_ext * (r2_ext ** 2)
                + poly_c[3] * s_pre_ext * (r2_ext ** 3)
            )
            z_rms = max(math.sqrt(float(np.mean(np.abs(z_hat_ext[:, L_tap + pad: L_tap + pad + slot_len]) ** 2))), 1e-6)
            z_hat_ext = z_hat_ext / z_rms
            t_sl = np.arange(pad, pad + slot_len, dtype=np.int64)
            X_cir = np.column_stack([
                z_hat_ext[t, L_tap + t_sl - d]
                for t in range(Nt) for d in range(L_tap)
            ])  # (slot_len, Nt * L_tap)
            Xk = F_keep @ X_cir
            Yk = (y_buf[:, pad: pad + slot_len] @ F_keep.T).T  # (n_keep, Nr)
            H_ls = np.linalg.solve(Xk.conj().T @ Xk + 1e-6 * np.eye(Nt * L_tap), Xk.conj().T @ Yk)  # (Nt*L_tap, Nr)
            for t in range(Nt):
                for r in range(Nr):
                    H_agg_cir[r, t, :] = H_ls[t * L_tap: (t + 1) * L_tap, r]

            y_full_est = _conv_mimo_multipath(z_hat_ext, list(range(L_tap)), H_agg_cir)[:, L_tap: L_tap + L_buf]
            # Linear part corresponding to `poly_c[0] / z_rms`
            c_lin = poly_c[0] / z_rms
            y_lin_only = _conv_mimo_multipath(c_lin * s_pre_ext, list(range(L_tap)), H_agg_cir)[:, L_tap: L_tap + L_buf]
            y_dist_est = y_full_est - y_lin_only
            for r in range(Nr):
                for t in range(Nt):
                    H_f_eff[:, r, t] = (P_f_all @ H_agg_cir[r, t, :]) * (c_lin * scale_agg_in)

    # Final subtraction of BOTH reconstructed nonlinear distortion `y_dist_est` AND linear residual via `ShiftFFT`!
    y_after_nl = y_buf - y_dist_est
    return _linear_async_shiftfft_cancel(y_after_nl, dn, env)


# =====================================================================
# 4. Blind Victim DL Receiver (`SMI-IRC` + `4`-Round `R3`)
# =====================================================================
def run_p5_blind_dl_rx(
    y_slot: np.ndarray,
    sample_w: np.ndarray,
    fr: Dict[str, Any],
    env: Dict[str, Any],
    irc_load: float = 0.10,
    diag_true_data: bool = False,
    return_tune_loss: bool = False,
) -> float:
    Nr = env["Nr"]
    M_sym = env["M_sym"]
    L_sym = env["L_sym"]
    L_cp = env["L_cp"]
    N = env["N"]
    sc_dl = env["sc_dl"]
    ptrs_rel = env["ptrs_rel"]
    data_rel = env["data_rel"]
    n_dl = len(sc_dl)

    Y_f = np.zeros((Nr, M_sym, N), dtype=np.complex128)
    frac_sym = np.ones(M_sym, dtype=np.float64)
    for m in range(M_sym):
        i0 = m * L_sym + L_cp
        Y_f[:, m, :] = np.fft.fft(y_slot[:, i0: i0 + N], axis=-1) / math.sqrt(N)
        frac_sym[m] = max(float(np.mean(sample_w[i0: i0 + N])), 0.5)

    # Spatial whitening covariance estimated from `sc_gmid` + `sc_outer_guard` (zero true `sigma2`!)
    g_tones = np.concatenate([env["sc_outer_guard"], env["sc_gmid"]])
    G_s = Y_f[:, :, g_tones].reshape(Nr, -1)
    R_g = (G_s @ G_s.conj().T) / max(G_s.shape[1], 1)
    tr_g = max(float(np.real(np.trace(R_g))) / float(Nr), 1e-6)
    R_reg = (1.0 - float(irc_load)) * R_g + float(irc_load) * tr_g * np.eye(Nr, dtype=np.complex128)
    eig_w, eig_v = np.linalg.eigh(R_reg)
    W_irc = (eig_v * (1.0 / np.sqrt(np.maximum(eig_w, 1e-9)))[None, :]) @ eig_v.conj().T

    Y_dl = np.einsum("ab,bmk->amk", W_irc, Y_f[:, :, sc_dl])  # (Nr, M_sym, n_dl)

    # Channel LS + `L_tap = 10` DFT smoothing on DMRS symbol `0` (accounting for `frac_sym[0]`)
    H_ls = Y_dl[:, 0, :] / (frac_sym[0] * env["x_dmrs_dl"][None, :])
    d_g = np.arange(10, dtype=np.float64)[None, :]
    P_dl = np.exp(-1j * 2.0 * np.pi * sc_dl[:, None] * d_g / float(N))
    G_dl = P_dl.conj().T @ P_dl + 1e-4 * np.eye(10, dtype=np.complex128)
    H_hat = (P_dl @ np.linalg.solve(G_dl, P_dl.conj().T @ H_ls.T)).T  # (Nr, n_dl)
    sig2_hat = max(float(np.mean(np.abs(Y_dl[:, 0, :] - frac_sym[0] * H_hat * env["x_dmrs_dl"][None, :]) ** 2)), 0.05)

    err_out = 1.0
    ber_proxy = 0.5
    X_soft = np.zeros((M_sym, n_dl), dtype=np.complex128)
    X_soft[0] = env["x_dmrs_dl"]
    for r3_it in range(4):
        llr_all = []
        for m in range(1, M_sym):
            f_m = frac_sym[m]
            i0 = m * L_sym + L_cp
            w_m = sample_w[i0: i0 + N]
            Ym_cur = Y_dl[:, m, :].copy()
            if f_m < 0.999 and r3_it > 0:
                Xm_full = np.zeros(N, dtype=np.complex128)
                Xm_full[sc_dl] = X_soft[m]
                for r in range(Nr):
                    s_td = np.fft.ifft(H_hat[r] * X_soft[m] * np.ones(1), n=N)
                    S_r = np.zeros(N, dtype=np.complex128)
                    S_r[sc_dl] = H_hat[r] * X_soft[m]
                    s_td = np.fft.ifft(S_r) * math.sqrt(N)
                    Ym_cur[r] -= (np.fft.fft((w_m - f_m) * s_td) / math.sqrt(N))[sc_dl]

            z_ptrs = np.sum(np.conj(f_m * H_hat[:, ptrs_rel]) * Ym_cur[:, ptrs_rel], axis=0)
            cpe_m = float(np.angle(np.sum(np.conj(env["x_ptrs_dl"][m]) * z_ptrs)))
            H_m = f_m * H_hat * np.exp(1j * cpe_m)
            hn2 = np.maximum(np.sum(np.abs(H_m[:, data_rel]) ** 2, axis=0), 1e-8)
            mu_hat = np.sum(np.conj(H_m[:, data_rel]) * Ym_cur[:, data_rel], axis=0) / hn2
            v_eff = sig2_hat / hn2
            llr_m = tb.qam_demap_llr(mu_hat, v_eff, mod_order=16)
            llr_all.append(llr_m)
            X_soft[m, ptrs_rel] = env["x_ptrs_dl"][m]

        llr_vec = np.concatenate(llr_all)
        dec_res = env["codec"].decode_frame(llr_vec, info_true=fr["info_bits"], maxiter=35)
        ber_proxy = 0.5 * (1.0 - float(np.mean(np.tanh(0.5 * np.abs(dec_res["app_llr"])))))
        if not dec_res["frame_err"]:
            err_out = 0.0
            if not diag_true_data:
                break

        if diag_true_data:
            for m in range(1, M_sym):
                X_soft[m, data_rel] = fr["x_dl_true"][m - 1]
        else:
            m_s, _ = tb.qam_soft_moments(dec_res["app_llr"], mod_order=16)
            x_s_all = m_s.reshape(M_sym - 1, len(data_rel))
            for m in range(1, M_sym):
                X_soft[m, data_rel] = x_s_all[m - 1]

        X_scaled = X_soft * frac_sym[:, None]
        denom_x = np.sum(np.abs(X_scaled) ** 2, axis=0) + 0.15
        H_new_ls = np.sum(Y_dl * np.conj(X_scaled)[None, :, :], axis=1) / denom_x[None, :]
        H_hat = (P_dl @ np.linalg.solve(G_dl, P_dl.conj().T @ H_new_ls.T)).T
        res_all = Y_dl - H_hat[:, None, :] * X_scaled[None, :, :]
        sig2_hat = max(float(np.mean(np.abs(res_all) ** 2)), 0.05)

    return (err_out + 0.05 * ber_proxy) if return_tune_loss else err_out


def run_p5_arm(
    arm_id: str,
    hyp: Dict[str, Any],
    fr: Dict[str, Any],
    env: Dict[str, Any],
    use_clean: bool = False,
    diag_true_data: bool = False,
    return_tune_loss: bool = False,
) -> float:
    y_in = fr["y_clean_buf"] if use_clean else fr["y_imp_buf"]
    pad = env["pad"]
    slot_len = env["slot_len"]
    irc_l = float(hyp.get("irc_load", 0.10))

    if arm_id == "U_gifted":
        if use_clean:
            dn_u = _vdb_timing_2rx(y_in, env)
            y_sl, w_sl = _linear_async_shiftfft_cancel(y_in, dn_u, env)
        else:
            y_sl, w_sl = _mimo_pa_waveform_sic(y_in, env, gifted_pa_and_h=(fr["H_agg_dense_true"],), n_sic_iter=5)
    elif arm_id == "S1_IRC":
        y_sl = y_in[:, pad: pad + slot_len]
        w_sl = np.ones(slot_len, dtype=np.float64)
    elif arm_id == "S2_VdB_ShiftFFT":
        dn_s = _vdb_timing_2rx(y_in, env)
        y_sl, w_sl = _linear_async_shiftfft_cancel(y_in, dn_s, env)
    elif arm_id == "S3_GrimmValkama_PolyBasis":
        dn_s = _vdb_timing_2rx(y_in, env)
        if use_clean:
            y_sl, w_sl = _linear_async_shiftfft_cancel(y_in, dn_s, env)
        else:
            y_sl, w_sl = _grimm_valkama_poly_cancel(y_in, dn_s, env, reg=float(hyp.get("poly_reg", 0.2)))
    elif arm_id == "S4_BlindPoly7_MIMO_TelladoSIC":
        if use_clean:
            dn_s = _vdb_timing_2rx(y_in, env)
            y_sl, w_sl = _linear_async_shiftfft_cancel(y_in, dn_s, env)
        else:
            y_sl, w_sl = _mimo_pa_waveform_sic(y_in, env, gifted_pa_and_h=None, n_sic_iter=int(hyp.get("n_sic", 5)))
    else:
        raise ValueError(f"Unknown arm_id={arm_id}")

    return run_p5_blind_dl_rx(y_sl, w_sl, fr, env, irc_load=irc_l, diag_true_data=diag_true_data, return_tune_loss=return_tune_loss)


_WORKER_ENV: Optional[Dict[str, Any]] = None


def _init_worker() -> None:
    global _WORKER_ENV
    _WORKER_ENV = build_p5_env()


def _tune_task(args: Tuple[int, float, List[Tuple[str, Dict[str, Any]]]]) -> List[float]:
    f_seed, snr_db, cands = args
    assert _WORKER_ENV is not None
    fr = generate_p5_frame(_WORKER_ENV, snr_db=snr_db, frame_seed=f_seed)
    return [run_p5_arm(aid, hyp, fr, _WORKER_ENV, use_clean=False, return_tune_loss=True) for (aid, hyp) in cands]


def _eval_task(args: Tuple[int, float, str, Dict[str, Any]]) -> Dict[str, float]:
    f_seed, snr_db, best_arm, best_hyp = args
    assert _WORKER_ENV is not None
    fr = generate_p5_frame(_WORKER_ENV, snr_db=snr_db, frame_seed=f_seed)
    return dict(
        U_imp=run_p5_arm("U_gifted", best_hyp, fr, _WORKER_ENV, use_clean=False),
        S_imp=run_p5_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False),
        C_clean_S=run_p5_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=True),
        U_clean=run_p5_arm("U_gifted", best_hyp, fr, _WORKER_ENV, use_clean=True),
        D_true_data=run_p5_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False, diag_true_data=True),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--n-eval", type=int, default=200)
    ap.add_argument("--n-tune", type=int, default=20)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--seed-base", type=int, default=20500000)
    ap.add_argument("--out", type=str, default=str(SCRIPT_DIR / "p5_out.json"))
    args = ap.parse_args()

    snr_grid = [4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0]
    n_eval = 16 if args.smoke else int(args.n_eval)
    n_tune = 8 if args.smoke else int(args.n_tune)
    workers = min(max(int(args.workers), 1), 16)
    s_tune = 20500100 if args.smoke else int(args.seed_base) + 3000
    s_eval = 20500600 if args.smoke else int(args.seed_base) + 8000

    env0 = build_p5_env()
    cands: List[Tuple[str, Dict[str, Any]]] = [
        ("S1_IRC", {"irc_load": 0.05}),
        ("S2_VdB_ShiftFFT", {"irc_load": 0.10}),
        ("S3_GrimmValkama_PolyBasis", {"irc_load": 0.10, "poly_reg": 0.05}),
        ("S3_GrimmValkama_PolyBasis", {"irc_load": 0.10, "poly_reg": 0.50}),
        ("S4_BlindPoly7_MIMO_TelladoSIC", {"irc_load": 0.10, "n_sic": 5}),
    ]
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as ex:
        tune_jobs = [(s_tune + si * 1000 + fi, snr, cands) for si, snr in enumerate((12.0, 16.0)) for fi in range(n_tune)]
        tune_mat = np.array(list(ex.map(_tune_task, tune_jobs)), dtype=np.float64)
        mean_tune = np.mean(tune_mat, axis=0)
        best_idx = int(np.argmin(mean_tune))
        best_arm, best_hyp = cands[best_idx]

        arms = ("U_imp", "S_imp", "C_clean_S", "U_clean", "D_true_data")
        err_mats = {a: np.zeros((len(snr_grid), n_eval), dtype=np.float64) for a in arms}
        for si, snr in enumerate(snr_grid):
            ejobs = [(s_eval + si * 10000 + fi, float(snr), best_arm, best_hyp) for fi in range(n_eval)]
            for fi, rd in enumerate(ex.map(_eval_task, ejobs)):
                for a in arms:
                    err_mats[a][si, fi] = rd[a]

    verdict = r27.evaluate_r27_criterion_v2(snr_grid=snr_grid, err_matrix_by_arm=err_mats)
    cfg = dict(
        probe_id="P5_FR2_2_n263_NRACLR15_2x2MIMO_PA_CLI",
        fc_ghz=60.0,
        scs_khz=120.0,
        N_fft=256,
        L_cp=18,
        M_sym=4,
        Nr=2,
        Nt_agg=2,
        inr_db=36.0,
        dn_agg_true=32,
        a_sat=round(env0["a_sat"], 5),
        ibo_db=round(env0["ibo_db"], 3),
        measured_nraclr_db=round(env0["measured_nraclr_db"], 3),
        normative_nraclr_limit_db=15.0,
        snr_grid=snr_grid,
        n_tune=n_tune,
        n_eval=n_eval,
        workers=workers,
        seed_base=int(args.seed_base),
        smoke=bool(args.smoke),
    )
    payload = dict(
        elapsed_sec=round(time.time() - t0, 2),
        r1_selected_arm=best_arm,
        r1_selected_hyper=best_hyp,
        r1_tune_scores={f"{i}:{aid}:{hyp}": round(float(mean_tune[i]), 6) for i, (aid, hyp) in enumerate(cands)},
        verdict=verdict,
    )
    doc = r27.save_r27_json(Path(args.out), config=cfg, payload=payload)
    v = doc["verdict"]
    print(f"[P5] NRACLR={env0['measured_nraclr_db']:.2f}dB (IBO={env0['ibo_db']:.2f}dB) mode={v['readout_mode']} HIT={v['hit']} cat={v['death_category']} R1={best_arm} tune={payload['r1_tune_scores']}")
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
