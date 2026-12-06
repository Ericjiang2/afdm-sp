#!/usr/bin/env python3
"""p25a: full-band Sang versus the full-band classical predictor (card I-20261205-f01, reading (b)).

Reuses round-19 p15 (Sang training/selection/rates) and round-24 p24 (field24, classical EST arms)
by import. New here: (1) SangF, the authors' CT_Transformer with enc_in = dec_in = 2*NF, fed every
frequency look of one angle beam and predicting frequency 0 (patched into p15_sang_model.make_model /
predict; the 2-D single-frequency path is untouched); (2) the Sang1f inputs are derived from the same
full-band looks (raw frequency 0 and p15's wide-gain copy), checked against p15.neural_data;
(3) new seed blocks and a plateau-extension budget. Pre-registration: PRE_REG.md in this directory.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from multiprocessing import Pool
from pathlib import Path
import sys
import time

import numpy as np
from scipy.fft import fft, ifft

R24 = Path(os.environ.get("R24_PROBES", Path(__file__).resolve().parents[3] / "r24/probes"))
sys.path.insert(0, str(R24))
import p24_cheb_est as P24  # noqa: E402  (puts the round-19 probes on sys.path)
import p15_sang_track as P15  # noqa: E402
import p15_sang_model as SM  # noqa: E402

P14, P11 = P15.P14, P15.P11
CHEB = P24.CHEB  # "C10s", Sang's selected pattern at both speeds in round 19
NTUNE, NTEST, NLEARN = 24, 48, 576
TUNE_BASE, TEST_BASE, LEARN_BASE, LEARN_STRIDE = 45700, 45850, 46100, 1024
SMOKE_SEEDS = (8161, 8162, 8163)
BASE_STEPS, EXTEND_STEPS, MAX_STEPS, PLATEAU_WINDOW, PLATEAU_GAIN = 4200, 1050, 6300, 630, 0.03
BLIND = f"{CHEB}:ESTn@120"  # ESTn with the Doppler support set from 120 km/h at both speeds: no speed knowledge
CLASSICAL_ARMS = (f"{CHEB}:ESTn", f"{CHEB}:EST1n", BLIND)
FD_BLIND = 120 / 3.6 * P11.P.FC / P11.P.C0
GEN_WORKERS = 8


def seeds(cell):
    i = list(P14.SPEEDS).index(cell)
    def block(start, n, stride):
        return list(range(start + i * stride, start + i * stride + n))
    return (block(LEARN_BASE, NLEARN, LEARN_STRIDE), block(TUNE_BASE, NTUNE, P11.SEED_STRIDE),
            block(TEST_BASE, NTEST, P11.SEED_STRIDE))


@dataclass(frozen=True)
class Setting(P15.Setting):
    bands: int = 1


# Round-19 selected Sang configuration per speed (p15_sang_<v>_track.json, best_sang 11 / 7).
WINNER = {"v90_track": Setting(CHEB, history=40, wide=True, norm=True, objective="nmse"),
          "v60_track": Setting(CHEB, history=120)}


def models(cell):
    one = WINNER[cell]
    return {"sang1f": one, "sangF": replace(one, wide=False, bands=P14.NF)}


_make_model, _predict = SM.make_model, SM.predict


def make_model(author, cfg, device, batch_flow=True):
    """p15_sang_model.make_model with enc_in = dec_in = 2 * bands (c_out stays 2)."""
    if cfg.bands == 1:
        return _make_model(author, cfg, device, batch_flow)
    import torch  # noqa: F401
    model = author.CT_Transformer(time_emb_kind="HFTE", omega_0=cfg.omega, enc_ctsa=False,
                                 enc_in=2 * cfg.bands, dec_in=2 * cfg.bands, c_out=2, seq_len=cfg.history,
                                 label_len=3, out_len=1, d_model=cfg.width, n_heads=8,
                                 e_layers=2, d_layers=2, d_ff=cfg.width, dropout=cfg.dropout,
                                 attn="full", ct_attn="ct_full", activation="gelu",
                                 continuous_qkv_method=["interp", "interp", cfg.value],
                                 derivative_function_type="ConcatLinearNorm", ode_h=64,
                                 ode_hidden_layers=0, method="rk4", device=device)
    if cfg.value == "ode" and batch_flow:
        for layer in model.decoder.layers:
            attn = layer.self_attention.inner_attention
            attn.CT_V = SM.BatchedValueFlow(attn.CT_V)
    return model.to(device)


def predict(model, x, history_s, target_s, norm):
    """x: (B, T) frequency-0 looks -> p15 path; (B, T, NF) all looks of one beam -> frequency-0 forecast."""
    if x.dim() == 2:
        return _predict(model, x, history_s, target_s, norm)
    import torch
    scale = x.abs().square().mean((-1, -2), keepdim=True).sqrt().clamp(min=0.1778) if norm else None
    tokens = torch.view_as_real(x / scale if norm else x).flatten(-2)  # (B, T, 2*NF); look 0 = channels 0, 1
    queries = tokens.new_zeros((len(tokens), len(target_s), tokens.shape[-1]))
    locations = torch.cat((history_s[-3:], target_s))
    model.pred_len = len(target_s)
    output = model(tokens, torch.cat((tokens[:, -3:], queries), dim=1), history_s, locations)
    y = torch.view_as_complex(output.contiguous())
    return y * scale[:, :, 0] if norm else y


SM.make_model, SM.predict = make_model, predict  # p15.fit / channel_prediction import these at call time


def full_band(job):
    """Every look on Sang's pattern rows (K, R, NF, M), angle domain, plus the angle-domain payload truth."""
    cell, seed = job
    truth, obs, _ = P24.field24(cell, seed)
    rows = P15.acquisition(cell)[-1][CHEB].ravel()
    return obs[:, rows].astype(np.complex64), fft(truth, axis=-1, norm="ortho").astype(np.complex64)


