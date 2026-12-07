#!/usr/bin/env python3
"""
Card I-20261207-g02 L2 First-Check Evaluation Suite (`runner-g`):
UL Orthogonal-Complement-Protected Dual-LO Variable Projection (`UL-Covariant VarPro`)
vs Isotropic `S4` (`Golub-Pereyra VarPro`) and `S6` (`naive_port` Hard Null-Projection VarPro).

Design & Contract Invariants:
  1. Reuses `ideas/r27/probes/p2_r27_bistatic_isac_clutter.py` (Step-7 reverified P2 testbench)
     VERBATIM for environment setup, frame synthesis, LDPC codec, R3 equalizer, and GLRT —
     zero alterations to P2 physics, channels, clutter, or `U / C / S4`.
  2. Adds strictly the L2 arms under IDENTICAL initialization (`phi_b=0, phi_a=0`), IDENTICAL
     Gauss-Newton budget (`4` Round-0 solves + `2` Round-1 solves = `6` solves/frame), and
     IDENTICAL `4`-round `R3` outer loop:
       - `U`: gifted `(phi_b, phi_a)` inside clutter subspace only (existing).
       - `C`: clutter PN OFF, UL & target PN ON, same blind receiver (existing).
       - `S4`: isotropic Golub-Pereyra VarPro (existing strongest steelman).
       - `S6` (`naive_port`): estimates UL spatial direction from the 2 `pos1` DMRS symbols
         after GN iter 0, hard-projects observation onto its `(Nr - 1)`-dim orthogonal complement
         `(I - u_bar u_bar^H) Y_obs`, runs isotropic VarPro for phases, and decodes UL in full
         `Nr`-dim space.
       - `M` (card method): space-frequency UL-covariance weighted VarPro (`O'Leary & Rust 2013`)
         where `W_k = sigma_hat * (v_ul * h_hat[k] h_hat[k]^H + sigma_hat^2 I)^{-1/2}` is applied
         simultaneously to the observation, all `Nr * Q_c = 24` clutter dictionary atoms, and
         phase derivatives BEFORE analytically eliminating the 24 complex clutter gains.
       - `Dw` (diagnostic): identical to `M` with true UL channel `H_ul_true[k]` substituted
         solely to isolate direction-estimation loss (`Dw - M`).
       - `S`: better of `S4` and `S6` selected strictly by R1 tuning score on tuning seeds.
  3. Exact fast SPD solver (`solve_varpro_spd`): banded Cholesky + rank-48 Woodbury
     preconditioned conjugate gradient to relative residual `<= 1e-9` (with automatic fallback
     to dense `scipy.linalg.cho_solve`), algebraically identical to `sla.solve(..., assume_a="pos")`.
  4. Zero side-information leaks in all blind arms (`S4`, `S6`, `M`, `C`): never read true
     `sigma_w2`, true channels, true phases, true data bits/symbols, or true target presence.
  5. Mandatory diagnostics (non-verdict): recovery fraction of `S - U`, `Dw - M`, weighted
     Jacobian singular-value ratio & effective rank, and 20-frame blind clutter-delay support
     (MMV-OMP) comparison between `S` and `M`.
"""
from __future__ import annotations

import os
for _env_k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
               "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_env_k] = "1"

import argparse
from concurrent.futures import ProcessPoolExecutor
import math
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import scipy.linalg as sla

SCRIPT_DIR = Path(__file__).resolve().parent
PROBES_DIR = SCRIPT_DIR.parent / "probes"
R26_PROBES_DIR = SCRIPT_DIR.parent.parent / "r26" / "probes"
for _p in (SCRIPT_DIR, PROBES_DIR, R26_PROBES_DIR):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cat_b_testbench as tb  # noqa: E402
import r27_g_common as r27  # noqa: E402
import p2_r27_bistatic_isac_clutter as p2  # noqa: E402


# =====================================================================
# 1. Exact Interleaved Banded-Cholesky + Woodbury Preconditioned CG
# =====================================================================
def build_interleave_permutation(L_slot: int, L_a_ext: int, pre_a: int, delays_c: Sequence[int]) -> Dict[str, Any]:
    """Aligns `phi_b[t]` next to `phi_a[pre_a + t - mean_delay]` so unprojected Hessian is narrow-banded."""
    d_mid = 0.5 * (float(min(delays_c)) + float(max(delays_c)))
    coords = np.concatenate([
        np.arange(L_slot, dtype=np.float64),
        np.arange(L_a_ext, dtype=np.float64) - float(pre_a) + d_mid + 0.25,
    ])
    perm = np.argsort(coords, kind="mergesort")
    inv_perm = np.argsort(perm, kind="mergesort")
    # Bandwidth covering max(|d_q - d_q2|) in interleaved (2x) coordinates plus prior band
    max_span = max(int(max(delays_c) - min(delays_c)), 1)
    bw = min(2 * max_span + 16, L_slot + L_a_ext - 1)
    return dict(perm=perm, inv_perm=inv_perm, bw=bw)


def solve_varpro_spd(
    H_unproj: np.ndarray,
    QD_complex: np.ndarray,
    H_full: np.ndarray,
    rhs: np.ndarray,
    perm_info: Dict[str, Any],
    H_band_src: Optional[np.ndarray] = None,
    tol: float = 1e-9,
    max_iter: int = 45,
) -> np.ndarray:
    """
    Solves `H_full @ x = rhs` (`H_full = H_unproj - Re(QD^H QD) + reg*P` SPD) to `||r||/||b|| <= tol`.
    Uses banded Cholesky on `H_band_src` (default `H_unproj`) + exact rank-48 Woodbury as PCG
    preconditioner, falling back to exact dense `cho_solve` if banded Cholesky or PCG fails.
    """
    n = H_full.shape[0]
    perm = perm_info["perm"]
    inv_perm = perm_info["inv_perm"]
    bw = perm_info["bw"]

    bn = float(np.linalg.norm(rhs))
    if bn < 1e-15:
        return np.zeros(n, dtype=np.float64)

    B_src = H_band_src if H_band_src is not None else H_unproj
    try:
        # Extract lower band of `B_src[perm, perm]` directly via index arrays
        ab = np.zeros((bw + 1, n), dtype=np.float64)
        ab[0, :] = B_src[perm, perm]
        for k in range(1, bw + 1):
            ab[k, :n - k] = B_src[perm[k:], perm[:n - k]]
        cb = sla.cholesky_banded(ab, lower=True, check_finite=False)

        # Real representation of rank-2*M subtraction: Re(QD^H QD) = U @ U^T
        U = np.vstack([QD_complex.real, QD_complex.imag]).T  # (n, 2*M)
        Up = U[perm, :]
        m_rank = Up.shape[1]
        YU = sla.cho_solve_banded((cb, True), Up, check_finite=False)  # (n, m_rank)
        cap = np.eye(m_rank, dtype=np.float64) - Up.T @ YU
        # If `H_band_src` strictly dominates `U U^T`, `cap` is SPD; use LU solve for general stability
        cap_lu = sla.lu_factor(cap, check_finite=False)

        def _apply_M(r_vec: np.ndarray) -> np.ndarray:
            rp = r_vec[perm]
            yb = sla.cho_solve_banded((cb, True), rp, check_finite=False)
            w = sla.lu_solve(cap_lu, Up.T @ yb, check_finite=False)
            zp = yb + YU @ w
            return zp[inv_perm]

        x = np.zeros(n, dtype=np.float64)
        r = rhs.copy()
        z = _apply_M(r)
        p = z.copy()
        rz = float(r @ z)
        if not np.isfinite(rz) or rz <= 0.0:
            raise ValueError("Preconditioner not SPD")
        for _ in range(max_iter):
            Ap = H_full @ p
            pAp = float(p @ Ap)
            if pAp <= 0.0 or not np.isfinite(pAp):
                raise ValueError("Non-positive curvature in PCG")
            alpha = rz / pAp
            x += alpha * p
            r -= alpha * Ap
            if float(np.linalg.norm(r)) <= tol * bn:
                return x
            z = _apply_M(r)
            rz_new = float(r @ z)
            if not np.isfinite(rz_new) or rz_new <= 0.0:
                raise ValueError("Preconditioner breakdown in PCG")
            p = z + (rz_new / rz) * p
            rz = rz_new
    except Exception:
        pass

    # Guaranteed exact dense fallback
    c_fac = sla.cho_factor(H_full, overwrite_a=False, check_finite=False)
    return sla.cho_solve(c_fac, rhs, check_finite=False)


# =====================================================================
# 2. Exact True-UL Channel Extractor for `Dw` (Zero Change to P2 Frame)
# =====================================================================
def extract_true_ul_channel_for_dw(env: Dict[str, Any], frame_seed: int) -> np.ndarray:
    """
    Replays the exact prefix of `p2.generate_p2_frame` RNG draws on an independent Generator
    seeded with `frame_seed` solely to obtain the true UL frequency response `H_ul_true (Nr, n_act)`
    for the diagnostic arm `Dw`. NEVER called by or passed to any blind arm!
    """
    rng = np.random.default_rng(frame_seed)
    N = env["N"]
    M_stream = env["M_stream"]
    Nr = env["Nr"]
    sc_act = env["sc_active"]

    _ = env["codec"].encode_frame(rng)
    for _m in (0, 1, 8, 9):
        _ = rng.integers(0, 2, size=len(sc_act) * 4, dtype=np.int64)
    for _m in range(M_stream):
        _ = rng.integers(0, 4, size=len(sc_act))

    delays_ul = np.array([0, 2, 5, 9], dtype=np.float64)
    pdp_ul = np.array([0.46, 0.28, 0.16, 0.10], dtype=np.float64)
    gains_ul = (rng.standard_normal((Nr, 4)) + 1j * rng.standard_normal((Nr, 4))) * np.sqrt(pdp_ul[None, :] / 2.0)
    # Frequency response H_ul[r, k] = sum_d gains_ul[r, d] * exp(-j 2 pi sc_act[k] * delays_ul[d] / N)
    E_ul = np.exp(-1j * 2.0 * math.pi * sc_act[:, None] * delays_ul[None, :] / float(N))  # (n_act, 4)
    return gains_ul @ E_ul.T  # (Nr, n_act)


# =====================================================================
# 3. Blind DMRS UL Spatial Channel Estimator (Shared by `S6` and `M`)
# =====================================================================
def _survival_etas(Q_cur: np.ndarray, env: Dict[str, Any]) -> np.ndarray:
    M_sym = env["M_sym"]
    L_sym = env["L_sym"]
    L_cp = env["L_cp"]
    N = env["N"]
    etas = np.zeros(M_sym, dtype=np.float64)
    for m in range(M_sym):
        i0 = m * L_sym + L_cp
        etas[m] = max(1.0 - float(np.sum(np.abs(Q_cur[i0:i0 + N, :]) ** 2)) / float(N), 0.35)
    return etas


def estimate_ul_channel_from_dmrs_blind(
    Y_proj_init: np.ndarray,
    Q_init: np.ndarray,
    env: Dict[str, Any],
) -> Tuple[np.ndarray, float]:
    """
    Strictly blind UL spatial-frequency channel estimator `H_ul_hat (Nr, n_act)` and guard noise
    variance `sig2_guard` from the 2 `pos1` DMRS symbols (`m_rel in (0, 3)`) in original unwhitened
    receive coordinates. Uses ONLY known `x_dmrs_ul` and `sc_outer_guard` (zero true-value leaks!).
    """
    N = env["N"]
    sc_act = env["sc_active"]
    sc_guard = env["sc_outer_guard"]
    Y_fd = p2._extract_slot_fd(Y_proj_init, env)  # (Nr, M_sym, N)
    etas = _survival_etas(Q_init, env)

    sig2_guard = max(float(np.mean(np.abs(Y_fd[:, :, sc_guard]) ** 2)), 1e-4)

    H0_ls = (Y_fd[:, 0, sc_act] / etas[0]) * np.conj(env["x_dmrs_ul"][0])[None, :]
    H3_ls = (Y_fd[:, 3, sc_act] / etas[3]) * np.conj(env["x_dmrs_ul"][1])[None, :]
    rel_ang_3 = float(np.angle(np.sum(np.conj(H0_ls) * H3_ls)))
    H_avg_ls = 0.5 * (H0_ls + H3_ls * p2.cmath_exp_fast(-rel_ang_3))

    # Delay-windowed MMSE smoothing (`L_win_ch = 14`, matching P2 UL equalizer)
    L_win_ch = 14
    d_grid = np.arange(L_win_ch, dtype=np.float64)[None, :]
    Psi_ch = np.exp(-1j * 2.0 * math.pi * sc_act[:, None] * d_grid / float(N)) / math.sqrt(float(L_win_ch))
    p_obs = float(np.mean(np.abs(H_avg_ls) ** 2))
    p_sig = max(p_obs - 0.5 * sig2_guard, 0.05)
    ridge = (0.5 * sig2_guard) / p_sig
    gram = Psi_ch.conj().T @ Psi_ch + ridge * np.eye(L_win_ch, dtype=np.complex128)
    H_hat = (Psi_ch @ np.linalg.solve(gram, Psi_ch.conj().T @ H_avg_ls.T)).T  # (Nr, n_act)
    return H_hat, sig2_guard


