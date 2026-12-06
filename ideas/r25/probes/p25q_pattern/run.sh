#!/bin/bash
# p25q_pattern launcher (request ideas/r25/requests/p25q_pattern.md): data `timeout 8m`, compute `timeout 35m`, 8 processes, no GPU.
# Layout expected on deinlab (funnel_f_r25/p25b was deleted on 12-06, so the code folders are uploaded here):
#   $R/code/p25q_pattern.py  $R/code/p25n_phase.py  $R/r24/p24_cheb_est.py  $R/r19/  (= ideas/r19/fable/probes/*.py and what they import, as for p25b / p25n)
# smoke first:  bash run.sh smoke   (first tuning and first held-out track of each pattern; its own folder, no verdict)
# full:         tmux new -d -s g_funnel_f_r25_p25q "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r25/p25q/run.sh'"
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r25/p25q
C=/data/guoyikun/tmp/funnel_f_r25/cache_v90small
export P25N_DIR=$R/code P24_DIR=$R/r24 R19_PROBES=$R/r19 MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
MODE=${1:-full}
if [ "$MODE" = smoke ]; then O=$R/smoke; FLAG=--smoke; TD=4m; TR=8m; else O=$R/out; FLAG=; TD=8m; TR=35m; fi
mkdir -p $O $R/mpl $R/tmp
cd $O
# A result left by an earlier attempt must never be read as this run's verdict: stop instead of overwriting.
[ -e $O/p25q_pattern.json ] && { echo "$O/p25q_pattern.json exists: move the old attempt away first"; exit 1; }
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
{
  echo "START $MODE $(date -Is)"
  python -B $R/code/p25q_pattern.py count
  /usr/bin/time -f "TIME data wall=%e user=%U sys=%S" timeout $TD \
    python -B $R/code/p25q_pattern.py data $FLAG --procs 8 --cache $C --new $O/tracks
  rc=$?; echo "EXIT data $rc"; [ $rc -eq 0 ] || { echo "STOPPED at data"; exit $rc; }
  /usr/bin/time -f "TIME run wall=%e user=%U sys=%S" timeout $TR \
    python -B $R/code/p25q_pattern.py run $FLAG --procs 8 --cache $C --new $O/tracks --out $O/p25q_pattern.json
  rc=$?; echo "EXIT run $rc"   # on a timeout the JSON holds the patterns that finished (order D0, D3, C10s)
  if [ -e $O/p25q_pattern.json ]; then
    python -B $R/code/p25q_pattern.py readout --out $O/p25q_pattern.json | tee $O/p25q_readout.txt
  else
    echo "no pattern finished: nothing to read out"
  fi
  echo "END rc=$rc $(date -Is)"
  exit $rc
} 2>&1 | tee -a $O/p25q_pattern.log
exit ${PIPESTATUS[0]}
