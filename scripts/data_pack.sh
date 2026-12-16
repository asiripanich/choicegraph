#!/usr/bin/env bash
# The shared MTC data pack: the whole region's skim store, households and persons, the road network and a lock
# file for the ActivitySim benchmark environment, built once and kept in the project's shared folder, so a cloud
# thread copies them in seconds instead of downloading and converting them (about 3 minutes with no proxy trouble, 6 to 10 with it).
#
#     scripts/data_pack.sh use DEST [PART ...]   # copy parts of the pack to local disk DEST
#     scripts/data_pack.sh env VENV              # a Python 3.13 environment for ActivitySim, from the pack's lock file
#     scripts/data_pack.sh build [WORK]          # rebuild the pack from the source files (about 3 minutes)
#
# Parts: skims (the compact skim store, 3 GB), region-5k, region-50k and region-full (Parquet households, persons and
# land use of that many households of ActivitySim's prototype_mtc_full: 1,454 zones), network (links.parquet),
# env (requirements.lock). `use` copies skims, region-5k, region-50k, network and env unless parts are named.
# Run with the data:
#
#     choicegraph run PROJECT --option data_dir=DEST/region-50k --option skim_store=DEST/skims
#
# With DEST = PROJECT/inputs the parts sit where a project looks by default, except that the skims go in
# inputs/skims, so name them: --option data_dir=inputs/region-50k --option skim_store=inputs/skims
#
# Always copy: the skims are memory-mapped, and mapping from the network mount reads every page over the network.
# `use` stops when the pack's skim store is the older one-file-per-matrix layout (no skims.bin): the pack
# says which commit built it; run `build` on this commit or check that one out.
# The project's shared folder takes no file over about 500 MB, so the pack keeps skims.bin in 128 MB pieces
# (skims.bin.part000, ...); `use` puts them together again, in 8 streams at once.
#
# CHOICEGRAPH_DATA_PACK is where the pack is (default /mnt/project-files/data-pack). `build` writes into it
# when it is done, leaving the old files in place until each part is replaced, and needs about 12 GB of disk
# in WORK (default ~/.cache/choicegraph-data-pack), and little memory.
set -euo pipefail

cd "$(dirname "$0")/.."
PACK=${CHOICEGRAPH_DATA_PACK:-/mnt/project-files/data-pack}
PARTS=(skims region-5k region-50k region-full network env)
DEFAULT_PARTS=(skims region-5k region-50k network env)
SOURCE_FILES=(land_use.csv households.csv persons.csv skims.omx)

