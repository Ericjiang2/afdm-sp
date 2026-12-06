#!/usr/bin/env python3
"""Round 25 PT-RS check for card I-20261205-h05 (frozen rules: ideas/r25/ptrs_check.md, commit 879f2a8e3).

Question: do the 6 full-duplex steelmen, given the same 8-anchor intra-symbol time-domain PT-RS as the
half-duplex diagnosis arm (ideas/r25/diag_h05_halfduplex.py, HD_With8TimePTRS_SameRate) at equal net rate,
still sit on their FER floor relative to the unchanged Prop_MultiLag_CrossLink?

Implementation (no copy of the steelman code):
  * Prop_MultiLag_CrossLink runs through the frozen, unmodified ideas/l2/l2_h05_fd_isac_common_lo.py.
  * The steelmen (+ HalfDuplex sanity arm) run through the same source with a few exact string patches
    (each asserted to match exactly once), so every steelman line is the frozen code:
      - 8 DAFT data positions per symbol are freed (205 -> 197 data symbols; nulled, pilot amplitude kept),
        the frozen-interleaved rate-1/2 stream (13120 bits) is equispaced-punctured by 512 bits to 12608 bits,
        the receiver inserts zero LLRs at punctured positions before the frozen deinterleaver; 6554 info bits/frame and unit transmit power as before.
      - Inside blind_ul_tridiag_rx (called by every steelman each outer round on its own clutter-cancelled
        residual, pre-derotated by its own ul_ph), theta_sym is initialised from 8 anchors at
        n = 16, 48, ..., 240 (unwrap + linear interpolation, anchor 0 removed), then the frozen tridiagonal
        Wiener Gauss-Newton refinement runs unchanged.
      - Anchor measurement, primary ("residual", ptrs_check.md section 2): angle of the array MRC
        sum_r conj(ref_r[n]) * Y_derot_r[n], where ref is the true noiseless UL sample without phase noise
        (true channel, true symbols: ISI-exempt, favourable to the steelmen) and Y_derot is the steelman's
        actual residual (real residual clutter + target echo + thermal noise + ADC).
      - Supplementary, not pre-registered ("genie_thermal", the diagnosis-script model): true residual phase
        at the anchors + N(0, 1/(2 M_R P_ul)) noise, i.e. PT-RS that residual clutter cannot corrupt.
      - Radar GLRT / SINR readouts are skipped in the patched module (FER-only check).
Seeds: dev base 20261220 only (blocks 20262920 / 20263120 / 20263420, CRAP stream +777777), n_H1 = 64.
"""
import os

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

import sys
import json
import time
import types
import hashlib
import argparse
import multiprocessing as mp

import numpy as np

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
L2_DIR = os.path.abspath(os.path.join(THIS_DIR, "..", "l2"))
sys.path.insert(0, L2_DIR)

import l2_h05_fd_isac_common_lo as l2  # frozen original (used unmodified for Prop)

DEV_BASE_SEED = 20261220
ALLOWED_DEV_BLOCKS = (20262920, 20263120, 20263420)  # ptrs_check.md 2.1; never 20269901 / 20279901
SNRS = (17.0, 19.0, 22.0)
N_TRIALS = 64
PROP = "Prop_MultiLag_CrossLink"
HD = "HalfDuplex_TridiagUL"
PTRS_ARMS = list(l2.FD_STEELMEN) + [HD]
ANCHOR_MODES = ("residual", "genie_thermal")

