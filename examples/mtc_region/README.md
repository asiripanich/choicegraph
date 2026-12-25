# MTC for the whole region

The larger twin of [`examples/mtc_small`](../mtc_small/README.md): all 1,454 zones of the
Bay Area on ActivitySim's prototype_mtc_full data, the same models, and the same demand and
supply loop with the car trips assigned to MTC's 2015 road network. You choose
how many households to simulate. The default is a random 50,000 of the 2.8 million.

```bash
uv sync
uv run python examples/mtc_region/build.py WORK --households 50000
uv run choicegraph run WORK/project --out WORK/run
```

`WORK` is a folder of your choosing. The first `build.py` downloads 1.0 GB.

Transit is opt-in: add `--transit` to `build.py` to skim the transit lines each pass, on the roads as assigned,
and put the riders on the lines after the loop, as `mtc_small` does. Skimming the lines adds about
20 s a pass on 4 cores. Without it the models read the input transit skims and no riders are assigned.

Shadow pricing is opt-in too: add `--shadow-pricing` to hold each zone's workers and pupils to its jobs and school
places ([figures below](#with-shadow-pricing)). Without it the loop is `mtc_small`'s.

`build.py` downloads and checks the data (a download that stops goes on from where it
stopped), draws the sample, builds the road and transit network tables and writes `WORK/project`: a project
that `extends:` `examples/mtc_small` and holds only the changes below (a project.yaml, and a local.yaml with the data folders). The first run also turns the 733 MB skims
file into a 3.0 GB skim store in `WORK/skims`, which every later run, and every scenario on
the same machine, reads from disk without copying it into memory.

## What was measured

2026-12-18, Docker on a Mac laptop (arm64 Linux, 8 cores and 30 GB), 50,000 households (131,787 people), the loop's
limit of 10 passes, which it did not reach:

| | |
| --- | --- |
| run time | 254 s with warm kernels and skim store: 12 s of set-up, four passes of about 60 s (29 s of models, 30 s of road assignment) and 4 s of outputs. The first run on a machine, which also compiles the kernels and converts the skims, took 316 s |
| memory | peak 3.5 GB by the run's own count (2.9 to 3.5 GB in three runs), of which the 3.0 GB skim store is mapped from disk; the container as a whole peaked at 8 to 9 GB with the file cache |
| passes | four: 4.48%, 1.11% and 0.67% of the car trips moved after passes 2, 3 and 4, so the loop stopped on its own at the 1% rule |
| every assignment | settled (gap under 1e-4, 45 to 54 AequilibraE iterations in the busiest period) |

That run did not skim transit. With `--transit`, the road assignment also skims the five walk to transit modes in
each period: about 14 s a pass on a 4-core cloud machine (2026-12-25, the skims alone, not a whole run). The last whole
run with transit was measured when AequilibraE still found the riders' ways, in close to 4 minutes a pass (4 cores,
2026-12-19, 50,000 households, two passes): `free_flow` took 247 s and each pass's `assign` 262 to 286 s, the run
peaked at 2.14 GB, and the transit assignment after the loop took 62 s for about 2.75 million boardings a day.

Nothing bigger than 50,000 households was run with the loop: with `--households all` (2.8 million) the memory grows
with the population, so that run belongs on a machine with much more than 16 GB. [docs/mtc-loop.md](../../docs/mtc-loop.md)
walks through this run with its output, and `docs/capture_mtc_loop.py WORK OUT_DIR` captures it again.

## With shadow pricing

`--shadow-pricing` runs school and work place location with the [`expected`](../../docs/models/shadow-pricing.md) method,
which balances the chances of the choices, not the choices made. `--shadow-pricing simulation` and
`--shadow-pricing daysim` run ActivitySim's methods with the starter's settings (`ctramp` needs size terms the MTC models
do not have). Measured on a 4-core cloud machine, 2026-12-22, 50,000 households, at most 10 passes, one run each:

| shadow pricing | passes | car trips moved in the last pass | run time | workers in the wrong zone | fullest zone |
| --- | --- | --- | --- | --- | --- |
| none (default) | 4 | 0.66% | 470 s | 10.1% | 1.9 times its jobs |
| `expected` | 4 | 0.89% | 440 s | 4.9% | 1.6 times |
| `simulation` | 10, not settled | 3.59% | 1,708 s | 2.3% | 9.3 times |
| `daysim` | 10, not settled | 5.55% | 1,235 s | 2.1% | 1.6 times |

"Workers in the wrong zone" is the share who would have to move for every zone to have its share of the jobs, and
"fullest zone" compares a zone's workers with that share, among the zones due 20 workers or more. Chance alone puts 4.8%
of these 69,795 workers in the wrong zone, so `expected` leaves about what chance leaves.

`simulation` and `daysim` fit the workers drawn, chance included, so they come closer to the totals. In the loop that
costs the convergence: 4 to 6% of the car trips still moved after every pass from the seventh on, against the loop's rule
of 1%. `simulation` also closes zones as they fill, and the zones left open on a sample take the rest, here up to 9 times
their share, with 18% more vehicle hours on the roads than without prices.

## What differs from mtc_small

`build.py` writes a project that extends `examples/mtc_small` and changes only these (so the models, the loop and
anything done to them there carry over; `choicegraph lint WORK/project` lists the steps it changes):

| file | change |
| --- | --- |
| `local.yaml` | `inputs_dir:` and `skims_dir:` name the folders of the data and of the skim store in `WORK` |
| `project.yaml` | `inputs:` names the three network files in `WORK` (mtc_small's are in `inputs/network/`); `save:` keeps the reasons of one sampled household (`--explain` picks it; household 72220 is the 25-zone example's) |
| `project.yaml` | `steps:`: the road and transit assignments' `scale:` is every household of the region over the sample (2.87 million over 50,000 is 57.5, no invented traffic); without `--transit`, the road assignments' `transit:` and the `transit` stage are left out |
| `project.yaml` | with `--shadow-pricing` only: `steps:` gives the two location models the method |
| `project.yaml` | `run:` is the loop example's, with the loop's `max_iterations` set to `--passes` (and, without `--transit`, no `aequilibrae.transit`) |

The 25-zone example scales its traffic by 120 to fill its roads. Here the sample stands for
the whole region, so nothing is invented. Trucks, commercial vehicles and trips from outside
the region are still missing (`benchmarks/aequilibrae/README.md`).

The location models run without shadow pricing, as in mtc_small, unless you ask for it
([With shadow pricing](#with-shadow-pricing)).
