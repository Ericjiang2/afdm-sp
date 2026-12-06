#!/usr/bin/env python3
"""p25q_pattern: when the soundings carry a random common phase each, how much does the sounding pattern's
count of extra phase freedoms cost? (runner f, written 2026-12-06 in round 26; request, decision table and
predictions: ideas/r25/requests/p25q_pattern.md, written 01:48 before any of this was run.)

Three periodic patterns with the same number of soundings (4 per 10 ms, 82 per epoch, two inside the payload
window): C10s (d = 1, the cached tracks of p25n), D0 (d = 0) and D3 (d = 3). d is counted from the pattern
alone by freedom(). Per pattern three arms: GENIE (phases known), SYNC_LOO (global synchronization plus
prediction-directed refinement) and LOO_TRUTHINIT (diagnostic). All alignment code is p25n_phase's, used by
import with its module constants rebound per pattern (bind()).

Copied from p25n_phase with two changes: gauge_fix(). Reasons it cannot be called as is. (1) When every lag
of a pattern is a multiple of the shortest gap g (D0: g = 5 ticks, D3: g = 1 tick) p25n's list of "longer
lags" is empty and its argmax over an all-zero score would pick the alias -2/gap. In that case all soundings
sit on the g lattice, a shift by k/gap changes no sounding, so k = 0. (2) p25n centres the occupied Doppler
range using one Doppler per element, read from the shortest gap. With D0's 1.25 ms gap that reading fails
(see spectral_shift()); the range is then read from the predictor's own spectrum fit instead. The switch
is a number computed from the pattern and the blind Doppler bound only: the spectrum fit is used when
2 * FD * gap > 0.5 cycle, i.e. when the rays of one element can spread over more than half a turn across
the gap (D0: 0.97; D3: 0.19, so D3 keeps p25n's centring). Both changes sit on the branch C10s never takes,
and readout checks that C10s reproduces p25n's number. For D0 p25n's centring is kept as a readout-only
arm, so the effect of change (2) is visible. What I had seen when fixing this rule: the self-test on one
synthetic user per pattern (residual phase and gauge offset; no scored track), for both centrings.

Not from the request, decided here because of the core-hour cap (35 min x 8 processes for 144 tracks):
the alignment keeps p25n's statistics window (40 occasions) and only the window of the final predictor is
chosen (per pattern and per arm, among 16 / 24 / 32 / 40, on the tuning tracks, together with the
regularization); the diagnostic arm LOO_TRUTHINIT runs on the held-out tracks of D0 and D3 only and uses
SYNC_LOO's choice. Patterns run one after another (D0, D3, C10s) and the JSON is rewritten after each, so a
timeout keeps what is finished.

Conventions kept from p25n (stated because a reviewer asked): the random phases are drawn per epoch, so a
physical sounding shared by two overlapping epochs gets two phases (its noise is shared); the three patterns
use the same phase draws by sounding index. The patterns differ in more than d (time of the second in-window
sounding 1.25 / 3.0 / 3.75 ms, number of shortest-gap pairs 39 / 20 / 20), so the verdict is about the
ranking of these three patterns; attributing it to d needs matched controls.

New tracks (D0, D3) use the seeds of the cached C10s tracks, so the three patterns see the same channels
(p14.evolve_user draws nothing that depends on the sampling instants); the sounding noise is a fresh stream.
Modes: count, selftest (under 3 s each), data, run, readout.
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
from scipy.fft import fft, ifft

HERE = Path(__file__).resolve()
sys.path.insert(0, os.environ.get("P25N_DIR", str(HERE.parents[1] / "p25n_phase")))
import p25n_phase as N  # noqa: E402

P24, P11, P14, P15 = N.P24, N.P11, N.P14, N.P15
P10 = P11.P10
PERIOD = 40                                      # ticks (10 ms)
POSITIONS = {"C10s": (2, 5, 22, 39), "D0": (2, 12, 22, 27), "D3": (2, 15, 37, 38)}
FREEDOM = {"C10s": 1, "D0": 0, "D3": 3}          # the request's counts; asserted by freedom()
NEW = ("D0", "D3")
WINDOWS = (16, 24, 32, 40)                       # statistics window of the final predictor (occasions)
ALIGN_POINT = (40, 1.0)                          # p25n's point, used inside the alignment for every pattern
ARMS = ("GENIE", "SYNC_LOO", "LOO_TRUTHINIT", "SYNC_LOO_P25NGAUGE")
# Held-out tracks: the diagnostic arm for the two new patterns (p25n already has it for C10s: +0.219 dB), and
# for D0 SYNC_LOO once more with p25n's range centring (readout only: how much of LOSS(D0) the gauge rule moves).
EXTRA = {"D0": ("LOO_TRUTHINIT", "SYNC_LOO_P25NGAUGE"), "D3": ("LOO_TRUTHINIT",), "C10s": ()}
SPECTRAL = True
NOISE_KEY = 9261206                              # spawn key of the sounding noise of the new patterns
TUNE_SEEDS, EVAL_SEEDS = list(range(45700, 45724)), list(range(46100, 46124))
P25N = {"loss_db": 0.542, "tolerance": 0.02, "window": 40, "alpha": 0.03}   # C10s must reproduce p25n


def ticks_of(name):
    t = np.arange(-800, 20)
    return t[np.isin(t % PERIOD, POSITIONS[name])]


def freedom(positions, period=PERIOD, periods=4):
    """Extra phase freedoms of a periodic pattern under same-lag templates. A phase delta on the sounding at
    position p of period m that every same-lag template absorbs has the form b*m + g(p): the difference over
    a pair must be the same for all pairs of the same lag. Unknowns (b, g); one equation per two pairs sharing
    a lag. The solutions always contain the constant and the frequency shift; d is what is left."""
    pos = list(positions)
    by_lag = {}
    for i, p in enumerate(pos):
        for j, q in enumerate(pos):
            for k in range(periods + 1):
                lag = period * k + q - p
                if lag > 0:
                    row = np.zeros(1 + len(pos))
                    row[0] += k
                    row[1 + j] += 1
                    row[1 + i] -= 1
                    by_lag.setdefault(lag, []).append(row)
    eqs = [r - rows[0] for rows in by_lag.values() for r in rows[1:]]
    rank = int(np.linalg.matrix_rank(np.asarray(eqs))) if eqs else 0
    return 1 + len(pos) - rank - 2


def spectral_shift(xa, span):
    """Frequency shift (Hz) that centres the occupied Doppler arc of aligned soundings xa (pre-window, (N, E)).
    The arc is read from the predictor's own lag-product spectrum fit (all lags of the statistics window) over
    the whole unambiguous span of the pattern's lattice, treated as a circle: the shortest arc holding 96% of
    the power. p25n reads the arc from per-element Dopplers of the shortest gap instead; with D0's 1.25 ms gap
    an element whose rays spread over more than 400 Hz has no meaningful single Doppler (seen in the
    self-test: elements pile up at the +-400 Hz edge), so that reading fails there."""
    psd = P11.beam_psd(N.CHEB, 0, xa[:, None, :], N.POINT[0], span / 2)      # (E, NG) on linspace(-span/2, span/2, NG)
    nu = np.linspace(-span / 2, span / 2, P11.B8.NG)
    p = psd.sum(0)
    p = np.r_[p[0] + p[-1], p[1:-1]]                                        # the two ends are one point of the circle
    c = np.cumsum(np.r_[p, p])
    start = np.r_[0.0, c[:len(p) - 1]]
    width = np.searchsorted(c, start + 0.96 * p.sum()) - np.arange(len(p))  # bins from i to the end of the arc
    i = int(width.argmin())
    return nu[i] + 0.5 * width[i] * (nu[1] - nu[0])


_patterns = P10.patterns   # already extended by p24 (C10s)


def patterns():
    table = _patterns()
    for name in NEW:
        t = ticks_of(name) * P14.TICK_S
        table[name] = (t[t <= 1e-12], t[t > 1e-12])
    return table


P10.patterns = patterns


def gauge_fix(x, ticks, times, theta, weight):
    """p25n_phase.gauge_fix with two changes (see the module docstring): when every lag is a multiple of the
    shortest gap there is no alias search, and the occupied range is centred with spectral_shift()."""
    g = int(np.diff(ticks).min())
    dt = g * N.TICK_S
    lag = ticks[:, None] - ticks[None, :]
    longer = [int(L) for L in np.unique(lag) if g < L <= 8 * g and L % g]

    def templates(xa, lags):
        return {L: (xa[np.nonzero(lag == L)[0]] * xa[np.nonzero(lag == L)[1]].conj()).mean(0) for L in lags}

    theta = theta + np.angle(templates(x * np.exp(-1j * theta)[:, None], [g])[g].sum()) / dt * times
    t = templates(x * np.exp(-1j * theta)[:, None], [g] + longer)
    fe = np.angle(t[g]) / (2 * np.pi * dt)
    if longer:
        ks = np.arange(-2, 3)
        score = [sum((t[L] * np.exp(-2j * np.pi * (fe + k / dt) * L * N.TICK_S)).sum().real for L in longer) for k in ks]
        theta = theta + 2 * np.pi * (ks[int(np.argmax(score))] / dt) * times
    else:
        assert not (lag[lag > 0] % g).any(), "no longer lag within 8 gaps, yet the soundings are not on the gap lattice: status question"
        if SPECTRAL and 2 * N.FD * dt > 0.5:    # only on this branch: the C10s path stays p25n's, line for line
            return theta + 2 * np.pi * spectral_shift(x * np.exp(-1j * theta)[:, None], 1 / dt) * times
    return N.recentre(theta, fe, weight, times)


N.gauge_fix = gauge_fix


def bind(name):
    """Point p25n_phase's module constants at one pattern (its functions read them at call time)."""
    ticks = ticks_of(name)
    N.CHEB, N.TICKS, N.TIMES = name, ticks, P11.setup_pattern(name)[1]
    N.PER_EPOCH, N.PRE = len(ticks), ticks < 0
    N.NPRE, N.POINT = int(N.PRE.sum()), ALIGN_POINT
    assert freedom(POSITIONS[name]) == FREEDOM[name], f"{name}: freedom count differs from the request"
    assert len(ticks) == 82 and len(ticks) - N.NPRE == 2, "pattern size"
    assert len(np.unique(ticks // N.SLOT_TICKS)) == len(ticks), "two soundings share a slot"
    assert np.allclose(N.TIMES, ticks * N.TICK_S) and N.PRE[:N.NPRE].all() and not N.PRE[N.NPRE:].any(), "pattern order"


assert (ticks_of("C10s") == P15.pattern_ticks("C10s")).all(), "C10s positions"


def field(job):
    """p24.field24 followed by p25a.full_band, for one new pattern: every look on the pattern's soundings
    (K, 3 * 82, NF, M), angle domain, and the angle-domain payload truth. Same seed -> same channel as the
    cached C10s track. A sounding shared by two epochs gets one noise draw, as in field24."""
    name, seed = job
    speed, _, payload, _ = P14.schedule(N.CELL)
    fd = speed * P11.P.FC / P11.P.C0
    anchors = np.rint(np.asarray(P14.EPOCH_POSITIONS_M) / speed / P14.TICK_S).astype(int)
    grid = anchors[:, None] + ticks_of(name)
    ticks = np.unique(grid)
    rows = np.searchsorted(ticks, grid).ravel()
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
        stream = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(NOISE_KEY, NEW.index(name), k)))
        noise = sdev * (stream.standard_normal(clean.shape) + 1j * stream.standard_normal(clean.shape))
        obs.append((clean + noise)[rows])
        truth.append(P14.frequency_channel(w[n:], p[n:], u[n:], delay, P11.BANK[P14.NF][:1])[:, 0])
    truth = np.stack(truth, axis=1).reshape(len(P14.EPOCH_POSITIONS_M), len(P11.PAY), P11.K, P11.M)
    return np.stack(obs).astype(np.complex64), fft(truth, axis=-1, norm="ortho").astype(np.complex64)


