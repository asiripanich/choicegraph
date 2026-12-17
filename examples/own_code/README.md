# MTC with a Python step of the project's own

## What it shows

How a project adds its own Python to a run. The project is the MTC starter (`choicegraph/extensions/activitysim/projects/mtc`)
with one step and one summary written in plain Python. The step, `cars_per_worker`, runs after auto ownership and adds a
column to the households; it changes no choice. The summary, `car_sufficiency`, counts the households with no car, fewer
cars than workers, and enough cars. The models, specs and coefficients are the starter's: this project holds only the three files below.

## What to look at

| File | What to look at |
|---|---|
| `project.yaml` | `packages: [activitysim, mysteps]` and `run: [activitysim, mysteps, activitysim.outputs]`. A package missing from `run:` does not run, so `mysteps` is in both |
| `packages/mysteps/package.yaml` | the step: `python: steps.cars_per_worker`, with the columns it `reads:` and `writes:` |
| `packages/mysteps/steps.py` | the two functions: `cars_per_worker` (the step) and `car_sufficiency` (the summary); both are plain Polars |
| `packages/mysteps/models/summaries.yaml` | the summary: `car_sufficiency` is a Python summary over the households |

The link runs one way: `package.yaml` names `steps.cars_per_worker`, which is the function in `steps.py`, and `models/summaries.yaml`
names `steps.car_sufficiency` the same way. `docs/models/write-your-own-step.md` and `docs/develop/extensions.md` go deeper.

## How to run it

From the repository root, get ActivitySim's example data (4.7 MB) into a folder:

```
mkdir -p /tmp/asim_data && cd /tmp/asim_data
B=https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data
curl -fsSLO $B/land_use.csv
curl -fsSLO $B/households.csv
curl -fsSLO $B/persons.csv
curl -fsSLO $B/skims.omx
cd -    # back to the repository root
```

Then:

```
uv run choicegraph lint examples/own_code           # the run order, and what each step reads and writes; needs no data
uv run choicegraph run examples/own_code --option data_dir=/tmp/asim_data \
    --option skim_store=/tmp/asim_data/skims --option households=500 --out runs/own
```

The first run builds a float32 skim store from `skims.omx`, in the `skim_store` folder.

## Expected output

Measured on 2026-12-17 on a 4-core cloud machine, 500 households, seed 0 (the starter's):

The console prints the run order, then the step's line, then the total:

```
run order: activitysim: accessibility .. trips → mysteps → activitysim.outputs
mysteps, 1 step
    time      step                  seconds       rows    memory      peak  engine
    10:56:34    1  cars_per_worker      0.0              0.28 GB   0.28 GB
done in 54.3 s: 15,679 choice rows, 0.29 GB peak
```

`runs/own/outputs/mysteps/summaries/car_sufficiency.csv` has the summary. The 500 households are all counted:

| group | households |
|---|---|
| no car | 339 |
| fewer cars than workers | 35 |
| enough cars | 126 |

`runs/own/outputs/activitysim/final_households.parquet` has the extra column `cars_per_worker`. Run the starter on the same
households and seed, and the final persons (806), tours (971), trips (2,302) and joint tour participants (40) are identical:
the step changes no choice.
