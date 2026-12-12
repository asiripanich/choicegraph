#!/usr/bin/env bash
# Fetch ActivitySim's prototype_mtc example (configs + 25-zone data) into activitysim/.
# Needs ActivitySim on PATH (tested with 1.6.0: pip install activitysim==1.6.0).
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p activitysim
if [ ! -d activitysim/prototype_mtc ]; then
  (cd activitysim && activitysim create -e prototype_mtc -d .)
fi
echo "example in $(pwd)/activitysim/prototype_mtc"
