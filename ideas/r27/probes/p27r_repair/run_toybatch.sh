#!/bin/bash
# p27t_toybatch launcher (request ideas/r27/requests/p27t_toybatch.md). Synthetic users only; no track is generated or read.
# Layout on deinlab: the p27r upload list (see probes/p27r_repair/run.sh) plus p27t_toybatch.py and toy_refgauge.py in $R/code:
#   $R/code/{p27t_toybatch.py,toy_refgauge.py,p27r_repair.py,p27q_finegrid.py,p27q_select.py,p25q_pattern.py,p25n_phase.py}  $R/r24/p24_cheb_est.py  $R/r19/
# smoke: bash run_toybatch.sh smoke   (2 draws per pattern)     full: bash run_toybatch.sh full   (100 draws per pattern)
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r27/p27t
export P27Q_DIR=$R/code P25Q_DIR=$R/code P25N_DIR=$R/code P24_DIR=$R/r24 R19_PROBES=$R/r19 MPLCONFIGDIR=$R/mpl TMPDIR=$R/tmp
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
MODE=${1:-full}
case "$MODE" in
  smoke) O=$R/smoke; ARGS="--draws 2 --seed 27590000"; TR=6m ;;
  full)  O=$R/out;   ARGS="--draws 100 --seed 27500000"; TR=30m ;;
  *) echo "usage: run_toybatch.sh smoke|full"; exit 2 ;;
esac
mkdir -p $O $R/mpl $R/tmp
cd $R/code
[ -e $O/p27t_toybatch.json ] && { echo "$O/p27t_toybatch.json exists: move the old attempt away first"; exit 1; }
command -v python >/dev/null || { echo "conda env not active"; exit 1; }
{
  echo "START $MODE $(date -Is)"
  /usr/bin/time -f "TIME run wall=%e user=%U sys=%S" timeout $TR python -B $R/code/p27t_toybatch.py run --out $O/p27t_toybatch.json --procs 16 $ARGS
  rc=$?; echo "EXIT run $rc"
  if [ $rc -eq 0 ]; then
    python -B $R/code/p27t_toybatch.py readout --out $O/p27t_toybatch.json | tee $O/p27t_readout.txt
    rr=${PIPESTATUS[0]}; echo "EXIT readout $rr"; [ $rr -eq 0 ] || rc=$rr
  fi
  echo "END rc=$rc $(date -Is)"
  exit $rc
} 2>&1 | tee -a $O/p27t_toybatch.log
exit ${PIPESTATUS[0]}
