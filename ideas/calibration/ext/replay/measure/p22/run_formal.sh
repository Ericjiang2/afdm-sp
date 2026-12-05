#!/bin/bash
# Stage 2 (PREREG.md): holdout seed 41, 4000 frames, SNR per resource {7,8,9} dB; paper method `joint` and best rival
# `yuan` (damping 0.7, keep 0.999) in one invocation (shared channels and noise). yuan_damp does not affect joint.
set -e
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
python sim.py --modes joint yuan --yuan_damp 0.7 --ebn0_db 7 8 9 --frames 4000 --seed 41 \
  --noise_def re --gamma metropolis --workers 20 --out out/formal.json
