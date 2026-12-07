#!/usr/bin/env python3
"""Request p26b_k3_pngrade: Does K3's hit survive under TR 38.803 BS or UE phase-noise models?

Origin & D18 provenance:
  - Derived from `runner-k` commit `74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763` (`k3_twohop_relay_pn.py`
    and `k2_sbfd_pll_skirt.py`).
  - Why not called directly via CLI: `k3_twohop_relay_pn._eval_k3_trial` hardcodes free-running
    `generate_oscillator_phase(rng, Ntot, sig2_1x)` without a phase-noise model switch.
  - Reuses `D1_LAGS`, `D2_LAGS`, `_run_u_oracle_k3`, `_run_s_steelman_k3` verbatim from `k3_twohop_relay_pn`,
    and `tr38803_bs_61112_ssb_psd_linear`, `tr38803_ue_6110_ssb_psd_linear`, `synth_psd_phase`,
    `analytical_step_variance_1x` verbatim from `k2_sbfd_pll_skirt`.
  - Adds ONLY the `pn_mode` switch (`FREE_15kHz` / `BS_TR38803_61112_28GHz` / `UE_TR38803_6110_28GHz`),
    a bit-exact smoke check against `k3_summary.json`, and the pre-registered readout table from
    `ideas/r26/requests/p26b_k3_pngrade.md`.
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
from typing import Dict, Optional, Sequence

import numpy as np

from class_a_teardown_bench import (
    add_cpp,
    generate_oscillator_phase,
    save_r26_json,
    tune_r1_grid_auto_expand,
)
from k1_ibfd_shared_lo import build_k1_numerology
from k2_sbfd_pll_skirt import (
    synth_psd_phase,
    tr38803_bs_61112_ssb_psd_linear,
    tr38803_ue_6110_ssb_psd_linear,
)
from k3_twohop_relay_pn import D1_LAGS, D2_LAGS, _run_s_steelman_k3, _run_u_oracle_k3
from r26_common_lp import SlotQCLDPCCodec, evaluate_criterion_v2, score_slot_fer

RUNNER_K_COMMIT = "74fd2016ea8d9fbeae7ff36b23f9c3ff4a7e2763"
_SIG2_CACHE: Dict[str, float] = {}


def _sha256_file(path_str: str) -> str:
    return hashlib.sha256(Path(path_str).read_bytes()).hexdigest()


def _exact_1x_synth_step_variance(length: int, fs_1x: float, pn_mode: str) -> float:
    """Exact discrete-time 1x step variance `E[(phi[n+1]-phi[n])^2]` matching `synth_psd_phase(rng, length, fs_1x, psd_fn)`
    on its exact `L_fft` rfft frequency grid (fixes 4x-Nyquist integration overestimate flagged by Sol audit).
    """
    L_fft = 1 << int(math.ceil(math.log2(max(length * 2, 4096))))
    freqs = np.fft.rfftfreq(L_fft, d=1.0 / fs_1x)
    if pn_mode == "BS_TR38803_61112_28GHz":
        S = tr38803_bs_61112_ssb_psd_linear(freqs, fc_ghz=28.0)
    elif pn_mode == "UE_TR38803_6110_28GHz":
        S = tr38803_ue_6110_ssb_psd_linear(freqs, fc_ghz=28.0)
    else:
        raise ValueError(f"Unknown pn_mode={pn_mode}")
    S[0] = 0.0
    w = 4.0 * (np.sin(np.pi * freqs / fs_1x) ** 2)
    if L_fft % 2 == 0:
        tot = 2.0 * float(np.sum(w[1:-1] * S[1:-1])) + float(w[-1] * S[-1])
    else:
        tot = 2.0 * float(np.sum(w[1:] * S[1:]))
    return (fs_1x / L_fft) * tot + 1e-7


def _get_sig2_1x(fs_1x: float, pn_mode: str, length: int = 3312) -> float:
    Ts = 1.0 / fs_1x
    if pn_mode == "FREE_15kHz":
        return 4.0 * math.pi * 15e3 * Ts
    cache_k = f"{pn_mode}_{length}_{fs_1x}"
    if cache_k not in _SIG2_CACHE:
        _SIG2_CACHE[cache_k] = _exact_1x_synth_step_variance(length, fs_1x, pn_mode)
    return _SIG2_CACHE[cache_k]


def _eval_p26b_trial(args_tup) -> Dict[str, Dict[float, int]]:
    (trial_idx, base_seed, snr_grid, snr_sr_db, pn_mode, waveform, r1_cfg, run_all_sm, d2_override) = args_tup
    d2_lags_cur = D2_LAGS if d2_override is None else np.asarray(d2_override, dtype=int)
    num = build_k1_numerology(waveform=waveform)
    N, Ncp, Nsym, M = num["N"], num["Ncp"], num["Nsym"], num["M"]
    c1 = num["c1"]
    AH_mod = num["AH_mod"]
    data_syms, payload_bins = num["data_syms"], num["payload_bins"]
    X_tmpl = num["X_tmpl"]
    codec: SlotQCLDPCCodec = num["codec"]

    Ntot = M * Nsym
    df_hz = 60e3
    fs_1x = N * df_hz
    sig2_1x = _get_sig2_1x(fs_1x, pn_mode, length=Ntot)
    active_frac = len(num["active_bins"]) / float(N)
    sigma2_r = active_frac * (10.0 ** (-snr_sr_db / 10.0))

    rng = np.random.default_rng(base_seed + trial_idx * 10007)

    info_bits, pay_syms = codec.encode_slot(rng)
    X_s_true = X_tmpl.copy()
    pay_mat = pay_syms.reshape(len(data_syms), len(payload_bins)).T
    for idx_m, m in enumerate(data_syms):
        X_s_true[payload_bins, m] = pay_mat[:, idx_m]
    x_s_td = np.hstack([add_cpp(AH_mod @ X_s_true[:, m], Ncp, c1) for m in range(M)])

    h1 = (rng.standard_normal(len(D1_LAGS)) + 1j * rng.standard_normal(len(D1_LAGS))) / math.sqrt(2.0 * len(D1_LAGS))
    h2 = (rng.standard_normal(len(d2_lags_cur)) + 1j * rng.standard_normal(len(d2_lags_cur))) / math.sqrt(2.0 * len(d2_lags_cur))

    L_pad = 24
    x_s_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_s_td])
    idx_r = L_pad + np.arange(Ntot)
    r_relay_sig = np.zeros(Ntot, dtype=np.complex128)
    for p_i, d1 in enumerate(D1_LAGS):
        r_relay_sig += h1[p_i] * x_s_pad[idx_r - int(d1)]
    w_r = math.sqrt(sigma2_r / 2.0) * (rng.standard_normal(Ntot) + 1j * rng.standard_normal(Ntot))
    G_af = 1.0 / math.sqrt(active_frac * float(np.sum(np.abs(h1) ** 2)) + sigma2_r)

    if pn_mode == "FREE_15kHz":
        phi_r = generate_oscillator_phase(rng, Ntot, sig2_1x)
    elif pn_mode == "BS_TR38803_61112_28GHz":
        phi_r = synth_psd_phase(rng, Ntot, fs_1x, lambda f: tr38803_bs_61112_ssb_psd_linear(f, 28.0))
    elif pn_mode == "UE_TR38803_6110_28GHz":
        phi_r = synth_psd_phase(rng, Ntot, fs_1x, lambda f: tr38803_ue_6110_ssb_psd_linear(f, 28.0))
    else:
        raise ValueError(f"Unknown pn_mode={pn_mode}")

    x_r_imp = G_af * np.exp(1j * phi_r) * (r_relay_sig + w_r)
    x_r_cln = G_af * (r_relay_sig + w_r)

    x_ri_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_r_imp])
    x_rc_pad = np.concatenate([np.zeros(L_pad, dtype=np.complex128), x_r_cln])
    y_d_sig_imp = np.zeros(Ntot, dtype=np.complex128)
    y_d_sig_cln = np.zeros(Ntot, dtype=np.complex128)
    for q_i, d2 in enumerate(d2_lags_cur):
        y_d_sig_imp += h2[q_i] * x_ri_pad[idx_r - int(d2)]
        y_d_sig_cln += h2[q_i] * x_rc_pad[idx_r - int(d2)]

    w_d_unit = (rng.standard_normal(Ntot) + 1j * rng.standard_normal(Ntot)) / math.sqrt(2.0)

    chosen_sm = str(r1_cfg["best_sm"])
    out_res: Dict[str, Dict[float, int]] = {}

    for snr_db in snr_grid:
        sigma2_d = active_frac * (10.0 ** (-float(snr_db) / 10.0))
        sq_d = math.sqrt(sigma2_d)
        y_imp = y_d_sig_imp + sq_d * w_d_unit
        y_ctl = y_d_sig_cln + sq_d * w_d_unit

        if run_all_sm:
            sm_list = (run_all_sm,) if isinstance(run_all_sm, str) else ("S1_RxSide_DCTWiener", "S2_TxSide_DCTWiener", "S3_SampleTridiagMAP")
            for sm in sm_list:
                dec_sm = _run_s_steelman_k3(sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True)
                out_res.setdefault(sm, {})[float(snr_db)] = score_slot_fer(dec_sm, info_bits)
            continue

        fe_u = score_slot_fer(_run_u_oracle_k3(y_imp, phi_r, h1, d2_lags_cur, G_af, sigma2_r, sigma2_d, num), info_bits)
        fe_uc_phi = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_ctl, sigma2_d, 0.0, num, r1_cfg, has_pn=False), info_bits)
        fe_uc_h1 = score_slot_fer(_run_u_oracle_k3(y_ctl, np.zeros(Ntot), h1, d2_lags_cur, G_af, sigma2_r, sigma2_d, num), info_bits)
        fe_c = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_ctl, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True), info_bits)
        fe_s = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True), info_bits)
        fe_d = score_slot_fer(_run_s_steelman_k3(chosen_sm, y_imp, sigma2_d, sig2_1x, num, r1_cfg, has_pn=True, true_X_s=X_s_true), info_bits)

        for k_arm, val in (
            ("U_imp", fe_u), ("S_imp", fe_s), ("C_clean_S", fe_c), ("U_clean", fe_uc_phi),
            ("U_clean_phi_and_h1", fe_uc_h1), ("D_true_data", fe_d),
        ):
            out_res.setdefault(k_arm, {})[float(snr_db)] = int(val)

    return out_res


def _tune_r1_k3(pn_mode: str, d2_override: Optional[Sequence[int]], n_tune: int, seed_tune: int, map_trials) -> Dict[str, object]:
    r1_base = {
        "dct_order": 64, "dct_order_s2": 64,
        "prior_scale": 1.0, "prior_scale_s1": 1.0, "prior_scale_s2": 1.0,
        "best_sm": "S3_SampleTridiagMAP",
    }
    # Keep exact [16, 20] dB for FREE_15kHz smoke repro; for BS/UE grades span [12..20] dB step 2 dB
    # across the FER transition so R1 tuning has ~10x more error events and fewer ties.
    # Tie-break order: S1_RxSide_DCTWiener -> S2_TxSide_DCTWiener -> S3_SampleTridiagMAP (matching criterion.md §4 K3 primary DCT-Wiener steelman).
    tune_snrs = [16.0, 20.0] if pn_mode == "FREE_15kHz" else [12.0, 14.0, 16.0, 18.0, 20.0]

    def eval_k3_r1(ovr, target_sm):
        rows = map_trials([(i, seed_tune, tune_snrs, 30.0, pn_mode, "OFDM", {**r1_base, **ovr}, target_sm, d2_override) for i in range(n_tune)])
        return float(np.mean([r[target_sm][s] for r in rows for s in tune_snrs]))

    r1_dct_s1 = tune_r1_grid_auto_expand(
        lambda d: eval_k3_r1({"dct_order": int(d)}, "S1_RxSide_DCTWiener"),
        init_grid=[32, 64, 128],
        expand_low=lambda lo: int(lo // 2) if lo >= 16 else None,
        expand_high=lambda hi: int(hi + 64) if hi < 256 else None,
    )
    r1_base["dct_order"] = int(r1_dct_s1["best_param"])

    r1_ps_s1 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale_s1": float(ps)}, "S1_RxSide_DCTWiener"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale_s1"] = float(r1_ps_s1["best_param"])

    r1_dct_s2 = tune_r1_grid_auto_expand(
        lambda d: eval_k3_r1({"dct_order_s2": int(d)}, "S2_TxSide_DCTWiener"),
        init_grid=[32, 64, 128],
        expand_low=lambda lo: int(lo // 2) if lo >= 16 else None,
        expand_high=lambda hi: int(hi + 64) if hi < 256 else None,
    )
    r1_base["dct_order_s2"] = int(r1_dct_s2["best_param"])

    r1_ps_s2 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale_s2": float(ps)}, "S2_TxSide_DCTWiener"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale_s2"] = float(r1_ps_s2["best_param"])

    r1_ps_s3 = tune_r1_grid_auto_expand(
        lambda ps: eval_k3_r1({"prior_scale": float(ps)}, "S3_SampleTridiagMAP"),
        init_grid=[0.5, 1.0, 2.0],
        expand_low=lambda lo: round(lo * 0.5, 3) if lo >= 0.25 else None,
        expand_high=lambda hi: round(hi * 2.0, 3) if hi <= 8.0 else None,
    )
    r1_base["prior_scale"] = float(r1_ps_s3["best_param"])

    rows_all = map_trials([(i, seed_tune, tune_snrs, 30.0, pn_mode, "OFDM", r1_base, True, d2_override) for i in range(n_tune)])
    sm_names = ("S1_RxSide_DCTWiener", "S2_TxSide_DCTWiener", "S3_SampleTridiagMAP")
    sm_scores = {sm: float(np.mean([r[sm][s] for r in rows_all for s in tune_snrs])) for sm in sm_names}
    r1_base["best_sm"] = min(sm_scores, key=sm_scores.get)
    return {
        "tune_snrs": tune_snrs,
        "dct_order_s1": r1_dct_s1, "prior_scale_s1": r1_ps_s1,
        "dct_order_s2": r1_dct_s2, "prior_scale_s2": r1_ps_s2,
        "prior_scale_s3": r1_ps_s3,
        "sm_tune_scores": sm_scores, "frozen_r1_cfg": r1_base,
    }


def _collect_arms(rows, snrs: Sequence[float]):
    arms = list(rows[0].keys())
    return {a: {float(s): [int(r[a][float(s)]) for r in rows] for s in snrs} for a in arms}


def run_smoke_repro(k3_json_path: str, workers: int, out_json: str) -> Dict[str, object]:
    """Bit-exact reproduction gate against `runner-k`'s `k3_summary.json` under `FREE_15kHz`."""
    t0 = time.time()
    ref = json.loads(Path(k3_json_path).read_text())

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_p26b_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_p26b_trial, tasks))

    r1_res = _tune_r1_k3("FREE_15kHz", None, 16, 20266301, map_trials)
    r1_cfg = r1_res["frozen_r1_cfg"]
    ref_cfg = ref["r1_tuning"]["frozen_r1_cfg"]

    check_snrs = [4.0, 6.0, 8.0]
    eval_rows = map_trials([(i, 20267301, check_snrs, 30.0, "FREE_15kHz", "OFDM", r1_cfg, False, None) for i in range(220)])
    acc = _collect_arms(eval_rows, check_snrs)

    mismatches = []
    if r1_cfg != ref_cfg:
        mismatches.append({"stage": "r1_frozen_cfg", "got": r1_cfg, "expected": ref_cfg})

    got_counts = {}
    exp_counts = {}
    for s in check_snrs:
        sk = f"{s:.1f}dB"
        ref_row = ref["primary_ofdm"]["curves"][sk]["err_counts"]
        exp_counts[sk] = ref_row
        got_counts[sk] = {}
        for arm_k, exp_v in ref_row.items():
            got_v = int(np.sum(acc[arm_k][s]))
            got_counts[sk][arm_k] = got_v
            if got_v != int(exp_v):
                mismatches.append({"snr": sk, "arm": arm_k, "got": got_v, "expected": int(exp_v)})

    smoke_ok = len(mismatches) == 0
    payload = {
        "mode": "smoke_repro_k3",
        "runner_k_commit": RUNNER_K_COMMIT,
        "elapsed_sec": round(time.time() - t0, 2),
        "smoke_ok": smoke_ok,
        "r1_tuning": r1_res,
        "got_err_counts": got_counts,
        "expected_err_counts": exp_counts,
        "mismatches": mismatches,
    }
    save_r26_json(out_json, payload, config={"mode": "smoke_repro_k3", "workers": workers, "runner_k_commit": RUNNER_K_COMMIT}, has_pd_gate=False)
    print(json.dumps({"smoke_ok": smoke_ok, "elapsed_sec": payload["elapsed_sec"], "got_err_counts": got_counts, "mismatches": mismatches}, indent=2))
    if not smoke_ok:
        print("SMOKE_MISMATCH: status question", file=sys.stderr)
        sys.exit(2)
    return payload


