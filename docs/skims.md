# The skim store

Skims (level of service by origin, destination and period) are the largest inputs
of a travel model. choicegraph keeps them in a **skim store**: a folder of matrices,
float32 or exact integer codes, kept in one file that is memory-mapped and read on demand.

**Coming from ActivitySim:** you keep your `skims.omx`. The first run converts it into the store once, and every
later run, scenario and worker on the machine maps the same store instead of loading its own copy.

## How skims flow

```{raw} html
:file: _generated/showcase/skims-flow.html
```

OMX stays the exchange format with assignment tools. At run time, models read
only the store.

## Layout

```text
<store>/manifest.json            format, shape, dtype, zone ids, the data file, matrices (offset, dtype), source
<store>/zones.npy                zone ids in matrix row order
<store>/skims.bin                every matrix, each starting at a multiple of 16,384 bytes, then the tables of values
<store>/transposed/<NAME>__<PERIOD>.npy   a matrix transposed, made the first time a kernel needs it
```

One data file, so a run holds one file handle for the store however many matrices it reads. Python's `mmap`
keeps a handle for every map, and the loose files this replaces needed about 1,500 for the MTC region, more
than a Mac Terminal's 256 or most Linux shells' 1,024.

- Each manifest entry says where its matrix starts (`offset`) and its `dtype`. A coded one also says where its
  table of values is (`values_offset`) and how many (`distinct`).
- A matrix starts on a 16 KB boundary, the page size of Apple Silicon and a multiple of the 4 KB pages
  elsewhere. So no page is shared by two matrices, and every array is aligned for its type. The padding costs
  under 0.5%.
- The reader views `skims.bin` through one read-only map, so Numba sees the same array types as before and no
  kernel is compiled again.

A matrix without a period is stored under period `ALL` and serves every
period. Period labels are plain strings that come from the assignment, such as
`AM` or `PM`.

**Looking at a skim.** `skims.bin` is not a `.npy`, so `numpy.load` cannot open one matrix alone. Use
`SkimStore("skims/base").matrix("CAR_TIME", "AM")` (a read-only NumPy array, or a `CodedMatrix` that
indexes like one), or `export_omx` to write the whole store back to OMX. A store written by an
older version (one `.npy` per matrix) is refused with a message that
says to rebuild it with `convert_omx`.

