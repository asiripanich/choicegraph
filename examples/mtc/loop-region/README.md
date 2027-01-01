# MTC for the whole region

The larger twin of [`examples/mtc/loop`](../loop/README.md): all 1,454 zones of the
Bay Area on ActivitySim's prototype_mtc_full data, the same models, and the same demand and
supply loop with AequilibraE assigning the car trips to MTC's 2015 road network. You choose
how many households to simulate. The default is a random 50,000 of the 2.9 million.

```bash
uv sync --extra aequilibrae
uv run python examples/mtc/loop-region/build.py WORK --households 50000
uv run choicegraph run WORK/project --out WORK/run
```

`WORK` is a folder of your choosing. The first `build.py` downloads 1.0 GB. On a Mac, run `brew install libomp` first.

Transit is opt-in: add `--transit` to `build.py` to skim the transit lines each pass, on the roads as assigned,
and put the riders on the lines after the loop, as `mtc/loop` does. It adds 2 to 5 minutes a pass on 4 cores,
so without it the models read the input transit skims and no riders are assigned.

Shadow pricing is opt-in too: add `--shadow-pricing` to hold each zone's workers and pupils to its jobs and school
places ([figures below](#with-shadow-pricing)). Without it the loop is `mtc/loop`'s.

Traffic that the region's households don't make is opt-in as well: add `--other-traffic` to put trucks, commercial vehicles, cars
from outside the region, and ride hail and taxis on the roads. A run needs it to be set beside
[traffic counts](../../../docs/bay-area-counts.md) ([what it adds](#with-the-other-traffic)).

The models have ActivitySim's constants. Add `--calibrated` for the ones that were calibrated to MTC's targets of 2015
([what changes](#calibrated-to-the-regions-surveys)).

To try projects and policies on it (tolls, fares, a rail line, a closed bridge, more and fewer jobs), see
[POLICIES.md](POLICIES.md): seventeen scenarios, made by one command.

`build.py` downloads and checks the data (a download that stops goes on from where it
stopped), draws the sample, builds the road and transit network tables, brings the shapes of the zones (3 MB) for the maps of
`choicegraph ui`, and writes `WORK/project`: a project
that `extends:` `examples/mtc/loop` and holds only the changes below (a project.yaml, and a local.yaml with the data folders). The first run also turns the 733 MB skims
file into a 3.0 GB skim store in `WORK/skims`, which every later run, and every scenario on
the same machine, reads from disk without copying it into memory.

## What was measured

2026-12-29, a cloud machine with 4 cores and 16 GB, 50,000 households (131,787 people) in 4 blocks at once, as a run picks by itself,
and the loop's limit of 10 passes, which it did not reach:

| | without transit (default) | with `--transit` |
| --- | --- | --- |
| run time, warm kernels and skim store | 379 s | 2,315 s |
| before the loop | 19 s | 456 s, the empty roads and every period's transit skims |
| a pass | 64, 83, 81 and 77 s | 380, 385, 274 and 184 s |
| after the loop | 55 s, 44 of them for who uses each road | 637 s, 580 of them to put the riders on the lines, by income and purpose |
| car trips moved after passes 2, 3 and 4 | 4.50%, 1.13% and 0.65% | 4.20%, 1.01% and 0.61% |
| iterations of the busiest period in each pass | 20, 45, 19 and 8 | 17, 43, 11 and 10 |
| peak memory by the run's own count, all its processes together | 2.1 GB | 3.6 GB |

Each pass [goes on from the last one's roads](../../../docs/extensions/aequilibrae.md#in-a-loop), and works out the transit skims only of
the periods in which a line has become more than a minute slower or faster. The first run on a machine also compiles the kernels
and converts the skims, which adds a minute or two. The 3.0 GB skim store is mapped from disk, and is not in the run's own count.

[docs/mtc-loop.md](../../../docs/mtc-loop.md) walks through this run with its output, and `docs/capture_mtc_loop.py WORK OUT_DIR`
captures it again.

### The whole region

`--households all` (2,875,192 households, every trip counted once) fits a machine with 16 GB when the run works in blocks
(`choicegraph run WORK/project --workers 4 --blocks 12`):

| | households' cars only | `--other-traffic --transit --shadow-pricing` |
| --- | --- | --- |
| run time | 76 minutes | 3 h 49 min |
| a pass | 19 minutes of models and 3.4 of road assignment | 20 minutes of models and 15 of road and transit skims |
| passes | three: 0.8% of the car trips moved after the third | six: 0.9% after the sixth |
| memory | peak 6.5 GB by the run's own count | 6.6 GB |

Both ran on a cloud machine with 4 cores and 16 GB on 2026-12-25, in 12 blocks, 4 at once, and some of the time beside other work,
before a pass went on from the last one's roads and kept transit skims. The second is the run that [the docs set beside the traffic counts](../../../docs/bay-area-counts.md).

## With shadow pricing

`--shadow-pricing` runs school and work place location with the [`expected`](../../../docs/models/shadow-pricing.md) method,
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

## With the other traffic

The models make the trips of the region's households, and their cars drive about 112 million miles a weekday. `--other-traffic` adds
the rest, by zone pair and period (`benchmarks/aequilibrae/other_traffic.py`), following MTC's Travel Model One:

| | vehicles a day | million miles a day |
| --- | --- | --- |
| commercial vehicles and trucks inside the region: MTC's rates per job and household | 1,600,000 | 22.7 |
| cars and trucks through the region's 21 gateways: MTC's totals of 2015 | 615,000 | 24.2 |
| ride hail and taxis: the models' own trips, 1.55 passengers a ride | as the models choose | about 4.7 |

On the settled roads of the whole region all the vehicles together drive 160 million miles a weekday.

`build.py` writes the first two rows to `WORK/data/other_traffic.omx`, a small file laid over the big skim file (`skims:` is a list),
and gives the road assignment `all_traffic.yaml`, whose classes name its matrices (`trips:`). It is off by default, so that
[the walkthrough](../../../docs/mtc-loop.md) keeps the figures it was captured with. Three things to know:

- Numbers that MTC keeps on a file share that isn't public have stand-ins, each marked `NOT MTC'S` in the script: how fast truck trips
  fall with time, where the gateways' cars go, and how many people are in them.
- The roads are much fuller, so the assignment takes several times as many iterations.
- Left out: air passengers' trips to the airports, and the empty miles of ride hail between two rides.

## Calibrated to the region's surveys

`--calibrated` gives the project the constants of `calibrated/coefficients/`, which `choicegraph calibrate` found. [The docs show what that
changes](../../../docs/bay-area-calibration.md), and how to calibrate them again:

```bash
uv run python examples/mtc/loop-region/build.py WORK --households 50000 --shadow-pricing --other-traffic --transit --calibrated
uv run choicegraph run WORK/project --name before
uv run --with openpyxl python examples/mtc/loop-region/targets.py WORK/project before --cache WORK/cache
uv run choicegraph calibrate places WORK/project
uv run choicegraph calibrate places WORK/project --accept
uv run --with openpyxl python examples/mtc/loop-region/targets.py WORK/project places --cache WORK/cache
uv run choicegraph calibrate tours WORK/project
uv run choicegraph calibrate tours WORK/project --accept
uv run choicegraph calibrate trips WORK/project
uv run choicegraph calibrate trips WORK/project --accept
```

| in `calibrated/` | what it gives the project |
| --- | --- |
| `coefficients/` | the calibrated rows of four models, over the starter's: the way to school, the commutes, tour modes and trip modes |
| `entities.yaml` | the groups that MTC's targets are written by, as columns: five parts of the region, purposes, cars owned, ways to travel |
| `summaries.yaml` | the run counted by those groups |
| `calibrations/` | `places`, `tours` and `trips`: which constants move, and to which targets |

With `--shadow-pricing` a school of a calibrated project takes up to a fifth more pupils than it has places, and need not be full (`balance:
ceiling`): filling every school exactly and the survey's short ways to school do not go together.

`build.py` also adds five terms to work place location, one for each part of the region that a job is in, and names a second flow,
`demand`, of the models without the loop, because [a model in a loop can't be calibrated](../../../docs/calibration-targets.md#a-project-with-a-demand-and-supply-loop). `targets.py` downloads
the targets from MTC's repository, which states no licence, so they are not in this one.

## What differs from mtc/loop

`build.py` writes a project that extends `examples/mtc/loop` and changes only these (so the models, the loop and
anything done to them there carry over; `choicegraph check --verbose WORK/project` lists the steps it changes):

| file | change |
| --- | --- |
| `local.yaml` | `inputs_dir:` and `skims_dir:` name the folders of the data and of the skim store in `WORK` |
| `project.yaml` | `inputs:` names the three network files in `WORK` (`mtc/loop`'s are in `inputs/network/`), and `map:` the shapes of the zones in `WORK/data`; `save:` keeps the reasons of one sampled household (`--explain` picks it; household 72220 is the 25-zone example's) |
| `project.yaml` | `steps:`: the road and transit assignments' `scale:` is every household of the region over the sample (2.87 million over 50,000 is 57.5, no invented traffic); without `--transit`, the road assignments' `transit:` and the `transit` stage are left out |
| `project.yaml` and `packages/aequilibrae` | with `--other-traffic` only: `skims:` lists `other_traffic.omx` after the skims, and the road trips and the assignment take their classes from `all_traffic.yaml` |
| `project.yaml` | with `--shadow-pricing` only: `steps:` gives the two location models the method |
| `project.yaml`, `packages/activitysim`, `coefficients` and `calibrations` | with `--calibrated` only: [see above](#calibrated-to-the-regions-surveys) |
| `project.yaml` | `run:` is the loop example's, with the loop's `max_iterations` set to `--passes` (and, without `--transit`, no `aequilibrae.transit`) |

The 25-zone example scales its traffic by 120 to fill its roads. Here the sample stands for
the whole region, so nothing is invented. Trucks, commercial vehicles and trips from outside
the region are missing unless you ask for them ([With the other traffic](#with-the-other-traffic)).

The location models run without shadow pricing, as in `mtc/loop`, unless you ask for it
([With shadow pricing](#with-shadow-pricing)).
