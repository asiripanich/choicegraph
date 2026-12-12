#!/bin/bash
# Time ActivitySim's tour_mode_choice_simulate step: model x mode x scale x reps.
# Appends JSON lines to results/asim_runs.jsonl
B=/home/user/bench; EX=/home/user/asim/mtc/prototype_mtc
mkdir -p $B/results
REPS=${REPS:-3}
for scale in ${SCALES:-x1 x10 x40}; do
  if [ $scale = x1 ]; then SRC=$B/asim/out_5k; DATA=$EX/data; else SRC=$B/asim/out_$scale; DATA=$B/data_$scale; fi
  for model in ${MODELS:-lite full}; do
    EXTRA=""; [ $model = lite ] && EXTRA=$B/asim/configs_lite
    for mode in ${MODES:-legacy sharrow}; do
      for r in $(seq 1 $REPS); do
        CAP=0; [ $model = lite ] && [ $mode = legacy ] && [ $r = 1 ] && CAP=1
        RUN=$B/runs/${model}_${scale}_${mode}_$r
        J=$($B/scripts/run_asim_step.sh $SRC $DATA $mode $RUN $CAP $EXTRA)
        echo "{\"framework\":\"activitysim\",\"model\":\"$model\",\"scale\":\"$scale\",\"mode\":\"$mode\",\"rep\":$r,\"result\":$J}" | tee -a $B/results/asim_runs.jsonl
        [ $CAP = 0 ] && rm -rf $RUN/pipeline.parquetpipeline
      done
    done
  done
done
