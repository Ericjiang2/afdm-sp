#!/bin/bash
# p27r_repair launcher (request ideas/r27/requests/p27r_repair.md). NOT to be run before Eric approves.
# Layout expected on deinlab (same code folders as p25q, see ideas/r25/probes/p25q_pattern/run.sh and its DONE.md):
#   $R/code/p27r_repair.py  $R/code/p27q_finegrid.py  $R/code/p27q_select.py  $R/code/p25q_pattern.py  $R/code/p25n_phase.py  $R/code/p25q_pattern.json
#   $R/r24/p24_cheb_est.py    $R/r19/  (= ideas/r19/fable/probes/*.py and what they import, as for p25q)
# smoke:    bash run.sh smoke     (D3 on 1 old seed + R22, R21 on 1 tuning and 1 held-out track; own folder; no verdict)
# full:     tmux new -d -s g_funnel_f_r27_p27r "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r27/p27r/run.sh full'"
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r27/p27r
export P27Q_DIR=$R/code P25Q_DIR=$R/code P25N_DIR=$R/code P24_DIR=$R/r24 R19_PROBES=$R/r19 MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
MODE=${1:-full}
case "$MODE" in
  smoke)   O=$R/smoke;       FLAG="--smoke --patterns R22 R21"; TD=5m;  TR=12m ;;
  full)    O=$R/out;         FLAG="";                           TD=10m; TR=70m ;;
  *) echo "usage: run.sh smoke|full"; exit 2 ;;
esac
mkdir -p $O $R/mpl $R/tmp
cd $O
# A result left by an earlier attempt must never be read as this run's verdict: stop instead of overwriting.
[ -e $O/p27r_repair.json ] && { echo "$O/p27r_repair.json exists: move the old attempt away first"; exit 1; }
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
{
  echo "START $MODE $(date -Is)"
  python -B $R/code/p27r_repair.py count || { echo "STOPPED at count"; exit 1; }
  /usr/bin/time -f "TIME data wall=%e user=%U sys=%S" timeout $TD \
    python -B $R/code/p27r_repair.py data $FLAG --procs 16 --tracks $O/tracks
  rc=$?; echo "EXIT data $rc"; [ $rc -eq 0 ] || { echo "STOPPED at data"; exit $rc; }
  /usr/bin/time -f "TIME run wall=%e user=%U sys=%S" timeout $TR \
    python -B $R/code/p27r_repair.py run $FLAG --procs 16 --tracks $O/tracks --out $O/p27r_repair.json --p25q-json $R/code/p25q_pattern.json
  rc=$?; echo "EXIT run $rc"   # rc 3 = the D3 regression failed; on a timeout the JSON holds the patterns that finished (order D3, R22, R21, R23, F3b)
  # read out only after a clean finish or a timeout (124); any other failure leaves the partial JSON unread
  if [ -e $O/p27r_repair.json ] && { [ $rc -eq 0 ] || [ $rc -eq 124 ]; }; then
    python -B $R/code/p27r_repair.py readout --out $O/p27r_repair.json | tee $O/p27r_readout.txt
    rr=${PIPESTATUS[0]}; echo "EXIT readout $rr"; [ $rr -eq 0 ] || rc=$rr
  else
    echo "no readout (run rc=$rc)"
  fi
  echo "END rc=$rc $(date -Is)"
  exit $rc
} 2>&1 | tee -a $O/p27r_repair.log
exit ${PIPESTATUS[0]}
