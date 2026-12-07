#!/bin/bash
# p27g_girth launcher (request ideas/r27/requests/p27g_girth.md). Self-contained NumPy, no GPU, 8 processes.
# Upload this folder to /data/guoyikun/tmp/funnel_f_r27/p27g/ (p27g_girth.py, run.sh).
# smoke: bash run.sh smoke   (200 realizations, own seed, own folder, no verdict to be read)
# full:  tmux new -d -s g_funnel_f_r27_p27g "bash -lc 'conda activate AFDM && bash /data/guoyikun/tmp/funnel_f_r27/p27g/run.sh full'"
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r27/p27g
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 TMPDIR=$R/tmp
MODE=${1:-full}
case "$MODE" in
  smoke) O=$R/smoke; ARGS="--paths 6 --realizations 200 --seed 27990000"; RO="--min-group 5"; TR=5m ;;
  full)  O=$R/out;   ARGS="--paths 6 4 --realizations 8000 --seed 27100000"; RO="";            TR=25m ;;
  *) echo "usage: run.sh smoke|full"; exit 2 ;;
esac
mkdir -p $O $R/tmp
cd $O
[ -e $O/p27g_girth.json ] && { echo "$O/p27g_girth.json exists: move the old attempt away first"; exit 1; }
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
{
  echo "START $MODE $(date -Is)"
  /usr/bin/time -f "TIME run wall=%e user=%U sys=%S" timeout $TR python -B $R/p27g_girth.py run --out $O/p27g_girth.json --procs 8 $ARGS
  rc=$?; echo "EXIT run $rc"
  if [ $rc -eq 0 ]; then
    python -B $R/p27g_girth.py readout --out $O/p27g_girth.json $RO | tee $O/p27g_readout.txt
    rr=${PIPESTATUS[0]}; echo "EXIT readout $rr"; [ $rr -eq 0 ] || rc=$rr
  else
    echo "no readout (run rc=$rc)"
  fi
  echo "END rc=$rc $(date -Is)"
  exit $rc
} 2>&1 | tee -a $O/p27g_girth.log
exit ${PIPESTATUS[0]}
