# ActivitySim

Read this before you work on the ActivitySim import, a model ported from ActivitySim, or a shadow pricing result.

## Importing and porting

Importing ActivitySim configs: `choicegraph import activitysim CONFIGS_DIR OUT_DIR` (`extensions/activitysim/importer/`: `spec.py` converts one spec, `model.py` one model, `project.py` a whole folder, `annotate.py` annotate and preprocessor CSVs,
`tables.py` knows which columns each table has, `models_folder.py` holds the models' files until all are known and writes them once, `shared_coefficients.py` says which cells are one ActivitySim coefficient and which it holds fixed (`<model>.parameters.yaml`),
`wiring.yaml` holds what ActivitySim's names and configs don't say). Porting one ActivitySim model: `benchmarks/activitysim/scripts/asim_spec.py` turns a spec
CSV and its coefficients into a choicegraph spec and CSV (one term per row, one CSV
column per alternative), and
`benchmarks/activitysim/scripts/asim_reference.py` makes ActivitySim reference runs up
to a given model (kept, so each seed runs once).

## Shadow pricing results

Before judging a shadow pricing result, read "Reading a simulation result" in
`docs/extensions/activitysim/kinds.md`: `converged: false`, −999 everywhere and targets that
don't add up to the choosers are all expected of the simulation method.
