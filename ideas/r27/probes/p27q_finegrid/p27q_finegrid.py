#!/usr/bin/env python3
"""p27q_finegrid: is the count d of extra phase freedoms the reason some sounding patterns lose more when
every sounding carries a random common phase? (runner f, round 27, written 2026-12-07; NOT to be run before
Eric approves: ideas/prompts/round-27.md. Request, selection rule, decision table and predictions:
ideas/r27/requests/p27q_finegrid.md.)

p25q found LOSS(D3, d = 3) - LOSS(D0, d = 0) = +2.59 dB, but D0 sits on a coarse lattice and its loss is
+0.27 or +2.13 dB depending on how the frequency gauge is centred, so that result cannot be attributed to d.
Here six unseen patterns of one family are compared, two for each of d = 1, 2, 3, chosen from the pattern
alone by p27q_select.py: same fine lattice, same two in-window soundings (0.5 and 1.25 ms), the same single
shortest gap, hence the same gauge rule (the branch C10s takes, p25n's code line for line), and a matched
zero-fit proxy of the coherent quality.

Everything except the pattern list, the seeds and the readout is p25q_pattern / p25n_phase, used by import
with module constants rebound (p25q_pattern.bind, .field, .one). run() and run_data() are copied from
p25q_pattern (source: ideas/r25/probes/p25q_pattern/p25q_pattern.py, functions run, run_data) with these
changes: no cached C10s tracks (that cache was deleted on 12-06), own seed lists, per-pattern split plan,
and a regression arm. They cannot be called as they are because they assert the deleted cache's seed files
and hard-code the D0 / D3 / C10s plan. one() is copied from p25q_pattern.one with one arm added
(SYNC_LOO_FGAUGE, below) and p25q's D0-only arm removed; p25q's cannot be called because its arm list is fixed.

Second rival REFGAUGE (both splits; added 2026-12-07 after asking whether a receiver that needs no
cross-sounding alignment makes the question disappear, LESSONS 1): every sounding is referenced to the phase
of its own strongest (tap, beam) element, then the common frequency shift is centred with p25n's recentre.
It uses one sounding at a time, so the count d cannot touch it. Per pattern the verdict takes whichever of
SYNC_LOO and REFGAUGE has the higher rate on the tuning tracks (as p25n chose its rival).

Readout-only arm SYNC_LOO_FGAUGE (held-out tracks): SYNC_LOO's alignment with its frequency-shift gauge
replaced by the true one (the shift that N.residual fits between the estimated and the true phases is
removed). p25q showed that the loss of a pattern can sit in how the frequency gauge is fixed (D0: +0.27 or
+2.13 dB) rather than in the phases; this arm separates the two for every pattern. It does not enter the
verdict; a pre-written rule in readout() names the mechanism from it.

Regression arm (checked before any new pattern runs): D3 is regenerated on p25q's first four held-out seeds
with p25q's own generator and noise stream, and its GENIE and SYNC_LOO rates must reproduce the per-track
numbers stored in p25q_pattern.json. A failure voids the run.

New tracks use fresh seeds (no probe of rounds 19-26 used them), so neither the channels nor the patterns
have been seen. Arms per new pattern: GENIE, SYNC_LOO (window and regularization chosen per pattern and arm
on the tuning tracks, as in p25q) and, on the held-out tracks only, the diagnostics LOO_TRUTHINIT and SYNC_LOO_FGAUGE.
Modes: count, selftest (a few seconds each, laptop), data, run, readout.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
import json
from multiprocessing import Pool
from pathlib import Path
import sys
import time

import numpy as np
from scipy.fft import ifft

HERE = Path(__file__).resolve()
sys.path.insert(0, os.environ.get("P25Q_DIR", str(HERE.parents[3] / "r25" / "probes" / "p25q_pattern")))
sys.path.insert(0, str(HERE.parent))
import p25q_pattern as Q  # noqa: E402
import p27q_select as S   # noqa: E402

N, P11, P15 = Q.N, Q.P11, Q.P15
PATTERNS = {"F1a": (2, 5, 25, 35), "F1b": (2, 5, 22, 28), "F2a": (2, 5, 22, 34),
            "F2b": (2, 5, 23, 34), "F3a": (2, 5, 27, 34), "F3b": (2, 5, 28, 32)}   # p27q_select.py's output
D = {name: int(name[1]) for name in PATTERNS}
ORDER = ("F1a", "F3a", "F2a", "F1b", "F3b", "F2b")   # one pattern per d first, so a timeout keeps a usable subset
TUNE_SEEDS, EVAL_SEEDS = list(range(51700, 51724)), list(range(52100, 52124))
SMOKE_SEEDS = {"tune": [51690], "learn": [52090]}        # smoke only; not in the formal lists
REG, REG_SEEDS, REG_TOL = "D3", Q.EVAL_SEEDS[:4], 2e-3    # regression: p25q's D3 on its first four held-out seeds
REG_POINT = (40, 0.03)                                    # the point p25q selected for D3 (both arms)
ARMS = ("GENIE", "SYNC_LOO", "REFGAUGE", "LOO_TRUTHINIT", "SYNC_LOO_FGAUGE")
RIVALS = ("SYNC_LOO", "REFGAUGE")                         # the verdict uses, per pattern, the one with the higher tuning rate
EXTRA = ("LOO_TRUTHINIT", "SYNC_LOO_FGAUGE")              # held-out tracks of the new patterns only
ALIAS_HZ = 600.0                                          # |fitted gauge shift| above this = a wrong alias (aliases are 1333 Hz apart)
MATCH_DB = 0.5                                            # readout flag: spread of GENIE over the six patterns

# Rebind p25q_pattern's tables (its functions read them at call time). D0 and D3 keep their places in NEW:
# field() takes the noise stream of a pattern from its index there, and D3 must get p25q's stream.
Q.POSITIONS.update(PATTERNS)
Q.FREEDOM.update(D)
Q.NEW = ("D0", "D3") + tuple(PATTERNS)


def check_selection():
    chosen = S.select()[4]
    got = {f"F{k}{'ab'[i]}": tuple(p) for k, group in chosen.items() for i, p in enumerate(group)}
    assert got == PATTERNS, f"p27q_select.py no longer gives the hard-coded patterns: {got}"


def plan(name, smoke):
    """Seeds per split. The smoke run of a new pattern uses its own seeds (LESSONS 7: never the formal ones), so it
    shows nothing about the scored tracks; the D3 regression smoke uses p25q's first held-out seed."""
    if name == REG:
        return {"learn": REG_SEEDS[:1] if smoke else REG_SEEDS}
    return dict(SMOKE_SEEDS) if smoke else {"tune": TUNE_SEEDS, "learn": EVAL_SEEDS}


