You are an adversarial senior reviewer in physical-layer wireless (IEEE TWC/TCOM/TSP level), from a different model family than the author. Two jobs in one reply, <= 1000 words total, terse, no flattery. Use web access for job B and say what you verified.

JOB A. Static check of a probe script before it runs on a shared server (<= 3 minutes of your time).
Setting: TDD massive MIMO, 8 single-antenna users, 32 BS antennas (beam domain), 64 frequency looks, 90 km/h (max Doppler 292 Hz), sounding pattern "C10s": per 10 ms four soundings, gaps 0.75 ms and 4.25 ms (ticks of 0.25 ms; residues {2,5,22,39} mod 40), 82 soundings per epoch (80 before the payload window, 2 inside), payload instants 0.25..4.75 ms. Sounding SNR 15 dB per coefficient. A classical predictor (per-beam Doppler spectrum by NNLS on lag products averaged over looks and sounding pairs, then Wiener prediction of look 0, then regularized zero forcing; score = downlink rate) is reused unchanged via P11.predict_est. New: every user's every sounding is multiplied by an independent uniform random phase (common to that user's beams and looks). Arms differ only in how the phases are aligned back. Verdict = GENIE (true phases removed) minus the best of three chain-plus-refinement rivals, paired equivalent-SINR dB over 24 tracks: >= 1.0 dB with CI lower bound >= 0.75 -> margin holds; < 0.75 -> draft dropped.
Check and answer OK / PROBLEM per item, with line references to the script below:
 1. Truth leakage: theta_true may be used only by GENIE, by the starting point of LOO_TRUTHINIT and by the residual diagnostic. Does any other arm see it (directly, or through `looks` instead of `seen`)?
 2. refine(): does the interpolation of sounding i exclude sounding i itself? Is the phase-update sign right (x*exp(-1j*theta) is the aligned data)?
 3. chain(), sync(), gauge_fix(), recentre(): sign conventions of the frequency shifts; is any step using information a receiver would not have?
 4. Is the rate really invariant to a per-user constant phase and a small common frequency shift of the history (so the gauge does not matter), given predict_est / wiener / rates_for_grid below? Is the in-script gauge check adequate?
 5. Fairness of the rival: name the single most important standard component missing from the chain-plus-refinement rivals (LOO, LOO8, LOOE), if any, that a competent engineer would add before calling the problem hard.
 6. Anything that makes the verdict meaningless (statistics, pairing, alpha selection on the same tracks, residual diagnostic).

Helper functions the script calls (from earlier rounds; unchanged):
```
def stats_setup(pattern, j, occasions):   # lag table among soundings with times <= 0 inside the statistics window
    _, times, _ = setup_pattern(pattern)
    indices = np.flatnonzero((times <= 0) & (times > -P10.T * occasions - 2.1e-3 + P10.T) & (times >= PAY[j] - HISTORY_LIMIT - 1e-12))
    tab = B8.lag_table(times[indices])    # {lag: (i_idx, k_idx)} for lags in [0, 40 ms]
    return np.asarray(sorted(tab)), [(indices[i], indices[k]) for i, k in (tab[l] for l in sorted(tab))]
def beam_psd(pattern, j, obs, occasions, fd):   # obs (N, looks, beams)
    lags, pairs = stats_setup(pattern, j, occasions)
    corr = np.stack([(obs[i] * obs[k].conj()).mean(axis=(0, 1)) for i, k in pairs]); corr[0] -= S2
    return np.stack([B8.fit_psd(lags, beam, fd)[1] for beam in corr.T])     # NNLS on a grid of NG=81 Dopplers in [-fd, fd]
def wiener(nu, psd, times, target, obs):      # obs (T, beams) -> predicted (targets, beams)
    old = np.exp(2j*np.pi*np.outer(nu, times)); new = np.exp(2j*np.pi*np.outer(nu, target))
    covariance = (old.T[None]*psd[:, None]) @ old.conj() + S2*np.eye(len(times))
    cross = (new.T[None]*psd[:, None]) @ old.conj()
    weights = np.linalg.solve(covariance.swapaxes(-1,-2), cross.swapaxes(-1,-2)).swapaxes(-1,-2)
    return np.einsum("bjt,tb->jb", weights, obs), ...
def predict_est(pattern, obs, fd, family, options, spectra):   # obs (K, N, looks, beams)
    # per user: psd = beam_psd(pattern, j, user, num, fd*scale); for each payload instant: soundings available
    # (times <= payload - 0.2 ms) within the last 40 ms -> wiener(nu, psd, times[current], payload, user[current, 0]) -> beam @ UB.T
def rates_for_grid(prediction, truth, alphas):   # prediction (PAY, M, K), truth (PAY, M, K)
    gram = prediction^H prediction; weights = prediction @ solve(gram + alpha*M*I_K, I_K)
    received = |truth^H weights|^2 * DL_SNR / sum(|weights|^2, axis=-2); rate = mean log2(1 + desired/(interference + 1))
```

