#!/usr/bin/env python3
"""
Round 27 Probe P1 (`runner-g`):
FR2-2 60 GHz Subband Full-Duplex (SBFD) Dual-Adjacent-Subband Asynchronous UE-to-UE CLI
with 3GPP TR 38.803 Table 6.1.10.1-3 Reciprocal Mixing & Multipath Non-Commutativity.

Strictly implements frozen `ideas/r27/g_predictions.md` §2 (`P1`, post-Sol audit):
  - Standard geometry: `fc = 60.0 GHz`, `df = 120 kHz`, `N = 256` (`fs = 30.72 MHz`), `L_cp = 18`,
    `M_sym = 4` consecutive DL OFDM symbols inside a continuous 8-symbol stream (`pad = 274`).
  - Integer 18-PRB layout `[20..235]` with 40 outer carrier guard subcarriers `[0..19, 236..255]`:
      * `U1 = [20..67]` (4 PRB = 48 tones, Aggressor `UE-A1`, `INR = +40 dB`, `dn1 = 34`, 4 taps)
      * `U2 = [68..115]` (4 PRB = 48 tones, Aggressor `UE-A2`, `INR = +40 dB`, `dn2 = 44`, 4 taps)
      * `G_mid = [116..127]` (1 PRB = 12 inter-subband guard tones)
      * `D = [128..235]` (9 PRB = 108 tones, Victim `UE-V`, `Nr = 2` RX chains, `16-QAM R=1/2` LDPC,
        `l=0` front-loaded DMRS + `l=1..3` `L=1, K=2` PT-RS).
  - Exact single-factor symmetry between `U` and `S4`:
      * Both `U` and `S4` run the exact same `van de Beek` + DMRS CIR fine timing sync, blind 6-tap
        time-domain aggressor CIR estimation, 5-symbol `16-QAM` hard/soft slicing, and non-commutative
        physical reconstruction `exp(j phi_v) * conv(h_hat_am, s_hat_am * exp(j phi_am))`;
      * `U` plugs in gifted `(phi_v, phi_a1, phi_a2)` ONLY inside that CLI subtraction branch (never
        de-spinning desired DL `phi_V + phi_gNB`!); `S4` estimates `(phi_v, phi_a1, phi_a2)` via
        alternating Gauss-Newton `DCT-Wiener` MAP under the matched `TR 38.803` prior.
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
# 1. P1 Frame Geometry & Synthesizer Setup
# =====================================================================
def build_p1_env(waveform: str = "OFDM") -> Dict[str, Any]:
    N = 256
    L_cp = 18
    L_sym = N + L_cp  # 274
    M_sym = 4
    pad = 274  # 1 full symbol pre/post continuous ADC ring buffer
    fs_hz = 256.0 * 120.0e3  # 30.72 MHz

    sc_outer_guard = np.concatenate([np.arange(0, 20), np.arange(236, 256)]).astype(np.int64)  # 40
    sc_u1 = np.arange(20, 68, dtype=np.int64)      # 48 (4 PRB)
    sc_u2 = np.arange(68, 116, dtype=np.int64)     # 48 (4 PRB)
    sc_gmid = np.arange(116, 128, dtype=np.int64)  # 12 (1 PRB)
    sc_dl = np.arange(128, 236, dtype=np.int64)    # 108 (9 PRB)
    sc_all_guard = np.concatenate([sc_outer_guard, sc_gmid])  # 52 guard tones

    ptrs_rel = np.arange(6, len(sc_dl), 24, dtype=np.int64)  # 5 PT-RS/sym
    data_rel = np.setdiff1d(np.arange(len(sc_dl), dtype=np.int64), ptrs_rel)  # 103 data/sym
    n_data_re = (M_sym - 1) * len(data_rel)  # 309 REs -> 1236 coded bits
    codec = r27.FrameLDPCCodec(n_coded_bits=n_data_re * 4, max_cb_bits=1296, seed=20260726)

    c1 = 3.0 / (2.0 * N) if waveform.upper() == "AFDM" else 0.0
    U_wf = tb.build_waveform_unitary(waveform.upper(), N, c1=c1)

    pn_ue = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name="TABLE_61101_3", fc_ghz=60.0, n_fft_pn=65536)
    pn_bs = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name="BS_MODEL2", fc_ghz=60.0, n_fft_pn=65536)

    dct_bases_sym = {}
    for k_d in (16, 32, 64, 128, 192):
        dct_bases_sym[k_d] = r27.build_matched_dct_wiener_basis(N, k_d, pn_ue, prior_scale=0.5)
    B_dl16, prec_dl16 = r27.build_matched_dct_wiener_basis(N, 16, pn_ue, prior_scale=1.0)

    L_buf = (M_sym + 2) * L_sym  # 6 * 274 = 1644
    dct_bases_buf = {}
    for k_b in (128, 512, 1024, L_buf):
        dct_bases_buf[k_b] = r27.build_matched_dct_wiener_basis(L_buf, k_b, pn_ue, prior_scale=1.0)

    slot_len = M_sym * L_sym
    keep_f_slot = np.ones(slot_len, dtype=bool)
    keep_f_slot[int(math.floor(122.0 * slot_len / float(N))): int(math.ceil(242.0 * slot_len / float(N)))] = False
    k_keep_idx = np.nonzero(keep_f_slot)[0].astype(np.float64)
    t_slot_grid = np.arange(slot_len, dtype=np.float64)
    F_keep_slot = np.exp(-1j * 2.0 * math.pi * k_keep_idx[:, None] * t_slot_grid[None, :] / float(slot_len)) / math.sqrt(float(slot_len))
    P_keep_slot = F_keep_slot.conj().T @ F_keep_slot

    rng_p = np.random.default_rng(20270101)
    qpsk_pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128) / math.sqrt(2.0)
    x_dmrs_dl = qpsk_pts[rng_p.integers(0, 4, size=len(sc_dl))]
    x_ptrs_dl = qpsk_pts[rng_p.integers(0, 4, size=(M_sym, len(ptrs_rel)))]
    x_dmrs_u1 = qpsk_pts[rng_p.integers(0, 4, size=len(sc_u1) // 2)]
    x_dmrs_u2 = qpsk_pts[rng_p.integers(0, 4, size=len(sc_u2) // 2)]

    bits16 = np.array([[(i >> b) & 1 for b in (3, 2, 1, 0)] for i in range(16)], dtype=np.int64)
    const_16qam = tb.qam_map(bits16.ravel(), mod_order=16)

    return dict(
        waveform=waveform.upper(),
        c1=c1,
        N=N,
        L_cp=L_cp,
        L_sym=L_sym,
        M_sym=M_sym,
        pad=pad,
        L_buf=L_buf,
        M_stream=M_sym + 4,  # 8 continuous symbols `[0..7]`, DL slot sits at symbols `2..5`
        Nr=2,
        fs_hz=fs_hz,
        dn1_true=34,
        dn2_true=44,
        inr_db=40.0,
        sc_outer_guard=sc_outer_guard,
        sc_u1=sc_u1,
        sc_u2=sc_u2,
        sc_gmid=sc_gmid,
        sc_dl=sc_dl,
        sc_all_guard=sc_all_guard,
        ptrs_rel=ptrs_rel,
        data_rel=data_rel,
        codec=codec,
        U_wf=U_wf,
        UH_wf=U_wf.conj().T,
        pn_ue=pn_ue,
        pn_bs=pn_bs,
        dct_bases_sym=dct_bases_sym,
        B_dl16=B_dl16,
        prec_dl16=prec_dl16,
        dct_bases_buf=dct_bases_buf,
        F_keep_slot=F_keep_slot,
        P_keep_slot=P_keep_slot,
        x_dmrs_dl=x_dmrs_dl,
        x_ptrs_dl=x_ptrs_dl,
        x_dmrs_u1=x_dmrs_u1,
        x_dmrs_u2=x_dmrs_u2,
        const_16qam=const_16qam,
    )


# =====================================================================
# 2. Continuous Multi-Symbol Forward Channel & CLI Synthesis
# =====================================================================
def _conv_multipath_stream(
    s_stream: np.ndarray,
    delays: Sequence[int],
    gains: np.ndarray,
) -> np.ndarray:
    Nr, Q = gains.shape
    L_tot = len(s_stream)
    out = np.zeros((Nr, L_tot), dtype=np.complex128)
    for q in range(Q):
        d = int(delays[q])
        if d == 0:
            out += gains[:, q:q + 1] * s_stream[None, :]
        else:
            out[:, d:] += gains[:, q:q + 1] * s_stream[:-d][None, :]
    return out


def _conv_dense_cir_buf(s_1d: np.ndarray, h_cir: np.ndarray) -> np.ndarray:
    """Convolves 1D `s_1d` (`L,`) with `h_cir` (`Nr, L_tap`) -> `(Nr, L)`."""
    Nr, L_tap = h_cir.shape
    L = len(s_1d)
    out = np.zeros((Nr, L), dtype=np.complex128)
    for d in range(L_tap):
        if d == 0:
            out += h_cir[:, 0:1] * s_1d[None, :]
        else:
            out[:, d:] += h_cir[:, d:d + 1] * s_1d[:-d][None, :]
    return out


def generate_p1_frame(env: Dict[str, Any], snr_db: float, frame_seed: int) -> Dict[str, Any]:
    rng = np.random.default_rng(frame_seed)
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    M_stream = env["M_stream"]  # 8 symbols: DL slot is symbols `2, 3, 4, 5`
    pad = env["pad"]
    Nr = env["Nr"]

    info_bits, coded_bits = env["codec"].encode_frame(rng)
    x_data_syms = tb.qam_map(coded_bits, mod_order=16).reshape(M_sym - 1, len(env["data_rel"]))

    X_dl_grid = np.zeros((M_stream, N), dtype=np.complex128)
    for m in (0, 1, 6, 7):
        b_bg = rng.integers(0, 2, size=len(env["sc_dl"]) * 4, dtype=np.int64)
        X_dl_grid[m, env["sc_dl"]] = tb.qam_map(b_bg, mod_order=16)
    X_dl_grid[2, env["sc_dl"]] = env["x_dmrs_dl"]
    for m_rel in range(1, M_sym):
        X_dl_grid[2 + m_rel, env["sc_dl"][env["ptrs_rel"]]] = env["x_ptrs_dl"][m_rel]
        X_dl_grid[2 + m_rel, env["sc_dl"][env["data_rel"]]] = x_data_syms[m_rel - 1]

    s_dl_blocks = []
    for m in range(M_stream):
        if env["waveform"] == "OFDM":
            s_td = np.fft.ifft(X_dl_grid[m]) * math.sqrt(N)
        else:
            s_td = env["UH_wf"] @ X_dl_grid[m]
        s_dl_blocks.append(tb.add_cpp_prefix(s_td, L_cp, c1=env["c1"]))
    s_dl_stream = np.concatenate(s_dl_blocks)

    amp_agg = 10.0 ** (float(env["inr_db"]) / 20.0)

    def _make_agg_stream(sc_u: np.ndarray, x_dmrs_u: np.ndarray) -> np.ndarray:
        blks = []
        for m in range(M_stream):
            b_u = rng.integers(0, 2, size=len(sc_u) * 4, dtype=np.int64)
            syms_u = tb.qam_map(b_u, mod_order=16)
            # Place comb-2 DMRS on symbols `m = 2, 4` (`m_rel = 0, 2` inside DL slot, like TS 38.211 `pos1`)
            if m in (2, 4):
                syms_u[0::2] = x_dmrs_u
            X_m = np.zeros(N, dtype=np.complex128)
            X_m[sc_u] = amp_agg * syms_u
            s_td = np.fft.ifft(X_m) * math.sqrt(N)
            blks.append(tb.add_cpp_prefix(s_td, L_cp, c1=0.0))
        return np.concatenate(blks)

    s_a1_stream = _make_agg_stream(env["sc_u1"], env["x_dmrs_u1"])
    s_a2_stream = _make_agg_stream(env["sc_u2"], env["x_dmrs_u2"])

    delays_dl = [0, 2, 5, 9]
    pdp_dl = np.array([0.46, 0.28, 0.16, 0.10], dtype=np.float64)
    gains_dl = (rng.standard_normal((Nr, 4)) + 1j * rng.standard_normal((Nr, 4))) * np.sqrt(pdp_dl[None, :] / 2.0)

    delays_a1 = [0, 1, 3, 5]
    pdp_a1 = np.array([0.50, 0.25, 0.15, 0.10], dtype=np.float64)
    gains_a1 = (rng.standard_normal((Nr, 4)) + 1j * rng.standard_normal((Nr, 4))) * np.sqrt(pdp_a1[None, :] / 2.0)

    delays_a2 = [0, 2, 4, 5]
    pdp_a2 = np.array([0.45, 0.30, 0.15, 0.10], dtype=np.float64)
    gains_a2 = (rng.standard_normal((Nr, 4)) + 1j * rng.standard_normal((Nr, 4))) * np.sqrt(pdp_a2[None, :] / 2.0)

    L_tot = len(s_dl_stream)
    phi_gnb = r27.sample_pn_trajectory(rng, env["pn_bs"], L_tot, enabled=True)
    phi_a1 = r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True)
    phi_a2 = r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True)
    phi_v = r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True)

    slot_start = 2 * L_sym  # 548
    slot_len = M_sym * L_sym  # 1096
    buf_start = slot_start - pad  # 274
    buf_len = env["L_buf"]  # 1644

    y_dl_rf = _conv_multipath_stream(s_dl_stream * np.exp(1j * phi_gnb), delays_dl, gains_dl)[:, buf_start: buf_start + buf_len]
    y_a1_full = _conv_multipath_stream(s_a1_stream * np.exp(1j * phi_a1), delays_a1, gains_a1)
    y_a2_full = _conv_multipath_stream(s_a2_stream * np.exp(1j * phi_a2), delays_a2, gains_a2)

    idx_a1 = buf_start + env["dn1_true"] + np.arange(buf_len)
    idx_a2 = buf_start + env["dn2_true"] + np.arange(buf_len)
    y_a1_rf = y_a1_full[:, idx_a1]
    y_a2_rf = y_a2_full[:, idx_a2]

    phi_v_buf = phi_v[buf_start: buf_start + buf_len]
    pre_tap = 20

    rx_rot = np.exp(1j * phi_v_buf)[None, :]
    sigma_w2 = 10.0 ** (-float(snr_db) / 10.0)
    noise = (rng.standard_normal((Nr, buf_len)) + 1j * rng.standard_normal((Nr, buf_len))) * math.sqrt(sigma_w2 / 2.0)

    y_imp = rx_rot * (y_dl_rf + y_a1_rf + y_a2_rf) + noise
    y_clean = rx_rot * y_dl_rf + noise

    return dict(
        info_bits=info_bits,
        x_data_true=x_data_syms,
        y_imp=y_imp,
        y_clean=y_clean,
        phi_v_buf=phi_v_buf,
        # Pass TX phases in transmitter sample coordinates (`0..L_tot-1`); `U` maps via blind `dn_hat` (`Sol` item 3)!
        phi_a1_tx=phi_a1,
        phi_a2_tx=phi_a2,
        buf_start=buf_start,
        pre_tap=pre_tap,
        sigma_w2_true=sigma_w2,
    )


# =====================================================================
# 3. `van de Beek` Sync, Masked Joint Subband LS (`S2/S3`), & Physical SIC (`U/S4`)
# =====================================================================
def _bandpass_td(y_td: np.ndarray, sc_keep: np.ndarray) -> np.ndarray:
    Nr, L = y_td.shape
    Y_f = np.fft.fft(y_td, axis=-1)
    k_lo = int(math.floor(int(sc_keep[0]) * L / 256.0))
    k_hi = int(math.ceil((int(sc_keep[-1]) + 1) * L / 256.0))
    mask = np.zeros(L, dtype=np.float64)
    mask[k_lo:k_hi] = 1.0
    return np.fft.ifft(Y_f * mask[None, :], axis=-1)


def _blocker_present(y_buf: np.ndarray, env: Dict[str, Any]) -> bool:
    pad = env["pad"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    Y_p = np.fft.fft(y_buf[:, pad + L_cp: pad + L_sym], axis=-1)
    p_u = float(np.mean(np.abs(Y_p[:, np.concatenate([env["sc_u1"], env["sc_u2"]])]) ** 2))
    p_g = max(float(np.mean(np.abs(Y_p[:, env["sc_outer_guard"]]) ** 2)), 1e-12)
    return bool(p_u >= 5.0 * p_g)


def estimate_subband_timing_cp_ml(
    y_buf: np.ndarray, sc_u: np.ndarray, pad: int, N: int = 256, L_cp: int = 18, max_adv: int = 72
) -> int:
    """`van de Beek` CP-ML timing estimator on subband `sc_u`."""
    L_sym = N + L_cp
    L_buf = y_buf.shape[1]
    z = _bandpass_td(y_buf, sc_u)
    best_dn = 0
    best_val = -1.0
    cp_sub = np.arange(6, L_cp, dtype=np.int64)
    for dn in range(0, max_adv + 1):
        corr = 0.0 + 0.0j
        energy = 1e-12
        for m_rel in range(0, 5):
            b0 = pad + m_rel * L_sym - dn
            idx1 = b0 + cp_sub
            idx2 = b0 + cp_sub + N
            if idx1[0] >= 0 and idx2[-1] < L_buf:
                s1 = z[:, idx1]
                s2 = z[:, idx2]
                corr += np.sum(np.conj(s1) * s2)
                energy += 0.5 * float(np.sum(np.abs(s1) ** 2 + np.abs(s2) ** 2))
        metric = abs(corr) / energy
        if metric > best_val:
            best_val = metric
            best_dn = dn
    return int(best_dn)


def masked_joint_shiftfft_ls(
    y_buf: np.ndarray, dn1: int, dn2: int, env: Dict[str, Any]
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Exact Joint Clean-Sample Subband Projection (`S2` / `S3` front-end):
    Masks the multipath+jitter transition zones `[b0 - 4 : b0 + 8]` of both aggressors and solves
    the exact joint least-squares projection onto `span(U1 @ dn1) + span(U2 @ dn2)` on all clean
    samples (`100%` eliminating cross-aggressor boundary sinc contamination when PN=0!).
    """
    pad = env["pad"]
    L_sym = env["L_sym"]
    L_cp = env["L_cp"]
    N = env["N"]
    M_sym = env["M_sym"]
    slot_len = M_sym * L_sym
    L_buf = y_buf.shape[1]

    if not _blocker_present(y_buf, env):
        y_slot = y_buf[:, pad: pad + slot_len].copy()
        z_s = np.zeros_like(y_slot)
        return y_slot, z_s, z_s, np.ones(slot_len, dtype=np.float64)

    def _build_dict(dn: int, sc_u: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        cols = []
        tr = np.zeros(L_buf, dtype=bool)
        for m_rel in range(-1, 5):
            b0 = pad + m_rel * L_sym - dn
            ts0 = max(b0 - 4, 0)
            ts1 = min(b0 + 8, L_buf)
            if ts1 > ts0:
                tr[ts0:ts1] = True
            i0 = max(b0 + 8, 0)
            i1 = min(b0 + L_sym - 4, L_buf)
            # Only add symbols that overlap `[pad - 32 : pad + slot_len + 32]`
            if i1 <= pad - 32 or i0 >= pad + slot_len + 32 or (i1 - i0) < 64:
                continue
            n_mod = (np.arange(i0, i1) - (b0 + L_cp)) % N
            E = np.exp(1j * 2.0 * np.pi * n_mod[:, None] * sc_u[None, :] / float(N)) / math.sqrt(float(N))
            B = np.zeros((L_buf, len(sc_u)), dtype=np.complex128)
            B[i0:i1, :] = E
            cols.append(B)
        return np.hstack(cols), tr

    A1, tr1 = _build_dict(dn1, env["sc_u1"])
    A2, tr2 = _build_dict(dn2, env["sc_u2"])
    n_c1 = A1.shape[1]
    A = np.hstack([A1, A2])
    # Restrict LS solve to `[pad - 16 : pad + slot_len + 16]` clean samples for speed & conditioning
    roi = np.zeros(L_buf, dtype=bool)
    roi[pad - 16: pad + slot_len + 16] = True
    keep = roi & (~(tr1 | tr2))
    Ak = A[keep, :]
    gram = Ak.conj().T @ Ak + 1e-6 * np.eye(Ak.shape[1], dtype=np.complex128)
    c = np.linalg.solve(gram, Ak.conj().T @ y_buf[:, keep].T)  # (n_cols, Nr)

    b1_buf = (A1 @ c[:n_c1]).T
    b2_buf = (A2 @ c[n_c1:]).T
    y_res_buf = y_buf - b1_buf - b2_buf

    y_slot = y_res_buf[:, pad: pad + slot_len].copy()
    b1_slot = b1_buf[:, pad: pad + slot_len].copy()
    b2_slot = b2_buf[:, pad: pad + slot_len].copy()
    sw_slot = (~(tr1 | tr2))[pad: pad + slot_len].astype(np.float64)
    y_slot[:, sw_slot < 0.5] = 0.0
    return y_slot, b1_slot, b2_slot, sw_slot


def noncommutative_physical_cli_cancel(
    y_buf: np.ndarray,
    dn1_vdb: int,
    dn2_vdb: int,
    env: Dict[str, Any],
    gifted_phases: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]] = None,
    k_dct_blind: int = 128,
    n_outer_iter: int = 3,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Exact non-commutative physical CLI estimation & subtraction shared identically between:
      - `U` (`gifted_phases = (phi_v_buf, phi_a1_ext, phi_a2_ext)`), and
      - `S4` (`gifted_phases = None`, estimating `(phi_v, phi_a1, phi_a2)` blindly via Gauss-Newton
        `DCT-Wiener` MAP under `TR 38.803` prior!).
    Neither `U` nor `S4` receives `H_a1, H_a2, s_a1, s_a2, H_dl, s_dl` or `sigma2`!
    """
    pad = env["pad"]
    L_sym = env["L_sym"]
    L_cp = env["L_cp"]
    N = env["N"]
    M_sym = env["M_sym"]
    Nr = env["Nr"]
    slot_len = M_sym * L_sym
    L_buf = y_buf.shape[1]
    pre_tap = 20
    L_tap = 6  # causal 6-tap CIR window `0..5` matched to indoor SBFD CLI delay spread

    if not _blocker_present(y_buf, env):
        return y_buf[:, pad: pad + slot_len].copy(), np.ones(slot_len, dtype=np.float64)

    def _full_buf_joint_ls(y_in: np.ndarray, d1: int, d2: int) -> Tuple[np.ndarray, np.ndarray]:
        def _bd(dn: int, sc_u: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
            cols = []
            tr = np.zeros(L_buf, dtype=bool)
            for mr in range(-1, 6):
                b0 = pad + mr * L_sym - dn
                ts0 = max(b0 - 2, 0)
                ts1 = min(b0 + 8, L_buf)
                if ts1 > ts0:
                    tr[ts0:ts1] = True
                i0 = max(b0 + 8, 0)
                i1 = min(b0 + L_sym - 2, L_buf)
                if i1 - i0 < 48:
                    continue
                nm = (np.arange(i0, i1) - (b0 + L_cp)) % N
                B = np.zeros((L_buf, len(sc_u)), dtype=np.complex128)
                B[i0:i1] = np.exp(1j * 2.0 * np.pi * nm[:, None] * sc_u[None, :] / float(N)) / math.sqrt(float(N))
                cols.append(B)
            return np.hstack(cols), tr

        A1, tr1 = _bd(d1, env["sc_u1"])
        A2, tr2 = _bd(d2, env["sc_u2"])
        A = np.hstack([A1, A2])
        keep = ~(tr1 | tr2)
        Ak = A[keep]
        gram = Ak.conj().T @ Ak + 1e-6 * np.eye(A.shape[1], dtype=np.complex128)
        c = np.linalg.solve(gram, Ak.conj().T @ y_in[:, keep].T)
        n1 = A1.shape[1]
        return (A1 @ c[:n1]).T, (A2 @ c[n1:]).T

    buf_start = pad
    if gifted_phases is not None:
        phi_v_cur, phi_a1_tx_true, phi_a2_tx_true = gifted_phases
        def _tx_slice_gifted(phi_tx_stream: np.ndarray, dn_cand: int) -> np.ndarray:
            i0 = buf_start + int(dn_cand) - pre_tap
            return phi_tx_stream[i0: i0 + L_buf + pre_tap].copy()
    else:
        phi_v_cur = np.zeros(L_buf, dtype=np.float64)
        phi_a1_tx_true = None
        phi_a2_tx_true = None
    phi_a1_cur = np.zeros(L_buf + pre_tap, dtype=np.float64)
    phi_a2_cur = np.zeros(L_buf + pre_tap, dtype=np.float64)

    const16 = env["const_16qam"]
    ths = np.linspace(-math.pi / 3.0, math.pi / 3.0, 41)
    t_fit = np.arange(pad, pad + slot_len, dtype=np.int64)
    # Frequency mask on `slot_len = 1096` DFT bins excluding DL subband `[128..235]` (+6-tone transition skirt)
    keep_f = np.ones(slot_len, dtype=bool)
    k_dl_lo = int(math.floor(122.0 * slot_len / float(N)))
    k_dl_hi = int(math.ceil(242.0 * slot_len / float(N)))
    keep_f[k_dl_lo:k_dl_hi] = False
    # Guard-band DFT bins (`[0..18]` and `[242..255]`) for blind integer timing selection
    guard_f = np.zeros(slot_len, dtype=bool)
    guard_f[:int(math.floor(18.0 * slot_len / float(N)))] = True
    guard_f[int(math.ceil(242.0 * slot_len / float(N))):] = True

    def _slice_aggressor_stream(
        y_in: np.ndarray,
        dn: int,
        sc_u: np.ndarray,
        x_dmrs_u: np.ndarray,
        phi_tx_ext: np.ndarray,
        update_blind_cpe: bool,
    ) -> np.ndarray:
        s_ext = np.zeros(L_buf + pre_tap, dtype=np.complex128)
        sc_p = sc_u[0::2]
        H_acc = np.zeros((Nr, len(sc_p)), dtype=np.complex128)
        n_used = 0
        for md in (0, 2):
            sd = pad + md * L_sym - dn + L_cp
            if 0 <= sd and sd + N <= L_buf:
                seg_d = y_in[:, sd: sd + N] * np.exp(-1j * phi_tx_ext[pre_tap + sd: pre_tap + sd + N])[None, :]
                Fd = np.fft.fft(seg_d, axis=-1) / math.sqrt(N)
                H_acc += Fd[:, sc_p] / x_dmrs_u[None, :]
                n_used += 1
        H_ls = H_acc / max(n_used, 1)
        d_g = np.arange(L_tap, dtype=np.float64)[None, :]
        Pp = np.exp(-1j * 2.0 * np.pi * sc_p[:, None] * d_g / float(N))
        Pu = np.exp(-1j * 2.0 * np.pi * sc_u[:, None] * d_g / float(N))
        Hu = (Pu @ np.linalg.solve(Pp.conj().T @ Pp + 1e-5 * np.eye(L_tap), Pp.conj().T @ H_ls.T)).T
        hn2 = np.maximum(np.sum(np.abs(Hu) ** 2, axis=0), 1e-8)

        for m_rel in range(-1, 5):
            b0 = pad + m_rel * L_sym - dn
            s0 = b0 + L_cp
            e0 = s0 + N
            if s0 < 0 or e0 > L_buf:
                continue
            seg = y_in[:, s0:e0] * np.exp(-1j * phi_tx_ext[pre_tap + s0: pre_tap + e0])[None, :]
            Fm = np.fft.fft(seg, axis=-1) / math.sqrt(N)
            zn = np.sum(np.conj(Hu) * Fm[:, sc_u], axis=0) / hn2
            if not update_blind_cpe:
                cpe_m = 0.0
            elif m_rel in (0, 2):
                cpe_m = float(np.angle(np.sum(np.conj(x_dmrs_u) * zn[0::2])))
                phi_tx_ext[pre_tap + max(b0, 0): pre_tap + min(b0 + L_sym, L_buf)] += cpe_m
                zn = zn * cmath_exp_fast(-cpe_m)
                cpe_m = 0.0
            else:
                best_t = 0.0
                best_d = 1e30
                for th in ths:
                    zr = zn * cmath_exp_fast(-th)
                    val = float(np.mean(np.min(np.abs(zr[:, None] - const16[None, :]) ** 2, axis=1)))
                    if val < best_d:
                        best_d = val
                        best_t = float(th)
                cpe_m = best_t
                phi_tx_ext[pre_tap + max(b0, 0): pre_tap + min(b0 + L_sym, L_buf)] += cpe_m
                zn = zn * cmath_exp_fast(-cpe_m)

            xh = const16[np.argmin(np.abs(zn[:, None] - const16[None, :]) ** 2, axis=1)].copy()
            if m_rel in (0, 2):
                xh[0::2] = x_dmrs_u
            Xf = np.zeros(N, dtype=np.complex128)
            Xf[sc_u] = xh
            blk = tb.add_cpp_prefix(np.fft.ifft(Xf) * math.sqrt(N), L_cp, c1=0.0)
            w0 = pre_tap + b0
            w1 = w0 + L_sym
            s_ext[max(w0, 0): min(w1, len(s_ext))] = blk[max(0, -w0): L_sym - max(0, w1 - len(s_ext))]
        return s_ext

    def _fit_joint_cir_fd(
        s1_ext: np.ndarray,
        s2_ext: np.ndarray,
        p1_ext: np.ndarray,
        p2_ext: np.ndarray,
        y_dv_slot: np.ndarray,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
        xm1 = s1_ext * np.exp(1j * p1_ext)
        xm2 = s2_ext * np.exp(1j * p2_ext)
        X1 = np.column_stack([xm1[pre_tap + t_fit - d] for d in range(L_tap)])
        X2 = np.column_stack([xm2[pre_tap + t_fit - d] for d in range(L_tap)])
        X = np.hstack([X1, X2])  # (slot_len, 2*L_tap)
        F_X = np.fft.fft(X, axis=0) / math.sqrt(float(slot_len))
        F_y = np.fft.fft(y_dv_slot.T, axis=0) / math.sqrt(float(slot_len))
        Xk = F_X[keep_f]
        Gk = Xk.conj().T @ Xk + 1e-7 * np.eye(2 * L_tap, dtype=np.complex128)
        H_both = np.linalg.solve(Gk, Xk.conj().T @ F_y[keep_f])  # (2*L_tap, Nr)
        F_res_g = F_y[guard_f] - F_X[guard_f] @ H_both
        guard_mse = float(np.mean(np.abs(F_res_g) ** 2))
        h1_cir = H_both[:L_tap].T  # (Nr, L_tap)
        h2_cir = H_both[L_tap:].T  # (Nr, L_tap)
        y1_full = _conv_dense_cir_buf(xm1, h1_cir)[:, pre_tap: pre_tap + L_buf]
        y2_full = _conv_dense_cir_buf(xm2, h2_cir)[:, pre_tap: pre_tap + L_buf]
        return y1_full, y2_full, h1_cir, h2_cir, guard_mse

    # Blind integer fine timing coordinate search around `(dn1_vdb, dn2_vdb)` minimizing outer-guard residual!
    # Both `U` and `S4` map TX phase arrays using the candidate `d1_try, d2_try` (`zero dn_true leak!`)
    y_dv0 = y_buf * np.exp(-1j * phi_v_cur)[None, :]
    b1_init, b2_init = _full_buf_joint_ls(y_dv0, dn1_vdb, dn2_vdb)
    dn1 = int(dn1_vdb)
    dn2 = int(dn2_vdb)

    def _get_p1(d1_c: int) -> np.ndarray:
        return _tx_slice_gifted(phi_a1_tx_true, d1_c) if gifted_phases is not None else phi_a1_cur.copy()

    def _get_p2(d2_c: int) -> np.ndarray:
        return _tx_slice_gifted(phi_a2_tx_true, d2_c) if gifted_phases is not None else phi_a2_cur.copy()

    p2_tmp = _get_p2(dn2)
    s2_tmp = _slice_aggressor_stream(y_dv0 - b1_init, dn2, env["sc_u2"], env["x_dmrs_u2"], p2_tmp, gifted_phases is None)
    best_g1 = 1e30
    for d1_try in range(max(0, int(dn1_vdb) - 6), int(dn1_vdb) + 7):
        p1_try = _get_p1(d1_try)
        s1_try = _slice_aggressor_stream(y_dv0 - b2_init, d1_try, env["sc_u1"], env["x_dmrs_u1"], p1_try, gifted_phases is None)
        _, _, _, _, g_mse = _fit_joint_cir_fd(s1_try, s2_tmp, p1_try, p2_tmp, y_dv0[:, t_fit])
        if g_mse < best_g1:
            best_g1 = g_mse
            dn1 = d1_try

    p1_tmp = _get_p1(dn1)
    s1_tmp = _slice_aggressor_stream(y_dv0 - b2_init, dn1, env["sc_u1"], env["x_dmrs_u1"], p1_tmp, gifted_phases is None)
    best_g2 = 1e30
    for d2_try in range(max(0, int(dn2_vdb) - 6), int(dn2_vdb) + 7):
        p2_try = _get_p2(d2_try)
        s2_try = _slice_aggressor_stream(y_dv0 - b1_init, d2_try, env["sc_u2"], env["x_dmrs_u2"], p2_try, gifted_phases is None)
        _, _, _, _, g_mse = _fit_joint_cir_fd(s1_tmp, s2_try, p1_tmp, p2_try, y_dv0[:, t_fit])
        if g_mse < best_g2:
            best_g2 = g_mse
            dn2 = d2_try

    p2_tmp2 = _get_p2(dn2)
    s2_tmp2 = _slice_aggressor_stream(y_dv0 - b1_init, dn2, env["sc_u2"], env["x_dmrs_u2"], p2_tmp2, gifted_phases is None)
    best_g1b = 1e30
    for d1_try in range(max(0, dn1 - 2), dn1 + 3):
        p1_try = _get_p1(d1_try)
        s1_try = _slice_aggressor_stream(y_dv0 - b2_init, d1_try, env["sc_u1"], env["x_dmrs_u1"], p1_try, gifted_phases is None)
        _, _, _, _, g_mse = _fit_joint_cir_fd(s1_try, s2_tmp2, p1_try, p2_tmp2, y_dv0[:, t_fit])
        if g_mse < best_g1b:
            best_g1b = g_mse
            dn1 = d1_try

    if gifted_phases is not None:
        phi_a1_cur = _tx_slice_gifted(phi_a1_tx_true, dn1)
        phi_a2_cur = _tx_slice_gifted(phi_a2_tx_true, dn2)

    B_buf, prec_buf = env["dct_bases_buf"][k_dct_blind]
    y1_est_despun = b1_init.copy()
    y2_est_despun = b2_init.copy()
    # Symmetric frequency-domain mask on `slot_len` applied identically to BOTH residuals and Jacobians (`Sol` item 5)!
    nodl_mask_slot = keep_f.astype(np.float64)
    t_slot = np.arange(pad, pad + slot_len, dtype=np.int64)

    for it in range(n_outer_iter):
        y_despun_v = y_buf * np.exp(-1j * phi_v_cur)[None, :]
        if it == 0 and (dn1 != dn1_vdb or dn2 != dn2_vdb):
            y1_est_despun, y2_est_despun = _full_buf_joint_ls(y_despun_v, dn1, dn2)

        s1_ext = _slice_aggressor_stream(
            y_despun_v - y2_est_despun, dn1, env["sc_u1"], env["x_dmrs_u1"], phi_a1_cur, gifted_phases is None
        )
        s2_ext = _slice_aggressor_stream(
            y_despun_v - y1_est_despun, dn2, env["sc_u2"], env["x_dmrs_u2"], phi_a2_cur, gifted_phases is None
        )
        y1_est_despun, y2_est_despun, h1_cir, h2_cir, _ = _fit_joint_cir_fd(
            s1_ext, s2_ext, phi_a1_cur, phi_a2_cur, y_despun_v[:, t_fit]
        )

        if gifted_phases is None and it < n_outer_iter - 1:
            # Exact pre-multipath delayed Jacobians & symmetric `keep_f` projection via unitary submatrix `F_keep_slot` (`Sol` item 5)!
            F_keep = env["F_keep_slot"]
            P_keep = env["P_keep_slot"]
            r_slot = (y_despun_v - y1_est_despun - y2_est_despun)[:, t_slot]  # (Nr, slot_len)
            r_proj = (r_slot @ F_keep.T) @ F_keep.conj()  # (Nr, slot_len)
            F_g = np.fft.fft(r_slot[:, L_cp: L_sym], axis=-1) / math.sqrt(N)
            sig2_g = max(float(np.mean(np.abs(F_g[:, env["sc_outer_guard"]]) ** 2)), 1e-4)

            B_sl = B_buf[t_slot, :]  # (slot_len, k_b)
            c_slot = (y1_est_despun + y2_est_despun)[:, t_slot]  # (Nr, slot_len)
            C_gram = c_slot.conj().T @ c_slot  # (slot_len, slot_len)
            cur_av = B_buf.T @ phi_v_cur
            lhs_v = B_sl.T @ (np.real(P_keep * C_gram) @ B_sl) + sig2_g * np.diag(prec_buf)
            rhs_v = B_sl.T @ np.sum(np.imag(c_slot.conj() * r_proj), axis=0) - sig2_g * prec_buf * cur_av
            dphi_v = np.clip(B_buf @ np.linalg.solve(lhs_v, rhs_v), -0.35, 0.35)
            phi_v_cur += 0.7 * dphi_v

            # Update per-aggressor pre-multipath TX phase `phi_a1_cur, phi_a2_cur` using exact `sum_d h_m[d] * j * xm[t-d] * B[t-d]`!
            y_despun_v = y_buf * np.exp(-1j * phi_v_cur)[None, :]
            r_slot2 = (y_despun_v - y1_est_despun - y2_est_despun)[:, t_slot]
            rv2_keep = (r_slot2 @ F_keep.T).reshape(-1)
            for s_m_ext, h_m_cir, phi_am in ((s1_ext, h1_cir, phi_a1_cur), (s2_ext, h2_cir, phi_a2_cur)):
                xm_m = s_m_ext * np.exp(1j * phi_am)
                Jm_td = np.zeros((Nr, slot_len, k_dct_blind), dtype=np.complex128)
                for d_q in range(L_tap):
                    u_q = (1j * xm_m[pre_tap + t_slot - d_q])[:, None] * B_buf[t_slot - d_q, :]  # (slot_len, k_b)
                    Jm_td += h_m_cir[:, d_q][:, None, None] * u_q[None, :, :]
                Jm_2d = np.vstack([F_keep @ Jm_td[r_i] for r_i in range(Nr)])
                cur_am = B_buf.T @ phi_am[pre_tap: pre_tap + L_buf]
                lhs_m = np.real(Jm_2d.conj().T @ Jm_2d) + 2.0 * sig2_g * np.diag(prec_buf)
                rhs_m = np.real(Jm_2d.conj().T @ rv2_keep) - 2.0 * sig2_g * prec_buf * cur_am
                dphi_m = np.clip(B_buf @ np.linalg.solve(lhs_m, rhs_m), -0.35, 0.35)
                phi_am[pre_tap: pre_tap + L_buf] += 0.6 * dphi_m

    y_cli_rf_est = np.exp(1j * phi_v_cur)[None, :] * (y1_est_despun + y2_est_despun)
    y_slot_clean = (y_buf - y_cli_rf_est)[:, pad: pad + slot_len].copy()
    return y_slot_clean, np.ones(slot_len, dtype=np.float64)


# =====================================================================
# 4. Blind DL Receiver (`R3`) & Arm Wrappers
# =====================================================================
def _extract_dl_symbols_fd(y_slot: np.ndarray, env: Dict[str, Any]) -> np.ndarray:
    Nr = env["Nr"]
    M_sym = env["M_sym"]
    L_sym = env["L_sym"]
    L_cp = env["L_cp"]
    N = env["N"]
    out = np.zeros((Nr, M_sym, N), dtype=np.complex128)
    for m in range(M_sym):
        seg = y_slot[:, m * L_sym + L_cp: (m + 1) * L_sym]
        if env["waveform"] == "OFDM":
            out[:, m, :] = np.fft.fft(seg, axis=-1) / math.sqrt(N)
        else:
            out[:, m, :] = seg @ env["U_wf"].T
    return out


def _blind_dl_r3_receiver(
    y_slot_in: np.ndarray,
    sample_w: np.ndarray,
    env: Dict[str, Any],
    info_bits: np.ndarray,
    irc_load: float = 0.15,
    n_r3: int = 4,
    true_data_for_diag: Optional[np.ndarray] = None,
    b1_hat: Optional[np.ndarray] = None,
    b2_hat: Optional[np.ndarray] = None,
    k_dct_skirt: int = 0,
    skirt_reg: float = 1.0,
) -> Dict[str, Any]:
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    Nr = env["Nr"]
    sc_dl = env["sc_dl"]
    sc_guard = env["sc_all_guard"]
    n_dl = len(sc_dl)

    frac_sym = np.array([
        max(float(np.mean(sample_w[m * L_sym + L_cp: (m + 1) * L_sym])), 0.5)
        for m in range(M_sym)
    ], dtype=np.float64)

    def _cancel_skirt_td(y_cur: np.ndarray, x_dl_rot_slot: Optional[np.ndarray], H_dl_unw: Optional[np.ndarray]) -> np.ndarray:
        if k_dct_skirt <= 0 or b1_hat is None or b2_hat is None:
            return y_cur
        B_sym, prec_sym = env["dct_bases_sym"][k_dct_skirt]
        y_out = y_cur.copy()
        use_dl_res = (x_dl_rot_slot is not None) and (H_dl_unw is not None)
        sc_fit = np.concatenate([sc_guard, sc_dl]) if use_dl_res else sc_guard

        for m in range(M_sym):
            i0 = m * L_sym + L_cp
            i1 = i0 + N
            w_m = sample_w[i0:i1]
            seg_y = y_cur[:, i0:i1] * w_m[None, :]
            Y_m = np.fft.fft(seg_y, axis=-1) / math.sqrt(N)
            if use_dl_res:
                Y_m = Y_m.copy()
                S_dl_full = np.zeros((Nr, N), dtype=np.complex128)
                S_dl_full[:, sc_dl] = H_dl_unw * x_dl_rot_slot[m][None, :]
                s_dl_td = (np.fft.ifft(S_dl_full, axis=-1) * math.sqrt(N)) * w_m[None, :]
                Y_m -= np.fft.fft(s_dl_td, axis=-1) / math.sqrt(N)

            b1_seg = b1_hat[:, i0:i1] * w_m[None, :]
            b2_seg = b2_hat[:, i0:i1] * w_m[None, :]
            if float(np.mean(np.abs(b1_seg) ** 2 + np.abs(b2_seg) ** 2)) < 1e-9:
                continue

            # Full complex Widely-Linear (`b_m`, `1j*b_m`, `conj(b_m)`, `1j*conj(b_m)`) skirt model (`Sol` item 1)!
            G1_re = b1_seg[:, None, :] * B_sym.T[None, :, :]
            G1_im = 1j * G1_re
            G2_re = b2_seg[:, None, :] * B_sym.T[None, :, :]
            G2_im = 1j * G2_re
            G_list = []
            for Gt in (G1_im, G1_re, G2_im, G2_re):
                Gf = (np.fft.fft(Gt, axis=-1) / math.sqrt(N))[:, :, sc_fit]
                G_list.append(Gf.transpose(0, 2, 1).reshape(Nr * len(sc_fit), k_dct_skirt))
            G_c = np.concatenate(G_list, axis=1)  # (Nr * len(sc_fit), 4 * k_dct_skirt)
            y_c = Y_m[:, sc_fit].reshape(-1)
            if use_dl_res:
                w_tone = np.concatenate([np.ones(len(sc_guard)), 0.4 * np.ones(len(sc_dl))])
                w_vec = np.tile(w_tone, Nr)
                G_c = G_c * np.sqrt(w_vec)[:, None]
                y_c = y_c * np.sqrt(w_vec)

            G_r = np.vstack([G_c.real, G_c.imag])
            y_r = np.concatenate([y_c.real, y_c.imag])
            sig2_g = max(float(np.mean(np.abs(Y_m[:, sc_guard]) ** 2)), 1e-6)
            # Stronger prior regularization on even/real amplitude-perturbation modes (`10x`) than odd phase modes (`1x`)
            reg_diag = sig2_g * float(skirt_reg) * np.concatenate([prec_sym, 10.0 * prec_sym, prec_sym, 10.0 * prec_sym])
            lhs = G_r.T @ G_r + np.diag(reg_diag)
            alpha = np.linalg.solve(lhs, G_r.T @ y_r)
            a1_i = alpha[0:k_dct_skirt]
            a1_r = alpha[k_dct_skirt: 2 * k_dct_skirt]
            a2_i = alpha[2 * k_dct_skirt: 3 * k_dct_skirt]
            a2_r = alpha[3 * k_dct_skirt: 4 * k_dct_skirt]
            skirt_td = (
                b1_hat[:, i0:i1] * ((B_sym @ a1_r) + 1j * (B_sym @ a1_i))[None, :]
                + b2_hat[:, i0:i1] * ((B_sym @ a2_r) + 1j * (B_sym @ a2_i))[None, :]
            )
            y_out[:, i0:i1] -= skirt_td * w_m[None, :]
        return y_out

    y_work = _cancel_skirt_td(y_slot_in, None, None)

    def _compute_whitened(y_td_cur: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        Y_fd = _extract_dl_symbols_fd(y_td_cur, env)
        G_obs = Y_fd[:, :, sc_guard].reshape(Nr, -1)
        R_emp = (G_obs @ G_obs.conj().T) / float(G_obs.shape[1])
        tr_mean = max(float(np.real(np.trace(R_emp))) / float(Nr), 1e-8)
        R_reg = (1.0 - irc_load) * R_emp + irc_load * tr_mean * np.eye(Nr, dtype=np.complex128)
        ev, eu = np.linalg.eigh(R_reg)
        ev = np.maximum(ev, 1e-9)
        W = (eu * (1.0 / np.sqrt(ev))[None, :]) @ eu.conj().T
        Yw = np.einsum("ij,jmk->imk", W, Y_fd[:, :, sc_dl])
        return Yw, W

    Yw_dl, W_irc = _compute_whitened(y_work)

    L_win_ch = 14
    d_grid = np.arange(L_win_ch, dtype=np.float64)[None, :]
    Psi_ch = np.exp(-1j * 2.0 * np.pi * sc_dl[:, None] * d_grid / float(N)) / math.sqrt(float(L_win_ch))
    gram_ch0 = Psi_ch.conj().T @ Psi_ch + 1.0 * float(L_win_ch) * np.eye(L_win_ch, dtype=np.complex128)

    def _est_h_base(Yw: np.ndarray, X_soft_all: Optional[np.ndarray], cpe_rot: np.ndarray) -> np.ndarray:
        if X_soft_all is None:
            H_ls = (Yw[:, 0, :] / frac_sym[0]) * np.conj(env["x_dmrs_dl"])[None, :]
            coef = np.linalg.solve(gram_ch0, Psi_ch.conj().T @ H_ls.T)
            return (Psi_ch @ coef).T
        Yw_norm = Yw / frac_sym[None, :, None]
        Yw_derot = Yw_norm * np.exp(-1j * cpe_rot)[None, :, None]
        num = np.sum(np.conj(X_soft_all)[None, :, :] * (frac_sym[None, :, None] ** 2) * Yw_derot, axis=1)
        den = np.sum((frac_sym[:, None] ** 2) * (np.abs(X_soft_all) ** 2), axis=0) + 1.0
        H_mrc = num / np.maximum(den[None, :], 1e-6)
        gram_r = Psi_ch.conj().T @ Psi_ch + (1.0 / max(float(np.mean(den)), 1.0)) * float(L_win_ch) * np.eye(L_win_ch)
        coef = np.linalg.solve(gram_r, Psi_ch.conj().T @ H_mrc.T)
        return (Psi_ch @ coef).T

    H_base = _est_h_base(Yw_dl, None, np.zeros(M_sym))
    cpe_hat = np.zeros(M_sym, dtype=np.float64)

    p_idx = env["ptrs_rel"]
    d_idx = env["data_rel"]
    for m in range(1, M_sym):
        ref_p = (frac_sym[m] * H_base[:, p_idx]) * env["x_ptrs_dl"][m][None, :]
        cpe_hat[m] = float(np.angle(np.sum(np.conj(ref_p) * Yw_dl[:, m, p_idx])))

    x_soft_data = np.zeros((M_sym - 1, len(d_idx)), dtype=np.complex128)
    v_soft_data = np.ones((M_sym - 1, len(d_idx)), dtype=np.float64)
    dec_res = None

    for r3_it in range(n_r3 + 1):
        Yw_eq = Yw_dl.copy()
        llrs_list = []
        for m in range(1, M_sym):
            f_m = frac_sym[m]
            i0 = m * L_sym + L_cp
            w_m = sample_w[i0:i0 + N]
            if f_m < 0.999 and r3_it > 0:
                X_m_full = np.zeros(N, dtype=np.complex128)
                X_m_full[sc_dl[p_idx]] = env["x_ptrs_dl"][m]
                X_m_full[sc_dl[d_idx]] = x_soft_data[m - 1]
                for r in range(Nr):
                    S_r = np.zeros(N, dtype=np.complex128)
                    S_r[sc_dl] = H_base[r] * X_m_full[sc_dl] * cmath_exp_fast(cpe_hat[m])
                    s_td_r = np.fft.ifft(S_r) * math.sqrt(N)
                    ici_fd = (np.fft.fft((w_m - f_m) * s_td_r) / math.sqrt(N))[sc_dl]
                    Yw_eq[r, m, :] -= ici_fd

            mean_rem_v = float(np.mean(v_soft_data[m - 1])) if r3_it > 0 else 1.0
            h_pow_mean = float(np.mean(np.sum(np.abs(H_base) ** 2, axis=0)))
            blank_ici_var = f_m * (1.0 - f_m) * mean_rem_v * h_pow_mean * (len(sc_dl) / float(N))

            H_eff_m = f_m * H_base[:, d_idx]
            h_norm2 = np.maximum(np.sum(np.abs(H_eff_m) ** 2, axis=0), 1e-8)
            y_m = Yw_eq[:, m, d_idx] * cmath_exp_fast(-cpe_hat[m])
            mu_hat = np.sum(np.conj(H_eff_m) * y_m, axis=0) / h_norm2
            eff_noise_v = (f_m + blank_ici_var) / h_norm2
            llrs_list.append(tb.qam_demap_llr(mu_hat, eff_noise_v, mod_order=16))

        llr_all = np.concatenate(llrs_list)
        dec_res = env["codec"].decode_frame(llr_all, info_true=info_bits, maxiter=35)
        if dec_res["decode_ok"] or r3_it == n_r3:
            break

        if true_data_for_diag is not None:
            x_soft_data = true_data_for_diag.copy()
            v_soft_data = np.full_like(v_soft_data, 1e-4)
        else:
            m_s, v_s = tb.qam_soft_moments(dec_res["app_llr"], mod_order=16)
            x_soft_data = m_s.reshape(M_sym - 1, len(d_idx))
            v_soft_data = v_s.reshape(M_sym - 1, len(d_idx))

        X_soft_slot = np.zeros((M_sym, n_dl), dtype=np.complex128)
        X_soft_slot[0] = env["x_dmrs_dl"]
        for m in range(1, M_sym):
            X_soft_slot[m, p_idx] = env["x_ptrs_dl"][m]
            X_soft_slot[m, d_idx] = x_soft_data[m - 1]

        if k_dct_skirt > 0 and b1_hat is not None:
            W_prev_inv = np.linalg.inv(W_irc)
            H_unw = W_prev_inv @ H_base
            X_rot = X_soft_slot * np.exp(1j * cpe_hat)[:, None]
            y_work = _cancel_skirt_td(y_slot_in, X_rot, H_unw)
            Yw_dl, W_irc = _compute_whitened(y_work)
            # Map `H_base` into updated `W_irc` coordinate frame BEFORE phase update (`Sol` item 5)!
            H_base = (W_irc @ W_prev_inv) @ H_base

        for m in range(1, M_sym):
            ref_m = (frac_sym[m] * H_base) * X_soft_slot[m][None, :]
            cpe_hat[m] = float(np.angle(np.sum(np.conj(ref_m) * Yw_dl[:, m, :])))
        H_base = _est_h_base(Yw_dl, X_soft_slot, cpe_hat)

    ber_val = float(np.mean(dec_res["info_hat"] != info_bits))
    return dict(frame_err=float(dec_res["frame_err"]), ber=ber_val)


def run_p1_steelman_arm(
    arm_id: str,
    hyper: Dict[str, Any],
    frame: Dict[str, Any],
    env: Dict[str, Any],
    use_clean: bool = False,
    diag_true_data: bool = False,
    return_tune_loss: bool = False,
) -> float:
    y_buf = frame["y_clean"] if use_clean else frame["y_imp"]
    pad = env["pad"]
    slot_len = env["M_sym"] * env["L_sym"]
    td_diag = frame["x_data_true"] if diag_true_data else None
    irc_load = float(hyper.get("irc_load", 0.10))

    if arm_id == "S1_IRC":
        y_slot = y_buf[:, pad: pad + slot_len]
        sw = np.ones(slot_len, dtype=np.float64)
        res = _blind_dl_r3_receiver(y_slot, sw, env, frame["info_bits"], irc_load=irc_load, true_data_for_diag=td_diag)
        return res["frame_err"] + (0.05 * res["ber"] if return_tune_loss else 0.0)

    dn1_hat = estimate_subband_timing_cp_ml(y_buf, env["sc_u1"], pad=pad, N=env["N"], L_cp=env["L_cp"])
    dn2_hat = estimate_subband_timing_cp_ml(y_buf, env["sc_u2"], pad=pad, N=env["N"], L_cp=env["L_cp"])

    if arm_id == "S2_VdB_ShiftFFT":
        y_slot, _, _, sw = masked_joint_shiftfft_ls(y_buf, dn1_hat, dn2_hat, env)
        res = _blind_dl_r3_receiver(y_slot, sw, env, frame["info_bits"], irc_load=irc_load, true_data_for_diag=td_diag)
        return res["frame_err"] + (0.05 * res["ber"] if return_tune_loss else 0.0)

    if arm_id == "S3_Joint_WL_Wiener":
        y_slot, b1_h, b2_h, sw = masked_joint_shiftfft_ls(y_buf, dn1_hat, dn2_hat, env)
        res = _blind_dl_r3_receiver(
            y_slot, sw, env, frame["info_bits"],
            irc_load=irc_load,
            true_data_for_diag=td_diag,
            b1_hat=b1_h,
            b2_hat=b2_h,
            k_dct_skirt=int(hyper.get("k_dct", 32)),
            skirt_reg=float(hyper.get("skirt_reg", 1.0)),
        )
        return res["frame_err"] + (0.05 * res["ber"] if return_tune_loss else 0.0)

    if arm_id == "S4_StrongFirst_SIC":
        y_slot, sw = noncommutative_physical_cli_cancel(
            y_buf, dn1_hat, dn2_hat, env, gifted_phases=None, k_dct_blind=int(hyper.get("k_dct_buf", 128))
        )
        res = _blind_dl_r3_receiver(y_slot, sw, env, frame["info_bits"], irc_load=irc_load, true_data_for_diag=td_diag)
        return res["frame_err"] + (0.05 * res["ber"] if return_tune_loss else 0.0)

    raise ValueError(f"Unknown arm_id={arm_id!r}")


def run_p1_upper_bound(frame: Dict[str, Any], env: Dict[str, Any], irc_load: float, use_clean: bool = False) -> float:
    y_buf = frame["y_clean"] if use_clean else frame["y_imp"]
    pad = env["pad"]
    dn1_hat = estimate_subband_timing_cp_ml(y_buf, env["sc_u1"], pad=pad, N=env["N"], L_cp=env["L_cp"])
    dn2_hat = estimate_subband_timing_cp_ml(y_buf, env["sc_u2"], pad=pad, N=env["N"], L_cp=env["L_cp"])

    y_slot, sw = noncommutative_physical_cli_cancel(
        y_buf, dn1_hat, dn2_hat, env,
        gifted_phases=(frame["phi_v_buf"], frame["phi_a1_tx"], frame["phi_a2_tx"]),
        n_outer_iter=3,
    )
    res = _blind_dl_r3_receiver(y_slot, sw, env, frame["info_bits"], irc_load=irc_load, true_data_for_diag=None)
    return res["frame_err"]


# =====================================================================
# 5. R1 Tuning & Parallel Batch Execution
# =====================================================================
_WORKER_ENV: Optional[Dict[str, Any]] = None


def _init_worker(waveform: str) -> None:
    global _WORKER_ENV
    _WORKER_ENV = build_p1_env(waveform=waveform)


def _tune_task(args: Tuple[int, float, List[Tuple[str, Dict[str, Any]]]]) -> List[float]:
    f_seed, snr_db, cand_list = args
    assert _WORKER_ENV is not None
    fr = generate_p1_frame(_WORKER_ENV, snr_db=snr_db, frame_seed=f_seed)
    return [run_p1_steelman_arm(aid, hyp, fr, _WORKER_ENV, use_clean=False, return_tune_loss=True) for (aid, hyp) in cand_list]


def _eval_task(args: Tuple[int, float, str, Dict[str, Any]]) -> Dict[str, float]:
    f_seed, snr_db, best_arm, best_hyp = args
    assert _WORKER_ENV is not None
    fr = generate_p1_frame(_WORKER_ENV, snr_db=snr_db, frame_seed=f_seed)
    irc_l = float(best_hyp.get("irc_load", 0.10))
    s_imp = run_p1_steelman_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False, diag_true_data=False)
    s4_fe = (
        s_imp
        if best_arm == "S4_StrongFirst_SIC"
        else run_p1_steelman_arm("S4_StrongFirst_SIC", {"irc_load": irc_l, "k_dct_buf": 1024}, fr, _WORKER_ENV, use_clean=False)
    )
    return dict(
        U_imp=run_p1_upper_bound(fr, _WORKER_ENV, irc_load=irc_l, use_clean=False),
        S_imp=s_imp,
        S4_same_fe_imp=s4_fe,
        C_clean_S=run_p1_steelman_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=True, diag_true_data=False),
        U_clean=run_p1_upper_bound(fr, _WORKER_ENV, irc_load=irc_l, use_clean=True),
        D_true_data=run_p1_steelman_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False, diag_true_data=True),
    )


def execute_p1_suite(
    waveform: str,
    snr_grid: Sequence[float],
    n_tune: int,
    n_eval: int,
    workers: int,
    seed_tune_base: int = 20273000,
    seed_eval_base: int = 20278000,
) -> Dict[str, Any]:
    t0 = time.time()
    L_buf_full = 6 * 274
    cand_list: List[Tuple[str, Dict[str, Any]]] = [
        ("S1_IRC", {"irc_load": 0.05}),
        ("S2_VdB_ShiftFFT", {"irc_load": 0.10}),
        ("S3_Joint_WL_Wiener", {"irc_load": 0.10, "k_dct": 16, "skirt_reg": 0.5}),
        ("S3_Joint_WL_Wiener", {"irc_load": 0.10, "k_dct": 32, "skirt_reg": 0.5}),
        ("S3_Joint_WL_Wiener", {"irc_load": 0.10, "k_dct": 64, "skirt_reg": 1.0}),
        ("S3_Joint_WL_Wiener", {"irc_load": 0.10, "k_dct": 128, "skirt_reg": 1.0}),
        ("S3_Joint_WL_Wiener", {"irc_load": 0.10, "k_dct": 192, "skirt_reg": 2.0}),
        ("S4_StrongFirst_SIC", {"irc_load": 0.10, "k_dct_buf": 128}),
        ("S4_StrongFirst_SIC", {"irc_load": 0.10, "k_dct_buf": 512}),
        ("S4_StrongFirst_SIC", {"irc_load": 0.10, "k_dct_buf": 1024}),
        ("S4_StrongFirst_SIC", {"irc_load": 0.10, "k_dct_buf": L_buf_full}),
    ]
    tune_snrs = [14.0, 18.0]

    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(waveform,)) as ex:
        tune_jobs = []
        for s_i, snr in enumerate(tune_snrs):
            for f_i in range(n_tune):
                tune_jobs.append((seed_tune_base + s_i * 1000 + f_i, snr, cand_list))
        tune_mat = np.array(list(ex.map(_tune_task, tune_jobs)), dtype=np.float64)
        mean_tune = np.mean(tune_mat, axis=0)
        best_idx = int(np.argmin(mean_tune))
        best_arm, best_hyp = cand_list[best_idx]

        arms = ("U_imp", "S_imp", "C_clean_S", "U_clean", "D_true_data")
        err_mats = {a: np.zeros((len(snr_grid), n_eval), dtype=np.float64) for a in arms}
        s4_mat = np.zeros((len(snr_grid), n_eval), dtype=np.float64)
        for s_i, snr in enumerate(snr_grid):
            eval_jobs = [
                (seed_eval_base + s_i * 10000 + f_i, float(snr), best_arm, best_hyp)
                for f_i in range(n_eval)
            ]
            res_list = list(ex.map(_eval_task, eval_jobs))
            for f_i, r_dict in enumerate(res_list):
                for a in arms:
                    err_mats[a][s_i, f_i] = r_dict[a]
                s4_mat[s_i, f_i] = r_dict["S4_same_fe_imp"]

    verdict = r27.evaluate_r27_criterion_v2(snr_grid=snr_grid, err_matrix_by_arm=err_mats)
    verdict["fer_S4_same_frontend_imp"] = [float(np.mean(s4_mat[i])) for i in range(len(snr_grid))]
    return dict(
        waveform=waveform,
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
    ap.add_argument("--run-afdm-scope", action="store_true")
    ap.add_argument("--seed-base", type=int, default=20310000)
    ap.add_argument("--out", type=str, default=str(SCRIPT_DIR / "p1_out.json"))
    args = ap.parse_args()

    snr_grid = [6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0]
    n_eval = 16 if args.smoke else int(args.n_eval)
    n_tune = 8 if args.smoke else int(args.n_tune)
    workers = min(max(int(args.workers), 1), 16)

    # Strictly disjoint tune vs eval namespaces on unseen `seed_base` (`Sol` item 4)!
    s_tune = 20270100 if args.smoke else int(args.seed_base) + 3000
    s_eval = 20270600 if args.smoke else int(args.seed_base) + 8000

    primary = execute_p1_suite(
        waveform="OFDM",
        snr_grid=snr_grid,
        n_tune=n_tune,
        n_eval=n_eval,
        workers=workers,
        seed_tune_base=s_tune,
        seed_eval_base=s_eval,
    )
    scope = {}
    if args.run_afdm_scope and not args.smoke:
        scope["AFDM"] = execute_p1_suite(
            waveform="AFDM",
            snr_grid=snr_grid,
            n_tune=n_tune,
            n_eval=120,
            workers=workers,
            seed_tune_base=20373000,
            seed_eval_base=20378000,
        )

    cfg = dict(
        probe_id="P1_FR2_2_60GHz_SBFD_UE_CLI",
        fc_ghz=60.0,
        scs_khz=120.0,
        N_fft=256,
        L_cp=18,
        M_sym=4,
        pad_samples=274,
        Nr=2,
        inr_db=40.0,
        dn1_true=34,
        dn2_true=44,
        pn_ue_model="3GPP_TR_38.803_Table_6.1.10.1-3_scaled_60GHz",
        pn_bs_model="3GPP_TR_38.803_6.1.11.2_Model2_scaled_60GHz",
        snr_grid=snr_grid,
        n_tune=n_tune,
        n_eval=n_eval,
        workers=workers,
        smoke=bool(args.smoke),
    )
    doc = r27.save_r27_json(Path(args.out), config=cfg, payload=dict(primary_ofdm=primary, scope_readouts=scope))
    v = doc["primary_ofdm"]["verdict"]
    print(f"[P1] mode={v['readout_mode']} HIT={v['hit']} cat={v['death_category']} R1={primary['r1_selected_arm']} tune={primary['r1_tune_scores']}")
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
