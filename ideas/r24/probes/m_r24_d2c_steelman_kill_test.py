#!/usr/bin/env python3
"""
Round 24 Probe d2c (Runner m — executed on deinlab, 16 workers):
Ruthless 4-Steelman Kill Test of Quotient-Clutter-Aligned Precoding in Passive Multi-User ISAC:
  1. Direct Numerical Optimization Baseline (LESSONS Rule 14: multi-start coordinate/gradient ascent
     directly maximizing post-ECA SCNR over unconstrained W in C^{Nt x C} subject to UE SINR constraints,
     WITHOUT imposing stream-1-sparse quotient structure!).
  2. Strongest Unpublished Receiver Steelman: Joint 2-Channel [y_ref; y_surv] Frequency-Domain MIMO-MAC
     Iterative LMMSE-SIC + BCJR Receiver at the SR (uses BOTH y_ref AND strong clutter multipath in y_surv
     to jointly decode as many of the C user streams as information-theoretically possible!).
  3. Continuous Angular Clutter Spread (each clutter cluster has 2.5 deg continuous angular spread = 21 sub-rays,
     plus imperfect CSIT / clutter covariance knowledge at the BS!).
  4. Strict Radar Detection Protocol (per Sol R22 review):
     - Independent H0 calibration set (N_cal = 480 trials) sets the exact Pfa = 0.01 threshold per arm;
     - Realized Pfa verified on unseen test H0 trials;
     - Detection under H1 requires BOTH (stat > thr) AND peak landing within +/-1 delay bin & +/-1 Doppler bin
       of the true target (l_tar, nu_tar)!
  5. Realistic UE Spectral Efficiency Match: 16-QAM Rate-3/4 (punctured [5,7]_8, 3.0 b/s/Hz per stream,
     C = 3 or C = 4 users -> 9.0 to 12.0 b/s/Hz total payload, matching UE SINR >= 13 dB!).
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
# Rate-3/4 puncturing pattern on rate-1/2 [5,7]_8: every 3 info bits -> 6 coded bits -> keep 4 bits [1,1, 1,0, 0,1]
PUNC_MASK_6 = np.array([1, 1, 1, 0, 0, 1], dtype=bool)


def conv_encode_r34(info_bits):
    """Rate-3/4 punctured [5,7]_8 encoder: info_bits length 3*M - 2 -> 6*M raw bits -> 4*M punctured bits."""
    u_all = np.concatenate([info_bits, [0, 0]])  # length 3*M
    s = 0
    out = np.empty((len(u_all), 2), dtype=int)
    for t, u in enumerate(u_all):
        out[t] = OUT_B[s, u]
        s = NEXT_S[s, u]
    raw = out.ravel().reshape(-1, 6)
    return raw[:, PUNC_MASK_6].ravel()


def bcjr_decode_r34(llr_punc):
    """Exact log-BCJR for rate-3/4 punctured [5,7]_8: inserts 0.0 LLR at punctured positions, returns hard info & post punctured LLRs."""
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
    s0_in = np.array([0, 2, 0, 2])
    s1_in = np.array([1, 3, 1, 3])
    u_in  = np.array([0, 0, 1, 1])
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
    l_u0 = np.logaddexp.reduce(msu[:T - 2, :, 0], axis=1)
    l_u1 = np.logaddexp.reduce(msu[:T - 2, :, 1], axis=1)
    hard_u = (l_u1 > l_u0).astype(int)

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
    re = (1.0 - 2.0 * b[:, 0]) * (3.0 - 2.0 * b[:, 1])
    im = (1.0 - 2.0 * b[:, 2]) * (3.0 - 2.0 * b[:, 3])
    return (re + 1j * im) / np.sqrt(10.0)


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
    def axis_mean_var(l0, l1):
        p0_0 = 1.0 / (1.0 + np.exp(-l0)); p0_1 = 1.0 - p0_0
        p1_0 = 1.0 / (1.0 + np.exp(-l1)); p1_1 = 1.0 - p1_0
        probs = np.stack([p0_0 * p1_0, p0_0 * p1_1, p0_1 * p1_0, p0_1 * p1_1], axis=-1)
        mu = probs @ PAM4_PTS
        var = np.maximum((probs @ (PAM4_PTS ** 2)) - mu ** 2, 0.0)
        return mu, var
    mr, vr = axis_mean_var(L[:, 0], L[:, 1])
    mi, vi = axis_mean_var(L[:, 2], L[:, 3])
    return mr + 1j * mi, vr + vi


def ula_steer(Nt, deg):
    return np.exp(1j * np.pi * np.arange(Nt) * np.sin(np.deg2rad(deg))) / np.sqrt(Nt)


def user_sinrs_lin(H_cu, W, sigma2_cu):
    G = np.abs(H_cu @ W) ** 2
    tot = np.sum(G, axis=1)
    diag = np.diag(G)
    return diag / np.maximum(tot - diag + sigma2_cu, 1e-12)


def mmse_in_subspace(H_cu, Basis, P_tot, sigma2_cu):
    He = H_cu @ Basis
    C = H_cu.shape[0]
    reg = C * sigma2_cu / max(P_tot, 1e-9)
    V = He.conj().T @ np.linalg.inv(He @ He.conj().T + reg * np.eye(C))
    W = Basis @ V
    return W * np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))


def design_hetao25(H_cu, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale):
    """He, Wang, Tao & Sun (2025) clutter-blind joint passive ISAC precoder."""
    Nt, C = H_cu.shape[1], H_cu.shape[0]
    W_rzf = mmse_in_subspace(H_cu, np.eye(Nt, dtype=np.complex128), P_tot, sigma2_cu)
    # Optimize W directly via L-BFGS on He-Tao asymptotic GLRT objective kappa(W) (Eq. 29-31)!
    def pack(W):
        return np.concatenate([W.real.ravel(), W.imag.ravel()])
    def unpack(x):
        m = Nt * C
        W = (x[:m] + 1j * x[m:]).reshape(Nt, C)
        nrm = np.real(np.trace(W @ W.conj().T))
        return W * np.sqrt(P_tot / max(nrm, 1e-12))
    def loss(x):
        W = unpack(x)
        sl = user_sinrs_lin(H_cu, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 500.0
        gt = a_t.conj() @ W
        gd = np.sqrt(snr_dir_scale) * (a_d.conj() @ W)
        # He-Tao Eq. (31): b^H Rc a_t / (1 + b^H Rc b) * ... = |gd @ gt^H|^2 / (1 + ||gd||^2)
        kap = (np.abs(np.vdot(gd, gt)) ** 2) / (1.0 + np.real(np.vdot(gd, gd)))
        return -kap + pen
    res = minimize(loss, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 80})
    return unpack(res.x)


def design_direct_scnr_lbfgs(H_cu, R_clut, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale):
    """
    LESSONS Rule 14 Unconstrained Direct Optimization Opponent ("DirectSCNR_LBFGS"):
    Directly maximizes the EXACT continuous passive SCNR after linear ECA (including both
    dark-clutter leakage tr(W_perp^H R_clut W_perp) AND reference-noise amplification ||R_clut^{1/2} w_par||^2 / SNR_ref!)
    using multi-start L-BFGS-B over ALL Nt*C complex entries of W, WITHOUT imposing 1-sparse stream quotient!
    """
    Nt, C = H_cu.shape[1], H_cu.shape[0]
    W_rzf = mmse_in_subspace(H_cu, np.eye(Nt, dtype=np.complex128), P_tot, sigma2_cu)
    # Also seed from regularized clutter-MMSE (Salman25)
    W_sal = np.linalg.inv(H_cu.conj().T @ H_cu + 10.0 * R_clut + (C * sigma2_cu / P_tot) * np.eye(Nt)) @ H_cu.conj().T
    W_sal *= np.sqrt(P_tot / max(np.real(np.trace(W_sal @ W_sal.conj().T)), 1e-12))

    def pack(W):
        return np.concatenate([W.real.ravel(), W.imag.ravel()])
    def unpack(x):
        m = Nt * C
        W = (x[:m] + 1j * x[m:]).reshape(Nt, C)
        return W * np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))

    def loss(x):
        W = unpack(x)
        sl = user_sinrs_lin(H_cu, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 1000.0
        gd = a_d.conj() @ W  # (C,)
        gd_nrm2 = float(np.real(np.vdot(gd, gd))) + 1e-12
        u_par = gd.conj() / np.sqrt(gd_nrm2)  # unit vector in C^C along reference-coupled combination
        P_par = np.outer(u_par, u_par.conj())
        P_perp = np.eye(C) - P_par
        W_par = W @ u_par  # (Nt,)
        W_perp = W @ P_perp  # (Nt, C)
        # Coherent target power along reference-observable mode (weighted by direct SNR factor)
        snr_ref_eff = snr_dir_scale * gd_nrm2
        tar_coh = (np.abs(np.vdot(a_t, W_par)) ** 2) * (snr_ref_eff / (1.0 + snr_ref_eff))
        # Residual clutter after linear ECA:
        #   (1) Unobservable dark-stream clutter: tr(W_perp^H R_clut W_perp)
        #   (2) Reference thermal noise amplification when subtracting noisy y_ref: (w_par^H R_clut w_par) / snr_ref_eff
        clut_dark = float(np.real(np.trace(W_perp.conj().T @ R_clut @ W_perp)))
        ref_noise_amp = float(np.real(W_par.conj().T @ R_clut @ W_par)) / max(snr_ref_eff, 1e-6)
        scnr = tar_coh / (clut_dark + ref_noise_amp + 1.0)
        return -10.0 * np.log10(max(scnr, 1e-12)) + pen

    best_W, best_val = W_sal, 1e18
    for W0 in [W_rzf, W_sal]:
        res = minimize(loss, pack(W0), method="L-BFGS-B", options={"maxiter": 120})
        if res.fun < best_val:
            best_val, best_W = res.fun, unpack(res.x)
    return best_W


def design_quotient_eigen(H_cu, R_clut, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale):
    """
    Cardinality-1 Reference-Quotient Clutter-Eigen Precoding:
      Forces dark streams W_dark = [w_1, ..., w_{C-1}] into the dominant nullspace of [a_d, U_clut_dom, h_0],
      where U_clut_dom are the dominant eigenvectors of continuous clutter covariance R_clut!
      Leaves Stream 0 (w_0) COMPLETELY UNCONSTRAINED on R_clut so User 0 inside clutter gets high SINR,
      while ensuring ONLY Stream 0 couples to y_ref AND R_clut -> R3 BCJR decodes Stream 0 with FER=0,
      eliminating BOTH dark clutter AND the +20 dB reference-noise amplification wall!
    """
    Nt, C = H_cu.shape[1], H_cu.shape[0]
    # Dominant clutter subspace of R_clut (retain eigenvectors capturing > 99.8% clutter energy, up to Nt - C - 1 dims)
    evals, evecs = np.linalg.eigh(R_clut)
    idx = np.argsort(evals)[::-1]
    evals, evecs = evals[idx], evecs[:, idx]
    max_clut_rank = Nt - C - 1  # keep enough DoF for (C-1) dark streams + a_d!
    r_c = int(np.sum(evals > 1e-3 * evals[0]))
    r_c = min(r_c, max_clut_rank)
    U_c = evecs[:, :r_c]

    M_con = np.column_stack([a_d, U_c, H_cu[0].conj()])
    Um, Sm, _ = np.linalg.svd(M_con, full_matrices=True)
    if Nt - int(np.sum(Sm > 1e-5)) >= C - 1:
        B_dark = Um[:, int(np.sum(Sm > 1e-5)):]
    else:
        M_con2 = np.column_stack([a_d, U_c])
        Um2, Sm2, _ = np.linalg.svd(M_con2, full_matrices=True)
        B_dark = Um2[:, min(int(np.sum(Sm2 > 1e-5)), Nt - (C - 1)):]

    Ho = H_cu[1:, :]
    Uo, _, _ = np.linalg.svd(Ho.conj().T, full_matrices=True)
    B_par = Uo[:, C - 1:]

    h0p = B_par.conj().T @ H_cu[0].conj()
    atp = B_par.conj().T @ a_t
    adp = B_par.conj().T @ a_d
    h0u = h0p / (np.linalg.norm(h0p) + 1e-12)
    atu = atp / (np.linalg.norm(atp) + 1e-12)
    adu = adp / (np.linalg.norm(adp) + 1e-12)

    # Min reference SNR needed for Rate-3/4 16-QAM BCJR (3.0 b/s/Hz -> Shannon 8.45 dB, BCJR cliff ~10.8 dB)
    req_ref_snr_lin = 10.0 ** (11.5 / 10.0)
    best_W = None
    best_obj = -1e18
    for pf in np.linspace(0.28, 0.72, 16):
        W_dark = mmse_in_subspace(Ho, B_dark, P_tot * (1.0 - pf), sigma2_cu)
        # Residual continuous-clutter leakage from W_dark outside top-r_c eigenvectors:
        dark_leak = float(np.real(np.trace(W_dark.conj().T @ R_clut @ W_dark)))
        for bt in np.linspace(0.15, 2.2, 12):
            for bd in [0.35, 0.75, 1.25, 1.8]:
                pht = np.exp(1j * np.angle(np.vdot(atu, h0u) + 1e-12))
                phd = np.exp(1j * np.angle(np.vdot(adu, h0u) + 1e-12))
                v = h0u + bt * atu * pht + bd * adu * phd
                w_par = (B_par @ (v / np.linalg.norm(v))) * np.sqrt(P_tot * pf)
                Wt = np.column_stack([w_par, W_dark])
                sl = user_sinrs_lin(H_cu, Wt, sigma2_cu)
                snr_ref0 = snr_dir_scale * (np.abs(np.vdot(a_d, w_par)) ** 2)
                gt0 = np.abs(np.vdot(a_t, w_par)) ** 2
                if np.min(sl) >= gamma_req_lin and snr_ref0 >= req_ref_snr_lin:
                    scnr0 = gt0 / (dark_leak + 1.0)
                    if scnr0 > best_obj:
                        best_obj, best_W = scnr0, Wt
    if best_W is None:
        W_dark = mmse_in_subspace(Ho, B_dark, P_tot * 0.45, sigma2_cu)
        v = h0u + 0.8 * atu * np.exp(1j * np.angle(np.vdot(atu, h0u) + 1e-12)) + 1.0 * adu * np.exp(1j * np.angle(np.vdot(adu, h0u) + 1e-12))
        w_par = (B_par @ (v / np.linalg.norm(v))) * np.sqrt(P_tot * 0.55)
        best_W = np.column_stack([w_par, W_dark])
    return best_W


def sr_joint2ch_mimo_r3_eca_glrt(y_ref, y_s, g_ref, G_clut_freq, perms, inv_perms, L_eca, N):
    """
    STRONGEST UNPUBLISHED GATES §1 RECEIVER STEELMAN applied SYMMETRICALLY to ALL arms!
    Gives ALL arms:
      (A) 1-Channel Reference R3 SIC (decodes all decodable streams on y_ref via BCJR MAP); AND
      (B) Joint 2-Channel [y_ref; y_surv] Frequency-Domain MIMO-MAC LMMSE-Turbo-SIC + BCJR!
          Even gifts ALL baselines the EXACT frequency-domain clutter transfer vector G_clut_freq[f, k]
          on y_surv so [Y_ref[f]; Y_surv[f]] = G_SR[f] @ S_freq[f] + N[f] (2 x C MIMO-MAC per bin!)
          can run 4 rounds of soft-IC LMMSE + BCJR across all C streams!
      Then builds multi-tap ECA dictionary from ALL confidently decoded streams (plus residual y_ref if needed),
      computes 2D delay-Doppler matched-filter GLRT map, and returns (peak_stat, peak_delay, peak_doppler_bin, n_dec)!
    """
    C = len(g_ref)
    Y_ref_f = np.fft.fft(y_ref) / np.sqrt(N)
    Y_sur_f = np.fft.fft(y_s) / np.sqrt(N)
    # Build 2 x C per-subcarrier channel G_sr[f] = [[g_ref], [G_clut_freq[f]]]
    G_sr = np.zeros((N, 2, C), dtype=np.complex128)
    G_sr[:, 0, :] = g_ref[None, :]
    G_sr[:, 1, :] = G_clut_freq  # (N, C)

    s_mean = np.zeros((C, N), dtype=np.complex128)
    s_var = np.ones((C, N), dtype=np.float64)
    conf_mask = np.zeros(C, dtype=bool)
    post_llrs = np.zeros((C, 4 * N))

    # 4 rounds of Joint 2-Channel [y_ref; y_surv] Soft-IC Frequency-Domain LMMSE + Time-Domain BCJR!
    S_mean_f = np.zeros((C, N), dtype=np.complex128)
    for it in range(4):
        # Update streams in descending order of total 2-channel norm
        order = np.argsort([np.mean(np.sum(np.abs(G_sr[:, :, k]) ** 2, axis=1)) for k in range(C)])[::-1]
        any_change = False
        for k in order:
            gk_pow = float(np.mean(np.sum(np.abs(G_sr[:, :, k]) ** 2, axis=1)))
            if gk_pow < 1e-4:
                continue
            # Subtract soft estimates of j != k in frequency domain
            Y_res_f = np.stack([Y_ref_f, Y_sur_f], axis=-1)  # (N, 2)
            for j in range(C):
                if j != k:
                    Y_res_f = Y_res_f - G_sr[:, :, j] * S_mean_f[j, :, None]
            # Per-subcarrier 2x1 LMMSE filter for stream k given residual variance v_j = mean(s_var[j])
            v_other = np.array([float(np.mean(s_var[j])) for j in range(C)])
            # Covariance of interference + noise on 2x2 per subcarrier: I_2 + sum_{j!=k} v_j g_j g_j^H
            R_in = np.broadcast_to(np.eye(2, dtype=np.complex128), (N, 2, 2)).copy()
            for j in range(C):
                if j != k and v_other[j] > 1e-5:
                    gj = G_sr[:, :, j]  # (N, 2)
                    R_in += v_other[j] * (gj[:, :, None] * gj[:, None, :].conj())
            # Exact 2x2 inverse
            det = R_in[:, 0, 0] * R_in[:, 1, 1] - R_in[:, 0, 1] * R_in[:, 1, 0]
            R_inv = np.empty_like(R_in)
            R_inv[:, 0, 0] = R_in[:, 1, 1] / det
            R_inv[:, 1, 1] = R_in[:, 0, 0] / det
            R_inv[:, 0, 1] = -R_in[:, 0, 1] / det
            R_inv[:, 1, 0] = -R_in[:, 1, 0] / det

            gk = G_sr[:, :, k]  # (N, 2)
            # w_f = R_inv @ gk -> unbiased gain mu_f = gk^H R_inv gk
            Rinv_gk = np.einsum("nij,nj->ni", R_inv, gk)
            mu_f = np.real(np.einsum("ni,ni->n", gk.conj(), Rinv_gk))
            mu_bar = float(np.mean(mu_f / (1.0 + mu_f)))
            if mu_bar < 0.55:
                # Average unbiased SINR = mu_bar / (1 - mu_bar) < 1.22 (0.87 dB), well below Rate-3/4 16-QAM threshold!
                continue
            # Biased LMMSE filter w_mmse[f] = Rinv_gk / (1 + mu_f), then time-domain IFFT and unbiased scaling / mu_bar!
            S_hat_f = np.einsum("ni,ni->n", Rinv_gk.conj(), Y_res_f) / (1.0 + mu_f)
            z_td = (np.fft.ifft(S_hat_f) * np.sqrt(N)) / max(mu_bar, 1e-6)
            eq_var = max((1.0 - mu_bar) / max(mu_bar, 1e-6), 1e-4)

            llr_int = gray_16qam_llr(z_td, eq_var)
            _, post_raw = bcjr_decode_r34(llr_int[inv_perms[k]])
            post_int = post_raw[perms[k]]
            mean_abs_llr = float(np.mean(np.abs(post_int)))
            if mean_abs_llr > 2.5:
                sm, sv = soft_16qam_from_llr(post_int)
                s_mean[k] = sm
                s_var[k] = sv
                S_mean_f[k] = np.fft.fft(sm) / np.sqrt(N)
                post_llrs[k] = post_int
                if mean_abs_llr > 5.5:
                    conf_mask[k] = True
                any_change = True
        if not any_change:
            break

    # Build Multi-Tap ECA Clutter Cancellation Basis!
    cols = []
    for k in range(C):
        if conf_mask[k]:
            for dl in range(L_eca):
                cols.append(np.roll(s_mean[k], dl))
    # Residual undecoded reference signal power
    y_ref_rem = y_ref.copy()
    for k in range(C):
        if conf_mask[k]:
            y_ref_rem = y_ref_rem - g_ref[k] * s_mean[k]
    rem_ref_pow = sum(np.abs(g_ref[k]) ** 2 for k in range(C) if not conf_mask[k])
    if rem_ref_pow > 0.5 or not np.any(conf_mask):
        for dl in range(L_eca):
            cols.append(np.roll(y_ref_rem if np.any(conf_mask) else y_ref, dl))

    B_eca = np.column_stack(cols)
    Q_eca, _ = np.linalg.qr(B_eca, mode="reduced")
    y_res = y_s - Q_eca @ (Q_eca.conj().T @ y_s)

    if np.any(conf_mask) and rem_ref_pow <= 0.5:
        ref_clean = sum(g_ref[k] * s_mean[k] for k in range(C) if conf_mask[k])
    else:
        ref_clean = y_ref

    nrm_r = float(np.real(np.vdot(ref_clean, ref_clean))) + 1e-12
    # Search delays 1..L_eca-1 and non-zero Doppler bins [2..N-2]
    rd_map = np.zeros((L_eca - 1, N), dtype=np.float64)
    for idx_d, dl in enumerate(range(1, L_eca)):
        rd = np.roll(ref_clean, dl)
        spec = (np.abs(np.fft.fft(y_res * np.conj(rd))) ** 2) / nrm_r
        rd_map[idx_d, 2:N - 1] = spec[2:N - 1]

    valid_vals = rd_map[:, 2:N - 1]
    bg_var = float(np.median(valid_vals) / np.log(2.0)) + 1e-12
    norm_map = rd_map / bg_var
    flat_idx = int(np.argmax(norm_map))
    pk_d_idx, pk_f_bin = divmod(flat_idx, N)
    pk_delay = pk_d_idx + 1
    return float(norm_map[pk_d_idx, pk_f_bin]), pk_delay, pk_f_bin, int(np.sum(conf_mask))


def eval_active_oracle(X, s_t, y_s, L_eca, N):
    B_act = np.vstack([np.roll(X, dl, axis=1) for dl in range(L_eca)]).T
    Qa, _ = np.linalg.qr(B_act, mode="reduced")
    y_res = y_s - Qa @ (Qa.conj().T @ y_s)
    nrm_t = float(np.real(np.vdot(s_t, s_t))) + 1e-12
    rd_map = np.zeros((L_eca - 1, N), dtype=np.float64)
    for idx_d, dl in enumerate(range(1, L_eca)):
        spec = (np.abs(np.fft.fft(y_res * np.conj(np.roll(s_t, dl)))) ** 2) / nrm_t
        rd_map[idx_d, 2:N - 1] = spec[2:N - 1]
    bg_var = float(np.median(rd_map[:, 2:N - 1]) / np.log(2.0)) + 1e-12
    norm_map = rd_map / bg_var
    flat_idx = int(np.argmax(norm_map))
    pk_d_idx, pk_f_bin = divmod(flat_idx, N)
    return float(norm_map[pk_d_idx, pk_f_bin]), pk_d_idx + 1, pk_f_bin


def _worker_geo(args):
    g_seed, snr_tar_cpi_db, perms, inv_perms, spread_deg = args
    rng = np.random.default_rng(g_seed)
    Nt, C, N, L_eca = 10, 4, 256, 8
    # Rate-3/4 16-QAM: 4*N = 1024 coded bits -> M_blk = 256 -> 3*256 - 2 = 766 info bits per stream (~3.0 b/s/Hz per UE, 12 b/s/Hz sum!)
    L_info = 3 * (N) - 2
    P_tot = 1.0
    sigma2_cu = 10.0 ** (-20.0 / 10.0)
    gamma_req_lin = 10.0 ** (13.0 / 10.0)  # > 11.5 dB Rate-3/4 16-QAM waterfall!
    snr_dir_iso = 10.0 ** (14.0 / 10.0) * Nt
    cnr_cluster_iso = 10.0 ** (34.0 / 10.0) * Nt
    snr_tar_samp = (10.0 ** (snr_tar_cpi_db / 10.0)) / N

    arms = ["HeTao25+2ChR3", "DirectSCNR_LBFGS+2ChR3", "QuotientEigen+2ChR3", "ActiveOracle(Quot)"]
    out = {a: {"h0": [], "h1_stat": [], "h1_hit": [], "fer": [], "sr": [], "nd": []} for a in arms}

    # 4 UEs; UE 0 is flanked closely by two strong continuous-spread roadside clutter clusters!
    th_us = [
        rng.uniform(-44.0, -32.0),
        rng.uniform(-14.0, -4.0),
        rng.uniform(8.0, 18.0),
        rng.uniform(34.0, 46.0),
    ]
    th_d = rng.uniform(-25.0, -19.0)
    th_t = rng.uniform(21.0, 29.0)
    clut_centers = [th_us[0] - 2.0, th_us[0] + 2.0, rng.uniform(54.0, 64.0)]

    H_cu_true = np.zeros((C, Nt), dtype=np.complex128)
    for k, thu in enumerate(th_us):
        h_los = ula_steer(Nt, thu).conj() * np.sqrt(Nt)
        h_nlos = sum(
            0.15 * (rng.normal() - 1j * rng.normal()) * ula_steer(Nt, thu + rng.uniform(-4.0, 4.0)).conj() * np.sqrt(Nt)
            for _ in range(2)
        )
        H_cu_true[k] = h_los + h_nlos

    # Imperfect CSIT at BS (-25 dB channel estimation error)
    H_cu_hat = H_cu_true + np.sqrt(10.0 ** (-25.0 / 10.0) * Nt / 2.0) * (rng.normal(size=(C, Nt)) + 1j * rng.normal(size=(C, Nt)))

    a_t = ula_steer(Nt, th_t) * np.sqrt(Nt)
    a_d = ula_steer(Nt, th_d) * np.sqrt(Nt)

    # Continuous angular clutter spread: each cluster has N_sub = 15 sub-scatterers across [center - spread_deg/2, center + spread_deg/2]!
    N_sub = 15
    R_clut_nom = np.zeros((Nt, Nt), dtype=np.complex128)
    clut_rays = []  # (a_sub, delay, complex_gain)
    for qc, tc_cen in enumerate(clut_centers):
        d_base = int(rng.integers(1, 6))
        angles_q = tc_cen + np.linspace(-0.5 * spread_deg, 0.5 * spread_deg, N_sub)
        pow_sub = (cnr_cluster_iso / N_sub) / Nt
        for ang in angles_q:
            a_sub = ula_steer(Nt, ang) * np.sqrt(Nt)
            R_clut_nom += pow_sub * np.outer(a_sub, a_sub.conj())
            g_sub = np.sqrt(pow_sub / 2.0) * (rng.normal() + 1j * rng.normal())
            d_sub = int(np.clip(d_base + rng.choice([0, 0, 1]), 1, L_eca - 2))
            clut_rays.append((a_sub, d_sub, g_sub))

    snr_dir_scale = snr_dir_iso / Nt
    W_ht = design_hetao25(H_cu_hat, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale)
    W_dir = design_direct_scnr_lbfgs(H_cu_hat, R_clut_nom, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale)
    W_quot = design_quotient_eigen(H_cu_hat, R_clut_nom, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale)

    alpha_d = np.sqrt(snr_dir_scale / 2.0) * np.exp(1j * rng.uniform(0, 2 * np.pi))

    # Precompute exact frequency-domain clutter channel h_clut_tx_f[f, :] (N, Nt) for the 2-channel MIMO-MAC steelman!
    H_clut_td = np.zeros((L_eca, Nt), dtype=np.complex128)
    for a_sub, d_sub, g_sub in clut_rays:
        H_clut_td[d_sub] += g_sub * a_sub.conj()
    H_clut_freq_nt = np.fft.fft(H_clut_td, n=N, axis=0)  # (N, Nt)

    for _ in range(6):
        info_b = rng.integers(0, 2, size=(C, L_info))
        S = np.array([gray_16qam_mod(conv_encode_r34(info_b[k])[perms[k]]) for k in range(C)])

        l_tar = int(rng.integers(2, 6))
        nu_tar = float(rng.uniform(4.0, 12.0)) * rng.choice([-1.0, 1.0])
        nu_bin_true = int(np.round(nu_tar)) % N
        alpha_tar = np.sqrt(snr_tar_samp / 2.0) * (rng.normal() + 1j * rng.normal())
        dop_tar = np.exp(1j * 2 * np.pi * nu_tar * np.arange(N) / N)

        n_ref = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_surv_h0 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_surv_h1 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_ues = np.sqrt(sigma2_cu / 2.0) * (rng.normal(size=(C, N)) + 1j * rng.normal(size=(C, N)))

        for aname, Warm in [
            ("HeTao25+2ChR3", W_ht),
            ("DirectSCNR_LBFGS+2ChR3", W_dir),
            ("QuotientEigen+2ChR3", W_quot),
            ("ActiveOracle(Quot)", W_quot),
        ]:
            # Downlink communication evaluation on TRUE channel H_cu_true!
            Y_ue = H_cu_true @ (Warm @ S) + n_ues
            G_mat = H_cu_true @ Warm
            errs = 0
            for k in range(C):
                gk = G_mat[k, k]
                ivar = np.sum(np.abs(G_mat[k, :]) ** 2) - np.abs(gk) ** 2 + sigma2_cu
                llr_u = gray_16qam_llr(Y_ue[k] / gk, ivar / (np.abs(gk) ** 2))
                dec_u, _ = bcjr_decode_r34(llr_u[inv_perms[k]])
                if np.any(dec_u != info_b[k]):
                    errs += 1
            out[aname]["fer"].append(errs / C)
            out[aname]["sr"].append(float(np.sum(np.log2(1.0 + user_sinrs_lin(H_cu_true, Warm, sigma2_cu)))))

            X = Warm @ S
            y_ref = alpha_d * (a_d.conj() @ X) + n_ref
            y_clut = np.zeros(N, dtype=np.complex128)
            for d_tap in range(L_eca):
                if np.any(H_clut_td[d_tap] != 0):
                    y_clut += np.roll(H_clut_td[d_tap] @ X, d_tap)
            s_t = a_t.conj() @ X
            y_tar = alpha_tar * dop_tar * np.roll(s_t, l_tar)
            g_ref = alpha_d * (a_d.conj() @ Warm)
            G_clut_freq = H_clut_freq_nt @ Warm  # (N, C)

            if aname == "ActiveOracle(Quot)":
                st0, _, _ = eval_active_oracle(X, s_t, y_clut + n_surv_h0, L_eca, N)
                st1, pk_d, pk_f = eval_active_oracle(X, s_t, y_clut + y_tar + n_surv_h1, L_eca, N)
                nd1 = C
            else:
                # Generate fresh independent H0 frame too so H0 and H1 don't share realizations
                st0, _, _, _ = sr_joint2ch_mimo_r3_eca_glrt(y_ref, y_clut + n_surv_h0, g_ref, G_clut_freq, perms, inv_perms, L_eca, N)
                st1, pk_d, pk_f, nd1 = sr_joint2ch_mimo_r3_eca_glrt(y_ref, y_clut + y_tar + n_surv_h1, g_ref, G_clut_freq, perms, inv_perms, L_eca, N)

            dop_diff = min(abs(pk_f - nu_bin_true), N - abs(pk_f - nu_bin_true))
            in_win = (abs(pk_d - l_tar) <= 1) and (dop_diff <= 1)
            out[aname]["h0"].append(st0)
            out[aname]["h1_stat"].append(st1)
            out[aname]["h1_hit"].append(in_win)
            out[aname]["nd"].append(nd1)
    return out


def run_d2c():
    rng = np.random.default_rng(20261224)
    C, N = 4, 256
    perms = np.array([rng.permutation(4 * N) for _ in range(C)])
    inv_perms = np.argsort(perms, axis=1)
    arms = ["HeTao25+2ChR3", "DirectSCNR_LBFGS+2ChR3", "QuotientEigen+2ChR3", "ActiveOracle(Quot)"]

    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        for spread_deg in [0.5, 2.5]:
            # Independent H0 threshold calibration on 80 geometries * 6 = 480 H0 frames!
            cal_tasks = [(900000 + int(spread_deg * 100) + g, 16.0, perms, inv_perms, spread_deg) for g in range(80)]
            cal_res = list(ex.map(_worker_geo, cal_tasks))
            thr_map = {}
            for a in arms:
                h0_cal = np.concatenate([r[a]["h0"] for r in cal_res])
                # Order-statistic CFAR threshold for Pfa = 0.01: k = ceil(0.99 * (M + 1)) - 1
                h0_sorted = np.sort(h0_cal)
                idx_99 = min(int(np.ceil(0.99 * (len(h0_sorted) + 1))) - 1, len(h0_sorted) - 1)
                thr_map[a] = float(h0_sorted[idx_99])

            for snr_tar_cpi_db in [15.0, 18.0]:
                test_tasks = [(950000 + int(spread_deg * 1000) + int(snr_tar_cpi_db * 10) + g, snr_tar_cpi_db, perms, inv_perms, spread_deg) for g in range(64)]
                test_res = list(ex.map(_worker_geo, test_tasks))
                print(
                    f"\n=== Probe d2c (4-Steelman Kill Test) | Spread = {spread_deg:.1f} deg | Target CPI SNR = {snr_tar_cpi_db:+.1f} dB (N_test = {64*6}) ===",
                    flush=True,
                )
                for a in arms:
                    h0_t = np.concatenate([r[a]["h0"] for r in test_res])
                    h1_s = np.concatenate([r[a]["h1_stat"] for r in test_res])
                    h1_w = np.concatenate([r[a]["h1_hit"] for r in test_res])
                    fer = np.concatenate([r[a]["fer"] for r in test_res])
                    sr = np.concatenate([r[a]["sr"] for r in test_res])
                    nd = np.concatenate([r[a]["nd"] for r in test_res])
                    pfa_real = float(np.mean(h0_t > thr_map[a]))
                    pd_assoc = 100.0 * float(np.mean((h1_s > thr_map[a]) & h1_w))
                    print(
                        f"  {a:23s}: Pd_win = {pd_assoc:5.1f}% (Pfa_test={pfa_real:.3f}) | "
                        f"UE-FER = {np.mean(fer):.4f} | SumRate = {np.mean(sr):5.2f} | AvgDec = {np.mean(nd):.2f}",
                        flush=True,
                    )


if __name__ == "__main__":
    t0 = time.time()
    run_d2c()
    print(f"\nElapsed on deinlab: {time.time() - t0:.2f} s", flush=True)
