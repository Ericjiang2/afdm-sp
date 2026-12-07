#!/usr/bin/env python3
"""
Round 27 Probe P4 (`runner-g`):
Ka-Band 29.55 GHz NTN Degraded-GNSS Super-CP Differential Timing (`dn_k in {0, 34, 16, 48} > L_cp = 18`)
4-Port Same-Comb `FD-OCC` (`TS 38.211 Table 6.4.1.1.3-1`) MU-MIMO Uplink Reception (`K = 4, Nr = 4`).

Strictly implements frozen `ideas/r27/g_predictions.md` §2 (`P4`, post-Sol audit):
  - Standard geometry: `fc = 29.55 GHz`, `df = 60 kHz` (`TS 38.101-5`), `N = 256` (`fs = 15.36 MHz`),
    `L_cp = 18` (`L_sym = 274`), `M_sym = 6` consecutive OFDM symbols inside an 8-symbol continuous
    stream (`slot_start = 274`, ADC buffer `L_obs = L_slot + 64 = 1708` samples); active `16 PRB = 192`
    subcarriers `[32..223]` + `64` outer carrier guard subcarriers `[0..31, 224..255]`.
  - `K = 4` co-scheduled `16-QAM R=1/2` LDPC users -> `Nr = 4` satellite multi-beam feed ports:
      * `TS 38.211 §6.4.1.1.3 Table 6.4.1.1.3-1` Type-1 single-symbol 4-port `FD-OCC` DMRS at `pos1`
        symbols `m_rel in {1, 4}`:
          - Ports `{0, 1}` share even comb `delta = 0` (`[+1,+1]` vs `[+1,-1]`), `dn = (0, 34)` (`diff = 34 > 18`);
          - Ports `{2, 3}` share odd comb `delta = 1` (`[+1,+1]` vs `[+1,-1]`), `dn = (16, 48)` (`diff = 32 > 18`);
      * Orthogonal multi-port PT-RS (`8` tones/user/data symbol, `32` PT-RS tones total + `160` shared
        data tones on `data_syms = (0, 2, 3, 5)` -> `640` data REs = `2560` coded bits/user);
      * Well-conditioned full-rank `4 x 4` spatial channel (`3` taps `[0, 1, 3]`), residual post-GNSS
        Doppler `f_d in [-2.5, +2.5] kHz`, and independent `Table 6.1.10.1-1 @ 29.55 GHz` UE phase noise.
  - Four arms (`U, S, C, D`), readout = paired 4-user mean FER:
      * `U`: gifted true `(H_k, dn_k, f_d_k, phi_k[n])`, running cross-block banded `MIMO-LMMSE + 4-round R3 TD-PIC`;
      * `S = R1_best({S1_Standard_FDOCC, S2_JointCrossComb_BandedLMMSE, S3_CrossBlock_SAGE_BandedLMMSE}) + 4-round R3`;
      * `C`: synchronous (`dn_k = 0`, inside CP) + UE PN & residual CFO OFF (multipath & `4x4` spatial
        conditioning strictly identical!), running the same `S*`;
      * `D`: feeds true 4-user data symbols inside `S*`'s `R3` loop.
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
# 1. P4 Geometry & TS 38.211 Table 6.4.1.1.3-1 4-Port FD-OCC Setup
# =====================================================================
def build_p4_env() -> Dict[str, Any]:
    N = 256
    L_cp = 18
    L_sym = N + L_cp  # 274
    M_sym = 6
    M_stream = 8  # continuous symbols `0..7`, evaluated slot is `1..6` (`slot_start = 274`)
    slot_start = L_sym
    L_slot = M_sym * L_sym  # 1644
    pad_post = 64  # receiver ADC overhang covering max TOA `48` on `m_rel = 5`
    L_obs = L_slot + pad_post  # 1708
    fs_hz = 256.0 * 60.0e3  # 15.36 MHz
    K_usr = 4
    Nr = 4

    sc_outer_guard = np.concatenate([np.arange(0, 32), np.arange(224, 256)]).astype(np.int64)  # 64
    sc_active = np.arange(32, 224, dtype=np.int64)  # 192 (16 PRB)
    n_act = len(sc_active)

    dmrs_syms = (1, 4)
    data_syms = (0, 2, 3, 5)

    # Orthogonal multi-port PT-RS: 8 groups of 24 tones; user `u` owns offset `4 + 2*u` (`0` power from other ports)
    ptrs_by_u = [np.arange(4 + 2 * u, n_act, 24, dtype=np.int64) for u in range(K_usr)]  # 8 tones each
    all_ptrs = np.sort(np.concatenate(ptrs_by_u))  # 32 tones
    data_rel = np.setdiff1d(np.arange(n_act, dtype=np.int64), all_ptrs)  # 160 shared data tones/sym
    codec = r27.FrameLDPCCodec(n_coded_bits=len(data_syms) * len(data_rel) * 4, max_cb_bits=1296, seed=20260726)

    pn_ue = r27.build_pn_synthesizer(fs_hz=fs_hz, model_name="TABLE_61101_1", fc_ghz=29.55, n_fft_pn=65536)
    B_sym12, prec_sym12 = r27.build_matched_dct_wiener_basis(N, 12, pn_ue, prior_scale=1.0)

    # TS 38.211 Table 6.4.1.1.3-1 Type-1 4-port FD-OCC DMRS grids on `sc_active` (`192` tones):
    # Ports {0, 1}: even comb `0, 2, ..., 190` (`48` pairs of `(4p, 4p+2)`), `w_f = [+1,+1]` vs `[+1,-1]`, scaled by `sqrt(2)` for unit symbol power!
    # Ports {2, 3}: odd comb `1, 3, ..., 191` (`48` pairs of `(4p+1, 4p+3)`), `w_f = [+1,+1]` vs `[+1,-1]`, scaled by `sqrt(2)`!
    rng_p = np.random.default_rng(20270404)
    qpsk_pts = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j], dtype=np.complex128) / math.sqrt(2.0)
    X_dmrs_ports = np.zeros((K_usr, len(dmrs_syms), n_act), dtype=np.complex128)
    scale_comb = math.sqrt(2.0)
    for d_i in range(len(dmrs_syms)):
        base_even = qpsk_pts[rng_p.integers(0, 4, size=n_act // 4)]  # 48 pairs
        base_odd = qpsk_pts[rng_p.integers(0, 4, size=n_act // 4)]   # 48 pairs
        for p in range(n_act // 4):
            # Even comb pair `(4*p, 4*p + 2)`
            X_dmrs_ports[0, d_i, 4 * p] = scale_comb * base_even[p]
            X_dmrs_ports[0, d_i, 4 * p + 2] = scale_comb * base_even[p]
            X_dmrs_ports[1, d_i, 4 * p] = scale_comb * base_even[p]
            X_dmrs_ports[1, d_i, 4 * p + 2] = -scale_comb * base_even[p]
            # Odd comb pair `(4*p + 1, 4*p + 3)`
            X_dmrs_ports[2, d_i, 4 * p + 1] = scale_comb * base_odd[p]
            X_dmrs_ports[2, d_i, 4 * p + 3] = scale_comb * base_odd[p]
            X_dmrs_ports[3, d_i, 4 * p + 1] = scale_comb * base_odd[p]
            X_dmrs_ports[3, d_i, 4 * p + 3] = -scale_comb * base_odd[p]

    x_ptrs_ports = qpsk_pts[rng_p.integers(0, 4, size=(K_usr, M_sym, 8))] * 2.0  # boosted 4x power (`1/4` duty cycle)

    # Precompute time-domain DMRS symbol waveforms (`blk_dmrs[u, d_i]` of length `L_sym = 274`) for TOA/SAGE acquisition!
    blk_dmrs = np.zeros((K_usr, len(dmrs_syms), L_sym), dtype=np.complex128)
    for u in range(K_usr):
        for d_i in range(len(dmrs_syms)):
            Xf = np.zeros(N, dtype=np.complex128)
            Xf[sc_active] = X_dmrs_ports[u, d_i]
            blk_dmrs[u, d_i] = tb.add_cpp_prefix(np.fft.ifft(Xf) * math.sqrt(N), L_cp, c1=0.0)

    # Residual arrival timing offsets `[0, 34, 16, 48]` (`same set {0, 16, 34, 48}` from `g_predictions.md`,
    # paired on `{0, 1}` -> `(0, 34)` and `{2, 3}` -> `(16, 48)` so same-comb differential TOAs are `34, 32 > L_cp = 18`!)
    dn_true = [0, 34, 16, 48]

    return dict(
        N=N,
        L_cp=L_cp,
        L_sym=L_sym,
        M_sym=M_sym,
        M_stream=M_stream,
        slot_start=slot_start,
        L_slot=L_slot,
        pad_post=pad_post,
        L_obs=L_obs,
        fs_hz=fs_hz,
        K_usr=K_usr,
        Nr=Nr,
        dn_true=dn_true,
        sc_outer_guard=sc_outer_guard,
        sc_active=sc_active,
        dmrs_syms=dmrs_syms,
        data_syms=data_syms,
        ptrs_by_u=ptrs_by_u,
        data_rel=data_rel,
        codec=codec,
        pn_ue=pn_ue,
        B_sym12=B_sym12,
        prec_sym12=prec_sym12,
        X_dmrs_ports=X_dmrs_ports,
        x_ptrs_ports=x_ptrs_ports,
        blk_dmrs=blk_dmrs,
    )


# =====================================================================
# 2. Forward Multi-User Asynchronous Super-CP Channel Synthesis
# =====================================================================
def generate_p4_frame(env: Dict[str, Any], snr_db: float, frame_seed: int) -> Dict[str, Any]:
    rng = np.random.default_rng(frame_seed)
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    M_stream = env["M_stream"]
    slot_start = env["slot_start"]
    L_obs = env["L_obs"]
    fs_hz = env["fs_hz"]
    K_usr = env["K_usr"]
    Nr = env["Nr"]
    sc_act = env["sc_active"]
    L_tot = M_stream * L_sym + 80

    infos = []
    x_data_true = np.zeros((K_usr, len(env["data_syms"]), len(env["data_rel"])), dtype=np.complex128)
    s_streams = []

    for u in range(K_usr):
        inf_u, cod_u = env["codec"].encode_frame(rng)
        infos.append(inf_u)
        xd_u = tb.qam_map(cod_u, mod_order=16).reshape(len(env["data_syms"]), len(env["data_rel"]))
        x_data_true[u] = xd_u

        X_u = np.zeros((M_stream, N), dtype=np.complex128)
        for m_bg in (0, 7):
            X_u[m_bg, sc_act] = tb.qam_map(rng.integers(0, 2, size=len(sc_act) * 4, dtype=np.int64), mod_order=16)
        for d_i, m_d in enumerate(env["dmrs_syms"]):
            X_u[1 + m_d, sc_act] = env["X_dmrs_ports"][u, d_i]
        for s_i, m_s in enumerate(env["data_syms"]):
            X_u[1 + m_s, sc_act[env["ptrs_by_u"][u]]] = env["x_ptrs_ports"][u, m_s]
            X_u[1 + m_s, sc_act[env["data_rel"]]] = xd_u[s_i]

        blks = [tb.add_cpp_prefix(np.fft.ifft(X_u[m]) * math.sqrt(N), L_cp, c1=0.0) for m in range(M_stream)]
        s_u = np.concatenate(blks)
        s_pad = np.zeros(L_tot, dtype=np.complex128)
        s_pad[:len(s_u)] = s_u
        s_streams.append(s_pad)

    # Well-conditioned full-rank `4 x 4` spatial satellite feed matrix + 3-tap multipath `[0, 1, 3]`
    Z_sp = (rng.standard_normal((Nr, K_usr)) + 1j * rng.standard_normal((Nr, K_usr))) / math.sqrt(2.0)
    Q_orth, _ = np.linalg.qr(Z_sp)
    A_spatial = 0.70 * math.sqrt(float(Nr)) * Q_orth + 0.30 * Z_sp
    # Normalize each column of `A_spatial` so `||A_spatial[:, u]||_2^2 == Nr` (unit per-RX-chain power per user!)
    A_spatial = A_spatial * (math.sqrt(float(Nr)) / np.linalg.norm(A_spatial, axis=0))[None, :]

    delays_mp = [0, 1, 3]
    pdp_mp = np.array([0.68, 0.21, 0.11], dtype=np.float64)
    H_true_act = np.zeros((Nr, K_usr, len(sc_act)), dtype=np.complex128)
    gains_mp_all = np.zeros((Nr, K_usr, 3), dtype=np.complex128)
    for u in range(K_usr):
        g_taps = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) * np.sqrt(pdp_mp / 2.0)
        # Small independent spatial perturbation on secondary taps
        G_sec = (rng.standard_normal((Nr, 3)) + 1j * rng.standard_normal((Nr, 3))) / math.sqrt(2.0)
        G_u = 0.85 * A_spatial[:, u:u + 1] * g_taps[None, :] + 0.15 * G_sec * np.sqrt(pdp_mp[None, :])
        gains_mp_all[:, u, :] = G_u
        for q, d_q in enumerate(delays_mp):
            H_true_act[:, u, :] += G_u[:, q:q + 1] * np.exp(-1j * 2.0 * np.pi * sc_act[None, :] * d_q / float(N))

    fds_hz = [float(rng.uniform(-2500.0, 2500.0)) for _ in range(K_usr)]
    phis_tot = [r27.sample_pn_trajectory(rng, env["pn_ue"], L_tot, enabled=True) for _ in range(K_usr)]

    t_tot = np.arange(L_tot, dtype=np.float64)
    Y_imp_tot = np.zeros((Nr, L_tot), dtype=np.complex128)
    Y_clean_tot = np.zeros((Nr, L_tot), dtype=np.complex128)
    phi_total_slot = np.zeros((K_usr, M_sym, N), dtype=np.float64)

    for u in range(K_usr):
        dn_u = int(env["dn_true"][u])
        phase_u = 2.0 * math.pi * fds_hz[u] * t_tot / fs_hz + phis_tot[u]
        s_mod_imp = s_streams[u] * np.exp(1j * phase_u)
        s_mod_cln = s_streams[u]  # C: `dn = 0`, `PN = 0`, `f_d = 0`!
        for q, d_q in enumerate(delays_mp):
            d_imp = dn_u + d_q
            if d_imp == 0:
                Y_imp_tot += gains_mp_all[:, u, q:q + 1] * s_mod_imp[None, :]
            else:
                Y_imp_tot[:, d_imp:] += gains_mp_all[:, u, q:q + 1] * s_mod_imp[:-d_imp][None, :]
            if d_q == 0:
                Y_clean_tot += gains_mp_all[:, u, q:q + 1] * s_mod_cln[None, :]
            else:
                Y_clean_tot[:, d_q:] += gains_mp_all[:, u, q:q + 1] * s_mod_cln[:-d_q][None, :]

        # Store true intra-symbol phase `phi_total_slot[u, m, :]` at user `u`'s arrival window `slot_start + dn_u + m*L_sym + L_cp`!
        for m in range(M_sym):
            i0 = slot_start + m * L_sym + L_cp  # emission index in `s_streams[u]`!
            phi_total_slot[u, m, :] = phase_u[i0: i0 + N]

    sigma_w2 = 10.0 ** (-float(snr_db) / 10.0)
    noise = (rng.standard_normal((Nr, L_obs)) + 1j * rng.standard_normal((Nr, L_obs))) * math.sqrt(sigma_w2 / 2.0)

    return dict(
        infos=infos,
        x_data_true=x_data_true,
        H_true_act=H_true_act,
        dn_true=list(env["dn_true"]),
        phi_total_slot=phi_total_slot,
        y_imp=Y_imp_tot[:, slot_start: slot_start + L_obs] + noise,
        y_clean=Y_clean_tot[:, slot_start: slot_start + L_obs] + noise,
    )


# =====================================================================
# 3. Channel/TOA Acquisition (`S1` FD-OCC, `S2` Joint-Comb, `S3` Cross-Block SAGE)
# =====================================================================
def _est_noise_guard(Y_obs: np.ndarray, env: Dict[str, Any]) -> float:
    N = env["N"]
    L_cp = env["L_cp"]
    F0 = np.fft.fft(Y_obs[:, L_cp: L_cp + N], axis=-1) / math.sqrt(N)
    return max(float(np.mean(np.abs(F0[:, env["sc_outer_guard"]]) ** 2)), 1e-4)


def _acquire_s1_standard_fdocc(Y_obs: np.ndarray, env: Dict[str, Any], sig2: float) -> Tuple[np.ndarray, List[int], np.ndarray]:
    """
    `S1`: Standard synchronous `TS 38.211 Table 6.4.1.1.3-1` 4-port `FD-OCC` despreading + LMMSE smoothing.
    Assumes `dn_hat = [0, 0, 0, 0]` (standard CP-synchronous gNB/satellite FFT window).
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    Nr = env["Nr"]
    K_usr = env["K_usr"]
    sc_act = env["sc_active"]
    n_act = len(sc_act)

    # Extract FFT on `dmrs_syms = (1, 4)`
    Yd = []
    for m_d in env["dmrs_syms"]:
        seg = Y_obs[:, m_d * L_sym + L_cp: (m_d + 1) * L_sym]
        Yd.append((np.fft.fft(seg, axis=-1) / math.sqrt(N))[:, sc_act])  # (Nr, 192)

    # Despread pairs `(4p, 4p+2)` for `{0, 1}` and `(4p+1, 4p+3)` for `{2, 3}` on `m_d = 1` and `m_d = 4`
    H_est = np.zeros((Nr, K_usr, n_act), dtype=np.complex128)
    phi_sym = np.zeros((K_usr, env["M_sym"], N), dtype=np.float64)
    n_pairs = n_act // 4  # 48

    for u, comb_off, sign_2nd in ((0, 0, +1.0), (1, 0, -1.0), (2, 1, +1.0), (3, 1, -1.0)):
        idx_a = 4 * np.arange(n_pairs) + comb_off
        idx_b = idx_a + 2
        # Despread on DMRS symbol 0 (`m_rel = 1`) and symbol 1 (`m_rel = 4`)
        X0_a = env["X_dmrs_ports"][u, 0, idx_a]  # amplitude sqrt(2)
        H0_pair = 0.5 * (Yd[0][:, idx_a] / X0_a[None, :] + Yd[0][:, idx_b] / (sign_2nd * X0_a[None, :])) * math.sqrt(2.0) * (1.0 / math.sqrt(2.0))
        # Wait: verify exact normalization! `Yd[0, idx_a] = H_0 * (+sqrt(2)*b) + H_1 * (+sqrt(2)*b)`!
        # Divide `Yd[0, idx_a]` by `X_dmrs_ports[u, 0, idx_a]` (`= +sqrt(2)*b`) -> `H_0 + H_1`!
        # Divide `Yd[0, idx_b]` by `X_dmrs_ports[u, 0, idx_b]` (`= ±sqrt(2)*b`) -> `H_0 ± (±H_1) = H_0 - H_1`?
        # Check: for `u = 0`, `X[0, idx_a] = +s`, `X[0, idx_b] = +s`, while `X[1, idx_a] = +s`, `X[1, idx_b] = -s`!
        # So `0.5 * (Y[idx_a]/X[u, idx_a] + Y[idx_b]/X[u, idx_b])` EQUALS `H_u` EXACTLY when `H` is flat across `(idx_a, idx_b)`!
        H_d0 = 0.5 * (Yd[0][:, idx_a] / env["X_dmrs_ports"][u, 0, idx_a][None, :]
                      + Yd[0][:, idx_b] / env["X_dmrs_ports"][u, 0, idx_b][None, :])
        H_d1 = 0.5 * (Yd[1][:, idx_a] / env["X_dmrs_ports"][u, 1, idx_a][None, :]
                      + Yd[1][:, idx_b] / env["X_dmrs_ports"][u, 1, idx_b][None, :])

        # Estimate phase slope between `m_rel = 1` and `m_rel = 4` (`3` symbols apart)
        d_ang = float(np.angle(np.sum(np.conj(H_d0) * H_d1)))
        slope_sym = d_ang / 3.0
        for m in range(env["M_sym"]):
            phi_sym[u, m, :] = slope_sym * (m - 1)

        H_pair_avg = 0.5 * (H_d0 + H_d1 * cmath_exp_fast(-d_ang))  # (Nr, 48) at centers `idx_a + 1`
        sc_centers = sc_act[idx_a] + 1.0
        L_w = 8
        dg = np.arange(L_w, dtype=np.float64)[None, :]
        P_c = np.exp(-1j * 2.0 * np.pi * sc_centers[:, None] * dg / float(N))
        P_f = np.exp(-1j * 2.0 * np.pi * sc_act[:, None] * dg / float(N))
        coef = np.linalg.solve(P_c.conj().T @ P_c + sig2 * np.eye(L_w), P_c.conj().T @ H_pair_avg.T)
        H_est[:, u, :] = (P_f @ coef).T

    return H_est, [0, 0, 0, 0], phi_sym


