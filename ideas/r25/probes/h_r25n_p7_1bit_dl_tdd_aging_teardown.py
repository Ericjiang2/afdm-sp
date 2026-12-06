#!/usr/bin/env python3
"""Wave-4 Teardown Probe p7 (Switched Sub-Topic B after 6 Receiver-Side Drops):
Transmit-Side Coarse-Quantized (1-bit / 2-bit DAC) Multi-User Doubly-Dispersive Downlink
Precoding under Realistic TDD Turnaround Path-Phase Aging (`跨层倒挂` & `地板倍数` Ledgers).

Anchors:
  - Y. Wang, X. Yi, H. Hou, W. Wang & S. Jin, "Robust Symbol-Level Precoding for Massive MIMO
    Communication Under Channel Aging," IEEE TWC, vol. 23, no. 9, Sept. 2024.
  - S. Jacobsson, G. Durisi, M. Coldrey, T. Goldstein & C. Studer, "Quantized Precoding for
    Massive MU-MIMO," IEEE TCOM, 2017 (SQUID / discrete coordinate descent).
  - B. Rexhepi, C. Studer & G. Abreu, arXiv:2607.15959, Jul. 2026; E. Bjornson et al., arXiv:2602.23856, Feb. 2026.

Tests whether ANY >= 2x A-tier headroom exists between:
  (1) Oracle_TrueFutureH_SLP (same 1-bit / 2-bit DAC hardware, genie future drifted H_DL),
  (2) Textbook Steelmen equipped with identical uplink path CSI + aging variance + R1 grids:
      - Steel_LinearRobBussgang_R1 (path-covariance robust linear RZF + 1/2-bit DAC),
      - Steel_NominalSLP_Tikhonov_R1 (nominal H_hat discrete SLP + R1 Tikhonov proximity to u_rob),
      - Steel_WangJin24_TotalCovSLP_R1 (Wang-Jin TWC'24 posterior path-covariance discrete SLP + R1),
  plus zero-genie Distortion-Only Path-Subspace Nulling check (`DistortionPathNull_SLP`).
"""
import os
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

import json
import time
from concurrent.futures import ProcessPoolExecutor
import numpy as np

from h_r25n_p1_ul_pa_pn_dd_teardown import (
    make_daft,
    conv_encode_rate,
    bcjr_decode,
    CONST_16QAM,
    CONST_64QAM,
    physical_channel_matrix,
    symbols_to_llr,
)

N_SUB = 64
L_CP = 8
M_TX = 20
K_UE = 4
P_PATH = 3


def quantize_dac(u, dac_bits, m_tx):
    """Per-sample per-antenna 1-bit or 2-bit uniform Cartesian DAC normalized to unit total array power."""
    if dac_bits == 1:
        # Levels in {+/- 1} / sqrt(2 * M_TX)
        lvl = 1.0 / np.sqrt(2.0 * m_tx)
        xr = np.where(np.real(u) >= 0.0, lvl, -lvl)
        xi = np.where(np.imag(u) >= 0.0, lvl, -lvl)
        return xr + 1j * xi
    elif dac_bits == 2:
        # Levels in {-3, -1, +1, +3} * d, where E[r^2 + i^2] for equal-prob or matched step:
        # Use standard {-3, -1, +1, +3} normalized so unit-variance complex Gaussian maps cleanly
        # Step delta for N(0, 1/(2*M_TX)) per real dim is ~ 0.996 * sigma; normalize output frame energy to N_SUB!
        sig_1d = float(np.sqrt(np.mean(np.abs(u) ** 2) / 2.0 + 1e-12))
        thr = 2.0 * (0.9957 * sig_1d)
        lo = 0.9957 * sig_1d
        hi = 2.9871 * sig_1d
        ur, ui = np.real(u), np.imag(u)
        xr = np.where(ur >= 0.0, np.where(ur >= thr, hi, lo), np.where(ur <= -thr, -hi, -lo))
        xi = np.where(ui >= 0.0, np.where(ui >= thr, hi, lo), np.where(ui <= -thr, -hi, -lo))
        q = xr + 1j * xi
        # Normalize average power per time sample to 1.0 (total energy = N_SUB)
        return q * np.sqrt(float(N_SUB) / max(float(np.sum(np.abs(q) ** 2)), 1e-12))
    raise ValueError(dac_bits)


