# Changelog

All notable changes to choicegraph are listed here. This is an early release: interfaces
can change between releases, and no compatibility shims are kept.

## 0.2.0 (unreleased)

Calibration, estimation, uncertainty studies, `explain` in plain sentences, and a review of the whole code: bugs put right, faster
start and lookups, and modules in folders. Models choose as they did in 0.1.0, except where a fix below says otherwise.
The first run after the update compiles the kernels once more.

### Studies and scenarios

- **The Compare screen** of `choicegraph ui`: any number of saved runs beside a base, a chart for every model and every summary, with
  the range over seeds. Filters on households, people, tours and trips, also by the county a zone is in or by what a model chose, narrow the
  whole page, and need no new run. A study is one entry: each number with its range and the input that moves it most.
- Segments: `segments.yaml` names parts of the population, such as `low_income: {households: income < 50000}`. The Compare screen saves its
  filters there, `choicegraph compare --segment low_income` prints and writes the same tables, and `lint` checks the filters.
- `choicegraph compare a,b,c` puts several runs in one table, and `choicegraph compare STUDY` a study's results with their ranges, with what
  every model chose. `--models` does so for one run.
- A run that keeps its results only (`save: {state: false}`), and each run of a study, works out these tables as it ends, for everyone and for each
  segment, and keeps them in `outputs/panels.parquet`.
- `choicegraph ui PROJECT` (experimental): the project in your browser. Each model is one table, a row for a term and a
  column for an option, with every number to edit in place. Tabs show its nests as a tree, availability and attributes, and a
  **Match by** strip says where the keys of a table of shares come from. Undo one change, revert a model or all of them. It
  also changes settings and the run order, starts and follows runs, and compares them. An extension's `words.yaml`
  gives its names in plain words.
- A saved run's folder has `progress.jsonl`: a line as each step starts and ends, also in each pass of a calibration, for a
  program that follows the run.
- `choicegraph study NAME` runs `studies/NAME.yaml`: which constants, skims, coefficients and options are uncertain, and by how much. It
  runs the project as it is and once with every draw, for its scenarios too, as many at once as fit in memory, and says how far each result can
  move and which input moves it most: printed, as a page (`report.html`) and as CSVs. The same command carries on after a stop, and
  a higher `--runs` adds runs.
- A scenario can read some of the project's skims times a number, `skims: {times: {"*_FAR": 1.2}}`, without another skim file: the store
  stays shared, and skims kept as codes cost no memory. `choicegraph schema` writes a schema for scenario files too, and `lint` checks them with it.
- `save: {state: false}` (or `--option save.state=false`) keeps a run's results only: a finished run has nothing in `state/` but the shadow
  prices. It used to leave the skim versions of its loops, hundreds of MB with a road assignment, and other files that only a loaded run
  reads. What such a run can't do says so, and why.
- `--scenario` takes the path of a scenario file too, one that ends in `.yaml` and need not be in the project's `scenarios/`. So do
  `choicegraph.run`, `open`, `lint`, `config` and `status`. `run.json` keeps the path under `scenario_file`.
- `choicegraph run --scenario S --base RUN` (and `base=` in `choicegraph.run`) starts the scenario from the final road times and shadow
  prices of that run, a name or a folder, instead of `runs/base`. `run.json` keeps it under `base_run`, and `compare` uses it.
- A scenario's loop that starts from the base run's road times links to the base's files instead of copying them.
- `choicegraph compare` matches a Python summary whose text repeats (a mode for each zone) on its whole numbers too; it paired
  every row with every other of the same text.
- `choicegraph compare` no longer lists a coefficients file as edited when the scenario changes that file and a later model reads its
  logsum. A scenario file called `base.yaml` needs `--name`, as `runs/base` is the project's own run.

### Explain

- `choicegraph explain` answers in plain sentences. For one choice it says what was taken, how likely that was, and what spoke for and
  against it beside the likeliest other option, and whether the random draw decided it. For one option it says how many took it, how
  many the model expected, and what sets them apart from those that could have taken it and did not. For a whole model it lists every
  option beside what the model expected. `--detail` prints every part of the utility side by side. `Project.explain` returns the same.
- `explain --what-if` says what would have changed a choice: the choices are made again with the same random draws and one part of the
  utility that counts for more or less. `--what-if parking=2` makes one change and says who switches. In Python:
  `project.explain(..., what_if={"parking": 2})`.
