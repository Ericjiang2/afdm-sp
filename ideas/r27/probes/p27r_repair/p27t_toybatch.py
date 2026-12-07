#!/usr/bin/env python3
"""p27t_toybatch: the laptop toy of toy_refgauge.py over many seeds and all nine p27q / p27r patterns.
Synthetic users only (p25n_phase.selftest's ray model, two users per draw); no track, no scored data, no
verdict on the lead. Readouts per pattern: gauge-invariant prediction error at the payload instants for
GENIE, SYNC_LOO and REFGAUGE, and how often SYNC_LOO ends on a wrong frequency-gauge alias.
Purpose and what will be done with each outcome: ideas/r27/requests/p27t_toybatch.md.
Modes: run, readout."""
import argparse, json, sys, time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
import toy_refgauge as T          # imports p27r_repair (pattern tables, bind) and sets P11.K = 2

R, F, Q, N, P11 = T.R, T.F, T.Q, T.N, T.P11
PATTERNS = ("F1a", "F1b", "F2a", "F2b", "F3a", "F3b", "R22", "R21", "R23")


def one(job):
    name, seed = job
    (R.bind if name in R.VARIANTS else Q.bind)(name)
    rng = np.random.default_rng([seed, 27])
    us = T.users(rng, N.TIMES)
    seen, theta = [], []
    for clean, _ in us:
        noise = np.sqrt(N.S2 / 2) * (rng.standard_normal(clean.shape) + 1j * rng.standard_normal(clean.shape))
        th = rng.uniform(0, 2 * np.pi, N.PER_EPOCH)
        seen.append((clean + noise) * np.exp(1j * th)[:, None, None]); theta.append(th)
    arms = {"GENIE": theta, "SYNC_LOO": [N.align_user(s, t, ("SYNC_LOO",))["SYNC_LOO"] for s, t in zip(seen, theta)], "REFGAUGE": []}
    for s in seen:
        x = N.elements(s)
        arms["REFGAUGE"].append(F.refgauge(x, (abs(x[N.PRE]) ** 2).mean(0)))
    out = {"name": name, "seed": seed}
    for a, ths in arms.items():
        aligned = np.stack([s * np.exp(-1j * t)[:, None, None] for s, t in zip(seen, ths)])
        pred = P11.predict_est(name, aligned, N.FD, "EST", {(40, 1.0): None}, None)[(40, 1.0)][0]
        out[a] = [float(10 ** (T.err_db(pred[:, k], us[k][1])[0] / 10)) for k in range(T.KT)]          # linear error per user
    res = [N.residual(arms["SYNC_LOO"][k], theta[k], N.TIMES) for k in range(T.KT)]
    out["sync_resid_rad"] = [float(r[0]) for r in res]
    out["sync_alias"] = [bool(abs(r[2]) > F.ALIAS_HZ) for r in res]
    return out


def run(args):
    start = time.time()
    jobs = [(n, args.seed + i) for n in PATTERNS for i in range(args.draws)]
    with Pool(args.procs) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    args.out.write_text(json.dumps({"_argv": sys.argv, "_config": {"draws": args.draws, "seed": args.seed, "users_per_draw": T.KT, "patterns": PATTERNS,
                                    "freedom": {n: Q.FREEDOM[n] for n in PATTERNS}, "sha256": {Path(p).name: N.sha256(p) for p in (__file__, T.__file__, R.__file__, F.__file__, Q.__file__, N.__file__)}},
                                    "rows": rows}))
    print(f"RUN {len(rows)} draws, wall {time.time() - start:.0f}s, core-seconds about {(time.time() - start) * args.procs:.0f}")


def readout(args):
    d = json.loads(args.out.read_text())
    rng = np.random.default_rng(27)
    db = lambda v: 10 * np.log10(v)
    print(f"{'pattern':7s} {'d':>2s} {'draws':>5s} {'GENIE':>7s} {'SYNC_LOO':>9s} {'REFGAUGE':>9s} {'loss SYNC (dB) [95%]':>24s} {'loss REF':>9s} {'alias':>6s} {'resid':>6s}")
    for name in d["_config"]["patterns"]:
        rows = [r for r in d["rows"] if r["name"] == name]
        g, s, f = (np.array([r[a] for r in rows]).mean(1) for a in ("GENIE", "SYNC_LOO", "REFGAUGE"))   # per draw, mean over users (linear)
        idx = rng.integers(0, len(rows), (2000, len(rows)))
        ci = np.percentile(db(s[idx].mean(1)) - db(g[idx].mean(1)), [2.5, 97.5])
        print(f"{name:7s} {d['_config']['freedom'][name]:2d} {len(rows):5d} {db(g.mean()):7.2f} {db(s.mean()):9.2f} {db(f.mean()):9.2f} "
              f"{db(s.mean()) - db(g.mean()):+9.2f} [{ci[0]:+.2f}, {ci[1]:+.2f}] {db(f.mean()) - db(g.mean()):+9.2f} "
              f"{np.mean([r['sync_alias'] for r in rows]):6.3f} {np.mean([r['sync_resid_rad'] for r in rows]):6.3f}")
    print("TOY ONLY: synthetic users, no track; these numbers are not evidence for or against the lead, they inform whether to run p27q / p27r as written.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run", "readout"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--procs", type=int, default=16)
    parser.add_argument("--draws", type=int, default=100)
    parser.add_argument("--seed", type=int, default=27500000)
    args = parser.parse_args()
    {"run": run, "readout": readout}[args.mode](args)


if __name__ == "__main__":
    main()
