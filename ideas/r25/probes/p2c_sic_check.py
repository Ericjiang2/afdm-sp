#!/usr/bin/env python3
"""Round 25 Probe P2c: Proper Strong-User SIC + Per-User 3D-NOMP Steelman Check on 3/4-bit Near-Far MU-MIMO Uplink.

Tests whether fixing greedy 3D-NOMP's strong-user capture (enforcing per-user pilot NOMP + decoding +12 dB
strong users first, reconstructing Probit conditional input after cancelling decoded strong users, then
running weak-user 3D-NOMP + R3) closes the Oracle-vs-Steelman gap on 3-bit and 4-bit ADCs.
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p2_td_lowbit_mumimo_dd_ul import (
    ula_steer, build_user_channel_matrix, quantize_bbit, probit_posterior_input,
    run_pic_2bit, encode_ldpc_sys, mod_16qam
)


def est_user_subset_nomp(Y_deq, X_td, mask_idx, user_ids, L_max=4, P_per_user=3):
    """Per-user budgeted 3D-NOMP over user_ids so strong-user quantization harmonics cannot starve weak users."""
    Nr, N = Y_deq.shape
    n_idx = np.arange(N, dtype=np.float64)
    sin_grid = np.linspace(-0.95, 0.95, 64)
    A_ang = ula_steer(Nr, sin_grid) * math.sqrt(Nr)
    nu_grid = np.linspace(-2.0, 2.0, 17)
    D_nu = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * (n_idx[None, :] / N))

    X_sh = {}
    for k in user_ids:
        X_sh[k] = np.zeros((L_max, N), dtype=np.complex128)
        for l in range(L_max):
            if l == 0:
                X_sh[k][l] = X_td[k]
            else:
                X_sh[k][l, l:] = X_td[k, :-l]

    R_res = Y_deq[:, mask_idx].copy()
    atoms = []
    basis = []
    # Extract P_per_user paths per user in user_ids sequentially (strongest first)
    for k in user_ids:
        for _ in range(P_per_user):
            B_sp = A_ang.conj().T @ R_res
            best_val, best_p = -1.0, None
            for l in range(L_max):
                xk_l = X_sh[k][l, mask_idx]
                denom = Nr * float(np.sum(np.abs(xk_l) ** 2)) + 1e-9
                corr = (B_sp * np.conj(xk_l)[None, :]) @ D_nu[:, mask_idx].conj().T
                scores = (np.abs(corr) ** 2) / denom
                idx_max = int(np.argmax(scores))
                val = float(scores.flat[idx_max])
                if val > best_val:
                    ia, inu = divmod(idx_max, len(nu_grid))
                    best_val = val
                    best_p = [k, l, float(nu_grid[inu]), float(sin_grid[ia])]
            k_b, l_b, nu_b, st_b = best_p
            xk_l = X_sh[k_b][l_b, mask_idx]
            for step_scale in [1.0, 0.25, 0.06]:
                st_cand = np.clip(st_b + step_scale * np.linspace(-0.04, 0.04, 9), -0.99, 0.99)
                A_c = ula_steer(Nr, st_cand) * math.sqrt(Nr)
                dop_cur = np.exp(1j * 2.0 * np.pi * nu_b * (n_idx[mask_idx] / N)) * xk_l
                st_b = float(st_cand[int(np.argmax(np.abs(A_c.conj().T @ (R_res @ np.conj(dop_cur)))))])
                nu_cand = nu_b + step_scale * np.linspace(-0.2, 0.2, 9)
                ar_cur = ula_steer(Nr, st_b)[:, 0] * math.sqrt(Nr)
                r_proj = ar_cur.conj() @ R_res
                D_c = np.exp(1j * 2.0 * np.pi * nu_cand[:, None] * (n_idx[None, mask_idx] / N)) * xk_l[None, :]
                nu_b = float(nu_cand[int(np.argmax(np.abs(D_c.conj() @ r_proj)))])
            ar_f = ula_steer(Nr, st_b)[:, 0] * math.sqrt(Nr)
            sig_f = np.exp(1j * 2.0 * np.pi * nu_b * (n_idx[mask_idx] / N)) * xk_l
            atoms.append((k_b, l_b, nu_b, st_b))
            basis.append((ar_f[:, None] * sig_f[None, :]).reshape(-1))
            B_mat = np.column_stack(basis)
            gains, _, _, _ = np.linalg.lstsq(B_mat, Y_deq[:, mask_idx].reshape(-1), rcond=None)
            R_res = (Y_deq[:, mask_idx].reshape(-1) - B_mat @ gains).reshape(Nr, -1)

    B_mat = np.column_stack(basis)
    gains, _, _, _ = np.linalg.lstsq(B_mat, Y_deq[:, mask_idx].reshape(-1), rcond=None)
    paths_by_k = {k: [] for k in user_ids}
    for (k_b, l_b, nu_b, st_b), g_val in zip(atoms, gains):
        paths_by_k[k_b].append((l_b, nu_b, st_b, complex(g_val)))
    return {k: build_user_channel_matrix(Nr, N, paths_by_k[k]) for k in user_ids}


def run_frame_sic(args):
    seed, wf_name, snr_weak_db, b_bits = args
    rng = np.random.default_rng(seed)
    Nr, K, N_data, L_max = 16, 4, 128, 4
    L_guard, L_chu = 4, 20
    p_len = L_guard + L_chu + L_guard
    N = p_len + N_data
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

    m_c = np.arange(L_chu, dtype=np.float64)
    base_chu = np.exp(1j * math.pi * (m_c ** 2) / L_chu)
    pilot_td = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        seq = base_chu * np.exp(1j * 2.0 * np.pi * (k * 5) * m_c / L_chu)
        pilot_td[k, :L_guard] = seq[-L_guard:]
        pilot_td[k, L_guard:L_guard + L_chu] = seq

    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    X_td = pilot_td.copy()
    for k in range(K):
        X_td[k, p_len:] = A_128.conj().T @ mod_16qam(encode_ldpc_sys(info_bits[k]))

    Y_clean = np.sum(np.einsum("kmnl,kl->kmn", H_true, X_td), axis=0)
    W = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)
    Y_mid, loR, hiR, loI, hiI, _ = quantize_bbit(Y_clean + W, b_bits, 2.6)

    # Oracle
    ok_ora, _, _ = run_pic_2bit(loR, hiR, loI, hiI, Y_mid, H_true, A_128, pilot_td, np.arange(p_len, N), info_bits, sigma2_w, n_rounds=4)

    # Proper SIC-Probit + Per-User 3D-NOMP Steelman:
    # Step 1: Pilot per-user 3D-NOMP (3 paths per user guaranteed!)
    pil_idx = np.arange(L_guard, L_guard + L_chu)
    H_dict1 = est_user_subset_nomp(Y_mid, pilot_td, pil_idx, [0, 1, 2, 3])
    H_est1 = np.stack([H_dict1[k] for k in range(4)], axis=0)
    _, s_hat1, U_d = run_pic_2bit(loR, hiR, loI, hiI, Y_mid, H_est1, A_128, pilot_td, np.arange(p_len, N), info_bits, sigma2_w, n_rounds=3)

    # Step 2: Re-estimate strong users [0, 1] over full frame, subtract their Probit-dequantized contribution, then estimate weak users [2, 3]!
    X_soft = pilot_td.copy()
    for k in range(K):
        X_soft[k, p_len:] = U_d @ s_hat1[k*128:(k+1)*128]
    z_pr_all = np.sum(np.einsum("kmnl,kl->kmn", H_est1, X_soft), axis=0)
    Y_deq_all, _ = probit_posterior_input(loR, hiR, loI, hiI, z_pr_all, sigma2_w + 0.3)
    H_strong = est_user_subset_nomp(Y_deq_all, X_soft, np.arange(N), [0, 1])
    Y_res_weak = Y_deq_all - (H_strong[0] @ X_soft[0][:, None])[:, :, 0] if False else (
        Y_deq_all - np.einsum("mnl,l->mn", H_strong[0], X_soft[0]) - np.einsum("mnl,l->mn", H_strong[1], X_soft[1])
    )
    H_weak = est_user_subset_nomp(Y_res_weak, X_soft, np.arange(N), [2, 3])
    H_est2 = np.stack([H_strong[0], H_strong[1], H_weak[2], H_weak[3]], axis=0)
    ok_st, _, _ = run_pic_2bit(loR, hiR, loI, hiI, Y_mid, H_est2, A_128, pilot_td, np.arange(p_len, N), info_bits, sigma2_w, n_rounds=4)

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
                    tasks = [(700000 + b_bits*10000 + int(snr*100) + i + (0 if wf == "AFDM" else 5000), wf, snr, b_bits) for i in range(80)]
                    res = list(ex.map(run_frame_sic, tasks))
                    fo = sum(r[0] for r in res) / 160.0
                    fs = sum(r[1] for r in res) / 160.0
                    out["results"][f"{b_bits}bit"][wf][f"snr_{snr}dB"] = {"Oracle": round(fo, 4), "Steelman_SIC": round(fs, 4)}
                    print(f"[{b_bits}-bit | {wf} | WeakSNR {snr} dB] Oracle={fo:.4f} | Steelman_SIC={fs:.4f}", flush=True)
    out["elapsed_sec"] = round(time.time() - t0, 2)
    with open("p2c_sic_summary.json", "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"Done in {out['elapsed_sec']}s", flush=True)


if __name__ == "__main__":
    main()
