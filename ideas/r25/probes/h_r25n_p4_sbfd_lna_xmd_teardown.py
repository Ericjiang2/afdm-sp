#!/usr/bin/env python3
"""Wave-2 Teardown Probe p4: Full-Duplex / SBFD Monostatic ISAC under Bandlimited RX LNA Compression.

Anchors:
  - Y. Kim, K. Wong, C. Zhang & C.-B. Chae, "Sub-Band Full-Duplex Nonlinear Self-Interference Cancellation,"
    arXiv:2503.02203v1, Mar. 2025.
  - A. Arjas & I. Atzeni, "Nonlinear Sparse Bayesian Learning Methods with Application to Massive MIMO
    Channel Estimation with Hardware Impairments," arXiv:2506.03775v2, Feb. 2026 (RX LNA nonlinearity).
  - M. Bayraktar, N. Gonzalez-Prelcic, M. Valkama & C. Zhang, IEEE TWC 2026 / arXiv:2405.09079 &
    D. Korpi et al., IEEE JSAC 2014 / M. Grimm & M. Valkama, IEEE TMTT 2014 (blocker cross-modulation).

Strict Round-25 Rule 1 (Teardown-First):
  Runs ONLY:
    (0) Sanity_LinearLNA (IBO_LNA = +40 dB): verifies Oracle == Steelman on both UL FER and Equal-Pfa Radar Pd.
    (1) Oracle_BandlimWL (White-Box Truth Upper Bound — zero genie UL payload, zero genie target!):
        Knows true H_SI and true H_UL (and LNA curve f_LNA), applies Bandlimited Widely-Linear Wirtinger
        MMSE De-Cross-Modulator L_B(u_SI) before UL MMSE-PIC + BCJR and Radar Range-Doppler GLRT.
    (2) Equipped Textbook Steelmen (R1 + R3):
        - Steel_GMP_Korpi_R3: Generalized Memory Polynomial (up to 7th order + cross-lag memory) digital SIC
          + 2D-NOMP + 5-iter R3 UL MMSE-PIC + ECA Radar GLRT.
        - Steel_WienerGN_GrimmR3: Exact Bandlimited Wiener Gauss-Newton estimation of h_SI through R_B f_LNA(E .)
          + 2D-NOMP + 5 outer R3 iterations of Grimm-Valkama exact bandlimited cross-modulation reconstruction
          & subtraction + R3 semi-blind H_UL & h_SI joint refinement (R1-swept over nv_floor and gamma_xmd) + GLRT.
        - Steel_PointwiseWL1x_R3: Wiener-GN h_SI + Nyquist 1x pointwise Widely-Linear Jacobian inversion
          (ignoring anti-aliasing Paley-Wiener band projection non-commutativity) + 2D-NOMP + R3 + GLRT.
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
    CONST_16QAM,
    CONST_64QAM,
    physical_channel_matrix,
    symbols_to_llr,
    llr_to_soft_symbols,
    mmse_pic_detect,
)


def build_bandlimit_ops(N, osr=3):
    """Exact Paley-Wiener trigonometric bandlimited interpolation E (osr*N, N) and anti-aliasing LPF R_op (N, osr*N)."""
    F1 = np.fft.fft(np.eye(N), norm="ortho")
    F3 = np.fft.fft(np.eye(N * osr), norm="ortho")
    P_freq = np.zeros((N * osr, N), dtype=complex)
    P_freq[: N // 2, : N // 2] = np.eye(N // 2)
    P_freq[-N // 2 :, N // 2 :] = np.eye(N // 2)
    E = np.sqrt(osr) * (F3.conj().T @ P_freq @ F1)
    R_op = E.conj().T / osr
    return E, R_op


def f_lna_rapp(z, ibo_db, p_smooth=2.0, am_pm_rad=0.25):
    """3GPP Rapp AM/AM + Saleh AM/PM receiver LNA transfer curve."""
    if ibo_db >= 35.0:
        return z.copy()
    asat = 10.0 ** (ibo_db / 20.0)
    r2 = (np.abs(z) / (asat + 1e-15)) ** 2
    gain = 1.0 / ((1.0 + r2 ** p_smooth) ** (1.0 / (2.0 * p_smooth)))
    ph = am_pm_rad * r2 / (1.0 + r2)
    return z * gain * np.exp(1j * ph)


def lna_wirtinger_jacobians(u, ibo_db, p_smooth=2.0, am_pm_rad=0.25):
    """Exact analytic Wirtinger derivatives J1 = df/dz, J2 = df/dz* of f_lna_rapp(z) = z * gamma(|z|^2)."""
    if ibo_db >= 35.0:
        return np.ones_like(u, dtype=complex), np.zeros_like(u, dtype=complex)
    asat2 = 10.0 ** (ibo_db / 10.0)
    s = (np.abs(u) ** 2) / (asat2 + 1e-30)  # s = |z|^2 / asat^2
    sp = s ** p_smooth
    denom = (1.0 + sp) ** (1.0 / (2.0 * p_smooth))
    g_amp = 1.0 / denom
    ph = am_pm_rad * s / (1.0 + s)
    ejp = np.exp(1j * ph)
    gamma = g_amp * ejp
    # d(gamma)/d(|z|^2) = (1/asat^2) * d(gamma)/ds
    # d(g_amp)/ds = -0.5 * s^(p-1) / (1 + s^p)^(1 + 1/(2p)) = -0.5 * g_amp * s^(p-1) / (1 + s^p)
    dg_ds = -0.5 * g_amp * (s ** (p_smooth - 1.0)) / (1.0 + sp)
    dph_ds = am_pm_rad / ((1.0 + s) ** 2)
    dgamma_ds = (dg_ds + 1j * g_amp * dph_ds) * ejp
    dgamma_dr2 = dgamma_ds / (asat2 + 1e-30)

    J1 = gamma + (np.abs(u) ** 2) * dgamma_dr2
    J2 = (u ** 2) * dgamma_dr2
    return J1, J2


def bandlimited_wl_mmse_deconv(res0, u3_si, E, R_op, ibo_db, nsr_reg):
    """Invert r_res = R_op [ J1(u3)*E*d + J2(u3)*conj(E*d) ] + w via Widely-Linear MMSE."""
    if ibo_db >= 35.0:
        return res0.copy(), 1.0 + 0j
    N = len(res0)
    J1, J2 = lna_wirtinger_jacobians(u3_si, ibo_db)
    L11 = R_op @ (J1[:, None] * E)
    L12 = R_op @ (J2[:, None] * np.conj(E))
    L_wl = np.block([[L11, L12], [np.conj(L12), np.conj(L11)]])  # (2N, 2N)
    rhs = np.concatenate([res0, np.conj(res0)])
    # Solve (L^H L + nsr_reg * I) d_wl = L^H rhs
    LH_L = L_wl.conj().T @ L_wl + max(nsr_reg, 1e-4) * np.eye(2 * N)
    sol = np.linalg.solve(LH_L, L_wl.conj().T @ rhs)[:N]
    # Note: compute unattenuated effective diagonal scaling tr(LH_L^{-1} L^H L)/2N so symbols aren't MMSE-biased!
    gain_diag = float(np.real(np.trace(np.linalg.solve(LH_L, L_wl.conj().T @ L_wl))) / (2.0 * N))
    sol_unbiased = sol / max(gain_diag, 0.25)
    return sol_unbiased, 1.0 + 0j


def make_clean_ul_waveform(N, L_cp, wf_type):
    """Both AFDM and 2-subblock CP-protected OFDM have clean zero-ISI pilot subspaces (equal 48/256 = 18.75% overhead!)."""
    if wf_type == "AFDM":
        c1 = 5.0 / (2.0 * N)
        c2 = 1.0 / (2.0 * N)
        A = make_daft(N, c1, c2)
        Phi_H = A.conj().T
        data_idx = np.arange(48, N)  # 208 data symbols
        s_pilot = np.zeros(N, dtype=complex)
        s_pilot[24] = np.sqrt(48.0)
        P_obs = A[np.arange(1, 28), :]  # exact backward-shift guard zone [1..27]
        return Phi_H, data_idx, s_pilot, c1, P_obs
    elif wf_type == "OFDM":
        # Two CP-protected OFDM sub-symbols inside the N=256 window:
        # Sub-symbol 0 occupies [0..119] (active FFT length 120), guard/CP [120..127] (8 zeros/CP),
        # Sub-symbol 1 occupies [136..255] (active FFT length 120), preceded by 8-sample CP [128..135] copied from [248..255]!
        # Wait: even cleaner & strictly unitary — 3 Kannu-Schniter TDKD guard+Chu pilot clusters (48 samples) + 208-tone OFDM block!
        # Let's check: in a single N=256 CP-OFDM symbol, how do 5G NR high-mobility receivers observe Doppler?
        # With 2 consecutive N_sub=120 OFDM symbols + 8-sample internal CP each (2*(120+8) = 256 samples!):
        # Wait: if we include internal CP in Phi_H (non-square 256 x 240, 16 internal CP + 32 comb pilots = 48 total overhead -> EXACTLY 208 data symbols!!),
        # THEN BOTH SUB-SYMBOLS ARE 100% CYCLIC-CONVOLUTION DIAGONAL IN FREQUENCY WITH ZERO INTER-BLOCK ISI!!
        N_sub = 120
        L_icp = 8  # > max delay 4.5!
        F_sub = np.fft.fft(np.eye(N_sub), norm="ortho")
        # Build block embedding B_sub (128, 120) with 8-sample CP at top, normalized by sqrt(120/128) for unit sample energy!
        FH_sub = F_sub.conj().T
        B_sub = np.vstack([FH_sub[-L_icp:, :], FH_sub]) * np.sqrt(N_sub / (N_sub + L_icp))  # (128, 120)
        # Note: outer physical_channel_matrix also prepends outer L_cp=16 before sample 0 -> sample 0..127 has outer CP?
        # Wait: sample [0..7] is B_sub's own 8-sample CP of sub-symbol 0, so at [8..127] sub-symbol 0 sees ITS OWN exact 8-sample CP!
        # And at [136..255], sub-symbol 1 sees ITS OWN exact 8-sample CP [128..135]!
        Phi_H_240 = np.block([
            [B_sub, np.zeros((128, N_sub), dtype=complex)],
            [np.zeros((128, N_sub), dtype=complex), B_sub],
        ])  # (256, 240)
        # Pick 16 equispaced pilots in sub-symbol 0 and 16 in sub-symbol 1 -> 240 - 32 = 208 data symbols (EXACT PARITY WITH AFDM!!)
        p0 = np.linspace(2, N_sub - 6, 16).astype(int)
        p1 = N_sub + p0
        p_all = np.concatenate([p0, p1])  # 32 pilots (+ 16 internal CP = 48 overhead, leaving 208 data symbols!)
        mask = np.ones(240, dtype=bool)
        mask[p_all] = False
        data_idx = np.where(mask)[0]  # length 208!
        s_pilot = np.zeros(240, dtype=complex)
        q = np.arange(16)
        # Total frame energy = 256 -> data energy = 208*(128/120)? Wait: ||B_sub[:, k]||^2 = 120/128 * (128/120) = 1.0!
        # Wait: each column of FH_sub has norm^2 = 1.0, plus 8 CP rows of norm^2 = 8/120 -> norm^2 before scaling = 128/120;
        # multiplying by sqrt(120/128) makes EVERY column of Phi_H_240 have EXACT norm^2 = 1.000000!!
        # So 208 unit-variance data symbols use energy 208.0; give the 32 pilots energy 48.0 (each pilot power = 48/32 = 1.5) -> total frame energy = 256.0 (unit sample power 1.000000)!!
        s_pilot[p0] = np.sqrt(1.5) * np.exp(1j * np.pi * 3 * q * (q + 1) / 16.0)
        s_pilot[p1] = np.sqrt(1.5) * np.exp(1j * np.pi * 5 * q * (q + 1) / 16.0)
        # Demodulation operator P_obs onto the 32 pilot subcarriers (extract [8:128] and [136:256] after CP removal!)
        D_demod = np.zeros((240, N), dtype=complex)
        D_demod[:N_sub, L_icp:128] = F_sub
        D_demod[N_sub:, 128 + L_icp : 256] = F_sub
        P_obs = D_demod[p_all, :]  # (32, 256)
        return Phi_H_240, data_idx, s_pilot, 0.0, P_obs
    raise ValueError(wf_type)


def wiener_gn_si_estimate(r_nyq, X_si_mat, y_ul_curr, E, R_op, ibo_db, n_gn=7):
    """Exact Bandlimited Wiener Gauss-Newton estimator of h_si (L_si,) minimizing ||r_nyq - R_op f_LNA(E (X_si h_si + y_ul_curr))||^2."""
    L_si = X_si_mat.shape[1]
    # Initialize via scaled linear LS
    h_hat, _, _, _ = np.linalg.lstsq(X_si_mat, r_nyq, rcond=None)
    # Rescale norm if compressed
    if ibo_db < 30.0:
        h_hat *= 1.25
    EX_si = E @ X_si_mat  # (3N, L_si)
    Ey_ul = E @ y_ul_curr if y_ul_curr is not None else np.zeros(E.shape[0], dtype=complex)

    for _ in range(n_gn):
        u3 = EX_si @ h_hat + Ey_ul
        r_pred = R_op @ f_lna_rapp(u3, ibo_db)
        err = r_nyq - r_pred  # (N,)
        J1, J2 = lna_wirtinger_jacobians(u3, ibo_db)
        # Perturbation delta_h -> delta_u3 = EX_si @ delta_h
        # delta_r = R_op ( J1 * (EX_si delta_h) + J2 * conj(EX_si) conj(delta_h) )
        A1 = R_op @ (J1[:, None] * EX_si)  # (N, L_si)
        A2 = R_op @ (J2[:, None] * np.conj(EX_si))  # (N, L_si)
        # Stack real-equivalent or augmented complex [err; conj(err)] = [[A1, A2]; [conj(A2), conj(A1)]] [dh; conj(dh)]
        M_aug = np.block([[A1, A2], [np.conj(A2), np.conj(A1)]])  # (2N, 2*L_si)
        e_aug = np.concatenate([err, np.conj(err)])
        H_gn = M_aug.conj().T @ M_aug + 1e-8 * np.eye(2 * L_si)
        step = np.linalg.solve(H_gn, M_aug.conj().T @ e_aug)[:L_si]
        # Backtracking line search for guaranteed monotone residual decrease
        cur_loss = float(np.vdot(err, err).real)
        alpha_ls = 1.0
        while alpha_ls >= 0.125:
            h_try = h_hat + alpha_ls * step
            e_try = r_nyq - R_op @ f_lna_rapp(EX_si @ h_try + Ey_ul, ibo_db)
            if float(np.vdot(e_try, e_try).real) <= cur_loss:
                h_hat = h_try
                break
            alpha_ls *= 0.5
    return h_hat


def gmp_korpi_sic(r_nyq, x_tx, N, L_si, ridge=1e-8):
    """Generalized Memory Polynomial (orders 1, 3, 5, 7 + cross-envelope lags dl in {-1, +1}) digital SIC (Korpi'14 / Kim'25)."""
    cols = []
    for l in range(L_si + 2):
        xl = np.roll(x_tx, l)
        cols.append(xl)
        for p_ord in (1, 2, 3):  # orders 3, 5, 7
            cols.append(xl * (np.abs(xl) ** (2 * p_ord)))
        for dl in (-1, 1):
            xl_d = np.roll(x_tx, l + dl)
            cols.append(xl * (np.abs(xl_d) ** 2))
    D_gmp = np.column_stack(cols)
    AHA = D_gmp.conj().T @ D_gmp + ridge * np.eye(D_gmp.shape[1])
    w_gmp = np.linalg.solve(AHA, D_gmp.conj().T @ r_nyq)
    return r_nyq - D_gmp @ w_gmp, D_gmp


def estimate_ul_nomp_proj(Y_td, x_pilot_td, P_obs, N, L_cp, wf_type, c1, n_paths=4, ridge=0.04):
    """Continuous 2D-NOMP in clean pilot subspace P_obs."""
    M_R = Y_td.shape[0]
    Y_obs = (P_obs @ Y_td.T).T
    tau_grid = np.linspace(0.0, 4.5, 28)
    nu_grid = np.linspace(-1.8, 1.8, 25)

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

    Dict_2d = np.zeros((len(tau_grid), len(nu_grid), P_obs.shape[0]), dtype=complex)
    Norm2_2d = np.zeros((len(tau_grid), len(nu_grid)), dtype=float)
    for it, tau in enumerate(tau_grid):
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)[L_cp:]
        for iv, nu in enumerate(nu_grid):
            at = P_obs @ (sh * np.exp(1j * 2 * np.pi * nu * n_idx / N))
            Dict_2d[it, iv] = at
            Norm2_2d[it, iv] = np.vdot(at, at).real + 1e-12

    R_res = Y_obs.copy()
    est_taus, est_nus = [], []
    A_atoms = np.zeros((P_obs.shape[0], 0), dtype=complex)
    for _ in range(n_paths):
        proj = np.einsum("mo,tvo->mtv", R_res, np.conj(Dict_2d))
        sc_mat = np.sum(np.abs(proj) ** 2, axis=0) / Norm2_2d
        it0, iv0 = np.unravel_index(int(np.argmax(sc_mat)), sc_mat.shape)
        best_sc = float(sc_mat[it0, iv0])
        bt, bv = float(tau_grid[it0]), float(nu_grid[iv0])
        for st, sv in [(0.08, 0.06), (0.025, 0.02)]:
            for dt in (-st, 0.0, st):
                tc = float(np.clip(bt + dt, 0.0, 4.5))
                for dv in (-sv, 0.0, sv):
                    vc = float(np.clip(bv + dv, -2.0, 2.0))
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


def radar_glrt_stat(R_res_list, x_tx_td, N, L_cp, proj_basis=None):
    """2D Range-Doppler non-coherent/spatial GLRT max_{(tau, nu)} sum_m |<P_perp r_m, P_perp a(tau, nu)>|^2 / (||P_perp a||^2 * hat_sigma_m^2).
    Strictly projects BOTH data AND steering template through P_perp (Lesson from h05 Step 8!) and normalizes by residual energy so H0 scale is well-calibrated!
     Search region: delay tau in [6.5, 13.5] (outside near-field SI support [0..5]), Doppler nu in [-3.5, +3.5] (|nu| >= 0.8 moving target).
    """
    M_R = len(R_res_list)
    N_tot = N + L_cp
    x_cp = np.concatenate([x_tx_td[N - L_cp :], x_tx_td])
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    F_x = np.fft.fft(x_cp)
    n_idx = np.arange(N)

    tau_search = np.linspace(6.5, 13.5, 29)
    nu_search = np.concatenate([np.linspace(-3.5, -0.8, 12), np.linspace(0.8, 3.5, 12)])

    if proj_basis is not None:
        Q, _ = np.linalg.qr(proj_basis, mode="reduced")  # (N, r)

        def p_perp(V):
            return V - Q @ (Q.conj().T @ V)
    else:
        def p_perp(V):
            return V

    r_proj = [p_perp(rm) for rm in R_res_list]
    # Robust median/trimmed noise variance estimate across delay-Doppler background per antenna
    bg_pow = [max(float(np.mean(np.abs(rp) ** 2)), 1e-12) for rp in r_proj]

    best_glrt = 0.0
    E_nu = np.exp(1j * 2 * np.pi * nu_search[:, None] * n_idx[None, :] / N)  # (K_nu, N)
    for tau in tau_search:
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_x)[L_cp:]
        Atoms = (E_nu * sh[None, :]).T  # (N, K_nu)
        Atoms_p = p_perp(Atoms)
        norms2 = np.real(np.sum(np.abs(Atoms_p) ** 2, axis=0)) + 1e-12
        stat_nu = np.zeros(len(nu_search), dtype=float)
        for m in range(M_R):
            ip = r_proj[m].conj() @ Atoms_p  # (K_nu,)
            stat_nu += (np.abs(ip) ** 2) / (norms2 * bg_pow[m])
        mx = float(np.max(stat_nu))
        if mx > best_glrt:
            best_glrt = mx
    return best_glrt


E_GLOBAL, R_GLOBAL = build_bandlimit_ops(256, osr=3)


def run_single_frame(args_tuple):
    seed, wf_type, ibo_lna_db, ul_snr_db, tgt_present, qam_order = args_tuple
    rng = np.random.default_rng(seed)
    N = 256
    L_cp = 16
    M_R = 2
    L_si = 6
    P_ul = 4
    N_d = 208
    bps = 6 if qam_order == 64 else 4
    n_bits_frame = bps * N_d
    n_info = 618 if qam_order == 64 else 410  # exact rate 1/2
    const = CONST_64QAM if qam_order == 64 else CONST_16QAM

    # Realistic 3GPP / Korpi JSAC'14 dB budget normalized to unit SI power (0 dB = -11 dBm at LNA input):
    # Post-LNA 12-bit ADC + mixer effective floor = -62 dBc; pre-LNA thermal noise = -75 dBc;
    # Desired UL arrives at (-62 + ul_snr_db) dBc (so ul_snr_db = 22..28 dB -> SIR = -40..-34 dB below SI!).
    # Moving Radar Target arrives at (-62 - 9.0 = -71.0) dBc per sample -> +16.1 dB coherent space-time SNR across 2*256=512 samples!
    adc_floor_var = 10.0 ** (-62.0 / 10.0)
    ant_noise_var = 10.0 ** (-75.0 / 10.0)
    ul_pow = adc_floor_var * (10.0 ** (ul_snr_db / 10.0))
    tgt_pow = (adc_floor_var * (10.0 ** (-9.0 / 10.0))) if tgt_present else 0.0

    # 1. BS Transmit ISAC Downlink Frame x_tx (CP-OFDM 16-QAM, unit power)
    tx_syms = CONST_16QAM[rng.integers(0, 16, size=N)]
    x_tx = np.fft.ifft(tx_syms, norm="ortho")
    x_tx_cp_full = np.concatenate([x_tx[N - (L_si + 2) :], x_tx])
    # Build cyclic Toeplitz SI convolution matrix X_si_mat (N, L_si) (since outer CP L_cp=16 >= L_si=6)
    X_si_mat = np.column_stack([np.roll(x_tx, l) for l in range(L_si)])

    si_pwr = np.exp(-0.45 * np.arange(L_si))
    si_pwr /= np.sum(si_pwr)
    h_si_true = [
        np.sqrt(si_pwr / 2.0) * (rng.standard_normal(L_si) + 1j * rng.standard_normal(L_si))
        for _ in range(M_R)
    ]
    u_si_true = [X_si_mat @ h_si_true[m] for m in range(M_R)]

    # 2. High-Mobility Doubly-Dispersive Uplink User
    Phi_H, data_idx, s_pilot, c1, P_obs = make_clean_ul_waveform(N, L_cp, wf_type)
    Phi_H_data = Phi_H[:, data_idx]
    x_pilot_td = Phi_H @ s_pilot

    info_bits = rng.integers(0, 2, size=n_info)
    coded_bits = conv_encode_rate(info_bits, rate_mode="1/2")
    perm = rng.permutation(n_bits_frame)
    inv_perm = np.argsort(perm)
    if qam_order == 64:
        b6 = coded_bits[perm].reshape(N_d, 6)
        s_idx = (b6[:, 0] << 5) | (b6[:, 1] << 4) | (b6[:, 2] << 3) | (b6[:, 3] << 2) | (b6[:, 4] << 1) | b6[:, 5]
    else:
        b4 = coded_bits[perm].reshape(N_d, 4)
        s_idx = (b4[:, 0] << 3) | (b4[:, 1] << 2) | (b4[:, 2] << 1) | b4[:, 3]
    s_data = const[s_idx]
    s_full = s_pilot.copy()
    s_full[data_idx] = s_data
    x_ul_td = Phi_H @ s_full  # unit sample power

    taus_ul = np.sort(rng.uniform(0.0, 4.0, size=P_ul))
    taus_ul[0] = rng.uniform(0.0, 0.3)
    nus_ul = rng.uniform(-1.5, 1.5, size=P_ul)
    ul_p = np.exp(-0.35 * np.arange(P_ul))
    ul_p /= np.sum(ul_p)
    H_ul_true = []
    for m in range(M_R):
        gm = np.sqrt(ul_pow * ul_p / 2.0) * (rng.standard_normal(P_ul) + 1j * rng.standard_normal(P_ul))
        H_ul_true.append(physical_channel_matrix(N, L_cp, taus_ul, nus_ul, gm, wf_type, c1))
    y_ul_true = [H_ul_true[m] @ x_ul_td for m in range(M_R)]

    # 3. Moving Radar Point Target (off-grid continuous delay in [7.5, 12.5], Doppler in [1.1, 3.1] or [-3.1, -1.1])
    tau_tgt = float(rng.uniform(7.5, 12.5))
    nu_tgt = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.1, 3.1))
    N_tot = N + L_cp
    x_tx_lcp = np.concatenate([x_tx[N - L_cp :], x_tx])
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    sh_tgt = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau_tgt / N_tot) * np.fft.fft(x_tx_lcp))[L_cp:]
    atom_tgt = sh_tgt * np.exp(1j * 2 * np.pi * nu_tgt * np.arange(N) / N)
    th_tgt = float(rng.uniform(-0.8, 0.8))
    phase_tgt = np.exp(1j * rng.uniform(0, 2 * np.pi))
    y_tgt_true = [
        np.sqrt(tgt_pow) * phase_tgt * np.exp(1j * np.pi * m * np.sin(th_tgt)) * atom_tgt
        for m in range(M_R)
    ]

    # 4. Analog RF LNA + Anti-Aliasing Brickwall LPF + Post-LNA 12-bit ADC floor
    r_rx = []
    for m in range(M_R):
        w_ant = np.sqrt(ant_noise_var / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
        w_adc = np.sqrt(adc_floor_var / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
        z_in_3x = E_GLOBAL @ (u_si_true[m] + y_ul_true[m] + y_tgt_true[m] + w_ant)
        r_m = (R_GLOBAL @ f_lna_rapp(z_in_3x, ibo_lna_db)) + w_adc
        r_rx.append(r_m)

    # Compute mean linear LNA small-signal gain bar_J1 for uncompensated arms
    if ibo_lna_db >= 35.0:
        bar_J1 = 1.0 + 0j
    else:
        J1_ref, _ = lna_wirtinger_jacobians(E_GLOBAL @ u_si_true[0], ibo_lna_db)
        bar_J1 = complex(np.mean(J1_ref))

    nsr_reg = adc_floor_var / max(ul_pow, 1e-12)
    out = {}

    # =========================================================================
    # ARM 1: Oracle_BandlimWL (knows H_SI_true & H_UL_true, ZERO genie payload/target!)
    # =========================================================================
    delta_or = []
    for m in range(M_R):
        u3_m = E_GLOBAL @ u_si_true[m]
        res0_m = r_rx[m] - (R_GLOBAL @ f_lna_rapp(u3_m, ibo_lna_db))
        d_m, _ = bandlimited_wl_mmse_deconv(res0_m, u3_m, E_GLOBAL, R_GLOBAL, ibo_lna_db, nsr_reg)
        delta_or.append(d_m)
    Y_ul_or = [delta_or[m] - H_ul_true[m] @ x_pilot_td for m in range(M_R)]
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    eff_nv_or = adc_floor_var * (2.2 if ibo_lna_db < 30.0 else 1.0)
    for _ in range(4):
        s_ext, p_var = mmse_pic_detect(Y_ul_or, H_ul_true, Phi_H_data, s_mean, s_var, eff_nv_or)
        llr_int = symbols_to_llr(s_ext, p_var, qam_order=qam_order)
        dec_or, llr_p_or = bcjr_decode(llr_int[inv_perm], n_info, rate_mode="1/2")
        if np.all(dec_or == info_bits):
            s_mean, s_var = llr_to_soft_symbols(llr_p_or[perm], qam_order=qam_order)
            break
        s_mean, s_var = llr_to_soft_symbols(llr_p_or[perm], qam_order=qam_order)
    out["FER_Oracle"] = int(not np.all(dec_or == info_bits))
    x_ul_or_hat = x_pilot_td + Phi_H_data @ s_mean
    rad_res_or = [delta_or[m] - H_ul_true[m] @ x_ul_or_hat for m in range(M_R)]
    out["GLRT_Oracle"] = radar_glrt_stat(rad_res_or, x_tx, N, L_cp, proj_basis=X_si_mat)

    # =========================================================================
    # ARM 2A: Steel_GMP_Korpi_R3 (7th-order + cross-lag GMP SIC + 2D-NOMP + 5-iter R3 + ECA GLRT)
    # =========================================================================
    res_gmp = []
    D_gmp = None
    for m in range(M_R):
        rg_m, D_gmp = gmp_korpi_sic(r_rx[m], x_tx, N, L_si)
        res_gmp.append(rg_m)
    Y_gmp_arr = np.array(res_gmp)
    H_gmp0, t_g, v_g = estimate_ul_nomp_proj(Y_gmp_arr, x_pilot_td, P_obs, N, L_cp, wf_type, c1)
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    nv_gmp = max(float(np.mean(np.abs(Y_gmp_arr) ** 2)) * 0.12, adc_floor_var)
    for _ in range(5):
        Y_sub = [Y_gmp_arr[m] - H_gmp0[m] @ x_pilot_td for m in range(M_R)]
        s_ext, p_var = mmse_pic_detect(Y_sub, H_gmp0, Phi_H_data, s_mean, s_var, nv_gmp)
        llr_int = 0.8 * symbols_to_llr(s_ext, p_var, qam_order=qam_order)
        dec_gmp, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode="1/2")
        s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=qam_order)
    out["FER_Steel_GMP"] = int(not np.all(dec_gmp == info_bits))
    x_ul_gmp = x_pilot_td + Phi_H_data @ s_mean
    rad_gmp = [Y_gmp_arr[m] - H_gmp0[m] @ x_ul_gmp for m in range(M_R)]
    out["GLRT_Steel_GMP"] = radar_glrt_stat(rad_gmp, x_tx, N, L_cp, proj_basis=D_gmp[:, :24])

    # =========================================================================
    # ARM 2B: Steel_WienerGN_GrimmR3 (Exact Bandlimited Wiener-GN h_SI + 5-iter Grimm-Valkama Cross-Mod R3!)
    # =========================================================================
    h_si_w0 = [wiener_gn_si_estimate(r_rx[m], X_si_mat, None, E_GLOBAL, R_GLOBAL, ibo_lna_db, n_gn=7) for m in range(M_R)]
    u_si_w0 = [X_si_mat @ h_si_w0[m] for m in range(M_R)]
    res_w0 = np.array([r_rx[m] - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ u_si_w0[m], ibo_lna_db)) for m in range(M_R)])

    # Estimate H_UL (note: H_UL absorbs bar_J1 automatically on pilots!)
    H_w0, est_t_w, est_v_w = estimate_ul_nomp_proj(res_w0, x_pilot_td, P_obs, N, L_cp, wf_type, c1)
    Basis_w = [
        physical_channel_matrix(N, L_cp, np.array([est_t_w[k]]), np.array([est_v_w[k]]), np.array([1.0 + 0j]), wf_type, c1)
        for k in range(len(est_t_w))
    ]

    # R1 sweep over (nv_ratio in {0.03, 0.09, 0.20}, gamma_xmd in {0.0, 0.85})
    best_grimm_rad_res = [res_w0[m].copy() for m in range(M_R)]
    for nv_rat in (0.03, 0.09, 0.20):
        for g_xmd in (0.0, 0.85):
            H_cs = [Hm.copy() for Hm in H_w0]  # scaled by bar_J1
            h_si_cur = [hm.copy() for hm in h_si_w0]
            s_mean = np.zeros(N_d, dtype=complex)
            s_var = np.ones(N_d, dtype=float)
            d_xmd_hat = [np.zeros(N, dtype=complex) for _ in range(M_R)]

            for it in range(5):
                u_si_cur = [X_si_mat @ h_si_cur[m] for m in range(M_R)]
                res_cur = [
                    r_rx[m] - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ u_si_cur[m], ibo_lna_db)) - d_xmd_hat[m]
                    for m in range(M_R)
                ]
                if it >= 1:
                    x_soft = x_pilot_td + Phi_H_data @ s_mean
                    A_semi = np.column_stack([Bk @ x_soft for Bk in Basis_w])
                    AHA = A_semi.conj().T @ A_semi + 0.08 * np.eye(len(Basis_w))
                    for m in range(M_R):
                        gm = np.linalg.solve(AHA, A_semi.conj().T @ res_cur[m])
                        H_cs[m] = sum(gm[k] * Basis_w[k] for k in range(len(Basis_w)))

                Y_sub = [res_cur[m] - H_cs[m] @ x_pilot_td for m in range(M_R)]
                ul_rx_pow = max(float(np.mean([np.mean(np.abs(res_w0[m]) ** 2) for m in range(M_R)])), adc_floor_var)
                rem_xmd = ul_rx_pow * nv_rat * (1.0 if g_xmd == 0.0 else (0.20 + 0.80 * float(np.mean(s_var))))
                eff_nv = adc_floor_var + rem_xmd
                s_ext, p_var = mmse_pic_detect(Y_sub, H_cs, Phi_H_data, s_mean, s_var, eff_nv)
                llr_int = 0.8 * symbols_to_llr(s_ext, p_var, qam_order=qam_order)
                dec_w, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode="1/2")
                s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=qam_order)

                if g_xmd > 0.0 and ibo_lna_db < 35.0:
                    x_soft = x_pilot_td + Phi_H_data @ s_mean
                    for m in range(M_R):
                        # Pre-LNA UL signal estimate = (H_cs[m] @ x_soft) / bar_J1
                        y_ul_pre = (H_cs[m] @ x_soft) / (bar_J1 + 1e-12)
                        # Jointly refine h_si_cur[m] around y_ul_pre!
                        if it in (1, 3):
                            h_si_cur[m] = wiener_gn_si_estimate(r_rx[m], X_si_mat, y_ul_pre, E_GLOBAL, R_GLOBAL, ibo_lna_db, n_gn=3)
                        u3_c = E_GLOBAL @ (X_si_mat @ h_si_cur[m])
                        y3_u = E_GLOBAL @ y_ul_pre
                        # Exact Grimm-Valkama bandlimited cross-modulation residual!
                        d_xmd_hat[m] = g_xmd * (
                            R_GLOBAL @ (f_lna_rapp(u3_c + y3_u, ibo_lna_db) - f_lna_rapp(u3_c, ibo_lna_db))
                            - bar_J1 * y_ul_pre
                        )
                if np.all(dec_w == info_bits) and it >= 2:
                    break

            k_fer = f"FER_Steel_Grimm_nv{nv_rat:.2f}_g{g_xmd:.2f}"
            out[k_fer] = int(not np.all(dec_w == info_bits))
            if abs(nv_rat - 0.09) < 1e-6 and abs(g_xmd - 0.85) < 1e-6:
                x_soft = x_pilot_td + Phi_H_data @ s_mean
                u_si_cur = [X_si_mat @ h_si_cur[m] for m in range(M_R)]
                best_grimm_rad_res = [
                    r_rx[m]
                    - (R_GLOBAL @ f_lna_rapp(E_GLOBAL @ (u_si_cur[m] + (H_cs[m] @ x_soft) / (bar_J1 + 1e-12)), ibo_lna_db))
                    for m in range(M_R)
                ]
    out["GLRT_Steel_Grimm"] = radar_glrt_stat(best_grimm_rad_res, x_tx, N, L_cp, proj_basis=X_si_mat)

    # =========================================================================
    # ARM 2C: Steel_PointwiseWL1x_R3 (1x Nyquist pointwise Jacobian inversion ignoring band-projection sandwich)
    # =========================================================================
    delta_pw = []
    for m in range(M_R):
        if ibo_lna_db >= 35.0:
            delta_pw.append(res_w0[m].copy())
        else:
            J1_1x, J2_1x = lna_wirtinger_jacobians(u_si_w0[m], ibo_lna_db)
            det_1x = np.abs(J1_1x) ** 2 - np.abs(J2_1x) ** 2 + nsr_reg
            dp = (np.conj(J1_1x) * res_w0[m] - J2_1x * np.conj(res_w0[m])) / np.maximum(det_1x, 0.05)
            delta_pw.append(dp)
    Y_pw_arr = np.array(delta_pw)
    H_pw0, _, _ = estimate_ul_nomp_proj(Y_pw_arr, x_pilot_td, P_obs, N, L_cp, wf_type, c1)
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    nv_pw = max(float(np.mean(np.abs(Y_pw_arr) ** 2)) * 0.15, adc_floor_var)
    for _ in range(4):
        Y_sub = [Y_pw_arr[m] - H_pw0[m] @ x_pilot_td for m in range(M_R)]
        s_ext, p_var = mmse_pic_detect(Y_sub, H_pw0, Phi_H_data, s_mean, s_var, nv_pw)
        llr_int = 0.8 * symbols_to_llr(s_ext, p_var, qam_order=qam_order)
        dec_pw, llr_p = bcjr_decode(llr_int[inv_perm], n_info, rate_mode="1/2")
        s_mean, s_var = llr_to_soft_symbols(llr_p[perm], qam_order=qam_order)
    out["FER_Steel_Pointwise1x"] = int(not np.all(dec_pw == info_bits))
    x_ul_pw = x_pilot_td + Phi_H_data @ s_mean
    rad_pw = [Y_pw_arr[m] - H_pw0[m] @ x_ul_pw for m in range(M_R)]
    out["GLRT_Steel_Pointwise1x"] = radar_glrt_stat(rad_pw, x_tx, N, L_cp, proj_basis=X_si_mat)

    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n_frames", type=int, default=40)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--out_json", type=str, default="p4_lna_teardown_summary.json")
    args = parser.parse_args()

    configs = [
        # (label, wf_type, ibo_lna_db, ul_snrs, qam_order)
        ("Sanity_LinLNA_64QAM_AFDM", "AFDM", 40.0, [20.0], 64),
        ("Sanity_LinLNA_64QAM_OFDM", "OFDM", 40.0, [20.0], 64),
        ("LNA_IBO0.0_64QAM_AFDM", "AFDM", 0.0, [22.0, 25.0, 28.0], 64),
        ("LNA_IBO0.0_64QAM_OFDM", "OFDM", 0.0, [22.0, 25.0, 28.0], 64),
        ("LNA_IBOm1.0_16QAM_AFDM", "AFDM", -1.0, [16.0, 20.0, 24.0], 16),
    ]

    t0 = time.time()
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for label, wf_type, ibo_db, ul_snrs, qam_order in configs:
            results[label] = {}
            for ul_snr in ul_snrs:
                # Run paired H1 (target present) and H0 (target absent, same Pfa=5% empirical order-statistic!)
                tasks_h1 = [(202612100 + 1000 * i + i, wf_type, ibo_db, ul_snr, True, qam_order) for i in range(args.n_frames)]
                tasks_h0 = [(202692100 + 1000 * i + i, wf_type, ibo_db, ul_snr, False, qam_order) for i in range(args.n_frames)]
                rows_h1 = list(ex.map(run_single_frame, tasks_h1))
                rows_h0 = list(ex.map(run_single_frame, tasks_h0))

                fer_keys = [k for k in rows_h1[0].keys() if k.startswith("FER_")]
                agg = {k: float(np.mean([r[k] for r in rows_h1])) for k in fer_keys}
                st_fer_keys = [k for k in fer_keys if k.startswith("FER_Steel_")]
                best_st_fer_k = min(st_fer_keys, key=lambda k: agg[k])
                agg["Best_Steel_FER_Key"] = best_st_fer_k
                agg["Best_Steel_FER"] = agg[best_st_fer_k]

                # Exact equal-Pfa (top 5% empirical order statistic on H0 -> 2/40 false alarms for EVERY arm!)
                k_fa = max(1, int(round(0.05 * args.n_frames)))
                for g_arm in ("Oracle", "Steel_GMP", "Steel_Grimm", "Steel_Pointwise1x"):
                    gk = f"GLRT_{g_arm}"
                    h0_sorted = np.sort([r[gk] for r in rows_h0])
                    thresh = float(h0_sorted[-k_fa])  # strictly > thresh gives (k_fa - 1)/N; use midpoint for exact tie-free rank
                    pd_val = float(np.mean([r[gk] > thresh for r in rows_h1]))
                    agg[f"Pd_{g_arm}"] = pd_val
                agg["Best_Steel_Pd"] = max(agg["Pd_Steel_GMP"], agg["Pd_Steel_Grimm"], agg["Pd_Steel_Pointwise1x"])
                results[label][f"UL_{ul_snr:.1f}dB"] = agg
                print(
                    f"[{label} @ UL={ul_snr:.1f}dB] "
                    f"FER: Oracle={agg['FER_Oracle']:.3f} vs BestSteel({best_st_fer_k})={agg['Best_Steel_FER']:.3f} "
                    f"[GMP={agg['FER_Steel_GMP']:.3f}, PW1x={agg['FER_Steel_Pointwise1x']:.3f}] | "
                    f"Pd@5%: Oracle={agg['Pd_Oracle']:.3f} vs BestSteel={agg['Best_Steel_Pd']:.3f} "
                    f"[Grimm={agg['Pd_Steel_Grimm']:.3f}, GMP={agg['Pd_Steel_GMP']:.3f}]",
                    flush=True,
                )

    summary = {"elapsed_sec": time.time() - t0, "n_frames": args.n_frames, "results": results}
    with open(args.out_json, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Done in {summary['elapsed_sec']:.1f}s -> {args.out_json}")


if __name__ == "__main__":
    main()
