# MTC with a Python step of the project's own

The MTC starter project (`choicegraph/extensions/activitysim/projects/mtc`) with one step and one summary
written in plain Python, so the example shows how a project adds its own code. The models, specs and
coefficients are the starter's: this project holds only the files below.

| File | What it holds |
|---|---|
| `project.yaml` | `packages: [activitysim, mysteps]` and `run:`: ActivitySim's models, then `mysteps`, then ActivitySim's final tables |
| `packages/mysteps/package.yaml` | the step: a Python function, with the columns it reads and writes |
| `packages/mysteps/steps.py` | the functions: `cars_per_worker` (the step) and `car_sufficiency` (the summary) |
| `packages/mysteps/models/summaries.yaml` | the summary: `car_sufficiency` is a Python summary over the households |

They link like this: `package.yaml` names `steps.cars_per_worker`, which is the function in `steps.py`;
`models/summaries.yaml` names `steps.car_sufficiency` the same way. `project.yaml` lists `mysteps` in
`packages:` and in `run:`. A package left out of `run:` does not run, and lint shows the order it does run in.

## Run it

Get ActivitySim's example data as the MTC starter's README says (its `inputs/` folder, or
`--option data_dir=`), then from the repository root:

```
choicegraph lint examples/own_code           # the run order, and what every step reads and writes
choicegraph run examples/own_code --option households=500 --out runs/own
```

`cars_per_worker` changes no choice: it only adds a column after the models have run. The summary
`car_sufficiency` counts the households with no car, with fewer cars than workers, and with enough
cars, in `runs/own/outputs/mysteps/summaries/car_sufficiency.csv`.
