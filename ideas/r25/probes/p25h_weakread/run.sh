#!/bin/bash
# p25h_weakread launcher (90 km/h dev block). Stage timeouts from the request; a failed stage stops the run.
# Start only after p25d has ended. usage: tmux new -d -s g_funnel_f_r25_p25h "bash -lc 'conda activate AFDM && bash run.sh'"
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r25/p25b
H=/data/guoyikun/tmp/funnel_f_r25/p25h
export R19_PROBES=$R/r19 R24_PROBES=$R/r24 P25A_DIR=$R/code P25B_DIR=$R/code P25C_DIR=$R/code MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
mkdir -p $H/out
cd $H/out
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
S="python -B $R/code/p25h_weakread.py"
{
  echo "START $(date -Is)"
  /usr/bin/time -f "TIME data wall=%e user=%U sys=%S" timeout 6m $S data --workers 8
  rc=$?; echo "EXIT data $rc"; [ $rc -eq 0 ] || { echo "STOPPED at data"; exit $rc; }
  /usr/bin/time -f "TIME classical wall=%e user=%U sys=%S" timeout 8m $S classical --procs 8 --out $H/out/p25h_classical.json
  rc=$?; echo "EXIT classical $rc"; [ $rc -eq 0 ] || { echo "STOPPED at classical"; exit $rc; }
  nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
  /usr/bin/time -f "TIME infer wall=%e user=%U sys=%S" timeout 12m $S infer --author $R/author/train_code \
    --p25b $R/out/p25b_mix.json --p25b-work $R/work --p25g $R/out/p25g_hist.json --p25g-work $R/work_g \
    --p25d $R/out/p25d_long.json --p25d-work $R/work_d --expected-sha256 $H/expected_sha256.json --out $H/out/p25h_learned.json
  echo "EXIT infer $?"
  $S readout --classical $H/out/p25h_classical.json --out $H/out/p25h_learned.json --readout-out $H/out/p25h_readout.json \
    --p25a $H/p25a_classical_v90.json --p25a-learned $H/p25a_learned_v90.json | tee $H/out/p25h_readout.txt
  echo "END $(date -Is)"
} 2>&1 | tee -a $H/out/p25h_weakread.log
