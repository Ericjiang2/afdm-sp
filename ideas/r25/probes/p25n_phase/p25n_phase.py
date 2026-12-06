#!/usr/bin/env python3
"""p25n_phase: first probe for the draft "SRS soundings with a random common phase each x channel prediction"
(runner f, round 25 night). By the round-25 rule only two things are compared: the truth-gifted bound (the true
per-sounding phases removed) and a fully equipped textbook rival that has to align the soundings itself
(per-element Doppler-compensated chain, then prediction-directed leave-one-out refinement with the
predictor's own estimated spectra). Everything after the alignment is the classical arm C10s:ESTn@120 of
rounds 24/25 unchanged (P11.predict_est, Doppler support for 120 km/h, point (40, 1.0), Sang's alpha grid).
After the cross-family check (Sol, 2026-12-06): the global synchronization over all sounding pairs (same-lag
templates plus angular synchronization, the redundant-calibration form) counts as a fair rival and is in the
rival pool; every alignment is causal (pre-window soundings only, the two in-window soundings are attached by
prediction from earlier ones); arms and regularization are selected on the tuning tracks and scored on the first
24 training-block tracks, which no arm of this probe has used.
Readout-only arms: RAW, AGG (correlation-phase tracking), CHAIN, SYNC, LOO_TRUTHINIT (refinement from the truth).

Data: the cached p25b tuning tracks (cache_v90small/tune_00_*); no track is generated here.
Request, decision rule and predictions: ideas/r25/requests/p25n_phase.md.
Reused by import: p24_cheb_est (-> p10, p11, p14, p15). New here: the phase injection, the three alignments,
the residual-phase diagnostic and a self-test on a small synthetic user.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
import hashlib
import json
from multiprocessing import Pool
from pathlib import Path
import sys
import time

import numpy as np
from scipy.fft import ifft

HERE = Path(__file__).resolve()
sys.path.insert(0, os.environ.get("P24_DIR", str(HERE.parents[3] / "r24" / "probes")))
import p24_cheb_est as P24  # noqa: E402  (registers pattern C10s in p10/p11)

P11, P14, P15 = P24.P11, P24.P14, P24.P15
CHEB, CELL = P24.CHEB, "v90_track"
NF, M, K, S2 = P14.NF, P11.M, P11.K, P11.S2
TICK_S = P14.TICK_S
TICKS = P15.pattern_ticks(CHEB)                 # 82 sounding ticks per epoch, relative to the epoch anchor
TIMES = P11.setup_pattern(CHEB)[1]              # the same instants in seconds, as predict_est sees them
PER_EPOCH, EPOCHS, NPAY = len(TICKS), len(P14.EPOCH_POSITIONS_M), len(P11.PAY)
PRE = TICKS < 0
FD = 120 / 3.6 * P11.P.FC / P11.P.C0            # speed-blind Doppler support, as p25a.FD_BLIND
POINT = (40, 1.0)                               # p25a / p25c selected point of C10s:ESTn@120
PHASE_KEY = 9251206                             # spawn key of the phase generator (per track seed)
E_ALIGN, GATE, SWEEPS, LOO_HALF_S = 150, 2.0, 4, 0.040
SYNC_STAGES, SYNC_ITERS = (23, 46, 86, 160), 4   # largest lag (ticks) per stage; alternations per stage
RIVALS = ("LOO", "LOO8", "LOOE", "SYNC_LOO")   # the verdict uses the one with the highest rate on the tuning tracks
NPRE = int(PRE.sum())                          # soundings before the payload window; they come first in time
ARMS = ("GENIE", "RAW", "AGG", "CHAIN", *RIVALS, "LOO_TRUTHINIT", "SYNC")   # SYNC_LOO is in RIVALS (executor: was listed twice)
P25C = {"rate": 3.162735, "alpha": 0.03, "tolerance": 0.002}   # p25c check 4: GENIE must reproduce it
SLOT_TICKS = 2                                  # 0.5 ms slots at 0.25 ms per tick


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    os.replace(tmp, path)


def elements(user):
    """(N, NF, M) angle-frequency soundings of one user -> its strongest (tap, beam) elements, (N, E).
    The selection uses |.|^2 of the pre-window soundings only, which the unknown phases do not change."""
    d = ifft(user, axis=-2, norm="ortho").reshape(len(user), -1)
    power = (abs(d[PRE]) ** 2).mean(0)
    order = np.argsort(-power)[:E_ALIGN]
    keep = order[power[order] > GATE * S2]
    return d[:, keep if len(keep) >= 20 else order[:20]]


def aggregate(x):
    """Correlation-phase tracking: the phase step is the phase of the inner product of consecutive soundings."""
    return np.r_[0.0, np.cumsum(np.angle((x[1:] * x[:-1].conj()).sum(1)))]


def short_doppler(xa, ticks):
    """Per-element Doppler (Hz) from the shortest-gap pairs of already aligned soundings."""
    gaps = np.diff(ticks)
    idx = np.flatnonzero(gaps == gaps.min())
    return np.angle((xa[idx + 1] * xa[idx].conj()).sum(0)) / (2 * np.pi * gaps.min() * TICK_S)


def chain(x, ticks):
    """Sequential alignment, shortest gaps first. Each (tap, beam) element carries its own Doppler estimate fe
    (relative to the gauge fixed by the first stage); a step phase is the phase of the power-weighted sum of
    the element products after removing each element's own rotation. Returns (theta (N,), fe (E,))."""
    gaps = np.diff(ticks)
    c = x[1:] * x[:-1].conj()
    psi, fe, done = np.zeros(len(gaps)), np.zeros(x.shape[1]), np.zeros(len(gaps), bool)
    for g in np.unique(gaps):
        idx, dt = np.flatnonzero(gaps == g), g * TICK_S
        rot = np.exp(-2j * np.pi * fe * dt)
        psi[idx] = np.angle((c[idx] * rot).sum(1))
        fe = fe + np.angle((c[idx] * np.exp(-1j * psi[idx])[:, None]).sum(0) * rot) / (2 * np.pi * dt)
        done[idx] = True
        if g == gaps.min():   # two aligned short steps in a row: a baseline twice as long for fe
            both = np.flatnonzero(done[:-1] & done[1:])
            if len(both):
                c2 = x[both + 2] * x[both].conj() * np.exp(-1j * (psi[both] + psi[both + 1]))[:, None]
                fe = fe + np.angle(c2.sum(0) * np.exp(-2j * np.pi * fe * 2 * dt)) / (2 * np.pi * 2 * dt)
    return np.r_[0.0, np.cumsum(psi)], fe


