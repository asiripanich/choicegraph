#!/usr/bin/env bash
# Start CI runners on this machine, each in its own Docker container. A container takes
# one job and is deleted; the loop then starts a fresh one. Stop with Ctrl-C.
#
#     export ACCESS_TOKEN=...                  # see README.md; never commit it
#     scripts/ci_runner/start.sh               # one runner (jobs queue and run in turn)
#     RUNNERS=2 scripts/ci_runner/start.sh     # two jobs at once
#
# Other settings: REPO (default asiripanich/choicegraph), RUNNER_LABELS, and, per
# container, RUNNER_CPUS and RUNNER_MEMORY (for example 3 and 8g; unset means no limit).
set -euo pipefail

cd "$(dirname "$0")"
: "${ACCESS_TOKEN:?set ACCESS_TOKEN first; see README.md}"
runners="${RUNNERS:-1}"
image=choicegraph-ci-runner

docker build -q -t "$image" .

limits=()
[ -z "${RUNNER_CPUS:-}" ] || limits+=(--cpus "$RUNNER_CPUS")
[ -z "${RUNNER_MEMORY:-}" ] || limits+=(--memory "$RUNNER_MEMORY")

worker() {
  # Bare -e NAME passes the value from this shell, so no token shows in `ps`.
  while true; do
    docker run --rm "${limits[@]}" \
      -e ACCESS_TOKEN -e REPO -e RUNNER_LABELS \
      -v choicegraph-ci-uv:/home/runner/.cache/uv \
      -v choicegraph-ci-uv-python:/home/runner/.cache/uv-python \
      "$image" || echo "runner $1 stopped with status $?; starting a new one in 10 s"
    sleep 10
  done
}

trap 'kill 0' INT TERM
for i in $(seq "$runners"); do
  worker "$i" &
done
wait
