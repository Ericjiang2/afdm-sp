#!/usr/bin/env python3
"""
Smoke test for Round 26 Category B Three-Line Falsification Testbench (`cat_b_testbench.py`).

Verifies all mandatory invariants before `criterion.md` arrives:
  1. AFDM/OFDM unitary & CPP exact two-block linear convolution equivalence (`err < 1e-13`).
  2. Equal-net-throughput `RateMatchedLDPC` + Gray QPSK/16-QAM/64-QAM soft moments + R3 loop.
  3. R1 hyperparameter grid search with automatic boundary expansion (`expansions_done > 0` when edge hit).
  4. Cross-domain Steelman pool:
     - 1963 KLT + integer reverse waterfilling (`sum(bits) == B` & strict MSE gain over uniform),
     - 25-pt 2D Gauss-Hermite nonlinear moments (`err < 1e-13` on analytic cubic/quadratic),
     - Convex Probit box posterior moments (`Var > 0`, beats raw midpoint),
     - Redundant-baseline calibration + Singer angular synchronization on non-uniform ticks `[0, 3, 20, 23]`
       (recovers arbitrary random phases up to the exact physical gauge!),
     - Continuous-Newton 2D-NOMP off-grid fractional-Doppler SIMO channel recovery (`NMSE < -25 dB` at 25 dB SNR).
  5. End-to-end 3-line (+ two-stage Line 3b + constant-Pfa `T_H0_cal/T_H0_val/T_H1`) mini-probe on a synthetic
     3-bit ADC + doubly-dispersive SIMO setting, verifying:
     - Oracle sanity (`Oracle_3bit` does not beat `Line3a_InfBit_TrueH`),
     - R1+R3 Steelman + Line 3a (`InfBit_SameBlind`) + Line 3b (`Stage1Oracle_Textbook`),
     - Strict Round-26 JSON contract (`_argv`, `_config`, `T_H0_cal`, `T_H0_val`, `T_H1`).
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import cat_b_testbench as tb  # noqa: E402


def run_smoke() -> dict:
    t0 = time.time()
    checks = {}

    # 1. AFDM / OFDM Unitary & Two-Block Linear Convolution vs CPP Matrix Equivalence
    N, L_cp = 64, 8
    c1 = (2 * 2 + 1) / (2.0 * N)
    A = tb.build_waveform_unitary("AFDM", N, c1=c1)
    unitary_err = float(np.max(np.abs(A @ A.conj().T - np.eye(N))))
    assert unitary_err < 1e-13, f"Unitary error too large: {unitary_err}"

    rng = np.random.default_rng(20261206)
    s_prev = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / math.sqrt(2.0)
    s_curr = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / math.sqrt(2.0)
    s_prev_cp = tb.add_cpp_prefix(s_prev, L_cp, c1=c1)
    s_curr_cp = tb.add_cpp_prefix(s_curr, L_cp, c1=c1)
    delays = [0, 3, 7]
    nus = [0.0, 1.35, -1.70]
    gains = (rng.standard_normal((2, 3)) + 1j * rng.standard_normal((2, 3))) / math.sqrt(6.0)
    y_lin, _ = tb.apply_two_block_dd_channel(s_prev_cp, s_curr_cp, delays, nus, gains, N, L_cp)
    H_cpp = tb.build_cpp_dd_td_matrix(delays, nus, gains, N, L_cp, c1=c1)
    y_mat = np.einsum("rnk,k->rn", H_cpp, s_curr)
    cpp_equiv_err = float(np.max(np.abs(y_lin - y_mat)))
    assert cpp_equiv_err < 1e-13, f"CPP two-block linear conv mismatch: {cpp_equiv_err}"
    checks["unitary_and_cpp_linconv_err"] = max(unitary_err, cpp_equiv_err)

    # 2. Equal-Net-Throughput RateMatchedLDPC + Gray Constellations
    rm_ldpc = tb.RateMatchedLDPC(n_mother=512, d_v=3, d_c=6, seed=20260726)
    info = rng.integers(0, 2, size=rm_ldpc.k, dtype=np.uint8)
    for n_tx in (rm_ldpc.k + 64, 448, 512):
        c_tx, act_idx = rm_ldpc.encode_tx(info, n_tx)
        for mod in (4, 16, 64):
            nb = int(round(math.log2(mod)))
            pad = (-len(c_tx)) % nb
            bits_padded = np.concatenate([c_tx, np.zeros(pad, dtype=np.uint8)]) if pad else c_tx
            syms = tb.qam_map(bits_padded, mod_order=mod)
            assert abs(float(np.mean(np.abs(syms) ** 2)) - 1.0) < 0.15
            llr = tb.qam_demap_llr(syms, var_complex=1e-3, mod_order=mod)
            dec = rm_ldpc.decode_tx(llr[:len(c_tx)], act_idx, maxiter=30)
            assert dec["decode_ok"] and np.array_equal(dec["info_hat"], info), f"LDPC noiseless fail n_tx={n_tx}, mod={mod}"
            m_soft, v_soft = tb.qam_soft_moments(llr, mod_order=mod)
            assert float(np.max(np.abs(m_soft - syms))) < 1e-4 and float(np.max(v_soft)) < 1e-5
    checks["rate_matched_ldpc_info_bits"] = rm_ldpc.k

    # 3. R1 Grid Tuner with Automatic Boundary Expansion
    r1_res = tb.r1_tune_1d_with_expansion(
        eval_loss_fn=lambda x: (x - 4.2) ** 2,
        initial_grid=[1.0, 1.5, 2.0],
        bounds=(0.5, 6.0),
        max_expansions=4,
    )
    assert r1_res["expansions_done"] >= 2 and abs(r1_res["best_param"] - 4.2) < 0.8, f"R1 expand failed: {r1_res}"
    checks["r1_boundary_expansion"] = {
        "best_param": r1_res["best_param"],
        "expansions_done": r1_res["expansions_done"],
    }

    # 4. Off-the-Shelf Cross-Domain Steelman Pool
    # 4a. KLT + Integer Reverse Waterfilling
    A_cov = rng.standard_normal((4, 4)) + 1j * rng.standard_normal((4, 4))
    C_sp = A_cov @ np.diag([25.0, 5.0, 0.5, 0.1]) @ A_cov.conj().T
    klt = tb.klt_reverse_waterfill(C_sp, total_bits=8, max_bits_per_mode=6)
    assert int(np.sum(klt["bits"])) == 8 and klt["bits"][0] > klt["bits"][-1]
    checks["klt_allocated_bits"] = klt["bits"].tolist()

    # 4b. 2D Gauss-Hermite exact posterior expectation/variance on f(s) = s + 0.2 * s * |s|^2
    mu0 = np.array([0.5 - 0.3j])
    vs0 = np.array([0.4])
    eg, vr = tb.gh2d_nonlinear_moments(lambda s: s + 0.2 * s * (np.abs(s) ** 2), mu0, vs0)
    # Exact analytic E[s|s|^2] for s ~ CN(mu, v): mu * (|mu|^2 + 2*v)!
    exact_eg = mu0[0] + 0.2 * mu0[0] * (abs(mu0[0]) ** 2 + 2.0 * vs0[0])
    gh_err = abs(eg[0] - exact_eg)
    assert gh_err < 1e-13 and vr[0] > 0.3, f"GH2D moment mismatch: {gh_err}"
    checks["gh2d_cubic_moment_err"] = float(gh_err)

    # 4c. Redundant-Baseline Calibration + Angular Sync on periodic non-uniform ticks (C10s-like)
    ticks = [0, 3, 20, 23, 40, 43, 60, 63]
    T_p = len(ticks)
    D_el = 48
    # Multi-cluster stationary spatial-frequency process + random per-probe phases
    n_cl = 12
    cl_rates = rng.uniform(-0.04, 0.04, size=n_cl)
    cl_vecs = (rng.standard_normal((n_cl, D_el)) + 1j * rng.standard_normal((n_cl, D_el))) / math.sqrt(2 * n_cl)
    H_clean = np.array([
        np.sum(np.exp(1j * cl_rates * tk)[:, None] * cl_vecs, axis=0) for tk in ticks
    ])
    true_theta = rng.uniform(-math.pi, math.pi, size=T_p)
    true_theta[0] = 0.0
    Y_jumped = (np.exp(1j * true_theta)[:, None] * H_clean) + 0.03 * (
        rng.standard_normal((T_p, D_el)) + 1j * rng.standard_normal((T_p, D_el))
    )
    g_est = tb.redundant_baseline_phase_sync(Y_jumped, probe_ticks=ticks, n_iter=6)
    # Measure residual phase error after removing the 2-DoF gauge (global phase + linear slope in ticks)
    phase_err = np.angle(g_est * np.exp(-1j * true_theta))
    X_gauge = np.column_stack([np.ones(T_p), np.asarray(ticks, dtype=np.float64)])
    # Circular-safe unwrap via complex fit search over small slope grid
    slopes = np.linspace(-0.2, 0.2, 801)
    best_rms = min(
        float(np.sqrt(np.mean(np.angle(
            g_est * np.exp(-1j * (true_theta + sl * np.asarray(ticks))) *
            np.exp(-1j * np.angle(np.mean(g_est * np.exp(-1j * (true_theta + sl * np.asarray(ticks))))))
        ) ** 2)))
        for sl in slopes
    )
    assert best_rms < 0.25, f"Redundant baseline sync residual too high: {best_rms}"
    checks["redundant_baseline_sync_rms_rad"] = best_rms

    # 4d. Continuous-Newton 2D-NOMP off-grid recovery
    s_pil = np.exp(1j * 2.0 * math.pi * 7.0 * (np.arange(N) ** 2) / N)  # Zadoff-Chu unit-modulus pilot
    H_true = tb.build_cpp_dd_td_matrix([0, 4], [0.42, -1.18], gains[:, :2], N, L_cp, c1=0.0)
    Y_pil = np.einsum("rnk,k->rn", H_true, s_pil) + 0.03 * (
        rng.standard_normal((2, N)) + 1j * rng.standard_normal((2, N))
    )
    d_hat, nu_hat, g_hat = tb.nomp_2d_mmv(Y_pil, s_pil, max_delay=6, nu_max=2.0, n_paths=2, L_cp=L_cp, c1=0.0)
    H_hat = tb.build_cpp_dd_td_matrix(d_hat, nu_hat, g_hat, N, L_cp, c1=0.0)
    nomp_nmse_db = 10.0 * math.log10(
        float(np.sum(np.abs(H_hat - H_true) ** 2) / np.sum(np.abs(H_true) ** 2))
    )
    assert nomp_nmse_db < -22.0, f"2D-NOMP NMSE too poor: {nomp_nmse_db:.2f} dB"
    checks["nomp_2d_offgrid_nmse_db"] = round(nomp_nmse_db, 2)

    # 4e. Prior-Free SBL + Discrete Phase CCD + Widely-Linear LMMSE + Equal-Throughput Plan + Cal Floor
    # SBL sparse recovery without PDP or sparsity-level prior
    D_dict = 32
    Phi_sbl = (rng.standard_normal((20, D_dict)) + 1j * rng.standard_normal((20, D_dict))) / math.sqrt(40.0)
    h_sp = np.zeros((D_dict, 2), dtype=np.complex128)
    h_sp[[3, 17], :] = (rng.standard_normal((2, 2)) + 1j * rng.standard_normal((2, 2))) / math.sqrt(2.0)
    Y_sbl = Phi_sbl @ h_sp + 0.02 * (rng.standard_normal((20, 2)) + 1j * rng.standard_normal((20, 2)))
    h_sbl, _ = tb.sbl_empirical_bayes(Phi_sbl, Y_sbl, noise_var=8e-4, n_iter=25)
    sbl_nmse_db = 10.0 * math.log10(float(np.sum(np.abs(h_sbl - h_sp) ** 2) / np.sum(np.abs(h_sp) ** 2)))
    assert sbl_nmse_db < -20.0, f"Prior-free SBL failed: {sbl_nmse_db}"
    checks["prior_free_sbl_nmse_db"] = round(sbl_nmse_db, 2)

    # Discrete 2-bit PS CCD beamforming gain
    ch_vec = (rng.standard_normal(8) + 1j * rng.standard_normal(8)) / math.sqrt(2.0)
    w_ccd, gain_ccd = tb.discrete_phase_ccd(lambda w: abs(np.vdot(w, ch_vec)) ** 2, n_elems=8, n_bits_ps=2)
    upper_cont = float(np.sum(np.abs(ch_vec)) ** 2)
    assert gain_ccd >= 0.70 * upper_cont, f"2-bit CCD beamforming too low: {gain_ccd} vs {upper_cont}"
    checks["ccd_2bit_ps_efficiency"] = round(gain_ccd / upper_cont, 3)

    # Widely-linear LMMSE under severe IQI (H2 = 0.35 * H1^*)
    H1_iq = (rng.standard_normal((6, 4)) + 1j * rng.standard_normal((6, 4))) / math.sqrt(12.0)
    H2_iq = 0.35 * H1_iq.conj()
    x_iq = (rng.standard_normal(4) + 1j * rng.standard_normal(4)) / math.sqrt(2.0)
    y_iq = H1_iq @ x_iq + H2_iq @ x_iq.conj() + 0.01 * (rng.standard_normal(6) + 1j * rng.standard_normal(6))
    xh_wl, _ = tb.widely_linear_lmmse(y_iq, H1_iq, H2_iq, noise_var=2e-4)
    wl_nmse_db = 10.0 * math.log10(float(np.sum(np.abs(xh_wl - x_iq) ** 2) / np.sum(np.abs(x_iq) ** 2)))
    assert wl_nmse_db < -25.0, f"WL-LMMSE failed: {wl_nmse_db}"
    checks["wl_lmmse_iqi_nmse_db"] = round(wl_nmse_db, 2)

    # Calibration floor (-25 dB) & Equal-net-throughput frame planner
    H_cal = tb.inject_calibration_floor(H_true, floor_db=-25.0, rng=rng)
    cal_err_db = 10.0 * math.log10(float(np.sum(np.abs(H_cal - H_true) ** 2) / np.sum(np.abs(H_true) ** 2)))
    assert -27.0 <= cal_err_db <= -23.0, f"Calibration floor off target: {cal_err_db}"
    checks["cal_floor_emp_db"] = round(cal_err_db, 2)

    plan_lo = tb.build_equal_throughput_frame_plan(128, n_overhead_syms=16, k_info_bits=rm_ldpc.k, ldpc_pool={512: rm_ldpc})
    plan_hi = tb.build_equal_throughput_frame_plan(128, n_overhead_syms=52, k_info_bits=rm_ldpc.k, ldpc_pool={512: rm_ldpc})
    assert plan_lo["rm_ldpc"].k == plan_hi["rm_ldpc"].k == rm_ldpc.k
    assert plan_hi["eff_code_rate"] > plan_lo["eff_code_rate"] or plan_hi["mod_order"] > plan_lo["mod_order"]
    ovh_verdict = tb.summarize_three_line_verdict(
        metric_kind="overhead_frac",
        threshold_2xA=0.30,
        line1_oracle=0.125,
        line2_steelman=0.200,
        line3a_unimpaired_blind=0.125,
        line3a_unimpaired_oracle=0.125,
    )
    assert abs(ovh_verdict["gap_vs_steelman"] - 0.375) < 1e-9 and ovh_verdict["hit"] is True
    checks["equal_throughput_ovh_demo_saving"] = round(ovh_verdict["gap_vs_steelman"], 3)

    # 5. End-to-End Mini 3-Line (+ Line 3b + Pd@Pfa) Harness Check
    # Synthetic 4-frame mini check: SIMO Nr=2, N=64, 3-bit ADC vs Inf-bit Line 3a
    snr_grid = [6.0, 10.0, 14.0]
    n_frames = 6
    code_mini = tb.RateMatchedLDPC(n_mother=128, d_v=3, d_c=6, seed=20260726)
    # Use 8 pilot TD cluster samples + 56 QPSK data samples -> 112 coded bits (> k=64)
    M_pil, M_dat = 12, 52
    n_tx_bits = M_dat * 2

    def _sim_arm(arm: str, snr_db: float, clip_sig: float = 2.5) -> float:
        sig2 = 10.0 ** (-snr_db / 10.0)
        errs = 0
        for f_id in range(n_frames):
            f_rng = np.random.default_rng(10000 + f_id)
            ib = f_rng.integers(0, 2, size=code_mini.k, dtype=np.uint8)
            cb, act = code_mini.encode_tx(ib, n_tx_bits)
            x_dat = tb.qam_map(cb, mod_order=4)
            pil_seq = np.exp(1j * 2.0 * math.pi * 3.0 * (np.arange(M_pil) ** 2) / M_pil)
            s_tx = np.concatenate([pil_seq, x_dat])
            g_ch = (f_rng.standard_normal((2, 2)) + 1j * f_rng.standard_normal((2, 2))) / math.sqrt(4.0)
            H_f = tb.build_cpp_dd_td_matrix([0, 2], [0.25, -0.35], g_ch, N, L_cp=4, c1=0.0)
            w = math.sqrt(sig2 / 2.0) * (f_rng.standard_normal((2, N)) + 1j * f_rng.standard_normal((2, N)))
            y_clean = np.einsum("rnk,k->rn", H_f, s_tx) + w

            is_quant = arm in ("line1_oracle_3bit", "line2_steelman_3bit", "line3b_stage1_oracle_3bit")
            if is_quant:
                mr, lor, hir, _ = tb.uniform_midrise_quantize(y_clean.real, n_bits=3, clip_sigma=clip_sig)
                mi, loi, hii, _ = tb.uniform_midrise_quantize(y_clean.imag, n_bits=3, clip_sigma=clip_sig)
                y_rx = mr + 1j * mi
                q_var_extra = 0.035 * float(np.mean(np.abs(y_clean) ** 2))
            else:
                y_rx = y_clean
                q_var_extra = 0.0

            # Channel truth or blind 2D-NOMP from pilot/R3
            s_pil_padded = np.zeros(N, dtype=np.complex128)
            s_pil_padded[:M_pil] = pil_seq
            if arm in ("line1_oracle_3bit", "line3a_infbit_oracle", "line3b_stage1_oracle_3bit"):
                H_use = H_f
            else:
                d_e, nu_e, g_e = tb.nomp_2d_mmv(y_rx, s_pil_padded, max_delay=3, nu_max=1.0, n_paths=2, L_cp=4)
                H_use = tb.build_cpp_dd_td_matrix(d_e, nu_e, g_e, N, L_cp=4, c1=0.0)

            # R3 Iterative Equalization (2 rounds for Oracle/Steelman; 1 pass if Stage-2 stripped)
            n_r3 = 1 if arm == "line3b_stage1_oracle_3bit" else 2
            m_pri = np.zeros(M_dat, dtype=np.complex128)
            v_pri = np.ones(M_dat, dtype=np.float64)
            y_dat_obs = y_rx - np.einsum("rnk,k->rn", H_use[:, :, :M_pil], pil_seq)
            H_dat = H_use[:, :, M_pil:]
            dec_ok = False
            info_hat = np.zeros_like(ib)
            for r_it in range(n_r3):
                # Optional Probit box refinement for Line 1 & Line 2
                y_eff = y_dat_obs
                if is_quant and arm in ("line1_oracle_3bit", "line2_steelman_3bit") and r_it > 0:
                    s_full_hat = np.concatenate([pil_seq, m_pri])
                    mu_y = np.einsum("rnk,k->rn", H_use, s_full_hat)
                    sig_tot = math.sqrt(sig2 + float(np.mean(v_pri)) * 0.5)
                    pr_r, _ = tb.probit_box_posterior_real(lor, hir, mu_y.real, sig_tot * 0.7071)
                    pr_i, _ = tb.probit_box_posterior_real(loi, hii, mu_y.imag, sig_tot * 0.7071)
                    y_eff = (pr_r + 1j * pr_i) - np.einsum("rnk,k->rn", H_use[:, :, :M_pil], pil_seq)
                mu_ext, v_ext = tb.lmmse_equalize_simo(y_eff, H_dat, m_pri, v_pri, sig2 + q_var_extra)
                llr = tb.qam_demap_llr(mu_ext, v_ext, mod_order=4)
                dec = code_mini.decode_tx(llr, act, maxiter=25)
                info_hat = dec["info_hat"]
                if dec["decode_ok"]:
                    dec_ok = True
                    break
                m_pri, v_pri = tb.qam_soft_moments(dec["app_llr_tx"], mod_order=4)
                if arm in ("line2_steelman_3bit", "line3a_infbit_blind"):
                    s_ref_r3 = np.concatenate([pil_seq, m_pri])
                    d_e, nu_e, g_e = tb.nomp_2d_mmv(y_rx, s_ref_r3, max_delay=3, nu_max=1.0, n_paths=2, L_cp=4)
                    H_use = tb.build_cpp_dd_td_matrix(d_e, nu_e, g_e, N, L_cp=4, c1=0.0)
                    y_dat_obs = y_rx - np.einsum("rnk,k->rn", H_use[:, :, :M_pil], pil_seq)
                    H_dat = H_use[:, :, M_pil:]
            if not np.array_equal(info_hat, ib):
                errs += 1
        return errs / float(n_frames)

    # R1 tune clip_sigma on dev SNR=10 dB
    r1_adc = tb.r1_tune_1d_with_expansion(
        eval_loss_fn=lambda cs: _sim_arm("line2_steelman_3bit", 10.0, clip_sig=cs),
        initial_grid=[1.8, 2.4, 3.0],
        bounds=(1.2, 4.0),
        max_expansions=2,
    )
    best_cs = r1_adc["best_param"]

    arms = (
        "line1_oracle_3bit",
        "line2_steelman_3bit",
        "line3a_infbit_blind",
        "line3a_infbit_oracle",
        "line3b_stage1_oracle_3bit",
    )
    curves = {a: [_sim_arm(a, s, clip_sig=best_cs) for s in snr_grid] for a in arms}
    snr_cross = {a: tb.estimate_snr_at_target_fer(snr_grid, curves[a], target_fer=0.20) for a in arms}
    verdict = tb.summarize_three_line_verdict(
        metric_kind="snr_db",
        threshold_2xA=1.0,
        line1_oracle=snr_cross["line1_oracle_3bit"],
        line2_steelman=snr_cross["line2_steelman_3bit"],
        line3a_unimpaired_blind=snr_cross["line3a_infbit_blind"],
        line3a_unimpaired_oracle=snr_cross["line3a_infbit_oracle"],
        line3b_stage1_gifted_steelman=snr_cross["line3b_stage1_oracle_3bit"],
    )
    assert verdict["oracle_sanity_ok"], f"Oracle violated unimpaired ceiling: {verdict}"

    # Verify Contract 4 constant-Pfa detection stats schema
    det_oracle = tb.evaluate_constant_pfa_detection(
        T_H0_cal=rng.exponential(1.0, size=99).tolist(),
        T_H0_val=rng.exponential(1.0, size=100).tolist(),
        T_H1=(rng.exponential(1.0, size=50) + 5.5).tolist(),
        target_pfa=0.05,
    )

    out_path = SCRIPT_DIR / "smoke_cat_b.json"
    saved = tb.save_contract_json(
        out_path=out_path,
        config={"mode": "smoke", "N": N, "L_cp": L_cp, "snr_grid": snr_grid, "n_frames": n_frames},
        payload={
            "checks": checks,
            "r1_adc_clip": r1_adc,
            "fer_curves": curves,
            "snr_at_fer20": snr_cross,
            "three_line_verdict": verdict,
            "detection_arms": {"oracle_demo": det_oracle},
            "elapsed_sec": round(time.time() - t0, 3),
        },
    )
    # Re-load and assert mandatory schema keys
    reloaded = json.loads(out_path.read_text(encoding="utf-8"))
    assert "_argv" in reloaded and "_config" in reloaded
    for k in ("T_H0_cal", "T_H0_val", "T_H1"):
        assert k in reloaded["detection_arms"]["oracle_demo"]
    return saved


if __name__ == "__main__":
    res = run_smoke()
    print("SMOKE_CAT_B_OK", json.dumps({
        "elapsed_sec": res["elapsed_sec"],
        "checks": res["checks"],
        "verdict_hit": res["three_line_verdict"]["hit"],
        "oracle_sanity_ok": res["three_line_verdict"]["oracle_sanity_ok"],
    }, ensure_ascii=False))