def _estimate_toa_and_cfo_2d_corr(
    Y_obs: np.ndarray, u: int, env: Dict[str, Any], max_dn: int = 56
) -> Tuple[int, float]:
    """
    2D `(dn, f_d)` coherent-across-two-DMRS (`m_rel = 1, 4`) time-domain matched filter for port `u`!
    Used by both `S2` and `S3` (`SAGE`).
    """
    L_sym = env["L_sym"]
    fs_hz = env["fs_hz"]
    b0 = env["blk_dmrs"][u, 0]  # length 274
    b1 = env["blk_dmrs"][u, 1]  # length 274
    t_loc = np.arange(L_sym, dtype=np.float64)
    # Step 1: Noncoherent energy across the two DMRS blocks `|c0|^2 + |c1|^2` over `dn = 0..max_dn` (Doppler-insensitive!)
    c0_mat = np.zeros((env["Nr"], max_dn + 1), dtype=np.complex128)
    c1_mat = np.zeros((env["Nr"], max_dn + 1), dtype=np.complex128)
    for dn in range(max_dn + 1):
        s0 = 1 * L_sym + dn
        s1 = 4 * L_sym + dn
        c0_mat[:, dn] = Y_obs[:, s0: s0 + L_sym] @ np.conj(b0)
        c1_mat[:, dn] = Y_obs[:, s1: s1 + L_sym] @ np.conj(b1)

    prof = np.sum(np.abs(c0_mat) ** 2 + np.abs(c1_mat) ** 2, axis=0)
    # Notice multipath `[0, 1, 3]` puts dominant peak at `dn_true` or `dn_true + 1`; pick leading edge (>= 0.45 * peak within 3 samples before argmax)
    pk_dn = int(np.argmax(prof))
    dn_hat = pk_dn
    for d_try in range(max(0, pk_dn - 3), pk_dn):
        if prof[d_try] >= 0.45 * prof[pk_dn]:
            dn_hat = d_try
            break

    # Step 2: Fine CFO search `f_d in [-2800, +2800] Hz` at `dn_hat` using cross-DMRS phase `3 * L_sym` (`822` samples -> 18.7 kHz unambiguous? Wait: `fs / 822 = 15.36e6 / 822 = 18.68 kHz`, so `±2.5 kHz` is `100%` UNAMBIGUOUS inside `[-pi, +pi]`!!)
    phase_diff_3sym = float(np.angle(np.sum(np.conj(c0_mat[:, dn_hat]) * c1_mat[:, dn_hat])))
    fd_hat = phase_diff_3sym * fs_hz / (2.0 * math.pi * 3.0 * float(L_sym))
    # Refine `dn_hat` around `dn_hat ± 2` after de-spinning by `fd_hat`!
    rot0 = np.exp(-1j * 2.0 * math.pi * fd_hat * t_loc / fs_hz)
    rot1 = np.exp(-1j * 2.0 * math.pi * fd_hat * (t_loc + 3.0 * L_sym) / fs_hz)
    best_sc = -1.0
    best_dn2 = dn_hat
    for d_try in range(max(0, dn_hat - 2), min(max_dn, dn_hat + 2) + 1):
        s0 = 1 * L_sym + d_try
        s1 = 4 * L_sym + d_try
        v0 = (Y_obs[:, s0: s0 + L_sym] * rot0[None, :]) @ np.conj(b0)
        v1 = (Y_obs[:, s1: s1 + L_sym] * rot1[None, :]) @ np.conj(b1)
        sc = float(np.sum(np.abs(v0 + v1) ** 2))
        if sc > best_sc:
            best_sc = sc
            best_dn2 = d_try
    # Prefer earliest tap within 85% of peak so `[0, 1, 3]` taps stay causal (`d >= 0`)!
    for d_try in range(max(0, best_dn2 - 2), best_dn2):
        s0 = 1 * L_sym + d_try
        s1 = 4 * L_sym + d_try
        v0 = (Y_obs[:, s0: s0 + L_sym] * rot0[None, :]) @ np.conj(b0)
        v1 = (Y_obs[:, s1: s1 + L_sym] * rot1[None, :]) @ np.conj(b1)
        if float(np.sum(np.abs(v0 + v1) ** 2)) >= 0.78 * best_sc:
            best_dn2 = d_try
            break

    return int(best_dn2), float(fd_hat)


