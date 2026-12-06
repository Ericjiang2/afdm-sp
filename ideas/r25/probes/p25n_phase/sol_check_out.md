<!-- Sol (gpt-6.2-sol, codex exec --sandbox read-only) final answer, 2026-12-05 ~17:10 UTC; prompt in sol_check_prompt.md.
     Checked against the working copy in which ARMS was already de-duplicated (item 4). -->

1. **OK** p25n_phase.py:215 — After phase injection, the true phases feed only `GENIE`, the `LOO_TRUTHINIT` start, and residual diagnostics.
2. **OK** p25n_phase.py:127 — `pre != i` excludes sounding `i` from both the timestamps and samples passed to Wiener interpolation.
3. **OK** p15_sang_track.py:42, p25n_phase.py:145 — C10s has 80 negative ticks and two positive ticks, `2` and `5`. With no tick `0`, the spectrum fit uses only pre-window soundings, and each attachment uses strictly earlier aligned soundings.
4. **OK** p25n_phase.py:53, p24_cheb_est.py:114 — The minimal fix is already present in the working copy. The old duplicate gave `(24, 6, 9)` instead of `(24, 3, 9)`, but `paired` averages epochs first, so duplicating each epoch did not reweight any track.
5. **PROBLEM** p25n_phase.py:322 — Alpha, rival selection, and the `GENIE` check use tune tracks `45700–45723`. The verdict uses learn tracks `46100–46123` with 4,000 bootstrap draws and seed 779. The script also prints tune pairs. Compute `paired_GENIE_minus` only for `learn`.
6. **PROBLEM** p25n_phase.py:75, p25n_phase.py:64 — The full-track shapes match by inspection. The top-20 fallback admits below-threshold elements, and a missing output directory makes the final write fail. Use `keep` directly, fail explicitly if it is empty, and create the output directory before starting the workers.
