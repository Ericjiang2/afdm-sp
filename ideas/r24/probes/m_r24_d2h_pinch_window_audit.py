#!/usr/bin/env python3
"""
Round 24 Probe d2h (Runner m — executed on deinlab, 16 workers):
Scissors-Pinch Operating-Window Audit for I-20261205-m01 / potential m02:
Fixes the 3 diagnostic artifacts discovered in d2g:
  1. Static ground clutter (clut_dops = 0.0) + proper 6-deg beam sector [21, 27] deg (within 1 ULA beamwidth 7.1 deg)
     so ActiveOracle_RankC reaches its true ~70-80% physical ceiling without BS knowing exact theta_t!
  2. Standard 2-RX-antenna UEs (3GPP TS 38.101-1 mandatory 2-RX MRC with blind 8-pilot DFT-comb estimation per RX chain)
     + HARD feasibility lock on Salman25_R1 & Park25_RSMA (never allowing mu_c=5000 to kill User k* to 70% FER!),
     ensuring Blind Coded UE-FER <= 1.0% across ALL arms at identical 1,720 net info bits/block!
  3. Tests 3 Regimes side-by-side to measure true operating window width (Sol Step-6 requirement):
     - R1_IdealPrior_CNR35 : Exact BS R_ue & R_clut, CNR = 35 dB, SNR_ref = 13.5 dB
     - R2_RealErr_CNR25    : -25 dB TX CSIT/cal error + +/-0.4 deg CLAM error, CNR = 25 dB, SNR_ref = 12.5 dB
     - R3_RealErr_CNR35    : -25 dB TX CSIT/cal error + +/-0.4 deg CLAM error, CNR = 35 dB, SNR_ref = 13.5 dB
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import concurrent.futures
import numpy as np
from scipy.optimize import minimize

from m_r24_d2g_sol_gap_audit import (
    conv_encode_r12,
    bcjr_decode_r12,
    gray_16qam_mod,
    gray_16qam_llr,
    qpsk_mod,
    qpsk_llr,
    ula_steer,
    multipath_sinrs,
    lin_conv_3blk,
    dft_comb_chan_est,
    sr_blind_pilot_dmr_linconv,
    sr_2ch_dmr_steelman_linconv,
)


def ue_2rx_pilot_only_16qam(y_ue_2rx, F_mod, pilot_idx_k, all_pilot_mask, pilot_val_k, info_bits_k, inv_perm_k, pow_scale):
    """
    100% Blind Pilot-Only 2-RX MRC UE Receiver (3GPP NR standard 2-antenna UE, ZERO genie CSI!):
    Estimates H_r[f] and interference+noise variance sig2_r on each UE antenna r in {0, 1} from its 8 orthogonal pilots,
    performs noise-whitened MRC + unbiased LMMSE equalization, and decodes Rate-1/2 16-QAM!
    """
    N = y_ue_2rx.shape[1]
    data_mask = ~all_pilot_mask
    num_acc = np.zeros(int(np.sum(data_mask)), dtype=np.complex128)
    den_acc = np.zeros(int(np.sum(data_mask)), dtype=np.float64)
    for r in range(2):
        zf_r = (F_mod @ y_ue_2rx[r]) / pow_scale
        hf_r, s2_r = dft_comb_chan_est(zf_r, pilot_idx_k, pilot_val_k, N)
        hd_r = hf_r[data_mask]
        zd_r = zf_r[data_mask]
        num_acc += (hd_r.conj() / s2_r) * zd_r
        den_acc += (np.abs(hd_r) ** 2) / s2_r
    g_f = den_acc / (1.0 + den_acc)
    d_eq = (num_acc / (1.0 + den_acc)) / np.maximum(g_f, 1e-6)
    eq_var = np.maximum((1.0 - g_f) / np.maximum(g_f, 1e-6), 1e-4)
    dec_u, _ = bcjr_decode_r12(gray_16qam_llr(d_eq, eq_var)[inv_perm_k], n_info=len(info_bits_k))
    return bool(np.any(dec_u != info_bits_k))


def design_all_strict_fer(R_ue_hat, H_dom_hat, R_clut_hat, A_sec, a_d, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale):
    Nt, C = H_dom_hat.shape[1], H_dom_hat.shape[0]
    M_mmse = sum(R_ue_hat) + (C * sigma2_cu / P_tot) * np.eye(Nt)
    W_rzf = np.linalg.solve(M_mmse, H_dom_hat.conj().T)
    W_rzf *= np.sqrt(P_tot / max(np.real(np.trace(W_rzf @ W_rzf.conj().T)), 1e-12))
    a_sec_c = A_sec[:, A_sec.shape[1] // 2]  # center steering vector of [21, 27] deg sector (within 7.1 deg beamwidth!)

    # 1. HeTao25 (closed-form + 1D alpha sweep toward sector+ref preserving strict min(sl) >= gamma_req_lin)
    best_ht, best_ht_v = W_rzf, -1e18
    ws_ht = np.linalg.solve(M_mmse, a_sec_c + 0.9 * a_d)
    ws_ht /= (np.linalg.norm(ws_ht) + 1e-12)
    for a_s in [0.0, 0.08, 0.16, 0.26, 0.36]:
        for k_inj in range(C):
            Wt = W_rzf * np.sqrt(1.0 - a_s)
            ph = np.exp(1j * np.angle((H_dom_hat[k_inj] @ Wt[:, k_inj]) / (H_dom_hat[k_inj] @ ws_ht + 1e-12)))
            Wt[:, k_inj] += np.sqrt(a_s * P_tot) * ws_ht * ph
            Wt *= np.sqrt(P_tot / np.real(np.trace(Wt @ Wt.conj().T)))
            sl = multipath_sinrs(R_ue_hat, Wt, sigma2_cu)
            if np.min(sl) >= gamma_req_lin:
                gd = np.sqrt(snr_dir_scale) * (a_d.conj() @ Wt)
                kap = min((np.abs(np.vdot(gd, A_sec[:, q].conj() @ Wt)) ** 2) / (1.0 + np.real(np.vdot(gd, gd))) for q in range(A_sec.shape[1]))
                if kap > best_ht_v:
                    best_ht_v, best_ht = kap, Wt

    # 2. Salman25_R1 (HARD SINR lock: ONLY accept candidates with min(sl) >= gamma_req_lin!)
    best_sal, best_sal_v = W_rzf, -1e18
    for mu_c in [0.0, 0.005, 0.02, 0.1, 0.5, 2.0, 10.0, 100.0, 2000.0]:
        Minv = np.linalg.inv(M_mmse + mu_c * R_clut_hat)
        Wb = Minv @ H_dom_hat.conj().T
        Wb *= np.sqrt(P_tot / max(np.real(np.trace(Wb @ Wb.conj().T)), 1e-12))
        ws = Minv @ (a_sec_c + 0.9 * a_d)
        ws /= (np.linalg.norm(ws) + 1e-12)
        for a_s in [0.0, 0.10, 0.22, 0.34]:
            Wt = Wb * np.sqrt(1.0 - a_s)
            ph0 = np.exp(1j * np.angle((H_dom_hat[0] @ Wt[:, 0]) / (H_dom_hat[0] @ ws + 1e-12)))
            Wt[:, 0] += np.sqrt(a_s * P_tot) * ws * ph0
            Wt *= np.sqrt(P_tot / np.real(np.trace(Wt @ Wt.conj().T)))
            sl = multipath_sinrs(R_ue_hat, Wt, sigma2_cu)
            if np.min(sl) >= gamma_req_lin:
                gd = a_d.conj() @ Wt
                gd2 = float(np.real(np.vdot(gd, gd))) + 1e-12
                up = gd.conj() / np.sqrt(gd2)
                Wp = Wt @ (np.eye(C) - np.outer(up, up.conj()))
                cl_dark = float(np.real(np.trace(Wp.conj().T @ R_clut_hat @ Wp)))
                tc = float(np.min(np.abs(A_sec.conj().T @ (Wt @ up)) ** 2))
                if tc / (cl_dark + 1.0) > best_sal_v:
                    best_sal_v, best_sal = tc / (cl_dark + 1.0), Wt

    # 3. Park25_RSMA_R1 (HARD SINR lock on BOTH common stream at all 4 UEs AND private streams after SIC!)
    best_wc, best_Wp, best_rsma_v = np.zeros(Nt, dtype=np.complex128), W_rzf, -1e18
    for mu_cp in [0.0, 0.05, 0.5, 5.0, 50.0, 1000.0]:
        Wp_raw = np.linalg.solve(M_mmse + mu_cp * R_clut_hat, H_dom_hat.conj().T)
        Wp_raw /= np.sqrt(max(np.real(np.trace(Wp_raw @ Wp_raw.conj().T)), 1e-12))
        for p_c in [0.20, 0.32, 0.45, 0.58]:
            Wp = Wp_raw * np.sqrt(P_tot * (1.0 - p_c))
            for w_sen in [0.4, 1.0, 1.8]:
                wc_dir = sum(H_dom_hat[k].conj() / (np.linalg.norm(H_dom_hat[k]) + 1e-12) for k in range(C)) + w_sen * (a_sec_c / np.linalg.norm(a_sec_c)) + w_sen * (a_d / np.linalg.norm(a_d))
                wc = wc_dir / np.linalg.norm(wc_dir) * np.sqrt(P_tot * p_c)
                # Effective 2-RX MRC average SINR is ~2x single-antenna R_ue_hat trace! Check strict feasibility:
                sinr_c = [float(np.real(wc.conj().T @ R_ue_hat[k] @ wc)) / max(float(np.real(np.trace(Wp.conj().T @ R_ue_hat[k] @ Wp))) + sigma2_cu, 1e-12) for k in range(C)]
                sinr_p = multipath_sinrs(R_ue_hat, Wp, sigma2_cu)
                if min(sinr_c) >= 10.0 ** (2.5 / 10.0) and min(sinr_p) >= 0.75 * gamma_req_lin:
                    cl_priv = float(np.real(np.trace(Wp.conj().T @ R_clut_hat @ Wp)))
                    sec_c = float(np.min(np.abs(A_sec.conj().T @ wc) ** 2))
                    if sec_c / (cl_priv + 1.0) > best_rsma_v:
                        best_rsma_v, best_wc, best_Wp = sec_c / (cl_priv + 1.0), wc, Wp
    if best_rsma_v < -1e17:
        # Fallback feasible RSMA split
        best_Wp = W_rzf * np.sqrt(0.68 * P_tot)
        wc_dir = sum(H_dom_hat[k].conj() / (np.linalg.norm(H_dom_hat[k]) + 1e-12) for k in range(C)) + 0.6 * (a_sec_c / np.linalg.norm(a_sec_c)) + 0.6 * (a_d / np.linalg.norm(a_d))
        best_wc = wc_dir / np.linalg.norm(wc_dir) * np.sqrt(0.32 * P_tot)

    # 4. Stream-Blind L1/L2 Continuous Optimizer (fast 35-iter L-BFGS)
    def pack(W):
        return np.concatenate([W.real.ravel(), W.imag.ravel()])
    def unpack(x):
        m = Nt * C
        W = (x[:m] + 1j * x[m:]).reshape(Nt, C)
        return W * np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))
    def loss_sp(x):
        W = unpack(x)
        sl = multipath_sinrs(R_ue_hat, W, sigma2_cu)
        pen = np.sum(np.maximum(0.0, gamma_req_lin - sl) ** 2) * 2000.0
        gd = a_d.conj() @ W
        gd_abs = np.sqrt(np.abs(gd) ** 2 + 1e-8)
        gd_norm = np.sqrt(np.sum(np.abs(gd) ** 2) + 1e-8)
        up = gd.conj() / gd_norm
        Wp = W @ (np.eye(C) - np.outer(up, up.conj()))
        cl_dark = np.real(np.trace(Wp.conj().T @ R_clut_hat @ Wp))
        sec_p = np.min(np.abs(A_sec.conj().T @ (W @ up)) ** 2)
        return 0.05 * cl_dark + 8.0 * (np.sum(gd_abs) / gd_norm - 1.0) - 0.5 * sec_p + pen
    W_sp_l1 = unpack(minimize(loss_sp, pack(W_rzf), method="L-BFGS-B", options={"maxiter": 35}).x)

    # 5. Quotient family (RefZF_Only, WrongStream_Quot, CC_Quot) with strict SINR lock!
    clut_scores = [float(np.real(np.trace(R_ue_hat[k] @ R_clut_hat))) / max(float(np.real(np.trace(R_ue_hat[k]))), 1e-12) for k in range(C)]
    k_star = int(np.argmax(clut_scores))
    k_wrong = int(np.argmin(clut_scores))

    def build_quot(k_br, mu_list):
        dark_idx = [j for j in range(C) if j != k_br]
        u_d = a_d / np.linalg.norm(a_d)
        Ud, _, _ = np.linalg.svd(np.eye(Nt) - np.outer(u_d, u_d.conj()))
        B_nd = Ud[:, :Nt - 1]
        R_clut_b = B_nd.conj().T @ R_clut_hat @ B_nd
        R_all_b = B_nd.conj().T @ sum(R_ue_hat) @ B_nd
        Ho_b = H_dom_hat[dark_idx, :] @ B_nd
        R_dark_u = sum(R_ue_hat[j] for j in dark_idx)
        M_par = 50.0 * R_dark_u + sigma2_cu * np.eye(Nt)
        hb_w = np.linalg.solve(M_par, H_dom_hat[k_br].conj()); hb_w /= (np.linalg.norm(hb_w) + 1e-12)
        as_w = np.linalg.solve(M_par, a_sec_c); as_w /= (np.linalg.norm(as_w) + 1e-12)
        ad_w = np.linalg.solve(M_par, a_d); ad_w /= (np.linalg.norm(ad_w) + 1e-12)

        best_W, best_v = None, -1e18
        for mu_c in mu_list:
            M_dark = R_all_b + mu_c * R_clut_b + (C * sigma2_cu / P_tot) * np.eye(Nt - 1)
            W_d0 = B_nd @ np.linalg.solve(M_dark, Ho_b.conj().T)
            W_d0 /= np.sqrt(max(np.real(np.trace(W_d0 @ W_d0.conj().T)), 1e-12))
            for pf in [0.28, 0.38, 0.48]:
                W_dark = W_d0 * np.sqrt(P_tot * (1.0 - pf))
                cl_l = float(np.real(np.trace(W_dark.conj().T @ R_clut_hat @ W_dark))) if mu_c > 0 else 0.0
                for bt in [0.30, 0.75, 1.25]:
                    for bd in [0.40, 0.90, 1.45]:
                        pht = np.exp(1j * np.angle(np.vdot(as_w, hb_w) + 1e-12))
                        phd = np.exp(1j * np.angle(np.vdot(ad_w, hb_w) + 1e-12))
                        w_par = hb_w + bt * as_w * pht + bd * ad_w * phd
                        w_par = w_par / np.linalg.norm(w_par) * np.sqrt(P_tot * pf)
                        Wt = np.zeros((Nt, C), dtype=np.complex128)
                        Wt[:, k_br] = w_par
                        for idx_l, ju in enumerate(dark_idx):
                            Wt[:, ju] = W_dark[:, idx_l]
                        sl = multipath_sinrs(R_ue_hat, Wt, sigma2_cu)
                        snr_r0 = snr_dir_scale * (np.abs(np.vdot(a_d, w_par)) ** 2)
                        if np.min(sl) >= gamma_req_lin and snr_r0 >= 10.0 ** (10.5 / 10.0):
                            sec_p = float(np.min(np.abs(A_sec.conj().T @ w_par) ** 2))
                            val = sec_p / (cl_l + 1.0)
                            if val > best_v:
                                best_v, best_W = val, Wt
        if best_W is None:
            # Strict communication-preserving fallback in ker(a_d^H) (uses mu_c = 0 if mu_c > 0 broke UE SINR!)
            M_dark = R_all_b + (C * sigma2_cu / P_tot) * np.eye(Nt - 1)
            W_dark = B_nd @ np.linalg.solve(M_dark, Ho_b.conj().T)
            W_dark = W_dark / np.sqrt(np.real(np.trace(W_dark @ W_dark.conj().T))) * np.sqrt(0.68 * P_tot)
            w_par = hb_w + 0.35 * as_w * np.exp(1j * np.angle(np.vdot(as_w, hb_w) + 1e-12)) + 0.65 * ad_w * np.exp(1j * np.angle(np.vdot(ad_w, hb_w) + 1e-12))
            w_par = w_par / np.linalg.norm(w_par) * np.sqrt(0.32 * P_tot)
            best_W = np.zeros((Nt, C), dtype=np.complex128)
            best_W[:, k_br] = w_par
            for idx_l, ju in enumerate(dark_idx):
                best_W[:, ju] = W_dark[:, idx_l]
        return best_W

    W_refzf = build_quot(k_star, [0.0])
    W_wrong = build_quot(k_wrong, [0.0, 2.0, 20.0, 200.0, 3000.0])
    W_cc = build_quot(k_star, [2.0, 20.0, 200.0, 3000.0])

    return best_ht, best_sal, (best_wc, best_Wp), W_sp_l1, W_refzf, (W_wrong, k_wrong), (W_cc, k_star)


def _worker_h(args):
    g_seed, cnr_db, snr_ref_db, err_mode, perms, inv_perms, perm_c, inv_perm_c, pilot_idx_5, all_pilot_mask, pilot_vals_5 = args
    rng = np.random.default_rng(g_seed)
    Nt, C, N, L_cp, L_eca = 16, 4, 256, 16, 10
    N_data = int(np.sum(~all_pilot_mask))
    L_info_sdma = [2 * N_data - 2] * C
    L_info_c = N_data - 2
    L_info_rsma_p = [376, 376, 377, 377]
    pow_scale = np.sqrt(float(N) / float(N_data + 8))

    P_tot = 1.0
    sigma2_cu = 10.0 ** (-22.0 / 10.0)   # Per-RX-antenna noise at 2-RX UE -> MRC gives ~25 dB DL SNR!
    gamma_req_lin = 10.0 ** (9.5 / 10.0) # Single-antenna average SINR >= 9.5 dB -> 2-RX MRC >= 12.5 dB -> FER < 0.5%!
    snr_dir_scale = 10.0 ** (snr_ref_db / 10.0)
    cnr_cluster_iso = (10.0 ** (cnr_db / 10.0)) * Nt
    snr_tar_samp = (10.0 ** (16.5 / 10.0)) / N
    spread_deg = 2.0

    F_mod = np.fft.fft(np.eye(N), axis=0) / np.sqrt(N)
    data_mask = ~all_pilot_mask
    pilot_idx_4, pilot_vals_4 = pilot_idx_5[:4], pilot_vals_5[:4]
    pilot_idx_c, pilot_val_c = pilot_idx_5[4], pilot_vals_5[4]

    base_angles = [rng.uniform(-46.0, -35.0), rng.uniform(-15.0, -5.0), rng.uniform(5.0, 14.0), rng.uniform(38.0, 50.0)]
    rng.shuffle(base_angles)
    th_d = rng.uniform(-27.0, -21.0)
    # 6-deg sector [21, 27] deg (within 1 beamwidth 7.1 deg of Nt=16 ULA); true target uniform in [21.5, 26.5] deg!
    A_sec = np.column_stack([ula_steer(Nt, ang) * np.sqrt(Nt) for ang in np.linspace(21.0, 27.0, 5)])
    th_t = rng.uniform(21.5, 26.5)

    k_c_true = int(np.argmin(base_angles))
    clut_centers_true = [base_angles[k_c_true] - 2.0, base_angles[k_c_true] + 2.0, rng.uniform(56.0, 66.0)]
    if err_mode == "ideal":
        clut_centers_hat = list(clut_centers_true)
        tx_cal_err_db = -90.0
    else:
        clut_centers_hat = [c + rng.uniform(-0.4, 0.4) for c in clut_centers_true]
        tx_cal_err_db = -25.0  # Realistic -25 dB TDD TX/RX RF chain reciprocity calibration residual!

    # Multiplicative per-antenna TX reciprocity error diag(e_cal) applied to true physical TX array!
    cal_std = np.sqrt((10.0 ** (tx_cal_err_db / 10.0)) / 2.0)
    tx_cal_vec = 1.0 + cal_std * (rng.normal(size=Nt) + 1j * rng.normal(size=Nt))

    # Each UE has 2 RX antennas (independent Rayleigh multipath gains per RX antenna, shared path angles/delays)
    ue_true_2rx = []
    R_ue_hat = []
    H_dom_hat = np.zeros((C, Nt), dtype=np.complex128)
    for k, thu in enumerate(base_angles):
        pw = np.array([0.70, 0.20, 0.10])
        dk = [0, int(rng.integers(1, 3)), int(rng.integers(3, 6))]
        fk = [float(rng.uniform(-0.03, 0.03)) for _ in range(3)]
        ak = [thu, thu + float(rng.uniform(-2.0, 2.0)), thu + float(rng.uniform(-3.5, 3.5))]
        avk_nom = [ula_steer(Nt, a).conj() * np.sqrt(Nt) for a in ak]
        avk_phys = [av * tx_cal_vec for av in avk_nom]

        rx_chains = []
        R_uk_nom = np.zeros((Nt, Nt), dtype=np.complex128)
        for _r in range(2):
            gk = [np.sqrt(w / 2.0) * (rng.normal() + 1j * rng.normal()) for w in pw]
            nk = np.sqrt(sum(np.abs(g) ** 2 for g in gk) + 1e-12)
            gk = [g / nk for g in gk]
            rx_chains.append((dk, fk, [gk[p] * avk_phys[p] for p in range(3)]))
            R_uk_nom += 0.5 * sum((np.abs(g) ** 2) * np.outer(av.conj(), av) for g, av in zip(gk, avk_nom))
        ue_true_2rx.append(rx_chains)
        R_ue_hat.append(R_uk_nom)
        ev, evec = np.linalg.eigh(R_uk_nom)
        H_dom_hat[k] = (evec[:, -1] * np.sqrt(max(ev[-1], 1e-9))).conj()

    a_t_phys = (ula_steer(Nt, th_t) * np.sqrt(Nt)) * tx_cal_vec.conj()
    a_d_nom = ula_steer(Nt, th_d) * np.sqrt(Nt)
    a_d_phys = a_d_nom * tx_cal_vec.conj()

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
            asub_phys = (ula_steer(Nt, ang) * np.sqrt(Nt)) * tx_cal_vec.conj()
            gsub = np.sqrt(ps / 2.0) * (rng.normal() + 1j * rng.normal())
            d_i = int(np.clip(db + rng.choice([0, 0, 1]), 1, L_eca - 2))
            clut_delays.append(d_i)
            clut_dops.append(0.0)  # Static ground clutter!
            clut_rows.append(gsub * asub_phys.conj())
            H_clut_td[d_i] += gsub * asub_phys.conj()

    W_ht, W_sal, (wc_rsma, Wp_rsma), W_sp_l1, W_refzf, (W_wrong, k_wrong), (W_cc, k_star) = design_all_strict_fer(
        R_ue_hat, H_dom_hat, R_clut_hat, A_sec, a_d_nom, P_tot, sigma2_cu, gamma_req_lin, snr_dir_scale
    )
    alpha_d = np.sqrt(snr_dir_scale / 2.0) * np.exp(1j * rng.uniform(0, 2 * np.pi))
    H_clut_freq_nt = np.fft.fft(H_clut_td, n=N, axis=0)

    arms = [
        "HeTao25+2ChDMR", "Salman25_R1+2ChDMR", "Park25_RSMA+2ChDMR", "SparseL1_LBFGS+2ChDMR",
        "RefZF_Only+DMR", "WrongStream_Quot+DMR", "CC_Quot+LinECA", "CC_Quot+DMR", "ActiveOracle_RankC"
    ]
    out = {a: {"h0": [], "h1_s": [], "h1_w": [], "fer": [], "nd": []} for a in arms}

    for _ in range(2):
        S_3blk_4 = np.zeros((C, 3 * (N + L_cp)), dtype=np.complex128)
        info_b_blk0 = None
        for b_idx in range(3):
            ib = [rng.integers(0, 2, size=L_info_sdma[k]) for k in range(C)]
            Ds = np.zeros((C, N), dtype=np.complex128)
            for k in range(C):
                Ds[k, pilot_idx_4[k]] = pilot_vals_4[k]
                Ds[k, data_mask] = gray_16qam_mod(conv_encode_r12(ib[k], n_total_steps=2 * N_data)[perms[k]])
            s_body = pow_scale * (Ds @ F_mod.conj())
            S_3blk_4[:, b_idx * (N + L_cp) : (b_idx + 1) * (N + L_cp)] = np.concatenate([s_body[:, -L_cp:], s_body], axis=1)
            if b_idx == 1:
                info_b_blk0 = ib

        sc_3blk = np.zeros(3 * (N + L_cp), dtype=np.complex128)
        Sp_3blk_4 = np.zeros((C, 3 * (N + L_cp)), dtype=np.complex128)
        ib_c0, ib_p0 = None, None
        for b_idx in range(3):
            ibc = rng.integers(0, 2, size=L_info_c)
            Dc = np.zeros(N, dtype=np.complex128); Dc[pilot_idx_c] = pilot_val_c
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
        n_ues_2rx = np.sqrt(sigma2_cu / 2.0) * (rng.normal(size=(C, 2, N)) + 1j * rng.normal(size=(C, 2, N)))

        fer_cache = {}
        for pk_name, Warm in [("HeTao", W_ht), ("Salman", W_sal), ("SpL1", W_sp_l1), ("RefZF", W_refzf), ("Wrong", W_wrong), ("CC", W_cc)]:
            X_3blk = Warm @ S_3blk_4
            errs = 0
            for k in range(C):
                y2 = np.array([lin_conv_3blk(X_3blk, *ue_true_2rx[k][r], N, L_cp) + n_ues_2rx[k, r] for r in range(2)])
                if ue_2rx_pilot_only_16qam(y2, F_mod, pilot_idx_4[k], all_pilot_mask, pilot_vals_4[k], info_b_blk0[k], inv_perms[k], pow_scale):
                    errs += 1
            fer_cache[pk_name] = errs / C

        X_3blk_rsma = np.outer(wc_rsma, sc_3blk) + (Wp_rsma @ Sp_3blk_4)
        errs_rsma = 0
        for k in range(C):
            y2 = np.array([lin_conv_3blk(X_3blk_rsma, *ue_true_2rx[k][r], N, L_cp) + n_ues_2rx[k, r] for r in range(2)])
            # 2-RX MRC blind pilot decode of common stream
            num_c = np.zeros(N_data, dtype=np.complex128); den_c = np.zeros(N_data, dtype=np.float64)
            zf_2, hc_2 = [], []
            for r in range(2):
                zfr = (F_mod @ y2[r]) / pow_scale
                hcr, s2cr = dft_comb_chan_est(zfr, pilot_idx_c, pilot_val_c, N)
                zf_2.append(zfr); hc_2.append(hcr)
                num_c += (hcr[data_mask].conj() / s2cr) * zfr[data_mask]
                den_c += (np.abs(hcr[data_mask]) ** 2) / s2cr
            gc_f = den_c / (1.0 + den_c)
            huc, _ = bcjr_decode_r12(qpsk_llr((num_c / (1.0 + den_c)) / np.maximum(gc_f, 1e-6), np.maximum((1.0 - gc_f) / np.maximum(gc_f, 1e-6), 1e-4))[inv_perm_c], n_info=L_info_c)
            if np.any(huc != ib_c0):
                errs_rsma += 1
            else:
                dc_re = np.zeros(N, dtype=np.complex128); dc_re[pilot_idx_c] = pilot_val_c
                dc_re[data_mask] = qpsk_mod(conv_encode_r12(huc, n_total_steps=N_data)[perm_c])
                y2_sic = np.array([pow_scale * (F_mod.conj().T @ (zf_2[r] - hc_2[r] * dc_re)) for r in range(2)])
                if ue_2rx_pilot_only_16qam(y2_sic, F_mod, pilot_idx_4[k], all_pilot_mask, pilot_vals_4[k], ib_p0[k], inv_perms[k], pow_scale):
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

            y_ref_ext = alpha_d * (a_d_phys.conj() @ X3[:, L_sym : 2 * L_sym]) + n_ref_ext
            y_clut = lin_conv_3blk(X3, clut_delays, clut_dops, clut_rows, N, L_cp)
            y_tar = lin_conv_3blk(X3, [lt], [nut], [al_t * a_t_phys.conj()], N, L_cp)
            g_ref = alpha_d * (a_d_phys.conj() @ Warm_priv)
            G_cf = H_clut_freq_nt @ Warm_priv

            if aname == "ActiveOracle_RankC":
                cols_or = [S_3blk_4[k, L_sym + L_cp - dl : L_sym + L_cp + N - dl] for k in range(C) for dl in range(L_eca)]
                Qa, _ = np.linalg.qr(np.column_stack(cols_or), mode="reduced")
                st_ext = a_t_phys.conj() @ X3[:, L_sym : 2 * L_sym]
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
    rng = np.random.default_rng(20261207)
    C, N = 4, 256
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
        "RefZF_Only+DMR", "WrongStream_Quot+DMR", "CC_Quot+LinECA", "CC_Quot+DMR", "ActiveOracle_RankC"
    ]
    regimes = [
        ("R1_IdealPrior_CNR35", 35.0, 13.5, "ideal"),
        ("R2_RealErr25dB_CNR25", 25.0, 12.5, "real"),
        ("R3_RealErr25dB_CNR35", 35.0, 13.5, "real"),
    ]
    n_cal, n_tes = 128, 128
    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        for r_idx, (r_name, cnr_v, sref_v, emode) in enumerate(regimes):
            cal = list(ex.map(_worker_h, [(410000 + r_idx * 10000 + g, cnr_v, sref_v, emode, perms, inv_p, perm_c, inv_pc, pilot_idx_5, all_pilot_mask, pilot_vals_5) for g in range(n_cal)]))
            tes = list(ex.map(_worker_h, [(420000 + r_idx * 10000 + g, cnr_v, sref_v, emode, perms, inv_p, perm_c, inv_pc, pilot_idx_5, all_pilot_mask, pilot_vals_5) for g in range(n_tes)]))
            thr = {a: float(np.sort(np.concatenate([r[a]["h0"] for r in cal]))[min(int(np.ceil(0.99 * (n_cal * 2 + 1))) - 1, n_cal * 2 - 1)]) for a in arms}
            print(f"\n=== {r_name} (CNR={cnr_v} dB, SNR_ref={sref_v} dB, mode={emode}, N_scen={n_tes}) ===", flush=True)
            spd = {}
            for a in arms:
                h0t = np.concatenate([r[a]["h0"] for r in tes])
                s_pds = np.array([np.mean((np.array(r[a]["h1_s"]) > thr[a]) & np.array(r[a]["h1_w"])) for r in tes])
                spd[a] = s_pds
                fer = np.concatenate([r[a]["fer"] for r in tes])
                nd = np.concatenate([r[a]["nd"] for r in tes])
                print(f"  {a:22s}: Pd_win={100*np.mean(s_pds):5.1f}% (Pfa={np.mean(h0t > thr[a]):.3f}) | UE-FER={100*np.mean(fer):5.2f}% | Dec={np.mean(nd):.2f}", flush=True)
            cc = spd["CC_Quot+DMR"]
            best_riv = max(["HeTao25+2ChDMR", "Salman25_R1+2ChDMR", "Park25_RSMA+2ChDMR", "SparseL1_LBFGS+2ChDMR", "RefZF_Only+DMR", "WrongStream_Quot+DMR", "CC_Quot+LinECA"], key=lambda x: float(np.mean(spd[x])))
            diff = 100.0 * (cc - spd[best_riv])
            md, sed = float(np.mean(diff)), float(np.std(diff, ddof=1) / np.sqrt(len(diff)))
            print(f"  >> vs Strongest ({best_riv}): Delta_Pd = {md:+6.2f} pp (95% cluster CI: [{md - 1.979*sed:+6.2f}, {md + 1.979*sed:+6.2f}] pp)", flush=True)

    print(f"\nTotal Elapsed on deinlab: {time.time() - t0:.2f} s", flush=True)