PATCHES = [
    # 1. run_shard gains a ptrs_anchor switch (None = frozen behaviour).
    (
        "    arms_subset=None,\n):\n    # 3GPP NR FR2",
        "    arms_subset=None,\n    ptrs_anchor=None,\n):\n    # 3GPP NR FR2",
    ),
    # 2. Free 8 DAFT data positions per symbol for PT-RS (205 -> 197); keep the info-bit count.
    (
        "    N_data = len(data_idx)  # 205",
        "    N_data_orig = len(data_idx)\n"
        "    if ptrs_anchor is not None:\n"
        "        freed_idx = data_idx[(np.arange(8) * N_data_orig) // 8 + N_data_orig // 16]\n"
        "        data_idx = np.setdiff1d(data_idx, freed_idx)\n"
        "    N_data = len(data_idx)  # 205",
    ),
    # 3. Equispaced puncturing (ptrs_check.md 2.2) of the frozen-interleaved rate-1/2 stream: the frozen
    #    13120-bit interleaver is kept; 512 equispaced positions of the interleaved stream are not sent.
    (
        "    n_info_bits = n_coded_bits // 2 - 6\n",
        "    n_info_bits = (N_data_orig * M * 4) // 2 - 6\n"
        "    n_mother = 2 * (n_info_bits + 6)\n"
        "    punct_keep = np.ones(n_mother, dtype=bool)\n"
        "    if n_mother > n_coded_bits:\n"
        "        n_punct = n_mother - n_coded_bits\n"
        "        punct_keep[(np.arange(n_punct) * n_mother) // n_punct + 12] = False\n"
        "    assert int(np.sum(punct_keep)) == n_coded_bits\n"
        "\n"
        "    def depunct(llr_sent):\n"
        "        full = np.zeros(n_mother)\n"
        "        full[punct_keep] = llr_sent\n"
        "        return full\n",
    ),
    (
        "    interleaver = rng_int.permutation(n_coded_bits)\n",
        "    interleaver = rng_int.permutation(n_mother)\n",
    ),
    # 4. Pilot amplitude stays at the frozen value sqrt(N - 205).
    (
        "X_pilot_tmpl[0, :] = np.sqrt(N - N_data) *",
        "X_pilot_tmpl[0, :] = np.sqrt(N - N_data_orig) *",
    ),
    # 5. Transmit only the kept (non-punctured) coded bits.
    (
        "        inter_bits = coded_bits[interleaver].reshape(N_data, M, 4)\n        sym_idx_ul",
        "        inter_bits = coded_bits[interleaver][punct_keep].reshape(N_data, M, 4)\n        sym_idx_ul",
    ),
    # 6. PT-RS anchor machinery (no draws from the main rng).
    (
        "        Y_ul = np.array([rx_adc_lpf_decim(Y_ul_4x[r], osr=osr)[n_idx] for r in range(M_R)])\n",
        "        Y_ul = np.array([rx_adc_lpf_decim(Y_ul_4x[r], osr=osr)[n_idx] for r in range(M_R)])\n"
        "        if ptrs_anchor is not None:\n"
        "            ptrs_pos = np.arange(16, N, 32)\n"
        "            Y_ref_4x = np.zeros((M_R, M_up), dtype=complex)\n"
        "            for p_i in range(3):\n"
        "                a_p = gains_ul[p_i] * ula_steering(M_R, thetas_ul[p_i])\n"
        "                dop_u4 = np.exp(1j * 2 * np.pi * ul_dops[p_i] * (np.arange(M_up) - L_lead * osr) / (N * osr))\n"
        "                Y_ref_4x += a_p[:, None] * (shift_4x_cubic(s_ul_raw_4x * ul_scale, ul_taus_ts[p_i] * osr) * dop_u4)[None, :]\n"
        "            Y_ul_ref = np.array([rx_adc_lpf_decim(Y_ref_4x[r], osr=osr)[n_idx] for r in range(M_R)])\n"
        "            phi_tot_true = phi_ue_4x[::osr][n_idx] - phi_bs_1x[n_idx]\n"
        "            rng_ptrs = np.random.default_rng(base_seed + seed_off + tr_idx * 10007 + 555555)\n"
        "\n"
        "            def ptrs_theta_init(Y_in, phi_bs_est):\n"
        "                th = np.zeros((M, N))\n"
        "                for m in range(M):\n"
        "                    pos = m * Nsym + Ncp + ptrs_pos\n"
        "                    if ptrs_anchor == 'residual':\n"
        "                        z = np.sum(np.conj(Y_ul_ref[:, pos]) * Y_in[:, pos], axis=0) * np.exp(1j * phi_bs_est[pos])\n"
        "                        ph = np.angle(z)\n"
        "                    else:\n"
        "                        ph = phi_tot_true[pos] + phi_bs_est[pos] + rng_ptrs.normal(0.0, np.sqrt(1.0 / (2.0 * M_R * P_ul)), size=len(pos))\n"
        "                    ph = np.unwrap(ph)\n"
        "                    ph -= ph[0]\n"
        "                    th[m] = np.interp(np.arange(N), ptrs_pos, ph)\n"
        "                return th\n",
    ),
    # 7. Every receiver call starts theta_sym from the PT-RS anchors, then frozen GN refinement.
    (
        "                    theta_sym[m] = phi_m - prev_total_phase_sym[m]\n\n            pilot_res_list = []",
        "                    theta_sym[m] = phi_m - prev_total_phase_sym[m]\n"
        "            if ptrs_anchor is not None:\n"
        "                theta_sym = ptrs_theta_init(Y_in, phi_bs_est)\n\n"
        "            pilot_res_list = []",
    ),
    # 8. Zero-LLR depuncturing in interleaved order, then the frozen deinterleaver.
    (
        "            return llr_grid.reshape(-1)[deinterleaver], Y_ul_recon,",
        "            return depunct(llr_grid.reshape(-1))[deinterleaver], Y_ul_recon,",
    ),
    # 9. FER-only: skip radar readouts in the PT-RS runs.
    (
        "            Applies the EXACT same projection (zero-Doppler FIR + optional DPSS / CRAP) to residual data\n"
        "            and candidate fractional-delay target waveforms, normalized by projected template norm!\n"
        '            """\n',
        "            Applies the EXACT same projection (zero-Doppler FIR + optional DPSS / CRAP) to residual data\n"
        "            and candidate fractional-delay target waveforms, normalized by projected template norm!\n"
        '            """\n'
        "            if ptrs_anchor is not None:\n"
        "                return Y_rad_res, 0.0\n",
    ),
    (
        '            """Diagnostic target SINR readout (separated cleanly from blind GLRT!)."""\n',
        '            """Diagnostic target SINR readout (separated cleanly from blind GLRT!)."""\n'
        "            if ptrs_anchor is not None:\n"
        "                return 0.0\n",
    ),
]

