#!/usr/bin/env python3
"""
L2 Benchmark & Verification Script for I-20261205-g10 (v2 — Post Pre-L2 Audit):
  Splitting-Free Parseval Frame-Harmonic First-Order Candidate Generation +
  Monotone Feasible Acceptance + Positive-Only Dual Cone Ascent (SF-FH-PDCA)
  for 1-Bit MIMO-OFDM DFRC.

Anchor:
  C. Huang, M. Shao, and Y.-F. Liu, "Efficient Transmit Waveform Design for
  MIMO-OFDM DFRC Systems with 1-Bit DACs," arXiv:2609.36745v1, Sep 2026.

Usage (single physical core, single-thread BLAS):
  OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 \
    taskset -c 0 /opt/anaconda3/bin/python l2_I-20261205-g10.py --mode dev --out dev_summary_g10.json
  OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 \
    taskset -c 0 /opt/anaconda3/bin/python l2_I-20261205-g10.py --mode holdout --out summary_I-20261205-g10.json
"""

import argparse
import hashlib
import json
import os
import platform
import sys
import time
import numpy as np
from scipy.special import erfc, erfcinv
from scipy.optimize import linprog, milp, LinearConstraint, Bounds


# =============================================================================
# 1. System Model, Operators, Exact Multi-Target EFIM/RCRB, Exact Analytical SER
# =============================================================================

def proj_1bit(z, eta):
    sr = np.where(z.real >= 0.0, 1.0, -1.0)
    si = np.where(z.imag >= 0.0, 1.0, -1.0)
    return eta * (sr + 1j * si)


def fast_C_xF(C, xF):
    """Exact Re(C_n xF_n) for all n in [Ns]. C: (Ns, 2K, Nt), xF: (Ns, Nt) -> (Ns, 2K)."""
    return np.real(np.matmul(C, xF[:, :, None])[:, :, 0])


def fast_CH_nu(C_conj, nu):
    """Exact C_n^H nu_n for all n in [Ns]. C_conj: (Ns, 2K, Nt), nu: (Ns, 2K) -> (Ns, Nt)."""
    return np.matmul(nu[:, None, :], C_conj)[:, 0, :]


def fast_CH_nu_sparse(C_conj, nu, act_mask):
    """Exact C_n^H nu_n computing matvec only on active subcarriers (act_mask)."""
    out = np.zeros((C_conj.shape[0], C_conj.shape[2]), dtype=np.complex128)
    if np.any(act_mask):
        out[act_mask] = np.matmul(nu[act_mask, None, :], C_conj[act_mask])[:, 0, :]
    return out


def build_steering_and_deriv(N, thetas, freq_ratio=1.0):
    """Centered half-wavelength ULA steering matrix (N, M) and angle derivative wrt theta (rad)."""
    n_idx = np.arange(N, dtype=np.float64) - (N - 1) / 2.0
    s = np.sin(thetas)
    c = np.cos(thetas)
    phase = -1j * np.pi * freq_ratio * np.outer(n_idx, s)
    a = np.exp(phase)
    da = (-1j * np.pi * freq_ratio * np.outer(n_idx, c)) * a
    return a, da


def build_per_target_V(Nt, Nr, thetas, alphas2):
    """
    Exact rank<=2 factors V_m in C^{2 x Nt} satisfying Q_m = |alpha_m|^2 B_m^H B_m = V_m^H V_m
    for centered ULA (where a_r^H da_r = 0).
    """
    at, dat = build_steering_and_deriv(Nt, thetas)
    ar, dar = build_steering_and_deriv(Nr, thetas)
    Vs = []
    for m in range(len(thetas)):
        a2 = float(alphas2[m])
        v1 = np.sqrt(a2) * np.linalg.norm(dar[:, m]) * at[:, m].conj()
        v2 = np.sqrt(a2 * Nr) * dat[:, m].conj()
        Vs.append(np.vstack([v1, v2]))
    return Vs


def build_per_target_V_wideband(Nt, Nr, Ns, thetas, alphas2, freq_ratios):
    """Exact per-subcarrier rank<=2 factors V_m[n] in C^{Ns x 2 x Nt} under beam squint."""
    M = len(thetas)
    Vs_wb = [np.empty((Ns, 2, Nt), dtype=np.complex128) for _ in range(M)]
    for n in range(Ns):
        at_n, dat_n = build_steering_and_deriv(Nt, thetas, freq_ratio=freq_ratios[n])
        ar_n, dar_n = build_steering_and_deriv(Nr, thetas, freq_ratio=freq_ratios[n])
        for m in range(M):
            a2 = float(alphas2[m])
            Vs_wb[m][n, 0] = np.sqrt(a2) * np.linalg.norm(dar_n[:, m]) * at_n[:, m].conj()
            Vs_wb[m][n, 1] = np.sqrt(a2 * Nr) * dat_n[:, m].conj()
    return Vs_wb


def build_frame(Nt, Nr, Ns, K, L, alphas2, omega_psk=4, P=100.0, sigc2=1.0, sigs2=0.1,
                eps_c=1e-4, frame_seed=0, randomize_targets=True, fixed_thetas_deg=None,
                fixed_taus=None, fixed_vs=None, bw_frac=0.0, fc_hz=10e9):
    """
    Build one independent multi-symbol OFDM DFRC frame (L symbols).
    Common ideal prior across all arms: exact target angles & reflection powers {theta_m, |alpha_m|^2}
    and exact communication CSI H[l,n,k] (matching Huang'26 Sec. 2.2/4; nuisance params tau, v, angle(alpha)
    are NEVER accessed by any solver).
    When bw_frac > 0: physically consistent wideband OFDM array:
      - Exact subcarrier grid spacing df = B_tot / Ns for BOTH steering freq_ratios and delay phasors
      - Far-field target delays strictly above Fraunhofer delay tau_F = 2*(2*D^2/lambda)/c AND strictly
        below standard cyclic prefix T_CP = 0.25 * Tsym (zero wrap-around, zero ISI!).
    """
    rng = np.random.default_rng(frame_seed)
    M = len(alphas2)
    eta = float(np.sqrt(P / (2.0 * Nt)))
    tan_phi = float(np.tan(np.pi / omega_psk))
    gamma = float(np.sqrt(sigc2) * erfcinv(eps_c) / np.cos(np.pi / omega_psk))

    if fixed_thetas_deg is not None:
        thetas = np.deg2rad(np.asarray(fixed_thetas_deg, dtype=np.float64))
    elif randomize_targets:
        while True:
            cand = np.sort(rng.uniform(-55.0, 55.0, size=M))
            if M <= 1 or np.min(np.diff(cand)) >= 15.0:
                thetas = np.deg2rad(cand)
                break
    else:
        thetas = np.deg2rad([-20.0, 0.0, 35.0][:M])

    if bw_frac > 0.0:
        B_tot = bw_frac * fc_hz
        df = B_tot / float(Ns)
        Tsym = 1.0 / df
        T_cp = 0.25 * Tsym
        T_sym_tot = Tsym + T_cp  # Total OFDM symbol period including cyclic prefix (57.143 ns at 28 GHz / 2.8 GHz)
        # Exact OFDM subcarrier frequency grid: spacing between adjacent subcarriers is strictly df!
        freq_ratios = 1.0 + (np.arange(Ns, dtype=np.float64) - 0.5 * Ns) * (df / fc_hz)
    else:
        df = 15e3
        Tsym = 1.0 / df
        T_cp = 0.25 * Tsym
        T_sym_tot = Tsym + T_cp
        freq_ratios = np.ones(Ns, dtype=np.float64)

    if randomize_targets and fixed_thetas_deg is None:
        phases = rng.uniform(-np.pi, np.pi, size=M)
        if bw_frac > 0.0:
            # Fraunhofer round-trip delay tau_F = 2 * (2 * ((Nt-1)*lam/2)^2 / lam) / c = (Nt-1)^2 / fc_hz
            tau_F = float((Nt - 1) ** 2) / float(fc_hz)
            if tau_F * 1.05 >= T_cp:
                raise ValueError(
                    f"Wideband physical conflict: Fraunhofer delay tau_F={tau_F*1e9:.2f}ns >= T_cp={T_cp*1e9:.2f}ns"
                )
            taus = rng.uniform(tau_F * 1.06, T_cp * 0.98, size=M)
            vs = rng.uniform(-5e3, 5e3, size=M)
        else:
            taus = rng.uniform(0.5e-6, 4.5e-6, size=M)
            vs = rng.uniform(-400.0, 400.0, size=M)
    else:
        phases = np.array([0.3, -1.1, 0.8, -0.5, 1.4][:M])
        taus = np.array([1.2e-6, 2.5e-6, 3.8e-6, 0.8e-6, 4.2e-6][:M]) if fixed_taus is None else np.asarray(fixed_taus)
        vs = np.array([120.0, -250.0, 310.0, -90.0, 180.0][:M]) if fixed_vs is None else np.asarray(fixed_vs)

    alphas = np.sqrt(np.asarray(alphas2, dtype=np.float64)) * np.exp(1j * phases)
    Vs = build_per_target_V(Nt, Nr, thetas, alphas2)
    Q_raw = sum(Vm.conj().T @ Vm for Vm in Vs)
    q_norm = float(np.linalg.norm(Q_raw, 2))
    Q_norm = Q_raw / q_norm

    symbols = []
    for _ in range(L):
        H = (rng.standard_normal((Ns, K, Nt)) + 1j * rng.standard_normal((Ns, K, Nt))) / np.sqrt(2.0)
        idx_s = rng.integers(0, omega_psk, size=(Ns, K))
        syms = np.exp(1j * (np.pi / omega_psk + 2.0 * np.pi / omega_psk * idx_s))
        H_tilde = np.conj(syms)[:, :, None] * np.conj(H)
        C = np.empty((Ns, 2 * K, Nt), dtype=np.complex128)
        C[:, 0::2, :] = (tan_phi - 1j) * H_tilde
        C[:, 1::2, :] = (tan_phi + 1j) * H_tilde
        symbols.append(dict(
            Nt=Nt, Nr=Nr, Ns=Ns, K=K, P=P, eta=eta, sigc2=sigc2, sigs2=sigs2,
            omega_psk=omega_psk, gamma=gamma, C=C, H=H, syms=syms, Q=Q_norm, Q_raw=Q_raw
        ))

    return dict(
        Nt=Nt, Nr=Nr, Ns=Ns, K=K, L=L, M=M, P=P, eta=eta, sigc2=sigc2, sigs2=sigs2,
        omega_psk=omega_psk, eps_c=eps_c, gamma=gamma, df=df, Tsym=Tsym, T_cp=T_cp, T_sym_tot=T_sym_tot,
        bw_frac=bw_frac, fc_hz=fc_hz, freq_ratios=freq_ratios,
        thetas=thetas, alphas2=np.asarray(alphas2, dtype=np.float64), alphas=alphas,
        taus=taus, vs=vs, Vs=Vs, Q_norm=Q_norm, Q_raw=Q_raw,
        symbols=symbols, frame_seed=frame_seed
    )


def verify_alphabet_and_ci(xTs, frame, tol_ci=1e-9, tol_alpha=1e-12):
    """Strict 1-bit alphabet, finiteness, and exact CI feasibility verification."""
    eta = frame['eta']
    gamma = frame['gamma']
    max_alpha_err = 0.0
    max_ci_vio = 0.0
    for l_i, xT in enumerate(xTs):
        if not (np.all(np.isfinite(xT.real)) and np.all(np.isfinite(xT.imag))):
            return dict(alpha_ok=False, ci_ok=False, finite_ok=False, max_alpha_err=None, max_ci_vio=None)
        aerr = float(np.max(np.abs(np.abs(xT.real) - eta)) + np.max(np.abs(np.abs(xT.imag) - eta)))
        if aerr > max_alpha_err:
            max_alpha_err = aerr
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        vio = np.maximum(gamma - fast_C_xF(frame['symbols'][l_i]['C'], GxT), 0.0)
        vmax = float(np.max(vio))
        if vmax > max_ci_vio:
            max_ci_vio = vmax
    return dict(
        alpha_ok=bool(max_alpha_err <= tol_alpha),
        ci_ok=bool(max_ci_vio <= tol_ci),
        finite_ok=True,
        max_alpha_err=max_alpha_err,
        max_ci_vio=max_ci_vio,
    )


