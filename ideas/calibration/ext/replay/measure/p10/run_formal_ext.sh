#!/bin/bash
# Stage 2 extension (PREREG.md): half-width 0.253 > 0.1875 at 13000 frames; predicted extra 10670 -> 11000 frames, seed 506.
set -e
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
C="--snr_db 11 12 13 --frames 11000 --seed 506 --norm equal_frame --workers 20"
python sim.py --schemes deim_qpsk_k1 --damp 0.7 $C --out out/formal_ext_deim.json
python sim.py --schemes randim_bal_count --damp 0.85 $C --out out/formal_ext_rival.json
