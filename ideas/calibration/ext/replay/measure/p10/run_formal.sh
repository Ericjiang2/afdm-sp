#!/bin/bash
# Stage 2 (PREREG.md): holdout seed 505, 13000 frames, SNR {11,12,13}; paper method at damping 0.7 and best rival
# randim_bal_count at 0.85, separate invocations with the same seed (shared channel and noise draws).
set -e
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
C="--snr_db 11 12 13 --frames 13000 --seed 505 --norm equal_frame --workers 20"
python sim.py --schemes deim_qpsk_k1 --damp 0.7 $C --out out/formal_deim.json
python sim.py --schemes randim_bal_count --damp 0.85 $C --out out/formal_rival.json
