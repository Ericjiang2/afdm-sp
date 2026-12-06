#!/bin/bash
# p25a launcher for one cell: classical stage (10 procs, <=30 min) then learned stage (<=150 min).
# usage: tmux new -d -s g_funnel_f_r25_p25a_<v90|v60> "bash -lc 'conda activate AFDM && bash run.sh <cell>'"
set -uo pipefail
CELL=$1; TAG=${CELL%%_*}
R=/data/guoyikun/tmp/funnel_f_r25/p25a
export R19_PROBES=$R/r19 R24_PROBES=$R/r24 MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
mkdir -p $R/out $TMPDIR
cd $R/out
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
LOG=$R/out/p25a_${TAG}.log
{
  echo "START $(date -Is) $CELL $(git -C $R 2>/dev/null rev-parse HEAD || true)"
  nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
  /usr/bin/time -f "TIME classical wall=%e user=%U sys=%S" timeout 30m \
    python -B $R/code/p25a_fullband_sang.py classical --cell $CELL --procs 10 --out $R/out/p25a_classical_${TAG}.json
  echo "EXIT classical $?"
  nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
  /usr/bin/time -f "TIME learned wall=%e user=%U sys=%S" timeout 150m \
    python -B $R/code/p25a_fullband_sang.py learned --cell $CELL --workers 8 --author $R/author/train_code \
      --work $R/work_${TAG} --out $R/out/p25a_learned_${TAG}.json
  echo "EXIT learned $?"
  echo "END $(date -Is)"
} 2>&1 | tee -a $LOG
