#!/usr/bin/env bash
# Compare two git refs of choicegraph on the MTC region: one command, one folder of results.
#
#   benchmarks/run_region.sh --old origin/main --new HEAD --households 5k
#
# For each ref it makes a git worktree and environment, runs `choicegraph run` on the shared
# data pack (a cold run with an empty kernel cache, then --runs warm runs, old and new
# interleaved, one at a time), and writes steps.csv, summary.json, summary.md, headline.png
# and step_time.png to the output folder. README: benchmarks/README.md.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"

OLD=origin/main NEW=HEAD HOUSEHOLDS=5k RUNS=3 COLD=1 THREADS=1
RUN_ARGS="" MAX_GB="" MAX_CPU_RATIO=""
PROJECT=choicegraph/extensions/activitysim/projects/mtc
DATA="${CHOICEGRAPH_DATA_PACK:-}"
WORK="${CHOICEGRAPH_BENCH_WORK:-$HOME/choicegraph-bench}"
OUT="" SKIMS_OLD="" SKIMS_NEW=""

usage() {
  cat <<USAGE
usage: benchmarks/run_region.sh [options]
  --old REF           the reference side (default origin/main)
  --new REF           the side being tested (default HEAD: commit your change first)
  --households N      5k, 50k or full (default 5k); the pack's region-N folder
  --runs N            warm runs per side (default 3)
  --no-cold           skip the cold run; the kernels are compiled first, unmeasured
  --threads N|all     threads per run (default 1); all sets none, so choicegraph's own core rules (--cores, --workers) apply
  --run-args "ARGS"   extra arguments for every \`choicegraph run\`, for example "--workers 4 --memory 16 --cores 1"
  --max-gb GB         stop a run whose process tree's resident memory passes GB (macOS has no hard memory cap); it is recorded as failed
  --max-cpu-ratio R   fail a run whose CPU time / wall time is above R (1.05 for a one-core run)
  --data DIR          the data pack, see scripts/data_pack.sh (required: or set \$CHOICEGRAPH_DATA_PACK)
  --work DIR          worktrees, environments, kernel caches, the local copy of the data (default ~/choicegraph-bench)
  --out DIR           results folder (default WORK/results/N-OLD-NEW)
  --project DIR       the project to run, inside each worktree (default the MTC starter)
  --skims-old DIR     a skim store (a folder named skims) for the old side instead of the pack's
  --skims-new DIR     a skim store (a folder named skims) for the new side instead of the pack's
USAGE
  exit "${1:-0}"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --old) OLD="$2"; shift 2 ;;
    --new) NEW="$2"; shift 2 ;;
    --households) HOUSEHOLDS="$2"; shift 2 ;;
    --runs) RUNS="$2"; shift 2 ;;
    --no-cold) COLD=0; shift ;;
    --threads) THREADS="$2"; shift 2 ;;
    --run-args) RUN_ARGS="$2"; shift 2 ;;
    --max-gb) MAX_GB="$2"; shift 2 ;;
    --max-cpu-ratio) MAX_CPU_RATIO="$2"; shift 2 ;;
    --data) DATA="$2"; shift 2 ;;
    --work) WORK="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --project) PROJECT="$2"; shift 2 ;;
    --skims-old) SKIMS_OLD="$2"; shift 2 ;;
    --skims-new) SKIMS_NEW="$2"; shift 2 ;;
    -h|--help) usage 0 ;;
    *) echo "unknown option $1" >&2; usage 2 ;;
  esac
done

die() { echo "error: $*" >&2; exit 1; }
say() { echo "[$(date +%H:%M:%S)] $*" >&2; }

command -v uv >/dev/null || die "uv is needed (https://docs.astral.sh/uv/)"
case "$HOUSEHOLDS" in 5k|50k|full) ;; *) die "--households is 5k, 50k or full" ;; esac
[ "$THREADS" = all ] || case "$THREADS" in ''|*[!0-9]*) die "--threads is a number or all" ;; esac
# --run-args is split into words, so quote nothing inside it (a path with spaces does not fit)
read -r -a RUN_ARGV <<< "$RUN_ARGS"
HARNESS_OPTS=()
[ -z "$MAX_GB" ] || HARNESS_OPTS+=(--kill-above-gb "$MAX_GB")
[ -z "$MAX_CPU_RATIO" ] || HARNESS_OPTS+=(--max-cpu-ratio "$MAX_CPU_RATIO")
[ -n "$DATA" ] || die "no data pack: pass --data DIR or set CHOICEGRAPH_DATA_PACK (see scripts/data_pack.sh)"
[ -d "$DATA/region-$HOUSEHOLDS" ] || die "no $DATA/region-$HOUSEHOLDS: point --data at the data pack"

SHA_OLD="$(git -C "$ROOT" rev-parse --verify --short=7 "$OLD^{commit}")" || die "unknown ref $OLD"
SHA_NEW="$(git -C "$ROOT" rev-parse --verify --short=7 "$NEW^{commit}")" || die "unknown ref $NEW"
[ -n "$OUT" ] || OUT="$WORK/results/$HOUSEHOLDS-$SHA_OLD-$SHA_NEW"
mkdir -p "$WORK" "$OUT/raw"
OUT="$(cd "$OUT" && pwd)"
WORK="$(cd "$WORK" && pwd)"

# ---- one worktree and environment per commit
prepare_tree() {
  local sha="$1" wt="$WORK/wt/$1"
  if [ ! -d "$wt" ]; then
    mkdir -p "$WORK/wt"
    git -C "$ROOT" worktree add --detach "$wt" "$sha" >/dev/null
  fi
  (cd "$wt" && uv sync --frozen --no-dev -q) || die "uv sync failed in $wt"
  echo "$wt"
}
say "preparing worktrees"
WT_OLD="$(prepare_tree "$SHA_OLD")"
WT_NEW="$(prepare_tree "$SHA_NEW")"

# ---- data: a local copy of the pack's region and skim store (scripts/data_pack.sh; the skims are memory-mapped)
export CHOICEGRAPH_DATA_PACK="$DATA"
[ -f "$DATA/PACK.json" ] || die "no data pack at $DATA (PACK.json missing); see scripts/data_pack.sh"
PACK_ID="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$DATA/PACK.json")"
"$ROOT/scripts/data_pack.sh" use "$WORK/data" skims "region-$HOUSEHOLDS" >/dev/null || die "scripts/data_pack.sh use failed (see its message above)"
POOL_SKIMS="$WORK/data/skims"
DATA_NEW="$WORK/data/region-$HOUSEHOLDS"

csv_copy() {  # csv_copy WORKTREE: CSV copies of the pack's Parquet tables, for a ref that reads only CSV
  local wt="$1" csv="$WORK/data/region-$HOUSEHOLDS-csv" t
  if [ ! -f "$csv/.pack-id" ] || [ "$(cat "$csv/.pack-id")" != "$PACK_ID" ]; then
    say "making CSV copies of the Parquet tables, for a ref that reads CSV only"
    rm -rf "$csv"; mkdir -p "$csv"
    for t in households persons land_use; do
      "$wt/.venv/bin/python" -c 'import polars as pl, sys; pl.read_parquet(sys.argv[1]).write_csv(sys.argv[2])' \
        "$DATA_NEW/$t.parquet" "$csv/$t.csv"
    done
    echo "$PACK_ID" > "$csv/.pack-id"
  fi
  echo "$csv"
}
data_for() {  # data_for WORKTREE: the region folder in the format that checkout reads
  local wt="$1"
  if [ -f "$DATA_NEW/households.parquet" ] && grep -q 'read_csv(' "$wt/$PROJECT/inputs.py" 2>/dev/null; then csv_copy "$wt"; else echo "$DATA_NEW"; fi
}
DATA_OLD_DIR="$(data_for "$WT_OLD")"
DATA_NEW_DIR="$(data_for "$WT_NEW")"

skims_for() {  # skims_for SIDE WORKTREE OVERRIDE: the store for that side (a ref that cannot read it stops with the reader's message)
  local side="$1" wt="$2" over="$3" folder
  folder="${over:-$POOL_SKIMS}"
  [ -f "$folder/manifest.json" ] || die "$side: no $folder/manifest.json: the skim store is missing or unfinished"
  echo "$folder"
}
SK_OLD="$(skims_for old "$WT_OLD" "$SKIMS_OLD")"
SK_NEW="$(skims_for new "$WT_NEW" "$SKIMS_NEW")"

# ---- what was measured, for the report
export B_OLD="$OLD" B_NEW="$NEW" B_SHA_OLD="$SHA_OLD" B_SHA_NEW="$SHA_NEW" B_HH="$HOUSEHOLDS" B_RUNS="$RUNS" B_THREADS="$THREADS" B_RUN_ARGS="$RUN_ARGS" B_COLD="$COLD" B_PACK="$PACK_ID" B_OUT="$OUT" B_ROOT="$ROOT"
python3 - <<'PY'
import json, os, platform, subprocess
def git(*a):
    return subprocess.run(["git", "-C", os.environ["B_ROOT"], *a], capture_output=True, text=True).stdout.strip()
def cpu():
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() or platform.processor()
def mem():
    try:
        return f"{int(open('/proc/meminfo').readline().split()[1]) / 1e6:.0f} GB"
    except OSError:
        return ""
def side(name):
    ref, sha = os.environ[f"B_{name.upper()}"], os.environ[f"B_SHA_{name.upper()}"]
    label = sha if ref == sha else f"{ref} {sha}"
    return {"ref": ref, "sha": sha, "label": label, "subject": git("log", "-1", "--format=%s", sha)}
meta = {"old": side("old"), "new": side("new"), "households": os.environ["B_HH"], "runs": int(os.environ["B_RUNS"]),
        "threads": int(os.environ["B_THREADS"]) if os.environ["B_THREADS"].isdigit() else os.environ["B_THREADS"],
        "run_args": os.environ["B_RUN_ARGS"], "cold": os.environ["B_COLD"] == "1", "pack": os.environ["B_PACK"],
        "machine": f"{cpu()}, {os.cpu_count()} vCPU, {mem()} RAM", "date": subprocess.run(["date", "-u", "+%FT%TZ"], capture_output=True, text=True).stdout.strip()}
json.dump(meta, open(os.path.join(os.environ["B_OUT"], "meta.json"), "w"), indent=1)
PY

# ---- runs
tree_of() { [ "$1" = old ] && echo "$WT_OLD" || echo "$WT_NEW"; }
data_of() { [ "$1" = old ] && echo "$DATA_OLD_DIR" || echo "$DATA_NEW_DIR"; }
skims_of() { [ "$1" = old ] && echo "$SK_OLD" || echo "$SK_NEW"; }

flags_of() {  # flags_of SIDE: where the data is, one word a line; an older ref has other flags, or takes options
  local code; code="$(tree_of "$1")/choicegraph"
  if grep -rq --include='*.py' '"--inputs-dir"' "$code"; then
    printf '%s\n' --inputs-dir "$(data_of "$1")" --skims-dir "$(dirname "$(skims_of "$1")")"
  elif grep -rq --include='*.py' '"--inputs"' "$code"; then
    printf '%s\n' --inputs "$(data_of "$1")" --skims "$(dirname "$(skims_of "$1")")"
  else
    printf '%s\n' --option "data_dir=$(data_of "$1")" --option "skim_store=$(skims_of "$1")"
  fi
}

run_one() {  # run_one SIDE KIND(cold|run1|...)
  local side="$1" kind="$2" wt tmp="$WORK/run_$1" json="$OUT/raw/$1_$2.json"
  wt="$(tree_of "$side")"
  local opts=() word
  while IFS= read -r word; do opts+=("$word"); done < <(flags_of "$side")
  rm -rf "$tmp"
  say "$side $kind"
  # cd into the worktree (harness cwd): `python -m choicegraph` puts the cwd first on the path
  BENCH_THREADS="$THREADS" CHOICEGRAPH_CACHE="$WORK/cache_$side" \
    python3 -I "$HERE/region/time_command.py" ${HARNESS_OPTS[@]+"${HARNESS_OPTS[@]}"} "$json" "$wt" "$wt/.venv/bin/python" -m choicegraph run "$PROJECT" "${opts[@]}" ${RUN_ARGV[@]+"${RUN_ARGV[@]}"} --out "$tmp" \
    || {
      # a run stopped by a check (over the memory cap, over the CPU ratio) is a result: the report lists it as failed
      if python3 -I -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get('failed') else 1)" "$json" 2>/dev/null; then
        say "$side $kind FAILED: $(python3 -I -c "import json,sys; print(json.load(open(sys.argv[1]))['failed'])" "$json"); carrying on"
        [ ! -f "$tmp/steps.csv" ] || cp "$tmp/steps.csv" "$OUT/raw/${side}_${kind}_steps.csv"
        rm -rf "$tmp"; return 0
      fi
      python3 -c "import json,sys; [print(l) for _,l in json.load(open(sys.argv[1]))['lines'][-25:]]" "$json"; die "$side $kind failed (log: $json)"
    }
  cp "$tmp/steps.csv" "$OUT/raw/${side}_${kind}_steps.csv" || die "$side $kind wrote no steps.csv"
  rm -rf "$tmp"
}

rm -f "$OUT"/raw/*
for side in old new; do rm -rf "$WORK/cache_$side"; done
if [ "$COLD" = 1 ]; then
  for side in old new; do run_one "$side" cold; done
else
  for side in old new; do
    say "$side: compiling kernels (unmeasured)"
    opts=()
    while IFS= read -r word; do opts+=("$word"); done < <(flags_of "$side")
    (cd "$(tree_of "$side")" && CHOICEGRAPH_CACHE="$WORK/cache_$side" .venv/bin/python -m choicegraph compile "$PROJECT" \
      "${opts[@]}" >/dev/null) \
      || echo "warning: $side: choicegraph compile failed; its first warm run may include compiling" >&2
  done
fi
for i in $(seq 1 "$RUNS"); do
  for side in old new; do run_one "$side" "run$i"; done
done

# ---- tables and charts
say "report"
uv run --no-project -q --with matplotlib python "$HERE/region/report.py" "$OUT" \
  || python3 "$HERE/region/report.py" "$OUT"
say "done: $OUT"