The script:
```
#!/usr/bin/env python3
"""p25n_phase: first probe for the draft "SRS soundings with a random common phase each x channel prediction"
(runner f, round 25 night). By the round-25 rule only two things are compared: the truth-gifted bound (the true
per-sounding phases removed) and a fully equipped textbook rival that has to align the soundings itself
(per-element Doppler-compensated chain, then prediction-directed leave-one-out refinement with the
predictor's own estimated spectra). Everything after the alignment is the classical arm C10s:ESTn@120 of
rounds 24/25 unchanged (P11.predict_est, Doppler support for 120 km/h, point (40, 1.0), Sang's alpha grid).
Readout-only arms (not in the verdict): AGG (correlation-phase tracking), LOO_TRUTHINIT (refinement started at
the true phases) and SYNC / SYNC_LOO (the draft's candidate: global synchronization over all sounding pairs).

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
RIVALS = ("LOO", "LOO8", "LOOE")               # the verdict uses whichever has the highest mean rate
ARMS = ("GENIE", "RAW", "AGG", "CHAIN", *RIVALS, "LOO_TRUTHINIT", "SYNC", "SYNC_LOO")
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
    n = len(times)
    others = [np.flatnonzero((abs(times - times[i]) <= LOO_HALF_S + 1e-12) & (np.arange(n) != i)) for i in range(n)]
    for _ in range(sweeps):
        xa = x * np.exp(-1j * theta)[:, None]
        psd = P11.beam_psd(CHEB, 0, xa[:, None, :], POINT[0], FD)
        step = np.empty(n)
        for i, nb in enumerate(others):
            pred, _ = P11.wiener(nu, psd, times[nb], times[i:i + 1], xa[nb])
            step[i] = np.angle((xa[i] * pred[0].conj()).sum())
        theta = theta + step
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
    """Each element scaled to unit mean power over the pre-window soundings (equal weight per element)."""
    return x / np.sqrt((abs(x[PRE]) ** 2).mean(0))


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
    """All alignments of one user's epoch. user (N, NF, M) with the unknown phases already applied."""
    x = elements(user)
    weight = (abs(x[PRE]) ** 2).mean(0)
    out = {}
    if "GENIE" in arms:
        out["GENIE"] = theta_true
    if "RAW" in arms:
        out["RAW"] = np.zeros(len(TIMES))
    if "AGG" in arms:
        theta = aggregate(x)
        out["AGG"] = recentre(theta, short_doppler(x * np.exp(-1j * theta)[:, None], TICKS), weight, TIMES)
    if {"CHAIN", "LOO", "LOO8"} & set(arms):
        theta, fe = chain(x, TICKS)
        start = recentre(theta, fe, weight, TIMES)
        if "CHAIN" in arms:
            out["CHAIN"] = start
        if "LOO" in arms or "LOO8" in arms:
            half = refine(x, TIMES, start, SWEEPS)
            out["LOO"] = half
            if "LOO8" in arms:
                out["LOO8"] = refine(x, TIMES, half, SWEEPS)
    if "LOOE" in arms:   # the same rival with every element weighted equally in the chain
        theta, fe = chain(unit(x), TICKS)
        out["LOOE"] = refine(x, TIMES, recentre(theta, fe, weight, TIMES), SWEEPS)
    if "SYNC" in arms or "SYNC_LOO" in arms:
        start = gauge_fix(x, TICKS, TIMES, sync(x, TICKS), weight)
        out["SYNC"] = start
        if "SYNC_LOO" in arms:
            out["SYNC_LOO"] = refine(x, TIMES, start, SWEEPS)
    if "LOO_TRUTHINIT" in arms:
        out["LOO_TRUTHINIT"] = refine(x, TIMES, theta_true, SWEEPS)
    return out


def one(job):
    cache, index, seed, arms = job
    obs = np.load(cache / "tune_00_obs.npy", mmap_mode="r")[index]
    truth = np.asarray(np.load(cache / "tune_00_truth.npy", mmap_mode="r")[index])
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
        if j == 0 and "GENIE" in arms:   # gauge check: a constant phase and a small frequency shift per user
            shift = np.exp(1j * (0.7 * np.arange(K)[:, None] + 2 * np.pi * 20.0 * TIMES[None]))[:, :, None, None]
            h2 = P11.predict_est(CHEB, looks * shift, FD, "EST", {POINT: None}, None)[POINT][0]
            gauge = float(abs(np.asarray(P11.rates_for_grid(h2.swapaxes(-1, -2), hf, P15.ALPHAS))
                              - np.asarray(rates["GENIE"][0])).max())
    return rates, resid, gauge if "GENIE" in arms else None, time.process_time() - start


def run(args):
    seeds = json.loads((args.cache / "tune_00_seeds.json").read_text())
    if args.smoke:
        seeds = seeds[:1]
    assert len(np.unique(TICKS // SLOT_TICKS)) == PER_EPOCH, "two soundings share a slot"
    assert np.allclose(TIMES, TICKS * TICK_S), "pattern times differ from the tick table"
    arms = list(args.arms)
    clock = time.time()
    with Pool(args.procs) as pool:
        rows = pool.map(one, [(args.cache, i, s, arms) for i, s in enumerate(seeds)], chunksize=1)
    alphas = list(P15.ALPHAS)
    rate = {a: np.asarray([r[0][a] for r in rows]) for a in arms}                 # (tracks, epochs, alphas)
    best = {a: int(rate[a].mean((0, 1)).argmax()) for a in arms}
    by_track = {a: rate[a][:, :, best[a]] for a in arms}
    n = len(seeds)
    boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, n, (P11.BOOTSTRAPS, n))
    res = {a: np.asarray([r[1][a] for r in rows]) for a in arms}                  # (tracks, epochs, K, 3)
    out = {"_argv": sys.argv,
           "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                       "cell": CELL, "tune_seeds": seeds, "point": POINT, "fd_blind_hz": FD, "alphas": alphas,
                       "phase_key": PHASE_KEY, "e_align": E_ALIGN, "gate_S2": GATE, "sweeps": SWEEPS,
                       "loo_half_window_s": LOO_HALF_S, "ticks": TICKS.tolist(),
                       "sha256": {Path(p).name: sha256(p) for p in (__file__, P24.__file__, P11.__file__)}},
           "arms": {a: {"alpha": alphas[best[a]], "rate": float(by_track[a].mean()),
                        "rate_all_alphas": rate[a].mean((0, 1)).tolist(),
                        "rate_by_track_epoch": by_track[a].tolist(),
                        "residual_rms_rad": float(res[a][..., 0].mean()),
                        "residual_rms_rad_p90": float(np.quantile(res[a][..., 0], 0.9)),
                        "share_off_by_1rad": float(res[a][..., 1].mean()),
                        "gauge_shift_hz_abs_p90": float(np.quantile(abs(res[a][..., 2]), 0.9))} for a in arms},
           "core_seconds_per_track": float(np.mean([r[3] for r in rows])), "wall_seconds": time.time() - clock}
    if "GENIE" in arms:
        out["gauge_check_max_rate_diff"] = max(r[2] for r in rows)
        out["paired_GENIE_minus"] = {a: P24.paired(by_track["GENIE"], by_track[a], boot) for a in arms if a != "GENIE"}
        out["check_genie"] = {"rate": out["arms"]["GENIE"]["rate"], "alpha": out["arms"]["GENIE"]["alpha"], "p25c": P25C,
                              "pass": bool(args.smoke or (abs(out["arms"]["GENIE"]["rate"] - P25C["rate"]) <= P25C["tolerance"]
                                                          and out["arms"]["GENIE"]["alpha"] == P25C["alpha"]))}
    write_json(args.out, out)
    print("RUN", {a: round(out["arms"][a]["rate"], 4) for a in arms}, f"{out['wall_seconds']:.0f}s", flush=True)


def readout(args):
    d = json.loads(args.out.read_text())
    arms, pair = d["arms"], d.get("paired_GENIE_minus", {})
    print(f"{'arm':14s} {'rate':>7s} {'alpha':>6s} {'resid_rms':>9s} {'p90':>6s} {'>1rad':>6s} {'|shift|p90':>10s}   GENIE - arm (dB, mean [95% CI])")
    for a, v in arms.items():
        p = pair.get(a)
        tail = "" if p is None else f"{p['mean']:+.3f} [{p['ci95'][0]:+.3f}, {p['ci95'][1]:+.3f}]"
        print(f"{a:14s} {v['rate']:7.4f} {v['alpha']:6.3g} {v['residual_rms_rad']:9.3f} {v['residual_rms_rad_p90']:6.3f} "
              f"{v['share_off_by_1rad']:6.3f} {v['gauge_shift_hz_abs_p90']:10.0f}   {tail}")
    checks = {"genie_reproduces_p25c": d.get("check_genie", {}).get("pass"),
              "gauge_invariance": d.get("gauge_check_max_rate_diff", 1.0) <= 1e-6,
              "raw_collapses": pair.get("RAW", {}).get("mean", 0.0) >= 3.0}
    print("CHECKS", json.dumps(checks), "gauge diff", d.get("gauge_check_max_rate_diff"))
    if not all(checks.values()) or not set(RIVALS) <= set(arms):
        print("VERDICT VOID (a check failed or a rival arm is missing): status question")
        return
    rival = max(RIVALS, key=lambda a: arms[a]["rate"])
    m = pair[rival]
    verdict = ("MARGIN_HOLDS" if m["mean"] >= 1.0 and m["ci95"][0] >= 0.75 else
               "NO_MARGIN" if m["mean"] < 0.75 else "ON_THE_LINE")
    print(f"MARGIN = GENIE - {rival} = {m['mean']:+.3f} dB [{m['ci95'][0]:+.3f}, {m['ci95'][1]:+.3f}]  -> {verdict}")
    t = pair.get("LOO_TRUTHINIT")
    if t:
        print(f"diagnostic: GENIE - LOO_TRUTHINIT = {t['mean']:+.3f} dB [{t['ci95'][0]:+.3f}, {t['ci95'][1]:+.3f}] "
              "(refinement started at the true phases: what the fixed point itself costs)")
    for a in ("SYNC", "SYNC_LOO"):
        if a in pair:
            print(f"readout only: GENIE - {a} = {pair[a]['mean']:+.3f} dB [{pair[a]['ci95'][0]:+.3f}, {pair[a]['ci95'][1]:+.3f}]"
                  + (f"; {rival} - {a} = {pair[a]['mean'] - m['mean']:+.3f} dB (difference of means)" if a == "SYNC_LOO" else ""))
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
    out = align_user(seen, theta, args.arms if args.arms != list(ARMS) else ("RAW", "AGG", "CHAIN", "LOO", "SYNC", "SYNC_LOO"))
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
```

