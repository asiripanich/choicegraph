# Performance and parity

How choicegraph's [MTC starter project](extensions/activitysim/index.md) compares with
ActivitySim 1.6.0: [how long a run takes and how much memory it uses](#v0-1-0-benchmark),
and [whether the two simulate the same thing](#parity-with-activitysim).

(v0-1-0-benchmark)=
## The v0.1.0 benchmark

choicegraph is 3 to 7 times faster than ActivitySim 1.6.0 with sharrow, and on the smaller tests its peak memory is a half to a fifth of ActivitySim's. On the whole MTC region it is about 18 times faster, and ActivitySim could not run the region in one go.

The choicegraph figures were measured on 23 December 2026 at commit `bd2cfa4d`, on mains power with Low Power Mode off. The one exception is the whole region on 8 cores with shadow pricing off, measured on 24 December at commit `9c59d103` (main at `6bcaf9b2` plus the memory fix that became #579). The other rows have not been
measured again with that fix. The ActivitySim figures are from 17 and 18 December 2026, and we did not run it again.

| Test | choicegraph | ActivitySim | choicegraph is |
| --- | --- | --- | --- |
| MTC, 100,000 households, 1 core | 65 s, 5.1 GB | 437 s, 13.6 GB | 6.7 times faster |
| MTC, 100,000 households, 4 cores | 32 s, 7.1 GB | 222 s, 14.3 GB | 6.9 times faster |
| SANDAG ABM3, 50,000 households, 1 core | 122 s, 2.5 GB | 375 s, 11.8 GB | 3.1 times faster |
| MTC whole region, 2.9 million households, 8 cores, no shadow pricing | 6.3 min, 23 to 24 GB | 2 hours (ten runs of a tenth), 18 to 19 GB each | 19 times faster, 9 times less CPU time |
| MTC whole region, 1 core, shadow pricing on | 31 min, 19.4 GB | not run | |
| MTC whole region, 8 cores, shadow pricing on | 6.3 min, 25 GB | 160.6 min, [ActivitySim's published figure](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html) (not run by us) | about 25 times faster, not like for like |

The first whole-region row is the only one with ActivitySim beside it, so read it with the caveats in "The whole region against ActivitySim" below. Times are the middle of three runs. Memory is the peak of the whole run, including skim files. Every run had a 32 GB limit.

```{image} _static/performance/v010-time.svg
:alt: Run time. MTC 100,000 households on 1 core: choicegraph 65 s, ActivitySim 437 s. On 4 cores: 32 s and 222 s. SANDAG 50,000 on 1 core: 122 s and 375 s.
:width: 100%
```

```{image} _static/performance/v010-memory.svg
:alt: Peak memory. MTC 100,000 households on 1 core: choicegraph 5.1 GB, ActivitySim 13.6 GB. On 4 cores: 7.1 and 14.3 GB. SANDAG 50,000 on 1 core: 2.5 and 11.8 GB.
:width: 100%
```

```{image} _static/performance/v010-region-vs.svg
:alt: Whole MTC region on 8 cores. choicegraph 6.3 minutes with shadow pricing on, against ActivitySim's published 160.6 minutes (a pre-release of 1.3, a different machine). With shadow pricing off, choicegraph 6.3 minutes against ActivitySim 1.6 at 2 hours, run in ten slices.
:width: 100%
```

```{image} _static/performance/v010-region.svg
:alt: Whole MTC region in choicegraph with shadow pricing on. 1 core: 31 min, 19 GB peak. 8 cores: 6.3 min, 25 GB peak.
:width: 100%
```

### Memory over a whole-region run

On 8 cores choicegraph's processes peak at **19.3 GB**, and the whole container (which adds file cache, mostly the 3.2 GB of skims and the output files being written) at 25.9 GB, inside the 32 GB limit.

```{image} _static/performance/v010-memory-profile.svg
:alt: Memory over time for the whole MTC region on 8 cores, shadow pricing on. choicegraph's processes rise to 19.3 GB, and the whole container reaches 25.9 GB, under the 32 GB limit. The run has shared steps, then 8 blocks at once, then combine.
:width: 100%
```

Against 1 core, 8 cores is 4.9 times faster (6.3 min against 31) for 5.0 GB more peak (19.3 GB against 14.3 GB):

```{image} _static/performance/v010-memory-1v8.svg
:alt: Memory of choicegraph's processes over time, whole region, shadow pricing on. 1 core peaks at 14.3 GB and ends at 31 minutes. 8 cores peaks at 19.3 GB and ends at 6 minutes.
:width: 100%
```

The charts show one run each (1 core: the first of two, 8 cores: the middle of three), sampled every second. With shadow pricing off (and #579, which holds less memory) the processes peaked at 14.4 to 14.9 GB and the container at 23.0 to 23.6 GB over three runs; the charts above are from the earlier shadow-pricing-on runs. Combine writes the trip matrices and the combined tables after the blocks and takes about 40 s.

<details>
<summary>The whole region against ActivitySim</summary>

Both tools ran all 2,875,192 households on 8 cores with shadow pricing off (choicegraph on 24 December 2026 at commit `9c59d103`, with #579, ActivitySim on 18 December 2026).

| | choicegraph | ActivitySim |
| --- | --- | --- |
| How it ran | all households in one run, in blocks | 10 runs of a tenth of the households, one after another |
| Time | 6.3 min (376, 380, 382 s) | 2 hours (7,185 s, the ten added up) |
| CPU time | 48 min | 7.2 hours |
| Own memory | 14.4 to 14.9 GB | 16.0 to 17.6 GB per run |
| Peak memory with files | 23.0 to 23.6 GB | 18.1 to 18.9 GB per run |

choicegraph's peak with files is the higher of the two, and each ActivitySim figure is for a tenth of the households.

- choicegraph's figures are three runs (seeds 0, 1 and 2) of main with #579 on 24 December, which reads a chunk's link paths one at a time. The rest of this page is from `bd2cfa4d`.
- ActivitySim could not run the region in one process: at 20% of the households location choice already held 23.6 GB, because it joins all households before it splits them into chunks. The ten runs give the same values as one run (on 287,519 households run both ways, every value matched except the sample rate and 181 logsums that differ by less than 5e-7).
- ActivitySim used 8 threads in one process, not its multiprocessing, so this is not its best possible time.
- ActivitySim ran with the stop frequency fix (see below) and did not write trip matrices. choicegraph did.
- The whole-region rows with shadow pricing on (31 and 6.3 min) are a different test and are not comparable with these.
- The 160.6 minutes is ActivitySim's own published figure for the full MTC region (1,454 zones, 100% of households) on 8 cores with sharrow: a pre-release of ActivitySim 1.3, run in spring 2024 (the page is in the ActivitySim 1.6.0 documentation, and its figures have not been rerun for 1.6.0) on a Windows server with 24 cores and 500 GB of memory. Its table also gives 253.8 min on 4 cores, 141.4 on 12 and 144 on 20, and 318.9 on 8 cores with sharrow off. It is a different machine and an older version from our runs, so it is a rough guide only.

</details>

<details>
<summary>Every run, and the memory without skim files</summary>

| Test | Tool | Run 1 | Run 2 | Run 3 | Peak memory | Own memory, without files |
| --- | --- | --- | --- | --- | --- | --- |
| MTC 100,000, 1 core | choicegraph | 66 s | 65 s | 64 s | 5.1 GB | 1.0 to 1.2 GB |
| MTC 100,000, 1 core | ActivitySim | 434 s | 443 s | 437 s | 13.6 GB | 11.0 to 11.6 GB |
| MTC 100,000, 4 cores | choicegraph | 33 s | 32 s | 32 s | 7.1 GB | 3.3 to 3.4 GB |
| MTC 100,000, 4 cores | ActivitySim | 225 s | 221 s | 222 s | 14.3 GB | 12.9 GB |
| SANDAG 50,000, 1 core | choicegraph | 123 s | 122 s | 120 s | 2.5 GB | 1.2 to 1.3 GB |
| SANDAG 50,000, 1 core | ActivitySim | 379 s | 368 s | 375 s | 11.8 GB | 10.2 to 10.7 GB |

The whole region (all 2,875,192 households, shadow pricing on, so not comparable with the rows above, where it is off):

| Cores | Run 1 | Run 2 | Run 3 | Own memory | Peak memory with files |
| --- | --- | --- | --- | --- | --- |
| 1 | 31.0 min | 31.0 min | | 12.7 to 14.3 GB | 19.1 to 19.4 GB |
| 8 | 6.4 min | 6.3 min | 6.3 min | 18.8 to 19.3 GB | 25.4 to 25.9 GB |

Every run made the same 174,156,672 choices. The "own memory" figures are measured slightly differently for the two tools, so compare the peak memory column.

</details>

<details>
<summary>How the two tools compare in what they simulate, and what was found</summary>

At 100,000 households the counts agree within 0.5%.

- **ActivitySim's stop frequency step has a bug** that explains the 0.3 to 0.4% trip gap (choicegraph makes 949,399 trips against 953,082). It looks up a household's shopping and maintenance tour counts by person ID, so they are usually missing. The times above were measured with the bug in place. The benchmark fix is [PR 430](https://github.com/asiripanich/choicegraph/pull/430) (issue 429).
- **Joint tour participants are 3.7% lower in choicegraph** (15,819 against 16,427). The stop frequency bug cannot cause this, because stop frequency runs after the joint tour models. Those models give the same choices as ActivitySim's on the same draws, so the gap is chance.
- **SANDAG skipped 12 of 50,000 households (0.02%)** in the choicegraph run. A trip with no parking zone in walking distance stopped the whole run; ActivitySim only drops that trip's parking choice. Fixed since by [PR 427](https://github.com/asiripanich/choicegraph/pull/427), so the SANDAG times above are from the run before the fix.

</details>

<details>
<summary>How it was measured</summary>

- Apple M3 Pro with 36 GB. Everything ran in Docker with 8 cores and 31 GB, one run at a time, with nothing else running.
- choicegraph at commit `bd2cfa4d`, measured on 23 December 2026 on mains power with Low Power Mode off. ActivitySim 1.6.0 with sharrow 2.16.2, run through [abench](https://github.com/ActivitySim/abench) with a small local change so both tools read and write data the same way. ActivitySim's chunking was off.
- Both tools got the same households, the same list of models and the same number of cores. ActivitySim ran on 17 and 18 December 2026, choicegraph on 23 December 2026.
- Compiling is done beforehand and is not in the times. Both tools started with the data files cleared from the cache.

</details>

## Compiled kernels

The larger models run as machine code that Numba compiles on the first run and every later run loads.

- **Where they are kept:** in `.cache/choicegraph` in your user folder. That is `~/.cache/choicegraph` on Linux and macOS and
  `C:\Users\<you>\.cache\choicegraph` on Windows. To keep them elsewhere, set `CHOICEGRAPH_CACHE` to a folder.
- **How long it takes:** about 55 seconds for the 34 kernels of the MTC starter on 4 cores (2026-12-26). It depends on the models' utilities, not on
  the number of households, so a run of 3 million households compiles for as long as one of 5,000.
- **Whether to keep them:** you can delete the folder (23 MB for the MTC starter) when nothing runs. No choice changes; the next run compiles again.

- **Without them:** where Numba does not exist, such as in a browser tab, NumPy computes everything. The choices are the same, a large run takes much
  longer, and the run says so.

`choicegraph compile PROJECT` compiles them ahead of a run ([compile](cli.md#compile)).

<details>
<summary>More on the folder</summary>

Every project and every choicegraph version shares it: a kernel written from a spec is named by its own text, so an upgrade or a
scenario that does not change it does not compile it again, and one not loaded for 30 days is removed. Another model of CPU compiles
its own. Scenarios that start together compile each kernel once: the others wait for it under a lock on a file
beside the kernel's source. The hand-written kernels are there too, in `numba`.

Only you can use the folder: it is made with mode 0700, and choicegraph refuses one that belongs to another user. Windows has no such
mode: there the folder is private because it is in your user folder, so set `CHOICEGRAPH_CACHE` only to a folder that nobody else
can write to. When the folder cannot be made, `choicegraph-<user id>` in the temporary folder is used.

</details>

## A small test: 5,000 households on a cloud machine

An earlier, smaller test, from 15 December 2026 and on a different machine from the benchmark above. Every model for all 5,000 households of prototype_mtc, on one thread of an idle Linux
cloud machine. choicegraph is the quickest of the three. It takes under a third of
ActivitySim's time, and 0.39 of its time with sharrow. Its memory is close to
ActivitySim's and below sharrow's.

| one thread | total time | peak memory |
| --- | --- | --- |
| choicegraph | 26.9 s | 0.82 GB |
| ActivitySim | 92.4 s | 0.77 GB |
| ActivitySim with sharrow | 69.8 s | 1.08 GB |

Each figure is the median of three runs, after one warm-up run, with choicegraph at
commit `1e0a12d` (15 December 2026, before the memory and blocks work). The first run of a fresh checkout is slower, because Numba compiles
the kernels once and caches them: 61.6 s and 1.21 GB in a run measured for this page.
This is one small model on one machine, so treat it as a reading of this setup rather
than of a full region.

```{image} _static/performance/total-time.svg
:alt: Total run time. choicegraph 26.9 s, ActivitySim 92.4 s, ActivitySim with sharrow 69.8 s.
:width: 100%
```

```{image} _static/performance/peak-memory.svg
:alt: Peak resident memory. choicegraph 0.82 GB, ActivitySim 0.77 GB, ActivitySim with sharrow 1.08 GB.
:width: 100%
```

```{image} _static/performance/memory-over-time.svg
:alt: Resident memory over one run of each setup. choicegraph stays below 0.8 GB and finishes first. ActivitySim stays below 0.8 GB, and with sharrow near or below 1.1 GB.
:width: 100%
```

(many-cores-workers)=
### Many cores: `--workers`

The options and how they fit together are on [Workers, memory and chunks](workers-memory-chunks.md).

Threads help only the compiled kernels (1.85x on 4 cores on the MTC region, 50,000 households). The rest of
a run is NumPy, Polars and Python that runs one call at a time, so threads stop near 1.6x however many cores
there are. `choicegraph run --workers N` runs N blocks of households at the same time instead, so it is the
same thing as the blocks below: `--workers` says how many run at once, `--blocks` says how many blocks there are,
and `--memory` bounds the run. `--workers auto` takes what the memory budget picks.

```{raw} html
:file: _generated/showcase/workers-run.html
```

A household goes to a block by a keyed draw, so the split is the same in every run, and every draw in a run
depends only on the seed, the step and the chooser: **the choices are the same whatever the number of blocks and
how many run at once** (on 50,000 MTC households, 0 of 3,026,371 choices differ between one piece and 4 workers).
The memory-mapped skim store is shared through the page cache, so each block costs about 0.5 GB beyond its own
households. The blocks share the cores for their threads. With `--workers N` the run goes in blocks even when one piece
would fit, because you asked for the cores; the number of blocks is the smallest one that is at least N and keeps the
run inside the memory budget, and if N blocks at once do not fit the budget, fewer run at once and the run says so.

Where households meet inside a step, the step runs in the shared phase. With `--workers N`, the shared phase runs on N
processes, as ActivitySim's multiprocessing does: each process holds the keyed share of the households that a block
would, chooses for them, and every shadow price round adds up the zone counts of all N (a few small arrays), so each
process works out the same prices, and the choices are those of one process (as are the saved shadow prices, but for
rounding). Each process
saves its share, and a block loads from the save of the one process that holds its households, so the number of blocks
is a multiple of N (the run rounds it up when the memory budget picks it; with `--blocks` you give, the shared phase
uses the most processes up to N that divide your blocks). In a [demand and supply loop](models/loops.md) the shared
phase of every pass runs on the N processes the same way, and each pass reads the shadow prices that the pass before
saved (every process saved the same ones). The shared phase runs in one process, and the plan says why, when it has a
step where households meet that processes cannot add up yet (`shadow_pricing:` on a choice among entities or for choosers of no household, `with: pnr`), or a python step that
writes skims or reads household tables and writes whole ones.
A project whose every step has households meet cannot be split, so `--workers` runs it in one piece and says so. A step that changes nothing in the
world, such as the trip matrices file, runs once in the combine phase. In a [demand and supply loop](models/loops.md) each pass
runs the three phases again (see below). `--workers` is not for checkpoints (`--until`, `--checkpoint`, `--from`).

(less-memory-say-how-much-you-have)=
### Less memory: say how much you have

A run's peak memory grows with the number of households, because every step holds its tables. Tell choicegraph how
much memory the run may use and it works out how to stay under it:

```yaml
# local.yaml
memory: 16          # GB of the run's own memory (16, 16GB, or a percent of the machine's: 80%); the skims, which every process shares, are not counted
```

or `choicegraph run PROJECT --memory 16` (also `16GB` or `80%`). With neither, the run is given the memory available when it starts (as the OS reports it) less a margin of 10% of the machine's memory; the run prints the figure and how it was worked out. If the whole
run fits in one process it runs in one piece, as always. If it does not, the households are divided into blocks and
only a few blocks are alive at a time, so the peak is set by the size of a block and not by the size of the region.
A run has three phases: **shared**, **blocks** and **combine**.


```{raw} html
:file: _generated/showcase/workers-blocks.html
```

The picker prefers one piece when its estimate fits. When it does not, it runs as many blocks at once as the cores
(up to 8) and 85% of the budget allow, with at least 100,000 households in each block (each block pays a fixed cost
to load its share and start its kernels); with no such pick it runs one block at a time, in the fewest blocks that
fit. It counts all three phases, not only the blocks. Measured on the MTC region's 2,875,192 households with shadow
pricing on, in an earlier measurement before the v0.1.0 benchmark (the MTC starter, no summaries, an 11-core Mac, memory summed over every live process; the v0.1.0 whole-region runs are in the table at the top):

| how it ran | peak memory | the shared, blocks and combine phases | time |
|---|---|---|---|
| one piece | 15.6 GB | | 1,212 s |
| 2 blocks, one at a time | 9.1 GB | 6.2, 9.1, 3.1 GB | 1,217 s |
| 16 blocks, 4 at once | 8.9 GB | 5.7, 8.9, 2.9 GB | 602 s |
| 16 blocks, 4 at once, `--workers 4` (shared phase on 4 processes) | 10.0 GB | 9.2 GB for the shared phase | 577 s |
| `--memory 16`: it picked 24 blocks, 7 at once | 11.7 GB | 4.1, 11.7, 3.0 GB | not comparable (on battery) |

The choices, tables and shadow prices were the same as in one piece in every row.

Below about 6 GB more blocks cannot help: the shared phase holds every household while location choice with shadow prices
runs on one process, and the run prints that the shared phase alone is over the budget instead of refusing to start. `choicegraph lint
--blocks` prints the pick without running anything, and after a run in blocks `run` prints each phase's real peak
beside its estimate, which phase set the peak, and the memory a household took in the busiest block, so that a
budget can be set with the real figure.

The estimates are lines through measured runs of the MTC region (`FIGURES` in `core/parallel/budget.py`: a block costs 0.45 GB
and 12 KB a household until its steps fill their chunks, then 1.7 GB and 5 KB a household). They are meant to be a
little high, and a project whose steps are bigger or smaller than MTC's will see the real figures differ.

`--workers N` sets how many blocks run at once and `--blocks B` sets how many there are, whatever the budget picks:
`choicegraph run --blocks 4 --workers 2` runs in four blocks, two at a time. `choicegraph run --blocks 4` prints the plan first: which steps run together,
which in blocks and which once. A step where households meet (shadow pricing, `with: pnr`) ends the shared phase; if the shared phase makes tour or trip rows, the plan says that blocks will not bound the peak and which
step does it, and the picker keeps the run in one piece.

The choices are the same as in one process whatever B and K (on 50,000 MTC households, with shadow pricing on and
off, the saved tables hash the same for B = 1, 4 and 7 and K = 1 and 2). Blocks pay off when the households, not the
zones, set the peak: at 100,000 households two blocks at once are no better than one piece. Each block adds up its
share of the summaries, and the combine phase puts the shares together. A python summary that reads a household table
keeps the columns it reads whole in the combine phase: have it take other summaries instead (`summaries: [trips_by_zone]`,
[Summaries](models/summaries.md)), or name the columns it needs (`reads: [trips.auto_distance]`) so that the combine
phase loads only those. Blocks do not go with `--from`, `--until` or `--checkpoint`.

The households are counted before the run from the file `inputs:` names for `households` and `sample:`. A project
whose households come from a python adapter or a `data:` function cannot be counted, so a budget picks nothing for
it: give `--blocks`.

### A demand and supply loop in blocks

A [loop](models/loops.md) runs in blocks pass by pass. Each pass repeats the shared and blocks phases, and only what the next pass needs
is carried from one to the next:

```{raw} html
:file: _generated/showcase/loop-blocks.html
```

The steps before the loop run once. In a pass, the shared phase runs the loop's steps up to the last step where households
meet, the blocks run the household steps (each loads its share of the shared phase's save and leaves, so a pass needs the memory
of a block, never of the region), and one more process adds up the trip matrices of the blocks, averages them with the
earlier passes and runs the steps that run once a pass (the road assignment). It holds no household table. The run
decides in the main process whether to go round again, and the blocks' saves of the last pass are put together once: the steps
that come after the loop run in blocks from the last pass's save, so they see the roads of the last pass.

What passes between the passes is only the skim versions, the averaged matrices, the shared phase's shadow prices, what the
once-a-pass steps keep (the road assignment's last volumes) and the households skipped so far. Every pass starts from the tables as they were before the loop, and the draws belong to the
step and the household, so each pass's `demand_change` and the final tables are what one process makes (the sums of
trips differ in the last digit, the order in which blocks are added). The saved blocks of a pass are replaced by those of
the next, so a run keeps the blocks of one pass on disk at a time. A step that asks in a block for a result that only
the shared phase holds (`iteration_before`) is refused, and so is a loop whose household steps come after a step that runs
once a pass, or a project with two loops that both run after the shared phase. `lint --blocks` says which.

### Time by stage

```{image} _static/performance/time-by-stage.svg
:alt: Seconds in each model stage. choicegraph is quicker than both ActivitySim setups at every stage except start-up, where both are quicker.
:width: 100%
```

The two engines split the work into different steps, so the stages group them.
choicegraph takes about 8 s to start, against 2 to 3 s for ActivitySim.

### Sharrow's first run

The sharrow figures are for runs with its code already compiled. Compiling took about
32 minutes over two runs. The first ran out of memory at 14.3 GB after 21 minutes. The
second finished in 11 minutes and peaked at 6.7 GB.

(windows)=
### Windows

**The whole Bay Area runs on Windows in 16 GB, and chooses what it chooses on Linux.** Measured on 27 December 2026 on GitHub's own
machines, which have 4 cores and 16 GB, with `--memory 12` for the whole region:

| | Windows | Linux |
| --- | --- | --- |
| The models, 5,000 households | 16 s, 0.44 GB | 15 s, 0.41 GB |
| The models, 50,000 households | 61 s, 0.96 GB | 34 s, 0.97 GB |
| The models, the whole region: 2.9 million households, 20 blocks, 4 at once | 25 min, 4.4 GB | 20 min, 4.3 GB |

- **The choices are the same.** Every whole number, name and yes or no in the final tables is equal in every row: 302 columns, and 27.4 million trips for
  the whole region.
- **The times do not say how much slower Windows is.** GitHub gives each run one of several processors, and no pair here had the same one. In
  the slower runs every step was slower, not a few.
- **Memory is what the run holds in RAM**, all its processes together, without the skims.

"Commit size" in Windows' Task Manager is larger, 5.7 GB for the whole region. It also counts memory that a program has asked for and never
used, which takes no RAM. choicegraph does not count it.

### Memory on macOS

On a Mac, the footprint that Activity Monitor shows includes large freed blocks that
macOS keeps cached for reuse. In a run of the earlier commit `319700d` on an Apple M3 Pro
it peaked at 0.76 GB, and at 0.38 GB with that cache off:

```bash
MallocLargeCache=0 choicegraph run PROJECT
```

### Memory that Polars has freed but not returned

On Linux too, and on macOS as far as the wheel shows, the step table's memory counts memory
that Polars' allocator (jemalloc) has freed but not yet given back to the system. At 50,000
households about a third of the table's figure between steps is this slack, so the table
overstates what a run holds. `benchmarks/memory/` reports what is really held, table by
table. The slack does not raise the run's peak.

Setting the variable before Python starts makes jemalloc return it at once:

```bash
_RJEM_MALLOC_CONF=dirty_decay_ms:0,muzzy_decay_ms:0 choicegraph run PROJECT
```

At 50,000 households this took memory at `trip_modes` from 1.25 to 0.86 GB, for about 7%
more run time, and it did not lower the peak. It is worth it only when several scenarios
share a machine that is short of memory. choicegraph does not set it. The effect on macOS
has not been measured.

### How it was measured

- **Machine:** Intel Xeon (model 173) at 2.3 GHz, 4 vCPU, 15.6 GB RAM, no swap,
  Linux, with nothing else running.
- **Versions:** Python 3.13 and numba 0.68.1 for both; ActivitySim 1.6.0 with sharrow
  2.16.2 and openmatrix 0.3.5. openmatrix 0.4.0 breaks sharrow, and ActivitySim 1.6.0
  needs `numpy.NaN` put back under numpy 2.
- **Models:** ActivitySim ran prototype_mtc's specs plus the models the starter project
  takes from prototype_mtc_extended, written by
  `benchmarks/activitysim/scripts/mtc_reference_configs.py`. Neither engine ran
  disaggregate accessibility, since no model reads it.
- **Settings:** one process, one thread, shadow pricing on. choicegraph ran with its
  default settings, which give each step a 256 MB memory budget, and ActivitySim with
  chunking off. The three setups took turns, one run at a time.
- **Timing:** the whole process, from launch to exit. Memory is resident memory (RSS).
- **Outputs:** choicegraph logs every choice (reasons only when a run asks for them) and saves the world.
  ActivitySim saves checkpoints and writes CSV tables. With 25 zones
  the [skims](skims.md) are tiny, so a real region would change both time and memory.
  The outputs of the timed runs were not compared; parity is checked separately.

The figures, with ranges, stage times and memory samples, are in
[`mtc_time_memory.json`](https://github.com/asiripanich/choicegraph/blob/main/benchmarks/activitysim/results/mtc_time_memory.json).

## Parity with ActivitySim

choicegraph is built to make the same choices as ActivitySim 1.6.0 from the same specs, so a
faster run is only worth having if the results agree. Three checks, from the closest to the
widest:

| Check | Result |
| --- | --- |
| **Same random draws**, 10,000 households, every step | 20 of 24 steps give exactly ActivitySim's choices. The other 4 differ in a few choices (7 to 55), all because of ActivitySim. The check also found two small choicegraph bugs, now fixed |
| **Whole region**, 2.9 million households, 10 choicegraph runs against 1 ActivitySim run | About 3,780 figures compared. Four causes explain every gap; with them removed, the gaps are no bigger than chance |
| **40 seeds a side**, 5,000 households | 336 of 377 summaries within two standard errors; the gaps beyond that are small |

### Same random draws, every step

Chance hides small differences, so this check removes it. ActivitySim ran 10,000 households of
the MTC region with seed 0 and saved its tables after every step. For each step choicegraph
loaded ActivitySim's tables from just before it, used ActivitySim's own random draw for every
chooser, and compared each choice. If the specs and the code agree, every choice is the same.
They are the same in 20 of the 24 steps, including all the location,
scheduling, tour mode and trip mode choices (logsums within 1e-6).
[`choicegraph compare activitysim`](import-activitysim.md#6-check-that-it-chooses-the-same) makes the same check on your own
project. With it the MTC starter and six imported examples were checked again on 25 December, and everything that differs but one
logsum is again a fault of ActivitySim's ([the results](import-activitysim.md#what-is-left-in-activitysims-examples)).

The check found two real bugs in choicegraph's MTC starter, fixed in
[PR 437](https://github.com/asiripanich/choicegraph/pull/437): school location computed its
logsum for the wrong period (3% of school choices moved), and the logsum for at-work
subtours left drive-to-transit available (19 of 2,954 choices moved). Four steps still differ, because of
ActivitySim:

| Step | Choices that differ | Why |
| --- | --- | --- |
| Trip mode, trips in school escort bundles | 14 of 12,024 | ActivitySim gives the driver the last child's mode (the second cause below), and labels 14 university trips "school" |
| School escorting | 9 of 30,673 | ActivitySim tests that a work zone is above 0 after zone numbers start at 0, so a worker in the first zone looks like they have no work location |
| Non-mandatory tour frequency | 7 persons of 58,628 | ActivitySim keeps a person's old time windows when escorting moved their tour |
| Stop frequency | 55 of 95,634 trips (origin only) | ActivitySim starts an escorted child's first trip home at home, until its trip destination step puts it right |

### The whole region

All 2,875,192 households, shadow pricing off, 10 choicegraph runs (different seeds) against
one ActivitySim run, on about 3,780 figures: shares, means and counts per model. With one
ActivitySim run, a very small real gap could still hide in the noise.

Four causes explain every gap that is bigger than chance. Three are ActivitySim's, one is
shared:

1. **A school pick-up of two or more children goes to the wrong school first, in both tools.**
   28,253 tours in the full run. ActivitySim never visits the first school; choicegraph's trip chain jumped from one
   school to the other. choicegraph's side is fixed in [PR 438](https://github.com/asiripanich/choicegraph/pull/438):
   on the full region, broken trip chains went from 28,253 to 0, in 393 s instead of 388 s and with the same 15.5 GB
   of own memory. The comparison above was made before the fix and has not been repeated.
2. **ActivitySim copies escort trip modes the wrong way.** The driver takes the mode of the last child
   whose trip comes after the driver's in the trips table, and the children keep their own. Walk is 11.79% of trips in ActivitySim and 11.05% in
   choicegraph. Leave out escorted trips and no mode share differs by more than 0.024 points.
3. **ActivitySim leaves tour durations out of date after school escorting** (255,638 tours), and its
   stop frequency step reads them.
4. **ActivitySim labels some university students' escort trips "school".** Count the two
   purposes together and no stop purpose differs.

```{image} _static/performance/v010-gaps.svg
:alt: Figures differing from ActivitySim by more than 3, 4, 5 and 8 standard errors. Expected by chance 56, 12, 3 and 0. As run 99, 50, 36 and 21. With the four causes removed 57, 13, 3 and 0.
:width: 100%
```

Where chance alone would give 56 figures over 3 standard errors, the run has 99 and, with the four
causes removed, 57. Over 5 it is 36 against 3 expected, then 3. Over 8 it is 21, then none.

<details>
<summary>One figure per model, ActivitySim against choicegraph</summary>

| Model | Figure | ActivitySim | choicegraph | Widest gap among its figures |
| --- | --- | --- | --- | --- |
| Work and school location | Mean miles to work | 11.49 | 11.50 | 0.2% |
| Car ownership | Households with no car | 9.68% | 9.70% | 0.02 points |
| Vehicle type | Vehicles per household | 1.743 | 1.742 | 0.02 points |
| Daily activity pattern | Full-time workers going to work | 82.7% | 82.7% | 0.20 points |
| Work and school timing | Mean work tour start hour | 7.97 | 7.97 | 0.1% |
| School escorting | Households escorting in the morning | 18.65% | 18.68% | 0.03 points |
| Joint tours | Participants per household | 0.160 | 0.159 | 0.9% |
| Other tours | Shopping tours per household | 0.401 | 0.401 | 0.2% |
| Tour mode | Work and school tours by walking | 4.63% | 4.61% | 0.06 points |
| Stops | Work and school tours with no stop | 62.3% | 62.3% | 0.11 points |
| Trips | Trips in total | 27,372,876 | 27,378,494 | 0.4% |

The widest gaps in trip mode (the whole day, all trips) are the escort ones: walk 11.79% against
11.05%, single ride-hail 3.70% against 4.07%, two-person car 18.51% against 18.86%.

</details>

<details>
<summary>Earlier check: 40 seeds a side, 5,000 households</summary>


Every model, from accessibility to trip mode choice, was run 40 times with independent
seeds in each engine, on the same 5,000 households, against ActivitySim 1.6.0. That
gives 377 summaries (zone shares, shares by alternative, means and counts per
household), each compared as the difference of the two means in standard errors.

```{image} _static/performance/parity.svg
:alt: Summaries in each model by how many standard errors apart the two engines are. Of 377, 336 are within 2, 34 between 2 and 3, and 7 over 3.
:width: 100%
```

41 summaries are over 2 standard errors apart and 7 over 3, where chance alone would
give about 18 and 1. So there is more difference than noise explains, though every
remaining gap over 3 is small in absolute terms:

| over 3 standard errors | ActivitySim | choicegraph |
| --- | --- | --- |
| grade school students at school in zone 9 | 0.174 | 0.178 |
| non-mandatory tours by shared ride 3+, no toll | 0.048 | 0.051 |
| non-mandatory tours with no stops | 0.787 | 0.793 |
| eating out stops on school tours | 0.081 | 0.096 |
| trips by shared ride 3+ | 0.0045 | 0.0048 |
| trips by TNC alone | 0.0128 | 0.0135 |
| trips by walking | 0.660 | 0.658 |

The one large gap found earlier, mean distance to school for high school students
(0.962 miles against ActivitySim's 0.934), came from how many zones each student's
sample drew. With that matched, the 40-seed runs gave 0.942 against 0.934, and 240
seeds of school location gave 0.9385 against 0.9386, so what was left was chance.

Two output steps were checked a different way, by applying ActivitySim's own
expressions to the trips of one choicegraph run: the 24 `summarize` outputs agree to
within 6e-7, and all 115 trip matrices agree exactly.

The 40-seed comparison was last run at commit `ff0beb2`. The numbers are in
[`mtc_full_parity.json`](https://github.com/asiripanich/choicegraph/blob/main/benchmarks/activitysim/results/mtc_full_parity.json),
and the
[starter project's README](https://github.com/asiripanich/choicegraph/tree/main/choicegraph/extensions/activitysim/projects/mtc)
says how to rerun it.

</details>