def discrete_q_cd(Q_herm, b_lin, x_init, dac_bits, m_tx, n_sweeps=3):
    """Fast rank-1 coordinate descent minimizing:
         J(x) = x^H Q_herm x - 2 Re(b_lin^H x)
    over discrete 1-bit or 2-bit DAC alphabet at each antenna-time sample!
    Note: gradient w.r.t. x_j around x_{-j}:
         J(x_j) = Q_jj |x_j|^2 + 2 Re( (g_minus_j - b_j)^* x_j ),
    where g = Q_herm @ x and g_minus_j = g_j - Q_jj * x_j!
    """
    x = x_init.copy()
    dim = len(x)
    if dac_bits == 1:
        lvl = 1.0 / np.sqrt(2.0 * m_tx)
        cand_1d = np.array([-lvl, lvl])
    else:
        # 2-bit alphabet {-3, -1, +1, +3} * d with average power 1/m_tx -> E[c_r^2] = 0.5/m_tx
        # For uniform {-3,-1,1,3}*d, mean square is 5*d^2; in practice outer states are rarer (~0.25 prob -> ~3.2*d^2)
        d = 1.0 / np.sqrt(6.8 * m_tx)
        cand_1d = np.array([-3.0 * d, -1.0 * d, 1.0 * d, 3.0 * d])

    diag_Q = np.real(np.diag(Q_herm))
    g = Q_herm @ x
    for _ in range(n_sweeps):
        changed = 0
        for j in range(dim):
            qjj = max(float(diag_Q[j]), 1e-12)
            c_lin = (g[j] - qjj * x[j]) - b_lin[j]  # minimize qjj*(xr^2 + xi^2) + 2*(Re(c_lin)*xr + Im(c_lin)*xi)
            if dac_bits == 1:
                xr_new = -lvl if c_lin.real >= 0.0 else lvl
                xi_new = -lvl if c_lin.imag >= 0.0 else lvl
            else:
                xr_new = float(cand_1d[int(np.argmin(qjj * (cand_1d ** 2) + 2.0 * c_lin.real * cand_1d))])
                xi_new = float(cand_1d[int(np.argmin(qjj * (cand_1d ** 2) + 2.0 * c_lin.imag * cand_1d))])
            x_new = xr_new + 1j * xi_new
            dx = x_new - x[j]
            if abs(dx) > 1e-12:
                x[j] = x_new
                g += Q_herm[:, j] * dx
                changed += 1
        if changed == 0:
            break
    # Enforce exact total frame transmit energy = N_SUB across all arms!
    x_norm = x * np.sqrt(float(N_SUB) / max(float(np.sum(np.abs(x) ** 2)), 1e-12))
    return x_norm


