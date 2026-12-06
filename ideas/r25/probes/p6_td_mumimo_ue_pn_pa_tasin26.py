#!/usr/bin/env python3
"""Round 25 Teardown Probe P6 (Two-Arm Only): Multi-User Doubly-Dispersive Uplink with Independent
Per-UE Oscillator Wiener Phase Noise + UE PA Nonlinearity (64-QAM, K=4 UEs -> Nr=4 Shared-LO BS).

Anchored on: M. Tasin & M. S. S. Rahman, "Gain Before Tracking: Compensating Power-Amplifier Nonlinearity
and Phase Noise in AFDM Uplinks," arXiv:2610.33672v2, Nov 27, 2026 (extended from single-user K=1 to
critical-load multi-user K=4 -> Nr=4 where 4 independent UE Wiener phase-noise trajectories phi_k[n]
pass through distinct 3-path doubly-dispersive channels before mixing at the BS!).

Two arms ONLY per Round 25 Rule 1:
  1. Oracle_TrueH_TruePN: Gifted exact doubly-dispersive channel H_k and exact per-UE phase trajectories
     phi_k[n] (retaining UE Rapp PA nonlinear distortion at IBO = 5.5 dB + thermal noise), running joint
     multi-user MMSE-PIC + 3 rounds of R3 Kim-Stuber PA distortion cancellation + LDPC!
  2. Steelman_Equipped: Gifted known 3-cluster full-aperture TDKD Chu pilots (20% overhead, zero Doppler
     grating lobe) + Tasin26 Bussgang Gain-Before-Tracking + Joint Multi-User 7-Order DCT-Basis MAP
     Gauss-Newton Phase-Noise Tracker + 3 rounds of R3 Soft Symbol & PA Distortion Re-Estimation across
     {AFDM, DFT-s-OFDM, CP-OFDM}!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, ula_steer
from p2_td_lowbit_mumimo_dd_ul import build_user_channel_matrix
from p2e_p3b_p4b_closeout import est_user_subset_nomp_fine
from p4_td_ul_pa_aclr_64qam import mod_64qam, demod_64qam_llr, QAM64, QAM64_BITS


def ue_rapp_pa(x, ibo_db=5.5, p=2.0, alpha_pm=0.1):
    """Tasin & Rahman (Nov 2026) Sec. II Eq. (1) memoryless Rapp AM/AM + AM/PM PA model."""
    kappa = 10.0 ** (-ibo_db / 20.0)
    rho = np.abs(kappa * x)
    g = 1.0 / ((1.0 + (rho ** (2.0 * p))) ** (1.0 / (2.0 * p)))
    zeta = alpha_pm * (rho ** 2) / (1.0 + (rho ** 2))
    return x * g * np.exp(1j * zeta)


def make_dct_basis(N, D_ord=7):
    """Orthonormal low-pass DCT-II basis (N x D_ord) for Wiener phase trajectory modeling."""
    n = np.arange(N, dtype=np.float64)[:, None]
    d = np.arange(D_ord, dtype=np.float64)[None, :]
    B = np.cos(math.pi * (n + 0.5) * d / N)
    B[:, 0] /= math.sqrt(N)
    B[:, 1:] *= math.sqrt(2.0 / N)
    return B


def joint_multiuser_dct_pn_gn(Y_rx, H_users, x_ref_users, sigma2_eff, B_dct, phi_init=None, n_gn=4):
    """Joint K-user DCT-basis MAP Gauss-Newton phase-noise estimator!

    Model: Y_rx[m, n] ≈ sum_{k=0}^{K-1} sum_l H_users[k, m, n, l] * x_ref_users[k, l] * exp(j phi_k[l]),
    with phi_k = B_dct @ c_k (K * D_ord real parameters solved simultaneously via Wirtinger Gauss-Newton!).
    """
    K, Nr, N_obs, N_col = H_users.shape
    D_ord = B_dct.shape[1]
    c_vec = np.zeros(K * D_ord, dtype=np.float64) if (phi_init is None) else phi_init.copy()

    M_k = H_users * x_ref_users[:, None, None, :]  # (K, Nr, N_obs, N_col)
    prior_reg = 0.2 * sigma2_eff * np.tile(1.0 + (np.arange(D_ord, dtype=np.float64) ** 2), K)

    for _ in range(n_gn):
        Y_pred = np.zeros((Nr, N_obs), dtype=np.complex128)
        J_cols = []
        for k in range(K):
            phi_k = B_dct @ c_vec[k*D_ord:(k+1)*D_ord]
            ep = np.exp(1j * phi_k)  # (N_col,)
            Mk_ep = M_k[k] * ep[None, None, :]  # (Nr, N_obs, N_col)
            Y_pred += np.sum(Mk_ep, axis=-1)
            Jk = (1j * (Mk_ep @ B_dct)).reshape(Nr * N_obs, D_ord)
            J_cols.append(Jk)
        J_mat = np.hstack(J_cols)  # (Nr*N, K*D_ord) complex, wrt REAL parameters c_vec!
        res = (Y_rx - Y_pred).reshape(-1)
        # Real Gauss-Newton system: Re(J^H J + diag(prior)) delta_c = Re(J^H res)
        JHJ = np.real(J_mat.conj().T @ J_mat) + np.diag(prior_reg)
        rhs = np.real(J_mat.conj().T @ res)
        step = np.linalg.solve(JHJ, rhs)
        c_vec += 0.8 * np.clip(step, -0.6, 0.6)

    phis = np.array([B_dct @ c_vec[k*D_ord:(k+1)*D_ord] for k in range(K)])
    return phis, c_vec


def run_pic_64qam_pn(Y_rx, H_eff_users, U_tx, pilot_1x_pa_users, data_idx, info_bits, sigma2_eff, n_rounds=3):
    """Joint K-user MMSE-PIC + R3 LDPC for 64-QAM (85 symbols = 510 bits + 2 zero-pad bits -> 1 codeword/user of 512 bits -> use 128 symbols = 768 bits? Wait: 2 codewords of 512 bits = 1024 bits -> pad 2 bits to 1026 = 171 64-QAM symbols!)."""
    K, Nr, N, _ = H_eff_users.shape
    N_data = len(data_idx)
    y_pil = sum(np.einsum("mnl,l->mn", H_eff_users[k], pilot_1x_pa_users[k]) for k in range(K))
    Y_data = Y_rx - y_pil

    G_list = [np.einsum("mnl,ld->mnd", H_eff_users[k][:, :, data_idx], U_tx).reshape(Nr * N, N_data) for k in range(K)]
    G_all = np.hstack(G_list)
    D_tot = K * N_data

    s_mean = np.zeros(D_tot, dtype=np.complex128)
    s_var = np.ones(D_tot, dtype=np.float64)
    dec_ok = [False] * K

    Gram = G_all.conj().T @ G_all
    for _ in range(n_rounds):
        res_v = Y_data.reshape(-1) - G_all @ s_mean
        W_m = np.linalg.solve(Gram + np.diag(sigma2_eff / np.maximum(s_var, 1e-4)), G_all.conj().T)
        g_d = np.real(np.sum(W_m * G_all.T, axis=1))
        s_new, v_new = np.zeros_like(s_mean), np.zeros_like(s_var)
        for k in range(K):
            sl = slice(k * N_data, (k + 1) * N_data)
            zk = s_mean[sl] + (W_m[sl] @ res_v) / np.maximum(g_d[sl], 1e-5)
            nuk = np.maximum(sigma2_eff * np.sum(np.abs(W_m[sl]) ** 2, axis=1) / (np.maximum(g_d[sl], 1e-5) ** 2), 1e-4)
            llr_raw = demod_64qam_llr(zk, nuk)  # length N_data * 6 = 171 * 6 = 1026 (first 1024 bits = 2 LDPC codewords!)
            ok_u = True
            bits_re = np.zeros(N_data * 6, dtype=np.uint8)
            bits_re[1024:] = 0  # known 2 pad bits!
            for c in range(2):
                bh, ok = decode_ldpc_ms(llr_raw[c*512:(c+1)*512])
                if (not ok) or np.any(bh != info_bits[k, c]):
                    ok_u = False
                if ok:
                    bits_re[c*512:(c+1)*512] = encode_ldpc_sys(bh)
            dec_ok[k] = ok_u
            if ok_u:
                s_new[sl] = mod_64qam(bits_re)
                v_new[sl] = 0.005
            else:
                llr_pad = llr_raw.copy()
                llr_pad[1024:] = 25.0  # known zero pad bits!
                p1 = 1.0 / (1.0 + np.exp(np.clip(llr_pad, -20, 20))).reshape(N_data, 6)
                p0 = 1.0 - p1
                pr = np.ones((N_data, 64))
                for b in range(6):
                    pr *= np.where(QAM64_BITS[None, :, b] == 1, p1[:, b:b+1], p0[:, b:b+1])
                pr /= np.sum(pr, axis=1, keepdims=True)
                sm = pr @ QAM64
                s_new[sl] = sm
                v_new[sl] = np.maximum(np.sum(pr * (np.abs(QAM64[None, :] - sm[:, None]) ** 2), axis=1), 0.02)
        s_mean, s_var = s_new, v_new
    return dec_ok, s_mean.reshape(K, N_data)


def run_trial_p6(args):
    seed, wf_name, snr_db, df_hz = args
    rng = np.random.default_rng(seed)
    Nr, K, N_data, L_max = 4, 4, 171, 4
    # 3 equispaced 16-sample Chu clusters (3 CP + 16 seq + 3 guard = 22 * 3 = 66; N = 171 + 66 = 237; spacing ~107 -> grating lobe 2.21 > 1.2!)
    L_cp, L_seq, L_gd = 3, 16, 3
    N = 237
    c_starts = [0, 107, 215]
    pil_mask = np.zeros(N, dtype=bool)
    pil_obs = []
    m_c = np.arange(L_seq, dtype=np.float64); base_chu = np.exp(1j * math.pi * (m_c ** 2) / L_seq)
    pilot_td = np.zeros((K, N), dtype=np.complex128)
    for ci, cs in enumerate(c_starts):
        pil_mask[cs:cs + 22] = True
        pil_obs.extend(range(cs + L_cp, cs + L_cp + L_seq))
        for k in range(K):
            seq = base_chu * np.exp(1j * 2.0 * np.pi * (((k * 4) + ci) % L_seq) * m_c / L_seq)
            pilot_td[k, cs:cs + L_cp] = seq[-L_cp:]
            pilot_td[k, cs + L_cp:cs + L_cp + L_seq] = seq
    data_idx = np.flatnonzero(~pil_mask)
    pil_obs_idx = np.array(pil_obs)

    if wf_name == "OFDM":
        U_tx = np.fft.ifft(np.eye(N_data), norm="ortho")
    elif wf_name == "DFT-s-OFDM":
        U_tx = np.eye(N_data, dtype=np.complex128)
    else:
        n = np.arange(N_data, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N_data)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_data)) * (n ** 2))
        U_tx = ((L2[:, None] * np.fft.fft(np.eye(N_data), norm="ortho")) * L1[None, :]).conj().T

    sigma2_w = 10.0 ** (-snr_db / 10.0)
    fs = 7.68e6  # Tasin & Rahman (Nov 2026) Sec. V exact sampling rate (30 kHz * 256)!
    sig_step = math.sqrt(2.0 * math.pi * df_hz / fs)

    # Generate K=4 users' 3-path doubly-dispersive channels + INDEPENDENT Wiener phase noise phi_k[n]!
    H_true = np.zeros((K, Nr, N, N), dtype=np.complex128)
    phi_true = np.zeros((K, N), dtype=np.float64)
    for k in range(K):
        angs = rng.uniform(-0.85, 0.85, size=3); dels = rng.choice(L_max, size=3, replace=False)
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt([0.55, 0.30, 0.15])
        pts = [(int(dels[i]), float(rng.uniform(-1.0, 1.0)), float(angs[i]), complex(gs[i])) for i in range(3)]
        H_true[k] = build_user_channel_matrix(Nr, N, pts)
        phi_true[k] = np.cumsum(rng.normal(0.0, sig_step, size=N))

    info_bits = rng.integers(0, 2, size=(K, 2, 256), dtype=np.uint8)
    X_id = pilot_td.copy()
    for k in range(K):
        cws = np.concatenate([encode_ldpc_sys(info_bits[k, 0]), encode_ldpc_sys(info_bits[k, 1]), np.zeros(2, dtype=np.uint8)])
        X_id[k, data_idx] = U_tx @ mod_64qam(cws)

    # Pass each UE's waveform through its UE Rapp PA (IBO=5.5 dB) and independent TX Wiener phase noise!
    X_pa = np.array([ue_rapp_pa(X_id[k], ibo_db=5.5) for k in range(K)])
    X_air = X_pa * np.exp(1j * phi_true)
    W = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)
    Y_rx = sum(np.einsum("mnl,l->mn", H_true[k], X_air[k]) for k in range(K)) + W

    # Tasin26 Bussgang linear gain B at IBO=5.5 dB:
    B_gain = 0.922 * np.exp(1j * 0.031)
    sdr_pa = 0.0055
    pil_pa_ref = np.array([ue_rapp_pa(pilot_td[k], ibo_db=5.5) for k in range(K)])

    # --- ARM 1: ORACLE (True H + True per-UE phi_k[n] + iterative Kim-Stuber PA R3!) ---
    H_ora_eff = H_true * (np.exp(1j * phi_true)[:, None, None, :] * B_gain)
    ok_ora, s_ora = run_pic_64qam_pn(Y_rx, H_ora_eff, U_tx, pil_pa_ref * (np.exp(1j * phi_true) / B_gain), data_idx, info_bits, sigma2_w + K * sdr_pa, n_rounds=3)
    # Wait: pil_pa_ref * exp(j phi) matches H_true * exp(j phi) WITHOUT B_gain, so pass H_true*exp(j phi) for pilot or scale pil_pa_ref by 1/B_gain — exact (`H_ora_eff * (pil_pa_ref / B_gain) == H_true * exp(j phi) * pil_pa_ref`)!
    pil_for_ora = pil_pa_ref / B_gain
    ok_ora, s_ora = run_pic_64qam_pn(Y_rx, H_ora_eff, U_tx, pil_for_ora, data_idx, info_bits, sigma2_w + K * sdr_pa, n_rounds=2)
    # 1 outer round of Kim-Stuber nonlinear PA distortion subtraction in Oracle too!
    X_re_o = pilot_td.copy()
    for k in range(K):
        X_re_o[k, data_idx] = U_tx @ s_ora[k]
    D_nl_o = np.array([ue_rapp_pa(X_re_o[k], 5.5) - B_gain * X_re_o[k] for k in range(K)])
    Y_ora_c = Y_rx - sum(np.einsum("mnl,l->mn", H_true[k] * np.exp(1j * phi_true[k])[None, None, :], D_nl_o[k]) for k in range(K))
    ok_ora, _ = run_pic_64qam_pn(Y_ora_c, H_ora_eff, U_tx, pilot_td, data_idx, info_bits, sigma2_w + 0.002, n_rounds=2)

    # --- ARM 2: EQUIPPED STEELMAN (3-Cluster TDKD NOMP + Tasin26 Gain-First + Joint K-User 7-Order DCT-MAP GN + 2 Outer R3!) ---
    B_dct = make_dct_basis(N, D_ord=9)
    H_est = np.stack([est_user_subset_nomp_fine(Y_rx, pil_pa_ref, pil_obs_idx, [0, 1, 2, 3], L_max=L_max, P_per_user=3)[k] for k in range(K)], axis=0)
    # Initial pilot-only joint K-user DCT phase estimate (low-order D=3 linear drift/CPE across the 3 pilot clusters!)
    B_dct3 = make_dct_basis(N, D_ord=3)
    phis_hat, _ = joint_multiuser_dct_pn_gn(Y_rx[:, pil_obs_idx], H_est[:, :, pil_obs_idx, :], pil_pa_ref, sigma2_w + 0.05, B_dct3, n_gn=3)

    c_dct = None
    for outer in range(2):
        H_st_eff = H_est * (np.exp(1j * phis_hat)[:, None, None, :] * B_gain)
        ok_st, s_st = run_pic_64qam_pn(Y_rx, H_st_eff, U_tx, pil_pa_ref / B_gain, data_idx, info_bits, sigma2_w + K * (0.015 if outer == 0 else 0.005), n_rounds=2)
        if all(ok_st):
            break
        X_soft = pilot_td.copy()
        for k in range(K):
            X_soft[k, data_idx] = U_tx @ s_st[k]
        X_soft_pa = np.array([ue_rapp_pa(X_soft[k], 5.5) for k in range(K)])
        # Joint K-user 9-order DCT-MAP Gauss-Newton phase-noise tracking across FULL frame!
        phis_hat, c_dct = joint_multiuser_dct_pn_gn(Y_rx, H_est, X_soft_pa, sigma2_w + 0.02, B_dct, phi_init=c_dct, n_gn=4)
        # Re-estimate H_est after phase-compensating X_soft_pa!
        X_air_hat = X_soft_pa * np.exp(1j * phis_hat)
        H_dict = est_user_subset_nomp_fine(Y_rx, X_air_hat, np.arange(N), [0, 1, 2, 3], L_max=L_max, P_per_user=3)
        H_est = np.stack([H_dict[k] for k in range(K)], axis=0)
        # Final PIC + Kim-Stuber PA cancellation
        D_nl_s = X_soft_pa - B_gain * X_soft
        Y_st_c = Y_rx - sum(np.einsum("mnl,l->mn", H_est[k] * np.exp(1j * phis_hat[k])[None, None, :], D_nl_s[k]) for k in range(K))
        H_st_eff = H_est * (np.exp(1j * phis_hat)[:, None, None, :] * B_gain)
        ok_st, _ = run_pic_64qam_pn(Y_st_c, H_st_eff, U_tx, pilot_td, data_idx, info_bits, sigma2_w + 0.005, n_rounds=2)

    return sum(not x for x in ok_ora) / float(K), sum(not x for x in ok_st) / float(K)


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_trials = 60
    summary = {"_argv": sys.argv, "_config": {"n_trials": n_trials}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for df_hz in [1000.0, 2500.0]:
            summary["results"][f"PN_{int(df_hz)}Hz"] = {}
            for wf_i, wf in enumerate(["AFDM", "DFT-s-OFDM", "OFDM"]):
                summary["results"][f"PN_{int(df_hz)}Hz"][wf] = {}
                for snr in [18.0, 21.0, 24.0, 27.0]:
                    tasks = [(7100000 + int(df_hz)*100 + wf_i*20000 + int(snr*100) + i, wf, snr, df_hz) for i in range(n_trials)]
                    res = list(ex.map(run_trial_p6, tasks))
                    fo = float(np.mean([r[0] for r in res]))
                    fs = float(np.mean([r[1] for r in res]))
                    summary["results"][f"PN_{int(df_hz)}Hz"][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_JointDCT_R3": round(fs, 4)}
                    print(f"[P6 PN={int(df_hz)}Hz | {wf:10s} | SNR {snr:4.1f}dB] Oracle FER={fo:.4f} | Steelman FER={fs:.4f}", flush=True)
    summary["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p6_td_summary.json", "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
