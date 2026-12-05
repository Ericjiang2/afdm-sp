#!/usr/bin/env python3
"""
Round 24 Probe P10 (Free-Cut / 自由切口): High-Mobility FR2/Ka-Band 2x4 Doubly-Dispersive MIMO
under Oscillator Wiener Phase Noise + Fractional Doppler (Co-Running AFDM, DFT-s-OFDM, OFDM).

Question (GATES §3 Q1–Q3 Free-Cut True-Genie Headroom Check):
  In 2x4 MIMO high-speed vehicular / LEO feeder transmission (16-QAM / 64-QAM QC-LDPC, 12.5%
  pilot overhead, P=4 doubly-dispersive paths with fractional Doppler nu in [-1.5, +1.5] + Wiener
  phase noise linewidth 3 kHz at 60 kHz SCS -> sigma_step = 0.018 rad/sample, ~23 deg RMS drift
  over N=128!), how much gap remains between:
    1. PilotOnly_CPE (Standard pilot channel est + 1-scalar CPE correction + LMMSE)
    2. Steelman_R3_DCT_PN_Track (GATES §1 Textbook Steelman: Pilot channel est + R3 soft-symbol
       MMSE-PIC + K_dct=5 low-pass DCT/Slepian Wiener-MAP phase-noise trajectory tracker!)
    3. Oracle_TrueH_TruePN (GATES §3 Q3 Exact Channel + Exact Sample-by-Sample Phase Noise Genie!)
"""
import os
import time
import multiprocessing as mp
import numpy as np

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

N_SUB = 128
NT = 2
NR = 4


def make_gray_qam64():
    pts_1d = np.array([-7.0, -5.0, -1.0, -3.0, 7.0, 5.0, 1.0, 3.0])  # 3-bit reflected Gray: 000,001,010,011,100,101,110,111 -> wait:
    # Exact 3-bit Gray table:
    gray3 = {0: -7.0, 1: -5.0, 3: -3.0, 2: -1.0, 6: 1.0, 7: 3.0, 5: 5.0, 4: 7.0}
    syms = np.zeros(64, dtype=np.complex128)
    bits = np.zeros((64, 6), dtype=np.int32)
    for i in range(64):
        re = gray3[(i >> 3) & 7]
        im = gray3[i & 7]
        syms[i] = (re + 1j * im) / np.sqrt(42.0)
        for b in range(6):
            bits[i, b] = (i >> (5 - b)) & 1
    return syms, bits


QAM64, BITS64 = make_gray_qam64()


def build_qc_ldpc(K_info=336, N_code=672, seed=20261210):
    Z = 24
    M_code = N_code - K_info
    kb, mb = K_info // Z, M_code // Z
    H = np.zeros((M_code, N_code), dtype=np.uint8)
    rng = np.random.default_rng(seed)
    for cb in range(kb):
        rows_b = rng.choice(mb, size=3, replace=False)
        for rb in rows_b:
            sh = int(rng.integers(0, Z))
            for z in range(Z):
                H[rb * Z + z, cb * Z + ((z + sh) % Z)] = 1
    for rb in range(mb):
        for z in range(Z):
            H[rb * Z + z, (kb + rb) * Z + z] = 1
            if rb + 1 < mb:
                H[(rb + 1) * Z + z, (kb + rb) * Z + ((z + 5) % Z)] = 1
    chk_r, var_c = np.where(H == 1)
    row_edges = [np.where(chk_r == r)[0] for r in range(M_code)]
    max_deg = max(len(e) for e in row_edges)
    e_cnt = len(chk_r)
    row_mat = np.full((M_code, max_deg), e_cnt, dtype=np.int32)
    for r, edges in enumerate(row_edges):
        row_mat[r, :len(edges)] = edges
    return {"H": H, "K": K_info, "N": N_code, "M": M_code, "Z": Z, "kb": kb, "mb": mb,
            "chk_r": chk_r, "var_c": var_c, "row_mat": row_mat, "e_cnt": e_cnt, "max_deg": max_deg}


CODE = build_qc_ldpc(336, 672)  # 112 64-QAM symbols/stream -> 2 streams = 224 symbols (2 codewords/frame), 16/128 = 12.5% pilot!