def recentre(theta, fe, weight, times):
    """Common frequency shift that centres the occupied Doppler range (2%-98% of element power) on zero, so the
    aligned data stay inside the predictor's support. A frequency shift is part of the gauge."""
    order = np.argsort(fe)
    cdf = np.cumsum(weight[order]) / weight.sum()
    lo = fe[order][np.searchsorted(cdf, 0.02)]
    hi = fe[order][min(np.searchsorted(cdf, 0.98), len(fe) - 1)]
    return theta + 2 * np.pi * 0.5 * (lo + hi) * times


def refine(x, times, theta, sweeps):
    """Prediction-directed alignment: with the current phases, fit each element's Doppler spectrum (the
    predictor's own lag-product NNLS fit), interpolate every sounding from the other soundings within 40 ms
    (Wiener), and rotate the sounding onto its interpolation. All soundings are updated together each sweep."""
    nu = np.linspace(-FD, FD, P11.B8.NG)
    pre = np.arange(NPRE)
    others = [pre[(abs(times[pre] - times[i]) <= LOO_HALF_S + 1e-12) & (pre != i)] for i in pre]
    theta = theta.copy()
    for _ in range(sweeps):
        xa = x * np.exp(-1j * theta)[:, None]
        psd = P11.beam_psd(CHEB, 0, xa[:, None, :], POINT[0], FD)   # lag products of pre-window soundings only
        step = np.zeros(len(times))
        for i, nb in zip(pre, others):
            pred, _ = P11.wiener(nu, psd, times[nb], times[i:i + 1], xa[nb])
            step[i] = np.angle((xa[i] * pred[0].conj()).sum())
        theta = theta + step
    return theta