def _is_valid_verdict(v: Dict[str, object]) -> bool:
    return bool(
        v.get("n_frames_ok")
        and v.get("clean_control_ok")
        and v.get("readout_mode") in ("performance_snr_at_fer_0.1", "floor_ratio_top2")
    )


def _criterion_v2_exact_hit(v: Dict[str, object]) -> bool:
    """Exact `criterion.md` v2 §3 line 53 hit check (floor mode checks `FER_U <= 0.10` without adding `FER_C <= 0.10`)."""
    if not _is_valid_verdict(v):
        return False
    mode = v.get("readout_mode")
    if mode == "performance_snr_at_fer_0.1":
        return bool(float(v["headroom_s_vs_u_db"]) >= 1.0 and float(v["net_headroom_s_vs_c_db"]) >= 1.0)
    if mode == "floor_ratio_top2":
        pts = list(v["top2_points"].values())
        return all(
            float(p["FER_U_raw"]) <= 0.10
            and float(p["headroom_ratio_S_over_U"]) >= 5.0
            and float(p["net_ratio_S_over_C"]) >= 5.0
            for p in pts
        )
    return False


def _below_half_criterion(v: Dict[str, object]) -> bool:
    """`p26b_k3_pngrade.md`: 余量或净余量 < 0.5 dB（地板读法 < 2.5x，要求最高两点均满足余量或净余量 < 2.5x）."""
    if not _is_valid_verdict(v):
        return False
    mode = v.get("readout_mode")
    if mode == "performance_snr_at_fer_0.1":
        return bool(float(v["headroom_s_vs_u_db"]) < 0.5 or float(v["net_headroom_s_vs_c_db"]) < 0.5)
    if mode == "floor_ratio_top2":
        pts = list(v["top2_points"].values())
        return all(float(p["headroom_ratio_S_over_U"]) < 2.5 or float(p["net_ratio_S_over_C"]) < 2.5 for p in pts)
    return False


