#!/usr/bin/env python3
"""Round 26 Class-A Teardown K3 (`runner-k`):
Two-Hop Amplify-and-Forward (AF) Relay with Free-Running Relay LO Sandwiched Before Second Multipath Hop.

Follows `ideas/r26/criterion.md` v2 (2026-12-06 09:52) lines 85-93 verbatim:
  - Anchors (R2 opened & verified):
      * P. Rabiei, W. Namgoong & N. Al-Dhahir, "On the Performance of OFDM-Based Amplify-and-Forward Relay Networks
        in the Presence of Phase Noise," IEEE Trans. Commun., vol. 59, no. 5, pp. 1458-1466, May 2011.
      * R. Wang, H. Mehrpouyan, M. Tao & Y. Hua, IEEE TWC, vol. 14, no. 11, 2015 (`arXiv:1309.7564`, opened PDF).
      * 3GPP TR 38.821 transparent satellite frequency-conversion payload.
  - Primary setting (`主工况`):
      * Source -> Relay: 3 taps (`d1 = [0, 3, 6]` samples), Relay input SNR = `30.0 dB` (`sigma2_r = active_frac * 1e-3`).
      * Relay: Free-running Wiener LO `f_3dB = 15 kHz` (`sigma_xi^2(tau) = 4 * pi * f_3dB * |tau|`, identical to K1),
        AF normalization `G = 1 / sqrt(active_frac * ||h_1||^2 + sigma2_r)`.
      * Relay -> Destination: 4 equal-average-power Rayleigh taps spanning `8` samples (`d2 = [0, 3, 5, 8]`,
        head-to-tail differential RMS phase `sqrt(4 * pi * 15e3 * 8 * Ts) = 18.04 deg` ~ `18 deg`).
        No direct Source-Destination link; Source and Destination phase noise = 0.
      * CP-OFDM (`N = 256, df = 60 kHz, Ncp = 20, M = 12`, `16-QAM`, Rate-1/2 QC-LDPC, TS 38.214 densest PT-RS `L=1, K=2`);
        AFDM and Single-Tap Hop-2 (`d2 = [0]`) included as scope readouts.
"""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import math
import time
from typing import Dict, Optional
import numpy as np
from scipy.linalg import solveh_banded, solve_triangular

from class_a_teardown_bench import (
    add_cpp,
    cpp_lag_factor,
    generate_oscillator_phase,
    make_orthonormal_dct_basis,
    save_r26_json,
    soft_demap_qam,
    tune_r1_grid_auto_expand,
)
from k1_ibfd_shared_lo import build_k1_numerology
from r26_common_lp import SlotQCLDPCCodec, evaluate_criterion_v2, score_slot_fer


D1_LAGS = np.array([0, 3, 6], dtype=int)
D2_LAGS = np.array([0, 3, 5, 8], dtype=int)
COMP_LAGS = np.arange(0, 15, dtype=int)