- The answers of `explain` have colours on a terminal: one for the option taken, one for the others, green and red for what speaks for and
  against, and one for the random draw. A file or a pipe gets plain text; `NO_COLOR` and `FORCE_COLOR` are read.
- `explain --shares` and `--shares --analytic` print the same kind of table as the other answers, with shares in percent.
- `labels:` in a spec gives the parts of a utility plain names for `explain`, such as parking or fare, also where one coefficient
  multiplies a sum of several things. The MTC starter's mode, destination and car ownership models have them.
- `explain` works for nearly every workplace and school location choice, and for the school escorting models, without reasons kept in the run.
  Where the saved tables do not give the probabilities the run logged it counts those choices, and it says plainly which models it
  can't explain.
- `explain --where key=...` with a key that made no choice is an error; it said that 0 choosers chose.
- `explain --top` lists 3 reasons for and 3 against (it listed 2 in all).
- `skims:` in project.yaml may list several stores, each laid over the ones before it, so that a small file of matrices adds to a big
  one that every scenario shares ([skims](docs/skims.md)). A run saved by an earlier version starts again, not from its checkpoint.
- A class of `aequilibrae.assign` takes trips from the skims with `trips:`, in vehicles, such as trucks or traffic from outside the
  region. The `volume` of links.parquet now counts vehicles in every class; `volume_to_capacity` still uses `pce:`.
- `examples/mtc_region/build.py --other-traffic` puts trucks, commercial vehicles, cars from outside the region, ride hail and taxis on
  the roads, and [a new page](docs/bay-area-counts.md) sets the whole Bay Area beside the traffic counts of 2015.

### Roads and transit in a loop

- Each road assignment starts from the volumes that the last pass ended with, and AequilibraE goes on from there. The first pass, whose
  trips the second replaces, stops at 10 times `gap:`. The Bay Area's roads with 50,000 households need 17 and 8 iterations in the third
  and fourth pass, where they needed 54 and 48.
- `skim_again:` under `transit:` keeps a period's transit skims until some line on the roads takes this many minutes more or less than
  when they were made. The MTC examples set it to 1. With the roads' start it takes a whole run with transit from 41 minutes to 32.
- `aequilibrae.transit_assign` finds only what it needs when a class has `key:` lines: 284 s for those riders, where it took 415 s.
- A road assignment frees its matrices before the next one starts. A run of 50,000 households peaks at
  2.6 GB with transit and 1.5 GB without, where it was 3.8 and 2.0 GB.
- The `aequilibrae` extra takes AequilibraE 2.0 only, not a later 2.x, until the start has been tried with it.
- For steps: `step.keep(value)` keeps something for the step's next pass of a loop, `step.kept()` gives it back, and `step.goes_on` says
  whether this is the first pass of a loop that may run more.

### Added

- Targets: `targets:` in a package's `models/summaries.yaml` gives a summary the values it should have (a CSV with
  the summary's group columns and `target`, and a tolerance). Every run prints how many target rows are inside and
  writes `outputs/<package>/targets/<name>.csv`.
- `choicegraph calibrate NAME` moves the coefficients `calibrations/NAME/calibration.yaml` names until its targets are
  met, several models together, and keeps the result as the scenario `NAME`. The one file holds the targets, what may
  move (`parameters:`), where a pass stops (`run:`) and the method (`newton`, the default; `log_ratio`; or `spsa`).
  `--accept` makes the result the project's own: cells of the project's CSV are written where they stand, and rows of a
  parent's or an extension's CSV go to `coefficients/<model>.csv`, named under `coefficients:` in project.yaml.
  `choicegraph lint --calibration NAME` says what it will do (docs/calibration.md). A target row no choice can give
  (a misspelt name, a group the data has none of) is named and left out of the fit; a count or a sum on a `--sample`
  run is held to the sample's share of its target. Models that choose in rounds (time of day) are fitted from each
  round's probabilities, tours per person or by purpose from the frequency model that makes them, trips per tour
  from stop frequency (a tour whose trips school escorting replaced counts as the run left it), and the day
  pattern (CDAP) from each member's own probabilities. A target that reads what two models choose for the same rows
  (hours by mode, distance by mode) is worked out from the last of them, each earlier one counting as drawn and
  weighted by its chance of that choice. `--accept` takes the values the scenario holds, and a calibration that is
  stopped or fails puts the last result back (its saved run waits in `runs/NAME.before`, as any replaced run's does), one killed outright has its scenario put back by the next calibration (until then `run --scenario` and `--accept` refuse its pass's trial), and a calibration of a name still running is refused. `--accept` reads a calibration that a stopped run of its scenario set aside.

