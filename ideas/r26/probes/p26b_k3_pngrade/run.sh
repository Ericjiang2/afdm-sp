#!/bin/bash
# p26b_k3_pngrade launcher (request ideas/r26/requests/p26b_k3_pngrade.md): <= 16 workers, no GPU, timeout 18m.
set -uo pipefail
R=/data/guoyikun/tmp/funnel_f_r26
export PYTHONPATH=$R:$R/p26b
MODE=${1:-all}
mkdir -p $R/p26b/out
cd $R/p26b/out
command -v python >/dev/null || { echo "conda env not active"; exit 1; }

{
  echo "START p26b $MODE $(date -Is)"
  if [ "$MODE" = smoke ] || [ "$MODE" = all ]; then
    [ -e $R/p26b/out/p26b_smoke.json ] && rm -f $R/p26b/out/p26b_smoke.json
    /usr/bin/time -f "TIME smoke wall=%e user=%U sys=%S" timeout 6m \
      python -B $R/p26b/p26b_k3_pngrade.py smoke --k3-json $R/k3_summary.json --workers 16 --out $R/p26b/out/p26b_smoke.json
    rc=$?; echo "EXIT smoke $rc"
    [ $rc -eq 0 ] || { echo "STOPPED: p26b smoke failed to reproduce k3_summary.json"; exit $rc; }
  fi

  if [ "$MODE" = full ] || [ "$MODE" = all ]; then
    [ -e $R/p26b/out/p26b_out.json ] && { echo "p26b_out.json already exists"; exit 1; }
    /usr/bin/time -f "TIME run wall=%e user=%U sys=%S" timeout 18m \
      python -B $R/p26b/p26b_k3_pngrade.py run --workers 16 --n-tune 16 --n-eval 80 --out $R/p26b/out/p26b_out.json
    rc=$?; echo "EXIT run $rc"
    if [ $rc -eq 0 ] && [ -e $R/p26b/out/p26b_out.json ]; then
      python -B $R/p26b/p26b_k3_pngrade.py readout --out $R/p26b/out/p26b_out.json > $R/p26b/out/p26b_readout.txt
      cat $R/p26b/out/p26b_readout.txt
    fi
    echo "END p26b rc=$rc $(date -Is)"
    exit $rc
  fi
} 2>&1 | tee -a $R/p26b/out/p26b_run.log
exit ${PIPESTATUS[0]}
