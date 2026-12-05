# Pool 10 — pre-registration (2026-12-05; committed before the development run)

Protocol: [../../MEASURE_PROTOCOL.md](../../MEASURE_PROTOCOL.md) (including its deviation section).
Rival table and review: [RIVALS.md](RIVALS.md), [sol_rivals_prompt.md](sol_rivals_prompt.md), [sol_rivals_answer.md](sol_rivals_answer.md).
Code: `sim.py`, `margin.py` in this directory at the commit that adds this file.

## Changes after Sol's review (applied before any run below)

- R-a's exact sum-product over 64 patterns is flagged OVER-EQUIPPED on compute (the paper method enumerates 4).
  Per protocol it leaves the main comparison and is reported only as a reference (`randim_qpsk_2of16`).
  R-a in the main comparison uses a count constraint ("exactly 2 of 16 active", leave-one-out DP over 16 bins;
  `randim_*_count`), i.e. the same kind of constraint node as the paper's MLJSAPD layer 3, with compute of the
  same order as the paper method. Two pattern sets: lexicographic first 64 (`lex`) and balanced (`bal`, each
  position in 8 patterns).
- R-c gets a concentrated layout (`fixed_qpsk_5conc`) besides the spread one.
- Final legal-pattern decisions now use the observation-only likelihoods for every pattern scheme (the earlier
  code fed back the pattern prior into the decision, double-counting it). This also changes the paper method's
  decision rule relative to the reproduction run; the development run reports DeIM at 12 dB for comparison with
  the reproduction value 8.7e-5.
- Not run: CP-OFDM and OFDM-IM (Sol's ADD). GATES makes cross-waveform comparisons report-only (not part of the
  A decision); dropped for budget, recorded as a limitation.
- Not run: Sol's suggested R4 single-factor check on DeIM (attribution, not margin).

## Fixed setting (same as reproduction)

4 paths, delays i.i.d. uniform on [0, 4] Ts, equal mean power, RC beta 0.4, 300 km/h, fc 4 GHz, M=64, N=16,
15 kHz, perfect CSI, MP 10 iterations, rho 0.1, channel truncation keep=0.995 / zmax=256, equal total frame
energy (`--norm equal_frame`). Spectral efficiency 0.625 bps/Hz for every scheme below.

## Stage 1 — development (seed 404, 2000 frames, SNR 12 dB)

- Paper method: `deim_qpsk_k1`.
- Rivals: `randim_lex_count`, `randim_bal_count`, `fixed_bpsk_rows01+2`, `fixed_bpsk_spread10`,
  `fixed_qpsk_5of16`, `fixed_qpsk_5conc`. Reference only: `randim_qpsk_2of16`.
- Damping grid {0.4, 0.7} for every scheme, the paper method included. If a scheme's best damping is on a grid
  edge, run that scheme once more at the next value outward (0.25 or 0.85), same seed and frames.
- Selection: each scheme's damping = lowest BER at 12 dB. Best rival = the rival configuration (excluding the
  reference) with the lowest BER at 12 dB.

## Stage 2 — formal run (holdout seed 505)

- Schemes: paper method and best rival, each at its selected damping (separate invocations with the same seed
  share channel and noise draws; per-frame errors are paired by frame index).
- SNR grid {11, 12, 13} dB. If the pooled BER of either scheme does not bracket 1e-4, add one grid point on the
  needed side with the same seed and frames.
- Frames: 13000 (pilot half-width 0.39 dB at 3000 frames). If the CI half-width exceeds 0.1875 dB, extend once
  with seed 506 and the number of frames predicted to reach it (cap: 13000 more), then report whatever results.
- Readout: `margin.py --a deim_qpsk_k1 --b <best rival> --target 1e-4 --n_boot 2000 --seed 0`:
  margin = SNR_rival(1e-4) - SNR_DeIM(1e-4), log-BER interpolation, paired frame bootstrap, percentile 95% CI.
- Verdict (GATES §4 A column): point >= +0.75 dB and CI lower bound >= +0.50 dB -> "余量在"; otherwise
  "余量没了".
- Also reported, not part of the verdict: margins against the other rivals and the reference from stage 1;
  conventional OTFS from the reproduction run.

## Budget

Reproduction and delay scans used about 7.3 core-hours on the local machine. Stage 1 is expected to cost about
1.5 and stage 2 about 3.7 core-hours, so the paper total will exceed the protocol's 10 core-hours by about 2.5;
the formal run stays under its 5 core-hour cap. Recorded as a deviation.
