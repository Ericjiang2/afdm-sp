You are doing a <=3 minute static pre-run check of a simulation probe. Read-only. Do not run anything heavy.

Files (relative to the current directory):
- ideas/r25/probes/p25a_fullband_sang/PRE_REG.md  (what the run must do)
- ideas/r25/probes/p25a_fullband_sang/p25a_fullband_sang.py  (new script)
- reused by import: ideas/r24/probes/p24_cheb_est.py (field24, one, grid, paired), ideas/r19/fable/probes/p15_sang_track.py (Data, fit, channel_prediction, rate_grid, neural_data, acquisition, causal_groups), ideas/r19/fable/probes/p15_sang_model.py (make_model, predict).

Context: the classical predictor (ESTn) averages lag products over 64 frequency looks per angle beam; the learned rival (Sang, continuous-time Transformer) was previously fed frequency look 0 only. The new arm sangF feeds Sang every frequency look of the beam (tokens of width 2*64) and predicts frequency 0. sang1f is the old single-look configuration retrained. Primary readout: ESTn minus sangF in equivalent SINR, paired over 48 held-out tracks.

Check, citing file:line for each finding:
1. Truth leakage: can any model input, tuning or selection path see payload truth or test tracks?
2. RNG alignment: do classical arms (P24.one -> field24) and learned arms (full_band -> field24) see the identical noisy observations for the same seed? Are train/tune/test seed blocks disjoint and disjoint from rounds 19/24 (p15: 35700/35850/36100 blocks)?
3. Rival matching per PRE_REG: same pattern, same precoder family and alpha grid, same training budget rule for sang1f and sangF, same selection rule; is anything giving one side an unregistered advantage?
4. Signs, normalisation and indexing: frequency-0 token placement in predict(), the norm scale for 3-D input, DataF.batch advanced indexing shape (B, T, NF), single_band() vs p15.neural_data, the plateau-extension logic in train(), the readout verdict thresholds.
5. Does the implementation match PRE_REG.md? List any mismatch.

Answer in English, as a short numbered list: OK / PROBLEM (with fix) per item. Be concrete; no general advice.
