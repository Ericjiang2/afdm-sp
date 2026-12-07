#!/usr/bin/env python3
"""p27r_repair: one extra sounding per period, moved by one 0.25 ms tick. Does the count d of extra phase
freedoms predict whether the extra sounding repairs the pattern? (runner f, round 27, written 2026-12-07;
NOT to be run before Eric approves, like p27q. Request, decision table and predictions:
ideas/r27/requests/p27r_repair.md.)

Base pattern F3b = (2, 5, 28, 32), d = 3 (one of p27q's patterns). A fifth sounding per 10 ms is added at
tick 21, 22 or 23. From the pattern alone: d becomes 4, 1, 4, while the zero-fit proxy of the coherent
quality stays within 0.04 dB (-1.60 / -1.62 / -1.64 dB; p27q_select.proxy). The three variants have the same
number of soundings, the same base, the same two in-window soundings and the same single shortest gap, so
they take the same gauge branch; they differ in where one sounding sits, by one tick.

Everything is p27q_finegrid / p25q_pattern / p25n_phase by import. p27q_finegrid.run and .run_data are called
as they are, with its pattern tables rebound here. Two things are replaced because they cannot be called as
they are: p25q_pattern.bind asserts 82 soundings per epoch (here 102 for the five-sounding patterns), and
p27q_finegrid.check_selection / readout are specific to p27q's six patterns.
Tracks: p27q's seeds (tuning 51700-51723, held-out 52100-52123), so F3b here is p27q's F3b track for track
and the variants see the same channels. The D3 regression arm of p27q runs first here too.
Modes: count, selftest (laptop, about 2 s per pattern), data, run, readout.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve()
sys.path.insert(0, os.environ.get("P27Q_DIR", str(HERE.parents[1] / "p27q_finegrid")))
import p27q_finegrid as F  # noqa: E402  (rebinds p25q_pattern's tables for p27q's six patterns)

Q, N, P11, S = F.Q, F.N, F.P11, F.S
BASE = "F3b"
VARIANTS = {"R21": (2, 5, 21, 28, 32), "R22": (2, 5, 22, 28, 32), "R23": (2, 5, 23, 28, 32)}
D = {"R21": 4, "R22": 1, "R23": 4, BASE: 3}
GOOD, BAD = "R22", ("R21", "R23")
ORDER = ("R22", "R21", "R23", BASE)
GENIE_MATCH_DB = 0.3                       # the coherent rates of the variants must agree this well for a verdict

Q.POSITIONS.update(VARIANTS)
Q.FREEDOM.update({n: D[n] for n in VARIANTS})
Q.NEW = Q.NEW + tuple(VARIANTS)            # appended: F3b keeps p27q's noise-stream index
F.PATTERNS = {**{BASE: F.PATTERNS[BASE]}, **VARIANTS}
F.D, F.ORDER = D, ORDER


def bind(name):
    """p25q_pattern.bind with the pattern-size assertion generalized (20 periods plus two in-window soundings)."""
    ticks = Q.ticks_of(name)
    N.CHEB, N.TICKS, N.TIMES = name, ticks, P11.setup_pattern(name)[1]
    N.PER_EPOCH, N.PRE = len(ticks), ticks < 0
    N.NPRE, N.POINT = int(N.PRE.sum()), Q.ALIGN_POINT
    assert Q.freedom(Q.POSITIONS[name]) == Q.FREEDOM[name], f"{name}: freedom count differs from the request"
    assert len(ticks) == 20 * len(Q.POSITIONS[name]) + 2 and len(ticks) - N.NPRE == 2, "pattern size"
    assert len(np.unique(ticks // N.SLOT_TICKS)) == len(ticks), "two soundings share a slot"
    assert np.allclose(N.TIMES, ticks * N.TICK_S) and N.PRE[:N.NPRE].all() and not N.PRE[N.NPRE:].any(), "pattern order"


Q.bind = bind


def check_design():
    for name, pos in VARIANTS.items():
        gaps = np.diff(Q.ticks_of(name))
        assert gaps.min() == 3 and int((gaps == 3).sum()) == 21, f"{name}: the shortest gap is not the single (2, 5) pair"
        assert Q.freedom(pos) == D[name]
    assert Q.freedom(Q.POSITIONS[BASE]) == D[BASE] and Q.NEW.index(BASE) == 7     # p27q's index of F3b
    q = {n: 10 * np.log10(S.proxy(p)) for n, p in VARIANTS.items()}
    assert max(q.values()) - min(q.values()) < 0.05, q
    return q


F.check_selection = check_design


def readout(args):
    d = json.loads(args.out.read_text())
    pats = {n: b for n, b in d["patterns"].items() if n != F.REG}
    n = len(d["_config"]["eval_seeds"])
    boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, n, (P11.BOOTSTRAPS, n))
    eff = lambda name, arm: P11.effects(np.asarray(pats[name]["splits"]["learn"][arm]["rate_by_track_epoch"]).mean(1))
    fmt = lambda s: f"{s['mean']:+.3f} [{s['ci95'][0]:+.3f}, {s['ci95'][1]:+.3f}]"
    rival = {name: pats[name]["rival"] for name in pats}                              # chosen on the tuning tracks (p27q_finegrid.run)
    loss = {name: eff(name, "GENIE") - eff(name, rival[name]) for name in pats}
    loss_fg = {name: eff(name, "GENIE") - eff(name, "SYNC_LOO_FGAUGE") for name in pats}   # with the true frequency gauge
    print(f"{'pattern':8s} {'d':>2s} {'arm':16s} {'rate':>7s} {'window':>6s} {'alpha':>6s} {'resid_rms':>9s} {'>1rad':>6s} {'alias':>6s}")
    for name, b in d["patterns"].items():
        for a in b["splits"]["learn"]:
            v, s = b["splits"]["learn"][a], b["selected"][a]
            print(f"{name:8s} {d['_config']['freedom'][name]:2d} {a:16s} {v['rate']:7.4f} {s['window']:6d} {s['alpha']:6.3g} "
                  f"{v['residual_rms_rad']:9.3f} {v['share_off_by_1rad']:6.3f} {v['share_gauge_alias']:6.3f}")
    for name in pats:
        print(f"LOSS({name}, d = {D[name]}) = GENIE - {rival[name]} = {fmt(P11.summarize(loss[name], boot))} dB;  "
              f"GENIE - SYNC_LOO {fmt(P11.summarize(eff(name, 'GENIE') - eff(name, 'SYNC_LOO'), boot))};  "
              f"GENIE - REFGAUGE {fmt(P11.summarize(eff(name, 'GENIE') - eff(name, 'REFGAUGE'), boot))};  "
              f"SYNC_LOO with the true frequency gauge {fmt(P11.summarize(loss_fg[name], boot))} dB;  "
              f"GENIE - LOO_TRUTHINIT = {fmt(P11.summarize(eff(name, 'GENIE') - eff(name, 'LOO_TRUTHINIT'), boot))} dB")
    print("CHECKS", json.dumps(d["checks"]))
    if d["_config"]["smoke"]:
        print("SMOKE RUN: no verdict")
        return
    finite = all(np.isfinite(np.asarray(v["rate_by_track_epoch"])).all() for b in pats.values() for v in b["splits"]["learn"].values())
    if not d["checks"].get("d3_reproduces_p25q", {"ok": False})["ok"] or not set(VARIANTS) <= set(pats) or not finite:
        print(f"VERDICT VOID (D3 does not reproduce p25q, or a five-sounding variant is missing, or a rate is not finite [{finite}]): status question")
        return
    contrast = {b: P11.summarize(loss[b] - loss[GOOD], boot) for b in BAD}
    genie = {b: P11.summarize(eff(b, "GENIE") - eff(GOOD, "GENIE"), boot) for b in BAD}
    clean = all(abs(g["mean"]) <= GENIE_MATCH_DB for g in genie.values())
    hit = all(c["mean"] >= 1.0 and c["ci95"][0] >= 0.5 for c in contrast.values())
    miss = all(c["mean"] < 0.5 for c in contrast.values())
    verdict = ("VOID_NOT_MATCHED" if not clean else "REPAIR_PREDICTED" if hit else "NOT_PREDICTED" if miss else "IN_BETWEEN")
    for b in BAD:
        print(f"LOSS({b}, d = 4) - LOSS({GOOD}, d = 1) = {fmt(contrast[b])} dB;  GENIE({b}) - GENIE({GOOD}) = {fmt(genie[b])} dB")
    print(f"mean coherent rates within the {GENIE_MATCH_DB} dB screen: {bool(clean)}  -> {verdict}")
    carriers = []
    for b in BAD:
        c_sync = P11.summarize((eff(b, "GENIE") - eff(b, "SYNC_LOO")) - (eff(GOOD, "GENIE") - eff(GOOD, "SYNC_LOO")), boot)
        c_fg = P11.summarize(loss_fg[b] - loss_fg[GOOD], boot)
        carriers.append("not read" if c_sync["mean"] < 0.5 else "residual phase" if c_fg["mean"] >= 0.5 * c_sync["mean"] else "frequency gauge")
        print(f"mechanism readout: SYNC_LOO contrast {b} - {GOOD} = {fmt(c_sync)} dB; under the true frequency gauge {fmt(c_fg)} dB -> {carriers[-1]}")
    read = [c for c in carriers if c != "not read"]
    print("mechanism (rule written before the run: a contrast of at least 0.5 dB is carried by the residual phase if at least half of it survives "
          "the true frequency gauge; the two contrasts must agree): " + ("not read" if not read else read[0] if len(set(read)) == 1 and len(read) == 2 else "mixed"))
    print("readout: share of wrong frequency-gauge aliases in SYNC_LOO: " + ", ".join(
        f"{name} (d={D[name]}) {pats[name]['splits']['learn']['SYNC_LOO']['share_gauge_alias']:.3f}" for name in pats))
    for b in BAD:
        print(f"readout: rival({GOOD}) - rival({b}) = {fmt(P11.summarize(eff(GOOD, rival[GOOD]) - eff(b, rival[b]), boot))} dB")
    if BASE in pats:
        for v in ORDER[:3]:
            print(f"readout: rival({v}, five soundings) - rival({BASE}, four) = {fmt(P11.summarize(eff(v, rival[v]) - eff(BASE, rival[BASE]), boot))} dB;  "
                  f"GENIE({v}) - GENIE({BASE}) = {fmt(P11.summarize(eff(v, 'GENIE') - eff(BASE, 'GENIE'), boot))} dB")
    print("readout: residual phase rms (rad) of SYNC_LOO: " + ", ".join(
        f"{name} (d={D[name]}) {pats[name]['splits']['learn']['SYNC_LOO']['residual_rms_rad']:.3f}" for name in pats))
    print("core seconds per track", {k: round(v, 1) for k, v in d["core_seconds_per_track"].items()})


def run(args):
    """p27q_finegrid.run, then this file's hash and design are added to the JSON it wrote."""
    try:
        F.run(args)
    finally:
        if args.out.exists():
            d = json.loads(args.out.read_text())
            d["_config"]["sha256"][HERE.name] = N.sha256(HERE)
            d["_config"]["p27r"] = {"base": BASE, "variants": {k: list(v) for k, v in VARIANTS.items()}, "freedom": D}
            N.write_json(args.out, d)


