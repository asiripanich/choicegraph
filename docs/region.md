# The whole region

`examples/mtc_region` is [the MTC example](quickstart.md) at full size: all 1,454 zones, a
sample of the region's households (50,000 by default), the same models and the same loop.
On a 4-core cloud machine it took 10 minutes and peaked at 6.4 GB, and every road
assignment settled.

```{image} _static/region/where-time-goes.svg
:alt: Where 610 seconds went for 50,000 households: 174 seconds of set-up, 217 of models over four passes, 219 of road assignment over four passes.
:width: 100%
```

<details>
<summary>How to run it</summary>

```console
$ uv sync --extra aequilibrae                                          # Linux or Windows
$ uv run python examples/mtc_region/build.py WORK --households 50000   # downloads 1.0 GB once
$ uv run choicegraph run WORK/project --out WORK/run
```

`build.py` draws the households, makes the road network table and writes `WORK/project`,
a copy of `examples/mtc_loop` that reads them. `--households` is the number of households
(`all` for 2.8 million) and `--passes` the loop's most passes.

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
| car trips that moved | 10.1%, 5.7%, 4.1% after passes 2, 3 and 4, measured before the loop left its first pass out of the average; with it left out, the data pack's 50,000 households move 20.8%, 6.6% and 4.0% |

The loop stops when under 1% of the car trips move or at its pass limit. Four passes
don't get there, so they stop at the limit. Most of what still moves is the draws
reshuffling choices: with `method: eet` (explicit error terms) in `project.yaml` the same
households settle under 1% at the fourth pass.

</details>

<details>
<summary>What it needs and what it leaves out</summary>

- The sample stands for the whole region: the assignment multiplies its trips by 57.5
  (2.87 million households over 50,000), so the roads carry the region's traffic without
  anything invented. Trucks, commercial vehicles and trips from outside the region are
  left out.
- Memory grows with the households. Nothing above 50,000 was run; all 2.8 million need a
  machine with much more than 16 GB, and AequilibraE has no macOS wheels.
- School and workplace location run without shadow pricing: on a sample the method
  closes most zones for good.

</details>