_PTRS_MOD = None


def ptrs_module():
    global _PTRS_MOD
    if _PTRS_MOD is None:
        with open(l2.__file__) as f:
            src = f.read()
        for old, new in PATCHES:
            n_hit = src.count(old)
            if n_hit != 1:
                raise RuntimeError(f"patch anchor matched {n_hit} times: {old[:70]!r}")
            src = src.replace(old, new)
        mod = types.ModuleType("l2_h05_ptrs_patched")
        mod.__file__ = l2.__file__
        exec(compile(src, "l2_h05_fd_isac_common_lo.py[ptrs-patched]", "exec"), mod.__dict__)
        _PTRS_MOD = mod
    return _PTRS_MOD


def block_seed(snr_db):
    b = DEV_BASE_SEED + int(snr_db * 100)
    if b not in ALLOWED_DEV_BLOCKS:
        raise RuntimeError(f"block seed {b} is not one of the pre-registered dev blocks {ALLOWED_DEV_BLOCKS}")
    return b


def run_task(task):
    snr_db, kind, idxs, r1_cfg = task
    b_seed = block_seed(snr_db)
    if kind == "prop":
        res = l2.run_shard("AFDM", 15e3, snr_db, idxs, b_seed, r1_cfg, mode_kind="h1", arms_subset=[PROP])
    elif kind == "regress":
        res = ptrs_module().run_shard("AFDM", 15e3, snr_db, idxs, b_seed, r1_cfg, mode_kind="h1", arms_subset=PTRS_ARMS, ptrs_anchor=None)
    else:
        res = ptrs_module().run_shard("AFDM", 15e3, snr_db, idxs, b_seed, r1_cfg, mode_kind="h1", arms_subset=PTRS_ARMS, ptrs_anchor=kind)
    return snr_db, kind, idxs, {"fer": res["fer"], "ber": res["ber"]}


