#!/usr/bin/env python3
"""
Round 24 Probe P3b: Diagnostic comparison of True-PA Nullspace Projection,
Variance-Weighted Cascaded Plug-in + R3 Turbo, and Bilinear Induced-Subspace
Nullspace Projection + R3 Turbo on simultaneous embedded-pilot MIMO IBFD (AFDM & OFDM).
"""
import os
import time
import multiprocessing as mp
import numpy as np
import p3_fd_mimo_simultaneous_ul_probe as p3

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"


def test_trial(args):
    tid, snr_db, wf = args
    rng = np.random.default_rng(20261205 + tid * 97 + int(snr_db * 10))
    sigma2 = 10.0 ** (-snr_db / 10.0)
    inr_pre_db = 35.0

    info_bits = rng.integers(0, 2, size=p3.CODE["K"], dtype=np.uint8)
    coded_bits = p3.ldpc_encode(p3.CODE, info_bits)
    sym_idx = (coded_bits[0::4] << 3) | (coded_bits[1::4] << 2) | (coded_bits[2::4] << 1) | coded_bits[3::4]
    x_data = p3.QAM16[sym_idx]

    if wf == "AFDM":
        Demod_U, Mod_U, basis_ops, chan_fn = p3.AN, p3.AN.conj().T, p3.UL_BASIS_OPS_AFDM, p3.chan_cpp_afdm
        clean_guard, d_idx = p3.clean_guard_afdm, p3.data_idx_afdm
        X_frame = np.zeros(p3.N, dtype=np.complex128)
        X_frame[p3.pilot_pos_afdm] = np.sqrt(p3.E_pilot)
        u_pilot = Mod_U[:, p3.pilot_pos_afdm] * np.sqrt(p3.E_pilot)
        X_frame[d_idx] = x_data
    else:
        Demod_U, Mod_U, basis_ops, chan_fn = p3.Demod_OFDM, p3.Demod_OFDM.conj().T, p3.UL_BASIS_OPS_OFDM, p3.chan_block_cp_ofdm
        clean_guard, d_idx = p3.clean_guard_ofdm, p3.data_idx_ofdm
        zc = np.exp(-1j * np.pi * 7 * np.arange(48) * (np.arange(48) + 1) / 48) * np.sqrt(p3.E_pilot / 48)
        X_frame = np.zeros(p3.N, dtype=np.complex128)
        X_frame[p3.guard_idx_ofdm] = zc
        u_pilot = Mod_U[:, p3.guard_idx_ofdm] @ zc
        X_frame[d_idx] = x_data

    u_time = Mod_U @ X_frame
    U_data = Mod_U[:, d_idx]
    delays = rng.choice(p3.L_u_max, size=p3.P_u, replace=False)
    dopplers = rng.uniform(-p3.alpha_u_max, p3.alpha_u_max, size=p3.P_u)
    gains = (rng.standard_normal((p3.Nr, p3.P_u)) + 1j * rng.standard_normal((p3.Nr, p3.P_u))) / np.sqrt(2.0 * p3.P_u)
    H_u_true = [sum(gains[r, p] * chan_fn(int(delays[p]), float(dopplers[p])) for p in range(p3.P_u)) for r in range(p3.Nr)]

    y_u = [H_u_true[r] @ u_time for r in range(p3.Nr)]
    noise = [(rng.standard_normal(p3.N) + 1j * rng.standard_normal(p3.N)) * np.sqrt(sigma2 / 2.0) for _ in range(p3.Nr)]
    y_si, G_unfac, Phi_tx, x_iq_true = p3.build_si_dictionary_and_true(rng, inr_pre_db=inr_pre_db, sigma2=sigma2)
    y_rx = [y_u[r] + y_si[r] + noise[r] for r in range(p3.Nr)]

    Phi_p_time = np.column_stack([B @ u_pilot for B in basis_ops])
    G_guard_mat = Demod_U[clean_guard, :]
    Phi_p_guard = G_guard_mat @ Phi_p_time
    Up, s_vals, _ = np.linalg.svd(Phi_p_guard, full_matrices=True)
    rk_p = int(np.sum(s_vals > 1e-8))
    B_guard_perp = Up[:, rk_p:].conj().T @ G_guard_mat

    # 0. Oracle-SIFree
    W_clean = np.eye(p3.N, dtype=np.complex128) / np.sqrt(sigma2)
    err_ora, _ = p3.estimate_ul_channel_and_decode([y_u[r] + noise[r] for r in range(p3.Nr)], W_clean, U_data, basis_ops, u_pilot, info_bits)

    # 1. True-xIQ Exact 32-dim Nullspace Projector B_X_perp (224 x 256)
    X_true = np.zeros((p3.N, p3.Nt * p3.L_SI), dtype=np.complex128)
    for t in range(p3.Nt):
        for l in range(p3.L_SI):
            X_true[:, t * p3.L_SI + l] = np.roll(x_iq_true[t], l)
    Ux, _, _ = np.linalg.svd(X_true, full_matrices=True)
    B_X_true_perp = Ux[:, p3.Nt * p3.L_SI:].conj().T / np.sqrt(sigma2)
    err_true_sub, _ = p3.estimate_ul_channel_and_decode(y_rx, B_X_true_perp, U_data, basis_ops, u_pilot, info_bits)

    # 2. Variance-Weighted Cascaded Identification -> Exact 32-dim Nullspace Projector B_X_hat_perp
    B_data_part = Demod_U[d_idx, :]
    P_weighted = np.vstack([B_guard_perp / np.sqrt(sigma2), B_data_part / np.sqrt(1.0 + sigma2)])
    alpha_hat, H_hat_w, X_hat, y_si_w = p3.fit_cascaded_pa_mimo(y_rx, P_weighted, Phi_tx, n_alt=12, ridge_h=1e-6, ridge_a=1e-6)
    Uxh, _, _ = np.linalg.svd(X_hat, full_matrices=True)
    B_X_hat_perp = Uxh[:, p3.Nt * p3.L_SI:].conj().T
    si_leak = np.mean([np.mean(np.abs(B_X_hat_perp @ y_si[r]) ** 2) for r in range(p3.Nr)])
    rem_g = max(sigma2, float(np.mean([np.mean(np.abs(B_guard_perp @ (y_rx[r] - y_si_w[r])) ** 2) for r in range(p3.Nr)])))
    err_sub0, x_soft_s = p3.estimate_ul_channel_and_decode(y_rx, B_X_hat_perp / np.sqrt(rem_g), U_data, basis_ops, u_pilot, info_bits)

    err_sub_turbo = err_sub0
    if err_sub_turbo:
        K_b = len(basis_ops)
        W0 = B_X_hat_perp / np.sqrt(rem_g)
        U_tot = u_pilot + U_data @ x_soft_s
        Phi_tot = np.column_stack([B @ U_tot for B in basis_ops])
        W_Phi = W0 @ Phi_tot
        Lp = np.linalg.inv(W_Phi.conj().T @ W_Phi + float(K_b) * np.eye(K_b)) @ W_Phi.conj().T
        y_for_si = []
        for r in range(p3.Nr):
            g_r = Lp @ (W0 @ y_rx[r])
            H_r = sum(g_r[k] * basis_ops[k] for k in range(K_b))
            y_for_si.append(y_rx[r] - H_r @ U_tot)
        _, _, X_hat2, y_si_w2 = p3.fit_cascaded_pa_mimo(y_for_si, np.eye(p3.N), Phi_tx, n_alt=10, ridge_h=1e-6, ridge_a=1e-6)
        Uxh2, _, _ = np.linalg.svd(X_hat2, full_matrices=True)
        B_X_hat_perp2 = Uxh2[:, p3.Nt * p3.L_SI:].conj().T
        rem_g2 = max(sigma2, float(np.mean([np.mean(np.abs(B_guard_perp @ (y_rx[r] - y_si_w2[r])) ** 2) for r in range(p3.Nr)])))
        err_sub_turbo, _ = p3.estimate_ul_channel_and_decode(y_rx, B_X_hat_perp2 / np.sqrt(rem_g2), U_data, basis_ops, u_pilot, info_bits)

    # 3. Upgraded Steelman: Plug-in Subtraction using THE EXACT SAME P_weighted Cascaded Fit + R3 Turbo!
    y_clean_pw = [y_rx[r] - y_si_w[r] for r in range(p3.Nr)]
    err_plug_pw0, x_soft_pw = p3.estimate_ul_channel_and_decode(y_clean_pw, np.eye(p3.N) / np.sqrt(rem_g), U_data, basis_ops, u_pilot, info_bits)
    err_plug_pw = err_plug_pw0
    for _ in range(2):
        if not err_plug_pw:
            break
        K_b = len(basis_ops)
        Wp = G_guard_mat @ Phi_p_time
        Lp_g = np.linalg.pinv(Wp)
        y_for_si = []
        for r in range(p3.Nr):
            g_r = Lp_g @ (G_guard_mat @ y_clean_pw[r])
            H_r = sum(g_r[k] * basis_ops[k] for k in range(K_b))
            y_for_si.append(y_rx[r] - H_r @ (u_pilot + U_data @ x_soft_pw))
        _, _, _, y_si_w_t = p3.fit_cascaded_pa_mimo(y_for_si, np.eye(p3.N), Phi_tx, n_alt=10, ridge_h=1e-6, ridge_a=1e-6)
        y_clean_pw = [y_rx[r] - y_si_w_t[r] for r in range(p3.Nr)]
        rg_t = max(sigma2, float(np.mean([np.mean(np.abs(B_guard_perp @ yc) ** 2) for yc in y_clean_pw])))
        err_plug_pw, x_soft_pw = p3.estimate_ul_channel_and_decode(y_clean_pw, np.eye(p3.N) / np.sqrt(rg_t), U_data, basis_ops, u_pilot, info_bits)

    return {
        "Oracle": int(err_ora),
        "TruePA-NullProj": int(err_true_sub),
        "PlugInPW-It0": int(err_plug_pw0),
        "PlugInPW-Turbo": int(err_plug_pw),
        "BilinNull-It0": int(err_sub0),
        "BilinNull-Turbo": int(err_sub_turbo),
        "si_leak_db": 10.0 * np.log10(max(si_leak, 1e-15) / sigma2),
    }