def ldpc_encode(code, info_bits):
    H, K_c, M_c, Z, mb = code["H"], code["K"], code["M"], code["Z"], code["mb"]
    s = (H[:, :K_c] @ info_bits) % 2
    p = np.zeros(M_c, dtype=np.uint8)
    for rb in range(mb):
        rhs = s[rb * Z:(rb + 1) * Z].copy()
        if rb > 0:
            prev_p = p[(rb - 1) * Z:rb * Z]
            rhs ^= prev_p[(np.arange(Z) + 5) % Z]
        p[rb * Z:(rb + 1) * Z] = rhs
    return np.concatenate([info_bits, p])


def ldpc_decode(code, llr_ch, n_iter=14):
    e_cnt, var_c, row_mat, max_deg, N_c, H = (
        code["e_cnt"], code["var_c"], code["row_mat"], code["max_deg"], code["N"], code["H"]
    )
    c2v = np.zeros(e_cnt + 1, dtype=np.float64)
    llr_post = llr_ch.copy()
    valid = row_mat < e_cnt
    for _ in range(n_iter):
        v2c = np.clip(llr_post[var_c] - c2v[:e_cnt], -30.0, 30.0)
        t_pad = np.ones(e_cnt + 1, dtype=np.float64)
        t_pad[:e_cnt] = np.tanh(0.5 * v2c)
        T_row = t_pad[row_mat]
        pref = np.ones_like(T_row)
        suff = np.ones_like(T_row)
        for j in range(1, max_deg):
            pref[:, j] = pref[:, j - 1] * T_row[:, j - 1]
            suff[:, max_deg - 1 - j] = suff[:, max_deg - j] * T_row[:, max_deg - j]
        prod_excl = np.clip(pref * suff, -0.999999, 0.999999)
        new_c2v_mat = 2.0 * np.arctanh(prod_excl)
        c2v_new = np.zeros(e_cnt, dtype=np.float64)
        c2v_new[row_mat[valid]] = new_c2v_mat[valid]
        c2v[:e_cnt] = 0.85 * c2v_new + 0.15 * c2v[:e_cnt]
        llr_ext = np.bincount(var_c, weights=c2v[:e_cnt], minlength=N_c)
        llr_post = llr_ch + llr_ext
        hard = (llr_post < 0).astype(np.uint8)
        if np.all(((H @ hard) % 2) == 0):
            return hard, llr_post, True
    hard = (llr_post < 0).astype(np.uint8)
    return hard, llr_post, bool(np.all(((H @ hard) % 2) == 0))


def qam64_demap(z_eq, v_eq):
    v_s = np.maximum(v_eq, 1e-9)[:, None]
    d2 = -np.abs(z_eq[:, None] - QAM64[None, :]) ** 2 / v_s
    llrs = np.zeros((len(z_eq), 6), dtype=np.float64)
    for b in range(6):
        m0 = d2[:, BITS64[:, b] == 0]
        m1 = d2[:, BITS64[:, b] == 1]
        mx0, mx1 = np.max(m0, axis=1, keepdims=True), np.max(m1, axis=1, keepdims=True)
        l0 = np.squeeze(mx0, 1) + np.log(np.sum(np.exp(m0 - mx0), axis=1))
        l1 = np.squeeze(mx1, 1) + np.log(np.sum(np.exp(m1 - mx1), axis=1))
        llrs[:, b] = np.clip(l0 - l1, -30.0, 30.0)
    return llrs.reshape(-1)


def llr_to_soft_qam64(llr_bits):
    L = np.clip(llr_bits.reshape(-1, 6), -25.0, 25.0)
    p1 = 1.0 / (1.0 + np.exp(L))
    p0 = 1.0 - p1
    probs = np.ones((len(L), 64), dtype=np.float64)
    for b in range(6):
        probs *= np.where(BITS64[None, :, b] == 1, p1[:, b:b + 1], p0[:, b:b + 1])
    probs /= np.sum(probs, axis=1, keepdims=True)
    mean = probs @ QAM64
    var = np.maximum(np.sum(probs * (np.abs(QAM64[None, :] - mean[:, None]) ** 2), axis=1), 1e-7)
    return mean, var


def build_dct_basis(N, K_b=6):
    n = np.arange(N)
    B = np.zeros((N, K_b), dtype=np.float64)
    B[:, 0] = 1.0 / np.sqrt(N)
    for k in range(1, K_b):
        B[:, k] = np.sqrt(2.0 / N) * np.cos(np.pi * (2 * n + 1) * k / (2.0 * N))
    return B


