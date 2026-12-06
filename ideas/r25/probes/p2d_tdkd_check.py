#!/usr/bin/env python3
"""Round 25 Probe P2d: Multi-Cluster TDKD (Start+End Full-Aperture Chu) + Probit-SIC Check on 3/4-bit MU-MIMO Uplink.

Tests whether distributing the pilot budget into TWO full-rank cyclic Chu clusters at the START and END
of the frame (eliminating the 7.8x Doppler extrapolation error of a single start-of-frame block) +
per-user 3D-NOMP + strong-user Probit-SIC + R3 closes the gap to Oracle on 3-bit and 4-bit ADCs.
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p2_td_lowbit_mumimo_dd_ul import (
    ula_steer, build_user_channel_matrix, quantize_bbit, probit_posterior_input,
    encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr
)
from p2c_sic_check import est_user_subset_nomp


def run_pic_arbitrary_mask(loR, hiR, loI, hiI, H_users, A_128, pilot_td, data_idx, info_bits_k, sigma2_w, n_rounds=4):
    """Multi-user Probit-EP / Bussgang MMSE-PIC + R3 supporting arbitrary data_idx positions."""
    K, Nr, N, _ = H_users.shape
    U_data = A_128.conj().T  # (128, 128)
    y_pil = np.zeros((Nr, N), dtype=np.complex128)
    G_list = []
    for k in range(K):
        y_pil += np.einsum("mnl,l->mn", H_users[k], pilot_td[k])
        H_dat = H_users[k, :, :, data_idx]  # note: advanced indexing on last axis gives (128, Nr, N)!
        H_dat = np.transpose(H_dat, (1, 2, 0))  # (Nr, N, 128)
        Gk = np.einsum("mnl,ld->mnd", H_dat, U_data).reshape(Nr * N, 128)
        G_list.append(Gk)
    G_all = np.hstack(G_list)
    D_tot = G_all.shape[1]

    s_mean = np.zeros(D_tot, dtype=np.complex128)
    s_var = np.ones(D_tot, dtype=np.float64)
    dec_ok = [False] * K
    from p1_td_1bit_adc_clutter_isac import QAM16, QAM16_BITS

    for _ in range(n_rounds):
        z_prior = y_pil + (G_all @ s_mean).reshape(Nr, N)
        v_sig = float(np.mean(np.sum(np.abs(G_all) ** 2 * s_var[None, :], axis=1)))
        r_hat, v_post = probit_posterior_input(loR, hiR, loI, hiI, z_prior, v_sig + sigma2_w)
        v_eff = float(np.mean(v_post)) + sigma2_w * 0.5

        res_vec = (r_hat - y_pil).reshape(-1) - G_all @ s_mean
        Gram = G_all.conj().T @ G_all
        W_mat = np.linalg.solve(Gram + np.diag(v_eff / np.maximum(s_var, 1e-4)), G_all.conj().T)
        gain_diag = np.real(np.sum(W_mat * G_all.T, axis=1))

        s_new = np.zeros_like(s_mean)
        v_new = np.zeros_like(s_var)
        for k in range(K):
            sl = slice(k * 128, (k + 1) * 128)
            z_k = s_mean[sl] + (W_mat[sl] @ res_vec) / np.maximum(gain_diag[sl], 1e-4)
            nu_k = np.maximum(v_eff * np.sum(np.abs(W_mat[sl]) ** 2, axis=1) / (np.maximum(gain_diag[sl], 1e-4) ** 2), 1e-3)
            llr_k = demod_16qam_llr(z_k, nu_k)
            bits_hat, ok = decode_ldpc_ms(llr_k, max_iter=15)
            dec_ok[k] = (ok and not np.any(bits_hat != info_bits_k[k]))
            if ok:
                s_new[sl] = mod_16qam(encode_ldpc_sys(bits_hat))
                v_new[sl] = 0.01
            else:
                p1 = 1.0 / (1.0 + np.exp(np.clip(llr_k, -20, 20))).reshape(128, 4)
                p0 = 1.0 - p1
                probs = np.ones((128, 16), dtype=np.float64)
                for b in range(4):
                    probs *= np.where(QAM16_BITS[None, :, b] == 1, p1[:, b:b+1], p0[:, b:b+1])
                probs /= np.sum(probs, axis=1, keepdims=True)
                sm = probs @ QAM16
                sv = np.sum(probs * (np.abs(QAM16[None, :] - sm[:, None]) ** 2), axis=1)
                s_new[sl] = sm
                v_new[sl] = np.maximum(sv, 0.02)
        s_mean = s_new
        s_var = v_new
    return dec_ok, s_mean, U_data


def run_frame_tdkd(args):
    seed, wf_name, snr_weak_db, b_bits = args
    rng = np.random.default_rng(seed)
    Nr, K, N_data, L_max = 16, 4, 128, 4
    # Two full-rank Chu clusters (Start + End of frame!):
    # Each cluster: L_cp=3 + L_seq=16 + L_guard=3 = 22 samples => 4*4 = 16 user-delay shifts are EXACTLY orthogonal (cond=1.0000)!
    # Total frame N = 22 + 128 + 22 = 172 samples (pilot span covers [3..18] AND [153..168] -> full frame Doppler interpolation!)
    L_cp, L_seq, L_gd = 3, 16, 3
    c_len = L_cp + L_seq + L_gd  # 22
    N = c_len + N_data + c_len   # 172
    data_idx = np.arange(c_len, c_len + N_data)
    pil_obs_idx = np.concatenate([np.arange(L_cp, L_cp + L_seq), np.arange(c_len + N_data + L_cp, c_len + N_data + L_cp + L_seq)])

    if wf_name == "OFDM":
        A_128 = np.fft.fft(np.eye(N_data), norm="ortho")
    else:
        n128 = np.arange(N_data, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N_data)) * (n128 ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_data)) * (n128 ** 2))
        A_128 = (L2[:, None] * np.fft.fft(np.eye(N_data), norm="ortho")) * L1[None, :]

    pow_lin = 10.0 ** (np.array([12.0, 12.0, 0.0, 0.0]) / 10.0)
    sigma2_w = 10.0 ** (-snr_weak_db / 10.0)
    true_paths = []
    for k in range(K):
        angs = rng.uniform(-0.85, 0.85, size=3)
        dels = rng.choice(L_max, size=3, replace=False)
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt(np.array([0.55, 0.30, 0.15]) * pow_lin[k])
        true_paths.append([(int(dels[i]), float(rng.uniform(-1.6, 1.6)), float(angs[i]), complex(gs[i])) for i in range(3)])
    H_true = np.stack([build_user_channel_matrix(Nr, N, true_paths[k]) for k in range(K)], axis=0)

    m_c = np.arange(L_seq, dtype=np.float64)
    base_chu = np.exp(1j * math.pi * (m_c ** 2) / L_seq)
    pilot_td = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        seq1 = base_chu * np.exp(1j * 2.0 * np.pi * (k * 4) * m_c / L_seq)
        seq2 = base_chu * np.exp(1j * 2.0 * np.pi * (((k * 4) + 2) % L_seq) * m_c / L_seq)
        pilot_td[k, :L_cp] = seq1[-L_cp:]
        pilot_td[k, L_cp:L_cp + L_seq] = seq1
        off2 = c_len + N_data
        pilot_td[k, off2:off2 + L_cp] = seq2[-L_cp:]
        pilot_td[k, off2 + L_cp:off2 + L_cp + L_seq] = seq2

    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    X_td = pilot_td.copy()
    for k in range(K):
        X_td[k, data_idx] = A_128.conj().T @ mod_16qam(encode_ldpc_sys(info_bits[k]))

    Y_clean = np.sum(np.einsum("kmnl,kl->kmn", H_true, X_td), axis=0)
    W = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)
    Y_mid, loR, hiR, loI, hiI, _ = quantize_bbit(Y_clean + W, b_bits, 2.6)

    # Oracle (True H)
    ok_ora, _, _ = run_pic_arbitrary_mask(loR, hiR, loI, hiI, H_true, A_128, pilot_td, data_idx, info_bits, sigma2_w, n_rounds=4)

    # Equipped Steelman: Dual-Cluster TDKD Pilot 3D-NOMP + Probit-SIC Strong-User Subtraction + Weak-User 3D-NOMP + R3!
    # Stage 1: Estimate strong users [0, 1] on dual-cluster pilots, subtract, then estimate weak users [2, 3] on dual-cluster pilots
    H_s0 = est_user_subset_nomp(Y_mid, pilot_td, pil_obs_idx, [0, 1])
    Y_pil_res = Y_mid - np.einsum("mnl,l->mn", H_s0[0], pilot_td[0]) - np.einsum("mnl,l->mn", H_s0[1], pilot_td[1])
    H_w0 = est_user_subset_nomp(Y_pil_res, pilot_td, pil_obs_idx, [2, 3])
    H_est1 = np.stack([H_s0[0], H_s0[1], H_w0[2], H_w0[3]], axis=0)

    _, s_hat1, U_d = run_pic_arbitrary_mask(loR, hiR, loI, hiI, H_est1, A_128, pilot_td, data_idx, info_bits, sigma2_w, n_rounds=3)

    # Stage 2: Full-frame Probit dequantization + SIC re-estimation
    X_soft = pilot_td.copy()
    for k in range(K):
        X_soft[k, data_idx] = U_d @ s_hat1[k*128:(k+1)*128]
    z_pr = np.sum(np.einsum("kmnl,kl->kmn", H_est1, X_soft), axis=0)
    Y_deq, _ = probit_posterior_input(loR, hiR, loI, hiI, z_pr, sigma2_w + 0.3)
    H_s2 = est_user_subset_nomp(Y_deq, X_soft, np.arange(N), [0, 1])
    Y_res_w2 = Y_deq - np.einsum("mnl,l->mn", H_s2[0], X_soft[0]) - np.einsum("mnl,l->mn", H_s2[1], X_soft[1])
    H_w2 = est_user_subset_nomp(Y_res_w2, X_soft, np.arange(N), [2, 3])
    H_est2 = np.stack([H_s2[0], H_s2[1], H_w2[2], H_w2[3]], axis=0)
    ok_st, _, _ = run_pic_arbitrary_mask(loR, hiR, loI, hiI, H_est2, A_128, pilot_td, data_idx, info_bits, sigma2_w, n_rounds=4)

    return ((not ok_ora[2]) + (not ok_ora[3])), ((not ok_st[2]) + (not ok_st[3]))


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    out = {"_argv": sys.argv, "_config": {"n_frames": 80}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for b_bits in [3, 4]:
            out["results"][f"{b_bits}bit"] = {}
            for wf in ["AFDM", "OFDM"]:
                out["results"][f"{b_bits}bit"][wf] = {}
                for snr in [8.0, 11.0, 14.0]:
                    tasks = [(800000 + b_bits*10000 + int(snr*100) + i + (0 if wf == "AFDM" else 5000), wf, snr, b_bits) for i in range(80)]
                    res = list(ex.map(run_frame_tdkd, tasks))
                    fo = sum(r[0] for r in res) / 160.0
                    fs = sum(r[1] for r in res) / 160.0
                    out["results"][f"{b_bits}bit"][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_TDKD_SIC": round(fs, 4)}
                    print(f"[TDKD {b_bits}-bit | {wf} | WeakSNR {snr} dB] Oracle={fo:.4f} | Steelman_TDKD_SIC={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p2d_tdkd_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