def stem(args, name, split):
    return args.tracks / f"{name}_{split}"


def run_data(args):
    args.tracks.mkdir(parents=True, exist_ok=True)
    for name in args.patterns:
        for split, seeds in plan(name, args.smoke).items():
            base = stem(args, name, split)
            marker = Path(f"{base}_seeds.json")
            if marker.exists():
                assert json.loads(marker.read_text()) == seeds, "the track folder holds other tracks"
                continue
            start = time.monotonic()
            with Pool(args.procs) as pool:
                obs, truth = zip(*pool.map(Q.field, [(name, s) for s in seeds], chunksize=1))
            np.save(f"{base}_obs.npy", np.stack(obs))
            np.save(f"{base}_truth.npy", np.stack(truth))
            marker.write_text(json.dumps(seeds))
            print(f"DATA {name} {split} tracks={len(seeds)} obs={np.stack(obs).shape} wall={time.monotonic() - start:.0f}s", flush=True)


def refgauge(x, weight):
    """Phase of every sounding := phase of its strongest element (x[:, 0]; elements() sorts by pre-window power),
    then p25n's centring of the occupied Doppler range, with per-element Dopplers read from the shortest gap of
    the pre-window soundings. No sounding is compared with another one before the centring."""
    theta = np.angle(x[:, 0])
    fe = N.short_doppler((x * np.exp(-1j * theta)[:, None])[N.PRE], N.TICKS[N.PRE])
    return N.recentre(theta, fe, weight, N.TIMES)


