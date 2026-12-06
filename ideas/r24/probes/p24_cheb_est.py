#!/usr/bin/env python3
"""p24: the classical EST predictor (NNLS per-beam Doppler spectrum from lag products + Wiener)
run on Sang's winning Chebyshev pilot pattern C10s, on the p15 trajectories and seeds.

Reuses the round-19 code by import (p10/p11/p14/p15); the only extension is one entry in the
pattern table. field24() is p15_sang_track.neural_data with all NF frequency looks kept
(neural_data keeps frequency 0 only; EST averages lag products over the band) and the
antenna-domain payload truth of p14.field; RNG streams are unchanged, so every look equals
the one the round-19 arms and Sang's network saw. Pre-registration: ideas/cards/I-20261205-f01.md.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"
import argparse
import itertools
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from scipy.fft import fft

R19 = Path(os.environ.get("R19_PROBES", Path(__file__).resolve().parents[2] / "r19/fable/probes"))
sys.path.insert(0, str(R19))
import p10_fair_ages as P10  # noqa: E402
import p15_sang_track as P15  # noqa: E402

P14, P11 = P15.P14, P15.P11
CHEB = "C10s"
PATTERNS = (CHEB, "B1")
# EST: precoder loads the Wiener error covariance (as in rounds 19). ESTn: plain regularized
# zero forcing on the point prediction with Sang's alpha grid, i.e. the precoder Sang's arm got.
# EST1n: as ESTn, but the lag products behind the spectrum use frequency look 0 only, the look
# Sang's network predicts from (its optional wideband gain aside). Run on Sang's pattern only.
VARIANTS = {"EST": tuple(P10.ALPHAS), "ESTn": tuple(P15.ALPHAS), "EST1n": tuple(P15.ALPHAS)}
ARMS = (*(f"{p}:{v}" for p in PATTERNS for v in ("EST", "ESTn")), f"{CHEB}:EST1n")
POINTS = list(itertools.product(P14.EST_OCCASIONS, P10.GWS))


def grid(arm):
    return [(*point, alpha) for point in POINTS for alpha in VARIANTS[arm.split(":")[1]]]


_patterns = P10.patterns


def patterns():
    table = _patterns()
    t = P15.pattern_ticks(CHEB) * P14.TICK_S
    table[CHEB] = (t[t <= 1e-12], t[t > 1e-12])
    return table


P10.patterns = patterns


def field24(cell, seed):
    speed, ticks, payload, base, _ = P15.acquisition(cell)
    fd = speed * P11.P.FC / P11.P.C0
    rng = np.random.default_rng(seed)
    dynamics = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(2,)))
    center = dynamics.uniform(*P14.ROUTE_TRANSITION_CENTER_M)
    users = [P11.T6.gen_user(rng, fd) for _ in range(P11.K)]
    delays = [np.repeat(rng.exponential(P14.DELAY_MEAN_S, P14.NCLUSTERS), P14.RAYS_PER_CLUSTER) for _ in users]
    n = len(ticks)
    x = speed * np.concatenate((ticks * P14.TICK_S, payload))
    sdev = np.sqrt(P11.S2 / 2)
    obs, truth = [], []
    for k, ((amp, doppler, steering), delay) in enumerate(zip(users, delays)):
        w, p, u, _ = P14.evolve_user(amp, doppler, steering, fd, x, center, dynamics)
        clean = fft(P14.frequency_channel(w[:n], p[:n], u[:n], delay, P11.BANK[P14.NF]), axis=-1, norm="ortho")
        extra_noise = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(3, k)))
        base_noise = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(1, k)))
        shape, original = (P14.NF, n, P11.M), (P14.NF, len(base), P11.M)
        noise = sdev * (extra_noise.standard_normal(shape) + 1j * extra_noise.standard_normal(shape))
        noise[:, base] = sdev * (base_noise.standard_normal(original) + 1j * base_noise.standard_normal(original))
        obs.append(clean + noise.transpose(1, 0, 2))
        truth.append(P14.frequency_channel(w[n:], p[n:], u[n:], delay, P11.BANK[P14.NF][:1])[:, 0])
    truth = np.stack(truth, axis=1).reshape(len(P14.EPOCH_POSITIONS_M), len(P11.PAY), P11.K, P11.M)
    return truth, np.stack(obs), fd


def one(job):
    cell, seed, settings = job
    truth, obs, fd = field24(cell, seed)
    _, _, _, base, cheb_rows = P15.acquisition(cell)
    base_rows = P14.schedule(cell)[3]
    out = {arm: [] for arm in settings}
    for pattern, narrow in itertools.product(PATTERNS, (False, True)):
        arms = [arm for arm in settings if arm.split(":")[0] == pattern and ("1" in arm.split(":")[1]) == narrow]
        if not arms:
            continue
        points = sorted({tuple(c[:2]) for arm in arms for c in settings[arm]})
        for j in range(len(P14.EPOCH_POSITIONS_M)):
            rows = cheb_rows[pattern][j] if pattern == CHEB else base[base_rows[j][pattern]]
            looks = obs[:, rows][:, :, :1] if narrow else obs[:, rows]
            predicted = P11.predict_est(pattern, looks, fd, "EST", dict.fromkeys(points), None)
            hf = truth[j].swapaxes(-1, -2)
            for arm in arms:
                by_point = {}
                for *point, alpha in settings[arm]:
                    by_point.setdefault(tuple(point), []).append(alpha)
                values = {}
                for point, alphas in by_point.items():
                    h, err = predicted[point]
                    rates = P11.rates_for_grid(h.swapaxes(-1, -2), hf, alphas, None if arm.endswith("n") else err)
                    values.update({(*point, a): float(r) for a, r in zip(alphas, rates)})
                out[arm].append([values[tuple(c)] for c in settings[arm]])
    return out


def paired(a, b, boot):
    """Per-track equivalent-SINR advantage of rates a over rates b (tracks x epochs), as p15.paired_summary."""
    s = P11.summarize(P11.effects(a.mean(1)) - P11.effects(b.mean(1)), boot)
    return {k: s[k] for k in ("mean", "median", "ci95")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cell", choices=P14.SPEEDS, required=True)
    parser.add_argument("--procs", type=int, default=10)
    parser.add_argument("--ntune", type=int, default=P15.NTUNE)
    parser.add_argument("--ntest", type=int, default=P15.NTEST)
    parser.add_argument("--smoke-seed", type=int)
    parser.add_argument("--evidence", type=Path, default=R19)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    start = time.time()
    if args.smoke_seed is not None:
        scores = one((args.cell, args.smoke_seed, {a: grid(a) for a in ARMS}))
        best = {a: (grid(a)[int(np.mean(v, 0).argmax())], float(np.mean(v, 0).max())) for a, v in scores.items()}
        print("SMOKE", args.cell, args.smoke_seed, best, f"{time.time()-start:.1f}s", flush=True)
        return
    _, tune_seeds, test_seeds = P15.seeds(args.cell)
    tune_seeds, test_seeds = tune_seeds[:args.ntune], test_seeds[:args.ntest]
    with Pool(args.procs) as pool:
        rows = pool.map(one, [(args.cell, s, {a: grid(a) for a in ARMS}) for s in tune_seeds], chunksize=1)
        tuning = {a: np.mean([r[a] for r in rows], axis=(0, 1)) for a in ARMS}
        winners = {a: grid(a)[int(v.argmax())] for a, v in tuning.items()}
        print("TUNE", args.cell, {a: (winners[a], float(tuning[a].max())) for a in ARMS},
              f"{time.time()-start:.0f}s", flush=True)
        rows = pool.map(one, [(args.cell, s, {a: [winners[a]] for a in ARMS}) for s in test_seeds], chunksize=1)
    rates = {a: np.asarray([r[a] for r in rows])[:, :, 0] for a in ARMS}
    tag = args.cell.split("_")[0]
    classical = json.loads((args.evidence / f"p15_classical_{tag}_track.json").read_text())
    sang = json.loads((args.evidence / f"p15_sang_{tag}_track.json").read_text())
    assert classical["config"]["test_seeds"][:args.ntest] == test_seeds and sang["test_seeds"][:args.ntest] == test_seeds
    saved_b1 = np.asarray(classical["arms"]["B1:EST"]["rate_by_track_epoch"])[:args.ntest]
    saved_u25 = np.asarray(classical["arms"]["U25:EST"]["rate_by_track_epoch"])[:args.ntest]
    best_sang = str(sang["best_sang"])
    saved_sang = np.asarray(sang["models"][best_sang]["test_rates"])[:args.ntest]
    boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, len(test_seeds), (P11.BOOTSTRAPS, len(test_seeds)))
    cheb, b1, chebn, b1n = (rates[a] for a in (f"{CHEB}:EST", "B1:EST", f"{CHEB}:ESTn", "B1:ESTn"))
    readout = {"D1_chebEST_minus_sang": paired(cheb, saved_sang, boot),
               "D2_b1EST_minus_chebEST": paired(b1, cheb, boot),
               "D0_b1EST_minus_sang": paired(b1, saved_sang, boot),
               "D1n_chebESTn_minus_sang": paired(chebn, saved_sang, boot),
               "D0n_b1ESTn_minus_sang": paired(b1n, saved_sang, boot),
               "D1f_chebEST1n_minus_sang": paired(rates[f"{CHEB}:EST1n"], saved_sang, boot),
               "fullband_value_cheb": paired(chebn, rates[f"{CHEB}:EST1n"], boot),
               "errcov_value_cheb": paired(cheb, chebn, boot),
               "errcov_value_b1": paired(b1, b1n, boot),
               "chebEST_minus_u25EST": paired(cheb, saved_u25, boot),
               "b1EST_minus_u25EST": paired(b1, saved_u25, boot)}
    full = args.ntest == P15.NTEST and args.ntune == P15.NTUNE
    replication = {"b1_winner_saved": classical["tuning"]["B1:EST"]["point_setting"], "b1_winner_rerun": list(winners["B1:EST"]),
                   "b1_max_abs_rate_diff": float(abs(b1 - saved_b1).max()),
                   "sang_pattern": sang["settings"][int(best_sang)]["pattern"], "sang_winner_paired": sang["winner_paired"],
                   "D0_saved": sang["P_sang"]["primary"]["mean"], "D0_rerun": readout["D0_b1EST_minus_sang"]["mean"]}
    checks = {"sang_on_cheb": replication["sang_pattern"] == CHEB,
              "b1_rates": replication["b1_max_abs_rate_diff"] <= 1e-6,
              "b1_winner": not full or replication["b1_winner_saved"] == replication["b1_winner_rerun"],
              "D0": sang["winner_paired"] != "B1:EST" or abs(replication["D0_saved"] - replication["D0_rerun"]) <= 1e-6}
    d1, d1n, d0n = (readout[k] for k in ("D1_chebEST_minus_sang", "D1n_chebESTn_minus_sang", "D0n_b1ESTn_minus_sang"))
    def clears(r):
        return r["mean"] >= 0.50 and r["ci95"][0] >= 0.25
    verdict = ("VOID" if not all(checks.values()) else
               "PREDICTOR" if clears(d1) else "PATTERN" if d1["ci95"][1] < 0.25 else "BETWEEN")
    precoder = ("VOID" if not all(checks.values()) else
                "INDEPENDENT" if clears(d1n) and clears(d0n) else
                "DEPENDENT" if min(d1n["mean"], d0n["mean"]) < 0.25 else "PARTLY")
    d1f = readout["D1f_chebEST1n_minus_sang"]
    parity = ("VOID" if not all(checks.values()) else
              "HOLDS" if clears(d1f) else "NEEDS_FULL_BAND" if d1f["mean"] < 0.25 else "PARTLY")
    result = {"_argv": sys.argv, "_config": {**vars(args), "out": str(args.out), "evidence": str(args.evidence),
                                             "arms": ARMS, "points": POINTS, "alphas": VARIANTS, "cheb_ticks": P15.pattern_ticks(CHEB).tolist(),
                                             "numpy": np.__version__, "python": sys.version.split()[0]},
              "tune_seeds": tune_seeds, "test_seeds": test_seeds, "winners": {a: list(w) for a, w in winners.items()},
              "tuning_rate": {a: float(v.max()) for a, v in tuning.items()},
              "tuning_all": {a: v.tolist() for a, v in tuning.items()},
              "mean_test_rate": {**{a: float(v.mean()) for a, v in rates.items()}, "sang": float(saved_sang.mean()),
                                 "U25:EST_saved": float(saved_u25.mean())},
              "rate_by_track_epoch": {a: v.tolist() for a, v in rates.items()},
              "replication": replication, "checks": checks, "readout": readout, "verdict": verdict, "precoder": precoder, "parity": parity, "wall_seconds": time.time() - start}
    args.out.write_text(json.dumps(result, indent=1))
    print("REPL", replication, checks, flush=True)
    for name, r in readout.items():
        print(f"{name}: {r['mean']:+.3f} / {r['median']:+.3f} [{r['ci95'][0]:+.3f}, {r['ci95'][1]:+.3f}] dB", flush=True)
    print("VERDICT", args.cell, verdict, "PRECODER", precoder, "PARITY", parity, f"{time.time()-start:.0f}s", flush=True)


if __name__ == "__main__":
    main()
