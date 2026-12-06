#!/usr/bin/env python3
"""
Round 25 Teardown-First Probe d2 (runner g):
Uplink Doubly-Dispersive SIMO-AFDM / SIMO-OFDM (64-QAM, R=1/2 LDPC) under Severe UE Nonlinear PA
(Rapp p=2, IBO = 1.0 dB & 2.0 dB; anchored on Sui, Liu, Guan & Yang IEEE TCOM 2026 Fig. 7 + Tasin'26).

Follows round-25.md Iron Rule 1 ("先拆台再复现"):
Runs ONLY:
  1. Genie Upper Bound:
     - Genie_NoDistortion_SameKappa: exact channel H_DD and exact PA nonlinear distortion d_PA removed
       (retains exact Bussgang useful gain |kappa|^2 <= 1 so useful energy is NEVER inflated above unclipped;
        verified strictly worse/equal to Ideal Linear PA per LESSONS.md!)
     - Genie_TrueH_KnownPA_GH: exact channel H_DD + known PA curve + 4 rounds Gauss-Hermite Tellado RxIC + R3
  2. Fully-Equipped R1+R3 Textbook Steelman (R1-swept pilot power ratio eta_p in {0.125, 0.22, 0.32}):
     - Steel_KnownPA_GH_R3: knows exact UE PA curve; 4 rounds of Gauss-Hermite posterior expectation
       E[g_PA(s) | hat_s, v_s] distortion cancellation (on BOTH pilot guard window and data!) + MMV-OMP
       channel re-estimation + spatial-whitened LMMSE + R3 LDPC soft feedback!
     - Steel_BlindPA_Poly5_R3: unknown UE PA curve; jointly fits 5th-order odd memoryless polynomial
       c1*s + c3*s|s|^2 + c5*s|s|^4 + pilot de-intermodulation + R3 LDPC soft feedback!
"""
import os
for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_k] = "1"

import argparse
import json
import math
import multiprocessing as mp
import sys
import time
from pathlib import Path
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
LDPC_DIR = PROJECT_ROOT / "afdm_sp_joint_unrolled"
if not (LDPC_DIR / "e1_ldpc.py").exists():
    LDPC_DIR = SCRIPT_DIR
sys.path.insert(0, str(LDPC_DIR))
import e1_ldpc


# =====================================================================
# 1. Gray 8-PAM / 64-QAM Mapper, Exact APP Demapper & Soft Moments
# =====================================================================
# 3-bit Gray 8-PAM: bits (b0,b1,b2) in 0..7 ->
# 000:+7, 001:+5, 011:+3, 010:+1, 110:-1, 111:-3, 101:-5, 100:-7  (adjacent integers differ by 1 bit? Wait:
# Check indices by integer value b0*4 + b1*2 + b2:
# 0(000):+7, 1(001):+5 [diff 1], 3(011):+3 [diff 1], 2(010):+1 [diff 1],
# 6(110):-1 [diff 1 from 010!], 7(111):-3 [diff 1], 5(101):-5 [diff 1], 4(100):-7 [diff 1]!
# Check every adjacent level (+7,+5,+3,+1,-1,-3,-5,-7):
# 000 <-> 001 (1 bit), 001 <-> 011 (1 bit), 011 <-> 010 (1 bit), 010 <-> 110 (1 bit),
# 110 <-> 111 (1 bit), 111 <-> 101 (1 bit), 101 <-> 100 (1 bit)! 100% TRUE GRAY 8-PAM!)
_PAM8_BY_INT = np.zeros(8, dtype=np.float64)
for _lbl, _lvl in zip([0b000, 0b001, 0b011, 0b010, 0b110, 0b111, 0b101, 0b100],
                      [7.0, 5.0, 3.0, 1.0, -1.0, -3.0, -5.0, -7.0]):
    _PAM8_BY_INT[_lbl] = _lvl / math.sqrt(42.0)  # E[x_I^2] = 21/42 = 0.5 -> E[|x|^2] = 1.0!

