# Workers, memory and chunks

**A run needs no setting to be fast.** With nothing set, it looks at the cores, the free memory and the number of households, and
divides the households so that every core has work and the run stays within the memory.

```{raw} html
:file: _generated/showcase/every-core.html
```

The seconds are of whole runs of the MTC starter, with shadow prices, in the cloud (Intel Xeon, 2.1 GHz).

**Coming from ActivitySim:** there is no `chunk_size` to train and no `num_processes` to choose, and the choices are the same however a run is split.

```{raw} html
:file: _generated/showcase/video-whole-region.html
```

## The picture

```{raw} html
:file: _generated/showcase/workers-blocks.html
```

The peak follows the size of a block, not of the region. A small run is in one piece: one process, with no shared or combine phase.

## Which option when

| you want | set | what happens |
|---|---|---|
| a run to stay inside some memory | `--memory GB` (or `memory:`) | the blocks are picked for that much |
| another number of blocks at once | `--workers N` | N blocks run at the same time; `1` is one after another |
| the run to use fewer cores (a shared machine, many scenarios, a fair timing) | `--cores N` (or `cores:`) | every thread and process is held to N |
| exactly B blocks | `--blocks B` | overrides the number the budget picks |
| one step on every household together, or in its own blocks | [`blocks:` on the step](#blocks-for-one-step-blocks) | the run is divided again between its steps |
| a step to use less working memory | `chunk_mb:` | smaller chunks inside a step |

[The app](ui-project.md#run-size-and-speed) sets `memory:`, `cores:` and `chunk_mb:` for this computer, under **Run size and speed**.

## What a run picks

```{raw} html
:file: _generated/showcase/video-every-core.html
```

One number of blocks for the whole run, before it starts. The first lines say what it picked and why, and
`choicegraph check PROJECT --blocks` says it without running:

```text
memory: 14.2 GB (15.9 GB available at start, less a 10% margin of 1.7 GB on 16.9 GB);
500,000 households; one piece would take about 4.2 GB; the run is in 4 blocks of about
125,000 households, 4 at once, to use the 4 cores
```

- **As many blocks at once as the cores**, up to 8, in the fewest blocks that keep the memory within 85% of the budget. With less memory
  the blocks get smaller before fewer run at once. Each costs 6 to 9 seconds to start.
- **On more than 17 logical processors, up to half of them at once**, each block with two threads or more. A small run takes fewer: of the
  numbers within 5% of the fastest, the fewest. No machine with more than 11 cores has been timed, so what more than 8 at once gain is
  calculated, not measured.

  | Logical processors | 2 | 4 | 8 | 16 | 28 | 32 | 64 |
  |---|---|---|---|---|---|---|---|
  | Most blocks at once | 2 | 4 | 8 | 8 | 14 | 16 | 32 |

- **One piece, when blocks would save little time**: a run on one core, or one of fewer than about 33,000 households on 4 cores (80,000 on 2).
- **One piece, when blocks could change a result**: where a Python step of your own [works out one number from every
  row](models/write-your-own-step.md#5-blocks-and-chunks), where rows of an input link two households, or where you ask for a
  [checkpoint that blocks can't make](models/call.md#checkpoints-of-a-run-in-blocks).
  A run that finds such rows late begins again in one piece, and says so.
- **It takes more memory than one piece**, within the budget: 4.3 GB and not 2.9 GB in the run above. For less, give `--workers 1`
  or a smaller `--memory`.
- **Several runs at once** (`--seeds`, `--scenario a,b`, `study`) [share the cores and the memory](scenarios.md#memory-and-time), and each picks
  its blocks for its share.

## Memory: `--memory`

The run's own memory, in GB (`16` or `16GB`) or as a percent of the machine's RAM (`80%`). The skims, which every process maps from the same files,
are not counted. Without it a run is given the memory available when it starts, as the system reports it, less 10% of the machine's RAM. In a container
both are of its limit. Files that the system only keeps in memory to read them again count as available.
[Figures for the MTC region](performance.md#less-memory-say-how-much-you-have).

**A project learns its own figure.** The first run in blocks estimates a block's memory from the MTC region, which is well above what many
projects take. A finished run in blocks writes what its busiest block took to run.json, and the next run of the
project uses that and 15% more, for blocks up to twice as large, on the same system with the same packages. Fewer and larger blocks
save some time. The run says which earlier run the figure is from. A run saved with `--no-save` teaches nothing.

Below about 6 GB more blocks can't help a region like MTC's: the shared phase holds every household at once while location choice finds
its shadow prices. The run then says that the shared phase alone is over the budget, and goes on.

<details>
<summary>How the memory is estimated</summary>

- The estimates are lines through measured runs of the MTC region (`FIGURES` in `core/parallel/budget.py`), and every phase is counted. They are higher
  on macOS, where a process keeps the large blocks of memory that it frees.
- Another project's steps can be bigger or smaller. A run in blocks prints each phase's real peak beside its estimate.
- When the skims do not fit in the free memory, each process also [keeps the skim values of its trips](#chunks-chunk_mb). The estimate counts them, and the run says how much that is. Skim stores that the run makes itself, on its first start, are not there to be counted yet.
- The households are counted from the file that `inputs:` names for `households`, and `sample:`. When they come from a python adapter
  or a `data:` function they can't be counted and the run is in one piece, so give `--workers` or `--blocks`.
- When a loop has tour or trip rows before it, or a step that makes them can't run in blocks, one process holds them all and blocks would not
  bound the peak. The plan names the step, and the run stays in one piece.

</details>

## Workers: `--workers`

`--workers N` runs N blocks at the same time, or as many as fit the budget, which the run says. `--workers auto` is as many as
[a run picks by itself](#what-a-run-picks), in blocks however small the run is. Threads alone stop near 1.6x, because some of a run uses one core. Each extra process costs about 0.5 GB.
[Measured speed-up](performance.md#many-cores-workers).

## Find the best number for your computer: `tune`

```{raw} html
:file: _generated/showcase/video-tune.html
```

```
choicegraph tune PROJECT
```

```text
run N blocks of 12,500 households ─┐
                                   ├─► predict the whole ─► more at once ── yes ─► try about 1.6 × N
run N blocks of 25,000 households ─┘   project at N         saves 5%?   └─ no ──► save max_workers:
```

A small sample would make more blocks look less useful than they are, so `tune` keeps the size of a block and changes only how many run together.
It starts at [what a run picks](#what-a-run-picks), climbs while that saves time, and times the best two again. If a second timing is more than 10% away, your
computer is busy with other work: nothing is saved, and you run it again later. A project with a loop is timed on one pass, without the road assignment.

It saves this, and leaves the rest of local.yaml as it is:

```yaml
# found by `choicegraph tune`: 2027-01-05, 32 cores, choicegraph 0.7.0
max_workers: 26
max_workers_cores: 32
```

- **A ceiling, not an order.** Small runs stay in one piece, and memory can still lower it. `--workers N` still runs N.
- **Another number of cores** (a new computer, a smaller virtual machine) means it is not used, and the run says to tune again.
- **Several runs at once** share it, as they share the cores.

Delete the two lines to go back to the default. To only measure what a run takes, use [`choicegraph benchmark`](cli.md#benchmark).

## What a run in blocks prints: `--verbose`, `--heartbeat`

On a terminal a run in blocks draws [one screen](cli.md#run). In a file or a pipe it prints a line for each phase and
each block, and one for a step that took over 10 seconds. Every 120 seconds it says how far it is: the blocks done, and
for each block that runs its step and the chunk it is in.

```text
-> blocks
21:26:07  b5   24/42  trip_mode_choice         96.3 s   3.55 GB  123 chunks
21:26:40  blocks, 1m 46s: 4 of 16 done
          b6   24/42  trip_mode_choice    1m 33s  chunk 118 of 123
          b7   11/42  workplace_location     12s
block 5 of 16 done in 131.0 s, 3.61 GB peak; the other blocks need about 4m
```

`--heartbeat SECONDS` (or `heartbeat: SECONDS` in local.yaml; the command line wins) changes the 120 seconds; 0 turns
those lines off. `--verbose` prints a line for every step of every block, on a terminal too. Either way the whole table of every block, with
rows, peak, engine and chunks, is in `run.log` in the run's folder: `grep "block 1 |" runs/base/run.log` is one block's.

## Cores: `--cores`

`--cores N` (or `cores: N` in local.yaml; the command line wins) is the most cores the whole run may use, threads and
processes together; the default is every core, or on Linux those that `taskset`, a batch scheduler or a container's set of
cores (`docker run --cpuset-cpus`) holds the command to. A container's limit on processor time (`docker run --cpus 2`, a CPU
limit in Kubernetes) is not seen: the default is still every core there, so give `--cores 2`. Every thread pool is sized to N
(Numba, BLAS, OpenMP, Polars), and so is every count of processes: blocks at once, the shared phase, kernel compiling. It
works on macOS, which cannot pin a process to cores.
The command starts itself again once, with the pools sized, because a library fixes its pool when it loads.

With `--workers W` the W processes share the N cores, N//W threads each, and a W above N is cut to N with a note.
A run never picks more blocks at once than N. `--cores 1` is one process on one thread:
blocks run one at a time. Without `--cores`, `--workers` is taken as given (up to 60 on Windows with a
Python before 3.13).

## Blocks: `--blocks`

The number of blocks. You rarely set it. Give it to repeat a run with an exact split, or when choicegraph cannot count the
households. `--blocks 4 --workers 2` is four
blocks, two at a time. Households go to a block by a keyed draw, so the split is the same in every run.

What runs where:

- **Shared:** the first steps, up to the last one where households meet before there are tours: shadow prices, the mean of
  `scale_operating_cost`. With `--workers N` it runs on N processes, each with a share of the households, which add up the zone
  counts of every shadow price round (the choices and prices are those of one process) and the costs behind the mean;
  with `shadow_pricing:` on a choice among entities or for choosers of no household (firms), or `with: pnr`, it stays one
  process and the plan says so. The blocks are then a multiple of N, so each block reads one process's save. A process costs about 0.7 GB more.
- **Blocks:** each block loads its households, runs every step left, saves and leaves. It holds every zone, truck and other row
  that belongs to no household too: what these choose, and the trips `od_matrices` counts of them, count once in the run.
  A person whose household is empty, where entities.yaml allows it (`missing: ok`), is in the first block, with that person's tours and trips.
- **Together:** every household again, for a step after that where households meet, such as `with: pnr` (a car park fills up), or one that
  says [`blocks: 1`](#blocks-for-one-step-blocks). Then blocks again.
- **Combine:** merges the blocks' files, adds up trip matrices, runs the steps that run once, such as the matrices
  file and road assignment.

Some steps can't run in blocks, such as one that counts the choices of every household into the zones. `choicegraph check --blocks`
names each of them, why, and whether `blocks: 1` lets it run ([what a step of your own may do](models/write-your-own-step.md#5-blocks-and-chunks)).

A row goes with one household, the one its first link leads to. A row that also links to a person of another household,
such as a lift with a driver and a rider, may be in one block and what it links to in another. Such a row of an
input file can't be used when several blocks run at once. A run that picked its blocks itself starts again in one piece when that fits
the memory, and stops when it does not. With `--workers` the run stops. With `--blocks` alone the blocks run one after another:
the run goes on, and what a step reads through the link is empty. Use `--blocks 1` for a project whose models read through one.

The same goes when persons of several households move to one new household (a care home, say) before
the blocks: each process holds some of the movers, and the household is in one block. `--blocks 1` runs the project in one
piece, whatever the memory, also one with a step that can't run in blocks.

A python summary that reads a household table keeps the columns it reads whole in the combine phase. Name the columns it needs
(`reads: [trips.auto_distance]`), or have it take other [summaries](models/summaries.md) instead (`summaries: [trips_by_zone]`).

Blocks do not go with `--until`. They [make checkpoints, and carry on from them](models/call.md#checkpoints-of-a-run-in-blocks).

## Blocks for one step: `blocks:`

Most steps run in the run's blocks. A step can say its own number, and `1` is every household together:

```{raw} html
:file: _generated/showcase/video-blocks-per-step.html
```

```{raw} html
:file: _generated/showcase/blocks-per-step.html
```

```yaml
# project.yaml
steps:
  activitysim.tour_mode_choice: {blocks: 1}    # every tour of the region at once
  activitysim.trip_mode_choice: {blocks: 4}    # larger blocks, or smaller ones
```

- **When to use it.** `blocks: 1` for a step that needs everybody: one that works out a mean, a rank or a count over all households, or limits
  a total. A number of its own for a step that needs more memory than the others (more blocks), or less.
- **It changes no choice of a shipped model.** A run in one piece takes no notice of it.
- **What it costs.** A change of blocks starts new processes, which load what the ones before saved: with 500,000 households of the
  MTC region, one step together takes the run from 172 s to 202 s (4 cores). Steps next to each other with the same number share their blocks.
- **Its memory.** A step that runs together holds the tables of every household, but computes them in chunks: 1.3 GB in that run, where four blocks
  at once take 3.7 GB. Large blocks run fewer at once when they would not fit the budget.

A step where households meet runs together by itself, so it needs no `blocks:`, and any number but 1 is refused there. `choicegraph check --blocks`
shows the plan:

```text
shared: 4 steps (shadow pricing)
blocks: from activitysim.auto_ownership to activitysim.vehicle_allocation
together: activitysim.tour_mode_choice (blocks: 1)
blocks: from activitysim.school_escort_tour_modes to activitysim.trip_scheduling
4 blocks: activitysim.trip_mode_choice
blocks: from activitysim.school_escort_trip_modes on
combine: activitysim.write_trip_matrices (runs once, after every block)
```

## A demand and supply loop in blocks

A [loop](models/loops.md) repeats the shared and blocks phases in every pass, and one more process then does what runs once a pass: it
adds up the blocks' trip matrices, averages them with the earlier passes and assigns the roads. It holds no household table.

```{raw} html
:file: _generated/showcase/loop-blocks.html
```

<details>
<summary>What goes from one pass to the next, and which loops are refused</summary>

- Only the skim versions, the averaged matrices, the shadow prices, what the once-a-pass steps keep (the last road volumes) and the
  households skipped so far. Every pass starts from the tables as they were before the loop.
- The steps before the loop run once, and those after it run in blocks on the roads of the last pass. The run keeps one pass's blocks on
  disk at a time.
- `demand_change` and the final tables are what one process makes, but for the last digit of sums.
- Refused, and `check --blocks` says so: a step that asks in a block for a result that only the shared phase holds
  (`iteration_before`), a loop whose household steps come after a step that runs once a pass, and two loops that both run after
  the shared phase.

</details>

## Chunks: `chunk_mb`

Inside every process a step computes utilities for its choosers a chunk at a time, so a step's working arrays stay
within `chunk_mb` (default 512 MB). Chunks do not split the run across processes and do not change a choice. Set
`chunk_mb:` in local.yaml or on a step to use more or less; `chunk_mb: null` runs all choosers at once. A step that
must bind every row at once says why in the `all_at_once` column of steps.csv.
[Detail](concepts/packages.md#memory).

When a model's skims do not fit in the free memory, a step also keeps the skim values of its trips, up to `chunk_mb` more. So a mode choice or
a tour's time reads each skim from the disk once, not at every chunk ([how](develop/skims.md#skims-larger-than-the-memory)).

## Why the choices do not change

Every draw depends only on the seed, the step and the chooser. So any number of blocks, any number of workers and any
chunk size give the same choices (on 50,000 MTC households, 0 of 3,026,371 differ between one piece and 4 workers).
Sums such as trip totals can differ in the last digit, from the order blocks are added.

One thing can change them: a Python step of your own that works out a number from all the households, such as their mean income,
gets that of its block. `choicegraph check` and the run name such a line in a note, where the code shows it. [Where to work it out instead](models/write-your-own-step.md#5-blocks-and-chunks).
