#!/usr/bin/env python3
"""Round 25 Probe P6d: Unclamped Exact Wiener-DCT MAP + Unwrapped Block-LMMSE PT-RS Check.

Fixes the 1/sqrt(N) orthonormal-basis step-clamp artifact found in P6/P6b/P6c (`clip(step, -0.6, 0.6)` on
orthonormal DCT-II basis B limited |Delta phi| to 0.6/sqrt(N) = 0.04 rad/step!) and equips Steelman with:
  1. Per-block 4-user LMMSE complex gain estimation across 6 guarded ISI-free pilot blocks + temporal phase unwrapping
     + linear interpolation initialization (`phi_init`), carried forward across all R3 outer iterations;
  2. Exact discrete Wiener DCT-II inverse-eigenvalue MAP prior + phase-domain step damping (`max |Delta phi| <= 0.8 rad`);
  3. Tested on BOTH TrueCSI (diagnosing P6b/P6c) and EstCSI (diagnosing P6 with pilot channel estimation + R3 NOMP).
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys
from p2_td_lowbit_mumimo_dd_ul import build_user_channel_matrix
from p2e_p3b_p4b_closeout import est_user_subset_nomp_fine
from p4_td_ul_pa_aclr_64qam import mod_64qam
import p6_td_mumimo_ue_pn_pa_tasin26 as p6


def joint_multiuser_wiener_dct_gn_fixed(Y_rx, H_users, x_ref_users, sigma2_eff, sig_step, B_dct, c_init=None, n_gn=6):
    """Unclamped Joint K-user Wiener DCT-II MAP Gauss-Newton phase-noise estimator."""
    K, Nr, N_obs, N_col = H_users.shape
    D_ord = B_dct.shape[1]
    c_vec = np.zeros(K * D_ord, dtype=np.float64) if (c_init is None) else c_init.copy()

    # Exact discrete Wiener process inverse eigenvalues on orthonormal DCT-II basis B_dct (size N_col):
    d_idx = np.arange(D_ord, dtype=np.float64)
    lam_inv_1 = np.zeros(D_ord, dtype=np.float64)
    lam_inv_1[0] = 1e-4  # flat prior on CPE c_0
    lam_inv_1[1:] = 2.0 * (1.0 - np.cos(math.pi * d_idx[1:] / N_col)) / max(sig_step ** 2, 1e-8)
    prior_prec = sigma2_eff * np.tile(lam_inv_1, K)

    M_k = H_users * x_ref_users[:, None, None, :]
    for _ in range(n_gn):
        Y_pred = np.zeros((Nr, N_obs), dtype=np.complex128)
        J_cols = []
        for k in range(K):
            phi_k = B_dct @ c_vec[k*D_ord:(k+1)*D_ord]
            ep = np.exp(1j * phi_k)
            Mk_ep = M_k[k] * ep[None, None, :]
            Y_pred += np.sum(Mk_ep, axis=-1)
            J_cols.append((1j * (Mk_ep @ B_dct)).reshape(Nr * N_obs, D_ord))
        J_mat = np.hstack(J_cols)
        res = (Y_rx - Y_pred).reshape(-1)
        JHJ = np.real(J_mat.conj().T @ J_mat) + np.diag(prior_prec)
        rhs = np.real(J_mat.conj().T @ res) - prior_prec * c_vec
        step = np.linalg.solve(JHJ, rhs)
        # Phase-space trust region: max_n |Delta phi_k[n]| <= 0.75 rad (NEVER clamp c_0 in 1/sqrt(N) space!)
        max_dphi = max(float(np.max(np.abs(B_dct @ step[k*D_ord:(k+1)*D_ord]))) for k in range(K))
        alpha = min(1.0, 0.75 / max(max_dphi, 1e-8))
        c_vec += alpha * step
        if max_dphi * alpha < 1e-3:
            break

    phis = np.array([B_dct @ c_vec[k*D_ord:(k+1)*D_ord] for k in range(K)])
    return phis, c_vec


def est_joint_nomp_16(Y_deq, X_td, mask_idx, K=4, L_max=4, total_paths=12):
    """Joint multi-user 3D-NOMP selecting globally strongest (k, l, nu, theta) atom at each step."""
    Nr, N = Y_deq.shape
    n_idx = np.arange(N, dtype=np.float64)
    sin_grid = np.linspace(-0.95, 0.95, 64)
    A_ang = p6.ula_steer(Nr, sin_grid) * math.sqrt(Nr)
    nu_grid = np.linspace(-2.0, 2.0, 81)
    D_nu = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * (n_idx[None, :] / N))
    X_sh = np.zeros((K, L_max, N), dtype=np.complex128)
    for k in range(K):
        for l in range(L_max):
            X_sh[k, l] = X_td[k] if l == 0 else np.concatenate([np.zeros(l, dtype=np.complex128), X_td[k, :-l]])
    R_res = Y_deq[:, mask_idx].copy()
    atoms, basis = [], []
    cnt_k = [0] * K
    for _ in range(total_paths):
        B_sp = A_ang.conj().T @ R_res
        best_v, best_p = -1.0, None
        for k in range(K):
            if cnt_k[k] >= 4:
                continue
            for l in range(L_max):
                xl = X_sh[k, l, mask_idx]
                den = Nr * float(np.sum(np.abs(xl) ** 2)) + 1e-9
                sc = (np.abs((B_sp * np.conj(xl)[None, :]) @ D_nu[:, mask_idx].conj().T) ** 2) / den
                im = int(np.argmax(sc))
                if float(sc.flat[im]) > best_v:
                    ia, inu = divmod(im, len(nu_grid))
                    best_v = float(sc.flat[im])
                    best_p = [k, l, float(nu_grid[inu]), float(sin_grid[ia])]
        kb, lb, nub, stb = best_p
        cnt_k[kb] += 1
        xl = X_sh[kb, lb, mask_idx]
        for ss in [0.5, 0.1]:
            stc = np.clip(stb + ss * np.linspace(-0.04, 0.04, 9), -0.99, 0.99)
            Ac = p6.ula_steer(Nr, stc) * math.sqrt(Nr)
            dc = np.exp(1j * 2.0 * np.pi * nub * (n_idx[mask_idx] / N)) * xl
            stb = float(stc[int(np.argmax(np.abs(Ac.conj().T @ (R_res @ np.conj(dc)))))])
            nuc = nub + ss * np.linspace(-0.08, 0.08, 9)
            arc = p6.ula_steer(Nr, stb)[:, 0] * math.sqrt(Nr)
            rp = arc.conj() @ R_res
            Dc = np.exp(1j * 2.0 * np.pi * nuc[:, None] * (n_idx[None, mask_idx] / N)) * xl[None, :]
            nub = float(nuc[int(np.argmax(np.abs(Dc.conj() @ rp)))])
        arf = p6.ula_steer(Nr, stb)[:, 0] * math.sqrt(Nr)
        sigf = np.exp(1j * 2.0 * np.pi * nub * (n_idx[mask_idx] / N)) * xl
        atoms.append((kb, lb, nub, stb))
        basis.append((arf[:, None] * sigf[None, :]).reshape(-1))
        Bm = np.column_stack(basis)
        gs, _, _, _ = np.linalg.lstsq(Bm, Y_deq[:, mask_idx].reshape(-1), rcond=None)
        R_res = (Y_deq[:, mask_idx].reshape(-1) - Bm @ gs).reshape(Nr, -1)
    Bm = np.column_stack(basis)
    gs, _, _, _ = np.linalg.lstsq(Bm, Y_deq[:, mask_idx].reshape(-1), rcond=None)
    paths = {k: [] for k in range(K)}
    for (kb, lb, nub, stb), gv in zip(atoms, gs):
        paths[kb].append((lb, nub, stb, complex(gv)))
    return np.stack([build_user_channel_matrix(Nr, N, paths[k]) for k in range(K)], axis=0)


def init_unwrapped_block_ptrs(Y_rx, H_users, x_pil_pa, blk_obs_list, blk_centers, N, sigma2_w):
    """Closed-form per-block K-user LMMSE complex gain + temporal unwrap + linear interpolation across frame."""
    K, Nr, _, _ = H_users.shape
    B_cnt = len(blk_obs_list)
    thetas = np.zeros((K, B_cnt), dtype=np.float64)
    for bi, obs_idx in enumerate(blk_obs_list):
        A_cols = []
        for k in range(K):
            ak = np.einsum("mnl,l->mn", H_users[k][:, obs_idx, :], x_pil_pa[k]).reshape(-1)
            A_cols.append(ak)
        A_b = np.column_stack(A_cols)  # (Nr * L_b, K)
        y_b = Y_rx[:, obs_idx].reshape(-1)
        z_hat = np.linalg.solve(A_b.conj().T @ A_b + (sigma2_w + 0.01) * np.eye(K), A_b.conj().T @ y_b)
        thetas[:, bi] = np.angle(z_hat)
    phis_init = np.zeros((K, N), dtype=np.float64)
    n_grid = np.arange(N, dtype=np.float64)
    for k in range(K):
        th_unw = np.unwrap(thetas[k])
        phis_init[k] = np.interp(n_grid, blk_centers, th_unw)
    return phis_init


def run_trial_p6d(args):
    seed, mode, Nr, wf_name, snr_db, df_hz = args
    rng = np.random.default_rng(seed)
    K, N_data, L_max = 4, 171, 4

    if mode == "TrueCSI":
        # 6 guarded 7-sample DFT pilot blocks (19.7% overhead, matching P6c)
        N = 171 + 42
        blk_starts = [0, 39, 78, 117, 156, 206]
        pil_mask = np.zeros(N, dtype=bool)
        blk_obs_list, blk_centers, all_clean = [], [], []
        pilot_td = np.zeros((K, N), dtype=np.complex128)
        F4 = np.fft.fft(np.eye(4), norm="ortho") * 2.0
        for b_s in blk_starts:
            pil_mask[b_s:b_s + 7] = True
            obs = list(range(b_s + 3, b_s + 7))
            blk_obs_list.append(np.array(obs))
            all_clean.extend(obs)
            blk_centers.append(b_s + 4.5)
            for k in range(K):
                seq4 = F4[k]
                pilot_td[k, b_s:b_s + 3] = seq4[-3:]
                pilot_td[k, b_s + 3:b_s + 7] = seq4
    else:
        # EstCSI: 4 equispaced guarded 16-sample Chu clusters (3 CP + 16 seq = 19 * 4 = 76 samples, 4k+l strictly delay-orthogonal across K=4, L_max=4!)
        N = 171 + 76  # 247
        blk_starts = [0, 76, 152, 228]  # spacing 76 -> grating lobe 247/76 = 3.25 > 2.0!
        pil_mask = np.zeros(N, dtype=bool)
        blk_obs_list, blk_centers, all_clean = [], [], []
        pilot_td = np.zeros((K, N), dtype=np.complex128)
        m_c = np.arange(16, dtype=np.float64)
        base_chu = np.exp(1j * math.pi * (m_c ** 2) / 16.0)
        for ci, b_s in enumerate(blk_starts):
            pil_mask[b_s:b_s + 19] = True
            obs = list(range(b_s + 3, b_s + 19))
            blk_obs_list.append(np.array(obs))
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

    # Oracle (True H + True phi + Kim-Stuber PA R3)
    H_ora_eff = H_true * (np.exp(1j * phi_true)[:, None, None, :] * Bg)
    ok_o, s_o = p6.run_pic_64qam_pn(Y, H_ora_eff, U_tx, pp / Bg, data_idx, ib, sigma2_w + 0.02, 2)
    X_re_o = pilot_td.copy()
    for k in range(K):
        X_re_o[k, data_idx] = U_tx @ s_o[k]
    D_nl_o = np.array([p6.ue_rapp_pa(X_re_o[k], 5.5) - Bg * X_re_o[k] for k in range(K)])
    Y_ora_c = Y - sum(np.einsum("mnl,l->mn", H_true[k] * np.exp(1j * phi_true[k])[None, None, :], D_nl_o[k]) for k in range(K))
    ok_o, _ = p6.run_pic_64qam_pn(Y_ora_c, H_ora_eff, U_tx, pilot_td, data_idx, ib, sigma2_w + 0.003, 2)

    # Steelman (Unclamped Wiener DCT-MAP + Unwrapped Block-LMMSE Init + R3)
    D_full = 13
    B_full = p6.make_dct_basis(N, D_full)
    if mode == "TrueCSI":
        H_work = H_true
    else:
        H_work = est_joint_nomp_16(Y, pp, clean_idx, K=K, L_max=L_max, total_paths=12)

    phis_init = init_unwrapped_block_ptrs(Y, H_work, pp, blk_obs_list, blk_centers, N, sigma2_w)
    D_init = 6 if mode == "TrueCSI" else 4
    B_init = p6.make_dct_basis(N, D_init)
    c_init_small = np.concatenate([B_init.T @ phis_init[k] for k in range(K)])
    ph_h, c_small = joint_multiuser_wiener_dct_gn_fixed(Y[:, clean_idx], H_work[:, :, clean_idx, :], pp, sigma2_w + 0.02, sig_step, B_init, c_init=c_init_small, n_gn=6)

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
        ph_h, c_full = joint_multiuser_wiener_dct_gn_fixed(Y, H_work, X_soft_pa, sigma2_w + 0.015, sig_step, B_full, c_init=c_full, n_gn=5)
        if mode == "EstCSI":
            X_air_hat = X_soft_pa * np.exp(1j * ph_h)
            H_work = est_joint_nomp_16(Y, X_air_hat, np.arange(N), K=K, L_max=L_max, total_paths=12)
            c_full = np.concatenate([B_full.T @ ph_h[k] for k in range(K)])
        # Kim-Stuber PA cancellation
        D_nl_s = X_soft_pa - Bg * Xs
        Y_st_c = Y - sum(np.einsum("mnl,l->mn", H_work[k] * np.exp(1j * ph_h[k])[None, None, :], D_nl_s[k]) for k in range(K))
        H_st_eff = H_work * (np.exp(1j * ph_h)[:, None, None, :] * Bg)
        ok_s, ss = p6.run_pic_64qam_pn(Y_st_c, H_st_eff, U_tx, pilot_td, data_idx, ib, sigma2_w + 0.005, 2)
        if all(ok_s):
            break

    return sum(not x for x in ok_o) / 4.0, sum(not x for x in ok_s) / 4.0


def main():
    if "--smoke" in sys.argv:
        t0 = time.time()
        r1 = run_trial_p6d((7900001, "TrueCSI", 4, "AFDM", 21.0, 1500.0))
        r2 = run_trial_p6d((7900002, "EstCSI", 4, "AFDM", 21.0, 1500.0))
        print(f"SMOKE OK in {time.time()-t0:.2f}s: TrueCSI={r1}, EstCSI={r2}")
        return

    t0 = time.time()
    workers = min(16, os.cpu_count() or 4)
    n_trials = 60
    out = {"_argv": sys.argv, "_config": {"n_trials": n_trials}, "results": {}}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for mode, Nr in [("TrueCSI", 4), ("TrueCSI", 8), ("EstCSI", 4), ("EstCSI", 8)]:
            for df_hz in [1500.0, 3000.0]:
                key = f"{mode}_Nr{Nr}_PN{int(df_hz)}Hz"
                out["results"][key] = {}
                for wf in ["AFDM", "DFT-s-OFDM"]:
                    out["results"][key][wf] = {}
                    for snr in [18.0, 21.0, 24.0]:
                        tasks = [(8100000 + (0 if mode == "TrueCSI" else 500000) + Nr*10000 + int(df_hz)*5 + int(snr*100) + i, mode, Nr, wf, snr, df_hz) for i in range(n_trials)]
                        res = list(ex.map(run_trial_p6d, tasks))
                        fo, fs = float(np.mean([r[0] for r in res])), float(np.mean([r[1] for r in res]))
                        out["results"][key][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_UnclampedWiener_R3": round(fs, 4)}
                        print(f"[P6d {key:22s} | {wf:10s} | SNR {snr:4.1f}dB] Oracle={fo:.4f} | Steelman={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p6d_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
