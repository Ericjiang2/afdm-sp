#!/usr/bin/env python3
"""Round 25 Probe P6e: Textbook Per-Burst Chu Impulse Response Polar Unwrap & Reference-Tap De-Spun NOMP
on EstCSI_Nr4 (testing whether P6d's EstCSI_Nr4 floor 0.2958 vs Oracle 0.0083 survives non-Fourier burst channel estimation!).

Tests TWO upgraded textbook Steelmen on exact P6d EstCSI_Nr4 seeds (PN = 1000 Hz, 1500 Hz, 3000 Hz):
  1. Steelman_RefTapDeSpunNOMP_R3: Per-burst 16-point Chu circular correlation -> extract strongest tap's
     unwrapped phase trajectory across the 4 bursts -> de-spin each user's pilot before 3D-NOMP ->
     Unclamped Wiener DCT-MAP GN + 3 outer rounds of R3!
  2. Steelman_Burst2TapDoppler_R3: Exact 4-burst circular Chu tap LS + linear phase-slope fit per (k, l) tap
     (gauge-invariant common phase-drift absorption!) + Unclamped Wiener DCT-MAP GN + 3 outer rounds of R3!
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


def est_burst_chu_taps(Y_rx, pilot_pa_0, blk_obs_list, K=4, L_max=4):
    """Exact 16-point circular Chu correlation per burst -> h_hat[ci, k, m, l] for ci=0..3, k=0..3, m=0..Nr-1, l=0..3."""
    B_cnt = len(blk_obs_list)
    Nr = Y_rx.shape[0]
    # Note: in burst ci, pilot_td[k, obs] = base_chu * exp(j 2pi (4k) m / 16), constant modulus -> PA scales by constant Gp!
    Gp = p6.ue_rapp_pa(np.array([1.0 + 0.0j]), 5.5)[0]
    m_c = np.arange(16, dtype=np.float64)
    base_chu = np.exp(1j * math.pi * (m_c ** 2) / 16.0)
    # Build exact 16 x 16 circular shift matrix of base_chu * Gp:
    C_mat = np.zeros((16, 16), dtype=np.complex128)
    for k in range(K):
        seq = (base_chu * np.exp(1j * 2.0 * math.pi * (k * 4) * m_c / 16.0)) * Gp
        for l in range(L_max):
            C_mat[:, 4 * k + l] = np.roll(seq, l)
    h_bursts = np.zeros((B_cnt, K, Nr, L_max), dtype=np.complex128)
    for ci, obs in enumerate(blk_obs_list):
        # Y_rx[:, obs] is Nr x 16 = H_16 @ C_mat.T => Y_rx[:, obs].T = C_mat @ H_16.T!
        H_16 = np.linalg.solve(C_mat, Y_rx[:, obs].T).T  # (Nr, 16) exact!
        for k in range(K):
            h_bursts[ci, k] = H_16[:, 4*k:4*k + L_max]
    return h_bursts


def build_h_from_burst_tap_unwrap(h_bursts, blk_centers, N, sigma2_w):
    """Per-(k, l) spatial rank-1 SVD + unwrapped linear Doppler fit + residual common phase extraction."""
    B_cnt, K, Nr, L_max = h_bursts.shape
    H_est = np.zeros((K, Nr, N, N), dtype=np.complex128)
    phis_res = np.zeros((K, N), dtype=np.float64)
    n_grid = np.arange(N, dtype=np.float64)
    t_c = blk_centers - np.mean(blk_centers)
    t_var = float(np.sum(t_c ** 2))

    for k in range(K):
        # Reference tap for common Wiener curvature initialization:
        tap_pwr = np.sum(np.abs(h_bursts[:, k]) ** 2, axis=(0, 1))  # (L_max,)
        l_ref = int(np.argmax(tap_pwr))
        paths_k = []
        ref_res_knots = np.zeros(B_cnt, dtype=np.float64)
        for l in range(L_max):
            if tap_pwr[l] < 0.9 * Nr * sigma2_w:
                continue
            M_l = h_bursts[:, k, :, l].T  # (Nr, B_cnt)
            # Dominant spatial vector u_l across bursts (phase-aligned to burst 0!):
            U_s, s_vals, Vt = np.linalg.svd(M_l, full_matrices=False)
            u_sp = U_s[:, 0]  # unit norm (Nr,)
            z_t = u_sp.conj() @ M_l  # (B_cnt,) complex temporal evolution of tap l!
            ph_unw = np.unwrap(np.angle(z_t))
            # Linear slope omega_l (rad/sample) + intercept ph0:
            slope = float(np.sum(t_c * (ph_unw - np.mean(ph_unw))) / t_var)
            ph_at_0 = float(np.mean(ph_unw) - slope * np.mean(blk_centers))
            amp = float(np.mean(np.abs(z_t)))
            nu_hat = slope * N / (2.0 * math.pi)
            g_vec = u_sp * (amp * np.exp(1j * ph_at_0))
            # Build exact rank-1 tap matrix H_est[k, m, n, n-l] = g_vec[m] * exp(j * 2pi * nu_hat * n / N)!
            dop = np.exp(1j * 2.0 * math.pi * nu_hat * (n_grid / N))
            cols = (np.arange(N) - l) % N
            H_est[k, :, np.arange(N), cols] += dop[:, None] * g_vec[None, :]
            if l == l_ref:
                ref_res_knots = ph_unw - (ph_at_0 + slope * blk_centers)
        phis_res[k] = np.interp(n_grid, blk_centers, ref_res_knots)
    return H_est, phis_res


def run_trial_p6e(args):
    seed, Nr, wf_name, snr_db, df_hz = args
    rng = np.random.default_rng(seed)
    K, N_data, L_max = 4, 171, 4
    N = 171 + 76  # 247 (exact match to P6d EstCSI!)
    blk_starts = [0, 76, 152, 228]
    pil_mask = np.zeros(N, dtype=bool)
    blk_obs_list, blk_centers, all_clean = [], [], []
    pilot_td = np.zeros((K, N), dtype=np.complex128)
    m_c = np.arange(16, dtype=np.float64)
    base_chu = np.exp(1j * math.pi * (m_c ** 2) / 16.0)
    for b_s in blk_starts:
        pil_mask[b_s:b_s + 19] = True
        obs = np.array(range(b_s + 3, b_s + 19))
        blk_obs_list.append(obs)
        all_clean.extend(obs)
        blk_centers.append(b_s + 10.5)
        for k in range(K):
            seq = base_chu * np.exp(1j * 2.0 * math.pi * (k * 4) * m_c / 16.0)
            pilot_td[k, b_s:b_s + 3] = seq[-3:]
            pilot_td[k, b_s + 3:b_s + 19] = seq

    data_idx = np.flatnonzero(~pil_mask)
    clean_idx = np.array(all_clean)
    blk_centers = np.array(blk_centers, dtype=np.float64)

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

    # Upgraded Steelman: Per-Burst Chu Tap Unwrap + Gauge-Invariant Residual Phase Init + Unclamped Wiener DCT-MAP GN + R3!
    h_bursts = est_burst_chu_taps(Y, pp, blk_obs_list, K=K, L_max=L_max)
    H_work, ph_h = build_h_from_burst_tap_unwrap(h_bursts, blk_centers, N, sigma2_w)
    B_init = p6.make_dct_basis(N, 6)
    B_full = p6.make_dct_basis(N, 13)
    c_init_s = np.concatenate([B_init.T @ ph_h[k] for k in range(K)])
    ph_h, _ = p6d.joint_multiuser_wiener_dct_gn_fixed(Y[:, clean_idx], H_work[:, :, clean_idx, :], pp, sigma2_w + 0.02, sig_step, B_init, c_init=c_init_s, n_gn=6)
    c_full = np.concatenate([B_full.T @ ph_h[k] for k in range(K)])

    for outer in range(3):
        H_st_eff = H_work * (np.exp(1j * ph_h)[:, None, None, :] * Bg)
        ok_s, ss = p6.run_pic_64qam_pn(Y, H_st_eff, U_tx, pp / Bg, data_idx, ib, sigma2_w + (0.025 if outer == 0 else 0.008), 2)
        if all(ok_s):
            break
        Xs = pilot_td.copy()
        for k in range(K):
            Xs[k, data_idx] = U_tx @ ss[k]
        X_soft_pa = np.array([p6.ue_rapp_pa(Xs[k], 5.5) for k in range(K)])
        ph_h, c_full = p6d.joint_multiuser_wiener_dct_gn_fixed(Y, H_work, X_soft_pa, sigma2_w + 0.015, sig_step, B_full, c_init=c_full, n_gn=5)
        X_air_hat = X_soft_pa * np.exp(1j * ph_h)
        H_work = p6d.est_joint_nomp_16(Y, X_air_hat, np.arange(N), K=K, L_max=L_max, total_paths=12)
        c_full = np.concatenate([B_full.T @ ph_h[k] for k in range(K)])
        D_nl_s = X_soft_pa - Bg * Xs
        Y_st_c = Y - sum(np.einsum("mnl,l->mn", H_work[k] * np.exp(1j * ph_h[k])[None, None, :], D_nl_s[k]) for k in range(K))
        H_st_eff = H_work * (np.exp(1j * ph_h)[:, None, None, :] * Bg)
        ok_s, ss = p6.run_pic_64qam_pn(Y_st_c, H_st_eff, U_tx, pilot_td, data_idx, ib, sigma2_w + 0.005, 2)
        if all(ok_s):
            break

    return sum(not x for x in ok_o) / 4.0, sum(not x for x in ok_s) / 4.0


def main():
    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_trials = 60
    out = {"_argv": sys.argv, "_config": {"n_trials": n_trials}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for df_hz in [1000.0, 1500.0, 3000.0]:
            key = f"EstCSI_Nr4_PN{int(df_hz)}Hz"
            out["results"][key] = {}
            for wf in ["AFDM", "DFT-s-OFDM"]:
                out["results"][key][wf] = {}
                for snr in [18.0, 21.0, 24.0]:
                    tasks = [(8600000 + int(df_hz)*5 + int(snr*100) + i, 4, wf, snr, df_hz) for i in range(n_trials)]
                    res = list(ex.map(run_trial_p6e, tasks))
                    fo, fs = float(np.mean([r[0] for r in res])), float(np.mean([r[1] for r in res]))
                    out["results"][key][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_BurstTapUnwrap_R3": round(fs, 4)}
                    print(f"[P6e {key:22s} | {wf:10s} | SNR {snr:4.1f}dB] Oracle={fo:.4f} | Steelman_BurstUnwrap={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p6e_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