def attach(x, times, theta):
    """Causal alignment of the soundings inside the payload window: each is rotated onto its Wiener prediction
    from the already aligned earlier soundings of the last 40 ms (spectra from the pre-window soundings)."""
    nu = np.linspace(-FD, FD, P11.B8.NG)
    theta = theta.copy()
    psd = P11.beam_psd(CHEB, 0, (x * np.exp(-1j * theta)[:, None])[:, None, :], POINT[0], FD)
    for i in range(NPRE, len(times)):
        nb = np.flatnonzero((times < times[i]) & (times >= times[i] - LOO_HALF_S - 1e-12))
        xa = x[nb] * np.exp(-1j * theta[nb])[:, None]
        pred, _ = P11.wiener(nu, psd, times[nb], times[i:i + 1], xa)
        theta[i] = np.angle((x[i] * pred[0].conj()).sum())
    return theta


def residual(theta_hat, theta_true, times):
    """Phase error left after removing the gauge (a constant and a frequency shift), over the pre-window
    soundings of the last 40 ms: (rms in rad, share of soundings off by more than 1 rad)."""
    d = np.exp(1j * (theta_hat - theta_true))
    shifts = np.arange(-2000.0, 2000.0, 1.0)   # any frequency shift on the 0.25 ms tick lattice
    score = abs((d[None] * np.exp(-2j * np.pi * shifts[:, None] * times[None])).sum(1))
    r = d * np.exp(-2j * np.pi * shifts[score.argmax()] * times)
    r = np.angle(r * np.conj(r.sum()) / abs(r.sum()))
    last = (times < 0) & (times >= -0.040)
    return float(np.sqrt((r[last] ** 2).mean())), float((abs(r[last]) > 1.0).mean()), float(shifts[score.argmax()])


def unit(x):
    """Each element scaled to unit mean power (equal weight per element)."""
    return x / np.sqrt((abs(x) ** 2).mean(0))


def sync(x, ticks):
    """Global synchronization from a cold start. Alternate (a) one correlation template per lag class and
    element, averaged over the pairs of that class under the current phases, and (b) the top eigenvector of
    the Hermitian matrix of template-matched pair products (angular synchronization over all pairs up to the
    stage's largest lag). No sounding is processed before another; the result is defined up to a constant and
    a frequency shift, which gauge_fix resolves."""
    x, n = unit(x), len(ticks)
    lag = ticks[:, None] - ticks[None, :]
    theta = np.zeros(n)
    for top in SYNC_STAGES:
        ii, jj = np.nonzero((lag > 0) & (lag <= top))
        prod, cls = x[ii] * x[jj].conj(), lag[ii, jj]
        for _ in range(SYNC_ITERS):
            d = np.exp(-1j * (theta[ii] - theta[jj]))
            H = np.zeros((n, n), complex)
            for L in np.unique(cls):
                sel = cls == L
                template = (prod[sel] * d[sel][:, None]).mean(0)
                H[ii[sel], jj[sel]] = (prod[sel] * template.conj()).sum(1)
            theta = np.angle(np.linalg.eigh(H + H.conj().T)[1][:, -1])
    return theta


