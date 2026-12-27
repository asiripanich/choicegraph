# Performance and parity

How choicegraph's [MTC starter project](extensions/activitysim/index.md) compares with
ActivitySim 1.6.0: [how long a run takes and how much memory it uses](#v0-1-0-benchmark),
and [whether the two simulate the same thing](#parity-with-activitysim).

(v0-1-0-benchmark)=
## The v0.1.0 benchmark

choicegraph is 3 to 7 times faster than ActivitySim 1.6.0 with sharrow, and on the smaller tests its peak memory is a half to a fifth of ActivitySim's. On the whole MTC region it is about 19 times faster, and ActivitySim could not run the region in one go.

| Test | choicegraph | ActivitySim | choicegraph is |
| --- | --- | --- | --- |
| MTC, 100,000 households, 1 core | 65 s, 5.1 GB | 437 s, 13.6 GB | 6.7 times faster |
| MTC, 100,000 households, 4 cores | 32 s, 7.1 GB | 222 s, 14.3 GB | 6.9 times faster |
| SANDAG ABM3, 50,000 households, 1 core | 122 s, 2.5 GB | 375 s, 11.8 GB | 3.1 times faster |
| MTC whole region, 2.9 million households, 8 cores, no shadow pricing | 6.3 min, 23 to 24 GB | 2 hours (ten runs of a tenth), 18 to 19 GB each | 19 times faster, 9 times less CPU time |
| MTC whole region, 1 core, shadow pricing on | 31 min, 19.4 GB | not run | |
| MTC whole region, 8 cores, shadow pricing on | 6.3 min, 25 GB | 160.6 min, [ActivitySim's published figure](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html) (not run by us) | about 25 times faster, not like for like |

Times are the middle of three runs. Memory is the peak of the whole run, including skim files. Every run had a 32 GB limit. The first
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

(many-cores-workers)=
## Many cores: `--workers`

Threads alone stop near 1.6 times: only the compiled kernels use them well, and the rest of a run is NumPy, Polars and Python that
runs one call at a time. `--workers N` runs N blocks of households at once instead
([how it works](workers-memory-chunks.md#workers-workers)).

| MTC region | one process | 4 at once |
| --- | --- | --- |
| a run of 50,000 households, on 4 cores | 99 s | 65 s |
| location choice with shadow prices, all 2.9 million households (on a Mac) | 123 s | 67 s |

0 of 3,026,371 choices differ between the two runs of 50,000 households. The gain is less than four times because some work does not
split, such as writing the trip matrices.

(less-memory-say-how-much-you-have)=
## Less memory: `--memory`

A run's peak grows with the number of households, until it goes in blocks: then the size of a block sets it
([how it works](workers-memory-chunks.md#memory-memory)). All 2,875,192 households of the MTC region, with shadow pricing on, on
an 11-core Mac (memory without the skims, added up over every process):

| how it ran | peak memory | the shared, blocks and combine phases | time |
|---|---|---|---|
| one piece | 15.6 GB | | 1,212 s |
| 2 blocks, one at a time | 9.1 GB | 6.2, 9.1, 3.1 GB | 1,217 s |
| 16 blocks, 4 at once | 8.9 GB | 5.7, 8.9, 2.9 GB | 602 s |
| 16 blocks, 4 at once, `--workers 4` (shared phase on 4 processes) | 10.0 GB | 9.2 GB for the shared phase | 577 s |
| `--memory 16`: it picked 24 blocks, 7 at once | 11.7 GB | 4.1, 11.7, 3.0 GB | not comparable (on battery) |

The choices, tables and shadow prices were the same as in one piece in every row. The commit is older than the benchmark's above, so
compare the rows with each other and not with that table.

<details>
<summary>Memory that macOS and Polars hold but do not use</summary>

- **macOS** keeps large freed blocks for reuse, and Activity Monitor counts them: a run of 5,000 households showed 0.76 GB, and
  0.38 GB with that cache off (`MallocLargeCache=0 choicegraph run PROJECT`).
- **Polars** frees memory that its allocator has not yet given back to the system, so between steps the memory that a run prints is
  about a third too high at 50,000 households. The peak is right. To give it back at once, set
  `_RJEM_MALLOC_CONF=dirty_decay_ms:0,muzzy_decay_ms:0` before the command: a run then takes about 7% longer. That is worth it only
  when several scenarios share a machine that is short of memory. `benchmarks/memory/` reports what is really held, table by table.

</details>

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