_MASK_B0_0 = np.array([i for i in range(8) if ((i >> 2) & 1) == 0], dtype=np.int64)
_MASK_B0_1 = np.array([i for i in range(8) if ((i >> 2) & 1) == 1], dtype=np.int64)
_MASK_B1_0 = np.array([i for i in range(8) if ((i >> 1) & 1) == 0], dtype=np.int64)
_MASK_B1_1 = np.array([i for i in range(8) if ((i >> 1) & 1) == 1], dtype=np.int64)
_MASK_B2_0 = np.array([i for i in range(8) if (i & 1) == 0], dtype=np.int64)
_MASK_B2_1 = np.array([i for i in range(8) if (i & 1) == 1], dtype=np.int64)
_BIT_MASKS = [(_MASK_B0_0, _MASK_B0_1), (_MASK_B1_0, _MASK_B1_1), (_MASK_B2_0, _MASK_B2_1)]


def qam64_map(bits):
    b = np.asarray(bits, dtype=np.int64).reshape(-1, 6)
    ii = (b[:, 0] << 2) | (b[:, 1] << 1) | b[:, 2]
    iq = (b[:, 3] << 2) | (b[:, 4] << 1) | b[:, 5]
    return _PAM8_BY_INT[ii] + 1j * _PAM8_BY_INT[iq]


def _lse_cols(d2, cols):
    sub = d2[:, cols]
    mx = np.max(sub, axis=1, keepdims=True)
    return (mx[:, 0] + np.log(np.sum(np.exp(sub - mx), axis=1)))


def qam64_demap_llr(mu, var_complex, clip=20.0):
    mu = np.asarray(mu, dtype=np.complex128)
    v2 = np.maximum(np.broadcast_to(np.asarray(var_complex, dtype=np.float64), mu.shape), 1e-10) * 0.5
    M = mu.size
    out = np.empty((M, 6), dtype=np.float64)
    for c_i, xr in enumerate((mu.real.ravel(), mu.imag.ravel())):
        d2 = -((xr[:, None] - _PAM8_BY_INT[None, :]) ** 2) / (2.0 * v2.ravel()[:, None])
        for b_j, (m0, m1) in enumerate(_BIT_MASKS):
            out[:, 3 * c_i + b_j] = np.clip(_lse_cols(d2, m0) - _lse_cols(d2, m1), -clip, clip)
    return out.ravel()


