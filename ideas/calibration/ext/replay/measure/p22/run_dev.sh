#!/bin/bash
# Stage 1 (PREREG.md): development, seed 31, 1000 frames, grid 7/8/9 dB. deinlab, AFDM env, 20 workers.
set -e
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
C="--ebn0_db 7 8 9 --frames 1000 --seed 31 --noise_def re --gamma metropolis --workers 20"
python sim.py --modes joint fuse3 fuse4 yuan $C --yuan_damp 1.0 --out out/dev_main.json
python sim.py --modes yuan $C --yuan_damp 0.7 --out out/dev_yuan_d07.json
python sim.py --modes yuan $C --yuan_damp 1.0 --yuan_keep 1.0 --out out/dev_yuan_full.json
