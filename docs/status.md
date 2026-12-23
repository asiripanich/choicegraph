# Status

In v0.1.0 every ActivitySim 1.6 model of prototype_mtc runs, matches ActivitySim
statistically, and runs 2.5 to 6 times faster. The models alone have run on the whole MTC
region (2.9 million households) in 7 minutes on 8 cores, and inside 12 GB when run in blocks. Several scenarios
run side by side on one machine when they fit in memory. What is left before the platform meets its goal is the whole
region with the road assignment loop.

| Area | State | Where it stands |
| --- | --- | --- |
| Specs and checks | works | YAML specs and CSV coefficients; `lint`, `graph` and `schema` read them without data |
| ActivitySim models | works | every ActivitySim 1.6 step of prototype_mtc; on its 5,000 households, 336 of 377 summaries are within two standard errors of ActivitySim's over 40 seeds ([parity](performance.md#parity-with-activitysim)) |
| Import ActivitySim configs | in progress | `choicegraph import activitysim` makes a project from a configs folder; its report lists what is not converted yet |
| Compiled kernels | works | the MTC starter's larger models compute their utilities in 29 Numba kernels, and NumPy computes the rest, such as accessibility; `choicegraph compile --list` says which, and `choicegraph compile` builds them ahead of a run |
| Demand and supply loop | works | [AequilibraE road assignment](extensions/aequilibrae.md), shown on the [MTC example](mtc-loop.md), a 50,000-household sample of the whole Bay Area; walk to transit skims come from the lines each pass (buses on the congested roads), and transit riders are assigned to the lines after the loop; fares and drive to transit skims stay the input ones |
| Ask why | works | [`explain`](concepts/choice-log.md#explain) gives the terms behind a choice of any saved run, one that kept no reasons included. Joint tour participation and trip destination need the reasons kept during the run, and CDAP [records none](concepts/choice-log.md#whose-reasons-are-kept) |
| Start a run from Python | works | [`choicegraph.run(folder)`](mtc-loop.md#the-same-in-python) does what `choicegraph run` does |
| Call one model | works | [`cg.model(name)`](models/call.md) computes one model's utilities on a saved run, and again with new coefficients |
| Checkpoints and resume | works | off by default; `--checkpoint`, `--from`, `--resume-after` |
| Choosers with no alternative, or blank utilities | works | the run stops and names the clause or the term; opt-in `skip_failed_households` |
| Unavailable alternatives | works | `availability:` skips an alternative (no utilities, no skim reads); the shipped specs use it in place of -999 terms, and `lint` notes coefficients at or below -999 |
| Skims shared across runs | works | the [skim store](skims.md) keeps one copy in RAM for every run on a machine |
| A run in a fixed amount of memory | works | `--memory 16` runs households in blocks; `--workers N` runs N at once ([workers, memory and chunks](workers-memory-chunks.md)) |
| Full region, models only | works | 2.9 million households, measured on a Mac (below) |
| Full region with the loop | not yet | the road assignment loop has run on 50,000 households, not on the whole region |
| SANDAG ABM3 | works | every resident model through parking location, ActivitySim's final tables and ABM3's trip matrices (it has no summarize step) |
| Scenarios | works | [`run --scenario NAME`](scenarios.md) runs `scenarios/NAME.yaml` (constants, coefficient rows, inputs, skims, options) with the base's seed, several at once when they fit in memory, a loop started from the base run's road times; `compare NAME` puts its summaries, trips, VMT, VHT, time and memory beside the base's. `--seeds N` runs each with N seeds, and `compare` gives the range of each change. Draws of the coefficients themselves come later |
| `inputs:` in project.yaml | works | which file fills which table, with Python only as a per-table adapter ([inputs](models/inputs.md#inputs)) |
| Named constants (`constants.yaml`, `c.name`) | works | numbers and tables of numbers, read in specs and formulas, never in a kernel ([constants](models/inputs.md#constants)); the importer keeps an ActivitySim model yaml's numbers named, and the starters read theirs as `c.name` |
| Changed coefficients | works | `coefficients:` in project.yaml or a scenario changes rows of a model's CSV without copying it ([how](concepts/packages.md#changing-a-few-coefficients)) |
| Targets | works | the values a [summary](models/summaries.md#targets) should have; every run says how many are inside their tolerance |
| Calibration | works | [`choicegraph calibrate NAME`](calibration.md) moves coefficients of several models together until the targets are met, and keeps the result as a scenario. No calibration to counts or vehicle distance yet |

<details>
<summary>Speed and memory in numbers</summary>

On prototype_mtc's 5,000 households, one thread: see [Performance](performance.md) for
time and memory against ActivitySim and sharrow, and how they were measured.

The v0.1.0 benchmark (an Apple M3 Pro in Docker, 8 cores, 32 GB limit, measured on 17 and 18 December 2026, before the
last changes in 0.1.0): the whole MTC region
(1,454 zones, 2,875,192 households, shadow pricing on) runs in 33 min on 1 core (19.3 GB peak with
skim files) and 7 min on 8 cores (24 GB). On 100,000 households choicegraph is 6 times faster than
ActivitySim with sharrow on 1 core (72 s against 437 s) and 5.3 times on 4 cores; on SANDAG's
50,000 households it is 2.5 times faster. On the whole region with shadow pricing off, 8 cores, it takes 6.4 min
against ActivitySim's 2 hours (which had to run in ten slices; about 19 times faster). [Performance](performance.md#v0-1-0-benchmark) has the
table and what was found.

The choices are the same however the run is split. `benchmarks/memory/` measures what a
run holds, table by table, and `tests/test_memory_held.py` keeps it from growing back.

</details>

<details>
<summary>What a call on one model cannot do yet</summary>

`cg.model(name)` covers plain choices, destination and location models (with shadow
prices), tour frequency, scheduling and vehicle type. It cannot yet call stops, trip
departures, leg departures, participation, allocation, od or CDAP.

</details>

<details>
<summary>Gaps against ActivitySim</summary>

The [coverage page](extensions/activitysim/coverage.md) lists every ActivitySim step and
each known difference.

</details>

## About this project

Much of choicegraph's code and documentation was written with Claude, an AI model, directed by its
maintainer. Not all of it has been reviewed by a person. The project has tests, and the results were
compared with ActivitySim and benchmarked (see [Performance and parity](performance.md)), but that does
not replace review. Before you rely on a result, check it against a model you trust.