def _acquire_s2_joint_cross_comb(Y_obs: np.ndarray, env: Dict[str, Any], sig2: float) -> Tuple[np.ndarray, List[int], np.ndarray]:
    """
    `S2`: Drops `FD-OCC` flat-pair assumption! Estimates coarse `(dn_u, fd_u)` per port, then solves
    joint 4-port time-domain linear-convolution regularized LS directly on the two DMRS neighborhoods!
    """
    N = env["N"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    K_usr = env["K_usr"]
    Nr = env["Nr"]
    fs_hz = env["fs_hz"]
    sc_act = env["sc_active"]
    L_tap = 5

    dn_hats = []
    fd_hats = []
    for u in range(K_usr):
        dn_u, fd_u = _estimate_toa_and_cfo_2d_corr(Y_obs, u, env)
        dn_hats.append(dn_u)
        fd_hats.append(fd_u)

    max_dn_est = max(dn_hats)
    min_dn_est = min(dn_hats)
    L_obs = Y_obs.shape[1]
    roi_idx = np.concatenate([
        np.arange(1 * L_sym + min_dn_est, min(2 * L_sym + max_dn_est + 4, L_obs), dtype=np.int64),
        np.arange(4 * L_sym + min_dn_est, min(5 * L_sym + max_dn_est + 4, L_obs), dtype=np.int64),
    ])
    # Exact non-stationary IBI variance down-weighting samples overlapped by unknown data symbols `(0, 2, 3, 5)`!
    ibi_var = np.full(L_obs, sig2, dtype=np.float64)
    for u_i in range(K_usr):
        for m_dat in env["data_syms"]:
            i0_d = max(m_dat * L_sym + dn_hats[u_i], 0)
            i1_d = min((m_dat + 1) * L_sym + dn_hats[u_i] + 4, L_obs)
            if i1_d > i0_d:
                ibi_var[i0_d:i1_d] += 1.0
    sw_roi = np.sqrt(1.0 / np.maximum(ibi_var[roi_idx], 1e-4))

    cols = []
    for u in range(K_usr):
        s_dmrs_u = np.zeros(L_obs + 16, dtype=np.complex128)
        for d_i, m_d in enumerate(env["dmrs_syms"]):
            i0 = m_d * L_sym + dn_hats[u]
            t_seg = np.arange(L_sym, dtype=np.float64) + m_d * L_sym
            s_dmrs_u[i0: i0 + L_sym] = env["blk_dmrs"][u, d_i] * np.exp(1j * 2.0 * math.pi * fd_hats[u] * t_seg / fs_hz)
        for d_q in range(L_tap):
            col = np.zeros(L_obs, dtype=np.complex128)
            if d_q == 0:
                col[:] = s_dmrs_u[:L_obs]
            else:
                col[d_q:] = s_dmrs_u[:L_obs - d_q]
            cols.append(col[roi_idx] * sw_roi)

    A_mat = np.column_stack(cols)  # (len(roi_idx), 20)
    Yw_roi = Y_obs[:, roi_idx].T * sw_roi[:, None]
    G_mat = A_mat.conj().T @ A_mat + 1e-2 * np.eye(K_usr * L_tap, dtype=np.complex128)
    H_taps = np.linalg.solve(G_mat, A_mat.conj().T @ Yw_roi)  # (20, Nr)

    H_est = np.zeros((Nr, K_usr, len(sc_act)), dtype=np.complex128)
    phi_sym = np.zeros((K_usr, M_sym, N), dtype=np.float64)
    for u in range(K_usr):
        taps_u = H_taps[u * L_tap: (u + 1) * L_tap].T  # (Nr, L_tap)
        for q in range(L_tap):
            H_est[:, u, :] += taps_u[:, q:q + 1] * np.exp(-1j * 2.0 * np.pi * sc_act[None, :] * q / float(N))
        for m in range(M_sym):
            t_m = m * L_sym + env["L_cp"] + np.arange(N, dtype=np.float64)
            phi_sym[u, m, :] = 2.0 * math.pi * fd_hats[u] * t_m / fs_hz

    return H_est, dn_hats, phi_sym


def _acquire_s3_crossblock_sage(
    Y_obs: np.ndarray, env: Dict[str, Any], sig2: float, n_sage: int = 4
) -> Tuple[np.ndarray, List[int], np.ndarray]:
    """
    `S3` (`Sol` §1 Cross-Block Multi-User `SAGE / 2D-NOMP` with Non-Stationary IBI Weighting!):
      1) Models unknown adjacent data symbols (`m_rel in {0, 2, 3, 5}`) at each time sample `t` as exact
         non-stationary diagonal interference variance `w_inv[t] = 1 / (sig2 + sum_{u: t in data_sym(u)} 1.0)`
         (automatically down-weighting samples inside `m_rel = 1, 4` that are washed by another user's
         unknown data symbol!!);
      2) Runs `n_sage` alternating Space-Alternating Generalized EM (`SAGE`) cycles: on user `u`, subtracts
         all other 3 users' current reconstructed DMRS waveforms, re-estimates `(dn_u, fd_u)`, and updates
         `u`'s 5-tap CIR under weighted GLS `W_ibi`!
    """
    N = env["N"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    K_usr = env["K_usr"]
    Nr = env["Nr"]
    fs_hz = env["fs_hz"]
    sc_act = env["sc_active"]
    L_obs = Y_obs.shape[1]
    L_tap = 5

    # Initialize from `S2`
    _, dn_hats, _ = _acquire_s2_joint_cross_comb(Y_obs, env, sig2)
    fd_hats = [0.0 for _ in range(K_usr)]
    for u in range(K_usr):
        dn_hats[u], fd_hats[u] = _estimate_toa_and_cfo_2d_corr(Y_obs, u, env)

    Y_dmrs_u = np.zeros((K_usr, Nr, L_obs), dtype=np.complex128)
    taps_all = np.zeros((K_usr, Nr, L_tap), dtype=np.complex128)

    for sage_it in range(n_sage):
        # Compute exact non-stationary IBI variance at every sample `t in 0..L_obs-1` from unknown data symbols `data_syms = (0, 2, 3, 5)`!
        ibi_var = np.full(L_obs, sig2, dtype=np.float64)
        for u_i in range(K_usr):
            for m_dat in env["data_syms"]:
                i0 = max(m_dat * L_sym + dn_hats[u_i], 0)
                i1 = min((m_dat + 1) * L_sym + dn_hats[u_i] + 4, L_obs)
                if i1 > i0:
                    ibi_var[i0:i1] += 1.0  # unit per-RX-chain power per active unknown data symbol!
        w_gls = 1.0 / np.maximum(ibi_var, 1e-4)

        for u in range(K_usr):
            Y_res_u = Y_obs - np.sum(Y_dmrs_u, axis=0) + Y_dmrs_u[u]
            if sage_it > 0:
                dn_hats[u], fd_hats[u] = _estimate_toa_and_cfo_2d_corr(Y_res_u * np.sqrt(w_gls)[None, :], u, env)

            # Build 5-tap DMRS regressor for user `u` on its two DMRS windows
            roi_u = np.concatenate([
                np.arange(1 * L_sym + dn_hats[u], min(2 * L_sym + dn_hats[u] + 4, L_obs), dtype=np.int64),
                np.arange(4 * L_sym + dn_hats[u], min(5 * L_sym + dn_hats[u] + 4, L_obs), dtype=np.int64),
            ])
            s_dmrs_u = np.zeros(L_obs + 16, dtype=np.complex128)
            for d_i, m_d in enumerate(env["dmrs_syms"]):
                i0 = m_d * L_sym + dn_hats[u]
                t_seg = np.arange(L_sym, dtype=np.float64) + m_d * L_sym
                s_dmrs_u[i0: i0 + L_sym] = env["blk_dmrs"][u, d_i] * np.exp(1j * 2.0 * math.pi * fd_hats[u] * t_seg / fs_hz)

            cols_u = []
            for d_q in range(L_tap):
                c_full = s_dmrs_u[:L_obs] if d_q == 0 else np.concatenate([np.zeros(d_q, dtype=np.complex128), s_dmrs_u[:L_obs - d_q]])
                cols_u.append(c_full)
            C_full = np.column_stack(cols_u)  # (L_obs, L_tap)
            C_roi = C_full[roi_u, :]
            sw_roi = np.sqrt(w_gls[roi_u])
            Cw = C_roi * sw_roi[:, None]
            Yw = Y_res_u[:, roi_u].T * sw_roi[:, None]
            Gu = Cw.conj().T @ Cw + 1e-3 * np.eye(L_tap, dtype=np.complex128)
            tu = np.linalg.solve(Gu, Cw.conj().T @ Yw).T  # (Nr, L_tap)
            taps_all[u] = tu
            Y_dmrs_u[u] = (C_full @ tu.T).T

    H_est = np.zeros((Nr, K_usr, len(sc_act)), dtype=np.complex128)
    phi_sym = np.zeros((K_usr, M_sym, N), dtype=np.float64)
    for u in range(K_usr):
        for q in range(L_tap):
            H_est[:, u, :] += taps_all[u, :, q:q + 1] * np.exp(-1j * 2.0 * np.pi * sc_act[None, :] * q / float(N))
        for m in range(M_sym):
            t_m = m * L_sym + env["L_cp"] + np.arange(N, dtype=np.float64)
            phi_sym[u, m, :] = 2.0 * math.pi * fd_hats[u] * t_m / fs_hz

    return H_est, dn_hats, phi_sym


# =====================================================================
# 4. Whole-Frame Asynchronous TD-PIC + Per-User Aligned MIMO-LMMSE (`R3`)
# =====================================================================
def _synthesize_user_obs_waveform(
    H_u_act: np.ndarray,
    X_u_slot: np.ndarray,
    dn_u: int,
    phi_u_sym: np.ndarray,
    env: Dict[str, Any],
) -> np.ndarray:
    """
    Synthesizes user `u`'s exact continuous 6-symbol received waveform `(Nr, L_obs)` placed at arrival
    offset `dn_u`, including smooth CP extension and intra-symbol phase `phi_u_sym (M_sym, N)`.
    """
    Nr = env["Nr"]
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    L_obs = env["L_obs"]
    sc_act = env["sc_active"]

    Y_u = np.zeros((Nr, L_obs), dtype=np.complex128)
    for m in range(M_sym):
        S_fd = np.zeros((Nr, N), dtype=np.complex128)
        S_fd[:, sc_act] = H_u_act * X_u_slot[m][None, :]
        s_body = np.fft.ifft(S_fd, axis=-1) * math.sqrt(N)  # (Nr, N), includes multipath inside CP!
        rot_body = np.exp(1j * phi_u_sym[m])[None, :]
        # Extrapolate CP phase linearly from `phi_u_sym[m, 0]` and `phi_u_sym[m, -1]` slope!
        slope_m = float(phi_u_sym[m, -1] - phi_u_sym[m, 0]) / float(N)
        cp_phases = float(phi_u_sym[m, 0]) + slope_m * np.arange(-L_cp, 0, dtype=np.float64)
        blk_u = np.concatenate([
            s_body[:, N - L_cp:] * np.exp(1j * cp_phases)[None, :],
            s_body * rot_body,
        ], axis=1)  # (Nr, 274)
        i0 = m * L_sym + dn_u
        i1 = min(i0 + L_sym, L_obs)
        if i1 > i0:
            Y_u[:, i0:i1] += blk_u[:, :i1 - i0]
    return Y_u


def _run_p4_mimo_r3_engine(
    Y_obs: np.ndarray,
    H_init: np.ndarray,
    dn_hats: List[int],
    phi_init: np.ndarray,
    infos: List[np.ndarray],
    env: Dict[str, Any],
    sig2: float,
    arm_id: str,
    hyper: Dict[str, Any],
    gifted_fixed: bool = False,
    true_data_for_diag: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    K_usr = env["K_usr"]
    Nr = env["Nr"]
    sc_act = env["sc_active"]
    n_act = len(sc_act)
    d_rel = env["data_rel"]
    B_12 = env["B_sym12"]
    prec_12 = env["prec_sym12"]
    mmse_load = float(hyper.get("mmse_load", 1.0))

    H_cur = H_init.copy()       # (Nr, K_usr, 192)
    phi_cur = phi_init.copy()   # (K_usr, M_sym, N)

    # Current soft symbol grid `X_soft (K_usr, M_sym, 192)` & residual variance `v_rem (K_usr, M_sym)`
    X_soft = np.zeros((K_usr, M_sym, n_act), dtype=np.complex128)
    v_rem = np.ones((K_usr, M_sym), dtype=np.float64)
    for u in range(K_usr):
        for d_i, m_d in enumerate(env["dmrs_syms"]):
            X_soft[u, m_d] = env["X_dmrs_ports"][u, d_i]
            v_rem[u, m_d] = 0.0
        for m_s in env["data_syms"]:
            X_soft[u, m_s, env["ptrs_by_u"][u]] = env["x_ptrs_ports"][u, m_s]

    Y_u_waves = np.array([
        _synthesize_user_obs_waveform(H_cur[:, u, :], X_soft[u], dn_hats[u], phi_cur[u], env)
        for u in range(K_usr)
    ])  # (K_usr, Nr, L_obs)

    n_r3 = 4
    fers_final = [1.0] * K_usr
    bers_final = [0.5] * K_usr

    for r3_it in range(n_r3 + 1):
        Y_tot_hat = np.sum(Y_u_waves, axis=0)
        Y_res_all = Y_obs - Y_tot_hat

        # Track orthogonal PT-RS phase error on `data_syms` (`when not gifted_fixed`)!
        if not gifted_fixed:
            for u in range(K_usr):
                p_u = env["ptrs_by_u"][u]
                dn_u = dn_hats[u]
                Y_only_u = Y_res_all + Y_u_waves[u]
                for m_s in env["data_syms"]:
                    i0 = m_s * L_sym + dn_u + L_cp
                    seg = Y_only_u[:, i0: i0 + N] * np.exp(-1j * phi_cur[u, m_s])[None, :]
                    Ym_act = (np.fft.fft(seg, axis=-1) / math.sqrt(N))[:, sc_act]
                    ref_p = H_cur[:, u, p_u] * env["x_ptrs_ports"][u, m_s][None, :]
                    d_cpe = float(np.angle(np.sum(np.conj(ref_p) * Ym_act[:, p_u])))
                    phi_cur[u, m_s] += 0.8 * d_cpe
                    if r3_it >= 1 and arm_id in ("S2_JointCrossComb_BandedLMMSE", "S3_CrossBlock_SAGE_BandedLMMSE"):
                        # Sub-symbol `DCT-Wiener` phase refinement using full soft symbol!
                        S_fd = np.zeros((Nr, N), dtype=np.complex128)
                        S_fd[:, sc_act] = H_cur[:, u, :] * X_soft[u, m_s][None, :]
                        s_ref = np.fft.ifft(S_fd, axis=-1) * math.sqrt(N)
                        seg2 = Y_only_u[:, i0: i0 + N] * np.exp(-1j * phi_cur[u, m_s])[None, :]
                        r_td = seg2 - s_ref
                        w_td = np.sum(np.abs(s_ref) ** 2, axis=0)
                        lhs = (B_12.T * w_td[None, :]) @ B_12 + sig2 * np.diag(prec_12)
                        dphi = np.clip(B_12 @ np.linalg.solve(lhs, B_12.T @ np.sum(np.imag(np.conj(s_ref) * r_td), axis=0)), -0.3, 0.3)
                        phi_cur[u, m_s] += 0.6 * dphi
                Y_u_waves[u] = _synthesize_user_obs_waveform(H_cur[:, u, :], X_soft[u], dn_hats[u], phi_cur[u], env)
            Y_tot_hat = np.sum(Y_u_waves, axis=0)
            Y_res_all = Y_obs - Y_tot_hat

        # Decode each user `u = 0..3` using per-user-TOA-aligned TD-PIC + cross-user LMMSE spatial filter!
        all_ok = True
        new_X_data = np.zeros((K_usr, len(env["data_syms"]), len(d_rel)), dtype=np.complex128)
        new_v_rem = np.ones((K_usr, M_sym), dtype=np.float64)
        for d_i, m_d in enumerate(env["dmrs_syms"]):
            new_v_rem[:, m_d] = 0.0

        for u in range(K_usr):
            dn_u = dn_hats[u]
            # Notice: on Round 0 (`v_rem == 1`), `X_soft[:, data_syms, d_rel] == 0`, so `Y_res_all` still contains all 4 users' data!
            # For synchronous `S1` (`dn_hats == [0,0,0,0]`), standard `4x4` MIMO-MMSE across `4` users acts on `Y_sync`;
            # For asynchronous `U, S2, S3`, any user `v != u` with `|dn_v - dn_u| <= L_cp` shares synchronous subspace `H_v * exp(-j 2pi k (dn_v - dn_u)/N)`,
            # while users with `|dn_v - dn_u| > L_cp` contribute overlap fraction `alpha_vu = (N - |dn_v - dn_u|) / N` coherent + `(1 - alpha_vu)` asynchronous IBI/ICI!
            # Exact unified covariance `R_int[k]` at user `u`'s aligned FFT window `i0 = m_s * L_sym + dn_u + L_cp`!
            Y_plus_u = Y_res_all + Y_u_waves[u]
            llrs_u = []

            for s_i, m_s in enumerate(env["data_syms"]):
                i0 = m_s * L_sym + dn_u + L_cp
                seg_u = Y_plus_u[:, i0: i0 + N] * np.exp(-1j * phi_cur[u, m_s])[None, :]
                Ym_u = (np.fft.fft(seg_u, axis=-1) / math.sqrt(N))[:, sc_act]  # (Nr, 192)
                # Add back desired linear mean `H_cur[:, u, d_rel] * X_soft[u, m_s, d_rel]`? Already in `Y_u_waves[u]`!
                # Build exact per-subcarrier interference+noise spatial covariance `R_cov (192, Nr, Nr)`:
                # Vectorized over all `160` data tones `d_rel` (`(160, 4, 4)` batch solve in 0.1 ms!!):
                H_d = H_cur[:, :, d_rel]  # (Nr, K_usr, 160)
                R_batch = np.broadcast_to(
                    (sig2 * mmse_load) * np.eye(Nr, dtype=np.complex128), (len(d_rel), Nr, Nr)
                ).copy()

                for v in range(K_usr):
                    if v == u:
                        continue
                    rem_v = float(v_rem[v, m_s])
                    if rem_v <= 1e-5:
                        continue
                    d_diff = abs(int(dn_hats[v]) - int(dn_u))
                    coh_frac = max(1.0 - float(d_diff) / float(N), 0.0) ** 2
                    inc_frac = max(1.0 - coh_frac, 0.0)
                    hv = H_d[:, v, :].T  # (160, Nr)
                    # Coherent rank-1 MUI covariance at tone `k` + incoherent frequency-averaged ICI/IBI spatial covariance!
                    R_batch += (rem_v * coh_frac) * (hv[:, :, None] * np.conj(hv[:, None, :]))
                    H_v_mean_cov = (H_cur[:, v, :] @ H_cur[:, v, :].conj().T) / float(n_act)
                    R_batch += (rem_v * inc_frac) * H_v_mean_cov[None, :, :]

                hu = H_d[:, u, :].T  # (160, Nr)
                y_vec = Ym_u[:, d_rel].T  # (160, Nr)
                # Add desired rank-1 `hu hu^H` -> `w_mmse = R_batch^{-1} hu / (hu^H R_batch^{-1} hu)` (unbiased SINR form!)
                Rinv_hu = np.linalg.solve(R_batch, hu[:, :, None])[..., 0]  # (160, Nr)
                sinr_u = np.maximum(np.real(np.sum(np.conj(hu) * Rinv_hu, axis=1)), 1e-6)  # (160,)
                mu_u = np.sum(np.conj(Rinv_hu) * y_vec, axis=1) / sinr_u
                llrs_u.append(tb.qam_demap_llr(mu_u, 1.0 / sinr_u, mod_order=16))

            dec_u = env["codec"].decode_frame(np.concatenate(llrs_u), info_true=infos[u], maxiter=35)
            fers_final[u] = float(dec_u["frame_err"])
            bers_final[u] = float(np.mean(dec_u["info_hat"] != infos[u]))
            if not dec_u["decode_ok"]:
                all_ok = False

            if true_data_for_diag is not None:
                new_X_data[u] = true_data_for_diag[u].copy()
                for m_s in env["data_syms"]:
                    new_v_rem[u, m_s] = 1e-4
            else:
                ms_u, vs_u = tb.qam_soft_moments(dec_u["app_llr"], mod_order=16)
                new_X_data[u] = ms_u.reshape(len(env["data_syms"]), len(d_rel))
                vs_mat = vs_u.reshape(len(env["data_syms"]), len(d_rel))
                for s_i, m_s in enumerate(env["data_syms"]):
                    new_v_rem[u, m_s] = float(np.mean(vs_mat[s_i]))

        if (all_ok and true_data_for_diag is None and r3_it >= 1) or r3_it == n_r3:
            break

        # Update `X_soft`, `v_rem`, and `Y_u_waves` across all 4 users!
        v_rem = new_v_rem
        for u in range(K_usr):
            for s_i, m_s in enumerate(env["data_syms"]):
                X_soft[u, m_s, d_rel] = new_X_data[u, s_i]
            Y_u_waves[u] = _synthesize_user_obs_waveform(H_cur[:, u, :], X_soft[u], dn_hats[u], phi_cur[u], env)

        # Decision-directed channel refinement (`EM-SAGE`) for blind arms (`S1, S2, S3`)!
        if not gifted_fixed:
            Y_tot_hat = np.sum(Y_u_waves, axis=0)
            Y_res_all = Y_obs - Y_tot_hat
            L_w = 6
            dg = np.arange(L_w, dtype=np.float64)[None, :]
            P_f = np.exp(-1j * 2.0 * np.pi * sc_act[:, None] * dg / float(N)) / math.sqrt(float(L_w))
            for u in range(K_usr):
                dn_u = dn_hats[u]
                Y_only_u = Y_res_all + Y_u_waves[u]
                num_h = np.zeros((Nr, n_act), dtype=np.complex128)
                den_h = np.zeros(n_act, dtype=np.float64) + sig2
                for m in range(M_sym):
                    i0 = m * L_sym + dn_u + L_cp
                    seg = Y_only_u[:, i0: i0 + N] * np.exp(-1j * phi_cur[u, m])[None, :]
                    Ym_act = (np.fft.fft(seg, axis=-1) / math.sqrt(N))[:, sc_act]
                    num_h += Ym_act * np.conj(X_soft[u, m])[None, :]
                    den_h += np.abs(X_soft[u, m]) ** 2
                H_mrc = num_h / den_h[None, :]
                gram = P_f.conj().T @ P_f + (sig2 / max(float(np.mean(den_h)), 1.0)) * float(L_w) * np.eye(L_w)
                H_cur[:, u, :] = (P_f @ np.linalg.solve(gram, P_f.conj().T @ H_mrc.T)).T
                Y_u_waves[u] = _synthesize_user_obs_waveform(H_cur[:, u, :], X_soft[u], dn_hats[u], phi_cur[u], env)

    return dict(
        mean_fer=float(np.mean(fers_final)),
        mean_ber=float(np.mean(bers_final)),
        per_user_fer=fers_final,
    )


def run_p4_arm(
    arm_id: str,
    hyper: Dict[str, Any],
    frame: Dict[str, Any],
    env: Dict[str, Any],
    use_clean: bool = False,
    gifted_U: bool = False,
    diag_true_data: bool = False,
) -> Dict[str, Any]:
    Y_obs = frame["y_clean"] if use_clean else frame["y_imp"]
    sig2 = _est_noise_guard(Y_obs, env)

    if gifted_U:
        dn_u = [0, 0, 0, 0] if use_clean else list(frame["dn_true"])
        phi_u = np.zeros_like(frame["phi_total_slot"]) if use_clean else frame["phi_total_slot"]
        return _run_p4_mimo_r3_engine(
            Y_obs, frame["H_true_act"], dn_u, phi_u, frame["infos"], env, sig2,
            arm_id="U_GIFTED", hyper=hyper, gifted_fixed=True, true_data_for_diag=None,
        )

    if arm_id == "S1_Standard_FDOCC":
        H0, dns, phis = _acquire_s1_standard_fdocc(Y_obs, env, sig2)
    elif arm_id == "S2_JointCrossComb_BandedLMMSE":
        H0, dns, phis = _acquire_s2_joint_cross_comb(Y_obs, env, sig2)
    elif arm_id == "S3_CrossBlock_SAGE_BandedLMMSE":
        H0, dns, phis = _acquire_s3_crossblock_sage(Y_obs, env, sig2, n_sage=int(hyper.get("n_sage", 4)))
    else:
        raise ValueError(f"Unknown arm_id={arm_id!r}")

    td_diag = frame["x_data_true"] if diag_true_data else None
    return _run_p4_mimo_r3_engine(
        Y_obs, H0, dns, phis, frame["infos"], env, sig2,
        arm_id=arm_id, hyper=hyper, gifted_fixed=False, true_data_for_diag=td_diag,
    )


# =====================================================================
# 5. Parallel Suite Execution
# =====================================================================
_WORKER_ENV: Optional[Dict[str, Any]] = None


def _init_worker() -> None:
    global _WORKER_ENV
    _WORKER_ENV = build_p4_env()


def _tune_task(args: Tuple[int, float, List[Tuple[str, Dict[str, Any]]]]) -> List[float]:
    f_seed, snr_db, cand_list = args
    assert _WORKER_ENV is not None
    fr = generate_p4_frame(_WORKER_ENV, snr_db=snr_db, frame_seed=f_seed)
    out = []
    for (aid, hyp) in cand_list:
        r = run_p4_arm(aid, hyp, fr, _WORKER_ENV, use_clean=False)
        out.append(r["mean_fer"] + 0.05 * r["mean_ber"])
    return out


def _eval_task(args: Tuple[int, float, str, Dict[str, Any]]) -> Dict[str, Any]:
    f_seed, snr_db, best_arm, best_hyp = args
    assert _WORKER_ENV is not None
    fr = generate_p4_frame(_WORKER_ENV, snr_db=snr_db, frame_seed=f_seed)
    r_U = run_p4_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False, gifted_U=True)
    r_S = run_p4_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False)
    r_C = run_p4_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=True)
    r_U_cln = run_p4_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=True, gifted_U=True)
    r_D = run_p4_arm(best_arm, best_hyp, fr, _WORKER_ENV, use_clean=False, diag_true_data=True)
    return dict(
        U_imp=r_U["mean_fer"],
        S_imp=r_S["mean_fer"],
        C_clean_S=r_C["mean_fer"],
        U_clean=r_U_cln["mean_fer"],
        D_true_data=r_D["mean_fer"],
        per_u_S=r_S["per_user_fer"],
    )