def decode_ue_frames(x_vec, H_dl_blocks, Phi_mod, data_idx, pil_idx, s_pil_val, sigma2, bits_u, n_info, qam_order, perm, inv_perm):
    """Each single-antenna UE k independently receives y_k = H_dl_k @ x_vec + w_k,
    estimates its OWN effective scalar downlink gain/phase from its dedicated pilot slot (plus
    optional genie scalar check to guarantee zero UE scalar-estimation artifact), and decodes!"""
    N_d = len(data_idx)
    Phi_H = Phi_mod.conj().T
    fers_blind, fers_genie = [], []
    rng_n = np.random.default_rng(918273 + int(round(sigma2 * 1e7)))
    for k in range(K_UE):
        w_k = np.sqrt(sigma2 / 2.0) * (rng_n.standard_normal(N_SUB) + 1j * rng_n.standard_normal(N_SUB))
        y_td = H_dl_blocks[k] @ x_vec + w_k
        y_dom = Phi_mod @ y_td  # Demodulate in AFDM/OFDM symbol domain!

        # 1) Blind scalar effective gain from UE k's own pilot bin pil_idx[k]:
        g_blind = y_dom[pil_idx[k]] / s_pil_val
        # 2) Genie MMSE scalar gain on actual noiseless data symbols (to be 100% sure no DL pilot noise inflates gap!)
        y_nless = Phi_mod @ (H_dl_blocks[k] @ x_vec)
        s_true_d = bits_u[k]["s_syms"]
        g_genie = np.vdot(s_true_d, y_nless[data_idx]) / max(float(np.sum(np.abs(s_true_d) ** 2)), 1e-12)
        err_floor = float(np.mean(np.abs(y_nless[data_idx] - g_genie * s_true_d) ** 2))

        for g_use, fl_list in ((g_blind, fers_blind), (g_genie, fers_genie)):
            g2 = max(abs(g_use) ** 2, 1e-8)
            s_hat = y_dom[data_idx] / g_use
            eff_var = (sigma2 + max(err_floor, 1e-4)) / g2
            llrs = symbols_to_llr(s_hat, np.full(N_d, eff_var), qam_order=qam_order)
            b_hat, _ = bcjr_decode(llrs[inv_perm], n_info, rate_mode="1/2")
            fl_list.append(int(not np.array_equal(b_hat, bits_u[k]["bits"])))
    return float(np.mean(fers_genie)), float(np.mean(fers_blind))


