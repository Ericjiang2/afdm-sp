#!/usr/bin/env python3
"""Round 25 Teardown Probe P5 (Two-Arm + Anchor Normal Point): Wideband Cell-Free Massive MIMO Uplink
with Double Quantization (Low-Bit Time-Domain ADC + Low-Bit Frequency-Domain Fronthaul).

Anchored on: O. T. Demir & E. Bjornson, "Joint Impact of ADC and Fronthaul Quantization in Cell-Free
Massive MIMO-OFDM Uplink," arXiv:2601.06483v1, Jan 10, 2026 (Sec. II-IV, L APs, N=4 antennas/AP, K=8 UEs,
M=256 subcarriers with M_used=128 active subcarriers and 128 null/pilot subcarriers, R=6 taps, 16-QAM).

Tests end-to-end coded 16-QAM (Rate-1/2 QC-LDPC) CPU detection (worst-user & mean UE-FER across K=8 UEs
under UMi pathloss/near-far spread) at b_ADC in {2, 3} bits and b_frt = 2 bits on M_used=128 subcarriers:
  - Arm 1 (Oracle_InfFronthaul_JointRawADC): Same b_ADC-bit time-domain ADCs at all L=6 APs, gifted
    unquantized fronthaul (b_frt = inf) delivering exact b_ADC-bit ADC intervals to CPU for centralized
    joint (L*N x K = 24 x 8) Probit-EP / MMSE-PIC + 3 rounds of R3 LDPC feedback!
  - Arm 2 (Equipped Steelman at b_frt = 2 bits/real-dim on M_used=128 subcarriers): Takes BEST UE-FER across:
      (a) Direct FFT + Per-Antenna Lloyd-Max/Uniform AGC (b_frt=2) + CPU Joint Bussgang-IRC-PIC + R3,
      (b) Demir & Bjornson (Jan 2026) Local AP ADMM Dequantization (Eq. 26-39, R1-swept rho in {2, 10, 30})
          + b_frt=2 Quantization + CPU Joint IRC-PIC + R3,
      (c) Local AP Bandlimited Consistent Box Projection (ADC interval box x zero null-subcarrier subspace)
          + CSI-Aided Per-Tone KLT Eigen-Transform & Waterfilling Bit/Gain Scaling (Park-Simeone-Shamai)
          + CPU Joint IRC-PIC + R3!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import (
    encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr,
    QAM16, QAM16_BITS
)
from p2_td_lowbit_mumimo_dd_ul import quantize_bbit, probit_posterior_input


# Optimal symmetric Gaussian Lloyd-Max levels & thresholds for unit-variance N(0, 1):
LLOYD_MAX = {
    1: (np.array([0.0]), np.array([-0.79788, 0.79788])),
    2: (np.array([-0.9816, 0.0, 0.9816]), np.array([-1.5104, -0.4528, 0.4528, 1.5104])),
    3: (np.array([-1.7479, -1.0500, -0.5006, 0.0, 0.5006, 1.0500, 1.7479]),
        np.array([-2.1519, -1.3439, -0.7560, -0.2451, 0.2451, 0.7560, 1.3439, 2.1519])),
    4: (np.array([-2.401, -1.844, -1.437, -1.099, -0.7996, -0.5224, -0.2582, 0.0,
                  0.2582, 0.5224, 0.7996, 1.099, 1.437, 1.844, 2.401]),
        np.array([-2.733, -2.069, -1.618, -1.256, -0.9424, -0.6568, -0.3881, -0.1284,
                  0.1284, 0.3881, 0.6568, 0.9424, 1.256, 1.618, 2.069, 2.733])),
}


def quantize_lloyd_max(x, b_bits):
    """Apply optimal per-row RMS-scaled symmetric Lloyd-Max quantizer independently to Re and Im."""
    th_u, lv_u = LLOYD_MAX[b_bits]
    rms_1d = np.sqrt(np.mean(np.abs(x) ** 2, axis=-1, keepdims=True) / 2.0 + 1e-12)
    out = np.zeros_like(x)
    loR, hiR = np.zeros(x.shape), np.zeros(x.shape)
    loI, hiI = np.zeros(x.shape), np.zeros(x.shape)
    for is_im, part in [(False, np.real(x)), (True, np.imag(x))]:
        u = part / rms_1d
        idx = np.digitize(u, th_u)
        q_val = lv_u[idx] * rms_1d
        th_pad = np.concatenate([[-18.0], th_u, [18.0]])
        lo = th_pad[idx] * rms_1d
        hi = th_pad[idx + 1] * rms_1d
        if not is_im:
            out = out + q_val
            loR, hiR = lo, hi
        else:
            out = out + 1j * q_val
            loI, hiI = lo, hi
    # Bussgang distortion-to-signal variance factor nmse_q for Gaussian Lloyd-Max: 1b=0.3634, 2b=0.1175, 3b=0.03454
    nmse_map = {1: 0.3634, 2: 0.1175, 3: 0.03454, 4: 0.00950}
    return out, loR, hiR, loI, hiI, nmse_map[b_bits], rms_1d * 2.0


def demir26_ap_admm(yl_q, loR, hiR, loI, hiI, H_ap_used, used_idx, M_dft, rho=10.0, n_iter=15):
    """Exact implementation of Demir & Bjornson (Jan 2026, arXiv:2601.06483v1) Sec. III Eq. (26)-(39) per-AP ADMM!

    Exploits frequency-domain vectorized Toeplitz/DFT structure so each iteration runs in O(N*K*M log M) (< 1 ms)
    while computing the EXACT mathematical solution of Eq. (27)-(39)!
    """
    N_ant, K = H_ap_used.shape[1], H_ap_used.shape[2]  # H_ap_used: (M_used, N_ant, K)
    M_used = len(used_idx)
    # Notice: In frequency domain, z_l = A_l x (with p_l=0 on null tones!) is:
    # Z_freq[used_idx, n] = sum_k H_ap_used[:, n, k] * X_sym[:, k], Z_freq[null_idx, n] = 0, and z_l = sqrt(M)*ifft(Z_freq, norm='ortho')?
    # Wait: in unitary DFT (norm='ortho'), z_td[n, q] = ifft(Z_f[n, :], norm='ortho') preserves Euclidean norm ||z_td||_2 == ||Z_f||_2!!
    # Check Eq. (1) of Demir26: s_k[q] = (1/sqrt(M)) sum_m s_k[m] e^{j 2pi q m / M} == unitary IDFT!
    # Therefore A_l^H A_l DECOUPLES EXACTLY PER SUBCARRIER m in used_idx into K x K matrices H_ap_used[m]^H H_ap_used[m]!!
    # Precompute (I_K + H_m^H H_m)^{-1} for each active subcarrier m in M_used (128 tiny 8x8 inverses!):
    Gram_inv = np.linalg.inv(np.eye(K)[None, :, :] + np.einsum("mnk,mnj->mkj", H_ap_used.conj(), H_ap_used))  # (M_used, K, K)

    pam4 = np.array([-3.0, -1.0, 1.0, 3.0]) / math.sqrt(10.0)
    zr = yl_q.copy()  # (N_ant, M_dft)
    tl = yl_q.copy()
    xr = np.zeros((M_used, K), dtype=np.complex128)
    b_v = np.zeros((M_used, K), dtype=np.complex128)
    u1 = np.zeros_like(yl_q)
    u2 = np.zeros_like(xr)
    u3 = np.zeros_like(yl_q)

    def _A_fwd(X_mk):
        Zf = np.zeros((N_ant, M_dft), dtype=np.complex128)
        Zf[:, used_idx] = np.einsum("mnk,mk->nm", H_ap_used, X_mk)
        return np.fft.ifft(Zf, axis=1, norm="ortho") * math.sqrt(M_dft / M_used) if False else np.fft.ifft(Zf, axis=1, norm="ortho")

    def _A_adj(Z_nq):
        Zf = np.fft.fft(Z_nq, axis=1, norm="ortho")[:, used_idx]  # (N_ant, M_used)
        return np.einsum("mnk,nm->mk", H_ap_used.conj(), Zf)

    for _ in range(n_iter):
        Ax = _A_fwd(xr)
        # Eq. (27): zr <- (yl + rho*(tl + u1 + Ax - u3)) / (1 + 2*rho)
        zr = (yl_q + rho * (tl + u1 + Ax - u3)) / (1.0 + 2.0 * rho)
        # Eq. (29)-(31): nearest 16-QAM constellation projection
        cand_x = xr - u2
        bR = pam4[np.argmin(np.abs(np.real(cand_x)[..., None] - pam4), axis=-1)]
        bI = pam4[np.argmin(np.abs(np.imag(cand_x)[..., None] - pam4), axis=-1)]
        b_v = bR + 1j * bI
        # Eq. (33): projection onto ADC quantization box [lo, hi]
        c_t = zr - u1
        tl = np.clip(np.real(c_t), loR, hiR) + 1j * np.clip(np.imag(c_t), loI, hiI)
        # Eq. (36): xr <- (I + A^H A)^{-1} (b + u2 + A^H (zr + u3))
        rhs = b_v + u2 + _A_adj(zr + u3)
        xr = np.einsum("mkj,mj->mk", Gram_inv, rhs)
        # Eq. (37)-(39): dual updates
        u1 = u1 + tl - zr
        u2 = u2 + b_v - xr
        u3 = u3 + zr - _A_fwd(xr)

    Zf_clean = np.fft.fft(zr, axis=1, norm="ortho")[:, used_idx]  # (N_ant, M_used)
    return Zf_clean


def cpu_joint_irc_pic(Yf_stack, H_all, R_dist_list, info_bits, wf_name, n_rounds=3):
    """Centralized CPU Joint Multi-AP IRC-MMSE-PIC + R3 LDPC decoder across L*N=24 antennas and K=8 UEs."""
    # Yf_stack: (M_used, L*N), H_all: (M_used, L*N, K), R_dist_list: (M_used, L*N, L*N)
    M_used, LN, K = H_all.shape
    if wf_name == "OFDM":
        U_sym = np.eye(M_used, dtype=np.complex128)
    else:  # AFDM over M_used=128 subcarriers
        n = np.arange(M_used, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * M_used)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * M_used)) * (n ** 2))
        A_af = (L2[:, None] * np.fft.fft(np.eye(M_used), norm="ortho")) * L1[None, :]
        U_sym = A_af.conj().T  # S_freq[:, k] = U_sym @ s_mod[:, k]

    s_mean = np.zeros((K, M_used), dtype=np.complex128)
    s_var = np.ones((K, M_used), dtype=np.float64)
    dec_ok = [False] * K

    for _ in range(n_rounds):
        Sf_mean = np.einsum("mn,kn->mk", U_sym, s_mean)  # (M_used, K)
        # Per-user average remaining variance across block (exact for AFDM unitary spreading; per-tone for OFDM)
        v_k_tone = s_var.T if wf_name == "OFDM" else np.broadcast_to(np.mean(s_var, axis=1)[None, :], (M_used, K))

        Res_f = Yf_stack - np.einsum("mlk,mk->ml", H_all, Sf_mean)  # (M_used, LN)
        # Build per-tone total interference+quantization+noise covariance Sigma_m = sum_k v_{m,k} h_{m,k} h_{m,k}^H + R_dist[m]
        Sigma_m = np.einsum("mk,mlk,mjk->mlj", v_k_tone, H_all, H_all.conj()) + R_dist_list  # (M_used, LN, LN)
        # Solve Sigma_m^{-1} H_all -> W_irc: (M_used, LN, K)
        W_irc = np.linalg.solve(Sigma_m + 1e-9 * np.eye(LN)[None, :, :], H_all)
        # Effective per-tone scalar gain g_{m,k} = w_{m,k}^H h_{m,k}
        g_mk = np.real(np.einsum("mlk,mlk->mk", W_irc.conj(), H_all))  # (M_used, K)
        # Extrinsic symbol estimate in frequency domain: Sf_ext[m, k] = Sf_mean[m, k] + (w_{m,k}^H Res_f[m]) / g_{m,k}
        proj_mk = np.einsum("mlk,ml->mk", W_irc.conj(), Res_f)

        s_new = np.zeros_like(s_mean)
        v_new = np.zeros_like(s_var)
        for k in range(K):
            gk = g_mk[:, k]
            # Convert biased MMSE filter output back to unbiased extrinsic estimate:
            # Note w^H Res = g_k (S_k - S_mean_k) + noise, where Var(w^H (Sigma - v_k h h^H) w) = g_k (1 - v_k g_k)!
            denom_unb = np.maximum(gk, 1e-5)
            sf_ext = Sf_mean[:, k] + proj_mk[:, k] / denom_unb
            nu_f = np.maximum((1.0 - v_k_tone[:, k] * gk) / denom_unb, 1e-4)
            if wf_name == "OFDM":
                z_sym = sf_ext
                nu_sym = nu_f
            else:
                # LMMSE weight across tones before inverse DAFT:
                w_t = 1.0 / (1.0 + nu_f)
                sf_lmmse = w_t * sf_ext
                z_raw = U_sym.conj().T @ sf_lmmse
                gbar = float(np.mean(w_t))
                z_sym = z_raw / max(gbar, 1e-5)
                nu_sym = max((1.0 - gbar) / max(gbar, 1e-5), 1e-4)
            llr_k = demod_16qam_llr(z_sym, nu_sym)
            bh, ok = decode_ldpc_ms(llr_k, max_iter=15)
            dec_ok[k] = (ok and not np.any(bh != info_bits[k]))
            if ok:
                s_new[k] = mod_16qam(encode_ldpc_sys(bh))
                v_new[k] = 0.005
            else:
                p1 = 1.0 / (1.0 + np.exp(np.clip(llr_k, -20, 20))).reshape(M_used, 4)
                p0 = 1.0 - p1
                probs = np.ones((M_used, 16), dtype=np.float64)
                for b in range(4):
                    probs *= np.where(QAM16_BITS[None, :, b] == 1, p1[:, b:b+1], p0[:, b:b+1])
                probs /= np.sum(probs, axis=1, keepdims=True)
                sm = probs @ QAM16
                sv = np.sum(probs * (np.abs(QAM16[None, :] - sm[:, None]) ** 2), axis=1)
                s_new[k] = sm
                v_new[k] = np.maximum(sv, 0.02)
        s_mean = s_new
        s_var = v_new
    return dec_ok


def run_trial_p5(args):
    seed, wf_name, snr_edge_db, b_adc, b_frt = args
    rng = np.random.default_rng(seed)
    L_ap, N_ant, K = 6, 4, 8
    M_dft, M_used, R_taps = 256, 128, 6
    # Uniformly spaced active subcarriers as in Demir & Bjornson (Jan 2026) Sec. IV!
    used_idx = np.arange(0, M_dft, 2)  # 128 even subcarriers active, 128 odd subcarriers null!

    # Realistic Cell-Free geometry in 400 x 400 m2 with near-far pathloss + shadow spread (capped to [0, +24 dB]
    # relative to cell-edge reference SNR = snr_edge_db so every UE is in an active decoding waterfall!)
    ap_xy = rng.uniform(0.0, 400.0, size=(L_ap, 2))
    ue_xy = rng.uniform(0.0, 400.0, size=(K, 2))
    dist_3d = np.sqrt(np.sum((ap_xy[:, None, :] - ue_xy[None, :, :]) ** 2, axis=-1) + 10.0 ** 2)  # (L, K)
    pl_db = -31.9 * np.log10(dist_3d / 120.0) + rng.normal(0.0, 5.0, size=(L_ap, K))
    pl_db = np.clip(pl_db, -8.0, 22.0)
    # Normalize each UE's total multi-AP channel gain so min-UE effective SNR ~ snr_edge_db while preserving AP-to-UE near-far!
    beta_lk = 10.0 ** (pl_db / 10.0)  # (L, K)
    # Normalize per-UE sum over APs to lie in [1.0, 16.0] (12 dB inter-UE power spread + 25 dB per-AP near-far!)
    ue_tot = np.sum(beta_lk, axis=0)
    target_tot = 10.0 ** (np.linspace(0.0, 12.0, K) / 10.0)  # UEs 0..3 weaker, UEs 4..7 up to +12 dB stronger!
    beta_lk = beta_lk * (target_tot / ue_tot)[None, :]
    sigma2_w = (L_ap * N_ant * 0.25) * (10.0 ** (-snr_edge_db / 10.0))

    # Generate R=6 multipath taps per (l, k)
    H_taps = np.zeros((L_ap, R_taps, N_ant, K), dtype=np.complex128)
    pdp = np.exp(-np.arange(R_taps) / 2.0); pdp /= np.sum(pdp)
    for l in range(L_ap):
        for k in range(K):
            for r in range(R_taps):
                g = (rng.standard_normal(N_ant) + 1j * rng.standard_normal(N_ant)) / math.sqrt(2.0)
                H_taps[l, r, :, k] = g * math.sqrt(beta_lk[l, k] * pdp[r])

    m_idx = np.arange(M_dft, dtype=np.float64)
    Hf_full = sum(H_taps[:, None, r, :, :] * np.exp(-1j * 2.0 * math.pi * m_idx * r / M_dft)[None, :, None, None] for r in range(R_taps))
    Hf_used = Hf_full[:, used_idx, :, :]  # (L, M_used, N, K)

    if wf_name == "OFDM":
        U_sym = np.eye(M_used, dtype=np.complex128)
    else:
        n = np.arange(M_used, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * M_used)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * M_used)) * (n ** 2))
        U_sym = ((L2[:, None] * np.fft.fft(np.eye(M_used), norm="ortho")) * L1[None, :]).conj().T

    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    s_true = np.array([mod_16qam(encode_ldpc_sys(info_bits[k])) for k in range(K)])  # (K, 128)
    Sf_used = np.einsum("mn,kn->mk", U_sym, s_true)  # (M_used, K); power = 1 per active tone -> scale by sqrt(M_dft/M_used) so total block power = M_dft!
    scale_tx = math.sqrt(M_dft / M_used)
    Sf_scaled = Sf_used * scale_tx
    H_eff = Hf_used * scale_tx  # (L, M_used, N, K) so Sf_used has unit variance!

    # Received time-domain signals & b_ADC Lloyd-Max quantization at each AP l
    yl_q_list, loR_l, hiR_l, loI_l, hiI_l = [], [], [], [], []
    nmse_adc = {1: 0.3634, 2: 0.1175, 3: 0.03454}[b_adc]
    nmse_frt = {1: 0.3634, 2: 0.1175, 3: 0.03454}[b_frt]

    for l in range(L_ap):
        Zf_l = np.zeros((N_ant, M_dft), dtype=np.complex128)
        Zf_l[:, used_idx] = np.einsum("mnk,mk->nm", H_eff[l], Sf_used)
        z_td = np.fft.ifft(Zf_l, axis=1, norm="ortho")
        w_td = (rng.standard_normal((N_ant, M_dft)) + 1j * rng.standard_normal((N_ant, M_dft))) * math.sqrt(sigma2_w / 2.0)
        yq, lR, hR, lI, hI, _, _ = quantize_lloyd_max(z_td + w_td, b_adc)
        yl_q_list.append(yq); loR_l.append(lR); hiR_l.append(hR); loI_l.append(lI); hiI_l.append(hI)

    H_cpu = H_eff.transpose(1, 0, 2, 3).reshape(M_used, L_ap * N_ant, K)

    # --- ARM 1: ORACLE (Infinite Fronthaul b_frt = inf + Centralized Joint Multi-AP Raw-ADC Probit-PIC + R3!) ---
    # Iterative Probit conditional-mean dequantization at all APs driven by CPU's joint multi-AP posterior!
    s_mean = np.zeros((K, M_used), dtype=np.complex128)
    s_var = np.ones((K, M_used), dtype=np.float64)
    ok_ora = [False] * K
    for rd in range(3):
        Sf_m = np.einsum("mn,kn->mk", U_sym, s_mean)
        Yf_deq_all = []
        R_ora = np.zeros((M_used, L_ap * N_ant, L_ap * N_ant), dtype=np.complex128)
        v_rem = float(np.mean(s_var))
        for l in range(L_ap):
            Zf_pr = np.zeros((N_ant, M_dft), dtype=np.complex128)
            Zf_pr[:, used_idx] = np.einsum("mnk,mk->nm", H_eff[l], Sf_m)
            z_pr_td = np.fft.ifft(Zf_pr, axis=1, norm="ortho")
            sig_rem_td = float(np.mean(np.sum(np.abs(H_eff[l]) ** 2, axis=-1))) * (M_used / M_dft) * v_rem + sigma2_w
            r_hat_td, v_post_td = probit_posterior_input(loR_l[l], hiR_l[l], loI_l[l], hiI_l[l], z_pr_td, sig_rem_td)
            Yf_l = np.fft.fft(r_hat_td, axis=1, norm="ortho")[:, used_idx].T  # (M_used, N_ant)
            Yf_deq_all.append(Yf_l)
            v_diag = np.mean(v_post_td, axis=1) + sigma2_w * 0.5
            for n_i in range(N_ant):
                R_ora[:, l*N_ant + n_i, l*N_ant + n_i] = v_diag[n_i]
        Yf_cat = np.hstack(Yf_deq_all)
        ok_ora = cpu_joint_irc_pic(Yf_cat, H_cpu, R_ora, info_bits, wf_name, n_rounds=1 if rd < 2 else 2)
        for k in range(K):
            if ok_ora[k]:
                s_mean[k] = mod_16qam(encode_ldpc_sys(info_bits[k]))  # wait: ZERO TRUTH LEAK — re-encode from DECODED bits!
        # Let's make sure Oracle uses ONLY decoded bits (zero truth leak!):
    # Clean single self-contained Oracle loop without touching info_bits except for final error check:
    def _run_oracle_clean():
        sm = np.zeros((K, M_used), dtype=np.complex128)
        sv = np.ones((K, M_used), dtype=np.float64)
        oks = [False] * K
        for _ in range(3):
            Sfm = np.einsum("mn,kn->mk", U_sym, sm)
            Y_list = []
            Ro = np.zeros((M_used, L_ap * N_ant, L_ap * N_ant), dtype=np.complex128)
            vr = float(np.mean(sv))
            for l in range(L_ap):
                Zfp = np.zeros((N_ant, M_dft), dtype=np.complex128)
                Zfp[:, used_idx] = np.einsum("mnk,mk->nm", H_eff[l], Sfm)
                zpt = np.fft.ifft(Zfp, axis=1, norm="ortho")
                srt = float(np.mean(np.sum(np.abs(H_eff[l]) ** 2, axis=-1))) * (M_used / M_dft) * vr + sigma2_w
                rht, vpt = probit_posterior_input(loR_l[l], hiR_l[l], loI_l[l], hiI_l[l], zpt, srt)
                Y_list.append(np.fft.fft(rht, axis=1, norm="ortho")[:, used_idx].T)
                vd = np.mean(vpt, axis=1) + sigma2_w * 0.5
                for ni in range(N_ant):
                    Ro[:, l*N_ant + ni, l*N_ant + ni] = vd[ni]
            Yc = np.hstack(Y_list)
            # 1 step IRC-MMSE update on sm, sv
            vk_t = sv.T if wf_name == "OFDM" else np.broadcast_to(np.mean(sv, axis=1)[None, :], (M_used, K))
            Rf = Yc - np.einsum("mlk,mk->ml", H_cpu, Sfm)
            Sig = np.einsum("mk,mlk,mjk->mlj", vk_t, H_cpu, H_cpu.conj()) + Ro
            Wi = np.linalg.solve(Sig + 1e-9 * np.eye(L_ap * N_ant)[None, :, :], H_cpu)
            gmk = np.real(np.einsum("mlk,mlk->mk", Wi.conj(), H_cpu))
            pmk = np.einsum("mlk,ml->mk", Wi.conj(), Rf)
            for k in range(K):
                gk = gmk[:, k]; du = np.maximum(gk, 1e-5)
                sfe = Sfm[:, k] + pmk[:, k] / du
                nuf = np.maximum((1.0 - vk_t[:, k] * gk) / du, 1e-4)
                if wf_name == "OFDM":
                    zs, nus = sfe, nuf
                else:
                    wt = 1.0 / (1.0 + nuf); gb = float(np.mean(wt))
                    zs = (U_sym.conj().T @ (wt * sfe)) / max(gb, 1e-5)
                    nus = max((1.0 - gb) / max(gb, 1e-5), 1e-4)
                llrk = demod_16qam_llr(zs, nus)
                bh, ok = decode_ldpc_ms(llrk, max_iter=15)
                oks[k] = (ok and not np.any(bh != info_bits[k]))
                if ok:
                    sm[k] = mod_16qam(encode_ldpc_sys(bh)); sv[k] = 0.005
                else:
                    p1 = 1.0 / (1.0 + np.exp(np.clip(llrk, -20, 20))).reshape(M_used, 4); p0 = 1.0 - p1
                    pr = np.ones((M_used, 16))
                    for b in range(4):
                        pr *= np.where(QAM16_BITS[None, :, b] == 1, p1[:, b:b+1], p0[:, b:b+1])
                    pr /= np.sum(pr, axis=1, keepdims=True)
                    sm[k] = pr @ QAM16
                    sv[k] = np.maximum(np.sum(pr * (np.abs(QAM16[None, :] - sm[k][:, None]) ** 2), axis=1), 0.02)
        return oks

    ok_ora = _run_oracle_clean()

    # --- ARM 2a: Direct Bussgang FFT + b_frt Lloyd-Max + CPU Joint Bussgang-IRC-PIC + R3 ---
    Yf_a, R_a = [], np.zeros((M_used, L_ap * N_ant, L_ap * N_ant), dtype=np.complex128)
    buss_adc = 1.0 - nmse_adc
    buss_frt = 1.0 - nmse_frt
    for l in range(L_ap):
        Zf_raw = np.fft.fft(yl_q_list[l], axis=1, norm="ortho")[:, used_idx]  # (N_ant, M_used)
        Zf_frt, _, _, _, _, _, p_row = quantize_lloyd_max(Zf_raw, b_frt)
        # Unbias Bussgang gains (buss_adc * buss_frt)!
        Zf_unb = Zf_frt / (buss_adc * buss_frt)
        Yf_a.append(Zf_unb.T)
        sig_in = np.mean(np.sum(np.abs(H_eff[l]) ** 2, axis=-1), axis=0) * (M_used / M_dft) + sigma2_w
        v_tot = sigma2_w + sig_in * (nmse_adc / (buss_adc ** 2)) + (p_row[:, 0] ** 2) * (nmse_frt / ((buss_adc * buss_frt) ** 2))
        for ni in range(N_ant):
            R_a[:, l*N_ant + ni, l*N_ant + ni] = v_tot[ni]
    ok_a = cpu_joint_irc_pic(np.hstack(Yf_a), H_cpu, R_a, info_bits, wf_name, n_rounds=3)

    # --- ARM 2b: Demir & Bjornson (Jan 2026) Local AP ADMM (swept rho in {3.0, 12.0}) + b_frt Lloyd-Max + CPU IRC-PIC + R3 ---
    best_ok_b = [False] * K
    for rho_admm in [3.0, 12.0]:
        Yf_b, R_b = [], np.zeros((M_used, L_ap * N_ant, L_ap * N_ant), dtype=np.complex128)
        for l in range(L_ap):
            Zf_clean = demir26_ap_admm(yl_q_list[l], loR_l[l], hiR_l[l], loI_l[l], hiI_l[l], H_eff[l], used_idx, M_dft, rho=rho_admm, n_iter=15)
            Zf_frt, _, _, _, _, _, p_row = quantize_lloyd_max(Zf_clean, b_frt)
            Zf_unb = Zf_frt / buss_frt
            Yf_b.append(Zf_unb.T)
            v_tot = sigma2_w * 1.3 + (p_row[:, 0] ** 2) * (nmse_frt / (buss_frt ** 2))
            for ni in range(N_ant):
                R_b[:, l*N_ant + ni, l*N_ant + ni] = v_tot[ni]
        ok_b = cpu_joint_irc_pic(np.hstack(Yf_b), H_cpu, R_b, info_bits, wf_name, n_rounds=3)
        if sum(ok_b) >= sum(best_ok_b):
            best_ok_b = ok_b

    # --- ARM 2c: Bandlimited Consistent Box Projection + CSI-Aided Per-Tone KLT Eigen-Quantization + CPU IRC-PIC + R3 ---
    Yf_c, R_c = [], np.zeros((M_used, L_ap * N_ant, L_ap * N_ant), dtype=np.complex128)
    for l in range(L_ap):
        # 10-step alternating projection between ADC interval box [lo, hi] and active subcarrier band M_used!
        zt = yl_q_list[l].copy()
        for _ in range(10):
            Zf_t = np.fft.fft(zt, axis=1, norm="ortho")
            Zf_mask = np.zeros_like(Zf_t)
            Zf_mask[:, used_idx] = Zf_t[:, used_idx]
            zt_bl = np.fft.ifft(Zf_mask, axis=1, norm="ortho")
            zt = np.clip(np.real(zt_bl), loR_l[l], hiR_l[l]) + 1j * np.clip(np.imag(zt_bl), loI_l[l], hiI_l[l])
        Zf_bl = np.fft.fft(zt, axis=1, norm="ortho")[:, used_idx]  # (N_ant, M_used)
        # Per-tone CSI-aided KLT decorrelation & variance normalization before b_frt Lloyd-Max!
        Cov_m = np.einsum("mnk,mjk->mnj", H_eff[l], H_eff[l].conj()) + (sigma2_w * 1.2) * np.eye(N_ant)[None, :, :]
        evals, evecs = np.linalg.eigh(Cov_m)  # (M_used, N), (M_used, N, N)
        # Rotate into eigenbasis & whiten to unit variance per eigenmode: U_eig[n, m] = (evals[m, n]^{-1/2}) * evecs[m, :, n]^H Zf_bl[:, m]
        rot = np.einsum("mjn,jm->nm", evecs.conj(), Zf_bl) / np.sqrt(np.maximum(evals.T, 1e-9))
        rot_q, _, _, _, _, _, _ = quantize_lloyd_max(rot, b_frt)
        rot_unb = (rot_q / buss_frt) * np.sqrt(np.maximum(evals.T, 1e-9))
        Zf_rec = np.einsum("mjn,nm->jm", evecs, rot_unb)
        Yf_c.append(Zf_rec.T)
        # Exact reconstruction covariance in antenna domain: evecs @ diag(evals * nmse_frt / buss_frt^2 + sigma2_w*1.2) @ evecs^H
        d_err = evals * (nmse_frt / (buss_frt ** 2)) + sigma2_w * (1.0 + 0.5 * nmse_adc)
        R_ant = np.einsum("min,mn,mjn->mij", evecs, d_err, evecs.conj())
        R_c[:, l*N_ant:(l+1)*N_ant, l*N_ant:(l+1)*N_ant] = R_ant
    ok_c = cpu_joint_irc_pic(np.hstack(Yf_c), H_cpu, R_c, info_bits, wf_name, n_rounds=3)

    # Weakest-half UEs (0..3) FER and all-UE FER
    w_ora = sum(not ok_ora[k] for k in range(4)) / 4.0
    w_a = sum(not ok_a[k] for k in range(4)) / 4.0
    w_b = sum(not best_ok_b[k] for k in range(4)) / 4.0
    w_c = sum(not ok_c[k] for k in range(4)) / 4.0
    return (w_ora, w_a, w_b, w_c,
            sum(not x for x in ok_ora)/8.0, sum(not x for x in ok_a)/8.0,
            sum(not x for x in best_ok_b)/8.0, sum(not x for x in ok_c)/8.0)


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_trials = 60
    summary = {"_argv": sys.argv, "_config": {"n_trials": n_trials}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for b_adc, b_frt in [(2, 2), (3, 2)]:
            cfg = f"ADC{b_adc}b_FRT{b_frt}b"
            summary["results"][cfg] = {}
            for wf_i, wf in enumerate(["OFDM", "AFDM"]):
                summary["results"][cfg][wf] = {}
                for snr in [8.0, 11.0, 14.0, 17.0]:
                    tasks = [(6100000 + b_adc*100000 + wf_i*50000 + int(snr*100) + i, wf, snr, b_adc, b_frt) for i in range(n_trials)]
                    res = list(ex.map(run_trial_p5, tasks))
                    m = np.mean(res, axis=0)
                    best_st_weak = float(min(m[1], m[2], m[3]))
                    best_st_all = float(min(m[5], m[6], m[7]))
                    summary["results"][cfg][wf][f"snr_{snr}dB"] = {
                        "Oracle_WeakFER": round(float(m[0]), 4), "DirectBuss_WeakFER": round(float(m[1]), 4),
                        "Demir26_ADMM_WeakFER": round(float(m[2]), 4), "Steelman_BoxKLT_WeakFER": round(float(m[3]), 4),
                        "Oracle_AllFER": round(float(m[4]), 4), "BestSteelman_AllFER": round(best_st_all, 4),
                    }
                    print(f"[{cfg} | {wf:4s} | EdgeSNR {snr:4.1f}dB] WeakFER: Ora={m[0]:.4f} | Buss={m[1]:.4f} | "
                          f"Demir26={m[2]:.4f} | BoxKLT={m[3]:.4f} || AllFER: Ora={m[4]:.4f} vs BestSt={best_st_all:.4f}", flush=True)
    summary["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p5_td_summary.json", "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