def splits(args):
    plan = {"tune": TUNE_SEEDS, "learn": EVAL_SEEDS}
    for name, seeds in plan.items():
        assert json.loads((args.cache / f"{name}_00_seeds.json").read_text()) == seeds, "cached C10s tracks are not the expected seeds"
    return {name: v[:1] for name, v in plan.items()} if args.smoke else plan


def stem(args, name, split):
    return (args.cache / f"{split}_00") if name == "C10s" else (args.new / f"{name}_{split}_00")


def run_data(args):
    args.new.mkdir(parents=True, exist_ok=True)
    plan = splits(args)
    for name in NEW:
        for split, seeds in plan.items():
            base = stem(args, name, split)
            marker = Path(f"{base}_seeds.json")
            if marker.exists():
                assert json.loads(marker.read_text()) == seeds, "the new cache holds other tracks"
                continue
            start = time.monotonic()
            with Pool(args.procs) as pool:
                obs, truth = zip(*pool.map(field, [(name, s) for s in seeds], chunksize=1))
            np.save(f"{base}_obs.npy", np.stack(obs))
            np.save(f"{base}_truth.npy", np.stack(truth))
            marker.write_text(json.dumps(seeds))
            print(f"DATA {name} {split} tracks={len(seeds)} obs={np.stack(obs).shape} wall={time.monotonic() - start:.0f}s", flush=True)