JOB B. Novelty and importance pre-screen of the draft behind this probe (search by mathematical form, not scenario words).
Claim. In SRS-based channel prediction for high-mobility TDD massive MIMO, UE transmissions are phase-coherent only within a slot, so every sounding carries an unknown common phase. With sparse non-uniform sounding (gaps up to 1.2 Doppler periods) pairwise or sequential alignment is weak (a handful of effective clusters, element-wise Doppler spread) and its errors accumulate. Proposed: (i) for each lag class, an element-wise (delay tap x beam) correlation template averaged over all sounding pairs of that class (each pair's products share the template up to that pair's phase); (ii) angular synchronization (top eigenvector of the Hermitian matrix of template-matched pair products) over all pairs within 40 ms, alternated with (i) from a cold start; (iii) the residual gauge (constant plus frequency shift on the tick lattice) fixed by consistency between short-gap Doppler and longer-lag templates and by centring the occupied Doppler range; (iv) then any coherent predictor. Target: within 0.5 dB of the phase-known bound where published remedies stay >= 1 dB away.
Known to the author: Stephan, Euchner, ten Brink, WCNC 2025 (arXiv:2410.11486; Wiener on entries of h h^H); Wan and Liu, arXiv:2310.08851 (parametric multipath EM with a per-slot random phase, 3 km/h); Ericsson US 2025/0097077 A1 (phase adjustment from consecutive correlation values); eigenvector prediction arXiv:2308.12619 (phase calibration of eigenvectors); Singer 2011 angular synchronization; interferometric self-calibration / closure phase; SAR phase-gradient autofocus.
Answer: (1) the 5 closest works by mathematical form with one line each on how they differ, and whether any single paper already does template-plus-synchronization for per-snapshot common phase in a time-varying multi-antenna or multi-look channel (including radar autofocus, interferometry, OFDM CPE across symbols with Doppler, cryo-EM style synchronization, coherent integration with unknown per-pulse phase); (2) is the obstacle public (>= 2 independent groups' published settings)? (3) intrinsic importance if nobody had done it (1-3); (4) verdict: (1a) unnoticed / (1b) structural adaptation / (2) trivial port or known, kill / (3) blocked; (5) the strongest objection, and whether "global synchronization is just what a fully equipped rival would do" is a fair objection under the rule that a rival is a published method or a textbook tool.