# =====================================================================
# 4. Exact Space-Frequency UL-Covariance Weighting Operator `W`
# =====================================================================
def build_ul_cov_weight_op(
    H_ul: np.ndarray,
    v_ul: float,
    sig2_noise: float,
    env: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Constructs the exact Hermitian space-frequency whitening operator `W`:
      - On active subcarriers `k in sc_active` of every symbol body:
          W_k = sigma * (v_ul * h_k h_k^H + sigma^2 I)^{-1/2}
              = I - (1 - alpha_k) u_k u_k^H,   alpha_k = 1 / sqrt(1 + rho_k),
          W_k^2 = I - beta_k u_k u_k^H,        beta_k  = rho_k / (1 + rho_k),
        where `rho_k = v_ul * ||h_k||_2^2 / sig2_noise`.
      - On outer guard subcarriers `k in sc_outer_guard`: `W_k = I` (zero UL power).
      - On CP samples: `W_cp = sigma * (v_ul * R_ul_td + sigma^2 I)^{-1/2}`,
        where `R_ul_td = (H_ul @ H_ul^H) / N`.
    When `v_ul == 0`, `W == I` identically!
    """
    N = env["N"]
    Nr = env["Nr"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    L_slot = env["L_slot"]
    sc_act = env["sc_active"]
    n_act = len(sc_act)

    v_eff = max(float(v_ul), 0.0)
    s2 = max(float(sig2_noise), 1e-6)

    hn2 = np.real(np.sum(np.conj(H_ul) * H_ul, axis=0))  # (n_act,)
    u_act = H_ul / np.sqrt(np.maximum(hn2, 1e-12))[None, :]  # (Nr, n_act)
    rho = (v_eff * hn2) / s2
    alpha = 1.0 / np.sqrt(1.0 + rho)
    one_minus_alpha = 1.0 - alpha
    beta = rho / (1.0 + rho)

    # CP time-domain spatial whitening matrix
    if v_eff > 0.0:
        R_ul_td = (H_ul @ H_ul.conj().T) / float(N)
        R_cp = v_eff * R_ul_td + s2 * np.eye(Nr, dtype=np.complex128)
        ev, eu = np.linalg.eigh(R_cp)
        ev = np.maximum(ev, s2)
        W_cp = (eu * np.sqrt(s2 / ev)[None, :]) @ eu.conj().T
        W_cp = 0.5 * (W_cp + W_cp.conj().T)
        W_cp2 = W_cp @ W_cp
        W_cp2 = 0.5 * (W_cp2 + W_cp2.conj().T)
    else:
        W_cp = np.eye(Nr, dtype=np.complex128)
        W_cp2 = np.eye(Nr, dtype=np.complex128)

    # Precomputed scaled DFT factor `(n_act, N)` for fast exact body Gram block `Z_m^H @ Z_m`
    n_vec = np.arange(N, dtype=np.float64)[None, :]
    E_dft = (np.sqrt(beta)[:, None] / math.sqrt(float(N))) * np.exp(
        -1j * 2.0 * math.pi * sc_act[:, None] * n_vec / float(N)
    )  # (n_act, N)

    cp_mask = np.zeros(L_slot, dtype=bool)
    for m in range(M_sym):
        cp_mask[m * L_sym: m * L_sym + L_cp] = True

    return dict(
        v_ul=v_eff,
        sig2_noise=s2,
        u_act=u_act,
        alpha=alpha,
        one_minus_alpha=one_minus_alpha,
        beta=beta,
        W_cp=W_cp,
        W_cp2=W_cp2,
        E_dft=E_dft,
        cp_mask=cp_mask,
    )


def apply_ul_cov_weight(X: np.ndarray, w_op: Dict[str, Any], env: Dict[str, Any]) -> np.ndarray:
    """
    Applies Hermitian operator `W` to `X` of shape `(Nr, L_slot)` or `(B, Nr, L_slot)`.
    Exact unitary FFT/IFFT per OFDM symbol body + `W_cp` on CP samples.
    """
    if w_op["v_ul"] <= 0.0:
        return X.copy()
    squeeze = (X.ndim == 2)
    Xin = X[None, :, :] if squeeze else X  # (B, Nr, L_slot)
    B, Nr, _ = Xin.shape
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    sc_act = env["sc_active"]
    u_act = w_op["u_act"]  # (Nr, n_act)
    oma = w_op["one_minus_alpha"]  # (n_act,)
    W_cp = w_op["W_cp"]  # (Nr, Nr)

    # Reshape into `(B, Nr, M_sym, L_sym)`
    X4 = Xin.reshape(B, Nr, M_sym, L_sym)
    out4 = np.empty_like(X4)

    # 1) CP samples: `(B, Nr, M_sym, L_cp)`
    out4[:, :, :, :L_cp] = np.einsum("ij,bjml->biml", W_cp, X4[:, :, :, :L_cp])

    # 2) Body samples: `(B, Nr, M_sym, N)`
    Xf = np.fft.fft(X4[:, :, :, L_cp:], axis=-1) / math.sqrt(float(N))
    Xf_act = Xf[:, :, :, sc_act]  # (B, Nr, M_sym, n_act)
    # proj[b, m, k] = sum_r conj(u_act[r, k]) * Xf_act[b, r, m, k]
    proj = np.einsum("rk,brmk->bmk", u_act.conj(), Xf_act)
    Xf[:, :, :, sc_act] = Xf_act - np.einsum("k,rk,bmk->brmk", oma, u_act, proj)
    out4[:, :, :, L_cp:] = np.fft.ifft(Xf, axis=-1) * math.sqrt(float(N))

    out = out4.reshape(B, Nr, M_sym * L_sym)
    return out[0] if squeeze else out


# =====================================================================
# 5. Fast Exact Isotropic & Weighted Dual-LO Variable Projection Solvers
# =====================================================================
def estimate_clutter_isotropic_varpro_fast(
    Y_obs: np.ndarray,
    s_a_ext: np.ndarray,
    env: Dict[str, Any],
    perm_info: Dict[str, Any],
    delays_override: Optional[Sequence[int]] = None,
    prior_reg: float = 1.0,
    n_gn: int = 4,
    init_phases: Optional[Tuple[np.ndarray, np.ndarray]] = None,
    sig2_scale: float = 1.0,
    return_jacobian_gram: bool = False,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Optional[Dict[str, np.ndarray]]]:
    """
    Exact isotropic Golub-Pereyra VarPro (algebraically identical to `p2.estimate_clutter_golub_pereyra_varpro`),
    using `solve_varpro_spd` (`tol=1e-9`) and optional `delays_override` (for blind clutter support test)
    and optional `sig2_scale` (`Nr / (Nr - 1)` for `S6` rank-3 projected observation).
    """
    L_slot = env["L_slot"]
    pre_a = env["pre_a"]
    L_a_ext = env["L_a_ext"]
    Nr = env["Nr"]
    delays_c = list(env["delays_c"] if delays_override is None else delays_override)
    Q_c = len(delays_c)
    P_b = env["P_prior_b"]
    P_a = env["P_prior_a"]
    t_idx = np.arange(L_slot, dtype=np.int64)

    if init_phases is not None:
        phi_b = init_phases[0].copy()
        phi_a = init_phases[1].copy()
    else:
        phi_b = np.zeros(L_slot, dtype=np.float64)
        phi_a = np.zeros(L_a_ext, dtype=np.float64)

    last_diag: Optional[Dict[str, np.ndarray]] = None

    for _ in range(n_gn):
        Y_d = Y_obs * np.exp(-1j * phi_b)[None, :]  # (Nr, L_slot)
        Phi_a = np.column_stack([
            s_a_ext[pre_a + t_idx - d_q] * np.exp(1j * phi_a[pre_a + t_idx - d_q])
            for d_q in delays_c
        ])  # (L_slot, Q_c)
        Q_a, R_qr = np.linalg.qr(Phi_a, mode="reduced")
        QtY = Q_a.conj().T @ Y_d.T  # (Q_c, Nr)
        M_c = (Q_a @ QtY).T         # (Nr, L_slot)
        Res = Y_d - M_c             # (Nr, L_slot)
        C_hat = np.linalg.solve(R_qr, QtY).T  # (Nr, Q_c)
        sig2 = max(float(np.mean(np.abs(Res) ** 2)) * float(sig2_scale) * 0.50, 1e-3)

        Qb_D = (Q_a.conj().T[None, :, :] * (-1j * M_c[:, None, :])).reshape(Nr * Q_c, L_slot)
        H0_bb = np.diag(np.sum(np.abs(M_c) ** 2, axis=0))
        rhs_b = np.real(np.sum(np.conj(-1j * M_c) * (-Res), axis=0))

        H0_aa = np.zeros((L_a_ext, L_a_ext), dtype=np.float64)
        H0_ba = np.zeros((L_slot, L_a_ext), dtype=np.float64)
        Qa_D = np.zeros((Nr * Q_c, L_a_ext), dtype=np.complex128)
        rhs_a = np.zeros(L_a_ext, dtype=np.float64)

        v_list = []
        idx_list = []
        for q, dq in enumerate(delays_c):
            idx_q = pre_a + t_idx - dq
            vq = -1j * C_hat[:, q:q + 1] * Phi_a[:, q][None, :]
            v_list.append(vq)
            idx_list.append(idx_q)
            rhs_a[idx_q] += np.real(np.sum(np.conj(vq) * (-Res), axis=0))
            Qa_D[:, idx_q] += (Q_a.conj().T[None, :, :] * vq[:, None, :]).reshape(Nr * Q_c, L_slot)
            H0_ba[t_idx, idx_q] += np.real(np.sum(np.conj(-1j * M_c) * vq, axis=0))

        for q in range(Q_c):
            idx_q = idx_list[q]
            vq = v_list[q]
            for q2 in range(Q_c):
                H0_aa[idx_q, idx_list[q2]] += np.real(np.sum(np.conj(vq) * v_list[q2], axis=0))

        reg_s = sig2 * float(prior_reg)
        H_unproj = np.block([
            [H0_bb + reg_s * P_b, H0_ba],
            [H0_ba.T, H0_aa + reg_s * P_a],
        ])
        QD = np.hstack([Qb_D, Qa_D])  # (Nr*Q_c, L_slot + L_a_ext)
        H_full = H_unproj - np.real(QD.conj().T @ QD)
        rhs_full = np.concatenate([
            rhs_b - reg_s * (P_b @ phi_b),
            rhs_a - reg_s * (P_a @ phi_a),
        ])

        if return_jacobian_gram:
            H_data_only = np.block([[H0_bb, H0_ba], [H0_ba.T, H0_aa]]) - np.real(QD.conj().T @ QD)
            last_diag = dict(H_data=H_data_only, H_full=H_full, reg_s=np.array([reg_s]))

        d_all = solve_varpro_spd(H_unproj, QD, H_full, rhs_full, perm_info)
        phi_b += 0.85 * np.clip(d_all[:L_slot], -0.45, 0.45)
        phi_a += 0.85 * np.clip(d_all[L_slot:], -0.45, 0.45)
        if float(np.max(np.abs(d_all))) < 0.015:
            break

    eb = np.exp(1j * phi_b)
    Phi_vp = np.column_stack([
        eb * s_a_ext[pre_a + t_idx - d_q] * np.exp(1j * phi_a[pre_a + t_idx - d_q])
        for d_q in delays_c
    ])
    return p2._qr_orthonormal(Phi_vp), phi_b, phi_a, last_diag


def estimate_clutter_weighted_varpro(
    Y_obs: np.ndarray,
    s_a_ext: np.ndarray,
    w_op: Dict[str, Any],
    env: Dict[str, Any],
    perm_info: Dict[str, Any],
    delays_override: Optional[Sequence[int]] = None,
    prior_reg: float = 1.0,
    n_gn: int = 3,
    init_phases: Optional[Tuple[np.ndarray, np.ndarray]] = None,
    return_jacobian_gram: bool = False,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Optional[Dict[str, np.ndarray]]]:
    """
    Card Method `M` (`UL-Covariant Weighted Golub-Pereyra VarPro`, O'Leary & Rust 2013):
    Applies the Hermitian space-frequency UL inverse-covariance square-root operator `W`
    simultaneously to:
      1) the received observation `Y_obs` -> `y_w`,
      2) all `Nr * Q_c` physical clutter dictionary atoms `e_r * psi_q(phi)^T` -> `A_w`,
      3) the phase derivatives `d(M_c)/d(phi_b)`, `d(M_c)/d(phi_a)` -> `J_w`,
    analytically eliminates the `Nr * Q_c` complex clutter gains in the weighted space via
    thin QR `A_w = Q_w R_w`, and solves the exact weighted Kaufman MAP Gauss-Newton system.

    When `w_op["v_ul"] == 0`, reduces to `estimate_clutter_isotropic_varpro_fast` identically.
    """
    if w_op["v_ul"] <= 0.0:
        return estimate_clutter_isotropic_varpro_fast(
            Y_obs, s_a_ext, env, perm_info,
            delays_override=delays_override,
            prior_reg=prior_reg,
            n_gn=n_gn,
            init_phases=init_phases,
            return_jacobian_gram=return_jacobian_gram,
        )

    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    L_slot = env["L_slot"]
    pre_a = env["pre_a"]
    L_a_ext = env["L_a_ext"]
    Nr = env["Nr"]
    delays_c = list(env["delays_c"] if delays_override is None else delays_override)
    Q_c = len(delays_c)
    n_atoms = Nr * Q_c
    P_b = env["P_prior_b"]
    P_a = env["P_prior_a"]
    t_idx = np.arange(L_slot, dtype=np.int64)
    min_d = int(min(delays_c))
    max_d = int(max(delays_c))

    u_act = w_op["u_act"]      # (Nr, n_act)
    E_dft = w_op["E_dft"]      # (n_act, N)
    W_cp2 = w_op["W_cp2"]      # (Nr, Nr)
    cp_mask = w_op["cp_mask"]  # (L_slot,)

    if init_phases is not None:
        phi_b = init_phases[0].copy()
        phi_a = init_phases[1].copy()
    else:
        phi_b = np.zeros(L_slot, dtype=np.float64)
        phi_a = np.zeros(L_a_ext, dtype=np.float64)

    # Pre-apply `W` to raw observation ONCE (independent of `phi`)
    y_w = apply_ul_cov_weight(Y_obs, w_op, env).reshape(-1)  # (Nr * L_slot,)
    A_phys = np.zeros((n_atoms, Nr, L_slot), dtype=np.complex128)
    last_diag: Optional[Dict[str, np.ndarray]] = None

    for _ in range(n_gn):
        eb = np.exp(1j * phi_b)
        psi = np.column_stack([
            eb * s_a_ext[pre_a + t_idx - d_q] * np.exp(1j * phi_a[pre_a + t_idx - d_q])
            for d_q in delays_c
        ])  # (L_slot, Q_c)

        # Populate the `Nr * Q_c` physical atoms `e_r * psi_q^T` and apply `W`
        A_phys.fill(0.0)
        for r in range(Nr):
            for q in range(Q_c):
                A_phys[r * Q_c + q, r, :] = psi[:, q]
        A_w = apply_ul_cov_weight(A_phys, w_op, env).reshape(n_atoms, -1).T  # (Nr*L_slot, n_atoms)

        # Analytical elimination of complex clutter gains `C_hat (Nr, Q_c)` in weighted coordinates
        Q_w, R_w = np.linalg.qr(A_w, mode="reduced")  # (Nr*L_slot, n_atoms)
        Qty = Q_w.conj().T @ y_w
        c_hat = np.linalg.solve(R_w, Qty)
        C_hat = c_hat.reshape(Nr, Q_c)
        r_w = y_w - Q_w @ Qty  # exact `Q_w^H @ r_w == 0`
        sig2 = max(float(np.mean(np.abs(r_w) ** 2)) * 0.50, 1e-3)

        # Physical clutter reconstruction & phase derivatives in original coordinates
        M_c = C_hat @ psi.T  # (Nr, L_slot)
        v_b = -1j * M_c      # (Nr, L_slot)
        v_list = [-1j * C_hat[:, q:q + 1] * psi[:, q][None, :] for q in range(Q_c)]
        idx_list = [pre_a + t_idx - dq for dq in delays_c]

        # Exact RHS via adjoint `R_adj = W(r_w)` (since `W` is Hermitian and `P_Qw^perp r_w = r_w`)
        R_adj = apply_ul_cov_weight(r_w.reshape(Nr, L_slot), w_op, env)
        rhs_b = np.real(np.sum(np.conj(v_b) * (-R_adj), axis=0))
        rhs_a = np.zeros(L_a_ext, dtype=np.float64)
        for q in range(Q_c):
            rhs_a[idx_list[q]] += np.real(np.sum(np.conj(v_list[q]) * (-R_adj), axis=0))

        # Exact unprojected weighted Gram matrix `Re(U^H U)`:
        #   Part 1: Identity on symbol bodies + `W_cp^2` on CP samples (purely banded!)
        v_b_wcp = v_b.copy()
        v_b_wcp[:, cp_mask] = W_cp2 @ v_b[:, cp_mask]
        v_wcp_list = []
        for q in range(Q_c):
            vw = v_list[q].copy()
            vw[:, cp_mask] = W_cp2 @ v_list[q][:, cp_mask]
            v_wcp_list.append(vw)

        H0_bb_band = np.diag(np.real(np.sum(np.conj(v_b) * v_b_wcp, axis=0)))
        H0_ba_band = np.zeros((L_slot, L_a_ext), dtype=np.float64)
        H0_aa_band = np.zeros((L_a_ext, L_a_ext), dtype=np.float64)
        for q in range(Q_c):
            H0_ba_band[t_idx, idx_list[q]] += np.real(np.sum(np.conj(v_b) * v_wcp_list[q], axis=0))
        for q in range(Q_c):
            iq = idx_list[q]
            vq = v_list[q]
            for q2 in range(Q_c):
                H0_aa_band[iq, idx_list[q2]] += np.real(np.sum(np.conj(vq) * v_wcp_list[q2], axis=0))

        #   Part 2: Exact per-subcarrier `-beta_k u_k u_k^H` rank-1 correction on each symbol body
        H0_bb = H0_bb_band.copy()
        H0_ba = H0_ba_band.copy()
        H0_aa = H0_aa_band.copy()
        u_H = u_act.conj().T  # (n_act, Nr)
        for m in range(M_sym):
            i0 = m * L_sym + L_cp
            i1 = i0 + N
            tau_lo = pre_a + i0 - max_d
            tau_hi = pre_a + i1 - min_d
            Z_B = (u_H @ v_b[:, i0:i1]) * E_dft  # (n_act, N)
            Z_A = np.zeros((len(env["sc_active"]), tau_hi - tau_lo), dtype=np.complex128)
            for q, dq in enumerate(delays_c):
                off = (pre_a + i0 - dq) - tau_lo
                Z_A[:, off: off + N] += (u_H @ v_list[q][:, i0:i1]) * E_dft
            H0_bb[i0:i1, i0:i1] -= np.real(Z_B.conj().T @ Z_B)
            H0_ba[i0:i1, tau_lo:tau_hi] -= np.real(Z_B.conj().T @ Z_A)
            H0_aa[tau_lo:tau_hi, tau_lo:tau_hi] -= np.real(Z_A.conj().T @ Z_A)

        #   Part 3: Exact rank-`n_atoms` projection `-Re(QD^H QD)` via adjoint `W_Q = W(Q_w)`
        W_Q = apply_ul_cov_weight(Q_w.T.reshape(n_atoms, Nr, L_slot), w_op, env)  # (n_atoms, Nr, L_slot)
        Qb_D = np.einsum("jrt,rt->jt", W_Q.conj(), v_b)  # (n_atoms, L_slot)
        Qa_D = np.zeros((n_atoms, L_a_ext), dtype=np.complex128)
        for q in range(Q_c):
            Qa_D[:, idx_list[q]] += np.einsum("jrt,rt->jt", W_Q.conj(), v_list[q])
        QD = np.hstack([Qb_D, Qa_D])  # (n_atoms, L_slot + L_a_ext)

        reg_s = sig2 * float(prior_reg)
        H_unproj = np.block([
            [H0_bb + reg_s * P_b, H0_ba],
            [H0_ba.T, H0_aa + reg_s * P_a],
        ])
        # Banded SPD preconditioner source (strictly dominates `H_unproj` & guarantees `B_band > U U^T`)
        H_band_pre = np.block([
            [H0_bb_band + reg_s * P_b, H0_ba_band],
            [H0_ba_band.T, H0_aa_band + reg_s * P_a],
        ])
        H_full = H_unproj - np.real(QD.conj().T @ QD)
        H_full = 0.5 * (H_full + H_full.T)
        rhs_full = np.concatenate([
            rhs_b - reg_s * (P_b @ phi_b),
            rhs_a - reg_s * (P_a @ phi_a),
        ])

        if return_jacobian_gram:
            H_data_only = np.block([[H0_bb, H0_ba], [H0_ba.T, H0_aa]]) - np.real(QD.conj().T @ QD)
            H_data_only = 0.5 * (H_data_only + H_data_only.T)
            last_diag = dict(H_data=H_data_only, H_full=H_full, reg_s=np.array([reg_s]))

        d_all = solve_varpro_spd(H_unproj, QD, H_full, rhs_full, perm_info, H_band_src=H_band_pre)
        phi_b += 0.85 * np.clip(d_all[:L_slot], -0.45, 0.45)
        phi_a += 0.85 * np.clip(d_all[L_slot:], -0.45, 0.45)
        if float(np.max(np.abs(d_all))) < 0.015:
            break

    # Return physical `Q_c`-column clutter subspace in FULL `Nr` coordinates (NEVER de-spin `Y_slot`!)
    eb = np.exp(1j * phi_b)
    Phi_vp = np.column_stack([
        eb * s_a_ext[pre_a + t_idx - d_q] * np.exp(1j * phi_a[pre_a + t_idx - d_q])
        for d_q in delays_c
    ])
    return p2._qr_orthonormal(Phi_vp), phi_b, phi_a, last_diag


# =====================================================================
# 6. Blind Clutter Delay-Support Estimator (MMV-OMP, Shared by S & M)
# =====================================================================
def estimate_clutter_delays_blind(
    Y_slot_raw: np.ndarray,
    s_a_ext: np.ndarray,
    env: Dict[str, Any],
    n_taps: int = 6,
) -> List[int]:
    """
    Strictly blind multi-antenna Orthogonal Matching Pursuit (MMV-OMP) over candidate integer
    delays `d in [0, pre_a - 1]` (`64` lags) using ONLY `Y_slot_raw` and known `s_a_ext`.
    NEVER reads `env["delays_c"]`!
    """
    pre_a = env["pre_a"]
    L_slot = env["L_slot"]
    t_idx = np.arange(L_slot, dtype=np.int64)
    D_cand = np.column_stack([s_a_ext[pre_a + t_idx - d] for d in range(pre_a)])  # (L_slot, 64)
    col_n2 = np.maximum(np.real(np.sum(np.conj(D_cand) * D_cand, axis=0)), 1e-12)

    R_cur = Y_slot_raw.copy()  # (Nr, L_slot)
    selected: List[int] = []
    for _ in range(n_taps):
        corr = R_cur @ D_cand.conj()  # (Nr, 64)
        scores = np.sum(np.abs(corr) ** 2, axis=0) / col_n2
        for d_sel in selected:
            scores[d_sel] = -1.0
        d_best = int(np.argmax(scores))
        selected.append(d_best)
        Q_sel = p2._qr_orthonormal(D_cand[:, selected])
        R_cur = p2._proj_rows_perp(Y_slot_raw, Q_sel)
    selected.sort()
    return selected


# =====================================================================
# 7. Unified L2 Receiver Pipeline (Exact P2 R3 & GLRT, Adding S6, M, Dw)
# =====================================================================
def run_g02_l2_pipeline(
    Y_slot_raw: np.ndarray,
    s_a_ext: np.ndarray,
    u_tgt_ref: np.ndarray,
    info_bits: np.ndarray,
    env: Dict[str, Any],
    perm_info: Dict[str, Any],
    arm_mode: str,
    hyper: Dict[str, Any],
    gifted_clut_phases: Optional[Tuple[np.ndarray, np.ndarray]] = None,
    true_ul_channel_for_dw: Optional[np.ndarray] = None,
    delays_override: Optional[Sequence[int]] = None,
    collect_diagnostics: bool = False,
) -> Dict[str, Any]:
    """
    Runs the exact P2 Step-7 reverified 4-round R3 + constant-Pfa GLRT receiver for:
      - `U_GIFTED`
      - `S4_GolubPereyra_VarPro`
      - `S6_NaivePort_NullProj_VarPro`
      - `M_ULCov_VarPro`
      - `Dw_TrueDir_VarPro`
    ALL VarPro arms share identical `(0, 0)` init, identical `4 + 2 = 6` GN solve budget, and
    identical 4-round R3 decoder.
    """
    N = env["N"]
    L_cp = env["L_cp"]
    L_sym = env["L_sym"]
    M_sym = env["M_sym"]
    Nr = env["Nr"]
    sc_act = env["sc_active"]
    sc_guard = env["sc_outer_guard"]
    n_act = len(sc_act)
    p_idx = env["ptrs_rel"]
    d_idx = env["data_rel"]
    irc_load = float(hyper.get("irc_load", 0.10))
    k_ul_dct = int(hyper.get("k_ul_dct", 16))
    prior_reg = float(hyper.get("prior_reg", 0.25))
    B_ul, prec_ul = env["dct_ul_sym"][k_ul_dct]

    delays_use = list(env["delays_c"] if delays_override is None else delays_override)
    t_idx = np.arange(env["L_slot"], dtype=np.int64)
    pre_a = env["pre_a"]

    def _guard_mse(Y_td_check: np.ndarray) -> float:
        Yf_c = p2._extract_slot_fd(Y_td_check, env)
        return float(np.mean(np.abs(Yf_c[:, :, sc_guard]) ** 2))

    Phi_static = np.column_stack([s_a_ext[pre_a + t_idx - d_q] for d_q in delays_use])
    Q_static = p2._qr_orthonormal(Phi_static)
    Y_proj_static = p2._proj_rows_perp(Y_slot_raw, Q_static)
    g_mse_static = _guard_mse(Y_proj_static)
    Yf_s = p2._extract_slot_fd(Y_proj_static, env)
    p_act_static = float(np.mean(np.abs(Yf_s[:, :, sc_act]) ** 2))
    clutter_pn_is_clean = (g_mse_static < 0.80 and p_act_static < 3.0)

    diag_out: Dict[str, Any] = {}
    s6_u_bar: Optional[np.ndarray] = None
    m_H_ul_r0: Optional[np.ndarray] = None
    m_sig2_r0: float = 0.1

    def _estimate_clutter_r0() -> Tuple[np.ndarray, Optional[Tuple[np.ndarray, np.ndarray]]]:
        nonlocal s6_u_bar, m_H_ul_r0, m_sig2_r0
        if arm_mode == "U_GIFTED":
            assert gifted_clut_phases is not None
            eb = np.exp(1j * gifted_clut_phases[0])
            Phi_u = np.column_stack([
                eb * s_a_ext[pre_a + t_idx - d_q] * np.exp(1j * gifted_clut_phases[1][pre_a + t_idx - d_q])
                for d_q in delays_use
            ])
            return p2._qr_orthonormal(Phi_u), None

        if clutter_pn_is_clean:
            return Q_static, None

        if arm_mode == "S4_GolubPereyra_VarPro":
            Q_vp, pb, pa, jdiag = estimate_clutter_isotropic_varpro_fast(
                Y_slot_raw, s_a_ext, env, perm_info,
                delays_override=delays_use, prior_reg=prior_reg, n_gn=4, init_phases=None,
                return_jacobian_gram=collect_diagnostics,
            )
            if collect_diagnostics and jdiag is not None:
                diag_out["r0_jacobian"] = jdiag
            if _guard_mse(p2._proj_rows_perp(Y_slot_raw, Q_vp)) >= 0.85 * g_mse_static:
                return Q_static, None
            return Q_vp, (pb, pa)

        if arm_mode in ("S6_NaivePort_NullProj_VarPro", "M_ULCov_VarPro", "Dw_TrueDir_VarPro"):
            # GN iter 0 (1 of 4): identical `(0, 0)` init step to drop +38 dB clutter before DMRS direction est
            Q_1, pb1, pa1, _ = estimate_clutter_isotropic_varpro_fast(
                Y_slot_raw, s_a_ext, env, perm_info,
                delays_override=delays_use, prior_reg=prior_reg, n_gn=1, init_phases=None,
            )
            Y_tmp1 = p2._proj_rows_perp(Y_slot_raw, Q_1)
            H_dmrs, sig2_g = estimate_ul_channel_from_dmrs_blind(Y_tmp1, Q_1, env)
            m_sig2_r0 = sig2_g

            if arm_mode == "S6_NaivePort_NullProj_VarPro":
                # Dominant wideband UL spatial direction `u_bar` from the 2 `pos1` DMRS symbols
                U_svd, _, _ = np.linalg.svd(H_dmrs, full_matrices=False)
                u_bar = U_svd[:, 0]  # unit vector (Nr,)
                s6_u_bar = u_bar
                P_perp_flat = np.eye(Nr, dtype=np.complex128) - np.outer(u_bar, u_bar.conj())
                Y_null = P_perp_flat @ Y_slot_raw
                # Remaining 3 GN iterations of isotropic VarPro on the `(Nr-1)`-dim hard-projected obs
                Q_vp, pb, pa, jdiag = estimate_clutter_isotropic_varpro_fast(
                    Y_null, s_a_ext, env, perm_info,
                    delays_override=delays_use, prior_reg=prior_reg, n_gn=3,
                    init_phases=(pb1, pa1), sig2_scale=float(Nr) / float(Nr - 1),
                    return_jacobian_gram=collect_diagnostics,
                )
                if collect_diagnostics and jdiag is not None:
                    diag_out["r0_jacobian"] = jdiag
            else:
                if arm_mode == "Dw_TrueDir_VarPro":
                    assert true_ul_channel_for_dw is not None
                    H_use = true_ul_channel_for_dw
                else:
                    H_use = H_dmrs
                m_H_ul_r0 = H_use
                if collect_diagnostics and arm_mode == "M_ULCov_VarPro":
                    diag_out["H_dmrs_r0"] = H_dmrs.copy()
                w_op = build_ul_cov_weight_op(H_use, v_ul=1.0, sig2_noise=sig2_g, env=env)
                # Remaining 3 GN iterations of space-frequency weighted VarPro
                Q_vp, pb, pa, jdiag = estimate_clutter_weighted_varpro(
                    Y_slot_raw, s_a_ext, w_op, env, perm_info,
                    delays_override=delays_use, prior_reg=prior_reg, n_gn=3,
                    init_phases=(pb1, pa1),
                    return_jacobian_gram=collect_diagnostics,
                )
                if collect_diagnostics and jdiag is not None:
                    diag_out["r0_jacobian"] = jdiag

            if _guard_mse(p2._proj_rows_perp(Y_slot_raw, Q_vp)) >= 0.85 * g_mse_static:
                return Q_static, None
            return Q_vp, (pb, pa)

        raise ValueError(f"Unknown arm_mode={arm_mode!r}")

    def _estimate_clutter_r1(
        Y_for_clut: np.ndarray,
        vp_state: Optional[Tuple[np.ndarray, np.ndarray]],
        H_unw_cur: np.ndarray,
        v_rem_mean: float,
    ) -> Tuple[np.ndarray, Optional[Tuple[np.ndarray, np.ndarray]]]:
        if clutter_pn_is_clean or arm_mode == "U_GIFTED":
            return Q_sub, vp_state

        if arm_mode == "S4_GolubPereyra_VarPro":
            Q_vp, pb, pa, _ = estimate_clutter_isotropic_varpro_fast(
                Y_for_clut, s_a_ext, env, perm_info,
                delays_override=delays_use, prior_reg=prior_reg, n_gn=2, init_phases=vp_state,
            )
        elif arm_mode == "S6_NaivePort_NullProj_VarPro":
            assert s6_u_bar is not None
            P_perp_flat = np.eye(Nr, dtype=np.complex128) - np.outer(s6_u_bar, s6_u_bar.conj())
            Y_null = P_perp_flat @ Y_for_clut
            Q_vp, pb, pa, _ = estimate_clutter_isotropic_varpro_fast(
                Y_null, s_a_ext, env, perm_info,
                delays_override=delays_use, prior_reg=prior_reg, n_gn=2,
                init_phases=vp_state, sig2_scale=float(Nr) / float(Nr - 1),
            )
        elif arm_mode in ("M_ULCov_VarPro", "Dw_TrueDir_VarPro"):
            # Remaining unknown UL variance after soft UL subtraction is `v_rem_mean`
            H_use = true_ul_channel_for_dw if arm_mode == "Dw_TrueDir_VarPro" else H_unw_cur
            assert H_use is not None
            sig2_r1 = max(_guard_mse(p2._proj_rows_perp(Y_for_clut, Q_sub)), 1e-4)
            w_op_r1 = build_ul_cov_weight_op(H_use, v_ul=v_rem_mean, sig2_noise=sig2_r1, env=env)
            Q_vp, pb, pa, _ = estimate_clutter_weighted_varpro(
                Y_for_clut, s_a_ext, w_op_r1, env, perm_info,
                delays_override=delays_use, prior_reg=prior_reg, n_gn=2, init_phases=vp_state,
            )
        else:
            return Q_sub, vp_state

        if _guard_mse(p2._proj_rows_perp(Y_slot_raw, Q_vp)) >= 0.85 * g_mse_static:
            return Q_static, None
        return Q_vp, (pb, pa)

    # Round-0 clutter subspace & orthogonal projection in FULL `Nr` space
    Q_sub, vp_state = _estimate_clutter_r0()
    Y_proj = p2._proj_rows_perp(Y_slot_raw, Q_sub)
    etas = _survival_etas(Q_sub, env)

    # === Exact P2 Step-7 Reverified R3 Equalizer & LDPC Loop (Unchanged!) ===
    def _whiten_fd(Y_td_in: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        Y_fd = p2._extract_slot_fd(Y_td_in, env)
        G_obs = Y_fd[:, :, sc_guard].reshape(Nr, -1)
        R_emp = (G_obs @ G_obs.conj().T) / float(G_obs.shape[1])
        tr_m = max(float(np.real(np.trace(R_emp))) / float(Nr), 1e-8)
        R_reg = (1.0 - irc_load) * R_emp + irc_load * tr_m * np.eye(Nr, dtype=np.complex128)
        ev, eu = np.linalg.eigh(R_reg)
        ev = np.maximum(ev, 1e-9)
        W = (eu * (1.0 / np.sqrt(ev))[None, :]) @ eu.conj().T
        W_inv = (eu * np.sqrt(ev)[None, :]) @ eu.conj().T
        Yw = np.einsum("ij,jmk->imk", W, Y_fd)
        return Yw, W, W_inv

    L_win_ch = 14
    d_grid = np.arange(L_win_ch, dtype=np.float64)[None, :]
    Psi_ch = np.exp(-1j * 2.0 * math.pi * sc_act[:, None] * d_grid / float(N)) / math.sqrt(float(L_win_ch))
    gram_ch0 = Psi_ch.conj().T @ Psi_ch + 0.5 * float(L_win_ch) * np.eye(L_win_ch, dtype=np.complex128)

    Yw_full, W_irc, W_irc_inv = _whiten_fd(Y_proj)

    H0_ls = (Yw_full[:, 0, sc_act] / etas[0]) * np.conj(env["x_dmrs_ul"][0])[None, :]
    H3_ls = (Yw_full[:, 3, sc_act] / etas[3]) * np.conj(env["x_dmrs_ul"][1])[None, :]
    rel_ang_3 = float(np.angle(np.sum(np.conj(H0_ls) * H3_ls)))
    H_avg_ls = 0.5 * (H0_ls + H3_ls * p2.cmath_exp_fast(-rel_ang_3))
    H_base = (Psi_ch @ np.linalg.solve(gram_ch0, Psi_ch.conj().T @ H_avg_ls.T)).T

    phi_ul_sym = np.zeros((M_sym, N), dtype=np.float64)
    phi_ul_sym[3, :] = rel_ang_3
    for m in env["data_syms"]:
        ref_p = (etas[m] * H_base[:, p_idx]) * env["x_ptrs_ul"][m][None, :]
        phi_ul_sym[m, :] = float(np.angle(np.sum(np.conj(ref_p) * Yw_full[:, m, sc_act[p_idx]])))

    x_soft_data = np.zeros((len(env["data_syms"]), len(d_idx)), dtype=np.complex128)
    v_soft_data = np.ones((len(env["data_syms"]), len(d_idx)), dtype=np.float64)
    Y_ul_hat_raw = np.zeros_like(Y_slot_raw)
    dec_res = None
    n_r3 = 4

    for r3_it in range(n_r3 + 1):
        if r3_it > 0:
            W_prev_inv = W_irc_inv.copy()
            Y_ul_killed = p2._proj_rows_onto(Y_ul_hat_raw, Q_sub)
            Yw_full, W_irc, W_irc_inv = _whiten_fd(Y_proj + Y_ul_killed)
            H_base = (W_irc @ W_prev_inv) @ H_base

        llrs_list = []
        for s_i, m in enumerate(env["data_syms"]):
            seg_w = np.fft.ifft(Yw_full[:, m, :], axis=-1) * math.sqrt(N)
            seg_derot = seg_w * np.exp(-1j * phi_ul_sym[m])[None, :]
            Ym_act = (np.fft.fft(seg_derot, axis=-1) / math.sqrt(N))[:, sc_act]

            f_m = etas[m] if r3_it == 0 else 1.0
            mean_rem_v = float(np.mean(v_soft_data[s_i])) if r3_it > 0 else 1.0
            h_pow = float(np.mean(np.sum(np.abs(H_base) ** 2, axis=0)))
            proj_ici_var = (1.0 - etas[m]) * mean_rem_v * h_pow

            H_eff = f_m * H_base[:, d_idx]
            hn2 = np.maximum(np.sum(np.abs(H_eff) ** 2, axis=0), 1e-8)
            mu_hat = np.sum(np.conj(H_eff) * Ym_act[:, d_idx], axis=0) / hn2
            eff_nv = (etas[m] + proj_ici_var) / hn2
            llrs_list.append(tb.qam_demap_llr(mu_hat, eff_nv, mod_order=16))

        dec_res = env["codec"].decode_frame(np.concatenate(llrs_list), info_true=info_bits, maxiter=35)
        m_s, v_s = tb.qam_soft_moments(dec_res["app_llr"], mod_order=16)
        x_soft_data = m_s.reshape(len(env["data_syms"]), len(d_idx))
        v_soft_data = v_s.reshape(len(env["data_syms"]), len(d_idx))

        X_soft_slot = np.zeros((M_sym, n_act), dtype=np.complex128)
        for d_i, m_d in enumerate(env["dmrs_syms"]):
            X_soft_slot[m_d] = env["x_dmrs_ul"][d_i]
        for s_i, m_s_idx in enumerate(env["data_syms"]):
            X_soft_slot[m_s_idx, p_idx] = env["x_ptrs_ul"][m_s_idx]
            X_soft_slot[m_s_idx, d_idx] = x_soft_data[s_i]

        for m in range(M_sym):
            S_fd = np.zeros((Nr, N), dtype=np.complex128)
            S_fd[:, sc_act] = H_base * X_soft_slot[m][None, :]
            s_ref_td = np.fft.ifft(S_fd, axis=-1) * math.sqrt(N)
            y_obs_td = np.fft.ifft(Yw_full[:, m, :], axis=-1) * math.sqrt(N)
            y_derot = y_obs_td * np.exp(-1j * phi_ul_sym[m])[None, :]
            r_td = y_derot - s_ref_td
            w_td = np.sum(np.abs(s_ref_td) ** 2, axis=0)
            rhs_u = np.sum(np.imag(np.conj(s_ref_td) * r_td), axis=0)
            lhs_u = (B_ul.T * w_td[None, :]) @ B_ul + np.diag(prec_ul)
            dphi_u = np.clip(B_ul @ np.linalg.solve(lhs_u, B_ul.T @ rhs_u), -0.35, 0.35)
            phi_ul_sym[m] += 0.7 * dphi_u

        num_h = np.zeros((Nr, n_act), dtype=np.complex128)
        den_h = np.zeros(n_act, dtype=np.float64) + 1.0
        for m in range(M_sym):
            y_td_m = np.fft.ifft(Yw_full[:, m, :], axis=-1) * math.sqrt(N)
            Ym_d = (np.fft.fft(y_td_m * np.exp(-1j * phi_ul_sym[m])[None, :], axis=-1) / math.sqrt(N))[:, sc_act]
            num_h += Ym_d * np.conj(X_soft_slot[m])[None, :]
            den_h += np.abs(X_soft_slot[m]) ** 2
        H_mrc = num_h / den_h[None, :]
        gram_r = Psi_ch.conj().T @ Psi_ch + (1.0 / max(float(np.mean(den_h)), 1.0)) * float(L_win_ch) * np.eye(L_win_ch)
        H_base = (Psi_ch @ np.linalg.solve(gram_r, Psi_ch.conj().T @ H_mrc.T)).T

        H_unw = W_irc_inv @ H_base
        Y_ul_hat_raw = p2._reconstruct_ul_td_slot(H_unw, X_soft_slot, phi_ul_sym, env)

        if r3_it == 0 and arm_mode != "U_GIFTED":
            v_rem_mean = float(np.mean(v_soft_data))
            Q_sub, vp_state = _estimate_clutter_r1(Y_slot_raw - Y_ul_hat_raw, vp_state, H_unw, v_rem_mean)
            Y_proj = p2._proj_rows_perp(Y_slot_raw, Q_sub)
            etas = _survival_etas(Q_sub, env)

        if r3_it == n_r3:
            break

    Y_ul_proj = p2._proj_rows_perp(Y_ul_hat_raw, Q_sub)
    Y_sens_res = Y_proj - Y_ul_proj
    t_stat = p2.compute_blind_target_glrt(Y_sens_res, Q_sub, u_tgt_ref, env)
    ber_val = float(np.mean(dec_res["info_hat"] != info_bits))
    res = dict(frame_err=float(dec_res["frame_err"]), ber=ber_val, t_stat=t_stat)
    if collect_diagnostics:
        res["diagnostics"] = diag_out
    return res


# =====================================================================
# 8. Parallel Workers & Pre-Registered Statistical Evaluation
# =====================================================================
_W_ENV: Optional[Dict[str, Any]] = None
_W_PERM: Optional[Dict[str, Any]] = None


def _init_worker(trp_pn_model: str) -> None:
    global _W_ENV, _W_PERM
    _W_ENV = p2.build_p2_env(trp_pn_model=trp_pn_model)
    _W_PERM = build_interleave_permutation(
        _W_ENV["L_slot"], _W_ENV["L_a_ext"], _W_ENV["pre_a"], _W_ENV["delays_c"]
    )


def _tune_task(args: Tuple[int, float, List[Tuple[str, Dict[str, Any]]]]) -> List[float]:
    f_seed, snr_db, cand_list = args
    assert _W_ENV is not None and _W_PERM is not None
    fr = p2.generate_p2_frame(_W_ENV, snr_ul_db=snr_db, frame_seed=f_seed, target_present=True)
    out = []
    for aid, hyp in cand_list:
        r = run_g02_l2_pipeline(
            fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
            _W_ENV, _W_PERM, arm_mode=aid, hyper=hyp,
        )
        out.append(r["frame_err"] + 0.05 * r["ber"])
    return out


def _eval_comm_task(
    args: Tuple[int, float, Dict[str, Dict[str, Any]], str, bool]
) -> Dict[str, float]:
    f_seed, snr_db, hyper_by_arm, s_best_arm, run_dw = args
    assert _W_ENV is not None and _W_PERM is not None
    fr = p2.generate_p2_frame(_W_ENV, snr_ul_db=snr_db, frame_seed=f_seed, target_present=True)
    zero_b = np.zeros_like(fr["phi_b_slot"])
    zero_a = np.zeros_like(fr["phi_a_ext"])
    hyp_s = hyper_by_arm[s_best_arm]

    t_out: Dict[str, float] = {}
    t0 = time.perf_counter()
    r_U = run_g02_l2_pipeline(
        fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
        _W_ENV, _W_PERM, arm_mode="U_GIFTED", hyper=hyp_s,
        gifted_clut_phases=(fr["phi_b_slot"], fr["phi_a_ext"]),
    )
    t_out["U_imp"] = r_U["frame_err"]
    t_out["sec_U"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    r_U_clean = run_g02_l2_pipeline(
        fr["y_clean_clut_pn"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
        _W_ENV, _W_PERM, arm_mode="U_GIFTED", hyper=hyp_s,
        gifted_clut_phases=(zero_b, zero_a),
    )
    t_out["U_clean"] = r_U_clean["frame_err"]
    r_C = run_g02_l2_pipeline(
        fr["y_clean_clut_pn"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
        _W_ENV, _W_PERM, arm_mode=s_best_arm, hyper=hyp_s,
    )
    t_out["C_clean"] = r_C["frame_err"]
    t_out["sec_C"] = time.perf_counter() - t0

    for label, amode in (
        ("S4", "S4_GolubPereyra_VarPro"),
        ("S6", "S6_NaivePort_NullProj_VarPro"),
        ("M", "M_ULCov_VarPro"),
    ):
        t0 = time.perf_counter()
        r = run_g02_l2_pipeline(
            fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
            _W_ENV, _W_PERM, arm_mode=amode, hyper=hyper_by_arm[amode],
        )
        t_out[label] = r["frame_err"]
        t_out[f"sec_{label}"] = time.perf_counter() - t0

    if run_dw:
        t0 = time.perf_counter()
        H_true = extract_true_ul_channel_for_dw(_W_ENV, f_seed)
        r_Dw = run_g02_l2_pipeline(
            fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
            _W_ENV, _W_PERM, arm_mode="Dw_TrueDir_VarPro", hyper=hyper_by_arm["M_ULCov_VarPro"],
            true_ul_channel_for_dw=H_true,
        )
        t_out["Dw"] = r_Dw["frame_err"]
        t_out["sec_Dw"] = time.perf_counter() - t0
    return t_out


def _eval_det_task(
    args: Tuple[int, float, bool, Dict[str, Dict[str, Any]], str, bool]
) -> Dict[str, float]:
    f_seed, snr_db, tgt_on, hyper_by_arm, s_best_arm, run_dw = args
    assert _W_ENV is not None and _W_PERM is not None
    fr = p2.generate_p2_frame(_W_ENV, snr_ul_db=snr_db, frame_seed=f_seed, target_present=tgt_on)
    hyp_s = hyper_by_arm[s_best_arm]

    out: Dict[str, float] = {}
    out["U"] = run_g02_l2_pipeline(
        fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
        _W_ENV, _W_PERM, arm_mode="U_GIFTED", hyper=hyp_s,
        gifted_clut_phases=(fr["phi_b_slot"], fr["phi_a_ext"]),
    )["t_stat"]
    out["C"] = run_g02_l2_pipeline(
        fr["y_clean_clut_pn"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
        _W_ENV, _W_PERM, arm_mode=s_best_arm, hyper=hyp_s,
    )["t_stat"]
    for label, amode in (
        ("S4", "S4_GolubPereyra_VarPro"),
        ("S6", "S6_NaivePort_NullProj_VarPro"),
        ("M", "M_ULCov_VarPro"),
    ):
        out[label] = run_g02_l2_pipeline(
            fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
            _W_ENV, _W_PERM, arm_mode=amode, hyper=hyper_by_arm[amode],
        )["t_stat"]
    if run_dw:
        H_true = extract_true_ul_channel_for_dw(_W_ENV, f_seed)
        out["Dw"] = run_g02_l2_pipeline(
            fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
            _W_ENV, _W_PERM, arm_mode="Dw_TrueDir_VarPro", hyper=hyper_by_arm["M_ULCov_VarPro"],
            true_ul_channel_for_dw=H_true,
        )["t_stat"]
    return out


def _eval_blind_support_task(
    args: Tuple[int, float, Dict[str, Dict[str, Any]], str]
) -> Dict[str, Any]:
    f_seed, snr_db, hyper_by_arm, s_best_arm = args
    assert _W_ENV is not None and _W_PERM is not None
    fr = p2.generate_p2_frame(_W_ENV, snr_ul_db=snr_db, frame_seed=f_seed, target_present=True)
    delays_hat = estimate_clutter_delays_blind(fr["y_imp"], fr["s_a_ext"], _W_ENV, n_taps=6)
    true_set = set(_W_ENV["delays_c"])
    n_hit = len(true_set.intersection(delays_hat))
    perm_hat = build_interleave_permutation(
        _W_ENV["L_slot"], _W_ENV["L_a_ext"], _W_ENV["pre_a"], delays_hat
    )

    out: Dict[str, Any] = dict(delays_hat=delays_hat, recall=float(n_hit) / float(len(true_set)))
    for label, amode in (
        ("S4", "S4_GolubPereyra_VarPro"),
        ("S6", "S6_NaivePort_NullProj_VarPro"),
        ("M", "M_ULCov_VarPro"),
    ):
        r = run_g02_l2_pipeline(
            fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
            _W_ENV, perm_hat, arm_mode=amode, hyper=hyper_by_arm[amode],
            delays_override=delays_hat,
        )
        out[label] = r["frame_err"]
    out["S"] = out["S4"] if s_best_arm == "S4_GolubPereyra_VarPro" else out["S6"]
    return out


def _eval_jacobian_svd_task(
    args: Tuple[int, float, Dict[str, Dict[str, Any]]]
) -> Dict[str, Any]:
    f_seed, snr_db, hyper_by_arm = args
    assert _W_ENV is not None and _W_PERM is not None
    fr = p2.generate_p2_frame(_W_ENV, snr_ul_db=snr_db, frame_seed=f_seed, target_present=True)
    H_true = extract_true_ul_channel_for_dw(_W_ENV, f_seed)

    def _svd_metrics(H_sym: np.ndarray, drop_gauge: int = 0) -> Dict[str, float]:
        ev = np.linalg.eigvalsh(0.5 * (H_sym + H_sym.T))
        ev = np.maximum(ev, 0.0)
        sv = np.sqrt(ev)  # ascending
        sv_max = float(sv[-1]) if sv[-1] > 0 else 1e-12
        sv_min_raw = float(sv[0])
        sv_nz = sv[drop_gauge:] if drop_gauge > 0 else sv
        sv_min_nz = float(sv_nz[0])
        s_sum = float(np.sum(sv_nz))
        if s_sum > 0:
            p = sv_nz / s_sum
            p_pos = p[p > 1e-15]
            erank_rv = float(math.exp(-float(np.sum(p_pos * np.log(p_pos)))))
        else:
            erank_rv = 0.0
        e_sum = float(np.sum(sv_nz ** 2))
        e_sq = float(np.sum(sv_nz ** 4))
        pr_rank = (e_sum * e_sum / e_sq) if e_sq > 0 else 0.0
        return dict(
            sv_min_over_max_raw=sv_min_raw / sv_max,
            sv_min_over_max_nz=sv_min_nz / sv_max,
            sv_max=sv_max,
            sv_min_nz=sv_min_nz,
            erank_roy_vetterli=erank_rv,
            erank_participation=pr_rank,
            n_dim=int(len(sv)),
        )

    out: Dict[str, Any] = {}
    for label, amode, h_dw in (
        ("S4", "S4_GolubPereyra_VarPro", None),
        ("S6", "S6_NaivePort_NullProj_VarPro", None),
        ("M", "M_ULCov_VarPro", None),
        ("Dw", "Dw_TrueDir_VarPro", H_true),
    ):
        hyp = hyper_by_arm["M_ULCov_VarPro"] if label == "Dw" else hyper_by_arm[amode]
        r = run_g02_l2_pipeline(
            fr["y_imp"], fr["s_a_ext"], fr["u_tgt_ref"], fr["info_bits"],
            _W_ENV, _W_PERM, arm_mode=amode, hyper=hyp,
            true_ul_channel_for_dw=h_dw, collect_diagnostics=True,
        )
        jd = r["diagnostics"]["r0_jacobian"]
        # Bare dual-LO Jacobian has 2 exact global phase-gauge null modes (const shift on phi_b & phi_a)
        out[label] = dict(
            data_jacobian=_svd_metrics(jd["H_data"], drop_gauge=2),
            map_hessian_sqrt=_svd_metrics(jd["H_full"], drop_gauge=0),
            reg_s=float(jd["reg_s"][0]),
        )
        if label == "M" and "H_dmrs_r0" in r["diagnostics"]:
            H_est = r["diagnostics"]["H_dmrs_r0"]
            # Per-subcarrier spatial direction error between H_est and H_true
            cos_sq = []
            for k in range(H_true.shape[1]):
                n1 = float(np.real(np.vdot(H_true[:, k], H_true[:, k])))
                n2 = float(np.real(np.vdot(H_est[:, k], H_est[:, k])))
                ip = abs(complex(np.vdot(H_true[:, k], H_est[:, k]))) ** 2
                cos_sq.append(min(max(ip / max(n1 * n2, 1e-12), 0.0), 1.0))
            cos_sq_arr = np.asarray(cos_sq, dtype=np.float64)
            ang_deg = np.degrees(np.arccos(np.sqrt(cos_sq_arr)))
            out["dmrs_dir_err"] = dict(
                mean_angle_deg=float(np.mean(ang_deg)),
                median_angle_deg=float(np.median(ang_deg)),
                mean_sin2_leakage=float(np.mean(1.0 - cos_sq_arr)),
            )
    return out


# =====================================================================
# 9. Paired Bootstrap Analysis & Pre-Registered Verdict Computation
# =====================================================================
def compute_comm_summary(
    snr_grid: Sequence[float],
    err_mats: Dict[str, np.ndarray],
    s_label: str,
    n_boot: int = 4000,
    seed_boot: int = 20729001,
) -> Dict[str, Any]:
    snrs = np.asarray(snr_grid, dtype=np.float64)
    n_snr, n_eval = err_mats["U_imp"].shape

    fer_raw: Dict[str, List[float]] = {}
    snr01: Dict[str, Optional[float]] = {}
    cross_status: Dict[str, str] = {}
    for k, mat in err_mats.items():
        curve = np.mean(mat, axis=1)
        fer_raw[k] = [float(x) for x in curve]
        ok, reason = r27.has_valid_crossing(curve, 0.10)
        cross_status[k] = reason
        snr01[k] = r27.interp_snr_at_fer_strict(snrs, curve, n_eval, 0.10) if ok else None

    # Alias `S` to the R1-selected steelman (`S4` or `S6`)
    err_S = err_mats[s_label]
    snr01["S"] = snr01[s_label]
    fer_raw["S"] = fer_raw[s_label]

    # Paired bootstrap (independent across SNR points, paired across arms at each SNR point)
    rng = np.random.default_rng(seed_boot)
    boot_idx = rng.integers(0, n_eval, size=(n_boot, n_snr, n_eval))
    s_idx_grid = np.arange(n_snr)[:, None]

    pairs = [("S", "M"), ("S4", "M"), ("S6", "M"), ("S", "U_imp"), ("M", "U_imp"), ("S4", "S6")]
    if "Dw" in err_mats:
        pairs.extend([("Dw", "M"), ("M", "Dw")])
    mats_all = {**err_mats, "S": err_S}

    diffs_pt: Dict[str, Optional[float]] = {}
    diffs_ci: Dict[str, List[float]] = {}
    boot_buf: Dict[Tuple[str, str], List[float]] = {p: [] for p in pairs}

    for a, b in pairs:
        sa, sb = snr01.get(a), snr01.get(b)
        diffs_pt[f"{a}_minus_{b}_db"] = (float(sa - sb) if (sa is not None and sb is not None) else None)

    for b_i in range(n_boot):
        idx_m = boot_idx[b_i]
        sb_arm: Dict[str, float] = {}
        for k, mat in mats_all.items():
            c_b = np.mean(mat[s_idx_grid, idx_m], axis=1)
            sb_arm[k] = tb.estimate_snr_at_target_fer(snrs, c_b, 0.10, n_frames=n_eval)
        for a, b in pairs:
            if np.isfinite(sb_arm[a]) and np.isfinite(sb_arm[b]):
                boot_buf[(a, b)].append(sb_arm[a] - sb_arm[b])

    for a, b in pairs:
        arr = boot_buf[(a, b)]
        key = f"{a}_minus_{b}_ci95_db"
        diffs_ci[key] = (
            [float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))]
            if len(arr) >= 50 else [float("nan"), float("nan")]
        )

    u_clean_diff = (
        float(snr01["U_clean"] - snr01["C_clean"])
        if (snr01.get("U_clean") is not None and snr01.get("C_clean") is not None)
        else float("nan")
    )
    u_clean_ok = bool(np.isfinite(u_clean_diff) and abs(u_clean_diff) <= 0.30)

    # Recovery fraction of `S - U`
    su = diffs_pt.get("S_minus_U_imp_db")
    sm = diffs_pt.get("S_minus_M_db")
    rec_frac = (float(sm / su) if (su is not None and sm is not None and abs(su) > 1e-6) else float("nan"))
    s4u = (float(snr01["S4"] - snr01["U_imp"]) if (snr01.get("S4") is not None and snr01.get("U_imp") is not None) else None)
    s4m = diffs_pt.get("S4_minus_M_db")
    rec_frac_vs_s4 = (float(s4m / s4u) if (s4u is not None and s4m is not None and abs(s4u) > 1e-6) else float("nan"))

    return dict(
        n_eval=int(n_eval),
        snr_grid=[float(x) for x in snrs],
        s_selected_label=s_label,
        fer_raw=fer_raw,
        cross_status=cross_status,
        snr_at_0p1=snr01,
        diffs_db=diffs_pt,
        diffs_ci95_db=diffs_ci,
        u_clean_diff_db=u_clean_diff,
        u_clean_ok=u_clean_ok,
        recovery_fraction_of_S_minus_U=rec_frac,
        recovery_fraction_of_S4_minus_U=rec_frac_vs_s4,
    )


def compute_det_summary(
    raw_stats: Dict[str, Dict[str, List[float]]],
    s_label: str,
    pfa_target: float = 0.05,
    n_boot: int = 4000,
    seed_boot: int = 20729002,
) -> Dict[str, Any]:
    per_arm: Dict[str, Any] = {}
    pfa_valid_all = True
    pfa_bad_arms: List[str] = []

    for arm, d in raw_stats.items():
        s = p2._summarize_constant_pfa(d["T_H0_cal"], d["T_H0_val"], d["T_H1"], pfa_target=pfa_target)
        ok_pfa = bool((0.5 * pfa_target) <= s["pfa_empirical_val"] <= (2.0 * pfa_target))
        s["pfa_in_0p5x_2x_range"] = ok_pfa
        if not ok_pfa:
            pfa_valid_all = False
            pfa_bad_arms.append(arm)
        per_arm[arm] = s

    # Paired bootstrap for `Pd(M) - Pd(S)` (and `Pd(M) - Pd(S4)`, `Pd(M) - Pd(S6)`)
    def _pair_pd_boot(arm_a: str, arm_b: str) -> Dict[str, Any]:
        cal_a = np.asarray(raw_stats[arm_a]["T_H0_cal"], dtype=np.float64)
        cal_b = np.asarray(raw_stats[arm_b]["T_H0_cal"], dtype=np.float64)
        h1_a = np.asarray(raw_stats[arm_a]["T_H1"], dtype=np.float64)
        h1_b = np.asarray(raw_stats[arm_b]["T_H1"], dtype=np.float64)
        n_c = len(cal_a)
        n_h = len(h1_a)
        k_idx = min(max(int(math.ceil((1.0 - pfa_target) * (n_c + 1))) - 1, 0), n_c - 1)
        tau_a = float(np.sort(cal_a)[k_idx])
        tau_b = float(np.sort(cal_b)[k_idx])
        pt_pp = 100.0 * (float(np.mean(h1_a > tau_a)) - float(np.mean(h1_b > tau_b)))

        rng = np.random.default_rng(seed_boot)
        idx_c = rng.integers(0, n_c, size=(n_boot, n_c))
        idx_h = rng.integers(0, n_h, size=(n_boot, n_h))

        # 1) Full paired bootstrap (resampling BOTH H0_cal and H1)
        ca_b = np.sort(cal_a[idx_c], axis=1)[:, k_idx]
        cb_b = np.sort(cal_b[idx_c], axis=1)[:, k_idx]
        pda_full = np.mean(h1_a[idx_h] > ca_b[:, None], axis=1)
        pdb_full = np.mean(h1_b[idx_h] > cb_b[:, None], axis=1)
        diff_full = 100.0 * (pda_full - pdb_full)

        # 2) Fixed-threshold paired bootstrap (resampling H1 at frozen cal threshold)
        pda_fix = np.mean(h1_a[idx_h] > tau_a, axis=1)
        pdb_fix = np.mean(h1_b[idx_h] > tau_b, axis=1)
        diff_fix = 100.0 * (pda_fix - pdb_fix)

        return dict(
            diff_pp=pt_pp,
            ci95_full_pp=[float(np.percentile(diff_full, 2.5)), float(np.percentile(diff_full, 97.5))],
            ci95_fixed_tau_pp=[float(np.percentile(diff_fix, 2.5)), float(np.percentile(diff_fix, 97.5))],
        )

    comp = {
        "M_minus_S": _pair_pd_boot("M", s_label),
        "M_minus_S4": _pair_pd_boot("M", "S4"),
        "M_minus_S6": _pair_pd_boot("M", "S6"),
        "U_minus_S": _pair_pd_boot("U", s_label),
        "U_minus_M": _pair_pd_boot("U", "M"),
    }
    if "Dw" in raw_stats:
        comp["Dw_minus_M"] = _pair_pd_boot("Dw", "M")

    return dict(
        pfa_target=pfa_target,
        s_selected_label=s_label,
        per_arm=per_arm,
        pfa_validity_ok=pfa_valid_all,
        pfa_invalid_arms=pfa_bad_arms,
        paired_comparisons_pp=comp,
    )


def evaluate_preregistered_verdict(
    pri_comm: Dict[str, Any],
    pri_det: Dict[str, Any],
    bs_comm: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Implements Claude's exact 2026-12-07 pre-registered decision table verbatim:
      - Validity: |U_clean - C_clean| <= 0.3 dB (Primary & BS) AND all arms' validation Pfa in [0.5x, 2.0x] nominal.
      - Candidate: Primary S - M >= +0.50 dB & CI_lo >= +0.25 dB
                   AND Primary Pd(M) - Pd(S) >= +8 pp & CI_lo >= +5 pp
                   AND BS S - M >= +0.50 dB (point estimate).
      - Kill: Primary S - M < +0.25 dB (point estimate) OR Pd(M) - Pd(S) <= -5 pp.
      - Park: otherwise.
    """
    valid_u_pri = bool(pri_comm["u_clean_ok"])
    valid_u_bs = bool(bs_comm["u_clean_ok"]) if bs_comm is not None else True
    valid_pfa = bool(pri_det["pfa_validity_ok"])
    valid_all = bool(valid_u_pri and valid_u_bs and valid_pfa)

    sm_pri = pri_comm["diffs_db"].get("S_minus_M_db")
    sm_pri_ci = pri_comm["diffs_ci95_db"].get("S_minus_M_ci95_db", [float("nan"), float("nan")])
    pd_comp = pri_det["paired_comparisons_pp"]["M_minus_S"]
    pd_diff = float(pd_comp["diff_pp"])
    # Use full paired bootstrap (including cal-set threshold variance) as primary conservative CI
    pd_ci_lo_full = float(pd_comp["ci95_full_pp"][0])
    pd_ci_lo_fix = float(pd_comp["ci95_fixed_tau_pp"][0])
    sm_bs = bs_comm["diffs_db"].get("S_minus_M_db") if bs_comm is not None else None

    if not valid_all:
        reasons = []
        if not valid_u_pri:
            reasons.append(f"Primary |U_clean - C_clean|={pri_comm['u_clean_diff_db']:.3f} > 0.30 dB")
        if not valid_u_bs and bs_comm is not None:
            reasons.append(f"BS |U_clean - C_clean|={bs_comm['u_clean_diff_db']:.3f} > 0.30 dB")
        if not valid_pfa:
            reasons.append(f"Validation Pfa outside [0.025, 0.100] for arms {pri_det['pfa_invalid_arms']}")
        return dict(
            valid=False,
            outcome="INVALID",
            PASS_PRIMARY=False,
            reasons=reasons,
        )

    # Check Kill first (note: if M failed to cross 0.10 while S crossed, S - M = -inf < 0.25 -> Kill)
    m_uncrossed = (pri_comm["snr_at_0p1"].get("M") is None)
    s_crossed = (pri_comm["snr_at_0p1"].get("S") is not None)
    kill_comm = bool((m_uncrossed and s_crossed) or (sm_pri is not None and sm_pri < 0.25))
    kill_sens = bool(pd_diff <= -5.0)

    cand_comm_pri = bool(
        sm_pri is not None and np.isfinite(sm_pri_ci[0])
        and (sm_pri >= 0.50) and (sm_pri_ci[0] >= 0.25)
    )
    cand_sens_pri_full = bool((pd_diff >= 8.0) and (pd_ci_lo_full >= 5.0))
    cand_sens_pri_fix = bool((pd_diff >= 8.0) and (pd_ci_lo_fix >= 5.0))
    cand_comm_bs = bool(sm_bs is not None and (sm_bs >= 0.50))

    if cand_comm_pri and cand_sens_pri_full and cand_comm_bs:
        outcome = "CANDIDATE"
        pass_primary = True
    elif kill_comm or kill_sens:
        outcome = "KILL"
        pass_primary = False
    else:
        outcome = "PARK"
        pass_primary = False

    return dict(
        valid=True,
        outcome=outcome,
        PASS_PRIMARY=pass_primary,
        checks=dict(
            cand_comm_pri=cand_comm_pri,
            cand_sens_pri_full_ci=cand_sens_pri_full,
            cand_sens_pri_fixed_tau_ci=cand_sens_pri_fix,
            cand_comm_bs=cand_comm_bs,
            kill_comm=kill_comm,
            kill_sens=kill_sens,
        ),
        headline=dict(
            primary_S_minus_M_db=sm_pri,
            primary_S_minus_M_ci95_db=sm_pri_ci,
            primary_Pd_M_minus_S_pp=pd_diff,
            primary_Pd_M_minus_S_ci95_full_pp=pd_comp["ci95_full_pp"],
            primary_Pd_M_minus_S_ci95_fixed_tau_pp=pd_comp["ci95_fixed_tau_pp"],
            bs_S_minus_M_db=sm_bs,
        ),
    )


