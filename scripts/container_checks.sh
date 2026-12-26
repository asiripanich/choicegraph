#!/usr/bin/env bash
# Run CI's checks (.github/workflows/tests.yml) in Linux Docker containers, or
# directly on this machine where Docker can't be used (a cloud machine, say).
# CI lints on Python 3.11 (the floor in pyproject.toml) and tests a PR on 3.11 and main on 3.11 to 3.14 (Windows: 3.11 and 3.14, macOS, on main only: 3.14); docs build on 3.11.
#
#     scripts/container_checks.sh              # lint and tests on 3.11
#     scripts/container_checks.sh 3.13 3.14    # tests on other versions
#     CHECKS_NATIVE=1 scripts/container_checks.sh    # skip Docker
#
# Each job runs on a copy of the checkout (tracked and new files, not ignored ones),
# so it sees what CI would see and writes nothing back. Extra pytest options go in
# PYTEST_ARGS (add --cov to measure coverage, which CI does only in a manual job). Both ways need git and use this
# machine's architecture; CI's runners are x86_64
# (DOCKER_DEFAULT_PLATFORM=linux/amd64 emulates them, much more slowly).
# Without Docker the script needs uv, which fetches a missing Python version.
set -euo pipefail

cd "$(dirname "$0")/.."
jobs=("$@")
[ ${#jobs[@]} -gt 0 ] || jobs=(3.11)

# Keep these in step with tests.yml.
steps_for() {
  case "$1" in
    3.11) printf '%s\n' "ruff check ." "ruff format --check ." "mypy" "mypy --platform win32" "pytest -q -rs --runslow ${PYTEST_ARGS:-}" ;;
    3.12 | 3.13 | 3.14) printf '%s\n' "pytest -q -rs --runslow ${PYTEST_ARGS:-}" ;;
    *) echo "choose Python 3.11, 3.12, 3.13 or 3.14, not $1" >&2; return 1 ;;
  esac
}

# What each job does, in a container or not: unpack the files from stdin into the
# empty folder $WORK, then run every step, even after one fails.
inside='
mkdir -p "$WORK" && cd "$WORK" && tar -xf - && git init -q && git add -A || exit 1
uv sync --locked -q || exit 1
echo "$(uname -sm), $(uv run python --version), $(uv --version)"
failed=0
while IFS= read -r step; do
  echo "--- $step"
  if uv run $step </dev/null; then echo "PASS: $step"; else echo "FAIL: $step"; failed=1; fi
done <<<"$STEPS"
exit $failed
'

# The checkout's files as a tar stream. ls-files lists deleted files until the
# deletion is staged, so drop those.
files() {
  git ls-files -z --cached --others --exclude-standard |
    while IFS= read -r -d '' f; do [ ! -e "$f" ] || printf '%s\0' "$f"; done |
    COPYFILE_DISABLE=1 tar --no-xattrs --null -T - -cf -
}

build_image() {
  docker build -q -t "choicegraph-checks:py$1" - >/dev/null <<DOCKERFILE
FROM python:$1-bookworm
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy CHOICEGRAPH_CACHE=/tmp/choicegraph-cache
DOCKERFILE
}

# run_docker VERSION STEPS
run_docker() {
  files | docker run --rm -i -e STEPS="$2" -e WORK=/work -e UV_PYTHON="$1" \
    -v choicegraph-uv-cache:/root/.cache/uv "choicegraph-checks:py$1" bash -c "$inside"
}

# run_native VERSION STEPS: the same in a temporary folder with its own environment.
run_native() {
  local tmp result=0
  tmp=$(mktemp -d)
  files | (
    unset UV_PROJECT_ENVIRONMENT VIRTUAL_ENV
    STEPS="$2" WORK="$tmp/work" UV_PYTHON="$1" CHOICEGRAPH_CACHE="$tmp/cache" bash -c "$inside"
  ) || result=$?
  rm -rf "$tmp"
  return $result
}

docker=yes
if [ -n "${CHECKS_NATIVE:-}" ]; then
  docker=
elif ! docker info >/dev/null 2>&1; then
  echo "Docker isn't available, so the checks run directly on this machine."
  docker=
fi

summary=()
status=0
for py in "${jobs[@]}"; do
  steps=$(steps_for "$py")
  echo "=== Python $py"
  run=run_native where="without Docker"
  if [ -n "$docker" ]; then
    if build_image "$py"; then
      run=run_docker where="in Docker"
    else
      echo "Couldn't build the Docker image, so this job runs directly on this machine."
    fi
  fi
  if "$run" "$py" "$steps"; then
    summary+=("Python $py ($where): passed")
  else
    summary+=("Python $py ($where): FAILED")
    status=1
  fi
done

echo "=== $(git rev-parse --short HEAD)$([ -z "$(git status --porcelain)" ] || echo ' with uncommitted changes') on $(uname -s)"
printf '%s\n' "${summary[@]}"
exit $status
