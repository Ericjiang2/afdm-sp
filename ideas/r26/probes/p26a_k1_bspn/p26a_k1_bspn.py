#!/usr/bin/env python3
"""Request p26a_k1_bspn: Does K1's headroom survive under 3GPP TR 38.803 BS phase noise,
and does free-running 15 kHz LO fail even with clutter turned off?

Origin & D18 provenance:
  - Derived from `runner-k` commit `74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763` (`k1_ibfd_shared_lo.py`
    and `k2_sbfd_pll_skirt.py`).
  - Why not called directly via CLI: `k1_ibfd_shared_lo._eval_k1_trial` hardcodes free-running
    `generate_oscillator_phase(..., 15 kHz)` and `P_clut = 10**(cnr_db/10)` without switches for
    `BS_TR38803_61112_28GHz` or `clutter_off`.
  - Reuses `build_k1_numerology`, `ul_receiver_ptrs_r3` verbatim from `k1_ibfd_shared_lo` and
    `tr38803_bs_61112_ssb_psd_linear`, `synth_psd_phase`, `analytical_step_variance_1x` verbatim
    from `k2_sbfd_pll_skirt`.
  - Adds ONLY two switches (`pn_mode` and `clutter_off`), a bit-exact smoke check against `k1_summary.json`
    (`--smoke-repro`), and the pre-registered readout table from `ideas/r26/requests/p26a_k1_bspn.md`.
"""
import os
for _env_k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env_k, "1")

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import sys
import time
from typing import Dict, List, Optional, Sequence

import numpy as np

from class_a_teardown_bench import (
    CONST_16QAM,
    add_cpp,
    generate_oscillator_phase,
    rx_adc_lpf_decim,
    save_r26_json,
    shift_4x_cubic,
    steelman_domtap_isaa,
    steelman_indep_multitap,
    steelman_joint_bem_pa,
    steelman_redundant_cal_angsync,
    tune_r1_grid_auto_expand,
    tx_dac_rrc,
    ula_steering,
)
from k1_ibfd_shared_lo import build_k1_numerology, ul_receiver_ptrs_r3
from k2_sbfd_pll_skirt import (
    analytical_step_variance_1x,
    synth_psd_phase,
    tr38803_bs_61112_ssb_psd_linear,
)
from r26_common_lp import SlotQCLDPCCodec, evaluate_criterion_v2, score_slot_fer

RUNNER_K_COMMIT = "74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763"
_SIG2_CACHE: Dict[str, float] = {}


def _sha256_file(path_str: str) -> str:
    return hashlib.sha256(Path(path_str).read_bytes()).hexdigest()


def _get_pn_rx_params(fs_1x: float, pn_mode: str, f3db_hz: float = 15e3) -> tuple[float, float]:
    Ts = 1.0 / fs_1x
    if pn_mode == "FREE_15kHz":
        return 1.0, 4.0 * math.pi * f3db_hz * Ts
    if pn_mode == "BS_TR38803_61112_28GHz":
        if pn_mode not in _SIG2_CACHE:
            _SIG2_CACHE[pn_mode] = analytical_step_variance_1x(fs_1x, pn_mode, fc_ghz=28.0)
        return math.exp(-2.0 * math.pi * 112e3 * Ts), _SIG2_CACHE[pn_mode]
    raise ValueError(f"Unknown pn_mode={pn_mode}")


