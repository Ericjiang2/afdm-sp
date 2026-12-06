#!/bin/bash
# p25n_phase launcher (request ideas/r25/requests/p25n_phase.md, 01:05 revision: 48 tracks, timeout 40m, 8 processes, no GPU).
# usage: tmux new -d -s g_funnel_f_r25_p25n "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25n/run.sh'"
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r25/p25n
B=/data/guoyikun/tmp/funnel_f_r25/p25b
export P24_DIR=$B/r24 R19_PROBES=$B/r19 MPLCONFIGDIR=$B/mpl TMPDIR=$B/tmp
mkdir -p $R/out
cd $R/out
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
{
  echo "START $(date -Is)"
  /usr/bin/time -f "TIME run wall=%e user=%U sys=%S" timeout 40m \
    python -B $R/code/p25n_phase.py run --procs 8 --cache /data/guoyikun/tmp/funnel_f_r25/cache_v90small --out $R/out/p25n_phase.json
  rc=$?; echo "EXIT run $rc"; [ $rc -eq 0 ] || { echo "STOPPED at run"; exit $rc; }
  python -B $R/code/p25n_phase.py readout --out $R/out/p25n_phase.json | tee $R/out/p25n_readout.txt
  echo "END $(date -Is)"
} 2>&1 | tee -a $R/out/p25n_phase.log
