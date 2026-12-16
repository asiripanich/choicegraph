# MTC for the whole region

The larger twin of [`examples/mtc_loop`](../mtc_loop/README.md): all 1,454 zones of the
Bay Area on ActivitySim's prototype_mtc_full data, the same models, and the same demand and
supply loop with AequilibraE assigning the car trips to MTC's 2015 road network. You choose
how many households to simulate. The default is a random 50,000 of the 2.8 million.

```bash
uv sync --extra aequilibrae                                          # Linux or Windows
uv run python examples/mtc_region/build.py WORK --households 50000   # downloads 1.0 GB once
uv run choicegraph run WORK/project --out WORK/run
```

`build.py` downloads and checks the data (a download that stops goes on from where it
stopped), draws the sample, builds the road network table and writes `WORK/project`: a copy
of `examples/mtc_loop` with the changes below. The first run also turns the 733 MB skims
file into a 3.0 GB skim store in `WORK/skims`, which every later run, and every scenario on
the same machine, reads from disk without copying it into memory.

## What was measured

2026-12-16, a 4-core, 15 GB Linux cloud machine, 50,000 households (131,787 people),
`--passes 4`, the first run of a fresh checkout (so it includes converting the skims and
compiling the kernels):

| | |
| --- | --- |
| run time | 10 minutes (610 s): 174 s set-up, 4 passes of 54 s of models and 55 s of road assignment |
| memory | peak 6.4 GB by the run's own count, 6.1 GB resident, of which the mapped skims are most; about 2 GB is private to the run |
| every assignment | settled (gap under 1e-4, 54 to 60 AequilibraE iterations), the busiest link at 1.4 times its capacity in AM and PM |
| car trips that moved | 10.1%, 5.7%, 4.1% after passes 2, 3 and 4, measured before the loop left its first pass out of the average; with it left out, the data pack's 50,000 households move 20.8%, 6.6% and 4.0% |

The loop's rule, stop when under 1% of the car trips move, is not met in four passes, so
the run stops at the limit; each pass moves fewer trips than the one before. Most of what
still moves is the draws reshuffling choices: with `method: eet` in `project.yaml` the same
households settle under 1% at the fourth pass. Raise
`--passes` to go on (about 110 s a pass here). Nothing bigger than 50,000 households was
run: with `--households all` (2.8 million) the memory grows with the population, so
that run belongs on a machine with much more than 16 GB. [docs/region.md](../../docs/region.md)
has the picture.

## What differs from mtc_loop

`build.py` copies `examples/mtc_loop` and changes only these (so the models, the loop and
anything done to them there carry over):

| file | change |
| --- | --- |
| `project.yaml` | the `data_dir`, `links` and `skim_store` options point into `WORK`; no `log:` (household 72220 is the 25-zone example's) |
| `packages/activitysim/package.yaml` | the assignment's `scale:` is every household of the region over the sample (2.87 million over 50,000 is 57.5, no invented traffic), and the loop stops at `--passes` |

The 25-zone example scales its traffic by 120 to fill its roads. Here the sample stands for
the whole region, so nothing is invented. Trucks, commercial vehicles and trips from outside
the region are still missing (`benchmarks/aequilibrae/README.md`).

The location models run without shadow pricing, as in mtc_loop: on a sample, the simulation
method closes most zones and the last open ones fill (30,000 households put 10 to 15 times
their share of jobs in two zones near Gilroy).