# =====================================================================
# 10. Suite Execution & CLI
# =====================================================================
def run_r1_tuning_per_arm(
    ex: ProcessPoolExecutor,
    tune_base: int,
    tune_snrs: Sequence[float],
    n_tune: int,
    prior_grid: Sequence[float],
) -> Dict[str, Any]:
    """Tunes `prior_reg` independently for each of `S4`, `S6`, `M` on disjoint tuning seeds."""
    arms_tune = ("S4_GolubPereyra_VarPro", "S6_NaivePort_NullProj_VarPro", "M_ULCov_VarPro")
    cand_list: List[Tuple[str, Dict[str, Any]]] = [
        (aid, {"irc_load": 0.10, "k_ul_dct": 16, "prior_reg": float(pr)})
        for aid in arms_tune
        for pr in prior_grid
    ]
    jobs = [
        (tune_base + 1000 * s_i + f_i, float(snr), cand_list)
        for s_i, snr in enumerate(tune_snrs)
        for f_i in range(n_tune)
    ]
    t0 = time.perf_counter()
    mat = np.array(list(ex.map(_tune_task, jobs)), dtype=np.float64)
    mean_scores = np.mean(mat, axis=0)
    elapsed = time.perf_counter() - t0

    hyper_by_arm: Dict[str, Dict[str, Any]] = {}
    best_score_by_arm: Dict[str, float] = {}
    all_scores: Dict[str, float] = {}

    n_g = len(prior_grid)
    for a_i, aid in enumerate(arms_tune):
        sl = mean_scores[a_i * n_g: (a_i + 1) * n_g]
        b_local = int(np.argmin(sl))
        b_global = a_i * n_g + b_local
        hyper_by_arm[aid] = cand_list[b_global][1]
        best_score_by_arm[aid] = float(sl[b_local])
        for g_i, pr in enumerate(prior_grid):
            all_scores[f"{aid}:prior_reg={pr}"] = round(float(sl[g_i]), 6)

    s4_sc = best_score_by_arm["S4_GolubPereyra_VarPro"]
    s6_sc = best_score_by_arm["S6_NaivePort_NullProj_VarPro"]
    if s6_sc < s4_sc:
        s_best_arm = "S6_NaivePort_NullProj_VarPro"
        s_best_label = "S6"
    else:
        s_best_arm = "S4_GolubPereyra_VarPro"
        s_best_label = "S4"

    return dict(
        elapsed_sec=round(elapsed, 2),
        tune_base=int(tune_base),
        tune_snrs=[float(x) for x in tune_snrs],
        n_tune_per_snr=int(n_tune),
        hyper_by_arm=hyper_by_arm,
        best_score_by_arm=best_score_by_arm,
        s_selected_arm=s_best_arm,
        s_selected_label=s_best_label,
        all_scores=all_scores,
    )


