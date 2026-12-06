#!/usr/bin/env python3
"""Diagnostic Audit p1b: Exhaustive R1 hyperparameter sweep on Kim-Stuber + R3 Steelman for 64-QAM PA + PN Uplink.
Checks whether p1's 0.875-1.000 Steelman floor was due to untuned noise inflation / LLR damping / NOMP path count,
or whether equipped textbook Bussgang + Kim-Stuber + R3 + Tasin'26 genuinely hits a bootstrap cliff below Oracle_MAP.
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
    make_waveform_basis,
    conv_encode_rate,
    bcjr_decode,
    CONST_64QAM,
    rapp_saleh_pa,
    calibrate_bussgang,
    physical_channel_matrix,
    symbols_to_llr,
    llr_to_soft_symbols,
    mmse_pic_detect,
    track_wiener_pn_gn,
)


def estimate_nomp_flex(Y_td, x_pilot_td, Phi_H, data_idx, N, L_cp, wf_type, c1, n_paths=4, ridge=0.05):
    M_R = Y_td.shape[0]
    tau_grid = np.linspace(0.0, 4.5, 28)
    nu_grid = np.linspace(-2.0, 2.0, 25)
    # Build clean pilot-subspace projector P_obs (N_obs, N) orthogonal to data_idx at zero-Doppler/guard!
    Phi = Phi_H.conj().T
    mask_p = np.ones(N, dtype=bool)
    mask_p[data_idx] = False
    p_zone = np.where(mask_p)[0]
    if wf_type == "AFDM":
        p_zone = np.arange(1, 28)  # exact backward-shift guard zone [1..27] free of data!
    elif wf_type == "DFTsOFDM":
        p_zone = np.concatenate([np.arange(4, 15), np.arange(89, 100), np.arange(174, 185)])
    P_obs = Phi[p_zone, :] if wf_type != "DFTsOFDM" else np.eye(N)[p_zone, :]  # (N_obs, N)
    Y_obs = (P_obs @ Y_td.T).T  # (M_R, N_obs)

    N_tot = N + L_cp
    P_vec = np.zeros(N_tot, dtype=complex)
    P_vec[L_cp:] = x_pilot_td
    for m in range(L_cp):
        src = N - L_cp + m
        if wf_type == "AFDM":
            n_neg = m - L_cp
            P_vec[m] = np.exp(-1j * 2 * np.pi * c1 * (N ** 2 + 2 * N * n_neg)) * x_pilot_td[src]
        else:
            P_vec[m] = x_pilot_td[src]
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    F_p = np.fft.fft(P_vec)
    n_idx = np.arange(N)

    def make_atom_obs(tau, nu):
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)[L_cp:]
        return P_obs @ (sh * np.exp(1j * 2 * np.pi * nu * n_idx / N))

    # Precompute 2D atom dictionary in pilot subspace (28 x 25 = 700 atoms of length ~27 -> instant!)
    Dict_2d = np.zeros((len(tau_grid), len(nu_grid), len(p_zone)), dtype=complex)
    Norm2_2d = np.zeros((len(tau_grid), len(nu_grid)), dtype=float)
    for it, tau in enumerate(tau_grid):
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)[L_cp:]
        for iv, nu in enumerate(nu_grid):
            at = P_obs @ (sh * np.exp(1j * 2 * np.pi * nu * n_idx / N))
            Dict_2d[it, iv] = at
            Norm2_2d[it, iv] = np.vdot(at, at).real + 1e-12

    R_res = Y_obs.copy()
    est_taus, est_nus = [], []
    A_atoms = np.zeros((len(p_zone), 0), dtype=complex)
    for _ in range(n_paths):
        # Exact 2D score across M_R antennas
        proj = np.einsum("mo,tvo->mtv", R_res, np.conj(Dict_2d))
        sc_mat = np.sum(np.abs(proj) ** 2, axis=0) / Norm2_2d
        it0, iv0 = np.unravel_index(int(np.argmax(sc_mat)), sc_mat.shape)
        best_sc = float(sc_mat[it0, iv0])
        bt, bv = float(tau_grid[it0]), float(nu_grid[iv0])
        for st, sv in [(0.08, 0.06), (0.025, 0.02)]:
            for dt in (-st, 0.0, st):
                tc = float(np.clip(bt + dt, 0.0, 4.5))
                for dv in (-sv, 0.0, sv):
                    vc = float(np.clip(bv + dv, -2.2, 2.2))
                    at = make_atom_obs(tc, vc)
                    sc = float(np.sum(np.abs(R_res @ np.conj(at)) ** 2) / (np.vdot(at, at).real + 1e-12))
                    if sc > best_sc:
                        best_sc, bt, bv = sc, tc, vc
        at_new = make_atom_obs(bt, bv)
        A_atoms = np.column_stack([A_atoms, at_new])
        G_ls, _, _, _ = np.linalg.lstsq(A_atoms, Y_obs.T, rcond=None)
        R_res = Y_obs - (A_atoms @ G_ls).T
        est_taus.append(bt)
        est_nus.append(bv)

    AHA = A_atoms.conj().T @ A_atoms + ridge * np.eye(A_atoms.shape[1])
    G_final = np.linalg.solve(AHA, A_atoms.conj().T @ Y_obs.T)
    H_list = [
        physical_channel_matrix(N, L_cp, np.array(est_taus), np.array(est_nus), G_final[:, m], wf_type, c1)
        for m in range(M_R)
    ]
    return H_list, np.array(est_taus), np.array(est_nus)


def eval_frame(args_tuple):
    seed, wf_type, ibo_db, sigma_pn_deg, snr_db, rate_mode = args_tuple
    rng = np.random.default_rng(seed)
    N = 256
    L_cp = 16
    M_R = 2
    P_paths = 4
    N_d = 208
    n_bits_frame = 6 * N_d
    n_info = 826 if rate_mode == "2/3" else 618
    n_coded_raw = 1248

    Phi_H, data_idx, s_pilot, c1 = make_waveform_basis(N, wf_type)
    Phi_H_data = Phi_H[:, data_idx]
    x_pilot_td = Phi_H @ s_pilot

    info_bits = rng.integers(0, 2, size=n_info)
    coded_bits = conv_encode_rate(info_bits, rate_mode=rate_mode)
    perm = rng.permutation(n_bits_frame)
    inv_perm = np.argsort(perm)
    b6 = coded_bits[perm].reshape(N_d, 6)
    sym_idx = (b6[:, 0] << 5) | (b6[:, 1] << 4) | (b6[:, 2] << 3) | (b6[:, 3] << 2) | (b6[:, 4] << 1) | b6[:, 5]
    s_data = CONST_64QAM[sym_idx]

    s_full = s_pilot.copy()
    s_full[data_idx] = s_data
    x_td = Phi_H @ s_full

    z_pa = rapp_saleh_pa(x_td, ibo_db)
    alpha_b, sigma_d2 = calibrate_bussgang(ibo_db)

    taus = np.sort(rng.uniform(0.0, 4.0, size=P_paths))
    taus[0] = rng.uniform(0.0, 0.3)
    nus = rng.uniform(-1.6, 1.6, size=P_paths)
    pwr = np.exp(-0.35 * np.arange(P_paths))
    pwr /= np.sum(pwr)

    H_true = []
    for m in range(M_R):
        g_m = np.sqrt(pwr / 2.0) * (rng.standard_normal(P_paths) + 1j * rng.standard_normal(P_paths))
        H_true.append(physical_channel_matrix(N, L_cp, taus, nus, g_m, wf_type, c1))

    sigma_pn_rad = np.deg2rad(sigma_pn_deg)
    if sigma_pn_rad > 0:
        phi_true = np.cumsum(sigma_pn_rad * rng.standard_normal(N))
        phi_true -= phi_true[0]
    else:
        phi_true = np.zeros(N, dtype=float)
    pn_vec = np.exp(1j * phi_true)

    noise_var = 10.0 ** (-snr_db / 10.0)
    Y_rx = np.zeros((M_R, N), dtype=complex)
    for m in range(M_R):
        w_m = np.sqrt(noise_var / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
        Y_rx[m] = pn_vec * (H_true[m] @ z_pa) + w_m

    out = {}

    # 1. Oracle_TrueH_TruePN_MAP (5-iter Kim-Stuber + BCJR, ZERO genie payload)
    Y_derot_true = [Y_rx[m] * np.conj(pn_vec) for m in range(M_R)]
    H_scaled_true = [alpha_b * Hm for Hm in H_true]
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    d_pa_hat = rapp_saleh_pa(x_pilot_td, ibo_db) - alpha_b * x_pilot_td
    for it in range(6):
        Y_sub = [Y_derot_true[m] - H_true[m] @ d_pa_hat - alpha_b * (H_true[m] @ x_pilot_td) for m in range(M_R)]
        eff_nv = noise_var + sigma_d2 * float(np.mean(s_var)) + 0.002
        s_ext, p_var = mmse_pic_detect(Y_sub, H_scaled_true, Phi_H_data, s_mean, s_var, eff_nv)
        llr_int = symbols_to_llr(s_ext, p_var, qam_order=64)
        dec_bits, llr_post_cod = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
        if it == 0:
            out["Oracle_Pass0_FER"] = int(not np.all(dec_bits == info_bits))
        if np.all(dec_bits == info_bits):
            break
        s_mean, s_var = llr_to_soft_symbols(llr_post_cod[perm], qam_order=64)
        x_hat_td = x_pilot_td + Phi_H_data @ s_mean
        d_pa_hat = 0.85 * (rapp_saleh_pa(x_hat_td, ibo_db) - alpha_b * x_hat_td)
    out["Oracle_MAP_FER"] = int(not np.all(dec_bits == info_bits))

    # 2. Check Oracle_TrueH_BlindPN (knows H_true, must estimate Wiener PN + PA distortion!)
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    phi_hat = np.zeros(N, dtype=float)
    d_pa_hat = rapp_saleh_pa(x_pilot_td, ibo_db) - alpha_b * x_pilot_td
    for it in range(6):
        if sigma_pn_rad > 0:
            z_ref = alpha_b * (x_pilot_td + Phi_H_data @ s_mean) + d_pa_hat
            u_ref = [H_true[m] @ z_ref for m in range(M_R)]
            rem_v = noise_var + (abs(alpha_b) ** 2 + sigma_d2) * float(np.mean(s_var)) + 0.01
            phi_hat = track_wiener_pn_gn(Y_rx, u_ref, sigma_pn_rad, rem_v, n_gn=4)
        Y_d = [Y_rx[m] * np.exp(-1j * phi_hat) for m in range(M_R)]
        Y_sub = [Y_d[m] - H_true[m] @ d_pa_hat - H_scaled_true[m] @ x_pilot_td for m in range(M_R)]
        eff_nv = noise_var + sigma_d2 * float(np.mean(s_var)) + 0.008
        s_ext, p_var = mmse_pic_detect(Y_sub, H_scaled_true, Phi_H_data, s_mean, s_var, eff_nv)
        llr_int = 0.8 * symbols_to_llr(s_ext, p_var, qam_order=64)
        dec_bits, llr_post_cod = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
        if np.all(dec_bits == info_bits):
            break
        s_mean, s_var = llr_to_soft_symbols(llr_post_cod[perm], qam_order=64)
        x_hat_td = x_pilot_td + Phi_H_data @ s_mean
        d_pa_hat = 0.85 * (rapp_saleh_pa(x_hat_td, ibo_db) - alpha_b * x_hat_td)
    out["Oracle_TrueH_EstPN_FER"] = int(not np.all(dec_bits == info_bits))

    # 3. Exhaustive R1 sweep on Steelman (NOMP path count x floor_nv x llr_damp x gamma)
    for n_p in (4, 5):
        H_est0, est_taus, est_nus = estimate_nomp_flex(Y_rx, alpha_b * x_pilot_td, Phi_H, data_idx, N, L_cp, wf_type, c1, n_paths=n_p, ridge=0.05)
        nmse0 = float(
            sum(np.linalg.norm(H_est0[m] - H_scaled_true[m]) ** 2 for m in range(M_R))
            / sum(np.linalg.norm(H_scaled_true[m]) ** 2 for m in range(M_R))
        )
        out[f"NMSE_H0_p{n_p}"] = nmse0
        Basis_atoms = [
            physical_channel_matrix(N, L_cp, np.array([est_taus[k]]), np.array([est_nus[k]]), np.array([1.0 + 0j]), wf_type, c1)
            for k in range(len(est_taus))
        ]

        for nv_floor in (0.015, 0.045, 0.10):
            for llr_damp in (0.6, 0.9):
                for gamma in (0.0, 0.85):
                    H_cs = [Hm.copy() for Hm in H_est0]
                    H_cr = [Hm / (alpha_b + 1e-12) for Hm in H_cs]
                    phi_hat = np.zeros(N, dtype=float)
                    s_mean = np.zeros(N_d, dtype=complex)
                    s_var = np.ones(N_d, dtype=float)
                    d_pa_hat = (rapp_saleh_pa(x_pilot_td, ibo_db) - alpha_b * x_pilot_td) if gamma > 0 else np.zeros(N, dtype=complex)

                    for it in range(6):
                        if sigma_pn_rad > 0:
                            z_ref = alpha_b * (x_pilot_td + Phi_H_data @ s_mean) + d_pa_hat
                            u_ref = [H_cr[m] @ z_ref for m in range(M_R)]
                            rem_v = noise_var + nv_floor + (abs(alpha_b) ** 2 + sigma_d2) * float(np.mean(s_var))
                            phi_hat = track_wiener_pn_gn(Y_rx, u_ref, sigma_pn_rad, rem_v, n_gn=3)
                        Y_d = [Y_rx[m] * np.exp(-1j * phi_hat) for m in range(M_R)]

                        if it >= 1:
                            z_soft = alpha_b * (x_pilot_td + Phi_H_data @ s_mean) + d_pa_hat
                            A_semi = np.column_stack([Bk @ z_soft for Bk in Basis_atoms])
                            AHA = A_semi.conj().T @ A_semi + (noise_var + nv_floor + 0.5 * float(np.mean(s_var))) * np.eye(len(Basis_atoms))
                            for m in range(M_R):
                                gm = np.linalg.solve(AHA, A_semi.conj().T @ Y_d[m])
                                H_raw_m = sum(gm[k] * Basis_atoms[k] for k in range(len(Basis_atoms)))
                                H_cr[m] = H_raw_m
                                H_cs[m] = alpha_b * H_raw_m

                        Y_sub = [Y_d[m] - H_cr[m] @ d_pa_hat - H_cs[m] @ x_pilot_td for m in range(M_R)]
                        rem_d = sigma_d2 * (1.0 if gamma == 0.0 else float(np.mean(s_var)))
                        # Crucial: keep residual channel error floor scaled by mean(s_var) + small irreducible floor!
                        eff_nv = noise_var + rem_d + nv_floor * (0.25 + 0.75 * float(np.mean(s_var)))
                        s_ext, p_var = mmse_pic_detect(Y_sub, H_cs, Phi_H_data, s_mean, s_var, eff_nv)
                        llr_int = llr_damp * symbols_to_llr(s_ext, p_var, qam_order=64)
                        dec_bits, llr_post_cod = bcjr_decode(llr_int[inv_perm], n_info, rate_mode=rate_mode)
                        if np.all(dec_bits == info_bits):
                            break
                        s_mean, s_var = llr_to_soft_symbols(llr_post_cod[perm], qam_order=64)
                        if gamma > 0:
                            x_hat_td = x_pilot_td + Phi_H_data @ s_mean
                            d_pa_hat = gamma * (rapp_saleh_pa(x_hat_td, ibo_db) - alpha_b * x_hat_td)

                    key = f"St_p{n_p}_nv{nv_floor:.3f}_d{llr_damp:.1f}_g{gamma:.2f}"
                    out[key] = int(not np.all(dec_bits == info_bits))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n_frames", type=int, default=32)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()

    cases = [
        ("PA64_IBO1.2_R23_AFDM_24dB", "AFDM", 1.2, 0.0, 24.0, "2/3"),
        ("PA64_IBO1.2_R23_OFDM_24dB", "OFDM", 1.2, 0.0, 24.0, "2/3"),
        ("PA64_IBO1.2_R12_AFDM_22dB", "AFDM", 1.2, 0.0, 22.0, "1/2"),
        ("PAPN64_IBO2.0_PN2.2_R23_AFDM_26dB", "AFDM", 2.0, 2.2, 26.0, "2/3"),
        ("PAPN64_IBO2.0_PN2.2_R12_AFDM_24dB", "AFDM", 2.0, 2.2, 24.0, "1/2"),
        ("PAPN64_IBO2.0_PN2.2_R12_OFDM_24dB", "OFDM", 2.0, 2.2, 24.0, "1/2"),
    ]

    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for name, wf, ibo, pn, snr, rm in cases:
            tasks = [(202612060 + 1000 * i + i, wf, ibo, pn, snr, rm) for i in range(args.n_frames)]
            rows = list(ex.map(eval_frame, tasks))
            keys = list(rows[0].keys())
            agg = {k: float(np.mean([r[k] for r in rows])) for k in keys}
            st_keys = [k for k in keys if k.startswith("St_")]
            best_k = min(st_keys, key=lambda k: agg[k])
            print(
                f"[{name}] Oracle_MAP={agg['Oracle_MAP_FER']:.3f} (Pass0={agg['Oracle_Pass0_FER']:.3f}, "
                f"TrueH_EstPN={agg['Oracle_TrueH_EstPN_FER']:.3f}) | "
                f"NMSE_H0(p4)={agg['NMSE_H0_p4']:.4f} | "
                f"BestSteel({best_k})={agg[best_k]:.3f}",
                flush=True,
            )


if __name__ == "__main__":
    main()
