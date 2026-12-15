#!/usr/bin/env bash
# Register one ephemeral runner with GitHub, run one job, deregister, exit.
#
# Environment:
#   ACCESS_TOKEN   a token that may register runners on REPO (see README.md); used to
#                  ask GitHub for a fresh registration token on every start
#   RUNNER_TOKEN   instead of ACCESS_TOKEN: a registration token you made by hand
#                  (valid for one hour, so good for a first test only)
#   REPO           owner/name, default asiripanich/choicegraph
#   RUNNER_LABELS  default choicegraph (GitHub adds self-hosted, Linux and X64/ARM64)
#   RUNNER_NAME    default a name made from the host and a random suffix
set -euo pipefail

repo="${REPO:-asiripanich/choicegraph}"
labels="${RUNNER_LABELS:-choicegraph}"
name="${RUNNER_NAME:-docker-$(hostname)-$RANDOM}"

if [ -z "${RUNNER_TOKEN:-}" ]; then
  : "${ACCESS_TOKEN:?set ACCESS_TOKEN (or RUNNER_TOKEN); see scripts/ci_runner/README.md}"
  RUNNER_TOKEN=$(curl -fsS -X POST \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" \
    -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/${repo}/actions/runners/registration-token" | jq -r .token)
fi
unset ACCESS_TOKEN  # jobs run as this user; keep the long-lived token out of their reach

cd /home/runner/actions-runner
./config.sh --unattended --ephemeral --replace \
  --url "https://github.com/${repo}" \
  --token "${RUNNER_TOKEN}" \
  --name "${name}" \
  --labels "${labels}" \
  --work _work
unset RUNNER_TOKEN

exec ./run.sh
