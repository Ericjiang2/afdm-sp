#!/bin/bash
# p25b_mix launcher (one cell, 90 km/h). Stages have their own hard timeouts; a failed data stage stops the run.
# usage: tmux new -d -s g_funnel_f_r25_p25b "bash -lc 'conda activate AFDM && bash run.sh'"
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r25/p25b
CACHE=/data/guoyikun/tmp/funnel_f_r25/cache_v90small
export R19_PROBES=$R/r19 R24_PROBES=$R/r24 P25A_DIR=$R/code MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
mkdir -p $R/out $TMPDIR
cd $R/out
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
LOG=$R/out/p25b_mix.log
{
  echo "START $(date -Is)"
  nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
  # 120 tracks in chunks of 24 (tuning chunk first), 8 workers. Cap: 18 min wall = 2.4 core-hours.
  # On timeout (rc 124) do not rerun or add workers: the completed chunks are used if they hold all 24
  # tuning tracks and at least 72 training tracks; otherwise the train stage refuses to start.
  /usr/bin/time -f "TIME data wall=%e user=%U sys=%S" timeout 18m \
    python -B $R/code/p25b_mix.py data --cache $CACHE --workers 8
  rc=$?; echo "EXIT data $rc"
  if [ $rc -ne 0 ] && [ $rc -ne 124 ]; then echo "STOPPED at data stage rc=$rc"; exit $rc; fi
  ls -la $CACHE
  nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
  # Six arms x 2100 steps. Cap: 55 min wall on one GPU process (23% memory), about 1.2 cores.
  /usr/bin/time -f "TIME train wall=%e user=%U sys=%S" timeout 55m \
    python -B $R/code/p25b_mix.py train --cache $CACHE --author $R/author/train_code \
      --work $R/work --out $R/out/p25b_mix.json
  echo "EXIT train $?"
  python -B $R/code/p25b_mix.py readout --out $R/out/p25b_mix.json | tee $R/out/p25b_mix_readout.txt
  echo "END $(date -Is)"
} 2>&1 | tee -a $LOG