def compute_exact_frame_metrics(xTs, frame):
    """
    Compute exact 5M x 5M multi-target FIM, Schur-complement EFIM, root-CRB (deg),
    per-target RCRB (deg), diagonal harmonic lower bound, and exact analytical SER.
    Returns None (never clamped fake finite numbers!) if waveform is non-finite or EFIM is singular.
    """
    M, L, Ns, Nt, Nr = frame['M'], frame['L'], frame['Ns'], frame['Nt'], frame['Nr']
    thetas, alphas, taus, vs = frame['thetas'], frame['alphas'], frame['taus'], frame['vs']
    df, T_sym_tot, sigs2, sigc2, omega = frame['df'], frame['T_sym_tot'], frame['sigs2'], frame['sigc2'], frame['omega_psk']
    freq_ratios = frame['freq_ratios']
    is_wb = not np.allclose(freq_ratios, 1.0)

    for xT in xTs:
        if not (np.all(np.isfinite(xT.real)) and np.all(np.isfinite(xT.imag))):
            return dict(rcrb_deg=None, worst_target_rcrb_deg=None, per_target_rcrb_deg=None,
                        diag_lb_deg=None, tr_Ftt=None, diag_Ftt=None, ser=None,
                        cond_Fee=None, singular=True)

    n_idx = np.arange(Ns, dtype=np.float64)
    F_mat = np.zeros((5 * M, 5 * M), dtype=np.float64)

    if not is_wb:
        at, dat = build_steering_and_deriv(Nt, thetas, 1.0)
        ar, dar = build_steering_and_deriv(Nr, thetas, 1.0)
    else:
        at_wb = np.empty((Ns, Nt, M), dtype=np.complex128)
        dat_wb = np.empty((Ns, Nt, M), dtype=np.complex128)
        ar_wb = np.empty((Ns, Nr, M), dtype=np.complex128)
        dar_wb = np.empty((Ns, Nr, M), dtype=np.complex128)
        for n in range(Ns):
            at_wb[n], dat_wb[n] = build_steering_and_deriv(Nt, thetas, freq_ratios[n])
            ar_wb[n], dar_wb[n] = build_steering_and_deriv(Nr, thetas, freq_ratios[n])

    sers = []
    for l_i in range(L):
        xF = np.fft.fft(xTs[l_i], axis=0, norm='ortho')
        H = frame['symbols'][l_i]['H']
        syms = frame['symbols'][l_i]['syms']
        y_noiseless = np.matmul(np.conj(H), xF[:, :, None])[:, :, 0]
        z_rot = np.conj(syms) * y_noiseless
        if omega == 4:
            u = z_rot.real
            v = z_rot.imag
            d1 = (u + v) / np.sqrt(2.0 * sigc2)
            d2 = (u - v) / np.sqrt(2.0 * sigc2)
            p_corr = (1.0 - 0.5 * erfc(d1)) * (1.0 - 0.5 * erfc(d2))
            sers.append(float(np.mean(1.0 - p_corr)))
        else:
            phi = np.pi / omega
            d_plus = (z_rot.real * np.sin(phi) + z_rot.imag * np.cos(phi)) / np.sqrt(sigc2)
            d_minus = (z_rot.real * np.sin(phi) - z_rot.imag * np.cos(phi)) / np.sqrt(sigc2)
            p_err = np.minimum(1.0, 0.5 * erfc(d_plus) + 0.5 * erfc(d_minus))
            sers.append(float(np.mean(p_err)))

        ph = np.exp(-1j * 2.0 * np.pi * np.outer(n_idx * df, taus) + 1j * 2.0 * np.pi * l_i * T_sym_tot * vs[None, :])
        J = np.empty((5 * M, Ns * Nr), dtype=np.complex128)
        if not is_wb:
            atH_x = xF @ np.conj(at)
            datH_x = xF @ np.conj(dat)
            for m in range(M):
                base_s = (ph[:, m] * atH_x[:, m])[:, None] * ar[:, m][None, :]
                J[m] = (alphas[m] * ((ph[:, m] * atH_x[:, m])[:, None] * dar[:, m][None, :]
                                     + (ph[:, m] * datH_x[:, m])[:, None] * ar[:, m][None, :])).ravel()
                J[M + m] = (alphas[m] * (-1j * 2.0 * np.pi * n_idx * df)[:, None] * base_s).ravel()
                J[2 * M + m] = (alphas[m] * (1j * 2.0 * np.pi * l_i * T_sym_tot) * base_s).ravel()
                J[3 * M + m] = base_s.ravel()
                J[4 * M + m] = (1j * base_s).ravel()
        else:
            for m in range(M):
                atH_xm = np.sum(xF * np.conj(at_wb[:, :, m]), axis=1)
                datH_xm = np.sum(xF * np.conj(dat_wb[:, :, m]), axis=1)
                base_s = (ph[:, m] * atH_xm)[:, None] * ar_wb[:, :, m]
                J[m] = (alphas[m] * ((ph[:, m] * atH_xm)[:, None] * dar_wb[:, :, m]
                                     + (ph[:, m] * datH_xm)[:, None] * ar_wb[:, :, m])).ravel()
                J[M + m] = (alphas[m] * (-1j * 2.0 * np.pi * n_idx * df)[:, None] * base_s).ravel()
                J[2 * M + m] = (alphas[m] * (1j * 2.0 * np.pi * l_i * T_sym_tot) * base_s).ravel()
                J[3 * M + m] = base_s.ravel()
                J[4 * M + m] = (1j * base_s).ravel()
        F_mat += (2.0 / sigs2) * np.real(J @ J.conj().T)

    F_tt = F_mat[:M, :M]
    F_te = F_mat[:M, M:]
    F_ee = F_mat[M:, M:]
    diag_ee = np.diag(F_ee)
    diag_tt = np.diag(F_tt)
    ser_mean = float(np.mean(sers))
    if np.any(diag_ee <= 1e-18) or np.any(diag_tt <= 1e-18):
        return dict(rcrb_deg=None, worst_target_rcrb_deg=None, per_target_rcrb_deg=None,
                    diag_lb_deg=None, tr_Ftt=float(np.trace(F_tt)),
                    diag_Ftt=[float(x) for x in diag_tt], ser=ser_mean,
                    cond_Fee=None, singular=True)

    ds = np.sqrt(diag_ee)
    F_ee_n = F_ee / np.outer(ds, ds)
    cond_ee = float(np.linalg.cond(F_ee_n))
    if not np.isfinite(cond_ee) or cond_ee > 1e12:
        return dict(rcrb_deg=None, worst_target_rcrb_deg=None, per_target_rcrb_deg=None,
                    diag_lb_deg=float(np.rad2deg(np.sqrt(np.sum(1.0 / diag_tt)))),
                    tr_Ftt=float(np.trace(F_tt)), diag_Ftt=[float(x) for x in diag_tt],
                    ser=ser_mean, cond_Fee=None if not np.isfinite(cond_ee) else cond_ee, singular=True)
    try:
        efim = F_tt - (F_te / ds[None, :]) @ np.linalg.solve(F_ee_n, (F_te / ds[None, :]).T)
        efim = 0.5 * (efim + efim.T)
        eigs_efim = np.linalg.eigvalsh(efim)
        if eigs_efim[0] <= 1e-10 * max(float(eigs_efim[-1]), 1.0):
            return dict(rcrb_deg=None, worst_target_rcrb_deg=None, per_target_rcrb_deg=None,
                        diag_lb_deg=float(np.rad2deg(np.sqrt(np.sum(1.0 / diag_tt)))),
                        tr_Ftt=float(np.trace(F_tt)), diag_Ftt=[float(x) for x in diag_tt],
                        ser=ser_mean, cond_Fee=cond_ee, singular=True)
        crb_mat = np.linalg.inv(efim)
    except np.linalg.LinAlgError:
        return dict(rcrb_deg=None, worst_target_rcrb_deg=None, per_target_rcrb_deg=None,
                    diag_lb_deg=float(np.rad2deg(np.sqrt(np.sum(1.0 / diag_tt)))),
                    tr_Ftt=float(np.trace(F_tt)), diag_Ftt=[float(x) for x in diag_tt],
                    ser=ser_mean, cond_Fee=cond_ee, singular=True)

    diag_crb = np.diag(crb_mat)
    if np.any(diag_crb <= 0.0) or not np.all(np.isfinite(diag_crb)):
        return dict(rcrb_deg=None, worst_target_rcrb_deg=None, per_target_rcrb_deg=None,
                    diag_lb_deg=float(np.rad2deg(np.sqrt(np.sum(1.0 / diag_tt)))),
                    tr_Ftt=float(np.trace(F_tt)), diag_Ftt=[float(x) for x in diag_tt],
                    ser=ser_mean, cond_Fee=cond_ee, singular=True)

    per_target_rcrb_deg = [float(np.rad2deg(np.sqrt(v))) for v in diag_crb]
    rcrb_deg = float(np.rad2deg(np.sqrt(np.sum(diag_crb))))
    diag_lb_deg = float(np.rad2deg(np.sqrt(np.sum(1.0 / diag_tt))))
    return dict(
        rcrb_deg=rcrb_deg,
        worst_target_rcrb_deg=float(max(per_target_rcrb_deg)),
        per_target_rcrb_deg=per_target_rcrb_deg,
        diag_lb_deg=diag_lb_deg,
        tr_Ftt=float(np.trace(F_tt)),
        diag_Ftt=[float(x) for x in diag_tt],
        ser=ser_mean,
        cond_Fee=cond_ee,
        singular=False,
    )


# =============================================================================
# 2. Strictly Symmetric Static Initialization & Sensing Gradient Helpers
# =============================================================================

def symmetric_static_init_xT(sym, Vs):
    """
    100% IDENTICAL static 1-bit time-sharing initialization used by EVERY arm on EVERY symbol l=0..L-1!
    Never depends on previous symbols' waveforms (eliminating any cross-arm init divergence!).
    """
    Ns, Nt, eta = sym['Ns'], sym['Nt'], sym['eta']
    M = len(Vs)
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    inv_n = 1.0 / np.maximum(norms, 1e-12)
    probs = inv_n / np.sum(inv_n)
    counts = np.maximum(1, np.round(probs * Ns).astype(int))
    counts[np.argmax(counts)] += Ns - int(np.sum(counts))
    xT = np.empty((Ns, Nt), dtype=np.complex128)
    pos = 0
    for m in range(M):
        _, _, Vh = np.linalg.svd(Vs[m], full_matrices=False)
        xT[pos:pos + counts[m]] = proj_1bit(Vh[0].conj(), eta)[None, :]
        pos += counts[m]
    return xT


def eval_harmonic_surr_grad(xT, Vs_T, Vs_conj, norms, F_base, mode='harmonic', Vs_wb=None):
    """
    Evaluate frame-harmonic surrogate sum_m 1 / (F_base[m] + F_m(xT)) and its ascent direction bT
    (or tr(F_tt) gradient if mode == 'trF'). Supports optional wideband frequency-dependent Vs_wb.
    Returns (surr, bT, Fm, extra_ffts).
    """
    M = len(Vs_T)
    Fm = np.empty(M, dtype=np.float64)
    if Vs_wb is None:
        Zs = []
        for m in range(M):
            Zm = xT @ Vs_T[m]
            Zs.append(Zm)
            Fm[m] = float(np.sum(np.abs(Zm) ** 2)) + 1e-12
        if mode == 'trF':
            surr = -float(np.sum(Fm))
            w = np.ones(M, dtype=np.float64) / (np.sum(norms ** 2) + 1e-30)
        else:
            F_tot = F_base + Fm
            surr = float(np.sum(1.0 / F_tot))
            w = 1.0 / (F_tot ** 2)
            w = w / (np.sum(w * (norms ** 2)) + 1e-30)
        bT = np.zeros_like(xT)
        for m in range(M):
            bT += w[m] * (Zs[m] @ Vs_conj[m])
        return surr, bT, Fm, 0
    else:
        xF = np.fft.fft(xT, axis=0, norm='ortho')
        Zs_wb = []
        for m in range(M):
            Zm = np.matmul(Vs_wb[m], xF[:, :, None])[:, :, 0]
            Zs_wb.append(Zm)
            Fm[m] = float(np.sum(np.abs(Zm) ** 2)) + 1e-12
        F_tot = F_base + Fm
        surr = float(np.sum(1.0 / F_tot))
        w = 1.0 / (F_tot ** 2)
        w = w / (np.sum(w * (norms ** 2)) + 1e-30)
        bF = np.zeros_like(xF)
        for m in range(M):
            bF += w[m] * np.matmul(Zs_wb[m][:, None, :], np.conj(Vs_wb[m]))[:, 0, :]
        bT = np.fft.ifft(bF, axis=0, norm='ortho')
        return surr, bT, Fm, 2


# =============================================================================
# 3. Competing Solvers (All Pure NumPy, Identical Static Init, Aligned Caching)
# =============================================================================

