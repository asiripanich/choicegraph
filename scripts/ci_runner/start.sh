#!/usr/bin/env bash
# Start CI runners on this machine, each in its own Docker container. A container takes
# one job and is deleted; the loop then starts a fresh one. Stop with Ctrl-C, which also
# removes the containers.
#
#     scripts/ci_runner/start.sh               # one runner (jobs queue and run in turn)
#     RUNNERS=2 scripts/ci_runner/start.sh     # two jobs at once
#
# GitHub access comes from the `gh` CLI's own login and stays on this machine: each
# container gets only a one-hour registration token, on its standard input. To use a
# narrower token than gh's login, set ACCESS_TOKEN (see README.md; never commit it).
#
# Other settings: REPO (default asiripanich/choicegraph), RUNNER_LABELS, and, per
# container, RUNNER_CPUS (a whole number; default: Docker's CPUs divided by RUNNERS)
# and RUNNER_MEMORY (for example 8g; unset means no limit).
#
# Four Docker volumes keep files between containers, and are shared by all runners at
# once: uv's download cache, the Python builds, choicegraph's compiled kernels (so
# a job does not compile them again; processes lock a kernel while they compile it), and
# main's test record (scripts/ci_tests.py), which lets a pull request run only the tests
# its change affects.
#
# Written for the bash 3.2 that macOS ships.
set -euo pipefail

cd "$(dirname "$0")"
repo="${REPO:-asiripanich/choicegraph}"
runners="${RUNNERS:-1}"
image=choicegraph-ci-runner
session="choicegraph-ci-$$"

command -v gh >/dev/null || { echo "the GitHub CLI (gh) is needed; see README.md" >&2; exit 1; }

registration_token() {
  # gh reads GH_TOKEN from the environment, so no token shows in `ps`.
  if [ -n "${ACCESS_TOKEN:-}" ]; then
    GH_TOKEN="$ACCESS_TOKEN" gh api -X POST "repos/${repo}/actions/runners/registration-token" --jq .token
  else
    gh api -X POST "repos/${repo}/actions/runners/registration-token" --jq .token
  fi
}

# Fail now, with gh's own message, when GitHub refuses, instead of retrying forever.
registration_token >/dev/null

docker build -q -t "$image" .

# Each container gets an equal share of the CPUs Docker has, and its pytest starts that
# many workers (pytest-xdist reads PYTEST_XDIST_AUTO_NUM_WORKERS; it would otherwise
# start one per CPU of the whole machine, in every container at once). Jobs that share
# the CPUs this way don't slow each other down much, and the quick tests' limit counts
# CPU time, which a busy machine does not stretch.
ncpu=$(docker info --format '{{.NCPU}}')
cpus="${RUNNER_CPUS:-$((ncpu / runners))}"
[ "$cpus" -ge 1 ] 2>/dev/null || cpus=1
limits=(--cpus "$cpus" -e "PYTEST_XDIST_AUTO_NUM_WORKERS=$cpus")
[ -z "${RUNNER_MEMORY:-}" ] || limits+=(--memory "$RUNNER_MEMORY")
echo "starting $runners runner(s) with $cpus CPU(s) each of the $ncpu Docker has"
if [ "$((cpus * runners))" -gt "$ncpu" ]; then
  echo "note: $runners x $cpus CPUs is more than the $ncpu Docker has; jobs will share CPUs and run slower" >&2
elif [ "$((cpus * runners))" -lt "$ncpu" ] && [ -z "${RUNNER_CPUS:-}" ]; then
  echo "note: $((ncpu - cpus * runners)) of Docker's CPUs stay unused; a multiple of $runners CPUs (Docker Desktop > Settings > Resources) uses them all" >&2
fi

worker() {
  local n=0 token
  while true; do
    n=$((n + 1))
    if token=$(registration_token); then
      # No capabilities, no way to gain any, no Docker socket and no folder of this
      # machine. ${limits[@]+...} because bash 3.2 calls an empty array unset.
      printf '%s\n' "$token" | docker run --rm -i --init \
        --name "${session}-$1-$n" --label "choicegraph-ci=${session}" \
        --cap-drop ALL --security-opt no-new-privileges --pids-limit 4096 \
        ${limits[@]+"${limits[@]}"} \
        -e REPO -e RUNNER_LABELS \
        -v choicegraph-ci-uv:/home/runner/.cache/uv \
        -v choicegraph-ci-uv-python:/home/runner/.cache/uv-python \
        -v choicegraph-ci-kernels:/home/runner/.cache/choicegraph \
        -v choicegraph-ci-testmon:/home/runner/.cache/choicegraph-testmon \
        "$image" || echo "runner $1 stopped with status $?"
    else
      echo "runner $1: GitHub gave no registration token"
    fi
    token=""
    echo "runner $1: starting a new one in 10 s"
    sleep 10
  done
}

remove_containers() {
  local ids
  ids=$(docker ps -aq --filter "label=choicegraph-ci=${session}")
  [ -z "$ids" ] || docker rm -f $ids >/dev/null 2>&1 || true
}

cleanup() {
  trap - INT TERM HUP EXIT
  echo "stopping: removing this session's runner containers"
  # Workers first, so that none starts another container; then the containers, twice,
  # for one that was being created at that moment.
  [ -z "$(jobs -p)" ] || kill $(jobs -p) 2>/dev/null || true
  remove_containers
  sleep 2
  remove_containers
  echo "containers left: $(docker ps -aq --filter "label=choicegraph-ci=${session}" | wc -l | tr -d ' ')"
  exit 0
}
trap cleanup INT TERM HUP EXIT

for i in $(seq "$runners"); do
  worker "$i" &
done
wait
