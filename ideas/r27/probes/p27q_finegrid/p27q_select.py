#!/usr/bin/env python3
"""p27q_select: pick the sounding patterns of p27q_finegrid from the pattern alone (no channel, no track).

Runs in about a second on a laptop. Written 2026-12-07 before any p27q track exists; the request
(ideas/r27/requests/p27q_finegrid.md) quotes its output, and p27q_finegrid.py asserts that it still
reproduces the six patterns hard-coded there.

Family F (all on the 0.25 ms tick lattice, period 40 ticks = 10 ms, 4 soundings per period):
    positions (2, 5, a, b) with 20 <= a, a + 4 <= b <= 38, the four positions in four different 0.5 ms slots.
Why this family. (1) The two soundings inside the payload window are at 0.5 ms and 1.25 ms for every member
(as in C10s), so the time of the in-window soundings is not a confounder. (2) The shortest gap is 3 ticks and
it occurs exactly once per period, between positions 2 and 5, for every member; so every member takes the
same branch of the gauge rule as C10s (p25n's alias search and range centring, line for line), with the same
number of shortest-gap pairs. (3) gcd of all gaps is 1 tick: the same fine lattice for all.
C10s = (2, 5, 22, 39) is not in F (b = 39 gives a second shortest gap across the period boundary); D0 and D3
are not in F either, so every member is unseen.

Selection, fixed here: d = freedom(pattern) (copied from p25q_pattern.freedom). q = a zero-fit proxy of how
good the pattern is when the phases are known: the Wiener prediction error of a unit-power process with a
flat Doppler spectrum on +-FD_TRUE at the 20 payload ticks, from the noisy soundings of the last 40 ms that
precede each tick. For each d in (1, 2, 3) take the two members whose q is closest to the median q of the
whole family (ties: smaller (a, b)). Matching q keeps the coherent quality of the three groups close, so a
difference in LOSS is not a difference in how much there is to lose.
"""
import itertools
import json
import sys

import numpy as np

PERIOD, TICK_S, SLOT_TICKS = 40, 0.25e-3, 2
FD_TRUE = 90 / 3.6 * 3.5e9 / 299792458.0        # cell v90_track: 90 km/h at 3.5 GHz (Hz)
SNR_DB, LOOKBACK_TICKS = 10.0, 160               # proxy constants: per-sounding SNR, 40 ms of soundings
PER_D = 2


def freedom(positions, period=PERIOD, periods=4):
    """Copied from ideas/r25/probes/p25q_pattern/p25q_pattern.py (freedom); see its docstring."""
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


def ticks_of(positions):
    t = np.arange(-800, 20)
    return t[np.isin(t % PERIOD, positions)]


def proxy(positions):
    t = ticks_of(positions)
    s2 = 10 ** (-SNR_DB / 10)
    err = []
    for tau in range(1, 21):                      # payload ticks 0.25 ... 5.0 ms after the anchor
        nb = t[(t < tau) & (t >= tau - LOOKBACK_TICKS)] * TICK_S
        R = np.sinc(2 * FD_TRUE * (nb[:, None] - nb[None, :])) + s2 * np.eye(len(nb))
        r = np.sinc(2 * FD_TRUE * (tau * TICK_S - nb))
        err.append(1 - r @ np.linalg.solve(R, r))
    return float(np.mean(err))


def family():
    out = []
    for a, b in itertools.combinations(range(20, 39), 2):
        pos = (2, 5, a, b)
        if b - a < 4:
            continue
        if len({p // SLOT_TICKS for p in pos}) < 4:
            continue
        gaps = np.diff(ticks_of(pos))
        assert gaps.min() == 3 and (gaps == 3).sum() == 21, pos     # one shortest gap per period (20 periods + in-window)
        assert np.gcd.reduce(gaps) == 1
        out.append(pos)
    return out


def select():
    fam = family()
    d = {p: freedom(p) for p in fam}
    q = {p: proxy(p) for p in fam}
    ref = float(np.median(list(q.values())))
    chosen = {}
    for k in (1, 2, 3):
        group = sorted((p for p in fam if d[p] == k), key=lambda p: (abs(q[p] - ref), p))
        chosen[k] = group[:PER_D]
    return fam, d, q, ref, chosen


def main():
    assert freedom((2, 5, 22, 39)) == 1 and freedom((2, 12, 22, 27)) == 0 and freedom((2, 15, 37, 38)) == 3   # C10s, D0, D3
    fam, d, q, ref, chosen = select()
    counts = {k: sum(v == k for v in d.values()) for k in sorted(set(d.values()))}
    print(f"family size {len(fam)}; d histogram {counts}; median proxy q = {10 * np.log10(ref):.2f} dB")
    for k, group in chosen.items():
        for p in group:
            print(f"d = {k}: {p}  q = {10 * np.log10(q[p]):.2f} dB (off median by {10 * np.log10(q[p] / ref):+.3f} dB)")
    print("proxy of the seen patterns, for scale: " + ", ".join(
        f"{n} {10 * np.log10(proxy(p)):.2f} dB" for n, p in (("C10s", (2, 5, 22, 39)), ("D0", (2, 12, 22, 27)), ("D3", (2, 15, 37, 38)))))
    print("SELECTED " + json.dumps({f"F{k}{'ab'[i]}": list(p) for k, group in chosen.items() for i, p in enumerate(group)}))
    if "--all" in sys.argv:
        for p in fam:
            print(p, d[p], f"{10 * np.log10(q[p]):.2f}")


if __name__ == "__main__":
    main()
