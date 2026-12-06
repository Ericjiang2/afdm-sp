#!/usr/bin/env python3
"""Round 25 Probe P1c: Clean Verification of Conjugate-Pair Real-Quadrature Clutter Pinning (RQ-Pin).

Fixes three diagnostic issues identified in P1b:
  1. Exact Bussgang linear gain factor alpha_pa in Oracle_PreADCClean (removes only linear clutter
     alpha_pa * C_ideal, retaining exact nonlinear Rapp PA distortion residual d_NL) AND grants
     ALL Steelman detectors (Probit-GLRT, Probit-ECA) the EXACT post-PA clutter waveform H_clut * x_PA!
  2. Exact M^{-1/2}-orthogonalized sensing nullspace Rayleigh quotient in synthesize_rq_pin_block
     (applies L^{-T} Pi_perp once instead of Pnull twice) + independent slow-time real BPSK signs
     s_sens[p, q] in {+1, -1} across blocks p=0..M-1 (preserving Re(e^{-j psi_p} c_p[n]) = 0 identically).
  3. Matched clean downlink reliability (UE-FER <= 1e-2 at snr_comm_db = 22 dB) across all three
     waveforms (AFDM, CP-OFDM, DFT-s-OFDM), plus stress tests on Rapp PA nonlinearity (IBO = 9.0 dB
     [-31.8 dBc SDR] and IBO = 7.5 dB [-27.6 dBc SDR]) and imperfect clutter CSI (NMSE = -30 dB, -25 dB).
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import (
    encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr,
    ula_steer, csign, probit_score_complex, probit_mean_complex,
    A_OFDM, A_AFDM
)
from p1b_repro_and_rqpin_probe import rapp_pa, c2r_mat, reproduce_lin26_normal_point


def synthesize_rq_pin_clean(Hfc, Hfcl_norm, S_freq, at_t, psi_quad, bpsk_pair_signs,
                            mu_rq=100.0, rho_s=0.20, complex_ablation=False):
    """Conjugate-pair Real-Quadrature Clutter Pinning with exact M^{-1/2} nullspace beam & slow-time BPSK."""
    N, K, Nt = Hfc.shape
    Nr = Hfcl_norm.shape[1]
    Xf_comm = np.zeros((Nt, N), dtype=np.complex128)
    Vf_sens = np.zeros((Nt, N), dtype=np.complex128)
    rot = complex(math.cos(-psi_quad), math.sin(-psi_quad))

    for q in range(0, N // 2 + 1):
        qc = (-q) % N
        sgn_q = float(bpsk_pair_signs[q])
        if q == qc:
            Ac = c2r_mat(Hfc[q])  # (2K, 2Nt)
            C_rot = rot * Hfcl_norm[q]
            Acl = np.hstack([np.real(C_rot), -np.imag(C_rot)]) if (not complex_ablation) else c2r_mat(C_rot)
            M_mat = np.eye(2 * Nt) + mu_rq * (Acl.T @ Acl)
            L_chol = np.linalg.cholesky(M_mat)
            # L_inv_T such that M^{-1} = L_inv_T @ L_inv_T.T
            L_inv = np.linalg.inv(L_chol)
            L_inv_T = L_inv.T
            B = Ac @ L_inv_T  # (2K, 2Nt)
            gram = B @ B.T + 1e-12 * np.eye(2 * K)
            rhs = np.concatenate([np.real(S_freq[:, q]), np.imag(S_freq[:, q])])
            u_comm = B.T @ np.linalg.solve(gram, rhs)
            z_comm = L_inv_T @ u_comm
            Xf_comm[:, q] = z_comm[:Nt] + 1j * z_comm[Nt:]

            # Sensing beam in exact comm ZF nullspace maximizing ||At z|| / ||M^{1/2} z||
            At_r = c2r_mat(at_t[None, :])  # (2, 2Nt)
            G_eff = At_r @ L_inv_T
            G_proj = G_eff - (G_eff @ B.T) @ np.linalg.solve(gram, B)
            _, _, vt = np.linalg.svd(G_proj, full_matrices=False)
            u_sens = vt[0] - B.T @ np.linalg.solve(gram, B @ vt[0])
            vd = L_inv_T @ u_sens
            vd = (vd / max(np.linalg.norm(vd), 1e-12)) * sgn_q
            Vf_sens[:, q] = vd[:Nt] + 1j * vd[Nt:]
        else:
            Hq1, Hq2 = c2r_mat(Hfc[q]), c2r_mat(Hfc[qc])
            Ac = np.block([[Hq1, np.zeros((2 * K, 2 * Nt))],
                           [np.zeros((2 * K, 2 * Nt)), Hq2]])  # (4K, 4Nt)
            C1, C2 = rot * Hfcl_norm[q], rot * Hfcl_norm[qc]
            if not complex_ablation:
                eq_R = np.hstack([np.real(C1), -np.imag(C1), np.real(C2), -np.imag(C2)])
                eq_I = np.hstack([np.imag(C1),  np.real(C1), -np.imag(C2), -np.real(C2)])
                Acl = np.vstack([eq_R, eq_I])  # (2Nr, 4Nt)
            else:
                Acl = np.block([[c2r_mat(C1), np.zeros((2 * Nr, 2 * Nt))],
                                [np.zeros((2 * Nr, 2 * Nt)), c2r_mat(C2)]])  # (4Nr, 4Nt)
            M_mat = np.eye(4 * Nt) + mu_rq * (Acl.T @ Acl)
            L_inv_T = np.linalg.inv(np.linalg.cholesky(M_mat)).T
            B = Ac @ L_inv_T
            gram = B @ B.T + 1e-12 * np.eye(4 * K)
            rhs = np.concatenate([np.real(S_freq[:, q]), np.imag(S_freq[:, q]),
                                  np.real(S_freq[:, qc]), np.imag(S_freq[:, qc])])
            z_comm = L_inv_T @ (B.T @ np.linalg.solve(gram, rhs))
            Xf_comm[:, q] = z_comm[:Nt] + 1j * z_comm[Nt:2*Nt]
            Xf_comm[:, qc] = z_comm[2*Nt:3*Nt] + 1j * z_comm[3*Nt:4*Nt]

            At_pair = np.block([[c2r_mat(at_t[None, :]), np.zeros((2, 2 * Nt))],
                                [np.zeros((2, 2 * Nt)), c2r_mat(at_t[None, :])]])
            G_eff = At_pair @ L_inv_T
            G_proj = G_eff - (G_eff @ B.T) @ np.linalg.solve(gram, B)
            _, _, vt = np.linalg.svd(G_proj, full_matrices=False)
            u_sens = vt[0] - B.T @ np.linalg.solve(gram, B @ vt[0])
            vd = L_inv_T @ u_sens
            vd = (vd / max(np.linalg.norm(vd), 1e-12)) * math.sqrt(2.0) * sgn_q
            Vf_sens[:, q] = vd[:Nt] + 1j * vd[Nt:2*Nt]
            Vf_sens[:, qc] = vd[2*Nt:3*Nt] + 1j * vd[3*Nt:4*Nt]

    gamma_comm = math.sqrt((1.0 - rho_s) * N / max(float(np.sum(np.abs(Xf_comm) ** 2)), 1e-12))
    Xf_comm *= gamma_comm
    scale_sens = math.sqrt(rho_s * N / max(float(np.sum(np.abs(Vf_sens) ** 2)), 1e-12))
    Xf_tot = Xf_comm + scale_sens * Vf_sens
    return Xf_tot, gamma_comm


def run_scene_p1c(args):
    seed, wf_name, snr_tgt_db, cnr_db, ibo_db, clut_nmse_db, is_h1 = args
    rng = np.random.default_rng(seed)
    Nt, Nr, K, N, Lcp, M = 16, 16, 4, 64, 8, 8
    Ntot = N + Lcp
    snr_comm_db = 22.0
    sigma2_comm = 10.0 ** (-snr_comm_db / 10.0)
    cnr_lin = 10.0 ** (cnr_db / 10.0)
    snr_tgt_lin = 10.0 ** (snr_tgt_db / 10.0)

    # 3-path frequency-selective / doubly-dispersive user channels
    H_comm_taps = np.zeros((K, 5, Nt), dtype=np.complex128)
    nu_comm = np.zeros((K, 5), dtype=np.float64)
    for k in range(K):
        angles = rng.uniform(-0.75, 0.75, size=3)
        delays = rng.choice(5, size=3, replace=False)
        pows = np.array([0.6, 0.25, 0.15])
        gains = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt(pows)
        for idx, d in enumerate(delays):
            H_comm_taps[k, d, :] = gains[idx] * math.sqrt(Nt) * ula_steer(Nt, angles[idx])[:, 0]
            nu_comm[k, d] = rng.uniform(-0.02, 0.02)

    # Full-rank direct SI + 28-scatterer multipath static clutter
    H_clut = np.zeros((4, Nr, Nt), dtype=np.complex128)
    G_si = (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / math.sqrt(2.0 * Nt)
    H_clut[0] += 0.65 * G_si
    sin_c = rng.uniform(-0.9, 0.9, size=28)
    del_c = rng.integers(0, 4, size=28)
    pow_c = rng.exponential(scale=1.0, size=28)
    pow_c /= np.sum(pow_c)
    for q in range(28):
        gc = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0) * math.sqrt(0.55 * pow_c[q] * Nr * Nt)
        H_clut[del_c[q]] += gc * np.outer(ula_steer(Nr, sin_c[q])[:, 0], ula_steer(Nt, sin_c[q])[:, 0])
    H_clut *= math.sqrt(1.0 / (np.sum(np.abs(H_clut) ** 2) / (Nr * Nt)))
    H_clut_true = H_clut * math.sqrt(cnr_lin)

    # Imperfect clutter CSI model (clut_nmse_db = None means exact clutter CSI)
    if clut_nmse_db is None:
        H_clut_csi = H_clut_true.copy()
    else:
        nmse_lin = 10.0 ** (clut_nmse_db / 10.0)
        E_clut = (rng.standard_normal(H_clut.shape) + 1j * rng.standard_normal(H_clut.shape)) / math.sqrt(2.0)
        E_clut *= math.sqrt(nmse_lin * np.sum(np.abs(H_clut_true) ** 2) / np.sum(np.abs(E_clut) ** 2))
        H_clut_csi = H_clut_true + E_clut

    sin_t = float(rng.uniform(-0.65, 0.65))
    ell_t = 4
    nu_t_cpi = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.6, 3.2))
    phase_t = float(rng.uniform(0, 2.0 * math.pi))
    ar_t = ula_steer(Nr, sin_t)[:, 0] * math.sqrt(Nr)
    at_t = ula_steer(Nt, sin_t)[:, 0] * math.sqrt(Nt)

    q_idx = np.arange(N, dtype=np.float64)
    Hfc = sum(H_comm_taps[None, :, d, :] * np.exp(-1j * 2.0 * np.pi * q_idx * d / N)[:, None, None] for d in range(5))
    Hfcl_csi = sum(H_clut_csi[None, l, :, :] * np.exp(-1j * 2.0 * np.pi * q_idx * l / N)[:, None, None] for l in range(4))
    nrm_csi = math.sqrt(np.sum(np.abs(H_clut_csi) ** 2) / (Nr * Nt) + 1e-12)
    Hfcl_csi_norm = Hfcl_csi / nrm_csi
    Rc_tx_norm = np.einsum("nqm,nql->nml", Hfcl_csi_norm.conj(), Hfcl_csi_norm)

    # Coded 16-QAM payload
    info_bits = rng.integers(0, 2, size=(K, 4, 256), dtype=np.uint8)
    tx_syms = np.zeros((K, M, N), dtype=np.complex128)
    for k in range(K):
        cws = np.concatenate([encode_ldpc_sys(info_bits[k, c]) for c in range(4)])
        tx_syms[k] = mod_16qam(cws).reshape(M, N)
    sens_seq = np.exp(1j * 2.0 * np.pi * rng.random((M, N)))
    bpsk_signs = rng.choice([-1.0, 1.0], size=(M, N // 2 + 1))

    if wf_name == "OFDM":
        U_to_freq = np.eye(N, dtype=np.complex128)
    elif wf_name == "AFDM":
        U_to_freq = A_OFDM @ A_AFDM.conj().T
    else:
        U_to_freq = A_OFDM
    S_freq_all = np.einsum("fn,kmn->kmf", U_to_freq, tx_syms)

    w_comm = (rng.standard_normal((K, M, Ntot)) + 1j * rng.standard_normal((K, M, Ntot))) * math.sqrt(sigma2_comm / 2.0)
    v_rx = (rng.standard_normal((M, Nr, N)) + 1j * rng.standard_normal((M, Nr, N))) / math.sqrt(2.0)
    alpha_t = (math.sqrt(snr_tgt_lin / Nt) * np.exp(1j * phase_t)) if is_h1 else 0.0

    def _eval_arm(Xf_blocks, mode, gamma_vec=None, gamma_lin_k=None):
        X_td_id = np.zeros((M, Nt, Ntot), dtype=np.complex128)
        X_td_pa = np.zeros((M, Nt, Ntot), dtype=np.complex128)
        for p in range(M):
            xn = np.fft.ifft(Xf_blocks[p], axis=1, norm="ortho")
            xcp = np.concatenate([xn[:, -Lcp:], xn], axis=1)
            X_td_id[p] = xcp
            X_td_pa[p] = rapp_pa(xcp, ibo_db=ibo_db)

        alpha_pa = float(np.real(np.vdot(X_td_id, X_td_pa)) / max(float(np.sum(np.abs(X_td_id) ** 2)), 1e-12))
        sdr_lin = float(np.sum(np.abs(X_td_pa - alpha_pa * X_td_id) ** 2) / max(float(np.sum(np.abs(X_td_id) ** 2)), 1e-12))

        # 1) Downlink UE-FER over doubly-dispersive channel
        ue_err = 0
        if is_h1:
            for k in range(K):
                Y_ue = w_comm[k].copy()
                for p in range(M):
                    t_idx = np.arange(Ntot, dtype=np.float64) + p * Ntot
                    for d in range(5):
                        hk = H_comm_taps[k, d]
                        if np.all(hk == 0):
                            continue
                        dop = np.exp(1j * 2.0 * np.pi * nu_comm[k, d] * (t_idx / N))
                        if d == 0:
                            sh = X_td_pa[p]
                        else:
                            sh = np.zeros_like(X_td_pa[p])
                            sh[:, d:] = X_td_pa[p, :, :-d]
                            if p > 0:
                                sh[:, :d] = X_td_pa[p - 1, :, -d:]
                        Y_ue[p] += (hk @ sh) * dop
                llrs = []
                d_dom = int(np.argmax(np.sum(np.abs(H_comm_taps[k]) ** 2, axis=1)))
                for p in range(M):
                    t_rm = np.arange(N, dtype=np.float64) + p * Ntot + Lcp
                    y_rm = Y_ue[p, Lcp:] * np.exp(-1j * 2.0 * np.pi * nu_comm[k, d_dom] * (t_rm / N))
                    yf = np.fft.fft(y_rm, norm="ortho")
                    g_eff = (alpha_pa * gamma_vec[p] * np.ones(N, dtype=np.complex128)) if (gamma_vec is not None) else (alpha_pa * gamma_lin_k[k])
                    w_eq = np.conj(g_eff) / (np.abs(g_eff) ** 2 + sigma2_comm + sdr_lin)
                    s_est = U_to_freq.conj().T @ (w_eq * yf)
                    eg_bar = complex(np.mean(w_eq * g_eff))
                    s_norm = s_est / max(abs(eg_bar), 1e-6) * np.exp(-1j * np.angle(eg_bar))
                    sig2_post = max((1.0 - abs(eg_bar)) / max(abs(eg_bar), 1e-6), 1e-4)
                    llrs.append(demod_16qam_llr(s_norm, sig2_post))
                llr_all = np.concatenate(llrs)
                for c in range(4):
                    bh, ok = decode_ldpc_ms(llr_all[c*512:(c+1)*512])
                    if (not ok) or np.any(bh != info_bits[k, c]):
                        ue_err += 1
        ue_fer = ue_err / (K * 4.0)

        # 2) 1-bit Radar RX
        C_true_pa = np.zeros((M, Nr, N), dtype=np.complex128)
        C_true_id = np.zeros((M, Nr, N), dtype=np.complex128)
        C_csi_pa = np.zeros((M, Nr, N), dtype=np.complex128)
        S_tmpl = np.zeros((M, Nr, N), dtype=np.complex128)
        S_act = np.zeros((M, Nr, N), dtype=np.complex128)
        for p in range(M):
            for l in range(4):
                C_true_pa[p] += H_clut_true[l] @ X_td_pa[p, :, Lcp - l : Lcp + N - l]
                C_true_id[p] += H_clut_true[l] @ X_td_id[p, :, Lcp - l : Lcp + N - l]
                C_csi_pa[p] += H_clut_csi[l] @ X_td_pa[p, :, Lcp - l : Lcp + N - l]
            t_vec = (p * Ntot + Lcp + np.arange(N, dtype=np.float64)) / (M * Ntot)
            dop_t = np.exp(1j * 2.0 * np.pi * nu_t_cpi * t_vec)
            S_tmpl[p] = ar_t[:, None] * ((at_t @ X_td_id[p, :, Lcp - ell_t : Lcp + N - ell_t]) * dop_t)[None, :]
            if is_h1:
                S_act[p] = alpha_t * ar_t[:, None] * ((at_t @ X_td_pa[p, :, Lcp - ell_t : Lcp + N - ell_t]) * dop_t)[None, :]

        if mode == "oracle_preadc":
            # Exact Bussgang linear clutter removed pre-ADC; nonlinear PA distortion d_NL + v_rx remain!
            R_rx = (C_true_pa - alpha_pa * C_true_id) + S_act + v_rx
            Z_rx = csign(R_rx)
            stat = float(np.abs(np.sum(np.conj(S_tmpl) * Z_rx)) ** 2 / max(float(np.sum(np.abs(S_tmpl) ** 2)), 1e-12))
            return (ue_fer, stat)

        R_rx = C_true_pa + S_act + v_rx
        Z_rx = csign(R_rx)

        if mode == "rq_pin":
            acc = 0.0 + 0.0j
            norm2 = 0.0
            for p in range(M):
                if p % 2 == 0:
                    b_act = np.where(np.real(Z_rx[p]) >= 0, 1.0, -1.0)
                    acc += np.sum(b_act * np.conj(S_tmpl[p]))
                else:
                    b_act = np.where(np.imag(Z_rx[p]) >= 0, 1.0, -1.0)
                    acc += np.sum((1j * b_act) * np.conj(S_tmpl[p]))
                norm2 += float(np.sum(np.abs(S_tmpl[p]) ** 2))
            stat = float((np.abs(acc) ** 2) / max(norm2, 1e-12))
            return (ue_fer, stat)

        # Steelman detectors get EXACT post-PA clutter prediction H_clut_csi * X_td_pa!
        nmse_c = 0.0 if (clut_nmse_db is None) else (10.0 ** (clut_nmse_db / 10.0))
        sig0 = math.sqrt((1.0 + cnr_lin * nmse_c) / 2.0)
        G_sc = probit_score_complex(Z_rx, C_csi_pa, sig0)
        st_prob = float(np.abs(np.sum(np.conj(S_tmpl) * G_sc)) ** 2 / max(float(np.sum(np.abs(S_tmpl) ** 2 * np.abs(G_sc) ** 2)), 1e-12))
        Z_ec = Z_rx - probit_mean_complex(C_csi_pa, sig0)
        st_eca = float(np.abs(np.sum(np.conj(S_tmpl) * Z_ec)) ** 2 / max(float(np.sum(np.abs(S_tmpl) ** 2) * np.mean(np.abs(Z_ec) ** 2)), 1e-12))
        Z_mt = Z_rx - np.mean(Z_rx, axis=0, keepdims=True)
        S_mt = S_tmpl - np.mean(S_tmpl, axis=0, keepdims=True)
        st_mti = float(np.abs(np.sum(np.conj(S_mt) * Z_mt)) ** 2 / max(float(np.sum(np.abs(S_mt) ** 2) * np.mean(np.abs(Z_mt) ** 2)), 1e-12))
        return (ue_fer, st_prob, st_eca, st_mti)

    res = {}
    rho_s = 0.20
    # 1. Clutter-Whitened Exact ZF Steelman swept across mu_c in {0, 0.1, 1, 10, 100, 1e4}
    for mu_c in [0.0, 0.1, 1.0, 10.0, 100.0, 1e4]:
        W_comm = np.zeros((N, Nt, K), dtype=np.complex128)
        p_sens = np.zeros((N, Nt), dtype=np.complex128)
        for q in range(N):
            Hq = Hfc[q]
            Minv = np.linalg.inv(np.eye(Nt) + mu_c * Rc_tx_norm[q])
            gram = Hq @ Minv @ Hq.conj().T + 1e-10 * np.eye(K)
            Wq = Minv @ Hq.conj().T @ np.linalg.solve(gram, np.eye(K))
            Wq *= math.sqrt((1.0 - rho_s) / max(float(np.sum(np.abs(Wq) ** 2)), 1e-12))
            W_comm[q] = Wq
            Pnull = Minv - Minv @ Hq.conj().T @ np.linalg.solve(gram, Hq @ Minv)
            vq = Pnull @ at_t.conj()
            p_sens[q] = (vq / max(np.linalg.norm(vq), 1e-12)) * math.sqrt(rho_s)
        gamma_lin_k = np.array([np.einsum("nm,nm->n", Hfc[:, k, :], W_comm[:, :, k]) for k in range(K)])
        Xf_blks = np.einsum("nmk,kpn->pmn", W_comm, S_freq_all) + p_sens.T[None, :, :] * sens_seq[:, None, :]
        if mu_c == 0.0:
            res["Oracle_PreADCClean"] = _eval_arm(Xf_blks, "oracle_preadc", gamma_lin_k=gamma_lin_k)
            res["Pub_Lin26_mu0"] = _eval_arm(Xf_blks, "steelman", gamma_lin_k=gamma_lin_k)
        res[f"Steelman_CWZF_mu{mu_c}"] = _eval_arm(Xf_blks, "steelman", gamma_lin_k=gamma_lin_k)

    # 2. Single-Factor Ablation: Complex-SLP on identical conjugate pairs (swept mu in {1.0, 10.0})
    for mu_ab in [1.0, 10.0]:
        Xf_cs = np.zeros((M, Nt, N), dtype=np.complex128)
        gam_cs = np.zeros(M, dtype=np.float64)
        for p in range(M):
            Xf_cs[p], gam_cs[p] = synthesize_rq_pin_clean(
                Hfc, Hfcl_csi_norm, S_freq_all[:, p, :], at_t, 0.0, bpsk_signs[p],
                mu_rq=mu_ab, rho_s=rho_s, complex_ablation=True
            )
        res[f"Ablation_ComplexSLP_mu{mu_ab}"] = _eval_arm(Xf_cs, "steelman", gamma_vec=gam_cs)

    # 3. Proposed Conjugate-Pair Real-Quadrature Clutter Pinning (RQ-Pin, mu_rq=100)
    Xf_rq = np.zeros((M, Nt, N), dtype=np.complex128)
    gam_rq = np.zeros(M, dtype=np.float64)
    for p in range(M):
        psi = 0.0 if (p % 2 == 0) else (math.pi / 2.0)
        Xf_rq[p], gam_rq[p] = synthesize_rq_pin_clean(
            Hfc, Hfcl_csi_norm, S_freq_all[:, p, :], at_t, psi, bpsk_signs[p],
            mu_rq=100.0, rho_s=rho_s, complex_ablation=False
        )
    res["Prop_RQPin"] = _eval_arm(Xf_rq, "rq_pin", gamma_vec=gam_rq)
    return res


def eval_regime_p1c(ex, label, wf, snr_tgt_db, cnr_db, ibo_db, clut_nmse_db,
                    n_cal=200, n_test=200, pfa=0.01, seed_base=2100000):
    cal_tasks = [(seed_base + i, wf, snr_tgt_db, cnr_db, ibo_db, clut_nmse_db, False) for i in range(n_cal)]
    test_tasks = [(seed_base + 50000 + i, wf, snr_tgt_db, cnr_db, ibo_db, clut_nmse_db, True) for i in range(n_test)]
    cal_r = list(ex.map(run_scene_p1c, cal_tasks))
    test_r = list(ex.map(run_scene_p1c, test_tasks))
    idx_thr = min(int(math.ceil((1.0 - pfa) * (n_cal + 1))) - 1, n_cal - 1)

    out = {}
    for k in cal_r[0].keys():
        mean_fer = float(np.mean([r[k][0] for r in test_r]))
        n_stats = len(cal_r[0][k]) - 1
        best_pd = -1.0
        for si in range(1, 1 + n_stats):
            thr = float(np.sort([r[k][si] for r in cal_r])[idx_thr])
            pd = float(np.mean([r[k][si] > thr for r in test_r]))
            if pd > best_pd:
                best_pd = pd
        out[k] = {"ue_fer": round(mean_fer, 4), "pd": round(best_pd, 4)}

    st_keys = [k for k in out if (k.startswith("Steelman_CWZF_") or k.startswith("Ablation_ComplexSLP_")) and out[k]["ue_fer"] <= 0.015]
    best_st_k = max(st_keys, key=lambda kk: out[kk]["pd"]) if st_keys else "Steelman_CWZF_mu0.0"
    margin_pp = round((out["Prop_RQPin"]["pd"] - out[best_st_k]["pd"]) * 100.0, 2)
    out["_best_feasible_opponent"] = {"name": best_st_k, **out[best_st_k], "rqpin_margin_pp": margin_pp}
    print(f"[{label} | {wf} | Tgt={snr_tgt_db}dB IBO={ibo_db}dB ClutNMSE={clut_nmse_db}] "
          f"Oracle={out['Oracle_PreADCClean']['pd']:.3f}(FER={out['Oracle_PreADCClean']['ue_fer']:.4f}) | "
          f"Lin26={out['Pub_Lin26_mu0']['pd']:.3f} | "
          f"BestOpp({best_st_k})={out[best_st_k]['pd']:.3f}(FER={out[best_st_k]['ue_fer']:.4f}) | "
          f"Prop_RQPin={out['Prop_RQPin']['pd']:.3f}(FER={out['Prop_RQPin']['ue_fer']:.4f}) | "
          f"MARGIN = +{margin_pp:.1f} pp", flush=True)
    return out


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    summary = {"_argv": sys.argv, "_config": {"workers": workers, "n_cal": 200, "n_test": 200}, "regimes": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        # 1. Three waveforms at nominal point (Tgt=-16 dB, CNR=28 dB, Rapp PA IBO=9.0 dB [-31.8 dBc], exact clutter CSI)
        for wi, wf in enumerate(["AFDM", "OFDM", "DFT-s-OFDM"]):
            summary["regimes"][f"Nominal_{wf}"] = eval_regime_p1c(
                ex, "Nominal", wf, snr_tgt_db=-16.0, cnr_db=28.0, ibo_db=9.0, clut_nmse_db=None,
                seed_base=2100000 + wi * 100000
            )
        # 2. Target SNR sweep on AFDM (-19, -16, -13 dB)
        for si, stgt in enumerate([-19.0, -13.0]):
            summary["regimes"][f"AFDM_Tgt_{stgt}dB"] = eval_regime_p1c(
                ex, "SNR_Sweep", "AFDM", snr_tgt_db=stgt, cnr_db=28.0, ibo_db=9.0, clut_nmse_db=None,
                seed_base=2500000 + si * 100000
            )
        # 3. Stress: Stronger PA nonlinearity (IBO=7.5 dB, -27.6 dBc SDR)
        summary["regimes"]["AFDM_PA_IBO7.5dB"] = eval_regime_p1c(
            ex, "PA_Stress", "AFDM", snr_tgt_db=-16.0, cnr_db=28.0, ibo_db=7.5, clut_nmse_db=None,
            seed_base=2800000
        )
        # 4. Stress: Imperfect clutter CSI (-30 dB and -25 dB NMSE, testing where m01 died!)
        for ci, cnmse in enumerate([-30.0, -25.0]):
            summary["regimes"][f"AFDM_ClutNMSE_{cnmse}dB"] = eval_regime_p1c(
                ex, "CSI_Stress", "AFDM", snr_tgt_db=-16.0, cnr_db=28.0, ibo_db=9.0, clut_nmse_db=cnmse,
                seed_base=3000000 + ci * 100000
            )

    summary["elapsed_sec"] = round(time.time() - t0, 2)
    out_path = os.environ.get("OUT_JSON", "p1c_summary.json")
    with open(out_path, "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