B_DCT = build_dct_basis(N_SUB, K_b=7)
F112 = np.fft.fft(np.eye(112)) / np.sqrt(112)
n112 = np.arange(112)
A112 = np.diag(np.exp(-1j * 2 * np.pi * (1.0 / 224.0) * n112 ** 2)) @ F112 @ np.diag(
    np.exp(-1j * 2 * np.pi * (5.0 / 224.0) * n112 ** 2)
)
MODS = {"OFDM": F112.conj().T, "DFTsOFDM": np.eye(112, dtype=np.complex128), "AFDM": A112.conj().T}


def run_worker(args):
    seed, snr_list, n_frames = args
    rng = np.random.default_rng(seed)

    # Distributed 2-cluster CP-Chu pilot layout at [0..7] and [64..71] (16/128 = 12.5% overhead!):
    # Each 8-sample cluster = [2-sample CP + 6-sample Chu sequence], Tx 0 shift 0, Tx 1 shift 3 -> EXACT cond(Phi_c) = 1.000000!
    pil_idx = np.concatenate([np.arange(0, 8), np.arange(64, 72)])
    dat_idx = np.setdiff1d(np.arange(N_SUB), pil_idx)  # 112 data indices!
    q6 = np.arange(6)
    chu6 = np.exp(-1j * np.pi * (q6 ** 2) / 6.0)
    s0_6, s1_6 = chu6, np.roll(chu6, 3)
    pil_seq = [np.concatenate([s0_6[-2:], s0_6]), np.concatenate([s1_6[-2:], s1_6])]

    Phi_check = np.zeros((6, NT * 3), dtype=np.complex128)
    for t in range(NT):
        for l_p in range(3):
            Phi_check[:, t * 3 + l_p] = pil_seq[t][(np.arange(2, 8) - l_p)]
    sv_chk = np.linalg.svd(Phi_check, compute_uv=False)
    assert abs(sv_chk[0] / sv_chk[-1] - 1.0) < 1e-10, f"Pilot matrix not unitary: {sv_chk}"

    arms = []
    for wf in ["OFDM", "DFTsOFDM", "AFDM"]:
        arms.extend([f"CPE_1pass_{wf}", f"Steelman_DCT_R3_{wf}", f"Oracle_TrueH_PN_{wf}"])
    err = {a: np.zeros(len(snr_list), dtype=np.int64) for a in arms}
    tot = {a: np.zeros(len(snr_list), dtype=np.int64) for a in arms}

    sigma_pn_step = 0.022  # ~ 14.3 deg RMS phase noise drift across N=128 (strong FR2/sub-THz PN for 64-QAM!)

    for _ in range(n_frames):
        # 3-tap doubly-dispersive 4x2 MIMO channel with fractional Doppler in [-0.6, +0.6]
        pwr = np.array([0.60, 0.25, 0.15])
        H_taps = []
        for l_p in range(3):
            G_p = (rng.standard_normal((NR, NT)) + 1j * rng.standard_normal((NR, NT))) / np.sqrt(2.0) * np.sqrt(pwr[l_p] / NT)
            nu_p = rng.uniform(-0.6, 0.6)
            H_taps.append((l_p, nu_p, G_p))

        # Common Rx oscillator Wiener phase noise phi_rx[n] across the 128 samples
        phi_rx = np.cumsum(rng.normal(0.0, sigma_pn_step, size=N_SUB))
        exp_pn = np.exp(1j * phi_rx)  # (N_SUB,)

        infos = [rng.integers(0, 2, size=CODE["K"], dtype=np.uint8) for _ in range(NT)]
        S_stream = []
        for t in range(NT):
            cw = ldpc_encode(CODE, infos[t])
            idx6 = np.zeros(112, dtype=np.int32)
            for b in range(6):
                idx6 = (idx6 << 1) | cw[b::6]
            S_stream.append(QAM64[idx6])

        # Build time-domain LTV channel matrices H_time[t] of shape (NR, N_SUB, N_SUB)
        n_vec = np.arange(N_SUB)
        D_ops = []
        for (l_p, nu_p, G_p) in H_taps:
            S_l = np.roll(np.eye(N_SUB, dtype=np.complex128), l_p, axis=0)
            D_ops.append((G_p, np.diag(np.exp(1j * 2 * np.pi * nu_p * n_vec / N_SUB)) @ S_l))

        for s_i, snr_db in enumerate(snr_list):
            noise_var = 1.0 / (10.0 ** (snr_db / 10.0))
            W_n = np.sqrt(noise_var / 2.0) * (rng.standard_normal((NR, N_SUB)) + 1j * rng.standard_normal((NR, N_SUB)))

            for wf, U_mod in MODS.items():
                X_full = np.zeros((NT, N_SUB), dtype=np.complex128)
                for t in range(NT):
                    X_full[t, :8] = pil_seq[t]
                    X_full[t, 64:72] = pil_seq[t]
                    X_full[t, dat_idx] = U_mod @ S_stream[t]

                # Clean pre-PN received signal + Rx Wiener PN + AWGN
                Y_clean = np.zeros((NR, N_SUB), dtype=np.complex128)
                for (G_p, D_p) in D_ops:
                    Y_clean += G_p @ (X_full @ D_p.T)
                Y_obs = Y_clean * exp_pn[None, :] + W_n

                # --- Pilot Estimation on the 2 clean sub-windows [2..7] and [66..71] (6 rows each, zero IBI from data for l<=2!) ---
                Phi_c = np.zeros((6, NT * 3), dtype=np.complex128)
                for t in range(NT):
                    for l_p in range(3):
                        Phi_c[:, t * 3 + l_p] = pil_seq[t][(np.arange(2, 8) - l_p)]
                P_inv = np.linalg.pinv(Phi_c)  # (6, 6)
                G_c0 = Y_obs[:, 2:8] @ P_inv.T     # (NR, 6) at n ~ 4.5
                G_c1 = Y_obs[:, 66:72] @ P_inv.T   # (NR, 6) at n ~ 68.5 (separation = 64 samples = N/2!)

                # Per-tap phase evolution over N/2 = 64 samples -> composite Doppler + linear PN drift!
                nu_eff = np.zeros((NT, 3), dtype=np.float64)
                G_ref0 = np.zeros((NR, NT, 3), dtype=np.complex128)
                for t in range(NT):
                    for l_p in range(3):
                        col = t * 3 + l_p
                        dphi = np.angle(np.sum(G_c1[:, col] * np.conj(G_c0[:, col])))
                        nu_eff[t, l_p] = dphi / np.pi  # Since exp(j*2*pi*nu * 64/128) = exp(j*pi*nu)!
                        G_ref0[:, t, l_p] = G_c0[:, col] * np.exp(-1j * 2 * np.pi * nu_eff[t, l_p] * 4.5 / N_SUB)

                # Reconstruct base channel operator (without higher-order PN)
                def build_H_mat(phase_corr_vec):
                    # De-rotate Y_obs by exp(-j * phase_corr_vec) and form (NR*N_SUB, 224) linear model!
                    Y_derot = Y_obs * np.exp(-1j * phase_corr_vec)[None, :]
                    Y_sub = Y_derot.copy()
                    H_cols = []
                    for t in range(NT):
                        Ht = np.zeros((NR * N_SUB, 112), dtype=np.complex128)
                        X_pil_only = np.zeros(N_SUB, dtype=np.complex128)
                        X_pil_only[:8] = pil_seq[t]
                        X_pil_only[64:72] = pil_seq[t]
                        for l_p in range(3):
                            S_l = np.roll(np.eye(N_SUB, dtype=np.complex128), l_p, axis=0)
                            D_hat = np.diag(np.exp(1j * 2 * np.pi * nu_eff[t, l_p] * n_vec / N_SUB)) @ S_l
                            g_v = G_ref0[:, t, l_p]
                            Y_sub -= np.outer(g_v, D_hat @ X_pil_only)
                            Ht += np.kron(g_v[:, None], D_hat[:, dat_idx] @ U_mod)
                        H_cols.append(Ht)
                    return Y_sub.reshape(-1), np.hstack(H_cols)

                # 1) CPE_1pass (linear phase already absorbed in nu_eff -> phase_corr = 0)
                y_v0, H_m0 = build_H_mat(np.zeros(N_SUB))
                Gh0 = H_m0.conj().T @ H_m0
                Cov0 = np.linalg.inv(np.eye(224) + Gh0 / noise_var)
                dc0 = np.real(np.diag(Cov0))
                ve0 = 1.0 / np.maximum(1.0 / dc0 - 1.0, 1e-6)
                ze0 = (Cov0 @ ((H_m0.conj().T @ y_v0) / noise_var)) * (ve0 / dc0)

                s_soft = np.zeros(224, dtype=np.complex128)
                v_soft = np.ones(224, dtype=np.float64)
                for t in range(NT):
                    sl = slice(t * 112, (t + 1) * 112)
                    hard0, llr0, _ = ldpc_decode(CODE, qam64_demap(ze0[sl], ve0[sl]))
                    if not np.array_equal(hard0[:CODE["K"]], infos[t]):
                        err[f"CPE_1pass_{wf}"][s_i] += 1
                    tot[f"CPE_1pass_{wf}"][s_i] += 1
                    s_soft[sl], v_soft[sl] = llr_to_soft_qam64(llr0)

                # 2) Steelman_DCT_R3: 3 outer iterations of DCT-basis Gauss-Newton/MAP PN tracking + R3 soft MMSE-PIC!
                phi_hat = np.zeros(N_SUB, dtype=np.float64)
                for it in range(3):
                    # Reconstruct soft noiseless signal Y_hat_n[r, n] under base H_hat and current soft symbols s_soft
                    Y_hat = np.zeros((NR, N_SUB), dtype=np.complex128)
                    for t in range(NT):
                        x_hat_t = np.zeros(N_SUB, dtype=np.complex128)
                        x_hat_t[:8] = pil_seq[t]
                        x_hat_t[64:72] = pil_seq[t]
                        x_hat_t[dat_idx] = U_mod @ s_soft[t * 112:(t + 1) * 112]
                        for l_p in range(3):
                            S_l = np.roll(np.eye(N_SUB, dtype=np.complex128), l_p, axis=0)
                            D_hat = np.diag(np.exp(1j * 2 * np.pi * nu_eff[t, l_p] * n_vec / N_SUB)) @ S_l
                            Y_hat += np.outer(G_ref0[:, t, l_p], D_hat @ x_hat_t)
                    # Sample-by-sample phase residual across all NR=4 antennas projected onto K_b=7 DCT basis with Wiener regularization!
                    z_pn = np.sum(Y_obs * np.exp(-1j * phi_hat)[None, :] * np.conj(Y_hat), axis=0)  # (N_SUB,)
                    w_pn = np.abs(z_pn) / max(noise_var, 1e-6)
                    dphi_raw = np.angle(z_pn)
                    # Weighted ridge regression in DCT domain: (B^T diag(w) B + reg)^-1 B^T (w * dphi_raw)
                    reg_k = np.array([1e-3] + [(k ** 2) * 0.15 for k in range(1, B_DCT.shape[1])])
                    lhs = B_DCT.T @ (w_pn[:, None] * B_DCT) + np.diag(reg_k)
                    rhs = B_DCT.T @ (w_pn * dphi_raw)
                    phi_hat = phi_hat + B_DCT @ np.linalg.solve(lhs, rhs)

                    # Also perform R3 data-aided LMMSE refinement of the 6 channel tap vectors G_ref0 using pilots + soft symbols!
                    Y_der = Y_obs * np.exp(-1j * phi_hat)[None, :]
                    Reg_tap = np.zeros((N_SUB, NT * 3), dtype=np.complex128)
                    for t in range(NT):
                        xh_t = np.zeros(N_SUB, dtype=np.complex128)
                        xh_t[:8] = pil_seq[t]
                        xh_t[64:72] = pil_seq[t]
                        xh_t[dat_idx] = U_mod @ s_soft[t * 112:(t + 1) * 112]
                        for l_p in range(3):
                            S_l = np.roll(np.eye(N_SUB, dtype=np.complex128), l_p, axis=0)
                            D_hat = np.diag(np.exp(1j * 2 * np.pi * nu_eff[t, l_p] * n_vec / N_SUB)) @ S_l
                            Reg_tap[:, t * 3 + l_p] = D_hat @ xh_t
                    G_da = Y_der @ Reg_tap.conj() @ np.linalg.inv(Reg_tap.T @ Reg_tap.conj() + noise_var * np.eye(NT * 3))
                    for t in range(NT):
                        for l_p in range(3):
                            G_ref0[:, t, l_p] = G_da[:, t * 3 + l_p]

                    # Re-equalize with R3 soft MMSE-PIC after PN de-rotation & DA tap refinement!
                    y_vk, H_mk = build_H_mat(phi_hat)
                    y_res = y_vk - H_mk @ s_soft
                    Ghk = H_mk.conj().T @ H_mk
                    Preck = np.diag(1.0 / np.maximum(v_soft, 1e-6)) + Ghk / noise_var
                    Covk = np.linalg.inv(Preck)
                    dck = np.real(np.diag(Covk))
                    vek = 1.0 / np.maximum(1.0 / np.maximum(dck, 1e-8) - 1.0 / np.maximum(v_soft, 1e-6), 1e-6)
                    zek = s_soft + (Covk @ ((H_mk.conj().T @ y_res) / noise_var)) * (vek / np.maximum(dck, 1e-8))
                    for t in range(NT):
                        sl = slice(t * 112, (t + 1) * 112)
                        hardk, llrk, _ = ldpc_decode(CODE, qam64_demap(zek[sl], vek[sl]))
                        if it == 2:
                            if not np.array_equal(hardk[:CODE["K"]], infos[t]):
                                err[f"Steelman_DCT_R3_{wf}"][s_i] += 1
                            tot[f"Steelman_DCT_R3_{wf}"][s_i] += 1
                        s_soft[sl], v_soft[sl] = llr_to_soft_qam64(llrk)

                # 3) Oracle_TrueH_PN (Exact H_taps + exact sample-by-sample phi_rx[n] + 2-iter R3!)
                Y_or = Y_obs * np.exp(-1j * phi_rx)[None, :]
                H_or_cols = []
                for t in range(NT):
                    Ht_o = np.zeros((NR * N_SUB, 112), dtype=np.complex128)
                    xp = np.zeros(N_SUB, dtype=np.complex128)
                    xp[:8] = pil_seq[t]
                    xp[64:72] = pil_seq[t]
                    for (G_p, D_p) in D_ops:
                        Y_or -= np.outer(G_p[:, t], D_p @ xp)
                        Ht_o += np.kron(G_p[:, t:t + 1], D_p[:, dat_idx] @ U_mod)
                    H_or_cols.append(Ht_o)
                H_or = np.hstack(H_or_cols)
                G_or = H_or.conj().T @ H_or
                sm_o = np.zeros(224, dtype=np.complex128)
                sv_o = np.ones(224, dtype=np.float64)
                for it_o in range(2):
                    yr_o = Y_or.reshape(-1) - H_or @ sm_o
                    Cov_o = np.linalg.inv(np.diag(1.0 / np.maximum(sv_o, 1e-6)) + G_or / noise_var)
                    dco = np.real(np.diag(Cov_o))
                    veo = 1.0 / np.maximum(1.0 / np.maximum(dco, 1e-8) - 1.0 / np.maximum(sv_o, 1e-6), 1e-6)
                    zeo = sm_o + (Cov_o @ ((H_or.conj().T @ yr_o) / noise_var)) * (veo / np.maximum(dco, 1e-8))
                    for t in range(NT):
                        sl = slice(t * 112, (t + 1) * 112)
                        ho, lo, _ = ldpc_decode(CODE, qam64_demap(zeo[sl], veo[sl]))
                        if it_o == 1:
                            if not np.array_equal(ho[:CODE["K"]], infos[t]):
                                err[f"Oracle_TrueH_PN_{wf}"][s_i] += 1
                            tot[f"Oracle_TrueH_PN_{wf}"][s_i] += 1
                        sm_o[sl], sv_o[sl] = llr_to_soft_qam64(lo)

    return err, tot