def one(job):
    """p25q_pattern.one with the arm list of this probe. GENIE and SYNC_LOO are computed exactly as there
    (same phase draws, same alignment calls), so the D3 regression compares like with like."""
    base, name, split, index, seed = job
    Q.bind(name)
    extra = EXTRA if (split == "learn" and name != REG) else ()
    obs = np.load(f"{base}_obs.npy", mmap_mode="r")[index]
    truth = np.asarray(np.load(f"{base}_truth.npy", mmap_mode="r")[index])
    antenna = ifft(truth, axis=-1, norm="ortho")                      # (EPOCHS, NPAY, K, M)
    phases = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(N.PHASE_KEY,))).uniform(
        0, 2 * np.pi, (N.EPOCHS, N.K, N.PER_EPOCH))               # p25n's stream for this seed
    points = [(w, 1.0) for w in Q.WINDOWS]
    arms = (ARMS[:2] if name == REG else ARMS[:3]) + extra
    rates = {a: [] for a in arms}
    resid = {a: [] for a in arms}
    start = time.process_time()
    for j in range(N.EPOCHS):
        looks = np.asarray(obs[:, j * N.PER_EPOCH:(j + 1) * N.PER_EPOCH]).astype(complex)   # (K, soundings, NF, M)
        seen = looks * np.exp(1j * phases[j])[:, :, None, None]
        theta = [N.align_user(seen[k], phases[j, k], tuple(a for a in arms if a in ("GENIE", "SYNC_LOO", "LOO_TRUTHINIT"))) for k in range(N.K)]
        if "REFGAUGE" in arms:
            for k in range(N.K):
                x = N.elements(seen[k])
                theta[k]["REFGAUGE"] = refgauge(x, (abs(x[N.PRE]) ** 2).mean(0))
        if "SYNC_LOO_FGAUGE" in arms:
            for k in range(N.K):
                shift = N.residual(theta[k]["SYNC_LOO"], phases[j, k], N.TIMES)[2]
                theta[k]["SYNC_LOO_FGAUGE"] = theta[k]["SYNC_LOO"] - 2 * np.pi * shift * N.TIMES
        hf = antenna[j].swapaxes(-1, -2)
        for a in arms:
            aligned = np.stack([seen[k] * np.exp(-1j * theta[k][a])[:, None, None] for k in range(N.K)])
            pred = P11.predict_est(name, aligned, N.FD, "EST", dict.fromkeys(points), None)
            rates[a].append([P11.rates_for_grid(pred[p][0].swapaxes(-1, -2), hf, P15.ALPHAS).tolist() for p in points])
            resid[a].append([N.residual(theta[k][a], phases[j, k], N.TIMES) for k in range(N.K)])
    return rates, resid, time.process_time() - start


def regression(block, reference, smoke):
    """Largest |rate - p25q's rate| over the regenerated D3 tracks (per track and epoch), both arms."""
    worst = 0.0
    for arm in ("GENIE", "SYNC_LOO"):
        new = np.asarray(block["splits"]["learn"][arm]["rate_by_track_epoch"])
        old = np.asarray(reference["patterns"][REG]["splits"]["learn"][arm]["rate_by_track_epoch"])[:len(new)]
        assert reference["patterns"][REG]["selected"][arm]["window"] == REG_POINT[0]
        assert reference["patterns"][REG]["selected"][arm]["alpha"] == REG_POINT[1]
        if new.shape != old.shape or not (np.isfinite(new).all() and np.isfinite(old).all()):
            return {"max_abs_rate_diff": None, "tolerance": REG_TOL, "tracks": len(new), "ok": False, "smoke": bool(smoke),
                    "reason": f"{arm}: shape {new.shape} vs {old.shape} or a non-finite rate"}
        worst = max(worst, float(abs(new - old).max()))
    return {"max_abs_rate_diff": worst, "tolerance": REG_TOL, "tracks": len(new), "ok": bool(worst <= REG_TOL), "smoke": bool(smoke)}


