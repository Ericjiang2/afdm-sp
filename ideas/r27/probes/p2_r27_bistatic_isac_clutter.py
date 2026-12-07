#!/usr/bin/env python3
"""
Round 27 Probe P2 (`runner-g`):
FR2-2 60 GHz Rel-19/20 Asynchronous Bistatic ISAC (`TRP-A -> TRP-B`) Beyond-CP Urban Clutter
Coupled with Concurrent `16-QAM R=1/2` UL PUSCH & Moving Weak UAV Target Detection.

Strictly implements frozen `ideas/r27/g_predictions.md` §2 (`P2`, post-Sol audit):
  - Standard geometry: `fc = 60.0 GHz`, `df = 120 kHz`, `N = 256` (`fs = 30.72 MHz`), `L_cp = 18`
    (`L_sym = 274`), `M_sym = 6` consecutive OFDM symbols inside a 10-symbol continuous stream
    (`slot_start = 548` samples); active `18 PRB = 216` subcarriers `[20..235]` + `40` outer carrier
    guard subcarriers `[0..19, 236..255]`.
  - `TRP-B` (`Nr = 4` RX chains) concurrently receives:
      1) `UE-U` UL `16-QAM R=1/2` PUSCH (`pos1` full-band DMRS at `m_rel in {0, 3}` + `L=1, K=2`
         PT-RS every 24 subcarriers on `m_rel in {1, 2, 4, 5}`, `4` multipath taps `[0, 2, 5, 9]`);
      2) `TRP-A` known QPSK sensing waveform reflected off `Q_c = 6` spatially full-rank static urban
         clutter scatterers at delays `delays_c = [3, 19, 28, 37, 48, 58]` (`5` strictly `> L_cp = 18`,
         total `CNR = +38.0 dB`) + `1` non-zero-Doppler moving UAV target (`delay = 24 > L_cp`,
         `f_d = +38.0 kHz`, `-11.0 dB`/sample).
  - Independent `3GPP TR 38.803 Table 6.1.10.1-3 @ 60 GHz` LOs on `TRP-A`, `TRP-B`, `UE-U` (plus
    macro `BS_MODEL2 @ 60 GHz` scope readout on `TRP-A/B`).
  - Sol §1–§2 exact post-projection covariance & phase-reference symmetry:
      * `U`: gifted `(phi_A, phi_B)` ONLY inside the 6-column linear-convolution clutter subspace
        projection `P_perp = I - Q_U Q_U^H` (NEVER de-spinning `Y_slot` by `phi_B`! UL `UE-U` keeps
        its full untouched `phi_B + phi_U` phase noise!).
      * `S = R1_best({S1_Static_ECA, S2_Shehata_CommonWiener, S3_Keskin_DomTap,
        S4_GolubPereyra_VarPro, S5_TV_STAP_DPSS}) + 4-round R3` (every arm propagates its exact
        `Q_sub` survival gain & `P_perp` operator to both the UL R3 equalizer and target GLRT!).
      * `C`: single-factor control turning OFF `(phi_A, phi_B)` on the bistatic clutter/target path
        while keeping `+38 dB` 6-tap beyond-CP clutter AND keeping UL `(phi_U, phi_B_ul)` ON!
      * `D`: feeds true UL data symbols inside `R3` of `S*`.
  - Mandatory detection contract: at `SNR_UL = 14.0 dB`, evaluates `220` `H0_cal` + `220` `H0_val` +
    `220` `H1` frames (`Pfa = 0.05`) and saves raw `T_H0_cal`, `T_H0_val`, `T_H1` for `U, S, C, D`.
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
import scipy.linalg as sla
from scipy.fft import idct

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import cat_b_testbench as tb  # noqa: E402
import r27_g_common as r27  # noqa: E402


def cmath_exp_fast(ph: float) -> complex:
    return complex(math.cos(ph), math.sin(ph))


# =====================================================================
# 1. P2 Environment & Precomputed Operators
# =====================================================================
def build_p2_env(trp_pn_model: str = "TABLE_61101_3") -> Dict[str, Any]:
    N = 256
    L_cp = 18
    L_sym = N + L_cp  # 274
    M_sym = 6
    M_stream = 10  # continuous symbols `0..9`, evaluated slot is `2..7` (`slot_start = 548`)
    slot_start = 2 * L_sym  # 548
    L_slot = M_sym * L_sym  # 1644
    fs_hz = 256.0 * 120.0e3  # 30.72 MHz
    Nr = 4

    sc_outer_guard = np.concatenate([np.arange(0, 20), np.arange(236, 256)]).astype(np.int64)  # 40
    sc_active = np.arange(20, 236, dtype=np.int64)  # 216 (18 PRB)
    n_act = len(sc_active)

    dmrs_syms = (0, 3)
    data_syms = (1, 2, 4, 5)
    ptrs_rel = np.arange(6, n_act, 24, dtype=np.int64)  # 9 PT-RS tones/data sym
    data_rel = np.setdiff1d(np.arange(n_act, dtype=np.int64), ptrs_rel)  # 207 data tones/sym
    n_data_re = len(data_syms) * len(data_rel)  # 828 REs -> 3312 coded bits
    codec = r27.FrameLDPCCodec(n_coded_bits=n_data_re * 4, max_cb_bits=1296, seed=20260726)

    pn_ue = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name="TABLE_61101_3", fc_ghz=60.0, n_fft_pn=65536)
    pn_trp = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name=trp_pn_model, fc_ghz=60.0, n_fft_pn=65536)

    pre_a = 64  # covers max clutter delay `58` before `slot_start`
    L_a_ext = L_slot + pre_a  # 1708
    dct_slot = {}
    dct_a_ext = {}
    for k_d in (48, 256):
        dct_slot[k_d] = r27.build_matched_dct_wiener_basis(L_slot, k_d, pn_trp, prior_scale=1.0)
        dct_a_ext[k_d] = r27.build_matched_dct_wiener_basis(L_a_ext, k_d, pn_trp, prior_scale=1.0)

    # Full sample-rate exact `TR 38.803` inverse-covariance precision matrices `(C_anc + eps I)^{-1}` for `S4 VarPro`!
    P_prior_b = r27.build_exact_wiener_precision_matrix(L_slot, pn_trp, prior_scale=1.0, anchor_reg=1e-2)
    P_prior_a = r27.build_exact_wiener_precision_matrix(L_a_ext, pn_trp, prior_scale=1.0, anchor_reg=1.0)

    dct_ul_sym = {}
    for k_u in (8, 16, 24):
        dct_ul_sym[k_u] = r27.build_matched_dct_wiener_basis(N, k_u, pn_ue, prior_scale=1.0)

    # Low-order orthonormal DCT basis across `L_slot` for `S5` (`TV-STAP / DPSS-ECA`)
    tv_bases = {}
    for k_tv in (6, 12, 18):
        tv_bases[k_tv] = idct(np.eye(L_slot, k_tv, dtype=np.float64), axis=0, norm="ortho") * math.sqrt(float(L_slot))

    rng_p = np.random.default_rng(20270202)
    qpsk_pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128) / math.sqrt(2.0)
    x_dmrs_ul = qpsk_pts[rng_p.integers(0, 4, size=(len(dmrs_syms), n_act))]
    x_ptrs_ul = qpsk_pts[rng_p.integers(0, 4, size=(M_sym, len(ptrs_rel)))]

    delays_c = [3, 19, 28, 37, 48, 58]  # 5 of 6 strictly > L_cp = 18!
    pdp_c = np.array([0.26, 0.21, 0.17, 0.14, 0.12, 0.10], dtype=np.float64)

    return dict(
        trp_pn_model=trp_pn_model,
        N=N,
        L_cp=L_cp,
        L_sym=L_sym,
        M_sym=M_sym,
        M_stream=M_stream,
        slot_start=slot_start,
        L_slot=L_slot,
        pre_a=pre_a,
        L_a_ext=L_a_ext,
        fs_hz=fs_hz,
        Nr=Nr,
        sc_outer_guard=sc_outer_guard,
        sc_active=sc_active,
        dmrs_syms=dmrs_syms,
        data_syms=data_syms,
        ptrs_rel=ptrs_rel,
        data_rel=data_rel,
        codec=codec,
        pn_ue=pn_ue,
        pn_trp=pn_trp,
        dct_slot=dct_slot,
        dct_a_ext=dct_a_ext,
        P_prior_b=P_prior_b,
        P_prior_a=P_prior_a,
        dct_ul_sym=dct_ul_sym,
        tv_bases=tv_bases,
        x_dmrs_ul=x_dmrs_ul,
        x_ptrs_ul=x_ptrs_ul,
        delays_c=delays_c,
        pdp_c=pdp_c,
        cnr_db=38.0,
        tgt_delay=24,
        tgt_fd_hz=38.0e3,
        tgt_snr_per_sample_db=-38.0,
    )


# =====================================================================
# 2. Forward Signal Synthesis (`H1` / `H0`, Single-Factor `C` & Scope)
# =====================================================================
def _conv_multipath_1d(s_1d: np.ndarray, delays: Sequence[int], gains: np.ndarray) -> np.ndarray:
    Nr, Q = gains.shape
    L_tot = len(s_1d)
    out = np.zeros((Nr, L_tot), dtype=np.complex128)
    for q in range(Q):
        d = int(delays[q])
        if d == 0:
            out += gains[:, q:q + 1] * s_1d[None, :]
        else:
            out[:, d:] += gains[:, q:q + 1] * s_1d[:-d][None, :]
    return out


def generate_p2_frame(
    env: Dict[str, Any],
    snr_ul_db: float,
    frame_seed: int,
    target_present: bool = True,
) -> Dict[str, Any]:
    rng = np.random.default_rng(frame_seed)
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    M_stream = env["M_stream"]
    slot_start = env["slot_start"]
    L_slot = env["L_slot"]
    pre_a = env["pre_a"]
    Nr = env["Nr"]
    sc_act = env["sc_active"]

    # 1) Encode `UE-U` UL PUSCH frame (`4` data symbols + `2` DMRS symbols inside `m = 2..7`)
    info_bits, coded_bits = env["codec"].encode_frame(rng)
    x_data_syms = tb.qam_map(coded_bits, mod_order=16).reshape(len(env["data_syms"]), len(env["data_rel"]))

    X_ul_stream = np.zeros((M_stream, N), dtype=np.complex128)
    for m in (0, 1, 8, 9):
        b_bg = rng.integers(0, 2, size=len(sc_act) * 4, dtype=np.int64)
        X_ul_stream[m, sc_act] = tb.qam_map(b_bg, mod_order=16)
    for d_i, m_rel in enumerate(env["dmrs_syms"]):
        X_ul_stream[2 + m_rel, sc_act] = env["x_dmrs_ul"][d_i]
    for s_i, m_rel in enumerate(env["data_syms"]):
        X_ul_stream[2 + m_rel, sc_act[env["ptrs_rel"]]] = env["x_ptrs_ul"][m_rel]
        X_ul_stream[2 + m_rel, sc_act[env["data_rel"]]] = x_data_syms[s_i]

    s_ul_stream = np.concatenate([
        tb.add_cpp_prefix(np.fft.ifft(X_ul_stream[m]) * math.sqrt(N), L_cp, c1=0.0)
        for m in range(M_stream)
    ])

    # 2) Known `TRP-A` bistatic QPSK sensing stream `s_A_stream`
    qpsk_pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128) / math.sqrt(2.0)
    s_a_blocks = []
    for _ in range(M_stream):
        X_a = np.zeros(N, dtype=np.complex128)
        X_a[sc_act] = qpsk_pts[rng.integers(0, 4, size=len(sc_act))]
        s_a_blocks.append(tb.add_cpp_prefix(np.fft.ifft(X_a) * math.sqrt(N), L_cp, c1=0.0))
    s_a_stream = np.concatenate(s_a_blocks)

    # 3) Draw channels & target (ALWAYS consuming identical RNG draws regardless of `target_present`!)
    delays_ul = [0, 2, 5, 9]
    pdp_ul = np.array([0.46, 0.28, 0.16, 0.10], dtype=np.float64)
    gains_ul = (rng.standard_normal((Nr, 4)) + 1j * rng.standard_normal((Nr, 4))) * np.sqrt(pdp_ul[None, :] / 2.0)

    amp_c = 10.0 ** (float(env["cnr_db"]) / 20.0)
    gains_c = amp_c * (rng.standard_normal((Nr, 6)) + 1j * rng.standard_normal((Nr, 6))) * np.sqrt(env["pdp_c"][None, :] / 2.0)

    amp_tgt = 10.0 ** (float(env["tgt_snr_per_sample_db"]) / 20.0)
    g_tgt = amp_tgt * (rng.standard_normal(Nr) + 1j * rng.standard_normal(Nr)) / math.sqrt(2.0)

    # 4) Independent LOs on `UE-U`, `TRP-A`, `TRP-B`
    L_tot = len(s_ul_stream)
    phi_u = r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True)
    phi_a = r27.sample_pn_trajectory(rng, env["pn_trp"], L_tot, enabled=True)
    phi_b = r27.sample_pn_trajectory(rng, env["pn_trp"], L_tot, enabled=True)

    # 5) Construct UL, Clutter (`imp` vs `clean_pn`), Target (`imp` vs `clean_pn`), and AWGN
    phi_b_slot = phi_b[slot_start: slot_start + L_slot]
    phi_a_ext = phi_a[slot_start - pre_a: slot_start + L_slot]
    s_a_ext = s_a_stream[slot_start - pre_a: slot_start + L_slot]

    # UL signal ALWAYS experiences `phi_u` + `phi_b_slot` (single-factor `C` keeps UL PN identical!)
    y_ul_rf = _conv_multipath_1d(s_ul_stream * np.exp(1j * phi_u), delays_ul, gains_ul)[:, slot_start: slot_start + L_slot]
    y_ul_slot = np.exp(1j * phi_b_slot)[None, :] * y_ul_rf

    t_idx = np.arange(L_slot, dtype=np.int64)
    y_clut_imp = np.zeros((Nr, L_slot), dtype=np.complex128)
    y_clut_nopn = np.zeros((Nr, L_slot), dtype=np.complex128)
    for q, d_q in enumerate(env["delays_c"]):
        s_shift = s_a_ext[pre_a + t_idx - d_q]
        phi_a_shift = phi_a_ext[pre_a + t_idx - d_q]
        y_clut_nopn += gains_c[:, q:q + 1] * s_shift[None, :]
        y_clut_imp += gains_c[:, q:q + 1] * (s_shift * np.exp(1j * (phi_b_slot + phi_a_shift)))[None, :]

    d_t = int(env["tgt_delay"])
    dop_rot = np.exp(1j * 2.0 * math.pi * float(env["tgt_fd_hz"]) * t_idx / float(env["fs_hz"]))
    u_tgt_ref = s_a_ext[pre_a + t_idx - d_t] * dop_rot
    if target_present:
        phi_a_tgt = phi_a_ext[pre_a + t_idx - d_t]
        y_tgt_imp = g_tgt[:, None] * (u_tgt_ref * np.exp(1j * (phi_b_slot + phi_a_tgt)))[None, :]
        y_tgt_nopn = g_tgt[:, None] * u_tgt_ref[None, :]
    else:
        y_tgt_imp = np.zeros((Nr, L_slot), dtype=np.complex128)
        y_tgt_nopn = np.zeros((Nr, L_slot), dtype=np.complex128)

    sigma_w2 = 10.0 ** (-float(snr_ul_db) / 10.0)
    noise = (rng.standard_normal((Nr, L_slot)) + 1j * rng.standard_normal((Nr, L_slot))) * math.sqrt(sigma_w2 / 2.0)

    return dict(
        info_bits=info_bits,
        x_data_true=x_data_syms,
        s_a_ext=s_a_ext,
        u_tgt_ref=u_tgt_ref,
        phi_b_slot=phi_b_slot,
        phi_a_ext=phi_a_ext,
        y_imp=y_ul_slot + y_clut_imp + y_tgt_imp + noise,
        # Single-factor `C`: turns OFF clutter `(phi_A, phi_B)` ONLY, keeping both UL PN and target PN identical!
        y_clean_clut_pn=y_ul_slot + y_clut_nopn + y_tgt_imp + noise,
        y_noclutter=y_ul_slot + y_tgt_imp + noise,
    )


# =====================================================================
# 3. Clutter Subspace Builders (`U`, `S1..S5`)
# =====================================================================
def _qr_orthonormal(Phi: np.ndarray) -> np.ndarray:
    Q, _ = np.linalg.qr(Phi, mode="reduced")
    return Q


def _proj_rows_onto(Y: np.ndarray, Q: np.ndarray) -> np.ndarray:
    return (Y @ Q.conj()) @ Q.T


def _proj_rows_perp(Y: np.ndarray, Q: np.ndarray) -> np.ndarray:
    return Y - (Y @ Q.conj()) @ Q.T


def build_clutter_basis_static(s_a_ext: np.ndarray, env: Dict[str, Any]) -> np.ndarray:
    pre_a = env["pre_a"]
    t_idx = np.arange(env["L_slot"], dtype=np.int64)
    return np.column_stack([s_a_ext[pre_a + t_idx - d_q] for d_q in env["delays_c"]])


def build_clutter_basis_phased(
    s_a_ext: np.ndarray, phi_b_slot: np.ndarray, phi_a_ext: np.ndarray, env: Dict[str, Any]
) -> np.ndarray:
    pre_a = env["pre_a"]
    t_idx = np.arange(env["L_slot"], dtype=np.int64)
    eb = np.exp(1j * phi_b_slot)
    return np.column_stack([
        eb * s_a_ext[pre_a + t_idx - d_q] * np.exp(1j * phi_a_ext[pre_a + t_idx - d_q])
        for d_q in env["delays_c"]
    ])


def estimate_clutter_shehata_common(
    Y_obs: np.ndarray, s_a_ext: np.ndarray, env: Dict[str, Any], k_dct: int = 48, n_gn: int = 4
) -> np.ndarray:
    """`S2` (`Shehata 2017`): single common phase `theta[t]` via matched `DCT-Wiener` Gauss-Newton."""
    L_slot = env["L_slot"]
    B_s, prec_s = env["dct_slot"][k_dct]
    Phi0 = build_clutter_basis_static(s_a_ext, env)  # (L_slot, 6)
    Q0 = _qr_orthonormal(Phi0)
    theta = np.zeros(L_slot, dtype=np.float64)

    F_g = np.fft.fft(Y_obs[:, env["L_cp"]: env["L_sym"]], axis=-1) / math.sqrt(env["N"])
    sig2 = max(float(np.mean(np.abs(F_g[:, env["sc_outer_guard"]]) ** 2)), 1e-3)

    for _ in range(n_gn):
        Y_d = Y_obs * np.exp(-1j * theta)[None, :]
        C_proj = _proj_rows_onto(Y_d, Q0)  # (Nr, L_slot)
        R_d = Y_d - C_proj
        w_t = np.sum(np.abs(C_proj) ** 2, axis=0)
        rhs = np.sum(np.imag(np.conj(C_proj) * R_d), axis=0)
        lhs = (B_s.T * w_t[None, :]) @ B_s + sig2 * np.diag(prec_s)
        dth = np.clip(B_s @ np.linalg.solve(lhs, B_s.T @ rhs), -0.4, 0.4)
        theta += 0.8 * dth

    Phi_sh = Phi0 * np.exp(1j * theta)[:, None]
    return _qr_orthonormal(Phi_sh)


def estimate_clutter_keskin_domtap(
    Y_obs: np.ndarray, s_a_ext: np.ndarray, env: Dict[str, Any], k_dct: int = 48, n_isaa: int = 5
) -> np.ndarray:
    """`S3` (`Keskin TSP 2023` MAP-ISAA): alternating dominant-clutter-sum phase MAP & 6-tap ECA."""
    L_slot = env["L_slot"]
    B_s, prec_s = env["dct_slot"][k_dct]
    Phi0 = build_clutter_basis_static(s_a_ext, env)
    G0 = Phi0.conj().T @ Phi0 + 1e-8 * np.eye(6, dtype=np.complex128)
    theta = np.zeros(L_slot, dtype=np.float64)

    for _ in range(n_isaa):
        Y_d = Y_obs * np.exp(-1j * theta)[None, :]
        C_hat = np.linalg.solve(G0, Phi0.conj().T @ Y_d.T).T  # (Nr, 6)
        M_c = C_hat @ Phi0.T  # (Nr, L_slot)
        # Estimate noise floor from current projected residual
        R_cur = Y_d - M_c
        sig2 = max(float(np.mean(np.abs(R_cur) ** 2)) * 0.25, 1e-3)
        # MAP phase update: raw sample-wise angle error smoothed by matched `TR 38.803` Wiener filter
        z_ip = np.sum(np.conj(M_c) * Y_obs, axis=0)
        w_t = np.sum(np.abs(M_c) ** 2, axis=0)
        ang_err = np.angle(z_ip * np.exp(-1j * theta))
        lhs = (B_s.T * w_t[None, :]) @ B_s + sig2 * np.diag(prec_s)
        theta = theta + B_s @ np.linalg.solve(lhs, B_s.T @ (w_t * ang_err))

    return _qr_orthonormal(Phi0 * np.exp(1j * theta)[:, None])


def estimate_clutter_golub_pereyra_varpro(
    Y_obs: np.ndarray,
    s_a_ext: np.ndarray,
    env: Dict[str, Any],
    prior_reg: float = 1.0,
    n_gn: int = 5,
    init_phases: Optional[Tuple[np.ndarray, np.ndarray]] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    `S4` (`Golub & Pereyra 1973` Full-Sample-Rate Variable Projection `VarPro` under matched `TR 38.803` prior):
    Jointly estimates full-bandwidth sample-by-sample `phi_B[t]` (`1644` samples) and `phi_A[t]` (`1708` samples)
    while analytically projecting out the `6 x Nr = 24` complex clutter amplitudes `C_hat(phi_A, phi_B)` at every
    Gauss-Newton step using exact `O(L^2)` projector identity `(I - P_Q)^H (I - P_Q) == I - P_Q`!
    """
    L_slot = env["L_slot"]
    pre_a = env["pre_a"]
    L_a_ext = env["L_a_ext"]
    Nr = env["Nr"]
    delays_c = env["delays_c"]
    P_b = env["P_prior_b"]
    P_a = env["P_prior_a"]
    t_idx = np.arange(L_slot, dtype=np.int64)

    if init_phases is not None:
        phi_b = init_phases[0].copy()
        phi_a = init_phases[1].copy()
    else:
        phi_b = np.zeros(L_slot, dtype=np.float64)
        phi_a = np.zeros(L_a_ext, dtype=np.float64)

    for _ in range(n_gn):
        Y_d = Y_obs * np.exp(-1j * phi_b)[None, :]  # (Nr, L_slot)
        Phi_a = np.column_stack([
            s_a_ext[pre_a + t_idx - d_q] * np.exp(1j * phi_a[pre_a + t_idx - d_q])
            for d_q in delays_c
        ])  # (L_slot, 6)
        Q_a, R_qr = np.linalg.qr(Phi_a, mode="reduced")
        QtY = Q_a.conj().T @ Y_d.T  # (6, Nr)
        M_c = (Q_a @ QtY).T         # (Nr, L_slot)
        Res = Y_d - M_c             # (Nr, L_slot), `Q_a^H @ Res.T == 0`!
        C_hat = np.linalg.solve(R_qr, QtY).T  # (Nr, 6)
        sig2 = max(float(np.mean(np.abs(Res) ** 2)) * 0.50, 1e-3)

        # Exact Kaufman / Golub-Pereyra Hessian via `(I - P_Qa)^H (I - P_Qa) = I - P_Qa`:
        Qb_D = (Q_a.conj().T[None, :, :] * (-1j * M_c[:, None, :])).reshape(Nr * 6, L_slot)
        H_bb = np.diag(np.sum(np.abs(M_c) ** 2, axis=0)) - np.real(Qb_D.conj().T @ Qb_D)
        rhs_b = np.real(np.sum(np.conj(-1j * M_c) * (-Res), axis=0))

        H_aa = np.zeros((L_a_ext, L_a_ext), dtype=np.float64)
        H_ba = np.zeros((L_slot, L_a_ext), dtype=np.float64)
        Qa_D = np.zeros((Nr * 6, L_a_ext), dtype=np.complex128)
        rhs_a = np.zeros(L_a_ext, dtype=np.float64)

        v_list = []
        idx_list = []
        for q, dq in enumerate(delays_c):
            idx_q = pre_a + t_idx - dq
            vq = -1j * C_hat[:, q:q + 1] * Phi_a[:, q][None, :]  # (Nr, L_slot)
            v_list.append(vq)
            idx_list.append(idx_q)
            rhs_a[idx_q] += np.real(np.sum(np.conj(vq) * (-Res), axis=0))
            Qa_D[:, idx_q] += (Q_a.conj().T[None, :, :] * vq[:, None, :]).reshape(Nr * 6, L_slot)
            H_ba[t_idx, idx_q] += np.real(np.sum(np.conj(-1j * M_c) * vq, axis=0))

        for q in range(6):
            idx_q = idx_list[q]
            vq = v_list[q]
            for q2 in range(6):
                H_aa[idx_q, idx_list[q2]] += np.real(np.sum(np.conj(vq) * v_list[q2], axis=0))

        H_aa -= np.real(Qa_D.conj().T @ Qa_D)
        H_ba -= np.real(Qb_D.conj().T @ Qa_D)

        reg_s = sig2 * float(prior_reg)
        H_full = np.block([
            [H_bb + reg_s * P_b, H_ba],
            [H_ba.T, H_aa + reg_s * P_a],
        ])
        # Exact MAP Gauss-Newton RHS including prior gradient `-reg_s * P @ phi` (`Sol` Step 7 item 5)!
        rhs_full = np.concatenate([
            rhs_b - reg_s * (P_b @ phi_b),
            rhs_a - reg_s * (P_a @ phi_a),
        ])
        d_all = sla.solve(H_full, rhs_full, assume_a="pos", check_finite=False)
        phi_b += 0.85 * np.clip(d_all[:L_slot], -0.45, 0.45)
        phi_a += 0.85 * np.clip(d_all[L_slot:], -0.45, 0.45)
        if float(np.max(np.abs(d_all))) < 0.015:
            break

    # CRITICAL SOL INVARIANT: Return physical 6-column subspace `Q_vp` WITHOUT de-spinning `Y_slot`!
    Phi_vp = build_clutter_basis_phased(s_a_ext, phi_b, phi_a, env)
    return _qr_orthonormal(Phi_vp), phi_b, phi_a