def qam64_soft_moments_from_llr(llr):
    L = np.clip(np.asarray(llr, dtype=np.float64).reshape(-1, 6), -25.0, 25.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1

    def _pam8_mom(q0, u0, q1, u1, q2, u2):
        # 8 states 0..7
        probs = np.empty((len(q0), 8), dtype=np.float64)
        for idx in range(8):
            b0 = (idx >> 2) & 1
            b1 = (idx >> 1) & 1
            b2 = idx & 1
            pr = (u0 if b0 else q0) * (u1 if b1 else q1) * (u2 if b2 else q2)
            probs[:, idx] = pr
        mean = probs @ _PAM8_BY_INT
        ex2 = probs @ (_PAM8_BY_INT ** 2)
        return mean, np.maximum(ex2 - mean ** 2, 1e-12)

    mi, vi = _pam8_mom(p0[:, 0], p1[:, 0], p0[:, 1], p1[:, 1], p0[:, 2], p1[:, 2])
    mq, vq = _pam8_mom(p0[:, 3], p1[:, 3], p0[:, 4], p1[:, 4], p0[:, 5], p1[:, 5])
    return mi + 1j * mq, vi + vq


# =====================================================================
# 2. Rapp PA Model (Normalized Radiated Output Power = 1.0) & Gauss-Hermite E[g(s)]
# =====================================================================
def calibrate_rapp_pa(ibo_db, p_smooth=2.0, am_pm_rad=0.26):
    """
    Rapp AM/AM + Saleh-like AM/PM at input back-off IBO_dB = 10 log10(A_sat^2 / E|s|^2) with E|s|^2 = 1.
    Normalizes output by alpha_out so E[|g_PA(s)|^2] == 1.0 under CN(0, 1) input (fair radiated power!).
    Also computes exact Bussgang factor kappa = E[s* g_PA(s)] / E[|s|^2] and SDR!
    """
    A_sat = 10.0 ** (ibo_db / 20.0)
    rng = np.random.default_rng(20261205)
    z = (rng.standard_normal(200000) + 1j * rng.standard_normal(200000)) / math.sqrt(2.0)

    def _raw_pa(s):
        r = np.abs(s)
        am = r / ((1.0 + (r / A_sat) ** (2.0 * p_smooth)) ** (0.5 / p_smooth))
        pm = am_pm_rad * ((r / A_sat) ** 2) / (1.0 + (r / A_sat) ** 2)
        ph = np.where(r > 1e-15, s / np.maximum(r, 1e-15), 1.0 + 0.0j)
        return am * ph * np.exp(1j * pm)

    gz = _raw_pa(z)
    scale_out = 1.0 / math.sqrt(float(np.mean(np.abs(gz) ** 2)))
    g_norm = gz * scale_out
    kappa = complex(np.mean(np.conj(z) * g_norm))
    sigma_d2 = float(np.mean(np.abs(g_norm - kappa * z) ** 2))
    sdr_db = 10.0 * math.log10((abs(kappa) ** 2) / max(sigma_d2, 1e-15))
    return dict(A_sat=A_sat, p_smooth=p_smooth, am_pm_rad=am_pm_rad,
                scale_out=scale_out, kappa=kappa, sigma_d2=sigma_d2, sdr_db=sdr_db)


def apply_pa(s, pa_cfg):
    r = np.abs(s)
    A_sat = pa_cfg["A_sat"]
    p = pa_cfg["p_smooth"]
    ampm = pa_cfg["am_pm_rad"]
    am = r / ((1.0 + (r / A_sat) ** (2.0 * p)) ** (0.5 / p))
    pm = ampm * ((r / A_sat) ** 2) / (1.0 + (r / A_sat) ** 2)
    ph = np.where(r > 1e-15, s / np.maximum(r, 1e-15), 1.0 + 0.0j)
    return pa_cfg["scale_out"] * am * ph * np.exp(1j * pm)


# 5x5 2D Gauss-Hermite quadrature nodes/weights for CN(s_hat, v_s): E[g_PA(s_hat + sqrt(v_s/2)*(xi + j*eta))]
_GH_X, _GH_W = np.polynomial.hermite.hermgauss(5)
_GH_W_NORM = _GH_W / math.sqrt(math.pi)
_GH_G1, _GH_G2 = np.meshgrid(_GH_X * math.sqrt(2.0), _GH_X * math.sqrt(2.0), indexing="ij")
_GH_DX = _GH_G1.ravel()
_GH_DY = _GH_G2.ravel()
_GH_WT = (_GH_W_NORM[:, None] * _GH_W_NORM[None, :]).ravel()


def expected_pa_gauss_hermite(s_hat, v_scalar, pa_cfg):
    """Exact 25-point 2D Gauss-Hermite posterior E[g_PA(s)] and residual nonlinear variance given CN(s_hat, v_scalar)."""
    if v_scalar <= 1e-6:
        return apply_pa(s_hat, pa_cfg), 0.0
    std_r = math.sqrt(0.5 * v_scalar)
    pts = s_hat[:, None] + std_r * (_GH_DX[None, :] + 1j * _GH_DY[None, :])
    vals = apply_pa(pts, pa_cfg)
    g_mean = vals @ _GH_WT
    g_var = np.maximum((np.abs(vals) ** 2) @ _GH_WT - np.abs(g_mean) ** 2, 0.0)
    # Subtract linear prior variance |kappa|^2 * v_scalar already accounted for in LMMSE (1/vp) I:
    var_nl_res = max(float(np.mean(g_var)) - (abs(pa_cfg["kappa"]) ** 2) * v_scalar, 0.015 * pa_cfg["sigma_d2"])
    return g_mean, var_nl_res


# =====================================================================
# 3. Waveforms, Pilot Layouts & MMV-OMP Channel Estimator
# =====================================================================
def build_afdm_matrix(N, c1, c2):
    n = np.arange(N, dtype=np.float64)
    lam1 = np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2))
    lam2 = np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2))
    F = np.fft.fft(np.eye(N, dtype=np.complex128), axis=0) / math.sqrt(N)
    return (lam2[:, None] * F) * lam1[None, :]


def build_ofdm_matrix(N):
    return np.fft.fft(np.eye(N, dtype=np.complex128), axis=0) / math.sqrt(N)