def solve_frame_huang26_faithful(frame, beta0=0.10, rho0=1.05, rho_max=200.0, max_outer=50,
                                 I_inner=80, apg_tol_init=1e-2, apg_max=200, eps_stop=1e-3,
                                 eps_nu=1e-4, xi=0.95, use_td_ci=True, record_trace=False):
    """
    Faithful implementation of Huang-Shao-Liu (arXiv:2609.36745, Sep 2026) Algorithm 1:
      - Exact symmetric static init xT^(0) shared across all arms
      - Exact Eq. (21) penalty doubling including ell=0 against r_0 = ||xF^(0) - G xT^(0)||
      - APG solved to eps_ell-stationarity (up to apg_max=200) with cap-hit rate logging
      - Equipped with low-rank Woodbury A^{-1}, precomputed C C^H & C V, and rho caching.
    """
    t0 = time.perf_counter()
    Vs = frame['Vs']
    Q = frame['Q_norm']
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    e_pos, V_pos = eQ[keep], VQ[:, keep]
    zeta_max = float(e_pos[-1])
    t_setup = (time.perf_counter() - t0) * 1000.0

    xTs = []
    total_ffts = 0
    traces = []
    final_primal_r = []
    apg_total_calls = 0
    apg_cap_hits = 0

    for sym in frame['symbols']:
        Ns, Nt, K, eta, C, gamma = sym['Ns'], sym['Nt'], sym['K'], sym['eta'], sym['C'], sym['gamma']
        C_conj = np.ascontiguousarray(np.conj(C))
        CC_H = np.matmul(C, np.swapaxes(C_conj, 1, 2))
        CV = np.matmul(C, V_pos)

        xT = symmetric_static_init_xT(sym, Vs)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        total_ffts += 1
        xF = GxT.copy()
        lam = np.zeros_like(xF)
        rho = rho0 * zeta_max
        r_prev = float(np.linalg.norm(xF - GxT))
        cached_rho = -1.0
        M_all = inv_L = w_e = None
        sym_trace = []

        for ell in range(max_outer):
            base_F = lam + rho * xF
            if use_td_ci:
                nu = np.zeros((Ns, 2 * K))
                b_scale = beta0 * (rho / zeta_max)
                for it in range(I_inner):
                    zT = np.fft.ifft(base_F + fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
                    xT_cur = proj_1bit(zT, eta)
                    GxT_cur = np.fft.fft(xT_cur, axis=0, norm='ortho')
                    total_ffts += 2
                    subg = gamma - fast_C_xF(C, GxT_cur)
                    nu_next = np.maximum(nu + (b_scale / np.sqrt(it + 1.0)) * subg, 0.0)
                    if float(np.linalg.norm(nu_next - nu)) < eps_nu:
                        nu = nu_next
                        break
                    nu = nu_next
                zT = np.fft.ifft(base_F + fast_CH_nu(C_conj, nu), axis=0, norm='ortho')
                xT = proj_1bit(zT, eta)
                total_ffts += 1
            else:
                xT = proj_1bit(np.fft.ifft(base_F, axis=0, norm='ortho'), eta)
                total_ffts += 1
            GxT = np.fft.fft(xT, axis=0, norm='ortho')
            total_ffts += 1
            delta_ell = float(np.linalg.norm(np.maximum(gamma - fast_C_xF(C, GxT), 0.0)))

            if rho != cached_rho:
                w_e = e_pos / (rho * (rho - e_pos))
                M_all = np.real((1.0 / rho) * CC_H + np.matmul(CV * w_e[None, None, :], np.swapaxes(np.conj(CV), 1, 2)))
                inv_L = 1.0 / (np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12)[:, None]
                cached_rho = rho

            q_F = lam - rho * GxT
            Ainv_q = (1.0 / rho) * q_F + ((q_F @ V_pos.conj()) * w_e[None, :]) @ V_pos.T
            d_all = fast_C_xF(C, Ainv_q) + gamma
            eps_ell = max(apg_tol_init * (0.85 ** ell), 1e-5)
            mu = np.zeros((Ns, 2 * K))
            y_mu = np.zeros_like(mu)
            t_apg = 1.0
            apg_total_calls += 1
            apg_converged = False
            for it_a in range(apg_max):
                grad = np.matmul(M_all, y_mu[:, :, None])[:, :, 0] - d_all
                mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
                if it_a % 5 == 4:
                    if float(np.linalg.norm((mu_next - y_mu) / inv_L)) < eps_ell:
                        mu = mu_next
                        apg_converged = True
                        break
                t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
                y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
                mu = mu_next
                t_apg = t_next
            if not apg_converged:
                apg_cap_hits += 1

            rhs = fast_CH_nu(C_conj, mu) - q_F
            xF = (1.0 / rho) * rhs + ((rhs @ V_pos.conj()) * w_e[None, :]) @ V_pos.T
            r_cur = float(np.linalg.norm(xF - GxT))
            lam = lam + rho * (xF - GxT)
            if r_cur > xi * r_prev:
                rho = min(2.0 * rho, rho_max)
            r_prev = r_cur
            if record_trace:
                sym_trace.append((ell, r_cur, delta_ell, rho))
            if r_cur < eps_stop and delta_ell < eps_stop:
                break
        xTs.append(xT)
        final_primal_r.append(r_cur)
        if record_trace:
            traces.append(sym_trace)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    out = dict(xTs=xTs, t_ms=dt_ms, t_setup_ms=t_setup, ffts=total_ffts,
               final_primal_r_max=float(max(final_primal_r)),
               apg_cap_hit_frac=float(apg_cap_hits / max(apg_total_calls, 1)))
    if record_trace:
        out['traces'] = traces
    return out


def solve_frame_steelman_admm_fh(frame, rho0=1.05, rho_max=100.0, max_outer=10, max_first_hit=200, max_refine=60,
                                 I_apg=60, apg_tol=1e-4, step_ratio=0.24, nu_decay=0.65, deadzone_init=0.40,
                                 mode='harmonic', frame_coupled=True, return_mode='best_feas'):
    """
    Strongest Splitting ADMM Steelman (Aligned 100% Fairly with OURS per Pre-L2 Audit #5):
      - Identical symmetric static init xT^(0)
      - Identical deadzone_init=0.40, max_first_hit=200, adaptive sr escalation,
        diagonal D_inv, warm-start shrinkage nu_decay=0.65, positive-only inner cone update, sparse C^H dnu
      - Low-rank Woodbury + C C^H & rho caching + frame-coupled Harmonic-CRB reweighting
      - return_mode='best_feas': returns best feasible iterate across outer steps (fixed-budget steelman)
      - return_mode='converged_final': freezes Q_cur after iter 9 and returns the ACTUAL final iterate
        so returned_primal_r_max == final_primal_r_max (< 1e-3 upon convergence).
      - Logs final_primal_r_max, returned_primal_r_max, outer_cap_hit_frac, and apg_cap_hit_frac!
    """
    t0 = time.perf_counter()
    Vs = frame['Vs']
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Qs = [Vm.conj().T @ Vm for Vm in Vs]
    t_setup = (time.perf_counter() - t0) * 1000.0

    Fm_cum = np.zeros(M, dtype=np.float64)
    xTs = []
    total_ffts = 0
    final_primal_r = []
    returned_primal_r = []
    outer_cap_hits = 0
    apg_total_calls = 0
    apg_cap_hits = 0

    for sym in frame['symbols']:
        Ns, Nt, K, eta, C, gamma = sym['Ns'], sym['Nt'], sym['K'], sym['eta'], sym['C'], sym['gamma']
        C_conj = np.ascontiguousarray(np.conj(C))
        CC_H = np.matmul(C, np.swapaxes(C_conj, 1, 2))
        D_inv = 1.0 / np.maximum(np.sum(np.abs(C) ** 2, axis=2), 1e-6)
        sqrt_Nt = np.sqrt(Nt)

        F_base = Fm_cum if frame_coupled else np.zeros(M, dtype=np.float64)
        xT = symmetric_static_init_xT(sym, Vs)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        total_ffts += 1
        xF = GxT.copy()
        lam = np.zeros_like(xF)

        if mode == 'trF':
            Q_cur = frame['Q_norm']
        else:
            Fm0 = np.array([float(np.sum(np.abs(xT @ Vs_T[m]) ** 2)) + 1e-12 for m in range(M)])
            w0 = 1.0 / ((F_base + Fm0) ** 2)
            Q_cur = sum(w0[m] * Qs[m] for m in range(M))
            Q_cur = Q_cur / (np.linalg.norm(Q_cur, 2) + 1e-30)

        def prep_Q(Qm):
            eQ, VQ = np.linalg.eigh(Qm)
            keep = eQ > 1e-10
            ep, Vp = eQ[keep], VQ[:, keep]
            return ep, Vp, np.matmul(C, Vp)

        e_pos, V_pos, CV = prep_Q(Q_cur)
        rho = rho0 * float(e_pos[-1])
        r_prev = np.inf
        cached_key = None
        q_ver = 0
        M_all = inv_L = w_e = None

        # Identical deadzone init on first outer step!
        vio0 = np.maximum(gamma - fast_C_xF(C, GxT), 0.0)
        if float(np.max(vio0)) <= 1e-9:
            nu = np.zeros((Ns, 2 * K))
            dT = np.zeros_like(xT)
        else:
            nu = D_inv * vio0
            act0 = np.any(vio0 > 0.0, axis=1)
            dT = np.fft.ifft(fast_CH_nu_sparse(C_conj, nu, act0), axis=0, norm='ortho')
            total_ffts += 1
            b0_rms = float(np.sqrt(np.mean(np.abs(rho * xT) ** 2))) + 1e-12
            d0_rms = float(np.sqrt(np.mean(np.abs(dT) ** 2))) + 1e-12
            s0 = (deadzone_init * b0_rms) / d0_rms
            nu *= s0
            dT *= s0

        best_feas = None
        best_any = None
        sr = step_ratio
        r_cur = float('inf')
        b_rms_prev = float(np.sqrt(np.mean(np.abs(rho * xT) ** 2))) + 1e-12
        last_accepted = False
        outer_conv = False

        for ell in range(max_outer):
            base_T = np.fft.ifft(lam + rho * xF, axis=0, norm='ortho')
            total_ffts += 1
            b_rms = float(np.sqrt(np.mean(np.abs(base_T) ** 2))) + 1e-12
            if ell > 0:
                ratio_b = b_rms / b_rms_prev
                dec = nu_decay if last_accepted else (0.5 * (1.0 + nu_decay))
                nu *= (dec * ratio_b)
                dT *= (dec * ratio_b)
            b_rms_prev = b_rms
            step = (sr * b_rms * sqrt_Nt) * D_inv
            lim_in = max_first_hit if (best_feas is None or (return_mode == 'converged_final' and r_cur < 0.05)) else max_refine
            best_v = np.inf
            best_x_in = xT
            hit = False
            for _ in range(lim_in):
                xT_cur = proj_1bit(base_T + dT, eta)
                GxT_cur = np.fft.fft(xT_cur, axis=0, norm='ortho')
                total_ffts += 1
                vio = np.maximum(gamma - fast_C_xF(C, GxT_cur), 0.0)
                v = float(np.max(vio))
                if v < best_v:
                    best_v = v
                    best_x_in = xT_cur
                if v <= 1e-9:
                    xT = xT_cur
                    GxT = GxT_cur
                    hit = True
                    break
                dnu = step * vio
                nu += dnu
                act = np.any(vio > 0.0, axis=1)
                dT += np.fft.ifft(fast_CH_nu_sparse(C_conj, dnu, act), axis=0, norm='ortho')
                total_ffts += 1
            if not hit:
                xT = best_x_in
                GxT = np.fft.fft(xT, axis=0, norm='ortho')
                total_ffts += 1
                sr = min(sr * 1.8, 0.8)

            Fm = np.array([float(np.sum(np.abs(xT @ Vs_T[m]) ** 2)) + 1e-12 for m in range(M)])
            surr = -float(np.sum(Fm)) if mode == 'trF' else float(np.sum(1.0 / (F_base + Fm)))
            updated_any = False
            if best_any is None or best_v < best_any[0]:
                best_any = [best_v, xT.copy(), Fm.copy(), float('inf')]
                updated_any = True
            last_accepted = False
            if best_v <= 1e-9:
                if best_feas is None or surr < best_feas[0]:
                    best_feas = [surr, xT.copy(), Fm.copy(), float('inf')]
                    last_accepted = True

            # Reweight strictly from accepted best_feas (freeze Q_cur after ell=9 in converged_final mode for guaranteed ADMM convergence)
            if mode != 'trF' and ell % 2 == 1 and (return_mode != 'converged_final' or ell < 10):
                Fm_w = best_feas[2] if best_feas is not None else Fm
                w = 1.0 / ((F_base + Fm_w) ** 2)
                Q_cur = sum(w[m] * Qs[m] for m in range(M))
                Q_cur = Q_cur / (np.linalg.norm(Q_cur, 2) + 1e-30)
                e_pos, V_pos, CV = prep_Q(Q_cur)
                rho = max(rho, rho0 * float(e_pos[-1]))
                q_ver += 1

            if cached_key != (rho, q_ver):
                w_e = e_pos / (rho * (rho - e_pos))
                M_all = np.real((1.0 / rho) * CC_H + np.matmul(CV * w_e[None, None, :], np.swapaxes(np.conj(CV), 1, 2)))
                inv_L = 1.0 / (np.linalg.norm(M_all, ord=2, axis=(1, 2)) + 1e-12)[:, None]
                cached_key = (rho, q_ver)

            q_F = lam - rho * GxT
            Ainv_q = (1.0 / rho) * q_F + ((q_F @ V_pos.conj()) * w_e[None, :]) @ V_pos.T
            d_all = fast_C_xF(C, Ainv_q) + gamma
            mu = np.zeros((Ns, 2 * K))
            y_mu = np.zeros_like(mu)
            t_apg = 1.0
            apg_total_calls += 1
            apg_conv = False
            for it_a in range(I_apg):
                grad = np.matmul(M_all, y_mu[:, :, None])[:, :, 0] - d_all
                mu_next = np.maximum(y_mu - grad * inv_L, 0.0)
                if it_a % 5 == 4:
                    if float(np.linalg.norm((mu_next - y_mu) / inv_L)) < apg_tol:
                        mu = mu_next
                        apg_conv = True
                        break
                t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t_apg * t_apg))
                y_mu = mu_next + ((t_apg - 1.0) / t_next) * (mu_next - mu)
                mu = mu_next
                t_apg = t_next
            if not apg_conv:
                apg_cap_hits += 1
            rhs = fast_CH_nu(C_conj, mu) - q_F
            xF = (1.0 / rho) * rhs + ((rhs @ V_pos.conj()) * w_e[None, :]) @ V_pos.T
            r_cur = float(np.linalg.norm(xF - GxT))
            if updated_any:
                best_any[3] = r_cur
            if last_accepted:
                best_feas[3] = r_cur
            lam = lam + rho * (xF - GxT)
            if r_cur > 0.95 * r_prev:
                rho = min(2.0 * rho, rho_max)
            r_prev = r_cur
            if r_cur < 1e-3 and best_v <= 1e-9:
                outer_conv = True
                break

        if not outer_conv:
            outer_cap_hits += 1

        if return_mode == 'converged_final':
            x_out, Fm_out, ret_r = xT.copy(), Fm.copy(), r_cur
        elif best_feas is not None:
            x_out, Fm_out, ret_r = best_feas[1], best_feas[2], best_feas[3]
        else:
            x_out, Fm_out, ret_r = best_any[1], best_any[2], best_any[3]
        xTs.append(x_out)
        Fm_cum += Fm_out
        final_primal_r.append(r_cur)
        returned_primal_r.append(ret_r)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    return dict(xTs=xTs, t_ms=dt_ms, t_setup_ms=t_setup, ffts=total_ffts,
                final_primal_r_max=float(max(final_primal_r)),
                returned_primal_r_max=float(max(returned_primal_r)),
                outer_cap_hit_frac=float(outer_cap_hits / max(len(frame['symbols']), 1)),
                apg_cap_hit_frac=float(apg_cap_hits / max(apg_total_calls, 1)))


def proj_box_ci_dual_apg(zT, C, C_conj, gamma, eta, inv_L, mu_init=None, max_it=50, tol=1e-4):
    """
    Exact splitting-free Euclidean projection onto (Box ∩ CI) via Dual APG with adaptive restart.
    Returns (xT, mu_or_y, ffts, tol_hit) so callers can explicitly track tolerance convergence!
    """
    mu = np.zeros((C.shape[0], C.shape[1])) if mu_init is None else mu_init.copy()
    y = mu.copy()
    t = 1.0
    ffts = 0
    for _ in range(max_it):
        dT = np.fft.ifft(fast_CH_nu(C_conj, y), axis=0, norm='ortho')
        xT = np.clip((zT + dT).real, -eta, eta) + 1j * np.clip((zT + dT).imag, -eta, eta)
        GxT = np.fft.fft(xT, axis=0, norm='ortho')
        ffts += 2
        g = gamma - fast_C_xF(C, GxT)
        if float(np.max(g)) <= tol and float(np.max(np.abs(np.minimum(y, -g)))) <= tol * 10.0:
            return xT, y, ffts, True
        mu_next = np.maximum(y + inv_L * g, 0.0)
        if float(np.sum(g * (mu_next - mu))) < 0.0:
            t = 1.0
            y = mu_next
        else:
            t_next = 0.5 * (1.0 + np.sqrt(1.0 + 4.0 * t * t))
            y = mu_next + ((t - 1.0) / t_next) * (mu_next - mu)
            t = t_next
        mu = mu_next
    dT = np.fft.ifft(fast_CH_nu(C_conj, mu), axis=0, norm='ortho')
    xT = np.clip((zT + dT).real, -eta, eta) + 1j * np.clip((zT + dT).imag, -eta, eta)
    ffts += 1
    return xT, mu, ffts, False


def solve_frame_continuous_box_ref(frame, n_pgd=10, apg_it=200, tol=1e-5):
    """Approximate feasible continuous (Box ∩ CI) reference via splitting-free Dual-APG PGD (not a global optimum certificate)."""
    t0 = time.perf_counter()
    Vs = frame['Vs']
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    Fm_cum = np.zeros(M, dtype=np.float64)
    xTs = []
    max_vio = 0.0
    total_ffts = 0
    proj_calls = 0
    proj_hits = 0

    for sym in frame['symbols']:
        Ns, Nt, K, eta, C, gamma = sym['Ns'], sym['Nt'], sym['K'], sym['eta'], sym['C'], sym['gamma']
        C_conj = np.ascontiguousarray(np.conj(C))
        CC_H = np.real(np.matmul(C, np.swapaxes(C_conj, 1, 2)))
        inv_L = (1.0 / (np.linalg.norm(CC_H, ord=2, axis=(1, 2)) + 1e-12))[:, None]

        xT = symmetric_static_init_xT(sym, Vs)
        mu = np.zeros((Ns, 2 * K))
        xT, mu, f0, h0 = proj_box_ci_dual_apg(xT, C, C_conj, gamma, eta, inv_L, mu, max_it=apg_it * 2, tol=tol)
        total_ffts += f0; proj_calls += 1; proj_hits += int(h0)
        best_xT = xT.copy()
        best_surr, bT, best_Fm, _ = eval_harmonic_surr_grad(xT, Vs_T, Vs_conj, norms, Fm_cum)
        pgd_step = 0.6
        for _ in range(n_pgd):
            b_rms = float(np.sqrt(np.mean(np.abs(bT) ** 2))) + 1e-12
            zT = xT + (pgd_step * eta / b_rms) * bT
            xc, mu, fi, hi = proj_box_ci_dual_apg(zT, C, C_conj, gamma, eta, inv_L, mu, max_it=apg_it, tol=tol)
            total_ffts += fi; proj_calls += 1; proj_hits += int(hi)
            sc, bTc, Fmc, _ = eval_harmonic_surr_grad(xc, Vs_T, Vs_conj, norms, Fm_cum)
            if sc < best_surr:
                best_surr, best_xT, xT, bT, best_Fm = sc, xc.copy(), xc, bTc, Fmc
            else:
                pgd_step *= 0.5
        v = float(np.max(np.maximum(gamma - fast_C_xF(C, np.fft.fft(best_xT, axis=0, norm='ortho')), 0.0)))
        max_vio = max(max_vio, v)
        xTs.append(best_xT)
        Fm_cum += best_Fm

    dt_ms = (time.perf_counter() - t0) * 1000.0
    return dict(xTs=xTs, t_ms=dt_ms, max_vio=max_vio, ci_ok=bool(max_vio <= max(1e-3, tol * 10.0)),
                ffts=total_ffts, proj_tol_hit_rate=float(proj_hits / max(proj_calls, 1)))


