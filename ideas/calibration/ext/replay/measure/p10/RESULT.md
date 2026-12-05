# Pool 10 — measurement result (2026-12-05)

Paper: Qian et al., block-wise IM for high-mobility OTFS, IEEE TCOM 2023. Procedure: [PREREG.md](PREREG.md)
(committed b9f849172 before any development data), development selection [DEV.md](DEV.md) (d0b9e1490, committed
before the formal run), reproduction [REPRO.md](REPRO.md), rival review [RIVALS.md](RIVALS.md) and Sol's answer.

## Observation

- Reproduction anchors within 0.5 dB at the paper's mid-range points (conventional OTFS +0.4 dB @ 6 dB, DeIM
  +0.2 dB @ 9 dB); above 1e-3 the paper's curves fall faster than ours.
- Best equipped rival (development seed): random IM-OTFS, 2 of 16 bins, QPSK, balanced 64-pattern set, equal
  frame energy, count-constraint prior in the same MP, damping 0.85. Paper method at damping 0.7.
- Formal run, holdout seeds 505 (13000 frames) and 506 (11000 frames, the pre-registered extension), SNR 11/12/13 dB:

| | SNR at BER 1e-4 |
|---|---|
| DeIM-OTFS (paper method) | 11.64 dB |
| Random IM-OTFS, equipped | 11.98 dB |
| **Margin** | **+0.34 dB, paired 95% CI [+0.16, +0.55]**, half-width 0.19 dB (target 0.1875; one extension allowed, then report) |

  Files: `out/formal*.json` (per-frame errors), `out/formal_margin.json`. Recompute:
  `python margin.py out/formal_deim.json out/formal_rival.json out/formal_ext_deim.json out/formal_ext_rival.json --a deim_qpsk_k1 --b randim_bal_count --target 1e-4 --n_boot 2000 --seed 0`.
- Context, not part of the verdict: the paper reports about 2 dB over random IM-OTFS at equal SE (its Fig. 3) and
  nearly 2 dB over conventional OTFS (unequal SE; we measure 3.5 dB at 1e-4). Partial-loading steelmen were worse
  than both IM schemes in development (BER about 2x DeIM at 12 dB). The over-equipped reference (exact 64-pattern
  prior) was at least as good as DeIM in development (7.2–7.7e-5 vs 8.2e-5).

## Verdict (pre-registered, GATES §4 A column)

Point +0.34 dB < +0.75 dB -> **余量没了**.

## Untested explanations

- (H) Most of the published gain over random IM-OTFS came from resources and detector feedback the rival did not
  get: equal frame energy and a pattern-aware prior with the same feedback remove it. The margin left (+0.34 dB,
  CI excludes 0) is real but small.
- (M) Our detector for the paper method is exact over the 4 patterns, so it is if anything stronger than the
  paper's MLJSAPD; this biases toward a larger margin, not a smaller one.
- (M) The margin is read at 1e-4, where our curves are steeper-than-paper mismatched; a different delay profile
  could move it, but both schemes share the channel.

## Limitations and deviations

- Measured in-session by Claude (not blind, one model family); rival table reviewed by Sol, over-equipped item
  removed as required.
- Cross-waveform rivals (CP-OFDM, OFDM-IM) not run; Sol's R4 attribution check not run.
- Compute: about 7.3 core-hours on the local machine (reproduction, scans) before Eric asked (12-05) to stop
  heavy local runs, then about 3.4 on deinlab (development 0.8, formal 2.5 within its 5 core-hour cap). Total
  about 10.7 against the 10 core-hour budget.
- A test run for pool 22 overlapped with this development run for about one minute, briefly exceeding the
  20-core limit on deinlab.
