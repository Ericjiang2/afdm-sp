#!/bin/bash
# Stage-1 additions: full graph after the zero-edge fix, and the pre-registered edge rule (damping 0.7 beat 1.0 -> add 0.5).
set -u
cd "$(dirname "$0")"
C="--ebn0_db 7 8 9 --frames 1000 --seed 31 --noise_def re --gamma metropolis --workers 20"
python sim.py --modes yuan $C --yuan_damp 1.0 --yuan_keep 1.0 --out out/dev_yuan_full_fix.json
python sim.py --modes yuan $C --yuan_damp 0.5 --out out/dev_yuan_d05.json
