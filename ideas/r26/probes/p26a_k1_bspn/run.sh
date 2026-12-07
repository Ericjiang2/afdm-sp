#!/bin/bash
# p26a_k1_bspn launcher (request ideas/r26/requests/p26a_k1_bspn.md): <= 16 workers, no GPU, timeout 20m.
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r26
export PYTHONPATH=$R:$R/p26a
MODE=${1:-all}
mkdir -p $R/p26a/out
cd $R/p26a/out
command -v python >/dev/null || { echo "conda env not active"; exit 1; }

{
  echo "START p26a $MODE $(date -Is)"
  if [ "$MODE" = smoke ] || [ "$MODE" = all ]; then
    [ -e $R/p26a/out/p26a_smoke.json ] && rm -f $R/p26a/out/p26a_smoke.json
    /usr/bin/time -f "TIME smoke wall=%e user=%U sys=%S" timeout 6m \
      python -B $R/p26a/p26a_k1_bspn.py smoke --k1-json $R/k1_summary.json --workers 16 --out $R/p26a/out/p26a_smoke.json
    rc=$?; echo "EXIT smoke $rc"
    [ $rc -eq 0 ] || { echo "STOPPED: p26a smoke failed to reproduce k1_summary.json"; exit $rc; }
  fi

  if [ "$MODE" = full ] || [ "$MODE" = all ]; then
    [ -e $R/p26a/out/p26a_out.json ] && { echo "p26a_out.json already exists"; exit 1; }
    /usr/bin/time -f "TIME run wall=%e user=%U sys=%S" timeout 20m \
      python -B $R/p26a/p26a_k1_bspn.py run --workers 16 --n-tune 16 --n-eval 220 --n-clutter-off 80 --out $R/p26a/out/p26a_out.json
    rc=$?; echo "EXIT run $rc"
    if [ $rc -eq 0 ] && [ -e $R/p26a/out/p26a_out.json ]; then
      python -B $R/p26a/p26a_k1_bspn.py readout --out $R/p26a/out/p26a_out.json > $R/p26a/out/p26a_readout.txt
      cat $R/p26a/out/p26a_readout.txt
    fi
    echo "END p26a rc=$rc $(date -Is)"
    exit $rc
  fi
} 2>&1 | tee -a $R/p26a/out/p26a_run.log
exit ${PIPESTATUS[0]}