- Experimental: `choicegraph estimate NAME` fits coefficients of plain and nested logit models to what a survey's people
  chose. `estimations/NAME/estimation.yaml` lists the models and `parameters:` the coefficients (for an ActivitySim import,
  the `.parameters.yaml` beside each spec). The model as it runs computes what each coefficient multiplies. The result is a
  report with household-robust standard errors and a scenario; `--accept` makes it the project's own. `--bundle-only`
  writes the data and fits nothing. `choicegraph lint --estimation NAME` checks the files without data. Models are fitted
  in the order listed, a destination with the logsum of the tour mode values fitted before it. Destinations are fitted over
  every zone, in memory that does not grow with the survey, or to a sample of zones for each chooser (`sample: 200`),
  corrected for the draws, for regions with tens of thousands of zones. `examples/mtc_estimation` fits 12 models to the
  survey of ActivitySim's estimation example and compares the answers with ActivitySim's.
- `choicegraph schema` writes schemas for `estimation.yaml` and `<spec>.parameters.yaml` too.
- `models/summaries.yaml` of a project and of the package or project it extends merge by name (a summary of the
  same name replaces the parent's, `name: null` removes it); a project's file no longer replaces the parent's whole.
  `summaries: {}` takes none of the parent's. A parent's summary that the project's run cannot work out (it reads
  a column no step of the run makes) is left out, with a note in lint and in the run's output, instead of stopping
  lint. Lint warns when a project writes again a summary that a parent's Python summary takes.

### Results that change

- Runs in blocks (`--workers`, `--blocks`, `--memory`) with loops: a loop before the one that runs in passes is iterated (it ran
  once); skims and trip matrices made in the shared phase count in the same pass; a scenario's loop starts from the base run's
  road times. The choices are now those of the run in one piece.
- `activitysim.allocation` logs each tour's logsum over the vehicles; it logged 0.
- A column declared with `draw:` holds its draws on rows a step makes (tours, trips, vehicles); it was empty.
- The od kind no longer stops at a tour that can go nowhere from one origin: the tour chooses a pair with another origin.
- The later tries of `trip_purpose_and_destination` read derived columns worked out from where the trips start in that try.
- A derived column that reads a skim (`skim('SOV_TIME', 'AM', ...)`) has the times that a road assignment wrote for every step after it;
  it could keep the old times until a table was written.
- When two `sequence:` steps for one table name different columns in `keep:`, the second no longer empties those of the first.
- When several models with the same `as:` column choose for different rows, or Python steps attach a column for some rows each, the
  column keeps what each of them made. Unless the table declared the column, the last one emptied the others' rows (a flag read False there).
- A coefficient, constant or shadow price segment indexed by a column of whole-number codes finds its row when another cell of the column
  is empty. The code 1 was looked up as `1.0`, so choosers took the value of the `*` row, or the run stopped when there was none. For the
  same reason the terms in `interactions:` of a joint model (CDAP) dropped out, `where:` of `disaggregate_accessibility` left its column
  empty, and `mode_column:` of `od_matrices` dropped the trips. `1` and `1.0` are now one code in a CSV, a changed row and a key's
  `values:` too, and a file with a row for each is refused.
- A coefficient row for `true` is found by a true or false column, as one for `True` is; its choosers took the value of the `*` row.
- Shadow prices that 0.1.0 saved for a segment `1.0` are not found, as the segment is now `1`: find them again once, without the
  `shadow_prices` option.
- `activitysim.scale_operating_cost` in a run in blocks scales to the mean of all vehicles, as in one piece; each block scaled to its own mean.
  With `--workers N` the processes add the mean up together.

### Fixed

- Where two models read one coefficients CSV, a scenario's changed rows could be overridden without a word by the project's
  rows under the other model, and a child's by its parent's. The nearest now wins.
- Changed rows inherited from a parent also count when the child does not list their model, which was an error.
- A changed row for several keys (`a|b`) no longer crashes, and one with a lone `*` is no longer refused.
- `choicegraph compare` no longer calls a scenario's changed coefficients an edit of the project when another step reads the
  same file, as destination choice does for its logsum.
- Location models: a sample with nothing to draw, or a logsum with nothing to choose, names who and why.
  `skip_failed_households` and `allow_zero_probs` work for the sample, with one zone level and with two; a logsum still stops the run.
