#!/usr/bin/env python3
"""
Round 26 Category B Probe G2 v2 (runner g): Hardware Saving — 2-bit, 4x Oversampled Uniform Quantizer
Replacing 6-bit, 1x Nyquist ADC under +28 dB Near-Far Doubly-Dispersive Uplink.

Strictly implements `ideas/r26/criterion.md` v2 §3 & §4 (G2):
  - Primary Waveform: OFDM (`criterion.md` v2 L55); AFDM run as scope readout.
  - Anchors (R2 verified):
      * Shamai (IEEE Trans. Inf. Theory, vol. 40, no. 1, 1994): oversampled coarse/sign quantization
        of bandlimited processes.
      * Landau, Dörpinghaus & Fettweis (IEEE Commun. Lett., vol. 21, no. 5, pp. 1007–1010, May 2017,
        doi:10.1109/LCOMM.2017.2661751): low-bit quantization + temporal oversampling over bandlimited
        channels.
      * Walden (IEEE JSAC, 1999) ADC FoM power scaling `P_ADC ∝ 2^b * f_s`:
        `2-bit x 4x` (`2^2 * 4 = 16`) vs `6-bit x 1x` (`2^6 * 1 = 64`) = exact `1/4` (`75%` saving).
      * Inherited testbench from `d4` (`dropped.md` L82): `Nr = 12` ULA antennas, Strong UE 1 at
        `+28.0 dB`, `N = 256`, `P = 3` fractional-Doppler paths (`|nu| <= 1.5`, `delays in 0..7`),
        `16-QAM`, `R = 1/2` LDPC (`n = 1024, k = 512`).
  - Arms (`criterion.md` v2 §3 & L101–102):
      * `U`: `2-bit x 4x` hardware gifted exact true channels `(H1, H2)` (R1-optimal range & known
             subtractive dither, 4x bandlimited Probit Fisher MAP + colored-noise LMMSE + R3 SIC).
      * `UF`: `6-bit x 1x` hardware gifted exact true channels `(H1, H2)` (isolates pure hardware loss!).
      * `S`: `2-bit x 4x` hardware with R1-tuned range (`clip_sigma`) & known subtractive dither
             (`dith_frac`), cross-antenna pooled 4x Probit continuous-Newton 2D-NOMP channel est,
             colored-quantization-noise LMMSE + 4x Probit Fisher MAP, and Strong-UE-first 4-round R3 SIC.
      * `F`: Same `S` blind pipeline on `6-bit x 1x` Nyquist ADC (equal-diversity readout per v2 L102).
      * `C`: Strong UE 1 turned OFF before quantization, dynamic range R1-retuned by the exact same rule,
             running the exact same `S` on `2-bit x 4x`.
      * `D`: Diagnostic — `S` on `2-bit x 4x` given true data symbols in the feedback/SIC loop.
  - Locked Hit Thresholds (`criterion.md` v2 L102, all 3 required):
      1) `SNR@0.1(U) - SNR@0.1(UF) <= 0.5 dB` (reduced hardware preserves information)
      2) `SNR@0.1(S) - SNR@0.1(U) >= 1.0 dB` (or `>= 5.0x` floor ratio if S stays > 0.1 across top 6 dB)
      3) `SNR@0.1(S) - SNR@0.1(C) >= 1.0 dB` (or `>= 5.0x` floor ratio; v2 net margin directly S vs C)
"""
from __future__ import annotations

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
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
from scipy.special import ndtr

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import cat_b_testbench as tb  # noqa: E402
import e1_ldpc  # noqa: E402


def interp4_bandlim(x: np.ndarray) -> np.ndarray:
    N = x.shape[-1]
    h = N // 2
    X = np.fft.fft(x, axis=-1)
    Z = np.zeros(x.shape[:-1] + (4 * N,), dtype=np.complex128)
    Z[..., :h] = X[..., :h]
    Z[..., -h:] = X[..., -h:]
    return np.fft.ifft(Z, axis=-1) * 4.0


def decim4_bandlim(y: np.ndarray) -> np.ndarray:
    M = y.shape[-1]
    N = M // 4
    h = N // 2
    Y = np.fft.fft(y, axis=-1) / 4.0
    return np.fft.ifft(np.concatenate([Y[..., :h], Y[..., -h:]], axis=-1), axis=-1)


def probit_score_curv_real(lo: np.ndarray, hi: np.ndarray, mu: np.ndarray, sig_real: float) -> Tuple[np.ndarray, np.ndarray]:
    a = np.clip((lo - mu) / sig_real, -26.0, 26.0)
    b = np.clip((hi - mu) / sig_real, -26.0, 26.0)
    neg_inf = np.isneginf(lo)
    pos_inf = np.isposinf(hi)
    pa = np.where(neg_inf, 0.0, ndtr(a))
    pb = np.where(pos_inf, 1.0, ndtr(b))
    Z = np.maximum(pb - pa, 1e-15)
    phia = np.where(neg_inf, 0.0, np.exp(-0.5 * a * a) / math.sqrt(2.0 * math.pi))
    phib = np.where(pos_inf, 0.0, np.exp(-0.5 * b * b) / math.sqrt(2.0 * math.pi))
    r1 = (phia - phib) / Z
    r2 = (np.where(neg_inf, 0.0, a * phia) - np.where(pos_inf, 0.0, b * phib)) / Z
    grad = r1 / sig_real
    curv = np.clip((r1 * r1 - r2) / (sig_real * sig_real), 1e-8, 4.0 / (sig_real * sig_real))
    deep_hi = (pb - pa < 1e-13) & (~neg_inf) & (a > 6.0)
    deep_lo = (pb - pa < 1e-13) & (~pos_inf) & (b < -6.0)
    if np.any(deep_hi) or np.any(deep_lo):
        grad = np.where(deep_hi, a / sig_real, np.where(deep_lo, b / sig_real, grad))
        curv = np.where(deep_hi | deep_lo, 1.0 / (sig_real * sig_real), curv)
    return grad, curv


