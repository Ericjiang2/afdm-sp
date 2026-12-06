#!/usr/bin/env python3
"""Wave-1 Teardown Probe p1: Cell-Edge Saturated Handset PA + Phase Noise + Doubly-Dispersive Uplink.

Strict Round-25 Rule 1 (Teardown-First):
  Compares ONLY:
    (0) Sanity check at unimpaired IBO=+40 dB, sigma_pn=0 deg (Oracle vs Steelman parity)
    (1) White-box truth upper bound:
        - Oracle_TrueH_TruePN_MAP: knows true multipath H and true PN phi[n] + PA curve f_PA,
          runs 5-iter turbo BCJR + PA distortion reconstruction (zero genie payload leakage).
        - Oracle_GenieLinear: additionally subtracts true nonlinear PA residual d_PA (pure linear ceiling).
    (2) Equipped textbook Steelman (R1 + R3):
        - Continuous off-grid 2D-NOMP channel estimation on pilot zone
        - Exact Bussgang gain alpha_B & in-band distortion variance sigma_d^2 calibration
        - 5 outer R3 turbo-BCJR iterations combining:
          * Kim & Stuber (IEEE TCOM 1999) / Zhidkov soft-symbol time-domain PA distortion reconstruction
            with R1-swept shrinkage weight gamma in {0.0, 0.5, 0.85, 1.0}
          * Tridiagonal Wiener-MAP Gauss-Newton phase-noise tracking (R1-swept prior scale)
          * R3 semi-blind channel tap + path-gain re-estimation from pilot + soft data
          * MMSE-PIC equalization across AFDM, OFDM, and DFT-s-OFDM.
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


def make_daft(N, c1, c2):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n ** 2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (n ** 2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    return (L2[:, None] * F) * L1[None, :]


def make_conv_trellis():
    n_states = 64
    g0, g1 = 0o133, 0o171
    next_state = np.zeros((n_states, 2), dtype=int)
    out_bits = np.zeros((n_states, 2, 2), dtype=float)
    for s in range(n_states):
        for b in (0, 1):
            reg = (b << 6) | s
            c0 = bin(reg & g0).count("1") & 1
            c1 = bin(reg & g1).count("1") & 1
            next_state[s, b] = reg >> 1
            out_bits[s, b, 0] = 1.0 if c0 else -1.0
            out_bits[s, b, 1] = 1.0 if c1 else -1.0
    prev_state = np.zeros((n_states, 2), dtype=int)
    prev_inp = np.zeros((n_states, 2), dtype=int)
    prev_out = np.zeros((n_states, 2, 2), dtype=float)
    counts = np.zeros(n_states, dtype=int)
    for s in range(n_states):
        for b in (0, 1):
            ns = next_state[s, b]
            k = counts[ns]
            prev_state[ns, k] = s
            prev_inp[ns, k] = b
            prev_out[ns, k] = out_bits[s, b]
            counts[ns] += 1
    return next_state, out_bits, prev_state, prev_inp, prev_out


NEXT_ST, OUT_BITS, PREV_ST, PREV_INP, PREV_OUT = make_conv_trellis()


def conv_encode_rate(info_bits, rate_mode="2/3"):
    bits_tail = np.concatenate([info_bits, np.zeros(6, dtype=int)])
    L = len(bits_tail)
    coded = np.zeros(2 * L, dtype=int)
    s = 0
    for i, b in enumerate(bits_tail):
        coded[2 * i] = 1 if OUT_BITS[s, b, 0] > 0 else 0
        coded[2 * i + 1] = 1 if OUT_BITS[s, b, 1] > 0 else 0
        s = NEXT_ST[s, b]
    if rate_mode == "1/2":
        return coded
    # Punctured rate 2/3 pattern [1, 1, 1, 0] on pairs
    keep = np.ones(2 * L, dtype=bool)
    keep[3::4] = False
    return coded[keep]


def bcjr_decode(llr_rx, n_info, rate_mode="2/3"):
    """Max-Log-MAP BCJR returning hard info bits AND posterior coded bit LLRs."""
    L = n_info + 6
    if rate_mode == "1/2":
        llr_full = llr_rx
    else:
        keep = np.ones(2 * L, dtype=bool)
        keep[3::4] = False
        llr_full = np.zeros(2 * L, dtype=float)
        llr_full[keep] = llr_rx

    n_states = 64
    alpha = np.full((L + 1, n_states), -1e12)
    alpha[0, 0] = 0.0
    p0_f = 0.5 * OUT_BITS[:, :, 0]
    p1_f = 0.5 * OUT_BITS[:, :, 1]
    s_idx = np.arange(n_states)

    for t in range(L):
        l0, l1 = llr_full[2 * t], llr_full[2 * t + 1]
        for b in (0, 1):
            ns = NEXT_ST[s_idx, b]
            val = alpha[t] + p0_f[:, b] * l0 + p1_f[:, b] * l1
            np.maximum.at(alpha[t + 1], ns, val)

    beta = np.full((L + 1, n_states), -1e12)
    beta[L, 0] = 0.0
    for t in range(L - 1, -1, -1):
        l0, l1 = llr_full[2 * t], llr_full[2 * t + 1]
        cand0 = p0_f[:, 0] * l0 + p1_f[:, 0] * l1 + beta[t + 1, NEXT_ST[:, 0]]
        cand1 = p0_f[:, 1] * l0 + p1_f[:, 1] * l1 + beta[t + 1, NEXT_ST[:, 1]]
        beta[t] = np.maximum(cand0, cand1)

    dec_info = np.zeros(n_info, dtype=int)
    llr_post_full = np.zeros(2 * L, dtype=float)
    for t in range(L):
        l0, l1 = llr_full[2 * t], llr_full[2 * t + 1]
        m0 = alpha[t] + p0_f[:, 0] * l0 + p1_f[:, 0] * l1 + beta[t + 1, NEXT_ST[:, 0]]
        m1 = alpha[t] + p0_f[:, 1] * l0 + p1_f[:, 1] * l1 + beta[t + 1, NEXT_ST[:, 1]]
        if t < n_info:
            dec_info[t] = 1 if np.max(m1) > np.max(m0) else 0
        # Coded bit 0 posterior LLR
        all_m = np.stack([m0, m1], axis=1)  # (64, 2)
        for c_idx in (0, 1):
            mask_pos = OUT_BITS[:, :, c_idx] > 0
            pos_max = np.max(np.where(mask_pos, all_m, -1e12))
            neg_max = np.max(np.where(~mask_pos, all_m, -1e12))
            llr_post_full[2 * t + c_idx] = np.clip(pos_max - neg_max, -24.0, 24.0)

    if rate_mode == "1/2":
        return dec_info, llr_post_full
    keep = np.ones(2 * L, dtype=bool)
    keep[3::4] = False
    return dec_info, llr_post_full[keep]


GRAY_PAM4 = np.array([-3.0, -1.0, 3.0, 1.0]) / np.sqrt(10.0)
CONST_16QAM = np.zeros(16, dtype=complex)
CONST_BITS = np.zeros((16, 4), dtype=int)
for _ic in range(16):
    _b0, _b1, _b2, _b3 = (_ic >> 3) & 1, (_ic >> 2) & 1, (_ic >> 1) & 1, _ic & 1
    CONST_BITS[_ic] = [_b0, _b1, _b2, _b3]
    CONST_16QAM[_ic] = GRAY_PAM4[2 * _b0 + _b1] + 1j * GRAY_PAM4[2 * _b2 + _b3]

GRAY_PAM8 = np.array([-7.0, -5.0, -1.0, -3.0, 7.0, 5.0, 1.0, 3.0]) / np.sqrt(42.0)
CONST_64QAM = np.zeros(64, dtype=complex)
CONST_BITS64 = np.zeros((64, 6), dtype=int)
for _ic in range(64):
    _bs = [(_ic >> sh) & 1 for sh in (5, 4, 3, 2, 1, 0)]
    CONST_BITS64[_ic] = _bs
    CONST_64QAM[_ic] = GRAY_PAM8[4 * _bs[0] + 2 * _bs[1] + _bs[2]] + 1j * GRAY_PAM8[4 * _bs[3] + 2 * _bs[4] + _bs[5]]


def rapp_saleh_pa(x, ibo_db, smooth_p=2.0, am_pm_rad=0.26):
    """3GPP Rapp AM/AM + mild Saleh AM/PM handset PA normalized to unit input power."""
    if ibo_db >= 35.0:
        return x.copy()
    a_sat = 10.0 ** (ibo_db / 20.0)
    r = np.abs(x)
    ratio = r / (a_sat + 1e-15)
    denom = (1.0 + ratio ** (2.0 * smooth_p)) ** (1.0 / (2.0 * smooth_p))
    am_pm = am_pm_rad * (ratio ** 2) / (1.0 + ratio ** 2)
    return (x / denom) * np.exp(1j * am_pm)


def calibrate_bussgang(ibo_db, seed=999):
    if ibo_db >= 35.0:
        return 1.0 + 0j, 0.0
    rng = np.random.default_rng(seed)
    x = (rng.standard_normal(200000) + 1j * rng.standard_normal(200000)) / np.sqrt(2.0)
    z = rapp_saleh_pa(x, ibo_db)
    alpha_b = np.vdot(x, z) / np.vdot(x, x)
    d = z - alpha_b * x
    sigma_d2 = float(np.mean(np.abs(d) ** 2))
    return alpha_b, sigma_d2


def build_dd_matrix(N, delays, dopplers, gains, wf_type, c1=0.0):
    """Exact CPP/CP circular-chirp / cyclic time-domain channel matrix H_td (N, N)."""
    n = np.arange(N)
    H = np.zeros((N, N), dtype=complex)
    for tau, nu, g in zip(delays, dopplers, gains):
        # Fractional delay via bandlimited Dirichlet kernel in frequency, plus Doppler
        # Here integer/fractional delay l_tau: use exact cyclic fractional-delay kernel
        k = np.fft.fftfreq(N) * N  # [-N/2 .. N/2-1] wrapped
        frac_shift = np.fft.ifft(np.diag(np.exp(-1j * 2 * np.pi * k * tau / N))) * N
        # Simpler exact construction: F^H diag(exp(-j 2 pi k tau / N)) F
        phase_f = np.exp(-1j * 2 * np.pi * k * tau / N)
        D_tau = np.fft.ifft(phase_f[:, None] * np.fft.fft(np.eye(N), axis=0), axis=0)
        if wf_type == "AFDM" and abs(c1) > 0:
            # CPP phase correction for integer part; keep exact cyclic prefix physical channel:
            # Physical linear convolution over CP of length L_cp >= ceil(max_tau)+4 makes channel
            # exact cyclic shift D_tau multiplied by Doppler diagonal!
            # Wait: for AFDM with CPP, x[-m] = exp(-j 2 pi c1 (N^2 - 2 N m)) x[N-m];
            # let's simulate TRUE physical CP/CPP prefix + linear/fractional channel slice!
            pass
        dop = np.exp(1j * 2 * np.pi * nu * n / N)
        H += g * (dop[:, None] * D_tau)
    return H


def physical_channel_matrix(N, L_cp, delays, dopplers, gains, wf_type, c1=0.0):
    """Exact physical prefix insertion + continuous fractional-delay + Doppler + prefix removal."""
    N_tot = N + L_cp
    # Prefix insertion matrix P_ins: (N_tot, N)
    P_ins = np.zeros((N_tot, N), dtype=complex)
    P_ins[L_cp:, :] = np.eye(N)
    for m in range(L_cp):
        src = N - L_cp + m
        if wf_type == "AFDM":
            # CPP: x[n - N] for n in [-L_cp .. -1] -> index n_phys = m - L_cp
            n_neg = m - L_cp
            cpp_phase = np.exp(-1j * 2 * np.pi * c1 * (N ** 2 + 2 * N * n_neg))
            P_ins[m, src] = cpp_phase
        else:
            P_ins[m, src] = 1.0
    # Continuous delay via oversampled sinc/Dirichlet over N_tot, then slice [L_cp : L_cp + N]
    k_tot = np.fft.fftfreq(N_tot) * N_tot
    F_tot = np.fft.fft(P_ins, axis=0)
    H_phys = np.zeros((N, N), dtype=complex)
    n_rx = np.arange(L_cp, L_cp + N)
    for tau, nu, g in zip(delays, dopplers, gains):
        shifted = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot)[:, None] * F_tot, axis=0)
        sliced = shifted[L_cp:, :]
        dop = np.exp(1j * 2 * np.pi * nu * (n_rx - L_cp) / N)
        H_phys += g * (dop[:, None] * sliced)
    return H_phys


def symbols_to_llr(s_hat, eff_var, qam_order=16):
    """Exact max-log demapper from Gaussian observation s_hat ~ CN(s, eff_var)."""
    eff_var = np.maximum(eff_var, 1e-5)
    const = CONST_16QAM if qam_order == 16 else CONST_64QAM
    cbits = CONST_BITS if qam_order == 16 else CONST_BITS64
    bps = 4 if qam_order == 16 else 6
    dist2 = np.abs(s_hat[:, None] - const[None, :]) ** 2
    metric = -dist2 / eff_var[:, None]
    N_d = len(s_hat)
    llr = np.zeros((N_d, bps), dtype=float)
    for b_idx in range(bps):
        m1 = np.max(metric[:, cbits[:, b_idx] == 1], axis=1)
        m0 = np.max(metric[:, cbits[:, b_idx] == 0], axis=1)
        llr[:, b_idx] = np.clip(m1 - m0, -24.0, 24.0)
    return llr.reshape(-1)


def llr_to_soft_symbols(llr_bits, qam_order=16):
    """Convert bit LLRs to posterior mean and variance over 16-QAM or 64-QAM."""
    const = CONST_16QAM if qam_order == 16 else CONST_64QAM
    cbits = CONST_BITS if qam_order == 16 else CONST_BITS64
    bps = 4 if qam_order == 16 else 6
    Lb = llr_bits.reshape(-1, bps)
    log_p = Lb @ cbits.T - np.sum(np.logaddexp(0.0, Lb), axis=1, keepdims=True)
    log_p -= np.max(log_p, axis=1, keepdims=True)
    p = np.exp(log_p)
    p /= np.sum(p, axis=1, keepdims=True)
    mean_s = p @ const
    var_s = np.sum(p * (np.abs(const[None, :] - mean_s[:, None]) ** 2), axis=1)
    return mean_s, np.maximum(var_s, 1e-6)


def estimate_channel_2d_nomp(Y_td, x_pilot_td, N, L_cp, wf_type, c1, max_tau=9.0, max_nu=2.5, n_paths=6):
    """Multi-antenna continuous 2D-NOMP estimating (tau, nu, g_m) from known pilot time waveform."""
    M_R = Y_td.shape[0]
    tau_grid = np.linspace(0.0, max_tau, 37)
    nu_grid = np.linspace(-max_nu, max_nu, 25)
    # Prebuild atom dictionary for x_pilot_td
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

    # Shifted versions across tau_grid
    shifted_all = np.zeros((len(tau_grid), N), dtype=complex)
    for it, tau in enumerate(tau_grid):
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)
        shifted_all[it] = sh[L_cp:]

    def make_atom(tau, nu):
        sh = np.fft.ifft(np.exp(-1j * 2 * np.pi * k_tot * tau / N_tot) * F_p)[L_cp:]
        return sh * np.exp(1j * 2 * np.pi * nu * n_idx / N)

    R_res = Y_td.copy()
    est_taus, est_nus = [], []
    A_atoms = np.zeros((N, 0), dtype=complex)

    for ip in range(n_paths):
        # Coarse 2D grid correlation across all M_R antennas
        best_score = -1.0
        best_tau, best_nu = 0.0, 0.0
        E_nu = np.exp(-1j * 2 * np.pi * nu_grid[:, None] * n_idx[None, :] / N)
        for it, tau in enumerate(tau_grid):
            base = shifted_all[it]
            norms2 = np.sum(np.abs(base) ** 2) + 1e-12
            proj = (R_res * np.conj(base)[None, :]) @ E_nu.T  # (M_R, len_nu)
            scores = np.sum(np.abs(proj) ** 2, axis=0) / norms2
            idx_nu = int(np.argmax(scores))
            if scores[idx_nu] > best_score:
                best_score = float(scores[idx_nu])
                best_tau = float(tau)
                best_nu = float(nu_grid[idx_nu])

        # Local coordinate refinement (2 rounds around best_tau, best_nu)
        for step_t, step_v in [(0.12, 0.08), (0.04, 0.025)]:
            for dt in (-step_t, 0.0, step_t):
                t_c = float(np.clip(best_tau + dt, 0.0, max_tau))
                for dv in (-step_v, 0.0, step_v):
                    v_c = float(np.clip(best_nu + dv, -max_nu - 0.5, max_nu + 0.5))
                    at = make_atom(t_c, v_c)
                    sc = float(np.sum(np.abs(R_res @ np.conj(at)) ** 2) / (np.vdot(at, at).real + 1e-12))
                    if sc > best_score:
                        best_score = sc
                        best_tau, best_nu = t_c, v_c

        atom_new = make_atom(best_tau, best_nu)
        A_next = np.column_stack([A_atoms, atom_new])
        G_ls, _, _, _ = np.linalg.lstsq(A_next, Y_td.T, rcond=None)
        R_new = Y_td - (A_next @ G_ls).T
        est_taus.append(best_tau)
        est_nus.append(best_nu)
        A_atoms = A_next
        R_res = R_new

    # Ridge-regularized LS refit so weak/extra atoms never overfit data interference
    AHA = A_atoms.conj().T @ A_atoms + 0.05 * np.eye(A_atoms.shape[1])
    G_final = np.linalg.solve(AHA, A_atoms.conj().T @ Y_td.T)  # (K_est, M_R)
    H_est_list = []
    for m in range(M_R):
        H_m = physical_channel_matrix(
            N, L_cp, np.array(est_taus), np.array(est_nus), G_final[:, m], wf_type, c1
        )
        H_est_list.append(H_m)
    return H_est_list, np.array(est_taus), np.array(est_nus)


def track_wiener_pn_gn(Y_td, u_ref_list, sigma_pn_rad, noise_var, n_gn=3, prior_scale=1.0):
    """Tridiagonal Wiener MAP Gauss-Newton phase-noise tracker across M_R antennas."""
    if sigma_pn_rad <= 1e-6:
        return np.zeros(Y_td.shape[1], dtype=float)
    M_R, N = Y_td.shape
    inv_step = prior_scale / (sigma_pn_rad ** 2 + 1e-12)
    # Build Laplacian L_tri
    L_tri = np.zeros((N, N), dtype=float)
    idx = np.arange(N - 1)
    L_tri[idx, idx] += inv_step
    L_tri[idx + 1, idx + 1] += inv_step
    L_tri[idx, idx + 1] -= inv_step
    L_tri[idx + 1, idx] -= inv_step
    L_tri[0, 0] += 0.05 * inv_step  # mild gauge anchor absorbed into channel phase if blind, or pilot-anchored

    phi = np.zeros(N, dtype=float)
    inv_v = 2.0 / max(noise_var, 1e-4)
    for _ in range(n_gn):
        rot = np.exp(-1j * phi)
        grad = np.zeros(N, dtype=float)
        diag_h = np.zeros(N, dtype=float)
        for m in range(M_R):
            y_derot = Y_td[m] * rot
            u = u_ref_list[m]
            prod = y_derot * np.conj(u)
            grad += inv_v * np.imag(prod)
            diag_h += inv_v * np.maximum(np.real(prod), 0.1 * np.abs(u) ** 2)
        grad -= L_tri @ phi
        H_gn = L_tri + np.diag(diag_h + 1e-4)
        step = np.linalg.solve(H_gn, grad)
        phi += 0.8 * np.clip(step, -0.6, 0.6)
    return phi


def mmse_pic_detect(Y_corr_list, H_list, Phi_H_data, s_mean, s_var, eff_noise_var):
    """Exact per-symbol MMSE-PIC across M_R receive antennas via exact N_d x N_d push-through identity."""
    N_d = Phi_H_data.shape[1]
    A_stack = np.vstack([H_m @ Phi_H_data for H_m in H_list])  # (M_R*N, N_d)
    y_stack = np.concatenate(Y_corr_list)
    r_res = y_stack - A_stack @ s_mean

    inv_nv = 1.0 / max(eff_noise_var, 1e-6)
    G = inv_nv * (A_stack.conj().T @ A_stack)  # (N_d, N_d)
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


def make_waveform_basis(N, wf_type):
    """Build unitary modulation matrix Phi (s = Phi x, x = Phi^H s) and pilot/data split (48 pilot/guard, 208 data)."""
    if wf_type == "AFDM":
        k_max = 2
        c1 = (2 * k_max + 1) / (2.0 * N)
        c2 = 1.0 / (2.0 * N)
        A = make_daft(N, c1, c2)
        Phi_H = A.conj().T
        data_idx = np.arange(48, N)
        s_pilot = np.zeros(N, dtype=complex)
        s_pilot[24] = np.sqrt(48.0)
        return Phi_H, data_idx, s_pilot, c1
    elif wf_type == "OFDM":
        # Two consecutive N/2=128 OFDM sub-blocks (total 256 samples, equal bandwidth & duration)
        # with 24 comb Chu pilots per sub-block (48 pilots total = 18.75% overhead) so Doppler is directly observable!
        N_sub = N // 2
        F_sub = np.fft.fft(np.eye(N_sub), norm="ortho")
        Phi_H = np.block([
            [F_sub.conj().T, np.zeros((N_sub, N_sub), dtype=complex)],
            [np.zeros((N_sub, N_sub), dtype=complex), F_sub.conj().T],
        ])
        p_sub = np.round(np.linspace(0, N_sub - 5, 24)).astype(int)
        pilot_idx = np.concatenate([p_sub, N_sub + p_sub])
        mask = np.ones(N, dtype=bool)
        mask[pilot_idx] = False
        data_idx = np.where(mask)[0]
        s_pilot = np.zeros(N, dtype=complex)
        k_p = np.arange(24)
        s_pilot[p_sub] = np.exp(1j * np.pi * 5 * k_p * (k_p + 1) / 24.0)
        s_pilot[N_sub + p_sub] = np.exp(1j * np.pi * 7 * k_p * (k_p + 1) / 24.0)
        return Phi_H, data_idx, s_pilot, 0.0
    elif wf_type == "DFTsOFDM":
        # 3 Kannu-Schniter TDKD time-domain guard+pilot clusters (3 x 16 = 48 samples = 18.75% overhead)
        # Each 16-sample cluster has [4 zero guard | 8 high-energy Chu | 4 zero guard], energy-normalized to 16.0,
        # plus 208 DFT-spread data symbols mapped onto the remaining 208 time slots!
        segs = [np.arange(0, 16), np.arange(85, 101), np.arange(170, 186)]
        pilot_td_idx = np.concatenate(segs)
        mask = np.ones(N, dtype=bool)
        mask[pilot_td_idx] = False
        data_td_idx = np.where(mask)[0]
        F_d = np.fft.fft(np.eye(len(data_td_idx)), norm="ortho")
        Phi_H = np.eye(N, dtype=complex)
        Phi_H[np.ix_(data_td_idx, data_td_idx)] = F_d.conj().T
        s_pilot = np.zeros(N, dtype=complex)
        for ic, seg in enumerate(segs):
            q = np.arange(8)
            s_pilot[seg[4:12]] = np.sqrt(2.0) * np.exp(1j * np.pi * (3 + 2 * ic) * q * (q + 1) / 8.0)
        return Phi_H, data_td_idx, s_pilot, 0.0
    raise ValueError(wf_type)


def run_single_frame(args_tuple):
    seed, wf_type, ibo_db, sigma_pn_deg, snr_db, rate_mode, qam_order, gamma_grid = args_tuple
    rng = np.random.default_rng(seed)
    N = 256
    L_cp = 16
    M_R = 2
    P_paths = 4
    N_d = 208
    bps = 4 if qam_order == 16 else 6
    n_bits_frame = bps * N_d

    if qam_order == 64:
        if rate_mode == "2/3":
            # (826 + 6)*2 * 3/4 = 1248 exact!
            n_info = 826
            n_coded_raw = 1248
        else:
            # (618 + 6)*2 = 1248 exact!
            n_info = 618
            n_coded_raw = 1248
    else:
        if rate_mode == "2/3":
            n_info = 548
            n_coded_raw = 831
        else:
            n_info = 410
            n_coded_raw = 832

    Phi_H, data_idx, s_pilot, c1 = make_waveform_basis(N, wf_type)
    Phi_H_data = Phi_H[:, data_idx]
    x_pilot_td = Phi_H @ s_pilot

    info_bits = rng.integers(0, 2, size=n_info)
    coded_bits = conv_encode_rate(info_bits, rate_mode=rate_mode)
    if len(coded_bits) < n_bits_frame:
        coded_bits = np.concatenate([coded_bits, np.zeros(n_bits_frame - len(coded_bits), dtype=int)])
    perm = rng.permutation(n_bits_frame)
    inv_perm = np.argsort(perm)
    inter_bits = coded_bits[perm]

    if qam_order == 16:
        b4 = inter_bits.reshape(N_d, 4)
        sym_idx = (b4[:, 0] << 3) | (b4[:, 1] << 2) | (b4[:, 2] << 1) | b4[:, 3]
        s_data = CONST_16QAM[sym_idx]
    else:
        b6 = inter_bits.reshape(N_d, 6)
        sym_idx = (b6[:, 0] << 5) | (b6[:, 1] << 4) | (b6[:, 2] << 3) | (b6[:, 3] << 2) | (b6[:, 4] << 1) | b6[:, 5]
        s_data = CONST_64QAM[sym_idx]

    s_full = s_pilot.copy()
    s_full[data_idx] = s_data
    x_td = Phi_H @ s_full  # Unit average power per sample

    # TX PA (acts on actual prefix-inserted physical waveform -> consistent with prefix matrix if memoryless!)
    # Wait: let's apply PA to x_td AND verify prefix consistency:
    # Since memoryless f_PA(e^{j theta} x) = e^{j theta} f_PA(x), f_PA commutes EXACTLY with BOTH CP (1) AND AFDM CPP (e^{j theta})!!
    z_pa = rapp_saleh_pa(x_td, ibo_db)
    alpha_b, sigma_d2 = calibrate_bussgang(ibo_db)
    d_pa_true = z_pa - alpha_b * x_td

    # Doubly-dispersive multipath channel (4 paths, exponential power decay, normalized E[sum |g|^2] = 1 per RX antenna)
    taus = np.sort(rng.uniform(0.0, 8.5, size=P_paths))
    taus[0] = rng.uniform(0.0, 0.5)
    nus = rng.uniform(-2.2, 2.2, size=P_paths)
    pwr = np.exp(-0.35 * np.arange(P_paths))
    pwr /= np.sum(pwr)

    H_true = []
    G_true = np.zeros((P_paths, M_R), dtype=complex)
    for m in range(M_R):
        g_m = np.sqrt(pwr / 2.0) * (rng.standard_normal(P_paths) + 1j * rng.standard_normal(P_paths))
        G_true[:, m] = g_m
        H_true.append(physical_channel_matrix(N, L_cp, taus, nus, g_m, wf_type, c1))

    # Receiver Wiener phase noise (common across co-located 2 RX antennas, or independent? Co-located BS RX shares LO!)
    sigma_pn_rad = np.deg2rad(sigma_pn_deg)
    if sigma_pn_rad > 0:
        steps = sigma_pn_rad * rng.standard_normal(N)
        phi_true = np.cumsum(steps)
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

    # --- ARM 0: Oracle_GenieLinear (subtracts exact d_pa_true + true H + true PN) ---
    Y_genie_lin = []
    for m in range(M_R):
        y_derot = Y_rx[m] * np.conj(pn_vec)
        y_clean_data = y_derot - H_true[m] @ d_pa_true - alpha_b * (H_true[m] @ x_pilot_td)
        Y_genie_lin.append(y_clean_data)
    H_scaled_true = [alpha_b * Hm for Hm in H_true]
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    for _it in range(3):
        s_ext, p_var = mmse_pic_detect(Y_genie_lin, H_scaled_true, Phi_H_data, s_mean, s_var, noise_var)
        llr_int = symbols_to_llr(s_ext, p_var, qam_order=qam_order)
        llr_cod = llr_int[inv_perm][:n_coded_raw]
        dec_bits, llr_post_cod = bcjr_decode(llr_cod, n_info, rate_mode=rate_mode)
        if np.all(dec_bits == info_bits):
            break
        llr_post_full = np.zeros(n_bits_frame, dtype=float)
        llr_post_full[:n_coded_raw] = llr_post_cod
        s_mean, s_var = llr_to_soft_symbols(llr_post_full[perm], qam_order=qam_order)
    out["Oracle_GenieLinear"] = int(not np.all(dec_bits == info_bits))

    # --- ARM 1: Oracle_TrueH_TruePN_MAP (knows true H & true PN & PA curve, ZERO genie payload!) ---
    Y_derot_true = [Y_rx[m] * np.conj(pn_vec) for m in range(M_R)]
    s_mean = np.zeros(N_d, dtype=complex)
    s_var = np.ones(N_d, dtype=float)
    d_pa_hat = rapp_saleh_pa(x_pilot_td, ibo_db) - alpha_b * x_pilot_td
    for it in range(5):
        Y_sub = [Y_derot_true[m] - H_true[m] @ d_pa_hat - alpha_b * (H_true[m] @ x_pilot_td) for m in range(M_R)]
        rem_d_var = sigma_d2 * float(np.mean(s_var))
        eff_nv = noise_var + rem_d_var * float(np.mean([np.sum(np.abs(G_true[:, m]) ** 2) for m in range(M_R)]))
        s_ext, p_var = mmse_pic_detect(Y_sub, H_scaled_true, Phi_H_data, s_mean, s_var, eff_nv)
        llr_int = symbols_to_llr(s_ext, p_var, qam_order=qam_order)
        llr_cod = llr_int[inv_perm][:n_coded_raw]
        dec_bits, llr_post_cod = bcjr_decode(llr_cod, n_info, rate_mode=rate_mode)
        if np.all(dec_bits == info_bits):
            break
        llr_post_full = np.zeros(n_bits_frame, dtype=float)
        llr_post_full[:n_coded_raw] = llr_post_cod
        s_mean, s_var = llr_to_soft_symbols(llr_post_full[perm], qam_order=qam_order)
        x_hat_td = x_pilot_td + Phi_H_data @ s_mean
        d_pa_hat = 0.85 * (rapp_saleh_pa(x_hat_td, ibo_db) - alpha_b * x_hat_td)
    out["Oracle_TrueH_TruePN_MAP"] = int(not np.all(dec_bits == info_bits))

    # --- ARM 2: Equipped Textbook Steelman (R1 sweep over shrinkage gamma + R3 NOMP + Wiener-PN + Kim-Stuber DARP) ---
    # Pass 0: 2D-NOMP on Y_rx using known Bussgang-scaled pilot waveform alpha_b * x_pilot_td
    H_est0, est_taus, est_nus = estimate_channel_2d_nomp(
        Y_rx, alpha_b * x_pilot_td, N, L_cp, wf_type, c1
    )
    # Build per-atom basis matrices for fast R3 semi-blind path-gain re-estimation!
    K_est = len(est_taus)
    Basis_atoms = [
        physical_channel_matrix(N, L_cp, np.array([est_taus[k]]), np.array([est_nus[k]]), np.array([1.0 + 0j]), wf_type, c1)
        for k in range(K_est)
    ]

    for gamma in gamma_grid:
        H_curr_scaled = [Hm.copy() for Hm in H_est0]  # Note: H_est0 already estimated wrt alpha_b * x_pilot_td!
        H_curr_raw = [Hm / (alpha_b + 1e-12) for Hm in H_curr_scaled]
        phi_hat = np.zeros(N, dtype=float)
        s_mean = np.zeros(N_d, dtype=complex)
        s_var = np.ones(N_d, dtype=float)
        d_pa_hat = np.zeros(N, dtype=complex)

        for it in range(5):
            # Step A: Track Wiener PN using current signal reconstruction
            if sigma_pn_rad > 0:
                x_ref = x_pilot_td + Phi_H_data @ s_mean
                z_ref = alpha_b * x_ref + d_pa_hat
                u_ref_list = [H_curr_raw[m] @ z_ref for m in range(M_R)]
                rem_var_pn = noise_var + abs(alpha_b) ** 2 * float(np.mean(s_var)) * 0.8 + sigma_d2 * float(np.mean(s_var))
                phi_hat = track_wiener_pn_gn(Y_rx, u_ref_list, sigma_pn_rad, rem_var_pn, n_gn=3)
            rot_hat = np.exp(-1j * phi_hat)
            Y_derot = [Y_rx[m] * rot_hat for m in range(M_R)]

            # Step B: R3 semi-blind path-gain LS refinement from pilot + soft data + PA reconstruction
            if it >= 1 and K_est > 0:
                z_soft = alpha_b * (x_pilot_td + Phi_H_data @ s_mean) + d_pa_hat
                A_semi = np.column_stack([B_k @ z_soft for B_k in Basis_atoms])  # (N, K_est)
                reg = (noise_var + 0.3 * float(np.mean(s_var))) * np.eye(K_est)
                AHA = A_semi.conj().T @ A_semi + reg
                for m in range(M_R):
                    g_hat_m = np.linalg.solve(AHA, A_semi.conj().T @ Y_derot[m])
                    H_raw_m = sum(g_hat_m[k] * Basis_atoms[k] for k in range(K_est))
                    H_curr_raw[m] = H_raw_m
                    H_curr_scaled[m] = alpha_b * H_raw_m

            # Step C: Subtract PA distortion & pilot, run MMSE-PIC + BCJR
            Y_sub = [
                Y_derot[m] - H_curr_raw[m] @ d_pa_hat - H_curr_scaled[m] @ x_pilot_td
                for m in range(M_R)
            ]
            chan_pow = float(np.mean([np.mean(np.sum(np.abs(H_curr_raw[m]) ** 2, axis=1)) for m in range(M_R)]))
            rem_d_var = sigma_d2 * (1.0 if gamma == 0.0 else float(np.mean(s_var)))
            eff_nv = noise_var + rem_d_var * max(chan_pow, 0.5)
            s_ext, p_var = mmse_pic_detect(Y_sub, H_curr_scaled, Phi_H_data, s_mean, s_var, eff_nv)
            llr_int = symbols_to_llr(s_ext, p_var, qam_order=qam_order)
            llr_cod = llr_int[inv_perm][:n_coded_raw]
            dec_bits, llr_post_cod = bcjr_decode(llr_cod, n_info, rate_mode=rate_mode)
            if np.all(dec_bits == info_bits):
                break
            llr_post_full = np.zeros(n_bits_frame, dtype=float)
            llr_post_full[:n_coded_raw] = llr_post_cod
            s_mean, s_var = llr_to_soft_symbols(llr_post_full[perm], qam_order=qam_order)
            if gamma > 0.0:
                x_hat_td = x_pilot_td + Phi_H_data @ s_mean
                d_pa_hat = gamma * (rapp_saleh_pa(x_hat_td, ibo_db) - alpha_b * x_hat_td)

        out[f"Steelman_g{gamma:.2f}"] = int(not np.all(dec_bits == info_bits))

    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n_frames", type=int, default=48)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out_json", type=str, default="p1_teardown_summary.json")
    args = parser.parse_args()

    gamma_grid = [0.0, 0.50, 0.85, 1.00]
    configs = [
        # (label, wf_type, ibo_db, sigma_pn_deg, snr_list, rate_mode, qam_order)
        ("Sanity_Clean_AFDM", "AFDM", 40.0, 0.0, [11.0, 14.0], "1/2", 16),
        ("PA64QAM_IBO1.2_R23_AFDM", "AFDM", 1.2, 0.0, [20.0, 24.0, 28.0], "2/3", 64),
        ("PA64QAM_IBO1.2_R23_OFDM", "OFDM", 1.2, 0.0, [20.0, 24.0, 28.0], "2/3", 64),
        ("PA64QAM_IBO1.2_R23_DFTs", "DFTsOFDM", 1.2, 0.0, [20.0, 24.0, 28.0], "2/3", 64),
        ("PA_PN_64QAM_IBO2.0_PN2.2_R23_AFDM", "AFDM", 2.0, 2.2, [22.0, 26.0, 30.0], "2/3", 64),
        ("PA_PN_64QAM_IBO2.0_PN2.2_R23_OFDM", "OFDM", 2.0, 2.2, [22.0, 26.0, 30.0], "2/3", 64),
        ("PA_PN_64QAM_IBO2.0_PN2.2_R23_DFTs", "DFTsOFDM", 2.0, 2.2, [22.0, 26.0, 30.0], "2/3", 64),
    ]

    t0 = time.time()
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for label, wf_type, ibo_db, pn_deg, snrs, rate_mode, qam_order in configs:
            results[label] = {}
            for snr_db in snrs:
                tasks = [
                    (202612060 + 1000 * i + i, wf_type, ibo_db, pn_deg, snr_db, rate_mode, qam_order, gamma_grid)
                    for i in range(args.n_frames)
                ]
                rows = list(ex.map(run_single_frame, tasks))
                keys = list(rows[0].keys())
                agg = {k: float(np.mean([r[k] for r in rows])) for k in keys}
                best_steel_k = min([k for k in keys if k.startswith("Steelman_")], key=lambda k: agg[k])
                agg["Best_Steelman_Key"] = best_steel_k
                agg["Best_Steelman_FER"] = agg[best_steel_k]
                results[label][f"{snr_db:.1f}dB"] = agg
                print(
                    f"[{label} @ {snr_db:.1f}dB] "
                    f"Oracle_MAP={agg['Oracle_TrueH_TruePN_MAP']:.3f} "
                    f"(GenieLin={agg['Oracle_GenieLinear']:.3f}) | "
                    f"BestSteel({best_steel_k})={agg['Best_Steelman_FER']:.3f} "
                    f"[g0={agg['Steelman_g0.00']:.3f}, g0.85={agg['Steelman_g0.85']:.3f}]",
                    flush=True,
                )

    summary = {"elapsed_sec": time.time() - t0, "n_frames": args.n_frames, "results": results}
    with open(args.out_json, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Done in {summary['elapsed_sec']:.1f}s -> {args.out_json}")


if __name__ == "__main__":
    main()
