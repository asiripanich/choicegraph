# Changelog

All notable changes to choicegraph are listed here. This is an early release: interfaces
can change between releases, and no compatibility shims are kept.

## Unreleased

### Added

- Targets: `targets:` in a package's `models/summaries.yaml` gives a summary the values it should have (a CSV with
  the summary's group columns and `target`, and a tolerance). Every run prints how many target rows are inside and
  writes `outputs/<package>/targets/<name>.csv`.
- `choicegraph calibrate NAME` moves the coefficients `calibrations/NAME/calibration.yaml` names until its targets are
  met, several models together, and keeps the result as the scenario `NAME`. The one file holds the targets, what may
  move (`parameters:`), where a pass stops (`run:`) and the method (`newton`, the default; `log_ratio`; or `spsa`).
  `--accept` makes the result the project's own: cells of the project's CSV are written where they stand, and rows of a
  parent's or an extension's CSV go to `coefficients/<model>.csv`, named under `coefficients:` in project.yaml.
  `choicegraph lint --calibration NAME` says what it will do (docs/calibration.md).

### Changed

- `models/summaries.yaml` of a project and of the package or project it extends merge by name (a summary of the
  same name replaces the parent's, `name: null` removes it); a project's file no longer replaces the parent's whole.
- A scenario's coefficient rows reach every step that reads the model's CSV, as an edit of the CSV would. They changed
  only the model named: the logsums and samples of other steps kept the base's values. An extension's own kinds of model
  take them too.
- `package.yaml` is the run order alone: step names under each stage. A step's settings are keys at the top of
  `models/<step>.yaml`, beside its spec, and how shadow prices are found is in the spec's `shadow_pricing:` block
  (`method: simulation`), no longer under the step's `with:`. In project.yaml's `steps:`, change it with
  `shadow_pricing:`, not `with: {shadow_pricing: ...}`. Steps written out in full in package.yaml still load.
- `project.yaml` needs only `run:` and `inputs:`. `run:` is the only list of packages (`packages:` is gone), `name:` is the
  folder's name when left out, and `steps:` takes a step's name alone (`school_location`) when one package has it.
- Input files are looked up in the project's `inputs/` folder: `file: households`, `skims: skims.omx` (converted to the store
  `inputs/skims/`). `inputs:` and `skims:` in `local.yaml`, or `--inputs` and `--skims`, name other folders, in place of the
  starters' options `data_dir` and `skim_store`.
- `sample: 10%` at the top of `project.yaml` or `local.yaml`, or `--sample`, says how many households a run uses, in place of
  `sample:` in an `inputs:` entry and the option `households`. It may name a file of ids.
- What a run keeps is under one key of `project.yaml`, `save: {reasons: 1%, checkpoints: all, state: false}`, in place of
  `log:`, `checkpoint:` and `outputs:`. The run options `log.reasons` and `outputs.saved_run` are `save.reasons` and `save.state`.
- `memory:`, `cores:`, `chunk_mb:` and `heartbeat:` are about the machine and never change a choice, so they are set in
  `local.yaml`, no longer in `project.yaml`. A step's own `chunk_mb:` stays with the step.
- `choicegraph new` makes a project that extends the starter and holds only what you change; `--copy` gives it every file
  (`--extends` is gone, as it is the default). `choicegraph copy tour_mode_choice` brings one step's files into the project,
  to edit them there.
- A column of random draws is declared where the column is, in `entities.yaml`: `vot_draw: {type: float, draw: {normal: vot}}`,
  no longer as `draw:` in its `inputs:` entry.
- `choicegraph lint` reports a folder in `packages/` that `run:` does not name.
- A project's files load about three times as fast.
- A model kind's `reads` and `writes` return the names a python step lists under `reads:` and `writes:` (`["trips", "tours.stops"]`), not `{"trips": ["*"], "tours": ["stops"]}`, and lint checks them the same way: a table the project does not have is a problem. The graph draws what a step writes to a table as one line, links included.
- `choicegraph lint` no longer says that a column which a model in rounds keeps (`sequence: {keep: [...]}`) is made by no earlier step, when a later step reads it and its table does not declare it.
- A problem lint finds is still its text, and also says which step it is about and the file and line to mend it in (`.step`, `.file`, `.line`), for tools that show problems beside the steps.
- `choicegraph.run(folder, ...)` runs a project from Python as `choicegraph run` does: the memory budget picks one piece or blocks, and the run is saved with `run.json` and `run.log`. Before, Python ran every household in one piece.
- A run that fails says where: the block or phase, the step and its number, and the file and line of the project's own
  Python. A run in blocks lost the line, and a `KeyError` in a step printed only its key. A block that dies, as when
  memory runs out, names the step it was in.
