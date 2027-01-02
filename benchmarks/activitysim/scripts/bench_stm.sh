#!/bin/bash
# choicegraph timings: scales x1 x10 x40, 3 reps each, appended to results/stm_runs.jsonl
# as variant "package". Rep 1 also writes probabilities for the check against ActivitySim.
# The "snapshot" and "tuned" rows in the results came from the stmchoice copies that were
# benchmarked first; they are in git history (see the README), not in this folder.
# PY overrides the Python to use (default: python).
set -e
cd "$(dirname "$0")/.."
export PYTHONPATH="$(cd ../.. && pwd)"
VARIANT=package
SPEC=choicegraph_spec/tour_mode_mtc_lite.yaml
PY=${PY:-python}
for scale in x1 x10 x40; do
  for rep in 1 2 3; do
    extra=""; [ $rep = 1 ] && extra="--probs results/stm_probs_${VARIANT}_${scale}.parquet"
    out=$($PY scripts/run_lite_choicegraph.py inputs/$scale inputs/skims_stm $SPEC --simulate $extra)
    echo "{\"variant\": \"$VARIANT\", \"scale\": \"$scale\", \"rep\": $rep, \"res\": $out}" | tee -a results/stm_runs.jsonl
  done
  $PY scripts/compare_probabilities.py inputs/$scale/asim_probs.parquet results/stm_probs_${VARIANT}_${scale}.parquet > results/probcheck_${VARIANT}_${scale}.json
done
