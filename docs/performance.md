# Performance and parity

How choicegraph's [MTC starter project](extensions/activitysim/index.md) compares with
ActivitySim 1.6.0: [how long a run takes and how much memory it uses](#run-time-and-memory),
and [whether the two simulate the same thing](#parity-with-activitysim).

## Run time and memory

Every model for all 5,000 households of prototype_mtc, on one thread of an idle Linux
cloud machine. choicegraph is the quickest of the three. It takes under a third of
ActivitySim's time, and 0.39 of its time with sharrow. Its memory is close to
ActivitySim's and below sharrow's.

| one thread | total time | peak memory |
| --- | --- | --- |
| choicegraph | 26.9 s | 0.82 GB |
| ActivitySim | 92.4 s | 0.77 GB |
| ActivitySim with sharrow | 69.8 s | 1.08 GB |

Each figure is the median of three runs, after one warm-up run, with choicegraph at
commit `1e0a12d`. The first run of a fresh checkout is slower, because Numba compiles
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

```text
                       choicegraph run --workers 4
                                    |
   SHARED    process 0    process 1    process 2    process 3       each holds a share of the households and
             25%          25%          25%          25%             adds up the zone counts every shadow price
                                    |                            round, up to the last step where households meet
   BLOCKS    block 0       block 1       block 2       block 3       each loads its share,
              25%           25%           25%           25%          runs every step left on it
                                    |
   COMBINE   put the blocks' files together, add up the trip matrices, run the steps that run once
                                    |
                       one saved run, as from one process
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
process works out the same prices and the choices and the saved shadow prices are those of one process. Each process
saves its share, and a block loads from the save of the one process that holds its households, so the number of blocks
is a multiple of N (the run rounds it up when the memory budget picks it; with `--blocks` you give, the shared phase
uses the most processes up to N that divide your blocks). In a [demand and supply loop](models/loops.md) the shared
phase of every pass runs on the N processes the same way, and each pass reads the shadow prices that the pass before
saved (every process saved the same ones). The shared phase runs in one process, and the plan says why, when it has a
step where households meet that processes cannot add up yet (`capacity:`, `match:`, `with: pnr`), or a python step that
writes skims or reads household tables and writes whole ones.
A project whose every step has households meet cannot be split, so `--workers` runs it in one piece and says so. A step that changes nothing in the
world, such as the trip matrices file, runs once in the combine phase. In a [demand and supply loop](models/loops.md) each pass
runs the three phases again (see below). `--workers` is not for checkpoints (`--until`, `--checkpoint`, `--from`).

(less-memory-say-how-much-you-have)=
### Less memory: say how much you have

A run's peak memory grows with the number of households, because every step holds its tables. Tell choicegraph how
much memory the run may use and it works out how to stay under it:

```yaml
# project.yaml
memory: 16          # GB of the run's own memory (16, 16GB, or a percent of the machine's: 80%); the skims, which every process shares, are not counted
```

or `choicegraph run PROJECT --memory 16` (also `16GB` or `80%`). With neither, the run is given the memory available when it starts (as the OS reports it) less a margin of 10% of the machine's memory; the run prints the figure and how it was worked out. If the whole
run fits in one process it runs in one piece, as always. If it does not, the households are divided into blocks and
only a few blocks are alive at a time, so the peak is set by the size of a block and not by the size of the region.
A run has three phases: **shared**, **blocks** and **combine**.


```text
 SHARED                       BLOCKS, K at a time                      COMBINE
 one process, all households   block 0   block 1   block 2   ...        put the blocks' files together, add up the
 steps up to the last step     load their share of the shared save,     trip matrices, run the steps that
 where households meet         run the remaining steps, save their      run once, compute the summaries
 (shadow prices, lot capacity)  files and exit                          -> one saved run, as from one process
 -> save                        -> one folder per block
```

The picker prefers one piece when its estimate fits, then the fewest blocks that fit (each block pays a fixed cost to
load its share and start its kernels), then raises how many run at once while that many blocks fit and there are
cores for them. It counts all three phases, not only the blocks. Take the MTC region's 2,875,192 households with
shadow pricing on:

| memory | what the run does | estimated peak by phase |
|---|---|---|
| 32 GB | one piece | 16.2 GB |
| 16 GB | 2 blocks of about 1.4 million households, one at a time | the shared phase 5.6, the blocks phase 8.7, the combine phase 4.9 GB |
| 8 GB | 3 blocks of about 1.0 million households, one at a time | the shared phase 5.6, the blocks phase 6.0, the combine phase 4.9 GB |

Below about 6 GB more blocks cannot help: the shared phase holds every household while location choice with shadow prices
runs, and the run prints that the shared phase alone is over the budget instead of refusing to start. `choicegraph lint
--blocks` prints the pick without running anything, and after a run in blocks `run` prints each phase's real peak
beside its estimate, which phase set the peak, and the memory a household took in the busiest block, so that a
budget can be set with the real figure.

The estimates are straight lines through measured runs of the MTC region (`FIGURES` in `core/budget.py`: 0.45 GB for a
process, 5.6 KB for each household in a block). They are meant to be a little high, and a project whose steps are
bigger or smaller than MTC's will see the real figures differ.

`--workers N` sets how many blocks run at once and `--blocks B` sets how many there are, whatever the budget picks:
`choicegraph run --blocks 4 --workers 2` runs in four blocks, two at a time. `choicegraph run --blocks 4` prints the plan first: which steps run together,
which in blocks and which once. A step where households meet (`with: shadow_pricing`, `with: pnr`, `capacity:`,
`match:`) ends the shared phase; if the shared phase makes tour or trip rows, the plan says that blocks will not bound the peak and which
step does it, and the picker keeps the run in one piece.

The choices are the same as in one process whatever B and K (on 50,000 MTC households, with shadow pricing on and
off, the saved tables hash the same for B = 1, 4 and 7 and K = 1 and 2). Blocks pay off when the households, not the
zones, set the peak: at 100,000 households two blocks at once are no better than one piece. A python summary that
reads a whole table keeps that table whole in the combine phase: name the columns it needs
(`reads: [trips.auto_distance]`) so that the combine phase loads only those. Blocks do not go with `--from`, `--until` or
`--checkpoint`.

The households are counted before the run from the file `inputs:` names for `households` and its `sample:`. A project
whose households come from a python adapter or a `data:` function cannot be counted, so a budget picks nothing for
it: give `--blocks`.

### A demand and supply loop in blocks

A [loop](models/loops.md) runs in blocks pass by pass. Each pass repeats the shared and blocks phases, and only what the next pass needs
is carried from one to the next:

```text
 before the loop    pass 1                                     pass 2 ...                after the last pass
 (together, once)   the shared phase -> blocks -> once-steps   same, from the same        the blocks phase again for the steps
                    together  K at a time         assign roads  tables as before the loop  after the loop, then the combine phase
                                                  (own process)                           -> one saved run
```

The steps before the loop run once. In a pass, the shared phase runs the loop's steps up to the last step where households
meet, the blocks run the household steps (each loads its share of the shared phase's save and leaves, so a pass needs the memory
of a block, never of the region), and one more process adds up the trip matrices of the blocks, averages them with the
earlier passes and runs the steps that run once a pass (the road assignment). It holds no household table. The run
decides in the main process whether to go round again, and the blocks' saves of the last pass are put together once: the steps
that come after the loop run in blocks from the last pass's save, so they see the roads of the last pass.

What passes between the passes is only the skim versions, the averaged matrices, the shared phase's shadow prices and the
households skipped so far. Every pass starts from the tables as they were before the loop, and the draws belong to the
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