def solve_frame_steelman_sf_pgd(frame, n_pgd=5, apg_it=30, pen_max=0.0, repair_mode='pos_dual',
                                max_repair=200, step_ratio=0.22, deadzone_init=0.40):
    """
    Splitting-Free PGD Steelman on (Box ∩ CI) with identical static init & frame-coupled Harmonic-CRB:
      - repair_mode == 'bitflip' (with pen_max > 0): EXACT global 1-bit greedy descent over ALL
        positive-score bits (vectorized chunks, zero shortlist truncation — guaranteed steepest
        1-bit neighbor on convex violation loss 0.5 ||[gamma - A x]_+||^2!) with explicit exit-reason logging.
      - repair_mode == 'pos_dual': hybrid splitting-free steelman borrowing our PosDual + sparse C^H dnu.
    """
    t0 = time.perf_counter()
    Vs = frame['Vs']
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    Ns0 = frame['Ns']
    idx = np.arange(Ns0)
    F_mat = np.exp(-2j * np.pi * np.outer(idx, idx) / Ns0) / np.sqrt(Ns0) if repair_mode == 'bitflip' else None
    t_setup = (time.perf_counter() - t0) * 1000.0

    Fm_cum = np.zeros(M, dtype=np.float64)
    xTs = []
    total_ffts = 0
    proj_calls = 0
    proj_hits = 0
    bitflip_exits = []

    for sym in frame['symbols']:
        Ns, Nt, K, eta, C, gamma = sym['Ns'], sym['Nt'], sym['K'], sym['eta'], sym['C'], sym['gamma']
        C_conj = np.ascontiguousarray(np.conj(C))
        CC_H = np.real(np.matmul(C, np.swapaxes(C_conj, 1, 2)))
        inv_L = (1.0 / (np.linalg.norm(CC_H, ord=2, axis=(1, 2)) + 1e-12))[:, None]

        xT = symmetric_static_init_xT(sym, Vs)
        mu = np.zeros((Ns, 2 * K))
        xT, mu, f0, h0 = proj_box_ci_dual_apg(xT, C, C_conj, gamma, eta, inv_L, mu, max_it=apg_it * 2, tol=1e-4)
        total_ffts += f0; proj_calls += 1; proj_hits += int(h0)
        for k in range(n_pgd):
            _, bT, _, _ = eval_harmonic_surr_grad(xT, Vs_T, Vs_conj, norms, Fm_cum)
            b_rms = float(np.sqrt(np.mean(np.abs(bT) ** 2))) + 1e-12
            pen = pen_max * max(0.0, (k - 1) / max(1, n_pgd - 2)) if pen_max > 0.0 else 0.0
            zT = xT + (0.6 * eta / b_rms) * bT + pen * xT
            xT, mu, fi, hi = proj_box_ci_dual_apg(zT, C, C_conj, gamma, eta, inv_L, mu, max_it=apg_it, tol=1e-4)
            total_ffts += fi; proj_calls += 1; proj_hits += int(hi)

        x_cont = xT
        x_bin = proj_1bit(x_cont, eta)
        Gx = np.fft.fft(x_bin, axis=0, norm='ortho')
        total_ffts += 1
        vio0 = np.maximum(gamma - fast_C_xF(C, Gx), 0.0)
        hit = float(np.max(vio0)) <= 1e-9

        if not hit and repair_mode == 'pos_dual':
            D_inv = 1.0 / np.maximum(np.sum(np.abs(C) ** 2, axis=2), 1e-6)
            b_rms = float(np.sqrt(np.mean(np.abs(x_cont) ** 2))) + 1e-12
            nu = D_inv * vio0
            act0 = np.any(vio0 > 0.0, axis=1)
            dT = np.fft.ifft(fast_CH_nu_sparse(C_conj, nu, act0), axis=0, norm='ortho')
            total_ffts += 1
            d_rms = float(np.sqrt(np.mean(np.abs(dT) ** 2))) + 1e-12
            s0 = (deadzone_init * b_rms) / d_rms
            dT *= s0
            step_p = (step_ratio * b_rms * np.sqrt(Nt)) * D_inv
            for _ in range(max_repair):
                x_bin = proj_1bit(x_cont + dT, eta)
                vio = np.maximum(gamma - fast_C_xF(C, np.fft.fft(x_bin, axis=0, norm='ortho')), 0.0)
                total_ffts += 1
                if float(np.max(vio)) <= 1e-9:
                    hit = True
                    break
                act = np.any(vio > 0.0, axis=1)
                dT += np.fft.ifft(fast_CH_nu_sparse(C_conj, step_p * vio, act), axis=0, norm='ortho')
                total_ffts += 1
        elif repair_mode == 'bitflip':
            if hit:
                bitflip_exits.append('feasible_at_init')
            else:
                cx = fast_C_xF(C, Gx)
                N_tot = Ns * Nt
                exit_r = 'budget_cap'
                for _ in range(max_repair):
                    vio = np.maximum(gamma - cx, 0.0)
                    if float(np.max(vio)) <= 1e-9:
                        hit = True
                        exit_r = 'feasible'
                        break
                    act = np.any(vio > 0.0, axis=1)
                    gT = np.fft.ifft(fast_CH_nu_sparse(C_conj, vio, act), axis=0, norm='ortho')
                    total_ffts += 1
                    all_sc = np.concatenate([(-2.0 * x_bin.real * gT.real).ravel(),
                                             (-2.0 * x_bin.imag * gT.imag).ravel()])
                    pos_idx = np.flatnonzero(all_sc > 0.0)
                    if pos_idx.size == 0:
                        exit_r = 'certified_1bit_local_min'
                        break
                    cur_loss = 0.5 * float(np.sum(vio * vio))
                    best_loss = cur_loss
                    best_ci = -1
                    best_dcx = None
                    # Vectorized EXACT global 1-bit greedy scan across ALL positive-score bits
                    # (strict float64 < best_loss, zero tolerance; certifies no 1-bit flip strictly decreases loss)
                    chunk = 128
                    for s0 in range(0, pos_idx.size, chunk):
                        sub = pos_idx[s0:s0 + chunk]
                        is_im = sub >= N_tot
                        rem = np.where(is_im, sub - N_tot, sub)
                        qs = rem // Nt
                        as_ = rem % Nt
                        deltas = np.where(is_im, -2j * x_bin[qs, as_].imag, -2.0 * x_bin[qs, as_].real)
                        C_sel = np.transpose(C[:, :, as_], (2, 0, 1))
                        F_sel = (F_mat[:, qs].T) * deltas[:, None]
                        dcx_blk = np.real(C_sel * F_sel[:, :, None])
                        vn_blk = np.maximum(gamma - (cx[None, :, :] + dcx_blk), 0.0)
                        losses = 0.5 * np.sum(vn_blk * vn_blk, axis=(1, 2))
                        mi = int(np.argmin(losses))
                        if float(losses[mi]) < best_loss:
                            best_loss = float(losses[mi])
                            best_ci = int(sub[mi])
                            best_dcx = dcx_blk[mi]
                    if best_ci < 0:
                        exit_r = 'certified_1bit_local_min'
                        break
                    is_im = best_ci >= N_tot
                    rem = best_ci - N_tot if is_im else best_ci
                    q, a = divmod(rem, Nt)
                    delta = (-2j * x_bin[q, a].imag) if is_im else (-2.0 * x_bin[q, a].real)
                    x_bin[q, a] += delta
                    cx += best_dcx
                bitflip_exits.append(exit_r)

        Fm_out = np.array([float(np.sum(np.abs(x_bin @ Vs_T[m]) ** 2)) + 1e-12 for m in range(M)])
        xTs.append(x_bin)
        Fm_cum += Fm_out

    dt_ms = (time.perf_counter() - t0) * 1000.0
    out = dict(xTs=xTs, t_ms=dt_ms, t_setup_ms=t_setup, ffts=total_ffts,
               proj_tol_hit_rate=float(proj_hits / max(proj_calls, 1)))
    if repair_mode == 'bitflip':
        out['bitflip_exits'] = bitflip_exits
    return out


def solve_frame_ours_sf_fh_pdca(frame, n_outer=3, max_first_hit=200, max_refine=60,
                                step_ratio=0.24, nu_decay=0.65, deadzone_init=0.40,
                                positive_only=True, frame_coupled=True, mode='harmonic',
                                use_wb_grad=False):
    """
    OURS: Splitting-Free Parseval Frame-Harmonic First-Order Candidate Generation +
          Monotone Feasible Acceptance + Positive-Only Dual Cone Ascent (SF-FH-PDCA).
    Wideband factors Vs_wb (when use_wb_grad=True) are built INSIDE the timed block.
    """
    t0 = time.perf_counter()
    Vs = frame['Vs']
    Vs_wb = build_per_target_V_wideband(
        frame['Nt'], frame['Nr'], frame['Ns'], frame['thetas'], frame['alphas2'], frame['freq_ratios']
    ) if use_wb_grad else None
    M = len(Vs)
    Vs_T = [np.ascontiguousarray(Vm.T) for Vm in Vs]
    Vs_conj = [np.ascontiguousarray(np.conj(Vm)) for Vm in Vs]
    norms = np.array([np.linalg.norm(Vm, 'fro') for Vm in Vs])
    t_setup = (time.perf_counter() - t0) * 1000.0

    Fm_cum = np.zeros(M, dtype=np.float64)
    xTs = []
    total_ffts = 0
    first_feas_times = []

    for sym in frame['symbols']:
        ts0 = time.perf_counter()
        Ns, Nt, K, eta, C, gamma = sym['Ns'], sym['Nt'], sym['K'], sym['eta'], sym['C'], sym['gamma']
        C_conj = np.ascontiguousarray(np.conj(C))
        D_inv = 1.0 / np.maximum(np.sum(np.abs(C) ** 2, axis=2), 1e-6)
        sqrt_Nt = np.sqrt(Nt)

        F_base = Fm_cum if frame_coupled else np.zeros(M, dtype=np.float64)
        xT = symmetric_static_init_xT(sym, Vs)

        surr0, bT, Fm0, gf0 = eval_harmonic_surr_grad(xT, Vs_T, Vs_conj, norms, F_base, mode=mode, Vs_wb=Vs_wb)
        total_ffts += gf0
        b_rms = float(np.sqrt(np.mean(np.abs(bT) ** 2))) + 1e-12
        GxT0 = np.fft.fft(xT, axis=0, norm='ortho')
        total_ffts += 1
        vio0 = np.maximum(gamma - fast_C_xF(C, GxT0), 0.0)

        best_feas = None
        best_any = (float(np.max(vio0)), xT.copy(), Fm0)
        t_first = None
        if float(np.max(vio0)) <= 1e-9:
            best_feas = (surr0, xT.copy(), Fm0)
            t_first = (time.perf_counter() - ts0) * 1000.0
            nu = np.zeros((Ns, 2 * K))
            dT = np.zeros_like(xT)
        else:
            nu = D_inv * vio0
            act0 = np.any(vio0 > 0.0, axis=1)
            dT = np.fft.ifft(fast_CH_nu_sparse(C_conj, nu, act0), axis=0, norm='ortho')
            total_ffts += 1
            d_rms = float(np.sqrt(np.mean(np.abs(dT) ** 2))) + 1e-12
            s0 = (deadzone_init * b_rms) / d_rms
            nu *= s0
            dT *= s0

        sr = step_ratio
        for _ in range(n_outer):
            b_rms = float(np.sqrt(np.mean(np.abs(bT) ** 2))) + 1e-12
            step = (sr * b_rms * sqrt_Nt) * D_inv
            lim = max_first_hit if best_feas is None else max_refine
            hit = False
            for _ in range(lim):
                xT_cur = proj_1bit(bT + dT, eta)
                GxT = np.fft.fft(xT_cur, axis=0, norm='ortho')
                total_ffts += 1
                subg = gamma - fast_C_xF(C, GxT)
                vio = np.maximum(subg, 0.0)
                v_max = float(np.max(vio))
                if v_max <= 1e-9:
                    hit = True
                    if t_first is None:
                        t_first = (time.perf_counter() - ts0) * 1000.0
                    break
                if v_max < best_any[0]:
                    best_any = (v_max, xT_cur.copy(), None)
                if positive_only:
                    dnu = step * vio
                    nu += dnu
                    act = np.any(vio > 0.0, axis=1)
                    dT += np.fft.ifft(fast_CH_nu_sparse(C_conj, dnu, act), axis=0, norm='ortho')
                else:
                    nu_new = np.maximum(nu + step * subg, 0.0)
                    dnu = nu_new - nu
                    nu = nu_new
                    act = np.any(dnu != 0.0, axis=1)
                    dT += np.fft.ifft(fast_CH_nu_sparse(C_conj, dnu, act), axis=0, norm='ortho')
                total_ffts += 1

            if hit:
                surr_cur, bT_new, Fm_cur, gfi = eval_harmonic_surr_grad(
                    xT_cur, Vs_T, Vs_conj, norms, F_base, mode=mode, Vs_wb=Vs_wb
                )
                total_ffts += gfi
                if best_feas is None or surr_cur < best_feas[0]:
                    best_feas = (surr_cur, xT_cur.copy(), Fm_cur)
                    b_rms_new = float(np.sqrt(np.mean(np.abs(bT_new) ** 2))) + 1e-12
                    ratio_b = b_rms_new / b_rms
                    bT = bT_new
                    nu *= (nu_decay * ratio_b)
                    dT *= (nu_decay * ratio_b)
                else:
                    nu *= (0.5 * (1.0 + nu_decay))
                    dT *= (0.5 * (1.0 + nu_decay))
            else:
                sr = min(sr * 1.8, 0.8)

        if best_feas is not None:
            x_out, Fm_out = best_feas[1], best_feas[2]
        else:
            x_out = best_any[1]
            _, _, Fm_out, gfb = eval_harmonic_surr_grad(x_out, Vs_T, Vs_conj, norms, F_base, mode=mode, Vs_wb=Vs_wb)
            total_ffts += gfb
        xTs.append(x_out)
        Fm_cum += Fm_out
        if t_first is not None:
            first_feas_times.append(t_first)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    return dict(xTs=xTs, t_ms=dt_ms, t_setup_ms=t_setup, ffts=total_ffts,
                t_first_feas_ms=float(np.sum(first_feas_times)) if len(first_feas_times) == frame['L'] else None)


# =============================================================================
# 4. Pre-Race Gate (Unit Tests, FD Jacobian, Singularity/NaN, MILP, Normal Pt)
# =============================================================================

