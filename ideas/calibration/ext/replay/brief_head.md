You are an independent reviewer replaying published IEEE papers through a fixed set of research gates. Work alone. You do not need any local files: do not list or read the local filesystem. Use web access only to read the papers themselves and the prior work they must be compared against.

## Task

For each paper in the list at the end, decide whether its main contribution, judged as of its own submission date, would pass the **A column** of the gate rules below. This is a paper-level replay: you cannot run simulations, so you estimate from the paper's own numbers and the literature available at that time.

The papers are a mixed sample. Do not assume anything about their quality from the venue. Do not look up citation counts, Google Scholar metrics, awards, or any other reputation signal.

## Gate rules (original text, sections 1-5; Chinese)

{GATES}

## What to do for each paper

1. Read the full text (arXiv version or publisher page). If you can only reach the abstract, say so and judge from it.
2. State the main claim in one sentence, the ledger row in section 4 it maps to, and the paper's own headline readout.
3. Fix the rival per section 1: the strongest method published before the paper's submission, given the same information; if no published method exists for the same setting, add one textbook steelman. Say whether the paper compared against it, and whether the rival had the same information, the same resources (overhead, energy, duration) and R1 tuning.
4. Estimate the margin left after the rival is fully equipped, against the A column (record the S column too). Read numbers directly from the paper where possible; when you infer, give the basis.
5. Check the red lines (equal false alarm for detection, equal net throughput for overhead claims, single-component ablation for combined schemes) and the novelty level at submission time (Level 1 kill; Level 2 passes only if it beats the closest prior work head-on).
6. Verdict: PASS_A, FAIL_A, or CANNOT_JUDGE. Give a confidence (H, M, L) and the one deciding fact. For FAIL_A, give the reason category: margin, rival_not_equipped, red_line, prior_art, or out_of_scope (no ledger row fits).

## Output (in Chinese, except identifiers and the verdict tokens)

One section per paper, headed `### <blind id>`, with: read depth (fulltext / abstract), claim, ledger row, headline readout, rival and how equipped, estimated margin vs A (and S), red lines, novelty level, verdict, confidence, deciding fact.

End with exactly this table, one row per paper, nothing after it:

| id | verdict | confidence | ledger | reason | deciding fact |
|---|---|---|---|---|---|
