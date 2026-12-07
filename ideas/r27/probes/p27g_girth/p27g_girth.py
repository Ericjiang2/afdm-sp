#!/usr/bin/env python3
"""p27g_girth: does a count made from the path shifts alone (extra 4-cycles that the AFDM chirp rate puts
into the detection graph) predict when message-passing detection loses? (runner f, round 27, 2026-12-07.
Request, decision table and predictions: ideas/r27/requests/p27g_girth.md, written before this was run.)

Integer delays and Dopplers, P paths. In the DAFT domain path p moves every symbol by loc_p = C*l_p + k_p
(C = 2*N*c1, sign as found numerically below). Two symbols share two observations (a 4-cycle of the factor
graph) exactly when two different pairs of paths have the same shift difference. Differences that already
coincide in the (delay, Doppler) plane coincide for every C; the projection to one index adds more unless it
is injective on the differences, which needs C >= 4*kmax + 1. The usual choice C = 2*kmax + 1 is injective
on the shifts (full diversity) but not on their differences.

Arms, same channels, data and noise: AFDM with C = 2*kmax+1 (standard) and C = 4*kmax+1 (difference-
injective); detectors MP (Gaussian-approximation message passing of Raviteja et al. 2018, damped) and exact
LMMSE (control: the two C give unitarily similar channels). Realizations are split by the zero-fit count
extra = (coinciding difference pairs at C = 2*kmax+1) - (those already coinciding in the plane).
The effective channel is built numerically (A H_t A^H with A = F Lambda_c1), not from a closed formula; the
script asserts one tap per path and row, and that C = 4*kmax+1 adds no coincidence.
Self-contained NumPy. Modes: run (writes JSON with _argv, _config), readout.
"""
import argparse
import hashlib
import itertools
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

N, LMAX, KMAX = 128, 3, 2
C_STD, C_INJ = 2 * KMAX + 1, 4 * KMAX + 1
SNRS_DB = list(range(8, 27, 2))
ITERS, DAMP = 25, 0.6
QPSK = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j]) / np.sqrt(2)
TARGET_BER, FLOOR_RATIO = 1e-3, 3.0
BOOT, BOOT_SEED = 2000, 20261207


def daft(C):
    n = np.arange(N)
    F = np.exp(-2j * np.pi * np.outer(n, n) / N) / np.sqrt(N)
    return F * np.exp(-2j * np.pi * (C / (2 * N)) * n ** 2)[None, :]          # A = F Lambda_c1 (c2 = 0)


A_MAT = {C: daft(C) for C in (C_STD, C_INJ)}


def path_operator(l, k):
    n = np.arange(N)
    Ht = np.zeros((N, N), complex)
    Ht[n, (n - l) % N] = np.exp(2j * np.pi * k * n / N)                         # r[n] = e^{j2 pi k n/N} s[n - l]
    return Ht


def effective(C, paths, gains):
    """Returns loc (P,), taps (N, P) with y[m] = sum_p taps[m, p] x[(m + loc_p) % N] + noise."""
    A = A_MAT[C]
    loc, taps = [], []
    for (l, k), g in zip(paths, gains):
        He = A @ path_operator(l, k) @ A.conj().T
        col = np.abs(He).argmax(1)
        off = (col - np.arange(N)) % N
        assert (off == off[0]).all() and np.allclose(np.abs(He[np.arange(N), col]), 1, atol=1e-9), "not one unit tap per row"
        loc.append(int(off[0]))
        taps.append(g * He[np.arange(N), col])
    assert len(set(loc)) == len(loc), "two paths share a shift (full-diversity condition violated)"
    return np.array(loc), np.stack(taps, 1)