def run_pre_race_gate():
    checks = {}
    # Test 1: Dense-matrix linear algebra, adjoint, Woodbury, Parseval, proj_box_ci_dual_apg early-exit fix
    fr = build_frame(Nt=8, Nr=8, Ns=16, K=2, L=2, alphas2=[0.2, 0.1, 0.5], frame_seed=101)
    sym = fr['symbols'][0]
    Ns, Nt, Nr, K, C, Q = sym['Ns'], sym['Nt'], sym['Nr'], sym['K'], sym['C'], sym['Q']
    C_conj = np.ascontiguousarray(np.conj(C))
    rng = np.random.default_rng(7)
    xT = rng.standard_normal((Ns, Nt)) + 1j * rng.standard_normal((Ns, Nt))
    xF = np.fft.fft(xT, axis=0, norm='ortho')
    nu = rng.standard_normal((Ns, 2 * K))
    nu[0::2] = 0.0

    err_cx = float(np.max(np.abs(fast_C_xF(C, xF) - np.array([np.real(C[n] @ xF[n]) for n in range(Ns)]))))
    err_chnu = float(np.max(np.abs(fast_CH_nu(C_conj, nu) - np.array([C[n].conj().T @ nu[n] for n in range(Ns)]))))
    act = np.any(nu != 0.0, axis=1)
    err_sparse = float(np.max(np.abs(fast_CH_nu_sparse(C_conj, nu, act) - fast_CH_nu(C_conj, nu))))
    lhs_adj = float(np.sum(nu * fast_C_xF(C, xF)))
    rhs_adj = float(np.real(np.vdot(np.fft.ifft(fast_CH_nu(C_conj, nu), axis=0, norm='ortho'), xT)))
    err_adj = abs(lhs_adj - rhs_adj)

    rho = 2.3
    Ainv = np.linalg.inv(rho * np.eye(Nt) - Q)
    eQ, VQ = np.linalg.eigh(Q)
    keep = eQ > 1e-10
    ep, Vp = eQ[keep], VQ[:, keep]
    w_e = ep / (rho * (rho - ep))
    Ainv_q_fast = (1.0 / rho) * xF + ((xF @ Vp.conj()) * w_e[None, :]) @ Vp.T
    Ainv_q_ref = np.array([Ainv @ xF[n] for n in range(Ns)])
    err_woodb = float(np.max(np.abs(Ainv_q_fast - Ainv_q_ref)))

    err_parseval = 0.0
    for Vm in fr['Vs']:
        Qm = Vm.conj().T @ Vm
        f_freq = float(np.real(np.sum(np.conj(xF) * (xF @ Qm.T))))
        f_time = float(np.sum(np.abs(xT @ Vm.T) ** 2))
        err_parseval = max(err_parseval, abs(f_freq - f_time) / max(abs(f_freq), 1.0))

    # Verify proj_box_ci_dual_apg early-exit returns exact <= tol point
    CC_H = np.real(np.matmul(C, np.swapaxes(C_conj, 1, 2)))
    inv_L = (1.0 / (np.linalg.norm(CC_H, ord=2, axis=(1, 2)) + 1e-12))[:, None]
    xp, _, _, proj_hit = proj_box_ci_dual_apg(xT, C, C_conj, sym['gamma'], sym['eta'], inv_L, max_it=300, tol=1e-4)
    proj_vio = float(np.max(np.maximum(sym['gamma'] - fast_C_xF(C, np.fft.fft(xp, axis=0, norm='ortho')), 0.0)))

    # Verify wideband physical consistency (exact df spacing & Fraunhofer < tau < 0.25*Tsym)
    fr_wb = build_frame(Nt=16, Nr=16, Ns=128, K=4, L=1, alphas2=[0.2, 0.1, 0.5],
                        fc_hz=28e9, bw_frac=0.10, frame_seed=105)
    wb_df_rel_err = float(np.max(np.abs(np.diff(fr_wb['freq_ratios']) * fr_wb['fc_hz'] - fr_wb['df'])) / fr_wb['df'])
    tau_F_wb = float((16 - 1) ** 2) / 28e9
    wb_delay_ok = bool(np.all(fr_wb['taus'] > tau_F_wb) and np.all(fr_wb['taus'] < 0.25 * fr_wb['Tsym']))

    checks['test1_linalg_parseval_proj'] = dict(
        err_cx=err_cx, err_chnu=err_chnu, err_sparse=err_sparse,
        err_adj=err_adj, err_woodb=err_woodb, err_parseval=err_parseval,
        proj_vio=proj_vio, proj_hit=bool(proj_hit),
        wb_df_rel_err=wb_df_rel_err, wb_delay_phys_ok=wb_delay_ok,
        ok=bool(max(err_cx, err_chnu, err_sparse, err_adj, err_woodb, err_parseval) < 1e-12
                and proj_hit and proj_vio <= 1e-4 + 1e-12 and wb_df_rel_err < 1e-10 and wb_delay_ok),
    )

    # Test 2: Finite-difference gradient check for harmonic objective
    Vs = fr['Vs']
    Vs_T = [Vm.T for Vm in Vs]
    Vs_conj = [np.conj(Vm) for Vm in Vs]
    F_base = np.array([50.0, 20.0, 80.0])
    def surr_fn(X):
        return float(np.sum([1.0 / (F_base[m] + np.sum(np.abs(X @ Vs_T[m]) ** 2)) for m in range(len(Vs))]))
    dX = rng.standard_normal((Ns, Nt)) + 1j * rng.standard_normal((Ns, Nt))
    eps_fd = 1e-7
    fd_dir = (surr_fn(xT + eps_fd * dX) - surr_fn(xT - eps_fd * dX)) / (2.0 * eps_fd)
    Fm_now = np.array([float(np.sum(np.abs(xT @ Vs_T[m]) ** 2)) for m in range(len(Vs))])
    w_un = 1.0 / ((F_base + Fm_now) ** 2)
    bT_un = sum(w_un[m] * ((xT @ Vs_T[m]) @ Vs_conj[m]) for m in range(len(Vs)))
    ana_dir = -2.0 * float(np.real(np.vdot(bT_un, dX)))
    err_grad_fd = abs(fd_dir - ana_dir) / max(abs(ana_dir), 1e-12)
    checks['test2_grad_fd'] = dict(rel_err=err_grad_fd, ok=bool(err_grad_fd < 1e-7))

    # Test 3: Independent FD Jacobian, Rank-1 Tx-loss detection, Endfire/DC singularity & NaN rejection!
    xTs_rand = [proj_1bit(rng.standard_normal((Ns, Nt)) + 1j * rng.standard_normal((Ns, Nt)), sym['eta']) for _ in range(fr['L'])]
    M = fr['M']
    def echo_vec(th_v, tau_v, v_v, ar_v, ai_v):
        at_l, _ = build_steering_and_deriv(Nt, th_v, 1.0)
        ar_l, _ = build_steering_and_deriv(Nr, th_v, 1.0)
        n_i = np.arange(Ns, dtype=np.float64)
        out_all = []
        for l_i in range(fr['L']):
            xF_l = np.fft.fft(xTs_rand[l_i], axis=0, norm='ortho')
            atH_x = xF_l @ np.conj(at_l)
            ph = np.exp(-1j * 2.0 * np.pi * np.outer(n_i * fr['df'], tau_v) + 1j * 2.0 * np.pi * l_i * fr['T_sym_tot'] * v_v[None, :])
            s_l = np.zeros((Ns, Nr), dtype=np.complex128)
            for m in range(M):
                s_l += (ar_v[m] + 1j * ai_v[m]) * ((ph[:, m] * atH_x[:, m])[:, None] * ar_l[:, m][None, :])
            out_all.append(s_l.ravel())
        return np.concatenate(out_all)

    params0 = np.concatenate([fr['thetas'], fr['taus'], fr['vs'], fr['alphas'].real, fr['alphas'].imag])
    steps_fd = np.concatenate([np.full(M, 1e-7), np.full(M, 1e-11), np.full(M, 1e-4), np.full(2 * M, 1e-7)])
    J_fd = np.empty((5 * M, fr['L'] * Ns * Nr), dtype=np.complex128)
    for pi in range(5 * M):
        dp = np.zeros(5 * M); dp[pi] = steps_fd[pi]
        p_p, p_m = params0 + dp, params0 - dp
        vp = echo_vec(p_p[:M], p_p[M:2*M], p_p[2*M:3*M], p_p[3*M:4*M], p_p[4*M:])
        vm = echo_vec(p_m[:M], p_m[M:2*M], p_m[2*M:3*M], p_m[3*M:4*M], p_m[4*M:])
        J_fd[pi] = (vp - vm) / (2.0 * steps_fd[pi])
    F_fd = (2.0 / fr['sigs2']) * np.real(J_fd @ J_fd.conj().T)
    ds = np.sqrt(np.maximum(np.diag(F_fd[M:, M:]), 1e-30))
    efim_fd = F_fd[:M, :M] - (F_fd[:M, M:] / ds[None, :]) @ np.linalg.solve(F_fd[M:, M:] / np.outer(ds, ds), (F_fd[:M, M:] / ds[None, :]).T)
    rcrb_fd = float(np.rad2deg(np.sqrt(np.trace(np.linalg.inv(efim_fd)))))
    met_ana = compute_exact_frame_metrics(xTs_rand, fr)
    err_efim = abs(rcrb_fd - met_ana['rcrb_deg']) / rcrb_fd

    fr1 = build_frame(Nt=8, Nr=8, Ns=16, K=2, L=2, alphas2=[0.5], fixed_thetas_deg=[20.0], frame_seed=102)
    at1, dat1 = build_steering_and_deriv(8, fr1['thetas'])
    u_beam = proj_1bit(at1[:, 0] + 1.5 * dat1[:, 0] / np.linalg.norm(dat1[:, 0]) * np.linalg.norm(at1[:, 0]), fr1['eta'])
    rng_r1 = np.random.default_rng(102)
    xTs_r1 = [rng_r1.choice([1.0, -1.0, 1j, -1j], size=(16, 1)) * u_beam[None, :] for _ in range(2)]
    met_r1 = compute_exact_frame_metrics(xTs_r1, fr1)
    r1_gap_ok = (not met_r1['singular']) and (met_r1['rcrb_deg'] > met_r1['diag_lb_deg'] * 1.15)

    # Endfire (90 deg -> cos=0 -> singular angle FIM!) & NaN waveform rejection!
    fr_ef = build_frame(Nt=8, Nr=8, Ns=16, K=2, L=2, alphas2=[0.5], fixed_thetas_deg=[90.0], frame_seed=104)
    met_ef = compute_exact_frame_metrics(xTs_r1, fr_ef)
    xTs_nan = [np.full((16, 8), np.nan + 1j * np.nan) for _ in range(2)]
    ver_nan = verify_alphabet_and_ci(xTs_nan, fr1)
    met_nan = compute_exact_frame_metrics(xTs_nan, fr1)

    checks['test3_efim_fd_singular_nan'] = dict(
        rcrb_ana=met_ana['rcrb_deg'], rcrb_fd=rcrb_fd, rel_err=err_efim,
        rank1_rcrb=met_r1['rcrb_deg'], rank1_diag_lb=met_r1['diag_lb_deg'],
        rank1_tx_loss_detected=bool(r1_gap_ok),
        endfire_singular_none=bool(met_ef['singular'] and met_ef['rcrb_deg'] is None),
        nan_rejected=bool((not ver_nan['alpha_ok']) and (not ver_nan['ci_ok']) and met_nan['singular'] and met_nan['rcrb_deg'] is None),
        ok=bool(err_efim < 1e-5 and r1_gap_ok and met_ef['singular'] and met_ef['rcrb_deg'] is None
                and (not ver_nan['alpha_ok']) and (not ver_nan['ci_ok']) and met_nan['rcrb_deg'] is None),
    )

    # Test 4: Exact QPSK SER vs 200k Monte Carlo check
    z_test = 2.5 + 0.4j
    d1 = (z_test.real + z_test.imag) / np.sqrt(2.0)
    d2 = (z_test.real - z_test.imag) / np.sqrt(2.0)
    ser_ana = float(1.0 - (1.0 - 0.5 * erfc(d1)) * (1.0 - 0.5 * erfc(d2)))
    noise = (rng.standard_normal(200000) + 1j * rng.standard_normal(200000)) / np.sqrt(2.0)
    ser_mc = float(np.mean(np.abs(np.angle(z_test + noise)) > np.pi / 4.0))
    err_ser = abs(ser_ana - ser_mc) / max(ser_ana, 1e-6)
    checks['test4_qpsk_ser_mc'] = dict(ser_ana=ser_ana, ser_mc=ser_mc, rel_err=err_ser, ok=bool(err_ser < 0.05))

    # Test 5: Exact Small-Scale MILP vs Continuous Box LP Margin Certification (Nt=8, Ns=8, K=2)
    fr_milp = build_frame(Nt=8, Nr=8, Ns=8, K=2, L=1, alphas2=[0.2, 0.1, 0.5], frame_seed=103)
    sym_m = fr_milp['symbols'][0]
    Ns_m, Nt_m, K_m, eta_m, C_m, gam_m = sym_m['Ns'], sym_m['Nt'], sym_m['K'], sym_m['eta'], sym_m['C'], sym_m['gamma']
    idx_m = np.arange(Ns_m)
    F_m = np.exp(-2j * np.pi * np.outer(idx_m, idx_m) / Ns_m) / np.sqrt(Ns_m)
    D_c = np.zeros((Ns_m * 2 * K_m, Ns_m * Nt_m), dtype=np.complex128)
    for n in range(Ns_m):
        for q in range(Ns_m):
            D_c[n * 2 * K_m:(n + 1) * 2 * K_m, q * Nt_m:(q + 1) * Nt_m] = C_m[n] * F_m[n, q]
    A_real = np.hstack([D_c.real, -D_c.imag])
    d_vars = A_real.shape[1]
    A_lp = np.hstack([2.0 * eta_m * A_real, -np.ones((A_real.shape[0], 1))])
    lb_con = eta_m * (A_real @ np.ones(d_vars))
    c_obj = np.zeros(d_vars + 1); c_obj[-1] = -1.0
    res_lp = linprog(c_obj, A_ub=-A_lp, b_ub=-lb_con, bounds=[(0.0, 1.0)] * d_vars + [(None, None)], method='highs')
    t_lp = float(-res_lp.fun)
    u_lp = res_lp.x[:d_vars]
    lp_frac = int(np.sum((u_lp > 1e-4) & (u_lp < 1.0 - 1e-4)))
    integrality = np.concatenate([np.ones(d_vars), np.zeros(1)])
    res_milp = milp(c=c_obj, integrality=integrality,
                    bounds=Bounds(np.concatenate([np.zeros(d_vars), [-1e6]]), np.concatenate([np.ones(d_vars), [1e6]])),
                    constraints=LinearConstraint(A_lp, lb=lb_con, ub=np.full(A_real.shape[0], np.inf)),
                    options={'time_limit': 5.0})
    t_milp_incumbent = float(-res_milp.fun) if (res_milp.success or res_milp.x is not None) else None
    ours_m = solve_frame_ours_sf_fh_pdca(fr_milp, n_outer=3)
    ver_m = verify_alphabet_and_ci(ours_m['xTs'], fr_milp)
    checks['test5_small_milp_cert'] = dict(
        gamma=gam_m, t_lp_max=t_lp, lp_frac_coords=lp_frac,
        t_milp_incumbent=t_milp_incumbent, milp_status=int(res_milp.status),
        milp_note="status=0 optimal, status=1 time-limit feasible incumbent",
        ours_feasible=ver_m['ci_ok'],
        ok=bool(t_lp >= gam_m and lp_frac <= 2 * K_m * Ns_m and ver_m['ci_ok']
                and (t_milp_incumbent is None or t_milp_incumbent >= gam_m - 1e-6)),
    )

    # Test 6: Huang'26 Normal Point Operating Check (Nt=8, Nr=8, Ns=32, K=2, L=10, QPSK 20dBm, eps_c=1e-4)
    # Uses the EXACT SAME Pub_Huang26_Faithful budget (beta0=0.25, max_outer=60, I_inner=80, apg_max=200) as primary!
    fr_h = build_frame(Nt=8, Nr=8, Ns=32, K=2, L=10, alphas2=[0.2, 0.1, 0.5], omega_psk=4,
                       P=100.0, sigc2=1.0, sigs2=0.1, eps_c=1e-4, frame_seed=600,
                       fixed_thetas_deg=[-20.0, 0.0, 35.0], randomize_targets=False)
    r_no_td = solve_frame_huang26_faithful(fr_h, beta0=0.25, max_outer=60, I_inner=80, apg_max=200, use_td_ci=False, record_trace=True)
    r_pub = solve_frame_huang26_faithful(fr_h, beta0=0.25, max_outer=60, I_inner=80, apg_max=200, use_td_ci=True, record_trace=True)
    r_ref = solve_frame_continuous_box_ref(fr_h, n_pgd=12, apg_it=250, tol=1e-5)
    r_ours = solve_frame_ours_sf_fh_pdca(fr_h, n_outer=3)
    # Scale-invariant 1-bit Sensing-only tr(F_tt) upper reference on exact fr_h Q:
    Q_h = sum(Vm.conj().T @ Vm for Vm in fr_h['Vs'])
    eta_h = fr_h['symbols'][0]['eta']
    rng_s = np.random.default_rng(600)
    best_1b_q = 0.0
    for _ in range(60):
        z_s = rng_s.standard_normal(fr_h['Nt']) + 1j * rng_s.standard_normal(fr_h['Nt'])
        x_s = proj_1bit(z_s, eta_h)
        for _ in range(25):
            x_s = proj_1bit(Q_h @ x_s, eta_h)
        best_1b_q = max(best_1b_q, float(np.real(x_s.conj() @ Q_h @ x_s)))
    sens_only_1bit_tr_Ftt = (2.0 / fr_h['sigs2']) * fr_h['L'] * fr_h['Ns'] * best_1b_q

    v_no_td = verify_alphabet_and_ci(r_no_td['xTs'], fr_h)
    v_pub = verify_alphabet_and_ci(r_pub['xTs'], fr_h)
    v_ours = verify_alphabet_and_ci(r_ours['xTs'], fr_h)
    m_no_td = compute_exact_frame_metrics(r_no_td['xTs'], fr_h)
    m_pub = compute_exact_frame_metrics(r_pub['xTs'], fr_h)
    m_ref = compute_exact_frame_metrics(r_ref['xTs'], fr_h)
    m_ours = compute_exact_frame_metrics(r_ours['xTs'], fr_h)
    # Verify Fig. 1-2 normal point using exact primary Pub budget & scale-invariant Fig. 2 bounds:
    # (Centered unnormalized ULA per Huang-Shao-Liu 2607.02878 yields tr_Ftt~3.9e8, 1-bit sensing-only~7.3e8;
    #  any constant steering normalization cancels identically in pub_tr_Ftt / sens_only_1bit_tr_Ftt and all dB ratios!)
    td_ci_helps = (v_pub['max_ci_vio'] is not None and v_no_td['max_ci_vio'] is not None
                   and v_pub['max_ci_vio'] < v_no_td['max_ci_vio'])
    td_ci_ser_helps = (m_pub['ser'] is not None and m_no_td['ser'] is not None
                       and np.isfinite(m_pub['ser']) and np.isfinite(m_no_td['ser'])
                       and m_pub['ser'] < m_no_td['ser'])
    pub_r_init_mean = float(np.mean([tr[0][1] for tr in r_pub['traces']]))
    pub_r_final_mean = float(np.mean([tr[-1][1] for tr in r_pub['traces']]))
    pub_delta_init_mean = float(np.mean([tr[0][2] for tr in r_pub['traces']]))
    pub_delta_final_mean = float(np.mean([tr[-1][2] for tr in r_pub['traces']]))
    pub_r_decreases = bool(np.isfinite(pub_r_init_mean) and np.isfinite(pub_r_final_mean)
                           and pub_r_final_mean < pub_r_init_mean)
    pub_delta_decreases = bool(np.isfinite(pub_delta_init_mean) and np.isfinite(pub_delta_final_mean)
                               and pub_delta_final_mean < pub_delta_init_mean)
    both_rcrb_valid = (m_pub['rcrb_deg'] is not None and m_ours['rcrb_deg'] is not None
                       and m_ref['rcrb_deg'] is not None
                       and np.isfinite(m_pub['rcrb_deg']) and np.isfinite(m_ours['rcrb_deg'])
                       and np.isfinite(m_ref['rcrb_deg'])
                       and m_pub['ser'] is not None and np.isfinite(m_pub['ser'])
                       and m_ours['ser'] is not None and np.isfinite(m_ours['ser']))
    pub_tr_ratio = (m_pub['tr_Ftt'] / sens_only_1bit_tr_Ftt) if (m_pub['tr_Ftt'] is not None and sens_only_1bit_tr_Ftt > 0) else None
    pub_sep_and_bounds_ok = bool(
        both_rcrb_valid
        and (m_pub['ser'] <= 1e-4)
        and (pub_tr_ratio is not None and 0.45 <= pub_tr_ratio <= 1.00)
        and (m_ref['rcrb_deg'] < m_pub['rcrb_deg'])
        and (r_pub['apg_cap_hit_frac'] == 0.0)
    )
    checks['test6_huang26_normal_point'] = dict(
        no_td_ci_max_vio=v_no_td['max_ci_vio'], no_td_ci_ser=m_no_td['ser'],
        no_td_ci_primal_r=r_no_td['final_primal_r_max'],
        pub_max_vio=v_pub['max_ci_vio'], pub_primal_r_init_mean=pub_r_init_mean,
        pub_primal_r_final_mean=pub_r_final_mean, pub_primal_r_max=r_pub['final_primal_r_max'],
        pub_delta_init_mean=pub_delta_init_mean, pub_delta_final_mean=pub_delta_final_mean,
        pub_r_decreases=pub_r_decreases, pub_delta_decreases=pub_delta_decreases,
        pub_apg_cap_hit_frac=r_pub['apg_cap_hit_frac'],
        td_ci_reduces_violation=bool(td_ci_helps), td_ci_reduces_ser=bool(td_ci_ser_helps),
        pub_t_ms=r_pub['t_ms'], pub_rcrb_deg=m_pub['rcrb_deg'], pub_tr_Ftt=m_pub['tr_Ftt'], pub_ser=m_pub['ser'],
        sens_only_1bit_tr_Ftt=sens_only_1bit_tr_Ftt, pub_tr_over_sens_only=pub_tr_ratio,
        pub_sep_and_bounds_ok=pub_sep_and_bounds_ok,
        ref_max_vio=r_ref['max_vio'], ref_ci_ok=r_ref['ci_ok'],
        ref_proj_tol_hit_rate=r_ref['proj_tol_hit_rate'], ref_rcrb_deg=m_ref['rcrb_deg'],
        ours_ci_ok=v_ours['ci_ok'], ours_alpha_ok=v_ours['alpha_ok'], ours_t_ms=r_ours['t_ms'],
        ours_rcrb_deg=m_ours['rcrb_deg'], ours_tr_Ftt=m_ours['tr_Ftt'], ours_ser=m_ours['ser'],
        scale_note="Centered unnormalized ULA (||a_t||^2=Nt, ||a_r||^2=Nr, matching Huang-Shao-Liu 2607.02878) yields tr(F_tt)~3.9e8 (vs 1-bit sensing-only 7.3e8, ratio ~0.54) and RCRB~0.011 deg; Huang'26 2609.36745v1 omits steering normalization and plots ~8x lower tr(F_tt) [3.0-6.5e7] / sqrt(8)x higher RCRB [2.5-6.5e-2 deg], a constant factor that cancels identically in all dB ratios and pub_tr_over_sens_only.",
        ok=bool(td_ci_helps and td_ci_ser_helps and pub_r_decreases and pub_delta_decreases
                and pub_sep_and_bounds_ok and v_ours['ci_ok'] and v_ours['alpha_ok']
                and r_ref['ci_ok'] and m_ours['ser'] <= 1e-4 and m_ours['rcrb_deg'] <= m_pub['rcrb_deg']),
    )

    all_ok = all(v['ok'] for v in checks.values())
    return dict(all_ok=all_ok, checks=checks)