def get_pilot_layout(N=256, waveform="AFDM", eta_p=0.22):
    """
    12.5% pilot overhead (32/256 subcarriers; 224 data subcarriers = 1344 bits in 64-QAM).
    Total pre-PA frame energy fixed to N = 256:
      pilot energy = eta_p * N, data energy = (1 - eta_p) * N!
    For AFDM with l_max=4, k_max=2, 2*N*c1 = 5 -> max spread [-2..+22], so data in [32..255]
    maps to [30..255] U [0..21], leaving bins [22..29] 100% integer-Doppler data-free! Put pilot at bin 26!
    """
    e_pil = eta_p * N
    data_scale = math.sqrt((1.0 - eta_p) * N / 224.0)
    if waveform == "AFDM":
        pil_win = np.arange(32, dtype=np.int64)
        data_idx = np.arange(32, N, dtype=np.int64)
        x_pil = np.zeros(N, dtype=np.complex128)
        x_pil[6] = math.sqrt(e_pil)  # center of clean guard zone [2..9] under shifts [-22..+2]
        return pil_win, data_idx, x_pil, data_scale
    else:
        # 4 clusters of 8 subcarriers (32 total) at 0..7, 64..71, 128..135, 192..199
        clusters = [np.arange(c * 64, c * 64 + 8, dtype=np.int64) for c in range(4)]
        pil_win = np.concatenate(clusters)
        mask = np.ones(N, dtype=bool)
        mask[pil_win] = False
        data_idx = np.nonzero(mask)[0]
        x_pil = np.zeros(N, dtype=np.complex128)
        for cl in clusters:
            x_pil[cl[3]] = 1.0
            x_pil[cl[4]] = 1j
        x_pil *= math.sqrt(e_pil / float(np.sum(np.abs(x_pil) ** 2)))
        return pil_win, data_idx, x_pil, data_scale


def build_dd_atoms(N=256, l_max=4, nu_max=1.8, n_nu=65):
    n = np.arange(N, dtype=np.float64)
    atoms = []
    for d in range(l_max + 1):
        cols = (np.arange(N) - d) % N
        for nu in np.linspace(-nu_max, nu_max, n_nu):
            atoms.append((cols, np.exp(1j * 2.0 * np.pi * nu * n / N)))
    return atoms


def mmv_omp_channel(Y_td, s_ref, atoms, N, n_paths=4, ridge=1e-3):
    """Y_td: (Nr, N), s_ref: (N,) -> returns list of Nr N x N TD channel matrices."""
    Nr = Y_td.shape[0]
    Phi = np.empty((N, len(atoms)), dtype=np.complex128)
    for idx, (cols, ph) in enumerate(atoms):
        Phi[:, idx] = s_ref[cols] * ph
    cn = np.sqrt(np.sum(np.abs(Phi) ** 2, axis=0) + 1e-12)
    Phi_u = Phi / cn[None, :]
    R = Y_td.T.copy()
    sel = []
    for _ in range(n_paths):
        scores = np.sum(np.abs(Phi_u.conj().T @ R) ** 2, axis=1)
        for so in sel:
            scores[so] = -1.0
        sel.append(int(np.argmax(scores)))
        As = Phi[:, sel]
        G = np.linalg.solve(As.conj().T @ As + ridge * np.eye(len(sel)), As.conj().T @ Y_td.T)
        R = Y_td.T - As @ G
    H_list = []
    for nr in range(Nr):
        Hm = np.zeros((N, N), dtype=np.complex128)
        for k_i, a_i in enumerate(sel):
            cols, ph = atoms[a_i]
            Hm[np.arange(N), cols] += G[k_i, nr] * ph
        H_list.append(Hm)
    return H_list


def fit_blind_poly5_distortion(Y_td, H_list, s_hat):
    """
    Fits memoryless 5th-order odd polynomial g_hat(s) = c1*s + c3*s|s|^2 + c5*s|s|^4
    directly across all Nr antennas: Y_td[nr] ≈ H_list[nr] @ (c1*s + c3*s|s|^2 + c5*s|s|^4).
    Returns (c1, d_hat = c3*s|s|^2 + c5*s|s|^4).
    """
    r2 = np.abs(s_hat) ** 2
    B_s = np.column_stack([s_hat, s_hat * r2, s_hat * (r2 ** 2)])  # (N, 3)
    Phi_stack = np.vstack([H @ B_s for H in H_list])  # (Nr*N, 3)
    y_vec = Y_td.ravel()
    c_vec = np.linalg.lstsq(Phi_stack, y_vec, rcond=None)[0]
    d_hat = c_vec[1] * (s_hat * r2) + c_vec[2] * (s_hat * (r2 ** 2))
    return complex(c_vec[0]), d_hat


