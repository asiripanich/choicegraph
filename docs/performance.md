# Speed and memory

**choicegraph runs the whole MTC region, 2.9 million households, in 4.6 minutes and 25.3 GB on a laptop, and San Diego in 30.0 minutes and 27.6 GB, each allowed up to 32 GB.
ActivitySim's fastest published times are 110 minutes (the Bay Area, 24 processes) and 141.1 minutes (San Diego, 40 processes), and its memory about 145 and 540 GB** ([where they come from](#against-activitysim)). This page has the figures of the
[MTC starter project](extensions/activitysim/index.md) and how they
were measured. [Why choicegraph is faster](why-faster.md) explains where the gain comes from.

(parity-with-activitysim)=
(same-random-draws-every-step)=
(the-whole-region)=
A faster run is only worth having if the results agree: they do, and [Match with ActivitySim](parity.md) has the checks.

## The whole region on a laptop

**All 2,875,192 households take 4.6 minutes and 25.3 GB on 8 cores**, with shadow pricing on and Monte Carlo draws (choicegraph 0.7.0, on 1 January 2027).
The run was allowed up to 32 GB of memory. With a lower `--memory` it splits the households into more blocks and takes less.

| 8 cores | Time, median of 3 runs | Peak memory, without the skims | How it ran |
| --- | --- | --- | --- |
| `--cores 8 --workers 8 --memory 32` | 4.6 min (272 to 284 s) | 25.3 GB (23.8 to 25.3) | 8 blocks, 8 at once |

<details>
<summary>How it was measured</summary>

- Apple M3 Pro (11 cores, 36 GB), macOS, without Docker, on mains power. choicegraph 0.7.0, timed by the
  [release benchmark](https://github.com/asiripanich/choicegraph/tree/main/benchmarks#the-release-benchmark).
- Every household, with shadow pricing. The kernels were compiled first, and the skims were dropped from memory before each run.
  The Bay Area ran three times and the middle run counts. San Diego ran once.
- The time is the wall clock of the whole run, from outside.
- The memory is the most that all the run's processes held together (macOS's physical footprint), read from outside while it ran.
  It leaves out the skims, which the processes share: 3.0 GB of the Bay Area's were in memory. In San Diego the reads were at times
  a few seconds apart, so its peak may be a little low.

</details>

(against-activitysim)=
## Why San Diego takes longer than the Bay Area on the Mac

On the Mac, the whole of San Diego took 30.0 minutes and the whole Bay Area 4.6 minutes, although San Diego has fewer households: 1.28 million, against 2.9 million.

The main reason is most likely the skims, the table of travel times and distances between zones. The Bay Area's skims are about 3 GB and fit in the Mac's memory. San Diego's store is 57.9 GB, more than the Mac's 36 GB, so when the skims do not fit, the run has to read them from disk. While the 0.7.0 run went, the Mac read about 988 GB from disk.

```{image} _static/performance/skims-vs-memory.svg
:alt: The skims of San Diego, 57.9 GB, do not fit in the Mac's 36 GB of memory. The Bay Area's skims, about 3 GB, do fit.
:width: 100%
```

San Diego also has more zones: 24,333 small zones (MAZs) and 4,947 larger ones (TAZs). The step that took the most time on that run was trip destination, which chooses where each stop on a tour is. It took about 8 minutes of the 30, in 8 blocks at once. We did not measure the processor's use on the Mac, so the disk is the likely cause, not a measured one.

## Against ActivitySim

**These are the best figures that ActivitySim's developers have published for the whole region. The machines differ, so read them as a rough guide.**

```{image} _static/performance/region-vs.svg
:alt: Two whole regions, choicegraph 0.7 on a laptop and on GitHub's free Linux runner, beside ActivitySim's fastest published runs. Bay Area: 4.6 minutes and 25.3 GB on the laptop, 21.3 minutes and 5.8 GB on GitHub (15.5 to 22.5 minutes on three runners), ActivitySim 110 minutes on 24 processes, and about 145 GB on one process. San Diego: 30.0 minutes and 27.6 GB on the laptop, 168 minutes and 8.1 GB on GitHub, ActivitySim 141.1 minutes on 40 processes, and about 540 GB on one process. The machines differ, so read this as a rough guide.
:width: 100%
```