# =============================================================================
# 5. Paired Bootstrap, Randomized Arm Order, & Strict Valid-Pair Aggregation
# =============================================================================

def is_pos_finite(v):
    return (v is not None) and bool(np.isfinite(v)) and (float(v) > 0.0)


def finite_or_none(v):
    if v is None:
        return None
    fv = float(v)
    return fv if np.isfinite(fv) else None


def sanitize_json(obj, counter=None):
    """Recursively replace any non-finite float with None before strict allow_nan=False serialization."""
    if counter is None:
        counter = [0]
    if isinstance(obj, dict):
        return {k: sanitize_json(v, counter) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_json(v, counter) for v in obj]
    if isinstance(obj, (float, np.floating)):
        fv = float(obj)
        if not np.isfinite(fv):
            counter[0] += 1
            return None
        return fv
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    return obj


def paired_bootstrap_ci(vals, stat='mean', n_boot=4000, seed=12345, alpha=0.05):
    arr = np.asarray(vals, dtype=np.float64)
    n = len(arr)
    if n == 0 or not np.all(np.isfinite(arr)):
        return None
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    samples = arr[idx]
    if stat == 'geomean':
        if np.any(arr <= 0.0):
            return None
        pt = float(np.exp(np.mean(np.log(arr))))
        bstats = np.exp(np.mean(np.log(samples), axis=1))
    elif stat == 'median':
        pt = float(np.median(arr))
        bstats = np.median(samples, axis=1)
    else:
        pt = float(np.mean(arr))
        bstats = np.mean(samples, axis=1)
    lo, hi = np.quantile(bstats, [alpha / 2.0, 1.0 - alpha / 2.0])
    return dict(point=pt, ci_lo=float(lo), ci_hi=float(hi), n=n)


def eval_arms_on_frames(frames, arm_specs, include_ref=True):
    """Run all specified arms in deterministic per-frame randomized order to eliminate order bias."""
    arm_names = list(arm_specs.keys())
    per_arm = {name: [] for name in arm_names}
    ref_list = []

    for fr in frames:
        if include_ref:
            rr = solve_frame_continuous_box_ref(fr, n_pgd=10, apg_it=200, tol=1e-4)
            mr = compute_exact_frame_metrics(rr['xTs'], fr)
            ref_list.append(dict(
                frame_seed=fr['frame_seed'], t_ms=finite_or_none(rr['t_ms']),
                max_vio=finite_or_none(rr['max_vio']), ci_ok=bool(rr['ci_ok']),
                proj_tol_hit_rate=finite_or_none(rr.get('proj_tol_hit_rate')),
                rcrb_deg=finite_or_none(mr['rcrb_deg']),
                worst_rcrb_deg=finite_or_none(mr['worst_target_rcrb_deg']),
                diag_lb_deg=finite_or_none(mr['diag_lb_deg']), singular=bool(mr['singular']),
            ))

        perm_rng = np.random.default_rng(fr['frame_seed'] * 1009 + 17)
        order = [arm_names[i] for i in perm_rng.permutation(len(arm_names))]
        frame_res = {}
        for name in order:
            res = arm_specs[name](fr)
            ver = verify_alphabet_and_ci(res['xTs'], fr)
            met = compute_exact_frame_metrics(res['xTs'], fr)
            valid_1bit = bool(
                ver['finite_ok'] and ver['alpha_ok'] and ver['ci_ok']
                and (not met['singular'])
                and is_pos_finite(met['rcrb_deg'])
                and is_pos_finite(met['worst_target_rcrb_deg'])
                and is_pos_finite(res['t_ms'])
            )
            frame_res[name] = dict(
                frame_seed=fr['frame_seed'],
                t_ms=finite_or_none(res['t_ms']),
                t_setup_ms=finite_or_none(res.get('t_setup_ms', 0.0)),
                t_first_feas_ms=finite_or_none(res.get('t_first_feas_ms', None)),
                ffts=int(res['ffts']),
                final_primal_r_max=finite_or_none(res.get('final_primal_r_max', None)),
                returned_primal_r_max=finite_or_none(res.get('returned_primal_r_max', None)),
                outer_cap_hit_frac=finite_or_none(res.get('outer_cap_hit_frac', None)),
                apg_cap_hit_frac=finite_or_none(res.get('apg_cap_hit_frac', None)),
                proj_tol_hit_rate=finite_or_none(res.get('proj_tol_hit_rate', None)),
                bitflip_exits=res.get('bitflip_exits', None),
                alpha_ok=bool(ver['alpha_ok']),
                ci_ok=bool(ver['ci_ok']),
                valid_1bit=valid_1bit,
                max_ci_vio=finite_or_none(ver['max_ci_vio']),
                rcrb_deg=finite_or_none(met['rcrb_deg']),
                worst_rcrb_deg=finite_or_none(met['worst_target_rcrb_deg']),
                diag_lb_deg=finite_or_none(met['diag_lb_deg']),
                tr_Ftt=finite_or_none(met['tr_Ftt']),
                ser=finite_or_none(met['ser']),
                singular=bool(met['singular']),
            )
        for name in arm_names:
            per_arm[name].append(frame_res[name])

    agg = {}
    for name, rows in per_arm.items():
        ts = [r['t_ms'] for r in rows if is_pos_finite(r['t_ms'])]
        rcrbs_ok = [r['rcrb_deg'] for r in rows if is_pos_finite(r['rcrb_deg'])]
        w_ok = [r['worst_rcrb_deg'] for r in rows if is_pos_finite(r['worst_rcrb_deg'])]
        sers_ok = [r['ser'] for r in rows if r['ser'] is not None and np.isfinite(r['ser'])]
        feass = [bool(r['valid_1bit']) for r in rows]
        vios_ok = [r['max_ci_vio'] for r in rows if r['max_ci_vio'] is not None and np.isfinite(r['max_ci_vio'])]
        pr_ok = [r['final_primal_r_max'] for r in rows if r['final_primal_r_max'] is not None and np.isfinite(r['final_primal_r_max'])]
        rpr_ok = [r['returned_primal_r_max'] for r in rows if r.get('returned_primal_r_max') is not None and np.isfinite(r['returned_primal_r_max'])]
        ocap_ok = [r['outer_cap_hit_frac'] for r in rows if r.get('outer_cap_hit_frac') is not None and np.isfinite(r['outer_cap_hit_frac'])]
        apg_ok = [r['apg_cap_hit_frac'] for r in rows if r['apg_cap_hit_frac'] is not None and np.isfinite(r['apg_cap_hit_frac'])]
        ptol_ok = [r['proj_tol_hit_rate'] for r in rows if r['proj_tol_hit_rate'] is not None and np.isfinite(r['proj_tol_hit_rate'])]
        bf_counts = {}
        for r in rows:
            if r.get('bitflip_exits'):
                for ex in r['bitflip_exits']:
                    bf_counts[ex] = bf_counts.get(ex, 0) + 1
        agg[name] = dict(
            n_frames=len(rows),
            feas_count=int(sum(feass)),
            feas_rate=float(np.mean(feass)),
            t_mean_ms=float(np.mean(ts)) if ts else None,
            t_median_ms=float(np.median(ts)) if ts else None,
            t_p95_ms=float(np.percentile(ts, 95)) if ts else None,
            t_setup_mean_ms=float(np.mean([r['t_setup_ms'] for r in rows if r['t_setup_ms'] is not None])),
            ffts_mean=float(np.mean([r['ffts'] for r in rows])),
            rcrb_geomean_deg=float(np.exp(np.mean(np.log(rcrbs_ok)))) if rcrbs_ok else None,
            worst_rcrb_geomean_deg=float(np.exp(np.mean(np.log(w_ok)))) if w_ok else None,
            ser_mean=float(np.mean(sers_ok)) if sers_ok else None,
            max_ci_vio_max=float(max(vios_ok)) if vios_ok else None,
            final_primal_r_median=float(np.median(pr_ok)) if pr_ok else None,
            final_primal_r_max=float(max(pr_ok)) if pr_ok else None,
            returned_primal_r_median=float(np.median(rpr_ok)) if rpr_ok else None,
            returned_primal_r_max=float(max(rpr_ok)) if rpr_ok else None,
            outer_cap_hit_frac_mean=float(np.mean(ocap_ok)) if ocap_ok else None,
            apg_cap_hit_frac_mean=float(np.mean(apg_ok)) if apg_ok else None,
            proj_tol_hit_rate_mean=float(np.mean(ptol_ok)) if ptol_ok else None,
            bitflip_exit_counts=bf_counts if bf_counts else None,
            singular_count=int(sum(r['singular'] for r in rows)),
        )
    if include_ref and ref_list:
        rcrbs_r = [r['rcrb_deg'] for r in ref_list if is_pos_finite(r['rcrb_deg'])]
        ptol_r = [r['proj_tol_hit_rate'] for r in ref_list if r['proj_tol_hit_rate'] is not None]
        vios_r = [r['max_vio'] for r in ref_list if r['max_vio'] is not None]
        agg['Ref_Continuous_BoxCI'] = dict(
            n_frames=len(ref_list),
            feas_count=int(sum(r['ci_ok'] and (not r['singular']) for r in ref_list)),
            t_mean_ms=float(np.mean([r['t_ms'] for r in ref_list if is_pos_finite(r['t_ms'])])),
            rcrb_geomean_deg=float(np.exp(np.mean(np.log(rcrbs_r)))) if rcrbs_r else None,
            max_vio_max=float(max(vios_r)) if vios_r else None,
            proj_tol_hit_rate_mean=float(np.mean(ptol_r)) if ptol_r else None,
        )
    return per_arm, agg, ref_list


