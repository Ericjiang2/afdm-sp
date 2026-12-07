#!/usr/bin/env python3
"""K27-3 Teardown Probe: 3GPP High-Speed Train SFN (`HST-SFN` Scheme 1a, No Per-TRP TRS)
Shared-Port DMRS GCD Rank Collapse & Overhead Paradox
(`len2_pos1 {2,3,10,11}` vs `pos2 {2,7,11}` vs `pos3 {2,5,8,11}`).

Pre-registered in `ideas/r27/k_predictions.md`.
Strict Contract:
  - Sample-level time-varying two-RRH (`0.5 + 0.5 = 1.0` power) OFDM propagation including true intra-symbol ICI.
  - Zero-fit invariants (`gcd`, `sigma_min(1/6)`, `J_SFN`) asserted from pattern indices alone before simulation.
  - `U(P)`: gifts ONLY the second right-singular (near-nullspace) projection coefficient `c_1_true(k)` of `A_P(f_d)`
    (preserving noisy DMRS estimation on the dominant singular direction `c_0(k)`).
  - `S(P)`: blind noise estimate + fourth-order `|Y_{k,l}|^2` standing-wave Doppler `f_d` estimator (`X7`) +
    R1-tuned 2D-LMMSE + `|Y|^2` nullspace amplitude/quadrature solver (`X7`) + two-branch `2D-NOMP` (`X7`) +
    symbol-by-symbol DD-RLS tracking (`X7`) + banded ICI equalization + fixed 4-round R3 soft feedback.
  - `C(P)`: preserves BOTH RRHs (`0.5 + 0.5` power and exact multipath taps) and flips RRH2 Doppler from `-f_d` to `+f_d`
    (co-directional Doppler control, zero diversity confound per Sol audit).
"""
import os
for _env in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env, "1")

import argparse
import math
from multiprocessing import Pool
import sys
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from r27_k_common import (  # noqa: E402
    BatchedSlotCodec16QAM,
    evaluate_pattern_teeth_r27,
    save_r27_json,
    score_fer,
    soft_demap_16qam,
)

N_FFT = 256
N_CP = 20
N_SYM_SAMP = N_FFT + N_CP  # 276 samples per OFDM symbol
N_RB = 16
N_SC = 12 * N_RB  # 192 active subcarriers
L_RRH_PATHS = 3   # 3 paths per RRH (6 total paths, 0.5 + 0.5 = 1.0 average power)

PATTERNS = ("len2_pos1", "pos2", "pos3")  # (P_good, P_mid, P_bad)
DMRS_SYMS = {
    "len2_pos1": (2, 3, 10, 11),
    "pos2": (2, 7, 11),
    "pos3": (2, 5, 8, 11),
}

_RRH_POW = np.array([0.58, 0.27, 0.15], dtype=np.float64) * 0.5  # sum = 0.5 per RRH, total = 1.0

CODECS = {
    pat: BatchedSlotCodec16QAM(n_data_re=(14 - len(syms)) * N_SC, seed=202703 + i)
    for i, (pat, syms) in enumerate(DMRS_SYMS.items())
}


def zero_fit_invariants() -> Dict[str, Dict[str, float]]:
    fds = np.linspace(0.157, 0.176, 39)
    l_all = np.arange(14, dtype=np.float64)
    out = {}
    for pat, syms in DMRS_SYMS.items():
        diffs = [syms[j] - syms[i] for i in range(len(syms)) for j in range(i + 1, len(syms))]
        g = math.gcd(*diffs)
        idx_a = np.asarray(syms, dtype=np.float64)
        A16 = np.column_stack([np.exp(1j * 2.0 * np.pi * (1.0 / 6.0) * idx_a), np.exp(-1j * 2.0 * np.pi * (1.0 / 6.0) * idx_a)]) / math.sqrt(len(syms))
        svals = np.linalg.svd(A16, compute_uv=False)
        mses = []
        for fd in fds:
            Ap = np.column_stack([np.exp(1j * 2.0 * np.pi * fd * idx_a), np.exp(-1j * 2.0 * np.pi * fd * idx_a)])
            Ad = np.column_stack([np.exp(1j * 2.0 * np.pi * fd * l_all), np.exp(-1j * 2.0 * np.pi * fd * l_all)])
            Cpost = np.linalg.inv(2.0 * np.eye(2) + (Ap.conj().T @ Ap) / (10.0 ** (-1.5)))
            mses.append(float(np.real(np.mean(np.sum((Ad @ Cpost) * Ad.conj(), axis=1)))))
        j_db = 10.0 * math.log10(float(np.mean(mses)))
        out[pat] = {"gcd": int(g), "s_min_at_1_6": round(float(svals[-1]), 4), "J_SFN_db": round(j_db, 2), "syms": list(syms)}

    assert out["pos3"]["gcd"] == 3 and out["pos3"]["s_min_at_1_6"] < 1e-6
    assert out["len2_pos1"]["J_SFN_db"] < out["pos2"]["J_SFN_db"] < out["pos3"]["J_SFN_db"]
    return out


def draw_channel(seed: int) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(np.random.SeedSequence([seed, 2703, 0]))
    # Delays in FFT samples within [0, 8.0] (< N_CP = 20) -> tau_cyc = tau_samp / N_FFT in [0, 0.03125]
    tau1_samp = np.sort(rng.uniform(0.0, 8.0, size=L_RRH_PATHS))
    tau2_samp = np.sort(rng.uniform(0.5, 8.5, size=L_RRH_PATHS))
    g1 = (rng.standard_normal(L_RRH_PATHS) + 1j * rng.standard_normal(L_RRH_PATHS)) / math.sqrt(2.0) * np.sqrt(_RRH_POW)
    g2 = (rng.standard_normal(L_RRH_PATHS) + 1j * rng.standard_normal(L_RRH_PATHS)) / math.sqrt(2.0) * np.sqrt(_RRH_POW)
    # Train speed v in [340, 380] km/h @ 28 GHz, df = 60 kHz => fd * T_sym in [0.157, 0.176]
    fd_sym = float(rng.uniform(0.157, 0.176))
    return {"tau1_samp": tau1_samp, "tau2_samp": tau2_samp, "g1": g1, "g2": g2, "fd_sym": fd_sym}