def gauge_fix(x, ticks, times, theta, weight):
    """Fix the frequency-shift gauge of an alignment using only the aligned data: (1) zero mean rotation over
    the shortest gap; (2) among the shifts the shortest gap cannot see (multiples of 1/gap), the one for which
    the longer-lag templates agree with each element's short-gap Doppler; (3) centre the occupied range."""
    g = int(np.diff(ticks).min())
    dt = g * TICK_S
    lag = ticks[:, None] - ticks[None, :]
    longer = [int(L) for L in np.unique(lag) if g < L <= 8 * g and L % g]

    def templates(xa, lags):
        return {L: (xa[np.nonzero(lag == L)[0]] * xa[np.nonzero(lag == L)[1]].conj()).mean(0) for L in lags}

    theta = theta + np.angle(templates(x * np.exp(-1j * theta)[:, None], [g])[g].sum()) / dt * times
    t = templates(x * np.exp(-1j * theta)[:, None], [g] + longer)
    fe = np.angle(t[g]) / (2 * np.pi * dt)
    ks = np.arange(-2, 3)
    score = [sum((t[L] * np.exp(-2j * np.pi * (fe + k / dt) * L * TICK_S)).sum().real for L in longer) for k in ks]
    theta = theta + 2 * np.pi * (ks[int(np.argmax(score))] / dt) * times
    return recentre(theta, fe, weight, times)


def align_user(user, theta_true, arms):
    """All alignments of one user's epoch. user (N, NF, M) with the unknown phases already applied. Every arm
    except GENIE aligns the pre-window soundings among themselves and then attaches the in-window ones causally."""
    x = elements(user)
    weight = (abs(x[PRE]) ** 2).mean(0)
    xp, tp, kp = x[:NPRE], TIMES[:NPRE], TICKS[:NPRE]
    pad = lambda th: attach(x, TIMES, np.r_[th, np.zeros(len(TIMES) - NPRE)])
    out = {}
    if "GENIE" in arms:
        out["GENIE"] = theta_true
    if "RAW" in arms:
        out["RAW"] = np.zeros(len(TIMES))
    if "AGG" in arms:
        theta = aggregate(xp)
        out["AGG"] = pad(recentre(theta, short_doppler(xp * np.exp(-1j * theta)[:, None], kp), weight, tp))
    if {"CHAIN", "LOO", "LOO8"} & set(arms):
        theta, fe = chain(xp, kp)
        start = np.r_[recentre(theta, fe, weight, tp), np.zeros(len(TIMES) - NPRE)]
        if "CHAIN" in arms:
            out["CHAIN"] = attach(x, TIMES, start)
        if "LOO" in arms or "LOO8" in arms:
            half = refine(x, TIMES, start, SWEEPS)
            out["LOO"] = attach(x, TIMES, half)
            if "LOO8" in arms:
                out["LOO8"] = attach(x, TIMES, refine(x, TIMES, half, SWEEPS))
    if "LOOE" in arms:   # the same rival with every element weighted equally in the chain
        theta, fe = chain(unit(xp), kp)
        out["LOOE"] = attach(x, TIMES, refine(x, TIMES, np.r_[recentre(theta, fe, weight, tp), np.zeros(len(TIMES) - NPRE)], SWEEPS))
    if "SYNC" in arms or "SYNC_LOO" in arms:
        start = np.r_[gauge_fix(xp, kp, tp, sync(xp, kp), weight), np.zeros(len(TIMES) - NPRE)]
        out["SYNC"] = attach(x, TIMES, start)
        if "SYNC_LOO" in arms:
            out["SYNC_LOO"] = attach(x, TIMES, refine(x, TIMES, start, SWEEPS))
    if "LOO_TRUTHINIT" in arms:
        out["LOO_TRUTHINIT"] = attach(x, TIMES, refine(x, TIMES, theta_true, SWEEPS))
    return out


