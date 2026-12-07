#!/usr/bin/env python3
"""
Round-27 Probe P6 (Batch 2): FR2 29.55 GHz (Band n257, 60 kHz SCS) Multi-Neighbor-Cell
Low-Altitude Aerial UAV (`K_UAV = 4`, 3GPP TR 36.777 LoS + Ground Reflection `Q = 3` Taps)
Asynchronous Zero-Guard-Band Full-Rank Uplink Interference into `Nr = 4` Ground gNB.

Standards & Literature Basis:
  - 3GPP TR 36.777 §6.1 & Annex B Table B.1-1/B.1-2: Aerial UE ~100% LoS probability to
    neighbor gNBs at `h = 80-120 m`, arriving `+36 dB` stronger than street-canyon NLOS
    ground user `UE-W`, with dominant LoS + ground-reflected rays;
  - 3GPP TS 38.101-2 (`Band n257` 29.55 GHz, `60 kHz` SCS, `L_CP = 18`);
  - 3GPP TS 38.211 §6.3.1.6: Zero intra-carrier guard band between adjacent PRBs;
  - 3GPP TR 38.803 §6.1.10.1 Table 6.1.10.1-1 (`29.55 GHz` UE/UAV PLL) & §6.1.11.2 Model 2 (`gNB` PLL);
  - Samara, Syrjala, Hamila & Valkama, IEEE ISCCSP 2014 (`doi:10.1109/ISCCSP.2014.6877884`);
  - Ouakouak, Zegrar & Arslan, IEEE WCL 2025 (`doi:10.1109/lwc.2025.3580585`).

Structural Contrast to `P3` (`Nr = 1` single satellite feed, `2:1` underdetermined):
  - Here `Nr = 4` receive antennas provide `8` real observations per sample vs `4` UAV TX
    phase variables (`2:1` overdetermined!), while `K_UAV = 4 = Nr` spans ALL `4` spatial
    dimensions (`eliminating X4 linear spatial nulling`).
  - Includes `S4_BlindSubbandSVD_SpatialDemix_PhasePeel`: extracts each foreign UAV's dominant
    spatial eigenvector from its `3 PRB` subband (`zero foreign DMRS needed!`), forms `4x4`
    spatial demixing `W = H_UAV^{-1}`, slices uncoded `16-QAM` symbols (`pi/2` phase ambiguity
    cancels identically in `s_hat * exp(j * phi_hat)`!), smooths instantaneous phase `angle(u_m / s_hat_m)`
    with matched `TR 38.803` Wiener filter, and subtracts all 4 UAVs across the entire band!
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


def build_p6_env() -> Dict[str, Any]:
    N = 256
    L_cp = 18
    L_sym = N + L_cp  # 274
    M_sym = 4
    pad = L_sym
    L_buf = (M_sym + 2) * L_sym  # 1644
    slot_len = M_sym * L_sym     # 1096
    fs_hz = N * 60.0e3           # 15.36 MHz

    sc_outer_guard = np.concatenate([np.arange(0, 20), np.arange(236, 256)]).astype(np.int64)
    sc_uavs = [
        np.arange(20, 56, dtype=np.int64),    # UAV 0: 3 PRB = 36 tones
        np.arange(56, 92, dtype=np.int64),    # UAV 1: 3 PRB = 36 tones (adjacent to weak!)
        np.arange(164, 200, dtype=np.int64),  # UAV 2: 3 PRB = 36 tones (adjacent to weak!)
        np.arange(200, 236, dtype=np.int64),  # UAV 3: 3 PRB = 36 tones
    ]
    sc_weak = np.arange(92, 164, dtype=np.int64)  # 6 PRB = 72 tones (ground UE-W)

    ptrs_rel = np.arange(6, len(sc_weak), 24, dtype=np.int64)  # 3 PT-RS/sym
    data_rel = np.setdiff1d(np.arange(len(sc_weak), dtype=np.int64), ptrs_rel)  # 69 data/sym -> 207 REs = 828 bits
    codec = r27.FrameLDPCCodec(n_coded_bits=(M_sym - 1) * len(data_rel) * 4, max_cb_bits=1296, seed=20260726)

    pn_ue = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name="TABLE_61101_1", fc_ghz=29.55, n_fft_pn=65536)
    pn_bs = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name="BS_MODEL2", fc_ghz=29.55, n_fft_pn=65536)

    # Matched Wiener smoother matrix on `L_buf = 1644` for `S4` instantaneous phase peeling
    B_w512, prec_w512 = r27.build_matched_dct_wiener_basis(L_buf, 512, pn_ue, prior_scale=1.0)
    B_sym32, prec_sym32 = r27.build_matched_dct_wiener_basis(N, 32, pn_ue, prior_scale=1.0)

    rng_p = np.random.default_rng(20270611)
    qpsk_pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128) / math.sqrt(2.0)
    x_dmrs_w = qpsk_pts[rng_p.integers(0, 4, size=len(sc_weak))]
    x_ptrs_w = qpsk_pts[rng_p.integers(0, 4, size=(M_sym, len(ptrs_rel)))]

    bits16 = np.array([[(i >> b) & 1 for b in (3, 2, 1, 0)] for i in range(16)], dtype=np.int64)
    const_16qam = tb.qam_map(bits16.ravel(), mod_order=16)

    # Non-weak unitary DFT submatrix on `slot_len = 1096` (`excludes [92..163] + 4-tone skirt`)
    keep_f_slot = np.ones(slot_len, dtype=bool)
    keep_f_slot[int(math.floor(88.0 * slot_len / float(N))): int(math.ceil(168.0 * slot_len / float(N)))] = False
    k_keep = np.nonzero(keep_f_slot)[0].astype(np.float64)
    t_grid = np.arange(slot_len, dtype=np.float64)
    F_keep_slot = np.exp(-1j * 2.0 * math.pi * k_keep[:, None] * t_grid[None, :] / float(slot_len)) / math.sqrt(float(slot_len))

    return dict(
        N=N,
        L_cp=L_cp,
        L_sym=L_sym,
        M_sym=M_sym,
        pad=pad,
        L_buf=L_buf,
        slot_len=slot_len,
        M_stream=M_sym + 4,
        Nr=4,
        K_uav=4,
        dn_uavs_true=[22, 30, 38, 46],
        inr_db=36.0,
        sc_outer_guard=sc_outer_guard,
        sc_uavs=sc_uavs,
        sc_weak=sc_weak,
        ptrs_rel=ptrs_rel,
        data_rel=data_rel,
        codec=codec,
        pn_ue=pn_ue,
        pn_bs=pn_bs,
        B_w512=B_w512,
        prec_w512=prec_w512,
        B_sym32=B_sym32,
        prec_sym32=prec_sym32,
        x_dmrs_w=x_dmrs_w,
        x_ptrs_w=x_ptrs_w,
        const_16qam=const_16qam,
        F_keep_slot=F_keep_slot,
    )


def _conv_simo(s_1d: np.ndarray, delays: Sequence[int], gains: np.ndarray) -> np.ndarray:
    Nr, Q = gains.shape
    L = len(s_1d)
    out = np.zeros((Nr, L), dtype=np.complex128)
    for q in range(Q):
        d = int(delays[q])
        if d == 0:
            out += gains[:, q: q + 1] * s_1d[None, :]
        else:
            out[:, d:] += gains[:, q: q + 1] * s_1d[:-d][None, :]
    return out


def generate_p6_frame(env: Dict[str, Any], snr_db: float, frame_seed: int) -> Dict[str, Any]:
    rng = np.random.default_rng(frame_seed)
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_stream = env["M_stream"]
    L_buf = env["L_buf"]
    Nr = env["Nr"]
    K_uav = env["K_uav"]
    sc_weak = env["sc_weak"]

    # 1) Ground weak user `UE-W` coded `16-QAM` (`symbols 2..5` in `8`-symbol stream)
    info_bits, coded_bits = env["codec"].encode_frame(rng)
    x_w_data = tb.qam_map(coded_bits, mod_order=16).reshape(env["M_sym"] - 1, len(env["data_rel"]))

    X_w_stream = np.zeros((M_stream, N), dtype=np.complex128)
    for m in (0, 1, 6, 7):
        X_w_stream[m, sc_weak] = tb.qam_map(rng.integers(0, 2, size=len(sc_weak) * 4, dtype=np.int64), mod_order=16)
    X_w_stream[2, sc_weak] = env["x_dmrs_w"]
    for m_rel in range(1, env["M_sym"]):
        X_w_stream[2 + m_rel, sc_weak[env["ptrs_rel"]]] = env["x_ptrs_w"][m_rel]
        X_w_stream[2 + m_rel, sc_weak[env["data_rel"]]] = x_w_data[m_rel - 1]
    s_w_1d = np.concatenate([
        tb.add_cpp_prefix(np.fft.ifft(X_w_stream[m]) * math.sqrt(N), L_cp, c1=0.0)
        for m in range(M_stream)
    ])

    # 2) `K_UAV = 4` foreign neighbor-cell UAVs (`zero foreign pilot prior!`)
    amp_uav = 10.0 ** (float(env["inr_db"]) / 20.0)
    s_uav_streams = []
    for u_i in range(K_uav):
        sc_u = env["sc_uavs"][u_i]
        blks = []
        for _ in range(M_stream):
            Xu = np.zeros(N, dtype=np.complex128)
            Xu[sc_u] = amp_uav * tb.qam_map(rng.integers(0, 2, size=len(sc_u) * 4, dtype=np.int64), mod_order=16)
            blks.append(tb.add_cpp_prefix(np.fft.ifft(Xu) * math.sqrt(N), L_cp, c1=0.0))
        s_uav_streams.append(np.concatenate(blks))

    # 3) Channels (`UE-W` 4-tap NLOS Rayleigh + `4` UAVs with distinct LoS steering angles + 2 ground/roof reflections)
    delays_w = [0, 2, 5, 9]
    pdp_w = np.array([0.45, 0.28, 0.17, 0.10], dtype=np.float64)
    gains_w = (rng.standard_normal((Nr, 4)) + 1j * rng.standard_normal((Nr, 4))) * np.sqrt(pdp_w[None, :] / 2.0)

    # Distinct elevation/azimuth spatial frequencies for the 4 neighbor-cell UAVs + random per-frame angular jitter
    base_sin = np.array([-0.68, -0.22, 0.25, 0.72], dtype=np.float64) + rng.uniform(-0.08, 0.08, size=K_uav)
    ant_idx = np.arange(Nr, dtype=np.float64)[:, None]
    delays_uav = [0, 2, 5]
    pdp_uav = np.array([0.75, 0.15, 0.10], dtype=np.float64)  # TR 36.777 UMi-AV K-factor ~ 4.8 dB (75% LoS + 25% ground/roof scatter)
    gains_uavs = []
    for u_i in range(K_uav):
        a_los = np.exp(1j * math.pi * ant_idx[:, 0] * base_sin[u_i]) * np.exp(1j * rng.uniform(0.0, 2.0 * math.pi))
        g_scat = (rng.standard_normal((Nr, 2)) + 1j * rng.standard_normal((Nr, 2))) / math.sqrt(2.0)
        g_u = np.column_stack([a_los * math.sqrt(pdp_uav[0]), g_scat[:, 0] * math.sqrt(pdp_uav[1]), g_scat[:, 1] * math.sqrt(pdp_uav[2])])
        gains_uavs.append(g_u)

    # 4) Independent LOs (`always consuming identical RNG draws`)
    L_tot = len(s_w_1d)
    phi_w = r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True)
    phi_bs = r27.sample_pn_trajectory(rng, env["pn_bs"], L_tot, enabled=True)
    phi_uavs = [r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True) for _ in range(K_uav)]

    buf_start = L_sym
    y_w_rf = _conv_simo(s_w_1d * np.exp(1j * phi_w), delays_w, gains_w)[:, buf_start: buf_start + L_buf]

    y_uav_imp_rf = np.zeros((Nr, L_buf), dtype=np.complex128)
    y_uav_nopn_rf = np.zeros((Nr, L_buf), dtype=np.complex128)
    for u_i in range(K_uav):
        dn_u = int(env["dn_uavs_true"][u_i])
        f_imp = _conv_simo(s_uav_streams[u_i] * np.exp(1j * phi_uavs[u_i]), delays_uav, gains_uavs[u_i])
        f_nopn = _conv_simo(s_uav_streams[u_i], delays_uav, gains_uavs[u_i])
        y_uav_imp_rf += f_imp[:, buf_start + dn_u: buf_start + dn_u + L_buf]
        y_uav_nopn_rf += f_nopn[:, buf_start + dn_u: buf_start + dn_u + L_buf]

    rot_bs = np.exp(1j * phi_bs[buf_start: buf_start + L_buf])[None, :]
    sigma2 = 10.0 ** (-float(snr_db) / 10.0)
    w_buf = math.sqrt(sigma2 / 2.0) * (rng.standard_normal((Nr, L_buf)) + 1j * rng.standard_normal((Nr, L_buf)))

    return dict(
        info_bits=info_bits,
        x_w_true=x_w_data,
        y_imp_buf=rot_bs * (y_w_rf + y_uav_imp_rf) + w_buf,
        # Single-factor `C`: disable phase noise on the UAV interference path ONLY, preserving `UE-W` + `BS` PN on desired signal!
        y_clean_buf=rot_bs * y_w_rf + y_uav_nopn_rf + w_buf,
        phi_bs_buf=phi_bs[buf_start: buf_start + L_buf],
        phi_uavs_tx_stream=phi_uavs,  # TX coordinates; `U` maps via blind `van de Beek` candidate timing!
    )


# =====================================================================
# 3. Four-Arm Canceller Frontends (`S1..S4` & Gifted-Phase `U`)
# =====================================================================
def _bandpass_buf_uav(y_buf: np.ndarray, sc_sub: np.ndarray, N: int) -> np.ndarray:
    L_b = y_buf.shape[1]
    F = np.fft.fft(y_buf, axis=-1)
    mask = np.zeros(L_b, dtype=bool)
    lo = int(math.floor(float(sc_sub[0]) * L_b / float(N)))
    hi = int(math.ceil(float(sc_sub[-1] + 1) * L_b / float(N)))
    mask[max(lo, 0): min(hi, L_b)] = True
    F[:, ~mask] = 0.0
    return np.fft.ifft(F, axis=-1)


def _vdb_uav_timings(y_buf: np.ndarray, env: Dict[str, Any]) -> List[int]:
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    cp_sub = np.arange(6, L_cp, dtype=np.int64)
    dns = []
    for sc_u in env["sc_uavs"]:
        y_sub = _bandpass_buf_uav(y_buf, sc_u, N)
        best_d = 0
        best_v = -1e30
        for dn in range(0, 62):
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
            val = abs(corr) / den
            if val > best_v:
                best_v = val
                best_d = dn
        # Step back `3` samples inside the `18`-sample CP plateau so `[b0+L_cp : b0+L_sym]` never wraps into next symbol under `delays=[0,2,5]`!
        dns.append(max(int(best_d) - 3, 0))
    return dns


def _estimate_blind_uav_tone_vectors(y_buf: np.ndarray, dns: Sequence[int], env: Dict[str, Any]) -> List[np.ndarray]:
    """
    Estimates per-tone unit-norm spatial signature `h_hat_u(k) in C^Nr` (`shape (len(sc_u), Nr)`)
    for each UAV `u_i` completely blindly from the top eigenvector of the `4`-symbol sample covariance
    on `sc_u`, smoothed across `L_tap = 6` delay taps!
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    L_buf = y_buf.shape[1]
    Nr = env["Nr"]
    out_h = []
    for u_i, sc_u in enumerate(env["sc_uavs"]):
        dn = int(dns[u_i])
        F_list = []
        for m_rel in range(0, env["M_sym"]):
            b0 = pad + m_rel * L_sym - dn
            if 0 <= b0 and b0 + L_sym <= L_buf:
                F = np.fft.fft(y_buf[:, b0 + L_cp: b0 + L_sym], axis=-1) / math.sqrt(N)
                F_list.append(F[:, sc_u])  # (Nr, 36)
        F_stack = np.stack(F_list, axis=0)  # (M_valid, Nr, 36)
        H_u = np.zeros((len(sc_u), Nr), dtype=np.complex128)
        for k_i in range(len(sc_u)):
            Z_k = F_stack[:, :, k_i].T  # (Nr, M_valid)
            R_k = Z_k @ Z_k.conj().T
            _, vs = np.linalg.eigh(R_k)
            v0 = vs[:, -1]
            if k_i > 0:
                ang_s = np.angle(np.vdot(H_u[k_i - 1], v0))
                v0 = v0 * complex(math.cos(-ang_s), math.sin(-ang_s))
            H_u[k_i] = v0
        out_h.append(H_u)
    return out_h