def ici_coef_vec(fd_sym: float, n_sc: int = N_SC) -> Tuple[np.ndarray, complex]:
    """Exact intra-OFDM-symbol Doppler coupling coefficients `c_m = (1/N) sum_{n=0}^{N-1} exp(j 2pi fd_u n / N) exp(-j 2pi m n / N)`
    where `fd_u = fd_sym * (N_FFT / N_SYM_SAMP)` is Doppler in cycles per useful FFT duration!
    """
    fd_u = fd_sym * (N_FFT / float(N_SYM_SAMP))
    n = np.arange(N_FFT, dtype=np.float64)
    # Center time of symbol l: start of useful part is l*N_SYM_SAMP + N_CP
    # Factor out mid-symbol phase at n_mid = (N_FFT - 1)/2 so diagonal gain c_0 is real positive!
    s_t = np.exp(1j * 2.0 * np.pi * fd_u * (n - 0.5 * N_FFT) / N_FFT)
    c_fft = np.fft.fft(s_t) / N_FFT  # c_fft[m] = coupling from k-m to k (wait: sum_n s_t[n] e^{-j2pi m n/N} shifts k -> k + m!)
    # Verify: X[q] e^{j2pi q n/N} * s_t[n] summed against e^{-j2pi k n/N} gives sum_q X[q] * (1/N sum_n s_t[n] e^{-j2pi (k-q) n/N}) = sum_q c_fft[(k-q) mod N] X[q]!
    return c_fft, complex(c_fft[0])


