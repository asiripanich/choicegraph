# The skim store

Skims (level of service by origin, destination and period) are the largest inputs
of a travel model. choicegraph keeps them in a **skim store**: a folder of float32
matrices that are memory-mapped and read on demand.

## How skims flow

```text
 Assignment (Emme / Cube / Visum)
        |  OMX files, one set per scenario and year
        v
 convert_omx              once per scenario-year
        |
        v
 Skim store               float32 .npy per matrix + manifest; read-only, never edited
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
```

Each matrix is a plain NumPy file, so you can open one with `numpy.load` to debug
it. A matrix without a period is stored under period `ALL` and serves every
period. Period labels are plain strings that come from the assignment, such as
`AM` or `PM`.

## Converting and opening

```python
from choicegraph import SkimStore, convert_omx, export_omx

convert_omx(["skims_2026.omx"], "skims/2026")          # CAR_TIME__AM -> name CAR_TIME, period AM
store = SkimStore.open("skims/2026", local_copy="/local/skims/2026")
store.lookup("CAR_TIME", orig, dest, "AM")
export_omx(store, "skims_2026_out.omx")
```

- `convert_omx` splits matrix names on `__` into name and period, takes zone ids
  from the OMX mapping, reads in bands so memory stays small whatever the file
  size, and records the largest change float32 storage made to each matrix.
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

- The float32 store is the only run-time format; OMX is for exchange.
- No encoding or compression at run time.
- One zone system per store. Ids that aren't in the store raise an error that
  names them.

:::{note}
**Planned:** a skims catalog that maps each scenario and year to a store, using
the latest year at or before the simulation year, with the store's digest recorded
in the choice log.
:::
