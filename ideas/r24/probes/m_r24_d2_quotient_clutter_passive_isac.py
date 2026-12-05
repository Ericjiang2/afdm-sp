#!/usr/bin/env python3
"""
Round 24 Probe d2 (Runner m) — < 8 s:
Passive / Zero-Fronthaul Multi-User Doubly-Dispersive MIMO-AFDM / MIMO-OFDM ISAC under Clutter:
Reference-Quotient Clutter Alignment vs Clutter-Blind (He & Tao 2025) vs Spatial Clutter Nulling (Salman Dec 2025 + R1)
vs Rank-Drop TDMA Steelman vs Active Fronthaul Genie Oracle.

Scenario (3GPP Urban Vehicular / Roadside Passive ISAC, anchored on He, Wang, Tao & Sun arXiv:2506.07019 +
Rang Liu, Swindlehurst & Schober arXiv:2607.05119 + Salman, Bjornson & Demir arXiv:2512.02153):
  - BS has Nt = 8 antennas, total power P_max = 1.0, serving C = 3 single-antenna high-mobility 64-QAM users
    at angles theta_CU = [-35°, +5°, +40°], requiring per-user Comm SINR >= Gamma_req (e.g., 15 dB / 18 dB).
  - Strong urban roadside/building clutter scatterers exist BOTH co-located around User 1 (theta_c1 = -35° +/- 1.5°,
    e.g., buildings/guardrails flanking User 1's lane!) AND at an additional clutter patch (theta_c2 = +22°),
    with aggregate Clutter-to-Noise Ratio CNR = +35 dB at the passive Sensing Receiver (SR).
  - Passive two-channel SR (He & Tao 2025 Fig. 3):
      * Reference channel at BS AoD theta_d = -15° (direct LOS SNR_dir = +20 dB: capacity log2(1+100) = 6.66 b/s/Hz,
        strictly below 3 * 4.5 = 13.5 b/s/Hz 3-stream 64-QAM sum-rate => Shannon cut-set forbids full R3 decoding,
        AND we ALSO include an explicit R3 Single-Strongest-Stream SIC arm at the SR!).
      * Surveillance channel pointed at target AoD theta_t = +20° (weak moving target at delay l_t, Doppler nu_t != 0,
        target echo SNR_tar), contaminated by delayed clutter echoes from {theta_c}.
  - All arms evaluated on physical multi-tap doubly-dispersive AFDM / OFDM waveforms (N = 256 samples/CPI)
    using exact multi-tap least-squares ECA + continuous 2D Delay-Doppler GLRT at STRICT EQUAL Pfa = 0.01!
"""

import os
for _k in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]:
    os.environ[_k] = "1"

import time
import numpy as np


def ula_steer(Nt, deg):
    rad = np.deg2rad(deg)
    return np.exp(1j * np.pi * np.arange(Nt) * np.sin(rad)) / np.sqrt(Nt)


def mmse_precoder_in_subspace(H_cu, Basis, P_tot, sigma2_cu):
    """
    Given user channel matrix H_cu (C, Nt) and allowed subspace Basis (Nt, r) with orthonormal columns,
    compute regularized ZF / MMSE precoder W = Basis @ V_sub normalized to Tr(W W^H) = P_tot.
    """
    H_eff = H_cu @ Basis  # (C, r)
    C = H_cu.shape[0]
    # RZF regularization = C * sigma2_cu / P_tot
    reg = C * sigma2_cu / max(P_tot, 1e-9)
    V = H_eff.conj().T @ np.linalg.inv(H_eff @ H_eff.conj().T + reg * np.eye(C))
    W = Basis @ V
    W *= np.sqrt(P_tot / max(np.real(np.trace(W @ W.conj().T)), 1e-12))
    return W


def user_sinrs_db(H_cu, W, sigma2_cu):
    C = H_cu.shape[0]
    G = np.abs(H_cu @ W) ** 2  # (C, C)
    sinrs = np.zeros(C)
    for k in range(C):
        sig = G[k, k]
        inter = np.sum(G[k, :]) - sig + sigma2_cu
        sinrs[k] = 10.0 * np.log10(max(sig / inter, 1e-12))
    return sinrs