def one(job):
    cache, split, index, seed, arms = job
    obs = np.load(cache / f"{split}_00_obs.npy", mmap_mode="r")[index]
    truth = np.asarray(np.load(cache / f"{split}_00_truth.npy", mmap_mode="r")[index])
    antenna = ifft(truth, axis=-1, norm="ortho")                      # (EPOCHS, NPAY, K, M)
    phases = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(PHASE_KEY,))).uniform(
        0, 2 * np.pi, (EPOCHS, K, PER_EPOCH))
    rates = {a: [] for a in arms}
    resid = {a: [] for a in arms}
    start = time.process_time()
    for j in range(EPOCHS):
        looks = np.asarray(obs[:, j * PER_EPOCH:(j + 1) * PER_EPOCH]).astype(complex)   # (K, N, NF, M)
        seen = looks * np.exp(1j * phases[j])[:, :, None, None]
        theta = [align_user(seen[k], phases[j, k], arms) for k in range(K)]
        hf = antenna[j].swapaxes(-1, -2)
        for a in arms:
            aligned = np.stack([seen[k] * np.exp(-1j * theta[k][a])[:, None, None] for k in range(K)])
            h = P11.predict_est(CHEB, aligned, FD, "EST", {POINT: None}, None)[POINT][0]
            rates[a].append(P11.rates_for_grid(h.swapaxes(-1, -2), hf, P15.ALPHAS).tolist())
            resid[a].append([residual(theta[k][a], phases[j, k], TIMES) for k in range(K)])
        if j == 0 and "GENIE" in arms:
            # Gauge: a constant phase per user must leave the rates unchanged (exact); a common 20 Hz shift of
            # the history moves the spectrum on the predictor's Doppler grid, so it is reported, not required.
            ref = np.asarray(rates["GENIE"][0])
            gauge = []
            for shift in (np.exp(0.7j * np.arange(K))[:, None] * np.ones(PER_EPOCH),
                          np.exp(2j * np.pi * 20.0 * TIMES)[None] * np.ones((K, 1))):
                h2 = P11.predict_est(CHEB, looks * shift[:, :, None, None], FD, "EST", {POINT: None}, None)[POINT][0]
                gauge.append(float(abs(np.asarray(P11.rates_for_grid(h2.swapaxes(-1, -2), hf, P15.ALPHAS)) - ref).max()))
    return rates, resid, gauge if "GENIE" in arms else None, time.process_time() - start


def run(args):
    splits = {name: json.loads((args.cache / f"{name}_00_seeds.json").read_text()) for name in ("tune", "learn")}
    if args.smoke:
        splits = {name: v[:1] for name, v in splits.items()}
    assert len(np.unique(TICKS // SLOT_TICKS)) == PER_EPOCH, "two soundings share a slot"
    assert np.allclose(TIMES, TICKS * TICK_S) and PRE[:NPRE].all() and not PRE[NPRE:].any(), "pattern order"
    arms = list(args.arms)
    clock = time.time()
    jobs = [(args.cache, name, i, s, arms) for name, v in splits.items() for i, s in enumerate(v)]
    with Pool(args.procs) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    alphas = list(P15.ALPHAS)
    part = {name: [r for j, r in zip(jobs, rows) if j[1] == name] for name in splits}
    rate = {name: {a: np.asarray([r[0][a] for r in v]) for a in arms} for name, v in part.items()}   # (tracks, epochs, alphas)
    best = {a: int(rate["tune"][a].mean((0, 1)).argmax()) for a in arms}        # regularization chosen on tuning tracks
    out = {"_argv": sys.argv,
           "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                       "cell": CELL, "tune_seeds": splits["tune"], "eval_seeds": splits["learn"], "point": POINT,
                       "fd_blind_hz": FD, "alphas": alphas, "phase_key": PHASE_KEY, "e_align": E_ALIGN, "gate_S2": GATE,
                       "sweeps": SWEEPS, "loo_half_window_s": LOO_HALF_S, "sync_stages": SYNC_STAGES,
                       "sync_iters": SYNC_ITERS, "rivals": RIVALS, "ticks": TICKS.tolist(), "smoke": bool(args.smoke),
                       "sha256": {Path(p).name: sha256(p) for p in (__file__, P24.__file__, P11.__file__)}},
           "selected_alpha": {a: alphas[best[a]] for a in arms}, "splits": {},
           "core_seconds_per_track": float(np.mean([r[3] for r in rows])), "wall_seconds": time.time() - clock}
    for name, v in part.items():
        n = len(v)
        boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, n, (P11.BOOTSTRAPS, n))
        by_track = {a: rate[name][a][:, :, best[a]] for a in arms}
        res = {a: np.asarray([r[1][a] for r in v]) for a in arms}                # (tracks, epochs, K, 3)
        block = {"arms": {a: {"rate": float(by_track[a].mean()), "rate_by_track_epoch": by_track[a].tolist(),
                              "residual_rms_rad": float(res[a][..., 0].mean()),
                              "residual_rms_rad_p90": float(np.quantile(res[a][..., 0], 0.9)),
                              "share_off_by_1rad": float(res[a][..., 1].mean()),
                              "gauge_shift_hz_abs_p90": float(np.quantile(abs(res[a][..., 2]), 0.9))} for a in arms}}
        if "GENIE" in arms:
            block["constant_phase_max_rate_diff"] = max(r[2][0] for r in v)
            block["frequency_shift_20hz_max_rate_diff"] = max(r[2][1] for r in v)
            if name == "learn":   # request revision 3: all paired readouts on the held-out tracks only (executor, after Sol)
                block["paired_GENIE_minus"] = {a: P24.paired(by_track["GENIE"], by_track[a], boot) for a in arms if a != "GENIE"}
        out["splits"][name] = block
    if "GENIE" in arms:
        g = out["splits"]["tune"]["arms"]["GENIE"]["rate"]
        out["check_genie"] = {"rate": g, "alpha": out["selected_alpha"]["GENIE"], "p25c": P25C,
                              "pass": bool(abs(g - P25C["rate"]) <= P25C["tolerance"] and out["selected_alpha"]["GENIE"] == P25C["alpha"])}
    write_json(args.out, out)
    print("RUN", {name: {a: round(b["arms"][a]["rate"], 4) for a in arms} for name, b in out["splits"].items()},
          f"{out['wall_seconds']:.0f}s", flush=True)