def _eval_p26a_trial(args_tup) -> Dict[str, Dict[float, int]]:
    (
        trial_idx, base_seed, snr_grid, cnr_db, pn_mode, clutter_off, M_R, waveform, r1_cfg, run_all_sm
    ) = args_tup
    num = build_k1_numerology(waveform=waveform)
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    AH_mod = num["AH_mod"]
    data_syms, payload_bins = num["data_syms"], num["payload_bins"]
    ul_lags = num["ul_lags"]
    X_tmpl = num["X_tmpl"]
    codec: SlotQCLDPCCodec = num["codec"]

    osr = 4
    Ntot = M * Nsym
    L_lead, L_tail = Nsym, Nsym
    M_len = L_lead + Ntot + L_tail
    n_idx = np.arange(L_lead, L_lead + Ntot)
    pre_lags = np.arange(-8, 0)
    pos_lags = np.arange(0, 23)

    df_hz = 60e3
    fs_1x = N * df_hz
    fs_4x = fs_1x * osr
    Ts = 1.0 / fs_1x
    dt = Ts / osr
    rho_rx, sig2_1x = _get_pn_rx_params(fs_1x, pn_mode, f3db_hz=15e3)
    P_clut = 0.0 if clutter_off else (10.0 ** (cnr_db / 10.0))

    rng = np.random.default_rng(base_seed + trial_idx * 10007)

    # Continuous DL waveform (keep RNG draw identical even when clutter_off=True)
    X_dl = CONST_16QAM[rng.integers(0, 16, size=(N, M + 2))]
    x_dl_1x = add_cpp(AH_mod @ X_dl, Ncp, c1).T.ravel()
    x_dl_4x = tx_dac_rrc(x_dl_1x, osr=osr)
    act_4x = slice(L_lead * osr, (L_lead + Ntot) * osr)
    dl_sc = 1.0 / math.sqrt(float(np.mean(np.abs(x_dl_4x[act_4x]) ** 2)))
    x_dl_1x *= dl_sc
    x_dl_4x *= dl_sc
    if clutter_off:
        x_dl_1x = np.zeros_like(x_dl_1x)
        x_dl_4x = np.zeros_like(x_dl_4x)

    if pn_mode == "FREE_15kHz":
        phi_bs_4x = generate_oscillator_phase(rng, M_len * osr, 4.0 * math.pi * 15e3 * dt)
    elif pn_mode == "BS_TR38803_61112_28GHz":
        phi_bs_4x = synth_psd_phase(rng, M_len * osr, fs_4x, lambda f: tr38803_bs_61112_ssb_psd_linear(f, 28.0))
    else:
        raise ValueError(f"Unknown pn_mode={pn_mode}")
    phi_bs_1x = phi_bs_4x[::osr]

    Q_c = 5
    taus = np.sort(np.array([2.2, 5.1, 8.4, 11.7, 14.6]) + rng.uniform(-0.4, 0.4, size=Q_c))
    pw = np.exp(-0.10 * np.arange(Q_c))
    pw /= np.sum(pw)
    th_c = np.linspace(-1.0, 1.0, Q_c) + rng.uniform(-0.08, 0.08, size=Q_c)
    Y_clut_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
    Y_clut_nopn_4x = np.zeros((M_R, M_len * osr), dtype=np.complex128)
    for q in range(Q_c):
        tau_4x = taus[q] * osr
        cq = math.sqrt(P_clut * pw[q] / 2.0) * (rng.standard_normal() + 1j * rng.standard_normal()) * ula_steering(M_R, th_c[q])
        if not clutter_off:
            idx_f = np.arange(M_len * osr) - tau_4x
            i0 = np.clip(np.floor(idx_f).astype(int), 0, M_len * osr - 1)
            i1 = np.clip(i0 + 1, 0, M_len * osr - 1)
            fr = idx_f - np.floor(idx_f)
            ph_del = (1.0 - fr) * phi_bs_4x[i0] + fr * phi_bs_4x[i1]
            sh_x = shift_4x_cubic(x_dl_4x, tau_4x)
            Y_clut_4x += cq[:, None] * (sh_x * np.exp(1j * (ph_del - phi_bs_4x)))[None, :]
            Y_clut_nopn_4x += cq[:, None] * sh_x[None, :]
    if clutter_off:
        Y_clut = np.zeros((M_R, Ntot), dtype=np.complex128)
        Y_clut_nopn = np.zeros((M_R, Ntot), dtype=np.complex128)
    else:
        Y_clut = np.array([rx_adc_lpf_decim(Y_clut_4x[r], osr=osr)[n_idx] for r in range(M_R)])
        Y_clut_nopn = np.array([rx_adc_lpf_decim(Y_clut_nopn_4x[r], osr=osr)[n_idx] for r in range(M_R)])

    info_bits, pay_syms = codec.encode_slot(rng)
    X_ul_true = X_tmpl.copy()
    pay_mat = pay_syms.reshape(len(data_syms), len(payload_bins)).T
    for idx_m, m in enumerate(data_syms):
        X_ul_true[payload_bins, m] = pay_mat[:, idx_m]
    s_ul_unit = np.hstack([add_cpp(AH_mod @ X_ul_true[:, m], Ncp, c1) for m in range(M)])
    s_ul_pad = np.concatenate([np.zeros(8, dtype=np.complex128), s_ul_unit])

    H_ul_true = np.zeros((M_R, len(ul_lags)), dtype=np.complex128)
    for lp in range(len(ul_lags)):
        th_u = float(rng.uniform(-0.85, 0.85))
        g_u = (rng.standard_normal() + 1j * rng.standard_normal()) / math.sqrt(2.0 * len(ul_lags))
        H_ul_true[:, lp] = g_u * ula_steering(M_R, th_u)
    Y_ul_unit = np.zeros((M_R, Ntot), dtype=np.complex128)
    for lp_i, lp in enumerate(ul_lags):
        Y_ul_unit += H_ul_true[:, lp_i : lp_i + 1] * s_ul_pad[8 + np.arange(Ntot) - int(lp)][None, :]
    Y_ul_imp_unit = Y_ul_unit * np.exp(-1j * phi_bs_1x[n_idx])[None, :]

    W_th = (rng.standard_normal((M_R, Ntot)) + 1j * rng.standard_normal((M_R, Ntot))) / math.sqrt(2.0)

    if clutter_off:
        S_u_imp = np.zeros((1, Ntot), dtype=np.complex128)
        S_u_cln = np.zeros((1, Ntot), dtype=np.complex128)
        S_u_imp_pinv = np.zeros((Ntot, 1), dtype=np.complex128)
        S_u_cln_pinv = np.zeros((Ntot, 1), dtype=np.complex128)
    else:
        S_u_imp_list, S_u_cln_list = [], []
        idx_4x_all = np.arange(M_len * osr)
        for l4 in range(0, 68):
            il = np.clip(idx_4x_all - l4, 0, M_len * osr - 1)
            S_u_imp_list.append(rx_adc_lpf_decim(x_dl_4x[il] * np.exp(1j * (phi_bs_4x[il] - phi_bs_4x)), osr=osr)[n_idx])
            S_u_cln_list.append(rx_adc_lpf_decim(x_dl_4x[il], osr=osr)[n_idx])
        for l1 in pre_lags:
            S_u_imp_list.append(x_dl_1x[n_idx - int(l1)] * np.exp(1j * (phi_bs_1x[n_idx - int(l1)] - phi_bs_1x[n_idx])))
            S_u_cln_list.append(x_dl_1x[n_idx - int(l1)])
        S_u_imp = np.array(S_u_imp_list)
        S_u_cln = np.array(S_u_cln_list)
        S_u_imp_pinv = S_u_imp.conj().T @ np.linalg.pinv(S_u_imp @ S_u_imp.conj().T + 1e-4 * np.eye(len(S_u_imp)))
        S_u_cln_pinv = S_u_cln.conj().T @ np.linalg.pinv(S_u_cln @ S_u_cln.conj().T + 1e-4 * np.eye(len(S_u_cln)))

    def run_steelman_variant(sm_name: str, Y_obs: np.ndarray, P_ul: float, true_data: Optional[np.ndarray] = None) -> int:
        Y_ul_sub = np.zeros_like(Y_obs)
        dec_fin = None
        for out_it in range(2):
            Y_cl_in = Y_obs - Y_ul_sub
            if sm_name == "S1_MultiTapLS":
                Y_cl_res = Y_cl_in - (Y_cl_in @ S_u_cln_pinv) @ S_u_cln
                ph_ul = np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S2_CommonWiener_BEM":
                Y_cl_res, ph_f = steelman_joint_bem_pa(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, sig2_1x, pre_lags=pre_lags, bem_order=int(r1_cfg["bem_order"])
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s2_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S3_DomTap":
                Y_cl_res, ph_f = steelman_domtap_isaa(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x, pre_lags=pre_lags, damp=float(r1_cfg["dom_damp"])
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s3_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S4_IndepTapFusion":
                Y_cl_res, ph_f = steelman_indep_multitap(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x, pre_lags=pre_lags, k_taps=int(r1_cfg["k_taps"]), damp=0.85
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s4_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            elif sm_name == "S5_RedCal_AngSync_X7":
                Y_cl_res, ph_f, _ = steelman_redundant_cal_angsync(
                    Y_cl_in, x_dl_1x, n_idx, pos_lags, L_lead, rho_rx, sig2_1x, pre_lags=pre_lags, k_taps=int(r1_cfg.get("k_taps_x7", 5)), win_half=int(r1_cfg.get("win_half", 3))
                )
                ph_ul = ph_f[n_idx] if r1_cfg.get("s5_ul_transfer", True) else np.zeros(Ntot, dtype=np.float64)
            else:
                raise ValueError(f"Unknown sm_name={sm_name}")

            Y_for_ul = Y_cl_res + Y_ul_sub
            dec_fin, Y_ul_sub = ul_receiver_ptrs_r3(
                Y_for_ul, ph_ul, num, P_ul, sig2_1x, n_r3_rounds=2 if out_it == 0 else 3, true_X_ul=true_data
            )
        return score_slot_fer(dec_fin, info_bits)

    chosen_sm = str(r1_cfg["best_sm"])
    out_res: Dict[str, Dict[float, int]] = {}

    for snr_db in snr_grid:
        P_ul = 10.0 ** (float(snr_db) / 10.0)
        sqP = math.sqrt(P_ul)
        Y_imp = Y_clut + sqP * Y_ul_imp_unit + W_th
        Y_ctl = Y_clut_nopn + sqP * Y_ul_unit + W_th

        if run_all_sm:
            sm_list = (run_all_sm,) if isinstance(run_all_sm, str) else (
                "S1_MultiTapLS", "S2_CommonWiener_BEM", "S3_DomTap", "S4_IndepTapFusion", "S5_RedCal_AngSync_X7"
            )
            for sm in sm_list:
                out_res.setdefault(sm, {})[float(snr_db)] = run_steelman_variant(sm, Y_imp, P_ul)
            continue

        Y_u_sub = np.zeros_like(Y_imp)
        dec_u = None
        for out_it in range(2):
            Y_u_cl = Y_imp - Y_u_sub
            Y_u_for_ul = (Y_u_cl - (Y_u_cl @ S_u_imp_pinv) @ S_u_imp) + Y_u_sub
            dec_u, Y_u_sub = ul_receiver_ptrs_r3(Y_u_for_ul, phi_bs_1x[n_idx], num, P_ul, 0.0, n_r3_rounds=2 if out_it == 0 else 3)
        fe_u = score_slot_fer(dec_u, info_bits)

        fe_c = run_steelman_variant(chosen_sm, Y_ctl, P_ul)
        Y_uc_sub = np.zeros_like(Y_ctl)
        dec_uc = None
        for out_it in range(2):
            Y_uc_cl = Y_ctl - Y_uc_sub
            Y_uc_for_ul = (Y_uc_cl - (Y_uc_cl @ S_u_cln_pinv) @ S_u_cln) + Y_uc_sub
            dec_uc, Y_uc_sub = ul_receiver_ptrs_r3(Y_uc_for_ul, np.zeros(Ntot), num, P_ul, 0.0, n_r3_rounds=2 if out_it == 0 else 3)
        fe_uc = score_slot_fer(dec_uc, info_bits)

        fe_s = run_steelman_variant(chosen_sm, Y_imp, P_ul)
        fe_d = run_steelman_variant(chosen_sm, Y_imp, P_ul, true_data=X_ul_true)
        fe_x7 = fe_s if chosen_sm == "S5_RedCal_AngSync_X7" else run_steelman_variant("S5_RedCal_AngSync_X7", Y_imp, P_ul)

        for k_arm, val in (
            ("U_imp", fe_u), ("S_imp", fe_s), ("C_clean_S", fe_c), ("U_clean", fe_uc),
            ("D_true_data", fe_d), ("S5_RedCal_AngSync_X7", fe_x7),
        ):
            out_res.setdefault(k_arm, {})[float(snr_db)] = int(val)

    return out_res


def _tune_r1_k1(
    pn_mode: str,
    clutter_off: bool,
    n_tune: int,
    seed_tune: int,
    tune_snrs: Sequence[float],
    M_R: int,
    map_trials,
) -> Dict[str, object]:
    r1_base = {
        "bem_order": 24, "dom_damp": 0.85, "k_taps": 5, "k_taps_x7": 5, "win_half": 3,
        "s2_ul_transfer": True, "s3_ul_transfer": True, "s4_ul_transfer": True, "s5_ul_transfer": True,
        "best_sm": "S4_IndepTapFusion",
    }
    if clutter_off:
        r1_base["best_sm"] = "S1_MultiTapLS"
        for k in ("s2_ul_transfer", "s3_ul_transfer", "s4_ul_transfer", "s5_ul_transfer"):
            r1_base[k] = False
        return {"skipped_reason": "clutter_off_x_dl_zero_all_sm_identical_to_S1", "frozen_r1_cfg": r1_base}

    def eval_r1_cfg(cfg_override: Dict[str, object], target_arm: str) -> float:
        cfg_try = {**r1_base, **cfg_override}
        tasks = [(i, seed_tune, tune_snrs, 40.0, pn_mode, False, M_R, "OFDM", cfg_try, target_arm) for i in range(n_tune)]
        rows = map_trials(tasks)
        return float(np.mean([r[target_arm][s] for r in rows for s in tune_snrs]))

    r1_bem = tune_r1_grid_auto_expand(
        lambda d: eval_r1_cfg({"bem_order": int(d)}, "S2_CommonWiener_BEM"),
        init_grid=[12, 24, 48],
        expand_low=lambda lo: int(lo // 2) if lo >= 8 else None,
        expand_high=lambda hi: int(hi + 24) if hi < 120 else None,
    )
    r1_base["bem_order"] = int(r1_bem["best_param"])

    r1_damp = tune_r1_grid_auto_expand(
        lambda dm: eval_r1_cfg({"dom_damp": float(dm)}, "S3_DomTap"),
        init_grid=[0.55, 0.75, 0.90],
        expand_low=lambda lo: round(lo - 0.15, 2) if lo >= 0.35 else None,
        expand_high=lambda hi: round(hi + 0.05, 2) if hi <= 0.93 else None,
    )
    r1_base["dom_damp"] = float(r1_damp["best_param"])

    r1_ktaps = tune_r1_grid_auto_expand(
        lambda k: eval_r1_cfg({"k_taps": int(k)}, "S4_IndepTapFusion"),
        init_grid=[2, 5, 8],
        expand_low=lambda lo: 1 if lo == 2 else None,
        expand_high=lambda hi: int(hi + 4) if hi < 20 else None,
    )
    r1_base["k_taps"] = int(r1_ktaps["best_param"])

    r1_kx7 = tune_r1_grid_auto_expand(
        lambda k: eval_r1_cfg({"k_taps_x7": int(k)}, "S5_RedCal_AngSync_X7"),
        init_grid=[3, 5, 8],
        expand_low=lambda lo: 2 if lo == 3 else None,
        expand_high=lambda hi: int(hi + 4) if hi < 20 else None,
    )
    r1_base["k_taps_x7"] = int(r1_kx7["best_param"])

    r1_win = tune_r1_grid_auto_expand(
        lambda w: eval_r1_cfg({"win_half": int(w)}, "S5_RedCal_AngSync_X7"),
        init_grid=[1, 3, 6],
        expand_high=lambda hi: int(hi + 3) if hi < 15 else None,
    )
    r1_base["win_half"] = int(r1_win["best_param"])

    for ul_sw_key, sm_key in (
        ("s2_ul_transfer", "S2_CommonWiener_BEM"),
        ("s3_ul_transfer", "S3_DomTap"),
        ("s4_ul_transfer", "S4_IndepTapFusion"),
        ("s5_ul_transfer", "S5_RedCal_AngSync_X7"),
    ):
        sc_t = eval_r1_cfg({ul_sw_key: True}, sm_key)
        sc_f = eval_r1_cfg({ul_sw_key: False}, sm_key)
        r1_base[ul_sw_key] = bool(sc_t <= sc_f)

    tasks_all = [(i, seed_tune, tune_snrs, 40.0, pn_mode, False, M_R, "OFDM", r1_base, True) for i in range(n_tune)]
    rows_all = map_trials(tasks_all)
    all_sm_pool = ("S1_MultiTapLS", "S2_CommonWiener_BEM", "S3_DomTap", "S4_IndepTapFusion", "S5_RedCal_AngSync_X7")
    sm_tune_scores = {
        sm: float(np.mean([r[sm][s] for r in rows_all for s in tune_snrs]))
        for sm in all_sm_pool
    }
    r1_base["best_sm"] = min(sm_tune_scores, key=sm_tune_scores.get)
    return {
        "tune_snrs": list(tune_snrs),
        "bem_order": r1_bem,
        "dom_damp": r1_damp,
        "k_taps": r1_ktaps,
        "k_taps_x7": r1_kx7,
        "win_half_x7": r1_win,
        "sm_tune_scores": sm_tune_scores,
        "frozen_r1_cfg": r1_base,
    }


def _collect_arms(rows, snrs: Sequence[float]):
    arms = list(rows[0].keys())
    return {a: {float(s): [int(r[a][float(s)]) for r in rows] for s in snrs} for a in arms}


def run_smoke_repro(k1_json_path: str, workers: int, out_json: str) -> Dict[str, object]:
    """Bit-exact reproduction gate against `runner-k`'s `k1_summary.json` under `FREE_15kHz` + `+40 dB` clutter."""
    t0 = time.time()
    ref = json.loads(Path(k1_json_path).read_text())

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_p26a_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_p26a_trial, tasks))

    r1_res = _tune_r1_k1("FREE_15kHz", False, 16, 20266101, [17.0, 21.0], 4, map_trials)
    r1_cfg = r1_res["frozen_r1_cfg"]
    ref_cfg = ref["r1_tuning"]["frozen_r1_cfg"]

    check_snrs = [1.0, 3.0, 13.0, 15.0]
    eval_rows = map_trials([(i, 20267101, check_snrs, 40.0, "FREE_15kHz", False, 4, "OFDM", r1_cfg, False) for i in range(220)])
    acc = _collect_arms(eval_rows, check_snrs)

    mismatches = []
    if r1_cfg != ref_cfg:
        mismatches.append({"stage": "r1_frozen_cfg", "got": r1_cfg, "expected": ref_cfg})

    got_counts = {}
    exp_counts = {}
    for s in check_snrs:
        sk = f"{s:.1f}dB"
        ref_row = ref["primary_ofdm_cnr40"]["curves"][sk]["err_counts"]
        exp_counts[sk] = ref_row
        got_counts[sk] = {}
        for arm_k, exp_v in ref_row.items():
            got_v = int(np.sum(acc[arm_k][s]))
            got_counts[sk][arm_k] = got_v
            if got_v != int(exp_v):
                mismatches.append({"snr": sk, "arm": arm_k, "got": got_v, "expected": int(exp_v)})

    smoke_ok = len(mismatches) == 0
    payload = {
        "mode": "smoke_repro_k1",
        "runner_k_commit": RUNNER_K_COMMIT,
        "elapsed_sec": round(time.time() - t0, 2),
        "smoke_ok": smoke_ok,
        "r1_tuning": r1_res,
        "got_err_counts": got_counts,
        "expected_err_counts": exp_counts,
        "mismatches": mismatches,
    }
    save_r26_json(out_json, payload, config={"mode": "smoke_repro_k1", "workers": workers, "runner_k_commit": RUNNER_K_COMMIT}, has_pd_gate=False)
    print(json.dumps({"smoke_ok": smoke_ok, "elapsed_sec": payload["elapsed_sec"], "got_err_counts": got_counts, "mismatches": mismatches}, indent=2))
    if not smoke_ok:
        print("SMOKE_MISMATCH: status question", file=sys.stderr)
        sys.exit(2)
    return payload


def run_p26a_full(workers: int, n_tune: int, n_eval_bs: int, n_eval_clut_off: int, out_json: str) -> Dict[str, object]:
    t0 = time.time()
    snr_grid = [1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0, 17.0, 19.0, 21.0, 23.0]
    seed_tune_bs = 20266201
    seed_eval_bs = 20267201
    seed_eval_clut_off = 20268201

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_p26a_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_p26a_trial, tasks))

    # 1. Primary p26a run: K1 testbed with TR 38.803 §6.1.11.2 BS Model 2 (28 GHz)
    # Include both transition SNRs [5, 7, 9, 11] and floor SNRs [17, 21] so R1 never ties on 0/16 errors at high SNR.
    tune_snrs_bs = [5.0, 7.0, 9.0, 11.0, 17.0, 21.0]
    r1_bs = _tune_r1_k1("BS_TR38803_61112_28GHz", False, n_tune, seed_tune_bs, tune_snrs_bs, 4, map_trials)
    cfg_bs = r1_bs["frozen_r1_cfg"]
    rows_bs = map_trials([(i, seed_eval_bs, snr_grid, 40.0, "BS_TR38803_61112_28GHz", False, 4, "OFDM", cfg_bs, False) for i in range(n_eval_bs)])
    acc_bs = _collect_arms(rows_bs, snr_grid)
    verdict_bs = evaluate_criterion_v2(
        snr_grid, acc_bs["U_imp"], acc_bs["S_imp"], acc_bs["C_clean_S"],
        fer_u_ctl=acc_bs["U_clean"], fer_d_imp=acc_bs["D_true_data"],
        thr_db=1.0, thr_ratio=5.0, min_n_frames=min(200, n_eval_bs),
    )
    verdict_bs_x7 = evaluate_criterion_v2(
        snr_grid, acc_bs["U_imp"], acc_bs["S5_RedCal_AngSync_X7"], acc_bs["C_clean_S"],
        fer_u_ctl=acc_bs["U_clean"], fer_d_imp=acc_bs["D_true_data"],
        thr_db=1.0, thr_ratio=5.0, min_n_frames=min(200, n_eval_bs),
    )

    # 2. Clutter-off readout (11:56 addition): FREE_15kHz, clutter_off=True, N=80 paired frames
    r1_co = _tune_r1_k1("FREE_15kHz", True, n_tune, seed_tune_bs + 50, [17.0, 21.0], 4, map_trials)
    cfg_co = r1_co["frozen_r1_cfg"]
    rows_co = map_trials([(i, seed_eval_clut_off, snr_grid, 0.0, "FREE_15kHz", True, 4, "OFDM", cfg_co, False) for i in range(n_eval_clut_off)])
    acc_co = _collect_arms(rows_co, snr_grid)
    verdict_co = evaluate_criterion_v2(
        snr_grid, acc_co["U_imp"], acc_co["S_imp"], acc_co["C_clean_S"],
        fer_u_ctl=acc_co["U_clean"], fer_d_imp=acc_co["D_true_data"],
        thr_db=1.0, thr_ratio=5.0, min_n_frames=n_eval_clut_off,
    )

    # Pre-registered decision table evaluation (`ideas/r26/requests/p26a_k1_bspn.md` lines 25-35)
    u_ctl_bs = verdict_bs.get("snr_at_0.1", {}).get("U_clean")
    c_ctl_bs = verdict_bs.get("snr_at_0.1", {}).get("C_clean_S")
    u_check_bs_diff = (float(u_ctl_bs - c_ctl_bs) if (u_ctl_bs is not None and c_ctl_bs is not None) else None)
    u_check_bs_ok = bool(u_check_bs_diff is not None and abs(u_check_bs_diff) <= 0.30)

    if u_check_bs_diff is None:
        bs_table_verdict = "判读作废（无相噪时 U 或 C 未在网格内跨过 FER=0.1）"
    elif not u_check_bs_ok:
        bs_table_verdict = "判读作废（无相噪时 U 与 C 在 FER=0.1 处相差 > 0.3 dB）"
    elif verdict_bs["readout_mode"] == "performance_snr_at_fer_0.1":
        hr = float(verdict_bs["headroom_s_vs_u_db"])
        nhr = float(verdict_bs["net_headroom_s_vs_c_db"])
        hr_lo = verdict_bs["headroom_s_vs_u_ci95"][0]
        nhr_lo = verdict_bs["net_headroom_s_vs_c_ci95"][0]
        if hr >= 1.0 and nhr >= 1.0 and hr_lo is not None and nhr_lo is not None and hr_lo >= 0.5 and nhr_lo >= 0.5:
            bs_table_verdict = "余量还在"
        elif hr < 0.5 or nhr < 0.5:
            bs_table_verdict = "余量不在"
        else:
            bs_table_verdict = "其间"
    else:
        # Per Sol audit: p26a_k1_bspn.md lines 25-31 defines `余量还在` / `余量不在` strictly via dB differences at FER=0.1;
        # any non-crossing mode falls into `其间` rather than relabelling floor ratios.
        bs_table_verdict = f"其间（未形成 FER=0.1 性能交点，模式={verdict_bs['readout_mode']}）"

    u_ctl_co = verdict_co.get("snr_at_0.1", {}).get("U_clean")
    c_ctl_co = verdict_co.get("snr_at_0.1", {}).get("C_clean_S")
    u_check_co_diff = (float(u_ctl_co - c_ctl_co) if (u_ctl_co is not None and c_ctl_co is not None) else None)
    u_check_co_ok = bool(u_check_co_diff is not None and abs(u_check_co_diff) <= 0.30)

    snr_s_co = verdict_co.get("snr_at_0.1", {}).get("S_imp")
    snr_u_co = verdict_co.get("snr_at_0.1", {}).get("U_imp")
    s_co_never_reaches_0p1 = all(float(row["S_imp"]) > 0.10 for row in verdict_co["curves"].values())
    if u_check_co_diff is None:
        co_table_verdict = "判读作废（无相噪时 U 或 C 未在网格内跨过 FER=0.1）"
    elif not u_check_co_ok:
        co_table_verdict = "判读作废（无相噪时 U 与 C 在 FER=0.1 处相差 > 0.3 dB）"
    elif s_co_never_reaches_0p1:
        co_table_verdict = "S 到不了 0.1（仍 ≥ 1.0 dB 分支：K1 的命中至少有一部分不是多延迟杂波造成的，K1 不能当作 h05 机制的独立复现）"
    elif snr_s_co is not None and snr_u_co is not None:
        gap_co = float(snr_s_co - snr_u_co)
        if gap_co >= 1.0:
            co_table_verdict = "S 对 U 仍 ≥ 1.0 dB（K1 的命中至少有一部分不是多延迟杂波造成的，K1 不能当作 h05 机制的独立复现）"
        elif gap_co < 0.5:
            co_table_verdict = "S 对 U < 0.5 dB（K1 的余量确实来自杂波这一项）"
        else:
            co_table_verdict = "其间（0.5 dB ≤ S 对 U < 1.0 dB）"
    else:
        co_table_verdict = "判读受阻（S 或 U 在最低网格点已 <= 0.10 或上界未过 0.10，需查原始曲线）"

    here = Path(__file__).resolve().parent
    mod_hashes = {
        Path(__file__).name: _sha256_file(__file__),
    }
    for dep_mod in ("k1_ibfd_shared_lo.py", "k2_sbfd_pll_skirt.py", "r26_common_lp.py", "class_a_teardown_bench.py"):
        for cand_dir in [here] + [Path(p) for p in sys.path if p]:
            cp = cand_dir / dep_mod
            if cp.is_file():
                mod_hashes[dep_mod] = _sha256_file(str(cp))
                break

    payload = {
        "request": "p26a_k1_bspn",
        "runner_k_commit": RUNNER_K_COMMIT,
        "elapsed_sec": round(time.time() - t0, 2),
        "bs_tr38803_61112_cnr40": {
            "r1_tuning": r1_bs,
            "verdict": verdict_bs,
            "diagnostic_x7_angsync": verdict_bs_x7,
            "u_clean_minus_c_db": u_check_bs_diff,
            "u_check_le_0p3db": u_check_bs_ok,
            "pre_registered_verdict": bs_table_verdict,
        },
        "free15khz_clutter_off": {
            "r1_tuning": r1_co,
            "verdict": verdict_co,
            "u_clean_minus_c_db": u_check_co_diff,
            "u_check_le_0p3db": u_check_co_ok,
            "pre_registered_verdict": co_table_verdict,
        },
    }
    cfg = {
        "runner_k_commit": RUNNER_K_COMMIT,
        "N": 256, "Ncp": 20, "M": 12, "df_hz": 60e3, "fc_ghz": 28.0, "M_R": 4,
        "snr_grid": snr_grid,
        "n_tune": n_tune, "n_eval_bs": n_eval_bs, "n_eval_clut_off": n_eval_clut_off, "workers": workers,
        "seed_tune_bs": seed_tune_bs, "seed_eval_bs": seed_eval_bs, "seed_eval_clut_off": seed_eval_clut_off,
        "tune_snrs_bs": tune_snrs_bs,
        "sha256": mod_hashes,
    }
    save_r26_json(out_json, payload, config=cfg, has_pd_gate=False)
    return payload


