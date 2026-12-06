You are doing a <=3 minute static pre-run check of three diagnostic probes. Read-only. Do not run anything heavy.

Files (relative to the current directory):
- requests: ideas/r25/requests/p25b_mix.md, ideas/r25/requests/p25d_long.md, ideas/r25/requests/p25g_hist.md
- scripts: ideas/r25/probes/p25b_mix/p25b_mix.py, ideas/r25/probes/p25b_mix/run.sh, ideas/r25/probes/p25d_long/p25d_long.py (serves p25d and p25g)
- reused by import: ideas/r25/probes/p25a_fullband_sang/p25a_fullband_sang.py (generate, Data1, DataF, predict, WINNER, seeds), ideas/r19/fable/probes/p15_sang_track.py (Data, fit, validation, channel_prediction, rate_grid), ideas/r19/fable/probes/p15_sang_model.py.

Smoke already passed on deinlab (seeds 8171/8172). The executor changed one line: p25d_long.py --arms is no longer argparse-required (readout has no --arms); train still requires it.

Check, citing file:line for each finding:
1. Truth leakage / seed use: do any training, tuning-selection or checkpoint-selection paths touch test seeds (45850-45897 or 65000+/66000+)? Are the train (46100-46195) and tune (45700-45723) blocks the ones the requests name? Does the chunked cache (run_data/load) ever mix tracks or silently accept a partial tuning set?
2. Ablations in p25b predict(): zero / shuffle applied after the band scale and only to looks 1..NF-1; look 0 untouched; shuffle gives another beam's looks (roll over batch dim); the override equals p25a.predict when mode is none. Any way ABLATE["mode"] leaks across arms?
3. Arm matching: all arms same trial seed (0), same step count, same minibatch stream, same evaluation; sang1f_raw vs sang1f differs only in wide; w192 only in width. In p25d: learning-rate change between segments actually takes effect (p15.fit reloads opt state from last_00.pt), and the decay vs const arms are otherwise identical. Note: p15.fit reseeds its minibatch RNG with 39711+trial+start for each segment.
4. Readouts: tail = mean of the last 3 checkpoints; contrasts signs match the request tables; p25d window()/marks and the p25g contrasts at 2100/4200 match the request definitions; gradient-norm recorder in p25b counts the norm before clipping and is reset per arm.
5. Does each implementation match its request? List any mismatch, including resource caps / timeouts in run.sh.

Answer in English, as a short numbered list: OK / PROBLEM (with fix) per item. Be concrete; no general advice.