def _run_u_oracle_k3(
    y_rx: np.ndarray,
    phi_r: np.ndarray,
    h1_true: np.ndarray,
    d2_lags_use: np.ndarray,
    G_af: float,
    sigma2_r: float,
    sigma2_d: float,
    num: Dict[str, object],
    n_r3_rounds: int = 5,
) -> np.ndarray:
    """`criterion.md` v2 line 89 Arm `U`: gifted `phi_R[n]` and `h_1` (Hop 1); estimates `h_2` from
    DMRS + unconditional >=4 R3 soft LDPC rounds (zero access to `info_bits`) and runs exact symbol-level whitened LMMSE.
    """
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    AH_mod = num["AH_mod"]
    dmrs_syms, data_syms = num["dmrs_syms"], num["data_syms"]
    payload_bins = num["payload_bins"]
    X_tmpl = num["X_tmpl"]
    codec: SlotQCLDPCCodec = num["codec"]
    N_pay = len(payload_bins)
    n_loc = np.arange(N)

    n_ext = np.arange(-8, N)
    H1_ext = np.zeros((len(n_ext), N), dtype=np.complex128)
    idx_ext = np.arange(len(n_ext))
    for p_i, d1 in enumerate(D1_LAGS):
        cf = cpp_lag_factor(n_ext, int(d1), N, c1)
        H1_ext[idx_ext, (n_ext - int(d1)) % N] += h1_true[p_i] * cf
    H1_mod_ext = H1_ext @ AH_mod

    B_h2_list, y_dmrs_list = [], []
    for m in dmrs_syms:
        ym = y_rx[m * Nsym + Ncp : (m + 1) * Nsym]
        ph_ext = phi_r[m * Nsym + Ncp - 8 : (m + 1) * Nsym]
        z_r_ext = G_af * np.exp(1j * ph_ext) * (H1_mod_ext @ X_tmpl[:, m])
        B_h2_list.append(np.column_stack([z_r_ext[8 + n_loc - int(d2)] for d2 in d2_lags_use]))
        y_dmrs_list.append(ym)
    B_h2_cat = np.vstack(B_h2_list)
    h2_hat = np.linalg.solve(
        B_h2_cat.conj().T @ B_h2_cat + sigma2_d * np.eye(len(d2_lags_use)),
        B_h2_cat.conj().T @ np.concatenate(y_dmrs_list),
    )

    X_soft = X_tmpl.copy()
    dec_info = np.zeros((codec.n_cw, 256), dtype=np.uint8)

    for r_it in range(n_r3_rounds + 1):
        if r_it > 0:
            B_all, y_all = [], []
            for m in range(M):
                ym = y_rx[m * Nsym + Ncp : (m + 1) * Nsym]
                ph_ext = phi_r[m * Nsym + Ncp - 8 : (m + 1) * Nsym]
                z_r_ext = G_af * np.exp(1j * ph_ext) * (H1_mod_ext @ X_soft[:, m])
                B_all.append(np.column_stack([z_r_ext[8 + n_loc - int(d2)] for d2 in d2_lags_use]))
                y_all.append(ym)
            B_c = np.vstack(B_all)
            h2_hat = np.linalg.solve(B_c.conj().T @ B_c + sigma2_d * np.eye(len(d2_lags_use)), B_c.conj().T @ np.concatenate(y_all))

        H2_toep = np.zeros((N, N + 8), dtype=np.complex128)
        for q_i, d2 in enumerate(d2_lags_use):
            H2_toep[n_loc, 8 + n_loc - int(d2)] += h2_hat[q_i]
        R_v = sigma2_d * np.eye(N) + (sigma2_r * (G_af ** 2)) * (H2_toep @ H2_toep.conj().T)
        L_rv = np.linalg.cholesky(R_v + 1e-9 * np.eye(N))
        W_rv = solve_triangular(L_rv, np.eye(N), lower=True, check_finite=False)

        llr_slot = np.zeros((N_pay, len(data_syms), 4), dtype=np.float64)
        for idx_m, m in enumerate(data_syms):
            ym = y_rx[m * Nsym + Ncp : (m + 1) * Nsym]
            ph_ext = phi_r[m * Nsym + Ncp - 8 : (m + 1) * Nsym]
            T_m = np.zeros((N, N), dtype=np.complex128)
            for q_i, d2 in enumerate(d2_lags_use):
                rows_q = 8 + n_loc - int(d2)
                T_m += (G_af * h2_hat[q_i] * np.exp(1j * ph_ext[rows_q]))[:, None] * H1_mod_ext[rows_q, :]
            y_sub = ym - T_m @ X_tmpl[:, m]
            Tw = W_rv @ T_m[:, payload_bins]
            yw = W_rv @ y_sub
            Gram = Tw.conj().T @ Tw + np.eye(N_pay)
            L_g = np.linalg.cholesky(Gram)
            Li = solve_triangular(L_g, np.eye(N_pay), lower=True, check_finite=False)
            x_mmse = Li.conj().T @ (Li @ (Tw.conj().T @ yw))
            pv = np.sum(np.abs(Li) ** 2, axis=0)
            gain = np.maximum(1.0 - pv, 1e-3)
            llr_m, _, _ = soft_demap_qam(x_mmse / gain, pv / gain)
            llr_slot[:, idx_m, :] = llr_m

        dec_info, _, xs_coded, _ = codec.decode_and_reconstruct_soft(
            np.transpose(llr_slot, (1, 0, 2)).reshape(-1, 4)
        )
        xs_mat = xs_coded.reshape(len(data_syms), N_pay).T
        for idx_m, m in enumerate(data_syms):
            X_soft[payload_bins, m] = xs_mat[:, idx_m]

    return dec_info


