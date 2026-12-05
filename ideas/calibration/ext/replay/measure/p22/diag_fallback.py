#!/usr/bin/env python3
"""Diagnostic (Sol's request): fraction of EP edge updates that fall back to the prior in detect_yuan,
and edge counts for the 99.9% truncation vs the full DD graph. Usage: python diag_fallback.py <frames>."""
import sys
import numpy as np
import sim

cfg = dict(lmax_iter=5, iq=10, ic=2, gamma="metropolis", yuan_damp=1.0, yuan_keep=0.999)
stats = {"edges": [], "edges_full": []}
for seed in range(int(sys.argv[1])):
    rng = np.random.default_rng(1000 + seed)
    Hs = [sim.channel_T(rng, 4, 3, 6.0) for _ in range(sim.J)]
    stats["edges"].append(np.mean([len(sim.dd_edges(H, 0.999)[0]) for H in Hs]))
    stats["edges_full"].append(np.mean([len(sim.dd_edges(H, 1.0)[0]) for H in Hs]))
print("mean edges per user: 99.9%", np.mean(stats["edges"]), "full", np.mean(stats["edges_full"]))

# fallback rate: run a copy of sim.py with a counter inserted after the EP positivity test
counts = {"ok": 0, "all": 0}
src = open(sim.__file__).read()
assert "ok = prec > 1e-9" in src
code = src.replace("            ok = prec > 1e-9\n", "            ok = prec > 1e-9\n            _C['ok'] += int(ok.sum()); _C['all'] += ok.size\n")
ns = {"__name__": "sim_diag", "_C": counts}
exec(compile(code, "sim_diag", "exec"), ns)
for snr in (6.0, 8.0):
    counts["ok"] = counts["all"] = 0
    for seed in range(int(sys.argv[1])):
        rng = np.random.default_rng(2000 + seed)
        idx = rng.integers(0, 4, (6, ns["NB"])); s = ns["dd_to_t"](ns["encode"](idx))
        n0 = 1.0 / 10 ** (snr / 10)
        Hs = [ns["channel_T"](rng, 4, 3, 6.0) for _ in range(6)]
        rs = [H @ s + np.sqrt(n0 / 2) * (rng.standard_normal(128) + 1j * rng.standard_normal(128)) for H in Hs]
        ns["detect_yuan"](Hs, rs, n0, 1.0, cfg, "yuan")
    print(f"SNR {snr} dB: fallback fraction {1 - counts['ok'] / counts['all']:.4f} over {counts['all']} edge updates")
