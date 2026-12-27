# Status

**Every ActivitySim 1.6 model of prototype_mtc runs here and chooses as ActivitySim does**, but for faults of ActivitySim's own that we
know of. This page lists what works in version 0.3, what is experimental and what is missing. What comes next is on the [roadmap](roadmap.md).

| How fast | Households | Machine | Time |
| --- | --- | --- | --- |
| the models alone | 100,000 | 1 core | 65 s, against 437 s for ActivitySim with sharrow |
| the models alone | the whole Bay Area, 2.9 million | 8 cores | 6.3 minutes |
| with the road assignment loop, until the car trips settle | the whole Bay Area | 4 cores, 16 GB | 76 minutes |

[Performance](performance.md#v0-1-0-benchmark) has how the first two were measured, and the memory.

## Works

**The models**

- **ActivitySim models.** Every ActivitySim 1.6 step of prototype_mtc, and every resident model of SANDAG's ABM3 through parking
  location ([each step, and how it was checked](extensions/activitysim/coverage.md)). With ActivitySim's own random numbers every
  choice that differs is due to a fault of ActivitySim's ([parity](performance.md#parity-with-activitysim)).
  [Telework](extensions/activitysim/telework.md) and [park and ride](extensions/activitysim/park-and-ride.md) too.
- **Your own configs.** [`choicegraph import activitysim`](import-activitysim.md) converts every spec and preprocessor row of
  [six ActivitySim 1.6 examples](import-activitysim.md#which-activitysim-examples-import).
- **A check against your own ActivitySim run.** [`choicegraph compare activitysim`](import-activitysim.md#6-check-that-it-chooses-the-same)
  lists every choice and column that differs, model by model. It does not compare location models with shadow prices, or
  destinations sampled among two-zone small zones.
- **A model from open data.** [Brisbane, step by step](brisbane.md): from downloads to a calibrated model. It cannot forecast yet.

**A run**

- **Demand and supply loop.** [AequilibraE road assignment](extensions/aequilibrae.md) and walk to transit skims from the lines, each
  pass. Fares and drive to transit skims stay the input ones.
- **The whole Bay Area**, 2.9 million households, with the loop, on 4 cores and 16 GB
  ([figures](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_region#the-whole-region)), beside
  [953 counted road links and 182 targets](bay-area.md) of the region's surveys.
- **A fixed amount of memory, and many cores.** `--memory` and `--workers` split a run, with the same choices
  ([how](workers-memory-chunks.md)). Every run on a machine shares one copy of the [skims](skims.md).
- **Checkpoints.** Off by default ([how](models/call.md#saved-runs-and-checkpoints)).
- **Choosers with no alternative, or blank utilities,** stop the run, which names the clause or the term.

**What you learn from it**

- **[Scenarios](scenarios.md)** beside their base run, for everyone or for one [segment](segments.md), with one seed or several.
- **[Studies](studies.md)** of how far each result can move and what moves it most. Each input is drawn by itself: draws from the
  covariance of estimated coefficients come later.
- **[Why a choice was made](explain.md)**, in plain sentences, and what would have changed it. A few kinds of step
  [can't be explained in full](explain.md#what-explain-cannot-say).
- **[Calibration](calibration.md)** of several models together to targets, with how sure each target is. Not to counts or vehicle
  distance yet.

**Where it runs.** Linux, macOS and Windows: every change is tested on Linux and Windows before it is merged and on macOS right after. On
ActivitySim's 5,000 example households a run on Windows chooses the same as on Linux, and holds more memory: 0.78 GB at its peak,
against 0.37 GB.

## Experimental

- **Browser app.** [`choicegraph ui`](ui.md) reads and edits models, settings and the run order, starts and follows
  runs, and puts runs and [studies](studies.md) side by side, for everyone or for one [segment](segments.md). It shows
  [what people could choose](ui.md#what-people-could-choose) beside what they chose. It also reads the [report of a calibration](ui.md#the-report-of-a-calibration) and follows [one household](ui.md#households) of a run through its
  day on a map, with the reasons for each choice. Tests click through it in Chrome, Edge and Firefox, and in WebKit, the engine of Safari.
- **Estimation (experimental).** [`choicegraph estimate NAME`](estimation.md) fits plain and nested logit models
  to a survey, with their nest scales and size terms, destinations over every zone or a sample, tour scheduling,
  day patterns, joint tour participation, trip destination, vehicle type and vehicle allocation. It is checked on ActivitySim's [example survey](examples.md#mtc_estimation), which a model
  run made, and has fitted 25 models to [a real one](brisbane-estimates.md), South East Queensland's.

## Limits

- **A link to a person of another household, in blocks.** With `--blocks` or `--memory`, what a step reads through a
  link to a person of another household, such as a friend or a driver, can be empty. Use `--blocks 1` for a project
  whose models read through one ([more](workers-memory-chunks.md#blocks-blocks)).
- **One model at a time from Python.** `cg.model(name)` can't yet call origin-destination choices or leg departures
  ([what it covers](models/call.md#which-models)).
- **ActivitySim.** The [coverage page](extensions/activitysim/coverage.md#gaps) lists every known difference.

## Not yet

- **A whole region on Windows has not been tried.** The largest run there had 5,000 households, so there is no run
  time or memory figure for a bigger one. No fault is known that would stop it.
- **The rest of the ActivitySim import.**
  - production_semcog's four university models are left out on purpose.
  - `recode_columns` is not applied: zone ids are read as they are in the file.
  - Models in a region's own Python are not imported.

## About this project

Much of choicegraph's code and documentation was written with Claude, an AI model, directed by its
maintainer. Not all of it has been reviewed by a person. The project has tests, and the results were
compared with ActivitySim and benchmarked (see [Performance and parity](performance.md)), but that does
not replace review. Before you rely on a result, check it against a model you trust.