def coincidences(values):
    """Pairs of unordered path pairs with the same difference (up to sign). values: list of hashable differences."""
    seen = {}
    for d in values:
        key = max(d, tuple(-x for x in d)) if isinstance(d, tuple) else max(d % N, (-d) % N)
        seen[key] = seen.get(key, 0) + 1
    return sum(c * (c - 1) // 2 for c in seen.values())


def counts(paths, loc_std, loc_inj):
    pairs = list(itertools.combinations(range(len(paths)), 2))
    plane = coincidences([(paths[p][0] - paths[q][0], paths[p][1] - paths[q][1]) for p, q in pairs])
    std = coincidences([int(loc_std[p] - loc_std[q]) for p, q in pairs])
    inj = coincidences([int(loc_inj[p] - loc_inj[q]) for p, q in pairs])
    assert inj == plane, "C = 4*kmax+1 added a coincidence: the injectivity claim is wrong"
    assert std >= plane
    return plane, std - plane


def mp_detect(y, loc, taps, s2):
    """Raviteja et al. (2018) message passing on the shift-structured graph. Edge [c, p]: symbol c in
    observation d = (c - loc_p) % N with gain taps[d, p]. Returns hard QPSK indices (N,)."""
    P = len(loc)
    c = np.arange(N)
    rows = (c[:, None] - loc[None, :]) % N                                   # (N, P) observation of edge [c, p]
    h = taps[rows, np.arange(P)[None, :]]                                    # (N, P) gain of edge [c, p]
    prob = np.full((N, P, 4), 0.25)
    for _ in range(ITERS):
        mean_e = (prob * QPSK).sum(-1) * h                                   # edge contribution to its observation
        var_e = (prob * np.abs(QPSK) ** 2).sum(-1) * np.abs(h) ** 2 - np.abs(mean_e) ** 2
        tot_m = np.zeros(N, complex); tot_v = np.zeros(N)
        np.add.at(tot_m, rows, mean_e); np.add.at(tot_v, rows, var_e)
        mu = tot_m[rows] - mean_e                                            # interference seen by edge [c, p]
        var = np.maximum(tot_v[rows] - var_e, 0) + s2
        ll = -np.abs(y[rows][..., None] - mu[..., None] - h[..., None] * QPSK) ** 2 / var[..., None]   # (N, P, 4)
        ext = ll.sum(1, keepdims=True) - ll                                  # product over the other edges of c
        ext -= ext.max(-1, keepdims=True)
        new = np.exp(ext); new /= new.sum(-1, keepdims=True)
        prob = DAMP * new + (1 - DAMP) * prob
    return ll.sum(1).argmax(-1)


def lmmse_detect(y, loc, taps, s2):
    H = np.zeros((N, N), complex)
    m = np.arange(N)
    for p in range(len(loc)):
        H[m, (m + loc[p]) % N] = taps[:, p]
    xh = np.linalg.solve(H.conj().T @ H + s2 * np.eye(N), H.conj().T @ y)
    return np.abs(xh[:, None] - QPSK[None, :]).argmin(1)


BITS = np.array([[0, 0], [0, 1], [1, 0], [1, 1]])


def one(job):
    seed, P = job
    rng = np.random.default_rng([seed, P])
    cells = [(l, k) for l in range(LMAX + 1) for k in range(-KMAX, KMAX + 1)]
    paths = [cells[i] for i in rng.choice(len(cells), P, replace=False)]
    gains = (rng.standard_normal(P) + 1j * rng.standard_normal(P)) / np.sqrt(2 * P)
    idx = rng.integers(0, 4, N)
    x = QPSK[idx]
    w = (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / np.sqrt(2)
    eff = {C: effective(C, paths, gains) for C in (C_STD, C_INJ)}
    plane, extra = counts(paths, eff[C_STD][0], eff[C_INJ][0])
    errs = {}
    for C, (loc, taps) in eff.items():
        clean = (taps * x[(np.arange(N)[:, None] + loc[None, :]) % N]).sum(1)
        for det, fn in (("MP", mp_detect), ("LMMSE", lmmse_detect)):
            errs[f"{det}_C{C}"] = [int((BITS[fn(clean + np.sqrt(10 ** (-s / 10)) * w, loc, taps, 10 ** (-s / 10))] != BITS[idx]).sum())
                                   for s in SNRS_DB]
    return {"seed": seed, "plane": plane, "extra": extra, "errs": errs}


def run(args):
    start = time.time()
    out = {"_argv": sys.argv, "_config": {**vars(args), "out": str(args.out), "N": N, "lmax": LMAX, "kmax": KMAX, "C_std": C_STD, "C_inj": C_INJ,
                                         "snrs_db": SNRS_DB, "iters": ITERS, "damping": DAMP, "bits_per_realization": 2 * N,
                                         "sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}, "P": {}}
    for P in args.paths:
        with Pool(args.procs) as pool:
            rows = pool.map(one, [(args.seed + i, P) for i in range(args.realizations)], chunksize=8)
        out["P"][str(P)] = rows
        print(f"RUN P={P} realizations={len(rows)} share with extra>=1: {np.mean([r['extra'] >= 1 for r in rows]):.3f} "
              f"share with plane>=1: {np.mean([r['plane'] >= 1 for r in rows]):.3f} wall={time.time() - start:.0f}s", flush=True)
        args.out.write_text(json.dumps(out))
    print(f"core-seconds about {(time.time() - start) * args.procs:.0f}")


def snr_at(ber):
    """SNR (dB) where log10(BER) crosses TARGET_BER by linear interpolation; None if never below it on the grid."""
    lb = np.log10(np.maximum(ber, 1e-12))
    t = np.log10(TARGET_BER)
    for i in range(len(SNRS_DB) - 1):
        if lb[i] >= t > lb[i + 1]:
            return SNRS_DB[i] + (lb[i] - t) / (lb[i] - lb[i + 1]) * (SNRS_DB[i + 1] - SNRS_DB[i])
    return None


def group_stats(rows, rng):
    """Pooled BER curves per arm, the gap std - inj for MP and LMMSE, and a bootstrap over realizations."""
    E = {a: np.array([r["errs"][a] for r in rows], float) for a in rows[0]["errs"]}
    nb = 2 * N

    def gaps(sel):
        ber = {a: v[sel].sum(0) / (len(sel) * nb) for a, v in E.items()}
        res = {}
        for det in ("MP", "LMMSE"):
            s, i = snr_at(ber[f"{det}_C{C_STD}"]), snr_at(ber[f"{det}_C{C_INJ}"])
            res[det] = (s - i) if (s is not None and i is not None) else None
            res[det + "_ratio"] = [float(ber[f"{det}_C{C_STD}"][j] / max(ber[f"{det}_C{C_INJ}"][j], 0.5 / (len(sel) * nb))) for j in (-2, -1)]
        return ber, res

    ber, point = gaps(np.arange(len(rows)))
    draws = [gaps(rng.integers(0, len(rows), len(rows)))[1] for _ in range(BOOT)]
    ci = {}
    for det in ("MP", "LMMSE"):
        v = [d[det] for d in draws if d[det] is not None]
        ci[det] = (np.percentile(v, [2.5, 97.5]).tolist() if len(v) >= 0.9 * BOOT else None)
        ci[det + "_ratio_low"] = [float(np.percentile([d[det + "_ratio"][j] for d in draws], 2.5)) for j in (0, 1)]
    return ber, point, ci


def readout(args):
    d = json.loads(args.out.read_text())
    rng = np.random.default_rng(BOOT_SEED)
    verdicts = {}
    for P, rows in d["P"].items():
        print(f"== P = {P}: {len(rows)} realizations; SNR grid {SNRS_DB}")
        res = {}
        for label, sel in (("extra>=1", [r for r in rows if r["extra"] >= 1]), ("extra=0", [r for r in rows if r["extra"] == 0])):
            if len(sel) < args.min_group:
                print(f"{label}: only {len(sel)} realizations, not read"); res[label] = None; continue
            ber, point, ci = group_stats(sel, rng)
            res[label] = (point, ci)
            for a in sorted(ber):
                print(f"  {label:9s} n={len(sel):5d} {a:9s} BER " + " ".join(f"{b:.2e}" for b in ber[a]))
            for det in ("MP", "LMMSE"):
                g = "not reached" if point[det] is None else f"{point[det]:+.2f} dB CI {None if ci[det] is None else [round(c, 2) for c in ci[det]]}"
                print(f"  {label:9s} {det}: SNR@{TARGET_BER:g}(C={C_STD}) - SNR@(C={C_INJ}) = {g}; BER ratio at the two highest SNRs "
                      f"{[round(x, 2) for x in point[det + '_ratio']]} (2.5% bound {[round(x, 2) for x in ci[det + '_ratio_low']]})")
        if res["extra>=1"] is None or res["extra=0"] is None:
            verdicts[P] = "VOID"; continue
        (p1, c1), (p0, c0) = res["extra>=1"], res["extra=0"]
        if p1["MP"] is not None:                                            # performance reading
            hit = p1["MP"] >= 1.0 and c1["MP"] is not None and c1["MP"][0] >= 0.5
            miss = p1["MP"] < 0.5
        else:                                                               # floor reading: an arm never reaches the target
            hit = min(p1["MP_ratio"]) >= FLOOR_RATIO and min(c1["MP_ratio_low"]) >= 2.0
            miss = max(p1["MP_ratio"]) < 1.5
        control = (p0["MP"] is not None and abs(p0["MP"]) <= 0.3) and (p1["LMMSE"] is not None and abs(p1["LMMSE"]) <= 0.2)
        verdicts[P] = "TEETH" if hit and control else "NO_TEETH" if miss else "IN_BETWEEN"
        print(f"  verdict P={P}: gap on extra>=1 hit={bool(hit)}, controls (MP gap on extra=0 within 0.3 dB, LMMSE gap within 0.2 dB)={bool(control)} -> {verdicts[P]}")
    main = verdicts.get(str(d["_config"]["paths"][0]), "VOID")
    print(f"VERDICT (main case P = {d['_config']['paths'][0]}): {main}; other P are scope readouts: {verdicts}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run", "readout"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--procs", type=int, default=8)
    parser.add_argument("--paths", type=int, nargs="+", default=[6, 4])
    parser.add_argument("--realizations", type=int, default=3000)
    parser.add_argument("--seed", type=int, default=27100000)
    parser.add_argument("--min-group", type=int, default=50, help="smallest group that is read (smoke: 5)")
    args = parser.parse_args()
    {"run": run, "readout": readout}[args.mode](args)


if __name__ == "__main__":
    main()