def simulate_frame(args):
    seed, snr_db, dac_bits, sigma_phi_rad = args
    rng = np.random.default_rng(seed)
    qam_order = 16 if dac_bits == 1 else 64
    bps = 4 if dac_bits == 1 else 6
    const = CONST_16QAM if dac_bits == 1 else CONST_64QAM

    # AFDM unitary transform on N_SUB = 64:
    c1 = 3.0 / (2.0 * N_SUB)
    c2 = 1.0 / (2.0 * N_SUB)
    A_mod = make_daft(N_SUB, c1, c2)
    Phi_H = A_mod.conj().T

    # 4 dedicated DL scalar pilot bins [0, 1, 2, 3] + 4 guard bins [4..7], 56 data symbols [8..63]!
    pil_idx = [0, 1, 2, 3]
    data_idx = np.arange(8, N_SUB)
    N_d = len(data_idx)  # 56
    s_pil_val = np.sqrt(2.0)

    n_coded = N_d * bps
    n_info = n_coded // 2 - 6
    perm = np.arange(n_coded).reshape(bps, N_d).T.ravel()
    inv_perm = np.argsort(perm)

    bits_u = []
    S_target_dom = np.zeros((K_UE, N_SUB), dtype=complex)
    for k in range(K_UE):
        bits = rng.integers(0, 2, size=n_info)
        cb = conv_encode_rate(bits, rate_mode="1/2")[perm].reshape(N_d, bps)
        if bps == 4:
            sidx = (cb[:, 0] << 3) | (cb[:, 1] << 2) | (cb[:, 2] << 1) | cb[:, 3]
        else:
            sidx = (cb[:, 0] << 5) | (cb[:, 1] << 4) | (cb[:, 2] << 3) | (cb[:, 3] << 2) | (cb[:, 4] << 1) | cb[:, 5]
        s_syms = const[sidx]
        S_target_dom[k, pil_idx[k]] = s_pil_val
        S_target_dom[k, data_idx] = s_syms
        bits_u.append({"bits": bits, "s_syms": s_syms})

    # Desired time-domainnoiseless signal at each UE k: d_des_k = Phi_H @ S_target_dom[k]
    d_des = np.concatenate([Phi_H @ S_target_dom[k] for k in range(K_UE)])  # length K_UE * N_SUB = 256

    # Build multi-path doubly-dispersive MISO channels: M_TX = 20 -> K_UE = 4, P_PATH = 3 paths/UE!
    # Stack x_vec in C^(M_TX * N_SUB = 1280) ordered by antenna m: x_vec[m*N_SUB : (m+1)*N_SUB].
    theta_centers = np.deg2rad(np.array([-52.0, -18.0, 18.0, 52.0]))
    H_hat_k = []       # list of 4 matrices, each (N_SUB, M_TX * N_SUB)
    H_dl_k = []        # list of 4 drifted DL matrices, each (N_SUB, M_TX * N_SUB)
    H_paths_all = []   # list of K_UE * P_PATH = 12 matrices, each (N_SUB, M_TX * N_SUB)

    m_idx = np.arange(M_TX)
    for k in range(K_UE):
        taus = np.array([rng.uniform(0.0, 0.8), rng.uniform(0.9, 1.9), rng.uniform(2.0, 3.0)])
        nus = rng.uniform(-1.6, 1.6, size=P_PATH)
        ths = theta_centers[k] + np.deg2rad(rng.uniform(-10.0, 10.0, size=P_PATH))
        p_amps = np.array([0.68, 0.52, 0.51]) * np.exp(1j * rng.uniform(0, 2 * np.pi, size=P_PATH))
        # Turnaround path-phase drift delta_phi ~ N(0, sigma_phi^2) + small micro-Doppler drift!
        d_phis = rng.normal(0.0, sigma_phi_rad, size=P_PATH)
        d_nus = rng.normal(0.0, 0.08 * sigma_phi_rad, size=P_PATH)

        Hk_nom = np.zeros((N_SUB, M_TX * N_SUB), dtype=complex)
        Hk_drf = np.zeros((N_SUB, M_TX * N_SUB), dtype=complex)
        for p in range(P_PATH):
            B_p = physical_channel_matrix(N_SUB, L_CP, np.array([taus[p]]), np.array([nus[p]]), np.array([p_amps[p]]), "AFDM", c1)
            B_p_dl = physical_channel_matrix(
                N_SUB, L_CP, np.array([taus[p]]), np.array([nus[p] + d_nus[p]]), np.array([p_amps[p] * np.exp(1j * d_phis[p])]), "AFDM", c1
            )
            # Normalized steering vector a(th) with ||a||_2 = 1 -> per-antenna gain 1/M_TX so E[||h_k||_2^2] = M_TX?
            # Wait: standard MISO channel has h_{k,m} ~ CN(0, 1) so ||h_k||_2^2 = M_TX! Let's use unit-modulus exp(j pi m sin(th))!
            a_m = np.exp(1j * np.pi * m_idx * np.sin(ths[p]))
            Hp_row = np.hstack([a_m[m] * B_p for m in range(M_TX)])
            Hp_dl_row = np.hstack([a_m[m] * B_p_dl for m in range(M_TX)])
            Hk_nom += Hp_row
            Hk_drf += Hp_dl_row
            H_paths_all.append(Hp_row)
        H_hat_k.append(Hk_nom)
        H_dl_k.append(Hk_drf)

    H_hat_all = np.vstack(H_hat_k)      # (256, 1280)
    H_dl_all = np.vstack(H_dl_k)        # (256, 1280)
    H_paths_mat = np.vstack(H_paths_all)  # (768, 1280)

    rho = float(np.exp(-0.5 * (sigma_phi_rad ** 2)))
    one_m_rho2 = max(1.0 - rho * rho, 0.0)
    sigma2 = 10.0 ** (-snr_db / 10.0)

    Gram_nom = H_hat_all.conj().T @ H_hat_all
    Gram_paths = H_paths_mat.conj().T @ H_paths_mat
    dim = M_TX * N_SUB
    I_dim = np.eye(dim, dtype=complex)

    # 0) Linear Path-Covariance Robust Reference u_rob (normalized to total energy N_SUB):
    # Push-through or direct 1280x1280 solve (takes ~25 ms once!)
    Q_lin_rob = (rho * rho) * Gram_nom + one_m_rho2 * Gram_paths + (K_UE * sigma2 + 0.25) * I_dim
    u_rob_raw = np.linalg.solve(Q_lin_rob, rho * (H_hat_all.conj().T @ d_des))
    u_rob = u_rob_raw * np.sqrt(float(N_SUB) / max(float(np.sum(np.abs(u_rob_raw) ** 2)), 1e-12))

    # Estimate natural constellation gain beta from u_rob:
    beta_nom = float(np.real(np.vdot(d_des, H_hat_all @ u_rob)) / max(float(np.sum(np.abs(d_des) ** 2)), 1e-12))
    x_init_rob = quantize_dac(u_rob, dac_bits, M_TX)

    # 1) Bench_ZeroAging_NominalSLP (verify 0% FER at sigma_phi=0!)
    Q_bench = Gram_nom + 0.02 * I_dim
    b_bench = beta_nom * (H_hat_all.conj().T @ d_des)
    x_bench = discrete_q_cd(Q_bench, b_bench, quantize_dac(np.linalg.solve(Gram_nom + 0.5 * I_dim, H_hat_all.conj().T @ d_des), dac_bits, M_TX), dac_bits, M_TX, n_sweeps=3)
    fer_bench_zero_age, _ = decode_ue_frames(x_bench, H_hat_k, A_mod, data_idx, pil_idx, s_pil_val, sigma2, bits_u, n_info, qam_order, perm, inv_perm)

    # 2) Oracle_TrueFutureH_SLP (genie H_dl_all on same 1/2-bit DAC!)
    Gram_dl = H_dl_all.conj().T @ H_dl_all
    u_dl_init = quantize_dac(np.linalg.solve(Gram_dl + 0.5 * I_dim, H_dl_all.conj().T @ d_des), dac_bits, M_TX)
    beta_dl = float(np.real(np.vdot(d_des, H_dl_all @ u_dl_init)) / max(float(np.sum(np.abs(d_des) ** 2)), 1e-12)) * 1.15
    x_oracle = discrete_q_cd(Gram_dl + 0.02 * I_dim, beta_dl * (H_dl_all.conj().T @ d_des), u_dl_init, dac_bits, M_TX, n_sweeps=3)
    fer_oracle_genie, fer_oracle_blind = decode_ue_frames(x_oracle, H_dl_k, A_mod, data_idx, pil_idx, s_pil_val, sigma2, bits_u, n_info, qam_order, perm, inv_perm)

    # 3) Steel_LinearRobBussgang_R1 (sweep linear reg alpha in R1!)
    best_lin_rob = 1.0
    for alpha_r1 in (0.05, 0.25, 1.0, 4.0):
        u_try = np.linalg.solve((rho * rho) * Gram_nom + one_m_rho2 * Gram_paths + alpha_r1 * I_dim, rho * (H_hat_all.conj().T @ d_des))
        x_try = quantize_dac(u_try, dac_bits, M_TX)
        fg, _ = decode_ue_frames(x_try, H_dl_k, A_mod, data_idx, pil_idx, s_pil_val, sigma2, bits_u, n_info, qam_order, perm, inv_perm)
        best_lin_rob = min(best_lin_rob, fg)

    # 4) Steel_NominalSLP_Tikhonov_R1 (sweep isotropic Tikhonov penalty lam * ||x - u_rob||^2)
    best_nom_slp = 1.0
    b_nom_base = beta_nom * (H_hat_all.conj().T @ d_des)
    for lam_tik in (0.0, 0.3, 1.5, 6.0):
        Q_t = Gram_nom + (lam_tik + 0.02) * I_dim
        b_t = b_nom_base + lam_tik * u_rob
        x_t = discrete_q_cd(Q_t, b_t, x_init_rob, dac_bits, M_TX, n_sweeps=3)
        fg, _ = decode_ue_frames(x_t, H_dl_k, A_mod, data_idx, pil_idx, s_pil_val, sigma2, bits_u, n_info, qam_order, perm, inv_perm)
        best_nom_slp = min(best_nom_slp, fg)

    # 5) Steel_WangJin24_TotalCovSLP_R1 (Wang, Yi, Hou, Wang & Jin IEEE TWC Sept 2024 posterior covariance SLP + R1!)
    best_wangjin = 1.0
    for gam_wj in (0.25, 0.6, 1.0, 2.0):
        Q_wj = (rho * rho) * Gram_nom + (gam_wj * one_m_rho2) * Gram_paths + 0.02 * I_dim
        b_wj = (rho * beta_nom) * (H_hat_all.conj().T @ d_des)
        x_wj = discrete_q_cd(Q_wj, b_wj, x_init_rob, dac_bits, M_TX, n_sweeps=3)
        fg, _ = decode_ue_frames(x_wj, H_dl_k, A_mod, data_idx, pil_idx, s_pil_val, sigma2, bits_u, n_info, qam_order, perm, inv_perm)
        best_wangjin = min(best_wangjin, fg)

    # 6) Check_DistortionOnlyPathNull_SLP: ||H_hat x - beta d_des||^2 + gam * ||H_paths (x - u_rob)||^2
    # Expands as: x^H (Gram_nom + gam * Gram_paths) x - 2 Re( (beta H_hat^H d_des + gam Gram_paths u_rob)^H x )
    best_dist_null = 1.0
    Gp_urob = Gram_paths @ u_rob
    for gam_dn in (0.3, 1.0, 2.5):
        Q_dn = Gram_nom + gam_dn * Gram_paths + 0.02 * I_dim
        b_dn = b_nom_base + gam_dn * Gp_urob
        x_dn = discrete_q_cd(Q_dn, b_dn, x_init_rob, dac_bits, M_TX, n_sweeps=3)
        fg, _ = decode_ue_frames(x_dn, H_dl_k, A_mod, data_idx, pil_idx, s_pil_val, sigma2, bits_u, n_info, qam_order, perm, inv_perm)
        best_dist_null = min(best_dist_null, fg)

    return {
        "Bench_ZeroAge_NominalSLP": fer_bench_zero_age,
        "Oracle_TrueFutureH_SLP": fer_oracle_genie,
        "Steel_LinearRobBussgang_R1": best_lin_rob,
        "Steel_NominalSLP_Tikhonov_R1": best_nom_slp,
        "Steel_WangJin24_TotalCovSLP_R1": best_wangjin,
        "Check_DistortionOnlyPathNull_SLP": best_dist_null,
    }


