#!/usr/bin/env bash
# ActivitySim reference runs for the parity checks. Outputs go to activitysim/runs/<name>/.
# Each full run takes about 95 s on one core.
#
#   ./run_activitysim.sh chain [N=10]   independent runs ind1..indN, for the chain-level check
#   ./run_activitysim.sh steps          seed0..seed9 with checkpoints, plus the traced and
#                                       sample-table runs that the step-level checks read
#
# ActivitySim's random streams for seeds 0, 1, 2 ... are strongly correlated, so ten runs with
# consecutive seeds understate run-to-run noise. The chain runs use seed k * 390451572 instead,
# which gives independent runs. The step-level checks only need ActivitySim's choosers and
# choices, so consecutive seeds are fine there.
#
# PARALLEL (default 3) sets how many runs go at once.
set -euo pipefail
cd "$(dirname "$0")"
EX=activitysim/prototype_mtc
RUNS=activitysim/runs
PAR=${PARALLEL:-3}
[ -d "$EX" ] || { echo "run ./fetch_activitysim.sh first"; exit 1; }
mkdir -p "$RUNS"

UPTO_LOCATION="initialize_landuse initialize_households compute_accessibility school_location workplace_location"
UPTO_MODE="$UPTO_LOCATION auto_ownership_simulate free_parking cdap_simulate mandatory_tour_frequency"
UPTO_MODE="$UPTO_MODE mandatory_tour_scheduling joint_tour_frequency joint_tour_composition joint_tour_participation"
UPTO_TOURS="$UPTO_MODE joint_tour_destination joint_tour_scheduling non_mandatory_tour_frequency"
UPTO_TOURS="$UPTO_TOURS non_mandatory_tour_destination non_mandatory_tour_scheduling tour_mode_choice_simulate"
UPTO_SUBTOURS="$UPTO_TOURS atwork_subtour_frequency atwork_subtour_destination atwork_subtour_scheduling"

# one NAME SEED [setting:_value ...] [models: STEP ...]   ("_" stands for the space after the colon)
one() {
  local name=$1 seed=$2; shift 2
  local d="$RUNS/$name"; mkdir -p "$d/cfg"
  { echo "rng_base_seed: $seed"; echo "inherit_settings: True"
    local in_models=0
    for a in "$@"; do
      if [ "$a" = "models:" ]; then echo "models:"; in_models=1
      elif [ $in_models = 1 ]; then echo "  - $a"
      else echo "${a//:_/: }"; fi
    done; } > "$d/cfg/settings.yaml"
  local start=$(date +%s)
  OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 NUMBA_NUM_THREADS=1 \
    activitysim run -c "$d/cfg" -c "$EX/configs" -d "$EX/data" -o "$d" > "$d/run.log" 2>&1
  echo "{\"seed\": $seed, \"wall_s\": $(( $(date +%s) - start ))}" > "$d/timing.json"
  echo "$name done"
}

jobs_chain() { for k in $(seq 1 "${1:-10}"); do echo "ind$k $((k * 390451572))"; done; }
jobs_steps() {
  for s in $(seq 0 9); do echo "seed$s $s"; done
  echo "D_samples 0 want_dest_choice_sample_tables:_True"
  for s in 1 2 3 4 5; do echo "D_wsample_s$s $s want_dest_choice_sample_tables:_True models: $UPTO_LOCATION"; done
  echo "trace 0 trace_hh_id:_304071 models: $UPTO_TOURS"
  echo "trace_A 0 trace_hh_id:_2025189 models: $UPTO_MODE"
  echo "trace_A_2518598 0 trace_hh_id:_2518598 models: $UPTO_MODE"
  echo "trace_B1 0 trace_hh_id:_1402915 models: $UPTO_SUBTOURS"
  echo "trace_B2 0 trace_hh_id:_2677217 models: $UPTO_SUBTOURS"
  echo "trace_B3 0 trace_hh_id:_2223530 models: $UPTO_SUBTOURS"
  echo "trace_C 0 trace_hh_id:_1931978"
}

export -f one; export EX RUNS
case "${1:-}" in
  chain) jobs_chain "${2:-10}" ;;
  steps) jobs_steps ;;
  *) echo "usage: $0 chain [N] | steps"; exit 1 ;;
esac | xargs -P "$PAR" -L 1 bash -c 'one "$@"' _