def single_band(obs_f):
    """p15.neural_data's two input copies (raw look 0, wide-gain look 0) from the full-band looks."""
    power = np.mean(abs(obs_f) ** 2, axis=-2)  # over frequency, as p15 (axis=1 of (n, NF, M))
    gain = np.maximum(power - P11.S2, 0) / np.maximum(power, P11.S2)
    return np.stack((obs_f[..., 0, :], (gain * obs_f[..., 0, :]).astype(np.complex64)), axis=-4)


def generate(cell, tracks, workers):
    with Pool(workers) as pool:
        obs, truth = zip(*pool.map(full_band, [(cell, s) for s in tracks], chunksize=1))
    return np.stack(obs), np.stack(truth)


def remapped_rows(torch, cell, device):
    n = P15.acquisition(cell)[-1][CHEB].shape
    return {CHEB: torch.arange(n[0] * n[1], device=device).reshape(n)}


class Data1(P15.Data):
    """p15.Data on the pattern rows only (obs (N, 2, K, R, M))."""
    def __init__(self, cell, obs_f, truth, device):
        super().__init__(cell, (single_band(obs_f), truth), device)
        self.rows = remapped_rows(self.torch, cell, device)


class DataF(P15.Data):
    """Full-band looks stay on the host (N, K, R, NF, M); batches are gathered and moved per call."""
    def __init__(self, cell, obs_f, truth, device):
        import torch
        self.torch, self.device = torch, device
        self.obs = torch.from_numpy(obs_f)
        self.truth = torch.from_numpy(truth).to(device)
        self.rows = remapped_rows(torch, cell, device)
        self.energy = self.truth.abs().square().mean(-1).clamp(min=1e-5)
        self.antenna = ifft(truth, axis=-1, norm="ortho").astype(np.complex128)

    def batch(self, ids, setting, group):
        track, epoch, k, beam = ids
        history, queries, _, _ = group
        rows = history[epoch].cpu()
        t, kk, b = (a.cpu()[:, None] for a in (track, k, beam))
        x = self.obs[t, kk, rows, :, b].to(self.device)  # (B, T, NF)
        y = self.truth[track[:, None], epoch[:, None], queries, k[:, None], beam[:, None]]
        energy = self.energy[track[:, None], epoch[:, None], queries, k[:, None]]
        return x, y, energy


def make_data(name, cell, obs_f, truth, device):
    return (DataF if name == "sangF" else Data1)(cell, obs_f, truth, device)


def best_rate_until(trace, step):
    return max([v["rate"] for v in trace if v["step"] <= step], default=-np.inf)