def compute_paired_comparisons(per_arm, ours_key='OURS_SF_FH_PDCA', rivals=None):
    if rivals is None:
        rivals = [k for k in per_arm.keys() if k != ours_key]
    comps = {}
    o_rows = per_arm[ours_key]
    for rk in rivals:
        r_rows = per_arm[rk]
        if len(o_rows) != len(r_rows):
            raise ValueError(f"Mismatched frame count for rival {rk}: {len(o_rows)} vs {len(r_rows)}")
        for o, r in zip(o_rows, r_rows):
            if o['frame_seed'] != r['frame_seed']:
                raise ValueError(f"Mismatched frame seed for rival {rk}: {o['frame_seed']} vs {r['frame_seed']}")

        valid_metric_pairs = [
            (o, r) for o, r in zip(o_rows, r_rows)
            if (o['valid_1bit'] and (not r['singular'])
                and is_pos_finite(r['rcrb_deg']) and is_pos_finite(r['worst_rcrb_deg'])
                and is_pos_finite(r['t_ms']))
        ]
        both_feas = [(o, r) for o, r in zip(o_rows, r_rows) if (o['valid_1bit'] and r['valid_1bit'])]

        spd_all = [r['t_ms'] / o['t_ms'] for o, r in valid_metric_pairs]
        rcrb_db_all = [20.0 * np.log10(r['rcrb_deg'] / o['rcrb_deg']) for o, r in valid_metric_pairs]
        w_db_all = [20.0 * np.log10(r['worst_rcrb_deg'] / o['worst_rcrb_deg']) for o, r in valid_metric_pairs]
        ser_pairs_all = [
            (o['ser'], r['ser']) for o, r in valid_metric_pairs
            if (o['ser'] is not None and r['ser'] is not None and np.isfinite(o['ser']) and np.isfinite(r['ser']))
        ]
        ser_ours_paired_mean = float(np.mean([p[0] for p in ser_pairs_all])) if ser_pairs_all else None
        ser_rival_paired_mean = float(np.mean([p[1] for p in ser_pairs_all])) if ser_pairs_all else None

        spd_bf = [r['t_ms'] / o['t_ms'] for o, r in both_feas]
        rcrb_db_bf = [20.0 * np.log10(r['rcrb_deg'] / o['rcrb_deg']) for o, r in both_feas]
        w_db_bf = [20.0 * np.log10(r['worst_rcrb_deg'] / o['worst_rcrb_deg']) for o, r in both_feas]

        comps[rk] = dict(
            n_valid_metric_pairs=len(valid_metric_pairs),
            n_paired_ser=len(ser_pairs_all),
            ser_ours_paired_mean=ser_ours_paired_mean,
            ser_rival_paired_mean=ser_rival_paired_mean,
            speedup_all=paired_bootstrap_ci(spd_all, stat='geomean'),
            speedup_median_all=paired_bootstrap_ci(spd_all, stat='median'),
            rcrb_gain_db_all=paired_bootstrap_ci(rcrb_db_all, stat='mean'),
            worst_rcrb_gain_db_all=paired_bootstrap_ci(w_db_all, stat='mean'),
            n_both_feas=len(both_feas),
            speedup_both_feas=paired_bootstrap_ci(spd_bf, stat='geomean'),
            speedup_median_both_feas=paired_bootstrap_ci(spd_bf, stat='median'),
            rcrb_gain_db_both_feas=paired_bootstrap_ci(rcrb_db_bf, stat='mean'),
            worst_rcrb_gain_db_both_feas=paired_bootstrap_ci(w_db_bf, stat='mean'),
        )
    return comps


# =============================================================================
# 6. Shared Primary Verdicts Evaluator (Used for BOTH Same-Size Dev Gate R5 & Holdout!)
# =============================================================================

FEASIBLE_STEELMEN = [
    'ADMM_FH_o6_a10',
    'ADMM_FH_o10_tol',
    'ADMM_FH_rho5_conv',
    'ADMM_FH_rho10_conv',
    'SF_PGD_PosDual_3_20',
]


def evaluate_primary_verdicts(agg, comps, n_frames):
    """
    Pure R24 Performance Ledger (GATES.md §4) evaluated identically in Dev Gate (R5) and Holdout:
      - Primary Ledger = R24 Performance (equivalent sensing SNR gain > +0.50 dB, CI95_lo >= +0.25 dB,
        AND strict GATES.md §4 precision rule: 95% CI half-width <= 25% of margin above +0.50 dB threshold!)
        on >= ceil(0.90 * n_frames) mutually feasible pairs.
      - Clause P1 (Performance A-Tier Against EVERY Feasible Rival in FEASIBLE_STEELMEN):
          (a) OURS strict 1-bit feas_rate >= 0.96 (and >= max(rival feas_rate) - 0.02);
          (b) Against ALL 5 feasible steelmen (fast best-iterate ADMM_FH_o6_a10, tol-stopped best-iterate
              ADMM_FH_o10_tol, converged-final ADMM_FH_rho5_conv, converged-final ADMM_FH_rho10_conv,
              and hybrid SF_PGD_PosDual_3_20):
              n_both_feas >= min_pairs, dRCRB.point > +0.50 dB, dRCRB.ci_lo >= +0.25 dB, AND
              0.5 * (dRCRB.ci_hi - dRCRB.ci_lo) <= 0.25 * (dRCRB.point - 0.50).
      - Clause P2 (Wall-Clock Efficiency Over ALL Quality-Competitive Rivals + Paired Published Anchor Dominance):
          (a) Frozen quality-admission rule (applied uniformly to ALL 5 feasible steelmen): every rival whose
              mean paired dRCRB loss vs OURS is < 2.0 dB is admitted as quality-competitive and MUST be strictly
              slower than OURS (speedup_both_feas.ci_lo > 1.0x).
          (b) Published anchor dominance (Pub_Huang26_Faithful): on >= min_pairs finite paired frames, OURS
              dominates Pub on ALL four axes using the EXACT SAME paired frame subset for RCRB, speed, AND SER
              (feas_rate >= pub, dRCRB_all.ci_lo > 0, ser_ours_paired_mean <= ser_rival_paired_mean, speedup_all.ci_lo > 1.0x).
    """
    min_pairs = int(np.ceil(0.90 * n_frames))
    o_agg = agg['OURS_SF_FH_PDCA']
    pub_agg = agg['Pub_Huang26_Faithful']
    pub_c = comps['Pub_Huang26_Faithful']

    max_rival_feas = max([pub_agg['feas_rate']] + [agg[rk]['feas_rate'] for rk in FEASIBLE_STEELMEN])
    p1_feas = (o_agg['feas_rate'] >= 0.96) and (o_agg['feas_rate'] >= max_rival_feas - 0.02)

    p1_per_rival = {}
    for rk in FEASIBLE_STEELMEN:
        c = comps[rk]
        db = c['rcrb_gain_db_both_feas']
        hw = (0.5 * (db['ci_hi'] - db['ci_lo'])) if db is not None else None
        margin_above_thr = (db['point'] - 0.50) if db is not None else None
        ok_r = (
            c['n_both_feas'] >= min_pairs
            and db is not None
            and db['point'] > 0.50
            and db['ci_lo'] >= 0.25
            and hw <= 0.25 * margin_above_thr
        )
        p1_per_rival[rk] = dict(
            ok=bool(ok_r), n_bf=c['n_both_feas'],
            dRCRB_db=db, ci_half_width_db=hw,
            margin_above_050_db=margin_above_thr,
            hw_over_margin=(hw / margin_above_thr) if (margin_above_thr is not None and margin_above_thr > 0.0) else None,
        )
    clause_P1 = bool(p1_feas and all(v['ok'] for v in p1_per_rival.values()))

    # Frozen quality-admission rule (< 2.0 dB loss vs OURS) applied uniformly across all 5 feasible steelmen!
    p2_quality_admitted = {}
    for rk in FEASIBLE_STEELMEN:
        c = comps[rk]
        db = c['rcrb_gain_db_both_feas']
        sp = c['speedup_both_feas']
        admitted = bool(c['n_both_feas'] >= min_pairs and db is not None and db['point'] < 2.0)
        faster_ok = bool(sp is not None and sp['ci_lo'] > 1.0)
        p2_quality_admitted[rk] = dict(
            quality_admitted_lt_2dB=admitted,
            faster_ci_lo_gt_1x=faster_ok,
            spd_bf=sp,
            r_med=agg[rk]['final_primal_r_median'],
            ok=(faster_ok if admitted else True),
        )

    # Published anchor strict 4-axis dominance using EXACT SAME paired frame subset for RCRB, speed, AND SER!
    p2_pub_dom = bool(
        pub_c['n_valid_metric_pairs'] >= min_pairs
        and pub_c['n_paired_ser'] >= min_pairs
        and pub_c['n_paired_ser'] == pub_c['n_valid_metric_pairs']
        and pub_c['speedup_all'] is not None and pub_c['rcrb_gain_db_all'] is not None
        and pub_c['ser_ours_paired_mean'] is not None and pub_c['ser_rival_paired_mean'] is not None
        and o_agg['feas_rate'] >= pub_agg['feas_rate']
        and pub_c['rcrb_gain_db_all']['ci_lo'] > 0.0
        and pub_c['speedup_all']['ci_lo'] > 1.0
        and pub_c['ser_ours_paired_mean'] <= pub_c['ser_rival_paired_mean']
    )

    clause_P2 = bool(all(v['ok'] for v in p2_quality_admitted.values()) and p2_pub_dom)
    pass_primary = bool(clause_P1 and clause_P2)

    return dict(
        PASS_PRIMARY=pass_primary,
        clause_P1_perf_vs_all_feasible_rivals=clause_P1,
        clause_P2_compute_and_pub_dominance=clause_P2,
        min_required_pairs=min_pairs,
        details=dict(
            ours_feas_rate=o_agg['feas_rate'],
            pub_feas_rate=pub_agg['feas_rate'],
            pub_dominance_under_feasibility_gap=dict(
                ok=p2_pub_dom,
                pub_feasible_parity=bool(pub_agg['feas_rate'] >= 0.96),
                n_valid_pairs=pub_c['n_valid_metric_pairs'],
                n_paired_ser=pub_c['n_paired_ser'],
                pub_spd_all=pub_c['speedup_all'],
                pub_rcrb_db_all=pub_c['rcrb_gain_db_all'],
                ours_ser_paired=pub_c['ser_ours_paired_mean'],
                pub_ser_paired=pub_c['ser_rival_paired_mean'],
            ),
            p1_per_rival=p1_per_rival,
            p2_quality_admitted_lt_2dB=p2_quality_admitted,
        ),
    )


def build_primary_arms():
    return {
        'Pub_Huang26_Faithful': lambda fr: solve_frame_huang26_faithful(fr, beta0=0.25, max_outer=60, I_inner=80, apg_max=200),
        'ADMM_trF_o10_tol':     lambda fr: solve_frame_steelman_admm_fh(fr, rho0=1.05, rho_max=100.0, max_outer=10, max_first_hit=200, max_refine=60, I_apg=60, apg_tol=1e-4, mode='trF', frame_coupled=False, return_mode='best_feas'),
        'ADMM_FH_o6_a10':       lambda fr: solve_frame_steelman_admm_fh(fr, rho0=1.05, rho_max=100.0, max_outer=6, max_first_hit=200, max_refine=60, I_apg=10, apg_tol=1e-4, mode='harmonic', frame_coupled=True, return_mode='best_feas'),
        'ADMM_FH_o10_tol':      lambda fr: solve_frame_steelman_admm_fh(fr, rho0=1.05, rho_max=100.0, max_outer=10, max_first_hit=200, max_refine=60, I_apg=60, apg_tol=1e-4, mode='harmonic', frame_coupled=True, return_mode='best_feas'),
        'ADMM_FH_rho15_conv':   lambda fr: solve_frame_steelman_admm_fh(fr, rho0=1.50, rho_max=1e4, max_outer=60, max_first_hit=200, max_refine=60, I_apg=60, apg_tol=1e-4, mode='harmonic', frame_coupled=True, return_mode='converged_final'),
        'ADMM_FH_rho5_conv':    lambda fr: solve_frame_steelman_admm_fh(fr, rho0=5.0, rho_max=1e4, max_outer=60, max_first_hit=200, max_refine=60, I_apg=60, apg_tol=1e-4, mode='harmonic', frame_coupled=True, return_mode='converged_final'),
        'ADMM_FH_rho10_conv':   lambda fr: solve_frame_steelman_admm_fh(fr, rho0=10.0, rho_max=1e4, max_outer=25, max_first_hit=200, max_refine=60, I_apg=60, apg_tol=1e-4, mode='harmonic', frame_coupled=True, return_mode='converged_final'),
        'SF_PenPGD_BitFlip':    lambda fr: solve_frame_steelman_sf_pgd(fr, n_pgd=6, apg_it=30, pen_max=4.0, repair_mode='bitflip', max_repair=400),
        'SF_PGD_PosDual_3_20':  lambda fr: solve_frame_steelman_sf_pgd(fr, n_pgd=3, apg_it=20, pen_max=0.0, repair_mode='pos_dual', max_repair=200),
        'SF_PGD_PosDual_5_30':  lambda fr: solve_frame_steelman_sf_pgd(fr, n_pgd=5, apg_it=30, pen_max=0.0, repair_mode='pos_dual', max_repair=200),
        'Abl_OURS_1Step':       lambda fr: solve_frame_ours_sf_fh_pdca(fr, n_outer=1, max_first_hit=200, nu_decay=0.65),
        'Abl_OURS_FullSubg':    lambda fr: solve_frame_ours_sf_fh_pdca(fr, n_outer=3, max_first_hit=200, max_refine=60, nu_decay=0.65, positive_only=False),
        'Abl_OURS_SymOnly':     lambda fr: solve_frame_ours_sf_fh_pdca(fr, n_outer=3, max_first_hit=200, max_refine=60, nu_decay=0.65, frame_coupled=False),
        'Abl_OURS_trF':         lambda fr: solve_frame_ours_sf_fh_pdca(fr, n_outer=3, max_first_hit=200, max_refine=60, nu_decay=0.65, mode='trF', frame_coupled=False),
        'OURS_Fast_n2':         lambda fr: solve_frame_ours_sf_fh_pdca(fr, n_outer=2, max_first_hit=200, max_refine=60, nu_decay=0.62),
        'OURS_SF_FH_PDCA':      lambda fr: solve_frame_ours_sf_fh_pdca(fr, n_outer=3, max_first_hit=200, max_refine=60, nu_decay=0.65),
    }


def print_agg_table(agg):
    def fmt(v, spec, suffix=''):
        return f"{v:{spec}}{suffix}" if (v is not None and np.isfinite(v)) else "None"

    for k, a in agg.items():
        if k == 'Ref_Continuous_BoxCI':
            print(
                f"  {k:22s}: feas={a['feas_count']}/{a['n_frames']}"
                f" | t={fmt(a.get('t_mean_ms'), '6.1f', 'ms')}"
                f" | RCRB={fmt(a.get('rcrb_geomean_deg'), '.5f', 'deg')}"
                f" | max_vio={fmt(a.get('max_vio_max'), '.2e')}"
                f" | ptol={fmt(a.get('proj_tol_hit_rate_mean'), '.2f')}",
                flush=True,
            )
        else:
            pr = f" | r_med={fmt(a.get('final_primal_r_median'), '.2e')}" if a.get('final_primal_r_median') is not None else ""
            ex = f" | exits={a['bitflip_exit_counts']}" if a.get('bitflip_exit_counts') else ""
            print(
                f"  {k:22s}: feas={a['feas_count']:2d}/{a['n_frames']}"
                f" | t_mean={fmt(a.get('t_mean_ms'), '6.1f', 'ms')}"
                f" (p50={fmt(a.get('t_median_ms'), '6.1f')}, p95={fmt(a.get('t_p95_ms'), '6.1f')})"
                f" | RCRB={fmt(a.get('rcrb_geomean_deg'), '.5f', 'deg')}"
                f" | wRCRB={fmt(a.get('worst_rcrb_geomean_deg'), '.5f', 'deg')}"
                f" | SER={fmt(a.get('ser_mean'), '.2e')}"
                f" | FFTs={fmt(a.get('ffts_mean'), '5.0f')}{pr}{ex}",
                flush=True,
            )


