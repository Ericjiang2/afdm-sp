# Pool 10 — reproduction record (2026-12-05)

Paper Fig. 8 points (read from the figure): conventional OTFS BPSK MP 0.2 / 0.08 / 0.02 / 3e-3 / 2.5e-4 and
DeIM-OTFS QPSK MLJSAPD 0.13 / 0.04 / 7e-3 / 6e-4 / 9e-6 at 0 / 3 / 6 / 9 / 12 dB.
Not given in the paper: delay profile and path powers (Table III lists only fc, M, N, spacing, alphabet, speed),
SNR/energy normalisation across schemes.

## Runs (all `sim.py`, results in `out/` or listed)

| Run | Setting | Frames | Conv BPSK | DeIM | Note |
|---|---|---|---|---|---|
| repro_unit_symbol | default channel, unit-energy symbols | 3000 | 0.0245 @6, 9.5e-4 @12 | 4.6e-3 @12 | DeIM ~6 dB off the paper -> not the paper's normalisation |
| repro_equal_frame | default channel, equal frame energy | 3000 | 0.0245 @6, 3.2e-3 @10, 9.5e-4 @12, 2.4e-4 @14 | 1.3e-3 @8, 3.4e-4 @10, 8.7e-5 @12 | chosen setting |
| v2 | keep=0.9995 | 1500 | 5.4e-3 @9, 7.2e-4 @12 | 4.6e-4 @9, 2.8e-5 @12 | scan |
| v3 | delays one per stratum of [0,4] Ts | 1500 | 4.9e-3 @9, 6.2e-4 @12 | 3.1e-4 @9, 8.3e-6 @12 | scan |
| v4 | strata on [0,8] Ts | 1500 | 4.5e-3 @9, 4.8e-4 @12 | 2.4e-4 @9, 8.3e-6 @12 | scan (8 errors at 12 dB) |
| v5 | uniform on [0,10] Ts | 1500 | 5.0e-3 @9, 5.9e-4 @12 | 3.2e-4 @9, 1.25e-5 @12 | scan |
| v6 | strata on [0,12] Ts | 2000 | 0.021 @6, 4.6e-3 @9, 7.1e-4 @12 | 3.5e-3 @6, 4.5e-4 @9, 4.4e-5 @12 | scan |

Scan results (v2–v6) were kept in the session scratch directory, not committed; the numbers above are complete.

## Anchors and decision

- Anchors at the paper's mid-range points, where Monte Carlo counts are reliable: conventional OTFS 0.02 @ 6 dB
  (ours 6.4 dB, +0.4 dB) and DeIM 6e-4 @ 9 dB (ours 9.2 dB, +0.2 dB), both within 0.5 dB, with the default
  channel written before any result. Kept that default; the scans were not used to fit the setting.
- No setting matched all four of the paper's 9 and 12 dB points within 0.5 dB; the paper's curves fall faster
  above 1e-3 than ours (conventional OTFS +1.5 to 2 dB at 12 dB). High-SNR points rest on few errors and are
  dominated by a few deep-fade frames.
- Order of events, for bias audit: the reproduction run already included random IM-OTFS (the paper's own
  baseline), so its equal-energy BER was seen before the delay scans and before the rival table. The setting was
  not changed afterwards.