def run(args):
    check_selection()
    reference = json.loads(args.p25q_json.read_text())
    assert reference["_config"]["eval_seeds"][:len(REG_SEEDS)] == REG_SEEDS and not reference["_config"]["smoke"]
    alphas = list(P15.ALPHAS)
    names = [REG] + [n for n in ORDER if n in args.patterns]
    out = {"_argv": sys.argv,
           "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}, "cell": N.CELL,
                       "positions": {n: list(Q.POSITIONS[n]) for n in names}, "freedom": {n: Q.freedom(Q.POSITIONS[n]) for n in names},
                       "order": names, "windows": Q.WINDOWS, "align_point": Q.ALIGN_POINT, "alphas": alphas,
                       "tune_seeds": plan("F1a", args.smoke)["tune"], "eval_seeds": plan("F1a", args.smoke)["learn"],
                       "regression": {"pattern": REG, "seeds": plan(REG, args.smoke)["learn"], "point": REG_POINT, "tolerance": REG_TOL},
                       "phase_key": N.PHASE_KEY, "noise_key": Q.NOISE_KEY, "new_index": {n: Q.NEW.index(n) for n in names},
                       "fd_blind_hz": N.FD, "smoke": bool(args.smoke),
                       "select": {"family": "(2, 5, a, b), 20 <= a, a + 4 <= b <= 38, four slots", "fd_true_hz": S.FD_TRUE,
                                  "snr_db": S.SNR_DB, "lookback_ticks": S.LOOKBACK_TICKS, "per_d": S.PER_D},
                       "sha256": {Path(p).name: N.sha256(p) for p in (__file__, S.__file__, Q.__file__, N.__file__, Q.P24.__file__, P11.__file__, str(args.p25q_json))}},
           "patterns": {}, "checks": {}, "wall_seconds": {}, "core_seconds_per_track": {}}
    for name in names:
        Q.bind(name)
        pl = plan(name, args.smoke)
        jobs = [(str(stem(args, name, split)), name, split, i, s) for split, v in pl.items() for i, s in enumerate(v)]
        clock = time.time()
        with Pool(args.procs) as pool:
            rows = pool.map(one, jobs, chunksize=1)
        block = {"selected": {}, "splits": {}}
        part = {split: [r for j, r in zip(jobs, rows) if j[2] == split] for split in pl}
        rate = {split: {a: np.asarray([r[0][a] for r in v]) for a in v[0][0]} for split, v in part.items()}   # (tracks, epochs, windows, alphas)
        for a in ARMS:
            if name == REG:
                w, i = Q.WINDOWS.index(REG_POINT[0]), alphas.index(REG_POINT[1])
            else:
                source = a if a in rate["tune"] else "SYNC_LOO"     # the diagnostic arms take SYNC_LOO's choice
                w, i = np.unravel_index(rate["tune"][source].mean((0, 1)).argmax(), (len(Q.WINDOWS), len(alphas)))
            block["selected"][a] = {"window": Q.WINDOWS[w], "alpha": alphas[i], "index": [int(w), int(i)]}
        tuned = {a: float(rate["tune"][a][:, :, block["selected"][a]["index"][0], block["selected"][a]["index"][1]].mean())
                 for a in RIVALS if name != REG}
        block["rival"] = max(tuned, key=tuned.get) if tuned else "SYNC_LOO"
        block["rival_tuning_rates"] = tuned
        for split, v in part.items():
            block["splits"][split] = {}
            for a in rate[split]:
                res = np.asarray([r[1][a] for r in v])              # (tracks, epochs, K, 3)
                w, i = block["selected"][a]["index"]
                block["splits"][split][a] = {
                    "rate": float(rate[split][a][:, :, w, i].mean()), "rate_by_track_epoch": rate[split][a][:, :, w, i].tolist(),
                    "rate_p25n_point": rate[split][a][:, :, Q.WINDOWS.index(40), alphas.index(0.03)].tolist(),
                    "residual_rms_rad": float(res[..., 0].mean()), "share_off_by_1rad": float(res[..., 1].mean()),
                    "share_gauge_alias": float((abs(res[..., 2]) > ALIAS_HZ).mean())}
        out["patterns"][name] = block
        out["wall_seconds"][name] = time.time() - clock
        out["core_seconds_per_track"][name] = float(np.mean([r[2] for r in rows]))
        if name == REG:
            out["checks"]["d3_reproduces_p25q"] = regression(block, reference, args.smoke)
        N.write_json(args.out, out)
        print("RUN", name, {a: round(v["rate"], 4) for a, v in block["splits"]["learn"].items()}, f"{out['wall_seconds'][name]:.0f}s", flush=True)
        if name == REG and not out["checks"]["d3_reproduces_p25q"]["ok"]:
            print("REGRESSION FAILED", json.dumps(out["checks"]["d3_reproduces_p25q"]), "-> stopping, verdict void", flush=True)
            sys.exit(3)


