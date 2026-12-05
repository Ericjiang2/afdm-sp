# Pool 22 — pre-registration (2026-12-05; committed before the development run)

Protocol: [../../MEASURE_PROTOCOL.md](../../MEASURE_PROTOCOL.md) with its deviation section. Reproduction:
[REPRO.md](REPRO.md). Rival table [RIVALS.md](RIVALS.md) and two Sol reviews (`sol_rivals_*`, `sol_adapt_*`).
Code: `sim.py` here and `../p10/margin.py`, at the commit that adds this file. All runs on deinlab.

## Rivals after the two reviews

- Paper method: `joint` (Sche. 1, Metropolis weights, 2 consensus rounds per cross-domain iteration).
- `yuan`: adaptation of Yuan et al. TWC 2018 (ref. [19]; no author code): Gaussian BP-EP on the DD channel graph,
  SCMA MPA, belief consensus on measurement messages inside each of the 5 iterations (2 rounds each); the
  user's own edge message is removed at its consensus weight (1.5 after 2 rounds) per Sol's second review.
  This is a simplified adaptation (no convergence-guaranteed update of [19] §IV).
- `fuse3`: local cross-domain detection in iterations 1–3, DD-domain fusion of MPA inputs in iterations 4–5
  (5 + 5 rounds), own message removed at its fused weight in the feedback.
- Dropped as over-equipped (first review): fuse-then-decode with an extra MPA after 5 iterations, and the version
  with 2 extra local iterations. Dropped from formal candidates (second review): `fuse4` (no feedback after the
  fusion), kept as reference. Not rivals (no inter-user links): two-stage detector [21], single-layer detector.
- Not run: OFDM MIMO-SCMA of [19] (cross-waveform, report-only in GATES); Sol's suggested comparison of scalar vs
  per-element variance for the fusion rivals.
- Diagnostic (`diag_fallback.py`, 20 frames): the yuan EP fallback rate is 0 at 6 and 8 dB; 2375 edges per user
  kept at 99.9% vs 7004 in the full graph.

## Fixed setting

As in REPRO.md: P = 4, delays {0..3}, Doppler index uniform on [-6, 6], codebook [31], Lmax = 5 cross-domain or
BP-EP iterations, 10 MPA iterations, perfect CSI and inter-user links, axis = SNR per resource
(`--noise_def re`), Metropolis weights.

## Stage 1 — development (seed 31, 1000 frames, grid 7 / 8 / 9 dB)

- Run: `joint`, `fuse3`, `fuse4` (reference), `yuan` at damping 1.0 and 0.7 with keep 0.999, and `yuan` at
  damping 1.0 with the full graph (keep 1.0). If the better yuan damping is 0.7 (edge), add 0.5 once.
- For each candidate (`fuse3` and the `yuan` configurations), SNR at BER 1e-4 by log-BER interpolation
  (`margin.py --a joint --b <candidate>`). Best rival = lowest SNR at 1e-4. If none brackets 1e-4 on the grid,
  add 10 dB (or 6 dB) once.

## Stage 2 — formal (holdout seed 41)

- Modes: `joint` and the best rival, one invocation (shared channels and noise), grid 7 / 8 / 9 dB (one extra point
  on the needed side if 1e-4 is not bracketed), 4000 frames.
- If the CI half-width exceeds 0.1875 dB, extend once with seed 42 and the predicted number of frames (cap 8000).
- Readout: `margin.py <files> --a joint --b <rival> --target 1e-4 --n_boot 2000 --seed 0`.
- Verdict (GATES §4 A column): point >= +0.75 dB and CI lower bound >= +0.50 dB -> "余量在"; otherwise "余量没了".
- Reported, not part of the verdict: margins to the other candidates on the dev seed, to `fuse4`, and to the
  paper's own Sche. 2 from the reproduction run.

## Budget

So far about 3.2 core-hours locally (before Eric's 12-05 instruction) and 4.6 on deinlab. Stage 1 about 1.9,
stage 2 about 3; total about 12.7 against the 10 core-hour budget, formal run within its 5 core-hour cap.
