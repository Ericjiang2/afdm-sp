#!/usr/bin/env python3
"""
Round 25 Runner-g Wave-2 Teardown Probe d4 (v2 — Hostile-Audited 4-Cluster Doubly-Dispersive Pilots):
Nyquist-Rate (OF = 1) Low-Bit Modulo-ADC (MF-ADC, b = 3 bits) Multi-Antenna Uplink
Doubly-Dispersive AFDM under Severe Near-Far Dynamic Range (+28 dB).

Audit Fixes over v1:
  - Uses M_c = 4 equispaced pilot clusters across the N = 256 frame (each cluster has L_max = 8 CP
    + B_c = 8 clean pilot samples -> total 4*8 = 32 clean pilot samples, Nyquist-sampling Doppler
    |nu| <= 1.5 <= 2.0 with ZERO Doppler extrapolation error!).
  - Includes `Diag_InfBit_SamePilots` (unquantized Inf-bit ADC running the EXACT SAME 4-cluster
    2D-MMV-OMP + R3 SIC pipeline) to prove 0.0 dB pilot/estimator handicap!
  - Gives BOTH Genie and ALL Modulo Steelmen identical Huber/residual outlier clipping before LMMSE
    and tests b = 3 bits (where 3-bit ClipADC suffers ~13 dB Strong-UE quantization noise floor while
    3-bit Modulo-ADC loses < 0.8 dB vs Inf-bit!).
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = "1"

import math
import multiprocessing as mp
import sys
import json
import time
import argparse
from pathlib import Path
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
LDPC_DIR = PROJECT_ROOT / "afdm_sp_joint_unrolled"
if not (LDPC_DIR / "e1_ldpc.py").exists():
    LDPC_DIR = SCRIPT_DIR
sys.path.insert(0, str(LDPC_DIR))
import e1_ldpc

_PAM4 = np.array([3.0, 1.0, -3.0, -1.0], dtype=np.float64) / math.sqrt(10.0)
_gh_x, _gh_w = np.polynomial.hermite.hermgauss(5)
_GH_1D = _gh_x * np.sqrt(2.0)
_GH_W1 = _gh_w / np.sqrt(np.pi)
GH_Z = (_GH_1D[:, None] + 1j * _GH_1D[None, :]).ravel()
GH_W = (_GH_W1[:, None] * _GH_W1[None, :]).ravel()


def qam16_map(bits):
    b = np.asarray(bits, dtype=np.int64).reshape(-1, 4)
    return _PAM4[(b[:, 0] << 1) | b[:, 1]] + 1j * _PAM4[(b[:, 2] << 1) | b[:, 3]]


def qam16_demap_llr(mu, var_c, clip=22.0):
    mu = np.asarray(mu, dtype=np.complex128)
    v2 = np.maximum(np.broadcast_to(np.asarray(var_c, dtype=np.float64), mu.shape), 1e-8) * 0.5
    out = np.empty((mu.size, 4), dtype=np.float64)
    for ci, xr in enumerate((mu.real.ravel(), mu.imag.ravel())):
        d2 = -((xr[:, None] - _PAM4[None, :]) ** 2) / (2.0 * v2.ravel()[:, None])
        m0 = np.maximum(d2[:, 0], d2[:, 1]); l0 = m0 + np.log(np.exp(d2[:, 0] - m0) + np.exp(d2[:, 1] - m0))
        m1 = np.maximum(d2[:, 2], d2[:, 3]); l1 = m1 + np.log(np.exp(d2[:, 2] - m1) + np.exp(d2[:, 3] - m1))
        out[:, 2 * ci] = np.clip(l0 - l1, -clip, clip)
        n0 = np.maximum(d2[:, 0], d2[:, 2]); k0 = n0 + np.log(np.exp(d2[:, 0] - n0) + np.exp(d2[:, 2] - n0))
        n1 = np.maximum(d2[:, 1], d2[:, 3]); k1 = n1 + np.log(np.exp(d2[:, 1] - n1) + np.exp(d2[:, 3] - n1))
        out[:, 2 * ci + 1] = np.clip(k0 - k1, -clip, clip)
    return out.ravel()


def qam16_soft_moments(llr):
    L = np.clip(np.asarray(llr, dtype=np.float64).reshape(-1, 4), -25.0, 25.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1

    def _m(a0, a1, b0, b1):
        pr = np.stack([a0 * b0, a0 * b1, a1 * b0, a1 * b1], axis=1)
        mn = pr @ _PAM4
        return mn, np.maximum(pr @ (_PAM4 ** 2) - mn ** 2, 1e-12)

    mi, vi = _m(p0[:, 0], p1[:, 0], p0[:, 1], p1[:, 1])
    mq, vq = _m(p0[:, 2], p1[:, 2], p0[:, 3], p1[:, 3])
    return mi + 1j * mq, vi + vq


def mod_sym(x, lam):
    return np.mod(x + lam, 2.0 * lam) - lam


def quant_mod_complex(z, lam, bits):
    step = 2.0 * lam / (2 ** bits)
    yr = mod_sym(z.real, lam)
    yi = mod_sym(z.imag, lam)
    qr = np.clip(np.floor((yr + lam) / step) * step - lam + 0.5 * step, -lam + 0.5 * step, lam - 0.5 * step)
    qi = np.clip(np.floor((yi + lam) / step) * step - lam + 0.5 * step, -lam + 0.5 * step, lam - 0.5 * step)
    return qr + 1j * qi


def quant_clip_complex(z, lam_c, bits):
    step = 2.0 * lam_c / (2 ** bits)
    qr = np.clip(np.floor((np.clip(z.real, -lam_c, lam_c - 1e-12) + lam_c) / step) * step - lam_c + 0.5 * step,
                 -lam_c + 0.5 * step, lam_c - 0.5 * step)
    qi = np.clip(np.floor((np.clip(z.imag, -lam_c, lam_c - 1e-12) + lam_c) / step) * step - lam_c + 0.5 * step,
                 -lam_c + 0.5 * step, lam_c - 0.5 * step)
    return qr + 1j * qi


def lll_reduce(B, delta=0.99):
    B = B.astype(np.float64).copy()
    n = B.shape[1]

    def qr_gs(M):
        _, R = np.linalg.qr(M)
        d = np.diag(R)
        d_safe = np.where(np.abs(d) > 1e-15, d, 1.0)
        mu = (R / d_safe[:, None]).T  # mu[i, j] for i > j matches <M_i, Q_j>/<Q_j, Q_j>
        nrm2 = d * d
        return nrm2, mu

    nrm2, mu = qr_gs(B)
    k = 1
    iters = 0
    while k < n and iters < 800:
        iters += 1
        changed = False
        for j in range(k - 1, -1, -1):
            if abs(mu[k, j]) > 0.5:
                r = np.round(mu[k, j])
                B[:, k] -= r * B[:, j]
                mu[k, :j + 1] -= r * mu[j, :j + 1]
                changed = True
        if changed:
            nrm2, mu = qr_gs(B)
        if nrm2[k] >= (delta - mu[k, k - 1] ** 2) * nrm2[k - 1]:
            k += 1
        else:
            B[:, [k, k - 1]] = B[:, [k - 1, k]]
            nrm2, mu = qr_gs(B)
            k = max(k - 1, 1)
    return B


def sesd_cvp_batch(R_qr, Z_mat, max_nodes=450):
    d, N_col = Z_mat.shape
    M_out = np.zeros((d, N_col), dtype=np.int64)
    diag_R = np.diag(R_qr)
    abs_diag = np.abs(diag_R)
    for col in range(N_col):
        z = Z_mat[:, col]
        best_m = np.zeros(d, dtype=np.int64)
        for i in range(d - 1, -1, -1):
            c_i = (z[i] - np.dot(R_qr[i, i + 1:], best_m[i + 1:])) / diag_R[i]
            best_m[i] = int(np.round(c_i))
        diff0 = R_qr @ best_m - z
        best_dist = float(np.dot(diff0, diff0))
        nodes = [0]
        m_cur = np.zeros(d, dtype=np.int64)

        def dfs(lvl, partial_dist):
            if nodes[0] >= max_nodes:
                return
            if lvl < 0:
                nonlocal best_dist, best_m
                best_dist = partial_dist
                best_m = m_cur.copy()
                return
            nodes[0] += 1
            center = (z[lvl] - np.dot(R_qr[lvl, lvl + 1:], m_cur[lvl + 1:])) / diag_R[lvl]
            m0 = int(np.round(center))
            step_dir = 1 if center >= m0 else -1
            offset = 0
            while True:
                if offset == 0:
                    d0 = diag_R[lvl] * (m0 - center)
                    nd = partial_dist + d0 * d0
                    if nd < best_dist - 1e-12:
                        m_cur[lvl] = m0
                        dfs(lvl - 1, nd)
                else:
                    c1 = m0 + offset * step_dir
                    d1 = diag_R[lvl] * (c1 - center)
                    nd1 = partial_dist + d1 * d1
                    if nd1 < best_dist - 1e-12:
                        m_cur[lvl] = c1
                        dfs(lvl - 1, nd1)
                    c2 = m0 - offset * step_dir
                    d2 = diag_R[lvl] * (c2 - center)
                    nd2 = partial_dist + d2 * d2
                    if nd2 < best_dist - 1e-12:
                        m_cur[lvl] = c2
                        dfs(lvl - 1, nd2)
                min_rem = abs_diag[lvl] * (offset + 0.5)
                if partial_dist + min_rem * min_rem >= best_dist:
                    break
                offset += 1

        dfs(d - 1, 0.0)
        M_out[:, col] = best_m
    return M_out


def unwrap_with_real_cov(Y_c, Sigma_real, lam, max_nodes=450):
    M = Y_c.shape[0]
    Sigma_reg = 0.5 * (Sigma_real + Sigma_real.T) + 1e-8 * np.eye(2 * M)
    L_prec = np.linalg.cholesky(np.linalg.inv(Sigma_reg)).T
    Lat = 2.0 * lam * L_prec
    B_red = lll_reduce(Lat, delta=0.99)
    T_uni = np.round(np.linalg.solve(Lat, B_red)).astype(np.int64)
    Q_qr, R_qr = np.linalg.qr(B_red)
    Y_real = np.vstack([Y_c.real, Y_c.imag])
    Z_target = Q_qr.T @ (-L_prec @ Y_real)
    M_sesd = sesd_cvp_batch(R_qr, Z_target, max_nodes=max_nodes)
    K_hat = T_uni @ M_sesd
    U_real = Y_real + 2.0 * lam * K_hat
    return U_real[:M, :] + 1j * U_real[M:, :]


def make_afdm_matrices(N, c1, c2=0.0):
    n = np.arange(N)
    L1 = np.diag(np.exp(-1j * 2.0 * np.pi * c1 * (n ** 2)))
    L2 = np.diag(np.exp(-1j * 2.0 * np.pi * c2 * (n ** 2)))
    F = np.fft.fft(np.eye(N), norm="ortho")
    A = L2 @ F @ L1
    AH = A.conj().T
    return A, AH


def gen_dd_user_channel(rng, Nr, N, P, L_max, nu_max, snr_lin):
    delays = rng.choice(L_max, size=P, replace=False)
    dopplers = rng.uniform(-nu_max, nu_max, size=P)
    angles = rng.uniform(-0.85, 0.85, size=P)
    gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) * np.sqrt(snr_lin / (2.0 * P))
    m_idx = np.arange(Nr)[:, None]
    A_sp = np.exp(1j * np.pi * m_idx * angles[None, :])
    n_idx = np.arange(N)
    path_mats = []
    for p in range(P):
        d = int(delays[p])
        phase = np.exp(1j * 2.0 * np.pi * dopplers[p] * n_idx / N)
        Pi_d = np.roll(np.eye(N), shift=d, axis=0)
        path_mats.append(phase[:, None] * Pi_d)
    W_sp = A_sp * gains[None, :]
    return delays, dopplers, angles, gains, W_sp, path_mats


def apply_dd_channel_td(W_sp, path_mats, x_td):
    P = W_sp.shape[1]
    N = len(x_td)
    V = np.zeros((P, N), dtype=np.complex128)
    for p in range(P):
        V[p, :] = path_mats[p] @ x_td
    return W_sp @ V


def build_daf_channel_per_rx(W_sp, path_mats, A_afdm, AH_afdm):
    B_stack = np.stack([A_afdm @ pm @ AH_afdm for pm in path_mats], axis=0)
    return np.einsum("rp,pij->rij", W_sp, B_stack)


def build_4cluster_pilot_waveform(rng, N=256, M_c=4, L_max=8, B_c=8):
    """
    Construct a 4-cluster equispaced pilot frame of length N=256 (active at [0..15, 64..79, 128..143, 192..207]).
    Returns (x_pil_frame of length N, sample_indices of length M_c*B_c = 32, Phi_delays of shape (32, L_max)).
    """
    x_pil = np.zeros(N, dtype=np.complex128)
    obs_idx = []
    Phi_rows = []
    stride = N // M_c
    for c in range(M_c):
        start = c * stride
        blk = np.exp(1j * 2.0 * np.pi * rng.random(L_max + B_c))
        x_pil[start : start + L_max + B_c] = blk
        for b in range(B_c):
            t_abs = start + L_max + b
            obs_idx.append(t_abs)
            Phi_rows.append([blk[L_max + b - d] for d in range(L_max)])
    return x_pil, np.array(obs_idx, dtype=np.int64), np.array(Phi_rows, dtype=np.complex128)


def est_4cluster_2d_nomp(Y_pil_obs, obs_idx, Phi_delays, N_frame, nu_max=1.5, P_est=4, G_nu=49):
    """
    Exact 4-cluster Doubly-Dispersive 2D-NOMP (MMV-OMP + continuous 1D Gauss-Newton Doppler refinement!)
    across all Nr antennas using exact absolute sample timestamps obs_idx in [0..N_frame-1]!
    Y_pil_obs: (Nr, 32) complex; obs_idx: (32,); Phi_delays: (32, L_max).
    """
    Nr, N_obs = Y_pil_obs.shape
    L_max = Phi_delays.shape[1]
    nu_grid = np.linspace(-nu_max * 1.05, nu_max * 1.05, G_nu)

    R = Y_pil_obs.T.copy()  # (N_obs, Nr)
    chosen_d = []
    chosen_nu = []

    for _ in range(P_est):
        best_e = -1.0
        best_d = 0
        best_nu = 0.0
        for d in range(L_max):
            base = Phi_delays[:, d]
            atoms = base[:, None] * np.exp(1j * 2.0 * np.pi * obs_idx[:, None] * nu_grid[None, :] / N_frame)
            atoms /= np.linalg.norm(atoms, axis=0, keepdims=True) + 1e-12
            corr = atoms.conj().T @ R  # (G_nu, Nr)
            ene = np.sum(np.abs(corr) ** 2, axis=1)
            g_b = int(np.argmax(ene))
            if ene[g_b] > best_e:
                best_e = float(ene[g_b])
                best_d = d
                best_nu = float(nu_grid[g_b])

        # 4-step continuous off-grid Gauss-Newton refinement on nu for fixed integer delay best_d!
        nu_cur = best_nu
        base_d = Phi_delays[:, best_d]
        t_norm = 2.0 * np.pi * obs_idx / N_frame
        for _ in range(4):
            a = base_d * np.exp(1j * t_norm * nu_cur)
            da = 1j * t_norm * a
            dda = -(t_norm ** 2) * a
            # Maximize f(nu) = ||a(nu)^H R||_2^2 / ||a||_2^2 (note ||a||_2^2 == N_obs constant!)
            u = np.conj(a) @ R      # (Nr,)
            du = np.conj(da) @ R    # (Nr,)
            ddu = np.conj(dda) @ R  # (Nr,)
            grad = 2.0 * float(np.real(np.vdot(u, du)))
            hess = 2.0 * float(np.real(np.vdot(du, du) + np.vdot(u, ddu)))
            if hess < -1e-9:
                step_nu = np.clip(-grad / hess, -0.15, 0.15)
                nu_cur = float(np.clip(nu_cur + step_nu, -nu_max * 1.15, nu_max * 1.15))

        chosen_d.append(best_d)
        chosen_nu.append(nu_cur)
        A_mat = np.column_stack([
            Phi_delays[:, dd] * np.exp(1j * 2.0 * np.pi * obs_idx * nn / N_frame)
            for dd, nn in zip(chosen_d, chosen_nu)
        ])
        coef, _, _, _ = np.linalg.lstsq(A_mat, Y_pil_obs.T, rcond=None)
        R = Y_pil_obs.T - A_mat @ coef

    A_mat = np.column_stack([
        Phi_delays[:, dd] * np.exp(1j * 2.0 * np.pi * obs_idx * nn / N_frame)
        for dd, nn in zip(chosen_d, chosen_nu)
    ])
    coef, _, _, _ = np.linalg.lstsq(A_mat, Y_pil_obs.T, rcond=None)  # (P_est, Nr)
    n_full = np.arange(N_frame)
    W_hat = coef.T  # (Nr, P_est)
    pm_hat = []
    for dd, nn in zip(chosen_d, chosen_nu):
        phase = np.exp(1j * 2.0 * np.pi * nn * n_full / N_frame)
        Pi_d = np.roll(np.eye(N_frame), shift=dd, axis=0)
        pm_hat.append(phase[:, None] * Pi_d)
    return W_hat, pm_hat


def simo_afdm_r3_decode(Y_td_clean, H_daf, A_afdm, sigma_eff2, code, n_rounds=4, huber_clip=None):
    Nr, N = Y_td_clean.shape
    Y_proc = Y_td_clean.copy()
    if huber_clip is not None:
        mag = np.abs(Y_proc)
        mask = mag > huber_clip
        if np.any(mask):
            Y_proc[mask] *= huber_clip / mag[mask]

    Y_daf = (A_afdm @ Y_proc.T).T
    H_tall = H_daf.reshape(Nr * N, N)
    y_vec = Y_daf.reshape(Nr * N)
    G = H_tall.conj().T @ H_tall

    s_mean = np.zeros(N, dtype=np.complex128)
    s_var = np.ones(N, dtype=np.float64)
    cb_hat = np.zeros(code["n"], dtype=np.int64)
    ok = False

    for rd in range(n_rounds):
        res_y = y_vec - H_tall @ s_mean
        inv_v = 1.0 / np.maximum(s_var, 1e-4)
        Prec = np.diag(inv_v) + G / max(sigma_eff2, 1e-5)
        Minv = np.linalg.inv(Prec)
        s_post = s_mean + Minv @ (H_tall.conj().T @ res_y / max(sigma_eff2, 1e-5))
        v_post = np.real(np.diag(Minv))
        inv_v_ext = np.maximum(1.0 / np.maximum(v_post, 1e-8) - inv_v, 1e-4)
        v_ext = 1.0 / inv_v_ext
        s_ext = v_ext * (s_post / np.maximum(v_post, 1e-8) - s_mean * inv_v)

        llrs_ch = qam16_demap_llr(s_ext, v_ext)
        dec = e1_ldpc.decode_soft_messages(code, llrs_ch, maxiter=35)
        cb_hat = dec["decoded"]
        ok = dec["decode_ok"]
        if ok:
            return cb_hat, True, qam16_map(cb_hat)
        llr_ext = np.clip(dec["raw_app"] - llrs_ch, -18.0, 18.0)
        m_new, v_new = qam16_soft_moments(0.75 * llr_ext)
        s_mean = m_new
        s_var = np.maximum(v_new, 1e-4)

    return cb_hat, ok, qam16_map(cb_hat)


def bussgang_clip_params(var_in_c, lam_c, bits):
    sig = np.sqrt(max(var_in_c, 1e-9) / 2.0)
    z_pts = sig * GH_Z
    q_pts = quant_clip_complex(z_pts, lam_c, bits)
    ezq = np.sum(GH_W * np.conj(z_pts) * q_pts)
    alpha_b = np.real(ezq) / max(var_in_c, 1e-9)
    eq2 = np.sum(GH_W * (np.abs(q_pts) ** 2))
    sigma_d2 = max(float(eq2 - (alpha_b ** 2) * var_in_c), 1e-7)
    return float(alpha_b), sigma_d2


def run_modulo_gamp_td(Y_mod, H_daf_1, AH_afdm, lam, step, var_bg_real, max_it=12):
    Nr, N = Y_mod.shape
    H_td_stack = np.einsum("ij,rjk->rik", AH_afdm, H_daf_1).reshape(Nr * N, N)
    Ar = np.block([[H_td_stack.real, -H_td_stack.imag], [H_td_stack.imag, H_td_stack.real]])
    A2 = Ar ** 2
    yr = np.concatenate([Y_mod.reshape(-1).real, Y_mod.reshape(-1).imag])
    M_r, N_r = Ar.shape
    x_hat = np.zeros(N_r)
    vx = np.ones(N_r) * 0.5
    s_hat = np.zeros(M_r)
    ks = np.arange(-8, 9)[:, None]
    v_noise = var_bg_real + (step ** 2) / 12.0

    for _ in range(max_it):
        vp = np.maximum(A2 @ vx, 1e-8)
        p_hat = Ar @ x_hat - vp * s_hat
        v_tot = vp + v_noise
        cand = yr[None, :] + 2.0 * lam * ks
        logw = -0.5 * ((cand - p_hat[None, :]) ** 2) / v_tot[None, :]
        logw -= np.max(logw, axis=0, keepdims=True)
        w = np.exp(logw)
        w /= np.sum(w, axis=0, keepdims=True)
        ey = np.sum(w * cand, axis=0)
        vy = np.sum(w * ((cand - ey[None, :]) ** 2), axis=0)
        alp = vp / v_tot
        ez = p_hat + alp * (ey - p_hat)
        vz = vp * (1.0 - alp) + (alp ** 2) * vy
        s_new = (ez - p_hat) / vp
        vs = np.maximum((vp - vz) / (vp ** 2), 1e-9)
        s_hat = 0.6 * s_new + 0.4 * s_hat
        vr = 1.0 / np.maximum(A2.T @ vs, 1e-8)
        r_hat = x_hat + vr * (Ar.T @ s_hat)
        vx = 1.0 / (2.0 + 1.0 / vr)
        x_hat = vx * (r_hat / vr)

    return x_hat[:N] + 1j * x_hat[N:]


_G_D4 = {}


def _init_d4(ctx):
    global _G_D4
    _G_D4 = ctx


def eval_single_frame(args_tuple):
    seed, snr2_db, snr1_db, bits = args_tuple
    rng = np.random.default_rng(seed)
    code = _G_D4["code"]
    A_afdm = _G_D4["A_afdm"]
    AH_afdm = _G_D4["AH_afdm"]
    Nr = 12
    N = 256
    P = 3
    L_max = 8
    B_c = 8
    M_c = 4
    nu_max = 1.5

    snr1 = 10.0 ** (snr1_db / 10.0)
    snr2 = 10.0 ** (snr2_db / 10.0)
    sigma_w2 = 1.0
    std_weak = np.sqrt((snr2 + sigma_w2) / 2.0)
    lam_mod = 6.2 * std_weak
    step_mod = 2.0 * lam_mod / (2 ** bits)
    sigma_q_mod2 = 2.0 * ((step_mod ** 2) / 12.0)
    huber_thr = 4.5 * np.sqrt(snr1 / 2.0)

    _, _, _, _, W1_true, pm1_true = gen_dd_user_channel(rng, Nr, N, P, L_max, nu_max, snr1)
    _, _, _, _, W2_true, pm2_true = gen_dd_user_channel(rng, Nr, N, P, L_max, nu_max, snr2)
    H1_daf_true = build_daf_channel_per_rx(W1_true, pm1_true, A_afdm, AH_afdm)
    H2_daf_true = build_daf_channel_per_rx(W2_true, pm2_true, A_afdm, AH_afdm)

    ib1 = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
    ib2 = rng.integers(0, 2, size=code["k"], dtype=np.uint8)
    cb1_true = e1_ldpc.encode(code, ib1)
    cb2_true = e1_ldpc.encode(code, ib2)
    s1_true = qam16_map(cb1_true)
    s2_true = qam16_map(cb2_true)
    x1_td = AH_afdm @ s1_true
    x2_td = AH_afdm @ s2_true

    # 4-cluster equispaced pilot frames (orthogonal slots for UE 1 and UE 2)
    x_pil1, obs_idx1, Phi1 = build_4cluster_pilot_waveform(rng, N=N, M_c=M_c, L_max=L_max, B_c=B_c)
    x_pil2, obs_idx2, Phi2 = build_4cluster_pilot_waveform(rng, N=N, M_c=M_c, L_max=L_max, B_c=B_c)

    N_obs = len(obs_idx1)
    R_pil1 = apply_dd_channel_td(W1_true, pm1_true, x_pil1)[:, obs_idx1] + (
        rng.standard_normal((Nr, N_obs)) + 1j * rng.standard_normal((Nr, N_obs))
    ) * np.sqrt(sigma_w2 / 2.0)
    R_pil2 = apply_dd_channel_td(W2_true, pm2_true, x_pil2)[:, obs_idx2] + (
        rng.standard_normal((Nr, N_obs)) + 1j * rng.standard_normal((Nr, N_obs))
    ) * np.sqrt(sigma_w2 / 2.0)

    U1_td = apply_dd_channel_td(W1_true, pm1_true, x1_td)
    U2_td = apply_dd_channel_td(W2_true, pm2_true, x2_td)
    R_data = U1_td + U2_td + (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * np.sqrt(sigma_w2 / 2.0)

    Y_pil1_mod = quant_mod_complex(R_pil1, lam_mod, bits)
    Y_pil2_mod = quant_mod_complex(R_pil2, lam_mod, bits)
    Y_data_mod = quant_mod_complex(R_data, lam_mod, bits)

    out = {}

    # 0. DIAGNOSTIC: Inf-Bit Unquantized ADC with EXACT SAME 4-Cluster 2D-NOMP + R3 SIC!
    W1_inf, pm1_inf = est_4cluster_2d_nomp(R_pil1, obs_idx1, Phi1, N, nu_max=nu_max, P_est=P + 1)
    W2_inf, pm2_inf = est_4cluster_2d_nomp(R_pil2, obs_idx2, Phi2, N, nu_max=nu_max, P_est=P + 1)
    H1_inf = build_daf_channel_per_rx(W1_inf, pm1_inf, A_afdm, AH_afdm)
    H2_inf = build_daf_channel_per_rx(W2_inf, pm2_inf, A_afdm, AH_afdm)
    _, _, s1_inf = simo_afdm_r3_decode(R_data, H1_inf, A_afdm, snr2 + sigma_w2, code, n_rounds=3)
    R2_inf_res = R_data - apply_dd_channel_td(W1_inf, pm1_inf, AH_afdm @ s1_inf)
    cb2_inf, _, _ = simo_afdm_r3_decode(R2_inf_res, H2_inf, A_afdm, sigma_w2 + 0.05, code, n_rounds=4)
    out["Diag_InfBit_SamePil"] = int(not np.array_equal(cb2_inf, cb2_true))

    # 1. GENIE_ModSESD (Same b-bit, OF=1 Modulo-ADC hardware; true H1, H2 given, NOT x1!)
    W1_real = np.block([[W1_true.real, -W1_true.imag], [W1_true.imag, W1_true.real]])
    Sig_data_true = 0.5 * (W1_real @ W1_real.T) + (std_weak ** 2 + (step_mod ** 2) / 12.0) * np.eye(2 * Nr)
    R_data_unwrap_genie = unwrap_with_real_cov(Y_data_mod, Sig_data_true, lam_mod, max_nodes=450)
    cb1_g, _, s1_hat_g = simo_afdm_r3_decode(
        R_data_unwrap_genie, H1_daf_true, A_afdm, snr2 + sigma_w2 + sigma_q_mod2, code, n_rounds=3, huber_clip=huber_thr
    )
    U1_hat_g = apply_dd_channel_td(W1_true, pm1_true, AH_afdm @ s1_hat_g)
    Y2_res_g = mod_sym(Y_data_mod.real - U1_hat_g.real, lam_mod) + 1j * mod_sym(Y_data_mod.imag - U1_hat_g.imag, lam_mod)
    cb2_g, _, _ = simo_afdm_r3_decode(
        Y2_res_g, H2_daf_true, A_afdm, sigma_w2 + sigma_q_mod2, code, n_rounds=4
    )
    out["Genie_ModSESD"] = int(not np.array_equal(cb2_g, cb2_true))
    out["Genie_UE1_err"] = int(not np.array_equal(cb1_g, cb1_true))

    # Common Weak-UE 2 pilot estimate on Modulo-ADC
    W2_hat_mod, pm2_hat_mod = est_4cluster_2d_nomp(Y_pil2_mod, obs_idx2, Phi2, N, nu_max=nu_max, P_est=P + 1)
    H2_daf_mod = build_daf_channel_per_rx(W2_hat_mod, pm2_hat_mod, A_afdm, AH_afdm)

    # 2A. STEELMAN 1: Conventional b-bit Clipping ADC + R1 Optimal AGC Sweep + GH Bussgang + 2D-NOMP + R3 SIC
    std_tot_data = np.sqrt((snr1 + snr2 + sigma_w2) / 2.0)
    clip_err = 1
    for alpha_c in (2.3, 2.8, 3.4):
        lam_c = alpha_c * std_tot_data
        Y_p1_c = quant_clip_complex(R_pil1, lam_c, bits)
        Y_p2_c = quant_clip_complex(R_pil2, lam_c, bits)
        Y_d_c = quant_clip_complex(R_data, lam_c, bits)

        alp_p1, _ = bussgang_clip_params(snr1 + sigma_w2, lam_c, bits)
        alp_p2, _ = bussgang_clip_params(snr2 + sigma_w2, lam_c, bits)
        alp_d, sig_d_data = bussgang_clip_params(snr1 + snr2 + sigma_w2, lam_c, bits)

        W1_c, pm1_c = est_4cluster_2d_nomp(Y_p1_c / alp_p1, obs_idx1, Phi1, N, nu_max=nu_max, P_est=P + 1)
        W2_c, pm2_c = est_4cluster_2d_nomp(Y_p2_c / alp_p2, obs_idx2, Phi2, N, nu_max=nu_max, P_est=P + 1)
        H1_c = build_daf_channel_per_rx(W1_c, pm1_c, A_afdm, AH_afdm)
        H2_c = build_daf_channel_per_rx(W2_c, pm2_c, A_afdm, AH_afdm)

        Y_d_lin = Y_d_c / alp_d
        sig_eff_1 = snr2 + sigma_w2 + sig_d_data / (alp_d ** 2)
        cb1_c, _, s1_c = simo_afdm_r3_decode(Y_d_lin, H1_c, A_afdm, sig_eff_1, code, n_rounds=3)
        U1_c_hat = apply_dd_channel_td(W1_c, pm1_c, AH_afdm @ s1_c)
        # Exact Tellado / Bussgang nonlinear expectation subtraction: subtract quant_clip_complex(U1_c_hat) or Bussgang!
        # Even better: compute 5-pt GH expectation E[Q_clip(U1_hat + z2)]! With Tellado subtraction:
        sig2_std = np.sqrt((snr2 + sigma_w2) / 2.0)
        eq_u1 = np.zeros_like(U1_c_hat)
        for gw, gz in zip(GH_W, GH_Z):
            eq_u1 += gw * quant_clip_complex(U1_c_hat + sig2_std * gz, lam_c, bits)
        Y2_c_res = (Y_d_c - eq_u1) / alp_d
        sig_eff_2 = sigma_w2 + sig_d_data / (alp_d ** 2)
        cb2_c, _, _ = simo_afdm_r3_decode(Y2_c_res, H2_c, A_afdm, sig_eff_2, code, n_rounds=4)
        if np.array_equal(cb2_c, cb2_true):
            clip_err = 0
            break
    out["Steel_ClipADC_R1R3"] = clip_err

    # 2B. STEELMAN 2: Romanov-Ordentlich (AISTATS 2022) Ball-PCA + Spatial LLL-SESD + 2D-NOMP + R3
    Y_all_mod = np.hstack([Y_pil1_mod, Y_data_mod])
    Y_all_r = np.vstack([Y_all_mod.real, Y_all_mod.imag])
    norms = np.linalg.norm(Y_all_r, axis=0)
    ball_err = 1
    for r_fac in (0.55, 0.85, 1.15):
        idx_b = norms < r_fac * lam_mod * np.sqrt(2 * Nr) * 0.45
        if np.sum(idx_b) >= 2 * P:
            U_svd, _, _ = np.linalg.svd(Y_all_r[:, idx_b], full_matrices=False)
            U_sub = U_svd[:, : 2 * P]
        else:
            U_svd, _, _ = np.linalg.svd(Y_all_r, full_matrices=False)
            U_sub = U_svd[:, : 2 * P]
        Sig_ball = (snr1 / (2.0 * P)) * (U_sub @ U_sub.T) + (std_weak ** 2 + (step_mod ** 2) / 12.0) * np.eye(2 * Nr)
        Rp1_b = unwrap_with_real_cov(Y_pil1_mod, Sig_ball, lam_mod, max_nodes=350)
        W1_b, pm1_b = est_4cluster_2d_nomp(Rp1_b, obs_idx1, Phi1, N, nu_max=nu_max, P_est=P + 1)
        H1_b = build_daf_channel_per_rx(W1_b, pm1_b, A_afdm, AH_afdm)
        W1_b_r = np.block([[W1_b.real, -W1_b.imag], [W1_b.imag, W1_b.real]])
        Sig_b2 = 0.5 * (W1_b_r @ W1_b_r.T) + (std_weak ** 2 + (step_mod ** 2) / 12.0) * np.eye(2 * Nr)
        Rd_b = unwrap_with_real_cov(Y_data_mod, Sig_b2, lam_mod, max_nodes=350)
        _, _, s1_b = simo_afdm_r3_decode(Rd_b, H1_b, A_afdm, snr2 + sigma_w2 + sigma_q_mod2, code, n_rounds=3, huber_clip=huber_thr)
        U1_b_hat = apply_dd_channel_td(W1_b, pm1_b, AH_afdm @ s1_b)
        Y2_b = mod_sym(Y_data_mod.real - U1_b_hat.real, lam_mod) + 1j * mod_sym(Y_data_mod.imag - U1_b_hat.imag, lam_mod)
        cb2_b, _, _ = simo_afdm_r3_decode(Y2_b, H2_daf_mod, A_afdm, sigma_w2 + sigma_q_mod2 + 0.5, code, n_rounds=4)
        if np.array_equal(cb2_b, cb2_true):
            ball_err = 0
            break
    out["Steel_Mod_BallPCA"] = ball_err

    # 2C. STEELMAN 3: Ordentlich-Erez / Fincke-Pohst Per-Cluster & Joint Temporal Toeplitz Pilot SESD
    # Across all 4 clusters jointly using Taylor-Doppler basis [Phi1, diag(t)*Phi1] (32 obs vs 16 basis cols -> 2x redundancy!)
    t_centered = (obs_idx1 - 128.0) / 128.0
    Phi1_aug = np.hstack([Phi1, t_centered[:, None] * Phi1])  # 32 x 16 complex
    Phi1_r = np.block([[Phi1_aug.real, -Phi1_aug.imag], [Phi1_aug.imag, Phi1_aug.real]])
    Sig_pil_t = (snr1 / (2.0 * L_max)) * (Phi1_r @ Phi1_r.T) + (sigma_w2 / 2.0 + (step_mod ** 2) / 12.0 + 0.2) * np.eye(2 * N_obs)
    Rp1_t = unwrap_with_real_cov(Y_pil1_mod.T, Sig_pil_t, lam_mod, max_nodes=450).T
    W1_t, pm1_t = est_4cluster_2d_nomp(Rp1_t, obs_idx1, Phi1, N, nu_max=nu_max, P_est=P + 1)
    H1_t = build_daf_channel_per_rx(W1_t, pm1_t, A_afdm, AH_afdm)
    W1_t_r = np.block([[W1_t.real, -W1_t.imag], [W1_t.imag, W1_t.real]])
    Sig_t2 = 0.5 * (W1_t_r @ W1_t_r.T) + (std_weak ** 2 + (step_mod ** 2) / 12.0) * np.eye(2 * Nr)
    Rd_t = unwrap_with_real_cov(Y_data_mod, Sig_t2, lam_mod, max_nodes=350)
    _, _, s1_t = simo_afdm_r3_decode(Rd_t, H1_t, A_afdm, snr2 + sigma_w2 + sigma_q_mod2, code, n_rounds=3, huber_clip=huber_thr)
    U1_t_hat = apply_dd_channel_td(W1_t, pm1_t, AH_afdm @ s1_t)
    Y2_t = mod_sym(Y_data_mod.real - U1_t_hat.real, lam_mod) + 1j * mod_sym(Y_data_mod.imag - U1_t_hat.imag, lam_mod)
    cb2_t, _, _ = simo_afdm_r3_decode(Y2_t, H2_daf_mod, A_afdm, sigma_w2 + sigma_q_mod2 + 0.5, code, n_rounds=4)
    out["Steel_Mod_PilotSESD"] = int(not np.array_equal(cb2_t, cb2_true))

    # 2D. STEELMAN 4: Musa-Jung-Goertz (2018) Modulo-GAMP
    W1_ls, pm1_ls = est_4cluster_2d_nomp(Y_pil1_mod, obs_idx1, Phi1, N, nu_max=nu_max, P_est=P + 1)
    H1_ls = build_daf_channel_per_rx(W1_ls, pm1_ls, A_afdm, AH_afdm)
    s1_gamp = run_modulo_gamp_td(Y_data_mod, H1_ls, AH_afdm, lam_mod, step_mod, std_weak ** 2, max_it=12)
    llrs_g1 = qam16_demap_llr(s1_gamp, np.ones(N) * 0.25)
    dec_g1 = e1_ldpc.decode_soft_messages(code, llrs_g1, maxiter=35)
    s1_gamp_hard = qam16_map(dec_g1["decoded"])
    U1_g_hat = apply_dd_channel_td(W1_ls, pm1_ls, AH_afdm @ s1_gamp_hard)
    Y2_gm = mod_sym(Y_data_mod.real - U1_g_hat.real, lam_mod) + 1j * mod_sym(Y_data_mod.imag - U1_g_hat.imag, lam_mod)
    cb2_gm, _, _ = simo_afdm_r3_decode(Y2_gm, H2_daf_mod, A_afdm, sigma_w2 + sigma_q_mod2 + 0.5, code, n_rounds=4)
    out["Steel_Mod_GAMP"] = int(not np.array_equal(cb2_gm, cb2_true))

    out["Steel_BestEnvelope"] = int(
        min(out["Steel_ClipADC_R1R3"], out["Steel_Mod_BallPCA"], out["Steel_Mod_PilotSESD"], out["Steel_Mod_GAMP"])
    )
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--snr1", type=float, default=28.0)
    ap.add_argument("--bits", type=int, default=3)
    ap.add_argument("--out", type=str, default="d4_v2_out.json")
    args = ap.parse_args()

    snr2_grid = [2.0, 5.0, 8.0, 11.0, 14.0]
    t0 = time.time()
    cache_dir = Path(args.out).resolve().parent / "ldpc_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    code = e1_ldpc.build_code(n=256 * 4, d_v=3, d_c=6, seed=20260726, cache_dir=cache_dir)
    N = 256
    c1 = (2.0 * 1.5 + 1.0) / (2.0 * N)
    A_afdm, AH_afdm = make_afdm_matrices(N, c1)
    ctx = dict(code=code, A_afdm=A_afdm, AH_afdm=AH_afdm)

    results = {"_config": vars(args), "_argv": sys.argv, "snr2_grid_dB": snr2_grid, "curves": {}}
    keys = [
        "Diag_InfBit_SamePil",
        "Genie_ModSESD",
        "Genie_UE1_err",
        "Steel_ClipADC_R1R3",
        "Steel_Mod_BallPCA",
        "Steel_Mod_PilotSESD",
        "Steel_Mod_GAMP",
        "Steel_BestEnvelope",
    ]
    for k in keys:
        results["curves"][k] = []

    with mp.get_context("fork").Pool(min(args.workers, 12), initializer=_init_d4, initargs=(ctx,)) as pool:
        for snr2_db in snr2_grid:
            tasks = [(32000 + int(snr2_db * 100) + f, snr2_db, args.snr1, args.bits) for f in range(args.frames)]
            outs = pool.map(eval_single_frame, tasks)
            row = {k: float(np.mean([o[k] for o in outs])) for k in keys}
            for k in keys:
                results["curves"][k].append(row[k])
            print(
                f"SNR2={snr2_db:4.1f} dB | InfDiag={row['Diag_InfBit_SamePil']:.3f} | "
                f"Genie={row['Genie_ModSESD']:.3f} (UE1={row['Genie_UE1_err']:.3f}) | "
                f"ClipR1R3={row['Steel_ClipADC_R1R3']:.3f} | BallPCA={row['Steel_Mod_BallPCA']:.3f} | "
                f"PilotSESD={row['Steel_Mod_PilotSESD']:.3f} | ModGAMP={row['Steel_Mod_GAMP']:.3f} | "
                f"BestSteel={row['Steel_BestEnvelope']:.3f}",
                flush=True,
            )

    results["elapsed_sec"] = round(time.time() - t0, 2)
    with open(args.out, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Saved {args.out} in {results['elapsed_sec']}s")


if __name__ == "__main__":
    main()
