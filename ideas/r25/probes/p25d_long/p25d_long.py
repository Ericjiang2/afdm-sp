#!/usr/bin/env python3
"""p25d_long / p25g_hist: single-look Sang (p25a sang1f, 90 km/h) trained longer, and with longer history.

Same small set as p25b (its on-disk cache), same trial seed.
p25d_long (arms sang1f_decay, sang1f_const): 8400 steps instead of 2100/4200, once with the constant
learning rate used so far, once with two step decays. p15.fit is called in segments; between segments
only the learning rate stored in the optimizer checkpoint is changed.
p25g_hist (arms sang1f_h120, sang1f_h200): the same recipe (wide gain, RMS norm, NMSE loss) with a
120 ms / 200 ms history instead of 40 ms, 4200 steps, constant learning rate.
Requests and decision rules: ideas/r25/requests/p25d_long.md, p25g_hist.md.
Written by Fable without running it; the executor smokes it first.
"""
import os
import sys
from pathlib import Path
sys.path.insert(0, os.environ.get("P25B_DIR", str(Path(__file__).resolve().parents[1] / "p25b_mix")))
import p25b_mix as B  # noqa: E402  (sets thread limits, imports p25a / p15)
import argparse
from dataclasses import asdict, replace
import json
import time

import numpy as np

A, P15, SM, CELL = B.A, B.P15, B.SM, B.CELL
# name -> (setting, ((stop step, learning rate), ...))
ARMS = {"sang1f_decay": (B.ONE, ((4200, 5e-4), (6300, 1.5e-4), (8400, 4.5e-5))),
        "sang1f_const": (B.ONE, ((4200, 5e-4), (6300, 5e-4), (8400, 5e-4))),  # executor fix (Sol item 3): same segments as decay
        "sang1f_h120": (replace(B.ONE, history=120), ((4200, 5e-4),)),
        "sang1f_h200": (replace(B.ONE, history=200), ((4200, 5e-4),)),
        "sang1f_h40": (B.ONE, ((4200, 5e-4),))}  # reference for the history arms: p25a recipe, 40 ms
SMOKE = {"sang1f_decay": ((16, 5e-4), (32, 1.5e-4), (48, 4.5e-5)), "sang1f_const": ((16, 5e-4), (32, 5e-4), (48, 5e-4)),
         "sang1f_h120": ((16, 5e-4),), "sang1f_h200": ((16, 5e-4),), "sang1f_h40": ((16, 5e-4),)}
MARKS = (2100, 4200, 6300, 8400)


def window(trace, stop, n=3):
    rows = [v for v in trace if v["step"] <= stop][-n:]
    return {k: float(np.mean([v[k] for v in rows])) for k in ("nmse", "rate", "train_loss")}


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
    loaded = {name: B.load(args, name, s) for name, s in B.tracks(args).items()}
    sets = {name: v[:2] for name, v in loaded.items()}
    seeds = {name: v[2] for name, v in loaded.items()}  # the tracks actually present in the cache
    schedules = SMOKE if args.smoke else {k: v[1] for k, v in ARMS.items()}
    result = {"_argv": sys.argv,
              "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                          "cell": CELL, "learn_seeds": seeds["learn"], "tune_seeds": seeds["tune"], "trial": 0,
                          "settings": {k: asdict(ARMS[k][0]) for k in args.arms},
                          "schedules": {k: [list(s) for s in schedules[k]] for k in args.arms},
                          "batch": P15.BATCH, "author_commit": P15.UPSTREAM, "torch": torch.__version__,
                          "gpu": torch.cuda.get_device_name() if device.type == "cuda" else "cpu",
                          "sha256": {Path(p).name: B.sha256(p) for p in (__file__, B.__file__, A.__file__, P15.__file__, SM.__file__)}},
              "arms": {}}
    for name in args.arms:
        setting = ARMS[name][0]
        train, tune = (A.Data1(CELL, *sets[s], device) for s in ("learn", "tune"))
        folder = args.work / name
        folder.mkdir(parents=True)
        clock, start, trace = time.monotonic(), 0, None
        for stop, lr in schedules[name]:
            if start:  # p15.fit restores the optimizer from last_00.pt; change only its learning rate
                state = P15.torch_load(torch, folder / "last_00.pt", device)
                for group in state["opt"]["param_groups"]:
                    group["lr"] = lr
                torch.save(state, folder / "last_00.pt")
            else:
                assert lr == setting.lr
            trace = P15.fit(author, setting, 0, start, stop, train, tune, folder)
            start = stop
        seconds = time.monotonic() - clock
        result["arms"][name] = {"trace": trace, "train_seconds": seconds, "steps_per_second": start / seconds,
                                "marks": {str(m): window(trace, m) for m in MARKS if m <= start},
                                "best_step": max(trace, key=lambda v: v["rate"])["step"],
                                "best_rate": max(v["rate"] for v in trace)}
        B.write_json(args.out, result)  # after every arm
        print(f"ARM {name} {result['arms'][name]['marks']} {seconds:.0f}s", flush=True)
        del train, tune
        P15.Data.groups.cache_clear()
        if device.type == "cuda":
            torch.cuda.empty_cache()


def run_readout(args):
    result = json.loads(args.out.read_text())
    for name, v in result["arms"].items():
        print(f"== {name}  best_rate={v['best_rate']:.4f} at step {v['best_step']}  {v['steps_per_second']:.2f} step/s")
        for mark, w in v["marks"].items():
            print(f"  up to step {mark:>5s}: tune_nmse {w['nmse']:.4f}  tune_rate {w['rate']:.4f}  train_loss {w['train_loss']:.4f}"
                  f"  gap(tune-train) {w['nmse'] - w['train_loss']:+.4f}")
    for name, v in result["arms"].items():
        m = v["marks"]
        if "2100" in m and "8400" in m:
            print(f"{name}: rate gain 2100->8400 {m['8400']['rate'] - m['2100']['rate']:+.4f}, "
                  f"4200->8400 {m['8400']['rate'] - m['4200']['rate']:+.4f} bit/s/Hz")
    a = result["arms"]
    if all(k in a and "8400" in a[k]["marks"] for k in ("sang1f_decay", "sang1f_const")):
        print(f"decay - const at 8400: rate {a['sang1f_decay']['marks']['8400']['rate'] - a['sang1f_const']['marks']['8400']['rate']:+.4f}")
    if "sang1f_h40" in a:
        for k in ("sang1f_h120", "sang1f_h200"):
            for mark in ("2100", "4200"):
                if k in a and mark in a[k]["marks"] and mark in a["sang1f_h40"]["marks"]:
                    d, r = a[k]["marks"][mark], a["sang1f_h40"]["marks"][mark]
                    print(f"{k} - sang1f_h40 at {mark}: nmse {d['nmse'] - r['nmse']:+.4f}  rate {d['rate'] - r['rate']:+.4f}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("train", "readout"))
    p.add_argument("--cache", type=Path)
    p.add_argument("--author", type=Path)
    p.add_argument("--work", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--arms", nargs="+", choices=tuple(ARMS))  # required for train only (executor fix: readout has no --arms)
    p.add_argument("--mem-fraction", type=float, default=0.23)
    p.add_argument("--smoke", action="store_true")
    args = p.parse_args()
    if args.mode == "train":
        if not args.arms:
            p.error("--arms required for train")
        if args.out.exists() or args.work.exists():
            p.error("fresh --out and --work required")
        run_train(args)
    else:
        run_readout(args)


if __name__ == "__main__":
    main()
