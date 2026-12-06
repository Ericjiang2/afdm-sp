#!/usr/bin/env python3
"""Round 25 Teardown Probe P2 (Two-Arm Only: Oracle vs Equipped Steelman).

Setting (anchored on Yang, Sui, Zilong Liu & Musavian, arXiv:2602.07001, Feb 2026
& Soltanizadeh & Rahimian, arXiv:2612.03625, Dec 2, 2026):
Multi-User Doubly-Dispersive Uplink (Nr=16 receive antennas with 2-bit uniform
ADCs, K=4 mobile users transmitting coded 16-QAM Rate-1/2 QC-LDPC over 3-path
fractional-Doppler channels with 12.5% TDKD orthogonal Chu pilot clusters and
realistic 12 dB near-far power disparity). Tested across AFDM and CP-OFDM.

Two arms ONLY per Round 25 Rule 1:
  1. Oracle_TrueH_2Bit: Same 2-bit RX ADCs (R1 optimal AGC clipping factor),
     gifted exact multi-user doubly-dispersive channel H, running iterative
     Probit-MAP / Bussgang-MMSE-PIC + 3 rounds R3 LDPC soft-feedback decoding.
  2. Steelman_Equipped_2Bit: Blind channel estimation from the 12.5% pilot
     clusters using Probit/Bussgang dequantization + Joint 3D Angle-Delay-Doppler
     NOMP across the 16-element ULA + 3 rounds R3 LDPC soft-symbol data-aided
     Probit channel re-estimation and MMSE-PIC (swept over R1 AGC factor).
"""
import json, math, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.special import ndtr, log_ndtr

# Reuse identical LDPC + 16-QAM primitives
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_td_1bit_adc_clutter_isac import (
    encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr,
    ula_steer, A_OFDM, A_AFDM
)