A kernel that reads a column of a matrix (every zone to one destination, as the distance from a drawn stop back
to the tour's end) walks a cache line for each zone. So the first one to ask makes the matrix's transpose,
`store.transposed(name, period)`, as a file in the store's `transposed` folder, and every later read, in this
process or any other on the store, maps it.

- It is made under a temporary name and renamed whole, so scenarios started together cannot see half of it.
- A store that cannot be written to gives the caller a copy held in memory instead.
- A data file newer than a transpose makes it again.
- The files are not in the manifest, so they are not copied by `local_copy` or counted in its digest.

## Converting and opening

```python
from choicegraph import SkimStore, convert_omx, export_omx

convert_omx(["skims_base.omx"], "skims/base")  # CAR_TIME__AM -> name CAR_TIME, period AM
store = SkimStore.open("skims/base", local_copy="/local/skims/base")
store.lookup("CAR_TIME", orig, dest, "AM")
export_omx(store, "skims_2026_out.omx")
```

- `convert_omx` splits matrix names on `__` into name and period, takes zone ids
  from the OMX mapping, reads in bands so memory stays small whatever the file
  size, and records the largest change float32 storage made to each matrix.
  `exclude=` leaves out matrices by name pattern, and `zones=` keeps only those zone ids.
  A big conversion runs a skim at a time in one process per core (`workers=`, at most 8; 1 converts in
  the calling process): the full MTC region (826 matrices, 1,475 zones) takes about 27 s on 4 cores,
  against about 2 minutes on one, and makes the same files byte for byte.
- `SkimStore.open(share, local_copy=...)` copies the store to a local disk once,
  checked by the manifest's digest, then opens the copy. Every process on that
  machine shares it. When the store on the share is made again, the next open copies it again.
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
  serves every pair of periods. Skim versions a run writes are float32, each one small `skims.bin`
  of the matrices the step changed, laid over the base store and deleted (and unmapped) when it is
  replaced. No compression at run time.
- One zone system per store. Ids that aren't in the store raise an error that
  names them.
- A model whose zones are smaller than the zones most skims are between lays its
  small zones over the store: see [two zone levels](two-zone.md).

## The skims catalog

`skims:` in `project.yaml` names the store the run reads. A run is one year, so there is no store per year:

```yaml
skims: skims.omx     # inputs/skims.omx, converted on first use to the store inputs/skims/
```

| `skims:` | what a run reads |
| --- | --- |
| `skims.omx` | the store of the same name beside it (`skims/`), made from the OMX file the first time a model needs it, and made again when the file has changed |
| `base` | a store that is there already; a missing one is an error |
| `{store: base, omx: [am.omx, md.omx]}` | several OMX files made into one store |
| `{store: large, small_zones: small}` | [two zone levels](two-zone.md) |
| `[skims.omx, trucks.omx]` | several stores laid over one another: each matrix comes from the last one that has it |
| `{store: base, times: {"*_FAR": 1.2}}` | the store, with [some skims times a number](scenarios.md#scale-skims); mostly for a scenario |

- OMX files and stores are in the project's `inputs/` folder. `inputs_dir:` in [local.yaml](cli.md#local-yaml),
  or `--inputs-dir FOLDER`, names another. `skims_dir:` there, or `--skims-dir FOLDER`, puts the stores alone in another folder, such
  as a fast disk that every checkout of the region shares.
- A store opens only when a model first needs it, and is never edited.
- Put a new `skims.omx` in place of the old one and run: the run says that the file changed and converts it again. A
  store whose OMX files are gone is used as it is, and a saved run reads the store that is there. When several runs
  or processes need a store that is not made yet, one makes it and the others wait.
- An input adapter that builds skims in memory adds them with
  `world.use_skims(skims)`; a store named by `skims:` in `project.yaml` wins.
- The choice log records, for each run and model, the
  store and its digest (joined by `+` when there are several), so any result traces back to the exact skims it read:

```python
project.log.skims  # run, model, store, digest, version, version_digest, iteration
```

A [scenario](scenarios.md) can give its own `skims:` block, which replaces the base's whole.

### Several files as one

A list keeps what differs in a small file of its own. Here a new bus line changes one skim, and trucks add a matrix:

```yaml
skims: [skims.omx, new_line.omx, trucks.omx, {times: {"*_FARE": 1.2}}]
```

```{raw} html
:file: _generated/showcase/skims-list.html
```

- For each skim, the last file that has it wins. The files need the same zones.
- A scenario with this list shares `skims.omx`, in memory too, with every other run that reads it.
- `times:` comes last, and scales the skims of all the files as they are read.
- A matrix need not be a skim. The trips of trucks that a [road assignment](extensions/aequilibrae.md#traffic-the-models-dont-make)
  adds to its own fit in such a file too.

## Skim versions

A step can write skims during a run, such as a road assignment writing congested
times inside a demand and supply loop. It names each skim under `writes:` and
writes them into a **skim version**:

```yaml
# packages/travel/models/roads.yaml, the settings of the step `roads`
python: assign.roads
reads: [links]
writes: [skims.CAR_TIME, skims.CAR_DIST]
```

```python
def roads(step):
    ...
    with step.write_skims() as w:
        w.add("CAR_TIME", "AM", congested_minutes)
```

```{raw} html
:file: _generated/showcase/skim-versions.html
```

- A version is an ordinary store holding only the matrices the step wrote, under
  `<run folder>/state/skims/iter_01/`, `iter_02/` and so on. The run folder is
  `runs/<name>` in the project folder (`choicegraph run --name`), or `--out`'s folder; with `--no-save`, a temporary one.
- Models after the step read, for each matrix, the newest version that holds it, and the store (or the stores of a list)
  where none does. So when one step writes road times and another transit times, a model reads the newest of both,
  whichever step ran last. They all must have the same zone ids.
- Each store prefetches the matrices it serves, so the first model after a new
  version reads the new files.
- The run keeps the newest two versions (the final one and the one
  before it), and an older one while it holds a matrix that they do not. It deletes the others.
- The choice log adds the version, its digest and its iteration to each model's
  record in `log.skims`.
- `choicegraph lint` checks that a step writes only the skims it names.
- Inside a [`loop:`](models/loops.md) of `run:` the loop sets how many versions are kept
  (`keep_versions:`), and `log.loops` records the largest skim change of each
  iteration.
