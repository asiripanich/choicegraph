<!-- Copied from docs/workers-memory-chunks.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Workers, memory and chunks

**Most runs need one option: how much memory the run may use.** `choicegraph run PROJECT --memory 16` (or
`memory: 16` in [local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml)) and choicegraph works out the rest. Everything below says what it does, and when you
would set something else.

**Coming from ActivitySim:** `--memory` replaces `chunk_size` and chunk training, and `--workers` replaces
`multiprocess` and `num_processes`. Nothing is trained, and the choices are the same however the run is split.


## The picture


Only as many blocks as fit the memory budget are alive at once, so the peak follows the size of a block, not of the region.
A run that fits the memory budget has one block and no shared or combine phase of its own: it is one process, one piece.
The choices are the same whichever way a run is split, and a run that cannot be split so stops and says why.

## Which option when

| you want | set | what happens |
|---|---|---|
| a run to stay inside some memory | `--memory GB` (or `memory:`) | choicegraph picks the blocks and how many run at once |
| the run to use more cores | `--workers N` (or `auto`) | N blocks run at the same time |
| the run to use fewer cores (a shared machine, many scenarios, a fair timing) | `--cores N` (or `cores:`) | every thread and process is held to N |
| exactly B blocks | `--blocks B` | overrides the number the budget picks |
| one step on every household together, or in its own blocks | [`blocks:` on the step](#blocks-for-one-step-blocks) | the run is divided again between its steps |
| a step to use less working memory | `chunk_mb:` | smaller chunks inside a step |

With nothing set, the run is given the memory available when it starts (as the OS reports it) less a margin of 10% of the machine's RAM, and runs in one piece if that fits. In a container both are of its limit. Files that the system only keeps in memory to read them again count as available. The run prints the figure and how it was worked out.

## Memory: `--memory`

The run's own memory, in GB (`16` or `16GB`) or as a percent of the machine's RAM (`80%`). The skims, which every process maps from the same files, are not counted. If the whole run
fits, it runs in one piece. If not, the households are divided into blocks, and only as many blocks as fit are alive at
a time, so the peak depends on the size of a block and not of the region. `choicegraph lint PROJECT --blocks` prints
the pick without running, and a run in blocks prints each phase's real peak beside its estimate.
[Figures for the MTC region](https://cg.amarin.dev/stable/performance.html#less-memory-say-how-much-you-have).

Below about 6 GB more blocks can't help a region like MTC's: the shared phase holds every household at once while location choice finds
its shadow prices. The run then says that the shared phase alone is over the budget, and goes on.

<details>
<summary>How the blocks are picked</summary>

- One piece, when its estimate fits. Otherwise as many blocks at once as the cores (up to 8) and 85% of the budget allow, with at least
  100,000 households in each, since each block pays a fixed cost to start. If no such pick fits, one block at a time, in the fewest
  blocks that fit. Every phase is counted.
- The estimates are lines through measured runs of the MTC region (`FIGURES` in `core/parallel/budget.py`), meant to be a little high.
  A project whose steps are bigger or smaller sees other real figures, and a run in blocks prints them: each phase's peak beside its
  estimate, and the memory a household took in the busiest block.
- Blocks pay off when the households, not the zones, set the peak. At 100,000 households two blocks at once are no better than one piece.
- The households are counted from the file that `inputs:` names for `households`, and `sample:`. When they come from a python adapter
  or a `data:` function they can't be counted, so give `--blocks`.
- When a loop has tour or trip rows before it, or a step that makes them can't run in blocks, one process holds them all and blocks would not
  bound the peak. The plan names the step, and the run stays in one piece.

</details>

## Workers: `--workers`

`--workers N` runs N blocks at the same time. It is for speed: a run in one process is held back by the steps that
use one core, so threads stop near 1.6x. `--workers auto` takes what the memory budget picks (or the number of cores,
up to 8, when one piece fits). With `--workers` the run goes in blocks even when one piece would fit, and if N blocks
do not fit the budget, fewer run at once and the run says so. Each extra process costs about 0.5 GB.
[Measured speed-up](https://cg.amarin.dev/stable/performance.html#many-cores-workers).

## What a run in blocks prints: `--verbose`, `--heartbeat`

On a terminal a run in blocks draws [one screen](https://cg.amarin.dev/stable/cli.html#run). In a file or a pipe it prints a line for each phase and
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
`--workers auto` and the memory budget never pick more blocks at once than N. `--cores 1` is one process on one thread:
blocks run one at a time. Without `--cores`, `--workers` is taken as given (up to 60 on Windows with a
Python before 3.13).

## Blocks: `--blocks`

The number of blocks. You rarely set it: `--memory` or `--workers` picks it. Give it when choicegraph cannot count the
households (they come from a python adapter) or to repeat a run with an exact split. `--blocks 4 --workers 2` is four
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

Some steps can't run in blocks, such as one that counts the choices of every household into the zones. `choicegraph lint --blocks`
names each of them, why, and whether `blocks: 1` lets it run ([what a step of your own may do](https://cg.amarin.dev/stable/models/write-your-own-step.html#5-blocks-and-chunks)).

A row goes with one household, the one its first link leads to. A row that also links to a person of another household,
such as a lift with a driver and a rider, may be in one block and what it links to in another. With
`--workers` such a row of an input file stops the run. With `--blocks` or `--memory` the run goes on, and what a step
reads through the link is empty. Use `--blocks 1` for a project whose models read through one.

With `--workers`, a run also stops when persons of several households move to one new household (a care home, say) before
the blocks: each process holds some of the movers, and the household is in one block. `--blocks 1` runs the project in one
piece, whatever the memory, also one with a step that can't run in blocks.

A python summary that reads a household table keeps the columns it reads whole in the combine phase. Name the columns it needs
(`reads: [trips.auto_distance]`), or have it take other [summaries](https://cg.amarin.dev/stable/models/summaries.html) instead (`summaries: [trips_by_zone]`).

Blocks do not go with `--from`, `--until` or `--checkpoint`.

## Blocks for one step: `blocks:`

Most steps run in the run's blocks. A step can say its own number, and `1` is every household together:


```yaml
# project.yaml
steps:
  activitysim.tour_mode_choice: {blocks: 1}    # every tour of the region at once
  activitysim.trip_mode_choice: {blocks: 4}    # larger blocks, or smaller ones
```

- **When to use it.** `blocks: 1` for a step that needs everybody: one that works out a mean, a rank or a count over all households, or limits
  a total. A number of its own for a step that needs more memory than the others (more blocks), or less.
- **It changes no choice of a shipped model.** A step's `blocks:` says how it is run, so a run in one piece takes no notice of it.
- **What it costs.** Every change of blocks starts new processes, which load what the ones before saved: with 500,000 households of the
  MTC region, one step together takes the run from 172 s to 202 s (4 cores). Steps next to each other with the same number share their blocks.
- **Its memory.** A step that runs together holds the tables of every household, but computes them in chunks: 1.3 GB in that run, where four blocks
  at once take 3.7 GB. Large blocks run fewer at once when they would not fit the budget.
- Tours and trips are not in memory twice, and the numbers need not divide each other: a block reads each save that holds some of its households.

A step where households meet runs together by itself, so it needs no `blocks:`, and any number but 1 is refused there. `choicegraph lint --blocks`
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

A [loop](loops.md) repeats the shared and blocks phases in every pass, and one more process then does what runs once a pass: it
adds up the blocks' trip matrices, averages them with the earlier passes and assigns the roads. It holds no household table.


<details>
<summary>What goes from one pass to the next, and which loops are refused</summary>

- Only the skim versions, the averaged matrices, the shadow prices, what the once-a-pass steps keep (the last road volumes) and the
  households skipped so far. Every pass starts from the tables as they were before the loop.
- The steps before the loop run once, and those after it run in blocks on the roads of the last pass. The run keeps one pass's blocks on
  disk at a time.
- `demand_change` and the final tables are what one process makes, but for the last digit of sums.
- Refused, and `lint --blocks` says so: a step that asks in a block for a result that only the shared phase holds
  (`iteration_before`), a loop whose household steps come after a step that runs once a pass, and two loops that both run after
  the shared phase.

</details>

## Chunks: `chunk_mb`

Inside every process a step computes utilities for its choosers a chunk at a time, so a step's working arrays stay
within `chunk_mb` (default 256 MB). Chunks do not split the run across processes and do not change a choice. Set
`chunk_mb:` in local.yaml or on a step to use more or less; `chunk_mb: null` runs all choosers at once. A step that
must bind every row at once says why in the `all_at_once` column of steps.csv.
[Detail](packages.md#memory).

## Why the choices do not change

Every draw depends only on the seed, the step and the chooser. So any number of blocks, any number of workers and any
chunk size give the same choices (on 50,000 MTC households, 0 of 3,026,371 differ between one piece and 4 workers).
Sums such as trip totals can differ in the last digit, from the order blocks are added.

One thing can change them: a Python step of your own that works out a number from all the households, such as their mean income,
gets that of its block. `choicegraph lint` and the run name such a line in a note, where the code shows it. [Where to work it out instead](https://cg.amarin.dev/stable/models/write-your-own-step.html#5-blocks-and-chunks).