def build_clutter_basis_tv_stap_dpss(s_a_ext: np.ndarray, env: Dict[str, Any], k_tv: int = 12) -> np.ndarray:
    """`S5` (`TV-STAP / DPSS-ECA`): expands each of the 6 clutter taps by `k_tv` smooth time bases."""
    Phi0 = build_clutter_basis_static(s_a_ext, env)  # (L_slot, 6)
    B_tv = env["tv_bases"][k_tv]  # (L_slot, k_tv)
    cols = [Phi0[:, q:q + 1] * B_tv for q in range(6)]
    return _qr_orthonormal(np.hstack(cols))


# =====================================================================
# 4. Post-Projection UL `R3` Equalizer & Constant-Pfa Target GLRT
# =====================================================================
def _extract_slot_fd(Y_td: np.ndarray, env: Dict[str, Any]) -> np.ndarray:
    Nr = env["Nr"]
    M_sym = env["M_sym"]
    L_sym = env["L_sym"]
    L_cp = env["L_cp"]
    N = env["N"]
    out = np.zeros((Nr, M_sym, N), dtype=np.complex128)
    for m in range(M_sym):
        seg = Y_td[:, m * L_sym + L_cp: (m + 1) * L_sym]
        out[:, m, :] = np.fft.fft(seg, axis=-1) / math.sqrt(N)
    return out


