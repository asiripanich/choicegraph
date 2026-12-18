# The whole region

`examples/mtc_region` is [the MTC example](mtc-loop.md) at full size: all 1,454 zones, a
sample of the region's households (50,000 by default), the same models and the same loop.
On a 4-core cloud machine it took 10 minutes and peaked at 6.4 GB, and every road
assignment settled. With the loop's current settings it settles by itself in four passes
(under 1% of car trips moving), in under 9 minutes.

```{image} _static/region/where-time-goes.svg
:alt: Where 610 seconds went for 50,000 households: 174 seconds of set-up, 217 of models over four passes, 219 of road assignment over four passes.
:width: 100%
```

<details>
<summary>How to run it</summary>

```console
$ uv sync --extra aequilibrae                                          # on a Mac, first: brew install libomp
$ uv run python examples/mtc_region/build.py WORK --households 50000   # downloads 1.0 GB once
$ uv run choicegraph run WORK/project --out WORK/run
```

`build.py` draws the households, makes the road network table and writes `WORK/project`,
a project that extends `examples/mtc_loop` and reads them. `--households` is the number of households
(`all` for the 2.9 million) and `--passes` the loop's most passes.

</details>

<details>
<summary>The numbers</summary>

2026-12-16, 4 vCPU and 15 GB, the first run of a fresh checkout (it converts the skims
and compiles the kernels), 50,000 households, 4 passes:

| | |
| --- | --- |
| run time | 610 s |
| peak memory | 6.4 GB (the run's own count); about 2 GB of it is private to the run |
| skim store on disk | 3.0 GB, shared by every run on the machine |
| assignment per pass | 54 to 60 iterations, gap under 1e-4, about 55 s |
| car trips that moved | 10.1%, 5.7%, 4.1% after passes 2, 3 and 4: the limit, not settled |

That run drew choices with one draw against the probabilities and kept the empty-roads
pass in the loop's average. Since then choices are drawn with explicit error terms and the
first pass leaves the average ([loops](models/loops.md#averaging)). A later run, the same
day and machine with warm kernels and skim store, on the data pack's 50,000 households and
a limit of 10 passes:

| | |
| --- | --- |
| run time | 513 s: about 50 s of set-up, 150 s for the first pass, about 104 s for each of the next three |
| peak memory | 5.5 GB (the run's own count) |
| car trips that moved | 4.56%, 1.13%, 0.67% after passes 2, 3 and 4: settled, stopped at pass 4 |

</details>

<details>
<summary>What it needs and what it leaves out</summary>

- The sample stands for the whole region: the assignment multiplies its trips by 57.5
  (2.87 million households over 50,000), so the roads carry the region's traffic without
  anything invented. Trucks, commercial vehicles and trips from outside the region are
  left out.
- Memory grows with the households. This example has not been run above 50,000 households.
  The MTC models alone have run on all 2.9 million in under 12 GB, in blocks
  ([figures](performance.md#less-memory-say-how-much-you-have)); `--memory` keeps a run of this
  example inside a budget the same way, pass by pass.
- School and workplace location run without shadow pricing: on a sample the method
  closes most zones for good.

</details>