def read_block(fer_ptrs, fer_prop):
    """Same estimator as the frozen gate (compute_stats): ratio = sum(best)/max(sum(prop), 0.5), 4000 paired
    bootstraps. Raw error counts are kept; if the reading hinges on Prop having 0 errors (ratio set by the
    0.5 floor), zero_prop_error_edge_case flags it for Eric instead of being silently decided."""
    merged = {
        "fer": {**{a: fer_ptrs[a] for a in l2.FD_STEELMEN}, PROP: fer_prop},
        "ber": {**{a: [0.0] * len(fer_prop) for a in l2.FD_STEELMEN}, PROP: [0.0] * len(fer_prop)},
        "h0_cal": {a: [] for a in list(l2.FD_STEELMEN) + [PROP]},
        "h0_val": {a: [] for a in list(l2.FD_STEELMEN) + [PROP]},
    }
    st = l2.compute_stats(merged)
    fv = st["fer_vs_best_steelman"]
    catch = (fv["best_steelman_fer"] < 1e-2) or (fv["ratio_point"] < 2.5)
    n_err_best = int(round(sum(fer_ptrs[fv["best_steelman_name"]])))
    n_err_prop = int(round(sum(fer_prop)))
    return {
        "frame_errors_best_steelman_plus_ptrs": n_err_best,
        "frame_errors_prop": n_err_prop,
        "zero_prop_error_edge_case": bool(n_err_prop == 0 and fv["ratio_point"] < 2.5 and fv["best_steelman_fer"] >= 1e-2),
        "best_steelman_plus_ptrs": fv["best_steelman_name"],
        "best_steelman_plus_ptrs_fer": fv["best_steelman_fer"],
        "prop_fer": fv["prop_fer"],
        "ratio_point": fv["ratio_point"],
        "ratio_ci95_vs_fixed_best": fv["ratio_ci95_vs_fixed_best"],
        "ratio_ci95_min_over_all6": fv["ratio_ci95_min_over_all_steelmen"],
        "catch_up_at_this_snr": bool(catch),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--n-trials", type=int, default=N_TRIALS)
    ap.add_argument("--snrs", type=str, default=",".join(str(s) for s in SNRS))
    ap.add_argument("--modes", type=str, default=",".join(ANCHOR_MODES))
    ap.add_argument("--regress", action="store_true", help="smoke: patched module with ptrs_anchor=None must equal frozen code")
    ap.add_argument("--out-json", type=str, default="ptrs_check_h05_summary.json")
    args = ap.parse_args()

    with open(os.path.join(L2_DIR, "r1_h05_frozen_config.json")) as f:
        r1_cfg = json.load(f)["frozen_r1_cfg"]
    snrs = [float(s) for s in args.snrs.split(",")]
    modes = [m for m in args.modes.split(",") if m]
    t0 = time.time()
    ptrs_module()  # fail fast if any patch anchor drifted

    if args.regress:
        idxs = list(range(args.n_trials))
        out = {}
        for snr in snrs:
            ref = l2.run_shard("AFDM", 15e3, snr, idxs, block_seed(snr), r1_cfg, mode_kind="h1", arms_subset=PTRS_ARMS)
            pat = run_task((snr, "regress", idxs, r1_cfg))[3]
            same = all(ref[k][a] == pat[k][a] for k in ("fer", "ber") for a in PTRS_ARMS)
            out[str(snr)] = {"identical_fer_ber": same, "frozen_fer": ref["fer"]}
            print(f"[regress] snr={snr} identical={same}")
        print(json.dumps(out))
        if not all(v["identical_fer_ber"] for v in out.values()):
            raise SystemExit("REGRESSION FAILED: patched module deviates from frozen code with ptrs_anchor=None")
        return

    shards = [list(range(w, args.n_trials, args.workers)) for w in range(args.workers)]
    shards = [s for s in shards if s]
    tasks = [(snr, kind, sh, r1_cfg) for snr in snrs for kind in ["prop"] + modes for sh in shards]
    acc = {snr: {kind: {} for kind in ["prop"] + modes} for snr in snrs}
    with mp.get_context("fork").Pool(args.workers) as pool:
        for snr, kind, idxs, res in pool.imap_unordered(run_task, tasks):
            for j, ti in enumerate(idxs):
                acc[snr][kind][ti] = {a: (res["fer"][a][j], res["ber"][a][j]) for a in res["fer"]}
            print(f"[done] snr={snr} {kind} trials={idxs[:3]}... t={time.time() - t0:.0f}s", flush=True)

    report = {
        "_argv": sys.argv,
        "_config": vars(args),
        "_python": sys.executable,
        "_frozen_l2_md5": hashlib.md5(open(l2.__file__, "rb").read()).hexdigest(),
        "_r1_cfg_md5": hashlib.md5(open(os.path.join(L2_DIR, "r1_h05_frozen_config.json"), "rb").read()).hexdigest(),
        "dev_base_seed": DEV_BASE_SEED,
        "block_seeds": {str(s): block_seed(s) for s in snrs},
        "n_trials": args.n_trials,
        "ptrs": {"anchor_pos": list(range(16, 256, 32)), "data_syms_per_symbol": 197, "punctured_bits": 512, "info_bits": 6554},
        "blocks": {},
    }
    for snr in snrs:
        tr = list(range(args.n_trials))
        fer_prop = [acc[snr]["prop"][t][PROP][0] for t in tr]
        blk = {"prop_fer_unchanged": float(np.mean(fer_prop)), "modes": {}}
        for kind in modes:
            fer = {a: [acc[snr][kind][t][a][0] for t in tr] for a in PTRS_ARMS}
            ber = {a: [acc[snr][kind][t][a][1] for t in tr] for a in PTRS_ARMS}
            blk["modes"][kind] = {
                "arms": {a: {"fer": float(np.mean(fer[a])), "ber": float(np.mean(ber[a]))} for a in PTRS_ARMS},
                "reading": read_block(fer, fer_prop),
            }
        report["blocks"][f"snr{int(snr)}"] = blk
        print(f"\n=== UL SNR {snr:.0f} dB (dev block {block_seed(snr)}, n={args.n_trials}) | Prop (no PT-RS) FER={blk['prop_fer_unchanged']:.4f}")
        for kind in modes:
            print(f"  [{kind}] " + " | ".join(f"{a}+PTRS={v['fer']:.4f}" for a, v in blk["modes"][kind]["arms"].items()))
            print(f"  [{kind}] reading: {json.dumps(blk['modes'][kind]['reading'])}")

    prim = [report["blocks"][f"snr{int(s)}"]["modes"]["residual"]["reading"]["catch_up_at_this_snr"] for s in snrs] if "residual" in modes else []
    report["verdict_primary_residual"] = {
        "rule": "ptrs_check.md section 3: catch-up if at any of {17,19,22} dB best steelman+PTRS FER < 1e-2 or FER ratio point vs Prop < 2.5",
        "STEELMEN_CATCH_UP": bool(any(prim)) if prim else None,
    }
    report["wall_sec"] = round(time.time() - t0, 1)
    with open(args.out_json, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\n[verdict primary] {json.dumps(report['verdict_primary_residual'])}")
    print(f"[done in {report['wall_sec']} s -> {args.out_json}]")


if __name__ == "__main__":
    main()