def sum_rate_bpshz(H_cu, W, sigma2_cu):
    s_db = user_sinrs_db(H_cu, W, sigma2_cu)
    return float(np.sum(np.log2(1.0 + 10.0 ** (s_db / 10.0))))


def design_hetao25_precoder(H_cu, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, alpha_sense=0.25):
    """
    He, Wang, Tao & Sun (arXiv:2506.07019) style joint comm + passive sensing beamformer:
    Allocates (1 - alpha_sense) to RZF comm beams + alpha_sense rank-1 sensing/alignment perturbation
    in span(a_t, a_d) locked onto Stream 0 (so target & reference share Stream 0 coherently!)
    while tuning alpha_sense (via R1!) to maximize target-reference non-centrality kappa subject to min_k SINR_k >= gamma_req!
    """
    Nt = H_cu.shape[1]
    W_rzf = mmse_precoder_in_subspace(H_cu, np.eye(Nt, dtype=np.complex128), 1.0, sigma2_cu)
    # Construct constructive dual-lobe vector pointing to a_t and a_d aligned in phase with W_rzf[:, 0]
    ph_t = np.exp(1j * np.angle(np.vdot(a_t, W_rzf[:, 0]) + 1e-12))
    ph_d = np.exp(1j * np.angle(np.vdot(a_d, W_rzf[:, 0]) + 1e-12))
    w_dual = a_t * ph_t + 0.7 * a_d * ph_d
    # Project w_dual onto nullspace of Users 1..C-1 so adding it to Stream 0 causes ZERO interference to Users 1..C-1!
    H_others = H_cu[1:, :]
    P_null_others = np.eye(Nt) - H_others.conj().T @ np.linalg.pinv(H_others @ H_others.conj().T) @ H_others
    w_dual_clean = P_null_others @ w_dual
    w_dual_clean = w_dual_clean / (np.linalg.norm(w_dual_clean) + 1e-12)

    best_W = W_rzf * np.sqrt(P_tot)
    best_kappa = -1.0
    for a_s in np.linspace(0.0, 0.65, 27):
        W_try = W_rzf * np.sqrt(1.0 - a_s)
        # Ensure constructive addition at User 0!
        ph0 = np.exp(1j * np.angle(np.vdot(H_cu[0].conj(), W_try[:, 0]) / (np.vdot(H_cu[0].conj(), w_dual_clean) + 1e-12)))
        W_try[:, 0] += np.sqrt(a_s) * w_dual_clean * ph0
        W_try *= np.sqrt(P_tot / np.real(np.trace(W_try @ W_try.conj().T)))
        s_lin = 10.0 ** (user_sinrs_db(H_cu, W_try, sigma2_cu) / 10.0)
        if np.min(s_lin) >= gamma_req_lin:
            # Passive GLRT non-centrality in clutter-free model (He & Tao Eq. 29): |(a_t^H W)(W^H a_d)|^2 / ||W^H a_d||^2
            gt = a_t.conj() @ W_try
            gd = a_d.conj() @ W_try
            kap = (np.abs(np.vdot(gd, gt)) ** 2) / (np.real(np.vdot(gd, gd)) + 1e-12)
            if kap > best_kappa:
                best_kappa = kap
                best_W = W_try
    return best_W


