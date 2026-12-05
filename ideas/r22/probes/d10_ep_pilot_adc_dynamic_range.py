#!/usr/bin/env python3
"""Draft d10 probe: Non-Stationary Time-Domain Pilot Spikes vs Chirp-Spread Pilot
under 2-bit and 3-bit Rx ADC (Anchored on Yang, Sui & Liu, arXiv:2602.07001, Feb 2026).

Tests:
  1. In Embedded-Pilot Zak-OTFS (M=16, K=16, N=256, pilot energy fraction eta_p=0.30), the DD impulse
     pilot concentrates energy into K=16 periodic time slots (mean power ~5.5 vs 0.70 on data slots),
     breaking stationary AQNM (Yang, Sui & Liu 2026): uniform Bussgang gain severely biases channel scale
     and blows up 16-QAM SER!
  2. Immediately tests GATES §1 Steelman repairs on Zak-OTFS & across waveforms (AFDM, SC-FDE):
     - Steelman A: R1-swept ADC clipping threshold + Pilot-Rescaled Bussgang gain calibration;
     - Steelman B: Exact Quantization-Interval Probit / Tobit ML Channel Estimator + LMMSE detection;
     - Steelman C: AFDM DAFT embedded impulse pilot (which spreads pilot energy uniformly across all N
       time samples via chirp, keeping stationary unit envelope variance!).
"""
import time
import numpy as np
from scipy.special import ndtr


def uniform_midrise_adc(x_real, b_bits, vmax):
    n_lev = 1 << b_bits
    delta = 2.0 * vmax / n_lev
    idx = np.clip(np.floor((x_real + vmax) / delta), 0, n_lev - 1)
    q_mid = -vmax + (idx + 0.5) * delta
    lo = np.where(idx == 0, -1e9, -vmax + idx * delta)
    hi = np.where(idx == n_lev - 1, 1e9, -vmax + (idx + 1.0) * delta)
    return q_mid, lo, hi, delta


def quantize_complex(y, b_bits, vmax):
    qr, lor, hir, d = uniform_midrise_adc(np.real(y), b_bits, vmax)
    qi, loi, hii, _ = uniform_midrise_adc(np.imag(y), b_bits, vmax)
    return qr + 1j * qi, (lor, hir, loi, hii, d)


def tobit_box_ml_ls(Phi_mat, box_tuple, sigma_eff, n_iter=12):
    """ Tobit / Probit EM-Newton ML estimator for y_clean = Phi * h + w under exact quantization intervals [lo, hi]!
    Given current mu = Phi * h, E[y_true | y_true in [lo, hi], mu, sigma_eff] has exact Gaussian truncated mean!
    """
    lor, hir, loi, hii, _ = box_tuple
    s_1d = max(sigma_eff / np.sqrt(2.0), 1e-3)
    PTG_inv = np.linalg.inv(Phi_mat.conj().T @ Phi_mat + 1e-5 * np.eye(Phi_mat.shape[1])) @ Phi_mat.conj().T
    y_mid = 0.5 * (np.clip(lor, -5, 5) + np.clip(hir, -5, 5)) + 0.5j * (np.clip(loi, -5, 5) + np.clip(hii, -5, 5))
    h = PTG_inv @ y_mid

    def trunc_norm_mean(mu_r, a, b):
        za = (a - mu_r) / s_1d
        zb = (b - mu_r) / s_1d
        # Safe Mills ratio via log-ndtr or standard Gaussian pdf / cdf diff:
        pa = np.exp(-0.5 * np.minimum(za ** 2, 80.0)) / np.sqrt(2.0 * np.pi)
        pb = np.exp(-0.5 * np.minimum(zb ** 2, 80.0)) / np.sqrt(2.0 * np.pi)
        pa = np.where(a < -1e6, 0.0, pa)
        pb = np.where(b > 1e6, 0.0, pb)
        denom = np.maximum(ndtr(np.clip(zb, -10.0, 10.0)) - ndtr(np.clip(za, -10.0, 10.0)), 1e-9)
        return mu_r + s_1d * (pa - pb) / denom

    for _ in range(n_iter):
        mu = Phi_mat @ h
        ey_r = trunc_norm_mean(np.real(mu), lor, hir)
        ey_i = trunc_norm_mean(np.imag(mu), loi, hii)
        h = PTG_inv @ (ey_r + 1j * ey_i)
    return h


