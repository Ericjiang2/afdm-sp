#!/usr/bin/env python3
"""Step 7 L2 Pre-Registered Harness for Card I-20261206-k02:
Over-the-Air Spatial Null-Zoom Calibration & Power-Weighted Birthday Collision Precoding
for Dual-End Low-Bit (1-Bit DAC + 1/2-Bit ADC) Monostatic Wideband Doubly-Dispersive ISAC.

Contract: ideas/l2/PREDICTIONS_k02.md
All 5 Step-7 Audit items from reviews/r25-sol-step7-k02.md resolved & verified.
"""
import argparse, hashlib, json, math, multiprocessing as mp, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.special import log_ndtr

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, "..", "r25", "probes")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from p1_td_1bit_adc_clutter_isac import encode_ldpc_sys, decode_ldpc_ms, mod_16qam, demod_16qam_llr, ula_steer

CANDS4 = np.array([1.0 + 1.0j, 1.0 - 1.0j, -1.0 + 1.0j, -1.0 - 1.0j], dtype=np.complex128)
M1_16, M2_16 = np.triu_indices(16, k=1)

# Unit-energy Gray 64-QAM for energy- & payload-equalized TDM Silent-Window system baseline:
PAM8 = np.array([-7.0, -5.0, -1.0, -3.0, 7.0, 5.0, 1.0, 3.0], dtype=np.float64) / math.sqrt(42.0)
QAM64 = np.array([PAM8[i] + 1j * PAM8[q] for i in range(8) for q in range(8)], dtype=np.complex128)
QAM64_BITS = np.array([[(idx >> (5 - b)) & 1 for b in range(6)] for idx in range(64)], dtype=np.uint8)


def mod_64qam(bits):
    b6 = bits.reshape(-1, 6)
    idx = np.zeros(len(b6), dtype=np.int64)
    for b in range(6):
        idx = (idx << 1) | b6[:, b]
    return QAM64[idx]


def demod_64qam_llr(y, sigma2):
    s2 = np.atleast_1d(np.maximum(sigma2, 1e-9))
    if s2.ndim == 1:
        s2 = s2[:, None]
    dist2 = np.abs(y[:, None] - QAM64[None, :]) ** 2 / s2
    llr = np.zeros((len(y), 6), dtype=np.float64)
    for b in range(6):
        m0 = np.min(dist2[:, QAM64_BITS[:, b] == 0], axis=1)
        m1 = np.min(dist2[:, QAM64_BITS[:, b] == 1], axis=1)
        llr[:, b] = m1 - m0
    return llr.reshape(-1)


def _build_table8(Nt=16):
    idx = np.arange(65536, dtype=np.int64)
    c4 = CANDS4 / math.sqrt(2.0 * Nt)
    return np.column_stack([c4[(idx >> (2 * b)) & 3] for b in range(8)])


TABLE_8 = _build_table8(16)


def make_rng(split_id, regime_id, role_id, scene_id, substream_id=0):
    """Collision-free cryptographic-grade SeedSequence hierarchy."""
    ss = np.random.SeedSequence([int(split_id), int(regime_id), int(role_id), int(scene_id), int(substream_id)])
    return np.random.default_rng(ss)


def rc_pulse(tau, beta=0.35):
    t = float(tau)
    if abs(t) < 1e-12:
        return 1.0
    if abs(abs(2.0 * beta * t) - 1.0) < 1e-7:
        return (math.pi / 4.0) * (math.sin(math.pi / (2.0 * beta)) / (math.pi / (2.0 * beta)))
    return (math.sin(math.pi * t) / (math.pi * t)) * (math.cos(math.pi * beta * t) / (1.0 - (2.0 * beta * t) ** 2))


def solve_wang26_qos_ilp_step(w_lin, A_ineq_real, lb_ineq, amp, allow_slack=False, time_limit=0.010, mip_rel_gap=0.02):
    """Unified Wang et al. (IEEE TVT May 2026, Sec. IV-B Eq. 31) Branch-and-Bound ILP subproblem solver:
      max_{x in {+-amp +- j*amp}} Re(w_lin^H x)   s.t.   A_ineq_real @ [Re(x); Im(x)] >= lb_ineq.
    Used identically by BOTH the Fig. 3 4-user 8-PSK normal-point verification AND precoder_pub_wang26_mm_ilp_cpi!
    Explicitly re-verifies post-rounding constraint residual on x_sol and returns None for mip_gap on no-solution fallback.
    Returns (x_sol, mip_gap_or_none, hard_verified_after_rounding, fallback_no_sol)."""
    n_c = len(w_lin)
    n_bin = 2 * n_c
    n_con = A_ineq_real.shape[0]
    A_bin = 2.0 * amp * A_ineq_real
    rhs_lb = lb_ineq + amp * np.sum(A_ineq_real, axis=1)
    c_bin = -2.0 * amp * np.concatenate([np.real(w_lin), np.imag(w_lin)])
    A_sp = sparse.csc_matrix(A_bin)

    res = milp(
        c=c_bin, integrality=np.ones(n_bin), bounds=Bounds(0.0, 1.0),
        constraints=LinearConstraint(A_sp, rhs_lb, np.full(n_con, np.inf)),
        options={"time_limit": time_limit, "mip_rel_gap": mip_rel_gap},
    )
    if res.x is not None:
        bs = np.round(res.x)
        x_sol = amp * ((2.0 * bs[:n_c] - 1.0) + 1j * (2.0 * bs[n_c:] - 1.0))
        x_ri = np.concatenate([np.real(x_sol), np.imag(x_sol)])
        hard_ok = bool(float(np.max(lb_ineq - (A_ineq_real @ x_ri))) <= 1e-6)
        gap = float(getattr(res, "mip_gap", 0.0) or 0.0)
        return x_sol, gap, hard_ok, False

    if not allow_slack:
        return None, None, False, True

    # Phase-II minimal-violation slack MILP when strict QoS box has no interior 1-bit vertex on a deep fade:
    I_s = sparse.eye(n_con, format="csc")
    A_el = sparse.hstack([A_sp, I_s], format="csc")
    pen = 20.0 * max(float(np.linalg.norm(c_bin, ord=np.inf)), 1.0)
    res2 = milp(
        c=np.concatenate([c_bin, np.full(n_con, pen)]),
        integrality=np.concatenate([np.ones(n_bin), np.zeros(n_con)]),
        bounds=Bounds(np.zeros(n_bin + n_con), np.concatenate([np.ones(n_bin), np.full(n_con, 100.0)])),
        constraints=LinearConstraint(A_el, rhs_lb, np.full(n_con, np.inf)),
        options={"time_limit": time_limit, "mip_rel_gap": mip_rel_gap},
    )
    if res2.x is not None:
        bs = np.round(res2.x[:n_bin])
        x_sol = amp * ((2.0 * bs[:n_c] - 1.0) + 1j * (2.0 * bs[n_c:] - 1.0))
        x_ri = np.concatenate([np.real(x_sol), np.imag(x_sol)])
        hard_ok = bool(float(np.max(lb_ineq - (A_ineq_real @ x_ri))) <= 1e-6)
        gap = float(getattr(res2, "mip_gap", 0.0) or 0.0)
        return x_sol, gap, hard_ok, False
    return None, None, False, True