def count(args):
    q = check_design()
    for name in ORDER:
        t = Q.ticks_of(name)
        gaps = np.diff(t)
        print(f"{name:4s} positions {Q.POSITIONS[name]} d = {Q.freedom(Q.POSITIONS[name])}; soundings {len(t)}, in-window at ticks {t[t > 0].tolist()}; "
              f"shortest gap {gaps.min()} x{int((gaps == gaps.min()).sum())}; slots distinct: {len(np.unique(t // N.SLOT_TICKS)) == len(t)}; "
              f"proxy {q.get(name, 10 * np.log10(S.proxy(Q.POSITIONS[name]))):.2f} dB; noise-stream index {Q.NEW.index(name)}")


def selftest(args):
    for name in args.patterns:
        bind(name)
        print(f"== {name} (d = {D[name]})")
        N.selftest(argparse.Namespace(seed=args.seed, arms=["SYNC", "SYNC_LOO", "LOO_TRUTHINIT"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("count", "selftest", "data", "run", "readout"))
    parser.add_argument("--tracks", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--p25q-json", type=Path, default=HERE.parents[3] / "r25" / "probes" / "p25q_pattern" / "p25q_pattern.json")
    parser.add_argument("--procs", type=int, default=16)
    parser.add_argument("--patterns", nargs="+", default=list(ORDER), choices=list(ORDER))
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--seed", type=int, default=8191)
    args = parser.parse_args()
    if args.mode == "data":
        args.patterns = [F.REG] + [n for n in ORDER if n in args.patterns]
    {"count": count, "selftest": selftest, "data": F.run_data, "run": run, "readout": readout}[args.mode](args)


if __name__ == "__main__":
    main()