def run_p26b_full(workers: int, n_tune: int, n_eval: int, out_json: str) -> Dict[str, object]:
    t0 = time.time()
    snr_grid = [4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 24.0, 26.0]

    def map_trials(tasks):
        if workers <= 1:
            return [_eval_p26b_trial(t) for t in tasks]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(_eval_p26b_trial, tasks))

    specs = [
        ("bs_multitap", "BS_TR38803_61112_28GHz", None, 20266401, 20267401),
        ("bs_singletap", "BS_TR38803_61112_28GHz", [0], 20266451, 20267451),
        ("ue_multitap", "UE_TR38803_6110_28GHz", None, 20266501, 20267501),
        ("ue_singletap", "UE_TR38803_6110_28GHz", [0], 20266551, 20267551),
    ]
    results = {}
    seed_log = {}
    for key, pn_mode, d2_ovr, s_tune, s_eval in specs:
        r1_info = _tune_r1_k3(pn_mode, d2_ovr, n_tune, s_tune, map_trials)
        r1_cfg = r1_info["frozen_r1_cfg"]
        rows = map_trials([(i, s_eval, snr_grid, 30.0, pn_mode, "OFDM", r1_cfg, False, d2_ovr) for i in range(n_eval)])
        acc = _collect_arms(rows, snr_grid)
        verdict = evaluate_criterion_v2(
            snr_grid, acc["U_imp"], acc["S_imp"], acc["C_clean_S"],
            fer_u_ctl=acc["U_clean"], fer_d_imp=acc["D_true_data"],
            thr_db=1.0, thr_ratio=5.0, min_n_frames=n_eval,
        )
        clean_h1_curve = {f"{s:.1f}dB": round(float(np.mean(acc["U_clean_phi_and_h1"][s])), 5) for s in snr_grid}
        results[key] = {
            "pn_mode": pn_mode,
            "d2_lags": D2_LAGS.tolist() if d2_ovr is None else list(d2_ovr),
            "r1_tuning": r1_info,
            "verdict": verdict,
            "clean_u_with_h1_curve": clean_h1_curve,
        }
        seed_log[key] = {"seed_tune": s_tune, "seed_eval": s_eval}

    v_bs_m = results["bs_multitap"]["verdict"]
    v_bs_s = results["bs_singletap"]["verdict"]
    v_ue_m = results["ue_multitap"]["verdict"]
    v_ue_s = results["ue_singletap"]["verdict"]

    all_valid = all(_is_valid_verdict(x) for x in (v_bs_m, v_bs_s, v_ue_m, v_ue_s))
    if not all_valid:
        table_verdict = "判读受阻（某工况未在网格内形成有效交点或无相噪对照未过，需核原始曲线）"
    elif _below_half_criterion(v_bs_m) and _below_half_criterion(v_ue_m):
        table_verdict = "只在自由振荡档成立"
    elif _criterion_v2_exact_hit(v_ue_m) and (not _criterion_v2_exact_hit(v_ue_s)):
        table_verdict = "结构上有余量"
    else:
        table_verdict = "其间"

    here = Path(__file__).resolve().parent
    mod_hashes = {Path(__file__).name: _sha256_file(__file__)}
    for dep_mod in ("k3_twohop_relay_pn.py", "k2_sbfd_pll_skirt.py", "k1_ibfd_shared_lo.py", "r26_common_lp.py", "class_a_teardown_bench.py"):
        for cand_dir in [here] + [Path(p) for p in sys.path if p]:
            cp = cand_dir / dep_mod
            if cp.is_file():
                mod_hashes[dep_mod] = _sha256_file(str(cp))
                break

    payload = {
        "request": "p26b_k3_pngrade",
        "runner_k_commit": RUNNER_K_COMMIT,
        "elapsed_sec": round(time.time() - t0, 2),
        "conditions": results,
        "pre_registered_verdict": table_verdict,
    }
    cfg = {
        "runner_k_commit": RUNNER_K_COMMIT,
        "N": 256, "Ncp": 20, "M": 12, "df_hz": 60e3, "fc_ghz": 28.0, "snr_sr_db": 30.0,
        "d1_lags": D1_LAGS.tolist(),
        "snr_grid": snr_grid,
        "n_tune": n_tune, "n_eval": n_eval, "workers": workers,
        "seeds": seed_log,
        "sha256": mod_hashes,
    }
    save_r26_json(out_json, payload, config=cfg, has_pd_gate=False)
    return payload


