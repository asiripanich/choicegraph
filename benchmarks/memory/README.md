# Memory held per household

How much memory a run holds, and by what. Memory is the limit on how many households and
scenarios fit on a machine, so every change that stores, copies or keeps data runs this
and records the figure.

The tools and a test:

| | What it does |
|---|---|
| `measure.py` | Runs a project as `choicegraph run` does and, after each step, records the process's own memory and an inventory of every Polars column and NumPy array the project holds. `held(project)` is the inventory in bytes by holder. |
| `analyze.py` | Prints one step's inventory by holder, by table and by dtype. |
| `peak.py` | Peak own memory inside each step (what `measure.py` misses between steps) and a trail of where it rose. See Peak inside steps below. |
| `digest.py` | Prints the DIGEST of saved runs, one line each: runs that made the same choices print the same. |
| `blocks.py` | Runs `choicegraph run` in one piece or in `--blocks B` or with `--workers N` and adds up the own memory of the command and every process it starts, every 20 ms: the peak over all live processes, the peak of each phase (for a loop, of each pass's phases), wall time and the DIGEST. |
| `tests/test_memory_held.py` | Runs the MTC starter on its 5,000 households and fails when held bytes per household, or the trip matrices, pass a ceiling. |

## Run it

Whole-region data and project (the 100,000-household sample downloads 1 GB once; use the
cloud machine, 4 vCPU and about 16 GB):

```bash
uv sync
python benchmarks/aequilibrae/region.py /tmp/work/cache /tmp/work/region100k --households 100000
python benchmarks/kernels/region_project.py /tmp/work/region_project
uv run python benchmarks/memory/measure.py /tmp/work/region_project /tmp/work/region100k /tmp/work/skims 50000 /tmp/work/OUT \
    --only=stop_frequency,trip_mode_choice,trip_distances
uv run python benchmarks/memory/analyze.py /tmp/work/OUT "(end)"
```

The first run builds the skim store (2.1 GB) and compiles the kernels; leave it out of any
comparison. 50,000 households take about 3 minutes. `--only` takes the inventory only at
the named steps and at the end (it takes a few seconds each time). `--teardown` drops the
holders one at a time at the end, so the process's memory can be checked against the
inventory.

The test needs ActivitySim's prototype_mtc data (25 zones, 5,000 households):

```bash
activitysim create -e prototype_mtc -d $CHOICEGRAPH_BENCH_DATA
uv run pytest --runbenchmark tests/test_memory_held.py -n 0 -s
```

It takes under a minute once the kernels are cached and prints the held bytes by holder.
The benchmark tier does not run in CI, so **a memory PR runs this test itself and records
the figure in its description**. Each memory PR lowers the two ceilings at the top of the
test to about 10% above its new figures.

## What each number means

- **own**: the process's memory as the step table shows it, without the parts of files in
  memory (mostly memory-mapped skims, which scenarios share). `gc` and `trim` repeat it
  after `gc.collect()` and `malloc_trim(0)`. On Linux `own` includes memory Polars'
  allocator has freed but not returned, about a third between steps; `lazyfree` and
  `anon` come from `/proc/self/smaps_rollup`.
- **inventory**: the bytes of every Polars column and NumPy array reachable from the
  project, each buffer counted once, by its address, under the first holder that reaches
  it. A column two holders share (a snapshot's view of a stored table) counts under the
  stored rows only. A memory-mapped array counts as 0. `est` is Polars' own estimate,
  which counts a shared buffer in every column that uses it.
- **python**: `sys.getsizeof` of the Python objects around them. Small, and not in the
  inventory total.
- **DIGEST**: height and a row hash of households, persons, tours and trips at the end, with
  the columns sorted by name, integers as Int64 and labels as text, so that how a column is stored
  (Int8 or Int64) does not change it. A storage or bookkeeping change must leave it as it was.

The holders: `world.rows` (stored rows, with their one-target links as columns), `world.links` (pairs of
links to many rows only), `world.derived` (the derived column
cache), `snapshot.*` (the view of the tables), `project.results`,
`project.matrices` (trip matrices), `project.models` (compiled models; fixed per scenario),
and `other` (extra tables, timetables, chains and the rest).

## Baseline

Results do not depend on the order of the input rows (a household's members are summed in
person-id order, and CDAP ties in age and type break by person id). Main gives this digest,
50,000 households of the 100,000 sample, seed 0, and it is the same when the rows of
`households.csv` and `persons.csv` are shuffled:

- DIGEST (columns sorted by name), since the year left the random stream names (single year,
  step 3; every draw changed, like a new seed):
  households `[50000, "7758243950016477689"]`, persons `[130982, "1155117607248616433"]`,
  tours `[189055, "12951996133409419416"]`, trips `[473934, "8824127198480405595"]`.
  Before step 3 (names ended in `@<year>`): households `2248946751013537982`, persons
  `15881988247005771864`, tours `[189161, "3568532732257145870"]`, trips `[474078, "4172863321016583569"]`.
  Counts and shares of tours and trips by purpose and mode, before and after, differ by no more
  than sampling noise (largest 3.2 standard errors of 62 comparisons; trips of one purpose
  cluster by tour, so their standard error is larger than the one used); the full table was kept
  outside the repository.
- Before this change, with the same sorted input, the households hash was `13354532471299426146`
  (the last bits of the float sums over members, such as `total_hh_dist_to_work`) and the other
  three tables were the same as above. With the input shuffled, the old code gave other results in
  all four tables (189,285 tours and 474,384 trips, against 189,161 and 474,078).
- Run time, all steps, 3 runs a side taking turns, same machine: 76.8 s (main before) and 86.4 s
  (after) in the first set, 75.0 s and 75.3 s in a second set with the order reversed; the first set
  was slower on the branch side only because of the order. All the sorting in a run takes 0.65 s
  (238 sorts, 14.9 million rows in all).
- The one-state store (single year, step 2) against the store before it, three runs a side: all
  steps 80.7 s against 82.4 s. Own memory at trip_modes 0.75 GB against 0.92 GB, at the end
  0.67 GB against 0.76 GB. Held at trip_modes, MB: stored rows 162 (136), links 0 (69),
  derived cache 11, extra 10.

Narrow stored types (integers in the smallest type that fits, no weight column of 1.0, chains as
arrays; model steps are given only the columns describe lists): the digest is unchanged (it hashes
values, not types, and main's digest is the same under that rule). Held per household in the MTC
ceiling test 4,678 -> 3,288 B. At 50,000 households, end of run, inventory 0.32 -> 0.24 GB,
`world.rows` 162 -> 117 MB, `snapshot.partial` 133 -> 93 MB.

Labels as Enums (a text column with up to 255 labels, or more while each is used by 16 rows or
more, is a Polars `Enum`, 1 or 2 bytes a row; a write with a new label makes a new Enum type): digest
unchanged. MTC ceiling test 3,288 -> 1,919 B per household (ceiling 2,110). At 50,000 households,
end of run, inventory 0.24 -> 0.11 GB, `world.rows` 117 -> 64 MB, `snapshot.partial` 93 -> 25 MB.

A step's snapshot is let go when the step ends (the next one takes the derived columns still wanted from the
cache): digest and run time unchanged. MTC ceiling test, now counted before anything is viewed, 3,447 -> 903 B per
household (ceiling 1,000). At 10,000 households of the region, end of run, snapshot 37 -> 0 MB.

## Baseline before the one-state store

Main at `cc4f847`, 50,000 households of the 100,000 sample, seed 0, on the cloud machine:

- DIGEST (columns sorted by name, so the order of derived columns does not matter):
  households `[50000, "4984742266518128614"]`, persons `[130982, "6691411853843998949"]`,
  tours `[189173, "11945092204237107053"]`, trips `[474097, "2900493689511744641"]`.
  Main at `ccaf4ba` gives the same. The first digest, with columns in table order
  (households `13006677151964084722`, persons `12676513050828733626`, tours
  `8741661332789982577`, trips `8247103753770120427`), differs from this one only by that order.
- All steps 166 to 170 s. Own memory at trip_modes 1.18 to 1.29 GB, at the end 2.8 GB.

| Held at the end | MB |
|---|---|
| Trip matrices (fixed per scenario: 100 dense float64 matrices of 1,475 zones) | 1,741 |
| Derived cache | 239 |
| Snapshot | 158 |
| Stored rows | 142 |
| Results | 100 |
| Links | 73 |
| Extra tables, timetables, chains | about 30 |
| Bare process | 330 |

That is about 15 KB per household at 100,000 households, against about 0.6 KB that the
stored data needs.

The test's own baseline, main at `794e94b`, MTC starter, 5,000 households (bytes), next to
main at `10ef41a` before the results were trimmed (#232) and the trip matrices made sparse (#234):

| Holder | Held at `794e94b` | At `10ef41a` |
|---|---|---|
| Derived cache | 14,956,548 | 14,956,548 |
| Snapshot | 9,034,683 | 9,034,683 |
| Stored rows | 7,397,769 | 7,397,769 |
| Results | 18,159 | 5,380,080 |
| Links | 3,580,736 | 3,580,736 |
| Models | 2,109,541 | 2,109,541 |
| Other | 1,305,276 | 1,305,276 |
| Trip matrices | 58,616 | 220,200 |

7,259 per household without the trip matrices and the compiled models (8,331 before); after
the derived cache is released (PR E) 6,722 (derived cache 0; the snapshot holds 21 MB because the
final view works out every column); after a step's view stops copying stored columns (PR F) 5,342
(snapshot 14.7 MB, which is the derived columns of that final view; stored rows 7.3 MB, links 3.5 MB);
the ceilings were then 5,900 and 64,500 bytes, and are now 1,000 and 64,500. Sparse matrices cost by trips, not by zones squared, so
the region's 1,475 zones hold the same few MB per 50,000 households as here; the dense 1,741 MB
in the table above is gone.

## Peak inside steps

`measure.py` reads memory after each step, which misses copies made and freed inside one. `peak.py` samples
own memory (resident minus shared pages, so the memory-mapped skims are left out) every 20 ms on a thread and prints,
for each step, `PEAK <step> <s> before <GB> peak <GB> (+rise) after <GB>`. For a step that rises by more than 0.2 GB it also
prints a trail for each function that ran while memory rose by over 60 MB: `L<line> <own when the line was first seen> > <highest own on it>`;
the rise belongs to the lines before a number and to the line up to its second number.

```bash
uv run python benchmarks/memory/peak.py /tmp/work/region_project /tmp/work/region100k /tmp/work/skims 100000 /tmp/work/PEAK
```

Run it warm (a first run compiles kernels and adds about 0.6 GB that is not the model's). `--probe` also reads memory after
`gc.collect()` and `malloc_trim(0)`, `--trace a,b` adds tracemalloc for NumPy and Python in those steps, `--teardown` ends with the
inventory by holder. It writes `PEAK/peaks.json`.

KB per household: run twice at two sizes (say 25,000 and 100,000), then
`uv run python benchmarks/memory/peak.py --slope PEAK_25K,PEAK_100K` prints each step's rise at both sizes and the
KB its peak grows per household. A step bounded by `chunk_mb` shows about 0.

Peak per step on the MTC region at 100,000 households (2026-12-16, before vehicle allocation ran in chunks; rise = peak minus the step's start):

| step | rise GB |
|---|---|
| vehicle_allocation | 1.21 |
| trips | 0.82 |
| trip_destination | 0.69 |
| trip_mode_choice | 0.69 |
| stop_frequency | 0.59 |
| trip_scheduling | 0.53 |
| non_mandatory_tour_frequency | 0.49 |
| cdap | 0.49 |
| trip_distances | 0.48 |
| tours | 0.43 |
| accessibility | 0.44 (fixed, does not grow with households) |

Held memory at that size is 0.22 GB (2.2 KB per household); the peak grows in a straight line, about 15 KB per household at the worst step.
