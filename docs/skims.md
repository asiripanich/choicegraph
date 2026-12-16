# The skim store

Skims (level of service by origin, destination and period) are the largest inputs
of a travel model. choicegraph keeps them in a **skim store**: a folder of matrices,
float32 or exact integer codes, that are memory-mapped and read on demand.

## How skims flow

```text
 Assignment (Emme / Cube / Visum)
        |  OMX files, one set per scenario and year
        v
 convert_omx              once per scenario-year
        |
        v
 Skim store               .npy per matrix (float32, or codes) + manifest; read-only, never edited
        |  copied once to each run machine's local disk, checked by digest
        v
 SkimStore.open           memory-mapped; reads only the matrices each model declares
        |
        v
 od.X and do.X lookups    one copy in the operating system's file cache,
                          shared by every process on the machine

 store --> export_omx --> OMX, when another tool needs the skims back
```

OMX stays the exchange format with assignment tools. At run time, models read
only the store.

## Layout

```text
<store>/manifest.json            format, shape, dtype, zone ids, matrices, source
<store>/zones.npy                zone ids in matrix row order
<store>/<NAME>__<PERIOD>.npy     one standard .npy per matrix
<store>/<NAME>__<PERIOD>__T.npy  the matrix transposed, made the first time a kernel needs it
```

Each matrix is a plain NumPy file, so you can open one with `numpy.load` to debug
it. A matrix without a period is stored under period `ALL` and serves every
period. Period labels are plain strings that come from the assignment, such as
`AM` or `PM`.

A kernel that reads a column of a matrix (every zone to one destination, as the distance
from a drawn stop back to the tour's end) walks a cache line for each zone, so the
first one to ask makes the matrix's transpose, `store.transposed(name, period)`, as a
`__T.npy` file in the same folder and every later read, in this process or any other on
the store, maps it. It is made under a temporary name and renamed whole, so scenarios
started together cannot see half of it; a store that cannot be written to gives the caller a
copy held in memory instead. A matrix newer than its transpose makes it again. The files
are not in the manifest, so they are not copied by `local_copy` or counted in its digest.

## Converting and opening

```python
from choicegraph import SkimStore, convert_omx, export_omx

convert_omx(["skims_2026.omx"], "skims/2026")  # CAR_TIME__AM -> name CAR_TIME, period AM
store = SkimStore.open("skims/2026", local_copy="/local/skims/2026")
store.lookup("CAR_TIME", orig, dest, "AM")
export_omx(store, "skims_2026_out.omx")
```

- `convert_omx` splits matrix names on `__` into name and period, takes zone ids
  from the OMX mapping, reads in bands so memory stays small whatever the file
  size, and records the largest change float32 storage made to each matrix.
  `exclude=` leaves out matrices by name pattern, and `zones=` keeps only those zone ids.
- `SkimStore.open(share, local_copy=...)` copies the store to a local disk once,
  checked by the manifest's digest, then opens the copy. Every process on that
  machine shares it.
- Before a model runs, the engine reads exactly the `od.` and `do.` matrices its
  spec declares, so a cold start doesn't pay for scattered reads. Large lookups run
  on all cores.

## Why not OMX at run time

OMX is HDF5 with compression, usually float64. Every read of any part of a matrix
decompresses whole chunks on one thread, and the usual loader reads every matrix
in full into each process's memory before the model starts. The store holds only
what models read, and the operating system can drop those pages under pressure.

## Design rules

- The skim store is the only run-time format; OMX is for exchange.
- A matrix is float32 or exact codes, never anything lossy: a matrix with at most 65,536
  distinct values is kept as uint8 or uint16 codes plus a table of its float32 values
  (`convert_omx(..., codes="exact")`, the default; `codes="off"` keeps float32), and a cell
  reads back the same bits. All periods of a skim share one width of codes (a skim with
  any period over 65,536 values stays float32 in every period), so one compiled kernel
  serves every pair of periods. Skim versions a run writes are float32. No compression at run time.
- One zone system per store. Ids that aren't in the store raise an error that
  names them.
- A model whose zones are smaller than the zones most skims are between lays its
  small zones over the store: see [two zone levels](two-zone.md).

## The skims catalog

`skims:` in `project.yaml` says which store each simulated year reads. A year
reads the store of the latest year at or before it:

```yaml
skims:
  2026: skims/2026_base
  2036: {store: skims/2036, omx: assign/2036.omx}   # converted to the store on first use
```

| Simulated year | Reads |
|---|---|
| 2026 to 2035 | `skims/2026_base` |
| 2036 onwards | `skims/2036` |
| before 2026 | nothing: a model that reads skims stops with an error naming the year |

- One path serves every year: `skims: skims/base`.
- Paths are relative to the project folder. A path may name a project option in
  braces, such as `"{data_dir}/skims.omx"`, so `choicegraph run --option
  data_dir=...` moves it. The ActivitySim starter projects work this way.
- With `omx:` (a file or a list of files), a store that doesn't exist yet is made
  from the OMX files the first time a year needs it. Without it, a missing store
  is an error.
- A store opens only when a year first needs it, and is never edited.
- An input adapter that builds skims in memory adds them with
  `world.use_skims(skims, year=...)`. With no year they serve every year that has
  no entry of its own.
- The choice log records, for each run, year and model, the catalog year, the
  store and its digest, so any result traces back to the exact skims it read:

```python
project.log.skims  # run, year, model, skims_year, store, digest
```

Scenarios will be able to swap `skims:` entries once scenario files are built.

## Skim versions

A step can write skims during a run, such as a road assignment writing congested
times inside a demand and supply loop. It names each skim under `writes:` and
writes them into a **skim version**:

```yaml
  - python: assign.roads
    reads: [links]
    writes: [skims.CAR_TIME, skims.CAR_DIST]
```

```python
def roads(step):
    ...
    with step.write_skims() as w:
        w.add("CAR_TIME", "AM", congested_minutes)
```

```text
 catalog store for the year      CAR_TIME, CAR_DIST, WALK_TIME, transit ...
        ^
        |  matrices the version doesn't hold come from here
 skim version (newest)           CAR_TIME, CAR_DIST
        ^
        |  od.CAR_TIME reads here
 models after the step
```

- A version is an ordinary store holding only the matrices the step wrote, under
  `<run folder>/skims/<year>/iter_01/`, `iter_02/` and so on. The run folder is
  `choicegraph run --out`, or `runs/<run id>` in the project folder.
- Models after the step read the newest version laid over the year's store: a
  matrix the version holds comes from it, any other from the store. Both must
  have the same zone ids. A version serves only its own year.
- Each store prefetches the matrices it serves, so the first model after a new
  version reads the new files.
- The run keeps the newest two versions of each year (the final one and the one
  before it) and deletes older ones.
- The choice log adds the version, its digest and its iteration to each model's
  record in `log.skims`.
- `choicegraph lint` checks that a step writes only the skims it names.
- Inside a [`loop:`](models/loops.md) the loop sets how many versions are kept
  (`keep_versions:`), and `log.loops` records the largest skim change of each
  iteration.