def quantize_bbit(y, b_bits, clip_mult):
    """Uniform mid-riser b-bit I/Q quantizer with automatic RMS AGC per antenna."""
    rms = np.sqrt(np.mean(np.abs(y) ** 2, axis=-1, keepdims=True) + 1e-12)
    vmax = clip_mult * (rms / math.sqrt(2.0))
    n_lev = 1 << b_bits
    delta = 2.0 * vmax / n_lev
    yR = np.clip(np.floor(np.real(y) / delta) + n_lev // 2, 0, n_lev - 1)
    yI = np.clip(np.floor(np.imag(y) / delta) + n_lev // 2, 0, n_lev - 1)
    loR = (yR - n_lev // 2) * delta
    hiR = loR + delta
    loI = (yI - n_lev // 2) * delta
    hiI = loI + delta
    # Infinite outer intervals
    loR = np.where(yR == 0, -1e9 * vmax, loR)
    hiR = np.where(yR == n_lev - 1, 1e9 * vmax, hiR)
    loI = np.where(yI == 0, -1e9 * vmax, loI)
    hiI = np.where(yI == n_lev - 1, 1e9 * vmax, hiI)
    # Midpoint reconstruction (finite bins)
    midR = ((yR - n_lev // 2) + 0.5) * delta
    midI = ((yI - n_lev // 2) + 0.5) * delta
    return midR + 1j * midI, loR, hiR, loI, hiI, delta


def probit_posterior_input(loR, hiR, loI, hiI, z_prior, v_prior):
    """Exact Gaussian-box conditional mean E[r | r+w in [lo,hi], r ~ CN(z_prior, v_prior)].
    Note: here observation interval [lo, hi] applies to pre-ADC total r_tot = z_prior + u_tot,
    where u_tot ~ CN(0, v_tot) includes residual interference + thermal noise!
    Returns posterior mean and variance of r_tot!
    """
    std = np.sqrt(np.maximum(v_prior, 1e-9) / 2.0)
    def _1d(lo, hi, m):
        a = (lo - m) / std
        b = (hi - m) / std
        # Compute (phi(a) - phi(b)) / (Phi(b) - Phi(a)) stably via log_ndtr
        # Use symmetry if a > 0: Phi(b)-Phi(a) = Phi(-a)-Phi(-b)
        flip = (a + b) > 0
        a2 = np.where(flip, -b, a)
        b2 = np.where(flip, -a, b)
        la = log_ndtr(a2)
        lb = log_ndtr(b2)
        # log(Phi(b2) - Phi(a2)) = lb + log1p(-exp(la - lb))
        diff = np.minimum(la - lb, -1e-15)
        log_prob = lb + np.log(-np.expm1(diff))
        log_pa = -0.5 * (a2 ** 2) - 0.5 * math.log(2.0 * math.pi)
        log_pb = -0.5 * (b2 ** 2) - 0.5 * math.log(2.0 * math.pi)
        r_a = np.exp(np.clip(log_pa - log_prob, -50, 50))
        r_b = np.exp(np.clip(log_pb - log_prob, -50, 50))
        sgn = np.where(flip, -1.0, 1.0)
        mean_shift = sgn * std * (r_a - r_b)
        # Variance reduction
        a_cl = np.clip(a2, -20.0, 20.0)
        b_cl = np.clip(b2, -20.0, 20.0)
        var_post = (std ** 2) * np.maximum(1.0 + a_cl * r_a - b_cl * r_b - (r_a - r_b) ** 2, 0.05)
        return m + mean_shift, var_post
    mR, vR = _1d(loR, hiR, np.real(z_prior))
    mI, vI = _1d(loI, hiI, np.imag(z_prior))
    return mR + 1j * mI, (vR + vI)


def build_user_channel_matrix(Nr, N, paths):
    """Build exact N x N time-domain cyclic-prefix matrix per antenna: H_td[Nr, N, N]."""
    # paths: list of (delay_int, nu_frac, sin_theta, gain_complex)
    H_td = np.zeros((Nr, N, N), dtype=np.complex128)
    n_idx = np.arange(N, dtype=np.float64)
    for l_int, nu, st, g in paths:
        ar = ula_steer(Nr, st)[:, 0] * math.sqrt(Nr)
        dop = np.exp(1j * 2.0 * np.pi * nu * n_idx / N)
        # Column c = (n - l_int) mod N
        cols = (np.arange(N) - l_int) % N
        base = np.zeros((N, N), dtype=np.complex128)
        base[np.arange(N), cols] = dop
        H_td += (g * ar)[:, None, None] * base[None, :, :]
    return H_td


def est_3d_nomp(Y_deq, X_known_td, mask_idx, L_max=5, P_per_user=3):
    """Joint 3D Angle-Delay-Doppler NOMP across Nr=16 ULA & K users on known samples mask_idx."""
    # Y_deq: (Nr, N), X_known_td: (K, N) non-zero or known over mask_idx (or full frame in R3!)
    Nr, N = Y_deq.shape
    K = X_known_td.shape[0]
    n_idx = np.arange(N, dtype=np.float64)
    # Precompute shifted versions of X_known_td for l=0..L_max-1
    X_sh = np.zeros((K, L_max, N), dtype=np.complex128)
    for k in range(K):
        for l in range(L_max):
            X_sh[k, l] = np.roll(X_known_td[k], l)
    # Coarse grids: 64 angles, 17 Dopplers in [-2.0, 2.0]
    sin_grid = np.linspace(-0.95, 0.95, 64)
    A_ang = ula_steer(Nr, sin_grid) * math.sqrt(Nr)  # (Nr, 64), norm^2 = Nr
    nu_grid = np.linspace(-2.0, 2.0, 17)
    D_nu = np.exp(1j * 2.0 * np.pi * nu_grid[:, None] * (n_idx[None, :] / N))  # (17, N)

    R_res = Y_deq[:, mask_idx].copy()
    atoms = []  # (k, l, nu, sin_th)
    basis = []  # flattened Nr * len(mask_idx)

    total_paths = K * P_per_user
    for _ in range(total_paths):
        best_val = -1.0
        best_p = None
        # Spatial beam correlation: (64, len(mask))
        B_sp = A_ang.conj().T @ R_res  # (64, M_obs)
        for k in range(K):
            for l in range(L_max):
                xk_l = X_sh[k, l, mask_idx]  # (M_obs,)
                denom = Nr * float(np.sum(np.abs(xk_l) ** 2)) + 1e-9
                # (64, M_obs) * conj(xk_l) @ D_nu[:, mask_idx]^H -> (64, 17)
                corr = (B_sp * np.conj(xk_l)[None, :]) @ D_nu[:, mask_idx].conj().T
                scores = (np.abs(corr) ** 2) / denom
                idx_max = int(np.argmax(scores))
                val = float(scores.flat[idx_max])
                if val > best_val:
                    ia, inu = divmod(idx_max, len(nu_grid))
                    best_val = val
                    best_p = [k, l, float(nu_grid[inu]), float(sin_grid[ia])]
        # Continuous coordinate Newton/grid refinement on (nu, sin_th)
        k_b, l_b, nu_b, st_b = best_p
        xk_l = X_sh[k_b, l_b, mask_idx]
        for step_scale in [1.0, 0.25, 0.06]:
            st_cand = st_b + step_scale * np.linspace(-0.04, 0.04, 9)
            st_cand = np.clip(st_cand, -0.99, 0.99)
            A_c = ula_steer(Nr, st_cand) * math.sqrt(Nr)
            dop_cur = np.exp(1j * 2.0 * np.pi * nu_b * (n_idx[mask_idx] / N)) * xk_l
            c_st = np.abs(A_c.conj().T @ (R_res @ np.conj(dop_cur)))
            st_b = float(st_cand[int(np.argmax(c_st))])

            nu_cand = nu_b + step_scale * np.linspace(-0.2, 0.2, 9)
            ar_cur = ula_steer(Nr, st_b)[:, 0] * math.sqrt(Nr)
            r_proj = ar_cur.conj() @ R_res  # (M_obs,)
            D_c = np.exp(1j * 2.0 * np.pi * nu_cand[:, None] * (n_idx[None, mask_idx] / N)) * xk_l[None, :]
            c_nu = np.abs(D_c.conj() @ r_proj)
            nu_b = float(nu_cand[int(np.argmax(c_nu))])

        ar_f = ula_steer(Nr, st_b)[:, 0] * math.sqrt(Nr)
        sig_f = np.exp(1j * 2.0 * np.pi * nu_b * (n_idx[mask_idx] / N)) * xk_l
        atom_vec = (ar_f[:, None] * sig_f[None, :]).reshape(-1)
        atoms.append((k_b, l_b, nu_b, st_b))
        basis.append(atom_vec)
        B_mat = np.column_stack(basis)
        gains, _, _, _ = np.linalg.lstsq(B_mat, Y_deq[:, mask_idx].reshape(-1), rcond=None)
        R_res = (Y_deq[:, mask_idx].reshape(-1) - B_mat @ gains).reshape(Nr, -1)

    # Reconstruct per-user H_td (K, Nr, N, N)
    B_mat = np.column_stack(basis)
    gains, _, _, _ = np.linalg.lstsq(B_mat, Y_deq[:, mask_idx].reshape(-1), rcond=None)
    user_paths = [[] for _ in range(K)]
    for (k_b, l_b, nu_b, st_b), g_val in zip(atoms, gains):
        user_paths[k_b].append((l_b, nu_b, st_b, complex(g_val)))
    H_est = np.stack([build_user_channel_matrix(Nr, N, user_paths[k]) for k in range(K)], axis=0)
    return H_est


def run_pic_2bit(loR, hiR, loI, hiI, Y_mid, H_users, A_128, pilot_td, data_pos, info_bits_k, sigma2_w, n_rounds=3):
    """Multi-user Probit-EP / Bussgang MMSE-PIC + R3 LDPC soft feedback."""
    K, Nr, N, _ = H_users.shape
    U_data = A_128.conj().T  # (N_data, N_data) unitary on data window!
    # Precompute effective matrices G_k: (Nr * N, N_data) where x_td_k[pilot_len:] = U_data @ s_k
    p_len = N - U_data.shape[0]
    G_list = []
    y_pil_contrib = np.zeros((Nr, N), dtype=np.complex128)
    for k in range(K):
        y_pil_contrib += np.einsum("mnl,l->mn", H_users[k, :, :, :p_len], pilot_td[k, :p_len])
        # H_users[k, :, :, p_len:] @ U_data -> (Nr, N, N_data)
        Gk = np.einsum("mnl,ld->mnd", H_users[k, :, :, p_len:], U_data).reshape(Nr * N, -1)
        G_list.append(Gk)
    G_all = np.hstack(G_list)  # (Nr*N, K*N_data)
    M_tot, D_tot = G_all.shape

    s_mean = np.zeros(D_tot, dtype=np.complex128)
    s_var = np.ones(D_tot, dtype=np.float64)
    dec_ok = [False] * K

    for rd in range(n_rounds):
        # Prior on pre-ADC signal r = y_pil_contrib + G_all @ s_mean
        z_prior = y_pil_contrib + (G_all @ s_mean).reshape(Nr, N)
        # Approximate per-entry prior variance on r + w
        v_sig = float(np.mean(np.sum(np.abs(G_all) ** 2 * s_var[None, :], axis=1)))
        r_hat, v_post = probit_posterior_input(loR, hiR, loI, hiI, z_prior, v_sig + sigma2_w)
        v_eff = float(np.mean(v_post)) + sigma2_w * 0.5

        res_vec = (r_hat - y_pil_contrib).reshape(-1) - G_all @ s_mean
        # Joint Woodbury MMSE: (G^H G + v_eff diag(1/s_var))^{-1} or damped diagonal-var LMMSE
        # D_tot = 4 * 128 = 512 => 512 x 512 solve takes 2 ms!
        Gram = G_all.conj().T @ G_all
        reg_diag = v_eff / np.maximum(s_var, 1e-4)
        W_mat = np.linalg.solve(Gram + np.diag(reg_diag), G_all.conj().T)  # (D_tot, M_tot)
        gain_diag = np.real(np.sum(W_mat * G_all.T, axis=1))  # w_i^H g_i

        s_new = np.zeros_like(s_mean)
        v_new = np.zeros_like(s_var)
        for k in range(K):
            sl = slice(k * 128, (k + 1) * 128)
            z_k = s_mean[sl] + (W_mat[sl] @ res_vec) / np.maximum(gain_diag[sl], 1e-4)
            nu_k = np.maximum((1.0 - gain_diag[sl]) / np.maximum(gain_diag[sl], 1e-4), 1e-3) * np.maximum(s_var[sl], 0.05)
            # Actually exact extrinsic variance when s_var=1 is (1 - g)/g; in general:
            # Post LMMSE error cov diag: w_i^H (G__{-i} V_{-i} G_{-i}^H + v_eff I) w_i / |w_i^H g_i|^2
            nu_k = np.maximum(v_eff * np.sum(np.abs(W_mat[sl]) ** 2, axis=1) / (np.maximum(gain_diag[sl], 1e-4) ** 2), 1e-3)
            llr_k = demod_16qam_llr(z_k, nu_k)
            bits_hat, ok = decode_ldpc_ms(llr_k, max_iter=15)
            dec_ok[k] = (ok and not np.any(bits_hat != info_bits_k[k]))
            # Compute soft symbol mean & variance from extrinsic/posterior bit LLRs (re-encoded if CRC/syndrome ok!)
            if ok:
                cw_hat = encode_ldpc_sys(bits_hat)
                s_new[sl] = mod_16qam(cw_hat)
                v_new[sl] = 0.01
            else:
                # Soft QAM symbol mean from LLRs
                p1 = 1.0 / (1.0 + np.exp(np.clip(llr_k, -20, 20))).reshape(128, 4)
                p0 = 1.0 - p1
                # Probability of each of 16 QAM points
                from p1_td_1bit_adc_clutter_isac import QAM16, QAM16_BITS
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


def run_ul_frame(args):
    seed, wf_name, snr_weak_db, b_bits, clip_mult = args
    rng = np.random.default_rng(seed)
    Nr, K = 16, 4
    N_data = 128
    L_max = 4
    # Pilot block: 24 samples (4 orthogonal frequency-shifted Chu sequences of len 20 + 4 guard before & after => 28 samples; N = 156, overhead = 28/156 = 17.9%)
    L_guard = 4
    L_chu = 20
    p_len = L_guard + L_chu + L_guard  # 28
    N = p_len + N_data  # 156

    # Build unitary transforms of size N_data=128
    if wf_name == "OFDM":
        A_128 = np.fft.fft(np.eye(N_data), norm="ortho")
    else:
        n128 = np.arange(N_data, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (5.0 / (2.0 * N_data)) * (n128 ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_data)) * (n128 ** 2))
        A_128 = (L2[:, None] * np.fft.fft(np.eye(N_data), norm="ortho")) * L1[None, :]

    # Near-far power offsets: Users 0,1 at +12 dB above Users 2,3!
    pow_db = np.array([12.0, 12.0, 0.0, 0.0])
    pow_lin = 10.0 ** (pow_db / 10.0)
    sigma2_w = 10.0 ** (-snr_weak_db / 10.0)

    # Generate true 3-path fractional-Doppler channels per user
    true_paths = []
    for k in range(K):
        angs = rng.uniform(-0.85, 0.85, size=3)
        dels = rng.choice(L_max, size=3, replace=False)
        pows = np.array([0.55, 0.30, 0.15]) * pow_lin[k]
        gs = (rng.standard_normal(3) + 1j * rng.standard_normal(3)) / math.sqrt(2.0) * np.sqrt(pows)
        true_paths.append([(int(dels[i]), float(rng.uniform(-1.6, 1.6)), float(angs[i]), complex(gs[i])) for i in range(3)])
    H_true = np.stack([build_user_channel_matrix(Nr, N, true_paths[k]) for k in range(K)], axis=0)

    # Orthogonal Chu pilot cluster in [L_guard : L_guard + L_chu] (cyclic prefix of Chu inside [0:L_guard]!)
    m_c = np.arange(L_chu, dtype=np.float64)
    base_chu = np.exp(1j * math.pi * (m_c ** 2) / L_chu)
    pilot_td = np.zeros((K, N), dtype=np.complex128)
    for k in range(K):
        seq = base_chu * np.exp(1j * 2.0 * math.pi * (k * 5) * m_c / L_chu)
        # Put cyclic prefix in [0..L_guard-1] and sequence in [L_guard..L_guard+L_chu-1]; [L_guard+L_chu..p_len-1] is zero guard!
        # Boost pilot energy slightly within equal total frame energy or unit power: unit power!
        pilot_td[k, :L_guard] = seq[-L_guard:]
        pilot_td[k, L_guard:L_guard+L_chu] = seq

    info_bits = rng.integers(0, 2, size=(K, 256), dtype=np.uint8)
    X_td = pilot_td.copy()
    for k in range(K):
        cw = encode_ldpc_sys(info_bits[k])
        sk = mod_16qam(cw)
        X_td[k, p_len:] = A_128.conj().T @ sk

    # Received signal + noise -> b-bit ADC
    Y_clean = np.sum(np.einsum("kmnl,kl->kmn", H_true, X_td), axis=0)
    W = (rng.standard_normal((Nr, N)) + 1j * rng.standard_normal((Nr, N))) * math.sqrt(sigma2_w / 2.0)
    Y_mid, loR, hiR, loI, hiI, _ = quantize_bbit(Y_clean + W, b_bits, clip_mult)

    # --- ARM 1: ORACLE (True H + Probit-MAP PIC + R3) ---
    ok_ora, _, _ = run_pic_2bit(loR, hiR, loI, hiI, Y_mid, H_true, A_128, pilot_td, np.arange(p_len, N), info_bits, sigma2_w, n_rounds=3)

    # --- ARM 2: EQUIPPED STEELMAN (Pilot 3D-NOMP + R3 Data-Aided Probit Channel Refinement + PIC) ---
    pil_obs_idx = np.arange(L_guard, L_guard + L_chu)  # Zero ISI from data because of L_guard=4!
    H_est = est_3d_nomp(Y_mid, pilot_td, pil_obs_idx, L_max=L_max, P_per_user=3)
    ok_st, s_hat, U_d = run_pic_2bit(loR, hiR, loI, hiI, Y_mid, H_est, A_128, pilot_td, np.arange(p_len, N), info_bits, sigma2_w, n_rounds=2)
    # R3 Outer Data-Aided Probit Dequantization + Full-Frame 3D-NOMP Re-Estimation!
    X_soft = pilot_td.copy()
    for k in range(K):
        X_soft[k, p_len:] = U_d @ s_hat[k*128:(k+1)*128]
    z_pr = np.sum(np.einsum("kmnl,kl->kmn", H_est, X_soft), axis=0)
    Y_deq_full, _ = probit_posterior_input(loR, hiR, loI, hiI, z_pr, sigma2_w + 0.5)
    H_est2 = est_3d_nomp(Y_deq_full, X_soft, np.arange(N), L_max=L_max, P_per_user=3)
    ok_st2, _, _ = run_pic_2bit(loR, hiR, loI, hiI, Y_mid, H_est2, A_128, pilot_td, np.arange(p_len, N), info_bits, sigma2_w, n_rounds=3)

    weak_err_ora = (not ok_ora[2]) + (not ok_ora[3])
    weak_err_st = (not ok_st2[2]) + (not ok_st2[3])
    return weak_err_ora, weak_err_st


def main():
    t0 = time.time()
    n_frames = 120
    b_bits = 2
    clips = [1.8, 2.3, 2.8]
    snrs = [4.0, 7.0, 10.0, 13.0]
    workers = min(16, os.cpu_count() or 4)
    summary = {"_argv": sys.argv, "_config": {"n_frames": n_frames, "b_bits": b_bits, "clips": clips}, "results": {}}

    with ProcessPoolExecutor(max_workers=workers) as ex:
        for wf in ["OFDM", "AFDM"]:
            summary["results"][wf] = {}
            for snr in snrs:
                best_ora = 1.0
                best_st = 1.0
                for cl in clips:
                    tasks = [(500000 + int(snr*100) + i + (0 if wf == "OFDM" else 10000), wf, snr, b_bits, cl) for i in range(n_frames)]
                    res = list(ex.map(run_ul_frame, tasks))
                    fer_o = sum(r[0] for r in res) / (2.0 * n_frames)
                    fer_s = sum(r[1] for r in res) / (2.0 * n_frames)
                    best_ora = min(best_ora, fer_o)
                    best_st = min(best_st, fer_s)
                summary["results"][wf][f"snr_weak_{snr}dB"] = {
                    "Oracle_TrueH_WeakFER": round(best_ora, 4),
                    "Steelman_3DNOMP_R3_WeakFER": round(best_st, 4),
                }
                print(f"[{wf} | WeakSNR {snr} dB | {b_bits}-bit ADC] Oracle FER={best_ora:.4f} | Steelman FER={best_st:.4f}", flush=True)

    summary["elapsed_sec"] = round(time.time() - t0, 2)
    out_path = os.environ.get("OUT_JSON", "p2_td_summary.json")
    with open(out_path, "w") as fh:
        json.dump(summary, fh, indent=2)
    print(f"Done in {summary['elapsed_sec']}s -> {out_path}")


if __name__ == "__main__":
    main()
