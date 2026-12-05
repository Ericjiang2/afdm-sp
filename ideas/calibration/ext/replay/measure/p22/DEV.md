# Pool 22 — stage 1 development result (seed 31, 1000 frames, 7 / 8 / 9 dB; run on deinlab)

BER and SNR at BER 1e-4 (log-BER interpolation; files `out/dev_*.json`, logs `out/dev.log`, `out/dev2.log`):

| Mode | 7 dB | 8 dB | 9 dB | SNR @ 1e-4 |
|---|---|---|---|---|
| `joint` (paper method, Sche. 1) | 6.2e-4 | 1.48e-4 | 2.6e-5 | 8.23 dB |
| `fuse3` | 1.40e-3 | 3.88e-4 | 4.7e-5 | 8.64 dB |
| `fuse4` (reference) | 8.0e-3 | 3.5e-3 | 1.2e-3 | not reached |
| `yuan`, damping 1.0, keep 0.999 | 5.39e-4 | 1.25e-4 | 2.08e-5 | 8.12 dB |
| `yuan`, damping 0.7, keep 0.999 | 5.81e-4 | 1.17e-4 | 2.08e-5 | **8.09 dB** |
| `yuan`, damping 0.5 (edge rule), keep 0.999 | 6.35e-4 | 1.51e-4 | 2.6e-5 | 8.23 dB |
| `yuan`, damping 1.0, full graph (after fix) | 5.36e-4 | 1.20e-4 | 2.08e-5 | 8.10 dB |

- Best rival: `yuan` at damping 0.7, keep 0.999. The `yuan` variants differ by at most 0.03 dB except damping
  0.5; the pick follows the pre-registered rule (lowest SNR at 1e-4). Damping 0.7 beat 1.0, so 0.5 was added once
  per PREREG; it is worse, so the search stops.
- On the development seed the rival is 0.14 dB better than the paper method.
- Deviation: the full-graph run (`keep 1.0`) first diverged (BER 0.5): with keep 1.0 the cumulative-energy test
  also kept DD entries that are exactly zero, so the factor-to-variable estimate divided by a zero gain. `dd_edges`
  now never keeps zero entries (no effect for keep < 1, which never reaches them); the run was repeated
  (`out/dev_yuan_full_fix.json`; the failed `out/dev_yuan_full.json` is kept as evidence).
- Compute: about 2.1 core-hours for stage 1 (383 s wall time at 20 workers; corrected after commit 2745f6551, which said 0.6).
