You are doing a <=3 minute static pre-run check of a diagnostic probe. Read-only. Do not run anything heavy.

Files (relative to the current directory):
- request: ideas/r25/requests/p25c_ad.md
- new script: ideas/r25/probes/p25c_ad/p25c_ad.py (written by the executor from the request)
- reused by import: ideas/r25/probes/p25b_mix/p25b_mix.py (load, tracks, write_json), ideas/r25/probes/p25a_fullband_sang/p25a_fullband_sang.py (full_band, remapped_rows, Setting, FD_BLIND, patched predict/make_model), ideas/r24/probes/p24_cheb_est.py (field24, paired), ideas/r19/fable/probes/p15_sang_track.py (Data, fit, validation, channel_prediction, rate_grid, acquisition, pattern_ticks), ideas/r19/fable/probes/p11_s1_killtest1.py (setup_pattern, stats_setup, beam_psd, wiener, window_indices, predict_est, rates_for_grid, UB), ideas/r19/fable/probes/p14_continuous_track.py (evolve_user, frequency_channel).

Smoke already ran end to end on deinlab (seeds 8171/8172): truth_full look 0 vs cache max diff 2.5e-7, tap-sum check 3.6e-15, rows-only generator identical to the cache.

Check, citing file:line for each finding:
1. Causality / truth leakage: does the gate (gate_power) use only the 80 soundings with tick < 0 of each epoch, never in-window or post-payload observations, and never truth? Does any model input, gate, tuning or selection path see payload truth beyond the training targets / energy normaliser and the tuning-set scoring the request specifies? Any test seed touched?
2. Transforms and normalisation: to_delay (unitary IFFT over the 64 looks, axis -2) on observations (K, R, NF, M) and on truth after the antenna->angle FFT; sum over taps / sqrt(NF) back to look 0; est_ad and channel_prediction for DataAD both use the same normalisation; per-tap noise variance S2 so beam_psd's corr[0] -= S2 is right for one-look elements.
3. RNG / generator fidelity: truth_full and full_band_rows reproduce P24.field24's RNG call order exactly (gen_user, delays, center, evolve_user on the same x, noise SeedSequences); rows-only clean channel equals field24's clean channel on those rows.
4. Classical arms: ESTn@120 calls P11.predict_est with A.FD_BLIND exactly as p24.one / p25a's blind arm (same rows per epoch, RZF without error covariance, 9-alpha grid); est_ad mirrors predict_est's group/window loop with (tap, beam) elements, one look each; off elements zero; same gate as the network.
5. Network arms: DataAD indexing (elements from torch.nonzero(on), batch gather shapes (B,T) and (B,Q)), energy = mean |truth_d|^2 over on elements per (track, epoch, payload, user) floored at 1e-5, uniform sampling over on elements via p15.fit, inference writes every on element for every payload group and leaves off elements zero; p15.validation picks up the patched channel_prediction; rate_grid scores against look-0 antenna truth exactly as for sang1f.
6. Does the implementation match the request (arms, steps, trial, checks 1-5 and their thresholds, gate fallback 1.5 -> 1.2 -> stop, readout outcome rules, report-only item 3)? List any mismatch.

Answer in English, as a short numbered list: OK / PROBLEM (with fix) per item. Be concrete; no general advice.