def readout(args):
    d = json.loads(args.out.read_text())
    tune, ev = d["splits"]["tune"], d["splits"]["learn"]
    for name, block in (("tuning tracks (selection)", tune), ("held-out tracks (scored)", ev)):
        print(f"== {name}")
        print(f"{'arm':14s} {'rate':>7s} {'alpha':>6s} {'resid_rms':>9s} {'p90':>6s} {'>1rad':>6s} {'|shift|p90':>10s}   GENIE - arm (dB, mean [95% CI])")
        for a, v in block["arms"].items():
            p = block.get("paired_GENIE_minus", {}).get(a)
            tail = "" if p is None else f"{p['mean']:+.3f} [{p['ci95'][0]:+.3f}, {p['ci95'][1]:+.3f}]"
            print(f"{a:14s} {v['rate']:7.4f} {d['selected_alpha'][a]:6.3g} {v['residual_rms_rad']:9.3f} {v['residual_rms_rad_p90']:6.3f} "
                  f"{v['share_off_by_1rad']:6.3f} {v['gauge_shift_hz_abs_p90']:10.0f}   {tail}")
    pair = ev.get("paired_GENIE_minus", {})
    checks = {"genie_reproduces_p25c": d.get("check_genie", {}).get("pass"),
              "constant_phase_invariance": max(tune.get("constant_phase_max_rate_diff", 1.0), ev.get("constant_phase_max_rate_diff", 1.0)) <= 1e-6,
              "raw_collapses": pair.get("RAW", {}).get("mean", 0.0) >= 3.0}
    print("CHECKS", json.dumps(checks), "| 20 Hz shift rate diff (readout)", ev.get("frequency_shift_20hz_max_rate_diff"))
    if d["_config"]["smoke"]:
        print("SMOKE RUN: no verdict")
        return
    if not all(checks.values()) or not set(RIVALS) <= set(ev["arms"]):
        print("VERDICT VOID (a check failed or a rival arm is missing): status question")
        return
    rival = max(RIVALS, key=lambda a: tune["arms"][a]["rate"])       # chosen on the tuning tracks
    m = pair[rival]
    verdict = ("MARGIN_HOLDS" if m["mean"] >= 1.0 and m["ci95"][0] >= 0.75 else
               "NO_MARGIN" if m["mean"] < 0.75 else "ON_THE_LINE")
    print(f"MARGIN = GENIE - {rival} (held-out tracks) = {m['mean']:+.3f} dB [{m['ci95'][0]:+.3f}, {m['ci95'][1]:+.3f}]  -> {verdict}")
    for a, note in (("LOO_TRUTHINIT", "refinement started at the true phases"), ("SYNC", "global synchronization without refinement"),
                    ("CHAIN", "chain only"), ("AGG", "correlation-phase tracking")):
        if a in pair:
            print(f"readout: GENIE - {a} = {pair[a]['mean']:+.3f} dB [{pair[a]['ci95'][0]:+.3f}, {pair[a]['ci95'][1]:+.3f}]  ({note})")
    print("core seconds per track", round(d["core_seconds_per_track"], 1))