def main():
    t0 = time.time()
    configs = [
        ("1bitDAC_16QAM_Age0.55rad", 1, 0.55, [4.0, 8.0, 12.0]),
        ("2bitDAC_64QAM_Age0.55rad", 2, 0.55, [10.0, 14.0, 18.0]),
    ]
    out = {}
    with ProcessPoolExecutor(max_workers=12) as ex:
        for name, dbits, sphi, snrs in configs:
            out[name] = {}
            for snr in snrs:
                rows = list(ex.map(simulate_frame, [(88000 + dbits * 10000 + int(snr * 10) + 1000 * f, snr, dbits, sphi) for f in range(24)]))
                agg = {k: float(np.mean([r[k] for r in rows])) for k in rows[0].keys()}
                out[name][f"SNR_{snr:.1f}dB"] = agg
                print(
                    f"[{name} | SNR={snr:.1f}dB] ZeroAge={agg['Bench_ZeroAge_NominalSLP']:.3f} | "
                    f"Oracle={agg['Oracle_TrueFutureH_SLP']:.3f} | LinRob={agg['Steel_LinearRobBussgang_R1']:.3f} | "
                    f"NomTikh={agg['Steel_NominalSLP_Tikhonov_R1']:.3f} | WangJin24={agg['Steel_WangJin24_TotalCovSLP_R1']:.3f} | "
                    f"DistNull={agg['Check_DistortionOnlyPathNull_SLP']:.3f}",
                    flush=True,
                )
    out["elapsed_sec"] = time.time() - t0
    with open("p7_1bit_dl_aging_summary.json", "w") as f:
        json.dump(out, f, indent=2)
    print(f"Done in {out['elapsed_sec']:.1f}s")


if __name__ == "__main__":
    main()