def one(job):
    base, name, split, index, seed = job
    bind(name)
    arms = ARMS[:2] + (EXTRA[name] if split == "learn" else ())      # extra arms: held-out tracks only
    obs = np.load(f"{base}_obs.npy", mmap_mode="r")[index]
    truth = np.asarray(np.load(f"{base}_truth.npy", mmap_mode="r")[index])
    antenna = ifft(truth, axis=-1, norm="ortho")                      # (EPOCHS, NPAY, K, M)
    phases = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(N.PHASE_KEY,))).uniform(
        0, 2 * np.pi, (N.EPOCHS, N.K, N.PER_EPOCH))               # the draws p25n used for the same seed
    points = [(w, 1.0) for w in WINDOWS]
    rates = {a: [] for a in arms}
    resid = {a: [] for a in arms}
    start = time.process_time()
    for j in range(N.EPOCHS):
        looks = np.asarray(obs[:, j * N.PER_EPOCH:(j + 1) * N.PER_EPOCH]).astype(complex)   # (K, 82, NF, M)
        seen = looks * np.exp(1j * phases[j])[:, :, None, None]
        theta = [N.align_user(seen[k], phases[j, k], arms) for k in range(N.K)]
        if "SYNC_LOO_P25NGAUGE" in arms:
            global SPECTRAL
            SPECTRAL = False
            for k in range(N.K):
                theta[k]["SYNC_LOO_P25NGAUGE"] = N.align_user(seen[k], phases[j, k], ("SYNC_LOO",))["SYNC_LOO"]
            SPECTRAL = True
        hf = antenna[j].swapaxes(-1, -2)
        for a in arms:
            aligned = np.stack([seen[k] * np.exp(-1j * theta[k][a])[:, None, None] for k in range(N.K)])
            pred = P11.predict_est(name, aligned, N.FD, "EST", dict.fromkeys(points), None)
            rates[a].append([P11.rates_for_grid(pred[p][0].swapaxes(-1, -2), hf, P15.ALPHAS).tolist() for p in points])
            resid[a].append([N.residual(theta[k][a], phases[j, k], N.TIMES) for k in range(N.K)])
    return rates, resid, time.process_time() - start