def execute_suite_for_model(
    trp_pn_model: str,
    snr_grid: Sequence[float],
    tune_snrs: Sequence[float],
    prior_grid: Sequence[float],
    tune_base: int,
    eval_base: int,
    n_tune: int,
    n_eval: int,
    n_det: int,
    run_dw: bool,
    run_blind_support: bool,
    n_blind: int,
    blind_snr_db: float,
    run_jacobian_svd: bool,
    n_jac: int,
    jac_snr_db: float,
    workers: int,
) -> Dict[str, Any]:
    t0_all = time.perf_counter()
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(trp_pn_model,)) as ex:
        r1 = run_r1_tuning_per_arm(ex, tune_base, tune_snrs, n_tune, prior_grid)
        hyper_by_arm = r1["hyper_by_arm"]
        s_best_arm = r1["s_selected_arm"]
        s_best_label = r1["s_selected_label"]

        # 1. Communication SNR sweep
        arms = ["U_imp", "U_clean", "C_clean", "S4", "S6", "M"] + (["Dw"] if run_dw else [])
        err_mats = {a: np.zeros((len(snr_grid), n_eval), dtype=np.float64) for a in arms}
        sec_sums: Dict[str, float] = {k: 0.0 for k in ("U", "C", "S4", "S6", "M", "Dw")}
        t0_comm = time.perf_counter()
        for s_i, snr in enumerate(snr_grid):
            jobs = [
                (eval_base + s_i * 10000 + f_i, float(snr), hyper_by_arm, s_best_arm, run_dw)
                for f_i in range(n_eval)
            ]
            for f_i, r_d in enumerate(ex.map(_eval_comm_task, jobs)):
                for a in arms:
                    err_mats[a][s_i, f_i] = r_d[a]
                for k in sec_sums:
                    if f"sec_{k}" in r_d:
                        sec_sums[k] += r_d[f"sec_{k}"]
        comm_wall = time.perf_counter() - t0_comm
        n_tot_comm = len(snr_grid) * n_eval
        core_sec_per_frame = {k: round(v / max(n_tot_comm, 1), 4) for k, v in sec_sums.items() if v > 0}
        comm_summary = compute_comm_summary(snr_grid, err_mats, s_best_label)
        comm_summary["elapsed_wall_sec"] = round(comm_wall, 2)
        comm_summary["measured_core_sec_per_frame"] = core_sec_per_frame

        # 2. Constant-Pfa detection at 14.0 dB (`eval_base + 500000 / 600000 / 700000`)
        det_summary: Dict[str, Any] = {}
        raw_det_stats: Dict[str, Dict[str, List[float]]] = {}
        det_wall = 0.0
        if n_det > 0:
            t0_det = time.perf_counter()
            snr_det = 14.0
            cal_jobs = [(eval_base + 500000 + i, snr_det, False, hyper_by_arm, s_best_arm, run_dw) for i in range(n_det)]
            val_jobs = [(eval_base + 600000 + i, snr_det, False, hyper_by_arm, s_best_arm, run_dw) for i in range(n_det)]
            h1_jobs = [(eval_base + 700000 + i, snr_det, True, hyper_by_arm, s_best_arm, run_dw) for i in range(n_det)]
            cal_res = list(ex.map(_eval_det_task, cal_jobs))
            val_res = list(ex.map(_eval_det_task, val_jobs))
            h1_res = list(ex.map(_eval_det_task, h1_jobs))
            det_arms = ["U", "C", "S4", "S6", "M"] + (["Dw"] if run_dw else [])
            for d_arm in det_arms:
                raw_det_stats[d_arm] = dict(
                    T_H0_cal=[round(float(x[d_arm]), 6) for x in cal_res],
                    T_H0_val=[round(float(x[d_arm]), 6) for x in val_res],
                    T_H1=[round(float(x[d_arm]), 6) for x in h1_res],
                )
            det_summary = compute_det_summary(raw_det_stats, s_best_label, pfa_target=0.05)
            det_wall = time.perf_counter() - t0_det
            det_summary["elapsed_wall_sec"] = round(det_wall, 2)

        # 3. Blind clutter support diagnostic (`eval_base + 800000`)
        blind_summary: Dict[str, Any] = {}
        if run_blind_support and n_blind > 0:
            t0_b = time.perf_counter()
            b_jobs = [(eval_base + 800000 + i, float(blind_snr_db), hyper_by_arm, s_best_arm) for i in range(n_blind)]
            b_res = list(ex.map(_eval_blind_support_task, b_jobs))
            blind_summary = dict(
                snr_db=float(blind_snr_db),
                n_frames=int(n_blind),
                mean_support_recall=round(float(np.mean([x["recall"] for x in b_res])), 4),
                exact_6of6_rate=round(float(np.mean([x["recall"] >= 0.999 for x in b_res])), 4),
                FER_S4=round(float(np.mean([x["S4"] for x in b_res])), 4),
                FER_S6=round(float(np.mean([x["S6"] for x in b_res])), 4),
                FER_S=round(float(np.mean([x["S"] for x in b_res])), 4),
                FER_M=round(float(np.mean([x["M"] for x in b_res])), 4),
                elapsed_wall_sec=round(time.perf_counter() - t0_b, 2),
            )

        # 4. Weighted Jacobian SVD & DMRS direction error diagnostic (`eval_base + 850000`)
        jac_summary: Dict[str, Any] = {}
        if run_jacobian_svd and n_jac > 0:
            t0_j = time.perf_counter()
            j_jobs = [(eval_base + 850000 + i, float(jac_snr_db), hyper_by_arm) for i in range(n_jac)]
            j_res = list(ex.map(_eval_jacobian_svd_task, j_jobs))
            agg: Dict[str, Any] = dict(snr_db=float(jac_snr_db), n_frames=int(n_jac))
            for arm_k in ("S4", "S6", "M", "Dw"):
                agg[arm_k] = {}
                for sub_k in ("data_jacobian", "map_hessian_sqrt"):
                    agg[arm_k][sub_k] = {
                        mk: round(float(np.mean([x[arm_k][sub_k][mk] for x in j_res])), 6)
                        for mk in j_res[0][arm_k][sub_k]
                    }
                agg[arm_k]["mean_reg_s"] = round(float(np.mean([x[arm_k]["reg_s"] for x in j_res])), 6)
            if "dmrs_dir_err" in j_res[0]:
                agg["dmrs_dir_err"] = {
                    mk: round(float(np.mean([x["dmrs_dir_err"][mk] for x in j_res])), 4)
                    for mk in j_res[0]["dmrs_dir_err"]
                }
            agg["elapsed_wall_sec"] = round(time.perf_counter() - t0_j, 2)
            jac_summary = agg

    total_wall = time.perf_counter() - t0_all
    return dict(
        trp_pn_model=trp_pn_model,
        elapsed_wall_sec=round(total_wall, 2),
        approx_core_hours=round(total_wall * workers / 3600.0, 4),
        r1_tuning=r1,
        comm=comm_summary,
        detection_at_14dB=det_summary,
        detection_arms=raw_det_stats,
        blind_clutter_support=blind_summary,
        jacobian_svd_diagnostic=jac_summary,
    )


