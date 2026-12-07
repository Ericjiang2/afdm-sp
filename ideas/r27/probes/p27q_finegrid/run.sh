#!/bin/bash
# p27q_finegrid launcher (request ideas/r27/requests/p27q_finegrid.md). NOT to be run before Eric approves.
# Layout expected on deinlab (same code folders as p25q, see ideas/r25/probes/p25q_pattern/run.sh and its DONE.md):
#   $R/code/p27q_finegrid.py  $R/code/p27q_select.py  $R/code/p25q_pattern.py  $R/code/p25n_phase.py  $R/code/p25q_pattern.json
#   $R/r24/p24_cheb_est.py    $R/r19/  (= ideas/r19/fable/probes/*.py and what they import, as for p25q)
# smoke:    bash run.sh smoke     (D3 on 1 old seed + F1a, F3a on 1 tuning and 1 held-out track; own folder; no verdict)
# full:     tmux new -d -s g_funnel_f_r27_p27q "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r27/p27q/run.sh full'"
# reduced:  bash run.sh reduced   (one pattern per d; only if Eric chooses the reduced scope)
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r27/p27q
export P25Q_DIR=$R/code P25N_DIR=$R/code P24_DIR=$R/r24 R19_PROBES=$R/r19 MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
MODE=${1:-full}
case "$MODE" in
  smoke)   O=$R/smoke;       FLAG="--smoke --patterns F1a F3a"; TD=5m;  TR=12m ;;
  reduced) O=$R/out_reduced; FLAG="--patterns F1a F3a F2a";     TD=8m;  TR=30m ;;
  full)    O=$R/out;         FLAG="";                           TD=12m; TR=50m ;;
  *) echo "usage: run.sh smoke|reduced|full"; exit 2 ;;
esac
mkdir -p $O $R/mpl $R/tmp
cd $O
# A result left by an earlier attempt must never be read as this run's verdict: stop instead of overwriting.
[ -e $O/p27q_finegrid.json ] && { echo "$O/p27q_finegrid.json exists: move the old attempt away first"; exit 1; }
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
{
  echo "START $MODE $(date -Is)"
  python -B $R/code/p27q_finegrid.py count || { echo "STOPPED at count"; exit 1; }
  /usr/bin/time -f "TIME data wall=%e user=%U sys=%S" timeout $TD \
    python -B $R/code/p27q_finegrid.py data $FLAG --procs 16 --tracks $O/tracks
  rc=$?; echo "EXIT data $rc"; [ $rc -eq 0 ] || { echo "STOPPED at data"; exit $rc; }
  /usr/bin/time -f "TIME run wall=%e user=%U sys=%S" timeout $TR \
    python -B $R/code/p27q_finegrid.py run $FLAG --procs 16 --tracks $O/tracks --out $O/p27q_finegrid.json --p25q-json $R/code/p25q_pattern.json
  rc=$?; echo "EXIT run $rc"   # rc 3 = the D3 regression failed; on a timeout the JSON holds the patterns that finished (order D3, F1a, F3a, F2a, F1b, F3b, F2b)
  # read out only after a clean finish or a timeout (124); any other failure leaves the partial JSON unread
  if [ -e $O/p27q_finegrid.json ] && { [ $rc -eq 0 ] || [ $rc -eq 124 ]; }; then
    python -B $R/code/p27q_finegrid.py readout --out $O/p27q_finegrid.json | tee $O/p27q_readout.txt
    rr=${PIPESTATUS[0]}; echo "EXIT readout $rr"; [ $rr -eq 0 ] || rc=$rr
  else
    echo "no readout (run rc=$rc)"
  fi
  echo "END rc=$rc $(date -Is)"
  exit $rc
} 2>&1 | tee -a $O/p27q_finegrid.log
exit ${PIPESTATUS[0]}
