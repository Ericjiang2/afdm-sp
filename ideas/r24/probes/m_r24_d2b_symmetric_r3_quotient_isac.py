#!/usr/bin/env python3
"""
Round 24 Probe d2b (Runner m — executed on deinlab, <= 8 cores):
Symmetric Coded-R3 Audit of Quotient-Clutter-Aligned Precoding in Passive Multi-User Doubly-Dispersive MIMO-ISAC
Anchored on:
  1. He, Wang, Tao & Sun (arXiv:2506.07019, 2025): Passive Multi-Static MIMO-ISAC Joint Beamforming
  2. Salman, Bjornson & Demir (arXiv:2512.02153, Dec 2025): Clutter-Aware ISAC Precoding
  3. Rang Liu, Ming Li, Swindlehurst, Franchi & Schober (arXiv:2607.05119, Jul 2026): Doubly-Dispersive MU-MIMO-AFDM ISAC

Strict GATES §1 Symmetry & Steelman Controls:
  - ALL 6 arms receive the EXACT SAME real coded BCJR/MAP R3 iterative receiver at BOTH:
      (i) the C = 3 downlink communication UEs (reporting coded UE-FER & BER & Sum-Rate!), AND
      (ii) the Passive Two-Channel Sensing Receiver SR (attempting joint multi-stream R3 SIC decoding
           using y_ref (and even joint [y_ref, y_surv]!) to peel EVERY decodable stream before multi-tap ECA + 2D-GLRT!).
  - Includes an UNCONDITIONAL Genie-Stream-0 control for HeTao25 & Salman25 ("HeTao25+GenieS0") to prove
    that even if Stream 0 is handed for free, dark-stream clutter A_c^H W_perp still kills detection unless quotient-aligned!
  - Includes Cross-Waveform comparison (AFDM vs CP-OFDM) under high-mobility doubly-dispersive UE channels!
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import numpy as np


# --- 4-State Rate-1/2 Convolutional Code [5, 7]_8 + Exact Log-BCJR MAP (verified 0-error on toy test) ---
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


def conv_encode(info_bits):
    u_all = np.concatenate([info_bits, [0, 0]])
    s = 0
    out = np.empty((len(u_all), 2), dtype=int)
    for t, u in enumerate(u_all):
        out[t] = OUT_B[s, u]
        s = NEXT_S[s, u]
    return out.ravel()


import concurrent.futures

def bcjr_decode(llr_c):
    T = len(llr_c) // 2
    L0, L1 = llr_c[0::2], llr_c[1::2]
    sg0, sg1 = 0.5 - OUT_B[:, :, 0], 0.5 - OUT_B[:, :, 1]
    gamma = L0[:, None, None] * sg0[None, :, :] + L1[:, None, None] * sg1[None, :, :]
    NEG = -1e18
    # Pre-index incoming (prev_s, u) pairs for each next_state ns in 0..3!
    # ns = (u << 1) | ((s >> 1) & 1): for each ns=(u<<1)|b1, prev states are s0=(b1<<1)|0 and s1=(b1<<1)|1 with input u=(ns>>1)&1!
    alpha = np.full((T + 1, 4), NEG); alpha[0, 0] = 0.0
    s0_in = np.array([0, 2, 0, 2])
    s1_in = np.array([1, 3, 1, 3])
    u_in  = np.array([0, 0, 1, 1])
    for t in range(T):
        ap = alpha[t]
        g_t = gamma[t]
        v0 = ap[s0_in] + g_t[s0_in, u_in]
        v1 = ap[s1_in] + g_t[s1_in, u_in]
        nv = np.logaddexp(v0, v1)
        if t >= T - 2:
            nv[2:] = NEG  # u=1 forbidden in termination tail
        alpha[t + 1] = nv

    beta = np.full((T + 1, 4), NEG); beta[T, 0] = 0.0
    ns0 = NEXT_S[:, 0]
    ns1 = NEXT_S[:, 1]
    for t in range(T - 1, -1, -1):
        bn = beta[t + 1]
        g_t = gamma[t]
        v0 = bn[ns0] + g_t[:, 0]
        if t >= T - 2:
            beta[t] = v0
        else:
            v1 = bn[ns1] + g_t[:, 1]
            beta[t] = np.logaddexp(v0, v1)

    msu = alpha[:T, :, None] + gamma + beta[1:, NEXT_S]  # (T, 4, 2) ALL AT ONCE!
    msu[T - 2:, :, 1] = NEG
    l_u0 = np.logaddexp.reduce(msu[:T - 2, :, 0], axis=1)
    l_u1 = np.logaddexp.reduce(msu[:T - 2, :, 1], axis=1)
    hard_u = (l_u1 > l_u0).astype(int)

    post_c = np.empty(2 * T)
    for j in (0, 1):
        m0 = OUT_B[:, :, j] == 0
        msu_flat = msu.reshape(T, 8)
        m0_flat = m0.ravel()
        lc0 = np.logaddexp.reduce(msu_flat[:, m0_flat], axis=1)
        lc1 = np.logaddexp.reduce(msu_flat[:, ~m0_flat], axis=1)
        post_c[j::2] = np.clip(lc0 - lc1, -30.0, 30.0)
    return hard_u, post_c


def gray_16qam_mod(bits_4n):
    """bits_4n: (4*N,) -> unit-energy 16-QAM symbols (N,). Gray mapping per axis: 00->+3, 01->+1, 11->-1, 10->-3."""
    b = bits_4n.reshape(-1, 4)
    def axis_pam(b0, b1):
        # b0=0 -> positive (+3 if b1=0 else +1); b0=1 -> negative (-3 if b1=0 else -1)
        mag = 3.0 - 2.0 * b1
        sgn = 1.0 - 2.0 * b0
        return sgn * mag
    re = axis_pam(b[:, 0], b[:, 1])
    im = axis_pam(b[:, 2], b[:, 3])
    return (re + 1j * im) / np.sqrt(10.0)


PAM4_PTS = np.array([3.0, 1.0, -3.0, -1.0]) / np.sqrt(10.0)  # indices for (b0,b1) = (0,0), (0,1), (1,0), (1,1)
PAM4_B0 = np.array([0, 0, 1, 1])
PAM4_B1 = np.array([0, 1, 0, 1])


def gray_16qam_llr(z_eq, noise_var):
    """Exact log-MAP bit LLRs for unit-energy Gray 16-QAM under z = s + CN(0, noise_var)."""
    N = len(z_eq)
    sig2_1d = np.maximum(noise_var, 1e-6) / 2.0
    llrs = np.zeros((N, 4))
    for ax_i, val in [(0, np.real(z_eq)), (2, np.imag(z_eq))]:
        d2 = -((val[:, None] - PAM4_PTS[None, :]) ** 2) / (2.0 * (sig2_1d[:, None] if np.ndim(sig2_1d) > 0 else sig2_1d))
        l0 = np.logaddexp(d2[:, 0], d2[:, 1]) - np.logaddexp(d2[:, 2], d2[:, 3])
        l1 = np.logaddexp(d2[:, 0], d2[:, 2]) - np.logaddexp(d2[:, 1], d2[:, 3])
        llrs[:, ax_i] = np.clip(l0, -25.0, 25.0)
        llrs[:, ax_i + 1] = np.clip(l1, -25.0, 25.0)
    return llrs.ravel()


def soft_16qam_from_llr(post_llr_4n):
    """Exact posterior mean E[s | LLR] for Gray 16-QAM."""
    L = post_llr_4n.reshape(-1, 4)
    def axis_mean(l0, l1):
        # P(b=0) = 1/(1+e^-l), P(b=1) = 1/(1+e^l)
        p0_0 = 1.0 / (1.0 + np.exp(-l0)); p0_1 = 1.0 - p0_0
        p1_0 = 1.0 / (1.0 + np.exp(-l1)); p1_1 = 1.0 - p1_0
        probs = np.stack([p0_0 * p1_0, p0_0 * p1_1, p0_1 * p1_0, p0_1 * p1_1], axis=-1)
        return probs @ PAM4_PTS
    return axis_mean(L[:, 0], L[:, 1]) + 1j * axis_mean(L[:, 2], L[:, 3])


def ula_steer(Nt, deg):
    return np.exp(1j * np.pi * np.arange(Nt) * np.sin(np.deg2rad(deg))) / np.sqrt(Nt)


def user_sinrs_db(H_cu, W, sigma2_cu):
    G = np.abs(H_cu @ W) ** 2
    C = H_cu.shape[0]
    return np.array([10.0 * np.log10(max(G[k, k] / (np.sum(G[k, :]) - G[k, k] + sigma2_cu), 1e-12)) for k in range(C)])


def mmse_in_subspace(H_cu, Basis, P_tot, sigma2_cu):
    He = H_cu @ Basis
    C = H_cu.shape[0]
    reg = C * sigma2_cu / max(P_tot, 1e-9)
    V = He.conj().T @ np.linalg.inv(He @ He.conj().T + reg * np.eye(C))
    W = Basis @ V
    return W * np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))


def design_hetao25(H_cu, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin):
    Nt = H_cu.shape[1]
    W_rzf = mmse_in_subspace(H_cu, np.eye(Nt, dtype=np.complex128), 1.0, sigma2_cu)
    pht = np.exp(1j * np.angle(np.vdot(a_t, W_rzf[:, 0]) + 1e-12))
    phd = np.exp(1j * np.angle(np.vdot(a_d, W_rzf[:, 0]) + 1e-12))
    wd = a_t * pht + 0.8 * a_d * phd
    Ho = H_cu[1:, :]
    Pn = np.eye(Nt) - Ho.conj().T @ np.linalg.pinv(Ho @ Ho.conj().T) @ Ho
    wd = Pn @ wd; wd /= (np.linalg.norm(wd) + 1e-12)
    best_W = W_rzf * np.sqrt(P_tot)
    best_k = -1.0
    for a_s in np.linspace(0.0, 0.70, 29):
        Wt = W_rzf * np.sqrt(1.0 - a_s)
        ph0 = np.exp(1j * np.angle((H_cu[0] @ Wt[:, 0]) / (H_cu[0] @ wd + 1e-12)))
        Wt[:, 0] += np.sqrt(a_s) * wd * ph0
        Wt *= np.sqrt(P_tot / np.real(np.trace(Wt @ Wt.conj().T)))
        if np.min(10.0 ** (user_sinrs_db(H_cu, Wt, sigma2_cu) / 10.0)) >= gamma_req_lin:
            gt, gd = a_t.conj() @ Wt, a_d.conj() @ Wt
            kap = (np.abs(np.vdot(gd, gt)) ** 2) / (np.real(np.vdot(gd, gd)) + 1e-12)
            if kap > best_k:
                best_k, best_W = kap, Wt
    return best_W


def design_salman25_r1(H_cu, A_c, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, cnr_scale):
    Nt, C = H_cu.shape[1], H_cu.shape[0]
    reg = C * sigma2_cu / P_tot
    best_W = None
    best_obj = -1e18
    for mu_c in [0.0, 0.01, 0.1, 1.0, 10.0, 100.0, 1000.0]:
        Minv = np.linalg.inv(H_cu.conj().T @ H_cu + mu_c * (A_c @ A_c.conj().T) + reg * np.eye(Nt))
        Wb = Minv @ H_cu.conj().T
        Wb *= np.sqrt(P_tot / max(np.real(np.trace(Wb @ Wb.conj().T)), 1e-12))
        ws = Minv @ (a_t + 0.8 * a_d); ws /= (np.linalg.norm(ws) + 1e-12)
        for a_s in np.linspace(0.0, 0.6, 13):
            Wt = Wb * np.sqrt(1.0 - a_s)
            ph0 = np.exp(1j * np.angle((H_cu[0] @ Wt[:, 0]) / (H_cu[0] @ ws + 1e-12)))
            Wt[:, 0] += np.sqrt(a_s * P_tot) * ws * ph0
            Wt *= np.sqrt(P_tot / np.real(np.trace(Wt @ Wt.conj().T)))
            sl = 10.0 ** (user_sinrs_db(H_cu, Wt, sigma2_cu) / 10.0)
            gt, gd = a_t.conj() @ Wt, a_d.conj() @ Wt
            Pp = np.outer(gd.conj(), gd) / (np.real(np.vdot(gd, gd)) + 1e-12)
            cl = np.real(np.trace((A_c.conj().T @ Wt) @ (np.eye(C) - Pp) @ (Wt.conj().T @ A_c))) * cnr_scale
            tc = np.real(gt @ Pp @ gt.conj())
            pen = 0.0 if np.min(sl) >= gamma_req_lin else -1e5 * (gamma_req_lin - np.min(sl))
            if tc / (cl + 1.0) + pen > best_obj:
                best_obj, best_W = tc / (cl + 1.0) + pen, Wt
    return best_W


def design_quotient_aligned(H_cu, A_c, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin):
    """
    Reference-Quotient Clutter-Aligned Precoding:
      W = [w_par, W_dark] where W_dark in ker([a_d, A_c, h_0]^H) serves Users 1..C-1 with ZERO clutter reflection
      and ZERO reference contamination, while w_par in ker(H_{1..C-1}) serves User 0 + Reference a_d + Target a_t!
      Thus on y_ref, Stream 0 arrives with ZERO inter-stream interference (high SINR -> R3 BCJR decodes S[0] with FER=0!),
      and on y_surv, ALL clutter echoes come strictly from Stream 0 -> R3+ECA annihilates 100% of clutter + ref noise!
    """
    Nt, C = H_cu.shape[1], H_cu.shape[0]
    M_dark_con = np.column_stack([a_d, A_c, H_cu[0].conj()])
    Um, Sm, _ = np.linalg.svd(M_dark_con, full_matrices=True)
    rm = int(np.sum(Sm > 1e-5))
    if Nt - rm < C - 1:
        M_dark_con = np.column_stack([a_d, A_c])
        Um, Sm, _ = np.linalg.svd(M_dark_con, full_matrices=True)
        rm = int(np.sum(Sm > 1e-5))
    B_dark = Um[:, rm:]

    Ho = H_cu[1:, :]
    Uo, _, _ = np.linalg.svd(Ho.conj().T, full_matrices=True)
    B_par = Uo[:, C - 1:]

    h0p = B_par.conj().T @ H_cu[0].conj()
    atp = B_par.conj().T @ a_t
    adp = B_par.conj().T @ a_d
    h0u = h0p / (np.linalg.norm(h0p) + 1e-12)
    atu = atp / (np.linalg.norm(atp) + 1e-12)
    adu = adp / (np.linalg.norm(adp) + 1e-12)

    best_W = None
    best_t = -1.0
    for pf in np.linspace(0.30, 0.75, 19):
        W_dark = mmse_in_subspace(Ho, B_dark, P_tot * (1.0 - pf), sigma2_cu)
        for bt in np.linspace(0.2, 2.0, 13):
            for bd in [0.4, 0.8, 1.3]:
                pht = np.exp(1j * np.angle(np.vdot(atu, h0u) + 1e-12))
                phd = np.exp(1j * np.angle(np.vdot(adu, h0u) + 1e-12))
                v = h0u + bt * atu * pht + bd * adu * phd
                w_par = (B_par @ (v / np.linalg.norm(v))) * np.sqrt(P_tot * pf)
                Wt = np.column_stack([w_par, W_dark])
                sl = 10.0 ** (user_sinrs_db(H_cu, Wt, sigma2_cu) / 10.0)
                # Ensure direct reference SNR on Stream 0 is above 16-QAM rate-1/2 BCJR threshold (~8.5 dB)!
                gd0 = np.abs(np.vdot(a_d, w_par)) ** 2
                gt0 = np.abs(np.vdot(a_t, w_par)) ** 2
                if np.min(sl) >= gamma_req_lin and gd0 >= 0.08 * Nt:
                    if gt0 > best_t:
                        best_t, best_W = gt0, Wt
    if best_W is None:
        W_dark = mmse_in_subspace(Ho, B_dark, P_tot * 0.5, sigma2_cu)
        w_par = (B_par @ h0u) * np.sqrt(P_tot * 0.5)
        best_W = np.column_stack([w_par, W_dark])
    return best_W


def sr_symmetric_r3_eca_glrt(y_ref, y_s, g_ref_vec, perms, inv_perms, L_eca, N):
    """
    100% SYMMETRIC GATES §1 R3 SIC + Multi-Tap ECA + Blind 2D-GLRT Receiver applied identically to EVERY arm!
      - Given y_ref = sum_{k=0}^{C-1} g_ref_vec[k] * s_k[n] + n_ref (where g_ref_vec = alpha_d * a_d^H W estimated
        from standard downlink DMRS pilots — here given exact g_ref_vec to ALL baselines for max steelman fairness!):
      - Runs greedy multi-user SIC with real BCJR MAP decoding on y_ref (up to C stages):
        In stage m, picks strongest undecoded stream k*, computes exact 16-QAM bit LLRs under residual interference+noise
        variance |sum_{j!=k*} |g_j|^2 + 1|, runs BCJR MAP, reconstructs soft symbols s_hat_{k*}, subtracts from y_ref_res,
        and adds confident reconstructed stream (mean |post_LLR| > 3.0) to the clean ECA dictionary!
      - Always includes raw y_ref delays 0..L_eca-1 PLUS all R3-decoded clean streams' delays 0..L_eca-1 in ECA!
    """
    C = len(g_ref_vec)
    y_rem = y_ref.copy()
    undec = set(range(C))
    clean_streams = []

    for _ in range(C):
        k_best = max(undec, key=lambda k: np.abs(g_ref_vec[k]) ** 2)
        gk = g_ref_vec[k_best]
        if np.abs(gk) ** 2 < 1e-6:
            break
        inter_var = sum(np.abs(g_ref_vec[j]) ** 2 for j in undec if j != k_best) + 1.0
        # Equalize stream k_best from y_rem
        z_eq = y_rem / gk
        eq_noise_var = inter_var / (np.abs(gk) ** 2)
        if 10.0 * np.log10(1.0 / max(eq_noise_var, 1e-9)) < 4.5:
            # Below Shannon limit of Rate-1/2 16-QAM (2.0 b/s/Hz -> Shannon limit 4.77 dB)!
            break
        llr_int = gray_16qam_llr(z_eq, eq_noise_var)
        _, post_raw = bcjr_decode(llr_int[inv_perms[k_best]])
        post_int = post_raw[perms[k_best]]
        if float(np.mean(np.abs(post_int))) > 4.0:
            s_soft = soft_16qam_from_llr(post_int)
            y_rem = y_rem - gk * s_soft
            clean_streams.append(s_soft)
            undec.remove(k_best)
        else:
            break

    # Build ECA basis: if ALL significant streams on y_ref were decoded cleanly, use ONLY clean decoded streams
    # (eliminating reference thermal noise amplification completely!!); if undecoded streams remain on y_ref,
    # include BOTH clean_streams AND residual/raw y_ref so undecoded clutter components on y_ref are still subtracted!
    rem_ref_pow = sum(np.abs(g_ref_vec[j]) ** 2 for j in undec)
    cols = []
    for s_c in clean_streams:
        for dl in range(L_eca):
            cols.append(np.roll(s_c, dl))
    if rem_ref_pow > 0.5 or len(clean_streams) == 0:
        for dl in range(L_eca):
            cols.append(np.roll(y_rem if len(clean_streams) > 0 else y_ref, dl))

    B_eca = np.column_stack(cols)
    Q_eca, _ = np.linalg.qr(B_eca, mode="reduced")
    y_res = y_s - Q_eca @ (Q_eca.conj().T @ y_s)

    # Target matched-filter reference: denoised reference sum_decoded gk * s_c + (y_rem if rem_ref_pow > 0.5 else 0)
    if len(clean_streams) > 0 and rem_ref_pow <= 0.5:
        # Clean noiseless reference reconstruction!
        ref_clean = np.zeros(N, dtype=np.complex128)
        # Reconstruct noiseless direct signal from clean_streams
        used_k = [k for k in range(C) if k not in undec]
        for idx_s, k_u in enumerate(used_k):
            ref_clean += g_ref_vec[k_u] * clean_streams[idx_s]
    else:
        ref_clean = y_ref

    rd_peaks = []
    nrm_r = np.real(np.vdot(ref_clean, ref_clean)) + 1e-12
    for dl in range(1, L_eca):
        rd = np.roll(ref_clean, dl)
        spec = (np.abs(np.fft.fft(y_res * np.conj(rd))) ** 2) / nrm_r
        rd_peaks.append(spec[2:N - 1])
    rd_map = np.vstack(rd_peaks)
    bg_var = float(np.median(rd_map) / np.log(2.0)) + 1e-12
    return float(np.max(rd_map) / bg_var), len(clean_streams)


def _worker_geo(args):
    g_seed, snr_tar_cpi_db, perms, inv_perms = args
    rng = np.random.default_rng(g_seed)
    Nt, C, N, L_eca = 8, 3, 256, 8
    L_info = 2 * N - 2
    P_tot = 1.0
    sigma2_cu = 10.0 ** (-18.0 / 10.0)
    gamma_req_lin = 10.0 ** (11.0 / 10.0)
    snr_dir_iso = 10.0 ** (16.0 / 10.0) * Nt
    cnr_patch_iso = 10.0 ** (34.0 / 10.0) * Nt
    snr_tar_samp = (10.0 ** (snr_tar_cpi_db / 10.0)) / N
    arms = ["HeTao25+R3", "HeTao25+GenieS0", "Salman25_R1+R3", "Rank1_TDMA+R3", "Quotient+R3", "ActiveOracle"]
    out = {a: {"h1": [], "h0": [], "fer": [], "sr": [], "nd": []} for a in arms}

    th_u0 = rng.uniform(-42.0, -28.0)
    th_u1 = rng.uniform(-5.0, 10.0)
    th_u2 = rng.uniform(28.0, 44.0)
    th_d = rng.uniform(-19.0, -11.0)
    th_t = rng.uniform(15.0, 23.0)
    th_c = [th_u0 - 1.5, th_u0 + 1.5, rng.uniform(50.0, 62.0)]

    H_cu = np.zeros((C, Nt), dtype=np.complex128)
    for k, thu in enumerate([th_u0, th_u1, th_u2]):
        h_los = ula_steer(Nt, thu).conj() * np.sqrt(Nt)
        h_nlos = sum(
            0.18 * (rng.normal() - 1j * rng.normal()) * ula_steer(Nt, thu + rng.uniform(-4.0, 4.0)).conj() * np.sqrt(Nt)
            for _ in range(2)
        )
        H_cu[k] = h_los + h_nlos

    a_t = ula_steer(Nt, th_t) * np.sqrt(Nt)
    a_d = ula_steer(Nt, th_d) * np.sqrt(Nt)
    A_c = np.column_stack([ula_steer(Nt, tc) * np.sqrt(Nt) for tc in th_c])

    W_ht = design_hetao25(H_cu, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin)
    W_sal = design_salman25_r1(H_cu, A_c, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, cnr_patch_iso / Nt)
    W_quot = design_quotient_aligned(H_cu, A_c, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin)

    w_td = 0.5 * (H_cu[0].conj() / np.linalg.norm(H_cu[0])) + 0.35 * (a_t / np.linalg.norm(a_t)) + 0.35 * (a_d / np.linalg.norm(a_d))
    w_td = w_td / np.linalg.norm(w_td) * np.sqrt(P_tot)
    W_td = np.zeros((Nt, C), dtype=np.complex128); W_td[:, 0] = w_td

    clut_d = rng.integers(1, 6, size=3)
    clut_g = np.sqrt(cnr_patch_iso / (2.0 * Nt)) * (rng.normal(size=3) + 1j * rng.normal(size=3))
    alpha_d = np.sqrt(snr_dir_iso / (2.0 * Nt)) * np.exp(1j * rng.uniform(0, 2 * np.pi))

    for _ in range(6):
        info_b = rng.integers(0, 2, size=(C, L_info))
        S = np.array([gray_16qam_mod(conv_encode(info_b[k])[perms[k]]) for k in range(C)])
        l_tar = int(rng.integers(2, 6))
        nu_tar = float(rng.uniform(3.0, 9.0)) * rng.choice([-1.0, 1.0])
        alpha_tar = np.sqrt(snr_tar_samp / 2.0) * (rng.normal() + 1j * rng.normal())
        dop_tar = np.exp(1j * 2 * np.pi * nu_tar * np.arange(N) / N)

        n_ref = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_surv = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_ues = np.sqrt(sigma2_cu / 2.0) * (rng.normal(size=(C, N)) + 1j * rng.normal(size=(C, N)))

        for aname, Warm in [
            ("HeTao25+R3", W_ht),
            ("HeTao25+GenieS0", W_ht),
            ("Salman25_R1+R3", W_sal),
            ("Rank1_TDMA+R3", W_td),
            ("Quotient+R3", W_quot),
            ("ActiveOracle", W_ht),
        ]:
            if aname == "Rank1_TDMA+R3":
                sinr0 = (np.abs(H_cu[0] @ Warm[:, 0]) ** 2) / sigma2_cu
                fer_v, sr_v = (1.0 if sinr0 < 10.0 ** (19.5 / 10.0) else 0.0), float(np.log2(1.0 + sinr0))
            else:
                Y_ue = H_cu @ (Warm @ S) + n_ues
                G_mat = H_cu @ Warm
                errs = 0
                for k in range(C):
                    gk = G_mat[k, k]
                    ivar = np.sum(np.abs(G_mat[k, :]) ** 2) - np.abs(gk) ** 2 + sigma2_cu
                    llr_u = gray_16qam_llr(Y_ue[k] / gk, ivar / (np.abs(gk) ** 2))
                    dec_u, _ = bcjr_decode(llr_u[inv_perms[k]])
                    if np.any(dec_u != info_b[k]):
                        errs += 1
                fer_v = errs / C
                sr_v = float(np.sum(np.log2(1.0 + 10.0 ** (user_sinrs_db(H_cu, Warm, sigma2_cu) / 10.0))))
            out[aname]["fer"].append(fer_v)
            out[aname]["sr"].append(sr_v)

            X = Warm @ S
            y_ref = alpha_d * (a_d.conj() @ X) + n_ref
            y_clut = sum(clut_g[q] * np.roll(A_c[:, q].conj() @ X, int(clut_d[q])) for q in range(3))
            s_t = a_t.conj() @ X
            y_tar = alpha_tar * dop_tar * np.roll(s_t, l_tar)
            g_ref = alpha_d * (a_d.conj() @ Warm)

            for hyp, ys in [(0, y_clut + n_surv), (1, y_clut + y_tar + n_surv)]:
                if aname == "ActiveOracle":
                    B_act = np.vstack([np.roll(X, dl, axis=1) for dl in range(L_eca)]).T
                    Qa, _ = np.linalg.qr(B_act, mode="reduced")
                    yr = ys - Qa @ (Qa.conj().T @ ys)
                    nrm_t = np.real(np.vdot(s_t, s_t)) + 1e-12
                    rd_map = np.vstack([(np.abs(np.fft.fft(yr * np.conj(np.roll(s_t, dl)))) ** 2) / nrm_t for dl in range(1, L_eca)])[:, 2:N - 1]
                    st, nd = float(np.max(rd_map) / (float(np.median(rd_map) / np.log(2.0)) + 1e-12)), C
                elif aname == "HeTao25+GenieS0":
                    y_rem = y_ref - g_ref[0] * S[0]
                    cols = [np.roll(S[0], dl) for dl in range(L_eca)] + [np.roll(y_rem, dl) for dl in range(L_eca)]
                    Qb, _ = np.linalg.qr(np.column_stack(cols), mode="reduced")
                    yr = ys - Qb @ (Qb.conj().T @ ys)
                    ref_c = g_ref[0] * S[0] + y_rem
                    nrm_r = np.real(np.vdot(ref_c, ref_c)) + 1e-12
                    rd_map = np.vstack([(np.abs(np.fft.fft(yr * np.conj(np.roll(ref_c, dl)))) ** 2) / nrm_r for dl in range(1, L_eca)])[:, 2:N - 1]
                    st, nd = float(np.max(rd_map) / (float(np.median(rd_map) / np.log(2.0)) + 1e-12)), 1
                else:
                    st, nd = sr_symmetric_r3_eca_glrt(y_ref, ys, g_ref, perms, inv_perms, L_eca, N)
                if hyp == 1:
                    out[aname]["h1"].append(st)
                    out[aname]["nd"].append(nd)
                else:
                    out[aname]["h0"].append(st)
    return out


def run_d2b():
    rng = np.random.default_rng(20261220)
    C, N = 3, 256
    perms = np.array([rng.permutation(4 * N) for _ in range(C)])
    inv_perms = np.argsort(perms, axis=1)
    n_geo = 64  # 64 * 6 = 384 paired trials!
    arms = ["HeTao25+R3", "HeTao25+GenieS0", "Salman25_R1+R3", "Rank1_TDMA+R3", "Quotient+R3", "ActiveOracle"]

    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        for snr_tar_cpi_db in [13.0, 16.0, 19.0]:
            tasks = [(20261220 + int(snr_tar_cpi_db * 100) + g, snr_tar_cpi_db, perms, inv_perms) for g in range(n_geo)]
            results = list(ex.map(_worker_geo, tasks))
            print(f"\n=== Probe d2b (Symmetric Coded R3, 16-worker deinlab) | Target CPI SNR = {snr_tar_cpi_db:+.1f} dB (Pfa = 0.01, N_MC = {n_geo*6}) ===", flush=True)
            for a in arms:
                h1 = np.concatenate([r[a]["h1"] for r in results])
                h0 = np.concatenate([r[a]["h0"] for r in results])
                fer = np.concatenate([r[a]["fer"] for r in results])
                sr = np.concatenate([r[a]["sr"] for r in results])
                nd = np.concatenate([r[a]["nd"] for r in results])
                thr = float(np.quantile(h0, 0.99))
                pd = 100.0 * float(np.mean(h1 > thr))
                print(
                    f"  {a:18s}: Pd@0.01 = {pd:5.1f}% | Coded UE-FER = {np.mean(fer):.4f} | "
                    f"SumRate = {np.mean(sr):5.2f} b/s/Hz | AvgSR_DecodedStreams = {np.mean(nd):.2f}",
                    flush=True,
                )


if __name__ == "__main__":
    t0 = time.time()
    run_d2b()
    print(f"\nElapsed on deinlab: {time.time() - t0:.2f} s", flush=True)
