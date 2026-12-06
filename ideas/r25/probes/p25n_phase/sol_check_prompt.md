Static check, read-only, answer in under 3 minutes, English, at most 6 numbered items, each "OK" or "PROBLEM" with file:line and one-line fix. Do not rewrite the design; only implementation errors against the request.

Files (paths relative to 00_Inbox/AFDM-channel-estimation/ideas):
- request: r25/requests/p25n_phase.md (read the 01:05 revision at the end; it overrides earlier text)
- script: r25/probes/p25n_phase/p25n_phase.py
- imported: r24/probes/p24_cheb_est.py, r19/fable/probes/p11_s1_killtest1.py (beam_psd, stats_setup, wiener, predict_est, rates_for_grid)

Check specifically:
1. Implementation check 5 of the request: the true phases are used only in GENIE, the LOO_TRUTHINIT start, and the residual diagnostic. No other arm sees theta_true.
2. In refine(), the Wiener interpolation of sounding i excludes sounding i itself. Note the known, accepted limitation that the spectrum fit includes sounding i (do not report that).
3. Causality: every non-GENIE arm aligns only pre-window soundings (TICKS<0) among themselves; in-window soundings are attached only from earlier aligned soundings. In particular: P11.stats_setup selects times <= 0, while NPRE counts TICKS < 0. If a sounding sits exactly at tick 0, beam_psd inside refine()/attach() would include an in-window sounding whose phase is still unaligned (theta=0). Is there a tick-0 sounding in pattern C10s (see p24_cheb_est / p15.pattern_ticks), and does it matter?
4. ARMS = ("GENIE","RAW","AGG","CHAIN",*RIVALS,"LOO_TRUTHINIT","SYNC","SYNC_LOO") lists SYNC_LOO twice (RIVALS contains it). With the default --arms, one() loops `for a in arms` and appends rates twice per epoch for SYNC_LOO. Confirm the consequence (shape of rate arrays, P24.paired) and the minimal fix.
5. Selection vs scoring: alpha and the rival are chosen on tune tracks (45700-45723) only; verdict and paired readouts use learn tracks (cache learn_00, 46100-46123). check_genie on tune. Bootstrap per P24.paired, 4000 draws, seed 779.
6. Anything else that would crash on full tracks (shapes: obs (24,8,246,64,32) complex64 per chunk, truth (24,3,10,8,32)) or silently change the verdict.