def _run_s_steelman_k3(
    sm_mode: str,
    y_rx: np.ndarray,
    sigma2_d: float,
    sig2_pn_1x: float,
    num: Dict[str, object],
    r1_cfg: Dict[str, object],
    has_pn: bool = True,
    true_X_s: Optional[np.ndarray] = None,
    n_r3_rounds: int = 5,
) -> np.ndarray:
    """`criterion.md` v2 line 90 Arm `S`: Cascaded multipath CE (`COMP_LAGS = 0..14`) + TS 38.214 PT-RS +
    single common-phase DCT-II Wiener MAP / complex-phasor tridiagonal MAP + unconditional >=4 R3 soft LDPC rounds.
    Takes NO `info_bits` argument so truth bits can never control iteration count!
    """
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    A_mod, AH_mod = num["A_mod"], num["AH_mod"]
    active_bins = num["active_bins"]
    dmrs_syms, data_syms = num["dmrs_syms"], num["data_syms"]
    ptrs_bins, payload_bins = num["ptrs_bins"], num["payload_bins"]
    X_tmpl = num["X_tmpl"]
    codec: SlotQCLDPCCodec = num["codec"]
    N_pay = len(payload_bins)
    n_comp = len(COMP_LAGS)
    n_loc = np.arange(N)
    Ntot = M * Nsym

    B_dmrs_c = {}
    for m in dmrs_syms:
        sp = AH_mod @ X_tmpl[:, m]
        B_dmrs_c[m] = np.column_stack([
            A_mod @ (sp[(n_loc - int(lc)) % N] * cpp_lag_factor(n_loc, int(lc), N, c1))
            for lc in COMP_LAGS
        ])
    F_comp = np.exp(-1j * 2.0 * np.pi * np.arange(N)[:, None] * COMP_LAGS[None, :] / N)

    if not has_pn:
        h_dmrs, noise_ests = [], []
        for m in dmrs_syms:
            ym_mod = A_mod @ y_rx[m * Nsym + Ncp : (m + 1) * Nsym]
            Bm = B_dmrs_c[m]
            hm = np.linalg.solve(Bm.conj().T @ Bm + sigma2_d * np.eye(n_comp), Bm.conj().T @ ym_mod)
            h_dmrs.append(hm)
            noise_ests.append(float(np.mean(np.abs(ym_mod - Bm @ hm) ** 2)))
        h_comp = 0.5 * (h_dmrs[0] + h_dmrs[1])
        sig2_eff = max(float(np.mean(noise_ests)), sigma2_d)
        phi_slot = np.zeros(Ntot, dtype=np.float64)
    else:
        h_dmrs = []
        for m in dmrs_syms:
            ym_td = y_rx[m * Nsym + Ncp : (m + 1) * Nsym]
            Bm = B_dmrs_c[m]
            hm = np.linalg.solve(Bm.conj().T @ Bm + 0.1 * np.eye(n_comp), Bm.conj().T @ (A_mod @ ym_td))
            for _ in range(4):
                um = np.conj(A_mod).T @ (Bm @ hm)
                lam = 0.18 / max(sig2_pn_1x, 1e-5)
                ab_d = np.zeros((2, N), dtype=np.complex128)
                ab_d[0, 1:] = -lam
                ab_d[1, :] = 2.0 * lam + np.abs(um) ** 2
                ab_d[1, 0] -= lam
                ab_d[1, -1] -= lam
                vm = solveh_banded(ab_d, np.conj(um) * ym_td, lower=False)
                vm /= np.maximum(np.abs(vm), 1e-12)
                ym_der = ym_td * np.conj(vm)
                hm = np.linalg.solve(Bm.conj().T @ Bm + max(sigma2_d, 1e-2) * np.eye(n_comp), Bm.conj().T @ (A_mod @ ym_der))
            h_dmrs.append(hm)
        rot01 = np.exp(-1j * float(np.angle(np.vdot(h_dmrs[0], h_dmrs[1]))))
        h_comp = 0.5 * (h_dmrs[0] + h_dmrs[1] * rot01)
        H_fd0 = F_comp @ h_comp

        z_syms = np.zeros(M, dtype=np.complex128)
        for m in range(M):
            ym_mod = A_mod @ y_rx[m * Nsym + Ncp : (m + 1) * Nsym]
            bm = active_bins if m in dmrs_syms else ptrs_bins
            if num["waveform"] == "OFDM":
                ip = np.vdot(H_fd0[bm] * X_tmpl[bm, m], ym_mod[bm])
            else:
                sp = AH_mod @ X_tmpl[:, m]
                Bp = np.column_stack([A_mod @ (sp[(n_loc - int(lc)) % N] * cpp_lag_factor(n_loc, int(lc), N, c1)) for lc in COMP_LAGS])
                ip = np.vdot((Bp @ h_comp)[bm], ym_mod[bm])
            z_syms[m] = ip / max(abs(ip), 1e-12)
        unw_z = np.zeros(M, dtype=np.float64)
        unw_z[0] = float(np.angle(z_syms[0]))
        for m in range(1, M):
            unw_z[m] = unw_z[m - 1] + float(np.angle(z_syms[m] * np.conj(z_syms[m - 1])))
        sym_centers = np.arange(M) * Nsym + Ncp + 0.5 * N
        phi_slot = np.interp(np.arange(Ntot), sym_centers, unw_z)
        sig2_eff = max(sigma2_d, 0.05)

    dct_key = "dct_order_s2" if sm_mode == "S2_TxSide_DCTWiener" else "dct_order"
    ps_key = "prior_scale_s2" if sm_mode == "S2_TxSide_DCTWiener" else ("prior_scale_s1" if sm_mode == "S1_RxSide_DCTWiener" else "prior_scale")
    D_ord = min(max(8, int(r1_cfg.get(dct_key, r1_cfg.get("dct_order", 64)))), Ntot // 2)
    B_dct = make_orthonormal_dct_basis(Ntot, D_ord)
    d_idx = np.arange(D_ord, dtype=np.float64)
    prior_scale = float(r1_cfg.get(ps_key, r1_cfg.get("prior_scale", 1.0)))
    s2_step = max(sig2_pn_1x * prior_scale, 1e-6)
    c_dct = B_dct.T @ phi_slot

    act_mask = np.zeros(Ntot, dtype=bool)
    for m in range(M):
        act_mask[m * Nsym + Ncp : (m + 1) * Nsym] = True

    AH_lags_list = [cpp_lag_factor(n_loc, int(lc), N, c1)[:, None] * AH_mod[(n_loc - int(lc)) % N, :] for lc in COMP_LAGS]
    X_soft = X_tmpl.copy()
    dec_info = np.zeros((codec.n_cw, 256), dtype=np.uint8)

    # Pass 0 + `n_r3_rounds` unconditional R3 soft rounds (`D` replaces `X_soft` by `true_X_s` strictly in R3 feedback `r_it >= 1`)
    for r_it in range(n_r3_rounds + 1):
        if r_it > 0:
            X_fb = true_X_s if true_X_s is not None else X_soft
            s_full = np.hstack([add_cpp(AH_mod @ X_fb[:, m], Ncp, c1) for m in range(M)])
            s_pad = np.concatenate([np.zeros(20, dtype=np.complex128), s_full])
            idx_all = 20 + np.arange(Ntot)

            if has_pn:
                if sm_mode in ("S1_RxSide_DCTWiener", "S3_SampleTridiagMAP"):
                    B_lag_all = np.column_stack([s_pad[idx_all - int(lc)] for lc in COMP_LAGS])
                    Bw = B_lag_all[act_mask]
                    h_comp = np.linalg.solve(Bw.conj().T @ Bw + sigma2_d * np.eye(n_comp), Bw.conj().T @ (y_rx * np.exp(-1j * phi_slot))[act_mask])
                    u_pred = B_lag_all @ h_comp
                    if sm_mode == "S3_SampleTridiagMAP":
                        lam_c = sig2_eff / s2_step
                        ab_c = np.zeros((2, Ntot), dtype=np.complex128)
                        ab_c[0, 1:] = -lam_c
                        ab_c[1, :] = 2.0 * lam_c + (np.abs(u_pred) ** 2) * act_mask
                        ab_c[1, 0] -= lam_c
                        ab_c[1, -1] -= lam_c
                        v_est = solveh_banded(ab_c, np.conj(u_pred) * y_rx * act_mask, lower=False)
                        phi_slot = np.angle(v_est)
                    else:
                        # Global complex phasor tridiagonal step first (escapes 2*pi wraps!), then orthonormal DCT-II Wiener MAP!
                        if r_it == 1:
                            lam_c = sig2_eff / s2_step
                            ab_c = np.zeros((2, Ntot), dtype=np.complex128)
                            ab_c[0, 1:] = -lam_c
                            ab_c[1, :] = 2.0 * lam_c + (np.abs(u_pred) ** 2) * act_mask
                            ab_c[1, 0] -= lam_c
                            ab_c[1, -1] -= lam_c
                            phi_slot = np.angle(solveh_banded(ab_c, np.conj(u_pred) * y_rx * act_mask, lower=False))
                        prior_prec = np.zeros(D_ord, dtype=np.float64)
                        prior_prec[0] = 1e-4
                        prior_prec[1:] = sig2_eff * 2.0 * (1.0 - np.cos(math.pi * d_idx[1:] / Ntot)) / s2_step
                        c_dct = B_dct.T @ np.unwrap(phi_slot)
                        for _ in range(3):
                            ph_cur = B_dct @ c_dct
                            yp = u_pred * np.exp(1j * ph_cur)
                            res = (y_rx - yp) * act_mask
                            gn = np.imag(np.conj(yp) * res)
                            wn = (np.abs(u_pred) ** 2) * act_mask
                            H_m = (B_dct.T * wn[None, :]) @ B_dct + np.diag(prior_prec)
                            st = np.linalg.solve(H_m, B_dct.T @ gn - prior_prec * c_dct)
                            md = float(np.max(np.abs(B_dct @ st)))
                            c_dct += min(1.0, 0.75 / max(md, 1e-8)) * st
                        phi_slot = B_dct @ c_dct
                    h_comp = np.linalg.solve(Bw.conj().T @ Bw + sigma2_d * np.eye(n_comp), Bw.conj().T @ (y_rx * np.exp(-1j * phi_slot))[act_mask])
                elif sm_mode == "S2_TxSide_DCTWiener":
                    if r_it == 1:
                        B_lag_all = np.column_stack([s_pad[idx_all - int(lc)] for lc in COMP_LAGS])
                        Bw0 = B_lag_all[act_mask]
                        hc0 = np.linalg.solve(Bw0.conj().T @ Bw0 + sigma2_d * np.eye(n_comp), Bw0.conj().T @ (y_rx * np.exp(-1j * phi_slot))[act_mask])
                        up0 = B_lag_all @ hc0
                        lam_c = sig2_eff / s2_step
                        ab_c = np.zeros((2, Ntot), dtype=np.complex128)
                        ab_c[0, 1:] = -lam_c
                        ab_c[1, :] = 2.0 * lam_c + (np.abs(up0) ** 2) * act_mask
                        ab_c[1, 0] -= lam_c
                        ab_c[1, -1] -= lam_c
                        phi_slot = np.angle(solveh_banded(ab_c, np.conj(up0) * y_rx * act_mask, lower=False))
                    prior_prec = np.zeros(D_ord, dtype=np.float64)
                    prior_prec[0] = 1e-4
                    prior_prec[1:] = sig2_eff * 2.0 * (1.0 - np.cos(math.pi * d_idx[1:] / Ntot)) / s2_step
                    c_dct = B_dct.T @ np.unwrap(phi_slot)
                    ph_pad = np.concatenate([np.full(20, phi_slot[0]), phi_slot])
                    B_tx = np.column_stack([s_pad[idx_all - int(lc)] * np.exp(1j * ph_pad[idx_all - int(lc)]) for lc in COMP_LAGS])
                    Bw = B_tx[act_mask]
                    h_comp = np.linalg.solve(Bw.conj().T @ Bw + sigma2_d * np.eye(n_comp), Bw.conj().T @ y_rx[act_mask])
                    for _ in range(2):
                        ph_cur = B_dct @ c_dct
                        ph_pad = np.concatenate([np.full(20, ph_cur[0]), ph_cur])
                        yp = np.zeros(Ntot, dtype=np.complex128)
                        J_mat = np.zeros((Ntot, D_ord), dtype=np.complex128)
                        for lc_i, lc in enumerate(COMP_LAGS):
                            term = h_comp[lc_i] * s_pad[idx_all - int(lc)] * np.exp(1j * ph_pad[idx_all - int(lc)])
                            yp += term
                            rows_b = np.maximum(np.arange(Ntot) - int(lc), 0)
                            J_mat += (1j * term)[:, None] * B_dct[rows_b, :]
                        res = (y_rx - yp)[act_mask]
                        Jw = J_mat[act_mask]
                        H_m = np.real(Jw.conj().T @ Jw) + np.diag(prior_prec)
                        rhs = np.real(Jw.conj().T @ res) - prior_prec * c_dct
                        st = np.linalg.solve(H_m, rhs)
                        md = float(np.max(np.abs(B_dct @ st)))
                        c_dct += min(1.0, 0.75 / max(md, 1e-8)) * st
                    phi_slot = B_dct @ c_dct
                    ph_pad = np.concatenate([np.full(20, phi_slot[0]), phi_slot])
                    B_tx = np.column_stack([s_pad[idx_all - int(lc)] * np.exp(1j * ph_pad[idx_all - int(lc)]) for lc in COMP_LAGS])
                    Bw = B_tx[act_mask]
                    h_comp = np.linalg.solve(Bw.conj().T @ Bw + sigma2_d * np.eye(n_comp), Bw.conj().T @ y_rx[act_mask])
                else:
                    raise ValueError(f"Unknown sm_mode={sm_mode}")
            else:
                B_lag_all = np.column_stack([s_pad[idx_all - int(lc)] for lc in COMP_LAGS])
                Bw = B_lag_all[act_mask]
                h_comp = np.linalg.solve(Bw.conj().T @ Bw + sigma2_d * np.eye(n_comp), Bw.conj().T @ y_rx[act_mask])

        H_fd = F_comp @ h_comp
        emp_v = []
        if sm_mode == "S2_TxSide_DCTWiener" and has_pn:
            # Match TX-side phase-rotated forward model `T_mod` when calibrating pilot noise variance!
            for m in range(M):
                ym = y_rx[m * Nsym + Ncp : (m + 1) * Nsym]
                ph_ext = phi_slot[m * Nsym + Ncp - 14 : (m + 1) * Nsym] if m * Nsym + Ncp >= 14 else np.concatenate([np.full(14 - (m * Nsym + Ncp), phi_slot[0]), phi_slot[: (m + 1) * Nsym]])
                T_m0 = np.zeros((N, N), dtype=np.complex128)
                for lc_i, lc in enumerate(COMP_LAGS):
                    T_m0 += (h_comp[lc_i] * np.exp(1j * ph_ext[14 + n_loc - int(lc)]))[:, None] * AH_lags_list[lc_i]
                bm = active_bins if m in dmrs_syms else ptrs_bins
                res_mod = A_mod @ (ym - T_m0 @ (X_tmpl[:, m] if m in dmrs_syms else (true_X_s[:, m] if (r_it > 0 and true_X_s is not None) else X_soft[:, m])))
                emp_v.append(float(np.mean(np.abs(res_mod[bm]) ** 2)))
        else:
            for m in range(M):
                ym_mod = A_mod @ (y_rx[m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * phi_slot[m * Nsym + Ncp : (m + 1) * Nsym]))
                bm = active_bins if m in dmrs_syms else ptrs_bins
                if num["waveform"] == "OFDM":
                    emp_v.append(float(np.mean(np.abs(ym_mod[bm] - H_fd[bm] * X_tmpl[bm, m]) ** 2)))
                else:
                    sp = AH_mod @ X_tmpl[:, m]
                    Bp = np.column_stack([A_mod @ (sp[(n_loc - int(lc)) % N] * cpp_lag_factor(n_loc, int(lc), N, c1)) for lc in COMP_LAGS])
                    emp_v.append(float(np.mean(np.abs(ym_mod[bm] - (Bp @ h_comp)[bm]) ** 2)))
        sig2_eff = max(float(np.mean(emp_v)), sigma2_d)

        llr_slot = np.zeros((N_pay, len(data_syms), 4), dtype=np.float64)
        if sm_mode == "S2_TxSide_DCTWiener" and has_pn:
            inv_s2 = 1.0 / max(sig2_eff, 1e-4)
            for idx_m, m in enumerate(data_syms):
                ym = y_rx[m * Nsym + Ncp : (m + 1) * Nsym]
                ph_ext = phi_slot[m * Nsym + Ncp - 14 : (m + 1) * Nsym]
                T_mod = np.zeros((N, N), dtype=np.complex128)
                for lc_i, lc in enumerate(COMP_LAGS):
                    ep_l = np.exp(1j * ph_ext[14 + n_loc - int(lc)])
                    T_mod += (h_comp[lc_i] * ep_l)[:, None] * AH_lags_list[lc_i]
                y_sub = ym - T_mod @ X_tmpl[:, m]
                Td = T_mod[:, payload_bins]
                Gram = inv_s2 * (Td.conj().T @ Td) + np.eye(N_pay)
                Lg = np.linalg.cholesky(Gram)
                Li = solve_triangular(Lg, np.eye(N_pay), lower=True, check_finite=False)
                x_mmse = Li.conj().T @ (Li @ (inv_s2 * (Td.conj().T @ y_sub)))
                pv = np.sum(np.abs(Li) ** 2, axis=0)
                gain = np.maximum(1.0 - pv, 1e-3)
                llr_m, _, _ = soft_demap_qam(x_mmse / gain, pv / gain)
                llr_slot[:, idx_m, :] = llr_m
        else:
            if num["waveform"] != "OFDM":
                AD = AH_mod[:, payload_bins]
                AD_lags = np.array([cpp_lag_factor(n_loc, int(lc), N, c1)[:, None] * AD[(n_loc - int(lc)) % N, :] for lc in COMP_LAGS])
                h_ad = np.tensordot(h_comp, AD_lags, axes=(0, 0))
                inv_s2 = 1.0 / max(sig2_eff, 1e-4)
                Gram = inv_s2 * (h_ad.conj().T @ h_ad) + np.eye(N_pay)
                Lg = np.linalg.cholesky(Gram)
                Li = solve_triangular(Lg, np.eye(N_pay), lower=True, check_finite=False)
                pv_af = np.sum(np.abs(Li) ** 2, axis=0)
                gain_af = np.maximum(1.0 - pv_af, 1e-3)

            for idx_m, m in enumerate(data_syms):
                ym = y_rx[m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * phi_slot[m * Nsym + Ncp : (m + 1) * Nsym])
                if num["waveform"] == "OFDM":
                    ym_fd = np.fft.fft(ym, norm="ortho")
                    Hp = H_fd[payload_bins]
                    denom = (np.abs(Hp) ** 2) + sig2_eff
                    x_mmse = (np.conj(Hp) * ym_fd[payload_bins]) / denom
                    pv = sig2_eff / denom
                    gain = np.maximum(1.0 - pv, 1e-3)
                    llr_m, _, _ = soft_demap_qam(x_mmse / gain, pv / gain)
                else:
                    sp = AH_mod @ X_tmpl[:, m]
                    yp_td = sum(h_comp[i] * sp[(n_loc - int(lc)) % N] * cpp_lag_factor(n_loc, int(lc), N, c1) for i, lc in enumerate(COMP_LAGS))
                    y_sub = ym - yp_td
                    x_mmse = Li.conj().T @ (Li @ (inv_s2 * (h_ad.conj().T @ y_sub)))
                    llr_m, _, _ = soft_demap_qam(x_mmse / gain_af, pv_af / gain_af)
                llr_slot[:, idx_m, :] = llr_m

        dec_info, _, xs_coded, _ = codec.decode_and_reconstruct_soft(
            np.transpose(llr_slot, (1, 0, 2)).reshape(-1, 4)
        )
        xs_mat = xs_coded.reshape(len(data_syms), N_pay).T
        for idx_m, m in enumerate(data_syms):
            X_soft[payload_bins, m] = xs_mat[:, idx_m]

    return dec_info


def _eval_k3_trial(args_tup) -> Dict[str, Dict[float, int]]:
    (trial_idx, base_seed, snr_grid, snr_sr_db, f3db_hz, waveform, r1_cfg, run_all_sm, d2_override) = args_tup
    d2_lags_cur = D2_LAGS if d2_override is None else np.asarray(d2_override, dtype=int)
    num = build_k1_numerology(waveform=waveform)
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    AH_mod = num["AH_mod"]
    data_syms, payload_bins = num["data_syms"], num["payload_bins"]
    X_tmpl = num["X_tmpl"]
    codec: SlotQCLDPCCodec = num["codec"]

    Ntot = M * Nsym
    df_hz = 60e3
    Ts = 1.0 / (N * df_hz)
    sig2_1x = 4.0 * math.pi * f3db_hz * Ts
    active_frac = len(num["active_bins"]) / float(N)
    sigma2_r = active_frac * (10.0 ** (-snr_sr_db / 10.0))

    rng = np.random.default_rng(base_seed + trial_idx * 10007)

    info_bits, pay_syms = codec.encode_slot(rng)
    X_s_true = X_tmpl.copy()
    pay_mat = pay_syms.reshape(len(data_syms), len(payload_bins)).T
    for idx_m, m in enumerate(data_syms):
        X_s_true[payload_bins, m] = pay_mat[:, idx_m]
    x_s_td = np.hstack([add_cpp(AH_mod @ X_s_true[:, m], Ncp, c1) for m in range(M)])

    h1 = (rng.standard_normal(len(D1_LAGS)) + 1j * rng.standard_normal(len(D1_LAGS))) / math.sqrt(2.0 * len(D1_LAGS))
    h2 = (rng.standard_normal(len(d2_lags_cur)) + 1j * rng.standard_normal(len(d2_lags_cur))) / math.sqrt(2.0 * len(d2_lags_cur))

    L_pad = 24
    x_s_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_s_td])
    idx_r = L_pad + np.arange(Ntot)
    r_relay_sig = np.zeros(Ntot, dtype=np.complex128)
    for p_i, d1 in enumerate(D1_LAGS):
        r_relay_sig += h1[p_i] * x_s_pad[idx_r - int(d1)]
    w_r = math.sqrt(sigma2_r / 2.0) * (rng.standard_normal(Ntot) + 1j * rng.standard_normal(Ntot))
    G_af = 1.0 / math.sqrt(active_frac * float(np.sum(np.abs(h1) ** 2)) + sigma2_r)

    phi_r = generate_oscillator_phase(rng, Ntot, sig2_1x)
    x_r_imp = G_af * np.exp(1j * phi_r) * (r_relay_sig + w_r)
    x_r_cln = G_af * (r_relay_sig + w_r)

    x_ri_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_r_imp])
    x_rc_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_r_cln])
    y_d_sig_imp = np.zeros(Ntot, dtype=np.complex128)
    y_d_sig_cln = np.zeros(Ntot, dtype=np.complex128)
    for q_i, d2 in enumerate(d2_lags_cur):
        y_d_sig_imp += h2[q_i] * x_ri_pad[idx_r - int(d2)]
        y_d_sig_cln += h2[q_i] * x_rc_pad[idx_r - int(d2)]

    w_d_unit = (rng.standard_normal(Ntot) + 1j * rng.standard_normal(Ntot)) / math.sqrt(2.0)

    chosen_sm = str(r1_cfg["best_sm"])
    out_res: Dict[str, Dict[float, int]] = {}

    for snr_db in snr_grid:
        sigma2_d = active_frac * (10.0 ** (-float(snr_db) / 10.0))
        sq_d = math.sqrt(sigma2_d)
        y_imp = y_d_sig_imp + sq_d * w_d_unit
        y_ctl = y_d_sig_cln + sq_d * w_d_unit

        if run_all_sm:
            sm_list = (run_all_sm,) if isinstance(run_all_sm, str) else ("S1_RxSide_DCTWiener", "S2_TxSide_DCTWiener", "S3_SampleTridiagMAP")
            for sm in sm_list:
                dec_sm = _run_s_steelman_k3(sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True)
                out_res.setdefault(sm, {})[float(snr_db)] = score_slot_fer(dec_sm, info_bits)
            continue

        # Arm U (gifted phi_r AND h1), Arm C (exact same blind S on unimpaired y_ctl!),
        # U_clean_only_phi (gifted phi_r=0 ONLY, blind cascaded CE — aligned clean sanity check for phi_r gift),
        # and U_clean_phi_and_h1 (also gifted h1 on y_ctl — isolates value of knowing h1 alone on clean).
        fe_u = score_slot_fer(_run_u_oracle_k3(y_imp, phi_r, h1, d2_lags_cur, G_af, sigma2_r, sigma2_d, num), info_bits)
        fe_uc_phi = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_ctl, sigma2_d, 0.0, num, r1_cfg, has_pn=False), info_bits)
        fe_uc_h1 = score_slot_fer(_run_u_oracle_k3(y_ctl, np.zeros(Ntot), h1, d2_lags_cur, G_af, sigma2_r, sigma2_d, num), info_bits)
        fe_c = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_ctl, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True), info_bits)
        fe_s = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True), info_bits)
        fe_d = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True, true_X_s=X_s_true), info_bits)

        for k_arm, val in (
            ("U_imp", fe_u), ("S_imp", fe_s), ("C_clean_S", fe_c), ("U_clean", fe_uc_phi),
            ("U_clean_phi_and_h1", fe_uc_h1), ("D_true_data", fe_d),
        ):
            out_res.setdefault(k_arm, {})[float(snr_db)] = int(val)

    return out_res


