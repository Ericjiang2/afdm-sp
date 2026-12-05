#!/bin/bash
# Reproduction of Fig. 9 (deinlab, AFDM env): axis = per-resource SNR, Metropolis consensus weights.
set -e
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
python sim.py --modes single joint separate central --ebn0_db 2 4 6 8 10 12 14 --frames 1000 --seed 12 \
  --noise_def re --gamma metropolis --workers 20 --out out/repro_re_metro.json
