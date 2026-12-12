#!/bin/bash
# usage: run_asim_step.sh PIPELINE_SRC_DIR DATA_DIR MODE(legacy|sharrow) RUN_DIR CAPTURE(0/1) [extra config dir to put first]
set -e
SRC=$1; DATA=$2; MODE=$3; RUN=$4; CAP=$5; EXTRA=$6
B=/home/user/bench; EX=/home/user/asim/mtc/prototype_mtc
rm -rf "$RUN"; mkdir -p "$RUN"
cp -r "$SRC/pipeline.parquetpipeline" "$RUN/"
CFG=()
[ -n "$EXTRA" ] && CFG+=(-c "$EXTRA")
CFG+=(-c $B/asim/configs_step_$MODE -c $EX/configs)
P=()
[ "$MODE" = sharrow ] && P+=(--persist-sharrow-cache)
$B/../asimenv/bin/python $B/scripts/run_asim_step.py "$RUN" "$CAP" -- "${CFG[@]}" -d "$DATA" -o "$RUN" "${P[@]}" > "$RUN/stdout.log" 2>&1
tail -1 "$RUN/stdout.log"
