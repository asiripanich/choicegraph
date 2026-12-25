# Changelog

All notable changes to choicegraph are listed here. This is an early release: interfaces
can change between releases, and no compatibility shims are kept.

## Unreleased

### Added

- Experimental: `choicegraph estimate NAME` fits coefficients of plain and nested logit models to what a survey's people
  chose. `estimations/NAME/estimation.yaml` lists the models and `parameters:` the coefficients (for an ActivitySim import,
  the `.parameters.yaml` beside each spec). The model as it runs computes what each coefficient multiplies. The result is a
  report with household-robust standard errors and a scenario; `--accept` makes it the project's own. `--bundle-only`
  writes the data and fits nothing. `choicegraph lint --estimation NAME` checks the files without data. Models are fitted
  in the order listed, a destination with the logsum of the tour mode values fitted before it. Destinations are fitted over
  every zone, in memory that does not grow with the survey, or to a sample of zones for each chooser (`sample: 200`),
  corrected for the draws, for regions with tens of thousands of zones.
- `choicegraph schema` writes schemas for `estimation.yaml` and `<spec>.parameters.yaml` too.

### Changed

- Errors for links, zones and periods with no match name the first of them, and `lint` says where it looked for a skim file
  when neither it nor its store is there.

### Fixed

- Where two models read one coefficients CSV, a scenario's changed rows could be overridden without a word by the project's
  rows under the other model, and a child's by its parent's. The nearest now wins.
- Changed rows inherited from a parent also count when the child does not list their model, which was an error.
- A changed row for several keys (`a|b`) no longer crashes, and one with a lone `*` is no longer refused.
- A run with `skip_failed_households:` no longer crashes when the sample model leaves a chooser no zone, and a blank value in a
  sample model with two zone levels is named.
- One empty cell in a linked table's column of whole numbers no longer hides the coefficients of the others (`b[3.0]`).
- `choicegraph compare` no longer calls a scenario's changed coefficients an edit of the project when another step reads the
  same file, as destination choice does for its logsum.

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
