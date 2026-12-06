#!/usr/bin/env python3
"""p25b_mix: why is the channel-mixing full-band Sang of p25a (sangF) worse than single-look Sang (sang1f)?

Small 90 km/h set (the first NLEARN p25a training tracks and the 24 p25a tuning tracks), six arms trained
for the same number of steps with the same trial seed. Data path, model patch and training loop are
imported from p25a_fullband_sang / p15. New here: (1) the content of looks 1..NF-1 can be replaced inside
the 3-D predict path, after the band scale is taken (zeros, or the looks of another batch element);
(2) a width-192 arm; (3) an on-disk cache of the small set for the follow-up probe p25c.
Request and decision rules: ideas/r25/requests/p25b_mix.md.
Written by Fable without running it; the executor smokes it first (see the request).
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np

sys.path.insert(0, os.environ.get("P25A_DIR", str(Path(__file__).resolve().parents[1] / "p25a_fullband_sang")))
import p25a_fullband_sang as A  # noqa: E402

P15, P14, SM = A.P15, A.P14, A.SM
CELL = "v90_track"
NLEARN, STEPS, TAIL = 96, 2100, 3
CHUNK, MIN_LEARN = 24, 72  # cache chunk size; fewest training tracks the diagnostic accepts
SMOKE_SEEDS = (8171, 8172)  # learn, tune; unused before
ONE = A.WINNER[CELL]  # p25a sang1f at 90 km/h: history 40 ms, wide gain, RMS norm, NMSE loss
FULL = replace(ONE, wide=False, bands=P14.NF)  # p25a sangF
# name -> (setting, what replaces looks 1..NF-1 after normalization)
ARMS = {"sang1f": (ONE, "none"),
        "sangF": (FULL, "none"),
        "sangF_zero": (FULL, "zero"),
        "sangF_shuffle": (FULL, "shuffle"),
        "sang1f_raw": (replace(ONE, wide=False), "none"),
        "sangF_w192": (replace(FULL, width=192), "none")}
ABLATE = {"mode": "none"}


def predict(model, x, history_s, target_s, norm):
    """p25a.predict; in the 3-D path looks 1..NF-1 are optionally replaced after the band scale is taken.
    zero: zeros. shuffle: the same looks of the batch element half a batch away (same marginal law and
    time structure, a different beam, so no information about this beam)."""
    if x.dim() == 2:
        return A._predict(model, x, history_s, target_s, norm)
    import torch
    assert norm, "the ablation arms are defined for the normalized 90 km/h setting"
    scale = x.abs().square().mean((-1, -2), keepdim=True).sqrt().clamp(min=0.1778)
    tokens = torch.view_as_real(x / scale).flatten(-2)  # (B, T, 2*NF); look 0 = channels 0, 1
    if ABLATE["mode"] == "zero":
        tokens = torch.cat((tokens[..., :2], torch.zeros_like(tokens[..., 2:])), dim=-1)
    elif ABLATE["mode"] == "shuffle":
        # executor fix (Sol item 2): shift by M rows, not half a batch. Inference batches are ordered
        # (track, epoch, user, beam); a half-batch shift (256 of 512) gave the same user and beam one epoch
        # away. A shift of M always gives another user (independent channel); training batches are random.
        tokens = torch.cat((tokens[..., :2], tokens[..., 2:].roll(A.P11.M, dims=0)), dim=-1)
    queries = tokens.new_zeros((len(tokens), len(target_s), tokens.shape[-1]))
    locations = torch.cat((history_s[-3:], target_s))
    model.pred_len = len(target_s)
    output = model(tokens, torch.cat((tokens[:, -3:], queries), dim=1), history_s, locations)
    return torch.view_as_complex(output.contiguous()) * scale[:, :, 0]


def write_json(path, obj):
    """executor fix (Sol item 5): atomic replace, so a timeout never leaves a half-written result."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), allow_nan=False) + "\n")
    os.replace(tmp, path)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tracks(args):
    if args.smoke:
        return {"learn": [SMOKE_SEEDS[0]], "tune": [SMOKE_SEEDS[1]]}
    learn, tune, _ = A.seeds(CELL)
    return {"learn": learn[:NLEARN], "tune": tune}


def chunk_paths(args, name, index):
    return [args.cache / f"{name}_{index:02d}_{part}" for part in ("obs.npy", "truth.npy", "seeds.json")]