def _build_orthogonal_srs_pilots(N_sub=64, K=2, L_u=3):
    """Exact CAZAC-spectrum DFT unit-energy uplink SRS pilots: <p0, p1> == 0 and Psi^H Psi == N_sub * I_{K*L_u} to 1e-13."""
    rng_p = np.random.default_rng(999)
    Xf = np.exp(1j * 2.0 * math.pi * rng_p.random(N_sub))
    p0 = np.fft.ifft(Xf, norm="ortho")
    assert K == 2 and (N_sub // 2) > L_u
    pilots = [p0, np.roll(p0, N_sub // 2)]
    Psi = np.column_stack([np.roll(pilots[k], l) for k in range(K) for l in range(L_u)])
    return pilots, Psi


def verify_normal_points_and_invariants():
    """Pre-flight verification of published anchor normal points, production cross-block & t<0 causal ISI, & verdict edge cases."""
    rng = np.random.default_rng(np.random.SeedSequence([20261206, 0]))
    # 1. Wang et al. (IEEE TVT May 2026) Sec. IV-B Algorithm 1 & Fig. 3 normal point
    #    calling the EXACT SAME solve_wang26_qos_ilp_step() used in precoder_pub_wang26_mm_ilp_cpi():
    MT_w, MR_w, U_w = 128, 128, 4
    amp_w = 1.0 / math.sqrt(2.0 * MT_w)
    gT0 = ula_steer(MT_w, [math.sin(math.radians(10.0))])[:, 0]
    gR0 = ula_steer(MR_w, [math.sin(math.radians(10.0))])[:, 0]
    G0 = np.outer(gR0, gT0)
    Gc_list = [np.outer(ula_steer(MR_w, [math.sin(math.radians(a))])[:, 0], ula_steer(MT_w, [math.sin(math.radians(a))])[:, 0]) for a in (-50.0, 30.0)]
    snr_r = 10.0 ** (15.0 / 10.0)
    cnr_q = 10.0 ** (30.0 / 10.0)
    cnr_rq = (2.0 / math.pi) * cnr_q
    mu_w = 2.0 * snr_r / math.pi
    H_comm_w = (rng.standard_normal((U_w, MT_w)) + 1j * rng.standard_normal((U_w, MT_w))) / math.sqrt(2.0)
    s_comm_w = np.exp(1j * 2.0 * math.pi * rng.integers(0, 8, size=U_w) / 8.0)
    sigma_c2 = 10.0 ** (-5.0 / 10.0)
    lam_u = math.sqrt(sigma_c2 * (10.0 ** (8.0 / 10.0)))
    k1 = 1.0 - 1j / math.tan(math.pi / 8.0)
    k2 = 1.0 + 1j / math.tan(math.pi / 8.0)
    rows_A = []
    for u in range(U_w):
        hb_conj = np.conj(H_comm_w[u] * np.exp(1j * np.angle(s_comm_w[u])))
        for kap in (k1, k2):
            ar = kap * hb_conj
            rows_A.append(np.concatenate([np.real(ar), -np.imag(ar)]))
    A_real = np.array(rows_A)
    lb_vec = np.full(2 * U_w, lam_u)

    w_zf = H_comm_w.conj().T @ np.linalg.solve(H_comm_w @ H_comm_w.conj().T, s_comm_w)
    b_cur = np.concatenate([(np.real(w_zf) >= 0).astype(float), (np.imag(w_zf) >= 0).astype(float)])
    x_1b = amp_w * ((2.0 * b_cur[:MT_w] - 1.0) + 1j * (2.0 * b_cur[MT_w:] - 1.0))

    def _qscnr_val(x_v):
        M_1b_v = sum(cnr_rq * np.outer(Gc @ x_v, np.conj(Gc @ x_v)) for Gc in Gc_list) + np.eye(MR_w)
        s0_v = G0 @ x_v
        return mu_w * float(np.real(np.vdot(s0_v, np.linalg.solve(M_1b_v, s0_v))))

    for mm_i in range(5):
        M_t = sum(cnr_rq * np.outer(Gc @ x_1b, np.conj(Gc @ x_1b)) for Gc in Gc_list) + np.eye(MR_w)
        v_t = np.linalg.solve(M_t, G0 @ x_1b)
        gv_list = [np.conj(Gc.T) @ v_t for Gc in Gc_list]
        M_til = sum(cnr_rq * np.outer(gv, np.conj(gv)) for gv in gv_list)
        ell_max = float(np.linalg.norm(M_til, ord=2))
        w_t = 2.0 * mu_w * (np.conj(G0.T) @ v_t - (M_til @ x_1b - ell_max * x_1b))
        x_cand, gap_i, hard_ok_i, fb_i = solve_wang26_qos_ilp_step(
            w_t, A_real, lb_vec, amp_w, allow_slack=False, time_limit=0.35, mip_rel_gap=0.02
        )
        assert (x_cand is not None) and hard_ok_i and (not fb_i) and (gap_i is not None and gap_i <= 0.05), (
            f"Wang26 BnB ILP step {mm_i} failed: gap={gap_i}, hard_ok={hard_ok_i}, fb={fb_i}"
        )
        if mm_i == 0 or _qscnr_val(x_cand) >= _qscnr_val(x_1b) - 1e-12:
            x_1b = x_cand

    x_ri_fin = np.concatenate([np.real(x_1b), np.imag(x_1b)])
    min_ci_margin = float(np.min(A_real @ x_ri_fin))
    assert min_ci_margin >= lam_u - 1e-6, f"Wang26 8-PSK CI-margin violated: {min_ci_margin:.4f} < {lam_u:.4f}"
    s0 = G0 @ x_1b
    M_inf = sum(cnr_q * np.outer(Gc @ x_1b, np.conj(Gc @ x_1b)) for Gc in Gc_list) + np.eye(MR_w)
    M_1b = sum(cnr_rq * np.outer(Gc @ x_1b, np.conj(Gc @ x_1b)) for Gc in Gc_list) + np.eye(MR_w)
    f_inf = np.linalg.solve(M_inf, s0)
    f_1b = np.linalg.solve(M_1b, s0)
    scnr_inf_db = 10.0 * math.log10(snr_r * float(np.real(np.vdot(s0, f_inf))))
    qscnr_th_db = 10.0 * math.log10(mu_w * float(np.real(np.vdot(s0, f_1b))))
    mc_sig, mc_tot = 0.0, 0.0
    for _ in range(400):
        c_vec = sum(math.sqrt(cnr_q) * ((rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0)) * (Gc @ x_1b) for Gc in Gc_list)
        t_vec = math.sqrt(snr_r) * ((rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0)) * s0
        w_vec = (rng.standard_normal(MR_w) + 1j * rng.standard_normal(MR_w)) / math.sqrt(2.0)
        y_tot = t_vec + c_vec + w_vec
        yq_tot = (np.where(np.real(y_tot) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(y_tot) >= 0, 1.0, -1.0)) / math.sqrt(2.0)
        y_noi = c_vec + w_vec
        yq_noi = (np.where(np.real(y_noi) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(y_noi) >= 0, 1.0, -1.0)) / math.sqrt(2.0)
        mc_tot += abs(np.vdot(f_1b, yq_tot)) ** 2
        mc_sig += abs(np.vdot(f_1b, yq_noi)) ** 2
    qscnr_mc_db = 10.0 * math.log10(max((mc_tot - mc_sig) / max(mc_sig, 1e-12), 1e-9))
    loss_wang_db = scnr_inf_db - qscnr_th_db
    assert 10.0 <= qscnr_th_db <= 13.8 and 1.5 <= loss_wang_db <= 2.4 and abs(qscnr_mc_db - qscnr_th_db) <= 1.0, (
        f"Wang26 Fig3 BnB-ILP check failed: qscnr={qscnr_th_db:.2f}dB, loss={loss_wang_db:.2f}dB, mc={qscnr_mc_db:.2f}dB"
    )

    # 2. Cross-block continuous linear convolution AND Block-0 t<0 causal boundary tests calling ACTUAL production functions:
    T_tot_chk = 4 * 68
    X_rad_a = np.zeros((16, T_tot_chk), dtype=np.complex128)
    X_rad_b = np.zeros((16, T_tot_chk), dtype=np.complex128)
    X_rad_a[:, 66:68] = 1.0
    Hc_7 = np.zeros((7, 8, 16), dtype=np.complex128)
    Hc_7[6, :, :8] = np.eye(8)
    z_wr_chk = np.zeros((8, T_tot_chk), dtype=np.complex128)
    Y_rad_a, _ = simulate_radar_cpi(Hc_7, X_rad_a, np.ones(8), np.ones(16), 0.0, np.ones(T_tot_chk), 3, z_wr_chk)
    Y_rad_b, _ = simulate_radar_cpi(Hc_7, X_rad_b, np.ones(8), np.ones(16), 0.0, np.ones(T_tot_chk), 3, z_wr_chk)
    assert np.linalg.norm(Y_rad_a[:, 72:74] - Y_rad_b[:, 72:74]) > 3.0, "simulate_radar_cpi cross-block ISI check failed!"

    U_id = np.eye(64, dtype=np.complex128)
    ib_chk = rng.integers(0, 2, size=(2, 2, 256), dtype=np.uint8)
    X_com_clean = np.zeros((16, T_tot_chk), dtype=np.complex128)
    for k_c in range(2):
        for cw_c in range(2):
            s128 = mod_16qam(encode_ldpc_sys(ib_chk[k_c, cw_c]))
            X_com_clean[k_c, (2 * cw_c) * 68 + 4:(2 * cw_c + 1) * 68] = s128[:64]
            X_com_clean[k_c, (2 * cw_c + 1) * 68 + 4:(2 * cw_c + 2) * 68] = s128[64:]
    X_com_jam = X_com_clean.copy()
    X_com_jam[2:, 12:68] = 50.0
    Hu_7 = np.zeros((4, 2, 7, 64, 16), dtype=np.complex128)
    Hu_7[:, 0, 0, :, 0] = 1.0
    Hu_7[:, 1, 0, :, 1] = 1.0
    Hu_7[1, :, 6, :2, 2:] = 50.0  # Delay l=6 (> L_cp=4) couples Block 0 tail t=66,67 into Block 1 data n=0,1!
    W_zero_272 = np.zeros((2, T_tot_chk), dtype=np.complex128)
    fer_clean_7 = eval_comm_cpi(Hu_7, X_com_clean, U_id, ib_chk, W_zero_272, 1e-4)
    fer_jam_7 = eval_comm_cpi(Hu_7, X_com_jam, U_id, ib_chk, W_zero_272, 1e-4)
    assert fer_clean_7 == 0.0 and fer_jam_7 > 0.0, f"eval_comm_cpi cross-block ISI check failed: {fer_clean_7} vs {fer_jam_7}"

    # Verify Block 0 (m_b=0, t_abs=4,5 with l=6 => t_abs - l < 0) NEVER wraps around to CPI tail X_cpi[:, -2:]:
    Hu_7_b0 = np.zeros((4, 2, 7, 64, 16), dtype=np.complex128)
    Hu_7_b0[:, 0, 0, :, 0] = 1.0
    Hu_7_b0[:, 1, 0, :, 1] = 1.0
    Hu_7_b0[0, :, 6, :2, 2:] = 500.0  # Active l=6 tap in Block 0!
    X_tail_spike = X_com_clean.copy()
    X_tail_spike[2:, -6:] = 1e5  # Huge spike at end of Block 3 (would corrupt Block 0 if negative index wrapped!)
    assert eval_comm_cpi(Hu_7_b0, X_tail_spike, U_id, ib_chk, W_zero_272, 1e-4) == 0.0, "Block-0 negative-index wrap-around detected!"

    # 3. Exact full-matrix nullspace (including small 4th singular value 0.01 * s0!) & exact SRS pilot orthogonality:
    U_ill, _, Vt_ill = np.linalg.svd(rng.standard_normal((4, 16)) + 1j * rng.standard_normal((4, 16)), full_matrices=True)
    W_ill = U_ill @ (np.array([100.0, 10.0, 1.0, 0.01])[:, None] * Vt_ill[:4, :])
    _, _, Vt_chk = np.linalg.svd(W_ill, full_matrices=True)
    V_null_chk = Vt_chk[W_ill.shape[0]:, :].conj()
    Z_chk = rng.standard_normal((8, 12)) + 1j * rng.standard_normal((8, 12))
    assert np.linalg.norm((Z_chk @ V_null_chk) @ W_ill.T) < 1e-11, "Full-matrix nullspace conj invariant failed!"

    pilots_srs, Psi_srs = _build_orthogonal_srs_pilots(64, 2, 3)
    assert abs(np.vdot(pilots_srs[0], pilots_srs[1])) < 1e-11, "SRS pilots not orthogonal!"
    assert np.linalg.norm(Psi_srs.conj().T @ Psi_srs - 64.0 * np.eye(6)) < 1e-11, "SRS lag matrix Psi not orthogonal!"

    # Verify arrival-order deduplication in build_dedup_random_null_pool has ZERO sign/MSB bias on antenna 15:
    Xp_unb, _, n_unb = build_dedup_random_null_pool(W_ill, np.random.default_rng(77), n_unique_eval=65536, M_pool=36864)
    assert n_unb == 65536 and abs(float(np.mean(np.imag(Xp_unb[:, 15])))) < 0.015, "MSB sign bias detected in RandDedup!"

    # Verify zero-matrix shortcut isolation (ONLY allow_zero_shortcut=True returns 0; non-reference arms still execute 1,048,576 exact evals):
    _, _, _, ev_z_full = build_mitm_pool_weighted(np.zeros((4, 16), dtype=np.complex128), M_pool=36864, k_nn=2, allow_zero_shortcut=False)
    _, _, _, ev_z_ref = build_mitm_pool_weighted(np.zeros((4, 16), dtype=np.complex128), M_pool=36864, k_nn=2, allow_zero_shortcut=True)
    assert ev_z_full == 1048576 and ev_z_ref == 0, f"Zero-shortcut isolation failed: {ev_z_full}, {ev_z_ref}"

    # Verify 1-bit RX ADC strict analog scale-invariance (canonical sigma2_r_hat=1.0 needs ZERO pre-ADC noise reading):
    Hc_sc = generate_physical_clutter(8, 16, 3, 36.0, np.random.default_rng(31))
    W_cal_sc = (np.random.default_rng(32).standard_normal((8, 240)) + 1j * np.random.default_rng(32).standard_normal((8, 240))) / math.sqrt(2.0)
    Hz_1, _ = causal_calibrate_clutter(Hc_sc, 1, 1.0, W_cal_sc, np.random.default_rng(33), three_stage_zoom=True)
    Hz_s, _ = causal_calibrate_clutter(3.7 * Hc_sc, 1, 1.0, 3.7 * W_cal_sc, np.random.default_rng(33), three_stage_zoom=True)
    assert np.linalg.norm(Hz_1 - Hz_s) < 1e-11, "1-bit calibration analog scale-invariance violated!"
    X_sc = (CANDS4 / math.sqrt(32.0))[np.random.default_rng(34).integers(0, 4, size=(16, 272))]
    Y_sc = (np.random.default_rng(35).standard_normal((8, 272)) + 1j * np.random.default_rng(35).standard_normal((8, 272))) / math.sqrt(2.0)
    glrt_1 = blind_probit_eca_detector(Y_sc, Hz_1, X_sc, 1, 1.0, None, [3, 4], np.array([-1.5, 1.5]), np.array([-0.3, 0.3]))
    glrt_s = blind_probit_eca_detector(3.7 * Y_sc, Hz_s, X_sc, 1, 1.0, None, [3, 4], np.array([-1.5, 1.5]), np.array([-0.3, 0.3]))
    assert abs(glrt_1 - glrt_s) < 1e-11, "1-bit Probit-ECA detector analog scale-invariance violated!"

    # 4. Synthetic adversarial edge-case self-tests on evaluate_verdict_gates() & verify_dev_summary_for_holdout():
    _verify_verdict_edge_cases()
    return round(loss_wang_db, 3), round(qscnr_th_db, 2)


def generate_physical_clutter(Nr, Nt, L_c, cnr_total_db, rng, diffuse_rank8=False):
    Hc_raw = np.zeros((L_c, Nr, Nt), dtype=np.complex128)
    if diffuse_rank8:
        p_tap = np.array([0.55, 0.30, 0.15], dtype=np.float64)
        for l in range(L_c):
            G_d = (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / math.sqrt(2.0 * Nt)
            Hc_raw[l] = math.sqrt(p_tap[l]) * G_d
    else:
        U_nf = ula_steer(Nr, rng.uniform(-0.7, 0.7, size=2)) * math.sqrt(Nr)
        V_nf = (rng.standard_normal((2, Nt)) + 1j * rng.standard_normal((2, Nt))) / math.sqrt(2.0)
        Hc_raw[0] += U_nf @ (np.array([0.8, 0.6])[:, None] * V_nf) * (10.0 ** (35.0 / 20.0))
        for tau_lo, tau_hi, p_db in [(0.65, 1.25, 27.0), (1.35, 1.95, 23.0)]:
            tau_r = float(rng.uniform(tau_lo, tau_hi))
            ac_r = ula_steer(Nr, [float(rng.uniform(-0.8, 0.8))])[:, 0] * math.sqrt(Nr)
            ac_t = ula_steer(Nt, [float(rng.uniform(-0.8, 0.8))])[:, 0] * math.sqrt(Nt)
            gc = ((rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0)) * (10.0 ** (p_db / 20.0))
            M_ref = gc * np.outer(ac_r, ac_t)
            for l in range(L_c):
                Hc_raw[l] += rc_pulse(l - tau_r, beta=0.35) * M_ref
        for l in range(L_c):
            Hc_raw[l] += 0.25 * (rng.standard_normal((Nr, Nt)) + 1j * rng.standard_normal((Nr, Nt))) / math.sqrt(2.0 * Nt)

    cur_cnr_per_rx = float(np.sum(np.abs(Hc_raw) ** 2)) / float(Nr * Nt)
    target_cnr = 10.0 ** (cnr_total_db / 10.0)
    return Hc_raw * math.sqrt(target_cnr / max(cur_cnr_per_rx, 1e-15))


def lll_reduce_real(B, delta=0.75):
    B = B.astype(np.float64).copy()
    _, n = B.shape

    def gs_orth(M):
        Q = np.zeros_like(M)
        mu = np.zeros((n, n), dtype=np.float64)
        B_norm2 = np.zeros(n, dtype=np.float64)
        for i in range(n):
            v = M[:, i].copy()
            for j in range(i):
                if B_norm2[j] > 1e-14:
                    mu[i, j] = float(np.dot(M[:, i], Q[:, j])) / B_norm2[j]
                    v -= mu[i, j] * Q[:, j]
            Q[:, i] = v
            B_norm2[i] = float(np.dot(v, v))
        return Q, mu, B_norm2

    Q, mu, B_norm2 = gs_orth(B)
    k, it = 1, 0
    while k < n and it < 400:
        it += 1
        for j in range(k - 1, -1, -1):
            if abs(mu[k, j]) > 0.5:
                q_rnd = round(mu[k, j])
                B[:, k] -= q_rnd * B[:, j]
                Q, mu, B_norm2 = gs_orth(B)
        if B_norm2[k] >= (delta - mu[k, k - 1] ** 2) * B_norm2[k - 1]:
            k += 1
        else:
            B[:, [k, k - 1]] = B[:, [k - 1, k]]
            Q, mu, B_norm2 = gs_orth(B)
            k = max(k - 1, 1)
    return B, Q, B_norm2


def fit_1bit_probit_clutter(Y_1bit, X_seq, L_c=3, sigma2_r_hat=1.0, H_init=None, n_newton=12, prior_l2=1e-4):
    """1-Bit Probit MAP Newton-Raphson Clutter Tap Estimator using causally estimated noise sigma2_r_hat."""
    Nr, T_obs = Y_1bit.shape
    Nt = X_seq.shape[0]
    assert X_seq.shape[1] == T_obs + L_c - 1
    std_1d = math.sqrt(max(float(sigma2_r_hat), 1e-6) / 2.0)

    Phi = np.zeros((L_c * Nt, T_obs), dtype=np.complex128)
    for l in range(L_c):
        Phi[l * Nt:(l + 1) * Nt, :] = X_seq[:, (L_c - 1 - l):(L_c - 1 - l + T_obs)]

    P_re = np.real(Phi).T
    P_im = np.imag(Phi).T
    A_r = np.vstack([np.hstack([P_re, -P_im]), np.hstack([P_im, P_re])]) / std_1d
    M2 = A_r.shape[1]

    H_hat = np.zeros((L_c, Nr, Nt), dtype=np.complex128)
    ATA_reg = A_r.T @ A_r + 2e-2 * np.eye(M2)
    for r in range(Nr):
        s_vec = np.concatenate([
            np.where(np.real(Y_1bit[r]) >= 0, 1.0, -1.0),
            np.where(np.imag(Y_1bit[r]) >= 0, 1.0, -1.0),
        ])
        if H_init is None:
            theta0 = np.zeros(M2, dtype=np.float64)
            theta = np.linalg.solve(ATA_reg, A_r.T @ (3.0 * s_vec))
        else:
            h0 = H_init[:, r, :].reshape(-1)
            theta0 = np.concatenate([np.real(h0), np.imag(h0)])
            theta = theta0.copy()

        for _ in range(n_newton):
            z = np.clip(s_vec * (A_r @ theta), -20.0, 20.0)
            log_phi = -0.5 * (z ** 2) - 0.5 * math.log(2.0 * math.pi)
            log_Phi = log_ndtr(z)
            ratio = np.exp(np.clip(log_phi - log_Phi, -35.0, 35.0))
            grad = A_r.T @ (s_vec * ratio) - prior_l2 * (theta - theta0)
            w_hess = np.maximum(ratio * (ratio + z), 1e-5)
            H_mat = (A_r.T * w_hess[None, :]) @ A_r + max(prior_l2, 1e-3) * np.eye(M2)
            step = np.linalg.solve(H_mat, grad)
            nrm = float(np.max(np.abs(A_r @ step)))
            alpha = min(1.0, 2.5 / max(nrm, 1e-8))
            theta += alpha * step
            if alpha * float(np.linalg.norm(step)) < 1e-3:
                break

        hc = theta[:L_c * Nt] + 1j * theta[L_c * Nt:]
        H_hat[:, r, :] = hc.reshape(L_c, Nt)
    return H_hat


def extract_weighted_tx_clutter_modes(Hc_taps, max_modes=4):
    L_c, Nr, Nt = Hc_taps.shape
    M_big = Hc_taps.reshape(L_c * Nr, Nt)
    _, s, Vt = np.linalg.svd(M_big, full_matrices=False)
    r_keep = min(max_modes, len(s))
    return s[:r_keep, None] * Vt[:r_keep, :]


def build_mitm_pool_weighted(W_modes, M_pool=36864, k_nn=2, allow_zero_shortcut=False):
    """Pure-NumPy 14-Level Beam-Routed Balanced KD-Tree Birthday Collision Pool (zero black-box C++ tree calls!):
    - Builds a 14-level median-split KD-tree on the 65,536 left half-vectors (16,384 leaves x 4 points).
    - Descends with exact K_beam=4 branch tracking using each branch's actual subtree median, probing 4 leaves x 4 points = 16 exact points/query,
      executing EXACTLY 65,536 * 16 = 1,048,576 explicitly counted Euclidean distance evaluations!"""
    t0 = time.time()
    n_exact_evals = 65536 * 16
    if allow_zero_shortcut and float(np.linalg.norm(W_modes)) < 1e-12:
        # Restricted strictly to Ref_TrueClut_MitM (allow_zero_shortcut=True) when Hc_true == 0; non-reference arms ALWAYS run 1,048,576 evals:
        r_idx = np.arange(M_pool, dtype=np.int64)
        l_idx = (r_idx * 4099 + 17) & 65535
        return np.hstack([TABLE_8[l_idx], TABLE_8[r_idx]]), np.zeros(M_pool, dtype=np.float64), time.time() - t0, 0

    CL = (TABLE_8 @ W_modes[:, :8].T).astype(np.complex64)
    CR = (-TABLE_8 @ W_modes[:, 8:].T).astype(np.complex64)
    L_ri = np.hstack([np.real(CL), np.imag(CL)])
    R_ri = np.hstack([np.real(CR), np.imag(CR)])
    d_dim = L_ri.shape[1]

    perm = np.arange(65536, dtype=np.int32)
    split_dims, medians = [], []
    for lvl in range(14):
        nb = 1 << lvl
        bsz = 65536 >> lvl
        pts_b = L_ri[perm].reshape(nb, bsz, d_dim)
        ds = int(np.argmax(np.mean(np.var(pts_b, axis=1), axis=0)))
        split_dims.append(ds)
        vals = pts_b[:, :, ds]
        mid = bsz >> 1
        part = np.argpartition(vals, mid, axis=1)
        perm = np.take_along_axis(perm.reshape(nb, bsz), part, axis=1).reshape(-1)
        ps = L_ri[perm].reshape(nb, bsz, d_dim)
        medians.append(0.5 * (np.max(ps[:, :mid, ds], axis=1) + np.min(ps[:, mid:, ds], axis=1)))

    K_beam = 4
    nodes = np.zeros((65536, 1), dtype=np.int32)
    pen = np.zeros((65536, 1), dtype=np.float32)
    for lvl in range(14):
        ds = split_dims[lvl]
        th = medians[lvl][nodes]
        dm = R_ri[:, ds:ds + 1] - th
        pref = (dm >= 0).astype(np.int32)
        c_pref = (nodes << 1) | pref
        c_alt = (nodes << 1) | (1 - pref)
        all_c = np.hstack([c_pref, c_alt])
        all_p = np.hstack([pen, pen + (dm * dm)])
        if all_c.shape[1] > K_beam:
            keep = np.argpartition(all_p, K_beam, axis=1)[:, :K_beam]
            nodes = np.take_along_axis(all_c, keep, axis=1)
            pen = np.take_along_axis(all_p, keep, axis=1)
        else:
            nodes, pen = all_c, all_p

    cand_l = perm.reshape(16384, 4)[nodes].reshape(65536, 16)
    d2 = np.sum((L_ri[cand_l] - R_ri[:, None, :]) ** 2, axis=2)  # EXACT 1,048,576 Euclidean distance evaluations!
    assert d2.size == n_exact_evals
    for j in range(1, 16):
        d2[np.any(cand_l[:, :j] == cand_l[:, j:j + 1], axis=1), j] = 1e30

    b_knn = np.argpartition(d2, k_nn, axis=1)[:, :k_nn]
    d2_flat = np.take_along_axis(d2, b_knn, axis=1).reshape(-1).astype(np.float64)
    l_flat = np.take_along_axis(cand_l, b_knn, axis=1).reshape(-1)
    r_flat = np.repeat(np.arange(65536, dtype=np.int64), k_nn)
    top = np.argpartition(d2_flat, M_pool)[:M_pool]
    X_pool = np.hstack([TABLE_8[l_flat[top]], TABLE_8[r_flat[top]]])
    return X_pool, d2_flat[top], time.time() - t0, int(d2.size)


def build_dedup_random_null_pool(W_modes, rng, n_unique_eval=1048576, M_pool=36864):
    """R4 Ablation B: Exact full-matrix conjugate nullspace Vt[W_modes.shape[0]:, :].conj() random dither pool,
    strictly deduplicated to EXACTLY 1,048,576 unique full-vector evaluations matching MitM's 1,048,576 distance evaluations."""
    Nt = W_modes.shape[1]
    nrm_w = float(np.linalg.norm(W_modes))
    if nrm_w < 1e-12:
        V_null_conj = np.eye(Nt, dtype=np.complex128)
    else:
        _, _, Vt = np.linalg.svd(W_modes, full_matrices=True)
        r_full = min(W_modes.shape[0], Nt - 1)
        V_null_conj = Vt[r_full:, :].conj()  # Exact nullspace of ALL rows of W_modes (zero singular-value truncation!)

    u_codes = np.empty(0, dtype=np.uint32)
    shifts = 2 * np.arange(Nt, dtype=np.uint32)
    V_c64 = V_null_conj.astype(np.complex64)
    while len(u_codes) < n_unique_eval:
        batch = 327680
        Z_r = rng.standard_normal((batch, V_c64.shape[0])).astype(np.float32)
        Z_i = rng.standard_normal((batch, V_c64.shape[0])).astype(np.float32)
        Z = (Z_r + 1j * Z_i) @ V_c64
        D_r = rng.standard_normal((batch, Nt)).astype(np.float32)
        D_i = rng.standard_normal((batch, Nt)).astype(np.float32)
        Z += np.complex64(0.12) * (D_r + 1j * D_i)
        b_re = (np.real(Z) >= 0).astype(np.uint32)
        b_im = (np.imag(Z) >= 0).astype(np.uint32)
        codes = np.sum((b_re << shifts[None, :]) | (b_im << (shifts[None, :] + 1)), axis=1, dtype=np.uint32)
        # Preserve EXACT random arrival order (first-seen index sort, NEVER sorted code value!) to prevent MSB/sign truncation bias:
        _, first_idx = np.unique(codes, return_index=True)
        batch_in_order = codes[np.sort(first_idx)]
        if len(u_codes) > 0:
            is_new = np.isin(batch_in_order, u_codes, assume_unique=True, invert=True)
            batch_in_order = batch_in_order[is_new]
        u_codes = np.concatenate([u_codes, batch_in_order])

    arr_u = u_codes[:n_unique_eval]
    assert len(arr_u) == n_unique_eval
    c4_s = np.float32(1.0 / math.sqrt(2.0 * Nt))
    re_m = np.where(((arr_u[:, None] >> shifts[None, :]) & 1) == 1, c4_s, -c4_s)
    im_m = np.where(((arr_u[:, None] >> (shifts[None, :] + 1)) & 1) == 1, c4_s, -c4_s)
    X_cand_c64 = (re_m + 1j * im_m).astype(np.complex64)
    c_pwr = np.sum(np.abs(X_cand_c64 @ W_modes.T.astype(np.complex64)) ** 2, axis=1).astype(np.float64)
    assert c_pwr.size == n_unique_eval
    top = np.argpartition(c_pwr, M_pool)[:M_pool]
    arr_top = arr_u[top]
    c4_f64 = 1.0 / math.sqrt(2.0 * Nt)
    re_t = np.where(((arr_top[:, None] >> shifts[None, :]) & 1) == 1, c4_f64, -c4_f64)
    im_t = np.where(((arr_top[:, None] >> (shifts[None, :] + 1)) & 1) == 1, c4_f64, -c4_f64)
    return (re_t + 1j * im_t).astype(np.complex128), c_pwr[top], int(c_pwr.size)


def causal_calibrate_clutter(Hc_taps_true, b_adc, sigma2_r_hat, W_cal_240, rng_probe, three_stage_zoom=True):
    """Strictly causal 240-total-TX-sample calibration (ZERO truth leak, ZERO look-back AGC, sample-aligned W_cal_240!).

    Returns (H_hat, vmax_cpi_locked):
      - Total transmitted samples == 240 EXACTLY (hard-asserted).
      - On 2-bit ADC, each sub-stage uses its first N_agc=10 samples ONLY to lock analog RMS AGC for the SUBSEQUENT
        samples of that stage (strictly causal!), and holds out the final 16 TX samples (t=224..239) to causally lock
        `vmax_cpi_locked` BEFORE the sensing CPI begins (zero target-contaminated Y_rx reading!).
    """
    L_c, Nr, Nt = Hc_taps_true.shape
    T_TOT_TX = 240
    assert W_cal_240.shape == (Nr, T_TOT_TX)
    c4 = CANDS4 / math.sqrt(2.0 * Nt)
    # Zero-threshold 1-bit comparator has no analog AGC circuit; 2-bit ADC uses causal 10-sample stage AGC + 16-sample CPI pre-lock!
    N_agc = 0 if b_adc == 1 else 10
    N_hold_agc = 0 if b_adc == 1 else 16
    T_fit_budget = T_TOT_TX - N_hold_agc

    def run_causal_segment(X_full_so_far, t_start_obs, t_end_obs):
        """Observe samples [t_start_obs .. t_end_obs - 1] causally using true linear convolution on X_full_so_far."""
        idx_t = np.arange(t_start_obs, t_end_obs)
        Y_clean = np.zeros((Nr, len(idx_t)), dtype=np.complex128)
        for l in range(L_c):
            Y_clean += Hc_taps_true[l] @ X_full_so_far[:, idx_t - l]
        Y_raw = Y_clean + W_cal_240[:, idx_t]
        if b_adc == 1:
            Yq = np.where(np.real(Y_raw) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(Y_raw) >= 0, 1.0, -1.0)
            return Yq[:, N_agc:], t_start_obs + N_agc, None
        else:
            # First N_agc samples lock analog front-end RMS AGC; ONLY samples [N_agc:] are digitized for fitting!
            rms_pre = np.sqrt(np.mean(np.abs(Y_raw[:, :N_agc]) ** 2, axis=1, keepdims=True) + 1e-9)
            vmax_seg = 2.15 * (rms_pre / math.sqrt(2.0))
            Y_post = Y_raw[:, N_agc:]
            delta = 2.0 * vmax_seg / 4.0
            yR = np.clip(np.floor(np.real(Y_post) / delta) + 2, 0, 3)
            yI = np.clip(np.floor(np.imag(Y_post) / delta) + 2, 0, 3)
            mid = ((yR - 2) + 0.5) * delta + 1j * (((yI - 2) + 0.5) * delta)
            return mid, t_start_obs + N_agc, vmax_seg

    def project_low_rank_taps(H_est):
        H_out = np.zeros_like(H_est)
        r_per_tap = [3, 2, 2]
        for l in range(L_c):
            Ul, sl, Vtl = np.linalg.svd(H_est[l], full_matrices=False)
            rk = min(r_per_tap[l], len(sl))
            H_out[l] = Ul[:, :rk] @ (sl[:rk, None] * Vtl[:rk, :])
        M_st = H_out.reshape(L_c * Nr, Nt)
        U, s, Vt = np.linalg.svd(M_st, full_matrices=False)
        rk_tot = min(5, len(s))
        return (U[:, :rk_tot] @ (s[:rk_tot, None] * Vt[:rk_tot, :])).reshape(L_c, Nr, Nt)

    if not three_stage_zoom:
        X_fit = c4[rng_probe.integers(0, 4, size=(Nt, T_fit_budget))]
        obs1, t_d1, _ = run_causal_segment(X_fit, L_c - 1, T_fit_budget)
        X_slice1 = X_fit[:, (t_d1 - (L_c - 1)):T_fit_budget]
        if b_adc == 1:
            H_hat = project_low_rank_taps(fit_1bit_probit_clutter(obs1, X_slice1, L_c=L_c, sigma2_r_hat=sigma2_r_hat, n_newton=14))
        else:
            T_eff = obs1.shape[1]
            Phi = np.vstack([X_slice1[:, (L_c - 1 - l):(L_c - 1 - l + T_eff)] for l in range(L_c)])
            H_stack = (obs1 @ Phi.conj().T) @ np.linalg.inv(Phi @ Phi.conj().T + 1e-2 * np.eye(L_c * Nt))
            H_hat = project_low_rank_taps(H_stack.reshape(Nr, L_c, Nt).transpose(1, 0, 2))

        if N_hold_agc > 0:
            W_1 = extract_weighted_tx_clutter_modes(H_hat, max_modes=4)
            Xp_1, _, _, _ = build_mitm_pool_weighted(W_1, M_pool=4096, k_nn=2)
            X_hold = Xp_1[rng_probe.choice(Xp_1.shape[0], size=N_hold_agc, replace=False)].T
            X_cal_tot = np.hstack([X_fit, X_hold])
            assert X_cal_tot.shape == (Nt, T_TOT_TX)
            idx_h = np.arange(T_fit_budget, T_TOT_TX)
            Y_h = sum(Hc_taps_true[l] @ X_cal_tot[:, idx_h - l] for l in range(L_c)) + W_cal_240[:, idx_h]
            rms_cpi = np.sqrt(np.mean(np.abs(Y_h) ** 2, axis=1, keepdims=True) + max(sigma2_r_hat, 1e-6))
            vmax_cpi = 2.15 * (rms_cpi / math.sqrt(2.0))
        else:
            assert X_fit.shape == (Nt, T_TOT_TX)
            vmax_cpi = None
        return H_hat, vmax_cpi

    # 3-Stage Progressive Spatial Null-Zoom Calibration within exact T_TOT_TX = 240 TX samples:
    b1 = 96
    b2 = 96 + (T_fit_budget - 96) // 2
    b3 = T_fit_budget
    X1 = c4[rng_probe.integers(0, 4, size=(Nt, b1))]
    obs1, td1, _ = run_causal_segment(X1, L_c - 1, b1)
    Xs1 = X1[:, (td1 - (L_c - 1)):b1]
    if b_adc == 1:
        H_hat1 = project_low_rank_taps(fit_1bit_probit_clutter(obs1, Xs1, L_c=L_c, sigma2_r_hat=sigma2_r_hat, n_newton=12))
    else:
        Phi1 = np.vstack([Xs1[:, (L_c - 1 - l):(L_c - 1 - l + obs1.shape[1])] for l in range(L_c)])
        H_hat1 = project_low_rank_taps(((obs1 @ Phi1.conj().T) @ np.linalg.inv(Phi1 @ Phi1.conj().T + 2e-2 * np.eye(L_c * Nt))).reshape(Nr, L_c, Nt).transpose(1, 0, 2))

    W_c1 = extract_weighted_tx_clutter_modes(H_hat1, max_modes=4)
    Xp1, _, _, _ = build_mitm_pool_weighted(W_c1, M_pool=4096, k_nn=2)
    X2 = Xp1[rng_probe.choice(Xp1.shape[0], size=b2 - b1, replace=False)].T
    X12 = np.hstack([X1, X2])
    obs2, td2, _ = run_causal_segment(X12, b1, b2)
    Xs2 = X12[:, (td2 - (L_c - 1)):b2]

    # Build stacked regressors over valid post-AGC slices (obs1, obs2):
    def _stack_phi(X_sl, T_len):
        return np.vstack([X_sl[:, (L_c - 1 - l):(L_c - 1 - l + T_len)] for l in range(L_c)])

    if b_adc == 1:
        # Fit sequential MAP update on Stage-2 post-AGC observations anchored on Stage-1:
        # Combine exact (Phi_1, obs1) and (Phi_2, obs2) via concatenated block regressor!
        H_hat2 = project_low_rank_taps(_fit_1bit_multiseg([obs1, obs2], [Xs1, Xs2], L_c, sigma2_r_hat, H_init=H_hat1, n_newton=12))
    else:
        Phi_12 = np.hstack([_stack_phi(Xs1, obs1.shape[1]), _stack_phi(Xs2, obs2.shape[1])])
        obs_12 = np.hstack([obs1, obs2])
        w_12 = np.concatenate([np.full(obs1.shape[1], 0.08), np.ones(obs2.shape[1])])
        Pw12 = Phi_12 * w_12[None, :]
        H_hat2 = project_low_rank_taps(((obs_12 @ Pw12.conj().T) @ np.linalg.inv(Phi_12 @ Pw12.conj().T + 1e-3 * np.eye(L_c * Nt))).reshape(Nr, L_c, Nt).transpose(1, 0, 2))

    W_c2 = extract_weighted_tx_clutter_modes(H_hat2, max_modes=4)
    Xp2, _, _, _ = build_mitm_pool_weighted(W_c2, M_pool=2048, k_nn=2)
    X3 = Xp2[rng_probe.choice(Xp2.shape[0], size=b3 - b2, replace=False)].T
    X123 = np.hstack([X12, X3])
    obs3, td3, _ = run_causal_segment(X123, b2, b3)
    Xs3 = X123[:, (td3 - (L_c - 1)):b3]

    if b_adc == 1:
        H_hat3 = project_low_rank_taps(_fit_1bit_multiseg([obs1, obs2, obs3], [Xs1, Xs2, Xs3], L_c, sigma2_r_hat, H_init=H_hat2, n_newton=14))
    else:
        Phi_all = np.hstack([_stack_phi(Xs1, obs1.shape[1]), _stack_phi(Xs2, obs2.shape[1]), _stack_phi(Xs3, obs3.shape[1])])
        obs_all = np.hstack([obs1, obs2, obs3])
        w_all = np.concatenate([np.full(obs1.shape[1], 0.03), np.full(obs2.shape[1], 0.40), np.ones(obs3.shape[1])])
        Pw = Phi_all * w_all[None, :]
        H_hat3 = project_low_rank_taps(((obs_all @ Pw.conj().T) @ np.linalg.inv(Phi_all @ Pw.conj().T + 5e-4 * np.eye(L_c * Nt))).reshape(Nr, L_c, Nt).transpose(1, 0, 2))

    if N_hold_agc > 0:
        W_c3 = extract_weighted_tx_clutter_modes(H_hat3, max_modes=4)
        Xp3, _, _, _ = build_mitm_pool_weighted(W_c3, M_pool=4096, k_nn=2)
        X_hold = Xp3[rng_probe.choice(Xp3.shape[0], size=N_hold_agc, replace=False)].T
        X_cal_tot = np.hstack([X123, X_hold])
        assert X_cal_tot.shape == (Nt, T_TOT_TX)
        idx_h = np.arange(T_fit_budget, T_TOT_TX)
        Y_h = sum(Hc_taps_true[l] @ X_cal_tot[:, idx_h - l] for l in range(L_c)) + W_cal_240[:, idx_h]
        rms_cpi = np.sqrt(np.mean(np.abs(Y_h) ** 2, axis=1, keepdims=True) + max(sigma2_r_hat, 1e-6))
        vmax_cpi = 2.15 * (rms_cpi / math.sqrt(2.0))
    else:
        assert X123.shape == (Nt, T_TOT_TX)
        vmax_cpi = None
    return H_hat3, vmax_cpi


def _fit_1bit_multiseg(obs_list, X_slice_list, L_c, sigma2_r_hat, H_init=None, n_newton=12):
    """Exact 1-bit Probit MAP over multiple causally-sliced segments (skipping each segment's N_agc header)."""
    Nr = obs_list[0].shape[0]
    Nt = X_slice_list[0].shape[0]
    std_1d = math.sqrt(max(float(sigma2_r_hat), 1e-6) / 2.0)
    Phi_segs = []
    for obs, X_sl in zip(obs_list, X_slice_list):
        T_s = obs.shape[1]
        Phi_s = np.vstack([X_sl[:, (L_c - 1 - l):(L_c - 1 - l + T_s)] for l in range(L_c)])
        Phi_segs.append(Phi_s)
    Phi = np.hstack(Phi_segs)
    Y_1b = np.hstack(obs_list)
    P_re = np.real(Phi).T
    P_im = np.imag(Phi).T
    A_r = np.vstack([np.hstack([P_re, -P_im]), np.hstack([P_im, P_re])]) / std_1d
    M2 = A_r.shape[1]
    H_hat = np.zeros((L_c, Nr, Nt), dtype=np.complex128)
    for r in range(Nr):
        s_vec = np.concatenate([np.where(np.real(Y_1b[r]) >= 0, 1.0, -1.0), np.where(np.imag(Y_1b[r]) >= 0, 1.0, -1.0)])
        h0 = H_init[:, r, :].reshape(-1)
        theta0 = np.concatenate([np.real(h0), np.imag(h0)])
        theta = theta0.copy()
        for _ in range(n_newton):
            z = np.clip(s_vec * (A_r @ theta), -20.0, 20.0)
            log_phi = -0.5 * (z ** 2) - 0.5 * math.log(2.0 * math.pi)
            ratio = np.exp(np.clip(log_phi - log_ndtr(z), -35.0, 35.0))
            grad = A_r.T @ (s_vec * ratio) - 1e-4 * theta
            w_hess = np.maximum(ratio * (ratio + z), 1e-5)
            step = np.linalg.solve((A_r.T * w_hess[None, :]) @ A_r + 1e-3 * np.eye(M2), grad)
            alpha = min(1.0, 2.5 / max(float(np.max(np.abs(A_r @ step))), 1e-8))
            theta += alpha * step
            if alpha * float(np.linalg.norm(step)) < 1e-3:
                break
        hc = theta[:L_c * Nt] + 1j * theta[L_c * Nt:]
        H_hat[:, r, :] = hc.reshape(L_c, Nt)
    return H_hat


def _build_block_matrices(Ht_b, N_sub):
    K, L_u, _, Nt = Ht_b.shape
    G_b = np.zeros((K * N_sub, Nt * N_sub), dtype=np.complex128)
    H_loc = np.zeros((N_sub, K * L_u, Nt), dtype=np.complex128)
    idx_loc = np.zeros((N_sub, K * L_u), dtype=np.int64)
    for n in range(N_sub):
        row = 0
        for l in range(L_u):
            t_out = (n + l) % N_sub
            for k in range(K):
                g_idx = k * N_sub + t_out
                G_b[g_idx, n * Nt:(n + 1) * Nt] += Ht_b[k, l, t_out, :]
                H_loc[n, row, :] = Ht_b[k, l, t_out, :]
                idx_loc[n, row] = g_idx
                row += 1
    return G_b, H_loc, idx_loc


def _woodbury_wiener_init(G_b, d_vec, W_n=None, lam_clut=0.0, alpha_reg=0.15):
    if W_n is None or lam_clut <= 1e-12:
        m = G_b.shape[0]
        return G_b.conj().T @ np.linalg.solve(G_b @ G_b.conj().T + alpha_reg * np.eye(m), d_vec)
    N_sub = G_b.shape[1] // W_n.shape[1]
    M_aug = np.vstack([G_b, math.sqrt(lam_clut) * np.kron(np.eye(N_sub), W_n)])
    d_aug = np.concatenate([d_vec, np.zeros(N_sub * W_n.shape[0], dtype=np.complex128)])
    return M_aug.conj().T @ np.linalg.solve(M_aug @ M_aug.conj().T + alpha_reg * np.eye(M_aug.shape[0]), d_aug)


def _scale_clutter_modes_by_inr(W_modes, sigma2_r_hat):
    """Directional scale-normalized clutter proxy: divides out overall clutter scale in strong-clutter regime while preserving
    relative singular-value weights, and suppresses thermal-noise modes to < 0.04 when clutter=0."""
    Nt = W_modes.shape[1]
    nrm_w = float(np.linalg.norm(W_modes))
    # +36 dB clutter has nrm_w / sqrt(Nt) ~ 178 >> 60, whereas clean thermal noise has ~2.0 -> mapped to ~0.03:
    denom = max(nrm_w / math.sqrt(Nt), 60.0 * math.sqrt(max(float(sigma2_r_hat), 1e-6)))
    return W_modes / denom


def precoder_mitm_magiq_cpi(X_pool, c_pwr_pool, W_modes, sigma2_r_hat, H_u_taps, D_blocks, sigma2_u_nom, lam_c_rel=0.0005, n_sweeps=3):
    t0 = time.time()
    M_sym, K, N_sub = D_blocks.shape
    L_u = H_u_taps.shape[2]
    L_cp = 4
    N_blk = N_sub + L_cp
    Nt = X_pool.shape[1]
    M_pool = X_pool.shape[0]
    c_reg = K * N_sub * sigma2_u_nom

    W_n = _scale_clutter_modes_by_inr(W_modes, sigma2_r_hat)
    # Pool-independent normalized clutter proxy penalty: identical codeword x gets the EXACT SAME 7.0 * lam_c_rel * ||W_n @ x||_2^2 in MitM and RandDedup!
    Xp_c64 = X_pool.T.astype(np.complex64)
    c_phys_inr = np.sum(np.abs((W_n.astype(np.complex64) @ Xp_c64)) ** 2, axis=0)
    X_cpi = np.zeros((Nt, M_sym * N_blk), dtype=np.complex128)
    base_pen = (np.float32(7.0 * lam_c_rel) * c_phys_inr).astype(np.float32)

    for m_b in range(M_sym):
        Ht_b = H_u_taps[m_b]
        G_b, _, _ = _build_block_matrices(Ht_b, N_sub)
        d_vec = D_blocks[m_b].reshape(-1)
        Vc = (Ht_b.transpose(1, 2, 0, 3).reshape(L_u * N_sub * K, Nt).astype(np.complex64) @ Xp_c64).reshape(L_u, N_sub, K, M_pool)
        V_ri = np.concatenate([np.real(Vc), np.imag(Vc)], axis=2)
        Vl_nrm2 = np.sum(V_ri * V_ri, axis=2)
        D_td = D_blocks[m_b].astype(np.complex64)
        D_ri = np.vstack([np.real(D_td), np.imag(D_td)])

        lam_inits = (2.5, 16.0) if W_n is not None else (0.0, 2.5)
        cand_states = []
        for li in lam_inits:
            w0 = _woodbury_wiener_init(G_b, d_vec, W_n=W_n, lam_clut=li, alpha_reg=0.15)
            W_u0 = w0.reshape(N_sub, Nt).astype(np.complex64)
            p_idx = np.argmax(np.real(W_u0 @ np.conj(Xp_c64)), axis=1).astype(np.int64)
            Y_ri = np.zeros((2 * K, N_sub), dtype=np.float32)
            for l in range(L_u):
                for n in range(N_sub):
                    Y_ri[:, n] += V_ri[l, n, :, p_idx[(n - l) % N_sub]]
            beta = np.float32(max(float(np.sum(Y_ri * D_ri)) / (float(np.sum(Y_ri * Y_ri)) + c_reg + 1e-9), 0.2))
            b2 = np.float32(beta * beta); two_b = np.float32(2.0 * beta)
            for n in range(N_sub):
                old_p = p_idx[n]
                tot = base_pen.copy()
                for l in range(L_u):
                    t_out = (n + l) % N_sub
                    r_ri = two_b * (beta * (Y_ri[:, t_out] - V_ri[l, t_out, :, old_p]) - D_ri[:, t_out])
                    tot += r_ri @ V_ri[l, t_out] + b2 * Vl_nrm2[l, t_out]
                new_p = int(np.argmin(tot))
                if new_p != old_p:
                    for l in range(L_u):
                        t_out = (n + l) % N_sub
                        Y_ri[:, t_out] += V_ri[l, t_out, :, new_p] - V_ri[l, t_out, :, old_p]
                    p_idx[n] = new_p
            beta_f = max(float(np.sum(Y_ri * D_ri)) / (float(np.sum(Y_ri * Y_ri)) + c_reg + 1e-9), 0.2)
            obj_f = float(np.sum((beta_f * Y_ri - D_ri) ** 2)) + c_reg * (beta_f ** 2) + float(np.sum(base_pen[p_idx]))
            cand_states.append((obj_f, p_idx, Y_ri))

        _, p_idx, Y_ri = min(cand_states, key=lambda x: x[0])

        for _ in range(max(n_sweeps - 1, 1)):
            beta = np.float32(max(float(np.sum(Y_ri * D_ri)) / (float(np.sum(Y_ri * Y_ri)) + c_reg + 1e-9), 0.2))
            b2 = np.float32(beta * beta); two_b = np.float32(2.0 * beta)
            ch = 0
            for n in range(N_sub):
                old_p = p_idx[n]
                tot = base_pen.copy()
                for l in range(L_u):
                    t_out = (n + l) % N_sub
                    r_ri = two_b * (beta * (Y_ri[:, t_out] - V_ri[l, t_out, :, old_p]) - D_ri[:, t_out])
                    tot += r_ri @ V_ri[l, t_out] + b2 * Vl_nrm2[l, t_out]
                new_p = int(np.argmin(tot))
                if new_p != old_p:
                    for l in range(L_u):
                        t_out = (n + l) % N_sub
                        Y_ri[:, t_out] += V_ri[l, t_out, :, new_p] - V_ri[l, t_out, :, old_p]
                    p_idx[n] = new_p; ch += 1
            if ch == 0:
                break

        X_data = X_pool[p_idx].T
        X_cpi[:, m_b * N_blk:(m_b + 1) * N_blk] = np.hstack([X_data[:, -L_cp:], X_data])
    return X_cpi, time.time() - t0


def precoder_discrete_steelman_cpi(W_modes, sigma2_r_hat, H_u_taps, D_blocks, sigma2_u_nom, lam_clut, rng, mode="2opt", n_starts=2):
    """Vectorized All-120-Pairs Multi-Start Steepest 2-Opt, Row-Aligned LLL+Babai+2Opt, or 3-Start SA."""
    t0 = time.time()
    M_sym, K, N_sub = D_blocks.shape
    L_cp = 4
    N_blk = N_sub + L_cp
    Nt = W_modes.shape[1]
    c4 = CANDS4 / math.sqrt(2.0 * Nt)
    p1 = np.repeat(c4, 4); p2 = np.tile(c4, 4)
    c_reg = K * N_sub * sigma2_u_nom

    W_n = _scale_clutter_modes_by_inr(W_modes, sigma2_r_hat)
    lam_eff = float(lam_clut)

    X_cpi = np.zeros((Nt, M_sym * N_blk), dtype=np.complex128)
    for m_b in range(M_sym):
        Ht_b = H_u_taps[m_b]
        D_td = D_blocks[m_b]
        d_vec = D_td.reshape(-1)
        G_b, H_loc, idx_loc = _build_block_matrices(Ht_b, N_sub)
        w0 = _woodbury_wiener_init(G_b, d_vec, W_n=W_n if lam_eff > 0 else None, lam_clut=max(lam_eff, 0.2), alpha_reg=0.18)
        x_s0 = (np.where(np.real(w0) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(w0) >= 0, 1.0, -1.0)) / math.sqrt(2.0 * Nt)

        if mode == "lll_2opt":
            H_u_mean = np.sum(Ht_b[:, :, N_sub // 2, :], axis=1)
            r_w = W_n.shape[0] if lam_eff > 0 else 0
            M_aug = np.vstack([math.sqrt(max(lam_eff, 1.0)) * W_n, 0.65 * H_u_mean]) if lam_eff > 0 else (0.65 * H_u_mean)
            M_re = np.vstack([np.hstack([np.real(M_aug), -np.imag(M_aug)]), np.hstack([np.imag(M_aug), np.real(M_aug)])]) * (2.0 / math.sqrt(2.0 * Nt))
            B_tall = np.vstack([M_re, 0.25 * np.eye(2 * Nt)])
            B_red, Q_gs, Bn2 = lll_reduce_real(B_tall)
            U_tr = np.round(B_red[-2 * Nt:, :] / 0.25)
            off_v = M_re @ (0.5 * np.ones(2 * Nt))
            X_lll = np.zeros((Nt, N_sub), dtype=np.complex128)
            z_clut = np.zeros(r_w, dtype=np.float64)
            for n in range(N_sub):
                # Fixed exact row order [Re(clut), 0.65*Re(D), Im(clut), 0.65*Im(D), 0_{2Nt}] matching M_re!
                tgt_core = np.concatenate([z_clut, 0.65 * np.real(D_td[:, n]), z_clut, 0.65 * np.imag(D_td[:, n]), np.zeros(2 * Nt)])
                v = tgt_core + np.concatenate([off_v, 0.125 * np.ones(2 * Nt)])
                z_int = np.zeros(2 * Nt)
                for j in range(2 * Nt - 1, -1, -1):
                    cj = round(float(np.dot(v, Q_gs[:, j])) / max(Bn2[j], 1e-12))
                    z_int[j] = cj
                    v -= cj * B_red[:, j]
                b_bin = np.clip(np.round(U_tr @ z_int), 0.0, 1.0)
                s_pm = 2.0 * b_bin - 1.0
                X_lll[:, n] = (s_pm[:Nt] + 1j * s_pm[Nt:]) / math.sqrt(2.0 * Nt)
            starts = [X_lll.T.reshape(-1), x_s0]
        else:
            starts = [x_s0]
            for _ in range(n_starts - 1):
                wp = w0 + 0.50 * (rng.standard_normal(Nt * N_sub) + 1j * rng.standard_normal(Nt * N_sub)) / math.sqrt(2.0 * Nt)
                starts.append((np.where(np.real(wp) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(wp) >= 0, 1.0, -1.0)) / math.sqrt(2.0 * Nt))

        best_x, best_obj = None, 1e30
        if mode == "sa_3start":
            for xs in starts:
                X_m = xs.reshape(N_sub, Nt).T.copy()
                gx = G_b @ xs
                beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-9), 0.2)
                r_v = beta * gx - d_vec
                W_X = W_n @ X_m
                for step_i in range(2200):
                    temp = 0.25 * ((0.02 / 0.25) ** (step_i / 2200.0))
                    n = int(rng.integers(0, N_sub))
                    k_fl = int(rng.integers(2, 5))
                    ants = rng.choice(Nt, size=k_fl, replace=False)
                    new_vals = c4[rng.integers(0, 4, size=k_fl)]
                    diff_a = new_vals - X_m[ants, n]
                    hl = H_loc[n][:, ants] @ diff_a
                    r_loc_old = r_v[idx_loc[n]]
                    r_loc_new = r_loc_old + beta * hl
                    wc_old = W_X[:, n]
                    wc_new = wc_old + W_n[:, ants] @ diff_a
                    dE = (float(np.sum(np.abs(r_loc_new) ** 2) - np.sum(np.abs(r_loc_old) ** 2))
                          + lam_eff * float(np.sum(np.abs(wc_new) ** 2) - np.sum(np.abs(wc_old) ** 2)))
                    if dE <= 0.0 or rng.random() < math.exp(-dE / max(temp, 1e-6)):
                        X_m[ants, n] = new_vals; r_v[idx_loc[n]] = r_loc_new; gx[idx_loc[n]] += hl; W_X[:, n] = wc_new
                for _ in range(2):
                    beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-9), 0.2)
                    r_v = beta * gx - d_vec
                    for n in range(N_sub):
                        Hl = H_loc[n]; il = idx_loc[n]
                        for m1 in range(Nt):
                            r0 = r_v[il] - beta * Hl[:, m1] * X_m[m1, n]
                            wc0 = W_X[:, n] - W_n[:, m1] * X_m[m1, n]
                            eu = np.sum(np.abs(r0[:, None] + beta * Hl[:, m1:m1 + 1] * c4[None, :]) ** 2, axis=0)
                            ec = np.sum(np.abs(wc0[:, None] + W_n[:, m1:m1 + 1] * c4[None, :]) ** 2, axis=0)
                            ib = int(np.argmin(eu + lam_eff * ec))
                            if c4[ib] != X_m[m1, n]:
                                df = c4[ib] - X_m[m1, n]
                                X_m[m1, n] = c4[ib]; gx[il] += Hl[:, m1] * df; r_v[il] += beta * Hl[:, m1] * df; W_X[:, n] += W_n[:, m1] * df
                beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-9), 0.2)
                obj = float(np.sum(np.abs(beta * gx - d_vec) ** 2)) + c_reg * (beta ** 2) + lam_eff * float(np.sum(np.abs(W_X) ** 2))
                if obj < best_obj:
                    best_obj, best_x = obj, X_m
        else:
            for xs in starts:
                xv = xs.copy()
                gx = G_b @ xv
                for _ in range(2):
                    beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-9), 0.2)
                    r_v = beta * gx - d_vec
                    ch_sweep = 0
                    for n in range(N_sub):
                        bc = n * Nt
                        Hl = H_loc[n]; il = idx_loc[n]
                        xn = xv[bc:bc + Nt].copy()
                        r_loc = r_v[il].copy()
                        wx = W_n @ xn
                        Hl_m1 = Hl[:, M1_16]; Hl_m2 = Hl[:, M2_16]
                        Wn_m1 = W_n[:, M1_16]; Wn_m2 = W_n[:, M2_16]
                        dG_all = beta * (Hl_m1[:, :, None] * p1[None, None, :] + Hl_m2[:, :, None] * p2[None, None, :])
                        dW_all = Wn_m1[:, :, None] * p1[None, None, :] + Wn_m2[:, :, None] * p2[None, None, :]
                        for _ in range(8):
                            cur_obj_n = float(np.sum(np.abs(r_loc) ** 2)) + (lam_eff * float(np.sum(np.abs(wx) ** 2)) if lam_eff > 0 else 0.0)
                            r0 = r_loc[:, None] - beta * (Hl_m1 * xn[M1_16][None, :] + Hl_m2 * xn[M2_16][None, :])
                            tot = np.sum(np.abs(r0[:, :, None] + dG_all) ** 2, axis=0)
                            if lam_eff > 0:
                                hc0 = wx[:, None] - Wn_m1 * xn[M1_16][None, :] - Wn_m2 * xn[M2_16][None, :]
                                tot = tot + lam_eff * np.sum(np.abs(hc0[:, :, None] + dW_all) ** 2, axis=0)
                            fb = int(np.argmin(tot))
                            pi, si = fb // 16, fb % 16
                            if float(tot[pi, si]) < cur_obj_n - 1e-9:
                                m1, m2 = int(M1_16[pi]), int(M2_16[pi])
                                d1 = p1[si] - xn[m1]; d2 = p2[si] - xn[m2]
                                xn[m1] = p1[si]; xn[m2] = p2[si]
                                dg = Hl[:, m1] * d1 + Hl[:, m2] * d2
                                gx[il] += dg; r_loc += beta * dg; wx += W_n[:, m1] * d1 + W_n[:, m2] * d2
                                ch_sweep += 1
                            else:
                                break
                        r_v[il] = r_loc; xv[bc:bc + Nt] = xn
                    if ch_sweep == 0:
                        break
                beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-9), 0.2)
                X_m = xv.reshape(N_sub, Nt).T
                obj = float(np.sum(np.abs(beta * gx - d_vec) ** 2)) + c_reg * (beta ** 2) + lam_eff * float(np.sum(np.abs(W_n @ X_m) ** 2))
                if obj < best_obj:
                    best_obj, best_x = obj, X_m

        X_cpi[:, m_b * N_blk:(m_b + 1) * N_blk] = np.hstack([best_x[:, -L_cp:], best_x])
    return X_cpi, time.time() - t0


