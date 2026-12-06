#!/usr/bin/env python3
"""Round 25 Probe P6b: Clean Isolated Check of Multi-User UE Wiener Phase Noise + UE PA in 4x4/4x8 Doubly-Dispersive Uplink.

Gifts BOTH Oracle and Steelman exact channel H_true (so df=0 Hz is identically identical and error-free!),
isolating whether Joint K-User 9-Order DCT-MAP Gauss-Newton + Tasin26 Bussgang Gain + 3-Round R3 MMSE-PIC
solves K=4 independent UE phase-noise trajectories phi_k[n] (with 16% dispersed phase-tracking reference
symbols PT-RS!) or hits a genuine multi-user phase-noise barrier.
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, ula_steer
from p2_td_lowbit_mumimo_dd_ul import build_user_channel_matrix
from p4_td_ul_pa_aclr_64qam import mod_64qam
from p6_td_mumimo_ue_pn_pa_tasin26 import ue_rapp_pa, make_dct_basis, joint_multiuser_dct_pn_gn, run_pic_64qam_pn


def run_trial_p6b(args):
    seed, Nr, wf_name, snr_db, df_hz = args
    rng = np.random.default_rng(seed)
    K, N_data, L_max = 4, 171, 4
    # Distributed PT-RS: 1 known pilot symbol every 6 samples (34 PT-RS samples across frame -> Nyquist tracks up to 17 cycles/frame!)
    N = 205  # 34 PT-RS + 171 data = 205 (16.6% PT-RS overhead)
    ptrs_idx = np.arange(2, N, 6)[:34]
    pil_mask = np.zeros(N, dtype=bool); pil_mask[ptrs_idx] = True
    data_idx = np.flatnonzero(~pil_mask)

    pilot_td = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        pilot_td[k, ptrs_idx] = np.exp(1j * 2.0 * math.pi * rng.random(len(ptrs_idx)))

    if wf_name == "OFDM":
        U_tx = np.fft.ifft(np.eye(N_data), norm="ortho")
    elif wf_name == "DFT-s-OFDM":
        U_tx = np.eye(N_data, dtype=np.complex128)
    else:
        n = np.arange(N_data, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N_data)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * N_data)) * (n ** 2))
        U_tx = ((L2[:, None] * np.fft.fft(np.eye(N_data), norm="ortho")) * L1[None, :]).conj().T

    sigma2_w = 10.0 ** (-snr_db / 10.0)
    sig_step = math.sqrt(2.0 * math.pi * df_hz / 7.68e6)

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

    X_pa = np.array([ue_rapp_pa(X_id[k], 5.5) for k in range(K)])
    X_air = X_pa * np.exp(1j * phi_true)
    Y_rx = sum(np.einsum("mnl,l->mn", H_true[k], X_air[k]) for k in range(K)) + (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)

    B_gain = 0.922 * np.exp(1j * 0.031)
    pil_pa_ref = np.array([ue_rapp_pa(pilot_td[k], 5.5) for k in range(K)])

    # Arm 1: Oracle (True phi_k[n] + R3 PA cancellation)
    H_ora = H_true * (np.exp(1j * phi_true)[:, None, None, :] * B_gain)
    ok_ora, s_ora = run_pic_64qam_pn(Y_rx, H_ora, U_tx, pil_pa_ref / B_gain, data_idx, info_bits, sigma2_w + 0.02, n_rounds=3)

    # Arm 2: Steelman (PT-RS initialized Joint K-User 9-Order DCT-MAP GN + 3 outer rounds R3 soft-symbol phase refinement!)
    B_dct5 = make_dct_basis(N, D_ord=5)
    B_dct9 = make_dct_basis(N, D_ord=9)
    # Initialize CPE/low-order phase from PT-RS (data treated as extra Gaussian variance)
    phis_hat, _ = joint_multiuser_dct_pn_gn(Y_rx, H_true, pil_pa_ref, sigma2_w + 3.0, B_dct5, n_gn=4)
    c_cur = None
    for _ in range(3):
        H_st = H_true * (np.exp(1j * phis_hat)[:, None, None, :] * B_gain)
        ok_st, s_st = run_pic_64qam_pn(Y_rx, H_st, U_tx, pil_pa_ref / B_gain, data_idx, info_bits, sigma2_w + 0.03, n_rounds=2)
        if all(ok_st):
            break
        X_soft = pilot_td.copy()
        for k in range(K):
            X_soft[k, data_idx] = U_tx @ s_st[k]
        X_soft_pa = np.array([ue_rapp_pa(X_soft[k], 5.5) for k in range(K)])
        phis_hat, c_cur = joint_multiuser_dct_pn_gn(Y_rx, H_true, X_soft_pa, sigma2_w + 0.02, B_dct9, phi_init=c_cur, n_gn=4)

    return sum(not x for x in ok_ora) / float(K), sum(not x for x in ok_st) / float(K)


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    out = {"_argv": sys.argv, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for Nr in [4, 8]:
            for df_hz in [0.0, 1500.0, 3000.0]:
                key = f"Nr{Nr}_PN{int(df_hz)}Hz"
                out["results"][key] = {}
                for wf in ["AFDM", "DFT-s-OFDM"]:
                    out["results"][key][wf] = {}
                    for snr in [16.0, 20.0, 24.0]:
                        tasks = [(7500000 + Nr*10000 + int(df_hz)*5 + int(snr*100) + i, Nr, wf, snr, df_hz) for i in range(60)]
                        res = list(ex.map(run_trial_p6b, tasks))
                        fo, fs = float(np.mean([r[0] for r in res])), float(np.mean([r[1] for r in res]))
                        out["results"][key][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_PTRS_DCT_R3": round(fs, 4)}
                        print(f"[{key} | {wf:10s} | SNR {snr:4.1f}dB] Oracle={fo:.4f} | Steelman={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p6b_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