- A model of trip destinations no longer stops at a derived column of its table that it does not read.
- `status`, `--from` and a resume see a file that was edited while the run was going, and a changed constant that only the logsum of
  a logsum or of a sample reads. After a loop in blocks they no longer call its steps stale.
- Runs in blocks keep a column that a Python step attached in only some of the blocks, and the files and skims that a step of the
  shared phase wrote.
- A run carried on from a checkpoint ends with the files of a run that never stopped: the households skipped before the checkpoint and
  their count for `skip_failed_households`, the outputs already written, their rows in `steps.csv`, the summed trip matrices, and the
  start of a scenario's loop and shadow prices. `--option save.reasons` and `kernels` hold after a resume, and in every block.
- A checkpoint keeps the skims its steps read, and one saved over another replaces it. Checkpoints are also made after a loop.
- A scenario carried on from a checkpoint warns when the base run it started from was run again since or is gone. `checkpoint_to` a
  folder with an earlier run's checkpoints replaces them, and called again in a run it keeps those the run made; the folder held a mix
  of two runs. `--until` in a project with
  `save: {state: false}` saves a checkpoint that `--from` can carry on from.
- A resume warns when the skim store is not the one that the steps before the checkpoint read. `run --from` keeps to `cores:` of the
  run's project.
- `run_until` a step of a loop gives the skims that step read, whatever `keep_versions:` says; their files could be gone.
- A save writes `finished` into run.json as its last file, in a run in blocks too. After a save that failed or was killed, the next run in
  that folder took the half run for a finished one and could delete the good run kept beside it.
- A run that `choicegraph.load` gave says so, by an error, when its folder has since been written again or removed. Its log gave the choices
  of the new run beside the old run's tables, or none.
- A run that is killed while it deletes the run it replaced, or whose folder is a link to another disk, no longer stops the later runs of
  that name. A run killed in a container is replaced when the container starts again.
- A run made with `sample=` can be loaded when the project's `data:` function takes no `sample`.
- `choicegraph.open`, `load`, `resume` and `run` keep to the folders they were given when the working folder changes later (`os.chdir`). The run was
  written to a folder of that name in the new place, and a loaded run had no choices.
- `choicegraph.load(run).save()` saves the run where it is, with the name, times, memory and git commit it had; it deleted the run's
  `config/`, after which the run could not be opened.
- `Project.save(folder)` refuses a folder with files that are no saved run, and a resumed run is not saved over the checkpoint it came from.
- `run --scenario a,b` and `--seeds` leave every earlier run in place when the command is refused, for a wrong `--memory` too, and wait
  for the runs still going when another cannot start. `--no-save` in blocks no longer writes a step's files into `runs/base`.
- `--workers auto --blocks B` runs B blocks, as many at once as fit the memory; when the run did not fit in one piece, B was ignored.
  The estimate of how many fit counts the shared phase, which runs on as many processes.
- `choicegraph compare` takes a run's folder from outside a project, as `status` does, and says how to compare two runs when it is
  given two run folders; it ignored the second.
- A derived column may end a link path at the key of the linked table (`z: origin.zone_id`), and may read `weight` when every weight is 1.
  Both passed `lint` and then failed.
- A `step.snapshot` that a Python step holds while it writes goes on giving the tables, links and skims of before the write (skims for as
  long as `keep_versions:` keeps their version), and nothing it works out reaches later steps; it could mix rows and derived columns of
  before and after.
- `explain` shows a term by the names it is written with where one attribute is another (`cost: fare`), and with brackets around a
  comparison or a sum: `b * (age > 16)`, not `b * age > 16`. `explain --shares` lists options of equal weight by name.
- `cg.model` on a finished run: scheduling models with `inside:` and `carry:` start from the right times, and vehicle type models
  work when vehicles were added after the step ran.
- `lint` checks codes in the attributes of every alternative, and accepts an `activitysim.allocation` step without `prefix:`.
- The counts that `activitysim.generation` reads may be derived columns; `lint` accepted them and the step failed. A count that a Python
  step attaches is named in that step's `writes:` (`mtf_alts.twice`, not only `mtf_alts`), as for any column that a model reads.
- Text that a Python step puts in the place of a flag made by `as: {column: label}` can be read; every later read of the table failed.
- A constant can be read in the `supply:` of `shadow_pricing:`. Two different expressions of coefficients in one spec, such as
  `p.a / (p.b * p.c)` and `p.a / p.b * p.c`, no longer share a value.
- `choicegraph import activitysim` reports a model it cannot convert and writes the rest, where it stopped with a traceback; it
  skips commented-out rows everywhere, and reads a person, household or tour column as the annotate files leave it.