def readout(args):
    d = json.loads(args.out.read_text())
    pats = {n: b for n, b in d["patterns"].items() if n != REG}
    n = len(d["_config"]["eval_seeds"])
    boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, n, (P11.BOOTSTRAPS, n))
    eff = lambda name, arm: P11.effects(np.asarray(pats[name]["splits"]["learn"][arm]["rate_by_track_epoch"]).mean(1))
    fmt = lambda s: f"{s['mean']:+.3f} [{s['ci95'][0]:+.3f}, {s['ci95'][1]:+.3f}]"
    rival = {name: pats[name]["rival"] for name in pats}                             # chosen on the tuning tracks
    loss = {name: eff(name, "GENIE") - eff(name, rival[name]) for name in pats}       # dB per held-out track
    loss_fg = {name: eff(name, "GENIE") - eff(name, "SYNC_LOO_FGAUGE") for name in pats}   # the same with the true frequency gauge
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
    check = d["checks"].get("d3_reproduces_p25q", {"ok": False})
    print("CHECKS", json.dumps(d["checks"]))
    if d["_config"]["smoke"]:
        print("SMOKE RUN: no verdict")
        return
    if not check["ok"]:
        print("VERDICT VOID (D3 does not reproduce p25q): status question")
        return
    requested = set(d["_config"]["patterns"])
    finite = all(np.isfinite(np.asarray(v["rate_by_track_epoch"])).all() for b in pats.values() for v in b["splits"]["learn"].values())
    if set(pats) != requested or not finite:
        print(f"VERDICT VOID (requested {sorted(requested)}, finished {sorted(pats)}, all rates finite: {finite}): readouts above only, status question")
        return
    groups = {k: [name for name in pats if D[name] == k] for k in (1, 2, 3)}
    if requested == set(PATTERNS):
        scope = "FULL (two patterns per d)"
    elif requested == {"F1a", "F2a", "F3a"}:
        scope = "REDUCED (one pattern per d: the between-d gap cannot be compared with a within-d spread)"
    else:
        print(f"VERDICT VOID (the requested set {sorted(requested)} is neither the full nor the reduced design): status question")
        return
    L = {k: np.mean([loss[name] for name in g], axis=0) for k, g in groups.items()}   # per held-out track
    gap = P11.summarize(L[3] - L[1], boot)
    order = L[1].mean() <= L[2].mean() <= L[3].mean()
    separated = min(loss[name].mean() for name in groups[3]) > max(loss[name].mean() for name in groups[1])
    verdict = ("ATTRIBUTED" if gap["mean"] >= 1.0 and gap["ci95"][0] >= 0.5 and order and separated else
               "NOT_ATTRIBUTED" if gap["mean"] < 0.5 else "IN_BETWEEN")
    print(f"scope: {scope}")
    print("L(d) = " + ", ".join(f"d={k}: {fmt(P11.summarize(L[k], boot))}" for k in (1, 2, 3)) + " dB")
    print(f"L(3) - L(1) = {fmt(gap)} dB; L(1) <= L(2) <= L(3): {bool(order)}; every d=3 pattern above every d=1 pattern: {bool(separated)}  -> {verdict}")
    Lfg = {k: np.mean([loss_fg[name] for name in g], axis=0) for k, g in groups.items()}
    gap_fg = P11.summarize(Lfg[3] - Lfg[1], boot)
    gap_sync = float((np.mean([eff(n_, "GENIE") - eff(n_, "SYNC_LOO") for n_ in groups[3]], axis=0)
                      - np.mean([eff(n_, "GENIE") - eff(n_, "SYNC_LOO") for n_ in groups[1]], axis=0)).mean())
    carrier = ("not read (the SYNC_LOO gap is below 0.5 dB)" if gap_sync < 0.5 else
               "residual phase" if gap_fg["mean"] >= 0.5 * gap_sync else "frequency gauge (alias search or centring)")
    print(f"mechanism readout (rule written before the run: at least half of the gap must survive the true frequency gauge): "
          f"L(3) - L(1) with SYNC_LOO = {fmt(P11.summarize(np.mean([eff(n_, 'GENIE') - eff(n_, 'SYNC_LOO') for n_ in groups[3]], axis=0) - np.mean([eff(n_, 'GENIE') - eff(n_, 'SYNC_LOO') for n_ in groups[1]], axis=0), boot))} dB, "
          f"with SYNC_LOO under the true frequency gauge = {fmt(gap_fg)} dB -> carrier of the gap: {carrier}")
    print("readout: share of wrong frequency-gauge aliases in SYNC_LOO by d: " + ", ".join(
        f"d={k}: " + "/".join(f"{pats[name]['splits']['learn']['SYNC_LOO']['share_gauge_alias']:.3f}" for name in g) for k, g in groups.items()))
    print(f"readout: L(2) - L(1) = {fmt(P11.summarize(L[2] - L[1], boot))} dB;  L(3) - L(2) = {fmt(P11.summarize(L[3] - L[2], boot))} dB")
    for k, g in groups.items():
        if len(g) == 2:
            print(f"readout: within d = {k}: LOSS({g[0]}) - LOSS({g[1]}) = {fmt(P11.summarize(loss[g[0]] - loss[g[1]], boot))} dB")
    genie = {name: float(eff(name, 'GENIE').mean()) for name in pats}
    spread = max(genie.values()) - min(genie.values())
    print(f"readout: GENIE by pattern (dB) {json.dumps({k: round(v, 3) for k, v in genie.items()})}; spread {spread:.3f} dB "
          f"-> coherent quality {'matched' if spread <= MATCH_DB else 'NOT matched: the control is imperfect'} (flag at {MATCH_DB} dB)")
    print("readout: residual phase rms (rad) of SYNC_LOO by d: " + ", ".join(
        f"d={k}: " + "/".join(f"{pats[name]['splits']['learn']['SYNC_LOO']['residual_rms_rad']:.3f}" for name in g) for k, g in groups.items()))
    print("p25q for scale (other patterns, other seeds): LOSS(C10s, d=1) +0.542, LOSS(D3, d=3) +2.858, LOSS(D0, d=0) +0.265 / +2.129 dB")
    print("core seconds per track", {k: round(v, 1) for k, v in d["core_seconds_per_track"].items()})


