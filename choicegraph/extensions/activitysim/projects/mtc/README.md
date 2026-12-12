# ActivitySim's prototype_mtc on choicegraph

A starter project to copy. It runs ActivitySim's prototype_mtc models in ActivitySim's
order, and every spec, coefficients file and constant in it is this project's own.

| File | What it holds |
|---|---|
| `project.yaml` | Packages, base year, seed and where the input data is |
| `inputs.py` | Reads ActivitySim's land_use, households and persons CSV files and the skims |
| `packages/mtc/entities.yaml` | MTC's columns, and ActivitySim's annotate steps as derived columns |
| `packages/activitysim/package.yaml` | The models to run, in order |
| `packages/activitysim/steps.py` | Python steps (accessibility) |
| `packages/activitysim/models/` | One YAML spec and one coefficients CSV per model |

The tables and links (zones, households, persons, tours, `home_zone`, `work_zone` and
so on) come from the activitysim extension itself.

## Run it

```
activitysim create -e prototype_mtc -d /tmp/asim
choicegraph run choicegraph/extensions/activitysim/projects/mtc --option data_dir=/tmp/asim/prototype_mtc/data
```

The first run makes a float32 skim store from `skims.omx` in `skims/`.

## Models so far

| ActivitySim step | Here | Checked against ActivitySim 1.6.0 |
|---|---|---|
| initialize_landuse, initialize_households | `inputs.py` and derived columns in `packages/mtc/entities.yaml` | Every annotated column matches on all 25 zones, 5,000 households and 8,212 persons |
| compute_accessibility | `steps.accessibility` | All 10 columns match on all 25 zones |
| auto_ownership_simulate | `models/auto_ownership.yaml` | Shares by car count within noise over 10 seeds |

Auto ownership reads each worker's work zone. Until workplace location is in the
project, those are empty unless the input data has them; the parity script below
fills them from ActivitySim's run, so the model is checked on the same inputs.

`benchmarks/activitysim/scripts/mtc_extension_parity.py` reruns the checks.
