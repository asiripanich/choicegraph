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
  `choicegraph lint --calibration NAME` says what it will do (docs/calibration.md). A target row no choice can give
  (a misspelt name, a group the data has none of) is named and left out of the fit; a count or a sum on a `--sample`
  run is held to the sample's share of its target. Models that choose in rounds (time of day) are fitted from each
  round's probabilities, tours per person or by purpose from the frequency model that makes them, trips per tour
  from stop frequency (a tour whose trips school escorting replaced counts as the run left it), and the day
  pattern (CDAP) from each member's own probabilities. A target that reads what two models choose for the same rows
  (hours by mode, distance by mode) is worked out from the last of them, each earlier one counting as drawn and
  weighted by its chance of that choice. `--accept` takes the values the scenario holds, and a calibration that is
  stopped or fails puts the last result back (its saved run waits in `runs/NAME.before`, as any replaced run's does), one killed outright has its scenario put back by the next calibration (until then `run --scenario` and `--accept` refuse its pass's trial), and a calibration of a name still running is refused. `--accept` reads a calibration that a stopped run of its scenario set aside.

- `models/summaries.yaml` of a project and of the package or project it extends merge by name (a summary of the
  same name replaces the parent's, `name: null` removes it); a project's file no longer replaces the parent's whole.
  `summaries: {}` takes none of the parent's. A parent's summary that the project's run cannot work out (it reads
  a column no step of the run makes) is left out, with a note in lint and in the run's output, instead of stopping
  lint. Lint warns when a project writes again a summary that a parent's Python summary takes.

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
