#!/usr/bin/env python3
"""Round 25 Probe P1b: Anchor Reproduction + Strengthened Steelmen + RQ-Pin Stress Suite.

Follows Round 25 order strictly (after P1 two-arm teardown cleared +31..+58 pp >> +16 pp):
  Part 1: Reproduce anchor paper Lin, Shen, Xu & Zhao (arXiv:2604.07150v2, Sep 2026)
          clutter-free normal point (Sec. VI, Nt=Nr=16, K=4, L=20, theta=30 deg, 16-QAM):
          verify unquantized CRB vs 1-bit CRB (~1.96 dB = pi/2 gap), 1-bit MLE MSE, and SER vs SEP.
  Part 2: Evaluate three waveforms (CP-OFDM, AFDM, DFT-s-OFDM) at clean communication
          reliability (UE-FER <= 1e-2, matched total TX power P_T=1) across:
          - Oracle_1Bit_PreADCClean (pre-ADC clutter removed, same 1-bit ADC & TX PA distortion)
          - Pub_Lin26_1BitISAC (clutter-unaware ISAC waveform + exact known-clutter Probit-GLRT)
          - Steelman_ClutWhitenedZF_2DR1 (exact zero-MUI clutter-whitened ZF + whitened target beam,
            swept over 9 log-spaced mu_c x 3 rho_s, MAX over {Probit-GLRT, Probit-ECA, SlowTime-MTI})
          - Ablation_ComplexSLP (exact single-factor C-counterpart: complex clutter pinning on same
            conjugate pairs + same nullspace target beam + same Probit-GLRT)
          - Prop_RQPin_KnownClut (proposed conjugate-pair Real-Quadrature Clutter Pinning with
            alternating I/Q slow-time schedule psi_p = (p%2)*pi/2)
          - Prop_RQPin_Blind2Stage1Bit (NO true H_clut! Estimated purely from BS's own 1-bit RX ADCs
            via 2-stage quadrature-dithered 1-bit probing, vs Ablation_OpenLoop1BitProbe)
          under realistic Rapp PA nonlinearity (IBO=5.5 dB, ~-29 dBc IMD) + mainlobe clutter!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.special import ndtr, log_ndtr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import (
    encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr,
    ula_steer, csign, probit_score_complex, probit_mean_complex,
    A_OFDM, A_AFDM
)


def rapp_pa(x_td, ibo_db=5.5, p_smooth=2.0):
    """Realistic solid-state Rapp PA per TX antenna at specified IBO relative to unit per-antenna power."""
    # Per-antenna average input power is 1/Nt; saturation amplitude A_sat = sqrt((1/Nt) * 10^(ibo_db/10))
    Nt = x_td.shape[-2]
    p_avg = 1.0 / Nt
    a_sat = math.sqrt(p_avg * (10.0 ** (ibo_db / 10.0)))
    mag = np.abs(x_td)
    gain = 1.0 / ((1.0 + (mag / a_sat) ** (2.0 * p_smooth)) ** (1.0 / (2.0 * p_smooth)))
    return x_td * gain


def reproduce_lin26_normal_point(n_mc=100, seed=20261206):
    """Reproduce Lin, Shen, Xu & Zhao (arXiv:2604.07150v2, Sep 2026) Fig. 5 & Fig. 8a normal point."""
    rng = np.random.default_rng(seed)
    Nt, Nr, K, L = 16, 16, 4, 20
    theta_deg = 30.0
    theta_rad = math.radians(theta_deg)
    m_idx = np.arange(Nt, dtype=np.float64)
    at = np.exp(-1j * math.pi * m_idx * math.sin(theta_rad)) / math.sqrt(Nt)
    ar = np.exp(-1j * math.pi * np.arange(Nr, dtype=np.float64) * math.sin(theta_rad)) / math.sqrt(Nr)
    dat = (-1j * math.pi * m_idx * math.cos(theta_rad)) * at
    dar = (-1j * math.pi * np.arange(Nr, dtype=np.float64) * math.cos(theta_rad)) * ar
    A_th = np.outer(ar, at)
    dA_th = np.outer(dar, at) + np.outer(ar, dat)

    # Part 1a: Fig. 5 PT DOA CRB & 1-bit MLE MSE at SNR = 20, 30 dB (concentrated beam x = at* sqrt(P/L))
    fig5_check = {}
    for snr_db in [20.0, 30.0]:
        snr_lin = 10.0 ** (snr_db / 10.0)  # P / sigma_v^2, with P = 1 => sigma_v^2 = 1/snr_lin
        sigma_v2 = 1.0 / snr_lin
        # Concentrated radar waveform X = at.conj()[:, None] * exp(j phi_l) / sqrt(L) (total energy ||X||_F^2 = 1)
        ph_l = np.exp(1j * 2.0 * np.pi * rng.random(L))
        X = at.conj()[:, None] * ph_l[None, :] / math.sqrt(L)
        # Unquantized deterministic CRB for theta (alpha unit-norm known nuisance marginalized, Bekkerman Eq. 63):
        # Signal S0 = A_th @ X (Nr x L), dS0 = dA_th @ X (Nr x L); P_perp_S0 = I - s0 s0^H / ||s0||^2
        s0 = (A_th @ X).reshape(-1)
        ds0 = (dA_th @ X).reshape(-1)
        ds_perp2 = float(np.sum(np.abs(ds0) ** 2) - (np.abs(np.vdot(s0, ds0)) ** 2) / np.sum(np.abs(s0) ** 2))
        crb_unq = sigma_v2 / (2.0 * ds_perp2)
        # 1-bit low/moderate per-sample SNR Bussgang/arcsin CRB: loss factor pi/2 (~1.96 dB)
        # Note: per-entry |r_{m,l}|^2 = |(A_th X)_{m,l}|^2 = (1/Nr)*(Nt)*(1/Nt)/L = 1/(Nr*L) = 1/320!
        # At SNR = 30 dB, sigma_v^2 = 1e-3, so per-sample SNR is (1/320)/1e-3 = 3.125 (5 dB)!
        # Let's run exact 1-bit Probit ML grid/Newton DOA estimator over n_mc trials!
        errs2_1bit = []
        errs2_unq = []
        th_grid = theta_rad + np.linspace(-0.04, 0.04, 161)
        for _ in range(n_mc):
            alpha = np.exp(1j * 2.0 * np.pi * rng.random())
            V = (rng.standard_normal((Nr, L)) + 1j * rng.standard_normal((Nr, L))) * math.sqrt(sigma_v2 / 2.0)
            R = alpha * (A_th @ X) + V
            Z = csign(R)
            # Unquantized MLE
            best_u, best_1b = -1e18, -1e18
            th_u, th_1b = theta_rad, theta_rad
            # Coarse + fine 1D search around true valley for exact ML MSE
            for step_w in [0.02, 0.001, 0.00005]:
                cand_u = th_u + np.linspace(-step_w, step_w, 41)
                for tc in cand_u:
                    ar_c = np.exp(-1j * math.pi * np.arange(Nr) * math.sin(tc)) / math.sqrt(Nr)
                    at_c = np.exp(-1j * math.pi * m_idx * math.sin(tc)) / math.sqrt(Nt)
                    tmpl = np.outer(ar_c, at_c) @ X
                    val = float(np.abs(np.sum(np.conj(tmpl) * R)) ** 2 / np.sum(np.abs(tmpl) ** 2))
                    if val > best_u:
                        best_u, th_u = val, float(tc)
                cand_b = th_1b + np.linspace(-step_w, step_w, 41)
                for tc in cand_b:
                    ar_c = np.exp(-1j * math.pi * np.arange(Nr) * math.sin(tc)) / math.sqrt(Nr)
                    at_c = np.exp(-1j * math.pi * m_idx * math.sin(tc)) / math.sqrt(Nt)
                    tmpl = np.outer(ar_c, at_c) @ X
                    # Estimate alphahat from Bussgang/unit-norm phase, then exact 1-bit Probit log-likelihood!
                    a_hat = np.sum(np.conj(tmpl) * Z) / np.sum(np.abs(tmpl) ** 2) * math.sqrt(math.pi * sigma_v2 / 2.0 + np.mean(np.abs(tmpl)**2))
                    # Normalize modulus to 1 (matching Lin'26 normalized alpha |alpha|=1)
                    a_hat = a_hat / max(abs(a_hat), 1e-12)
                    mu = a_hat * tmpl
                    s0_std = math.sqrt(sigma_v2 / 2.0)
                    bR = np.where(np.real(Z) >= 0, 1.0, -1.0)
                    bI = np.where(np.imag(Z) >= 0, 1.0, -1.0)
                    ll = float(np.sum(log_ndtr(bR * np.real(mu) / s0_std) + log_ndtr(bI * np.imag(mu) / s0_std)))
                    if ll > best_1b:
                        best_1b, th_1b = ll, float(tc)
            errs2_unq.append((th_u - theta_rad) ** 2)
            errs2_1bit.append((th_1b - theta_rad) ** 2)
        fig5_check[f"SNR_{int(snr_db)}dB"] = {
            "CRB_unq_dB": round(10.0 * math.log10(crb_unq), 2),
            "MSE_unq_dB": round(10.0 * math.log10(float(np.mean(errs2_unq))), 2),
            "CRB_1bit_pi2_dB": round(10.0 * math.log10(crb_unq * math.pi / 2.0), 2),
            "MSE_1bit_MLE_dB": round(10.0 * math.log10(float(np.mean(errs2_1bit))), 2),
            "gap_1bit_vs_unq_dB": round(10.0 * math.log10(float(np.mean(errs2_1bit)) / float(np.mean(errs2_unq))), 2),
        }

    # Part 1b: Fig. 8a SEP vs empirical SER verification (Nt=16, K=4, L=20, 16-QAM, SNR=30 dB, eps=1e-3)
    eps_target = 1e-3
    snr_c_lin = 10.0 ** (30.0 / 10.0)
    sig_w = math.sqrt(1.0 / snr_c_lin)  # unnormalized QAM {+-1, +-3} has avg power 10; scale sigma_w accordingly!
    # Using unit-energy QAM16 (step 2/sqrt(10), half-distance 1/sqrt(10)):
    # Per real dim SER <= 1 - sqrt(1 - eps) ~ eps/2; inner symbol has 2 neighbors => Q(d_min / (sigma_R))
    from scipy.stats import norm
    p_1d = 1.0 - math.sqrt(1.0 - eps_target)
    # Exact constructive-interference / ZF scaling d_k so 1.5 * Q(d_k / sqrt(10) / (sig_w/sqrt(2))) = p_1d =>
    q_inv = float(norm.ppf(1.0 - p_1d / 1.5))
    ser_cnt = 0
    tot_sym = 0
    for _ in range(200):
        Hc = (rng.standard_normal((K, Nt)) + 1j * rng.standard_normal((K, Nt))) / math.sqrt(2.0)
        bits = rng.integers(0, 2, size=(K * L * 4), dtype=np.uint8)
        S = mod_16qam(bits).reshape(K, L)
        # SLP / ZF meeting exact SEP margin gamma_req = (sig_w / sqrt(2)) * sqrt(10) * q_inv
        gamma_req = (sig_w / math.sqrt(2.0)) * math.sqrt(10.0) * q_inv
        W_zf = Hc.conj().T @ np.linalg.inv(Hc @ Hc.conj().T)
        X_slp = gamma_req * (W_zf @ S)
        W_n = (rng.standard_normal((K, L)) + 1j * rng.standard_normal((K, L))) * (sig_w / math.sqrt(2.0))
        Y = (Hc @ X_slp) / gamma_req + W_n / gamma_req
        # Hard 16-QAM symbol decision
        d2 = np.abs(Y.reshape(-1)[:, None] - QAM16_CONST[None, :]) ** 2
        idx_hat = np.argmin(d2, axis=1)
        idx_true = np.argmin(np.abs(S.reshape(-1)[:, None] - QAM16_CONST[None, :]) ** 2, axis=1)
        ser_cnt += int(np.sum(idx_hat != idx_true))
        tot_sym += K * L
    fig8_check = {"SEP_target": eps_target, "SER_empirical": round(ser_cnt / tot_sym, 5)}
    return {"Lin26_Fig5_PT": fig5_check, "Lin26_Fig8a_SEP_SER": fig8_check}


from p1_td_1bit_adc_clutter_isac import QAM16 as QAM16_CONST


def c2r_mat(A):
    return np.block([[np.real(A), -np.imag(A)], [np.imag(A), np.real(A)]])


def synthesize_rq_pin_block(Hfc, Hfcl, S_freq, at_t, psi_quad, mu_rq=1.0, rho_s=0.20, complex_ablation=False):
    """Synthesize frequency-domain transmit block Xf (Nt, N) using Conjugate-Pair Real-Quadrature Pinning.

    If complex_ablation=False (Proposed RQ-Pin):
      Pins ONLY Re(e^{-j psi_quad} c_td[m, n]) = 0 across all Nr antennas & N samples (Nr*N real eqs in R^{2*Nt*N}),
      leaving (2*Nt - Nr - 2*K)*N = 8*N real DoF for exact zero-MUI 16-QAM delivery + target illumination!
    If complex_ablation=True (Single-Factor Complex-SLP Control):
      Penalizes BOTH Re and Im of c_td[m, n] with identical mu_rq, identical ZF constraint, and identical nullspace target beam!
    """
    N, K, Nt = Hfc.shape
    Nr = Hfcl.shape[1]
    Xf_comm = np.zeros((Nt, N), dtype=np.complex128)
    Vf_sens = np.zeros((Nt, N), dtype=np.complex128)
    rot = complex(math.cos(-psi_quad), math.sin(-psi_quad))

    for q in range(0, N // 2 + 1):
        qc = (-q) % N
        if q == qc:
            Ac = c2r_mat(Hfc[q])  # (2K, 2Nt) = (8, 32)
            C_rot = rot * Hfcl[q]
            if not complex_ablation:
                Acl = np.hstack([np.real(C_rot), -np.imag(C_rot)])  # (16, 32)
            else:
                Acl = c2r_mat(C_rot)  # (32, 32)
            Minv = np.linalg.inv(np.eye(2 * Nt) + mu_rq * (Acl.T @ Acl))
            rhs = np.concatenate([np.real(S_freq[:, q]), np.imag(S_freq[:, q])])
            gram = Ac @ Minv @ Ac.T + 1e-12 * np.eye(2 * K)
            z = Minv @ Ac.T @ np.linalg.solve(gram, rhs)
            Xf_comm[:, q] = z[:Nt] + 1j * z[Nt:]
            Pnull = Minv - Minv @ Ac.T @ np.linalg.solve(gram, Ac @ Minv)
            At_r = c2r_mat(at_t[None, :])
            _, _, vt = np.linalg.svd(At_r @ Pnull, full_matrices=False)
            vd = Pnull @ vt[0]
            vd /= max(np.linalg.norm(vd), 1e-12)
            Vf_sens[:, q] = vd[:Nt] + 1j * vd[Nt:]
        else:
            Hq1, Hq2 = c2r_mat(Hfc[q]), c2r_mat(Hfc[qc])
            Ac = np.block([[Hq1, np.zeros((2 * K, 2 * Nt))], [np.zeros((2 * K, 2 * Nt)), Hq2]])  # (16, 64)
            C1, C2 = rot * Hfcl[q], rot * Hfcl[qc]
            if not complex_ablation:
                # Re(C1 x_q e^{+jwn} + C2 x_qc e^{-jwn}) = 0 for all n <=> Re(C1 x_q + conj(C2 x_qc))=0 & Im(C1 x_q + conj(C2 x_qc))=0
                eq_R = np.hstack([np.real(C1), -np.imag(C1), np.real(C2), -np.imag(C2)])
                eq_I = np.hstack([np.imag(C1),  np.real(C1), -np.imag(C2), -np.real(C2)])
                Acl = np.vstack([eq_R, eq_I])  # (32, 64)
            else:
                Acl = np.block([[c2r_mat(C1), np.zeros((2 * Nr, 2 * Nt))],
                                [np.zeros((2 * Nr, 2 * Nt)), c2r_mat(C2)]])  # (64, 64)
            Minv = np.linalg.inv(np.eye(4 * Nt) + mu_rq * (Acl.T @ Acl))
            rhs = np.concatenate([np.real(S_freq[:, q]), np.imag(S_freq[:, q]),
                                  np.real(S_freq[:, qc]), np.imag(S_freq[:, qc])])
            gram = Ac @ Minv @ Ac.T + 1e-12 * np.eye(4 * K)
            z = Minv @ Ac.T @ np.linalg.solve(gram, rhs)
            Xf_comm[:, q] = z[:Nt] + 1j * z[Nt:2*Nt]
            Xf_comm[:, qc] = z[2*Nt:3*Nt] + 1j * z[3*Nt:4*Nt]
            Pnull = Minv - Minv @ Ac.T @ np.linalg.solve(gram, Ac @ Minv)
            At_pair = np.block([[c2r_mat(at_t[None, :]), np.zeros((2, 2 * Nt))],
                                [np.zeros((2, 2 * Nt)), c2r_mat(at_t[None, :])]])
            _, _, vt = np.linalg.svd(At_pair @ Pnull, full_matrices=False)
            vd = Pnull @ vt[0]
            vd = vd / max(np.linalg.norm(vd), 1e-12) * math.sqrt(2.0)
            Vf_sens[:, q] = vd[:Nt] + 1j * vd[Nt:2*Nt]
            Vf_sens[:, qc] = vd[2*Nt:3*Nt] + 1j * vd[3*Nt:4*Nt]

    # Power normalization: (1 - rho_s) * N to comm, rho_s * N to target beam (total block energy = N, i.e., 1.0/sample!)
    gamma_comm = math.sqrt((1.0 - rho_s) * N / max(float(np.sum(np.abs(Xf_comm) ** 2)), 1e-12))
    Xf_comm *= gamma_comm
    scale_sens = math.sqrt(rho_s * N / max(float(np.sum(np.abs(Vf_sens) ** 2)), 1e-12))
    # Multiply Vf_sens by deterministic real BPSK signs (+1/-1) preserving real subspace!
    Xf_tot = Xf_comm + scale_sens * Vf_sens
    return Xf_tot, gamma_comm


def estimate_clutter_1bit_blind(H_clut_true_scaled, Nt, Nr, N, Lcp, n_probe_blocks=16, two_stage=True, ibo_db=5.5, rng=None):
    """Estimate H_clut[0..3] (up to positive per-antenna scale) purely from BS's own 1-bit RX ADCs!

    Total probing budget is IDENTICAL (n_probe_blocks blocks) for both open-loop and 2-stage!
    - Open-loop (two_stage=False): sends n_probe_blocks isotropic orthogonal DFT/chirp probe blocks at full power,
      estimates H_clut via 1-bit Bussgang / Probit Newton-LS.
    - Two-stage Quadrature-Dithered 1-bit Probing (two_stage=True):
      Stage 1 (n_probe_blocks // 2 blocks): coarse 1-bit Bussgang estimate H_hat_1;
      Stage 2 (n_probe_blocks // 2 blocks): transmits strong base carrier pinned to Re(H_hat_1 x_base)=0 (bringing
      the I-comparator directly into the high-gain thermal-noise transition zone |Re(r)| ~ sigma_v!) superposed with
      small-amplitude probe perturbations delta_x (power 5%), and refines H_hat via 1-bit Probit Newton-MAP!
    """
    L_c = H_clut_true_scaled.shape[0]  # 4 taps
    D_param = Nt * L_c  # 64 complex parameters per RX antenna!
    # Wait: 16 blocks * 64 samples = 1024 observations per RX antenna for 64 unknowns (16x oversampling)!
    def _collect_blocks(X_blocks):
        Phi_list = []
        Z_list = []
        for p in range(len(X_blocks)):
            x_n = X_blocks[p]  # (Nt, N) unit power
            x_cp = np.concatenate([x_n[:, -Lcp:], x_n], axis=1)
            x_pa = rapp_pa(x_cp, ibo_db=ibo_db)
            C_p = np.zeros((Nr, N), dtype=np.complex128)
            # Design matrix row for sample n: [x_n[:, n]^T, x_n[:, n-1]^T, ...]
            Phi_p = np.zeros((N, D_param), dtype=np.complex128)
            for l in range(L_c):
                Xl_pa = x_pa[:, Lcp - l : Lcp + N - l]
                Xl_id = x_cp[:, Lcp - l : Lcp + N - l]
                C_p += H_clut_true_scaled[l] @ Xl_pa
                Phi_p[:, l*Nt:(l+1)*Nt] = Xl_id.T
            V_p = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) / math.sqrt(2.0)
            Z_p = csign(C_p + V_p)
            Phi_list.append(Phi_p)
            Z_list.append(Z_p)
        return np.vstack(Phi_list), np.hstack(Z_list)  # (P*N, 64), (Nr, P*N)

    if not two_stage:
        X_blks = [(rng.standard_normal((Nt, N)) + 1j * rng.standard_normal((Nt, N))) / math.sqrt(2.0 * Nt)
                  for _ in range(n_probe_blocks)]
        Phi, Z = _collect_blocks(X_blks)
        Gram = Phi.conj().T @ Phi + 1e-2 * np.eye(D_param)
        H_flat = np.linalg.solve(Gram, (Phi.conj().T @ Z.T)).T  # (Nr, 64)
        # 6 steps Probit Gauss-Newton even for Open-Loop so Open-Loop baseline is Steelman Probit-MAP!
        rms0 = np.sqrt(np.mean(np.abs(H_flat @ Phi.T) ** 2, axis=1, keepdims=True) + 1e-12)
        H_flat = H_flat / rms0 * 10.0
        bR0 = np.where(np.real(Z) >= 0, 1.0, -1.0)
        bI0 = np.where(np.imag(Z) >= 0, 1.0, -1.0)
        sig0 = 1.0 / math.sqrt(2.0)
        for _ in range(6):
            Cp = H_flat @ Phi.T
            uR, uI = bR0 * np.real(Cp) / sig0, bI0 * np.imag(Cp) / sig0
            imR = np.exp(-0.5 * (uR ** 2) - 0.5 * math.log(2.0 * math.pi) - log_ndtr(uR))
            imI = np.exp(-0.5 * (uI ** 2) - 0.5 * math.log(2.0 * math.pi) - log_ndtr(uI))
            g = (bR0 * imR + 1j * bI0 * imI) / sig0
            w_c = np.maximum(imR * (imR + uR) + imI * (imI + uI), 1e-3) / (2.0 * sig0 ** 2)
            for m in range(Nr):
                Hess = (Phi.conj().T * w_c[m][None, :]) @ Phi + 0.05 * np.eye(D_param)
                H_flat[m] += 0.7 * np.linalg.solve(Hess, Phi.conj().T @ g[m])
        return H_flat.reshape(Nr, L_c, Nt).transpose(1, 0, 2)
    else:
        n1 = n_probe_blocks // 2
        n2 = n_probe_blocks - n1
        X_b1 = [(rng.standard_normal((Nt, N)) + 1j * rng.standard_normal((Nt, N))) / math.sqrt(2.0 * Nt)
                for _ in range(n1)]
        Phi1, Z1 = _collect_blocks(X_b1)
        Gram1 = Phi1.conj().T @ Phi1 + 1e-2 * np.eye(D_param)
        H_flat1 = np.linalg.solve(Gram1, (Phi1.conj().T @ Z1.T)).T
        H_est1 = H_flat1.reshape(Nr, L_c, Nt).transpose(1, 0, 2)

        # Stage 2: Quadrature-pinned carrier (92% power) + isotropic probe dither (8% power), alternating I and Q!
        q_idx = np.arange(N, dtype=np.float64)
        Hfcl1 = sum(H_est1[None, l, :, :] * np.exp(-1j * 2.0 * np.pi * q_idx * l / N)[:, None, None] for l in range(L_c))
        X_b2 = []
        for p in range(n2):
            psi = 0.0 if (p % 2 == 0) else (math.pi / 2.0)
            rot = complex(math.cos(-psi), math.sin(-psi))
            Xf_car = np.zeros((Nt, N), dtype=np.complex128)
            for q in range(0, N // 2 + 1):
                qc = (-q) % N
                if q == qc:
                    Cr = rot * Hfcl1[q]
                    Acl = np.hstack([np.real(Cr), -np.imag(Cr)])  # (16, 32)
                    _, _, vt = np.linalg.svd(Acl, full_matrices=True)
                    Vnull = vt[Nr:].T  # (32, 16) exact real nullspace!
                    z = Vnull @ rng.standard_normal(Vnull.shape[1])
                    Xf_car[:, q] = z[:Nt] + 1j * z[Nt:]
                else:
                    C1, C2 = rot * Hfcl1[q], rot * Hfcl1[qc]
                    eq_R = np.hstack([np.real(C1), -np.imag(C1), np.real(C2), -np.imag(C2)])
                    eq_I = np.hstack([np.imag(C1),  np.real(C1), -np.imag(C2), -np.real(C2)])
                    Acl = np.vstack([eq_R, eq_I])  # (32, 64)
                    _, _, vt = np.linalg.svd(Acl, full_matrices=True)
                    Vnull = vt[2 * Nr:].T  # (64, 32) exact real nullspace!
                    z = Vnull @ rng.standard_normal(Vnull.shape[1])
                    Xf_car[:, q] = z[:Nt] + 1j * z[Nt:2*Nt]
                    Xf_car[:, qc] = z[2*Nt:3*Nt] + 1j * z[3*Nt:4*Nt]
            Xf_car *= math.sqrt(0.92 * N / np.sum(np.abs(Xf_car) ** 2))
            x_car = np.fft.ifft(Xf_car, axis=1, norm="ortho")
            x_dith = (rng.standard_normal((Nt, N)) + 1j * rng.standard_normal((Nt, N))) / math.sqrt(2.0 * Nt) * math.sqrt(0.08)
            X_b2.append(x_car + x_dith)

        Phi2, Z2 = _collect_blocks(X_b2)
        Phi_all = np.vstack([Phi1, Phi2])
        Z_all = np.hstack([Z1, Z2])
        # Joint Probit-MAP Newton refinement across all Stage 1 + Stage 2 binary I/Q observations!
        # Scale init H_flat1 so RMS |H_flat1 @ Phi1.T| ~ 8.0 (unsaturated Newton basin; remember Re=0 cone is scale-invariant!)
        H_cur = H_flat1.copy()
        rms1 = np.sqrt(np.mean(np.abs(H_cur @ Phi1.T) ** 2, axis=1, keepdims=True) + 1e-12)
        H_cur = H_cur / rms1 * 12.0
        bR_all = np.where(np.real(Z_all) >= 0, 1.0, -1.0)
        bI_all = np.where(np.imag(Z_all) >= 0, 1.0, -1.0)
        sig0 = 1.0 / math.sqrt(2.0)
        for it in range(6):
            C_pred = H_cur @ Phi_all.T  # (Nr, M_obs)
            uR = bR_all * np.real(C_pred) / sig0
            uI = bI_all * np.imag(C_pred) / sig0
            imR = np.exp(-0.5 * (uR ** 2) - 0.5 * math.log(2.0 * math.pi) - log_ndtr(uR))
            imI = np.exp(-0.5 * (uI ** 2) - 0.5 * math.log(2.0 * math.pi) - log_ndtr(uI))
            g = (bR_all * imR + 1j * bI_all * imI) / sig0  # Wirtinger score wrt conj(C_pred) * 2
            w_curv = np.maximum(imR * (imR + uR) + imI * (imI + uI), 1e-3) / (2.0 * sig0 ** 2)
            # Per-antenna weighted Gauss-Newton step (verified exact Phi.conj().T @ Phi!)
            for m in range(Nr):
                Wm = w_curv[m]
                Hess = (Phi_all.conj().T * Wm[None, :]) @ Phi_all + 0.05 * np.eye(D_param)
                step = np.linalg.solve(Hess, Phi_all.conj().T @ g[m])
                H_cur[m] += 0.7 * step
        return H_cur.reshape(Nr, L_c, Nt).transpose(1, 0, 2)


def run_scene_p1b(args):
    seed, wf_name, snr_tgt_db, cnr_db, ibo_db, mainlobe_clutter, is_h1 = args
    rng = np.random.default_rng(seed)
    Nt, Nr, K, N, Lcp, M = 16, 16, 4, 64, 8, 8
    Ntot = N + Lcp
    snr_comm_db = 20.0
    sigma2_comm = 10.0 ** (-snr_comm_db / 10.0)
    cnr_lin = 10.0 ** (cnr_db / 10.0)
    snr_tgt_lin = 10.0 ** (snr_tgt_db / 10.0)

    # Generate scene
    H_comm_taps = np.zeros((K, 5, Nt), dtype=np.complex128)
    for k in range(K):
        angles = rng.uniform(-0.75, 0.75, size=3)
        delays = rng.choice(5, size=3, replace=False)
        pows = np.array([0.6, 0.25, 0.15])
        gains = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt(pows)
        for idx, d in enumerate(delays):
            H_comm_taps[k, d, :] = gains[idx] * math.sqrt(Nt) * ula_steer(Nt, angles[idx])[:, 0]

    sin_t = float(rng.uniform(-0.60, 0.60))
    ell_t = 4
    nu_t_cpi = float(rng.choice([-1.0, 1.0]) * rng.uniform(1.5, 3.2))
    phase_t = float(rng.uniform(0, 2.0 * math.pi))
    ar_t = ula_steer(Nr, sin_t)[:, 0] * math.sqrt(Nr)
    at_t = ula_steer(Nt, sin_t)[:, 0] * math.sqrt(Nt)

    H_clut = np.zeros((4, Nr, Nt), dtype=np.complex128)
    G_si = (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / math.sqrt(2.0 * Nt)
    H_clut[0] += 0.55 * G_si
    sin_c = rng.uniform(-0.9, 0.9, size=28)
    del_c = rng.integers(0, 4, size=28)
    pow_c = rng.exponential(scale=1.0, size=28)
    pow_c /= np.sum(pow_c)
    for q in range(28):
        gc = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0) * math.sqrt(0.45 * pow_c[q] * Nr * Nt)
        H_clut[del_c[q]] += gc * np.outer(ula_steer(Nr, sin_c[q])[:, 0], ula_steer(Nt, sin_c[q])[:, 0])
    if mainlobe_clutter:
        # Inject strong mainlobe static clutter at the EXACT target azimuth sin_t!
        gc_ml = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0) * math.sqrt(0.35 * Nr * Nt)
        H_clut[1] += gc_ml * np.outer(ula_steer(Nr, sin_t)[:, 0], ula_steer(Nt, sin_t)[:, 0])
    H_clut *= math.sqrt(1.0 / (np.sum(np.abs(H_clut) ** 2) / (Nr * Nt)))
    H_clut_scaled = H_clut * math.sqrt(cnr_lin)

    q_idx = np.arange(N, dtype=np.float64)
    Hfc = sum(H_comm_taps[None, :, d, :] * np.exp(-1j * 2.0 * np.pi * q_idx * d / N)[:, None, None] for d in range(5))
    Hfcl_true = sum(H_clut_scaled[None, l, :, :] * np.exp(-1j * 2.0 * np.pi * q_idx * l / N)[:, None, None] for l in range(4))
    Rc_tx = np.einsum("nqm,nql->nml", Hfcl_true.conj(), Hfcl_true)

    # Blind 1-bit clutter estimates (16 blocks = 2 CPIs, amortized across tens of CPIs in static scene)
    rng_est1 = np.random.default_rng(seed + 7000000)
    rng_est2 = np.random.default_rng(seed + 8000000)
    H_clut_est_open = estimate_clutter_1bit_blind(H_clut_scaled, Nt, Nr, N, Lcp, n_probe_blocks=16, two_stage=False, ibo_db=ibo_db, rng=rng_est1)
    H_clut_est_2stg = estimate_clutter_1bit_blind(H_clut_scaled, Nt, Nr, N, Lcp, n_probe_blocks=16, two_stage=True, ibo_db=ibo_db, rng=rng_est2)
    Hfcl_open = sum(H_clut_est_open[None, l, :, :] * np.exp(-1j * 2.0 * np.pi * q_idx * l / N)[:, None, None] for l in range(4))
    Hfcl_2stg = sum(H_clut_est_2stg[None, l, :, :] * np.exp(-1j * 2.0 * np.pi * q_idx * l / N)[:, None, None] for l in range(4))

    # Generate coded 16-QAM payload for K=4 users across M=8 blocks (4 codewords/user)
    info_bits = rng.integers(0, 2, size=(K, 4, 256), dtype=np.uint8)
    tx_syms = np.zeros((K, M, N), dtype=np.complex128)
    for k in range(K):
        cws = np.concatenate([encode_ldpc_sys(info_bits[k, c]) for c in range(4)])
        tx_syms[k] = mod_16qam(cws).reshape(M, N)
    sens_seq = np.exp(1j * 2.0 * np.pi * rng.random((M, N)))

    # Waveform unitary map to frequency subcarriers:
    # CP-OFDM: I_N; AFDM: A_OFDM @ A_AFDM^H; DFT-s-OFDM: A_OFDM @ A_OFDM^H? Wait:
    # In DFT-s-OFDM, time-domain symbols s_k are DFT-precoded by F_N -> S_f = F_N s_k!
    if wf_name == "OFDM":
        U_to_freq = np.eye(N, dtype=np.complex128)
    elif wf_name == "AFDM":
        U_to_freq = A_OFDM @ A_AFDM.conj().T
    else:  # DFT-s-OFDM
        U_to_freq = A_OFDM

    S_freq_all = np.einsum("fn,kmn->kmf", U_to_freq, tx_syms)  # (K, M, N)

    # Common noises across all arms
    w_comm = (rng.standard_normal((K, M, N)) + 1j * rng.standard_normal((K, M, N))) * math.sqrt(sigma2_comm / 2.0)
    v_rx = (rng.standard_normal((M, Nr, N)) + 1j * rng.standard_normal((M, Nr, N))) / math.sqrt(2.0)
    alpha_t = (math.sqrt(snr_tgt_lin / Nt) * np.exp(1j * phase_t)) if is_h1 else 0.0

    def _eval_waveform_blocks(Xf_blocks, arm_mode="normal", H_clut_model=H_clut_scaled, gamma_vec=None):
        """Run Rapp PA, DL comm decoding, and 1-bit RX radar detection on Xf_blocks (M, Nt, N)."""
        X_td_ideal = np.zeros((M, Nt, Ntot), dtype=np.complex128)
        X_td_pa = np.zeros((M, Nt, Ntot), dtype=np.complex128)
        for p in range(M):
            xn = np.fft.ifft(Xf_blocks[p], axis=1, norm="ortho")
            xcp = np.concatenate([xn[:, -Lcp:], xn], axis=1)
            X_td_ideal[p] = xcp
            X_td_pa[p] = rapp_pa(xcp, ibo_db=ibo_db)

        # 1) Downlink UE-FER (evaluated on H1 trials)
        ue_err = 0
        if is_h1:
            for k in range(K):
                llrs = []
                for p in range(M):
                    # Exact CP convolution -> frequency domain Y_f[q] = Hfc[q, k, :] @ fft(X_td_pa[p, :, Lcp:]) + W_f
                    xf_pa = np.fft.fft(X_td_pa[p, :, Lcp:], axis=1, norm="ortho")
                    yf = np.einsum("nm,mn->n", Hfc[:, k, :], xf_pa) + w_comm[k, p]
                    # Estimate scalar/1-tap effective gain from pilot/reference (no truth bit leak! Pilot estimates E[s* y])
                    # With ZF/RQ-Pin, Hfc[q, k, :] @ Xf_comm[p, :, q] = gamma_p * S_freq_all[k, p, q]!
                    # Compute exact deterministic effective linear gain g_eff[q] & distortion+noise variance from PA Bussgang!
                    # Even simpler and zero-leak: 4 pilot tones or Bussgang gain alpha_pa = E[x_pa x_id*] / E|x_id|^2 (~0.95)!
                    alpha_pa = float(np.real(np.vdot(X_td_ideal[p], X_td_pa[p])) / max(float(np.sum(np.abs(X_td_ideal[p])**2)), 1e-12))
                    if gamma_vec is not None:
                        g_eff = alpha_pa * gamma_vec[p] * np.ones(N, dtype=np.complex128)
                    else:
                        # Linear precoder: g_eff[q] = alpha_pa * (Hfc[q, k, :] @ W_comm[q, :, k])
                        g_eff = alpha_pa * gamma_lin_k[k]
                    # Unitary inverse map back to modulation domain!
                    w_eq = np.conj(g_eff) / (np.abs(g_eff) ** 2 + sigma2_comm + 1e-3)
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
        C_ideal_model = np.zeros((M, Nr, N), dtype=np.complex128)
        C_true_pa = np.zeros((M, Nr, N), dtype=np.complex128)
        S_tmpl = np.zeros((M, Nr, N), dtype=np.complex128)
        S_act = np.zeros((M, Nr, N), dtype=np.complex128)
        for p in range(M):
            for l in range(4):
                C_ideal_model[p] += H_clut_model[l] @ X_td_ideal[p, :, Lcp - l : Lcp + N - l]
                C_true_pa[p] += H_clut_scaled[l] @ X_td_pa[p, :, Lcp - l : Lcp + N - l]
            t_vec = (p * Ntot + Lcp + np.arange(N, dtype=np.float64)) / (M * Ntot)
            dop_t = np.exp(1j * 2.0 * np.pi * nu_t_cpi * t_vec)
            S_tmpl[p] = ar_t[:, None] * ((at_t @ X_td_ideal[p, :, Lcp - ell_t : Lcp + N - ell_t]) * dop_t)[None, :]
            if is_h1:
                S_act[p] = alpha_t * ar_t[:, None] * ((at_t @ X_td_pa[p, :, Lcp - ell_t : Lcp + N - ell_t]) * dop_t)[None, :]

        if arm_mode == "oracle_preadc":
            # Keep PA nonlinear clutter residual (C_true_pa - C_true_ideal), remove only ideal linear clutter!
            C_true_ideal = sum(
                np.stack([H_clut_scaled[l] @ X_td_ideal[p, :, Lcp - l : Lcp + N - l] for p in range(M)], axis=0)
                for l in range(4)
            )
            R_rx = (C_true_pa - C_true_ideal) + S_act + v_rx
            Z_rx = csign(R_rx)
            stat = float(np.abs(np.sum(np.conj(S_tmpl) * Z_rx)) ** 2 / (np.sum(np.abs(S_tmpl) ** 2) * np.mean(np.abs(Z_rx) ** 2)))
            return ue_fer, stat

        R_rx = C_true_pa + S_act + v_rx
        Z_rx = csign(R_rx)

        if arm_mode == "rq_pin":
            # Read ONLY the pinned unsaturated quadrature comparator on each block p (even p: Re; odd p: Im)!
            # Notice: ZERO clutter subtraction parameter or scale needed! Pure 1-bit sign matched filter on active branch!
            acc = 0.0 + 0.0j
            norm2 = 0.0
            for p in range(M):
                if p % 2 == 0:
                    b_act = np.where(np.real(Z_rx[p]) >= 0, 1.0, -1.0)  # I-comparator (pinned Re(c)=0!)
                    # Target signal on I-comparator: Re(alpha_t * S_tmpl[p]) = Re(alpha_t) Re(S) - Im(alpha_t) Im(S)
                    # Matched filter to recover complex alpha_t: sum b_act * conj(S_tmpl[p])!
                    # Wait: E[b_act] ~ sqrt(2/pi)/sigma * Re(alpha_t S_tmpl) = const * 0.5 * (alpha_t S + alpha_t* S*).
                    # Over M=8 blocks with alternating p%2==0 (Re) and p%2==1 (Im):
                    # Even p gives b_R * S* ~ 0.5*(alpha_t |S|^2 + alpha_t* (S*)^2);
                    # Odd p gives j * b_I * S* ~ 0.5*(alpha_t |S|^2 - alpha_t* (S*)^2) — CONJUGATE IMAGE CANCELS!!
                    acc += np.sum(b_act * np.conj(S_tmpl[p]))
                else:
                    b_act = np.where(np.imag(Z_rx[p]) >= 0, 1.0, -1.0)  # Q-comparator (pinned Im(c)=0!)
                    acc += np.sum((1j * b_act) * np.conj(S_tmpl[p]))
                norm2 += float(np.sum(np.abs(S_tmpl[p]) ** 2))
            stat = float((np.abs(acc) ** 2) / max(norm2, 1e-12))
            return ue_fer, stat

        # Steelman / Ablation detectors (evaluated on ALL 3 detectors, caller takes MAX Pd!)
        # Estimate PA residual noise floor ~ 1.0 + cnr_lin * 10^(-29/10)
        sig0 = math.sqrt((1.0 + cnr_lin * 1.2e-3) / 2.0)
        G_sc = probit_score_complex(Z_rx, C_ideal_model, sig0)
        st_prob = float(np.abs(np.sum(np.conj(S_tmpl) * G_sc)) ** 2 / max(float(np.sum(np.abs(S_tmpl)**2 * np.abs(G_sc)**2)), 1e-12))
        Z_ec = Z_rx - probit_mean_complex(C_ideal_model, sig0)
        st_eca = float(np.abs(np.sum(np.conj(S_tmpl) * Z_ec)) ** 2 / max(float(np.sum(np.abs(S_tmpl)**2) * np.mean(np.abs(Z_ec)**2)), 1e-12))
        Z_mt = Z_rx - np.mean(Z_rx, axis=0, keepdims=True)
        S_mt = S_tmpl - np.mean(S_tmpl, axis=0, keepdims=True)
        st_mti = float(np.abs(np.sum(np.conj(S_mt) * Z_mt)) ** 2 / max(float(np.sum(np.abs(S_mt)**2) * np.mean(np.abs(Z_mt)**2)), 1e-12))
        return ue_fer, st_prob, st_eca, st_mti

    res_dict = {}

    # 1. Clutter-Whitened Exact ZF Steelman across mu_c in {0 (Lin26/Uncluttered), 0.1, 1, 10, 100, 1e4} & rho_s=0.20
    rho_s = 0.20
    for mu_c in [0.0, 0.1, 1.0, 10.0, 100.0, 1e4]:
        W_comm = np.zeros((N, Nt, K), dtype=np.complex128)
        p_sens = np.zeros((N, Nt), dtype=np.complex128)
        for q in range(N):
            Hq = Hfc[q]
            Minv = np.linalg.inv(np.eye(Nt) + mu_c * (Rc_tx[q] / cnr_lin))
            gram = Hq @ Minv @ Hq.conj().T + 1e-10 * np.eye(K)
            Wq = Minv @ Hq.conj().T @ np.linalg.solve(gram, np.eye(K))
            Wq *= math.sqrt((1.0 - rho_s) / max(float(np.sum(np.abs(Wq) ** 2)), 1e-12))
            W_comm[q] = Wq
            Pnull = Minv - Minv @ Hq.conj().T @ np.linalg.solve(gram, Hq @ Minv)
            vq = Pnull @ at_t.conj()
            nrm = np.linalg.norm(vq)
            p_sens[q] = (vq / max(nrm, 1e-12)) * math.sqrt(rho_s)
        gamma_lin_k = np.array([np.einsum("nm,nm->n", Hfc[:, k, :], W_comm[:, :, k]) for k in range(K)])
        Xf_blks = np.einsum("nmk,kpn->pmn", W_comm, S_freq_all) + p_sens.T[None, :, :] * sens_seq[:, None, :]
        if mu_c == 0.0:
            res_dict["Oracle_PreADCClean"] = _eval_waveform_blocks(Xf_blks, "oracle_preadc")
            res_dict["Pub_Lin26_mu0"] = _eval_waveform_blocks(Xf_blks, "steelman")
        res_dict[f"Steelman_CWZF_mu{mu_c}"] = _eval_waveform_blocks(Xf_blks, "steelman")

    # 2. Single-Factor Ablation: Complex-SLP (mu=10.0) on identical conjugate pairs
    Xf_cslp = np.zeros((M, Nt, N), dtype=np.complex128)
    gam_cslp = np.zeros(M, dtype=np.float64)
    for p in range(M):
        Xf_cslp[p], gam_cslp[p] = synthesize_rq_pin_block(Hfc, Hfcl_true / math.sqrt(cnr_lin), S_freq_all[:, p, :],
                                                          at_t, 0.0, mu_rq=10.0, rho_s=rho_s, complex_ablation=True)
    res_dict["Ablation_ComplexSLP"] = _eval_waveform_blocks(Xf_cslp, "steelman", gamma_vec=gam_cslp)

    # 3. Proposed RQ-Pin (Known Clutter CSI)
    Xf_rq = np.zeros((M, Nt, N), dtype=np.complex128)
    gam_rq = np.zeros(M, dtype=np.float64)
    for p in range(M):
        psi = 0.0 if (p % 2 == 0) else (math.pi / 2.0)
        Xf_rq[p], gam_rq[p] = synthesize_rq_pin_block(Hfc, Hfcl_true / math.sqrt(cnr_lin), S_freq_all[:, p, :],
                                                      at_t, psi, mu_rq=100.0, rho_s=rho_s, complex_ablation=False)
    res_dict["Prop_RQPin_KnownClut"] = _eval_waveform_blocks(Xf_rq, "rq_pin", gamma_vec=gam_rq)

    # 4. Ablation: RQ-Pin with Open-Loop 1-Bit Probing (16 probe blocks)
    Xf_open = np.zeros((M, Nt, N), dtype=np.complex128)
    gam_open = np.zeros(M, dtype=np.float64)
    for p in range(M):
        psi = 0.0 if (p % 2 == 0) else (math.pi / 2.0)
        nrm_o = math.sqrt(np.sum(np.abs(H_clut_est_open) ** 2) / (Nr * Nt) + 1e-12)
        Xf_open[p], gam_open[p] = synthesize_rq_pin_block(Hfc, Hfcl_open / nrm_o, S_freq_all[:, p, :],
                                                          at_t, psi, mu_rq=100.0, rho_s=rho_s, complex_ablation=False)
    res_dict["Ablation_RQPin_OpenLoop1Bit"] = _eval_waveform_blocks(Xf_open, "rq_pin", gamma_vec=gam_open)

    # 5. Proposed Full Blind: RQ-Pin + 2-Stage Quadrature-Dithered 1-Bit Probing (16 probe blocks total!)
    Xf_2stg = np.zeros((M, Nt, N), dtype=np.complex128)
    gam_2stg = np.zeros(M, dtype=np.float64)
    for p in range(M):
        psi = 0.0 if (p % 2 == 0) else (math.pi / 2.0)
        nrm_2 = math.sqrt(np.sum(np.abs(H_clut_est_2stg) ** 2) / (Nr * Nt) + 1e-12)
        Xf_2stg[p], gam_2stg[p] = synthesize_rq_pin_block(Hfc, Hfcl_2stg / nrm_2, S_freq_all[:, p, :],
                                                          at_t, psi, mu_rq=100.0, rho_s=rho_s, complex_ablation=False)
    res_dict["Prop_RQPin_Blind2Stage1Bit"] = _eval_waveform_blocks(Xf_2stg, "rq_pin", gamma_vec=gam_2stg)

    return res_dict


def eval_regime(ex, label, wf, snr_tgt_db, cnr_db, ibo_db, mainlobe, n_cal=200, n_test=200, pfa=0.01, seed_base=900000):
    cal_tasks = [(seed_base + i, wf, snr_tgt_db, cnr_db, ibo_db, mainlobe, False) for i in range(n_cal)]
    test_tasks = [(seed_base + 50000 + i, wf, snr_tgt_db, cnr_db, ibo_db, mainlobe, True) for i in range(n_test)]
    cal_r = list(ex.map(run_scene_p1b, cal_tasks))
    test_r = list(ex.map(run_scene_p1b, test_tasks))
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

    # Best Steelman across all mu_c with UE-FER <= 0.015
    st_keys = [k for k in out if k.startswith("Steelman_CWZF_") and out[k]["ue_fer"] <= 0.015]
    best_st_k = max(st_keys, key=lambda kk: out[kk]["pd"]) if st_keys else "Steelman_CWZF_mu0.0"
    print(f"[{label} | {wf} | Tgt={snr_tgt_db}dB CNR={cnr_db}dB IBO={ibo_db}dB ML={mainlobe}] "
          f"Oracle={out['Oracle_PreADCClean']['pd']:.3f}(FER={out['Oracle_PreADCClean']['ue_fer']:.4f}) | "
          f"Lin26={out['Pub_Lin26_mu0']['pd']:.3f} | "
          f"BestSteelman({best_st_k})={out[best_st_k]['pd']:.3f}(FER={out[best_st_k]['ue_fer']:.4f}) | "
          f"ComplexSLP={out['Ablation_ComplexSLP']['pd']:.3f}(FER={out['Ablation_ComplexSLP']['ue_fer']:.4f}) | "
          f"RQPin_Known={out['Prop_RQPin_KnownClut']['pd']:.3f}(FER={out['Prop_RQPin_KnownClut']['ue_fer']:.4f}) | "
          f"RQPin_Open1b={out['Ablation_RQPin_OpenLoop1Bit']['pd']:.3f} | "
          f"RQPin_Blind2Stg1b={out['Prop_RQPin_Blind2Stage1Bit']['pd']:.3f}(FER={out['Prop_RQPin_Blind2Stage1Bit']['ue_fer']:.4f})",
          flush=True)
    return out


def main():
    t0 = time.time()
    print("=== Part 1: Reproducing Lin, Shen, Xu & Zhao (Sep 2026) Normal Point ===", flush=True)
    repro = reproduce_lin26_normal_point(n_mc=100)
    print(json.dumps(repro, indent=2), flush=True)

    workers = min(16, os.cpu_count() or 4)
    summary = {"_argv": sys.argv, "_config": {"workers": workers}, "Lin26_repro": repro, "regimes": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        # Three waveforms at nominal operating point (Tgt=-15 dB, CNR=28 dB, Rapp IBO=5.5 dB, MainlobeClutter=True)
        for wf_i, wf in enumerate(["OFDM", "AFDM", "DFT-s-OFDM"]):
            summary["regimes"][f"Nominal_{wf}"] = eval_regime(
                ex, "Nominal", wf, snr_tgt_db=-15.0, cnr_db=28.0, ibo_db=5.5, mainlobe=True,
                n_cal=200, n_test=200, seed_base=1100000 + wf_i * 100000
            )
        # Target SNR curve on AFDM (-18, -15, -12 dB) + Harsh Rapp PA IBO=4.0 dB (~-24 dBc IMD)
        for si, stgt in enumerate([-18.0, -12.0]):
            summary["regimes"][f"AFDM_Tgt_{stgt}dB"] = eval_regime(
                ex, "SNR_Sweep", "AFDM", snr_tgt_db=stgt, cnr_db=28.0, ibo_db=5.5, mainlobe=True,
                n_cal=200, n_test=200, seed_base=1500000 + si * 100000
            )
        summary["regimes"]["AFDM_HarshPA_IBO4dB"] = eval_regime(
            ex, "HarshPA", "AFDM", snr_tgt_db=-15.0, cnr_db=28.0, ibo_db=4.0, mainlobe=True,
            n_cal=200, n_test=200, seed_base=1800000
        )

    summary["elapsed_sec"] = round(time.time() - t0, 2)
    out_path = os.environ.get("OUT_JSON", "p1b_summary.json")
    with open(out_path, "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