### Checks

- Errors for links and periods with no match name the first of them, and `lint` says where it looked for a skim file
  when neither it nor its store is there.
- A value of the wrong type in a project's YAML (`entities: [a]`, `reads: 3`) is named with its file, line and key, what was
  found and what is expected, by every command that loads the file.
- `lint` checks the settings under `with:` and `shadow_pricing:` of every ActivitySim kind, and the columns they name. A mistake in what
  project.yaml's `steps:` changes in a step is placed at its line, in the project.yaml that made it.
- A column that is made for some rows cannot be text there and numbers, true/false or lists in the other rows: the error names the table
  and the column. The later values replaced the whole column.
- Derived columns that read each other in a loop are refused by `lint`, with the way round; before, they failed during the run.
- A mistake in an extension's models.yaml is named with its file, line and key.
- When a step fails because a column is missing, the message no longer blames a column that is there, and names every table that has the
  column and could be meant. For a `then:` hook it says what to add to its `reads:`.
- A coefficients file that is not there is named with the spec and the line that names it. An error in the model of a logsum, a sample or
  a joint choice points at its own file.
- A coefficient read both as `p.x[alt]` and by an alternative's name (`p.x['bus']`) is refused whichever alternative is listed first; with
  `bus` first it was accepted.
- `lint` and the refusals of a run in blocks name columns, tables and packages in the same order in every run.
- `as:` with more than one column, or none, is an error; only the first column was made. In project.yaml's `steps:` a change of the
  column takes the old one out with null: `as: {old: null, new: label}`.
- `as:`, `link:` and `then:` on a python step, and `choosers:` on a model step, are errors; they did nothing. So is a whole number
  written as text or as 5.0 in the settings of an ActivitySim kind.

### Faster

- `choicegraph lint` takes about a third of the time (the MTC starter: 5.6 s to 1.8 s); `status` and the start of a run are faster too.
- Derived columns that follow links: 0.1 s in place of 0.8 s for 1.4 million tours with five link paths.
- Finding the rows of ids, coding text columns, storing a column of a large table, trip matrices, shadow price rounds, vehicle
  allocation, the transit assignment's graph, and `explain` on a model with many alternatives.
- Derived columns that no step will read again are let go when a step ends: the MTC starter ends with 0.9 KB held per household in place
  of 3.4 KB.
- With `skip_failed_households:`, steps after the first skipped household no longer walk every table again.
- `choicegraph import activitysim` takes about a quarter to a third of the time.

### Python

- For steps and kinds: `step.record(result, name)` logs choices (`step.log.record` is gone, and in a step `lint` and the run say so), and `step.team`, `step.streams`,
  `step.declarations`, `step.key(table)`, `step.outputs`, `step.rederive(...)`, `step.other_step(name)`, `step.sandbox()`,
  `step.table(name, columns)` and `step.world.add_rows(name, rows, links)` are new. `step.run` has no `entity=`: the
  model's `alternatives_from:` says it.
- For extensions: a `Kind` checks its settings in `options(model, given, decl)`, and one without `options` takes no `with:`. The
  `check` of an `ExtensionStep` takes `(options, decl, known)`, and its new `meets(options)` says why households meet in the step, so that a
  run in blocks runs it on all of them together. Either one whose `step.team` adds up what the households meet over says `summed=True`:
  without it one process runs the step with `--workers N`. `choicegraph.extend` has `Evaluator` in place of `BoundModel`, and also
  `Declarations`, `OdMatrices`, `ShadowTargets`, `key_text`, `key_texts`, `positions` and `softmax`; `expr` and `same_targets` are gone.
  `as_coef_table` takes the model's name second.
- `load_spec` is in `choicegraph.spec_files`, the parts of an expression in `choicegraph.spec_tree`, and what moves OMX files in
  `choicegraph.omx`. Other modules moved into `kernels/`, `machine/` and the folders of `core/`. A project copied
  from the MWCOG starter (`choicegraph new --from mwcog --copy`) imports `input_file` and `read_input` in its `adapters.py`: from
  `choicegraph.core.world.inputs` now, not `choicegraph.core.inputs`.
- `run_dir=` of `choicegraph.open`, and `into=` of `choicegraph.resume`, is the run's own folder, as `--out` is of the command's: a run that
  is there is set aside as NAME.before until the new one is saved, a folder with other files is refused, and so is saving the run to a
  folder that holds it. An earlier run's files stayed among the new ones. Of two projects opened with one `run_dir`, the first stops
  with an error at its next step, model call or save; they wrote over each other.