def _reconstruct_ul_td_slot(
    H_unw: np.ndarray,
    X_act_slot: np.ndarray,
    phi_ul_sym: np.ndarray,
    env: Dict[str, Any],
) -> np.ndarray:
    """Reconstructs continuous 6-symbol UL slot `(Nr, L_slot)` from `H_unw (Nr, 216)` and `X_act_slot (6, 216)`."""
    Nr = env["Nr"]
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    sc_act = env["sc_active"]
    Y_hat = np.zeros((Nr, M_sym * L_sym), dtype=np.complex128)
    for m in range(M_sym):
        S_fd = np.zeros((Nr, N), dtype=np.complex128)
        S_fd[:, sc_act] = H_unw * X_act_slot[m][None, :]
        s_body = np.fft.ifft(S_fd, axis=-1) * math.sqrt(N)  # (Nr, N)
        s_body_rot = s_body * np.exp(1j * phi_ul_sym[m])[None, :]
        # Prefix CP (extrapolating boundary phase smoothly from `phi_ul_sym[m][0]`)
        cp_part = s_body[:, N - L_cp:] * cmath_exp_fast(float(phi_ul_sym[m, 0]))
        Y_hat[:, m * L_sym: m * L_sym + L_cp] = cp_part
        Y_hat[:, m * L_sym + L_cp: (m + 1) * L_sym] = s_body_rot
    return Y_hat


