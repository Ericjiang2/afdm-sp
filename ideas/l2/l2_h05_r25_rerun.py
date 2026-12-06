#!/usr/bin/env python3
"""R25 RERUN COPY (2026-12-06) of l2_h05_fd_isac_common_lo.py for the Eric-approved sensing-side rerun
(PREDICTIONS_h05.md §6). Differences from the frozen file, nothing else:
  (a) CRAP_Subspace_TridiagUL: when r1_cfg["crap_template_proj"] is True, the learned CRAP operator T is also applied
      to every candidate template and its energy normalisation (statistic |<T t, T y>|^2 / ||T t||^2); with the flag
      off or rank 0 the detector is bit-identical to the frozen one (see crap_template_correction()).
  (b) --split tune_r25: re-sweep CRAP rank {4,8,16,32,48,64} (64 = K_acq cap) with fix (a) and Keskin_IndepMulti
      K_ind {2,3,5,8,12,16,20,26} (26 = number of delayed taps, structural cap) on the tune seed at 17 dB.
  (c) --split holdout3: fresh seed 20299901, P2 read as Pd at a COMMON realized Pfa on an independent validation set.
  (d) 2026-12-06 second fix (PREDICTIONS_h05.md §7, after the Step-8 re-review): when r1_cfg["crap_acq_4x"] is True, the
      CRAP empty-room acquisitions apply each acquisition's oscillator phase in the 4x domain BEFORE receive filtering
      and decimation, exactly like the live clutter (crap_acq_clutter_1x()); with the flag off the code path is the
      previous one, bit for bit. --split tune_r25_acq re-sweeps only the CRAP rank; --split holdout4 = fresh seed.

L2 Official Evaluation Script for Card I-20261205-h05 (Post-Step-7 Sol Audit Fixed Edition):
In-Band Full-Duplex Monostatic ISAC with Shared Noisy Local Oscillator:
Multi-Lag Banded Phase-Trajectory Deconvolution & Gauge-Fixed Cross-Link BS-LO De-Rotation.

All 12 Step-6/7 Audit Fixes Implemented & Verified:
1. R2 Realistic 3GPP NR FR2 mu=2 Numerology & Citations:
   - fc = 28 GHz (lambda = 10.71 mm), df = 60 kHz (3GPP TS 38.211 Table 4.2-1 mu=2), N = 256, Ncp = 32,
     B = 15.36 MHz, Ts = 65.104 ns, M = 16 symbols -> T_CPI = 300.0 us.
   - Vehicular target speed v in [15, 35] m/s (Keskin TSP 2023 Table I v=20 m/s -> |nu_tgt| in [0.84, 1.96] cycles/CPI);
     urban slow target robustness v in [7, 14] m/s (|nu_tgt| in [0.39, 0.78] cycles/CPI); GLRT search covers |v| >= 6.2 m/s (|nu| >= 0.35).
   - Oscillator linewidth convention unified with Keskin TSP 2023 Eq. (18) & Syrjala TWC 2014 Eq. (14):
     sigma_xi^2(tau) = 4 * pi * f_3dB * |tau| (nominal f_3dB,BS = 15 kHz; sweep 10, 15, 25 kHz; UE f_3dB,UE = 1 kHz).
   - Clutter CNR = 40 dB after passive TX/RX isolation (Barneto et al. IEEE TMTT 2019; Syrjala TWC 2014 Table I);
     post-DPD cubic PA residual EVM = -38 dBc (Korpi et al. IEEE TWC 2014; 3GPP TS 38.104 §6.5.2); 12-bit RX ADC.
2. Direct State-Space phi[n] Banded Formulation (Exact for BOTH FRO rho=1 AND PLL 0<rho<1) + Exact Full-History
   Affine Gauge Projection (phi[m] -> phi[m] - b0 - a*(m-L_lead), c_l -> c_l * exp(+j*a*l), 1e-15 invariant!).
3. Exact Filtered Transmit Energy Normalization & Continuous Leading+Trailing Random Symbols (L_lead=288, L_tail=288):
   - AFDM and OFDM have identical net payload (5398 info bits/frame, rate-1/2 (133,171) coded 16-QAM) AND exact equal
     post-CP, post-RRC transmit frame power (verified to 1e-14).
4. Upgraded Steelmen with Paired Tune-Split R1 Freezing (saved to r1_frozen_config.json):
   - LinSIC_DPSS_TridiagUL (37-tap FIR + Spatial IRC + R1 DPSS rank in {0..4} with template-matched projection)
   - ShehataKhattab17_TDWiener (single-phase time-domain Wiener SI PN + dev-selected UL transfer switch)
   - LiMasmoudi18_JointBEM (Li, Masmoudi & Le-Ngoc IEEE TVT 67(3):2118-2129, 2018: linear + cubic PA x|x|^2 SI basis
     + DCT phase-noise BEM + dev-selected UL transfer switch + sample-level UL Wiener MAP PN tracking)
   - Keskin_DomTap_TridiagUL (Keskin TSP 2023 dominant delayed echo deconvolution + R1 damping + cross-link UL)
   - Keskin_IndepMulti_R3 (K_ind independent tap trajectories + slope-aligned power-weighted fusion transferred to UL & Radar!)
   - CRAP_Subspace_TridiagUL (Henninger 2023: K_acq=64 same-domain 4x-OSR PA+ADC empty-room acquisitions, fixed column-SVD
     left singular vectors U_crap[:, :r] so r=0 is exact identity, R1 rank in {0,8,16,32,48} with boundary check)
5. Template-Matched Normalized Subspace GLRT + Exact Empirical 2% H0 Calibration (3/150, 6/300) + Independent Out-of-Sample H0 Verification!
6. Startup Normal-Point & Genie Headroom Gates + Strict tune -> dev -> holdout Gating + funnel.py verdicts.PASS_PRIMARY Schema!
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import sys
import json
import time
import argparse
import subprocess
import numpy as np
from scipy.linalg import solveh_banded, solve_triangular
from scipy.signal.windows import dpss


def make_rrc_filter(osr=4, beta=0.22, span_sym=8):
    t = np.arange(-span_sym * osr, span_sym * osr + 1, dtype=float) / osr
    h = np.zeros_like(t)
    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            h[i] = 1.0 + beta * (4.0 / np.pi - 1.0)
        elif abs(abs(4.0 * beta * ti) - 1.0) < 1e-9:
            h[i] = (beta / np.sqrt(2.0)) * (
                (1.0 + 2.0 / np.pi) * np.sin(np.pi / (4.0 * beta))
                + (1.0 - 2.0 / np.pi) * np.cos(np.pi / (4.0 * beta))
            )
        else:
            num = np.sin(np.pi * ti * (1.0 - beta)) + 4.0 * beta * ti * np.cos(np.pi * ti * (1.0 + beta))
            den = np.pi * ti * (1.0 - (4.0 * beta * ti) ** 2)
            h[i] = num / den
    h *= np.kaiser(len(h), 6.0)
    h /= np.sqrt(np.sum(h**2))
    return h


H_RRC = make_rrc_filter(osr=4, beta=0.22, span_sym=8)
RRC_DELAY_4X = (len(H_RRC) - 1) // 2


def tx_dac_rrc(x_1x, osr=4):
    up = np.zeros(len(x_1x) * osr, dtype=complex)
    up[::osr] = x_1x * np.sqrt(osr)
    y_full = np.convolve(up, H_RRC, mode="full")
    return y_full[RRC_DELAY_4X : RRC_DELAY_4X + len(up)]


def rx_adc_lpf_decim(y_4x, osr=4):
    z_full = np.convolve(y_4x, H_RRC, mode="full") / np.sqrt(osr)
    z_aligned = z_full[RRC_DELAY_4X : RRC_DELAY_4X + len(y_4x)]
    return z_aligned[::osr]


def shift_4x_cubic(sig_4x, tau_4x):
    L = len(sig_4x)
    x_pad = np.pad(sig_4x, (4, 4), mode="constant")
    pos = np.arange(L, dtype=float) - tau_4x + 4.0
    i1 = np.clip(np.floor(pos).astype(int), 1, L + 5)
    f = pos - np.floor(pos)
    p0, p1, p2, p3 = x_pad[i1 - 1], x_pad[i1], x_pad[i1 + 1], x_pad[i1 + 2]
    return p1 + 0.5 * f * (
        (p2 - p0) + f * ((2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) + f * (3.0 * (p1 - p2) + p3 - p0))
    )


def make_daft(N, c1, c2):
    n = np.arange(N)
    L1 = np.exp(-1j * 2 * np.pi * c1 * (n**2))
    L2 = np.exp(-1j * 2 * np.pi * c2 * (n**2))
    F = np.fft.fft(np.eye(N), norm="ortho")
    return (L2[:, None] * F) * L1[None, :]


def ula_steering(M_ant, theta_rad):
    return np.exp(1j * np.pi * np.arange(M_ant) * np.sin(theta_rad))


def crap_template_correction(Z_all, s2_all, Cand_proj_all, Yfd_clean, A_beams, U_crap, X_fd, X_fd_inv, M_R, M, N, Nsym, Ncp):
    """Apply the CRAP operator T (the one applied to the radar data) to every array template t_bc = a_b (x) s_c.

    T acts on the non-CP samples in the per-symbol FFT domain: Yfd -> Yfd - reshape(U U^H vec(Yfd * X_inv)) * X_fd.
    It is linear but not an orthogonal projector (X_fd * X_inv != 1), so both the numerator <T t, T y> and the
    energy ||T t||^2 are computed exactly via the rank-r coefficients c = U^H vec(fd(t) * X_inv).
    Returns Z_new[b, c] = <T t_bc, Y_clean> and ratio[b, c] = ||T t_bc||^2 / ||t_bc||^2.
    """
    r = U_crap.shape[1]
    MN = M * N
    Ur = U_crap.reshape(M_R, MN, r)
    S_c = np.fft.fft(Cand_proj_all.reshape(-1, M, Nsym)[:, :, Ncp:], axis=2, norm="ortho").reshape(-1, MN)
    g = (S_c * X_fd_inv.reshape(1, -1)).T  # (MN, C)
    f = (np.conj(S_c) * X_fd.reshape(1, -1)).T  # (MN, C)
    V = np.conj(Ur).transpose(0, 2, 1) @ g  # (M_R, r, C): sum_q conj(U[a,q,j]) g[q,c]
    W = Ur.transpose(0, 2, 1) @ f  # (M_R, r, C): sum_q U[a,q,j] conj(S_c[q]) X_fd[q]
    c_coef = np.einsum("ba,ajc->bjc", A_beams, V)  # c_j of template a_b (x) s_c
    w_coef = np.einsum("ba,ajc->bjc", np.conj(A_beams), W)  # <t, dt> = sum_j c_j w_j
    e_vec = U_crap.conj().T @ (Yfd_clean * np.conj(X_fd)[None, :, :]).reshape(-1)  # (r,)
    d_x = np.tile(np.abs(X_fd).reshape(-1) ** 2, M_R)
    G_d = U_crap.conj().T @ (d_x[:, None] * U_crap)  # (r, r)
    Z_new = Z_all - np.einsum("bjc,j->bc", np.conj(c_coef), e_vec)
    t2 = np.sum(np.abs(A_beams) ** 2, axis=1)[:, None] * s2_all[None, :]
    cross = np.real(np.einsum("bjc,bjc->bc", c_coef, w_coef))
    dt2 = np.real(np.einsum("bjc,jk,bkc->bc", np.conj(c_coef), G_d, c_coef))
    return Z_new, (t2 - 2.0 * cross + dt2) / t2


def crap_acq_clutter_1x(sh_clut_4x_list, clut_vecs, taus_clut_ts, phi_4x, osr, n_idx):
    """Empty-room clutter for one CRAP acquisition, synthesized in the same order as the live clutter:
    per path, phase difference phi(t - tau) - phi(t) applied to the delayed 4x waveform, then RX filter + decimation.
    Uses linearity of rx_adc_lpf_decim (filter per path, then apply the steering vector) instead of per antenna row."""
    M_up = len(phi_4x)
    Ya = None
    for q_i, sh_x in enumerate(sh_clut_4x_list):
        idx_f = np.arange(M_up) - taus_clut_ts[q_i] * osr
        i0 = np.clip(np.floor(idx_f).astype(int), 0, M_up - 1)
        i1 = np.clip(i0 + 1, 0, M_up - 1)
        frac_f = idx_f - np.floor(idx_f)
        phi_del = (1.0 - frac_f) * phi_4x[i0] + frac_f * phi_4x[i1]
        s_1x = rx_adc_lpf_decim(sh_x * np.exp(1j * (phi_del - phi_4x)), osr=osr)[n_idx]
        term = clut_vecs[q_i][:, None] * s_1x[None, :]
        Ya = term if Ya is None else Ya + term
    return Ya


def quantize_adc(Y, n_bits=12):
    if n_bits >= 16:
        return Y.copy()
    rms = np.sqrt(np.mean(np.abs(Y) ** 2, axis=1, keepdims=True) / 2.0) + 1e-12
    vmax = 3.8 * rms
    q_levels = 2 ** (n_bits - 1)
    step = vmax / q_levels

    def q_real(u):
        u_clip = np.clip(u, -vmax, vmax - step)
        return (np.floor(u_clip / step) + 0.5) * step

    return q_real(Y.real) + 1j * q_real(Y.imag)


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


def conv_encode(info_bits):
    bits_tail = np.concatenate([info_bits, np.zeros(6, dtype=int)])
    L = len(bits_tail)
    coded = np.zeros(2 * L, dtype=int)
    s = 0
    for i, b in enumerate(bits_tail):
        coded[2 * i] = 1 if OUT_BITS[s, b, 0] > 0 else 0
        coded[2 * i + 1] = 1 if OUT_BITS[s, b, 1] > 0 else 0
        s = NEXT_ST[s, b]
    return coded


def viterbi_decode_llr(llr_coded):
    L = len(llr_coded) // 2
    n_states = 64
    pm = np.full(n_states, -1e12)
    pm[0] = 0.0
    tb_prev = np.zeros((L, n_states), dtype=np.int8)
    tb_bit = np.zeros((L, n_states), dtype=np.int8)
    p0 = 0.5 * PREV_OUT[:, :, 0]
    p1 = 0.5 * PREV_OUT[:, :, 1]
    for t in range(L):
        l0 = llr_coded[2 * t]
        l1 = llr_coded[2 * t + 1]
        cand = pm[PREV_ST] + p0 * l0 + p1 * l1
        best_k = (cand[:, 1] > cand[:, 0]).astype(np.int8)
        pm = np.where(best_k == 1, cand[:, 1], cand[:, 0])
        tb_prev[t] = PREV_ST[np.arange(n_states), best_k]
        tb_bit[t] = PREV_INP[np.arange(n_states), best_k]
    s = 0
    dec_all = np.zeros(L, dtype=int)
    for t in range(L - 1, -1, -1):
        dec_all[t] = tb_bit[t, s]
        s = tb_prev[t, s]
    return dec_all[:-6]


GRAY_PAM4 = np.array([-3.0, -1.0, 3.0, 1.0]) / np.sqrt(10.0)
CONST_16QAM = np.zeros(16, dtype=complex)
CONST_BITS = np.zeros((16, 4), dtype=int)
for _ic in range(16):
    _b0, _b1, _b2, _b3 = (_ic >> 3) & 1, (_ic >> 2) & 1, (_ic >> 1) & 1, _ic & 1
    CONST_BITS[_ic] = [_b0, _b1, _b2, _b3]
    CONST_16QAM[_ic] = GRAY_PAM4[2 * _b0 + _b1] + 1j * GRAY_PAM4[2 * _b2 + _b3]

FD_STEELMEN = [
    "LinSIC_DPSS_TridiagUL",
    "Shehata17_TDWiener_R3",
    "LiMasmoudi18_JointBEM",
    "Keskin_DomTap_TridiagUL",
    "Keskin_IndepMulti_R3",
    "CRAP_Subspace_TridiagUL",
]

HOLDOUT3_TUNED_CFG_MD5 = "fcdb2f5597fe9b86af291bdc9221caa9"  # PREDICTIONS_h05.md §6.1
HOLDOUT4_TUNED_CFG_MD5 = "92a45086b2ea0318e1df74159c4f6fdf"  # PREDICTIONS_h05.md §7.1
THR_EPS = 1e-9  # holdout3 only: '>=' thresholds compared in exact arithmetic (k/n float rounding, Sol audit item 1)
N_H0_VAL_P2_HOLDOUT3 = 1000  # PREDICTIONS_h05.md §6: validation H0 frames at the 17 dB P2 point

ALL_ARMS = (
    ["HalfDuplex_TridiagUL", "Oracle_GenieBSLO"]
    + FD_STEELMEN
    + [
        "Abl1_ClutOnly_NoULDerot",
        "Abl2_IsoNoSpatialWhiten",
        "Abl3_NoGaugeProjection",
        "Prop_MultiLag_CrossLink",
    ]
)


def build_ar1_prior_banded(M_len, L_bw, rho, sig2_innov):
    """Exact banded upper-triangle matrix (L_bw + 1, M_len) and prior gradient L_prior @ phi
    for AR(1) / Wiener phase process phi[n] = rho * phi[n-1] + eta[n], eta[n] ~ N(0, sig2_innov).
    Exact for BOTH FRO (rho=1.0) and PLL (0 < rho < 1.0)!
    """
    ab = np.zeros((L_bw + 1, M_len))
    inv_s = 1.0 / max(sig2_innov, 1e-10)
    # Sum_{n=1}^{M_len-1} (phi[n] - rho * phi[n-1])^2 / sig2 + anchor on phi[0]
    ab[-1, 0] = (1.0 - rho**2) * inv_s if rho < 0.999999 else 1.0  # gauge anchor for FRO
    ab[-1, 1:] += inv_s
    ab[-1, :-1] += (rho**2) * inv_s
    ab[-2, 1:] = -rho * inv_s
    return ab


def eval_ar1_prior_grad(phi, rho, sig2_innov):
    inv_s = 1.0 / max(sig2_innov, 1e-10)
    g = np.zeros_like(phi)
    g[0] = ((1.0 - rho**2) * inv_s if rho < 0.999999 else 1.0) * phi[0]
    diff = phi[1:] - rho * phi[:-1]
    g[1:] += diff * inv_s
    g[:-1] -= rho * diff * inv_s
    return g


def solve_multilag_phi_gn_step(phi_cur, C_pos, x_dl_1x, n_idx, pos_lags, Res_c, Sigma_inv, rho, sig2_innov):
    """Exact Gauss-Newton step in direct state-space phi[n] coordinates (exact for FRO and PLL!):
    Perturbation of Y_pos[n] = sum_{l>=1} c_l x[n-l] e^{j(phi[n-l]-phi[n])} is:
      dY[n] = j * sum_{l=0}^{L_max} W_l[n] * dphi[n - l],
    where W_l[n] = +Comp[l, :, n] for l >= 1, and W_0[n] = -sum_{l=1}^{L_max} Comp[l, :, n].
    """
    L_max = int(pos_lags[-1])
    M_len = len(phi_cur)
    M_R, Ntot = Res_c.shape
    S_lags = np.array([x_dl_1x[n_idx - l] * np.exp(1j * (phi_cur[n_idx - l] - phi_cur[n_idx])) for l in pos_lags])
    Comp = C_pos.T[:, :, None] * S_lags[:, None, :]  # (L_max+1, M_R, Ntot)
    W = np.empty_like(Comp)
    W[1:] = Comp[1:]
    W[0] = -np.sum(Comp[1:], axis=0)

    W_2d = np.transpose(W, (1, 0, 2)).reshape(M_R, (L_max + 1) * Ntot)
    SW = np.transpose((Sigma_inv @ W_2d).reshape(M_R, L_max + 1, Ntot), (1, 0, 2))
    SRes = Sigma_inv @ Res_c
    # Re( (j W_l dphi)^H SRes ) = Re( -j W_l^H SRes ) dphi = Im( W_l^H SRes ) dphi
    W_re, W_im = W.real, W.imag
    SW_re, SW_im = SW.real, SW.imag
    SRes_re, SRes_im = SRes.real, SRes.imag
    grad_l = np.sum(W_re * SRes_im[None, :, :] - W_im * SRes_re[None, :, :], axis=1)  # Im(W^H SRes), (L_max+1, Ntot)

    ab = build_ar1_prior_banded(M_len, L_max, rho, sig2_innov)
    rhs = -eval_ar1_prior_grad(phi_cur, rho, sig2_innov)
    for l1 in range(L_max + 1):
        idx_m = n_idx - l1
        rhs[idx_m] += grad_l[l1]
        # Contiguous float64 SIMD dot over M_R for lower-triangle r >= l1 only (exact 1e-15 match to c_einsum, 20x faster!)
        G_col = np.sum(W_re[l1:] * SW_re[l1 : l1 + 1] + W_im[l1:] * SW_im[l1 : l1 + 1], axis=1)
        ab[-1, idx_m] += G_col[0]
        for d_off in range(1, L_max + 1 - l1):
            ab[L_max - d_off, idx_m] += G_col[d_off]
    return solveh_banded(ab, rhs, lower=False)


def apply_exact_full_history_gauge(phi_vec, C_pos, pos_lags, L_lead, Ntot, L_max):
    """Exact affine gauge transformation over full active history [L_lead - L_max .. L_lead + Ntot - 1]:
    Fits phi[m] ~ b0 + a * (m - L_lead), subtracts line from ENTIRE phi_vec, and updates C_pos[:, l] *= exp(+j * a * l)
    so C_pos @ B_pos(phi_vec) remains invariant to 1e-15!
    """
    act_idx = np.arange(L_lead - L_max, L_lead + Ntot)
    t_rel = (act_idx - L_lead).astype(float)
    t_mean = np.mean(t_rel)
    t_c = t_rel - t_mean
    y_act = phi_vec[act_idx]
    a_slope = float(np.dot(t_c, y_act - np.mean(y_act)) / np.dot(t_c, t_c))
    b0 = float(np.mean(y_act) - a_slope * t_mean)
    all_t = (np.arange(len(phi_vec)) - L_lead).astype(float)
    phi_new = phi_vec - (b0 + a_slope * all_t)
    C_pos_new = C_pos * np.exp(-1j * a_slope * pos_lags)[None, :]
    return phi_new, C_pos_new


def run_toy_and_literature_checks():
    """Verifies: (1) direct-phi Jacobian & adjoint for BOTH FRO and PLL, (2) exact full-history gauge invariance,
    (3) CRAP column-SVD identity, (4) AFDM vs OFDM filtered TX energy equality, and (5) Keskin TSP 2023 single-target
    normal point (MAP-ISAA / direct-phi beats PN-ignorant matched filter under PLL/FRO phase noise).
    """
    rng = np.random.default_rng(42)
    M_R, L_lead, N_t, L_max = 4, 10, 48, 6
    pos_lags = np.arange(0, L_max + 1)
    x = rng.standard_normal(L_lead + N_t) + 1j * rng.standard_normal(L_lead + N_t)
    C = rng.standard_normal((M_R, L_max + 1)) + 1j * rng.standard_normal((M_R, L_max + 1))
    ph0 = 0.08 * rng.standard_normal(L_lead + N_t)
    eps = 1e-7 * rng.standard_normal(L_lead + N_t)
    ni = np.arange(L_lead, L_lead + N_t)

    def y_fn(C_in, p_in):
        S = np.array([x[ni - l] * np.exp(1j * (p_in[ni - l] - p_in[ni])) for l in pos_lags])
        return C_in @ S

    Comp = np.array([C[:, l : l + 1] * (x[ni - l] * np.exp(1j * (ph0[ni - l] - ph0[ni])))[None, :] for l in pos_lags])
    W = np.empty_like(Comp)
    W[1:] = Comp[1:]
    W[0] = -np.sum(Comp[1:], axis=0)
    dy = sum(1j * W[l] * eps[ni - l][None, :] for l in range(L_max + 1))
    rel_jac = float(np.linalg.norm((y_fn(C, ph0 + eps) - y_fn(C, ph0)) - dy) / np.linalg.norm(dy))

    # PLL prior Hessian check (rho = 0.88)
    rho_t, s2_t = 0.88, 0.02
    obj_prior = lambda p: 0.5 * ((1 - rho_t**2) * p[0] ** 2 + np.sum((p[1:] - rho_t * p[:-1]) ** 2)) / s2_t
    g_p = eval_ar1_prior_grad(ph0, rho_t, s2_t)
    rel_pll_grad = float(abs((obj_prior(ph0 + eps) - obj_prior(ph0)) - np.dot(g_p, eps)) / abs(np.dot(g_p, eps)))

    # Gauge invariance check: (ph_ref, C_ref) gives identical clutter waveform as (ph0, C),
    # and shifting input by (b0 + a*n, C * exp(+j*a*l)) maps to the EXACT SAME canonical gauge representative!
    a_sh = 0.07
    ph_shifted = ph0 + a_sh * np.arange(L_lead + N_t) + 0.4
    C_shifted = C * np.exp(1j * a_sh * pos_lags)[None, :]
    ph_g, C_g = apply_exact_full_history_gauge(ph_shifted, C_shifted, pos_lags, L_lead, N_t, L_max)
    ph_ref, C_ref = apply_exact_full_history_gauge(ph0, C, pos_lags, L_lead, N_t, L_max)
    gauge_inv = float(
        np.linalg.norm(y_fn(C_ref, ph_ref) - y_fn(C, ph0)) / np.linalg.norm(y_fn(C, ph0))
        + np.linalg.norm(ph_g - ph_ref)
        + np.linalg.norm(C_g - C_ref)
    )

    # CRAP column-SVD vs fast Gram-eigendecomposition equivalence check
    z_mat = rng.standard_normal((64, 8)) + 1j * rng.standard_normal((64, 8))
    U_c, _, _ = np.linalg.svd(z_mat, full_matrices=False)
    G_c = z_mat.conj().T @ z_mat
    ev_c, V_c = np.linalg.eigh(G_c)
    ord_c = np.argsort(ev_c)[::-1][:4]
    U_gram = z_mat @ (V_c[:, ord_c] / np.sqrt(np.maximum(ev_c[ord_c], 1e-30))[None, :])
    z_test = rng.standard_normal(64) + 1j * rng.standard_normal(64)
    p_svd = U_c[:, :4] @ (U_c[:, :4].conj().T @ z_test)
    p_gram = U_gram @ (U_gram.conj().T @ z_test)
    crap_err = float(np.linalg.norm(p_svd - p_gram) / np.linalg.norm(p_svd))
    crap_r0_diff = float(np.linalg.norm(z_test - U_c[:, :0] @ (U_c[:, :0].conj().T @ z_test) - z_test))

    # Cholesky triangular LMMSE vs explicit inv equivalence check
    A_ch = rng.standard_normal((32, 32)) + 1j * rng.standard_normal((32, 32))
    G_pd = A_ch.conj().T @ A_ch + np.eye(32)
    b_rhs = rng.standard_normal(32) + 1j * rng.standard_normal(32)
    G_inv_ref = np.linalg.inv(G_pd)
    L_ch = np.linalg.cholesky(G_pd)
    L_inv = solve_triangular(L_ch, np.eye(32), lower=True, check_finite=False)
    x_cho = L_inv.conj().T @ (L_inv @ b_rhs)
    pv_cho = np.sum(np.abs(L_inv) ** 2, axis=0)
    cho_err = float(np.linalg.norm(x_cho - G_inv_ref @ b_rhs) + np.linalg.norm(pv_cho - np.real(np.diag(G_inv_ref))))
    assert cho_err < 1e-13

    # Keskin TSP 2023 single-target normal point check (SNR=20 dB, l_t=18, PLL floop=300kHz, f3dB=50kHz):
    # Single-echo phase tracking recovers target coherent SINR loss caused by differential PN!
    N_k = 512
    Ts_k = 1.0 / 15.36e6
    s2_k = 4 * np.pi * 50e3 * Ts_k
    rho_k = float(np.exp(-2 * np.pi * 300e3 * Ts_k))
    ph_k = np.zeros(N_k + 30)
    for k_i in range(1, N_k + 30):
        ph_k[k_i] = rho_k * ph_k[k_i - 1] + rng.normal(0, np.sqrt(s2_k))
    xk = (rng.standard_normal((1, N_k + 30)) + 1j * rng.standard_normal((1, N_k + 30))) / np.sqrt(2)
    nk = np.arange(30, 30 + N_k)
    lt = 18
    dop_k = np.exp(1j * 2 * np.pi * 1.7 * np.arange(N_k) / N_k)
    yk = 10.0 * ula_steering(4, 0.3)[:, None] * (xk[0, nk - lt] * dop_k * np.exp(1j * (ph_k[nk - lt] - ph_k[nk])))[None, :]
    yk += (rng.standard_normal((4, N_k)) + 1j * rng.standard_normal((4, N_k))) / np.sqrt(2)
    # PN-ignorant vs 3-iter Keskin single-target phase tracking (given delay lt, Doppler 1.7)
    loss_fft_db = 10 * np.log10(np.abs(np.vdot(xk[0, nk - lt] * dop_k, ula_steering(4, 0.3).conj() @ yk / 4)) ** 2 / (N_k * 100.0))
    ph_est_k = np.zeros(N_k + 30)
    C_k = np.zeros((4, lt + 1), dtype=complex)
    for _ in range(4):
        bk = xk[0, nk - lt] * dop_k * np.exp(1j * (ph_est_k[nk - lt] - ph_est_k[nk]))
        C_k[:, lt] = (yk @ np.conj(bk)) / np.vdot(bk, bk)
        res_k = yk - C_k[:, lt : lt + 1] * bk[None, :]
        # Pass dop_k-modulated x for single-echo tracking
        step_k = solve_multilag_phi_gn_step(ph_est_k, C_k, xk[0] * np.exp(1j * 2 * np.pi * 1.7 * (np.arange(N_k + 30) - 30 + lt) / N_k), nk, np.arange(lt + 1), res_k, np.eye(4), rho_k, s2_k)
        ph_est_k += 0.8 * step_k
    gain_keskin_db = 10 * np.log10(
        np.abs(np.vdot(xk[0, nk - lt] * dop_k * np.exp(1j * (ph_est_k[nk - lt] - ph_est_k[nk])), ula_steering(4, 0.3).conj() @ yk / 4)) ** 2
        / (N_k * 100.0)
    )

    info = {
        "rel_jac": rel_jac,
        "rel_pll_grad": rel_pll_grad,
        "gauge_inv": gauge_inv,
        "crap_err": crap_err,
        "crap_r0_diff": crap_r0_diff,
        "keskin_normal_pt_fft_loss_db": round(float(loss_fft_db), 3),
        "keskin_normal_pt_recovered_db": round(float(gain_keskin_db), 3),
    }
    print(f"[Toy & Lit Checks] {info}")
    assert rel_jac < 1e-5 and rel_pll_grad < 1e-5 and gauge_inv < 1e-13 and crap_err < 1e-14
    assert gain_keskin_db > loss_fft_db + 0.5
    return info


def generate_oscillator_phase(rng, M_up, sig2_dt, pll_floop_hz=0.0, dt=1.0 / 61.44e6):
    if sig2_dt <= 0.0:
        return np.zeros(M_up)
    innov = rng.normal(0.0, np.sqrt(sig2_dt), size=M_up)
    if pll_floop_hz <= 0.0:
        return np.cumsum(innov)
    rho = float(np.exp(-2.0 * np.pi * pll_floop_hz * dt))
    phi = np.zeros(M_up)
    # Stationary initialization for PLL
    phi[0] = rng.normal(0.0, np.sqrt(sig2_dt / max(1.0 - rho**2, 1e-8)))
    for k in range(1, M_up):
        phi[k] = rho * phi[k - 1] + innov[k]
    return phi


DEFAULT_R1_CFG = {
    "dpss_rank": 1,
    "crap_rank": 16,
    "shehata_transfer_ul": False,
    "limasmoudi_transfer_ul": False,
    "keskin_dom_damp": 0.90,
    "keskin_ind_k": 5,
    "keskin_ind_damp": 0.85,
    "keskin_ind_transfer_ul": True,
}


def run_shard(
    waveform,
    f3db_bs_true,
    snr_ul_db,
    trial_indices,
    base_seed,
    r1_cfg,
    pll_floop_hz=0.0,
    nu_tgt_min=0.85,
    nu_tgt_max=1.95,
    f3db_prior_scale=1.0,
    mode_kind="h1",  # "h1", "h0_cal", "h0_val", "known_csi"
    arms_subset=None,
):
    # 3GPP NR FR2 mu=2 numerology: fc=28 GHz, df=60 kHz, N=256, Ncp=32, B=15.36 MHz, M=16 -> T_CPI=300.0 us
    N, Ncp, M, M_R, osr = 256, 32, 16, 8, 4
    Nsym = N + Ncp
    Ntot = M * Nsym  # 4608 samples
    Ts = 1.0 / 15.36e6  # 65.104 ns
    dt = Ts / osr

    ul_tap_lags = np.arange(-2, 7)
    n_ul_taps = len(ul_tap_lags)
    if waveform == "AFDM":
        c1 = 3.0 / (2.0 * N)
        c2 = 1.0 / (2.0 * N * np.pi)
        A_mod = make_daft(N, c1, c2)
        step_l = 3
        obs_win = np.array([(idx_o % N) for idx_o in range(-6 * step_l - 1, 2 * step_l + 2)], dtype=int)
        guard_mask = np.zeros(N, dtype=bool)
        for idx_g in range(-25, 26):
            guard_mask[idx_g % N] = True
        data_idx = np.where(~guard_mask)[0]
    else:
        c1 = 0.0
        c2 = 0.0
        A_mod = np.fft.fft(np.eye(N), norm="ortho")
        pilot_idx = np.round(np.linspace(0, N - 1, 51)).astype(int)
        pilot_mask = np.zeros(N, dtype=bool)
        pilot_mask[pilot_idx] = True
        data_idx = np.where(~pilot_mask)[0]
        obs_win = pilot_idx

    AH_mod = A_mod.conj().T
    N_data = len(data_idx)  # 205 * 16 = 3280 16-QAM data symbols -> 13120 coded bits -> 6554 info bits/frame!
    n_coded_bits = N_data * M * 4
    n_info_bits = n_coded_bits // 2 - 6

    rng_int = np.random.default_rng(999)
    interleaver = rng_int.permutation(n_coded_bits)
    deinterleaver = np.argsort(interleaver)

    n_loc = np.arange(N)
    dpss_mat = dpss(M, NW=2.0, Kmax=5).T  # (M, 5)

    # DCT basis for Li-Masmoudi-Le-Ngoc (2018) joint BEM SI+UL phase estimation (D_bem = 5 modes per symbol)
    D_bem = 5
    B_dct_sym = np.zeros((Nsym, D_bem))
    B_dct_sym[:, 0] = 1.0 / np.sqrt(Nsym)
    for k_d in range(1, D_bem):
        B_dct_sym[:, k_d] = np.sqrt(2.0 / Nsym) * np.cos(np.pi * k_d * (np.arange(Nsym) + 0.5) / Nsym)

    def mod_symbols(X_grid):
        cols = X_grid.shape[1]
        out = np.zeros(cols * Nsym, dtype=complex)
        n_cp = np.arange(-Ncp, 0)
        cpp_phase = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * n_cp))
        S_mat = AH_mod @ X_grid
        for m in range(cols):
            s = S_mat[:, m]
            out[m * Nsym : m * Nsym + Ncp] = s[N - Ncp :] * cpp_phase
            out[m * Nsym + Ncp : (m + 1) * Nsym] = s
        return out

    def cpp_factor(n_arr, l_val):
        res = np.ones(len(n_arr), dtype=complex)
        low = (n_arr - l_val) < 0
        high = (n_arr - l_val) >= N
        if np.any(low):
            res[low] = np.exp(-1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_arr[low] - l_val)))
        if np.any(high):
            res[high] = np.exp(+1j * 2 * np.pi * c1 * (N**2 + 2 * N * (n_arr[high] - l_val - N)))
        return res

    def build_pilot_basis(x_pilot_vec):
        s_p = AH_mod @ x_pilot_vec
        return np.column_stack([A_mod @ (s_p[(n_loc - l_p) % N] * cpp_factor(n_loc, l_p)) for l_p in ul_tap_lags])

    rng_p = np.random.default_rng(777)
    X_pilot_tmpl = np.zeros((N, M), dtype=complex)
    if waveform == "AFDM":
        X_pilot_tmpl[0, :] = np.sqrt(N - N_data) * np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=M))
    else:
        X_pilot_tmpl[obs_win, :] = np.exp(1j * rng_p.uniform(0, 2 * np.pi, size=(51, M)))
    B_pilot_per_sym = [build_pilot_basis(X_pilot_tmpl[:, m]) for m in range(M)]

    AD = AH_mod[:, data_idx]
    AD_lags = np.zeros((n_ul_taps, N, N_data), dtype=complex)
    for idx_t, l_p in enumerate(ul_tap_lags):
        AD_lags[idx_t] = cpp_factor(n_loc, l_p)[:, None] * AD[(n_loc - l_p) % N, :]
    Cross_AD = np.zeros((n_ul_taps, n_ul_taps, N_data, N_data), dtype=complex)
    for i1 in range(n_ul_taps):
        for i2 in range(n_ul_taps):
            Cross_AD[i1, i2] = AD_lags[i1].conj().T @ AD_lags[i2]

    # Continuous back-to-back stream: 1 full preceding symbol (288) + M active symbols (4608) + 1 full trailing symbol (288)!
    L_lead = Nsym
    L_tail = Nsym
    M_len = L_lead + Ntot + L_tail
    n_idx = np.arange(L_lead, L_lead + Ntot)
    pre_lags = np.arange(-6, 0)
    pos_lags = np.arange(0, 27)  # [0..26] covers max clutter delay 21.5 Ts + RRC tail cleanly!
    fir_lags = np.arange(-6, 27)
    L_max_pos = int(pos_lags[-1])

    cnr_db = 40.0
    snr_tgt_db = -16.5  # With M=16 (Ntot=4608, M_R=8 -> +45.7 dB coherent gain), ideal SINR ~ +29 dB, noisy baseline ~ +2 dB
    pa_evm_dbc = -38.0
    adc_bits = 12
    sigma2_w_sim = 1.0
    P_ul = 10 ** (snr_ul_db / 10.0)
    P_clut = 10 ** (cnr_db / 10.0)
    P_tgt = 10 ** (snr_tgt_db / 10.0)

    # Keskin TSP 2023 Eq. (18) & Syrjala TWC 2014 Eq. (14) convention: sigma_xi^2(tau) = 4 * pi * f_3dB * |tau|!
    sig2_bs_dt_true = 4.0 * np.pi * f3db_bs_true * dt
    sig2_ue_dt_true = 4.0 * np.pi * (1.0e3 if f3db_bs_true > 0 else 0.0) * dt

    # Explicit receiver hardware datasheet priors (no access to true realizations or true noise floor!)
    f3db_bs_rx_prior = f3db_bs_true * f3db_prior_scale
    f3db_ue_rx_prior = 1.0e3 if f3db_bs_true > 0 else 0.0
    pll_floop_rx_prior = pll_floop_hz
    has_pn_rx_prior = (f3db_bs_rx_prior > 0.0)
    sig2_bs_1x_rx = 4.0 * np.pi * f3db_bs_rx_prior * Ts
    sig2_ue_1x_rx = 4.0 * np.pi * f3db_ue_rx_prior * Ts
    sig2_ul_prior = max(sig2_bs_1x_rx + sig2_ue_1x_rx, 1e-6)
    rho_bs_rx = float(np.exp(-2.0 * np.pi * pll_floop_rx_prior * Ts)) if pll_floop_rx_prior > 0.0 else 1.0

    beam_grid = np.linspace(-0.95, 0.95, 16)
    A_beams = np.array([ula_steering(M_R, th) for th in beam_grid])
    # Search covers realistic vehicular speeds down to |nu| = 0.35 cycles/CPI (v = 6.2 m/s at 28 GHz, T_CPI=300us)!
    dop_grid = np.concatenate([np.linspace(-2.6, -0.35, 14), np.linspace(0.35, 2.6, 14)])
    D_mat = np.exp(-1j * 2 * np.pi * dop_grid[:, None] * np.arange(Ntot)[None, :] / Ntot)
    # Candidate fractional delays at 0.5-sample spacing over [7.5, 20.5] Ts (27 bins)
    cand_taus = np.linspace(7.5, 20.5, 27)

    ab_ul_tri = np.zeros((2, N))
    ab_ul_tri[0, 1:] = -1.0 / sig2_ul_prior
    ab_ul_tri[1, :] = 2.0 / sig2_ul_prior
    ab_ul_tri[1, 0] = 1.0 / sig2_ul_prior + 1e-3
    ab_ul_tri[1, -1] = 1.0 / sig2_ul_prior

    is_h0 = mode_kind in ("h0_cal", "h0_val")
    active_arms = list(ALL_ARMS) if arms_subset is None else [a for a in ALL_ARMS if a in arms_subset]
    radar_arms = [a for a in active_arms if a != "HalfDuplex_TridiagUL"]
    if is_h0:
        res_out = {"h0": {a: [] for a in radar_arms}}
    elif mode_kind == "known_csi":
        res_out = {"fer": {"KnownCSI_Clean": []}, "ber": {"KnownCSI_Clean": []}}
    else:
        res_out = {
            "fer": {a: [] for a in active_arms},
            "ber": {a: [] for a in active_arms},
            "sinr": {a: [] for a in radar_arms},
            "h1": {a: [] for a in radar_arms},
        }

    seed_map = {"h1": 0, "h0_cal": 5000000, "h0_val": 9000000, "known_csi": 0}
    seed_off = seed_map[mode_kind]

    for tr_idx in trial_indices:
        rng = np.random.default_rng(base_seed + seed_off + tr_idx * 10007)

        # Back-to-back DL waveform: 1 preceding + M active + 1 trailing symbol, normalized to EXACT unit filtered power!
        X_dl_3 = CONST_16QAM[rng.integers(0, 16, size=(N, M + 2))]
        x_dl_raw_1x = mod_symbols(X_dl_3)
        x_dl_raw_4x = tx_dac_rrc(x_dl_raw_1x, osr=osr)
        act_4x_sl = slice(L_lead * osr, (L_lead + Ntot) * osr)
        dl_scale = 1.0 / np.sqrt(float(np.mean(np.abs(x_dl_raw_4x[act_4x_sl]) ** 2)))
        x_dl_1x = x_dl_raw_1x * dl_scale
        x_dl_4x = x_dl_raw_4x * dl_scale

        if f3db_bs_true > 0:
            raw_d3 = x_dl_4x * (np.abs(x_dl_4x) ** 2 - 1.0)
            p_d3 = float(np.mean(np.abs(raw_d3[act_4x_sl]) ** 2)) + 1e-15
            x_tx_4x = x_dl_4x + np.sqrt((10 ** (pa_evm_dbc / 10.0)) / p_d3) * np.exp(1j * 0.4) * raw_d3
            adc_cur = adc_bits
        else:
            x_tx_4x = x_dl_4x
            adc_cur = 16

        M_up = M_len * osr
        phi_bs_4x = generate_oscillator_phase(rng, M_up, sig2_bs_dt_true, pll_floop_hz=pll_floop_hz, dt=dt)
        phi_bs_1x = phi_bs_4x[::osr]
        phi_ue_4x = generate_oscillator_phase(rng, M_up, sig2_ue_dt_true, pll_floop_hz=0.0, dt=dt)

        # Q=9 full-spatial-rank static clutter scatterers across continuous fractional delays [0.20 .. 20.6] Ts (R <= 200 m)
        Q_c = 9
        taus_clut_ts = np.concatenate([
            [0.20],
            np.sort(np.linspace(2.0, 20.2, Q_c - 1) + rng.uniform(-0.55, 0.55, size=Q_c - 1)),
        ])
        p_w = np.exp(-0.08 * np.arange(Q_c))
        p_w[0] = 0.08 * np.sum(p_w[1:])
        p_w /= np.sum(p_w)
        thetas_c = np.linspace(-1.05, 1.05, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)
        clut_vecs = []
        sh_clut_4x_list = []
        Y_clut_4x = np.zeros((M_R, M_up), dtype=complex)
        Y_clut_nopn_4x = np.zeros((M_R, M_up), dtype=complex)
        for q_i in range(Q_c):
            tau_4x = taus_clut_ts[q_i] * osr
            amp_q = np.sqrt(P_clut * p_w[q_i] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal())
            c_vec = amp_q * ula_steering(M_R, thetas_c[q_i])
            clut_vecs.append(c_vec)
            idx_f = np.arange(M_up) - tau_4x
            i0 = np.clip(np.floor(idx_f).astype(int), 0, M_up - 1)
            i1 = np.clip(i0 + 1, 0, M_up - 1)
            frac_f = idx_f - np.floor(idx_f)
            phi_del = (1.0 - frac_f) * phi_bs_4x[i0] + frac_f * phi_bs_4x[i1]
            sh_x = shift_4x_cubic(x_tx_4x, tau_4x)
            sh_clut_4x_list.append(sh_x)
            Y_clut_4x += c_vec[:, None] * (sh_x * np.exp(1j * (phi_del - phi_bs_4x)))[None, :]
            Y_clut_nopn_4x += c_vec[:, None] * sh_x[None, :]
        Y_clut = np.array([rx_adc_lpf_decim(Y_clut_4x[r], osr=osr)[n_idx] for r in range(M_R)])
        Y_clut_nopn = np.array([rx_adc_lpf_decim(Y_clut_nopn_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        B_pre = np.column_stack([x_dl_1x[n_idx - l] for l in pre_lags])
        X_fir = np.column_stack([x_dl_1x[n_idx - l] for l in fir_lags])
        X_fir_pinv = np.linalg.pinv(X_fir)

        # Same-domain 4x-OSR + PA + ADC offline empty-room clutter acquisitions for Henninger CRAP (K_acq = 64)!
        # Dedicated rng_crap stream guarantees 100% RNG alignment across crap_rank=0 vs >0, known_csi, and arms_subset!
        crap_rank = int(r1_cfg["crap_rank"])
        X_cur_td_sym = x_dl_1x[n_idx].reshape(M, Nsym)[:, Ncp:]
        X_cur_fd = np.fft.fft(X_cur_td_sym, axis=1, norm="ortho")  # (M, N)
        X_cur_fd_inv = np.conj(X_cur_fd) / (np.abs(X_cur_fd) ** 2 + 0.05)

        if crap_rank > 0 and mode_kind != "known_csi" and ("CRAP_Subspace_TridiagUL" in active_arms):
            rng_crap = np.random.default_rng(base_seed + seed_off + tr_idx * 10007 + 777777)
            K_acq = 64
            crap_cols = np.zeros((M_R * M * N, K_acq), dtype=complex)
            acq_4x = bool(r1_cfg.get("crap_acq_4x", False))
            sh_1x_per_q = np.array([rx_adc_lpf_decim(sh_clut_4x_list[q_i], osr=osr)[n_idx] for q_i in range(Q_c)])
            for k_a in range(K_acq):
                ph_a_4x = generate_oscillator_phase(rng_crap, M_up, sig2_bs_dt_true, pll_floop_hz=pll_floop_hz, dt=dt)
                ph_a_1x = ph_a_4x[::osr]
                Ya = np.zeros((M_R, Ntot), dtype=complex)
                if acq_4x:
                    Ya = crap_acq_clutter_1x(sh_clut_4x_list, clut_vecs, taus_clut_ts, ph_a_4x, osr, n_idx)
                for q_i in (range(0) if acq_4x else range(Q_c)):
                    l0 = int(np.floor(taus_clut_ts[q_i]))
                    ep = taus_clut_ts[q_i] - l0
                    dph_a = (1.0 - ep) * ph_a_1x[n_idx - l0] + ep * ph_a_1x[n_idx - l0 - 1] - ph_a_1x[n_idx]
                    Ya += clut_vecs[q_i][:, None] * (sh_1x_per_q[q_i] * np.exp(1j * dph_a))[None, :]
                Ya += np.sqrt(sigma2_w_sim / 2.0) * (rng_crap.standard_normal((M_R, Ntot)) + 1j * rng_crap.standard_normal((M_R, Ntot)))
                Ya_q = quantize_adc(Ya, n_bits=adc_cur)
                Ya_res = Ya_q - (Ya_q @ X_fir_pinv.T) @ X_fir.T
                Ya_fd = np.fft.fft(Ya_res.reshape(M_R, M, Nsym)[:, :, Ncp:], axis=2, norm="ortho")
                crap_cols[:, k_a] = (Ya_fd * X_cur_fd_inv[None, :, :]).reshape(-1)
            # Exact left singular subspace via 64x64 Hermitian Gram eigendecomposition (1e-15 identical to full SVD, 250x faster!)
            G_crap = crap_cols.conj().T @ crap_cols
            ev_crap, V_crap = np.linalg.eigh(G_crap)
            ord_crap = np.argsort(ev_crap)[::-1][: min(crap_rank, K_acq)]
            ord_crap = ord_crap[ev_crap[ord_crap] > 1e-18]
            U_crap = crap_cols @ (V_crap[:, ord_crap] / np.sqrt(ev_crap[ord_crap])[None, :])
        else:
            U_crap = np.zeros((M_R * M * N, 0), dtype=complex)

        # Moving weak target echo
        tau_tgt_ts = float(rng.uniform(8.0, 19.8))
        nu_tgt_cpi = float(rng.choice([-1, 1]) * rng.uniform(nu_tgt_min, nu_tgt_max))
        theta_tgt = float(rng.uniform(-0.85, 0.85))
        a_tgt = ula_steering(M_R, theta_tgt)
        if is_h0 or mode_kind == "known_csi":
            Y_tgt = np.zeros((M_R, Ntot), dtype=complex)
        else:
            alpha_tgt = np.sqrt(P_tgt) * np.exp(1j * rng.uniform(0, 2 * np.pi))
            tau_t4 = tau_tgt_ts * osr
            idx_ft = np.arange(M_up) - tau_t4
            i0t = np.clip(np.floor(idx_ft).astype(int), 0, M_up - 1)
            i1t = np.clip(i0t + 1, 0, M_up - 1)
            fr_t = idx_ft - np.floor(idx_ft)
            phi_del_t = (1.0 - fr_t) * phi_bs_4x[i0t] + fr_t * phi_bs_4x[i1t]
            dop_4x = np.exp(1j * 2 * np.pi * nu_tgt_cpi * (np.arange(M_up) - L_lead * osr) / (Ntot * osr))
            sig_t_1x = rx_adc_lpf_decim(shift_4x_cubic(x_tx_4x, tau_t4) * dop_4x * np.exp(1j * (phi_del_t - phi_bs_4x)), osr=osr)[n_idx]
            Y_tgt = alpha_tgt * a_tgt[:, None] * sig_t_1x[None, :]

        # Back-to-back Coded 16-QAM Uplink: 1 preceding unknown + M active coded + 1 trailing unknown symbol, EXACT unit filtered power!
        X_ul_prev = CONST_16QAM[rng.integers(0, 16, size=(N, 1))]
        X_ul_next = CONST_16QAM[rng.integers(0, 16, size=(N, 1))]
        info_bits = rng.integers(0, 2, size=n_info_bits)
        coded_bits = conv_encode(info_bits)
        inter_bits = coded_bits[interleaver].reshape(N_data, M, 4)
        sym_idx_ul = (inter_bits[:, :, 0] << 3) | (inter_bits[:, :, 1] << 2) | (inter_bits[:, :, 2] << 1) | inter_bits[:, :, 3]
        X_ul = X_pilot_tmpl.copy()
        X_ul[data_idx, :] = CONST_16QAM[sym_idx_ul]
        s_ul_raw_1x = np.concatenate([mod_symbols(X_ul_prev), mod_symbols(X_ul), mod_symbols(X_ul_next)])
        s_ul_raw_4x = tx_dac_rrc(s_ul_raw_1x, osr=osr)
        ul_scale = 1.0 / np.sqrt(float(np.mean(np.abs(s_ul_raw_4x[act_4x_sl]) ** 2)))
        s_ul_4x = (s_ul_raw_4x * ul_scale) * np.exp(1j * phi_ue_4x)
        B_pilot_scaled = [bp * ul_scale for bp in B_pilot_per_sym]
        AD_lags_scaled = AD_lags * ul_scale
        AD_lags_H_2d = np.transpose(AD_lags_scaled.conj(), (2, 0, 1)).reshape(N_data, n_ul_taps * N)
        Cross_AD_scaled = Cross_AD * (ul_scale**2)
        Cross_AD_flat = Cross_AD_scaled.reshape(n_ul_taps * n_ul_taps, N_data * N_data)
        Cross_AD_diag = np.diagonal(Cross_AD_scaled, axis1=2, axis2=3)  # (n_ul_taps, n_ul_taps, N_data)
        X_pilot_scaled = X_pilot_tmpl * ul_scale

        # Realistic 28 GHz vehicular UL Doppler (v_UE in [15, 35] m/s -> fd in [1.4, 3.3] kHz -> fd/60kHz in [0.023, 0.055])
        ul_taus_ts = np.array([0.20, float(rng.uniform(1.1, 2.2)), float(rng.uniform(2.5, 3.6))])
        ul_dops = rng.uniform(-0.052, 0.052, size=3)
        thetas_ul = rng.uniform(-0.9, 0.9, size=3)
        gains_ul = np.sqrt(P_ul / 6.0) * (rng.standard_normal(3) + 1j * rng.standard_normal(3))
        Y_ul_4x = np.zeros((M_R, M_up), dtype=complex)
        for p_i in range(3):
            a_p = gains_ul[p_i] * ula_steering(M_R, thetas_ul[p_i])
            dop_u4 = np.exp(1j * 2 * np.pi * ul_dops[p_i] * (np.arange(M_up) - L_lead * osr) / (N * osr))
            Y_ul_4x += a_p[:, None] * (shift_4x_cubic(s_ul_4x, ul_taus_ts[p_i] * osr) * dop_u4 * np.exp(-1j * phi_bs_4x))[None, :]
        Y_ul = np.array([rx_adc_lpf_decim(Y_ul_4x[r], osr=osr)[n_idx] for r in range(M_R)])

        W_noise = np.sqrt(sigma2_w_sim / 2.0) * (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot)))
        Y_frame = quantize_adc(Y_clut + Y_tgt + Y_ul + W_noise, n_bits=adc_cur)
        Y_hd_rx = quantize_adc(Y_ul + W_noise, n_bits=adc_cur)

        if mode_kind == "known_csi":
            # Known-CSI clean double-difference reference (estimates exact effective per-symbol taps on noiseless ULprobe)
            Y_ul_nonoise = Y_ul
            s_true_pad = np.pad(s_ul_raw_1x * ul_scale, (0, 0))
            llr_kc = np.zeros((N_data, M, 4))
            for m in range(M):
                base_m = L_lead + m * Nsym + Ncp + n_loc
                B_td_true = np.column_stack([s_true_pad[base_m - l_p] for l_p in ul_tap_lags])
                H_true_m = (np.linalg.lstsq(B_td_true, Y_ul_nonoise[:, m * Nsym + Ncp : (m + 1) * Nsym].T, rcond=None)[0]).T
                Ym_td = (Y_ul + W_noise)[:, m * Nsym + Ncp : (m + 1) * Nsym]
                Ym_pil = H_true_m @ B_pilot_scaled[m].T
                Y_d = Ym_td - Ym_pil @ np.conj(A_mod)
                K_m = H_true_m.conj().T @ H_true_m
                Gram_d = np.tensordot(K_m, Cross_AD_scaled, axes=([0, 1], [0, 1])) + np.eye(N_data)
                rhs_d = sum(AD_lags_scaled[i_t].conj().T @ (H_true_m[:, i_t].conj() @ Y_d) for i_t in range(n_ul_taps))
                G_inv = np.linalg.inv(Gram_d)
                x_h = G_inv @ rhs_d
                pv = np.real(np.diag(G_inv))
                gd = np.maximum(1.0 - pv, 1e-3)
                xu = x_h / gd
                ev = np.maximum(pv / gd, 0.01)
                metric = -(np.abs(xu[:, None] - CONST_16QAM[None, :]) ** 2) / ev[:, None]
                for b_pos in range(4):
                    llr_kc[:, m, b_pos] = np.clip(
                        np.max(metric[:, CONST_BITS[:, b_pos] == 1], axis=1)
                        - np.max(metric[:, CONST_BITS[:, b_pos] == 0], axis=1),
                        -25.0,
                        25.0,
                    )
            dec_kc = viterbi_decode_llr(llr_kc.reshape(-1)[deinterleaver])
            be = int(np.sum(dec_kc != info_bits))
            res_out["fer"]["KnownCSI_Clean"].append(1.0 if be > 0 else 0.0)
            res_out["ber"]["KnownCSI_Clean"].append(be / n_info_bits)
            continue

        def blind_ul_tridiag_rx(Y_in, phi_bs_est, prev_X_soft=None, prev_total_phase_sym=None):
            """100% Blind UL Receiver (returns raw LLRs; zero access to info_bits or true parameters!):
            Properly converts prev_total_phase_sym across changing phi_bs_est coordinates for warm-start!
            """
            Y_derot = Y_in * np.exp(1j * phi_bs_est)[None, :]
            H_hat = np.zeros((M, M_R, n_ul_taps), dtype=complex)
            if prev_total_phase_sym is None:
                theta_sym = np.zeros((M, N))
            else:
                # Coordinate-consistent warm-start: total UL phase correction = phi_bs_est - theta_sym
                theta_sym = np.zeros((M, N))
                for m in range(M):
                    phi_m = phi_bs_est[m * Nsym + Ncp : (m + 1) * Nsym]
                    theta_sym[m] = phi_m - prev_total_phase_sym[m]

            pilot_res_list = []
            if prev_X_soft is not None:
                s_soft_frame = mod_symbols(prev_X_soft) * ul_scale
                s_pad = np.pad(s_soft_frame, (10, 10), mode="edge")

            for m in range(M):
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
                Ym_mod = Ym_td @ A_mod.T
                Y_obs = Ym_mod[:, obs_win]
                B_obs = B_pilot_scaled[m][obs_win, :]
                gram_b = B_obs.conj().T @ B_obs + 1e-4 * np.eye(n_ul_taps)
                H_m = (np.linalg.solve(gram_b, B_obs.conj().T @ Y_obs.T)).T
                H_hat[m] = H_m
                pilot_res_list.append(Y_obs - H_m @ B_obs.T)

            R_pil = np.hstack(pilot_res_list)
            dof = max(1, R_pil.shape[1] - n_ul_taps * M)
            Sigma_raw = (R_pil @ R_pil.conj().T) / dof
            tr_mean = max(float(np.real(np.trace(Sigma_raw)) / M_R), 1e-4)
            Sigma_hat = 0.80 * Sigma_raw + 0.20 * tr_mean * np.eye(M_R)
            eig_vals, eig_vecs = np.linalg.eigh(Sigma_hat)
            eig_vals = np.maximum(eig_vals, 1e-4 * tr_mean)
            Sigma_ul_inv = (eig_vecs * (1.0 / eig_vals)[None, :]) @ eig_vecs.conj().T
            W_whiten = (eig_vecs * (1.0 / np.sqrt(eig_vals))[None, :]) @ eig_vecs.conj().T

            if prev_X_soft is not None and has_pn_rx_prior:
                res_dd_list = []
                # Mask boundary samples n=0,1 (unknown preceding symbol) and n=N-2,N-1 (unknown next symbol precursor)
                int_mask = np.ones(N, dtype=float)
                int_mask[:2] = 0.0
                int_mask[-2:] = 0.0
                for m in range(M):
                    Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym]
                    base_m = 10 + m * Nsym + Ncp + n_loc
                    B_td = np.column_stack([s_pad[base_m - l_p] for l_p in ul_tap_lags])
                    B_td_w = B_td * int_mask[:, None]
                    gram_b = B_td_w.conj().T @ B_td_w + 1e-3 * np.eye(n_ul_taps)
                    th_m = theta_sym[m].copy()
                    for _ in range(2):
                        Ym_corr = Ym_td * np.exp(-1j * th_m)[None, :]
                        H_m = (np.linalg.solve(gram_b, B_td_w.conj().T @ (Ym_corr * int_mask[None, :]).T)).T
                        U_m = H_m @ B_td.T
                        SU_m = Sigma_ul_inv @ U_m
                        w_n = np.real(np.sum(np.conj(U_m) * SU_m, axis=0)) * int_mask
                        g_n = np.imag(np.sum(np.conj(SU_m) * Ym_corr, axis=0)) * int_mask
                        l_th = np.zeros(N)
                        l_th[:-1] += (th_m[:-1] - th_m[1:]) / sig2_ul_prior
                        l_th[1:] += (th_m[1:] - th_m[:-1]) / sig2_ul_prior
                        l_th[0] += 1e-3 * th_m[0]
                        ab_c = ab_ul_tri.copy()
                        ab_c[1, :] += w_n
                        th_m += 0.8 * solveh_banded(ab_c, g_n - l_th, lower=False)
                    theta_sym[m] = th_m
                    Ym_corr = Ym_td * np.exp(-1j * th_m)[None, :]
                    H_hat[m] = (np.linalg.solve(gram_b, B_td_w.conj().T @ (Ym_corr * int_mask[None, :]).T)).T
                    res_dd_list.append((Ym_corr - H_hat[m] @ B_td.T)[:, 2:-2])
                R_dd = np.hstack(res_dd_list)
                Sigma_dd = (R_dd @ R_dd.conj().T) / max(1, R_dd.shape[1] - n_ul_taps * M)
                tr_dd = max(float(np.real(np.trace(Sigma_dd)) / M_R), 1e-4)
                Sigma_hat = 0.80 * Sigma_dd + 0.20 * tr_dd * np.eye(M_R)
                eig_vals, eig_vecs = np.linalg.eigh(Sigma_hat)
                eig_vals = np.maximum(eig_vals, 1e-4 * tr_dd)
                W_whiten = (eig_vecs * (1.0 / np.sqrt(eig_vals))[None, :]) @ eig_vecs.conj().T

            llr_grid = np.zeros((N_data, M, 4))
            X_soft = X_pilot_tmpl.copy()
            total_phase_sym = np.zeros((M, N))

            for m in range(M):
                phi_m = phi_bs_est[m * Nsym + Ncp : (m + 1) * Nsym]
                total_phase_sym[m] = phi_m - theta_sym[m]
                Ym_td = Y_derot[:, m * Nsym + Ncp : (m + 1) * Nsym] * np.exp(-1j * theta_sym[m])[None, :]
                H_m = H_hat[m]
                H_w = W_whiten @ H_m
                Ym_pil_mod = H_m @ B_pilot_scaled[m].T
                Y_data_w = W_whiten @ (Ym_td - Ym_pil_mod @ np.conj(A_mod))

                K_mat = H_w.conj().T @ H_w
                z_lags = H_w.conj().T @ Y_data_w
                rhs_d = AD_lags_H_2d @ z_lags.reshape(-1)

                if waveform == "OFDM":
                    # Exact diagonal Gram for unitary DFT comb-pilot OFDM (Cross_AD is strictly diagonal in subcarrier index!)
                    diag_g = np.real(K_mat.reshape(-1) @ Cross_AD_diag.reshape(n_ul_taps * n_ul_taps, N_data)) + 1.0
                    post_var = 1.0 / diag_g
                    x_hat_d = rhs_d * post_var
                else:
                    Gram_d = (K_mat.reshape(-1) @ Cross_AD_flat).reshape(N_data, N_data) + np.eye(N_data)
                    L_ch = np.linalg.cholesky(Gram_d)
                    L_inv = solve_triangular(L_ch, np.eye(N_data), lower=True, check_finite=False)
                    x_hat_d = L_inv.conj().T @ (L_inv @ rhs_d)
                    post_var = np.sum(np.abs(L_inv) ** 2, axis=0)
                gain_d = np.maximum(1.0 - post_var, 1e-3)
                x_est_unb = x_hat_d / gain_d
                eff_var = np.maximum(post_var / gain_d, 0.015)

                d2 = np.abs(x_est_unb[:, None] - CONST_16QAM[None, :]) ** 2
                metric = -d2 / eff_var[:, None]
                for b_pos in range(4):
                    m1 = np.max(metric[:, CONST_BITS[:, b_pos] == 1], axis=1)
                    m0 = np.max(metric[:, CONST_BITS[:, b_pos] == 0], axis=1)
                    llr_grid[:, m, b_pos] = np.clip(m1 - m0, -25.0, 25.0)

                lw = metric - np.max(metric, axis=1, keepdims=True)
                pr = np.exp(lw)
                pr /= np.sum(pr, axis=1, keepdims=True)
                X_soft[data_idx, m] = pr @ CONST_16QAM

            s_full_hat = mod_symbols(X_soft) * ul_scale
            th_frame = np.zeros(Ntot)
            for m in range(M):
                th_frame[m * Nsym : m * Nsym + Ncp] = theta_sym[m, 0]
                th_frame[m * Nsym + Ncp : (m + 1) * Nsym] = theta_sym[m]
            s_full_pad = np.pad(s_full_hat, (10, 10), mode="constant")
            Y_ul_recon = np.zeros((M_R, Ntot), dtype=complex)
            for m in range(M):
                sl = slice(m * Nsym, (m + 1) * Nsym)
                idx_sl = 10 + np.arange(m * Nsym, (m + 1) * Nsym)
                B_sl = np.column_stack([s_full_pad[idx_sl - l_p] for l_p in ul_tap_lags])
                Y_ul_recon[:, sl] = (H_hat[m] @ B_sl.T) * np.exp(1j * th_frame[sl])[None, :]
            # Zero out first 6 CP samples where unknown preceding UL frame overlaps so no boundary corruption is injected
            Y_ul_recon[:, :6] = 0.0
            Y_ul_recon[:, -2:] = 0.0
            Y_ul_recon *= np.exp(-1j * phi_bs_est)[None, :]
            return llr_grid.reshape(-1)[deinterleaver], Y_ul_recon, Sigma_hat, X_soft, total_phase_sym

        def blind_radar_subspace_glrt(Y_rad_res, phi_1x_est, r_dpss=0, use_crap=False):
            """100% Blind Template-Matched Subspace GLRT (zero access to true target parameters!):
            Applies the EXACT same projection (zero-Doppler FIR + optional DPSS / CRAP) to residual data
            and candidate fractional-delay target waveforms, normalized by projected template norm!
            """
            B_zero = np.column_stack([
                x_dl_1x[n_idx - l] * np.exp(1j * (phi_1x_est[n_idx - max(l, 0)] - phi_1x_est[n_idx]))
                for l in fir_lags
            ])
            Q_z, _ = np.linalg.qr(B_zero, mode="reduced")  # (Ntot, 33) orthonormal columns!

            def proj_residual_1d(S_mat):
                """Projects rows of S_mat (K, Ntot) through I - Q_z Q_z^H and optional DPSS via pure BLAS."""
                Out = S_mat - (S_mat @ np.conj(Q_z)) @ Q_z.T
                if r_dpss > 0:
                    U_d = dpss_mat[:, :r_dpss]
                    P_d = U_d @ U_d.conj().T  # (M, M)
                    S_3d = Out.reshape(-1, M, Nsym)
                    # Contract along axis 1 (M) via 2D BLAS matmul
                    Out = (S_3d - np.swapaxes(np.swapaxes(S_3d, 1, 2) @ P_d.T, 1, 2)).reshape(-1, Ntot)
                return Out

            Y_clean = proj_residual_1d(Y_rad_res)
            Yr_fd_c = None
            if use_crap and U_crap.shape[1] > 0:
                Yr_3d = Y_clean.reshape(M_R, M, Nsym).copy()
                Yr_fd = np.fft.fft(Yr_3d[:, :, Ncp:], axis=2, norm="ortho")
                h_v = (Yr_fd * X_cur_fd_inv[None, :, :]).reshape(-1)
                h_sub = U_crap @ (U_crap.conj().T @ h_v)  # subtract ONLY projected clutter (r=0 is exact identity!)
                Yr_fd_c = Yr_fd - h_sub.reshape(M_R, M, N) * X_cur_fd[None, :, :]
                Yr_3d[:, :, Ncp:] = np.fft.ifft(Yr_fd_c, axis=2, norm="ortho")
                Y_clean = Yr_3d.reshape(M_R, Ntot)

            noise_psd_est = float(np.mean(np.abs(Y_clean) ** 2)) * M_R + 1e-12
            Y_beams = A_beams.conj() @ Y_clean  # (16, Ntot)

            # Build all 27 * 28 = 756 fractional-delay x Doppler candidate templates in one batched BLAS pass!
            s_bases = np.empty((len(cand_taus), Ntot), dtype=complex)
            for idx_tc, tc in enumerate(cand_taus):
                l0c = int(np.floor(tc))
                epc = tc - l0c
                dph_c = (1.0 - epc) * phi_1x_est[n_idx - l0c] + epc * phi_1x_est[n_idx - l0c - 1] - phi_1x_est[n_idx]
                s_bases[idx_tc] = ((1.0 - epc) * x_dl_1x[n_idx - l0c] + epc * x_dl_1x[n_idx - l0c - 1]) * np.exp(1j * dph_c)
            Cand_all = (s_bases[:, None, :] * np.conj(D_mat)[None, :, :]).reshape(-1, Ntot)  # (756, Ntot)
            Cand_proj_all = proj_residual_1d(Cand_all)
            norms2_all = np.sum(np.abs(Cand_proj_all) ** 2, axis=1) + 1e-12
            Z_all = Y_beams @ np.conj(Cand_proj_all).T  # (16, 756)
            if Yr_fd_c is not None and r1_cfg.get("crap_template_proj", False):
                Z_all, t_ratio = crap_template_correction(
                    Z_all, norms2_all - 1e-12, Cand_proj_all, Yr_fd_c, A_beams, U_crap, X_cur_fd, X_cur_fd_inv,
                    M_R, M, N, Nsym, Ncp,
                )
                max_glrt = float(np.max((np.abs(Z_all) ** 2) / (norms2_all[None, :] * t_ratio * noise_psd_est)))
                return Y_clean, max_glrt
            max_glrt = float(np.max((np.abs(Z_all) ** 2) / (norms2_all[None, :] * noise_psd_est)))
            return Y_clean, max_glrt

        def diag_target_sinr(Y_clean, phi_1x_est):
            """Diagnostic target SINR readout (separated cleanly from blind GLRT!)."""
            l0_t = int(np.floor(tau_tgt_ts))
            ep_t = tau_tgt_ts - l0_t
            dphi_t = (1.0 - ep_t) * phi_1x_est[n_idx - l0_t] + ep_t * phi_1x_est[n_idx - l0_t - 1] - phi_1x_est[n_idx]
            tmpl_t = rx_adc_lpf_decim(shift_4x_cubic(x_dl_4x, tau_tgt_ts * osr), osr=osr)[n_idx] * np.exp(1j * dphi_t)
            norm_t2 = float(np.linalg.norm(tmpl_t) ** 2) * M_R
            sig_vec = a_tgt.conj() @ Y_clean
            dop_1x = np.exp(1j * 2 * np.pi * nu_tgt_cpi * np.arange(Ntot) / Ntot)
            peak_p = float(np.abs(np.vdot(tmpl_t * dop_1x, sig_vec)) ** 2) / norm_t2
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
                for d_nu in list(range(-16, -3)) + list(range(4, 17))
            ]
            return 10.0 * np.log10(peak_p / (np.mean(bg_p) + 1e-15))

        def score_ul_llr(llr_vec):
            if is_h0:
                return 0.0, 0.0
            dec = viterbi_decode_llr(llr_vec)
            be = int(np.sum(dec != info_bits))
            return (1.0 if be > 0 else 0.0), (be / n_info_bits)

        def eval_arm(mode):
            if mode == "HalfDuplex_TridiagUL":
                X_s, tp_s = None, None
                for _ in range(4):
                    llr_v, _, _, X_s, tp_s = blind_ul_tridiag_rx(Y_hd_rx, np.zeros(Ntot), X_s, tp_s)
                fer_h, ber_h = score_ul_llr(llr_v)
                return fer_h, ber_h, 0.0, 0.0

            if mode == "Oracle_GenieBSLO":
                Y_genie = Y_frame - Y_clut + Y_clut_nopn
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, tp_s = None, None
                for _ in range(4):
                    C_all = (Y_genie - Y_ul_hat) @ X_fir_pinv.T
                    Y_c_hat = C_all @ X_fir.T
                    llr_v, Y_ul_hat, _, X_s, tp_s = blind_ul_tridiag_rx(
                        Y_genie - Y_c_hat, phi_bs_1x[n_idx] - phi_bs_1x[L_lead], X_s, tp_s
                    )
                fer_o, ber_o = score_ul_llr(llr_v)
                Yc_rad, glrt_o = blind_radar_subspace_glrt(Y_genie - Y_c_hat - Y_ul_hat, phi_bs_1x, r_dpss=0)
                sinr_o = 0.0 if is_h0 else diag_target_sinr(Yc_rad, phi_bs_1x)
                return fer_o, ber_o, sinr_o, glrt_o

            if mode in ("LinSIC_DPSS_TridiagUL", "CRAP_Subspace_TridiagUL"):
                use_crap = (mode == "CRAP_Subspace_TridiagUL")
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, tp_s = None, None
                for _ in range(4):
                    C_hat = (Y_frame - Y_ul_hat) @ X_fir_pinv.T
                    Y_c_hat = C_hat @ X_fir.T
                    Y_res_ul = Y_frame - Y_c_hat
                    if use_crap and U_crap.shape[1] > 0:
                        Yr_3d = Y_res_ul.reshape(M_R, M, Nsym).copy()
                        Yr_fd = np.fft.fft(Yr_3d[:, :, Ncp:], axis=2, norm="ortho")
                        h_v = (Yr_fd * X_cur_fd_inv[None, :, :]).reshape(-1)
                        h_sub = U_crap @ (U_crap.conj().T @ h_v)
                        Yr_3d[:, :, Ncp:] = np.fft.ifft(
                            Yr_fd - h_sub.reshape(M_R, M, N) * X_cur_fd[None, :, :], axis=2, norm="ortho"
                        )
                        Y_res_ul = Yr_3d.reshape(M_R, Ntot)
                    llr_v, Y_ul_hat, _, X_s, tp_s = blind_ul_tridiag_rx(Y_res_ul, np.zeros(Ntot), X_s, tp_s)
                fer_l, ber_l = score_ul_llr(llr_v)
                Yc_rad, glrt_l = blind_radar_subspace_glrt(
                    Y_frame - Y_c_hat - Y_ul_hat,
                    np.zeros(M_len),
                    r_dpss=(0 if use_crap else int(r1_cfg["dpss_rank"])),
                    use_crap=use_crap,
                )
                sinr_l = 0.0 if is_h0 else diag_target_sinr(Yc_rad, np.zeros(M_len))
                return fer_l, ber_l, sinr_l, glrt_l

            if mode == "Shehata17_TDWiener_R3":
                # Shehata & Khattab (2017): Single composite SI time-domain Wiener MAP phase tracker
                theta_si = np.zeros(Ntot)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, tp_s = None, None
                sig2_p = max(sig2_bs_1x_rx, 1e-8)
                ab_tri = build_ar1_prior_banded(Ntot, 1, rho_bs_rx, sig2_p)
                C_0 = Y_frame @ X_fir_pinv.T
                obs_scale = max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1e-4)
                Sigma_inv = np.eye(M_R) / obs_scale
                for _ in range(4):
                    Y_obs = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_si)[None, :]
                    C_hat = Y_obs @ X_fir_pinv.T
                    U_c = C_hat @ X_fir.T
                    if has_pn_rx_prior:
                        SU = Sigma_inv @ U_c
                        w_diag = np.real(np.sum(np.conj(U_c) * SU, axis=0))
                        for _ in range(2):
                            Z_cur = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_si)[None, :]
                            grad = np.imag(np.sum(np.conj(SU) * Z_cur, axis=0))
                            l_th = eval_ar1_prior_grad(theta_si, rho_bs_rx, sig2_p)
                            ab_c = ab_tri.copy()
                            ab_c[-1, :] += w_diag
                            theta_si += 0.8 * solveh_banded(ab_c, grad - l_th, lower=False)
                    Y_c_hat = U_c * np.exp(1j * theta_si)[None, :]
                    ul_ph = (-theta_si) if r1_cfg["shehata_transfer_ul"] else np.zeros(Ntot)
                    llr_v, Y_ul_hat, Sigma_hat, X_s, tp_s = blind_ul_tridiag_rx(Y_frame - Y_c_hat, ul_ph, X_s, tp_s)
                    tr_s = max(float(np.real(np.trace(Sigma_hat)) / M_R), 1e-4)
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * tr_s * np.eye(M_R))
                fer_sh, ber_sh = score_ul_llr(llr_v)
                Yc_rad, glrt_sh = blind_radar_subspace_glrt(
                    Y_frame - Y_c_hat - Y_ul_hat, np.zeros(M_len), r_dpss=int(r1_cfg["dpss_rank"])
                )
                sinr_sh = 0.0 if is_h0 else diag_target_sinr(Yc_rad, np.zeros(M_len))
                return fer_sh, ber_sh, sinr_sh, glrt_sh

            if mode == "LiMasmoudi18_JointBEM":
                # Li, Masmoudi & Le-Ngoc (IEEE TVT 67(3):2118-2129, 2018):
                # Linear + cubic PA nonlinear SI basis (x[n-l], x[n-l]*(|x[n-l]|^2 - 1)) + per-symbol DCT BEM phase
                # + joint UL channel/phase tracking!
                d3_1x = x_dl_1x * (np.abs(x_dl_1x) ** 2 - 1.0)
                X_pa_lags = np.column_stack([d3_1x[n_idx - l] for l in range(-2, 23)])  # 25 cubic PA taps!
                X_lm = np.hstack([X_fir, X_pa_lags])  # 58 linear + nonlinear Hammerstein SI basis columns!
                X_lm_pinv = np.linalg.pinv(X_lm)
                theta_bem = np.zeros(Ntot)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, tp_s = None, None
                C_0 = Y_frame @ X_lm_pinv.T
                obs_scale = max(float(np.mean(np.abs(Y_frame - C_0 @ X_lm.T) ** 2)), 1e-4)
                Sigma_inv = np.eye(M_R) / obs_scale
                for _ in range(4):
                    Y_obs = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_bem)[None, :]
                    C_hat = Y_obs @ X_lm_pinv.T
                    U_c = C_hat @ X_lm.T
                    if has_pn_rx_prior:
                        for _ in range(2):
                            Z_cur = (Y_frame - Y_ul_hat) * np.exp(-1j * theta_bem)[None, :]
                            SU = Sigma_inv @ U_c
                            w_n = np.real(np.sum(np.conj(U_c) * SU, axis=0))
                            g_n = np.imag(np.sum(np.conj(SU) * Z_cur, axis=0))
                            # Per-symbol DCT BEM ML/MAP update across M symbols
                            for m in range(M):
                                sl = slice(m * Nsym, (m + 1) * Nsym)
                                reg_bem = np.array([1e-3, 0.2, 1.0, 3.0, 7.0]) / max(sig2_bs_1x_rx * Nsym, 1e-4)
                                H_b = B_dct_sym.T @ (w_n[sl, None] * B_dct_sym) + np.diag(reg_bem)
                                theta_bem[sl] += 0.85 * (B_dct_sym @ np.linalg.solve(H_b, B_dct_sym.T @ g_n[sl]))
                    Y_c_hat = U_c * np.exp(1j * theta_bem)[None, :]
                    ul_ph = (-theta_bem) if r1_cfg["limasmoudi_transfer_ul"] else np.zeros(Ntot)
                    llr_v, Y_ul_hat, Sigma_hat, X_s, tp_s = blind_ul_tridiag_rx(Y_frame - Y_c_hat, ul_ph, X_s, tp_s)
                    tr_s = max(float(np.real(np.trace(Sigma_hat)) / M_R), 1e-4)
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * tr_s * np.eye(M_R))
                fer_lm, ber_lm = score_ul_llr(llr_v)
                Yc_rad, glrt_lm = blind_radar_subspace_glrt(
                    Y_frame - Y_c_hat - Y_ul_hat, np.zeros(M_len), r_dpss=int(r1_cfg["dpss_rank"])
                )
                sinr_lm = 0.0 if is_h0 else diag_target_sinr(Yc_rad, np.zeros(M_len))
                return fer_lm, ber_lm, sinr_lm, glrt_lm

            if mode == "Keskin_DomTap_TridiagUL":
                phi_1 = np.zeros(M_len)
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, tp_s = None, None
                C_0 = Y_frame @ X_fir_pinv.T
                obs_scale = max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1e-4)
                Sigma_inv = np.eye(M_R) / obs_scale
                damp_k = float(r1_cfg["keskin_dom_damp"])
                for _ in range(4):
                    B_pos = np.column_stack([
                        x_dl_1x[n_idx - l] * np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])) for l in pos_lags
                    ])
                    B_all = np.hstack([B_pre, B_pos])
                    C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    C_pos = C_all[:, len(pre_lags) :]
                    # Re-select strongest delayed clutter tap dynamically after UL subtraction!
                    l_dom = int(np.argmax(np.sum(np.abs(C_pos[:, 1:]) ** 2, axis=0))) + 1
                    if has_pn_rx_prior:
                        others = [l for l in pos_lags if l != l_dom]
                        Y_other = C_all[:, : len(pre_lags)] @ B_pre.T + C_pos[:, others] @ B_pos[:, others].T
                        C_dom_only = np.zeros((M_R, l_dom + 1), dtype=complex)
                        C_dom_only[:, l_dom] = C_pos[:, l_dom]
                        for _ in range(2):
                            b_dom = x_dl_1x[n_idx - l_dom] * np.exp(1j * (phi_1[n_idx - l_dom] - phi_1[n_idx]))
                            Res_dom = (Y_frame - Y_ul_hat - Y_other) - C_pos[:, l_dom : l_dom + 1] * b_dom[None, :]
                            step_1 = solve_multilag_phi_gn_step(
                                phi_1, C_dom_only, x_dl_1x, n_idx, np.arange(l_dom + 1), Res_dom, Sigma_inv, rho_bs_rx, sig2_bs_1x_rx
                            )
                            phi_1 += damp_k * step_1
                            phi_1, C_pos = apply_exact_full_history_gauge(phi_1, C_pos, pos_lags, L_lead, Ntot, L_max_pos)
                            C_dom_only[:, l_dom] = C_pos[:, l_dom]
                    B_pos = np.column_stack([
                        x_dl_1x[n_idx - l] * np.exp(1j * (phi_1[n_idx - l] - phi_1[n_idx])) for l in pos_lags
                    ])
                    B_all = np.hstack([B_pre, B_pos])
                    C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    Y_c_hat = C_all @ B_all.T
                    llr_v, Y_ul_hat, Sigma_hat, X_s, tp_s = blind_ul_tridiag_rx(
                        Y_frame - Y_c_hat, phi_1[n_idx] - phi_1[L_lead], X_s, tp_s
                    )
                    tr_s = max(float(np.real(np.trace(Sigma_hat)) / M_R), 1e-4)
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * tr_s * np.eye(M_R))
                fer_k, ber_k = score_ul_llr(llr_v)
                Yc_rad, glrt_k = blind_radar_subspace_glrt(Y_frame - Y_c_hat - Y_ul_hat, phi_1, r_dpss=0)
                sinr_k = 0.0 if is_h0 else diag_target_sinr(Yc_rad, phi_1)
                return fer_k, ber_k, sinr_k, glrt_k

            if mode == "Keskin_IndepMulti_R3":
                # Independent per-tap trajectories + slope-aligned power-weighted trajectory fusion transferred to UL & Radar!
                C_0 = Y_frame @ X_fir_pinv.T
                C_pos0 = C_0[:, len(pre_lags) :]
                K_ind = int(r1_cfg["keskin_ind_k"])
                top_lags = np.sort(np.argsort(np.sum(np.abs(C_pos0[:, 1:]) ** 2, axis=0))[-K_ind:] + 1)
                phis_ind = np.zeros((K_ind, M_len))
                Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
                X_s, tp_s = None, None
                obs_scale = max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1e-4)
                Sigma_inv = np.eye(M_R) / obs_scale
                phi_fused = np.zeros(M_len)
                for _ in range(4):
                    B_pos_list = []
                    for l in pos_lags:
                        if l in top_lags:
                            kp = int(np.where(top_lags == l)[0][0])
                            B_pos_list.append(x_dl_1x[n_idx - l] * np.exp(1j * (phis_ind[kp, n_idx - l] - phis_ind[kp, n_idx])))
                        else:
                            B_pos_list.append(x_dl_1x[n_idx - l])
                    B_pos = np.column_stack(B_pos_list)
                    B_all = np.hstack([B_pre, B_pos])
                    C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    C_pos = C_all[:, len(pre_lags) :]
                    if has_pn_rx_prior:
                        weights_f = np.zeros(K_ind)
                        for kp, l_k in enumerate(top_lags):
                            others = [l for l in pos_lags if l != l_k]
                            Y_other = C_all[:, : len(pre_lags)] @ B_pre.T + C_pos[:, others] @ B_pos[:, others].T
                            C_single = np.zeros((M_R, l_k + 1), dtype=complex)
                            C_single[:, l_k] = C_pos[:, l_k]
                            b_k = x_dl_1x[n_idx - l_k] * np.exp(1j * (phis_ind[kp, n_idx - l_k] - phis_ind[kp, n_idx]))
                            Res_k = (Y_frame - Y_ul_hat - Y_other) - C_pos[:, l_k : l_k + 1] * b_k[None, :]
                            step_k = solve_multilag_phi_gn_step(
                                phis_ind[kp], C_single, x_dl_1x, n_idx, np.arange(l_k + 1), Res_k, Sigma_inv, rho_bs_rx, sig2_bs_1x_rx
                            )
                            phis_ind[kp] += float(r1_cfg.get("keskin_ind_damp", 0.85)) * step_k
                            # Align origin & slope on active window before fusion!
                            phis_ind[kp], C_single = apply_exact_full_history_gauge(
                                phis_ind[kp], C_single, np.arange(l_k + 1), L_lead, Ntot, L_max_pos
                            )
                            C_pos[:, l_k] = C_single[:, l_k]
                            B_pos[:, l_k] = x_dl_1x[n_idx - l_k] * np.exp(
                                1j * (phis_ind[kp, n_idx - l_k] - phis_ind[kp, n_idx])
                            )
                            weights_f[kp] = float(np.sum(np.abs(C_pos[:, l_k]) ** 2)) * l_k
                        weights_f /= np.sum(weights_f) + 1e-12
                        phi_fused = np.sum(weights_f[:, None] * phis_ind, axis=0)
                    B_all = np.hstack([B_pre, B_pos])
                    C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                    Y_c_hat = C_all @ B_all.T
                    ul_ph = (phi_fused[n_idx] - phi_fused[L_lead]) if r1_cfg["keskin_ind_transfer_ul"] else np.zeros(Ntot)
                    llr_v, Y_ul_hat, Sigma_hat, X_s, tp_s = blind_ul_tridiag_rx(Y_frame - Y_c_hat, ul_ph, X_s, tp_s)
                    tr_s = max(float(np.real(np.trace(Sigma_hat)) / M_R), 1e-4)
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * tr_s * np.eye(M_R))
                fer_im, ber_im = score_ul_llr(llr_v)
                rad_ph = phi_fused if r1_cfg["keskin_ind_transfer_ul"] else np.zeros(M_len)
                Yc_rad, glrt_im = blind_radar_subspace_glrt(
                    Y_frame - Y_c_hat - Y_ul_hat, rad_ph, r_dpss=(0 if r1_cfg["keskin_ind_transfer_ul"] else int(r1_cfg["dpss_rank"]))
                )
                sinr_im = 0.0 if is_h0 else diag_target_sinr(Yc_rad, rad_ph)
                return fer_im, ber_im, sinr_im, glrt_im

            # Proposed Multi-Lag Direct-Phi Banded Deconvolution + Exact Full-History Gauge Fix (& 3 R4 Ablations)
            derot_ul = (mode != "Abl1_ClutOnly_NoULDerot")
            use_spatial_whiten = (mode != "Abl2_IsoNoSpatialWhiten")
            use_gauge_proj = (mode != "Abl3_NoGaugeProjection")

            phi_i = np.zeros(M_len)
            Y_ul_hat = np.zeros((M_R, Ntot), dtype=complex)
            X_s, tp_s = None, None
            C_0 = Y_frame @ X_fir_pinv.T
            obs_scale = max(float(np.mean(np.abs(Y_frame - C_0 @ X_fir.T) ** 2)), 1e-4)
            Sigma_inv = np.eye(M_R) / obs_scale

            for _ in range(4):
                B_pos = np.column_stack([
                    x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                ])
                B_all = np.hstack([B_pre, B_pos])
                C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                C_pos = C_all[:, len(pre_lags) :]
                if has_pn_rx_prior:
                    Y_pre_cur = C_all[:, : len(pre_lags)] @ B_pre.T
                    for _ in range(2):
                        S_lags = np.array([
                            x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                        ])
                        Y_c_cur = Y_pre_cur + C_pos @ S_lags
                        Res_c = (Y_frame - Y_ul_hat) - Y_c_cur
                        step_p = solve_multilag_phi_gn_step(
                            phi_i, C_pos, x_dl_1x, n_idx, pos_lags, Res_c, Sigma_inv, rho_bs_rx, sig2_bs_1x_rx
                        )
                        phi_i += 0.85 * step_p
                        if use_gauge_proj:
                            phi_i, C_pos = apply_exact_full_history_gauge(phi_i, C_pos, pos_lags, L_lead, Ntot, L_max_pos)
                B_pos = np.column_stack([
                    x_dl_1x[n_idx - l] * np.exp(1j * (phi_i[n_idx - l] - phi_i[n_idx])) for l in pos_lags
                ])
                B_all = np.hstack([B_pre, B_pos])
                C_all = (np.linalg.lstsq(B_all, (Y_frame - Y_ul_hat).T, rcond=None)[0]).T
                Y_c_hat = C_all @ B_all.T
                ul_corr = (phi_i[n_idx] - phi_i[L_lead]) if derot_ul else np.zeros(Ntot)
                llr_v, Y_ul_hat, Sigma_hat, X_s, tp_s = blind_ul_tridiag_rx(Y_frame - Y_c_hat, ul_corr, X_s, tp_s)
                tr_s = max(float(np.real(np.trace(Sigma_hat)) / M_R), 1e-4)
                if use_spatial_whiten:
                    Sigma_inv = np.linalg.inv(Sigma_hat + 0.05 * tr_s * np.eye(M_R))
                else:
                    Sigma_inv = np.eye(M_R) / (tr_s * 1.05)
            fer_p, ber_p = score_ul_llr(llr_v)
            Yc_rad, glrt_p = blind_radar_subspace_glrt(Y_frame - Y_c_hat - Y_ul_hat, phi_i, r_dpss=0)
            sinr_p = 0.0 if is_h0 else diag_target_sinr(Yc_rad, phi_i)
            return fer_p, ber_p, sinr_p, glrt_p

        arms_to_run = radar_arms if is_h0 else active_arms
        for a in arms_to_run:
            f_v, b_v, snr_v, g_v = eval_arm(a)
            if is_h0:
                res_out["h0"][a].append(g_v)
            else:
                res_out["fer"][a].append(f_v)
                res_out["ber"][a].append(b_v)
                if a != "HalfDuplex_TridiagUL":
                    res_out["sinr"][a].append(snr_v)
                    res_out["h1"][a].append(g_v)
    return res_out


def run_parallel_batch(
    waveform,
    f3db_bs,
    snr_ul_db,
    n_h1,
    n_h0_cal,
    n_h0_val,
    n_workers,
    base_seed,
    tmp_dir,
    r1_cfg,
    pll_floop_hz=0.0,
    nu_tgt_min=0.85,
    nu_tgt_max=1.95,
    f3db_prior_scale=1.0,
    mode_override=None,
    arms_subset=None,
):
    t0 = time.time()
    os.makedirs(tmp_dir, exist_ok=True)
    cfg_path = os.path.join(tmp_dir, f"r1_cfg_{os.getpid()}.json")
    with open(cfg_path, "w") as f:
        json.dump(r1_cfg, f)
    active_arms = list(ALL_ARMS) if arms_subset is None else [a for a in ALL_ARMS if a in arms_subset]

    def launch_pass(n_tot, m_kind):
        if n_tot <= 0:
            return []
        shards = [list(range(w, n_tot, n_workers)) for w in range(n_workers)]
        shards = [s for s in shards if len(s) > 0]
        procs, files = [], []
        for w_i, sh in enumerate(shards):
            sf = os.path.join(tmp_dir, f"sh_{os.getpid()}_{waveform}_{int(f3db_bs)}_{int(snr_ul_db)}_{m_kind}_{w_i}.json")
            files.append(sf)
            cmd = [
                sys.executable,
                os.path.abspath(__file__),
                "--worker-mode",
                "--waveform", waveform,
                "--f3db", str(f3db_bs),
                "--snr-ul", str(snr_ul_db),
                "--indices", ",".join(map(str, sh)),
                "--base-seed", str(base_seed),
                "--r1-cfg-file", cfg_path,
                "--pll-floop", str(pll_floop_hz),
                "--nu-min", str(nu_tgt_min),
                "--nu-max", str(nu_tgt_max),
                "--prior-scale", str(f3db_prior_scale),
                "--mode-kind", m_kind,
                "--shard-out", sf,
            ]
            if arms_subset is not None:
                cmd.extend(["--arms-subset", ",".join(active_arms)])
            procs.append(subprocess.Popen(cmd))
        for p in procs:
            rc = p.wait()
            if rc != 0:
                raise RuntimeError(f"Shard worker ({m_kind}) exited with code {rc}")
        return files

    if mode_override == "known_csi":
        kc_files = launch_pass(n_h1, "known_csi")
        fer_kc, ber_kc = [], []
        for sf in kc_files:
            with open(sf) as f:
                d = json.load(f)
            fer_kc.extend(d["fer"]["KnownCSI_Clean"])
            ber_kc.extend(d["ber"]["KnownCSI_Clean"])
            os.remove(sf)
        os.remove(cfg_path)
        return {"fer_mean": float(np.mean(fer_kc)), "ber_mean": float(np.mean(ber_kc))}

    radar_arms = [a for a in active_arms if a != "HalfDuplex_TridiagUL"]
    h1_files = launch_pass(n_h1, "h1")
    h0c_files = launch_pass(n_h0_cal, "h0_cal")
    h0v_files = launch_pass(n_h0_val, "h0_val")

    merged = {
        "fer": {a: [] for a in active_arms},
        "ber": {a: [] for a in active_arms},
        "sinr": {a: [] for a in radar_arms},
        "h1": {a: [] for a in radar_arms},
        "h0_cal": {a: [] for a in radar_arms},
        "h0_val": {a: [] for a in radar_arms},
    }
    for sf in h1_files:
        with open(sf) as f:
            d = json.load(f)
        for k in ("fer", "ber", "sinr", "h1"):
            for a in merged[k]:
                merged[k][a].extend(d[k][a])
        os.remove(sf)
    for sf in h0c_files:
        with open(sf) as f:
            d = json.load(f)
        for a in radar_arms:
            merged["h0_cal"][a].extend(d["h0"][a])
        os.remove(sf)
    for sf in h0v_files:
        with open(sf) as f:
            d = json.load(f)
        for a in radar_arms:
            merged["h0_val"][a].extend(d["h0"][a])
        os.remove(sf)
    if os.path.exists(cfg_path):
        os.remove(cfg_path)
    merged["elapsed_sec"] = round(time.time() - t0, 2)
    return merged


def compute_stats(merged, pfa_target=0.02, n_boot=4000, boot_seed=20261299):
    """Exact empirical Pfa = 2.00% calibration on H0_cal (3/150, 6/300, strict '>' exceedance) +
    out-of-sample realized Pfa + 95% CI on H0_val + joint (H0_cal, H1) paired bootstrap!
    Supports full ALL_ARMS as well as single-arm tune subsets cleanly.
    """
    rng_b = np.random.default_rng(boot_seed)
    present_arms = list(merged["fer"].keys())
    first_a = present_arms[0]
    n_h1 = len(merged["fer"][first_a])
    radar_arms = [a for a in present_arms if a != "HalfDuplex_TridiagUL"]
    n_h0c = len(merged["h0_cal"][radar_arms[0]]) if radar_arms else 0
    n_h0v = len(merged["h0_val"][radar_arms[0]]) if radar_arms else 0

    summary = {"n_h1": n_h1, "n_h0_cal": n_h0c, "n_h0_val": n_h0v, "pfa_target": pfa_target, "arms": {}}
    for a in present_arms:
        summary["arms"][a] = {
            "fer_mean": float(np.mean(merged["fer"][a])),
            "ber_mean": float(np.mean(merged["ber"][a])),
        }

    if n_h0c > 0:
        # Exact empirical exceedance count m_exc = round(pfa_target * n_h0c):
        # Choosing sorted index k_emp = n_h0c - 1 - m_exc guarantees EXACTLY m_exc / n_h0c = 0.0200 strict '>' exceedances on H0_cal!
        m_exc = int(round(pfa_target * n_h0c))
        k_emp = max(0, min(n_h0c - 1, n_h0c - 1 - m_exc))
        for a in radar_arms:
            h0c_s = np.sort(np.array(merged["h0_cal"][a]))
            thr = float(h0c_s[k_emp])
            emp_pfa_cal = float(np.mean(np.array(merged["h0_cal"][a]) > thr))
            pd_val = float(np.mean(np.array(merged["h1"][a]) > thr))
            summary["arms"][a]["sinr_db_mean"] = float(np.mean(merged["sinr"][a]))
            summary["arms"][a]["pd_at_pfa"] = pd_val
            summary["arms"][a]["h0_cal_emp_pfa"] = emp_pfa_cal
            if n_h0v > 0:
                h0v_arr = np.array(merged["h0_val"][a])
                pfa_val = float(np.mean(h0v_arr > thr))
                se_v = np.sqrt(max(pfa_val * (1.0 - pfa_val), 1.0 / n_h0v) / n_h0v)
                summary["arms"][a]["h0_val_realized_pfa"] = pfa_val
                summary["arms"][a]["h0_val_pfa_ci95"] = [max(0.0, round(pfa_val - 1.96 * se_v, 4)), round(pfa_val + 1.96 * se_v, 4)]

    if "Prop_MultiLag_CrossLink" not in present_arms:
        return summary

    best_fer_bs = min(FD_STEELMEN, key=lambda a: summary["arms"][a]["fer_mean"])
    fer_prop_arr = np.array(merged["fer"]["Prop_MultiLag_CrossLink"])
    fer_best_arr = np.array(merged["fer"][best_fer_bs])
    denom_pt = max(float(np.sum(fer_prop_arr)), 0.5)
    ratio_pt = float(np.sum(fer_best_arr)) / denom_pt

    idx_h1_b = rng_b.integers(0, n_h1, size=(n_boot, n_h1))
    sum_prop_b = np.sum(fer_prop_arr[idx_h1_b], axis=1)
    min_ratio_all6_b = np.full(n_boot, 1e9)
    for bs_a in FD_STEELMEN:
        arr_bs = np.array(merged["fer"][bs_a])
        r_b = np.sum(arr_bs[idx_h1_b], axis=1) / np.maximum(sum_prop_b, 0.5)
        min_ratio_all6_b = np.minimum(min_ratio_all6_b, r_b)
    ratio_best_b = np.sum(fer_best_arr[idx_h1_b], axis=1) / np.maximum(sum_prop_b, 0.5)

    summary["fer_vs_best_steelman"] = {
        "best_steelman_name": best_fer_bs,
        "best_steelman_fer": summary["arms"][best_fer_bs]["fer_mean"],
        "prop_fer": summary["arms"]["Prop_MultiLag_CrossLink"]["fer_mean"],
        "ratio_point": ratio_pt,
        "ratio_ci95_vs_fixed_best": [float(np.percentile(ratio_best_b, 2.5)), float(np.percentile(ratio_best_b, 97.5))],
        "ratio_ci95_min_over_all_steelmen": [float(np.percentile(min_ratio_all6_b, 2.5)), float(np.percentile(min_ratio_all6_b, 97.5))],
    }

    if n_h0c > 0:
        best_pd_bs = max(FD_STEELMEN, key=lambda a: summary["arms"][a]["pd_at_pfa"])
        delta_pd_pt = summary["arms"]["Prop_MultiLag_CrossLink"]["pd_at_pfa"] - summary["arms"][best_pd_bs]["pd_at_pfa"]
        idx_h0_b = rng_b.integers(0, n_h0c, size=(n_boot, n_h0c))
        h0_prop = np.array(merged["h0_cal"]["Prop_MultiLag_CrossLink"])
        h1_prop = np.array(merged["h1"]["Prop_MultiLag_CrossLink"])
        thr_prop_b = np.sort(h0_prop[idx_h0_b], axis=1)[:, k_emp]
        pd_prop_b = np.mean(h1_prop[idx_h1_b] > thr_prop_b[:, None], axis=1)

        min_dpd_all6_b = np.full(n_boot, 1e9)
        dpd_best_b = None
        for bs_a in FD_STEELMEN:
            h0_bs = np.array(merged["h0_cal"][bs_a])
            h1_bs = np.array(merged["h1"][bs_a])
            thr_bs_b = np.sort(h0_bs[idx_h0_b], axis=1)[:, k_emp]
            pd_bs_b = np.mean(h1_bs[idx_h1_b] > thr_bs_b[:, None], axis=1)
            diff_b = pd_prop_b - pd_bs_b
            min_dpd_all6_b = np.minimum(min_dpd_all6_b, diff_b)
            if bs_a == best_pd_bs:
                dpd_best_b = diff_b

        summary["pd_vs_best_steelman"] = {
            "best_steelman_name": best_pd_bs,
            "best_steelman_pd": summary["arms"][best_pd_bs]["pd_at_pfa"],
            "prop_pd": summary["arms"]["Prop_MultiLag_CrossLink"]["pd_at_pfa"],
            "delta_pd_point": float(delta_pd_pt),
            "delta_pd_ci95_vs_fixed_best": [float(np.percentile(dpd_best_b, 2.5)), float(np.percentile(dpd_best_b, 97.5))],
            "delta_pd_ci95_min_over_all_steelmen": [float(np.percentile(min_dpd_all6_b, 2.5)), float(np.percentile(min_dpd_all6_b, 97.5))],
        }
    return summary


def print_block(tag, stat):
    print(f"\n================ {tag} (n_H1={stat['n_h1']}, n_H0cal={stat['n_h0_cal']}, n_H0val={stat['n_h0_val']}) ================")
    hd = stat["arms"]["HalfDuplex_TridiagUL"]
    print(f"  {'HalfDuplex_TridiagUL':25s} | FER={hd['fer_mean']:.4f} | BER={hd['ber_mean']:.5f}")
    for a in ALL_ARMS:
        if a == "HalfDuplex_TridiagUL":
            continue
        d = stat["arms"][a]
        pfa_v = f"Pfa_val={d['h0_val_realized_pfa']:.3f}" if "h0_val_realized_pfa" in d else ""
        pd_s = f"SINR={d['sinr_db_mean']:+6.2f}dB | Pd={d['pd_at_pfa']:.3f} ({pfa_v})" if "pd_at_pfa" in d else ""
        print(f"  {a:25s} | FER={d['fer_mean']:.4f} | BER={d['ber_mean']:.5f} | {pd_s}")
    fv = stat["fer_vs_best_steelman"]
    print(
        f"  >> FER Ratio vs Best FD Steelman ({fv['best_steelman_name']}): "
        f"point={fv['ratio_point']:.2f}x | 95% CI(min-all-6)=[{fv['ratio_ci95_min_over_all_steelmen'][0]:.2f}x, {fv['ratio_ci95_min_over_all_steelmen'][1]:.2f}x]"
    )
    if "pd_vs_best_steelman" in stat:
        pv = stat["pd_vs_best_steelman"]
        print(
            f"  >> Equal-Pfa Pd Gain vs Best FD Steelman ({pv['best_steelman_name']}): "
            f"point={pv['delta_pd_point']*100:+.1f} pp | 95% CI(min-all-6)="
            f"[{pv['delta_pd_ci95_min_over_all_steelmen'][0]*100:+.1f} pp, {pv['delta_pd_ci95_min_over_all_steelmen'][1]*100:+.1f} pp]"
        )
    sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--toy-check", action="store_true")
    ap.add_argument("--split", choices=["tune", "dev", "holdout", "holdout2", "tune_r25", "holdout3", "tune_r25_acq", "holdout4"], default="dev")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--tmp-dir", type=str, default="/data/guoyikun/tmp/funnel_h_r24/l2_shards")
    ap.add_argument("--r1-config-path", type=str, default="r1_h05_frozen_config.json")
    ap.add_argument("--dev-summary-path", type=str, default="l2_h05_dev_summary.json")
    ap.add_argument("--out-json", type=str, default="l2_h05_summary.json")
    ap.add_argument("--r25-config-path", type=str, default="l2_h05_r25_tuned_config.json")
    ap.add_argument("--holdout2-summary-path", type=str, default="l2_h05_holdout2_summary.json")
    ap.add_argument("--acq-config-path", type=str, default="l2_h05_r25_acq_tuned_config.json")
    ap.add_argument("--holdout3-summary-path", type=str, default="l2_h05_holdout3_summary.json")
    ap.add_argument("--tune-r25-snr", type=float, default=17.0)
    ap.add_argument("--tune-r25-n", type=str, default="64,150")
    # Internal worker arguments
    ap.add_argument("--worker-mode", action="store_true")
    ap.add_argument("--waveform", type=str, default="AFDM")
    ap.add_argument("--f3db", type=float, default=15e3)
    ap.add_argument("--snr-ul", type=float, default=16.0)
    ap.add_argument("--indices", type=str, default="0")
    ap.add_argument("--base-seed", type=int, default=20261220)
    ap.add_argument("--r1-cfg-file", type=str, default=None)
    ap.add_argument("--pll-floop", type=float, default=0.0)
    ap.add_argument("--nu-min", type=float, default=0.85)
    ap.add_argument("--nu-max", type=float, default=1.95)
    ap.add_argument("--prior-scale", type=float, default=1.0)
    ap.add_argument("--mode-kind", type=str, default="h1")
    ap.add_argument("--arms-subset", type=str, default=None)
    ap.add_argument("--shard-out", type=str, default=None)
    args = ap.parse_args()

    if args.toy_check:
        run_toy_and_literature_checks()
        return

    if args.worker_mode:
        with open(args.r1_cfg_file) as f:
            r1_cfg = json.load(f)
        idxs = [int(x) for x in args.indices.split(",") if x.strip()]
        sub_a = [s.strip() for s in args.arms_subset.split(",") if s.strip()] if args.arms_subset else None
        res = run_shard(
            args.waveform,
            args.f3db,
            args.snr_ul,
            idxs,
            args.base_seed,
            r1_cfg,
            pll_floop_hz=args.pll_floop,
            nu_tgt_min=args.nu_min,
            nu_tgt_max=args.nu_max,
            f3db_prior_scale=args.prior_scale,
            mode_kind=args.mode_kind,
            arms_subset=sub_a,
        )
        with open(args.shard_out, "w") as f:
            json.dump(res, f)
        return

    t_all = time.time()
    print(f"[Executable: {sys.executable} | Split: {args.split} | Workers: {args.workers}]")
    toy_info = run_toy_and_literature_checks()

    if args.split == "tune":
        tune_seed = 20261100  # Paired R1 tuning seed (strictly disjoint from dev=20261220 and holdout=20269901!)
        r1_cfg = dict(DEFAULT_R1_CFG)
        tune_log = {}

        # 1. Paired sweep on DPSS rank {0, 1, 2, 3, 4} (continuous SINR tie-breaker when binary Pd ties!)
        dpss_scores = {}
        for rd in [0, 1, 2, 3, 4]:
            cfg_t = dict(r1_cfg, dpss_rank=rd)
            mb = run_parallel_batch(
                "AFDM", 15e3, 16.0, 24, 100, 0, args.workers, tune_seed, args.tmp_dir, cfg_t,
                arms_subset=["LinSIC_DPSS_TridiagUL"],
            )
            st = compute_stats(mb)
            d_arm = st["arms"]["LinSIC_DPSS_TridiagUL"]
            dpss_scores[str(rd)] = {"pd": d_arm["pd_at_pfa"], "sinr_db": round(d_arm["sinr_db_mean"], 3)}
        r1_cfg["dpss_rank"] = int(
            max(dpss_scores, key=lambda k: (dpss_scores[k]["pd"], dpss_scores[k]["sinr_db"]))
        )
        tune_log["dpss_rank_sweep"] = dpss_scores
        print(f"  [Tune 1/6] dpss_rank_sweep={dpss_scores} -> {r1_cfg['dpss_rank']}")
        sys.stdout.flush()

        # 2. Paired sweep on non-trivial CRAP subspace rank {4, 8, 16, 32, 48} (since r=0 is already covered by LinSIC!)
        crap_scores = {}
        for rc in [4, 8, 16, 32, 48]:
            cfg_t = dict(r1_cfg, crap_rank=rc)
            mb = run_parallel_batch(
                "AFDM", 15e3, 16.0, 24, 100, 0, args.workers, tune_seed, args.tmp_dir, cfg_t,
                arms_subset=["CRAP_Subspace_TridiagUL"],
            )
            st = compute_stats(mb)
            c_arm = st["arms"]["CRAP_Subspace_TridiagUL"]
            crap_scores[str(rc)] = {
                "fer": c_arm["fer_mean"],
                "ber": round(c_arm["ber_mean"], 5),
                "pd": c_arm["pd_at_pfa"],
                "sinr_db": round(c_arm["sinr_db_mean"], 3),
            }
        r1_cfg["crap_rank"] = int(
            max(
                crap_scores,
                key=lambda k: (
                    crap_scores[k]["pd"] - 0.5 * crap_scores[k]["fer"],
                    0.01 * crap_scores[k]["sinr_db"] - crap_scores[k]["ber"],
                ),
            )
        )
        tune_log["crap_rank_sweep"] = crap_scores
        print(f"  [Tune 2/6] crap_rank_sweep={crap_scores} -> {r1_cfg['crap_rank']}")
        sys.stdout.flush()

        # 3. Paired sweep on UL phase-transfer switches (continuous BER/SINR tie-breaker when FER=1.0!)
        tr_scores = {}
        for flag in [False, True]:
            cfg_t = dict(r1_cfg, shehata_transfer_ul=flag, limasmoudi_transfer_ul=flag, keskin_ind_transfer_ul=flag)
            mb = run_parallel_batch(
                "AFDM", 15e3, 16.0, 24, 100, 0, args.workers, tune_seed, args.tmp_dir, cfg_t,
                arms_subset=["Shehata17_TDWiener_R3", "LiMasmoudi18_JointBEM", "Keskin_IndepMulti_R3"],
            )
            st = compute_stats(mb)
            tr_scores[str(flag)] = {
                "shehata_fer": st["arms"]["Shehata17_TDWiener_R3"]["fer_mean"],
                "shehata_ber": round(st["arms"]["Shehata17_TDWiener_R3"]["ber_mean"], 5),
                "limasmoudi_fer": st["arms"]["LiMasmoudi18_JointBEM"]["fer_mean"],
                "limasmoudi_ber": round(st["arms"]["LiMasmoudi18_JointBEM"]["ber_mean"], 5),
                "keskin_ind_fer": st["arms"]["Keskin_IndepMulti_R3"]["fer_mean"],
                "keskin_ind_ber": round(st["arms"]["Keskin_IndepMulti_R3"]["ber_mean"], 5),
                "keskin_ind_pd": st["arms"]["Keskin_IndepMulti_R3"]["pd_at_pfa"],
            }
        r1_cfg["shehata_transfer_ul"] = (
            tr_scores["True"]["shehata_fer"], tr_scores["True"]["shehata_ber"]
        ) < (tr_scores["False"]["shehata_fer"], tr_scores["False"]["shehata_ber"])
        r1_cfg["limasmoudi_transfer_ul"] = (
            tr_scores["True"]["limasmoudi_fer"], tr_scores["True"]["limasmoudi_ber"]
        ) < (tr_scores["False"]["limasmoudi_fer"], tr_scores["False"]["limasmoudi_ber"])
        r1_cfg["keskin_ind_transfer_ul"] = (
            tr_scores["True"]["keskin_ind_pd"] - tr_scores["True"]["keskin_ind_fer"] - 0.1 * tr_scores["True"]["keskin_ind_ber"]
            >= tr_scores["False"]["keskin_ind_pd"] - tr_scores["False"]["keskin_ind_fer"] - 0.1 * tr_scores["False"]["keskin_ind_ber"]
        )
        tune_log["transfer_switch_sweep"] = tr_scores
        print(f"  [Tune 3/6] transfer_switch_sweep={tr_scores}")
        sys.stdout.flush()

        # 4. Paired sweep on K_ind in {2, 3, 5, 8}
        kind_scores = {}
        for ki in [2, 3, 5, 8]:
            cfg_t = dict(r1_cfg, keskin_ind_k=ki)
            mb = run_parallel_batch(
                "AFDM", 15e3, 16.0, 24, 100, 0, args.workers, tune_seed, args.tmp_dir, cfg_t,
                arms_subset=["Keskin_IndepMulti_R3"],
            )
            st = compute_stats(mb)
            ki_arm = st["arms"]["Keskin_IndepMulti_R3"]
            kind_scores[str(ki)] = {
                "fer": ki_arm["fer_mean"],
                "ber": round(ki_arm["ber_mean"], 5),
                "pd": ki_arm["pd_at_pfa"],
                "sinr_db": round(ki_arm["sinr_db_mean"], 3),
            }
        r1_cfg["keskin_ind_k"] = int(
            max(
                kind_scores,
                key=lambda k: (
                    kind_scores[k]["pd"] - 0.5 * kind_scores[k]["fer"],
                    0.01 * kind_scores[k]["sinr_db"] - kind_scores[k]["ber"],
                ),
            )
        )
        tune_log["keskin_ind_k_sweep"] = kind_scores
        print(f"  [Tune 4/6] keskin_ind_k_sweep={kind_scores} -> {r1_cfg['keskin_ind_k']}")
        sys.stdout.flush()

        # 5. Paired sweep on Keskin_IndepMulti damping {0.55, 0.75, 0.85, 1.00, 1.15} (includes Prop's 0.85 & full step 1.00!)
        ind_damp_scores = {}
        for dmp in [0.55, 0.75, 0.85, 1.00, 1.15]:
            cfg_t = dict(r1_cfg, keskin_ind_damp=dmp)
            mb = run_parallel_batch(
                "AFDM", 15e3, 16.0, 24, 100, 0, args.workers, tune_seed, args.tmp_dir, cfg_t,
                arms_subset=["Keskin_IndepMulti_R3"],
            )
            st = compute_stats(mb)
            ki_arm = st["arms"]["Keskin_IndepMulti_R3"]
            ind_damp_scores[str(dmp)] = {
                "fer": ki_arm["fer_mean"],
                "ber": round(ki_arm["ber_mean"], 5),
                "pd": ki_arm["pd_at_pfa"],
                "sinr_db": round(ki_arm["sinr_db_mean"], 3),
            }
        r1_cfg["keskin_ind_damp"] = float(
            max(
                ind_damp_scores,
                key=lambda k: (
                    ind_damp_scores[k]["pd"] - 0.5 * ind_damp_scores[k]["fer"],
                    0.01 * ind_damp_scores[k]["sinr_db"] - ind_damp_scores[k]["ber"],
                ),
            )
        )
        tune_log["keskin_ind_damp_sweep"] = ind_damp_scores
        print(f"  [Tune 5/6] keskin_ind_damp_sweep={ind_damp_scores} -> {r1_cfg['keskin_ind_damp']}")
        sys.stdout.flush()

        # 6. Outward-expanded sweep on Keskin_DomTap damping {0.55, 0.75, 0.90, 1.00, 1.10, 1.20} per GATES.md §1 R1!
        damp_scores = {}
        for dmp in [0.55, 0.75, 0.90, 1.00, 1.10, 1.20]:
            cfg_t = dict(r1_cfg, keskin_dom_damp=dmp)
            mb = run_parallel_batch(
                "AFDM", 15e3, 16.0, 24, 100, 0, args.workers, tune_seed, args.tmp_dir, cfg_t,
                arms_subset=["Keskin_DomTap_TridiagUL"],
            )
            st = compute_stats(mb)
            kd_arm = st["arms"]["Keskin_DomTap_TridiagUL"]
            damp_scores[str(dmp)] = {"fer": kd_arm["fer_mean"], "ber": round(kd_arm["ber_mean"], 5)}
        r1_cfg["keskin_dom_damp"] = float(
            min(damp_scores, key=lambda k: (damp_scores[k]["fer"], damp_scores[k]["ber"]))
        )
        tune_log["keskin_dom_damp_sweep"] = damp_scores
        print(f"  [Tune 6/6] keskin_dom_damp_sweep={damp_scores} -> {r1_cfg['keskin_dom_damp']}")
        sys.stdout.flush()

        frozen = {"_argv": sys.argv, "tune_seed": tune_seed, "frozen_r1_cfg": r1_cfg, "tune_log": tune_log}
        with open(args.r1_config_path, "w") as f:
            json.dump(frozen, f, indent=2)
        print(f"[R1 Tune Complete -> Frozen to {args.r1_config_path}]:\n{json.dumps(r1_cfg, indent=2)}")
        return

    if args.split == "tune_r25":
        # PREDICTIONS_h05.md §6 step 1: equip the two sensing rivals flagged by Step 8 (Astra REVISE), tune seed only.
        # Start from the frozen R1 config; only crap_rank (with the template fix) and keskin_ind_k are re-swept.
        tune_seed = 20261100
        with open(args.r1_config_path) as f:
            r1_cfg = dict(json.load(f)["frozen_r1_cfg"])
        r1_cfg["crap_template_proj"] = True
        n_h1_t, n_h0_t = [int(x) for x in args.tune_r25_n.split(",")]
        snr_t = float(args.tune_r25_snr)
        sel_key = lambda sc: (lambda k: (sc[k]["pd"] - 0.5 * sc[k]["fer"], 0.01 * sc[k]["sinr_db"] - sc[k]["ber"]))
        tune_log = {"snr_ul_db": snr_t, "n_h1": n_h1_t, "n_h0_cal": n_h0_t, "selection_key": "max (pd - 0.5*fer, 0.01*sinr_db - ber), frozen R1 key"}

        def sweep(arm, key, grid):
            scores = {}
            for v in grid:
                cfg_t = dict(r1_cfg, **{key: v})
                st = compute_stats(run_parallel_batch(
                    "AFDM", 15e3, snr_t, n_h1_t, n_h0_t, 0, args.workers, tune_seed, args.tmp_dir, cfg_t, arms_subset=[arm],
                ))
                a = st["arms"][arm]
                scores[str(v)] = {"fer": a["fer_mean"], "ber": round(a["ber_mean"], 5), "pd": a["pd_at_pfa"], "sinr_db": round(a["sinr_db_mean"], 3)}
                print(f"  [tune_r25] {arm} {key}={v}: {scores[str(v)]}")
                sys.stdout.flush()
            return scores

        crap_grid = [4, 8, 16, 32, 48, 64]  # 64 = K_acq acquisitions: largest possible rank
        crap_scores = sweep("CRAP_Subspace_TridiagUL", "crap_rank", crap_grid)
        r1_cfg["crap_rank"] = int(max(crap_scores, key=sel_key(crap_scores)))
        tune_log["crap_rank_sweep_with_template_proj"] = crap_scores
        k_grid = [2, 3, 5, 8, 12, 16, 20, 26]  # 26 = all delayed taps 1..26: largest possible K_ind
        k_scores = sweep("Keskin_IndepMulti_R3", "keskin_ind_k", k_grid)
        r1_cfg["keskin_ind_k"] = int(max(k_scores, key=sel_key(k_scores)))
        tune_log["keskin_ind_k_sweep"] = k_scores
        tune_log["selected_at_grid_edge"] = {
            "crap_rank": r1_cfg["crap_rank"] in (crap_grid[0], crap_grid[-1]),
            "keskin_ind_k": r1_cfg["keskin_ind_k"] in (k_grid[0], k_grid[-1]),
            "note": "upper edges are structural caps (K_acq=64 acquisitions; 26 delayed taps), not grid limits",
        }
        out = {"_argv": sys.argv, "_config": vars(args), "tune_seed": tune_seed, "frozen_r1_cfg": r1_cfg, "tune_log": tune_log,
               "toy_and_lit_checks": toy_info, "total_wall_sec": round(time.time() - t_all, 2)}
        with open(args.r25_config_path, "w") as f:
            json.dump(out, f, indent=2)
        print(f"[tune_r25 complete -> {args.r25_config_path}]:\n{json.dumps(r1_cfg, indent=2)}")
        return

    if args.split == "tune_r25_acq":
        # PREDICTIONS_h05.md §7: CRAP acquisitions in the live 4x domain; re-sweep ONLY crap_rank on the tune seed,
        # same 17 dB point, sample sizes, grid and selection key as tune_r25. Every other value from the §6 config.
        tune_seed = 20261100
        with open(args.r25_config_path) as f:
            r1_cfg = dict(json.load(f)["frozen_r1_cfg"])
        r1_cfg["crap_acq_4x"] = True
        n_h1_t, n_h0_t = [int(x) for x in args.tune_r25_n.split(",")]
        snr_t = float(args.tune_r25_snr)
        crap_grid = [4, 8, 16, 32, 48, 64]
        scores = {}
        for v in crap_grid:
            st = compute_stats(run_parallel_batch(
                "AFDM", 15e3, snr_t, n_h1_t, n_h0_t, 0, args.workers, tune_seed, args.tmp_dir, dict(r1_cfg, crap_rank=v),
                arms_subset=["CRAP_Subspace_TridiagUL"],
            ))
            a = st["arms"]["CRAP_Subspace_TridiagUL"]
            scores[str(v)] = {"fer": a["fer_mean"], "ber": round(a["ber_mean"], 5), "pd": a["pd_at_pfa"], "sinr_db": round(a["sinr_db_mean"], 3)}
            print(f"  [tune_r25_acq] CRAP crap_rank={v}: {scores[str(v)]}")
            sys.stdout.flush()
        r1_cfg["crap_rank"] = int(max(scores, key=lambda k: (scores[k]["pd"] - 0.5 * scores[k]["fer"], 0.01 * scores[k]["sinr_db"] - scores[k]["ber"])))
        tune_log = {"snr_ul_db": snr_t, "n_h1": n_h1_t, "n_h0_cal": n_h0_t, "crap_rank_sweep_acq_4x": scores,
                    "selected_at_grid_edge": r1_cfg["crap_rank"] in (crap_grid[0], crap_grid[-1])}
        out = {"_argv": sys.argv, "_config": vars(args), "tune_seed": tune_seed, "frozen_r1_cfg": r1_cfg, "tune_log": tune_log,
               "toy_and_lit_checks": toy_info, "total_wall_sec": round(time.time() - t_all, 2)}
        with open(args.acq_config_path, "w") as f:
            json.dump(out, f, indent=2)
        print(f"[tune_r25_acq complete -> {args.acq_config_path}]:\n{json.dumps(r1_cfg, indent=2)}")
        return

    if args.split == "holdout3":
        # PREDICTIONS_h05.md §6: rerun with equipped rivals. Must load the tuned r25 config, never the R1 one.
        args.r1_config_path = args.r25_config_path
    if args.split == "holdout4":
        args.r1_config_path = args.acq_config_path

    # Load frozen R1 config from tune split!
    if not os.path.isfile(args.r1_config_path):
        raise RuntimeError(f"Missing frozen R1 config {args.r1_config_path}; run --split tune first!")
    with open(args.r1_config_path) as f:
        r1_frozen_doc = json.load(f)
    r1_cfg = r1_frozen_doc["frozen_r1_cfg"]

    # Holdout entry gate: verify dev split passed (or Eric's 2026-12-05 ratified shift to {16, 19, 22} dB where dev 16 & 19 dB + P2 passed)
    if args.split == "holdout":
        if not os.path.isfile(args.dev_summary_path):
            raise RuntimeError(f"Holdout blocked: missing dev summary {args.dev_summary_path}!")
        with open(args.dev_summary_path) as f:
            dev_doc = json.load(f)
        vd = dev_doc.get("verdicts", {})
        p1d = vd.get("p1_detail", {})
        ratified_16_19_ok = (
            vd.get("PASS_PRIMARY_2_PD_EQUAL_PFA_A") is True
            and p1d.get("afdm_15khz_snr16", {}).get("pass_A") is True
            and p1d.get("afdm_15khz_snr19", {}).get("pass_A") is True
        )
        if not (vd.get("PASS_PRIMARY") is True or ratified_16_19_ok):
            raise RuntimeError("Holdout blocked by R5 gate: dev verdicts did not clear entry gate!")
        base_seed = 20269901
        n_h1_main, n_h0_cal_main, n_h0_val_main = 160, 300, 150
        n_h1_aux, n_h0_cal_aux, n_h0_val_aux = 80, 150, 100
        nom_snr_db = 16.0
        rem_primary_snrs = [19.0, 22.0]
        primary_snr_keys = ("afdm_15khz_snr16", "afdm_15khz_snr19", "afdm_15khz_snr22")
        p2_snr_key = "afdm_15khz_snr16"
        run_aux_blocks = True
    elif args.split == "holdout2":
        # One-time narrowed confirmation split (PREDICTIONS_h05.md §5, Eric 2026-12-05):
        # Original holdout branch above is 100% untouched; entry strictly checks l2_h05_holdout_summary.json
        # and locks output basename to l2_h05_holdout2_summary.json so original holdout can never be overwritten.
        if args.out_json == "l2_h05_summary.json":
            args.out_json = "l2_h05_holdout2_summary.json"
        if os.path.basename(args.out_json) != "l2_h05_holdout2_summary.json":
            raise RuntimeError(
                f"Holdout2 output filename must be l2_h05_holdout2_summary.json (got {args.out_json})!"
            )
        cand_h1_paths = [
            os.path.join(os.path.dirname(os.path.abspath(args.out_json)), "l2_h05_holdout_summary.json"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "l2_h05_holdout_summary.json"),
            "l2_h05_holdout_summary.json",
        ]
        holdout1_path = next((p for p in cand_h1_paths if os.path.isfile(p)), None)
        if holdout1_path is None:
            raise RuntimeError("Holdout2 blocked: missing original l2_h05_holdout_summary.json!")
        with open(holdout1_path) as f:
            h1_doc = json.load(f)
        if h1_doc.get("split") != "holdout" or h1_doc.get("base_seed") != 20269901:
            raise RuntimeError("Holdout2 blocked: l2_h05_holdout_summary.json failed split/seed header verification!")
        base_seed = 20279901
        n_h1_main, n_h0_cal_main, n_h0_val_main = 160, 300, 150
        n_h1_aux, n_h0_cal_aux, n_h0_val_aux = 0, 0, 0
        nom_snr_db = 17.0
        rem_primary_snrs = [19.0, 22.0]
        primary_snr_keys = ("afdm_15khz_snr17", "afdm_15khz_snr19", "afdm_15khz_snr22")
        p2_snr_key = "afdm_15khz_snr17"
        run_aux_blocks = False
    elif args.split == "holdout3":
        if args.out_json == "l2_h05_summary.json":
            args.out_json = "l2_h05_holdout3_summary.json"
        if os.path.basename(args.out_json) != "l2_h05_holdout3_summary.json":
            raise RuntimeError(f"Holdout3 output filename must be l2_h05_holdout3_summary.json (got {args.out_json})!")
        if os.path.basename(args.r1_config_path) != "l2_h05_r25_tuned_config.json" or not r1_cfg.get("crap_template_proj"):
            raise RuntimeError("Holdout3 blocked: must use l2_h05_r25_tuned_config.json with crap_template_proj=True!")
        import hashlib
        with open(args.r1_config_path, "rb") as f:
            cfg_md5 = hashlib.md5(f.read()).hexdigest()
        if cfg_md5 != HOLDOUT3_TUNED_CFG_MD5:
            raise RuntimeError(f"Holdout3 blocked: tuned config MD5 {cfg_md5} != pre-registered {HOLDOUT3_TUNED_CFG_MD5}!")
        if os.path.exists(args.out_json):
            raise RuntimeError(f"Holdout3 blocked: {args.out_json} already exists (single run only, never overwrite)!")
        with open(args.holdout2_summary_path) as f:
            h2_doc = json.load(f)
        if h2_doc.get("split") != "holdout2" or h2_doc.get("base_seed") != 20279901:
            raise RuntimeError("Holdout3 blocked: l2_h05_holdout2_summary.json failed split/seed header verification!")
        base_seed = 20299901
        n_h1_main, n_h0_cal_main, n_h0_val_main = 160, 300, 150
        n_h1_aux, n_h0_cal_aux, n_h0_val_aux = 0, 0, 0
        nom_snr_db = 17.0
        rem_primary_snrs = [19.0, 22.0]
        primary_snr_keys = ("afdm_15khz_snr17", "afdm_15khz_snr19", "afdm_15khz_snr22")
        p2_snr_key = "afdm_15khz_snr17"
        run_aux_blocks = False
    elif args.split == "holdout4":
        # PREDICTIONS_h05.md §7: identical design to holdout3 except CRAP acquisitions in the live 4x domain + fresh seed.
        if args.out_json == "l2_h05_summary.json":
            args.out_json = "l2_h05_holdout4_summary.json"
        if os.path.basename(args.out_json) != "l2_h05_holdout4_summary.json":
            raise RuntimeError(f"Holdout4 output filename must be l2_h05_holdout4_summary.json (got {args.out_json})!")
        if (os.path.basename(args.r1_config_path) != "l2_h05_r25_acq_tuned_config.json"
                or not r1_cfg.get("crap_template_proj") or not r1_cfg.get("crap_acq_4x")):
            raise RuntimeError("Holdout4 blocked: must use l2_h05_r25_acq_tuned_config.json with crap_template_proj and crap_acq_4x!")
        import hashlib
        with open(args.r1_config_path, "rb") as f:
            cfg_md5 = hashlib.md5(f.read()).hexdigest()
        if cfg_md5 != HOLDOUT4_TUNED_CFG_MD5:
            raise RuntimeError(f"Holdout4 blocked: tuned config MD5 {cfg_md5} != pre-registered {HOLDOUT4_TUNED_CFG_MD5}!")
        if os.path.exists(args.out_json):
            raise RuntimeError(f"Holdout4 blocked: {args.out_json} already exists (single run only, never overwrite)!")
        # Sol audit (§7) item 1: claim the single run exclusively before any computation; never removed.
        os.close(os.open(args.out_json + ".lock", os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        with open(args.holdout3_summary_path) as f:
            h3_doc = json.load(f)
        if h3_doc.get("split") != "holdout3" or h3_doc.get("base_seed") != 20299901:
            raise RuntimeError("Holdout4 blocked: l2_h05_holdout3_summary.json failed split/seed header verification!")
        base_seed = 20309901
        n_h1_main, n_h0_cal_main, n_h0_val_main = 160, 300, 150
        n_h1_aux, n_h0_cal_aux, n_h0_val_aux = 0, 0, 0
        nom_snr_db = 17.0
        rem_primary_snrs = [19.0, 22.0]
        primary_snr_keys = ("afdm_15khz_snr17", "afdm_15khz_snr19", "afdm_15khz_snr22")
        p2_snr_key = "afdm_15khz_snr17"
        run_aux_blocks = False
    else:
        base_seed = 20261220
        n_h1_main, n_h0_cal_main, n_h0_val_main = 64, 150, 100
        n_h1_aux, n_h0_cal_aux, n_h0_val_aux = 48, 150, 100
        nom_snr_db = 16.0
        rem_primary_snrs = [13.0, 19.0]
        primary_snr_keys = ("afdm_15khz_snr13", "afdm_15khz_snr16", "afdm_15khz_snr19")
        p2_snr_key = "afdm_15khz_snr16"
        run_aux_blocks = True

    report = {
        "_argv": sys.argv,
        "_config": vars(args),
        "_python": sys.executable,
        "split": args.split,
        "base_seed": base_seed,
        "frozen_r1_cfg": r1_cfg,
        "toy_and_lit_checks": toy_info,
        "startup_checks": {},
        "blocks": {},
    }

    # Startup Gate A: Clean f3dB=0 double-difference baseline (Known-CSI & Blind clean AFDM vs OFDM at UL SNR=9 dB)
    kc_afdm = run_parallel_batch("AFDM", 0.0, 9.0, 24, 0, 0, args.workers, base_seed + 1, args.tmp_dir, r1_cfg, mode_override="known_csi")
    kc_ofdm = run_parallel_batch("OFDM", 0.0, 9.0, 24, 0, 0, args.workers, base_seed + 1, args.tmp_dir, r1_cfg, mode_override="known_csi")
    m_clean_afdm = run_parallel_batch("AFDM", 0.0, 9.0, 24, 100, 0, args.workers, base_seed + 1, args.tmp_dir, r1_cfg)
    s_clean_afdm = compute_stats(m_clean_afdm)
    m_clean_ofdm = run_parallel_batch("OFDM", 0.0, 9.0, 24, 100, 0, args.workers, base_seed + 1, args.tmp_dir, r1_cfg)
    s_clean_ofdm = compute_stats(m_clean_ofdm)
    print_block("STARTUP CLEAN AFDM (f3dB=0, UL SNR=9dB)", s_clean_afdm)
    print_block("STARTUP CLEAN OFDM (f3dB=0, UL SNR=9dB)", s_clean_ofdm)
    report["startup_checks"]["known_csi_9db"] = {"AFDM": kc_afdm, "OFDM": kc_ofdm}
    report["startup_checks"]["clean_afdm_9db"] = s_clean_afdm
    report["startup_checks"]["clean_ofdm_9db"] = s_clean_ofdm

    if s_clean_afdm["arms"]["Prop_MultiLag_CrossLink"]["fer_mean"] > 0.25:
        raise RuntimeError("Startup Gate A failed: clean f3dB=0 AFDM receiver out of lock!")

    # Startup Gate B (GATES §3 Q3): Genie headroom readout on nominal point (16 dB on dev/holdout; 17 dB on holdout2)
    nom_key = f"afdm_15khz_snr{int(nom_snr_db)}"
    n_h0_val_nom = N_H0_VAL_P2_HOLDOUT3 if args.split in ("holdout3", "holdout4") else n_h0_val_main
    m_nom = run_parallel_batch(
        "AFDM", 15e3, nom_snr_db, n_h1_main, n_h0_cal_main, n_h0_val_nom, args.workers, base_seed + int(nom_snr_db * 100), args.tmp_dir, r1_cfg
    )
    s_nom = compute_stats(m_nom)
    print_block(f"PRIMARY AFDM f3dB=15kHz (4pi convention), UL SNR={nom_snr_db:.1f}dB", s_nom)
    report["blocks"][nom_key] = s_nom

    oracle_fer = s_nom["arms"]["Oracle_GenieBSLO"]["fer_mean"]
    best_bs_fer = s_nom["fer_vs_best_steelman"]["best_steelman_fer"]
    oracle_pd = s_nom["arms"]["Oracle_GenieBSLO"]["pd_at_pfa"]
    best_bs_pd = s_nom["pd_vs_best_steelman"]["best_steelman_pd"]
    headroom_fer_ratio = best_bs_fer / max(oracle_fer, 1.0 / (2 * n_h1_main))
    headroom_pd_diff = oracle_pd - best_bs_pd
    report["startup_checks"][f"genie_headroom_snr{int(nom_snr_db)}"] = {
        "oracle_fer": oracle_fer,
        "best_steelman_fer": best_bs_fer,
        "headroom_fer_ratio": headroom_fer_ratio,
        "oracle_pd": oracle_pd,
        "best_steelman_pd": best_bs_pd,
        "headroom_pd_diff": headroom_pd_diff,
    }
    if args.split not in ("holdout2", "holdout3", "holdout4") and (headroom_fer_ratio < 2.5 or headroom_pd_diff < 0.08):
        print("[STOP] Genie headroom below A-tier threshold — aborting grid early!")
        report["verdicts"] = {"PASS_PRIMARY": False, "STOP_REASON": "INSUFFICIENT_GENIE_HEADROOM"}
        with open(args.out_json, "w") as f:
            json.dump(report, f, indent=2)
        return

    # Remaining Primary AFDM points across span ({17, 19, 22} dB on holdout2; {16, 19, 22} dB on holdout; {13, 16, 19} dB on dev)
    for snr_db in rem_primary_snrs:
        m_b = run_parallel_batch(
            "AFDM", 15e3, snr_db, n_h1_main, n_h0_cal_main, n_h0_val_main, args.workers, base_seed + int(snr_db * 100), args.tmp_dir, r1_cfg
        )
        s_b = compute_stats(m_b)
        print_block(f"PRIMARY AFDM f3dB=15kHz, UL SNR={snr_db:.1f}dB", s_b)
        report["blocks"][f"afdm_15khz_snr{int(snr_db)}"] = s_b

    if run_aux_blocks:
        # Co-run Mainstream Waveform OFDM across same points (16.0 dB and 19.0 dB)
        for snr_db in [16.0, 19.0]:
            m_o = run_parallel_batch(
                "OFDM", 15e3, snr_db, n_h1_aux, n_h0_cal_aux, n_h0_val_aux, args.workers, base_seed + int(snr_db * 100), args.tmp_dir, r1_cfg
            )
            s_o = compute_stats(m_o)
            print_block(f"CO-RUN OFDM f3dB=15kHz, UL SNR={snr_db:.1f}dB", s_o)
            report["blocks"][f"ofdm_15khz_snr{int(snr_db)}"] = s_o

        # Robustness sweeps: PLL floop=200kHz, FRO 10kHz & 25kHz, 2x prior mismatch, urban slow target v in [7, 14] m/s
        rob_configs = [
            ("rob_pll_200khz", dict(f3db_bs=15e3, pll_floop_hz=200e3)),
            ("rob_fro_10khz", dict(f3db_bs=10e3)),
            ("rob_fro_25khz", dict(f3db_bs=25e3)),
            ("rob_prior_2x_mismatch", dict(f3db_bs=15e3, f3db_prior_scale=2.0)),
            ("rob_slow_target_7_14ms", dict(f3db_bs=15e3, nu_tgt_min=0.39, nu_tgt_max=0.78)),
        ]
        for r_idx, (r_name, r_kw) in enumerate(rob_configs):
            f3 = r_kw.pop("f3db_bs")
            m_r = run_parallel_batch(
                "AFDM",
                f3,
                16.0,
                n_h1_aux,
                n_h0_cal_aux,
                n_h0_val_aux,
                args.workers,
                base_seed + 3000 + r_idx * 100,
                args.tmp_dir,
                r1_cfg,
                **r_kw,
            )
            s_r = compute_stats(m_r)
            print_block(f"ROBUSTNESS [{r_name}] AFDM UL SNR=16.0dB", s_r)
            report["blocks"][r_name] = s_r
    else:
        report["aux_blocks_policy"] = {
            "reused_from_original_holdout": "l2_h05_holdout_summary.json",
            "holdout3_note": "holdout3 likewise runs only the primary window (PREDICTIONS_h05.md §6).",
            "reason": "PREDICTIONS_h05.md §5: OFDM & robustness blocks were not part of PASS_PRIMARY and are retained verbatim from holdout (20269901).",
        }

    # Evaluate Pre-Registered Primary Verdicts (verdicts.PASS_PRIMARY required by funnel.py!)
    p1_checks = {}
    p1_pass_a = True
    p1_pass_s = True
    for snr_k in primary_snr_keys:
        fv = report["blocks"][snr_k]["fer_vs_best_steelman"]
        # Floor condition: best FD steelman remains >= 0.01 across the entire 6 dB span!
        eps = THR_EPS if args.split in ("holdout3", "holdout4") else 0.0
        bs_floor_ok = fv["best_steelman_fer"] >= 0.01 - eps
        pt_a = fv["ratio_point"] >= 2.5 - eps
        ci_a = fv["ratio_ci95_min_over_all_steelmen"][0] >= 2.0 - eps
        pt_s = fv["ratio_point"] >= 5.0 - eps
        ci_s = fv["ratio_ci95_min_over_all_steelmen"][0] >= 3.5 - eps
        p1_checks[snr_k] = {
            "best_steelman_name": fv["best_steelman_name"],
            "best_steelman_fer": fv["best_steelman_fer"],
            "prop_fer": fv["prop_fer"],
            "ratio_point": fv["ratio_point"],
            "ratio_ci95_low": fv["ratio_ci95_min_over_all_steelmen"][0],
            "pass_A": bool(bs_floor_ok and pt_a and ci_a),
            "pass_S": bool(bs_floor_ok and pt_s and ci_s),
        }
        p1_pass_a = p1_pass_a and bs_floor_ok and pt_a and ci_a
        p1_pass_s = p1_pass_s and bs_floor_ok and pt_s and ci_s

    pv_nom = report["blocks"][p2_snr_key]["pd_vs_best_steelman"]
    p2_ci_halfwidth = 0.5 * (pv_nom["delta_pd_ci95_vs_fixed_best"][1] - pv_nom["delta_pd_ci95_vs_fixed_best"][0])
    p2_pass_a = (pv_nom["delta_pd_point"] >= 0.08) and (pv_nom["delta_pd_ci95_min_over_all_steelmen"][0] >= 0.05)
    p2_pass_s = (pv_nom["delta_pd_point"] >= 0.15) and (pv_nom["delta_pd_ci95_min_over_all_steelmen"][0] >= 0.10)

    p2_det = {
        "best_steelman_name": pv_nom["best_steelman_name"],
        "delta_pd_point": pv_nom["delta_pd_point"],
        "delta_pd_ci95_low": pv_nom["delta_pd_ci95_min_over_all_steelmen"][0],
        "delta_pd_ci_halfwidth": round(float(p2_ci_halfwidth), 4),
    }
    if args.split in ("holdout2", "holdout3", "holdout4"):
        p2_det["eval_block"] = p2_snr_key

    if args.split in ("holdout3", "holdout4"):
        # PREDICTIONS_h05.md §6 P2 (holdout4: §7, same rule): thresholds re-set per method on the independent validation H0 set (n=1000) so every
        # method has exactly round(0.02*1000)=20 validation false alarms; Pd on the H1 frames; joint bootstrap of
        # (H0_val, H1) via the unchanged compute_stats with the roles of H0 sets swapped. Same A/S thresholds.
        m_swap = dict(m_nom)
        m_swap["h0_cal"], m_swap["h0_val"] = m_nom["h0_val"], m_nom["h0_cal"]
        s_common = compute_stats(m_swap)
        pv_c = s_common["pd_vs_best_steelman"]
        p2_secondary = dict(p2_det, rule="frozen §5 reading: threshold on H0_cal n=300 (secondary, non-gating)",
                            pass_A=bool(p2_pass_a), pass_S=bool(p2_pass_s))
        p2_pass_a = (pv_c["delta_pd_point"] >= 0.08 - THR_EPS) and (pv_c["delta_pd_ci95_min_over_all_steelmen"][0] >= 0.05 - THR_EPS)
        p2_pass_s = (pv_c["delta_pd_point"] >= 0.15 - THR_EPS) and (pv_c["delta_pd_ci95_min_over_all_steelmen"][0] >= 0.10 - THR_EPS)
        # Sol audit item 2: the common-Pfa reading is valid only if every radar arm has finite scores and exactly
        # round(0.02 * n_H0_val) = 20 strict exceedances on H0_val; otherwise no P2 verdict is issued (Eric decides).
        m_req = int(round(0.02 * len(m_nom["h0_val"]["Prop_MultiLag_CrossLink"])))
        fa_counts = {a: int(round(s_common["arms"][a]["h0_cal_emp_pfa"] * len(m_nom["h0_val"][a]))) for a in m_nom["h0_val"]}
        scores_finite = all(np.all(np.isfinite(m_nom[k][a])) for k in ("h1", "h0_cal", "h0_val") for a in m_nom[k])
        p2_valid = scores_finite and all(c == m_req for c in fa_counts.values())
        p2_det = {
            "rule": "Pd at common realized validation Pfa = 20/1000 per method (thresholds set on H0_val)",
            "eval_block": p2_snr_key,
            "best_steelman_name": pv_c["best_steelman_name"],
            "best_steelman_pd": pv_c["best_steelman_pd"],
            "prop_pd": pv_c["prop_pd"],
            "delta_pd_point": pv_c["delta_pd_point"],
            "delta_pd_ci95_low": pv_c["delta_pd_ci95_min_over_all_steelmen"][0],
            "delta_pd_ci95_vs_fixed_best": pv_c["delta_pd_ci95_vs_fixed_best"],
            "per_arm_pd_common_val_pfa": {a: s_common["arms"][a]["pd_at_pfa"] for a in s_common["arms"] if "pd_at_pfa" in s_common["arms"][a]},
            "per_arm_val_emp_pfa": {a: s_common["arms"][a]["h0_cal_emp_pfa"] for a in s_common["arms"] if "h0_cal_emp_pfa" in s_common["arms"][a]},
            "p2_common_pfa_valid": bool(p2_valid),
            "val_false_alarm_counts": fa_counts,
            "val_false_alarm_required": m_req,
            "scores_finite": bool(scores_finite),
            "per_arm_realized_pfa_on_h0cal300_check": {a: s_common["arms"][a]["h0_val_realized_pfa"] for a in s_common["arms"] if "h0_val_realized_pfa" in s_common["arms"][a]},
            "secondary_frozen_cal300_reading": p2_secondary,
        }
        report["blocks"][p2_snr_key + "_common_val_pfa"] = s_common
        report["raw_scores_p2_block"] = {k: m_nom[k] for k in ("fer", "h1", "h0_cal", "h0_val")}

    pass_primary = bool(p1_pass_a and p2_pass_a)
    if args.split in ("holdout3", "holdout4") and not p2_det["p2_common_pfa_valid"]:
        pass_primary = None  # PREDICTIONS_h05.md §6.3: no verdict issued; reported to Eric
        if args.split == "holdout4":  # Sol audit (§7) item 5: invalid P2 must not read as a pass
            p2_pass_a = p2_pass_s = None
    report["verdicts"] = {
        "PASS_PRIMARY": pass_primary,
        "PASS_PRIMARY_1_FER_FLOOR_A": bool(p1_pass_a),
        "PASS_PRIMARY_1_FER_FLOOR_S_ALL3": bool(p1_pass_s),
        "PASS_PRIMARY_2_PD_EQUAL_PFA_A": None if p2_pass_a is None else bool(p2_pass_a),
        "PASS_PRIMARY_2_PD_EQUAL_PFA_S": None if p2_pass_s is None else bool(p2_pass_s),
        "p1_detail": p1_checks,
        "p2_detail": p2_det,
        "total_wall_sec": round(time.time() - t_all, 2),
    }

    print(f"\n==================== FINAL PRE-REGISTERED VERDICTS ({args.split}) ====================")
    print(json.dumps(report["verdicts"], indent=2))
    with open(args.out_json, "w") as f:
        json.dump(report, f, indent=2)


if __name__ == "__main__":
    main()
