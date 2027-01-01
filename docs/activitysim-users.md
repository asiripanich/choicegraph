# Coming from ActivitySim

**If you know ActivitySim, you already know the models.** choicegraph runs the same models with the same
maths (multinomial and nested logit, CDAP, tour and trip choices) on the same inputs (households, persons,
land use and an OMX skim file). What changes is how a model system is written down and how a run uses your
machine. This page maps one onto the other, so that the rest of these docs read as "the same thing, written
differently".

## The same idea, a different file

The left column is what you write today. The right column is where the same thing goes in choicegraph.

### Files and settings

| In ActivitySim | In choicegraph | More |
| --- | --- | --- |
| a `configs/` folder | a project folder: `project.yaml`, `inputs/`, and `packages/` with the models | [Projects and packages](concepts/packages.md) |
| `activitysim create`, a copy of an example to start from | `choicegraph new NAME --from mtc`, a copy of a starter | [`new`](cli.md#new) |
| `settings.yaml` | `project.yaml` for what runs and which files to read; `local.yaml` for this machine's folders, memory and cores | [local.yaml](cli.md#local-yaml) |
| `models:` in `settings.yaml` | the steps in `package.yaml`, put in order by `run:` in `project.yaml` | [The order of the run](concepts/packages.md#the-order-of-the-run) |
| `input_table_list` | `inputs:` in `project.yaml` | [Inputs](models/inputs.md#inputs) |
| a model's settings YAML, spec CSV and coefficients CSV | one spec YAML (settings and terms) and one coefficients CSV beside it | [Choice model specs](models/spec.md) |
| a coefficient of -999 to switch an alternative off | an `availability:` rule: the alternative is not computed at all | [When a chooser can't choose](models/spec.md#when-a-chooser-can-t-choose) |
| `annotate_*.csv` and preprocessors | derived columns in `entities.yaml`, or a model's `prepare:` block | [Preparing data for a model](models/prepare.md) |
| `CONSTANTS:` in a model's YAML | `constants.yaml` at the top of the project, read as `c.name` | [Constants](models/inputs.md#constants) |
| `shadow_pricing.yaml` | a `shadow_pricing:` block in the location model's spec | [Shadow pricing](models/shadow-pricing.md) |
| several `-c` configs folders laid over each other | a project that `extends:` another and holds only the files that differ | [Extending another project](concepts/changing-a-project.md#extending-another-project) |
| a copy of the configs for each scenario | `scenarios/NAME.yaml` with only the changes, run with `--scenario NAME` | [Scenarios](scenarios.md) |
| a configs and a data folder for a future year | a scenario with the year's own files; its policies start from it with `extends:` | [Future years](future-years.md) |
| many runs by hand to see how sure a result is | `studies/NAME.yaml` with the ranges of the uncertain numbers, run with `choicegraph study NAME` | [Studies](studies.md) |
| Python in `extensions/` with `@workflow.step` | a Python step in a package, which says what it reads and writes | [Write your own step](models/write-your-own-step.md) |

### Running

| In ActivitySim | In choicegraph | More |
| --- | --- | --- |
| sharrow | Numba kernels written from the specs of the larger models, compiled once and cached; NumPy computes the rest | [Why choicegraph is faster](why-faster.md) |
| `chunk_size` and chunk training | nothing: a run stays within the free memory. `--memory 16` holds it to 16 GB | [Workers, memory and chunks](workers-memory-chunks.md) |
| `multiprocess` and `num_processes` | nothing: a run [uses every core](workers-memory-chunks.md#what-a-run-picks). `--workers N` sets another number | [Workers](workers-memory-chunks.md#workers-workers) |
| skims loaded into each process | one memory-mapped skim store, shared by every run on the machine | [The skim store](skims.md) |
| `households_sample_size` | `--sample N` (a random sample, not the first N households) | [Run on a sample](models/inputs.md#run-on-a-sample) |
| `rng_base_seed` | `seed:` in `project.yaml`, or `--seed K` | [How choices are drawn](concepts/packages.md#how-choices-are-drawn) |
| `checkpoints` and `resume_after` | off by default; `--checkpoint`, `--from` and `--resume-after` | [Checkpoints](models/call.md#checkpoints-as-the-run-goes) |

### Results and debugging

| In ActivitySim | In choicegraph | More |
| --- | --- | --- |
| `trace_hh_id` | `choicegraph explain RUN MODEL --where household=ID --detail`, after any run | [Explain a choice](explain.md) |
| `output_tables` (the `final_*` tables) | the `write_tables` step, with the same table names | [Final tables](extensions/activitysim/final-tables.md) |
| `summarize.csv` | `models/summaries.yaml` | [Summaries](models/summaries.md) |
| two output folders set side by side by hand | `choicegraph compare NAME`, each change with its range | [Scenarios](scenarios.md#compare-it-with-the-base) |
| no screen | `choicegraph ui`: the models, the runs and a household's day in the browser | [The app](ui.md) |
| `write_trip_matrices` | the same step, with the same OMX matrix names | [Coverage](extensions/activitysim/coverage.md) |
| the `output/` folder and the pipeline file | `runs/NAME/outputs/` to open in other tools, `runs/NAME/state/` for choicegraph | [What a run keeps](run-output.md#what-a-run-keeps) |

You don't have to make these files by hand. [`choicegraph import activitysim`](import-activitysim.md) turns a
configs folder into a project and lists what it could not convert.

## What is the same

- **The models.** Every ActivitySim 1.6 model of prototype_mtc runs. On its 5,000 households, 342 of 377
  summaries are within two standard errors of ActivitySim's over 40 seeds
  ([parity](parity.md)). The MTC and SANDAG starters
  use ActivitySim's own specs and coefficients.
- **The choices, which you can check.** `choicegraph compare activitysim` runs each model of your project from an
  ActivitySim run's own tables, with ActivitySim's random numbers, and lists every choice that differs
  ([check that it chooses the same](import-check.md#check-that-it-chooses-the-same)).
- **The inputs.** The same households, persons and land use files, and the same `skims.omx`.
- **The outputs.** The same `final_households`, `final_persons`, `final_tours` and `final_trips` tables, and the
  same trip matrices.
- **The order of the models.** Long-term choices, then daily patterns, tours, and trips, as in ActivitySim.

## What is different, and why

Each point is one choice made to fix something ActivitySim users run into.

1. **A model is YAML, and it is checked before it runs.** A spec's terms are formulas, not Python. So
   `choicegraph check` checks every model, link and column without loading data, at once, and a typo stops
   the run before the first model instead of an hour in.
2. **It is faster and uses less memory.** The whole MTC region runs on a laptop in 4.6 minutes and 25.3 GB, when it may use up to 32 GB. ActivitySim's
   fastest published time is 110 minutes on 24 processes, and its memory about 145 GB, from another run ([sources](performance.md#against-activitysim)).
3. **Memory needs no setting.** A run looks at the free memory and the cores, and works out how to split the households.
   `--memory 16` holds it to less. There is no chunk training, and the choices are the same however the run is split.
4. **A choice does not move unless its options changed.** By default each chooser keeps its own random error
   for each alternative (`method: eet`). A scenario that makes one mode better moves people only to that mode,
   so the difference between two runs is the policy, not noise. `method: monte_carlo` draws as ActivitySim
   does, and the starters set it so that their runs compare with ActivitySim's.
5. **Every choice goes into one log.** `choicegraph explain` tells you why a chooser chose what they chose,
   term by term, from a saved run, for most models without tracing set up in advance
   ([which need it](explain.md#what-explain-cannot-say)).
6. **A second version of your model holds only what is different.** A scenario, a survey to estimate on, or a project that
   `extends:` yours can change one step or a few coefficients. You don't copy a whole configs folder to change one number.
7. **The demand and supply loop is part of a run.** `run:` can repeat the models and a road assignment until
   trips settle ([loops](models/loops.md)), with no outside script.
8. **Tables are Polars, not pandas.** Your own Python steps get Polars tables.

## Words these docs use

choicegraph has a few names of its own. Each is close to something you know.

| Word | What it is | Closest thing in ActivitySim |
| --- | --- | --- |
| project | a folder with `project.yaml`, its inputs and its packages | a configs folder plus its data folder |
| starter | a ready project to start from: `mtc` or `sandag` | an example such as prototype_mtc |
| package | a part of the model system: its steps, models and tables | (none: ActivitySim has one list of models) |
| step | one thing a run does: a model, or a piece of Python | a model in the `models:` list |
| stage | a named group of steps in a package, such as `long_term` or `trips` | (none) |
| spec | one model's YAML file, with its coefficients CSV beside it | a model's settings YAML and spec CSV |
| kind | the code that runs a model a plain choice can't express, such as CDAP or scheduling | a model's Python in `activitysim/abm/models/` |
| extension | a Python package of ready-made models and kinds, such as `choicegraph.extensions.activitysim` | ActivitySim itself, or an `extensions/` folder |
| entity | a table of things that choose or are chosen: households, persons, tours, zones | a table in the pipeline |
| link | a column that joins a row to a row of another table, such as a tour's person | an id column you join on |
| world | the one state of every table during a run | the pipeline's tables |
| choice log | every choice of a run, with its probability | (none: each model writes its own columns) |
| skim store | the skims converted once to float32 files that every run maps from disk | the skims loaded from OMX into memory |
| block, chunk | a block is a share of the households run as one piece; a chunk is a share of one step's choosers | a process's slice, and a chunk |
| scenario | the project with a few changes, in `scenarios/NAME.yaml` | a second configs folder |
| loop, pass | `loop:` repeats demand and supply; each repeat is a pass | an outside script around ActivitySim |

## Where to start

1. [Quickstart](quickstart.md): run the MTC starter on ActivitySim's own example data, in about five minutes.
2. [Import your ActivitySim configs](import-activitysim.md): turn your own configs folder into a project.
3. [Choice model specs](models/spec.md): read and change a model.
4. [Run the MTC loop example](mtc-loop.md): the whole Bay Area with a road assignment loop.