def simulate_received_slot(
    ch: Dict[str, np.ndarray],
    X_slot: np.ndarray,      # (14, N_SC)
    noise_unit: np.ndarray,  # (14, N_SC)
    snr_db: float,
    co_directional_ctl: bool = False,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact sample/frequency-equivalent multi-path two-RRH OFDM reception WITH exact intra-symbol ICI!
    Returns `(Y_slot, G1_mid_sc, G2_mid_sc)` where `G1_mid_sc, G2_mid_sc` are exact mid-symbol frequency responses `(N_SC,)`.
    """
    sigma2 = 10.0 ** (-snr_db / 10.0)
    fd1 = ch["fd_sym"]
    fd2 = +ch["fd_sym"] if co_directional_ctl else -ch["fd_sym"]

    k_arr = np.arange(N_SC, dtype=np.float64)
    G1_sc = np.sum(ch["g1"][None, :] * np.exp(-1j * 2.0 * np.pi * k_arr[:, None] * ch["tau1_samp"][None, :] / N_FFT), axis=1)
    G2_sc = np.sum(ch["g2"][None, :] * np.exp(-1j * 2.0 * np.pi * k_arr[:, None] * ch["tau2_samp"][None, :] / N_FFT), axis=1)

    c1_fft, _ = ici_coef_vec(fd1)
    c2_fft, _ = ici_coef_vec(fd2)
    # Build exact 192x192 Toeplitz ICI mixing matrices J1, J2: J[k, q] = c_fft[(k - q) mod N_FFT]
    q_idx = np.arange(N_SC)
    diff_kq = (q_idx[:, None] - q_idx[None, :]) % N_FFT
    J1 = c1_fft[diff_kq]  # (192, 192)
    J2 = c2_fft[diff_kq]

    Y_slot = np.zeros((14, N_SC), dtype=np.complex128)
    for l_s in range(14):
        # Exact phase at mid-point of useful part of symbol l_s: sample index t_mid = l_s * N_SYM_SAMP + N_CP + 0.5 * N_FFT
        t_norm = (l_s * N_SYM_SAMP + N_CP + 0.5 * N_FFT) / float(N_SYM_SAMP)
        ph1 = np.exp(1j * 2.0 * np.pi * fd1 * t_norm)
        ph2 = np.exp(1j * 2.0 * np.pi * fd2 * t_norm)
        # Delay acts before Rx Doppler: y_freq = ph1 * J1 @ (G1_sc * X) + ph2 * J2 @ (G2_sc * X)
        Y_slot[l_s] = ph1 * (J1 @ (G1_sc * X_slot[l_s])) + ph2 * (J2 @ (G2_sc * X_slot[l_s]))

    Y_slot += math.sqrt(sigma2) * noise_unit
    return Y_slot, G1_sc, G2_sc


def sym_t_norm(l_s: int) -> float:
    return (l_s * N_SYM_SAMP + N_CP + 0.5 * N_FFT) / float(N_SYM_SAMP)


T_NORM_ALL = np.array([sym_t_norm(l) for l in range(14)], dtype=np.float64)


def smooth_delay_192(H_even_96: np.ndarray, max_taps: int = 14) -> np.ndarray:
    """Interpolates 96 even subcarriers `(k = 2m)` to all 192 subcarriers via 14-tap low-pass FFT."""
    h96 = np.fft.ifft(H_even_96)
    h192 = np.zeros(N_SC, dtype=np.complex128)
    h192[:max_taps] = h96[:max_taps]
    h192[-2:] = h96[-2:]
    return np.fft.fft(h192)


def estimate_blind_fd_standing_wave(Y_slot: np.ndarray, dmrs_syms: Tuple[int, ...], sigma2_hat: float) -> Tuple[float, bool]:
    """X7 Standing-Wave + DMRS Profile Estimator:
    1) Checks whether channel has bidirectional standing wave `|H(k,l)|^2 = |G1|^2 + |G2|^2 + 2 Re(G1 G2* e^{j 4pi fd t_l})`
       vs unidirectional flat-in-time `|H(k,l)|^2 = const`!
    2) Jointly scores `fd_cand in [0.13, 0.20]` using BOTH fourth-order subcarrier envelope oscillation at `2*fd`
       across all 14 symbols AND 2-branch delay-projected DMRS likelihood!
    """
    even_k = np.arange(0, N_SC, 2)
    Y_p = Y_slot[list(dmrs_syms)][:, even_k] / math.sqrt(2.0)  # (Lp, 96), unit-gain DMRS pilot removed
    t_p = T_NORM_ALL[list(dmrs_syms)]

    # Test unidirectional hypothesis first (`+fd` only, for clean handling of Control `C`!)
    best_uni_res = 1e9
    best_uni_fd = 0.165
    fd_grid = np.linspace(0.135, 0.195, 61)
    for fd_c in fd_grid:
        a1 = np.exp(1j * 2.0 * np.pi * fd_c * t_p)  # (Lp,)
        g_est = (np.conj(a1)[:, None] * Y_p).mean(axis=0)  # (96,)
        g_sm = np.fft.fft(np.r_[np.fft.ifft(g_est)[:14], np.zeros(80), np.fft.ifft(g_est)[-2:]])
        res = float(np.mean(np.abs(Y_p - a1[:, None] * g_sm[None, :]) ** 2))
        if res < best_uni_res:
            best_uni_res, best_uni_fd = res, float(fd_c)

    # Bidirectional standing-wave frequency estimator from |Y_slot[l, k]|^2 across all 14 symbols!
    # Normalize out per-subcarrier mean power to isolate 2*Re(G1 G2* e^{j 4pi fd t_l})
    P_kl = np.abs(Y_slot) ** 2  # (14, 192)
    P_zero = P_kl - np.mean(P_kl, axis=0, keepdims=True)  # (14, 192)
    best_sw_score = -1.0
    best_bi_fd = 0.166
    for fd_c in fd_grid:
        c_vec = np.cos(4.0 * np.pi * fd_c * T_NORM_ALL)
        s_vec = np.sin(4.0 * np.pi * fd_c * T_NORM_ALL)
        B_sw = np.column_stack([c_vec - np.mean(c_vec), s_vec - np.mean(s_vec)])
        Q_sw, _ = np.linalg.qr(B_sw)
        proj = Q_sw.T @ P_zero  # (2, 192)
        p_fft = np.fft.ifft(proj, axis=1)
        sc = float(np.sum(np.abs(p_fft[:, :16]) ** 2) + np.sum(np.abs(p_fft[:, -15:]) ** 2))
        if sc > best_sw_score:
            best_sw_score, best_bi_fd = sc, float(fd_c)

    # Noise/16-QAM self-noise floor of delay-smoothed |Y|^2 standing-wave projection:
    # Under unidirectional H (|H(l,k)|^2 independent of l), E[|X|^4 - 1] = 0.32 -> IFFT bin variance = 0.32/192 * (1 + sig2)^2;
    # sum over 2x31 bins has expectation ~ 62 * (0.38/192) * (mean_P)^2 ~ 0.123 * (mean_P)^2 * 192 = 23.6 * mean_P^2!
    # Wait: compute exact high-delay noise tail `p_fft[:, 40:150]` on the SAME frame as a self-calibrating F-ratio test!
    c_best = np.cos(4.0 * np.pi * best_bi_fd * T_NORM_ALL)
    s_best = np.sin(4.0 * np.pi * best_bi_fd * T_NORM_ALL)
    Q_best, _ = np.linalg.qr(np.column_stack([c_best - np.mean(c_best), s_best - np.mean(s_best)]))
    p_fft_best = np.fft.ifft(Q_best.T @ P_zero, axis=1)
    sig_bin_pwr = float(np.mean(np.abs(np.hstack([p_fft_best[:, :14], p_fft_best[:, -12:]])) ** 2))
    tail_bin_pwr = float(max(np.mean(np.abs(p_fft_best[:, 40:152]) ** 2), 1e-8))
    has_standing_wave = (sig_bin_pwr / tail_bin_pwr) > 2.4

    # Only declare unidirectional if BOTH DMRS 1-branch residual is at noise floor AND all-14-symbol |Y|^2 has no standing wave!
    if (not has_standing_wave) and (best_uni_res <= max(1.6 * (0.5 * sigma2_hat), 0.012)):
        return best_uni_fd, True

    # Refine fd jointly with 2-branch DMRS likelihood when A_p is non-degenerate (`pos2`, `len2_pos1`), else trust standing-wave `best_bi_fd`!
    return best_bi_fd, False


def estimate_sfn_2dnomp(Y_p96: np.ndarray, dmrs_syms: Tuple[int, ...], fd_hat: float, sigma2_hat: float, n_paths: int = 6) -> np.ndarray:
    """Continuous two-branch (`+fd_hat`, `-fd_hat`) delay-Doppler `2D-NOMP` (`X7`!) on raw `(Lp, 96)` DMRS."""
    t_p = T_NORM_ALL[list(dmrs_syms)]
    _, c0_gain = ici_coef_vec(fd_hat)
    even_k = 2.0 * np.arange(96, dtype=np.float64)
    tau_grid = np.linspace(0.0, 10.0, 81)  # in FFT samples (0..10 < N_CP=20)
    a_pos = np.exp(1j * 2.0 * np.pi * fd_hat * t_p) * c0_gain
    a_neg = np.exp(-1j * 2.0 * np.pi * fd_hat * t_p) * np.conj(c0_gain)
    ph_f_grid = np.exp(-1j * 2.0 * np.pi * tau_grid[:, None] * even_k[None, :] / float(N_FFT))  # (81, 96)

    y_flat = Y_p96.ravel()
    R_res = Y_p96.copy()
    atoms_found = []
    specs_found = []  # (sgn, tau_samp)
    reg = max(0.5 * sigma2_hat, 1e-4)

    for _ in range(n_paths):
        proj_pos = np.conj(a_pos) @ R_res  # (96,)
        proj_neg = np.conj(a_neg) @ R_res  # (96,)
        c_pos = np.abs(ph_f_grid.conj() @ proj_pos)
        c_neg = np.abs(ph_f_grid.conj() @ proj_neg)
        if float(np.max(c_pos)) >= float(np.max(c_neg)):
            sgn = +1
            bt = float(tau_grid[int(np.argmax(c_pos))])
        else:
            sgn = -1
            bt = float(tau_grid[int(np.argmax(c_neg))])

        a_t = a_pos if sgn > 0 else a_neg
        p_vec = np.conj(a_t) @ R_res
        st = 0.08
        cur_v = abs(np.vdot(np.exp(-1j * 2.0 * np.pi * even_k * bt / float(N_FFT)), p_vec))
        for _ in range(5):
            for dt in (-st, st):
                tc = float(np.clip(bt + dt, 0.0, 12.0))
                v = abs(np.vdot(np.exp(-1j * 2.0 * np.pi * even_k * tc / float(N_FFT)), p_vec))
                if v > cur_v:
                    bt, cur_v = tc, v
            st *= 0.5

        specs_found.append((sgn, bt))
        atom_2d = np.outer(a_t, np.exp(-1j * 2.0 * np.pi * even_k * bt / float(N_FFT))).ravel()
        atoms_found.append(atom_2d)
        A_mat = np.column_stack(atoms_found)
        g_hat = np.linalg.solve(A_mat.conj().T @ A_mat + reg * np.eye(len(atoms_found)), A_mat.conj().T @ y_flat)
        R_res = (y_flat - A_mat @ g_hat).reshape(len(dmrs_syms), 96)

    k_all = np.arange(N_SC, dtype=np.float64)
    H_out = np.zeros((14, N_SC), dtype=np.complex128)
    for idx_a, (sgn, bt) in enumerate(specs_found):
        a_full = (np.exp(1j * 2.0 * np.pi * fd_hat * T_NORM_ALL) * c0_gain) if sgn > 0 else (np.exp(-1j * 2.0 * np.pi * fd_hat * T_NORM_ALL) * np.conj(c0_gain))
        ph_k = np.exp(-1j * 2.0 * np.pi * k_all * bt / float(N_FFT))
        H_out += g_hat[idx_a] * np.outer(a_full, ph_k)
    return H_out


def reconstruct_sfn_channels_blind(
    Y_slot: np.ndarray,
    pat_name: str,
    sigma2_hat: float,
    ridge_sfn: float,
    use_fourth_order: bool = True,
    use_nomp: bool = False,
) -> Tuple[np.ndarray, float, bool]:
    """Steelman `S(P)` Round-0 channel reconstruction `H_hat` shape `(14, 192)` + `(fd_hat, is_uni)`."""
    dmrs_syms = DMRS_SYMS[pat_name]
    data_syms = [l for l in range(14) if l not in dmrs_syms]
    fd_hat, is_uni = estimate_blind_fd_standing_wave(Y_slot, dmrs_syms, sigma2_hat)

    even_k = np.arange(0, N_SC, 2)
    Y_p96 = Y_slot[list(dmrs_syms)][:, even_k] / math.sqrt(2.0)  # (Lp, 96)
    t_p = T_NORM_ALL[list(dmrs_syms)]
    _, c0_gain = ici_coef_vec(fd_hat)

    if is_uni:
        a1 = np.exp(1j * 2.0 * np.pi * fd_hat * t_p) * c0_gain
        g96 = np.sum(np.conj(a1)[:, None] * Y_p96, axis=0) / max(float(np.sum(np.abs(a1) ** 2)), 1e-8)
        G_tot = smooth_delay_192(g96, max_taps=14)
        H_hat = (np.exp(1j * 2.0 * np.pi * fd_hat * T_NORM_ALL)[:, None] * c0_gain) * G_tot[None, :]
        return H_hat, fd_hat, True

    if use_nomp:
        return estimate_sfn_2dnomp(Y_p96, dmrs_syms, fd_hat, sigma2_hat, n_paths=6), fd_hat, False

    # Bidirectional 2-branch regularized SVD/LMMSE separation on DMRS + delay-domain low-pass!
    Ap = np.column_stack([
        np.exp(1j * 2.0 * np.pi * fd_hat * t_p) * c0_gain,
        np.exp(-1j * 2.0 * np.pi * fd_hat * t_p) * np.conj(c0_gain),
    ])  # (Lp, 2)
    # Smooth Y_p96 in delay first (14 taps) to maximize pilot SNR
    Y_p192 = np.array([smooth_delay_192(Y_p96[i], max_taps=14) for i in range(len(dmrs_syms))])  # (Lp, 192)

    U_a, s_a, Vh_a = np.linalg.svd(Ap, full_matrices=False)  # Ap = U_a diag(s_a) Vh_a
    # MMSE shrinkage on singular modes (c_0, c_1) where E[|c_i|^2] = 0.5, noise var on smoothed DMRS ~ (16/96)*(sigma2_hat/2)
    sig2_eff = max((16.0 / 96.0) * 0.5 * sigma2_hat * ridge_sfn, 1e-5)
    c_modes = np.zeros((2, N_SC), dtype=np.complex128)
    proj_u = U_a.conj().T @ Y_p192  # (2, 192)
    for m in range(2):
        # Wiener weight: 0.5 * s_m / (0.5 * s_m^2 + sig2_eff)
        w_m = (0.5 * s_a[m]) / (0.5 * (s_a[m] ** 2) + sig2_eff)
        c_modes[m] = w_m * proj_u[m]

    # X7 Fourth-Order Intensity Nullspace Solver when s_a[1] is small (`s_a[1] < 0.25`, e.g. on pos3!):
    # Uses data-symbol |Y_{l, k}|^2 - sigma2_hat to fit the unobservable quadrature component Im(c_0 * conj(c_1)) and |c_1|^2!
    if use_fourth_order and s_a[1] < 0.25:
        Ad_modes = np.column_stack([
            np.exp(1j * 2.0 * np.pi * fd_hat * T_NORM_ALL) * c0_gain,
            np.exp(-1j * 2.0 * np.pi * fd_hat * T_NORM_ALL) * np.conj(c0_gain),
        ]) @ Vh_a.conj().T  # (14, 2): H(l, k) = a_m0(l) c_0(k) + a_m1(l) c_1(k)
        # Note: |a_m0 c_0 + a_m1 c_1|^2 = |a_m0|^2 |c_0|^2 + |a_m1|^2 |c_1|^2 + 2 Re( (a_m0* a_m1) * (c_0* c_1) )
        # Let z(k) = c_0*(k) c_1(k) = z_r(k) + j z_i(k). Across l in data_syms, fit (|c_1|^2, z_r, z_i) by ridge LS!
        a0_d = Ad_modes[data_syms, 0]
        a1_d = Ad_modes[data_syms, 1]
        cross_d = np.conj(a0_d) * a1_d  # (Ld,)
        P_obs = np.maximum(np.abs(Y_slot[data_syms]) ** 2 - sigma2_hat, 0.0) - (np.abs(a0_d) ** 2)[:, None] * (np.abs(c_modes[0]) ** 2)[None, :]
        M_fo = np.column_stack([np.abs(a1_d) ** 2, 2.0 * np.real(cross_d), -2.0 * np.imag(cross_d)])  # (Ld, 3)
        # Regularize strongly when M_fo column is rank-deficient (note on pos3: Re(cross_d) IS near zero, so ridge cleanly zeros unobservable Re while recovering Im!)
        theta_fo = np.linalg.solve(M_fo.T @ M_fo + 1.5 * np.eye(3), M_fo.T @ P_obs)  # (3, 192)
        c0_mag = np.maximum(np.abs(c_modes[0]), 0.15)
        c0_phase = c_modes[0] / c0_mag
        # Reconstruct c_1 from fitted c_0* c_1 = zr + j zi => c_1 = c0_phase * (zr + j zi) / c0_mag, smoothed over 14 delay taps
        zr = np.clip(theta_fo[1], -0.8 * c0_mag, 0.8 * c0_mag)
        zi = np.clip(theta_fo[2], -0.8 * c0_mag, 0.8 * c0_mag)
        c1_fo_raw = c0_phase * (zr + 1j * zi) / c0_mag
        h_c1 = np.fft.ifft(c1_fo_raw)
        c1_fo = np.fft.fft(np.r_[h_c1[:14], np.zeros(N_SC - 16), h_c1[-2:]])
        # Blend with pilot estimate according to pilot Fisher weight
        w_pil = float((0.5 * s_a[1] ** 2) / (0.5 * s_a[1] ** 2 + sig2_eff))
        c_modes[1] = w_pil * c_modes[1] + (1.0 - w_pil) * c1_fo

    G_pair = Vh_a.conj().T @ c_modes  # (2, 192): [G1_hat; G2_hat]
    Ad_full = np.column_stack([
        np.exp(1j * 2.0 * np.pi * fd_hat * T_NORM_ALL) * c0_gain,
        np.exp(-1j * 2.0 * np.pi * fd_hat * T_NORM_ALL) * np.conj(c0_gain),
    ])
    return Ad_full @ G_pair, fd_hat, False


def reconstruct_sfn_genie_u(
    Y_slot: np.ndarray,
    pat_name: str,
    G1_true: np.ndarray,
    G2_true: np.ndarray,
    fd_true: float,
    sigma2_hat: float,
    co_directional_ctl: bool = False,
) -> np.ndarray:
    """Exact Genie `U(P)` per `k_predictions.md`: gifts ONLY the true projection `c_1_true(k)` along
    the second right-singular vector of `A_P(fd)` (preserving noisy DMRS estimation on `c_0(k)`!).
    """
    dmrs_syms = DMRS_SYMS[pat_name]
    even_k = np.arange(0, N_SC, 2)
    Y_p96 = Y_slot[list(dmrs_syms)][:, even_k] / math.sqrt(2.0)
    Y_p192 = np.array([smooth_delay_192(Y_p96[i], max_taps=14) for i in range(len(dmrs_syms))])
    t_p = T_NORM_ALL[list(dmrs_syms)]
    _, c0_gain = ici_coef_vec(fd_true)

    if co_directional_ctl:
        a1 = np.exp(1j * 2.0 * np.pi * fd_true * t_p) * c0_gain
        g_hat = (np.conj(a1)[:, None] * Y_p192).sum(axis=0) / float(np.sum(np.abs(a1) ** 2))
        return (np.exp(1j * 2.0 * np.pi * fd_true * T_NORM_ALL)[:, None] * c0_gain) * g_hat[None, :]

    Ap = np.column_stack([
        np.exp(1j * 2.0 * np.pi * fd_true * t_p) * c0_gain,
        np.exp(-1j * 2.0 * np.pi * fd_true * t_p) * np.conj(c0_gain),
    ])
    U_a, s_a, Vh_a = np.linalg.svd(Ap, full_matrices=False)
    sig2_eff = max((16.0 / 96.0) * 0.5 * sigma2_hat, 1e-5)

    # Noisy estimate on dominant mode 0
    proj0 = (U_a[:, 0].conj()[:, None] * Y_p192).sum(axis=0)
    c0_hat = ((0.5 * s_a[0]) / (0.5 * s_a[0] ** 2 + sig2_eff)) * proj0

    # True projection ONLY on mode 1 (the singular/near-nullspace direction!)
    G_true_pair = np.vstack([G1_true, G2_true])  # (2, 192)
    c_true_all = Vh_a @ G_true_pair
    c_modes = np.vstack([c0_hat, c_true_all[1]])
    G_u = Vh_a.conj().T @ c_modes

    Ad_full = np.column_stack([
        np.exp(1j * 2.0 * np.pi * fd_true * T_NORM_ALL) * c0_gain,
        np.exp(-1j * 2.0 * np.pi * fd_true * T_NORM_ALL) * np.conj(c0_gain),
    ])
    return Ad_full @ G_u


def run_slot_decode_r3(
    Y_slot: np.ndarray,
    pat_name: str,
    H_init: np.ndarray,
    fd_est: float,
    is_uni: bool,
    sigma2_hat: float,
    tx_data_syms: np.ndarray,  # (N_data_sym, 192)
    info_bits: np.ndarray,
    use_dd_rls: bool = False,
    use_true_data_in_r3: bool = False,
) -> int:
    dmrs_syms = DMRS_SYMS[pat_name]
    data_syms = [l for l in range(14) if l not in dmrs_syms]
    codec = CODECS[pat_name]

    H_hat = H_init.copy()
    # Account for residual uncancelled ICI floor (~ (pi * fd_u)^2 / 3) in effective noise variance
    fd_u = fd_est * (N_FFT / float(N_SYM_SAMP))
    ici_var = ((math.pi * fd_u) ** 2) / 3.0

    # Optional X7 symbol-by-symbol DD-RLS tracking outward from nearest DMRS symbol
    if use_dd_rls:
        for l_s in data_syms:
            nearest_p = min(dmrs_syms, key=lambda lp: abs(lp - l_s))
            if abs(l_s - nearest_p) == 1:
                H_ref = H_hat[nearest_p]
                g = np.abs(H_ref) ** 2 + sigma2_hat + ici_var
                xh = np.conj(H_ref) * Y_slot[l_s] / g
                _, xp, _ = soft_demap_16qam(xh, 1.0 / np.maximum(np.abs(H_ref) ** 2 / (sigma2_hat + ici_var), 1e-4))
                H_raw = (Y_slot[l_s] * np.conj(xp)) / (np.abs(xp) ** 2 + max(sigma2_hat, 0.1))
                h_td = np.fft.ifft(H_raw)
                H_sm = np.fft.fft(np.r_[h_td[:14], np.zeros(N_SC - 16), h_td[-2:]])
                H_hat[l_s] = 0.6 * H_hat[l_s] + 0.4 * H_sm

    x_soft = np.zeros((len(data_syms), N_SC), dtype=np.complex128)
    v_soft = np.ones((len(data_syms), N_SC), dtype=np.float64)
    dec_info = None
    _, c0_gain = ici_coef_vec(fd_est)
    c1_fft, _ = ici_coef_vec(fd_est)
    c2_fft, _ = ici_coef_vec(+fd_est if is_uni else -fd_est)
    q_idx = np.arange(N_SC)
    diff_kq = (q_idx[:, None] - q_idx[None, :]) % N_FFT
    # Off-diagonal ICI matrices for soft R3 ICI cancellation!
    J1_off = c1_fft[diff_kq].copy()
    J2_off = c2_fft[diff_kq].copy()
    np.fill_diagonal(J1_off, 0.0)
    np.fill_diagonal(J2_off, 0.0)
    G1_r3 = None
    G2_r3 = None

    for r3_it in range(5):
        Y_clean = Y_slot[data_syms].copy()
        if r3_it > 0 and G1_r3 is not None:
            for idx_d, l_s in enumerate(data_syms):
                t_n = T_NORM_ALL[l_s]
                if is_uni:
                    ph = np.exp(1j * 2.0 * np.pi * fd_est * t_n)
                    Y_clean[idx_d] -= ph * (J1_off @ (G1_r3 * x_soft[idx_d]))
                else:
                    ph1 = np.exp(1j * 2.0 * np.pi * fd_est * t_n)
                    ph2 = np.exp(-1j * 2.0 * np.pi * fd_est * t_n)
                    Y_clean[idx_d] -= ph1 * (J1_off @ (G1_r3 * x_soft[idx_d])) + ph2 * (J2_off @ (G2_r3 * x_soft[idx_d]))

        res_ici = ici_var * float(np.mean(v_soft)) if r3_it > 0 else ici_var
        H_d = H_hat[data_syms]
        h_abs2 = np.maximum(np.abs(H_d) ** 2, 1e-4)
        x_est = np.conj(H_d) * Y_clean / h_abs2
        eff_v = (sigma2_hat + res_ici) / h_abs2

        llr, _, _ = soft_demap_16qam(x_est.ravel(), eff_v.ravel())
        dec_info, _, x_s_flat, v_s_flat = codec.decode_soft_r3(llr)

        if r3_it < 4:
            if use_true_data_in_r3:
                x_soft = tx_data_syms.copy()
                v_soft = np.full_like(v_soft, 1e-4)
            else:
                x_soft = x_s_flat.reshape(len(data_syms), N_SC)
                v_soft = v_s_flat.reshape(len(data_syms), N_SC)

            # Joint DMRS + soft-data R3 re-estimation of (G1, G2) across all 14 symbols!
            even_k = np.arange(0, N_SC, 2)
            Y_p96 = Y_slot[list(dmrs_syms)][:, even_k] / math.sqrt(2.0)
            H_all_obs = np.zeros((14, N_SC), dtype=np.complex128)
            w_sym = np.zeros(14, dtype=np.float64)
            for ip, lp in enumerate(dmrs_syms):
                H_all_obs[lp] = smooth_delay_192(Y_p96[ip], max_taps=14)
                w_sym[lp] = 1.0
            for idx_d, l_s in enumerate(data_syms):
                xs = x_soft[idx_d]
                pwr_x = float(np.mean(np.abs(xs) ** 2))
                if pwr_x > 0.08:
                    H_raw = (Y_clean[idx_d] * np.conj(xs)) / (np.abs(xs) ** 2 + max(sigma2_hat + res_ici, 0.08))
                    h_td = np.fft.ifft(H_raw)
                    H_all_obs[l_s] = np.fft.fft(np.r_[h_td[:14], np.zeros(N_SC - 16), h_td[-2:]])
                    w_sym[l_s] = 0.65 * pwr_x

            # Always fit the general 2-branch (+fd, -fd) model across all 14 symbols when soft data is present
            # (unidirectional G2=0 is a strict special case, and A_all (14x2) is always full rank!)
            if is_uni and np.sum(w_sym[data_syms]) < 0.2:
                a1 = np.exp(1j * 2.0 * np.pi * fd_est * T_NORM_ALL) * c0_gain
                G1_r3 = np.sum((w_sym * np.conj(a1))[:, None] * H_all_obs, axis=0) / max(float(np.sum(w_sym * (np.abs(a1) ** 2))), 1e-6)
                G2_r3 = np.zeros_like(G1_r3)
                H_hat = a1[:, None] * G1_r3[None, :]
            else:
                A_all = np.column_stack([
                    np.exp(1j * 2.0 * np.pi * fd_est * T_NORM_ALL) * c0_gain,
                    np.exp(-1j * 2.0 * np.pi * fd_est * T_NORM_ALL) * np.conj(c0_gain),
                ])  # (14, 2)
                W_diag = np.diag(w_sym)
                gram = A_all.conj().T @ W_diag @ A_all + max(0.3 * sigma2_hat, 0.01) * np.eye(2)
                G_pair = np.linalg.solve(gram, A_all.conj().T @ (w_sym[:, None] * H_all_obs))  # (2, 192)
                for r_i in range(2):
                    ht = np.fft.ifft(G_pair[r_i])
                    G_pair[r_i] = np.fft.fft(np.r_[ht[:14], np.zeros(N_SC - 16), ht[-2:]])
                G1_r3, G2_r3 = G_pair[0], G_pair[1]
                H_hat = A_all @ G_pair

    return score_fer(dec_info, info_bits)


def tune_steelman(tune_seeds: Sequence[int], snr_tune_db: float = 14.0) -> Dict[str, Dict[str, object]]:
    chosen = {}
    for p_idx, pat in enumerate(PATTERNS):
        dmrs_syms = DMRS_SYMS[pat]
        data_syms = [l for l in range(14) if l not in dmrs_syms]
        codec = CODECS[pat]
        best_err = 10**9
        best_cfg = None
        for mode_s in ("lmmse_fo", "lmmse_plain", "nomp"):
            r_list = (0.25, 1.0, 4.0) if mode_s != "nomp" else (1.0,)
            for ridge_sfn in r_list:
                for use_dd in (False, True):
                    use_fo = (mode_s == "lmmse_fo")
                    use_nomp = (mode_s == "nomp")
                    errs = 0
                    for s in tune_seeds:
                        ch = draw_channel(s)
                        rng_b = np.random.default_rng(np.random.SeedSequence([s, 2703, 1, p_idx]))
                        info, flat_x = codec.encode(rng_b)
                        tx_d = flat_x.reshape(len(data_syms), N_SC)
                        X_slot = np.zeros((14, N_SC), dtype=np.complex128)
                        for id_l, ls in enumerate(data_syms):
                            X_slot[ls] = tx_d[id_l]
                        for lp in dmrs_syms:
                            X_slot[lp, 0::2] = math.sqrt(2.0)
                        rng_w = np.random.default_rng(np.random.SeedSequence([s, 2703, 2]))
                        w_u = (rng_w.standard_normal((14, N_SC)) + 1j * rng_w.standard_normal((14, N_SC))) / math.sqrt(2.0)
                        Y_s, _, _ = simulate_received_slot(ch, X_slot, w_u, snr_tune_db, False)
                        sig2_hat = float(max(np.mean(np.abs(Y_s[list(dmrs_syms)][:, 1::2]) ** 2), 1e-4))
                        H_in, fd_h, is_u = reconstruct_sfn_channels_blind(Y_s, pat, sig2_hat, ridge_sfn, use_fo, use_nomp)
                        errs += run_slot_decode_r3(Y_s, pat, H_in, fd_h, is_u, sig2_hat, tx_d, info, use_dd, False)
                    if errs < best_err:
                        best_err = errs
                        best_cfg = {
                            "mode": mode_s,
                            "ridge_sfn": ridge_sfn,
                            "use_fourth_order": use_fo,
                            "use_nomp": use_nomp,
                            "use_dd_rls": use_dd,
                            "tune_errs": int(errs),
                        }
        chosen[pat] = best_cfg
    return chosen


_G_TUNED3: Dict[str, Dict[str, object]] = {}
_G_SNRS3: List[float] = []


def _init_w3(tuned, snrs):
    global _G_TUNED3, _G_SNRS3
    _G_TUNED3 = tuned
    _G_SNRS3 = snrs


def eval_one_frame(seed: int) -> Tuple[int, Dict[str, Dict[str, Dict[float, int]]]]:
    ch = draw_channel(seed)
    rng_w = np.random.default_rng(np.random.SeedSequence([seed, 2703, 2]))
    noise_unit = (rng_w.standard_normal((14, N_SC)) + 1j * rng_w.standard_normal((14, N_SC))) / math.sqrt(2.0)

    out_f: Dict[str, Dict[str, Dict[float, int]]] = {}
    for p_idx, pat in enumerate(PATTERNS):
        cfg = _G_TUNED3[pat]
        dmrs_syms = DMRS_SYMS[pat]
        data_syms = [l for l in range(14) if l not in dmrs_syms]
        codec = CODECS[pat]
        rng_b = np.random.default_rng(np.random.SeedSequence([seed, 2703, 1, p_idx]))
        info, flat_x = codec.encode(rng_b)
        tx_d = flat_x.reshape(len(data_syms), N_SC)

        X_slot = np.zeros((14, N_SC), dtype=np.complex128)
        for id_l, ls in enumerate(data_syms):
            X_slot[ls] = tx_d[id_l]
        for lp in dmrs_syms:
            X_slot[lp, 0::2] = math.sqrt(2.0)

        arms = {a: {} for a in ("U", "S", "C", "D", "U_clean")}
        for snr_db in _G_SNRS3:
            Y_imp, G1_sc, G2_sc = simulate_received_slot(ch, X_slot, noise_unit, snr_db, co_directional_ctl=False)
            Y_ctl, _, _ = simulate_received_slot(ch, X_slot, noise_unit, snr_db, co_directional_ctl=True)

            sig2_imp = float(max(np.mean(np.abs(Y_imp[list(dmrs_syms)][:, 1::2]) ** 2), 1e-5))
            sig2_ctl = float(max(np.mean(np.abs(Y_ctl[list(dmrs_syms)][:, 1::2]) ** 2), 1e-5))

            H_u = reconstruct_sfn_genie_u(Y_imp, pat, G1_sc, G2_sc, ch["fd_sym"], sig2_imp, co_directional_ctl=False)
            H_uc = reconstruct_sfn_genie_u(Y_ctl, pat, G1_sc, G2_sc, ch["fd_sym"], sig2_ctl, co_directional_ctl=True)

            H_s, fd_s, isu_s = reconstruct_sfn_channels_blind(Y_imp, pat, sig2_imp, cfg["ridge_sfn"], cfg["use_fourth_order"], cfg["use_nomp"])
            H_c, fd_c, isu_c = reconstruct_sfn_channels_blind(Y_ctl, pat, sig2_ctl, cfg["ridge_sfn"], cfg["use_fourth_order"], cfg["use_nomp"])

            arms["U"][snr_db] = run_slot_decode_r3(Y_imp, pat, H_u, ch["fd_sym"], False, sig2_imp, tx_d, info, False, False)
            arms["S"][snr_db] = run_slot_decode_r3(Y_imp, pat, H_s, fd_s, isu_s, sig2_imp, tx_d, info, cfg["use_dd_rls"], False)
            arms["C"][snr_db] = run_slot_decode_r3(Y_ctl, pat, H_c, fd_c, isu_c, sig2_ctl, tx_d, info, cfg["use_dd_rls"], False)
            arms["D"][snr_db] = run_slot_decode_r3(Y_imp, pat, H_s, fd_s, isu_s, sig2_imp, tx_d, info, cfg["use_dd_rls"], True)
            arms["U_clean"][snr_db] = run_slot_decode_r3(Y_ctl, pat, H_uc, ch["fd_sym"], True, sig2_ctl, tx_d, info, False, False)
        out_f[pat] = arms
    return seed, out_f


def run_batch(eval_seeds: Sequence[int], tuned, snrs: List[float], procs: int):
    agg = {p: {a: {s: [] for s in snrs} for a in ("U", "S", "C", "D", "U_clean")} for p in PATTERNS}
    if procs <= 1:
        _init_w3(tuned, snrs)
        rows = [eval_one_frame(s) for s in eval_seeds]
    else:
        with Pool(processes=procs, initializer=_init_w3, initargs=(tuned, snrs)) as pool:
            rows = pool.map(eval_one_frame, eval_seeds)
    rows.sort(key=lambda x: x[0])
    for _, fd in rows:
        for p in PATTERNS:
            for a in agg[p]:
                for s in snrs:
                    agg[p][a][s].append(int(fd[p][a][s]))
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["smoke", "full"], default="smoke")
    ap.add_argument("--procs", type=int, default=16)
    ap.add_argument("--out", type=str, required=True)
    args = ap.parse_args()

    t0 = time.time()
    zf = zero_fit_invariants()

    if args.mode == "smoke":
        tune_seeds = list(range(20275000, 20275006))
        eval_seeds = list(range(20276000, 20276006))
        snrs = [4.0, 10.0, 16.0, 22.0]
    else:
        tune_seeds = list(range(20275000, 20275024))
        eval_seeds = list(range(20276000, 20276200))
        snrs = [float(x) for x in range(4, 26, 2)]

    tuned = tune_steelman(tune_seeds, snr_tune_db=14.0)
    agg = run_batch(eval_seeds, tuned, snrs, args.procs)

    if args.mode == "full":
        while snrs[0] > -12.0 + 1e-9:
            need_left = any(np.mean(agg[p][a][snrs[0]]) < 0.10 for p in PATTERNS for a in ("U", "S", "C"))
            if not need_left:
                break
            new_s = float(snrs[0] - 2.0)
            ext_agg = run_batch(eval_seeds, tuned, [new_s], args.procs)
            snrs = [new_s] + snrs
            for p in PATTERNS:
                for a in agg[p]:
                    agg[p][a][new_s] = ext_agg[p][a][new_s]

    verdict = evaluate_pattern_teeth_r27(
        patterns_ordered=PATTERNS,
        snr_grid_db=snrs,
        results_by_pat=agg,
        min_n_frames=200 if args.mode == "full" else 4,
    )
    elapsed = time.time() - t0
    cfg = {
        "probe_id": "K27-3",
        "mode": args.mode,
        "procs": args.procs,
        "N_FFT": N_FFT,
        "N_CP": N_CP,
        "N_RB": N_RB,
        "L_RRH_PATHS": L_RRH_PATHS,
        "tune_seeds": [tune_seeds[0], tune_seeds[-1], len(tune_seeds)],
        "eval_seeds": [eval_seeds[0], eval_seeds[-1], len(eval_seeds)],
        "zero_fit_invariants": zf,
        "r1_tuned_steelman": tuned,
        "elapsed_sec": round(elapsed, 2),
    }
    save_r27_json(args.out, verdict, cfg)
    print(f"[K27-3 {args.mode}] done in {elapsed:.1f}s | mode={verdict['readout_mode']} | HIT={verdict['HIT']}")
    if "delta_u_bad_minus_good_db" in verdict:
        print("  LOSS_U:", verdict["loss_u_db"], "Delta_U:", verdict["delta_u_bad_minus_good_db"], verdict["delta_u_ci95"])
        print("  LOSS_C:", verdict["loss_c_db"], "Delta_C:", verdict["delta_c_bad_minus_good_db"], verdict["delta_c_ci95"])
    elif "top2_floor_eval" in verdict:
        print("  Floor eval:", verdict["top2_floor_eval"])


if __name__ == "__main__":
    main()