def run_data(args):
    """Full-band looks on Sang's pattern rows and frequency-0 payload truth, exactly p25a.generate; cached
    in chunks of CHUNK tracks. Tuning tracks first, so a timeout still leaves a usable, smaller training
    set; a chunk counts as complete once its seeds file exists (written last)."""
    args.cache.mkdir(parents=True, exist_ok=True)
    plan = tracks(args)
    for name in ("tune", "learn"):
        seeds = plan[name]
        for i in range(0, len(seeds), CHUNK):
            part = seeds[i:i + CHUNK]
            obs_path, truth_path, seeds_path = chunk_paths(args, name, i // CHUNK)
            if seeds_path.exists():
                assert json.loads(seeds_path.read_text()) == part, "cache holds other tracks"
                continue
            start = time.monotonic()
            obs, truth = A.generate(CELL, part, args.workers)
            np.save(obs_path, obs)
            np.save(truth_path, truth)
            seeds_path.write_text(json.dumps(part))
            wall = time.monotonic() - start
            print(f"DATA {name} chunk {i // CHUNK} tracks={len(part)} obs={obs.shape} truth={truth.shape} wall={wall:.0f}s "
                  f"core_s_per_track~{wall * min(args.workers, len(part)) / len(part):.1f}", flush=True)


def load(args, name, seeds):
    """Concatenate the completed chunks of one split: (obs, truth, the seeds actually present).
    All tuning tracks are required; at least MIN_LEARN training tracks (or all, if fewer were planned)."""
    obs, truth, present = [], [], []
    for i in range(0, len(seeds), CHUNK):
        obs_path, truth_path, seeds_path = chunk_paths(args, name, i // CHUNK)
        if not seeds_path.exists():
            break
        part = json.loads(seeds_path.read_text())
        assert part == seeds[i:i + CHUNK], "cache holds other tracks"
        obs.append(np.load(obs_path))
        truth.append(np.load(truth_path))
        assert len(obs[-1]) == len(truth[-1]) == len(part), "chunk arrays do not match its seeds file"  # executor fix (Sol item 1)
        present += part
    needed = len(seeds) if name == "tune" else min(len(seeds), MIN_LEARN)
    if len(present) < needed:
        raise FileNotFoundError(f"{name}: {len(present)} tracks cached, {needed} needed")
    return np.concatenate(obs), np.concatenate(truth), present


def run_train(args):
    import torch
    author = SM.load_author_code(args.author)
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    torch.set_num_threads(1)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    if device.type == "cuda":
        torch.cuda.set_per_process_memory_fraction(args.mem_fraction)
    torch.set_float32_matmul_precision("high")
    loaded = {name: load(args, name, s) for name, s in tracks(args).items()}
    sets = {name: v[:2] for name, v in loaded.items()}
    seeds = {name: v[2] for name, v in loaded.items()}  # the tracks actually present in the cache
    steps = 16 if args.smoke else args.steps

    # Wiring check: with no ablation the override equals p25a.predict (same model, same batch).
    torch.manual_seed(1)
    probe_model = SM.make_model(author, FULL, device).eval()
    probe_data = A.DataF(CELL, *sets["tune"], device)
    group = probe_data.groups(FULL.pattern, FULL.history)[0]
    x = probe_data.batch(probe_data.indices(torch.arange(64, device=device)), FULL, group)[0]
    with torch.no_grad():
        same = float((predict(probe_model, x, group[2], group[3], True)
                      - A.predict(probe_model, x, group[2], group[3], True)).abs().max())
    if same > 1e-5:  # two forward passes of one model; allow GPU round-off
        raise AssertionError(f"predict override differs from p25a.predict by {same}")
    del probe_model, probe_data
    P15.Data.groups.cache_clear()
    SM.predict = predict  # p15.fit / channel_prediction import it at call time

    result = {"_argv": sys.argv,
              "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                          "cell": CELL, "learn_seeds": seeds["learn"], "tune_seeds": seeds["tune"], "steps": steps,
                          "trial": 0, "batch": P15.BATCH, "alphas": P15.ALPHAS, "tail_checkpoints": TAIL,
                          "author_commit": P15.UPSTREAM, "torch": torch.__version__, "numpy": np.__version__,
                          "gpu": torch.cuda.get_device_name() if device.type == "cuda" else "cpu",
                          "sha256": {Path(p).name: sha256(p) for p in (__file__, A.__file__, P15.__file__, SM.__file__)},
                          "author_sha256": {str(p.relative_to(args.author)): sha256(p)
                                            for p in sorted(Path(args.author).rglob("*.py"))}},
              "checks": {"override_equals_p25a_predict": same}, "arms": {}}
    # Record the gradient norm before clipping (p15.fit clips at 1.0): does clipping bind more for 128 channels?
    norms, clip = [], torch.nn.utils.clip_grad_norm_

    def recording_clip(parameters, max_norm, *a, **k):
        total = clip(parameters, max_norm, *a, **k)
        norms.append(float(total))
        return total

    torch.nn.utils.clip_grad_norm_ = recording_clip
    clock = time.monotonic()
    for name in args.arms:
        setting, mode = ARMS[name]
        ABLATE["mode"] = mode
        norms.clear()
        kind = A.DataF if setting.bands > 1 else A.Data1
        train, tune = (kind(CELL, *sets[s], device) for s in ("learn", "tune"))
        folder = args.work / name
        folder.mkdir(parents=True)
        start = time.monotonic()
        trace = P15.fit(author, setting, 0, 0, steps, train, tune, folder)
        seconds = time.monotonic() - start
        grad = np.asarray(norms)
        edge = min(420, len(grad))
        grad_norm = {"mean_first": float(grad[:edge].mean()), "mean_last": float(grad[-edge:].mean()),
                     "clipped_fraction": float((grad > 1.0).mean()), "window_steps": edge}
        model = SM.make_model(author, setting, device).eval()
        model.load_state_dict(P15.torch_load(torch, folder / "best_00.pt", device))
        best = max(trace, key=lambda v: v["rate"])
        rates, nmse = P15.rate_grid(P15.channel_prediction(model, setting, tune), tune)
        tail = trace[-TAIL:]
        result["arms"][name] = {
            "setting": asdict(setting), "ablate": mode, "trace": trace, "train_seconds": seconds,
            "steps_per_second": steps / seconds, "parameters": sum(p.numel() for p in model.parameters()),
            "best_step": best["step"], "best_rate": best["rate"], "best_alpha": P15.ALPHAS[best["alpha_idx"]],
            "best_checkpoint_tune_nmse": nmse, "grad_norm_before_clip": grad_norm,
            "best_checkpoint_tune_rates": rates[:, :, best["alpha_idx"]].tolist(),
            "tail": {k: float(np.mean([v[k] for v in tail])) for k in ("nmse", "rate", "train_loss")}}
        result["elapsed_seconds"] = time.monotonic() - clock
        write_json(args.out, result)  # after every arm
        print(f"ARM {name} steps={steps} tail={result['arms'][name]['tail']} {seconds:.0f}s", flush=True)
        del train, tune, model
        P15.Data.groups.cache_clear()
        if device.type == "cuda":
            torch.cuda.empty_cache()
    print(f"DONE train {time.monotonic() - clock:.0f}s", flush=True)


# (label, arm a, arm b, what a - b in tail tuning NMSE measures); thresholds are in the request.
CONTRASTS = (("container", "sangF_zero", "sang1f_raw", "128-channel embedding and band scale, no other-look content"),
             ("nuisance", "sangF_shuffle", "sangF_zero", "cost of uninformative other looks"),
             ("information", "sangF", "sangF_shuffle", "what the same-beam looks add (negative = they help)"),
             ("capacity", "sangF_w192", "sangF", "width 64 -> 192"),
             ("wide_gain", "sang1f_raw", "sang1f", "removing the wideband gain from the single-look input"),
             ("deficit", "sangF", "sang1f", "the p25a deficit on this small set"),
             ("w192_vs_1f", "sangF_w192", "sang1f", "does width alone make full band no worse than one look"))


def run_readout(args):
    result = json.loads(args.out.read_text())
    arms = result["arms"]
    print(f"{'arm':14s} {'tail_nmse':>9s} {'tail_rate':>9s} {'tail_train':>10s} {'best_rate':>9s} {'step/s':>7s} {'params':>8s}"
          f" {'gnorm0':>7s} {'gnorm1':>7s} {'clipped':>7s}")
    for name, v in arms.items():
        g = v["grad_norm_before_clip"]
        print(f"{name:14s} {v['tail']['nmse']:9.4f} {v['tail']['rate']:9.4f} {v['tail']['train_loss']:10.4f} "
              f"{v['best_rate']:9.4f} {v['steps_per_second']:7.2f} {v['parameters']:8d}"
              f" {g['mean_first']:7.3f} {g['mean_last']:7.3f} {g['clipped_fraction']:7.3f}")
    out = {}
    for label, a, b, meaning in CONTRASTS:
        if a in arms and b in arms:
            out[label] = {"nmse": arms[a]["tail"]["nmse"] - arms[b]["tail"]["nmse"],
                          "rate": arms[a]["tail"]["rate"] - arms[b]["tail"]["rate"], "a": a, "b": b}
            print(f"{label:12s} {a} - {b}: nmse {out[label]['nmse']:+.4f}  rate {out[label]['rate']:+.4f}   ({meaning})")
    result["readout"] = out
    write_json(args.out, result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("data", "train", "readout"))
    p.add_argument("--cache", type=Path)
    p.add_argument("--author", type=Path)
    p.add_argument("--work", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--workers", type=int, default=A.GEN_WORKERS)
    p.add_argument("--steps", type=int, default=STEPS)
    p.add_argument("--arms", nargs="+", choices=tuple(ARMS), default=list(ARMS))
    p.add_argument("--mem-fraction", type=float, default=0.23)
    p.add_argument("--smoke", action="store_true")
    args = p.parse_args()
    if args.mode == "data":
        run_data(args)
    elif args.mode == "train":
        if args.out.exists() or args.work.exists():
            p.error("fresh --out and --work required")
        run_train(args)
    else:
        run_readout(args)


if __name__ == "__main__":
    main()