**On GitHub's free Linux runner** (4 cores, 16 GB, allowed up to 14 GB), choicegraph 0.7.0 ran the Bay Area in 21.3 minutes and 5.8 GB, and San Diego in 168 minutes and 8.1 GB, on 1 January 2027. GitHub hands out different CPUs: the Bay Area took 15.5 to 22.5 minutes on three runners, each the middle of three runs. San Diego is one run. The logs are public ([Bay Area](https://github.com/asiripanich/choicegraph/actions/runs/53174026393), [San Diego](https://github.com/asiripanich/choicegraph/actions/runs/53174358846)), and GitHub deletes them after 90 days.

| | choicegraph 0.7 | ActivitySim: best time | ActivitySim: least memory |
| --- | --- | --- | --- |
| Time | 4.6 min | [110 min](https://github.com/ActivitySim/activitysim-prototype-mtc/issues/12) | 10.7 hours |
| Peak memory | 25.3 GB, and the skims | not reported | [145 GB](https://github.com/ActivitySim/activitysim-prototype-mtc/issues/12) |
| How it ran | 8 blocks, 8 at once, allowed 32 GB | 24 processes | one process |
| Machine | Apple M3 Pro laptop, 11 cores, 36 GB | not named | AMD server, 512 GB |
| Version | 0.7.0, with compiled kernels | with sharrow | pull request 867, sharrow 2.10.0 |
| When | 1 January 2027 | 30 April 2024 | 27 June 2024 |

<details>
<summary>What else is published</summary>

- The same issue has a run of 7.7 hours on one process that peaked at about 163 GB.
- The skims of choicegraph are one file of about 3 GB that all its processes share. The 25.3 GB leaves it out.

</details>

(whole-regions-in-the-cloud)=
## Two whole regions on GitHub's free runner

**With 4 cores and 14 GB, choicegraph 0.7.0 ran the whole Bay Area in 21.3 minutes and the whole of San Diego in 168 minutes.** It ran on 1 January 2027
on GitHub's free Linux runner, with shadow prices and every household. ActivitySim did not run there: its figures are those that its developers have
published. This section compares on 4 cores, as ActivitySim's own documentation does, where it gives 254 min for the Bay Area and 310 min for
San Diego. The figures at the top of this page use its fastest published runs instead (110 and 141.1 minutes), on more processes.

```{image} _static/performance/region-cloud.svg
:alt: Run time on 4 cores and peak memory. The whole Bay Area: choicegraph 21.3 minutes and 8.6 GB, ActivitySim's published figures 4 hours 14 minutes and about 145 GB. The whole of San Diego: choicegraph 168 minutes and 15.9 GB, ActivitySim's published figures 5 hours 10 minutes and about 540 GB.
:width: 100%
```

| | choicegraph | ActivitySim's published runs |
| --- | --- | --- |
| MTC, time on 4 cores | 21.3 min, and 15.5 to 22.5 minutes on three runners | [254 min](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html), 546 without sharrow |
| MTC, peak memory | 8.6 GB, of which 5.8 GB its own | [about 145 GB](https://github.com/ActivitySim/activitysim-prototype-mtc/issues/12), one process |
| SANDAG, time on 4 cores | 168 min | [310 min](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html), 690 without sharrow |
| SANDAG, peak memory | 15.9 GB, of which 8.1 GB its own | [about 540 GB](https://github.com/ActivitySim/sandag-abm3-example/issues/7), one process |
| Machine | GitHub's Linux runner, 4 cores, 16 GB, with an AMD EPYC or an Intel Xeon | time: Windows server, 24 cores, 500 GB; memory: servers with 1 TB |
| Version | 0.7.0 | time: a pre-release of 1.3, spring 2024 |

The machines and the versions differ, so read the two columns as a rough guide. No peak memory is published for ActivitySim's runs on several processes.

<details>
<summary>How it was measured</summary>

- The [benchmark workflow](https://github.com/asiripanich/choicegraph/actions/workflows/benchmark.yml) ran the release benchmark with
  `--cores 4 --memory 14` under Python 3.14. The kernels were compiled beforehand, and the skims were dropped from memory before each run.
- GitHub hands out different CPUs. MTC, 2,875,192 households, ran three times on each of three runners: an AMD EPYC 7763 twice and an
  Intel Xeon 6975P-C once. Its figures are the middle runner's.
- SANDAG has 1,276,883 households, 24,333 small zones and 4,947 large ones. It ran once, on an AMD EPYC 9V74.
- "Its own" is what all the processes hold together. The rest is skims that Linux keeps in spare memory and gives back when a program needs it.
- The logs are public ([Bay Area](https://github.com/asiripanich/choicegraph/actions/runs/53174026393),
  [San Diego](https://github.com/asiripanich/choicegraph/actions/runs/53174358846)), and GitHub deletes them after 90 days.
- The data is public: the 30 GB of [ActivitySim's SANDAG example](https://github.com/ActivitySim/sandag-abm3-example/releases/tag/v0.2.0).
  130 of the 989 matrices that the models read equal another one.
- Not measured on GitHub, and so from an earlier run on a cloud machine of 4 cores on 29 December 2026, of the code shortly before 0.6.0:
  SANDAG's 51 GB of matrices are far more than the memory, so its run often waited for the disk. It read 3.1 TB in all, 46,000 pieces a
  second, and kept 2.1 of the 4 cores busy. The disk reads about 1 GB/s. The runs made 174,156,768 choices for MTC, in 12 blocks, and
  93,447,776 for SANDAG, in 8.

</details>

(windows)=
## Windows

**The whole Bay Area runs on Windows in 16 GB, and chooses what it chooses on Linux.** Measured on 27 December 2026 on GitHub's own
machines, which have 4 cores and 16 GB, with `--memory 12` for the whole region:

| | Windows | Linux |
| --- | --- | --- |
| The models, 5,000 households | 16 s, 0.44 GB | 15 s, 0.41 GB |
| The models, 50,000 households | 61 s, 0.96 GB | 34 s, 0.97 GB |
| The models, the whole region: 2.9 million households | 25 min, 4.4 GB | 20 min, 4.3 GB |
| The models and the roads, the whole region, 3 passes | 93 min, 6.0 GB | 57 min, 5.7 GB |

- **The choices are the same.** Every whole number, name and yes or no in the final tables is equal in every row: 302 columns, and 27.4 million trips for
  the whole region.
- **The times do not say how much slower Windows is.** GitHub gives each run one of several processors, and no pair here had the same one.
- **Memory is what the run holds in RAM**, all its processes together, without the skims.
- **The last row** is [`examples/mtc/loop-region`](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop-region) with the trips
  of the households' cars on the roads, and no transit.

"Commit size" in Windows' Task Manager is larger, 5.7 GB for the models of the whole region. It also counts memory that a program has asked for and never
used, which takes no RAM. choicegraph does not count it.

## Compiled kernels

The larger models run as machine code that Numba compiles on the first run and every later run loads.

- **Where they are kept:** in `.cache/choicegraph` in your user folder. That is `~/.cache/choicegraph` on Linux and macOS and
  `C:\Users\<you>\.cache\choicegraph` on Windows. To keep them elsewhere, set `CHOICEGRAPH_CACHE` to a folder.
- **How long it takes:** about 55 seconds for the 34 kernels of the MTC starter on 4 cores (2026-12-26). It depends on the models' utilities, not on
  the number of households, so a run of 3 million households compiles for as long as one of 5,000.
- **Whether to keep them:** you can delete the folder (23 MB for the MTC starter) when nothing runs. No choice changes; the next run compiles again.
- **Without them:** where Numba does not exist, such as in a browser tab, NumPy computes everything. The choices are the same, a large run takes much
  longer, and the run says so.

`choicegraph compile PROJECT` compiles them ahead of a run ([compile](cli.md#compile)). Every project shares the folder, and only you can use
it ([how it works](develop/kernels.md#where-compiled-kernels-are-kept)).

(many-cores-workers)=
## Many cores: `--workers`

Threads alone stop near 1.6 times: only the compiled kernels use them well, and the rest of a run is NumPy, Polars and Python that
runs one call at a time. So a run divides its households into blocks and runs one on each core
([what it picks](workers-memory-chunks.md#what-a-run-picks)). `--workers N` sets how many.

| MTC region | one process | 4 at once |
| --- | --- | --- |
| a run of 50,000 households, on 4 cores | 43 s, 1.0 GB | 34 s, 3.3 GB |
| 100,000 households | 71 s, 1.3 GB | 45 s, 3.4 GB |
| 500,000 households | 294 s, 2.9 GB | 139 s, 4.3 GB |
| location choice with shadow prices, all 2.9 million households (on a Mac) | 123 s | 67 s |

The first three rows are the MTC starter with shadow prices, on an Intel Xeon of 2.1 GHz in the cloud, 28 December 2026.
0 of 3,026,371 choices differ between one process and four with 50,000 households. The gain is less than four times because some work does not
split, such as writing the trip matrices.

(less-memory-say-how-much-you-have)=
## Less memory: `--memory`

A run's peak grows with the number of households, until it goes in blocks: then the size of a block sets it
([how it works](workers-memory-chunks.md#memory-memory)), and more blocks at once take more of it. All 2,875,192 households of
the MTC region, with shadow pricing on, on an 11-core Mac (memory without the skims, added up over every process):

| how it ran | options | peak memory | the shared, blocks and combine phases | time |
|---|---|---|---|---|
| one piece | `--workers 1 --memory 28` | 15.7 GB | | 743 s |
| 2 blocks, one at a time | `--blocks 2 --workers 1` | 8.5 GB | 3.1, 8.5, 2.9 GB | 734 s |
| 16 blocks, 4 at once (shared phase on 4 processes) | `--blocks 16 --workers 4` | 7.2 GB | 6.7, 7.2, 6.1 GB | 330 s |
| 40 blocks, 8 at once | `--memory 16` | 11.8 GB | 10.9, 11.8, 4.3 GB | 300 s |

Households, persons, tours and trips were the same in every run.

<details>
<summary>How it was measured</summary>

- choicegraph 0.6 on an Apple M3 Pro (11 cores, 36 GB), 30 and 31 December 2026, on mains power. No run made the computer swap more.
- Each row ran twice. The memory is the higher peak. The time is the mean, except for one piece: its first run also converted the
  skim data (about 33 s), so the time is that of the second.
- Memory is the physical footprint of all the run's processes together, read every 50 ms from outside.

</details>

<details>
<summary>Memory that macOS and Polars hold but do not use</summary>

- **macOS** keeps large freed blocks for reuse, and Activity Monitor counts them: a run of 5,000 households showed 0.76 GB, and
  0.38 GB with that cache off (`MallocLargeCache=0 choicegraph run PROJECT`).
- **Polars** frees memory that its allocator has not yet given back to the system, so between steps the memory that a run prints is
  about a third too high at 50,000 households. The peak is right. To give it back at once, set
  `_RJEM_MALLOC_CONF=dirty_decay_ms:0,muzzy_decay_ms:0` before the command: a run then takes about 7% longer. That is worth it only
  when several scenarios share a machine that is short of memory. `benchmarks/memory/` reports what is really held, table by table.

</details>

```{toctree}
:hidden:

why-faster
```