def train(author, cell, name, trial, setting, train_data, tune_data, folder):
    """p15.fit to BASE_STEPS; extend by EXTEND_STEPS while the best tuning rate rose > PLATEAU_GAIN
    over the last PLATEAU_WINDOW updates, up to MAX_STEPS."""
    stop, trace = BASE_STEPS, P15.fit(author, setting, trial, 0, BASE_STEPS, train_data, tune_data, folder)
    while True:
        gain = best_rate_until(trace, stop) - best_rate_until(trace, stop - PLATEAU_WINDOW)
        unsettled = gain > PLATEAU_GAIN
        print(f"PLATEAU {cell} {name} step={stop} gain_last{PLATEAU_WINDOW}={gain:.4f} unsettled={unsettled}", flush=True)
        if not unsettled or stop >= MAX_STEPS:
            return trace, {"final_step": stop, "last_window_gain": float(gain), "unsettled_at_cap": bool(unsettled)}
        trace = P15.fit(author, setting, trial, stop, stop + EXTEND_STEPS, train_data, tune_data, folder)
        stop += EXTEND_STEPS


def parity(cell, seed):
    """Derived Sang1f inputs and truth equal p15.neural_data on the pattern rows; returns max abs diffs."""
    obs_f, truth = full_band((cell, seed))
    o15, y15 = P15.neural_data(cell, seed)
    rows = P15.acquisition(cell)[-1][CHEB].ravel()
    return {"obs1f_vs_p15": float(abs(single_band(obs_f) - o15[:, :, rows]).max()),
            "truth_vs_p15": float(abs(truth - y15).max())}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_learned(args):
    import torch
    author = SM.load_author_code(args.author)
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    torch.set_num_threads(1)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    if device.type == "cuda":
        torch.cuda.set_per_process_memory_fraction(args.mem_fraction)
    torch.set_float32_matmul_precision("high")
    clock = time.monotonic()
    learn, tune_seeds, test_seeds = seeds(args.cell)
    if args.smoke:
        learn, tune_seeds, test_seeds = [SMOKE_SEEDS[0]], [SMOKE_SEEDS[1]], [SMOKE_SEEDS[2]]
    checks = {f"parity_{s}": parity(args.cell, s) for s in (SMOKE_SEEDS if args.smoke else (learn[0], tune_seeds[0]))}
    ok = all(v <= 2e-6 for c in checks.values() for v in c.values())
    print("PARITY", checks, ok, flush=True)
    if not ok:
        raise AssertionError("Sang1f inputs differ from p15.neural_data")
    sets = {s: generate(args.cell, seeds_, args.workers) for s, seeds_ in
            (("learn", learn), ("tune", tune_seeds))}
    print(f"DATA {args.cell} learn={sets['learn'][0].shape} tune={sets['tune'][0].shape} {time.monotonic()-clock:.0f}s", flush=True)
    out = {}
    trial = 0  # shared: same init seed and identical minibatch stream for both networks (Sol check item 3)
    for name, setting in models(args.cell).items():
        folder = args.work / name
        folder.mkdir(parents=True)
        tr, tu = (make_data(name, args.cell, *sets[s], device) for s in ("learn", "tune"))
        # smoke: one batch through the gather, look-0 equality between the two data paths
        if name == "sangF":
            ids = tr.indices(torch.arange(0, tr.beams, max(1, tr.beams // 64), device=device))
            group = tr.groups(setting.pattern, setting.history)[0]
            xf = tr.batch(ids, setting, group)[0]
            x1 = Data1(args.cell, *sets["learn"], device).batch(ids, replace(setting, wide=False, bands=1), group)[0]
            checks["sangF_look0_equals_sang1f_raw"] = float((xf[..., 0] - x1).abs().max())
            if checks["sangF_look0_equals_sang1f_raw"] > 0:
                raise AssertionError("full-band gather misaligned")
        if args.smoke:
            trace = P15.fit(author, setting, trial, 0, args.smoke_steps, tr, tu, folder)
            budget = {"final_step": args.smoke_steps}
        else:
            trace, budget = train(author, args.cell, name, trial, setting, tr, tu, folder)
        out[name] = {"trial": trial, "folder": str(folder), "setting": asdict(setting), "trace": trace, "budget": budget}
        del tr, tu
        P15.Data.groups.cache_clear()
        if device.type == "cuda":
            torch.cuda.empty_cache()
        print(f"TRAINED {args.cell} {name} {budget} best={max(v['rate'] for v in trace):.4f} {time.monotonic()-clock:.0f}s", flush=True)
    del sets
    test = generate(args.cell, test_seeds, args.workers)
    for name, info in out.items():
        setting = Setting(**info["setting"])
        data = make_data(name, args.cell, *test, device)
        model = make_model(author, setting, device).eval()
        state = Path(info["folder"]) / f"best_{info['trial']:02d}.pt"
        model.load_state_dict(P15.torch_load(torch, state, device))
        best = max(info["trace"], key=lambda v: v["rate"])
        rates, nmse = P15.rate_grid(P15.channel_prediction(model, setting, data), data)
        _, carry = P15.rate_grid(P15.channel_prediction(None, setting, data), data) if name == "sang1f" else (None, None)
        info.update({"best_step": best["step"], "alpha_idx": best["alpha_idx"], "alpha": P15.ALPHAS[best["alpha_idx"]],
                     "tune_rate": best["rate"], "test_rates": rates[:, :, best["alpha_idx"]].tolist(),
                     "test_rate_mean": float(rates[:, :, best["alpha_idx"]].mean()), "test_nmse": nmse,
                     "last_sounding_nmse": carry, "checkpoint_sha256": sha256(state)})
        print(f"TEST {args.cell} {name} rate={info['test_rate_mean']:.4f} nmse={nmse:.4f} step={best['step']}", flush=True)
        del data
    result = {"_argv": sys.argv, "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
              "learn_seeds": learn, "tune_seeds": tune_seeds, "test_seeds": test_seeds,
              "budget": [BASE_STEPS, EXTEND_STEPS, MAX_STEPS, PLATEAU_WINDOW, PLATEAU_GAIN],
              "batch": P15.BATCH, "alphas": P15.ALPHAS, "pattern_ticks": P15.pattern_ticks(CHEB).tolist(),
              "author_commit": P15.UPSTREAM, "torch": torch.__version__, "numpy": np.__version__,
              "gpu": torch.cuda.get_device_name() if device.type == "cuda" else "cpu",
              "sha256": {p.name: sha256(p) for p in (Path(__file__), Path(P15.__file__), Path(SM.__file__), Path(P24.__file__))},
              "author_sha256": {str(p.relative_to(args.author)): sha256(p) for p in sorted(Path(args.author).rglob("*.py"))}},
              "checks": checks, "models": out, "elapsed_seconds": time.monotonic() - clock}
    args.out.write_text(json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n")
    print(f"DONE learned {args.cell} {time.monotonic()-clock:.0f}s", flush=True)


def one_classical(job):
    """P24.one; the BLIND arm reruns ESTn with field24's true-speed Doppler replaced by FD_BLIND."""
    cell, seed, settings = job
    out = P24.one((cell, seed, {a: c for a, c in settings.items() if a != BLIND}))
    if BLIND in settings:
        true_field = P24.field24
        P24.field24 = lambda c, s: true_field(c, s)[:2] + (FD_BLIND,)
        try:
            out[BLIND] = P24.one((cell, seed, {f"{CHEB}:ESTn": settings[BLIND]}))[f"{CHEB}:ESTn"]
        finally:
            P24.field24 = true_field
    return out


def run_classical(args):
    start = time.time()
    _, tune_seeds, test_seeds = seeds(args.cell)
    if args.smoke:
        tune_seeds, test_seeds = [SMOKE_SEEDS[1]], [SMOKE_SEEDS[2]]
    grids = {a: P24.grid(a.split("@")[0]) for a in CLASSICAL_ARMS}
    with Pool(args.procs) as pool:
        rows = pool.map(one_classical, [(args.cell, s, grids) for s in tune_seeds], chunksize=1)
        tuning = {a: np.mean([r[a] for r in rows], axis=(0, 1)) for a in CLASSICAL_ARMS}
        winners = {a: grids[a][int(v.argmax())] for a, v in tuning.items()}
        print("TUNE", args.cell, {a: (winners[a], float(tuning[a].max())) for a in CLASSICAL_ARMS},
              f"{time.time()-start:.0f}s", flush=True)
        rows = pool.map(one_classical, [(args.cell, s, {a: [winners[a]] for a in CLASSICAL_ARMS}) for s in test_seeds], chunksize=1)
    rates = {a: np.asarray([r[a] for r in rows])[:, :, 0] for a in CLASSICAL_ARMS}
    result = {"_argv": sys.argv, "_config": {**{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
              "tune_seeds": tune_seeds, "test_seeds": test_seeds, "arms": CLASSICAL_ARMS, "fd_blind_hz": FD_BLIND,
              "grids": {a: [list(c) for c in g] for a, g in grids.items()}, "numpy": np.__version__,
              "sha256": {p.name: sha256(p) for p in (Path(__file__), Path(P24.__file__))}},
              "winners": {a: list(w) for a, w in winners.items()}, "tuning_rate": {a: float(v.max()) for a, v in tuning.items()},
              "tuning_all": {a: v.tolist() for a, v in tuning.items()},
              "rate_by_track_epoch": {a: v.tolist() for a, v in rates.items()},
              "mean_test_rate": {a: float(v.mean()) for a, v in rates.items()}, "wall_seconds": time.time() - start}
    args.out.write_text(json.dumps(result, indent=1))
    print("DONE classical", args.cell, result["mean_test_rate"], f"{time.time()-start:.0f}s", flush=True)


def clears(r):
    return r["mean"] >= 0.50 and r["ci95"][0] >= 0.25


def readout(args):
    out = {"_argv": sys.argv, "_config": {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}, "cells": {}}
    for cell in P14.SPEEDS:
        tag = cell.split("_")[0]
        c = json.loads((args.dir / f"p25a_classical_{tag}.json").read_text())
        n = json.loads((args.dir / f"p25a_learned_{tag}.json").read_text())
        assert c["_config"]["test_seeds"] == n["_config"]["test_seeds"] == seeds(cell)[2]
        r = {**{a: np.asarray(v) for a, v in c["rate_by_track_epoch"].items()},
             **{m: np.asarray(v["test_rates"]) for m, v in n["models"].items()}}
        boot = np.random.default_rng(P11.BOOTSTRAP_SEED).integers(0, NTEST, (P11.BOOTSTRAPS, NTEST))
        estn, est1n, blind = r[f"{CHEB}:ESTn"], r[f"{CHEB}:EST1n"], r[BLIND]
        d = {"MAIN_ESTnBlind_minus_sangF": P24.paired(blind, r["sangF"], boot),
             "ESTn_minus_sangF": P24.paired(estn, r["sangF"], boot),
             "ESTn_minus_ESTnBlind": P24.paired(estn, blind, boot),
             "ESTn_minus_sang1f": P24.paired(estn, r["sang1f"], boot),
             "EST1n_minus_sang1f": P24.paired(est1n, r["sang1f"], boot),
             "sangF_minus_sang1f": P24.paired(r["sangF"], r["sang1f"], boot),
             "ESTn_minus_EST1n": P24.paired(estn, est1n, boot),
             "sangF_minus_EST1n": P24.paired(r["sangF"], est1n, boot)}
        main = d["MAIN_ESTnBlind_minus_sangF"]
        verdict = (("CLASSICAL_HOLDS" if clears(main) else "NETWORK_MATCHES" if main["ci95"][1] < 0.25 else "BETWEEN")
                   if cell == "v90_track" else "READOUT_ONLY")
        unsettled = {m: v["budget"].get("unsettled_at_cap") for m, v in n["models"].items()}
        out["cells"][cell] = {"readout": d, "verdict": verdict, "unsettled_at_cap": unsettled,
                              "mean_rate": {k: float(v.mean()) for k, v in r.items()},
                              "best_step": {m: v["best_step"] for m, v in n["models"].items()},
                              "final_step": {m: v["budget"]["final_step"] for m, v in n["models"].items()},
                              "checks": n["checks"]}
        print(f"== {cell}  verdict={verdict}  unsettled_at_cap={unsettled}")
        for name, x in d.items():
            print(f"{name}: {x['mean']:+.3f} / {x['median']:+.3f} [{x['ci95'][0]:+.3f}, {x['ci95'][1]:+.3f}] dB")
        print("mean rate (bit/s/Hz):", {k: round(v, 4) for k, v in out["cells"][cell]["mean_rate"].items()})
    (args.dir / "p25a_readout.json").write_text(json.dumps(out, indent=1))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("classical", "learned", "readout"))
    p.add_argument("--cell", choices=P14.SPEEDS)
    p.add_argument("--author", type=Path)
    p.add_argument("--work", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--dir", type=Path)
    p.add_argument("--procs", type=int, default=10)
    p.add_argument("--workers", type=int, default=GEN_WORKERS)
    p.add_argument("--mem-fraction", type=float, default=0.23)
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--smoke-steps", type=int, default=16)
    args = p.parse_args()
    if args.mode == "classical":
        run_classical(args)
    elif args.mode == "learned":
        if args.out.exists() or args.work.exists():
            p.error("fresh --out and --work required")
        run_learned(args)
    else:
        readout(args)


if __name__ == "__main__":
    main()