def gen_ula_dd_channel(
    rng: np.random.Generator, Nr: int, N: int, P: int, L_max: int, nu_max: float, snr_lin: float
) -> Tuple[np.ndarray, List[np.ndarray]]:
    delays = rng.choice(L_max, size=P, replace=False)
    dopplers = rng.uniform(-nu_max, nu_max, size=P)
    angles = rng.uniform(-0.85, 0.85, size=P)
    gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) * math.sqrt(snr_lin / (2.0 * P))
    m_idx = np.arange(Nr, dtype=np.float64)[:, None]
    A_sp = np.exp(1j * math.pi * m_idx * angles[None, :])
    n_idx = np.arange(N, dtype=np.float64)
    path_mats = []
    for p in range(P):
        d = int(delays[p])
        osc = np.exp(1j * 2.0 * math.pi * dopplers[p] * n_idx / float(N))
        Pi_d = np.roll(np.eye(N, dtype=np.complex128), shift=d, axis=0)
        path_mats.append(osc[:, None] * Pi_d)
    W_sp = A_sp * gains[None, :]
    return W_sp, path_mats


def apply_dd_td(W_sp: np.ndarray, path_mats: Sequence[np.ndarray], x_td: np.ndarray) -> np.ndarray:
    P = W_sp.shape[1]
    V = np.empty((P, len(x_td)), dtype=np.complex128)
    for p in range(P):
        V[p] = path_mats[p] @ x_td
    return W_sp @ V


def build_sym_domain_matrices(
    W_sp: np.ndarray, path_mats: Sequence[np.ndarray], U_wf: np.ndarray, UH_wf: np.ndarray
) -> np.ndarray:
    P = W_sp.shape[1]
    N = U_wf.shape[0]
    B_p = np.empty((P, N, N), dtype=np.complex128)
    for p in range(P):
        B_p[p] = U_wf @ path_mats[p] @ UH_wf
    return np.einsum("rp,pij->rij", W_sp, B_p)


def build_concurrent_4cluster_pilots(N: int = 256, M_c: int = 4, L_max: int = 8, B_c: int = 16) -> Dict[str, Any]:
    k_zc = np.arange(B_c, dtype=np.float64)
    zc0 = np.exp(1j * math.pi * 3.0 * k_zc * k_zc / float(B_c))
    zc1 = np.roll(zc0, B_c // 2)
    x_pil1 = np.zeros(N, dtype=np.complex128)
    x_pil2 = np.zeros(N, dtype=np.complex128)
    obs_idx = []
    stride = N // M_c
    for c in range(M_c):
        st = c * stride
        blk1 = np.concatenate([zc0[-L_max:], zc0])
        blk2 = np.concatenate([zc1[-L_max:], zc1])
        x_pil1[st: st + L_max + B_c] = blk1
        x_pil2[st: st + L_max + B_c] = blk2
        obs_idx.extend(range(st + L_max, st + L_max + B_c))
    scale = math.sqrt(float(N) / float(np.sum(np.abs(x_pil1) ** 2)))
    x_pil1 *= scale
    x_pil2 *= scale
    obs_arr = np.asarray(obs_idx, dtype=np.int64)
    Phi1 = np.empty((len(obs_arr), L_max), dtype=np.complex128)
    Phi2 = np.empty((len(obs_arr), L_max), dtype=np.complex128)
    for d in range(L_max):
        Phi1[:, d] = x_pil1[(obs_arr - d) % N]
        Phi2[:, d] = x_pil2[(obs_arr - d) % N]
    return dict(x_pil1=x_pil1, x_pil2=x_pil2, obs_idx=obs_arr, Phi1=Phi1, Phi2=Phi2, L_max=L_max)


def est_pooled_2d_nomp_nyq(
    Y_pil_nyq: np.ndarray, obs_idx: np.ndarray, Phi: np.ndarray, N: int, nu_max: float = 1.5, P_est: int = 3
) -> Tuple[np.ndarray, List[np.ndarray]]:
    Y_obs = Y_pil_nyq[:, obs_idx]
    L_max = Phi.shape[1]
    nu_grid = np.linspace(-nu_max, nu_max, 49)
    osc_grid = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * obs_idx[None, :] / float(N))
    w_t = 2.0 * math.pi * obs_idx.astype(np.float64) / float(N)

    R = Y_obs.copy()
    sel_d: List[int] = []
    sel_nu: List[float] = []
    atoms: List[np.ndarray] = []

    for _ in range(P_est):
        best_sc = -1.0
        best_d = 0
        best_nu = 0.0
        for d in range(L_max):
            base = Phi[:, d]
            cand = osc_grid * base[None, :]
            nrm2 = np.maximum(np.sum(np.abs(cand) ** 2, axis=1), 1e-12)
            proj = cand.conj() @ R.T
            sc = np.sum(np.abs(proj) ** 2, axis=1) / nrm2
            idx = int(np.argmax(sc))
            if sc[idx] > best_sc:
                best_sc = float(sc[idx])
                best_d = d
                best_nu = float(nu_grid[idx])

        base = Phi[:, best_d]
        nrm2 = max(float(np.sum(np.abs(base) ** 2)), 1e-12)
        nu = best_nu
        for _it in range(5):
            a = base * np.exp(1j * nu * w_t)
            da = 1j * w_t * a
            d2a = -(w_t ** 2) * a
            ip = R @ a.conj()
            dip = R @ da.conj()
            d2ip = R @ d2a.conj()
            grad = 2.0 * float(np.sum((ip.conj() * dip).real)) / nrm2
            hess = 2.0 * float(np.sum(np.abs(dip) ** 2 + (ip.conj() * d2ip).real)) / nrm2
            if hess < -1e-12:
                nu = float(np.clip(nu - np.clip(grad / hess, -0.35, 0.35), -nu_max * 1.2, nu_max * 1.2))
            else:
                break

        sel_d.append(best_d)
        sel_nu.append(nu)
        atoms.append(base * np.exp(1j * nu * w_t))
        A_m = np.column_stack(atoms)
        G_T = np.linalg.solve(A_m.conj().T @ A_m + 1e-4 * np.eye(len(atoms)), A_m.conj().T @ Y_obs.T)
        R = Y_obs - (A_m @ G_T).T

    A_m = np.column_stack(atoms)
    W_hat = np.linalg.solve(A_m.conj().T @ A_m + 1e-4 * np.eye(len(atoms)), A_m.conj().T @ Y_obs.T).T
    n_full = np.arange(N, dtype=np.float64)
    pm_hat = []
    for d, nu in zip(sel_d, sel_nu):
        osc = np.exp(1j * 2.0 * np.pi * nu * n_full / float(N))
        Pi_d = np.roll(np.eye(N, dtype=np.complex128), shift=d, axis=0)
        pm_hat.append(osc[:, None] * Pi_d)
    return W_hat, pm_hat