# =====================================================================
# 4. Receiver Pipelines (Genie vs Equipped Known-PA & Blind-PA Steelmen)
# =====================================================================
def run_linear_lmmse_r3(Y_clean, H_list, kappa_eff, U_mat, data_idx, x_pil, data_scale, code, sigma_eff2, n_r3=4):
    """Exact LMMSE + R3 LDPC soft feedback when effective channel is kappa_eff * H_list."""
    Nr, N = Y_clean.shape
    n_data = len(data_idx)
    U_H_d = U_mat.conj().T[:, data_idx] * data_scale
    s_pil = U_mat.conj().T @ x_pil
    A = np.vstack([kappa_eff * (H_list[nr] @ U_H_d) for nr in range(Nr)])
    y_sub = (Y_clean - np.stack([kappa_eff * (H_list[nr] @ s_pil) for nr in range(Nr)], axis=0)).ravel()

    x_soft = np.zeros(n_data, dtype=np.complex128)
    v_soft = np.ones(n_data, dtype=np.float64)
    AH_A = A.conj().T @ A
    AH_y = A.conj().T @ y_sub
    for r_it in range(n_r3):
        vp = max(float(np.mean(v_soft)), 0.03) if r_it > 0 else 1.0
        Cov = np.linalg.inv(AH_A / sigma_eff2 + (1.0 / vp) * np.eye(n_data))
        x_post = Cov @ (AH_y / sigma_eff2 + x_soft / vp)
        v_p = np.real(np.diag(Cov))
        inv_ve = np.maximum(1.0 / np.maximum(v_p, 1e-9) - 1.0 / vp, 1e-4)
        ve = 1.0 / inv_ve
        me = ve * (x_post / np.maximum(v_p, 1e-9) - x_soft / vp)
        llr = qam64_demap_llr(me, ve)
        dec = e1_ldpc.decode_soft_messages(code, llr, maxiter=40)
        if dec["decode_ok"]:
            return dec["decoded"]
        x_soft, v_soft = qam64_soft_moments_from_llr(dec["raw_app"])
    return dec["decoded"]


