# ActivitySim's prototype_mwcog on choicegraph

A second starter project, for the models that MWCOG runs and prototype_mtc doesn't:
work from home, transit pass subsidy and ownership, free parking and telecommute
frequency. Like `projects/mtc`, every spec, coefficients file and constant in it is
this project's own; the models themselves come from the activitysim extension.

| File | What it holds |
|---|---|
| `project.yaml` | Packages, seed and where the input data is |
| `project.yaml` `inputs:` | Which of MWCOG's land use, synthetic households and persons CSV files fills which table; `adapters.py` joins the workplaces file |
| `packages/activitysim/entities.yaml` | MWCOG's columns, and its annotate steps as derived columns; it adds to the extension's tables (keys and links) |
| `packages/activitysim/package.yaml` | The names of the models to run, in order |
| `packages/activitysim/models/` | One YAML file (the step's settings and the spec) and one coefficients CSV per model |

Zones keep their TAZ numbers (1, 2, 7 ... 60), as `skims.omx` and ActivitySim's
output tables number them.

## Run it

```
activitysim create -e prototype_mwcog -d /tmp/asim
choicegraph run choicegraph/extensions/activitysim/projects/mwcog --option data_dir=/tmp/asim/prototype_mwcog/data \
  --option workplaces=<persons table of an ActivitySim run's workplace_location checkpoint>
```

`workplaces` is required until workplace location is ported. Without it the workers have no
work zone and no `workplace_location_logsum`, so `work_from_home` has blank utilities for every
worker, and the run stops there naming the term (a blank utility never becomes a choice).

## Models so far

| ActivitySim step | Here | Checked against ActivitySim 1.6.0 |
|---|---|---|
| initialize_landuse, initialize_households | `inputs:` in project.yaml and derived columns in `packages/activitysim/entities.yaml` | Every annotated column matches on all 53 zones, 29,972 households and 40,137 persons |
| compute_accessibility | `models/accessibility_peak.yaml`, `models/accessibility_offpeak.yaml` | All 10 columns match on all 53 zones |
| work_from_home | `models/work_from_home.yaml` | Shares within noise over 5 seeds |
| transit_pass_subsidy | `models/transit_pass_subsidy.yaml` | Same shares (MWCOG's coefficients give everyone a subsidy) |
| transit_pass_ownership | `models/transit_pass_ownership.yaml` | Shares within noise over 5 seeds |
| auto_ownership | `models/auto_ownership.yaml` | Shares within noise over 5 seeds |
| free_parking | `models/free_parking.yaml` | Shares within noise over 5 seeds |
| telecommute_frequency | `models/telecommute_frequency.yaml` | Shares within noise over 5 seeds |

The largest gap over the 5 seeds is 2.4 standard errors (two car households), out of
20 shares compared.

Free parking, telecommute frequency and auto ownership read each worker's work zone.
Until workplace location is in the project, the `workplaces` option fills them from an
ActivitySim run. ActivitySim sets a home worker's work zone to -1; here the work zone
stays and the specs that follow leave home workers out with
`not chooser.work_from_home`.

Two terms of MWCOG's work from home spec are left out, with a comment saying why:
one has the expression 0, and the other reads a preprocessor column that is never
true in ActivitySim because of operator precedence. Neither changes a choice there.

`benchmarks/activitysim/scripts/mwcog_extension_parity.py` reruns the checks.