def reconstruct_bandlimited_probit4x_nyq(
    lo_r: np.ndarray,
    hi_r: np.ndarray,
    lo_i: np.ndarray,
    hi_i: np.ndarray,
    shift_os: np.ndarray,
    sig_real_os: float,
    prior_nyq_var: float,
    n_newton: int = 5,
) -> Tuple[np.ndarray, float]:
    Nr, M_os = lo_r.shape
    N = M_os // 4
    z_nyq = np.zeros((Nr, N), dtype=np.complex128)
    lr = lo_r - shift_os.real
    hr = hi_r - shift_os.real
    li = lo_i - shift_os.imag
    hi = hi_i - shift_os.imag
    inv_prior = 1.0 / max(float(prior_nyq_var), 1e-3)

    curv_mean = 1.0 / (sig_real_os ** 2)
    for _ in range(n_newton):
        mu_os = interp4_bandlim(z_nyq)
        gr, cr = probit_score_curv_real(lr, hr, mu_os.real, sig_real_os)
        gi, ci = probit_score_curv_real(li, hi, mu_os.imag, sig_real_os)
        g_nyq = 4.0 * decim4_bandlim(gr + 1j * gi) - inv_prior * z_nyq
        c_ant = 4.0 * np.mean(0.5 * (cr + ci), axis=1, keepdims=True)
        denom = np.maximum(c_ant + inv_prior, 1e-4)
        step = g_nyq / denom
        max_st = float(np.max(np.abs(step)))
        if max_st > 8.0 * sig_real_os:
            step *= (8.0 * sig_real_os / max_st)
        z_nyq = z_nyq + step
        curv_mean = float(np.mean(c_ant))

    fisher_nyq = max(curv_mean, 1e-3)
    unbias = (fisher_nyq + inv_prior) / fisher_nyq
    z_unbiased = z_nyq * unbias
    eff_var = max(2.0 / fisher_nyq, 1.0)
    return z_unbiased, eff_var


def simo_decode_r3(
    Y_nyq_sym: np.ndarray,
    H_sym: np.ndarray,
    noise_var: float,
    code: Dict[str, Any],
    n_rounds: int = 4,
    true_syms: np.ndarray | None = None,
) -> Tuple[np.ndarray, np.ndarray, float]:
    Nr, N, _ = H_sym.shape
    H_stack = H_sym.reshape(Nr * N, N)
    y_vec = Y_nyq_sym.reshape(Nr * N)
    sig2 = max(float(noise_var), 1e-6)
    HH_H = H_stack.conj().T @ H_stack
    HH_y = H_stack.conj().T @ y_vec

    s_pri = np.zeros(N, dtype=np.complex128)
    v_pri = np.ones(N, dtype=np.float64)
    dec_last = None

    for r_it in range(n_rounds):
        vp = max(float(np.mean(v_pri)), 0.025) if r_it > 0 else 1.0
        Cov = np.linalg.inv(HH_H / sig2 + (1.0 / vp) * np.eye(N, dtype=np.complex128))
        s_post = Cov @ (HH_y / sig2 + s_pri / vp)
        v_p = np.real(np.diag(Cov))
        inv_ve = np.maximum(1.0 / np.maximum(v_p, 1e-9) - 1.0 / vp, 1e-5)
        ve = np.clip(1.0 / inv_ve, 1e-5, 50.0)
        me = ve * (s_post / np.maximum(v_p, 1e-9) - s_pri / vp)

        llr = tb.qam_demap_llr(me, ve, mod_order=16)
        dec_last = e1_ldpc.decode_soft_messages(code, llr, maxiter=40)
        if dec_last["decode_ok"]:
            s_fin, _ = tb.qam_soft_moments(dec_last["raw_app"], mod_order=16)
            return e1_ldpc.extract_info(code, dec_last["decoded"]), s_fin, 0.0
        if true_syms is not None:
            s_pri = true_syms.copy()
            v_pri = np.full(N, 0.025, dtype=np.float64)
        else:
            s_pri, v_pri = tb.qam_soft_moments(dec_last["raw_app"], mod_order=16)

    info_hat = e1_ldpc.extract_info(code, dec_last["decoded"])
    return info_hat, s_pri, 0.5


