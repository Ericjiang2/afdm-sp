#!/usr/bin/env python3
"""Round 24 runner-h Cycle 2 Probe d2b (Vectorized & Exact Bemani Guard):
MIMO In-Band Full-Duplex Monostatic ISAC with Shared Noisy Local Oscillator:
100% Blind Multi-Lag Banded Innovation Deconvolution, Cross-Link BS-LO De-Rotation,
and Weak Moving Target Detection vs R1+R3 Steelmen (AFDM & OFDM co-run).

Parameters grounded in Keskin et al. (IEEE TSP 2023, Table I, fc=28 GHz),
Henninger et al. (CRAP, 3GPP FR2 mu=3, df=120 kHz), and Syrjala et al. (IEEE TWC 2014).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import time
import numpy as np
from scipy.linalg import solveh_banded
from scipy.signal.windows import dpss


def make_daft(N, c1, c2):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n**2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (n**2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    return (L2[:, None] * F) * L1[None, :]


def ula_steering(M_ant, theta_rad):
    m = np.arange(M_ant)
    return np.exp(1j * np.pi * m * np.sin(theta_rad))


def run_waveform_suite(waveform="AFDM", n_trials=12, seed=20261209):
    t_start = time.time()
    N = 256
    Ncp = 32
    Nsym = N + Ncp
    M = 8
    Ntot = M * Nsym
    M_R = 8
    Ts = 1.0 / 30.72e6  # 3GPP NR FR2 mu=3: 256 * 120 kHz = 30.72 MHz

    lmax_ul = 4
    kmax_ul = 1
    if waveform == "AFDM":
        c1 = (2 * (kmax_ul + 1) + 1) / (2 * N)  # step = 5 per delay tap (5 * 4 = 20)
        c2 = 1.0 / (2 * N * np.pi)
        A_mod = make_daft(N, c1, c2)
        step_l = int(round(2 * N * c1))  # 5
        # Exact Bemani two-sided guard:
        # Pilot at 0 shifts to [-step_l*lmax - 1 .. +1] = [-21 .. +1] (23 obs slots).
        # Data must not be placed in [+1 .. +step_l*lmax + 1] = [+1 .. +21] so shifted data never enters [-21 .. +1]!
        # Total non-data slots = [-21 .. +22] -> 44 slots (data = 212/256 = 82.81%).
        guard_mask = np.zeros(N, dtype=bool)
        for idx_g in range(-step_l * lmax_ul - 1, step_l * lmax_ul + 3):
            guard_mask[idx_g % N] = True
        obs_win = np.array([(idx_o % N) for idx_o in range(-step_l * lmax_ul - 1, 2)], dtype=int)
        data_idx = np.where(~guard_mask)[0]
    else:
        c1 = 0.0
        c2 = 0.0
        A_mod = np.fft.fft(np.eye(N), norm="ortho")
        # Exact same 44 pilot subcarriers -> 212/256 data subcarriers (100% identical net rate!)
        pilot_idx = np.round(np.linspace(0, N - 1, 44)).astype(int)
        pilot_mask = np.zeros(N, dtype=bool)
        pilot_mask[pilot_idx] = True
        data_idx = np.where(~pilot_mask)[0]
        obs_win = pilot_idx

    AH_mod = A_mod.conj().T
    N_data = len(data_idx)
    assert N_data == 212, f"Expected 212 data subcarriers, got {N_data}"

    pts1d = np.array([-3, -1, 1, 3]) / np.sqrt(10.0)
    const = np.array([x + 1j * y for x in pts1d for y in pts1d])
    dpss_mat = dpss(M, NW=1.5, Kmax=3).T  # (M, 3)

    def mod_frame(X_grid):
        out = np.zeros(Ntot, dtype=complex)
        n_cp = np.arange(-Ncp, 0)
        cpp_phase = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp))
        S_mat = AH_mod @ X_grid  # (N, M)
        for m in range(M):
            s = S_mat[:, m]
            out[m * Nsym : m * Nsym + Ncp] = s[N - Ncp :] * cpp_phase
            out[m * Nsym + Ncp : (m + 1) * Nsym] = s
        return out

    n_loc = np.arange(N)

    def build_pilot_basis(x_pilot_vec):
        s_p = AH_mod @ x_pilot_vec
        n_cp_arr = np.arange(-Ncp, 0)
        cpp_p = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp_arr))
        s_ext = np.concatenate([s_p[N - Ncp :] * cpp_p, s_p])
        B_mod = np.zeros((N, lmax_ul + 1), dtype=complex)
        for l_p in range(lmax_ul + 1):
            B_mod[:, l_p] = A_mod @ s_ext[Ncp + n_loc - l_p]
        return B_mod

    rng_p = np.random.default_rng(777)
    X_pilot_tmpl = np.zeros((N, M), dtype=complex)
    if waveform == "AFDM":
        X_pilot_tmpl[0, :] = np.sqrt(N - N_data) * np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=M))
    else:
        X_pilot_tmpl[obs_win, :] = np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=(44, M)))

    B_pilot_per_sym = [build_pilot_basis(X_pilot_tmpl[:, m]) for m in range(M)]
    AD = AH_mod[:, data_idx]  # (256, 212)
    # Prebuild AD_lags[l] = diag(cpp(n, l)) @ AD[(n - l)%N, :] -> (5, 256, 212)
    AD_lags = np.zeros((lmax_ul + 1, N, N_data), dtype=complex)
    for l_p in range(lmax_ul + 1):
        idx_l = (n_loc - l_p) % N
        cpp_l = np.where(n_loc < l_p, np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_loc - l_p))), 1.0)
        AD_lags[l_p] = cpp_l[:, None] * AD[idx_l, :]
    Cross_AD = np.zeros((lmax_ul + 1, lmax_ul + 1, N_data, N_data), dtype=complex)
    for l1 in range(lmax_ul + 1):
        for l2 in range(lmax_ul + 1):
            Cross_AD[l1, l2] = AD_lags[l1].conj().T @ AD_lags[l2]

    L_lead = 32
    L_clut_max = 28
    n_idx = np.arange(L_lead, L_lead + Ntot)
    M_len = L_lead + Ntot
    all_c_lags = np.arange(L_clut_max + 1)

    snr_ul_db = 18.0    # per-antenna UL SNR (+27 dB post-MRC)
    cnr_db = 40.0       # per-antenna clutter-to-noise ratio
    snr_tgt_db = -15.0  # per-antenna weak moving target SNR
    sigma2_w = 1.0
    P_ul = 10 ** (snr_ul_db / 10.0)
    P_clut = 10 ** (cnr_db / 10.0)
    P_tgt = 10 ** (snr_tgt_db / 10.0)

    beam_grid = np.linspace(-0.95, 0.95, 16)
    A_beams = np.array([ula_steering(M_R, th) for th in beam_grid])  # (16, M_R)
    dop_grid = np.concatenate([np.linspace(-3.8, -1.5, 10), np.linspace(1.5, 3.8, 10)])
    D_mat = np.exp(-1j * 2 * np.pi * dop_grid[:, None] * np.arange(Ntot)[None, :] / Ntot)  # (20, Ntot)

    arms = [
        "HalfDuplex_Clean",
        "Oracle_TruePN",
        "LinSIC_IRC_DPSS_R3",
        "SepLO_IRC_R3",
        "Aux1Tap_IRC_R3",
        "Abl_NoULDerot",
        "Prop_MultiLag_R3",
    ]

    print(f"\n================ WAVEFORM: {waveform} (M_R={M_R}, N={N}, M={M}, trials={n_trials}) ================")
    for f3db_bs in [0.0, 25e3, 50e3]:
        rng = np.random.default_rng(seed)
        sig2_bs = 2 * np.pi * f3db_bs * Ts
        sig2_ue = 2 * np.pi * (1.5e3 if f3db_bs > 0 else 0.0) * Ts

        ser_dict = {a: [] for a in arms}
        fer_dict = {a: [] for a in arms}
        sinr_dict = {a: [] for a in arms if a != "HalfDuplex_Clean"}
        h1_stat = {a: [] for a in arms if a != "HalfDuplex_Clean"}
        h0_stat = {a: [] for a in arms if a != "HalfDuplex_Clean"}

        for _ in range(n_trials):
            X_dl = const[rng.integers(0, 16, size=(N, M))]
            x_dl_full = np.concatenate([np.zeros(L_lead, dtype=complex), mod_frame(X_dl)])

            delta_bs = rng.normal(0.0, np.sqrt(sig2_bs), size=M_len) if sig2_bs > 0 else np.zeros(M_len)
            phi_bs = np.cumsum(delta_bs)
            delta_ue = rng.normal(0.0, np.sqrt(sig2_ue), size=M_len) if sig2_ue > 0 else np.zeros(M_len)
            phi_ue = np.cumsum(delta_ue)

            clut_lags = np.array([0, 3, 6, 10, 13, 17, 21, 24, 28])
            Q_c = len(clut_lags)
            p_w = np.array([0.08, 0.20, 0.17, 0.14, 0.12, 0.10, 0.08, 0.06, 0.05])
            p_w /= np.sum(p_w)
            thetas_c = np.linspace(-1.05, 1.05, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)
            Y_clut = np.zeros((M_R, Ntot), dtype=complex)
            for q_i, l_q in enumerate(clut_lags):
                amp_q = np.sqrt(P_clut * p_w[q_i] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal())
                c_vec = amp_q * ula_steering(M_R, thetas_c[q_i])
                pn_diff_q = np.exp(1j * (phi_bs[n_idx - l_q] - phi_bs[n_idx]))
                Y_clut += c_vec[:, None] * (x_dl_full[n_idx - l_q] * pn_diff_q)[None, :]

            l_tgt = int(rng.integers(9, 26))
            nu_tgt_cpi = float(rng.choice([-1, 1]) * rng.uniform(1.8, 3.3))
            theta_tgt = float(rng.uniform(-0.85, 0.85))
            alpha_tgt = np.sqrt(P_tgt) * np.exp(1j * rng.uniform(0, 2 * np.pi))
            a_tgt = ula_steering(M_R, theta_tgt)
            dop_tgt = np.exp(1j * 2 * np.pi * nu_tgt_cpi * np.arange(Ntot) / Ntot)
            Y_tgt = (
                alpha_tgt
                * a_tgt[:, None]
                * (x_dl_full[n_idx - l_tgt] * dop_tgt * np.exp(1j * (phi_bs[n_idx - l_tgt] - phi_bs[n_idx])))[None, :]
            )

            ul_lags = np.array([0, 2, 4])
            ul_dops = rng.uniform(-0.045, 0.045, size=3)
            thetas_ul = rng.uniform(-0.9, 0.9, size=3)
            gains_ul = np.sqrt(P_ul / 6.0) * (rng.standard_normal(3) + 1j * rng.standard_normal(3))

            sym_ul = rng.integers(0, 16, size=(N_data, M))
            X_ul = X_pilot_tmpl.copy()
            X_ul[data_idx, :] = const[sym_ul]
            s_ul_full = np.concatenate([np.zeros(L_lead, dtype=complex), mod_frame(X_ul)])

            Y_ul_clean_bs = np.zeros((M_R, Ntot), dtype=complex)
            for p_i in range(3):
                a_p = gains_ul[p_i] * ula_steering(M_R, thetas_ul[p_i])
                sig_p = (
                    s_ul_full[n_idx - ul_lags[p_i]]
                    * np.exp(1j * phi_ue[n_idx - ul_lags[p_i]])
                    * np.exp(1j * 2 * np.pi * ul_dops[p_i] * np.arange(Ntot) / N)
                )
                Y_ul_clean_bs += a_p[:, None] * sig_p[None, :]
            Y_ul = Y_ul_clean_bs * np.exp(-1j * phi_bs[n_idx])[None, :]

            W_noise = np.sqrt(sigma2_w / 2.0) * (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot)))
            Y_rx_H1 = Y_clut + Y_tgt + Y_ul + W_noise
            Y_rx_H0 = Y_clut + Y_ul + W_noise

            # Prebuild unperturbed clutter matrix for fast LS
            X_dl_lags = np.column_stack([x_dl_full[n_idx - l] for l in all_c_lags])  # (Ntot, 29)
            X_dl_pinv = np.linalg.pinv(X_dl_lags)

            def blind_ul_rx_and_recon(Y_in, phi_bs_est, prev_X_soft=None):
                """100% blind UL pilot (+ R3 soft data) CE + Spatial IRC/MMSE equalization."""
                Y_derot = Y_in * np.exp(1j * phi_bs_est)[None, :]
                H_hat = np.zeros((M, M_R, lmax_ul + 1), dtype=complex)
                pilot_res_list = []

                n_cp_arr = np.arange(-Ncp, 0)
                cpp_p = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp_arr))

                for m in range(M):
                    Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
                    if prev_X_soft is not None:
                        # Full-symbol R3 decision-directed LS channel refinement (given equally to all arms!)
                        s_tot = AH_mod @ prev_X_soft[:, m]
                        s_ext = np.concatenate([s_tot[N - Ncp :] * cpp_p, s_tot])
                        B_td = np.column_stack([s_ext[Ncp + n_loc - l_p] for l_p in range(lmax_ul + 1)])  # (N, 5)
                        gram_b = B_td.conj().T @ B_td + 1e-5 * np.eye(lmax_ul + 1)
                        H_m = (np.linalg.solve(gram_b, B_td.conj().T @ Ym_td.T)).T
                        res_m = Ym_td - H_m @ B_td.T
                        pilot_res_list.append(res_m)
                    else:
                        Ym_mod = Ym_td @ A_mod.T
                        Y_obs = Ym_mod[:, obs_win]
                        B_obs = B_pilot_per_sym[m][obs_win, :]
                        gram_b = B_obs.conj().T @ B_obs + 1e-6 * np.eye(lmax_ul + 1)
                        H_m = (np.linalg.solve(gram_b, B_obs.conj().T @ Y_obs.T)).T
                        res_m = Y_obs - H_m @ B_obs.T
                        pilot_res_list.append(res_m)
                    H_hat[m] = H_m

                R_pil = np.hstack(pilot_res_list)
                dof = max(1, R_pil.shape[1] - (lmax_ul + 1) * M)
                Sigma_raw = (R_pil @ R_pil.conj().T) / dof
                tr_mean = float(np.real(np.trace(Sigma_raw)) / M_R)
                Sigma_hat = 0.80 * Sigma_raw + 0.20 * max(tr_mean, 1e-3) * np.eye(M_R)
                eig_vals, eig_vecs = np.linalg.eigh(Sigma_hat)
                eig_vals = np.maximum(eig_vals, 1e-4)
                W_whiten = (eig_vecs * (1.0 / np.sqrt(eig_vals))[None, :]) @ eig_vecs.conj().T

                tot_sym_err = 0
                X_soft = X_pilot_tmpl.copy()
                Y_ul_recon = np.zeros((M_R, Ntot), dtype=complex)

                for m in range(M):
                    Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
                    H_m = H_hat[m]
                    H_w = W_whiten @ H_m  # (M_R, 5)
                    Ym_pil_mod = H_m @ B_pilot_per_sym[m].T
                    Y_data_w = W_whiten @ (Ym_td - Ym_pil_mod @ np.conj(A_mod))  # (M_R, N)

                    K_mat = H_w.conj().T @ H_w  # (5, 5)
                    Gram_d = np.tensordot(K_mat, Cross_AD, axes=([0, 1], [0, 1])) + np.eye(N_data)
                    z_lags = H_w.conj().T @ Y_data_w  # (5, N)
                    rhs_d = sum(AD_lags[l_p].conj().T @ z_lags[l_p] for l_p in range(lmax_ul + 1))

                    G_inv = np.linalg.inv(Gram_d)
                    x_hat_d = G_inv @ rhs_d
                    post_var = np.real(np.diag(G_inv))
                    gain_d = np.maximum(1.0 - post_var, 1e-3)
                    x_est_unb = x_hat_d / gain_d
                    eff_var = np.maximum(post_var / gain_d, 0.012)

                    dec_idx = np.argmin(np.abs(x_est_unb[:, None] - const[None, :]) ** 2, axis=1)
                    tot_sym_err += int(np.sum(dec_idx != sym_ul[:, m]))

                    d2 = np.abs(x_est_unb[:, None] - const[None, :]) ** 2
                    lw = -d2 / eff_var[:, None]
                    lw -= np.max(lw, axis=1, keepdims=True)
                    pr = np.exp(lw)
                    pr /= np.sum(pr, axis=1, keepdims=True)
                    X_soft[data_idx, m] = pr @ const

                    s_soft_m = AH_mod @ X_soft[:, m]
                    s_soft_ext = np.concatenate([s_soft_m[N - Ncp :] * cpp_p, s_soft_m])
                    Ym_ul_hat = np.zeros((M_R, Nsym), dtype=complex)
                    for l_p in range(lmax_ul + 1):
                        if m == 0:
                            s_prev_tail = np.zeros(l_p, dtype=complex)
                        else:
                            s_prev_tail = prev_sym_end[Nsym - l_p :] if l_p > 0 else np.zeros(0, dtype=complex)
                        seq_l = np.concatenate([s_prev_tail, s_soft_ext[: Nsym - l_p]])
                        Ym_ul_hat += H_m[:, l_p : l_p + 1] * seq_l[None, :]
                    prev_sym_end = s_soft_ext
                    Y_ul_recon[:, m * Nsym : (m + 1) * Nsym] = Ym_ul_hat

                Y_ul_recon *= np.exp(-1j * phi_bs_est)[None, :]
                ser_val = tot_sym_err / (N_data * M)
                fer_val = 1.0 if tot_sym_err > 0 else 0.0
                return ser_val, fer_val, Y_ul_recon, Sigma_hat, X_soft

            def radar_glrt_stat(Y_rad_res, dphi_by_lag_fn, r_dpss=0, compute_sinr=True):
                B_zero = np.column_stack([x_dl_full[n_idx - l] * dphi_by_lag_fn(l) for l in all_c_lags])
                Y_clean = Y_rad_res - (Y_rad_res @ np.conj(B_zero)) @ np.linalg.pinv(B_zero.T @ np.conj(B_zero)) @ B_zero.T

                if r_dpss > 0:
                    U_d = dpss_mat[:, :r_dpss]
                    Yr_3d = Y_clean.reshape(M_R, M, Nsym)
                    proj = np.einsum("rmn,mk->rkn", Yr_3d, U_d.conj())
                    Yr_3d = Yr_3d - np.einsum("rkn,mk->rmn", proj, U_d)
                    Y_clean = Yr_3d.reshape(M_R, Ntot)

                sinr_db = 0.0
                if compute_sinr:
                    tmpl_t = x_dl_full[n_idx - l_tgt] * dphi_by_lag_fn(l_tgt)
                    norm_t2 = float(np.linalg.norm(tmpl_t) ** 2) * M_R
                    sig_vec = a_tgt.conj() @ Y_clean
                    peak_p = float(np.abs(np.vdot(tmpl_t * dop_tgt, sig_vec)) ** 2) / norm_t2
                    bg_p = [
                        float(
                            np.abs(
                                np.vdot(
                                    tmpl_t * np.exp(1j * 2 * np.pi * (nu_tgt_cpi + d_nu) * np.arange(Ntot) / Ntot),
                                    sig_vec,
                                )
                            )
                            ** 2
                        )
                        / norm_t2
                        for d_nu in list(range(-18, -3)) + list(range(4, 19))
                    ]
                    sinr_db = 10.0 * np.log10(peak_p / (np.mean(bg_p) + 1e-15))

                bg_energy = float(np.mean(np.abs(Y_clean) ** 2)) * Ntot * M_R + 1e-12
                Y_beams = A_beams.conj() @ Y_clean  # (16, Ntot)
                T_cands = np.array([np.conj(x_dl_full[n_idx - l_c] * dphi_by_lag_fn(l_c)) for l_c in range(8, 27)])  # (19, Ntot)
                TY_flat = (T_cands[:, None, :] * Y_beams[None, :, :]).reshape(19 * 16, Ntot)
                Z_all = TY_flat @ D_mat.T  # BLAS zgemm: (304, 2304) @ (2304, 20)
                max_glrt = float(np.max(np.abs(Z_all) ** 2)) / bg_energy
                return sinr_db, max_glrt

            def run_arm_on_frame(Y_frame, mode, is_h0=False):
                if mode == "HalfDuplex_Clean":
                    X_s = None
                    for _ in range(2):
                        ser_hd, fer_hd, _, _, X_s = blind_ul_rx_and_recon(Y_ul + W_noise, np.zeros(Ntot), X_s)
                    return ser_hd, fer_hd, 0.0, 0.0

                if mode == "Oracle_TruePN":
                    B_true = np.column_stack([
                        x_dl_full[n_idx - l] * np.exp(1j * (phi_bs[n_idx - l] - phi_bs[n_idx])) for l in all_c_lags
                    ])
                    B_pinv_t = np.linalg.pinv(B_true)
                    Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                    X_s = None
                    for _ in range(4):
                        C_hat = (Y_frame - Y_ul_hat) @ B_pinv_t.T
                        Y_c_hat = C_hat @ B_true.T
                        ser_o, fer_o, Y_ul_hat, _, X_s = blind_ul_rx_and_recon(
                            Y_frame - Y_c_hat, phi_bs[n_idx] - phi_bs[L_lead], X_s
                        )
                    sinr_o, glrt_o = radar_glrt_stat(
                        Y_frame - Y_c_hat - Y_ul_hat,
                        lambda l: np.exp(1j * (phi_bs[n_idx - l] - phi_bs[n_idx])),
                        r_dpss=0,
                        compute_sinr=not is_h0,
                    )
                    return ser_o, fer_o, sinr_o, glrt_o

                if mode == "LinSIC_IRC_DPSS_R3":
                    Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                    X_s = None
                    for _ in range(4):
                        C_hat = (Y_frame - Y_ul_hat) @ X_dl_pinv.T
                        Y_c_hat = C_hat @ X_dl_lags.T
                        ser_l, fer_l, Y_ul_hat, _, X_s = blind_ul_rx_and_recon(Y_frame - Y_c_hat, np.zeros(Ntot), X_s)
                    if is_h0:
                        _, glrt_l = radar_glrt_stat(Y_frame - Y_c_hat - Y_ul_hat, lambda l: 1.0, r_dpss=1, compute_sinr=False)
                        return ser_l, fer_l, 0.0, glrt_l
                    best_sinr, best_glrt = -1e9, 0.0
                    for r_d in [0, 1, 2]:
                        s_d, g_d = radar_glrt_stat(Y_frame - Y_c_hat - Y_ul_hat, lambda l: 1.0, r_dpss=r_d, compute_sinr=True)
                        if r_d == 1:
                            best_glrt = g_d
                        if s_d > best_sinr:
                            best_sinr = s_d
                    return ser_l, fer_l, best_sinr, best_glrt

                if mode == "SepLO_IRC_R3":
                    theta_sep = np.zeros(Ntot)
                    Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                    X_s = None
                    sig2_p = max(sig2_bs, 1e-8)
                    ab_tri = np.zeros((2, Ntot))
                    ab_tri[0, 1:] = -1.0 / sig2_p
                    ab_tri[1, :] = 2.0 / sig2_p
                    ab_tri[1, 0] = 1.0 / sig2_p + 1.0
                    ab_tri[1, -1] = 1.0 / sig2_p
                    C_0 = Y_frame @ X_dl_pinv.T
                    init_v = float(np.mean(np.abs(Y_frame - C_0 @ X_dl_lags.T) ** 2))
                    Sigma_inv = np.eye(M_R) / max(init_v, 1.0)
                    for _ in range(4):
                        Y_obs = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_sep)[None, :]
                        C_hat = Y_obs @ X_dl_pinv.T
                        U_c = C_hat @ X_dl_lags.T
                        if sig2_bs > 0:
                            SU = Sigma_inv @ U_c
                            w_diag = np.real(np.sum(np.conj(U_c) * SU, axis=0))
                            for _ in range(2):
                                Z_cur = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_sep)[None, :]
                                grad = np.imag(np.sum(np.conj(SU) * Z_cur, axis=0))
                                l_th = np.zeros(Ntot)
                                l_th[:-1] += (theta_sep[:-1] - theta_sep[1:]) / sig2_p
                                l_th[1:] += (theta_sep[1:] - theta_sep[:-1]) / sig2_p
                                l_th[0] += theta_sep[0]
                                ab_c = ab_tri.copy()
                                ab_c[1, :] += w_diag
                                theta_sep += 0.8 * solveh_banded(ab_c, grad - l_th, lower=False)
                        Y_c_hat = U_c * np.exp(1j * theta_sep)[None, :]
                        ser_s, fer_s, Y_ul_hat, Sigma_hat, X_s = blind_ul_rx_and_recon(
                            Y_frame - Y_c_hat, -theta_sep, X_s if ser_s < 0.15 else None
                        ) if 'ser_s' in locals() else blind_ul_rx_and_recon(Y_frame - Y_c_hat, -theta_sep, None)
                        Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * np.eye(M_R))
                    sinr_s, glrt_s = radar_glrt_stat(
                        Y_frame - Y_c_hat - Y_ul_hat, lambda l: 1.0, r_dpss=1, compute_sinr=not is_h0
                    )
                    return ser_s, fer_s, sinr_s, glrt_s

                if mode == "Aux1Tap_IRC_R3":
                    C_init = Y_frame @ X_dl_pinv.T
                    tap_powers = np.sum(np.abs(C_init[:, 1:]) ** 2, axis=0)
                    l_dom = int(np.argmax(tap_powers)) + 1
                    delta_1 = np.zeros(M_len)
                    Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                    X_s = None
                    ser_1 = 1.0
                    init_v = float(np.mean(np.abs(Y_frame - C_init @ X_dl_lags.T) ** 2))
                    Sigma_inv = np.eye(M_R) / max(init_v, 1.0)
                    for _ in range(4):
                        phi_1 = np.cumsum(delta_1)
                        B_c1 = np.column_stack([
                            x_dl_full[n_idx - l] * np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])) for l in all_c_lags
                        ])
                        C_hat = (np.linalg.lstsq(B_c1, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                        if sig2_bs > 0:
                            other_lags = [l for l in all_c_lags if l != l_dom]
                            Y_other = C_hat[:, other_lags] @ B_c1[:, other_lags].T
                            U_dom = C_hat[:, l_dom : l_dom + 1] * B_c1[:, l_dom][None, :]
                            Res_dom = (Y_frame - Y_ul_hat - Y_other) - U_dom
                            SU = Sigma_inv @ U_dom
                            w_dom = np.real(np.sum(np.conj(U_dom) * SU, axis=0))
                            g_dom = -np.imag(np.sum(np.conj(SU) * Res_dom, axis=0))
                            ab1 = np.zeros((l_dom, M_len))
                            ab1[-1, :] = 1.0 / sig2_bs
                            rhs1 = -delta_1 / sig2_bs
                            for r1 in range(l_dom):
                                idx_m = n_idx - r1
                                rhs1[idx_m] += g_dom
                                ab1[-1, idx_m] += w_dom
                                for r2 in range(r1 + 1, l_dom):
                                    ab1[l_dom - 1 - (r2 - r1), idx_m] += w_dom
                            delta_1 += 0.7 * solveh_banded(ab1, rhs1, lower=False)
                        phi_1 = np.cumsum(delta_1)
                        B_c1 = np.column_stack([
                            x_dl_full[n_idx - l] * np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])) for l in all_c_lags
                        ])
                        Y_c_hat = C_hat @ B_c1.T
                        ser_1, fer_1, Y_ul_hat, Sigma_hat, X_s = blind_ul_rx_and_recon(
                            Y_frame - Y_c_hat, phi_1[n_idx] - phi_1[L_lead], X_s if ser_1 < 0.15 else None
                        )
                        Sigma_inv = np.linalg.inv(Sigma_hat + 0.1 * np.eye(M_R))
                    sinr_1, glrt_1 = radar_glrt_stat(
                        Y_frame - Y_c_hat - Y_ul_hat,
                        lambda l: np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])),
                        r_dpss=0,
                        compute_sinr=not is_h0,
                    )
                    return ser_1, fer_1, sinr_1, glrt_1

                # Proposed Multi-Lag Banded Innovation Deconvolution (and R4 ablation Abl_NoULDerot)
                derot_ul = (mode == "Prop_MultiLag_R3")
                delta_hat = np.zeros(M_len)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s = None
                ser_p = 1.0
                C_0 = Y_frame @ X_dl_pinv.T
                R_0 = Y_frame - C_0 @ X_dl_lags.T
                init_var = float(np.mean(np.abs(R_0) ** 2))
                Sigma_inv = np.eye(M_R) / max(init_var, 1.0)

                for _ in range(4):
                    phi_h = np.cumsum(delta_hat)
                    B_c = np.column_stack([
                        x_dl_full[n_idx - l] * np.exp(1j * (phi_h[n_idx - l] - phi_h[n_idx])) for l in all_c_lags
                    ])
                    C_hat = (np.linalg.lstsq(B_c, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    if sig2_bs > 0:
                        for _ in range(2):
                            phi_h = np.cumsum(delta_hat)
                            S_lags = np.array([
                                x_dl_full[n_idx - l] * np.exp(1j * (phi_h[n_idx - l] - phi_h[n_idx]))
                                for l in range(L_clut_max + 1)
                            ])  # (29, Ntot)
                            Comp = C_hat.T[:, :, None] * S_lags[:, None, :]  # (29, M_R, Ntot)
                            Y_c_cur = np.sum(Comp, axis=0)
                            Res_c = (Y_frame - Y_ul_hat) - Y_c_cur
                            V = np.cumsum(Comp[1:][::-1], axis=0)[::-1]  # (28, M_R, Ntot)

                            # Fast BLAS matmul: reshape V (28, M_R, Ntot) -> apply Sigma_inv along M_R
                            V_2d = np.transpose(V, (1, 0, 2)).reshape(M_R, L_clut_max * Ntot)
                            SV = np.transpose((Sigma_inv @ V_2d).reshape(M_R, L_clut_max, Ntot), (1, 0, 2))
                            SRes = Sigma_inv @ Res_c
                            grad_r = -np.imag(np.sum(np.conj(V) * SRes[None, :, :], axis=1))  # (28, Ntot)
                            G_mat = np.einsum("rmn,smn->rsn", V.conj(), SV, optimize=True).real  # (28, 28, Ntot)

                            ab = np.zeros((L_clut_max, M_len))
                            ab[-1, :] = 1.0 / sig2_bs
                            rhs = -delta_hat / sig2_bs
                            for r1 in range(L_clut_max):
                                idx_m = n_idx - r1
                                rhs[idx_m] += grad_r[r1]
                                ab[-1, idx_m] += G_mat[r1, r1]
                                for d_off in range(1, L_clut_max - r1):
                                    ab[L_clut_max - 1 - d_off, idx_m] += G_mat[r1 + d_off, r1]
                            delta_hat += 0.85 * solveh_banded(ab, rhs, lower=False)

                    phi_h = np.cumsum(delta_hat)
                    B_c = np.column_stack([
                        x_dl_full[n_idx - l] * np.exp(1j * (phi_h[n_idx - l] - phi_h[n_idx])) for l in all_c_lags
                    ])
                    Y_c_hat = C_hat @ B_c.T
                    ul_phase_corr = (phi_h[n_idx] - phi_h[L_lead]) if derot_ul else np.zeros(Ntot)
                    ser_p, fer_p, Y_ul_hat, Sigma_hat, X_s = blind_ul_rx_and_recon(
                        Y_frame - Y_c_hat, ul_phase_corr, X_s if ser_p < 0.15 else None
                    )
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * np.eye(M_R))

                sinr_p, glrt_p = radar_glrt_stat(
                    Y_frame - Y_c_hat - Y_ul_hat,
                    lambda l: np.exp(1j * (phi_h[n_idx - l] - phi_h[n_idx])),
                    r_dpss=0,
                    compute_sinr=not is_h0,
                )
                return ser_p, fer_p, sinr_p, glrt_p

            for a in arms:
                s_1, f_1, snr_1, g_1 = run_arm_on_frame(Y_rx_H1, a, is_h0=False)
                ser_dict[a].append(s_1)
                fer_dict[a].append(f_1)
                if a != "HalfDuplex_Clean":
                    sinr_dict[a].append(snr_1)
                    h1_stat[a].append(g_1)
                    _, _, _, g_0 = run_arm_on_frame(Y_rx_H0, a, is_h0=True)
                    h0_stat[a].append(g_0)

        print(f"\n--- {waveform} | f3dB_BS = {f3db_bs/1e3:.0f} kHz (UL SNR={snr_ul_db}dB, CNR={cnr_db}dB, Tgt={snr_tgt_db}dB) ---")
        print(
            f"  {'HalfDuplex_Clean':22s} | UL SER = {np.mean(ser_dict['HalfDuplex_Clean']):.5f} "
            f"| Frame Err = {np.mean(fer_dict['HalfDuplex_Clean']):.3f}"
        )
        for a in sinr_dict:
            thr_90 = float(np.percentile(h0_stat[a], 90))
            pd_at_pfa10 = float(np.mean(np.array(h1_stat[a]) > thr_90))
            thr_max = float(np.max(h0_stat[a]))
            pd_zero_fa = float(np.mean(np.array(h1_stat[a]) > thr_max))
            print(
                f"  {a:22s} | UL SER = {np.mean(ser_dict[a]):.5f} | FER = {np.mean(fer_dict[a]):.3f} "
                f"| Tgt SINR = {np.mean(sinr_dict[a]):+6.2f} dB | Pd(Pfa=0.10)={pd_at_pfa10:.2f} Pd(>maxH0)={pd_zero_fa:.2f}"
            )
    print(f"[Elapsed for {waveform}: {time.time() - t_start:.1f}s]")


if __name__ == "__main__":
    run_waveform_suite("AFDM", n_trials=10, seed=20261209)
    run_waveform_suite("OFDM", n_trials=10, seed=20261209)
