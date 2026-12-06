#!/usr/bin/env python3
"""p25c_ad: angle-delay probe. Sang (authors' network, element-wise, 2 input channels) and the classical
EST predictor, both moved from (beam) to (delay tap, beam) elements by a unitary IFFT over the 64
frequency looks, on the p25b small 90 km/h set. Request and readout rules: ideas/r25/requests/p25c_ad.md.

Stages: prep (full-band payload truth, delay transforms, observation-only gate, checks 1-3 and 5, timing of
a rows-only generator), classical (ESTn@120 and ESTad@120 on the 24 tuning tracks), train (sangAD_h40,
sangAD_h120), readout. Everything is reused by import (p25b_mix -> p25a_fullband_sang -> p24 / p15 / p14 /
p11); new here: truth_full, full_band_rows, the gate, DataAD and its inference path, and est_ad (the
predict_est loop of p11 with (tap, beam) elements in place of beams, one look each).
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
from dataclasses import asdict
import itertools
import json
from multiprocessing import Pool
from pathlib import Path
import sys
import time

import numpy as np
from scipy.fft import fft, ifft

sys.path.insert(0, os.environ.get("P25B_DIR", str(Path(__file__).resolve().parents[1] / "p25b_mix")))
import p25b_mix as B  # noqa: E402  (thread limits; imports p25a, p24, p15, p14, p11)

A, P15, P14, SM = B.A, B.P15, B.P14, B.SM
P24, P11 = A.P24, A.P11
CELL, CHEB = B.CELL, A.CHEB
NF, M, K, S2 = P14.NF, P11.M, P11.K, P11.S2
EPOCHS, NPAY = len(P14.EPOCH_POSITIONS_M), len(P11.PAY)
TICKS = P15.pattern_ticks(CHEB)  # 82 sounding ticks per epoch, relative to the epoch anchor
PER_EPOCH = len(TICKS)
PRE = TICKS < 0  # the 80 soundings before the payload window: the gate sees only these
GATES = (1.5, 1.2)  # gate threshold in units of S2; the second only if the floor check fails (request check 3)
FLOOR_MAX = 0.02
STEPS, TAIL, INFER = 2100, 3, 4096
ARMS = {"sangAD_h40": A.Setting(CHEB, history=40, wide=False, norm=True, objective="nmse"),
        "sangAD_h120": A.Setting(CHEB, history=120, wide=False, norm=True, objective="nmse")}
EST_N = f"{CHEB}:ESTn@120"
EST_AD = f"{CHEB}:ESTad@120"
GRID = {EST_N: [(*p, a) for p in itertools.product(P14.EST_OCCASIONS, P11.P10.GWS) for a in P15.ALPHAS],
        EST_AD: [(o, 1.0, a) for o in (16, 40) for a in P15.ALPHAS]}
P25A_TUNE = {"rate": 3.16273, "winner": [40, 1.0, 0.03], "tolerance": 0.002}  # p25a ESTn@120 tuning (check 4)
FAST_CHECK_SEEDS = (46100, 46101, 45700)


def to_delay(x_f, axis=-2):
    """Unitary IFFT over frequency looks: per-tap noise variance stays S2; look 0 = sum over taps / sqrt(NF)."""
    return ifft(x_f, axis=axis, norm="ortho")


def truth_full(cell, seed):
    """P24.field24 without the sounding synthesis and noise; payload truth on all NF looks (antenna domain).
    Same RNG call order as field24 (gen_user x K, then K delay draws, then evolve_user per user on the same x);
    the noise generators are separate SeedSequences, so skipping them changes nothing. (EPOCHS, NPAY, K, NF, M)."""
    speed, ticks, payload, _, _ = P15.acquisition(cell)
    fd = speed * P11.P.FC / P11.P.C0
    rng = np.random.default_rng(seed)
    dynamics = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(2,)))
    center = dynamics.uniform(*P14.ROUTE_TRANSITION_CENTER_M)
    users = [P11.T6.gen_user(rng, fd) for _ in range(K)]
    delays = [np.repeat(rng.exponential(P14.DELAY_MEAN_S, P14.NCLUSTERS), P14.RAYS_PER_CLUSTER) for _ in users]
    n = len(ticks)
    x = speed * np.concatenate((ticks * P14.TICK_S, payload))
    out = []
    for (amp, doppler, steering), delay in zip(users, delays):
        w, p, u, _ = P14.evolve_user(amp, doppler, steering, fd, x, center, dynamics)
        out.append(P14.frequency_channel(w[n:], p[n:], u[n:], delay, P11.BANK[NF]))
    return np.stack(out, axis=1).reshape(EPOCHS, NPAY, K, NF, M)


def full_band_rows(cell, seed):
    """P24.field24's observations on Sang's pattern rows only: the clean channel is computed on those rows,
    the noise is drawn with the full shape (unchanged RNG streams) and then cut. (K, R, NF, M) complex64."""
    speed, ticks, payload, base, cheb_rows = P15.acquisition(cell)
    rows = cheb_rows[CHEB].ravel()
    fd = speed * P11.P.FC / P11.P.C0
    rng = np.random.default_rng(seed)
    dynamics = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(2,)))
    center = dynamics.uniform(*P14.ROUTE_TRANSITION_CENTER_M)
    users = [P11.T6.gen_user(rng, fd) for _ in range(K)]
    delays = [np.repeat(rng.exponential(P14.DELAY_MEAN_S, P14.NCLUSTERS), P14.RAYS_PER_CLUSTER) for _ in users]
    n = len(ticks)
    x = speed * np.concatenate((ticks * P14.TICK_S, payload))
    sdev = np.sqrt(P11.S2 / 2)
    obs = []
    for k, ((amp, doppler, steering), delay) in enumerate(zip(users, delays)):
        w, p, u, _ = P14.evolve_user(amp, doppler, steering, fd, x, center, dynamics)
        clean = fft(P14.frequency_channel(w[:n][rows], p[:n][rows], u[:n][rows], delay, P11.BANK[NF]),
                    axis=-1, norm="ortho")
        extra_noise = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(3, k)))
        base_noise = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(1, k)))
        shape, original = (NF, n, M), (NF, len(base), M)
        noise = sdev * (extra_noise.standard_normal(shape) + 1j * extra_noise.standard_normal(shape))
        noise[:, base] = sdev * (base_noise.standard_normal(original) + 1j * base_noise.standard_normal(original))
        obs.append(clean + noise.transpose(1, 0, 2)[rows])
    return np.stack(obs).astype(np.complex64)


def gate_power(obs_f):
    """Mean |obs_d|^2 over the 80 pre-window soundings of each epoch, from observations only.
    obs_f (K, R, NF, M) -> (EPOCHS, K, NF, M)."""
    d = to_delay(obs_f).reshape(K, EPOCHS, PER_EPOCH, NF, M)
    return (abs(d[:, :, PRE]) ** 2).mean(2).swapaxes(0, 1)


def floor_nmse(truth_f, on):
    """Keep only the gated-on elements of the delay-domain truth, return to look 0, NMSE against the full
    truth (antenna domain, as p15.rate_grid). truth_f (N, EPOCHS, NPAY, K, NF, M) antenna; on (N, EPOCHS, K, NF, M)."""
    ad = to_delay(fft(truth_f, axis=-1, norm="ortho"))
    kept = (ad * on[:, :, None]).sum(-2) / np.sqrt(NF)
    full = ifft(fft(truth_f[..., 0, :], axis=-1, norm="ortho"), axis=-1, norm="ortho")
    est = ifft(kept, axis=-1, norm="ortho")
    return float(((abs(est - full) ** 2).sum(-1) / (abs(full) ** 2).sum(-1)).mean())


def timed(fn, *a):
    start = time.process_time()
    out = fn(*a)
    return out, time.process_time() - start


def prep_one(job):
    cell, seed = job
    return timed(truth_full, cell, seed)


def time_generators(job):
    cell, seed, which = job
    fn = full_band_rows if which == "fast" else (lambda c, s: A.full_band((c, s))[0])
    return timed(fn, cell, seed)


def plan(args):
    return B.tracks(args)


def run_prep(args):
    args.work.mkdir(parents=True, exist_ok=True)
    clock = time.monotonic()
    splits = plan(args)
    loaded = {name: B.load(args, name, s) for name, s in splits.items()}
    seeds = {name: v[2] for name, v in loaded.items()}
    out = {"_argv": sys.argv, "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                                          "cell": CELL, "learn_seeds": seeds["learn"], "tune_seeds": seeds["tune"],
                                          "gates": GATES, "floor_max": FLOOR_MAX, "pre_window_soundings": int(PRE.sum()),
                                          "sha256": {Path(p).name: B.sha256(p) for p in (__file__, B.__file__, A.__file__)}},
           "checks": {}}
    with Pool(args.workers) as pool:
        truths = {name: pool.map(prep_one, [(CELL, s) for s in seeds[name]], chunksize=1) for name in ("tune", "learn")}
        fast_seeds = [8171, 8172] if args.smoke else list(FAST_CHECK_SEEDS)
        timing = pool.map(time_generators, [(CELL, s, w) for s in fast_seeds for w in ("fast", "full")], chunksize=1)
    truth = {name: np.stack([t for t, _ in v]) for name, v in truths.items()}
    out["truth_full_core_s_per_track"] = float(np.mean([c for v in truths.values() for _, c in v]))
    # Check 1: look 0 of the new truth equals the cached (angle-domain, complex64) truth, every track.
    out["checks"]["c1_truth_full_vs_cache"] = max(
        float(abs(fft(truth[n][..., 0, :], axis=-1, norm="ortho") - loaded[n][1]).max()) for n in truth)
    # Check 2: sum over taps / sqrt(NF) of the delay-domain truth is the look-0 truth.
    c2 = 0.0
    for n in truth:
        ad = to_delay(fft(truth[n], axis=-1, norm="ortho"))
        c2 = max(c2, float(abs(ad.sum(-2) / np.sqrt(NF) - fft(truth[n][..., 0, :], axis=-1, norm="ortho")).max()))
    out["checks"]["c2_tap_sum_equals_look0"] = c2
    # Gate (observations only) and check 3 on the tuning tracks.
    power = {n: np.stack([gate_power(o) for o in loaded[n][0]]) for n in truth}
    for threshold in GATES:
        on = {n: power[n] > threshold * S2 for n in truth}
        floor = floor_nmse(truth["tune"], on["tune"])
        out["checks"].setdefault("c3_gate_floor_nmse", {})[str(threshold)] = floor
        if floor <= FLOOR_MAX:
            break
    out["gate_threshold_S2"] = threshold
    out["on_fraction"] = {n: float(v.mean()) for n, v in on.items()}
    # A (track, epoch, user) with no on element gives a zero precoder column and a NaN rate: stop instead.
    out["min_on_per_track_epoch_user"] = {n: int(v.sum((-2, -1)).min()) for n, v in on.items()}
    out["gate_ok"] = floor <= FLOOR_MAX and min(out["min_on_per_track_epoch_user"].values()) > 0
    # Check 5: rows-only generator against the cache; core seconds of both generators.
    fast = {}
    for (seed, which), (obs, core) in zip([(s, w) for s in fast_seeds for w in ("fast", "full")], timing):
        name = "tune" if seed in seeds["tune"] else "learn"
        cached = loaded[name][0][seeds[name].index(seed)]
        fast.setdefault(str(seed), {})[which] = {"core_s": core, "max_abs_diff_vs_cache": float(abs(obs - cached).max())}
    out["checks"]["c5_fast_generator"] = fast
    out["fast_generator_identical"] = all(v["fast"]["max_abs_diff_vs_cache"] == 0 for v in fast.values())
    for n in truth:
        np.save(args.work / f"truth_full_{n}.npy", truth[n].astype(np.complex64))
        np.save(args.work / f"gate_on_{n}.npy", on[n])
    out["elapsed_seconds"] = time.monotonic() - clock
    B.write_json(args.work / "prep.json", out)
    print("PREP", json.dumps({k: out[k] for k in ("checks", "gate_threshold_S2", "on_fraction", "gate_ok",
                                                  "fast_generator_identical", "truth_full_core_s_per_track")}), flush=True)
    if out["checks"]["c1_truth_full_vs_cache"] > 1e-6 or out["checks"]["c2_tap_sum_equals_look0"] > 1e-5:
        raise SystemExit("check 1 or 2 failed: stop, status question")
    if not out["gate_ok"]:
        raise SystemExit("check 3 failed at both thresholds (or an all-off user): stop, status question")


def est_ad(looks_d, on, fd, point):
    """p11.predict_est (family EST) with gated-on (tap, beam) elements as the 'beams', one look each.
    looks_d (K, PER_EPOCH, NF, M) delay domain; on (K, NF, M). Returns the look-0 antenna-domain prediction
    (NPAY, K, M): elements predicted, off elements zero, sum over taps / sqrt(NF), then UB.T as p11."""
    num, scale = point
    _, times, groups = P11.setup_pattern(CHEB)
    pred = np.zeros((NPAY, K, M), complex)
    nu = np.linspace(-fd * scale, fd * scale, P11.B8.NG)
    for k in range(K):
        if not on[k].any():
            continue
        x = looks_d[k][:, on[k]]  # (PER_EPOCH, elements)
        psds = {}
        for ix, jj in groups:
            _, pairs = P11.stats_setup(CHEB, jj[0], num)
            key = int(pairs[0][0][0])
            if key not in psds:
                psds[key] = P11.beam_psd(CHEB, jj[0], x[:, None, :], num, fd * scale)
            for target_j in jj:
                current = ix[P11.window_indices(times[ix], P11.PAY[target_j], P11.P10.WIN * 1000)]
                element, _ = P11.wiener(nu, psds[key], times[current], P11.PAY[target_j:target_j + 1], x[current])
                grid = np.zeros((NF, M), complex)
                grid[on[k]] = element[0]
                pred[target_j, k] = (grid.sum(0) / np.sqrt(NF)) @ P11.UB.T
    return pred


def track_arrays(cache, work, name, seeds, seed):
    i = seeds.index(seed)
    obs = np.load(cache / f"{name}_{i // B.CHUNK:02d}_obs.npy", mmap_mode="r")[i % B.CHUNK]
    truth0 = np.load(cache / f"{name}_{i // B.CHUNK:02d}_truth.npy", mmap_mode="r")[i % B.CHUNK]
    on = np.load(work / f"gate_on_{name}.npy", mmap_mode="r")[i]
    return np.asarray(obs), np.asarray(truth0), np.asarray(on)


def classical_one(job):
    cache, work, seeds, seed = job
    obs, truth0, on = track_arrays(cache, work, "tune", seeds, seed)
    antenna = ifft(truth0, axis=-1, norm="ortho")  # (EPOCHS, NPAY, K, M)
    rates = {arm: [] for arm in GRID}
    core = {arm: {} for arm in GRID}
    for j in range(EPOCHS):
        looks = obs[:, j * PER_EPOCH:(j + 1) * PER_EPOCH].astype(complex)
        hf = antenna[j].swapaxes(-1, -2)
        row = {}
        for arm in GRID:
            for point in sorted({c[:2] for c in GRID[arm]}):
                start = time.process_time()
                if arm == EST_N:
                    h = P11.predict_est(CHEB, looks, A.FD_BLIND, "EST", {point: None}, None)[point][0]
                else:
                    h = est_ad(to_delay(looks), on[j], A.FD_BLIND, point)
                values = P11.rates_for_grid(h.swapaxes(-1, -2), hf, P15.ALPHAS)
                core[arm][str(point)] = core[arm].get(str(point), 0.0) + time.process_time() - start
                row.update({(arm, *point, a): float(r) for a, r in zip(P15.ALPHAS, values)})
        for arm in GRID:
            rates[arm].append([row[(arm, *c)] for c in GRID[arm]])
    return rates, core


def run_classical(args):
    prep = json.loads((args.work / "prep.json").read_text())
    if not prep["gate_ok"]:
        raise SystemExit("prep gate check failed")
    seeds = prep["_config"]["tune_seeds"]
    clock = time.time()
    with Pool(args.procs) as pool:
        rows = pool.map(classical_one, [(args.cache, args.work, seeds, s) for s in seeds], chunksize=1)
    tuning = {arm: np.mean([r[0][arm] for r in rows], axis=(0, 1)) for arm in GRID}
    winners = {arm: GRID[arm][int(v.argmax())] for arm, v in tuning.items()}
    by_track = {arm: np.asarray([r[0][arm] for r in rows])[:, :, GRID[arm].index(winners[arm])] for arm in GRID}
    core = {arm: {p: float(np.mean([r[1][arm][p] for r in rows])) for p in rows[0][1][arm]} for arm in GRID}
    n = len(seeds)
    boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, n, (P11.BOOTSTRAPS, n))
    c4 = {"rate": float(tuning[EST_N].max()), "winner": list(winners[EST_N]), "p25a": P25A_TUNE}
    c4["pass"] = (abs(c4["rate"] - P25A_TUNE["rate"]) <= P25A_TUNE["tolerance"]
                  and list(winners[EST_N]) == P25A_TUNE["winner"])
    result = {"_argv": sys.argv,
              "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                          "cell": CELL, "tune_seeds": seeds, "fd_blind_hz": A.FD_BLIND, "grids": GRID,
                          "gate_threshold_S2": prep["gate_threshold_S2"],
                          "sha256": {Path(p).name: B.sha256(p) for p in (__file__, B.__file__, A.__file__, P24.__file__)}},
              "winners": {a: list(w) for a, w in winners.items()}, "tuning_rate": {a: float(v.max()) for a, v in tuning.items()},
              "tuning_all": {a: v.tolist() for a, v in tuning.items()},
              "rate_by_track_epoch": {a: v.tolist() for a, v in by_track.items()},
              "core_seconds_per_track_per_point": core, "check4": c4,
              "paired_ESTad_minus_ESTn": P24.paired(by_track[EST_AD], by_track[EST_N], boot),
              "wall_seconds": time.time() - clock}
    B.write_json(args.out, result)
    print("CLASSICAL", {a: (list(winners[a]), result["tuning_rate"][a]) for a in GRID}, "check4", c4["pass"],
          "ESTad-ESTn", result["paired_ESTad_minus_ESTn"], f"{result['wall_seconds']:.0f}s", flush=True)


class DataAD(P15.Data):
    """Gated-on (track, epoch, user, tap, beam) elements. Observations stay on the host in the delay domain
    (N, K, R, NF, M); targets are the delay-domain payload truth; .antenna is the look-0 antenna truth that
    p15.rate_grid scores against. energy = mean |truth_d|^2 over the on elements of (track, epoch, payload, user)."""
    def __init__(self, obs_f, truth_f, on, device):
        import torch
        self.torch, self.device = torch, device
        self.obs = torch.from_numpy(to_delay(obs_f).astype(np.complex64))
        ad = to_delay(fft(truth_f, axis=-1, norm="ortho")).astype(np.complex64)  # (N, EPOCHS, NPAY, K, NF, M)
        self.truth = torch.from_numpy(ad).to(device)
        self.on = torch.from_numpy(np.ascontiguousarray(on)).to(device)
        self.rows = A.remapped_rows(torch, CELL, device)
        self.elements = torch.nonzero(self.on)  # (E, 5)
        mask = self.on[:, :, None]
        count = mask.sum((-2, -1)).clamp(min=1)
        self.energy = ((self.truth.abs().square() * mask).sum((-2, -1)) / count).clamp(min=1e-5)
        look0 = fft(truth_f[..., 0, :], axis=-1, norm="ortho")
        self.antenna = ifft(look0, axis=-1, norm="ortho").astype(np.complex128)
        self.shape = ad.shape

    @property
    def beams(self):
        return len(self.elements)

    def indices(self, flat):
        return tuple(self.elements[flat].unbind(-1))

    def batch(self, ids, setting, group):
        track, epoch, k, tap, beam = ids
        history, queries, _, _ = group
        rows = history[epoch].cpu()
        t, kk, d, b = (a.cpu()[:, None] for a in (track, k, tap, beam))
        x = self.obs[t, kk, rows, d, b].to(self.device)  # (B, T)
        y = self.truth[track[:, None], epoch[:, None], queries, k[:, None], tap[:, None], beam[:, None]]
        energy = self.energy[track[:, None], epoch[:, None], queries, k[:, None]]
        return x, y, energy


_channel_prediction = P15.channel_prediction


def channel_prediction(model, setting, data):
    """For DataAD: predict every on element for every payload group (off elements stay zero), sum over taps
    / sqrt(NF) -> look-0 angle-domain prediction (N, EPOCHS, NPAY, K, M), the array p15.rate_grid expects."""
    if not isinstance(data, DataAD):
        return _channel_prediction(model, setting, data)
    torch = data.torch
    result = torch.zeros(data.shape, dtype=torch.complex64, device=data.device)
    with torch.no_grad():
        for group in data.groups(setting.pattern, setting.history):
            _, queries, h_time, q_time = group
            for batch in torch.arange(data.beams, device=data.device).split(INFER):
                ids = data.indices(batch)
                x, _, _ = data.batch(ids, setting, group)
                y = SM.predict(model, x, h_time, q_time, setting.norm)
                track, epoch, k, tap, beam = (a[:, None] for a in ids)
                result[track, epoch, queries, k, tap, beam] = y.to(result.dtype)
    return (result.sum(-2) / np.sqrt(NF)).cpu().numpy()


P15.channel_prediction = channel_prediction  # p15.validation looks it up at call time


def run_train(args):
    import torch
    prep = json.loads((args.work / "prep.json").read_text())
    if not prep["gate_ok"]:
        raise SystemExit("prep gate check failed")
    author = SM.load_author_code(args.author)
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    torch.set_num_threads(1)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    if device.type == "cuda":
        torch.cuda.set_per_process_memory_fraction(args.mem_fraction)
    torch.set_float32_matmul_precision("high")
    seeds = {n: prep["_config"][f"{n}_seeds"] for n in ("learn", "tune")}
    data = {}
    for n in ("learn", "tune"):
        obs, _, present = B.load(args, n, seeds[n])
        assert present == seeds[n], "cache changed since prep"
        data[n] = DataAD(obs, np.load(args.work / f"truth_full_{n}.npy"), np.load(args.work / f"gate_on_{n}.npy"), device)
        del obs
    steps = 16 if args.smoke else args.steps
    result = {"_argv": sys.argv,
              "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                          "cell": CELL, "learn_seeds": seeds["learn"], "tune_seeds": seeds["tune"], "steps": steps,
                          "trial": 0, "batch": P15.BATCH, "infer_batch": INFER, "alphas": P15.ALPHAS,
                          "gate_threshold_S2": prep["gate_threshold_S2"],
                          "elements": {n: d.beams for n, d in data.items()},
                          "author_commit": P15.UPSTREAM, "torch": torch.__version__, "numpy": np.__version__,
                          "gpu": torch.cuda.get_device_name() if device.type == "cuda" else "cpu",
                          "sha256": {Path(p).name: B.sha256(p) for p in (__file__, B.__file__, A.__file__, P15.__file__, SM.__file__)},
                          "author_sha256": {str(p.relative_to(args.author)): B.sha256(p) for p in sorted(Path(args.author).rglob("*.py"))}},
              "arms": {}}
    clock = time.monotonic()
    for name in args.arms:
        setting = ARMS[name]
        folder = args.work / "train" / name
        folder.mkdir(parents=True)
        start = time.monotonic()
        trace = P15.fit(author, setting, 0, 0, steps, data["learn"], data["tune"], folder)
        seconds = time.monotonic() - start
        model = SM.make_model(author, setting, device).eval()
        best_path = folder / "best_00.pt"
        model.load_state_dict(P15.torch_load(torch, best_path, device))
        best = max(trace, key=lambda v: v["rate"])
        rates, nmse = P15.rate_grid(P15.channel_prediction(model, setting, data["tune"]), data["tune"])
        tail = trace[-TAIL:]
        result["arms"][name] = {
            "setting": asdict(setting), "trace": trace, "train_seconds": seconds, "steps_per_second": steps / seconds,
            "parameters": sum(p.numel() for p in model.parameters()), "best_step": best["step"], "best_rate": best["rate"],
            "best_alpha": P15.ALPHAS[best["alpha_idx"]], "best_checkpoint_tune_nmse": nmse,
            "best_checkpoint_tune_rates": rates[:, :, best["alpha_idx"]].tolist(),
            "checkpoint": str(best_path), "checkpoint_sha256": B.sha256(best_path),
            "tail": {k: float(np.mean([v[k] for v in tail])) for k in ("nmse", "rate", "train_loss")}}
        result["elapsed_seconds"] = time.monotonic() - clock
        B.write_json(args.out, result)  # after every arm
        print(f"ARM {name} steps={steps} tail={result['arms'][name]['tail']} {seconds:.0f}s", flush=True)
        del model
        if device.type == "cuda":
            torch.cuda.empty_cache()
    print(f"DONE train {time.monotonic() - clock:.0f}s", flush=True)


def run_readout(args):
    learned = json.loads(args.out.read_text())
    classical = json.loads(args.classical.read_text())
    ref = json.loads(args.p25b.read_text())
    assert learned["_config"]["tune_seeds"] == classical["_config"]["tune_seeds"] == ref["_config"]["tune_seeds"]
    assert learned["_config"]["learn_seeds"] == ref["_config"]["learn_seeds"]
    assert learned["_config"]["steps"] == ref["_config"]["steps"], "sang1f reference trained for another step count"
    print("CHECK4", json.dumps(classical["check4"]), "-> classical readout VOID" if not classical["check4"]["pass"] else "")
    one = ref["arms"]["sang1f"]
    arms = learned["arms"]
    out = {}
    print(f"{'arm':12s} {'tail_nmse':>9s} {'tail_rate':>9s} {'tail_train':>10s} {'best_rate':>9s} {'step/s':>7s}")
    for name, v in {**arms, "sang1f(p25b)": one}.items():
        print(f"{name:12s} {v['tail']['nmse']:9.4f} {v['tail']['rate']:9.4f} {v['tail']['train_loss']:10.4f} "
              f"{v['best_rate']:9.4f} {v['steps_per_second']:7.2f}")
    for name, v in arms.items():
        out[f"{name}_minus_sang1f"] = {"nmse": v["tail"]["nmse"] - one["tail"]["nmse"], "rate": v["tail"]["rate"] - one["tail"]["rate"]}
    if len(arms) == 2:
        better = min(arms, key=lambda n: arms[n]["tail"]["nmse"])
        d = out[f"{better}_minus_sang1f"]
        out["item1"] = {"better_by_tail_nmse": better, **d,
                        "outcome": ("AD_MAIN_ROUTE" if d["nmse"] <= -0.02 and d["rate"] >= 0 else
                                    "NO_CLEAR_GAIN" if abs(d["nmse"]) < 0.02 else
                                    "AD_WORSE" if d["nmse"] >= 0.02 else "NMSE_GAIN_RATE_LOSS")}
        out["h120_minus_h40"] = {"nmse": arms["sangAD_h120"]["tail"]["nmse"] - arms["sangAD_h40"]["tail"]["nmse"],
                                 "rate": arms["sangAD_h120"]["tail"]["rate"] - arms["sangAD_h40"]["tail"]["rate"]}
    for key, v in out.items():
        print(key, json.dumps(v))
    c = classical["paired_ESTad_minus_ESTn"]
    item2 = ("CLASSICAL_AD_ENTERS" if c["mean"] >= 0.25 and c["ci95"][0] > 0 else
             "CLASSICAL_STAYS_ESTn" if c["ci95"][1] < 0 else "BETWEEN")
    print(f"ESTad@120 - ESTn@120 (24 tuning tracks): {c['mean']:+.3f} / {c['median']:+.3f} "
          f"[{c['ci95'][0]:+.3f}, {c['ci95'][1]:+.3f}] dB  -> {item2}")
    # Item 3 (report only): better classical arm minus better network arm, per tuning track at the selected point.
    n = len(classical["_config"]["tune_seeds"])
    boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, n, (P11.BOOTSTRAPS, n))
    best_c = max(classical["tuning_rate"], key=classical["tuning_rate"].get)
    nets = {**arms, "sang1f": one}
    best_s = max(nets, key=lambda k: nets[k]["best_rate"])
    item3 = P24.paired(np.asarray(classical["rate_by_track_epoch"][best_c]),
                       np.asarray(nets[best_s]["best_checkpoint_tune_rates"]), boot)
    print(f"{best_c} - {best_s} (tuning tracks, report only): {item3['mean']:+.3f} / {item3['median']:+.3f} "
          f"[{item3['ci95'][0]:+.3f}, {item3['ci95'][1]:+.3f}] dB")
    learned["readout"] = {**out, "item2": {**c, "outcome": item2},
                          "item3": {"classical": best_c, "network": best_s, **item3}}
    B.write_json(args.out, learned)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("prep", "classical", "train", "readout"))
    p.add_argument("--cache", type=Path)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--author", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--classical", type=Path)
    p.add_argument("--p25b", type=Path)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--procs", type=int, default=8)
    p.add_argument("--steps", type=int, default=STEPS)
    p.add_argument("--arms", nargs="+", choices=tuple(ARMS), default=list(ARMS))
    p.add_argument("--mem-fraction", type=float, default=0.23)
    p.add_argument("--smoke", action="store_true")
    args = p.parse_args()
    if args.mode == "prep":
        run_prep(args)
    elif args.mode == "classical":
        run_classical(args)
    elif args.mode == "train":
        if args.out.exists() or (args.work / "train").exists():
            p.error("fresh --out and --work/train required")
        run_train(args)
    else:
        run_readout(args)


if __name__ == "__main__":
    main()
