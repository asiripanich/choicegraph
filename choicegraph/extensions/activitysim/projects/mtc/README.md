# ActivitySim's prototype_mtc on choicegraph

A starter project to copy. It runs ActivitySim's prototype_mtc models in ActivitySim's
order, and every spec, coefficients file and constant in it is this project's own.

| File | What it holds |
|---|---|
| `project.yaml` | Packages, base year, seed and where the input data is |
| `inputs.py` | Reads ActivitySim's land_use, households and persons CSV files and the skims |
| `packages/mtc/entities.yaml` | MTC's columns, and ActivitySim's annotate steps as derived columns |
| `packages/activitysim/package.yaml` | The models to run, in order |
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
| initialize_landuse, initialize_households | `inputs.py` and derived columns in `packages/mtc/entities.yaml` | Every annotated column matches on all 25 zones, 5,000 households and 8,212 persons; the value of time is a random draw, as in ActivitySim |
| compute_accessibility | `models/accessibility_peak.yaml`, `models/accessibility_offpeak.yaml` | All 10 columns match on all 25 zones |
| school_location | `models/school_location.yaml`, with `models/tour_mode_choice.yaml` for the mode logsums | Students by zone and segment within noise over 10 seeds; mean distance to school 0.751 miles against 0.741 (3.2 standard errors) |
| workplace_location | `models/workplace_location.yaml`, with the same mode logsums | Workers by zone within noise over 10 seeds; mean distance to work 0.963 miles in both |
| auto_ownership_simulate | `models/auto_ownership.yaml` | Shares by car count within noise over 10 seeds, on the project's own work zones |

Both location models use every zone as an alternative. ActivitySim draws a sample of
30 zones from a simpler model first and corrects for it; with 25 zones the two give
the same model up to that correction, which may explain the small gap in distance to
school.

`benchmarks/activitysim/scripts/mtc_extension_parity.py` reruns the checks.
