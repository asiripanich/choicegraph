# Skim reading for choicegraph: root cause, benchmark, recommendation

*2026-12-12. Measured on synthetic STM-sized skims in a cloud container (4 cores, 15 GB RAM, local SSD at about 2.5 GB/s). Treat the absolute times as indicative: TfNSW's remote machines will differ, but the ratios should hold.*

## Recommendation in one paragraph

Keep OMX as the exchange format with Emme, Cube, TransCAD and ActivitySim, and stop reading it at run time. Convert each scenario's OMX once (about 80 s for 4.9 GB) into a **skim store**: a folder of float32 `.npy` files plus a manifest that keeps the OMX matrix names and zone mapping. The engine memory-maps it, so nothing is read until a model asks for it, only the touched pages are read, and every process on a machine shares one copy. On a network drive, keep the master copy on the share and sync it to local disk once per machine (`SkimStore.open(share, local_copy=...)`). Decided 2026-12-12: the store is the only run-time format, and OMX is kept for exchange only. (Then float32 only, with no encoding; since 2026-12-16 a matrix may also be kept as exact integer codes, see the compact skims trial at the end.) The Zarr, Parquet and Feather rows below are the options that were measured and not adopted.

![formats chart](results/skim_formats.png)

## Test data

- 5,000 zones, 12 measures x 5 periods = 60 matrices (CAR_TIME, CAR_DIST, CAR_TOLL, PT_IVT, PT_WAIT, PT_ACC, PT_EGR, PT_FARE, PT_XFERS, PT_GENCOST, WALK_TIME, BIKE_TIME; AM, IP, PM, EV, NT). Zone ids 1001 to 6000.
- 6.0 GB as float32, 12 GB as float64 in memory. A real STM with about 300 matrices is 5 times this; times and sizes scale about linearly with matrix count.
- Values look like assignment output: distance-based with noise in every digit, transit missing for a third of pairs, stepped fares, integer transfers. Values started as float32, so float64 OMX compresses a little better here than real double-precision output would.
- The OMX file is written with openmatrix 0.4.0 defaults: float64, gzip level 1 with shuffle, 79 x 157 chunks. 4.9 GB.

Script: `scripts/gen_skims.py`. Converters: `scripts/convert_all.py`.

## Root cause

Measured, not assumed (`results/profile_omx.jsonl`, `results/results.jsonl`):