def _prox_l_inf_squared_real(v_real, gamma_eff):
    ab = np.abs(v_real)
    s_desc = np.sort(ab)[::-1]
    csum = np.cumsum(s_desc)
    idx = np.arange(1, len(s_desc) + 1, dtype=np.float64)
    taus = csum / (idx + 1.0 / max(2.0 * gamma_eff, 1e-9))
    valid = np.where(s_desc >= taus)[0]
    tau = float(taus[valid[-1]]) if len(valid) > 0 else 0.0
    return np.sign(v_real) * np.minimum(ab, tau)


def precoder_pub_squid_cpi(W_modes, sigma2_r_hat, H_u_taps, D_blocks, sigma2_u_nom, lam_clut=4.0, n_iter=28):
    """Published SQUID-OFDM (Jacobsson et al. 2018 Eq. 19 / Salman Jul 2026): per-sample l_inf^2 Parikh-Boyd Douglas-Rachford."""
    M_sym, K, N_sub = D_blocks.shape
    L_cp = 4
    N_blk = N_sub + L_cp
    Nt = W_modes.shape[1]
    W_n = _scale_clutter_modes_by_inr(W_modes, sigma2_r_hat)
    lam_eff = float(lam_clut)
    gamma_n = 2.0 * Nt * K * sigma2_u_nom
    rho = 0.50

    X_cpi = np.zeros((Nt, M_sym * N_blk), dtype=np.complex128)
    for m_b in range(M_sym):
        G_b, _, _ = _build_block_matrices(H_u_taps[m_b], N_sub)
        d_vec = 1.25 * D_blocks[m_b].reshape(-1)
        if lam_eff > 0:
            M_aug = np.vstack([G_b, math.sqrt(lam_eff) * np.kron(np.eye(N_sub), W_n)])
            d_aug = np.concatenate([d_vec, np.zeros(N_sub * W_n.shape[0], dtype=np.complex128)])
        else:
            M_aug, d_aug = G_b, d_vec
        Minv_mid = np.linalg.inv(np.eye(M_aug.shape[0]) + (2.0 / rho) * (M_aug @ M_aug.conj().T))
        MH_d = M_aug.conj().T @ d_aug

        z_aux = _woodbury_wiener_init(G_b, d_vec, W_n=W_n if lam_eff > 0 else None, lam_clut=lam_eff, alpha_reg=0.20)
        b_vec = z_aux.copy()
        for _ in range(n_iter):
            rhs = MH_d + 0.5 * rho * z_aux
            a_vec = (2.0 / rho) * rhs - ((2.0 / rho) ** 2) * (M_aug.conj().T @ (Minv_mid @ (M_aug @ rhs)))
            v_mat = (2.0 * a_vec - z_aux).reshape(N_sub, Nt)
            for n_s in range(N_sub):
                vn = np.concatenate([np.real(v_mat[n_s]), np.imag(v_mat[n_s])])
                bn = _prox_l_inf_squared_real(vn, gamma_n / rho)
                b_vec[n_s * Nt:(n_s + 1) * Nt] = bn[:Nt] + 1j * bn[Nt:]
            z_aux = z_aux + b_vec - a_vec

        X_td = b_vec.reshape(N_sub, Nt).T
        X_1b = (np.where(np.real(X_td) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(X_td) >= 0, 1.0, -1.0)) / math.sqrt(2.0 * Nt)
        X_cpi[:, m_b * N_blk:(m_b + 1) * N_blk] = np.hstack([X_1b[:, -L_cp:], X_1b])
    return X_cpi