def _fmt_opt_db(val: Optional[float]) -> str:
    return f"{val:+.4f} dB" if val is not None else "None"


def print_readout(out_json: str) -> None:
    d = json.loads(Path(out_json).read_text())
    print("=== p26b_k3_pngrade READOUT ===")
    print(f"runner-k base commit: {d['runner_k_commit']} | elapsed_sec: {d['elapsed_sec']}")
    for key, blk in d["conditions"].items():
        v = blk["verdict"]
        print(f"\n[{key}] pn_mode={blk['pn_mode']} d2_lags={blk['d2_lags']}")
        print(f"  R1 selected steelman : {blk['r1_tuning']['frozen_r1_cfg']['best_sm']} | tune scores: {blk['r1_tuning']['sm_tune_scores']}")
        print(f"  readout_mode         : {v['readout_mode']} | HIT={v['HIT']} | clean_control_ok={v['clean_control_ok']}")
        print(f"  SNR@0.1              : {v.get('snr_at_0.1')}")
        if "headroom_s_vs_u_db" in v:
            print(f"  headroom (S - U)     : {_fmt_opt_db(v['headroom_s_vs_u_db'])}  95% CI {v['headroom_s_vs_u_ci95']}")
            print(f"  net headroom (S - C) : {_fmt_opt_db(v['net_headroom_s_vs_c_db'])}  95% CI {v['net_headroom_s_vs_c_ci95']}")
            print(f"  diag (D - U)         : {_fmt_opt_db(v.get('diag_d_minus_u_db'))}")
        if "top2_points" in v:
            print(f"  top2_points          : {v['top2_points']}")
    print(f"\n-> PRE-REGISTERED VERDICT: {d['pre_registered_verdict']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("smoke", "run", "readout"))
    ap.add_argument("--k3-json", type=str, default="k3_summary.json")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--n-tune", type=int, default=16)
    ap.add_argument("--n-eval", type=int, default=80)
    ap.add_argument("--out", type=str, required=True)
    args = ap.parse_args()

    if args.mode == "smoke":
        run_smoke_repro(args.k3_json, args.workers, args.out)
    elif args.mode == "run":
        run_p26b_full(args.workers, args.n_tune, args.n_eval, args.out)
        print_readout(args.out)
    elif args.mode == "readout":
        print_readout(args.out)


if __name__ == "__main__":
    main()