def execute_p4_suite(snr_grid: Sequence[float], n_tune: int, n_eval: int, workers: int, seed_base: int) -> Dict[str, Any]:
    t0 = time.time()
    cand_list: List[Tuple[str, Dict[str, Any]]] = [
        ("S1_Standard_FDOCC", {"mmse_load": 1.0}),
        ("S2_JointCrossComb_BandedLMMSE", {"mmse_load": 0.8}),
        ("S2_JointCrossComb_BandedLMMSE", {"mmse_load": 1.2}),
        ("S3_CrossBlock_SAGE_BandedLMMSE", {"n_sage": 3, "mmse_load": 0.8}),
        ("S3_CrossBlock_SAGE_BandedLMMSE", {"n_sage": 4, "mmse_load": 1.0}),
        ("S3_CrossBlock_SAGE_BandedLMMSE", {"n_sage": 5, "mmse_load": 1.2}),
    ]
    tune_snrs = [12.0, 16.0]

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
        per_u_S = np.zeros((len(snr_grid), 4), dtype=np.float64)
        for s_i, snr in enumerate(snr_grid):
            eval_jobs = [
                (seed_base + 100000 + s_i * 10000 + f_i, float(snr), best_arm, best_hyp)
                for f_i in range(n_eval)
            ]
            res_list = list(ex.map(_eval_task, eval_jobs))
            for f_i, r_d in enumerate(res_list):
                for a in arms:
                    err_mats[a][s_i, f_i] = r_d[a]
                per_u_S[s_i] += np.asarray(r_d["per_u_S"], dtype=np.float64) / float(n_eval)

    verdict = r27.evaluate_r27_criterion_v2(snr_grid=snr_grid, err_matrix_by_arm=err_mats)
    verdict["per_user_fer_S_by_snr"] = [[round(float(x), 4) for x in row] for row in per_u_S]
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
    ap.add_argument("--out", type=str, default=str(SCRIPT_DIR / "p4_out.json"))
    args = ap.parse_args()

    snr_grid = [6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0]
    n_eval = 16 if args.smoke else int(args.n_eval)
    n_tune = 8 if args.smoke else int(args.n_tune)
    workers = min(max(int(args.workers), 1), 16)
    seed_base = 20270950 if args.smoke else 20320000

    res = execute_p4_suite(snr_grid=snr_grid, n_tune=n_tune, n_eval=n_eval, workers=workers, seed_base=seed_base)
    cfg = dict(
        probe_id="P4_Ka_29p55GHz_NTN_SuperCP_4Port_FDOCC_MUMIMO",
        fc_ghz=29.55,
        scs_khz=60.0,
        N_fft=256,
        L_cp=18,
        M_sym=6,
        K_usr=4,
        Nr=4,
        dn_true=[0, 34, 16, 48],
        pn_ue_model="3GPP_TR_38.803_Table_6.1.10.1-1_scaled_29.55GHz",
        snr_grid=snr_grid,
        n_tune=n_tune,
        n_eval=n_eval,
        workers=workers,
        smoke=bool(args.smoke),
    )
    doc = r27.save_r27_json(Path(args.out), config=cfg, payload=dict(primary=res))
    v = doc["primary"]["verdict"]
    print(f"[P4] mode={v['readout_mode']} HIT={v['hit']} cat={v['death_category']} R1={res['r1_selected_arm']} tune={res['r1_tune_scores']}")
    print(f"     SNR@0.1={v['snr_at_0p1']} u_clean_diff={v['u_clean_diff_db']}")
    print(f"     FER_U={v['fer_raw']['U_imp']}")
    print(f"     FER_S={v['fer_raw']['S_imp']}")
    print(f"     FER_C={v['fer_raw']['C_clean_S']}")
    print(f"     FER_D={v['fer_raw']['D_true_data']}")
    print(f"     per_user_S={v['per_user_fer_S_by_snr']}")
    if "headroom_S_minus_U_db" in v:
        print(f"     S-U={v['headroom_S_minus_U_db']:+.3f} dB {v['headroom_ci95_db']} | S-C={v['net_headroom_S_minus_C_db']:+.3f} dB {v['net_headroom_ci95_db']}")
    elif "top2_points" in v:
        print(f"     top2={v['top2_points']}")


if __name__ == "__main__":
    main()
