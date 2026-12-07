#!/usr/bin/env python3
"""Laptop toy (a few seconds, two synthetic users, no scored track): is a per-sounding phase reference taken
from the strongest (tap, beam) element a serious rival to SYNC_LOO? Prints the gauge-invariant prediction
error at the payload instants for GENIE, SYNC_LOO and REFGAUGE on a d = 1 and a d = 4 pattern.
Synthetic users as in p25n_phase.selftest (20 clusters x 20 rays, common delay per cluster)."""
import sys, time
import numpy as np
import p27r_repair as R
F, Q, N, P11 = R.F, R.Q, R.N, R.P11
KT = 2
P11.K = KT                                     # predict_est loops over its module K; two users keep this short

def users(rng, times):
    off = np.array([0.0447, 0.1413, 0.2492, 0.3715, 0.5129, 0.6797, 0.8844, 1.1481, 1.5195, 2.1551]); ray = np.r_[off, -off]
    ncl, fd = 20, 90 / 3.6 * P11.P.FC / P11.P.C0
    out = []
    for _ in range(KT):
        p = 10 ** (-rng.normal(0, 3.0, ncl) / 10) * np.exp(-rng.exponential(1.0, ncl)); p /= p.sum()
        amp = np.sqrt(np.repeat(p, 20) / 20) * np.exp(2j * np.pi * rng.uniform(size=ncl * 20))
        th = np.repeat(rng.uniform(-1, 1) + rng.normal(0, np.deg2rad(20), ncl), 20) + np.tile(np.deg2rad(2 * ray), ncl)
        psi = np.repeat(rng.uniform(0, 2 * np.pi, ncl), 20) + np.concatenate([np.deg2rad(15 * ray)[rng.permutation(20)] for _ in range(ncl)])
        ant = np.exp(1j * np.pi * np.outer(np.sin(th), np.arange(N.M)))                       # (rays, M) antenna domain
        delay = np.exp(-2j * np.pi * np.outer(np.repeat(rng.exponential(300e-9, ncl), 20), 1.5e6 * np.arange(N.NF)))
        rot = lambda t: amp[:, None] * np.exp(2j * np.pi * np.outer(fd * np.cos(psi), t))     # (rays, T)
        g = (delay[:, :, None] * np.fft.fft(ant, axis=1, norm="ortho")[:, None, :]).reshape(len(amp), -1)
        clean = (rot(times).T @ g).reshape(-1, N.NF, N.M)                                     # angle-frequency soundings
        truth = rot(P11.PAY).T @ ant                                                          # (NPAY, M) antenna domain, frequency 0
        out.append((clean, truth))
    return out

refgauge = F.refgauge                         # the function the probe uses

def err_db(pred, truth):                       # gauge-invariant: 1 - |<p, h>|^2 / (|p|^2 |h|^2), mean over payload instants
    best = []
    for dom in (pred, np.fft.ifft(pred, axis=-1, norm="ortho"), np.fft.fft(pred, axis=-1, norm="ortho")):
        c = abs((dom.conj() * truth).sum(-1)) ** 2 / ((abs(dom) ** 2).sum(-1) * (abs(truth) ** 2).sum(-1))
        best.append(np.mean(1 - c))
    return 10 * np.log10(min(best)), int(np.argmin(best))

if __name__ == "__main__":
    clock = time.time()
    for name in sys.argv[1:] or ["F1a", "R21"]:
        R.bind(name) if name in R.VARIANTS else Q.bind(name)
        rng = np.random.default_rng(8191)
        us = users(rng, N.TIMES)
        seen, theta = [], []
        for clean, _ in us:
            noise = np.sqrt(N.S2 / 2) * (rng.standard_normal(clean.shape) + 1j * rng.standard_normal(clean.shape))
            th = rng.uniform(0, 2 * np.pi, N.PER_EPOCH)
            seen.append((clean + noise) * np.exp(1j * th)[:, None, None]); theta.append(th)
        arms = {"GENIE": theta, "SYNC_LOO": [N.align_user(s, t, ("SYNC_LOO",))["SYNC_LOO"] for s, t in zip(seen, theta)]}
        arms["REFGAUGE"] = []
        for s in seen:
            x = N.elements(s)
            arms["REFGAUGE"].append(refgauge(x, (abs(x[N.PRE]) ** 2).mean(0)))
        line = []
        for a, ths in arms.items():
            aligned = np.stack([s * np.exp(-1j * t)[:, None, None] for s, t in zip(seen, ths)])
            pred = P11.predict_est(name, aligned, N.FD, "EST", {(40, 1.0): None}, None)[(40, 1.0)][0]   # (NPAY, K, M)
            e = [err_db(pred[:, k], us[k][1]) for k in range(KT)]
            line.append(f"{a} {np.mean([v[0] for v in e]):+.2f} dB (dom {e[0][1]})")
        print(f"{name} (d = {Q.FREEDOM[name]}): prediction error at the payload instants: " + "; ".join(line))
    print(f"{time.time() - clock:.1f} s")
