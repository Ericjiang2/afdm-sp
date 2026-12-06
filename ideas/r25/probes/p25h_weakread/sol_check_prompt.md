You are doing a <=3 minute static pre-run check of a readout probe. Read-only. Do not run anything heavy.

Files (relative to the current directory):
- request: ideas/r25/requests/p25h_weakread.md
- new script: ideas/r25/probes/p25h_weakread/p25h_weakread.py (executor-written; adds modes on top of p25c_ad by import)
- reused: ideas/r25/probes/p25c_ad/p25c_ad.py (full_band_rows, truth_full), ideas/r25/probes/p25b_mix/p25b_mix.py, ideas/r25/probes/p25a_fullband_sang/p25a_fullband_sang.py (Data1, Setting, full_band, FD_BLIND, readout of p25a), ideas/r24/probes/p24_cheb_est.py (paired, one), ideas/r19/fable/probes/p15_sang_track.py (rate_grid, channel_prediction), ideas/r19/fable/probes/p11_s1_killtest1.py (predict_est, rates_for_grid).
- archives it compares against: ideas/r25/probes/p25a_fullband_sang/p25a_classical_v90.json, p25a_learned_v90.json; result JSONs ideas/r25/probes/p25b_mix/p25b_mix.json, ideas/r25/probes/p25g_hist/p25g_hist.json (p25d_long.json pending).

Smoke ran end to end on deinlab: rows-only generator equals the full generator on the smoke dev track; every checkpoint's recomputed tuning rate equals its recorded best tuning rate.

Check, citing file:line for each finding:
1. Selection hygiene: S_weak chosen only from recorded tuning-block rates; each checkpoint's alpha is the one selected on the tuning block during training (best trace row); the classical winner chosen on the tuning block only; nothing selected on the dev block. Dev seeds 45850-45897 disjoint from every checkpoint's train/tune seeds; final blocks never touched.
2. Classical arms: ESTn@120 (A.FD_BLIND) and true-speed ESTn computed exactly as p24.one / p25a's classical stage (rows per epoch, RZF without error covariance, p25a grid), so that check 1 against p25a's archived per-track rates is meaningful. Is the true-speed fd right?
3. Inference: Data1 built from cached full-band rows and look-0 truth reproduces p25a's evaluation of sang1f-type checkpoints (wide gain from the 64 looks, norm, history); settings rebuilt from JSON (A.Setting(**dict)); alpha index applied per checkpoint.
4. Readout: paired over 48 dev tracks with p25a's bootstrap (seed 779, 4000 draws, same index matrix); bands by the 95% upper bound (<0.25, [0.25,0.45), >=0.45); checks 1-5 thresholds as in the request; VOID when any check fails; the p25a reference contrast uses matching arrays.
5. Any mismatch with the request (timeouts/caps live in the launcher, not the script).

Answer in English, as a short numbered list: OK / PROBLEM (with fix) per item. Be concrete; no general advice.
