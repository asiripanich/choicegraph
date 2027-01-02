# Calibration, estimation and constants

Read this before you work on calibration, estimation, constants, `coefficients:` or `groups:`.

A calibration is `calibrations/<name>/calibration.yaml` with its target CSVs beside it (`core/settings/calibration.py` reads it, `core/calibration/calibrate.py` runs it, `docs/calibration.md` is the guide, `docs/calibration-file.md` has the keys).

An estimation (`estimations/NAME/estimation.yaml`, `core/estimation/estimation_file.py`) calls each listed model on a survey project's tables with `project.model`: nothing is drawn, and
the models need not be in the survey's package.yaml (`ProjectDecl.estimated`), and only packages whose package.yaml is the survey's own run steps. A bundle (`core/estimation/estimation_data.py`) must give the engine's utilities from its files alone (`tests/test_estimation.py`).

`core/estimation/fit.py` fits bundles (likelihood, derivatives, limits, errors; knows no project), and `core/estimation/estimate.py` is all around it: which cells are one number, what is held and why, the report,
the scenario `<name>_estimated` and `--accept`. A coefficients file has one set of cells, so models that read one file are fitted together. Models are fitted in the order of `models:` (`estimation_file.run`): a bundle is written after the
fits whose values its logsums read (`Plan.needs`, `Project._change_coefficients`), and a wrong order is refused (`Plan.wrong`). Destinations go through `core/estimation/fit_destinations.py`, which reads the
bundle's files at each step and must give `fit.Data`'s numbers (`tests/test_estimate_destination.py`): never hold every zone's rows. `sample: N` under a model writes a sample of zones instead: `destination_sampling._with_observed` puts the
observed zone in once more than it was drawn, always, which is what `sample_correction` needs for draws with replacement (a fit draws no other way); its draws are not the run's (`ModelCall.design`). A nest's scale is a limit to those inside it (`fit._step`); a size term's weights are fitted by their logs, one held as the unit (`estimate._units`), from tables the bundle has beside its rows (`estimation_data.size_terms`). A step takes a cost and its product with a value of time (`fit._products`), so `evaluate(..., straight=)` leaves the bend of those products out, but at the end. Derivatives are analytic: check a change against differences (`tests/test_fit.py`).

Named numbers are `constants.yaml` at a project's root (`core/tables/constants.py`), merged along `extends:` (nearest wins per name, and per key of a table), read as `c.name` / `c.name[code or alt]` in specs and entity expressions.

`parameters:` in a settings file (calibration, estimation) says which coefficients may change: `core/settings/parameters.py` parses the block (row patterns, `group:`, `move:`, `bounds:`, `keep_sign:`), picks the cells of the models' coefficient tables into groups (one number each: a shift to add, or a tie to set) and writes them as `coefficients:` rows. Read it there; do not write a second parser.

What a calibration or an estimation found is held in a scenario and accepted by one piece of code, `core/settings/fitted_values.py` (`Held`, `check`, `Edits`): `--accept` of both commands is that.

What `coefficients:` of a project or a scenario changes, the rows of a CSV or a value written there, is one ordered list (`core/settings/coefficient_rows.py`, `Rows`), root parent first and scenario last; `name[key/alternative]` stands for the same numbers there and in a study (`fitting`). Read a package's changed files with `ProjectDecl.changed_files`, never `coefficient_rows.apply` on the package itself, which misses models that are not listed.

What a scenario changes for a group of people alone (`groups:`, `core/settings/groups.py`) is a derived column of persons with each one's number, handed on to tours and trips, and the specs and formulas are changed as they are parsed to read it (`group_values.py`: `od.X` becomes `od.X * chooser.own_X`). A spec that is loaded for a step goes through `StepDecl.own`; a new place that parses expressions of a project passes them through `OwnNumbers.of(table).formula`, or reads everybody's number.

`c.x` is rewritten to a parameter leaf `p.c.x` so constants ride the parameter-slot path (changing one never recompiles a kernel); they are not coefficients (`CompiledModel.constants`, never calibrated). Call `with_constants`, not `with_coefficients`.
