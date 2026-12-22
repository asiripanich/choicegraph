# Changelog

All notable changes to choicegraph are listed here. This is an early release: interfaces
can change between releases, and no compatibility shims are kept.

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

- Targets: `targets:` in a package's `models/summaries.yaml` gives a summary the values it should have (a CSV with
  the summary's group columns and `target`, and a tolerance). Every run prints how many target rows are inside and
  writes `outputs/<package>/targets/<name>.csv`.
- `choicegraph calibrate NAME`: moves the coefficient rows `calibrations/NAME/calibration.yaml` names until its
  targets are met, several models together, and keeps the result as the scenario `NAME`. The one file says what
  to run (`run: {through: MODEL}`: a pass stops after that model, and the pass kept runs on to the end), what may
  move (`parameters:`, by row pattern or regular expression, with `move:`, `bounds:` and `keep_sign:`), the
  targets (a summary written there with its CSV beside the file, or one of `summaries.yaml`; `loss:` squared or
  absolute; `objective: false` reports without fitting) and the method (`newton`, the default; `log_ratio`, the
  adjustment by the logarithm of target over model, on the target rows an entry's `link:` names; or `spsa`, kept
  for comparison). When a later step changes the fitted choice (school escorting changes tour modes), what the run
  ends with is fitted. `--accept` writes the result into the coefficient files, and `choicegraph lint --calibration
  NAME` says what it will do and writes the table of every cell that may move (docs/calibration.md).
- `package.yaml` lists its steps by name and stage (`uses: activitysim`, `steps: {long_term: [school_location,
  workplace_location]}`), and a step's settings are the `step:` block at the top of `models/<step>.yaml`, beside
  its spec (a project that replaces the spec alone keeps its parent's block). A step written out in full in
  `package.yaml` stays valid. The starters and `choicegraph import
  activitysim` write the new form.

### Changed

- A scenario's `coefficients:` rows change the model's coefficients file for every step that reads it (the model,
  the logsums other models take from it, its other steps), not only the step named.
- `models/summaries.yaml` of a project and of the package or project it extends merge by name (a summary of the
  same name replaces the parent's, `name: null` removes it); a project's file no longer replaces the parent's whole.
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
- Road assignment needs AequilibraE, which has no macOS wheels; install it with the
  `aequilibrae` extra on Linux or Windows.
