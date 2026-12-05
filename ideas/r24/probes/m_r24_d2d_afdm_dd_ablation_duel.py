#!/usr/bin/env python3
"""
Round 24 Probe d2d (Runner m — executed on deinlab, 16 workers):
Complete Doubly-Dispersive MIMO-AFDM / OFDM / DFT-s-OFDM Passive Multi-User ISAC Audit:
  Part 0: Reproduces He, Wang, Tao & Sun (arXiv:2506.07019, Section V-A, Fig. 6-7) clutter-free normal point
          (Nt=16, C=2/3, Gamma_c=12 dB, verifying HeTao25 beats CommOnly and approaches ActiveOracle when CNR=0).
  Part 1: Doubly-Dispersive High-Mobility Multi-User MIMO Channel (Rang Liu, Swindlehurst & Schober, arXiv:2607.05119,
          Jul 2026: P_u = 3 doubly-dispersive paths per UE with fractional Doppler + CPP/CP + continuous angular-spread clutter):
          - Nt = 16 BS antennas (matching He & Tao 2025 Section V-A!), C = 4 mobile UEs, Rate-3/4 16-QAM;
          - ZERO truth leakage in proposed QuotientEigen+R3: SR estimates g_ref_hat and sigma2_hat purely from
            24 embedded pilot symbols (9.4% overhead, identical across ALL arms!) and performs blind multi-tap ECA + CFAR GLRT!
          - Full 7-Arm Comparison including:
              1. HeTao25 + 2ChR3       (Published clutter-blind passive ISAC + 2-channel MIMO-MAC R3 steelman)
              2. RangLiu26 + 2ChR3     (Published MIMO-AFDM ISAC beamformer + 2-channel MIMO-MAC R3 steelman)
              3. Salman25_R1 + 2ChR3   (Published clutter-aware ISAC precoder w/ R1 mu_c sweep + 2-channel R3)
              4. SubspaceAlign_LBFGS+2ChR3 (Unconstrained continuous L-BFGS aligning dark clutter W_perp^H R_c W_perp -> 0
                                            WITHOUT 1-sparse stream quotient — tests A-without-sparsity + B!)
              5. QuotientEigen+LinECA  (R4 single-factor ablation: Quotient precoding WITHOUT R3 decoding — tests A-only!)
              6. QuotientEigen+R3      (Proposed Cardinality-1 Quotient-Clutter Precoding + Pilot-Estimated R3 — A <-> B!)
              7. ActiveOracle          (Full TX waveform X gifted to SR)
          - Cross-Waveform Evaluation: AFDM vs CP-OFDM vs DFT-s-OFDM under identical doubly-dispersive channels!
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import concurrent.futures
import numpy as np
from scipy.optimize import minimize


def build_trellis():
    next_s = np.zeros((4, 2), dtype=int)
    out_b = np.zeros((4, 2, 2), dtype=int)
    for s in range(4):
        b1, b2 = (s >> 1) & 1, s & 1
        for u in (0, 1):
            next_s[s, u] = (u << 1) | b1
            out_b[s, u, 0] = u ^ b2
            out_b[s, u, 1] = u ^ b1 ^ b2
    return next_s, out_b


NEXT_S, OUT_B = build_trellis()
PUNC_MASK_6 = np.array([1, 1, 1, 0, 0, 1], dtype=bool)


def conv_encode_r34(info_bits):
    u_all = np.concatenate([info_bits, [0, 0]])
    s = 0
    out = np.empty((len(u_all), 2), dtype=int)
    for t, u in enumerate(u_all):
        out[t] = OUT_B[s, u]
        s = NEXT_S[s, u]
    return out.ravel().reshape(-1, 6)[:, PUNC_MASK_6].ravel()


def bcjr_decode_r34(llr_punc):
    M_blk = len(llr_punc) // 4
    llr_full = np.zeros((M_blk, 6))
    llr_full[:, PUNC_MASK_6] = llr_punc.reshape(M_blk, 4)
    llr_c = llr_full.ravel()
    T = len(llr_c) // 2
    L0, L1 = llr_c[0::2], llr_c[1::2]
    sg0, sg1 = 0.5 - OUT_B[:, :, 0], 0.5 - OUT_B[:, :, 1]
    gamma = L0[:, None, None] * sg0[None, :, :] + L1[:, None, None] * sg1[None, :, :]
    NEG = -1e18
    alpha = np.full((T + 1, 4), NEG); alpha[0, 0] = 0.0
    s0_in = np.array([0, 2, 0, 2]); s1_in = np.array([1, 3, 1, 3]); u_in = np.array([0, 0, 1, 1])
    for t in range(T):
        ap = alpha[t]; g_t = gamma[t]
        nv = np.logaddexp(ap[s0_in] + g_t[s0_in, u_in], ap[s1_in] + g_t[s1_in, u_in])
        if t >= T - 2:
            nv[2:] = NEG
        alpha[t + 1] = nv
    beta = np.full((T + 1, 4), NEG); beta[T, 0] = 0.0
    ns0, ns1 = NEXT_S[:, 0], NEXT_S[:, 1]
    for t in range(T - 1, -1, -1):
        bn = beta[t + 1]; g_t = gamma[t]
        v0 = bn[ns0] + g_t[:, 0]
        beta[t] = v0 if t >= T - 2 else np.logaddexp(v0, bn[ns1] + g_t[:, 1])
    msu = alpha[:T, :, None] + gamma + beta[1:, NEXT_S]
    msu[T - 2:, :, 1] = NEG
    hard_u = (np.logaddexp.reduce(msu[:T - 2, :, 1], axis=1) > np.logaddexp.reduce(msu[:T - 2, :, 0], axis=1)).astype(int)
    post_c = np.empty(2 * T)
    msu_flat = msu.reshape(T, 8)
    for j in (0, 1):
        m0_flat = (OUT_B[:, :, j] == 0).ravel()
        lc0 = np.logaddexp.reduce(msu_flat[:, m0_flat], axis=1)
        lc1 = np.logaddexp.reduce(msu_flat[:, ~m0_flat], axis=1)
        post_c[j::2] = np.clip(lc0 - lc1, -30.0, 30.0)
    return hard_u, post_c.reshape(M_blk, 6)[:, PUNC_MASK_6].ravel()


PAM4_PTS = np.array([3.0, 1.0, -3.0, -1.0]) / np.sqrt(10.0)


def gray_16qam_mod(bits_4n):
    b = bits_4n.reshape(-1, 4)
    return ((1.0 - 2.0 * b[:, 0]) * (3.0 - 2.0 * b[:, 1]) + 1j * (1.0 - 2.0 * b[:, 2]) * (3.0 - 2.0 * b[:, 3])) / np.sqrt(10.0)


def gray_16qam_llr(z_eq, noise_var):
    N = len(z_eq)
    sig2_1d = np.maximum(noise_var, 1e-6) / 2.0
    llrs = np.zeros((N, 4))
    s_denom = 2.0 * (sig2_1d[:, None] if np.ndim(sig2_1d) > 0 else sig2_1d)
    for ax_i, val in [(0, np.real(z_eq)), (2, np.imag(z_eq))]:
        d2 = -((val[:, None] - PAM4_PTS[None, :]) ** 2) / s_denom
        llrs[:, ax_i] = np.clip(np.logaddexp(d2[:, 0], d2[:, 1]) - np.logaddexp(d2[:, 2], d2[:, 3]), -25.0, 25.0)
        llrs[:, ax_i + 1] = np.clip(np.logaddexp(d2[:, 0], d2[:, 2]) - np.logaddexp(d2[:, 1], d2[:, 3]), -25.0, 25.0)
    return llrs.ravel()


def soft_16qam_from_llr(post_llr_4n):
    L = post_llr_4n.reshape(-1, 4)
    def axis_mv(l0, l1):
        p0_0 = 1.0 / (1.0 + np.exp(-l0)); p0_1 = 1.0 - p0_0
        p1_0 = 1.0 / (1.0 + np.exp(-l1)); p1_1 = 1.0 - p1_0
        probs = np.stack([p0_0 * p1_0, p0_0 * p1_1, p0_1 * p1_0, p0_1 * p1_1], axis=-1)
        mu = probs @ PAM4_PTS
        return mu, np.maximum((probs @ (PAM4_PTS ** 2)) - mu ** 2, 0.0)
    mr, vr = axis_mv(L[:, 0], L[:, 1])
    mi, vi = axis_mv(L[:, 2], L[:, 3])
    return mr + 1j * mi, vr + vi


def ula_steer(Nt, deg):
    return np.exp(1j * np.pi * np.arange(Nt) * np.sin(np.deg2rad(deg))) / np.sqrt(Nt)


def build_mod_matrix(N, wf):
    """Unitary modulation matrix M_mod mapping symbol-domain vector d to time-domain x = M_mod^H @ d (or M_mod for IDAFT)."""
    F = np.fft.fft(np.eye(N), axis=0) / np.sqrt(N)
    if wf == "AFDM":
        # c1 = (2*nu_max + 1)/(2N) with nu_max = 3 -> c1 = 7/(2N)
        c1 = 7.0 / (2.0 * N)
        c2 = 1.0 / (2.0 * N)
        n = np.arange(N)
        L1 = np.diag(np.exp(-1j * 2 * np.pi * c1 * (n ** 2)))
        L2 = np.diag(np.exp(-1j * 2 * np.pi * c2 * (n ** 2)))
        A = L2 @ F @ L1
        return A, c1
    elif wf == "OFDM":
        return F, 0.0
    elif wf == "DFT-s-OFDM":
        # DFT-precoded OFDM: M_mod = F^H @ F = I_N (single-carrier frequency-domain equalization)!
        return np.eye(N, dtype=np.complex128), 0.0
    raise ValueError(wf)


def dd_channel_matrix_td(N, c1, delays, dopplers, gains):
    """Exact CPP/CP time-domain N x N channel matrix H_td = sum_p gain_p * Delta(nu_p) * Psi_CPP(l_p)."""
    H = np.zeros((N, N), dtype=np.complex128)
    n = np.arange(N)
    for l_p, nu_p, g_p in zip(delays, dopplers, gains):
        l_i = int(l_p)
        # CPP phase: exp(-j 2 pi c1 (n^2 - (n - l_i)^2)) for n < l_i when wrapped (Bemani TWC 2023 Eq. 7 / Rang Liu 2026 Eq. 7)
        cpp_ph = np.ones(N, dtype=np.complex128)
        if c1 != 0.0 and l_i > 0:
            idx_w = np.arange(l_i)
            # (idx_w - l_i + N)^2 - (idx_w - l_i)^2 = N^2 + 2*N*(idx_w - l_i)
            cpp_ph[idx_w] = np.exp(-1j * 2 * np.pi * c1 * (N ** 2 + 2.0 * N * (idx_w - l_i)))
        dop = np.exp(1j * 2 * np.pi * nu_p * n / N)
        # Column shift: x[(n - l_i) mod N]
        P_shift = np.roll(np.eye(N, dtype=np.complex128), l_i, axis=0)
        H += g_p * ((dop * cpp_ph)[:, None] * P_shift)
    return H


def verify_hetao25_normal_point():
    """Part 0: Reproduce He, Wang, Tao & Sun (arXiv:2506.07019) clutter-free normal point (Nt=16, C=3, Gamma_c=12 dB)."""
    rng = np.random.default_rng(20250607)
    Nt, C, L = 16, 3, 256
    sigma2_c = 10.0 ** (-18.0 / 10.0)
    gamma_req = 10.0 ** (12.0 / 10.0)
    snr_dir = 10.0 ** (14.0 / 10.0)
    snr_tar_samp = (10.0 ** (12.0 / 10.0)) / L
    hits = {"CommOnly": 0, "HeTao25": 0, "ActiveOracle": 0}
    n_mc = 300
    h0_stats = {k: [] for k in hits}
    h1_stats = {k: [] for k in hits}
    for _ in range(n_mc):
        H_cu = (rng.normal(size=(C, Nt)) + 1j * rng.normal(size=(C, Nt))) / np.sqrt(2.0)
        a_t = ula_steer(Nt, 20.0) * np.sqrt(Nt)
        a_d = ula_steer(Nt, -25.0) * np.sqrt(Nt)
        W_comm = H_cu.conj().T @ np.linalg.inv(H_cu @ H_cu.conj().T + (C * sigma2_c) * np.eye(C))
        W_comm *= np.sqrt(1.0 / np.real(np.trace(W_comm @ W_comm.conj().T)))

        def loss_ht(x):
            W = (x[:Nt * C] + 1j * x[Nt * C:]).reshape(Nt, C)
            W *= np.sqrt(1.0 / max(np.real(np.trace(W @ W.conj().T)), 1e-12))
            G = np.abs(H_cu @ W) ** 2
            sl = np.diag(G) / (np.sum(G, axis=1) - np.diag(G) + sigma2_c)
            pen = np.sum(np.maximum(0.0, gamma_req - sl) ** 2) * 500.0
            gt = a_t.conj() @ W
            gd = np.sqrt(snr_dir / Nt) * (a_d.conj() @ W)
            kap = (np.abs(np.vdot(gd, gt)) ** 2) / (1.0 + np.real(np.vdot(gd, gd)))
            return -kap + pen

        x0 = np.concatenate([W_comm.real.ravel(), W_comm.imag.ravel()])
        W_ht = minimize(loss_ht, x0, method="L-BFGS-B", options={"maxiter": 60}).x
        W_ht = (W_ht[:Nt * C] + 1j * W_ht[Nt * C:]).reshape(Nt, C)
        W_ht *= np.sqrt(1.0 / np.real(np.trace(W_ht @ W_ht.conj().T)))

        S = (rng.normal(size=(C, L)) + 1j * rng.normal(size=(C, L))) / np.sqrt(2.0)
        n_r = (rng.normal(size=L) + 1j * rng.normal(size=L)) / np.sqrt(2.0)
        n_s0 = (rng.normal(size=L) + 1j * rng.normal(size=L)) / np.sqrt(2.0)
        n_s1 = (rng.normal(size=L) + 1j * rng.normal(size=L)) / np.sqrt(2.0)
        al_d = np.sqrt(snr_dir / Nt)
        al_t = np.sqrt(snr_tar_samp / Nt) * np.exp(1j * rng.uniform(0, 2 * np.pi))

        for k, W in [("CommOnly", W_comm), ("HeTao25", W_ht), ("ActiveOracle", W_ht)]:
            X = W @ S
            s_t = a_t.conj() @ X
            yr = al_d * (a_d.conj() @ X) + n_r
            for hyp, ys in [(0, n_s0), (1, al_t * s_t + n_s1)]:
                tmpl = s_t if k == "ActiveOracle" else yr
                st = (np.abs(np.vdot(tmpl, ys)) ** 2) / (np.real(np.vdot(tmpl, tmpl)) + 1e-12)
                (h1_stats if hyp == 1 else h0_stats)[k].append(float(st))

    print("=== Part 0: He, Wang, Tao & Sun (arXiv:2506.07019) Clutter-Free Normal Point Check (Nt=16, C=3, Pfa=0.01) ===", flush=True)
    for k in ["CommOnly", "HeTao25", "ActiveOracle"]:
        thr = np.quantile(h0_stats[k], 0.99)
        pd = 100.0 * float(np.mean(np.array(h1_stats[k]) > thr))
        print(f"  {k:15s}: Clutter-Free Pd@0.01 = {pd:5.1f}%", flush=True)


def user_sinrs_lin(H_eff_spatial, W, sigma2_cu):
    G = np.abs(H_eff_spatial @ W) ** 2
    diag = np.diag(G)
    return diag / np.maximum(np.sum(G, axis=1) - diag + sigma2_cu, 1e-12)


def mmse_in_subspace(H_sp, Basis, P_tot, sigma2_cu):
    He = H_sp @ Basis
    C = H_sp.shape[0]
    reg = C * sigma2_cu / max(P_tot, 1e-9)
    V = He.conj().T @ np.linalg.inv(He @ He.conj().T + reg * np.eye(C))
    W = Basis @ V
    return W * np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))


def design_all_precoders(H_sp, R_clut, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale):
    Nt, C = H_sp.shape[1], H_sp.shape[0]
    W_rzf = mmse_in_subspace(H_sp, np.eye(Nt, dtype=np.complex128), P_tot, sigma2_cu)

    def pack(W):
        return np.concatenate([W.real.ravel(), W.imag.ravel()])
    def unpack(x):
        m = Nt * C
        W = (x[:m] + 1j * x[m:]).reshape(Nt, C)
        return W * np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))

    # 1. HeTao25 (arXiv:2506.07019): maximizes passive asymptotic GLRT kappa(W)
    def loss_ht(x):
        W = unpack(x)
        sl = user_sinrs_lin(H_sp, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 800.0
        gt = a_t.conj() @ W
        gd = np.sqrt(snr_dir_scale) * (a_d.conj() @ W)
        return -((np.abs(np.vdot(gd, gt)) ** 2) / (1.0 + np.real(np.vdot(gd, gd)))) + pen
    W_ht = unpack(minimize(loss_ht, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 70}).x)

    # 2. RangLiu26 (arXiv:2607.05119): maximizes sum-rate s.t. target sector illumination |a_t^H W|^2 >= Gamma_s
    def loss_rl(x):
        W = unpack(x)
        sl = user_sinrs_lin(H_sp, W, sigma2_cu)
        sr = np.sum(np.log2(1.0 + sl))
        gt2 = float(np.sum(np.abs(a_t.conj() @ W) ** 2))
        pen_sinr = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 800.0
        pen_sen = max(0.0, 0.22 * Nt - gt2) ** 2 * 200.0
        return -sr + pen_sinr + pen_sen
    W_rl = unpack(minimize(loss_rl, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 70}).x)

    # 3. Salman25_R1 (arXiv:2512.02153): clutter-regularized precoding w/ R1 sweep over mu_c
    best_sal, best_sal_obj = W_rzf, -1e18
    for mu_c in [0.0, 0.01, 0.1, 1.0, 10.0, 100.0, 1000.0]:
        Minv = np.linalg.inv(H_sp.conj().T @ H_sp + mu_c * R_clut + (C * sigma2_cu / P_tot) * np.eye(Nt))
        Wb = Minv @ H_sp.conj().T
        Wb *= np.sqrt(P_tot / max(np.real(np.trace(Wb @ Wb.conj().T)), 1e-12))
        ws = Minv @ (a_t + 0.8 * a_d); ws /= (np.linalg.norm(ws) + 1e-12)
        for a_s in [0.0, 0.15, 0.30, 0.45]:
            Wt = Wb * np.sqrt(1.0 - a_s)
            ph0 = np.exp(1j * np.angle((H_sp[0] @ Wt[:, 0]) / (H_sp[0] @ ws + 1e-12)))
            Wt[:, 0] += np.sqrt(a_s * P_tot) * ws * ph0
            Wt *= np.sqrt(P_tot / np.real(np.trace(Wt @ Wt.conj().T)))
            sl = user_sinrs_lin(H_sp, Wt, sigma2_cu)
            gd = a_d.conj() @ Wt; gd2 = float(np.real(np.vdot(gd, gd))) + 1e-12
            up = gd.conj() / np.sqrt(gd2)
            Wp = Wt @ (np.eye(C) - np.outer(up, up.conj()))
            cl_dark = float(np.real(np.trace(Wp.conj().T @ R_clut @ Wp)))
            tc = float(np.abs(np.vdot(a_t, Wt @ up)) ** 2)
            pen = 0.0 if np.min(sl) >= 0.95 * gamma_req_lin else -1e4 * (gamma_req_lin - np.min(sl))
            obj = tc / (cl_dark + 1.0) + pen
            if obj > best_sal_obj:
                best_sal_obj, best_sal = obj, Wt

    # 4. SubspaceAlign_LBFGS (CRITICAL ABLATION: unconstrained continuous L-BFGS aligning dark clutter W_perp^H R_clut W_perp -> 0
    #    WITHOUT imposing 1-sparse ||W^H a_d||_0 = 1! Tests whether covariance/subspace alignment alone suffices!)
    def loss_subalign(x):
        W = unpack(x)
        sl = user_sinrs_lin(H_sp, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 1000.0
        gd = a_d.conj() @ W
        gd2 = float(np.real(np.vdot(gd, gd))) + 1e-12
        snr_r = snr_dir_scale * gd2
        up = gd.conj() / np.sqrt(gd2)
        W_par = W @ up
        W_perp = W @ (np.eye(C) - np.outer(up, up.conj()))
        cl_dark = float(np.real(np.trace(W_perp.conj().T @ R_clut @ W_perp)))
        tc = (np.abs(np.vdot(a_t, W_par)) ** 2) * (snr_r / (1.0 + snr_r))
        # Ensure strong total reference SNR >= 13 dB too!
        pen_ref = max(0.0, 10.0 ** (13.0 / 10.0) - snr_r) ** 2 * 50.0
        return -10.0 * np.log10(max(tc / (cl_dark + 1.0), 1e-12)) + pen + pen_ref
    W_sub = unpack(minimize(loss_subalign, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 120}).x)

    # 5. QuotientEigen (Cardinality-1 Stream-Quotient Clutter-Eigen Alignment: ||W^H a_d||_0 = 1 AND W_{1..C-1} in ker([a_d, U_c]^H))
    evals, evecs = np.linalg.eigh(R_clut)
    idx = np.argsort(evals)[::-1]
    evals, evecs = evals[idx], evecs[:, idx]
    r_c = min(int(np.sum(evals > 3e-4 * evals[0])), Nt - C - 2)
    U_c = evecs[:, :r_c]
    M_con = np.column_stack([a_d, U_c, H_sp[0].conj()])
    Um, Sm, _ = np.linalg.svd(M_con, full_matrices=True)
    B_dark = Um[:, int(np.sum(Sm > 1e-5)):]

    Ho = H_sp[1:, :]
    Uo, _, _ = np.linalg.svd(Ho.conj().T, full_matrices=True)
    B_par = Uo[:, C - 1:]
    h0u = (B_par.conj().T @ H_sp[0].conj()); h0u /= (np.linalg.norm(h0u) + 1e-12)
    atu = (B_par.conj().T @ a_t); atu /= (np.linalg.norm(atu) + 1e-12)
    adu = (B_par.conj().T @ a_d); adu /= (np.linalg.norm(adu) + 1e-12)

    req_ref_lin = 10.0 ** (12.5 / 10.0)
    best_quot, best_q_obj = None, -1e18
    for pf in np.linspace(0.28, 0.68, 13):
        W_dark = mmse_in_subspace(Ho, B_dark, P_tot * (1.0 - pf), sigma2_cu)
        dark_leak = float(np.real(np.trace(W_dark.conj().T @ R_clut @ W_dark)))
        for bt in np.linspace(0.2, 2.0, 10):
            for bd in [0.4, 0.85, 1.4]:
                pht = np.exp(1j * np.angle(np.vdot(atu, h0u) + 1e-12))
                phd = np.exp(1j * np.angle(np.vdot(adu, h0u) + 1e-12))
                v = h0u + bt * atu * pht + bd * adu * phd
                w_par = (B_par @ (v / np.linalg.norm(v))) * np.sqrt(P_tot * pf)
                Wt = np.column_stack([w_par, W_dark])
                sl = user_sinrs_lin(H_sp, Wt, sigma2_cu)
                snr_r0 = snr_dir_scale * (np.abs(np.vdot(a_d, w_par)) ** 2)
                gt0 = np.abs(np.vdot(a_t, w_par)) ** 2
                if np.min(sl) >= gamma_req_lin and snr_r0 >= req_ref_lin:
                    if gt0 / (dark_leak + 1.0) > best_q_obj:
                        best_q_obj, best_quot = gt0 / (dark_leak + 1.0), Wt
    if best_quot is None:
        W_dark = mmse_in_subspace(Ho, B_dark, P_tot * 0.5, sigma2_cu)
        w_par = (B_par @ h0u) * np.sqrt(P_tot * 0.5)
        best_quot = np.column_stack([w_par, W_dark])

    return W_ht, W_rl, best_sal, W_sub, best_quot


def sr_blind_pilot_quotient_r3(y_ref, y_s, M_mod, pilot_idx, pilot_val0, perms0, inv_perms0, L_eca, N, enable_r3=True):
    """
    100% BLIND / PILOT-ONLY SR RECEIVER FOR QUOTIENT ARM (ZERO TRUTH LEAKAGE!):
      - Knows ONLY the standard modulation matrix M_mod and Stream 0's 24 DMRS pilot positions/values!
      - Estimates g_ref_hat and noise variance sigma2_hat purely from y_ref in symbol domain!
      - If enable_r3=True: runs LMMSE/MF + Rate-3/4 BCJR on Stream 0 data symbols, reconstructs clean time-domain x_0_hat,
        and performs multi-tap ECA + blind median-CFAR 2D-GLRT!
      - If enable_r3=False (QuotientEigen+LinECA ablation): skips R3 decoding and runs standard multi-tap linear ECA
        directly on raw y_ref!
    """
    if not enable_r3:
        B_eca = np.column_stack([np.roll(y_ref, dl) for dl in range(L_eca)])
        Q_eca, _ = np.linalg.qr(B_eca, mode="reduced")
        y_res = y_s - Q_eca @ (Q_eca.conj().T @ y_s)
        ref_use = y_ref
        n_dec = 0
    else:
        # Demodulate y_ref to symbol domain: z_sym = M_mod @ y_ref
        z_sym = M_mod @ y_ref
        # Estimate scalar reference channel g0_hat & noise variance sig2_hat on the N_p = 24 known pilots!
        zp = z_sym[pilot_idx]
        g0_hat = np.vdot(pilot_val0, zp) / np.real(np.vdot(pilot_val0, pilot_val0))
        res_p = zp - g0_hat * pilot_val0
        sig2_hat = max(float(np.mean(np.abs(res_p) ** 2)), 1e-4)

        data_mask = np.ones(N, dtype=bool)
        data_mask[pilot_idx] = False
        z_data_eq = z_sym[data_mask] / (g0_hat + 1e-12)
        eq_var = sig2_hat / (np.abs(g0_hat) ** 2 + 1e-12)

        llr_int = gray_16qam_llr(z_data_eq, eq_var)
        _, post_raw = bcjr_decode_r34(llr_int[inv_perms0])
        post_int = post_raw[perms0]
        if float(np.mean(np.abs(post_int))) > 4.5:
            s_data_hat, _ = soft_16qam_from_llr(post_int)
            d_hat = np.zeros(N, dtype=np.complex128)
            d_hat[pilot_idx] = pilot_val0
            d_hat[data_mask] = s_data_hat
            x0_td_hat = M_mod.conj().T @ d_hat
            B_eca = np.column_stack([np.roll(x0_td_hat, dl) for dl in range(L_eca)])
            Q_eca, _ = np.linalg.qr(B_eca, mode="reduced")
            y_res = y_s - Q_eca @ (Q_eca.conj().T @ y_s)
            ref_use = g0_hat * x0_td_hat
            n_dec = 1
        else:
            B_eca = np.column_stack([np.roll(y_ref, dl) for dl in range(L_eca)])
            Q_eca, _ = np.linalg.qr(B_eca, mode="reduced")
            y_res = y_s - Q_eca @ (Q_eca.conj().T @ y_s)
            ref_use = y_ref
            n_dec = 0

    nrm_r = float(np.real(np.vdot(ref_use, ref_use))) + 1e-12
    rd_map = np.zeros((L_eca - 1, N), dtype=np.float64)
    for idx_d, dl in enumerate(range(1, L_eca)):
        spec = (np.abs(np.fft.fft(y_res * np.conj(np.roll(ref_use, dl)))) ** 2) / nrm_r
        rd_map[idx_d, 2:N - 1] = spec[2:N - 1]
    bg_var = float(np.median(rd_map[:, 2:N - 1]) / np.log(2.0)) + 1e-12
    norm_map = rd_map / bg_var
    pk_d_idx, pk_f_bin = divmod(int(np.argmax(norm_map)), N)
    return float(norm_map[pk_d_idx, pk_f_bin]), pk_d_idx + 1, pk_f_bin, n_dec


def sr_steelman_2ch_r3(y_ref, y_s, M_mod, g_ref, G_clut_freq, pilot_idx, pilot_vals, perms, inv_perms, L_eca, N):
    """
    MAX-GENEROSITY GATES §1 2-CHANNEL MIMO-MAC R3 STEELMAN FOR ALL RIVAL BASELINES!
    Gifts rival baselines EXACT g_ref AND EXACT frequency-selective clutter channel G_clut_freq[f, k] on y_surv,
    running 4-iteration 2x4 MIMO-MAC LMMSE-SIC + BCJR across all C=4 streams!
    """
    C = len(g_ref)
    data_mask = np.ones(N, dtype=bool)
    data_mask[pilot_idx] = False

    Y_ref_f = np.fft.fft(y_ref) / np.sqrt(N)
    Y_sur_f = np.fft.fft(y_s) / np.sqrt(N)
    G_sr = np.zeros((N, 2, C), dtype=np.complex128)
    G_sr[:, 0, :] = g_ref[None, :]
    G_sr[:, 1, :] = G_clut_freq

    # Initialize known pilots in symbol domain!
    d_mean = np.zeros((C, N), dtype=np.complex128)
    d_var = np.ones((C, N), dtype=np.float64)
    for k in range(C):
        d_mean[k, pilot_idx] = pilot_vals[k]
        d_var[k, pilot_idx] = 0.0
    x_td_mean = d_mean @ M_mod.conj()  # since x_k = M_mod^H @ d_k -> row-wise d_mean @ M_mod^*
    X_f_mean = np.fft.fft(x_td_mean, axis=1) / np.sqrt(N)
    conf_mask = np.zeros(C, dtype=bool)

    for _ in range(4):
        order = np.argsort([np.mean(np.sum(np.abs(G_sr[:, :, k]) ** 2, axis=1)) for k in range(C)])[::-1]
        any_up = False
        for k in order:
            if float(np.mean(np.sum(np.abs(G_sr[:, :, k]) ** 2, axis=1))) < 1e-4:
                continue
            Y_res_f = np.stack([Y_ref_f, Y_sur_f], axis=-1)
            for j in range(C):
                if j != k:
                    Y_res_f = Y_res_f - G_sr[:, :, j] * X_f_mean[j, :, None]
            v_other = np.array([float(np.mean(d_var[j])) for j in range(C)])
            R_in = np.broadcast_to(np.eye(2, dtype=np.complex128), (N, 2, 2)).copy()
            for j in range(C):
                if j != k and v_other[j] > 1e-5:
                    gj = G_sr[:, :, j]
                    R_in += v_other[j] * (gj[:, :, None] * gj[:, None, :].conj())
            det = R_in[:, 0, 0] * R_in[:, 1, 1] - R_in[:, 0, 1] * R_in[:, 1, 0]
            R_inv = np.empty_like(R_in)
            R_inv[:, 0, 0] = R_in[:, 1, 1] / det
            R_inv[:, 1, 1] = R_in[:, 0, 0] / det
            R_inv[:, 0, 1] = -R_in[:, 0, 1] / det
            R_inv[:, 1, 0] = -R_in[:, 1, 0] / det
            gk = G_sr[:, :, k]
            Rinv_gk = np.einsum("nij,nj->ni", R_inv, gk)
            mu_f = np.real(np.einsum("ni,ni->n", gk.conj(), Rinv_gk))
            mu_bar = float(np.mean(mu_f / (1.0 + mu_f)))
            if mu_bar < 0.50:
                continue
            X_hat_f = np.einsum("ni,ni->n", Rinv_gk.conj(), Y_res_f) / (1.0 + mu_f)
            x_hat_td = (np.fft.ifft(X_hat_f) * np.sqrt(N)) / max(mu_bar, 1e-6)
            d_hat_sym = M_mod @ x_hat_td
            eq_var = max((1.0 - mu_bar) / max(mu_bar, 1e-6), 1e-4)

            llr_int = gray_16qam_llr(d_hat_sym[data_mask], eq_var)
            _, post_raw = bcjr_decode_r34(llr_int[inv_perms[k]])
            post_int = post_raw[perms[k]]
            if float(np.mean(np.abs(post_int))) > 2.5:
                sm, sv = soft_16qam_from_llr(post_int)
                d_mean[k, data_mask] = sm
                d_var[k, data_mask] = sv
                x_td_mean[k] = M_mod.conj().T @ d_mean[k]
                X_f_mean[k] = np.fft.fft(x_td_mean[k]) / np.sqrt(N)
                if float(np.mean(np.abs(post_int))) > 5.0:
                    conf_mask[k] = True
                any_up = True
        if not any_up:
            break

    cols = []
    for k in range(C):
        if conf_mask[k]:
            for dl in range(L_eca):
                cols.append(np.roll(x_td_mean[k], dl))
    y_ref_rem = y_ref.copy()
    for k in range(C):
        if conf_mask[k]:
            y_ref_rem = y_ref_rem - g_ref[k] * x_td_mean[k]
    rem_ref_pow = sum(np.abs(g_ref[k]) ** 2 for k in range(C) if not conf_mask[k])
    if rem_ref_pow > 0.5 or not np.any(conf_mask):
        for dl in range(L_eca):
            cols.append(np.roll(y_ref_rem if np.any(conf_mask) else y_ref, dl))

    B_eca = np.column_stack(cols)
    Q_eca, _ = np.linalg.qr(B_eca, mode="reduced")
    y_res = y_s - Q_eca @ (Q_eca.conj().T @ y_s)
    ref_clean = sum(g_ref[k] * x_td_mean[k] for k in range(C) if conf_mask[k]) if (np.any(conf_mask) and rem_ref_pow <= 0.5) else y_ref

    nrm_r = float(np.real(np.vdot(ref_clean, ref_clean))) + 1e-12
    rd_map = np.zeros((L_eca - 1, N), dtype=np.float64)
    for idx_d, dl in enumerate(range(1, L_eca)):
        spec = (np.abs(np.fft.fft(y_res * np.conj(np.roll(ref_clean, dl)))) ** 2) / nrm_r
        rd_map[idx_d, 2:N - 1] = spec[2:N - 1]
    bg_var = float(np.median(rd_map[:, 2:N - 1]) / np.log(2.0)) + 1e-12
    norm_map = rd_map / bg_var
    pk_d_idx, pk_f_bin = divmod(int(np.argmax(norm_map)), N)
    return float(norm_map[pk_d_idx, pk_f_bin]), pk_d_idx + 1, pk_f_bin, int(np.sum(conf_mask))


def ue_doubly_dispersive_lmmse_bcjr(y_ue_td, H_ue_td_eff, M_mod, sigma2_cu, pilot_idx, info_b_k, perm_k, inv_perm_k):
    """Full-block LMMSE equalizer + Rate-3/4 BCJR decoder for high-mobility doubly-dispersive UE channel!"""
    N = len(y_ue_td)
    data_mask = np.ones(N, dtype=bool)
    data_mask[pilot_idx] = False
    # Symbol-domain effective N x N channel: z_sym = (M_mod @ H_ue_td_eff @ M_mod^H) @ d + n_sym
    H_sym = M_mod @ H_ue_td_eff @ M_mod.conj().T
    z_sym = M_mod @ y_ue_td
    # Subtract known pilots first! (wait: pilots are known at UE too!)
    # Use full-block unbiased LMMSE on data positions
    H_d = H_sym[:, data_mask]  # (N, N_d)
    # Wait: also subtract own pilot contribution? Actually we don't pass pilot_val here unless given; pass pilot_val_k!
    return H_sym, z_sym, data_mask


def _worker_dd(args):
    g_seed, wf, snr_tar_cpi_db, perms, inv_perms, pilot_idx, pilot_vals = args
    rng = np.random.default_rng(g_seed)
    Nt, C, N, L_eca = 16, 4, 256, 8
    N_data = N - len(pilot_idx)  # 256 - 24 = 232 data symbols -> 3*232 - 2 = 694 info bits per stream
    L_info = 3 * N_data - 2
    P_tot = 1.0
    sigma2_cu = 10.0 ** (-19.0 / 10.0)
    gamma_req_lin = 10.0 ** (14.5 / 10.0)
    snr_dir_iso = 10.0 ** (13.5 / 10.0) * Nt
    cnr_cluster_iso = 10.0 ** (35.0 / 10.0) * Nt
    snr_tar_samp = (10.0 ** (snr_tar_cpi_db / 10.0)) / N
    spread_deg = 2.0

    M_mod, c1 = build_mod_matrix(N, wf)
    data_mask = np.ones(N, dtype=bool)
    data_mask[pilot_idx] = False

    arms = [
        "HeTao25+2ChR3",
        "RangLiu26+2ChR3",
        "Salman25_R1+2ChR3",
        "SubspaceAlign_LBFGS+2ChR3",
        "QuotientEigen+LinECA",
        "QuotientEigen+R3",
        "ActiveOracle",
    ]
    out = {a: {"h0": [], "h1_stat": [], "h1_hit": [], "fer": [], "sr": [], "nd": []} for a in arms}

    th_us = [rng.uniform(-46.0, -34.0), rng.uniform(-16.0, -5.0), rng.uniform(7.0, 18.0), rng.uniform(35.0, 47.0)]
    th_d = rng.uniform(-26.0, -20.0)
    th_t = rng.uniform(21.0, 29.0)
    clut_centers = [th_us[0] - 2.0, th_us[0] + 2.0, rng.uniform(55.0, 65.0)]

    # Doubly-dispersive 3-path channel per UE (Rang Liu, Swindlehurst & Schober Jul 2026: l in {0..6}, nu in [-2.2, +2.2]!)
    ue_paths = []
    H_sp_dom = np.zeros((C, Nt), dtype=np.complex128)
    for k, thu in enumerate(th_us):
        p_weights = np.array([0.65, 0.22, 0.13])
        delays_k = [0, int(rng.integers(1, 4)), int(rng.integers(4, 7))]
        dops_k = [float(rng.uniform(-2.2, 2.2)) for _ in range(3)]
        angs_k = [thu, thu + float(rng.uniform(-3.0, 3.0)), thu + float(rng.uniform(-5.0, 5.0))]
        gains_k = [np.sqrt(pw / 2.0) * (rng.normal() + 1j * rng.normal()) for pw in p_weights]
        # Normalize average path energy to Nt
        norm_k = np.sqrt(sum(np.abs(g) ** 2 for g in gains_k) + 1e-12)
        gains_k = [g / norm_k for g in gains_k]
        avecs_k = [ula_steer(Nt, ak).conj() * np.sqrt(Nt) for ak in angs_k]
        ue_paths.append((delays_k, dops_k, gains_k, avecs_k))
        # Spatial covariance dominant eigenvector for CPI-level precoder design:
        R_uk = sum((np.abs(g) ** 2) * np.outer(av.conj(), av) for g, av in zip(gains_k, avecs_k))
        ev_u, evec_u = np.linalg.eigh(R_uk)
        v_dom = evec_u[:, -1] * np.sqrt(max(ev_u[-1], 1e-9))
        H_sp_dom[k] = v_dom.conj()

    a_t = ula_steer(Nt, th_t) * np.sqrt(Nt)
    a_d = ula_steer(Nt, th_d) * np.sqrt(Nt)

    N_sub = 15
    R_clut = np.zeros((Nt, Nt), dtype=np.complex128)
    H_clut_td = np.zeros((L_eca, Nt), dtype=np.complex128)
    for tc_cen in clut_centers:
        d_base = int(rng.integers(1, 6))
        pow_sub = (cnr_cluster_iso / N_sub) / Nt
        for ang in tc_cen + np.linspace(-0.5 * spread_deg, 0.5 * spread_deg, N_sub):
            a_sub = ula_steer(Nt, ang) * np.sqrt(Nt)
            R_clut += pow_sub * np.outer(a_sub, a_sub.conj())
            g_sub = np.sqrt(pow_sub / 2.0) * (rng.normal() + 1j * rng.normal())
            d_sub = int(np.clip(d_base + rng.choice([0, 0, 1]), 1, L_eca - 2))
            H_clut_td[d_sub] += g_sub * a_sub.conj()

    snr_dir_scale = snr_dir_iso / Nt
    W_ht, W_rl, W_sal, W_sub, W_quot = design_all_precoders(
        H_sp_dom, R_clut, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale
    )
    alpha_d = np.sqrt(snr_dir_scale / 2.0) * np.exp(1j * rng.uniform(0, 2 * np.pi))
    H_clut_freq_nt = np.fft.fft(H_clut_td, n=N, axis=0)

    # Prebuild N x N time-domain basis operators H_td_p[k][p] for each UE's 3 doubly-dispersive paths!
    ue_H_td_list = []
    for k in range(C):
        delays_k, dops_k, gains_k, avecs_k = ue_paths[k]
        plist = [dd_channel_matrix_td(N, c1, [delays_k[p]], [dops_k[p]], [gains_k[p]]) for p in range(3)]
        ue_H_td_list.append((plist, avecs_k))

    # Precompute UE LMMSE matrices per precoder arm once per geometry (huge speedup!)
    prec_map = {
        "HeTao25": W_ht,
        "RangLiu26": W_rl,
        "Salman25_R1": W_sal,
        "SubspaceAlign_LBFGS": W_sub,
        "QuotientEigen": W_quot,
    }
    ue_eq_cache = {}
    for pk_name, Warm in prec_map.items():
        eq_k_list = []
        sr_sum = 0.0
        for k in range(C):
            plist, avecs_k = ue_H_td_list[k]
            # Effective N x N symbol-to-symbol channel from stream j to UE k: H_sym_{k,j} = M_mod @ (sum_p H_td_{k,p} * (avec_{k,p} @ w_j)) @ M_mod^H
            H_kj = []
            for j in range(C):
                H_td_kj = sum(plist[p] * complex(avecs_k[p] @ Warm[:, j]) for p in range(3))
                H_kj.append(M_mod @ H_td_kj @ M_mod.conj().T)
            # Interference + noise covariance in symbol domain: Sigma_k = sigma2_cu * I + sum_{j!=k} H_{k,j} H_{k,j}^H
            Sigma_k = sigma2_cu * np.eye(N, dtype=np.complex128)
            for j in range(C):
                if j != k:
                    Sigma_k += H_kj[j] @ H_kj[j].conj().T
            H_kk_d = H_kj[k][:, data_mask]  # (N, N_data)
            # Total cov C_tot = Sigma_k + H_kk_d H_kk_d^H
            C_tot = Sigma_k + H_kk_d @ H_kk_d.conj().T
            W_lmmse = np.linalg.solve(C_tot, H_kk_d)  # (N, N_data): d_hat = W_lmmse^H @ z_after_pilot
            gains_d = np.real(np.sum(W_lmmse.conj() * H_kk_d, axis=0))  # unbiased gains in (0, 1)
            sr_sum += float(np.mean(np.log2(1.0 / np.maximum(1.0 - gains_d, 1e-6))))
            eq_k_list.append((H_kj, W_lmmse, gains_d))
        ue_eq_cache[pk_name] = (eq_k_list, sr_sum)

    for _ in range(4):
        info_b = rng.integers(0, 2, size=(C, L_info))
        D_sym = np.zeros((C, N), dtype=np.complex128)
        for k in range(C):
            D_sym[k, pilot_idx] = pilot_vals[k]
            D_sym[k, data_mask] = gray_16qam_mod(conv_encode_r34(info_b[k])[perms[k]])
        # Time-domain stream waveforms S_td[k] = M_mod^H @ D_sym[k]
        S_td = D_sym @ M_mod.conj()  # (C, N)

        l_tar = int(rng.integers(2, 6))
        nu_tar = float(rng.uniform(4.0, 12.0)) * rng.choice([-1.0, 1.0])
        nu_bin_true = int(np.round(nu_tar)) % N
        alpha_tar = np.sqrt(snr_tar_samp / 2.0) * (rng.normal() + 1j * rng.normal())
        dop_tar = np.exp(1j * 2 * np.pi * nu_tar * np.arange(N) / N)

        n_ref = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_s0 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_s1 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_ues_sym = np.sqrt(sigma2_cu / 2.0) * (rng.normal(size=(C, N)) + 1j * rng.normal(size=(C, N)))

        # Compute UE FER once per unique precoder!
        fer_by_pk = {}
        for pk_name in prec_map:
            eq_k_list, _ = ue_eq_cache[pk_name]
            errs = 0
            for k in range(C):
                H_kj, W_lmmse, gains_d = eq_k_list[k]
                z_k = sum(H_kj[j] @ D_sym[j] for j in range(C)) + n_ues_sym[k]
                # Subtract own known pilot contribution
                z_k_nop = z_k - H_kj[k][:, pilot_idx] @ pilot_vals[k]
                d_hat = (W_lmmse.conj().T @ z_k_nop) / np.maximum(gains_d, 1e-6)
                eq_v = np.maximum((1.0 - gains_d) / np.maximum(gains_d, 1e-6), 1e-4)
                llr_u = gray_16qam_llr(d_hat, eq_v)
                dec_u, _ = bcjr_decode_r34(llr_u[inv_perms[k]])
                if np.any(dec_u != info_b[k]):
                    errs += 1
            fer_by_pk[pk_name] = errs / C

        arm_specs = [
            ("HeTao25+2ChR3", "HeTao25", W_ht),
            ("RangLiu26+2ChR3", "RangLiu26", W_rl),
            ("Salman25_R1+2ChR3", "Salman25_R1", W_sal),
            ("SubspaceAlign_LBFGS+2ChR3", "SubspaceAlign_LBFGS", W_sub),
            ("QuotientEigen+LinECA", "QuotientEigen", W_quot),
            ("QuotientEigen+R3", "QuotientEigen", W_quot),
            ("ActiveOracle", "QuotientEigen", W_quot),
        ]

        for aname, pk_name, Warm in arm_specs:
            out[aname]["fer"].append(fer_by_pk[pk_name])
            out[aname]["sr"].append(ue_eq_cache[pk_name][1])

            X = Warm @ S_td
            y_ref = alpha_d * (a_d.conj() @ X) + n_ref
            y_clut = sum(np.roll(H_clut_td[dt] @ X, dt) for dt in range(L_eca) if np.any(H_clut_td[dt] != 0))
            s_t = a_t.conj() @ X
            y_tar = alpha_tar * dop_tar * np.roll(s_t, l_tar)
            g_ref = alpha_d * (a_d.conj() @ Warm)
            G_clut_freq = H_clut_freq_nt @ Warm

            if aname == "ActiveOracle":
                B_act = np.vstack([np.roll(X, dl, axis=1) for dl in range(L_eca)]).T
                Qa, _ = np.linalg.qr(B_act, mode="reduced")
                nrm_t = float(np.real(np.vdot(s_t, s_t))) + 1e-12
                stats_pair = []
                for ys in [y_clut + n_s0, y_clut + y_tar + n_s1]:
                    yr = ys - Qa @ (Qa.conj().T @ ys)
                    rd_map = np.zeros((L_eca - 1, N), dtype=np.float64)
                    for idx_d, dl in enumerate(range(1, L_eca)):
                        rd_map[idx_d, 2:N - 1] = ((np.abs(np.fft.fft(yr * np.conj(np.roll(s_t, dl)))) ** 2) / nrm_t)[2:N - 1]
                    bg = float(np.median(rd_map[:, 2:N - 1]) / np.log(2.0)) + 1e-12
                    nm = rd_map / bg
                    di, fi = divmod(int(np.argmax(nm)), N)
                    stats_pair.append((float(nm[di, fi]), di + 1, fi))
                st0, _, _ = stats_pair[0]
                st1, pk_d, pk_f = stats_pair[1]
                nd1 = C
            elif aname == "QuotientEigen+LinECA":
                st0, _, _, _ = sr_blind_pilot_quotient_r3(y_ref, y_clut + n_s0, M_mod, pilot_idx, pilot_vals[0], perms[0], inv_perms[0], L_eca, N, enable_r3=False)
                st1, pk_d, pk_f, nd1 = sr_blind_pilot_quotient_r3(y_ref, y_clut + y_tar + n_s1, M_mod, pilot_idx, pilot_vals[0], perms[0], inv_perms[0], L_eca, N, enable_r3=False)
            elif aname == "QuotientEigen+R3":
                st0, _, _, _ = sr_blind_pilot_quotient_r3(y_ref, y_clut + n_s0, M_mod, pilot_idx, pilot_vals[0], perms[0], inv_perms[0], L_eca, N, enable_r3=True)
                st1, pk_d, pk_f, nd1 = sr_blind_pilot_quotient_r3(y_ref, y_clut + y_tar + n_s1, M_mod, pilot_idx, pilot_vals[0], perms[0], inv_perms[0], L_eca, N, enable_r3=True)
            else:
                st0, _, _, _ = sr_steelman_2ch_r3(y_ref, y_clut + n_s0, M_mod, g_ref, G_clut_freq, pilot_idx, pilot_vals, perms, inv_perms, L_eca, N)
                st1, pk_d, pk_f, nd1 = sr_steelman_2ch_r3(y_ref, y_clut + y_tar + n_s1, M_mod, g_ref, G_clut_freq, pilot_idx, pilot_vals, perms, inv_perms, L_eca, N)

            dop_diff = min(abs(pk_f - nu_bin_true), N - abs(pk_f - nu_bin_true))
            in_win = (abs(pk_d - l_tar) <= 1) and (dop_diff <= 1)
            out[aname]["h0"].append(st0)
            out[aname]["h1_stat"].append(st1)
            out[aname]["h1_hit"].append(in_win)
            out[aname]["nd"].append(nd1)
    return out


def run_d2d():
    verify_hetao25_normal_point()
    rng = np.random.default_rng(20261228)
    C, N, N_p = 4, 256, 24
    pilot_idx = np.linspace(0, N - 1, N_p, endpoint=False, dtype=int)
    pilot_vals = np.exp(1j * 2 * np.pi * rng.uniform(size=(C, N_p)))
    N_data = N - N_p
    perms = np.array([rng.permutation(4 * N_data) for _ in range(C)])
    inv_perms = np.argsort(perms, axis=1)

    arms = [
        "HeTao25+2ChR3",
        "RangLiu26+2ChR3",
        "Salman25_R1+2ChR3",
        "SubspaceAlign_LBFGS+2ChR3",
        "QuotientEigen+LinECA",
        "QuotientEigen+R3",
        "ActiveOracle",
    ]

    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        for wf in ["AFDM", "OFDM", "DFT-s-OFDM"]:
            cal_tasks = [(810000 + g, wf, 16.0, perms, inv_perms, pilot_idx, pilot_vals) for g in range(96)]
            cal_res = list(ex.map(_worker_dd, cal_tasks))
            thr_map = {}
            for a in arms:
                h0_c = np.sort(np.concatenate([r[a]["h0"] for r in cal_res]))
                thr_map[a] = float(h0_c[min(int(np.ceil(0.99 * (len(h0_c) + 1))) - 1, len(h0_c) - 1)])

            test_tasks = [(820000 + g, wf, 16.0, perms, inv_perms, pilot_idx, pilot_vals) for g in range(96)]
            test_res = list(ex.map(_worker_dd, test_tasks))
            print(f"\n=== Probe d2d (Doubly-Dispersive Nt=16, C=4, Spread=2.0 deg) | Waveform = {wf} | Target CPI SNR = +16.0 dB (N_MC = {96*4}) ===", flush=True)
            for a in arms:
                h0_t = np.concatenate([r[a]["h0"] for r in test_res])
                h1_s = np.concatenate([r[a]["h1_stat"] for r in test_res])
                h1_w = np.concatenate([r[a]["h1_hit"] for r in test_res])
                fer = np.concatenate([r[a]["fer"] for r in test_res])
                sr = np.concatenate([r[a]["sr"] for r in test_res])
                nd = np.concatenate([r[a]["nd"] for r in test_res])
                pfa_r = float(np.mean(h0_t > thr_map[a]))
                pd_w = 100.0 * float(np.mean((h1_s > thr_map[a]) & h1_w))
                print(
                    f"  {a:26s}: Pd_win = {pd_w:5.1f}% (Pfa={pfa_r:.3f}) | "
                    f"DD UE-FER = {np.mean(fer):.4f} | SumRate = {np.mean(sr):5.2f} | AvgDec = {np.mean(nd):.2f}",
                    flush=True,
                )


if __name__ == "__main__":
    t0 = time.time()
    run_d2d()
    print(f"\nElapsed on deinlab: {time.time() - t0:.2f} s", flush=True)
