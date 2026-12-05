#!/bin/bash
# Stage 1 (PREREG.md): development run, seed 404, 2000 frames, 12 dB, damping grid {0.4, 0.7}.
# Runs on deinlab under /data/guoyikun/tmp/calib_r23/p10 with the AFDM conda env active; 20 workers.
set -e
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
SCH="deim_qpsk_k1 randim_lex_count randim_bal_count fixed_bpsk_rows01+2 fixed_bpsk_spread10 fixed_qpsk_5of16 fixed_qpsk_5conc randim_qpsk_2of16"
for d in 0.4 0.7; do
  python sim.py --schemes $SCH --snr_db 12 --frames 2000 --seed 404 --norm equal_frame \
    --damp $d --workers 20 --out out/dev_damp$d.json
done
