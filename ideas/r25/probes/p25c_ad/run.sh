#!/bin/bash
# p25c_ad launcher (90 km/h). Each stage has its request's hard timeout; a failed stage stops the run.
# Readout runs separately once p25b's sang1f is in p25b/out/p25b_mix.json.
# usage: tmux new -d -s g_funnel_f_r25_p25c "bash -lc 'conda activate AFDM && bash run.sh'"
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r25/p25b
W=/data/guoyikun/tmp/funnel_f_r25/p25c
CACHE=/data/guoyikun/tmp/funnel_f_r25/cache_v90small
export R19_PROBES=$R/r19 R24_PROBES=$R/r24 P25A_DIR=$R/code P25B_DIR=$R/code MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
mkdir -p $W/out
cd $W/out
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
LOG=$W/out/p25c_ad.log
{
  echo "START $(date -Is)"
  /usr/bin/time -f "TIME prep wall=%e user=%U sys=%S" timeout 10m \
    python -B $R/code/p25c_ad.py prep --cache $CACHE --work $W --workers 8
  rc=$?; echo "EXIT prep $rc"; [ $rc -eq 0 ] || { echo "STOPPED at prep"; exit $rc; }
  /usr/bin/time -f "TIME classical wall=%e user=%U sys=%S" timeout 12m \
    python -B $R/code/p25c_ad.py classical --cache $CACHE --work $W --procs 8 --out $W/out/p25c_classical.json
  echo "EXIT classical $?"
  nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
  /usr/bin/time -f "TIME train wall=%e user=%U sys=%S" timeout 55m \
    python -B $R/code/p25c_ad.py train --cache $CACHE --work $W --author $R/author/train_code --out $W/out/p25c_learned.json
  echo "EXIT train $?"
  echo "END $(date -Is)"
} 2>&1 | tee -a $LOG
