# Status

**Every ActivitySim 1.6 model of prototype_mtc runs here and chooses as ActivitySim does**, but for faults of ActivitySim's own that we
know of. This page lists what works in version 0.3, what is experimental and what is missing. What comes next is on the [roadmap](roadmap.md).

| How fast | Households | Machine | Time |
| --- | --- | --- | --- |
| the models alone | 100,000 | 1 core | 65 s, against 437 s for ActivitySim with sharrow |
| the models alone | the whole Bay Area, 2.9 million | 8 cores | 6.3 minutes |
| with the road assignment loop, until the car trips settle | the whole Bay Area | 4 cores, 16 GB | 76 minutes |

The first two rows are the [v0.1.0 benchmark](performance.md#v0-1-0-benchmark), the last measured version of the models alone.

## Works

- **Specs and checks.** YAML specs and CSV coefficients. `lint`, `graph` and `schema` read them without data.
- **ActivitySim models.** Every ActivitySim 1.6 step of prototype_mtc. On its 5,000 households, 336 of 377
  summaries are within two standard errors of ActivitySim's over 40 seeds, and with ActivitySim's own random numbers
  every choice that differs is due to a fault of ActivitySim's
  ([parity](performance.md#parity-with-activitysim)).
- **A check against your own ActivitySim run.** `choicegraph compare activitysim` lists every choice and column of a
  project that differs from a finished ActivitySim run's, model by model
  ([how](import-activitysim.md#6-check-that-it-chooses-the-same)). It does not compare location models with shadow
  prices, or destinations sampled among two-zone small zones.
- **SANDAG ABM3.** Every resident model through parking location, ActivitySim's final tables and ABM3's trip
  matrices (it has no summarize step).
- **Compiled kernels.** The MTC starter's larger models compute their utilities in 29 Numba kernels, and NumPy
  computes the rest, such as accessibility. `choicegraph compile --list` says which, and `choicegraph compile`
  builds them ahead of a run.
- **Demand and supply loop.** [AequilibraE road assignment](extensions/aequilibrae.md), shown on the
  [MTC example](mtc-loop.md), a 50,000-household sample of the whole Bay Area. Walk to transit skims come from
  the lines each pass (buses on the congested roads), and transit riders are assigned to the lines after the
  loop. Fares and drive to transit skims stay the input ones.
- **Full region, models only.** 2.9 million households, measured on a Mac (below).
- **Full region with the loop.** 2.9 million households until the car trips settle, in three passes, on a cloud machine with 4 cores
  and 16 GB ([figures](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_region#the-whole-region)).
- **Beside real traffic.** Trucks, traffic from outside the region and ride hail join the roads, and
  [the docs' section on the Bay Area](bay-area.md) puts the run beside 953 counted road links, calibrates the models to 182 targets of the
  region's surveys, and does it again.
- **A run in a fixed amount of memory.** `--memory 16` runs households in blocks, and `--workers N` runs N at
  once ([workers, memory and chunks](workers-memory-chunks.md)).
- **Skims shared across runs.** The [skim store](skims.md) keeps one copy in RAM for every run on a machine.
- **Scenarios.** [`run --scenario NAME`](scenarios.md) runs `scenarios/NAME.yaml` (constants, coefficients,
  inputs, skims, options) with the base's seed. Several run at once when they fit in memory, and a loop starts
  from the base run's road times. `compare NAME` puts its summaries, trips, VMT, VHT, time and memory beside
  the base's. `--seeds N` runs each with N seeds, and `compare` gives the range of each change.
- **Studies of uncertainty.** [`choicegraph study`](studies.md) runs a project many times with uncertain constants, skims,
  coefficients and options drawn, and says how far each result can move and what moves it most. Each input is drawn by
  itself: draws from the covariance of estimated coefficients come later.
- **Changed coefficients.** `coefficients:` in project.yaml or a scenario changes a few values of a model's CSV without
  copying it, and `lint` says what each goes over ([how](concepts/packages.md#changing-a-few-coefficients)).
- **`inputs:` in project.yaml.** Which file fills which table, with Python only as a per-table adapter
  ([inputs](models/inputs.md#inputs)).
- **Named constants** (`constants.yaml`, `c.name`). Numbers and tables of numbers, read in specs and formulas,
  never in a kernel ([constants](models/inputs.md#constants)). The importer keeps an ActivitySim model yaml's
  numbers named, and the starters read theirs as `c.name`.
- **Ask why.** [`explain`](explain.md) says in plain sentences why a choice of any saved run was made, beside its
  best rival, or in a table with `--detail`, and [`--what-if`](explain.md#what-would-have-changed-it) what would
  have changed it, for [choices that hang together](explain.md#choices-that-hang-together) too. A few kinds of step
  [can't be explained in full](explain.md#what-explain-cannot-say).
- **Start a run from Python.** [`choicegraph.run(folder)`](mtc-loop.md#the-same-in-python) does what
  `choicegraph run` does.
- **Call one model.** [`cg.model(name)`](models/call.md) computes one model's utilities on a saved run, and
  again with new coefficients.
- **A model made from open data.** [Brisbane, step by step](brisbane.md): from downloads to a calibrated model of
  South East Queensland. It cannot forecast yet.
- **Checkpoints and resume.** Off by default: `--checkpoint`, `--from`, `--resume-after`.
- **Choosers with no alternative, or blank utilities.** The run stops and names the clause or the term.
  `skip_failed_households` is opt-in.
- **Import ActivitySim configs.** [`choicegraph import activitysim`](import-activitysim.md) converts every spec and
  preprocessor row of six ActivitySim 1.6 examples: prototype_mtc, prototype_mtc_extended, prototype_arc,
  prototype_mwcog, and placeholder_psrc and production_semcog (two zones). Each project runs every step as
  imported, SEMCOG's without its four university models, and with
  [shadow prices](import-activitysim.md#shadow-prices) where the configs use them
  ([which examples import](import-activitysim.md#which-activitysim-examples-import)).
- **Telework.** [Two models](extensions/activitysim/telework.md) of who works at home for some hours of the day and for
  how long, as in ActivitySim's main version after 1.6.0, also from an import.
- **Park and ride.** [Lots](extensions/activitysim/park-and-ride.md) that tours choose, that fill up,
  and that destination choice sees, also from an import. Checked choice by choice with made-up lots, as no example of
  ActivitySim's has any.
- **Targets.** The values a [summary](models/summaries.md#targets) should have. Every run says how many are
  inside their tolerance.
- **Calibration.** [`choicegraph calibrate NAME`](calibration.md) moves coefficients of several models together
  until the targets are met, and keeps the result as a scenario. Targets can be worked out from a survey or be any
  number a run gives, and the report says how sure each one is. No calibration to counts or vehicle distance yet.
- **Unavailable alternatives.** `availability:` skips an alternative (no utilities, no skim reads). The shipped
  specs use it in place of -999 terms, and `lint` notes coefficients at or below -999.
- **Linux, macOS and Windows.** Every change is tested on Linux and Windows before it is merged and on macOS right after, with every
  model of the MTC starter, runs in blocks and the road assignment. On ActivitySim's 5,000 example households a run on Windows chooses the same as on Linux.
  It holds more memory there: 0.78 GB at its peak, against 0.37 GB on Linux.

## Experimental

- **Browser app.** [`choicegraph ui`](ui.md) reads and edits models, settings and the run order, starts and follows
  runs, and puts runs and [studies](studies.md) side by side, for everyone or for one [segment](segments.md). It shows
  [what people could choose](ui.md#what-people-could-choose) beside what they chose. It also reads the [report of a calibration](ui.md#the-report-of-a-calibration) and follows [one household](ui.md#households) of a run through its
  day on a map, with the reasons for each choice. Tests click through it in Chrome, Edge and Firefox, and in WebKit, the engine of Safari.
- **Estimation (experimental).** [`choicegraph estimate NAME`](estimation.md) fits plain and nested logit models
  to a survey, with their nest scales and size terms, destinations over every zone or a sample, tour scheduling,
  day patterns, joint tour participation, trip destination, vehicle type and vehicle allocation. It is checked on ActivitySim's [example survey](examples.md#mtc_estimation), which a model
  run made; no real survey has been fitted.

## Known faults

One fault is known to be open and to give no message. It changes no result of a run, only what the browser app says of one. Version 0.4 is for
repairs.

- **A link to a person of another household, in the browser app.** [Households](ui.md#households) and
  [What people could choose](ui.md#what-people-could-choose) read some households of a run at a time. A column of `entities.yaml` that reads through a link
  to a person of another household, such as a friend, can be empty there, and so the reasons that go by it are wrong. `choicegraph explain` reads every household.

## Not yet

- **A whole region on Windows has not been tried.** The largest run there had 5,000 households, so there is no run
  time or memory figure for a bigger one. No fault is known that would stop it.
- **The rest of the ActivitySim import.**
  - production_semcog's four university models are left out on purpose.
  - `recode_columns` is not applied: zone ids are read as they are in the file.
  - Models in a region's own Python are not imported.

<details>
<summary>Speed and memory in numbers</summary>

On prototype_mtc's 5,000 households, one thread: see [Performance](performance.md) for
time and memory against ActivitySim and sharrow, and how they were measured.

The v0.1.0 benchmark (an Apple M3 Pro in Docker, 8 cores, 32 GB limit; choicegraph measured on 23 December 2026 at commit `bd2cfa4d`, ActivitySim on 17 and 18 December; the whole region with shadow pricing off was measured again on 24 December with #579): the whole MTC region
(1,454 zones, 2,875,192 households, shadow pricing on) runs in 31 min on 1 core (19.4 GB peak with
skim files) and 6.3 min on 8 cores (25 GB). On 100,000 households choicegraph is 6.7 times faster than
ActivitySim with sharrow on 1 core (65 s against 437 s) and 6.9 times on 4 cores; on SANDAG's
50,000 households it is 3.1 times faster. On the whole region with shadow pricing off, 8 cores, it takes 6.3 min
against ActivitySim's 2 hours (which had to run in ten slices; about 19 times faster). [Performance](performance.md#v0-1-0-benchmark) has the
table and what was found.

The choices are the same however the run is split. `benchmarks/memory/` measures what a
run holds, table by table, and `tests/test_memory_held.py` keeps it from growing back.

</details>

<details>
<summary>What a call on one model cannot do yet</summary>

`cg.model(name)` covers plain choices, destination and location models (with shadow
prices), tour frequency, scheduling, stops, trip scheduling, joint tour participation,
CDAP, vehicle type and vehicle allocation. It cannot yet call a choice among entities
(such as firms among buildings), origin-destination choices or leg departures.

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
