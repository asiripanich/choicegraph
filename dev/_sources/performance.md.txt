# Speed and memory

**choicegraph runs the whole MTC region, 2.9 million households, in 4.8 minutes on a laptop, and ActivitySim's models 3 to 7 times faster
than ActivitySim 1.6.0 with sharrow.** This page has the figures of the [MTC starter project](extensions/activitysim/index.md) and how they
were measured. [Why choicegraph is faster](why-faster.md) explains where the gain comes from.

(parity-with-activitysim)=
(same-random-draws-every-step)=
(the-whole-region)=
A faster run is only worth having if the results agree: they do, and [Match with ActivitySim](parity.md) has the checks.

## The whole region on a laptop

**All 2,875,192 households take 4.8 minutes and 12.2 GB on 8 cores**, with shadow pricing on (choicegraph 0.6, on 30 December 2026).

```{image} _static/performance/region-memory.svg
:alt: Memory over time for the whole MTC region on 8 cores. It rises during the shared steps, then 24 blocks run 8 at once and peak at 12.2 GB, under the 20 GB allowed, then the results are combined. The run ends after 4.8 minutes.
:width: 100%
```

| 8 cores | Time | Peak memory | How it ran |
| --- | --- | --- | --- |
| `--cores 8 --workers 8 --memory 20` | 4.8 min (289.5 to 290.1 s) | 12.2 GB (11.8 to 12.3) | 24 blocks, 8 at once |
| no options | 4.7 min (282.9 to 285.5 s) | not measured this way | 24 blocks, 8 at once |