def precoder_pub_sun26_admm_cpi(W_modes, sigma2_r_hat, H_u_taps, D_blocks, lam_clut=4.0, n_iter=22):
    """Published Dual 1-Bit Penalty-Ramped ADMM (Sun, Liu, Li & Liu IEEE TCOM 2026)."""
    M_sym, _, N_sub = D_blocks.shape
    L_cp = 4
    N_blk = N_sub + L_cp
    Nt = W_modes.shape[1]
    W_n = _scale_clutter_modes_by_inr(W_modes, sigma2_r_hat)
    lam_eff = float(lam_clut)
    amp = 1.0 / math.sqrt(2.0 * Nt)

    X_cpi = np.zeros((Nt, M_sym * N_blk), dtype=np.complex128)
    for m_b in range(M_sym):
        G_b, _, _ = _build_block_matrices(H_u_taps[m_b], N_sub)
        # Scale target constellation by coherent 16-antenna array gain (~2.0) matching blind receiver equalizer:
        d_vec = 2.0 * D_blocks[m_b].reshape(-1)
        if lam_eff > 0:
            M_aug = np.vstack([G_b, math.sqrt(lam_eff) * np.kron(np.eye(N_sub), W_n)])
            d_aug = np.concatenate([d_vec, np.zeros(N_sub * W_n.shape[0], dtype=np.complex128)])
        else:
            M_aug, d_aug = G_b, d_vec
        MMH = M_aug @ M_aug.conj().T
        MH_d = M_aug.conj().T @ d_aug

        z_vec = _woodbury_wiener_init(G_b, d_vec, W_n=W_n if lam_eff > 0 else None, lam_clut=lam_eff, alpha_reg=0.20)
        u_dual = np.zeros_like(z_vec)
        x_disc = amp * (np.where(np.real(z_vec) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(z_vec) >= 0, 1.0, -1.0))
        for it_i in range(n_iter):
            rho = 0.25 * (1.12 ** it_i)
            rhs = MH_d + 0.5 * rho * (x_disc - u_dual)
            z_vec = (2.0 / rho) * rhs - ((2.0 / rho) ** 2) * (M_aug.conj().T @ np.linalg.solve(np.eye(M_aug.shape[0]) + (2.0 / rho) * MMH, M_aug @ rhs))
            v_pr = z_vec + u_dual
            x_disc = amp * (np.where(np.real(v_pr) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(v_pr) >= 0, 1.0, -1.0))
            u_dual = u_dual + (z_vec - x_disc)
        X_1b = x_disc.reshape(N_sub, Nt).T
        X_cpi[:, m_b * N_blk:(m_b + 1) * N_blk] = np.hstack([X_1b[:, -L_cp:], X_1b])
    return X_cpi


def precoder_pub_wang26_mm_ilp_cpi(W_modes, sigma2_r_hat, H_u_taps, D_blocks, sigma2_u_nom, lam_clut=4.0, n_mm_sweeps=2):
    """Published Dual 1-Bit Majorization-Minimization + HiGHS Branch-and-Bound ILP (Wang, Li, Liao & Cheng IEEE TVT May 2026, Sec. IV-B Eqs. 27-31).
    Calls the EXACT SAME solve_wang26_qos_ilp_step() verified on Wang26 Fig. 3, and records mip_gap, hard feasibility, and fallback counts."""
    M_sym, K, N_sub = D_blocks.shape
    L_cp = 4
    N_blk = N_sub + L_cp
    Nt = W_modes.shape[1]
    c_reg = K * N_sub * sigma2_u_nom
    W_n = _scale_clutter_modes_by_inr(W_modes, sigma2_r_hat)
    lam_eff = float(lam_clut)
    HcH = W_n.conj().T @ W_n
    amp = 1.0 / math.sqrt(2.0 * Nt)
    tau_qam = 0.22  # 16-QAM safe-margin box half-width (< d_min/2 = 0.316, per Wang26 Sec. III-B footnote 2)

    X_cpi = np.zeros((Nt, M_sym * N_blk), dtype=np.complex128)
    gaps, hard_ok, fallbacks, tot_calls = [], 0, 0, 0

    for m_b in range(M_sym):
        G_b, H_loc, idx_loc = _build_block_matrices(H_u_taps[m_b], N_sub)
        d_vec = D_blocks[m_b].reshape(-1)
        w0 = _woodbury_wiener_init(G_b, d_vec, W_n=W_n if lam_eff > 0 else None, lam_clut=lam_eff, alpha_reg=0.18)
        x_cur = amp * (np.where(np.real(w0) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(w0) >= 0, 1.0, -1.0))
        gx = G_b @ x_cur
        beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-9), 0.20)

        for _ in range(n_mm_sweeps):
            for n_s in range(N_sub):
                cols_c = slice(n_s * Nt, (n_s + 1) * Nt)
                Hl = H_loc[n_s]; il = idx_loc[n_s]
                x_old = x_cur[cols_c]
                rhs_rem = d_vec[il] - beta * (gx[il] - Hl @ x_old)
                bHl = beta * Hl
                Gr = np.real(bHl); Gi = np.imag(bHl)
                M_f = np.vstack([np.hstack([Gr, -Gi]), np.hstack([Gi, Gr])])
                d_ri = np.concatenate([np.real(rhs_rem), np.imag(rhs_rem)])
                A_ineq = np.vstack([M_f, -M_f])
                lb_ineq = np.concatenate([d_ri - tau_qam, -d_ri - tau_qam])
                # Exact Wang26 Lemma 1 MM majorizer of lam_eff * ||W_n x||_2^2 + 0.5 * ||bHl x - rhs_rem||_2^2 on constant-modulus x:
                Q_tot = lam_eff * HcH + 0.5 * (bHl.conj().T @ bHl)
                ell_tot = float(np.linalg.norm(Q_tot, ord=2))
                w_lin = -2.0 * ((Q_tot - ell_tot * np.eye(Nt)) @ x_old) + (np.conj(bHl.T) @ rhs_rem)
                x_sol, gap_v, hard_ok_v, fb_v = solve_wang26_qos_ilp_step(
                    w_lin, A_ineq, lb_ineq, amp, allow_slack=True, time_limit=0.006, mip_rel_gap=0.01
                )
                tot_calls += 1
                if gap_v is not None:
                    gaps.append(gap_v)
                if hard_ok_v and (not fb_v):
                    hard_ok += 1
                if fb_v:
                    fallbacks += 1
                if x_sol is not None:
                    gx[il] += Hl @ (x_sol - x_old)
                    x_cur[cols_c] = x_sol
            beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-9), 0.20)

        X_1b = x_cur.reshape(N_sub, Nt).T
        X_cpi[:, m_b * N_blk:(m_b + 1) * N_blk] = np.hstack([X_1b[:, -L_cp:], X_1b])

    diag = {
        "hard_feasible_frac": round(hard_ok / float(max(tot_calls, 1)), 4),
        "mean_mip_gap": round(float(np.mean(gaps)), 5) if gaps else None,
        "p95_mip_gap": round(float(np.percentile(gaps, 95)), 5) if gaps else None,
        "fallback_count": int(fallbacks),
        "_raw_gaps": gaps,
        "_hard_ok": int(hard_ok),
        "_tot_calls": int(tot_calls),
    }
    return X_cpi, diag