- `finish()` and `run_until()` refuse a checkpoint opened with `choicegraph.load`; `choicegraph.resume` checks it against the project and
  runs on.
- `Snapshot.path_values` takes all the link paths at once and returns `{path: values}`.
- `choicegraph.spec_files.forget()` drops the specs, compiled models and expressions that a session keeps for the files it read.
- `log.choices(model, run=..., columns=[...])` reads only the run and the columns named.
- Removed, as nothing used them: `access=` and `memory_plan` of `SkimStore`; `dtype=` of `SkimStoreWriter`; `dtype=`, `sep=` and
  `check_precision=` of `convert_omx`; `sep=`, `compression=` and `dtype=` of `export_omx`; `compression=` of `write_omx`; `IndexedSkims`;
  `ShadowPrices.max_relative_error`; `Timetable.copy`; and `schedule_rounds`.

## 0.1.0 (2026-12-25)

First release on PyPI. Python 3.11 and newer, tested on 3.11 to 3.14.

### Projects

- A project is a folder of YAML and CSV files. `project.yaml` needs only `run:` (the packages, and loops over them) and
  `inputs:` (which file in `inputs/` fills which table); `local.yaml` holds what is about the machine: memory, cores, folders.
- `choicegraph new NAME --from mtc` makes a project that extends a starter and holds only what you change (`--copy` gives it
  every file). `choicegraph copy STEP` brings one step's files into the project, to edit them there.
- A project changes one step with `steps:`, single coefficient rows with `coefficients:`, and named numbers in
  `constants.yaml`, with no copy of the starter's files.
- Starters for ActivitySim's prototype_mtc and SANDAG's ABM3, and for the models that prototype_mwcog adds.
- `choicegraph import activitysim CONFIGS_DIR OUT_DIR` makes a project from an ActivitySim configs folder, with a report of
  what it could not convert.

### Models

- A model is a YAML spec and a CSV of coefficients: utilities, attributes, availability, nests, samples and segments.
- Every ActivitySim 1.6 model of prototype_mtc, with ActivitySim's final tables, trip matrices and summaries at the end of a run.
- Utilities are computed in Numba kernels made from the spec, with a NumPy engine as the reference.
- Shadow prices for school and work places, by simulation, by expected choices, or by ActivitySim's DaySim and CTRAMP methods.
- A demand and supply loop: road assignment and transit skims with AequilibraE (the `aequilibrae` extra), repeated until
  the trips settle.
- Runs of individuals (`micro`) or of weighted segments (`fractional`).
- Your own steps, in Python: a function in the project, or a pip package that imports from `choicegraph.extend`.

### Runs

- `--memory 16` keeps a run inside a memory budget by running households in blocks, and `--workers N` runs N blocks at
  once. The choices are the same as in one piece.
- `--sample 1000` runs some of the households. `--checkpoint`, `--from` and `--resume-after` carry on from a saved step.
- Scenarios: `scenarios/NAME.yaml` holds what differs, `run --scenario a,b` runs them and `compare` puts one beside the
  base run. `--seeds N` repeats a run with other draws, and `compare` then gives the range of each change. Runs go side by
  side when they fit in memory, and share the skims.
- A run draws one live screen on a terminal, and keeps everything it did in `run.log`. A run that fails names the step,
  the file and the line.
- `choicegraph.run(folder)` runs a project from Python as the command does, with the project's own options in `options={...}`;
  `choicegraph.load` opens a saved run. Every error it raises on purpose is a `choicegraph.ChoicegraphError`.

### Checks and questions

- `lint` checks a project without its data and gives the file and line of each mistake, with the nearest name.
- `explain` says why choosers chose what they chose, from a saved run.
- `config`, `trace`, `graph`, `status`, `list`, `tables` and `spec show` say where a setting or a column comes from, how
  the steps depend on each other and what an edit made stale.
- `schema` lets an editor check the YAML, and `choicegraph skills install` gives an AI agent the skills to write it.

### Known limits

- Early release: names and file formats may change without backward compatibility. Not yet a production model.
- Used on Linux and macOS. Not tried on Windows.
- Road assignment needs AequilibraE, which has no macOS wheels, so on a Mac it is compiled while installing, after
  `brew install libomp`.
- The whole region has run with the models alone, and the road assignment loop with 50,000 households.
- The MWCOG starter has no workplace location yet: it needs each worker's work zone from another run.
