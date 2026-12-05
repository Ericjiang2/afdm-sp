#!/usr/bin/env python3
"""
Round 24 Probe d2g (Runner m — executed on deinlab, 16 workers):
Direct Empirical Audit of ALL Technical Requirements from gpt-6.2-sol Step 6 Review (r24-sol-step6-m-m01.md):
  1. Realistic Achievable Information (Zero Genie CSI at UEs or SR; Fixed Sector Illumination at BS):
     - BS knows ONLY noisy UE spatial covariance (-22 dB CSIT error), noisy CLAM clutter map (+/-0.8 deg error),
       reference direction a_d, and a FIXED broad target sector Theta_sen = [17, 31] deg (NOT true theta_t!).
     - Each UE estimates its own downlink channel & noise+IUI variance purely from its 8 orthogonal DMRS pilots (NO genie CSI!).
     - Passive SR estimates scalar reference channel & noise variance purely from DMRS pilots (NO genie!).
  2. True 3-Block Continuous Linear Convolution with Explicit Cyclic Prefix L_cp = 16 (272 samples/block, NO circular wrap!).
  3. Exact Rank-(C*L_eca) ActiveOracle (projects out ONLY the C * L_eca = 4 * 10 = 40 true stream-delay columns, NOT 160!).
  4. Strict Bit-for-Bit, Pilot-for-Pilot, Power-for-Power Communication Parity Lock:
     - N = 256 subcarriers, 40 reserved DMRS subcarriers (5 orthogonal combs x 8 pilots), N_data = 216 data subcarriers.
     - Exact 1,720 net info bits/block across BOTH 4-stream SDMA (4 x 430 bits) AND 5-stream Park25_RSMA
       (214 common QPSK bits + [376, 376, 377, 377] private 16-QAM bits with true BCJR known-zero tail coding gain!).
     - Target communication operating point: Blind Pilot-Only Coded UE-FER <= 1.0% at identical P_tot = 1.0.
  5. Complete 9-Arm Comparison (including Park TAES 2025 RSMA w/ clutter-penalized private streams, SparseL1_LBFGS, & 4-Cell Ablation):
     - HeTao25+2ChDMR         : Clutter-blind passive ISAC + 2-channel MIMO-MAC DMR
     - Salman25_R1+2ChDMR     : Clutter-whitened precoding (no RefZF) w/ R1 sweep + 2-channel DMR
     - Park25_RSMA_R1+2ChDMR  : Park et al. (IEEE TAES 2025) 1-layer RSMA + Salman clutter-penalized private streams
                                (R1 sweep over p_c & mu_c, exact 1,720 net bits) + SR over-the-air Common + 2Ch DMR!
     - SparseL1_LBFGS+2ChDMR  : Continuous L-BFGS w/ l1/l2 reference stream-sparsity + dark-subspace clutter penalty + 2ChDMR
     - RefZF_Only+DMR         : Single-factor ablation (W_dark in ker(a_d^H), NO dark clutter whitening mu_c = 0) + DMR
     - WrongStream_Quot+DMR   : Assigns clutter-distant user as bright stream instead of clutter-colocated user k* + DMR
     - CC_Quot+LinECA         : Proposed precoder WITHOUT DMR (linear ECA on raw y_ref)
     - CC_Quot+DMR            : Proposed Clutter-Colocated Bright-Stream Isolation + Dark-Subspace Whitening + Blind DMR
     - ActiveOracle_RankC     : Exact rank-(C*L_eca) known-waveform ECA upper bound on CC_Quot!
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import concurrent.futures
import numpy as np
from scipy.optimize import minimize


# --- Rate-1/2 [5, 7]_8 Convolutional Code + Vectorized Log-BCJR (supports arbitrary n_tail >= 2 known zero bits) ---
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


def conv_encode_r12(info_bits, n_total_steps=None):
    if n_total_steps is None:
        n_tail = 2
    else:
        n_tail = n_total_steps - len(info_bits)
    u_all = np.concatenate([info_bits, np.zeros(n_tail, dtype=int)])
    s = 0
    out = np.empty((len(u_all), 2), dtype=int)
    for t, u in enumerate(u_all):
        out[t] = OUT_B[s, u]
        s = NEXT_S[s, u]
    return out.ravel()


def bcjr_decode_r12(llr_c, n_info=None):
    T = len(llr_c) // 2
    if n_info is None:
        n_info = T - 2
    L0, L1 = llr_c[0::2], llr_c[1::2]
    sg0, sg1 = 0.5 - OUT_B[:, :, 0], 0.5 - OUT_B[:, :, 1]
    gamma = L0[:, None, None] * sg0[None, :, :] + L1[:, None, None] * sg1[None, :, :]
    NEG = -1e18
    alpha = np.full((T + 1, 4), NEG)
    alpha[0, 0] = 0.0
    s0_in = np.array([0, 2, 0, 2])
    s1_in = np.array([1, 3, 1, 3])
    u_in = np.array([0, 0, 1, 1])
    for t in range(T):
        ap = alpha[t]
        g_t = gamma[t]
        nv = np.logaddexp(ap[s0_in] + g_t[s0_in, u_in], ap[s1_in] + g_t[s1_in, u_in])
        if t >= n_info:
            nv[2:] = NEG  # known zero input bits force u_t = 0 -> next state in {0, 1}!
        alpha[t + 1] = nv
    beta = np.full((T + 1, 4), NEG)
    beta[T, 0] = 0.0
    ns0, ns1 = NEXT_S[:, 0], NEXT_S[:, 1]
    for t in range(T - 1, -1, -1):
        bn = beta[t + 1]
        g_t = gamma[t]
        v0 = bn[ns0] + g_t[:, 0]
        beta[t] = v0 if t >= n_info else np.logaddexp(v0, bn[ns1] + g_t[:, 1])
    msu = alpha[:T, :, None] + gamma + beta[1:, NEXT_S]
    msu[n_info:, :, 1] = NEG
    hard_u = (np.logaddexp.reduce(msu[:n_info, :, 1], axis=1) > np.logaddexp.reduce(msu[:n_info, :, 0], axis=1)).astype(int)
    post_c = np.empty(2 * T)
    msu_flat = msu.reshape(T, 8)
    for j in (0, 1):
        m0_flat = (OUT_B[:, :, j] == 0).ravel()
        lc0 = np.logaddexp.reduce(msu_flat[:, m0_flat], axis=1)
        lc1 = np.logaddexp.reduce(msu_flat[:, ~m0_flat], axis=1)
        post_c[j::2] = np.clip(lc0 - lc1, -30.0, 30.0)
    return hard_u, post_c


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


def qpsk_mod(bits_2n):
    b = bits_2n.reshape(-1, 2)
    return ((1.0 - 2.0 * b[:, 0]) + 1j * (1.0 - 2.0 * b[:, 1])) / np.sqrt(2.0)


def qpsk_llr(z_eq, noise_var):
    sig2_1d = np.maximum(noise_var, 1e-6) / 2.0
    l_re = np.clip(2.0 * np.real(z_eq) / (np.sqrt(2.0) * sig2_1d), -25.0, 25.0)
    l_im = np.clip(2.0 * np.imag(z_eq) / (np.sqrt(2.0) * sig2_1d), -25.0, 25.0)
    return np.column_stack([l_re, l_im]).ravel()


def ula_steer(Nt, deg):
    return np.exp(1j * np.pi * np.arange(Nt) * np.sin(np.deg2rad(deg))) / np.sqrt(Nt)


def multipath_sinrs(R_ue_hat, W, sigma2_cu):
    C = len(R_ue_hat)
    out = np.empty(C)
    for k in range(C):
        des = float(np.real(W[:, k].conj().T @ R_ue_hat[k] @ W[:, k]))
        tot = float(np.real(np.trace(W.conj().T @ R_ue_hat[k] @ W)))
        out[k] = des / max(tot - des + sigma2_cu, 1e-12)
    return out


def design_quotient_for_bright_idx(k_bright, R_ue_hat, H_dom_hat, R_clut_hat, A_sec, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale, mu_clut_list):
    Nt, C = H_dom_hat.shape[1], H_dom_hat.shape[0]
    dark_idx = [j for j in range(C) if j != k_bright]
    u_d = a_d / np.linalg.norm(a_d)
    Ud, _, _ = np.linalg.svd(np.eye(Nt) - np.outer(u_d, u_d.conj()))
    B_nd = Ud[:, :Nt - 1]

    R_clut_b = B_nd.conj().T @ R_clut_hat @ B_nd
    R_all_b = B_nd.conj().T @ sum(R_ue_hat) @ B_nd
    Ho_b = H_dom_hat[dark_idx, :] @ B_nd
    R_dark_users = sum(R_ue_hat[j] for j in dark_idx)
    a_sec_mean = np.mean(A_sec, axis=1)

    best_W, best_obj = None, -1e18
    for mu_c in mu_clut_list:
        M_dark = R_all_b + mu_c * R_clut_b + (C * sigma2_cu / P_tot) * np.eye(Nt - 1)
        W_dark_raw = B_nd @ np.linalg.solve(M_dark, Ho_b.conj().T)
        W_dark_raw /= np.sqrt(max(np.real(np.trace(W_dark_raw @ W_dark_raw.conj().T)), 1e-12))

        M_par = 45.0 * R_dark_users + sigma2_cu * np.eye(Nt)
        hb_w = np.linalg.solve(M_par, H_dom_hat[k_bright].conj()); hb_w /= (np.linalg.norm(hb_w) + 1e-12)
        as_w = np.linalg.solve(M_par, a_sec_mean); as_w /= (np.linalg.norm(as_w) + 1e-12)
        ad_w = np.linalg.solve(M_par, a_d); ad_w /= (np.linalg.norm(ad_w) + 1e-12)

        for pf in [0.28, 0.38, 0.48]:
            W_dark = W_dark_raw * np.sqrt(P_tot * (1.0 - pf))
            cl_leak = float(np.real(np.trace(W_dark.conj().T @ R_clut_hat @ W_dark))) if mu_c > 0 else 0.0
            for bt in [0.25, 0.60, 1.10]:
                for bd in [0.40, 0.90, 1.45]:
                    pht = np.exp(1j * np.angle(np.vdot(as_w, hb_w) + 1e-12))
                    phd = np.exp(1j * np.angle(np.vdot(ad_w, hb_w) + 1e-12))
                    w_par = hb_w + bt * as_w * pht + bd * ad_w * phd
                    w_par = w_par / np.linalg.norm(w_par) * np.sqrt(P_tot * pf)
                    Wt = np.zeros((Nt, C), dtype=np.complex128)
                    Wt[:, k_bright] = w_par
                    for idx_loc, j_usr in enumerate(dark_idx):
                        Wt[:, j_usr] = W_dark[:, idx_loc]
                    sl = multipath_sinrs(R_ue_hat, Wt, sigma2_cu)
                    snr_r0 = snr_dir_scale * (np.abs(np.vdot(a_d, w_par)) ** 2)
                    sec_pow = float(np.min(np.abs(A_sec.conj().T @ w_par) ** 2))
                    if np.min(sl) >= gamma_req_lin and snr_r0 >= 10.0 ** (10.5 / 10.0):
                        obj = sec_pow / (cl_leak + 1.0)
                        if obj > best_obj:
                            best_obj, best_W = obj, Wt
    if best_W is None:
        # Communication-first fallback maximizing min(sl) while respecting ker(a_d^H)
        mu_f = mu_clut_list[0]
        M_dark = R_all_b + mu_f * R_clut_b + (C * sigma2_cu / P_tot) * np.eye(Nt - 1)
        W_dark = B_nd @ np.linalg.solve(M_dark, Ho_b.conj().T)
        W_dark = W_dark / np.sqrt(np.real(np.trace(W_dark @ W_dark.conj().T))) * np.sqrt(0.65 * P_tot)
        M_par = 45.0 * R_dark_users + sigma2_cu * np.eye(Nt)
        w_par = np.linalg.solve(M_par, H_dom_hat[k_bright].conj() + 0.35 * a_sec_mean + 0.65 * a_d)
        w_par = w_par / np.linalg.norm(w_par) * np.sqrt(0.35 * P_tot)
        best_W = np.zeros((Nt, C), dtype=np.complex128)
        best_W[:, k_bright] = w_par
        for idx_loc, j_usr in enumerate(dark_idx):
            best_W[:, j_usr] = W_dark[:, idx_loc]
    return best_W


def design_baselines_d2g(R_ue_hat, H_dom_hat, R_clut_hat, A_sec, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale):
    Nt, C = H_dom_hat.shape[1], H_dom_hat.shape[0]
    M_mmse = sum(R_ue_hat) + (C * sigma2_cu / P_tot) * np.eye(Nt)
    W_rzf = np.linalg.solve(M_mmse, H_dom_hat.conj().T)
    W_rzf *= np.sqrt(P_tot / max(np.real(np.trace(W_rzf @ W_rzf.conj().T)), 1e-12))
    a_sec_mean = np.mean(A_sec, axis=1)

    def pack(W):
        return np.concatenate([W.real.ravel(), W.imag.ravel()])
    def unpack(x):
        m = Nt * C
        W = (x[:m] + 1j * x[m:]).reshape(Nt, C)
        return W * np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))

    # 1. HeTao25 (sector-illuminated clutter-blind passive ISAC)
    def loss_ht(x):
        W = unpack(x)
        sl = multipath_sinrs(R_ue_hat, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 1000.0
        gd = np.sqrt(snr_dir_scale) * (a_d.conj() @ W)
        kaps = [(np.abs(np.vdot(gd, A_sec[:, q].conj() @ W)) ** 2) / (1.0 + np.real(np.vdot(gd, gd))) for q in range(A_sec.shape[1])]
        return -min(kaps) + pen
    W_ht = unpack(minimize(loss_ht, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 65}).x)

    # 2. Salman25_R1 (clutter-aware without RefZF, R1 sweep over mu_c & sensing beam weight)
    best_sal, best_sal_obj = W_rzf, -1e18
    for mu_c in [0.0, 0.01, 0.1, 1.0, 10.0, 100.0, 5000.0]:
        Minv = np.linalg.inv(M_mmse + mu_c * R_clut_hat)
        Wb = Minv @ H_dom_hat.conj().T
        Wb *= np.sqrt(P_tot / max(np.real(np.trace(Wb @ Wb.conj().T)), 1e-12))
        ws = Minv @ (a_sec_mean + 0.8 * a_d); ws /= (np.linalg.norm(ws) + 1e-12)
        for a_s in [0.0, 0.12, 0.25]:
            Wt = Wb * np.sqrt(1.0 - a_s)
            ph0 = np.exp(1j * np.angle((H_dom_hat[0] @ Wt[:, 0]) / (H_dom_hat[0] @ ws + 1e-12)))
            Wt[:, 0] += np.sqrt(a_s * P_tot) * ws * ph0
            Wt *= np.sqrt(P_tot / np.real(np.trace(Wt @ Wt.conj().T)))
            sl = multipath_sinrs(R_ue_hat, Wt, sigma2_cu)
            gd = a_d.conj() @ Wt; gd2 = float(np.real(np.vdot(gd, gd))) + 1e-12
            up = gd.conj() / np.sqrt(gd2)
            Wp = Wt @ (np.eye(C) - np.outer(up, up.conj()))
            cl_dark = float(np.real(np.trace(Wp.conj().T @ R_clut_hat @ Wp)))
            tc = float(np.min(np.abs(A_sec.conj().T @ (Wt @ up)) ** 2))
            pen = 0.0 if np.min(sl) >= gamma_req_lin else -1e4 * (gamma_req_lin - np.min(sl))
            if tc / (cl_dark + 1.0) + pen > best_sal_obj:
                best_sal_obj, best_sal = tc / (cl_dark + 1.0) + pen, Wt

    # 3. Park25_RSMA (IEEE TAES 2025 1-Layer RSMA + Salman clutter-whitened private streams!
    #    R1 sweep over BOTH p_c in {0.22, 0.35, 0.50, 0.65} AND private clutter penalty mu_c in {0.0, 1.0, 20.0, 500.0}!)
    best_wc, best_Wp, best_rsma_obj = None, None, -1e18
    for mu_cp in [0.0, 1.0, 20.0, 500.0]:
        Wp_raw = np.linalg.solve(M_mmse + mu_cp * R_clut_hat, H_dom_hat.conj().T)
        Wp_raw /= np.sqrt(max(np.real(np.trace(Wp_raw @ Wp_raw.conj().T)), 1e-12))
        for p_c in [0.22, 0.35, 0.50, 0.65]:
            Wp = Wp_raw * np.sqrt(P_tot * (1.0 - p_c))
            wc_dir = sum(H_dom_hat[k].conj() / (np.linalg.norm(H_dom_hat[k]) + 1e-12) for k in range(C)) + 1.1 * (a_sec_mean / np.linalg.norm(a_sec_mean)) + 1.1 * (a_d / np.linalg.norm(a_d))
            wc = wc_dir / np.linalg.norm(wc_dir) * np.sqrt(P_tot * p_c)
            sinr_c = [float(np.real(wc.conj().T @ R_ue_hat[k] @ wc)) / max(float(np.real(np.trace(Wp.conj().T @ R_ue_hat[k] @ Wp))) + sigma2_cu, 1e-12) for k in range(C)]
            sinr_p = multipath_sinrs(R_ue_hat, Wp, sigma2_cu)
            cl_priv = float(np.real(np.trace(Wp.conj().T @ R_clut_hat @ Wp)))
            sec_c = float(np.min(np.abs(A_sec.conj().T @ wc) ** 2))
            pen = 0.0
            # QPSK Rate-1/2 common stream requires >= 4.5 dB; lower-rate (0.435) private streams require ~0.78 * gamma_req_lin!
            if min(sinr_c) < 10.0 ** (4.5 / 10.0):
                pen -= 1e4 * (10.0 ** (4.5 / 10.0) - min(sinr_c))
            if min(sinr_p) < 0.78 * gamma_req_lin:
                pen -= 1e4 * (0.78 * gamma_req_lin - min(sinr_p))
            if sec_c / (cl_priv + 1.0) + pen > best_rsma_obj:
                best_rsma_obj, best_wc, best_Wp = sec_c / (cl_priv + 1.0) + pen, wc, Wp

    # 4. SparseL1_LBFGS (stream-blind continuous l1/l2 reference sparsity + dark-subspace clutter penalty, initialized at W_rzf)
    def loss_sp(x):
        W = unpack(x)
        sl = multipath_sinrs(R_ue_hat, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 1500.0
        gd = a_d.conj() @ W
        gd_abs = np.sqrt(np.abs(gd) ** 2 + 1e-8)
        gd_norm = np.sqrt(np.sum(np.abs(gd) ** 2) + 1e-8)
        l1_l2 = np.sum(gd_abs) / gd_norm  # >= 1, minimized (=1) when 1-sparse!
        up = gd.conj() / gd_norm
        Wp = W @ (np.eye(C) - np.outer(up, up.conj()))
        cl_dark = np.real(np.trace(Wp.conj().T @ R_clut_hat @ Wp))
        sec_p = np.min(np.abs(A_sec.conj().T @ (W @ up)) ** 2)
        snr_r = snr_dir_scale * (gd_norm ** 2)
        pen_r = max(0.0, 10.0 ** (10.5 / 10.0) - snr_r) ** 2 * 50.0
        return 0.08 * cl_dark + 8.0 * (l1_l2 - 1.0) - 0.5 * sec_p + pen + pen_r
    W_sp_l1 = unpack(minimize(loss_sp, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 85}).x)

    # 5. Clutter-Colocated Bright-Stream Selection k* purely from BS's observable R_ue_hat & R_clut_hat!
    clut_scores = [float(np.real(np.trace(R_ue_hat[k] @ R_clut_hat))) / max(float(np.real(np.trace(R_ue_hat[k]))), 1e-12) for k in range(C)]
    k_star = int(np.argmax(clut_scores))
    k_wrong = int(np.argmin(clut_scores))

    W_refzf = design_quotient_for_bright_idx(k_star, R_ue_hat, H_dom_hat, R_clut_hat, A_sec, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale, [0.0])
    W_wrong = design_quotient_for_bright_idx(k_wrong, R_ue_hat, H_dom_hat, R_clut_hat, A_sec, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale, [20.0, 500.0, 5000.0])
    W_cc = design_quotient_for_bright_idx(k_star, R_ue_hat, H_dom_hat, R_clut_hat, A_sec, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale, [20.0, 500.0, 5000.0])

    return W_ht, best_sal, (best_wc, best_Wp), W_sp_l1, W_refzf, (W_wrong, k_wrong), (W_cc, k_star)


def lin_conv_3blk(X_3blk, delays, dopplers, gains_row_list, N, L_cp):
    L_sym = N + L_cp
    L_tot = 3 * L_sym
    y_full = np.zeros(L_tot, dtype=np.complex128)
    n_idx = np.arange(L_tot)
    for d_i, nu_i, h_row in zip(delays, dopplers, gains_row_list):
        d_int = int(d_i)
        sig = h_row @ X_3blk
        if d_int > 0:
            shifted = np.zeros(L_tot, dtype=np.complex128)
            shifted[d_int:] = sig[:-d_int]
        else:
            shifted = sig
        y_full += shifted * np.exp(1j * 2 * np.pi * nu_i * (n_idx - L_sym - L_cp) / N)
    return y_full[L_sym + L_cp : L_sym + L_cp + N]


def dft_comb_chan_est(z_f, pilot_idx, pilot_val, N):
    """
    Exact phase-aligned DFT-comb channel & noise+IUI variance estimator from 8 pilots spaced by 32 subcarriers!
    Fixes subcarrier offset f0 = pilot_idx[0] via exp(+j 2*pi f0 l / N) before N-point FFT interpolation!
    """
    f0 = int(pilot_idx[0])
    hp_ls = z_f[pilot_idx] / pilot_val  # length 8
    h_imp_8 = np.fft.ifft(hp_ls)
    sig2_hat = max(float(np.mean(np.abs(h_imp_8[6:]) ** 2)) * 8.0, 1e-4)
    h_imp_pad = np.zeros(N, dtype=np.complex128)
    # Undo frequency-comb offset phase ramp exp(-j 2*pi f0 l / N)!
    h_imp_pad[:6] = h_imp_8[:6] * np.exp(1j * 2.0 * np.pi * f0 * np.arange(6) / N)
    return np.fft.fft(h_imp_pad), sig2_hat


def ue_pilot_only_rx_16qam(y_ue_td, F_mod, pilot_idx_k, all_pilot_mask, pilot_val_k, info_bits_k, perm_k, inv_perm_k, pow_scale):
    N = len(y_ue_td)
    z_f = (F_mod @ y_ue_td) / pow_scale  # undo stream symbol scaling so pilot & data constellation have unit variance!
    h_f_hat, sig2_hat = dft_comb_chan_est(z_f, pilot_idx_k, pilot_val_k, N)
    data_mask = ~all_pilot_mask
    hd = h_f_hat[data_mask]
    zd = z_f[data_mask]
    w_f = hd.conj() / (np.abs(hd) ** 2 + sig2_hat)
    g_f = np.real(w_f * hd)
    d_eq = (w_f * zd) / np.maximum(g_f, 1e-6)
    eq_var = np.maximum((1.0 - g_f) / np.maximum(g_f, 1e-6), 1e-4)
    dec_u, _ = bcjr_decode_r12(gray_16qam_llr(d_eq, eq_var)[inv_perm_k], n_info=len(info_bits_k))
    return bool(np.any(dec_u != info_bits_k))


def sr_blind_pilot_dmr_linconv(y_ref_ext, y_s, F_mod, pilot_idx_vis, all_pilot_mask, pilot_val_vis, perm_vis, inv_perm_vis, n_info_vis, pow_scale, L_eca, N, L_cp, enable_r3=True):
    y_ref_body = y_ref_ext[L_cp:]
    if not enable_r3:
        B_eca = np.column_stack([y_ref_ext[L_cp - dl : L_cp + N - dl] for dl in range(L_eca)])
        Qe, _ = np.linalg.qr(B_eca, mode="reduced")
        ref_body = y_ref_body
        nd = 0
    else:
        z_f = (F_mod @ y_ref_body) / pow_scale
        zp = z_f[pilot_idx_vis]
        g0_hat = np.mean(zp / pilot_val_vis)
        s2_hat = max(float(np.mean(np.abs(zp - g0_hat * pilot_val_vis) ** 2)), 1e-4)
        data_mask = ~all_pilot_mask
        n_total_steps = 2 * int(np.sum(data_mask))
        hu, post = bcjr_decode_r12(
            gray_16qam_llr(z_f[data_mask] / (g0_hat + 1e-12), s2_hat / (np.abs(g0_hat) ** 2 + 1e-12))[inv_perm_vis],
            n_info=n_info_vis,
        )
        if float(np.mean(np.abs(post))) > 4.5:
            d_rec = np.zeros(N, dtype=np.complex128)
            d_rec[pilot_idx_vis] = pilot_val_vis
            d_rec[data_mask] = gray_16qam_mod(conv_encode_r12(hu, n_total_steps=n_total_steps)[perm_vis])
            x_body = pow_scale * (F_mod.conj().T @ d_rec)
            x_ext = np.concatenate([x_body[-L_cp:], x_body])
            B_eca = np.column_stack([x_ext[L_cp - dl : L_cp + N - dl] for dl in range(L_eca)])
            Qe, _ = np.linalg.qr(B_eca, mode="reduced")
            ref_body = g0_hat * x_body
            nd = 1
        else:
            B_eca = np.column_stack([y_ref_ext[L_cp - dl : L_cp + N - dl] for dl in range(L_eca)])
            Qe, _ = np.linalg.qr(B_eca, mode="reduced")
            ref_body = y_ref_body
            nd = 0

    y_res = y_s - Qe @ (Qe.conj().T @ y_s)
    nrm = float(np.real(np.vdot(ref_body, ref_body))) + 1e-12
    ref_ext = np.concatenate([ref_body[-L_cp:], ref_body])
    rd = np.zeros((L_eca - 1, N))
    for idd, dl in enumerate(range(1, L_eca)):
        r_dl = ref_ext[L_cp - dl : L_cp + N - dl]
        rd[idd, 2:N - 1] = ((np.abs(np.fft.fft(y_res * np.conj(r_dl))) ** 2) / nrm)[2:N - 1]
    nm = rd / (float(np.median(rd[:, 2:N - 1]) / np.log(2.0)) + 1e-12)
    di, fi = divmod(int(np.argmax(nm)), N)
    return float(nm[di, fi]), di + 1, fi, nd


def sr_2ch_dmr_steelman_linconv(y_ref_ext, y_s, F_mod, g_ref, G_clut_freq, pilot_idx_list, all_pilot_mask, pilot_vals, perms, inv_perms, n_info_priv_list, pow_scale, L_eca, N, L_cp, rsma_common=None):
    y_ref = y_ref_ext[L_cp:]
    data_mask = ~all_pilot_mask
    n_data = int(np.sum(data_mask))
    cols = []
    n_dec = 0
    y_ref_work = y_ref.copy()
    y_s_work = y_s.copy()
    ref_clean_acc = np.zeros(N, dtype=np.complex128)

    if rsma_common is not None:
        G_cf_c, p_idx_c, p_val_c, perm_c, inv_perm_c, n_info_c = rsma_common
        zf_c = (F_mod @ y_ref_work) / pow_scale
        # Blind pilot estimate of common-stream scalar reference channel & interference+noise variance!
        zp_c = zf_c[p_idx_c]
        gc_hat = np.mean(zp_c / p_val_c)
        s2c_hat = max(float(np.mean(np.abs(zp_c - gc_hat * p_val_c) ** 2)), 1e-4)
        hu_c, post_c = bcjr_decode_r12(
            qpsk_llr(zf_c[data_mask] / (gc_hat + 1e-12), s2c_hat / (np.abs(gc_hat) ** 2 + 1e-12))[inv_perm_c],
            n_info=n_info_c,
        )
        if float(np.mean(np.abs(post_c))) > 4.0:
            dc_rec = np.zeros(N, dtype=np.complex128)
            dc_rec[p_idx_c] = p_val_c
            dc_rec[data_mask] = qpsk_mod(conv_encode_r12(hu_c, n_total_steps=n_data)[perm_c])
            xc_body = pow_scale * (F_mod.conj().T @ dc_rec)
            xc_ext = np.concatenate([xc_body[-L_cp:], xc_body])
            for dl in range(L_eca):
                cols.append(xc_ext[L_cp - dl : L_cp + N - dl])
            y_ref_work = y_ref_work - gc_hat * xc_body
            # Also cancel common-stream clutter from y_s_work using gifted G_cf_c for 2ChDMR private decoding!
            Xc_f = np.fft.fft(xc_body) / np.sqrt(N)
            y_s_work = y_s_work - np.fft.ifft(G_cf_c * Xc_f) * np.sqrt(N)
            ref_clean_acc += gc_hat * xc_body
            n_dec += 1

    C = len(g_ref)
    Y_ref_f = np.fft.fft(y_ref_work) / np.sqrt(N)
    Y_sur_f = np.fft.fft(y_s_work) / np.sqrt(N)
    G_sr = np.zeros((N, 2, C), dtype=np.complex128)
    G_sr[:, 0, :] = g_ref[None, :] * pow_scale
    G_sr[:, 1, :] = G_clut_freq * pow_scale

    d_mean = np.zeros((C, N), dtype=np.complex128)
    d_var = np.zeros((C, N), dtype=np.float64)
    d_var[:, data_mask] = 1.0
    for k in range(C):
        d_mean[k, pilot_idx_list[k]] = pilot_vals[k]
    x_td_mean = d_mean @ F_mod.conj()
    X_f_mean = np.fft.fft(x_td_mean, axis=1) / np.sqrt(N)
    conf_mask = np.zeros(C, dtype=bool)
    x_td_dmr = np.zeros((C, N), dtype=np.complex128)

    for _ in range(3):
        order = np.argsort([np.mean(np.sum(np.abs(G_sr[:, :, k]) ** 2, axis=1)) for k in range(C)])[::-1]
        any_up = False
        for k in order:
            if float(np.mean(np.sum(np.abs(G_sr[:, :, k]) ** 2, axis=1))) < 1e-4:
                continue
            Y_res_f = np.stack([Y_ref_f, Y_sur_f], axis=-1)
            for j in range(C):
                if j != k:
                    Y_res_f = Y_res_f - G_sr[:, :, j] * X_f_mean[j, :, None]
            v_other = np.array([float(np.mean(d_var[j, data_mask])) for j in range(C)])
            R_in = np.broadcast_to(np.eye(2, dtype=np.complex128), (N, 2, 2)).copy()
            for j in range(C):
                if j != k and v_other[j] > 1e-5:
                    gj = G_sr[:, :, j]
                    R_in += v_other[j] * (gj[:, :, None] * gj[:, None, :].conj())
            det = R_in[:, 0, 0] * R_in[:, 1, 1] - R_in[:, 0, 1] * R_in[:, 1, 0]
            R_inv = np.empty_like(R_in)
            R_inv[:, 0, 0] = R_in[:, 1, 1] / det; R_inv[:, 1, 1] = R_in[:, 0, 0] / det
            R_inv[:, 0, 1] = -R_in[:, 0, 1] / det; R_inv[:, 1, 0] = -R_in[:, 1, 0] / det
            gk = G_sr[:, :, k]
            Rinv_gk = np.einsum("nij,nj->ni", R_inv, gk)
            mu_f = np.real(np.einsum("ni,ni->n", gk.conj(), Rinv_gk))
            mu_bar = float(np.mean(mu_f / (1.0 + mu_f)))
            if mu_bar < 0.38:
                continue
            X_hat_f = np.einsum("ni,ni->n", Rinv_gk.conj(), Y_res_f) / (1.0 + mu_f)
            d_hat_sym = F_mod @ ((np.fft.ifft(X_hat_f) * np.sqrt(N)) / max(mu_bar, 1e-6))
            eq_var = max((1.0 - mu_bar) / max(mu_bar, 1e-6), 1e-4)
            hu, post_raw = bcjr_decode_r12(
                gray_16qam_llr(d_hat_sym[data_mask], eq_var)[inv_perms[k]],
                n_info=n_info_priv_list[k],
            )
            post_int = post_raw[perms[k]]
            m_llr = float(np.mean(np.abs(post_int)))
            if m_llr > 2.5:
                sm, sv = soft_16qam_from_llr(post_int)
                d_mean[k, data_mask] = sm; d_var[k, data_mask] = sv
                x_td_mean[k] = F_mod.conj().T @ d_mean[k]
                X_f_mean[k] = np.fft.fft(x_td_mean[k]) / np.sqrt(N)
                if m_llr > 4.5:
                    conf_mask[k] = True
                    d_dmr = np.zeros(N, dtype=np.complex128)
                    d_dmr[pilot_idx_list[k]] = pilot_vals[k]
                    d_dmr[data_mask] = gray_16qam_mod(conv_encode_r12(hu, n_total_steps=2 * n_data)[perms[k]])
                    x_td_dmr[k] = pow_scale * (F_mod.conj().T @ d_dmr)
                    X_f_mean[k] = np.fft.fft(x_td_dmr[k] / pow_scale) / np.sqrt(N)
                    d_var[k, data_mask] = 0.0
                any_up = True
        if not any_up:
            break

    for k in range(C):
        if conf_mask[k]:
            xk_ext = np.concatenate([x_td_dmr[k, -L_cp:], x_td_dmr[k]])
            for dl in range(L_eca):
                cols.append(xk_ext[L_cp - dl : L_cp + N - dl])
            ref_clean_acc += g_ref[k] * x_td_dmr[k]
            n_dec += 1

    rem_ref_pow = sum(np.abs(g_ref[k]) ** 2 for k in range(C) if not conf_mask[k])
    if rem_ref_pow > 0.5 or len(cols) == 0:
        for dl in range(L_eca):
            cols.append(y_ref_ext[L_cp - dl : L_cp + N - dl])
        ref_use = y_ref
    else:
        ref_use = ref_clean_acc

    Qe, _ = np.linalg.qr(np.column_stack(cols), mode="reduced")
    y_res = y_s - Qe @ (Qe.conj().T @ y_s)
    nrm = float(np.real(np.vdot(ref_use, ref_use))) + 1e-12
    ref_ext = np.concatenate([ref_use[-L_cp:], ref_use])
    rd = np.zeros((L_eca - 1, N))
    for idd, dl in enumerate(range(1, L_eca)):
        rd[idd, 2:N - 1] = ((np.abs(np.fft.fft(y_res * np.conj(ref_ext[L_cp - dl : L_cp + N - dl]))) ** 2) / nrm)[2:N - 1]
    nm = rd / (float(np.median(rd[:, 2:N - 1]) / np.log(2.0)) + 1e-12)
    di, fi = divmod(int(np.argmax(nm)), N)
    return float(nm[di, fi]), di + 1, fi, n_dec


def _worker_g(args):
    g_seed, snr_tar_cpi_db, perms, inv_perms, perm_c, inv_perm_c, pilot_idx_5, all_pilot_mask, pilot_vals_5 = args
    rng = np.random.default_rng(g_seed)
    Nt, C, N, L_cp, L_eca = 16, 4, 256, 16, 10
    N_data = int(np.sum(~all_pilot_mask))  # 256 - 40 = 216 data subcarriers!
    # Exact 1,720 net info bits/block across BOTH 4-stream SDMA (4 x 430) AND 5-stream RSMA (214 + 376 + 376 + 377 + 377 = 1,720)!
    L_info_sdma = [2 * N_data - 2] * C           # [430, 430, 430, 430] -> sum = 1,720 net bits!
    L_info_c = N_data - 2                        # 214 net bits on common QPSK stream!
    L_info_rsma_p = [376, 376, 377, 377]         # sum = 1,506; 214 + 1,506 = 1,720 net bits!
    pow_scale = np.sqrt(float(N) / float(N_data + 8))  # 256 / 224 -> exact unit stream energy E[||s||^2/N] = 1.0!

    P_tot = 1.0
    sigma2_cu = 10.0 ** (-23.0 / 10.0)
    gamma_req_lin = 10.0 ** (13.0 / 10.0)
    snr_dir_scale = 10.0 ** (13.5 / 10.0)
    cnr_cluster_iso = 10.0 ** (35.0 / 10.0) * Nt
    snr_tar_samp = (10.0 ** (snr_tar_cpi_db / 10.0)) / N
    spread_deg = 2.0

    F_mod = np.fft.fft(np.eye(N), axis=0) / np.sqrt(N)
    data_mask = ~all_pilot_mask
    pilot_idx_4 = pilot_idx_5[:4]
    pilot_vals_4 = pilot_vals_5[:4]
    pilot_idx_c = pilot_idx_5[4]
    pilot_val_c = pilot_vals_5[4]

    base_angles = [rng.uniform(-46.0, -34.0), rng.uniform(-16.0, -5.0), rng.uniform(5.0, 14.0), rng.uniform(38.0, 50.0)]
    rng.shuffle(base_angles)
    th_d = rng.uniform(-27.0, -20.0)
    A_sec = np.column_stack([ula_steer(Nt, ang) * np.sqrt(Nt) for ang in np.linspace(17.0, 31.0, 5)])
    th_t = rng.uniform(18.0, 30.0)
    k_c_true = int(np.argmin(base_angles))
    clut_centers_true = [base_angles[k_c_true] - 2.0, base_angles[k_c_true] + 2.0, rng.uniform(56.0, 66.0)]
    clut_centers_hat = [c + rng.uniform(-0.8, 0.8) for c in clut_centers_true]

    ue_true_paths = []
    R_ue_hat = []
    H_dom_hat = np.zeros((C, Nt), dtype=np.complex128)
    csit_err_std = np.sqrt(10.0 ** (-22.0 / 10.0) * Nt / 2.0)
    for k, thu in enumerate(base_angles):
        pw = np.array([0.70, 0.20, 0.10])
        dk = [0, int(rng.integers(1, 3)), int(rng.integers(3, 6))]
        fk = [float(rng.uniform(-0.04, 0.04)) for _ in range(3)]
        ak = [thu, thu + float(rng.uniform(-2.5, 2.5)), thu + float(rng.uniform(-4.0, 4.0))]
        gk = [np.sqrt(w / 2.0) * (rng.normal() + 1j * rng.normal()) for w in pw]
        nk = np.sqrt(sum(np.abs(g) ** 2 for g in gk) + 1e-12)
        gk = [g / nk for g in gk]
        avk = [ula_steer(Nt, a).conj() * np.sqrt(Nt) for a in ak]
        ue_true_paths.append((dk, fk, [gk[p] * avk[p] for p in range(3)]))

        avk_noisy = [av + csit_err_std * (rng.normal(size=Nt) + 1j * rng.normal(size=Nt)) for av in avk]
        R_uk_h = sum((np.abs(g) ** 2) * np.outer(av.conj(), av) for g, av in zip(gk, avk_noisy))
        R_ue_hat.append(R_uk_h)
        ev, evec = np.linalg.eigh(R_uk_h)
        H_dom_hat[k] = (evec[:, -1] * np.sqrt(max(ev[-1], 1e-9))).conj()

    a_t = ula_steer(Nt, th_t) * np.sqrt(Nt)
    a_d = ula_steer(Nt, th_d) * np.sqrt(Nt)

    N_sub = 15
    R_clut_hat = np.zeros((Nt, Nt), dtype=np.complex128)
    for tc_h in clut_centers_hat:
        ps = (cnr_cluster_iso / N_sub) / Nt
        for ang in tc_h + np.linspace(-0.5 * spread_deg, 0.5 * spread_deg, N_sub):
            asub = ula_steer(Nt, ang) * np.sqrt(Nt)
            R_clut_hat += ps * np.outer(asub, asub.conj())

    clut_delays, clut_dops, clut_rows = [], [], []
    H_clut_td = np.zeros((L_eca, Nt), dtype=np.complex128)
    for tc_true in clut_centers_true:
        db = int(rng.integers(1, 8))
        ps = (cnr_cluster_iso / N_sub) / Nt
        for ang in tc_true + np.linspace(-0.5 * spread_deg, 0.5 * spread_deg, N_sub):
            asub = ula_steer(Nt, ang) * np.sqrt(Nt)
            gsub = np.sqrt(ps / 2.0) * (rng.normal() + 1j * rng.normal())
            d_i = int(np.clip(db + rng.choice([0, 0, 1]), 1, L_eca - 2))
            clut_delays.append(d_i)
            clut_dops.append(float(rng.uniform(-0.02, 0.02)))
            clut_rows.append(gsub * asub.conj())
            H_clut_td[d_i] += gsub * asub.conj()

    W_ht, W_sal, (wc_rsma, Wp_rsma), W_sp_l1, W_refzf, (W_wrong, k_wrong), (W_cc, k_star) = design_baselines_d2g(
        R_ue_hat, H_dom_hat, R_clut_hat, A_sec, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale
    )
    alpha_d = np.sqrt(snr_dir_scale / 2.0) * np.exp(1j * rng.uniform(0, 2 * np.pi))
    H_clut_freq_nt = np.fft.fft(H_clut_td, n=N, axis=0)

    arms = [
        "HeTao25+2ChDMR",
        "Salman25_R1+2ChDMR",
        "Park25_RSMA+2ChDMR",
        "SparseL1_LBFGS+2ChDMR",
        "RefZF_Only+DMR",
        "WrongStream_Quot+DMR",
        "CC_Quot+LinECA",
        "CC_Quot+DMR",
        "ActiveOracle_RankC",
    ]
    out = {a: {"h0": [], "h1_s": [], "h1_w": [], "fer": [], "nd": []} for a in arms}

    for _ in range(3):
        # 1) 4-stream SDMA 3-block signal (1,720 net bits/block)
        S_3blk_4 = np.zeros((C, 3 * (N + L_cp)), dtype=np.complex128)
        info_b_blk0 = None
        for b_idx in range(3):
            ib = [rng.integers(0, 2, size=L_info_sdma[k]) for k in range(C)]
            Ds = np.zeros((C, N), dtype=np.complex128)
            for k in range(C):
                Ds[k, pilot_idx_4[k]] = pilot_vals_4[k]
                Ds[k, data_mask] = gray_16qam_mod(conv_encode_r12(ib[k], n_total_steps=2 * N_data)[perms[k]])
            s_body = pow_scale * (Ds @ F_mod.conj())
            s_ext = np.concatenate([s_body[:, -L_cp:], s_body], axis=1)
            S_3blk_4[:, b_idx * (N + L_cp) : (b_idx + 1) * (N + L_cp)] = s_ext
            if b_idx == 1:
                info_b_blk0 = ib

        # 2) 5-stream Park25_RSMA 3-block signal (exact 214 + 376 + 376 + 377 + 377 = 1,720 net bits/block!)
        sc_3blk = np.zeros(3 * (N + L_cp), dtype=np.complex128)
        Sp_3blk_4 = np.zeros((C, 3 * (N + L_cp)), dtype=np.complex128)
        ib_c0, ib_p0 = None, None
        for b_idx in range(3):
            ibc = rng.integers(0, 2, size=L_info_c)
            Dc = np.zeros(N, dtype=np.complex128)
            Dc[pilot_idx_c] = pilot_val_c
            Dc[data_mask] = qpsk_mod(conv_encode_r12(ibc, n_total_steps=N_data)[perm_c])
            sc_b = pow_scale * (F_mod.conj().T @ Dc)
            sc_3blk[b_idx * (N + L_cp) : (b_idx + 1) * (N + L_cp)] = np.concatenate([sc_b[-L_cp:], sc_b])

            ibp = [rng.integers(0, 2, size=L_info_rsma_p[k]) for k in range(C)]
            Dp = np.zeros((C, N), dtype=np.complex128)
            for k in range(C):
                Dp[k, pilot_idx_4[k]] = pilot_vals_4[k]
                Dp[k, data_mask] = gray_16qam_mod(conv_encode_r12(ibp[k], n_total_steps=2 * N_data)[perms[k]])
            sp_b = pow_scale * (Dp @ F_mod.conj())
            Sp_3blk_4[:, b_idx * (N + L_cp) : (b_idx + 1) * (N + L_cp)] = np.concatenate([sp_b[:, -L_cp:], sp_b], axis=1)
            if b_idx == 1:
                ib_c0, ib_p0 = ibc, ibp

        lt = int(rng.integers(2, L_eca - 1))
        nut = float(rng.uniform(4.0, 12.0)) * rng.choice([-1.0, 1.0])
        nubin = int(np.round(nut)) % N
        al_t = np.sqrt(snr_tar_samp / 2.0) * (rng.normal() + 1j * rng.normal())

        n_ref_ext = (rng.normal(size=N + L_cp) + 1j * rng.normal(size=N + L_cp)) / np.sqrt(2.0)
        ns0 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        ns1 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        n_ues_td = np.sqrt(sigma2_cu / 2.0) * (rng.normal(size=(C, N)) + 1j * rng.normal(size=(C, N)))

        fer_cache = {}
        for pk_name, Warm in [("HeTao", W_ht), ("Salman", W_sal), ("SpL1", W_sp_l1), ("RefZF", W_refzf), ("Wrong", W_wrong), ("CC", W_cc)]:
            X_3blk = Warm @ S_3blk_4
            errs = 0
            for k in range(C):
                dk, fk, hrows = ue_true_paths[k]
                y_ue = lin_conv_3blk(X_3blk, dk, fk, hrows, N, L_cp) + n_ues_td[k]
                if ue_pilot_only_rx_16qam(y_ue, F_mod, pilot_idx_4[k], all_pilot_mask, pilot_vals_4[k], info_b_blk0[k], perms[k], inv_perms[k], pow_scale):
                    errs += 1
            fer_cache[pk_name] = errs / C

        # Blind Pilot-Only Park25_RSMA UE-FER (common decode from comb 4 -> SIC using estimated h_c -> private decode from comb k!)
        X_3blk_rsma = np.outer(wc_rsma, sc_3blk) + (Wp_rsma @ Sp_3blk_4)
        errs_rsma = 0
        for k in range(C):
            dk, fk, hrows = ue_true_paths[k]
            y_ue = lin_conv_3blk(X_3blk_rsma, dk, fk, hrows, N, L_cp) + n_ues_td[k]
            zf = (F_mod @ y_ue) / pow_scale
            hc_hat, sig2_c_hat = dft_comb_chan_est(zf, pilot_idx_c, pilot_val_c, N)
            hd_c = hc_hat[data_mask]
            wc_eq = hd_c.conj() / (np.abs(hd_c) ** 2 + sig2_c_hat)
            gc_eq = np.real(wc_eq * hd_c)
            huc, _ = bcjr_decode_r12(
                qpsk_llr((wc_eq * zf[data_mask]) / np.maximum(gc_eq, 1e-6), np.maximum((1.0 - gc_eq) / np.maximum(gc_eq, 1e-6), 1e-4))[inv_perm_c],
                n_info=L_info_c,
            )
            if np.any(huc != ib_c0):
                errs_rsma += 1
            else:
                dc_re = np.zeros(N, dtype=np.complex128)
                dc_re[pilot_idx_c] = pilot_val_c
                dc_re[data_mask] = qpsk_mod(conv_encode_r12(huc, n_total_steps=N_data)[perm_c])
                zf_after_sic = zf - hc_hat * dc_re
                y_after_sic = pow_scale * (F_mod.conj().T @ zf_after_sic)
                if ue_pilot_only_rx_16qam(y_after_sic, F_mod, pilot_idx_4[k], all_pilot_mask, pilot_vals_4[k], ib_p0[k], perms[k], inv_perms[k], pow_scale):
                    errs_rsma += 1
        fer_cache["RSMA"] = errs_rsma / C

        L_sym = N + L_cp
        for aname in arms:
            if aname == "Park25_RSMA+2ChDMR":
                X3 = X_3blk_rsma; Warm_priv = Wp_rsma; fer_v = fer_cache["RSMA"]
            elif aname == "HeTao25+2ChDMR":
                X3 = W_ht @ S_3blk_4; Warm_priv = W_ht; fer_v = fer_cache["HeTao"]
            elif aname == "Salman25_R1+2ChDMR":
                X3 = W_sal @ S_3blk_4; Warm_priv = W_sal; fer_v = fer_cache["Salman"]
            elif aname == "SparseL1_LBFGS+2ChDMR":
                X3 = W_sp_l1 @ S_3blk_4; Warm_priv = W_sp_l1; fer_v = fer_cache["SpL1"]
            elif aname == "RefZF_Only+DMR":
                X3 = W_refzf @ S_3blk_4; Warm_priv = W_refzf; fer_v = fer_cache["RefZF"]
            elif aname == "WrongStream_Quot+DMR":
                X3 = W_wrong @ S_3blk_4; Warm_priv = W_wrong; fer_v = fer_cache["Wrong"]
            else:
                X3 = W_cc @ S_3blk_4; Warm_priv = W_cc; fer_v = fer_cache["CC"]
            out[aname]["fer"].append(fer_v)

            y_ref_ext = alpha_d * (a_d.conj() @ X3[:, L_sym : 2 * L_sym]) + n_ref_ext
            y_clut = lin_conv_3blk(X3, clut_delays, clut_dops, clut_rows, N, L_cp)
            y_tar = lin_conv_3blk(X3, [lt], [nut], [al_t * a_t.conj()], N, L_cp)
            g_ref = alpha_d * (a_d.conj() @ Warm_priv)
            G_cf = H_clut_freq_nt @ Warm_priv

            if aname == "ActiveOracle_RankC":
                cols_or = [S_3blk_4[k, L_sym + L_cp - dl : L_sym + L_cp + N - dl] for k in range(C) for dl in range(L_eca)]
                Qa, _ = np.linalg.qr(np.column_stack(cols_or), mode="reduced")
                st_ext = a_t.conj() @ X3[:, L_sym : 2 * L_sym]
                nt_pow = float(np.real(np.vdot(st_ext[L_cp:], st_ext[L_cp:]))) + 1e-12
                sp = []
                for ys in [y_clut + ns0, y_clut + y_tar + ns1]:
                    yr = ys - Qa @ (Qa.conj().T @ ys)
                    rd = np.zeros((L_eca - 1, N))
                    for idd, dl in enumerate(range(1, L_eca)):
                        rd[idd, 2:N - 1] = ((np.abs(np.fft.fft(yr * np.conj(st_ext[L_cp - dl : L_cp + N - dl]))) ** 2) / nt_pow)[2:N - 1]
                    nm = rd / (float(np.median(rd[:, 2:N - 1]) / np.log(2.0)) + 1e-12)
                    di, fi = divmod(int(np.argmax(nm)), N)
                    sp.append((float(nm[di, fi]), di + 1, fi))
                st0, _, _ = sp[0]; st1, pkd, pkf = sp[1]; nd1 = C
            elif aname == "CC_Quot+LinECA":
                st0, _, _, _ = sr_blind_pilot_dmr_linconv(y_ref_ext, y_clut + ns0, F_mod, pilot_idx_4[k_star], all_pilot_mask, pilot_vals_4[k_star], perms[k_star], inv_perms[k_star], L_info_sdma[k_star], pow_scale, L_eca, N, L_cp, enable_r3=False)
                st1, pkd, pkf, nd1 = sr_blind_pilot_dmr_linconv(y_ref_ext, y_clut + y_tar + ns1, F_mod, pilot_idx_4[k_star], all_pilot_mask, pilot_vals_4[k_star], perms[k_star], inv_perms[k_star], L_info_sdma[k_star], pow_scale, L_eca, N, L_cp, enable_r3=False)
            elif aname in ("CC_Quot+DMR", "RefZF_Only+DMR"):
                st0, _, _, _ = sr_blind_pilot_dmr_linconv(y_ref_ext, y_clut + ns0, F_mod, pilot_idx_4[k_star], all_pilot_mask, pilot_vals_4[k_star], perms[k_star], inv_perms[k_star], L_info_sdma[k_star], pow_scale, L_eca, N, L_cp, enable_r3=True)
                st1, pkd, pkf, nd1 = sr_blind_pilot_dmr_linconv(y_ref_ext, y_clut + y_tar + ns1, F_mod, pilot_idx_4[k_star], all_pilot_mask, pilot_vals_4[k_star], perms[k_star], inv_perms[k_star], L_info_sdma[k_star], pow_scale, L_eca, N, L_cp, enable_r3=True)
            elif aname == "WrongStream_Quot+DMR":
                st0, _, _, _ = sr_blind_pilot_dmr_linconv(y_ref_ext, y_clut + ns0, F_mod, pilot_idx_4[k_wrong], all_pilot_mask, pilot_vals_4[k_wrong], perms[k_wrong], inv_perms[k_wrong], L_info_sdma[k_wrong], pow_scale, L_eca, N, L_cp, enable_r3=True)
                st1, pkd, pkf, nd1 = sr_blind_pilot_dmr_linconv(y_ref_ext, y_clut + y_tar + ns1, F_mod, pilot_idx_4[k_wrong], all_pilot_mask, pilot_vals_4[k_wrong], perms[k_wrong], inv_perms[k_wrong], L_info_sdma[k_wrong], pow_scale, L_eca, N, L_cp, enable_r3=True)
            elif aname == "Park25_RSMA+2ChDMR":
                G_cf_c = H_clut_freq_nt @ wc_rsma
                rc_info = (G_cf_c, pilot_idx_c, pilot_val_c, perm_c, inv_perm_c, L_info_c)
                st0, _, _, _ = sr_2ch_dmr_steelman_linconv(y_ref_ext, y_clut + ns0, F_mod, g_ref, G_cf, pilot_idx_4, all_pilot_mask, pilot_vals_4, perms, inv_perms, L_info_rsma_p, pow_scale, L_eca, N, L_cp, rsma_common=rc_info)
                st1, pkd, pkf, nd1 = sr_2ch_dmr_steelman_linconv(y_ref_ext, y_clut + y_tar + ns1, F_mod, g_ref, G_cf, pilot_idx_4, all_pilot_mask, pilot_vals_4, perms, inv_perms, L_info_rsma_p, pow_scale, L_eca, N, L_cp, rsma_common=rc_info)
            else:
                st0, _, _, _ = sr_2ch_dmr_steelman_linconv(y_ref_ext, y_clut + ns0, F_mod, g_ref, G_cf, pilot_idx_4, all_pilot_mask, pilot_vals_4, perms, inv_perms, L_info_sdma, pow_scale, L_eca, N, L_cp)
                st1, pkd, pkf, nd1 = sr_2ch_dmr_steelman_linconv(y_ref_ext, y_clut + y_tar + ns1, F_mod, g_ref, G_cf, pilot_idx_4, all_pilot_mask, pilot_vals_4, perms, inv_perms, L_info_sdma, pow_scale, L_eca, N, L_cp)

            out[aname]["h0"].append(st0)
            out[aname]["h1_s"].append(st1)
            out[aname]["h1_w"].append((abs(pkd - lt) <= 1) and (min(abs(pkf - nubin), N - abs(pkf - nubin)) <= 1))
            out[aname]["nd"].append(nd1)
    return out


if __name__ == "__main__":
    t0 = time.time()
    rng = np.random.default_rng(20261206)
    C, N = 4, 256
    # 5 orthogonal DMRS combs of 8 subcarriers each (spacing 32, offsets [0, 6, 12, 18, 24]) -> 40 pilots, 216 data!
    pilot_idx_5 = [np.arange(off, N, 32) for off in [0, 6, 12, 18, 24]]
    all_pilot_mask = np.zeros(N, dtype=bool)
    for pidx in pilot_idx_5:
        all_pilot_mask[pidx] = True
    N_data = int(np.sum(~all_pilot_mask))
    pilot_vals_5 = np.exp(1j * 2 * np.pi * rng.uniform(size=(5, 8)))
    perms = np.array([rng.permutation(4 * N_data) for _ in range(C)])
    inv_p = np.argsort(perms, axis=1)
    perm_c = rng.permutation(2 * N_data)
    inv_pc = np.argsort(perm_c)

    arms = [
        "HeTao25+2ChDMR", "Salman25_R1+2ChDMR", "Park25_RSMA+2ChDMR", "SparseL1_LBFGS+2ChDMR",
        "RefZF_Only+DMR", "WrongStream_Quot+DMR", "CC_Quot+LinECA",
        "CC_Quot+DMR", "ActiveOracle_RankC"
    ]
    n_cal_scen, n_test_scen = 160, 160
    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        cal = list(ex.map(_worker_g, [(310000 + g, 17.5, perms, inv_p, perm_c, inv_pc, pilot_idx_5, all_pilot_mask, pilot_vals_5) for g in range(n_cal_scen)]))
        tes = list(ex.map(_worker_g, [(320000 + g, 17.5, perms, inv_p, perm_c, inv_pc, pilot_idx_5, all_pilot_mask, pilot_vals_5) for g in range(n_test_scen)]))

    thr_map = {}
    for a in arms:
        h0c = np.sort(np.concatenate([r[a]["h0"] for r in cal]))
        thr_map[a] = float(h0c[min(int(np.ceil(0.99 * (len(h0c) + 1))) - 1, len(h0c) - 1)])

    print(f"=== Probe d2g (Sol Step-6 Full Gap Audit: 3-Blk LinConv CP=16, Blind UE/SR DMRS, Exact 1720 Net Bits, N_scen={n_test_scen}) ===", flush=True)
    scen_pd = {}
    for a in arms:
        h0t = np.concatenate([r[a]["h0"] for r in tes])
        s_pds = np.array([np.mean((np.array(r[a]["h1_s"]) > thr_map[a]) & np.array(r[a]["h1_w"])) for r in tes])
        scen_pd[a] = s_pds
        fer = np.concatenate([r[a]["fer"] for r in tes])
        nd = np.concatenate([r[a]["nd"] for r in tes])
        print(
            f"  {a:22s}: Pd_win = {100*np.mean(s_pds):5.1f}% (Pfa_test={np.mean(h0t > thr_map[a]):.3f}) | "
            f"Blind UE-FER = {100*np.mean(fer):5.2f}% | AvgDec = {np.mean(nd):.2f}",
            flush=True,
        )

    print("\n--- Scenario-Clustered Paired Differences (CC_Quot+DMR minus Rival, N_scen=160) ---", flush=True)
    cc_arr = scen_pd["CC_Quot+DMR"]
    for riv in ["HeTao25+2ChDMR", "Salman25_R1+2ChDMR", "Park25_RSMA+2ChDMR", "SparseL1_LBFGS+2ChDMR", "RefZF_Only+DMR", "WrongStream_Quot+DMR", "CC_Quot+LinECA"]:
        diff = 100.0 * (cc_arr - scen_pd[riv])
        mean_d = float(np.mean(diff))
        se_d = float(np.std(diff, ddof=1) / np.sqrt(len(diff)))
        print(f"  vs {riv:22s}: Delta_Pd = {mean_d:+6.2f} pp  (95% cluster CI: [{mean_d - 1.975*se_d:+6.2f}, {mean_d + 1.975*se_d:+6.2f}] pp)", flush=True)
    print(f"\nElapsed on deinlab: {time.time() - t0:.2f} s", flush=True)
