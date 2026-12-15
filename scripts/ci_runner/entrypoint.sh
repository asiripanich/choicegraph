#!/usr/bin/env bash
# Register one ephemeral runner with GitHub, run one job, exit.
#
# Standard input: one line, a runner registration token (valid for one hour; it can
# only register a runner on REPO). start.sh makes it on the host and pipes it in, so no
# long-lived token ever enters the container, and the registration token is in no
# environment, where a job could read it from /proc/1/environ.
#
# Environment:
#   REPO           owner/name, default asiripanich/choicegraph
#   RUNNER_LABELS  default choicegraph (GitHub adds self-hosted, Linux and X64/ARM64)
#   RUNNER_NAME    default a name made from the host and a random suffix
set -euo pipefail

repo="${REPO:-asiripanich/choicegraph}"
labels="${RUNNER_LABELS:-choicegraph}"
name="${RUNNER_NAME:-docker-$(hostname)-$RANDOM}"

token=""
IFS= read -r token || true
if [ -z "$token" ]; then
  echo "no registration token on standard input; start this image with scripts/ci_runner/start.sh" >&2
  exit 1
fi

cd /home/runner/actions-runner
./config.sh --unattended --ephemeral --replace \
  --url "https://github.com/${repo}" \
  --token "${token}" \
  --name "${name}" \
  --labels "${labels}" \
  --work _work
unset token

exec ./run.sh