def compute_blind_target_glrt(
    Y_res_proj: np.ndarray,
    Q_sub: np.ndarray,
    u_tgt_ref: np.ndarray,
    env: Dict[str, Any],
) -> float:
    """
    Sol-compliant post-projection spatial-whitened GLRT statistic at `(tgt_delay, tgt_fd_hz)`:
      1) Projects the nominal target temporal reference `u_tgt_ref` through the EXACT SAME `P_perp`:
         `u_proj = u_tgt_ref - Q_sub @ (Q_sub^H @ u_tgt_ref)`;
      2) Estimates residual spatial noise+interference covariance `R_sp` from outer guard subcarriers
         (blind to `a_tgt`, `sigma_w2`, and target presence!);
      3) Computes exact generalized likelihood ratio `T = ||R_sp^{-1/2} (Y_res_proj @ u_proj^*)||_2^2 / ||u_proj||_2^2`.
    """
    u_proj = u_tgt_ref - Q_sub @ (Q_sub.conj().T @ u_tgt_ref)
    u_norm2 = max(float(np.real(np.vdot(u_proj, u_proj))), 1e-9)

    Y_fd = _extract_slot_fd(Y_res_proj, env)
    G_obs = Y_fd[:, :, env["sc_outer_guard"]].reshape(env["Nr"], -1)
    R_sp = (G_obs @ G_obs.conj().T) / float(G_obs.shape[1])
    tr_m = max(float(np.real(np.trace(R_sp))) / float(env["Nr"]), 1e-8)
    R_reg = 0.85 * R_sp + 0.15 * tr_m * np.eye(env["Nr"], dtype=np.complex128)

    mf_vec = Y_res_proj @ np.conj(u_proj)  # (Nr,)
    stat = float(np.real(np.conj(mf_vec) @ np.linalg.solve(R_reg, mf_vec))) / u_norm2
    return stat