def main():
    t0 = time.time()
    snr_list = [14.0, 16.0, 18.0, 20.0, 22.0]
    n_workers = 8
    frames_per_worker = 30  # 240 frames * 2 streams = 480 64-QAM codewords per SNR!
    tasks = [(202612100 + w * 83, snr_list, frames_per_worker) for w in range(n_workers)]
    with mp.Pool(processes=n_workers) as pool:
        res = pool.map(run_worker, tasks)

    print("=== Probe P10 (Free-Cut): 2x4 Doubly-Dispersive MIMO 64-QAM R=1/2 + Strong Wiener PN (480 cw/pt) ===")
    for wf in ["OFDM", "DFTsOFDM", "AFDM"]:
        print(f"\n--- Waveform: {wf} ---")
        arms = [f"CPE_1pass_{wf}", f"Steelman_DCT_R3_{wf}", f"Oracle_TrueH_PN_{wf}"]
        print("SNR(dB) | " + " | ".join(f"{a:>24s}" for a in arms))
        print("-" * 88)
        for s_i, snr_db in enumerate(snr_list):
            vals = []
            for a in arms:
                e = sum(r[0][a][s_i] for r in res)
                t = sum(r[1][a][s_i] for r in res)
                vals.append(f"{e/t:24.4f}")
            print(f"{snr_db:7.1f} | " + " | ".join(vals))
    print(f"\nElapsed: {time.time() - t0:.2f} s")


if __name__ == "__main__":
    main()