def design_salman25_clutternull_r1(H_cu, A_c, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, mu_c):
    """
    Salman, Bjornson & Demir (arXiv:2512.02153, Dec 2025) Clutter-Aware Precoder with penalty weight mu_c:
    Whitens transmit space by (I + mu_c A_c A_c^H)^(-1/2) to suppress total clutter illumination ||A_c^H W||_F^2,
    while attempting to meet user SINRs & illuminate target!
    """
    Nt = H_cu.shape[1]
    C = H_cu.shape[0]
    R_pen = np.eye(Nt) + mu_c * (A_c @ A_c.conj().T)
    # Regularized WMMSE-like precoder: W = (H^H H + mu_c A_c A_c^H + reg I)^-1 H^H + sensing boost in whitened space
    reg = C * sigma2_cu / P_tot
    M_inv = np.linalg.inv(H_cu.conj().T @ H_cu + mu_c * (A_c @ A_c.conj().T) + reg * np.eye(Nt))
    W_base = M_inv @ H_cu.conj().T
    W_base *= np.sqrt(P_tot / max(np.real(np.trace(W_base @ W_base.conj().T)), 1e-12))

    # Also allow sensing boost along M_inv @ (a_t + 0.7 a_d)
    w_s = M_inv @ (a_t + 0.7 * a_d)
    w_s /= (np.linalg.norm(w_s) + 1e-12)
    best_W = W_base
    best_score = -1e9
    for a_s in np.linspace(0.0, 0.5, 11):
        Wt = W_base * np.sqrt(1.0 - a_s)
        ph0 = np.exp(1j * np.angle((H_cu[0] @ Wt[:, 0]) / (H_cu[0] @ w_s + 1e-12)))
        Wt[:, 0] += np.sqrt(a_s * P_tot) * w_s * ph0
        Wt *= np.sqrt(P_tot / np.real(np.trace(Wt @ Wt.conj().T)))
        s_lin = 10.0 ** (user_sinrs_db(H_cu, Wt, sigma2_cu) / 10.0)
        # If infeasible for gamma_req_lin, pick the one maximizing min_SINR first, else passive SCNR!
        gt = a_t.conj() @ Wt
        gd = a_d.conj() @ Wt
        P_par = np.outer(gd.conj(), gd) / (np.real(np.vdot(gd, gd)) + 1e-12)
        P_perp = np.eye(C) - P_par
        clut_leak = np.real(np.trace((A_c.conj().T @ Wt) @ P_perp @ (Wt.conj().T @ A_c)))
        tar_coh = np.real(gt @ P_par @ gt.conj())
        scnr_proxy = tar_coh / (clut_leak * 3000.0 + 1.0)
        feas_bonus = 0.0 if np.min(s_lin) >= gamma_req_lin else -1e4 * (gamma_req_lin - np.min(s_lin))
        if scnr_proxy + feas_bonus > best_score:
            best_score = scnr_proxy + feas_bonus
            best_W = Wt
    return best_W