1. **Decompression, on one core, is about 85% of every OMX read.** One 200 MB float64 matrix: 0.17 s of disk reads, 0.49 s of gzip decompression (1.2 s for a noisier matrix). The whole 4.9 GB file reads off disk in 2.1 s; loading it takes 51 s. A warm cache doesn't help (50 s), and neither will a faster disk. The OMX 0.2 validator only accepts chunked storage and gzip, so the fast layouts are outside the spec.
2. **Everything is read before anything runs.** ActivitySim's legacy loader does `a[:] = omx_file[key][:]` for every matrix (activitysim 1.6 `core/skim_dict_factory.py`). A run that needs 10,000 OD lookups still pays the full 51 s, because a gzip chunk has to be decompressed whole to get one value out of it.
3. **Every matrix sits in RAM for the whole run.** 6 GB resident here (30 GB at 300 matrices) whatever the model touches. ActivitySim shares this between its own worker processes through shared memory, but anything that opens OMX on its own (the prototype's original `Skims`, scripts, notebooks) makes a full private copy per process: 2 processes took 12.2 GB, so 4 would not fit on this 15 GB machine.
4. **float64 doubles the bytes** that are stored, decompressed and held for a temporary copy during each read. Skims don't need it: converting to float32 changed values by at most 6e-8 (relative).
5. **PyTables (openmatrix 0.3.x, which ActivitySim 1.6 pins) adds about 500 MB of temporary memory** over h5py, at the same speed.

Not the cause: HDF5's own per-chunk overhead (too small to separate from noise), pandas/xarray (ActivitySim casts to float32 into one block, which is efficient), and disk speed.

## Headline numbers

One process, 60 matrices, seconds. Cold = OS file cache dropped first. Full table and peak memory per run in `results/results.jsonl`.

| Format | Disk GB | Load all (cold / warm) | 1M tours x 12 skims (cold / warm) | 10k tours x 12 skims (cold / warm) | 100 origin rows x 12 skims (cold / warm) |
|---|---|---|---|---|---|
| OMX as written today (float64, gzip) | 4.9 | 50.9 / 50.1 | 51.8 / 49.6 | 51.6 / 49.3 | 7.8 / 7.2 |
| OMX float32, gzip, row chunks | 3.3 | 27.1 / 26.2 | 25.4 / 24.2 | 25.2 / 23.8 | 3.8 / 3.3 |
| Parquet, zstd (wide) | 3.5 | 13.6 / 11.4 | 12.1 / 10.5 | 11.8 / 9.8 | 2.5 / 2.2 |
| Feather, lz4 (wide) | 3.8 | 11.6 / 8.0 | 12.8 / 6.3 | 12.4 / 6.1 | 2.2 / 1.5 |
| Zarr, zstd, 100-row chunks | 3.2 | 7.2 / 6.7 | 5.6 / 5.0 | 5.5 / 5.0 | 0.9 / 0.8 |
| Zarr, lz4, 100-row chunks | 4.1 | 6.1 / 5.5 | 5.0 / 4.4 | 4.6 / 4.2 | 0.8 / 0.7 |
| OMX float32, no compression | 6.1 | 6.9 / 3.6 | 5.1 / 2.3 | 5.7 / 2.1 | 0.9 / 0.4 |
| Feather, no compression (memory-mapped) | 6.0 | 6.5 / 1.8 | 12.1 / 0.7 | 10.4 / 0.3 | 0.4 / 0.2 |
| HDF5 contiguous (memory-mapped) | 6.0 | 5.6 / 1.9 | 11.6 / 0.8 | 9.5 / 0.3 | 0.3 / 0.04 |
| **float32 .npy (memory-mapped, the store)** | **6.0** | **5.1 / 1.5** | **6.1 / 0.8** | **3.5 / 0.3** | **0.3 / 0.02** |

Opening any format lazily takes under 0.5 s. Cold random lookups through a memory map vary from run to run (npy 1M tours: 5.4 to 6.4 s over 3 runs) because they depend on how read-ahead lands.

**A real choice step** (`results/choice_step*.jsonl`): mode choice for 1,000,000 tours (5 modes, 11 skims, 5 periods) plus work destination choice over all 5,000 zones with the mode logsum, from cold:

| | Skims ready | Mode choice | Private memory | 4 processes sharing 1M tours |
|---|---|---|---|---|
| OMX read into memory first | 50 s | 10 s | 8.8 GB | did not fit (2 processes: 54 s, 12.2 GB) |
| Skim store | 0 s | 15 s | 3.1 GB | 6 s, 1.3 GB private + 5.3 GB shared once |

Mode shares are identical to 4 decimals.

## Trade-offs

- **Disk space:** the store is 6.0 GB against 4.9 GB of OMX here (+22%). Real double-precision OMX compresses worse, so the gap may close. At 300 matrices that's about 30 GB per scenario on local disk.
- **Network drive:** I couldn't measure a real SMB share. This container's shared folder is a remote mount with a local cache, so its reads came back at local speed and say nothing about TfNSW's drive. On a share, a memory map turns every cold lookup into a small network read, which is exactly what latency punishes. Hence: sync once to local disk per machine (one sequential copy, then every process uses the local copy), or run `store.prefetch()` to read the needed matrices sequentially first. At an assumed 1 Gbit/s, moving 6 GB takes about 50 s, against about 40 s plus 51 s to decompress for the 4.9 GB OMX. Copying the store to local disk is the decided route; time one real copy from the shared drive to confirm it.
- **Read-ahead:** turning it off (`access="random"`) sounded right for scattered OD lookups but measured 10 times slower (59 s vs 6 s for 1M tours cold), so the store leaves it on.
- **Tooling that still needs OMX:** `export_omx()` writes a standard chunked, gzip OMX from the store, with the original matrix names and zone mapping. Emme, Cube, TransCAD, ActivitySim and OMX viewers keep working off OMX. Each `.npy` also opens on its own in NumPy, R (`RcppCNPy`) and others.
- **Why not Feather or Parquet:** a wide table (one column per matrix, 25M rows) works but adds nothing over `.npy`, and rewriting one matrix means rewriting the file. Parquet can't be memory-mapped. ActivitySim 1.6 can read Parquet skims, which helps exchange only.
- **Why not HDF5 contiguous:** nearly as fast as `.npy`, but it fails the OMX validator anyway, so it loses OMX's main benefit and keeps the HDF5 dependency.

## The skim store

Code: `choicegraph/skimstore.py`. Tests: `tests/test_skimstore.py`, 16 tests (they need `h5py`, which the `test` and `omx` extras install).

```python
from choicegraph import convert_omx, SkimStore, export_omx

convert_omx(["highway.omx", "transit.omx"], "skims/2026_base")  # one-off; names split on "__" into (name, period)
skims = SkimStore.open("skims/2026_base", local_copy="/local/skims")  # sync from a share, then open lazily
skims.memory_plan(names={"CAR_TIME", "PT_IVT"})  # bytes a run will touch
skims.prefetch(periods={"AM"})  # optional sequential warm-up
ctx = DataContext(..., skims=skims)  # drop-in for any Skims
export_omx(skims, "for_emme.omx")  # back to standard OMX
```

- Layout: `manifest.json` (format version, shape, dtype, zone mapping name, source OMX paths, sizes and dates, per-matrix original name, attributes, offset in the data file and the largest float32 rounding change), `zones.npy`, and one `skims.bin` that holds every matrix (format `choicegraph-skims/3`, 2026-12-16; the measurements below were made on one `.npy` per matrix, format 2). The packing is why a run holds 13 file handles rather than 1,497: Python's `mmap` keeps a handle for every map, which stopped a 5,000-household run at step 3 under a Mac's default limit of 256. The full MTC store went from 1,616 files to 3 (3,200,361,625 bytes to 3,204,878,872: 16 KB alignment padding in place of `.npy` headers), and opening all 826 matrices from 0.45 s to under 0.01 s. Matrices without a period are stored as `ALL` and serve every period.
- The manifest is written last, so a half-finished conversion is never opened as a store.
- Zone ids map to rows through a direct lookup table, and an unknown zone error names the zone and where it is (the journey worked example found the old message named neither).
- The converter holds about 64 MB at a time, whatever the file size (peak 580 MB for the 4.9 GB file).
- The spec namespaces `od.<MATRIX>` and `do.<MATRIX>` map straight onto `lookup(name, orig, dest, outbound_period)` and `lookup(name, dest, orig, return_period)`; the store itself has no spec syntax.

## Found along the way (not skim format, worth fixing next)

- **Destination choice holds about 3 GB of private memory at 5,000 zones whatever the chunk size** (100 or 500 choosers gave the same). Something in the logsum step builds full zone-by-zone arrays. At 1M tours plus destination choice with chunk 500, the process was killed for memory on this 15 GB machine.

## Files

- `scripts/`: data generator, converters, benchmark (`bench.py`, `run_matrix.sh`), profile, network test, chart.
- `results/`: raw JSON lines for every run, chart. The two Feather lz4 full-load rows in `results.jsonl` came from a bug in my reader (it decompressed every column for each one); `feather_lz4_rerun.jsonl` has the corrected runs used above.
- The choice step demo is `scripts/run_stm_scale.py` (Linux only), with specs `stm_tour_mode.yaml` and `stm_work_destination.yaml` in `benchmarks/skims/specs`.
- Scripts read and write their data under `$SKIM_DATA` (default `./data`).
- Not kept: the 40 GB of synthetic skims. `python scripts/gen_skims.py skims.omx 5000` recreates the OMX in about 3 minutes.

## Compact skims trial (PR 255, 2026-12-16)

A skim with few distinct values is kept as 1-byte or 2-byte codes plus a table of its exact float32
values (`choicegraph-skims/2`, `convert_omx(..., codes="exact")`; `"off"` keeps float32). Whole
MTC region (1,454 zones, 826 matrices, 50,000 households, seed 0), one cloud machine (4 vCPU Xeon
2.1 GHz, 15.6 GB, one session, nothing else running), `--option log.reasons=none`, page cache
warmed for the store under test and emptied of the other. Raw files: `results/compact/`; scripts
`bench_run.py`, `bench_lookup.py`, `digest_run.py` here and `benchmarks/kernels/compare_runs.py`.

**Result against the pass bar: all three pass.**

| Bar | Float32 store | Compact store | |
| --- | --- | --- | --- |
| Same choices | 3,035,470 choices | 0 differ; largest logsum and probability difference 0; order-free digest of households, persons, tours and trips equal | pass |
| Run at most 5% slower (median of 3, warm-up first, taking turns) | 79.4 s | 77.3 s (2.7% faster) | pass |
| Shared skim bytes at least 30% lower | 6.56 GB resident after a cold run (6.49 GB of matrices the specs read) | 2.89 GB resident (2.76 GB of matrices the specs read) | 56% lower, pass |

Other numbers (same session):

| | Float32 | Compact |
| --- | --- | --- |
| Store on disk, with transposed copies | 7.21 GB | 3.21 GB |
| Runs, seconds from the harness (3 runs) | 96.3, 89.1, 87.1 | 90.1, 84.0, 88.3 |
| Peak RSS of a run (counts mapped skim pages) | 6.96 GB (6.92 to 7.01) | 4.04 GB (4.02 to 4.05) |
| Three scenarios at once, 10,000 households each, seeds 1 to 3, cold cache: machine memory growth including page cache | 9.5 GB | 5.4 GB (43% lower) |
| the same, memory held by the processes (MemTotal - MemAvailable) | 2.30 GB | 2.37 GB |
| the same, seconds for each scenario | 51.1, 50.0, 52.1 | 47.8, 47.8, 48.8 |
| Cold page cache, whole run (one run each), steps 1 and 2 | 4.0 s, run 83.1 s | 3.3 s, run 78.8 s |
| Kernel compile, first run on an empty cache (36 kernels) | 133 s | 150 s (+13%) |
| `choicegraph compile`, 29 kernels on 4 processes; the tour mode kernel | 49.9 s; 28.9 s | 51.5 s; 42.7 s |
| 12 measures x 12M lookups, parallel gather (uint8 matrices) | 1.73 s | 1.90 s (+10%) |
| the same, uint16 matrices | 1.85 s | 2.10 s (+14%) |
| the same, NumPy on one core, uint16 | 5.95 s | 6.57 s (+10%) |

Steps more than 10% slower (medians of 3): `trip_destination` 7.90 s to 9.21 s (+17%, slower in
all three pairs: it reads a skim for every trip and zone). `joint_tour_participation` (1.41 to
1.56 s) and `school_escorting_outbound_cond` (0.49 to 0.54 s) are under two seconds and inside the
spread. `school_location` (1.41 to 1.09 s) and `workplace_location` (2.43 to 1.44 s) are faster.

The float32 path on this branch against main (3 runs each, taking turns, later in the session when the
machine was slower): 86.5 s to 89.8 s (+3.9%), `trip_destination` 8.36 s to 9.54 s. The same step
slows on a float32 store, so part of its cost is the skim read through a function (`cell`) in every kernel,
not the decoding. Making that function inline (`inline="always"`) did not give a clear gain over the noise
and was left out.

Demand and supply loop (`examples/mtc_loop`, 5,000 households, 25 zones, three passes, float32 vs
compact store): the same demand change (1.70%, 0.85%), 25 kernels compiled in pass 1 (102.5 s vs 154.5 s) and
none after: the example's first step writes float32 versions of every car skim before any model reads one, so no leg
changes type in the loop. Pass 2 and 3 took 21.5 s and 21.6 s on float32, 23.9 s and 23.6 s on the compact store (+11%).

ActivitySim parity (`tests/test_activitysim_parity.py` on a compact store of prototype_mtc): passes, largest
probability difference 1.75e-7.

How a kernel reads a leg: the first design passed four fixed-type arrays for every leg (float matrix,
uint8 codes, uint16 codes, values) and picked by array size, one compiled kernel for any mix. It made
the mode choice kernel compile 102 s instead of 28 s and was dropped. Now a leg is a float32 matrix or a
`(codes, values)` tuple and Numba compiles for the types. To keep one compile for every pair of periods,
all periods of a skim share one width of codes, and a skim with any period over 65,536 values is float32 in
every period (this costs 3% of the compact size: 2.85 GB instead of 2.76 GB of the matrices the specs read).
`choicegraph compile` reads the store's manifest to build kernels for the coded legs; with no store built yet it
builds them for float32 and says so.

### Winning back trip_destination (follow-up, 2026-12-16)

The cost above was not the `cell` call and not the decoding. Numba counted a reference to every skim
array on each call to an alternative's function, with an atomic operation on a count all threads share, and a coded
skim is two arrays. A logsum kernel's functions make no arrays, so they now switch counting off
(`_nrt=False`, `logsum_numba.py`, `kernel_source.CELL`). Same machine and data as above (50,000
households, whole region, 4 vCPU), the step resumed from the checkpoint before it, medians of 3 taking
turns, kernels warm:

| `trip_destination` | pre-255 main (f3ad990) | main with #255 | this change |
| --- | --- | --- | --- |
| float32 store | 7.23 s | 6.86 s | 5.83 s (-19% against pre-255) |
| compact store | | 8.04 s | 5.83 s (-27% against main) |

The trip mode logsum kernel alone, 485,812 pairs, 148 skims: 0.28 s to 0.145 s on float32, 0.39 s to 0.125 s
compact. 0 of 3,035,369 choices differ from the pre-255 run on either store (largest logsum and probability
difference 0). `choicegraph compile` on an empty cache and the compact store: 46.8 s against 48.2 s on main.
A whole run on the compact store, one run each, warm: 63.2 s against 63.0 s (other steps hardly use the logsum kernels).
Taking each skim out of the tuple before the loop (instead of `_nrt=False`) gave a similar speed but compiled the mode
kernels in 88 s instead of 21 s, so it was dropped.
