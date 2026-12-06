#!/usr/bin/env python3
"""Round 25 Probe P6c: Definitive Guarded ISI-Free PT-RS + R1 Prior-Reg Sweep on Multi-User UE Phase Noise + PA.

Eliminates PT-RS inter-symbol data interference by using 6 equispaced guarded 4-user orthogonal DFT mini-blocks
(3 CP + 4 DFT = 7 samples * 6 = 42 samples, 19.7% overhead, ZERO data ISI on all 24 clean 4-user pilot rows!)
and sweeps R1 regularization lambda_reg in {0.002, 0.02, 0.2} for Joint K-User DCT-MAP Gauss-Newton + 4-round R3!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys
from p2_td_lowbit_mumimo_dd_ul import build_user_channel_matrix
from p4_td_ul_pa_aclr_64qam import mod_64qam
import p6_td_mumimo_ue_pn_pa_tasin26 as p6


def run_trial_p6c(args):
    seed, Nr, wf_name, snr_db, df_hz = args
    rng = np.random.default_rng(seed)
    K, N_data, L_max = 4, 171, 4
    N = 171 + 42  # 213 samples (6 guarded 7-sample blocks, spacing ~41 -> tracks 5+ cycles across frame cleanly!)
    blk_starts = [0, 39, 78, 117, 156, 206]
    pil_mask = np.zeros(N, dtype=bool)
    clean_obs = []
    pilot_td = np.zeros((K, N), dtype=np.complex128)
    F4 = np.fft.fft(np.eye(4), norm="ortho") * 2.0  # unit modulus |F4[k,n]| = 1.0!
    for b_s in blk_starts:
        pil_mask[b_s:b_s + 7] = True
        clean_obs.extend(range(b_s + 3, b_s + 7))
        for k in range(K):
            seq4 = F4[k]
            pilot_td[k, b_s:b_s + 3] = seq4[-3:]
            pilot_td[k, b_s + 3:b_s + 7] = seq4
    data_idx = np.flatnonzero(~pil_mask)
    clean_idx = np.array(clean_obs)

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
    sig_step = math.sqrt(2.0 * math.pi * df_hz / 7.68e6)

    H_true = np.zeros((K, Nr, N, N), dtype=np.complex128)
    phi_true = np.zeros((K, N), dtype=np.float64)
    for k in range(K):
        angs = rng.uniform(-0.85, 0.85, size=3); dels = rng.choice(L_max, size=3, replace=False)
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt([0.55, 0.30, 0.15])
        H_true[k] = build_user_channel_matrix(Nr, N, [(int(dels[j]), float(rng.uniform(-1.0, 1.0)), float(angs[j]), complex(gs[j])) for j in range(3)])
        phi_true[k] = np.cumsum(rng.normal(0.0, sig_step, size=N))

    ib = rng.integers(0, 2, size=(K, 2, 256), dtype=np.uint8)
    Xid = pilot_td.copy()
    for k in range(K):
        Xid[k, data_idx] = U_tx @ mod_64qam(np.concatenate([encode_ldpc_sys(ib[k, 0]), encode_ldpc_sys(ib[k, 1]), np.zeros(2, dtype=np.uint8)]))
    Xpa = np.array([p6.ue_rapp_pa(Xid[k], 5.5) for k in range(K)])
    Y = sum(np.einsum("mnl,l->mn", H_true[k], Xpa[k] * np.exp(1j * phi_true[k])) for k in range(K)) + (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)

    Bg = 0.922 * np.exp(1j * 0.031)
    pp = np.array([p6.ue_rapp_pa(pilot_td[k], 5.5) for k in range(K)])

    # Oracle
    ok_o, s_o = p6.run_pic_64qam_pn(Y, H_true * (np.exp(1j * phi_true)[:, None, None, :] * Bg), U_tx, pp / Bg, data_idx, ib, sigma2_w + 0.015, 3)

    # Steelman: R1 sweep over DCT prior_reg scale in {0.002, 0.02, 0.2} using ZERO-ISI clean_idx initialization!
    B6 = p6.make_dct_basis(N, 6)
    B11 = p6.make_dct_basis(N, 11)
    best_st_err = 1.0
    for reg_sc in [0.002, 0.02, 0.2]:
        ph_h, _ = p6.joint_multiuser_dct_pn_gn(Y[:, clean_idx], H_true[:, :, clean_idx, :], pp, reg_sc, B6, n_gn=8)
        cc = None
        for _ in range(4):
            ok_s, ss = p6.run_pic_64qam_pn(Y, H_true * (np.exp(1j * ph_h)[:, None, None, :] * Bg), U_tx, pp / Bg, data_idx, ib, sigma2_w + 0.02, 2)
            if all(ok_s):
                break
            Xs = pilot_td.copy()
            for k in range(K):
                Xs[k, data_idx] = U_tx @ ss[k]
            ph_h, cc = p6.joint_multiuser_dct_pn_gn(Y, H_true, np.array([p6.ue_rapp_pa(Xs[k], 5.5) for k in range(K)]), reg_sc, B11, phi_init=cc, n_gn=5)
        err_s = sum(not x for x in ok_s) / 4.0
        if err_s < best_st_err:
            best_st_err = err_s
            if best_st_err == 0.0:
                break

    return sum(not x for x in ok_o) / 4.0, best_st_err


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    out = {"_argv": sys.argv, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for Nr in [4, 8]:
            for df_hz in [1500.0, 3000.0]:
                key = f"Nr{Nr}_PN{int(df_hz)}Hz"
                out["results"][key] = {}
                for wf in ["AFDM", "DFT-s-OFDM"]:
                    out["results"][key][wf] = {}
                    for snr in [18.0, 21.0, 24.0]:
                        tasks = [(7900000 + Nr*10000 + int(df_hz)*5 + int(snr*100) + i, Nr, wf, snr, df_hz) for i in range(60)]
                        res = list(ex.map(run_trial_p6c, tasks))
                        fo, fs = float(np.mean([r[0] for r in res])), float(np.mean([r[1] for r in res]))
                        out["results"][key][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_GuardedPTRS_R1R3": round(fs, 4)}
                        print(f"[P6c {key} | {wf:10s} | SNR {snr:4.1f}dB] Oracle={fo:.4f} | Steelman_GuardedPTRS={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p6c_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
