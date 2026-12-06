You are a fast static reviewer (budget: about 3 minutes, read-only). Files in the current directory:
- p24_cheb_est.py  (NEW, the script under review)
- p10_fair_ages.py, p11_s1_killtest1.py, p14_continuous_track.py, p15_sang_track.py, p8b_burst_teardown.py (existing, already used in earlier pre-registered runs; treat as given)

Context. TDD massive MIMO (32 antennas, 8 users, 3.5 GHz), downlink precoding from aged uplink sounding (SRS). Earlier runs compared, at equal sounding budget (80 soundings per 200 ms, two inside each scored 5 ms window):
  B1:EST  = paired SRS (two soundings 1 ms apart every 5 ms) + per-beam Doppler power spectrum fitted by NNLS on lag products + Wiener prediction;
  U25:EST = uniform 2.5 ms SRS + same predictor;
  Sang    = Sang et al. IEEE TWC 2026 continuous-time Transformer on its own non-uniform Chebyshev-root pattern (winner pattern "C10s"), trained on 576 tracks.
Result on 48 held-out tracks at 90 km/h: B1:EST beats Sang by +0.71 dB [0.59, 0.83] equivalent SINR.
The new script adds ONE arm: C10s:EST = the same classical EST predictor run on Sang's own C10s pattern, using exactly the noisy looks Sang saw, tuned on the same 24 tuning tracks, tested on the same 48 test tracks. It then reports paired differences:
  D1 = C10s:EST minus Sang (saved per-track rates), D2 = B1:EST minus C10s:EST, D0 = B1:EST minus Sang (must reproduce +0.711).
Pre-registered reading: D1 mean >= +0.50 dB and CI lower >= +0.25 dB -> "PREDICTOR" (the classical predictor beats the Transformer on the Transformer's own pilot pattern); D1 CI upper < +0.25 -> "PATTERN"; else "BETWEEN".

Check ONLY these, and answer each with OK or a concrete problem (file:line, what is wrong, what it changes):
1. Fairness of C10s:EST vs Sang: same information? Does C10s:EST get anything Sang did not get (true fd, true statistics, extra frequency looks, extra soundings, future soundings past payload-minus-latency)? Note EST uses all 64 frequency looks for lag products while Sang's network gets frequency 0 plus an optional wideband shrinkage gain; say whether that is an unfair advantage or legitimate use of the same received SRS.
2. Truth leakage: does any arm in p24 read payload truth, true Doppler, or true noise variance beyond what B1:EST already used in the earlier runs?
3. RNG alignment: does field24() reproduce the same channel realizations and the same noisy looks as p15_sang_track.neural_data (at C10s ticks, frequency 0) and as p14_continuous_track.field (at base looks)? Any place where the extended pattern table changes P14.schedule or the base looks?
4. Pattern plumbing: P10.patterns is monkeypatched to add C10s; check P11.setup_pattern / stats_setup / lag_table / predict_est handle the non-uniform ticks correctly (ordering of rows vs times, the t<=0 statistics window, the 40 ms Wiener window, latency).
5. Pairing and sign: is D1 computed as (C10s:EST) minus (Sang) on the same tracks in the same order, with the same per-track averaging over the three epochs as p15_sang_track.paired_summary?
6. Anything else that would make the PREDICTOR / PATTERN reading wrong.
Be terse. Do not propose new experiments beyond one line.