def precoder_pub_liu24_phaserot_magiq_cpi(W_modes, sigma2_r_hat, H_hat_taps, H_u_taps, D_blocks, sigma2_u_nom, lam_clut=4.0):
    """Published Per-Antenna SI Minimization via Global Phase Rotation Init (Liu et al. SPL 2024 Eq. 10-11) + Zero-Side-Info 1-Opt Polish.
    Polishes directly toward UNROTATED D_blocks so the UE uses the exact same blind receiver with ZERO side-channel phase signaling!"""
    M_sym, K, N_sub = D_blocks.shape
    L_cp = 4
    N_blk = N_sub + L_cp
    L_c, _, Nt = H_hat_taps.shape
    c4 = CANDS4 / math.sqrt(2.0 * Nt)
    c_reg = K * N_sub * sigma2_u_nom
    W_n = _scale_clutter_modes_by_inr(W_modes, sigma2_r_hat)
    lam_eff = float(lam_clut)
    amp = 1.0 / math.sqrt(2.0 * Nt)
    phi_grid = np.linspace(-0.15 * math.pi, 0.15 * math.pi, 24)

    X_cpi = np.zeros((Nt, M_sym * N_blk), dtype=np.complex128)
    b_mats = [_build_block_matrices(H_u_taps[m_b], N_sub) for m_b in range(M_sym)]
    w0_blocks = [
        _woodbury_wiener_init(b_mats[m_b][0], D_blocks[m_b].reshape(-1), W_n=W_n if lam_eff > 0 else None, lam_clut=lam_eff, alpha_reg=0.18).reshape(N_sub, Nt).T
        for m_b in range(M_sym)
    ]

    for cw_i in range(M_sym // 2):
        best_pair_init, best_si = None, 1e30
        for phi in phi_grid:
            rot = complex(math.cos(-phi), math.sin(-phi))
            X_pair = []
            si_sum = 0.0
            for b_off in (0, 1):
                wr = w0_blocks[2 * cw_i + b_off] * rot
                Xq = amp * (np.where(np.real(wr) >= 0, 1.0, -1.0) + 1j * np.where(np.imag(wr) >= 0, 1.0, -1.0))
                X_ext = np.hstack([Xq[:, -L_cp:], Xq])
                C_blk = sum(H_hat_taps[l] @ X_ext[:, (L_cp - l):(L_cp - l + N_sub)] for l in range(L_c))
                si_sum += float(np.max(np.mean(np.abs(C_blk) ** 2, axis=1)))
                X_pair.append(Xq)
            if si_sum < best_si:
                best_si, best_pair_init = si_sum, X_pair

        # 4-pass 1-Opt polish directly toward unrotated D_blocks[m_b] (ZERO side-channel cw_rots transmitted to UE!):
        for b_off in (0, 1):
            m_b = 2 * cw_i + b_off
            G_b, H_loc, idx_loc = b_mats[m_b]
            d_vec = D_blocks[m_b].reshape(-1)
            X_m = best_pair_init[b_off].copy()
            gx = G_b @ X_m.T.reshape(-1)
            W_X = W_n @ X_m
            for _ in range(4):
                beta = max(float(np.real(np.vdot(gx, d_vec))) / (float(np.sum(np.abs(gx) ** 2)) + c_reg + 1e-9), 0.2)
                r_v = beta * gx - d_vec
                for n in range(N_sub):
                    Hl = H_loc[n]; il = idx_loc[n]
                    for m1 in range(Nt):
                        r0 = r_v[il] - beta * Hl[:, m1] * X_m[m1, n]
                        wc0 = W_X[:, n] - W_n[:, m1] * X_m[m1, n]
                        eu = np.sum(np.abs(r0[:, None] + beta * Hl[:, m1:m1 + 1] * c4[None, :]) ** 2, axis=0)
                        ec = np.sum(np.abs(wc0[:, None] + W_n[:, m1:m1 + 1] * c4[None, :]) ** 2, axis=0)
                        ib = int(np.argmin(eu + lam_eff * ec))
                        if c4[ib] != X_m[m1, n]:
                            df = c4[ib] - X_m[m1, n]
                            X_m[m1, n] = c4[ib]; gx[il] += Hl[:, m1] * df; r_v[il] += beta * Hl[:, m1] * df; W_X[:, n] += W_n[:, m1] * df
            X_cpi[:, m_b * N_blk:(m_b + 1) * N_blk] = np.hstack([X_m[:, -L_cp:], X_m])
    return X_cpi


def eval_comm_cpi(H_u_taps, X_cpi, U_rx, info_bits, W_comm_272, sigma2_u_nom):
    """Strictly causal continuous linear convolution across all M_sym=4 blocks (t_abs >= l guard prevents negative-index wrap-around!),
    using physical sample-timestamp-aligned W_comm_272[:, t_start : t_start + N_sub] and zero side-channel UE blind equalization."""
    M_sym, K, L_u, N_sub, _ = H_u_taps.shape
    L_cp = 4
    N_blk = N_sub + L_cp
    assert W_comm_272.shape == (K, M_sym * N_blk)
    Z_collect = np.zeros((K, M_sym * N_sub), dtype=np.complex128)
    for m_b in range(M_sym):
        Y_b = np.zeros((K, N_sub), dtype=np.complex128)
        t_start = m_b * N_blk + L_cp
        for n in range(N_sub):
            t_abs = t_start + n
            for l in range(L_u):
                if t_abs >= l:
                    Y_b[:, n] += H_u_taps[m_b, :, l, n, :] @ X_cpi[:, t_abs - l]
        Y_b += W_comm_272[:, t_start:t_start + N_sub]
        Z_collect[:, m_b * N_sub:(m_b + 1) * N_sub] = (U_rx @ Y_b.T).T

    errs, tot = 0, 0
    for k in range(K):
        for cw_i in range(M_sym // 2):
            zk = Z_collect[k, cw_i * 128:(cw_i + 1) * 128]
            M2 = float(np.mean(np.abs(zk) ** 2))
            M4 = float(np.mean(np.abs(zk) ** 4))
            a_abs = max((max(2.0 * (M2 ** 2) - M4, 1e-6) / 0.68) ** 0.25, 0.08)
            z_eq = zk / a_abs
            nu_e = max((M2 - (a_abs ** 2)) / (a_abs ** 2), sigma2_u_nom / (a_abs ** 2), 1e-3)
            bh, ok = decode_ldpc_ms(demod_16qam_llr(z_eq, np.full(128, nu_e)))
            tot += 1
            if (not ok) or np.any(bh != info_bits[k, cw_i]):
                errs += 1
    return errs / float(tot)


def simulate_radar_cpi(Hc_taps_true, X_cpi, ar_t, at_t_phys, g_tgt, dop_t, tgt_del, W_r):
    L_c, Nr, _ = Hc_taps_true.shape
    T_tot = X_cpi.shape[1]
    C_rx = np.zeros((Nr, T_tot), dtype=np.complex128)
    for l in range(L_c):
        if l == 0:
            C_rx += Hc_taps_true[0] @ X_cpi
        else:
            C_rx[:, l:] += Hc_taps_true[l] @ X_cpi[:, :-l]
    Echo = np.zeros((Nr, T_tot), dtype=np.complex128)
    if g_tgt != 0.0:
        x_del = X_cpi[:, :-tgt_del]
        Echo[:, tgt_del:] = np.outer(ar_t, (g_tgt * dop_t[tgt_del:]) * (at_t_phys @ x_del))
    return C_rx + Echo + W_r, C_rx


def blind_probit_eca_detector(Y_raw, H_hat_taps, X_cpi, b_adc, sigma2_r_hat, vmax_cpi_locked, cand_delays, nu_grid, ang_grid):
    """100% Unified, Zero-Truth-Leak Blind Multi-Range-Gate In-Frame Probit-ECA Detector.
    - Uses ONLY causally estimated sigma2_r_hat and pre-CPI locked vmax_cpi_locked (NEVER reads Y_raw RMS!).
    - Runs IDENTICAL code path on clean and cluttered channels (NO is_clut_free branch!)."""
    L_c, Nr, Nt = H_hat_taps.shape
    T_tot = X_cpi.shape[1]
    idx_obs = np.arange(8, T_tot)
    T_obs = len(idx_obs)
    Y_obs = Y_raw[:, idx_obs]
    Phi_lags = [X_cpi[:, idx_obs - l] for l in range(L_c)]
    Phi_clut = np.vstack(Phi_lags)
    std_1d = math.sqrt(max(float(sigma2_r_hat), 1e-6) / 2.0)

    if b_adc == 1:
        Yq_1b = np.where(np.real(Y_obs) >= 0.0, 1.0, -1.0) + 1j * np.where(np.imag(Y_obs) >= 0.0, 1.0, -1.0)
        X_cpi_sub = X_cpi[:, (8 - (L_c - 1)):T_tot]
        H_eca = fit_1bit_probit_clutter(Yq_1b, X_cpi_sub, L_c=L_c, sigma2_r_hat=sigma2_r_hat, H_init=H_hat_taps, n_newton=6, prior_l2=0.25)
        C_est = sum(H_eca[l] @ Phi_lags[l] for l in range(L_c))

        def _s1(yr, mr):
            s = np.where(yr >= 0.0, 1.0, -1.0)
            z = np.clip(s * mr / std_1d, -22.0, 22.0)
            return (s / std_1d) * np.exp(np.clip(-0.5 * (z ** 2) - 0.5 * math.log(2.0 * math.pi) - log_ndtr(z), -38.0, 38.0))

        G_sc = _s1(np.real(Y_obs), np.real(C_est)) + 1j * _s1(np.imag(Y_obs), np.imag(C_est))
    else:
        # Strictly causal pre-CPI locked vmax_cpi_locked (zero look-back or target echo contamination!):
        vmax_2b = vmax_cpi_locked
        delta = 2.0 * vmax_2b / 4.0
        yR = np.clip(np.floor(np.real(Y_obs) / delta) + 2, 0, 3)
        yI = np.clip(np.floor(np.imag(Y_obs) / delta) + 2, 0, 3)
        raw_loR = (yR - 2) * delta
        raw_loI = (yI - 2) * delta
        loR = np.where(yR == 0, -1e6 * vmax_2b, raw_loR)
        hiR = np.where(yR == 3,  1e6 * vmax_2b, raw_loR + delta)
        loI = np.where(yI == 0, -1e6 * vmax_2b, raw_loI)
        hiI = np.where(yI == 3,  1e6 * vmax_2b, raw_loI + delta)

        def _sb(lo, hi, mr):
            a = (lo - mr) / std_1d; b = (hi - mr) / std_1d
            fl = (a + b) > 0
            a2 = np.where(fl, -b, a); b2 = np.where(fl, -a, b)
            la = log_ndtr(a2); lb = log_ndtr(b2)
            lp = lb + np.log(-np.expm1(np.minimum(la - lb, -1e-15)))
            ra = np.exp(np.clip(-0.5 * (a2 ** 2) - 0.5 * math.log(2.0 * math.pi) - lp, -38.0, 38.0))
            rb = np.exp(np.clip(-0.5 * (b2 ** 2) - 0.5 * math.log(2.0 * math.pi) - lp, -38.0, 38.0))
            return np.where(fl, -1.0, 1.0) * (ra - rb) / std_1d

        H_eca = H_hat_taps.copy()
        P_pinv = Phi_clut.conj().T @ np.linalg.pinv(Phi_clut @ Phi_clut.conj().T + 1e-2 * np.eye(Phi_clut.shape[0]))
        for _ in range(5):
            C_cur = sum(H_eca[l] @ Phi_lags[l] for l in range(L_c))
            G_cur = _sb(loR, hiR, np.real(C_cur)) + 1j * _sb(loI, hiI, np.imag(C_cur))
            f_row = np.maximum(np.mean(np.abs(G_cur) ** 2, axis=1, keepdims=True) * 0.5, 0.05)
            dH_st = (G_cur / f_row) @ P_pinv * 0.45
            H_eca += dH_st.reshape(Nr, L_c, Nt).transpose(1, 0, 2)
        C_est = sum(H_eca[l] @ Phi_lags[l] for l in range(L_c))
        G_sc = _sb(loR, hiR, np.real(C_est)) + 1j * _sb(loI, hiI, np.imag(C_est))

    P_inv = np.linalg.pinv(Phi_clut @ Phi_clut.conj().T + 1e-6 * np.eye(Phi_clut.shape[0]))
    G_eca = G_sc - (G_sc @ Phi_clut.conj().T) @ (P_inv @ Phi_clut)
    F_norm = float(np.mean(np.abs(G_eca) ** 2)) * Nr * T_obs + 1e-9

    t_idx = np.arange(T_obs, dtype=np.float64)
    D_mat = np.exp(-1j * 2.0 * math.pi * nu_grid[:, None] * (t_idx[None, :] / T_tot))
    A_rx = ula_steer(Nr, ang_grid) * math.sqrt(Nr)
    A_tx = ula_steer(Nt, ang_grid) * math.sqrt(Nt)

    best_glrt = 0.0
    Arx_G = A_rx.conj().T @ G_eca
    for d_cand in cand_delays:
        S_echo = A_tx.T @ X_cpi[:, idx_obs - d_cand]
        sn2 = np.sum(np.abs(S_echo) ** 2, axis=1) + 1e-9
        Z_p = Arx_G * np.conj(S_echo)
        spec = np.abs(D_mat @ Z_p.T) ** 2
        val = float(np.max(np.max(spec, axis=0) / (F_norm * sn2)))
        if val > best_glrt:
            best_glrt = val
    return best_glrt


def simulate_causal_tdd_srs_csi(u_params, M_sym, K, L_u, N_sub, L_cp, Nt, snr_srs_db, rng_srs):
    """Simulate 2 noisy EXACT-orthogonal CAZAC-spectrum uplink SRS pilot blocks at m_srs = -2, -1 (t < 0, strictly causal before CPI),
    estimate multipath taps via LS (Psi^H Psi == N_sub * I), extract inter-block Doppler slope with Dirichlet droop compensation, and extrapolate to m_b=0..3."""
    T_tot = M_sym * (N_sub + L_cp)
    pilots, Psi = _build_orthogonal_srs_pilots(N_sub, K, L_u)
    sigma2_srs = 10.0 ** (-float(snr_srs_db) / 10.0)

    H_srs_est, t_mids = [], []
    for m_srs in (-2, -1):
        t_vec = m_srs * (N_sub + L_cp) + L_cp + np.arange(N_sub, dtype=np.float64)
        t_mids.append(float(np.mean(t_vec)))
        Y_srs = np.zeros((Nt, N_sub), dtype=np.complex128)
        for k in range(K):
            angs, nus, gs = u_params[k]
            s_ext = np.concatenate([pilots[k][-L_cp:], pilots[k]])
            for n in range(N_sub):
                for l in range(L_u):
                    a_p = ula_steer(Nt, [angs[l]])[:, 0] * math.sqrt(Nt)
                    Y_srs[:, n] += (gs[l] * np.exp(1j * 2.0 * math.pi * nus[l] * (t_vec[n] / T_tot)) * a_p) * s_ext[L_cp + n - l]
        Y_srs += (rng_srs.standard_normal((Nt, N_sub)) + 1j * rng_srs.standard_normal((Nt, N_sub))) * math.sqrt(sigma2_srs / 2.0)
        H_srs_est.append(np.linalg.lstsq(Psi, Y_srs.T, rcond=None)[0].reshape(K, L_u, Nt))

    H_u_hat = np.zeros((M_sym, K, L_u, N_sub, Nt), dtype=np.complex128)
    dt_blk = t_mids[1] - t_mids[0]
    for k in range(K):
        for l in range(L_u):
            h_m2, h_m1 = H_srs_est[0][k, l], H_srs_est[1][k, l]
            omega_hat = math.atan2(float(np.imag(np.vdot(h_m2, h_m1))), float(np.real(np.vdot(h_m2, h_m1)))) / dt_blk
            half_w = 0.5 * omega_hat
            droop = (math.sin(N_sub * half_w) / (N_sub * math.sin(half_w))) if abs(half_w) > 1e-7 else 1.0
            h_mid_comp = h_m1 / max(droop, 0.4)
            for m_b in range(M_sym):
                t_vec = m_b * (N_sub + L_cp) + L_cp + np.arange(N_sub, dtype=np.float64)
                H_u_hat[m_b, k, l, :, :] = np.exp(1j * omega_hat * (t_vec - t_mids[1]))[:, None] * h_mid_comp[None, :]
    return H_u_hat


def build_tdm_silent_win_cpi(H_u_tx, H_u_true, wf_name, info_bits, W_comm_272, sigma2_u_nom, rng_tdm):
    """Energy- & Payload-Equalized Pulsed/TDM Silent-Window System Baseline (272 samples, 272.0 exact CPI energy, 512 info bits/user):
    Each of M_sym=4 blocks (68 samples):
      - [0..11]  (12 samples): 1-bit constant-modulus radar pulse scaled to total pulse energy 20.0 (power 20/12 per sample);
      - [12..19] (8 samples):  TX silent (0.0); 3-tap clutter dies out by sample 13, leaving [14..19] clutter-free for d_tgt in {3..6};
      - [20..67] (48 samples = 4 CP + 44 data): 1-bit DAC 2-Opt (lam=0) carrying 2 rate-1/2 LDPC codewords/user via Gray 64-QAM (48.0 energy).
    Total CPI energy = 4 * (20.0 + 0.0 + 48.0) = 272.0 EXACT."""
    t0 = time.time()
    M_sym, K, L_u, _, Nt = H_u_tx.shape
    N_blk = 68
    N_tdm = 44
    L_cp = 4
    c4 = CANDS4 / math.sqrt(2.0 * Nt)

    if wf_name == "OFDM":
        U_tdm = np.fft.fft(np.eye(N_tdm), norm="ortho")
    else:
        n = np.arange(N_tdm, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (3.0 / (2.0 * N_tdm)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_tdm)) * (n ** 2))
        U_tdm = (L2[:, None] * np.fft.fft(np.eye(N_tdm), norm="ortho")) * L1[None, :]

    # Map 2 x 512 LDPC coded bits -> 2 x 86 = 172 Gray 64-QAM symbols + 4 zero symbols = 176 = 4 * 44 symbols:
    D_tdm = np.zeros((M_sym, K, N_tdm), dtype=np.complex128)
    for k in range(K):
        s_all = []
        for cw_i in range(M_sym // 2):
            cw512 = encode_ldpc_sys(info_bits[k, cw_i])
            s86 = mod_64qam(np.concatenate([cw512, np.zeros(4, dtype=np.uint8)]))
            s_all.append(s86)
        s176 = np.concatenate([s_all[0], s_all[1], np.zeros(4, dtype=np.complex128)])
        for m_b in range(M_sym):
            D_tdm[m_b, k] = s176[m_b * N_tdm:(m_b + 1) * N_tdm] @ np.conj(U_tdm)

    # Precode the 4 x 44 communication data symbols with 2-start Steepest 2-Opt (lam_clut = 0, unit power 1.0/sample):
    H_tx_sub = H_u_tx[:, :, :, 20:20 + N_tdm, :]
    X_comm_48, _ = precoder_discrete_steelman_cpi(
        np.zeros((1, Nt), dtype=np.complex128), 1.0, H_tx_sub, D_tdm, sigma2_u_nom, 0.0, rng_tdm, mode="2opt", n_starts=2
    )

    # Assemble full 272-sample CPI with 12-sample radar pulse (energy 20.0) + 8-sample silent window (energy 0.0) + 48-sample comm (energy 48.0):
    X_tdm = np.zeros((Nt, M_sym * N_blk), dtype=np.complex128)
    rng_pls = np.random.default_rng(777)
    pulse_scale = math.sqrt(20.0 / 12.0)
    for m_b in range(M_sym):
        X_pls = pulse_scale * c4[rng_pls.integers(0, 4, size=(Nt, 12))]
        X_tdm[:, m_b * N_blk:m_b * N_blk + 12] = X_pls
        # [12..19] strictly zero!
        X_tdm[:, m_b * N_blk + 20:(m_b + 1) * N_blk] = X_comm_48[:, m_b * (N_tdm + L_cp):(m_b + 1) * (N_tdm + L_cp)]

    # Evaluate true causal continuous linear-convolution 64-QAM LDPC FER on H_u_true with exact timestamp-aligned W_comm_272[:, t_start:t_start+N_tdm]:
    Z_col = np.zeros((K, M_sym * N_tdm), dtype=np.complex128)
    for m_b in range(M_sym):
        Y_b = np.zeros((K, N_tdm), dtype=np.complex128)
        t_start = m_b * N_blk + 20 + L_cp
        for n in range(N_tdm):
            t_abs = t_start + n
            for l in range(L_u):
                if t_abs >= l:
                    Y_b[:, n] += H_u_true[m_b, :, l, 20 + n, :] @ X_tdm[:, t_abs - l]
        Y_b += W_comm_272[:, t_start:t_start + N_tdm]
        Z_col[:, m_b * N_tdm:(m_b + 1) * N_tdm] = (U_tdm @ Y_b.T).T

    errs, tot = 0, 0
    for k in range(K):
        for cw_i in range(M_sym // 2):
            zk = Z_col[k, cw_i * 86:(cw_i + 1) * 86]
            M2 = float(np.mean(np.abs(zk) ** 2))
            M4 = float(np.mean(np.abs(zk) ** 4))
            # Unit-energy 64-QAM fourth moment E[|s|^4] = 1.38095 => 2*M2^2 - M4 = 0.61905 * a^4:
            a_abs = max((max(2.0 * (M2 ** 2) - M4, 1e-6) / 0.61905) ** 0.25, 0.08)
            z_eq = zk / a_abs
            nu_e = max((M2 - (a_abs ** 2)) / (a_abs ** 2), sigma2_u_nom / (a_abs ** 2), 1e-3)
            llr512 = demod_64qam_llr(z_eq, np.full(86, nu_e))[:512]
            bh, ok = decode_ldpc_ms(llr512)
            tot += 1
            if (not ok) or np.any(bh != info_bits[k, cw_i]):
                errs += 1
    return X_tdm, errs / float(tot), time.time() - t0


def tdm_silent_win_detector(Y_raw, X_tdm, b_adc, sigma2_r_hat, vmax_ora, cand_delays, nu_grid, ang_grid):
    """Dedicated Silent-Window Quantized Rao Matched Filter over clutter-free indices [14..19] of each 68-sample block."""
    Nr = Y_raw.shape[0]
    Nt = X_tdm.shape[0]
    T_tot = X_tdm.shape[1]
    idx_sil = np.concatenate([np.arange(m_b * 68 + 14, m_b * 68 + 20) for m_b in range(4)])
    Y_sil = Y_raw[:, idx_sil]
    std_1d = math.sqrt(max(float(sigma2_r_hat), 1e-6) / 2.0)

    if b_adc == 1:
        G_sil = (np.where(np.real(Y_sil) >= 0.0, 1.0, -1.0) + 1j * np.where(np.imag(Y_sil) >= 0.0, 1.0, -1.0)) * (math.sqrt(2.0 / math.pi) / std_1d)
    else:
        delta = 2.0 * vmax_ora / 4.0
        yR = np.clip(np.floor(np.real(Y_sil) / delta) + 2, 0, 3)
        yI = np.clip(np.floor(np.imag(Y_sil) / delta) + 2, 0, 3)
        G_sil = (((yR - 2) + 0.5) * delta + 1j * (((yI - 2) + 0.5) * delta)) / max(float(sigma2_r_hat), 1e-6)

    F_norm = float(np.mean(np.abs(G_sil) ** 2)) * Nr * len(idx_sil) + 1e-9
    D_mat = np.exp(-1j * 2.0 * math.pi * nu_grid[:, None] * (idx_sil[None, :] / float(T_tot)))
    A_rx = ula_steer(Nr, ang_grid) * math.sqrt(Nr)
    A_tx = ula_steer(Nt, ang_grid) * math.sqrt(Nt)
    Arx_G = A_rx.conj().T @ G_sil
    best_glrt = 0.0
    for d_cand in cand_delays:
        S_echo = A_tx.T @ X_tdm[:, idx_sil - d_cand]
        sn2 = np.sum(np.abs(S_echo) ** 2, axis=1) + 1e-9
        Z_p = Arx_G * np.conj(S_echo)
        spec = np.abs(D_mat @ Z_p.T) ** 2
        val = float(np.max(np.max(spec, axis=0) / (F_norm * sn2)))
        if val > best_glrt:
            best_glrt = val
    return best_glrt


def run_scene_k02(args):
    split_id, regime_id, role_id, scene_id, b_adc, wf_name, cnr_db, diffuse_rank8, srs_snr_db, include_tdm, snr_list = args
    rng_env = make_rng(split_id, regime_id, role_id, scene_id, substream_id=1)
    Nt, Nr, L_c, K, M_sym, N_sub, L_cp, L_u = 16, 8, 3, 2, 4, 64, 4, 3
    T_tot = M_sym * (N_sub + L_cp)
    sigma2_r_true = 1.0
    snr_comm_db = 17.5
    sigma2_u_true = 10.0 ** (-snr_comm_db / 10.0)

    if wf_name == "OFDM":
        U_rx = np.fft.fft(np.eye(N_sub), norm="ortho")
    else:
        n = np.arange(N_sub, dtype=np.float64)
        L1 = np.exp(-1j * 2.0 * math.pi * (3.0 / (2.0 * N_sub)) * (n ** 2))
        L2 = np.exp(-1j * 2.0 * math.pi * (1.0 / (2.0 * math.pi * N_sub)) * (n ** 2))
        U_rx = (L2[:, None] * np.fft.fft(np.eye(N_sub), norm="ortho")) * L1[None, :]

    Hc_true = np.zeros((L_c, Nr, Nt), dtype=np.complex128) if cnr_db is None else generate_physical_clutter(Nr, Nt, L_c, float(cnr_db), rng_env, diffuse_rank8=diffuse_rank8)

    u_params = []
    H_u_true = np.zeros((M_sym, K, L_u, N_sub, Nt), dtype=np.complex128)
    for k in range(K):
        angs = rng_env.uniform(-0.85, 0.85, size=L_u)
        nus = rng_env.uniform(-1.1, 1.1, size=L_u)
        gs = (rng_env.standard_normal(L_u) + 1j * rng_env.standard_normal(L_u)) / math.sqrt(2.0) * np.sqrt([0.60, 0.25, 0.15])
        u_params.append((angs, nus, gs))
        for m_b in range(M_sym):
            t_vec = m_b * (N_sub + L_cp) + L_cp + np.arange(N_sub, dtype=np.float64)
            for l in range(L_u):
                a_p = ula_steer(Nt, [angs[l]])[:, 0] * math.sqrt(Nt)
                dop = gs[l] * np.exp(1j * 2.0 * math.pi * nus[l] * (t_vec / T_tot))
                H_u_true[m_b, k, l, :, :] = dop[:, None] * a_p[None, :]

    # Strictly causal TDD uplink SRS pilot estimation in ALL Clean and Primary regimes (srs_snr_db=22.0);
    # srs_snr_db=None is used ONLY in the SCOPE_READOUTS known-CSI reference slice!
    if srs_snr_db is not None:
        rng_ucsi = make_rng(split_id, regime_id, role_id, scene_id, substream_id=2)
        H_u_tx = simulate_causal_tdd_srs_csi(u_params, M_sym, K, L_u, N_sub, L_cp, Nt, float(srs_snr_db), rng_ucsi)
        srs_nmse_db = 10.0 * math.log10(max(float(np.sum(np.abs(H_u_true - H_u_tx) ** 2) / np.sum(np.abs(H_u_true) ** 2)), 1e-12))
    else:
        H_u_tx = H_u_true
        srs_nmse_db = None

    info_bits = rng_env.integers(0, 2, size=(K, M_sym // 2, 256), dtype=np.uint8)
    D_blocks = np.zeros((M_sym, K, N_sub), dtype=np.complex128)
    for k in range(K):
        for cw_i in range(M_sym // 2):
            syms128 = mod_16qam(encode_ldpc_sys(info_bits[k, cw_i]))
            D_blocks[2 * cw_i, k] = syms128[:64] @ np.conj(U_rx)
            D_blocks[2 * cw_i + 1, k] = syms128[64:] @ np.conj(U_rx)

    cand_delays = [3, 4, 5, 6]
    tgt_del = int(rng_env.choice(cand_delays))
    tgt_ang = float(rng_env.uniform(-0.75, 0.75))
    tgt_nu = float(rng_env.choice([-1.0, 1.0]) * rng_env.uniform(1.0, 2.2))  # 37.8..83.2 m/s at fc=28GHz, B=1.92MHz!
    g_unit = (rng_env.standard_normal() + 1j * rng_env.standard_normal()) / math.sqrt(2.0)
    ar_t = ula_steer(Nr, [tgt_ang])[:, 0] * math.sqrt(Nr)
    at_t_phys = ula_steer(Nt, [tgt_ang])[:, 0] * math.sqrt(Nt)
    dop_t = np.exp(1j * 2.0 * math.pi * tgt_nu * (np.arange(T_tot, dtype=np.float64) / T_tot))

    nu_grid = np.linspace(-2.8, 2.8, 29); nu_grid = nu_grid[np.abs(nu_grid) >= 0.75]
    ang_grid = np.linspace(-0.85, 0.85, 21)

    if b_adc == 1:
        # Zero-threshold 1-bit comparator has no analog power meter; Probit MAP & score detector are strictly scale-invariant
        # and estimate dimensionless H_c / sigma_r in canonical unit-noise units (sigma2_r_hat = 1.0, ZERO pre-ADC samples read!):
        sigma2_r_hat = 1.0
        vmax_ora = None
    else:
        # 2-bit ADC uses its existing front-end analog RMS AGC circuit on 32 TX-silent samples to causally calibrate sigma2_r_hat:
        rng_ncal = make_rng(split_id, regime_id, role_id, scene_id, substream_id=9)
        W_noise_32 = (rng_ncal.standard_normal((Nr, 32)) + 1j * rng_ncal.standard_normal((Nr, 32))) * math.sqrt(sigma2_r_true / 2.0)
        sigma2_r_hat = float(np.mean(np.abs(W_noise_32) ** 2))
        vmax_ora = np.full((Nr, 1), 2.15 * math.sqrt(sigma2_r_hat / 2.0))

    # Sample-aligned 240-sample calibration receiver thermal noise shared identically by ZoomCal and 1StageCal:
    rng_wcal = make_rng(split_id, regime_id, role_id, scene_id, substream_id=10)
    W_cal_240 = (rng_wcal.standard_normal((Nr, 240)) + 1j * rng_wcal.standard_normal((Nr, 240))) * math.sqrt(sigma2_r_true / 2.0)

    H_zoom, vmax_zoom = causal_calibrate_clutter(
        Hc_true, b_adc, sigma2_r_hat, W_cal_240, make_rng(split_id, regime_id, role_id, scene_id, 11), three_stage_zoom=True
    )
    H_1st, vmax_1st = causal_calibrate_clutter(
        Hc_true, b_adc, sigma2_r_hat, W_cal_240, make_rng(split_id, regime_id, role_id, scene_id, 12), three_stage_zoom=False
    )

    if cnr_db is None:
        cal_nmse_zoom_db, cal_nmse_1st_db = None, None
    else:
        v_tr = Hc_true.reshape(-1); v_z = H_zoom.reshape(-1); v_1 = H_1st.reshape(-1)
        sc_z = np.vdot(v_z, v_tr) / max(float(np.real(np.vdot(v_z, v_z))), 1e-12)
        sc_1 = np.vdot(v_1, v_tr) / max(float(np.real(np.vdot(v_1, v_1))), 1e-12)
        cal_nmse_zoom_db = 10.0 * math.log10(max(float(np.linalg.norm(v_tr - sc_z * v_z) ** 2 / np.linalg.norm(v_tr) ** 2), 1e-12))
        cal_nmse_1st_db = 10.0 * math.log10(max(float(np.linalg.norm(v_tr - sc_1 * v_1) ** 2 / np.linalg.norm(v_tr) ** 2), 1e-12))

    W_true = extract_weighted_tx_clutter_modes(Hc_true, max_modes=4)
    W_zoom = extract_weighted_tx_clutter_modes(H_zoom, max_modes=4)
    W_1st = extract_weighted_tx_clutter_modes(H_1st, max_modes=4)
    M_POOL = 36864
    N_CAND_BUDGET = 1048576

    # UNMODIFIED algorithms executed identically on clean AND cluttered channels (EXACT 1,048,576 distance/candidate evaluation parity!):
    X_pool_z, c_pz, t_tree, n_eval_mitm = build_mitm_pool_weighted(W_zoom, M_pool=M_POOL, k_nn=2, allow_zero_shortcut=False)
    X_prop, t_prop_solve = precoder_mitm_magiq_cpi(X_pool_z, c_pz, W_zoom, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, lam_c_rel=0.0005, n_sweeps=3)

    X_pool_tr, c_ptr, _, n_eval_true = build_mitm_pool_weighted(W_true, M_pool=M_POOL, k_nn=2, allow_zero_shortcut=True)
    X_truecal, _ = precoder_mitm_magiq_cpi(X_pool_tr, c_ptr, W_true, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, lam_c_rel=0.0005, n_sweeps=3)

    X_pool_1, c_p1, _, n_eval_1st = build_mitm_pool_weighted(W_1st, M_pool=M_POOL, k_nn=2, allow_zero_shortcut=False)
    X_abl_1st, _ = precoder_mitm_magiq_cpi(X_pool_1, c_p1, W_1st, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, lam_c_rel=0.0005, n_sweeps=3)

    X_pool_rnd, c_prnd, n_eval_rand = build_dedup_random_null_pool(W_zoom, make_rng(split_id, regime_id, role_id, scene_id, 21), n_unique_eval=N_CAND_BUDGET, M_pool=M_POOL)
    assert n_eval_mitm == n_eval_1st == n_eval_rand == N_CAND_BUDGET, f"Codebook budget mismatch: {n_eval_mitm}, {n_eval_1st}, {n_eval_rand}"
    X_abl_rand, _ = precoder_mitm_magiq_cpi(X_pool_rnd, c_prnd, W_zoom, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, lam_c_rel=0.0005, n_sweeps=3)

    # End-to-End 2-Opt across full 5-point interior-bracketed R1 grid {0.5, 2.0, 6.0, 18.0, 50.0}:
    e2e_2opt = {}
    t_2opt = 0.0
    for j_l, lam_v in enumerate((0.5, 2.0, 6.0, 18.0, 50.0)):
        Xw, tw = precoder_discrete_steelman_cpi(W_1st, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, lam_v, make_rng(split_id, regime_id, role_id, scene_id, 30 + j_l), mode="2opt", n_starts=2)
        e2e_2opt[lam_v] = Xw
        t_2opt = tw
    X_e2e_lll, _ = precoder_discrete_steelman_cpi(W_1st, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, 4.0, make_rng(split_id, regime_id, role_id, scene_id, 38), mode="lll_2opt", n_starts=2)
    X_e2e_sa, _ = precoder_discrete_steelman_cpi(W_1st, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, 4.0, make_rng(split_id, regime_id, role_id, scene_id, 39), mode="sa_3start", n_starts=2)

    # ZoomCal-Gifted Discrete Steelmen across R1 grid {2.0, 6.0, 18.0} + LLL+Babai:
    zg_2opt = {}
    for j_l, lam_v in enumerate((2.0, 6.0, 18.0)):
        zg_2opt[lam_v], _ = precoder_discrete_steelman_cpi(W_zoom, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, lam_v, make_rng(split_id, regime_id, role_id, scene_id, 40 + j_l), mode="2opt", n_starts=2)
    X_zg_lll, _ = precoder_discrete_steelman_cpi(W_zoom, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, 4.0, make_rng(split_id, regime_id, role_id, scene_id, 48), mode="lll_2opt", n_starts=2)

    # Separate Published Baselines across R1 grids {1.5, 8.0}:
    pub_arms = []
    solver_diags = {}
    for lam_p in (1.5, 8.0):
        pub_arms.append((f"Pub_Sun26_ADMM_lam{lam_p}", precoder_pub_sun26_admm_cpi(W_1st, sigma2_r_hat, H_u_tx, D_blocks, lam_clut=lam_p, n_iter=20)))
        Xw_ilp, w_diag = precoder_pub_wang26_mm_ilp_cpi(W_1st, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, lam_clut=lam_p, n_mm_sweeps=2)
        pub_arms.append((f"Pub_Wang26_MM_ILP_lam{lam_p}", Xw_ilp))
        solver_diags[f"Pub_Wang26_MM_ILP_lam{lam_p}"] = w_diag
        pub_arms.append((f"Pub_SQUID_OFDM_lam{lam_p}", precoder_pub_squid_cpi(W_1st, sigma2_r_hat, H_u_tx, D_blocks, sigma2_u_true, lam_clut=lam_p, n_iter=28)))
    X_pub_liu24 = precoder_pub_liu24_phaserot_magiq_cpi(W_1st, sigma2_r_hat, H_1st, H_u_tx, D_blocks, sigma2_u_true, lam_clut=4.0)
    pub_arms.append(("Pub_Liu24_PhaseRot_MAGIQ", X_pub_liu24))

    arms = [
        ("Oracle_PreADC_ClutFree", e2e_2opt[0.5], np.zeros_like(Hc_true), vmax_ora, True, 0.0),
        ("Ref_TrueClut_MitM", X_truecal, Hc_true, vmax_zoom, False, 0.0),
        ("Prop_ZoomMitM", X_prop, H_zoom, vmax_zoom, False, t_tree + t_prop_solve),
        ("Abl_1StageCal_MitM", X_abl_1st, H_1st, vmax_1st, False, 0.0),
        ("Abl_ZoomCal_RandDedup", X_abl_rand, H_zoom, vmax_zoom, False, 0.0),
        ("St_ZoomGifted_2Opt_lam2.0", zg_2opt[2.0], H_zoom, vmax_zoom, False, t_2opt),
        ("St_ZoomGifted_2Opt_lam6.0", zg_2opt[6.0], H_zoom, vmax_zoom, False, t_2opt),
        ("St_ZoomGifted_2Opt_lam18.0", zg_2opt[18.0], H_zoom, vmax_zoom, False, t_2opt),
        ("St_ZoomGifted_LLL_Babai_2Opt", X_zg_lll, H_zoom, vmax_zoom, False, 0.0),
        ("St_End2End_2Opt_lam0.5", e2e_2opt[0.5], H_1st, vmax_1st, False, t_2opt),
        ("St_End2End_2Opt_lam2.0", e2e_2opt[2.0], H_1st, vmax_1st, False, t_2opt),
        ("St_End2End_2Opt_lam6.0", e2e_2opt[6.0], H_1st, vmax_1st, False, t_2opt),
        ("St_End2End_2Opt_lam18.0", e2e_2opt[18.0], H_1st, vmax_1st, False, t_2opt),
        ("St_End2End_2Opt_lam50.0", e2e_2opt[50.0], H_1st, vmax_1st, False, t_2opt),
        ("St_End2End_LLL_Babai_2Opt", X_e2e_lll, H_1st, vmax_1st, False, 0.0),
        ("St_End2End_SA", X_e2e_sa, H_1st, vmax_1st, False, 0.0),
    ]
    for pname, Xp in pub_arms:
        arms.append((pname, Xp, H_1st, vmax_1st, False, 0.0))

    # Sample-timestamp-aligned 272-sample communication thermal noise shared identically across ALL CW and TDM arms:
    rng_wcomm = make_rng(split_id, regime_id, role_id, scene_id, substream_id=60)
    W_comm_272 = (rng_wcomm.standard_normal((K, T_tot)) + 1j * rng_wcomm.standard_normal((K, T_tot))) * math.sqrt(sigma2_u_true / 2.0)

    arm_meta = {}
    z_wr = np.zeros((Nr, T_tot), dtype=np.complex128)
    for name, X_m, _, _, _, t_sec in arms:
        # Hard energy parity assertion across every arm (272.0 exact total radiated CPI energy!):
        e_cpi = float(np.sum(np.abs(X_m) ** 2))
        assert abs(e_cpi - float(T_tot)) < 1e-8, f"Energy parity violated on {name}: {e_cpi} != {T_tot}"
        fer = eval_comm_cpi(H_u_true, X_m, U_rx, info_bits, W_comm_272, sigma2_u_true)
        if cnr_db is None:
            clut_db = None
        else:
            _, C_phys = simulate_radar_cpi(Hc_true, X_m, ar_t, at_t_phys, 0.0, dop_t, tgt_del, z_wr)
            clut_db = 10.0 * math.log10(max(float(np.mean(np.abs(C_phys[:, 8:]) ** 2)), 1e-12))
        arm_meta[name] = (fer, clut_db, t_sec)

    tdm_pack = None
    if include_tdm:
        X_tdm, fer_tdm, t_tdm = build_tdm_silent_win_cpi(
            H_u_tx, H_u_true, wf_name, info_bits, W_comm_272, sigma2_u_true, make_rng(split_id, regime_id, role_id, scene_id, 77)
        )
        e_tdm = float(np.sum(np.abs(X_tdm) ** 2))
        assert abs(e_tdm - float(T_tot)) < 1e-8, f"TDM Energy parity violated: {e_tdm} != {T_tot}"
        idx_sil = np.concatenate([np.arange(m_b * 68 + 14, m_b * 68 + 20) for m_b in range(4)])
        if cnr_db is None:
            clut_tdm_db = None
        else:
            _, C_tdm = simulate_radar_cpi(Hc_true, X_tdm, ar_t, at_t_phys, 0.0, dop_t, tgt_del, z_wr)
            clut_tdm_db = 10.0 * math.log10(max(float(np.mean(np.abs(C_tdm[:, idx_sil]) ** 2)), 1e-12))
        arm_meta["Sys_TDM_SilentWin_EqEnergy"] = (fer_tdm, clut_tdm_db, t_tdm)
        tdm_pack = X_tdm

    cond_stats = {}
    for idx_c, cond in enumerate(snr_list):
        rng_w = make_rng(split_id, regime_id, role_id, scene_id, substream_id=100 + idx_c)
        W_r = (rng_w.standard_normal((Nr, T_tot)) + 1j * rng_w.standard_normal((Nr, T_tot))) * math.sqrt(sigma2_r_true / 2.0)
        is_h0 = isinstance(cond, str) and cond.startswith("H0")
        g_tgt = 0.0 if is_h0 else (g_unit * (10.0 ** (float(cond) / 20.0)))
        key_c = cond if is_h0 else f"snr_{cond}"
        cond_stats[key_c] = {}
        for name, X_m, H_used, vmax_c, cf_ora, _ in arms:
            Hc_sim = np.zeros_like(Hc_true) if cf_ora else Hc_true
            Y_rx, _ = simulate_radar_cpi(Hc_sim, X_m, ar_t, at_t_phys, g_tgt, dop_t, tgt_del, W_r)
            cond_stats[key_c][name] = blind_probit_eca_detector(
                Y_rx, H_used, X_m, b_adc, sigma2_r_hat, vmax_c, cand_delays, nu_grid, ang_grid
            )
        if tdm_pack is not None:
            Y_tdm, _ = simulate_radar_cpi(Hc_true, tdm_pack, ar_t, at_t_phys, g_tgt, dop_t, tgt_del, W_r)
            cond_stats[key_c]["Sys_TDM_SilentWin_EqEnergy"] = tdm_silent_win_detector(
                Y_tdm, tdm_pack, b_adc, sigma2_r_hat, vmax_ora, cand_delays, nu_grid, ang_grid
            )

    return {
        "cal_nmse_zoom_dB": cal_nmse_zoom_db,
        "cal_nmse_1st_dB": cal_nmse_1st_db,
        "srs_csi_nmse_dB": srs_nmse_db,
        "codebook_exact_evals": {"mitm_dist_evals": n_eval_mitm, "rand_unique_evals": n_eval_rand, "ref_trueclut_dist_evals": n_eval_true},
        "solver_diags": solver_diags,
        "meta": arm_meta,
        "stats": cond_stats,
    }


def paired_cluster_bootstrap_ci(diff_vec, seed=20261206, n_boot=2000):
    arr = np.asarray(diff_vec, dtype=np.float64)
    n = len(arr)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    means = np.mean(arr[idx], axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(np.mean(arr)), float(lo), float(hi)


def two_sample_did_bootstrap_ci(clut_diff_vec, clean_diff_vec, seed=20261206, n_boot=2000):
    """Two-sample scene-clustered bootstrap CI for DiD = mean(clut_diff) - mean(clean_diff), propagating clean uncertainty!"""
    a_imp = np.asarray(clut_diff_vec, dtype=np.float64)
    a_cln = np.asarray(clean_diff_vec, dtype=np.float64)
    rng = np.random.default_rng(seed)
    i_imp = rng.integers(0, len(a_imp), size=(n_boot, len(a_imp)))
    i_cln = rng.integers(0, len(a_cln), size=(n_boot, len(a_cln)))
    did_samples = np.mean(a_imp[i_imp], axis=1) - np.mean(a_cln[i_cln], axis=1)
    lo, hi = np.percentile(did_samples, [2.5, 97.5])
    pt = float(np.mean(a_imp) - np.mean(a_cln))
    return pt, float(lo), float(hi)


def eval_cell(ex, split_id, regime_id, b_adc, wf, cnr_db, diffuse_rank8, srs_snr_db, include_tdm, snrs, n_cal_scenes, n_test):
    # Role 1: Disjoint H0 CFAR calibration scenes
    h0_cal_keys = ("H0_0", "H0_1", "H0_2", "H0_3", "H0_4")
    cal_tasks = [(split_id, regime_id, 1, i, b_adc, wf, cnr_db, diffuse_rank8, srs_snr_db, include_tdm, list(h0_cal_keys)) for i in range(n_cal_scenes)]
    cal_res = list(ex.map(run_scene_k02, cal_tasks))
    m_keys = list(cal_res[0]["meta"].keys())
    thr_map = {}
    for mk in m_keys:
        s_h0 = np.sort([r["stats"][hk][mk] for r in cal_res for hk in h0_cal_keys])
        thr_map[mk] = float(s_h0[int(math.floor(0.99 * len(s_h0)))])

    # Role 2: Disjoint unseen test scenes (6 unseen H0 frames/scene => 288 H0/regime on dev, 528 H0/regime on holdout!)
    h0_ver_keys = ("H0_v0", "H0_v1", "H0_v2", "H0_v3", "H0_v4", "H0_v5")
    test_tasks = [(split_id, regime_id, 2, i, b_adc, wf, cnr_db, diffuse_rank8, srs_snr_db, include_tdm, list(h0_ver_keys) + snrs) for i in range(n_test)]
    t_res = list(ex.map(run_scene_k02, test_tasks))
    pfa_ver = {mk: round(float(np.mean([r["stats"][hk][mk] > thr_map[mk] for r in t_res for hk in h0_ver_keys])), 4) for mk in m_keys}
    raw_h0_flags = {mk: np.array([1.0 if r["stats"][hk][mk] > thr_map[mk] else 0.0 for r in t_res for hk in h0_ver_keys]) for mk in m_keys}

    scene_pd = {}
    per_snr_pd = {f"snr_{s}": {} for s in snrs}
    for mk in m_keys:
        mat = np.column_stack([[1.0 if r["stats"][f"snr_{s}"][mk] > thr_map[mk] else 0.0 for r in t_res] for s in snrs])
        scene_pd[mk] = np.mean(mat, axis=1)
        for j, s in enumerate(snrs):
            per_snr_pd[f"snr_{s}"][mk] = round(float(np.mean(mat[:, j])), 4)

    summary_methods = {}
    for mk in m_keys:
        fers = np.array([r["meta"][mk][0] for r in t_res], dtype=np.float64)
        cluts = [r["meta"][mk][1] for r in t_res if r["meta"][mk][1] is not None]
        secs = np.array([r["meta"][mk][2] for r in t_res], dtype=np.float64)
        entry_m = {
            "comm_fer": round(float(np.mean(fers)), 4),
            "pd_avg": round(float(np.mean(scene_pd[mk])), 4),
            "pd_by_snr": {f"snr_{s}dB": per_snr_pd[f"snr_{s}"][mk] for s in snrs},
            "pfa_unseen": pfa_ver[mk],
            "res_clut_dB": round(float(np.mean(cluts)), 2) if cluts else None,
            "median_sec": round(float(np.median(secs)), 4),
            "p95_sec": round(float(np.percentile(secs, 95)), 4),
        }
        if mk in t_res[0].get("solver_diags", {}):
            ds = [r["solver_diags"][mk] for r in t_res]
            all_gaps = [g for d in ds for g in d["_raw_gaps"]]
            tot_hard = sum(d["_hard_ok"] for d in ds)
            tot_calls_all = sum(d["_tot_calls"] for d in ds)
            entry_m["solver_diag"] = {
                "hard_feasible_frac": round(tot_hard / float(max(tot_calls_all, 1)), 4),
                "mean_mip_gap": round(float(np.mean(all_gaps)), 5) if all_gaps else None,
                "p95_mip_gap": round(float(np.percentile(all_gaps, 95)), 5) if all_gaps else None,
                "total_fallback_count": int(sum(d["fallback_count"] for d in ds)),
            }
        summary_methods[mk] = entry_m

    z_vals = [r["cal_nmse_zoom_dB"] for r in t_res if r["cal_nmse_zoom_dB"] is not None]
    s1_vals = [r["cal_nmse_1st_dB"] for r in t_res if r["cal_nmse_1st_dB"] is not None]
    srs_vals = [r["srs_csi_nmse_dB"] for r in t_res if r["srs_csi_nmse_dB"] is not None]
    return {
        "cal_nmse_zoom_dB": round(float(np.mean(z_vals)), 2) if z_vals else None,
        "cal_nmse_1st_dB": round(float(np.mean(s1_vals)), 2) if s1_vals else None,
        "srs_csi_nmse_dB": round(float(np.mean(srs_vals)), 2) if srs_vals else None,
        "methods": summary_methods,
        "_raw_scene_pd": scene_pd,
        "_raw_scene_fer": {mk: np.array([r["meta"][mk][0] for r in t_res], dtype=np.float64) for mk in m_keys},
        "_raw_h0_flags": raw_h0_flags,
    }


def evaluate_verdict_gates(split_name, regimes_meta, cells_imp, clean_raw_pd, clean_broken, e2e_rival_pool, zg_rival_pool, frozen_e2e_in=None, frozen_zg_in=None):
    """Pure, unit-tested verdict gate evaluator closing all 3 synthetic edge cases (empty elig, 2Opt boundary hit, asymmetric Pfa)."""
    e2e_2opt_grid = [
        "St_End2End_2Opt_lam0.5", "St_End2End_2Opt_lam2.0", "St_End2End_2Opt_lam6.0",
        "St_End2End_2Opt_lam18.0", "St_End2End_2Opt_lam50.0",
    ]
    frozen_e2e_out, frozen_zg_out = {}, {}
    primary_regimes_out = {}
    pooled_diff_1st, pooled_diff_rand, pooled_diff_zg, pooled_did_imp, pooled_did_cln = [], [], [], [], []
    pooled_fer_prop, pooled_fer_zg = [], []
    pooled_h0_prop, pooled_h0_rstar, pooled_h0_1st, pooled_h0_rand, pooled_h0_zg = [], [], [], [], []

    c1_all_pass = True
    s_all_pass = True
    boundary_hit = False
    zg_all_elig = True

    for rname, reg_id in regimes_meta:
        cell = cells_imp[rname]
        m = cell["methods"]
        fer_prop = m["Prop_ZoomMitM"]["comm_fer"]

        if split_name == "dev":
            elig = [rk for rk in e2e_rival_pool if m[rk]["comm_fer"] <= fer_prop + 0.015]
            has_elig_e2e = len(elig) > 0
            r_star = max(elig, key=lambda rk: m[rk]["pd_avg"]) if has_elig_e2e else "St_End2End_2Opt_lam0.5"

            # Tie-safe right-boundary check on End2End_2Opt's OWN eligible optimum (including ties at lam50.0!):
            e2e_2opt_elig = [rk for rk in e2e_2opt_grid if m[rk]["comm_fer"] <= fer_prop + 0.015]
            if (not has_elig_e2e) or (not e2e_2opt_elig) or (r_star == "St_End2End_2Opt_lam50.0"):
                boundary_hit = True
            else:
                best_2opt_pd = max(m[rk]["pd_avg"] for rk in e2e_2opt_elig)
                if ("St_End2End_2Opt_lam50.0" in e2e_2opt_elig) and (m["St_End2End_2Opt_lam50.0"]["pd_avg"] >= best_2opt_pd - 1e-12):
                    boundary_hit = True

            zg_elig = [rk for rk in zg_rival_pool if m[rk]["comm_fer"] <= fer_prop + 0.015]
            if not zg_elig:
                zg_all_elig = False
                r_zg = max(zg_rival_pool, key=lambda rk: m[rk]["pd_avg"])
            else:
                r_zg = max(zg_elig, key=lambda rk: m[rk]["pd_avg"])
        else:
            has_elig_e2e = True
            r_star = frozen_e2e_in[rname]
            r_zg = frozen_zg_in[rname]

        frozen_e2e_out[rname] = r_star
        frozen_zg_out[rname] = r_zg

        imp_diff = cell["_raw_scene_pd"]["Prop_ZoomMitM"] - cell["_raw_scene_pd"][r_star]
        cln_diff = clean_raw_pd[rname]["Prop_ZoomMitM"] - clean_raw_pd[rname][r_star]
        did_mean, did_lo, did_hi = two_sample_did_bootstrap_ci(imp_diff, cln_diff, seed=202600 + reg_id)

        fer_rstar = m[r_star]["comm_fer"]
        fer_diff_low = cell["_raw_scene_fer"]["Prop_ZoomMitM"] - cell["_raw_scene_fer"]["St_End2End_2Opt_lam0.5"]
        _, _, fer_vs_low_hi = paired_cluster_bootstrap_ci(fer_diff_low, seed=202700 + reg_id)
        fer_ok_g = has_elig_e2e and (fer_prop <= fer_rstar + 1e-9) and (fer_vs_low_hi <= 0.010)

        pfa_prop_g = m["Prop_ZoomMitM"]["pfa_unseen"]
        pfa_rstar_g = m[r_star]["pfa_unseen"]
        pfa_ok_g = (0.002 <= pfa_prop_g <= 0.026) and (0.002 <= pfa_rstar_g <= 0.026) and (pfa_prop_g <= pfa_rstar_g + 0.008)

        pass_g = bool(has_elig_e2e and (did_mean * 100.0 >= 8.0) and (did_lo * 100.0 >= 5.0) and fer_ok_g and pfa_ok_g)
        s_pass_g = bool(has_elig_e2e and (did_mean * 100.0 >= 15.0) and (did_lo * 100.0 >= 10.0) and fer_ok_g and pfa_ok_g)
        if not pass_g:
            c1_all_pass = False
        if not s_pass_g:
            s_all_pass = False

        pooled_did_imp.append(imp_diff); pooled_did_cln.append(cln_diff)
        pooled_diff_1st.append(cell["_raw_scene_pd"]["Prop_ZoomMitM"] - cell["_raw_scene_pd"]["Abl_1StageCal_MitM"])
        pooled_diff_rand.append(cell["_raw_scene_pd"]["Prop_ZoomMitM"] - cell["_raw_scene_pd"]["Abl_ZoomCal_RandDedup"])
        pooled_diff_zg.append(cell["_raw_scene_pd"]["Prop_ZoomMitM"] - cell["_raw_scene_pd"][r_zg])
        pooled_fer_prop.append(cell["_raw_scene_fer"]["Prop_ZoomMitM"])
        pooled_fer_zg.append(cell["_raw_scene_fer"][r_zg])
        pooled_h0_prop.append(cell["_raw_h0_flags"]["Prop_ZoomMitM"])
        pooled_h0_rstar.append(cell["_raw_h0_flags"][r_star])
        pooled_h0_1st.append(cell["_raw_h0_flags"]["Abl_1StageCal_MitM"])
        pooled_h0_rand.append(cell["_raw_h0_flags"]["Abl_ZoomCal_RandDedup"])
        pooled_h0_zg.append(cell["_raw_h0_flags"][r_zg])

        reg_entry = {k: v for k, v in cell.items() if not k.startswith("_raw_")}
        reg_entry["evaluated_e2e_rival"] = r_star
        reg_entry["evaluated_zg_rival"] = r_zg
        reg_entry["has_eligible_e2e_rival"] = has_elig_e2e
        reg_entry["fer_vs_low_ci95_hi"] = round(fer_vs_low_hi, 4)
        reg_entry["per_regime_fer_lock_pass"] = fer_ok_g
        reg_entry["per_regime_pfa_lock_pass"] = pfa_ok_g
        reg_entry["DiD_vs_Rstar_pp"] = {
            "mean_pp": round(100.0 * did_mean, 2), "ci95_lo_pp": round(100.0 * did_lo, 2), "ci95_hi_pp": round(100.0 * did_hi, 2),
            "pass_A_tier": pass_g, "pass_S_size": s_pass_g,
        }
        primary_regimes_out[rname] = reg_entry

    pooled_pfa_prop = float(np.mean(np.concatenate(pooled_h0_prop)))
    pooled_pfa_rstar = float(np.mean(np.concatenate(pooled_h0_rstar)))
    pfa_pooled_ok = (0.004 <= pooled_pfa_prop <= 0.020) and (0.004 <= pooled_pfa_rstar <= 0.020) and (pooled_pfa_prop <= pooled_pfa_rstar + 0.006)
    c1_pass = bool(c1_all_pass and pfa_pooled_ok)

    m_1st, lo_1st, hi_1st = paired_cluster_bootstrap_ci(np.concatenate(pooled_diff_1st), seed=202801)
    m_rnd, lo_rnd, hi_rnd = paired_cluster_bootstrap_ci(np.concatenate(pooled_diff_rand), seed=202802)
    m_zg, lo_zg, hi_zg = paired_cluster_bootstrap_ci(np.concatenate(pooled_diff_zg), seed=202803)
    m_did_p, lo_did_p, hi_did_p = two_sample_did_bootstrap_ci(np.concatenate(pooled_did_imp), np.concatenate(pooled_did_cln), seed=202804)

    mean_fer_prop = float(np.mean(np.concatenate(pooled_fer_prop)))
    mean_fer_zg = float(np.mean(np.concatenate(pooled_fer_zg)))
    pfa_1st = float(np.mean(np.concatenate(pooled_h0_1st)))
    pfa_rnd = float(np.mean(np.concatenate(pooled_h0_rand)))
    pfa_zg = float(np.mean(np.concatenate(pooled_h0_zg)))
    c2_pfa_ok = all((0.004 <= pv <= 0.020) and (pooled_pfa_prop <= pv + 0.006) for pv in (pfa_1st, pfa_rnd, pfa_zg))
    c2_pass = bool(
        zg_all_elig
        and c2_pfa_ok
        and (m_1st * 100.0 >= 8.0 and lo_1st * 100.0 >= 5.0)
        and (m_rnd * 100.0 >= 8.0 and lo_rnd * 100.0 >= 5.0)
        and (m_zg * 100.0 >= 8.0 and lo_zg * 100.0 >= 5.0)
        and (mean_fer_prop <= mean_fer_zg + 1e-9)
    )

    pass_primary = bool(c1_pass and c2_pass)
    r5_dev_gate = bool(pass_primary and (not boundary_hit) and (len(clean_broken) == 0)) if split_name == "dev" else None
    verdicts = {
        "C1_FrozenRival_DiD_Pd_And_PerRegime_FER_Lock": c1_pass,
        "C2_TwoFactor_R4_Synergy_Frozen": c2_pass,
        "R5_DEV_GATE": r5_dev_gate,
        "PASS_PRIMARY": pass_primary,
        "boundary_hit_dev": boundary_hit if split_name == "dev" else None,
        "pooled_FER_Prop": round(mean_fer_prop, 4),
        "pooled_FER_ZoomGiftedRival": round(mean_fer_zg, 4),
        "pooled_Pfa_Prop": round(pooled_pfa_prop, 4),
        "pooled_Pfa_FrozenRival": round(pooled_pfa_rstar, 4),
    }
    readout_extra = {
        "S_Tier_Size_Readout": {
            "all_4_regimes_clear_15pp_10pp": bool(s_all_pass and pfa_pooled_ok),
            "pooled_DiD_pp": {"mean_pp": round(100.0 * m_did_p, 2), "ci95_lo_pp": round(100.0 * lo_did_p, 2), "ci95_hi_pp": round(100.0 * hi_did_p, 2)},
        },
        "R4_Pooled_Ablation_Breakdown_pp": {
            "vs_Abl_1StageCal_MitM": {"mean_pp": round(100.0 * m_1st, 2), "ci95_lo_pp": round(100.0 * lo_1st, 2), "ci95_hi_pp": round(100.0 * hi_1st, 2)},
            "vs_Abl_ZoomCal_RandDedup": {"mean_pp": round(100.0 * m_rnd, 2), "ci95_lo_pp": round(100.0 * lo_rnd, 2), "ci95_hi_pp": round(100.0 * hi_rnd, 2)},
            "vs_ZoomGifted_FrozenRival": {"mean_pp": round(100.0 * m_zg, 2), "ci95_lo_pp": round(100.0 * lo_zg, 2), "ci95_hi_pp": round(100.0 * hi_zg, 2)},
        },
    }
    return verdicts, primary_regimes_out, frozen_e2e_out, frozen_zg_out, readout_extra


def _pack_audit_raw_vectors(clean_cells_map, prim_cells_map):
    return {
        "clean": {
            rn: {
                "scene_pd": {mk: [round(float(x), 6) for x in arr] for mk, arr in cell["_raw_scene_pd"].items()},
                "scene_fer": {mk: [round(float(x), 6) for x in arr] for mk, arr in cell["_raw_scene_fer"].items()},
            }
            for rn, cell in clean_cells_map.items()
        },
        "primary": {
            rn: {
                "scene_pd": {mk: [round(float(x), 6) for x in arr] for mk, arr in cell["_raw_scene_pd"].items()},
                "scene_fer": {mk: [round(float(x), 6) for x in arr] for mk, arr in cell["_raw_scene_fer"].items()},
                "h0_flags": {mk: [int(round(float(x))) for x in arr] for mk, arr in cell["_raw_h0_flags"].items()},
            }
            for rn, cell in prim_cells_map.items()
        },
    }


def verify_dev_summary_for_holdout(
    dev_data, expected_sha256, regimes_meta, e2e_rival_pool, zg_rival_pool,
    expected_n_clean=24, expected_n_test=48, expected_n_h0=288, require_exact_method_set=True,
):
    """Reconstruct raw per-scene vectors from _audit_raw_vectors with strict sample-count (24/48/288), discrete-domain,
    and exact-keyset verification, then invoke evaluate_verdict_gates('dev', ...) directly BEFORE locking holdout."""
    if dev_data.get("_script_sha256") != expected_sha256:
        return False, "_script_sha256 mismatch between l2_k02.py and dev summary"
    cfg = dev_data.get("_config") or {}
    if (
        cfg.get("split") != "dev"
        or cfg.get("n_clean_test") != expected_n_clean
        or cfg.get("n_test") != expected_n_test
        or cfg.get("h0_draws_per_test_scene") != 6
        or (expected_n_test * 6) != expected_n_h0
    ):
        return False, f"dev summary _config sample counts do not match frozen dev contract ({expected_n_clean}/{expected_n_test}/{expected_n_h0})"

    raw_v = dev_data.get("_audit_raw_vectors") or {}
    raw_cln = raw_v.get("clean") or {}
    raw_prim = raw_v.get("primary") or {}
    csl = dev_data.get("clean_starting_line") or {}
    prim = dev_data.get("primary_regimes") or {}
    req_core = {"Prop_ZoomMitM", "Abl_1StageCal_MitM", "Abl_ZoomCal_RandDedup"} | set(e2e_rival_pool) | set(zg_rival_pool)
    exact_23 = {"Oracle_PreADC_ClutFree", "Ref_TrueClut_MitM"} | req_core

    def _parse_1d_domain_vec(raw_seq, expected_len, allowed_vals):
        if not (isinstance(raw_seq, list) and len(raw_seq) == expected_len):
            return None
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw_seq):
            return None
        arr = np.asarray(raw_seq, dtype=np.float64)
        if arr.ndim != 1 or arr.shape != (expected_len,) or (not np.all(np.isfinite(arr))):
            return None
        if not np.all(np.isin(arr, allowed_vals)):
            return None
        return arr

    exp_reg_set = {rn for rn, _ in regimes_meta}
    if not (
        isinstance(raw_cln, dict) and isinstance(raw_prim, dict) and isinstance(csl, dict) and isinstance(prim, dict)
        and set(raw_cln.keys()) == exp_reg_set and set(raw_prim.keys()) == exp_reg_set
        and set(csl.keys()) == exp_reg_set and set(prim.keys()) == exp_reg_set
    ):
        return False, "regime keyset mismatch across clean_starting_line / primary_regimes / _audit_raw_vectors"

    clean_broken_re = []
    clean_raw_pd_re = {}
    cells_imp_re = {}

    for rname, _ in regimes_meta:
        rc = raw_cln.get(rname) or {}
        rc_pd = rc.get("scene_pd") or {}
        rc_fer = rc.get("scene_fer") or {}
        cm = (csl.get(rname) or {}).get("methods") or {}
        if require_exact_method_set:
            if not (set(rc_pd.keys()) == exact_23 and set(rc_fer.keys()) == exact_23 and set(cm.keys()) == exact_23):
                return False, f"clean method keyset mismatch vs exact 23 CW arms on {rname}"
        elif not (req_core.issubset(rc_pd.keys()) and req_core.issubset(rc_fer.keys()) and req_core.issubset(cm.keys())):
            return False, f"clean raw vectors or summary missing required methods on {rname}"

        clean_raw_pd_re[rname] = {}
        for mk in rc_pd.keys():
            arr_cpd = _parse_1d_domain_vec(rc_pd[mk], expected_n_clean, [0.0, 0.5, 1.0])
            arr_cfer = _parse_1d_domain_vec(rc_fer[mk], expected_n_clean, [0.0, 0.25, 0.5, 0.75, 1.0])
            if arr_cpd is None or arr_cfer is None:
                return False, f"clean raw vector failed strict 1D shape ({expected_n_clean},) or discrete domain check on {rname}:{mk}"
            clean_raw_pd_re[rname][mk] = arr_cpd
            fer_c = round(float(np.mean(arr_cfer)), 4)
            if mk in cm and abs(fer_c - float(cm[mk]["comm_fer"])) > 1e-6:
                return False, f"clean comm_fer mismatch vs raw scene vector on {rname}:{mk}"
            lim = 0.50 if mk.startswith("Pub_SQUID_") else 0.05
            if fer_c >= lim:
                clean_broken_re.append(f"{rname}:{mk}:FER={fer_c}")

        rp = raw_prim.get(rname) or {}
        rp_pd = rp.get("scene_pd") or {}
        rp_fer = rp.get("scene_fer") or {}
        rp_h0 = rp.get("h0_flags") or {}
        pm = (prim.get(rname) or {}).get("methods") or {}
        if require_exact_method_set:
            if not (set(rp_pd.keys()) == exact_23 and set(rp_fer.keys()) == exact_23 and set(rp_h0.keys()) == exact_23 and set(pm.keys()) == exact_23):
                return False, f"primary method keyset mismatch vs exact 23 CW arms on {rname}"
        elif not (req_core.issubset(rp_pd.keys()) and req_core.issubset(rp_fer.keys()) and req_core.issubset(rp_h0.keys()) and req_core.issubset(pm.keys())):
            return False, f"primary raw vectors or summary missing required methods on {rname}"

        m_re, pd_re, fer_re, h0_re = {}, {}, {}, {}
        for mk in rp_pd.keys():
            a_pd = _parse_1d_domain_vec(rp_pd[mk], expected_n_test, [0.0, 0.5, 1.0])
            a_fer = _parse_1d_domain_vec(rp_fer[mk], expected_n_test, [0.0, 0.25, 0.5, 0.75, 1.0])
            a_h0 = _parse_1d_domain_vec(rp_h0[mk], expected_n_h0, [0.0, 1.0])
            if a_pd is None or a_fer is None or a_h0 is None:
                return False, f"primary raw vector failed strict 1D shape ({expected_n_test}, {expected_n_test}, {expected_n_h0}) or discrete domain check on {rname}:{mk}"
            c_fer_v = round(float(np.mean(a_fer)), 4)
            p_avg_v = round(float(np.mean(a_pd)), 4)
            pfa_v = round(float(np.mean(a_h0)), 4)
            if mk in pm and (
                abs(c_fer_v - float(pm[mk]["comm_fer"])) > 1e-6
                or abs(p_avg_v - float(pm[mk]["pd_avg"])) > 1e-6
                or abs(pfa_v - float(pm[mk]["pfa_unseen"])) > 1e-6
            ):
                return False, f"primary method summary mismatch vs raw vectors on {rname}:{mk}"
            m_re[mk] = {"comm_fer": c_fer_v, "pd_avg": p_avg_v, "pfa_unseen": pfa_v}
            pd_re[mk], fer_re[mk], h0_re[mk] = a_pd, a_fer, a_h0
        cells_imp_re[rname] = {"methods": m_re, "_raw_scene_pd": pd_re, "_raw_scene_fer": fer_re, "_raw_h0_flags": h0_re}

    v_re, _, fz_e2e_re, fz_zg_re, ro_re = evaluate_verdict_gates(
        "dev", regimes_meta, cells_imp_re, clean_raw_pd_re, clean_broken_re, e2e_rival_pool, zg_rival_pool
    )
    if fz_e2e_re != ((dev_data.get("frozen_selections") or {}).get("e2e_rival_per_regime")):
        return False, f"Tampered or mismatched frozen e2e rivals: recomputed {fz_e2e_re}"
    if fz_zg_re != ((dev_data.get("frozen_selections") or {}).get("zg_rival_per_regime")):
        return False, f"Tampered or mismatched frozen zg rivals: recomputed {fz_zg_re}"
    if v_re != (dev_data.get("verdicts") or {}):
        return False, f"Tampered or mismatched dev verdicts: recomputed {v_re}"
    if ro_re["R4_Pooled_Ablation_Breakdown_pp"] != (((dev_data.get("scope_readouts") or {}).get("R4_Pooled_Ablation_Breakdown_pp"))):
        return False, "Tampered or mismatched R4_Pooled_Ablation_Breakdown_pp"
    if not (v_re.get("R5_DEV_GATE") is True and v_re.get("PASS_PRIMARY") is True):
        return False, "Recomputed R5_DEV_GATE / PASS_PRIMARY is not True"
    return True, "OK"


def _verify_verdict_edge_cases():
    """Unit-test evaluate_verdict_gates() & verify_dev_summary_for_holdout() against synthetic adversarial edge cases."""
    import copy
    reg_meta = [("R1", 10), ("R2", 20), ("R3", 30), ("R4", 40)]
    e2e_pool = [
        "St_End2End_2Opt_lam0.5", "St_End2End_2Opt_lam2.0", "St_End2End_2Opt_lam6.0",
        "St_End2End_2Opt_lam18.0", "St_End2End_2Opt_lam50.0", "St_End2End_LLL_Babai_2Opt",
    ]
    zg_pool = ["St_ZoomGifted_2Opt_lam2.0", "St_ZoomGifted_2Opt_lam6.0"]
    all_keys = ["Oracle_PreADC_ClutFree", "Ref_TrueClut_MitM", "Prop_ZoomMitM", "Abl_1StageCal_MitM", "Abl_ZoomCal_RandDedup"] + zg_pool + e2e_pool
    n_s, n_h0, n_cln = 48, 288, 24
    h0_1pct = np.zeros(n_h0); h0_1pct[:3] = 1.0  # 3 / 288 = 0.0104

    def _mk_base():
        cells, cln, cln_cells = {}, {}, {}
        for rn, _ in reg_meta:
            m, r_pd, r_fer, r_h0 = {}, {}, {}, {}
            cm, cr_pd, cr_fer = {}, {}, {}
            for k in all_keys:
                if k in ("Oracle_PreADC_ClutFree", "Ref_TrueClut_MitM", "Prop_ZoomMitM"):
                    vec_pd = np.array([1.0] * 40 + [0.5] * 8)          # 44/48 = 0.9167
                elif k == "St_End2End_LLL_Babai_2Opt":
                    vec_pd = np.array([0.5] * 44 + [1.0] * 4)          # 26/48 = 0.5417
                elif k in ("St_End2End_2Opt_lam6.0", "St_ZoomGifted_2Opt_lam6.0"):
                    vec_pd = np.full(n_s, 0.5)                         # 24/48 = 0.5000
                else:
                    vec_pd = np.array([0.5] * 40 + [0.0] * 8)          # 20/48 = 0.4167
                m[k] = {"comm_fer": 0.0, "pd_avg": round(float(np.mean(vec_pd)), 4), "pfa_unseen": round(float(np.mean(h0_1pct)), 4)}
                r_pd[k] = vec_pd
                r_fer[k] = np.zeros(n_s)
                r_h0[k] = h0_1pct.copy()
                cm[k] = {"comm_fer": 0.0, "pd_avg": 1.0, "pfa_unseen": round(float(np.mean(h0_1pct)), 4)}
                cr_pd[k] = np.ones(n_cln)
                cr_fer[k] = np.zeros(n_cln)
            cells[rn] = {"methods": m, "_raw_scene_pd": r_pd, "_raw_scene_fer": r_fer, "_raw_h0_flags": r_h0}
            cln[rn] = cr_pd
            cln_cells[rn] = {"methods": cm, "_raw_scene_pd": cr_pd, "_raw_scene_fer": cr_fer}
        return cells, cln, cln_cells

    # Sanity: nominal baseline passes both dev evaluation and full 24/48/288 raw-vector holdout pre-lock recomputation
    c0, cl0, cc0 = _mk_base()
    v0, prim0, fz_e2e0, fz_zg0, ro0 = evaluate_verdict_gates("dev", reg_meta, c0, cl0, [], e2e_pool, zg_pool)
    assert v0["PASS_PRIMARY"] is True and v0["R5_DEV_GATE"] is True
    dev_syn = {
        "_script_sha256": "deadbeef",
        "_config": {"split": "dev", "n_clean_test": 24, "n_test": 48, "h0_draws_per_test_scene": 6},
        "clean_starting_line": {rn: {"methods": cc0[rn]["methods"]} for rn, _ in reg_meta},
        "primary_regimes": prim0,
        "frozen_selections": {"e2e_rival_per_regime": fz_e2e0, "zg_rival_per_regime": fz_zg0},
        "scope_readouts": ro0,
        "verdicts": v0,
        "_audit_raw_vectors": _pack_audit_raw_vectors(cc0, c0),
    }
    ok0, msg0 = verify_dev_summary_for_holdout(dev_syn, "deadbeef", reg_meta, e2e_pool, zg_pool, require_exact_method_set=False)
    assert ok0 is True, f"Nominal dev summary rejected: {msg0}"

    # Adversarial Case E: Tampering frozen rival name in dev_summary while keeping R5_DEV_GATE=True -> MUST REJECT!
    dev_tamp = copy.deepcopy(dev_syn)
    dev_tamp["frozen_selections"]["e2e_rival_per_regime"]["R1"] = "St_End2End_2Opt_lam6.0"
    okE, _ = verify_dev_summary_for_holdout(dev_tamp, "deadbeef", reg_meta, e2e_pool, zg_pool, require_exact_method_set=False)
    assert okE is False, "Tampered frozen e2e rival was not rejected!"
    dev_tamp_zg = copy.deepcopy(dev_syn)
    dev_tamp_zg["frozen_selections"]["zg_rival_per_regime"]["R2"] = "St_ZoomGifted_2Opt_lam2.0"
    okEz, _ = verify_dev_summary_for_holdout(dev_tamp_zg, "deadbeef", reg_meta, e2e_pool, zg_pool, require_exact_method_set=False)
    assert okEz is False, "Tampered frozen zg rival was not rejected!"

    # Adversarial Case F (Audit v6): Abl_1StageCal_MitM has Pfa=0% in raw h0_flags, but summary booleans are forged to True -> MUST REJECT!
    cF, clF, ccF = _mk_base()
    for rn, _ in reg_meta:
        cF[rn]["methods"]["Abl_1StageCal_MitM"]["pfa_unseen"] = 0.0
        cF[rn]["_raw_h0_flags"]["Abl_1StageCal_MitM"] = np.zeros(n_h0)
    _, primF, fz_e2eF, fz_zgF, roF = evaluate_verdict_gates("dev", reg_meta, cF, clF, [], e2e_pool, zg_pool)
    dev_forged = {
        "_script_sha256": "deadbeef",
        "_config": {"split": "dev", "n_clean_test": 24, "n_test": 48, "h0_draws_per_test_scene": 6},
        "clean_starting_line": {rn: {"methods": ccF[rn]["methods"]} for rn, _ in reg_meta},
        "primary_regimes": primF,
        "frozen_selections": {"e2e_rival_per_regime": fz_e2eF, "zg_rival_per_regime": fz_zgF},
        "scope_readouts": roF,
        "verdicts": copy.deepcopy(v0),  # Forged passing verdicts!
        "_audit_raw_vectors": _pack_audit_raw_vectors(ccF, cF),
    }
    okF, _ = verify_dev_summary_for_holdout(dev_forged, "deadbeef", reg_meta, e2e_pool, zg_pool, require_exact_method_set=False)
    assert okF is False, "Forged verdicts over zero-Pfa C2 ablation were not rejected!"

    # Adversarial Case G (Audit v7): Truncating h0_flags from 288 to 100 frames (1/288=0.35% -> 1/100=1.0%) to pass Pfa gate -> MUST REJECT!
    cG, clG, ccG = _mk_base()
    h0_sub = np.zeros(100); h0_sub[0] = 1.0
    for rn, _ in reg_meta:
        cG[rn]["methods"]["Abl_1StageCal_MitM"]["pfa_unseen"] = 0.0100
        cG[rn]["_raw_h0_flags"]["Abl_1StageCal_MitM"] = h0_sub
    vG, primG, fz_e2eG, fz_zgG, roG = evaluate_verdict_gates("dev", reg_meta, cG, clG, [], e2e_pool, zg_pool)
    dev_sub = {
        "_script_sha256": "deadbeef",
        "_config": {"split": "dev", "n_clean_test": 24, "n_test": 48, "h0_draws_per_test_scene": 6},
        "clean_starting_line": {rn: {"methods": ccG[rn]["methods"]} for rn, _ in reg_meta},
        "primary_regimes": primG,
        "frozen_selections": {"e2e_rival_per_regime": fz_e2eG, "zg_rival_per_regime": fz_zgG},
        "scope_readouts": roG,
        "verdicts": vG,
        "_audit_raw_vectors": _pack_audit_raw_vectors(ccG, cG),
    }
    okG, _ = verify_dev_summary_for_holdout(dev_sub, "deadbeef", reg_meta, e2e_pool, zg_pool, require_exact_method_set=False)
    assert okG is False, "Truncated 100-frame h0_flags vector was not rejected!"

    # Adversarial Case H (Audit v8): Nested 288x2 binary list (len==288, 576 values, mean 6/576=0.0104) -> MUST REJECT!
    dev_nested = copy.deepcopy(dev_syn)
    dev_nested["_audit_raw_vectors"]["primary"]["R1"]["h0_flags"]["Abl_1StageCal_MitM"] = [[1, 0]] * 6 + [[0, 0]] * 282
    okH, _ = verify_dev_summary_for_holdout(dev_nested, "deadbeef", reg_meta, e2e_pool, zg_pool, require_exact_method_set=False)
    assert okH is False, "Nested 288x2 binary h0_flags array was not rejected!"

    # Adversarial Case A: Prop Pfa=1% while frozen rival Pfa=0% -> MUST FAIL!
    cA, clA, _ = _mk_base()
    for rn, _ in reg_meta:
        cA[rn]["methods"]["St_End2End_LLL_Babai_2Opt"]["pfa_unseen"] = 0.0
        cA[rn]["_raw_h0_flags"]["St_End2End_LLL_Babai_2Opt"] = np.zeros(n_h0)
    vA, _, _, _, _ = evaluate_verdict_gates("dev", reg_meta, cA, clA, [], e2e_pool, zg_pool)
    assert vA["C1_FrozenRival_DiD_Pd_And_PerRegime_FER_Lock"] is False and vA["PASS_PRIMARY"] is False and vA["R5_DEV_GATE"] is False

    # Adversarial Case B: Standard End2End_2Opt optimum lands on right grid boundary lam50.0 (even when LLL has higher Pd!) -> R5_DEV_GATE MUST FAIL!
    cB, clB, _ = _mk_base()
    vec_b = np.array([0.5] * 46 + [1.0] * 2)  # 25/48 = 0.5208 > lam6.0 (0.5000), < LLL (0.5417)
    cB["R1"]["methods"]["St_End2End_2Opt_lam50.0"]["pd_avg"] = round(float(np.mean(vec_b)), 4)
    cB["R1"]["_raw_scene_pd"]["St_End2End_2Opt_lam50.0"] = vec_b
    vB, _, _, _, _ = evaluate_verdict_gates("dev", reg_meta, cB, clB, [], e2e_pool, zg_pool)
    assert vB["boundary_hit_dev"] is True and vB["R5_DEV_GATE"] is False

    # Adversarial Case B2: Exact TIE between interior lam6.0 (0.50) and right boundary lam50.0 (0.50) -> R5_DEV_GATE MUST FAIL!
    cB2, clB2, _ = _mk_base()
    cB2["R1"]["methods"]["St_End2End_2Opt_lam50.0"]["pd_avg"] = 0.50
    cB2["R1"]["_raw_scene_pd"]["St_End2End_2Opt_lam50.0"] = np.full(n_s, 0.50)
    vB2, _, _, _, _ = evaluate_verdict_gates("dev", reg_meta, cB2, clB2, [], e2e_pool, zg_pool)
    assert vB2["boundary_hit_dev"] is True and vB2["R5_DEV_GATE"] is False

    # Adversarial Case C: Zero end-to-end rivals satisfy comm_fer <= fer_prop + 0.015 -> MUST FAIL!
    cC, clC = copy.deepcopy((c0, cl0))
    for k in e2e_pool:
        cC["R1"]["methods"][k]["comm_fer"] = 0.25
        cC["R1"]["_raw_scene_fer"][k] = np.full(n_s, 0.25)
    vC, _, _, _, _ = evaluate_verdict_gates("dev", reg_meta, cC, clC, [], e2e_pool, zg_pool)
    assert vC["C1_FrozenRival_DiD_Pd_And_PerRegime_FER_Lock"] is False and vC["PASS_PRIMARY"] is False and vC["R5_DEV_GATE"] is False

    # Adversarial Case D: C2 ablation rival (Abl_1StageCal_MitM) has Pfa=0% while Prop has Pfa=1% -> C2 MUST FAIL!
    cD, clD, _ = _mk_base()
    for rn, _ in reg_meta:
        cD[rn]["_raw_h0_flags"]["Abl_1StageCal_MitM"] = np.zeros(n_h0)
    vD, _, _, _, _ = evaluate_verdict_gates("dev", reg_meta, cD, clD, [], e2e_pool, zg_pool)
    assert vD["C2_TwoFactor_R4_Synergy_Frozen"] is False and vD["PASS_PRIMARY"] is False and vD["R5_DEV_GATE"] is False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--split", choices=["dev", "holdout"], default="dev")
    ap.add_argument("--dev-summary", default="summary_k02_dev.json")
    ap.add_argument("--out", default="summary_k02_dev.json")
    args = ap.parse_args()

    wang26_loss_db, wang26_qscnr_db = verify_normal_points_and_invariants()

    if args.smoke:
        t0 = time.time()
        # Cover ALL 4 clean regimes (4 scenes = 16 codewords EACH!) + 1b & 2b +36 dB clutter + TDM:
        smoke_tasks = (
            [(90, 0, 0, i, 1, "AFDM", None, False, 22.0, False, ["H0_0", -3.0]) for i in range(4)]
            + [(90, 1, 0, i, 1, "OFDM", None, False, 22.0, False, ["H0_0", -3.0]) for i in range(4)]
            + [(90, 2, 0, i, 2, "AFDM", None, False, 22.0, False, ["H0_0", -9.5]) for i in range(4)]
            + [(90, 3, 0, i, 2, "OFDM", None, False, 22.0, False, ["H0_0", -9.5]) for i in range(4)]
            + [(90, 4, 0, i, 1, "AFDM", 36.0, False, 22.0, False, ["H0_0", -3.0, 0.0]) for i in range(4)]
            + [(90, 5, 0, i, 2, "AFDM", 36.0, False, 22.0, True, ["H0_0", -9.5, -7.0]) for i in range(4)]
        )
        with ProcessPoolExecutor(max_workers=16, mp_context=mp.get_context("spawn")) as ex:
            all_s = list(ex.map(run_scene_k02, smoke_tasks))
        clean_slices = [
            ("1bADC_AFDM", all_s[0:4]),
            ("1bADC_OFDM", all_s[4:8]),
            ("2bADC_AFDM", all_s[8:12]),
            ("2bADC_OFDM", all_s[12:16]),
        ]
        r1s, r2s = all_s[16:20], all_s[20:24]
        print(f"SMOKE + INVARIANTS PASSED in {time.time()-t0:.2f}s (Wang26 Fig3 BnB-ILP QSCNR={wang26_qscnr_db}dB, 1b loss={wang26_loss_db}dB):", flush=True)
        for reg_tag, rs_c in clean_slices:
            fer_dict = {k: round(float(np.mean([r["meta"][k][0] for r in rs_c])), 4) for k in rs_c[0]["meta"]}
            print(f"[SMOKE CLEAN {reg_tag}] (4 scenes = 16 codewords, causal SRS=22dB): {fer_dict}", flush=True)
            for mk, fv in fer_dict.items():
                lim = 0.50 if mk.startswith("Pub_SQUID_") else 0.05
                assert fv < lim, f"SMOKE CLEAN FER GATE FAILED on {reg_tag} {mk}: {fv} >= {lim}"
        for tag, rs in [("1b +36dB (SRS=22dB)", r1s), ("2b +36dB + TDM (SRS=22dB)", r2s)]:
            print(f"=== {tag}: srs_nmse={np.mean([r['srs_csi_nmse_dB'] for r in rs]):.2f}dB | cal_zoom={np.mean([r['cal_nmse_zoom_dB'] for r in rs]):.2f}dB vs cal_1st={np.mean([r['cal_nmse_1st_dB'] for r in rs]):.2f}dB ===", flush=True)
            for k in rs[0]["meta"]:
                print(f"  {k:30s} FER={np.mean([r['meta'][k][0] for r in rs]):.4f} Clut={np.mean([r['meta'][k][1] for r in rs]):6.2f}dB", flush=True)
        return

    regimes = [
        ("1bADC_AFDM", 10, 1, "AFDM", [-3.0, 0.0]),
        ("1bADC_OFDM", 20, 1, "OFDM", [-3.0, 0.0]),
        ("2bADC_AFDM", 30, 2, "AFDM", [-9.5, -7.0]),
        ("2bADC_OFDM", 40, 2, "OFDM", [-9.5, -7.0]),
    ]

    e2e_rival_pool = [
        "St_End2End_2Opt_lam0.5", "St_End2End_2Opt_lam2.0", "St_End2End_2Opt_lam6.0",
        "St_End2End_2Opt_lam18.0", "St_End2End_2Opt_lam50.0",
        "St_End2End_LLL_Babai_2Opt", "St_End2End_SA",
        "Pub_Sun26_ADMM_lam1.5", "Pub_Sun26_ADMM_lam8.0",
        "Pub_Wang26_MM_ILP_lam1.5", "Pub_Wang26_MM_ILP_lam8.0",
        "Pub_SQUID_OFDM_lam1.5", "Pub_SQUID_OFDM_lam8.0",
        "Pub_Liu24_PhaseRot_MAGIQ",
    ]
    zg_rival_pool = [
        "St_ZoomGifted_2Opt_lam2.0", "St_ZoomGifted_2Opt_lam6.0", "St_ZoomGifted_2Opt_lam18.0",
        "St_ZoomGifted_LLL_Babai_2Opt",
    ]

    my_sha256 = hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest()
    frozen_e2e_rivals = {}
    frozen_zg_rivals = {}

    # MANDATORY PRE-LOCK CHECK ON HOLDOUT (Audit Item 5 + independent recomputation from raw dev tables):
    lock_path = os.path.join(_HERE, ".holdout_k02_once.lock")
    if args.split == "holdout":
        if not os.path.isfile(args.dev_summary):
            sys.exit(f"FATAL: Holdout requires existing dev summary {args.dev_summary} with R5_DEV_GATE == True!")
        dev_data = json.load(open(args.dev_summary, "r", encoding="utf-8"))
        ok_dev, reason_dev = verify_dev_summary_for_holdout(
            dev_data, my_sha256, [(r[0], r[1]) for r in regimes], e2e_rival_pool, zg_rival_pool
        )
        if not ok_dev:
            sys.exit(f"FATAL: Holdout blocked by independent dev-summary audit: {reason_dev}")
        frozen_e2e_rivals = dev_data["frozen_selections"]["e2e_rival_per_regime"]
        frozen_zg_rivals = dev_data["frozen_selections"]["zg_rival_per_regime"]
        try:
            with open(lock_path, "x", encoding="utf-8") as lf:
                lf.write(f"locked_at={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} sha256={my_sha256}\n")
        except FileExistsError:
            sys.exit(f"FATAL: {lock_path} already exists! Single-shot holdout rule forbids re-running holdout.")

    t_start = time.time()
    workers = min(16, os.cpu_count() or 4)
    split_id = 1 if args.split == "dev" else 2
    if args.split == "dev":
        n_cal_scenes = 48   # 48 x 5 = 240 disjoint H0 calibration trials
        n_test = 48         # 48 x 6 = 288 unseen H0 verification trials/regime (1,152 pooled)
        n_clean_test = 24
        n_bound_test = 24
    else:
        n_cal_scenes = 80   # 80 x 5 = 400 disjoint H0 calibration trials
        n_test = 88         # 88 x 6 = 528 unseen H0 verification trials/regime (2,112 pooled), 352 scenes
        n_clean_test = 32
        n_bound_test = 32

    out = {
        "_argv": sys.argv,
        "_script_sha256": my_sha256,
        "_config": {
            "split": args.split, "split_id": split_id,
            "n_cal_scenes": n_cal_scenes, "h0_draws_per_cal_scene": 5, "h0_draws_per_test_scene": 6,
            "n_test": n_test, "n_clean_test": n_clean_test,
            "T_cal_total_tx": 240, "stage_agc_samples": 10, "pre_cpi_agc_samples": 16,
            "codebook_exact_dist_and_cand_evals": 1048576, "M_pool": 36864,
            "fc_ghz": 28.0, "bw_mhz": 1.92, "snr_comm_db": 17.5, "primary_srs_snr_db": 22.0, "cnr_primary_db": 36.0,
            "wang26_normal_point_qscnr_db": wang26_qscnr_db,
            "wang26_normal_point_loss_db": wang26_loss_db,
        },
        "clean_starting_line": {},
        "primary_regimes": {},
        "frozen_selections": {"e2e_rival_per_regime": {}, "zg_rival_per_regime": {}},
        "scope_readouts": {},
        "verdicts": {},
    }

    with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn")) as ex:
        clean_broken = []
        clean_raw_pd = {}
        clean_cells_raw = {}
        for rname, reg_id, b_adc, wf, snrs in regimes:
            c_cell = eval_cell(ex, split_id, reg_id + 1, b_adc, wf, None, False, 22.0, False, snrs, max(40, n_cal_scenes // 2), n_clean_test)
            clean_cells_raw[rname] = c_cell
            clean_raw_pd[rname] = c_cell["_raw_scene_pd"]
            out["clean_starting_line"][rname] = {k: v for k, v in c_cell.items() if not k.startswith("_raw_")}
            # Enforce strict < 5% clean FER gate on ALL 21 discrete/codebook/ILP/ADMM/local-search methods (< 0.50 per SKILL.md R5 ONLY on pure l_inf^2 relaxation SQUID):
            for mk, mv in c_cell["methods"].items():
                lim = 0.50 if mk.startswith("Pub_SQUID_") else 0.05
                if mv["comm_fer"] >= lim:
                    clean_broken.append(f"{rname}:{mk}:FER={mv['comm_fer']}")
            print(f"[CLEAN {rname}] max_FER={max(v['comm_fer'] for v in c_cell['methods'].values()):.4f} | srs_nmse={c_cell['srs_csi_nmse_dB']}dB | Prop_Pd={c_cell['methods']['Prop_ZoomMitM']['pd_avg']:.3f}", flush=True)

        cells_imp = {}
        for rname, reg_id, b_adc, wf, snrs in regimes:
            cells_imp[rname] = eval_cell(ex, split_id, reg_id + 2, b_adc, wf, 36.0, False, 22.0, False, snrs, n_cal_scenes, n_test)

        verdicts, prim_out, fz_e2e, fz_zg, extra_ro = evaluate_verdict_gates(
            args.split, [(r[0], r[1]) for r in regimes], cells_imp, clean_raw_pd, clean_broken,
            e2e_rival_pool, zg_rival_pool, frozen_e2e_in=frozen_e2e_rivals, frozen_zg_in=frozen_zg_rivals,
        )
        out["primary_regimes"] = prim_out
        out["frozen_selections"]["e2e_rival_per_regime"] = fz_e2e
        out["frozen_selections"]["zg_rival_per_regime"] = fz_zg
        for rname in [r[0] for r in regimes]:
            reg_entry = prim_out[rname]
            m = reg_entry["methods"]
            r_star = reg_entry["evaluated_e2e_rival"]
            r_zg = reg_entry["evaluated_zg_rival"]
            print(
                f"[PRIMARY {rname}] Ora={m['Oracle_PreADC_ClutFree']['pd_avg']:.3f} | TrueC={m['Ref_TrueClut_MitM']['pd_avg']:.3f} | "
                f"Prop(FER={m['Prop_ZoomMitM']['comm_fer']:.4f},Pd={m['Prop_ZoomMitM']['pd_avg']:.3f},Pfa={m['Prop_ZoomMitM']['pfa_unseen']:.3f},Clut={m['Prop_ZoomMitM']['res_clut_dB']:5.1f}) | "
                f"1St={m['Abl_1StageCal_MitM']['pd_avg']:.3f} | Rand={m['Abl_ZoomCal_RandDedup']['pd_avg']:.3f} | "
                f"ZG({r_zg}:{m[r_zg]['pd_avg']:.3f}) | R*({r_star}:FER={m[r_star]['comm_fer']:.4f},Pd={m[r_star]['pd_avg']:.3f},Pfa={m[r_star]['pfa_unseen']:.3f}) | DiD={reg_entry['DiD_vs_Rstar_pp']}",
                flush=True,
            )

        # Scope & System Readouts (TDM Silent-Window system baseline, +40 dB clutter, Rank-8 diffuse failure boundary, Known User CSI ref, and 14 dB degraded SRS):
        c_tdm = eval_cell(ex, split_id, 70, 2, "AFDM", 36.0, False, 22.0, True, [-9.5, -7.0], max(40, n_cal_scenes // 2), n_bound_test)
        c_40db = eval_cell(ex, split_id, 71, 2, "AFDM", 40.0, False, 22.0, False, [-9.5, -7.0], max(40, n_cal_scenes // 2), n_bound_test)
        c_rank8 = eval_cell(ex, split_id, 72, 2, "AFDM", 36.0, True, 22.0, False, [-9.5, -7.0], max(40, n_cal_scenes // 2), n_bound_test)
        c_known_ucsi = eval_cell(ex, split_id, 73, 2, "AFDM", 36.0, False, None, False, [-9.5, -7.0], max(40, n_cal_scenes // 2), n_bound_test)
        c_deg_srs = eval_cell(ex, split_id, 74, 2, "AFDM", 36.0, False, 14.0, False, [-9.5, -7.0], max(40, n_cal_scenes // 2), n_bound_test)
        out["scope_readouts"]["System_TDM_SilentWin_2bADC_AFDM"] = {k: v for k, v in c_tdm.items() if not k.startswith("_raw_")}
        out["scope_readouts"]["Boundary_40dB_2bADC_AFDM"] = {k: v for k, v in c_40db.items() if not k.startswith("_raw_")}
        out["scope_readouts"]["FailureBoundary_DiffuseRank8_2bADC_AFDM"] = {k: v for k, v in c_rank8.items() if not k.startswith("_raw_")}
        out["scope_readouts"]["Ref_KnownUserCSI_2bADC_AFDM"] = {k: v for k, v in c_known_ucsi.items() if not k.startswith("_raw_")}
        out["scope_readouts"]["DegradedSRS_14dB_2bADC_AFDM"] = {k: v for k, v in c_deg_srs.items() if not k.startswith("_raw_")}

    out["scope_readouts"].update(extra_ro)
    out["scope_readouts"]["Runtime_And_Memory_Readout"] = {
        "wall_elapsed_sec": round(time.time() - t_start, 2),
        "workers": workers,
        "cpu_core_hours_est": round((time.time() - t_start) * workers / 3600.0, 3),
        "prop_pool_tensor_mib": round(3 * 64 * 4 * 36864 * 4 / (1024.0 ** 2), 2),
        "clean_broken_baselines": clean_broken,
    }
    out["verdicts"] = verdicts
    out["_audit_raw_vectors"] = _pack_audit_raw_vectors(clean_cells_raw, cells_imp)

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    print(f"\n[{args.split.upper()} COMPLETE in {out['scope_readouts']['Runtime_And_Memory_Readout']['wall_elapsed_sec']}s ({out['scope_readouts']['Runtime_And_Memory_Readout']['cpu_core_hours_est']} core-h)] VERDICTS: {out['verdicts']}", flush=True)


if __name__ == "__main__":
    main()