def run_k3_suite(
    n_tune: int = 24,
    n_eval: int = 240,
    n_scope: int = 120,
    workers: int = 1,
    out_json: str = "ideas/r26/k3_summary.json",
) -> Dict[str, object]:
    t0 = time.time()
    snr_grid = [4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 24.0, 26.0]
    seed_tune, seed_eval, seed_scope = 20266301, 20267301, 20268301

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_k3_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_k3_trial, tasks))

    r1_base = {
        "dct_order": 64, "dct_order_s2": 64,
        "prior_scale": 1.0, "prior_scale_s1": 1.0, "prior_scale_s2": 1.0,
        "best_sm": "S3_SampleTridiagMAP",
    }
    tune_snrs = [16.0, 20.0]

    def eval_k3_r1(ovr, target_sm):
        rows = map_trials([(i, seed_tune, tune_snrs, 30.0, 15e3, "OFDM", {**r1_base, **ovr}, target_sm, None) for i in range(n_tune)])
        return float(np.mean([r[target_sm][s] for r in rows for s in tune_snrs]))

    r1_dct_s1 = tune_r1_grid_auto_expand(
        lambda d: eval_k3_r1({"dct_order": int(d)}, "S1_RxSide_DCTWiener"),
        init_grid=[32, 64, 128],
        expand_low=lambda lo: int(lo // 2) if lo >= 16 else None,
        expand_high=lambda hi: int(hi + 64) if hi < 256 else None,
    )
    r1_base["dct_order"] = int(r1_dct_s1["best_param"])

    r1_ps_s1 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale_s1": float(ps)}, "S1_RxSide_DCTWiener"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale_s1"] = float(r1_ps_s1["best_param"])

    r1_dct_s2 = tune_r1_grid_auto_expand(
        lambda d: eval_k3_r1({"dct_order_s2": int(d)}, "S2_TxSide_DCTWiener"),
        init_grid=[32, 64, 128],
        expand_low=lambda lo: int(lo // 2) if lo >= 16 else None,
        expand_high=lambda hi: int(hi + 64) if hi < 256 else None,
    )
    r1_base["dct_order_s2"] = int(r1_dct_s2["best_param"])

    r1_ps_s2 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale_s2": float(ps)}, "S2_TxSide_DCTWiener"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale_s2"] = float(r1_ps_s2["best_param"])

    r1_ps_s3 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale": float(ps)}, "S3_SampleTridiagMAP"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale"] = float(r1_ps_s3["best_param"])

    rows_all = map_trials([(i, seed_tune, tune_snrs, 30.0, 15e3, "OFDM", r1_base, True, None) for i in range(n_tune)])
    sm_names = ("S1_RxSide_DCTWiener", "S2_TxSide_DCTWiener", "S3_SampleTridiagMAP")
    sm_scores = {sm: float(np.mean([r[sm][s] for r in rows_all for s in tune_snrs])) for sm in sm_names}
    r1_base["best_sm"] = min(sm_scores, key=sm_scores.get)

    eval_rows = map_trials([(i, seed_eval, snr_grid, 30.0, 15e3, "OFDM", r1_base, False, None) for i in range(n_eval)])
    arms = list(eval_rows[0].keys())
    prim_acc = {a: {s: [int(r[a][s]) for r in eval_rows] for s in snr_grid} for a in arms}
    verdict_primary = evaluate_criterion_v2(
        snr_grid, prim_acc["U_imp"], prim_acc["S_imp"], prim_acc["C_clean_S"],
        fer_u_ctl=prim_acc["U_clean"], fer_d_imp=prim_acc["D_true_data"], thr_db=1.0, thr_ratio=5.0, min_n_frames=200,
    )
    clean_h1_curve = {f"{s:.1f}dB": round(float(np.mean(prim_acc["U_clean_phi_and_h1"][s])), 5) for s in snr_grid}

    scope_snrs = [4.0, 8.0, 12.0, 16.0, 20.0, 24.0, 26.0]
    s1tap_rows = map_trials([(i, seed_scope + 300000, scope_snrs, 30.0, 15e3, "OFDM", r1_base, False, [0]) for i in range(n_scope)])
    s1_acc = {a: {s: [int(r[a][s]) for r in s1tap_rows] for s in scope_snrs} for a in arms}
    verdict_single_tap_hop2 = evaluate_criterion_v2(
        scope_snrs, s1_acc["U_imp"], s1_acc["S_imp"], s1_acc["C_clean_S"],
        fer_u_ctl=s1_acc["U_clean"], fer_d_imp=s1_acc["D_true_data"], thr_db=1.0, thr_ratio=5.0, min_n_frames=max(1, n_scope),
    )

    afdm_rows = map_trials([(i, seed_scope, scope_snrs, 30.0, 15e3, "AFDM", r1_base, False, None) for i in range(n_scope)])
    af_acc = {a: {s: [int(r[a][s]) for r in afdm_rows] for s in scope_snrs} for a in arms}
    verdict_afdm = evaluate_criterion_v2(
        scope_snrs, af_acc["U_imp"], af_acc["S_imp"], af_acc["C_clean_S"],
        fer_u_ctl=af_acc["U_clean"], fer_d_imp=af_acc["D_true_data"], thr_db=1.0, thr_ratio=5.0, min_n_frames=max(1, n_scope),
    )

    payload = {
        "setting": "K3_TwoHop_AF_Relay_LO_Before_SecondMultipath",
        "criterion_version": "v2 (2026-12-06 09:52)",
        "elapsed_sec": round(time.time() - t0, 2),
        "r2_verified_sources": {
            "Rabiei_TCOM_2011": "IEEE Trans. Commun., vol. 59, no. 5, pp. 1458-1466, May 2011 (doi:10.1109/tcomm.2011.030411.100206)",
            "Wang_TWC_2015": "IEEE Trans. Wireless Commun., vol. 14, no. 11, 2015 (arXiv:1309.7564, opened PDF)",
            "TR_38_821": "3GPP TR 38.821 transparent satellite frequency-conversion payload",
        },
        "physical_check": {
            "d1_lags": D1_LAGS.tolist(),
            "d2_lags": D2_LAGS.tolist(),
            "hop2_delay_spread_samples": int(D2_LAGS[-1] - D2_LAGS[0]),
            "head_to_tail_diff_rms_deg": round(math.sqrt(4.0 * math.pi * 15e3 * 8.0 / (256 * 60e3)) * 180.0 / math.pi, 2),
            "snr_sr_db": 30.0,
        },
        "r1_tuning": {
            "dct_order_s1": r1_dct_s1, "prior_scale_s1": r1_ps_s1,
            "dct_order_s2": r1_dct_s2, "prior_scale_s2": r1_ps_s2,
            "prior_scale_s3": r1_ps_s3,
            "sm_tune_scores": sm_scores, "frozen_r1_cfg": r1_base,
        },
        "primary_ofdm": verdict_primary,
        "clean_u_with_h1_curve": clean_h1_curve,
        "scope_single_tap_hop2_ofdm": verdict_single_tap_hop2,
        "scope_afdm": verdict_afdm,
        "HIT": verdict_primary["HIT"],
    }
    cfg = {
        "N": 256, "Ncp": 20, "M": 12, "df_hz": 60e3, "f3db_relay_hz": 15e3, "snr_sr_db": 30.0,
        "d1_lags": D1_LAGS.tolist(), "d2_lags": D2_LAGS.tolist(),
        "n_tune": n_tune, "n_eval": n_eval, "n_scope": n_scope, "workers": workers,
    }
    save_r26_json(out_json, payload, config=cfg, has_pd_gate=False)
    return payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--n-tune", type=int, default=24)
    ap.add_argument("--n-eval", type=int, default=240)
    ap.add_argument("--n-scope", type=int, default=120)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--out", type=str, default="ideas/r26/k3_summary.json")
    args = ap.parse_args()
    if args.smoke:
        res = run_k3_suite(n_tune=1, n_eval=2, n_scope=1, workers=1, out_json=args.out)
    else:
        res = run_k3_suite(n_tune=args.n_tune, n_eval=args.n_eval, n_scope=args.n_scope, workers=args.workers, out_json=args.out)
    print(json.dumps({
        "setting": res["setting"],
        "elapsed_sec": res["elapsed_sec"],
        "physical_check": res["physical_check"],
        "best_sm": res["r1_tuning"]["frozen_r1_cfg"]["best_sm"],
        "HIT": res["HIT"],
        "readout_mode": res["primary_ofdm"]["readout_mode"],
        "curves": res["primary_ofdm"]["curves"],
    }, indent=2))


if __name__ == "__main__":
    main()
