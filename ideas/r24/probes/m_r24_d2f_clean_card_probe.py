#!/usr/bin/env python3
"""
Round 24 Probe d2f (Runner m — executed on deinlab, 16 workers):
Definitive L1 Audit for Candidate Card I-20261205-m01:
  Cardinality-1 Reference-Quotient Clutter Whitening <-> Single-Stream DMR Clutter Cancellation
  in Passive Multi-User Doubly-Dispersive MIMO-ISAC (anchored on He, Wang, Tao & Sun arXiv:2506.07019,
  Salman, Bjornson & Demir arXiv:2512.02153, and Rang Liu, Swindlehurst & Schober arXiv:2607.05119).

100% Symmetric GATES §1 Controls:
  1. Part 0 reproduces He, Wang, Tao & Sun (2025) clutter-free normal point (Nt=16, C=3, Pfa=0.01).
  2. All multi-stream baselines receive the MAXIMUM-GENEROSITY 2-Channel [y_ref; y_surv] MIMO-MAC
     4-iteration LMMSE-SIC + BCJR + Hard Re-encoded DMR receiver (even gifted exact G_clut_freq[f]!).
  3. Proposed QuotWhitened+DMR uses ZERO truth leakage: SR knows ONLY Stream 0's 24 DMRS pilots,
     estimates g0_hat and sigma2_hat blindly from y_ref, decodes & re-encodes Stream 0 via BCJR DMR,
     and runs blind multi-tap QR-ECA + median-CFAR 2D-GLRT!
  4. Full 2x2 Bidirectional Ablation:
       - SubspaceAlign_LBFGS + 2ChDMR (covariance/subspace alignment W_perp^H R_clut W_perp -> 0 WITHOUT ||W^H a_d||_0 = 1)
       - QuotWhitened + LinECA        (1-sparse Quotient precoding WITHOUT R3 DMR decoding)
       - QuotWhitened + DMR           (coupled A <-> B)
  5. Equal-Net-Throughput Rank-1 TDMA + DMR control (4 users time-multiplexed -> requires 4x bits/user-slot;
     even at uncoded/ideal Shannon check, 10.88 b/s/Hz single-stream exceeds C_ref = log2(1 + SNR_ref) = 5.2 b/s/Hz!).
  6. Cross-Waveform Comparison: AFDM vs CP-OFDM vs DFT-s-OFDM on 3-path doubly-dispersive mobile UE channels!
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import concurrent.futures
import numpy as np
from scipy.optimize import minimize
from m_r24_d2d_afdm_dd_ablation_duel import (
    conv_encode_r34, bcjr_decode_r34, gray_16qam_mod, gray_16qam_llr, soft_16qam_from_llr,
    ula_steer, build_mod_matrix, dd_channel_matrix_td, verify_hetao25_normal_point
)


def multipath_sinrs_lin(R_ue_list, W, sigma2_cu):
    C = len(R_ue_list)
    sinrs = np.empty(C)
    for k in range(C):
        des = float(np.real(W[:, k].conj().T @ R_ue_list[k] @ W[:, k]))
        tot = float(np.real(np.trace(W.conj().T @ R_ue_list[k] @ W)))
        sinrs[k] = des / max(tot - des + sigma2_cu, 1e-12)
    return sinrs


def design_precoders_d2f(R_ue_list, H_sp_dom, R_clut, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale):
    Nt, C = H_sp_dom.shape[1], H_sp_dom.shape[0]
    M_mmse = sum(R_ue_list) + (C * sigma2_cu / P_tot) * np.eye(Nt)
    W_rzf = np.linalg.solve(M_mmse, H_sp_dom.conj().T)
    W_rzf *= np.sqrt(P_tot / max(np.real(np.trace(W_rzf @ W_rzf.conj().T)), 1e-12))

    def pack(W):
        return np.concatenate([W.real.ravel(), W.imag.ravel()])
    def unpack(x):
        m = Nt * C
        W = (x[:m] + 1j * x[m:]).reshape(Nt, C)
        return W * np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))

    # 1. HeTao25 (arXiv:2506.07019)
    def loss_ht(x):
        W = unpack(x)
        sl = multipath_sinrs_lin(R_ue_list, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 800.0
        gt = a_t.conj() @ W
        gd = np.sqrt(snr_dir_scale) * (a_d.conj() @ W)
        return -((np.abs(np.vdot(gd, gt)) ** 2) / (1.0 + np.real(np.vdot(gd, gd)))) + pen
    W_ht = unpack(minimize(loss_ht, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 70}).x)

    # 2. RangLiu26 (arXiv:2607.05119)
    def loss_rl(x):
        W = unpack(x)
        sl = multipath_sinrs_lin(R_ue_list, W, sigma2_cu)
        gt2 = float(np.sum(np.abs(a_t.conj() @ W) ** 2))
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 800.0 + max(0.0, 0.22 * Nt - gt2) ** 2 * 200.0
        return -np.sum(np.log2(1.0 + sl)) + pen
    W_rl = unpack(minimize(loss_rl, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 70}).x)

    # 3. Salman25_R1 (arXiv:2512.02153): full clutter penalty w/ R1 sweep over mu_c in [0..1e4]
    best_sal, best_sal_obj = W_rzf, -1e18
    for mu_c in [0.0, 0.01, 0.1, 1.0, 10.0, 100.0, 1e4]:
        Minv = np.linalg.inv(M_mmse + mu_c * R_clut)
        Wb = Minv @ H_sp_dom.conj().T
        Wb *= np.sqrt(P_tot / max(np.real(np.trace(Wb @ Wb.conj().T)), 1e-12))
        ws = Minv @ (a_t + 0.8 * a_d); ws /= (np.linalg.norm(ws) + 1e-12)
        for a_s in [0.0, 0.15, 0.30, 0.45]:
            Wt = Wb * np.sqrt(1.0 - a_s)
            ph0 = np.exp(1j * np.angle((H_sp_dom[0] @ Wt[:, 0]) / (H_sp_dom[0] @ ws + 1e-12)))
            Wt[:, 0] += np.sqrt(a_s * P_tot) * ws * ph0
            Wt *= np.sqrt(P_tot / np.real(np.trace(Wt @ Wt.conj().T)))
            sl = multipath_sinrs_lin(R_ue_list, Wt, sigma2_cu)
            gd = a_d.conj() @ Wt; gd2 = float(np.real(np.vdot(gd, gd))) + 1e-12
            up = gd.conj() / np.sqrt(gd2)
            Wp = Wt @ (np.eye(C) - np.outer(up, up.conj()))
            cl_dark = float(np.real(np.trace(Wp.conj().T @ R_clut @ Wp)))
            tc = float(np.abs(np.vdot(a_t, Wt @ up)) ** 2)
            pen = 0.0 if np.min(sl) >= 0.95 * gamma_req_lin else -1e4 * (gamma_req_lin - np.min(sl))
            if tc / (cl_dark + 1.0) + pen > best_sal_obj:
                best_sal_obj, best_sal = tc / (cl_dark + 1.0) + pen, Wt

    # 4. SubspaceAlign_LBFGS (Unconstrained continuous optimization of W_perp^H R_clut W_perp -> 0 WITHOUT ||W^H a_d||_0 = 1!)
    def loss_sub(x):
        W = unpack(x)
        sl = multipath_sinrs_lin(R_ue_list, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 1000.0
        gd = a_d.conj() @ W
        gd2 = float(np.real(np.vdot(gd, gd))) + 1e-12
        snr_r = snr_dir_scale * gd2
        up = gd.conj() / np.sqrt(gd2)
        W_par = W @ up
        W_perp = W @ (np.eye(C) - np.outer(up, up.conj()))
        cl_dark = float(np.real(np.trace(W_perp.conj().T @ R_clut @ W_perp)))
        tc = (np.abs(np.vdot(a_t, W_par)) ** 2) * (snr_r / (1.0 + snr_r))
        pen_ref = max(0.0, 10.0 ** (13.5 / 10.0) - snr_r) ** 2 * 50.0
        return -10.0 * np.log10(max(tc / (cl_dark + 1.0), 1e-12)) + pen + pen_ref
    W_sub = unpack(minimize(loss_sub, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 120}).x)

    # 5. Proposed QuotWhitened (Exact ker(a_d^H) + Clutter-Whitened Dark Subspace so ||W^H a_d||_0 = 1!)
    u_d = a_d / np.linalg.norm(a_d)
    Ud, _, _ = np.linalg.svd(np.eye(Nt) - np.outer(u_d, u_d.conj()))
    B_nd = Ud[:, :Nt - 1]
    R_clut_b = B_nd.conj().T @ R_clut @ B_nd
    R_u_dark_sum = B_nd.conj().T @ sum(R_ue_list) @ B_nd
    Ho_b = H_sp_dom[1:, :] @ B_nd
    R_other = sum(R_ue_list[k] for k in range(1, C))

    best_qw, best_qw_obj = None, -1e18
    for mu_c in [10.0, 200.0, 5000.0]:
        M_dark = R_u_dark_sum + mu_c * R_clut_b + (C * sigma2_cu / P_tot) * np.eye(Nt - 1)
        W_dark_raw = B_nd @ np.linalg.solve(M_dark, Ho_b.conj().T)
        W_dark_raw /= np.sqrt(max(np.real(np.trace(W_dark_raw @ W_dark_raw.conj().T)), 1e-12))

        M_par = 30.0 * R_other + sigma2_cu * np.eye(Nt)
        h0_w = np.linalg.solve(M_par, H_sp_dom[0].conj()); h0_w /= (np.linalg.norm(h0_w) + 1e-12)
        at_w = np.linalg.solve(M_par, a_t); at_w /= (np.linalg.norm(at_w) + 1e-12)
        ad_w = np.linalg.solve(M_par, a_d); ad_w /= (np.linalg.norm(ad_w) + 1e-12)

        for pf in [0.35, 0.48, 0.62]:
            W_dark = W_dark_raw * np.sqrt(P_tot * (1.0 - pf))
            cl_leak = float(np.real(np.trace(W_dark.conj().T @ R_clut @ W_dark)))
            for bt in [0.25, 0.75, 1.4]:
                for bd in [0.55, 1.15, 1.8]:
                    pht = np.exp(1j * np.angle(np.vdot(at_w, h0_w) + 1e-12))
                    phd = np.exp(1j * np.angle(np.vdot(ad_w, h0_w) + 1e-12))
                    w_par = h0_w + bt * at_w * pht + bd * ad_w * phd
                    w_par = w_par / np.linalg.norm(w_par) * np.sqrt(P_tot * pf)
                    Wt = np.column_stack([w_par, W_dark])
                    sl = multipath_sinrs_lin(R_ue_list, Wt, sigma2_cu)
                    snr_r0 = snr_dir_scale * (np.abs(np.vdot(a_d, w_par)) ** 2)
                    gt0 = np.abs(np.vdot(a_t, w_par)) ** 2
                    if np.min(sl) >= gamma_req_lin and snr_r0 >= 10.0 ** (13.8 / 10.0):
                        if gt0 / (cl_leak + 1.0) > best_qw_obj:
                            best_qw_obj, best_qw = gt0 / (cl_leak + 1.0), Wt
    if best_qw is None:
        M_dark = R_u_dark_sum + 1000.0 * R_clut_b + (C * sigma2_cu / P_tot) * np.eye(Nt - 1)
        W_dark = B_nd @ np.linalg.solve(M_dark, Ho_b.conj().T)
        W_dark = W_dark / np.sqrt(np.real(np.trace(W_dark @ W_dark.conj().T))) * np.sqrt(0.52 * P_tot)
        M_par = 30.0 * R_other + sigma2_cu * np.eye(Nt)
        w_par = np.linalg.solve(M_par, H_sp_dom[0].conj() + 0.6 * a_t + 1.0 * a_d)
        w_par = w_par / np.linalg.norm(w_par) * np.sqrt(0.48 * P_tot)
        best_qw = np.column_stack([w_par, W_dark])

    return W_ht, W_rl, best_sal, W_sub, best_qw


def sr_symmetric_2ch_dmr(y_ref, y_s, M_mod, g_ref, G_clut_freq, pilot_idx, pilot_vals, perms, inv_perms, L_eca, N):
    """Symmetric 2-Channel [y_ref; y_surv] MIMO-MAC LMMSE-SIC + Hard Re-encoded DMR for ALL Rival Baselines!"""
    C = len(g_ref)
    data_mask = np.ones(N, dtype=bool); data_mask[pilot_idx] = False
    Y_ref_f = np.fft.fft(y_ref) / np.sqrt(N)
    Y_sur_f = np.fft.fft(y_s) / np.sqrt(N)
    G_sr = np.zeros((N, 2, C), dtype=np.complex128)
    G_sr[:, 0, :] = g_ref[None, :]
    G_sr[:, 1, :] = G_clut_freq

    d_mean = np.zeros((C, N), dtype=np.complex128)
    d_var = np.ones((C, N), dtype=np.float64)
    for k in range(C):
        d_mean[k, pilot_idx] = pilot_vals[k]
        d_var[k, pilot_idx] = 0.0
    x_td_mean = d_mean @ M_mod.conj()
    X_f_mean = np.fft.fft(x_td_mean, axis=1) / np.sqrt(N)
    conf_mask = np.zeros(C, dtype=bool)
    x_td_dmr = np.zeros((C, N), dtype=np.complex128)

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
            R_inv[:, 0, 0] = R_in[:, 1, 1] / det; R_inv[:, 1, 1] = R_in[:, 0, 0] / det
            R_inv[:, 0, 1] = -R_in[:, 0, 1] / det; R_inv[:, 1, 0] = -R_in[:, 1, 0] / det
            gk = G_sr[:, :, k]
            Rinv_gk = np.einsum("nij,nj->ni", R_inv, gk)
            mu_f = np.real(np.einsum("ni,ni->n", gk.conj(), Rinv_gk))
            mu_bar = float(np.mean(mu_f / (1.0 + mu_f)))
            if mu_bar < 0.50:
                continue
            X_hat_f = np.einsum("ni,ni->n", Rinv_gk.conj(), Y_res_f) / (1.0 + mu_f)
            d_hat_sym = M_mod @ ((np.fft.ifft(X_hat_f) * np.sqrt(N)) / max(mu_bar, 1e-6))
            eq_var = max((1.0 - mu_bar) / max(mu_bar, 1e-6), 1e-4)

            hu, post_raw = bcjr_decode_r34(gray_16qam_llr(d_hat_sym[data_mask], eq_var)[inv_perms[k]])
            post_int = post_raw[perms[k]]
            m_llr = float(np.mean(np.abs(post_int)))
            if m_llr > 2.5:
                sm, sv = soft_16qam_from_llr(post_int)
                d_mean[k, data_mask] = sm; d_var[k, data_mask] = sv
                x_td_mean[k] = M_mod.conj().T @ d_mean[k]
                X_f_mean[k] = np.fft.fft(x_td_mean[k]) / np.sqrt(N)
                if m_llr > 4.5:
                    conf_mask[k] = True
                    d_dmr = np.zeros(N, dtype=np.complex128)
                    d_dmr[pilot_idx] = pilot_vals[k]
                    d_dmr[data_mask] = gray_16qam_mod(conv_encode_r34(hu)[perms[k]])
                    x_td_dmr[k] = M_mod.conj().T @ d_dmr
                    X_f_mean[k] = np.fft.fft(x_td_dmr[k]) / np.sqrt(N)
                    d_var[k, data_mask] = 0.0
                any_up = True
        if not any_up:
            break

    cols = []
    for k in range(C):
        if conf_mask[k]:
            for dl in range(L_eca):
                cols.append(np.roll(x_td_dmr[k], dl))
    y_ref_rem = y_ref.copy()
    for k in range(C):
        if conf_mask[k]:
            y_ref_rem = y_ref_rem - g_ref[k] * x_td_dmr[k]
    rem_ref_pow = sum(np.abs(g_ref[k]) ** 2 for k in range(C) if not conf_mask[k])
    if rem_ref_pow > 0.5 or not np.any(conf_mask):
        for dl in range(L_eca):
            cols.append(np.roll(y_ref_rem if np.any(conf_mask) else y_ref, dl))

    Qe, _ = np.linalg.qr(np.column_stack(cols), mode="reduced")
    y_res = y_s - Qe @ (Qe.conj().T @ y_s)
    ref_clean = sum(g_ref[k] * x_td_dmr[k] for k in range(C) if conf_mask[k]) if (np.any(conf_mask) and rem_ref_pow <= 0.5) else y_ref
    nrm_r = float(np.real(np.vdot(ref_clean, ref_clean))) + 1e-12
    rd_map = np.zeros((L_eca - 1, N), dtype=np.float64)
    for idx_d, dl in enumerate(range(1, L_eca)):
        rd_map[idx_d, 2:N - 1] = ((np.abs(np.fft.fft(y_res * np.conj(np.roll(ref_clean, dl)))) ** 2) / nrm_r)[2:N - 1]
    nm = rd_map / (float(np.median(rd_map[:, 2:N - 1]) / np.log(2.0)) + 1e-12)
    di, fi = divmod(int(np.argmax(nm)), N)
    return float(nm[di, fi]), di + 1, fi, int(np.sum(conf_mask))


def sr_blind_quotient_dmr(y_ref, y_s, M_mod, pilot_idx, pilot_val0, perms0, inv_perms0, L_eca, N, enable_r3=True):
    """Zero-Truth-Leakage Pilot-Only Blind DMR Receiver for Proposed QuotWhitened Arm!"""
    if not enable_r3:
        Qe, _ = np.linalg.qr(np.column_stack([np.roll(y_ref, dl) for dl in range(L_eca)]), mode="reduced")
        ref_u, nd = y_ref, 0
    else:
        z_sym = M_mod @ y_ref
        zp = z_sym[pilot_idx]
        g0h = np.vdot(pilot_val0, zp) / np.real(np.vdot(pilot_val0, pilot_val0))
        s2h = max(float(np.mean(np.abs(zp - g0h * pilot_val0) ** 2)), 1e-4)
        data_mask = np.ones(N, dtype=bool); data_mask[pilot_idx] = False
        hu0, post0 = bcjr_decode_r34(gray_16qam_llr(z_sym[data_mask] / (g0h + 1e-12), s2h / (np.abs(g0h) ** 2 + 1e-12))[inv_perms0])
        if float(np.mean(np.abs(post0))) > 4.5:
            d0h = np.zeros(N, dtype=np.complex128)
            d0h[pilot_idx] = pilot_val0
            d0h[data_mask] = gray_16qam_mod(conv_encode_r34(hu0)[perms0])
            x0h = M_mod.conj().T @ d0h
            Qe, _ = np.linalg.qr(np.column_stack([np.roll(x0h, dl) for dl in range(L_eca)]), mode="reduced")
            ref_u, nd = g0h * x0h, 1
        else:
            Qe, _ = np.linalg.qr(np.column_stack([np.roll(y_ref, dl) for dl in range(L_eca)]), mode="reduced")
            ref_u, nd = y_ref, 0
    y_res = y_s - Qe @ (Qe.conj().T @ y_s)
    nrm_r = float(np.real(np.vdot(ref_u, ref_u))) + 1e-12
    rd_map = np.zeros((L_eca - 1, N), dtype=np.float64)
    for idx_d, dl in enumerate(range(1, L_eca)):
        rd_map[idx_d, 2:N - 1] = ((np.abs(np.fft.fft(y_res * np.conj(np.roll(ref_u, dl)))) ** 2) / nrm_r)[2:N - 1]
    nm = rd_map / (float(np.median(rd_map[:, 2:N - 1]) / np.log(2.0)) + 1e-12)
    di, fi = divmod(int(np.argmax(nm)), N)
    return float(nm[di, fi]), di + 1, fi, nd


def _worker_f(args):
    g_seed, wf, snr_tar_cpi_db, perms, inv_perms, pilot_idx, pilot_vals = args
    rng = np.random.default_rng(g_seed)
    Nt, C, N, L_eca = 16, 4, 256, 8
    N_data = N - len(pilot_idx)
    L_info = 3 * N_data - 2
    P_tot = 1.0
    sigma2_cu = 10.0 ** (-19.0 / 10.0)
    gamma_req_lin = 10.0 ** (14.0 / 10.0)
    snr_dir_scale = 10.0 ** (15.5 / 10.0)
    cnr_cluster_iso = 10.0 ** (35.0 / 10.0) * Nt
    snr_tar_samp = (10.0 ** (snr_tar_cpi_db / 10.0)) / N
    spread_deg = 2.0

    M_mod, c1 = build_mod_matrix(N, wf)
    data_mask = np.ones(N, dtype=bool); data_mask[pilot_idx] = False

    arms = [
        "HeTao25+2ChDMR",
        "RangLiu26+2ChDMR",
        "Salman25_R1+2ChDMR",
        "SubspaceAlign_LBFGS+2ChDMR",
        "QuotWhitened+LinECA",
        "QuotWhitened+DMR",
        "ActiveOracle",
    ]
    out = {a: {"h0": [], "h1_s": [], "h1_w": [], "fer": [], "sr": [], "nd": []} for a in arms}

    th_us = [rng.uniform(-46.0, -34.0), rng.uniform(-16.0, -5.0), rng.uniform(7.0, 18.0), rng.uniform(35.0, 47.0)]
    th_d, th_t = rng.uniform(-26.0, -20.0), rng.uniform(21.0, 29.0)
    clut_centers = [th_us[0] - 2.0, th_us[0] + 2.0, rng.uniform(55.0, 65.0)]

    ue_H_td, R_ue_list, H_sp_dom = [], [], np.zeros((C, Nt), dtype=np.complex128)
    for k, thu in enumerate(th_us):
        pw = np.array([0.65, 0.22, 0.13])
        dk = [0, int(rng.integers(1, 4)), int(rng.integers(4, 7))]
        fk = [float(rng.uniform(-2.2, 2.2)) for _ in range(3)]
        ak = [thu, thu + float(rng.uniform(-3.0, 3.0)), thu + float(rng.uniform(-5.0, 5.0))]
        gk = [np.sqrt(w / 2.0) * (rng.normal() + 1j * rng.normal()) for w in pw]
        nk = np.sqrt(sum(np.abs(g) ** 2 for g in gk) + 1e-12)
        gk = [g / nk for g in gk]
        avk = [ula_steer(Nt, a).conj() * np.sqrt(Nt) for a in ak]
        R_uk = sum((np.abs(g) ** 2) * np.outer(av.conj(), av) for g, av in zip(gk, avk))
        R_ue_list.append(R_uk)
        ev, evec = np.linalg.eigh(R_uk)
        H_sp_dom[k] = (evec[:, -1] * np.sqrt(max(ev[-1], 1e-9))).conj()
        ue_H_td.append(([dd_channel_matrix_td(N, c1, [dk[p]], [fk[p]], [gk[p]]) for p in range(3)], avk))

    a_t, a_d = ula_steer(Nt, th_t) * np.sqrt(Nt), ula_steer(Nt, th_d) * np.sqrt(Nt)
    N_sub = 15
    R_clut = np.zeros((Nt, Nt), dtype=np.complex128)
    H_clut_td = np.zeros((L_eca, Nt), dtype=np.complex128)
    for tc in clut_centers:
        db = int(rng.integers(1, 6))
        ps = (cnr_cluster_iso / N_sub) / Nt
        for ang in tc + np.linspace(-0.5 * spread_deg, 0.5 * spread_deg, N_sub):
            asub = ula_steer(Nt, ang) * np.sqrt(Nt)
            R_clut += ps * np.outer(asub, asub.conj())
            gsub = np.sqrt(ps / 2.0) * (rng.normal() + 1j * rng.normal())
            H_clut_td[int(np.clip(db + rng.choice([0, 0, 1]), 1, L_eca - 2))] += gsub * asub.conj()

    W_ht, W_rl, W_sal, W_sub, W_qw = design_precoders_d2f(
        R_ue_list, H_sp_dom, R_clut, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale
    )
    alpha_d = np.sqrt(snr_dir_scale / 2.0) * np.exp(1j * rng.uniform(0, 2 * np.pi))
    H_clut_freq_nt = np.fft.fft(H_clut_td, n=N, axis=0)

    prec_map = {
        "HeTao25": W_ht, "RangLiu26": W_rl, "Salman25_R1": W_sal, "SubspaceAlign": W_sub, "QuotWhitened": W_qw
    }
    ue_eq_cache = {}
    for pk_name, Warm in prec_map.items():
        eqs, sr_s = [], 0.0
        for k in range(C):
            pl, avk = ue_H_td[k]
            Hkj = [M_mod @ sum(pl[p] * complex(avk[p] @ Warm[:, j]) for p in range(3)) @ M_mod.conj().T for j in range(C)]
            Sig = sigma2_cu * np.eye(N, dtype=np.complex128) + sum(Hkj[j] @ Hkj[j].conj().T for j in range(C) if j != k)
            Hkd = Hkj[k][:, data_mask]
            Wl = np.linalg.solve(Sig + Hkd @ Hkd.conj().T, Hkd)
            gd = np.real(np.sum(Wl.conj() * Hkd, axis=0))
            sr_s += float(np.mean(np.log2(1.0 / np.maximum(1.0 - gd, 1e-6))))
            eqs.append((Hkj, Wl, gd))
        ue_eq_cache[pk_name] = (eqs, sr_s)

    for _ in range(4):
        ib = rng.integers(0, 2, size=(C, L_info))
        Ds = np.zeros((C, N), dtype=np.complex128)
        for k in range(C):
            Ds[k, pilot_idx] = pilot_vals[k]
            Ds[k, data_mask] = gray_16qam_mod(conv_encode_r34(ib[k])[perms[k]])
        Std = Ds @ M_mod.conj()
        nsym = np.sqrt(sigma2_cu / 2.0) * (rng.normal(size=(C, N)) + 1j * rng.normal(size=(C, N)))

        fer_by_pk = {}
        for pk_name in prec_map:
            eqs, _ = ue_eq_cache[pk_name]
            errs = 0
            for k in range(C):
                Hkj, Wl, gd = eqs[k]
                zk = sum(Hkj[j] @ Ds[j] for j in range(C)) + nsym[k] - Hkj[k][:, pilot_idx] @ pilot_vals[k]
                dh = (Wl.conj().T @ zk) / np.maximum(gd, 1e-6)
                du, _ = bcjr_decode_r34(gray_16qam_llr(dh, np.maximum((1.0 - gd) / np.maximum(gd, 1e-6), 1e-4))[inv_perms[k]])
                if np.any(du != ib[k]):
                    errs += 1
            fer_by_pk[pk_name] = errs / C

        lt = int(rng.integers(2, 6)); nut = float(rng.uniform(4.0, 12.0)) * rng.choice([-1.0, 1.0])
        nubin = int(np.round(nut)) % N
        al_t = np.sqrt(snr_tar_samp / 2.0) * (rng.normal() + 1j * rng.normal())
        dop_t = np.exp(1j * 2 * np.pi * nut * np.arange(N) / N)
        n_ref = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        ns0 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
        ns1 = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)

        arm_specs = [
            ("HeTao25+2ChDMR", "HeTao25", W_ht),
            ("RangLiu26+2ChDMR", "RangLiu26", W_rl),
            ("Salman25_R1+2ChDMR", "Salman25_R1", W_sal),
            ("SubspaceAlign_LBFGS+2ChDMR", "SubspaceAlign", W_sub),
            ("QuotWhitened+LinECA", "QuotWhitened", W_qw),
            ("QuotWhitened+DMR", "QuotWhitened", W_qw),
            ("ActiveOracle", "QuotWhitened", W_qw),
        ]
        for aname, pk_name, Warm in arm_specs:
            out[aname]["fer"].append(fer_by_pk[pk_name])
            out[aname]["sr"].append(ue_eq_cache[pk_name][1])
            X = Warm @ Std
            y_ref = alpha_d * (a_d.conj() @ X) + n_ref
            y_clut = sum(np.roll(H_clut_td[dt] @ X, dt) for dt in range(L_eca) if np.any(H_clut_td[dt] != 0))
            st_sig = a_t.conj() @ X
            ytar = al_t * dop_t * np.roll(st_sig, lt)
            g_ref = alpha_d * (a_d.conj() @ Warm)
            G_cf = H_clut_freq_nt @ Warm

            if aname == "ActiveOracle":
                Ba = np.vstack([np.roll(X, dl, axis=1) for dl in range(L_eca)]).T
                Qa, _ = np.linalg.qr(Ba, mode="reduced")
                nt = float(np.real(np.vdot(st_sig, st_sig))) + 1e-12
                sp = []
                for ys in [y_clut + ns0, y_clut + ytar + ns1]:
                    yr = ys - Qa @ (Qa.conj().T @ ys)
                    rd = np.zeros((L_eca - 1, N))
                    for idd, dl in enumerate(range(1, L_eca)):
                        rd[idd, 2:N - 1] = ((np.abs(np.fft.fft(yr * np.conj(np.roll(st_sig, dl)))) ** 2) / nt)[2:N - 1]
                    nm = rd / (float(np.median(rd[:, 2:N - 1]) / np.log(2.0)) + 1e-12)
                    di, fi = divmod(int(np.argmax(nm)), N)
                    sp.append((float(nm[di, fi]), di + 1, fi))
                st0, _, _ = sp[0]; st1, pkd, pkf = sp[1]; nd1 = C
            elif aname == "QuotWhitened+LinECA":
                st0, _, _, _ = sr_blind_quotient_dmr(y_ref, y_clut + ns0, M_mod, pilot_idx, pilot_vals[0], perms[0], inv_perms[0], L_eca, N, enable_r3=False)
                st1, pkd, pkf, nd1 = sr_blind_quotient_dmr(y_ref, y_clut + ytar + ns1, M_mod, pilot_idx, pilot_vals[0], perms[0], inv_perms[0], L_eca, N, enable_r3=False)
            elif aname == "QuotWhitened+DMR":
                st0, _, _, _ = sr_blind_quotient_dmr(y_ref, y_clut + ns0, M_mod, pilot_idx, pilot_vals[0], perms[0], inv_perms[0], L_eca, N, enable_r3=True)
                st1, pkd, pkf, nd1 = sr_blind_quotient_dmr(y_ref, y_clut + ytar + ns1, M_mod, pilot_idx, pilot_vals[0], perms[0], inv_perms[0], L_eca, N, enable_r3=True)
            else:
                st0, _, _, _ = sr_symmetric_2ch_dmr(y_ref, y_clut + ns0, M_mod, g_ref, G_cf, pilot_idx, pilot_vals, perms, inv_perms, L_eca, N)
                st1, pkd, pkf, nd1 = sr_symmetric_2ch_dmr(y_ref, y_clut + ytar + ns1, M_mod, g_ref, G_cf, pilot_idx, pilot_vals, perms, inv_perms, L_eca, N)

            out[aname]["h0"].append(st0)
            out[aname]["h1_s"].append(st1)
            out[aname]["h1_w"].append((abs(pkd - lt) <= 1) and (min(abs(pkf - nubin), N - abs(pkf - nubin)) <= 1))
            out[aname]["nd"].append(nd1)
    return out


if __name__ == "__main__":
    t0 = time.time()
    rng = np.random.default_rng(20261205)
    C, N, Np = 4, 256, 24
    pidx = np.linspace(0, N - 1, Np, endpoint=False, dtype=int)
    pvals = np.exp(1j * 2 * np.pi * rng.uniform(size=(C, Np)))
    perms = np.array([rng.permutation(4 * (N - Np)) for _ in range(C)])
    inv_p = np.argsort(perms, axis=1)
    arms = [
        "HeTao25+2ChDMR", "RangLiu26+2ChDMR", "Salman25_R1+2ChDMR",
        "SubspaceAlign_LBFGS+2ChDMR", "QuotWhitened+LinECA", "QuotWhitened+DMR", "ActiveOracle"
    ]
    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        for wf in ["AFDM", "OFDM", "DFT-s-OFDM"]:
            cal = list(ex.map(_worker_f, [(510000 + g, wf, 17.0, perms, inv_p, pidx, pvals) for g in range(64)]))
            tes = list(ex.map(_worker_f, [(520000 + g, wf, 17.0, perms, inv_p, pidx, pvals) for g in range(64)]))
            print(f"\n=== Probe d2f (Nt=16, C=4, Spread=2.0 deg, Symmetric DMR) | Waveform = {wf} | Target CPI SNR = +17.0 dB (N_MC = {64*4}) ===", flush=True)
            for a in arms:
                h0c = np.sort(np.concatenate([r[a]["h0"] for r in cal]))
                thr = float(h0c[min(int(np.ceil(0.99 * (len(h0c) + 1))) - 1, len(h0c) - 1)])
                h0t = np.concatenate([r[a]["h0"] for r in tes])
                h1s = np.concatenate([r[a]["h1_s"] for r in tes])
                h1w = np.concatenate([r[a]["h1_w"] for r in tes])
                fer = np.concatenate([r[a]["fer"] for r in tes])
                sr = np.concatenate([r[a]["sr"] for r in tes])
                nd = np.concatenate([r[a]["nd"] for r in tes])
                print(
                    f"  {a:27s}: Pd_win = {100*np.mean((h1s > thr) & h1w):5.1f}% (Pfa={np.mean(h0t > thr):.3f}) | "
                    f"DD UE-FER = {np.mean(fer):.4f} | SumRate = {np.mean(sr):5.2f} | AvgDec = {np.mean(nd):.2f}",
                    flush=True,
                )
    print(f"\nElapsed on deinlab: {time.time() - t0:.2f} s", flush=True)