def _async_shiftfft_4uav(y_buf: np.ndarray, dns: Sequence[int], env: Dict[str, Any]) -> Tuple[np.ndarray, np.ndarray]:
    """
    `S2`: Joint 4-UAV Space-Time `ShiftFFT` in `C^{Nr * L_buf}` (`720` space-time columns in `4,800`
    dimensions -> preserves `85%` of `UE-W` degrees of freedom, zero single-antenna pigeonhole collapse!).
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    slot_len = env["slot_len"]
    L_buf = y_buf.shape[1]
    Nr = env["Nr"]

    tr = np.zeros(L_buf, dtype=bool)
    for dn in dns:
        for m_rel in range(-1, env["M_sym"] + 2):
            b0 = pad + m_rel * L_sym - int(dn)
            ts0 = max(b0 - 4, 0)
            ts1 = min(b0 + 9, L_buf)
            if ts1 > ts0:
                tr[ts0:ts1] = True

    w_full = (~tr).astype(np.float64)
    w_slot = w_full[pad: pad + slot_len].copy()
    roi = np.zeros(L_buf, dtype=bool)
    roi[max(pad + 12, 0): min(pad + slot_len + 200, L_buf)] = True
    keep = roi & (~tr)
    keep_idx = np.nonzero(keep)[0]
    n_keep = len(keep_idx)

    H_uavs = _estimate_blind_uav_tone_vectors(y_buf, dns, env)
    t_g = np.arange(N, dtype=np.float64)[:, None]
    st_cols_keep = []
    st_cols_slot = []
    t_slot_idx = np.arange(pad, pad + slot_len, dtype=np.int64)

    for u_i, sc_u in enumerate(env["sc_uavs"]):
        dn = int(dns[u_i])
        H_u = H_uavs[u_i]  # (36, Nr)
        Eu = np.exp(1j * 2.0 * np.pi * t_g * sc_u[None, :] / float(N)) / math.sqrt(float(N))
        for m_rel in range(0, env["M_sym"] + 1):
            b0 = pad + m_rel * L_sym - dn
            s0 = max(b0 + 9, 0)
            e0 = min(b0 + L_sym - 4, L_buf)
            if e0 <= pad or s0 >= pad + slot_len + 200 or (e0 - s0) < 48:
                continue
            B_t = np.zeros((L_buf, len(sc_u)), dtype=np.complex128)
            B_t[s0:e0, :] = Eu[(np.arange(s0, e0) - (b0 + L_cp)) % N, :]
            Bk = B_t[keep_idx, :]  # (n_keep, 36)
            Bs = B_t[t_slot_idx, :] * w_slot[:, None]  # (slot_len, 36)
            # Space-time Kronecker product per tone `k`: `H_u[k, r] * B_t[t, k]` -> shape `(Nr * L, 36)`
            st_k = (H_u.T[:, None, :] * Bk[None, :, :]).reshape(Nr * n_keep, len(sc_u))
            st_s = (H_u.T[:, None, :] * Bs[None, :, :]).reshape(Nr * slot_len, len(sc_u))
            st_cols_keep.append(st_k)
            st_cols_slot.append(st_s)

    if not st_cols_keep:
        return y_buf[:, pad: pad + slot_len] * w_slot[None, :], w_slot
    Ak = np.hstack(st_cols_keep)
    As = np.hstack(st_cols_slot)
    yk = y_buf[:, keep_idx].reshape(-1)
    gram = Ak.conj().T @ Ak + 1e-6 * np.eye(Ak.shape[1], dtype=np.complex128)
    coef = np.linalg.solve(gram, Ak.conj().T @ yk)
    y_fit_slot = (As @ coef).reshape(Nr, slot_len)
    return y_buf[:, pad: pad + slot_len] * w_slot[None, :] - y_fit_slot, w_slot


def _mimo_wl_skirt_wiener(y_buf: np.ndarray, dns: Sequence[int], env: Dict[str, Any], reg: float = 0.5) -> Tuple[np.ndarray, np.ndarray]:
    """`S3`: Post-ShiftFFT per-UAV time-domain Widely-Linear DCT-32 skirt prediction fitted on outer guard subcarriers."""
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    slot_len = env["slot_len"]
    Nr = env["Nr"]
    B_sym = env["B_sym32"]
    prec_sym = env["prec_sym32"]

    y_after_lin, w_slot = _async_shiftfft_4uav(y_buf, dns, env)
    y_lin_uavs = y_buf[:, pad: pad + slot_len] * w_slot[None, :] - y_after_lin

    y_out = y_after_lin.copy()
    sc_g = env["sc_outer_guard"]
    for m in range(env["M_sym"]):
        i0 = m * L_sym + L_cp
        i1 = (m + 1) * L_sym
        seg_res = y_after_lin[:, i0:i1]
        seg_u = y_lin_uavs[:, i0:i1]
        F_res = np.fft.fft(seg_res, axis=-1) / math.sqrt(N)
        sig2_g = max(float(np.mean(np.abs(F_res[:, sc_g]) ** 2)), 1e-5)

        k_d = B_sym.shape[1]
        G_im = 1j * seg_u[:, None, :] * B_sym.T[None, :, :]
        G_re = seg_u[:, None, :] * B_sym.T[None, :, :]
        Gf_im = (np.fft.fft(G_im, axis=-1) / math.sqrt(N))[:, :, sc_g].transpose(0, 2, 1).reshape(Nr * len(sc_g), k_d)
        Gf_re = (np.fft.fft(G_re, axis=-1) / math.sqrt(N))[:, :, sc_g].transpose(0, 2, 1).reshape(Nr * len(sc_g), k_d)
        Gc = np.hstack([Gf_im, Gf_re])
        yc = F_res[:, sc_g].reshape(-1)
        Gr = np.vstack([Gc.real, Gc.imag])
        yr = np.concatenate([yc.real, yc.imag])
        reg_vec = float(reg) * sig2_g * np.concatenate([prec_sym, 10.0 * prec_sym])
        alpha = np.linalg.solve(Gr.T @ Gr + np.diag(reg_vec), Gr.T @ yr)
        mod_w = (B_sym @ alpha[k_d:]) + 1j * (B_sym @ alpha[:k_d])
        y_out[:, i0:i1] -= seg_u * mod_w[None, :]
    return y_out, w_slot


def _spatial_demix_phase_peel(
    y_buf: np.ndarray,
    dns: Sequence[int],
    env: Dict[str, Any],
    wiener_reg: float = 1.0,
    gifted_phases: Optional[Tuple[np.ndarray, Sequence[np.ndarray]]] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Shared physical frontend for BOTH `S4` (`gifted_phases=None`: blind Subband-SVD `4x4` spatial demixing +
    blind `16-QAM` slicing + matched `TR 38.803` Wiener instantaneous phase peeling) AND `U`
    (`gifted_phases=(phi_bs_buf, phi_uavs_tx_stream)`: identical blind spatial demixing & blind `16-QAM`
    slicing with ZERO foreign DMRS & ZERO `dn_true`, gifting ONLY the oscillator phases on the UAV branch!).
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    L_buf = env["L_buf"]
    slot_len = env["slot_len"]
    Nr = env["Nr"]
    K_uav = env["K_uav"]
    L_tap = 8
    const16 = env["const_16qam"]
    B_w = env["B_w512"]
    prec_w = env["prec_w512"]
    F_keep = env["F_keep_slot"]
    buf_start = L_sym

    if gifted_phases is not None:
        phi_bs_buf, phi_uavs_tx = gifted_phases
        y_for_svd = y_buf * np.exp(-1j * phi_bs_buf)[None, :]
    else:
        phi_bs_buf = np.zeros(L_buf, dtype=np.float64)
        phi_uavs_tx = None
        y_for_svd = y_buf

    # 1) Per-tone blind spatial MRC `H_tone_u(k)` on each UAV's own disjoint FDMA subband `sc_u` (`+42 dB` SNR, zero cross-UAV mixing!)
    ths = np.linspace(-math.pi / 4.0, math.pi / 4.0, 33)
    xm_recons = []
    for u_i, sc_u in enumerate(env["sc_uavs"]):
        dn = int(dns[u_i])
        if phi_uavs_tx is not None:
            p_tx_full = phi_uavs_tx[u_i][buf_start + dn - L_tap: buf_start + dn + L_buf]
            y_u_work = y_for_svd * np.exp(-1j * p_tx_full[L_tap:])[None, :]
        else:
            p_tx_full = None
            y_u_work = y_for_svd

        # Estimate per-tone dominant spatial vector `H_u[k_i, :]` across `M_sym` symbols on `sc_u`
        F_syms = []
        for m_rel in range(0, env["M_sym"]):
            b0 = pad + m_rel * L_sym - dn
            if 0 <= b0 and b0 + L_sym <= L_buf:
                F_syms.append((np.fft.fft(y_u_work[:, b0 + L_cp: b0 + L_sym], axis=-1) / math.sqrt(N))[:, sc_u])
        F_st = np.stack(F_syms, axis=0)  # (M_v, Nr, 36)
        H_tone = np.zeros((len(sc_u), Nr), dtype=np.complex128)
        for k_i in range(len(sc_u)):
            Zk = F_st[:, :, k_i].T  # (Nr, M_v)
            _, vs = np.linalg.eigh(Zk @ Zk.conj().T)
            v0 = vs[:, -1]
            # Phase-continuity alignment across adjacent subcarriers `k_i - 1 -> k_i` so `s_hat` has smooth phase!
            if k_i > 0:
                ang_step = np.angle(np.vdot(H_tone[k_i - 1], v0))
                v0 = v0 * complex(math.cos(-ang_step), math.sin(-ang_step))
            H_tone[k_i] = v0

        # Smooth `H_tone` onto `L_tap = 8` delay subspace so residual random QAM phase modulation is projected out!
        d_sub = np.arange(L_tap, dtype=np.float64)[None, :]
        P_sub = np.exp(-1j * 2.0 * np.pi * sc_u[:, None] * d_sub / float(N))
        H_tone = P_sub @ np.linalg.solve(P_sub.conj().T @ P_sub + 1e-4 * np.eye(L_tap), P_sub.conj().T @ H_tone)
        H_norm2 = np.maximum(np.sum(np.abs(H_tone) ** 2, axis=1), 1e-8)

        s_hat_ext = np.zeros(L_buf + L_tap, dtype=np.complex128)
        for m_rel in range(-1, env["M_sym"] + 1):
            b0 = pad + m_rel * L_sym - dn
            s0 = b0 + L_cp
            if s0 < 0 or s0 + N > L_buf:
                continue
            Fm = (np.fft.fft(y_u_work[:, s0: s0 + N], axis=-1) / math.sqrt(N))[:, sc_u]  # (Nr, 36)
            Fu = np.sum(np.conj(H_tone.T) * Fm, axis=0) / H_norm2  # per-tone MRC!
            rms_u = max(math.sqrt(float(np.mean(np.abs(Fu) ** 2))), 1e-6)
            zn = Fu / rms_u
            best_th = 0.0
            best_d = 1e30
            for th in ths:
                zr = zn * complex(math.cos(-th), math.sin(-th))
                d_val = float(np.mean(np.min(np.abs(zr[:, None] - const16[None, :]) ** 2, axis=1)))
                if d_val < best_d:
                    best_d = d_val
                    best_th = float(th)
            zr_opt = zn * complex(math.cos(-best_th), math.sin(-best_th))
            xh = const16[np.argmin(np.abs(zr_opt[:, None] - const16[None, :]) ** 2, axis=1)] * rms_u * complex(math.cos(best_th), math.sin(best_th))
            Xf = np.zeros(N, dtype=np.complex128)
            Xf[sc_u] = xh
            blk = tb.add_cpp_prefix(np.fft.ifft(Xf) * math.sqrt(N), L_cp, c1=0.0)
            w0 = L_tap + b0
            w1 = w0 + L_sym
            s_hat_ext[max(w0, 0): min(w1, len(s_hat_ext))] = blk[max(0, -w0): L_sym - max(0, w1 - len(s_hat_ext))]

        if p_tx_full is not None:
            xm_recons.append(s_hat_ext * np.exp(1j * p_tx_full))
        else:
            # Bandpass-filter `y_for_svd` to `sc_u` + dominant antenna beam `h_dom` to isolate UAV `u_i` by >35 dB!
            y_bp = _bandpass_buf_uav(y_for_svd, sc_u, N)
            _, v_dom = np.linalg.eigh(y_bp @ y_bp.conj().T)
            u_1d = np.conj(v_dom[:, -1]) @ y_bp
            s_main = s_hat_ext[L_tap: L_tap + L_buf]
            mag2 = np.abs(s_main) ** 2
            med_m2 = max(float(np.median(mag2)), 1e-6)
            raw_ang = np.angle(u_1d * np.conj(s_main) + 1e-9)
            raw_unw = np.unwrap(raw_ang)
            w_samp = mag2 / (mag2 + 0.15 * med_m2)
            lhs = (B_w.T * w_samp[None, :]) @ B_w + float(wiener_reg) * 0.02 * np.diag(prec_w)
            rhs = B_w.T @ (w_samp * raw_unw)
            phi_hat = B_w @ np.linalg.solve(lhs, rhs)
            phi_ext = np.concatenate([np.full(L_tap, phi_hat[0]), phi_hat])
            xm_recons.append(s_hat_ext * np.exp(1j * phi_ext))

    # 3) Joint `4 * L_tap = 32`-column non-commutative multi-tap LS projection on `F_keep` (`zero weak-band absorption, zero blanking!`)
    t_sl = np.arange(pad, pad + slot_len, dtype=np.int64)
    rot_bs_sl = np.exp(1j * phi_bs_buf[pad: pad + slot_len]) if gifted_phases is not None else np.ones(slot_len, dtype=np.complex128)
    X_design = np.column_stack([
        rot_bs_sl * xm_recons[u_i][L_tap + t_sl - d]
        for u_i in range(K_uav) for d in range(L_tap)
    ])
    Xk = F_keep @ X_design
    Y_sl = y_buf[:, pad: pad + slot_len]
    Yk = (Y_sl @ F_keep.T).T
    H_fit = np.linalg.solve(Xk.conj().T @ Xk + 1e-6 * np.eye(X_design.shape[1]), Xk.conj().T @ Yk)
    y_res = Y_sl - (X_design @ H_fit).T
    return y_res, np.ones(slot_len, dtype=np.float64)


def _upper_bound_gifted_st_shiftfft(y_buf: np.ndarray, fr: Dict[str, Any], dns: Sequence[int], env: Dict[str, Any]) -> Tuple[np.ndarray, np.ndarray]:
    """
    `U`: Zero foreign DMRS, zero `dn_true`! Uses Space-Time `ShiftFFT` with gifted `(phi_bs, phi_uavs_tx)`
    including exact delay-differential phase bases `dphi_2` and `dphi_5` for `delays_uav = [0, 2, 5]`.
    Reduces identically to `_async_shiftfft_4uav` when `use_clean=True` (`u_clean_diff == 0.0 dB`).
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    pad = env["pad"]
    slot_len = env["slot_len"]
    L_buf = y_buf.shape[1]
    Nr = env["Nr"]
    buf_start = L_sym
    rot_bs_buf = np.exp(1j * fr["phi_bs_buf"])

    tr = np.zeros(L_buf, dtype=bool)
    for dn in dns:
        for m_rel in range(-1, env["M_sym"] + 2):
            b0 = pad + m_rel * L_sym - int(dn)
            ts0 = max(b0 - 4, 0)
            ts1 = min(b0 + 9, L_buf)
            if ts1 > ts0:
                tr[ts0:ts1] = True

    w_full = (~tr).astype(np.float64)
    w_slot = w_full[pad: pad + slot_len].copy()
    roi = np.zeros(L_buf, dtype=bool)
    roi[max(pad + 12, 0): min(pad + slot_len + 200, L_buf)] = True
    keep = roi & (~tr)
    keep_idx = np.nonzero(keep)[0]
    n_keep = len(keep_idx)
    t_slot_idx = np.arange(pad, pad + slot_len, dtype=np.int64)

    # Estimate spatial subspace (`top 3 eigenvectors` covering `Q = 3` rays) on despun subband
    H_uavs_3 = []
    for u_i, sc_u in enumerate(env["sc_uavs"]):
        dn = int(dns[u_i])
        phi_tx_buf = fr["phi_uavs_tx_stream"][u_i][buf_start + dn: buf_start + dn + L_buf]
        y_desp = y_buf * np.conj(rot_bs_buf * np.exp(1j * phi_tx_buf))[None, :]
        F_list = []
        for m_rel in range(0, env["M_sym"]):
            b0 = pad + m_rel * L_sym - dn
            if 0 <= b0 and b0 + L_sym <= L_buf:
                F_list.append((np.fft.fft(y_desp[:, b0 + L_cp: b0 + L_sym], axis=-1) / math.sqrt(N))[:, sc_u])
        F_st = np.stack(F_list, axis=0)
        # Global 3D spatial basis across all `M * 36 = 144` subband snapshots for `Q = 3` rays (`H_main` per tone + 2 scatter dirs)
        Y_all = F_st.transpose(1, 0, 2).reshape(Nr, -1)
        _, v_all = np.linalg.eigh(Y_all @ Y_all.conj().T)
        H_tone = np.zeros((len(sc_u), Nr), dtype=np.complex128)
        for k_i in range(len(sc_u)):
            Zk = F_st[:, :, k_i].T
            _, vs = np.linalg.eigh(Zk @ Zk.conj().T)
            H_tone[k_i] = vs[:, -1]
        H_uavs_3.append((H_tone, v_all[:, -2], v_all[:, -3]))

    t_g = np.arange(N, dtype=np.float64)[:, None]
    st_cols_keep = []
    st_cols_slot = []
    for u_i, sc_u in enumerate(env["sc_uavs"]):
        dn = int(dns[u_i])
        phi_tx_stream = fr["phi_uavs_tx_stream"][u_i]
        phi_tx_buf = phi_tx_stream[buf_start + dn: buf_start + dn + L_buf]
        rot_tot = rot_bs_buf * np.exp(1j * phi_tx_buf)
        dphi_2 = phi_tx_buf - phi_tx_stream[buf_start + dn - 2: buf_start + dn + L_buf - 2]
        dphi_5 = phi_tx_buf - phi_tx_stream[buf_start + dn - 5: buf_start + dn + L_buf - 5]
        H_tone, v_sc1, v_sc2 = H_uavs_3[u_i]
        Eu = np.exp(1j * 2.0 * np.pi * t_g * sc_u[None, :] / float(N)) / math.sqrt(float(N))
        for m_rel in range(0, env["M_sym"] + 1):
            b0 = pad + m_rel * L_sym - dn
            s0 = max(b0 + 9, 0)
            e0 = min(b0 + L_sym - 4, L_buf)
            if e0 <= pad or s0 >= pad + slot_len + 200 or (e0 - s0) < 48:
                continue
            idx_m = (np.arange(s0, e0) - (b0 + L_cp)) % N
            B0 = np.zeros((L_buf, len(sc_u)), dtype=np.complex128)
            B0[s0:e0, :] = rot_tot[s0:e0, None] * Eu[idx_m, :]
            st_cols_keep.append((H_tone.T[:, None, :] * B0[keep_idx, :][None, :, :]).reshape(Nr * n_keep, len(sc_u)))
            st_cols_slot.append((H_tone.T[:, None, :] * (B0[t_slot_idx, :] * w_slot[:, None])[None, :, :]).reshape(Nr * slot_len, len(sc_u)))
            for dphi_q, v_q in ((dphi_2, v_sc1), (dphi_5, v_sc2)):
                Bq = np.zeros((L_buf, len(sc_u)), dtype=np.complex128)
                Bq[s0:e0, :] = (1j * dphi_q[s0:e0, None] * rot_tot[s0:e0, None]) * Eu[idx_m, :]
                st_cols_keep.append((v_q[:, None, None] * Bq[keep_idx, :][None, :, :]).reshape(Nr * n_keep, len(sc_u)))
                st_cols_slot.append((v_q[:, None, None] * (Bq[t_slot_idx, :] * w_slot[:, None])[None, :, :]).reshape(Nr * slot_len, len(sc_u)))

    Ak = np.hstack(st_cols_keep)
    As = np.hstack(st_cols_slot)
    yk = y_buf[:, keep_idx].reshape(-1)
    gram = Ak.conj().T @ Ak + 1e-5 * np.eye(Ak.shape[1], dtype=np.complex128)
    coef = np.linalg.solve(gram, Ak.conj().T @ yk)
    y_fit_slot = (As @ coef).reshape(Nr, slot_len)
    return y_buf[:, pad: pad + slot_len] * w_slot[None, :] - y_fit_slot, w_slot