def run_p2_pipeline(
    Y_slot_raw: np.ndarray,
    s_a_ext: np.ndarray,
    u_tgt_ref: np.ndarray,
    info_bits: np.ndarray,
    env: Dict[str, Any],
    clutter_mode: str,
    hyper: Dict[str, Any],
    gifted_clut_phases: Optional[Tuple[np.ndarray, np.ndarray]] = None,
    true_ul_for_diag: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    Nr = env["Nr"]
    sc_act = env["sc_active"]
    sc_guard = env["sc_outer_guard"]
    n_act = len(sc_act)
    p_idx = env["ptrs_rel"]
    d_idx = env["data_rel"]
    irc_load = float(hyper.get("irc_load", 0.12))
    k_ul_dct = int(hyper.get("k_ul_dct", 16))
    B_ul, prec_ul = env["dct_ul_sym"][k_ul_dct]

    def _guard_mse(Y_td_check: np.ndarray) -> float:
        Yf_c = _extract_slot_fd(Y_td_check, env)
        return float(np.mean(np.abs(Yf_c[:, :, sc_guard]) ** 2))

    Q_static = _qr_orthonormal(build_clutter_basis_static(s_a_ext, env))
    Y_proj_static = _proj_rows_perp(Y_slot_raw, Q_static)
    g_mse_static = _guard_mse(Y_proj_static)

    def _build_Q_sub(Y_for_clut: np.ndarray, vp_state: Optional[Tuple[np.ndarray, np.ndarray]]) -> Tuple[np.ndarray, Optional[Tuple[np.ndarray, np.ndarray]]]:
        if clutter_mode == "U_GIFTED":
            assert gifted_clut_phases is not None
            Phi_u = build_clutter_basis_phased(s_a_ext, gifted_clut_phases[0], gifted_clut_phases[1], env)
            return _qr_orthonormal(Phi_u), None
        if clutter_mode == "S1_Static_ECA":
            return Q_static, None
        if clutter_mode == "S2_Shehata_CommonWiener":
            Q_cand = estimate_clutter_shehata_common(Y_for_clut, s_a_ext, env, k_dct=int(hyper.get("k_dct", 256)), n_gn=3)
            if _guard_mse(_proj_rows_perp(Y_slot_raw, Q_cand)) >= 0.85 * g_mse_static:
                return Q_static, None
            return Q_cand, None
        if clutter_mode == "S3_Keskin_DomTap":
            Q_cand = estimate_clutter_keskin_domtap(Y_for_clut, s_a_ext, env, k_dct=int(hyper.get("k_dct", 256)), n_isaa=4)
            if _guard_mse(_proj_rows_perp(Y_slot_raw, Q_cand)) >= 0.85 * g_mse_static:
                return Q_static, None
            return Q_cand, None
        if clutter_mode == "S4_GolubPereyra_VarPro":
            # Early exit if static ECA already achieves clean guard noise floor (`zero excess clutter PN skirt`):
            Yf_s = _extract_slot_fd(Y_proj_static, env)
            p_act = float(np.mean(np.abs(Yf_s[:, :, sc_act]) ** 2))
            # If clutter had +38 dB and PN was ON, static ECA leaves >+15 dB (`>30.0`) on both guard & active!
            if g_mse_static < 0.80 and p_act < 3.0:
                return Q_static, None
            Q_vp, pb, pa = estimate_clutter_golub_pereyra_varpro(
                Y_for_clut, s_a_ext, env,
                prior_reg=float(hyper.get("prior_reg", 10.0)),
                n_gn=4 if vp_state is None else 2,
                init_phases=vp_state,
            )
            if _guard_mse(_proj_rows_perp(Y_slot_raw, Q_vp)) >= 0.85 * g_mse_static:
                return Q_static, None
            return Q_vp, (pb, pa)
        if clutter_mode == "S5_TV_STAP_DPSS":
            return build_clutter_basis_tv_stap_dpss(s_a_ext, env, k_tv=int(hyper.get("k_tv", 12))), None
        raise ValueError(f"Unknown clutter_mode={clutter_mode!r}")

    # Initial Round-0 clutter subspace & orthogonal projection
    Q_sub, vp_state = _build_Q_sub(Y_slot_raw, None)
    Y_proj = _proj_rows_perp(Y_slot_raw, Q_sub)

    def _survival_etas(Q_cur: np.ndarray) -> np.ndarray:
        etas = np.zeros(M_sym, dtype=np.float64)
        for m in range(M_sym):
            i0 = m * L_sym + L_cp
            etas[m] = max(1.0 - float(np.sum(np.abs(Q_cur[i0:i0 + N, :]) ** 2)) / float(N), 0.35)
        return etas

    etas = _survival_etas(Q_sub)

    def _whiten_fd(Y_td_in: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        Y_fd = _extract_slot_fd(Y_td_in, env)
        G_obs = Y_fd[:, :, sc_guard].reshape(Nr, -1)
        R_emp = (G_obs @ G_obs.conj().T) / float(G_obs.shape[1])
        tr_m = max(float(np.real(np.trace(R_emp))) / float(Nr), 1e-8)
        R_reg = (1.0 - irc_load) * R_emp + irc_load * tr_m * np.eye(Nr, dtype=np.complex128)
        ev, eu = np.linalg.eigh(R_reg)
        ev = np.maximum(ev, 1e-9)
        W = (eu * (1.0 / np.sqrt(ev))[None, :]) @ eu.conj().T
        W_inv = (eu * np.sqrt(ev)[None, :]) @ eu.conj().T
        Yw = np.einsum("ij,jmk->imk", W, Y_fd)
        return Yw, W, W_inv

    L_win_ch = 14
    d_grid = np.arange(L_win_ch, dtype=np.float64)[None, :]
    Psi_ch = np.exp(-1j * 2.0 * np.pi * sc_act[:, None] * d_grid / float(N)) / math.sqrt(float(L_win_ch))
    gram_ch0 = Psi_ch.conj().T @ Psi_ch + 0.5 * float(L_win_ch) * np.eye(L_win_ch, dtype=np.complex128)

    Yw_full, W_irc, W_irc_inv = _whiten_fd(Y_proj)

    # Estimate initial UL channel from the 2 `pos1` DMRS symbols `m_rel in (0, 3)` (aligning their relative CPE!)
    H0_ls = (Yw_full[:, 0, sc_act] / etas[0]) * np.conj(env["x_dmrs_ul"][0])[None, :]
    H3_ls = (Yw_full[:, 3, sc_act] / etas[3]) * np.conj(env["x_dmrs_ul"][1])[None, :]
    rel_ang_3 = float(np.angle(np.sum(np.conj(H0_ls) * H3_ls)))
    H_avg_ls = 0.5 * (H0_ls + H3_ls * cmath_exp_fast(-rel_ang_3))
    H_base = (Psi_ch @ np.linalg.solve(gram_ch0, Psi_ch.conj().T @ H_avg_ls.T)).T  # (Nr, 216)

    phi_ul_sym = np.zeros((M_sym, N), dtype=np.float64)
    phi_ul_sym[3, :] = rel_ang_3
    for m in env["data_syms"]:
        ref_p = (etas[m] * H_base[:, p_idx]) * env["x_ptrs_ul"][m][None, :]
        phi_ul_sym[m, :] = float(np.angle(np.sum(np.conj(ref_p) * Yw_full[:, m, sc_act[p_idx]])))

    x_soft_data = np.zeros((len(env["data_syms"]), len(d_idx)), dtype=np.complex128)
    v_soft_data = np.ones((len(env["data_syms"]), len(d_idx)), dtype=np.float64)
    Y_ul_hat_raw = np.zeros_like(Y_slot_raw)
    dec_res = None
    n_r3 = 4

    for r3_it in range(n_r3 + 1):
        # Compensate projection-induced UL self-loss `_proj_rows_onto(Y_ul_hat_raw, Q_sub)` when `r3_it > 0`!
        if r3_it > 0:
            W_prev_inv = W_irc_inv.copy()
            Y_ul_killed = _proj_rows_onto(Y_ul_hat_raw, Q_sub)
            Yw_full, W_irc, W_irc_inv = _whiten_fd(Y_proj + Y_ul_killed)
            # Map `H_base` into the updated `W_irc` coordinate frame (`Sol` Step 7 item 5)!
            H_base = (W_irc @ W_prev_inv) @ H_base

        llrs_list = []
        for s_i, m in enumerate(env["data_syms"]):
            # De-spin symbol `m` in time domain by current `phi_ul_sym[m]` before FFT!
            seg_w = np.fft.ifft(Yw_full[:, m, :], axis=-1) * math.sqrt(N)
            seg_derot = seg_w * np.exp(-1j * phi_ul_sym[m])[None, :]
            Ym_act = (np.fft.fft(seg_derot, axis=-1) / math.sqrt(N))[:, sc_act]

            f_m = etas[m] if r3_it == 0 else 1.0
            mean_rem_v = float(np.mean(v_soft_data[s_i])) if r3_it > 0 else 1.0
            h_pow = float(np.mean(np.sum(np.abs(H_base) ** 2, axis=0)))
            proj_ici_var = (1.0 - etas[m]) * mean_rem_v * h_pow

            H_eff = f_m * H_base[:, d_idx]
            hn2 = np.maximum(np.sum(np.abs(H_eff) ** 2, axis=0), 1e-8)
            mu_hat = np.sum(np.conj(H_eff) * Ym_act[:, d_idx], axis=0) / hn2
            eff_nv = (etas[m] + proj_ici_var) / hn2
            llrs_list.append(tb.qam_demap_llr(mu_hat, eff_nv, mod_order=16))

        dec_res = env["codec"].decode_frame(np.concatenate(llrs_list), info_true=info_bits, maxiter=35)

        if true_ul_for_diag is not None:
            x_soft_data = true_ul_for_diag.copy()
            v_soft_data = np.full_like(v_soft_data, 1e-4)
        else:
            m_s, v_s = tb.qam_soft_moments(dec_res["app_llr"], mod_order=16)
            x_soft_data = m_s.reshape(len(env["data_syms"]), len(d_idx))
            v_soft_data = v_s.reshape(len(env["data_syms"]), len(d_idx))

        X_soft_slot = np.zeros((M_sym, n_act), dtype=np.complex128)
        for d_i, m_d in enumerate(env["dmrs_syms"]):
            X_soft_slot[m_d] = env["x_dmrs_ul"][d_i]
        for s_i, m_s_idx in enumerate(env["data_syms"]):
            X_soft_slot[m_s_idx, p_idx] = env["x_ptrs_ul"][m_s_idx]
            X_soft_slot[m_s_idx, d_idx] = x_soft_data[s_i]

        # Track sub-symbol UL phase `phi_ul_sym[m]` via matched `DCT-Wiener` on each symbol!
        for m in range(M_sym):
            S_fd = np.zeros((Nr, N), dtype=np.complex128)
            S_fd[:, sc_act] = H_base * X_soft_slot[m][None, :]
            s_ref_td = np.fft.ifft(S_fd, axis=-1) * math.sqrt(N)
            y_obs_td = np.fft.ifft(Yw_full[:, m, :], axis=-1) * math.sqrt(N)
            y_derot = y_obs_td * np.exp(-1j * phi_ul_sym[m])[None, :]
            r_td = y_derot - s_ref_td
            w_td = np.sum(np.abs(s_ref_td) ** 2, axis=0)
            rhs_u = np.sum(np.imag(np.conj(s_ref_td) * r_td), axis=0)
            lhs_u = (B_ul.T * w_td[None, :]) @ B_ul + np.diag(prec_ul)
            dphi_u = np.clip(B_ul @ np.linalg.solve(lhs_u, B_ul.T @ rhs_u), -0.35, 0.35)
            phi_ul_sym[m] += 0.7 * dphi_u

        # Re-estimate `H_base` across all 6 de-spun symbols!
        num_h = np.zeros((Nr, n_act), dtype=np.complex128)
        den_h = np.zeros(n_act, dtype=np.float64) + 1.0
        for m in range(M_sym):
            y_td_m = np.fft.ifft(Yw_full[:, m, :], axis=-1) * math.sqrt(N)
            Ym_d = (np.fft.fft(y_td_m * np.exp(-1j * phi_ul_sym[m])[None, :], axis=-1) / math.sqrt(N))[:, sc_act]
            num_h += Ym_d * np.conj(X_soft_slot[m])[None, :]
            den_h += np.abs(X_soft_slot[m]) ** 2
        H_mrc = num_h / den_h[None, :]
        gram_r = Psi_ch.conj().T @ Psi_ch + (1.0 / max(float(np.mean(den_h)), 1.0)) * float(L_win_ch) * np.eye(L_win_ch)
        H_base = (Psi_ch @ np.linalg.solve(gram_r, Psi_ch.conj().T @ H_mrc.T)).T

        H_unw = W_irc_inv @ H_base
        Y_ul_hat_raw = _reconstruct_ul_td_slot(H_unw, X_soft_slot, phi_ul_sym, env)

        # In adaptive phase-tracking steelman arms (`S2, S3, S4`), re-estimate clutter phase on `Y_slot_raw - Y_ul_hat_raw` (`r3_it == 0`)!
        if r3_it == 0 and clutter_mode in ("S2_Shehata_CommonWiener", "S3_Keskin_DomTap", "S4_GolubPereyra_VarPro"):
            Q_sub, vp_state = _build_Q_sub(Y_slot_raw - Y_ul_hat_raw, vp_state)
            Y_proj = _proj_rows_perp(Y_slot_raw, Q_sub)
            etas = _survival_etas(Q_sub)

        # Symmetric fixed `n_r3` outer iterations across ALL arms (`S`, `U`, `C`, `D`) per `Sol` Step 7 item 3!
        if r3_it == n_r3:
            break

    # Final post-UL-cancellation projected residual for weak moving UAV target GLRT!
    Y_ul_proj = _proj_rows_perp(Y_ul_hat_raw, Q_sub)
    Y_sens_res = Y_proj - Y_ul_proj
    t_stat = compute_blind_target_glrt(Y_sens_res, Q_sub, u_tgt_ref, env)
    ber_val = float(np.mean(dec_res["info_hat"] != info_bits))
    return dict(frame_err=float(dec_res["frame_err"]), ber=ber_val, t_stat=t_stat)


# =====================================================================
# 5. Parallel R1 Tuning, SNR Sweep & Constant-Pfa Detection Evaluation
# =====================================================================
_WORKER_ENV: Optional[Dict[str, Any]] = None


def _init_worker(trp_pn_model: str) -> None:
    global _WORKER_ENV
    _WORKER_ENV = build_p2_env(trp_pn_model=trp_pn_model)


def _tune_task(args: Tuple[int, float, List[Tuple[str, Dict[str, Any]]]]) -> List[float]:
    f_seed, snr_db, cand_list = args
    assert _WORKER_ENV is not None
    fr = generate_p2_frame(_WORKER_ENV, snr_ul_db=snr_db, frame_seed=f_seed, target_present=True)
    out = []
    for (aid, hyp) in cand_list:
        r = run_p2_pipeline(fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV, clutter_mode=aid, hyper=hyp)
        out.append(r["frame_err"] + 0.05 * r["ber"])
    return out


def _eval_comm_task(args: Tuple[int, float, str, Dict[str, Any]]) -> Dict[str, float]:
    f_seed, snr_db, best_arm, best_hyp = args
    assert _WORKER_ENV is not None
    fr = generate_p2_frame(_WORKER_ENV, snr_ul_db=snr_db, frame_seed=f_seed, target_present=True)
    zero_b = np.zeros_like(fr["phi_b_slot"])
    zero_a = np.zeros_like(fr["phi_a_ext"])

    r_U = run_p2_pipeline(
        fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode="U_GIFTED", hyper=best_hyp, gifted_clut_phases=(fr["phi_b_slot"], fr["phi_a_ext"]),
    )
    r_S = run_p2_pipeline(
        fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode=best_arm, hyper=best_hyp,
    )
    r_C = run_p2_pipeline(
        fr["y_clean_clut_pn"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode=best_arm, hyper=best_hyp,
    )
    r_U_clean = run_p2_pipeline(
        fr["y_clean_clut_pn"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode="U_GIFTED", hyper=best_hyp, gifted_clut_phases=(zero_b, zero_a),
    )
    r_D = run_p2_pipeline(
        fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode=best_arm, hyper=best_hyp, true_ul_for_diag=fr["x_data_true"],
    )
    r_C_noclut = run_p2_pipeline(
        fr["y_noclutter"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode="S1_Static_ECA", hyper=best_hyp,
    )
    return dict(
        U_imp=r_U["frame_err"],
        S_imp=r_S["frame_err"],
        C_clean_S=r_C["frame_err"],
        U_clean=r_U_clean["frame_err"],
        D_true_data=r_D["frame_err"],
        C_noclutter_scope=r_C_noclut["frame_err"],
    )


def _eval_det_task(args: Tuple[int, float, bool, str, Dict[str, Any]]) -> Dict[str, float]:
    f_seed, snr_db, tgt_on, best_arm, best_hyp = args
    assert _WORKER_ENV is not None
    fr = generate_p2_frame(_WORKER_ENV, snr_ul_db=snr_db, frame_seed=f_seed, target_present=tgt_on)
    r_U = run_p2_pipeline(
        fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode="U_GIFTED", hyper=best_hyp, gifted_clut_phases=(fr["phi_b_slot"], fr["phi_a_ext"]),
    )
    r_S = run_p2_pipeline(
        fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode=best_arm, hyper=best_hyp,
    )
    r_C = run_p2_pipeline(
        fr["y_clean_clut_pn"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode=best_arm, hyper=best_hyp,
    )
    r_D = run_p2_pipeline(
        fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"], _WORKER_ENV,
        clutter_mode=best_arm, hyper=best_hyp, true_ul_for_diag=fr["x_data_true"],
    )
    return dict(U=r_U["t_stat"], S=r_S["t_stat"], C=r_C["t_stat"], D=r_D["t_stat"])


def _summarize_constant_pfa(
    T_cal: Sequence[float], T_val: Sequence[float], T_h1: Sequence[float], pfa_target: float = 0.05
) -> Dict[str, Any]:
    cal = np.sort(np.asarray(T_cal, dtype=np.float64))
    val = np.asarray(T_val, dtype=np.float64)
    h1 = np.asarray(T_h1, dtype=np.float64)
    n_c = len(cal)
    # Order-statistic threshold `k = min(ceil((1 - pfa)*(n_c + 1)), n_c) - 1` guarantees finite-sample Pfa <= target
    k_idx = min(max(int(math.ceil((1.0 - pfa_target) * (n_c + 1))) - 1, 0), n_c - 1)
    tau = float(cal[k_idx])
    pfa_val = float(np.mean(val > tau))
    pd_val = float(np.mean(h1 > tau))
    return dict(
        pfa_target=pfa_target,
        threshold_tau=tau,
        pfa_empirical_val=pfa_val,
        pd_at_pfa=pd_val,
        median_T_H0_val=float(np.median(val)),
        median_T_H1=float(np.median(h1)),
    )


def execute_p2_suite(
    trp_pn_model: str,
    snr_grid: Sequence[float],
    n_tune: int,
    n_eval: int,
    n_det: int,
    workers: int,
    seed_base: int,
) -> Dict[str, Any]:
    t0 = time.time()
    cand_list: List[Tuple[str, Dict[str, Any]]] = [
        ("S1_Static_ECA", {"irc_load": 0.10, "k_ul_dct": 16}),
        ("S2_Shehata_CommonWiener", {"irc_load": 0.10, "k_dct": 256, "k_ul_dct": 16}),
        ("S3_Keskin_DomTap", {"irc_load": 0.10, "k_dct": 256, "k_ul_dct": 16}),
        ("S4_GolubPereyra_VarPro", {"irc_load": 0.10, "prior_reg": 0.05, "k_ul_dct": 16}),
        ("S4_GolubPereyra_VarPro", {"irc_load": 0.10, "prior_reg": 0.25, "k_ul_dct": 16}),
        ("S4_GolubPereyra_VarPro", {"irc_load": 0.10, "prior_reg": 1.0, "k_ul_dct": 16}),
        ("S4_GolubPereyra_VarPro", {"irc_load": 0.10, "prior_reg": 4.0, "k_ul_dct": 16}),
        ("S4_GolubPereyra_VarPro", {"irc_load": 0.10, "prior_reg": 16.0, "k_ul_dct": 16}),
        ("S5_TV_STAP_DPSS", {"irc_load": 0.10, "k_tv": 12, "k_ul_dct": 16}),
        ("S5_TV_STAP_DPSS", {"irc_load": 0.10, "k_tv": 18, "k_ul_dct": 16}),
    ]
    tune_snrs = [8.0, 12.0]

    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(trp_pn_model,)) as ex:
        tune_jobs = [
            (seed_base + 1000 * s_i + f_i, snr, cand_list)
            for s_i, snr in enumerate(tune_snrs)
            for f_i in range(n_tune)
        ]
        tune_mat = np.array(list(ex.map(_tune_task, tune_jobs)), dtype=np.float64)
        mean_tune = np.mean(tune_mat, axis=0)
        best_idx = int(np.argmin(mean_tune))
        best_arm, best_hyp = cand_list[best_idx]

        arms = ("U_imp", "S_imp", "C_clean_S", "U_clean", "D_true_data", "C_noclutter_scope")
        err_mats = {a: np.zeros((len(snr_grid), n_eval), dtype=np.float64) for a in arms}
        for s_i, snr in enumerate(snr_grid):
            eval_jobs = [
                (seed_base + 100000 + s_i * 10000 + f_i, float(snr), best_arm, best_hyp)
                for f_i in range(n_eval)
            ]
            for f_i, r_d in enumerate(ex.map(_eval_comm_task, eval_jobs)):
                for a in arms:
                    err_mats[a][s_i, f_i] = r_d[a]

        det_summary = {}
        raw_det_stats = {}
        if n_det > 0:
            snr_det = 14.0
            cal_jobs = [(seed_base + 500000 + i, snr_det, False, best_arm, best_hyp) for i in range(n_det)]
            val_jobs = [(seed_base + 600000 + i, snr_det, False, best_arm, best_hyp) for i in range(n_det)]
            h1_jobs = [(seed_base + 700000 + i, snr_det, True, best_arm, best_hyp) for i in range(n_det)]
            cal_res = list(ex.map(_eval_det_task, cal_jobs))
            val_res = list(ex.map(_eval_det_task, val_jobs))
            h1_res = list(ex.map(_eval_det_task, h1_jobs))
            for d_arm in ("U", "S", "C", "D"):
                t_cal = [float(x[d_arm]) for x in cal_res]
                t_val = [float(x[d_arm]) for x in val_res]
                t_h1 = [float(x[d_arm]) for x in h1_res]
                det_summary[d_arm] = _summarize_constant_pfa(t_cal, t_val, t_h1, pfa_target=0.05)
                raw_det_stats[d_arm] = dict(
                    T_H0_cal=[round(v, 6) for v in t_cal],
                    T_H0_val=[round(v, 6) for v in t_val],
                    T_H1=[round(v, 6) for v in t_h1],
                )

    verdict = r27.evaluate_r27_criterion_v2(
        snr_grid=snr_grid,
        err_matrix_by_arm={k: err_mats[k] for k in ("U_imp", "S_imp", "C_clean_S", "U_clean", "D_true_data")},
    )
    verdict["fer_C_noclutter_scope"] = [float(np.mean(err_mats["C_noclutter_scope"][i])) for i in range(len(snr_grid))]

    return dict(
        trp_pn_model=trp_pn_model,
        elapsed_sec=round(time.time() - t0, 2),
        r1_selected_arm=best_arm,
        r1_selected_hyper=best_hyp,
        r1_tune_scores={
            f"{i}:{aid}:{hyp}": round(float(mean_tune[i]), 6)
            for i, (aid, hyp) in enumerate(cand_list)
        },
        verdict=verdict,
        target_detection_at_14dB=det_summary,
        raw_detection_statistics=raw_det_stats,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--n-eval", type=int, default=220)
    ap.add_argument("--n-tune", type=int, default=20)
    ap.add_argument("--n-det", type=int, default=220)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--run-bs-scope", action="store_true")
    ap.add_argument("--seed-base", type=int, default=20340000)
    ap.add_argument("--out", type=str, default=str(SCRIPT_DIR / "p2_out.json"))
    args = ap.parse_args()

    snr_grid = [2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0]
    n_eval = 16 if args.smoke else int(args.n_eval)
    n_tune = 8 if args.smoke else int(args.n_tune)
    n_det = 24 if args.smoke else int(args.n_det)
    workers = min(max(int(args.workers), 1), 16)
    seed_base = 20270850 if args.smoke else int(args.seed_base)

    primary = execute_p2_suite(
        trp_pn_model="TABLE_61101_3",
        snr_grid=snr_grid,
        n_tune=n_tune,
        n_eval=n_eval,
        n_det=n_det,
        workers=workers,
        seed_base=seed_base,
    )
    scope = {}
    if args.run_bs_scope and not args.smoke:
        scope["TRP_BS_MODEL2"] = execute_p2_suite(
            trp_pn_model="BS_MODEL2",
            snr_grid=snr_grid,
            n_tune=n_tune,
            n_eval=120,
            n_det=0,
            workers=workers,
            seed_base=seed_base + 50000,
        )

    cfg = dict(
        probe_id="P2_FR2_2_60GHz_Bistatic_ISAC_BeyondCP_Clutter",
        fc_ghz=60.0,
        scs_khz=120.0,
        N_fft=256,
        L_cp=18,
        M_sym=6,
        Nr=4,
        delays_clutter=[3, 19, 28, 37, 48, 58],
        cnr_db=38.0,
        tgt_delay=24,
        tgt_fd_hz=38.0e3,
        tgt_snr_per_sample_db=-38.0,
        seed_base=seed_base,
        snr_grid=snr_grid,
        n_tune=n_tune,
        n_eval=n_eval,
        n_det=n_det,
        workers=workers,
        smoke=bool(args.smoke),
    )
    doc = r27.save_r27_json(Path(args.out), config=cfg, payload=dict(primary_table3=primary, scope_readouts=scope))
    v = doc["primary_table3"]["verdict"]
    print(f"[P2] mode={v['readout_mode']} HIT={v['hit']} cat={v['death_category']} R1={primary['r1_selected_arm']} tune={primary['r1_tune_scores']}")
    print(f"     SNR@0.1={v['snr_at_0p1']} u_clean_diff={v['u_clean_diff_db']}")
    print(f"     FER_U={v['fer_raw']['U_imp']}")
    print(f"     FER_S={v['fer_raw']['S_imp']}")
    print(f"     FER_C={v['fer_raw']['C_clean_S']}")
    print(f"     FER_D={v['fer_raw']['D_true_data']}")
    if "headroom_S_minus_U_db" in v:
        print(f"     S-U={v['headroom_S_minus_U_db']:+.3f} dB {v['headroom_ci95_db']} | S-C={v['net_headroom_S_minus_C_db']:+.3f} dB {v['net_headroom_ci95_db']}")
    elif "top2_points" in v:
        print(f"     top2={v['top2_points']}")
    print(f"     Detection@14dB: {primary['target_detection_at_14dB']}")


if __name__ == "__main__":
    main()