- `run.log` in the run's folder replaces `console.txt` and the `steps-b<n>.log` files: what the run printed, every step of
  every block and pass, and the traceback of a run that failed.
- A run in blocks prints a line for each phase and block and for a step over 10 seconds, not one for every step of every
  block. Every `--heartbeat` seconds it says the blocks done, and the step and chunk each block is in; when a block ends,
  about how long the others need. `--verbose` prints every step, and the plan. `run.log` has everything.
- On a terminal a run draws one screen in place of its lines: the phases, the step and chunk each process is in, the
  memory it holds and about how long is left. A file or a pipe gets lines as before, and so does `--verbose`. This adds
  Rich to the dependencies.
- The table of the steps and `steps.csv` have `chunks`, how many chunks of rows a step worked through.
- Ctrl-C ends a run with one line and exit code 130, also when it lands inside a Polars call, which could lose it and
  leave run.json saying `running`.
- A run stops when a missing value decides whether an alternative is available (`not (x > 0)` counted a blank as available),
  and names the rule and the value. `isnull()` or a guard settles it; an empty link in a comparison means "none".
- Poisson samples (explicit error terms) and samples with shadow prices are drawn in the compiled sample kernel.
- `examples/mtc_region/build.py --shadow-pricing [METHOD]` runs the region loop with shadow prices for school and work
  places, found with `expected` (the default), `simulation` or `daysim`.
- `compare` stops when the two runs are of different household samples or seeds, since most of the change would then
  not be the scenario's; `--anyway` compares them. It prints a `note:` for each option, flow or package the runs do
  not share.
- `lint` names more mistakes that quietly did nothing: a package with steps that no flow of `run:` runs (a problem), and
  as notes the coefficient rows that no term reads, the input files that are not there and a missing skim store. A
  coefficient the CSV lacks is reported with the row it may be.
- `lint` says each mistake in one line, once, at the file and line to change and with the nearest name: a misspelt column or
  skim at the spec's line, not one problem per step at package.yaml; a file that is not valid YAML, for every command,
  instead of a traceback; a package that does not load without the complaints that follow from it. The list of
  files a project replaces and the notes about kernels moved behind `lint --verbose`.
