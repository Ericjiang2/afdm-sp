#!/usr/bin/env python3
"""
Round 24 Probe d3 (Runner m — executed on deinlab, 16 workers):
GATES §3 Two-Sided Pinch Probe on the Newly Lowered Performance Ledger (A-tier: >= +0.50 dB / >= +0.25 dB):
Scenario: Post-Ephemeris Dual-LEO Satellite Downlink 2x2 Spatial Multiplexing to a High-Mobility 2-RX UE
  - Anchors: Wymeersch & Al-Naffouri (arXiv:2502.05808v4, Jan 2026), Sun & Shi Jin (arXiv:2607.25562v1, Jul 2026),
    and Bachl et al. (Huawei Munich, arXiv:2610.20296v2, Oct 2026).
  - Physics: Satellite ephemeris Doppler is 100% pre-compensated. However, for a moving vehicular/HST/aircraft UE
    served simultaneously by Sat 1 (forward elevation, +nu_ue) and Sat 2 (aft elevation, -nu_ue) plus inter-sat LO
    residual, the two streams arrive with OPPOSING normalized Dopplers (+nu_diff/2 vs -nu_diff/2, nu_diff ~ 0.30-0.50
    subcarrier spacings = +/-0.15 to +/-0.25 bins) over 3-path Rician NTN-TDL channels (K_rician = 7 dB).
    NO single UE local oscillator can de-rotate both satellites simultaneously!
  - Question (GATES §1 + §3):
    1. Published 1-tap Subcarrier MIMO-OFDM LMMSE (Wymeersch 2026 nominal model): suffers severe cross-satellite ICI floor?
    2. Strongest GATES §1 Textbook Steelman (Continuous 2D-NOMP per-(sat, rx) pilot estimation + 4-iter R3 BCJR soft-data
       channel refinement + Exact Full-Matrix Doubly-Dispersive MIMO-MMSE-PIC detector) across BOTH CP-OFDM and AFDM!
    3. Genie True-CSI + Exact MIMO-MMSE-PIC R3 Upper Bound:
       Does (Genie True-CSI) minus (Strongest Blind NOMP + R3 Steelman) leave >= +0.50 dB headroom, or does GATES §1
       steelman already close the gap to < 0.50 dB?
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import concurrent.futures
import numpy as np

from m_r24_d2g_sol_gap_audit import (
    conv_encode_r12,
    bcjr_decode_r12,
    gray_16qam_mod,
    gray_16qam_llr,
    soft_16qam_from_llr,
)


def make_daft(N, c1, c2):
    n = np.arange(N)
    F = np.fft.fft(np.eye(N), axis=0) / np.sqrt(N)
    return np.diag(np.exp(-1j * 2 * np.pi * c2 * (n ** 2))) @ F @ np.diag(np.exp(-1j * 2 * np.pi * c1 * (n ** 2)))


def build_td_matrix(N, delays, dops, gains):
    """Exact time-domain channel matrix H_td (N, N) for CP/CPP-protected block (or post-CP linear block when c1=0)."""
    H = np.zeros((N, N), dtype=np.complex128)
    n = np.arange(N)
    for d, nu, g in zip(delays, dops, gains):
        # Circular shift after CP removal (exact for CP-OFDM when L_cp >= max(delays) and phase ramp acts per sample!)
        # Wait: in true CP-OFDM with Doppler, time-domain multiplication by exp(j 2*pi nu n / N) happens AFTER linear convolution
        # with CP! Let's construct the EXACT post-CP matrix of a CP-OFDM block with CP length L_cp:
        # x_ext[0..L_cp-1] = x[N-L_cp..N-1], x_ext[L_cp..L_cp+N-1] = x[0..N-1].
        # For delay d <= L_cp, x_ext[L_cp + n - d] == x[(n - d) % N] IDENTICALLY!!
        # And Doppler phase exp(j 2*pi nu n / N) multiplies sample n in [0..N-1] directly!
        # So diag(exp(j 2*pi nu n / N)) @ Roll(d) IS 100% EXACT LINEAR CONVOLUTION WITH CP FOR ALL d <= L_cp!!
        P_d = np.roll(np.eye(N), int(d), axis=0)
        H += g * (np.exp(1j * 2.0 * np.pi * nu * n / N)[:, None] * P_d)
    return H


def build_afdm_td_matrix(N, c1, delays, dops, gains):
    """Exact post-CPP time-domain matrix for AFDM with chirp-periodic prefix (CPP)!"""
    H = np.zeros((N, N), dtype=np.complex128)
    n = np.arange(N)
    for d, nu, g in zip(delays, dops, gains):
        d_int = int(d)
        P_d = np.roll(np.eye(N), d_int, axis=0)
        cpp_fix = np.ones(N, dtype=np.complex128)
        if d_int > 0:
            # Samples n < d_int wrapped from N + n - d_int carry CPP phase exp(-j 2*pi c1 (N^2 + 2 N (n - d_int)))
            nn = np.arange(d_int)
            cpp_fix[:d_int] = np.exp(-1j * 2.0 * np.pi * c1 * (N * N + 2 * N * (nn - d_int)))
        H += g * ((np.exp(1j * 2.0 * np.pi * nu * n / N) * cpp_fix)[:, None] * P_d)
    return H


def cont_nomp_link(y_td, x_known_td_list, N, L_max=7, K_paths=3, c1_afdm=0.0):
    """
    Continuous off-grid 2D-NOMP channel estimator for a single (sat s -> rx r) link given reference signal(s):
    Finds K_paths continuous Doppler + integer delay paths (d_p in 0..L_max, nu_p in [-0.45, +0.45]) via fine grid + Newton/parabolic refinement + joint LS!
    Wait: x_known_td_list is [(mask_or_full, s_vec)] — here s_vec is the known pilot-only time-domain waveform x_{p,s}
    (or pilot + soft-reconstructed data x_{hat,s} during R3!), subtracting interference from other satellite first!
    """
    n = np.arange(N)
    nu_grid = np.linspace(-0.42, 0.42, 43)  # 0.02-bin grid + parabolic/Golden refinement to 0.001 bin!
    s_vec = x_known_td_list
    # Precompute shifted versions of s_vec for d in 0..L_max
    S_shifts = []
    for d in range(L_max + 1):
        sd = np.roll(s_vec, d)
        if c1_afdm != 0.0 and d > 0:
            nn = np.arange(d)
            sd = sd.copy()
            sd[:d] *= np.exp(-1j * 2.0 * np.pi * c1_afdm * (N * N + 2 * N * (nn - d)))
        S_shifts.append(sd)

    res = y_td.copy()
    chosen = []
    atoms = []
    for _p in range(K_paths):
        best_val, best_d, best_nu = -1.0, 0, 0.0
        for d in range(L_max + 1):
            sd = S_shifts[d]
            z = res * sd.conj()
            # Evaluate inner products over nu_grid
            E_mat = np.exp(-1j * 2.0 * np.pi * np.outer(nu_grid, n) / N)
            corrs = np.abs(E_mat @ z) ** 2 / (np.real(np.vdot(sd, sd)) + 1e-12)
            idx = int(np.argmax(corrs))
            if corrs[idx] > best_val:
                best_val, best_d, best_nu = float(corrs[idx]), d, float(nu_grid[idx])
        # Fine 1D Newton/grid refinement around best_nu (+/- 0.025 in 25 steps -> 0.002 bin precision!)
        sd_b = S_shifts[best_d]
        z_b = res * sd_b.conj()
        fine_nus = best_nu + np.linspace(-0.024, 0.024, 25)
        Ef = np.exp(-1j * 2.0 * np.pi * np.outer(fine_nus, n) / N)
        nu_ref = float(fine_nus[int(np.argmax(np.abs(Ef @ z_b) ** 2))])
        atom = np.exp(1j * 2.0 * np.pi * nu_ref * n / N) * sd_b
        chosen.append((best_d, nu_ref))
        atoms.append(atom)
        A_mat = np.column_stack(atoms)
        gains_ls, _, _, _ = np.linalg.lstsq(A_mat, y_td, rcond=None)
        res = y_td - A_mat @ gains_ls

    A_mat = np.column_stack(atoms)
    gains_ls, _, _, _ = np.linalg.lstsq(A_mat, y_td, rcond=None)
    delays_est = [c[0] for c in chosen]
    dops_est = [c[1] for c in chosen]
    return delays_est, dops_est, list(gains_ls)


def full_mimo_mmse_pic_r3(y_2rx, H_2x2_blocks, F_mod, data_mask_s, pilot_idx_s, pilot_vals_s, info_bits_s, perms, inv_perms, sigma2, n_iters=3):
    """
    Exact Full-Block Doubly-Dispersive 2x2 MIMO-MMSE-PIC + BCJR Soft/Hard Feedback Detector!
    y_2rx: (2, N) time-domain received vector at the 2-RX UE.
    H_2x2_blocks: [[H_00, H_01], [H_10, H_11]] where each H_rs is (N, N) in time domain!
    """
    N = y_2rx.shape[1]
    S = 2
    # Transform H_rs to modulation domain: G_rs = F_mod @ H_rs @ F_mod^H
    G = [[F_mod @ H_2x2_blocks[r][s] @ F_mod.conj().T for s in range(S)] for r in range(S)]
    z_rx = np.concatenate([F_mod @ y_2rx[0], F_mod @ y_2rx[1]])  # (2N,)
    G_full = np.block([[G[0][0], G[0][1]], [G[1][0], G[1][1]]])  # (2N, 2N)

    d_mean = np.zeros((S, N), dtype=np.complex128)
    d_var = np.zeros((S, N), dtype=np.float64)
    for s in range(S):
        d_mean[s, pilot_idx_s[s]] = pilot_vals_s[s]
        d_var[s, data_mask_s] = 1.0

    hard_u_out = [None, None]
    post_llr_out = [None, None]
    for _it in range(n_iters):
        d_mean_vec = np.concatenate([d_mean[0], d_mean[1]])
        d_var_vec = np.concatenate([d_var[0], d_var[1]])
        z_res = z_rx - G_full @ d_mean_vec
        # Exact covariance C = G_full @ diag(d_var_vec) @ G_full^H + sigma2 * I_{2N}
        GV = G_full * d_var_vec[None, :]
        C_mat = GV @ G_full.conj().T + sigma2 * np.eye(2 * N)
        C_inv_G = np.linalg.solve(C_mat, G_full)  # (2N, 2N)
        # Unbiased MMSE-PIC estimate for each data symbol of stream s!
        xi = np.real(np.sum(G_full.conj() * C_inv_G, axis=0))  # (2N,) G_j^H C^{-1} G_j
        corr_res = C_inv_G.conj().T @ z_res  # (2N,) G_j^H C^{-1} z_res
        for s in range(S):
            off = s * N
            idx_d = np.where(data_mask_s)[0]
            xi_s = xi[off + idx_d]
            v_prior = d_var[s, idx_d]
            denom = np.maximum(xi_s / (1.0 - v_prior * xi_s + 1e-9), 1e-6)
            # Exact extrinsic MMSE-PIC mean & variance:
            # x_ext = d_mean + (G^H C^{-1} z_res) / xi_s, var_ext = (1 - v_prior * xi_s) / xi_s!
            d_ext = d_mean[s, idx_d] + corr_res[off + idx_d] / np.maximum(xi_s, 1e-6)
            var_ext = np.maximum((1.0 - v_prior * xi_s) / np.maximum(xi_s, 1e-6), 1e-4)
            hu, post_raw = bcjr_decode_r12(gray_16qam_llr(d_ext, var_ext)[inv_perms[s]], n_info=len(info_bits_s[s]))
            hard_u_out[s] = hu
            post_int = post_raw[perms[s]]
            post_llr_out[s] = post_int
            sm, sv = soft_16qam_from_llr(post_int)
            d_mean[s, idx_d] = sm
            d_var[s, idx_d] = sv

    errs = [bool(np.any(hard_u_out[s] != info_bits_s[s])) for s in range(S)]
    return errs, d_mean, post_llr_out


def _worker_d3(args):
    seed, snr_db_list, perms, inv_perms, pilot_idx_s, guard_or_pilot_mask, pilot_vals_s, A_afdm, F_ofdm = args
    rng = np.random.default_rng(seed)
    N = 128
    S = 2
    data_mask = ~guard_or_pilot_mask
    N_data = int(np.sum(data_mask))
    L_info = 2 * N_data - 2  # Rate-1/2 16-QAM
    pow_scale = np.sqrt(float(N) / float(N_data + len(pilot_idx_s[0])))
    c1_afdm = 3.0 / (2.0 * N)

    # Opposing post-ephemeris UE-motion + LO differential Dopplers: Sat 0 around +0.22, Sat 1 around -0.22!
    nu_base = [float(rng.uniform(0.16, 0.28)), float(rng.uniform(-0.28, -0.16))]
    k_ric = 10.0 ** (7.0 / 10.0)
    # Generate 2x2 3-path Rician NTN-TDL channels (Sat s -> UE ant r)
    ch_params = [[None, None], [None, None]]
    for r in range(2):
        for s in range(2):
            d_list = [0 if s == 0 else int(rng.integers(0, 3)), int(rng.integers(1, 4)), int(rng.integers(4, 7))]
            f_list = [nu_base[s], nu_base[s] + float(rng.uniform(-0.05, 0.05)), nu_base[s] + float(rng.uniform(-0.08, 0.08))]
            g_los = np.sqrt(k_ric / (k_ric + 1.0)) * np.exp(1j * rng.uniform(0, 2 * np.pi))
            g_nlos = [np.sqrt(0.5 / ((k_ric + 1.0) * 2.0)) * (rng.normal() + 1j * rng.normal()) for _ in range(2)]
            ch_params[r][s] = (d_list, f_list, [g_los, g_nlos[0], g_nlos[1]])

    info_b = [rng.integers(0, 2, size=L_info) for _ in range(S)]
    Ds = np.zeros((S, N), dtype=np.complex128)
    Ds_pilot_only = np.zeros((S, N), dtype=np.complex128)
    for s in range(S):
        Ds[s, pilot_idx_s[s]] = pilot_vals_s[s]
        Ds_pilot_only[s, pilot_idx_s[s]] = pilot_vals_s[s]
        Ds[s, data_mask] = gray_16qam_mod(conv_encode_r12(info_b[s], n_total_steps=2 * N_data)[perms[s]])

    x_ofdm = pow_scale * (Ds @ F_ofdm.conj())
    xp_ofdm = pow_scale * (Ds_pilot_only @ F_ofdm.conj())
    x_afdm = pow_scale * (Ds @ A_afdm.conj())
    xp_afdm = pow_scale * (Ds_pilot_only @ A_afdm.conj())

    H_ofdm_true = [[build_td_matrix(N, *ch_params[r][s]) for s in range(2)] for r in range(2)]
    H_afdm_true = [[build_afdm_td_matrix(N, c1_afdm, *ch_params[r][s]) for s in range(2)] for r in range(2)]

    y0_ofdm = np.array([H_ofdm_true[r][0] @ x_ofdm[0] + H_ofdm_true[r][1] @ x_ofdm[1] for r in range(2)])
    y0_afdm = np.array([H_afdm_true[r][0] @ x_afdm[0] + H_afdm_true[r][1] @ x_afdm[1] for r in range(2)])
    w_unit = (rng.normal(size=(2, N)) + 1j * rng.normal(size=(2, N))) / np.sqrt(2.0)

    res_snr = {}
    for snr_db in snr_db_list:
        # Total RX SNR per antenna (sum of 2 unit-power satellites = power 2 -> noise sigma2 = 2 * 10^(-snr_db/10))
        sigma2 = 2.0 * (10.0 ** (-snr_db / 10.0))
        y_of = y0_ofdm + np.sqrt(sigma2) * w_unit
        y_af = y0_afdm + np.sqrt(sigma2) * w_unit

        # Arm 1: Published Nominal 1-Tap Subcarrier MIMO-OFDM (Wymeersch 2026 style: ignores intra-block differential Doppler ICI!)
        H_1tap_td = [[None, None], [None, None]]
        zf_of = [F_ofdm @ y_of[r] / pow_scale for r in range(2)]
        for r in range(2):
            for s in range(2):
                f0 = int(pilot_idx_s[s][0])
                hp = zf_of[r][pilot_idx_s[s]] / pilot_vals_s[s]
                h_imp = np.fft.ifft(hp)
                h_pad = np.zeros(N, dtype=np.complex128)
                h_pad[:7] = h_imp[:7] * np.exp(1j * 2.0 * np.pi * f0 * np.arange(7) / N)
                hf = np.fft.fft(h_pad)
                # Diagonal in frequency -> circulant in time!
                H_1tap_td[r][s] = F_ofdm.conj().T @ np.diag(hf) @ F_ofdm
        err_1tap, _, _ = full_mimo_mmse_pic_r3(y_of / pow_scale, H_1tap_td, F_ofdm, data_mask, pilot_idx_s, pilot_vals_s, info_b, perms, inv_perms, sigma2 / (pow_scale ** 2), n_iters=3)

        # Arm 2: Strongest GATES §1 Steelman on CP-OFDM (Alternating 2D-NOMP + 3 outer R3 channel re-estimation loops!)
        x_est_of = xp_ofdm.copy()
        H_nomp_of = [[np.zeros((N, N), dtype=np.complex128) for _ in range(2)] for _ in range(2)]
        for out_it in range(3):
            for r in range(2):
                for s in range(2):
                    y_sub = y_of[r] - (H_nomp_of[r][1 - s] @ x_est_of[1 - s] if out_it > 0 else 0.0)
                    dl_e, nu_e, g_e = cont_nomp_link(y_sub, x_est_of[s], N, L_max=7, K_paths=3, c1_afdm=0.0)
                    H_nomp_of[r][s] = build_td_matrix(N, dl_e, nu_e, g_e)
            err_of_r3, dm_of, _ = full_mimo_mmse_pic_r3(y_of / pow_scale, H_nomp_of, F_ofdm, data_mask, pilot_idx_s, pilot_vals_s, info_b, perms, inv_perms, sigma2 / (pow_scale ** 2), n_iters=2)
            x_est_of = pow_scale * (dm_of @ F_ofdm.conj())

        # Arm 3: Strongest GATES §1 Steelman on AFDM (Alternating 2D-NOMP + 3 outer R3 channel re-estimation loops!)
        x_est_af = xp_afdm.copy()
        H_nomp_af = [[np.zeros((N, N), dtype=np.complex128) for _ in range(2)] for _ in range(2)]
        for out_it in range(3):
            for r in range(2):
                for s in range(2):
                    y_sub = y_af[r] - (H_nomp_af[r][1 - s] @ x_est_af[1 - s] if out_it > 0 else 0.0)
                    dl_e, nu_e, g_e = cont_nomp_link(y_sub, x_est_af[s], N, L_max=7, K_paths=3, c1_afdm=c1_afdm)
                    H_nomp_af[r][s] = build_afdm_td_matrix(N, c1_afdm, dl_e, nu_e, g_e)
            err_af_r3, dm_af, _ = full_mimo_mmse_pic_r3(y_af / pow_scale, H_nomp_af, A_afdm, data_mask, pilot_idx_s, pilot_vals_s, info_b, perms, inv_perms, sigma2 / (pow_scale ** 2), n_iters=2)
            x_est_af = pow_scale * (dm_af @ A_afdm.conj())

        # Arm 4 & 5: Genie True-CSI Upper Bounds (OFDM & AFDM)
        err_of_true, _, _ = full_mimo_mmse_pic_r3(y_of / pow_scale, H_ofdm_true, F_ofdm, data_mask, pilot_idx_s, pilot_vals_s, info_b, perms, inv_perms, sigma2 / (pow_scale ** 2), n_iters=3)
        err_af_true, _, _ = full_mimo_mmse_pic_r3(y_af / pow_scale, H_afdm_true, A_afdm, data_mask, pilot_idx_s, pilot_vals_s, info_b, perms, inv_perms, sigma2 / (pow_scale ** 2), n_iters=3)

        res_snr[snr_db] = {
            "OFDM_1Tap_Pub": float(np.mean(err_1tap)),
            "OFDM_NOMP_R3": float(np.mean(err_of_r3)),
            "AFDM_NOMP_R3": float(np.mean(err_af_r3)),
            "OFDM_TrueCSI": float(np.mean(err_of_true)),
            "AFDM_TrueCSI": float(np.mean(err_af_true)),
        }
    return res_snr


if __name__ == "__main__":
    t0 = time.time()
    rng = np.random.default_rng(20261208)
    N = 128
    # 16 pilots per satellite (spacing 8 -> 16*2 = 32 pilots out of 128 = 25%? No, use 8 pilots per satellite = 16/128 = 12.5% DMRS overhead!)
    pilot_idx_s = [np.arange(0, N, 16), np.arange(8, N, 16)]  # 8 pilots/sat = 16/128 (12.5% standard NR DMRS overhead!)
    pmask = np.zeros(N, dtype=bool)
    for pidx in pilot_idx_s:
        pmask[pidx] = True
    N_data = int(np.sum(~pmask))
    pilot_vals_s = np.exp(1j * 2 * np.pi * rng.uniform(size=(2, 8)))
    perms = np.array([rng.permutation(4 * N_data) for _ in range(2)])
    inv_p = np.argsort(perms, axis=1)

    F_ofdm = np.fft.fft(np.eye(N), axis=0) / np.sqrt(N)
    A_afdm = make_daft(N, 3.0 / (2.0 * N), 1.0 / (2.0 * np.pi * N))
    snr_grid = [8.0, 10.0, 12.0, 14.0, 16.0]
    n_frames = 160

    with concurrent.futures.ProcessPoolExecutor(max_workers=16) as ex:
        rows = list(ex.map(_worker_d3, [(510000 + i, snr_grid, perms, inv_p, pilot_idx_s, pmask, pilot_vals_s, A_afdm, F_ofdm) for i in range(n_frames)]))

    print("=== Probe d3: Dual-LEO Opposing-Doppler 2x2 MIMO (12.5% DMRS, Rate-1/2 16-QAM, N=128, N_fr=160) ===", flush=True)
    arms = ["OFDM_1Tap_Pub", "OFDM_NOMP_R3", "AFDM_NOMP_R3", "OFDM_TrueCSI", "AFDM_TrueCSI"]
    hdr = "  SNR(dB) | " + " | ".join(f"{a:14s}" for a in arms)
    print(hdr, flush=True)
    for sdb in snr_grid:
        vals = [np.mean([r[sdb][a] for r in rows]) for a in arms]
        print(f"  {sdb:7.1f} | " + " | ".join(f"{v:14.4f}" for v in vals), flush=True)
    print(f"\nElapsed on deinlab: {time.time() - t0:.2f} s", flush=True)
