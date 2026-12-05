# Brief: redraft the A-tier gate after a two-paper measurement

## Context
A research "idea funnel" screens physical-layer receiver/transceiver ideas (doubly-dispersive channels, AFDM/OTFS/OFDM, channel estimation, detection, multiple access, high mobility) by link-level Monte Carlo simulation. Every candidate is compared against the strongest published method given the SAME information, tuned (R1), with matched resources and equal iterative feedback (R3), through a pre-registered dev gate (R5). Full rules: GATES.md in this directory (in Chinese).

Two tiers: A = "upper-medium IEEE Transactions paper" (TWC/TCOM/TSP), the main target; S = SOTA or principle level, a bonus. The A column of §4 was set on 12-03 as a policy choice (no calibration data), drafted by an isolated model.

## The check that was just run
Question: do papers that IEEE Transactions venues accepted still clear A when re-measured against a fully equipped rival? Two accepted papers (drawn by lot from 3 eligible candidates whose headline is a dB gain) were reproduced and re-measured at their main figure's target BER, with the paired margin = SNR(rival) - SNR(paper method) at the target, frame-paired bootstrap 95% CI.

| Paper | What it claims | Equipped rival used | Margin at BER 1e-4 | 95% CI |
|---|---|---|---|---|
| P-A: block-wise index modulation for OTFS, IEEE TCOM 2023 | About 2 dB over random index-modulated OTFS at equal spectral efficiency; nearly 2 dB over plain OTFS (unequal SE) | Random index-modulated OTFS, same SE, equal frame energy, its pattern constraint fed into the same message-passing detector with the same iterations; damping tuned | +0.34 dB | [+0.16, +0.55] |
| P-B: OTFS-SCMA downlink with inter-user cooperation, IEEE TWC 2023 | About 5 dB over its own cooperative baseline at BER 1e-4 (reproduced) | The same group's earlier cooperative detector for OFDM-SCMA (TWC 2018) moved to OTFS: same inter-user links, neighbour sets, consensus rounds and detection iterations; damping tuned | -0.03 dB | [-0.11, +0.07] |

Facts that bear on how much weight these two numbers carry:
- Reproduction: each paper's method reproduced within 0.5 dB of its published curve (P-A about +0.2 dB, P-B about +0.4 dB short). Crediting that whole shortfall to the paper method gives margins of about +0.54 and +0.37 dB.
- P-B's stated contribution is the system (OTFS-SCMA downlink with cooperation); its main gain is matched by the group's earlier method transplanted to the new waveform. P-A's margin is small but its CI excludes 0.
- Rival tables were reviewed by a model from another family, which removed items it judged over-equipped (rivals given information or resources the paper method lacked). The measurement was not blind: the person measuring knew which papers were accepted and expected small margins. Scripts and per-frame data are kept for recomputation; no independent re-measurement was done.
- Not run: cross-waveform rivals (report-only in GATES), a module-attribution check, some sensitivity checks.
- Sample: 2 papers, both OTFS detection / multiple access, both dB-gain papers. A separate paper-level replay of 14 accepted papers (from text only) found that none reported a comparison against an equipped rival, so their margins are unknown from the papers.
- Pre-registered reading for this outcome (both papers below A): "accepted papers do not clear A against equipped rivals, so A is set above the venues' actual level; whether to keep or change the gate is the decision-maker's call, and any new numbers are drafted by an isolated model." That is you.

You are deliberately isolated from the funnel's own results (no idea cards or their readings), so that the thresholds are not fitted to results already seen.

## Task
1. Recommend first: keep the performance (SNR) row as it is, lower it, or restructure how A is judged for dB-gain work. Give the reason in a few plain sentences, including how much two data points of this kind can justify.
2. If you change the SNR row, give new A values as point threshold / paired 95% CI lower-bound floor, strictly easier than S. Account for Monte Carlo resolvability: §4 requires the CI half-width to be at most 25% of the threshold distance, so state roughly what CI half-width your values demand and whether that is affordable at link level (as a reference, about 4000 paired frames of 384 bits gave a 0.09 dB half-width at BER 1e-4 in P-B's setting, and 24000 frames gave 0.19 dB in P-A's).
3. Say whether any other §4 row should move as a consequence, and why (none of them was measured).
4. If you restructure (for example, a different criterion for papers whose contribution is a new system rather than a margin), state it as a gate that can be checked with the funnel's simulations, and explain how it avoids admitting "same method, new setting" ideas that a Transactions referee would reject.
5. State what forward evidence would show your draft wrong, and the decision rule.
6. List your main uncertainties and the one assumption that, if wrong, would most change your recommendation. Mark anything recalled from memory as "unverified" with your confidence.

## Constraints
- Read only GATES.md and this BRIEF.md. Do not read any other files on this machine; in particular, do not open anything under a directory named `ideas/`, `.trellis/` or `research-assets/`. This isolation is the point of the exercise.
- Do not modify any file.
- Output Markdown, at most about 1.5 pages: recommendation and any new values first, then the reasoning, the validation plan and the uncertainties. Write in plain English.