def run(args):
    plan = splits(args)
    alphas = list(P15.ALPHAS)
    out = {"_argv": sys.argv,
           "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}, "cell": N.CELL,
                       "positions": POSITIONS, "freedom": {n: freedom(POSITIONS[n]) for n in POSITIONS}, "windows": WINDOWS,
                       "align_point": ALIGN_POINT, "alphas": alphas, "tune_seeds": plan["tune"], "eval_seeds": plan["learn"],
                       "phase_key": N.PHASE_KEY, "noise_key": NOISE_KEY, "fd_blind_hz": N.FD, "smoke": bool(args.smoke),
                       "sha256": {Path(p).name: N.sha256(p) for p in (__file__, N.__file__, P24.__file__, P11.__file__)}},
           "patterns": {}, "wall_seconds": {}, "core_seconds_per_track": {}}
    for name in args.patterns:
        bind(name)
        jobs = [(str(stem(args, name, split)), name, split, i, s) for split, v in plan.items() for i, s in enumerate(v)]
        clock = time.time()
        with Pool(args.procs) as pool:
            rows = pool.map(one, jobs, chunksize=1)
        block = {"selected": {}, "splits": {}}
        part = {split: [r for j, r in zip(jobs, rows) if j[2] == split] for split in plan}
        rate = {split: {a: np.asarray([r[0][a] for r in v]) for a in v[0][0]} for split, v in part.items()}   # (tracks, epochs, windows, alphas)
        for a in ARMS:
            source = a if a in rate["tune"] else "SYNC_LOO"         # the extra arms take SYNC_LOO's choice
            w, i = np.unravel_index(rate["tune"][source].mean((0, 1)).argmax(), (len(WINDOWS), len(alphas)))
            block["selected"][a] = {"window": WINDOWS[w], "alpha": alphas[i], "index": [int(w), int(i)]}
        for split, v in part.items():
            block["splits"][split] = {}
            for a in rate[split]:
                res = np.asarray([r[1][a] for r in v])              # (tracks, epochs, K, 3)
                w, i = block["selected"][a]["index"]
                block["splits"][split][a] = {
                    "rate": float(rate[split][a][:, :, w, i].mean()), "rate_by_track_epoch": rate[split][a][:, :, w, i].tolist(),
                    "rate_p25n_point": rate[split][a][:, :, WINDOWS.index(P25N["window"]), alphas.index(P25N["alpha"])].tolist(),
                    "residual_rms_rad": float(res[..., 0].mean()), "share_off_by_1rad": float(res[..., 1].mean())}
        out["patterns"][name] = block
        out["wall_seconds"][name] = time.time() - clock
        out["core_seconds_per_track"][name] = float(np.mean([r[2] for r in rows]))
        N.write_json(args.out, out)
        print("RUN", name, {a: round(v["rate"], 4) for a, v in block["splits"]["learn"].items()}, f"{out['wall_seconds'][name]:.0f}s", flush=True)


