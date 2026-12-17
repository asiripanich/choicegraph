# Workers, memory and chunks

**Most runs need one option: how much memory the run may use.** `choicegraph run PROJECT --memory 16` (or
`memory: 16` in project.yaml) and choicegraph works out the rest. Everything below says what it does, and when you
would set something else.

## The picture

```text
 run                       one year, all households
  |
  +-- part 1  together     every household, up to the last step where households meet: N processes with --workers N,
  |                      each a share of the households, adding up zone counts every shadow price round
  |
  +-- part 2  in blocks    households split into B blocks; each block is a process
  |            block 0  block 1  block 2  ...     N blocks at a time (N = --workers)
  |              |
  |              +-- chunks   inside a block, each step works through its choosers a chunk at a time
  |                           (chunk_mb)
  |
  +-- part 3  whole region put the parts together, add up the trip matrices, run the steps that run once
```

A run that fits the memory budget has one block and no part 1 or part 3 of its own: it is one process, one piece.
The choices are the same whichever way a run is split.

## Which option when

| you want | set | what happens |
|---|---|---|
| a run to stay inside some memory | `--memory GB` (or `memory:`) | choicegraph picks the blocks and how many run at once |
| the run to use more cores | `--workers N` (or `auto`) | N blocks run at the same time |
| exactly B blocks | `--blocks B` | overrides the number the budget picks |
| a step to use less working memory | `chunk_mb:` | smaller chunks inside a step |

With nothing set, the run is given the memory available when it starts (as the OS reports it) less a margin of 10% of the machine's RAM, and runs in one piece if that fits. The run prints the figure and how it was worked out.

## Memory: `--memory`

The run's own memory, in GB (`16` or `16GB`) or as a percent of the machine's RAM (`80%`). The skims, which every process maps from the same files, are not counted. If the whole run
fits, it runs in one piece. If not, the households are divided into blocks, and only as many blocks as fit are alive at
a time, so the peak depends on the size of a block and not of the region. `choicegraph lint PROJECT --blocks` prints
the pick without running, and a run in blocks prints each part's real peak beside its estimate.
[Figures for the MTC region](performance.md#less-memory-say-how-much-you-have).

## Workers: `--workers`

`--workers N` runs N blocks at the same time. It is for speed: a run in one process is held back by the parts that
use one core, so threads stop near 1.6x. `--workers auto` takes what the memory budget picks (or the number of cores,
up to 8, when one piece fits). With `--workers` the run goes in blocks even when one piece would fit, and if N blocks
do not fit the budget, fewer run at once and the run says so. Each extra process costs about 0.5 GB.
[Measured speed-up](performance.md#many-cores-workers).

## Blocks: `--blocks`

The number of blocks. You rarely set it: `--memory` or `--workers` picks it. Give it when choicegraph cannot count the
households (they come from a python adapter) or to repeat a run with an exact split. `--blocks 4 --workers 2` is four
blocks, two at a time. Households go to a block by a keyed draw, so the split is the same in every run.

What runs where:

- **Part 1, together:** every step up to the last one where households meet: shadow prices, `capacity:`, `match:`,
  `with: pnr`. With `--workers N` it runs on N processes, each with a share of the households, which add up the zone
  counts of every shadow price round (the choices and prices are those of one process), when shadow prices are the only
  place households meet; with `capacity:`, `match:` or `with: pnr` it stays one process and the plan says so. The
  blocks are then a multiple of N, so each block reads one process's save. A process costs about 0.7 GB more.
- **Part 2, in blocks:** each block loads its households, runs every step left, saves and leaves.
- **Part 3, whole region:** merges the parts, adds up trip matrices, runs the steps that run once, such as the matrices
  file and road assignment.

A [demand and supply loop](models/loops.md) repeats the parts in every pass. Blocks do not go with `--from`,
`--until` or `--checkpoint`.

## Chunks: `chunk_mb`

Inside every process a step computes utilities for its choosers a chunk at a time, so a step's working arrays stay
within `chunk_mb` (default 256 MB). Chunks do not split the run across processes and do not change a choice. Set
`chunk_mb:` in project.yaml or on a step to use more or less; `chunk_mb: null` runs all choosers at once. A step that
must bind every row at once says why in the `all_at_once` column of steps.csv.
[Detail](concepts/packages.md).

## Why the choices do not change

Every draw depends only on the seed, the step and the chooser. So any number of blocks, any number of workers and any
chunk size give the same choices (on 50,000 MTC households, 0 of 3,026,371 differ between one piece and 4 workers).
Sums such as trip totals can differ in the last digit, from the order blocks are added.