# =============================================================================
# 7. Dev Mode (Disjoint Seeds 1000..1009 + R5 Same-Size Dev Gate!)
# =============================================================================

def run_dev_calibration(n_dev=10):
    if not (1 <= n_dev <= 100):
        raise ValueError(f"Dev n_frames={n_dev} must stay strictly within [1, 100] (seeds 1000..1099)")
    print("[DEV] Step 1: Running Pre-Race Gate...", flush=True)
    gate = run_pre_race_gate()
    print(f"[DEV] Pre-Race Gate all_ok={gate['all_ok']}", flush=True)
    for k, v in gate['checks'].items():
        print(f"  {k}: ok={v['ok']} | { {kk: vv for kk, vv in v.items() if kk not in ('ok', 'note', 'milp_note')} }", flush=True)
    if not gate['all_ok']:
        return dict(mode='dev', gate=gate, dev_gate_R5=dict(PASS_PRIMARY=False, reason='Pre-Race Gate FAILED'))

    print(f"\n[DEV] Step 2: Same-Size Dev Calibration & R5 Gate on {n_dev} disjoint frames (seeds 1000..{1000+n_dev-1})...", flush=True)
    dev_frames = [
        build_frame(Nt=32, Nr=32, Ns=64, K=6, L=5, alphas2=[0.2, 0.1, 0.5],
                    omega_psk=4, P=100.0, sigc2=1.0, sigs2=0.1, eps_c=1e-4,
                    frame_seed=1000 + i, randomize_targets=True)
        for i in range(n_dev)
    ]
    arms = build_primary_arms()
    per_arm, agg, ref_list = eval_arms_on_frames(dev_frames, arms, include_ref=True)
    print_agg_table(agg)
    comps = compute_paired_comparisons(per_arm, ours_key='OURS_SF_FH_PDCA')
    comps_fast = compute_paired_comparisons(
        per_arm, ours_key='OURS_Fast_n2',
        rivals=['Pub_Huang26_Faithful'] + FEASIBLE_STEELMEN,
    )
    dev_gate = evaluate_primary_verdicts(agg, comps, n_dev)

    print("\n[DEV] Paired comparisons vs OURS_SF_FH_PDCA:", flush=True)
    for rk, c in comps.items():
        sp = c['speedup_both_feas'] if c['n_both_feas'] > 0 else c['speedup_all']
        db = c['rcrb_gain_db_both_feas'] if c['n_both_feas'] > 0 else c['rcrb_gain_db_all']
        tag = "bf" if c['n_both_feas'] > 0 else "all"
        if sp and db:
            print(f"  vs {rk:20s} ({tag:3s} {c['n_both_feas']:2d}/{n_dev}): spd={sp['point']:5.2f}x [{sp['ci_lo']:5.2f}, {sp['ci_hi']:5.2f}] | dRCRB={db['point']:+5.2f}dB [{db['ci_lo']:+5.2f}, {db['ci_hi']:+5.2f}]", flush=True)
    print(f"\n[DEV] R5 SAME-SIZE DEV GATE: PASS_PRIMARY={dev_gate['PASS_PRIMARY']} | P1={dev_gate['clause_P1_perf_vs_all_feasible_rivals']} | P2={dev_gate['clause_P2_compute_and_pub_dominance']}", flush=True)

    return dict(mode='dev', n_frames=n_dev, seed_range=[1000, 1000 + n_dev - 1],
                gate=gate, dev_gate_R5=dev_gate, agg=agg, comps_ours=comps, comps_fast_n2=comps_fast)


# =============================================================================
# 8. Holdout Mode (Strictly Locked N=50 Disjoint Seeds 2000..2049 + Scope 3000+)
# =============================================================================

def run_holdout(n_frames=50, dev_summary_path=None, expected_script_md5=None):
    if n_frames != 50:
        raise ValueError(f"Frozen holdout strictly locks n_frames=50 (seeds 2000..2049), got {n_frames}")
    if not dev_summary_path or not os.path.isfile(dev_summary_path):
        raise RuntimeError(f"Holdout requires a passing same-MD5 dev summary via --dev-summary, missing: {dev_summary_path}")
    with open(dev_summary_path, 'r') as f:
        dev_data = json.load(f)
    dev_md5 = dev_data.get('meta', {}).get('script_md5')
    dev_mode = dev_data.get('mode')
    dev_n = dev_data.get('n_frames')
    dev_seeds = dev_data.get('seed_range')
    dev_pass = dev_data.get('dev_gate_R5', {}).get('PASS_PRIMARY') is True
    dev_gate_ok = dev_data.get('gate', {}).get('all_ok') is True
    if (dev_md5 != expected_script_md5 or dev_mode != 'dev' or dev_n != 10
            or dev_seeds != [1000, 1009] or not dev_pass or not dev_gate_ok):
        raise RuntimeError(
            f"Holdout blocked by R5 Dev Gate check: dev_md5={dev_md5} vs script_md5={expected_script_md5}, "
            f"mode={dev_mode}, n_frames={dev_n}, seed_range={dev_seeds}, "
            f"dev_gate_ok={dev_gate_ok}, dev_PASS_PRIMARY={dev_pass}"
        )
    print(f"[HOLDOUT] Verified frozen 10-frame [1000..1009] same-MD5 passing Dev Gate ({dev_summary_path}, md5={dev_md5}).", flush=True)

    print("[HOLDOUT] Step 1: Running Pre-Race Gate...", flush=True)
    gate = run_pre_race_gate()
    print(f"[HOLDOUT] Pre-Race Gate all_ok={gate['all_ok']}", flush=True)
    if not gate['all_ok']:
        return dict(mode='holdout', n_frames=n_frames, gate=gate,
                    verdicts=dict(PASS_PRIMARY=False, reason='Pre-Race Gate FAILED'))

    print(f"[HOLDOUT] Step 2: Primary Race on {n_frames} frozen holdout frames (seeds 2000..2049)...", flush=True)
    primary_frames = [
        build_frame(Nt=32, Nr=32, Ns=64, K=6, L=5, alphas2=[0.2, 0.1, 0.5],
                    omega_psk=4, P=100.0, sigc2=1.0, sigs2=0.1, eps_c=1e-4,
                    frame_seed=2000 + i, randomize_targets=True)
        for i in range(n_frames)
    ]
    arms = build_primary_arms()
    per_arm, agg, ref_list = eval_arms_on_frames(primary_frames, arms, include_ref=True)
    print_agg_table(agg)
    comps = compute_paired_comparisons(per_arm, ours_key='OURS_SF_FH_PDCA')
    comps_fast = compute_paired_comparisons(
        per_arm, ours_key='OURS_Fast_n2',
        rivals=['Pub_Huang26_Faithful'] + FEASIBLE_STEELMEN,
    )
    verdicts = evaluate_primary_verdicts(agg, comps, n_frames)

    print(f"\n[HOLDOUT] VERDICTS: PASS_PRIMARY={verdicts['PASS_PRIMARY']} | P1={verdicts['clause_P1_perf_vs_all_feasible_rivals']} | P2={verdicts['clause_P2_compute_and_pub_dominance']}", flush=True)
    result = dict(
        mode='holdout', n_frames=n_frames, seed_range=[2000, 2049],
        dev_summary_verified=dict(path=os.path.basename(dev_summary_path), script_md5=dev_md5),
        gate=gate, verdicts=verdicts,
        primary=dict(agg=agg, comps_ours=comps, comps_fast_n2=comps_fast, per_arm=per_arm, ref=ref_list),
    )
    if not verdicts['PASS_PRIMARY']:
        print("[HOLDOUT] PASS_PRIMARY == False -> skipping SCOPE_READOUTS per GATES.md §5.", flush=True)
        return result

    print("\n[HOLDOUT] Step 3: Running Frozen SCOPE_READOUTS (disjoint seeds 3000..3909)...", flush=True)
    scope = {}
    scope_cfgs = [
        ("scale_16_32_4",     16,  32,  4, 5, [0.2, 0.1, 0.5], 4, 100.0,      3000, True,  None, None, None, 0.0, 10e9, 10),
        ("scale_64_64_8",     64,  64,  8, 5, [0.2, 0.1, 0.5], 4, 100.0,      3100, True,  None, None, None, 0.0, 10e9, 10),
        ("scale_64_128_8",    64, 128,  8, 5, [0.2, 0.1, 0.5], 4, 100.0,      3200, True,  None, None, None, 0.0, 10e9, 5),
        ("equal_rcs_32_64_6", 32,  64,  6, 5, [0.3, 0.3, 0.3], 4, 100.0,      3300, True,  None, None, None, 0.0, 10e9, 10),
        ("mod_8psk_32_64_4",  32,  64,  4, 5, [0.2, 0.1, 0.5], 8, 100.0,      3400, True,  None, None, None, 0.0, 10e9, 10),
        ("snr_15db_32_64_4",  32,  64,  4, 5, [0.2, 0.1, 0.5], 4, 31.6227766, 3500, True,  None, None, None, 0.0, 10e9, 10),
        ("load_high_K8",      32,  64,  8, 5, [0.2, 0.1, 0.5], 4, 100.0,      3600, True,  None, None, None, 0.0, 10e9, 10),
        ("load_extreme_K10",  32,  64, 10, 5, [0.2, 0.1, 0.5], 4, 100.0,      3700, True,  None, None, None, 0.0, 10e9, 10),
        ("close_tgt_6deg",    32,  64,  6, 5, [0.2, 0.1, 0.5], 4, 100.0,      3800, False, [-6.0, 0.0, 6.0],
         [1.20e-6, 1.45e-6, 1.70e-6], [100.0, 140.0, 180.0], 0.0, 10e9, 10),
        # Physically consistent wideband 10% fractional BW (fc=28GHz, B=2.8GHz, df=21.875MHz, Tsym=45.7ns, T_CP=11.4ns, tau_F=8.0ns < tau < T_CP)
        ("wideband_squint10", 16, 128,  4, 5, [0.2, 0.1, 0.5], 4, 100.0,      3900, True,  None, None, None, 0.10, 28e9, 10),
    ]
    for (skey, Nt, Ns, K, L, a2, psk, P, sbase, rtgt, fth, ftau, fv, bwf, fchz, n_sc) in scope_cfgs:
        sc_frames = [
            build_frame(Nt=Nt, Nr=Nt, Ns=Ns, K=K, L=L, alphas2=a2, omega_psk=psk, P=P,
                        sigc2=1.0, sigs2=0.1, eps_c=1e-4, frame_seed=sbase + i,
                        randomize_targets=rtgt, fixed_thetas_deg=fth, fixed_taus=ftau,
                        fixed_vs=fv, bw_frac=bwf, fc_hz=fchz)
            for i in range(n_sc)
        ]
        sc_arms = {
            'ADMM_FH_o6_a10':      lambda fr: solve_frame_steelman_admm_fh(fr, rho0=1.05, rho_max=100.0, max_outer=6, max_first_hit=200, max_refine=60, I_apg=10, apg_tol=1e-4, return_mode='best_feas'),
            'ADMM_FH_rho5_conv':   lambda fr: solve_frame_steelman_admm_fh(fr, rho0=5.0, rho_max=1e4, max_outer=60, max_first_hit=200, max_refine=60, I_apg=60, apg_tol=1e-4, return_mode='converged_final'),
            'SF_PGD_PosDual_3_20': lambda fr: solve_frame_steelman_sf_pgd(fr, n_pgd=3, apg_it=20, pen_max=0.0, repair_mode='pos_dual', max_repair=200),
            'OURS_SF_FH_PDCA':     lambda fr: solve_frame_ours_sf_fh_pdca(fr, n_outer=3, max_first_hit=200, max_refine=60, nu_decay=0.65),
        }
        if bwf > 0.0:
            sc_arms['OURS_WB_ExactGrad'] = lambda fr: solve_frame_ours_sf_fh_pdca(fr, n_outer=3, max_first_hit=200, max_refine=60, nu_decay=0.65, use_wb_grad=True)
        if skey in ("scale_16_32_4", "scale_64_64_8", "mod_8psk_32_64_4"):
            sc_arms['Pub_Huang26_Faithful'] = lambda fr: solve_frame_huang26_faithful(fr, beta0=0.25, max_outer=60, I_inner=80, apg_max=200)
        sc_per, sc_agg, _ = eval_arms_on_frames(sc_frames, sc_arms, include_ref=False)
        sc_comps = compute_paired_comparisons(sc_per, ours_key='OURS_SF_FH_PDCA')
        scope[skey] = dict(agg=sc_agg, comps_ours=sc_comps)
        oa = sc_agg['OURS_SF_FH_PDCA']
        aa = sc_agg['ADMM_FH_o6_a10']
        sa = sc_agg['SF_PGD_PosDual_3_20']
        print(f"  [{skey:18s}] OURS: {oa['feas_count']:2d}/{n_sc} t={oa['t_mean_ms']:6.1f}ms RCRB={oa['rcrb_geomean_deg']} | ADMM6: {aa['feas_count']:2d}/{n_sc} t={aa['t_mean_ms']:6.1f}ms RCRB={aa['rcrb_geomean_deg']} | SFPGD: {sa['feas_count']:2d}/{n_sc} t={sa['t_mean_ms']:6.1f}ms RCRB={sa['rcrb_geomean_deg']}", flush=True)

    result['scope_readouts'] = scope
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['gate', 'dev', 'holdout'], default='dev')
    parser.add_argument('--n-frames', type=int, default=None)
    parser.add_argument('--dev-summary', type=str, default='dev_summary_g10.json')
    parser.add_argument('--out', type=str, default='out.json')
    args = parser.parse_args()

    with open(__file__, 'rb') as f:
        script_md5 = hashlib.md5(f.read()).hexdigest()

    cpu_affinity = sorted(list(os.sched_getaffinity(0))) if hasattr(os, 'sched_getaffinity') else None
    meta = dict(
        script=os.path.basename(__file__),
        script_md5=script_md5,
        python=sys.version.split()[0],
        numpy=np.__version__,
        platform=platform.platform(),
        cpu_affinity=cpu_affinity,
        omp=os.environ.get('OMP_NUM_THREADS'),
        openblas=os.environ.get('OPENBLAS_NUM_THREADS'),
        mkl=os.environ.get('MKL_NUM_THREADS'),
        numexpr=os.environ.get('NUMEXPR_NUM_THREADS'),
    )

    if args.mode == 'gate':
        out = dict(meta=meta, gate=run_pre_race_gate())
    elif args.mode == 'dev':
        n_dev = 10 if args.n_frames is None else args.n_frames
        out = dict(meta=meta, **run_dev_calibration(n_dev=n_dev))
    else:
        n_ho = 50 if args.n_frames is None else args.n_frames
        out = dict(meta=meta, **run_holdout(n_frames=n_ho, dev_summary_path=args.dev_summary, expected_script_md5=script_md5))

    nf_counter = [0]
    out_clean = sanitize_json(out, nf_counter)
    out_clean['meta']['nonfinite_sanitized_count'] = nf_counter[0]
    with open(args.out, 'w') as f:
        json.dump(out_clean, f, indent=2, allow_nan=False)
    print(f"\nSaved output to {args.out} (script_md5={script_md5}, cpu_affinity={cpu_affinity}, nonfinite_sanitized={nf_counter[0]})", flush=True)


if __name__ == '__main__':
    main()