def readout(args):
    d = json.loads(args.out.read_text())
    pats = d["patterns"]
    n = len(d["_config"]["eval_seeds"])
    boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, n, (P11.BOOTSTRAPS, n))
    eff = lambda name, arm, key="rate_by_track_epoch": P11.effects(np.asarray(pats[name]["splits"]["learn"][arm][key]).mean(1))
    fmt = lambda s: f"{s['mean']:+.3f} [{s['ci95'][0]:+.3f}, {s['ci95'][1]:+.3f}]"
    loss = {name: eff(name, "GENIE") - eff(name, "SYNC_LOO") for name in pats}       # dB per held-out track
    print(f"{'pattern':8s} {'d':>2s} {'arm':14s} {'rate':>7s} {'window':>6s} {'alpha':>6s} {'resid_rms':>9s} {'>1rad':>6s}")
    for name, b in pats.items():
        for a in b["splits"]["learn"]:
            v, s = b["splits"]["learn"][a], b["selected"][a]
            print(f"{name:8s} {d['_config']['freedom'][name]:2d} {a:14s} {v['rate']:7.4f} {s['window']:6d} {s['alpha']:6.3g} "
                  f"{v['residual_rms_rad']:9.3f} {v['share_off_by_1rad']:6.3f}")
    for name in pats:
        print(f"LOSS({name}) = GENIE - SYNC_LOO = {fmt(P11.summarize(loss[name], boot))} dB")
        for a in EXTRA[name]:
            print(f"   readout: GENIE({name}) - {a} = {fmt(P11.summarize(eff(name, 'GENIE') - eff(name, a), boot))} dB")
    checks = {}
    if "C10s" in pats:
        tune = np.asarray(pats["C10s"]["splits"]["tune"]["GENIE"]["rate_p25n_point"]).mean()
        old = (eff("C10s", "GENIE", "rate_p25n_point") - eff("C10s", "SYNC_LOO", "rate_p25n_point")).mean()
        checks["genie_reproduces_p25c"] = bool(abs(tune - N.P25C["rate"]) <= N.P25C["tolerance"])
        checks["c10s_reproduces_p25n_loss"] = bool(abs(old - P25N["loss_db"]) <= P25N["tolerance"])
        print(f"C10s at p25n's point (window 40, alpha 0.03): GENIE tuning rate {tune:.6f} (p25c {N.P25C['rate']}); held-out LOSS {old:+.3f} dB (p25n {P25N['loss_db']:+.3f})")
    print("CHECKS", json.dumps(checks))
    if d["_config"]["smoke"]:
        print("SMOKE RUN: no verdict")
        return
    if set(pats) != set(POSITIONS) or not all(checks.values()):
        print("VERDICT VOID (a pattern is missing or a check failed): status question")
        return
    gap = P11.summarize(loss["D3"] - loss["D0"], boot)
    order = loss["D0"].mean() <= loss["C10s"].mean() <= loss["D3"].mean()
    verdict = ("TEETH" if gap["mean"] >= 1.0 and gap["ci95"][0] >= 0.5 and order else
               "NO_TEETH" if gap["mean"] < 0.5 else "IN_BETWEEN")
    print(f"LOSS(D3) - LOSS(D0) = {fmt(gap)} dB; LOSS(D0) <= LOSS(C10s) <= LOSS(D3): {bool(order)}  -> {verdict}")
    raw = eff("D0", "GENIE") - eff("D0", "SYNC_LOO_P25NGAUGE")
    print(f"readout (not the verdict): with p25n's range centring, LOSS(D0) = {fmt(P11.summarize(raw, boot))} dB and "
          f"LOSS(D3) - LOSS(D0) = {fmt(P11.summarize(loss['D3'] - raw, boot))} dB")
    for arm in ("GENIE", "SYNC_LOO"):
        for a, b in (("C10s", "D0"), ("D3", "D0"), ("D3", "C10s")):
            print(f"readout: {arm}({a}) - {arm}({b}) = {fmt(P11.summarize(eff(a, arm) - eff(b, arm), boot))} dB")
    g, s = (eff("C10s", "GENIE") - eff("D0", "GENIE")).mean(), (eff("C10s", "SYNC_LOO") - eff("D0", "SYNC_LOO")).mean()
    print(f"ranking flip C10s vs D0 (coherent {g:+.3f} dB, incoherent {s:+.3f} dB): {bool(g * s < 0 and min(abs(g), abs(s)) >= 0.5)}")
    print("core seconds per track", {k: round(v, 1) for k, v in d["core_seconds_per_track"].items()})