def design_quotient_clutter_precoder(H_cu, A_c, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin):
    """
    Proposed Reference-Quotient Clutter-Aligned Precoder (Canonical Parallel-Dark Decomposition):
      Decompose W = [w_par, W_perp] where:
        - W_perp in C^{Nt x (C-1)} is constrained to ker([a_d, A_c]^H) AND H_cu[0]^H W_perp = 0!
          Wait: check dimensions! Nt = 8; [a_d, A_c] has 1 + Qc columns (say 1 + 3 = 4 columns => ker has dim 4 >= 2 = C-1!).
          Because A_c^H W_perp = 0 AND a_d^H W_perp = 0:
            1) Reference link y_ref ONLY sees Stream 0 (w_par), with ZERO multi-stream interference from Streams 1..C-1!
            2) Clutter A_c ONLY reflects Stream 0 (w_par), with ZERO dark-stream leakage W_perp!
               Hence passive ECA using y_ref cancels 100% of ALL clutter paths (INCLUDING clutter right on top of User 0!!)!
            3) Stream 0 (w_par) is COMPLETELY UNCONSTRAINED on A_c, so User 0 (even when sitting INSIDE clutter theta_c1!)
               receives FULL array gain, while w_par also illuminates target a_t and reference a_d coherently,
               and User 1..C-1 cancel Stream 0's interference or w_par Zero-Forces Users 1..C-1!
    """
    Nt = H_cu.shape[1]
    C = H_cu.shape[0]
    # Orthonormal basis for dark subspace: orthogonal to a_d AND A_c!
    M_block = np.column_stack([a_d, A_c])  # (Nt, 1 + Qc)
    U_m, S_m, _ = np.linalg.svd(M_block, full_matrices=True)
    r_m = int(np.sum(S_m > 1e-6))
    B_dark = U_m[:, r_m:]  # (Nt, Nt - r_m) — exact nullspace of both reference a_d AND all clutter A_c!

    # Serve Users 1..C-1 inside B_dark (zero clutter leakage, zero reference contamination!),
    # while w_par (Stream 0) serves User 0 + Target a_t + Reference a_d, AND is orthogonal to Users 1..C-1!
    H_others = H_cu[1:, :]  # (C-1, Nt)
    # Nullspace of Users 1..C-1 for w_par so Users 1..C-1 suffer ZERO interference from Stream 0!
    U_o, S_o, _ = np.linalg.svd(H_others.conj().T, full_matrices=True)
    B_par_allowed = U_o[:, C - 1:]  # (Nt, Nt - (C - 1)) = (8, 6) — huge 6D space for Stream 0 + Target + Reference!

    # Inside B_dark, compute RZF precoder for Users 1..C-1, AND zero-force User 0 if dim(B_dark) > C-1!
    # Wait: if User 0 IS co-located with clutter A_c[:, 0], then H_cu[0] is ALREADY in span(A_c), so H_cu[0] @ B_dark == 0 AUTOMATICALLY!!
    # Even if User 0 has multi-path slightly off A_c, project B_dark or include H_cu[0] in M_block if dim allows:
    M_block_full = np.column_stack([a_d, A_c, H_cu[0].conj()])
    Uf, Sf, _ = np.linalg.svd(M_block_full, full_matrices=True)
    rf = int(np.sum(Sf > 1e-5))
    if Nt - rf >= C - 1:
        B_dark_use = Uf[:, rf:]
    else:
        B_dark_use = B_dark

    best_W = None
    best_kap = -1.0
    for p_frac_par in np.linspace(0.25, 0.75, 21):
        P_par = P_tot * p_frac_par
        P_dark = P_tot * (1.0 - p_frac_par)
        W_dark = mmse_precoder_in_subspace(H_others, B_dark_use, P_dark, sigma2_cu)  # (Nt, C-1)

        # Design w_par in B_par_allowed to satisfy User 0 SINR and maximize passive target-reference SNR!
        h0_proj = B_par_allowed.conj().T @ H_cu[0].conj()
        at_proj = B_par_allowed.conj().T @ a_t
        ad_proj = B_par_allowed.conj().T @ a_d
        h0_u = h0_proj / (np.linalg.norm(h0_proj) + 1e-12)

        for beta_t in np.linspace(0.0, 1.5, 16):
            for beta_d in [0.4, 0.8, 1.2]:
                pht = np.exp(1j * np.angle(np.vdot(at_proj, h0_u) + 1e-12))
                phd = np.exp(1j * np.angle(np.vdot(ad_proj, h0_u) + 1e-12))
                v = h0_u + beta_t * (at_proj / (np.linalg.norm(at_proj) + 1e-12)) * pht + beta_d * (ad_proj / (np.linalg.norm(ad_proj) + 1e-12)) * phd
                w_par = (B_par_allowed @ (v / np.linalg.norm(v))) * np.sqrt(P_par)
                W_try = np.column_stack([w_par, W_dark])
                s_lin = 10.0 ** (user_sinrs_db(H_cu, W_try, sigma2_cu) / 10.0)
                if np.min(s_lin) >= gamma_req_lin:
                    # Exact finite-SNR reference-noise-aware target SNR!
                    gt0 = np.abs(np.vdot(a_t, w_par)) ** 2
                    gd0 = np.abs(np.vdot(a_d, w_par)) ** 2
                    # Clutter amplification of reference noise = ||A_c^H w_par||^2 / ||a_d^H w_par||^2
                    gc0 = np.sum(np.abs(A_c.conj().T @ w_par) ** 2)
                    kap_eff = gt0 / (1.0 + gc0 / max(gd0 * 100.0, 1e-6))
                    if kap_eff > best_kap:
                        best_kap = kap_eff
                        best_W = W_try
    if best_W is None:
        # Fallback max min-SINR
        W_dark = mmse_precoder_in_subspace(H_others, B_dark_use, P_tot * 0.6, sigma2_cu)
        h0_p = B_par_allowed @ (B_par_allowed.conj().T @ H_cu[0].conj())
        w_par = h0_p / np.linalg.norm(h0_p) * np.sqrt(P_tot * 0.4)
        best_W = np.column_stack([w_par, W_dark])
    return best_W


