# Pool 10 — stage 1 development result (seed 404, 2000 frames, 12 dB; run on deinlab)

BER at 12 dB by damping (files `out/dev_damp*.json`):

| Scheme | 0.25 | 0.4 | 0.7 | 0.85 | Selected |
|---|---|---|---|---|---|
| deim_qpsk_k1 (paper method) | 9.9e-5 | 8.4e-5 | **8.2e-5** | 8.6e-5 | 0.7 (edge, 0.85 not better) |
| randim_bal_count | 1.08e-4 | 9.1e-5 | 7.7e-5 | **7.66e-5** | 0.85 (edge extension) |
| randim_lex_count | 1.50e-4 | 1.39e-4 | 1.31e-4 | **1.23e-4** | 0.85 |
| fixed_bpsk_rows01+2 | 2.09e-4 | **1.82e-4** | 1.84e-4 | 1.90e-4 | 0.4 |
| fixed_bpsk_spread10 | 1.98e-4 | 1.77e-4 | **1.76e-4** | 1.89e-4 | 0.7 |
| fixed_qpsk_5of16 | 1.92e-4 | 1.66e-4 | **1.58e-4** | 1.58e-4 | 0.7 |
| fixed_qpsk_5conc | 2.00e-4 | 1.64e-4 | 1.59e-4 | **1.58e-4** | 0.85 |
| randim_qpsk_2of16 (reference, over-equipped) | 9.1e-5 | 7.7e-5 | 7.7e-5 | 7.2e-5 | not in main comparison |

Per PREREG each scheme considers only its grid {0.4, 0.7} plus one outward value on the side of its edge.
Best rival: `randim_bal_count` at damping 0.85. Paper method at damping 0.7.
DeIM at 12 dB with the new decision rule (8.2e-5) agrees with the reproduction run (8.7e-5, old rule).
Compute moved to deinlab after Eric's instruction (12-05) not to run heavy simulations on the local machine.