def count(args):
    for name, pos in POSITIONS.items():
        print(f"{name:5s} positions {pos} d = {freedom(pos)} (request: {FREEDOM[name]}); slots distinct: "
              f"{len(np.unique(ticks_of(name) // N.SLOT_TICKS)) == len(ticks_of(name))}; gaps {np.unique(np.diff(ticks_of(name))).tolist()}")
    print("equispaced (0, 10, 20, 30): d =", freedom((0, 10, 20, 30)))


def selftest(args):
    for name in args.patterns:
        bind(name)
        print(f"== {name} (d = {FREEDOM[name]})")
        N.selftest(argparse.Namespace(seed=args.seed, arms=["SYNC", "SYNC_LOO", "LOO_TRUTHINIT"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("count", "selftest", "data", "run", "readout"))
    parser.add_argument("--cache", type=Path, help="cache_v90small (the cached C10s tracks)")
    parser.add_argument("--new", type=Path, help="folder for the D0 / D3 tracks")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--procs", type=int, default=8)
    parser.add_argument("--patterns", nargs="+", default=["D0", "D3", "C10s"], choices=list(POSITIONS))
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--seed", type=int, default=8191)
    args = parser.parse_args()
    {"count": count, "selftest": selftest, "data": run_data, "run": run, "readout": readout}[args.mode](args)


if __name__ == "__main__":
    main()
