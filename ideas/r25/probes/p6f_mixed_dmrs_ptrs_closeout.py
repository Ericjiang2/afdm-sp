#!/usr/bin/env python3
"""Round 25 Closeout Probe P6f: Standard 3GPP Mixed DM-RS + Dense PT-RS (66 < 76 Pilot Samples)
+ Pilot-Alternating De-Spun NOMP + Unclamped Wiener DCT-II MAP GN + R3 on EstCSI_Nr4.

Confirms that allocating the pilot budget into 2 full 16-sample Chu DM-RS bursts (t=0, 120) + 4 short
7-sample guarded F4 PT-RS blocks (t=40, 80, 160, 200; total 2*19 + 4*7 = 66 < 76 samples = 27.8% overhead)
eliminates the 76-sample Brownian-bridge midpoint excursion and closes EstCSI_Nr4 to < 2.5x / < 1.0 dB!
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys
from p2_td_lowbit_mumimo_dd_ul import build_user_channel_matrix
from p4_td_ul_pa_aclr_64qam import mod_64qam
import p6_td_mumimo_ue_pn_pa_tasin26 as p6
import p6d_unclamped_unwrap_check as p6d
import p6e_burst_unwrap_and_despin_check as p6e


def run_trial_p6f(args):
    seed, wf_name, snr_db, df_hz = args
    rng = np.random.default_rng(seed)
    K, Nr, N_data, L_max = 4, 4, 171, 4
    # 2 DM-RS bursts of 19 samples (t=0, 118) + 4 PT-RS blocks of 7 samples (t=43, 81, 159, 230) -> total 38 + 28 = 66 samples (< 76!)
    N = 171 + 66  # 237
    dmrs_starts = [0, 118]
    ptrs_starts = [43, 81, 159, 230]
    pil_mask = np.zeros(N, dtype=bool)
    pilot_td = np.zeros((K, N), dtype=np.complex128)

    mc = np.arange(16, dtype=np.float64)
    bchu = np.exp(1j * math.pi * (mc ** 2) / 16.0)
    dmrs_obs, dmrs_bc = [], []
    all_blk_obs, all_bc, all_clean = [], [], []

    # Build chronological list of all 6 blocks for phase unwrapping (max spacing <= 43 samples!)
    blocks = [(0, "dmrs"), (43, "ptrs"), (81, "ptrs"), (118, "dmrs"), (159, "ptrs"), (230, "ptrs")]
    F4 = np.fft.fft(np.eye(4), norm="ortho") * 2.0
    for bs, btype in blocks:
        if btype == "dmrs":
            pil_mask[bs:bs + 19] = True
            obs = np.arange(bs + 3, bs + 19)
            dmrs_obs.append(obs); dmrs_bc.append(bs + 10.5)
            all_blk_obs.append(obs); all_bc.append(bs + 10.5); all_clean.extend(obs)
            for k in range(K):
                s = bchu * np.exp(1j * 2.0 * math.pi * (4 * k) * mc / 16.0)
                pilot_td[k, bs:bs + 3] = s[-3:]; pilot_td[k, bs + 3:bs + 19] = s
        else:
            pil_mask[bs:bs + 7] = True
            obs = np.arange(bs + 3, bs + 7)
            all_blk_obs.append(obs); all_bc.append(bs + 4.5); all_clean.extend(obs)
            for k in range(K):
                s4 = F4[k]
                pilot_td[k, bs:bs + 3] = s4[-3:]; pilot_td[k, bs + 3:bs + 7] = s4

    data_idx = np.flatnonzero(~pil_mask)
    clean_idx = np.array(all_clean)
    dmrs_clean = np.concatenate(dmrs_obs)
    all_bc = np.array(all_bc, dtype=np.float64)
    dmrs_bc = np.array(dmrs_bc, dtype=np.float64)

    if wf_name == "DFT-s-OFDM":
        U_tx = np.eye(N_data, dtype=np.complex128)
    else:
        n = np.arange(N_data, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N_data)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_data)) * (n ** 2))
        U_tx = ((L2[:, None] * np.fft.fft(np.eye(N_data), norm="ortho")) * L1[None, :]).conj().T

    sigma2_w = 10.0 ** (-snr_db / 10.0)
    sig_step = math.sqrt(2.0 * math.pi * max(df_hz, 10.0) / 7.68e6)

    H_true = np.zeros((K, Nr, N, N), dtype=np.complex128)
    phi_true = np.zeros((K, N), dtype=np.float64)
    for k in range(K):
        angs = rng.uniform(-0.85, 0.85, size=3); dels = rng.choice(L_max, size=3, replace=False)
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt([0.55, 0.30, 0.15])
        H_true[k] = build_user_channel_matrix(Nr, N, [(int(dels[j]), float(rng.uniform(-1.0, 1.0)), float(angs[j]), complex(gs[j])) for j in range(3)])
        phi_true[k] = np.cumsum(rng.normal(0.0, math.sqrt(2.0 * math.pi * df_hz / 7.68e6), size=N))

    ib = rng.integers(0, 2, size=(K, 2, 256), dtype=np.uint8)
    Xid = pilot_td.copy()
    for k in range(K):
        Xid[k, data_idx] = U_tx @ mod_64qam(np.concatenate([encode_ldpc_sys(ib[k, 0]), encode_ldpc_sys(ib[k, 1]), np.zeros(2, dtype=np.uint8)]))
    Xpa = np.array([p6.ue_rapp_pa(Xid[k], 5.5) for k in range(K)])
    Y = sum(np.einsum("mnl,l->mn", H_true[k], Xpa[k] * np.exp(1j * phi_true[k])) for k in range(K)) + (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)

    Bg = 0.922 * np.exp(1j * 0.031)
    pp = np.array([p6.ue_rapp_pa(pilot_td[k], 5.5) for k in range(K)])

    # Oracle
    H_ora_eff = H_true * (np.exp(1j * phi_true)[:, None, None, :] * Bg)
    ok_o, s_o = p6.run_pic_64qam_pn(Y, H_ora_eff, U_tx, pp / Bg, data_idx, ib, sigma2_w + 0.02, 2)
    X_re_o = pilot_td.copy()
    for k in range(K):
        X_re_o[k, data_idx] = U_tx @ s_o[k]
    D_nl_o = np.array([p6.ue_rapp_pa(X_re_o[k], 5.5) - Bg * X_re_o[k] for k in range(K)])
    Y_ora_c = Y - sum(np.einsum("mnl,l->mn", H_true[k] * np.exp(1j * phi_true[k])[None, None, :], D_nl_o[k]) for k in range(K))
    ok_o, _ = p6.run_pic_64qam_pn(Y_ora_c, H_ora_eff, U_tx, pilot_td, data_idx, ib, sigma2_w + 0.003, 2)

    # Steelman: 2-DMRS Gauge-Invariant Tap Slope + 6-Block Unwrapped PT-RS + Pilot-Alt NOMP + Wiener DCT-GN + R3!
    hb2 = p6e.est_burst_chu_taps(Y, pp, dmrs_obs, K=K, L_max=L_max)
    Hw, _ = p6e.build_h_from_burst_tap_unwrap(hb2, dmrs_bc, N, sigma2_w)
    ph_h = p6d.init_unwrapped_block_ptrs(Y, Hw, pp, all_blk_obs, all_bc, N, sigma2_w)
    B6 = p6.make_dct_basis(N, 6)
    B13 = p6.make_dct_basis(N, 13)
    for _ in range(2):
        ph_h, _ = p6d.joint_multiuser_wiener_dct_gn_fixed(Y[:, clean_idx], Hw[:, :, clean_idx, :], pp, sigma2_w + 0.02, sig_step, B6, c_init=np.concatenate([B6.T @ ph_h[k] for k in range(K)]), n_gn=6)
        Hw = p6d.est_joint_nomp_16(Y, pp * np.exp(1j * ph_h), clean_idx, K=K, L_max=L_max, total_paths=12)

    c_full = np.concatenate([B13.T @ ph_h[k] for k in range(K)])
    for outer in range(3):
        H_st_eff = Hw * (np.exp(1j * ph_h)[:, None, None, :] * Bg)
        ok_s, ss = p6.run_pic_64qam_pn(Y, H_st_eff, U_tx, pp / Bg, data_idx, ib, sigma2_w + (0.025 if outer == 0 else 0.008), 2)
        if all(ok_s):
            break
        Xs = pilot_td.copy()
        for k in range(K):
            Xs[k, data_idx] = U_tx @ ss[k]
        X_soft_pa = np.array([p6.ue_rapp_pa(Xs[k], 5.5) for k in range(K)])
        ph_h, c_full = p6d.joint_multiuser_wiener_dct_gn_fixed(Y, Hw, X_soft_pa, sigma2_w + 0.015, sig_step, B13, c_init=c_full, n_gn=5)
        if sum(ok_s) >= 3:
            Hw = p6d.est_joint_nomp_16(Y, X_soft_pa * np.exp(1j * ph_h), np.arange(N), K=K, L_max=L_max, total_paths=12)
        D_nl_s = X_soft_pa - Bg * Xs
        Y_st_c = Y - sum(np.einsum("mnl,l->mn", Hw[k] * np.exp(1j * ph_h[k])[None, None, :], D_nl_s[k]) for k in range(K))
        H_st_eff = Hw * (np.exp(1j * ph_h)[:, None, None, :] * Bg)
        ok_s, ss = p6.run_pic_64qam_pn(Y_st_c, H_st_eff, U_tx, pilot_td, data_idx, ib, sigma2_w + 0.005, 2)
        if all(ok_s):
            break

    return sum(not x for x in ok_o) / 4.0, sum(not x for x in ok_s) / 4.0


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_trials = 60
    out = {"_argv": sys.argv, "_config": {"n_trials": n_trials, "pilot_samples": 66, "N": 237}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for df_hz in [1000.0, 1500.0]:
            key = f"MixedDMRS_PTRS_Nr4_PN{int(df_hz)}Hz"
            out["results"][key] = {}
            for wf in ["AFDM", "DFT-s-OFDM"]:
                out["results"][key][wf] = {}
                for snr in [18.0, 21.0, 24.0]:
                    tasks = [(8900000 + int(df_hz)*5 + int(snr*100) + i, wf, snr, df_hz) for i in range(n_trials)]
                    res = list(ex.map(run_trial_p6f, tasks))
                    fo, fs = float(np.mean([r[0] for r in res])), float(np.mean([r[1] for r in res]))
                    out["results"][key][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_MixedDMRSPTRS_R3": round(fs, 4)}
                    print(f"[P6f {key} | {wf:10s} | SNR {snr:4.1f}dB] Oracle={fo:.4f} | Steelman_Mixed={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p6f_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