if __name__ == "__main__":
    t0 = time.time()
    with mp.Pool(16) as pool:
        for wf in ["AFDM", "OFDM"]:
            print(f"\n=== {wf} (Nt=4, Nr=4, N=256, 16-QAM R=1/2, INR_pre=35 dB, 96 frames) ===", flush=True)
            for snr in [5.0, 6.0, 7.0, 8.0, 10.0]:
                out = pool.map(test_trial, [(i, snr, wf) for i in range(96)])
                print(
                    f"SNR={snr:4.1f} | Ora={np.mean([o['Oracle'] for o in out]):.3f} "
                    f"| TruePANull={np.mean([o['TruePA-NullProj'] for o in out]):.3f} "
                    f"| PlugPW-It0={np.mean([o['PlugInPW-It0'] for o in out]):.3f} "
                    f"| PlugPW-Turbo={np.mean([o['PlugInPW-Turbo'] for o in out]):.3f} "
                    f"| BilinNull-It0={np.mean([o['BilinNull-It0'] for o in out]):.3f} "
                    f"| BilinNull-Turbo={np.mean([o['BilinNull-Turbo'] for o in out]):.3f} "
                    f"| leak/N0={np.mean([o['si_leak_db'] for o in out]):+.2f}dB",
                    flush=True,
                )
    print(f"\nElapsed: {time.time() - t0:.2f} s")