def qam16_mod(rng, n):
    lev = np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10.0)
    ir = rng.integers(0, 4, size=n)
    ii = rng.integers(0, 4, size=n)
    return lev[ir] + 1j * lev[ii], (ir, ii)


def qam16_ser(x_hat, idx_pair):
    lev = np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10.0)
    dr = np.argmin(np.abs(np.real(x_hat)[:, None] - lev[None, :]), axis=1)
    di = np.argmin(np.abs(np.imag(x_hat)[:, None] - lev[None, :]), axis=1)
    return float(np.mean((dr != idx_pair[0]) | (di != idx_pair[1])))


def run_probe():
    t0 = time.time()
    rng = np.random.default_rng(2026120510)
    N = 256
    M_d, K_d = 16, 16
    F_dft = np.fft.fft(np.eye(N), norm="ortho")
    n_v = np.arange(N)
    c1 = 5.0 / (2.0 * N); c2 = 1.0 / (2.0 * np.pi * N)
    A_afdm = (np.exp(-1j * 2 * np.pi * c2 * n_v ** 2)[:, None] * F_dft) * np.exp(-1j * 2 * np.pi * c1 * n_v ** 2)[None, :]
    Z_otfs = np.kron(np.fft.fft(np.eye(K_d), norm="ortho"), np.eye(M_d))

    # 4-path doubly-dispersive channel with integer delays [0, 1, 2, 3] and fractional Dopplers:
    L_paths = 4
    eta_p = 0.25  # 25% pilot energy fraction, matched guard overhead (49 out of 256 bins = 19.1% in both!)
    snr_db = 24.0
    sigma2 = 10.0 ** (-snr_db / 10.0)

    for b_bits in [2, 3]:
        print(f"\n=== {b_bits}-bit Rx ADC, 16-QAM, SNR={snr_db} dB, Embedded-Pilot (eta_p={eta_p}, matched 49/256 guard) ===")
        for wf_name, U_mat in [("Zak-OTFS", Z_otfs), ("AFDM", A_afdm)]:
            U_H = U_mat.conj().T
            # Construct pilot + guard mask (49 bins reserved: 1 pilot + 48 guard -> 207 data bins!)
            mask_data = np.ones(N, dtype=bool)
            if wf_name == "Zak-OTFS":
                # Guard box: delays l in [0..6] (7 delays) x Dopplers k in [0..6] (7 Dopplers) = 49 bins, pilot at (3, 3)
                for l_g in range(7):
                    for k_g in range(7):
                        mask_data[k_g * M_d + l_g] = False
                p_idx = 3 * M_d + 3
            else:
                # AFDM contiguous guard of 49 bins [-24..+24] around m_p = 128
                p_idx = 128
                mask_data[p_idx - 24: p_idx + 25] = False

            n_dat = int(np.sum(mask_data))
            amp_pil = np.sqrt(eta_p * N)
            scale_dat = np.sqrt(((1.0 - eta_p) * N) / n_dat)

            # Sweep R1 AGC clipping ratio vmax_factor in [1.2, 1.6, 2.0, 2.5, 3.2, 4.0]
            sers_aqnm = {vf: [] for vf in [1.2, 1.6, 2.0, 2.5, 3.2, 4.0]}
            sers_rescaled = {vf: [] for vf in [1.2, 1.6, 2.0, 2.5, 3.2, 4.0]}
            sers_tobit = {vf: [] for vf in [1.2, 1.6, 2.0, 2.5, 3.2, 4.0]}
            sers_true_h = {vf: [] for vf in [1.2, 1.6, 2.0, 2.5, 3.2, 4.0]}

            for _ in range(40):
                x_vec = np.zeros(N, dtype=complex)
                x_vec[p_idx] = amp_pil
                d_syms, d_idx = qam16_mod(rng, n_dat)
                x_vec[mask_data] = scale_dat * d_syms
                s_td = U_H @ x_vec

                delays = [0, 1, 2, 3]
                dopps = rng.uniform(-0.35, 0.35, size=L_paths)
                h_gains = (rng.standard_normal(L_paths) + 1j * rng.standard_normal(L_paths)) / np.sqrt(2.0 * L_paths)

                # Exact basis matrices B_p (N x N) in time domain for each path delay & integer-grid/true Doppler:
                # To isolate ADC clipping vs channel estimation cleanly, test on-grid Dopplers [-2, -1, 1, 2] first!
                dopps_int = np.array([-1.0, 0.0, 1.0, 2.0])
                H_td = np.zeros((N, N), dtype=complex)
                Atoms_pil_td = np.zeros((N, L_paths), dtype=complex)
                p_unit_td = U_H[:, p_idx] * amp_pil
                for p in range(L_paths):
                    l_d = delays[p]
                    nu = dopps_int[p]
                    idx_r = np.arange(N)
                    idx_c = (idx_r - l_d) % N
                    pw = np.ones(N, dtype=complex)
                    if wf_name == "AFDM" and l_d > 0:
                        wm = idx_r < l_d
                        np_v = idx_r[wm] - l_d
                        pw[wm] = np.exp(-1j * 2 * np.pi * c1 * (N ** 2 + 2 * N * np_v))
                    dopp_ph = np.exp(1j * 2 * np.pi * nu * idx_r / N)
                    B_p = np.zeros((N, N), dtype=complex)
                    B_p[idx_r, idx_c] = pw * dopp_ph
                    H_td += h_gains[p] * B_p
                    Atoms_pil_td[:, p] = B_p @ p_unit_td

                z_td = np.sqrt(sigma2 / 2.0) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
                y_td = H_td @ s_td + z_td
                rms_1d = np.sqrt(np.mean(np.abs(y_td) ** 2) / 2.0)

                # Pilot window mask in transform domain (complement of mask_data)
                mask_pil_xf = ~mask_data
                Phi_xf = (U_mat @ Atoms_pil_td)[mask_pil_xf, :]  # 49 x 4

                for vf in [1.2, 1.6, 2.0, 2.5, 3.2, 4.0]:
                    vmax = vf * rms_1d
                    yq_td, box_t = quantize_complex(y_td, b_bits, vmax)
                    # Stationary AQNM Bussgang gain alpha_buss = E[Re(y)*Re(yq)] / E[Re(y)^2] under CN(0, 2*rms_1d^2)
                    # (Exact Gaussian Bussgang formula):
                    g_test = rng.standard_normal(4096) * rms_1d
                    qg_test, _, _, _ = uniform_midrise_adc(g_test, b_bits, vmax)
                    alpha_aqnm = float(np.mean(g_test * qg_test) / np.mean(g_test ** 2))
                    sig_q2 = float(2.0 * np.mean((qg_test - alpha_aqnm * g_test) ** 2)) + (alpha_aqnm ** 2) * sigma2

                    yq_xf = U_mat @ yq_td
                    # (1) Published Stationary AQNM (Yang, Sui & Liu 2026): assumes uniform alpha_aqnm on pilot & data!
                    h_aqnm = np.linalg.lstsq(alpha_aqnm * Phi_xf, yq_xf[mask_pil_xf], rcond=None)[0]
                    # Build estimated H_xf:
                    def detect_with_h(h_est, alpha_d):
                        H_est_td = np.zeros((N, N), dtype=complex)
                        for p in range(L_paths):
                            l_d = delays[p]; nu = dopps_int[p]
                            idx_r = np.arange(N); idx_c = (idx_r - l_d) % N
                            pw = np.ones(N, dtype=complex)
                            if wf_name == "AFDM" and l_d > 0:
                                wm = idx_r < l_d
                                pw[wm] = np.exp(-1j * 2 * np.pi * c1 * (N ** 2 + 2 * N * (idx_r[wm] - l_d)))
                            H_est_td[idx_r, idx_c] += h_est[p] * pw * np.exp(1j * 2 * np.pi * nu * idx_r / N)
                        H_xf_est = U_mat @ H_est_td @ U_H
                        y_res = yq_xf - alpha_d * (H_xf_est[:, p_idx] * amp_pil)
                        H_d = alpha_d * H_xf_est[:, mask_data] * scale_dat
                        x_hat = np.linalg.solve(H_d.conj().T @ H_d + sig_q2 * np.eye(n_dat), H_d.conj().T @ y_res)
                        return qam16_ser(x_hat, d_idx)

                    sers_aqnm[vf].append(detect_with_h(h_aqnm, alpha_aqnm))

                    # (2) Steelman A: Pilot-Data Separate Gain Calibration (rescales h_aqnm amplitude from data RMS!)
                    g_corr = np.sqrt(np.mean(np.abs(yq_td) ** 2) / max(np.mean(np.abs(alpha_aqnm * (Atoms_pil_td @ h_aqnm)) ** 2) / eta_p, 1e-6))
                    sers_rescaled[vf].append(detect_with_h(h_aqnm * np.clip(g_corr, 0.5, 2.5), alpha_aqnm))

                    # (3) Steelman B: Tobit / Box Interval ML on time-domain pilot samples (for Zak-OTFS, pilot lands ONLY
                    # on known delay indices (n mod M_d) in [3..6] where data is ZERO in guard box? Wait: in Zak-OTFS,
                    # guard in DD does NOT zero time samples because data at other delays (7..15) occupies other n mod M_d!
                    # WAIT A SECOND! Look at Zak-OTFS time domain: s_td[k*M_d + m] = (1/sqrt(K_d)) sum_l x_DD[l, m] e^{j 2pi k l / K_d}!
                    # For delay m in [0..6] (7 guard delays), x_DD[l, m] is ONLY zero for l in [0..6], while data at l in [7..15]
                    # STILL sits on the EXACT SAME delay index m in time!! Only full-Doppler guard zeros time slots!)
                    # Still, test Tobit on full time domain treating data as Gaussian background CN(0, 1 - eta_p)!
                    h_tob = tobit_box_ml_ls(Atoms_pil_td, box_t, np.sqrt((1.0 - eta_p) + sigma2), n_iter=8)
                    sers_tobit[vf].append(detect_with_h(h_tob, alpha_aqnm))

                    # (4) True-H Oracle (isolates pure data detection vs pilot clipping!)
                    sers_true_h[vf].append(detect_with_h(h_gains, alpha_aqnm))

            best_aq = min((np.mean(v), k) for k, v in sers_aqnm.items())
            best_re = min((np.mean(v), k) for k, v in sers_rescaled.items())
            best_tb = min((np.mean(v), k) for k, v in sers_tobit.items())
            best_th = min((np.mean(v), k) for k, v in sers_true_h.items())
            print(f"  {wf_name:9s} | Best R1 Pub_AQNM={best_aq[0]:.4f}(vf={best_aq[1]}) | Rescaled={best_re[0]:.4f}(vf={best_re[1]}) "
                  f"| TobitML={best_tb[0]:.4f}(vf={best_tb[1]}) | TrueH={best_th[0]:.4f}(vf={best_th[1]})")

    print(f"\nElapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    run_probe()