For scale, [ActivitySim's published figure](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html) for the full
region on 8 cores is 160.6 minutes. It is another machine and an older version, so it is a rough guide only.

<details>
<summary>How it was measured</summary>

- Apple M3 Pro (11 cores, 36 GB), macOS, without Docker, on mains power. choicegraph at commit `438adb2a`, the MTC starter with every household.
- Each time is the middle of three runs, after the kernels were compiled.
- Memory is the physical footprint of all the run's processes together, read about every half second from outside. It leaves out the
  skims, which the processes share. The computer did not swap more during the runs.
- Each run made 174,156,768 choices, using 2,210 s of CPU time with the limits above.
- The 160.6 minutes is ActivitySim's own published figure for the full MTC region (1,454 zones, 100% of households) on 8 cores with sharrow: a pre-release of ActivitySim 1.3, run in spring 2024 (the page is in the ActivitySim 1.6.0 documentation, and its figures have not been rerun for 1.6.0) on a Windows server with 24 cores and 500 GB of memory. Its table also gives 253.8 min on 4 cores, 141.4 on 12 and 144 on 20, and 318.9 on 8 cores with sharrow off.

</details>

(v0-1-0-benchmark)=
## Against ActivitySim: the v0.1.0 benchmark

On the smaller tests choicegraph's peak memory is a half to a fifth of ActivitySim's. ActivitySim could not run the whole region in one go.

| Test | choicegraph | ActivitySim | choicegraph is |
| --- | --- | --- | --- |
| MTC, 100,000 households, 1 core | 65 s, 5.1 GB | 437 s, 13.6 GB | 6.7 times faster |
| MTC, 100,000 households, 4 cores | 32 s, 7.1 GB | 222 s, 14.3 GB | 6.9 times faster |
| SANDAG ABM3, 50,000 households, 1 core | 122 s, 2.5 GB | 375 s, 11.8 GB | 3.1 times faster |
| MTC whole region, 2.9 million households, 8 cores, no shadow pricing | 6.3 min, 23 to 24 GB | 2 hours (ten runs of a tenth), 18 to 19 GB each | 19 times faster, 9 times less CPU time |

Times are the middle of three runs. Memory is the peak of the whole run, including skim files. Every run had a 32 GB limit. The
whole-region row is our own run of both tools; read it with the notes in "The whole region against ActivitySim" below.

```{image} _static/performance/v010-time.svg
:alt: Run time. MTC 100,000 households on 1 core: choicegraph 65 s, ActivitySim 437 s. On 4 cores: 32 s and 222 s. SANDAG 50,000 on 1 core: 122 s and 375 s.
:width: 100%
```

```{image} _static/performance/v010-memory.svg
:alt: Peak memory. MTC 100,000 households on 1 core: choicegraph 5.1 GB, ActivitySim 13.6 GB. On 4 cores: 7.1 and 14.3 GB. SANDAG 50,000 on 1 core: 2.5 and 11.8 GB.
:width: 100%
```

```{image} _static/performance/v010-region-vs.svg
:alt: Whole MTC region on 8 cores. choicegraph 0.6 takes 4.8 minutes with shadow pricing on, against ActivitySim's published 160.6 minutes (a pre-release of 1.3, a different machine). With shadow pricing off, choicegraph 0.1 takes 6.3 minutes against ActivitySim 1.6 at 2 hours, run in ten slices.
:width: 100%
```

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

- choicegraph's figures are three runs (seeds 0, 1 and 2) of main with #579 on 24 December, which reads a chunk's link paths one at a time. The other rows of this benchmark are from `bd2cfa4d`.
- ActivitySim could not run the region in one process: at 20% of the households location choice already held 23.6 GB, because it joins all households before it splits them into chunks. The ten runs give the same values as one run (on 287,519 households run both ways, every value matched except the sample rate and 181 logsums that differ by less than 5e-7).
- ActivitySim used 8 threads in one process, not its multiprocessing, so this is not its best possible time.
- ActivitySim ran with [its stop frequency bug](parity.md) repaired and did not write trip matrices. choicegraph did.
- The 4.8 minutes [above](#the-whole-region-on-a-laptop), with shadow pricing on and without Docker, is a different test and is not comparable with these.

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

The "own memory" figures are measured slightly differently for the two tools, so compare the peak memory column.

</details>

<details>
<summary>How it was measured</summary>

- Apple M3 Pro with 36 GB. Everything ran in Docker with 8 cores and 31 GB, one run at a time, with nothing else running.
- choicegraph at commit `bd2cfa4d`, measured on 23 December 2026 on mains power with Low Power Mode off. ActivitySim 1.6.0 with sharrow 2.16.2, run through [abench](https://github.com/ActivitySim/abench) with a small local change so both tools read and write data the same way. ActivitySim's chunking was off.
- Both tools got the same households, the same list of models and the same number of cores. ActivitySim ran on 17 and 18 December 2026, choicegraph on 23 December 2026.
- Compiling is done beforehand and is not in the times. Both tools started with the data files cleared from the cache.

</details>

(whole-regions-in-the-cloud)=
## Two whole regions on a small cloud machine

**With 4 cores and 14 GB, the whole Bay Area takes 16 minutes and the whole of San Diego 3 hours 27 minutes.** Both starters ran with their
shadow prices and every household, alone on the machine. ActivitySim did not run here: its figures are those that its developers have
published.

```{image} _static/performance/region-cloud.svg
:alt: Run time on 4 cores and peak memory. The whole Bay Area: choicegraph 16 minutes and 13.6 GB, ActivitySim's published figures 4 hours 14 minutes and about 163 GB. The whole of San Diego: choicegraph 3 hours 27 minutes and 14.3 GB, ActivitySim's published figures 5 hours 10 minutes and about 540 GB.
:width: 100%
```

| | choicegraph | ActivitySim's published runs |
| --- | --- | --- |
| MTC, time on 4 cores | 16 min | [254 min](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html), 546 without sharrow |
| MTC, peak memory | 13.6 GB, of which 5.3 GB its own | [about 163 GB](https://github.com/ActivitySim/activitysim-prototype-mtc/issues/12), one process |
| SANDAG, time on 4 cores | 207 min | [310 min](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html), 690 without sharrow |
| SANDAG, peak memory | 14.3 GB, of which 6.1 GB its own | [about 540 GB](https://github.com/ActivitySim/sandag-abm3-example/issues/7), one process |
| Machine | 4 virtual cores of an Intel Xeon at 2.6 GHz, 16.9 GB, Linux | time: Windows server, 24 cores, 500 GB; memory: servers with 1 TB |
| Version | main of 28 (MTC) and 29 December 2026 (SANDAG) | time: a pre-release of 1.3, spring 2024 |

The machines and the versions differ, so read the two columns as a rough guide. No peak memory is published for ActivitySim's runs on several processes.

<details>
<summary>How it was measured</summary>

- `choicegraph run PROJECT --memory 14` chose the blocks: 12 for MTC and 8 for SANDAG, 4 at once. The file cache was cleared before
  each run, and the kernels were compiled beforehand.
- MTC has 2,875,192 households, and its time is the middle of three runs (15.4, 15.6 and 15.9 minutes). SANDAG has 1,276,883 households, 24,333 small zones
  and 4,947 large ones, and its time is one run. The runs made 174,156,768 and 93,447,776 choices.
- "Its own" is what all the processes hold together, read every second. The rest is files, such as skims, that Linux keeps in spare
  memory and gives back when a program needs it. A run could use 14.3 GB at most, and SANDAG's files filled what was left of that.
- SANDAG's matrices take 51 GB on the disk, far more than the memory, so its run often waits for the disk: it read 3.1 TB in all,
  46,000 pieces a second, and kept 2.1 of the 4 cores busy. The disk reads about 1 GB/s.
- MTC ran at commit `5f055d46`, and SANDAG at `c200a3c5` with [#831](https://github.com/asiripanich/choicegraph/pull/831), both under Python 3.13.
- The data is public: the 30 GB of [ActivitySim's SANDAG example](https://github.com/ActivitySim/sandag-abm3-example/releases/tag/v0.2.0).
  130 of the 989 matrices that the models read equal another one, and were kept on the disk once.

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
| 40 blocks, 8 at once: what the run picked | `--memory 16` | 11.8 GB | 10.9, 11.8, 4.3 GB | 300 s |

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
