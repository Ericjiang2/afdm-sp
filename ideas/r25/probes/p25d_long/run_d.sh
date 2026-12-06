#!/bin/bash
# p25d_long launcher: commands as in ideas/r25/requests/p25d_long.md
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r25/p25b
export R19_PROBES=$R/r19 R24_PROBES=$R/r24 P25A_DIR=$R/code P25B_DIR=$R/code MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
cd $R/out
command -v python >/dev/null || { echo 'conda env not active'; exit 1; }
{
  echo "START $(date -Is)"
  nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader
  /usr/bin/time -f 'TIME train wall=%e user=%U sys=%S' timeout 55m \
    python -B $R/code/p25d_long.py train --arms sang1f_decay sang1f_const \
      --cache /data/guoyikun/tmp/funnel_f_r25/cache_v90small \
      --author $R/author/train_code --work $R/work_d --out $R/out/p25d_long.json
  echo "EXIT train $?"
  python -B $R/code/p25d_long.py readout --out $R/out/p25d_long.json | tee $R/out/p25d_long_readout.txt
  echo "END $(date -Is)"
} 2>&1 | tee -a $R/out/p25d_long.log