def count(args):
    check_selection()
    for name, pos in PATTERNS.items():
        t = Q.ticks_of(name)
        gaps = np.diff(t)
        print(f"{name:4s} positions {pos} d = {Q.freedom(pos)} (name says {D[name]}); slots distinct: {len(np.unique(t // N.SLOT_TICKS)) == len(t)}; "
              f"soundings {len(t)}, in-window {int((t > 0).sum())} at ticks {t[t > 0].tolist()}; shortest gap {gaps.min()} x{int((gaps == gaps.min()).sum())}; "
              f"proxy {10 * np.log10(S.proxy(pos)):.2f} dB")
        assert Q.freedom(pos) == D[name]
    print("selection reproduced by p27q_select.py: True; D3 index in NEW:", Q.NEW.index("D3"), "(p25q: 1)")


def selftest(args):
    for name in args.patterns:
        Q.bind(name)
        print(f"== {name} (d = {D[name]})")
        N.selftest(argparse.Namespace(seed=args.seed, arms=["SYNC", "SYNC_LOO", "LOO_TRUTHINIT"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("count", "selftest", "data", "run", "readout"))
    parser.add_argument("--tracks", type=Path, help="folder for the generated tracks")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--p25q-json", type=Path, default=HERE.parents[3] / "r25" / "probes" / "p25q_pattern" / "p25q_pattern.json")
    parser.add_argument("--procs", type=int, default=16)
    parser.add_argument("--patterns", nargs="+", default=list(ORDER), choices=list(PATTERNS))
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--seed", type=int, default=8191)
    args = parser.parse_args()
    if args.mode == "data":
        args.patterns = [REG] + [n for n in ORDER if n in args.patterns]
    {"count": count, "selftest": selftest, "data": run_data, "run": run, "readout": readout}[args.mode](args)


if __name__ == "__main__":
    main()
