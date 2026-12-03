# Brief: draft the A-tier sizes for GATES.md §4

## Context
A research "idea funnel" screens physical-layer receiver/transceiver ideas (doubly-dispersive channels, AFDM/OTFS/OFDM, channel estimation, detection, MIMO, high mobility) by link-level Monte Carlo simulation. Every candidate is compared against the strongest published method given the SAME information, tuned (R1), with matched resources and equal iterative feedback (R3), on a channel with a 3GPP/literature source (R2), through a pre-registered dev gate (R5). Full rules: GATES.md in this directory (in Chinese).

Two tiers: A = "upper-medium IEEE Transactions paper" (TWC/TCOM/TSP), the main target. S = SOTA or principle level, a bonus; its column is already set. The A column is empty ("待校准").

Two calibration attempts failed, so A must now be set as a policy choice:
1. The decision-maker could not judge specialist abstracts, so blind "would I co-author this" labels were not informative.
2. A citation-stratified sample of 30 TWC/TCOM/TSP papers (2022–2023, top vs bottom citation-rate tercile) showed that the funnel's novelty/mechanism readout does not separate high- from low-cited papers (AUC ≈ 0.5 once papers the rater already knew were removed). Citations there seem to track topic heat, not mechanism or fair comparison. Abstracts almost never report gains against a fully tuned same-information rival, so papers' self-reported gains cannot set the size either.

You are deliberately isolated from the funnel's own results, so that the thresholds are not fitted to results already seen.

## Task
1. Propose A-column values for the five ledger rows in §4: performance (SNR gap at target FER), error-floor ratio, detection rate at equal false alarm, classical compute speed-up, and neural amortized compute. Give each as a point threshold / paired 95% CI lower-bound floor, in the same form as the S column. Every A value must be strictly easier than S.
2. For the three legacy rows marked ‡ (cross-layer inversion; overhead/hardware/prior removal; tight bounds), say whether to keep, adjust or drop each candidate value as the A criterion, and why.
3. For each number, give 2–3 sentences of first-principles reasoning:
   - what gain is practically meaningful at link level;
   - what a fully tuned same-information rival implies: a gain against such a rival is worth more than a typical paper's gain against its own baseline, so A may sit below typical claimed gains;
   - what Monte Carlo noise can reliably resolve;
   - any convention from the literature or 3GPP link-level evaluation practice you rely on. Mark anything recalled from memory as "unverified" and give your confidence.
4. Propose a falsifiable forward-validation plan: after the first N ideas pass A, what external check (for example, a domain expert or an external reviewer judging "worth writing as a Trans paper") would show that A is too low or too high, and what the decision rule is.
5. List your main uncertainties and the one assumption that, if wrong, would most change your numbers.

## Constraints
- Read only GATES.md and this BRIEF.md. Do not read any other files on this machine; in particular, do not open anything under a directory named `ideas/`, `.trellis/` or `research-assets/`. This isolation is the point of the exercise.
- Do not modify any file.
- Output Markdown, at most about 1.5 pages: a table of A values first, then the per-row reasoning, the validation plan, and the uncertainties. Write the reasoning in plain English.