_G2_CTX: Dict[str, Any] = {}


def _init_g2(ctx: Dict[str, Any]):
    global _G2_CTX
    _G2_CTX = ctx


def quantize_os4_with_dither(
    r_os: np.ndarray, d_r: np.ndarray, d_i: np.ndarray, n_bits: int, clip_sigma: float, rms_scale: float
):
    _, lo_r, hi_r, _ = tb.uniform_midrise_quantize(r_os.real + d_r, n_bits=n_bits, clip_sigma=clip_sigma, rms_scale=rms_scale)
    _, lo_i, hi_i, _ = tb.uniform_midrise_quantize(r_os.imag + d_i, n_bits=n_bits, clip_sigma=clip_sigma, rms_scale=rms_scale)
    return lo_r - d_r, hi_r - d_r, lo_i - d_i, hi_i - d_i


def eval_g2_frame(args: Tuple[int, float, float, float, float, float, float, str]) -> Dict[str, Any]:
    seed, snr2_db, snr1_db, clip_sig, dith_frac, clip_sig_c, dith_frac_c, wf = args
    ctx = _G2_CTX
    code = ctx["code"]
    pil = ctx["pil"]
    U_wf = ctx["U_ofdm"] if wf == "OFDM" else ctx["U_afdm"]
    UH_wf = U_wf.conj().T

    Nr, N, P = 12, 256, 3
    L_max, nu_max = 8, 1.5
    snr1 = 10.0 ** (snr1_db / 10.0)
    snr2 = 10.0 ** (snr2_db / 10.0)
    sigma_w2 = 1.0

    rng = np.random.default_rng(seed)
    W1_true, pm1_true = gen_ula_dd_channel(rng, Nr, N, P, L_max, nu_max, snr1)
    W2_true, pm2_true = gen_ula_dd_channel(rng, Nr, N, P, L_max, nu_max, snr2)
    H1_sym_true = build_sym_domain_matrices(W1_true, pm1_true, U_wf, UH_wf)
    H2_sym_true = build_sym_domain_matrices(W2_true, pm2_true, U_wf, UH_wf)

    ib1 = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
    ib2 = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
    s1_true = tb.qam_map(e1_ldpc.encode(code, ib1), mod_order=16)
    s2_true = tb.qam_map(e1_ldpc.encode(code, ib2), mod_order=16)
    x1_td = UH_wf @ s1_true
    x2_td = UH_wf @ s2_true

    U1_pil_nyq = apply_dd_td(W1_true, pm1_true, pil["x_pil1"])
    U2_pil_nyq = apply_dd_td(W2_true, pm2_true, pil["x_pil2"])
    U1_dat_nyq = apply_dd_td(W1_true, pm1_true, x1_td)
    U2_dat_nyq = apply_dd_td(W2_true, pm2_true, x2_td)

    def _paired_noises():
        wn = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) / math.sqrt(2.0)
        wo = (rng.standard_normal((Nr, 4 * N)) + 1j * rng.standard_normal((Nr, 4 * N))) * math.sqrt(2.0)
        w4 = interp4_bandlim(wn) + (wo - interp4_bandlim(decim4_bandlim(wo)))
        return wn, w4

    Wp_nyq, Wp_os = _paired_noises()
    Wd_nyq, Wd_os = _paired_noises()

    u_dith_pr = rng.uniform(-0.5, 0.5, size=(Nr, 4 * N))
    u_dith_pi = rng.uniform(-0.5, 0.5, size=(Nr, 4 * N))
    u_dith_dr = rng.uniform(-0.5, 0.5, size=(Nr, 4 * N))
    u_dith_di = rng.uniform(-0.5, 0.5, size=(Nr, 4 * N))

    # --- Full Hardware: 6-bit x 1x Nyquist ADC (`UF`: true H1, H2; `F`: blind S pipeline) ---
    rms_nyq_nf = math.sqrt((snr1 + snr2 + sigma_w2) / 2.0)
    Yp_6b_r, _, _, del6 = tb.uniform_midrise_quantize((U1_pil_nyq + U2_pil_nyq + Wp_nyq).real, 6, clip_sigma=3.5, rms_scale=rms_nyq_nf)
    Yp_6b_i, _, _, _ = tb.uniform_midrise_quantize((U1_pil_nyq + U2_pil_nyq + Wp_nyq).imag, 6, clip_sigma=3.5, rms_scale=rms_nyq_nf)
    Yd_6b_r, _, _, _ = tb.uniform_midrise_quantize((U1_dat_nyq + U2_dat_nyq + Wd_nyq).real, 6, clip_sigma=3.5, rms_scale=rms_nyq_nf)
    Yd_6b_i, _, _, _ = tb.uniform_midrise_quantize((U1_dat_nyq + U2_dat_nyq + Wd_nyq).imag, 6, clip_sigma=3.5, rms_scale=rms_nyq_nf)
    Yp_6b = Yp_6b_r + 1j * Yp_6b_i
    Yd_6b = Yd_6b_r + 1j * Yd_6b_i
    q6_var = 2.0 * (del6 ** 2) / 12.0

    _, s1_hat_uf, _ = simo_decode_r3((U_wf @ Yd_6b.T).T, H1_sym_true, snr2 + sigma_w2 + q6_var, code, n_rounds=4)
    Yd2_uf = Yd_6b - apply_dd_td(W1_true, pm1_true, UH_wf @ s1_hat_uf)
    ib2_uf, _, _ = simo_decode_r3((U_wf @ Yd2_uf.T).T, H2_sym_true, sigma_w2 + q6_var, code, n_rounds=4)
    err_UF = int(not np.array_equal(ib2_uf, ib2))

    W1_f, pm1_f = est_pooled_2d_nomp_nyq(Yp_6b, pil["obs_idx"], pil["Phi1"], N, nu_max=nu_max, P_est=P)
    H1_f = build_sym_domain_matrices(W1_f, pm1_f, U_wf, UH_wf)
    _, s1_hat_f, _ = simo_decode_r3((U_wf @ Yd_6b.T).T, H1_f, snr2 + sigma_w2 + q6_var, code, n_rounds=4)
    x1_hat_f_td = UH_wf @ s1_hat_f
    Phi1_f_dat = np.column_stack([np.roll(x1_hat_f_td, d) for d in range(L_max)])
    W1_f_ref, pm1_f_ref = est_pooled_2d_nomp_nyq(Yd_6b, np.arange(N, dtype=np.int64), Phi1_f_dat, N, nu_max=nu_max, P_est=P)
    Yp2_6b = Yp_6b - apply_dd_td(W1_f_ref, pm1_f_ref, pil["x_pil1"])
    W2_f, pm2_f = est_pooled_2d_nomp_nyq(Yp2_6b, pil["obs_idx"], pil["Phi2"], N, nu_max=nu_max, P_est=P)
    H2_f = build_sym_domain_matrices(W2_f, pm2_f, U_wf, UH_wf)
    Yd2_6b = Yd_6b - apply_dd_td(W1_f_ref, pm1_f_ref, x1_hat_f_td)
    ib2_f, _, _ = simo_decode_r3((U_wf @ Yd2_6b.T).T, H2_f, sigma_w2 + q6_var + 0.05, code, n_rounds=4)
    err_F = int(not np.array_equal(ib2_f, ib2))

    # --- Reduced Hardware: 2-bit x 4x Oversampled ADC (Strong UE ON: U, S, D) ---
    rms_os_nf = math.sqrt((snr1 + snr2 + 4.0 * sigma_w2) / 2.0)
    delta_nf = 2.0 * (clip_sig * rms_os_nf) / 4.0
    dp_r, dp_i = u_dith_pr * (dith_frac * delta_nf), u_dith_pi * (dith_frac * delta_nf)
    dd_r, dd_i = u_dith_dr * (dith_frac * delta_nf), u_dith_di * (dith_frac * delta_nf)

    Rp_os_nf = interp4_bandlim(U1_pil_nyq + U2_pil_nyq) + Wp_os
    Rd_os_nf = interp4_bandlim(U1_dat_nyq + U2_dat_nyq) + Wd_os
    lop_r, hip_r, lop_i, hip_i = quantize_os4_with_dither(Rp_os_nf, dp_r, dp_i, 2, clip_sig, rms_os_nf)
    lod_r, hid_r, lod_i, hid_i = quantize_os4_with_dither(Rd_os_nf, dd_r, dd_i, 2, clip_sig, rms_os_nf)
    sig_r_os = math.sqrt(2.0 * sigma_w2)

    Z1d_u, v1d_u = reconstruct_bandlimited_probit4x_nyq(
        lod_r, hid_r, lod_i, hid_i, np.zeros_like(Rd_os_nf),
        math.sqrt(sig_r_os ** 2 + 0.5 * snr2), snr1, n_newton=4
    )
    _, s1_hat_u, _ = simo_decode_r3((U_wf @ Z1d_u.T).T, H1_sym_true, v1d_u + snr2, code, n_rounds=4)
    U1_hat_os_u = interp4_bandlim(apply_dd_td(W1_true, pm1_true, UH_wf @ s1_hat_u))
    Z2d_u, v2d_u = reconstruct_bandlimited_probit4x_nyq(
        lod_r, hid_r, lod_i, hid_i, U1_hat_os_u, sig_r_os, max(snr2, 0.25), n_newton=6
    )
    ib2_u, _, _ = simo_decode_r3((U_wf @ Z2d_u.T).T, H2_sym_true, v2d_u, code, n_rounds=4)
    err_U = int(not np.array_equal(ib2_u, ib2))

    Z1p_s, _ = reconstruct_bandlimited_probit4x_nyq(
        lop_r, hip_r, lop_i, hip_i, np.zeros_like(Rp_os_nf),
        math.sqrt(sig_r_os ** 2 + 0.5 * snr2), snr1, n_newton=4
    )
    W1_s, pm1_s = est_pooled_2d_nomp_nyq(Z1p_s, pil["obs_idx"], pil["Phi1"], N, nu_max=nu_max, P_est=P)
    H1_sym_s = build_sym_domain_matrices(W1_s, pm1_s, U_wf, UH_wf)

    U1p_hat_os = interp4_bandlim(apply_dd_td(W1_s, pm1_s, pil["x_pil1"]))
    Z2p_s, _ = reconstruct_bandlimited_probit4x_nyq(
        lop_r, hip_r, lop_i, hip_i, U1p_hat_os, sig_r_os, max(snr2, 0.25), n_newton=5
    )
    W2_s, pm2_s = est_pooled_2d_nomp_nyq(Z2p_s, pil["obs_idx"], pil["Phi2"], N, nu_max=nu_max, P_est=P)
    H2_sym_s = build_sym_domain_matrices(W2_s, pm2_s, U_wf, UH_wf)

    _, s1_hat_s, _ = simo_decode_r3((U_wf @ Z1d_u.T).T, H1_sym_s, v1d_u + snr2 + 0.5, code, n_rounds=4)
    x1_hat_td = UH_wf @ s1_hat_s
    Phi1_dat = np.column_stack([np.roll(x1_hat_td, d) for d in range(L_max)])
    W1_s_ref, pm1_s_ref = est_pooled_2d_nomp_nyq(Z1d_u, np.arange(N, dtype=np.int64), Phi1_dat, N, nu_max=nu_max, P_est=P)

    U1d_hat_os_s = interp4_bandlim(apply_dd_td(W1_s_ref, pm1_s_ref, x1_hat_td))
    Z2d_s, v2d_s = reconstruct_bandlimited_probit4x_nyq(
        lod_r, hid_r, lod_i, hid_i, U1d_hat_os_s, sig_r_os, max(snr2, 0.25), n_newton=6
    )
    ib2_s, _, ber_s = simo_decode_r3((U_wf @ Z2d_s.T).T, H2_sym_s, v2d_s * 1.08, code, n_rounds=4)
    err_S = int(not np.array_equal(ib2_s, ib2))

    Phi1_true_dat = np.column_stack([np.roll(x1_td, d) for d in range(L_max)])
    W1_d_ref, pm1_d_ref = est_pooled_2d_nomp_nyq(Z1d_u, np.arange(N, dtype=np.int64), Phi1_true_dat, N, nu_max=nu_max, P_est=P)
    U1d_os_d = interp4_bandlim(apply_dd_td(W1_d_ref, pm1_d_ref, x1_td))
    Z2d_d, v2d_d = reconstruct_bandlimited_probit4x_nyq(
        lod_r, hid_r, lod_i, hid_i, U1d_os_d, sig_r_os, max(snr2, 0.25), n_newton=6
    )
    ib2_d, _, _ = simo_decode_r3((U_wf @ Z2d_d.T).T, H2_sym_s, v2d_d * 1.05, code, n_rounds=4, true_syms=s2_true)
    err_D = int(not np.array_equal(ib2_d, ib2))

    # --- Control Line C (`criterion.md` v2 L101): Strong UE OFF before quantization, R1-retuned range, same S! ---
    rms_os_c = math.sqrt((snr2 + 4.0 * sigma_w2) / 2.0)
    delta_c = 2.0 * (clip_sig_c * rms_os_c) / 4.0
    dpc_r, dpc_i = u_dith_pr * (dith_frac_c * delta_c), u_dith_pi * (dith_frac_c * delta_c)
    ddc_r, ddc_i = u_dith_dr * (dith_frac_c * delta_c), u_dith_di * (dith_frac_c * delta_c)

    Rp_os_c = interp4_bandlim(U2_pil_nyq) + Wp_os
    Rd_os_c = interp4_bandlim(U2_dat_nyq) + Wd_os
    lopc_r, hipc_r, lopc_i, hipc_i = quantize_os4_with_dither(Rp_os_c, dpc_r, dpc_i, 2, clip_sig_c, rms_os_c)
    lodc_r, hidc_r, lodc_i, hidc_i = quantize_os4_with_dither(Rd_os_c, ddc_r, ddc_i, 2, clip_sig_c, rms_os_c)

    Z2d_cu, v2d_cu = reconstruct_bandlimited_probit4x_nyq(
        lodc_r, hidc_r, lodc_i, hidc_i, np.zeros_like(Rd_os_c), sig_r_os, max(snr2, 0.25), n_newton=6
    )
    ib2_cu, _, _ = simo_decode_r3((U_wf @ Z2d_cu.T).T, H2_sym_true, v2d_cu, code, n_rounds=4)
    err_CU = int(not np.array_equal(ib2_cu, ib2))

    Z2p_cs, _ = reconstruct_bandlimited_probit4x_nyq(
        lopc_r, hipc_r, lopc_i, hipc_i, np.zeros_like(Rp_os_c), sig_r_os, max(snr2, 0.25), n_newton=5
    )
    W2_cs, pm2_cs = est_pooled_2d_nomp_nyq(Z2p_cs, pil["obs_idx"], pil["Phi2"], N, nu_max=nu_max, P_est=P)
    H2_sym_cs = build_sym_domain_matrices(W2_cs, pm2_cs, U_wf, UH_wf)
    ib2_cs, _, ber_cs = simo_decode_r3((U_wf @ Z2d_cu.T).T, H2_sym_cs, v2d_cu * 1.05, code, n_rounds=4)
    err_C = int(not np.array_equal(ib2_cs, ib2))

    return dict(U=err_U, UF=err_UF, S=err_S, F=err_F, D=err_D, C=err_C, C_U=err_CU, ber_S=ber_s, ber_C=ber_cs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", type=str, required=True)
    ap.add_argument("--n-frames", type=int, default=220)
    ap.add_argument("--n-dev", type=int, default=32)
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()

    t0 = time.perf_counter()
    N = 256
    c1 = (2.0 * 1.5 + 1.0) / (2.0 * N)
    U_afdm = tb.build_waveform_unitary("AFDM", N, c1=c1)
    U_ofdm = tb.build_waveform_unitary("OFDM", N)
    pil = build_concurrent_4cluster_pilots(N=N, M_c=4, L_max=8, B_c=16)

    cache_dir = Path(args.out_json).resolve().parent / "ldpc_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    code = e1_ldpc.build_code(n=256 * 4, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)

    ctx = dict(code=code, pil=pil, U_afdm=U_afdm, U_ofdm=U_ofdm)
    n_workers = max(1, min(int(args.workers), 16))

    with mp.get_context("fork").Pool(processes=n_workers, initializer=_init_g2, initargs=(ctx,)) as pool:
        dev_snr2 = 10.0
        r1_cs = tb.r1_tune_1d_with_expansion(
            eval_loss_fn=lambda cs: float(np.mean([
                r["S"] + 0.1 * r["ber_S"] for r in pool.map(
                    eval_g2_frame,
                    [(72000 + i, dev_snr2, 28.0, cs, 0.0, 2.0, 0.0, "OFDM") for i in range(args.n_dev)],
                )
            ])),
            initial_grid=[1.2, 1.6, 2.2],
            bounds=(0.9, 3.6),
            max_expansions=2,
        )
        best_cs = r1_cs["best_param"]

        r1_dith = tb.r1_tune_1d_with_expansion(
            eval_loss_fn=lambda df: float(np.mean([
                r["S"] + 0.1 * r["ber_S"] for r in pool.map(
                    eval_g2_frame,
                    [(72500 + i, dev_snr2, 28.0, best_cs, df, 2.0, 0.0, "OFDM") for i in range(args.n_dev)],
                )
            ])),
            initial_grid=[0.0, 0.30, 0.65],
            bounds=(0.0, 1.0),
            max_expansions=2,
        )
        best_dith = r1_dith["best_param"]

        r1_cs_c = tb.r1_tune_1d_with_expansion(
            eval_loss_fn=lambda csc: float(np.mean([
                r["C"] + 0.1 * r["ber_C"] for r in pool.map(
                    eval_g2_frame,
                    [(72800 + i, -1.0, 28.0, best_cs, best_dith, csc, 0.0, "OFDM") for i in range(args.n_dev)],
                )
            ])),
            initial_grid=[1.5, 2.0, 2.6],
            bounds=(1.0, 3.8),
            max_expansions=2,
        )
        best_cs_c = r1_cs_c["best_param"]
        print(f"[G2 v2 R1-locked OFDM] clip_sigma={best_cs}, dith_frac={best_dith}, C_clip_sigma={best_cs_c}", flush=True)

        snr2_grid = [-3.0, -1.0, 1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0, 17.0]
        arm_names = ("U", "UF", "S", "F", "D", "C", "C_U")
        main_curves: Dict[str, List[float]] = {a: [] for a in arm_names}
        per_snr_details: Dict[str, Any] = {}

        for snr2 in snr2_grid:
            tasks = [
                (82000 + int(round((snr2 + 10.0) * 10)) * 1000 + i, snr2, 28.0, best_cs, best_dith, best_cs_c, 0.0, "OFDM")
                for i in range(args.n_frames)
            ]
            rows = pool.map(eval_g2_frame, tasks)
            means = {a: float(np.mean([r[a] for r in rows])) for a in arm_names}
            for a in arm_names:
                main_curves[a].append(means[a])
            per_snr_details[f"{snr2:.1f}dB"] = {
                "fer": means,
                "paired_U_minus_UF": tb.paired_ci95([r["U"] - r["UF"] for r in rows]),
                "paired_S_minus_U": tb.paired_ci95([r["S"] - r["U"] for r in rows]),
                "paired_S_minus_C": tb.paired_ci95([r["S"] - r["C"] for r in rows]),
            }
            print(
                f"[G2 OFDM SNR2={snr2:5.1f}dB] UF(6b1x)={means['UF']:.4f} | F(6b1x)={means['F']:.4f} | "
                f"U(2b4x)={means['U']:.4f} | S(2b4x)={means['S']:.4f} | D={means['D']:.4f} | C={means['C']:.4f}",
                flush=True,
            )

        afdm_grid = [-1.0, 3.0, 7.0, 11.0, 15.0, 17.0]
        afdm_curves: Dict[str, List[float]] = {a: [] for a in arm_names}
        n_afdm = min(args.n_frames, max(4, args.n_frames // 2))
        for snr2 in afdm_grid:
            tasks_a = [
                (92000 + int(round((snr2 + 10.0) * 10)) * 1000 + i, snr2, 28.0, best_cs, best_dith, best_cs_c, 0.0, "AFDM")
                for i in range(n_afdm)
            ]
            rows_a = pool.map(eval_g2_frame, tasks_a)
            for a in arm_names:
                afdm_curves[a].append(float(np.mean([r[a] for r in rows_a])))

    snr01 = {
        a: tb.estimate_snr_at_target_fer(snr2_grid, main_curves[a], target_fer=0.10, n_frames=args.n_frames)
        for a in arm_names
    }
    u_minus_uf_db = snr01["U"] - snr01["UF"]
    s_minus_f_eqdiv_db = snr01["S"] - snr01["F"]

    cond1_u_vs_uf = bool(u_minus_uf_db <= 0.50)
    s_top6db = main_curves["S"][-4:]
    use_floor_rule = all(v > 0.10 for v in s_top6db)

    if not use_floor_rule and math.isfinite(snr01["S"]) and math.isfinite(snr01["U"]):
        s_minus_u_db = snr01["S"] - snr01["U"]
        s_minus_c_db = snr01["S"] - snr01["C"]
        cond2_s_vs_u = bool(s_minus_u_db >= 1.00)
        cond3_s_vs_c = bool(s_minus_c_db >= 1.00)
        floor_readout = None
    else:
        s_minus_u_db = float("inf")
        s_minus_c_db = float("inf")
        zero_sub = 0.5 / max(args.n_frames, 1)
        u_top2 = main_curves["U"][-2:]
        s_top2 = main_curves["S"][-2:]
        c_top2 = main_curves["C"][-2:]
        ratios_su = [s_top2[j] / max(u_top2[j], zero_sub) for j in range(2)]
        ratios_sc = [s_top2[j] / max(c_top2[j], zero_sub) for j in range(2)]
        u_le_01 = all(v <= 0.10 for v in u_top2)
        cond2_s_vs_u = bool(use_floor_rule and u_le_01 and all(r >= 5.0 for r in ratios_su))
        cond3_s_vs_c = bool(use_floor_rule and u_le_01 and all(r >= 5.0 for r in ratios_sc))
        floor_readout = {
            "top2_snrs": snr2_grid[-2:],
            "u_top2": u_top2,
            "s_top2": s_top2,
            "c_top2": c_top2,
            "ratios_S_over_U": ratios_su,
            "ratios_S_over_C": ratios_sc,
        }

    g2_hit = bool(cond1_u_vs_uf and cond2_s_vs_u and cond3_s_vs_c)

    payload = {
        "setting_id": "G2",
        "criterion_version": "v2",
        "title": "硬件：2 bit × 4 倍过采样均匀量化器替换 6 bit × 1 倍奈奎斯特 ADC（OFDM 主工况 + AFDM 范围读数, Nr=12, +28 dB 远近效应）",
        "walden_fom_accounting": {
            "reduced_hw": "2-bit, OF=4 -> 2^2 * 4 = 16 FoM units",
            "reference_hw": "6-bit, OF=1 -> 2^6 * 1 = 64 FoM units",
            "power_ratio": 0.25,
        },
        "r1_tuning": {
            "clip_sigma_search": r1_cs,
            "dith_frac_search": r1_dith,
            "c_clip_sigma_search": r1_cs_c,
            "best_clip_sigma": best_cs,
            "best_dith_frac": best_dith,
            "best_c_clip_sigma": best_cs_c,
        },
        "snr2_grid_db": snr2_grid,
        "main_fer_curves_ofdm": main_curves,
        "per_snr_details": per_snr_details,
        "snr_at_fer01_db": snr01,
        "g2_verdict": {
            "u_minus_uf_db": round(u_minus_uf_db, 4) if math.isfinite(u_minus_uf_db) else str(u_minus_uf_db),
            "s_minus_u_db": round(s_minus_u_db, 4) if math.isfinite(s_minus_u_db) else str(s_minus_u_db),
            "s_minus_c_net_db": round(s_minus_c_db, 4) if math.isfinite(s_minus_c_db) else str(s_minus_c_db),
            "s_minus_f_eq_diversity_db": round(s_minus_f_eqdiv_db, 4) if math.isfinite(s_minus_f_eqdiv_db) else str(s_minus_f_eqdiv_db),
            "d_minus_u_db": round(snr01["D"] - snr01["U"], 4) if (math.isfinite(snr01["D"]) and math.isfinite(snr01["U"])) else None,
            "clean_blind_gap_c_minus_cu_db": round(snr01["C"] - snr01["C_U"], 4) if (math.isfinite(snr01["C"]) and math.isfinite(snr01["C_U"])) else None,
            "floor_readout": floor_readout,
            "cond1_U_minus_UF_le_0p5dB": cond1_u_vs_uf,
            "cond2_S_minus_U_ge_1p0dB_or_5x": cond2_s_vs_u,
            "cond3_S_minus_C_ge_1p0dB_or_5x": cond3_s_vs_c,
            "HIT": g2_hit,
        },
        "scope_afdm_curves": {
            "snr2_grid_db": afdm_grid,
            "fer_curves": afdm_curves,
            "snr_at_fer01_db": {
                a: tb.estimate_snr_at_target_fer(afdm_grid, afdm_curves[a], target_fer=0.10, n_frames=n_afdm)
                for a in arm_names
            },
        },
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }

    tb.save_contract_json(
        Path(args.out_json),
        config={
            "probe": "G2_2bit_4x_oversamp_nearfar_v2",
            "primary_waveform": "OFDM",
            "scope_waveform": "AFDM",
            "Nr": 12,
            "N": 256,
            "OF": 4,
            "snr1_db": 28.0,
            "mod": "16-QAM",
            "n_frames": args.n_frames,
            "n_dev": args.n_dev,
            "workers": n_workers,
        },
        payload=payload,
    )
    print("G2_V2_VERDICT_SUMMARY:", json.dumps(payload["g2_verdict"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