- `choicegraph import activitysim` ends the project's run order with a stage `outputs`: the final tables of settings.yaml's
  `output_tables:`, the OMX files of `write_trip_matrices.yaml` and summaries for `choicegraph compare`. The report
  lists them under "What a run writes". A tour scheduling logsum of configs with no representative hours (ARC's) reads each
  alternative's own duration, as ActivitySim does. `activitysim.write_trip_matrices` takes `periods: {AM: am}` for
  how the file names spell a period and `named: "{table}"` for matrix names without it.
- A project changes single coefficient rows with `coefficients: {tour_mode_choice: my_rows.csv}` in project.yaml, in the
  format of a scenario's CSV, and no longer needs a copy of the whole file. Every step, logsum and sample that reads
  the file gets the rows. They add up along `extends:`, the child's over the parent's.
- The MTC starter says what each of its zone, household, person, tour, trip and vehicle columns holds, with units and
  codes from MTC's data dictionary: `choicegraph tables` shows them, and a run checks its zones and households against them.
- `choicegraph run . --seeds N` runs the project, or each scenario, with N seeds, saved to
  `runs/NAME/seed_K/`; `--seed K` runs with another seed than project.yaml's, as does `choicegraph.open(seed=K)`.
  `choicegraph compare NAME` pairs the seeds and prints the mean of each change with its 95% range, and marks a
  change that may be zero.
- `choicegraph compare` prints the totals and the trips by mode first. It no longer leads with the single zone that
  moved most.
- Several seeds or scenarios run at the same time, as many as fit `--memory` and the cores; they ran one after
  another before. The first run's real peak replaces the estimate. `--at-once N` sets the number. The estimate of a
  run in one piece now counts what a loop's road assignment holds.
- `choicegraph explain` gives the reasons of a run that kept none, worked out from the saved run's tables, with no
  rerun; `project.explain(model, **where)` does so in Python. A note names each column that a later step wrote. A
  model that cannot be called on its own still needs `--option save.reasons=...`.
- `cg.model(...)` works on `non_mandatory_tour_scheduling` of a finished run that has joint tours, and `terms()` on a
  model with many terms: both stopped with an error from Polars.

### Fixed

- A project that extends another can copy one spec: the files it names (`coefficients:`, `sample:`, `logsums:`, `files:`, a
  probabilities table) are looked up in the project's folder, then in its parents'. They were looked for beside the copy
  only, so the step did not load; and a project's own copy of a sample or logsum spec was left unread when the spec that
  names it was the parent's. `choicegraph spec show` and `coefficients` look them up too.
- `choicegraph lint` reports a column read through a link the choosers do not have (`hh.cars` where the link is `household`)
  and names the one to write. Lint passed it, and the run stopped at that step.

## 0.1.0 (2026-12-18)

First release on PyPI. A run is one year: one state of every table, no history.

### Added

- Python 3.11 and newer, tested on 3.11, 3.12, 3.13 and 3.14.
- Agent skills in the package, `choicegraph/skills/`: `choicegraph-specs` tells a coding agent how to write and check a model spec, with the docs' spec, coefficients and prepare pages and the help of every command beside it.
- `--cores N` and `cores:` in project.yaml: the most cores a run may use, threads and processes together, on macOS too.
- YAML model specs compiled to one immutable model IR, with CSV coefficients, named
  parameters, set templates, derived locals and Box-Cox transforms.
- Polars tables and memory-mapped skim stores, built from OMX skim files.
- NumPy reference engine (utilities, probabilities, logsums, simulation, explain) and
  generated Numba kernels for sampled destination logsums.
- Micro-simulation with keyed random streams, and fractional runs over weighted segments.
- Shadow pricing for location choice.
- A general core: declared, weighted entities and links, a choice log that every model
  writes to, capacity balancing, and loops that repeat demand and supply until they agree.
- ActivitySim extension and starter projects for prototype_mtc, prototype_mwcog and SANDAG
  (`choicegraph new NAME --from mtc` copies one to edit; `--extends` keeps only your changes), with
  ActivitySim's final tables written at the end of a run.
- The `choicegraph` command: `new`, `lint`, `graph`, `run`, `runs`, `explain`, `config`,
  `trace`, `status`, `compile`, `tables`, `schema` and `coefficients`.
- `choicegraph --version`.
- A package's `models/` holds the specs and the other files its steps read, and its `summaries.yaml`.
- `use: activitysim.write_tables` reads the package's `models/write_tables.yaml` and writes Parquet; `with:` is
  only for what differs.
- `choicegraph import activitysim CONFIGS_DIR OUT_DIR`: a project and `import_report.md` from an ActivitySim configs folder (in progress).
- `steps:` in project.yaml changes one step of a package by `<package>.<step>` (merged key by key, `null` deletes), so a project that extends a starter no longer copies its `package.yaml` to change a step's settings.

### Changed

- An extension imports what it needs from one module, `choicegraph.extend`; the other modules may change without notice.
- Every model kind says whether households meet inside its step: `Kind(meets=never)`, or a function that returns the reason. A kind that leaves it out is an error; it used to run block by block. `meets` is given the step's `with:` settings, as `reads` and `writes` are.
- An option the project does not take (`--option household=1000`, `choicegraph.open(..., household=1000)`, a scenario's `options:`) is an error that names the closest one, and nothing is run; it was ignored before. An option only a step's own Python reads is listed under `options:` in project.yaml.
- `choicegraph.open` takes `flow=`, as `run --flow` does.
- Projects open at once in one Python process each read their own `constants.yaml`; the last one opened no longer changes the others.
- ActivitySim's code between its models ships as steps of the activitysim extension: `use: activitysim.initialize_vehicles`, `scale_operating_cost`, `school_escort_participants`, `school_escort_tours`, `renumber_tours`, `school_escort_trips`, `school_escort_tour_modes`, `school_escort_trip_modes`, `trip_purpose_and_destination`, `write_trip_matrices`, `trip_distances`, `disaggregate_accessibility` and `nearest_external_station`. Each says what it reads and writes and lint checks its `with:`, so the starters no longer hand-write `python:` steps with `reads:`/`writes:` lists (the `python: escorting.tours` form and the others are gone).

- The top-level `choicegraph` exports only the project API (`open`, `load`, `resume`, `Project`, `World`, `ChoiceLog`, `SkimStore`, `convert_omx`, `export_omx`, `SpecError`, `DataError`). Engine pieces such as `compile_model`, `parse_spec` and `RandomStreams` are imported from `choicegraph.engine`, `choicegraph.spec` and the other modules, and are internal.

- `lint`, `graph` and the start of `run` read big specs about 2.5 times faster: a spec that several steps use
  under their own names and filters (mode choice) has its utilities parsed once, not once per step, and the
  walks over expression trees are cheaper. Lint of a project made by `choicegraph import activitysim` from
  prototype_mtc takes about 16 s instead of 39 s; the MTC starter 5.5 s instead of 8.5 s. Lint's messages are
  unchanged.

### Known limits

- Early release: not yet a production model.
- Road assignment needs AequilibraE, the `aequilibrae` extra. It has no macOS wheels, so on a Mac it is compiled while
  installing, after `brew install libomp`.
