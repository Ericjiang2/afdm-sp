#!/usr/bin/env python3
"""Wave-3 Teardown Probe p5: Dual-LEO Cooperative 2x2 Spatial-Multiplexing Downlink under
Onboard Saturated Ka-Band Saleh TWTA + Opposite Residual Fractional Delay-Doppler.

Strict Round-25 Rule 1 (`先拆台再复现`): Runs ONLY
  (0) UnimpairedHW_SameCE (linear TWTA with the exact same blind 2D-NOMP + R3 receiver,
      isolating pure TWTA hardware impairment gap from generic channel estimation error),
  (1) Oracle_TrueH_JointWL_GAMP (knows true 2x2 doubly-dispersive channels + exact calibrated
      Saleh TWTA, runs multi-stream Bandlimited Widely-Linear Wirtinger Gauss-Newton + 4-iter
      BCJR turbo soft prior),
  (2) Steelman_WachowiakMCNC_R1R3 (calibrated complex Bussgang gain/phase compensation +
      orthogonal-guard continuous 2D-NOMP + R1 grid over effective distortion variance & damping
      + 5-iter Wachowiak-Kryszkiewicz TCOM'24 / Kim-Stuber soft bandlimited PA distortion
      reconstruction & cancellation + R3 semi-blind full-frame channel refinement),
across AFDM, TDKD-OFDM, and DFT-s-OFDM.
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import json
import time
import argparse
from concurrent.futures import ProcessPoolExecutor
import numpy as np

from h_r25n_p1_ul_pa_pn_dd_teardown import (
    make_daft,
    conv_encode_rate,
    bcjr_decode,
    CONST_64QAM,
    CONST_BITS64,
    physical_channel_matrix,
    symbols_to_llr,
    llr_to_soft_symbols,
)
from h_r25n_p4_sbfd_lna_xmd_teardown import build_bandlimit_ops

N_SUB = 256
L_CP = 16
OSR = 4
E_OP, R_OP = build_bandlimit_ops(N_SUB, osr=OSR)


def linear_mmse_pic(y_stack, A_stack, s_mean, s_var, eff_noise_var):
    """Exact push-through N_tot_sym x N_tot_sym MMSE-PIC."""
    N_d = A_stack.shape[1]
    r_res = y_stack - A_stack @ s_mean
    inv_nv = 1.0 / max(eff_noise_var, 1e-6)
    G = inv_nv * (A_stack.conj().T @ A_stack)
    b = inv_nv * (A_stack.conj().T @ r_res)
    M_sys = G * s_var[None, :] + np.eye(N_d)
    M_inv_G = np.linalg.solve(M_sys, G)
    M_inv_b = np.linalg.solve(M_sys, b)
    xi = np.real(np.diag(M_inv_G))
    denom = np.maximum(1.0 - s_var * xi, 1e-6)
    eta = xi / denom
    s_ext = s_mean + M_inv_b / np.maximum(xi, 1e-8)
    post_var = 1.0 / np.maximum(eta, 1e-5)
    return s_ext, post_var


def saleh_twta(u_os, ibo_db):
    """Standard Saleh (IEEE TCOM 1981) Ka-band TWTA model normalized to unit small-signal gain."""
    if ibo_db >= 35.0:
        return u_os.copy()
    r_sat = np.sqrt(10.0 ** (ibo_db / 10.0))
    rn = np.abs(u_os) / max(r_sat, 1e-9)
    g_am = 1.0 / (1.0 + rn * rn)
    phi_pm = (np.pi / 3.0) * (rn * rn) / (1.0 + rn * rn)
    return u_os * g_am * np.exp(1j * phi_pm)


def saleh_wirtinger_jac(u_os, ibo_db):
    if ibo_db >= 35.0:
        return np.ones_like(u_os, dtype=complex), np.zeros_like(u_os, dtype=complex)
    r_sat2 = max(10.0 ** (ibo_db / 10.0), 1e-18)
    q = (np.abs(u_os) ** 2) / r_sat2
    denom = 1.0 + q
    h = np.exp(1j * (np.pi / 3.0) * q / denom) / denom
    dh_dq = h * (-1.0 / denom + 1j * (np.pi / 3.0) / (denom * denom))
    J1 = h + q * dh_dq
    J2 = ((u_os ** 2) / r_sat2) * dh_dq
    return J1, J2


def calibrate_bussgang_saleh(ibo_db, is_single_carrier=False):
    if ibo_db >= 35.0:
        return 1.0 + 0.0j, 0.0
    rng = np.random.default_rng(99991)
    kappas, dvars = [], []
    F_d = np.fft.fft(np.eye(N_SUB), norm="ortho")
    for _ in range(40):
        idx = rng.integers(0, 64, size=N_SUB)
        x = CONST_64QAM[idx] if is_single_carrier else (F_d.conj().T @ CONST_64QAM[idx])
        y = R_OP @ saleh_twta(E_OP @ x, ibo_db)
        kap = np.vdot(x, y) / max(np.vdot(x, x).real, 1e-12)
        d = y - kap * x
        kappas.append(kap)
        dvars.append(float(np.mean(np.abs(d) ** 2)))
    return complex(np.mean(kappas)), float(np.mean(dvars))


def make_2sat_waveform(wf_type):
    """Strict zero-ISI, zero-inter-satellite-pilot-overlap 96/256 overhead (160 data symbols/sat) across all 3 waveforms!"""
    N = N_SUB
    if wf_type == "AFDM":
        c1 = 5.0 / (2.0 * N)
        c2 = 1.0 / (2.0 * N)
        A = make_daft(N, c1, c2)
        Phi_H = A.conj().T
        # With 2*N*c1 = 5, tau in [0, 3.8], nu in [-2.35, +2.35], shift (2*N*c1*tau + nu) is in [-2.35, +21.35] backward!
        # Put Sat 0 pilot at 28 -> shifts into [5..31]; Sat 1 pilot at 66 -> shifts into [43..69];
        # Data at [96..250) (154? Let's make exact 160 data symbols: [92..252), 252-92 = 160!):
        # Wait: data[92] shifts backward by at most 21.35 -> 70.65 > 69! And data[251] shifts forward by at most 2.35 -> 253.35 < 256 (zero wrap into [5..31])!
        data_idx = np.arange(92, 252)  # 160 data symbols per sat
        s_pil0 = np.zeros(N, dtype=complex); s_pil0[28] = np.sqrt(96.0)
        s_pil1 = np.zeros(N, dtype=complex); s_pil1[66] = np.sqrt(96.0)
        P_obs0 = A[np.arange(5, 33), :]
        P_obs1 = A[np.arange(43, 71), :]
        return Phi_H, data_idx, [s_pil0, s_pil1], "AFDM", c1, [P_obs0, P_obs1]
    elif wf_type in ("OFDM", "DFTS"):
        # 4 non-uniform clusters of 24 samples = 96 samples total -> exact 160 data symbols!
        # Inside each 24-sample cluster: [5 zero | 6 Sat0 Chu | 5 zero | 6 Sat1 Chu | 2 zero]
        # Since max_tau <= 3.8 < 5.0, Sat 0 clean window seg[5:13] and Sat 1 clean window seg[16:24] are 100% DISJOINT!
        segs = [np.arange(5, 29), np.arange(69, 93), np.arange(137, 161), np.arange(205, 229)]  # 4 * 24 = 96!
        pil_td = np.concatenate(segs)
        mask = np.ones(N, dtype=bool)
        mask[pil_td] = False
        data_idx = np.where(mask)[0]  # exact 160 data symbols!
        if wf_type == "OFDM":
            F_d = np.fft.fft(np.eye(len(data_idx)), norm="ortho")
            Phi_H = np.eye(N, dtype=complex)
            Phi_H[np.ix_(data_idx, data_idx)] = F_d.conj().T
        else:
            Phi_H = np.eye(N, dtype=complex)
        s_pil0 = np.zeros(N, dtype=complex)
        s_pil1 = np.zeros(N, dtype=complex)
        for ic, seg in enumerate(segs):
            q = np.arange(6)
            s_pil0[seg[5:11]] = np.sqrt(96.0 / 24.0) * np.exp(1j * np.pi * (1 + 2 * ic) * q * (q + 1) / 6.0)
            s_pil1[seg[16:22]] = np.sqrt(96.0 / 24.0) * np.exp(1j * np.pi * (3 + 2 * ic) * q * (q + 1) / 6.0)
        P_obs0 = np.eye(N)[np.concatenate([seg[5:12] for seg in segs]), :]
        P_obs1 = np.eye(N)[np.concatenate([seg[16:22] for seg in segs]), :]
        return Phi_H, data_idx, [s_pil0, s_pil1], "OFDM", 0.0, [P_obs0, P_obs1]
    raise ValueError(wf_type)


def make_prefix_fft(x_td, wf_base, c1):
    N_tot = N_SUB + L_CP
    P_vec = np.zeros(N_tot, dtype=complex)
    P_vec[L_CP:] = x_td
    for m in range(L_CP):
        src = N_SUB - L_CP + m
        if wf_base == "AFDM":
            n_neg = m - L_CP
            P_vec[m] = np.exp(-1j * 2.0 * np.pi * c1 * (N_SUB ** 2 + 2.0 * N_SUB * n_neg)) * x_td[src]
        else:
            P_vec[m] = x_td[src]
    return np.fft.fft(P_vec), np.fft.fftfreq(N_tot) * N_tot


def eval_atom(F_p, k_tot, tau, nu):
    N_tot = N_SUB + L_CP
    sh = np.fft.ifft(np.exp(-1j * 2.0 * np.pi * k_tot * tau / N_tot) * F_p)[L_CP:]
    return sh * np.exp(1j * 2.0 * np.pi * nu * np.arange(N_SUB) / N_SUB)


def joint_2sat_nomp(y_rx, P_obs_list, x_pil_list, wf_base, c1, K_max=3):
    tau_grid = np.linspace(0.0, 4.0, 25)
    nu_grids = [np.linspace(1.0, 2.6, 25), np.linspace(-2.6, -1.0, 25)]
    disjoint = (P_obs_list[0].shape != P_obs_list[1].shape) or (not np.allclose(P_obs_list[0], P_obs_list[1]))
    H_hats = [np.zeros((N_SUB, N_SUB), dtype=complex), np.zeros((N_SUB, N_SUB), dtype=complex)]

    if disjoint:
        for s in range(2):
            P_obs = P_obs_list[s]
            F_p, k_tot = make_prefix_fft(x_pil_list[s], wf_base, c1)
            z_t = P_obs @ y_rx
            res = z_t.copy()
            A_list, meta = [], []
            for tau in tau_grid:
                for nu in nu_grids[s]:
                    A_list.append(P_obs @ eval_atom(F_p, k_tot, tau, nu))
                    meta.append((float(tau), float(nu)))
            A_mat = np.column_stack(A_list)
            A_u = A_mat / np.maximum(np.linalg.norm(A_mat, axis=0), 1e-12)[None, :]
            atoms, ts, ns, gains = [], [], [], []
            for _ in range(K_max):
                corrs = np.abs(A_u.conj().T @ res)
                idx = int(np.argmax(corrs))
                if float(corrs[idx] ** 2) < 0.025 * float(np.sum(np.abs(z_t) ** 2)):
                    break
                tb, nb = meta[idx]
                for st, sn in [(0.08, 0.05), (0.02, 0.015)]:
                    best_e = 1e30
                    for dt in (-st, 0.0, st):
                        tc = float(np.clip(tb + dt, 0.0, 4.2))
                        for dn in (-sn, 0.0, sn):
                            nc = nb + dn
                            vc = P_obs @ eval_atom(F_p, k_tot, tc, nc)
                            B_try = np.column_stack(atoms + [vc])
                            g_try, _, _, _ = np.linalg.lstsq(B_try, z_t, rcond=None)
                            err = float(np.sum(np.abs(z_t - B_try @ g_try) ** 2))
                            if err < best_e:
                                best_e, best_pair, best_v = err, (tc, nc), vc
                    tb, nb = best_pair
                atoms.append(best_v); ts.append(tb); ns.append(nb)
                B_cur = np.column_stack(atoms)
                gains, _, _, _ = np.linalg.lstsq(B_cur, z_t, rcond=None)
                res = z_t - B_cur @ gains
            if len(gains) > 0:
                H_hats[s] = physical_channel_matrix(N_SUB, L_CP, np.array(ts), np.array(ns), np.array(gains), wf_base, c1)
        return H_hats
    else:
        P_obs = P_obs_list[0]
        z_t = P_obs @ y_rx
        res = z_t.copy()
        Fp_s = [make_prefix_fft(x_pil_list[s], wf_base, c1) for s in range(2)]
        A_list, meta = [], []
        for s in range(2):
            for tau in tau_grid:
                for nu in nu_grids[s]:
                    A_list.append(P_obs @ eval_atom(Fp_s[s][0], Fp_s[s][1], tau, nu))
                    meta.append((s, float(tau), float(nu)))
        A_mat = np.column_stack(A_list)
        A_u = A_mat / np.maximum(np.linalg.norm(A_mat, axis=0), 1e-12)[None, :]
        picked, atoms, gains = [], [], []
        for _ in range(2 * K_max):
            corrs = np.abs(A_u.conj().T @ res)
            idx = int(np.argmax(corrs))
            if float(corrs[idx] ** 2) < 0.02 * float(np.sum(np.abs(z_t) ** 2)):
                break
            sb, tb, nb = meta[idx]
            for st, sn in [(0.08, 0.05), (0.02, 0.015)]:
                best_e = 1e30
                for dt in (-st, 0.0, st):
                    tc = float(np.clip(tb + dt, 0.0, 4.2))
                    for dn in (-sn, 0.0, sn):
                        nc = nb + dn
                        vc = P_obs @ eval_atom(Fp_s[sb][0], Fp_s[sb][1], tc, nc)
                        B_try = np.column_stack(atoms + [vc])
                        g_try, _, _, _ = np.linalg.lstsq(B_try, z_t, rcond=None)
                        err = float(np.sum(np.abs(z_t - B_try @ g_try) ** 2))
                        if err < best_e:
                            best_e, best_pair, best_v = err, (tc, nc), vc
                tb, nb = best_pair
            picked.append((sb, tb, nb))
            atoms.append(best_v)
            B_cur = np.column_stack(atoms)
            gains, _, _, _ = np.linalg.lstsq(B_cur, z_t, rcond=None)
            res = z_t - B_cur @ gains
        for s in range(2):
            gs = [gains[i] for i, p in enumerate(picked) if p[0] == s]
            ts = [p[1] for p in picked if p[0] == s]
            ns = [p[2] for p in picked if p[0] == s]
            if len(gs) > 0:
                H_hats[s] = physical_channel_matrix(N_SUB, L_CP, np.array(ts), np.array(ns), np.array(gs), wf_base, c1)
        return H_hats


def decode_64qam_stream(sh, pv, perm, inv_perm, n_info, rate_mode, damp):
    llr_sym = symbols_to_llr(sh, pv, qam_order=64)
    dec_info, llr_post_cod = bcjr_decode(llr_sym[inv_perm], n_info, rate_mode=rate_mode)
    sm_new, sv_new = llr_to_soft_symbols(damp * llr_post_cod[perm], qam_order=64)
    return dec_info, sm_new, sv_new


def joint_2stream_mmse_bcjr(y_stack, G_mat, s_means, s_vars, sigma2_eff, bits_list, n_info, rate_mode, perm, inv_perm, damp=0.8):
    N_d = len(s_means[0])
    sh_all, pv_all = linear_mmse_pic(y_stack, G_mat, np.concatenate(s_means), np.concatenate(s_vars), sigma2_eff)
    new_means, new_vars, errs = [], [], []
    for s in range(2):
        sl = slice(s * N_d, (s + 1) * N_d)
        b_hat, sm_n, sv_n = decode_64qam_stream(sh_all[sl], pv_all[sl], perm, inv_perm, n_info, rate_mode, damp)
        new_means.append(sm_n)
        new_vars.append(sv_n)
        errs.append(int(not np.array_equal(b_hat, bits_list[s])))
    return new_means, new_vars, max(errs)


def oracle_joint_bandlim_gn(Y_rx, H_true, Phi_H, data_idx, s_pil_list, ibo_db, sigma2, bits_list, n_info, rate_mode, perm, inv_perm):
    N_d = len(data_idx)
    is_sc = np.allclose(Phi_H, np.eye(N_SUB))
    kap, dvar = calibrate_bussgang_saleh(ibo_db, is_single_carrier=is_sc)
    Phi_d = Phi_H[:, data_idx]
    x_pil = [Phi_H @ s_pil_list[0], Phi_H @ s_pil_list[1]]

    y_buss = [Y_rx[m] - kap * (H_true[m][0] @ x_pil[0] + H_true[m][1] @ x_pil[1]) for m in range(2)]
    G_st = np.vstack([np.hstack([kap * (H_true[m][0] @ Phi_d), kap * (H_true[m][1] @ Phi_d)]) for m in range(2)])
    s_means = [np.zeros(N_d, dtype=complex), np.zeros(N_d, dtype=complex)]
    s_vars = [np.ones(N_d, dtype=float), np.ones(N_d, dtype=float)]
    s_means, s_vars, fer = joint_2stream_mmse_bcjr(
        np.concatenate(y_buss), G_st, s_means, s_vars, max(sigma2 + dvar, 1e-4),
        bits_list, n_info, rate_mode, perm, inv_perm, damp=0.85
    )
    if ibo_db >= 35.0 or fer == 0:
        return fer

    s_curr = [s_means[0].copy(), s_means[1].copy()]
    EP = E_OP @ Phi_d
    for _ in range(4):
        for _ in range(3):
            x_c = [x_pil[s] + Phi_d @ s_curr[s] for s in range(2)]
            u_os = [E_OP @ x_c[s] for s in range(2)]
            v_nl = [R_OP @ saleh_twta(u_os[s], ibo_db) for s in range(2)]
            res_m = [Y_rx[m] - (H_true[m][0] @ v_nl[0] + H_true[m][1] @ v_nl[1]) for m in range(2)]
            L1_s, L2_s = [], []
            for s in range(2):
                J1, J2 = saleh_wirtinger_jac(u_os[s], ibo_db)
                L1_s.append(R_OP @ (J1[:, None] * EP))
                L2_s.append(R_OP @ (J2[:, None] * EP.conj()))
            A_blocks, b_blocks = [], []
            for m in range(2):
                row_cols = []
                for s in range(2):
                    M1 = H_true[m][s] @ L1_s[s]
                    M2 = H_true[m][s] @ L2_s[s]
                    row_cols.append(np.block([
                        [np.real(M1 + M2), np.real(1j * (M1 - M2))],
                        [np.imag(M1 + M2), np.imag(1j * (M1 - M2))],
                    ]))
                A_blocks.append(np.hstack(row_cols))
                b_blocks.append(np.concatenate([np.real(res_m[m]), np.imag(res_m[m])]))
            A_r = np.vstack(A_blocks)
            b_r = np.concatenate(b_blocks)
            prior_prec = np.concatenate([
                sigma2 / np.maximum(s_vars[0], 0.08),
                sigma2 / np.maximum(s_vars[0], 0.08),
                sigma2 / np.maximum(s_vars[1], 0.08),
                sigma2 / np.maximum(s_vars[1], 0.08),
            ])
            diff_prior = np.concatenate([
                np.real(s_means[0] - s_curr[0]), np.imag(s_means[0] - s_curr[0]),
                np.real(s_means[1] - s_curr[1]), np.imag(s_means[1] - s_curr[1]),
            ])
            H_gn = A_r.T @ A_r + np.diag(np.maximum(prior_prec, 0.03))
            ds_r = np.linalg.solve(H_gn, A_r.T @ b_r + prior_prec * diff_prior)
            s_curr[0] += 0.7 * (ds_r[:N_d] + 1j * ds_r[N_d : 2 * N_d])
            s_curr[1] += 0.7 * (ds_r[2 * N_d : 3 * N_d] + 1j * ds_r[3 * N_d :])

        H_inv_diag = np.diag(np.linalg.inv(H_gn / max(sigma2, 1e-4) + np.eye(4 * N_d) * 1e-6))
        errs = []
        for s in range(2):
            v_s = np.maximum(H_inv_diag[2 * s * N_d : (2 * s + 1) * N_d] + H_inv_diag[(2 * s + 1) * N_d : (2 * s + 2) * N_d], 1e-3)
            b_hat, sm_n, sv_n = decode_64qam_stream(s_curr[s], v_s, perm, inv_perm, n_info, rate_mode, 0.85)
            s_means[s], s_vars[s] = sm_n, sv_n
            errs.append(int(not np.array_equal(b_hat, bits_list[s])))
        fer = max(errs)
        if fer == 0:
            break
    return fer


def steelman_wachowiak_mcnc_r1r3(Y_rx, Phi_H, data_idx, s_pil_list, wf_base, c1, P_obs_list, ibo_db, sigma2, bits_list, n_info, rate_mode, perm, inv_perm, H_given=None):
    N_d = len(data_idx)
    is_sc = np.allclose(Phi_H, np.eye(N_SUB))
    kap, dvar_cal = calibrate_bussgang_saleh(ibo_db, is_single_carrier=is_sc)
    x_pil = [Phi_H @ s_pil_list[0], Phi_H @ s_pil_list[1]]
    Phi_d = Phi_H[:, data_idx]

    if H_given is not None:
        H_hat0 = [[H_given[m][0].copy(), H_given[m][1].copy()] for m in range(2)]
    else:
        # For time-orthogonal pilot waveforms (OFDM/DFTS), x_data == 0 on pilot slots, so the EXACT
        # post-TWTA pilot waveform v_pil = R_OP @ saleh_twta(E_OP @ x_pil, ibo_db) is known deterministically!
        if wf_base == "OFDM" and ibo_db < 35.0:
            v_pil = [R_OP @ saleh_twta(E_OP @ x_pil[0], ibo_db), R_OP @ saleh_twta(E_OP @ x_pil[1], ibo_db)]
            H_hat0 = [joint_2sat_nomp(Y_rx[m], P_obs_list, v_pil, wf_base, c1, K_max=3) for m in range(2)]
        else:
            H_hat0 = [[None, None], [None, None]]
            for m in range(2):
                hm_list = joint_2sat_nomp(Y_rx[m], P_obs_list, x_pil, wf_base, c1, K_max=3)
                H_hat0[m][0] = hm_list[0] / kap
                H_hat0[m][1] = hm_list[1] / kap

    d_grid = [(0.015, 0.80), (0.045, 0.80)] if ibo_db >= 35.0 else [
        (0.015, 0.70), (0.045, 0.70), (0.09, 0.70), (0.18, 0.70), (0.045, 0.90), (0.09, 0.90)
    ]
    out = {}
    ce_floor = 0.0 if (H_given is not None) else 0.030
    for df, dmp in d_grid:
        key = f"df{df:.3f}_g{dmp:.2f}"
        H_cur = [[H_hat0[m][0].copy(), H_hat0[m][1].copy()] for m in range(2)]
        s_means = [np.zeros(N_d, dtype=complex), np.zeros(N_d, dtype=complex)]
        s_vars = [np.ones(N_d, dtype=float), np.ones(N_d, dtype=float)]
        d_nl_hat = [np.zeros(N_SUB, dtype=complex), np.zeros(N_SUB, dtype=complex)]
        fer_cur = 1
        for r3_it in range(5):
            G_st = np.vstack([np.hstack([kap * (H_cur[m][0] @ Phi_d), kap * (H_cur[m][1] @ Phi_d)]) for m in range(2)])
            y_clean = [
                Y_rx[m] - (H_cur[m][0] @ d_nl_hat[0] + H_cur[m][1] @ d_nl_hat[1])
                - kap * (H_cur[m][0] @ x_pil[0] + H_cur[m][1] @ x_pil[1])
                for m in range(2)
            ]
            sig_eff = sigma2 + ce_floor + (dvar_cal if r3_it == 0 else df * float(0.5 * (np.mean(s_vars[0]) + np.mean(s_vars[1])) + 0.12))
            s_means, s_vars, fer_cur = joint_2stream_mmse_bcjr(
                np.concatenate(y_clean), G_st, s_means, s_vars, max(sig_eff, 1e-4),
                bits_list, n_info, rate_mode, perm, inv_perm, damp=dmp
            )
            if ibo_db < 35.0:
                for s in range(2):
                    xh = x_pil[s] + Phi_d @ s_means[s]
                    d_nl_hat[s] = (R_OP @ saleh_twta(E_OP @ xh, ibo_db)) - kap * xh
            # R3 Semi-blind pilot-window channel re-estimation after subtracting reconstructed data + PA distortion!
            if H_given is None and r3_it in (1, 3) and float(np.mean(s_vars[0]) + np.mean(s_vars[1])) < 1.3:
                v_data_hat = [
                    (R_OP @ saleh_twta(E_OP @ (x_pil[s] + Phi_d @ s_means[s]), ibo_db)) - (
                        (R_OP @ saleh_twta(E_OP @ x_pil[s], ibo_db)) if (wf_base == "OFDM" and ibo_db < 35.0) else (kap * x_pil[s])
                    )
                    for s in range(2)
                ]
                for m in range(2):
                    y_pil_clean = Y_rx[m] - (H_cur[m][0] @ v_data_hat[0] + H_cur[m][1] @ v_data_hat[1])
                    if wf_base == "OFDM" and ibo_db < 35.0:
                        H_cur[m] = joint_2sat_nomp(y_pil_clean, P_obs_list, v_pil, wf_base, c1, K_max=3)
                    else:
                        hm_l = joint_2sat_nomp(y_pil_clean, P_obs_list, x_pil, wf_base, c1, K_max=3)
                        H_cur[m] = [hm_l[0] / kap, hm_l[1] / kap]
        out[key] = fer_cur
    return out


def simulate_frame(args):
    seed, snr_db, ibo_db, rate_mode, wf_type = args
    rng = np.random.default_rng(seed)
    bps = 6
    Phi_H, data_idx, s_pil_list, wf_base, c1, P_obs_list = make_2sat_waveform(wf_type)
    N_d = len(data_idx)
    n_coded = N_d * bps  # 1152 coded bits
    n_info = (n_coded // 2 - 6) if rate_mode == "1/2" else ((n_coded * 2) // 3 - 6)
    perm = np.arange(n_coded).reshape(bps, N_d).T.ravel()
    inv_perm = np.argsort(perm)

    bits_list, x_td_list, v_tx_list = [], [], []
    for s in range(2):
        bits = rng.integers(0, 2, size=n_info)
        c_bits = conv_encode_rate(bits, rate_mode=rate_mode)
        c_int = c_bits[perm]
        cb_mat = c_int.reshape(N_d, bps)
        # Match CONST_BITS64 indexing: _ic has bits [b0..b5]
        sym_idx = (cb_mat[:, 0] << 5) | (cb_mat[:, 1] << 4) | (cb_mat[:, 2] << 3) | (cb_mat[:, 3] << 2) | (cb_mat[:, 4] << 1) | cb_mat[:, 5]
        s_vec = s_pil_list[s].copy()
        s_vec[data_idx] = CONST_64QAM[sym_idx]
        x_td = Phi_H @ s_vec
        v_tx = R_OP @ saleh_twta(E_OP @ x_td, ibo_db)
        bits_list.append(bits)
        x_td_list.append(x_td)
        v_tx_list.append(v_tx)

    k_rice = 10.0 ** (6.0 / 10.0)
    th0 = np.deg2rad(rng.uniform(-55.0, -20.0))
    th1 = np.deg2rad(rng.uniform(20.0, 55.0))
    a_los = [np.array([1.0, np.exp(1j * np.pi * np.sin(th0))]), np.array([1.0, np.exp(1j * np.pi * np.sin(th1))])]
    nu_ranges = [(1.25, 2.35), (-2.35, -1.25)]
    H_true = [[None, None], [None, None]]
    for s in range(2):
        taus = np.sort(rng.uniform(0.0, 3.8, size=3))
        taus[0] = rng.uniform(0.0, 1.2)
        nus = rng.uniform(nu_ranges[s][0], nu_ranges[s][1], size=3)
        los_ph = np.exp(1j * rng.uniform(0, 2 * np.pi))
        for m in range(2):
            g_los = np.sqrt(k_rice / (k_rice + 1.0)) * los_ph * a_los[s][m]
            g_nlos = np.sqrt(1.0 / (2.0 * (k_rice + 1.0))) * (rng.standard_normal(2) + 1j * rng.standard_normal(2)) / np.sqrt(2.0)
            gains = np.array([g_los, g_nlos[0], g_nlos[1]])
            H_true[m][s] = physical_channel_matrix(N_SUB, L_CP, taus, nus, gains, wf_base, c1)

    sigma2 = 10.0 ** (-snr_db / 10.0)
    noise = np.sqrt(sigma2 / 2.0) * (rng.standard_normal((2, N_SUB)) + 1j * rng.standard_normal((2, N_SUB)))
    Y_rx = [H_true[m][0] @ v_tx_list[0] + H_true[m][1] @ v_tx_list[1] + noise[m] for m in range(2)]
    Y_lin = [H_true[m][0] @ x_td_list[0] + H_true[m][1] @ x_td_list[1] + noise[m] for m in range(2)]

    res_unimp = steelman_wachowiak_mcnc_r1r3(
        Y_lin, Phi_H, data_idx, s_pil_list, wf_base, c1, P_obs_list, 40.0, sigma2, bits_list, n_info, rate_mode, perm, inv_perm
    )
    fer_unimp_same_ce = min(res_unimp.values())
    fer_oracle = oracle_joint_bandlim_gn(
        Y_rx, H_true, Phi_H, data_idx, s_pil_list, ibo_db, sigma2, bits_list, n_info, rate_mode, perm, inv_perm
    )
    res_steel_trueh = steelman_wachowiak_mcnc_r1r3(
        Y_rx, Phi_H, data_idx, s_pil_list, wf_base, c1, P_obs_list, ibo_db, sigma2, bits_list, n_info, rate_mode, perm, inv_perm, H_given=H_true
    )
    res_steel = steelman_wachowiak_mcnc_r1r3(
        Y_rx, Phi_H, data_idx, s_pil_list, wf_base, c1, P_obs_list, ibo_db, sigma2, bits_list, n_info, rate_mode, perm, inv_perm
    )
    return {
        "UnimpairedHW_SameCE": fer_unimp_same_ce,
        "Oracle_JointWL": fer_oracle,
        "Steel_TrueH": min(res_steel_trueh.values()),
        "Steel": res_steel,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=int, default=32)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out", type=str, default="p5_dualleo_twta_summary.json")
    args = parser.parse_args()

    t0 = time.time()
    configs = [
        ("TWTA_IBO0.0_R12_AFDM", 0.0, "1/2", "AFDM", [20.0, 24.0, 28.0]),
        ("TWTA_IBO0.0_R12_OFDM", 0.0, "1/2", "OFDM", [20.0, 24.0, 28.0]),
        ("TWTA_IBO0.0_R12_DFTS", 0.0, "1/2", "DFTS", [20.0, 24.0, 28.0]),
        ("TWTA_IBO1.0_R23_AFDM", 1.0, "2/3", "AFDM", [22.0, 26.0, 30.0]),
        ("TWTA_IBO1.0_R23_OFDM", 1.0, "2/3", "OFDM", [22.0, 26.0, 30.0]),
        ("TWTA_IBO1.0_R23_DFTS", 1.0, "2/3", "DFTS", [22.0, 26.0, 30.0]),
    ]

    summary = {}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for name, ibo, rate, wf, snrs in configs:
            summary[name] = {}
            for snr in snrs:
                tasks = [(55000 + int(snr * 10) + 1000 * f, snr, ibo, rate, wf) for f in range(args.frames)]
                rows = list(ex.map(simulate_frame, tasks))
                f_unimp = float(np.mean([r["UnimpairedHW_SameCE"] for r in rows]))
                f_or = float(np.mean([r["Oracle_JointWL"] for r in rows]))
                f_sth = float(np.mean([r["Steel_TrueH"] for r in rows]))
                keys = list(rows[0]["Steel"].keys())
                st_means = {k: float(np.mean([r["Steel"][k] for r in rows])) for k in keys}
                best_k = min(st_means, key=st_means.get)
                best_st = st_means[best_k]
                summary[name][f"SNR_{snr:.1f}dB"] = {
                    "FER_UnimpairedHW_SameCE": f_unimp,
                    "FER_Oracle_JointWL": f_or,
                    "FER_Steel_TrueH": f_sth,
                    "Best_Steel_Key": best_k,
                    "Best_Steel_FER": best_st,
                    "All_Steel_R1": st_means,
                }
                print(
                    f"[{name} | SNR={snr:4.1f}dB] UnimpSameCE={f_unimp:.3f} | "
                    f"OracleWL={f_or:.3f} | SteelTrueH={f_sth:.3f} | BestSteelBlind({best_k})={best_st:.3f}",
                    flush=True,
                )

    out_obj = {"elapsed_sec": time.time() - t0, "n_frames": args.frames, "results": summary}
    with open(args.out, "w") as f:
        json.dump(out_obj, f, indent=2)
    print(f"Saved {args.out} in {out_obj['elapsed_sec']:.1f}s")


if __name__ == "__main__":
    main()
