#!/usr/bin/env bash
# Run CI's checks (.github/workflows/tests.yml) in Linux Docker containers.
# CI lints on Python 3.13; here lint runs on 3.11, so only 3.11 and 3.12 are used.
#
#     scripts/container_checks.sh              # both versions
#     scripts/container_checks.sh 3.11         # one of them: 3.11 also lints, 3.12 also measures coverage
#
# Each job runs on a copy of the checkout (tracked and new files, not ignored ones),
# so it sees what CI would see and writes nothing back. Extra pytest options go in
# PYTEST_ARGS. Containers use this machine's architecture; CI's runners are x86_64
# (DOCKER_DEFAULT_PLATFORM=linux/amd64 emulates them, much more slowly).
set -euo pipefail

cd "$(dirname "$0")/.."
jobs=("$@")
[ ${#jobs[@]} -gt 0 ] || jobs=(3.11 3.12)

# Keep these in step with tests.yml.
steps_for() {
  case "$1" in
    3.11) printf '%s\n' "ruff check ." "ruff format --check ." "mypy" "pytest -q -rs --runslow ${PYTEST_ARGS:-}" ;;
    3.12) printf '%s\n' "pytest -q -rs --runslow --cov ${PYTEST_ARGS:-}" ;;
    *) echo "choose Python 3.11 or 3.12, not $1" >&2; return 1 ;;
  esac
}

# The part that runs inside the container: unpack the files from stdin, then run
# every step, even after one fails.
inside='
mkdir /work && cd /work && tar -xf - && git init -q && git add -A
uv sync --locked -q || exit 1
echo "$(uname -sm), $(uv run python --version), $(uv --version)"
failed=0
while IFS= read -r step; do
  echo "--- $step"
  if uv run $step </dev/null; then echo "PASS: $step"; else echo "FAIL: $step"; failed=1; fi
done <<<"$STEPS"
exit $failed
'

summary=()
status=0
for py in "${jobs[@]}"; do
  steps=$(steps_for "$py")
  image="choicegraph-checks:py$py"
  echo "=== Python $py"
  docker build -q -t "$image" - >/dev/null <<DOCKERFILE
FROM python:$py-bookworm
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy NUMBA_CACHE_DIR=/tmp/numba
DOCKERFILE
  # ls-files lists deleted files until the deletion is staged, so drop those.
  if git ls-files -z --cached --others --exclude-standard |
    while IFS= read -r -d '' f; do [ ! -e "$f" ] || printf '%s\0' "$f"; done |
    COPYFILE_DISABLE=1 tar --null -T - -cf - |
    docker run --rm -i -e STEPS="$steps" -v choicegraph-uv-cache:/root/.cache/uv "$image" bash -c "$inside"; then
    summary+=("Python $py: passed")
  else
    summary+=("Python $py: FAILED")
    status=1
  fi
done

echo "=== $(git rev-parse --short HEAD)$([ -z "$(git status --porcelain)" ] || echo ' with uncommitted changes')"
printf '%s\n' "${summary[@]}"
exit $status
