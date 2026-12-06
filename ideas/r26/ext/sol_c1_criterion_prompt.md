You are a hostile reviewer from a different model family. Read-only task. Do not edit files. Answer in at most 650 words, numbered findings, most severe first. Finish within about 6 minutes; do not browse the web unless a citation looks fabricated.

Files (absolute paths, read them):
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r26/criterion.md   (the document under review, written 45 minutes into a 3-hour round, no program was run)
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/dropped.md         (evidence; the document cites its rows as Lnn = line number)
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/prompts/round-26.md (the draft standard and the definition of a "hit")
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/GATES.md            (thresholds table, section 4)
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r25/h_summary.md, /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r25/g_summary.md, /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r25/k_summary.md (last night's teardown results)

Context: a research-idea funnel in wireless PHY. Last night 19 teardown probes (genie upper bound vs fully equipped textbook baseline with tuned parameters and iterative soft feedback) all closed within 1 dB. criterion.md (a) criticises a draft standard of where a margin might exist, (b) states a tick-box standard (X1-X7 dead zones, L1-L5 all needed), (c) assigns six settings to two other runners with frozen hit thresholds and the author's hit probabilities.

Find errors. Specifically:
1. Row citations: spot-check at least 12 of the Lnn citations in sections 1-2 against dropped.md. List every one where the row does not say what the document claims (quote the row's key phrase).
2. Logic of the standard: is any dead zone drawn wrongly, is any of L1-L5 not checkable before running, is something in dropped.md or the summaries that contradicts "only the h05 mechanism ticks all five"?
3. The six settings (K1-K3, G1-G3): is any already negated by a dropped.md row (so the runner would skip it)? Is any threshold or the definition of the third line C ambiguous enough that two runners would compute different verdicts? Is the upper-bound arm U wrong for the ledger (GATES section 4 row "开销 / 硬件 / 去先验")? Does any threshold deviate from round-26.md's hit definition (2x the A size)?
4. Physics sanity for K1-K3 and G1-G2: any parameter choice that makes the outcome trivially predetermined (e.g. effect below thermal noise, or state acting as a common factor) in a way the author did not state.
5. The probabilities and the overall prediction (most likely 1 hit): any internal inconsistency.

For each finding give: where (section / setting), what is wrong, and the smallest text change that fixes it. Mark each finding as BLOCKING (a runner would compute a wrong or ambiguous verdict) or NOTE. Thresholds and the choice of settings are frozen: propose clarifications, not new settings. If you find nothing wrong in a category, say so in one line.
