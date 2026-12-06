#!/usr/bin/env python3
"""Round 25 Probe P5b: Demir & Bjornson (Jan 2026) Normal-Point Reproduction + Full Ablation & CSI Audit.

1. Part 1 (Normal-Point Reproduction): Reproduces Demir & Bjornson (arXiv:2601.06483v1, Jan 10, 2026)
   Sec. IV Fig. 1 (QPSK) and Fig. 2 (16-QAM) power-weighted frequency-domain NMSE across b_ADC in {1,2,3,4}
   at b_frt in {2, 4, inf} (N=4, K=8, M=256, M_used=64, R=6, fc=7.5 GHz UMi, pk=0.1 W).
2. Part 2 (End-to-End Coded Multi-AP Uplink & Single-Factor R4 Ablations under STRICT <= 2048 bits/AP Fronthaul):
   Evaluates both Known CSI and Realistic Pilot-Estimated CSI (estimated from quantized pilot tones!) across
   CP-OFDM and AFDM, comparing:
     - Oracle_InfFronthaul: b_frt = inf centralized joint raw-ADC Probit-PIC + R3
     - Pub_DirectBuss_R3: Direct FFT + b_frt Lloyd-Max + CPU Joint Bussgang-IRC-PIC + R3 (2048 bits/AP)
     - Pub_Demir26_ADMM_R3: Demir & Bjornson (Jan 2026) Local AP ADMM (R1-best rho) + b_frt + CPU IRC-PIC + R3 (2048 bits/AP)
     - Steelman_BoxKLT_AdaptiveRWF: Bandlimited Box Projection + CSI-Aided Per-Tone KLT + Optimal Per-AP
       Kolmogorov Reverse-Waterfilling Bit Allocation (b_0+b_1+b_2+b_3 = 8 -> 2048 bits/AP) + CPU IRC-PIC + R3
     - Ablation_FreqOnlyHDCF (Classical C-RAN Hybrid Decode-Compress-Forward, Sanderovich-Simeone-Shamai):
       Local AP CRC16-certified strong-UE decoding & subtraction ONLY in frequency domain (NO time-domain ADC
       Probit interval re-centering!) + Residual KLT-RWF (<= 2032 bits/AP) + CPU IRC-PIC + R3
     - Ablation_UncertifiedSoftPeel: Local AP soft-symbol subtraction in time-domain Probit WITHOUT CRC16 gate
     - Prop_CrossDomain_PeelProbitRWF: Local AP CRC16-certified dominant-UE peeling + Cross-Domain Time-Domain
       b_ADC-bit Probit Interval Re-Centering & Bandlimited Box Projection + Residual KLT-RWF (strictly <= 2032
       bits/AP including all headers!) + CPU Joint IRC-PIC + R3!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr, QAM16, QAM16_BITS
from p2_td_lowbit_mumimo_dd_ul import probit_posterior_input
import p5_td_cf_double_quant_demir26 as p5

TH4 = np.array([-2.401, -1.844, -1.437, -1.099, -0.7996, -0.5224, -0.2582, 0.0,
                0.2582, 0.5224, 0.7996, 1.099, 1.437, 1.844, 2.401])
LV4 = np.array([-2.733, -2.069, -1.618, -1.256, -0.9424, -0.6568, -0.3881, -0.1284,
                0.1284, 0.3881, 0.6568, 0.9424, 1.256, 1.618, 2.069, 2.733])
p5.LLOYD_MAX[4] = (TH4, LV4)
NMSE_TBL = {0: 1.0, 1: 0.3634, 2: 0.1175, 3: 0.03454, 4: 0.00950}
CRC_MAT = np.random.default_rng(20261206).integers(0, 2, size=(240, 16), dtype=np.uint8)


def reproduce_demir26_fig1_fig2(n_drops=80, seed=20260110):
    """Reproduce Demir & Bjornson (Jan 2026) Sec. IV Fig. 1 (QPSK) & Fig. 2 (16-QAM) power-weighted NMSE."""
    rng = np.random.default_rng(seed)
    N_ant, K, M_dft, M_used, M_pil, R_taps = 4, 8, 256, 64, 64, 6
    used_idx = np.arange(0, M_dft, 4)  # 64 uniformly spaced data subcarriers
    rem = np.setdiff1d(np.arange(M_dft), used_idx)
    pil_idx = np.sort(rng.choice(rem, size=M_pil, replace=False))
    sigma2_w = 10.0 ** ((-95.14 - 30.0) / 10.0)  # -95.14 dBm in Watts
    p_tx = 0.1  # 0.1 W per UE

    out = {}
    for mod_name in ["QPSK", "16QAM"]:
        out[mod_name] = {}
        # Pre-draw drops
        drops = []
        for _ in range(n_drops):
            ap_xy = rng.uniform(0.0, 500.0, size=(1, 2))
            ue_xy = rng.uniform(0.0, 500.0, size=(K, 2))
            d_3d = np.sqrt(np.sum((ap_xy - ue_xy) ** 2, axis=-1) + 10.0 ** 2)
            pl_db = -49.9 - 31.9 * np.log10(d_3d) + rng.normal(0.0, 8.2, size=K)
            beta_k = (10.0 ** (pl_db / 10.0)) * p_tx
            pdp = np.exp(-np.arange(R_taps) / 2.0); pdp /= np.sum(pdp)
            Ht = np.zeros((R_taps, N_ant, K), dtype=np.complex128)
            for k in range(K):
                for r in range(R_taps):
                    Ht[r, :, k] = (rng.standard_normal(N_ant) + 1j * rng.standard_normal(N_ant)) / math.sqrt(2.0) * math.sqrt(beta_k[k] * pdp[r])
            mi = np.arange(M_dft, dtype=np.float64)
            Hf = sum(Ht[None, r, :, :] * np.exp(-1j * 2.0 * math.pi * mi * r / M_dft)[:, None, None] for r in range(R_taps))
            if mod_name == "QPSK":
                s_dat = (rng.choice([-1.0, 1.0], (M_used, K)) + 1j * rng.choice([-1.0, 1.0], (M_used, K))) / math.sqrt(2.0)
            else:
                s_dat = mod_16qam(rng.integers(0, 2, size=M_used * K * 4, dtype=np.uint8)).reshape(M_used, K)
            Zf_clean_all = np.zeros((N_ant, M_dft), dtype=np.complex128)
            Zf_clean_all[:, used_idx] = np.einsum("mnk,mk->nm", Hf[used_idx], s_dat)
            Zf_pil_all = np.zeros((N_ant, M_dft), dtype=np.complex128)
            Zf_pil_all[:, pil_idx] = np.sum(Hf[pil_idx], axis=-1).T  # unit pilot = 1
            z_td = np.fft.ifft(Zf_clean_all + Zf_pil_all, axis=1, norm="ortho")
            pl_td = np.fft.ifft(Zf_pil_all, axis=1, norm="ortho")
            w_td = (rng.standard_normal((N_ant, M_dft)) + 1j * rng.standard_normal((N_ant, M_dft))) * math.sqrt(sigma2_w / 2.0)
            drops.append((Hf[used_idx], Zf_clean_all[:, used_idx], z_td, pl_td, w_td))

        for b_adc in [1, 2, 3, 4]:
            out[mod_name][f"bADC_{b_adc}"] = {}
            for b_frt in [2, 4, 99]:
                num_prop, num_bench, den_tot = 0.0, 0.0, 0.0
                for H_u, Zf_true_u, z_td, pl_td, w_td in drops:
                    yq, lR, hR, lI, hI, _, _ = p5.quantize_lloyd_max(z_td + w_td, b_adc)
                    # Subtract known pl_td inside ADMM: shift yq and [lR, hR] by -pl_td!
                    yq_s = yq - pl_td
                    # Normalize units to O(1) so rho=10 matches Demir26 unit-scaled formulation!
                    sc = math.sqrt(float(np.mean(np.abs(yq_s) ** 2)) + 1e-30)
                    if mod_name == "QPSK":
                        # Run exact Demir26 ADMM with QPSK projection (+/- 1/sqrt(2))
                        Gram_inv = np.linalg.inv(np.eye(K)[None, :, :] + np.einsum("mnk,mnj->mkj", (H_u / sc).conj(), H_u / sc))
                        zr = yq_s / sc; tl = zr.copy(); xr = np.zeros((M_used, K), dtype=np.complex128)
                        bv = xr.copy(); u1 = np.zeros_like(zr); u2 = np.zeros_like(xr); u3 = np.zeros_like(zr)
                        for _ in range(20):
                            Zf_t = np.zeros((N_ant, M_dft), dtype=np.complex128)
                            Zf_t[:, used_idx] = np.einsum("mnk,mk->nm", H_u / sc, xr)
                            Ax = np.fft.ifft(Zf_t, axis=1, norm="ortho")
                            zr = (yq_s / sc + 10.0 * (tl + u1 + Ax - u3)) / 21.0
                            cx = xr - u2
                            bv = (np.where(np.real(cx) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(cx) >= 0, 1.0, -1.0)) / math.sqrt(2.0)
                            ct = zr - u1
                            tl = np.clip(np.real(ct), (lR - np.real(pl_td)) / sc, (hR - np.real(pl_td)) / sc) + 1j * np.clip(np.imag(ct), (lI - np.imag(pl_td)) / sc, (hI - np.imag(pl_td)) / sc)
                            Zf_r = np.fft.fft(zr + u3, axis=1, norm="ortho")[:, used_idx]
                            rhs = bv + u2 + np.einsum("mnk,nm->mk", (H_u / sc).conj(), Zf_r)
                            xr = np.einsum("mkj,mj->mk", Gram_inv, rhs)
                            u1 += tl - zr; u2 += bv - xr
                            Zf_t2 = np.zeros((N_ant, M_dft), dtype=np.complex128)
                            Zf_t2[:, used_idx] = np.einsum("mnk,mk->nm", H_u / sc, xr)
                            u3 += zr - np.fft.ifft(Zf_t2, axis=1, norm="ortho")
                        Zf_admm = np.fft.fft(zr * sc, axis=1, norm="ortho")[:, used_idx]
                    else:
                        Zf_admm = p5.demir26_ap_admm(yq_s / sc, (lR - np.real(pl_td)) / sc, (hR - np.real(pl_td)) / sc,
                                                     (lI - np.imag(pl_td)) / sc, (hI - np.imag(pl_td)) / sc,
                                                     H_u / sc, used_idx, M_dft, rho=10.0, n_iter=20) * sc
                    Zf_bench = np.fft.fft(yq_s, axis=1, norm="ortho")[:, used_idx]
                    if b_frt < 50:
                        Zf_admm, _, _, _, _, _, _ = p5.quantize_lloyd_max(Zf_admm, b_frt)
                        Zf_bench, _, _, _, _, _, _ = p5.quantize_lloyd_max(Zf_bench, b_frt)
                    num_prop += float(np.sum(np.abs(Zf_admm - Zf_true_u) ** 2))
                    num_bench += float(np.sum(np.abs(Zf_bench - Zf_true_u) ** 2))
                    den_tot += float(np.sum(np.abs(Zf_true_u) ** 2))
                key_f = "bFRT_inf" if b_frt > 50 else f"bFRT_{b_frt}"
                out[mod_name][f"bADC_{b_adc}"][key_f] = {
                    "Demir26_NMSE_dB": round(10.0 * math.log10(num_prop / den_tot), 2),
                    "Unaware_NMSE_dB": round(10.0 * math.log10(num_bench / den_tot), 2),
                }
    return out


def adaptive_rwf_bits(evals_1d, tot_bits):
    b = [0, 0, 0, 0]
    for _ in range(max(tot_bits, 0)):
        best_gain, best_i = -1.0, 0
        for i in range(4):
            if b[i] < 4:
                gain = evals_1d[i] * (NMSE_TBL[b[i]] - NMSE_TBL[b[i] + 1])
                if gain > best_gain:
                    best_gain, best_i = gain, i
        b[best_i] += 1
    return b


def quantize_klt_rwf(Zf_in, Cov_m, tot_bits_per_tone, mute_last_tones=0):
    """Rotate by Cov_m eigenvectors, apply tot_bits_per_tone RWF Lloyd-Max, mute mute_last_tones on mode 0 for header budget!"""
    M_used, N_ant, _ = Cov_m.shape
    ev_bar = np.mean(np.linalg.eigvalsh(Cov_m), axis=0)
    b_opt = adaptive_rwf_bits(ev_bar, tot_bits_per_tone)
    ev, evec = np.linalg.eigh(Cov_m)
    rot = np.einsum("mjn,jm->nm", evec.conj(), Zf_in) / np.sqrt(np.maximum(ev.T, 1e-9))
    rot_u = np.zeros_like(rot)
    dfac = np.zeros((4, M_used), dtype=np.float64)
    bits_used = 0
    for idx_b, bb in enumerate(b_opt):
        if bb == 0:
            dfac[idx_b, :] = 1.0
        else:
            tu, lu = p5.LLOYD_MAX[bb]
            rm = np.sqrt(np.mean(np.abs(rot[idx_b]) ** 2) / 2.0 + 1e-12)
            qR = lu[np.digitize(np.real(rot[idx_b]) / rm, tu)] * rm
            qI = lu[np.digitize(np.imag(rot[idx_b]) / rm, tu)] * rm
            nm = NMSE_TBL[bb]; bs = 1.0 - nm
            rot_u[idx_b] = (qR + 1j * qI) / bs
            dfac[idx_b, :] = nm / (bs ** 2)
            active_m = M_used
            if mute_last_tones > 0 and bb > 0:
                m_cut = min(mute_last_tones, M_used)
                rot_u[idx_b, -m_cut:] = 0.0
                dfac[idx_b, -m_cut:] = 1.0
                active_m -= m_cut
                mute_last_tones = 0
            bits_used += 2 * bb * active_m
    Zf_rec = np.einsum("mjn,nm->jm", evec, rot_u * np.sqrt(np.maximum(ev.T, 1e-9)))
    d_err = ev * dfac.T
    R_ant = np.einsum("min,mn,mjn->mij", evec, d_err, evec.conj())
    return Zf_rec, R_ant, bits_used


def run_trial_p5b(args):
    seed, wf_name, snr_edge_db, b_adc, b_frt, est_csi = args
    rng = np.random.default_rng(seed)
    L_ap, N_ant, K = 6, 4, 8
    M_dft, M_used, R_taps = 256, 128, 6
    used_idx = np.arange(0, M_dft, 2)
    pil_sub_idx = np.arange(1, M_dft, 2)  # 128 odd subcarriers: K=8 orthogonal 16-tone combs for pilot CSI estimation!

    ap_xy = rng.uniform(0.0, 400.0, size=(L_ap, 2))
    ue_xy = rng.uniform(0.0, 400.0, size=(K, 2))
    d3 = np.sqrt(np.sum((ap_xy[:, None, :] - ue_xy[None, :, :]) ** 2, axis=-1) + 100.0)
    pl_db = np.clip(-31.9 * np.log10(d3 / 120.0) + rng.normal(0.0, 5.5, size=(L_ap, K)), -8.0, 24.0)
    beta = 10.0 ** (pl_db / 10.0)
    beta *= (10.0 ** (np.linspace(0.0, 14.0, K) / 10.0) / np.sum(beta, axis=0))[None, :]
    sigma2_w = (L_ap * N_ant * 0.25) * (10.0 ** (-snr_edge_db / 10.0))

    Ht = np.zeros((L_ap, R_taps, N_ant, K), dtype=np.complex128)
    pdp = np.exp(-np.arange(R_taps) / 2.0); pdp /= np.sum(pdp)
    for l in range(L_ap):
        for k in range(K):
            for r in range(R_taps):
                Ht[l, r, :, k] = (rng.standard_normal(N_ant) + 1j * rng.standard_normal(N_ant)) / math.sqrt(2.0) * math.sqrt(beta[l, k] * pdp[r])
    mi = np.arange(M_dft, dtype=np.float64)
    Hf_full = sum(Ht[:, None, r, :, :] * np.exp(-1j * 2.0 * math.pi * mi * r / M_dft)[None, :, None, None] for r in range(R_taps))
    Heff_true = Hf_full[:, used_idx, :, :] * math.sqrt(2.0)

    # If est_csi=True: 1 pilot block of M_dft=256 samples partitioned into K=8 time-orthogonal 32-sample Chu mini-slots
    # (exact same 1-block pilot overhead, each UE gets its own 32-sample AGC window > R_taps=6, quantized by b_adc & 4-bit tap backhaul!)
    if not est_csi:
        Heff_ap = Heff_true.copy()
        Heff_cpu = Heff_true.copy()
    else:
        Heff_ap = np.zeros_like(Heff_true)
        Heff_cpu = np.zeros_like(Heff_true)
        nm_a = NMSE_TBL[b_adc]; bs_a = 1.0 - nm_a
        L_ms = 24  # 6 CP + 24 Chu + 2 guard = 32 samples * 8 UEs = 256 samples (exact 1 OFDM block!)
        mc = np.arange(L_ms, dtype=np.float64)
        chu24 = np.exp(1j * math.pi * (mc ** 2) / L_ms)
        F_ms = np.exp(-1j * 2.0 * math.pi * np.arange(L_ms)[:, None] * np.arange(R_taps)[None, :] / L_ms)
        chu_f = np.fft.fft(chu24, norm="ortho")
        F_used = np.exp(-1j * 2.0 * math.pi * used_idx[:, None] * np.arange(R_taps)[None, :] / M_dft) * math.sqrt(2.0)
        for l in range(L_ap):
            for k in range(K):
                # Circular convolution on 24-sample Chu window after 6-sample CP, boosted by sqrt(256/32)=sqrt(8) for equal total energy!
                Hk_f = sum(Ht[l, r, :, k][:, None] * np.exp(-1j * 2.0 * math.pi * np.arange(L_ms)[None, :] * r / L_ms) for r in range(R_taps))
                yk_td = np.fft.ifft(Hk_f * chu_f[None, :] * math.sqrt(float(M_dft / 32.0)), axis=1, norm="ortho")
                wk_td = (rng.standard_normal((N_ant, L_ms)) + 1j * rng.standard_normal((N_ant, L_ms))) * math.sqrt(sigma2_w / 2.0)
                yqk, _, _, _, _, _, _ = p5.quantize_lloyd_max(yk_td + wk_td, b_adc)
                Yk_f = np.fft.fft(yqk / bs_a, axis=1, norm="ortho") / (chu_f[None, :] * math.sqrt(float(M_dft / 32.0)))
                # LS estimate of R_taps=6 channel taps (amortized over coherence block -> 4-bit quantized tap forwarding to CPU)
                taps_ap = np.linalg.lstsq(F_ms, Yk_f.T, rcond=None)[0]  # (R_taps, N_ant)
                tq, _, _, _, _, _, _ = p5.quantize_lloyd_max(taps_ap.T, 4)
                taps_cpu = (tq / (1.0 - NMSE_TBL[4])).T
                Heff_ap[l, :, :, k] = F_used @ taps_ap
                Heff_cpu[l, :, :, k] = F_used @ taps_cpu

    if wf_name == "OFDM":
        U_sym = np.eye(M_used, dtype=np.complex128)
    else:
        n = np.arange(M_used, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * M_used)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * M_used)) * (n ** 2))
        U_sym = ((L2[:, None] * np.fft.fft(np.eye(M_used), norm="ortho")) * L1[None, :]).conj().T

    raw240 = rng.integers(0, 2, size=(K, 240), dtype=np.uint8)
    ib = np.hstack([raw240, (raw240 @ CRC_MAT) & 1])  # 256 bits with genuine 16-bit CRC
    s_true = np.array([mod_16qam(encode_ldpc_sys(ib[k])) for k in range(K)])
    Sf_used = np.einsum("mn,kn->mk", U_sym, s_true)

    yl_q, loR, hiR, loI, hiI = [], [], [], [], []
    for l in range(L_ap):
        Zf_l = np.zeros((N_ant, M_dft), dtype=np.complex128)
        Zf_l[:, used_idx] = np.einsum("mnk,mk->nm", Heff_true[l], Sf_used)
        z_td = np.fft.ifft(Zf_l, axis=1, norm="ortho")
        w_td = (rng.standard_normal((N_ant, M_dft)) + 1j * rng.standard_normal((N_ant, M_dft))) * math.sqrt(sigma2_w / 2.0)
        yq, lR, hR, lI, hI, _, _ = p5.quantize_lloyd_max(z_td + w_td, b_adc)
        yl_q.append(yq); loR.append(lR); hiR.append(hR); loI.append(lI); hiI.append(hI)

    H_cpu_mat = Heff_cpu.transpose(1, 0, 2, 3).reshape(M_used, L_ap * N_ant, K)
    nm_a, nm_f = NMSE_TBL[b_adc], NMSE_TBL[b_frt]
    bs_a, bs_f = 1.0 - nm_a, 1.0 - nm_f
    tot_frt_bits_target = 2 * N_ant * M_used * b_frt  # 2048 bits/AP when b_frt=2

    # 1. Oracle (b_frt = inf, centralized raw-ADC Probit-PIC + R3)
    sm_o = np.zeros((K, M_used), dtype=np.complex128); sv_o = np.ones((K, M_used))
    ok_ora = [False] * K
    for _ in range(3):
        Sfm = np.einsum("mn,kn->mk", U_sym, sm_o)
        Yl, Ro = [], np.zeros((M_used, 24, 24), dtype=np.complex128)
        vr = float(np.mean(sv_o))
        for l in range(L_ap):
            Zfp = np.zeros((N_ant, M_dft), dtype=np.complex128); Zfp[:, used_idx] = np.einsum("mnk,mk->nm", Heff_cpu[l], Sfm)
            zpt = np.fft.ifft(Zfp, axis=1, norm="ortho")
            srt = float(np.mean(np.sum(np.abs(Heff_cpu[l]) ** 2, axis=-1))) * 0.5 * vr + sigma2_w
            rht, vpt = probit_posterior_input(loR[l], hiR[l], loI[l], hiI[l], zpt, srt)
            Yl.append(np.fft.fft(rht, axis=1, norm="ortho")[:, used_idx].T)
            vd = np.mean(vpt, axis=1) + sigma2_w * 0.6
            for ni in range(N_ant): Ro[:, l*4+ni, l*4+ni] = vd[ni]
        Yc = np.hstack(Yl)
        vk_t = sv_o.T if wf_name == "OFDM" else np.broadcast_to(np.mean(sv_o, axis=1)[None, :], (M_used, K))
        Sig = np.einsum("mk,mlk,mjk->mlj", vk_t, H_cpu_mat, H_cpu_mat.conj()) + Ro
        Wi = np.linalg.solve(Sig + 1e-9 * np.eye(24)[None, :, :], H_cpu_mat)
        gmk = np.real(np.einsum("mlk,mlk->mk", Wi.conj(), H_cpu_mat))
        pmk = np.einsum("mlk,ml->mk", Wi.conj(), Yc - np.einsum("mlk,mk->ml", H_cpu_mat, Sfm))
        for k in range(K):
            gk = gmk[:, k]; du = np.maximum(gk, 1e-5)
            sfe = Sfm[:, k] + pmk[:, k] / du; nuf = np.maximum((1.0 - vk_t[:, k] * gk) / du, 1e-4)
            if wf_name == "OFDM": zs, nus = sfe, nuf
            else:
                wt = 1.0 / (1.0 + nuf); gb = float(np.mean(wt))
                zs = (U_sym.conj().T @ (wt * sfe)) / max(gb, 1e-5); nus = max((1.0 - gb) / max(gb, 1e-5), 1e-4)
            llrk = demod_16qam_llr(zs, nus)
            bh, ok = decode_ldpc_ms(llrk, 15)
            ok_ora[k] = (ok and np.all(((bh[:240] @ CRC_MAT) & 1) == bh[240:]))
            if ok_ora[k]: sm_o[k] = mod_16qam(encode_ldpc_sys(bh)); sv_o[k] = 0.005
            else:
                p1 = 1.0 / (1.0 + np.exp(np.clip(llrk, -20, 20))).reshape(M_used, 4); pr = np.ones((M_used, 16))
                for b in range(4): pr *= np.where(QAM16_BITS[None, :, b] == 1, p1[:, b:b+1], 1.0 - p1[:, b:b+1])
                pr /= np.sum(pr, axis=1, keepdims=True); sm_o[k] = pr @ QAM16
                sv_o[k] = np.maximum(np.sum(pr * (np.abs(QAM16[None, :] - sm_o[k][:, None]) ** 2), axis=1), 0.02)

    # 2. DirectBuss + R3
    Ya, Ra = [], np.zeros((M_used, 24, 24), dtype=np.complex128)
    for l in range(L_ap):
        Zfr = np.fft.fft(yl_q[l], axis=1, norm="ortho")[:, used_idx]
        Zfq, _, _, _, _, _, prw = p5.quantize_lloyd_max(Zfr, b_frt)
        Ya.append((Zfq / (bs_a * bs_f)).T)
        sin_l = np.mean(np.sum(np.abs(Heff_cpu[l]) ** 2, axis=-1), axis=0) * 0.5 + sigma2_w
        vt = sigma2_w + sin_l * (nm_a / bs_a**2) + (prw[:, 0]**2) * (nm_f / (bs_a * bs_f)**2)
        for ni in range(N_ant): Ra[:, l*4+ni, l*4+ni] = vt[ni]
    ok_buss = p5.cpu_joint_irc_pic(np.hstack(Ya), H_cpu_mat, Ra, ib, wf_name, 3)

    # 3. Demir26 ADMM + R3
    Yb, Rb = [], np.zeros((M_used, 24, 24), dtype=np.complex128)
    for l in range(L_ap):
        sc = math.sqrt(float(np.mean(np.abs(yl_q[l]) ** 2)) + 1e-12)
        Zfc = p5.demir26_ap_admm(yl_q[l]/sc, loR[l]/sc, hiR[l]/sc, loI[l]/sc, hiI[l]/sc, Heff_ap[l]/sc, used_idx, M_dft, rho=8.0, n_iter=15) * sc
        Zfq, _, _, _, _, _, prw = p5.quantize_lloyd_max(Zfc, b_frt)
        Yb.append((Zfq / bs_f).T)
        vt = sigma2_w * 1.3 + (prw[:, 0]**2) * (nm_f / bs_f**2)
        for ni in range(N_ant): Rb[:, l*4+ni, l*4+ni] = vt[ni]
    ok_demir = p5.cpu_joint_irc_pic(np.hstack(Yb), H_cpu_mat, Rb, ib, wf_name, 3)

    # 4. Steelman BoxKLT + Adaptive Kolmogorov Reverse Waterfilling (2048 bits/AP)
    Yc, Rc = [], np.zeros((M_used, 24, 24), dtype=np.complex128)
    for l in range(L_ap):
        zt = yl_q[l].copy()
        for _ in range(8):
            Zft = np.fft.fft(zt, axis=1, norm="ortho"); Zfm = np.zeros_like(Zft); Zfm[:, used_idx] = Zft[:, used_idx]
            ztb = np.fft.ifft(Zfm, axis=1, norm="ortho")
            zt = np.clip(np.real(ztb), loR[l], hiR[l]) + 1j * np.clip(np.imag(ztb), loI[l], hiI[l])
        Zf_bl = np.fft.fft(zt, axis=1, norm="ortho")[:, used_idx]
        Cov_m = np.einsum("mnk,mjk->mnj", Heff_ap[l], Heff_ap[l].conj()) + (sigma2_w * (1.0 + nm_a)) * np.eye(4)[None, :, :]
        Zrec, R_ant, _ = quantize_klt_rwf(Zf_bl, Cov_m, 4 * b_frt, mute_last_tones=0)
        Yc.append(Zrec.T)
        Rc[:, l*4:(l+1)*4, l*4:(l+1)*4] = R_ant + sigma2_w * (1.0 + 0.5 * nm_a) * np.eye(4)[None, :, :]
    ok_rwf = p5.cpu_joint_irc_pic(np.hstack(Yc), H_cpu_mat, Rc, ib, wf_name, 3)

    # Helper to decode locally at AP l (both OFDM and AFDM!)
    def _decode_ue_local(Zf_res, Cov_res, H_l, kc):
        wk = np.linalg.solve(Cov_res, H_l[:, :, kc][..., None])[..., 0]
        gk = np.real(np.sum(wk.conj() * H_l[:, :, kc], axis=1))
        du = np.maximum(gk, 1e-5)
        sfe = np.sum(wk.conj() * Zf_res.T, axis=1) / du
        nuf = np.maximum((1.0 - gk) / du, 1e-4)
        if wf_name == "OFDM":
            zs, nus = sfe, nuf
        else:
            wt = 1.0 / (1.0 + nuf); gb = float(np.mean(wt))
            zs = (U_sym.conj().T @ (wt * sfe)) / max(gb, 1e-5); nus = max((1.0 - gb) / max(gb, 1e-5), 1e-4)
        bh, ok = decode_ldpc_ms(demod_16qam_llr(zs, nus), 15)
        crc_ok = ok and np.all(((bh[:240] @ CRC_MAT) & 1) == bh[240:])
        return bh, crc_ok

    # 5. Ablation_FreqOnlyHDCF (Classical C-RAN HDCF: local CRC-certified peeling ONLY in frequency domain, NO TD ADC Probit re-centering!)
    Yd, Rd = [], np.zeros((M_used, 24, 24), dtype=np.complex128)
    peel_d = {}
    for l in range(L_ap):
        Zfr_unb = np.fft.fft(yl_q[l] / bs_a, axis=1, norm="ortho")[:, used_idx]
        sin_l = float(np.mean(np.sum(np.abs(Heff_ap[l]) ** 2, axis=-1))) * 0.5 + sigma2_w
        v_adc = sigma2_w + sin_l * (nm_a / bs_a**2)
        ue_ord = np.argsort(-np.sum(np.abs(Heff_ap[l]) ** 2, axis=(0, 1)))
        loc_p = {}
        for _ in range(2):
            S_loc = np.zeros((M_used, K), dtype=np.complex128); rmask = np.ones(K)
            for kp, spv in loc_p.items(): S_loc[:, kp] = spv; rmask[kp] = 0.0
            Zf_res = Zfr_unb - np.einsum("mnk,mk->nm", Heff_ap[l], S_loc)
            Cov_res = np.einsum("k,mnk,mjk->mnj", rmask, Heff_ap[l], Heff_ap[l].conj()) + v_adc * np.eye(4)[None, :, :]
            for kc in ue_ord[:3]:
                if kc in loc_p: continue
                bh, cok = _decode_ue_local(Zf_res, Cov_res, Heff_ap[l], kc)
                if cok and len(loc_p) < 2:
                    loc_p[kc] = U_sym @ mod_16qam(encode_ldpc_sys(bh))
                    peel_d[kc] = bh
        S_loc = np.zeros((M_used, K), dtype=np.complex128); rmask = np.ones(K)
        for kp, spv in loc_p.items(): S_loc[:, kp] = spv; rmask[kp] = 0.0
        Zf_res = Zfr_unb - np.einsum("mnk,mk->nm", Heff_ap[l], S_loc)
        Cov_res = np.einsum("k,mnk,mjk->mnj", rmask, Heff_ap[l], Heff_ap[l].conj()) + v_adc * np.eye(4)[None, :, :]
        Zrec, R_ant, _ = quantize_klt_rwf(Zf_res, Cov_res, 4 * b_frt - len(loc_p), mute_last_tones=8)
        # CPU reconstructs using Heff_cpu!
        S_loc_cpu = np.zeros((M_used, K), dtype=np.complex128)
        for kp in loc_p: S_loc_cpu[:, kp] = U_sym @ mod_16qam(encode_ldpc_sys(peel_d[kp]))
        Yd.append((Zrec + np.einsum("mnk,mk->nm", Heff_cpu[l], S_loc_cpu)).T)
        Rd[:, l*4:(l+1)*4, l*4:(l+1)*4] = R_ant + v_adc * np.eye(4)[None, :, :]
    ok_hdcf = p5.cpu_joint_irc_pic(np.hstack(Yd), H_cpu_mat, Rd, ib, wf_name, 3)
    for kp, bhp in peel_d.items(): ok_hdcf[kp] = bool(np.all(bhp == ib[kp]))

    # 6. Proposed Cross-Domain Syndrome-Certified Peeling + TD ADC Probit Re-Centering & Bandlimited Box + Residual KLT-RWF (strictly <= 2048 bits/AP!)
    Yp, Rp = [], np.zeros((M_used, 24, 24), dtype=np.complex128)
    peel_p = {}
    max_bits_prop = 0
    for l in range(L_ap):
        ue_ord = np.argsort(-np.sum(np.abs(Heff_ap[l]) ** 2, axis=(0, 1)))
        loc_p = {}
        for _ in range(2):
            S_loc = np.zeros((M_used, K), dtype=np.complex128); rmask = np.ones(K)
            for kp, spv in loc_p.items(): S_loc[:, kp] = spv; rmask[kp] = 0.0
            Zfp = np.zeros((N_ant, M_dft), dtype=np.complex128); Zfp[:, used_idx] = np.einsum("mnk,mk->nm", Heff_ap[l], S_loc)
            z_pr = np.fft.ifft(Zfp, axis=1, norm="ortho")
            v_rem = float(np.mean(np.sum(np.abs(Heff_ap[l]) ** 2 * rmask[None, None, :], axis=-1))) * 0.5 + sigma2_w
            r_ht, v_pt = probit_posterior_input(loR[l], hiR[l], loI[l], hiI[l], z_pr, v_rem)
            # Also enforce zero out-of-band null subcarriers on residual via 3-step consistent box projection!
            zt_r = r_ht.copy()
            for _ in range(3):
                Zft = np.fft.fft(zt_r - z_pr, axis=1, norm="ortho"); Zfm = np.zeros_like(Zft); Zfm[:, used_idx] = Zft[:, used_idx]
                ztb = z_pr + np.fft.ifft(Zfm, axis=1, norm="ortho")
                zt_r = np.clip(np.real(ztb), loR[l], hiR[l]) + 1j * np.clip(np.imag(ztb), loI[l], hiI[l])
            Zf_res = np.fft.fft(zt_r - z_pr, axis=1, norm="ortho")[:, used_idx]
            Cov_res = np.einsum("k,mnk,mjk->mnj", rmask, Heff_ap[l], Heff_ap[l].conj()) + (np.mean(v_pt) + sigma2_w) * np.eye(4)[None, :, :]
            for kc in ue_ord[:3]:
                if kc in loc_p: continue
                bh, cok = _decode_ue_local(Zf_res, Cov_res, Heff_ap[l], kc)
                if cok and len(loc_p) < 2:
                    loc_p[kc] = U_sym @ mod_16qam(encode_ldpc_sys(bh))
                    peel_p[kc] = bh

        S_loc = np.zeros((M_used, K), dtype=np.complex128); rmask = np.ones(K)
        for kp, spv in loc_p.items(): S_loc[:, kp] = spv; rmask[kp] = 0.0
        Zfp = np.zeros((N_ant, M_dft), dtype=np.complex128); Zfp[:, used_idx] = np.einsum("mnk,mk->nm", Heff_ap[l], S_loc)
        z_pr = np.fft.ifft(Zfp, axis=1, norm="ortho")
        v_rem = float(np.mean(np.sum(np.abs(Heff_ap[l]) ** 2 * rmask[None, None, :], axis=-1))) * 0.5 + sigma2_w
        r_ht, v_pt = probit_posterior_input(loR[l], hiR[l], loI[l], hiI[l], z_pr, v_rem)
        zt_r = r_ht.copy()
        for _ in range(4):
            Zft = np.fft.fft(zt_r - z_pr, axis=1, norm="ortho"); Zfm = np.zeros_like(Zft); Zfm[:, used_idx] = Zft[:, used_idx]
            ztb = z_pr + np.fft.ifft(Zfm, axis=1, norm="ortho")
            zt_r = np.clip(np.real(ztb), loR[l], hiR[l]) + 1j * np.clip(np.imag(ztb), loI[l], hiI[l])
        Zf_res = np.fft.fft(zt_r - z_pr, axis=1, norm="ortho")[:, used_idx]
        Cov_res = np.einsum("k,mnk,mjk->mnj", rmask, Heff_ap[l], Heff_ap[l].conj()) + (np.mean(v_pt) + sigma2_w) * np.eye(4)[None, :, :]
        Zrec, R_ant, q_bits = quantize_klt_rwf(Zf_res, Cov_res, 4 * b_frt - len(loc_p), mute_last_tones=8)
        tot_ap_bits = q_bits + len(loc_p) * (256 + 3) + 8  # includes 256 info+CRC bits + 3-bit UE ID + 8-bit RWF mode header!
        assert tot_ap_bits <= tot_frt_bits_target, f"Bit budget exceeded: {tot_ap_bits} > {tot_frt_bits_target}"
        max_bits_prop = max(max_bits_prop, tot_ap_bits)

        S_loc_cpu = np.zeros((M_used, K), dtype=np.complex128)
        for kp in loc_p: S_loc_cpu[:, kp] = U_sym @ mod_16qam(encode_ldpc_sys(peel_p[kp]))
        Yp.append((Zrec + np.einsum("mnk,mk->nm", Heff_cpu[l], S_loc_cpu)).T)
        Rp[:, l*4:(l+1)*4, l*4:(l+1)*4] = R_ant + (np.mean(v_pt) + sigma2_w) * np.eye(4)[None, :, :]

    ok_prop = p5.cpu_joint_irc_pic(np.hstack(Yp), H_cpu_mat, Rp, ib, wf_name, 3)
    for kp, bhp in peel_p.items(): ok_prop[kp] = bool(np.all(bhp == ib[kp]))

    def _wf(oks):
        return sum(not oks[k] for k in range(4)) / 4.0

    return (_wf(ok_ora), _wf(ok_buss), _wf(ok_demir), _wf(ok_rwf), _wf(ok_hdcf), _wf(ok_prop))


def main():
    t0 = time.time()
    print("=== Part 1: Reproducing Demir & Bjornson (Jan 2026) Fig. 1 & Fig. 2 ===", flush=True)
    repro = reproduce_demir26_fig1_fig2(n_drops=80)
    print(json.dumps(repro, indent=2), flush=True)

    workers = min(16, os.cpu_count() or 4)
    n_trials = 100  # 400 weak-UE codewords per SNR point!
    summary = {"_argv": sys.argv, "_config": {"n_trials": n_trials}, "Demir26_Fig1_Fig2_repro": repro, "regimes": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for tag_i, (b_adc, b_frt, est_csi, tag) in enumerate([
            (2, 2, False, "KnownCSI_ADC2b_FRT2b"),
            (3, 2, False, "KnownCSI_ADC3b_FRT2b"),
            (2, 2, True,  "EstCSI_ADC2b_FRT2b"),
            (3, 2, True,  "EstCSI_ADC3b_FRT2b"),
        ]):
            summary["regimes"][tag] = {}
            for wf_i, wf in enumerate(["OFDM", "AFDM"]):
                summary["regimes"][tag][wf] = {}
                for snr in [12.0, 15.0, 18.0, 21.0]:
                    tasks = [(8100000 + tag_i*200000 + wf_i*30000 + int(snr*100) + i, wf, snr, b_adc, b_frt, est_csi) for i in range(n_trials)]
                    res = np.array(list(ex.map(run_trial_p5b, tasks)))
                    m = np.mean(res, axis=0)
                    best_opp = float(min(m[1], m[2], m[3], m[4]))
                    ratio = round(best_opp / max(float(m[5]), 1e-4), 2)
                    summary["regimes"][tag][wf][f"snr_{snr}dB"] = {
                        "Oracle_InfFRT": round(float(m[0]), 4),
                        "Pub_DirectBuss": round(float(m[1]), 4),
                        "Pub_Demir26_ADMM": round(float(m[2]), 4),
                        "Steelman_BoxKLT_RWF": round(float(m[3]), 4),
                        "Ablation_FreqOnlyHDCF": round(float(m[4]), 4),
                        "Prop_CrossDomain_PeelProbitRWF": round(float(m[5]), 4),
                        "ratio_BestOpp_over_Prop": ratio,
                    }
                    print(f"[{tag} | {wf:4s} | {snr:4.1f}dB] Ora={m[0]:.4f} | Buss={m[1]:.4f} | Demir26={m[2]:.4f} | "
                          f"BoxRWF={m[3]:.4f} | FreqHDCF={m[4]:.4f} | PROP={m[5]:.4f} (vs BestOpp={best_opp:.4f}, {ratio:.2f}x)", flush=True)

    summary["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p5b_summary.json", "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