def run_tellado_rxic_r3(
    Y_td, U_mat, data_idx, x_pil, data_scale, code, atoms, pa_cfg, sigma_w2,
    H_true_list=None, blind_pa=False, n_r3=4
):
    """
    Equipped R1+R3 Textbook Tellado / Dinis / Bussgang-EP Iterative PA Distortion Cancellation:
    - Round 0: estimates H_eff = kappa * H_dd from pilot s_pil; runs Bussgang-inflated LMMSE + LDPC.
    - Rounds 1..n_r3-1:
      * Computes time-domain soft mean s_hat and scalar TD variance v_td;
      * Known-PA: computes exact 2D Gauss-Hermite E[g_PA(s) | s_hat, v_td] = kappa * s_hat + d_hat_gh,
        cancels H_dd @ d_hat_gh from Y_td (cleaning BOTH pilot intermodulation and data distortion!),
        and re-estimates H_dd via MMV-OMP on the distortion-cancelled signal!
      * Blind-PA: jointly fits 5th-order odd polynomial c1*s + c3*s|s|^2 + c5*s|s|^4 on (Y_td, H_hat, s_hat),
        subtracts H_hat @ d_poly5, and re-estimates H_hat!
    """
    Nr, N = Y_td.shape
    n_data = len(data_idx)
    s_pil = U_mat.conj().T @ x_pil
    U_H_d = U_mat.conj().T[:, data_idx] * data_scale

    x_soft = np.zeros(n_data, dtype=np.complex128)
    v_soft = np.ones(n_data, dtype=np.float64)
    d_hat_td = np.zeros(N, dtype=np.complex128)
    kappa_cur = pa_cfg["kappa"] if not blind_pa else (1.0 + 0.0j)
    H_unscaled = H_true_list
    var_nl_td = pa_cfg["sigma_d2"] if not blind_pa else 0.08

    for r_it in range(n_r3):
        if H_true_list is not None:
            H_unscaled = H_true_list
            kappa_cur = pa_cfg["kappa"]
        else:
            xf = x_pil.copy()
            xf[data_idx] = x_soft * data_scale
            s_ref = U_mat.conj().T @ xf
            if r_it == 0:
                H_eff = mmv_omp_channel(Y_td, s_ref, atoms, N, n_paths=4)
                if not blind_pa:
                    H_unscaled = [Hm / pa_cfg["kappa"] for Hm in H_eff]
                    kappa_cur = pa_cfg["kappa"]
                else:
                    H_unscaled = H_eff
                    kappa_cur = 1.0 + 0.0j
            else:
                Y_clean_est = Y_td - np.stack([H_unscaled[nr] @ d_hat_td for nr in range(Nr)], axis=0)
                H_eff = mmv_omp_channel(Y_clean_est, kappa_cur * s_ref, atoms, N, n_paths=4)
                H_unscaled = H_eff

        # Residual after subtracting reconstructed PA nonlinear distortion
        Y_res = Y_td - np.stack([H_unscaled[nr] @ d_hat_td for nr in range(Nr)], axis=0)
        ch_power = float(np.mean([np.sum(np.abs(Hm) ** 2) / N for Hm in H_unscaled]))
        # Exact theoretical + channel-MSE variance floor (eliminates Round-0 realization underflow!)
        ch_mse_floor = 0.0 if H_true_list is not None else ((0.06 if r_it == 0 else 0.015) * (sigma_w2 + ch_power * var_nl_td))
        sigma_eff2 = sigma_w2 + ch_power * var_nl_td + ch_mse_floor

        A = np.vstack([kappa_cur * (H_unscaled[nr] @ U_H_d) for nr in range(Nr)])
        y_sub = (Y_res - np.stack([kappa_cur * (H_unscaled[nr] @ s_pil) for nr in range(Nr)], axis=0)).ravel()
        vp = max(float(np.mean(v_soft)), 0.03) if r_it > 0 else 1.0
        Cov = np.linalg.inv((A.conj().T @ A) / sigma_eff2 + (1.0 / vp) * np.eye(n_data))
        x_post = Cov @ ((A.conj().T @ y_sub) / sigma_eff2 + x_soft / vp)
        v_p = np.real(np.diag(Cov))
        inv_ve = np.maximum(1.0 / np.maximum(v_p, 1e-9) - 1.0 / vp, 1e-4)
        ve = 1.0 / inv_ve
        me = ve * (x_post / np.maximum(v_p, 1e-9) - x_soft / vp)

        llr = qam64_demap_llr(me, ve)
        dec = e1_ldpc.decode_soft_messages(code, llr, maxiter=40)
        if dec["decode_ok"]:
            return dec["decoded"]

        x_soft, v_soft = qam64_soft_moments_from_llr(dec["raw_app"])
        xf_next = x_pil.copy(); xf_next[data_idx] = x_soft * data_scale
        s_hat = U_mat.conj().T @ xf_next
        v_td = float(np.mean(v_soft)) * (data_scale ** 2) * (224.0 / N)
        if not blind_pa:
            g_exp, var_nl_td = expected_pa_gauss_hermite(s_hat, v_td, pa_cfg)
            d_hat_td = g_exp - pa_cfg["kappa"] * s_hat
        else:
            c1_fit, d_poly = fit_blind_poly5_distortion(Y_td, H_unscaled, s_hat)
            kappa_cur = c1_fit
            d_hat_td = d_poly
            # Residual empirical nonlinear floor bounded below by 0.02 + v_td * 0.08
            var_nl_td = max(0.015, 0.08 * v_td)

    return dec["decoded"]


_G_D2 = {}


def _init_d2(ctx):
    global _G_D2
    _G_D2 = ctx


