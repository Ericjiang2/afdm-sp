#!/usr/bin/env python3
"""p25h_weakread: read the dev block (45850-45897, 90 km/h) once against the strongest single-look Sang
checkpoint the diagnostics left (p25b sang1f, p25g sang1f_h40/h120/h200, p25d sang1f_decay/const).
Readout only; the bands are advice to Eric (request: ideas/r25/requests/p25h_weakread.md).

New mode on top of p25c_ad (imported): data (dev block with p25c's rows-only generator, cached in
p25b's chunk format), classical (ESTn@120 and true-speed ESTn: full p25a grid on the tuning block,
dev block at the winners), infer (each kept checkpoint on the tuning block, as a check, and on the dev
block at the alpha selected during its training), readout.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
import itertools
import json
from multiprocessing import Pool
from pathlib import Path
import sys
import time

import numpy as np
from scipy.fft import fft, ifft

sys.path.insert(0, os.environ.get("P25C_DIR", str(Path(__file__).resolve().parents[1] / "p25c_ad")))
import p25c_ad as C  # noqa: E402  (imports p25b -> p25a -> p24 / p15 / p14 / p11)

B, A, P15, P14, P11, P24, SM = C.B, C.A, C.P15, C.P14, C.P11, C.P24, C.SM
CELL, CHEB = C.CELL, C.CHEB
DEV = list(range(45850, 45898))
TUNE = list(range(45700, 45724))
FINAL_BLOCKS = (range(65000, 65192), range(66000, 66192))
BLIND, TRUE = f"{CHEB}:ESTn@120", f"{CHEB}:ESTn"
GRID = [(*p, a) for p in itertools.product(P14.EST_OCCASIONS, P11.P10.GWS) for a in P15.ALPHAS]
POINTS = sorted({g[:2] for g in GRID})
P25A_DEV = {"rate": 3.28259, "winner": [40, 1.0, 0.03], "tolerance": 0.002, "per_track_tolerance": 1e-3}
P25B_SANG1F_TUNE = (2.9628, 0.001)
SMOKE_DEV = [8173]  # unused before (p25a smoke used 8161-8163; p25b-d 8171-8172)
assert not set(DEV) & set(TUNE) and not any(set(DEV) & set(b) for b in FINAL_BLOCKS)


def dev_one(seed):
    """Rows-only observations (p25c check 5) and look-0 angle-domain truth, the cache format of p25b."""
    obs = C.full_band_rows(CELL, seed)
    truth = fft(C.truth_full(CELL, seed)[..., 0, :], axis=-1, norm="ortho").astype(np.complex64)
    return obs, truth


def run_data(args):
    args.dev_cache.mkdir(parents=True, exist_ok=True)
    seeds = SMOKE_DEV if args.smoke else DEV
    clock = time.monotonic()
    with Pool(args.workers) as pool:
        for i in range(0, len(seeds), B.CHUNK):
            part = seeds[i:i + B.CHUNK]
            obs_path, truth_path, seeds_path = (args.dev_cache / f"dev_{i // B.CHUNK:02d}_{s}" for s in ("obs.npy", "truth.npy", "seeds.json"))
            if seeds_path.exists():
                assert json.loads(seeds_path.read_text()) == part, "dev cache holds other tracks"
                continue
            obs, truth = zip(*pool.map(dev_one, part, chunksize=1))
            np.save(obs_path, np.stack(obs))
            np.save(truth_path, np.stack(truth))
            seeds_path.write_text(json.dumps(part))
            print(f"DATA dev chunk {i // B.CHUNK} tracks={len(part)} {time.monotonic() - clock:.0f}s", flush=True)
    # Check 4: rows-only generator on the first dev track equals p25a/p24's generator element for element.
    first = seeds[0]
    fast_obs, fast_truth = dev_one(first)
    slow_obs, slow_truth = A.full_band((CELL, first))
    check = {"seed": first, "obs_max_abs_diff": float(abs(fast_obs - slow_obs).max()),
             "truth_max_abs_diff": float(abs(fast_truth - slow_truth).max())}
    B.write_json(args.dev_cache / "check4.json", check)
    print("CHECK4", check, flush=True)
    if check["obs_max_abs_diff"] != 0 or check["truth_max_abs_diff"] > 1e-6:
        raise SystemExit("check 4 failed: stop, status question")


def load_split(cache, prefix, seeds):
    obs, truth = [], []
    for i in range(0, len(seeds), B.CHUNK):
        base = cache / f"{prefix}_{i // B.CHUNK:02d}"
        part = json.loads(Path(f"{base}_seeds.json").read_text())
        assert part == seeds[i:i + B.CHUNK], f"{prefix} cache holds other tracks"
        obs.append(np.load(f"{base}_obs.npy", mmap_mode="r"))
        truth.append(np.load(f"{base}_truth.npy", mmap_mode="r"))
    return obs, truth


def track(cache, prefix, seeds, seed):
    i = seeds.index(seed)
    base = cache / f"{prefix}_{i // B.CHUNK:02d}"
    return (np.asarray(np.load(f"{base}_obs.npy", mmap_mode="r")[i % B.CHUNK]),
            np.asarray(np.load(f"{base}_truth.npy", mmap_mode="r")[i % B.CHUNK]))


def classical_one(job):
    """Rates of both ESTn arms (blind 120 km/h support, true speed) for one track, per epoch and grid entry."""
    cache, prefix, seeds, seed, grid = job
    obs, truth0 = track(cache, prefix, seeds, seed)
    speed = P15.acquisition(CELL)[0]
    fd = {BLIND: A.FD_BLIND, TRUE: speed * P11.P.FC / P11.P.C0}
    antenna = ifft(truth0, axis=-1, norm="ortho")
    out = {arm: [] for arm in fd}
    for j in range(C.EPOCHS):
        looks = obs[:, j * C.PER_EPOCH:(j + 1) * C.PER_EPOCH].astype(complex)
        hf = antenna[j].swapaxes(-1, -2)
        for arm in fd:
            entries = grid[arm]
            points = sorted({e[:2] for e in entries})
            predicted = P11.predict_est(CHEB, looks, fd[arm], "EST", dict.fromkeys(points), None)
            values = {}
            for point in points:
                alphas = [e[2] for e in entries if e[:2] == point]
                rates = P11.rates_for_grid(predicted[point][0].swapaxes(-1, -2), hf, alphas)
                values.update({(*point, a): float(r) for a, r in zip(alphas, rates)})
            out[arm].append([values[tuple(e)] for e in entries])
    return out


def run_classical(args):
    tune = [8172] if args.smoke else TUNE
    dev = SMOKE_DEV if args.smoke else DEV
    tune_cache = args.smoke_cache if args.smoke else args.cache
    tune_prefix = "tune" if not args.smoke else "tune"
    clock = time.time()
    with Pool(args.procs) as pool:
        rows = pool.map(classical_one, [(tune_cache, tune_prefix, tune, s, {BLIND: GRID, TRUE: GRID}) for s in tune], chunksize=1)
        tuning = {a: np.mean([r[a] for r in rows], axis=(0, 1)) for a in (BLIND, TRUE)}
        winners = {a: GRID[int(v.argmax())] for a, v in tuning.items()}
        print("TUNE", {a: (winners[a], float(tuning[a].max())) for a in winners}, f"{time.time() - clock:.0f}s", flush=True)
        rows = pool.map(classical_one, [(args.dev_cache, "dev", dev, s, {a: [winners[a]] for a in winners}) for s in dev], chunksize=1)
    rates = {a: np.asarray([r[a] for r in rows])[:, :, 0] for a in winners}
    result = {"_argv": sys.argv,
              "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                          "cell": CELL, "tune_seeds": tune, "dev_seeds": dev, "grid": GRID, "fd_blind_hz": A.FD_BLIND,
                          "sha256": {Path(p).name: B.sha256(p) for p in (__file__, C.__file__, B.__file__, A.__file__, P24.__file__)}},
              "winners": {a: list(w) for a, w in winners.items()}, "tuning_rate": {a: float(v.max()) for a, v in tuning.items()},
              "tuning_all": {a: v.tolist() for a, v in tuning.items()},
              "rate_by_track_epoch": {a: v.tolist() for a, v in rates.items()},
              "mean_dev_rate": {a: float(v.mean()) for a, v in rates.items()}, "wall_seconds": time.time() - clock}
    B.write_json(args.out, result)
    print("DONE classical", result["winners"], result["mean_dev_rate"], f"{result['wall_seconds']:.0f}s", flush=True)


def candidates(args):
    """(name, checkpoint, setting dict, best tuning rate, alpha index, train seeds, tune seeds, steps) from the result JSONs."""
    out = []
    b = json.loads(args.p25b.read_text())
    v = b["arms"]["sang1f"]
    best = max(v["trace"], key=lambda r: r["rate"])
    out.append(("p25b:sang1f", args.p25b_work / "sang1f" / "best_00.pt", v["setting"], v["best_rate"], best["alpha_idx"],
                b["_config"]["learn_seeds"], b["_config"]["tune_seeds"], b["_config"]["steps"], best["step"]))
    for tag, path, work in (("p25g", args.p25g, args.p25g_work), ("p25d", args.p25d, args.p25d_work)):
        if not path.exists():
            assert tag == "p25d", "p25g result missing"  # Sol item 5: only p25d may be absent (timeout); never skip p25g
            continue
        d = json.loads(path.read_text())
        for name, v in d["arms"].items():
            best = max(v["trace"], key=lambda r: r["rate"])
            out.append((f"{tag}:{name}", work / name / "best_00.pt", d["_config"]["settings"][name], v["best_rate"],
                        best["alpha_idx"], d["_config"]["learn_seeds"], d["_config"]["tune_seeds"], v["trace"][-1]["step"],
                        best["step"]))
    return out


def run_infer(args):
    import torch
    author = SM.load_author_code(args.author)
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    torch.set_num_threads(1)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    if device.type == "cuda":
        torch.cuda.set_per_process_memory_fraction(args.mem_fraction)
    torch.set_float32_matmul_precision("high")
    expected = json.loads(args.expected_sha256.read_text())
    dev = SMOKE_DEV if args.smoke else DEV
    tune = [8172] if args.smoke else TUNE
    sets = {}
    for name, cache, prefix, seeds in (("tune", args.smoke_cache if args.smoke else args.cache, "tune", tune),
                                       ("dev", args.dev_cache, "dev", dev)):
        obs, truth = load_split(cache, prefix, seeds)
        sets[name] = A.Data1(CELL, np.concatenate(obs), np.concatenate(truth), device)
    result = {"_argv": sys.argv,
              "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                          "cell": CELL, "dev_seeds": dev, "tune_seeds": tune, "author_commit": P15.UPSTREAM,
                          "torch": torch.__version__, "gpu": torch.cuda.get_device_name() if device.type == "cuda" else "cpu",
                          "sha256": {Path(p).name: B.sha256(p) for p in (__file__, C.__file__, B.__file__, A.__file__, P15.__file__, SM.__file__)}},
              "checkpoints": {}}
    clock = time.monotonic()
    for name, path, setting_dict, best_rate, alpha_idx, learn_seeds, tune_seeds, steps, best_step in candidates(args):
        # Check 2: no checkpoint saw the dev block in training or selection; seeds are the requested blocks.
        assert not set(dev) & (set(learn_seeds) | set(tune_seeds)), f"{name} touched dev tracks"
        if not args.smoke:
            assert learn_seeds == list(range(46100, 46196)) and tune_seeds == TUNE, f"{name} trained on other seeds"
        sha = B.sha256(path)
        setting = A.Setting(**setting_dict)
        model = SM.make_model(author, setting, device).eval()
        model.load_state_dict(P15.torch_load(torch, path, device))
        rates = {}
        for split, data in sets.items():
            grid, nmse = P15.rate_grid(P15.channel_prediction(model, setting, data), data)
            rates[split] = {"by_track_epoch": grid[:, :, alpha_idx].tolist(), "mean": float(grid[:, :, alpha_idx].mean()), "nmse": nmse}
        result["checkpoints"][name] = {
            "path": str(path), "sha256": sha, "sha256_expected": expected.get(name), "sha256_ok": sha == expected.get(name),
            "setting": setting_dict, "recorded_best_tune_rate": best_rate, "alpha_idx": alpha_idx, "alpha": P15.ALPHAS[alpha_idx],
            "train_steps": steps, "best_step": best_step, "learn_seeds": [learn_seeds[0], learn_seeds[-1], len(learn_seeds)],
            "tune_seeds": [tune_seeds[0], tune_seeds[-1], len(tune_seeds)], "tune": rates["tune"], "dev": rates["dev"]}
        B.write_json(args.out, result)
        print(f"INFER {name} sha_ok={sha == expected.get(name)} recorded_tune={best_rate:.4f} "
              f"recomputed_tune={rates['tune']['mean']:.4f} dev={rates['dev']['mean']:.4f} {time.monotonic() - clock:.0f}s", flush=True)
        del model
    print(f"DONE infer {time.monotonic() - clock:.0f}s", flush=True)


def band(r):
    hi = r["ci95"][1]
    return "WOULD_KILL_MATCH" if hi < 0.25 else "WOULD_KILL_BELOW_A" if hi < 0.45 else "NO_SIGNAL"


def run_readout(args):
    cls = json.loads(args.classical.read_text())
    net = json.loads(args.out.read_text())
    dev = cls["_config"]["dev_seeds"]
    assert dev == net["_config"]["dev_seeds"] == DEV
    ck = net["checkpoints"]
    checks = {}
    # Check 1: ESTn@120 on the dev block against p25a's archive (same seeds = p25a's test block).
    p25a = json.loads(args.p25a.read_text())
    assert p25a["_config"]["test_seeds"] == DEV
    blind = np.asarray(cls["rate_by_track_epoch"][BLIND])
    archived = np.asarray(p25a["rate_by_track_epoch"][BLIND])
    checks["c1"] = {"mean_dev_rate": float(blind.mean()), "winner": cls["winners"][BLIND],
                    "max_abs_track_diff_vs_p25a": float(abs(blind.mean(1) - archived.mean(1)).max()),
                    "max_abs_track_epoch_diff_vs_p25a": float(abs(blind - archived).max()), "target": P25A_DEV}
    checks["c1"]["pass"] = (abs(blind.mean() - P25A_DEV["rate"]) <= P25A_DEV["tolerance"]
                            and cls["winners"][BLIND] == P25A_DEV["winner"]
                            and checks["c1"]["max_abs_track_diff_vs_p25a"] <= P25A_DEV["per_track_tolerance"])
    checks["c2"] = {"pass": True, "note": "asserted in infer: learn 46100-46195, tune 45700-45723, none in the dev block"}
    checks["c3"] = {k: {"sha256_ok": v["sha256_ok"]} for k, v in ck.items()}
    checks["c3"]["pass"] = all(v["sha256_ok"] for v in ck.values())
    c4 = json.loads((args.dev_cache / "check4.json").read_text())
    checks["c4"] = {**c4, "pass": c4["obs_max_abs_diff"] == 0 and c4["truth_max_abs_diff"] <= 1e-6}
    s1 = ck["p25b:sang1f"]
    checks["c5"] = {"recomputed": s1["tune"]["mean"], "recorded": P25B_SANG1F_TUNE[0],
                    "pass": abs(s1["tune"]["mean"] - P25B_SANG1F_TUNE[0]) <= P25B_SANG1F_TUNE[1]}
    ok = all(c["pass"] for c in checks.values())
    s_weak = max(ck, key=lambda k: ck[k]["recorded_best_tune_rate"])
    n = len(dev)
    boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, n, (P11.BOOTSTRAPS, n))
    true = np.asarray(cls["rate_by_track_epoch"][TRUE])
    rate = {k: np.asarray(v["dev"]["by_track_epoch"]) for k, v in ck.items()}
    read = {"MAIN_weak_ESTnBlind_minus_S_weak": P24.paired(blind, rate[s_weak], boot),
            "ESTn_true_minus_S_weak": P24.paired(true, rate[s_weak], boot)}
    for k in ck:
        read[f"ESTnBlind_minus_{k}"] = P24.paired(blind, rate[k], boot)
        if k != "p25b:sang1f":
            read[f"{k}_minus_p25b:sang1f"] = P24.paired(rate[k], rate["p25b:sang1f"], boot)
    # Reference recomputed from the p25a files (Fable's +0.52 [0.44, 0.60]): blind classical minus p25a sang1f.
    p25a_net = json.loads(args.p25a_learned.read_text())
    read["reference_p25a_ESTnBlind_minus_p25a_sang1f"] = P24.paired(archived, np.asarray(p25a_net["models"]["sang1f"]["test_rates"]), boot)
    verdict = band(read["MAIN_weak_ESTnBlind_minus_S_weak"]) if ok else "VOID"
    print("CHECKS", json.dumps(checks))
    print(f"S_weak = {s_weak}  recorded best tuning rate {ck[s_weak]['recorded_best_tune_rate']:.4f}  "
          f"train steps {ck[s_weak]['train_steps']}  best step {ck[s_weak]['best_step']}  alpha {ck[s_weak]['alpha']}")
    print(f"classical winners {cls['winners']}  tuning rates {cls['tuning_rate']}")
    print(f"== v90_track dev block  band={verdict}")
    for name, x in read.items():
        print(f"{name}: {x['mean']:+.3f} / {x['median']:+.3f} [{x['ci95'][0]:+.3f}, {x['ci95'][1]:+.3f}] dB")
    print("mean dev rate (bit/s/Hz):", json.dumps({**{k: round(float(v.mean()), 4) for k, v in rate.items()},
                                                   BLIND: round(float(blind.mean()), 4), TRUE: round(float(true.mean()), 4)}))
    B.write_json(args.readout_out, {"checks": checks, "all_checks_pass": ok, "S_weak": s_weak, "band": verdict, "readout": read})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("data", "classical", "infer", "readout"))
    p.add_argument("--cache", type=Path, default=Path("/data/guoyikun/tmp/funnel_f_r25/cache_v90small"))
    p.add_argument("--dev-cache", type=Path, default=Path("/data/guoyikun/tmp/funnel_f_r25/cache_v90dev"))
    p.add_argument("--smoke-cache", type=Path)
    p.add_argument("--author", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--classical", type=Path)
    p.add_argument("--readout-out", type=Path)
    p.add_argument("--p25a", type=Path)
    p.add_argument("--p25a-learned", type=Path)
    p.add_argument("--p25b", type=Path)
    p.add_argument("--p25g", type=Path)
    p.add_argument("--p25d", type=Path)
    p.add_argument("--p25b-work", type=Path)
    p.add_argument("--p25g-work", type=Path)
    p.add_argument("--p25d-work", type=Path)
    p.add_argument("--expected-sha256", type=Path)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--procs", type=int, default=8)
    p.add_argument("--mem-fraction", type=float, default=0.23)
    p.add_argument("--smoke", action="store_true")
    args = p.parse_args()
    {"data": run_data, "classical": run_classical, "infer": run_infer, "readout": run_readout}[args.mode](args)


if __name__ == "__main__":
    main()