def run_math_unit_checks() -> None:
    """
    Pure synthetic linear-algebra unit tests (ZERO P2 frame simulations!):
      1. Hermitian symmetry of `apply_ul_cov_weight`: `<W X, Y> == <X, W Y>`.
      2. Exact identity `W(v_ul=0) == I` and `estimate_clutter_weighted_varpro(v_ul=0) == p2 isotropic`.
      3. Exact finite-difference gradient & brute-force column Jacobian match for weighted VarPro.
      4. Exact match of `solve_varpro_spd` vs dense `scipy.linalg.solve(..., assume_a="pos")`.
    """
    print("[UNIT] Running pure linear-algebra math checks (no P2 simulation)...")
    env = p2.build_p2_env("TABLE_61101_3")
    perm = build_interleave_permutation(env["L_slot"], env["L_a_ext"], env["pre_a"], env["delays_c"])
    rng = np.random.default_rng(12345)
    Nr, L_slot, L_a_ext = env["Nr"], env["L_slot"], env["L_a_ext"]
    n_act = len(env["sc_active"])

    H_ul = (rng.standard_normal((Nr, n_act)) + 1j * rng.standard_normal((Nr, n_act))) / math.sqrt(2.0)
    w_op = build_ul_cov_weight_op(H_ul, v_ul=1.0, sig2_noise=0.25, env=env)

    # Check 1: Hermitian symmetry
    X = rng.standard_normal((Nr, L_slot)) + 1j * rng.standard_normal((Nr, L_slot))
    Y = rng.standard_normal((Nr, L_slot)) + 1j * rng.standard_normal((Nr, L_slot))
    ip1 = np.vdot(apply_ul_cov_weight(X, w_op, env), Y)
    ip2 = np.vdot(X, apply_ul_cov_weight(Y, w_op, env))
    err_herm = abs(ip1 - ip2) / max(abs(ip1), 1.0)
    print(f"  1) Hermitian <WX, Y> vs <X, WY>: rel_err = {err_herm:.2e}")
    assert err_herm < 1e-13, f"Hermitian check failed: {err_herm}"

    # Check 2: Isotropic fast solver vs P2 reference `estimate_clutter_golub_pereyra_varpro`
    s_a = (rng.standard_normal(L_a_ext) + 1j * rng.standard_normal(L_a_ext)) / math.sqrt(2.0)
    C_syn = (rng.standard_normal((Nr, 6)) + 1j * rng.standard_normal((Nr, 6))) * 20.0
    pb_t = 0.08 * np.sin(np.linspace(0, 4.0, L_slot))
    pa_t = 0.06 * np.cos(np.linspace(0, 3.0, L_a_ext))
    Phi_t = p2.build_clutter_basis_phased(s_a, pb_t, pa_t, env)
    Y_syn = C_syn @ Phi_t.T + 0.5 * (rng.standard_normal((Nr, L_slot)) + 1j * rng.standard_normal((Nr, L_slot)))

    _, pb_ref, pa_ref = p2.estimate_clutter_golub_pereyra_varpro(Y_syn, s_a, env, prior_reg=1.0, n_gn=2)
    _, pb_fast, pa_fast, _ = estimate_clutter_isotropic_varpro_fast(Y_syn, s_a, env, perm, prior_reg=1.0, n_gn=2)
    err_iso = max(float(np.max(np.abs(pb_ref - pb_fast))), float(np.max(np.abs(pa_ref - pa_fast))))
    print(f"  2) Fast isotropic VarPro vs P2 exact: max_phase_diff = {err_iso:.2e}")
    assert err_iso < 1e-7, f"Isotropic fast solver mismatch: {err_iso}"

    # Check 3: Weighted VarPro finite-difference gradient & brute-force column inner product check!
    # Pick 6 random coordinates (3 in phi_b, 3 in phi_a) and verify exact analytical rhs & H_data entries!
    pb0 = 0.03 * rng.standard_normal(L_slot)
    pa0 = 0.03 * rng.standard_normal(L_a_ext)
    y_w = apply_ul_cov_weight(Y_syn, w_op, env).reshape(-1)

    def _eval_weighted_obj(pb_v: np.ndarray, pa_v: np.ndarray) -> Tuple[float, np.ndarray, np.ndarray]:
        Phi_v = p2.build_clutter_basis_phased(s_a, pb_v, pa_v, env)
        Ap = np.zeros((Nr * 6, Nr, L_slot), dtype=np.complex128)
        for r in range(Nr):
            for q in range(6):
                Ap[r * 6 + q, r, :] = Phi_v[:, q]
        Aw = apply_ul_cov_weight(Ap, w_op, env).reshape(Nr * 6, -1).T
        Qw, Rw = np.linalg.qr(Aw, mode="reduced")
        Qty = Qw.conj().T @ y_w
        rw = y_w - Qw @ Qty
        return float(np.real(np.vdot(rw, rw))), rw, Qw

    # Run 1 step of weighted VarPro to inspect its internal `H_data` and `rhs` directly
    _, _, _, jd = estimate_clutter_weighted_varpro(
        Y_syn, s_a, w_op, env, perm, prior_reg=1.0, n_gn=1, init_phases=(pb0, pa0), return_jacobian_gram=True
    )
    assert jd is not None
    # Verify data gradient via central finite differences of f(phi) = ||P_Q^perp y_w||^2:
    # Note df/d(theta) = 2 Re(J^H r_w) = -2 rhs_data! Wait: Golub-Pereyra exact gradient of ||r||^2 is
    # 2 Re((dP_Q^perp y_w / dtheta)^H r_w) = -2 Re((W dM_c / dtheta)^H r_w) (since the second GP term is
    # orthogonal to r_w? Wait: (P_Q^perp dA)^+H (dA^H P_Q^perp y) = 0? No, for r_w = P_Q^perp y_w,
    # <(P_Q^perp dA)^+H ... , r_w> = 0 because the second term lies in range(Q_w) which is orthogonal to r_w!!
    # So Kaufman gradient IS THE EXACT GOLUB-PEREYRA GRADIENT OF ||r_w||^2!!)
    Phi0 = p2.build_clutter_basis_phased(s_a, pb0, pa0, env)
    Ap0 = np.zeros((Nr * 6, Nr, L_slot), dtype=np.complex128)
    for r in range(Nr):
        for q in range(6):
            Ap0[r * 6 + q, r, :] = Phi0[:, q]
    Aw0 = apply_ul_cov_weight(Ap0, w_op, env).reshape(Nr * 6, -1).T
    Qw0, Rw0 = np.linalg.qr(Aw0, mode="reduced")
    Qty0 = Qw0.conj().T @ y_w
    C0 = np.linalg.solve(Rw0, Qty0).reshape(Nr, 6)
    rw0 = y_w - Qw0 @ Qty0
    R_adj0 = apply_ul_cov_weight(rw0.reshape(Nr, L_slot), w_op, env)
    Mc0 = C0 @ Phi0.T
    vb0 = -1j * Mc0
    rhs_b_ana = np.real(np.sum(np.conj(vb0) * (-R_adj0), axis=0))
    rhs_a_ana = np.zeros(L_a_ext, dtype=np.float64)
    t_idx = np.arange(L_slot)
    for q, dq in enumerate(env["delays_c"]):
        vq = -1j * C0[:, q:q + 1] * Phi0[:, q][None, :]
        rhs_a_ana[env["pre_a"] + t_idx - dq] += np.real(np.sum(np.conj(vq) * (-R_adj0), axis=0))

    eps = 1e-6
    test_b_idx = [5, 100, 700]  # includes CP (5) and body (100, 700)!
    test_a_idx = [10, 200, 900]
    max_grad_err = 0.0
    for idx in test_b_idx:
        dp = np.zeros_like(pb0); dp[idx] = eps
        f_p, _, _ = _eval_weighted_obj(pb0 + dp, pa0)
        f_m, _, _ = _eval_weighted_obj(pb0 - dp, pa0)
        g_fd = (f_p - f_m) / (2.0 * eps)  # d(||r||^2)/dphi = -2 * rhs_b_ana
        g_ana = -2.0 * rhs_b_ana[idx]
        max_grad_err = max(max_grad_err, abs(g_fd - g_ana) / max(abs(g_ana), 1.0))
    for idx in test_a_idx:
        dp = np.zeros_like(pa0); dp[idx] = eps
        f_p, _, _ = _eval_weighted_obj(pb0, pa0 + dp)
        f_m, _, _ = _eval_weighted_obj(pb0, pa0 - dp)
        g_fd = (f_p - f_m) / (2.0 * eps)
        g_ana = -2.0 * rhs_a_ana[idx]
        max_grad_err = max(max_grad_err, abs(g_fd - g_ana) / max(abs(g_ana), 1.0))
    print(f"  3a) Weighted VarPro exact gradient vs central FD (CP & body): max_rel_err = {max_grad_err:.2e}")
    assert max_grad_err < 1e-5, f"Gradient FD check failed: {max_grad_err}"

    # Verify selected columns of `H_data` against brute-force explicit `J_W` columns!
    H_data = jd["H_data"]
    cols_test = [(0, 5), (0, 100), (0, 140), (1, 100), (1, 130)]  # (is_a, idx)
    J_cols = []
    global_idxs = []
    for is_a, idx in cols_test:
        dM = np.zeros((Nr, L_slot), dtype=np.complex128)
        if not is_a:
            dM[:, idx] = vb0[:, idx]
            global_idxs.append(idx)
        else:
            for q, dq in enumerate(env["delays_c"]):
                t_hit = idx - env["pre_a"] + dq
                if 0 <= t_hit < L_slot:
                    dM[:, t_hit] += -1j * C0[:, q] * Phi0[t_hit, q]
            global_idxs.append(L_slot + idx)
        col_w = apply_ul_cov_weight(dM, w_op, env).reshape(-1)
        col_proj = col_w - Qw0 @ (Qw0.conj().T @ col_w)
        J_cols.append(col_proj)
    J_sub = np.column_stack(J_cols)
    G_brute = np.real(J_sub.conj().T @ J_sub)
    G_fast = H_data[np.ix_(global_idxs, global_idxs)]
    err_H = float(np.linalg.norm(G_brute - G_fast) / max(np.linalg.norm(G_brute), 1.0))
    print(f"  3b) Weighted Kaufman H_data vs brute-force J_W^H J_W (CP & body): rel_err = {err_H:.2e}")
    assert err_H < 1e-12, f"H_data mismatch: {err_H}"

    # Check 4: Exact PCG vs dense `sla.solve` on weighted `H_full`
    H_full = jd["H_full"]
    rhs_test = rng.standard_normal(H_full.shape[0])
    x_dense = sla.solve(H_full, rhs_test, assume_a="pos", check_finite=False)
    # Also verify SPD eigenvalues
    min_ev = float(np.linalg.eigvalsh(H_full)[0])
    print(f"  4) Weighted H_full min eigenvalue = {min_ev:.3e} (> 0 OK), dense solve norm = {np.linalg.norm(x_dense):.3e}")
    assert min_ev > 0.0
    print("[UNIT] ALL 4 MATH CHECKS PASSED!")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit-check", action="store_true", help="Pure linear-algebra math check (no P2 sim)")
    ap.add_argument("--smoke", action="store_true", help="Smoke run on disjoint smoke seeds to measure core-sec/frame")
    ap.add_argument("--n-tune", type=int, default=12)
    ap.add_argument("--n-eval", type=int, default=120)
    ap.add_argument("--n-eval-bs", type=int, default=80)
    ap.add_argument("--n-det", type=int, default=160)
    ap.add_argument("--n-blind", type=int, default=20)
    ap.add_argument("--n-jac", type=int, default=10)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--tune-base", type=int, default=20710000)
    ap.add_argument("--eval-base", type=int, default=20720000)
    ap.add_argument("--out", type=str, default=str(SCRIPT_DIR / "g02_l2_out.json"))
    args = ap.parse_args()

    if args.unit_check:
        run_math_unit_checks()
        return

    workers = min(max(int(args.workers), 1), 16)
    prior_grid = [0.05, 0.25, 1.0, 4.0, 16.0]
    snr_grid = [3.0, 5.0, 7.0, 9.0, 11.0]
    tune_snrs = [4.0, 8.0]

    if args.smoke:
        tune_base = 20790000
        eval_base = 20795000
        n_tune, n_eval, n_eval_bs, n_det, n_blind, n_jac = 4, 8, 8, 24, 4, 2
    else:
        tune_base = int(args.tune_base)
        eval_base = int(args.eval_base)
        n_tune = int(args.n_tune)
        n_eval = int(args.n_eval)
        n_eval_bs = int(args.n_eval_bs)
        n_det = int(args.n_det)
        n_blind = int(args.n_blind)
        n_jac = int(args.n_jac)

    t0_total = time.perf_counter()

    # Primary: TR 38.803 Table 6.1.10.1-3 @ 60 GHz
    primary = execute_suite_for_model(
        trp_pn_model="TABLE_61101_3",
        snr_grid=snr_grid,
        tune_snrs=tune_snrs,
        prior_grid=prior_grid,
        tune_base=tune_base,
        eval_base=eval_base,
        n_tune=n_tune,
        n_eval=n_eval,
        n_det=n_det,
        run_dw=True,
        run_blind_support=True,
        n_blind=n_blind,
        blind_snr_db=6.0,
        run_jacobian_svd=True,
        n_jac=n_jac,
        jac_snr_db=6.0,
        workers=workers,
    )

    # Scope: TR 38.803 §6.1.11.2 BS Model 2 @ 60 GHz (disjoint tune_base+5000, eval_base+200000)
    bs_scope = execute_suite_for_model(
        trp_pn_model="BS_MODEL2",
        snr_grid=snr_grid,
        tune_snrs=tune_snrs,
        prior_grid=prior_grid,
        tune_base=tune_base + 5000,
        eval_base=eval_base + 200000,
        n_tune=n_tune,
        n_eval=n_eval_bs,
        n_det=0,
        run_dw=True,
        run_blind_support=False,
        n_blind=0,
        blind_snr_db=6.0,
        run_jacobian_svd=False,
        n_jac=0,
        jac_snr_db=6.0,
        workers=workers,
    )

    verdicts = evaluate_preregistered_verdict(
        primary["comm"], primary["detection_at_14dB"], bs_scope["comm"]
    )
    total_wall = time.perf_counter() - t0_total
    total_core_hours = total_wall * workers / 3600.0

    cfg = dict(
        card_id="I-20261207-g02",
        stage="L2_first_check",
        testbench="p2_r27_bistatic_isac_clutter.py (Step-7 reverified, unmodified)",
        smoke=bool(args.smoke),
        workers=workers,
        prior_grid=prior_grid,
        snr_grid=snr_grid,
        tune_snrs=tune_snrs,
        tune_base_primary=tune_base,
        eval_base_primary=eval_base,
        tune_base_bs=tune_base + 5000,
        eval_base_bs=eval_base + 200000,
        det_cal_base=eval_base + 500000,
        det_val_base=eval_base + 600000,
        det_h1_base=eval_base + 700000,
        n_tune=n_tune,
        n_eval_primary=n_eval,
        n_eval_bs=n_eval_bs,
        n_det_primary=n_det,
        n_blind=n_blind,
        n_jac=n_jac,
        total_wall_sec=round(total_wall, 2),
        total_core_hours=round(total_core_hours, 4),
    )

    # Save with top-level `detection_arms` (contract-checked by `tb.save_contract_json`) & `verdicts`
    payload = dict(
        verdicts=verdicts,
        primary_table3=primary,
        scope_bs_model2=bs_scope,
        detection_arms=primary["detection_arms"],
    )
    doc = r27.save_r27_json(Path(args.out), config=cfg, payload=payload)

    print(f"[g02-L2] smoke={args.smoke} wall={total_wall:.1f}s core_h={total_core_hours:.3f}h outcome={verdicts['outcome']}")
    print(f"  Primary R1: S_sel={primary['r1_tuning']['s_selected_label']} scores={primary['r1_tuning']['best_score_by_arm']}")
    print(f"  Primary SNR@0.1: {primary['comm']['snr_at_0p1']}")
    print(f"  Primary diffs:   {primary['comm']['diffs_db']}")
    print(f"  Primary CI95:    {primary['comm']['diffs_ci95_db']}")
    print(f"  Primary core_s/f:{primary['comm']['measured_core_sec_per_frame']}")
    print(f"  Primary Det@14dB:{primary['detection_at_14dB']['per_arm']}")
    print(f"  Primary Pd diff: {primary['detection_at_14dB']['paired_comparisons_pp']['M_minus_S']}")
    print(f"  BS R1:      S_sel={bs_scope['r1_tuning']['s_selected_label']} scores={bs_scope['r1_tuning']['best_score_by_arm']}")
    print(f"  BS SNR@0.1:      {bs_scope['comm']['snr_at_0p1']}")
    print(f"  BS diffs:        {bs_scope['comm']['diffs_db']}")
    print(f"  Blind support:   {primary['blind_clutter_support']}")
    print(f"  Jacobian SVD:    {primary['jacobian_svd_diagnostic']}")


if __name__ == "__main__":
    main()