def simulate_passive_detection():
    rng = np.random.default_rng(20261215)
    Nt = 8
    C = 3
    N = 256        # Samples per CPI block (AFDM/OFDM unitary frame with CP L_cp = 12)
    L_eca = 8      # Clutter delay spread in [0, 6], ECA cancels taps 0..L_eca-1

    P_tot = 1.0
    sigma2_cu = 10.0 ** (-22.0 / 10.0)   # Comm link SNR = 22 dB (supports 64-QAM SINR >= 14 dB!)
    gamma_req_db = 14.0                  # Required per-user SINR = 14.0 dB (Rate >= 4.70 b/s/Hz/user -> 14.1 b/s/Hz sum-rate!)
    gamma_req_lin = 10.0 ** (gamma_req_db / 10.0)

    # Direct reference link SNR when full isotropic power hits a_d:
    # Set direct link path gain so |alpha_d|^2 / sigma_ref^2 = +22 dB (realistic LOS passive radar; capacity ~7.3 b/s/Hz < 14.1 b/s/Hz!)
    snr_dir_iso = 10.0 ** (22.0 / 10.0) * Nt
    # Clutter-to-noise ratio per clutter patch when isotropic power hits theta_c: +34 dB!
    cnr_patch_iso = 10.0 ** (34.0 / 10.0) * Nt

    # Pre-draw 40 random urban vehicular geometries + 5 trials each = 200 paired trials!
    n_geo = 40
    n_rep = 5

    for snr_tar_cpi_db in [13.0, 16.0, 19.0]:
        # Integrated CPI SNR = N * E[|alpha_tar * a_t^H w|^2] / sigma_surv^2 when isotropic w has norm 1
        snr_tar_per_samp = (10.0 ** (snr_tar_cpi_db / 10.0)) / N

        arms = ["HeTao25", "Salman25_BestR1", "Rank1_TDMA", "HeTao25+R3_SIC1", "QuotientAligned", "ActiveOracle"]
        h1_sc = {a: [] for a in arms}
        h0_sc = {a: [] for a in arms}
        min_sinr_log = {a: [] for a in arms}
        sum_rate_log = {a: [] for a in arms}

        # Precompute Salman R1 mu candidates
        mu_grid = [0.01, 0.1, 1.0, 10.0, 100.0, 1000.0]

        for g_idx in range(n_geo):
            # Clutter 1 & 2 flank User 0 (+/- 1.5 deg, street-canyon walls around User 0!),
            # Clutter 3 is a roadside building at [-58, -50] or [+52, +60] deg!
            th_u0 = rng.uniform(-40.0, -28.0)
            th_u1 = rng.uniform(-4.0, 10.0)
            th_u2 = rng.uniform(28.0, 42.0)
            th_d = rng.uniform(-18.0, -10.0)
            th_t = rng.uniform(15.0, 22.0)
            th_c = [th_u0 - 1.5, th_u0 + 1.5, rng.uniform(50.0, 60.0)]

            # Doubly-dispersive / multipath user channels (Rician K=10 dB LOS + 2 scatterers)
            H_cu = np.zeros((C, Nt), dtype=np.complex128)
            for k, thu in enumerate([th_u0, th_u1, th_u2]):
                # Convention: row H_cu[k] = h_k^H so received signal is H_cu @ W (matching a_t.conj() @ W and a_d.conj() @ W!)
                h_los = ula_steer(Nt, thu).conj() * np.sqrt(Nt)
                h_nlos = sum(
                    0.20 * (rng.normal() - 1j * rng.normal()) * ula_steer(Nt, thu + rng.uniform(-5.0, 5.0)).conj() * np.sqrt(Nt)
                    for _ in range(2)
                )
                H_cu[k] = h_los + h_nlos

            a_t = ula_steer(Nt, th_t) * np.sqrt(Nt)
            a_d = ula_steer(Nt, th_d) * np.sqrt(Nt)
            A_c = np.column_stack([ula_steer(Nt, tc) * np.sqrt(Nt) for tc in th_c])  # (Nt, 3)

            W_ht = design_hetao25_precoder(H_cu, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin)
            W_quot = design_quotient_clutter_precoder(H_cu, A_c, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin)

            # Salman R1: pick mu in mu_grid that maximizes analytical passive SCNR among feasible (or least-infeasible) precoders!
            W_sal_list = [design_salman25_clutternull_r1(H_cu, A_c, a_t, a_d, P_tot, sigma2_cu, gamma_req_lin, mu) for mu in mu_grid]
            # Pick best Salman mu by exact passive SCNR proxy!
            best_sal_W = W_sal_list[0]
            best_sal_val = -1e18
            for Ws in W_sal_list:
                sl = 10.0 ** (user_sinrs_db(H_cu, Ws, sigma2_cu) / 10.0)
                gt = a_t.conj() @ Ws
                gd = a_d.conj() @ Ws
                Pp = np.outer(gd.conj(), gd) / (np.real(np.vdot(gd, gd)) + 1e-12)
                cl = np.real(np.trace((A_c.conj().T @ Ws) @ (np.eye(C) - Pp) @ (Ws.conj().T @ A_c))) * (cnr_patch_iso / Nt)
                tc = np.real(gt @ Pp @ gt.conj()) * snr_tar_per_samp * N
                pen = 0.0 if np.min(sl) >= gamma_req_lin * 0.95 else -1e5 * (gamma_req_lin - np.min(sl))
                if tc / (cl + 1.0) + pen > best_sal_val:
                    best_sal_val = tc / (cl + 1.0) + pen
                    best_sal_W = Ws

            # Rank-1 TDMA Steelman: serves 1 user per 1/3 slot with full power P_tot!
            # Check instantaneous SINR achieved in 1/3 slot -> effective average per-user rate = (1/3) log2(1 + SINR_tdma)!
            w_tdma = a_t * 0.4 + H_cu[0].conj() / np.linalg.norm(H_cu[0]) * 0.8 + a_d * 0.3
            w_tdma = w_tdma / np.linalg.norm(w_tdma) * np.sqrt(P_tot)
            W_tdma = np.zeros((Nt, C), dtype=np.complex128)
            W_tdma[:, 0] = w_tdma  # Rank 1!
            # Equivalent per-user SINR that would give TDMA's average rate (1/3)*log2(1 + SINR_0):
            r_tdma_user = (1.0 / C) * np.log2(1.0 + (np.abs(H_cu[0] @ w_tdma) ** 2) / sigma2_cu)
            eq_sinr_tdma_db = 10.0 * np.log10(max(2.0 ** r_tdma_user - 1.0, 1e-9))

            min_sinr_log["HeTao25"].append(float(np.min(user_sinrs_db(H_cu, W_ht, sigma2_cu))))
            min_sinr_log["Salman25_BestR1"].append(float(np.min(user_sinrs_db(H_cu, best_sal_W, sigma2_cu))))
            min_sinr_log["QuotientAligned"].append(float(np.min(user_sinrs_db(H_cu, W_quot, sigma2_cu))))
            min_sinr_log["Rank1_TDMA"].append(float(eq_sinr_tdma_db))
            min_sinr_log["HeTao25+R3_SIC1"].append(float(np.min(user_sinrs_db(H_cu, W_ht, sigma2_cu))))
            min_sinr_log["ActiveOracle"].append(float(np.min(user_sinrs_db(H_cu, W_ht, sigma2_cu))))

            sum_rate_log["HeTao25"].append(sum_rate_bpshz(H_cu, W_ht, sigma2_cu))
            sum_rate_log["Salman25_BestR1"].append(sum_rate_bpshz(H_cu, best_sal_W, sigma2_cu))
            sum_rate_log["QuotientAligned"].append(sum_rate_bpshz(H_cu, W_quot, sigma2_cu))
            sum_rate_log["Rank1_TDMA"].append(float(C * r_tdma_user))

            # Draw clutter delays in {1..5}, target delay l_tar = 3, target Doppler nu_tar = 5.35 (off-grid!)
            clut_delays = rng.integers(1, 6, size=3)
            clut_gains = np.sqrt(cnr_patch_iso / (2.0 * Nt)) * (rng.normal(size=3) + 1j * rng.normal(size=3))
            alpha_d = np.sqrt(snr_dir_iso / (2.0 * Nt)) * np.exp(1j * rng.uniform(0, 2 * np.pi))

            for _ in range(n_rep):
                # Random 64-QAM symbols S: (C, N) unit average power!
                pts = np.array([-7, -5, -3, -1, 1, 3, 5, 7]) / np.sqrt(42.0)
                S = rng.choice(pts, size=(C, N)) + 1j * rng.choice(pts, size=(C, N))
                l_tar = int(rng.integers(2, 6))
                nu_tar = float(rng.uniform(3.0, 9.0)) * rng.choice([-1.0, 1.0])
                alpha_tar = np.sqrt(snr_tar_per_samp / 2.0) * (rng.normal() + 1j * rng.normal())
                dop_tar = np.exp(1j * 2 * np.pi * nu_tar * np.arange(N) / N)

                n_ref = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)
                n_surv = (rng.normal(size=N) + 1j * rng.normal(size=N)) / np.sqrt(2.0)

                def eval_arm(W_arm, mode="passive_eca"):
                    X = W_arm @ S  # (Nt, N)
                    y_ref = alpha_d * (a_d.conj() @ X) + n_ref
                    # Clutter echo in surveillance channel
                    y_clut = np.zeros(N, dtype=np.complex128)
                    for q_i in range(3):
                        s_q = A_c[:, q_i].conj() @ X
                        y_clut += clut_gains[q_i] * np.roll(s_q, int(clut_delays[q_i]))
                    # Target echo
                    s_t = a_t.conj() @ X
                    y_tar = alpha_tar * dop_tar * np.roll(s_t, l_tar)

                    for hyp, y_s in [(0, y_clut + n_surv), (1, y_clut + y_tar + n_surv)]:
                        if mode == "active_oracle":
                            # Active BS / Genie Fronthaul knows exact X (Nt, N)!
                            # Build exact Nt * L_eca clutter basis and project out!
                            B_act = np.vstack([np.roll(X, d_l, axis=1) for d_l in range(L_eca)]).T  # (N, Nt*L_eca)
                            Qa, _ = np.linalg.qr(B_act, mode="reduced")
                            y_res = y_s - Qa @ (Qa.conj().T @ y_s)
                            ref_tar = np.roll(s_t, l_tar)
                        else:
                            ref_use = y_ref.copy()
                            if mode == "r3_sic1":
                                # Check if strongest stream k* on y_ref has SINR >= 14.0 dB (64-QAM rate 3/4 Shannon/LDPC threshold)!
                                gd_vec = alpha_d * (a_d.conj() @ W_arm)
                                k_max = int(np.argmax(np.abs(gd_vec) ** 2))
                                p_sig = np.abs(gd_vec[k_max]) ** 2
                                p_int = np.sum(np.abs(gd_vec) ** 2) - p_sig + 1.0
                                if p_sig / p_int >= 10.0 ** (14.0 / 10.0):
                                    # Genie-assisted check: even if LDPC decoded stream k_max with ZERO bit errors!
                                    # Can it subtract stream k_max from y_s? NO, clutter angle != reference angle,
                                    # wait: it gives a SECOND clean reference stream S[k_max] alongside y_ref!
                                    B2 = np.column_stack(
                                        [np.roll(y_ref, d_l) for d_l in range(L_eca)] +
                                        [np.roll(S[k_max], d_l) for d_l in range(L_eca)]
                                    )
                                    Qb, _ = np.linalg.qr(B2, mode="reduced")
                                    y_res = y_s - Qb @ (Qb.conj().T @ y_s)
                                    ref_tar = np.roll(y_ref, l_tar)
                                else:
                                    B1 = np.column_stack([np.roll(y_ref, d_l) for d_l in range(L_eca)])
                                    Qb, _ = np.linalg.qr(B1, mode="reduced")
                                    y_res = y_s - Qb @ (Qb.conj().T @ y_s)
                                    ref_tar = np.roll(y_ref, l_tar)
                            else:
                                # Standard exact least-squares multi-tap ECA using y_ref!
                                B1 = np.column_stack([np.roll(y_ref, d_l) for d_l in range(L_eca)])
                                Qb, _ = np.linalg.qr(B1, mode="reduced")
                                y_res = y_s - Qb @ (Qb.conj().T @ y_s)
                                ref_tar = np.roll(y_ref, l_tar)

                        # Blind 2D Delay-Doppler GLRT peak over non-zero Doppler bins |k_nu| >= 2 and delays 1..L_eca-1!
                        # Noise variance estimated from residual RD map median/trimmed-mean (CA-CFAR / blind GLRT!)
                        rd_peaks = []
                        # Evaluate FFT over N for each delay d_l in 1..L_eca-1
                        for d_l in range(1, L_eca):
                            r_d = np.roll(ref_use if mode != "active_oracle" else s_t, d_l)
                            z_prod = y_res * np.conj(r_d)
                            spec = np.abs(np.fft.fft(z_prod)) ** 2 / (np.real(np.vdot(r_d, r_d)) + 1e-12)
                            # Exclude zero-Doppler bin [-1, 0, +1]
                            rd_peaks.append(spec[2:N - 1])
                        rd_map = np.vstack(rd_peaks)
                        bg_var = float(np.median(rd_map) / np.log(2.0)) + 1e-12
                        glrt_stat = float(np.max(rd_map) / bg_var)
                        if hyp == 1:
                            yield_h1 = glrt_stat
                        else:
                            yield_h0 = glrt_stat
                    return yield_h1, yield_h0

                for aname, Warm, md in [
                    ("HeTao25", W_ht, "passive_eca"),
                    ("Salman25_BestR1", best_sal_W, "passive_eca"),
                    ("Rank1_TDMA", W_tdma, "passive_eca"),
                    ("HeTao25+R3_SIC1", W_ht, "r3_sic1"),
                    ("QuotientAligned", W_quot, "passive_eca"),
                    ("ActiveOracle", W_ht, "active_oracle"),
                ]:
                    s1, s0 = eval_arm(Warm, md)
                    h1_sc[aname].append(s1)
                    h0_sc[aname].append(s0)

        print(f"\n=== Probe d2 | Target CPI Iso SNR = {snr_tar_cpi_db:+.1f} dB (Req User SINR >= {gamma_req_db:.1f} dB, Pfa = 0.01) ===", flush=True)
        for a in arms:
            thr = float(np.quantile(h0_sc[a], 0.99))
            pd = 100.0 * float(np.mean(np.array(h1_sc[a]) > thr))
            msinr = float(np.mean(min_sinr_log[a]))
            srate = float(np.mean(sum_rate_log[a])) if len(sum_rate_log.get(a, [])) > 0 else float(np.mean(sum_rate_log["HeTao25"]))
            print(f"  {a:18s}: Pd@Pfa=0.01 = {pd:5.1f}% | Mean Min-UE-SINR = {msinr:6.2f} dB | Sum-Rate = {srate:5.2f} b/s/Hz", flush=True)


if __name__ == "__main__":
    t0 = time.time()
    simulate_passive_detection()
    print(f"\nElapsed: {time.time() - t0:.2f} s", flush=True)
