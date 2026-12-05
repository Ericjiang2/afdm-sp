#!/usr/bin/env python3
"""Paired SNR margin at a target BER between two schemes of one sim.py results file (shared channel draws).
SNR at target: linear interpolation of log10(BER) vs SNR between the bracketing grid points.
CI: frame-level paired bootstrap (same resampled frames for both schemes), percentile 95%."""
import argparse
import json

import numpy as np


def snr_at(snr, ber, target):
    lb = np.log10(np.maximum(ber, 1e-12))
    lt = np.log10(target)
    for i in range(len(snr) - 1):
        if lb[i] >= lt >= lb[i + 1]:
            return snr[i] + (lt - lb[i]) * (snr[i + 1] - snr[i]) / (lb[i + 1] - lb[i])
    return np.nan                                        # target not bracketed by the grid


def grid_of(cfg):
    return cfg["snr_db"] if "snr_db" in cfg else cfg["ebn0_db"]          # pool 10 / pool 22 result formats


def bits_of(res, s):
    b = res["bits_per_frame"]
    return b[s] if isinstance(b, dict) else b


def margin(res, a, b, target, n_boot, seed):
    """SNR_b(target) - SNR_a(target): positive = scheme a needs less SNR."""
    snr = np.array(grid_of(res["_config"]))
    ea, eb = np.array(res["per_frame_errors"][a]), np.array(res["per_frame_errors"][b])
    na, nb = bits_of(res, a), bits_of(res, b)
    F = len(ea)
    point = snr_at(snr, ea.sum(0) / (na * F), target), snr_at(snr, eb.sum(0) / (nb * F), target)
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(n_boot):
        i = rng.integers(0, F, F)
        boot.append(snr_at(snr, eb[i].sum(0) / (nb * F), target) - snr_at(snr, ea[i].sum(0) / (na * F), target))
    boot = np.array(boot)
    lo, hi = np.nanpercentile(boot, [2.5, 97.5])
    return {"a": a, "b": b, "target": target, "snr_a": point[0], "snr_b": point[1], "margin_db": point[1] - point[0],
            "ci95": [lo, hi], "half_width": (hi - lo) / 2, "frames": F, "boot_nan_frac": float(np.isnan(boot).mean())}


def merge(runs):
    """Combine runs: runs with the same seed (same channel/noise draws) are joined scheme-wise; groups with different
    seeds (independent frames) are concatenated frame-wise. All runs must share the SNR grid."""
    grid = grid_of(runs[0]["_config"])
    groups = {}
    for r in runs:
        assert grid_of(r["_config"]) == grid, "different SNR grids"
        g = groups.setdefault(r["_config"]["seed"], {"frames": r["_config"]["frames"], "pfe": {}, "bits": {}})
        assert r["_config"]["frames"] == g["frames"], "same seed with different frame counts"
        g["pfe"].update(r["per_frame_errors"])
        g["bits"].update({s: bits_of(r, s) for s in r["per_frame_errors"]})
    schemes = set.intersection(*(set(g["pfe"]) for g in groups.values()))
    out = {"_config": {"snr_db": grid, "seeds": sorted(groups)}, "per_frame_errors": {}, "bits_per_frame": {}}
    for s in schemes:
        out["per_frame_errors"][s] = sum((g["pfe"][s] for g in groups.values()), [])
        out["bits_per_frame"][s] = next(iter(groups.values()))["bits"][s]
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="+", help="one file, or several runs with the same seed/frames/SNR grid")
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", nargs="+", required=True)
    ap.add_argument("--target", type=float, default=1e-4)
    ap.add_argument("--n_boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    res = merge([json.load(open(f)) for f in args.results])
    for b in args.b:
        print(json.dumps(margin(res, args.a, b, args.target, args.n_boot, args.seed)))