def selftest(args):
    """One synthetic user (clusters with a common delay, as the track generator), the real pattern and the real
    p11 spectrum fit and Wiener filter. Prints the residual phase of each alignment. Under 3 s on one core."""
    global E_ALIGN
    E_ALIGN = 60
    rng = np.random.default_rng(args.seed)
    off = np.array([0.0447, 0.1413, 0.2492, 0.3715, 0.5129, 0.6797, 0.8844, 1.1481, 1.5195, 2.1551])
    ray = np.r_[off, -off]
    ncl, fd = 20, 90 / 3.6 * P11.P.FC / P11.P.C0
    p = 10 ** (-rng.normal(0, 3.0, ncl) / 10) * np.exp(-rng.exponential(1.0, ncl)); p /= p.sum()
    amp = np.sqrt(np.repeat(p, 20) / 20) * np.exp(2j * np.pi * rng.uniform(size=ncl * 20))
    th = np.repeat(rng.uniform(-1, 1) + rng.normal(0, np.deg2rad(20), ncl), 20) + np.tile(np.deg2rad(2 * ray), ncl)
    psi = np.repeat(rng.uniform(0, 2 * np.pi, ncl), 20) + np.concatenate(
        [np.deg2rad(15 * ray)[rng.permutation(20)] for _ in range(ncl)])
    steer = np.fft.fft(np.exp(1j * np.pi * np.outer(np.sin(th), np.arange(M))), axis=1, norm="ortho")
    delay = np.exp(-2j * np.pi * np.outer(np.repeat(rng.exponential(300e-9, ncl), 20), 1.5e6 * np.arange(NF)))
    g = (delay[:, :, None] * steer[:, None, :]).reshape(len(amp), -1)
    clean = ((amp[:, None] * np.exp(2j * np.pi * np.outer(fd * np.cos(psi), TIMES))).T @ g).reshape(-1, NF, M)
    noise = np.sqrt(S2 / 2) * (rng.standard_normal(clean.shape) + 1j * rng.standard_normal(clean.shape))
    theta = rng.uniform(0, 2 * np.pi, PER_EPOCH)
    seen = (clean + noise) * np.exp(1j * theta)[:, None, None]
    clock = time.time()
    out = align_user(seen, theta, args.arms if args.arms != list(ARMS) else ("AGG", "CHAIN", "LOO", "SYNC", "SYNC_LOO"))
    for a, v in out.items():
        r = residual(v, theta, TIMES)
        print(f"{a:14s} residual rms {r[0]:.3f} rad, off by >1 rad {r[1]:.2f}, frequency-shift gauge {r[2]:+.0f} Hz")
    print(f"selftest {time.time() - clock:.2f}s; ticks {TICKS[:6].tolist()}..., gaps {np.unique(np.diff(TICKS)).tolist()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run", "readout", "selftest"))
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--procs", type=int, default=8)
    parser.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--seed", type=int, default=8191)
    args = parser.parse_args()
    {"run": run, "readout": readout, "selftest": selftest}[args.mode](args)


if __name__ == "__main__":
    main()
