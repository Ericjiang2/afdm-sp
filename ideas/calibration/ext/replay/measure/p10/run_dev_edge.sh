#!/bin/bash
# Stage 1 edge extension (PREREG.md): same seed/frames/SNR at damping 0.25 and 0.85. Each scheme only uses the
# outward value on the side of its grid edge; running all schemes at both values is a superset.
set -e
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
SCH="deim_qpsk_k1 randim_lex_count randim_bal_count fixed_bpsk_rows01+2 fixed_bpsk_spread10 fixed_qpsk_5of16 fixed_qpsk_5conc randim_qpsk_2of16"
for d in 0.25 0.85; do
  python sim.py --schemes $SCH --snr_db 12 --frames 2000 --seed 404 --norm equal_frame \
    --damp $d --workers 20 --out out/dev_damp$d.json
done