die() { echo "data_pack.sh: $*" >&2; exit 1; }
say() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
pack_field() { python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$PACK/PACK.json" "$1"; }

# ---------------------------------------------------------------- use
use() {
  local dest=${1:-}
  [ -n "$dest" ] || die "usage: data_pack.sh use DEST [PART ...]"
  shift
  local parts=("$@")
  [ ${#parts[@]} -gt 0 ] || parts=("${DEFAULT_PARTS[@]}")
  [ -f "$PACK/PACK.json" ] || die "no pack at $PACK (PACK.json missing: it is rebuilt, or never built; see 'build')"
  mkdir -p "$dest"
  dest=$(realpath "$dest")
  case "$dest" in
    /mnt/project-files*|/mnt/attach*|"$(realpath "$PACK")"*) die "$dest is on the network mount; the skims are memory-mapped and need local disk" ;;
  esac
  local id
  id=$(pack_field id)
  local start=$SECONDS part
  for part in "${parts[@]}"; do
    [[ " ${PARTS[*]} " == *" $part "* ]] || die "no part '$part'; parts are: ${PARTS[*]}"
    [ -d "$PACK/$part" ] || die "$PACK/$part is missing"
    if [ "$part" = skims ] && [ ! -f "$PACK/skims/skims.bin" ] && [ ! -f "$PACK/skims/skims.bin.part000" ] && [ -f "$PACK/skims/manifest.json" ]; then
      die "the pack's skim store has one file per matrix (built at commit $(pack_field commit)), and this checkout reads one skims.bin.
  Run 'scripts/data_pack.sh build' to rebuild the pack for this checkout (about 3 minutes), or use a checkout from before the packing."
    fi
    if [ "$(cat "$dest/$part/.pack-id" 2>/dev/null)" = "$id" ]; then
      say "$part is already in $dest"
      continue
    fi
    say "copying $part ($(du -sh "$PACK/$part" | cut -f1))"
    rm -rf "$dest/$part" "$dest/$part.partial"
    if [ "$part" = skims ]; then
      # skims.bin is one 3 GB file (kept in pieces here): put it together in 8 streams at once, which hides the mount's latency
      mkdir -p "$dest/$part.partial"
      (cd "$PACK/$part" && ls | grep -v '^skims\.bin' | xargs -P 8 -n 40 cp -rt "$dest/$part.partial")
      local pieces
      pieces=$(cd "$PACK/$part" && ls | grep '^skims\.bin' | sort | sed "s|^|$PACK/$part/|")
      if [ -n "$pieces" ]; then
        # shellcheck disable=SC2086
        python3 -I - "$dest/$part.partial/skims.bin" $pieces <<'PYCOPY'
import concurrent.futures as cf, os, sys

dst, pieces = sys.argv[1], sys.argv[2:]
sizes = [os.path.getsize(p) for p in pieces]
starts = [sum(sizes[:i]) for i in range(len(sizes))]
fout = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
os.ftruncate(fout, sum(sizes))

def copy(i):
    fin, pos, step = os.open(pieces[i], os.O_RDONLY), 0, 16 << 20
    while pos < sizes[i]:
        data = os.pread(fin, min(step, sizes[i] - pos), pos)
        if not data:
            raise SystemExit(f"{pieces[i]}: ends at {pos}, expected {sizes[i]} bytes")
        os.pwrite(fout, data, starts[i] + pos)
        pos += len(data)
    os.close(fin)

with cf.ThreadPoolExecutor(8) as pool:
    list(pool.map(copy, range(len(pieces))))
os.close(fout)
if os.path.getsize(dst) != sum(sizes):
    raise SystemExit(f"{dst} is not {sum(sizes)} bytes")
PYCOPY
      fi
    else
      cp -r "$PACK/$part" "$dest/$part.partial"
    fi
    echo "$id" > "$dest/$part.partial/.pack-id"
    mv "$dest/$part.partial" "$dest/$part"
  done
  say "done in $((SECONDS - start)) s. Pack $id"
  echo "  choicegraph run PROJECT --option data_dir=$dest/region-50k --option skim_store=$dest/skims"
}

# ---------------------------------------------------------------- env
make_env() {
  local venv=${1:-}
  [ -n "$venv" ] || die "usage: data_pack.sh env VENV"
  [ -f "$PACK/env/requirements.lock" ] || die "$PACK/env/requirements.lock is missing"
  uv venv --python 3.13 -q "$venv"
  uv pip install -q --python "$venv/bin/python" --require-hashes -r "$PACK/env/requirements.lock"
  echo "$venv/bin/python has $(grep -E '^(activitysim|sharrow|openmatrix|numpy)==' "$PACK/env/requirements.lock" | sed 's/ .*//' | tr '\n' ' ')"
  echo "ActivitySim 1.6.0 under numpy 2 needs 'import numpy; numpy.NaN = numpy.nan' before it is imported (benchmarks/activitysim/README.md)."
}

# ---------------------------------------------------------------- build
fetch() {  # fetch URL FILE: resumes, because the proxy resets long transfers
  local i
  for i in $(seq 1 40); do
    curl -sS -L -C - --retry 3 -m 900 -o "$2" "$1" && return 0
    say "retry $i for $2"; sleep 2
  done
  die "could not download $1"
}

build() {
  local work=${1:-$HOME/.cache/choicegraph-data-pack} start=$SECONDS t
  local cache=$work/source out=$work/pack
  command -v uv >/dev/null || die "build needs uv"
  mkdir -p "$cache" "$out"
  local run=(uv run --extra omx python)
  local source
  source=$("${run[@]}" -c 'import sys; sys.path.insert(0, "benchmarks/aequilibrae"); import region; print(region.SOURCE)')

  t=$SECONDS; say "downloading the source files (resumes; checked against ActivitySim's fingerprints)"
  for f in "${SOURCE_FILES[@]}"; do
    [ -s "$cache/$f" ] || fetch "$source/$f" "$cache/$f"
  done
  say "download $((SECONDS - t)) s"

  t=$SECONDS; say "households and persons"
  local n
  for n in 5000:region-5k 50000:region-50k all:region-full; do
    "${run[@]}" benchmarks/aequilibrae/region.py "$cache" "$out/${n#*:}" --households "${n%%:*}"
    rm -f "$out/${n#*:}/skims.omx"
  done
  say "households $((SECONDS - t)) s"

  t=$SECONDS; say "skim store (the engine's own conversion)"
  rm -rf "$out/skims"
  "${run[@]}" -c 'import sys; from choicegraph.skimstore import convert_omx; convert_omx([sys.argv[1]], sys.argv[2])' "$cache/skims.omx" "$out/skims"
  say "skim store $((SECONDS - t)) s"

  t=$SECONDS; say "road network"
  mkdir -p "$out/network"
  "${run[@]}" benchmarks/aequilibrae/network.py "$cache/network" "$out/network/links.parquet"
  say "network $((SECONDS - t)) s"

  t=$SECONDS; say "ActivitySim environment lock"
  mkdir -p "$out/env"
  cp benchmarks/activitysim/requirements.in "$out/env/requirements.in"
  uv pip compile benchmarks/activitysim/requirements.in --python-version 3.13 --generate-hashes -q -o "$out/env/requirements.lock"
  say "lock $((SECONDS - t)) s"

  local commit built_s=$((SECONDS - start))
  commit=$(git rev-parse --short HEAD)
  [ -z "$(git status --porcelain choicegraph benchmarks)" ] || commit="$commit+local"
  python3 -I - "$out" "$commit" "$built_s" "$source" <<'EOF'
import datetime, json, pathlib, sys

out, commit, secs, source = pathlib.Path(sys.argv[1]), *sys.argv[2:]
parts = {}
for d in sorted(p for p in out.iterdir() if p.is_dir()):
    files = [f for f in d.rglob("*") if f.is_file()]
    parts[d.name] = {"files": len(files), "bytes": sum(f.stat().st_size for f in files)}
built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
doc = {"id": f"{commit}-{built[:10]}", "commit": commit, "built": built,
       "build_seconds": int(secs), "source": source, "parts": parts}
(out / "PACK.json.new").write_text(json.dumps(doc, indent=1) + "\n")
EOF

  t=$SECONDS; say "publishing to $PACK"
  mkdir -p "$PACK"
  rm -f "$PACK/PACK.json"   # the pack counts as missing until it is whole again
  local part
  for part in "${PARTS[@]}"; do
    [ -d "$out/$part" ] || continue
    rm -rf "$PACK/$part"
    if [ -f "$out/$part/skims.bin" ]; then  # the shared folder refuses a file over about 500 MB: keep it in pieces
      mkdir "$PACK/$part"
      (cd "$out/$part" && ls | grep -v '^skims\.bin$' | xargs cp -rt "$PACK/$part" && split -b 128M -d -a 3 skims.bin "$PACK/$part/skims.bin.part")
    else
      cp -r "$out/$part" "$PACK/$part"
    fi
  done
  cp "$out/PACK.json.new" "$PACK/PACK.json"
  say "published in $((SECONDS - t)) s; whole build $((SECONDS - start)) s"
}

case "${1:-}" in
  use) shift; use "$@" ;;
  env) shift; make_env "$@" ;;
  build) shift; build "$@" ;;
  *) sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