# =====================================================================
# 4. Shared Blind `Nr = 4` Ground Receiver (`SMI-IRC` + `4`-Round `R3` De-Blanking)
# =====================================================================
def run_p6_blind_ul_rx(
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
    sc_w = env["sc_weak"]
    ptrs_rel = env["ptrs_rel"]
    data_rel = env["data_rel"]
    n_w = len(sc_w)

    Y_f = np.zeros((Nr, M_sym, N), dtype=np.complex128)
    frac_sym = np.ones(M_sym, dtype=np.float64)
    for m in range(M_sym):
        i0 = m * L_sym + L_cp
        Y_f[:, m, :] = np.fft.fft(y_slot[:, i0: i0 + N], axis=-1) / math.sqrt(N)
        frac_sym[m] = max(float(np.mean(sample_w[i0: i0 + N])), 0.5)

    G_s = Y_f[:, :, env["sc_outer_guard"]].reshape(Nr, -1)
    R_g = (G_s @ G_s.conj().T) / max(G_s.shape[1], 1)
    tr_g = max(float(np.real(np.trace(R_g))) / float(Nr), 1e-6)
    R_reg = (1.0 - float(irc_load)) * R_g + float(irc_load) * tr_g * np.eye(Nr, dtype=np.complex128)
    ew, ev = np.linalg.eigh(R_reg)
    W_irc = (ev * (1.0 / np.sqrt(np.maximum(ew, 1e-9)))[None, :]) @ ev.conj().T

    Y_w = np.einsum("ab,bmk->amk", W_irc, Y_f[:, :, sc_w])

    H_ls = Y_w[:, 0, :] / (frac_sym[0] * env["x_dmrs_w"][None, :])
    d_g = np.arange(12, dtype=np.float64)[None, :]
    P_w = np.exp(-1j * 2.0 * np.pi * sc_w[:, None] * d_g / float(N))
    G_w = P_w.conj().T @ P_w + 1e-4 * np.eye(12, dtype=np.complex128)
    H_hat = (P_w @ np.linalg.solve(G_w, P_w.conj().T @ H_ls.T)).T
    sig2_hat = max(float(np.mean(np.abs(Y_w[:, 0, :] - frac_sym[0] * H_hat * env["x_dmrs_w"][None, :]) ** 2)), 0.05)

    err_out = 1.0
    ber_proxy = 0.5
    X_soft = np.zeros((M_sym, n_w), dtype=np.complex128)
    X_soft[0] = env["x_dmrs_w"]
    for r3_it in range(4):
        llr_all = []
        for m in range(1, M_sym):
            f_m = frac_sym[m]
            i0 = m * L_sym + L_cp
            w_m = sample_w[i0: i0 + N]
            Ym_cur = Y_w[:, m, :].copy()
            if f_m < 0.999 and r3_it > 0:
                for r in range(Nr):
                    S_r = np.zeros(N, dtype=np.complex128)
                    S_r[sc_w] = H_hat[r] * X_soft[m]
                    s_td = np.fft.ifft(S_r) * math.sqrt(N)
                    Ym_cur[r] -= (np.fft.fft((w_m - f_m) * s_td) / math.sqrt(N))[sc_w]

            z_p = np.sum(np.conj(f_m * H_hat[:, ptrs_rel]) * Ym_cur[:, ptrs_rel], axis=0)
            cpe_m = float(np.angle(np.sum(np.conj(env["x_ptrs_w"][m]) * z_p)))
            H_m = f_m * H_hat * complex(math.cos(cpe_m), math.sin(cpe_m))
            hn2 = np.maximum(np.sum(np.abs(H_m[:, data_rel]) ** 2, axis=0), 1e-8)
            mu_hat = np.sum(np.conj(H_m[:, data_rel]) * Ym_cur[:, data_rel], axis=0) / hn2
            v_eff = sig2_hat / hn2
            llr_all.append(tb.qam_demap_llr(mu_hat, v_eff, mod_order=16))
            X_soft[m, ptrs_rel] = env["x_ptrs_w"][m]

        dec_res = env["codec"].decode_frame(np.concatenate(llr_all), info_true=fr["info_bits"], maxiter=35)
        ber_proxy = 0.5 * (1.0 - float(np.mean(np.tanh(0.5 * np.abs(dec_res["app_llr"])))))
        if not dec_res["frame_err"]:
            err_out = 0.0
            if not diag_true_data:
                break

        if diag_true_data:
            for m in range(1, M_sym):
                X_soft[m, data_rel] = fr["x_w_true"][m - 1]
        else:
            m_s, _ = tb.qam_soft_moments(dec_res["app_llr"], mod_order=16)
            xs = m_s.reshape(M_sym - 1, len(data_rel))
            for m in range(1, M_sym):
                X_soft[m, data_rel] = xs[m - 1]

        X_sc = X_soft * frac_sym[:, None]
        denom_x = np.sum(np.abs(X_sc) ** 2, axis=0) + 0.15
        H_new_ls = np.sum(Y_w * np.conj(X_sc)[None, :, :], axis=1) / denom_x[None, :]
        H_hat = (P_w @ np.linalg.solve(G_w, P_w.conj().T @ H_new_ls.T)).T
        sig2_hat = max(float(np.mean(np.abs(Y_w - H_hat[:, None, :] * X_sc[None, :, :]) ** 2)), 0.05)

    return (err_out + 0.05 * ber_proxy) if return_tune_loss else err_out


def run_p6_arm(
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
    dns = _vdb_uav_timings(y_in, env)

    if arm_id == "U_gifted":
        if use_clean:
            y_sl, w_sl = _async_shiftfft_4uav(y_in, dns, env)
        else:
            y_sl, w_sl = _upper_bound_gifted_st_shiftfft(y_in, fr, dns, env)
    elif arm_id == "S1_IRC":
        y_sl = y_in[:, pad: pad + slot_len]
        w_sl = np.ones(slot_len, dtype=np.float64)
    elif arm_id == "S2_VdB_ShiftFFT_IRC":
        y_sl, w_sl = _async_shiftfft_4uav(y_in, dns, env)
    elif arm_id == "S3_MIMO_WL_Wiener_Skirt":
        y_sl, w_sl = _async_shiftfft_4uav(y_in, dns, env) if use_clean else _mimo_wl_skirt_wiener(y_in, dns, env, reg=float(hyp.get("skirt_reg", 0.5)))
    elif arm_id == "S4_BlindSubbandSVD_SpatialDemix_PhasePeel":
        y_sl, w_sl = _async_shiftfft_4uav(y_in, dns, env) if use_clean else _spatial_demix_phase_peel(y_in, dns, env, wiener_reg=float(hyp.get("wiener_reg", 1.0)))
    else:
        raise ValueError(f"Unknown arm_id={arm_id}")

    return run_p6_blind_ul_rx(y_sl, w_sl, fr, env, irc_load=irc_l, diag_true_data=diag_true_data, return_tune_loss=return_tune_loss)


_WORKER_ENV: Optional[Dict[str, Any]] = None


def _init_worker() -> None:
    global _WORKER_ENV
    _WORKER_ENV = build_p6_env()


def _tune_task(args: Tuple[int, float, List[Tuple[str, Dict[str, Any]]]]) -> List[float]:
    f_seed, snr_db, cands = args
    assert _WORKER_ENV is not None
    fr = generate_p6_frame(_WORKER_ENV, snr_db=snr_db, frame_seed=f_seed)
    return [run_p6_arm(aid, hyp, fr, _WORKER_ENV, use_clean=False, return_tune_loss=True) for (aid, hyp) in cands]


def _eval_task(args: Tuple[int, float, str, Dict[str, Any]]) -> Dict[str, float]:
    f_seed, snr_db, best_arm, best_hyp = args
    assert _WORKER_ENV is not None
    fr = generate_p6_frame(_WORKER_ENV, snr_db=snr_db, frame_seed=f_seed)
    return dict(
        U_imp=run_p6_arm("U_gifted", best_hyp, fr, _WORKER_ENV, use_clean=False),
        S_imp=run_p6_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False),
        C_clean_S=run_p6_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=True),
        U_clean=run_p6_arm("U_gifted", best_hyp, fr, _WORKER_ENV, use_clean=True),
        D_true_data=run_p6_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False, diag_true_data=True),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--n-eval", type=int, default=200)
    ap.add_argument("--n-tune", type=int, default=20)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--seed-base", type=int, default=20600000)
    ap.add_argument("--out", type=str, default=str(SCRIPT_DIR / "p6_out.json"))
    args = ap.parse_args()

    snr_grid = [2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0]
    n_eval = 16 if args.smoke else int(args.n_eval)
    n_tune = 8 if args.smoke else int(args.n_tune)
    workers = min(max(int(args.workers), 1), 16)
    s_tune = 20600100 if args.smoke else int(args.seed_base) + 3000
    s_eval = 20600600 if args.smoke else int(args.seed_base) + 8000

    cands: List[Tuple[str, Dict[str, Any]]] = [
        ("S1_IRC", {"irc_load": 0.05}),
        ("S2_VdB_ShiftFFT_IRC", {"irc_load": 0.10}),
        ("S3_MIMO_WL_Wiener_Skirt", {"irc_load": 0.10, "skirt_reg": 0.3}),
        ("S3_MIMO_WL_Wiener_Skirt", {"irc_load": 0.10, "skirt_reg": 1.5}),
        ("S4_BlindSubbandSVD_SpatialDemix_PhasePeel", {"irc_load": 0.10, "wiener_reg": 0.25}),
        ("S4_BlindSubbandSVD_SpatialDemix_PhasePeel", {"irc_load": 0.10, "wiener_reg": 2.0}),
    ]
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as ex:
        tune_jobs = [(s_tune + si * 1000 + fi, snr, cands) for si, snr in enumerate((10.0, 14.0)) for fi in range(n_tune)]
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
        probe_id="P6_FR2_29G55_UAV_FullRank_FDMA_PN",
        fc_ghz=29.55,
        scs_khz=60.0,
        N_fft=256,
        L_cp=18,
        M_sym=4,
        Nr=4,
        K_uav=4,
        inr_db=36.0,
        dn_uavs_true=[22, 30, 38, 46],
        uav_pdp=[0.75, 0.15, 0.10],
        pn_uav_model="3GPP_TR_38.803_Table_6.1.10.1-1_29.55GHz",
        pn_bs_model="3GPP_TR_38.803_6.1.11.2_Model2_29.55GHz",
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
    print(f"[P6] mode={v['readout_mode']} HIT={v['hit']} cat={v['death_category']} R1={best_arm} tune={payload['r1_tune_scores']}")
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