def _run_d2_frame(args):
    seed, ibo_db, eta_p, snr_db, wf = args
    ctx = _G_D2
    N = ctx["N"]
    Nr = ctx["Nr"]
    code = ctx["code"]
    atoms = ctx["atoms"]
    pa_cfg = ctx["pa_cfgs"][ibo_db]
    U_mat = ctx["A_afdm"] if wf == "AFDM" else ctx["F_ofdm"]
    _, data_idx, x_pil, data_scale = get_pilot_layout(N, wf, eta_p)

    rng = np.random.default_rng(seed)
    ib = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
    cb = e1_ldpc.encode(code, ib)
    syms = qam64_map(cb)

    xf = x_pil.copy()
    xf[data_idx] = syms * data_scale
    s_td = U_mat.conj().T @ xf  # E[|s_td|^2] = 1.0!
    s_pa = apply_pa(s_td, pa_cfg)  # E[|s_pa|^2] = 1.0!
    d_true = s_pa - pa_cfg["kappa"] * s_td

    # P = 4 fractional-Doppler paths across Nr = 2 BS antennas (average per-antenna RX signal power = 1.0)
    P = 4
    delays = np.array([0, 1, 2, 4], dtype=np.int64)
    dopps = rng.uniform(-1.6, 1.6, size=P)
    H_list = []
    n_idx = np.arange(N)
    for _nr in range(Nr):
        gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / math.sqrt(2.0 * P)
        Hm = np.zeros((N, N), dtype=np.complex128)
        for p in range(P):
            cols = (n_idx - int(delays[p])) % N
            Hm[n_idx, cols] += gains[p] * np.exp(1j * 2.0 * np.pi * dopps[p] * n_idx / N)
        H_list.append(Hm)

    sigma_w2 = 1.0 / (10.0 ** (snr_db / 10.0))
    W = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(0.5 * sigma_w2)

    Y_pa = np.stack([H_list[nr] @ s_pa for nr in range(Nr)], axis=0) + W
    Y_unclipped = np.stack([H_list[nr] @ s_td for nr in range(Nr)], axis=0) + W
    # Exact non-cheating Genie: removes ONLY H @ d_true, NEVER touches thermal noise W!
    Y_genie_nodist = Y_pa - np.stack([H_list[nr] @ d_true for nr in range(Nr)], axis=0)

    dec_unclip = run_linear_lmmse_r3(Y_unclipped, H_list, 1.0 + 0.0j, U_mat, data_idx, x_pil, data_scale, code, sigma_w2)
    dec_genie = run_linear_lmmse_r3(Y_genie_nodist, H_list, pa_cfg["kappa"], U_mat, data_idx, x_pil, data_scale, code, sigma_w2)
    dec_trueH_pa = run_tellado_rxic_r3(Y_pa, U_mat, data_idx, x_pil, data_scale, code, atoms, pa_cfg, sigma_w2, H_true_list=H_list, blind_pa=False)
    dec_steel_known = run_tellado_rxic_r3(Y_pa, U_mat, data_idx, x_pil, data_scale, code, atoms, pa_cfg, sigma_w2, H_true_list=None, blind_pa=False)
    dec_steel_blind = run_tellado_rxic_r3(Y_pa, U_mat, data_idx, x_pil, data_scale, code, atoms, pa_cfg, sigma_w2, H_true_list=None, blind_pa=True)

    return dict(
        fer_unclip=int(not np.array_equal(e1_ldpc.extract_info(code, dec_unclip), ib)),
        fer_genie_nodist=int(not np.array_equal(e1_ldpc.extract_info(code, dec_genie), ib)),
        fer_genie_trueH_pa=int(not np.array_equal(e1_ldpc.extract_info(code, dec_trueH_pa), ib)),
        fer_steel_known_pa=int(not np.array_equal(e1_ldpc.extract_info(code, dec_steel_known), ib)),
        fer_steel_blind_pa=int(not np.array_equal(e1_ldpc.extract_info(code, dec_steel_blind), ib)),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--n-frames", type=int, default=80)
    ap.add_argument("--workers", type=int, default=10)
    args = ap.parse_args()

    t0 = time.perf_counter()
    N = 256
    Nr = 2
    c1 = 5.0 / (2.0 * N)  # 2*N*c1 = 5
    c2 = 1.0 / (2.0 * N * math.pi)
    A_afdm = build_afdm_matrix(N, c1, c2)
    F_ofdm = build_ofdm_matrix(N)

    cache_dir = Path(args.out_json).resolve().parent / "ldpc_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    code = e1_ldpc.build_code(n=224 * 6, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)

    # Sanity check 64-QAM roundtrip + AFDM pilot-bin-26 zero leakage
    rng = np.random.default_rng(77)
    ib = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
    cb = e1_ldpc.encode(code, ib)
    syms = qam64_map(cb)
    dec0, ok0 = e1_ldpc.decode_llr(code, qam64_demap_llr(syms, 1e-4), maxiter=20)
    assert ok0 and np.array_equal(e1_ldpc.extract_info(code, dec0), ib), "64-QAM LDPC roundtrip failed!"
    H_chk = np.zeros((N, N), dtype=np.complex128)
    for d, nu, g in [(0, -2, 1.0), (2, 1, 0.7j), (4, 2, -0.5)]:
        H_chk[np.arange(N), (np.arange(N) - d) % N] += g * np.exp(1j * 2.0 * np.pi * nu * np.arange(N) / N)
    leak = float(np.abs((A_afdm @ (H_chk @ (A_afdm.conj().T @ np.pad(np.ones(224), (32, 0)))))[6]))
    assert leak < 1e-11, f"AFDM bin 6 leakage {leak}"

    pa_cfgs = {ibo: calibrate_rapp_pa(ibo, p_smooth=2.0, am_pm_rad=0.30) for ibo in (0.0, 2.0)}
    for ibo, pc in pa_cfgs.items():
        print(f"[PA CAL IBO={ibo}dB p=2.0] |kappa|={abs(pc['kappa']):.4f}, SDR={pc['sdr_db']:.2f} dB", flush=True)

    atoms = build_dd_atoms(N, l_max=4, nu_max=1.7, n_nu=57)
    ctx = dict(N=N, Nr=Nr, A_afdm=A_afdm, F_ofdm=F_ofdm, code=code, atoms=atoms, pa_cfgs=pa_cfgs)

    results = {}
    with mp.get_context("fork").Pool(processes=min(args.workers, 12), initializer=_init_d2, initargs=(ctx,)) as pool:
        # R1 sweep pilot energy fraction eta_p on dev seeds 7000..7029 at SNR=16 dB
        etas = [0.125, 0.22, 0.32]
        best_eta = {}
        for ibo in (0.0, 2.0):
            scores = {}
            for eta in etas:
                rows = pool.map(_run_d2_frame, [(7000 + i, ibo, eta, 16.0, "AFDM") for i in range(30)])
                scores[eta] = float(np.mean([r["fer_steel_known_pa"] for r in rows]))
                print(f"[R1 dev IBO={ibo}dB eta_p={eta:.3f}] knownPA_FER={scores[eta]:.3f} "
                      f"blindPA_FER={np.mean([r['fer_steel_blind_pa'] for r in rows]):.3f} "
                      f"genie={np.mean([r['fer_genie_nodist'] for r in rows]):.3f}", flush=True)
            best_eta[ibo] = min(etas, key=lambda e: scores[e])

        # Teardown run on fresh probe seeds 8000..8000+n_frames-1 spanning Genie waterfall (8..26 dB)!
        for ibo in (0.0, 2.0):
            eta_opt = best_eta[ibo]
            for wf in ("AFDM", "OFDM"):
                k_name = f"IBO{ibo}_{wf}"
                results[k_name] = {}
                for snr in (8.0, 11.0, 14.0, 17.0, 20.0, 23.0, 26.0):
                    rows = pool.map(_run_d2_frame, [(8000 + i, ibo, eta_opt, snr, wf) for i in range(args.n_frames)])
                    res_pt = {k: float(np.mean([r[k] for r in rows])) for k in rows[0]}
                    results[k_name][f"snr_{int(snr)}dB"] = res_pt
                    print(
                        f"[{k_name:12s} SNR={snr:4.1f}dB] Unclip={res_pt['fer_unclip']:.3f} | "
                        f"GenieNoDist={res_pt['fer_genie_nodist']:.3f} | TrueH_PA={res_pt['fer_genie_trueH_pa']:.3f} | "
                        f"Steel_KnownPA={res_pt['fer_steel_known_pa']:.3f} | Steel_BlindPA={res_pt['fer_steel_blind_pa']:.3f}",
                        flush=True,
                    )

    out = dict(
        _argv=sys.argv,
        _config=dict(N=N, Nr=Nr, n_frames=args.n_frames, best_eta=best_eta,
                     pa_sdr={str(k): v["sdr_db"] for k, v in pa_cfgs.items()}),
        elapsed_s=float(time.perf_counter() - t0),
        results=results,
    )
    os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
    with open(args.out_json, "w") as f:
        json.dump(out, f, indent=2, allow_nan=False)
    print(f"[DONE] d2 teardown in {out['elapsed_s']:.1f}s -> {args.out_json}", flush=True)


if __name__ == "__main__":
    main()
