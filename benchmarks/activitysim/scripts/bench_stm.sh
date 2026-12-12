#!/bin/bash
# choicegraph / stmchoice timings: scales x1 x10 x40, 3 reps each, appended to results/stm_runs.jsonl.
# Rep 1 also writes probabilities for the check against ActivitySim.
# usage: bench_stm.sh [snapshot|tuned|package]
#   snapshot = the prototype as copied, plus skim_back
#   tuned    = snapshot plus two lookup fixes
#   package  = the choicegraph package at the top of this repository
# PY overrides the Python to use (default: python).
set -e
cd "$(dirname "$0")/.."
VARIANT=${1:-snapshot}
if [ "$VARIANT" = tuned ] && [ ! -d stmchoice_tuned ]; then
  # Build the tuned copy from the snapshot plus stmchoice_tuned.patch.
  cp -r stmchoice_snapshot stmchoice_tuned
  (cd stmchoice_tuned && patch -p1 < ../stmchoice_tuned.patch)
fi
if [ "$VARIANT" = package ]; then
  # choicegraph, with the od./do. spec
  export PYTHONPATH="$(cd ../.. && pwd)" CG_PACKAGE=choicegraph
  SPEC=choicegraph_spec/tour_mode_mtc_lite.yaml
else
  # the historical stmchoice copies, with the skim./skim_back. spec they were benchmarked with
  export PYTHONPATH="$PWD/stmchoice_$VARIANT" CG_PACKAGE=stmchoice
  SPEC=stmchoice_spec/tour_mode_mtc_lite.yaml
fi
PY=${PY:-python}
for scale in x1 x10 x40; do
  for rep in 1 2 3; do
    extra=""; [ $rep = 1 ] && extra="--probs results/stm_probs_${VARIANT}_${scale}.parquet"
    out=$($PY scripts/run_stm.py inputs/$scale inputs/skims_stm $SPEC --simulate $extra)
    echo "{\"variant\": \"$VARIANT\", \"scale\": \"$scale\", \"rep\": $rep, \"res\": $out}" | tee -a results/stm_runs.jsonl
  done
  $PY scripts/compare_probs.py inputs/$scale/asim_probs.parquet results/stm_probs_${VARIANT}_${scale}.parquet > results/probcheck_${VARIANT}_${scale}.json
done
