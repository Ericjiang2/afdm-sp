# Pool 22 — measurement result (2026-12-05)

Paper: Wen, Yuan, Liu, Li, OTFS-SCMA downlink NOMA for high mobility, IEEE TWC 2023. Procedure:
[PREREG.md](PREREG.md) (committed 5e063b4c3 before any development data), development selection [DEV.md](DEV.md)
(2745f6551, committed before the formal run), reproduction [REPRO.md](REPRO.md), rival table [RIVALS.md](RIVALS.md)
and Sol's two reviews (`sol_rivals_*`, `sol_adapt_*`).

## Observation

- Reproduction anchors within 0.5 dB: Sche. 1 (paper method) +0.4 dB at 6e-5, Sche. 2 (paper's own baseline)
  +0.4 dB at 3.5e-3; our curves are on the per-resource SNR axis because the paper does not define Eb/N0.
- Best equipped rival (development seed): adaptation of Yuan et al. TWC 2018 (ref. [19], same group, OFDM-SCMA):
  Gaussian BP-EP on the DD channel graph, SCMA MPA, in-loop belief consensus on measurement messages, own message
  removed at its consensus weight, damping 0.7. Same inter-user links, neighbour sets, consensus rounds (10) and
  detection iterations (5) as the paper method.
- Formal run, holdout seed 41, 4000 frames, one invocation (shared channels and noise), 7 / 8 / 9 dB:

| | 7 dB | 8 dB | 9 dB | SNR at BER 1e-4 |
|---|---|---|---|---|
| Sche. 1, `joint` (paper method) | 6.07e-4 | 1.38e-4 | 1.95e-5 | 8.16 dB |
| `yuan` adaptation, equipped | 5.49e-4 | 1.27e-4 | 2.15e-5 | 8.13 dB |
| **Margin** | | | | **-0.03 dB, paired 95% CI [-0.11, +0.07]**, half-width 0.09 dB (target 0.1875; no extension needed) |

  Files: `out/formal.json` (per-frame errors), `out/formal_margin.json`, `out/formal.log`. Recompute:
  `python ../p10/margin.py out/formal.json --a joint --b yuan --target 1e-4 --n_boot 2000 --seed 0`.
- Context, not part of the verdict: the paper's headline (about 5 dB over its own Sche. 2 at 1e-4) also appears in
  ours. On the development seed the fusion rival `fuse3` was 0.41 dB behind the paper method and `fuse4` (no
  feedback after fusion) did not reach 1e-4 on the grid.

## Verdict (pre-registered, GATES §4 A column)

Point -0.03 dB < +0.75 dB -> **余量没了**.

## Untested explanations

- (H) The paper's gain over its own baseline comes from cooperating inside the detection loop instead of after it.
  The group's earlier OFDM method already does that; moved to OTFS with the same budget it matches Sche. 1. The
  paper's contribution is the new system (OTFS-SCMA downlink with cooperation), not a margin over an equipped rival.
- (M) Our Sche. 1 reproduces 0.4 dB short of the paper's. If that shortfall is ours and not shared by the rival,
  the true margin could be up to about +0.4 dB; still below +0.75.
- (L) The rival is a simplified adaptation without [19]'s convergence-guaranteed update; a faithful version could
  only make the rival stronger, i.e. the margin smaller.

## Limitations and deviations

- Measured in-session by Claude (not blind, one model family). Over-equipping check by Sol: two fusion variants
  removed, own-message double counting fixed, `fuse4` dropped from the formal candidates.
- Not run although Sol asked for them: the original OFDM-SCMA method of [19] (cross-waveform, report-only in
  GATES), the Metropolis vs max-degree weight sensitivity for the rivals, and the scalar vs per-element variance
  comparison for the fusion rivals. The weight check was run for the paper's curves during reproduction:
  Sche. 1 is about 2 dB worse with max-degree weights (`out/gam_*.json`), Sche. 2 at Ic = 10 is identical under
  both (`out/repro_sep_ic10_{maxdeg,metropolis}.json`, old mode name `separate`).
- Development deviation: the full-graph `yuan` run first diverged on a zero-gain edge; fixed before the formal run
  (see DEV.md). The formal rival uses keep 0.999, which never reached that code path.
- Compute: about 3.2 core-hours locally before Eric's 12-05 instruction, 4.6 on deinlab for reproduction and
  tests, 2.1 for development, 1.5 for the formal run (within its 5 core-hour cap). Total about 11.4 against the
  10 core-hour budget.
