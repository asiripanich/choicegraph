# Status

**Every ActivitySim 1.6 model of prototype_mtc runs here and chooses as ActivitySim does**, but for faults of ActivitySim's own that we
know of. This page lists what works today and what is missing. All of choicegraph is an experiment: until 1.0, its settings, files and screens may change. What comes next is on the [roadmap](roadmap.md).

| How fast | Households | Machine | Time |
| --- | --- | --- | --- |
| the models alone | the whole Bay Area, 2.9 million | 8 cores | 4.6 minutes |
| with the road assignment loop, until the car trips settle | the whole Bay Area | 4 cores, 16 GB | 76 minutes |

The first row is choicegraph 0.7.0 on an Apple M3 Pro laptop, allowed up to 32 GB of memory, 1 January 2027. The second is choicegraph 0.1 on a 4-core cloud machine, kept from 25 December, so the two are not one comparison. [Performance](performance.md) has how each was measured.

## Works

**The models**

- **ActivitySim models.** Every ActivitySim 1.6 step of prototype_mtc, and every resident model of SANDAG's ABM3 through parking
  location ([each step, and how it was checked](extensions/activitysim/coverage.md)). With ActivitySim's own random numbers every
  choice that differs is due to a fault of ActivitySim's, but for one worker with no income in SANDAG ([parity](parity.md)).
  [Telework](extensions/activitysim/telework.md) and [park and ride](extensions/activitysim/park-and-ride.md) too.
- **Your own configs.** [`choicegraph import activitysim`](import-activitysim.md) converts every spec and preprocessor row of
  [six ActivitySim 1.6 examples](import-activitysim.md#which-activitysim-examples-import).
- **A check against your own ActivitySim run.** [`choicegraph compare activitysim`](import-check.md#check-that-it-chooses-the-same)
  lists every choice and column that differs, model by model. It does not compare location models with shadow prices, or
  destinations sampled among two-zone small zones.
- **A model from open data.** [Brisbane, step by step](brisbane.md): from downloads to a calibrated model. It cannot forecast yet.

**A run**

- **Demand and supply loop.** [AequilibraE road assignment](extensions/aequilibrae.md) and walk to transit skims from the lines, each
  pass. Fares and drive to transit skims stay the input ones.
- **The whole Bay Area**, 2.9 million households, with the loop, on 4 cores and 16 GB
  ([figures](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop-region#the-whole-region)), beside
  [953 counted road links and 182 targets](bay-area.md) of the region's surveys.
- **Every core, within the memory.** A large run divides its households into blocks by itself, with the same choices
  ([how](workers-memory-chunks.md)). `--memory` and `--workers` overrule it. Every run on a machine shares one copy of the [skims](skims.md).
- **A scenario runs only the steps from its change on**, and takes the others from the run that it starts from ([how](scenario-reuse.md)).
- **[Checkpoints](models/call.md#saved-runs-and-checkpoints)** to carry on from the middle of a run.
- **Choosers with no alternative, or blank utilities,** stop the run, which names the clause or the term.

**What you learn from it**

- **[Scenarios](scenarios.md)** beside their base run, for everyone or for one [segment](segments.md). Every change has its range,
  from one run of each side ([how sure is a forecast?](how-sure.md)). [From Python](api/compare.md) too, as tables.
- **[Validation](validation.md)** of the base run against shares and traffic counts that nothing was fitted to, with maps of where it is off.
- **[Studies](studies.md)** of how far each result can move and what moves it most. Each input is drawn by itself, and the
  coefficients that an [estimation](estimation.md) fitted are drawn together, by the errors of the fit.
- **[The value that meets a goal](find-a-value.md)**: the cost per mile at which there are 5% fewer car trips, found by running the model a few times.
- **[Why a choice was made](explain.md)**, in plain sentences, and what would have changed it. A few kinds of step
  [can't be explained in full](explain.md#what-explain-cannot-say).
- **[Calibration](calibration.md)** of several models together to targets, with how sure each target is. [Traffic counts](calibration-counts.md) can be targets (tried on made-up counts only so far),
  vehicle distance and road times not yet.
  From [Python](api/fit.md) or an [AI chat](ai-chat-fit.md), both calibration and estimation go in five steps.

**The app and estimation**

- **The app.** [`choicegraph ui`](ui.md), which you can [try in your browser](in-your-browser.md), reads and edits models, settings and the run order, starts and follows
  runs, and puts runs and [studies](studies.md) side by side, for everyone or for one [segment](segments.md). It shows
  [what people could choose](ui-results.md#what-people-could-choose) beside what they chose. It also reads the [report of a calibration](ui-results.md#the-report-of-a-calibration) and follows [one household](ui-results.md#explain) of a run through its
  day on a map, with the reasons for each choice. Tests click through it in Chrome, Edge and Firefox, and in WebKit, the engine of Safari.
- **Estimation.** [`choicegraph estimate NAME`](estimation.md) fits plain and nested logit models
  to a survey, with their nest scales and size terms, destinations over every zone or a sample, tour scheduling,
  day patterns, joint tour participation, trip destination, vehicle type and vehicle allocation. It is checked on ActivitySim's [example survey](examples.md#mtcestimate), which a model
  run made, and has fitted 28 models to [a real one](brisbane-estimates.md), South East Queensland's. [The app](ui-estimate.md) sets one up, fits it and accepts it.

**Where it runs.** Linux, macOS and Windows: every change is tested on Linux and Windows before it is merged and on macOS right after. The
whole Bay Area, 2.9 million households, was run on Windows with 4 cores and 16 GB (choicegraph 0.3): 25 minutes and 4.4 GB for the models, 93 minutes and
6.0 GB with the roads, and the same choices as on Linux ([figures](performance.md#windows)).

## Limits

- **People linked across households need one block.** Say that your persons file names a friend of each person, and a model reads the friend's
  workplace. A large run divides the households into [blocks](workers-memory-chunks.md#blocks-blocks), and the friend may be in another one, where it can't
  be seen. The run then stops, or finds an empty value. Use `--blocks 1` for such a project.
- **From Python, a few kinds of model can't be called by themselves.** `cg.model(name)` covers all but origin-destination choices and leg departures
  ([what it covers](models/call.md#which-models)). Run the project, and read what they chose in its tables.
- **ActivitySim.** The [coverage page](extensions/activitysim/coverage.md#gaps) lists every known difference.

## Not yet

- **The rest of the ActivitySim import.**
  - production_semcog's four university models are left out on purpose.
  - `recode_columns` is not applied: zone ids are read as they are in the file.
  - Models in a region's own Python are not imported.

## About this project

Much of choicegraph's code and documentation was written with Claude, an AI model, directed by its
maintainer. Not all of it has been reviewed by a person. The project has tests, and the results were
compared with ActivitySim and benchmarked (see [Match with ActivitySim](parity.md) and [Speed and memory](performance.md)), but that does
not replace review. Before you rely on a result, check it against a model you trust.