def _fmt_opt_db(val: Optional[float]) -> str:
    return f"{val:+.4f} dB" if val is not None else "None"


def print_readout(out_json: str) -> None:
    d = json.loads(Path(out_json).read_text())
    bs = d["bs_tr38803_61112_cnr40"]
    vb = bs["verdict"]
    co = d["free15khz_clutter_off"]
    vc = co["verdict"]

    print("=== p26a_k1_bspn READOUT ===")
    print(f"runner-k base commit: {d['runner_k_commit']} | elapsed_sec: {d['elapsed_sec']}")
    print("\n[1] K1 under TR 38.803 §6.1.11.2 BS Model 2 (fc=28 GHz, CNR=+40 dB, OFDM, N=220)")
    print(f"  R1 selected steelman : {bs['r1_tuning']['frozen_r1_cfg']['best_sm']} | tune scores: {bs['r1_tuning'].get('sm_tune_scores')}")
    print(f"  U clean check        : U_clean - C_clean_S = {_fmt_opt_db(bs['u_clean_minus_c_db'])} (<= 0.3 dB: {bs['u_check_le_0p3db']})")
    print(f"  readout_mode         : {vb['readout_mode']}")
    print(f"  SNR@0.1              : {vb.get('snr_at_0.1')}")
    if "headroom_s_vs_u_db" in vb:
        print(f"  headroom (S - U)     : {_fmt_opt_db(vb['headroom_s_vs_u_db'])}  95% CI {vb['headroom_s_vs_u_ci95']}")
        print(f"  net headroom (S - C) : {_fmt_opt_db(vb['net_headroom_s_vs_c_db'])}  95% CI {vb['net_headroom_s_vs_c_ci95']}")
        print(f"  diag (D - U)         : {_fmt_opt_db(vb.get('diag_d_minus_u_db'))}")
    if "top2_points" in vb:
        print(f"  top2_points          : {vb['top2_points']}")
    print(f"  X7 diagnostic S5     : mode={bs['diagnostic_x7_angsync']['readout_mode']} snr@0.1={bs['diagnostic_x7_angsync'].get('snr_at_0.1')}")
    print(f"  -> PRE-REGISTERED VERDICT (Readout 1): {bs['pre_registered_verdict']}")

    print("\n[2] K1 Free-Running 15 kHz LO with Clutter OFF (OFDM, N=80)")
    print(f"  U clean check        : U_clean - C_clean_S = {_fmt_opt_db(co['u_clean_minus_c_db'])} (<= 0.3 dB: {co['u_check_le_0p3db']})")
    print(f"  readout_mode         : {vc['readout_mode']}")
    print(f"  SNR@0.1              : {vc.get('snr_at_0.1')}")
    if "headroom_s_vs_u_db" in vc:
        print(f"  headroom (S - U)     : {_fmt_opt_db(vc['headroom_s_vs_u_db'])}  95% CI {vc['headroom_s_vs_u_ci95']}")
        print(f"  net headroom (S - C) : {_fmt_opt_db(vc['net_headroom_s_vs_c_db'])}  95% CI {vc['net_headroom_s_vs_c_ci95']}")
        print(f"  diag (D - U)         : {_fmt_opt_db(vc.get('diag_d_minus_u_db'))}")
    if "top2_points" in vc:
        print(f"  top2_points          : {vc['top2_points']}")
    print(f"  -> PRE-REGISTERED VERDICT (Readout 2): {co['pre_registered_verdict']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("smoke", "run", "readout"))
    ap.add_argument("--k1-json", type=str, default="k1_summary.json")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--n-tune", type=int, default=16)
    ap.add_argument("--n-eval", type=int, default=220)
    ap.add_argument("--n-clutter-off", type=int, default=80)
    ap.add_argument("--out", type=str, required=True)
    args = ap.parse_args()

    if args.mode == "smoke":
        run_smoke_repro(args.k1_json, args.workers, args.out)
    elif args.mode == "run":
        run_p26a_full(args.workers, args.n_tune, args.n_eval, args.n_clutter_off, args.out)
        print_readout(args.out)
    elif args.mode == "readout":
        print_readout(args.out)


if __name__ == "__main__":
    main()
