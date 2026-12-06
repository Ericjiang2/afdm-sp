You are a hostile reviewer from a different model family. Read-only. Do not edit files, do not run anything longer than a few seconds, do not ssh. Answer in at most 750 words, two numbered lists (A and B), most severe first. Finish within about 6 minutes.

PART A - static check of a probe script before it is sent to a server (about 5 core-hours, so a bug wastes the run or, worse, gives a wrong verdict).
Files:
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p25q_pattern/p25q_pattern.py   (new, written today, never run on real tracks)
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r25/probes/p25n_phase/p25n_phase.py       (the module it imports and rebinds; ran last night)
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r24/probes/p24_cheb_est.py, /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r19/fable/probes/p15_sang_track.py, p14_continuous_track.py, p11_s1_killtest1.py, p10_fair_ages.py (dependencies)
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r25/requests/p25q_pattern.md             (the request: decision table and predictions written before the script; the section at the end describes the implementation)
Check, and for each finding give file:line and the smallest fix:
1. Truth leaks: the true per-sounding phases may be used only by GENIE, as the start of LOO_TRUTHINIT, and in the residual diagnostic. Any other path?
2. field(): does it produce, for a given seed, the same channel as p24.field24 gives the cached C10s track (order of RNG draws; payload truth; units)? Is the noise scale right?
3. bind(): p25n_phase's functions read module globals (CHEB, TICKS, TIMES, PER_EPOCH, PRE, NPRE, POINT) at call time. Is anything still bound to the C10s pattern (default arguments, lru_cache keyed without the pattern, values computed at import such as PRE/NPRE/TICKS inside p25n_phase, p11.stats_setup, p10.patterns)? Does it work inside multiprocessing workers?
4. gauge_fix() and unwrap_range(): are the two changes correct and principled for D0 (2,12,22,27) and D3 (2,15,37,38) with period 40 ticks of 0.25 ms? Can unwrap_range change C10s results? Does either change bias LOSS(D3) - LOSS(D0)?
5. Selection and scoring: are window and regularization selected on tuning tracks only and scored on held-out tracks only? Does readout() implement the request's decision table exactly (TEETH / NO_TEETH / IN_BETWEEN), with the paired difference LOSS(D3) - LOSS(D0) computed per held-out track on the same seeds?
6. Anything that makes the three patterns not comparable (number of soundings, in-window soundings, statistics available to the predictor, phases drawn).

PART B - hostile read of a review draft.
Files:
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r26/review.md      (draft; items marked with a Chinese placeholder for "to be filled" depend on results not yet in, ignore those)
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/r26/criterion.md   (the pre-registered standard, settings, predictions)
- the other runner's committed summary: run  git -C /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation show runner-g:00_Inbox/AFDM-channel-estimation/ideas/r26/g_summary.md
- /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/prompts/round-26.md, /Users/guoyikun/Downloads/share/claode_birain/afdm-funnel-f/00_Inbox/AFDM-channel-estimation/ideas/GATES.md
Find: (1) statements in the filled parts of review.md that the evidence does not support or that contradict criterion.md or g_summary.md (quote the phrase); (2) places where an untested explanation is written as an observation or a verdict; (3) in section 6 (advice for the next round) and section 8 (items for Eric), anything that is a recommendation dressed as a fact, or an option that is missing; (4) numbers that do not match their source. For each: where, what is wrong, smallest text change.
If a part is clean, say so in one line.
